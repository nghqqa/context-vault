"""迁移保真度预览、跨端导入与交接简报门面及 CLI 入口 (100% 向后兼容 re-export)。"""
from __future__ import annotations

from pathlib import Path

from cv_core import cv_mod as _cv, estimate_text_tokens, live_context  # noqa: F401
from cv_migrate_brief import (  # noqa: F401
    _BRIEF_LINE_CAP,
    _brief_stop_point,
    blocks_to_brief,
    build_handoff_api,
    compress_brief,
    estimate_tokens,
)
from cv_migrate_core import (  # noqa: F401
    _deterministic_session_id,
    _md_project_folder_name,
    _rebuild_markdown_index,
    _record_migration,
    _safe_export_slug,
    _write_grouped_markdown,
    _write_project_index_mds,
    _zcode_project_id,
    blocks_to_claude,
    blocks_to_codex,
    blocks_to_dsh,
    blocks_to_zcode,
    claude_project_dir,
    cmd_diff,
    do_import,
    do_import_zcode,
    utc_z,
)
from cv_migrate_batch import (  # noqa: F401
    _HARNESS_ORDER,
    _canonical_harness,
    _dsh_deduplicate,
    _dsh_projects,
    _infer_migration_target,
    _is_same_harness,
    _load_migrated_targets,
    _validate_mig_target,
    plan_batch_migration,
    run_batch_migration,
)


def _print_import_result(r: dict, target: str):
    if r["new_sid"]:
        print(f"(session_id: {r['new_sid']})")
    where = "已写入真实会话目录" if r["applied"] else "dry-run (vault/outbox/, 加 --apply 才写真实会话目录)"
    detail = ", ".join(f"{k} ×{v}" for k, v in (r.get("dropped_by_type") or {}).items())
    print(f"导入 {r['lines']} 行 → {r['dest']}"
          + (f"  (过滤 {r['dropped']} 块 {detail})" if r["dropped"] else ""))
    print(f"  {where}")
    if target == "codex" and r["applied"]:
        if r.get("desktop_registered"):
            bak = f"（已自动备份至 {r['backup']}）" if r.get("backup") else ""
            print(f"  验证: 已写入 Codex / ChatGPT 桌面端并保留项目目录{bak}，重新打开 ChatGPT / Codex 即可查看")
        else:
            print("  验证: codex resume --last 或 codex resume <session-id>")
    if target == "claude" and r["applied"]:
        print("  验证: claude --resume (会话列表应出现迁移会话)")
    if target == "antigravity" and r["applied"]:
        print("  验证: 完全关闭并重启 Antigravity 后在对应项目下查看导入会话")
    if target == "dsh" and r["applied"]:
        print("  验证: 打开或重启 DeepSeek Harness，在对应工作区会话列表查看导入会话")


def _check_single_sid_agent(vault: Path, sid: str, agent: str | None):
    agents = _cv()._parse_agent_filter(agent)
    if not agents:
        return
    env = _cv().load_snapshot(vault, sid)
    src_ag = ((env.get("capture") or {}).get("agent") or "").lower()
    if src_ag not in agents:
        raise _cv().BadMigrateTarget(f"快照 {sid} 来源为 {src_ag or 'unknown'!r}，不符合指定 --agent={agent!r}")


