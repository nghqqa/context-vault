"""指标实现 — 检索质量 / 工程记忆能力 / 性能 (纯标准库, 不依赖被测引擎)。

三层命中口径 (由松到严), 用来回答"找到了正确会话 / 正确消息 / 真正返回了关键证据吗":
  L1 session  返回条目归因到"含金标证据的会话"里的任意消息;
  L2 message  返回条目归因到金标证据消息本身 —— 但摘录可能并没带上关键事实;
  L3 fact     归因到金标消息的条目, 其内容里**真的含有**该证据组的关键事实 (key_facts)。
主指标 (Recall@k / MRR@10 / nDCG@10 / Precision@5) 一律按 L3 计; L1 / L2 只作诊断。

归因 (attribution): 用 6 词 shingle 把返回的 content 映射回来源消息 —— 条目中 ≥ 50% 的 shingle
来自同一条消息即归因到它。适用于"原文摘录 / 单行记忆"类系统; 会改写原文的系统需要另行提供
出处映射 (本评测不含此类系统)。

定义 (G = 单元内金标证据组数, F = 关键事实总数, k 为截断位次):
  Recall@k            = (前 k 条内被完整送达的证据组数) / G          证据组"完整送达" = 其全部 key_fact
                                                                       都出现在归因到它的条目内容里
  Evidence Recall@k   = (前 k 条内被归因到的金标消息数) / (金标消息数)   [L2]
  Key-Fact Recall@k   = (前 k 条内被送达的关键事实数) / F
  Session Recall@k    = 1 若前 k 条里有任一条归因到含金标的会话        [L1]
  MRR@10              = 1 / (首个 L3 命中条目的位次), 前 10 条无命中记 0
  nDCG@10             = DCG@10 / IDCG; DCG = Σ (2^grade − 1) / log2(rank + 1),
                       grade: 2 = 金标消息且含关键事实, 1 = 金标消息但无关键事实, 0 = 其它;
                       IDCG = Σ_{j=1..G} 3 / log2(j + 1)
  Precision@5         = (前 5 条中 grade = 2 的条目数) / 5
空集处理: 无金标的单元 (no_relevant_history) 不进入以上任何分母, 单独统计"空返回率 / 误导条目进入
前 5 的比例 / 返回体量"; G = 0 时 Recall 与 nDCG 记为 None 并在聚合时跳过。
"""
from __future__ import annotations

from collections import Counter, defaultdict
import math

from textutil import norm_key, shingles

SHINGLE_N = 6
ATTRIBUTION_MIN_COVERAGE = 0.5
GRADES = {2: "gold_with_fact", 1: "gold_no_fact", 0: "other"}


# ================================================================ 归因

def build_unit_index(corpus_unit: dict, label: dict) -> dict:
    """逐消息 shingle 索引: by_shingle[shingle] = {ev...}; text[ev] = 消息原文。"""
    by_shingle: dict[str, set] = defaultdict(set)
    text: dict[int, str] = {}
    for o in label["oracle"]:
        content = corpus_unit["add_requests"][o["req"]]["messages"][o["msg"]]["content"]
        text[o["ev"]] = content
        for sh in shingles(content, SHINGLE_N):
            by_shingle[sh].add(o["ev"])
    return {"by_shingle": dict(by_shingle), "text": text}


def attribute(content: str, index: dict) -> tuple[int | None, float]:
    """返回 (归因到的来源消息 ev | None, 覆盖率 = 来自该消息的 shingle 占比)。"""
    sh = shingles(content, SHINGLE_N)
    if not sh:
        return None, 0.0
    votes: Counter = Counter()
    for s in sh:
        for ev in index["by_shingle"].get(s, ()):
            votes[ev] += 1
    if not votes:
        return None, 0.0
    ev, n = votes.most_common(1)[0]
    if n < ATTRIBUTION_MIN_COVERAGE * len(sh):
        return None, n / len(sh)  # 跨多条消息的混合内容: 不强行归因
    return ev, n / len(sh)


