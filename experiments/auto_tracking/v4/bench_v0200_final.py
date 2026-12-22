"""Phase D Final Isolated Real-EXE Performance Benchmark for dist/v0.20.0-final/ContextVault.exe.

Completes:
  - Empty, 1,000, 6,000 (306MB+) cached index, 6,000 (306MB+) missing search_index.db cold rebuild (3 FULL rounds, max_wait=240s),
    10,000 cached index
  - Rebuild-time availability proof (/continue/projects, /tasks, /snapshot return 200 while index_state != ready!)
  - Post-rebuild search recovery (/search & POST /evidence/search real hits)
  - 5x duplicate single-instance start
  - Graceful stop & crash recovery (kill mid-flight + restart -> DB & index intact)
  - CPU %, process-tree peak & steady RSS, disk search_index.db size
"""
from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE))

import bench_rc21_exe as B  # noqa: E402
import cv_autotrack as AT  # noqa: E402

FINAL_EXE = ROOT / "dist" / "v0.20.0-final" / "ContextVault.exe"
OUT_PATH = HERE / "perf_v0200_final.json"


def _run_round(exe: Path, vault: Path, port: int, fake_home: Path, fake_tmp: Path, *, check_during_rebuild: bool = False, expect_hits: bool = True, max_wait_s: float = 240.0) -> dict[str, Any]:
    tel_file = fake_tmp / f"ftel_{port}_{time.time_ns()}.json"
    env = B._iso_env(fake_home, fake_tmp)
    cmd = [str(exe), "--isolated-test", "--vault", str(vault), "--port", str(port), "--no-browser", "--no-sync", "--telemetry", str(tel_file)]
    t0 = time.perf_counter()
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    peak_rss = steady_rss = cpu_peak = 0.0
    stop_m = threading.Event()
    try:
        import psutil
    except ImportError:
        psutil = None

    def _poll() -> None:
        nonlocal peak_rss, steady_rss, cpu_peak
        while not stop_m.is_set() and proc.poll() is None:
            if psutil is not None:
                try:
                    p = psutil.Process(proc.pid)
                    procs = [p] + p.children(recursive=True)
                    rss = sum(x.memory_info().rss for x in procs if x.is_running()) / (1024 * 1024)
                    cpu = sum(x.cpu_percent(interval=None) for x in procs if x.is_running())
                    peak_rss = max(peak_rss, rss)
                    steady_rss = rss
                    cpu_peak = max(cpu_peak, cpu)
                except Exception:
                    pass
            time.sleep(0.35)

    mth = threading.Thread(target=_poll, daemon=True)
    mth.start()
    http_ms = home_ms = idx_ms = s_ms = ev_ms = None
    s_hits = ev_hits = 0
    during_ok: dict[str, Any] = {}
    err = ""
    try:
        dl = t0 + max_wait_s
        while time.perf_counter() < dl:
            if proc.poll() is not None:
                err = f"early exit rc={proc.returncode}"
                break
            try:
                c, _ = B._http_get(port, "/", timeout=0.6)
                if c == 200:
                    http_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    home_ms = http_ms
                    break
            except Exception:
                time.sleep(0.03)

        if check_during_rebuild and http_ms is not None:
            try:
                hc, hb = B._http_get(port, "/healthz", timeout=1.0)
                pc, _ = B._http_get(port, "/continue/projects", timeout=2.0)
                tc, _ = B._http_get(port, "/tasks", timeout=2.0)
                sc0, _ = B._http_get(port, "/snapshot?id=cv_0000000000000000", timeout=2.0)
                during_ok = {
                    "healthz_state": json.loads(hb).get("index_state") if hc == 200 else hc,
                    "projects_http": pc,
                    "tasks_http": tc,
                    "snapshot_http": sc0,
                }
            except Exception as exc:
                during_ok = {"error": str(exc)}

        while http_ms is not None and time.perf_counter() < dl:
            try:
                c, b = B._http_get(port, "/healthz", timeout=1.0)
                if c == 200:
                    hj = json.loads(b)
                    if hj.get("index_state") == "ready":
                        idx_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                        break
                    if hj.get("index_state") == "failed":
                        err = "index_state=failed"
                        break
            except Exception:
                pass
            time.sleep(0.15)

        if idx_ms is None and not err:
            err = f"index_ready timed out after {max_wait_s}s"

        if idx_ms is not None and expect_hits:
            ts0 = time.perf_counter()
            sc, sb = B._http_get(port, "/search?q=" + urllib.parse.quote("单实例保护基准") + "&limit=5", timeout=15.0)
            if sc == 200:
                s_hits = len(json.loads(sb).get("hits") or [])
                s_ms = round((time.perf_counter() - ts0) * 1000.0, 1)
            te0 = time.perf_counter()
            ec, eb = B._http_post(port, "/evidence/search", {"query": "autotrackneedle0", "limit": 5}, timeout=20.0)
            if ec == 200:
                ev_hits = int(json.loads(eb).get("total_hits") or 0)
                ev_ms = round((time.perf_counter() - te0) * 1000.0, 1)

        tel = json.loads(tel_file.read_text(encoding="utf-8")) if tel_file.is_file() else {}
        idx_db = vault / "search_index.db"
        return {
            "ok": idx_ms is not None and not err,
            "error": err,
            "http_ms": http_ms,
            "home_ms": home_ms,
            "tray_ms": (tel.get("marks") or {}).get("tray_visible_ms"),
            "idx_ms": idx_ms,
            "snaps": (tel.get("marks") or {}).get("index_snapshots"),
            "idx_db_kb": round(idx_db.stat().st_size / 1024.0, 1) if idx_db.exists() else 0.0,
            "search_ms": s_ms,
            "search_hits": s_hits,
            "evidence_ms": ev_ms,
            "evidence_hits": ev_hits,
            "during_rebuild": during_ok,
            "peak_rss_mb": round(peak_rss, 1),
            "steady_rss_mb": round(steady_rss, 1),
            "cpu_peak_pct": round(cpu_peak, 1),
        }
    finally:
        stop_m.set()
        B._kill_tree(proc.pid)
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
        mth.join(timeout=2)


