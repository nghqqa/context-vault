"""工程证据组装 — AML 证据路径的组装层 (纯 Python 3.9+ 标准库; 全程确定性; 不调用任何模型)。

输入 cv_retrieval 的消息级候选 (一条消息一条, 稳定 ID), 输出可以直接交给编码智能体的历史证据:

  1. 相邻扩展   一次命中往往只是「用户描述问题」; 把同一轮对话里的后续回答 / 工具回显 / 验证补进来。
                规则固定、可解释 (见 _expand_range): 不跨到下一条用户提问, 回答条数有上限。
  2. 合并去重   相邻或重叠的命中区间合并成一条; 已经返回过的块不再重复出现; 正文完全相同的块只出一次。
  3. 长文本截取 装得下就原样返回; 装不下按「查询命中最密集」取若干区间 — 对齐行边界、不切断
                标识符、保留报错行, 连续重复的日志行先折叠。同一长消息可以取出多个区间。
  4. Token 预算 单条 / 相邻上下文 / 单会话 / 单次响应 四级预算, 超出才裁剪; 全部是估算值
                (cv_retrieval.estimate_tokens, 不是任何官方 tokenizer 的精确计数)。

返回的每一段文本都是已写入消息的原文 (或带省略标记的原文区间), 不生成、不改写、不总结。
证据 ID = `快照ID:b块序号` (命中消息); 合并进来的相邻块记在 provenance["blocks"], ID 不变。

策略 (EvidenceConfig.strategy):
    legacy   第一阶段路径 (aml_adapter.AMLMemoryAdapter._search_legacy), 不经过本模块
    message  只做消息级召回: 一条消息一条, 不扩展相邻、不合并 (受单条预算约束)
    evidence 消息级召回 + 相邻组装 + 合并去重 + 预算选择
"""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import MISSING, dataclass, field, fields as dc_fields
import os
from pathlib import Path
import re

from cv_rank import _ts_ge, match_agent_scope, match_project_scope, normalize_since
import cv_retrieval as R

__all__ = [
    "EvidenceConfig",
    "search_index_evidence",
    "search_evidence",
    "fit_text",
    "collapse_repeats",
    "RRF_K",
]

RRF_K = 60                    # 记忆票与词法位次做 RRF 融合的常数
MEMORY_VOTE_WEIGHT = 0.5      # 记忆路权重: 只能「抬」词法候选, 不足以单独把一条消息顶到最前
MIN_CONTEXT_TOKENS = 16       # 相邻块分到的预算低于此值就整块不带 (带半句话没有意义)
NARRATIVE_WHOLE_TOKENS = 256  # 不超过这个长度的 user / assistant 相邻块整块带入, 不参与预算均分
MAX_WINDOWS = 3               # 一条长消息最多取几个区间
FIRST_WINDOW_SHARE = 0.6      # 首个区间最多占单条预算的比例 (其余留给未覆盖的查询词)
TAIL_SHARE = 0.25             # 长文本截取时留给末尾的比例: 工具回显 / 长叙述的结论通常在最后 (最终结果、验证、异常的最后一行)
ELLIPSIS = "…"
SIGNAL_RE = re.compile(                       # 报错 / 失败 / 通过 等信号行: 截取时的次级锚点
    r"Traceback|Exception|\bError\b|\berr\b|panic|fatal|FAIL(?:ED|URE)?|\bassert\b|uncaught|"
    r"Segmentation|timeout|deadlock|\bpass(?:ed)?\b|\bok\b|✓|✔|×|✗|"
    r"报错|错误|异常|失败|通过|成功|超时|死锁", re.IGNORECASE)
_NORM_LINE_RE = re.compile(r"0x[0-9a-fA-F]+|\d+")
_WORD_RE = re.compile(r"[A-Za-z0-9_]")
_ENV_PREFIX = R.EVIDENCE_ENV_PREFIX
_BOOL_TEXT = {"1": True, "0": False, "true": True, "false": False, "on": True, "off": False,
              "yes": True, "no": False}


# ================================================================ 配置

