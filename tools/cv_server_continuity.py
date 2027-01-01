"""v0.19.0 连续工作 / 项目中心 / 共享待办 / 需求追踪 / 项目交接 HTTP 路由处理器。"""
from __future__ import annotations

from cv_continuity_db import (
    ContinuityError,
    PolicyDeniedError,
    ProjectAmbiguityError,
    ProjectNotFoundError,
    RevisionConflictError,
    SchemaVersionTooNewError,
    UserConfirmedProtectedError,
)
from cv_server_common import _ServerCtx, _parse_int_arg


def _handle_err(h, exc: Exception):
    if isinstance(exc, ProjectAmbiguityError):
        return h._json({"error": str(exc), "candidates": exc.candidates}, 409)
    if isinstance(exc, (RevisionConflictError, SchemaVersionTooNewError)):
        return h._json({"error": str(exc)}, 409)
    if isinstance(exc, ProjectNotFoundError):
        return h._json({"error": str(exc)}, 404)
    if isinstance(exc, (UserConfirmedProtectedError, PolicyDeniedError)):
        return h._json({"error": str(exc)}, 403)
    if isinstance(exc, (ContinuityError, ValueError, TypeError)):
        return h._json({"error": str(exc)}, 400)
    raise exc


def _bool_q(raw, default: bool = False) -> bool:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return default


def _get_continue_projects(h, ctx: _ServerCtx, q: dict):
    import cv_resume as R
    try:
        items = R.list_resume_projects(ctx.vault, include_archived=_bool_q(q.get("archived")))
        h._json({"projects": items, "total": len(items)})
    except Exception as exc:
        _handle_err(h, exc)


def _get_continue_resume(h, ctx: _ServerCtx, q: dict):
    import cv_resume as R
    try:
        lim = _parse_int_arg(q.get("limit", 3) or 3, "limit", lo=1, hi=10)
        pref = str(q.get("project") or q.get("project_id") or "").strip() or None
        ws = str(q.get("workstream") or "").strip() or None
        res = R.build_resume_state(ctx.vault, pref, workstream_ref=ws, session_limit=lim)
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _get_projects_hub(h, ctx: _ServerCtx, q: dict):
    import cv_project_hub as PH
    try:
        items = PH.list_projects(
            ctx.vault,
            include_archived=_bool_q(q.get("archived")),
            include_auto=_bool_q(q.get("include_auto"), default=True),
            read_only=True,
        )
        suggestions = PH.suggest_worktree_links(ctx.vault) if _bool_q(q.get("suggestions"), default=False) else []
        h._json({"projects": items, "total": len(items), "worktree_suggestions": suggestions})
    except Exception as exc:
        _handle_err(h, exc)


def _get_projects_hub_detail(h, ctx: _ServerCtx, q: dict):
    import cv_project_hub as PH
    try:
        pref = str(q.get("project") or q.get("project_id") or "").strip()
        proj = PH.resolve_project_scope(ctx.vault, pref, read_only=True)
        hist = PH.list_link_history(ctx.vault, proj["project_id"], limit=30)
        suggestions = [
            s for s in PH.suggest_worktree_links(ctx.vault)
            if any(m["project_id"] == proj["project_id"] for m in s["projects"])
        ]
        h._json({"project": proj, "history": hist, "worktree_suggestions": suggestions})
    except Exception as exc:
        _handle_err(h, exc)


def _get_projects_merge_preview(h, ctx: _ServerCtx, q: dict):
    import cv_project_hub as PH
    try:
        src = str(q.get("source") or "").strip()
        dst = str(q.get("target") or "").strip()
        h._json(PH.preview_project_merge(ctx.vault, src, dst))
    except Exception as exc:
        _handle_err(h, exc)


def _get_tasks(h, ctx: _ServerCtx, q: dict):
    import cv_tasks as T
    try:
        lim = _parse_int_arg(q.get("limit", 100) or 100, "limit", lo=1, hi=200)
        items = T.list_tasks(
            ctx.vault,
            project_ref=str(q.get("project") or q.get("project_id") or "").strip() or None,
            workstream_ref=str(q.get("workstream") or "").strip() or None,
            status=str(q.get("status") or "").strip() or None,
            include_archived=_bool_q(q.get("archived")),
            limit=lim,
        )
        h._json({"tasks": items, "total": len(items)})
    except Exception as exc:
        _handle_err(h, exc)


def _get_tasks_history(h, ctx: _ServerCtx, q: dict):
    import cv_tasks as T
    try:
        tid = str(q.get("id") or q.get("task_id") or "").strip()
        if not tid:
            return h._json({"error": "缺少任务 ID"}, 400)
        lim = _parse_int_arg(q.get("limit", 50) or 50, "limit", lo=1, hi=200)
        h._json({"task_id": tid, "events": T.get_task_history(ctx.vault, tid, limit=lim)})
    except Exception as exc:
        _handle_err(h, exc)


def _get_progress(h, ctx: _ServerCtx, q: dict):
    import cv_progress as P
    try:
        pref = str(q.get("project") or q.get("project_id") or "").strip()
        if not pref:
            return h._json({"error": "缺少 project 参数"}, 400)
        kinds_raw = str(q.get("kind") or "").strip()
        kinds = [k.strip() for k in kinds_raw.split(",") if k.strip()] if kinds_raw else None
        lim = _parse_int_arg(q.get("limit", 100) or 100, "limit", lo=1, hi=300)
        items = P.list_progress_items(
            ctx.vault,
            project_ref=pref,
            workstream_ref=str(q.get("workstream") or "").strip() or None,
            kinds=kinds,
            review_status=str(q.get("review_status") or "").strip() or None,
            include_superseded=_bool_q(q.get("include_superseded")),
            include_rejected=_bool_q(q.get("include_rejected")),
            limit=lim,
        )
        # 附加来源存在性校验，缺失来源诚实标记
        for it in items:
            if it.get("source_snapshot"):
                it["source_check"] = P.verify_evidence_ref(ctx.vault, it["source_snapshot"], it.get("source_block"))
            else:
                it["source_check"] = {"status": "manual", "exists": False, "detail": "手动/文字记录"}
        h._json({"items": items, "total": len(items), "kind_labels": P.KIND_LABELS})
    except Exception as exc:
        _handle_err(h, exc)


def _get_progress_history(h, ctx: _ServerCtx, q: dict):
    import cv_progress as P
    try:
        iid = str(q.get("id") or q.get("item_id") or "").strip()
        if not iid:
            return h._json({"error": "缺少 item_id"}, 400)
        lim = _parse_int_arg(q.get("limit", 50) or 50, "limit", lo=1, hi=200)
        h._json({"item_id": iid, "events": P.get_progress_history(ctx.vault, iid, limit=lim)})
    except Exception as exc:
        _handle_err(h, exc)


def _get_continue_demo(h, ctx: _ServerCtx, q: dict):
    import cv_resume as R
    try:
        h._json(R.build_demo_payload())
    except Exception as exc:
        _handle_err(h, exc)


def _get_handoff_project_options(h, ctx: _ServerCtx, q: dict):
    """返回指定项目/工作线下可用于自定义精确交接的待办、需求/记录与最近证据块。"""
    import cv_progress as P
    import cv_resume as R
    import cv_tasks as T
    try:
        pref = str(q.get("project_id") or q.get("project") or "").strip()
        if not pref:
            return h._json({"error": "缺少 project_id 参数"}, 400)
        ws = str(q.get("workstream") or "").strip() or None
        st = R.build_resume_state(ctx.vault, pref, workstream_ref=ws, session_limit=3)
        proj = st["project"]
        if not proj:
            return h._json({"error": "未找到项目"}, 404)
        pid = proj["project_id"]
        tasks = T.list_tasks(ctx.vault, project_ref=pid, workstream_ref=ws, limit=120)
        items = P.list_progress_items(ctx.vault, project_ref=pid, workstream_ref=ws, include_superseded=False, limit=200)
        ev_blocks: list[dict] = []
        for s in st.get("recent_sessions") or []:
            sid = s.get("snapshot_id") or ""
            if not sid:
                continue
            for key in ("user", "assistant"):
                blk = s.get(key)
                if blk and isinstance(blk, dict) and blk.get("block") is not None:
                    ev_blocks.append({
                        "snapshot_id": sid,
                        "block": int(blk["block"]),
                        "role": key,
                        "agent": s.get("agent") or "",
                        "created_at": s.get("created_at") or "",
                        "preview": str(blk.get("text") or "")[:120],
                    })
        h._json({
            "project_id": pid,
            "project_name": proj["display_name"],
            "description": proj.get("description") or "",
            "workstreams": [w for w in proj.get("workstreams") or [] if not w.get("archived")],
            "workstream": st.get("workstream"),
            "tasks": [
                {
                    "task_id": t["task_id"],
                    "title": t["title"],
                    "status": t["status"],
                    "status_label": t["status_label"],
                    "workstream_name": t.get("workstream_name") or "",
                    "user_confirmed": bool(t.get("user_confirmed")),
                }
                for t in tasks
            ],
            "progress_items": [
                {
                    "item_id": it["item_id"],
                    "kind": it["kind"],
                    "kind_label": it["kind_label"],
                    "review_status": it["review_status"],
                    "content": it["content"][:160],
                    "workstream_name": it.get("workstream_name") or "",
                }
                for it in items
            ],
            "evidence_blocks": ev_blocks[:12],
        })
    except Exception as exc:
        _handle_err(h, exc)


def _get_handoff_project(h, ctx: _ServerCtx, q: dict):
    import cv_handoff_project as HP
    try:
        pref = str(q.get("project_id") or q.get("project") or "").strip()
        bt = _parse_int_arg(q.get("budget_tokens", 4000) or 4000, "budget_tokens", lo=200, hi=32000)
        res = HP.build_project_handoff(
            ctx.vault,
            pref,
            workstream_ref=str(q.get("workstream") or "").strip() or None,
            task_id=str(q.get("task_id") or "").strip() or None,
            confirmed_only=_bool_q(q.get("confirmed_only")),
            include_unverified=_bool_q(q.get("include_unverified"), default=True),
            include_memories=_bool_q(q.get("include_memories"), default=True),
            budget_tokens=bt,
            redact=_bool_q(q.get("redact"), default=True),
            fmt=str(q.get("format") or "markdown"),
        )
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _get_ops_mcp_policy(h, ctx: _ServerCtx, q: dict):
    import cv_mcp_policy as MP
    try:
        h._json(MP.get_mcp_policy(ctx.vault))
    except Exception as exc:
        _handle_err(h, exc)


# ---------------- v0.20.0 自动工作追踪路由 ----------------

def _get_autotrack_settings(h, ctx: _ServerCtx, q: dict):
    import cv_autotrack as AT
    try:
        h._json(AT.get_autotrack_settings(ctx.vault))
    except Exception as exc:
        _handle_err(h, exc)


def _get_autotrack_digest(h, ctx: _ServerCtx, q: dict):
    import cv_autotrack as AT
    try:
        pid = str(q.get("project_id") or q.get("project") or "").strip() or None
        ws = str(q.get("workstream_id") or q.get("workstream") or "").strip() or None
        h._json(AT.get_autotrack_digest(ctx.vault, project_id=pid, workstream_id=ws))
    except Exception as exc:
        _handle_err(h, exc)


def _get_autotrack_events(h, ctx: _ServerCtx, q: dict):
    import cv_autotrack as AT
    try:
        lim = _parse_int_arg(q.get("limit", 80) or 80, "limit", lo=1, hi=500)
        off = _parse_int_arg(q.get("offset", 0) or 0, "offset", lo=0, hi=50000)
        h._json(AT.list_work_events(
            ctx.vault,
            project_id=str(q.get("project_id") or q.get("project") or "").strip() or None,
            workstream_id=str(q.get("workstream_id") or q.get("workstream") or "").strip() or None,
            agent=str(q.get("agent") or "").strip() or None,
            event_type=str(q.get("event_type") or "").strip() or None,
            review_status=str(q.get("review_status") or "").strip() or None,
            conflict_only=_bool_q(q.get("conflict_only")),
            since=str(q.get("since") or "").strip() or None,
            aggregate=_bool_q(q.get("aggregate"), default=True),
            limit=lim,
            offset=off,
        ))
    except Exception as exc:
        _handle_err(h, exc)


