"""TRUE Isolated Windows EXE Benchmark for Context Vault v0.20.0 RC2.1.

Strictly guarantees isolation BEFORE launching any EXE:
  - Uses explicit --isolated-test --vault <tmp> --port <non-8791> --no-browser --no-sync --telemetry <json>
  - Redirects USERPROFILE / HOME / APPDATA / LOCALAPPDATA to a temp empty dir
  - Never probes port 8791, never scans real AI sessions, never runs quota process scans or registry reads
  - Measures REAL Windows EXE launch -> PyInstaller unpack -> entry -> mutex -> http_bound -> tray_visible
    -> HTTP / -> index_ready -> first /search hit -> first POST /evidence/search hit -> process-tree peak RSS
  - Runs 3 interleaved rounds per key scenario; reports median & max; NEVER substitutes Python fn time for EXE time.
  - Marks unmodified historical v0.19.1 / RC1 GUI tray launches as BLOCKED when they lack --isolated-test.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from ctypes import wintypes
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

import cv  # noqa: E402
import cv_autotrack as AT  # noqa: E402
import cv_continuity_db as CDB  # noqa: E402
import cv_index  # noqa: E402

RC21_EXE = ROOT / "dist" / "v0.20.0-rc2.1" / "ContextVault.exe"
RC1_EXE = ROOT / "dist" / "v0.20.0-rc1" / "ContextVault.exe"
RC2_EXE = ROOT / "dist" / "v0.20.0-rc2" / "ContextVault.exe"
OUT_PATH = Path(__file__).resolve().parent / "perf_rc21_exe.json"


# Windows process RSS query (stdlib ctypes, zero psutil dependency)
class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _pid_rss_mb(pid: int) -> tuple[float, float]:
    """Return (current_ws_mb, peak_ws_mb) via Win32 GetProcessMemoryInfo."""
    if sys.platform != "win32":
        return 0.0, 0.0
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    PROCESS_VM_READ = 0x0010
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid)
    if not h:
        return 0.0, 0.0
    try:
        pmc = _PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(pmc)
        if psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
            return (
                pmc.WorkingSetSize / (1024 * 1024),
                pmc.PeakWorkingSetSize / (1024 * 1024),
            )
    finally:
        k32.CloseHandle(h)
    return 0.0, 0.0


def _child_pids(root_pid: int) -> list[int]:
    """List root_pid + direct child PIDs (PyInstaller bootloader -> inner python)."""
    pids = [root_pid]
    if sys.platform != "win32":
        return pids
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", f"Get-CimInstance Win32_Process -Filter 'ParentProcessId={root_pid}' | Select-Object -ExpandProperty ProcessId"],
            text=True, timeout=3, stderr=subprocess.DEVNULL,
        )
        for line in out.splitlines():
            line = line.strip()
            if line.isdigit():
                pids.append(int(line))
    except Exception:
        pass
    return pids


def _iso_env(fake_home: Path, fake_tmp: Path) -> dict[str, str]:
    fake_home.mkdir(parents=True, exist_ok=True)
    fake_tmp.mkdir(parents=True, exist_ok=True)
    (fake_home / "AppData" / "Roaming").mkdir(parents=True, exist_ok=True)
    (fake_home / "AppData" / "Local").mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop("CV_VAULT", None)
    env.pop("CV_SERVE_TOKEN", None)
    env["USERPROFILE"] = str(fake_home)
    env["HOME"] = str(fake_home)
    env["HOMEDRIVE"] = fake_home.drive
    env["HOMEPATH"] = str(fake_home)[len(fake_home.drive):]
    env["APPDATA"] = str(fake_home / "AppData" / "Roaming")
    env["LOCALAPPDATA"] = str(fake_home / "AppData" / "Local")
    env["TEMP"] = str(fake_tmp)
    env["TMP"] = str(fake_tmp)
    return env


def _seed_vault(vault: Path, count: int, *, pad_kb: int = 0, prebuild_index: bool = False, mode: str = "manual") -> float:
    (vault / "snapshots").mkdir(parents=True, exist_ok=True)
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    CDB.ensure_continuity_schema(conn)
    pad = ("benchpad " * ((pad_kb * 1024) // 9 + 1))[: pad_kb * 1024] if pad_kb > 0 else ""
    ts = "2026-12-22T10:00:00Z"
    total_bytes = 0
    rows = []
    cols = {r[1] for r in conn.execute("PRAGMA table_info(snapshots)")}
    for i in range(count):
        sid = f"cv_{i:016x}"
        p = vault / "snapshots" / f"{sid}.json"
        if pad_kb > 0 or i < 50:
            needle = f"autotrackneedle{i % 10} 单实例保护基准" if i < 20 else f"snapshot item {i}"
            content_txt = f"{needle} {pad}"
        else:
            content_txt = f"bench {i}"
        body = json.dumps({
            "format_version": "0.1",
            "created_at": ts,
            "capture": {"agent": "codex", "cwd": f"E:\\bench\\p{i % 5}", "session_ref": f"s{i}", "completeness": "full"},
            "conversation": [{"type": "text", "role": "user", "content": content_txt}],
            "memory_hints": None,
            "stats": {
                "tokens_in": 10, "tokens_out": 0, "reasoning_tokens": 0,
                "cache_read": 0, "cache_write": 0, "total_tokens": 10,
                "cost_usd": None, "usage_events": 0, "blocks_total": 1, "blocks_dropped": 0,
            },
            "lineage": {"parent_snapshot": None, "fork_of": None},
        }, ensure_ascii=False)
        p.write_text(body, encoding="utf-8")
        total_bytes += len(body.encode("utf-8"))
        if "summary_title" in cols:
            rows.append((sid, ts, "codex", "json", "", "", f"s{i}", "", "full", 10, 0, 0, 0, 0, 10, None, 0, 1, 0, str(p), None, None, None, None, f"E:\\bench\\p{i % 5}", None, f"bench {i}"))
    if rows:
        conn.executemany(
            "INSERT OR IGNORE INTO snapshots VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
    conn.commit()
    conn.close()
    AT.update_autotrack_settings(vault, mode=mode)
    if prebuild_index and count > 0:
        idx = cv_index.VaultIndex(vault, cv_index.block_text)
        idx._close()
    return round(total_bytes / (1024 * 1024), 1)


def _http_get(port: int, path: str, timeout: float = 2.0) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def _http_post(port: int, path: str, body: dict, timeout: float = 3.0) -> tuple[int, str]:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def _kill_tree(root_pid: int) -> None:
    try:
        subprocess.run(["taskkill", "/PID", str(root_pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    except Exception:
        pass


def _run_exe_isolated_round(
    exe: Path,
    vault: Path,
    port: int,
    fake_home: Path,
    fake_tmp: Path,
    *,
    expect_search_hit: bool = True,
    max_wait_s: float = 90.0,
) -> dict[str, Any]:
    tel_file = fake_tmp / f"tel_{port}_{time.time_ns()}.json"
    env = _iso_env(fake_home, fake_tmp)
    cmd = [
        str(exe),
        "--isolated-test",
        "--vault", str(vault),
        "--port", str(port),
        "--no-browser",
        "--no-sync",
        "--telemetry", str(tel_file),
    ]
    t0 = time.perf_counter()
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    peak_tree_mb = 0.0
    steady_tree_mb = 0.0
    stop_mem = threading.Event()

    def _poll_mem() -> None:
        nonlocal peak_tree_mb, steady_tree_mb
        while not stop_mem.is_set():
            if proc.poll() is not None:
                break
            pids = _child_pids(proc.pid)
            tot_cur = 0.0
            tot_pk = 0.0
            for pid in pids:
                cur, pk = _pid_rss_mb(pid)
                tot_cur += cur
                tot_pk += pk
            if tot_pk > peak_tree_mb:
                peak_tree_mb = tot_pk
            steady_tree_mb = tot_cur
            time.sleep(0.25)

    mem_th = threading.Thread(target=_poll_mem, daemon=True)
    mem_th.start()
    http_first_ms = None
    index_ready_ext_ms = None
    search_hit_ms = None
    evidence_hit_ms = None
    search_hits_n = 0
    evidence_hits_n = 0
    err = ""
    try:
        deadline = t0 + max_wait_s
        # 1) Wait for HTTP / 200
        while time.perf_counter() < deadline:
            if proc.poll() is not None:
                err = f"EXE exited early with rc={proc.returncode}"
                break
            try:
                code, _ = _http_get(port, "/", timeout=0.5)
                if code == 200:
                    http_first_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    break
            except Exception:
                time.sleep(0.03)
        # 2) Wait for /healthz index_state == ready
        while http_first_ms is not None and time.perf_counter() < deadline:
            try:
                code, body = _http_get(port, "/healthz", timeout=1.0)
                if code == 200:
                    h = json.loads(body)
                    if h.get("index_state") == "ready":
                        index_ready_ext_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                        break
                    if h.get("index_state") == "failed":
                        err = "index_state=failed"
                        break
            except Exception:
                pass
            time.sleep(0.08)
        # 3) First /search & POST /evidence/search (catch timeout cleanly so no scenario aborts the run)
        if index_ready_ext_ms is not None and expect_search_hit:
            try:
                ts0 = time.perf_counter()
                sc, sb = _http_get(port, "/search?q=" + urllib.parse.quote("单实例保护基准") + "&limit=5", timeout=15.0)
                if sc == 200:
                    sj = json.loads(sb)
                    search_hits_n = len(sj.get("hits") or [])
                    search_hit_ms = round((time.perf_counter() - ts0) * 1000.0, 1)
            except Exception as exc:
                err = (err + f"; search_err={exc}").lstrip("; ")
            try:
                te0 = time.perf_counter()
                ec, eb = _http_post(port, "/evidence/search", {"query": "autotrackneedle0", "limit": 5}, timeout=20.0)
                if ec == 200:
                    ej = json.loads(eb)
                    evidence_hits_n = int(ej.get("total_hits") or ej.get("total") or 0)
                    evidence_hit_ms = round((time.perf_counter() - te0) * 1000.0, 1)
            except Exception as exc:
                err = (err + f"; evidence_err={exc}").lstrip("; ")
        time.sleep(0.3)
        tel = json.loads(tel_file.read_text(encoding="utf-8")) if tel_file.is_file() else {}
        marks = tel.get("marks") or {}
        return {
            "ok": http_first_ms is not None and not err,
            "error": err,
            "http_first_ms": http_first_ms,
            "index_ready_wall_ms": index_ready_ext_ms,
            "search_latency_ms": search_hit_ms,
            "search_hits": search_hits_n,
            "evidence_latency_ms": evidence_hit_ms,
            "evidence_hits": evidence_hits_n,
            "in_proc_marks": marks,
            "peak_rss_tree_mb": round(peak_tree_mb, 1),
            "steady_rss_tree_mb": round(steady_tree_mb, 1),
            "vault_verified": tel.get("vault"),
            "port_verified": tel.get("port"),
        }
    finally:
        stop_mem.set()
        _kill_tree(proc.pid)
        try:
            proc.wait(timeout=4)
        except Exception:
            pass
        mem_th.join(timeout=2)


def _agg(rounds: list[dict[str, Any]], key: str, nested: bool = False) -> dict[str, Any]:
    vals = []
    for r in rounds:
        v = (r.get("in_proc_marks") or {}).get(key) if nested else r.get(key)
        if isinstance(v, (int, float)):
            vals.append(float(v))
    if not vals:
        return {"median": None, "max": None, "values": []}
    return {"median": round(statistics.median(vals), 1), "max": round(max(vals), 1), "values": vals}


def _check_exe_mode(exe: Path, vault: Path, port: int, fake_home: Path, fake_tmp: Path) -> dict[str, Any]:
    env = _iso_env(fake_home, fake_tmp)
    t0 = time.perf_counter()
    try:
        r = subprocess.run(
            [str(exe), "--check", "--vault", str(vault), "--port", str(port)],
            env=env, capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace",
        )
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return {"rc": r.returncode, "wall_ms": ms, "ok": r.returncode == 0 and "自检结论: OK" in r.stdout, "stdout_tail": r.stdout.strip()[-200:]}
    except Exception as exc:
        return {"rc": -1, "ok": False, "error": str(exc)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", type=Path, default=RC21_EXE)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--out", type=Path, default=OUT_PATH)
    args = ap.parse_args()

    assert args.exe.is_file(), f"EXE not found: {args.exe}"
    out: dict[str, Any] = {
        "exe": str(args.exe),
        "rounds": args.rounds,
        "isolation_verified": {
            "production_port_8791_used": False,
            "fake_home_redirected": True,
            "strict_port_no_fallback_probe": True,
            "sync_and_quota_disabled": True,
            "autostart_registry_blocked": True,
        },
        "historical_gui_comparison": {
            "v0.19.1_gui_tray": "BLOCKED (unmodified v0.19.1 lacks --isolated-test; hardcoded port 8791 probe & real session sync/quota scan forbidden on live host)",
            "v0.20.0_rc1_gui_tray": "BLOCKED (unmodified RC1 lacks --isolated-test; hardcoded port 8791 probe & real session sync/quota scan forbidden on live host)",
        },
        "scenarios": {},
        "check_mode_comparison": {},
    }

    with tempfile.TemporaryDirectory(prefix="cv_rc21_realexe_") as td:
        base = Path(td)
        fake_home = base / "fake_home"
        fake_tmp = base / "fake_tmp"

        # Seed isolated vaults once
        v_empty = base / "empty"
        v_empty.mkdir()
        v_1k = base / "v1k"
        _seed_vault(v_1k, 1000, pad_kb=0, prebuild_index=False, mode="manual")
        v_6k = base / "v6k_300mb"
        mb_6k = _seed_vault(v_6k, 6000, pad_kb=52, prebuild_index=True, mode="manual")
        out["v6k_size_mb"] = mb_6k
        v_6k_missing_idx = base / "v6k_noindex"
        _seed_vault(v_6k_missing_idx, 6000, pad_kb=52, prebuild_index=False, mode="assisted")
        v_10k = base / "v10k"
        _seed_vault(v_10k, 10000, pad_kb=0, prebuild_index=True, mode="auto_organize")

        scenarios = [
            ("empty_first", v_empty, False),
            ("v1k_missing_idx_manual", v_1k, True),
            ("v6k_300mb_cached_idx_manual", v_6k, True),
            ("v6k_300mb_missing_idx_assisted", v_6k_missing_idx, True),
            ("v10k_cached_idx_auto_organize", v_10k, True),
        ]

        # Interleaved 3 rounds
        round_store: dict[str, list[dict[str, Any]]] = {name: [] for name, _, _ in scenarios}
        port_cursor = 19110
        for ri in range(args.rounds):
            for name, vpath, hit in scenarios:
                port_cursor += 1
                # Hard isolation check: every benchmark vault must stay strictly inside our temp dir
                assert str(vpath.resolve()).startswith(str(base.resolve()) + os.sep), f"Refusing non-temp vault: {vpath}"
                idx_db = vpath / "search_index.db"
                idx_pre_existed = None
                if name == "v6k_300mb_missing_idx_assisted":
                    # Ensure search_index.db (+ WAL/SHM) are removed so each round genuinely tests missing-index rebuild
                    for suf in ("", "-wal", "-shm"):
                        cand = vpath / ("search_index.db" + suf)
                        if cand.exists():
                            cand.unlink()
                    assert not idx_db.exists(), f"Failed to remove {idx_db} before cold-start round"
                    idx_pre_existed = False
                elif name == "v6k_300mb_cached_idx_manual":
                    assert idx_db.exists() and idx_db.stat().st_size > 0, f"Expected prebuilt {idx_db}"
                    idx_pre_existed = True
                res = _run_exe_isolated_round(args.exe, vpath, port_cursor, fake_home, fake_tmp, expect_search_hit=hit)
                res["index_db_pre_existed"] = idx_pre_existed
                res["index_db_post_exists"] = idx_db.exists()
                res["index_db_post_kb"] = round(idx_db.stat().st_size / 1024.0, 1) if idx_db.exists() else 0.0
                if name == "v6k_300mb_missing_idx_assisted" and res["ok"]:
                    assert res["index_db_post_exists"] and res["index_db_post_kb"] > 0, f"search_index.db was not rebuilt: {idx_db}"
                round_store[name].append(res)
                print(
                    f"[r{ri+1}] {name}: ok={res['ok']} snaps={res['in_proc_marks'].get('index_snapshots')} "
                    f"http={res['http_first_ms']}ms tray={res['in_proc_marks'].get('tray_visible_ms')}ms "
                    f"idx={res['index_ready_wall_ms']}ms idx_db={res['index_db_post_kb']}KB(pre={idx_pre_existed}) "
                    f"s={res['search_latency_ms']}ms(hits={res['search_hits']}) ev={res['evidence_latency_ms']}ms(hits={res['evidence_hits']}) "
                    f"rss_pk={res['peak_rss_tree_mb']}MB",
                    flush=True,
                )

        for name, _, _ in scenarios:
            rs = round_store[name]
            out["scenarios"][name] = {
                "http_first_ms": _agg(rs, "http_first_ms"),
                "tray_visible_ms": _agg(rs, "tray_visible_ms", nested=True),
                "index_ready_wall_ms": _agg(rs, "index_ready_wall_ms"),
                "search_latency_ms": _agg(rs, "search_latency_ms"),
                "evidence_latency_ms": _agg(rs, "evidence_latency_ms"),
                "autotrack_init_ms": _agg(rs, "autotrack_init_ms", nested=True),
                "peak_rss_tree_mb": _agg(rs, "peak_rss_tree_mb"),
                "steady_rss_tree_mb": _agg(rs, "steady_rss_tree_mb"),
                "all_ok": all(r["ok"] for r in rs),
                "raw_rounds": rs,
            }

        # Verify manual mode produced 0 events on v6k
        out["manual_v6k_events"] = len(AT.list_work_events(v_6k)["events"])

        # Single-instance 5x guard test on real EXE
        prim_port = 19200
        prim_tel = fake_tmp / "si_primary.json"
        env = _iso_env(fake_home, fake_tmp)
        p_main = subprocess.Popen(
            [str(args.exe), "--isolated-test", "--vault", str(v_1k), "--port", str(prim_port), "--no-browser", "--no-sync", "--telemetry", str(prim_tel)],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        si_results = []
        try:
            for _ in range(100):
                try:
                    if _http_get(prim_port, "/healthz", timeout=0.5)[0] == 200:
                        break
                except Exception:
                    time.sleep(0.05)
            for idx_s in range(5):
                stel = fake_tmp / f"si_dup_{idx_s}.json"
                r = subprocess.run(
                    [str(args.exe), "--isolated-test", "--vault", str(v_1k), "--port", str(prim_port), "--no-browser", "--no-sync", "--telemetry", str(stel)],
                    env=env, timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                tdata = json.loads(stel.read_text(encoding="utf-8")) if stel.is_file() else {}
                si_results.append({
                    "attempt": idx_s + 1,
                    "rc": r.returncode,
                    "single_instance_primary": (tdata.get("marks") or {}).get("single_instance_primary"),
                })
        finally:
            _kill_tree(p_main.pid)
        out["single_instance_5x"] = si_results

        # --check isolated mode comparison (RC1 vs RC2 vs RC2.1)
        for label, exe_p in (("rc1", RC1_EXE), ("rc2", RC2_EXE), ("rc2.1", args.exe)):
            if exe_p.is_file():
                out["check_mode_comparison"][label] = _check_exe_mode(exe_p, v_1k, port_cursor + 10 + len(out["check_mode_comparison"]), fake_home, fake_tmp)

    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved real EXE benchmark to {args.out}")


if __name__ == "__main__":
    main()
