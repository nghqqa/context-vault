"""错误证据治理与弃答 — AML 证据路径的可选增强 (纯规则、确定性; 默认关闭)。

两个独立开关 (EvidenceConfig):
  govern  给候选打**可解释的标记**并按标记调整排序: 验证过的结论、声明「已改为 / replaced by」的现行方案
          往前提; 被更晚的声明取代的旧方案、没有结论的失败尝试、没有任何技术信息的片段往后放。
          过期与否只看证据之间可核对的关系 (时间先后 + 同一个标识符 + 推翻表述), 不看它像不像答案。
  abstain 证据不足时返回空数组。"observe" 只计算并上报置信特征, 不丢弃任何结果 (用来在 dev 上画阈值曲线);
          "on" 才真正弃答。

所有判断都只用写入的证据本身: 不调用模型, 不使用任何评测标注, 不修改快照。

为什么不能拿归一化最高分做弃答依据: 两路分数各自除以最大值之后, 任何查询的第一名都是 1.0
(第一阶段实测)。这里的置信度全部是绝对量 — 查询的内容单元有多少真的出现在证据里、命中的词项有多
区分度 — 与候选集合无关。
"""
from __future__ import annotations

import re

from cv_rank import _RUN_RE

__all__ = [
    "GOVERN_WEIGHTS", "AbstainThresholds", "message_flags", "govern", "abstain", "confidence", "supersede_ledger",
    "decide",
]

# 标记 → 排序乘数 (在 dev 上按消融结果定; 全部 > 0, 只调整先后, 不删除任何证据)
GOVERN_WEIGHTS = {
    "supersedes": 1.25,          # 「改为 / 换成 / replaced by」: 说明这是取代了旧做法的现行方案
    "verified": 1.15,            # 带验证表述 (verified / passes / 验证通过 …)
    "root_cause": 1.08,          # 给出了根因或修复
    "question_only": 0.90,       # 只是在复述问题
    "failed_attempt": 0.65,      # 记录了一次没有结论的失败尝试
    "no_technical_content": 0.80,
    "stale": 0.45,               # 被更晚的声明取代 (见 supersede_ledger)
}

_VERIFY_RE = re.compile(
    r"\bverif(?:y|ied|ies)\b|\bconfirmed\b|\bpasses\b|\bpassed\b|all (?:tests )?green|regression (?:test|suite)"
    r"|\bvalidated\b|\bworks now\b",
    re.IGNORECASE)
# 「已修复 / fixed」只是声明修好了, 不算验证: 验证必须是有依据的表述
_VERIFY_ZH = ("验证通过", "已验证", "实测", "回归通过", "测试通过", "全部通过", "确认可用", "验证无误")
_SUPERSEDE_RE = re.compile(r"改为|换成|替换为|改用|弃用|废弃|不再使用|不再采用|推翻|作废|以此为准|迁移到| renamed to"
                           r"|\brenamed to\b|\bswitch(?:ed)? to\b|\breplaced by\b|\breplace with\b|\binstead of\b|\bdeprecat(?:e|ed|ion)\b"
                           r"|\bno longer\b|\bsupersed(?:e|es|ed)\b|\bobsolete\b|\breverted to\b",
                           re.IGNORECASE)
_FAIL_RE = re.compile(
    r"\bdidn'?t work\b|\bdid not work\b|\bdoesn'?t work\b|\bdoes not work\b|\bstill fails?\b|\bstill failing\b"
    r"|\bstill times? out\b|\bstill timed out\b|\bno effect\b|\bsame error\b|\bnot the cause\b|\bgave up\b"
    r"|\bdead end\b|\bred herring\b|\btried\b[^\n.]{0,60}\bbut\b",
    re.IGNORECASE)
_FAIL_ZH = ("行不通", "没用", "不起作用", "仍然失败", "还是失败", "还是超时", "没有解决", "无效", "放弃", "死路", "排除了")
_CAUSE_RE = re.compile(
    r"\broot cause\b|\bthe cause (?:was|is)\b|\bfixed by\b|\bthe fix\b|\bfix:\b|\bcaused by\b|\bresolved by\b",
    re.IGNORECASE)