def _get_autotrack_evidence(h, ctx: _ServerCtx, q: dict):
    import cv_autotrack as AT
    try:
        eid = str(q.get("event_id") or q.get("id") or "").strip()
        if not eid:
            return h._json({"error": "缺少 event_id 参数"}, 400)
        h._json(AT.get_work_event_evidence(ctx.vault, eid))
    except Exception as exc:
        _handle_err(h, exc)


def _get_autotrack_undo_log(h, ctx: _ServerCtx, q: dict):
    import cv_autotrack as AT
    try:
        lim = _parse_int_arg(q.get("limit", 30) or 30, "limit", lo=1, hi=100)
        pid = str(q.get("project_id") or q.get("project") or "").strip() or None
        items = AT.list_undo_log(ctx.vault, project_id=pid, limit=lim)
        h._json({"items": items, "total": len(items)})
    except Exception as exc:
        _handle_err(h, exc)


def _get_autotrack_corrections(h, ctx: _ServerCtx, q: dict):
    import cv_autotrack as AT
    try:
        pid = str(q.get("project_id") or q.get("project") or "").strip() or None
        items = AT.list_corrections(ctx.vault, project_id=pid)
        h._json({"items": items, "total": len(items)})
    except Exception as exc:
        _handle_err(h, exc)


def _get_autotrack_backfill_estimate(h, ctx: _ServerCtx, q: dict):
    import cv_autotrack as AT
    try:
        scope = str(q.get("scope") or "7d").strip()
        pid = str(q.get("project_id") or q.get("project") or "").strip() or None
        h._json(AT.estimate_backfill(ctx.vault, scope=scope, project_ref=pid))
    except Exception as exc:
        _handle_err(h, exc)


# ---------------- POST 处理器 ----------------

