"""批量迁移规划、目标校验与调度 (单向依赖 cv_migrate_core)。"""
from __future__ import annotations

from collections import Counter
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import time

from cv_core import cv_mod as _cv
from cv_migrate_core import _write_project_index_mds


_HARNESS_ORDER = ("zcode", "claude", "codex", "antigravity", "dsh")


def _canonical_harness(agent: str | None) -> str:
    a = (agent or "").strip().lower()
    if a in ("claude", "claude-code", "claude-transcript"):
        return "claude"
    return a or "unknown"


def _is_same_harness(src_agent: str | None, target: str) -> bool:
    tgt = str(target or "").strip().lower()
    return bool(tgt) and tgt != "markdown" and _canonical_harness(src_agent) == tgt


def _infer_migration_target(entry: dict) -> str:
    t = str(entry.get("target") or "").strip().lower()
    if t:
        return t
    norm = str(entry.get("dest") or "").replace("\\", "/").lower()
    if "/.codex/" in norm or "/rollout-" in norm:
        return "codex"
    if "/.claude/" in norm:
        return "claude"
    if "/.gemini/antigravity/" in norm:
        return "antigravity"
    if "/.dsh/" in norm:
        return "dsh"
    if "/.zcode/" in norm or norm.endswith("/db.sqlite"):
        return "zcode"
    return ""


def _load_migrated_targets(vault: Path) -> set[tuple[str, str]]:
    """读取 vault/migrations.jsonl -> {(source_sid, target)}，非 zcode 目标仅当目标文件仍存在时计为已迁移。"""
    p = vault / "migrations.jsonl"
    if not p.is_file():
        return set()
    out: set[tuple[str, str]] = set()
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        sid = str(e.get("source") or "").strip()
        tgt = _infer_migration_target(e)
        dest = str(e.get("dest") or "").strip()
        if not sid or not tgt:
            continue
        if tgt == "zcode" or (dest and Path(dest).is_file()):
            out.add((sid, tgt))
    return out


def _validate_mig_target(target: str) -> str:
    tgt = str(target or "").strip().lower()
    if tgt not in ("markdown", "codex", "claude", "antigravity", "zcode", "dsh") \
            and tgt not in _cv().SMIGRATE_TARGETS:
        raise _cv().BadMigrateTarget(
            f"未知迁移目标: {target!r} (可选 {'|'.join(_cv().SMIGRATE_TARGETS)}|markdown|zcode|dsh)"
        )
    return tgt


def _dsh_projects(items: list[dict]) -> list[dict]:
    import cv_dsh

    roots = {cwd: cv_dsh.project_cwd(cwd) for cwd in {it.get("cwd") or "" for it in items}}
    return [{**it, "cwd": roots[it.get("cwd") or ""]} for it in items]