_CAUSE_ZH = ("根因", "原因是", "修复", "解决办法", "解决方案", "定位到")
_ERROR_RE = re.compile(r"\b[A-Z][A-Za-z]+(?:Error|Exception)\b|\bE[A-Z]{3,}\b|\bERR_[A-Z_]+\b|Traceback|panic:")
_FILE_RE = re.compile(r"\b[\w\-]+\.(?:py|js|ts|tsx|go|rs|java|kt|c|cpp|h|rb|php|cs|sql|json|ya?ml|toml|sh|md)\b",
                      re.IGNORECASE)
_IDENT_RE = re.compile(r"\b\w+_\w+\b|\b[a-z]+[A-Z]\w*\b|\b\w+\.\w+\b")   # snake_case / camelCase / dotted
_CODE_RUN_RE = re.compile(r"[_\-.\\/]|[0-9][A-Za-z]|[A-Za-z][0-9]|[a-z][A-Z]|[A-Z]{2,}")
_QUESTION_TAIL_RE = re.compile(r"[?？]\s*$")
UNION_K = 5                      # 并集覆盖率取词法位次最靠前的几条候选
ABSTAIN_DEFAULTS = {"min_coverage": 0.0, "cov_without_ident": 0.6, "min_rel_idf": 0.12, "min_union_coverage": 0.0}
_LIST_PREFIX_RE = re.compile(r"^([-*+>]+|#+|\d+[.、)）])\s*")


def _has(text: str, pattern: re.Pattern, words=()) -> bool:
    return bool(pattern.search(text)) or any(w in text for w in words)


def message_flags(text: str, role: str = "") -> set:
    """一条证据正文的可解释标记 (全部是词汇层规则, 结果确定):

    verified            含验证表述
    supersedes          含「改为 / replaced by …」类推翻表述 — 说这句话的证据是现行方案
    root_cause          给出了根因 / 修复 / 解决办法
    failed_attempt      记录了失败且既没有根因也没有验证 (排除法里的岔路)
    question_only       用户提问且没有任何结论性标记
    no_technical_content  没有标识符 / 文件名 / 报错码, 也没有根因与验证 — 对编码智能体没有可用信息
    """
    flags: set = set()
    body = _LIST_PREFIX_RE.sub("", (text or "").strip())
    verified = _has(body, _VERIFY_RE, _VERIFY_ZH)
    supersedes = bool(_SUPERSEDE_RE.search(body))
    cause = _has(body, _CAUSE_RE, _CAUSE_ZH)
    failed = _has(body, _FAIL_RE, _FAIL_ZH) and not cause and not verified
    technical = bool(_IDENT_RE.search(body) or _FILE_RE.search(body) or _ERROR_RE.search(body)
                     or _CODE_RUN_RE.search(body) or cause)
    if verified:
        flags.add("verified")
    if supersedes:
        flags.add("supersedes")
    if cause:
        flags.add("root_cause")
    if failed:
        flags.add("failed_attempt")
    if (role or "").lower() == "user" and _QUESTION_TAIL_RE.search(body) and not (cause or verified or supersedes):
        flags.add("question_only")
    if not technical and len(body.split()) < 60 and not verified:
        flags.add("no_technical_content")
    return flags


def _identifiers(text: str) -> set:
    out = set()
    for m in _RUN_RE.finditer(text or ""):
        tok = m.group(0)
        if "\u4e00" <= tok[0] <= "\u9fff":
            continue
        low = tok.lower()
        out.add(low)
        for seg in re.split(r"[._\-/\\]+", tok):
            if len(seg) >= 3:
                out.add(seg.lower())
    return out


