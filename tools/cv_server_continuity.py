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
