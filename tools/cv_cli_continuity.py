"""v0.19.0 连续工作 CLI 命令族: cv project / cv task / cv mcp-policy / 增强版 cv resume。"""
from __future__ import annotations

import json
import os
import sqlite3

from cv_continuity_db import ContinuityError, ProjectAmbiguityError, ProjectNotFoundError, RevisionConflictError
from cv_core import atomic_write_text, vault_dir


def _print_json(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_project(args) -> None:
    import cv_project_hub as PH

    vault = vault_dir(args)
    sub = args.proj_cmd
    fmt = getattr(args, "format", "text")
    try:
        if sub == "list":
            items = PH.list_projects(vault, include_archived=bool(args.include_archived), read_only=True)
            if fmt == "json":
                return _print_json({"projects": items, "total": len(items)})
            if not items:
                print("暂无项目记录。")
                return
            for p in items:
                tag = "[已归档] " if p["archived"] else ("[自动识别] " if p["is_auto"] else "")
                ws_s = f" · 工作线 {p['workstream_count']}" if p["workstream_count"] else ""
                print(f"{tag}{p['display_name']}  ({p['project_id']})  会话 {p['session_count']}{ws_s}")
                for s in p["sources"]:
                    print(f"    目录: {s['path']}")
        elif sub == "show":
            p = PH.resolve_project_scope(vault, args.project, read_only=True)
            if fmt == "json":
                return _print_json(p)
            print(f"{p['display_name']} ({p['project_id']}) · 状态 {p['status']}")
            if p.get("description"):
                print(f"  描述: {p['description']}")
            for s in p["sources"]:
                print(f"  目录: {s['path']} (会话 {s['session_count']})")
            for w in p["workstreams"]:
                print(f"  工作线: {w['name']} [{w['status']}] ({w['workstream_id']})")
            for a in p["aliases"]:
                print(f"  别名: {a['alias']}")
        elif sub == "create":
            p = PH.create_project(
                vault, args.name, description=args.description or "",
                paths=args.path or None, aliases=args.alias or None, workstreams=args.workstream or None,
            )
            if fmt == "json":
                return _print_json(p)
            print(f"已创建项目: {p['display_name']} ({p['project_id']})")
        elif sub == "link":
            p = PH.link_project_path(vault, args.project, args.path, workstream_ref=args.workstream or "", note=args.note or "")
            if fmt == "json":
                return _print_json(p)
            print(f"已关联目录 {args.path} → {p['display_name']} ({p['project_id']})")
        elif sub == "unlink":
            p = PH.unlink_project_path(vault, args.project, args.path, note=args.note or "")
            if fmt == "json":
                return _print_json(p)
            print(f"已解除关联（原始快照已保留）: {args.path} ← {p['display_name']}")
        elif sub == "archive":
            p = PH.archive_project(vault, args.project, archived=not bool(args.restore), reason=args.reason or "")
            if fmt == "json":
                return _print_json(p)
            print(f"项目 {p['display_name']} 已{'恢复' if args.restore else '归档'}")
        elif sub == "workstream-add":
            w = PH.create_workstream(vault, args.project, args.name, description=args.description or "")
            if fmt == "json":
                return _print_json(w)
            print(f"已创建工作线: {w['name']} ({w['workstream_id']})")
        elif sub == "merge-preview":
            res = PH.preview_project_merge(vault, args.source, args.target)
            if fmt == "json":
                return _print_json(res)
            print(f"合并预览: {res['source']['display_name']} → {res['target']['display_name']}")
            print(f"  影响目录: {len(res['impact']['paths_to_move'])} · 会话: {res['impact']['sessions_affected']} · 任务: {res['impact']['tasks_to_move']}")
            for w in res["warnings"]:
                print(f"  提示: {w}")
        elif sub == "merge":
            if not args.confirm:
                raise ContinuityError("合并项目必须显式传入 --confirm（建议先执行 merge-preview）")
            res = PH.merge_projects(vault, args.source, args.target)
            if fmt == "json":
                return _print_json(res)
            print(f"已合并至 {res['display_name']} ({res['project_id']}) · 撤销事件 #{res['merge_event_id']}")
        elif sub == "undo":
            res = PH.undo_link_event(vault, args.event_id)
            if fmt == "json":
                return _print_json(res)
            print(f"已撤销关联事件 #{res['undone_event_id']} ({res['action']})")
    except (ContinuityError, ProjectNotFoundError, ProjectAmbiguityError, ValueError, sqlite3.Error) as exc:
        raise SystemExit(f"错误: {exc}") from exc


def cmd_task(args) -> None:
    import cv_tasks as T

    vault = vault_dir(args)
    sub = args.task_cmd
    fmt = getattr(args, "format", "text")
    try:
        if sub == "list":
            items = T.list_tasks(
                vault, project_ref=args.project or None, workstream_ref=args.workstream or None,
                status=args.status or None, limit=args.limit,
            )
            if fmt == "json":
                return _print_json({"tasks": items, "total": len(items)})
            if not items:
                print("暂无待办任务。")
                return
            for t in items:
                ws = f" [{t['workstream_name']}]" if t.get("workstream_name") else ""
                print(f"[{t['status_label']}] {t['task_id']} (rev={t['revision']}){ws} {t['title']}")
                if t.get("blocked_reason"):
                    print(f"    阻塞原因: {t['blocked_reason']}")
        elif sub == "add":
            t = T.create_task(
                vault, args.project, args.title,
                workstream_ref=args.workstream or "",
                description=args.description or "",
                priority=args.priority,
                source_snapshot=args.snapshot or "",
                source_block=args.block,
                idempotency_key=args.idempotency_key or "",
                actor="user",
            )
            if fmt == "json":
                return _print_json(t)
            dup = "（幂等复用已有任务）" if t.get("deduplicated") else ""
            print(f"已创建任务 {t['task_id']} (rev={t['revision']}){dup}: {t['title']}")
        elif sub == "update":
            t = T.update_task(
                vault, args.id,
                expected_revision=args.revision,
                status=args.status,
                title=args.title,
                description=args.description,
                blocked_reason=args.blocked_reason,
                priority=args.priority,
                note=args.note or "",
                actor="user",
            )
            if fmt == "json":
                return _print_json(t)
            print(f"已更新任务 {t['task_id']} → [{t['status_label']}] (rev={t['revision']})")
        elif sub == "done":
            t = T.update_task(vault, args.id, expected_revision=args.revision, status="done", note=args.note or "", actor="user")
            if fmt == "json":
                return _print_json(t)
            print(f"已标记完成: {t['task_id']} (rev={t['revision']} · 验证={t['verification_status']} · 验收={t['acceptance_status']})")
        elif sub == "reopen":
            t = T.update_task(vault, args.id, expected_revision=args.revision, status="todo", note=args.note or "重新打开", actor="user", action="reopen")
            if fmt == "json":
                return _print_json(t)
            print(f"已重新打开: {t['task_id']} → [{t['status_label']}] (rev={t['revision']})")
        elif sub == "history":
            evs = T.get_task_history(vault, args.id)
            if fmt == "json":
                return _print_json({"task_id": args.id, "events": evs})
            if not evs:
                print("暂无历史变更。")
                return
            for e in evs:
                print(f"  {e['created_at']} · {e['action']} · by {e['actor']} · rev {e['revision_before']}→{e['revision_after']} {e['note']}")
    except (ContinuityError, ProjectNotFoundError, ProjectAmbiguityError, RevisionConflictError, ValueError, sqlite3.Error) as exc:
        raise SystemExit(f"错误: {exc}") from exc


def cmd_mcp_policy(args) -> None:
    import cv_mcp_policy as MP

    vault = vault_dir(args)
    fmt = getattr(args, "format", "text")
    try:
        if args.pol_cmd == "set":
            allowed = args.allow_project if args.allow_project is not None else None
            if args.clear_allowed_projects:
                allowed = []
            res = MP.set_mcp_policy(vault, write_mode=args.mode, allowed_projects=allowed)
        else:
            res = MP.get_mcp_policy(vault)
        if fmt == "json":
            return _print_json(res)
        print(f"MCP 新增写入策略: {res['write_mode']}")
        print(f"允许项目范围: {', '.join(res['allowed_projects']) if res['allowed_projects'] else '未限制（仅受只读/写入模式控制）'}")
    except (ContinuityError, ValueError) as exc:
        raise SystemExit(f"错误: {exc}") from exc


def cmd_project_handoff_from_cli(args) -> None:
    import cv_handoff_project as HP
    from pathlib import Path

    vault = vault_dir(args)
    if getattr(args, "no_redact", False):
        redact_flag = False
    else:
        redact_flag = bool(getattr(args, "redact", False)) or (os.environ.get("CV_REDACT_SECRETS") == "1")
    try:
        res = HP.build_project_handoff(
            vault,
            args.project_id,
            workstream_ref=getattr(args, "workstream", None),
            task_id=getattr(args, "task_id", None),
            confirmed_only=bool(getattr(args, "confirmed_only", False)),
            include_unverified=not bool(getattr(args, "confirmed_only", False)),
            include_memories=not bool(getattr(args, "no_memories", False)),
            budget_tokens=args.budget_tokens,
            redact=redact_flag,
            fmt=args.format,
        )
        out_text = json.dumps(res, ensure_ascii=False, indent=2) if args.format == "json" else res["brief"]
        if args.output:
            out_p = Path(args.output)
            if out_p.exists() and not args.force:
                raise SystemExit(f"目标文件已存在（加 --force 覆盖）: {out_p}")
            out_p.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(out_p, out_text)
            print(f"已写入交接包: {out_p}")
        else:
            print(out_text)
    except (ContinuityError, ProjectNotFoundError, ProjectAmbiguityError, ValueError, sqlite3.Error, OSError) as exc:
        raise SystemExit(f"错误: {exc}") from exc


def register_continuity_cli(sub) -> None:
    proj = sub.add_parser("project", help="统一项目中心：管理项目、多目录关联、工作线与合并")
    psub = proj.add_subparsers(dest="proj_cmd", required=True)
    pl = psub.add_parser("list", help="列出所有项目")
    pl.add_argument("--include-archived", action="store_true")
    pl.add_argument("--format", choices=("text", "json"), default="text")
    pl.set_defaults(func=cmd_project)

    psh = psub.add_parser("show", help="查看单个项目详情")
    psh.add_argument("--project", required=True)
    psh.add_argument("--format", choices=("text", "json"), default="text")
    psh.set_defaults(func=cmd_project)

    pc = psub.add_parser("create", help="创建新项目")
    pc.add_argument("--name", required=True)
    pc.add_argument("--description", default="")
    pc.add_argument("--path", action="append")
    pc.add_argument("--alias", action="append")
    pc.add_argument("--workstream", action="append")
    pc.add_argument("--format", choices=("text", "json"), default="text")
    pc.set_defaults(func=cmd_project)

    plk = psub.add_parser("link", help="关联工作目录到项目")
    plk.add_argument("--project", required=True)
    plk.add_argument("--path", required=True)
    plk.add_argument("--workstream", default="")
    plk.add_argument("--note", default="")
    plk.add_argument("--format", choices=("text", "json"), default="text")
    plk.set_defaults(func=cmd_project)

    pul = psub.add_parser("unlink", help="解除目录关联（不删快照）")
    pul.add_argument("--project", required=True)
    pul.add_argument("--path", required=True)
    pul.add_argument("--note", default="")
    pul.add_argument("--format", choices=("text", "json"), default="text")
    pul.set_defaults(func=cmd_project)

    par = psub.add_parser("archive", help="归档或恢复项目")
    par.add_argument("--project", required=True)
    par.add_argument("--restore", action="store_true")
    par.add_argument("--reason", default="")
    par.add_argument("--format", choices=("text", "json"), default="text")
    par.set_defaults(func=cmd_project)

    pws = psub.add_parser("workstream-add", help="为项目新增工作线")
    pws.add_argument("--project", required=True)
    pws.add_argument("--name", required=True)
    pws.add_argument("--description", default="")
    pws.add_argument("--format", choices=("text", "json"), default="text")
    pws.set_defaults(func=cmd_project)

    pmp = psub.add_parser("merge-preview", help="预览合并影响")
    pmp.add_argument("--source", required=True)
    pmp.add_argument("--target", required=True)
    pmp.add_argument("--format", choices=("text", "json"), default="text")
    pmp.set_defaults(func=cmd_project)

    pm = psub.add_parser("merge", help="合并两个项目（需 --confirm）")
    pm.add_argument("--source", required=True)
    pm.add_argument("--target", required=True)
    pm.add_argument("--confirm", action="store_true")
    pm.add_argument("--format", choices=("text", "json"), default="text")
    pm.set_defaults(func=cmd_project)

    pu = psub.add_parser("undo", help="撤销一次关联或合并事件")
    pu.add_argument("--event-id", type=int, required=True)
    pu.add_argument("--format", choices=("text", "json"), default="text")
    pu.set_defaults(func=cmd_project)

    tsk = sub.add_parser("task", help="跨 AI 共享待办管理")
    tsub = tsk.add_subparsers(dest="task_cmd", required=True)
    tl = tsub.add_parser("list", help="列出待办")
    tl.add_argument("--project", default="")
    tl.add_argument("--workstream", default="")
    tl.add_argument("--status", default="")
    tl.add_argument("--limit", type=int, default=100)
    tl.add_argument("--format", choices=("text", "json"), default="text")
    tl.set_defaults(func=cmd_task)

    ta = tsub.add_parser("add", help="新增待办")
    ta.add_argument("--project", required=True)
    ta.add_argument("--title", required=True)
    ta.add_argument("--workstream", default="")
    ta.add_argument("--description", default="")
    ta.add_argument("--priority", choices=("low", "normal", "high", "critical"), default="normal")
    ta.add_argument("--snapshot", default="")
    ta.add_argument("--block", type=int, default=None)
    ta.add_argument("--idempotency-key", default="")
    ta.add_argument("--format", choices=("text", "json"), default="text")
    ta.set_defaults(func=cmd_task)

    tu = tsub.add_parser("update", help="更新待办状态或内容")
    tu.add_argument("--id", required=True)
    tu.add_argument("--status", choices=("todo", "in_progress", "blocked", "paused", "done", "cancelled"), default=None)
    tu.add_argument("--title", default=None)
    tu.add_argument("--description", default=None)
    tu.add_argument("--blocked-reason", default=None)
    tu.add_argument("--priority", choices=("low", "normal", "high", "critical"), default=None)
    tu.add_argument("--revision", type=int, default=None)
    tu.add_argument("--note", default="")
    tu.add_argument("--format", choices=("text", "json"), default="text")
    tu.set_defaults(func=cmd_task)

    td = tsub.add_parser("done", help="标记任务完成")
    td.add_argument("--id", required=True)
    td.add_argument("--revision", type=int, default=None)
    td.add_argument("--note", default="")
    td.add_argument("--format", choices=("text", "json"), default="text")
    td.set_defaults(func=cmd_task)

    tr = tsub.add_parser("reopen", help="重新打开已完成/已取消任务")
    tr.add_argument("--id", required=True)
    tr.add_argument("--revision", type=int, default=None)
    tr.add_argument("--note", default="")
    tr.add_argument("--format", choices=("text", "json"), default="text")
    tr.set_defaults(func=cmd_task)

    th = tsub.add_parser("history", help="查看任务状态变更历史")
    th.add_argument("--id", required=True)
    th.add_argument("--format", choices=("text", "json"), default="text")
    th.set_defaults(func=cmd_task)

    pol = sub.add_parser("mcp-policy", help="配置本地 MCP 新增写入权限与项目范围")
    polsub = pol.add_subparsers(dest="pol_cmd", required=True)
    ps = polsub.add_parser("show", help="查看当前 MCP 权限策略")
    ps.add_argument("--format", choices=("text", "json"), default="text")
    ps.set_defaults(func=cmd_mcp_policy)

    pset = polsub.add_parser("set", help="显式更新 MCP 权限策略")
    pset.add_argument("--mode", choices=("disabled", "tasks_only"), default=None)
    pset.add_argument("--allow-project", action="append", default=None)
    pset.add_argument("--clear-allowed-projects", action="store_true")
    pset.add_argument("--format", choices=("text", "json"), default="text")
    pset.set_defaults(func=cmd_mcp_policy)

    at = sub.add_parser("autotrack", help="自动工作追踪：设置、时间线、历史回溯与撤销")
    atsub = at.add_subparsers(dest="at_cmd", required=True)
    at_st = atsub.add_parser("status", help="查看当前追踪状态与模式")
    at_st.add_argument("--format", choices=("text", "json"), default="text")
    at_st.set_defaults(func=cmd_autotrack)

    at_m = atsub.add_parser("mode", help="设置追踪模式 (manual / assisted；正式版暂未开放 auto_organize)")
    at_m.add_argument("value", choices=("manual", "assisted"))
    at_m.add_argument("--format", choices=("text", "json"), default="text")
    at_m.set_defaults(func=cmd_autotrack)

    at_ev = atsub.add_parser("events", help="查看自动整理的工作事件")
    at_ev.add_argument("--project", default="")
    at_ev.add_argument("--limit", type=int, default=30)
    at_ev.add_argument("--format", choices=("text", "json"), default="text")
    at_ev.set_defaults(func=cmd_autotrack)

    at_bf = atsub.add_parser("backfill", help="显式按范围回溯历史会话")
    at_bf.add_argument("--scope", choices=("24h", "7d", "30d", "all"), default="7d")
    at_bf.add_argument("--project", default="")
    at_bf.add_argument("--limit", type=int, default=50)
    at_bf.add_argument("--dry-run", action="store_true")
    at_bf.add_argument("--format", choices=("text", "json"), default="text")
    at_bf.set_defaults(func=cmd_autotrack)

    at_un = atsub.add_parser("undo", help="撤销一次自动整理操作")
    at_un.add_argument("undo_id", type=int)
    at_un.add_argument("--format", choices=("text", "json"), default="text")
    at_un.set_defaults(func=cmd_autotrack)

    at_cl = atsub.add_parser("clear", help="清除未确认候选（保留原始快照与已确认待办）")
    at_cl.add_argument("--project", default="")
    at_cl.add_argument("--confirm", action="store_true")
    at_cl.add_argument("--format", choices=("text", "json"), default="text")
    at_cl.set_defaults(func=cmd_autotrack)


def cmd_autotrack(args) -> None:
    import cv_autotrack as AT
    vault = vault_dir(args)
    fmt = getattr(args, "format", "text")
    sub = args.at_cmd
    try:
        if sub == "status":
            res = AT.get_autotrack_settings(vault)
            if fmt == "json":
                return _print_json(res)
            print(f"自动工作追踪模式: {res['mode_label']} ({res['mode']})")
            print(f"运行状态: {'已暂停' if res['paused'] else '运行中'} · 待处理队列: {res['pending_queue']} · 失败: {res['failed_queue']}")
            if res["last_run_at"]:
                print(f"最近整理: {res['last_run_at']} · {res['last_summary']}")
        elif sub == "mode":
            res = AT.update_autotrack_settings(vault, mode=args.value)
            if fmt == "json":
                return _print_json(res)
            print(f"已切换自动工作追踪模式为: {res['mode_label']} ({res['mode']})")
        elif sub == "events":
            res = AT.list_work_events(vault, project_id=args.project or None, limit=args.limit)
            if fmt == "json":
                return _print_json(res)
            for e in res["events"]:
                cf = " [冲突]" if e["has_conflict"] else ""
                print(f"  {e['ts'][:19]} [{e['event_label']}]{cf} {e['summary']} ({e['origin_label']})")
        elif sub == "backfill":
            if args.dry_run:
                res = AT.estimate_backfill(vault, scope=args.scope, project_ref=args.project or None)
                if fmt == "json":
                    return _print_json(res)
                print(f"预计回溯范围 {args.scope}: {res['snapshots']} 份快照（约 {res['estimated_seconds']}s）")
            else:
                res = AT.enqueue_backfill(vault, scope=args.scope, project_ref=args.project or None, limit=args.limit)
                proc = AT.process_queue_batch(vault, max_items=min(args.limit, 25), yield_sec=0.0)
                out = {**res, "processed": proc}
                if fmt == "json":
                    return _print_json(out)
                print(f"已回溯入队 {res['enqueued']} 份快照，本次处理 {proc['processed']} 份，新增 {proc['events_added']} 条事件")
        elif sub == "undo":
            res = AT.undo_autotrack(vault, args.undo_id)
            if fmt == "json":
                return _print_json(res)
            if not res.get("ok"):
                raise SystemExit(f"撤销未执行: {res.get('error')}")
            print(f"已撤销操作 #{res['undo_id']} ({res['undone_action']})")
        elif sub == "clear":
            if not args.confirm:
                raise ContinuityError("清除未确认候选需要显式传入 --confirm（不会影响原始快照与已确认待办）")
            res = AT.clear_derived_data(vault, project_id=args.project or None, keep_confirmed=True)
            if fmt == "json":
                return _print_json(res)
            print(f"已清除未确认候选 {res['events_deleted']} 条（原始聊天与已确认待办未受影响）")
    except (ContinuityError, ProjectNotFoundError, ValueError, sqlite3.Error) as exc:
        raise SystemExit(f"错误: {exc}") from exc
