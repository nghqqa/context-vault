#!/usr/bin/env python3
"""诊断实验 — 用可复现的实验回答 P3 列出的 7 个"仅凭读代码不能下结论"的问题。

    python benchmarks/aml_bench/diagnostics.py            # 全部实验, 结果打印为 JSON
    由 run_bench.py --diagnostics 自动调用, 结果并入 results.json / report.md。

每个实验是一个独立函数, 返回 {"question", "method", ...findings}; 只使用本评测的合成语料与进程内临时
Vault, 不联网、不调用任何外部模型。
"""
from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path
import random
import shutil
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools"))

import metrics as M  # noqa: E402
from textutil import norm_key, token_list  # noqa: E402

EXCERPT_CHARS = 400      # 引擎摘录窗口 (cv_rank.context_results)
TOOL_INDEX_CHARS = 500   # tool 块只有前 500 字符进入索引 (cv_rank.block_text)
NARR_WORDS_CAP = 180     # 叙述块只有前 180 个 ASCII 词进入索引 (cv_rank.NARR_WORDS_CAP)


def _tmpdir(prefix="aml_diag_"):
    return Path(tempfile.mkdtemp(prefix=prefix))


def _dir_mb(path: Path) -> float:
    return sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file()) / 1048576.0


def _unit_vec(rng, dim):
    v = [rng.gauss(0, 1) for _ in range(dim)]
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def kendall_tau(a: list, b: list) -> float:
    """同一元素集合的两个顺序的 Kendall tau。"""
    common = [x for x in a if x in set(b)]
    pos = {k: i for i, k in enumerate(b)}
    n = len(common)
    if n < 2:
        return 1.0
    conc = disc = 0
    for i in range(n):
        for j in range(i + 1, n):
            if (pos[common[i]] - pos[common[j]]) * (i - j) > 0:
                conc += 1
            else:
                disc += 1
    return (conc - disc) / max(conc + disc, 1)


def message_text(corpus_unit: dict, o: dict) -> str:
    return corpus_unit["add_requests"][o["req"]]["messages"][o["msg"]]["content"]


# ================================================================ Q1: 摘录窗口与索引头部

