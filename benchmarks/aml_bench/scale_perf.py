"""规模性能测试 — 同一硬件、同一合成语料、同一测量口径下, 比较 Add / Search 延迟随租户规模的变化。

    python benchmarks/aml_bench/scale_perf.py                                          # 当前代码, 进程内
    python benchmarks/aml_bench/scale_perf.py --http                                   # 当前代码, 真实 HTTP
    python benchmarks/aml_bench/scale_perf.py --tools-dir <旧版本导出目录> --tag before   # 旧代码 (对照)

每个规模点 (快照数) 记录:
  add_p50/p95/p99_ms   到达该规模点之前最后 sample 次 Add 的逐次延迟 (HTTP 模式含完整往返)
  adds_per_second      从上一个规模点到本规模点的平均写入吞吐
  search               固定 20 条查询, evidence / legacy 两种策略各一遍的 p50 / p95 / p99
  peak_rss_mb          进程峰值常驻内存 (累计值)
  disk_mb / index_mb   租户目录总大小 / 倒排索引文件大小
  reopen_ms            重新打开租户 (加载索引 + 记忆表) 的耗时
  rebuild_ms           删除派生索引后从快照完整重建的耗时
  rebuild_equal        完整重建后 8 条查询的前 10 条证据 ID 与重建前完全一致的查询数
旧版本没有 strategy 参数: 对照运行时两种策略都走旧版唯一的检索路径 (记作 evidence 一列)。
语料由 synth.gen_requests 按种子生成 (每个快照 = 一次官方分块规模的多轮工程会话), 与被测版本无关。
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent / "tools"))

import metrics as M  # noqa: E402
import synth  # noqa: E402


def peak_rss_mb():
    """进程峰值常驻内存 (MiB); 取不到返回 None (标准库实现)。"""
    try:
        if os.name == "nt":
            import ctypes
            import ctypes.wintypes

            class _PMC(ctypes.Structure):
                _fields_ = [("cb", ctypes.wintypes.DWORD), ("PageFaultCount", ctypes.wintypes.DWORD)] + [
                    (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                                   "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                                   "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

            pmc = _PMC()
            pmc.cb = ctypes.sizeof(_PMC)
            ctypes.windll.kernel32.GetCurrentProcess.restype = ctypes.wintypes.HANDLE
            fn = ctypes.windll.psapi.GetProcessMemoryInfo
            fn.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(_PMC), ctypes.wintypes.DWORD]
            fn.restype = ctypes.wintypes.BOOL
            if fn(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return round(pmc.PeakWorkingSetSize / 1048576, 1)
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    except Exception:
        return None


def _dir_bytes(path: Path) -> int:
    return sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file())


def queries_from(requests: list, n: int = 20, seed: int = 5) -> list:
    """从语料本身抽词组成固定查询 (与被测版本无关, 每次运行相同)。"""
    import random
    rng = random.Random(seed)
    vocab = sorted({w.lower() for r in requests[:200] for m in r["messages"] for w in m["content"].split()
                    if len(w) >= 6 and w.isalpha() and w.islower()})
    return [" ".join(rng.sample(vocab, 3 + i % 3)) for i in range(n)]


class _Http:
    """真实 HTTP 往返 (进程内服务线程, 回环随机端口)。"""

    def __init__(self, aml_adapter, root: Path):
        srv, _svc = aml_adapter.build_aml_server(root, "127.0.0.1", 0, None)
        self.srv, self.port = srv, srv.server_address[1]
        self._th = threading.Thread(target=srv.serve_forever, daemon=True)
        self._th.start()
        self.conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=300)

    def call(self, path, body):
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        for attempt in (0, 1):
            try:
                self.conn.request("POST", path, payload, {"Content-Type": "application/json"})
                resp = self.conn.getresponse()
                return resp.status, json.loads(resp.read().decode("utf-8"))
            except (http.client.HTTPException, ConnectionError, OSError):
                self.conn.close()
                self.conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=300)
                if attempt:
                    raise
        raise RuntimeError("unreachable")

    def close(self):
        self.conn.close()
        self.srv.shutdown()
        self.srv.server_close()
        self._th.join(timeout=5)


def _load_engine(tools_dir):
    """按指定目录加载被测引擎 (旧版本用 git archive 导出目录); 清掉已加载的引擎模块。"""
    if tools_dir is not None:
        sys.path.insert(0, str(Path(tools_dir).resolve()))
    for name in [m for m in list(sys.modules) if m in ("cv", "aml_adapter", "aml_protocol") or m.startswith("cv_")]:
        del sys.modules[name]
    import aml_adapter
    return aml_adapter


def measure(tools_dir=None, checkpoints=(100, 500, 1000, 3000), sample: int = 60, seed: int = 20261220,
            http: bool = False, strategies=("evidence", "evidence@2048", "legacy")) -> dict:
    aml_adapter = _load_engine(tools_dir)
    has_strategy = "strategy" in aml_adapter.AMLMemoryAdapter.search.__code__.co_varnames
    tmp = Path(tempfile.mkdtemp(prefix="aml_scale_"))
    requests_all = synth.gen_requests(seed, checkpoints[-1] + sample)
    queries = queries_from(requests_all)
    strategies = tuple(strategies) if has_strategy else ("evidence",)

    def search(ad_or_client, q, strat, top_k):
        budget = None
        if "@" in strat:                      # evidence@2048 = evidence 策略 + 单次响应总预算 2048 token
            strat, budget = strat.split("@", 1)
            budget = int(budget)
        if hasattr(ad_or_client, "call"):   # HTTP 客户端 (重建前后的等价性比对直接用适配器, 不论运行模式)
            body = {"user_id": "u-scale", "query": q, "top_k": top_k}
            if strat != "evidence" and has_strategy:
                body["strategy"] = strat
            if budget:
                body["budget_tokens"] = budget
            status, data = ad_or_client.call("/search", body)
            return [i["id"] for i in (data.get("data", []) if status == 200 else [])]
        kw = {"strategy": strat} if (has_strategy and strat != "evidence") else {}
        if budget:
            kw["budget_tokens"] = budget
        return [i["id"] for i in ad_or_client.search(q, top_k=top_k, **kw)["results"]]

    rows = []
    client = ad = None
    try:
        ad = None if http else aml_adapter.AMLMemoryAdapter(tmp / "inproc")
        if http:
            client = _Http(aml_adapter, tmp / "http")
        tenant = (tmp / "http" / "tenants" / aml_adapter._safe_tenant_id("u-scale")) if http else ad.vault
        done, t_win, n_win = 0, time.perf_counter(), 0
        for cp in checkpoints:
            lat = []
            while done < cp:
                req = requests_all[done]
                t0 = time.perf_counter()
                if http:
                    status, res = client.call("/add", {"request_id": req["request_id"], "user_id": "u-scale",
                                                       "session_id": req["session_id"], "messages": req["messages"]})
                    if status != 200:
                        raise RuntimeError(f"HTTP add {status}: {str(res)[:200]}")
                else:
                    ad.add(req["messages"], session_id=req["session_id"], request_id=req["request_id"])
                dt = (time.perf_counter() - t0) * 1000.0
                n_win += 1
                if done >= cp - sample:
                    lat.append(dt)
                done += 1
            window_s = time.perf_counter() - t_win
            row = {"snapshots": cp, "add_p50_ms": round(M.percentile(lat, 50), 2),
                   "add_p95_ms": round(M.percentile(lat, 95), 2), "add_p99_ms": round(M.percentile(lat, 99), 2),
                   "adds_per_second": round(n_win / window_s, 2), "window_adds": n_win}
            t_win, n_win = time.perf_counter(), 0
            row["search"] = {}
            for strat in strategies:
                sl = []
                for q in queries:
                    t0 = time.perf_counter()
                    search(client if http else ad, q, strat, 100)
                    sl.append((time.perf_counter() - t0) * 1000.0)
                row["search"][strat] = {"p50_ms": round(M.percentile(sl, 50), 2),
                                        "p95_ms": round(M.percentile(sl, 95), 2),
                                        "p99_ms": round(M.percentile(sl, 99), 2)}
            idx_path = tenant / "search_index.db"
            row["disk_mb"] = round(_dir_bytes(tenant) / 1048576, 2)
            row["index_mb"] = round(idx_path.stat().st_size / 1048576, 2) if idx_path.exists() else None
            row["peak_rss_mb"] = peak_rss_mb()
            before = {q: search(client if http else ad, q, "evidence", 10) for q in queries[:8]}
            if ad is not None:
                ad.close()
                t0 = time.perf_counter()
                probe = aml_adapter.AMLMemoryAdapter(tenant)
                row["reopen_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
                probe.close()
            else:
                row["reopen_ms"] = None
            # 完整重建: 删除派生索引后重新打开 (HTTP 模式下先停服务, 避免它持有旧索引连接)
            if client:
                client.close()
            for suffix in ("", "-wal", "-shm"):
                p = Path(str(idx_path) + suffix)
                if p.exists():
                    p.unlink()
            t0 = time.perf_counter()
            fresh = aml_adapter.AMLMemoryAdapter(tenant)
            row["rebuild_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            same = sum(1 for q, ids in before.items() if search(fresh, q, "evidence", 10) == ids)
            row["rebuild_equal"] = f"{same}/{len(before)}"
            fresh.close()
            if http:
                client = _Http(aml_adapter, tmp / "http")
            else:
                ad = aml_adapter.AMLMemoryAdapter(tenant)
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    finally:
        if ad is not None:
            ad.close()
        if client is not None:
            client.close()
        shutil.rmtree(tmp, ignore_errors=True)
    return {"mode": "http" if http else "inproc", "seed": seed, "sample": sample,
            "tools_dir": str(tools_dir or "repo"), "engine_has_strategy": has_strategy,
            "peak_rss_mb": peak_rss_mb(), "rows": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Add / Search 规模性能测试")
    ap.add_argument("--checkpoints", nargs="+", type=int, default=[100, 500, 1000, 3000])
    ap.add_argument("--sample", type=int, default=60)
    ap.add_argument("--seed", type=int, default=20261220)
    ap.add_argument("--http", action="store_true")
    ap.add_argument("--tools-dir", default=None, help="被测引擎所在的 tools 目录 (缺省: 本仓库; 旧版本用 git archive 导出目录)")
    ap.add_argument("--tag", default="after")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    res = measure(args.tools_dir, sorted(args.checkpoints), args.sample, args.seed, args.http)
    res["tag"] = args.tag
    out = (Path(args.out) if args.out else
           HERE / "results" / "_phase2_work" / f"scale_{args.tag}_{'http' if args.http else 'inproc'}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(res, ensure_ascii=False, indent=1) + "\n")
    print("\n| snapshots | Add p50 | Add p95 | Add p99 | adds/s | Search p50 (evidence) | Search p95 | "
          "Search p50 (evidence@2048) | Search p50 (legacy) | RSS MiB | disk MiB | index MiB | reopen ms | rebuild ms | rebuild_equal |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in res["rows"]:
        s = r["search"]
        print(f"| {r['snapshots']} | {r['add_p50_ms']} | {r['add_p95_ms']} | {r['add_p99_ms']} | {r['adds_per_second']} | "
              f"{s['evidence']['p50_ms']} | {s['evidence']['p95_ms']} | {s.get('evidence@2048', {}).get('p50_ms', '—')} | "
              f"{s.get('legacy', {}).get('p50_ms', '—')} | "
              f"{r['peak_rss_mb']} | {r['disk_mb']} | {r['index_mb']} | {r['reopen_ms']} | {r['rebuild_ms']} | {r['rebuild_equal']} |")
    print(f"\nwritten to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