@dataclass(frozen=True)
class EvidenceConfig:
    """证据路径的全部可调参数 (默认值 = 本地 profile 的取值; 竞赛参数归 AML 配置档)。

    来源优先级: 代码传入的 overrides > 环境变量 CV_AML_EVIDENCE_<字段名大写> > 默认值。
    竞赛配置档的 retrieval.evidence 由 aml_profile 解析后写进环境变量, 因此三层共用一条解析路径。
    """
    strategy: str = "evidence"     # message | evidence (legacy 不经过本模块)
    pool: int = 400                # 候选池: 块级命中里取前多少条进入组装
    neighbors: int = 6             # 相邻扩展: 锚点之后 (工具锚点则为前后) 最多再带几个块
    lookback: int = 3              # 相邻扩展: 锚点之前最多回看几个块
    answer_blocks: int = 2         # 用户提问作锚时, 最多带几条 assistant 回答
    merge: bool = True             # 相邻 / 重叠区间合并, 已返回的块不重复
    item_budget: int = 1024        # 单条证据预算 (token 估算; 0 = 不限)
    context_budget: int = 512      # 相邻上下文预算: 单条证据里非锚点部分的上限 (0 = 不限)
    session_budget: int = 0        # 单会话软上限: 超出后该会话的后续证据只保留锚点摘录 (0 = 不限)
    total_budget: int = 0          # 单次 Search 总预算 (0 = 只受 top_k 与单条预算约束)
    max_items: int = 0             # 最大返回条数 (0 = top_k)
    min_tokens: int = 4            # 相邻块的最小有效长度: 过短的应答不作为上下文带入
    memory: str = "boost"          # 规则记忆的用法: off | boost (为来源消息投票) | items (单独成条)
    index_text: str = "default"    # 索引文本: default (tool 前 500 字符 / 叙述前 180 词) | full (全文)
    govern: bool = False           # 错误证据治理 (过期 / 失败 / 验证线索)
    abstain: str = "off"           # 证据不足时的处理: off | observe (只上报置信特征, 不丢弃) | on (返回空数组)
    thresholds: dict = field(default_factory=dict)   # 弃答阈值 (见 cv_governance.AbstainThresholds)

    @classmethod
    def resolve(cls, overrides: dict | None = None, environ: dict | None = None) -> "EvidenceConfig":
        env = os.environ if environ is None else environ
        names = {f.name: f for f in dc_fields(cls)}
        vals: dict = {}
        for name, f in names.items():
            raw = env.get(_ENV_PREFIX + name.upper())    # 环境变量名一律大写 (Linux 区分大小写)
            if raw is not None and str(raw) != "":
                vals[name] = _coerce(name, raw, _default_of(f))
        for name, raw in (overrides or {}).items():
            if name not in names:
                raise ValueError(f"未知的证据配置项: {name}")
            vals[name] = _coerce(name, raw, _default_of(names[name]))
        cfg = cls(**vals)
        bad = []
        if cfg.strategy not in ("message", "evidence"):
            bad.append(f"strategy 必须是 message / evidence, 得到 {cfg.strategy!r}")
        if cfg.memory not in ("off", "boost", "items"):
            bad.append(f"memory 必须是 off / boost / items, 得到 {cfg.memory!r}")
        if cfg.abstain not in ("off", "observe", "on"):
            bad.append(f"abstain 必须是 off / observe / on, 得到 {cfg.abstain!r}")
        if cfg.index_text not in ("default", "full"):
            bad.append(f"index_text 必须是 default / full, 得到 {cfg.index_text!r}")
        for name in ("pool", "neighbors", "lookback", "answer_blocks", "item_budget", "context_budget",
                     "session_budget", "total_budget", "max_items", "min_tokens"):
            if getattr(cfg, name) < 0:
                bad.append(f"{name} 不能为负, 得到 {getattr(cfg, name)}")
        if cfg.pool < 1:
            bad.append("pool 必须 ≥ 1")
        if bad:
            raise ValueError("证据配置不合法: " + "; ".join(bad))
        return cfg


def _default_of(f):
    """字段的默认值 (带 default_factory 的字段取工厂产物, 用来判断该按什么类型解析)。"""
    if f.default_factory is not MISSING:          # dataclass: 未设置 default_factory 时它是 MISSING 而不是 None
        return f.default_factory()
    return f.default


def _coerce(name: str, raw, default):
    if isinstance(default, bool):
        if isinstance(raw, bool):
            return raw
        key = str(raw).strip().lower()
        if key not in _BOOL_TEXT:
            raise ValueError(f"{name} 必须是布尔值, 得到 {raw!r}")
        return _BOOL_TEXT[key]
    if isinstance(default, int):
        try:
            return int(str(raw).strip())
        except ValueError as e:
            raise ValueError(f"{name} 必须是整数, 得到 {raw!r}") from e
    if isinstance(default, dict):
        if isinstance(raw, dict):
            return dict(raw)
        import json
        try:
            obj = json.loads(raw)
        except ValueError as e:
            raise ValueError(f"{name} 必须是 JSON 对象, 得到 {raw!r}") from e
        if not isinstance(obj, dict):
            raise ValueError(f"{name} 必须是 JSON 对象")
        return obj
    return str(raw)


# ================================================================ 长文本截取

def collapse_repeats(lines: list, min_run: int = 3) -> tuple:
    """折叠连续的近似重复行 (只有数字 / 内存地址不同的行视为同一行, 如重复堆栈帧、逐条测试输出)。

    返回 (保留行列表 [(原始行号 | None, 行文本)], 折叠掉的行数)。保留行里插入形如
    `… [N similar lines collapsed] …` 的标记行 (原始行号为 None), 让读者知道这里省略了重复内容。
    只在正文必须截取时使用; 装得下预算的文本原样返回, 不做折叠。
    """
    keys = [_NORM_LINE_RE.sub("#", ln.strip()) for ln in lines]
    kept: list = []
    dropped = 0
    i, n = 0, len(lines)
    while i < n:
        j = i + 1
        while j < n and keys[j] == keys[i]:
            j += 1
        if j - i >= min_run and keys[i]:
            kept.append((i, lines[i]))
            kept.append((None, f"{ELLIPSIS} [{j - i - 1} similar lines collapsed] {ELLIPSIS}\n"))
            dropped += j - i - 1
        else:
            kept.extend((k, lines[k]) for k in range(i, j))
        i = j
    return kept, dropped


def _chars_for_budget(text: str, budget: int) -> int:
    est = R.estimate_tokens(text)
    if est <= 0:
        return len(text)
    return max(12, int(len(text) * budget / est * 0.96))