def excerpt_window_loss(units: list[tuple[dict, dict]]) -> dict:
    """逐条金标关键事实: 即使排序完美, 它是否能出现在返回内容里?

    三道结构性闸门 (任一不过即"排序对了也拿不到"):
      G1 索引头部  — tool 消息只有前 500 字符、叙述消息只有前 180 个词能被词法匹配 (影响能否被召回);
      G2 摘录窗口  — 引擎按首个查询词定位取 400 字符窗口, 找不到则取开头 400 字符;
      G3 每 Add 一条 — 同一快照 (Add 请求) 只能返回一条摘录。
    """
    facts = window_lost = head_lost = tool_lost = 0
    per_scenario: dict[str, list[int]] = {}
    multi_gold_requests = 0
    requests_with_gold = 0
    for corpus_unit, label in units:
        stat = per_scenario.setdefault(label["scenario"], [0, 0, 0])
        reqs_with_gold = {}
        for g in label["gold"]:
            for f in g["key_facts"]:
                facts += 1
                stat[0] += 1
                hit = False
                for ev in g["ev"]:
                    o = label["oracle"][ev]
                    reqs_with_gold.setdefault(o["req"], set()).add(ev)
                    text = message_text(corpus_unit, o)
                    nf = norm_key(f)
                    low = text.lower()
                    if o["role"] == "tool":
                        # tool 块: 摘录 = 前 500 字符 (block_text 截断), 索引词也只来自这 500 字符
                        if nf in norm_key(text[:TOOL_INDEX_CHARS]):
                            hit = True
                        else:
                            tool_lost += 1
                            stat[2] += 1
                    else:
                        # G1: 关键事实的内容词必须落在可被索引的头部 (tool: 前 500 字符; 叙述: 前 180 词)
                        head_tokens = set(token_list(text[:TOOL_INDEX_CHARS] if o["role"] == "tool"
                                                     else " ".join(token_list(text)[:NARR_WORDS_CAP])))
                        ft = set(token_list(f))
                        if ft and not ft <= head_tokens:
                            head_lost += 1
                        first = token_list(label["query"])
                        pos = low.find(first[0]) if first else -1
                        start = max(0, pos - 200)
                        window = text[start:start + EXCERPT_CHARS]
                        if nf in norm_key(window):
                            hit = True
                        else:
                            window_lost += 1
                            stat[1] += 1
                if not hit:
                    stat[2] += 0
        for req, evs in reqs_with_gold.items():
            requests_with_gold += 1
            if len(evs) > 1:
                multi_gold_requests += 1
    return {
        "question": "Q1 context_results 每条演进链只返回一条约 400 字符摘录, 是否损失关键工程证据?",
        "method": "不依赖任何一次检索运行: 逐条金标关键事实检查它能否通过引擎的三道结构性闸门 —— "
                  f"G1 索引头部 (tool 前 {TOOL_INDEX_CHARS} 字符 / 叙述前 {NARR_WORDS_CAP} 词)、"
                  f"G2 摘录窗口 (按首个查询词定位取 {EXCERPT_CHARS} 字符, 否则取开头)、G3 每个 Add 请求只出一条摘录。",
        "gold_facts": facts,
        "facts_outside_excerpt_window": window_lost,
        "facts_outside_excerpt_window_rate": round(window_lost / facts, 4) if facts else None,
        "facts_beyond_indexed_head": head_lost,
        "facts_beyond_indexed_head_rate": round(head_lost / facts, 4) if facts else None,
        "facts_lost_to_tool_truncation": tool_lost,
        "add_requests_with_gold": requests_with_gold,
        "add_requests_with_multiple_gold_messages": multi_gold_requests,
        "per_scenario": {k: {"facts": v[0], "outside_window": v[1]} for k, v in sorted(per_scenario.items())},
    }


def excerpt_loss(rows: list[dict]) -> dict:
    """从逐单元检索结果对比 L2 (命中金标消息) 与 L3 (关键事实真的返回)。"""
    out = {}
    for variant in sorted({r["variant"] for r in rows}):
        vr = [r for r in rows if r["variant"] == variant and not r.get("no_gold")]
        if not vr:
            continue
        hit_msg = [r for r in vr if r.get("message_recall@100", 0) > 0]
        hit_no_fact = [r for r in hit_msg if r.get("fact_recall@100", 0) == 0]
        out[variant] = {
            "units": len(vr),
            "message_hit_units": len(hit_msg),
            "message_hit_but_zero_fact_units": len(hit_no_fact),
            "message_hit_but_zero_fact_rate": round(len(hit_no_fact) / len(hit_msg), 4) if hit_msg else None,
            "mean_message_recall@100": M._mean(r.get("message_recall@100") for r in vr),
            "mean_fact_recall@100": M._mean(r.get("fact_recall@100") for r in vr),
            "mean_recall@100": M._mean(r.get("recall@100") for r in vr),
            "mean_items_returned": M._mean(r.get("n_items") for r in vr),
        }
    return {
        "question": "Q1 (运行时对照) 命中了金标消息的单元里, 有多少没带回任何关键事实?",
        "method": "同一批单元上对比 L2 / L3 指标; cv-context-fullblock 与 cv-default 排序相同但返回整条消息, "
                  "二者之差即'内容窗口'单独造成的损失。",
        "findings": out,
    }


# ================================================================ Q2: 快照向量表示

