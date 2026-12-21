"""消息级证据检索内核 — AML 证据路径的召回层 (纯 Python 3.9+ 标准库)。

把 VaultIndex 的块级打分结果按「一条消息一条候选」直接交给上层, 不再按演进链折叠、不再每个
Add 请求只出一条摘录。日常检索语义 (`cv search` / `cv context` / MCP / 控制台) 完全不受影响:
本模块只被 AML 适配器的 message / evidence 策略调用, 复用同一套倒排与 BM25 内核。

数据流:
    query ──► VaultIndex.block_hits(query, pool)      块级角色加权 BM25, 每条命中附命中的查询词项
          ──► message_candidates()                     一条消息一条 Evidence (稳定 ID + 来源时间 + 置信特征)
          ──► cv_evidence.search_evidence()            相邻组装 / 去重 / Token 预算 (另一个模块)

稳定 ID: 快照不可变, 所以 `快照ID:b块序号` 永远指向同一条原始消息 — 同一查询重复检索、
服务重启、索引重建后 ID 都不变; 同一快照里的不同消息靠块序号区分。记忆条目的 ID 是内容哈希。

置信特征 (coverage / ident_coverage / rel_idf) 全部是**绝对量**, 不随候选集合归一化:
top-1 的归一化分数在任何查询下都是 1.0, 不能用来判断「到底有没有相关证据」。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import re

from cv_rank import (
    _EN_STOPWORDS,
    _RUN_RE,
    _ZH_STOP_BIGRAMS,
    MAX_COMPOSITE_LEN,
    bm25_idf,
    block_index_terms,
    block_role_of,
    tokenize,
)

__all__ = [
    "STRATEGIES",
    "DEFAULT_STRATEGY",
    "STRATEGY_ENV",
    "EVIDENCE_ENV_PREFIX",
    "Evidence",
    "QueryUnit",
    "QueryProfile",
    "content_units",
    "message_text",
    "block_role",
    "message_candidates",
    "materialize",
    "coverage_features",
    "estimate_tokens",
]

STRATEGIES = ("legacy", "message", "evidence")
DEFAULT_STRATEGY = "evidence"            # 适配器默认策略 (legacy = 第一阶段路径, 留作对照)
STRATEGY_ENV = "CV_AML_STRATEGY"          # 服务级策略: 显式参数 > 环境变量 > 默认
EVIDENCE_ENV_PREFIX = "CV_AML_EVIDENCE_"  # 证据参数环境变量前缀 (CV_AML_EVIDENCE_<字段名>)

# 含分隔符 / 字母数字混合 / 驼峰 / 连续大写 的 run 视为「代码符号」(标识符、路径、错误码、API 名)
_CODE_RUN_RE = re.compile(r"[_\-.\\/]|[0-9][A-Za-z]|[A-Za-z][0-9]|[a-z][A-Z]|[A-Z]{2,}")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
_SEGMENT_SPLIT_RE = re.compile(r"[._\-/\\]+")
_FAST_CJK_RE = re.compile("[\u4e00-\u9fff]")
_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9]")


def estimate_tokens(text: str) -> int:
    """与 cv_core.estimate_text_tokens 结果逐字符等价的快速版 (组装热路径每条证据要调用多次;
    等价性由 tests/test_cv_evidence.py 守卫)。是估算值, 不是任何官方 tokenizer 的精确计数。"""
    if not text:
        return 0
    cjk = len(text) - len(_FAST_CJK_RE.sub("", text))
    return cjk + (len(text) - cjk) // 4 + 1


# ================================================================ 证据模型

@dataclass
class Evidence:
    """一条可追溯的工程证据 (一条消息; 合并相邻块后仍是「以命中消息为锚」的一条)。

    evidence_id       稳定 ID: `快照ID:b块序号` (消息) / `mem_<hash>` (记忆条目)
    anchor            命中的块序号 — ID 的来源, 合并相邻块后不变
    content           返回文本 (原文, 或带省略标记的原文区间)
    source_timestamp  源消息时间 (取消息自带的 timestamp, 不是入库时刻; 缺失时退回快照创建时间)
    score             召回分 (BM25 原始分; 融合 / 治理后为排序分)
    source_type       message | memory
    token_estimate    content 的估算 token 数
    provenance        来源追溯: blocks = 合并进来的块区间; spans = 截取的字符区间; truncated 等
    features          置信特征 (覆盖率 / 区分度), 供预算分配、治理与弃答使用
    """
    evidence_id: str
    snapshot_id: str
    session_id: str
    anchor: int
    role: str
    content: str
    source_timestamp: str
    score: float
    source_type: str = "message"
    token_estimate: int = 0
    provenance: dict = field(default_factory=dict)
    features: dict = field(default_factory=dict)

    def to_item(self, score: float | None = None, created_at: str | None = None) -> dict:
        """→ 适配器 results 条目 (与 legacy 路径同形: id / content / score / created_at / source / sid / metadata)。"""
        return {
            "id": self.evidence_id,
            "content": self.content,
            "score": float(self.score if score is None else score),
            "created_at": self.source_timestamp if created_at is None else created_at,
            "source": "snapshot" if self.source_type == "message" else "memory",
            "sid": self.snapshot_id,
            # 以 "_" 开头的是组装过程的内部对象 (如快照视图缓存), 不进结果条目
            "metadata": {"role": self.role, "block": self.anchor,
                         **{k: v for k, v in (self.provenance or {}).items() if not k.startswith("_")}},
        }


# ================================================================ 消息正文

def message_text(b: dict) -> str:
    """一条消息的完整正文 (证据渲染用)。与索引文本 cv_rank.block_text 的区别: 这里不截断 —
    tool 回显的全部内容都属于「已写入的证据」, 是否裁剪由 Token 预算决定, 而不是索引上限。"""
    bt = str(b.get("type") or "text")
    if bt in ("text", "agent_message", "tool_result"):
        return str(b.get("content") or "")
    if bt == "thinking":
        return str(b.get("summary") or "")
    if bt == "tool_call":
        args = b.get("arguments")
        if isinstance(args, (dict, list)):
            try:
                raw = json.dumps(args, ensure_ascii=False, indent=2)
            except (TypeError, ValueError):
                raw = str(args)
        else:
            raw = str(args if args is not None else "")
        return f"{b.get('name') or ''} {raw}".strip()
    return str(b.get("content") or "")


def block_role(b: dict) -> str:
    """user / assistant / tool / system (与快照阅读器的角色口径一致)。"""
    _bt, role = block_role_of(b)
    return role or "assistant"


# ================================================================ 查询内容单元

@dataclass(frozen=True)
class QueryUnit:
    """查询里的一个「内容单元」: 一个词 / 一个代码符号 / 一个中文 bigram。

    terms  该单元在倒排索引里的任一词项出现 = 单元被命中 (宽松: 子词也算, `vault_index` ↔ `vaultindex`)
    strict 只有整词 / 整标识符出现才算 (严格)
    """
    text: str
    kind: str          # word | code | cjk
    terms: tuple
    strict: tuple


def content_units(query: str, tokenizer=tokenize, code_aware: bool = True) -> list:
    """查询 → 去重的内容单元列表 (去停用词 / 单字符; 顺序 = 首次出现顺序, 结果确定)。

    覆盖率的分母就是这里的结果: 纯停用词查询 (「怎么解决」) 得到空列表 → 无法判断相关性。
    """
    units: list = []
    seen: set = set()

    def add(text: str, kind: str, terms: set, strict: set) -> None:
        key = (kind, text)
        if key in seen or not terms:
            return
        seen.add(key)
        units.append(QueryUnit(text, kind, tuple(sorted(terms)), tuple(sorted(strict))))

    for m in _RUN_RE.finditer(query or ""):
        run = m.group(0)
        if "\u4e00" <= run[0] <= "\u9fff":
            continue
        low = run.lower()
        if len(low) < 2 or low in _EN_STOPWORDS:
            continue
        segs = [s for s in _SEGMENT_SPLIT_RE.split(run) if s]
        kind = "code" if (_CODE_RUN_RE.search(run) or len(segs) > 1) else "word"
        terms = {t for t in block_index_terms(run, "text", tokenizer, code_aware)
                 if t and len(t) >= 2 and not ("\u4e00" <= t[0] <= "\u9fff")}
        if kind == "word":
            strict = {low}
        else:
            strict = set()
            if len(segs) == 1:
                strict.add(low)
            comp = _NON_ALNUM_RE.sub("", low)
            if 4 <= len(comp) <= MAX_COMPOSITE_LEN:
                strict.add(comp)
            strict &= terms   # 严格词项必须同时是索引词项, 否则永远不会命中
        add(low, kind, terms, strict or terms)

    for m in _CJK_RUN_RE.finditer(query or ""):
        s = m.group(0)
        for i in range(len(s) - 1):
            bg = s[i:i + 2]
            if bg not in _ZH_STOP_BIGRAMS:
                add(bg, "cjk", {bg}, {bg})
    return units


def coverage_features(matched_terms, units) -> dict:
    """由「命中的索引词项」算出绝对覆盖率特征 (不依赖候选集合, 不做 max 归一化)。"""
    matched = set(matched_terms or ())
    n = len(units)
    loose = [u.text for u in units if matched.intersection(u.terms)]
    strict = [u.text for u in units if matched.intersection(u.strict)]
    idents = [u for u in units if u.kind == "code"]
    ident_hit = [u.text for u in idents if matched.intersection(u.strict)]
    ident_loose = [u for u in idents if matched.intersection(u.terms)]
    return {
        "n_units": n,
        "coverage": round(len(loose) / n, 4) if n else 0.0,
        "coverage_strict": round(len(strict) / n, 4) if n else 0.0,
        "ident_coverage": round(len(ident_hit) / len(idents), 4) if idents else None,
        # 代码符号的宽松命中 (子词算): PathCodec 对上 path / codec 也算 — 严格口径下它会是 0
        "ident_coverage_loose": round(len(ident_loose) / len(idents), 4) if idents else None,
        "matched_units": loose,
    }


class QueryProfile:
    """一次查询的内容单元 + 文本命中图样。每个查询只解析一次, 供候选打分与长文本截取共用。"""

    def __init__(self, query: str, tokenizer=tokenize, code_aware: bool = True):
        self.query = query or ""
        self.units = content_units(self.query, tokenizer, code_aware)
        self.n_units = len(self.units)
        term_map: dict = {}
        for u in self.units:
            if u.kind == "cjk":
                continue
            for t in u.terms:
                term_map[t.lower()] = u
        self._term_map = term_map
        self.cjk_units = [u.text for u in self.units if u.kind == "cjk"]
        self._ascii_re = None
        if term_map:
            alts = sorted(term_map, key=lambda t: (-len(t), t))
            self._ascii_re = re.compile(
                r"(?<![A-Za-z0-9_])(?:" + "|".join(re.escape(t) for t in alts) + r")(?![A-Za-z0-9_])",
                re.IGNORECASE)

    def features(self, matched_terms) -> dict:
        return coverage_features(matched_terms, self.units)

    def hits(self, text: str) -> list:
        """文本里的查询命中位置 [(start, end, unit_text)] — 确定性, 按位置升序。"""
        out: list = []
        if self._ascii_re is not None:
            for m in self._ascii_re.finditer(text):
                out.append((m.start(), m.end(), self._term_map[m.group(0).lower()].text))
        for bg in self.cjk_units:
            start = 0
            while True:
                i = text.find(bg, start)
                if i < 0:
                    break
                out.append((i, i + len(bg), bg))
                start = i + 1
        out.sort()
        return out

    def matched_units_in(self, text: str) -> set:
        return {unit for _s, _e, unit in self.hits(text)}

    def text_coverage(self, text: str) -> float:
        """没有倒排命中信息时 (记忆条目) 用正文表面命中算覆盖率。"""
        return round(len(self.matched_units_in(text)) / self.n_units, 4) if self.n_units else 0.0


# ================================================================ 消息级候选

def message_candidates(idx, query: str, *, pool: int = 300,
                       profile: QueryProfile | None = None, load: bool = True,
                       project: str | None = None, agent: str | None = None,
                       since: str | None = None, now: float | None = None) -> tuple:
    """块级打分 → 一条消息一条 Evidence (按分数降序)。不折叠演进链、不截摘录、不读全部快照正文。

    load=False 时只凭索引里的信息建候选 (ID / 分数 / 置信特征), 正文留空, 由上层按需逐条 materialize —
    候选池常有几百条, 而一次检索最终只返回几条; 提前给整个候选池解析快照 JSON 是大租户上检索
    延迟的大头 (第二阶段实测 3000 快照时 ~80 ms)。返回 (候选列表, 统计)。
    仅在传入任一作用域过滤参数时向 idx.block_hits 透传 kwargs, 保持对旧测试桩的兼容。"""
    if project or agent or since:
        res = idx.block_hits(query, limit=pool, project=project, agent=agent, since=since, now=now)
    else:
        res = idx.block_hits(query, limit=pool)
    profile = profile or QueryProfile(query, idx.tokenizer, idx.code_aware)
    n_docs = int(res.get("n_docs") or 0)
    df = res.get("df") or {}
    idf_unit = bm25_idf(n_docs, 1) if n_docs else 1.0
    out: list = []
    for rank, h in enumerate(res["hits"]):
        b = h["block"]
        if not isinstance(b, int):
            continue
        matched = set(h.get("matched") or ())
        feat = profile.features(matched)
        feat["rel_idf"] = (round(sum(bm25_idf(n_docs, df[t]) for t in matched if t in df)
                                 / len(matched) / idf_unit, 4) if (matched and n_docs) else 0.0)
        feat["rank"] = rank
        ev = Evidence(
            evidence_id=f"{h['sid']}:b{b}",
            snapshot_id=h["sid"],
            session_id="",
            anchor=b,
            role="",
            content="",
            source_timestamp="",
            score=float(h["score"]),
            provenance={"blocks": [[b, b]], "truncated": False},
            features=feat,
        )
        if load and not materialize(idx, ev):
            continue
        out.append(ev)
    return out, {"total_hits": int(res.get("total") or 0), "n_docs": n_docs,
                 "candidates": len(out), "units": profile.n_units}


def materialize(idx, ev: Evidence, env: dict | None = None) -> bool:
    """把一条候选填成完整证据: 读它所在的快照 (LRU 缓存), 填正文 / 角色 / 来源时间 / token 估算。
    块不存在或没有正文 (快照损坏、被全局去重排除后块号失效) 返回 False。"""
    if ev.content:
        return True
    env = env if env is not None else idx.load_env(ev.snapshot_id)
    if not env:
        return False
    conv = env.get("conversation") or []
    b = ev.anchor
    blk = conv[b] if isinstance(b, int) and 0 <= b < len(conv) else None
    if not isinstance(blk, dict):
        return False
    text = message_text(blk)
    if not text.strip():
        return False
    ev.content = text
    ev.role = block_role(blk)
    ev.session_id = str((env.get("capture") or {}).get("source_session_id") or "")
    ev.source_timestamp = str(blk.get("ts") or env.get("created_at") or "")
    ev.token_estimate = estimate_tokens(text)
    return True

