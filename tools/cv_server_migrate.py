"""迁移/批量迁移/Antigravity/Skills 相关 HTTP 路由处理器。"""
from __future__ import annotations

import json
from pathlib import Path

from cv_core import cv_mod as _cv
from cv_server_common import _ServerCtx, _parse_int_arg, _sid_ok


def _agy_sync_json(res: dict) -> dict:
    return {
        "applied": res["applied"],
        "targets_count": len(res["targets"]),
        "targets": [
            {
                "cid": t["cid"], "sid": t["sid"], "agent": t["agent"],
                "cwd": t["cwd"], "title": t["title"], "reason": t["reason"],
                "has_db": t["has_db"], "has_summary": t["has_summary"], "has_proto": t["has_proto"],
            }
            for t in res["targets"]
        ],
        "empty_projects": [
            {"id": e["id"], "name": e["name"], "cwd": e["cwd"]}
            for e in res.get("empty_projects") or []
        ],
        "db_files": res["db_files"],
        "summary_ids": res["summary_ids"],
        "proto_ids": res["proto_ids"],
        "dup_count": res["dup_count"],
        "agent_count": res["agent_count"],
        "removed_dbs": res["removed_dbs"],
        "removed_projects": res.get("removed_projects", 0),
        "cleaned_summaries": res["cleaned_summaries"],
        "cleaned_proto": res["cleaned_proto"],
        "summary_check_error": res.get("summary_check_error"),
    }


def _get_skills_list(h, ctx: _ServerCtx, q: dict):
    import cv_skills as _sk
    try:
        ws = Path(q["workspace"]) if q.get("workspace") else None
        h._json(_sk.list_skills_api(
            source=q.get("source") or "zcode",
            include_plugins=(q.get("include_plugins") == "1"),
            target=q.get("target") or "antigravity",
            agy_mode=q.get("agy_mode") or "skills",
            plugin_name=q.get("plugin_name") or "",
            workspace_dir=ws,
            refresh=(q.get("refresh") == "1"),
            vault=ctx.vault,
            connected_only=(q.get("connected_only") == "1"),
        ))
    except ValueError as e:
        h._json({"error": str(e)}, 400)


def _get_skills_inspect(h, ctx: _ServerCtx, q: dict):
    import cv_skills as _sk
    try:
        ws = Path(q["workspace"]) if q.get("workspace") else None
        h._json(_sk.inspect_skill_api(
            source=q.get("source") or "zcode",
            skill_id=q.get("id") or q.get("slug") or "",
            target=q.get("target") or "",
            agy_mode=q.get("agy_mode") or "skills",
            plugin_name=q.get("plugin_name") or "",
            include_plugins=(q.get("include_plugins") == "1"),
            normalize=(q.get("normalize", "1") != "0"),
            workspace_dir=ws,
            vault=ctx.vault,
            connected_only=(q.get("connected_only") == "1"),
        ))
    except ValueError as e:
        h._json({"error": str(e)}, 400)


def _get_skills_backups(h, ctx: _ServerCtx, q: dict):
    import cv_skills as _sk
    try:
        lim = _parse_int_arg(q.get("limit") or 20, "limit")
    except ValueError:
        return h._json({"error": "invalid limit"}, 400)
    h._json({"backups": _sk.list_skill_backups_api(ctx.vault, limit=lim)})


def _get_agy_sync(h, ctx: _ServerCtx, q: dict):
    only_ag = q["only_agent"].strip() or None if "only_agent" in q else "zcode"
    res = _cv().sync_antigravity_archived(
        ctx.vault, project=q.get("project") or None, apply=False,
        dedup=(q.get("dedup", "1") == "1"), only_agent=only_ag,
    )
    h._json(_agy_sync_json(res))


def _get_agy_batch(h, ctx: _ServerCtx, q: dict):
    try:
        lim = _parse_int_arg(q.get("limit", 0) or 0, "limit")
    except ValueError:
        return h._json({"error": "invalid limit: 需要整数"}, 400)
    h._json(_cv().sync_to_antigravity_batch(
        ctx.vault, agent=q.get("agent", "zcode"), project=q.get("project") or None,
        include_archived=(q.get("archived") == "1"), limit=lim, apply=False,
    ))