def _snap_end(text: str, pos: int, limit: int) -> int:
    """行内截断的右边界: 不切断标识符 — 落在单词内部时退到最近的空白 / 分隔符。"""
    pos = min(max(pos, 1), limit)
    if pos >= len(text) or not (_WORD_RE.match(text[pos - 1] or " ") and _WORD_RE.match(text[pos] or " ")):
        return pos
    window = text[max(0, pos - 64):pos]
    cut = max(window.rfind(" "), window.rfind("\t"), window.rfind(","), window.rfind(";"),
              window.rfind(")"), window.rfind("]"), window.rfind("}"))
    if cut < 0:
        return pos
    return max(1, max(0, pos - 64) + cut + 1)


def _snap_start(text: str, pos: int) -> int:
    if pos <= 0 or not (_WORD_RE.match(text[pos - 1] or " ") and _WORD_RE.match(text[pos] or " ")):
        return pos
    window = text[pos:pos + 64]
    cut = min((i for i in (window.find(" "), window.find("\t"), window.find("("), window.find("["),
                           window.find("{")) if i >= 0), default=-1)
    return pos if cut < 0 else pos + cut + 1


def _fit_single_line(text: str, budget: int, profile) -> tuple:
    """单行长文本 (压缩 JSON / 一行堆栈): 在预算内取一段, 尽量落在首个查询命中附近。"""
    max_chars = _chars_for_budget(text, budget)
    hits = profile.hits(text) if profile is not None else []
    if hits:
        # 命中最密集的一段: 以某个命中为起点, 窗口内命中数最多 (并列取最靠前)
        best_i, best_n = hits[0][0], -1
        for idx, (s, _e, _u) in enumerate(hits):
            n = sum(1 for h in hits[idx:] if h[0] < s + max_chars)
            if n > best_n:
                best_i, best_n = s, n
        start = max(0, best_i - max_chars // 4)
    else:
        start = 0
    end = _snap_end(text, min(len(text), start + max_chars), len(text))
    start = _snap_start(text, start)
    body = text[start:end]
    while R.estimate_tokens(body) > budget and len(body) > 16:
        end = _snap_end(text, max(start + 8, int(start + (end - start) * 0.9)), len(text))
        body = text[start:end]
    prefix = f"{ELLIPSIS} " if start > 0 else ""
    suffix = f" {ELLIPSIS}" if end < len(text) else ""
    return prefix + body + suffix, [[start, end]], True


def _best_window(weights: list, costs: list, cap: int, active: list) -> tuple:
    """在保留行序列上找总代价 ≤ cap、有效权重最大的连续区间 (并列: 起点最早, 再区间最短)。"""
    best_key, best = None, (0, 0)
    i, acc, cost = 0, 0.0, 0
    for j in range(len(weights)):
        acc += weights[j] if active[j] else 0.0
        cost += costs[j]
        while cost > cap and i < j:
            acc -= weights[i] if active[i] else 0.0
            cost -= costs[i]
            i += 1
        if cost > cap:          # 单行就超预算: 区间缩到这一行 (渲染时行内截断)
            acc = weights[j] if active[j] else 0.0
            cost = costs[j]
            i = j
        key = (round(acc, 6), -i, -(j - i))
        if best_key is None or key > best_key:
            best_key, best = key, (i, j)
    return best


def fit_text(text: str, budget_tokens: int, profile=None) -> tuple:
    """把一条消息正文装进 token 预算。返回 (文本, 原文字符区间列表, 是否截取过)。

    - 预算不限或装得下: 原样返回, spans = [[0, len]];
    - 多行文本: 先折叠连续重复行, 再选区间 — 首个区间取「查询命中 + 信号行」权重最大的一段
      (至多占预算的 FIRST_WINDOW_SHARE), 若还有查询命中没被覆盖, 用剩余预算再取最多
      MAX_WINDOWS - 1 个区间; 最后把剩余预算还给首个区间向两侧扩展上下文;
    - 单行长文本: 在首个命中附近行内截断, 边界对齐到空白 / 分隔符。
    区间之间以单独一行省略号连接; 首尾省略时加省略号前缀 / 后缀。空预算返回空串。
    """
    if not text:
        return "", [], False
    if not budget_tokens:        # None / 0 = 不限预算
        return text, [[0, len(text)]], False
    if R.estimate_tokens(text) <= budget_tokens:
        return text, [[0, len(text)]], False
    lines = text.splitlines(keepends=True)
    if len(lines) <= 1:
        return _fit_single_line(text, budget_tokens, profile)
    offsets, pos = [], 0
    for ln in lines:
        offsets.append(pos)
        pos += len(ln)

    def line_of(char_pos: int) -> int:
        lo, hi = 0, len(offsets) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if offsets[mid] <= char_pos:
                lo = mid
            else:
                hi = mid - 1
        return lo

    kept, _dropped = collapse_repeats(lines)
    kept_line_of_orig = {orig: k for k, (orig, _ln) in enumerate(kept) if orig is not None}
    weights = [0.0] * len(kept)
    query_hit = [False] * len(kept)
    if profile is not None:
        for s, _e, _u in profile.hits(text):
            k = kept_line_of_orig.get(line_of(s))
            if k is not None:
                weights[k] += 1.0
                query_hit[k] = True
    for k, (orig, ln) in enumerate(kept):
        if orig is not None and SIGNAL_RE.search(ln):
            weights[k] += 0.5
        elif orig is not None and k == 0:
            weights[k] += 0.25          # 开头行: 没有任何命中时至少保留消息的起头
    costs = [R.estimate_tokens(ln) for _o, ln in kept]
    has_hits = any(query_hit)

    # 尾部保留: 只按「查询命中 + 信号行」选区间, 会把末尾的结论截掉 — 而长工具回显的最终结果、修复后的验证、
    # 堆栈的最后一行都在末尾, 且往往不含查询词 (V2 fix_buried_in_tool_output: 不设预算 100% → 设预算 0%)。
    # 末尾若干行 (至多 TAIL_SHARE) 先定下来, 其余预算再按权重选区间; 区间相邻时会合并。
    covered = [False] * len(kept)
    main_budget = budget_tokens
    tail_budget = int(budget_tokens * TAIL_SHARE)
    if tail_budget >= MIN_CONTEXT_TOKENS and len(kept) > 1:
        acc, k = 0, len(kept)
        while k - 1 >= 0 and acc + costs[k - 1] <= tail_budget:
            k -= 1
            acc += costs[k]
        if 0 < k <= len(kept) - 1:            # 至少一行在尾部之前, 至少一行在尾部里 (最后一行自己就超份额时不保留)
            for t in range(k, len(kept)):
                covered[t] = True
            main_budget = budget_tokens - acc
            tail_range = (k, len(kept) - 1)
        else:
            tail_range = None
    else:
        tail_range = None

    chosen: list = []
    remaining = main_budget
    first_cap = int(main_budget * FIRST_WINDOW_SHARE) if has_hits else main_budget
    caps = []
    for n in range(MAX_WINDOWS):
        cap = first_cap if n == 0 else remaining
        if cap < MIN_CONTEXT_TOKENS:
            break
        active = [not c for c in covered]
        if n > 0 and not any(query_hit[k] and active[k] for k in range(len(kept))):
            break
        i, j = _best_window(weights, costs, cap, active)
        chosen.append([i, j])
        caps.append(cap)
        for k in range(i, j + 1):
            covered[k] = True
        remaining -= sum(costs[i:j + 1])
    if not chosen:
        chosen.append([0, 0])
    if tail_range is not None:
        chosen.append([tail_range[0], tail_range[1]])

    # 剩余预算还给首个区间: 向两侧扩展上下文。还有查询命中没被覆盖时, 扩展不超过首个区间的预算上限 (给后续区间留量);
    # 命中都已覆盖 (或本来就没有命中) 时, 剩余预算全部给它 — 留着不用只会让长日志白白少带回一段。
    if remaining >= MIN_CONTEXT_TOKENS and chosen[0][1] - chosen[0][0] >= 0:
        i, j = chosen[0]
        head_room = int(main_budget * FIRST_WINDOW_SHARE) if has_hits else main_budget
        used = sum(costs[i:j + 1])
        hits_left = any(query_hit[k] and not covered[k] for k in range(len(kept)))
        can = remaining if not hits_left else min(remaining, max(0, head_room - used))
        left, right = i, (tail_range[0] if tail_range is not None else len(kept)) - 1 - j   # 尾部已单独保留, 不再重复扩展进去
        while can >= MIN_CONTEXT_TOKENS and (left > 0 or right > 0):
            grew = False
            if left > 0 and costs[i - 1] <= can:
                i -= 1
                can -= costs[i]
                left -= 1
                grew = True
            if can >= MIN_CONTEXT_TOKENS and right > 0 and costs[j + 1] <= can:
                j += 1
                can -= costs[j]
                right -= 1
                grew = True
            if not grew:
                break
        chosen[0] = [i, j]

    chosen.sort()
    merged: list = []
    for w in chosen:
        if merged and w[0] <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], w[1])
        else:
            merged.append(list(w))

    parts, spans = [], []
    for n, (i, j) in enumerate(merged):
        first_orig = next((kept[k][0] for k in range(i, j + 1) if kept[k][0] is not None), None)
        last_orig = next((kept[k][0] for k in range(j, i - 1, -1) if kept[k][0] is not None), None)
        if first_orig is None:
            continue
        start, end = offsets[first_orig], offsets[last_orig] + len(lines[last_orig])
        if i == j and costs[i] > budget_tokens:
            body, sp, _tr = _fit_single_line(kept[i][1], budget_tokens, profile)
            base = offsets[kept[i][0]]
            seg = body
            spans.extend([[base + s, base + e] for s, e in sp])
        else:
            seg = "".join(kept[k][1] for k in range(i, j + 1))
            spans.append([start, end])
        if n > 0:
            parts.append(f"{ELLIPSIS}\n")
        parts.append(seg if seg.endswith("\n") or n == len(merged) - 1 else seg + "\n")
    body = "".join(parts)
    first_start = spans[0][0] if spans else 0
    last_end = spans[-1][1] if spans else 0
    if first_start > 0 and text[:first_start].strip():
        body = f"{ELLIPSIS}\n" + body
    if last_end < len(text) and text[last_end:].strip():
        if not body.endswith("\n"):
            body += "\n"
        body += f"{ELLIPSIS}\n"
    return body, spans, True


