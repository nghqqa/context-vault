from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

EVENT_TYPES = {
    "none",
    "task_requested",
    "task_started",
    "task_progressed",
    "task_blocked",
    "task_paused",
    "task_resumed",
    "task_cancelled",
    "task_proposed",
    "completion_reported",
    "verification_recorded",
    "acceptance_confirmed",
    "requirement_added",
    "requirement_changed",
    "requirement_retracted",
    "decision_made",
    "failure_reported",
    "next_step_suggested",
}

DIFFICULTIES = {"", "L1", "L2", "L3", "L4", "L5", "L6"}

CONFLICT_KINDS = {
    "",
    "partial_pass_then_fail",
    "code_done_untested",
    "test_pass_deploy_fail",
    "single_platform_fail",
    "ci_flaky_retry_pass",
    "exit_code_vs_claim_mismatch",
    "partial_cmd_ok_overall_abort",
    "design_approved_release_held",
    "subtask_done_overall_open",
    "user_denies_completion",
}

AGENTS = {
    "codex",
    "claude-code",
    "cursor",
    "antigravity",
    "gemini-cli",
    "copilot",
    "windsurf",
}

STYLE_FAMILIES_DEV = {
    "dev_terse_ops_zh",
    "dev_structured_eng_en",
    "dev_mixed_founder_chat",
    "dev_formal_academic_zh",
    "dev_casual_wechat_daily",
    "dev_incident_warroom",
    "dev_media_producer_bilingual",
    "dev_admin_email_paste",
    "dev_async_handoff_nextday",
}

STYLE_FAMILIES_BLIND = {
    "blind_pragmatic_pair_zh",
    "blind_concise_cli_en",
    "blind_editorial_review_mix",
    "blind_field_notes_daily",
    "blind_sre_postmortem_log",
    "blind_studio_director_notes",
    "blind_research_lab_notebook",
}

PROMPT_FORBIDDEN_IN_BLIND = [
    "要不要做",
    "给我开发提示词",
    "进度怎么样",
    "我只是问问",
    "下一步该干嘛",
    "这个比赛是不是等下一届就好",
    "昨天那个继续弄",
    "手机版呢",
    "第二个换掉",
    "帮我检査",
    "在看下",
    "搞定没",
    "手机版咋样",
]


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)


def _fmt_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_msg(
    role: str,
    content: str,
    ev: str = "none",
    *,
    sess: str = "a",
    dt_min: int = 3,
    ws: str = "",
    bt: str = "text",
    err: bool = False,
    agent: str = "",
    short: bool = False,
    new: bool = False,
    link: str = "",
    diff: str = "",
    abstain: bool = False,
    q: bool = False,
    quote: bool = False,
    prop: bool = False,
    prompt_req: bool = False,
    conflict: bool = False,
    ck: str = "",
    meta: Optional[Dict[str, Any]] = None,
    scen: str = "",
) -> Dict[str, Any]:
    return {
        "role": role,
        "content": content,
        "ev": ev,
        "sess": sess,
        "dt_min": dt_min,
        "ws": ws,
        "bt": bt,
        "err": err,
        "agent": agent,
        "short": short,
        "new": new,
        "link": link,
        "diff": diff,
        "abstain": abstain,
        "q": q,
        "quote": quote,
        "prop": prop,
        "prompt_req": prompt_req,
        "conflict": conflict,
        "ck": ck,
        "meta": meta or {},
        "scen": scen,
    }


def u(content: str, ev: str = "none", **kw: Any) -> Dict[str, Any]:
    return make_msg("user", content, ev, **kw)


def a(content: str, ev: str = "none", **kw: Any) -> Dict[str, Any]:
    return make_msg("assistant", content, ev, **kw)


def tr(
    content: str,
    ev: str = "none",
    *,
    exit_code: Any = 0,
    tool: str = "shell",
    err: bool = False,
    retry_of: str = "",
    status: str = "",
    **kw: Any,
) -> Dict[str, Any]:
    m: Dict[str, Any] = {"tool_name": tool, "exit_code": exit_code}
    if retry_of:
        m["retry_of"] = retry_of
    if status:
        m["status"] = status
    if "meta" in kw and isinstance(kw["meta"], dict):
        m.update(kw.pop("meta"))
    kw.setdefault("bt", "tool_result")
    return make_msg("tool", content, ev, err=err, meta=m, **kw)


