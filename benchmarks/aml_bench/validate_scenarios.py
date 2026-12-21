"""场景语料校验器 — 任务 / 仓库文件的结构、标注质量、防泄漏与近重复检查 (纯标准库)。

用法:
  python benchmarks/aml_bench/validate_scenarios.py                    # 校验 scenarios/ 下全部仓库 + 汇总
  python benchmarks/aml_bench/validate_scenarios.py path/to/repo_dir   # 只校验一个仓库目录 (撰写者自检)
  python benchmarks/aml_bench/validate_scenarios.py --stats            # 额外输出场景 / 困难标签 / 语言分布

退出码: 0 = 无错误 (可有警告), 1 = 有错误。

困难标签不是"声明即成立": 每个标签都有可计算的结构条件 (见 check_* 函数), 声明了但不满足 → 报错。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from collections import Counter, defaultdict

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from textutil import (  # noqa: E402
    content_tokens,
    cjk_ratio,
    file_like_tokens,
    identifiers,
    has_verification_cue,
    jaccard,
    norm_key,
    normalize_text,
    word_count,
)

SCENARIOS = (
    "bug_fix", "feature_impl", "stack_trace_root_cause", "api_compat_change",
    "dependency_upgrade", "sqlite_migration", "concurrency_lock", "cache_invalidation",
    "file_path_encoding", "unit_test_regression", "cross_session_experience", "superseded_plan",
    "falsified_solution", "same_name_different_module", "similar_error_different_root_cause",
    "no_relevant_history",
)
TAGS = (
    "solution_in_later_message", "multiple_candidates_one_verified", "same_name_different_module",
    "stale_stronger_keyword_match", "multi_session_evidence", "tool_log_buried", "vocabulary_mismatch",
)
HARDNESS = ("soft", "hard", "stale")
DISTRACTOR_KINDS = (
    "unrelated_work", "same_subsystem_other_problem", "similar_symptom_other_root_cause",
    "same_api_other_module", "superseded_solution", "failed_solution", "tool_log_noise",
)
ROLES = ("user", "assistant", "tool", "system")
NO_GOLD_SCENARIO = "no_relevant_history"
REPO_ID_RE = __import__("re").compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
BANNED_QUERY_WORDS = ("benchmark", "gold", "annotation", "label", "task_id", "benchmark", "评测", "标注", "金标")

TOOL_LOG_MIN_CHARS = 1500     # tool_log_buried: 含金标的会话里 tool 输出至少这么多字符
TOOL_LOG_GOLD_MAX_FRAC = 0.25  # ...且金标文本不超过该会话总字符的 25%
VOCAB_MAX_OVERLAP = 0.20      # vocabulary_mismatch: 查询内容词出现在金标里的比例上限
NEAR_DUP_TASK = 0.50          # 任务间 (查询 + 金标) token Jaccard ≥ 此值 → 错误
NEAR_DUP_TASK_WARN = 0.32
NEAR_DUP_SESSION = 0.60       # 同仓库跨任务复用会话 → 错误
WORD_RANGE = (600, 7000)      # 单任务 (历史 + 干扰) 词数区间


# ================================================================ 读取

def iter_repos(root: Path) -> list[Path]:
    root = Path(root)
    if (root / "repo.json").is_file():
        return [root]
    # 兼容两种布局: <root>/<repo>/ 与 <root>/repos/<repo>/; 路径里任一段以下划线开头 (如 _examples) 不计入语料
    found = set()
    for pattern in ("*/repo.json", "*/*/repo.json"):
        for p in root.glob(pattern):
            if not any(part.startswith("_") for part in p.relative_to(root).parts[:-1]):
                found.add(p.parent)
    return sorted(found)


def load_repo(repo_dir: Path) -> tuple[dict, list[tuple[Path, dict]]]:
    repo = json.loads((repo_dir / "repo.json").read_text(encoding="utf-8"))
    tasks = []
    for p in sorted(repo_dir.glob("task_*.json")):
        tasks.append((p, json.loads(p.read_text(encoding="utf-8"))))
    return repo, tasks


def iter_messages(session: dict):
    for idx, m in enumerate(session.get("messages") or []):
        if isinstance(m, dict):
            yield idx, m


def session_text(session: dict) -> str:
    return "\n".join(str(m.get("content") or "") for _, m in iter_messages(session))


def all_sessions(task: dict) -> list[dict]:
    return [*(task.get("history") or []), *(task.get("distractors") or [])]


def gold_messages(task: dict) -> list[tuple[str, int, int, str]]:
    """[(evidence_id, history_session_idx, message_idx, content)] 按出现顺序。"""
    out = []
    for s_i, sess in enumerate(task.get("history") or []):
        if not isinstance(sess, dict):
            continue
        for m_i, m in iter_messages(sess):
            if m.get("evidence_id"):
                out.append((str(m["evidence_id"]), s_i, m_i, str(m.get("content") or "")))
    return out


def gold_text(task: dict) -> str:
    return "\n".join(g[3] for g in gold_messages(task))


def gold_sessions(task: dict) -> set[int]:
    return {g[1] for g in gold_messages(task)}


# ================================================================ 困难标签的结构条件

def check_solution_in_later_message(task: dict) -> tuple[bool, str]:
    """查询与更早的错误描述高度重合, 而真正的解决方案出现在后续消息里。"""
    q = content_tokens(task.get("query") or "")
    golds = gold_messages(task)
    if not golds or not q:
        return False, "无金标或查询无内容词"
    first = (golds[0][1], golds[0][2])
    earlier = [(s_i, m_i, str(m.get("content") or ""))
               for s_i, sess in enumerate(task.get("history") or []) if isinstance(sess, dict)
               for m_i, m in iter_messages(sess)
               if (s_i, m_i) < first and not m.get("evidence_id")]
    best = max((len(q & content_tokens(c)) for _, _, c in earlier), default=0)
    if best < 2:
        return False, f"金标之前的消息与查询最多只有 {best} 个共同内容词 (需 ≥ 2)"
    return True, ""


def check_multiple_candidates_one_verified(task: dict) -> tuple[bool, str]:
    """历史里有多个相似候选方案, 只有金标方案被最终验证。"""
    g = content_tokens(gold_text(task))
    golds = gold_messages(task)
    if not golds or not any(has_verification_cue(x[3]) for x in golds):
        return False, "金标消息需要包含验证性表述 (verified / passes / 验证 / 实测 / 通过 …)"
    alts = [d for d in task.get("distractors") or [] if isinstance(d, dict) and d.get("hardness") in ("hard", "stale")]
    best = max((len(g & content_tokens(session_text(d))) for d in alts), default=0)
    if best < 2:
        return False, f"需要一个与金标共享 ≥ 2 个内容词的 hard/stale 候选方案干扰会话 (当前最多 {best})"
    return True, ""


def check_same_name_different_module(task: dict) -> tuple[bool, str]:
    """同名标识符出现在不同模块 (文件) 中且语义不同。"""
    gt = gold_text(task)
    g_ids, g_files = identifiers(gt), file_like_tokens(gt)
    if not g_ids:
        return False, "金标文本里没有可识别的标识符"
    for d in task.get("distractors") or []:
        if not isinstance(d, dict):
            continue
        dt = session_text(d)
        shared = g_ids & identifiers(dt)
        d_files = file_like_tokens(dt)
        if shared and g_files and d_files and (g_files | d_files) - (g_files & d_files):
            if (g_files | d_files) >= {min(g_files), min(d_files)} and g_files != d_files:
                return True, ""
    return False, "需要某个干扰会话与金标使用同名标识符 (≥4 字符) 但谈论不同的文件 (name.ext)"


def check_stale_stronger_keyword_match(task: dict) -> tuple[bool, str]:
    """存在一个已被废弃的方案, 其与查询的关键词重合度高于金标。"""
    q = content_tokens(task.get("query") or "")
    g_hit = len(q & content_tokens(gold_text(task)))
    for d in task.get("distractors") or []:
        if isinstance(d, dict) and d.get("hardness") == "stale":
            hit = len(q & content_tokens(session_text(d)))
            if hit > g_hit:
                return True, ""
    return False, f"需要一个 stale 干扰会话与查询的内容词重合数 > 金标的重合数 ({g_hit})"


def check_multi_session_evidence(task: dict) -> tuple[bool, str]:
    n = len(gold_sessions(task))
    return (n >= 2), f"金标只分布在 {n} 个历史会话中 (需 ≥ 2)"


def check_tool_log_buried(task: dict) -> tuple[bool, str]:
    """含首条金标的会话被大量工具日志包裹, 关键证据只占很小篇幅。"""
    golds = gold_messages(task)
    if not golds:
        return False, "无金标"
    s_i = golds[0][1]
    sess = (task.get("history") or [])[s_i]
    tool_chars = sum(len(str(m.get("content") or "")) for _, m in iter_messages(sess) if m.get("role") == "tool")
    total = sum(len(str(m.get("content") or "")) for _, m in iter_messages(sess))
    gold_chars = sum(len(g[3]) for g in golds if g[1] == s_i)
    if tool_chars < TOOL_LOG_MIN_CHARS:
        return False, f"含金标的会话 tool 输出仅 {tool_chars} 字符 (需 ≥ {TOOL_LOG_MIN_CHARS})"
    if total and gold_chars > TOOL_LOG_GOLD_MAX_FRAC * total:
        return False, f"金标占该会话 {gold_chars / total:.0%} (需 ≤ {TOOL_LOG_GOLD_MAX_FRAC:.0%}); 请加长工具日志"
    return True, ""


def check_vocabulary_mismatch(task: dict) -> tuple[bool, str]:
    """查询与金标用词几乎不重合 (语义一致, 字面不同)。"""
    q = content_tokens(task.get("query") or "")
    if len(q) < 4:
        return False, "查询内容词太少"
    ratio = len(q & content_tokens(gold_text(task))) / len(q)
    return (ratio <= VOCAB_MAX_OVERLAP), f"查询内容词有 {ratio:.0%} 出现在金标里 (需 ≤ {VOCAB_MAX_OVERLAP:.0%})"


TAG_CHECKS = {
    "solution_in_later_message": check_solution_in_later_message,
    "multiple_candidates_one_verified": check_multiple_candidates_one_verified,
    "same_name_different_module": check_same_name_different_module,
    "stale_stronger_keyword_match": check_stale_stronger_keyword_match,
    "multi_session_evidence": check_multi_session_evidence,
    "tool_log_buried": check_tool_log_buried,
    "vocabulary_mismatch": check_vocabulary_mismatch,
}


# ================================================================ 单任务校验

def _fact_in(fact: str, text: str) -> bool:
    return norm_key(fact) in norm_key(text)


def validate_task(repo: dict, task: dict, plan_task: dict | None = None) -> tuple[list[str], list[str], dict]:
    errors: list[str] = []
    warnings: list[str] = []
    name = f"{repo.get('repo_id', '?')}/{task.get('task_slug', '?')}"

    def err(code, msg):
        errors.append(f"[{code}] {name}: {msg}")

    def warn(code, msg):
        warnings.append(f"[{code}] {name}: {msg}")

    # ---- 顶层字段 ----
    for key in ("task_slug", "scenario", "task_type", "difficulty", "difficulty_tags", "query",
                "history", "distractors", "gold_evidence", "expected_evidence", "annotation_rationale"):
        if key not in task:
            err("E001", f"缺少字段 {key}")
    if errors:
        return errors, warnings, {}
    if not REPO_ID_RE.match(str(task["task_slug"])) or len(str(task["task_slug"])) > 80:
        err("E001", "task_slug 必须是 kebab-case 且 ≤ 80 字符")
    if task["scenario"] not in SCENARIOS:
        err("E002", f"scenario 必须是 {SCENARIOS} 之一")
    if task["task_type"] not in ("bug_fix", "feature"):
        err("E002", "task_type 必须是 bug_fix 或 feature")
    if task["difficulty"] not in ("easy", "medium", "hard"):
        err("E002", "difficulty 必须是 easy / medium / hard")
    tags = task["difficulty_tags"]
    if not isinstance(tags, list) or any(t not in TAGS for t in tags):
        err("E002", f"difficulty_tags 必须是 {TAGS} 的子集")
        tags = [t for t in tags if t in TAGS] if isinstance(tags, list) else []
    if len(set(tags)) != len(tags):
        err("E002", "difficulty_tags 有重复")

    # ---- 查询 ----
    query = str(task["query"] or "").strip()
    q_low = query.lower()
    if not query or len(query) > 700:
        err("E006", "query 必须是 1~700 字符 (按编码智能体检索时的自然问法书写)")
    for word in BANNED_QUERY_WORDS:
        if word in q_low:
            err("E006", f"query 不得出现评测字眼: {word!r}")
    for ident in (repo.get("repo_id"), task["task_slug"]):
        if ident and str(ident) in query:
            err("E006", "query 不得出现仓库 / 任务标识符")
    if not isinstance(task["expected_evidence"], str) or len(task["expected_evidence"]) < 30:
        err("E001", "expected_evidence 需用 ≥ 30 字符说明正确的检索必须返回什么")
    if not isinstance(task["annotation_rationale"], str) or len(task["annotation_rationale"]) < 30:
        err("E001", "annotation_rationale 需说明标注依据 (≥ 30 字符)")

    # ---- 历史会话 ----
    history = task["history"]
    if not isinstance(history, list) or not history:
        err("E003", "history 必须是非空数组")
        return errors, warnings, {}
    seen_ids = set()
    session_ids = set()
    words = 0
    char_total = 0
    for kind, sessions in (("history", history), ("distractors", task["distractors"] or [])):
        for s in sessions if isinstance(sessions, list) else []:
            if not isinstance(s, dict):
                err("E003", f"{kind} 里的会话必须是对象")
                continue
            sid = str(s.get("session_id") or "")
            if not sid or sid in seen_ids:
                err("E003", f"session_id 缺失或重复: {sid!r}")
            seen_ids.add(sid)
            session_ids.add(sid)
            msgs = s.get("messages")
            if not isinstance(msgs, list) or len(msgs) < 2:
                err("E003", f"会话 {sid} 至少需要 2 条消息")
                continue
            if sid in query:
                err("E006", f"query 不得出现会话标识符 {sid}")
            for m_i, m in iter_messages(s):
                role, content = m.get("role"), m.get("content")
                if role not in ROLES:
                    err("E003", f"会话 {sid} 第 {m_i} 条消息 role 必须是 {ROLES} 之一")
                if not isinstance(content, str) or not content.strip():
                    err("E003", f"会话 {sid} 第 {m_i} 条消息 content 必须是非空字符串")
                    continue
                words += word_count(content)
                char_total += len(content)
                if role == "tool" and len(content) < 80:
                    warn("W001", f"会话 {sid} 第 {m_i} 条 tool 输出偏短 ({len(content)} 字符), 应像真实工具回显")
                if m.get("evidence_id") and kind == "distractors":
                    err("E004", f"干扰会话 {sid} 的消息不得标记 evidence_id")
    if not (WORD_RANGE[0] <= words <= WORD_RANGE[1]):
        err("E003", f"任务总词数 {words} 超出 {WORD_RANGE} 区间")
    if task["scenario"] == NO_GOLD_SCENARIO and len(history) > 3:
        err("E003", "no_relevant_history 任务的历史会话不超过 3 个")

    # ---- 语言一致性 ----
    lang = repo.get("language")
    if lang in ("en", "zh"):
        corpus_text = "\n".join(session_text(s) for s in all_sessions(task) if isinstance(s, dict)) + "\n" + query
        ratio = cjk_ratio(corpus_text)
        if lang == "zh" and ratio < 0.45:
            err("E010", f"中文仓库的任务中文占比仅 {ratio:.0%} (需 ≥ 45%)")
        if lang == "en" and ratio > 0.05:
            err("E010", f"英文仓库的任务出现了中文 (占比 {ratio:.0%})")

    # ---- 时间顺序 ----
    stamps = [(s.get("started_ts"), i) for i, s in enumerate(history) if isinstance(s, dict)]
    given = [s for s, _ in stamps if isinstance(s, int)]
    if len(given) >= 2 and given != sorted(given):
        err("E011", "history 会话的 started_ts 必须按时间升序排列")
    for s in all_sessions(task):
        if isinstance(s, dict) and s.get("started_ts") is not None and not isinstance(s["started_ts"], int):
            err("E011", "started_ts 必须是 Unix 毫秒整数")

    # ---- 金标 ----
    golds = gold_messages(task)
    evid_ids = {g[0] for g in golds}
    gold_spec = task["gold_evidence"]
    if not isinstance(gold_spec, list):
        err("E004", "gold_evidence 必须是数组")
        gold_spec = []
    is_no_gold = task["scenario"] == NO_GOLD_SCENARIO
    if is_no_gold and (gold_spec or golds):
        err("E009", "no_relevant_history 任务不得有金标 (gold_evidence 为空且消息不带 evidence_id)")
    if not is_no_gold and not gold_spec:
        err("E004", "必须有 gold_evidence 标注")
    spec_ids = set()
    facts: list[str] = []
    for e in gold_spec:
        if not isinstance(e, dict) or not e.get("evidence_id"):
            err("E004", "每条 gold_evidence 需要 evidence_id")
            continue
        eid = str(e["evidence_id"])
        spec_ids.add(eid)
        if eid not in evid_ids:
            err("E004", f"evidence_id {eid} 没有标记到任何历史消息上")
            continue
        text = "\n".join(g[3] for g in golds if g[0] == eid)
        kf = e.get("key_facts")
        if not isinstance(kf, list) or not (1 <= len(kf) <= 4):
            err("E004", f"evidence {eid} 的 key_facts 需要 1~4 条")
            continue
        for f in kf:
            if not isinstance(f, str) or len(norm_key(f)) < 4:
                err("E004", f"evidence {eid} 的 key_fact 过短: {f!r}")
                continue
            if len(norm_key(f)) <= 5:
                warn("W003", f"evidence {eid} 的 key_fact 很短, 可能在别的消息里偶然出现: {f!r}")
            if not _fact_in(f, text):
                err("E004", f"evidence {eid} 的 key_fact 必须是金标消息的原文子串: {f!r}")
            else:
                facts.append(f)
        if not isinstance(e.get("why"), str) or len(e["why"]) < 10:
            err("E004", f"evidence {eid} 需要 why (标注依据)")
    for eid in sorted(evid_ids - spec_ids):
        err("E004", f"消息上标记的 evidence_id {eid} 没有对应的 gold_evidence 说明")
    if golds:
        if len(golds) > 6:
            warn("W004", f"金标消息有 {len(golds)} 条, 偏多 — 关键证据应聚焦")
        longest = max(len(g[3]) for g in golds)
        if longest > 2500:
            warn("W002", f"最长金标消息 {longest} 字符 — 检索引擎通常只索引长文本的头部, 建议把关键事实放在前 1500 字符")

    # ---- 干扰会话 ----
    distractors = task["distractors"]
    if not isinstance(distractors, list) or not (2 <= len(distractors) <= 4):
        err("E007", "distractors 需要 2~4 个会话")
        distractors = distractors if isinstance(distractors, list) else []
    hardness = Counter(d.get("hardness") for d in distractors if isinstance(d, dict))
    for d in distractors:
        if not isinstance(d, dict):
            continue
        if d.get("hardness") not in HARDNESS:
            err("E007", f"干扰会话 {d.get('session_id')} 的 hardness 必须是 {HARDNESS} 之一")
        if d.get("kind") not in DISTRACTOR_KINDS:
            err("E007", f"干扰会话 {d.get('session_id')} 的 kind 必须是 {DISTRACTOR_KINDS} 之一")
        if not isinstance(d.get("why"), str) or len(d["why"]) < 20:
            err("E007", f"干扰会话 {d.get('session_id')} 需要 why (≥ 20 字符: 为什么不是有效答案 / 为何有迷惑性)")
    if hardness["soft"] != 1:
        err("E007", f"必须恰好有 1 个 soft 干扰会话 (同仓库无关工作), 当前 {hardness['soft']}")
    if hardness["hard"] + hardness["stale"] < 1:
        err("E007", "至少需要 1 个 hard 或 stale 干扰会话")
    if task["scenario"] in ("superseded_plan", "falsified_solution") and hardness["stale"] < 1:
        err("E009", f"{task['scenario']} 任务必须包含 1 个 stale 干扰会话 (已废弃 / 已证伪方案)")
    if is_no_gold and hardness["hard"] < 1:
        err("E009", "no_relevant_history 任务必须包含 1 个 hard 干扰会话 (貌似相关却不能回答查询)")
    gold_ts = [s.get("started_ts") for i, s in enumerate(history)
               if isinstance(s, dict) and i in gold_sessions(task) and isinstance(s.get("started_ts"), int)]
    for d in distractors:
        if isinstance(d, dict) and d.get("hardness") == "stale":
            if isinstance(d.get("started_ts"), int) and gold_ts and d["started_ts"] >= max(gold_ts):
                err("E011", f"stale 干扰会话 {d.get('session_id')} 的 started_ts 必须早于金标所在会话")
            if not has_deprecation_cue(session_text(d)):
                warn("W005", f"stale 干扰会话 {d.get('session_id')} 里最好出现明确的废弃 / 失败表述, 便于区分阶段")

    # ---- 防泄漏: delta 事实 ----
    distractor_text = "\n".join(session_text(d) for d in distractors if isinstance(d, dict))
    delta = [f for f in facts if not _fact_in(f, query) and not _fact_in(f, distractor_text)]
    if not is_no_gold and facts and not delta:
        err("E005", "所有 key_facts 都出现在 query 或干扰会话里 — 至少 1 条 key_fact 必须只存在于金标 (delta 事实)")
    for f in facts:
        if _fact_in(f, query):
            warn("W006", f"key_fact 出现在 query 里, 不具备区分度: {f!r}")
    for d in distractors:
        if not isinstance(d, dict):
            continue
        for s_i, m in iter_messages(d):
            c = str(m.get("content") or "")
            if any(_fact_in(f, c) for f in delta):
                err("E005", f"干扰会话 {d.get('session_id')} 第 {s_i} 条消息包含金标独有的 delta 事实")
    for ident in session_ids:
        for s in all_sessions(task):
            if isinstance(s, dict) and s.get("session_id") and str(s["session_id"]) in session_text(s):
                err("E006", f"会话 {s['session_id']} 的正文里不得出现会话标识符本身")

    # ---- misleading_evidence (仅 no_relevant_history 必需) ----
    misleading = task.get("misleading_evidence") or []
    by_id = {str(s.get("session_id")): s for s in all_sessions(task) if isinstance(s, dict)}
    for m in misleading:
        if not isinstance(m, dict) or not m.get("why"):
            err("E009", "misleading_evidence 条目需要 why")
            continue
        sid = str(m.get("session_id") or "")
        sess = by_id.get(sid)
        if sess is None:
            err("E009", f"misleading_evidence 引用了不存在的会话 {sid!r}")
            continue
        for mi in m.get("message_indexes") or []:
            if not isinstance(mi, int) or not (0 <= mi < len(sess.get("messages") or [])):
                err("E009", f"misleading_evidence 的 message_indexes 越界: {sid}#{mi}")
    if is_no_gold and not misleading:
        err("E009", "no_relevant_history 任务需要 misleading_evidence: 指出哪些干扰消息若被返回会造成误导")

    # ---- 困难标签结构校验 ----
    for tag in tags:
        ok, why = TAG_CHECKS[tag](task)
        if not ok:
            err("E008", f"声明了 difficulty_tag {tag!r} 但结构条件不满足: {why}")
    if plan_task:
        if plan_task.get("scenario") and plan_task["scenario"] != task["scenario"]:
            err("E013", f"计划要求 scenario={plan_task['scenario']}, 实际为 {task['scenario']}")
        missing = [t for t in plan_task.get("required_tags", []) if t not in tags]
        if missing:
            err("E013", f"计划要求的困难标签未声明: {missing}")

    stats = {"words": words, "chars": char_total, "gold": len(golds), "evidences": len(gold_spec),
             "sessions": len(all_sessions(task)), "tags": list(tags), "scenario": task["scenario"],
             "delta_facts": len(delta), "hardness": dict(hardness)}
    return errors, warnings, stats


def has_deprecation_cue(text: str) -> bool:
    low = norm_key(text)
    cues = ("deprecated", "obsolete", "no longer", "replaced by", "superseded", "did not work", "doesn't work",
            "failed", "reverted", "abandoned", "废弃", "弃用", "不再", "推翻", "作废", "行不通", "无效", "失败",
            "回滚", "证伪", "改用", "换成", "替换为")
    return any(c in low for c in cues)


# ================================================================ 仓库级 / 全局校验

def validate_repo(repo: dict, tasks: list[tuple[Path, dict]], plan_repo: dict | None = None,
                  min_tasks: int = 5) -> tuple[list[str], list[str], list[dict]]:
    errors: list[str] = []
    warnings: list[str] = []
    rid = repo.get("repo_id")
    for key in ("repo_id", "language", "domain", "stack", "layout", "conventions"):
        if key not in repo:
            errors.append(f"[E000] {rid or '?'}: repo.json 缺少字段 {key}")
    if not rid or not REPO_ID_RE.match(str(rid)):
        errors.append(f"[E000] repo_id 必须是 kebab-case: {rid!r}")
    if repo.get("language") not in ("en", "zh"):
        errors.append(f"[E000] {rid}: language 必须是 en 或 zh")
    if not isinstance(repo.get("stack"), list) or len(repo["stack"]) < 2:
        errors.append(f"[E000] {rid}: stack 至少列 2 项技术")
    if not isinstance(repo.get("layout"), dict) or len(repo["layout"]) < 4:
        errors.append(f"[E000] {rid}: layout 至少列 4 个模块路径")
    if not isinstance(repo.get("conventions"), str) or len(repo["conventions"]) < 40:
        errors.append(f"[E000] {rid}: conventions 需 ≥ 40 字符")
    if len(tasks) < min_tasks:
        errors.append(f"[E000] {rid}: 任务数 {len(tasks)} < {min_tasks}")
    plan_by_scn = {t.get("scenario"): t for t in (plan_repo or {}).get("tasks", [])} if plan_repo else {}
    all_stats = []
    seen_slugs = set()
    for path, task in tasks:
        if not isinstance(task, dict):
            errors.append(f"[E001] {path.name}: 任务文件顶层必须是 JSON 对象")
            continue
        slug = task.get("task_slug")
        if slug in seen_slugs:
            errors.append(f"[E014] {rid}: task_slug 重复: {slug}")
        seen_slugs.add(slug)
        if slug and path.stem.split("_", 2)[-1] != slug:
            warnings.append(f"[W007] {path.name}: 文件名末段与 task_slug 不一致 (建议 task_0N_<slug>.json)")
        plan_task = plan_by_scn.get(task.get("scenario")) if isinstance(task.get("scenario"), str) else None
        e, w, st = validate_task(repo, task, plan_task)
        errors.extend(e)
        warnings.extend(w)
        if st:
            all_stats.append(st)

    # ---- 跨任务 (同仓库): 金标 key_fact 不得出现在其它任务的任何会话里 ----
    for path_a, task_a in tasks:
        if not isinstance(task_a, dict):
            continue
        for e in task_a.get("gold_evidence") or []:
            for f in (e or {}).get("key_facts") or []:
                for path_b, task_b in tasks:
                    if task_b is task_a or not isinstance(task_b, dict):
                        continue
                    for s in all_sessions(task_b):
                        if isinstance(s, dict) and _fact_in(f, session_text(s)):
                            errors.append(f"[E012] {rid}: 任务 {task_a.get('task_slug')} 的 key_fact {f!r} "
                                          f"出现在任务 {task_b.get('task_slug')} 的会话 {s.get('session_id')} 里 (会被借作背景历史)")
    # ---- 跨任务 (同仓库): 不得复用 / 近重复会话 ----
    sess_tokens = [(path.name, s.get("session_id"), content_tokens(session_text(s)))
                   for path, task in tasks if isinstance(task, dict)
                   for s in all_sessions(task) if isinstance(s, dict)]
    for i in range(len(sess_tokens)):
        for j in range(i + 1, len(sess_tokens)):
            a, b = sess_tokens[i], sess_tokens[j]
            if a[0] == b[0]:
                continue
            sim = jaccard(a[2], b[2])
            if sim >= NEAR_DUP_SESSION:
                errors.append(f"[E013] {rid}: 任务 {a[0]} 会话 {a[1]} 与任务 {b[0]} 会话 {b[1]} 近重复 (Jaccard {sim:.2f})")
    return errors, warnings, all_stats


def task_signature(task: dict) -> set[str]:
    return content_tokens(f"{task.get('query') or ''}\n{gold_text(task)}")


def validate_corpus(repos: list[tuple[Path, dict, list[tuple[Path, dict]]]]) -> tuple[list[str], list[str], dict]:
    errors: list[str] = []
    warnings: list[str] = []
    seen_repos = Counter()
    seen_keys = Counter()
    signatures = []
    for _path, repo, tasks in repos:
        rid = repo.get("repo_id")
        seen_repos[rid] += 1
        for p, task in tasks:
            if isinstance(task, dict):
                seen_keys[(rid, task.get("task_slug"))] += 1
                signatures.append((rid, task.get("task_slug"), p.name, task_signature(task)))
    for rid, n in seen_repos.items():
        if n > 1:
            errors.append(f"[E014] repo_id 重复: {rid} ×{n}")
    for key, n in seen_keys.items():
        if n > 1:
            errors.append(f"[E014] 仓库内 task_slug 重复: {key}")
    for i in range(len(signatures)):
        for j in range(i + 1, len(signatures)):
            a, b = signatures[i], signatures[j]
            sim = jaccard(a[3], b[3])
            if sim >= NEAR_DUP_TASK:
                errors.append(f"[E015] 任务近重复 (Jaccard {sim:.2f}): {a[0]}/{a[1]} ↔ {b[0]}/{b[1]}")
            elif sim >= NEAR_DUP_TASK_WARN:
                warnings.append(f"[W008] 任务相似度偏高 (Jaccard {sim:.2f}): {a[0]}/{a[1]} ↔ {b[0]}/{b[1]}")
    stats = {
        "repos": len({r.get('repo_id') for _p, r, _t in repos}),
        "tasks": sum(len(t) for _p, _r, t in repos),
        "by_scenario": dict(Counter(task.get("scenario") for _p, _r, ts in repos for _f, task in ts)),
        "by_tag": dict(Counter(tag for _p, _r, ts in repos for _f, task in ts for tag in task.get("difficulty_tags", []))),
        "by_language": dict(Counter(r.get("language") for _p, r, _t in repos for _f, _task in _t)),
        "by_difficulty": dict(Counter(task.get("difficulty") for _p, _r, ts in repos for _f, task in ts)),
        "by_task_type": dict(Counter(task.get("task_type") for _p, _r, ts in repos for _f, task in ts)),
    }
    return errors, warnings, stats


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="AML 代理评测场景语料校验器")
    ap.add_argument("paths", nargs="*", help="仓库目录 (缺省: scenarios/ 下全部仓库)")
    ap.add_argument("--stats", action="store_true", help="输出场景 / 困难标签 / 语言分布")
    ap.add_argument("--plan", default=str(HERE / "scenarios" / "plan.json"), help="任务分配计划 (可选)")
    ap.add_argument("--min-tasks", type=int, default=5, help="每个仓库的最少任务数 (校验示例目录时可设 1)")
    args = ap.parse_args(argv)
    plan = {}
    plan_path = Path(args.plan)
    if plan_path.is_file():
        plan = {r["repo_id"]: r for r in json.loads(plan_path.read_text(encoding="utf-8"))["repos"]}
    roots = [Path(p) for p in args.paths] or [HERE / "scenarios"]
    repos = []
    load_errors = []
    for root in roots:
        for repo_dir in iter_repos(root):
            try:
                repo, tasks = load_repo(repo_dir)
            except (ValueError, OSError) as e:
                load_errors.append(f"[E000] {repo_dir}: 无法读取 — {e}")
                continue
            repos.append((repo_dir, repo, tasks))
    errors, warnings = list(load_errors), []
    for repo_dir, repo, tasks in repos:
        e, w, _st = validate_repo(repo, tasks, plan.get(repo.get("repo_id")), min_tasks=args.min_tasks)
        errors.extend(e)
        warnings.extend(w)
    ge, gw, stats = validate_corpus(repos)
    errors.extend(ge)
    warnings.extend(gw)
    for line in errors:
        print("ERROR  " + line)
    for line in warnings:
        print("WARN   " + line)
    if args.stats and repos:
        print(json.dumps(stats, ensure_ascii=False, indent=1))
    print(f"\n{len(repos)} 个仓库, {stats['tasks']} 个任务: {len(errors)} 错误, {len(warnings)} 警告")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