def _get_migrate_batch(h, ctx: _ServerCtx, q: dict):
    try:
        lim = _parse_int_arg(q.get("limit", 0) or 0, "limit", lo=0)
    except ValueError:
        return h._json({"error": "invalid limit: 需要非负整数"}, 400)
    skip_raw = str(q.get("skip_migrated", "1")).strip().lower()
    try:
        res = _cv().plan_batch_migration(
            ctx.vault,
            source=q.get("source", "all") or "all",
            target=q.get("target", "codex") or "codex",
            project=q.get("project") or None,
            query=q.get("q") or None,
            include_archived=q.get("archived") in ("1", "true"),
            include_subagents=q.get("subagents") in ("1", "true"),
            skip_migrated=skip_raw not in ("0", "false", "no"),
            valid_projects_only=q.get("valid_projects") in ("1", "true"),
            limit=lim,
        )
    except (_cv().BadMigrateTarget, ValueError) as e:
        return h._json({"error": str(e)}, 400)
    h._json(res)


def _post_migrate(h, ctx: _ServerCtx, body: dict):
    mid = str(body.get("id", ""))
    if not _sid_ok(mid):
        return h._json({"error": "invalid id: 需要 cv_ 前缀的快照 id"}, 400)
    if not (ctx.vault / "snapshots" / f"{mid}.json").exists():
        return h._json({"error": f"snapshot not found: {mid}"}, 404)
    try:
        r = _cv().do_import(ctx.vault, mid, body.get("target", "codex"),
                            bool(body.get("apply")), budget_tokens=body.get("budget_tokens"))
    except _cv().SnapshotNotFound as e:
        return h._json({"error": str(e)}, 404)
    except _cv().BadMigrateTarget as e:
        return h._json({"error": str(e)}, 400)
    if str(body.get("target") or "").lower() == "markdown" and r.get("dest"):
        try:
            dp = Path(r["dest"])
            if dp.is_file() and dp.stat().st_size <= 65536:
                r = {**r, "content": dp.read_text(encoding="utf-8", errors="replace")}
        except OSError:
            pass
    if bool(body.get("apply")):
        _cv().record_ops_event(ctx.vault, "migrate", f"migrate→{body.get('target', 'codex')}", f"{mid} → {r.get('dest', '')}")
    h._json(r)


def _post_migrate_project(h, ctx: _ServerCtx, body: dict):
    from contextlib import ExitStack
    import cv_codex
    import cv_migrate

    proj = str(body.get("project") or "").strip()
    if not proj:
        return h._json({"error": "missing project: 需要 project 参数"}, 400)
    target = str(body.get("target") or "antigravity")
    try:
        lim = _parse_int_arg(body.get("limit") or 0, "limit")
    except ValueError:
        return h._json({"error": "invalid limit: 需要整数"}, 400)
    items = _cv()._resolve_project_items(
        ctx.vault, proj, limit=lim, include_archived=bool(body.get("archived")),
        agent=str(body.get("agent") or "").strip() or None,
    )
    if not items:
        return h._json({"error": f"未找到项目的顶层主对话: {proj}"}, 404)
    apply_flag = bool(body.get("apply")) and target in ("codex", "claude", "antigravity", "zcode", "dsh")
    group_proj = bool(body.get("group_by_project")) and target.lower() == "markdown"
    use_cd = bool(target == "codex" and apply_flag and cv_codex.has_codex_desktop())
    codex_backup_name = None
    issues = []
    results = []
    try:
        with ExitStack() as stack:
            if apply_flag:
                stack.enter_context(ctx._write_lock)
            codex_ctx = stack.enter_context(cv_codex.CodexDesktopSession(ctx.vault)) if use_cd else None
            dsh_ctx = None
            if apply_flag and target == "dsh":
                from cv_dsh_import import import_batch
                dsh_ctx = stack.enter_context(import_batch(ctx.vault))
            if codex_ctx is not None:
                codex_backup_name = codex_ctx.backup_name
            for it in items:
                kw = {}
                if group_proj:
                    kw.update(group_by_project=True, defer_index=True)
                if codex_ctx is not None:
                    kw["codex_ctx"] = codex_ctx
                if dsh_ctx is not None:
                    kw["dsh_ctx"] = dsh_ctx
                try:
                    results.append(_cv().do_import(ctx.vault, it["id"], target, apply_flag, **kw))
                except cv_codex.MigrationConflict as exc:
                    issues.append({"id": it["id"], "error": str(exc)})
        if group_proj and results:
            cv_migrate._write_project_index_mds(
                ctx.vault,
                [{**it, "dest": r["dest"]} for it, r in zip(items, results) if r.get("dest")],
            )
    except _cv().SnapshotNotFound as e:
        return h._json({"error": str(e)}, 404)
    except _cv().BadMigrateTarget as e:
        return h._json({"error": str(e)}, 400)
    if issues and not results:
        return h._json({"error": issues[0]["error"], "issues": issues}, 409)
    if apply_flag:
        _cv().record_ops_event(ctx.vault, "migrate", f"project→{target}", f"{proj} ({len(results)} 条)")
    h._json({
        "project": proj, "target": target, "applied": apply_flag,
        "codex_backup": codex_backup_name, "issues": issues,
        "count": len(results),
        "dest_dir": str(cv_codex.codex_home()) if use_cd else str(Path(results[0]["dest"]).parent),
        "files": [r["dest"] for r in results], "total_lines": sum(r["lines"] for r in results),
    })