def supersede_ledger(adapter) -> list:
    """租户里全部「推翻表述」的来源: 规则记忆里带推翻语义、带主题锚点的条目 →
    [(锚点, 事件时间, 快照, 块序号)]。它们是已经索引好的派生数据, 不需要扫描任何快照正文。"""
    import cv_memory
    conn = cv_memory.db(adapter.vault)
    try:
        try:
            rows = conn.execute(
                "SELECT content, snapshot_id, block_idx, event_ts, topic_key FROM memory_items"
                " WHERE status='active' AND topic_key IS NOT NULL AND topic_key<>''").fetchall()
        except Exception:
            return []
    finally:
        conn.close()
    ledger = []
    for content, snapshot, block_idx, event_ts, topic_key in rows:
        if cv_memory._is_superseding(content):
            anchor = (topic_key or "").split("|", 1)[-1].strip().lower()
            if len(anchor) >= 3:
                ledger.append((anchor, event_ts or "", snapshot, block_idx, content))
    return ledger


def govern(cands: list, adapter, profile, cfg) -> list:
    """给候选打标记并按 GOVERN_WEIGHTS 调整排序分。返回新的 (已排序) 候选列表; 每条的 features 里带 flags。"""
    import cv_retrieval as R
    ledger = supersede_ledger(adapter) if cands else []
    idx = getattr(adapter, "_idx", adapter)
    for ev in cands:
        if ev.source_type != "message":
            continue
        if not R.materialize(idx, ev):
            continue
        flags = message_flags(ev.content, ev.role)
        if ledger and "supersedes" not in flags:
            idents = _identifiers(ev.content)
            mine = (ev.snapshot_id, ev.anchor)
            for anchor, ts, snapshot, block_idx, _content in ledger:
                if (snapshot, block_idx) == mine or not ts:
                    continue
                if ts > ev.source_timestamp and any(anchor in i or i in anchor for i in idents):
                    flags.add("stale")
                    break
        ev.features["flags"] = sorted(flags)
        factor = 1.0
        for f in flags:
            factor *= GOVERN_WEIGHTS.get(f, 1.0)
        ev.score = ev.score * factor if ev.score else factor
    cands.sort(key=lambda c: (-c.score, c.snapshot_id, c.anchor))
    return cands


class AbstainThresholds:
    """弃答阈值 (默认值 = 在 V1 dev 的 observe 曲线上选的工作点, 见 docs/aml/phase2-ablation.md)。"""

    __slots__ = ("min_coverage", "cov_without_ident", "min_rel_idf", "min_union_coverage")

    def __init__(self, min_coverage: float = None, cov_without_ident: float = None, min_rel_idf: float = None,
                 min_union_coverage: float = None):
        d = ABSTAIN_DEFAULTS
        self.min_coverage = d["min_coverage"] if min_coverage is None else float(min_coverage)
        self.cov_without_ident = d["cov_without_ident"] if cov_without_ident is None else float(cov_without_ident)
        self.min_rel_idf = d["min_rel_idf"] if min_rel_idf is None else float(min_rel_idf)
        self.min_union_coverage = (d["min_union_coverage"] if min_union_coverage is None
                                   else float(min_union_coverage))

    @classmethod
    def from_cfg(cls, cfg) -> "AbstainThresholds":
        t = dict(cfg.thresholds or {})
        return cls(*(t.get(k) for k in ("min_coverage", "cov_without_ident", "min_rel_idf", "min_union_coverage")))

    def as_dict(self) -> dict:
        return {"min_coverage": self.min_coverage, "cov_without_ident": self.cov_without_ident,
                "min_rel_idf": self.min_rel_idf, "min_union_coverage": self.min_union_coverage}


