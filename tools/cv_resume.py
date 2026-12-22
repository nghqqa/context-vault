"""继续工作首页状态聚合器 (SQL 优先 / 只读最新 1..3 个叶子快照 / 严禁编造进度或假百分比)。"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from cv_continuity_db import (
    has_continuity_tables,
    is_ungrouped_cwd,
    json_loads,
    normalize_path,
    open_ro,
)
from cv_project_hub import list_projects, project_norm_paths, resolve_project_scope, resolve_workstream_id
from cv_projects import _resume_turn


def _sql_project_task_counts(conn: sqlite3.Connection, project_id: str) -> dict[str, int]:
    out = {"todo": 0, "in_progress": 0, "blocked": 0, "paused": 0, "done": 0, "cancelled": 0, "pending_review": 0}
    try:
        for r in conn.execute(
            "SELECT status, COUNT(*) AS n FROM tasks WHERE project_id=? AND archived=0 GROUP BY status",
            (project_id,),
        ).fetchall():
            if r["status"] in out:
                out[r["status"]] = int(r["n"])
        pr = conn.execute(
            "SELECT COUNT(*) FROM progress_items WHERE project_id=? AND active=1 AND review_status='candidate'",
            (project_id,),
        ).fetchone()
        out["pending_review"] = int(pr[0]) if pr else 0
    except sqlite3.OperationalError:
        pass
    return out


def list_resume_projects(
    vault: Path,
    *,
    include_archived: bool = False,
    allowed_project_ids: list[str] | None = None,
) -> list[dict]:
    """极速 SQL 汇总项目下拉清单（零 JSON 文件解析），供继续工作首页与选择器使用。"""
    projects = list_projects(
        vault,
        include_archived=include_archived,
        include_auto=True,
        allowed_project_ids=allowed_project_ids,
        read_only=True,
    )
    if not projects:
        return []
    conn = open_ro(vault)
    counts_by_pid: dict[str, dict[str, int]] = {}
    if conn is not None:
        try:
            if has_continuity_tables(conn):
                for p in projects:
                    counts_by_pid[p["project_id"]] = _sql_project_task_counts(conn, p["project_id"])
        finally:
            conn.close()
    out = []
    for p in projects:
        c = counts_by_pid.get(p["project_id"], {})
        out.append({
            "project_id": p["project_id"],
            "display_name": p["display_name"],
            "status": p["status"],
            "archived": p["archived"],
            "is_auto": p["is_auto"],
            "last_activity_at": p["last_activity_at"],
            "session_count": p["session_count"],
            "workstream_count": p["workstream_count"],
            "paths": [s["path"] for s in p["sources"]],
            "agents": p["agents"],
            "counts": {
                "todo": c.get("todo", 0),
                "in_progress": c.get("in_progress", 0),
                "blocked": c.get("blocked", 0),
                "paused": c.get("paused", 0),
                "done": c.get("done", 0),
                "pending_review": c.get("pending_review", 0),
            },
        })
    return out


def _recent_project_sessions(
    conn: sqlite3.Connection,
    norm_paths: set[str],
    ws_paths: set[str] | None = None,
    *,
    limit: int = 3,
) -> tuple[list[dict], int]:
    """仅查 SQLite snapshots 表筛选最新叶子会话；返回 (rows, total_top_sessions)。"""
    if not norm_paths:
        return [], 0
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "snapshots" not in tables:
        return [], 0
    cols = {r[1] for r in conn.execute("PRAGMA table_info(snapshots)")}
    if "cwd" not in cols:
        return [], 0
    parent_col = "parent_snapshot" if "parent_snapshot" in cols else "NULL"
    sess_col = "session_ref" if "session_ref" in cols else "id"
    psref_col = "parent_session_ref" if "parent_session_ref" in cols else "''"
    title_col = "summary_title" if "summary_title" in cols else "''"
    rows = conn.execute(
        f"SELECT id, agent, {sess_col} AS sref, cwd, created_at, blocks_total,"
        f" {parent_col} AS p_snap, COALESCE({psref_col},'') AS p_sref, COALESCE({title_col},'') AS title"
        " FROM snapshots WHERE cwd IS NOT NULL AND cwd != '' ORDER BY created_at DESC, id DESC"
    ).fetchall()
    parent_ids = {r["p_snap"] for r in rows if r["p_snap"]}
    target_paths = ws_paths if ws_paths is not None else norm_paths
    seen_sess: set[tuple[str, str]] = set()
    picked: list[dict] = []
    total_sessions = 0
    for r in rows:
        if r["id"] in parent_ids or r["p_sref"]:
            continue
        cwd = str(r["cwd"] or "")
        if is_ungrouped_cwd(cwd):
            continue
        np = normalize_path(cwd)
        if np not in target_paths:
            continue
        sk = (str(r["agent"] or ""), str(r["sref"] or r["id"]))
        if sk in seen_sess:
            continue
        seen_sess.add(sk)
        total_sessions += 1
        if len(picked) < max(1, min(int(limit or 3), 10)):
            picked.append({
                "snapshot_id": r["id"],
                "agent": str(r["agent"] or ""),
                "cwd": cwd,
                "created_at": str(r["created_at"] or ""),
                "blocks_total": int(r["blocks_total"] or 0),
                "title": str(r["title"] or ""),
            })
    return picked, total_sessions


def build_resume_state(
    vault: Path,
    project_ref: str | None = None,
    *,
    workstream_ref: str | None = None,
    session_limit: int = 3,
    allowed_project_ids: list[str] | None = None,
) -> dict:
    """聚合指定项目（或最近活跃项目）的继续工作视图。
    严禁编造目标/进度/阻塞/完成百分比；仅读取最新 1..3 个叶子快照 JSON。
    """
    from cv_export import load_snapshot

    if project_ref:
        proj = resolve_project_scope(vault, project_ref, read_only=True)
        if allowed_project_ids is not None and proj["project_id"] not in allowed_project_ids:
            from cv_continuity_db import PolicyDeniedError
            raise PolicyDeniedError(f"当前权限策略不允许访问项目 {proj['project_id']}")
    else:
        avail = list_projects(
            vault, include_archived=False, include_auto=True,
            allowed_project_ids=allowed_project_ids, read_only=True,
        )
        if not avail:
            return {
                "empty_vault": True,
                "project": None,
                "workstream": None,
                "projects_count": 0,
                "last_turn": None,
                "recent_sessions": [],
                "counts": {"sessions": 0, "workstreams": 0, "todo": 0, "in_progress": 0, "blocked": 0, "paused": 0, "done": 0, "cancelled": 0, "pending_review": 0},
                "recent_done": [],
                "in_progress": [],
                "todo_items": [],
                "blockers": [],
                "paused_items": [],
                "decisions": [],
                "requirements": [],
                "superseded_requirements": [],
                "next_steps": [],
                "pending_confirmations": [],
                "unverified_reports": [],
                "continuity_warnings": [],
                "has_sufficient_info": False,
            }
        proj = avail[0]

    pid = proj["project_id"]
    norm_paths = set(project_norm_paths(proj))
    selected_ws: dict | None = None
    ws_id = ""
    ws_paths: set[str] | None = None
    tasks_rows: list[dict] = []
    prog_rows: list[dict] = []
    superseded_reqs: list[dict] = []
    warnings: list[str] = []
    ws_names = {w["workstream_id"]: w["name"] for w in proj.get("workstreams") or []}

    conn = open_ro(vault)
    recent_sessions: list[dict] = []
    total_sessions = 0
    if conn is not None:
        try:
            has_t = has_continuity_tables(conn)
            if workstream_ref:
                if not has_t:
                    from cv_continuity_db import ContinuityError
                    raise ContinuityError(f"项目 {proj['display_name']} 尚未建立工作线「{workstream_ref}」")
                ws_id = resolve_workstream_id(conn, pid, workstream_ref)
                selected_ws = next((w for w in proj["workstreams"] if w["workstream_id"] == ws_id), None)
                bound = {s["norm_path"] for s in proj["sources"] if s.get("workstream_id") == ws_id}
                if bound:
                    ws_paths = bound
            recent_sessions, total_sessions = _recent_project_sessions(
                conn, norm_paths, ws_paths=ws_paths, limit=session_limit
            )
            if has_t:
                t_cond = "project_id=? AND archived=0" + (" AND workstream_id=?" if ws_id else "")
                t_params: list[Any] = [pid] + ([ws_id] if ws_id else [])
                for r in conn.execute(
                    f"SELECT * FROM tasks WHERE {t_cond} ORDER BY updated_at DESC, task_id DESC LIMIT 200",
                    t_params,
                ).fetchall():
                    tasks_rows.append({
                        "task_id": r["task_id"],
                        "project_id": r["project_id"],
                        "workstream_id": r["workstream_id"] or "",
                        "workstream_name": ws_names.get(r["workstream_id"] or "", ""),
                        "title": r["title"],
                        "description": r["description"],
                        "status": r["status"],
                        "priority": r["priority"],
                        "blocked_reason": r["blocked_reason"],
                        "source_agent": r["source_agent"],
                        "source_snapshot": r["source_snapshot"],
                        "source_block": r["source_block"],
                        "evidence_refs": json_loads(r["evidence_refs_json"], []),
                        "revision": int(r["revision"]),
                        "user_confirmed": bool(r["user_confirmed"]),
                        "verification_status": r["verification_status"],
                        "acceptance_status": r["acceptance_status"],
                        "created_at": r["created_at"],
                        "updated_at": r["updated_at"],
                        "completed_at": r["completed_at"],
                    })
                p_cond = "project_id=? AND active=1" + (" AND workstream_id=?" if ws_id else "")
                for r in conn.execute(
                    f"SELECT * FROM progress_items WHERE {p_cond} ORDER BY updated_at DESC, item_id DESC LIMIT 300",
                    t_params,
                ).fetchall():
                    it = {
                        "item_id": r["item_id"],
                        "project_id": r["project_id"],
                        "workstream_id": r["workstream_id"] or "",
                        "workstream_name": ws_names.get(r["workstream_id"] or "", ""),
                        "task_id": r["task_id"] or "",
                        "kind": r["kind"],
                        "content": r["content"],
                        "excerpt": r["excerpt"],
                        "origin": r["origin"],
                        "review_status": r["review_status"],
                        "verification_status": r["verification_status"],
                        "acceptance_status": r["acceptance_status"],
                        "supersedes_id": r["supersedes_id"],
                        "superseded_by": r["superseded_by"],
                        "source_agent": r["source_agent"],
                        "source_snapshot": r["source_snapshot"],
                        "source_block": r["source_block"],
                        "confidence_note": r["confidence_note"],
                        "is_quoted_or_pasted": bool(r["is_quoted_or_pasted"]),
                        "created_at": r["created_at"],
                        "updated_at": r["updated_at"],
                    }
                    if it["review_status"] == "superseded":
                        if it["kind"] == "requirement":
                            superseded_reqs.append(it)
                    elif it["review_status"] != "rejected":
                        prog_rows.append(it)
        finally:
            conn.close()

    # 仅解析最新 1..session_limit 个叶子快照 JSON 以提取上次对话
    last_turn: dict | None = None
    hydrated_sessions: list[dict] = []
    for s in recent_sessions:
        sid = s["snapshot_id"]
        try:
            env = load_snapshot(vault, sid)
            blocks = env.get("conversation") if isinstance(env, dict) else []
            if not isinstance(blocks, list):
                warnings.append(f"快照 {sid} 对话块格式异常")
                continue
            cap = env.get("capture") if isinstance(env, dict) else {}
            if normalize_path(str((cap or {}).get("cwd") or "")) not in (ws_paths or norm_paths):
                warnings.append(f"快照 {sid} 目录与索引不一致，已跳过以免串项目")
                continue
            user, reply = _resume_turn(blocks)
            entry = {
                "snapshot_id": sid,
                "agent": s["agent"],
                "cwd": s["cwd"],
                "created_at": s["created_at"],
                "title": s["title"],
                "user": user,
                "assistant": reply,
                "unanswered": bool(user is not None and reply is None),
            }
            hydrated_sessions.append(entry)
            if last_turn is None:
                last_turn = entry
        except Exception:
            warnings.append(f"快照 {sid} 文件缺失或损坏，仅保留索引记录")

    # 检查任务/需求引用的快照是否存在 (诚实标记缺失来源)
    snap_dir = Path(vault) / "snapshots"
    for t in tasks_rows:
        ss = t.get("source_snapshot") or ""
        t["source_missing"] = bool(ss and not (snap_dir / f"{ss}.json").is_file())
        if t["source_missing"]:
            warnings.append(f"任务「{t['title']}」引用的来源快照 {ss} 当前不存在")

    recent_done = [t for t in tasks_rows if t["status"] == "done"][:8]
    in_progress = [t for t in tasks_rows if t["status"] == "in_progress"]
    todo_items = [t for t in tasks_rows if t["status"] == "todo"]
    paused_items = [t for t in tasks_rows if t["status"] == "paused"]
    blocked_tasks = [t for t in tasks_rows if t["status"] == "blocked"]

    ws_paused_names = [w["name"] for w in proj.get("workstreams") or [] if w["status"] == "paused" and not w["archived"]]

    blockers: list[dict] = [
        {
            "source_type": "task",
            "id": t["task_id"],
            "text": t["blocked_reason"] or t["title"],
            "title": t["title"],
            "workstream_name": t["workstream_name"],
            "source_snapshot": t["source_snapshot"],
            "source_block": t["source_block"],
            "review_status": "confirmed" if t["user_confirmed"] else "task",
            "updated_at": t["updated_at"],
        }
        for t in blocked_tasks
    ]
    for it in prog_rows:
        if it["kind"] == "blocker":
            blockers.append({
                "source_type": "progress",
                "id": it["item_id"],
                "text": it["content"],
                "title": "记录的阻塞",
                "workstream_name": it["workstream_name"],
                "source_snapshot": it["source_snapshot"],
                "source_block": it["source_block"],
                "review_status": it["review_status"],
                "updated_at": it["updated_at"],
            })

    decisions = [it for it in prog_rows if it["kind"] == "decision" and it["review_status"] == "confirmed"][:10]
    requirements = [it for it in prog_rows if it["kind"] == "requirement" and it["review_status"] == "confirmed"][:12]
    next_steps = [it for it in prog_rows if it["kind"] == "next_step" and it["review_status"] == "confirmed"][:8]
    pending_confirmations = [it for it in prog_rows if it["review_status"] == "candidate"][:20]
    unverified_reports = [
        it for it in prog_rows
        if it["kind"] == "execution_report" and it["verification_status"] != "verified"
    ][:10]

    # 检测同一项目下多条 AI 汇报声称完成但任务未验收
    for t in recent_done:
        if t["verification_status"] != "verified" or t["acceptance_status"] != "accepted":
            t["done_honesty_note"] = (
                "已完成但待用户验收" if t["verification_status"] == "verified"
                else "仅标记完成（尚未附验证证据或用户验收）"
            )

    counts = {
        "sessions": total_sessions,
        "workstreams": proj["workstream_count"],
        "todo": len(todo_items),
        "in_progress": len(in_progress),
        "blocked": len(blocked_tasks),
        "paused": len(paused_items),
        "done": sum(1 for t in tasks_rows if t["status"] == "done"),
        "cancelled": sum(1 for t in tasks_rows if t["status"] == "cancelled"),
        "pending_review": len(pending_confirmations),
    }
    if ws_paused_names and not selected_ws:
        warnings.append(f"暂停中的工作线：{'、'.join(ws_paused_names)}（不会混入待执行列表）")

    has_info = bool(last_turn or tasks_rows or prog_rows)
    resume_summary = _build_resume_summary(
        in_progress=in_progress,
        blockers=blockers,
        pending_confirmations=pending_confirmations,
        todo_items=todo_items,
        ws_paused_names=ws_paused_names if not selected_ws else [],
        last_turn=last_turn,
        has_info=has_info,
    )
    try:
        import cv_autotrack as _at
        autotrack_digest = _at.get_autotrack_digest(vault, project_id=pid, workstream_id=ws_id or None)
    except Exception:
        autotrack_digest = {"mode": "manual", "paused": False, "recent_events_count": 0, "pending_count": 0, "conflict_count": 0, "pending_items": [], "conflicts": [], "recent_changes": []}
    return {
        "empty_vault": False,
        "project": proj,
        "workstream": selected_ws,
        "last_activity_at": (last_turn["created_at"] if last_turn else "") or proj["last_activity_at"],
        "resume_summary": resume_summary,
        "autotrack": autotrack_digest,
        "last_turn": last_turn,
        "recent_sessions": hydrated_sessions,
        "counts": counts,
        "recent_done": recent_done,
        "in_progress": in_progress,
        "todo_items": todo_items,
        "blockers": blockers,
        "paused_items": paused_items,
        "paused_workstreams": ws_paused_names if not selected_ws else [],
        "decisions": decisions,
        "requirements": requirements,
        "superseded_requirements": superseded_reqs[:10],
        "next_steps": next_steps,
        "pending_confirmations": pending_confirmations,
        "unverified_reports": unverified_reports,
        "continuity_warnings": list(dict.fromkeys(warnings))[:10],
        "has_sufficient_info": has_info,
    }


def _build_resume_summary(
    *,
    in_progress: list[dict],
    blockers: list[dict],
    pending_confirmations: list[dict],
    todo_items: list[dict],
    ws_paused_names: list[str],
    last_turn: dict | None,
    has_info: bool,
) -> str:
    """确定性规则生成一句可核验的项目恢复摘要（严禁假百分比、预测工期或臆测）。"""
    if not has_info:
        return "暂未记录足够进度信息，可直接查看原始对话或添加一条待办。"
    parts: list[str] = []
    if in_progress:
        first_t = str(in_progress[0].get("title") or "").strip()[:36]
        if len(in_progress) == 1:
            parts.append(f"正在推进「{first_t}」")
        else:
            parts.append(f"正在推进「{first_t}」等 {len(in_progress)} 项任务")
    elif last_turn and last_turn.get("user"):
        snippet = " ".join(str(last_turn["user"].get("text") or "").split())[:34]
        if last_turn.get("unanswered"):
            parts.append(f"上次停在「{snippet}」（尚无 AI 回复）")
        else:
            parts.append(f"上次讨论到「{snippet}」")
    elif todo_items:
        parts.append(f"有 {len(todo_items)} 项待办等待开始")
    status_bits: list[str] = []
    if blockers:
        status_bits.append(f"{len(blockers)} 个阻塞事项")
    if pending_confirmations:
        status_bits.append(f"{len(pending_confirmations)} 项待你确认")
    if not in_progress and todo_items and last_turn:
        status_bits.append(f"{len(todo_items)} 项待处理")
    if status_bits:
        parts.append("目前还有 " + "、".join(status_bits))
    if ws_paused_names:
        parts.append("、".join(ws_paused_names[:3]) + " 已暂停")
    return "，".join(parts) + "。" if parts else "已记录项目上下文，可从下方待办或对话继续。"


def build_demo_payload() -> dict:
    """纯内存合成示例项目（完全隔离，不读不写任何真实 Vault 或 snapshots，供空库首次体验）。"""
    demo_proj = {
        "project_id": "demo_baiyu",
        "display_name": "白隅摄影工作室（示例）",
        "description": "制作黑白极简风格的作品集与预约官网（无需注册，手机号码直接预约）。",
        "status": "active",
        "archived": False,
        "is_auto": False,
        "is_demo": True,
        "session_count": 3,
        "workstream_count": 3,
        "sources": [{"path": "示例目录（未读取本机文件）", "session_count": 3}],
        "workstreams": [
            {"workstream_id": "demo_ws_design", "name": "视觉设计", "status": "completed", "archived": False},
            {"workstream_id": "demo_ws_book", "name": "预约功能", "status": "active", "archived": False},
            {"workstream_id": "demo_ws_photo", "name": "胶片归档研究", "status": "paused", "archived": False},
        ],
    }
    tasks = [
        {"task_id": "demo_t1", "title": "首页黑白极简排版", "status": "done", "priority": "normal", "workstream_id": "demo_ws_design", "workstream_name": "视觉设计", "revision": 2, "verification_status": "verified", "acceptance_status": "accepted", "user_confirmed": True, "source_agent": "user", "source_snapshot": "", "source_block": None, "updated_at": "2026-12-20T18:20:00Z"},
        {"task_id": "demo_t2", "title": "实现免注册预约日历", "status": "in_progress", "priority": "high", "workstream_id": "demo_ws_book", "workstream_name": "预约功能", "revision": 3, "verification_status": "unverified", "acceptance_status": "pending", "user_confirmed": False, "source_agent": "codex", "source_snapshot": "", "source_block": None, "updated_at": "2026-12-22T09:10:00Z"},
        {"task_id": "demo_t3", "title": "核对移动端时段按钮间距", "status": "todo", "priority": "normal", "workstream_id": "demo_ws_book", "workstream_name": "预约功能", "revision": 1, "verification_status": "unverified", "acceptance_status": "pending", "user_confirmed": False, "source_agent": "user", "source_snapshot": "", "source_block": None, "updated_at": "2026-12-22T09:30:00Z"},
        {"task_id": "demo_t4", "title": "短信提醒接口凭据未配置", "status": "blocked", "priority": "high", "blocked_reason": "缺少测试环境短信通道，预约成功页先展示本地确认编号", "workstream_id": "demo_ws_book", "workstream_name": "预约功能", "revision": 2, "verification_status": "unverified", "acceptance_status": "pending", "user_confirmed": False, "source_agent": "claude", "source_snapshot": "", "source_block": None, "updated_at": "2026-12-22T08:40:00Z"},
        {"task_id": "demo_t5", "title": "调研底片自动校色脚本", "status": "paused", "priority": "low", "workstream_id": "demo_ws_photo", "workstream_name": "胶片归档研究", "revision": 1, "verification_status": "unverified", "acceptance_status": "pending", "user_confirmed": False, "source_agent": "user", "source_snapshot": "", "source_block": None, "updated_at": "2026-12-18T14:00:00Z"},
    ]
    progress = [
        {"item_id": "demo_p1", "kind": "requirement", "content": "无需注册，客户仅填手机号与时间即可完成预约。", "review_status": "confirmed", "verification_status": "verified", "acceptance_status": "accepted", "origin": "user", "workstream_id": "demo_ws_book", "source_snapshot": "", "source_block": None, "is_quoted_or_pasted": False},
        {"item_id": "demo_p2", "kind": "decision", "content": "全站采用黑白极简影集式排版，仅在关键预约按钮使用高对比实心色。", "review_status": "confirmed", "verification_status": "verified", "acceptance_status": "accepted", "origin": "user", "workstream_id": "demo_ws_design", "source_snapshot": "", "source_block": None, "is_quoted_or_pasted": False},
        {"item_id": "demo_p3", "kind": "execution_report", "content": "AI 汇报：已完成全部上线与双端验证。", "review_status": "candidate", "verification_status": "partial", "acceptance_status": "pending", "origin": "agent", "workstream_id": "demo_ws_book", "confidence_note": "示例：AI 声称完成不等于已验收，请核对证据后再确认或驳回", "source_snapshot": "", "source_block": None, "is_quoted_or_pasted": False},
        {"item_id": "demo_p4", "kind": "next_step", "content": "完成预约日历日期禁用态，并在 390px 手机视口检查提交按钮位置。", "review_status": "confirmed", "verification_status": "unverified", "acceptance_status": "pending", "origin": "user", "workstream_id": "demo_ws_book", "source_snapshot": "", "source_block": None, "is_quoted_or_pasted": False},
    ]
    brief = (
        "# 项目工作交接 — 白隅摄影工作室（示例）\n\n"
        "> 示例数据：仅用于体验“交给另一个 AI 继续”流程，不会读取或写入你的真实 Vault。\n\n"
        "## 项目目标\n- 制作黑白极简风格的作品集与预约官网（无需注册，手机号码直接预约）。\n\n"
        "## 用户当前明确要求\n- [已确认] 无需注册，客户仅填手机号与时间即可完成预约。\n\n"
        "## 正在进行与阻塞\n- [进行中] 实现免注册预约日历\n- [阻塞] 短信提醒接口凭据未配置：预约成功页先展示本地确认编号\n\n"
        "## 待确认（未验证汇报）\n- [候选·未验证] AI 汇报：已完成全部上线与双端验证（请先核对后再当成事实）\n\n"
        "## 下一步已有计划\n- 完成预约日历日期禁用态，并在 390px 手机视口检查提交按钮位置。\n"
    )
    return {
        "is_demo": True,
        "empty_vault": False,
        "project": demo_proj,
        "workstream": None,
        "last_activity_at": "2026-12-22T09:30:00Z",
        "resume_summary": "正在推进「实现免注册预约日历」，目前还有 1 个阻塞事项、1 项待你确认，胶片归档研究 已暂停。",
        "last_turn": {
            "snapshot_id": "",
            "agent": "claude",
            "created_at": "2026-12-22T09:30:00Z",
            "user": {"block": 0, "text": "预约改成无需注册，先做日期选择，再核对手机端排版。", "truncated": False},
            "assistant": {"block": 1, "text": "好的，已拆解为预约日历与移动端核对两项待办，短信接口缺凭据暂标为阻塞。", "truncated": False},
            "unanswered": False,
        },
        "counts": {"sessions": 3, "workstreams": 3, "todo": 1, "in_progress": 1, "blocked": 1, "paused": 1, "done": 1, "cancelled": 0, "pending_review": 1},
        "in_progress": [tasks[1]],
        "todo_items": [tasks[2]],
        "blockers": [{"source_type": "task", "id": "demo_t4", "text": tasks[3]["blocked_reason"], "title": tasks[3]["title"], "workstream_name": "预约功能", "source_snapshot": "", "source_block": None}],
        "paused_items": [tasks[4]],
        "paused_workstreams": ["胶片归档研究"],
        "recent_done": [tasks[0]],
        "decisions": [progress[1]],
        "requirements": [progress[0]],
        "next_steps": [progress[3]],
        "pending_confirmations": [progress[2]],
        "tasks": tasks,
        "progress_items": progress,
        "continuity_warnings": [],
        "handoff_brief": brief,
        "has_sufficient_info": True,
    }
