"""Add 写入路径分阶段耗时剖析 — 第二阶段 P0-C 的第一步: 先测量, 再优化。

对同一条 Add 调用链逐阶段计时 (包裹关键函数 + 适配器内的显式阶段计时), 在若干租户规模点各采样若干次
Add, 输出每个阶段的 p50 / p95 / 占比, 以及随规模增长的倍数。HTTP 模式另外测端到端延迟, 把
「请求解析 + 参数校验 + 响应生成」的净开销分离出来。

    python benchmarks/aml_bench/profile_add.py                         # 进程内, 100 / 500 / 1000 快照
    python benchmarks/aml_bench/profile_add.py --checkpoints 100 1000 3000 --sample 60 --http --out results/x.json

阶段 (与验收报告「写入路径优化前后的实际调用链」一一对应):
  normalize        消息 → 块 (_to_blocks)
  idem_lookup      幂等账本查询 (_lookup_request)
  snap_write       快照序列化 + 原子落盘 (含 fsync)
  db_open          打开 vault.db 连接 (每次 Add 打开多次)
  snap_register    snapshots 表登记 (register_snapshot)
  index_total      VaultIndex.rebuild 总耗时, 其中:
      dir_scan     目录枚举 + stat (_scan)
      dedup_load   去重账本装载 (_DedupSql: 把全部块指纹读进内存)
      chain_order  演进链排序 (chain_walk_order)
      index_parse  新快照解析 + 分词 + 入 staging (_index_one)
      index_write  倒排落库 (_commit_staging, 含逐词项 upsert)
  memory_total     规则记忆抽取总耗时 (extract_memories_incremental), 其中:
      mem_schema   打开连接 + 建表 / 补列
      mem_extract   逐快照抽取 (engine.extract)
      supersede     覆盖关系重算 (recompute_supersession)
  idem_record      幂等账本落账 (_record_request)
  other            以上未覆盖的部分 (哈希、构造 envelope、commit / close 等)
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import functools
import json
from pathlib import Path
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools"))

import metrics as M  # noqa: E402
import synth  # noqa: E402

STAGES = ("normalize", "idem_lookup", "snap_write", "db_open", "snap_register", "index_total", "dir_scan",
          "dedup_load", "chain_order", "index_parse", "index_write", "index_merge", "memory_total", "mem_schema",
          "mem_extract", "supersede", "idem_record", "other", "commit", "conn_close")
NESTED = {  # 子阶段 → (父阶段): 父阶段的「自身耗时」= 总耗时 − 直接子阶段之和
    "dir_scan": "index_total", "dedup_load": "index_total", "chain_order": "index_total",
    "index_parse": "index_total", "index_write": "index_total",
    "index_merge": "index_write", "mem_schema": "memory_total", "mem_extract": "memory_total",
    "supersede": "memory_total",
}


class _TimedConn:
    """sqlite 连接的计时代理: commit / close 单独计时, 其余属性原样转发。"""

    def __init__(self, conn, col: "Collector"):
        self._conn = conn
        self._col = col

    def commit(self):
        return self._col.wrap("commit", self._conn.commit)()

    def close(self):
        return self._col.wrap("conn_close", self._conn.close)()

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class Collector:
    """当前这次 Add 的各阶段累计耗时 (毫秒) 与调用次数。嵌套调用只累加到各自的键上。"""

    def __init__(self):
        self.cur = defaultdict(float)
        self.counts = defaultdict(int)
        self.enabled = False

    def wrap(self, stage: str, fn, conn_proxy: bool = False):
        @functools.wraps(fn)
        def timed(*a, **kw):
            if not self.enabled:
                return fn(*a, **kw)
            t0 = time.perf_counter()
            try:
                out = fn(*a, **kw)
            finally:
                self.cur[stage] += (time.perf_counter() - t0) * 1000.0
                self.counts[stage] += 1
            return _TimedConn(out, self) if conn_proxy else out
        return timed

    def reset(self):
        self.cur = defaultdict(float)
        self.counts = defaultdict(int)

    def snapshot(self, total_ms: float) -> dict:
        row = {k: self.cur.get(k, 0.0) for k in STAGES}
        covered = sum(self.cur.get(k, 0.0) for k in ("normalize", "idem_lookup", "snap_write", "snap_register",
                                                     "index_total", "memory_total", "idem_record",
                                                     "index_fast"))
        row["other"] = max(0.0, total_ms - covered)
        # db_open / commit / conn_close / index_fast 发生在多个阶段内部或未被上面的阶段覆盖, 作为独立观察量
        # 单独保留 (它们与其它阶段有重叠, 份额一列只对上面 covered 里的阶段有意义)
        row["_counts"] = dict(self.counts)
        return row


def install(col: Collector) -> dict:
    """给 Add 调用链上的关键函数装上计时包裹。返回 (原名 → 恢复函数) 以便卸载。"""
    import aml_adapter
    import cv_export
    import cv_index
    import cv_memory
    import cv_rank
    restore = {}

    def patch(obj, name, stage, attr=None, conn_proxy=False):
        attr = attr or name
        original = getattr(obj, attr)
        setattr(obj, attr, col.wrap(stage, original, conn_proxy=conn_proxy))
        restore[(obj, attr)] = original

    patch(aml_adapter, "x", "normalize", attr="_to_blocks")
    patch(aml_adapter.AMLMemoryAdapter, "x", "idem_lookup", attr="_lookup_request")
    patch(aml_adapter.AMLMemoryAdapter, "x", "idem_record", attr="_record_request")
    patch(aml_adapter, "x", "snap_write", attr="_atomic_write_text")
    patch(aml_adapter, "x", "db_open", attr="db", conn_proxy=True)
    patch(cv_export, "x", "snap_register", attr="register_snapshot")
    patch(cv_index.VaultIndex, "x", "index_total", attr="rebuild")
    patch(cv_index.VaultIndex, "x", "dir_scan", attr="_scan")
    patch(cv_index.VaultIndex, "x", "index_parse", attr="_index_one")
    patch(cv_index.VaultIndex, "x", "index_write", attr="_commit_staging")
    patch(cv_index.VaultIndex, "x", "index_merge", attr="_merge_tails")
    patch(cv_rank._DedupSql, "x", "dedup_load", attr="__init__")
    patch(cv_index, "x", "chain_order", attr="chain_walk_order")
    patch(cv_memory, "x", "memory_total", attr="extract_memories_incremental")
    patch(cv_memory, "x", "supersede", attr="recompute_supersession")
    patch(cv_memory, "x", "mem_schema", attr="db", conn_proxy=True)
    patch(cv_index.VaultIndex, "x", "index_fast", attr="index_path")
    patch(cv_memory.TemporalMemoryEngine, "x", "mem_extract", attr="extract")
    return restore


def uninstall(restore: dict) -> None:
    for (obj, attr), original in restore.items():
        setattr(obj, attr, original)


def profile(checkpoints=(100, 500, 1000), sample: int = 40, seed: int = 20261220, http: bool = False,
            extract_memory: bool = True) -> dict:
    import aml_adapter
    col = Collector()
    restore = install(col)
    rows_by_cp = {}
    http_rows = {}
    tmp = Path(tempfile.mkdtemp(prefix="aml_profile_"))
    server = thread = conn = None
    try:
        requests = synth.gen_requests(seed, checkpoints[-1] + sample + 2)
        if http:
            srv, _svc = aml_adapter.build_aml_server(tmp / "http", "127.0.0.1", 0, None)
            server, thread = srv, __import__("threading").Thread(target=srv.serve_forever, daemon=True)
            thread.start()
            import http.client
            conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=120)
        ad = None if http else aml_adapter.AMLMemoryAdapter(tmp / "inproc")
        done = 0
        for cp in checkpoints:
            rows, hrows = [], []
            while done < cp:
                req = requests[done]
                col.reset()
                col.enabled = True
                t0 = time.perf_counter()
                if http:
                    body = {"request_id": req["request_id"], "user_id": "u-profile", "session_id": req["session_id"],
                            "messages": req["messages"]}
                    conn.request("POST", "/add", json.dumps(body).encode("utf-8"), {"Content-Type": "application/json"})
                    resp = conn.getresponse()
                    payload = resp.read()
                    assert resp.status == 200, payload[:200]
                else:
                    ad.add(req["messages"], session_id=req["session_id"], request_id=req["request_id"],
                           extract_memory=extract_memory)
                total = (time.perf_counter() - t0) * 1000.0
                col.enabled = False
                if done >= cp - sample:
                    rows.append(col.snapshot(total))
                    hrows.append(total)
                done += 1
            rows_by_cp[cp] = rows
            http_rows[cp] = hrows
    finally:
        if conn is not None:
            conn.close()
        if server is not None:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        uninstall(restore)
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    out = []
    for cp, rows in rows_by_cp.items():
        totals = [sum(v for k, v in r.items() if k != "_counts") for r in rows]
        e2e = http_rows[cp]
        entry = {"snapshots": cp, "adds_sampled": len(rows),
                 "total_p50_ms": round(M.percentile(e2e, 50), 3), "total_p95_ms": round(M.percentile(e2e, 95), 3),
                 "stages": {}, "calls_per_add": {}}
        for stage in STAGES:
            vals = [r[stage] for r in rows]
            p50 = M.percentile(vals, 50)
            own = stage not in NESTED and stage != "other" or stage == "other"
            entry["stages"][stage] = {
                "p50_ms": round(p50, 3), "p95_ms": round(M.percentile(vals, 95), 3),
                "share": round(p50 / M.percentile(totals, 50), 4) if M.percentile(totals, 50) else None,
            }
        for key, cnt in defaultdict(int, {}).items():
            pass
        counts = defaultdict(list)
        for r in rows:
            for k, v in r["_counts"].items():
                counts[k].append(v)
        entry["calls_per_add"] = {k: round(sum(v) / len(v), 1) for k, v in counts.items()}
        if http:
            entry["http_overhead_p50_ms"] = round(entry["total_p50_ms"] - M.percentile(totals, 50), 3)
        out.append(entry)
    return {"mode": "http" if http else "inproc", "extract_memory": extract_memory, "seed": seed,
            "sample": sample, "checkpoints": out}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Add 写入路径分阶段耗时剖析")
    ap.add_argument("--checkpoints", nargs="+", type=int, default=[100, 500, 1000])
    ap.add_argument("--sample", type=int, default=40)
    ap.add_argument("--seed", type=int, default=20261220)
    ap.add_argument("--http", action="store_true", help="走真实 HTTP 服务 (另计请求解析 / 校验 / 响应开销)")
    ap.add_argument("--no-memory", action="store_true", help="关闭规则记忆抽取")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    res = profile(sorted(args.checkpoints), args.sample, args.seed, args.http, not args.no_memory)
    text = json.dumps(res, ensure_ascii=False, indent=1)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text + "\n")
    first = res["checkpoints"][0]
    print(f"mode={res['mode']} memory={res['extract_memory']} sample={args.sample}")
    header = ["snapshots", "total p50", "total p95"] + [s for s in STAGES]
    print(" | ".join(f"{h:>12s}" for h in header))
    for e in res["checkpoints"]:
        cells = [f"{e['snapshots']:>12d}", f"{e['total_p50_ms']:>12.2f}", f"{e['total_p95_ms']:>12.2f}"]
        cells += [f"{e['stages'][s]['p50_ms']:>12.2f}" for s in STAGES]
        print(" | ".join(cells))
    last = res["checkpoints"][-1]
    print("\n阶段 p50 随规模的增长倍数 (最后 / 第一个规模点), 及每档每次 Add 的调用次数:")
    for s in STAGES:
        a, b = first["stages"][s]["p50_ms"], last["stages"][s]["p50_ms"]
        ratio = f"{b / a:.2f}x" if a > 0.0005 else "—"
        print(f"  {s:14s} {a:8.2f} → {b:8.2f} ms  {ratio:>8s}   calls: {last['calls_per_add'].get(s, 0)}")
    if args.out:
        print(f"\n已写入 {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