def snapshot_repr_blindness() -> dict:
    """首条用户消息与 cwd 相同、后续修复完全不同的两个快照 → _snapshot_repr 是否相同。"""
    import aml_adapter
    from cv_semantic import _snapshot_repr

    tmp = _tmpdir()
    try:
        ad = aml_adapter.AMLMemoryAdapter(tmp)
        try:
            base = [{"role": "user", "timestamp": 1735689600000,
                     "content": "The nightly export job fails intermittently with a timeout."}]
            a = ad.add(base + [{"role": "assistant", "timestamp": 1735689660000,
                                "content": "Root cause: the cursor was left open. Fix: close the cursor in a finally block."}],
                       session_id="s-a", extract_memory=False)
            b = ad.add(base + [{"role": "assistant", "timestamp": 1735689660000,
                                "content": "Root cause: connection pool exhaustion. Fix: raise pool_max to 64 and add a statement timeout."}],
                       session_id="s-b", extract_memory=False)
            ra = _snapshot_repr(ad._idx.load_env(a["snapshot_id"]))
            rb = _snapshot_repr(ad._idx.load_env(b["snapshot_id"]))
        finally:
            ad.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {
        "question": "Q2 cv_semantic 主要对首条用户消息与目录做向量表示, 是否遗漏后续解决方案?",
        "method": "构造两个快照: 首条用户消息与 cwd 相同, 后续 assistant 给出完全不同的根因与修复; 比较 _snapshot_repr。",
        "repr_identical": ra == rb,
        "repr": ra,
        "finding": ("两个修复方案完全不同的快照得到逐字节相同的向量表示 → 稠密路径无法区分它们, 后续解决方案对向量不可见"
                    if ra == rb else "向量表示可以区分两个快照"),
    }


# ================================================================ Q3 / Q4: 独立稠密召回与 RRF 是否被抵消

class _OracleDense:
    """理想 Embedding (稠密排序的上界): 查询向量恒等于金标快照的向量, 其余为随机单位向量。不联网。"""

    available = True

    def __init__(self, gold_texts: list[str], all_texts: list[str], queries: list[str], dim=32, seed=7):
        self.model = "oracle-dense"
        rng = random.Random(seed)
        vecs = {t: _unit_vec(rng, dim) for t in set(all_texts) | set(queries)}
        anchor = vecs[gold_texts[0]] if gold_texts else _unit_vec(rng, dim)
        for q in queries:
            vecs[q] = anchor
        self._vecs = vecs

    def embed(self, texts):
        return [list(self._vecs[t]) for t in texts]


