"""Interleaved performance regression benchmark: v0.20.0 RC1 vs v0.19.1 (effb7c5).

All Vaults are 100% isolated synthetic temporary directories. Never touches E:\\context-vault,
port 8791, or personal Vault. Uses a temporary detached git worktree for v0.19.1 and cleans it up.
"""
from __future__ import annotations

import gc
import json
import shutil
import subprocess
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
V0191_SHA = "effb7c53bd73614a5dd68adb913e80f90f137fa6"
OUT_PATH = HERE / "perf_vs_v0191.json"


def _make_synthetic_vault(vault: Path, n_snaps: int) -> list[str]:
    sys.path.insert(0, str(ROOT / "tools"))
    import cv
    snaps_dir = vault / "snapshots"
    snaps_dir.mkdir(parents=True, exist_ok=True)
    conn = cv.db(vault)
    try:
        conn.executescript(cv.SCHEMA)
        sample_ids: list[str] = []
        rows = []
        for i in range(n_snaps):
            sid = f"cv_pf_{i:08x}"
            ts = f"2026-12-{(i % 20) + 1:02d}T{(i % 24):02d}:{(i % 60):02d}:00Z"
            cwd = f"E:\\synth\\proj_{i % 6}"
            p = snaps_dir / f"{sid}.json"
            if i < 20:
                env = cv.build_envelope({
                    "capture": {"agent": "codex", "cwd": cwd, "session_ref": f"s_{i // 3}", "completeness": "full"},
                    "conversation": [
                        {"type": "text", "role": "user", "content": f"帮我优化模块 {i} 的缓存查询延迟", "ts": ts},
                        {"type": "text", "role": "assistant", "content": f"已完成模块 {i} 的初版优化，压测尚未跑完。", "ts": ts},
                    ],
                    "stats": cv.zero_stats(),
                })
                env["created_at"] = ts
                sid = cv.snapshot_id(env)
                p = snaps_dir / f"{sid}.json"
                p.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
                cv.register_snapshot(conn, env, sid, p)
                sample_ids.append(sid)
            else:
                rows.append((sid, ts, "codex", "codex-rollout", "", "", f"s_{i // 3}", "", "full", 0, 0, 0, 0, 0, 0, 0.0, 0, 2, 0, str(p), "", "", "", "", cwd, "", f"Synthetic task {i}"))
        if rows:
            conn.executemany(
                "INSERT OR IGNORE INTO snapshots VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                rows,
            )
        conn.commit()
        return sample_ids
    finally:
        conn.close()


