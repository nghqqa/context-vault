"""跨 AI 共享待办系统 (幂等写入 / revision 乐观锁 / 用户确认保护 / 状态事件历史)。"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from cv_continuity_db import (
    ContinuityError,
    RevisionConflictError,
    UserConfirmedProtectedError,
    has_continuity_tables,
    json_dumps,
    json_loads,
    new_id,
    normalize_text_key,
    open_ro,
    open_rw,
    utc_now_iso,
)
from cv_project_hub import materialize_project, resolve_project_scope, resolve_workstream_id

TASK_STATUSES = ("todo", "in_progress", "blocked", "paused", "done", "cancelled")
TASK_PRIORITIES = ("low", "normal", "high", "critical")
VERIFICATION_STATUSES = ("unverified", "partial", "verified", "failed")
ACCEPTANCE_STATUSES = ("pending", "accepted", "rejected")

_TASK_STATUS_LABELS = {
    "todo": "待处理",
    "in_progress": "进行中",
    "blocked": "已阻塞",
    "paused": "已暂停",
    "done": "已完成",
    "cancelled": "已取消",
}


def _row_to_task(row: sqlite3.Row, ws_names: dict[str, str] | None = None) -> dict:
    wid = row["workstream_id"] or ""
    return {
        "task_id": row["task_id"],
        "project_id": row["project_id"],
        "workstream_id": wid,
        "workstream_name": (ws_names or {}).get(wid, ""),
        "title": row["title"],
        "description": row["description"],
        "status": row["status"],
        "status_label": _TASK_STATUS_LABELS.get(row["status"], row["status"]),
        "priority": row["priority"],
        "blocked_reason": row["blocked_reason"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "completed_at": row["completed_at"],
        "source_agent": row["source_agent"],
        "source_snapshot": row["source_snapshot"],
        "source_block": row["source_block"],
        "source_kind": row["source_kind"],
        "evidence_refs": json_loads(row["evidence_refs_json"], []),
        "idempotency_key": row["idempotency_key"],
        "revision": int(row["revision"]),
        "user_confirmed": bool(row["user_confirmed"]),
        "verification_status": row["verification_status"],
        "acceptance_status": row["acceptance_status"],
        "archived": bool(row["archived"]),
    }


def _ws_name_map(conn: sqlite3.Connection, project_id: str) -> dict[str, str]:
    try:
        return {
            r["workstream_id"]: r["name"]
            for r in conn.execute(
                "SELECT workstream_id, name FROM project_workstreams WHERE project_id=?", (project_id,)
            ).fetchall()
        }
    except sqlite3.OperationalError:
        return {}


def _record_task_event(
    conn: sqlite3.Connection,
    task_id: str,
    project_id: str,
    action: str,
    *,
    actor: str,
    source_agent: str = "",
    source_snapshot: str = "",
    source_block: int | None = None,
    before: dict | None = None,
    after: dict | None = None,
    note: str = "",
    rev_before: int | None = None,
    rev_after: int | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO task_events(task_id, project_id, action, actor, source_agent, source_snapshot,"
        " source_block, before_json, after_json, note, revision_before, revision_after, created_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            task_id,
            project_id,
            action,
            actor,
            source_agent or actor,
            source_snapshot or "",
            source_block,
            json_dumps(before or {}),
            json_dumps(after or {}),
            str(note or "").strip()[:500],
            rev_before,
            rev_after,
            utc_now_iso(),
        ),
    )
    return int(cur.lastrowid)


def _norm_evidence_refs(refs: list | None) -> list[dict]:
    out = []
    for r in refs or []:
        if not isinstance(r, dict):
            continue
        sid = str(r.get("snapshot_id") or "").strip()
        blk = r.get("block")
        if blk is not None and not isinstance(blk, bool):
            try:
                blk = int(blk)
            except (TypeError, ValueError):
                blk = None
        else:
            blk = None
        note = str(r.get("note") or "").strip()[:200]
        if sid or note:
            out.append({"snapshot_id": sid, "block": blk, "note": note})
    return out[:30]


def _create_task_in_conn(
    conn: sqlite3.Connection,
    pid: str,
    title: str,
    *,
    workstream_ref: str = "",
    description: str = "",
    status: str = "todo",
    priority: str = "normal",
    blocked_reason: str = "",
    source_agent: str = "user",
    source_snapshot: str = "",
    source_block: int | None = None,
    source_kind: str = "manual",
    evidence_refs: list[dict] | None = None,
    idempotency_key: str = "",
    user_confirmed: bool = False,
    verification_status: str = "unverified",
    acceptance_status: str = "pending",
    actor: str = "user",
    ts: str = "",
) -> dict:
    """在调用方已有 SQLite 连接与事务内创建任务 (供单事务跨表操作复用)。"""
    clean_title = " ".join(str(title or "").strip().split())
    if not clean_title:
        raise ContinuityError("任务标题不能为空")
    if len(clean_title) > 200:
        raise ContinuityError("任务标题不能超过 200 个字符")
    st = str(status or "todo").strip().lower()
    if st not in TASK_STATUSES:
        raise ContinuityError(f"无效任务状态: {status}")
    pr = str(priority or "normal").strip().lower()
    if pr not in TASK_PRIORITIES:
        raise ContinuityError(f"无效优先级: {priority}")
    ver_st = str(verification_status or "unverified").strip().lower()
    if ver_st not in VERIFICATION_STATUSES:
        raise ContinuityError(f"无效验证状态: {verification_status}")
    acc_st = str(acceptance_status or "pending").strip().lower()
    if acc_st not in ACCEPTANCE_STATUSES:
        raise ContinuityError(f"无效验收状态: {acceptance_status}")

    is_user = (str(actor or "").strip().lower() == "user")
    if not is_user:
        if bool(user_confirmed):
            raise UserConfirmedProtectedError("Agent 无权直接将任务标记为用户已确认")
        if acc_st == "accepted":
            raise UserConfirmedProtectedError("Agent 无权将任务直接标记为用户验收通过")
        if ver_st == "verified":
            ver_st = "unverified"

    if source_block is not None:
        if isinstance(source_block, bool):
            raise ContinuityError("source_block 必须为整数")
        source_block = int(source_block)
        if source_block < 0:
            raise ContinuityError("source_block 不能为负数")

    idem = str(idempotency_key or "").strip()[:120]
    src_ag = str(source_agent or actor or "user").strip()[:60]
    norm_refs = _norm_evidence_refs(evidence_refs)
    if source_snapshot and not any(r["snapshot_id"] == source_snapshot and r["block"] == source_block for r in norm_refs):
        norm_refs.insert(0, {"snapshot_id": str(source_snapshot).strip(), "block": source_block, "note": "创建来源"})
    now_ts = ts or utc_now_iso()
    ws_id = resolve_workstream_id(conn, pid, workstream_ref) if workstream_ref else ""
    ws_names = _ws_name_map(conn, pid)
    if idem:
        dup = conn.execute(
            "SELECT * FROM tasks WHERE project_id=? AND source_agent=? AND idempotency_key=?",
            (pid, src_ag, idem),
        ).fetchone()
        if dup:
            res = _row_to_task(dup, ws_names)
            res["deduplicated"] = True
            return res
    if not is_user and not idem:
        norm_t = normalize_text_key(clean_title)
        open_rows = conn.execute(
            "SELECT * FROM tasks WHERE project_id=? AND workstream_id=? AND archived=0 AND status NOT IN ('done','cancelled')",
            (pid, ws_id),
        ).fetchall()
        for r in open_rows:
            if normalize_text_key(r["title"]) == norm_t and r["source_agent"] == src_ag:
                res = _row_to_task(r, ws_names)
                res["deduplicated"] = True
                return res

    tid = new_id("tsk")
    comp_at = now_ts if st == "done" else ""
    conn.execute(
        "INSERT INTO tasks(task_id, project_id, workstream_id, title, description, status, priority,"
        " blocked_reason, created_at, updated_at, completed_at, source_agent, source_snapshot,"
        " source_block, source_kind, evidence_refs_json, idempotency_key, revision, user_confirmed,"
        " verification_status, acceptance_status, archived)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,0)",
        (
            tid, pid, ws_id, clean_title, str(description or "").strip()[:2000], st, pr,
            str(blocked_reason or "").strip()[:500], now_ts, now_ts, comp_at, src_ag,
            str(source_snapshot or "").strip(), source_block, str(source_kind or ("agent" if not is_user else "manual"))[:40],
            json_dumps(norm_refs), idem, 1 if user_confirmed else 0, ver_st, acc_st,
        ),
    )
    _record_task_event(
        conn, tid, pid, "create",
        actor=actor, source_agent=src_ag, source_snapshot=source_snapshot, source_block=source_block,
        after={"title": clean_title, "status": st, "priority": pr, "workstream_id": ws_id},
        note=str(blocked_reason or "").strip() if st == "blocked" else "",
        rev_before=None, rev_after=1,
    )
    row = conn.execute("SELECT * FROM tasks WHERE task_id=?", (tid,)).fetchone()
    res = _row_to_task(row, ws_names)
    res["deduplicated"] = False
    return res


def create_task(
    vault: Path,
    project_ref: str,
    title: str,
    *,
    workstream_ref: str = "",
    description: str = "",
    status: str = "todo",
    priority: str = "normal",
    blocked_reason: str = "",
    source_agent: str = "user",
    source_snapshot: str = "",
    source_block: int | None = None,
    source_kind: str = "manual",
    evidence_refs: list[dict] | None = None,
    idempotency_key: str = "",
    user_confirmed: bool = False,
    verification_status: str = "unverified",
    acceptance_status: str = "pending",
    actor: str = "user",
) -> dict:
    """创建跨 AI 共享待办；同 Agent + idempotency_key 重试幂等返回原记录，绝不重复建任务。"""
    proj = materialize_project(vault, project_ref)
    pid = proj["project_id"]
    idem = str(idempotency_key or "").strip()[:120]
    src_ag = str(source_agent or actor or "user").strip()[:60]
    conn = open_rw(vault)
    try:
        conn.execute("BEGIN")
        try:
            res = _create_task_in_conn(
                conn, pid, title,
                workstream_ref=workstream_ref, description=description, status=status, priority=priority,
                blocked_reason=blocked_reason, source_agent=src_ag, source_snapshot=source_snapshot,
                source_block=source_block, source_kind=source_kind, evidence_refs=evidence_refs,
                idempotency_key=idem, user_confirmed=user_confirmed,
                verification_status=verification_status, acceptance_status=acceptance_status, actor=actor,
            )
            conn.commit()
            return res
        except sqlite3.IntegrityError:
            conn.rollback()
            if idem:
                dup = conn.execute(
                    "SELECT * FROM tasks WHERE project_id=? AND source_agent=? AND idempotency_key=?",
                    (pid, src_ag, idem),
                ).fetchone()
                if dup:
                    res = _row_to_task(dup, _ws_name_map(conn, pid))
                    res["deduplicated"] = True
                    return res
            raise
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


def get_task(vault: Path, task_id: str, *, read_only: bool = True) -> dict | None:
    conn = open_ro(vault) if read_only else open_rw(vault)
    if conn is None:
        return None
    try:
        if not has_continuity_tables(conn):
            return None
        row = conn.execute("SELECT * FROM tasks WHERE task_id=?", (str(task_id or "").strip(),)).fetchone()
        if not row:
            return None
        return _row_to_task(row, _ws_name_map(conn, row["project_id"]))
    finally:
        conn.close()


def list_tasks(
    vault: Path,
    *,
    project_ref: str | None = None,
    workstream_ref: str | None = None,
    status: str | None = None,
    include_archived: bool = False,
    allowed_project_ids: list[str] | None = None,
    limit: int = 100,
) -> list[dict]:
    conn = open_ro(vault)
    if conn is None:
        return []
    try:
        if not has_continuity_tables(conn):
            return []
        conds = []
        params: list[Any] = []
        pid = None
        if project_ref:
            proj = resolve_project_scope(vault, project_ref, read_only=True)
            pid = proj["project_id"]
            if allowed_project_ids is not None and pid not in allowed_project_ids:
                return []
            conds.append("project_id=?")
            params.append(pid)
        elif allowed_project_ids is not None:
            if not allowed_project_ids:
                return []
            ph = ",".join("?" * len(allowed_project_ids))
            conds.append(f"project_id IN ({ph})")
            params.extend(allowed_project_ids)
        if workstream_ref:
            if not pid:
                raise ContinuityError("按工作线过滤时必须指定项目")
            ws_id = resolve_workstream_id(conn, pid, workstream_ref)
            conds.append("workstream_id=?")
            params.append(ws_id)
        if status:
            st_list = [s.strip().lower() for s in str(status).split(",") if s.strip()]
            for s in st_list:
                if s not in TASK_STATUSES:
                    raise ContinuityError(f"无效任务状态过滤: {s}")
            ph = ",".join("?" * len(st_list))
            conds.append(f"status IN ({ph})")
            params.extend(st_list)
        if not include_archived:
            conds.append("archived=0")
        where = f"WHERE {' AND '.join(conds)}" if conds else ""
        lim = max(1, min(int(limit or 100), 200))
        rows = conn.execute(
            f"SELECT * FROM tasks {where} ORDER BY updated_at DESC, task_id DESC LIMIT ?",
            [*params, lim],
        ).fetchall()
        ws_cache: dict[str, dict[str, str]] = {}
        out = []
        for r in rows:
            p = r["project_id"]
            if p not in ws_cache:
                ws_cache[p] = _ws_name_map(conn, p)
            out.append(_row_to_task(r, ws_cache[p]))
        return out
    finally:
        conn.close()


def _update_task_in_conn(
    conn: sqlite3.Connection,
    task_id: str,
    *,
    expected_revision: int | None = None,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    blocked_reason: str | None = None,
    workstream_ref: str | None = None,
    verification_status: str | None = None,
    acceptance_status: str | None = None,
    user_confirmed: bool | None = None,
    evidence_refs_add: list[dict] | None = None,
    note: str = "",
    actor: str = "user",
    source_agent: str = "",
    source_snapshot: str = "",
    source_block: int | None = None,
    action: str = "update",
    ts: str = "",
) -> dict:
    """在调用方已有 SQLite 事务内更新任务 (强校验乐观锁与用户确认保护)。"""
    tid = str(task_id or "").strip()
    if not tid:
        raise ContinuityError("缺少 task_id")
    is_user = (str(actor or "").strip().lower() == "user")
    now_ts = ts or utc_now_iso()
    row = conn.execute("SELECT * FROM tasks WHERE task_id=?", (tid,)).fetchone()
    if not row:
        raise ContinuityError(f"未找到任务: {tid}")
    cur_rev = int(row["revision"])
    if expected_revision is not None:
        if isinstance(expected_revision, bool):
            raise ContinuityError("expected_revision 必须为整数")
        if int(expected_revision) != cur_rev:
            raise RevisionConflictError(
                f"任务 {tid} 已被更新（当前版本 rev={cur_rev}，提交基准 rev={expected_revision}），请先刷新再修改"
            )

    protected = bool(row["user_confirmed"])
    mutating_core = any(x is not None for x in (title, description, status, priority, blocked_reason, workstream_ref, verification_status, acceptance_status, user_confirmed))
    if not is_user and protected and mutating_core:
        raise UserConfirmedProtectedError(
            f"任务「{row['title']}」已由用户确认，Agent 不能静默覆盖；请补充备注或在需求追踪中提交候选汇报。"
        )
    ver_norm = str(verification_status).strip().lower() if verification_status is not None else None
    acc_norm = str(acceptance_status).strip().lower() if acceptance_status is not None else None
    uc_norm = bool(user_confirmed) if user_confirmed is not None else None
    if not is_user:
        if acc_norm == "accepted" or uc_norm is True:
            raise UserConfirmedProtectedError("Agent 无权伪造用户确认或验收通过")
        if ver_norm == "verified":
            raise UserConfirmedProtectedError("Agent 无权直接标记已验证，请记录候选执行汇报或验证证据")

    sets: list[str] = []
    params: list[Any] = []
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}

    if title is not None:
        ct = " ".join(str(title).strip().split())
        if not ct:
            raise ContinuityError("任务标题不能为空")
        if ct != row["title"]:
            before["title"], after["title"] = row["title"], ct[:200]
            sets.append("title=?")
            params.append(ct[:200])
    if description is not None:
        cd = str(description).strip()[:2000]
        if cd != row["description"]:
            before["description"], after["description"] = row["description"], cd
            sets.append("description=?")
            params.append(cd)
    if status is not None:
        st = str(status).strip().lower()
        if st not in TASK_STATUSES:
            raise ContinuityError(f"无效任务状态: {status}")
        if st != row["status"]:
            before["status"], after["status"] = row["status"], st
            sets.append("status=?")
            params.append(st)
            if st == "done":
                sets.append("completed_at=?")
                params.append(now_ts)
            elif row["status"] in ("done", "cancelled") and st in ("todo", "in_progress", "blocked", "paused"):
                sets.append("completed_at=''")
    if priority is not None:
        pr = str(priority).strip().lower()
        if pr not in TASK_PRIORITIES:
            raise ContinuityError(f"无效优先级: {priority}")
        if pr != row["priority"]:
            before["priority"], after["priority"] = row["priority"], pr
            sets.append("priority=?")
            params.append(pr)
    if blocked_reason is not None:
        br = str(blocked_reason).strip()[:500]
        if br != row["blocked_reason"]:
            before["blocked_reason"], after["blocked_reason"] = row["blocked_reason"], br
            sets.append("blocked_reason=?")
            params.append(br)
    if workstream_ref is not None:
        ws_id = resolve_workstream_id(conn, row["project_id"], workstream_ref) if workstream_ref else ""
        if ws_id != row["workstream_id"]:
            before["workstream_id"], after["workstream_id"] = row["workstream_id"], ws_id
            sets.append("workstream_id=?")
            params.append(ws_id)
    if verification_status is not None:
        vs = str(verification_status).strip().lower()
        if vs not in VERIFICATION_STATUSES:
            raise ContinuityError(f"无效验证状态: {verification_status}")
        if vs != row["verification_status"]:
            before["verification_status"], after["verification_status"] = row["verification_status"], vs
            sets.append("verification_status=?")
            params.append(vs)
    if acceptance_status is not None:
        acs = str(acceptance_status).strip().lower()
        if acs not in ACCEPTANCE_STATUSES:
            raise ContinuityError(f"无效验收状态: {acceptance_status}")
        if acs != row["acceptance_status"]:
            before["acceptance_status"], after["acceptance_status"] = row["acceptance_status"], acs
            sets.append("acceptance_status=?")
            params.append(acs)
    if user_confirmed is not None:
        uc = 1 if user_confirmed else 0
        if uc != int(row["user_confirmed"]):
            before["user_confirmed"], after["user_confirmed"] = bool(row["user_confirmed"]), bool(uc)
            sets.append("user_confirmed=?")
            params.append(uc)
    if evidence_refs_add:
        existing = json_loads(row["evidence_refs_json"], [])
        added = _norm_evidence_refs(evidence_refs_add)
        seen = {(r.get("snapshot_id"), r.get("block"), r.get("note")) for r in existing}
        merged = list(existing)
        for r in added:
            key = (r.get("snapshot_id"), r.get("block"), r.get("note"))
            if key not in seen:
                merged.append(r)
                seen.add(key)
        if len(merged) != len(existing):
            sets.append("evidence_refs_json=?")
            params.append(json_dumps(merged[:40]))
            after["evidence_added"] = len(merged) - len(existing)

    if not sets and not str(note or "").strip():
        res = _row_to_task(row, _ws_name_map(conn, row["project_id"]))
        res["changed"] = False
        return res

    next_rev = cur_rev + 1
    sets.extend(["revision=?", "updated_at=?"])
    params.extend([next_rev, now_ts, tid])
    conn.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE task_id=?", params)
    _record_task_event(
        conn, tid, row["project_id"], action,
        actor=actor, source_agent=source_agent or actor,
        source_snapshot=source_snapshot, source_block=source_block,
        before=before, after=after, note=note,
        rev_before=cur_rev, rev_after=next_rev,
    )
    updated = conn.execute("SELECT * FROM tasks WHERE task_id=?", (tid,)).fetchone()
    res = _row_to_task(updated, _ws_name_map(conn, updated["project_id"]))
    res["changed"] = True
    return res


def update_task(
    vault: Path,
    task_id: str,
    *,
    expected_revision: int | None = None,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    blocked_reason: str | None = None,
    workstream_ref: str | None = None,
    verification_status: str | None = None,
    acceptance_status: str | None = None,
    user_confirmed: bool | None = None,
    evidence_refs_add: list[dict] | None = None,
    note: str = "",
    actor: str = "user",
    source_agent: str = "",
    source_snapshot: str = "",
    source_block: int | None = None,
    action: str = "update",
) -> dict:
    """更新任务状态与详情；强校验乐观锁 revision 与用户确认保护边界。"""
    tid = str(task_id or "").strip()
    if not tid:
        raise ContinuityError("缺少 task_id")
    conn = open_rw(vault)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            res = _update_task_in_conn(
                conn, tid,
                expected_revision=expected_revision, title=title, description=description,
                status=status, priority=priority, blocked_reason=blocked_reason,
                workstream_ref=workstream_ref, verification_status=verification_status,
                acceptance_status=acceptance_status, user_confirmed=user_confirmed,
                evidence_refs_add=evidence_refs_add, note=note, actor=actor,
                source_agent=source_agent, source_snapshot=source_snapshot,
                source_block=source_block, action=action,
            )
            conn.commit()
            return res
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


def get_task_history(vault: Path, task_id: str, *, limit: int = 50) -> list[dict]:
    conn = open_ro(vault)
    if conn is None:
        return []
    try:
        if not has_continuity_tables(conn):
            return []
        rows = conn.execute(
            "SELECT * FROM task_events WHERE task_id=? ORDER BY event_id DESC LIMIT ?",
            (str(task_id or "").strip(), max(1, min(int(limit or 50), 200))),
        ).fetchall()
        return [
            {
                "event_id": r["event_id"],
                "task_id": r["task_id"],
                "project_id": r["project_id"],
                "action": r["action"],
                "actor": r["actor"],
                "source_agent": r["source_agent"],
                "source_snapshot": r["source_snapshot"],
                "source_block": r["source_block"],
                "before": json_loads(r["before_json"], {}),
                "after": json_loads(r["after_json"], {}),
                "note": r["note"],
                "revision_before": r["revision_before"],
                "revision_after": r["revision_after"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    finally:
        conn.close()


def link_task_requirement(vault: Path, task_id: str, item_id: str, *, actor: str = "user") -> dict:
    ts = utc_now_iso()
    conn = open_rw(vault)
    try:
        t = conn.execute("SELECT project_id FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        it = conn.execute("SELECT project_id FROM progress_items WHERE item_id=?", (item_id,)).fetchone()
        if not t:
            raise ContinuityError(f"未找到任务: {task_id}")
        if not it:
            raise ContinuityError(f"未找到需求或进度项: {item_id}")
        if t["project_id"] != it["project_id"]:
            raise ContinuityError("任务与需求不在同一项目中，已拒绝跨项目静默关联")
        conn.execute(
            "INSERT OR IGNORE INTO task_requirement_links(task_id, item_id, created_at, created_by) VALUES(?,?,?,?)",
            (task_id, item_id, ts, actor),
        )
        conn.execute("UPDATE progress_items SET task_id=CASE WHEN task_id='' THEN ? ELSE task_id END WHERE item_id=?", (task_id, item_id))
        conn.commit()
        return {"ok": True, "task_id": task_id, "item_id": item_id}
    finally:
        conn.close()


def create_task_from_evidence(
    vault: Path,
    project_ref: str,
    snapshot_id: str,
    block_idx: int,
    *,
    title: str | None = None,
    workstream_ref: str = "",
    priority: str = "normal",
    actor: str = "user",
) -> dict:
    """从已有快照消息证据创建待办并保留精确来源块号。"""
    from cv_export import load_snapshot, redact_secrets

    env = load_snapshot(vault, snapshot_id)
    blocks = env.get("conversation") if isinstance(env, dict) else None
    if not isinstance(blocks, list) or not (0 <= int(block_idx) < len(blocks)):
        raise ContinuityError(f"快照 {snapshot_id} 中不存在消息块 #{block_idx}")
    b = blocks[int(block_idx)]
    raw_txt = str((b or {}).get("content") or "").strip() if isinstance(b, dict) else ""
    clean_txt = " ".join(redact_secrets(raw_txt)[0].split())
    task_title = (str(title or "").strip() or clean_txt[:80] or f"跟进 {snapshot_id} #{block_idx}")
    return create_task(
        vault,
        project_ref,
        task_title,
        workstream_ref=workstream_ref,
        description=clean_txt[:600],
        priority=priority,
        source_agent=str((env.get("capture") or {}).get("agent") or "evidence"),
        source_snapshot=snapshot_id,
        source_block=int(block_idx),
        source_kind="evidence",
        evidence_refs=[{"snapshot_id": snapshot_id, "block": int(block_idx), "note": "从原始消息创建"}],
        actor=actor,
    )