def _post_proj_create(h, ctx: _ServerCtx, body: dict):
    import cv_project_hub as PH
    try:
        with ctx._write_lock:
            res = PH.create_project(
                ctx.vault,
                str(body.get("name") or body.get("display_name") or ""),
                description=str(body.get("description") or ""),
                paths=body.get("paths") if isinstance(body.get("paths"), list) else None,
                aliases=body.get("aliases") if isinstance(body.get("aliases"), list) else None,
                workstreams=body.get("workstreams") if isinstance(body.get("workstreams"), list) else None,
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_proj_update(h, ctx: _ServerCtx, body: dict):
    import cv_project_hub as PH
    try:
        with ctx._write_lock:
            res = PH.update_project(
                ctx.vault,
                str(body.get("project_id") or body.get("project") or ""),
                display_name=body.get("display_name"),
                description=body.get("description"),
                status=body.get("status"),
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_proj_archive(h, ctx: _ServerCtx, body: dict):
    import cv_project_hub as PH
    try:
        with ctx._write_lock:
            res = PH.archive_project(
                ctx.vault,
                str(body.get("project_id") or body.get("project") or ""),
                archived=bool(body.get("archived", True)),
                reason=str(body.get("reason") or ""),
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_proj_link(h, ctx: _ServerCtx, body: dict):
    import cv_project_hub as PH
    try:
        with ctx._write_lock:
            res = PH.link_project_path(
                ctx.vault,
                str(body.get("project_id") or body.get("project") or ""),
                str(body.get("path") or ""),
                workstream_ref=str(body.get("workstream") or body.get("workstream_id") or ""),
                note=str(body.get("note") or ""),
                basis=str(body.get("basis") or "manual"),
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_proj_unlink(h, ctx: _ServerCtx, body: dict):
    import cv_project_hub as PH
    try:
        with ctx._write_lock:
            res = PH.unlink_project_path(
                ctx.vault,
                str(body.get("project_id") or body.get("project") or ""),
                str(body.get("path") or ""),
                note=str(body.get("note") or ""),
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_proj_relocate(h, ctx: _ServerCtx, body: dict):
    import cv_project_hub as PH
    try:
        with ctx._write_lock:
            res = PH.relocate_project_path(
                ctx.vault,
                str(body.get("project_id") or body.get("project") or ""),
                str(body.get("old_path") or ""),
                str(body.get("new_path") or ""),
                note=str(body.get("note") or ""),
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_proj_alias_add(h, ctx: _ServerCtx, body: dict):
    import cv_project_hub as PH
    try:
        with ctx._write_lock:
            res = PH.add_project_alias(
                ctx.vault,
                str(body.get("project_id") or body.get("project") or ""),
                str(body.get("alias") or ""),
                confirmed=bool(body.get("confirmed", True)),
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_proj_alias_remove(h, ctx: _ServerCtx, body: dict):
    import cv_project_hub as PH
    try:
        with ctx._write_lock:
            res = PH.remove_project_alias(
                ctx.vault,
                str(body.get("project_id") or body.get("project") or ""),
                str(body.get("alias_id") or ""),
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_ws_create(h, ctx: _ServerCtx, body: dict):
    import cv_project_hub as PH
    try:
        with ctx._write_lock:
            res = PH.create_workstream(
                ctx.vault,
                str(body.get("project_id") or body.get("project") or ""),
                str(body.get("name") or ""),
                description=str(body.get("description") or ""),
                status=str(body.get("status") or "active"),
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_ws_update(h, ctx: _ServerCtx, body: dict):
    import cv_project_hub as PH
    try:
        with ctx._write_lock:
            res = PH.update_workstream(
                ctx.vault,
                str(body.get("workstream_id") or ""),
                name=body.get("name"),
                description=body.get("description"),
                status=body.get("status"),
                archived=body.get("archived"),
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_proj_merge(h, ctx: _ServerCtx, body: dict):
    import cv_project_hub as PH
    try:
        if not bool(body.get("confirm", False)):
            return h._json({"error": "合并项目需要显式 confirm=true，请先查看合并预览"}, 400)
        with ctx._write_lock:
            res = PH.merge_projects(ctx.vault, str(body.get("source") or ""), str(body.get("target") or ""))
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_proj_undo(h, ctx: _ServerCtx, body: dict):
    import cv_project_hub as PH
    try:
        ev_id = _parse_int_arg(body.get("event_id"), "event_id", lo=1)
        with ctx._write_lock:
            res = PH.undo_link_event(ctx.vault, ev_id)
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_task_create(h, ctx: _ServerCtx, body: dict):
    import cv_tasks as T
    try:
        with ctx._write_lock:
            res = T.create_task(
                ctx.vault,
                str(body.get("project_id") or body.get("project") or ""),
                str(body.get("title") or ""),
                workstream_ref=str(body.get("workstream") or body.get("workstream_id") or ""),
                description=str(body.get("description") or ""),
                status=str(body.get("status") or "todo"),
                priority=str(body.get("priority") or "normal"),
                blocked_reason=str(body.get("blocked_reason") or ""),
                source_agent=str(body.get("source_agent") or "user"),
                source_snapshot=str(body.get("source_snapshot") or ""),
                source_block=body.get("source_block"),
                source_kind=str(body.get("source_kind") or "manual"),
                evidence_refs=body.get("evidence_refs") if isinstance(body.get("evidence_refs"), list) else None,
                idempotency_key=str(body.get("idempotency_key") or ""),
                user_confirmed=bool(body.get("user_confirmed", False)),
                actor="user",
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_task_update(h, ctx: _ServerCtx, body: dict):
    import cv_tasks as T
    try:
        with ctx._write_lock:
            res = T.update_task(
                ctx.vault,
                str(body.get("task_id") or body.get("id") or ""),
                expected_revision=body.get("expected_revision"),
                title=body.get("title"),
                description=body.get("description"),
                status=body.get("status"),
                priority=body.get("priority"),
                blocked_reason=body.get("blocked_reason"),
                workstream_ref=body.get("workstream") if "workstream" in body else body.get("workstream_id"),
                verification_status=body.get("verification_status"),
                acceptance_status=body.get("acceptance_status"),
                user_confirmed=body.get("user_confirmed"),
                evidence_refs_add=body.get("evidence_refs_add"),
                note=str(body.get("note") or ""),
                actor="user",
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_task_done(h, ctx: _ServerCtx, body: dict):
    body = {**body, "status": "done"}
    return _post_task_update(h, ctx, body)


def _post_task_reopen(h, ctx: _ServerCtx, body: dict):
    import cv_tasks as T
    try:
        with ctx._write_lock:
            res = T.update_task(
                ctx.vault,
                str(body.get("task_id") or body.get("id") or ""),
                expected_revision=body.get("expected_revision"),
                status=str(body.get("status") or "todo"),
                note=str(body.get("note") or "重新打开任务"),
                actor="user",
                action="reopen",
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_task_from_evidence(h, ctx: _ServerCtx, body: dict):
    import cv_tasks as T
    try:
        blk = _parse_int_arg(body.get("block"), "block", lo=0)
        with ctx._write_lock:
            res = T.create_task_from_evidence(
                ctx.vault,
                str(body.get("project_id") or body.get("project") or ""),
                str(body.get("snapshot_id") or ""),
                blk,
                title=body.get("title"),
                workstream_ref=str(body.get("workstream") or body.get("workstream_id") or ""),
                priority=str(body.get("priority") or "normal"),
                actor="user",
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_task_link_req(h, ctx: _ServerCtx, body: dict):
    import cv_tasks as T
    try:
        with ctx._write_lock:
            res = T.link_task_requirement(
                ctx.vault,
                str(body.get("task_id") or ""),
                str(body.get("item_id") or ""),
                actor="user",
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_progress_add(h, ctx: _ServerCtx, body: dict):
    import cv_progress as P
    try:
        blk = body.get("source_block")
        blk_i = None if blk in (None, "") else _parse_int_arg(blk, "source_block", lo=0)
        with ctx._write_lock:
            res = P.add_progress_item(
                ctx.vault,
                str(body.get("project_id") or body.get("project") or ""),
                str(body.get("kind") or "requirement"),
                str(body.get("content") or ""),
                workstream_ref=str(body.get("workstream") or body.get("workstream_id") or ""),
                task_id=str(body.get("task_id") or ""),
                excerpt=str(body.get("excerpt") or ""),
                origin="user",
                review_status=body.get("review_status"),
                verification_status=str(body.get("verification_status") or "unverified"),
                acceptance_status=str(body.get("acceptance_status") or "pending"),
                supersedes_id=str(body.get("supersedes_id") or ""),
                source_agent="user",
                source_snapshot=str(body.get("source_snapshot") or ""),
                source_block=blk_i,
                actor="user",
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_progress_review(h, ctx: _ServerCtx, body: dict):
    import cv_progress as P
    try:
        with ctx._write_lock:
            res = P.review_progress_item(
                ctx.vault,
                str(body.get("item_id") or body.get("id") or ""),
                str(body.get("action") or ""),
                note=str(body.get("note") or ""),
                verification_status=body.get("verification_status"),
                acceptance_status=body.get("acceptance_status"),
                actor="user",
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_progress_extract(h, ctx: _ServerCtx, body: dict):
    import cv_progress as P
    try:
        lim = _parse_int_arg(body.get("limit_snapshots", 5) or 5, "limit_snapshots", lo=1, hi=20)
        with ctx._write_lock:
            res = P.extract_progress_candidates(
                ctx.vault,
                str(body.get("project_id") or body.get("project") or ""),
                workstream_ref=str(body.get("workstream") or body.get("workstream_id") or ""),
                limit_snapshots=lim,
                rebuild_auto=bool(body.get("rebuild_auto", False)),
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_handoff_project(h, ctx: _ServerCtx, body: dict):
    import cv_handoff_project as HP
    try:
        bt = _parse_int_arg(body.get("budget_tokens", 4000) or 4000, "budget_tokens", lo=200, hi=32000)
        inc_goal = body.get("include_goal") if "include_goal" in body else None
        if inc_goal is not None:
            inc_goal = bool(inc_goal)
        inc_secs = body.get("include_sections") if "include_sections" in body else None
        sel_t = body.get("selected_task_ids") if "selected_task_ids" in body else None
        sel_i = body.get("selected_item_ids") if "selected_item_ids" in body else None
        sel_e = body.get("selected_evidence") if "selected_evidence" in body else None
        res = HP.build_project_handoff(
            ctx.vault,
            str(body.get("project_id") or body.get("project") or ""),
            workstream_ref=str(body.get("workstream") or body.get("workstream_id") or "").strip() or None,
            task_id=str(body.get("task_id") or "").strip() or None,
            confirmed_only=bool(body.get("confirmed_only", False)),
            include_unverified=bool(body.get("include_unverified", True)),
            include_memories=bool(body.get("include_memories", True)),
            include_goal=inc_goal,
            include_sections=inc_secs,
            selected_task_ids=sel_t,
            selected_item_ids=sel_i,
            selected_evidence=sel_e,
            scope_mode=str(body.get("scope_mode") or "").strip() or None,
            budget_tokens=bt,
            redact=bool(body.get("redact", True)),
            fmt=str(body.get("format") or "markdown"),
        )
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_ops_mcp_policy(h, ctx: _ServerCtx, body: dict):
    import cv_mcp_policy as MP
    try:
        with ctx._write_lock:
            res = MP.set_mcp_policy(
                ctx.vault,
                write_mode=body.get("write_mode"),
                allowed_projects=body.get("allowed_projects") if "allowed_projects" in body else None,
            )
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_autotrack_settings(h, ctx: _ServerCtx, body: dict):
    import cv_autotrack as AT
    try:
        with ctx._write_lock:
            res = AT.update_autotrack_settings(
                ctx.vault,
                mode=body.get("mode") if "mode" in body else None,
                paused=bool(body["paused"]) if "paused" in body else None,
                enabled_projects=body.get("enabled_projects") if "enabled_projects" in body else None,
                disabled_projects=body.get("disabled_projects") if "disabled_projects" in body else None,
                invite_dismissed=bool(body["invite_dismissed"]) if "invite_dismissed" in body else None,
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_autotrack_pause(h, ctx: _ServerCtx, body: dict):
    import cv_autotrack as AT
    try:
        with ctx._write_lock:
            res = AT.update_autotrack_settings(ctx.vault, paused=bool(body.get("paused", True)))
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_autotrack_review(h, ctx: _ServerCtx, body: dict):
    import cv_autotrack as AT
    try:
        eid = str(body.get("event_id") or "").strip()
        if not eid:
            return h._json({"error": "缺少 event_id"}, 400)
        with ctx._write_lock:
            res = AT.review_work_event(
                ctx.vault,
                eid,
                str(body.get("action") or ""),
                target_task_id=str(body.get("target_task_id") or ""),
                workstream_id=str(body.get("workstream_id") or ""),
                title=str(body.get("title") or ""),
                note=str(body.get("note") or ""),
                expected_user_modified_at=body.get("expected_user_modified_at") if "expected_user_modified_at" in body else None,
                expected_task_revision=body.get("expected_task_revision") if "expected_task_revision" in body else None,
            )
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_autotrack_batch_review(h, ctx: _ServerCtx, body: dict):
    import cv_autotrack as AT
    try:
        ids = body.get("event_ids") if isinstance(body.get("event_ids"), list) else []
        with ctx._write_lock:
            res = AT.batch_review_events(ctx.vault, ids, str(body.get("action") or ""))
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_autotrack_undo(h, ctx: _ServerCtx, body: dict):
    import cv_autotrack as AT
    try:
        uid = _parse_int_arg(body.get("undo_id"), "undo_id", lo=1)
        with ctx._write_lock:
            res = AT.undo_autotrack(ctx.vault, uid)
            ctx.cache.clear()
        code = 409 if res.get("conflict") else (200 if res.get("ok") else 400)
        h._json(res, code)
    except Exception as exc:
        _handle_err(h, exc)


def _post_autotrack_clear(h, ctx: _ServerCtx, body: dict):
    import cv_autotrack as AT
    try:
        if not bool(body.get("confirm", False)):
            return h._json({"error": "清除派生候选需要显式 confirm=true（不会影响原始快照与已确认待办）"}, 400)
        pid = str(body.get("project_id") or "").strip() or None
        keep_conf = bool(body.get("keep_confirmed", True))
        inc_rej = bool(body.get("include_rejected", False))
        with ctx._write_lock:
            res = AT.clear_derived_data(ctx.vault, project_id=pid, keep_confirmed=keep_conf, include_rejected=inc_rej)
            ctx.cache.clear()
        h._json({"ok": True, **res})
    except Exception as exc:
        _handle_err(h, exc)


def _post_autotrack_backfill(h, ctx: _ServerCtx, body: dict):
    import cv_autotrack as AT
    try:
        scope = str(body.get("scope") or "7d").strip()
        pid = str(body.get("project_id") or body.get("project") or "").strip() or None
        lim = _parse_int_arg(body.get("limit", 50) or 50, "limit", lo=1, hi=500)
        with ctx._write_lock:
            res = AT.enqueue_backfill(ctx.vault, scope=scope, project_ref=pid, limit=lim)
            if body.get("process_now"):
                proc = AT.process_queue_batch(ctx.vault, max_items=min(lim, 20), yield_sec=0.0)
                res["processed"] = proc
            ctx.cache.clear()
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_autotrack_correction_delete(h, ctx: _ServerCtx, body: dict):
    import cv_autotrack as AT
    try:
        cid = str(body.get("corr_id") or "").strip()
        if not cid:
            return h._json({"error": "缺少 corr_id"}, 400)
        with ctx._write_lock:
            res = AT.delete_correction(ctx.vault, cid)
        h._json(res)
    except Exception as exc:
        _handle_err(h, exc)


def _post_autotrack_process_now(h, ctx: _ServerCtx, body: dict):
    import cv_autotrack as AT
    try:
        lim = _parse_int_arg(body.get("max_items", 5) or 5, "max_items", lo=1, hi=25)
        with ctx._write_lock:
            res = AT.process_queue_batch(ctx.vault, max_items=lim, yield_sec=0.0)
            ctx.cache.clear()
        h._json({"ok": True, **res})
    except Exception as exc:
        _handle_err(h, exc)


# ---------------- v0.20.x Antigravity 自动续接 / 侧边栏聚合路由 ----------------

def _norm_ws_list(raw) -> list[str]:
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        s = str(item or "").strip()
        if s:
            out.append(s)
    return out


_GENERIC_HOME_SUBDIRS = frozenset({
    "downloads", "download", "desktop", "documents", "my documents",
    "pictures", "photos", "music", "videos", "movies", "public", "templates",
    "onedrive", "icloud drive", "dropbox", "google drive",
    "tmp", "temp", "scratch",
    "下载", "桌面", "文档", "图片", "音乐", "视频",
})

_GENERIC_EXACT_DIRS = frozenset({
    "/", "/tmp", "/var/tmp", "/home", "/users", "/root",
    "c:/users", "c:/users/public", "c:/windows", "c:/windows/temp",
})

_GENERIC_TAIL_DIRS = frozenset({
    "default-workspace", "default_workspace", "scratch", "playground",
})

_CODE_REPO_MARKERS = (
    ".git",
    ".hg",
    ".svn",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "package.json",
    "Cargo.toml",
    "go.mod",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "CMakeLists.txt",
    "composer.json",
    "Gemfile",
    "mix.exs",
    "pubspec.yaml",
    "Makefile",
)


def _is_generic_workspace_path(path_str: str) -> bool:
    """判断路径是否为通用临时/非项目目录（如 Downloads、Desktop、default-workspace、主目录、盘符根等）。"""
    import re
    import tempfile
    from pathlib import Path
    from cv_continuity_db import normalize_path

    np = normalize_path(path_str).rstrip("/")
    if not np:
        return True
    # Windows 盘符根目录，如 c: / d:
    if re.fullmatch(r"[a-z]:", np):
        return True
    # UNC 共享根目录，如 //server/share
    if np.startswith("//") and len([p for p in np[2:].split("/") if p]) <= 2:
        return True
    if np in _GENERIC_EXACT_DIRS:
        return True
    tail = np.rsplit("/", 1)[-1].lower()
    if tail in _GENERIC_TAIL_DIRS:
        return True
    # 任意用户的 home 目录或其直属通用目录（Downloads / Desktop / Documents 等）
    m = re.fullmatch(r"(?:[a-z]:)?/(?:users|home)/([^/]+)(?:/([^/]+))?", np)
    if m:
        sub = (m.group(2) or "").lower()
        if not sub or sub in _GENERIC_HOME_SUBDIRS:
            return True
    # 磁盘根目录下的直属 Downloads / Temp（如 e:/downloads）
    m_root = re.fullmatch(r"[a-z]:/([^/]+)", np)
    if m_root and m_root.group(1).lower() in ("downloads", "download", "temp", "tmp"):
        return True
    # 对比当前机器的真实 home 与 temp 目录
    try:
        home_np = normalize_path(str(Path.home())).rstrip("/")
        if np == home_np:
            return True
        if "/" in np and np.rsplit("/", 1)[0] == home_np:
            if np.rsplit("/", 1)[1].lower() in _GENERIC_HOME_SUBDIRS:
                return True
    except Exception:
        pass
    try:
        tmp_np = normalize_path(str(tempfile.gettempdir())).rstrip("/")
        if tmp_np and np == tmp_np:
            return True
    except Exception:
        pass
    return False


def _is_code_repo_workspace(path_str: str) -> bool:
    """判断路径是否为本机真实存在且具备代码仓库根标记（.git/pyproject.toml/package.json 等）的非杂烩目录。"""
    from pathlib import Path

    raw = str(path_str or "").strip()
    if not raw or _is_generic_workspace_path(raw):
        return False
    try:
        p = Path(raw)
        if not p.is_dir():
            return False
        for marker in _CODE_REPO_MARKERS:
            if (p / marker).exists():
                return True
    except OSError:
        return False
    return False


def _match_project_by_workspace(
    vault,
    workspace_paths: list[str],
    *,
    allow_auto: bool = True,
    allow_auto_repos: bool = False,
) -> dict | None:
    """按 workspace_paths 顺序匹配项目。

    优先级：已建档项目（is_auto=False） > 代码仓库自动项目（allow_auto_repos=True 且命中仓库根标记）
    > 普通自动项目（仅当 allow_auto=True 且非杂烩目录）。
    """
    import cv_project_hub as PH
    from cv_continuity_db import normalize_path

    candidates = _norm_ws_list(workspace_paths)
    if not candidates:
        return None
    need_auto = bool(allow_auto or allow_auto_repos)
    projects = PH.list_projects(
        vault,
        include_archived=False,
        include_auto=need_auto,
        read_only=True,
    )
    if not projects:
        return None
    norm_to_projs: dict[str, list[dict]] = {}
    for proj in projects:
        if not need_auto and proj.get("is_auto"):
            continue
        for np in PH.project_norm_paths(proj):
            if np:
                norm_to_projs.setdefault(np, []).append(proj)
    for ws in candidates:
        q_norm = normalize_path(ws)
        hits = norm_to_projs.get(q_norm) or []
        if not hits:
            continue
        is_generic = _is_generic_workspace_path(ws)
        allow_ws_auto = (allow_auto and not is_generic) or (allow_auto_repos and _is_code_repo_workspace(ws))
        # 优先已持久化管理的项目（is_auto=False）；通用杂烩目录禁止回退到 auto 项目
        eligible = [p for p in hits if (not p.get("is_auto")) or allow_ws_auto]
        if eligible:
            hits_sorted = sorted(eligible, key=lambda p: (1 if p.get("is_auto") else 0, p.get("display_name") or ""))
            return hits_sorted[0]

    # 二次兜底：若在项目子目录打开工作区，按最长父路径前缀匹配已建档项目；
    # 若未命中已建档父项目且启用 allow_auto_repos，仅对具备真实代码仓库根标记的父目录允许匹配
    for ws in candidates:
        if _is_generic_workspace_path(ws):
            continue
        q_norm = normalize_path(ws).rstrip("/")
        if not q_norm:
            continue
        reg_parent_hits: list[tuple[int, str, dict]] = []
        repo_parent_hits: list[tuple[int, str, dict]] = []
        for np, projs in norm_to_projs.items():
            base = np.rstrip("/")
            if not base or _is_generic_workspace_path(base):
                continue
            if q_norm.startswith(base + "/"):
                reg_here = [p for p in projs if not p.get("is_auto")]
                for p in reg_here:
                    reg_parent_hits.append((len(base), p.get("display_name") or "", p))
                if allow_auto_repos and not reg_here and _is_code_repo_workspace(base):
                    for p in projs:
                        if p.get("is_auto"):
                            repo_parent_hits.append((len(base), p.get("display_name") or "", p))
        if reg_parent_hits:
            reg_parent_hits.sort(key=lambda item: (-item[0], item[1]))
            return reg_parent_hits[0][2]
        if repo_parent_hits:
            repo_parent_hits.sort(key=lambda item: (-item[0], item[1]))
            return repo_parent_hits[0][2]
    return None


def _uri_to_local_path(uri: str) -> str:
    """将 Antigravity file:// URI 还原为本地路径字符串。"""
    from urllib.parse import unquote

    u = str(uri or "").strip()
    if not u:
        return ""
    if u.lower().startswith("file://"):
        p = unquote(u[7:])
        if len(p) >= 3 and p[0] == "/" and p[2] == ":":
            p = p[1:]
        return p
    return u


def _load_antigravity_projects() -> list[dict]:
    """读取 Antigravity 原生左侧栏项目注册表（~/.gemini/config/projects/*.json）。

    自动排除已归档项、内置 sidecar 插件项（含 sidecar 字段）以及无有效目录资源的空壳项。
    """
    import json
    from pathlib import Path
    from cv_continuity_db import normalize_path
    from cv_core import cv_mod as _cv

    try:
        home_p = Path(_cv().HOME)
    except Exception:
        home_p = Path.home()
    proj_dir = home_p / ".gemini" / "config" / "projects"
    if not proj_dir.is_dir():
        return []

    out: list[dict] = []
    for jf in sorted(proj_dir.glob("*.json")):
        try:
            obj = json.loads(jf.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        if not isinstance(obj, dict):
            continue
        pid = str(obj.get("id") or "").strip()
        if not pid or obj.get("archived") or obj.get("sidecar"):
            continue
        resources = (obj.get("projectResources") or {}).get("resources") or []
        if not isinstance(resources, list):
            continue
        raw_paths: list[str] = []
        norm_paths: list[str] = []
        seen: set[str] = set()
        for res in resources:
            if not isinstance(res, dict):
                continue
            uri = res.get("folderUri") or (res.get("gitFolder") or {}).get("folderUri") or ""
            lp = _uri_to_local_path(uri)
            if not lp or _is_generic_workspace_path(lp):
                continue
            np = normalize_path(lp).rstrip("/")
            if np and np not in seen:
                seen.add(np)
                raw_paths.append(lp)
                norm_paths.append(np)
        if not norm_paths:
            continue
        name = str(obj.get("name") or "").strip() or Path(raw_paths[0]).name or pid
        out.append({
            "id": pid,
            "name": name,
            "raw_paths": raw_paths,
            "norm_paths": norm_paths,
        })
    return out


def _read_agy_conv_project_id(conversation_id: str) -> str:
    """轻量只读读取 Antigravity 会话 .db 的 field 18 project_id（含 outside-of-project 判定）。"""
    import sqlite3
    from pathlib import Path
    from cv_antigravity_pb import _pb_decode
    from cv_core import cv_mod as _cv

    cid = str(conversation_id or "").strip()
    if not cid:
        return ""
    try:
        cid = _validate_agy_conversation_id(cid)
        home_p = Path(_cv().HOME)
    except Exception:
        return ""
    dbp = home_p / ".gemini" / "antigravity" / "conversations" / f"{cid}.db"
    if not dbp.is_file():
        return ""
    conn = None
    try:
        conn = sqlite3.connect(f"{dbp.resolve().as_uri()}?mode=ro", uri=True, timeout=1)
        row = conn.execute("SELECT data FROM trajectory_metadata_blob WHERE id='main'").fetchone()
        if row and row[0]:
            fields, _ = _pb_decode(bytes(row[0]))
            for raw_pid in fields.get((18, 2), []):
                val = raw_pid.decode("utf-8", "ignore").strip()
                if val:
                    return val
    except Exception:
        return ""
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return ""


def _match_antigravity_project(workspace_paths: list[str], agy_project_id: str = "") -> dict | None:
    """按 agy_project_id 或 workspace_paths 匹配 Antigravity 原生项目。"""
    from cv_continuity_db import normalize_path

    pid = str(agy_project_id or "").strip().lower()
    if pid == "outside-of-project":
        return None
    agy_projs = _load_antigravity_projects()
    if not agy_projs:
        return None
    if pid:
        for ap in agy_projs:
            if ap["id"].lower() == pid:
                return ap

    candidates = _norm_ws_list(workspace_paths)
    if not candidates:
        return None
    # 1. 精确路径匹配
    for ws in candidates:
        if _is_generic_workspace_path(ws):
            continue
        q_norm = normalize_path(ws).rstrip("/")
        if not q_norm:
            continue
        for ap in agy_projs:
            if q_norm in ap["norm_paths"]:
                return ap
    # 2. 子目录最长父路径前缀匹配
    for ws in candidates:
        if _is_generic_workspace_path(ws):
            continue
        q_norm = normalize_path(ws).rstrip("/")
        if not q_norm:
            continue
        parent_hits: list[tuple[int, str, dict]] = []
        for ap in agy_projs:
            for base in ap["norm_paths"]:
                if base and q_norm.startswith(base + "/"):
                    parent_hits.append((len(base), ap["name"], ap))
        if parent_hits:
            parent_hits.sort(key=lambda item: (-item[0], item[1]))
            return parent_hits[0][2]
    return None


def _resolve_agy_workspace_project(
    vault,
    workspace_paths: list[str],
    *,
    agy_project_id: str = "",
    conversation_id: str = "",
) -> dict:
    """统一解析 Antigravity 会话归属项目。

    优先级：
    0. outside-of-project 显式项目外自由对话 -> 拦截不匹配
    1. Vault 已建档项目（is_auto=False）
    2. Antigravity 原生项目（~/.gemini/config/projects/*.json，按 projectId 优先、其次目录匹配）
    3. 本机代码仓库兜底（.git / pyproject.toml / package.json 等标记）
    """
    ws_list = _norm_ws_list(workspace_paths)
    eff_pid = str(agy_project_id or "").strip()
    if not eff_pid and conversation_id:
        eff_pid = _read_agy_conv_project_id(conversation_id)
    if eff_pid.lower() == "outside-of-project":
        return {
            "project": None,
            "display_name": None,
            "match_kind": "none",
            "is_auto": False,
            "outside_of_project": True,
            "agy_project": None,
            "effective_ws_paths": ws_list,
        }

    # 1. Vault 显式建档项目最高优先
    reg_proj = _match_project_by_workspace(vault, ws_list, allow_auto=False, allow_auto_repos=False)
    if reg_proj is not None:
        return {
            "project": reg_proj,
            "display_name": reg_proj["display_name"],
            "match_kind": "registered",
            "is_auto": False,
            "outside_of_project": False,
            "agy_project": None,
            "effective_ws_paths": ws_list,
        }

    # 2. Antigravity 原生项目注册表（覆盖 COLING、论文项目、IsoDA 等全部左侧栏项目）
    agy_proj = _match_antigravity_project(ws_list, eff_pid)
    if agy_proj is not None:
        search_paths = _norm_ws_list([*(agy_proj.get("raw_paths") or []), *ws_list])
        reg_via_agy = _match_project_by_workspace(vault, search_paths, allow_auto=False, allow_auto_repos=False)
        if reg_via_agy is not None:
            return {
                "project": reg_via_agy,
                "display_name": reg_via_agy["display_name"],
                "match_kind": "registered",
                "is_auto": False,
                "outside_of_project": False,
                "agy_project": agy_proj,
                "effective_ws_paths": search_paths,
            }
        auto_via_agy = _match_project_by_workspace(vault, search_paths, allow_auto=True, allow_auto_repos=False)
        return {
            "project": auto_via_agy,
            "display_name": agy_proj["name"] or (auto_via_agy["display_name"] if auto_via_agy else None),
            "match_kind": "antigravity_project",
            "is_auto": True,
            "outside_of_project": False,
            "agy_project": agy_proj,
            "effective_ws_paths": search_paths,
        }

    # 3. 本机代码仓库自动兜底（兼容未加入 Antigravity 左侧栏的纯本地代码仓）
    repo_proj = _match_project_by_workspace(vault, ws_list, allow_auto=False, allow_auto_repos=True)
    if repo_proj is not None:
        return {
            "project": repo_proj,
            "display_name": repo_proj["display_name"],
            "match_kind": "auto_repo",
            "is_auto": True,
            "outside_of_project": False,
            "agy_project": None,
            "effective_ws_paths": ws_list,
        }

    return {
        "project": None,
        "display_name": None,
        "match_kind": "none",
        "is_auto": False,
        "outside_of_project": False,
        "agy_project": None,
        "effective_ws_paths": ws_list,
    }


def _find_auto_candidate(
    vault,
    cwd: str,
    *,
    matched_auto_proj: dict | None = None,
    display_name_override: str | None = None,
) -> dict | None:
    """探测未正式建档工作区的历史聚合信息，用于侧边栏与交接卡片引导建档。"""
    from pathlib import Path

    raw = str(cwd or "").strip()
    if not raw or _is_generic_workspace_path(raw):
        return None
    cand = matched_auto_proj if (matched_auto_proj and matched_auto_proj.get("is_auto")) else _match_project_by_workspace(
        vault, [raw], allow_auto=True
    )
    if cand is not None:
        vault_name = str(cand.get("display_name") or Path(raw).name or raw)
        cname = str(display_name_override or "").strip() or vault_name
        return {
            "name": cname,
            "path": raw,
            "session_count": int(cand.get("session_count") or 0),
            "active_memories_count": _count_active_memories(vault, vault_name),
            "has_history": True,
            "is_code_repo": _is_code_repo_workspace(raw),
        }
    cname = str(display_name_override or "").strip() or Path(raw).name or raw
    return {
        "name": cname,
        "path": raw,
        "session_count": 0,
        "active_memories_count": 0,
        "has_history": False,
        "is_code_repo": _is_code_repo_workspace(raw),
    }


_AGY_PROJECT_HANDOFF_SECTIONS = [
    "goal",
    "constraints",
    "decisions",
    "blockers_and_pending",
    "open_tasks",
]


def _classify_tool_file_action(tool_name: str, arg_key: str) -> str:
    tn = str(tool_name or "").lower()
    if any(k in tn for k in ("edit", "replace", "patch", "apply_edit", "multi_edit", "str_replace")):
        return "改"
    if any(k in tn for k in ("write", "create", "save", "new_file", "append")):
        return "写"
    if any(k in tn for k in ("read", "view", "open", "cat", "slice", "outline", "grep", "search")):
        return "读"
    if arg_key == "TargetFile":
        return "改"
    return "操作"


def _format_file_actions(actions: set[str]) -> str:
    ordered = [a for a in ("读", "改", "写") if a in actions]
    if ordered:
        return "/".join(ordered)
    return "操作"


def _extract_text_abs_paths(text: str) -> list[str]:
    """从对话正文或命令行文本中提取绝对路径（支持 @[...]、file:///... 与 Windows 盘符路径）。"""
    import re

    s = str(text or "")
    if not s:
        return []
    found: list[str] = []
    seen: set[str] = set()

    def _push(raw: str):
        p = str(raw or "").strip().strip("\"'`()[]<>{},;，。；")
        if not p or len(p) > 400 or "\n" in p:
            return
        # 归一化 Python/JSON 转义残留的 \\ 为 \
        while "\\\\" in p:
            p = p.replace("\\\\", "\\")
        if p not in seen:
            seen.add(p)
            found.append(p)

    for m in re.findall(r"@\[([^\]]+)\]", s):
        _push(m)
    for m in re.findall(r"file:///([^\s)\"'>]+)", s, flags=re.I):
        _push(m)
    for m in re.findall(r"(?<![A-Za-z0-9_])([a-zA-Z]:(?:\\{1,2}|/)[^\s\"'`<>|()\[\]{}，。；、]+)", s):
        _push(m)
    return found


def _safe_nonneg_int(val) -> int:
    """宽容解析非负整数（兼容浮点字符串/非有限数/脏值归 0）。"""
    import math
    if val is None or isinstance(val, bool):
        return 0
    if isinstance(val, int):
        return max(0, val)
    if isinstance(val, float):
        return max(0, int(val)) if math.isfinite(val) else 0
    try:
        f = float(str(val).strip())
    except (ValueError, TypeError):
        return 0
    return max(0, int(f)) if math.isfinite(f) else 0


def _validate_agy_conversation_id(conversation_id: str) -> str:
    """校验 Antigravity conversation_id，阻断路径分隔符与 .. 遍历。"""
    import re
    cid = str(conversation_id or "").strip()
    if not cid:
        return ""
    if ".." in cid or not re.fullmatch(r"[A-Za-z0-9_.-]+", cid):
        raise ValueError(f"非法的 conversation_id: {cid[:64]}")
    return cid


def _path_is_within(child, parent) -> bool:
    try:
        return child.resolve().is_relative_to(parent.resolve())
    except (OSError, ValueError):
        return False


def _validate_agy_transcript_path(transcript_path: str | None, vault=None) -> str:
    """校验 transcript_path 必须为允许白名单目录内的 .jsonl 文件，防任意文件读取。"""
    import os
    import tempfile
    from pathlib import Path
    from cv_core import cv_mod as _cv

    tp = str(transcript_path or "").strip()
    if not tp:
        return ""
    if "\x00" in tp:
        raise ValueError("非法的 transcript_path")
    p = Path(tp)
    if p.suffix.lower() != ".jsonl":
        raise ValueError("transcript_path 必须指向 .jsonl 文件")
    try:
        resolved = p.resolve()
    except OSError as exc:
        raise ValueError(f"无法解析 transcript_path: {exc}") from exc

    allowed_roots: list[Path] = []
    try:
        allowed_roots.append(Path.home() / ".gemini" / "antigravity")
    except Exception:
        pass
    try:
        c = _cv()
        home_p = getattr(c, "HOME", None)
        if home_p:
            allowed_roots.append(Path(home_p) / ".gemini" / "antigravity")
        agy_dir = getattr(c, "ANTIGRAVITY_CONV_DIR", None)
        if agy_dir:
            allowed_roots.append(Path(agy_dir).parent)
    except Exception:
        pass
    for env_key in ("AGY_BRAIN_DIR", "CV_TRANSCRIPT_ALLOW_DIRS"):
        raw_env = (os.environ.get(env_key) or "").strip()
        if raw_env:
            for seg in raw_env.split(os.pathsep):
                seg = seg.strip()
                if seg:
                    allowed_roots.append(Path(seg))
    if vault is not None:
        try:
            v_res = Path(vault).resolve()
            tmp_res = Path(tempfile.gettempdir()).resolve()
            if v_res.is_relative_to(tmp_res):
                allowed_roots.append(v_res.parent)
        except (OSError, ValueError):
            pass

    if not any(_path_is_within(resolved, root) for root in allowed_roots):
        raise ValueError("transcript_path 不在允许的目录白名单内")
    return str(resolved)


def _parse_agy_transcript_summary(transcript_path: str | None) -> dict:
    """轻量读取传入的 transcript.jsonl，提取近期对话块与按最近访问排序的文件动作（零外部依赖，失败容错）。"""
    import json
    from pathlib import Path

    res: dict = {
        "turns": [],
        "files": [],
        "file_actions": [],
        "mentioned_paths": [],
        "blocks": [],
        "usage": {
            "tokens_in": 0,
            "tokens_out": 0,
            "reasoning_tokens": 0,
            "cache_read": 0,
            "cache_write": 0,
            "total_tokens": 0,
            "usage_events": 0,
        },
    }
    tp = str(transcript_path or "").strip()
    if not tp:
        return res
    p = Path(tp)
    if not p.is_file():
        return res
    file_order: list[str] = []
    file_actions: dict[str, set[str]] = {}
    mentioned_paths: list[str] = []
    mentioned_seen: set[str] = set()
    turns: list[dict] = []
    blocks: list[dict] = []
    u_in = u_out = u_cr = u_cw = u_rt = u_ev = 0

    def _add_mentioned(val):
        s = str(val or "").strip()
        if not s or len(s) > 400 or "\n" in s or s in mentioned_seen:
            return
        mentioned_seen.add(s)
        mentioned_paths.append(s)

    def _add_file(val, action: str):
        s = str(val or "").strip()
        if not s or len(s) > 400 or "\n" in s:
            return
        if s in file_actions:
            file_actions[s].add(action)
            try:
                file_order.remove(s)
            except ValueError:
                pass
            file_order.append(s)
        else:
            file_actions[s] = {action}
            file_order.append(s)

    try:
        with p.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                try:
                    stype = str(obj.get("type") or "").upper()
                    ts = str(obj.get("created_at") or obj.get("timestamp") or "")
                    content = obj.get("content")
                    if isinstance(content, list):
                        parts = [
                            str(x.get("text") or "") if isinstance(x, dict) else str(x)
                            for x in content
                        ]
                        text = "\n".join(pt for pt in parts if pt).strip()
                    else:
                        text = str(content or "").strip()
                    if stype == "USER_INPUT" and text:
                        blocks.append({"type": "text", "role": "user", "content": text[:8000], "ts": ts})
                        turns.append({"role": "user", "text": text[:600], "ts": ts})
                        for mp in _extract_text_abs_paths(_strip_agy_handoff_wrapper(text)):
                            _add_mentioned(mp)
                    elif stype == "PLANNER_RESPONSE":
                        u_obj = obj.get("usage") or obj.get("token_usage") or {}
                        if not isinstance(u_obj, dict):
                            u_obj = {}
                        s_uncached = _safe_nonneg_int(obj.get("input_tokens") if obj.get("input_tokens") is not None else u_obj.get("input_tokens"))
                        s_cr = _safe_nonneg_int(
                            obj.get("cache_read_tokens")
                            if obj.get("cache_read_tokens") is not None
                            else (u_obj.get("cache_read_tokens") if u_obj.get("cache_read_tokens") is not None else u_obj.get("cache_read_input_tokens"))
                        )
                        s_cw = _safe_nonneg_int(
                            obj.get("cache_write_tokens")
                            if obj.get("cache_write_tokens") is not None
                            else (u_obj.get("cache_write_tokens") if u_obj.get("cache_write_tokens") is not None else u_obj.get("cache_creation_input_tokens"))
                        )
                        s_out = _safe_nonneg_int(obj.get("output_tokens") if obj.get("output_tokens") is not None else u_obj.get("output_tokens"))
                        s_rt = _safe_nonneg_int(obj.get("thinking_tokens") if obj.get("thinking_tokens") is not None else u_obj.get("thinking_tokens"))
                        s_in = s_uncached + s_cr + s_cw
                        if s_in + s_out > 0:
                            u_in += s_in
                            u_out += s_out
                            u_cr += s_cr
                            u_cw += s_cw
                            u_rt += s_rt
                            u_ev += 1
                        if text:
                            blocks.append({"type": "text", "role": "assistant", "content": text[:8000], "ts": ts})
                            turns.append({"role": "assistant", "text": text[:600], "ts": ts})
                            for mp in _extract_text_abs_paths(_strip_agy_handoff_wrapper(text)):
                                _add_mentioned(mp)
                        tcs = obj.get("tool_calls") or []
                        if isinstance(tcs, list):
                            for tc in tcs:
                                if not isinstance(tc, dict):
                                    continue
                                tool_name = str(tc.get("name") or tc.get("tool") or "")
                                args = tc.get("arguments") or tc.get("args") or tc.get("input") or {}
                                if isinstance(args, str):
                                    try:
                                        args = json.loads(args)
                                    except ValueError:
                                        args = {}
                                if isinstance(args, dict):
                                    for k in ("Path", "path", "TargetFile", "file_path", "file", "AbsolutePath"):
                                        if args.get(k):
                                            _add_file(args.get(k), _classify_tool_file_action(tool_name, k))
                                    for k in ("CommandLine", "command", "cmd"):
                                        if args.get(k):
                                            for mp in _extract_text_abs_paths(str(args.get(k))):
                                                _add_mentioned(mp)
                except Exception:
                    continue
    except OSError:
        return res
    recent_files = file_order[-20:]
    res["turns"] = turns[-8:]
    res["files"] = recent_files
    res["file_actions"] = [
        {"path": fp, "action": _format_file_actions(file_actions[fp])}
        for fp in recent_files
    ]
    res["mentioned_paths"] = mentioned_paths[-60:]
    res["blocks"] = blocks
    res["usage"] = {
        "tokens_in": u_in,
        "tokens_out": u_out,
        "reasoning_tokens": u_rt,
        "cache_read": u_cr,
        "cache_write": u_cw,
        "total_tokens": u_in + u_out,
        "usage_events": u_ev,
    }
    return res


def _session_already_ingested(vault, conversation_id: str) -> bool:
    import sqlite3
    from cv_continuity_db import open_ro

    cid = str(conversation_id or "").strip().lower()
    if not cid:
        return False
    conn = open_ro(vault)
    if conn is None:
        return False
    try:
        row = conn.execute(
            "SELECT 1 FROM snapshots WHERE lower(session_ref)=? LIMIT 1",
            (cid,),
        ).fetchone()
        return row is not None
    except sqlite3.OperationalError:
        return False
    finally:
        conn.close()


def _sync_agy_conversation_light(ctx: _ServerCtx, conversation_id: str, workspace_paths: list[str], transcript_path: str) -> tuple[bool, str | None]:
    """轻量增量入库单个 Antigravity 会话（优先本地 DB，其次 transcript.jsonl，绝不拖慢主流程）。"""
    import json
    from pathlib import Path
    from cv_core import cv_mod as _cv

    cid = _validate_agy_conversation_id(conversation_id)
    if not cid:
        return False, "缺少 conversation_id"
    safe_tp = _validate_agy_transcript_path(transcript_path, vault=ctx.vault)
    c = _cv()
    vault = ctx.vault
    exported_db = None
    exported_tx = None
    # 1. 若传入了实时 transcript.jsonl，先提取其对话块（Antigravity 2.0 实时真相源）
    parsed_tx = _parse_agy_transcript_summary(safe_tp)
    tx_blocks = parsed_tx["blocks"]
    if tx_blocks:
        tx_stats = c.zero_stats()
        tx_stats["blocks_total"] = len(tx_blocks)
        tx_u = parsed_tx.get("usage") or {}
        if int(tx_u.get("usage_events") or 0) > 0:
            tx_stats["tokens_in"] = int(tx_u.get("tokens_in") or 0)
            tx_stats["tokens_out"] = int(tx_u.get("tokens_out") or 0)
            tx_stats["reasoning_tokens"] = int(tx_u.get("reasoning_tokens") or 0)
            tx_stats["cache_read"] = int(tx_u.get("cache_read") or 0)
            tx_stats["cache_write"] = int(tx_u.get("cache_write") or 0)
            tx_stats["total_tokens"] = int(tx_u.get("total_tokens") or 0)
            tx_stats["usage_events"] = int(tx_u.get("usage_events") or 0)
        exported_tx = {
            "capture": {
                "agent": "antigravity",
                "source_format": "antigravity-transcript",
                "session_ref": cid,
                "cwd": workspace_paths[0] if workspace_paths else "",
                "completeness": "partial",
            },
            "conversation": tx_blocks,
            "stats": tx_stats,
        }

    # 2. 若存在原生 Antigravity DB，也尝试解析并在内容更完整时选用
    try:
        agy_dir = getattr(c, "ANTIGRAVITY_CONV_DIR", None)
        if agy_dir is not None:
            agy_root = Path(agy_dir).resolve()
            dbp = (agy_root / f"{cid}.db").resolve()
            if dbp.is_relative_to(agy_root) and dbp.is_file():
                cand = c.export_antigravity_db(dbp, False)
                if cand and cand.get("stats", {}).get("blocks_total", 0) > 0:
                    exported_db = cand
    except Exception:
        exported_db = None

    tx_cnt = int((exported_tx or {}).get("stats", {}).get("blocks_total", 0))
    db_cnt = int((exported_db or {}).get("stats", {}).get("blocks_total", 0))
    if exported_tx and tx_cnt >= db_cnt:
        exported = exported_tx
        src_format = "antigravity-transcript"
    elif exported_db:
        exported = exported_db
        src_format = "antigravity-db"
    else:
        if _session_already_ingested(vault, cid):
            return True, None
        return False, "未找到可入库的会话内容（DB 与 transcript 均不可用或为空）"

    exported["capture"]["agent"] = "antigravity"
    exported["capture"]["source_format"] = src_format
    exported["capture"].setdefault("session_ref", cid)
    if workspace_paths and not exported["capture"].get("cwd"):
        exported["capture"]["cwd"] = workspace_paths[0]

    wrote_new = False
    with ctx._write_lock:
        (vault / "snapshots").mkdir(parents=True, exist_ok=True)
        conn = c.db(vault)
        try:
            conn.executescript(c.SCHEMA)
            envelope = c.build_envelope(exported)
            if exported.get("created_at"):
                envelope["created_at"] = exported["created_at"]
            sid = c.snapshot_id(envelope)
            prev_row = conn.execute(
                "SELECT id FROM snapshots WHERE agent='antigravity' AND lower(session_ref)=lower(?)"
                " AND id NOT IN (SELECT parent_snapshot FROM snapshots WHERE parent_snapshot IS NOT NULL)"
                " ORDER BY created_at DESC, id DESC LIMIT 1",
                (cid,),
            ).fetchone()
            prev_sid = str(prev_row["id"]) if (prev_row and prev_row["id"]) else ""
            if prev_sid == sid:
                return True, None
            if prev_sid:
                envelope["lineage"]["parent_snapshot"] = prev_sid
            out = vault / "snapshots" / f"{sid}.json"
            if not out.exists():
                c.atomic_write_text(out, json.dumps(envelope, ensure_ascii=False, indent=1))
            c.register_snapshot(conn, envelope, sid, out)
            conn.commit()
            wrote_new = True
        finally:
            conn.close()
        ctx.cache.clear()
        if wrote_new and ctx.idx is not None:
            try:
                ctx.idx.request_rebuild(0)
            except Exception:
                pass
    return True, None


def _count_active_memories(vault, project_name: str) -> int:
    """精确统计项目活跃记忆数（直接查单列 project，避免 limit=100 截断与全量反序列化）。"""
    import sqlite3
    from cv_continuity_db import open_ro
    from cv_index import match_project_scope

    pname = str(project_name or "").strip()
    if not pname:
        return 0
    conn = open_ro(vault)
    if conn is None:
        return 0
    try:
        rows = conn.execute("SELECT project FROM memory_items WHERE status='active'").fetchall()
        return sum(1 for r in rows if match_project_scope(r[0] or "", pname))
    except sqlite3.OperationalError:
        return 0
    finally:
        conn.close()


_AGY_REL_STOP_EN = frozenset({
    "the", "and", "for", "with", "this", "that", "from", "not", "are", "was",
    "but", "you", "your", "can", "will", "has", "have", "user", "request",
    "please", "help", "file", "files", "path", "code", "true", "false", "none",
    "null", "json", "markdown", "docx", "pdf", "png", "jpg", "http", "https",
    "com", "www", "users", "windows", "system", "generated", "logs", "scratch",
    "transcript", "jsonl", "brain", "temp", "current", "local", "time", "model",
    "selection", "high", "low", "medium", "step", "index", "additional",
    "metadata", "settings", "change", "need", "should", "must", "only", "also",
    "into", "when", "what", "which", "where", "there", "their", "them", "then",
})

_AGY_REL_STOP_ZH = frozenset({
    "我们", "你们", "他们", "可以", "是否", "需要", "什么", "这个", "那个",
    "一下", "已经", "进行", "使用", "通过", "没有", "不是", "问题", "当前",
    "现在", "查看", "帮我", "请问", "直接", "如果", "然后", "因为", "所以",
    "但是", "或者", "以及", "相关", "内容", "信息", "结果", "情况", "修改",
    "继续", "开始", "完成", "注意", "只能", "不要", "不得", "必须", "应该",
    "禁止", "允许", "确保", "避免", "保持", "一个", "一些", "所有", "全部",
    "其他", "方式", "部分", "记录", "显示", "提示", "说明", "数据", "文件",
    "项目", "目录", "会话", "怎么", "为什么", "这里", "那里", "还是", "觉得",
    "标签", "明确", "参考", "逻辑", "研究", "方法", "模型", "分析", "验证",
    "评估", "计算", "数字", "数量", "范围", "历史", "对照", "汇总", "来源",
    "真实", "测试", "阶段", "增加", "提高", "此前", "作为", "参与", "写入",
    "为了", "消除", "潜在", "不断", "仍只", "一旦", "声明", "严格", "遵循",
    "规范", "完整", "论文", "文本", "分类", "引用", "导师", "合规", "工作",
    "续接", "交接", "上下文", "背景", "摘要", "约束", "记忆", "任务",
})


def _strip_agy_handoff_wrapper(text: str) -> str:
    """从对话轮次文本中剥离自动续接交接包外壳与项目背景参考区，避免历史项目词自举污染相关性校验。"""
    import re

    s = str(text or "")
    s = re.sub(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<USER_SETTINGS_CHANGE>.*?</USER_SETTINGS_CHANGE>", " ", s, flags=re.S | re.I)
    if "以下是来自 Context Vault 的自动续接交接包" in s:
        marker = "请直接回应用户本轮最新请求："
        idx = s.rfind(marker)
        if idx >= 0:
            s = s[idx + len(marker):]
            s = re.sub(r"（请先读取上述附件路径以获取完整上下文。）\s*$", "", s)
        else:
            # 截断后的历史续接首轮：移除工作目录元信息与项目背景参考区，仅保留近期对话摘要
            s = re.sub(r"##\s*项目背景参考.*", " ", s, flags=re.S)
            s = re.sub(r"^>.*$", " ", s, flags=re.M)
            s = re.sub(r"##\s*近期关键文件.*?(?=##\s*近期对话摘要|\Z)", " ", s, flags=re.S)
    return s.strip()


def _extract_relevance_tokens(text: str) -> tuple[set[str], set[str]]:
    """提取用于未建档项目记忆相关性校验的 (英文/标识符长词>=4, 全部关键词) 集合。"""
    import re

    cleaned = _strip_agy_handoff_wrapper(text)
    cleaned = re.sub(r"</?[A-Z_]+>", " ", cleaned)
    cleaned = re.sub(r"\[来源:[^\]]*\]", " ", cleaned)
    # 移除绝对文件路径与 file:// URL，避免盘符/目录名误当作语义词匹配
    cleaned = re.sub(r"file:///\S+", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"@?\[?[a-zA-Z]:[\\/][^\s\]）)]+\]?", " ", cleaned)

    en_long: set[str] = set()
    all_toks: set[str] = set()
    for w in re.findall(r"[a-zA-Z][a-zA-Z0-9_.-]{2,}", cleaned.lower()):
        w_norm = w.strip("._-")
        if len(w_norm) < 3 or w_norm in _AGY_REL_STOP_EN:
            continue
        all_toks.add(w_norm)
        if len(w_norm) >= 4:
            en_long.add(w_norm)

    for seg in re.findall(r"[\u4e00-\u9fff]{2,}", cleaned):
        for i in range(len(seg) - 1):
            bg = seg[i : i + 2]
            if bg not in _AGY_REL_STOP_ZH:
                all_toks.add(bg)
    return en_long, all_toks


def _is_strict_agent_artifact(low_norm_path: str) -> bool:
    return any(
        seg in low_norm_path
        for seg in (
            "/.gemini/antigravity/",
            "/.system_generated/",
            "/builtin/skills/",
            "/plugin_data/",
            "/.gemini/config/plugins/context-vault-agy/",
        )
    )


def _is_internal_agent_file(norm_path: str) -> bool:
    low = norm_path.lower()
    if _is_strict_agent_artifact(low):
        return True
    if any(
        low.endswith(ext)
        for ext in (".exe", ".dll", ".msi", ".pyd", ".so", ".dylib")
    ):
        return True
    return any(
        seg in low
        for seg in (
            "/appdata/",
            "/windows/",
            "/program files/",
            "/program files (x86)/",
            "/programdata/",
            "/.venv/",
            "/site-packages/",
            "/anaconda",
            "/miniconda",
            "/.conda/",
            "/nodejs/",
            "/.npm/",
            "/git/usr/",
            "/usr/bin/",
            "/usr/local/",
        )
    )


def _session_files_outside_workspace(
    tx_summary: dict,
    current_user_input: str,
    attached_files: list[str],
    workspace_paths: list[str],
) -> bool:
    """若会话中操作/提及的业务文件全部位于当前 workspace_paths 之外，返回 True（借壳处理外部文档场景）。"""
    import re
    from cv_continuity_db import normalize_path

    ws_norms = [normalize_path(w).rstrip("/").lower() for w in _norm_ws_list(workspace_paths) if w]
    if not ws_norms:
        return False

    raw_paths: list[str] = []
    for fp in (tx_summary.get("files") or []):
        if fp:
            raw_paths.append(str(fp))
    for mp in (tx_summary.get("mentioned_paths") or []):
        if mp:
            raw_paths.append(str(mp))
    for af in (attached_files or []):
        if af:
            raw_paths.append(str(af))

    text_pool = [_strip_agy_handoff_wrapper(str(current_user_input or ""))]
    for tr in (tx_summary.get("turns") or [])[-8:]:
        text_pool.append(_strip_agy_handoff_wrapper(str(tr.get("text") or "")))
    for blob in text_pool:
        raw_paths.extend(_extract_text_abs_paths(blob))

    business_files: list[str] = []
    for rp in raw_paths:
        np = normalize_path(rp).rstrip("/")
        if not np:
            continue
        # 仅考察带盘符或绝对根路径的真实文件路径
        if not (re.match(r"^[a-zA-Z]:/", np) or np.startswith("/")):
            continue
        low = np.lower()
        # 只要会话操作/提及了位于当前工作区目录树内的非 Agent 内部文件，即视为当前工作区任务
        if not _is_strict_agent_artifact(low):
            for ws in ws_norms:
                if low == ws or low.startswith(ws + "/"):
                    return False
        if _is_internal_agent_file(np):
            continue
        business_files.append(low)

    return bool(business_files)


def _build_session_relevance_tokens(tx_summary: dict, current_user_input: str) -> tuple[set[str], set[str]]:
    session_parts = [
        _strip_agy_handoff_wrapper(str(tr.get("text") or ""))
        for tr in (tx_summary.get("turns") or [])[-8:]
    ]
    if current_user_input:
        session_parts.append(_strip_agy_handoff_wrapper(current_user_input))
    sess_text = "\n".join(p for p in session_parts if p).strip()
    if not sess_text:
        return set(), set()
    return _extract_relevance_tokens(sess_text)


def _constraint_is_relevant(sess_en_long: set[str], sess_all: set[str], c_text: str) -> bool:
    if not sess_all:
        return False
    c_en_long, c_all = _extract_relevance_tokens(c_text)
    if sess_en_long & c_en_long:
        return True
    return len(sess_all & c_all) >= 3


def _auto_project_constraints_relevant(
    tx_summary: dict,
    current_user_input: str,
    constraints: list[dict],
) -> bool:
    """判断未建档 auto_* 项目的记忆约束中是否存在与当前会话主题相关的条目。"""
    if not constraints:
        return False
    sess_en_long, sess_all = _build_session_relevance_tokens(tx_summary, current_user_input)
    if not sess_all:
        return False
    return any(_constraint_is_relevant(sess_en_long, sess_all, str(c.get("text") or "")) for c in constraints)


def _build_auto_constraint_filter(tx_summary: dict, current_user_input: str):
    """构造未建档 auto_* 项目的逐条约束相关性过滤器，仅放行与当前会话主题相关的单条约束。"""
    sess_en_long, sess_all = _build_session_relevance_tokens(tx_summary, current_user_input)

    def _keep(item: dict) -> bool:
        return _constraint_is_relevant(sess_en_long, sess_all, str((item or {}).get("text") or ""))

    return _keep


def _count_section_bullets(md_text: str, heading: str) -> int:
    """统计指定二级标题下实际保留的有效列表项数量（排除占位行与截断提示）。"""
    marker = f"## {heading}"
    idx = md_text.find(marker)
    if idx < 0:
        return 0
    rest = md_text[idx + len(marker):]
    lines = rest.splitlines()[1:]
    cnt = 0
    for ln in lines:
        s = ln.strip()
        if s.startswith("## ") or s == "---":
            break
        if s.startswith("- "):
            body = s[2:].strip()
            if body and body not in ("暂未记录", "暂无未验证汇报", "已按设置隐藏未验证汇报", "尚无明确下一步"):
                cnt += 1
    return cnt


def _count_injected_project_stats(injected_proj_md: str, counts: dict, sections: dict) -> dict:
    """严格按最终写入 handoff_md 的项目参考文本统计记忆/待办/阻塞数，避免虚报或截断后多报。"""
    import re

    txt = str(injected_proj_md or "")
    if not txt.strip():
        return {"memories": 0, "open_tasks": 0, "blockers": 0}
    mem_injected = sum(
        1
        for ln in txt.splitlines()
        if ln.lstrip().startswith("- ") and re.search(r"\[来源:\s*记忆\s*#", ln)
    )
    open_cnt = _count_section_bullets(txt, "尚未完成的任务")
    blocker_cnt = _count_section_bullets(txt, "当前阻塞与待确认事项")
    return {
        "memories": mem_injected,
        "open_tasks": open_cnt,
        "blockers": blocker_cnt,
    }


def _build_session_fallback_md(
    conversation_id: str,
    workspace_paths: list[str],
    tx_summary: dict,
    *,
    trigger_type: str,
    context_tokens: int,
    idle_minutes: float,
    current_user_input: str,
    attached_files: list[str],
    redact_fn,
) -> str:
    lines = [
        "# 会话续接摘要（未匹配到已建项目）",
        "",
        f"> 触发类型：`{trigger_type}` · 上下文：`{context_tokens:,}` tokens · 闲置：`{idle_minutes:.1f}` 分钟 · 原会话：`{conversation_id or '未知'}`",
    ]
    if workspace_paths:
        lines.append(f"> 工作目录：`{redact_fn(workspace_paths[0])}`")
    if tx_summary["files"]:
        lines.append("\n## 近期关键文件")
        for fp in tx_summary["files"][-12:]:
            lines.append(f"- `{redact_fn(fp)}`")
    if tx_summary["turns"]:
        lines.append("\n## 近期对话进展")
        for tr in tx_summary["turns"][-6:]:
            role = "用户" if tr["role"] == "user" else "助手"
            snippet = redact_fn(tr["text"].replace("\n", " ")[:280])
            lines.append(f"- **{role}**：{snippet}")
    if current_user_input:
        lines.append("\n## 当轮用户新诉求")
        lines.append(redact_fn(current_user_input))
    if attached_files:
        lines.append("\n## 附件路径")
        for af in attached_files:
            lines.append(f"- `{redact_fn(af)}`")
    return "\n".join(lines)


def _build_session_primary_md(
    conversation_id: str,
    workspace_paths: list[str],
    tx_summary: dict,
    *,
    trigger_type: str,
    context_tokens: int,
    idle_minutes: float,
    attached_files: list[str],
    budget_tokens: int,
    redact_fn,
) -> str:
    """构建当前会话主槽 Markdown（优先保留元信息、近期关键文件动作、最近对话摘要与附件，严格受预算约束）。"""
    from cv_core import estimate_text_tokens, truncate_to_tokens

    bt = max(80, int(budget_tokens or 280))
    header_lines = [
        "# 当前会话续接上下文",
        "",
        f"> 触发方式：`{trigger_type}` · 原上下文：`{context_tokens:,}` tokens · 闲置：`{idle_minutes:.1f}` 分钟 · 原会话：`{conversation_id or '未知'}`",
    ]
    if workspace_paths:
        header_lines.append(f"> 工作目录：`{redact_fn(workspace_paths[0])}`")
    parts = list(header_lines)
    used = estimate_text_tokens("\n".join(parts))

    file_items = tx_summary.get("file_actions") or [
        {"path": fp, "action": ""} for fp in (tx_summary.get("files") or [])
    ]
    if file_items and used < bt - 24:
        file_lines = ["", "## 近期关键文件"]
        for item in reversed(file_items[-12:]):
            fp = redact_fn(str(item.get("path") or ""))
            act = str(item.get("action") or "").strip()
            ln = f"- [{act}] `{fp}`" if act else f"- `{fp}`"
            cost = estimate_text_tokens(ln) + 1
            if used + cost > bt - 40:
                break
            file_lines.append(ln)
            used += cost
        if len(file_lines) > 2:
            # 恢复从旧到新的阅读顺序
            parts.extend([file_lines[0], file_lines[1], *reversed(file_lines[2:])])

    turns = tx_summary.get("turns") or []
    if turns and used < bt - 24:
        selected_turns: list[str] = []
        avail = max(40, bt - used - (18 * len(attached_files) if attached_files else 0) - 12)
        per_turn_cap = max(32, min(180, avail // min(len(turns[-6:]), 4)))
        turn_used = 0
        # 倒序优先保留最新轮次，再反转回时间顺序
        for tr in reversed(turns[-6:]):
            role = "用户" if tr.get("role") == "user" else "助手"
            raw_txt = redact_fn(str(tr.get("text") or "").replace("\n", " ").strip())
            if not raw_txt:
                continue
            rem = avail - turn_used
            if rem < 20:
                break
            snippet = truncate_to_tokens(raw_txt, min(per_turn_cap, max(16, rem - 8)))
            ln = f"- **{role}**：{snippet}"
            cost = estimate_text_tokens(ln) + 1
            if turn_used + cost > avail and selected_turns:
                break
            selected_turns.append(ln)
            turn_used += cost
        if selected_turns:
            parts.extend(["", "## 近期对话摘要", *reversed(selected_turns)])
            used += turn_used + 6

    if attached_files and used < bt - 12:
        att_lines = ["", "## 本轮附件路径"]
        for af in attached_files:
            ln = f"- `{redact_fn(af)}`"
            cost = estimate_text_tokens(ln) + 1
            if used + cost > bt:
                break
            att_lines.append(ln)
            used += cost
        if len(att_lines) > 2:
            parts.extend(att_lines)

    out = "\n".join(parts)
    if estimate_text_tokens(out) > bt:
        out = truncate_to_tokens(out, bt)
    return out


def _post_handoff_agy_auto(h, ctx: _ServerCtx, body: dict):
    """POST /handoff/agy-auto — 增量入库 + 按 workspace 自动匹配项目生成交接包。"""
    import cv_handoff_project as HP
    from cv_core import estimate_text_tokens, truncate_to_tokens
    from cv_export import redact_secrets

    def _redact(s: str) -> str:
        out, _ = redact_secrets(str(s or ""))
        return out

    try:
        conv_id = _validate_agy_conversation_id(body.get("conversation_id") or "")
        ws_paths = _norm_ws_list(body.get("workspace_paths"))
        transcript_path = _validate_agy_transcript_path(body.get("transcript_path") or "", vault=ctx.vault)
        trigger_type = str(body.get("trigger_type") or "cold").strip().lower()
        if trigger_type not in ("cold", "hot_confirmed", "manual"):
            trigger_type = "manual"
        context_tokens = int(body.get("context_tokens") or 0)
        idle_minutes = float(body.get("idle_minutes") or 0.0)
        current_user_input = str(body.get("current_user_input") or "").strip()
        attached_files = [str(x).strip() for x in (body.get("attached_files") or []) if str(x).strip()]
        bt = _parse_int_arg(body.get("budget_tokens", 4000) or 4000, "budget_tokens", lo=200, hi=32000)
        sync_before = bool(body.get("sync_before_handoff", True))

        ingested = False
        ingest_error: str | None = None
        if sync_before:
            try:
                ingested, ingest_error = _sync_agy_conversation_light(ctx, conv_id, ws_paths, transcript_path)
            except Exception as exc:
                ingested = False
                ingest_error = str(exc)
        else:
            ingested = _session_already_ingested(ctx.vault, conv_id)

        tx_summary = _parse_agy_transcript_summary(transcript_path)
        has_session_ctx = bool(tx_summary["turns"] or tx_summary["files"])
        agy_project_id = str(body.get("agy_project_id") or body.get("project_id") or "").strip()
        resolved = _resolve_agy_workspace_project(
            ctx.vault,
            ws_paths,
            agy_project_id=agy_project_id,
            conversation_id=conv_id,
        )
        proj = resolved["project"]
        eff_ws_paths = resolved["effective_ws_paths"] or ws_paths
        outside_of_project = bool(resolved["outside_of_project"])
        skipped_outside_workspace = False
        # 即使窗口位于已建档项目、Antigravity 项目或代码仓库下，若会话操作的业务文件全部位于工作区外（借壳处理外部文档），也跳过项目注入
        if proj is not None and has_session_ctx and _session_files_outside_workspace(
            tx_summary, current_user_input, attached_files, eff_ws_paths
        ):
            proj = None
            skipped_outside_workspace = True

        summary_stats = {"memories": 0, "open_tasks": 0, "blockers": 0}
        use_project_handoff = False
        project_is_auto = False
        project_match_kind = "none"
        auto_candidate = None
        hp_res = None
        if proj is not None:
            project_id = proj["project_id"]
            project_name = resolved["display_name"] or proj["display_name"]
            project_is_auto = bool(resolved["is_auto"])
            project_match_kind = str(resolved["match_kind"] or ("auto_repo" if project_is_auto else "registered"))
            if project_is_auto and eff_ws_paths:
                auto_candidate = _find_auto_candidate(
                    ctx.vault,
                    eff_ws_paths[0],
                    matched_auto_proj=proj,
                    display_name_override=project_name,
                )
            if has_session_ctx:
                proj_bt = max(200, min(bt, int(bt * 0.30)))
                hp_res = HP.build_project_handoff(
                    ctx.vault,
                    project_id,
                    include_memories=True,
                    include_unverified=False,
                    include_sections=_AGY_PROJECT_HANDOFF_SECTIONS,
                    budget_tokens=proj_bt,
                    redact=True,
                    fmt="markdown",
                )
            else:
                hp_res = HP.build_project_handoff(
                    ctx.vault,
                    project_id,
                    include_memories=True,
                    budget_tokens=bt,
                    redact=True,
                    fmt="markdown",
                )
            counts = hp_res.get("counts") or {}
            sections = hp_res.get("sections") or {}
            use_project_handoff = True
            mode = "project_handoff"
            proj_brief = str(hp_res.get("brief") or "").strip()
            injected_proj_md = ""
            if has_session_ctx:
                # 主槽（~70% 预算）：当前会话上下文放在最前；辅槽（~30% 预算）：精简项目硬信息参考
                session_bt = max(80, bt - proj_bt) if bt > 300 else max(80, int(bt * 0.70))
                primary_md = _build_session_primary_md(
                    conv_id,
                    ws_paths,
                    tx_summary,
                    trigger_type=trigger_type,
                    context_tokens=context_tokens,
                    idle_minutes=idle_minutes,
                    attached_files=attached_files,
                    budget_tokens=session_bt,
                    redact_fn=_redact,
                )
                rem_proj_bt = max(0, bt - estimate_text_tokens(primary_md) - 12)
                if proj_brief and rem_proj_bt >= 24:
                    aux_md = f"## 项目背景参考（{project_name}）\n\n{proj_brief}"
                    if estimate_text_tokens(aux_md) > rem_proj_bt:
                        aux_md = truncate_to_tokens(aux_md, rem_proj_bt)
                    injected_proj_md = aux_md
                    handoff_md = f"{primary_md}\n\n---\n\n{aux_md}"
                else:
                    handoff_md = primary_md
                if estimate_text_tokens(handoff_md) > bt:
                    handoff_md = truncate_to_tokens(handoff_md, bt)
            else:
                injected_proj_md = proj_brief
                tail: list[str] = [
                    "",
                    "## 本次续接补充",
                    f"- 触发方式：`{trigger_type}` · 原上下文：`{context_tokens:,}` tokens · 闲置：`{idle_minutes:.1f}` 分钟 · 原会话：`{conv_id or '未知'}`",
                ]
                if attached_files:
                    tail.append("- 当轮附件：" + "、".join(f"`{_redact(af)}`" for af in attached_files))
                handoff_md = proj_brief + "\n" + "\n".join(tail)
            summary_stats = _count_injected_project_stats(injected_proj_md, counts, sections)

        if not use_project_handoff:
            mode = "session_fallback"
            project_id = None
            project_name = None
            project_is_auto = False
            project_match_kind = "none"
            if not skipped_outside_workspace and not outside_of_project and eff_ws_paths:
                auto_candidate = _find_auto_candidate(
                    ctx.vault,
                    eff_ws_paths[0],
                    display_name_override=resolved.get("display_name"),
                )
            handoff_md = _build_session_fallback_md(
                conv_id,
                ws_paths,
                tx_summary,
                trigger_type=trigger_type,
                context_tokens=context_tokens,
                idle_minutes=idle_minutes,
                current_user_input="",
                attached_files=attached_files,
                redact_fn=_redact,
            )

        prompt_parts = [
            "以下是来自 Context Vault 的自动续接交接包（旧会话已完成保存或摘要提取，请直接基于此无缝继续，不要重复询问已记录的背景）：",
            "",
            handoff_md,
        ]
        if current_user_input:
            prompt_parts.extend([
                "",
                "---",
                "请直接回应用户本轮最新请求：",
                _redact(current_user_input),
            ])
        if attached_files:
            prompt_parts.extend([
                "",
                "（请先读取上述附件路径以获取完整上下文。）",
            ])
        continuation_prompt = "\n".join(prompt_parts)

        payload: dict = {
            "ok": True,
            "mode": mode,
            "project_id": project_id,
            "project_name": project_name,
            "project_is_auto": project_is_auto,
            "project_match_kind": project_match_kind,
            "skipped_outside_workspace": skipped_outside_workspace,
            "auto_candidate": auto_candidate,
            "ingested": bool(ingested),
            "handoff_markdown": handoff_md,
            "continuation_prompt": continuation_prompt,
            "summary_stats": summary_stats,
        }
        if ingest_error:
            payload["ingest_error"] = ingest_error
        h._json(payload)
    except Exception as exc:
        _handle_err(h, exc)


def _get_agy_pane_state(h, ctx: _ServerCtx, q: dict):
    """GET /agy/pane-state?cwd=...&conversation_id=... — 侧边栏单次聚合查询。"""
    import cv_tasks as T

    try:
        port = h.server.server_address[1]
        vault_url = f"http://127.0.0.1:{port}/"
        cwd = str(q.get("cwd") or "").strip()
        conv_id = str(q.get("conversation_id") or "").strip()
        agy_project_id = str(q.get("agy_project_id") or "").strip()
        proj_out = None
        auto_candidate = None
        if cwd or agy_project_id or conv_id:
            resolved = _resolve_agy_workspace_project(
                ctx.vault,
                [cwd] if cwd else [],
                agy_project_id=agy_project_id,
                conversation_id=conv_id,
            )
            proj = resolved["project"]
            match_kind = str(resolved["match_kind"] or "none")
            eff_path = (resolved["effective_ws_paths"] or [cwd])[0] if (resolved["effective_ws_paths"] or cwd) else ""
            if proj is not None:
                pid = proj["project_id"]
                vault_name = proj["display_name"]
                pname = resolved["display_name"] or vault_name
                is_auto = bool(resolved["is_auto"])
                tasks = T.list_tasks(ctx.vault, project_ref=pid, limit=120)
                open_tasks = [t for t in tasks if t.get("status") in ("in_progress", "todo", "paused")]
                blocked_tasks = [t for t in tasks if t.get("status") == "blocked"]
                priority_order = {"blocked": 0, "in_progress": 1, "todo": 2, "paused": 3}
                top_sorted = sorted(
                    [*blocked_tasks, *open_tasks],
                    key=lambda t: (priority_order.get(t.get("status") or "", 9), t.get("task_id") or ""),
                )
                mem_cnt = _count_active_memories(ctx.vault, vault_name)
                if pname != vault_name:
                    mem_cnt = max(mem_cnt, _count_active_memories(ctx.vault, pname))
                proj_out = {
                    "project_id": pid,
                    "name": pname,
                    "is_auto": is_auto,
                    "match_kind": match_kind,
                    "open_tasks_count": len(open_tasks),
                    "blockers_count": len(blocked_tasks),
                    "active_memories_count": mem_cnt,
                    "top_tasks": [
                        {
                            "task_id": t["task_id"],
                            "title": t["title"],
                            "status": t["status"],
                            "priority": t.get("priority") or "normal",
                        }
                        for t in top_sorted[:3]
                    ],
                }
                if is_auto and eff_path:
                    auto_candidate = _find_auto_candidate(
                        ctx.vault,
                        eff_path,
                        matched_auto_proj=proj,
                        display_name_override=pname,
                    )
            elif match_kind == "antigravity_project" and resolved.get("agy_project"):
                ap = resolved["agy_project"]
                pname = str(ap.get("name") or "").strip() or eff_path
                proj_out = {
                    "project_id": f"agy:{ap['id']}",
                    "name": pname,
                    "is_auto": True,
                    "match_kind": "antigravity_project",
                    "open_tasks_count": 0,
                    "blockers_count": 0,
                    "active_memories_count": _count_active_memories(ctx.vault, pname),
                    "top_tasks": [],
                }
                if eff_path:
                    auto_candidate = _find_auto_candidate(
                        ctx.vault,
                        eff_path,
                        display_name_override=pname,
                    )
            elif not resolved["outside_of_project"] and cwd:
                auto_candidate = _find_auto_candidate(ctx.vault, cwd)
        quota_5h = None
        agv_5h = None
        try:
            u = ctx.get_usage_base_cached("5h", None)
            if isinstance(u, dict):
                fiveh_tot = ((u.get("fiveh") or {}).get("totals") or u.get("totals") or {})
                quota_5h = {
                    "window": "5h",
                    "events": int(fiveh_tot.get("events") or 0),
                    "total_input": int(fiveh_tot.get("total_input") or 0),
                    "total_output": int(fiveh_tot.get("total_output") or 0),
                    "cache_read": int(fiveh_tot.get("cache_read") or 0),
                    "total_tokens": int(fiveh_tot.get("total_input") or 0) + int(fiveh_tot.get("total_output") or 0),
                    "cache_hit_rate": u.get("cache_hit_rate"),
                    "cost_est_usd": fiveh_tot.get("cost_est_usd"),
                }
                for c_row in (u.get("by_client") or []):
                    if str(c_row.get("name") or "").lower() == "antigravity":
                        c_in = int(c_row.get("total_input") or 0)
                        c_out = int(c_row.get("total_output") or 0)
                        c_cr = int(c_row.get("cache_read") or 0)
                        agv_5h = {
                            "window": "5h",
                            "events": int(c_row.get("events") or 0),
                            "total_input": c_in,
                            "total_output": c_out,
                            "cache_read": c_cr,
                            "total_tokens": c_in + c_out,
                            "cache_hit_rate": round(c_cr / c_in, 4) if c_in > 0 else None,
                            "estimated_events": int(c_row.get("estimated_events") or 0),
                            "cost_est_usd": c_row.get("cost_est_usd"),
                        }
                        break
        except Exception:
            quota_5h = None
            agv_5h = None

        h._json({
            "vault_url": vault_url,
            "project": proj_out,
            "auto_candidate": auto_candidate,
            "quota_5h": quota_5h,
            "agv_5h": agv_5h,
        })
    except Exception as exc:
        _handle_err(h, exc)


GET_ROUTES = {
    "/continue/projects": _get_continue_projects,
    "/continue/resume": _get_continue_resume,
    "/continue/demo": _get_continue_demo,
    "/projects/hub": _get_projects_hub,
    "/projects/hub/detail": _get_projects_hub_detail,
    "/projects/hub/merge-preview": _get_projects_merge_preview,
    "/tasks": _get_tasks,
    "/tasks/history": _get_tasks_history,
    "/progress": _get_progress,
    "/progress/history": _get_progress_history,
    "/handoff/project": _get_handoff_project,
    "/handoff/project/options": _get_handoff_project_options,
    "/ops/mcp-policy": _get_ops_mcp_policy,
    "/autotrack/settings": _get_autotrack_settings,
    "/autotrack/digest": _get_autotrack_digest,
    "/autotrack/events": _get_autotrack_events,
    "/autotrack/event/evidence": _get_autotrack_evidence,
    "/autotrack/undo-log": _get_autotrack_undo_log,
    "/autotrack/corrections": _get_autotrack_corrections,
    "/autotrack/backfill/estimate": _get_autotrack_backfill_estimate,
    "/agy/pane-state": _get_agy_pane_state,
}

POST_ROUTES = {
    "/projects/hub/create": _post_proj_create,
    "/projects/hub/update": _post_proj_update,
    "/projects/hub/archive": _post_proj_archive,
    "/projects/hub/link": _post_proj_link,
    "/projects/hub/unlink": _post_proj_unlink,
    "/projects/hub/relocate": _post_proj_relocate,
    "/projects/hub/alias/add": _post_proj_alias_add,
    "/projects/hub/alias/remove": _post_proj_alias_remove,
    "/projects/hub/workstream/create": _post_ws_create,
    "/projects/hub/workstream/update": _post_ws_update,
    "/projects/hub/merge": _post_proj_merge,
    "/projects/hub/undo": _post_proj_undo,
    "/tasks/create": _post_task_create,
    "/tasks/update": _post_task_update,
    "/tasks/done": _post_task_done,
    "/tasks/reopen": _post_task_reopen,
    "/tasks/from-evidence": _post_task_from_evidence,
    "/tasks/link-requirement": _post_task_link_req,
    "/progress/add": _post_progress_add,
    "/progress/review": _post_progress_review,
    "/progress/extract": _post_progress_extract,
    "/handoff/project": _post_handoff_project,
    "/handoff/agy-auto": _post_handoff_agy_auto,
    "/ops/mcp-policy": _post_ops_mcp_policy,
    "/autotrack/settings": _post_autotrack_settings,
    "/autotrack/pause": _post_autotrack_pause,
    "/autotrack/review": _post_autotrack_review,
    "/autotrack/batch-review": _post_autotrack_batch_review,
    "/autotrack/undo": _post_autotrack_undo,
    "/autotrack/clear": _post_autotrack_clear,
    "/autotrack/backfill": _post_autotrack_backfill,
    "/autotrack/correction/delete": _post_autotrack_correction_delete,
    "/autotrack/process-now": _post_autotrack_process_now,
}