def cmd_import(args):
    from contextlib import ExitStack
    import cv_codex

    vault = _cv().vault_dir(args)
    sid = getattr(args, "snapshot_id", None)
    project = getattr(args, "project", None)
    req_agent = getattr(args, "agent", None)
    valid_proj = bool(getattr(args, "valid_projects_only", False))
    group_proj = bool(getattr(args, "group_by_project", False))
    if sid:
        _check_single_sid_agent(vault, sid, req_agent)
        kw = dict(budget_tokens=getattr(args, "budget_tokens", None))
        if group_proj and args.target == "markdown":
            kw["group_by_project"] = True
        r = _cv().do_import(vault, sid, args.target, args.apply, args.strip_thinking, **kw)
        _print_import_result(r, args.target)
        return
    if project and args.target != "dsh":
        items = _cv()._resolve_project_items(
            vault,
            project,
            include_subagents=getattr(args, "include_subagents", False),
            limit=getattr(args, "limit", 0),
            include_archived=getattr(args, "include_archived", False),
            agent=req_agent,
        )
        if valid_proj:
            items = [it for it in items if cv_codex.is_valid_project_cwd(it.get("cwd"))]
        if not items:
            print(f"未找到匹配项目「{project}」的顶层主对话")
            return
        use_cd = bool(args.target == "codex" and args.apply and cv_codex.has_codex_desktop())
        eff_group_md = bool(args.target == "markdown" and group_proj)
        grouped_meta: list[dict] = []
        receipts, conflicts = [], []
        with ExitStack() as stack:
            codex_ctx = stack.enter_context(cv_codex.CodexDesktopSession(vault)) if use_cd else None
            for it in items:
                kw = dict(budget_tokens=getattr(args, "budget_tokens", None))
                if eff_group_md:
                    kw.update(group_by_project=True, defer_index=True)
                if codex_ctx is not None:
                    kw["codex_ctx"] = codex_ctx
                try:
                    r = _cv().do_import(vault, it["id"], args.target, args.apply, args.strip_thinking, **kw)
                except cv_codex.MigrationConflict as exc:
                    conflicts.append(f"{it['id']}: {exc}")
                    continue
                receipts.append((it, r))
                if eff_group_md and r.get("dest"):
                    grouped_meta.append({**it, "dest": r["dest"]})
        if eff_group_md and grouped_meta:
            _write_project_index_mds(vault, grouped_meta)
        for it, r in receipts:
            print(f"\n[{it['id']}] {it['cwd'] or '(无项目)'} — {(it['title'] or '(无标题)')[:50]}")
            _print_import_result(r, args.target)
        print(f"\n共导入 {len(receipts)} 条主对话 → {args.target}")
        if conflicts:
            print("\n".join(conflicts))
            raise SystemExit(1)
        return
    if req_agent or valid_proj or group_proj or project:
        res = run_batch_migration(
            vault,
            project=project,
            source=req_agent or "all",
            target=args.target,
            include_archived=getattr(args, "include_archived", False),
            include_subagents=getattr(args, "include_subagents", False),
            skip_migrated=not bool(getattr(args, "no_skip_migrated", False)),
            valid_projects_only=valid_proj,
            group_by_project=group_proj,
            strip_thinking=getattr(args, "strip_thinking", False),
            budget_tokens=getattr(args, "budget_tokens", None),
            limit=getattr(args, "limit", 0),
            apply=bool(args.apply),
        )
        c = res["counts"]
        mode = "写入目标目录" if res["applied"] else "dry-run (vault/outbox/)"
        print(f"整端批量迁移 [{res['source']} -> {res['target']}] ({mode}): "
              f"成功 {c['migrated']} · 跳过已迁移 {c['skipped_migrated']} · "
              f"同源跳过 {c['skipped_same_origin']} · 重复跳过 {c['skipped_duplicate']} · "
              f"失败 {c['failed']} · 总行数 {c['total_lines']}")
        if res.get("codex_backup"):
            print(f"  Codex 状态备份: {res['codex_backup']}")
        if res.get("dropped_by_type"):
            print("  桌面端过滤: " + ", ".join(f"{k} ×{v}" for k, v in res["dropped_by_type"].items()))
        if res.get("dest_dir"):
            print(f"  输出位置: {res['dest_dir']}")
        for item in res.get("issues", []):
            print(f"  {item['id']}: {item['error']}")
        if c["failed"]:
            raise SystemExit(1)
        return
    raise SystemExit("请指定 snapshot_id、--project <项目名/路径> 或 --agent <来源>")


def cmd_migrate(args):
    sid = _cv().cmd_export(args)
    class A:
        pass
    a = A(); a.vault = args.vault; a.snapshot_id = sid
    cmd_diff(a)
    print()
    if not args.yes:
        try:
            ans = input("继续导入? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            # 非交互管道 (< /dev/null) 或 Ctrl+C: 按"取消"处理 — 保留已导出快照, 干净退出不抛栈
            print("已取消 (无交互输入; 快照已留存于 vault)")
            return
        if ans != "y":
            print("已中止 (快照已留存于 vault)")
            return
    a.target, a.apply, a.strip_thinking = args.target, args.apply, args.strip_thinking
    a.budget_tokens = getattr(args, "budget_tokens", None)
    cmd_import(a)