def dense_architecture_limits(units: list[tuple[dict, dict]]) -> dict:
    """给 cv-aml 换上理想 Embedding, 观察零命中单元能否被稠密召回、以及融合后的最终顺序。"""
    import aml_adapter
    import cv_semantic

    saved = cv_semantic.DenseProvider
    zero_hit = rescued = with_gold = comparable = 0
    tau_final = tau_hybrid = 0.0
    zero_examples = []
    try:
        for corpus_unit, label in units:
            if not label["gold"]:
                continue
            with_gold += 1
            tmp = _tmpdir()
            try:
                ad = aml_adapter.AMLMemoryAdapter(tmp)
                try:
                    snap_of_req = {}
                    for i, req in enumerate(corpus_unit["add_requests"]):
                        res = ad.add(req["messages"], session_id=req["session_id"], request_id=req["request_id"],
                                     extract_memory=False)
                        snap_of_req[i] = res["snapshot_id"]
                    sids = [snap_of_req[i] for i in range(len(snap_of_req))]
                    reprs = {sid: cv_semantic._snapshot_repr(ad._idx.load_env(sid)) for sid in sids}
                    gold_reqs = {o["req"] for o in label["oracle"] if o["kind"] == "gold"}
                    gold_reprs = [reprs[snap_of_req[i]] for i in gold_reqs if i in snap_of_req]
                    ctx = ad._idx.context(label["query"], limit=100)
                    oracle = _OracleDense(gold_reprs, list(reprs.values()), [label["query"]])
                    cv_semantic.DenseProvider = lambda **kw: oracle
                    res = ad.search(label["query"], top_k=100, include_memories=False)
                    if not ctx["results"]:
                        zero_hit += 1
                        if res["results"]:
                            rescued += 1
                        else:
                            zero_examples.append({"scenario": label["scenario"], "tags": label["difficulty_tags"],
                                                  "query": label["query"][:160]})
                    raw_order = [r["sid"] for r in ctx["results"]]
                    final = [i["sid"] for i in res["results"]]
                    hyb = cv_semantic.hybrid_search(ad._idx, tmp, label["query"], 100, provider=oracle)
                    hyb_order = [h["sid"] for h in hyb["hits"]]
                    if hyb.get("hybrid") and len(set(hyb_order)) >= 2:
                        comparable += 1
                        tau_final += kendall_tau(final, raw_order)
                        tau_hybrid += kendall_tau(hyb_order, raw_order)
                finally:
                    cv_semantic.DenseProvider = saved
                    ad.close()
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
    finally:
        cv_semantic.DenseProvider = saved
    return {
        "question": "Q3 混合检索是否只对 BM25 候选重排而无独立向量召回; Q4 适配器最终按原始分数重排是否抵消 RRF?",
        "method": "把 DenseProvider 换成理想 Embedding (查询向量恒等于金标快照的向量), 对每个有金标的单元观察: "
                  "(a) BM25 零命中的单元最终是否返回结果; (b) 最终顺序 / hybrid 顺序 / BM25 原始顺序 两两的 Kendall tau。",
        "units_with_gold": with_gold,
        "bm25_zero_hit_units": zero_hit,
        "bm25_zero_hit_rate": round(zero_hit / with_gold, 4) if with_gold else None,
        "dense_rescued_zero_hit_units": rescued,
        "zero_hit_examples": zero_examples[:8],
        "units_with_comparable_order": comparable,
        "mean_tau_final_vs_bm25_raw": round(tau_final / comparable, 4) if comparable else None,
        "mean_tau_hybrid_vs_bm25_raw": round(tau_hybrid / comparable, 4) if comparable else None,
    }


# ================================================================ Q5: 记忆融合

def memory_fusion_effect(rows: list[dict]) -> dict:
    """cv-aml (含记忆融合) 与 cv-aml-nomem (关闭记忆) 的逐单元配对差异。"""
    by_unit: dict = {}
    for r in rows:
        by_unit.setdefault(r["unit_id"], {})[r["variant"]] = r
    pairs = [(v["cv-aml"], v["cv-aml-nomem"]) for v in by_unit.values()
             if "cv-aml" in v and "cv-aml-nomem" in v and not v["cv-aml"].get("no_gold")]
    out = {}
    for key in ("recall@1", "recall@5", "recall@10", "recall@100", "fact_recall@100", "mrr@10", "ndcg@10"):
        a = M._mean(p[0].get(key) for p in pairs)
        b = M._mean(p[1].get(key) for p in pairs)
        out[key] = {"with_memory": a, "without_memory": b,
                    "delta": round(a - b, 6) if a is not None and b is not None else None}
    wins = sum(1 for p in pairs if p[0].get("recall@10", 0) > p[1].get("recall@10", 0))
    losses = sum(1 for p in pairs if p[0].get("recall@10", 0) < p[1].get("recall@10", 0))
    shares = []
    for r in rows:
        top = [i for i in (r.get("top_items") or [])[:5] if i.get("content")]
        if r["variant"] == "cv-aml" and top and not r.get("no_gold"):
            shares.append(sum(1 for i in top if i.get("source") == "memory") / len(top))
    return {
        "question": "Q5 记忆与快照分别归一化后合并, 是否导致低价值记忆占据高排名?",
        "method": "同一批租户 Vault 上对比 include_memories=True / False 的逐单元配对结果, 并统计 top-5 中记忆条目占比。",
        "pairs": len(pairs), "recall10_memory_wins": wins, "recall10_memory_losses": losses,
        "recall10_ties": len(pairs) - wins - losses,
        "mean_memory_share_top5": M._mean(shares),
        "metrics": out,
    }


# ================================================================ Q6: 链折叠 / 时间衰减 / 去重