def estimate_tokens(text: str) -> int:
    """Token 粗估: CJK 每字 1 token, 其余每 4 字符 1 token (与被测系统的预算口径同量级, 但独立实现)。"""
    cjk = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    other = len(text) - cjk
    return cjk + math.ceil(other / 4)


# ================================================================ 单元评估

def evaluate_unit(items: list[dict], index: dict, label: dict, ks=(1, 5, 10, 20, 100)) -> dict:
    """评估一个评测单元的一次 Search。items 为按返回顺序排列的 {id, content, score, created_at}。"""
    gold_groups = label["gold"]
    gold_ev = {ev for g in gold_groups for ev in g["ev"]}
    gold_sid = {o["sid"] for o in label["oracle"] if o["ev"] in gold_ev}
    ev_kind = {o["ev"]: o for o in label["oracle"]}
    misleading = set(label.get("misleading") or [])

    grades: list[int] = []
    attributed: list[int | None] = []
    fact_rank: dict[tuple, int] = {}       # (evidence_id, fact) -> 首次被送达的位次
    message_rank: dict[int, int] = {}      # gold ev -> 首次被归因到的位次
    session_hit_rank: int | None = None
    stale_rank = failed_rank = misleading_rank = None
    unattributed = 0

    for rank, item in enumerate(items, start=1):
        content = item.get("content") or ""
        ev, cov = attribute(content, index)
        attributed.append(ev)
        if ev is None:
            unattributed += 1 if content.strip() else 0
            grades.append(0)
            continue
        meta = ev_kind.get(ev) or {}
        if meta.get("sid") in gold_sid and session_hit_rank is None:
            session_hit_rank = rank   # L1: 归因到"含金标证据的会话"里的任意消息
        if meta.get("dkind") == "superseded_solution" and stale_rank is None:
            stale_rank = rank
        if meta.get("dkind") == "failed_solution" and failed_rank is None:
            failed_rank = rank
        if ev in misleading and misleading_rank is None:
            misleading_rank = rank
        if ev in gold_ev:
            message_rank.setdefault(ev, rank)
            nkey = norm_key(content)
            hit_fact = False
            for g in gold_groups:
                if ev in g["ev"]:
                    for f in g["key_facts"]:
                        if norm_key(f) in nkey:
                            fact_rank.setdefault((g["evidence_id"], f), rank)
                            hit_fact = True
            grades.append(2 if hit_fact else 1)
        else:
            grades.append(0)

    def delivered_groups(k):
        n = 0
        for g in gold_groups:
            if all(fact_rank.get((g["evidence_id"], f), 10 ** 9) <= k for f in g["key_facts"]):
                n += 1
        return n

    n_groups = len(gold_groups)
    n_facts = sum(len(g["key_facts"]) for g in gold_groups)
    out: dict = {
        "unit_id": label["unit_id"], "n_items": len(items), "n_groups": n_groups,
        "unattributed_items": unattributed,
        "returned_chars": sum(len(i.get("content") or "") for i in items),
        "returned_tokens": sum(estimate_tokens(i.get("content") or "") for i in items),
        "grade_counts": dict(Counter(GRADES[g] for g in grades)),
        "stale_rank": stale_rank, "failed_rank": failed_rank, "misleading_rank": misleading_rank,
        "gold_message_ranks": sorted(message_rank.values()),
        # 分母标记: 单元里是否真的含"已废弃方案 / 已证伪方案"干扰, 决定对应比率的统计范围
        "has_stale": any(o.get("dkind") == "superseded_solution" for o in label["oracle"]),
        "has_failed": any(o.get("dkind") == "failed_solution" for o in label["oracle"]),
    }
    if n_groups == 0:
        out["no_gold"] = True
        out["empty_return"] = len(items) == 0
        return out
    out["no_gold"] = False
    for k in ks:
        top = grades[:k]
        out[f"recall@{k}"] = delivered_groups(k) / n_groups
        out[f"fact_recall@{k}"] = sum(1 for (eid, f), r in fact_rank.items() if r <= k) / n_facts
        out[f"message_recall@{k}"] = sum(1 for r in message_rank.values() if r <= k) / len(gold_ev)
        out[f"session_recall@{k}"] = 1.0 if (session_hit_rank is not None and session_hit_rank <= k) else 0.0
        out[f"precision@{k}"] = sum(1 for g in top if g == 2) / k
    out["mrr@10"] = next((1.0 / r for r, g in enumerate(grades[:10], start=1) if g == 2), 0.0)
    first_fact_rank = next((r for r, g in enumerate(grades, start=1) if g == 2), None)
    dcg = sum((2 ** g - 1) / math.log2(r + 1) for r, g in enumerate(grades[:10], start=1))
    idcg = sum(3.0 / math.log2(j + 1) for j in range(1, n_groups + 1))
    out["ndcg@10"] = dcg / idcg if idcg else None
    # 过期 / 已证伪证据是否排在第一条有效证据之前 (比"是否进入前 5"更有意义: 小单元里前 5 条几乎覆盖全部会话)
    out["first_fact_rank"] = first_fact_rank
    out["stale_outranks_gold"] = (stale_rank < first_fact_rank) if (stale_rank and first_fact_rank) else None
    out["failed_outranks_gold"] = (failed_rank < first_fact_rank) if (failed_rank and first_fact_rank) else None
    out["stale_message_share"] = round(
        sum(o["chars"] for o in label["oracle"] if o.get("dkind") == "superseded_solution")
        / max(1, sum(o["chars"] for o in label["oracle"])), 4)
    # 逐条关键事实的首次送达位次 (失败分析用; None = 未送达)
    out["fact_delivery"] = [{"evidence": g["evidence_id"], "fact": f, "rank": fact_rank.get((g["evidence_id"], f))}
                            for g in gold_groups for f in g["key_facts"]]
    return out