def _post_migrate_batch(h, ctx: _ServerCtx, body: dict):
    target = str(body.get("target") or "codex").strip()
    raw_sel = body.get("selected")
    selected = None
    if raw_sel is not None:
        if not isinstance(raw_sel, list):
            return h._json({"error": "invalid selected: 需要快照 ID 数组"}, 400)
        selected = [str(x or "").strip() for x in raw_sel if str(x or "").strip()]
        bad = [s for s in selected if not _sid_ok(s)]
        if bad:
            return h._json({"error": f"invalid selected id: {bad[0]}"}, 400)
    try:
        lim = _parse_int_arg(body.get("limit") or 0, "limit", lo=0)
        bt = _parse_int_arg(body.get("budget_tokens"), "budget_tokens", lo=1) if body.get("budget_tokens") not in (None, "") else None
    except ValueError as e:
        return h._json({"error": str(e)}, 400)
    apply_flag = bool(body.get("apply")) and target.lower() != "markdown"
    kwargs = dict(
        source=str(body.get("source") or "all").strip() or "all",
        target=target,
        selected=selected,
        project=str(body.get("project") or "").strip() or None,
        query=str(body.get("query") or "").strip() or None,
        include_archived=bool(body.get("archived")),
        include_subagents=bool(body.get("subagents")),
        skip_migrated=bool(body.get("skip_migrated", True)),
        valid_projects_only=bool(body.get("valid_projects_only")),
        group_by_project=bool(body.get("group_by_project")),
        strip_thinking=bool(body.get("strip_thinking")),
        budget_tokens=bt,
        limit=lim,
        apply=apply_flag,
    )
    try:
        if apply_flag:
            with ctx._write_lock:
                res = _cv().run_batch_migration(ctx.vault, **kwargs)
                ctx.cache.clear()
        else:
            res = _cv().run_batch_migration(ctx.vault, **kwargs)
    except _cv().SnapshotNotFound as e:
        return h._json({"error": str(e)}, 404)
    except (_cv().BadMigrateTarget, ValueError) as e:
        return h._json({"error": str(e)}, 400)
    if apply_flag:
        cnt = (res.get("counts") or {}).get("migrated", 0)
        _cv().record_ops_event(ctx.vault, "migrate", f"batch→{target}", f"写入 {cnt} 条")
    h._json(res)


def _post_agy_sync(h, ctx: _ServerCtx, body: dict):
    only_ag = str(body["only_agent"]).strip() or None if "only_agent" in body else "zcode"
    try:
        res = _cv().sync_antigravity_archived(
            ctx.vault, project=str(body.get("project") or "").strip() or None,
            apply=bool(body.get("apply")), dedup=bool(body.get("dedup", True)), only_agent=only_ag,
        )
    except _cv().BadMigrateTarget as e:
        return h._json({"error": str(e)}, 400)
    h._json(_agy_sync_json(res))


