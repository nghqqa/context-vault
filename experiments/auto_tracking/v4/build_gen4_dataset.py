from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from blind_part1 import BLIND_PROJECTS_1
from blind_part2 import BLIND_PROJECTS_2
from blind_part3 import BLIND_PROJECTS_3
from dev_part1 import DEV_PROJECTS_1
from dev_part2 import DEV_PROJECTS_2
from dev_part3 import DEV_PROJECTS_3
from dev_part4 import DEV_PROJECTS_4
from schema_helpers import (
    AGENTS,
    CONFLICT_KINDS,
    DIFFICULTIES,
    EVENT_TYPES,
    PROMPT_FORBIDDEN_IN_BLIND,
    STYLE_FAMILIES_BLIND,
    STYLE_FAMILIES_DEV,
    build_project_messages,
)

OUT_DIR = Path(__file__).resolve().parent / "data"


def _norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


def _char_bigrams(s: str) -> Set[str]:
    cleaned = re.sub(r"\s+", "", s.strip().lower())
    if len(cleaned) < 2:
        return {cleaned} if cleaned else set()
    return {cleaned[i : i + 2] for i in range(len(cleaned) - 1)}


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _split_stats(messages: List[Dict[str, Any]], tasks: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    event_dist = Counter(m["gt"]["expected_event_type"] for m in messages)
    diff_dist = Counter(m["gt"]["link_difficulty"] for m in messages if m["gt"]["link_difficulty"])
    ck_dist = Counter(m["gt"]["conflict_kind"] for m in messages if m["gt"]["expect_conflict"])
    agent_dist = Counter(m["agent"] for m in messages)
    bt_dist = Counter(m["block_type"] for m in messages)
    role_dist = Counter(m["role"] for m in messages)
    lang_dist = Counter(m["meta"]["lang"] for m in messages)
    domain_dist = Counter(m["meta"]["domain"] for m in messages)
    style_dist = Counter(m["style_family"] for m in messages)
    projects = sorted({m["project_id"] for m in messages})

    link_msgs = [m for m in messages if m["gt"]["link_difficulty"]]
    resolved_links = [m for m in link_msgs if m["gt"]["expected_link_task_id"]]
    l3_5 = sum(diff_dist[k] for k in ("L3", "L4", "L5"))
    full_title_hits = 0
    non_l1_full_title_leaks = 0
    l1_missing_title = 0
    for m in resolved_links:
        tid = m["gt"]["expected_link_task_id"]
        title = tasks[tid]["title"]
        hit = _norm_text(title) in _norm_text(m["content"])
        if hit:
            full_title_hits += 1
            if m["gt"]["link_difficulty"] != "L1":
                non_l1_full_title_leaks += 1
        elif m["gt"]["link_difficulty"] == "L1":
            l1_missing_title += 1

    non_task_count = sum(
        1
        for m in messages
        if (
            m["gt"]["is_ordinary_question"]
            or m["gt"]["is_prompt_request"]
            or m["gt"]["is_ai_proposal"]
            or m["gt"]["is_quoted_or_pasted"]
            or m["gt"]["expected_event_type"] == "none"
        )
    )

    return {
        "project_count": len(projects),
        "message_count": len(messages),
        "avg_msgs_per_project": round(len(messages) / len(projects), 2) if projects else 0.0,
        "link_total": len(link_msgs),
        "link_resolved_l1_l5": len(resolved_links),
        "abstain_l6_count": sum(1 for m in messages if m["gt"]["expect_abstain"]),
        "l1_ratio_of_all_links": round(diff_dist["L1"] / len(link_msgs), 4) if link_msgs else 0.0,
        "l3_l5_ratio_of_all_links": round(l3_5 / len(link_msgs), 4) if link_msgs else 0.0,
        "l3_l5_ratio_of_l1_l5": round(l3_5 / len(resolved_links), 4) if resolved_links else 0.0,
        "full_title_hits_in_resolved_links": full_title_hits,
        "full_title_link_ratio_of_all_links": round(full_title_hits / len(link_msgs), 4) if link_msgs else 0.0,
        "full_title_link_ratio_of_l1_l5": round(full_title_hits / len(resolved_links), 4) if resolved_links else 0.0,
        "non_l1_full_title_leaks": non_l1_full_title_leaks,
        "l1_missing_title": l1_missing_title,
        "conflict_count": sum(1 for m in messages if m["gt"]["expect_conflict"]),
        "ordinary_question_count": sum(1 for m in messages if m["gt"]["is_ordinary_question"]),
        "prompt_request_count": sum(1 for m in messages if m["gt"]["is_prompt_request"]),
        "ai_proposal_count": sum(1 for m in messages if m["gt"]["is_ai_proposal"]),
        "quoted_or_pasted_count": sum(1 for m in messages if m["gt"]["is_quoted_or_pasted"]),
        "non_task_union_count": non_task_count,
        "generic_short_count": sum(1 for m in messages if m["is_generic_short"]),
        "error_block_count": sum(1 for m in messages if m["is_error"]),
        "difficulty_dist": dict(sorted(diff_dist.items())),
        "conflict_kind_dist": dict(sorted(ck_dist.items())),
        "event_type_dist": dict(sorted(event_dist.items())),
        "agent_dist": dict(sorted(agent_dist.items())),
        "block_type_dist": dict(sorted(bt_dist.items())),
        "role_dist": dict(sorted(role_dist.items())),
        "lang_dist": dict(sorted(lang_dist.items())),
        "domain_dist": dict(sorted(domain_dist.items())),
        "style_family_dist": dict(sorted(style_dist.items())),
    }


def _compute_duplication(
    dev_msgs: List[Dict[str, Any]],
    blind_msgs: List[Dict[str, Any]],
) -> Tuple[int, float, int, float, List[Dict[str, Any]]]:
    dev_non_short = [m for m in dev_msgs if not m["is_generic_short"]]
    blind_non_short = [m for m in blind_msgs if not m["is_generic_short"]]

    dev_norm_set = {_norm_text(m["content"]) for m in dev_non_short}
    dev_grams = [(_char_bigrams(m["content"]), len(m["content"])) for m in dev_non_short]

    exact_hits = 0
    near_hits = 0
    near_examples_meta: List[Dict[str, Any]] = []
    for bm in blind_non_short:
        bn = _norm_text(bm["content"])
        if bn in dev_norm_set:
            exact_hits += 1
            near_hits += 1
            near_examples_meta.append({"blind_id": bm["snapshot_id"], "kind": "exact", "score": 1.0})
            continue
        bg = _char_bigrams(bm["content"])
        blen = len(bm["content"])
        best = 0.0
        for dg, dlen in dev_grams:
            if dlen == 0 or blen == 0:
                continue
            ratio = min(dlen, blen) / max(dlen, blen)
            if ratio < 0.72:
                continue
            score = _jaccard(bg, dg)
            if score > best:
                best = score
            if best >= 0.8:
                break
        if best >= 0.8:
            near_hits += 1
            near_examples_meta.append({"blind_id": bm["snapshot_id"], "kind": "near", "score": round(best, 3)})

    denom = max(1, len(blind_non_short))
    return (
        exact_hits,
        round(exact_hits / denom, 4),
        near_hits,
        round(near_hits / denom, 4),
        near_examples_meta[:10],
    )


def main() -> None:
    all_specs = (
        DEV_PROJECTS_1
        + DEV_PROJECTS_2
        + DEV_PROJECTS_3
        + DEV_PROJECTS_4
        + BLIND_PROJECTS_1
        + BLIND_PROJECTS_2
        + BLIND_PROJECTS_3
    )

    projects: Dict[str, Dict[str, Any]] = {}
    tasks: Dict[str, Dict[str, Any]] = {}
    all_messages: List[Dict[str, Any]] = []

    for spec in all_specs:
        pid = spec["project_id"]
        if pid in projects:
            raise ValueError(f"Duplicate project_id: {pid}")
        if spec["split"] == "dev" and spec["style_family"] not in STYLE_FAMILIES_DEV:
            raise ValueError(f"Bad dev style_family on {pid}: {spec['style_family']}")
        if spec["split"] == "blind_val" and spec["style_family"] not in STYLE_FAMILIES_BLIND:
            raise ValueError(f"Bad blind style_family on {pid}: {spec['style_family']}")
        built = build_project_messages(spec)
        projects[pid] = built["project"]
        tasks.update(built["tasks"])
        all_messages.extend(built["messages"])

    dev_msgs = [m for m in all_messages if m["split"] == "dev"]
    blind_msgs = [m for m in all_messages if m["split"] == "blind_val"]
    dev_projects = {k: v for k, v in projects.items() if v["split"] == "dev"}
    blind_projects = {k: v for k, v in projects.items() if v["split"] == "blind_val"}
    dev_tasks = {k: v for k, v in tasks.items() if v["split"] == "dev"}

    # Validate structural invariants
    seen_snaps: Set[str] = set()
    for m in all_messages:
        assert m["snapshot_id"] not in seen_snaps, f"Duplicate snapshot_id {m['snapshot_id']}"
        seen_snaps.add(m["snapshot_id"])
        assert m["gt"]["expected_event_type"] in EVENT_TYPES
        assert m["gt"]["link_difficulty"] in DIFFICULTIES
        assert m["gt"]["conflict_kind"] in CONFLICT_KINDS
        assert m["agent"] in AGENTS
        if m["gt"]["expect_abstain"]:
            assert m["gt"]["expected_link_task_id"] == ""
            assert m["gt"]["link_difficulty"] == "L6"
        if m["gt"]["expect_conflict"]:
            assert m["gt"]["conflict_kind"] != ""
        else:
            assert m["gt"]["conflict_kind"] == ""

    # Independence & overlap audits
    project_overlap = sorted(set(dev_projects.keys()) & set(blind_projects.keys()))
    style_overlap = sorted(
        {m["style_family"] for m in dev_msgs} & {m["style_family"] for m in blind_msgs}
    )
    cwd_overlap = sorted({m["cwd"] for m in dev_msgs} & {m["cwd"] for m in blind_msgs})
    task_title_overlap = sorted(
        {_norm_text(t["title"]) for t in tasks.values() if t["split"] == "dev"}
        & {_norm_text(t["title"]) for t in tasks.values() if t["split"] == "blind_val"}
    )

    prompt_verbatim_hits = []
    for bm in blind_msgs:
        for phrase in PROMPT_FORBIDDEN_IN_BLIND:
            if phrase in bm["content"]:
                prompt_verbatim_hits.append({"snapshot_id": bm["snapshot_id"], "rule": "forbidden_phrase"})

    exact_cnt, exact_ratio, near_cnt, near_ratio, dup_meta = _compute_duplication(dev_msgs, blind_msgs)

    overall_stats = _split_stats(all_messages, tasks)
    dev_stats = _split_stats(dev_msgs, tasks)
    blind_stats = _split_stats(blind_msgs, tasks)

    blind_canonical = json.dumps(blind_msgs, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    blind_sha256 = hashlib.sha256(blind_canonical).hexdigest()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    corpus_payload = {
        "schema_version": "gen4.v1",
        "description": "Context Vault Gen-4 independent synthetic natural language evaluation corpus",
        "projects": projects,
        "tasks": tasks,
        "messages": all_messages,
    }
    dev_payload = {
        "schema_version": "gen4.v1",
        "split": "dev",
        "description": "Context Vault Gen-4 dev split only (blind_val excluded)",
        "projects": dev_projects,
        "tasks": dev_tasks,
        "messages": dev_msgs,
    }

    (OUT_DIR / "gen4_corpus.json").write_text(
        json.dumps(corpus_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (OUT_DIR / "gen4_dev_only.json").write_text(
        json.dumps(dev_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    manifest = {
        "schema_version": "gen4.v1",
        "blind_val_sha256": blind_sha256,
        "full_title_link_ratio": overall_stats["full_title_link_ratio_of_all_links"],
        "full_title_link_ratio_resolved": overall_stats["full_title_link_ratio_of_l1_l5"],
        "difficulty_dist": overall_stats["difficulty_dist"],
        "exact_dup_dev_vs_blind": exact_ratio,
        "exact_dup_dev_vs_blind_count": exact_cnt,
        "near_dup_dev_vs_blind": near_ratio,
        "near_dup_dev_vs_blind_count": near_cnt,
        "near_dup_audit_ids": dup_meta,
        "style_family_overlap": style_overlap,
        "project_overlap": project_overlap,
        "cwd_overlap": cwd_overlap,
        "task_title_overlap": task_title_overlap,
        "prompt_verbatim_hits_in_blind": len(prompt_verbatim_hits),
        "counts": {
            "total_projects": overall_stats["project_count"],
            "dev_projects": dev_stats["project_count"],
            "blind_val_projects": blind_stats["project_count"],
            "total_messages": overall_stats["message_count"],
            "dev_messages": dev_stats["message_count"],
            "blind_val_messages": blind_stats["message_count"],
            "total_tasks": len(tasks),
            "total_links": overall_stats["link_total"],
            "blind_links": blind_stats["link_total"],
            "total_abstain_l6": overall_stats["abstain_l6_count"],
            "blind_abstain_l6": blind_stats["abstain_l6_count"],
            "total_conflicts": overall_stats["conflict_count"],
            "blind_conflicts": blind_stats["conflict_count"],
            "total_non_task_union": overall_stats["non_task_union_count"],
            "blind_non_task_union": blind_stats["non_task_union_count"],
            "total_ordinary_questions": overall_stats["ordinary_question_count"],
            "total_prompt_requests": overall_stats["prompt_request_count"],
            "total_ai_proposals": overall_stats["ai_proposal_count"],
            "total_quoted_or_pasted": overall_stats["quoted_or_pasted_count"],
            "total_generic_short": overall_stats["generic_short_count"],
        },
        "overall": overall_stats,
        "dev": dev_stats,
        "blind_val": blind_stats,
        "per_project_message_counts_dev": {pid: v["message_count"] for pid, v in sorted(dev_projects.items())},
        "per_project_message_counts_blind": {pid: v["message_count"] for pid, v in sorted(blind_projects.items())},
    }
    (OUT_DIR / "gen4_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Print ONLY aggregate statistics & audit verdicts (NO blind_val text or task titles!)
    summary = {
        "blind_val_sha256": blind_sha256,
        "counts": manifest["counts"],
        "avg_msgs_per_project": overall_stats["avg_msgs_per_project"],
        "dev_avg_msgs": dev_stats["avg_msgs_per_project"],
        "blind_avg_msgs": blind_stats["avg_msgs_per_project"],
        "difficulty_dist_all": overall_stats["difficulty_dist"],
        "difficulty_dist_dev": dev_stats["difficulty_dist"],
        "difficulty_dist_blind": blind_stats["difficulty_dist"],
        "l1_ratio_all": overall_stats["l1_ratio_of_all_links"],
        "l1_ratio_blind": blind_stats["l1_ratio_of_all_links"],
        "l3_l5_ratio_all_incl_l6": overall_stats["l3_l5_ratio_of_all_links"],
        "l3_l5_ratio_all_excl_l6": overall_stats["l3_l5_ratio_of_l1_l5"],
        "l3_l5_ratio_blind_incl_l6": blind_stats["l3_l5_ratio_of_all_links"],
        "l3_l5_ratio_blind_excl_l6": blind_stats["l3_l5_ratio_of_l1_l5"],
        "full_title_link_ratio_all_incl_l6": overall_stats["full_title_link_ratio_of_all_links"],
        "full_title_link_ratio_all_excl_l6": overall_stats["full_title_link_ratio_of_l1_l5"],
        "full_title_link_ratio_blind_incl_l6": blind_stats["full_title_link_ratio_of_all_links"],
        "non_l1_full_title_leaks_all": overall_stats["non_l1_full_title_leaks"],
        "l1_missing_title_all": overall_stats["l1_missing_title"],
        "conflict_kind_dist_all": overall_stats["conflict_kind_dist"],
        "conflict_kinds_covered": len(overall_stats["conflict_kind_dist"]),
        "agent_dist_all": overall_stats["agent_dist"],
        "domain_dist_all": overall_stats["domain_dist"],
        "lang_dist_all": overall_stats["lang_dist"],
        "style_family_overlap": style_overlap,
        "project_overlap": project_overlap,
        "cwd_overlap": cwd_overlap,
        "task_title_overlap": task_title_overlap,
        "exact_dup_dev_vs_blind": exact_ratio,
        "near_dup_dev_vs_blind": near_ratio,
        "prompt_verbatim_hits_in_blind": len(prompt_verbatim_hits),
        "short_projects_dev": {k: v for k, v in manifest["per_project_message_counts_dev"].items() if v < 36},
        "short_projects_blind": {k: v for k, v in manifest["per_project_message_counts_blind"].items() if v < 36},
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