# ================================================================ 聚合

METRIC_KEYS = ("recall@1", "recall@5", "recall@10", "recall@20", "recall@100",
               "fact_recall@10", "fact_recall@100", "message_recall@10", "message_recall@100",
               "session_recall@10", "session_recall@100", "mrr@10", "ndcg@10", "precision@5",
               "returned_tokens", "n_items", "unattributed_items")


def _mean(values):
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 6) if vals else None


def percentile(values, p: float):
    """最近秩分位数: 升序排序后取第 ceil(p% × n) 个 (n = 0 时 None)。"""
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    k = max(0, min(len(vals) - 1, math.ceil(p / 100.0 * len(vals)) - 1))
    return vals[k]


def summarize(rows: list[dict]) -> dict:
    """把若干单元结果聚合为均值指标 + 命中率类计数 (无金标单元单独统计)。"""
    gold_rows = [r for r in rows if not r.get("no_gold")]
    out: dict = {"units": len(rows), "gold_units": len(gold_rows),
                 "no_gold_units": len(rows) - len(gold_rows)}
    if gold_rows:
        for key in METRIC_KEYS:
            out[key] = _mean(r.get(key) for r in gold_rows)
        out["all_groups_delivered@10"] = _mean(1.0 if r.get("recall@10") == 1.0 else 0.0 for r in gold_rows)
        out["all_groups_delivered@100"] = _mean(1.0 if r.get("recall@100") == 1.0 else 0.0 for r in gold_rows)
        # "命中了金标消息却没带回任何关键事实"的单元占比 —— 摘录截断 / 关键事实不在摘录窗口内的直接证据
        out["gold_hit_but_no_fact_rate"] = round(sum(
            1 for r in gold_rows if r.get("message_recall@100", 0) > 0 and r.get("fact_recall@100", 0) == 0
        ) / len(gold_rows), 6)
        out["units_with_gold_message_attributed"] = sum(1 for r in gold_rows if r["gold_message_ranks"])
        out["units_with_zero_fact"] = sum(1 for r in gold_rows if r.get("fact_recall@100", 0) == 0)
    no_gold = [r for r in rows if r.get("no_gold")]
    if no_gold:
        out["no_gold_empty_return_rate"] = _mean(1.0 if r["empty_return"] else 0.0 for r in no_gold)
        out["no_gold_misleading_top5_rate"] = _mean(1.0 if (r["misleading_rank"] or 10 ** 9) <= 5 else 0.0 for r in no_gold)
        out["no_gold_returned_tokens"] = _mean(r["returned_tokens"] for r in no_gold)
        out["no_gold_returned_items"] = _mean(r["n_items"] for r in no_gold)
    stale_units = [r for r in rows if r.get("has_stale")]
    if stale_units:
        out["has_stale_units"] = len(stale_units)
        out["stale_evidence_top5_rate"] = _mean(1.0 if (r.get("stale_rank") or 10 ** 9) <= 5 else 0.0 for r in stale_units)
        out["stale_message_share"] = _mean(r.get("stale_message_share") for r in stale_units)
        judged = [r for r in stale_units if r.get("stale_outranks_gold") is not None]
        out["stale_outranks_gold_rate"] = _mean(1.0 if r["stale_outranks_gold"] else 0.0 for r in judged) if judged else None
        out["stale_outranks_gold_units"] = len(judged)
    failed_units = [r for r in rows if r.get("has_failed")]
    if failed_units:
        out["has_failed_units"] = len(failed_units)
        out["failed_solution_top5_rate"] = _mean(1.0 if (r.get("failed_rank") or 10 ** 9) <= 5 else 0.0 for r in failed_units)
        judged = [r for r in failed_units if r.get("failed_outranks_gold") is not None]
        out["failed_outranks_gold_rate"] = _mean(1.0 if r["failed_outranks_gold"] else 0.0 for r in judged) if judged else None
        out["failed_outranks_gold_units"] = len(judged)
    multi = [r for r in gold_rows if r.get("n_groups", 0) >= 2]
    out["multi_evidence_units"] = len(multi)
    out["multi_evidence_recall@10"] = _mean(r.get("recall@10") for r in multi)
    out["multi_evidence_fact_recall@100"] = _mean(r.get("fact_recall@100") for r in multi)
    out["mean_groups_per_unit"] = _mean(r.get("n_groups") for r in gold_rows)
    return out