def _post_agy_batch(h, ctx: _ServerCtx, body: dict):
    try:
        lim = _parse_int_arg(body.get("limit") or 0, "limit")
    except ValueError:
        return h._json({"error": "invalid limit: 需要整数"}, 400)
    ag = str(body.get("agent") if "agent" in body else "zcode").strip()
    try:
        res = _cv().sync_to_antigravity_batch(
            ctx.vault, agent=ag, project=str(body.get("project") or "").strip() or None,
            include_archived=bool(body.get("archived")), limit=lim, apply=bool(body.get("apply")),
        )
    except _cv().BadMigrateTarget as e:
        return h._json({"error": str(e)}, 400)
    h._json(res)


def _post_skills_migrate(h, ctx: _ServerCtx, body: dict):
    import cv_skills as _sk
    sel = body.get("selected")
    if sel is not None and not isinstance(sel, list):
        return h._json({"error": "selected 必须为字符串数组"}, 400)
    ws_raw = str(body.get("workspace") or "").strip()
    try:
        with ctx._write_lock:
            res = _sk.migrate_skills(
                source=str(body.get("source") or "zcode"),
                target=str(body.get("target") or "antigravity"),
                selected=sel,
                include_plugins=bool(body.get("include_plugins")),
                agy_mode=str(body.get("agy_mode") or "skills"),
                plugin_name=str(body.get("plugin_name") or ""),
                conflict=str(body.get("conflict") or "skip"),
                normalize=bool(body.get("normalize", True)),
                workspace_dir=Path(ws_raw) if ws_raw else None,
                apply=bool(body.get("apply")),
                vault=ctx.vault,
                connected_only=bool(body.get("connected_only")),
            )
        if bool(body.get("apply")):
            cnt = (res.get("counts") or {}).get("migrated", 0)
            _cv().record_ops_event(ctx.vault, "migrate", f"skills→{res.get('target', '')}", f"{res.get('source', '')} 写入 {cnt} 项")
        h._json(res)
    except ValueError as e:
        h._json({"error": str(e)}, 400)


def _post_skills_remove(h, ctx: _ServerCtx, body: dict):
    import cv_skills as _sk
    slugs = body.get("slugs")
    if not isinstance(slugs, list):
        return h._json({"error": "slugs 必须为字符串数组"}, 400)
    ws_raw = str(body.get("workspace") or "").strip()
    try:
        with ctx._write_lock:
            res = _sk.remove_skills_api(
                target=str(body.get("target") or ""),
                slugs=slugs,
                agy_mode=str(body.get("agy_mode") or "skills"),
                plugin_name=str(body.get("plugin_name") or ""),
                workspace_dir=Path(ws_raw) if ws_raw else None,
                vault=ctx.vault,
                apply=bool(body.get("apply")),
                connected_only=bool(body.get("connected_only")),
            )
        if bool(body.get("apply")):
            _cv().record_ops_event(ctx.vault, "migrate", "skills-remove", f"{res.get('target', '')} 移除 {res.get('removed', 0)} 项")
        h._json(res)
    except ValueError as e:
        h._json({"error": str(e)}, 400)


def _post_skills_rollback(h, ctx: _ServerCtx, body: dict):
    import cv_skills as _sk
    bid = str(body.get("backup_id") or "").strip()
    try:
        with ctx._write_lock:
            res = _sk.rollback_skill_backup_api(ctx.vault, bid, apply=bool(body.get("apply")))
        if bool(body.get("apply")):
            _cv().record_ops_event(ctx.vault, "migrate", "skills-rollback", f"{bid} 恢复 {res.get('restored', 0)} 项")
        h._json(res)
    except ValueError as e:
        h._json({"error": str(e)}, 400)


GET_ROUTES = {
    "/skills/list": _get_skills_list,
    "/skills/inspect": _get_skills_inspect,
    "/skills/backups": _get_skills_backups,
    "/antigravity/sync": _get_agy_sync,
    "/antigravity/batch": _get_agy_batch,
    "/migrate/batch": _get_migrate_batch,
}


POST_ROUTES = {
    "/migrate": _post_migrate,
    "/migrate_project": _post_migrate_project,
    "/migrate/batch": _post_migrate_batch,
    "/antigravity/sync": _post_agy_sync,
    "/antigravity/batch": _post_agy_batch,
    "/skills/migrate": _post_skills_migrate,
    "/skills/remove": _post_skills_remove,
    "/skills/rollback": _post_skills_rollback,
}
