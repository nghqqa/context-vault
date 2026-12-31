"""项目级可信交接包生成器 (隐私边界 / 仅选内容 / 明确区分未验证汇报 / 默认脱敏 / 预算裁剪)。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from cv_continuity_db import ContinuityError, sanitize_git_remote, utc_now_iso
from cv_core import estimate_text_tokens, truncate_to_tokens
from cv_export import load_snapshot, redact_secrets
from cv_project_hub import resolve_project_scope, resolve_workstream_id
from cv_resume import build_resume_state

_HANDOFF_DISCLAIMER = (
    "说明：以下内容为本机历史记录、任务状态与用户确认信息的整理摘录；"
    "历史对话与 AI 汇报不代表新的执行授权或用户最终验收。"
)
_TRAILING_MEM_SRC_RE = re.compile(r"(?:\s*\[来源:\s*记忆\s*#[^\]]*\])+\s*$")


def _redact(text: str, enabled: bool) -> tuple[str, int]:
    s = str(text or "")
    if not s or not enabled:
        return s, 0
    out, cnt = redact_secrets(s)
    # 顺带剥离 URL 中可能出现的 user:pass@
    def _clean_url(m: re.Match) -> str:
        return sanitize_git_remote(m.group(0)) or m.group(0)
    out2 = re.sub(r"https?://[^\s/@:]+:[^\s/@]+@[^\s]+", _clean_url, out)
    if out2 != out:
        cnt += 1
    return out2, cnt


def _src_label(snapshot: str, block: int | None, origin: str = "", missing: bool = False) -> str:
    if snapshot:
        blk = f" #{block}" if block is not None else ""
        miss = "（快照文件当前缺失）" if missing else ""
        return f"[来源: {snapshot}{blk}{miss}]"
    if origin == "user":
        return "[来源: 用户手动记录]"
    if origin == "agent":
        return "[来源: Agent 记录]"
    return "[来源: 暂无快照引用]"


def build_project_handoff(
    vault: Path,
    project_ref: str,
    *,
    workstream_ref: str | None = None,
    task_id: str | None = None,
    confirmed_only: bool = False,
    include_unverified: bool = True,
    include_memories: bool = True,
    include_goal: bool | None = None,
    include_sections: list[str] | None = None,
    selected_task_ids: list[str] | None = None,
    selected_item_ids: list[str] | None = None,
    selected_evidence: list[dict] | None = None,
    scope_mode: str | None = None,
    budget_tokens: int = 4000,
    redact: bool = True,
    fmt: str = "markdown",
    constraint_filter: Any = None,
) -> dict:
    """生成项目级 / 工作线级 / 任务级可信工作交接包。
    若传入显式勾选列表 (selected_task_ids / selected_item_ids / selected_evidence / include_sections)，
    严格仅包含勾选内容；空选择绝不退化为全量交接；跨项目/跨工作线或不存在的 ID 直接拒绝。
    """
    from cv_continuity_db import normalize_path, open_ro
    from cv_project_hub import project_norm_paths

    if isinstance(budget_tokens, bool):
        raise ContinuityError("budget_tokens 必须为整数")
    bt = int(budget_tokens or 4000)
    if bt < 200 or bt > 32000:
        raise ContinuityError("budget_tokens 必须在 200..32000 之间")
    out_fmt = str(fmt or "markdown").strip().lower()
    if out_fmt not in ("markdown", "md", "json"):
        raise ContinuityError("format 仅支持 markdown 或 json")
    if out_fmt == "md":
        out_fmt = "markdown"

    valid_sections = {
        "goal", "requirements", "constraints", "decisions", "recent_done",
        "verified_results", "unverified_reports", "open_tasks",
        "blockers_and_pending", "failed_methods", "next_steps", "selected_evidence",
    }
    if include_sections is not None:
        if not isinstance(include_sections, list):
            raise ContinuityError("include_sections 必须为数组")
        sec_allow = {str(s).strip() for s in include_sections if str(s).strip()}
        bad_secs = sorted(sec_allow - valid_sections)
        if bad_secs:
            raise ContinuityError(f"不支持的交接包区块: {', '.join(bad_secs)}")
    else:
        sec_allow = None

    if selected_task_ids is not None and not isinstance(selected_task_ids, list):
        raise ContinuityError("selected_task_ids 必须为数组")
    if selected_item_ids is not None and not isinstance(selected_item_ids, list):
        raise ContinuityError("selected_item_ids 必须为数组")
    if selected_evidence is not None and not isinstance(selected_evidence, list):
        raise ContinuityError("selected_evidence 必须为数组")

    mode_name = str(scope_mode or "").strip().lower()
    if mode_name and mode_name not in ("recommended", "workstream", "custom"):
        raise ContinuityError("scope_mode 仅支持 recommended / workstream / custom")
    if mode_name == "workstream" and not str(workstream_ref or "").strip():
        raise ContinuityError("按工作线交接时必须选择一条工作线")

    state = build_resume_state(vault, project_ref, workstream_ref=workstream_ref, session_limit=2)
    proj = state["project"]
    if not proj:
        raise ContinuityError("未找到可用项目")
    ws = state["workstream"]
    ws_id = ws["workstream_id"] if ws else ""
    pid = proj["project_id"]

    raw_custom_mode = (mode_name == "custom")
    explicit_mode = raw_custom_mode or any(
        x is not None for x in (selected_task_ids, selected_item_ids, selected_evidence, include_sections)
    )
    if not mode_name:
        mode_name = "custom" if explicit_mode else ("workstream" if ws else "recommended")

    eff_include_goal = (
        bool(include_goal) if include_goal is not None
        else ((sec_allow is None or "goal" in sec_allow) and not explicit_mode)
    )
    if sec_allow is not None and "goal" in sec_allow and include_goal is None:
        eff_include_goal = True

    def _sec_on(key: str) -> bool:
        if sec_allow is None:
            return True
        return key in sec_allow

    from cv_progress import list_progress_items
    from cv_tasks import get_task, list_tasks

    if task_id:
        t_one = get_task(vault, task_id)
        if not t_one or t_one["project_id"] != pid:
            raise ContinuityError(f"项目「{proj['display_name']}」下未找到任务: {task_id}")
        if ws_id and t_one.get("workstream_id") != ws_id:
            raise ContinuityError(f"任务 {task_id} 不属于当前工作线「{ws['name']}」")
        tasks = [t_one]
    elif selected_task_ids is not None:
        tasks = []
        seen_t: set[str] = set()
        for raw_tid in selected_task_ids:
            tid_s = str(raw_tid or "").strip()
            if not tid_s or tid_s in seen_t:
                continue
            seen_t.add(tid_s)
            t_one = get_task(vault, tid_s, read_only=True)
            if not t_one:
                raise ContinuityError(f"所选任务不存在: {tid_s}")
            if t_one["project_id"] != pid:
                raise ContinuityError(f"已拒绝跨项目选择任务: {tid_s}")
            if ws_id and t_one.get("workstream_id") != ws_id:
                raise ContinuityError(f"所选任务不属于当前工作线「{ws['name']}」: {tid_s}")
            tasks.append(t_one)
    elif explicit_mode and sec_allow is None:
        tasks = []
    else:
        tasks = list_tasks(vault, project_ref=pid, workstream_ref=workstream_ref, limit=120)

    if selected_item_ids is not None:
        items = []
        seen_i: set[str] = set()
        conn_chk = open_ro(vault)
        try:
            for raw_iid in selected_item_ids:
                iid_s = str(raw_iid or "").strip()
                if not iid_s or iid_s in seen_i:
                    continue
                seen_i.add(iid_s)
                if conn_chk is None:
                    raise ContinuityError(f"所选记录不存在: {iid_s}")
                row = conn_chk.execute("SELECT * FROM progress_items WHERE item_id=? AND active=1", (iid_s,)).fetchone()
                if not row:
                    raise ContinuityError(f"所选记录不存在或已失效: {iid_s}")
                if row["project_id"] != pid:
                    raise ContinuityError(f"已拒绝跨项目选择记录: {iid_s}")
                if ws_id and (row["workstream_id"] or "") != ws_id:
                    raise ContinuityError(f"所选记录不属于当前工作线「{ws['name']}」: {iid_s}")
                if row["review_status"] in ("superseded", "rejected"):
                    raise ContinuityError(f"所选记录已被替代或驳回，不能作为当前有效内容导出: {iid_s}")
                items.append({
                    "item_id": row["item_id"],
                    "kind": row["kind"],
                    "content": row["content"],
                    "origin": row["origin"],
                    "review_status": row["review_status"],
                    "verification_status": row["verification_status"],
                    "acceptance_status": row["acceptance_status"],
                    "source_snapshot": row["source_snapshot"],
                    "source_block": row["source_block"],
                })
        finally:
            if conn_chk is not None:
                conn_chk.close()
    elif explicit_mode and sec_allow is None:
        # 显式仅选了任务或证据时，不静默混入未勾选的需求/记忆
        items = []
    else:
        items = list_progress_items(vault, project_ref=pid, workstream_ref=workstream_ref, include_superseded=False, limit=200)

    if confirmed_only:
        items = [it for it in items if it["review_status"] == "confirmed"]
        include_unverified = False

    red_total = 0

    def r(txt: str) -> str:
        nonlocal red_total
        out, n = _redact(txt, redact)
        red_total += n
        return out

    # 收集长期记忆里的约束 (自定义/条目级显式勾选时严禁静默混入；仅按 include_sections 筛选区块且允许 constraints 时正常附加)
    constraints: list[dict] = []
    allow_memory_constraints = (
        include_memories
        and not confirmed_only
        and _sec_on("constraints")
        and not raw_custom_mode
        and selected_task_ids is None
        and selected_item_ids is None
        and selected_evidence is None
    )
    if allow_memory_constraints:
        try:
            import cv_memory
            proj_q = proj["display_name"]
            mems = cv_memory.memory_search_api(vault, "", limit=24, kind="constraint", project=proj_q)
            seen_constraints: set[str] = set()
            for m in mems:
                if m.get("kind") != "constraint":
                    continue
                raw_txt = _TRAILING_MEM_SRC_RE.sub("", str(m.get("content") or "")).strip()
                if not raw_txt:
                    continue
                norm_key = re.sub(r"\s+", " ", raw_txt).strip().lower()
                if norm_key in seen_constraints:
                    continue
                seen_constraints.add(norm_key)
                item = {
                    "text": r(raw_txt[:300]),
                    "source": f"[来源: 记忆 #{m.get('id')} {m.get('snapshot') or ''}]".strip(),
                }
                if callable(constraint_filter) and not constraint_filter(item):
                    continue
                constraints.append(item)
                if len(constraints) >= 12:
                    break
        except Exception:
            pass

    # 若用户显式勾选了证据，强校验快照归属当前项目/工作线后再水化勾选块
    ev_lines: list[dict] = []
    if selected_evidence:
        proj_norms = set(project_norm_paths(proj))
        if ws_id:
            bound = {s["norm_path"] for s in proj.get("sources") or [] if s.get("workstream_id") == ws_id}
            allowed_norms = bound or proj_norms
        else:
            allowed_norms = proj_norms
        for sel in selected_evidence[:30]:
            if not isinstance(sel, dict):
                raise ContinuityError("selected_evidence 每项必须为对象")
            sid = str(sel.get("snapshot_id") or "").strip()
            blk = sel.get("block")
            note = str(sel.get("note") or "").strip()
            if not sid or blk is None or isinstance(blk, bool):
                raise ContinuityError("selected_evidence 必须包含 snapshot_id 与整数 block")
            try:
                b_i = int(blk)
            except (TypeError, ValueError):
                raise ContinuityError(f"selected_evidence 块号无效: {blk}")
            if not re.fullmatch(r"cv_[0-9a-f]{8,64}", sid):
                raise ContinuityError(f"无效快照引用: {sid}")
            try:
                env = load_snapshot(vault, sid)
            except Exception:
                raise ContinuityError(f"所选证据快照不存在或不可读: {sid}")
            snap_cwd = normalize_path(str(((env.get("capture") if isinstance(env, dict) else {}) or {}).get("cwd") or ""))
            if not allowed_norms or snap_cwd not in allowed_norms:
                raise ContinuityError(f"已拒绝跨项目或跨工作线引用证据快照: {sid}")
            blocks = env.get("conversation") or []
            if 0 <= b_i < len(blocks):
                txt = str((blocks[b_i] or {}).get("content") or "")[:400]
                ev_lines.append({"snapshot_id": sid, "block": b_i, "text": r(txt), "source": _src_label(sid, b_i)})
            else:
                raise ContinuityError(f"快照 {sid} 中不存在块 #{b_i}")

    snap_dir = Path(vault) / "snapshots"
    def t_src(t: dict) -> str:
        ss = t.get("source_snapshot") or ""
        miss = bool(ss and not (snap_dir / f"{ss}.json").is_file())
        if ss:
            return _src_label(ss, t.get("source_block"), missing=miss) + f" [任务: {t['task_id']} rev={t['revision']}]"
        return f"[来源: 任务 {t['task_id']} rev={t['revision']} · 创建者={t['source_agent']}]"

    # 分桶组织: 用户显式勾选的具体任务/记录/证据不受分类开关误吞，空勾选则严格保持为空
    explicit_task_pick = bool(tasks) and (selected_task_ids is not None or bool(task_id))
    explicit_item_pick = bool(items) and (selected_item_ids is not None)
    explicit_ev_pick = bool(ev_lines) and (selected_evidence is not None)
    reqs = [it for it in items if it["kind"] == "requirement"] if (explicit_item_pick or _sec_on("requirements")) else []
    decs = [it for it in items if it["kind"] == "decision"] if (explicit_item_pick or _sec_on("decisions")) else []
    verifs = [it for it in items if it["kind"] == "verification"] if (explicit_item_pick or _sec_on("verified_results")) else []
    accepts = [it for it in items if it["kind"] == "acceptance"] if (explicit_item_pick or _sec_on("verified_results")) else []
    reports_unver = [it for it in items if it["kind"] == "execution_report" and it["verification_status"] != "verified"] if (include_unverified and (explicit_item_pick or _sec_on("unverified_reports"))) else []
    fails = [it for it in items if it["kind"] == "failure"] if (explicit_item_pick or _sec_on("failed_methods")) else []
    nexts = [it for it in items if it["kind"] == "next_step"] if (explicit_item_pick or _sec_on("next_steps")) else []
    blockers_prog = [it for it in items if it["kind"] == "blocker"] if (explicit_item_pick or _sec_on("blockers_and_pending")) else []

    done_tasks = [t for t in tasks if t["status"] == "done"] if (explicit_task_pick or _sec_on("recent_done")) else []
    open_tasks = [t for t in tasks if t["status"] in ("todo", "in_progress", "paused")] if (explicit_task_pick or _sec_on("open_tasks")) else []
    blocked_tasks = [t for t in tasks if t["status"] == "blocked"] if (explicit_task_pick or _sec_on("blockers_and_pending")) else []
    pending_cands = [
        it for it in state["pending_confirmations"][:6]
    ] if (not confirmed_only and not explicit_mode and include_unverified and _sec_on("blockers_and_pending")) else []
    if explicit_mode and selected_item_ids is not None and not confirmed_only and include_unverified and (explicit_item_pick or _sec_on("blockers_and_pending")):
        pending_cands = [it for it in items if it["review_status"] == "candidate" and it["kind"] in ("proposal", "execution_report")]

    ws_label = f" / 工作线：{ws['name']}" if ws else ""
    goal_text = (r(proj.get("description") or "") or "暂未记录项目目标") if eff_include_goal else ""

    sections_data = {
        "goal": goal_text,
        "requirements": [
            {"text": r(it["content"]), "review_status": it["review_status"],
             "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in reqs
        ],
        "constraints": constraints,
        "decisions": [
            {"text": r(it["content"]), "review_status": it["review_status"],
             "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in decs
        ],
        "recent_done": [
            {"task_id": t["task_id"], "title": r(t["title"]),
             "verification_status": t["verification_status"],
             "acceptance_status": t["acceptance_status"],
             "source": t_src(t)}
            for t in done_tasks
        ],
        "verified_results": [
            {"text": r(it["content"]), "review_status": it["review_status"],
             "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in verifs
        ] + [
            {"text": f"用户验收：{r(it['content'])}", "review_status": it["review_status"],
             "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in accepts if it["review_status"] == "confirmed"
        ],
        "unverified_reports": [
            {"text": r(it["content"]), "note": "AI 汇报，尚未验证/验收",
             "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in reports_unver
        ],
        "open_tasks": [
            {"task_id": t["task_id"], "title": r(t["title"]), "status": t["status"],
             "priority": t["priority"], "workstream_name": t["workstream_name"], "source": t_src(t)}
            for t in open_tasks
        ],
        "blockers_and_pending": [
            {"text": r(t["blocked_reason"] or t["title"]), "kind": "blocked_task", "source": t_src(t)}
            for t in blocked_tasks
        ] + [
            {"text": r(it["content"]), "kind": it["review_status"],
             "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in blockers_prog
        ] + [
            {"text": f"[待确认] {r(it['content'])}", "kind": "candidate",
             "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in pending_cands
        ],
        "failed_methods": [
            {"text": r(it["content"]), "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in fails
        ],
        "next_steps": [
            {"text": r(it["content"]), "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in nexts
        ],
        "selected_evidence": ev_lines if (explicit_ev_pick or _sec_on("selected_evidence")) else [],
    }
    counts = {
        "goal": 1 if goal_text else 0,
        "requirements": len(sections_data["requirements"]),
        "constraints": len(sections_data["constraints"]),
        "decisions": len(sections_data["decisions"]),
        "recent_done": len(sections_data["recent_done"]),
        "verified_results": len(sections_data["verified_results"]),
        "unverified_reports": len(sections_data["unverified_reports"]),
        "open_tasks": len(sections_data["open_tasks"]),
        "blockers_and_pending": len(sections_data["blockers_and_pending"]),
        "failed_methods": len(sections_data["failed_methods"]),
        "next_steps": len(sections_data["next_steps"]),
        "selected_evidence": len(sections_data["selected_evidence"]),
    }
    counts["total_items"] = sum(counts.values())

    # 拼装 Markdown 并严格按预算裁剪
    header_lines = [
        f"# 项目工作交接 — {r(proj['display_name'])}{ws_label}",
        "",
        f"> {_HANDOFF_DISCLAIMER}",
        f"> 生成时间：{utc_now_iso()} · 项目 ID：`{pid}` · 模式：{'仅已确认' if confirmed_only else ('严格自定义勾选' if explicit_mode else ('按工作线' if mode_name == 'workstream' else '推荐交接'))} · 脱敏：{'已开启（规则脱敏，分享前请复核）' if redact else '未开启'}",
    ]
    if proj.get("git_remote_sanitized") and not explicit_mode:
        header_lines.append(f"> 仓库标识（已脱敏）：`{proj['git_remote_sanitized']}`")
    if task_id:
        header_lines.append(f"> 任务范围：`{task_id}`")

    blocks_md: list[tuple[str | None, str, list[tuple[str, dict | str | None]]]] = []
    if explicit_mode:
        if counts["total_items"] == 0:
            blocks_md.append((None, "已选择内容", [("- 当前未勾选任何交接项（精确模式不会自动附带项目目标、历史对话或未选择记录）", None)]))
        else:
            if eff_include_goal and goal_text:
                blocks_md.append(("goal", "项目目标", [(f"- {goal_text}", goal_text)]))
            if sections_data["requirements"]:
                blocks_md.append(("requirements", "用户当前明确要求", [
                    (f"- [{'已确认' if x['review_status']=='confirmed' else '候选·待确认'}] {x['text']} {x['source']}", x)
                    for x in sections_data["requirements"]
                ]))
            if sections_data["constraints"]:
                blocks_md.append(("constraints", "必须遵守的约束", [
                    (f"- {x['text']} {x['source']}", x)
                    for x in sections_data["constraints"]
                ]))
            if sections_data["decisions"]:
                blocks_md.append(("decisions", "已确认的重要决定", [
                    (f"- [{'已确认' if x['review_status']=='confirmed' else '候选·待确认'}] {x['text']} {x['source']}", x)
                    for x in sections_data["decisions"]
                ]))
            if sections_data["recent_done"]:
                blocks_md.append(("recent_done", "最近完成的工作", [
                    (f"- {x['title']}（验证：{x['verification_status']} / 验收：{x['acceptance_status']}） {x['source']}", x)
                    for x in sections_data["recent_done"]
                ]))
            if sections_data["verified_results"]:
                blocks_md.append(("verified_results", "已验证结果", [(f"- {x['text']} {x['source']}", x) for x in sections_data["verified_results"]]))
            if sections_data["unverified_reports"]:
                blocks_md.append(("unverified_reports", "AI 汇报但尚未验证的工作", [
                    (f"- [未验证] {x['text']} {x['source']}", x) for x in sections_data["unverified_reports"]
                ]))
            if sections_data["open_tasks"]:
                blocks_md.append(("open_tasks", "尚未完成的任务", [
                    (f"- [{x['status']}{' · ' + x['workstream_name'] if x['workstream_name'] else ''}] {x['title']} {x['source']}", x)
                    for x in sections_data["open_tasks"]
                ]))
            if sections_data["blockers_and_pending"]:
                blocks_md.append(("blockers_and_pending", "当前阻塞与待确认事项", [
                    (f"- {x['text']} {x['source']}", x) for x in sections_data["blockers_and_pending"]
                ]))
            if sections_data["failed_methods"]:
                blocks_md.append(("failed_methods", "已失败的方法与原因", [(f"- {x['text']} {x['source']}", x) for x in sections_data["failed_methods"]]))
            if sections_data["next_steps"]:
                blocks_md.append(("next_steps", "下一步已有计划", [(f"- {x['text']} {x['source']}", x) for x in sections_data["next_steps"]]))
            if sections_data["selected_evidence"]:
                blocks_md.append(("selected_evidence", "显式选择的原始证据", [(f"- {x['text']} {x['source']}", x) for x in sections_data["selected_evidence"]]))
    else:
        raw_blocks: list[tuple[str | None, str, list[tuple[str, dict | str | None]]] | None] = [
            ("goal", "项目目标", [(f"- {goal_text}", goal_text)]) if eff_include_goal else None,
            ("requirements", "用户当前明确要求", [
                (f"- [{'已确认' if x['review_status']=='confirmed' else '候选·待确认'}] {x['text']} {x['source']}", x)
                for x in sections_data["requirements"]
            ] or [("- 暂未记录", None)]),
            ("constraints", "必须遵守的约束", [(f"- {x['text']} {x['source']}", x) for x in sections_data["constraints"]] or [("- 暂未记录", None)]),
            ("decisions", "已确认的重要决定", [
                (f"- [{'已确认' if x['review_status']=='confirmed' else '候选·待确认'}] {x['text']} {x['source']}", x)
                for x in sections_data["decisions"]
            ] or [("- 暂未记录", None)]),
            ("recent_done", "最近完成的工作", [
                (f"- {x['title']}（验证：{x['verification_status']} / 验收：{x['acceptance_status']}） {x['source']}", x)
                for x in sections_data["recent_done"]
            ] or [("- 暂未记录", None)]),
            ("verified_results", "已验证结果", [(f"- {x['text']} {x['source']}", x) for x in sections_data["verified_results"]] or [("- 暂未记录", None)]),
            ("unverified_reports", "AI 汇报但尚未验证的工作", [
                (f"- [未验证] {x['text']} {x['source']}", x) for x in sections_data["unverified_reports"]
            ] or [("- 暂无未验证汇报" if include_unverified else "- 已按设置隐藏未验证汇报", None)]),
            ("open_tasks", "尚未完成的任务", [
                (f"- [{x['status']}{' · ' + x['workstream_name'] if x['workstream_name'] else ''}] {x['title']} {x['source']}", x)
                for x in sections_data["open_tasks"]
            ] or [("- 暂未记录", None)]),
            ("blockers_and_pending", "当前阻塞与待确认事项", [
                (f"- {x['text']} {x['source']}", x) for x in sections_data["blockers_and_pending"]
            ] or [("- 暂未记录", None)]),
            ("failed_methods", "已失败的方法与原因", [(f"- {x['text']} {x['source']}", x) for x in sections_data["failed_methods"]] or [("- 暂未记录", None)]),
            ("next_steps", "下一步已有计划", [(f"- {x['text']} {x['source']}", x) for x in sections_data["next_steps"]] or [("- 尚无明确下一步", None)]),
        ]
        blocks_md = [b for b in raw_blocks if b is not None]
        if sections_data["selected_evidence"]:
            blocks_md.append(("selected_evidence", "显式选择的原始证据", [(f"- {x['text']} {x['source']}", x) for x in sections_data["selected_evidence"]]))

        src_footer_lines: list[tuple[str, dict | str | None]] = [
            (f"- 关联目录：{', '.join(r(s['path']) for s in proj['sources']) or '无'}", None),
            (f"- 最近活动时间：{state.get('last_activity_at') or '未知'}", None),
            (f"- 关联顶层会话数：{state['counts']['sessions']}", None),
        ]
        if state.get("last_turn"):
            lt = state["last_turn"]
            u_txt = r(lt["user"]["text"]) if lt.get("user") else "未记录"
            a_txt = r(lt["assistant"]["text"]) if lt.get("assistant") else "尚无回复"
            src_footer_lines.append((f"- 最近主对话：`{lt['snapshot_id']}` ({lt['agent']} · {lt['created_at']})", None))
            src_footer_lines.append((f"  - 用户末次要求：{u_txt[:220]}", None))
            src_footer_lines.append((f"  - AI 最后回复：{a_txt[:220]}", None))
        blocks_md.append((None, "来源与时间", src_footer_lines))

    # 同步裁剪 brief_md 与 sections，杜绝被预算省略的章节或条目仍出现在结构化 sections 中
    included_sections: dict[str, Any] = {k: ([] if k != "goal" else "") for k in sections_data}
    used = estimate_text_tokens("\n".join(header_lines))
    assembled = list(header_lines)
    trimmed = False
    for sec_key, sec_title, sec_entries in blocks_md:
        sec_head = f"\n## {sec_title}\n"
        head_cost = estimate_text_tokens(sec_head)
        if used + head_cost > bt:
            trimmed = True
            assembled.append("\n…[已达 Token 预算上限，其余章节已省略]")
            break
        used += head_cost
        assembled.append(sec_head)
        for ln, obj in sec_entries:
            cost = estimate_text_tokens(ln) + 1
            if used + cost > bt:
                rem = max(8, bt - used - 4)
                if rem > 16:
                    assembled.append(truncate_to_tokens(ln, rem))
                assembled.append("…[预算截断]")
                trimmed = True
                break
            assembled.append(ln)
            used += cost
            if sec_key == "goal" and isinstance(obj, str):
                included_sections["goal"] = obj
            elif sec_key is not None and isinstance(obj, dict):
                included_sections[sec_key].append(obj)
        if trimmed:
            break

    included_counts = {
        k: ((1 if v else 0) if k == "goal" else len(v))
        for k, v in included_sections.items()
    }
    included_counts["total_items"] = sum(included_counts.values())

    brief_md = "\n".join(assembled)
    tokens_est = estimate_text_tokens(brief_md)
    result = {
        "mode": "project",
        "scope_mode": mode_name,
        "edited": False,
        "project_id": pid,
        "project_name": proj["display_name"],
        "workstream": ws["name"] if ws else None,
        "task_id": task_id,
        "confirmed_only": bool(confirmed_only),
        "include_unverified": bool(include_unverified),
        "include_goal": bool(eff_include_goal),
        "explicit_selection": explicit_mode,
        "redacted": bool(redact),
        "redacted_count": red_total,
        "budget_tokens": bt,
        "tokens_est": tokens_est,
        "char_count": len(brief_md),
        "trimmed": trimmed,
        "counts": included_counts,
        "generated_at": utc_now_iso(),
        "disclaimer": _HANDOFF_DISCLAIMER,
        "filename": "context-vault-handoff.md",
        "sections": included_sections,
        "brief": brief_md,
    }
    return result