def _probe_subprocess(tools_dir: Path, vault: Path, mode: str, defer: bool, sample_ids: list[str]) -> dict[str, Any]:
    code = r"""
import json, sys, threading, time, tracemalloc, urllib.request
from pathlib import Path

tools_dir = sys.argv[1]
vault = Path(sys.argv[2])
mode = sys.argv[3]
defer = sys.argv[4] == "1"
sample_ids = json.loads(sys.argv[5])
sys.path.insert(0, tools_dir)

t0 = time.perf_counter()
import cv
t_import = (time.perf_counter() - t0) * 1000.0

t1 = time.perf_counter()
_srv_res = cv.build_vault_server(vault, 0, token=None, defer_index=defer)
srv = _srv_res[0] if isinstance(_srv_res, tuple) else _srv_res
port = srv.server_address[1]
t_srv = (time.perf_counter() - t1) * 1000.0

th = threading.Thread(target=srv.serve_forever, daemon=True)
th.start()
try:
    t2 = time.perf_counter()
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10) as r:
        r.read()
    t_http_root = (time.perf_counter() - t2) * 1000.0

    t3 = time.perf_counter()
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/stats", timeout=10) as r:
        r.read()
    t_http_stats = (time.perf_counter() - t3) * 1000.0

    if defer:
        # 异步模式下确认服务先响应，再触发索引加载
        t_idx0 = time.perf_counter()
        srv.load_index()
        t_idx = round((time.perf_counter() - t_idx0) * 1000.0, 2)
    else:
        t_idx = 0.0
finally:
    srv.shutdown()
    srv.server_close()
    th.join(timeout=2)

out = {
    "version": cv.VERSION,
    "defer_index": defer,
    "import_ms": round(t_import, 2),
    "build_server_ms": round(t_srv, 2),
    "http_root_ms": round(t_http_root, 2),
    "http_stats_ms": round(t_http_stats, 2),
    "load_index_ms": t_idx,
}

if mode in ("manual", "assisted") and cv.VERSION.startswith("0.20"):
    import cv_autotrack as AT
    if mode == "manual":
        AT.update_autotrack_settings(vault, mode="manual")
        t_a = time.perf_counter()
        enq = AT.enqueue_snapshots(vault, sample_ids[:10])
        proc = AT.process_queue_batch(vault, max_items=10, yield_sec=0.0)
        out["autotrack_ms"] = round((time.perf_counter() - t_a) * 1000.0, 2)
        out["enqueued"] = enq
        out["events_added"] = proc.get("events_added", 0)
    else:
        AT.update_autotrack_settings(vault, mode="assisted")
        db_file = vault / "vault.db"
        db_before = db_file.stat().st_size if db_file.exists() else 0
        tracemalloc.start()
        t_a = time.perf_counter()
        AT.enqueue_snapshots(vault, sample_ids[:10])
        proc = AT.process_queue_batch(vault, max_items=10, yield_sec=0.0)
        t_first = (time.perf_counter() - t_a) * 1000.0
        AT.enqueue_snapshots(vault, sample_ids[:10])
        proc2 = AT.process_queue_batch(vault, max_items=10, yield_sec=0.0)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        db_after = db_file.stat().st_size if db_file.exists() else 0
        out["autotrack_first_ms"] = round(t_first, 2)
        out["autotrack_events"] = proc.get("events_added", 0)
        out["resync_new_events"] = proc2.get("events_added", 0)
        out["peak_mem_kb"] = round(peak / 1024.0, 1)
        out["db_delta_kb"] = round((db_after - db_before) / 1024.0, 1)
print(json.dumps(out))
"""
    r = subprocess.run(
        [sys.executable, "-c", code, str(tools_dir), str(vault), mode, "1" if defer else "0", json.dumps(sample_ids)],
        capture_output=True, text=True, timeout=60,
    )
    if r.returncode != 0:
        raise RuntimeError(f"probe failed ({tools_dir}, {mode}):\n{r.stderr[-800:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def _bench_100k_cursors() -> dict[str, Any]:
    sys.path.insert(0, str(ROOT / "tools"))
    import cv_continuity_db as CDB

    with tempfile.TemporaryDirectory(prefix="cv_100k_") as td:
        vault = Path(td) / "v"
        vault.mkdir()
        conn = CDB.open_rw(vault)
        try:
            CDB.ensure_continuity_schema(conn)
            db_file = vault / "vault.db"
            base_bytes = db_file.stat().st_size if db_file.exists() else 0
            t0 = time.perf_counter()
            rows = [
                (f"cv_{i:08x}", f"s_{i // 5}", f"cv_{i-1:08x}" if i > 0 else "", i % 30, '["u1","u2"]', "rule-v0.2.0", "skipped_legacy", 0, "", "2026-12-22T00:00:00Z")
                for i in range(100000)
            ]
            conn.executemany("INSERT INTO autotrack_cursors VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
            conn.commit()
            insert_ms = (time.perf_counter() - t0) * 1000.0
            t1 = time.perf_counter()
            for k in range(500):
                conn.execute("SELECT last_block_idx, status FROM autotrack_cursors WHERE snapshot_id=?", (f"cv_{(k * 197) % 100000:08x}",)).fetchone()
            lookup_us = ((time.perf_counter() - t1) * 1_000_000.0) / 500.0
            conn.close()
            size_mb = (db_file.stat().st_size - base_bytes) / (1024.0 * 1024.0)
            return {
                "cursors": 100000,
                "insert_ms": round(insert_ms, 1),
                "lookup_us": round(lookup_us, 1),
                "db_delta_mb": round(size_mb, 2),
            }
        finally:
            try:
                conn.close()
            except Exception:
                pass


def _bench_crash_and_memory() -> dict[str, Any]:
    sys.path.insert(0, str(ROOT / "tools"))
    import cv_autotrack as AT
    import cv_continuity_db as CDB

    with tempfile.TemporaryDirectory(prefix="cv_mem_") as td:
        vault = Path(td) / "v"
        sids = _make_synthetic_vault(vault, 60)
        AT.update_autotrack_settings(vault, mode="assisted")
        AT.enqueue_snapshots(vault, sids[:10])
        conn = CDB.open_rw(vault)
        conn.execute("UPDATE autotrack_queue SET status='running', attempts=1 WHERE snapshot_id=?", (sids[0],))
        conn.commit()
        conn.close()
        rec = AT.recover_stale_running(vault)
        proc = AT.process_queue_batch(vault, max_items=15, yield_sec=0.0)
        gc.collect()
        tracemalloc.start()
        snap_mems = []
        for _ in range(10):
            AT.enqueue_snapshots(vault, sids[:10])
            AT.process_queue_batch(vault, max_items=10, yield_sec=0.0)
            cur_m, _pk = tracemalloc.get_traced_memory()
            snap_mems.append(round(cur_m / 1024.0, 1))
        tracemalloc.stop()
        return {
            "crash_recovered": rec,
            "done_after_recovery": proc["done"],
            "events_added": proc["events_added"],
            "mem_kb_10_cycles": snap_mems,
            "mem_growth_kb": round(snap_mems[-1] - snap_mems[0], 1),
        }


def main() -> None:
    tmp_wt = Path(tempfile.gettempdir()) / "cv_v0191_bench_wt"
    if tmp_wt.exists():
        subprocess.run(["git", "-C", str(ROOT), "worktree", "remove", "--force", str(tmp_wt)], check=False)
    subprocess.run(["git", "-C", str(ROOT), "worktree", "add", "--detach", str(tmp_wt), V0191_SHA], check=True)
    results: dict[str, Any] = {"scenarios": {}, "disclaimer": "隔离合成 Vault 同机交错基准结果"}
    try:
        for label, n_snaps, defer in (
            ("empty", 0, False),
            ("1k", 1000, False),
            ("6k_async", 6000, True),
            ("10k_async", 10000, True),
        ):
            with tempfile.TemporaryDirectory(prefix=f"cv_pf_{label}_") as td:
                v19 = Path(td) / "v19"
                v20_m = Path(td) / "v20_manual"
                v20_a = Path(td) / "v20_assisted"
                s19 = _make_synthetic_vault(v19, n_snaps)
                s20m = _make_synthetic_vault(v20_m, n_snaps)
                s20a = _make_synthetic_vault(v20_a, n_snaps)
                r19 = _probe_subprocess(tmp_wt / "tools", v19, "base", defer, s19)
                r20m = _probe_subprocess(ROOT / "tools", v20_m, "manual", defer, s20m)
                r20a = _probe_subprocess(ROOT / "tools", v20_a, "assisted", defer, s20a)
                results["scenarios"][label] = {"v0.19.1": r19, "v0.20.0_manual": r20m, "v0.20.0_assisted": r20a}
        results["cursors_100k"] = _bench_100k_cursors()
        results["crash_and_memory"] = _bench_crash_and_memory()
    finally:
        subprocess.run(["git", "-C", str(ROOT), "worktree", "remove", "--force", str(tmp_wt)], check=False)
        shutil.rmtree(tmp_wt, ignore_errors=True)

    OUT_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