def group_rows(rows: list[dict], key) -> dict:
    grouped: dict = defaultdict(list)
    for r in rows:
        grouped[str(r.get(key))].append(r)
    return {k: summarize(v) for k, v in sorted(grouped.items())}


def paired_noise(rows: list[dict], metric: str = "fact_recall@100") -> dict:
    """同一任务 Relevant ↔ Noisy 配对: 鲁棒性比值与绝对差 (只对两侧都有金标的配对计算)。"""
    by_task = defaultdict(dict)
    for r in rows:
        by_task[r["task_id"]][r["condition"]] = r
    ratios, deltas, strict_drop = [], [], []
    for task, pair in by_task.items():
        if "relevant" not in pair or "noisy" not in pair:
            continue
        a, b = pair["relevant"].get(metric), pair["noisy"].get(metric)
        if a is None or b is None or pair["relevant"].get("no_gold"):
            continue
        if a > 0:
            ratios.append(min(1.0, b / a))
            deltas.append(b - a)
        strict_drop.append(1.0 if (pair["relevant"].get("recall@10") == 1.0 and pair["noisy"].get("recall@10") < 1.0) else 0.0)
    return {"metric": metric, "pairs": len(ratios),
            "robustness_ratio": _mean(ratios), "mean_delta_noisy_minus_relevant": _mean(deltas),
            "recall10_fully_solved_relevant_dropped_under_noise": _mean(strict_drop)}


def latency_summary(values_ms: list) -> dict:
    return {"n": len(values_ms), "p50": percentile(values_ms, 50), "p95": percentile(values_ms, 95),
            "p99": percentile(values_ms, 99), "mean": _mean(values_ms), "max": percentile(values_ms, 100)}