# ================================================================ 相邻扩展

class _SnapshotView:
    """一次检索内对同一快照的只读视图 (块正文 / 角色), 避免对同一快照反复取正文。"""

    def __init__(self, env: dict):
        self.capture = env.get("capture") if isinstance(env.get("capture"), dict) else {}
        self.created_at = str(env.get("created_at") or "")
        conv = [b if isinstance(b, dict) else None for b in env.get("conversation") or []]
        self.conv = conv
        self.roles = [R.block_role(b) if b is not None and R.message_text(b).strip() else None for b in conv]


def _expand_range(view: _SnapshotView, anchor: int, cfg: EvidenceConfig) -> list:
    """锚点 → 要一并返回的块序号 (含锚点, 升序)。规则:

    用户提问    之后到下一条用户提问为止: 最多 answer_blocks 条 assistant 回答, 其间的 tool 回显、
                紧随其后的验证输出与那句验证结论一并带上 (提问 → 报错 → 根因 → 修复 → 验证), 总数不超过 neighbors。
    assistant   之前回看至多 lookback 个块 (遇到本轮的用户提问即停并带上它); 之后带紧随的 tool
                输出与下一条 assistant (验证 / 结论), 不跨到下一条用户提问。
    tool 回显   之前带上发起这次调用的 assistant 说明; 之后带至多 answer_blocks 条 assistant 解读
                (根因 / 修复 / 结论) 与其间的 tool 输出。
    相邻扩展关闭 (neighbors = 0 且 lookback = 0) 时只有锚点本身。
    """
    roles = view.roles
    n = len(roles)
    a = anchor
    lo = hi = a
    role_a = roles[a]
    if cfg.neighbors <= 0 and cfg.lookback <= 0:
        return [a]
    if role_a == "user":
        n_answer, trailing_tool, i = 0, False, a + 1
        while i < n and roles[i] is not None and roles[i] != "user" and i - a <= cfg.neighbors:
            if roles[i] == "assistant":
                # 回答条数用满后仍然允许再带一条: 紧跟在验证输出后面的那句结论 (「验证通过」)
                if n_answer >= cfg.answer_blocks and not trailing_tool:
                    break
                n_answer += 1
                trailing_tool = False
            else:
                trailing_tool = n_answer >= cfg.answer_blocks
            hi = i
            i += 1
    elif role_a == "assistant":
        i, steps = a - 1, 0
        while i >= 0 and steps < cfg.lookback and roles[i] is not None:
            lo = i
            steps += 1
            if roles[i] == "user":
                break
            i -= 1
        if cfg.neighbors > 0:
            n_answer, i = 0, a + 1
            while i < n and roles[i] is not None and roles[i] != "user" and i - a <= cfg.neighbors:
                if roles[i] == "assistant":
                    if n_answer >= 1:
                        break
                    n_answer += 1
                hi = i
                i += 1
    else:
        i, steps = a - 1, 0
        while i >= 0 and steps < cfg.lookback and roles[i] is not None and roles[i] != "user":
            lo = i
            steps += 1
            if roles[i] == "assistant":
                break
            i -= 1
        if cfg.neighbors > 0:
            n_answer, i = 0, a + 1
            while i < n and roles[i] is not None and roles[i] != "user" and i - a <= cfg.neighbors:
                if roles[i] == "assistant":
                    n_answer += 1
                    hi = i
                    if n_answer >= cfg.answer_blocks:
                        break
                elif roles[i] == "tool":
                    hi = i
                i += 1
    return list(range(lo, hi + 1))