def confidence(cands: list, profile) -> tuple:
    """ top-1 证据的绝对置信度 ∈ [0, 1] 与特征快照。各项都是「不随候选集合归一化」的量:
    查询内容单元覆盖率 (宽松 / 严格)、代码符号覆盖率 (查询里没有代码符号时退回严格覆盖率)、
    命中词项的相对区分度、以及有多少条候选达到了半数覆盖。"""
    if not cands:
        return 0.0, {"coverage": 0.0, "coverage_strict": 0.0, "ident_coverage": None, "rel_idf": 0.0,
                     "n_strong": 0, "cov_union": 0.0, "total_hits": 0}
    f = cands[0].features
    ident_loose = f.get("ident_coverage_loose")
    if ident_loose is None:
        ident_loose = f.get("ident_coverage")
    ident_loose = None if ident_loose is None else float(ident_loose)
    cov = float(f.get("coverage") or 0.0)
    strict = float(f.get("coverage_strict") or 0.0)
    ident = f.get("ident_coverage")
    ident_term = strict if ident is None else float(ident)
    rel_idf = float(f.get("rel_idf") or 0.0)
    n_strong = sum(1 for c in cands if float(c.features.get("coverage") or 0.0) >= 0.5)
    # 并集覆盖率: 词法位次最靠前的 UNION_K 条候选合起来覆盖了多少查询内容单元。证据常常分散在
    # 「提问 → 根因 → 修复 → 验证」几条消息里, 单看 top-1 会把长查询 (尤其中文) 的覆盖率压得很低。
    top = sorted(cands, key=lambda c: c.features.get("rank", 0))[:UNION_K]
    union: set = set()
    for c in top:
        union.update(c.features.get("matched_units") or ())
    cov_union = len(union) / profile.n_units if profile.n_units else 0.0
    total_hits = sum(1 for c in cands if c.features.get("rank") is not None)
    value = (0.30 * cov + 0.15 * strict + 0.15 * ident_term + 0.10 * rel_idf + 0.10 * min(1.0, n_strong / 3.0)
             + 0.20 * cov_union)
    return round(value, 4), {"coverage": cov, "coverage_strict": strict, "ident_coverage": ident,
                             "ident_coverage_loose": ident_loose, "rel_idf": rel_idf, "n_strong": n_strong,
                             "cov_union": round(cov_union, 4), "total_hits": total_hits}


def decide(features: dict, th: AbstainThresholds, has_candidates: bool = True, has_units: bool = True) -> str:
    """按阈值判定是否弃答, 返回原因 ('' = 不弃答)。abstain() 与评测器的阈值曲线共用这一个判定。"""
    if not has_candidates:
        return "no_candidates"
    if not has_units:
        return "query_has_no_units"
    cov, ident = float(features.get("coverage") or 0.0), features.get("ident_coverage")
    union = float(features.get("cov_union") or 0.0)
    if union < th.min_union_coverage:
        return "low_union_coverage"
    if cov < th.min_coverage:
        return "low_coverage"
    # 查询点名了代码符号, 但最好的几条证据连子词都没对上 (严格口径太苛刻: 查 PathCodec、证据写 path 也算对上)
    loose = features.get("ident_coverage_loose")
    if loose is not None and float(loose) == 0.0 and union < th.cov_without_ident:
        return "code_symbols_unmatched"
    if float(features.get("rel_idf") or 0.0) < th.min_rel_idf and cov < th.cov_without_ident:
        return "only_common_terms"
    return ""


def abstain(cands: list, profile, stats: dict, cfg) -> dict:
    """证据是否足以回答这次查询。返回 {abstained, reason, confidence, features, thresholds}。

    判定 (任一成立即弃答; 每条规则对应一种「返回了但其实没有证据」的情形):
      no_candidates      倒排索引里没有任何块命中查询词项
      query_has_no_units 查询全是停用词, 无从判断
      low_union_coverage 位次最靠前的 5 条候选合起来覆盖的查询内容单元不到 min_union_coverage
      low_coverage       最好的一条证据只覆盖了不到 min_coverage 的查询内容单元 (默认 0 = 关闭)
      code_symbols_unmatched  查询点名了代码符号 / 文件 / 报错码, 候选连子词都没对上 (默认 0.6)
      only_common_terms  命中的词项在租户里到处都是 (区分度 < min_rel_idf), 覆盖率也不高
    """
    th = AbstainThresholds.from_cfg(cfg)
    conf, feat = confidence(cands, profile)
    reason = decide(feat, th, has_candidates=bool(cands), has_units=bool(profile.n_units))
    return {"abstained": bool(reason), "reason": reason, "confidence": conf, "features": feat,
            "thresholds": th.as_dict()}
