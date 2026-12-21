#!/usr/bin/env python3
"""本地基线评测运行器 — 单条命令跑完各检索方案并产出 JSON / Markdown / CSV 报告。

    python benchmarks/aml_bench/run_bench.py                          # dev + holdout, 默认单元 (Relevant + 默认档 Noisy)
    python benchmarks/aml_bench/run_bench.py --split dev --noise all  # dev 划分的四档噪声曲线
    python benchmarks/aml_bench/run_bench.py --diagnostics --scale    # 附带 7 个已知问题的诊断实验与规模探针
    python benchmarks/aml_bench/run_bench.py --variants cv-aml-dense --embed-url ... --embed-model ...

定位: AML-inspired Coding Memory Proxy Benchmark —— 自建的工程记忆代理评测, 不是官方 CAMBench,
不产出也不等价于任何官方成绩 (Recall 指标 ≠ 官方任务解决率)。

检索方案:
  A keyword            消息级关键词检索 (IDF 加权关键词匹配, 无词频饱和与长度归一)
  B bm25               标准 BM25 (k1=1.2, b=0.75, 消息级, 与 A 同一分词器)
  C cv-default         Context Vault 默认检索 (AMLMemoryAdapter.search, 进程内, 无记忆融合)
  D cv-aml             Context Vault AML 完整路径 (HTTP /add → /search, 含记忆抽取与融合)
  E cv-aml-dense       Context Vault 语义路径 (BM25 候选池上的稠密 RRF 重排) — 需显式提供 Embedding 端点,
                       否则 NOT RUN
诊断用附加方案 (不进入主表): cv-context-fullblock (C 的排序 + 返回整条消息)、cv-aml-nomem (D 关闭记忆融合)。
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import datetime as dt
import hashlib
import http.client
import json
import math
import os
import platform
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools"))

import build_corpus  # noqa: E402
import metrics as M  # noqa: E402
from textutil import token_list  # noqa: E402

RESULTS = HERE / "results"
HOLDOUT_LEDGER = RESULTS / "holdout_runs.jsonl"
# 套件: v1 = 第一阶段冻结语料; v2 = 第二阶段高难任务 (独立 dev / holdout, 独立账本); scale = 规模压力套件 (只报告, 不调参)
SUITES = ("v1", "v2", "scale")
# 方案规格。kind:
#   baseline  评测器自带的消息级检索 (独立分词, 不依赖被测引擎)
#   inproc    Context Vault Python API / 索引内核 (进程内, 无 HTTP)
#   http      真实 HTTP 服务 (cv-aml), strategy 为每次请求携带的 strategy 字段 (None = 服务默认 evidence),
#             env 为启动服务前写入的环境变量 (CV_AML_EVIDENCE_*), budget 为每次请求的 budget_tokens。
# 变体名后缀 "@<N>" (如 cv-ev-budget@2048): 对 http 方案 = 每次请求带 budget_tokens=N;
# 对 baseline 方案 = 由评测器按同一规则 (cv_evidence 的贪心前缀 + 首条截断) 事后裁剪 — 这是
# "相同 Token 预算下对比"的口径, 与被测系统自身实现的预算无关, 报告里单独标注。
VARIANTS = {
    "keyword": {"kind": "baseline", "doc": "A 简单关键词检索 (消息级, IDF 加权)"},
    "bm25": {"kind": "baseline", "doc": "B 标准 BM25 (消息级, k1=1.2 b=0.75, 与 A 同一分词器)"},
    "cv-default": {"kind": "inproc", "doc": "C Context Vault 第一阶段检索 (AMLMemoryAdapter legacy, 进程内, 无记忆融合)",
                   "extract_memory": False, "include_memories": False, "strategy": "legacy"},
    "cv-aml": {"kind": "http", "doc": "B0 / D Context Vault 第一阶段 AML 完整路径 (HTTP /add → /search, strategy=legacy, 含记忆融合)",
               "strategy": "legacy"},
    "cv-aml-dense": {"kind": "http", "doc": "E Context Vault 语义路径 (BM25 候选池上的稠密 RRF 重排)",
                     "strategy": "legacy", "dense": True},
    "cv-context-fullblock": {"kind": "inproc", "doc": "诊断: C 的排序 + 返回整条消息",
                             "extract_memory": False, "include_memories": False, "full_block": True, "strategy": "legacy"},
    "cv-block-bm25": {"kind": "inproc", "doc": "诊断: Context Vault 块级打分器对所有块排序, 按消息粒度返回整条消息 (第一阶段诊断上限)",
                      "extract_memory": False, "include_memories": False, "block_level": True, "strategy": "legacy"},
    # ---- 第二阶段消融阶梯 (全部走真实 HTTP 服务; 同一索引、同一查询、同一 top_k) ----
    "cv-ev-msg": {"kind": "http", "doc": "B1 消息级返回 (strategy=message; 无相邻扩展; 记忆关闭; 单条不设预算)",
                  "strategy": "message", "env": {"MEMORY": "off", "ITEM_BUDGET": "0"}},
    "cv-ev-nb": {"kind": "http", "doc": "B2 消息级 + 固定相邻扩展 (不合并; 记忆关闭; 不设预算)",
                 "strategy": "evidence", "env": {"MEMORY": "off", "MERGE": "off", "ITEM_BUDGET": "0", "CONTEXT_BUDGET": "0"}},
    "cv-ev-merge": {"kind": "http", "doc": "B3 消息级 + 相邻合并去重 (记忆关闭; 不设预算)",
                    "strategy": "evidence", "env": {"MEMORY": "off", "ITEM_BUDGET": "0", "CONTEXT_BUDGET": "0"}},
    "cv-ev-budget": {"kind": "http", "doc": "B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭)",
                     "strategy": "evidence", "env": {"MEMORY": "off"}},
    "cv-ev-budget-l": {"kind": "http", "doc": "B4 的宽档 (单条 2048 / 相邻 1024; 记忆关闭)",
                       "strategy": "evidence", "env": {"MEMORY": "off", "ITEM_BUDGET": "2048", "CONTEXT_BUDGET": "1024"}},
    "cv-ev-final": {"kind": "http", "doc": "终版配置: B4 + 总预算 2048 (不含记忆投票、治理、弃答); 即 cv-ev-budget@2048 的别名",
                    "strategy": "evidence", "env": {"MEMORY": "off", "GOVERN": "off", "ABSTAIN": "off"}},
    "cv-ev-mem-gov": {"kind": "http", "doc": "可选组合: B4 + 规则记忆投票 + 治理重排 (不弃答); 总预算见 @N",
                      "strategy": "evidence", "env": {"MEMORY": "boost", "GOVERN": "on", "ABSTAIN": "off"}},
    "cv-ev-gov-only": {"kind": "http", "doc": "B4 + 错误证据治理 (只调排序, 不弃答; 记忆关闭)",
                       "strategy": "evidence", "env": {"MEMORY": "off", "GOVERN": "on"}},
    "cv-ev-abstain-observe": {"kind": "http", "doc": "B4 + 治理 + 弃答 observe (只上报置信特征, 不丢弃; 阈值曲线用)",
                              "strategy": "evidence", "env": {"MEMORY": "off", "GOVERN": "on", "ABSTAIN": "observe"}},
    "cv-ev-gov": {"kind": "http", "doc": "B5 消息级 + 预算 + 错误证据治理与弃答 (记忆关闭)",
                  "strategy": "evidence", "env": {"MEMORY": "off", "GOVERN": "on", "ABSTAIN": "on"}},
    "cv-ev-msg-mem": {"kind": "http", "doc": "B1 + 规则记忆投票 (memory=boost)", "strategy": "message",
                      "env": {"MEMORY": "boost", "ITEM_BUDGET": "0"}},
    "cv-ev-budget-mem": {"kind": "http", "doc": "B4 + 规则记忆投票 (memory=boost)", "strategy": "evidence",
                         "env": {"MEMORY": "boost"}},
    "cv-ev-full": {"kind": "http", "doc": "B4 + 全文索引档 (tool 回显与长消息全文进索引)", "strategy": "evidence",
                   "env": {"MEMORY": "off", "INDEX_TEXT": "full"}},
}
DEFAULT_VARIANTS = ("keyword", "bm25", "cv-default", "cv-aml")
# 被测引擎会读取的环境变量: 评测开始前清空, 保证除 E 之外没有任何方案"顺手"接上外部端点或改变入库行为
CV_ENV_KEYS = ("CV_EMBEDDINGS_URL", "CV_EMBEDDINGS_MODEL", "CV_EMBEDDINGS_KEY", "CV_LLM_URL", "CV_LLM_MODEL",
               "CV_LLM_KEY", "CV_REDACT_SECRETS", "CV_MEMORY_ENGINE", "CV_DECAY_HALF_LIFE_DAYS", "CV_DECAY_FLOOR")
META_KEYS = ("unit_id", "task_id", "split", "language", "scenario", "task_type", "difficulty", "condition",
             "noise_level", "default_noise_level", "is_default_unit", "difficulty_tags",
             "family", "no_answer_type", "suite", "n_sessions")


def _iso(ms: int) -> str:
    return dt.datetime.fromtimestamp(ms / 1000, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_variant(name: str):
    """'cv-ev-budget@2048' → ('cv-ev-budget', 2048); 没有 @ 后缀时 budget 为 None。"""
    if "@" in name:
        base, _, tail = name.partition("@")
        if not tail.isdigit():
            raise SystemExit(f"未知方案: {name} (预算后缀必须是整数 token 数, 如 cv-ev-budget@2048)")
        return base, int(tail)
    return name, None


def variant_doc(name: str) -> str:
    base, budget = parse_variant(name)
    spec = VARIANTS.get(base)
    if spec is None:
        raise SystemExit(f"未知方案: {name}")
    return spec["doc"] + (f" [budget_tokens={budget}]" if budget else "")


def harness_budget(items: list, budget: int) -> tuple:
    """评测器侧的 Token 预算裁剪 (baseline 方案用): 与 cv_evidence 相同的选择规则 — 按位次取连续前缀,
    装不下即停; 首条就超预算时只保留首条并截断。估算用 metrics.estimate_tokens (独立实现)。"""
    kept, used, trimmed = [], 0, False
    for i, item in enumerate(items):
        cost = M.estimate_tokens(item.get("content") or "")
        if kept and used + cost > budget:
            trimmed = True
            break
        if not kept and cost > budget:
            text = item.get("content") or ""
            item = {**item, "content": text[:max(1, int(len(text) * budget / cost * 0.9))]}
            trimmed = True
        kept.append(item)
        used += M.estimate_tokens(item.get("content") or "")
    return kept, trimmed


def _dir_bytes(path: Path) -> int:
    return sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file())


def peak_rss_mb():
    """进程峰值常驻内存 (MiB); 取不到返回 None (标准库实现, 不依赖 psutil)。"""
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
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if fn(handle, ctypes.byref(pmc), pmc.cb):
                return round(pmc.PeakWorkingSetSize / 1048576, 1)
            return None
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    except Exception:
        return None


# ================================================================ 被测系统适配

class _MessageIndex:
    """A / B 共用: 消息级倒排 (与 Context Vault 分词器无关的独立分词)。"""

    def __init__(self):
        self.docs: list = []       # (Counter(tokens), message, length)
        self.df: Counter = Counter()

    def add(self, req):
        for m in req["messages"]:
            toks = Counter(token_list(m["content"]))
            self.docs.append((toks, m, sum(toks.values())))
            for t in toks:
                self.df[t] += 1

    def _item(self, i, score, smax):
        m = self.docs[i][1]
        return {"id": f"msg:{i}", "content": m["content"], "score": round(score / smax, 6) if smax else 0.0,
                "created_at": _iso(m["timestamp"]), "source": "message", "metadata": {"index": i}}


class KeywordSystem:
    """A: 关键词匹配 — 命中的查询词各计一次 IDF, 不看词频, 不做长度归一。"""
    name = "keyword"

    def open_unit(self, unit):
        self.idx = _MessageIndex()

    def close_unit(self):
        self.idx = None

    def add(self, req):
        self.idx.add(req)

    def search(self, query, top_k):
        q = set(token_list(query))
        n = len(self.idx.docs)
        scored = []
        for i, (toks, _m, _l) in enumerate(self.idx.docs):
            common = q & toks.keys()
            if common:
                # 按排序后的词项累加: 集合的迭代顺序依赖 PYTHONHASHSEED, 浮点累加顺序一变,
                # 近似同分的并列就会在不同进程里排出不同结果
                scored.append((sum(math.log(1.0 + n / self.idx.df[t]) for t in sorted(common)), i))
        scored.sort(key=lambda x: (-x[0], x[1]))
        smax = scored[0][0] if scored else 0.0
        return [self.idx._item(i, s, smax) for s, i in scored[:top_k]]


class BM25System(KeywordSystem):
    """B: 标准 BM25 (k1=1.2, b=0.75), IDF = ln(1 + (N - df + 0.5) / (df + 0.5))。"""
    name = "bm25"
    K1, B = 1.2, 0.75

    def search(self, query, top_k):
        q = set(token_list(query))
        docs = self.idx.docs
        n = len(docs)
        avgdl = (sum(d[2] for d in docs) / n) if n else 0.0
        scored = []
        for i, (toks, _m, length) in enumerate(docs):
            s = 0.0
            for t in sorted(q & toks.keys()):      # 排序后累加, 与 PYTHONHASHSEED 无关
                tf = toks[t]
                idf = math.log(1.0 + (n - self.idx.df[t] + 0.5) / (self.idx.df[t] + 0.5))
                s += idf * tf * (self.K1 + 1.0) / (tf + self.K1 * (1.0 - self.B + self.B * length / max(avgdl, 1.0)))
            if s > 0:
                scored.append((s, i))
        scored.sort(key=lambda x: (-x[0], x[1]))
        smax = scored[0][0] if scored else 0.0
        return [self.idx._item(i, s, smax) for s, i in scored[:top_k]]


class CvInProcessSystem:
    """C / 诊断: 直接调用 Context Vault 的 Python API (无 HTTP)。strategy 固定为 legacy — 第一阶段的
    '默认检索' 就是他; 第二阶段适配器默认已切到 evidence, 这里必须显式钉住才能继续当对照。"""

    def __init__(self, root, *, extract_memory, include_memories, full_block=False, block_level=False,
                 strategy="legacy"):
        self.root = Path(root)
        self.extract_memory = extract_memory
        self.include_memories = include_memories
        self.full_block = full_block
        self.block_level = block_level
        self.strategy = strategy

    def open_unit(self, unit):
        import aml_adapter
        self.unit_id = unit["unit_id"]
        self.ad = aml_adapter.AMLMemoryAdapter(self.root / self.unit_id, strategy=self.strategy,
                                               config={"memory": "off", "abstain": "off", "govern": False})

    def add(self, req):
        return self.ad.add(req["messages"], session_id=req["session_id"], request_id=req["request_id"],
                           extract_memory=self.extract_memory)

    def search(self, query, top_k):
        if self.block_level:
            return self._search_blocks(query, top_k)
        if not self.full_block:
            return self.ad.search(query, top_k=top_k, include_memories=self.include_memories)["results"]
        from cv_index import block_text
        ctx = self.ad._idx.context(query, limit=top_k)
        res = ctx["results"]
        smax = max((float(r["score"]) for r in res), default=0.0)
        out = []
        for r in res:
            env = self.ad._idx.load_env(r["sid"])
            block = env["conversation"][r["block"]] if env else {}
            meta = self.ad._idx.meta.get(r["sid"]) or {}
            out.append({"id": f"{r['sid']}:b{r['block']}", "content": block_text(block) if block else r.get("excerpt", ""),
                        "score": (float(r["score"]) / smax) if smax else 0.0,
                        "created_at": r.get("ts") or meta.get("created_at") or "",
                        "source": "snapshot", "sid": r["sid"], "metadata": {"block": r["block"]}})
        return out

    def _search_blocks(self, query, top_k):
        """诊断变体: 用 Context Vault 自己的块级打分器 (代码感知分词 + 角色加权 BM25) 直接对**所有块**排序,
        按消息粒度返回整条消息 —— 隔离出"每个快照只出一条摘录 + 400 字符窗口"相对"消息级返回"的损失。"""
        from cv_index import block_index_terms, block_text
        from cv_rank import rank_blocks
        idx = self.ad._idx
        terms = block_index_terms(query, "text", idx.tokenizer, idx.code_aware)
        st, postings = idx._lookup(terms)
        if not postings:
            return []
        ranked = rank_blocks(postings, idx._corpus_stats(st), lambda d: st[3][d], st[5].__getitem__, st[6].__getitem__)
        smax = float(ranked[0][0]) if ranked else 0.0
        out = []
        for sc, doc in ranked[:top_k]:
            sid, b = idx.sids[st[3][doc]], st[4][doc]
            env = idx.load_env(sid)
            block = env["conversation"][b] if env else {}
            out.append({"id": f"{sid}:b{b}", "content": block_text(block) if block else "",
                        "score": (float(sc) / smax) if smax else 0.0, "created_at": block.get("ts") or "",
                        "source": "snapshot", "sid": sid, "metadata": {"block": b}})
        return out

    def close_unit(self):
        self.ad.close()
        self.ad = None


class CvHttpSystem:
    """D / E / 第二阶段全部消融变体: 真实 HTTP 往返 (进程内起独立 cv-aml 服务线程, 回环随机端口)。
    strategy / budget 写进每次 /search 请求 (非官方扩展字段); 证据配置在 start() 前写入环境变量。"""

    def __init__(self, root, strategy=None, budget=None):
        self.root = Path(root)
        self.conn = None
        self.strategy = strategy
        self.budget = budget

    def start(self):
        import aml_adapter
        os.environ.setdefault("CV_AML_LOG_LEVEL", "WARNING")
        self.srv, self.svc = aml_adapter.build_aml_server(self.root, "127.0.0.1", 0, None)
        self.port = self.srv.server_address[1]
        self._th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self._th.start()

    def stop(self):
        if getattr(self, "srv", None):
            self.srv.shutdown()
            self.srv.server_close()
            self._th.join(timeout=5)
        if self.conn:
            self.conn.close()

    def _call(self, path, body):
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        for attempt in (0, 1):
            try:
                if self.conn is None:
                    self.conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
                self.conn.request("POST", path, payload, {"Content-Type": "application/json"})
                resp = self.conn.getresponse()
                data = resp.read()
                return resp.status, json.loads(data.decode("utf-8"))
            except (http.client.HTTPException, ConnectionError, OSError):
                if self.conn:
                    self.conn.close()
                self.conn = None
                if attempt:
                    raise
        raise RuntimeError("unreachable")

    def add(self, user_id, req):
        status, data = self._call("/add", {"request_id": req["request_id"], "user_id": user_id,
                                           "session_id": req["session_id"], "messages": req["messages"]})
        return status, data

    def search(self, user_id, query, top_k):
        body = {"user_id": user_id, "query": query, "top_k": top_k}
        if self.strategy:
            body["strategy"] = self.strategy
        if self.budget:
            body["budget_tokens"] = self.budget
        return self._call("/search", body)


class _EvidenceEnv:
    """启动服务前写入证据配置环境变量 (CV_AML_EVIDENCE_<NAME>=value), 退出时恢复原值。"""

    def __init__(self, env: dict | None):
        self.env = {"CV_AML_EVIDENCE_" + k: v for k, v in (env or {}).items()}

    def __enter__(self):
        self.saved = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)
        return self

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return False


# ================================================================ 运行

def _meta(label):
    return {k: label[k] for k in META_KEYS if k in label}


def _exact_provenance(items, snap_of_req, oracle):
    """cv 变体条目 → 精确来源消息 ev (快照 id → Add 请求序号, metadata.block → 块序号)。"""
    rev = {sid: i for i, sid in snap_of_req.items()}
    by_pos = {(o["req"], o["msg"]): o["ev"] for o in oracle}
    out = {}
    for it in items:
        req_i = rev.get(it.get("sid"))
        blk = (it.get("metadata") or {}).get("block")
        if req_i is not None and blk is not None and (req_i, blk) in by_pos:
            out[it["id"]] = by_pos[(req_i, blk)]
    return out


def run_units(system, units, variant, top_k, *, http=False, disk_path_fn=None, harness_budget_tokens=None) -> list[dict]:
    rows, agree = [], [0, 0]
    snap_of_req_all = {}
    for corpus_unit, label in units:
        index = M.build_unit_index(corpus_unit, label)
        if not http:
            system.open_unit(corpus_unit)
        add_lat, add_err, snap_of_req = [], 0, {}
        for i, req in enumerate(corpus_unit["add_requests"]):
            t0 = time.perf_counter()
            status, res = (system.add(corpus_unit["user_id"], req) if http else (200, system.add(req)))
            add_lat.append((time.perf_counter() - t0) * 1000.0)
            if status != 200:
                # Add 失败会让该单元的评测结果失真 (证据缺失), 立即中止而不是静默继续
                raise RuntimeError(f"{variant}: Add 失败 HTTP {status} unit={corpus_unit['unit_id']} "
                                   f"request={req['request_id']}: {str(res)[:200]}")
            if isinstance(res, dict) and res.get("snapshot_id"):
                snap_of_req[i] = res["snapshot_id"]
        t0 = time.perf_counter()
        if http:
            status, data = system.search(corpus_unit["user_id"], label["query"], top_k)
            items = data.get("data", []) if status == 200 else []
            data = data if isinstance(data, dict) else {}
        else:
            items = system.search(label["query"], top_k)
        if harness_budget_tokens:
            items, _trimmed = harness_budget(items, harness_budget_tokens)
        search_lat = (time.perf_counter() - t0) * 1000.0
        if not http:
            system.close_unit()
        ev = M.evaluate_unit(items, index, label)
        # 归因交叉验证: shingle 多来源归因 vs 精确出处 (仅 cv 变体能提供精确出处: 快照 id + 块序号)
        exact = _exact_provenance(items, snap_of_req, label["oracle"]) if snap_of_req else {}
        for it in items:
            if it["id"] in exact:
                srcs = M.attribute_sources(it["content"], index)
                agree[1] += 1
                agree[0] += 1 if exact[it["id"]] in srcs else 0
        disk = _dir_bytes(disk_path_fn(corpus_unit)) if disk_path_fn else None
        rows.append({
            **_meta(label), "variant": variant, **ev,
            "query": label["query"][:300], "gold": [{"evidence": g["evidence_id"], "key_facts": g["key_facts"]}
                                                     for g in label["gold"]],
            "add_latencies_ms": [round(x, 3) for x in add_lat], "add_errors": add_err,
            "search_latency_ms": round(search_lat, 3), "disk_bytes": disk,
            "ids": [i["id"] for i in items],
            "top_items": [{"id": i["id"], "content": (i.get("content") or "")[:240],
                           "source": i.get("source", "")} for i in items[:5]],
            "abstain": (data.get("evidence") if http and isinstance(data, dict) else None) or None,
            "flags": sorted({f for i in items for f in (i.get("metadata") or {}).get("flags") or []}),
        })
        snap_of_req_all[label["unit_id"]] = snap_of_req
    return rows, {"attributed": agree[1], "agreed": agree[0],
                  "agreement_rate": round(agree[0] / agree[1], 4) if agree[1] else None}, snap_of_req_all


def cold_reopen(units, hot_rows, http_root, top_k, *, strategy=None, budget=None, with_nomem=False):
    """服务重启视角: 对每个租户重新打开适配器 (从磁盘加载索引 + 记忆表) 后检索。

    返回 (对照行, 统计): 热 / 冷结果 ID 序列是否一致, 以及重新加载索引的耗时。
    with_nomem=True 时 (仅第一阶段路径) 另产出"关闭记忆融合"的对照行 (cv-aml-nomem)。
    """
    import aml_adapter
    by_unit = {r["unit_id"]: r for r in hot_rows}
    rows, same, checked, reload_ms = [], 0, 0, []
    for corpus_unit, label in units:
        tenant = http_root / aml_adapter._safe_tenant_id(corpus_unit["user_id"])
        if not tenant.exists():
            continue
        t0 = time.perf_counter()
        ad = aml_adapter.AMLMemoryAdapter(tenant)
        try:
            t_open = time.perf_counter()      # 重新打开租户 (加载索引 + 记忆表) 的耗时, 不含检索
            hot = [i["id"] for i in ad.search(label["query"], top_k=top_k, include_memories=True,
                                               strategy=strategy, budget_tokens=budget)["results"]]
            t1 = time.perf_counter()
            res = []
            if with_nomem:
                res = ad.search(label["query"], top_k=top_k, include_memories=False,
                                strategy=strategy, budget_tokens=budget)["results"]
            nomem_ms = (time.perf_counter() - t1) * 1000.0
        finally:
            ad.close()
        reload_ms.append((t_open - t0) * 1000.0)
        checked += 1
        same += 1 if hot == by_unit[label["unit_id"]].get("ids") else 0
        if res:
            ev = M.evaluate_unit(res, M.build_unit_index(corpus_unit, label), label)
            rows.append({**_meta(label), "variant": "cv-aml-nomem", **ev,
                         "search_latency_ms": round(nomem_ms, 3),
                         "top_items": [{"id": i["id"], "content": (i.get("content") or "")[:240],
                                        "source": i.get("source", "")} for i in res[:5]]})
    stats = {"units_checked": checked, "units_identical": same,
             "restart_parity_rate": round(same / checked, 4) if checked else None,
             "index_reload_ms": M.latency_summary(reload_ms)}
    return rows, stats


def run(args) -> dict:
    t_start = time.perf_counter()
    for key in CV_ENV_KEYS:   # E 之外不得有任何外部端点 / 引擎开关渗入
        os.environ.pop(key, None)
    os.environ.setdefault("CV_AML_LOG_LEVEL", "WARNING")
    corpus, labels, manifest, cache_info = ensure_fixtures(args)
    units_all = list(zip(corpus, labels))
    if args.split != "all":
        units_all = [u for u in units_all if u[1]["split"] == args.split]
    if args.noise == "default":
        units_all = [u for u in units_all if u[1]["is_default_unit"]]
    if args.limit:
        units_all = units_all[:args.limit]
    units_all.sort(key=lambda u: (u[1]["split"], u[1]["task_id"], u[1]["noise_level"]))
    if not units_all:
        raise SystemExit(f"没有可评估的单元 (split={args.split}, noise={args.noise}); 检查语料划分或用 --rebuild 重建。")

    for name in args.variants:              # 先整体校验, 不跑了一半才报未知方案
        base, _budget = parse_variant(name)
        if base not in VARIANTS:
            raise SystemExit(f"未知方案: {name}")

    workdir = Path(tempfile.mkdtemp(prefix="aml_bench_"))
    not_run, rows_all, perf, parity = {}, [], {}, {}
    try:
        for variant in args.variants:
            base, budget = parse_variant(variant)
            spec = VARIANTS[base]
            kind = spec["kind"]
            t0 = time.perf_counter()
            if kind == "baseline":
                system = BM25System() if base == "bm25" else KeywordSystem()
                rows, _agr, _m = run_units(system, units_all, variant, args.top_k, harness_budget_tokens=budget)
            elif kind == "inproc":
                sysm = CvInProcessSystem(workdir / base, extract_memory=spec["extract_memory"],
                                         include_memories=spec["include_memories"],
                                         full_block=spec.get("full_block", False),
                                         block_level=spec.get("block_level", False),
                                         strategy=spec["strategy"])
                rows, agr, _m = run_units(sysm, units_all, variant, args.top_k,
                                          disk_path_fn=lambda u, root=workdir / base: root / u["unit_id"])
                parity[variant] = agr
            else:
                if spec.get("dense") and not args.embed_url:
                    not_run[variant] = ("NOT RUN: 未提供 Embedding 端点 (--embed-url / --embed-model)。本机无已授权、"
                                        "零费用的向量服务, 不以模拟结果冒充真实模型成绩。")
                    continue
                # 每个方案独立的租户根目录: 不同方案不得复用彼此已写入的租户
                http_root = workdir / ("http-" + re.sub(r"[^A-Za-z0-9]+", "_", variant)) / "tenants"
                with _EvidenceEnv(spec.get("env")):
                    if spec.get("dense"):
                        os.environ["CV_EMBEDDINGS_URL"] = args.embed_url
                        if args.embed_model:
                            os.environ["CV_EMBEDDINGS_MODEL"] = args.embed_model
                        if os.environ.get(args.embed_key_env or ""):
                            os.environ["CV_EMBEDDINGS_KEY"] = os.environ[args.embed_key_env]
                    http = CvHttpSystem(http_root.parent, strategy=spec.get("strategy"), budget=budget)
                    http.start()
                    try:
                        rows, agr, _m = run_units(
                            http, units_all, variant, args.top_k, http=True,
                            disk_path_fn=lambda u: http_root / aml_adapter_safe_tenant(u["user_id"]))
                        # 服务重启视角: 同一批租户 Vault 重新打开后检索, 结果 ID 序列必须一致
                        t1 = time.perf_counter()
                        nomem, stats = cold_reopen(units_all, rows, http_root, args.top_k,
                                                   strategy=spec.get("strategy"), budget=budget,
                                                   with_nomem=(base == "cv-aml"))
                        if nomem:
                            rows_all.extend(nomem)
                            perf["cv-aml-nomem"] = {"search": M.latency_summary([r["search_latency_ms"] for r in nomem]),
                                                    "wall_seconds": round(time.perf_counter() - t1, 1)}
                        perf.setdefault(variant, {})["index_reload_ms"] = stats["index_reload_ms"]
                        parity[f"{variant}-restart"] = {k: v for k, v in stats.items() if k != "index_reload_ms"}
                    finally:
                        http.stop()
                    for key in ("CV_EMBEDDINGS_URL", "CV_EMBEDDINGS_MODEL", "CV_EMBEDDINGS_KEY"):
                        os.environ.pop(key, None)
                    parity[variant] = agr
            wall = time.perf_counter() - t0
            rows_all.extend(rows)
            perf[variant] = {**perf.get(variant, {}), **performance(rows, wall)}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
        for key in ("CV_EMBEDDINGS_URL", "CV_EMBEDDINGS_MODEL", "CV_EMBEDDINGS_KEY"):
            os.environ.pop(key, None)

    summary = {}
    for variant in dict.fromkeys(r["variant"] for r in rows_all):
        summary[variant] = summarize_variant([r for r in rows_all if r["variant"] == variant])
    primary = args.primary if args.primary in summary else next(iter(summary))
    failures = collect_failures(rows_all, primary=primary)
    diag = {}
    if args.diagnostics:
        import diagnostics
        diag = diagnostics.run_all(units_all, rows_all)
    meta = run_meta(args, manifest, len(units_all), cache_info=cache_info)
    return {"meta": meta, "summary": summary, "performance": perf, "attribution_parity": parity,
            "not_run": not_run, "failures": failures, "primary": primary, "diagnostics": diag, "rows": rows_all,
            "abstain_curve": abstain_curve(rows_all),
            "variants_doc": {v: variant_doc(v) for v in args.variants}}


def aml_adapter_safe_tenant(user_id: str) -> str:
    import aml_adapter
    return aml_adapter._safe_tenant_id(user_id)


def _validate_fixture_cache(out_dir: Path, expected: dict) -> list[str]:
    """校验缓存语料与当前请求参数/源文件是否完全一致; 返回不匹配原因列表 (空 = 命中)。"""
    manifest_path = out_dir / "manifest.json"
    if not manifest_path.is_file():
        return ["manifest_missing"]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ["manifest_corrupt"]
    if not isinstance(manifest, dict):
        return ["manifest_corrupt"]
    reasons: list[str] = []
    for fname in ("corpus.jsonl", "labels.jsonl"):
        p = out_dir / fname
        if not p.is_file() or p.stat().st_size == 0:
            reasons.append(f"missing_file:{fname}")
    for key, exp_val in expected.items():
        if exp_val is None or exp_val == "":
            continue
        act_val = manifest.get(key)
        if act_val != exp_val:
            reasons.append(f"{key}:{act_val!r}!={exp_val!r}")
    fps = manifest.get("fingerprints")
    if not isinstance(fps, dict):
        reasons.append("fingerprints_missing")
    else:
        for fname, fp_key in (("corpus.jsonl", "corpus_sha256"), ("labels.jsonl", "labels_sha256")):
            p = out_dir / fname
            exp_fp = fps.get(fp_key)
            if not exp_fp:
                reasons.append(f"fingerprint_missing:{fp_key}")
            elif p.is_file() and p.stat().st_size > 0:
                act_fp = build_corpus.sha256_file(p)
                if act_fp != exp_fp:
                    reasons.append(f"fingerprint_mismatch:{fname}")
    return reasons


def ensure_fixtures(args):
    """加载或按配置指纹安全重建评测语料, 杜绝静默复用错配缓存。

    返回 ``(corpus, labels, manifest, cache_info)``。
    """
    suite = getattr(args, "suite", "v1") or "v1"
    policy = getattr(args, "chunk_policy", None) or "official"
    custom_dir = getattr(args, "fixtures_dir", None)
    force_rebuild = bool(getattr(args, "rebuild", False))

    if suite == "v2":
        import build_v2
        out = Path(custom_dir) if custom_dir else build_v2.FIXTURES_V2
        all_levels = args.noise == "all"
        expected = {
            "suite": "v2",
            "generator": build_v2.GENERATOR_V2_VERSION,
            "corpus_schema_version": build_corpus.CORPUS_SCHEMA_VERSION,
            "seed": args.seed,
            "all_noise_levels": all_levels,
            "chunk_policy": policy,
            "source_fingerprint": build_corpus.source_fingerprint(build_v2.SCENARIOS_V2),
        }
        reasons = ["forced_rebuild"] if force_rebuild else _validate_fixture_cache(out, expected)
        if reasons:
            print(f"[aml_bench] 缓存重建 (suite=v2, dir={out}): {', '.join(reasons)}", file=sys.stderr)
            build_v2.build_v2(seed=args.seed, all_noise_levels=all_levels, policy=policy, out_dir=out, quiet=True)
            cache_info = {"cache_hit": False, "cache_rebuilt": True, "rebuild_reason": reasons}
        else:
            cache_info = {"cache_hit": True, "cache_rebuilt": False, "rebuild_reason": []}
        corpus, labels, manifest = build_corpus.load_fixtures(out)
        return corpus, labels, manifest, cache_info

    if suite == "scale":
        import build_v2
        out = Path(custom_dir) if custom_dir else build_v2.FIXTURES_SCALE
        size = int(getattr(args, "scale_size", 0) or 10)
        if size not in build_v2.SCALE_SIZES:
            raise SystemExit(f"规模套件的会话数只能是 {build_v2.SCALE_SIZES} 之一")
        size_dir = out / f"sessions_{size}"
        expected = {
            "suite": "scale",
            "generator": build_v2.GENERATOR_SCALE_VERSION,
            "corpus_schema_version": build_corpus.CORPUS_SCHEMA_VERSION,
            "seed": args.seed,
            "chunk_policy": policy,
            "sessions": size,
            "source_fingerprint": build_v2.scale_source_fingerprint(),
        }
        reasons = ["forced_rebuild"] if force_rebuild else _validate_fixture_cache(size_dir, expected)
        if reasons:
            print(f"[aml_bench] 缓存重建 (suite=scale, size={size}, dir={size_dir}): {', '.join(reasons)}", file=sys.stderr)
            build_v2.build_scale(seed=args.seed, sizes=(size,), policy=policy, out_dir=out, quiet=True)
            cache_info = {"cache_hit": False, "cache_rebuilt": True, "rebuild_reason": reasons}
        else:
            cache_info = {"cache_hit": True, "cache_rebuilt": False, "rebuild_reason": []}
        corpus, labels, manifest = build_v2.load_scale(out, size)
        return corpus, labels, manifest, cache_info

    all_levels = args.noise == "all"
    repos_dir = Path(getattr(args, "scenarios", None)) if getattr(args, "scenarios", None) else (HERE / "scenarios")
    if custom_dir:
        out = Path(custom_dir)
    elif getattr(args, "scenarios", None):      # 冒烟 / 自测: 指定其它场景目录, 语料落在临时目录
        out = Path(tempfile.mkdtemp(prefix="aml_fixtures_"))
    else:
        out = build_corpus.FIXTURES_ALL if all_levels else build_corpus.FIXTURES
    expected = {
        "generator": build_corpus.GENERATOR_VERSION,
        "corpus_schema_version": build_corpus.CORPUS_SCHEMA_VERSION,
        "seed": args.seed,
        "all_noise_levels": all_levels,
        "chunk_policy": policy,
        "source_fingerprint": build_corpus.source_fingerprint(repos_dir),
    }
    reasons = ["forced_rebuild"] if force_rebuild else _validate_fixture_cache(out, expected)
    if reasons:
        print(f"[aml_bench] 缓存重建 (suite=v1, dir={out}): {', '.join(reasons)}", file=sys.stderr)
        build_corpus.build(seed=args.seed, all_noise_levels=all_levels, policy=policy,
                           out_dir=out, quiet=True, repos_dir=repos_dir)
        cache_info = {"cache_hit": False, "cache_rebuilt": True, "rebuild_reason": reasons}
    else:
        cache_info = {"cache_hit": True, "cache_rebuilt": False, "rebuild_reason": []}
    corpus, labels, manifest = build_corpus.load_fixtures(out)
    return corpus, labels, manifest, cache_info


def performance(rows, wall_s) -> dict:
    adds = [x for r in rows for x in r["add_latencies_ms"]]
    searches = [r["search_latency_ms"] for r in rows]
    disks = [r["disk_bytes"] for r in rows if r.get("disk_bytes")]
    n_adds = len(adds)
    return {
        "add": M.latency_summary(adds), "search": M.latency_summary(searches),
        "adds_total": n_adds, "add_errors": sum(r["add_errors"] for r in rows),
        "adds_per_second": round(n_adds / (sum(adds) / 1000.0), 1) if adds and sum(adds) > 0 else None,
        "index_build_seconds_per_unit": M._mean([sum(r["add_latencies_ms"]) / 1000.0 for r in rows]),
        "disk_bytes_per_unit_mean": M._mean(disks) if disks else None,
        "wall_seconds": round(wall_s, 1),
    }


def summarize_variant(rows):
    gold = [r for r in rows if not r.get("no_gold")]
    out = {"all": M.summarize(rows)}
    for key in ("split", "condition", "noise_level", "scenario", "language", "difficulty", "family", "no_answer_type"):
        out[f"by_{key}"] = M.group_rows(rows, key)
    tags = defaultdict(list)
    for r in rows:
        for t in _tags(r):
            tags[t].append(r)
    out["by_tag"] = {t: M.summarize(v) for t, v in sorted(tags.items())}
    out["paired_noise"] = M.paired_noise(rows)
    out["units_with_gold"] = len(gold)
    return out


def _tags(r):
    label_tags = r.get("difficulty_tags")
    return label_tags or []


def collect_failures(rows, primary, limit=150):
    """代表性失败案例 (主方案): 完全未召回 > 召回了消息但没带回事实 > 部分送达。"""
    if not primary:
        return []
    vr = [r for r in rows if r["variant"] == primary and not r.get("no_gold")]
    out = []
    for r in vr:
        if r.get("recall@100", 1.0) >= 1.0:
            continue
        if r.get("message_recall@100", 0) == 0:
            kind = "not_retrieved"             # 金标消息在前 100 条里从未被返回
        elif r.get("fact_recall@100", 0) == 0:
            kind = "retrieved_without_facts"   # 金标消息被返回了, 但摘录里没有任何关键事实
        else:
            kind = "partially_delivered"
        out.append({"task_id": r["task_id"], "unit_id": r["unit_id"], "split": r["split"], "condition": r["condition"],
                    "noise_level": r["noise_level"], "scenario": r["scenario"], "language": r["language"],
                    "tags": _tags(r), "failure_type": kind, "query": r.get("query", ""),
                    "recall@1": r.get("recall@1"), "recall@10": r.get("recall@10"),
                    "recall@100": r.get("recall@100"), "fact_recall@100": r.get("fact_recall@100"),
                    "message_recall@100": r.get("message_recall@100"),
                    "missing_facts": [d["fact"] for d in r.get("fact_delivery", []) if d["rank"] is None],
                    "delivered_facts": [d["fact"] for d in r.get("fact_delivery", []) if d["rank"] is not None],
                    "top_items": r.get("top_items", [])})
    order = {"not_retrieved": 0, "retrieved_without_facts": 1, "partially_delivered": 2}
    out.sort(key=lambda f: (order[f["failure_type"]], -(1 - (f["recall@100"] or 0)), f["task_id"], f["condition"]))
    # 分层保留: 每种失败类型 × 场景 × 语言 最多 2 条 (Relevant 与 Noisy 各一), 保证各类型都有代表
    picked, seen = [], Counter()
    for f in out:
        key = (f["failure_type"], f["scenario"], f["language"])
        if seen[key] >= 2:
            continue
        seen[key] += 1
        picked.append(f)
    return picked[:limit]


def abstain_curve(rows: list, step: float = 0.02) -> dict:
    """弃答阈值曲线: 用 observe 方案记录下来的 top-1 置信特征, 离线对一组阈值重放判定 (不重跑被测系统)。

    对每个 min_union_coverage: 有金标单元里被弃答的比例 (误弃答率)、无金标单元里返回空的比例 (真负例空返回率)、
    无金标单元里仍返回内容的比例 (误返回率)。判定函数就是引擎里的那一个 (cv_governance.decide)。
    """
    observe = [r for r in rows if isinstance(r.get("abstain"), dict) and r["abstain"].get("abstain_features") is not None]
    if not observe:
        return {}
    import cv_governance
    gold = [r for r in observe if not r.get("no_gold")]
    nogold = [r for r in observe if r.get("no_gold")]

    def run(th):
        fa = [r for r in gold if cv_governance.decide(r["abstain"]["abstain_features"], th, True, True)]
        te = [r for r in nogold if cv_governance.decide(r["abstain"]["abstain_features"], th, True, True)]
        return fa, te

    table = []
    x = 0.0
    while x <= 1.0001:
        th = cv_governance.AbstainThresholds(min_union_coverage=round(x, 2))
        fa, te = run(th)
        table.append({"min_union_coverage": round(x, 2),
                      "false_abstention_rate": round(len(fa) / len(gold), 4) if gold else None,
                      "true_negative_empty_rate": round(len(te) / len(nogold), 4) if nogold else None,
                      "false_positive_retrieval_rate": round(1 - len(te) / len(nogold), 4) if nogold else None,
                      "false_abstentions": len(fa), "true_negatives": len(nogold), "gold_units": len(gold)})
        x += step
    zero_fa = [t for t in table if t["false_abstention_rate"] == 0.0]
    return {"variant": observe[0]["variant"], "gold_units": len(gold), "no_gold_units": len(nogold),
            "defaults": cv_governance.AbstainThresholds().as_dict(),
            "best_true_negative_empty_at_zero_false_abstention": (max(t["true_negative_empty_rate"] or 0 for t in zero_fa)
                                                                  if zero_fa else None),
            "table": table}


def run_meta(args, manifest, n_units, cache_info=None):
    commit, dirty = None, None
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                                timeout=10).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
                                    capture_output=True, text=True, timeout=10).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    import cv
    ci = cache_info or {"cache_hit": None, "cache_rebuilt": None, "rebuild_reason": []}
    return {
        "benchmark": "AML-inspired Coding Memory Proxy Benchmark",
        "disclaimer": "自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。",
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git_commit": commit, "git_dirty": dirty, "cv_version": getattr(cv, "VERSION", ""),
        "python": sys.version.split()[0], "platform": platform.platform(),
        "cpu_count": os.cpu_count(), "peak_rss_mb": peak_rss_mb(),
        "seed": args.seed, "requested_seed": args.seed,
        "actual_corpus_seed": manifest.get("seed"),
        "corpus_fingerprint": (manifest.get("fingerprints") or {}).get("corpus_sha256"),
        "generator_version": manifest.get("generator"),
        "cache_hit": ci.get("cache_hit"),
        "cache_rebuilt": ci.get("cache_rebuilt"),
        "rebuild_reason": list(ci.get("rebuild_reason") or []),
        "top_k": args.top_k, "split": args.split, "noise": args.noise,
        "chunk_policy": getattr(args, "chunk_policy", None) or "official",
        "suite": getattr(args, "suite", "v1") or "v1", "scale_size": getattr(args, "scale_size", None),
        "variants": list(args.variants), "units_evaluated": n_units, "primary": args.primary,
        "corpus": {k: manifest[k] for k in ("generator", "corpus_schema_version", "seed", "all_noise_levels",
                                            "chunk_policy", "source_fingerprint", "fingerprints",
                                            "repos", "tasks", "tasks_by_split", "units", "units_by_split",
                                            "units_by_condition", "units_by_noise_level", "default_units",
                                            "messages_total", "words_per_unit", "requests_per_unit", "holdout_repos",
                                            "suite", "sessions", "by_split_detail") if k in manifest},
    }


# ================================================================ 报告

COLS = [("recall@1", "R@1"), ("recall@5", "R@5"), ("recall@10", "R@10"), ("recall@20", "R@20"),
        ("recall@100", "R@100"), ("mrr@10", "MRR@10"), ("ndcg@10", "nDCG@10"), ("precision@5", "P@5"),
        ("fact_recall@100", "FactRec@100"), ("all_groups_delivered@100", "完整证据率"),
        ("message_recall@100", "MsgRec@100"), ("session_recall@100", "SessRec@100")]


def _fmt(v, pct=True):
    if v is None:
        return "—"
    return f"{v * 100:.1f}" if pct else f"{v:.3f}"


def table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def render_report(res: dict) -> str:
    meta, summary = res["meta"], res["summary"]
    primary = res.get("primary") or next(iter(summary))
    L = [f"# AML 代理评测报告 — {meta['generated_at']} (套件: {meta.get('suite', 'v1')}"
        + (f", {meta['scale_size']} 条历史会话" if meta.get("suite") == "scale" else "") + ")", ""]
    L += ["> **定位**: " + meta["disclaimer"] +
          " 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。", ""]
    L += ["## 运行信息", ""]
    L += [f"- Git commit: `{meta['git_commit']}`{' (工作树有未提交改动)' if meta['git_dirty'] else ''}; "
          f"Context Vault `{meta['cv_version']}`; Python {meta['python']}; {meta['platform']}",
          f"- 语料: `{meta['corpus']['generator']}` requested_seed={meta.get('requested_seed', meta['seed'])}, "
          f"actual_corpus_seed={meta.get('actual_corpus_seed', meta['corpus']['seed'])}, "
          f"cache={'hit' if meta.get('cache_hit') else 'rebuilt'}"
          + (f" ({','.join(meta['rebuild_reason'])})" if meta.get("rebuild_reason") else "")
          + f", 分块 `{meta['corpus']['chunk_policy']}`, "
          + (f"指纹 `{meta['corpus']['fingerprints']['corpus_sha256'][:16]}…`; " if meta['corpus'].get("fingerprints") else "")
          + " "
          + f"{meta['corpus'].get('repos', '—')} 仓库 / {meta['corpus'].get('tasks', '—')} 任务 / {meta['corpus'].get('units', '—')} 单元 "
          + (f"(默认单元 {meta['corpus']['default_units']}); " if "default_units" in meta["corpus"] else "; ")
          + f"本次评估 {meta['units_evaluated']} 单元, top_k={meta['top_k']}; "
          f"有金标单元平均 {summary[next(iter(summary))]['all'].get('mean_groups_per_unit')} 个证据组",
          f"- 峰值常驻内存: {meta['peak_rss_mb']} MiB", ""]
    L += ["## 检索方案", ""]
    for v, doc in res["variants_doc"].items():
        if v not in res["not_run"]:
            L.append(f"- **{v}** — {doc}")
    for v, why in res["not_run"].items():
        L.append(f"- **{v}** — {why}")
    L += ["", "## 方案对比 (主指标, 全部评估单元)", ""]
    rows = []
    for v, s in summary.items():
        a = s["all"]
        rows.append([v, a["gold_units"], *(_fmt(a.get(k)) for k, _c in COLS)])
    L.append(table(["方案", "有金标单元", *[c for _k, c in COLS]], rows))
    L += ["", "### Token 效率 (全部评估单元; 聚合比值, 分母 = 有金标单元的返回 token 总量)", ""]
    rows = []
    for v, s in summary.items():
        a = s["all"]
        rows.append([v, _fmt(a.get("returned_tokens"), False), _fmt(a.get("n_items"), False),
                     _fmt(a.get("gold_items"), False), _fmt(a.get("merged_items"), False),
                     _fmt(a.get("gold_items_per_1k_tokens"), False), _fmt(a.get("facts_per_1k_tokens"), False),
                     _fmt(a.get("no_gold_false_positive_rate"))])
    L.append(table(["方案", "返回 token/次", "返回条数/次", "带事实证据条数/次", "合并条目数/次",
                    "有效证据/千 token", "送达事实/千 token", "无金标误返回率"], rows))
    L += ["", "> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。"
          "绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。", ""]
    L += ["## Relevant vs Noisy", ""]
    rows = []
    for v, s in summary.items():
        rel = s["by_condition"].get("relevant", {})
        noi = s["by_condition"].get("noisy", {})
        pn = s["paired_noise"]
        rows.append([v,
                     *(_fmt(rel.get(k)) for k in ("recall@1", "recall@10", "recall@100", "fact_recall@100")),
                     *(_fmt(noi.get(k)) for k in ("recall@1", "recall@10", "recall@100", "fact_recall@100")),
                     _fmt(pn.get("robustness_ratio")), _fmt(pn.get("recall10_fully_solved_relevant_dropped_under_noise"))])
    L.append(table(["方案", "Rel R@1", "Rel R@10", "Rel R@100", "Rel FactRec@100",
                    "Noisy R@1", "Noisy R@10", "Noisy R@100", "Noisy FactRec@100", "鲁棒性比值*", "完全解决→跌落†"], rows))
    L += ["", "* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, "
          "Noisy 下跌到 100% 以下的比例。", ""]
    if any(s["by_noise_level"].get("2") for s in summary.values()):
        L += ["## 噪声强度曲线 (Noisy, 四档)", ""]
        rows = []
        for v, s in summary.items():
            cells = []
            for lv in ("1", "2", "3", "4"):
                g = s["by_noise_level"].get(lv)
                cells.append(f"{_fmt(g.get('recall@10'))} / {_fmt(g.get('fact_recall@100'))}" if g else "—")
            rows.append([v, *cells])
        L.append(table(["方案", "L1 低 (R@10 / FactRec@100)", "L2 中低", "L3 中高", "L4 高"], rows))
        L.append("")
    L += [f"## 分场景 ({primary}, 全部评估单元)", ""]
    if primary in summary:
        rows = []
        for scn, g in summary[primary]["by_scenario"].items():
            if g.get("no_gold_units") and not g.get("gold_units"):
                rows.append([scn, "无金标", "—", "—", "—", _fmt(g.get("no_gold_misleading_top5_rate")),
                             _fmt(g.get("no_gold_empty_return_rate"))])
            else:
                rows.append([scn, g["gold_units"], _fmt(g.get("recall@10")), _fmt(g.get("recall@100")),
                             _fmt(g.get("fact_recall@100")), "—", "—"])
        L.append(table(["场景", "单元", "R@10", "R@100", "FactRec@100", "误导进前5", "空返回"], rows))
        L.append("")
    L += ["## 按困难标签 (R@100 / MRR@10 / 有金标单元)", ""]
    tags_all = sorted({t for s in summary.values() for t in s.get("by_tag", {})})
    rows = []
    for v, s in summary.items():
        row = [v]
        for t in tags_all:
            g = s.get("by_tag", {}).get(t)
            row.append(f"{_fmt(g.get('recall@100'))} / {_fmt(g.get('mrr@10'))} / {g.get('gold_units')}" if g else "—")
        rows.append(row)
    L.append(table(["方案", *tags_all], rows))
    L += ["", "## 语言 / 难度", ""]
    rows = []
    for v, s in summary.items():
        for key in ("language", "difficulty"):
            for name, g in s[f"by_{key}"].items():
                if g.get("gold_units"):
                    rows.append([v, key, name, g["gold_units"], _fmt(g.get("recall@10")), _fmt(g.get("fact_recall@100"))])
    L.append(table(["方案", "维度", "取值", "单元", "R@10", "FactRec@100"], rows))
    L += ["## 工程记忆能力", ""]
    rows = []
    for v, s in summary.items():
        a = s["all"]
        rows.append([v, a.get("multi_evidence_units"), _fmt(a.get("multi_evidence_recall@10")),
                     _fmt(a.get("multi_evidence_fact_recall@100")),
                     _fmt(s["paired_noise"].get("robustness_ratio")),
                     f"{_fmt(a.get('stale_evidence_top5_rate'))} / {_fmt(a.get('stale_outranks_gold_rate'))}",
                     f"{_fmt(a.get('failed_solution_top5_rate'))} / {_fmt(a.get('failed_outranks_gold_rate'))}",
                     _fmt(a.get("no_gold_empty_return_rate")), _fmt(a.get("no_gold_misleading_top5_rate")),
                     _fmt(a.get("no_gold_returned_tokens"), False)])
    L.append(table(["方案", "多证据单元", "多证据 R@10", "多证据 FactRec@100", "噪声鲁棒性",
                    "过期证据 前5% / 压过有效证据%", "已证伪方案 前5% / 压过有效证据%",
                    "无金标: 空返回%", "无金标: 误导进前5%", "无金标: 返回 token"], rows))
    L += ["", "> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。"
          "无金标列为 `no_relevant_history` 任务 (未评估时为 —)。", ""]
    L += ["## 工程性能", ""]
    rows = []
    for v, p in res["performance"].items():
        a, s = p.get("add") or {k: None for k in ("p50", "p95", "p99")}, p["search"]
        if a.get("p50") is None:
            rows.append([v, "—", "—", "—", "—", _fmt(s["p50"], False), _fmt(s["p95"], False), _fmt(s["p99"], False),
                         "—", "—", _fmt(res["summary"].get(v, {}).get("all", {}).get("returned_tokens"), False),
                         _fmt(res["summary"].get(v, {}).get("all", {}).get("n_items"), False)])
            continue
        rows.append([v, _fmt(a["p50"], False), _fmt(a["p95"], False), _fmt(a["p99"], False), p["adds_per_second"],
                     _fmt(s["p50"], False), _fmt(s["p95"], False), _fmt(s["p99"], False),
                     round((p["index_build_seconds_per_unit"] or 0) * 1000, 1),
                     round((p["disk_bytes_per_unit_mean"] or 0) / 1024, 1),
                     _fmt(res["summary"][v]["all"].get("returned_tokens"), False), _fmt(res["summary"][v]["all"].get("n_items"), False)])
    L.append(table(["方案", "Add p50 ms", "Add p95 ms", "Add p99 ms", "Add/s", "Search p50 ms", "Search p95 ms",
                    "Search p99 ms", "建索引 ms/单元", "磁盘 KiB/单元", "返回 token/次", "返回条数/次"], rows))
    for v, p in res["performance"].items():
        rl = p.get("index_reload_ms")
        if rl:
            L += ["", f"{v} 服务重启后重新打开租户 (加载索引 + 记忆表): p50 {round(rl['p50'], 1)} ms, "
                  f"p95 {round(rl['p95'], 1)} ms; 热 / 冷结果 ID 序列一致率 "
                  f"{_fmt((res['attribution_parity'].get(v + '-restart') or {}).get('restart_parity_rate'))}%。"]
    if res.get("abstain_curve"):
        L += ["", "## 弃答阈值曲线 (observe 方案: " + str(res["abstain_curve"]["variant"]) + ")", ""]
        L.append("对记录下来的置信特征离线重放弃答判定。误弃答 = 有相关证据却返回空 (代价最高); "
                 "真负例空返回 = 无相关历史的查询返回空 (期望的行为)。")
        L.append("")
        rows = [[f"{t['min_union_coverage']:.2f}", _fmt(t["false_abstention_rate"]), _fmt(t["true_negative_empty_rate"]),
                 _fmt(t["false_positive_retrieval_rate"])] for t in res["abstain_curve"]["table"][::5]]
        L.append(table(["min_union_coverage", "误弃答率 (有金标)", "真负例空返回率 (无金标)", "误返回率 (无金标)"], rows))
        L.append("")
    L += ["", "## 诊断实验", ""]
    if res.get("diagnostics"):
        L += render_diagnostics(res["diagnostics"])
    else:
        L.append("本次运行未包含诊断实验 (`--diagnostics`)。")
    L += ["", f"## 代表性失败案例 ({primary})", ""]
    if res["failures"]:
        L.append(table(["场景", "条件", "噪声", "失败类型", "R@10", "FactRec@100"],
                       [[f["scenario"], f["condition"], f["noise_level"], f["failure_type"],
                         _fmt(f["recall@10"]), _fmt(f["fact_recall@100"])] for f in res["failures"][:20]]))
        L.append("")
        for f in res["failures"][:12]:
            L += [f"### `{f['task_id']}` — {f['scenario']} / {f['condition']} / L{f['noise_level']} — {f['failure_type']}", ""]
            L.append(f"- 查询: {f['query'][:260]}")
            L.append(f"- 指标: R@10 {_fmt(f['recall@10'])}, R@100 {_fmt(f['recall@100'])}, "
                     f"FactRec@100 {_fmt(f['fact_recall@100'])}, MsgRec@100 {_fmt(f['message_recall@100'])}")
            if f.get("missing_facts"):
                L.append("- 未送达的关键事实: " + "; ".join(f"`{x}`" for x in f["missing_facts"][:4]))
            for i, it in enumerate(f.get("top_items", [])[:3], start=1):
                L.append(f"  - top{i} [{it.get('source', '')}]: {it.get('content', '')[:170].replace(chr(10), ' ')}")
            L.append("")
    else:
        L.append(f"{primary} 在全部有金标单元上 R@100 = 100%, 无失败案例。")
    L += ["", "## 未运行 / 限制", ""]
    for v, why in res["not_run"].items():
        L.append(f"- {v}: {why}")
    L.append("- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。")
    return "\n".join(L) + "\n"


def render_diagnostics(d: dict) -> list[str]:
    L = []
    for key, val in d.items():
        L.append(f"### {val.get('question', key)}")
        L.append("")
        L.append(f"方法: {val.get('method', '')}")
        L.append("")
        body = {k: v for k, v in val.items() if k not in ("question", "method", "checkpoints")}
        L.append("```json")
        L.append(json.dumps(body, ensure_ascii=False, indent=1))
        L.append("```")
        for cp in val.get("checkpoints", []):
            L.append(f"- {cp['snapshots']} 快照: Add p50 {cp['add_p50_ms']} ms / p95 {cp['add_p95_ms']} ms, "
                     f"重载索引 {cp['reload_index_ms']} ms, 磁盘 {cp['vault_mb']} MiB")
        L.append("")
    return L


def write_outputs(res: dict, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "results.json", "w", encoding="utf-8", newline="\n") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    # summary.json = 除逐单元 rows 外的全部内容 (入库用; 完整 results.json 体积大, 只留本地, 可由种子重建)
    with open(out_dir / "summary.json", "w", encoding="utf-8", newline="\n") as fh:
        json.dump({k: v for k, v in res.items() if k != "rows"}, fh, ensure_ascii=False, indent=1)
    with open(out_dir / "report.md", "w", encoding="utf-8", newline="\n") as fh:
        fh.write(render_report(res))
    # 指标表: 方案 × 范围 (全部 / 划分 / 条件 / 噪声档 / 场景 / 语言 / 难度 / 标签)
    with open(out_dir / "metrics.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        keys = ["units", "gold_units"] + list(M.METRIC_KEYS) + [
            "all_groups_delivered@10", "all_groups_delivered@100", "gold_hit_but_no_fact_rate",
            "multi_evidence_units", "multi_evidence_recall@10", "multi_evidence_fact_recall@100",
            "mean_groups_per_unit", "has_stale_units", "stale_evidence_top5_rate", "stale_outranks_gold_rate",
            "stale_message_share", "has_failed_units", "failed_solution_top5_rate", "failed_outranks_gold_rate",
            "no_gold_empty_return_rate", "no_gold_misleading_top5_rate", "no_gold_returned_tokens",
            "no_gold_false_positive_rate", "gold_items_per_1k_tokens", "facts_per_1k_tokens"]
        w.writerow(["variant", "scope", *keys])
        for v, s in res["summary"].items():
            scopes = [("all", s["all"])] + [(f"{k}:{name}", g) for k in ("split", "condition", "noise_level",
                                                                         "scenario", "language", "difficulty", "tag")
                                            for name, g in s[f"by_{k}"].items()]
            for name, g in scopes:
                w.writerow([v, name, *[g.get(k) for k in keys]])
    with open(out_dir / "units.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        cols = ["variant", *META_KEYS, "no_gold", "n_groups", "n_items", "recall@1", "recall@5", "recall@10",
                "recall@20", "recall@100", "mrr@10", "ndcg@10", "precision@5", "fact_recall@100",
                "message_recall@100", "session_recall@100", "returned_chars", "returned_tokens",
                "search_latency_ms", "stale_rank", "failed_rank", "misleading_rank", "first_fact_rank",
                "stale_outranks_gold", "failed_outranks_gold", "gold_items", "merged_items"]
        w.writerow(cols)
        for r in res["rows"]:
            tags = ";".join(_tags(r))
            w.writerow([r.get(c) if c != "difficulty_tags" else tags for c in cols])


def ledger_holdout(res: dict, ledger: Path):
    """保留测试集只能作为冻结参考: 每次评估 holdout 都登记一行, 报告里提示累计次数。
    dev 划分与规模压力套件 (程序化、无 dev / holdout 之分) 不登记。"""
    if res["meta"]["split"] == "dev" or res["meta"].get("suite") == "scale":
        return 0
    ledger.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    if ledger.is_file():
        n = sum(1 for _ in ledger.read_text(encoding="utf-8").splitlines() if _.strip())
    cfg = hashlib.sha256(json.dumps({k: res["meta"][k] for k in ("variants", "top_k", "seed", "split", "noise")},
                                    sort_keys=True).encode()).hexdigest()[:12]
    with open(ledger, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps({"at": res["meta"]["generated_at"], "git_commit": res["meta"]["git_commit"],
                             "config": cfg, "corpus": res["meta"]["corpus"]["fingerprints"]["corpus_sha256"][:16],
                             "units": res["meta"]["units_evaluated"]}, ensure_ascii=False) + "\n")
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="AML-inspired Coding Memory Proxy Benchmark 运行器")
    ap.add_argument("--variants", nargs="+", default=list(DEFAULT_VARIANTS),
                    help="方案名 (可用 '@<token 数)' 后缀指定预算, 如 cv-ev-budget@2048; 见 VARIANTS)")
    ap.add_argument("--split", choices=("dev", "holdout", "all"), default="all")
    ap.add_argument("--noise", choices=("default", "all"), default="default")
    ap.add_argument("--seed", type=int, default=20261220)
    ap.add_argument("--top-k", type=int, default=100)
    ap.add_argument("--rebuild", action="store_true", help="强制重建语料")
    ap.add_argument("--chunk-policy", choices=("official", "session"), default="official",
                    help="分块策略 (official = 官方默认消息边界分块, session = 整会话一次 Add)")
    ap.add_argument("--fixtures-dir", default=None, help=argparse.SUPPRESS)  # 自测: 隔离语料缓存目录
    ap.add_argument("--diagnostics", action="store_true", help="运行 7 个已知问题的诊断实验")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 个单元 (冒烟)")
    ap.add_argument("--tag", default="", help="结果目录名后缀")
    ap.add_argument("--primary", default="cv-aml", help="分场景 / 失败案例 / 消融分析针对的方案名")
    ap.add_argument("--embed-url", default=None, help="E 方案: OpenAI 兼容 Embedding 端点")
    ap.add_argument("--embed-model", default=None, help="E 方案: 向量模型名")
    ap.add_argument("--embed-key-env", default="CV_AML_EMBED_KEY", help="E 方案: 存放密钥的环境变量名")
    ap.add_argument("--no-cold", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--scenarios", default=None, help=argparse.SUPPRESS)  # 自测: 指定场景目录
    ap.add_argument("--suite", choices=SUITES, default="v1",
                    help="v1 = 第一阶段冻结语料 (默认); v2 = 第二阶段高难任务; scale = 规模压力套件 (与 --scale-size 搭配)")
    ap.add_argument("--scale-size", type=int, default=10, help="规模套件每个单元的历史会话数 (10 / 50 / 100 / 500)")
    ap.add_argument("--results-dir", default=str(RESULTS), help=argparse.SUPPRESS)
    ap.add_argument("--ledger-dir", default=None,
                    help=argparse.SUPPRESS)  # holdout 账本目录 (缺省与 --results-dir 同目录)
    args = ap.parse_args(argv)
    res = run(args)
    # holdout 账本: 缺省与结果同目录 (自测 / 冒烟因此只写自己的临时目录); 正式评估由编排器用 --ledger-dir 指到
    # results/ 下的规范位置, 换一个输出目录不会绕过累计计数
    ledger = Path(args.ledger_dir or args.results_dir) / (
        "holdout_runs_v2.jsonl" if args.suite == "v2" else HOLDOUT_LEDGER.name)
    prior = ledger_holdout(res, ledger)
    name = dt.datetime.now().strftime("%Y%m%d-%H%M%S") + (f"-{args.tag}" if args.tag else "")
    out_dir = Path(args.results_dir) / name
    write_outputs(res, out_dir)
    print(render_report(res))
    print(f"\n结果已写入 {out_dir}")
    if prior:
        print(f"注意: 这是第 {prior + 1} 次评估 holdout 划分 (见 {ledger})。保留测试集只应用于最终确认, 不应用于反复调参。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
