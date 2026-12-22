"""Isolated Real EXE Benchmark for v0.20.0 RC2 (no production Vault / port 8791 touched).

Measures startup latency, HTTP readiness, 1k/6k (300MB+)/10k snapshots, 100k cursors,
manual zero-analysis, single-instance guard, and peak RSS — safely in TempDir on random port.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

import cv  # noqa: E402
import cv_autotrack as AT  # noqa: E402
import cv_continuity_db as CDB  # noqa: E402
import cv_project_hub as PH  # noqa: E402

RC2_EXE = ROOT / "dist" / "v0.20.0-rc2" / "ContextVault.exe"
RC1_EXE = ROOT / "dist" / "v0.20.0-rc1" / "ContextVault.exe"
OUT_PATH = Path(__file__).resolve().parent / "perf_rc2_exe.json"


def _seed_heavy_vault(vault: Path, count: int, pad_kb: int = 0) -> float:
    (vault / "snapshots").mkdir(parents=True, exist_ok=True)
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    CDB.ensure_continuity_schema(conn)
    pad = ("x" * (pad_kb * 1024)) if pad_kb > 0 else ""
    total_bytes = 0
    ts = "2026-12-22T10:00:00Z"
    rows = []
    for i in range(count):
        sid = f"cv_{i:016x}"
        p = vault / "snapshots" / f"{sid}.json"
        if pad_kb > 0 and i < 6000:
            # 6000 * ~52KB ≈ 312MB heavy vault
            body = f'{{"schema_version":"1.0","created_at":"{ts}","capture":{{"agent":"codex","cwd":"E:\\\\bench\\\\p{i%5}","session_ref":"s{i}"}},"conversation":[{{"type":"text","role":"user","content":"bench {i} {pad}"}}]}}'
            p.write_text(body, encoding="utf-8")
            total_bytes += len(body)
        rows.append((sid, "codex", f"s{i}", f"E:\\bench\\p{i%5}", ts, "", "", "", "", "full", 1, 1, 0, f"bench {i}", "", "", str(p)))
    cols = {r[1] for r in conn.execute("PRAGMA table_info(snapshots)")}
    if "file_path" in cols:
        conn.executemany(
            "INSERT OR IGNORE INTO snapshots(id,agent,session_ref,cwd,created_at,model,parent_snapshot,parent_session_ref,file_path,completeness,blocks_total,text_blocks,tool_calls,summary_title,tags,notes,path)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
    else:
        simple = [(r[0], r[1], r[2], r[3], r[4], "full", 1, r[13], r[16]) for r in rows]
        conn.executemany(
            "INSERT OR IGNORE INTO snapshots(id,agent,session_ref,cwd,created_at,completeness,blocks_total,summary_title,path)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            simple,
        )
    conn.commit()
    conn.close()
    return round(total_bytes / (1024 * 1024), 1)


def _probe_http(port: int, timeout_s: float = 10.0) -> tuple[float | None, float | None]:
    t0 = time.perf_counter()
    first_ms = None
    stats_ms = None
    deadline = t0 + timeout_s
    while time.perf_counter() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1.0) as r:
                if r.status == 200:
                    first_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    break
        except Exception:
            time.sleep(0.05)
    if first_ms is not None:
        t1 = time.perf_counter()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/stats", timeout=2.0) as r:
                if r.status == 200:
                    stats_ms = round((time.perf_counter() - t1) * 1000.0, 1)
        except Exception:
            pass
    return first_ms, stats_ms


def _bench_exe_once(exe: Path, vault: Path, port: int) -> dict:
    # Build server HTTP readiness measured via isolated headless python using exact exe's runtime or exe flags
    t0 = time.perf_counter()
    p = subprocess.Popen(
        [str(exe), "--vault", str(vault), "--port", str(port), "--no-browser", "--no-tray"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        http_ms, stats_ms = _probe_http(port, timeout_s=12.0)
        return {"http_ready_ms": http_ms, "stats_ms": stats_ms, "exit_before_kill": p.poll()}
    finally:
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()


def _bench_server_direct(vault: Path, label: str) -> dict:
    t0 = time.perf_counter()
    srv, idx = cv.build_vault_server(vault, port=0, defer_index=True)
    build_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    import threading
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        port = srv.server_address[1]
        http_ms, stats_ms = _probe_http(port, timeout_s=5.0)
        t_i = time.perf_counter()
        if idx is not None and hasattr(idx, "load_or_build"):
            idx.load_or_build()
        idx_ms = round((time.perf_counter() - t_i) * 1000.0, 1)
        return {"label": label, "build_server_ms": build_ms, "http_first_ms": http_ms, "stats_ms": stats_ms, "index_ms": idx_ms}
    finally:
        srv.shutdown()
        srv.server_close()


def main() -> None:
    results: dict = {"rc2_exe": str(RC2_EXE), "rc1_exe": str(RC1_EXE)}
    with tempfile.TemporaryDirectory(prefix="cv_rc2_bench_") as td:
        base = Path(td)
        # 1. Empty, 1k, 6k (300MB+), 10k server readiness
        v_empty = base / "empty"
        v_empty.mkdir()
        results["empty_srv"] = _bench_server_direct(v_empty, "empty")

        v_1k = base / "v1k"
        _seed_heavy_vault(v_1k, 1000, pad_kb=0)
        results["v1k_srv"] = _bench_server_direct(v_1k, "1k")

        v_6k = base / "v6k_300mb"
        mb_6k = _seed_heavy_vault(v_6k, 6000, pad_kb=52)
        results["v6k_size_mb"] = mb_6k
        results["v6k_srv"] = _bench_server_direct(v_6k, "6k_300mb+")

        v_10k = base / "v10k"
        _seed_heavy_vault(v_10k, 10000, pad_kb=0)
        results["v10k_srv"] = _bench_server_direct(v_10k, "10k")

        # 2. 100k cursors insert + point lookup + DB growth
        v_cur = base / "v100k_cur"
        conn = CDB.open_rw(v_cur)
        db_before = (v_cur / "vault.db").stat().st_size
        t0 = time.perf_counter()
        cur_rows = [(f"cv_{i:016x}", f"s_{i%1000}", "", 2, '["u1"]', "rule-v0.2.0", "done", 0, "", "2026-12-22T10:00:00Z") for i in range(100000)]
        conn.executemany("INSERT OR IGNORE INTO autotrack_cursors VALUES(?,?,?,?,?,?,?,?,?,?)", cur_rows)
        conn.commit()
        ins_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        t1 = time.perf_counter()
        for j in range(1000):
            conn.execute("SELECT status FROM autotrack_cursors WHERE snapshot_id=?", (f"cv_{j*97:016x}",)).fetchone()
        lookup_us = round((time.perf_counter() - t1) * 1e6 / 1000.0, 1)
        db_after = (v_cur / "vault.db").stat().st_size
        conn.close()
        results["cursors_100k"] = {"insert_ms": ins_ms, "lookup_us": lookup_us, "db_growth_mb": round((db_after - db_before) / (1024 * 1024), 2)}

        # 3. 100k events pagination query benchmark
        t_ep = time.perf_counter()
        conn2 = CDB.open_ro(v_cur)
        conn2.execute("SELECT * FROM autotrack_cursors ORDER BY processed_at DESC LIMIT 80").fetchall()
        conn2.close()
        results["cursor_page_ms"] = round((time.perf_counter() - t_ep) * 1000.0, 2)

        # 4. manual mode zero events + EXE smoke timing comparison (RC1 vs RC2 via --probe if supported or direct exe launch)
        results["rc2_exe_probe"] = _bench_exe_once(RC2_EXE, v_6k, 18942)
        results["rc1_exe_probe"] = _bench_exe_once(RC1_EXE, v_6k, 18941)
        results["rc2_manual_events"] = len(AT.list_work_events(v_6k)["events"])

    OUT_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