def build_project_messages(spec: Dict[str, Any]) -> Dict[str, Any]:
    pid = spec["project_id"]
    split = spec["split"]
    cwd = spec["cwd"]
    style = spec["style_family"]
    default_agent = spec["agents"][0]
    alt_agent = spec["agents"][1] if len(spec["agents"]) > 1 else default_agent
    base_ts = _parse_iso(spec["start_ts"])
    session_gaps: Dict[str, int] = spec.get("session_gap_minutes", {})
    default_scenario = spec["scenario"]

    tasks_out: Dict[str, Dict[str, Any]] = {}
    for short_id, title in spec["tasks"].items():
        full_tid = f"{pid}__{short_id}"
        tasks_out[full_tid] = {
            "task_id": full_tid,
            "short_id": short_id,
            "project_id": pid,
            "split": split,
            "title": title,
        }

    records: List[Dict[str, Any]] = []
    cur_dt = base_ts
    last_sess = ""
    prev_snap_by_sess: Dict[str, str] = {}
    idx_by_sess: Dict[str, int] = {}
    global_idx = 0

    for item in spec["messages"]:
        sess_key = item["sess"]
        sess_ref = f"sess_{pid}_{sess_key}"
        if sess_key != last_sess:
            if last_sess != "":
                cur_dt = cur_dt + timedelta(minutes=session_gaps.get(sess_key, 1440))
            last_sess = sess_key
        else:
            cur_dt = cur_dt + timedelta(minutes=item["dt_min"])

        block_idx = idx_by_sess.get(sess_key, 0)
        idx_by_sess[sess_key] = block_idx + 1
        snap_id = f"g4_{pid}_{sess_key}_m{global_idx:03d}"
        parent_snap = prev_snap_by_sess.get(sess_key, "")
        prev_snap_by_sess[sess_key] = snap_id
        global_idx += 1

        raw_link = item["link"]
        if raw_link:
            full_link = f"{pid}__{raw_link}"
            if full_link not in tasks_out:
                raise ValueError(f"{pid}: unknown task link '{raw_link}'")
        else:
            full_link = ""

        agent = item["agent"] or (default_agent if block_idx % 3 != 2 else alt_agent)
        if agent not in AGENTS:
            raise ValueError(f"{pid}: invalid agent '{agent}'")
        ev = item["ev"]
        if ev not in EVENT_TYPES:
            raise ValueError(f"{pid}: invalid event type '{ev}'")
        diff = item["diff"]
        if diff not in DIFFICULTIES:
            raise ValueError(f"{pid}: invalid difficulty '{diff}'")
        ck = item["ck"]
        if ck not in CONFLICT_KINDS:
            raise ValueError(f"{pid}: invalid conflict kind '{ck}'")

        meta = {
            "domain": spec["domain"],
            "lang": spec["lang"],
        }
        meta.update(item["meta"])

        rec = {
            "snapshot_id": snap_id,
            "parent_snapshot": parent_snap,
            "block_idx": block_idx,
            "session_ref": sess_ref,
            "project_id": pid,
            "split": split,
            "cwd": cwd,
            "agent": agent,
            "role": item["role"],
            "content": item["content"],
            "ts": _fmt_iso(cur_dt),
            "block_type": item["bt"],
            "is_error": bool(item["err"]),
            "meta": meta,
            "explicit_workstream": item["ws"],
            "scenario": item["scen"] or default_scenario,
            "is_generic_short": bool(item["short"]),
            "style_family": style,
            "gt": {
                "expected_event_type": ev,
                "expected_new_task": bool(item["new"]),
                "expected_link_task_id": full_link,
                "link_difficulty": diff,
                "expect_abstain": bool(item["abstain"]),
                "is_ordinary_question": bool(item["q"]),
                "is_quoted_or_pasted": bool(item["quote"]),
                "is_ai_proposal": bool(item["prop"]),
                "is_prompt_request": bool(item["prompt_req"]),
                "expect_conflict": bool(item["conflict"]),
                "conflict_kind": ck,
            },
        }
        records.append(rec)

    proj_info = {
        "project_id": pid,
        "split": split,
        "domain": spec["domain"],
        "lang": spec["lang"],
        "style_family": style,
        "agents": list(spec["agents"]),
        "cwd": cwd,
        "scenario": default_scenario,
        "task_count": len(tasks_out),
        "message_count": len(records),
    }
    return {"project": proj_info, "tasks": tasks_out, "messages": records}