def _stats(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    vs = [float(r[key]) for r in rows if isinstance(r.get(key), (int, float))]
    return {"median": round(statistics.median(vs), 1), "max": round(max(vs), 1), "values": vs} if vs else {"median": None, "max": None, "values": []}


def main() -> None:
    assert FINAL_EXE.is_file(), f"Missing {FINAL_EXE}"
    out: dict[str, Any] = {
        "exe": str(FINAL_EXE),
        "historical_gui_comparison": {
            "v0.19.1_gui_tray": "BLOCKED (lacks --isolated-test; hardcoded port 8791 probe & real session sync/quota scan forbidden on live host)",
            "v0.20.0_rc1_gui_tray": "BLOCKED (lacks --isolated-test; hardcoded port 8791 probe & real session sync/quota scan forbidden on live host)",
        },
        "scenarios": {},
    }
    with tempfile.TemporaryDirectory(prefix="cv_v0200_final_perf_") as td:
        base = Path(td)
        fh, ft = base / "home", base / "tmp"
        v_empty = base / "empty"
        v_empty.mkdir()
        v_1k = base / "v1k"
        B._seed_vault(v_1k, 1000, pad_kb=0, prebuild_index=True, mode="manual")
        v_6k = base / "v6k_cached"
        out["v6k_size_mb"] = B._seed_vault(v_6k, 6000, pad_kb=52, prebuild_index=True, mode="manual")
        v_6k_no = base / "v6k_noindex"
        B._seed_vault(v_6k_no, 6000, pad_kb=52, prebuild_index=False, mode="assisted")
        v_10k = base / "v10k"
        B._seed_vault(v_10k, 10000, pad_kb=0, prebuild_index=True, mode="manual")

        plan = [
            ("empty", v_empty, 2, False, False),
            ("v1k_cached_manual", v_1k, 2, False, True),
            ("v6k_300mb_cached_manual", v_6k, 3, False, True),
            ("v6k_300mb_missing_idx_assisted", v_6k_no, 3, True, True),
            ("v10k_cached_manual", v_10k, 2, False, True),
        ]
        pc = 19400
        for name, vp, rounds, is_cold, hits in plan:
            rs = []
            for ri in range(rounds):
                pc += 1
                if is_cold:
                    for suf in ("", "-wal", "-shm"):
                        f = vp / ("search_index.db" + suf)
                        if f.exists():
                            f.unlink()
                    assert not (vp / "search_index.db").exists()
                r = _run_round(FINAL_EXE, vp, pc, fh, ft, check_during_rebuild=is_cold, expect_hits=hits, max_wait_s=240.0)
                if is_cold:
                    r["pre_index_missing"] = True
                    assert (vp / "search_index.db").exists() and r["idx_db_kb"] > 0
                rs.append(r)
                print(f"[{name} r{ri+1}/{rounds}] ok={r['ok']} http={r['http_ms']}ms tray={r['tray_ms']}ms idx={r['idx_ms']}ms db={r['idx_db_kb']}KB s={r['search_ms']}ms({r['search_hits']}) rss={r['peak_rss_mb']}MB cpu={r['cpu_peak_pct']}% during={r['during_rebuild']}", flush=True)
            out["scenarios"][name] = {
                "all_ok": all(r["ok"] for r in rs),
                "http_ms": _stats(rs, "http_ms"),
                "tray_ms": _stats(rs, "tray_ms"),
                "idx_ms": _stats(rs, "idx_ms"),
                "search_ms": _stats(rs, "search_ms"),
                "evidence_ms": _stats(rs, "evidence_ms"),
                "peak_rss_mb": _stats(rs, "peak_rss_mb"),
                "raw_rounds": rs,
            }

        # Crash/interrupt recovery test: kill mid-rebuild on v6k_no, then restart cleanly
        pc += 1
        for suf in ("", "-wal", "-shm"):
            f = v_6k_no / ("search_index.db" + suf)
            if f.exists():
                f.unlink()
        env = B._iso_env(fh, ft)
        p_crash = subprocess.Popen(
            [str(FINAL_EXE), "--isolated-test", "--vault", str(v_6k_no), "--port", str(pc), "--no-browser", "--no-sync"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        time.sleep(2.5)
        B._kill_tree(p_crash.pid)
        try:
            p_crash.wait(timeout=4)
        except Exception:
            pass
        rec_round = _run_round(FINAL_EXE, v_6k_no, pc + 1, fh, ft, check_during_rebuild=False, expect_hits=True, max_wait_s=240.0)
        out["crash_interrupt_recovery"] = rec_round
        print(f"[crash_recovery] ok={rec_round['ok']} idx={rec_round['idx_ms']}ms s_hits={rec_round['search_hits']}", flush=True)

        # Single-instance 5x on FINAL_EXE
        prim_port = pc + 5
        env = B._iso_env(fh, ft)
        p_main = subprocess.Popen(
            [str(FINAL_EXE), "--isolated-test", "--vault", str(v_1k), "--port", str(prim_port), "--no-browser", "--no-sync"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        si = []
        try:
            for _ in range(100):
                try:
                    if B._http_get(prim_port, "/healthz", timeout=0.5)[0] == 200:
                        break
                except Exception:
                    time.sleep(0.05)
            for i in range(5):
                st = ft / f"fsi_{i}.json"
                rr = subprocess.run(
                    [str(FINAL_EXE), "--isolated-test", "--vault", str(v_1k), "--port", str(prim_port), "--no-browser", "--no-sync", "--telemetry", str(st)],
                    env=env, timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                tdat = json.loads(st.read_text(encoding="utf-8")) if st.is_file() else {}
                si.append({"attempt": i + 1, "rc": rr.returncode, "primary": (tdat.get("marks") or {}).get("single_instance_primary")})
        finally:
            B._kill_tree(p_main.pid)
        out["single_instance_5x"] = si
        out["manual_6k_events"] = len(AT.list_work_events(v_6k)["events"])

    OUT_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"FINAL_PERF_DONE -> {OUT_PATH}")


if __name__ == "__main__":
    main()