def folding_decay_dedup(units: list[tuple[dict, dict]]) -> dict:
    """按 AML 协议写入 (每个 Add 是无 parent 的独立快照), 实测三项机制是否被触发。"""
    import aml_adapter
    from cv_rank import decay_factor

    tmp = _tmpdir()
    try:
        ad = aml_adapter.AMLMemoryAdapter(tmp)
        try:
            blocks_written = 0
            source_ts = []
            seen_tasks = set()
            picked = []
            for c, l in units:                      # 每个任务只取一个单元, 否则同任务的多个噪声档会互相重复
                if l["task_id"] not in seen_tasks:
                    seen_tasks.add(l["task_id"])
                    picked.append((c, l))
            for corpus_unit, label in picked[:80]:
                for req in corpus_unit["add_requests"]:
                    res = ad.add(req["messages"], session_id=req["session_id"], request_id=req["request_id"],
                                 extract_memory=True)
                    env = ad._idx.load_env(res["snapshot_id"])
                    blocks_written += len(env["conversation"])
                    source_ts.extend(b["ts"] for b in env["conversation"] if b.get("ts"))
            idx = ad._idx
            snapshots = len(idx.sids)
            with_parent = sum(1 for s in idx.sids if idx.parents.get(s))
            indexed = len(idx._doc_sid)
            now = time.time()
            ingest = [decay_factor(m.get("created_at") or "", now, idx.half_life, floor=0.65) for m in idx.meta.values()]
            source = [decay_factor(ts, now, idx.half_life, floor=0.65) for ts in source_ts]
            src_days = None
            if source_ts:
                try:
                    parse = lambda s: dt.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()
                    src_days = round((max(parse(t) for t in source_ts) - min(parse(t) for t in source_ts)) / 86400.0, 1)
                except ValueError:
                    src_days = None
        finally:
            ad.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {
        "question": "Q6 历史演进链合并、时间衰减和去重策略在工程场景中是否产生负面影响?",
        "method": "把前 80 个任务 (每任务一个单元) 的 Add 请求写入同一租户 (含记忆提取), 统计: 带 parent 的快照数 (链折叠的触发条件)、"
                  "被全局块去重排除的块数、时间衰减因子在'入库时刻 created_at'与'消息来源时间 ts'两种口径下的取值范围。",
        "snapshots": snapshots,
        "snapshots_with_parent": with_parent,
        "chain_folding_triggered": with_parent > 0,
        "blocks_written": blocks_written,
        "blocks_indexed": indexed,
        "blocks_dropped_by_global_dedup": blocks_written - indexed,
        "decay_factor_range_ingest_time": [round(min(ingest), 6), round(max(ingest), 6)] if ingest else None,
        "decay_factor_range_source_time": [round(min(source), 6), round(max(source), 6)] if source else None,
        "source_time_span_days": src_days,
    }


# ================================================================ Q7: Add 的扩展性