def _render(view: _SnapshotView, anchor: int, blocks: list, cfg: EvidenceConfig, profile,
            item_budget: int) -> tuple:
    """把锚点与相邻块渲染成一条证据文本。返回 (文本, 区间映射, 是否截取, 折叠行数)。"""
    anchor_text = R.message_text(view.conv[anchor])
    ctx = [i for i in blocks if i != anchor]
    # 只有真的带相邻上下文时, 锚点才需要给上下文让出预算 (最多让出一半); item_budget = 0 表示不限
    reserve = min(cfg.context_budget or item_budget, item_budget // 2) if (item_budget and ctx) else 0
    anchor_cap = (item_budget - reserve) if item_budget else 0
    a_body, a_spans, a_trunc = fit_text(anchor_text, anchor_cap, profile)
    a_tokens = R.estimate_tokens(a_body)
    pieces: dict = {anchor: a_body}
    spans = {str(anchor): a_spans}
    truncated = a_trunc
    collapsed = 0
    if ctx:
        # 上下文分配顺序: assistant 结论 → tool 回显 → 用户提问; 同类按离锚点的距离
        order = sorted(ctx, key=lambda i: ({"assistant": 0, "tool": 1}.get(view.roles[i], 2), abs(i - anchor)))
        room = (item_budget - a_tokens) if item_budget else None          # 单条证据预算里还剩多少 (硬上限)
        soft = cfg.context_budget or 0                                     # 相邻上下文预算 (锚点必须让出的份额)
        if room is not None and soft:
            # 锚点用不完的那一份让给相邻上下文: 锚点常常只是用户的一句提问 (几十 token), 证据本身在它后面的
            # 长工具回显 / diff 里; 死守相邻预算会让一条 2000 token 的日志只带回 512 token 的开头
            # (V2 实测: fix_buried_in_tool_output 不设预算 100% → 相邻预算 512 时 0%)。
            soft = max(soft, room)
        if room is None and not soft:
            remaining = None                      # 两级预算都不限: 相邻块整块带入
        elif room is not None:
            remaining = max(0, min(soft, room) if soft else room)
        else:
            remaining = soft
        pending = [i for i in order
                   if not cfg.min_tokens or R.estimate_tokens(R.message_text(view.conv[i])) >= cfg.min_tokens]
        for n, i in enumerate(pending):
            text_i = R.message_text(view.conv[i])
            need = R.estimate_tokens(text_i)
            narrative = view.roles[i] in ("user", "assistant")
            # 短的叙述块 (结论 / 根因 / 提问) 整块带入: 它们才是证据本身, 可以超出相邻预算, 只受单条证据
            # 总预算约束。均分相邻预算会让长工具输出吃掉自己那一份, 而带着关键事实的结论句被截成半句
            # (第二阶段实测: 均分时 dev 完整证据率 98.2 → 77.0, 而出问题的条目离单条上限还差一半)。
            whole = narrative and need <= NARRATIVE_WHOLE_TOKENS and (room is None or need <= room)
            if whole:
                share = need if remaining is not None else None
            elif remaining is None:
                share = None
            else:
                if remaining < MIN_CONTEXT_TOKENS:
                    break
                share = remaining // (len(pending) - n)
            body, sp, tr = fit_text(text_i, share, profile)
            if not body.strip():
                continue
            cost = R.estimate_tokens(body)
            if remaining is not None:
                remaining = max(0, remaining - cost)
            if room is not None:
                room = max(0, room - cost)
            pieces[i] = body
            spans[str(i)] = sp
            truncated = truncated or tr
    if len(pieces) == 1:
        return pieces[anchor], spans, truncated, collapsed
    out = []
    for i in sorted(pieces):
        out.append(f"[{view.roles[i]}]\n{pieces[i]}")
        if not out[-1].endswith("\n"):
            out[-1] += "\n"
        out.append("\n")
    return "".join(out).rstrip("\n"), spans, truncated, collapsed


def _refit(ev: R.Evidence, budget: int, cfg: EvidenceConfig, profile) -> None:
    """首条证据超出总预算: 以总预算为单条上限重新渲染 — 锚点 + 截取后的相邻上下文, 而不是只留锚点
    (锚点常常只是用户的一句提问, 证据在它后面的工具回显里; 只留锚点等于返回了一条没有答案的提问)。
    带全部相邻块仍装不下 (角色标签等开销) 时, 按「结论 → 工具回显 → 用户提问」的顺序从后往前少带一块再试;
    连锚点都装不下才退成只保留锚点并截到预算以内 (保证不为空)。"""
    view = ev.provenance.get("_view")
    budget = max(budget, MIN_CONTEXT_TOKENS)
    ctx = [i for lo, hi in (ev.provenance.get("blocks") or []) for i in range(lo, hi + 1) if i != ev.anchor]
    ctx.sort(key=lambda i: ({"assistant": 0, "tool": 1}.get(view.roles[i], 2), abs(i - ev.anchor)))
    body = None
    for n in range(len(ctx), -1, -1):
        blocks = [ev.anchor, *ctx[:n]]
        cand, spans, trunc, _c = _render(view, ev.anchor, blocks, cfg, profile, budget)
        if cand.strip() and R.estimate_tokens(cand) <= budget:
            body = cand
            break
    if body is None:
        blocks = [ev.anchor]
        body, spans, trunc, _c = _render(view, ev.anchor, blocks,
                                         EvidenceConfig(**{**_cfg_dict(cfg), "context_budget": 0}), profile, budget)
    ev.content = body
    ev.token_estimate = R.estimate_tokens(body)
    ev.provenance["spans"] = spans
    ev.provenance["blocks"] = _ranges(blocks)
    ev.provenance["truncated"] = trunc
    ev.provenance["context_blocks"] = len(blocks) - 1


def _cfg_dict(cfg: EvidenceConfig) -> dict:
    return {f.name: getattr(cfg, f.name) for f in dc_fields(cfg)}


# ================================================================ 记忆融合

def memory_evidence_id(kind, content) -> str:
    import hashlib
    return "mem_" + hashlib.sha1(f"{kind}|{content}".encode("utf-8")).hexdigest()[:16]


def _fuse_memory(cands: list, mems: list, cfg: EvidenceConfig, profile) -> tuple:
    """规则记忆 → 候选。boost: 记忆为其来源消息投一票, 与词法位次做 RRF (不新增候选);
    items: 记忆条目单独成条 (与第一阶段同形)。返回 (新候选列表, 池外记忆数)。"""
    if cfg.memory != "items":
        if cfg.memory != "boost" or not mems:
            return cands, 0
        votes: dict = {}
        for m in mems:
            key = (str(m.get("snapshot") or ""), m.get("block_idx"))
            if key[0] and isinstance(key[1], int):
                votes.setdefault(key, []).append(m)
        by_key = {(c.snapshot_id, c.anchor): c for c in cands}
        fused = {key: 1.0 / (RRF_K + i + 1) for i, key in enumerate(by_key)}
        outside = 0
        mem_order = sorted(votes, key=lambda k: (-max(float(m.get("score") or 0) for m in votes[k]), k))
        for r, key in enumerate(mem_order):
            if key in by_key:
                fused[key] += MEMORY_VOTE_WEIGHT / (RRF_K + r + 1)
            else:
                outside += 1
        for key, score in fused.items():
            by_key[key].score = score
        cands.sort(key=lambda c: (-c.score, c.snapshot_id, c.anchor))
        return cands, outside
    out = list(cands)
    seen = {c.evidence_id for c in out}
    for rank, m in enumerate(mems):
        content = str(m.get("content") or "").strip()
        if not content:
            continue
        eid = memory_evidence_id(m.get("kind"), content)
        if eid in seen:
            continue
        seen.add(eid)
        out.append(R.Evidence(
            evidence_id=eid, snapshot_id=str(m.get("snapshot") or ""), session_id="", anchor=-1,
            role="memory", content=content, source_timestamp=str(m.get("event_ts") or ""),
            score=float(m.get("score") or 0.0), source_type="memory",
            token_estimate=R.estimate_tokens(content),
            provenance={"kind": m.get("kind"), "status": m.get("status", "active"),
                        "_project": m.get("project") or ""},
            features={"coverage": profile.text_coverage(content), "memory_rank": rank}))
    msg_rank = {(c.snapshot_id, c.anchor): i for i, c in enumerate(cands)}
    mem_rank = {c.evidence_id: i for i, c in enumerate(out) if c.source_type == "memory"}
    for c in out:
        if c.source_type == "memory":
            c.score = MEMORY_VOTE_WEIGHT / (RRF_K + mem_rank[c.evidence_id] + 1)
        else:
            c.score = 1.0 / (RRF_K + msg_rank[(c.snapshot_id, c.anchor)] + 1)
    out.sort(key=lambda c: (-c.score, c.snapshot_id, c.anchor))
    return out, 0


def _governance_module():
    try:
        import cv_governance
    except ImportError as e:   # 配置打开了尚未随本版本提供的组件: 明确报错, 不静默降级
        raise RuntimeError("证据治理 / 弃答组件不可用 (tools/cv_governance.py 未安装)") from e
    return cv_governance


# ================================================================ 主流程

def _filter_memories_scope(mems: list, idx, *, project: str | None = None,
                           agent: str | None = None, since_iso: str = "") -> list:
    """对记忆候选施加与快照一致的严格作用域过滤 (防止跨项目/跨客户端/过期快照元数据泄漏)。"""
    if not mems or not (project or agent or since_iso):
        return mems
    meta_map = getattr(idx, "meta", None) or {}
    out: list = []
    for m in mems:
        sid = str(m.get("snapshot") or "")
        row = meta_map.get(sid) if sid else None
        if row is None and sid and hasattr(idx, "load_env"):
            env = idx.load_env(sid)
            if env:
                cap = env.get("capture") or {}
                row = {"cwd": cap.get("cwd"), "agent": cap.get("agent"),
                       "created_at": env.get("created_at")}
        if agent:
            if not row or not match_agent_scope(row.get("agent"), agent):
                continue
        if project:
            mem_proj = str(m.get("project") or "")
            if row and row.get("cwd"):
                if not match_project_scope(row.get("cwd"), project):
                    continue
            elif not match_project_scope(mem_proj, project):
                continue
        if since_iso:
            ev_ts = str(m.get("event_ts") or "")
            if ev_ts:
                if not _ts_ge(ev_ts, since_iso):
                    continue
            elif row and row.get("created_at"):
                if not _ts_ge(str(row.get("created_at") or ""), since_iso):
                    continue
        out.append(m)
    return out


def search_index_evidence(idx, vault, query: str, *, lock=None, top_k: int = 100,
                          budget_tokens=None, include_memories: bool = True,
                          include_history: bool = False, cfg: EvidenceConfig | None = None,
                          strategy: str = "evidence", project: str | None = None,
                          agent: str | None = None, since: str | None = None,
                          now: float | None = None, return_selected: bool = False,
                          govern_ctx=None) -> dict:
    """与适配器解耦的证据检索主流程 (AML 与通用 Vault 证据服务共用)。

    返回 {query, total, trimmed, results, evidence}; return_selected=True 时额外返回 selected (Evidence 列表)。
    """
    cfg = cfg or EvidenceConfig()
    strategy = strategy if strategy in ("message", "evidence") else "evidence"
    top_k = max(1, min(int(top_k), 1000))
    total_budget = int(budget_tokens) if budget_tokens else cfg.total_budget
    since_iso = normalize_since(since, now) if since else ""
    profile = R.QueryProfile(query, idx.tokenizer, idx.code_aware)
    guard = lock if lock is not None else nullcontext()
    with guard:
        pool = top_k if strategy == "message" else max(cfg.pool, top_k)
        cands, stats = R.message_candidates(
            idx, query, pool=pool, profile=profile, load=False,
            project=project, agent=agent, since=since, now=now,
        )
        mems = []
        if include_memories and cfg.memory != "off" and (Path(vault) / "vault.db").is_file():
            import cv_memory
            # track_hits=False: hits/last_used 是控制台遥测, 不该让检索路径每次都产生一次持久化写入
            mems = cv_memory.memory_search_api(
                vault, query, limit=min(top_k, 50),
                include_history=include_history,
                project=project,
                since=(since_iso or None),
                track_hits=False,
            )
            if mems and (project or agent or since_iso):
                mems = _filter_memories_scope(mems, idx, project=project, agent=agent, since_iso=since_iso)
    info = {"strategy": strategy, **stats, "memory_hits": len(mems)}
    # 治理先于记忆融合: 治理的固定乘数是按词法分 (绝对量) 标定的; 记忆投票会把分数换成压缩过的 RRF 位次分
    # (第 1 名 0.0164、第 20 名 0.0125), 这时再乘 0.9 就足以把第一名压到十几名之后 — 两个开关一起打开时
    # 规模套件 R@10 从 89.6 塌到 33.3 (第二阶段实测), 所以乘数只作用在融合之前的词法分上。
    if cfg.govern and cands:
        cands = _governance_module().govern(cands, govern_ctx if govern_ctx is not None else idx, profile, cfg)
    if cands or cfg.memory == "items":
        cands, outside = _fuse_memory(cands, mems, cfg, profile)
        info["memory_outside_pool"] = outside
    else:
        info["memory_outside_pool"] = len(mems)

    info["abstained"] = False
    if cfg.abstain != "off":
        decision = _governance_module().abstain(cands, profile, stats, cfg)
        info["abstain_reason"] = decision["reason"]
        info["confidence"] = decision["confidence"]
        info["abstain_features"] = decision["features"]
        info["abstain_thresholds"] = decision["thresholds"]
        if cfg.abstain == "on" and decision["abstained"]:
            info["abstained"] = True
            empty = {"query": query, "total": 0, "trimmed": False, "results": [], "evidence": info}
            if return_selected:
                empty["selected"] = []
            return empty
    if not cands:
        empty = {"query": query, "total": 0, "trimmed": False, "results": [], "evidence": info}
        if return_selected:
            empty["selected"] = []
        return empty

    limit = min(cfg.max_items, top_k) if cfg.max_items else top_k
    session_used: dict = {}
    covered: set = set()
    seen_text: set = set()
    assembled: list = []
    views: dict = {}
    used = 0
    trimmed = False
    for ev in cands:
        if len(assembled) >= limit:
            break
        if ev.source_type == "memory":
            if total_budget and assembled and used + ev.token_estimate > total_budget:
                trimmed = True
                break
            assembled.append(ev)
            used += ev.token_estimate
            continue
        view = views.get(ev.snapshot_id)
        if view is None:
            env = idx.load_env(ev.snapshot_id)
            view = _SnapshotView(env or {})
            views[ev.snapshot_id] = view
        if not R.materialize(
            idx,
            ev,
            env=None if view.conv is None else {
                "capture": view.capture,
                "created_at": view.created_at,
                "conversation": view.conv,
            },
        ):
            continue
        if strategy == "message":
            blocks = [ev.anchor]
        elif cfg.merge and (ev.snapshot_id, ev.anchor) in covered:
            continue
        else:
            blocks = _expand_range(view, ev.anchor, cfg) if strategy == "evidence" else [ev.anchor]
            if cfg.merge:
                blocks = [i for i in blocks if (ev.snapshot_id, i) not in covered]
                if not blocks:
                    continue
        norm = " ".join(" ".join(R.message_text(view.conv[i]) for i in blocks).split())[:400]
        if norm and norm in seen_text:
            continue
        if norm:
            seen_text.add(norm)
        item_budget = cfg.item_budget
        blocks_for_render = blocks
        if cfg.session_budget and session_used.get(ev.session_id, 0) >= cfg.session_budget:
            item_budget = max(cfg.item_budget // 4, MIN_CONTEXT_TOKENS) if cfg.item_budget else 0
            blocks_for_render = [ev.anchor]
        body, spans, trunc, _collapsed = _render(view, ev.anchor, blocks_for_render, cfg, profile, item_budget)
        if not body.strip():
            continue
        ev.content = body
        ev.token_estimate = R.estimate_tokens(body)
        if total_budget and assembled and used + ev.token_estimate > total_budget:
            # 预算取的是排序后的连续前缀: 装不下就停, 不再为后面的候选读快照、做渲染
            # (否则候选池有多大, 一次检索就要读多少个快照文件, 哪怕最终一条都返回不了)
            trimmed = True
            break
        ev.provenance = {
            "blocks": _ranges(blocks_for_render), "spans": spans, "truncated": trunc,
            "context_blocks": len(blocks_for_render) - 1, "_view": view,
        }
        if cfg.govern and ev.features.get("flags"):
            ev.provenance["flags"] = list(ev.features["flags"])
        covered.update((ev.snapshot_id, i) for i in blocks_for_render)
        session_used[ev.session_id] = session_used.get(ev.session_id, 0) + ev.token_estimate
        assembled.append(ev)
        used += ev.token_estimate

    selected: list = []
    for ev in assembled:
        if total_budget and not selected and ev.token_estimate > total_budget and ev.source_type == "message":
            _refit(ev, total_budget, cfg, profile)
            trimmed = True
            used = ev.token_estimate
        selected.append(ev)
    info.update({"assembled": len(assembled), "selected": len(selected), "returned_tokens": used,
                 "total_budget": total_budget or None})
    top_score = selected[0].score if selected else 1.0
    results = [ev.to_item(score=(ev.score / top_score if top_score else ev.score)) for ev in selected]
    out = {"query": query, "total": len(results), "trimmed": trimmed, "results": results, "evidence": info}
    if return_selected:
        out["selected"] = selected
    return out


def search_evidence(adapter, query: str, *, top_k: int = 100, budget_tokens=None,
                    include_memories: bool = True, include_history: bool = False,
                    cfg: EvidenceConfig | None = None, strategy: str = "evidence") -> dict:
    """AML 证据路径的一次 Search (由 aml_adapter.AMLMemoryAdapter.search 调用, 调用方负责校验入参)。

    返回与 legacy 路径同形的 {query, total, trimmed, results}; 另带 evidence 诊断 (不进官方响应)。
    """
    return search_index_evidence(
        adapter._idx, adapter.vault, query,
        lock=adapter._lock,
        top_k=top_k,
        budget_tokens=budget_tokens,
        include_memories=include_memories,
        include_history=include_history,
        cfg=cfg,
        strategy=strategy,
        govern_ctx=adapter,
    )


def _ranges(blocks: list) -> list:
    """块序号列表 → 连续区间 [[lo, hi], ...]。"""
    out: list = []
    for i in sorted(blocks):
        if out and i <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], i)
        else:
            out.append([i, i])
    return out
