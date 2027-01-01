"""Vault 中央 Skill 资产库 (SSOT)、声明式 Manifest、多端激活矩阵、漂移检测与安全同步/归档 (纯 Python 3.9+ stdlib)。

设计约束:
1. vault/skills/store/<slug>/ 保存唯一权威副本，入库时严格保留原始 SKILL.md (不改写 frontmatter);
2. vault/skills/manifest.json 为声明式激活矩阵与资产账本，atomic_write_text + writer_lock 保护;
3. 落盘永远使用真实目录复制 (_copy_skill_dir) + 内容哈希增量跳过 (_target_match_skill) + 备份回滚，
   绝不创建 Windows symlink/Junction，且会自动检测并安全解绑历史联接点;
4. 归档仅移出各端活跃目录并保留 store/ 本体，绝不误删资产。
"""
from __future__ import annotations

import copy
import difflib
import json
import os
import shutil
import sys
from pathlib import Path

from cv_core import cv_mod as _cv, writer_lock as _writer_lock
import cv_skills_core as _core
import cv_skills_ops as _ops

MANIFEST_SCHEMA_VERSION = 1
_DRIFT_MTIME_GRACE_NS = 2_000_000_000  # 2s 容差, 避免 copy2 / 文件系统精度误判方向
_LEGACY_HARNESS_MAP = {
    "agy": "antigravity",
    "antigravity": "antigravity",
    "claude": "claude",
    "codex": "codex",
    "zcode": "zcode",
    "gemini": "gemini",
    "cursor": "cursor",
    "dsh": "dsh",
}


def _sk():
    mod = sys.modules.get("cv_skills")
    return mod if mod is not None else _core


def skills_vault_root(vault: Path) -> Path:
    return Path(vault) / "skills"


def skills_store_dir(vault: Path) -> Path:
    return skills_vault_root(vault) / "store"


def skills_manifest_path(vault: Path) -> Path:
    return skills_vault_root(vault) / "manifest.json"


def _lock_path(vault: Path) -> Path:
    return Path(vault) / ".migration-lock.sqlite"


def default_skill_manifest() -> dict:
    skm = _sk()
    harnesses: dict[str, dict] = {}
    for ag in skm.ALL_AGENTS:
        entry: dict = {"enabled": []}
        if ag == "antigravity":
            entry["mode"] = "skills"
            entry["plugin_name"] = ""
        harnesses[ag] = entry
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "updated_at": "",
        "store_dir": "store",
        "budgets": copy.deepcopy(skm.DEFAULT_SKILL_BUDGETS),
        "skills": {},
        "harnesses": harnesses,
    }