def add_scaling(units: list[tuple[dict, dict]], checkpoints=(100, 300, 600, 1000), sample: int = 40) -> dict:
    """同一租户持续 Add: 在若干规模点测单次 Add 延迟、重新加载索引耗时与磁盘占用。"""
    import aml_adapter

    tmp = _tmpdir()
    rows = []
    try:
        ad = aml_adapter.AMLMemoryAdapter(tmp)
        try:
            requests = [req for c, _l in units for req in c["add_requests"]]
            added = 0
            for cp in checkpoints:
                lat = []
                while added < cp:
                    req = requests[added % len(requests)]
                    msgs = [dict(m) for m in req["messages"]]
                    for m in msgs:                   # 每条消息都带批次前缀: 避免内容寻址 / 全局块去重把重复块排除
                        m["content"] = f"[batch {added}] " + m["content"]
                    t0 = time.perf_counter()
                    ad.add(msgs, session_id=f"{req['session_id']}-{added}", request_id=f"scale-{added}",
                           extract_memory=True)
                    lat.append((time.perf_counter() - t0) * 1000.0)
                    added += 1
                t0 = time.perf_counter()
                probe = aml_adapter.AMLMemoryAdapter(ad.vault)
                try:
                    probe._idx.term_count
                finally:
                    probe.close()
                reload_ms = (time.perf_counter() - t0) * 1000.0
                rows.append({"snapshots": added,
                             "add_p50_ms": round(M.percentile(lat[-sample:], 50), 2),
                             "add_p95_ms": round(M.percentile(lat[-sample:], 95), 2),
                             "reload_index_ms": round(reload_ms, 2),
                             "vault_mb": round(_dir_mb(ad.vault), 2)})
        finally:
            ad.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    first, last = rows[0], rows[-1]
    return {
        "question": "Q7 Add 时索引更新与记忆提取是否存在明显扩展性问题?",
        "method": "同一租户持续写入 (内容取自评测语料, 每条消息加批次前缀), 在若干规模点测量最近 40 次 Add 的 p50 / p95、"
                  "重新打开租户 (加载索引) 耗时与 Vault 磁盘占用。",
        "checkpoints": rows,
        "snapshots_growth_ratio": round(last["snapshots"] / max(first["snapshots"], 1), 2),
        "add_p50_growth_ratio": round(last["add_p50_ms"] / first["add_p50_ms"], 2) if first["add_p50_ms"] else None,
    }


# ================================================================ 冷 / 热一致性

def cold_hot_parity(units: list[tuple[dict, dict]]) -> dict:
    """无索引文件时的冷回退 (ColdRanker) 与热索引 (VaultIndex) 在 AML 数据上的结果是否一致。"""
    import aml_adapter
    from cv_rank import ColdRanker

    checked = same = 0
    mismatch = []
    for corpus_unit, label in units[:120]:
        tmp = _tmpdir()
        try:
            ad = aml_adapter.AMLMemoryAdapter(tmp)
            try:
                for req in corpus_unit["add_requests"]:
                    ad.add(req["messages"], session_id=req["session_id"], request_id=req["request_id"],
                           extract_memory=False)
                hot = [(r["sid"], r["block"]) for r in ad._idx.context(label["query"], limit=20)["results"]]
                envs = [ad._idx.load_env(s) for s in ad._idx.sids]
                cold = [(r["sid"], r["block"]) for r in ColdRanker(envs, label["query"]).context(20)["results"]]
            finally:
                ad.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        checked += 1
        if hot == cold:
            same += 1
        elif len(mismatch) < 5:
            mismatch.append({"unit": label["unit_id"], "hot": hot[:5], "cold": cold[:5]})
    return {
        "question": "冷回退 (ColdRanker, 无索引文件) 与热索引 (VaultIndex) 在 AML 数据上结果是否一致?",
        "method": "每个单元写入后, 比较 idx.context() 与 ColdRanker(...).context() 返回的 (sid, block) 序列 (前 20 条)。",
        "units_checked": checked, "units_identical": same,
        "parity_rate": round(same / checked, 4) if checked else None,
        "mismatch_examples": mismatch,
    }


def run_all(units: list[tuple[dict, dict]], rows: list[dict]) -> dict:
    return {
        "q1_excerpt_window": excerpt_window_loss(units),
        "q1_excerpt_loss_runtime": excerpt_loss(rows),
        "q2_snapshot_repr": snapshot_repr_blindness(),
        "q3_q4_dense_architecture": dense_architecture_limits(units),
        "q5_memory_fusion": memory_fusion_effect(rows),
        "q6_folding_decay_dedup": folding_decay_dedup(units),
        "q7_add_scaling": add_scaling(units),
        "cold_hot_parity": cold_hot_parity(units),
    }


if __name__ == "__main__":
    import build_corpus
    build_corpus.build(quiet=True)
    corpus, labels, _m = build_corpus.load_fixtures(build_corpus.FIXTURES)
    print(json.dumps(run_all(list(zip(corpus, labels)), []), ensure_ascii=False, indent=1))
