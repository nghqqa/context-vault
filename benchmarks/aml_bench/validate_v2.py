"""Benchmark V2 (高难度工程记忆) 场景校验器 — 在 V1 校验器之上增加「困难族」结构条件与来源说明。

V2 的任务沿用 V1 的文件格式与全部结构 / 泄漏规则 (validate_scenarios.validate_task), 另外要求:
  - family: 15 个困难族之一 (见 FAMILIES)。**声明了就必须成立** — 每族有可计算的结构条件 (FAMILY_CHECKS);
  - source: ≥ 30 字符, 说明这个任务镜像的是哪一类真实工程情形、为什么难检索 (人工可检查的来源说明);
  - no_answer_type (仅 no_relevant_history 族必填): none | similar_error_no_fix | only_stale_or_failed。
V2 自己按仓库划分 dev / holdout (种子决定), 与 V1 的划分互不影响。

    python benchmarks/aml_bench/validate_v2.py [目录]           # 缺省校验 scenarios_v2 下全部仓库
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from textutil import (  # noqa: E402
    cjk_ratio,
    content_tokens,
    file_like_tokens,
    has_verification_cue,
    identifiers,
    norm_key,
)
import validate_scenarios as V  # noqa: E402

SCENARIOS_V2 = HERE / "scenarios_v2"

# 困难族: (id, 中文说明)。每族至少 2 个任务; 每个任务只属于一族。
FAMILIES = {
    "lexical_gap": "查询与根因几乎没有词面重合 (业务语言提问, 实现术语作答)",
    "same_error_different_module": "相同异常来自不同模块",
    "api_behavior_flip": "同一 API 在不同版本行为相反",
    "long_failure_chain": "连续多次失败尝试之后才得到正确方案",
    "stale_outscores_fresh": "旧方案拥有更高的词法相似度",
    "fix_buried_in_tool_output": "关键修复隐藏在长工具输出 (diff / 日志) 的后部",
    "three_session_conclusion": "一条工程结论依赖三个以上历史会话",
    "diff_only": "只有代码 Diff, 没有自然语言结论",
    "stack_trace_only": "只有错误堆栈, 没有明确的问题描述",
    "rename_refactor_move": "文件重命名 / 函数重构 / 模块迁移之后旧名失效",
    "sibling_bugs_same_repo": "同一仓库的多个相似 Bug",
    "upgrade_breaks_old_fix": "依赖升级导致历史方案失效",
    "cross_language_query": "中文查询对应英文工程历史, 或反之",
    "complementary_multi_evidence": "单次查询需要多个互补证据, 任何单条证据都不够",
    "no_verifiable_evidence": "没有任何可验证的相关证据 (按 no_answer_type 再分三类)",
}
NO_ANSWER_TYPES = ("none", "similar_error_no_fix", "only_stale_or_failed")

_EXC_RE = re.compile(r"\b[A-Z][A-Za-z]+(?:Error|Exception)\b|\bE[A-Z]{3,}\b|\bERR_[A-Z_]+\b")
_VERSION_RE = re.compile(r"\bv?\d+\.\d+(?:\.\d+)?\b")
_RENAME_CUES = ("renamed to", "rename", "moved to", "migrated to", "replaced the old", "now lives in",
                "改名", "重命名", "迁移到", "搬到", "更名为", "改名为")
_UPGRADE_CUES = ("upgrade", "upgraded", "bump", "bumped", "after upgrading", "升级", "升到", "升级到", "升级之后")
_FAIL_CUES = ("didn't work", "did not work", "doesn't work", "does not work", "still fails", "still failing",
              "still times out", "still timed out", "no effect", "same error", "not the cause", "gave up",
              "行不通", "没用", "不起作用", "仍然失败", "还是失败", "还是超时", "没有解决", "无效", "放弃")
_UNRESOLVED_CUES = ("unresolved", "no fix yet", "not fixed", "workaround", "open issue", "still open", "no root cause",
                    "haven't found", "hasn't found", "未解决", "尚未解决", "暂未", "没有修复", "还没找到", "待查")


def _low(text: str) -> str:
    return norm_key(text)


def _exc_tokens(text: str) -> set:
    return set(_EXC_RE.findall(text or ""))


def _gold(task: dict) -> list:
    return V.gold_messages(task)


def _gold_text(task: dict) -> str:
    return V.gold_text(task)


def _distractors(task: dict, hardness=None) -> list:
    return [d for d in task.get("distractors") or [] if isinstance(d, dict)
            and (hardness is None or d.get("hardness") in hardness)]


def _fact_pos(fact: str, text: str) -> int:
    return _low(text).find(_low(fact))


# ================================================================ 各族的结构条件

def fam_lexical_gap(task: dict) -> tuple:
    ok, why = V.check_vocabulary_mismatch(task)
    return ok, why or "查询内容词与金标重合 ≤ 20%"


def fam_same_error_different_module(task: dict) -> tuple:
    q_exc, g_exc = _exc_tokens(task["query"]), _exc_tokens(_gold_text(task))
    shared = q_exc & g_exc
    if not shared:
        return False, "查询与金标需要含有同一个异常 / 错误码 (如 TimeoutError、ECONNRESET)"
    files_gold = file_like_tokens(_gold_text(task))
    for d in _distractors(task, ("hard", "stale")):
        text = V.session_text(d)
        d_files = file_like_tokens(text)
        if (shared & _exc_tokens(text)) and len(files_gold - d_files) >= 1 and (d_files - files_gold):
            return True, ""
    return False, "需要一个 hard / stale 干扰会话: 抛出同样的异常, 但落在不同的文件 / 模块上"


def fam_api_behavior_flip(task: dict) -> tuple:
    idents = identifiers(task["query"]) | identifiers(_gold_text(task))
    versions_gold = set(_VERSION_RE.findall(_gold_text(task)))
    if not versions_gold:
        return False, "金标需要写明 API 的版本号 (如 2.4、v3.1)"
    for d in _distractors(task, ("hard", "stale")):
        text = V.session_text(d)
        shared = idents & identifiers(text)
        if shared and (set(_VERSION_RE.findall(text)) - versions_gold):
            return True, ""
    return False, "需要一个干扰会话: 同一个 API 标识符、另一个版本号 (行为相反的旧 / 新版本)"


def fam_long_failure_chain(task: dict) -> tuple:
    golds = _gold(task)
    if not golds:
        return False, "无金标"
    first = (golds[0][1], golds[0][2])
    fails = 0
    for s_i, sess in enumerate(task["history"]):
        for m_i, m in V.iter_messages(sess):
            if (s_i, m_i) < first and not m.get("evidence_id"):
                low = _low(str(m.get("content") or ""))
                if any(c in low for c in _FAIL_CUES):
                    fails += 1
    return (fails >= 3), f"金标之前含失败表述的消息只有 {fails} 条 (需 ≥ 3: 连续多次失败尝试)"


def fam_stale_outscores_fresh(task: dict) -> tuple:
    return V.check_stale_stronger_keyword_match(task)


def fam_fix_buried_in_tool_output(task: dict) -> tuple:
    for eid, _s, _m, content in _gold(task):
        if content and task["history"][_s]["messages"][_m].get("role") == "tool" and len(content) >= 2000:
            facts = [f for e in task["gold_evidence"] if e["evidence_id"] == eid for f in e["key_facts"]]
            if facts and all(_fact_pos(f, content) > 1200 for f in facts):
                return True, ""
            if facts:
                return False, "该证据的全部 key_fact 需要位于 tool 消息 1200 字符之后 (索引默认只覆盖前 500 字符)"
    return False, "需要一个 ≥ 2000 字符的 tool 角色金标消息, 且其 key_fact 都在后部"


def fam_three_session_conclusion(task: dict) -> tuple:
    by_group: dict = {}
    for eid, s_i, _m, _c in _gold(task):
        by_group.setdefault(eid, set()).add(s_i)
    if len(by_group) < 3:
        return False, f"证据组只有 {len(by_group)} 个 (需 ≥ 3, 且分布在不同的历史会话)"
    if any(len(s) != 1 for s in by_group.values()) or len({next(iter(s)) for s in by_group.values()}) != len(by_group):
        return False, "每个证据组需要落在互不相同的历史会话里"
    return True, ""


def fam_diff_only(task: dict) -> tuple:
    golds = _gold(task)
    if not golds:
        return False, "无金标"
    for eid, s_i, m_i, content in golds:
        msg = task["history"][s_i]["messages"][m_i]
        if msg.get("role") != "tool" or "@@" not in content or not ("+++" in content or "---" in content or "-" in content):
            return False, "金标需要是含 unified diff 的 tool 消息 (@@ 块头与 +/- 行)"
    gold_sessions = {g[1] for g in golds}
    for s_i in gold_sessions:
        for _i, m in V.iter_messages(task["history"][s_i]):
            if m.get("role") == "assistant" and not m.get("evidence_id"):
                low = _low(str(m.get("content") or ""))
                if any(c in low for c in ("root cause", "the fix", "fixed by", "we should", "决定", "结论", "根因", "修复", "方案")):
                    return False, "金标所在会话里的 assistant 消息不得给出结论 (只有 diff, 没有自然语言结论)"
    return True, ""


def fam_stack_trace_only(task: dict) -> tuple:
    if not (_exc_tokens(task["query"]) or "traceback" in _low(task["query"]) or "error" in _low(task["query"])):
        return False, "查询需要直接引用报错 (异常名 / Traceback / Error 行)"
    gold_sessions = V.gold_sessions(task)
    q_words = {t for t in content_tokens(task["query"]) if not _EXC_RE.fullmatch(t)}
    for s_i in gold_sessions:
        for _i, m in V.iter_messages(task["history"][s_i]):
            if m.get("role") == "user" and not m.get("evidence_id"):
                overlap = q_words & content_tokens(str(m.get("content") or ""))
                if len(overlap) >= 2 and not (_exc_tokens(str(m.get("content") or ""))):
                    return False, "金标会话里的用户消息不得用自然语言复述查询 (只有堆栈, 没有问题描述)"
    if all(task["history"][s]["messages"][m].get("role") == "user" for _e, s, m, _c in _gold(task)):
        return False, "金标不应只是用户消息"
    return True, ""


def fam_rename_refactor_move(task: dict) -> tuple:
    gold = _gold_text(task)
    if not any(c in _low(gold) for c in _RENAME_CUES):
        return False, "金标需要出现重命名 / 迁移表述 (renamed to / moved to / 迁移到 …)"
    old = identifiers(task["query"]) & identifiers(gold)
    if not old:
        return False, "查询里的旧标识符需要出现在金标里 (查询只用旧名)"
    if len(file_like_tokens(gold)) < 2 and len(identifiers(gold) - old) < 1:
        return False, "金标需要同时出现旧名与新名 (或新旧两个文件名)"
    return True, ""


def fam_sibling_bugs_same_repo(task: dict) -> tuple:
    q = content_tokens(task["query"])
    near = [d for d in _distractors(task, ("hard", "stale")) if len(q & content_tokens(V.session_text(d))) >= 3]
    return (len(near) >= 2), f"与查询共享 ≥ 3 个内容词的 hard / stale 干扰会话只有 {len(near)} 个 (需 ≥ 2)"


def fam_upgrade_breaks_old_fix(task: dict) -> tuple:
    gold = _low(_gold_text(task))
    if not set(_VERSION_RE.findall(_gold_text(task))):
        return False, "金标需要写明依赖版本号"
    if not any(c in gold for c in _UPGRADE_CUES):
        return False, "金标需要出现升级表述 (upgrade / 升级 …)"
    stale = _distractors(task, ("stale",))
    if not stale:
        return False, "需要一个 stale 干扰会话 (升级前有效的旧方案)"
    return True, ""


def fam_cross_language_query(task: dict) -> tuple:
    q_zh, h_zh = cjk_ratio(task["query"]), cjk_ratio("\n".join(V.session_text(s) for s in V.all_sessions(task)))
    return ((q_zh >= 0.45) != (h_zh >= 0.45)), f"查询中文占比 {q_zh:.0%} 与历史 {h_zh:.0%} 需要一中一英"


def fam_complementary_multi_evidence(task: dict) -> tuple:
    groups = task.get("gold_evidence") or []
    if len(groups) < 3:
        return False, f"证据组只有 {len(groups)} 个 (需 ≥ 3)"
    q = content_tokens(task["query"])
    if len(q) < 6:
        return False, "查询内容词太少, 谈不上互补"
    text = {e["evidence_id"]: "\n".join(g[3] for g in _gold(task) if g[0] == e["evidence_id"]) for e in groups}
    cover = {eid: len(q & content_tokens(t)) / len(q) for eid, t in text.items()}
    union = set().union(*(content_tokens(t) for t in text.values()))
    if max(cover.values()) >= 0.6:
        return False, f"存在单独一组证据就覆盖了查询 {max(cover.values()):.0%} 的内容词 (需每组 < 60%)"
    if len(q & union) < 0.8 * len(q):
        return False, "全部证据合起来需要覆盖查询 ≥ 80% 的内容词"
    return True, ""


def fam_no_verifiable_evidence(task: dict) -> tuple:
    kind = task.get("no_answer_type")
    if kind not in NO_ANSWER_TYPES:
        return False, f"no_answer_type 必须是 {NO_ANSWER_TYPES} 之一"
    q = content_tokens(task["query"])
    if kind == "none":
        hits = [s for s in V.all_sessions(task) if len(q & content_tokens(V.session_text(s))) >= 2]
        if hits:
            return False, "真实无相关历史: 任何会话与查询最多只有 1 个共同内容词"
        return True, ""
    if kind == "similar_error_no_fix":
        q_exc = _exc_tokens(task["query"])
        ok = False
        for d in _distractors(task, ("hard", "stale")):
            text = V.session_text(d)
            if (q_exc and (q_exc & _exc_tokens(text)) or len(q & content_tokens(text)) >= 3) \
                    and any(c in _low(text) for c in _UNRESOLVED_CUES) and not has_verification_cue(text):
                ok = True
        return ok, "需要一个 hard / stale 干扰会话: 同样的报错 / 高度相似, 但以「未解决 / 无修复」收尾且没有验证表述"
    # only_stale_or_failed
    matched = [d for d in _distractors(task, ("stale",)) if len(q & content_tokens(V.session_text(d))) >= 3]
    if not matched:
        return False, "需要 stale 干扰会话 (已废弃 / 已证伪方案) 与查询共享 ≥ 3 个内容词"
    for s in task["history"]:
        if has_verification_cue(V.session_text(s)):
            return False, "history 里不得出现带验证表述的有效方案"
    return True, ""


FAMILY_CHECKS = {
    "lexical_gap": fam_lexical_gap,
    "same_error_different_module": fam_same_error_different_module,
    "api_behavior_flip": fam_api_behavior_flip,
    "long_failure_chain": fam_long_failure_chain,
    "stale_outscores_fresh": fam_stale_outscores_fresh,
    "fix_buried_in_tool_output": fam_fix_buried_in_tool_output,
    "three_session_conclusion": fam_three_session_conclusion,
    "diff_only": fam_diff_only,
    "stack_trace_only": fam_stack_trace_only,
    "rename_refactor_move": fam_rename_refactor_move,
    "sibling_bugs_same_repo": fam_sibling_bugs_same_repo,
    "upgrade_breaks_old_fix": fam_upgrade_breaks_old_fix,
    "cross_language_query": fam_cross_language_query,
    "complementary_multi_evidence": fam_complementary_multi_evidence,
    "no_verifiable_evidence": fam_no_verifiable_evidence,
}


# ================================================================ 入口

def validate_v2_task(repo: dict, task: dict) -> tuple:
    """V1 全部规则 + V2 的 family / source / no_answer_type 与困难族结构条件。"""
    errors, warnings, stats = V.validate_task(repo, task)
    name = f"{repo.get('repo_id', '?')}/{task.get('task_slug', '?')}"
    family = task.get("family")
    if family not in FAMILIES:
        errors.append(f"[V201] {name}: family 必须是 {tuple(FAMILIES)} 之一, 得到 {family!r}")
    else:
        if task["scenario"] == V.NO_GOLD_SCENARIO and family != "no_verifiable_evidence":
            errors.append(f"[V202] {name}: no_relevant_history 任务的 family 必须是 no_verifiable_evidence")
        if family == "no_verifiable_evidence" and task["scenario"] != V.NO_GOLD_SCENARIO:
            errors.append(f"[V202] {name}: no_verifiable_evidence 任务的 scenario 必须是 no_relevant_history")
        ok, why = FAMILY_CHECKS[family](task)
        if not ok:
            errors.append(f"[V203] {name}: 困难族 {family!r} 的结构条件不满足 — {why}")
    source = task.get("source")
    if not isinstance(source, str) or len(source.strip()) < 30:
        errors.append(f"[V204] {name}: source 需用 ≥ 30 字符说明来源 (镜像哪类真实工程情形、为何难检索)")
    if task["difficulty"] != "hard":
        warnings.append(f"[V205] {name}: V2 任务的 difficulty 建议标 hard")
    stats = dict(stats or {})
    stats.update({"family": family, "no_answer_type": task.get("no_answer_type"), "split_hint": task.get("split_hint")})
    return errors, warnings, stats


def validate_v2(root: Path = SCENARIOS_V2) -> tuple:
    errors: list = []
    warnings: list = []
    repos = []
    for repo_dir in V.iter_repos(root):
        repo, tasks = V.load_repo(repo_dir)
        repos.append((repo_dir, repo, tasks))
    all_stats = []
    for repo_dir, repo, tasks in repos:
        if len(tasks) < 1:
            errors.append(f"[E000] {repo_dir.name}: 没有任务文件")
        for path, task in tasks:
            if not isinstance(task, dict):
                errors.append(f"[E001] {path.name}: 顶层必须是 JSON 对象")
                continue
            e, w, st = validate_v2_task(repo, task)
            errors.extend(e)
            warnings.extend(w)
            if st:
                all_stats.append(st)
    e, w, _s = V.validate_corpus(repos)
    errors.extend(e)
    warnings.extend(w)
    fam = Counter(s.get("family") for s in all_stats)
    for family in FAMILIES:
        if fam[family] < 2:
            errors.append(f"[V206] 困难族 {family} 只有 {fam[family]} 个任务 (每族需 ≥ 2)")
    summary = {"repos": len(repos), "tasks": len(all_stats), "families": dict(sorted(fam.items())),
               "no_answer_types": dict(Counter(s.get("no_answer_type") for s in all_stats if s.get("no_answer_type"))),
               "languages": dict(Counter(r.get("language") for _d, r, _t in repos)),
               "words_mean": round(sum(s["words"] for s in all_stats) / max(len(all_stats), 1), 1),
               "errors": len(errors), "warnings": len(warnings)}
    return errors, warnings, summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="校验 Benchmark V2 高难度场景")
    ap.add_argument("path", nargs="?", default=None)
    ap.add_argument("--quiet", action="store_true", help="只打印错误与汇总")
    args = ap.parse_args(argv)
    root = Path(args.path) if args.path else SCENARIOS_V2
    errors, warnings, summary = validate_v2(root)
    if not args.quiet:
        for w in warnings:
            print("WARN", w)
    for e in errors:
        print("ERROR", e)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