def _dsh_deduplicate(vault: Path, items: list[dict], existing: list[dict]) -> int:
    """只对同一来源 ID、相同目标项目和完整对话一致的副本去重。"""
    refs = Counter(it.get("session_ref") for it in items if it.get("status") == "ready")
    existing = [it for it in existing if it.get("session_ref") in refs]
    refs.update(it.get("session_ref") for it in existing)
    seen = {}
    skipped = 0
    for it in existing + items:
        ref = it.get("session_ref")
        if not ref or refs[ref] < 2 or it.get("status") not in (None, "ready"):
            continue
        try:
            env = _cv().load_snapshot(vault, it["id"])
        except (OSError, ValueError, _cv().SnapshotNotFound):
            continue
        if not env.get("conversation"):
            continue
        data = json.dumps(env["conversation"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        key = (ref, os.path.normcase(it["cwd"]), hashlib.sha256(data.encode()).digest())
        original = seen.setdefault(key, it["id"])
        if original != it["id"] and it.get("status") == "ready":
            it.update(status="skip_duplicate", duplicate_of=original)
            skipped += 1
    return skipped


def plan_batch_migration(
    vault: Path,
    *,
    source: str = "all",
    target: str = "codex",
    project: str | None = None,
    query: str | None = None,
    include_archived: bool = False,
    include_subagents: bool = False,
    skip_migrated: bool = True,
    valid_projects_only: bool = False,
    limit: int = 0,
    ui_limit: int = 300,
) -> dict:
    """盘点并预演整端 / 批量跨 Harness 会话迁移计划 (纯只读)。"""
    import cv_codex

    tgt = _validate_mig_target(target)
    c = _cv()
    all_top = c.resolve_top_conversations(
        vault,
        include_subagents=bool(include_subagents),
        include_archived=bool(include_archived),
    )
    src_counts: dict[str, int] = {}
    for it in all_top:
        ca = _canonical_harness(it.get("agent"))
        src_counts[ca] = src_counts.get(ca, 0) + 1
    sources = [
        {"agent": ag, "count": cnt}
        for ag, cnt in sorted(
            src_counts.items(),
            key=lambda kv: (_HARNESS_ORDER.index(kv[0]) if kv[0] in _HARNESS_ORDER else 99, kv[0]),
        )
        if cnt > 0
    ]

    src_raw = str(source or "all").strip().lower()
    if not src_raw or src_raw == "all":
        want_sources = None
        src_norm = "all"
    else:
        want_sources = {_canonical_harness(x) for x in src_raw.split(",") if x.strip()}
        src_norm = ",".join(sorted(want_sources)) if len(want_sources) > 1 else next(iter(want_sources))

    src_items = [
        it for it in all_top
        if want_sources is None or _canonical_harness(it.get("agent")) in want_sources
    ]
    if tgt == "dsh":
        src_items = _dsh_projects(src_items)
    if valid_projects_only:
        src_items = [it for it in src_items if cv_codex.is_valid_project_cwd(it.get("cwd"))]

    proj_groups: dict[str, dict] = {}
    for it in src_items:
        cwd = it.get("cwd") or ""
        if c._is_ungrouped_cwd(cwd):
            key = "__ungrouped__"
            name = "未关联工作区"
        else:
            key = cwd
            norm_p = cwd.replace("\\", "/").rstrip("/")
            name = norm_p.rsplit("/", 1)[-1] or cwd
        grp = proj_groups.get(key)
        if grp is None:
            proj_groups[key] = {"cwd": key, "name": name, "count": 1}
        else:
            grp["count"] += 1
    projects = sorted(proj_groups.values(), key=lambda g: (-g["count"], g["name"].lower()))[:200]

    proj_filter = str(project or "").strip()
    if proj_filter:
        if proj_filter == "__ungrouped__":
            matched = [it for it in src_items if c._is_ungrouped_cwd(it.get("cwd") or "")]
        else:
            matched = [it for it in src_items if c._norm_project_match(it.get("cwd") or "", proj_filter)]
            matched = c._prefer_exact_project(matched, proj_filter)
    else:
        matched = list(src_items)

    q_str = str(query or "").strip().lower()
    if q_str:
        matched = [
            it for it in matched
            if q_str in (it.get("id") or "").lower()
            or q_str in (it.get("title") or "").lower()
            or q_str in (it.get("cwd") or "").lower()
            or q_str in (it.get("agent") or "").lower()
        ]

    if limit and limit > 0:
        matched = matched[:limit]

    migrated_set = _load_migrated_targets(vault)
    annotated: list[dict] = []
    c_ready = c_mig = c_same = 0
    for it in matched:
        ca = _canonical_harness(it.get("agent"))
        same_origin = _is_same_harness(ca, tgt)
        migrated = (tgt != "markdown") and ((it["id"], tgt) in migrated_set)
        if same_origin:
            st = "skip_same_origin"
            c_same += 1
        elif skip_migrated and migrated:
            st = "skip_migrated"
            c_mig += 1
        else:
            st = "ready"
            c_ready += 1
        annotated.append({
            "id": it["id"],
            "agent": it.get("agent") or "",
            "canonical_agent": ca,
            "session_ref": it.get("session_ref") or "",
            "cwd": it.get("cwd") or "",
            "title": it.get("title") or "",
            "blocks_total": int(it.get("blocks_total") or 0),
            "created_at": it.get("created_at") or "",
            "same_origin": same_origin,
            "migrated": migrated,
            "status": st,
        })

    duplicates = 0
    if tgt == "dsh":
        existing = [it for it in all_top if skip_migrated and (it["id"], tgt) in migrated_set]
        duplicates = _dsh_deduplicate(vault, annotated, _dsh_projects(existing))
        c_ready -= duplicates
    shown = annotated[:ui_limit] if ui_limit and ui_limit > 0 else annotated
    return {
        "source": src_norm,
        "target": tgt,
        "valid_projects_only": bool(valid_projects_only),
        "codex_desktop_detected": bool(cv_codex.has_codex_desktop()),
        "total_all": len(all_top),
        "total": len(annotated),
        "sources": sources,
        "projects": projects,
        "counts": {
            "total": len(annotated),
            "ready": c_ready,
            "skip_migrated": c_mig,
            "skip_same_origin": c_same,
            "skip_duplicate": duplicates,
            "projects": len(projects),
        },
        "items": shown,
        "truncated": len(annotated) > len(shown),
    }


def run_batch_migration(
    vault: Path,
    *,
    source: str = "all",
    target: str = "codex",
    selected: list[str] | None = None,
    project: str | None = None,
    query: str | None = None,
    include_archived: bool = False,
    include_subagents: bool = False,
    skip_migrated: bool = True,
    valid_projects_only: bool = False,
    group_by_project: bool = False,
    strip_thinking: bool = False,
    budget_tokens: int | None = None,
    limit: int = 0,
    apply: bool = False,
) -> dict:
    """执行整端 / 多选会话批量迁移 (默认 dry-run 至 outbox; apply=True 写入真实目录并单条容错)。"""
    from contextlib import ExitStack
    import cv_codex

    tgt = _validate_mig_target(target)
    eff_apply = bool(apply) and tgt != "markdown"
    eff_group_md = bool(group_by_project and tgt == "markdown")
    t0 = time.time()
    plan = plan_batch_migration(
        vault,
        source=source,
        target=tgt,
        project=project,
        query=query,
        include_archived=include_archived,
        include_subagents=include_subagents,
        skip_migrated=skip_migrated,
        valid_projects_only=valid_projects_only,
        limit=limit,
        ui_limit=0,
    )
    c = _cv()
    if selected is not None:
        if not isinstance(selected, list):
            raise ValueError("selected 必须为快照 ID 数组")
        want_ids: list[str] = []
        seen_ids: set[str] = set()
        for raw in selected:
            sid = str(raw or "").strip()
            if sid and sid not in seen_ids:
                seen_ids.add(sid)
                want_ids.append(sid)
        if not want_ids:
            raise ValueError("请至少选择一条要迁移的会话")
        by_plan = {it["id"]: it for it in plan["items"]}
        need_fallback = [sid for sid in want_ids if sid not in by_plan]
        by_all = {}
        if need_fallback:
            all_ever = c.resolve_top_conversations(vault, include_subagents=True, include_archived=True)
            by_all = {it["id"]: it for it in all_ever}
        migrated_set = _load_migrated_targets(vault)
        candidates: list[dict] = []
        for sid in want_ids:
            it = by_plan.get(sid)
            if it is not None:
                candidates.append(it)
                continue
            raw_it = by_all.get(sid)
            if raw_it is None:
                env = c.load_snapshot(vault, sid)
                cap = env.get("capture") or {}
                raw_it = {
                    "id": sid,
                    "agent": cap.get("agent") or "",
                    "session_ref": cap.get("session_ref") or "",
                    "cwd": cap.get("cwd") or "",
                    "title": cap.get("originator") or sid,
                    "created_at": env.get("created_at") or "",
                }
            ca = _canonical_harness(raw_it.get("agent"))
            same_origin = _is_same_harness(ca, tgt)
            migrated = (tgt != "markdown") and ((sid, tgt) in migrated_set)
            st = "skip_same_origin" if same_origin else ("skip_migrated" if (skip_migrated and migrated) else "ready")
            candidates.append({
                "id": sid,
                "agent": raw_it.get("agent") or "",
                "session_ref": raw_it.get("session_ref") or "",
                "canonical_agent": ca,
                "cwd": raw_it.get("cwd") or "",
                "title": raw_it.get("title") or "",
                "created_at": raw_it.get("created_at") or "",
                "same_origin": same_origin,
                "migrated": migrated,
                "status": st,
            })
        if tgt == "dsh":
            candidates = _dsh_projects(candidates)
            if valid_projects_only:
                candidates = [it for it in candidates if cv_codex.is_valid_project_cwd(it["cwd"])]
            # 手选时只在选中的候选和已经落盘的副本间比较。
            for it in candidates:
                if it["status"] == "skip_duplicate" and it["duplicate_of"] not in seen_ids and (
                    not skip_migrated or (it["duplicate_of"], tgt) not in migrated_set
                ):
                    it["status"] = "ready"
            _dsh_deduplicate(vault, candidates, [])
    else:
        candidates = list(plan["items"])

    zcode_backup_name = None
    codex_backup_name = None
    has_ready = any(it["status"] == "ready" for it in candidates)
    use_codex_desktop = bool(tgt == "codex" and eff_apply and has_ready and cv_codex.has_codex_desktop())
    if tgt == "zcode" and eff_apply and has_ready:
        import cv_migrate_core as _mc
        zdb = Path(c.ZCODE_DB)
        if not zdb.exists():
            raise c.BadMigrateTarget(f"ZCode 主库不存在: {zdb}")
        bdir = vault / "backups"
        bdir.mkdir(parents=True, exist_ok=True)
        bp = bdir / f"zcode-import-backup-{dt.datetime.now():%Y%m%d-%H%M%S}.sqlite"
        _mc._backup_sqlite_online(zdb, bp)
        zcode_backup_name = bp.name

    results: list[dict] = []
    md_grouped_meta: list[dict] = []
    loss_totals = Counter()
    n_mig = n_skip_mig = n_skip_same = n_fail = total_lines = 0
    first_dest_dir = ""
    with ExitStack() as stack:
        codex_ctx = None
        dsh_ctx = None
        if tgt == "dsh" and eff_apply and has_ready:
            from cv_dsh_import import import_batch
            dsh_ctx = stack.enter_context(import_batch(vault))
        if use_codex_desktop:
            codex_ctx = stack.enter_context(cv_codex.CodexDesktopSession(vault))
            codex_backup_name = codex_ctx.backup_name
        for it in candidates:
            sid = it["id"]
            st = it["status"]
            base_row = {
                "id": sid,
                "agent": it.get("agent") or "",
                "title": it.get("title") or "",
                "cwd": it.get("cwd") or "",
            }
            if st == "skip_same_origin":
                n_skip_same += 1
                results.append({**base_row, "action": "skipped_same_origin", "reason": "源与目标同 Harness"})
                continue
            if st == "skip_migrated":
                n_skip_mig += 1
                results.append({**base_row, "action": "skipped_migrated", "reason": "已在 migrations.jsonl 登记"})
                continue
            if st == "skip_duplicate":
                results.append({**base_row, "action": "skipped_duplicate", "reason": "与 " + it["duplicate_of"] + " 内容相同"})
                continue
            try:
                imp_kw = dict(
                    strip_thinking=bool(strip_thinking),
                    budget_tokens=budget_tokens,
                    skip_backup=(tgt == "zcode" and eff_apply),
                )
                if eff_group_md:
                    imp_kw.update(group_by_project=True, defer_index=True)
                if codex_ctx is not None:
                    imp_kw["codex_ctx"] = codex_ctx
                if dsh_ctx is not None:
                    imp_kw["dsh_ctx"] = dsh_ctx
                r = c.do_import(vault, sid, tgt, eff_apply, **imp_kw)
            except cv_codex.MigrationConflict as e:
                n_fail += 1
                results.append({**base_row, "action": "conflict", "error": str(e)})
                continue
            except c.BadMigrateTarget:
                raise
            except Exception as e:
                if dsh_ctx is not None:
                    raise c.BadMigrateTarget(f"Harness 暂存失败，整批未写入：{e}") from e
                n_fail += 1
                results.append({**base_row, "action": "failed", "error": str(e)[:200]})
                continue
            n_mig += 1
            loss_totals.update(r.get("dropped_by_type") or {})
            total_lines += int(r.get("lines") or 0)
            dest_val = str(r.get("dest") or "")
            if eff_group_md and dest_val:
                md_grouped_meta.append({
                    **base_row,
                    "created_at": it.get("created_at") or "",
                    "dest": dest_val,
                })
            if not first_dest_dir and dest_val:
                if tgt == "zcode" and eff_apply:
                    first_dest_dir = str(c.ZCODE_DB)
                elif use_codex_desktop:
                    first_dest_dir = str(cv_codex.codex_home())
                elif eff_group_md:
                    first_dest_dir = str(vault / "outbox" / "projects")
                else:
                    first_dest_dir = str(Path(dest_val).parent)
            results.append({
                **base_row,
                "action": "migrated" if r.get("applied") else "outbox",
                "dest": dest_val,
                "new_sid": r.get("new_sid"),
                "lines": int(r.get("lines") or 0),
                "dropped": int(r.get("dropped") or 0),
                "dropped_by_type": r.get("dropped_by_type") or {},
            })

    if eff_group_md and md_grouped_meta:
        _write_project_index_mds(vault, md_grouped_meta)
        first_dest_dir = str(vault / "outbox" / "projects")

    if not first_dest_dir:
        first_dest_dir = str(vault / "outbox" / "projects") if eff_group_md else str(vault / "outbox")
    return {
        "applied": eff_apply,
        "source": plan["source"],
        "target": tgt,
        "dest_dir": first_dest_dir,
        "zcode_backup": zcode_backup_name,
        "codex_backup": codex_backup_name,
        "dsh_backup": dsh_ctx.backup.name if dsh_ctx and dsh_ctx.backup.exists() else None,
        "codex_desktop": use_codex_desktop,
        "group_by_project": eff_group_md,
        "counts": {
            "matched": len(candidates),
            "migrated": n_mig,
            "skipped_migrated": n_skip_mig,
            "skipped_same_origin": n_skip_same,
            "skipped_duplicate": sum(it["action"] == "skipped_duplicate" for it in results),
            "failed": n_fail,
            "total_lines": total_lines,
        },
        "elapsed": round(time.time() - t0, 2),
        "total_results": len(results),
        "dropped_by_type": dict(loss_totals),
        "issues": [row for row in results if row["action"] in ("failed", "conflict")],
        "items": results[:200],
    }
