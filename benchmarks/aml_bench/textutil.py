"""文本规范化与轻量分词 (纯标准库) — 校验器、语料构建、指标与关键词基线共用。

独立于 Context Vault 引擎代码 (被测系统不得参与定义评测口径)。
"""
from __future__ import annotations

import hashlib
import re

EN_STOPWORDS = frozenset(
    "the a an and or but if then else when while of to in on at by for with from as is are was were be "
    "been being am do does did doing have has had having i you he she it we they me him her them my your "
    "his its our their this that these those there here what which who whom whose how why not no so than "
    "too very can will just should now also about into over after before between out up down off again "
    "further once only own same s t d ll re ve m y please need needs wants want use using used uses make "
    "makes made get gets got let lets try tries tried still stills fails fail failing failed error errors "
    "fix fixes fixed issue issues bug bugs test tests testing working works worked work does doesn didn "
    "isn aren wasn weren".split()
)
ZH_STOP = frozenset(
    "的 了 在 是 我 有 和 就 不 人 都 一 一个 上 也 很 到 说 要 去 你 会 着 没有 看 好 自己 这 那 "
    "他 她 它 我们 你们 他们 这个 那个 什么 怎么 如何 因为 所以 但是 如果 然后 可以 需要 应该 "
    "已经 还是 以及 或者 进行 使用 我们 一下 问题 之后 之前 现在 这里 那里 其中 并且 不过 于是 "
    "对于 关于 通过 以及 还是 这样 那样 可能 必须 不会 不能 一个 一些 所有 每个 其他".split()
)

_WORD_RE = re.compile(r"[A-Za-z0-9_]+(?:[.\-/\\][A-Za-z0-9_]+)*")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
_WS_RE = re.compile(r"\s+")
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*[._][A-Za-z0-9_.]*|\w+[A-Z]\w*|\w+_\w+")
_FILE_RE = re.compile(r"[A-Za-z0-9_\-]+\.[A-Za-z0-9]{1,6}(?![A-Za-z0-9])")
_VERIFY_CUES = ("verified", "passes", "passed", "confirmed", "all green", "regression test",
                "验证", "实测", "通过", "确认", "复测", "回归")


def normalize_text(text: str) -> str:
    """折叠空白, 去首尾空白 (不改大小写, 不改标点)。"""
    return _WS_RE.sub(" ", str(text or "").replace("\u00a0", " ")).strip()


def norm_key(text: str) -> str:
    """关键事实匹配口径: 小写、去反引号、统一引号、折叠空白。"""
    s = str(text or "").lower().replace("`", "").replace("\u201c", '"').replace("\u201d", '"')
    return _WS_RE.sub(" ", s).strip()


def content_tokens(text: str) -> set[str]:
    """内容词集合: ASCII 词 / 标识符 (整体 + 拆分子段, ≥3 字符, 去停用词) + 中文 bigram。"""
    toks: set[str] = set()
    low = str(text or "").lower()
    for m in _WORD_RE.finditer(low):
        run = m.group(0)
        if len(run) >= 3 and run not in EN_STOPWORDS:
            toks.add(run)
        for seg in re.split(r"[._\-/\\]+", run):
            if len(seg) >= 3 and seg not in EN_STOPWORDS:
                toks.add(seg)
    for run in _CJK_RUN_RE.findall(text or ""):
        for i in range(len(run) - 1):
            bg = run[i:i + 2]
            if bg not in ZH_STOP:
                toks.add(bg)
    return toks


def token_list(text: str) -> list[str]:
    """保序词序列 (整体 run + 中文单字 bigram), 供 shingle 归因使用。"""
    out: list[str] = []
    low = str(text or "").lower()
    pos = 0
    runs = []
    for m in _WORD_RE.finditer(low):
        runs.append((m.start(), m.end(), m.group(0)))
    for run in _CJK_RUN_RE.finditer(text or ""):
        runs.append((run.start(), run.end(), run.group(0)))
    runs.sort()
    for _s, _e, tok in runs:
        if _CJK_RUN_RE.fullmatch(tok):
            out.extend(tok[i:i + 2] for i in range(len(tok) - 1))
        elif len(tok) >= 3 and tok not in EN_STOPWORDS:
            out.append(tok)
    return out


def shingles(text: str, n: int = 6) -> set[str]:
    """n-gram shingle 集合 (词序列滑窗), 用于"返回片段 → 来源消息"归因。"""
    toks = token_list(text)
    if len(toks) < n:
        return {" ".join(toks)} if toks else set()
    return {" ".join(toks[i:i + n]) for i in range(len(toks) - n + 1)}


def fingerprint(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def identifiers(text: str) -> set[str]:
    """看起来像标识符 / 路径 / 调用的词 (含 _ . 大写驼峰), 用于"同名不同模块"类结构检查。"""
    return {m.group(0) for m in _IDENT_RE.finditer(text or "") if len(m.group(0)) >= 4}


def file_like_tokens(text: str) -> set[str]:
    """看起来像文件名的词 (name.ext), 用于判断两段文本是否在谈不同模块。"""
    return {m.group(0) for m in _FILE_RE.finditer(text or "")}


def has_verification_cue(text: str) -> bool:
    low = str(text or "").lower()
    return any(cue in low for cue in _VERIFY_CUES)


def cjk_ratio(text: str) -> float:
    s = str(text or "")
    if not s:
        return 0.0
    letters = [c for c in s if c.isalnum()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if "\u4e00" <= c <= "\u9fff") / len(letters)


def word_count(text: str) -> int:
    s = str(text or "")
    cjk = sum(1 for c in s if "\u4e00" <= c <= "\u9fff")
    words = len([w for w in re.findall(r"[A-Za-z0-9_]+", s) if len(w) >= 2])
    return cjk + words