def load_skill_manifest(vault: Path) -> dict:
    """读取 vault/skills/manifest.json (缺失时返回内存默认结构，零磁盘写入)。"""
    skm = _sk()
    base = default_skill_manifest()
    mp = skills_manifest_path(vault)
    if not mp.is_file():
        return base
    try:
        raw = json.loads(mp.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return base
    if not isinstance(raw, dict):
        return base
    base["schema_version"] = int(raw.get("schema_version") or MANIFEST_SCHEMA_VERSION)
    base["updated_at"] = str(raw.get("updated_at") or "")
    base["store_dir"] = str(raw.get("store_dir") or "store")
    if isinstance(raw.get("budgets"), dict):
        for ag, cfg in raw["budgets"].items():
            if ag in skm.ALL_AGENTS and isinstance(cfg, dict):
                merged = dict(base["budgets"].get(ag) or {})
                merged.update(cfg)
                base["budgets"][ag] = merged
    if isinstance(raw.get("skills"), dict):
        base["skills"] = {
            str(k): dict(v) for k, v in raw["skills"].items()
            if isinstance(v, dict)
        }
    if isinstance(raw.get("harnesses"), dict):
        for ag in skm.ALL_AGENTS:
            raw_h = raw["harnesses"].get(ag)
            if isinstance(raw_h, dict):
                en = [str(x).strip() for x in (raw_h.get("enabled") or []) if str(x).strip()]
                seen: set[str] = set()
                uniq = [x for x in en if not (x in seen or seen.add(x))]
                base["harnesses"][ag]["enabled"] = uniq
                if ag == "antigravity":
                    mode = str(raw_h.get("mode") or "skills")
                    base["harnesses"][ag]["mode"] = mode if mode in skm.VALID_AGY_MODES else "skills"
                    base["harnesses"][ag]["plugin_name"] = str(raw_h.get("plugin_name") or "")
    return base


def save_skill_manifest(vault: Path, manifest: dict) -> Path:
    mp = skills_manifest_path(vault)
    mp.parent.mkdir(parents=True, exist_ok=True)
    out = dict(manifest)
    out["schema_version"] = MANIFEST_SCHEMA_VERSION
    out["updated_at"] = _cv().now_iso()
    _cv().atomic_write_text(mp, json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    return mp


def _harness_dest_root(manifest: dict, harness: str) -> tuple[Path, Path | None, str]:
    skm = _sk()
    hcfg = (manifest.get("harnesses") or {}).get(harness) or {}
    if harness == "antigravity":
        mode = str(hcfg.get("mode") or "skills")
        pname = str(hcfg.get("plugin_name") or "")
        return skm.resolve_target_root(harness, agy_mode=mode, plugin_name=pname, source_hint="vault")
    return skm.resolve_target_root(harness, source_hint="vault")


def _max_dir_mtime_ns(root: Path) -> int:
    skm = _sk()
    manifest_rows, _, _, _ = skm._scan_dir_manifest(root)
    return max((mt for _, _, _, mt in manifest_rows), default=0)


def _scan_harness_entries(dest_root: Path, harness: str) -> dict[str, dict]:
    """扫描单个端目录下的全部 Skill 条目 (含 symlink/Junction 与损坏联接点)。"""
    skm = _sk()
    out: dict[str, dict] = {}
    if not dest_root.is_dir():
        return out
    try:
        with os.scandir(dest_root) as it:
            entries = sorted(it, key=lambda e: e.name.lower())
    except OSError:
        return out
    for ent in entries:
        name = ent.name
        if name.startswith(".") or name.upper().startswith("README"):
            continue
        p = Path(ent.path)
        is_link = skm._is_reparse_or_symlink(p)
        try:
            is_dir = ent.is_dir(follow_symlinks=True)
        except OSError:
            is_dir = False
        has_md = is_dir and (p / "SKILL.md").is_file()
        if not has_md and not is_link:
            continue
        if has_md:
            meta = skm._inspect_skill_dir(p, dest_root, harness, "standalone", name)
            if meta is None:
                continue
            mt_ns = _max_dir_mtime_ns(p)
            out[name] = {
                **meta,
                "is_link": is_link,
                "mtime_ns": mt_ns,
                "dangling": False,
            }
        else:
            # 断链 Junction / symlink: 仍显式暴露以便 matrix 高亮与 sync 安全解绑
            out[name] = {
                "slug": name,
                "raw_name": name,
                "description": "",
                "version": "",
                "path": str(p),
                "digest": "",
                "norm_digest": "",
                "files": 0,
                "size_kb": 0.0,
                "prompt_chars": 0,
                "prompt_tokens": 0,
                "warnings": ["检测到损坏的 symlink/Junction"],
                "is_link": True,
                "mtime_ns": 0,
                "dangling": True,
            }
    return out


def _budget_eval(harness: str, chars: int, tokens: int, budgets: dict) -> dict:
    skm = _sk()
    cfg = budgets.get(harness) or skm.DEFAULT_SKILL_BUDGETS.get(harness) or {"unit": "tokens", "warn": 3000, "limit": 5000}
    unit = str(cfg.get("unit") or "tokens")
    warn = int(cfg.get("warn") or 0)
    limit = int(cfg.get("limit") or 0)
    value = chars if unit == "chars" else tokens
    if limit > 0 and value >= limit:
        level = "over"
    elif warn > 0 and value >= warn:
        level = "warn"
    else:
        level = "ok"
    pct = round((value / limit) * 100.0, 1) if limit > 0 else 0.0
    return {
        "unit": unit,
        "value": value,
        "warn": warn,
        "limit": limit,
        "pct": pct,
        "level": level,
        "prompt_chars": chars,
        "prompt_tokens": tokens,
        "note": str(cfg.get("note") or ""),
    }


def _drift_direction(store_mt: int, disk_mt: int) -> str:
    if store_mt <= 0 or disk_mt <= 0:
        return "diverged"
    if disk_mt - store_mt > _DRIFT_MTIME_GRACE_NS:
        return "disk_ahead"
    if store_mt - disk_mt > _DRIFT_MTIME_GRACE_NS:
        return "vault_ahead"
    return "diverged"


def _build_entry_from_store(vault: Path, slug: str, existing: dict | None = None, *, origin: dict | None = None, status: str | None = None, tags: list[str] | None = None) -> dict | None:
    skm = _sk()
    sroot = skills_store_dir(vault)
    sdir = sroot / slug
    meta = skm._inspect_skill_dir(sdir, sroot, "vault", "store", slug)
    if meta is None:
        return None
    prev = dict(existing or {})
    cur_status = status if status is not None else str(prev.get("status") or "active")
    return {
        "slug": slug,
        "status": cur_status,
        "origin": dict(origin) if origin is not None else dict(prev.get("origin") or {"type": "local", "agent": "", "path": str(sdir), "imported_at": _cv().now_iso()}),
        "digest": meta["digest"],
        "norm_digest": meta["norm_digest"],
        "files": meta["files"],
        "size_kb": meta["size_kb"],
        "raw_name": meta["raw_name"],
        "description": meta["description"],
        "version": meta["version"],
        "prompt_chars": meta["prompt_chars"],
        "prompt_tokens": meta["prompt_tokens"],
        "tags": list(tags) if tags is not None else list(prev.get("tags") or []),
        "archived_at": prev.get("archived_at") if cur_status == "archived" else None,
        "archive_reason": str(prev.get("archive_reason") or "") if cur_status == "archived" else "",
        "prev_harnesses": list(prev.get("prev_harnesses") or []) if cur_status == "archived" else [],
    }


def _refresh_manifest_after_store_rollback(vault: Path, slugs: list[str]) -> None:
    if not slugs or not skills_manifest_path(vault).is_file():
        return
    manifest = load_skill_manifest(vault)
    changed = False
    for slug in slugs:
        updated = _build_entry_from_store(vault, slug, manifest["skills"].get(slug))
        if updated is not None:
            manifest["skills"][slug] = updated
            changed = True
    if changed:
        save_skill_manifest(vault, manifest)


def _backup_store_skill(vault: Path, backup_dir: Path | None, slug: str, backed_items: list[dict]) -> Path:
    skm = _sk()
    src = skills_store_dir(vault) / slug
    if backup_dir is None:
        backup_dir = skm._make_skill_backup_dir(vault, "store")
    if (src / "SKILL.md").is_file():
        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, backup_dir / slug, dirs_exist_ok=True)
        backed_items.append({"slug": slug, "dest_path": str(src)})
    return backup_dir


def _finalize_store_backup(vault: Path, backup_dir: Path | None, backed_items: list[dict], source_label: str) -> str | None:
    if backup_dir is None or not backed_items:
        return None
    _sk()._write_skill_backup_manifest(
        backup_dir, "store", source=source_label, target="vault_store",
        agy_mode="", plugin_name="", dest_root=skills_store_dir(vault),
        workspace_dir=None, items=backed_items,
    )
    return backup_dir.name


def _safe_conn_map(vault: Path) -> dict[str, bool]:
    try:
        return _sk()._connected_skill_agents(vault)
    except Exception:
        return {}


def _safe_app_detected(ag: str) -> bool:
    try:
        return bool(_sk()._skill_agent_app_detected(ag))
    except Exception:
        return False


def build_skill_matrix_api(
    vault: Path,
    *,
    include_unmanaged: bool = True,
    include_archived: bool = True,
    refresh: bool = False,
) -> dict:
    """构建 Skill × Harness 激活矩阵、漂移状态与各端上下文预算摘要 (零快照扫描，高速直读)。"""
    skm = _sk()
    if refresh:
        skm.clear_cache()
    vdir = Path(vault)
    sroot = skills_store_dir(vdir)
    mp = skills_manifest_path(vdir)
    manifest = load_skill_manifest(vdir)
    conn_map = _safe_conn_map(vdir)

    # 扫描 Vault store 中央库
    store_metas: dict[str, dict] = {}
    if sroot.is_dir():
        try:
            with os.scandir(sroot) as it:
                for ent in sorted(it, key=lambda e: e.name.lower()):
                    if ent.name.startswith("."):
                        continue
                    ep = Path(ent.path)
                    if ent.is_dir(follow_symlinks=False) and (ep / "SKILL.md").is_file():
                        m = skm._inspect_skill_dir(ep, sroot, "vault", "store", ent.name)
                        if m is not None:
                            m["mtime_ns"] = _max_dir_mtime_ns(ep)
                            store_metas[ent.name] = m
        except OSError:
            pass

    # 扫描全部 Harness 实盘目录与跨端公共共享目录 (~/.agents/skills)
    harness_roots: dict[str, tuple[Path, Path | None, str]] = {}
    harness_disks: dict[str, dict[str, dict]] = {}
    for ag in skm.ALL_AGENTS:
        dest_root, plugin_dir, pname = _harness_dest_root(manifest, ag)
        harness_roots[ag] = (dest_root, plugin_dir, pname)
        harness_disks[ag] = _scan_harness_entries(dest_root, ag)
    shared_root = skm.shared_skills_dir()
    shared_disks = _scan_harness_entries(shared_root, "shared")

    # 汇总所有 slug (manifest + store + 实盘未纳管 + 共享层)
    all_slugs: set[str] = set(manifest["skills"].keys()) | set(store_metas.keys())
    if include_unmanaged:
        for disk in harness_disks.values():
            all_slugs.update(disk.keys())
        all_slugs.update(shared_disks.keys())

    h_counts = {
        ag: {
            "enabled_count": 0, "installed_count": len(harness_disks[ag]),
            "synced_count": 0, "drift_count": 0, "missing_count": 0,
            "unmanaged_count": 0, "symlink_count": 0, "shared_count": 0,
            "prompt_chars": 0, "prompt_tokens": 0,
        }
        for ag in skm.ALL_AGENTS
    }
    for ag in skm.ALL_AGENTS:
        for item in harness_disks[ag].values():
            h_counts[ag]["prompt_chars"] += int(item.get("prompt_chars") or 0)
            h_counts[ag]["prompt_tokens"] += int(item.get("prompt_tokens") or 0)
            if item.get("is_link"):
                h_counts[ag]["symlink_count"] += 1
        if ag in skm.SHARED_LAYER_AGENTS:
            for s_slug, s_item in shared_disks.items():
                if s_slug not in harness_disks[ag]:
                    h_counts[ag]["shared_count"] += 1
                    h_counts[ag]["prompt_chars"] += int(s_item.get("prompt_chars") or 0)
                    h_counts[ag]["prompt_tokens"] += int(s_item.get("prompt_tokens") or 0)

    rows: list[dict] = []
    counts = {
        "total": 0, "active": 0, "archived": 0, "unmanaged": 0,
        "drift": 0, "missing": 0, "symlinks": 0, "external_ahead": 0,
        "shared": len(shared_disks),
    }
    for slug in sorted(all_slugs, key=lambda s: s.lower()):
        ment = manifest["skills"].get(slug)
        smeta = store_metas.get(slug)
        in_vault = smeta is not None
        status = str((ment or {}).get("status") or ("active" if in_vault else "unmanaged"))
        if status == "archived" and not include_archived:
            continue
        if status == "unmanaged" and not include_unmanaged:
            continue

        origin = dict((ment or {}).get("origin") or {})
        ext_status = ""
        ext_mtime_ns = 0
        if origin.get("type") == "external" and origin.get("path"):
            ep = Path(str(origin["path"]))
            if not ep.is_dir() or not (ep / "SKILL.md").is_file():
                ext_status = "missing"
            elif smeta is not None:
                em = skm._inspect_skill_dir(ep, ep.parent, "external", "external", slug)
                if em is None:
                    ext_status = "missing"
                elif em["digest"] == smeta["digest"]:
                    ext_status = "synced"
                else:
                    ext_mtime_ns = _max_dir_mtime_ns(ep)
                    ext_status = _drift_direction(smeta["mtime_ns"], ext_mtime_ns)
                    if ext_status == "disk_ahead":
                        ext_status = "origin_ahead"
                        counts["external_ahead"] += 1

        # 代表元数据优先取 Vault store, 次取 manifest, 再次取首个实盘副本或共享层
        shared_item = shared_disks.get(slug)
        sample_disk = next((harness_disks[ag][slug] for ag in skm.ALL_AGENTS if slug in harness_disks[ag]), None) or shared_item
        rep = smeta or ment or sample_disk or {}
        store_dig = smeta["digest"] if smeta else str((ment or {}).get("digest") or "")
        store_ndig = smeta["norm_digest"] if smeta else str((ment or {}).get("norm_digest") or store_dig)
        store_mt = int(smeta["mtime_ns"]) if smeta else 0

        cells: dict[str, dict] = {}
        has_drift = False
        has_symlink = False
        unmanaged_agents: list[str] = []
        row_missing = False

        for ag in skm.ALL_AGENTS:
            enabled = slug in manifest["harnesses"][ag]["enabled"]
            ditem = harness_disks[ag].get(slug)
            exists = ditem is not None
            is_link = bool(ditem and ditem.get("is_link"))
            via_shared = bool(shared_item is not None and ag in skm.SHARED_LAYER_AGENTS)
            drift_dir = ""
            if is_link:
                has_symlink = True
            if enabled:
                h_counts[ag]["enabled_count"] += 1
            if enabled and not exists:
                state = "missing"
                h_counts[ag]["missing_count"] += 1
                row_missing = True
            elif enabled and exists:
                if ditem.get("dangling"):
                    state = "drift"
                    drift_dir = "vault_ahead"
                elif in_vault and ditem["digest"] in (store_dig, store_ndig):
                    state = "synced"
                    h_counts[ag]["synced_count"] += 1
                elif in_vault:
                    state = "drift"
                    drift_dir = _drift_direction(store_mt, int(ditem.get("mtime_ns") or 0))
                else:
                    state = "missing"
                if state == "drift":
                    h_counts[ag]["drift_count"] += 1
                    has_drift = True
            elif not enabled and exists:
                state = "unmanaged"
                h_counts[ag]["unmanaged_count"] += 1
                unmanaged_agents.append(ag)
            elif via_shared:
                state = "shared"
            else:
                state = "off"

            eff_item = ditem or (shared_item if state == "shared" else None)
            cells[ag] = {
                "state": state,
                "enabled": enabled,
                "exists": exists,
                "via_shared": via_shared,
                "is_link": is_link,
                "dangling": bool(ditem and ditem.get("dangling")),
                "drift_dir": drift_dir,
                "digest": eff_item["digest"] if eff_item else "",
                "disk_mtime_ns": int(eff_item.get("mtime_ns") or 0) if eff_item else 0,
                "store_mtime_ns": store_mt,
                "prompt_chars": int(eff_item.get("prompt_chars") or 0) if eff_item else 0,
                "prompt_tokens": int(eff_item.get("prompt_tokens") or 0) if eff_item else 0,
                "path": eff_item["path"] if eff_item else str(harness_roots[ag][0] / slug),
            }

        counts["total"] += 1
        if status == "active":
            counts["active"] += 1
        elif status == "archived":
            counts["archived"] += 1
        else:
            counts["unmanaged"] += 1
        if has_drift:
            counts["drift"] += 1
        if row_missing:
            counts["missing"] += 1
        if has_symlink:
            counts["symlinks"] += 1

        rows.append({
            "slug": slug,
            "status": status,
            "in_vault": in_vault,
            "raw_name": str(rep.get("raw_name") or slug),
            "description": str(rep.get("description") or ""),
            "version": str(rep.get("version") or ""),
            "files": int(rep.get("files") or 0),
            "size_kb": float(rep.get("size_kb") or 0.0),
            "digest": store_dig,
            "norm_digest": store_ndig,
            "prompt_chars": int(rep.get("prompt_chars") or 0),
            "prompt_tokens": int(rep.get("prompt_tokens") or 0),
            "tags": list((ment or {}).get("tags") or []),
            "origin": origin,
            "external_status": ext_status,
            "external_mtime_ns": ext_mtime_ns,
            "shared_global": shared_item is not None,
            "shared_path": str(shared_item["path"]) if shared_item else "",
            "archived_at": (ment or {}).get("archived_at"),
            "archive_reason": str((ment or {}).get("archive_reason") or ""),
            "warnings": list(rep.get("warnings") or []),
            "cells": cells,
            "has_drift": has_drift,
            "has_symlink": has_symlink,
            "unmanaged_agents": unmanaged_agents,
        })

    harnesses_out: list[dict] = []
    budget_summary: dict[str, dict] = {}
    for ag in skm.ALL_AGENTS:
        dest_root, _, pname = harness_roots[ag]
        hc = h_counts[ag]
        hcfg = manifest["harnesses"][ag]
        be = _budget_eval(ag, hc["prompt_chars"], hc["prompt_tokens"], manifest["budgets"])
        budget_summary[ag] = be
        harnesses_out.append({
            "agent": ag,
            "dest_root": str(dest_root),
            "mode": str(hcfg.get("mode") or "skills") if ag == "antigravity" else "",
            "plugin_name": pname,
            "exists": dest_root.is_dir(),
            "app_detected": _safe_app_detected(ag),
            "mcp_connected": bool(conn_map.get(ag, False)),
            **hc,
            "budget": be,
        })

    return {
        "vault_root": str(skills_vault_root(vdir)),
        "store_dir": str(sroot),
        "shared_root": str(shared_root),
        "shared_count": len(shared_disks),
        "manifest_path": str(mp),
        "manifest_exists": mp.is_file(),
        "updated_at": manifest["updated_at"],
        "budgets": manifest["budgets"],
        "budget_summary": budget_summary,
        "harnesses": harnesses_out,
        "rows": rows,
        "counts": counts,
    }


def adopt_skills_api(
    vault: Path,
    *,
    source: str = "all",
    selected: list[str] | None = None,
    overwrite: bool = False,
    enable_source: bool = True,
    apply: bool = False,
) -> dict:
    """从各端只读纳管 Skill 入库到 Vault 中央库 (保留原始 SKILL.md，不改写源端)。"""
    skm = _sk()
    vdir = Path(vault)
    sroot = skills_store_dir(vdir)
    agents = list(skm.ALL_AGENTS) if source == "all" else [source]
    for ag in agents:
        if ag not in skm.ALL_AGENTS:
            raise ValueError(f"不支持的来源: {ag} (可选: {', '.join(skm.ALL_AGENTS)}, all)")

    want = {str(x).strip() for x in selected if str(x).strip()} if selected is not None else None
    counts = {"selected": 0, "adopted": 0, "overwritten": 0, "identical": 0, "skipped_conflict": 0, "missing": 0}
    items: list[dict] = []
    backup_dir: Path | None = None
    backed_items: list[dict] = []
    planned_src: dict[str, Path] = {}

    def _run_inner():
        nonlocal backup_dir
        manifest = load_skill_manifest(vdir)
        for ag in agents:
            dest_root, _, _ = _harness_dest_root(manifest, ag)
            entries = _scan_harness_entries(dest_root, ag)
            for slug, meta in sorted(entries.items()):
                if meta.get("dangling"):
                    continue
                if want is not None and slug not in want and f"{ag}:{slug}" not in want:
                    continue
                safe_slug = skm._validate_skill_slug(slug)
                counts["selected"] += 1
                dst = skm._safe_child_dir(sroot, safe_slug)
                src = Path(meta["path"])
                has_store = (dst / "SKILL.md").is_file()
                if safe_slug in planned_src and not overwrite:
                    ref_dir = dst if has_store else planned_src[safe_slug]
                    if _dir_matches_raw(ref_dir, src):
                        action = "identical"
                        counts["identical"] += 1
                    else:
                        action = "conflict_skip"
                        counts["skipped_conflict"] += 1
                        items.append({"slug": safe_slug, "source": ag, "source_path": str(src), "action": action})
                        continue
                elif has_store:
                    if _dir_matches_raw(dst, src):
                        action = "identical"
                        counts["identical"] += 1
                    elif overwrite:
                        action = "overwrite"
                    else:
                        action = "conflict_skip"
                        counts["skipped_conflict"] += 1
                else:
                    action = "adopt"

                if apply:
                    sroot.mkdir(parents=True, exist_ok=True)
                    if action == "overwrite":
                        backup_dir = _backup_store_skill(vdir, backup_dir, safe_slug, backed_items)
                    if action in ("adopt", "overwrite"):
                        _ops._copy_skill_dir(src, dst, normalize=False, target_slug=safe_slug)
                        if action == "adopt":
                            counts["adopted"] += 1
                        else:
                            counts["overwritten"] += 1
                        origin = {"type": "agent", "agent": ag, "path": str(src), "imported_at": _cv().now_iso()}
                        ent = _build_entry_from_store(vdir, safe_slug, manifest["skills"].get(safe_slug), origin=origin, status="active")
                        if ent is not None:
                            manifest["skills"][safe_slug] = ent
                    if action == "identical" and safe_slug not in manifest["skills"]:
                        origin = {"type": "agent", "agent": ag, "path": str(src), "imported_at": _cv().now_iso()}
                        ent = _build_entry_from_store(vdir, safe_slug, None, origin=origin, status="active")
                        if ent is not None:
                            manifest["skills"][safe_slug] = ent
                    if enable_source and action in ("adopt", "overwrite", "identical") and safe_slug in manifest["skills"] and manifest["skills"][safe_slug].get("status") == "active":
                        en = manifest["harnesses"][ag]["enabled"]
                        if safe_slug not in en:
                            en.append(safe_slug)
                            en.sort()
                else:
                    if action == "adopt":
                        counts["adopted"] += 1
                    elif action == "overwrite":
                        counts["overwritten"] += 1

                planned_src.setdefault(safe_slug, src)
                items.append({
                    "slug": safe_slug,
                    "source": ag,
                    "source_path": str(src),
                    "store_path": str(dst),
                    "action": action,
                    "digest": meta["digest"],
                    "prompt_chars": meta["prompt_chars"],
                    "prompt_tokens": meta["prompt_tokens"],
                    "is_link": meta["is_link"],
                })

        backup_id = None
        if apply:
            backup_id = _finalize_store_backup(vdir, backup_dir, backed_items, source)
            save_skill_manifest(vdir, manifest)
            with skm._CACHE_LOCK:
                skm._SUMMARY_CACHE.clear()
        return backup_id

    if apply:
        vdir.mkdir(parents=True, exist_ok=True)
        with _writer_lock(_lock_path(vdir)):
            backup_id = _run_inner()
    else:
        backup_id = _run_inner()

    return {
        "applied": bool(apply),
        "source": source,
        "overwrite": bool(overwrite),
        "store_dir": str(sroot),
        "manifest_path": str(skills_manifest_path(vdir)),
        "backup_id": backup_id,
        "counts": counts,
        "items": items,
    }


def _dir_matches_raw(store_dir: Path, other_dir: Path) -> bool:
    skm = _sk()
    d1, _, _ = skm._dir_digest(store_dir)
    d2, _, _ = skm._dir_digest(other_dir)
    return bool(d1 and d1 == d2)


def pull_skills_api(
    vault: Path,
    *,
    slugs: list[str] | None = None,
    from_source: str = "auto",
    apply: bool = False,
) -> dict:
    """反向回拉：从 origin.path (external) 或实盘漂移副本刷新 Vault 中央库 (原样保留 SKILL.md 并备份旧 store 副本)。"""
    skm = _sk()
    vdir = Path(vault)
    sroot = skills_store_dir(vdir)
    allowed_from = ("auto", "origin", *skm.ALL_AGENTS)
    if from_source not in allowed_from:
        raise ValueError(f"不支持的回拉来源: {from_source} (可选: {', '.join(allowed_from)})")

    explicit_want = [skm._validate_skill_slug(s) for s in slugs] if slugs else None
    counts = {"selected": len(explicit_want) if explicit_want is not None else 0, "pulled": 0, "identical": 0, "skipped_ambiguous": 0, "missing": 0}
    items: list[dict] = []
    backup_dir: Path | None = None
    backed_items: list[dict] = []

    def _pick_source(manifest: dict, slug: str) -> tuple[Path | None, str, dict | None, str]:
        ment = manifest["skills"].get(slug) or {}
        origin = dict(ment.get("origin") or {})
        sdir = sroot / slug
        store_mt = _max_dir_mtime_ns(sdir) if (sdir / "SKILL.md").is_file() else 0

        if from_source == "origin":
            op = Path(str(origin.get("path") or "")) if origin.get("path") else None
            if op is None or not (op / "SKILL.md").is_file():
                return None, "origin", None, "origin_missing"
            return op, "origin", {**origin, "imported_at": _cv().now_iso()}, ""

        if from_source in skm.ALL_AGENTS:
            dest_root, _, _ = _harness_dest_root(manifest, from_source)
            cand = dest_root / slug
            if not (cand / "SKILL.md").is_file():
                return None, from_source, None, "source_missing"
            new_orig = origin if origin.get("type") == "external" else {"type": "agent", "agent": from_source, "path": str(cand), "imported_at": _cv().now_iso()}
            return cand, from_source, new_orig, ""

        # auto: external 优先检查 origin.path, 否则寻找唯一 disk_ahead 漂移副本
        if origin.get("type") == "external" and origin.get("path"):
            op = Path(str(origin["path"]))
            if (op / "SKILL.md").is_file():
                return op, "origin", {**origin, "imported_at": _cv().now_iso()}, ""
        candidates: list[tuple[str, Path, int]] = []
        for ag in skm.ALL_AGENTS:
            dest_root, _, _ = _harness_dest_root(manifest, ag)
            cand = dest_root / slug
            if not (cand / "SKILL.md").is_file() or skm._is_reparse_or_symlink(cand):
                continue
            if not (sdir / "SKILL.md").is_file() or not _dir_matches_raw(sdir, cand):
                candidates.append((ag, cand, _max_dir_mtime_ns(cand)))
        if not candidates:
            return None, "auto", None, "no_diff"
        ahead = [c for c in candidates if c[2] - store_mt > _DRIFT_MTIME_GRACE_NS]
        pool = ahead if ahead else candidates
        digests = {skm._dir_digest(c[1])[0] for c in pool}
        if len(digests) > 1:
            return None, "auto", None, "ambiguous_conflict"
        ag, cand, _ = max(pool, key=lambda c: c[2])
        new_orig = origin if origin.get("type") == "external" else {"type": "agent", "agent": ag, "path": str(cand), "imported_at": _cv().now_iso()}
        return cand, ag, new_orig, ""

    def _run_inner():
        nonlocal backup_dir
        manifest = load_skill_manifest(vdir)
        want = explicit_want if explicit_want is not None else sorted(manifest["skills"].keys())
        counts["selected"] = len(want)
        for slug in want:
            src, picked_from, new_orig, err = _pick_source(manifest, slug)
            dst = skm._safe_child_dir(sroot, slug)
            if src is None:
                if err == "no_diff":
                    counts["identical"] += 1
                    items.append({"slug": slug, "from": picked_from, "action": "identical"})
                elif err == "ambiguous_conflict":
                    counts["skipped_ambiguous"] += 1
                    items.append({"slug": slug, "from": picked_from, "action": "ambiguous_conflict"})
                else:
                    counts["missing"] += 1
                    items.append({"slug": slug, "from": picked_from, "action": err})
                continue
            if (dst / "SKILL.md").is_file() and _dir_matches_raw(dst, src):
                counts["identical"] += 1
                items.append({"slug": slug, "from": picked_from, "source_path": str(src), "action": "identical"})
                continue
            if apply:
                sroot.mkdir(parents=True, exist_ok=True)
                if (dst / "SKILL.md").is_file():
                    backup_dir = _backup_store_skill(vdir, backup_dir, slug, backed_items)
                _ops._copy_skill_dir(src, dst, normalize=False, target_slug=slug)
                ent = _build_entry_from_store(vdir, slug, manifest["skills"].get(slug), origin=new_orig, status="active")
                if ent is not None:
                    manifest["skills"][slug] = ent
            counts["pulled"] += 1
            items.append({
                "slug": slug,
                "from": picked_from,
                "source_path": str(src),
                "store_path": str(dst),
                "action": "pulled" if apply else "planned_pull",
            })
        backup_id = None
        if apply:
            backup_id = _finalize_store_backup(vdir, backup_dir, backed_items, f"pull:{from_source}")
            save_skill_manifest(vdir, manifest)
            with skm._CACHE_LOCK:
                skm._SUMMARY_CACHE.clear()
        return backup_id

    if apply:
        vdir.mkdir(parents=True, exist_ok=True)
        with _writer_lock(_lock_path(vdir)):
            backup_id = _run_inner()
    else:
        backup_id = _run_inner()

    return {
        "applied": bool(apply),
        "from_source": from_source,
        "store_dir": str(sroot),
        "backup_id": backup_id,
        "counts": counts,
        "items": items,
    }


def import_legacy_manifest_api(
    vault: Path,
    *,
    manifest_path: Path | None = None,
    overwrite: bool = False,
    replace_enabled: bool = False,
    apply: bool = False,
) -> dict:
    """兼容导入现有 ~/.agents/skills_manifest.json 与 skills_store 到 Vault 中央库 (原目录严格只读)。"""
    skm = _sk()
    vdir = Path(vault)
    sroot = skills_store_dir(vdir)
    lpath = Path(manifest_path).expanduser() if manifest_path else (skm._home() / ".agents" / "skills_manifest.json")
    if not lpath.is_file():
        raise ValueError(f"未找到 legacy 清单文件: {lpath}")
    try:
        legacy = json.loads(lpath.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError) as e:
        raise ValueError(f"legacy 清单解析失败: {e}") from e
    if not isinstance(legacy, dict):
        raise ValueError("legacy 清单必须为 JSON 对象")

    store_src = Path(str(legacy.get("store") or lpath.parent / "skills_store")).expanduser()
    external_map = legacy.get("external") if isinstance(legacy.get("external"), dict) else {}
    legacy_harnesses = legacy.get("harnesses") if isinstance(legacy.get("harnesses"), dict) else {}

    # 收集待入库源: external 优先于 store
    sources: dict[str, tuple[Path, str]] = {}
    missing_sources: list[dict] = []
    if store_src.is_dir():
        try:
            with os.scandir(store_src) as it:
                for ent in sorted(it, key=lambda e: e.name.lower()):
                    if ent.name.startswith("."):
                        continue
                    p = Path(ent.path)
                    if ent.is_dir(follow_symlinks=True) and (p / "SKILL.md").is_file():
                        sources[ent.name] = (p, "legacy_store")
        except OSError:
            pass
    for name, raw_p in sorted(external_map.items()):
        p = Path(str(raw_p)).expanduser()
        if (p / "SKILL.md").is_file():
            sources[str(name)] = (p, "external")
        else:
            missing_sources.append({"slug": str(name), "path": str(p), "reason": "external 路径缺失或无 SKILL.md"})

    counts = {"found": len(sources), "imported": 0, "overwritten": 0, "identical": 0, "skipped_conflict": 0, "missing_enabled": 0}
    items: list[dict] = []
    skipped_harnesses: list[dict] = []
    missing_enabled: list[dict] = []
    backup_dir: Path | None = None
    backed_items: list[dict] = []

    def _run_inner():
        nonlocal backup_dir
        manifest = load_skill_manifest(vdir)
        available_after: set[str] = set(manifest["skills"].keys())
        for slug, (src, otype) in sorted(sources.items()):
            safe_slug = skm._validate_skill_slug(slug)
            dst = skm._safe_child_dir(sroot, safe_slug)
            has_store = (dst / "SKILL.md").is_file()
            if has_store and _dir_matches_raw(dst, src):
                action = "identical"
                counts["identical"] += 1
            elif has_store and not overwrite:
                action = "conflict_skip"
                counts["skipped_conflict"] += 1
            elif has_store:
                action = "overwrite"
            else:
                action = "import"

            if apply:
                sroot.mkdir(parents=True, exist_ok=True)
                if action == "overwrite":
                    backup_dir = _backup_store_skill(vdir, backup_dir, safe_slug, backed_items)
                if action in ("import", "overwrite"):
                    _ops._copy_skill_dir(src, dst, normalize=False, target_slug=safe_slug)
                    if action == "import":
                        counts["imported"] += 1
                    else:
                        counts["overwritten"] += 1
                if action in ("import", "overwrite", "identical"):
                    origin = {"type": otype, "agent": "", "path": str(src), "imported_at": _cv().now_iso()}
                    # 若为 identical 且已有记录，补齐 external origin.path 以便后续漂移检测与 pull
                    prev = manifest["skills"].get(safe_slug)
                    if action == "identical" and prev and otype != "external" and (prev.get("origin") or {}).get("type") == "external":
                        origin = dict(prev["origin"])
                    ent = _build_entry_from_store(vdir, safe_slug, prev, origin=origin, status="active")
                    if ent is not None:
                        manifest["skills"][safe_slug] = ent
            else:
                if action == "import":
                    counts["imported"] += 1
                elif action == "overwrite":
                    counts["overwritten"] += 1

            if action != "conflict_skip" or has_store:
                available_after.add(safe_slug)
            items.append({"slug": safe_slug, "origin_type": otype, "source_path": str(src), "action": action})

        mapped_harnesses: dict[str, list[str]] = {}
        for lk, hcfg in legacy_harnesses.items():
            if not isinstance(hcfg, dict):
                continue
            target_ag = _LEGACY_HARNESS_MAP.get(str(lk).strip().lower())
            if not target_ag:
                skipped_harnesses.append({
                    "name": str(lk),
                    "dir": str(hcfg.get("dir") or ""),
                    "count": len(hcfg.get("skills") or []),
                    "reason": "不在当前受支持端范围内，已跳过",
                })
                continue
            raw_skills = [str(s).strip() for s in (hcfg.get("skills") or []) if str(s).strip()]
            keep: list[str] = []
            for s in raw_skills:
                if s in available_after:
                    if s not in keep:
                        keep.append(s)
                else:
                    counts["missing_enabled"] += 1
                    missing_enabled.append({"harness": target_ag, "legacy_key": lk, "slug": s})
            keep.sort()
            mapped_harnesses[target_ag] = keep
            if apply:
                if replace_enabled:
                    manifest["harnesses"][target_ag]["enabled"] = list(keep)
                else:
                    merged = sorted(set(manifest["harnesses"][target_ag]["enabled"]) | set(keep))
                    manifest["harnesses"][target_ag]["enabled"] = merged

        backup_id = None
        if apply:
            backup_id = _finalize_store_backup(vdir, backup_dir, backed_items, "import_legacy")
            save_skill_manifest(vdir, manifest)
            with skm._CACHE_LOCK:
                skm._SUMMARY_CACHE.clear()
        return mapped_harnesses, backup_id

    if apply:
        vdir.mkdir(parents=True, exist_ok=True)
        with _writer_lock(_lock_path(vdir)):
            mapped_harnesses, backup_id = _run_inner()
    else:
        mapped_harnesses, backup_id = _run_inner()

    return {
        "applied": bool(apply),
        "legacy_manifest": str(lpath),
        "store_src": str(store_src),
        "store_dir": str(sroot),
        "backup_id": backup_id,
        "counts": counts,
        "mapped_harnesses": mapped_harnesses,
        "skipped_harnesses": skipped_harnesses,
        "missing_sources": missing_sources,
        "missing_enabled": missing_enabled,
        "items": items,
    }


def toggle_manifest_skill_api(
    vault: Path,
    *,
    slug: str,
    harness: str,
    enabled: bool,
    sync_now: bool = False,
) -> dict:
    """声明式开关某 Skill 在指定 Harness 上的启用状态 (写入 manifest.json)。"""
    skm = _sk()
    vdir = Path(vault)
    safe_slug = skm._validate_skill_slug(slug)
    if harness not in skm.ALL_AGENTS:
        raise ValueError(f"不支持的 Harness: {harness} (可选: {', '.join(skm.ALL_AGENTS)})")
    vdir.mkdir(parents=True, exist_ok=True)
    with _writer_lock(_lock_path(vdir)):
        manifest = load_skill_manifest(vdir)
        ment = manifest["skills"].get(safe_slug)
        if enabled:
            if ment is None or not (skills_store_dir(vdir) / safe_slug / "SKILL.md").is_file():
                raise ValueError(f"Skill {safe_slug} 尚未入库到 Vault 中央库，请先执行 adopt 纳管")
            if ment.get("status") == "archived":
                raise ValueError(f"Skill {safe_slug} 处于归档状态，请先执行 restore 恢复后再启用")
        cur = set(manifest["harnesses"][harness]["enabled"])
        if enabled:
            cur.add(safe_slug)
        else:
            cur.discard(safe_slug)
        manifest["harnesses"][harness]["enabled"] = sorted(cur)
        save_skill_manifest(vdir, manifest)

    out = {"slug": safe_slug, "harness": harness, "enabled": bool(enabled), "manifest_path": str(skills_manifest_path(vdir))}
    if sync_now:
        out["sync_plan"] = sync_skills_api(vdir, harness=harness, selected=[safe_slug], prune=(not enabled), apply=False)
    return out


def sync_skills_api(
    vault: Path,
    *,
    harness: str = "all",
    selected: list[str] | None = None,
    conflict: str = "skip",
    normalize: bool = True,
    prune: bool = False,
    prune_disabled: bool = False,
    refresh_external: bool = True,
    apply: bool = False,
) -> dict:
    """按 Vault manifest.json 对齐各端活跃目录 (外部源自动刷新 + 真实目录复制 + 哈希增量跳过 + 安全解绑软链 + 备份回滚)。"""
    skm = _sk()
    vdir = Path(vault)
    sroot = skills_store_dir(vdir)
    if conflict not in ("skip", "overwrite"):
        raise ValueError(f"不支持的 sync 冲突策略: {conflict} (可选: skip | overwrite)")
    targets = list(skm.ALL_AGENTS) if harness == "all" else [harness]
    for ag in targets:
        if ag not in skm.ALL_AGENTS:
            raise ValueError(f"不支持的 Harness: {ag} (可选: {', '.join(skm.ALL_AGENTS)}, all)")

    want = {skm._validate_skill_slug(s) for s in selected if str(s).strip()} if selected is not None else None
    counts = {
        "synced": 0, "replaced_link": 0, "overwritten": 0, "skipped_identical": 0,
        "skipped_conflict": 0, "pruned": 0, "missing_in_store": 0, "refreshed_external": 0,
    }
    items: list[dict] = []
    backups: dict[str, str] = {}
    used_sources: dict[str, set[str]] = {ag: set() for ag in targets}

    def _run_inner():
        manifest = load_skill_manifest(vdir)
        ext_backup_dir: Path | None = None
        ext_backed_items: list[dict] = []
        manifest_dirty = False
        if refresh_external:
            target_enabled_slugs: set[str] = set()
            for ag in targets:
                for sl in (manifest["harnesses"][ag].get("enabled") or []):
                    if want is None or sl in want:
                        target_enabled_slugs.add(sl)
            for slug in sorted(target_enabled_slugs):
                ment = manifest["skills"].get(slug) or {}
                if ment.get("status") == "archived":
                    continue
                origin = ment.get("origin") or {}
                if origin.get("type") != "external" or not origin.get("path"):
                    continue
                ep = Path(str(origin["path"])).expanduser()
                if not ep.is_dir() or not (ep / "SKILL.md").is_file():
                    continue
                dst_store = skm._safe_child_dir(sroot, slug)
                has_store = (dst_store / "SKILL.md").is_file()
                if has_store and _dir_matches_raw(dst_store, ep):
                    continue
                if has_store and _drift_direction(_max_dir_mtime_ns(dst_store), _max_dir_mtime_ns(ep)) == "vault_ahead" and conflict != "overwrite":
                    continue
                if apply:
                    sroot.mkdir(parents=True, exist_ok=True)
                    if has_store:
                        ext_backup_dir = _backup_store_skill(vdir, ext_backup_dir, slug, ext_backed_items)
                    _ops._copy_skill_dir(ep, dst_store, normalize=False, target_slug=slug)
                    updated_ent = _build_entry_from_store(vdir, slug, ment, origin=dict(origin), status="active")
                    if updated_ent is not None:
                        manifest["skills"][slug] = updated_ent
                        manifest_dirty = True
                counts["refreshed_external"] += 1
                items.append({"harness": "vault", "slug": slug, "action": "refresh_external", "dest_path": str(dst_store)})
            if apply and manifest_dirty:
                ext_bid = _finalize_store_backup(vdir, ext_backup_dir, ext_backed_items, "sync_external")
                if ext_bid:
                    backups["vault_external"] = ext_bid
                save_skill_manifest(vdir, manifest)
        for ag in targets:
            dest_root, plugin_dir, pname = _harness_dest_root(manifest, ag)
            enabled = list(manifest["harnesses"][ag]["enabled"])
            enabled_set = set(enabled)
            disk_entries = _scan_harness_entries(dest_root, ag)
            backup_dir: Path | None = None
            backed_items: list[dict] = []
            changed_this_ag = 0

            def _ensure_backup(slug: str, dst_path: Path):
                nonlocal backup_dir
                if (dst_path / "SKILL.md").is_file():
                    if backup_dir is None:
                        backup_dir = skm._make_skill_backup_dir(vdir, f"sync-{ag}")
                    backup_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copytree(dst_path, backup_dir / slug, dirs_exist_ok=True)
                    backed_items.append({"slug": slug, "dest_path": str(dst_path)})

            for slug in enabled:
                if want is not None and slug not in want:
                    continue
                ment = manifest["skills"].get(slug) or {}
                if ment.get("status") == "archived":
                    continue
                src = skm._safe_child_dir(sroot, slug)
                dst = skm._safe_child_dir(dest_root, slug)
                if not (src / "SKILL.md").is_file():
                    counts["missing_in_store"] += 1
                    items.append({"harness": ag, "slug": slug, "action": "missing_in_store", "dest_path": str(dst)})
                    continue
                store_meta = skm._inspect_skill_dir(src, sroot, "vault", "store", slug)
                if store_meta is None:
                    counts["missing_in_store"] += 1
                    continue
                ditem = disk_entries.get(slug)
                is_link = bool(ditem and ditem.get("is_link"))
                drift_dir = ""
                if ditem is None:
                    action = "copy"
                elif is_link:
                    # 硬约束: 历史 symlink/Junction 一律转为真实目录，避免 Go/Rust 扫描器静默跳过
                    action = "replace_link"
                elif skm._target_match_skill(dst, store_meta, normalize=normalize):
                    action = "identical"
                else:
                    drift_dir = _drift_direction(_max_dir_mtime_ns(src), int(ditem.get("mtime_ns") or 0))
                    action = "overwrite" if conflict == "overwrite" else "conflict_skip"

                if action == "identical":
                    counts["skipped_identical"] += 1
                elif action == "conflict_skip":
                    counts["skipped_conflict"] += 1
                else:
                    used_sources[ag].add("vault")
                    if apply:
                        dest_root.mkdir(parents=True, exist_ok=True)
                        if action in ("overwrite", "replace_link") and os.path.lexists(dst):
                            _ensure_backup(slug, dst)
                        _ops._copy_skill_dir(src, dst, normalize=normalize, target_slug=slug)
                        changed_this_ag += 1
                    if action == "replace_link":
                        counts["replaced_link"] += 1
                    elif action == "overwrite":
                        counts["overwritten"] += 1
                    counts["synced"] += 1
                items.append({
                    "harness": ag, "slug": slug, "action": action,
                    "drift_dir": drift_dir, "was_link": is_link, "dest_path": str(dst),
                })

            if prune or prune_disabled:
                managed_slugs = set((manifest.get("skills") or {}).keys())
                for slug, ditem in sorted(disk_entries.items()):
                    if slug in enabled_set:
                        continue
                    if not prune and slug not in managed_slugs:
                        continue  # prune_disabled 模式仅清理已纳管且被停用/归档的副本，绝不误删未纳管 Skill
                    if want is not None and slug not in want:
                        continue
                    dst = skm._safe_child_dir(dest_root, slug)
                    if apply:
                        _ensure_backup(slug, dst)
                        skm._remove_dir_or_link(dst)
                        changed_this_ag += 1
                    counts["pruned"] += 1
                    items.append({"harness": ag, "slug": slug, "action": "prune" if not apply else "pruned", "dest_path": str(dst)})

            if apply and changed_this_ag > 0 and plugin_dir is not None and dest_root.is_dir():
                total_in_plugin = sum(1 for d in dest_root.iterdir() if d.is_dir() and (d / "SKILL.md").is_file())
                _ops._write_agy_plugin_manifest(plugin_dir, pname, used_sources[ag] or {"vault"}, total_in_plugin)

            if apply and backup_dir is not None and backed_items:
                hcfg = manifest["harnesses"][ag]
                skm._write_skill_backup_manifest(
                    backup_dir, f"sync-{ag}", source="vault", target=ag,
                    agy_mode=str(hcfg.get("mode") or "skills") if ag == "antigravity" else "",
                    plugin_name=pname, dest_root=dest_root, workspace_dir=None, items=backed_items,
                )
                backups[ag] = backup_dir.name

        if apply and (counts["synced"] > 0 or counts["pruned"] > 0):
            with skm._CACHE_LOCK:
                skm._SUMMARY_CACHE.clear()

    if apply:
        vdir.mkdir(parents=True, exist_ok=True)
        with _writer_lock(_lock_path(vdir)):
            _run_inner()
    else:
        _run_inner()

    return {
        "applied": bool(apply),
        "harness": harness,
        "conflict": conflict,
        "prune": bool(prune),
        "normalize": bool(normalize),
        "counts": counts,
        "backups": backups,
        "items": items,
    }


def archive_skills_api(
    vault: Path,
    *,
    slugs: list[str],
    reason: str = "",
    apply: bool = False,
) -> dict:
    """归档停用 Skill：从各端活跃目录安全移出 (先备份)，Vault store 本体永久保留。"""
    skm = _sk()
    vdir = Path(vault)
    if not isinstance(slugs, list) or not slugs:
        raise ValueError("请指定至少一个要归档的 Skill slug")
    clean_slugs: list[str] = []
    seen: set[str] = set()
    for raw in slugs:
        s = skm._validate_skill_slug(raw)
        if s not in seen:
            seen.add(s)
            clean_slugs.append(s)

    counts = {"archived": 0, "removed_copies": 0, "kept_in_vault": 0, "auto_adopted": 0, "missing_in_vault": 0}
    backups: dict[str, str] = {}
    items: list[dict] = []

    def _run_inner():
        manifest = load_skill_manifest(vdir)
        sroot = skills_store_dir(vdir)
        # 预校验: 若尚未入库 store/，先确认各端存在唯一有效副本以便自动入库 (确保归档永不丢本体、必然可 restore)
        plans: list[tuple[str, bool, tuple[str, Path] | None]] = []
        for slug in clean_slugs:
            sdir = skm._safe_child_dir(sroot, slug)
            in_store = (sdir / "SKILL.md").is_file()
            adopt_pick: tuple[str, Path] | None = None
            if not in_store:
                cands: list[tuple[str, Path, int, str]] = []
                for ag in skm.ALL_AGENTS:
                    dest_root, _, _ = _harness_dest_root(manifest, ag)
                    cand = skm._safe_child_dir(dest_root, slug)
                    if (cand / "SKILL.md").is_file():
                        dig, _, _ = skm._dir_digest(cand)
                        if dig:
                            cands.append((ag, cand, _max_dir_mtime_ns(cand), dig))
                if not cands:
                    raise ValueError(
                        f"Skill {slug} 尚未入库到 Vault 中央库，且各端未发现有效 SKILL.md 副本；请先执行 adopt 或检查路径后再归档"
                    )
                distinct_digs = {c[3] for c in cands}
                if len(distinct_digs) > 1:
                    ags = ", ".join(c[0] for c in cands)
                    raise ValueError(
                        f"Skill {slug} 尚未入库且在多个端存在不同版本 ({ags})；请先执行 cv skills adopt --from <端> --only {slug} 入库后再归档"
                    )
                best = max(cands, key=lambda c: c[2])
                adopt_pick = (best[0], best[1])
            plans.append((slug, in_store, adopt_pick))

        per_ag_backups: dict[str, tuple[Path, list[dict], Path, str]] = {}
        for slug, in_store, adopt_pick in plans:
            sdir = skm._safe_child_dir(sroot, slug)
            auto_adopted = False
            adopt_from = ""
            if not in_store and adopt_pick is not None:
                adopt_from, adopt_src = adopt_pick
                auto_adopted = True
                if apply:
                    sroot.mkdir(parents=True, exist_ok=True)
                    _ops._copy_skill_dir(adopt_src, sdir, normalize=False, target_slug=slug)
                    origin = {"type": "agent", "agent": adopt_from, "path": str(adopt_src), "imported_at": _cv().now_iso()}
                    ent0 = _build_entry_from_store(vdir, slug, manifest["skills"].get(slug), origin=origin, status="active")
                    if ent0 is not None:
                        manifest["skills"][slug] = ent0
                    in_store = True
                counts["auto_adopted"] += 1

            prev_harnesses = [ag for ag in skm.ALL_AGENTS if slug in manifest["harnesses"][ag]["enabled"]]
            removed_from: list[str] = []
            for ag in skm.ALL_AGENTS:
                dest_root, plugin_dir, pname = _harness_dest_root(manifest, ag)
                dst = skm._safe_child_dir(dest_root, slug)
                has_md = (dst / "SKILL.md").is_file()
                is_link = skm._is_reparse_or_symlink(dst)
                if has_md or is_link:
                    if apply:
                        if has_md:
                            if ag not in per_ag_backups:
                                per_ag_backups[ag] = (skm._make_skill_backup_dir(vdir, f"archive-{ag}"), [], dest_root, pname)
                            bdir, bitems, _, _ = per_ag_backups[ag]
                            bdir.mkdir(parents=True, exist_ok=True)
                            shutil.copytree(dst, bdir / slug, dirs_exist_ok=True)
                            bitems.append({"slug": slug, "dest_path": str(dst)})
                        skm._remove_dir_or_link(dst)
                    removed_from.append(ag)
                    counts["removed_copies"] += 1
                    if apply and plugin_dir is not None and dest_root.is_dir():
                        total_in_plugin = sum(1 for d in dest_root.iterdir() if d.is_dir() and (d / "SKILL.md").is_file())
                        _ops._write_agy_plugin_manifest(plugin_dir, pname, {"vault"}, total_in_plugin)

            if apply:
                for ag in skm.ALL_AGENTS:
                    if slug in manifest["harnesses"][ag]["enabled"]:
                        manifest["harnesses"][ag]["enabled"] = [x for x in manifest["harnesses"][ag]["enabled"] if x != slug]
                ent = dict(manifest["skills"].get(slug) or {"slug": slug})
                merged_prev = sorted(set(prev_harnesses) | set(removed_from))
                ent["status"] = "archived"
                ent["archived_at"] = _cv().now_iso()
                ent["archive_reason"] = str(reason or "")
                ent["prev_harnesses"] = merged_prev or list(ent.get("prev_harnesses") or [])
                manifest["skills"][slug] = ent

            if in_store or auto_adopted:
                counts["kept_in_vault"] += 1
            else:
                counts["missing_in_vault"] += 1
            counts["archived"] += 1
            items.append({
                "slug": slug,
                "in_vault": in_store,
                "auto_adopted": auto_adopted,
                "adopt_from": adopt_from,
                "removed_from": removed_from,
                "prev_harnesses": prev_harnesses,
                "action": "archived" if apply else "planned_archive",
            })

        if apply:
            for ag, (bdir, bitems, dest_root, pname) in per_ag_backups.items():
                if bitems:
                    hcfg = manifest["harnesses"][ag]
                    skm._write_skill_backup_manifest(
                        bdir, f"archive-{ag}", source="vault", target=ag,
                        agy_mode=str(hcfg.get("mode") or "skills") if ag == "antigravity" else "",
                        plugin_name=pname, dest_root=dest_root, workspace_dir=None, items=bitems,
                    )
                    backups[ag] = bdir.name
            save_skill_manifest(vdir, manifest)
            with skm._CACHE_LOCK:
                skm._SUMMARY_CACHE.clear()

    if apply:
        vdir.mkdir(parents=True, exist_ok=True)
        with _writer_lock(_lock_path(vdir)):
            _run_inner()
    else:
        _run_inner()

    return {
        "applied": bool(apply),
        "reason": str(reason or ""),
        "counts": counts,
        "backups": backups,
        "items": items,
    }


def restore_skills_api(
    vault: Path,
    *,
    slugs: list[str],
    harnesses: list[str] | None = None,
    sync_files: bool = True,
    apply: bool = False,
) -> dict:
    """将已归档 Skill 恢复为 active，并按需同步回指定 (或归档前) 端。"""
    skm = _sk()
    vdir = Path(vault)
    if not isinstance(slugs, list) or not slugs:
        raise ValueError("请指定至少一个要恢复的 Skill slug")
    clean_slugs = [skm._validate_skill_slug(s) for s in slugs]
    if harnesses is not None:
        for ag in harnesses:
            if ag not in skm.ALL_AGENTS:
                raise ValueError(f"不支持的 Harness: {ag}")

    restored: list[dict] = []

    def _run_inner():
        manifest = load_skill_manifest(vdir)
        for slug in clean_slugs:
            ment = manifest["skills"].get(slug)
            if ment is None or not (skills_store_dir(vdir) / slug / "SKILL.md").is_file():
                restored.append({"slug": slug, "action": "missing_in_vault", "harnesses": []})
                continue
            target_ags = list(harnesses) if harnesses is not None else list(ment.get("prev_harnesses") or [])
            if apply:
                ment["status"] = "active"
                ment["archived_at"] = None
                ment["archive_reason"] = ""
                ment["prev_harnesses"] = []
                for ag in target_ags:
                    en = manifest["harnesses"][ag]["enabled"]
                    if slug not in en:
                        en.append(slug)
                        en.sort()
            restored.append({"slug": slug, "action": "restored" if apply else "planned_restore", "harnesses": target_ags})
        if apply:
            save_skill_manifest(vdir, manifest)

    if apply:
        vdir.mkdir(parents=True, exist_ok=True)
        with _writer_lock(_lock_path(vdir)):
            _run_inner()
    else:
        _run_inner()

    sync_res = None
    if sync_files:
        sync_ags = sorted({ag for r in restored for ag in r["harnesses"] if r["action"] != "missing_in_vault"})
        valid_slugs = [r["slug"] for r in restored if r["action"] != "missing_in_vault"]
        if sync_ags and valid_slugs:
            if apply:
                merged_counts = {
                    "synced": 0, "replaced_link": 0, "overwritten": 0, "skipped_identical": 0,
                    "skipped_conflict": 0, "pruned": 0, "missing_in_store": 0,
                }
                merged_items: list[dict] = []
                merged_backups: dict[str, str] = {}
                for ag in sync_ags:
                    sr = sync_skills_api(vdir, harness=ag, selected=valid_slugs, conflict="skip", apply=True)
                    for k in merged_counts:
                        merged_counts[k] += int(sr["counts"].get(k) or 0)
                    merged_items.extend(sr["items"])
                    merged_backups.update(sr["backups"])
                sync_res = {"applied": True, "harnesses": sync_ags, "counts": merged_counts, "backups": merged_backups, "items": merged_items}
            else:
                sync_res = {
                    "applied": False,
                    "harnesses": sync_ags,
                    "items": [
                        {"harness": ag, "slug": r["slug"], "action": "planned_copy"}
                        for r in restored if r["action"] != "missing_in_vault"
                        for ag in r["harnesses"]
                    ],
                }
    return {
        "applied": bool(apply),
        "items": restored,
        "sync": sync_res,
    }


def inspect_vault_skill_api(
    vault: Path,
    slug: str,
    *,
    target: str = "",
    normalize: bool = True,
) -> dict:
    """预览 Vault store 中的 Skill，并与指定端实盘或 origin.path 生成差异对比。"""
    skm = _sk()
    vdir = Path(vault)
    safe_slug = skm._validate_skill_slug(slug)
    sroot = skills_store_dir(vdir)
    sdir = skm._safe_child_dir(sroot, safe_slug)
    if not (sdir / "SKILL.md").is_file():
        raise ValueError(f"Vault 中央库中未找到 Skill: {safe_slug}")
    meta = skm._inspect_skill_dir(sdir, sroot, "vault", "store", safe_slug)
    if meta is None:
        raise ValueError(f"无法读取 Skill 元数据: {safe_slug}")
    raw_md, raw_trunc = _ops._read_truncated_text(sdir / "SKILL.md")
    planned_md, rewrites = skm.normalize_skill_md(raw_md, safe_slug) if (normalize and target != "origin") else (raw_md, [])
    src_manifest, _, _, _ = skm._scan_dir_manifest(sdir)
    src_files = [{"rel": r, "size": sz} for r, _, sz, _ in src_manifest]

    manifest = load_skill_manifest(vdir)
    ment = manifest["skills"].get(safe_slug) or {}
    target_info = {
        "target": target or None,
        "dest_path": None,
        "target_exists": False,
        "target_status": "new",
        "target_skill_md": "",
        "target_truncated": False,
        "diff_lines": [],
        "diff_truncated": False,
        "files_added": [],
        "files_removed": [],
        "files_changed": [],
    }
    dst: Path | None = None
    if target == "origin":
        op = (ment.get("origin") or {}).get("path")
        dst = Path(str(op)) if op else None
    elif target:
        if target not in skm.ALL_AGENTS:
            raise ValueError(f"不支持的对比端: {target}")
        dst, _, _ = _harness_dest_root(manifest, target)
        dst = dst / safe_slug

    if dst is not None:
        target_info["dest_path"] = str(dst)
        if (dst / "SKILL.md").is_file():
            target_info["target_exists"] = True
            matched = (
                _dir_matches_raw(sdir, dst)
                if target == "origin"
                else skm._target_match_skill(dst, meta, normalize=normalize)
            )
            target_info["target_status"] = "identical" if matched else "drift"
            tgt_md, tgt_trunc = _ops._read_truncated_text(dst / "SKILL.md")
            target_info["target_skill_md"] = tgt_md
            target_info["target_truncated"] = tgt_trunc
            dlines = list(difflib.unified_diff(
                tgt_md.splitlines(), planned_md.splitlines(),
                fromfile=f"{target}/{safe_slug}/SKILL.md",
                tofile=f"vault/{safe_slug}/SKILL.md",
                lineterm="", n=3,
            ))
            target_info["diff_truncated"] = len(dlines) > skm._DIFF_MAX_LINES
            target_info["diff_lines"] = dlines[:skm._DIFF_MAX_LINES]
            tgt_manifest, _, _, _ = skm._scan_dir_manifest(dst)
            src_map = {r: (p, sz, mt) for r, p, sz, mt in src_manifest}
            tgt_map = {r: (p, sz, mt) for r, p, sz, mt in tgt_manifest}
            target_info["files_added"] = sorted(r for r in src_map if r not in tgt_map)
            target_info["files_removed"] = sorted(r for r in tgt_map if r not in src_map)
            changed = []
            for r in sorted(set(src_map) & set(tgt_map)):
                if r == "SKILL.md":
                    if tgt_md.replace("\r\n", "\n") != planned_md.replace("\r\n", "\n"):
                        changed.append(r)
                else:
                    sh = skm._hash_file_entry(src_map[r][0], src_map[r][1], src_map[r][2], r.lower().endswith(".md"))
                    th = skm._hash_file_entry(tgt_map[r][0], tgt_map[r][1], tgt_map[r][2], r.lower().endswith(".md"))
                    if sh != th:
                        changed.append(r)
            target_info["files_changed"] = changed

    return {
        "skill": skm._strip_internal_fields([meta])[0],
        "manifest_entry": ment,
        "source_skill_md": raw_md,
        "raw_truncated": raw_trunc,
        "planned_skill_md": planned_md,
        "normalize": bool(normalize),
        "rewrites": rewrites,
        "source_files": src_files[:200],
        **target_info,
    }
