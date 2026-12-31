"""统一项目中心与工作线管理 (稳定项目 ID / 多目录关联 / 别名 / Git Worktree 建议 / 合并预览与撤销)。"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from cv_continuity_db import (
    ContinuityError,
    ProjectAmbiguityError,
    ProjectNotFoundError,
    auto_project_id,
    has_continuity_tables,
    inspect_local_git_identity,
    is_ungrouped_cwd,
    is_windows_path,
    json_dumps,
    json_loads,
    new_id,
    normalize_alias,
    normalize_path,
    open_ro,
    open_rw,
    path_basename,
    path_platform_kind,
    utc_now_iso,
)

PROJECT_STATUSES = ("active", "paused", "completed", "archived")
WORKSTREAM_STATUSES = ("active", "paused", "completed", "archived")


def _record_link_event(
    conn: sqlite3.Connection,
    project_id: str,
    action: str,
    target_kind: str,
    target_id: str,
    before: dict | None = None,
    after: dict | None = None,
    actor: str = "user",
) -> int:
    cur = conn.execute(
        "INSERT INTO project_link_history(project_id, action, target_kind, target_id, before_json, after_json, actor, created_at)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (
            project_id,
            action,
            target_kind,
            target_id,
            json_dumps(before or {}),
            json_dumps(after or {}),
            actor or "user",
            utc_now_iso(),
        ),
    )
    return int(cur.lastrowid)


def _snapshot_cwd_stats(conn: sqlite3.Connection) -> dict[str, dict]:
    """仅查 SQLite snapshots 表统计各目录顶层会话数与最近活动时间 (绝不读 JSON 文件)。"""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "snapshots" not in tables:
        return {}
    cols = {r[1] for r in conn.execute("PRAGMA table_info(snapshots)")}
    if "cwd" not in cols:
        return {}
    parent_col = "parent_snapshot" if "parent_snapshot" in cols else "NULL"
    sess_col = "session_ref" if "session_ref" in cols else "id"
    psref_col = "parent_session_ref" if "parent_session_ref" in cols else "''"
    sql = (
        f"SELECT cwd, agent, {sess_col} AS sref, id, created_at, {parent_col} AS p_snap, "
        f"COALESCE({psref_col}, '') AS p_sref FROM snapshots WHERE cwd IS NOT NULL AND cwd != ''"
    )
    rows = conn.execute(sql).fetchall()
    parent_ids = {r["p_snap"] for r in rows if r["p_snap"]}
    by_norm: dict[str, dict] = {}
    for r in rows:
        if r["id"] in parent_ids or r["p_sref"]:
            continue
        cwd = str(r["cwd"] or "").strip()
        if is_ungrouped_cwd(cwd):
            continue
        np = normalize_path(cwd)
        if not np:
            continue
        st = by_norm.get(np)
        if st is None:
            st = {
                "cwd": cwd,
                "norm_path": np,
                "name": path_basename(cwd) or cwd,
                "sessions": set(),
                "snapshots": 0,
                "latest": "",
                "agents": set(),
            }
            by_norm[np] = st
        st["snapshots"] += 1
        st["sessions"].add((str(r["agent"] or ""), str(r["sref"] or r["id"])))
        if r["agent"]:
            st["agents"].add(str(r["agent"]).lower())
        ts = str(r["created_at"] or "")
        if ts > st["latest"]:
            st["latest"] = ts
            st["cwd"] = cwd
    out: dict[str, dict] = {}
    for np, st in by_norm.items():
        out[np] = {
            "cwd": st["cwd"],
            "norm_path": np,
            "name": st["name"],
            "session_count": len(st["sessions"]),
            "snapshot_count": st["snapshots"],
            "last_activity_at": st["latest"],
            "agents": sorted(st["agents"]),
        }
    return out


def _hydrate_project_row(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    cwd_stats: dict[str, dict] | None = None,
) -> dict:
    pid = row["project_id"]
    sources = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM project_sources WHERE project_id=? AND active=1 ORDER BY linked_at ASC",
            (pid,),
        ).fetchall()
    ]
    aliases = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM project_aliases WHERE project_id=? AND active=1 ORDER BY created_at ASC",
            (pid,),
        ).fetchall()
    ]
    workstreams = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM project_workstreams WHERE project_id=? ORDER BY archived ASC, sort_order ASC, created_at ASC",
            (pid,),
        ).fetchall()
    ]
    sess_count = 0
    snap_count = 0
    last_act = str(row["last_activity_at"] or "")
    agents: set[str] = set()
    if cwd_stats:
        for src in sources:
            st = cwd_stats.get(src["norm_path"])
            if st:
                sess_count += st["session_count"]
                snap_count += st["snapshot_count"]
                agents.update(st["agents"])
                if st["last_activity_at"] > last_act:
                    last_act = st["last_activity_at"]
    return {
        "project_id": pid,
        "display_name": row["display_name"],
        "description": row["description"],
        "status": row["status"],
        "git_repo_key": row["git_repo_key"],
        "git_remote_sanitized": row["git_remote_sanitized"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "last_activity_at": last_act or row["updated_at"],
        "archived": bool(row["archived"]),
        "archive_reason": row["archive_reason"],
        "source_kind": row["source_kind"],
        "metadata": json_loads(row["metadata_json"], {}),
        "sources": [
            {
                "source_id": s["source_id"],
                "project_id": s["project_id"],
                "workstream_id": s["workstream_id"],
                "path": s["path"],
                "norm_path": s["norm_path"],
                "platform_kind": s["platform_kind"],
                "source_kind": s["source_kind"],
                "git_common_dir": s["git_common_dir"],
                "git_repo_key": s["git_repo_key"],
                "linked_at": s["linked_at"],
                "note": s["note"],
                "basis": s["basis"],
                "session_count": (cwd_stats or {}).get(s["norm_path"], {}).get("session_count", 0),
                "last_activity_at": (cwd_stats or {}).get(s["norm_path"], {}).get("last_activity_at", ""),
            }
            for s in sources
        ],
        "aliases": [
            {
                "alias_id": a["alias_id"],
                "alias": a["alias"],
                "confirmed": bool(a["confirmed"]),
                "created_at": a["created_at"],
            }
            for a in aliases
        ],
        "workstreams": [
            {
                "workstream_id": w["workstream_id"],
                "project_id": w["project_id"],
                "name": w["name"],
                "description": w["description"],
                "status": w["status"],
                "archived": bool(w["archived"]),
                "sort_order": w["sort_order"],
                "created_at": w["created_at"],
                "updated_at": w["updated_at"],
            }
            for w in workstreams
        ],
        "session_count": sess_count,
        "snapshot_count": snap_count,
        "workstream_count": sum(1 for w in workstreams if not w["archived"]),
        "agents": sorted(agents),
        "is_auto": False,
    }


def _auto_project_entry(st: dict) -> dict:
    np = st["norm_path"]
    pid = auto_project_id(np)
    return {
        "project_id": pid,
        "display_name": st["name"],
        "description": "",
        "status": "active",
        "git_repo_key": "",
        "git_remote_sanitized": "",
        "created_at": st["last_activity_at"],
        "updated_at": st["last_activity_at"],
        "last_activity_at": st["last_activity_at"],
        "archived": False,
        "archive_reason": "",
        "source_kind": "auto_cwd",
        "metadata": {},
        "sources": [
            {
                "source_id": f"autosrc_{pid[5:]}",
                "project_id": pid,
                "workstream_id": "",
                "path": st["cwd"],
                "norm_path": np,
                "platform_kind": path_platform_kind(st["cwd"]),
                "source_kind": "auto_cwd",
                "git_common_dir": "",
                "git_repo_key": "",
                "linked_at": st["last_activity_at"],
                "note": "",
                "basis": "snapshot_cwd",
                "session_count": st["session_count"],
                "last_activity_at": st["last_activity_at"],
            }
        ],
        "aliases": [],
        "workstreams": [],
        "session_count": st["session_count"],
        "snapshot_count": st["snapshot_count"],
        "workstream_count": 0,
        "agents": st["agents"],
        "is_auto": True,
    }


def list_projects(
    vault: Path,
    *,
    include_archived: bool = False,
    include_auto: bool = True,
    allowed_project_ids: list[str] | None = None,
    read_only: bool = True,
) -> list[dict]:
    """列出持久化项目及（可选）从 snapshots.cwd 自动发现的未托管项目。绝不修改历史快照。"""
    conn = open_ro(vault) if read_only else open_rw(vault)
    if conn is None:
        return []
    try:
        cwd_stats = _snapshot_cwd_stats(conn)
        has_tables = has_continuity_tables(conn)
        items: list[dict] = []
        claimed_paths: set[str] = set()
        if has_tables:
            sql = "SELECT * FROM projects"
            params: list[Any] = []
            if not include_archived:
                sql += " WHERE archived = 0"
            rows = conn.execute(sql, params).fetchall()
            for r in rows:
                p = _hydrate_project_row(conn, r, cwd_stats=cwd_stats)
                items.append(p)
            # 已归档项目的路径也不能重新以 auto 形式泄漏，避免用户困惑
            for r in conn.execute("SELECT norm_path FROM project_sources WHERE active=1").fetchall():
                claimed_paths.add(r["norm_path"])
        if include_auto:
            for np, st in cwd_stats.items():
                if np in claimed_paths:
                    continue
                items.append(_auto_project_entry(st))
    finally:
        conn.close()

    if allowed_project_ids is not None:
        allowed_set = set(allowed_project_ids)
        items = [it for it in items if it["project_id"] in allowed_set]

    items.sort(key=lambda x: (bool(x["archived"]), x["is_auto"], -(ord("1") if x["last_activity_at"] else 0)))
    items.sort(key=lambda x: (0 if not x["archived"] else 1, x["last_activity_at"] or "", x["display_name"]), reverse=False)
    items.sort(key=lambda x: (x["last_activity_at"] or "", x["display_name"].casefold()), reverse=True)
    items.sort(key=lambda x: 1 if x["archived"] else 0)
    return items


def resolve_project_scope(
    vault: Path,
    project_ref: str,
    *,
    include_archived: bool = True,
    include_auto: bool = True,
    read_only: bool = True,
) -> dict:
    """严格解析项目引用:
    优先级: project_id > 完整目录精确匹配 > 已确认别名精确匹配 > 唯一显示名/目录名匹配。
    绝不做子串模糊合并；遇到歧义时抛 ProjectAmbiguityError 并附候选。
    """
    raw = str(project_ref or "").strip()
    if not raw or not raw.rstrip("/\\"):
        raise ContinuityError("请指定项目 ID、已确认别名、项目名或完整目录")

    all_projects = list_projects(
        vault,
        include_archived=include_archived,
        include_auto=include_auto,
        read_only=read_only,
    )

    # 1. project_id 精确命中
    for p in all_projects:
        if p["project_id"] == raw:
            return p

    # 2. 完整目录精确命中 (包含 / 或 \ 或盘符)
    has_sep = ("/" in raw) or ("\\" in raw) or (len(raw) >= 2 and raw[1] == ":")
    if has_sep:
        q_norm = normalize_path(raw)
        path_matches = []
        for p in all_projects:
            for s in p["sources"]:
                cand_norm = s["norm_path"]
                # Windows 路径不区分大小写；POSIX 严格区分
                if is_windows_path(s["path"]) and is_windows_path(raw):
                    hit = cand_norm == q_norm
                else:
                    hit = cand_norm == q_norm
                if hit:
                    path_matches.append(p)
                    break
        if len(path_matches) == 1:
            return path_matches[0]
        if len(path_matches) > 1:
            raise ProjectAmbiguityError(
                f"路径「{raw}」命中了多个项目，请改用项目 ID",
                candidates=[{"project_id": x["project_id"], "display_name": x["display_name"]} for x in path_matches],
            )

    # 3. 已确认别名精确命中
    q_alias = normalize_alias(raw)
    alias_matches = [
        p for p in all_projects
        if any(a["confirmed"] and normalize_alias(a["alias"]) == q_alias for a in p["aliases"])
    ]
    if len(alias_matches) == 1:
        return alias_matches[0]
    if len(alias_matches) > 1:
        cands = [{"project_id": x["project_id"], "display_name": x["display_name"],
                  "paths": [s["path"] for s in x["sources"]]} for x in alias_matches]
        names = "、".join(f"{x['display_name']}({x['project_id']})" for x in alias_matches)
        raise ProjectAmbiguityError(f"别名「{raw}」命中多个项目，请指定项目 ID：{names}", candidates=cands)

    # 4. 精确显示名或目录 basename 匹配 (不做模糊子串合并)
    exact_matches = []
    casefold_matches = []
    for p in all_projects:
        disp = p["display_name"]
        bases = [path_basename(s["path"]) for s in p["sources"]]
        if disp == raw or raw in bases:
            exact_matches.append(p)
            continue
        is_win_only = all(is_windows_path(s["path"]) for s in p["sources"]) if p["sources"] else True
        if disp.casefold() == q_alias or (is_win_only and any(b.casefold() == q_alias for b in bases)):
            casefold_matches.append(p)

    # 如果存在严格大小写命中且同时存在仅忽略大小写的 POSIX 同名目录，视为歧义保护
    combined = exact_matches + [p for p in casefold_matches if p not in exact_matches]
    if not combined:
        # Windows/用户友好大小写不敏感检查仅在没有精确歧义时用于显示名/basename
        cf_all = [
            p for p in all_projects
            if p["display_name"].casefold() == q_alias
            or any(path_basename(s["path"]).casefold() == q_alias for s in p["sources"])
        ]
        combined = cf_all

    if not combined:
        raise ProjectNotFoundError(f"未找到项目「{raw}」，请先检查项目列表或指定完整目录")
    if len(combined) > 1:
        paths = "、".join(
            (x["sources"][0]["path"] if x["sources"] else x["project_id"])
            for x in combined
        )
        cands = [
            {
                "project_id": x["project_id"],
                "display_name": x["display_name"],
                "paths": [s["path"] for s in x["sources"]],
                "is_auto": x["is_auto"],
            }
            for x in combined
        ]
        raise ProjectAmbiguityError(
            f"项目「{raw}」有同名目录或重名项目，请指定完整路径或项目 ID：{paths}",
            candidates=cands,
        )
    return combined[0]


def materialize_project(vault: Path, project_ref: str) -> dict:
    """将 auto_ 项目显式固化为持久化项目 (仅在写操作或用户显式纳管时调用)。"""
    proj = resolve_project_scope(vault, project_ref, read_only=True)
    if not proj["is_auto"]:
        return proj
    src = proj["sources"][0] if proj["sources"] else None
    norm_p = src["norm_path"] if src else ""
    raw_path = src["path"] if src else ""
    pid = proj["project_id"]
    git_info = inspect_local_git_identity(raw_path) if raw_path else {"is_git": False}
    ts = utc_now_iso()
    conn = open_rw(vault)
    try:
        # 幂等检查: 若该路径已被其他项目绑定则直接返回该绑定项目
        if norm_p:
            existing_src = conn.execute(
                "SELECT project_id FROM project_sources WHERE norm_path=? AND active=1", (norm_p,)
            ).fetchone()
            if existing_src:
                row = conn.execute("SELECT * FROM projects WHERE project_id=?", (existing_src["project_id"],)).fetchone()
                if row:
                    return _hydrate_project_row(conn, row, _snapshot_cwd_stats(conn))
        existing_p = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
        if existing_p:
            return _hydrate_project_row(conn, existing_p, _snapshot_cwd_stats(conn))
        conn.execute(
            "INSERT INTO projects(project_id, display_name, description, status, git_repo_key,"
            " git_remote_sanitized, created_at, updated_at, last_activity_at, archived, source_kind)"
            " VALUES(?,?,?,?,?,?,?,?,?,0,'materialized')",
            (
                pid,
                proj["display_name"],
                "",
                "active",
                git_info.get("git_repo_key", ""),
                git_info.get("git_remote_sanitized", ""),
                ts,
                ts,
                proj.get("last_activity_at") or ts,
            ),
        )
        if raw_path:
            sid = new_id("src")
            conn.execute(
                "INSERT INTO project_sources(source_id, project_id, workstream_id, path, norm_path,"
                " platform_kind, source_kind, git_common_dir, git_repo_key, active, linked_at, updated_at, basis)"
                " VALUES(?,?,?,?,?,?,?,?,?,1,?,?,?)",
                (
                    sid,
                    pid,
                    "",
                    raw_path,
                    norm_p,
                    path_platform_kind(raw_path),
                    "snapshot_cwd",
                    git_info.get("git_common_dir", ""),
                    git_info.get("git_repo_key", ""),
                    ts,
                    ts,
                    "从现有会话目录自动纳管",
                ),
            )
            _record_link_event(
                conn, pid, "link_path", "source", sid,
                before={}, after={"path": raw_path, "norm_path": norm_p}, actor="system",
            )
        conn.commit()
        row = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
        return _hydrate_project_row(conn, row, _snapshot_cwd_stats(conn))
    finally:
        conn.close()


def create_project(
    vault: Path,
    name: str,
    *,
    description: str = "",
    paths: list[str] | None = None,
    aliases: list[str] | None = None,
    workstreams: list[str] | None = None,
    actor: str = "user",
) -> dict:
    display_name = " ".join(str(name or "").strip().split())
    if not display_name:
        raise ContinuityError("项目名称不能为空")
    if len(display_name) > 120:
        raise ContinuityError("项目名称不能超过 120 个字符")
    ts = utc_now_iso()
    pid = new_id("proj")
    conn = open_rw(vault)
    try:
        conn.execute("BEGIN")
        try:
            conn.execute(
                "INSERT INTO projects(project_id, display_name, description, status, created_at, updated_at, source_kind)"
                " VALUES(?,?,?,?,?,?,?)",
                (pid, display_name, str(description or "").strip()[:1000], "active", ts, ts, "manual"),
            )
            _record_link_event(conn, pid, "create_project", "project", pid, after={"display_name": display_name}, actor=actor)
            for ws_name in workstreams or []:
                wn = " ".join(str(ws_name or "").strip().split())
                if wn:
                    wid = new_id("ws")
                    conn.execute(
                        "INSERT OR IGNORE INTO project_workstreams(workstream_id, project_id, name, status, created_at, updated_at)"
                        " VALUES(?,?,?,?,?,?)",
                        (wid, pid, wn[:80], "active", ts, ts),
                    )
            for raw_al in aliases or []:
                al = " ".join(str(raw_al or "").strip().split())
                if al:
                    aid = new_id("ali")
                    conn.execute(
                        "INSERT INTO project_aliases(alias_id, project_id, alias, norm_alias, confirmed, active, created_at)"
                        " VALUES(?,?,?,?,1,1,?)",
                        (aid, pid, al[:80], normalize_alias(al), ts),
                    )
            repo_key = ""
            repo_remote = ""
            for raw_p in paths or []:
                rp = str(raw_p or "").strip()
                if not rp:
                    continue
                np = normalize_path(rp)
                conflict = conn.execute(
                    "SELECT project_id FROM project_sources WHERE norm_path=? AND active=1", (np,)
                ).fetchone()
                if conflict:
                    raise ContinuityError(f"目录「{rp}」已关联到项目 {conflict['project_id']}，请先解除关联")
                git_info = inspect_local_git_identity(rp)
                if not repo_key and git_info.get("git_repo_key"):
                    repo_key = git_info["git_repo_key"]
                    repo_remote = git_info.get("git_remote_sanitized", "")
                sid = new_id("src")
                conn.execute(
                    "INSERT INTO project_sources(source_id, project_id, workstream_id, path, norm_path,"
                    " platform_kind, source_kind, git_common_dir, git_repo_key, active, linked_at, updated_at, basis)"
                    " VALUES(?,?,?,?,?,?,?,?,?,1,?,?,?)",
                    (
                        sid, pid, "", rp, np, path_platform_kind(rp), "manual",
                        git_info.get("git_common_dir", ""), git_info.get("git_repo_key", ""),
                        ts, ts, "用户创建项目时绑定",
                    ),
                )
                _record_link_event(
                    conn, pid, "link_path", "source", sid,
                    after={"path": rp, "norm_path": np}, actor=actor,
                )
            if repo_key or repo_remote:
                conn.execute(
                    "UPDATE projects SET git_repo_key=?, git_remote_sanitized=? WHERE project_id=?",
                    (repo_key, repo_remote, pid),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        row = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
        return _hydrate_project_row(conn, row, _snapshot_cwd_stats(conn))
    finally:
        conn.close()


def update_project(
    vault: Path,
    project_ref: str,
    *,
    display_name: str | None = None,
    description: str | None = None,
    status: str | None = None,
    actor: str = "user",
) -> dict:
    proj = materialize_project(vault, project_ref)
    pid = proj["project_id"]
    sets = []
    params: list[Any] = []
    before = {}
    after = {}
    if display_name is not None:
        dn = " ".join(str(display_name).strip().split())
        if not dn:
            raise ContinuityError("项目名称不能为空")
        before["display_name"] = proj["display_name"]
        after["display_name"] = dn[:120]
        sets.append("display_name=?")
        params.append(dn[:120])
    if description is not None:
        desc = str(description).strip()[:1000]
        before["description"] = proj["description"]
        after["description"] = desc
        sets.append("description=?")
        params.append(desc)
    if status is not None:
        st = str(status).strip().lower()
        if st not in PROJECT_STATUSES:
            raise ContinuityError(f"无效项目状态: {status}")
        before["status"] = proj["status"]
        after["status"] = st
        sets.append("status=?")
        params.append(st)
    if not sets:
        return proj
    ts = utc_now_iso()
    sets.append("updated_at=?")
    params.append(ts)
    params.append(pid)
    conn = open_rw(vault)
    try:
        conn.execute(f"UPDATE projects SET {', '.join(sets)} WHERE project_id=?", params)
        _record_link_event(conn, pid, "update_project", "project", pid, before=before, after=after, actor=actor)
        conn.commit()
        row = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
        return _hydrate_project_row(conn, row, _snapshot_cwd_stats(conn))
    finally:
        conn.close()


def archive_project(vault: Path, project_ref: str, *, archived: bool = True, reason: str = "", actor: str = "user") -> dict:
    proj = materialize_project(vault, project_ref)
    pid = proj["project_id"]
    ts = utc_now_iso()
    conn = open_rw(vault)
    try:
        conn.execute(
            "UPDATE projects SET archived=?, status=?, archive_reason=?, updated_at=? WHERE project_id=?",
            (1 if archived else 0, "archived" if archived else "active", str(reason or "").strip()[:300], ts, pid),
        )
        _record_link_event(
            conn, pid, "archive_project" if archived else "restore_project", "project", pid,
            before={"archived": proj["archived"], "status": proj["status"]},
            after={"archived": archived, "reason": str(reason or "").strip()[:300]},
            actor=actor,
        )
        conn.commit()
        row = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
        return _hydrate_project_row(conn, row, _snapshot_cwd_stats(conn))
    finally:
        conn.close()


def create_workstream(
    vault: Path,
    project_ref: str,
    name: str,
    *,
    description: str = "",
    status: str = "active",
    actor: str = "user",
) -> dict:
    proj = materialize_project(vault, project_ref)
    pid = proj["project_id"]
    wn = " ".join(str(name or "").strip().split())
    if not wn:
        raise ContinuityError("工作线名称不能为空")
    st = str(status or "active").strip().lower()
    if st not in WORKSTREAM_STATUSES:
        raise ContinuityError(f"无效工作线状态: {status}")
    ts = utc_now_iso()
    wid = new_id("ws")
    conn = open_rw(vault)
    try:
        dup = conn.execute(
            "SELECT * FROM project_workstreams WHERE project_id=? AND name=?", (pid, wn[:80])
        ).fetchone()
        if dup:
            raise ContinuityError(f"工作线「{wn}」已存在")
        max_ord = conn.execute(
            "SELECT COALESCE(MAX(sort_order), 0) FROM project_workstreams WHERE project_id=?", (pid,)
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO project_workstreams(workstream_id, project_id, name, description, status,"
            " created_at, updated_at, archived, sort_order) VALUES(?,?,?,?,?,?,?,0,?)",
            (wid, pid, wn[:80], str(description or "").strip()[:500], st, ts, ts, int(max_ord) + 1),
        )
        _record_link_event(conn, pid, "create_workstream", "workstream", wid, after={"name": wn[:80], "status": st}, actor=actor)
        conn.commit()
        row = conn.execute("SELECT * FROM project_workstreams WHERE workstream_id=?", (wid,)).fetchone()
        return {**dict(row), "archived": bool(row["archived"])}
    finally:
        conn.close()


def update_workstream(
    vault: Path,
    workstream_id: str,
    *,
    name: str | None = None,
    description: str | None = None,
    status: str | None = None,
    archived: bool | None = None,
    actor: str = "user",
) -> dict:
    conn = open_rw(vault)
    try:
        row = conn.execute("SELECT * FROM project_workstreams WHERE workstream_id=?", (workstream_id,)).fetchone()
        if not row:
            raise ContinuityError(f"未找到工作线: {workstream_id}")
        sets, params = [], []
        before, after = {}, {}
        if name is not None:
            wn = " ".join(str(name).strip().split())
            if not wn:
                raise ContinuityError("工作线名称不能为空")
            sets.append("name=?")
            params.append(wn[:80])
            before["name"], after["name"] = row["name"], wn[:80]
        if description is not None:
            sets.append("description=?")
            params.append(str(description).strip()[:500])
        if status is not None:
            st = str(status).strip().lower()
            if st not in WORKSTREAM_STATUSES:
                raise ContinuityError(f"无效工作线状态: {status}")
            sets.append("status=?")
            params.append(st)
            before["status"], after["status"] = row["status"], st
        if archived is not None:
            sets.append("archived=?")
            params.append(1 if archived else 0)
            before["archived"], after["archived"] = bool(row["archived"]), bool(archived)
        if sets:
            sets.append("updated_at=?")
            params.append(utc_now_iso())
            params.append(workstream_id)
            conn.execute(f"UPDATE project_workstreams SET {', '.join(sets)} WHERE workstream_id=?", params)
            _record_link_event(conn, row["project_id"], "update_workstream", "workstream", workstream_id, before=before, after=after, actor=actor)
            conn.commit()
        updated = conn.execute("SELECT * FROM project_workstreams WHERE workstream_id=?", (workstream_id,)).fetchone()
        return {**dict(updated), "archived": bool(updated["archived"])}
    finally:
        conn.close()


def resolve_workstream_id(conn: sqlite3.Connection, project_id: str, workstream_ref: str | None) -> str:
    raw = str(workstream_ref or "").strip()
    if not raw:
        return ""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "project_workstreams" not in tables:
        raise ContinuityError(f"项目 {project_id} 下未找到工作线「{raw}」")
    row = conn.execute(
        "SELECT workstream_id FROM project_workstreams WHERE project_id=? AND (workstream_id=? OR lower(name)=lower(?))",
        (project_id, raw, raw),
    ).fetchone()
    if not row:
        raise ContinuityError(f"项目 {project_id} 下未找到工作线「{raw}」")
    return str(row["workstream_id"])


def link_project_path(
    vault: Path,
    project_ref: str,
    path: str,
    *,
    workstream_ref: str = "",
    note: str = "",
    basis: str = "manual",
    actor: str = "user",
) -> dict:
    raw_p = str(path or "").strip()
    if not raw_p:
        raise ContinuityError("工作目录路径不能为空")
    np = normalize_path(raw_p)
    proj = materialize_project(vault, project_ref)
    pid = proj["project_id"]
    git_info = inspect_local_git_identity(raw_p)
    ts = utc_now_iso()
    conn = open_rw(vault)
    try:
        ws_id = resolve_workstream_id(conn, pid, workstream_ref) if workstream_ref else ""
        conflict = conn.execute(
            "SELECT source_id, project_id, path FROM project_sources WHERE norm_path=? AND active=1", (np,)
        ).fetchone()
        if conflict:
            if conflict["project_id"] == pid:
                if ws_id:
                    conn.execute(
                        "UPDATE project_sources SET workstream_id=?, updated_at=? WHERE source_id=?",
                        (ws_id, ts, conflict["source_id"]),
                    )
                    conn.commit()
                row = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
                return _hydrate_project_row(conn, row, _snapshot_cwd_stats(conn))
            raise ContinuityError(
                f"目录「{raw_p}」已关联到另一个项目 ({conflict['project_id']})，请先解除原关联或使用合并预览"
            )
        sid = new_id("src")
        conn.execute(
            "INSERT INTO project_sources(source_id, project_id, workstream_id, path, norm_path,"
            " platform_kind, source_kind, git_common_dir, git_repo_key, active, linked_at, updated_at, note, basis)"
            " VALUES(?,?,?,?,?,?,?,?,?,1,?,?,?,?)",
            (
                sid, pid, ws_id, raw_p, np, path_platform_kind(raw_p), "manual",
                git_info.get("git_common_dir", ""), git_info.get("git_repo_key", ""),
                ts, ts, str(note or "").strip()[:300], str(basis or "manual").strip()[:120],
            ),
        )
        if not proj.get("git_repo_key") and git_info.get("git_repo_key"):
            conn.execute(
                "UPDATE projects SET git_repo_key=?, git_remote_sanitized=?, updated_at=? WHERE project_id=?",
                (git_info["git_repo_key"], git_info.get("git_remote_sanitized", ""), ts, pid),
            )
        else:
            conn.execute("UPDATE projects SET updated_at=? WHERE project_id=?", (ts, pid))
        ev_id = _record_link_event(
            conn, pid, "link_path", "source", sid,
            before={}, after={"path": raw_p, "norm_path": np, "workstream_id": ws_id}, actor=actor,
        )
        conn.commit()
        row = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
        res = _hydrate_project_row(conn, row, _snapshot_cwd_stats(conn))
        res["last_event_id"] = ev_id
        return res
    finally:
        conn.close()


def unlink_project_path(
    vault: Path,
    project_ref: str,
    path: str,
    *,
    note: str = "",
    actor: str = "user",
) -> dict:
    """解除目录关联但保留全部原始快照、任务与撤销历史。"""
    proj = resolve_project_scope(vault, project_ref, read_only=True)
    if proj["is_auto"]:
        raise ContinuityError("该目录尚未手动绑定到持久化项目，无需解除关联")
    pid = proj["project_id"]
    np = normalize_path(path)
    ts = utc_now_iso()
    conn = open_rw(vault)
    try:
        src = conn.execute(
            "SELECT * FROM project_sources WHERE project_id=? AND norm_path=? AND active=1", (pid, np)
        ).fetchone()
        if not src:
            raise ContinuityError(f"项目「{proj['display_name']}」下未找到活跃目录: {path}")
        conn.execute(
            "UPDATE project_sources SET active=0, unlinked_at=?, updated_at=?, note=CASE WHEN ?!='' THEN ? ELSE note END"
            " WHERE source_id=?",
            (ts, ts, note, str(note or "").strip()[:300], src["source_id"]),
        )
        ev_id = _record_link_event(
            conn, pid, "unlink_path", "source", src["source_id"],
            before={"path": src["path"], "norm_path": src["norm_path"], "workstream_id": src["workstream_id"], "active": 1},
            after={"active": 0},
            actor=actor,
        )
        conn.execute("UPDATE projects SET updated_at=? WHERE project_id=?", (ts, pid))
        conn.commit()
        row = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
        res = _hydrate_project_row(conn, row, _snapshot_cwd_stats(conn))
        res["last_event_id"] = ev_id
        return res
    finally:
        conn.close()


def relocate_project_path(
    vault: Path,
    project_ref: str,
    old_path: str,
    new_path: str,
    *,
    note: str = "",
    actor: str = "user",
) -> dict:
    """重新定位项目工作目录，保留项目 ID、工作线与任务历史。"""
    proj = materialize_project(vault, project_ref)
    pid = proj["project_id"]
    old_np = normalize_path(old_path)
    new_raw = str(new_path or "").strip()
    new_np = normalize_path(new_raw)
    if not new_np:
        raise ContinuityError("新目录路径不能为空")
    git_info = inspect_local_git_identity(new_raw)
    ts = utc_now_iso()
    conn = open_rw(vault)
    try:
        src = conn.execute(
            "SELECT * FROM project_sources WHERE project_id=? AND norm_path=? AND active=1", (pid, old_np)
        ).fetchone()
        if not src:
            raise ContinuityError(f"未找到待重定位的原目录: {old_path}")
        conflict = conn.execute(
            "SELECT project_id FROM project_sources WHERE norm_path=? AND active=1 AND source_id!=?",
            (new_np, src["source_id"]),
        ).fetchone()
        if conflict:
            raise ContinuityError(f"新目录「{new_raw}」已关联到项目 {conflict['project_id']}")
        conn.execute(
            "UPDATE project_sources SET path=?, norm_path=?, platform_kind=?, git_common_dir=?,"
            " git_repo_key=?, updated_at=?, note=CASE WHEN ?!='' THEN ? ELSE note END WHERE source_id=?",
            (
                new_raw, new_np, path_platform_kind(new_raw),
                git_info.get("git_common_dir", ""), git_info.get("git_repo_key", ""),
                ts, note, str(note or "").strip()[:300], src["source_id"],
            ),
        )
        ev_id = _record_link_event(
            conn, pid, "relocate_path", "source", src["source_id"],
            before={"path": src["path"], "norm_path": src["norm_path"]},
            after={"path": new_raw, "norm_path": new_np},
            actor=actor,
        )
        conn.execute("UPDATE projects SET updated_at=? WHERE project_id=?", (ts, pid))
        conn.commit()
        row = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
        res = _hydrate_project_row(conn, row, _snapshot_cwd_stats(conn))
        res["last_event_id"] = ev_id
        return res
    finally:
        conn.close()


def add_project_alias(vault: Path, project_ref: str, alias: str, *, confirmed: bool = True, actor: str = "user") -> dict:
    al = " ".join(str(alias or "").strip().split())
    if not al:
        raise ContinuityError("别名不能为空")
    proj = materialize_project(vault, project_ref)
    pid = proj["project_id"]
    na = normalize_alias(al)
    ts = utc_now_iso()
    conn = open_rw(vault)
    try:
        dup = conn.execute(
            "SELECT alias_id FROM project_aliases WHERE project_id=? AND norm_alias=? AND active=1", (pid, na)
        ).fetchone()
        if dup:
            row = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
            return _hydrate_project_row(conn, row, _snapshot_cwd_stats(conn))
        aid = new_id("ali")
        conn.execute(
            "INSERT INTO project_aliases(alias_id, project_id, alias, norm_alias, confirmed, active, created_at)"
            " VALUES(?,?,?,?,?,1,?)",
            (aid, pid, al[:80], na, 1 if confirmed else 0, ts),
        )
        _record_link_event(conn, pid, "add_alias", "alias", aid, after={"alias": al[:80], "confirmed": bool(confirmed)}, actor=actor)
        conn.commit()
        row = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
        return _hydrate_project_row(conn, row, _snapshot_cwd_stats(conn))
    finally:
        conn.close()


def remove_project_alias(vault: Path, project_ref: str, alias_id: str, *, actor: str = "user") -> dict:
    proj = resolve_project_scope(vault, project_ref, read_only=True)
    if proj["is_auto"]:
        raise ContinuityError("未找到该项目的别名记录")
    pid = proj["project_id"]
    conn = open_rw(vault)
    try:
        row = conn.execute(
            "SELECT * FROM project_aliases WHERE project_id=? AND alias_id=? AND active=1", (pid, alias_id)
        ).fetchone()
        if not row:
            raise ContinuityError(f"未找到活跃别名: {alias_id}")
        conn.execute("UPDATE project_aliases SET active=0 WHERE alias_id=?", (alias_id,))
        _record_link_event(conn, pid, "remove_alias", "alias", alias_id, before={"alias": row["alias"], "active": 1}, after={"active": 0}, actor=actor)
        conn.commit()
        prow = conn.execute("SELECT * FROM projects WHERE project_id=?", (pid,)).fetchone()
        return _hydrate_project_row(conn, prow, _snapshot_cwd_stats(conn))
    finally:
        conn.close()


def suggest_worktree_links(vault: Path) -> list[dict]:
    """基于本地只读 Git common-dir 提出 Worktree 关联建议；绝不自动合并，绝不凭仓库名相似归并。"""
    projects = list_projects(vault, include_archived=False, include_auto=True, read_only=True)
    groups: dict[str, list[dict]] = {}
    for p in projects:
        seen_for_proj = False
        for s in p["sources"]:
            raw_p = s["path"]
            cdir = s.get("git_common_dir") or ""
            remote = ""
            if not cdir and Path(raw_p).is_dir():
                info = inspect_local_git_identity(raw_p)
                cdir = info.get("git_common_dir", "")
                remote = info.get("git_remote_sanitized", "")
            if cdir:
                groups.setdefault(cdir, [])
                if not seen_for_proj:
                    groups[cdir].append({
                        "project_id": p["project_id"],
                        "display_name": p["display_name"],
                        "path": raw_p,
                        "is_auto": p["is_auto"],
                        "git_remote_sanitized": remote or p.get("git_remote_sanitized", ""),
                    })
                    seen_for_proj = True
    suggestions = []
    for cdir, members in groups.items():
        if len(members) < 2:
            continue
        suggestions.append({
            "basis": "同一本地 Git common-dir（真实 Worktree 共享，仅作建议，不会自动合并）",
            "git_common_dir": cdir,
            "git_remote_sanitized": next((m["git_remote_sanitized"] for m in members if m.get("git_remote_sanitized")), ""),
            "projects": members,
        })
    return suggestions


def preview_project_merge(vault: Path, source_ref: str, target_ref: str) -> dict:
    """预览合并两个项目的影响范围 (dry-run)，提示权限边界变化。"""
    src = resolve_project_scope(vault, source_ref, read_only=True)
    dst = resolve_project_scope(vault, target_ref, read_only=True)
    if src["project_id"] == dst["project_id"]:
        raise ContinuityError("源项目与目标项目不能相同")
    conn = open_ro(vault)
    task_n = 0
    prog_n = 0
    if conn is not None:
        try:
            if has_continuity_tables(conn):
                task_n = int(conn.execute("SELECT COUNT(*) FROM tasks WHERE project_id=? AND archived=0", (src["project_id"],)).fetchone()[0])
                prog_n = int(conn.execute("SELECT COUNT(*) FROM progress_items WHERE project_id=? AND active=1", (src["project_id"],)).fetchone()[0])
        finally:
            conn.close()
    return {
        "source": {"project_id": src["project_id"], "display_name": src["display_name"], "is_auto": src["is_auto"]},
        "target": {"project_id": dst["project_id"], "display_name": dst["display_name"], "is_auto": dst["is_auto"]},
        "impact": {
            "paths_to_move": [s["path"] for s in src["sources"]],
            "aliases_to_move": [a["alias"] for a in src["aliases"]],
            "workstreams_to_move": [w["name"] for w in src["workstreams"]],
            "sessions_affected": src["session_count"],
            "tasks_to_move": task_n,
            "progress_items_to_move": prog_n,
        },
        "warnings": [
            "合并不会删除任何原始会话快照，历史来源路径仍保留。",
            "合并不会自动扩大 MCP 的允许项目清单；如需通过 MCP 访问新项目请单独检查权限设置。",
            "建议先确认两个目录确实属于同一产品，同名仓库或 fork 请勿合并。",
        ],
    }


def merge_projects(vault: Path, source_ref: str, target_ref: str, *, actor: str = "user") -> dict:
    """显式将源项目的目录、工作线、别名、任务和进度项归并到目标项目，并留存可撤销记录。"""
    src = materialize_project(vault, source_ref)
    dst = materialize_project(vault, target_ref)
    sid, tid = src["project_id"], dst["project_id"]
    if sid == tid:
        raise ContinuityError("源项目与目标项目不能相同")
    ts = utc_now_iso()
    conn = open_rw(vault)
    try:
        conn.execute("BEGIN")
        try:
            moved_sources = [r["source_id"] for r in conn.execute("SELECT source_id FROM project_sources WHERE project_id=? AND active=1", (sid,)).fetchall()]
            moved_aliases = [r["alias_id"] for r in conn.execute("SELECT alias_id FROM project_aliases WHERE project_id=? AND active=1", (sid,)).fetchall()]
            moved_ws = [r["workstream_id"] for r in conn.execute("SELECT workstream_id FROM project_workstreams WHERE project_id=?", (sid,)).fetchall()]
            moved_tasks = [r["task_id"] for r in conn.execute("SELECT task_id FROM tasks WHERE project_id=?", (sid,)).fetchall()]
            moved_items = [r["item_id"] for r in conn.execute("SELECT item_id FROM progress_items WHERE project_id=?", (sid,)).fetchall()]

            conn.execute("UPDATE project_sources SET project_id=?, updated_at=? WHERE project_id=? AND active=1", (tid, ts, sid))
            conn.execute("UPDATE project_aliases SET project_id=? WHERE project_id=? AND active=1", (tid, sid))
            # 处理同名工作线冲突: 先截断再循环去重，避免超长截断后碰撞 UNIQUE(project_id, name)
            dst_ws_names = {r["name"] for r in conn.execute("SELECT name FROM project_workstreams WHERE project_id=?", (tid,)).fetchall()}
            for r in conn.execute("SELECT workstream_id, name FROM project_workstreams WHERE project_id=?", (sid,)).fetchall():
                base_name = r["name"][:80]
                if base_name not in dst_ws_names:
                    final_name = base_name
                else:
                    suffix = f" ({src['display_name']})"
                    cand = (r["name"][:max(1, 80 - len(suffix))] + suffix)[:80]
                    idx_n = 2
                    while cand in dst_ws_names:
                        tag = f" #{idx_n}"
                        cand = (r["name"][:max(1, 80 - len(suffix) - len(tag))] + suffix + tag)[:80]
                        idx_n += 1
                    final_name = cand
                conn.execute("UPDATE project_workstreams SET project_id=?, name=?, updated_at=? WHERE workstream_id=?", (tid, final_name, ts, r["workstream_id"]))
                dst_ws_names.add(final_name)
            conn.execute("UPDATE tasks SET project_id=?, updated_at=? WHERE project_id=?", (tid, ts, sid))
            conn.execute("UPDATE task_events SET project_id=? WHERE project_id=?", (tid, sid))
            conn.execute("UPDATE progress_items SET project_id=?, updated_at=? WHERE project_id=?", (tid, ts, sid))
            conn.execute("UPDATE progress_events SET project_id=? WHERE project_id=?", (tid, sid))
            existing_tables = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "autotrack_corrections" in existing_tables:
                # 先停用源项目中与目标项目同 (scope_kind, scope_key) 冲突的活跃纠偏，防止唯一索引碰撞
                conn.execute(
                    "UPDATE autotrack_corrections SET active=0, updated_at=?"
                    " WHERE project_id=? AND active=1 AND EXISTS ("
                    "   SELECT 1 FROM autotrack_corrections d"
                    "   WHERE d.project_id=? AND d.active=1"
                    "     AND d.scope_kind=autotrack_corrections.scope_kind"
                    "     AND d.scope_key=autotrack_corrections.scope_key"
                    " )",
                    (ts, sid, tid),
                )
                conn.execute("UPDATE autotrack_corrections SET project_id=?, updated_at=? WHERE project_id=?", (tid, ts, sid))
            for tbl in (
                "work_events",
                "autotrack_task_reports",
                "autotrack_queue",
                "autotrack_undo_log",
            ):
                if tbl in existing_tables:
                    conn.execute(f"UPDATE {tbl} SET project_id=? WHERE project_id=?", (tid, sid))
            conn.execute("UPDATE projects SET archived=1, status='archived', archive_reason=?, updated_at=? WHERE project_id=?", (f"merged_into:{tid}", ts, sid))
            conn.execute("UPDATE projects SET updated_at=? WHERE project_id=?", (ts, tid))
            ev_id = _record_link_event(
                conn, tid, "merge_project", "project", sid,
                before={"source_project_id": sid, "source_ids": moved_sources, "alias_ids": moved_aliases,
                        "workstream_ids": moved_ws, "task_ids": moved_tasks, "item_ids": moved_items},
                after={"target_project_id": tid},
                actor=actor,
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        row = conn.execute("SELECT * FROM projects WHERE project_id=?", (tid,)).fetchone()
        res = _hydrate_project_row(conn, row, _snapshot_cwd_stats(conn))
        res["merge_event_id"] = ev_id
        return res
    finally:
        conn.close()


def list_link_history(vault: Path, project_ref: str | None = None, *, limit: int = 30) -> list[dict]:
    conn = open_ro(vault)
    if conn is None:
        return []
    try:
        if not has_continuity_tables(conn):
            return []
        if project_ref:
            proj = resolve_project_scope(vault, project_ref, read_only=True)
            rows = conn.execute(
                "SELECT * FROM project_link_history WHERE project_id=? ORDER BY event_id DESC LIMIT ?",
                (proj["project_id"], max(1, min(int(limit), 200))),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM project_link_history ORDER BY event_id DESC LIMIT ?",
                (max(1, min(int(limit), 200)),),
            ).fetchall()
        return [
            {
                "event_id": r["event_id"],
                "project_id": r["project_id"],
                "action": r["action"],
                "target_kind": r["target_kind"],
                "target_id": r["target_id"],
                "before": json_loads(r["before_json"], {}),
                "after": json_loads(r["after_json"], {}),
                "actor": r["actor"],
                "undone": bool(r["undone"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    finally:
        conn.close()


def undo_link_event(vault: Path, event_id: int, *, actor: str = "user") -> dict:
    """撤销目录绑定/解除/重定位/别名或项目合并操作。"""
    ts = utc_now_iso()
    conn = open_rw(vault)
    try:
        ev = conn.execute("SELECT * FROM project_link_history WHERE event_id=?", (int(event_id),)).fetchone()
        if not ev:
            raise ContinuityError(f"未找到关联历史事件 #{event_id}")
        if ev["undone"]:
            raise ContinuityError(f"事件 #{event_id} 已被撤销")
        action = ev["action"]
        before = json_loads(ev["before_json"], {})
        tid = ev["target_id"]
        conn.execute("BEGIN")
        try:
            if action == "link_path":
                conn.execute("UPDATE project_sources SET active=0, unlinked_at=?, updated_at=? WHERE source_id=?", (ts, ts, tid))
            elif action == "unlink_path":
                np = before.get("norm_path") or ""
                if np:
                    clash = conn.execute(
                        "SELECT project_id FROM project_sources WHERE norm_path=? AND active=1 AND source_id!=?", (np, tid)
                    ).fetchone()
                    if clash:
                        raise ContinuityError(f"无法撤销解除关联：路径当前已被项目 {clash['project_id']} 绑定")
                conn.execute("UPDATE project_sources SET active=1, unlinked_at='', updated_at=? WHERE source_id=?", (ts, tid))
            elif action == "relocate_path":
                old_p = before.get("path", "")
                old_np = before.get("norm_path", "")
                if not old_np:
                    raise ContinuityError("缺少原路径记录，无法撤销")
                clash = conn.execute(
                    "SELECT project_id FROM project_sources WHERE norm_path=? AND active=1 AND source_id!=?", (old_np, tid)
                ).fetchone()
                if clash:
                    raise ContinuityError(f"无法撤销重定位：原路径当前已被项目 {clash['project_id']} 占用")
                conn.execute(
                    "UPDATE project_sources SET path=?, norm_path=?, platform_kind=?, updated_at=? WHERE source_id=?",
                    (old_p, old_np, path_platform_kind(old_p), ts, tid),
                )
            elif action == "add_alias":
                conn.execute("UPDATE project_aliases SET active=0 WHERE alias_id=?", (tid,))
            elif action == "remove_alias":
                conn.execute("UPDATE project_aliases SET active=1 WHERE alias_id=?", (tid,))
            elif action == "merge_project":
                src_pid = before.get("source_project_id", tid)
                for sid in before.get("source_ids", []):
                    conn.execute("UPDATE project_sources SET project_id=?, updated_at=? WHERE source_id=?", (src_pid, ts, sid))
                for aid in before.get("alias_ids", []):
                    conn.execute("UPDATE project_aliases SET project_id=? WHERE alias_id=?", (src_pid, aid))
                for wid in before.get("workstream_ids", []):
                    conn.execute("UPDATE project_workstreams SET project_id=?, updated_at=? WHERE workstream_id=?", (src_pid, ts, wid))
                for task_id in before.get("task_ids", []):
                    conn.execute("UPDATE tasks SET project_id=?, updated_at=? WHERE task_id=?", (src_pid, ts, task_id))
                    conn.execute("UPDATE task_events SET project_id=? WHERE task_id=?", (src_pid, task_id))
                for item_id in before.get("item_ids", []):
                    conn.execute("UPDATE progress_items SET project_id=?, updated_at=? WHERE item_id=?", (src_pid, ts, item_id))
                    conn.execute("UPDATE progress_events SET project_id=? WHERE item_id=?", (src_pid, item_id))
                conn.execute(
                    "UPDATE projects SET archived=0, status='active', archive_reason='', updated_at=? WHERE project_id=?",
                    (ts, src_pid),
                )
            else:
                raise ContinuityError(f"暂不支持撤销操作类型: {action}")
            conn.execute("UPDATE project_link_history SET undone=1 WHERE event_id=?", (int(event_id),))
            _record_link_event(
                conn, ev["project_id"], f"undo:{action}", ev["target_kind"], tid,
                before=json_loads(ev["after_json"], {}), after=before, actor=actor,
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return {"ok": True, "undone_event_id": int(event_id), "action": action}
    finally:
        conn.close()


def project_norm_paths(proj: dict) -> list[str]:
    return [s["norm_path"] for s in proj.get("sources") or [] if s.get("norm_path")]
