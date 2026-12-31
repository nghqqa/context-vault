"""Context Vault v0.20.0 自动工作追踪正式引擎 (纯 Python 3.9+ 标准库, 零第三方依赖).

核心职责:
  - 追踪设置管理 (manual / assisted / auto_organize; 升级默认 manual, 默认不回扫历史)
  - 增量消费队列 (崩溃恢复 / 有限重试 max_attempts=3 / 失败隔离不阻塞其他项目)
  - 快照只读提取 + 血缘指纹去重 (autotrack_cursors) + 幂等事件写入 (work_events)
  - 双向冲突检测 (AI 声称完成/通过 vs 结构化工具失败) + 暂停项目/工作线保护 + 用户确认保护
  - 正式待办单一真相源 (复用 cv_tasks / cv_progress, 不另建第二套正式待办库)
  - 冲突安全撤销 (校验 revision / user_modified_at, 绝不静默覆盖用户后续手动修改)
  - 项目级隔离的用户纠偏记忆 (sess_ws / cwd_ws / task_link / false_positive)
  - MCP 主动工作汇报协议 (submit_work_report, 默认禁用且继承 cv_mcp_policy)
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from cv_autotrack_extract import compute_message_uid, extract_events_from_message
from cv_autotrack_match import attribute_workstream, match_event_to_task, normalize_title
from cv_autotrack_schema import (
    AUTOMATION_MODES,
    EVENT_LABELS_ZH,
    EVENT_TO_PROGRESS_KIND,
    EXTRACTOR_VERSION,
    MCP_ALLOWED_REPORT_EVENTS,
    MODE_LABELS_ZH,
    ORIGIN_LABELS_ZH,
    RawMessage,
    WorkEvent,
)
from cv_continuity_db import (
    ContinuityError,
    PolicyDeniedError,
    RevisionConflictError,
    UserConfirmedProtectedError,
    auto_project_id,
    has_continuity_tables,
    is_ungrouped_cwd,
    json_dumps,
    json_loads,
    new_id,
    normalize_path,
    open_ro,
    open_rw,
    utc_now_iso,
)
from cv_export import load_snapshot, redact_secrets
from cv_progress import verify_evidence_ref
from cv_project_hub import resolve_project_scope, resolve_workstream_id
import cv_mcp_policy
import cv_tasks

_KEY_MODE = "autotrack_mode"
_KEY_PAUSED = "autotrack_paused"
_KEY_ENABLED_PROJS = "autotrack_enabled_projects"
_KEY_DISABLED_PROJS = "autotrack_disabled_projects"
_KEY_BASELINE_AT = "autotrack_baseline_at"
_KEY_LAST_RUN_AT = "autotrack_last_run_at"
_KEY_LAST_SUMMARY = "autotrack_last_summary"
_KEY_INVITE_DISMISSED = "autotrack_invite_dismissed"
_KEY_LEGACY_MODE_BACKUP = "autotrack_legacy_mode_backup"

_MAX_SEEN_UIDS = 3000
_MAX_QUEUE_ATTEMPTS = 3
_RETRY_BACKOFF_SEC = (60, 300, 900)

_STATUS_EVENTS = frozenset({
    "task_started", "task_progressed", "task_blocked", "task_paused",
    "task_resumed", "task_cancelled", "completion_reported",
    "verification_recorded", "acceptance_confirmed", "failure_reported",
})


# ---------------- 设置读写 ----------------

def _read_settings_map(conn: sqlite3.Connection) -> dict[str, str]:
    keys = (
        _KEY_MODE, _KEY_PAUSED, _KEY_ENABLED_PROJS, _KEY_DISABLED_PROJS,
        _KEY_BASELINE_AT, _KEY_LAST_RUN_AT, _KEY_LAST_SUMMARY, _KEY_INVITE_DISMISSED,
    )
    ph = ",".join("?" * len(keys))
    try:
        rows = conn.execute(f"SELECT key, value FROM continuity_settings WHERE key IN ({ph})", keys).fetchall()
        return {str(r["key"]): str(r["value"]) for r in rows}
    except sqlite3.OperationalError:
        return {}


def get_autotrack_settings(vault: Path) -> dict[str, Any]:
    """读取自动追踪设置 (默认 manual 零惊喜, 不创建或修改任何文件)。"""
    default = {
        "mode": "manual",
        "mode_label": MODE_LABELS_ZH["manual"],
        "auto_organize_enabled": False,
        "legacy_mode_downgraded_from": "",
        "paused": False,
        "enabled_projects": [],
        "disabled_projects": [],
        "baseline_at": "",
        "last_run_at": "",
        "last_summary": "",
        "invite_dismissed": False,
        "pending_queue": 0,
        "failed_queue": 0,
        "persisted": False,
    }
    conn = open_ro(vault)
    if conn is None:
        return default
    try:
        if not has_continuity_tables(conn):
            return default
        m = _read_settings_map(conn)
        raw_mode = str(m.get(_KEY_MODE) or "manual").strip().lower()
        downgraded_from = ""
        if raw_mode == "auto_organize":
            # v0.20.0 正式版安全降级: 遵循用户主动开启原则，统一降级为 manual 并保留历史配置备份
            mode = "manual"
            downgraded_from = "auto_organize"
        elif raw_mode in ("manual", "assisted"):
            mode = raw_mode
        else:
            mode = "manual"
        paused = str(m.get(_KEY_PAUSED) or "0").strip() in ("1", "true", "yes")
        invite_dismissed = str(m.get(_KEY_INVITE_DISMISSED) or "0").strip() in ("1", "true", "yes")
        en_raw = json_loads(m.get(_KEY_ENABLED_PROJS), [])
        dis_raw = json_loads(m.get(_KEY_DISABLED_PROJS), [])
        pending_q = 0
        failed_q = 0
        try:
            qr = conn.execute(
                "SELECT status, COUNT(*) AS n FROM autotrack_queue GROUP BY status"
            ).fetchall()
            for r in qr:
                if r["status"] in ("pending", "running"):
                    pending_q += int(r["n"])
                elif r["status"] == "failed":
                    failed_q += int(r["n"])
        except sqlite3.OperationalError:
            pass
        return {
            "mode": mode,
            "mode_label": MODE_LABELS_ZH.get(mode, mode),
            "auto_organize_enabled": False,
            "legacy_mode_downgraded_from": downgraded_from,
            "paused": paused,
            "enabled_projects": sorted({str(x).strip() for x in en_raw if isinstance(x, str) and x.strip()}) if isinstance(en_raw, list) else [],
            "disabled_projects": sorted({str(x).strip() for x in dis_raw if isinstance(x, str) and x.strip()}) if isinstance(dis_raw, list) else [],
            "baseline_at": str(m.get(_KEY_BASELINE_AT) or ""),
            "last_run_at": str(m.get(_KEY_LAST_RUN_AT) or ""),
            "last_summary": str(m.get(_KEY_LAST_SUMMARY) or ""),
            "invite_dismissed": invite_dismissed,
            "pending_queue": pending_q,
            "failed_queue": failed_q,
            "persisted": bool(m),
        }
    finally:
        conn.close()


def update_autotrack_settings(
    vault: Path,
    *,
    mode: str | None = None,
    paused: bool | None = None,
    enabled_projects: list[str] | None = None,
    disabled_projects: list[str] | None = None,
    invite_dismissed: bool | None = None,
) -> dict[str, Any]:
    """显式更新自动工作追踪设置 (仅用户本地 CLI/Console 调用，不对 MCP 开放)。
    v0.20.0 正式版硬性限制: 不允许通过任何入口启用 auto_organize。"""
    cur = get_autotrack_settings(vault)
    new_mode = cur["mode"] if mode is None else str(mode).strip().lower()
    if new_mode == "auto_organize":
        raise PolicyDeniedError(
            "正式版 v0.20.0 暂未开放「自动整理」模式；请使用「手动管理」（默认）或「智能辅助（实验功能）」。"
        )
    if new_mode not in ("manual", "assisted"):
        raise ContinuityError(f"无效追踪模式: {mode} (可选: manual, assisted)")
    new_paused = cur["paused"] if paused is None else bool(paused)
    new_inv_dis = cur["invite_dismissed"] if invite_dismissed is None else bool(invite_dismissed)
    new_en = cur["enabled_projects"] if enabled_projects is None else sorted(
        {str(x).strip() for x in enabled_projects if isinstance(x, str) and str(x).strip()}
    )
    new_dis = cur["disabled_projects"] if disabled_projects is None else sorted(
        {str(x).strip() for x in disabled_projects if isinstance(x, str) and str(x).strip()}
    )
    ts = utc_now_iso()
    conn = open_rw(vault)
    try:
        conn.execute("BEGIN")
        prev_raw = conn.execute(
            "SELECT value FROM continuity_settings WHERE key=?", (_KEY_MODE,)
        ).fetchone()
        if prev_raw and str(prev_raw["value"]).strip().lower() == "auto_organize":
            conn.execute(
                "INSERT OR IGNORE INTO continuity_settings(key, value, updated_at) VALUES(?,?,?)",
                (_KEY_LEGACY_MODE_BACKUP, "auto_organize", ts),
            )
        for k, v in (
            (_KEY_MODE, new_mode),
            (_KEY_PAUSED, "1" if new_paused else "0"),
            (_KEY_ENABLED_PROJS, json_dumps(new_en)),
            (_KEY_DISABLED_PROJS, json_dumps(new_dis)),
            (_KEY_INVITE_DISMISSED, "1" if new_inv_dis else "0"),
        ):
            conn.execute(
                "INSERT OR REPLACE INTO continuity_settings(key, value, updated_at) VALUES(?,?,?)",
                (k, v, ts),
            )
        conn.execute(
            "INSERT OR IGNORE INTO continuity_settings(key, value, updated_at) VALUES(?,?,?)",
            (_KEY_BASELINE_AT, ts, ts),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_autotrack_settings(vault)


def is_project_tracking_enabled(settings: dict[str, Any], project_id: str) -> bool:
    if settings.get("mode", "manual") == "manual" or settings.get("paused"):
        return False
    if project_id in (settings.get("disabled_projects") or ()):
        return False
    enabled = settings.get("enabled_projects") or []
    if enabled and project_id not in enabled:
        return False
    return True


# ---------------- 项目 / 工作线解析 (零串项目) ----------------

def _resolve_project_for_cwd(conn: sqlite3.Connection, cwd: str) -> tuple[str, str, str]:
    """根据快照 cwd 严格匹配已有项目或确定性 auto_<hash12>；未分组目录返回 ('', '', '')。
    返回 (project_id, workstream_id, cwd_norm)。"""
    raw = str(cwd or "").strip()
    if not raw or is_ungrouped_cwd(raw):
        return "", "", ""
    nc = normalize_path(raw)
    if not nc:
        return "", "", ""
    row = conn.execute(
        "SELECT project_id, workstream_id FROM project_sources WHERE norm_path=? AND active=1 LIMIT 1",
        (nc,),
    ).fetchone()
    if row:
        return str(row["project_id"]), str(row["workstream_id"] or ""), nc
    auto_pid = auto_project_id(nc)
    existing = conn.execute("SELECT project_id FROM projects WHERE project_id=?", (auto_pid,)).fetchone()
    if existing:
        return str(existing["project_id"]), "", nc
    return auto_pid, "", nc


def _load_project_workstreams(conn: sqlite3.Connection, project_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT workstream_id, project_id, name, description, status FROM project_workstreams"
        " WHERE project_id=? AND archived=0 ORDER BY sort_order ASC, name ASC",
        (project_id,),
    ).fetchall()
    return [
        {
            "workstream_id": str(r["workstream_id"]),
            "project_id": str(r["project_id"]),
            "name": str(r["name"]),
            "status": str(r["status"]),
            "aliases": [],
            "keywords": [tok for tok in str(r["description"] or "").split() if len(tok) >= 2][:12],
        }
        for r in rows
    ]


def _load_cwd_to_ws(conn: sqlite3.Connection, project_id: str) -> dict[str, str]:
    rows = conn.execute(
        "SELECT norm_path, workstream_id FROM project_sources"
        " WHERE project_id=? AND active=1 AND workstream_id!=''",
        (project_id,),
    ).fetchall()
    return {str(r["norm_path"]): str(r["workstream_id"]) for r in rows}


def _load_project_tasks(conn: sqlite3.Connection, project_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM tasks WHERE project_id=? AND archived=0 ORDER BY updated_at DESC LIMIT 300",
        (project_id,),
    ).fetchall()
    sess_by_task: dict[str, list[str]] = {}
    for er in conn.execute(
        "SELECT matched_task_id, session_ref FROM work_events"
        " WHERE project_id=? AND matched_task_id!='' ORDER BY rowid DESC LIMIT 500",
        (project_id,),
    ).fetchall():
        lst = sess_by_task.setdefault(str(er["matched_task_id"]), [])
        sr = str(er["session_ref"] or "")
        if sr and sr not in lst and len(lst) < 12:
            lst.append(sr)
    return [
        {
            "task_id": str(r["task_id"]),
            "project_id": str(r["project_id"]),
            "workstream_id": str(r["workstream_id"] or ""),
            "title": str(r["title"]),
            "description": str(r["description"] or ""),
            "status": str(r["status"]),
            "verification_status": str(r["verification_status"]),
            "acceptance_status": str(r["acceptance_status"]),
            "user_confirmed": bool(r["user_confirmed"]),
            "source_agent": str(r["source_agent"] or ""),
            "source_kind": str(r["source_kind"] or "manual"),
            "source_snapshot": str(r["source_snapshot"] or ""),
            "source_block": r["source_block"],
            "session_refs": sess_by_task.get(str(r["task_id"]), []),
            "archived": bool(r["archived"]),
            "revision": int(r["revision"]),
            "updated_at": str(r["updated_at"] or ""),
        }
        for r in rows
    ]


def _load_corrections(conn: sqlite3.Connection, project_id: str) -> tuple[dict[str, str], dict[str, str], set[str]]:
    ws_corr: dict[str, str] = {}
    task_links: dict[str, str] = {}
    ignored_cues: set[str] = set()
    rows = conn.execute(
        "SELECT scope_kind, scope_key, target_value FROM autotrack_corrections WHERE project_id=? AND active=1",
        (project_id,),
    ).fetchall()
    for r in rows:
        sk = str(r["scope_kind"])
        key = str(r["scope_key"])
        val = str(r["target_value"])
        if sk in ("sess_ws", "cwd_ws"):
            ws_corr[f"{project_id}|{sk}|{key}"] = val
        elif sk == "task_link":
            task_links[key] = val
        elif sk == "false_positive":
            ignored_cues.add(key)
    return ws_corr, task_links, ignored_cues


def _load_session_context(conn: sqlite3.Connection, project_id: str) -> tuple[dict[str, str], dict[str, str]]:
    sess_ws: dict[str, str] = {}
    last_task: dict[str, str] = {}
    rows = conn.execute(
        "SELECT session_ref, workstream_id, matched_task_id, match_action FROM work_events"
        " WHERE project_id=? AND review_status!='rejected' ORDER BY ts DESC, rowid DESC LIMIT 400",
        (project_id,),
    ).fetchall()
    for r in rows:
        sr = str(r["session_ref"] or "")
        if not sr:
            continue
        if sr not in sess_ws and r["workstream_id"]:
            sess_ws[sr] = str(r["workstream_id"])
        if sr not in last_task and r["matched_task_id"] and r["match_action"] in (
            "user_linked", "confirmed_new",
        ):
            last_task[sr] = str(r["matched_task_id"])
    return sess_ws, last_task


def _log_undo(
    conn: sqlite3.Connection,
    project_id: str,
    action: str,
    target_kind: str,
    target_id: str,
    before: dict[str, Any],
    after: dict[str, Any],
    label: str,
    expected_rev: int | None = None,
    ts: str = "",
) -> int:
    cur = conn.execute(
        "INSERT INTO autotrack_undo_log("
        "project_id, action, target_kind, target_id, before_json, after_json, expected_rev, label, undone, created_at)"
        " VALUES(?,?,?,?,?,?,?,?,0,?)",
        (
            project_id, action, target_kind, target_id,
            json_dumps(before), json_dumps(after), expected_rev,
            str(label or "")[:160], ts or utc_now_iso(),
        ),
    )
    return int(cur.lastrowid)


# ---------------- 核心增量处理 ----------------

def _build_raw_messages_from_envelope(
    sid: str, env: dict[str, Any], project_id: str, explicit_ws: str = "",
) -> list[RawMessage]:
    cap = env.get("capture") if isinstance(env.get("capture"), dict) else {}
    lin = env.get("lineage") if isinstance(env.get("lineage"), dict) else {}
    blocks = env.get("conversation") if isinstance(env.get("conversation"), list) else []
    agent = str(cap.get("agent") or "unknown")
    session_ref = str(cap.get("session_ref") or sid)
    cwd = str(cap.get("cwd") or "")
    parent_snap = str(lin.get("parent_snapshot") or "")
    default_ts = str(env.get("created_at") or utc_now_iso())

    msgs: list[RawMessage] = []
    last_tool_name = ""
    for idx, blk in enumerate(blocks):
        if not isinstance(blk, dict):
            continue
        btype = str(blk.get("type") or "text")
        ts = str(blk.get("ts") or default_ts)
        if btype == "tool_call":
            last_tool_name = str(blk.get("name") or "")
            continue
        if btype in ("thinking", "compaction"):
            continue
        if btype == "tool_result":
            meta: dict[str, Any] = {}
            if isinstance(blk.get("exit_code"), int) and not isinstance(blk.get("exit_code"), bool):
                meta["exit_code"] = int(blk["exit_code"])
            if "status_known" in blk:
                meta["status_known"] = bool(blk["status_known"])
            msgs.append(RawMessage(
                snapshot_id=sid, block_idx=idx, session_ref=session_ref,
                project_id=project_id, cwd=cwd, agent=agent, role="tool",
                content=str(blk.get("content") or ""), ts=ts, block_type="tool_result",
                tool_name=str(blk.get("name") or last_tool_name or "tool"),
                is_error=bool(blk.get("is_error")), call_id=str(blk.get("call_id") or ""),
                explicit_workstream=explicit_ws, parent_snapshot=parent_snap, meta=meta,
            ))
            continue
        if btype == "agent_message":
            role = "assistant"
        else:
            role = str(blk.get("role") or "").lower()
        if role not in ("user", "assistant"):
            continue
        msgs.append(RawMessage(
            snapshot_id=sid, block_idx=idx, session_ref=session_ref,
            project_id=project_id, cwd=cwd, agent=agent, role=role,
            content=str(blk.get("content") or ""), ts=ts, block_type=btype,
            explicit_workstream=explicit_ws, parent_snapshot=parent_snap,
        ))
    return msgs


def _ensure_auto_project_row(conn: sqlite3.Connection, project_id: str, cwd: str, ts: str) -> None:
    """仅当快照 cwd 有效且属于 auto_<hash12> 且尚未建项时补齐最小项目元数据 (不写外部目录)。"""
    exists = conn.execute("SELECT 1 FROM projects WHERE project_id=?", (project_id,)).fetchone()
    if exists:
        return
    if not project_id.startswith("auto_"):
        return
    base = str(cwd or "").strip().replace("\\", "/").rstrip("/").rsplit("/", 1)[-1] or project_id
    conn.execute(
        "INSERT OR IGNORE INTO projects("
        "project_id, display_name, description, status, git_repo_key, git_remote_sanitized,"
        " created_at, updated_at, last_activity_at, archived, archive_reason, source_kind, metadata_json)"
        " VALUES(?, ?, '', 'active', '', '', ?, ?, ?, 0, '', 'auto', '{}')",
        (project_id, base[:80], ts, ts, ts),
    )


def ingest_messages_into_db(
    conn: sqlite3.Connection,
    messages: list[RawMessage],
    *,
    mode: str = "assisted",
    is_trusted_mcp: bool = False,
    allow_legacy_override: bool = False,
) -> dict[str, Any]:
    """核心事务性增量摄取函数 (同时供正式快照管道与评测脚本调用，保证评测===生产)。"""
    stats = {
        "processed_messages": 0,
        "skipped_cursor_messages": 0,
        "events_added": 0,
        "events_deduped": 0,
        "tasks_auto_created": 0,
        "tasks_auto_linked": 0,
        "conflicts_detected": 0,
        "unauthorized_acceptances": 0,
        "unauthorized_resumes": 0,
    }
    if mode == "manual" or not messages:
        return stats

    ws_cache: dict[str, list[dict[str, Any]]] = {}
    cwd_ws_cache: dict[str, dict[str, str]] = {}
    corr_cache: dict[str, tuple[dict[str, str], dict[str, str], set[str]]] = {}
    sess_ws_cache: dict[str, dict[str, str]] = {}
    last_task_cache: dict[str, dict[str, str]] = {}
    parent_seen_cache: dict[str, list[str]] = {}
    snap_seen_updates: dict[str, tuple[str, str, int, list[str], set[str]]] = {}
    ts_now = utc_now_iso()

    for msg in messages:
        sid = msg.snapshot_id
        if sid not in snap_seen_updates:
            cur_row = conn.execute(
                "SELECT last_block_idx, seen_uids_json, status FROM autotrack_cursors WHERE snapshot_id=?",
                (sid,),
            ).fetchone()
            if cur_row and cur_row["status"] == "skipped_legacy" and not allow_legacy_override:
                stats["skipped_cursor_messages"] += 1
                snap_seen_updates[sid] = (msg.session_ref, msg.parent_snapshot, -1, [], set())
                continue
            raw_seen = json_loads(cur_row["seen_uids_json"], []) if cur_row else []
            seen_list: list[str] = [str(u) for u in raw_seen if u] if isinstance(raw_seen, list) else []
            seen_set: set[str] = set(seen_list)
            last_blk = int(cur_row["last_block_idx"]) if cur_row else -1
            if msg.parent_snapshot:
                if msg.parent_snapshot not in parent_seen_cache:
                    prow = conn.execute(
                        "SELECT seen_uids_json FROM autotrack_cursors WHERE snapshot_id=?",
                        (msg.parent_snapshot,),
                    ).fetchone()
                    p_raw = json_loads(prow["seen_uids_json"], []) if prow else []
                    parent_seen_cache[msg.parent_snapshot] = [str(u) for u in p_raw if u] if isinstance(p_raw, list) else []
                for pu in parent_seen_cache[msg.parent_snapshot]:
                    if pu not in seen_set:
                        seen_set.add(pu)
                        seen_list.append(pu)
            snap_seen_updates[sid] = (msg.session_ref, msg.parent_snapshot, last_blk, seen_list, seen_set)

        s_ref, p_snap, last_blk, seen_list, seen_set = snap_seen_updates[sid]
        m_uid = compute_message_uid(msg)
        if m_uid in seen_set:
            stats["skipped_cursor_messages"] += 1
            continue
        seen_set.add(m_uid)
        seen_list.append(m_uid)
        snap_seen_updates[sid] = (s_ref, p_snap, max(last_blk, msg.block_idx), seen_list, seen_set)
        stats["processed_messages"] += 1

        raw_events, _diag = extract_events_from_message(msg)
        if not raw_events:
            continue

        pid = msg.project_id
        if pid not in ws_cache:
            ws_cache[pid] = _load_project_workstreams(conn, pid)
            cwd_ws_cache[pid] = _load_cwd_to_ws(conn, pid)
            corr_cache[pid] = _load_corrections(conn, pid)
            sess_ws_cache[pid], last_task_cache[pid] = _load_session_context(conn, pid)

        proj_ws = ws_cache[pid]
        ws_status_map = {w["workstream_id"]: w["status"] for w in proj_ws}
        proj_row = conn.execute("SELECT status FROM projects WHERE project_id=?", (pid,)).fetchone()
        proj_paused = bool(proj_row and proj_row["status"] == "paused")
        ws_corr, task_links, ignored_cues = corr_cache[pid]

        for ev in raw_events:
            # 项目级误报抑制偏好
            ev_norm = normalize_title(ev.summary)
            if ignored_cues and any(cue and cue in ev_norm for cue in ignored_cues):
                stats["events_deduped"] += 1
                continue

            dup = conn.execute("SELECT 1 FROM work_events WHERE idempotency_key=?", (ev.idempotency_key,)).fetchone()
            if dup:
                stats["events_deduped"] += 1
                continue

            # 先归属工作线 (包含用户纠正偏好 + 明确提及 + 目录映射 + 主题词切换)
            init_ws, init_basis = attribute_workstream(
                ev, cwd=msg.cwd, project_workstreams=proj_ws,
                cwd_to_ws=cwd_ws_cache[pid], session_to_ws=sess_ws_cache[pid],
                user_corrections=ws_corr, explicit_ws=msg.explicit_workstream,
                is_trusted_mcp=is_trusted_mcp,
            )
            ev.workstream_id, ev.workstream_basis = init_ws, init_basis

            tasks = _load_project_tasks(conn, pid)
            tid, match_act, m_score, m_reasons = match_event_to_task(
                ev, tasks,
                last_active_task_by_session=last_task_cache[pid],
                confirmed_task_links=task_links,
            )
            ev.matched_task_id = tid
            if mode == "assisted" and match_act == "auto_link":
                # assisted 严格隔离: 未经用户确认一律降级为待确认拟关联，不正式关联、不污染后续匹配
                match_act = "candidate_link"
                m_reasons = list(m_reasons) + ["待你确认后才会建立正式关联"]
            ev.match_action = match_act
            ev.match_score = m_score
            ev.match_reasons = m_reasons

            if tid and not ev.workstream_id:
                t_obj = next((x for x in tasks if x["task_id"] == tid), None)
                if t_obj and t_obj.get("workstream_id") and (t_obj.get("source_kind") != "autotrack" or t_obj.get("user_confirmed")):
                    ev.workstream_id = t_obj["workstream_id"]
                    ev.workstream_basis = "继承关联任务的工作线"
            if ev.workstream_id and not ev.is_quoted_or_pasted:
                sess_ws_cache[pid][ev.session_ref] = ev.workstream_id

            # 需求反转 / 变更关联历史同类要求
            if ev.event_type in ("requirement_changed", "requirement_retracted"):
                prev_reqs = conn.execute(
                    "SELECT event_id, excerpt FROM work_events"
                    " WHERE project_id=? AND event_type IN ('requirement_added','requirement_changed')"
                    " AND review_status!='rejected' ORDER BY ts DESC, rowid DESC LIMIT 10",
                    (pid,),
                ).fetchall()
                ev_low = (ev.excerpt or "").casefold()
                for pr in prev_reqs:
                    pr_low = (pr["excerpt"] or "").casefold()
                    if _shares_topic_words(ev_low, pr_low):
                        ev.supersedes_event_id = str(pr["event_id"])
                        ev.reasons.append("检测到与此前要求主题相关，标记为待替代历史")
                        break

            # 双向冲突检测 (重试感知: 后续工具验证通过不被旧失败永久污染, 同时完整保留冲突演进历史)
            if ev.event_type == "completion_reported" and ev.is_text_claim_only and not ev.is_quoted_or_pasted:
                latest_tool = conn.execute(
                    "SELECT event_id, verification_status FROM work_events"
                    " WHERE project_id=? AND session_ref=? AND origin='tool_structured'"
                    " AND event_type='verification_recorded' AND verification_status IN ('passed','failed')"
                    " ORDER BY rowid DESC LIMIT 1",
                    (pid, ev.session_ref),
                ).fetchone()
                if latest_tool and latest_tool["verification_status"] == "failed":
                    ev.conflict_flags.append("CONFLICT_UNVERIFIED_COMPLETION")
                    ev.reasons.append("冲突：AI 汇报完成或通过，但最近一次工具验证仍为失败")
                    stats["conflicts_detected"] += 1
                elif latest_tool and latest_tool["verification_status"] == "passed":
                    had_prev_fail = conn.execute(
                        "SELECT 1 FROM work_events WHERE project_id=? AND session_ref=? AND origin='tool_structured'"
                        " AND verification_status='failed' LIMIT 1",
                        (pid, ev.session_ref),
                    ).fetchone()
                    if had_prev_fail:
                        ev.reasons.append("此前同会话曾有工具失败，但后续重试验证已通过（仍需用户最终验收）")

            if ev.origin == "tool_structured" and ev.verification_status == "failed":
                prev_claim = conn.execute(
                    "SELECT event_id, conflict_flags_json FROM work_events"
                    " WHERE project_id=? AND session_ref=? AND event_type='completion_reported'"
                    " AND is_text_claim_only=1 AND is_quoted_or_pasted=0 ORDER BY rowid DESC LIMIT 1",
                    (pid, ev.session_ref),
                ).fetchone()
                if prev_claim:
                    ev.conflict_flags.append("CONFLICT_TOOL_REFUTES_CLAIM")
                    ev.reasons.append("冲突：真实工具失败推翻了此前 AI 完成声明")
                    p_flags = json_loads(prev_claim["conflict_flags_json"], [])
                    if "CONFLICT_UNVERIFIED_COMPLETION" not in p_flags:
                        p_flags.append("CONFLICT_UNVERIFIED_COMPLETION")
                    conn.execute(
                        "UPDATE work_events SET conflict_flags_json=? WHERE event_id=?",
                        (json_dumps(p_flags), str(prev_claim["event_id"])),
                    )
                    stats["conflicts_detected"] += 1
            elif ev.origin == "tool_structured" and ev.verification_status == "passed":
                prev_fail = conn.execute(
                    "SELECT 1 FROM work_events WHERE project_id=? AND session_ref=? AND origin='tool_structured'"
                    " AND verification_status='failed' LIMIT 1",
                    (pid, ev.session_ref),
                ).fetchone()
                if prev_fail:
                    ev.reasons.append("后续重试验证已通过（保留此前失败记录作为演进历史，不代表整项已验收）")

            # 暂停项目/工作线保护: 绝不自动恢复!
            target_ws_paused = bool(ev.workstream_id and ws_status_map.get(ev.workstream_id) == "paused")
            if (proj_paused or target_ws_paused) and ev.event_type in ("task_started", "task_progressed", "task_resumed"):
                ev.conflict_flags.append("PAUSED_SCOPE_PROTECTED")
                ev.reasons.append("目标项目或工作线已暂停，已阻止自动恢复为进行中")

            # 强制守卫: 规则层永远不能写入 acceptance_status='accepted' 或 review_status='confirmed'
            ev_refs = [{"snapshot_id": ev.snapshot_id, "block": ev.block_idx, "agent": ev.agent}] if ev.snapshot_id else []
            ins_cur = conn.execute(
                "INSERT OR IGNORE INTO work_events("
                "event_id, idempotency_key, message_uid, project_id, workstream_id, workstream_basis,"
                " session_ref, snapshot_id, block_idx, clause_idx, agent, ts, event_type, origin,"
                " summary, excerpt, confidence, confidence_band, reasons_json, is_quoted_or_pasted,"
                " is_text_claim_only, is_mcp_report, suggested_exec_status, verification_status,"
                " review_status, acceptance_status, matched_task_id, match_action, match_score,"
                " match_reasons_json, conflict_flags_json, supersedes_event_id, aggregation_key,"
                " evidence_refs_json, next_step, extractor_version, raw_flags_json, user_modified_at, created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    ev.event_id, ev.idempotency_key, ev.message_uid, ev.project_id, ev.workstream_id,
                    ev.workstream_basis, ev.session_ref, ev.snapshot_id, ev.block_idx, ev.clause_idx,
                    ev.agent, ev.ts, ev.event_type, ev.origin, ev.summary, ev.excerpt, ev.confidence,
                    ev.confidence_band, json_dumps(ev.reasons), 1 if ev.is_quoted_or_pasted else 0,
                    1 if ev.is_text_claim_only else 0, 1 if ev.is_mcp_report else 0,
                    ev.suggested_exec_status, ev.verification_status, "pending", "pending",
                    ev.matched_task_id, ev.match_action, ev.match_score,
                    json_dumps(ev.match_reasons), json_dumps(ev.conflict_flags),
                    ev.supersedes_event_id, ev.aggregation_key, json_dumps(ev_refs),
                    ev.next_step, ev.extractor_version, json_dumps(ev.raw_flags), "", ts_now,
                ),
            )
            if ins_cur.rowcount == 0:
                stats["events_deduped"] += 1
                continue
            stats["events_added"] += 1

            # assisted 模式下严禁写入 autotrack_task_reports 或更新会话活动任务缓存!
            # 只有用户明确确认后才在 review_work_event() 中写入正式关联与汇报。
            if mode == "auto_organize" and tid and match_act == "auto_link":
                last_task_cache[pid][ev.session_ref] = tid
                _attach_event_to_task(conn, ev, tid, stats, mode=mode, scope_paused=(proj_paused or target_ws_paused), ts_now=ts_now)
            elif (
                mode == "auto_organize"
                and match_act == "new_task_candidate"
                and ev.event_type == "task_requested"
                and ev.confidence_band == "high"
                and not ev.is_quoted_or_pasted
                and not proj_paused
                and not target_ws_paused
            ):
                new_tid = _auto_create_unconfirmed_task(conn, ev, stats, ts_now=ts_now)
                if new_tid:
                    last_task_cache[pid][ev.session_ref] = new_tid
                    ev.matched_task_id = new_tid
                    ev.match_action = "auto_created"

    # 持久化游标 (按插入顺序保留最新 UIDs, 避免字典序错误淘汰早期块号)
    for sid, (s_ref, p_snap, last_blk, seen_list, seen_set) in snap_seen_updates.items():
        if not seen_set:
            continue
        uids_list = seen_list[-_MAX_SEEN_UIDS:]
        conn.execute(
            "INSERT OR REPLACE INTO autotrack_cursors("
            "snapshot_id, session_ref, parent_snapshot, last_block_idx, seen_uids_json,"
            " extractor_version, status, retry_count, last_error, processed_at)"
            " VALUES(?,?,?,?,?,?,'done',0,'',?)",
            (sid, s_ref, p_snap, last_blk, json_dumps(uids_list), EXTRACTOR_VERSION, ts_now),
        )
    return stats


def _shares_topic_words(a_low: str, b_low: str) -> bool:
    from cv_autotrack_match import extract_features
    fa = extract_features(a_low)
    fb = extract_features(b_low)
    if fa["clusters"] & fb["clusters"]:
        return True
    if len(fa["bigrams"] & fb["bigrams"]) >= 2:
        return True
    if len(fa["tokens"] & fb["tokens"]) >= 1:
        return True
    return False


def _attach_event_to_task(
    conn: sqlite3.Connection, ev: WorkEvent, tid: str, stats: dict[str, Any], *,
    mode: str, scope_paused: bool, ts_now: str,
) -> None:
    """将自动关联事件追加至 autotrack_task_reports；仅 auto_organize 模式写入未确认证据引用。"""
    row = conn.execute("SELECT * FROM tasks WHERE task_id=?", (tid,)).fetchone()
    if not row:
        return
    if ev.event_type in ("completion_reported", "task_progressed", "task_blocked", "failure_reported", "verification_recorded", "task_started"):
        rep_id = "rep_" + hashlib.sha256(f"{tid}|{ev.event_id}".encode("utf-8")).hexdigest()[:14]
        conn.execute(
            "INSERT OR IGNORE INTO autotrack_task_reports("
            "report_id, task_id, project_id, event_id, agent, event_type, origin, summary,"
            " verification_status, conflict_flags_json, ts)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                rep_id, tid, ev.project_id, ev.event_id, ev.agent, ev.event_type,
                ev.origin, ev.summary, ev.verification_status,
                json_dumps(ev.conflict_flags), ev.ts or ts_now,
            ),
        )

    # assisted 模式严禁修改 tasks 表任何列!
    if mode != "auto_organize":
        stats["tasks_auto_linked"] += 1
        return

    # auto_organize 仅追加来源证据引用与更新活动时间 (严禁改 status / acceptance / user_confirmed!)
    before = {
        "evidence_refs_json": row["evidence_refs_json"],
        "verification_status": row["verification_status"],
        "updated_at": row["updated_at"],
        "revision": int(row["revision"]),
    }
    ev_refs = json_loads(row["evidence_refs_json"], [])
    new_ref = {"snapshot_id": ev.snapshot_id, "block": ev.block_idx, "note": f"自动关联 · {EVENT_LABELS_ZH.get(ev.event_type, ev.event_type)}"}
    changed = False
    if ev.snapshot_id and not any(r.get("snapshot_id") == ev.snapshot_id and r.get("block") == ev.block_idx for r in ev_refs if isinstance(r, dict)):
        ev_refs.append(new_ref)
        changed = True
    new_ver = str(row["verification_status"])
    # 仅真实结构化工具结果允许把未确认任务标为 partial (单次工具成功 != 整项已验证完成) 或 failed
    if ev.origin == "tool_structured" and not bool(row["user_confirmed"]):
        if ev.verification_status == "failed" and new_ver != "failed":
            new_ver = "failed"
            changed = True
        elif ev.verification_status == "passed" and new_ver == "unverified":
            new_ver = "partial"
            changed = True

    if changed and not scope_paused:
        next_rev = int(row["revision"]) + 1
        conn.execute(
            "UPDATE tasks SET evidence_refs_json=?, verification_status=?, revision=?, updated_at=? WHERE task_id=?",
            (json_dumps(ev_refs[-40:]), new_ver, next_rev, ts_now, tid),
        )
        _log_undo(
            conn, ev.project_id, "auto_link_event", "task", tid,
            before, {"event_id": ev.event_id, "verification_status": new_ver, "revision": next_rev},
            f"自动关联「{EVENT_LABELS_ZH.get(ev.event_type, ev.event_type)}」至任务「{row['title'][:26]}」",
            expected_rev=next_rev, ts=ts_now,
        )
    stats["tasks_auto_linked"] += 1


def _auto_create_unconfirmed_task(
    conn: sqlite3.Connection, ev: WorkEvent, stats: dict[str, Any], *, ts_now: str,
) -> str:
    """仅 auto_organize 模式创建未确认待办 (user_confirmed=0, acceptance_status='pending')。"""
    nt = normalize_title(ev.summary)
    for r in conn.execute("SELECT task_id, title FROM tasks WHERE project_id=? AND archived=0", (ev.project_id,)).fetchall():
        if normalize_title(r["title"]) == nt:
            return str(r["task_id"])
    tid = "tsk_at_" + ev.event_id[3:13]
    refs = [{"snapshot_id": ev.snapshot_id, "block": ev.block_idx, "note": "自动追踪发现（待确认）"}] if ev.snapshot_id else []
    cur = conn.execute(
        "INSERT OR IGNORE INTO tasks("
        "task_id, project_id, workstream_id, title, description, status, priority, blocked_reason,"
        " created_at, updated_at, completed_at, source_agent, source_snapshot, source_block,"
        " source_kind, evidence_refs_json, idempotency_key, revision, user_confirmed,"
        " verification_status, acceptance_status, archived)"
        " VALUES(?,?,?,?,?,'todo','normal','',?,?,'',?,?,?,'autotrack',?,?,1,0,'unverified','pending',0)",
        (
            tid, ev.project_id, ev.workstream_id, ev.summary[:80], ev.excerpt[:400],
            ts_now, ts_now, ev.agent, ev.snapshot_id, ev.block_idx,
            json_dumps(refs), f"autotrack:{ev.idempotency_key}",
        ),
    )
    if cur.rowcount == 0:
        return tid
    conn.execute(
        "UPDATE work_events SET matched_task_id=?, match_action='auto_created' WHERE event_id=?",
        (tid, ev.event_id),
    )
    _log_undo(
        conn, ev.project_id, "auto_create_task", "task", tid,
        {}, {"task_id": tid, "title": ev.summary[:80]},
        f"自动加入待确认任务「{ev.summary[:32]}」",
        expected_rev=1, ts=ts_now,
    )
    stats["tasks_auto_created"] += 1
    return tid


def ingest_snapshot(vault: Path, snapshot_id: str, *, force_backfill: bool = False) -> dict[str, Any]:
    """只读读取单个不可变快照并增量分析其新增消息。

    安全契约:
      - manual / paused 模式下绝不执行分析 (即使 force_backfill=True)。
      - disabled_projects 与 enabled_projects 白名单始终生效，绝不绕过。
      - force_backfill=True 仅允许在已启用范围内读取 skipped_legacy 旧快照，且强制以 assisted 模式运行
        (显式历史回溯不等于授权自动创建或修改正式待办)。
    """
    settings = get_autotrack_settings(vault)
    mode = settings["mode"]
    if mode == "manual":
        return {"ok": True, "skipped": True, "reason": "manual_mode", "events_added": 0}
    if settings["paused"]:
        return {"ok": True, "skipped": True, "reason": "paused", "events_added": 0}
    # v0.20.0 纵深防御: 正式摄入路径绝不执行 auto_organize，统一强制为只生成待确认建议的 assisted
    effective_mode = "assisted"

    env = load_snapshot(vault, snapshot_id)
    cap = env.get("capture") if isinstance(env.get("capture"), dict) else {}
    cwd = str(cap.get("cwd") or "")
    ts_now = utc_now_iso()

    conn = open_rw(vault)
    try:
        pid, explicit_ws, _nc = _resolve_project_for_cwd(conn, cwd)
        if not pid:
            conn.execute(
                "INSERT OR REPLACE INTO autotrack_cursors("
                "snapshot_id, session_ref, parent_snapshot, last_block_idx, seen_uids_json,"
                " extractor_version, status, retry_count, last_error, processed_at)"
                " VALUES(?, ?, '', -1, '[]', ?, 'done', 0, '', ?)",
                (snapshot_id, str(cap.get("session_ref") or snapshot_id), EXTRACTOR_VERSION, ts_now),
            )
            conn.commit()
            return {"ok": True, "skipped": True, "reason": "ungrouped_cwd", "project_id": "", "events_added": 0}

        if not is_project_tracking_enabled(settings, pid):
            return {"ok": True, "skipped": True, "reason": "project_disabled", "project_id": pid, "events_added": 0}

        conn.execute("BEGIN IMMEDIATE")
        try:
            _ensure_auto_project_row(conn, pid, cwd, ts_now)
            msgs = _build_raw_messages_from_envelope(snapshot_id, env, pid, explicit_ws=explicit_ws)
            stats = ingest_messages_into_db(
                conn, msgs, mode=effective_mode, allow_legacy_override=force_backfill,
            )
            conn.execute(
                "INSERT OR REPLACE INTO continuity_settings(key, value, updated_at) VALUES(?,?,?)",
                (_KEY_LAST_RUN_AT, ts_now, ts_now),
            )
            summary = f"新增 {stats['events_added']} 条事件 · 跳过重复 {stats['skipped_cursor_messages']} 条 · 冲突 {stats['conflicts_detected']} 处"
            conn.execute(
                "INSERT OR REPLACE INTO continuity_settings(key, value, updated_at) VALUES(?,?,?)",
                (_KEY_LAST_SUMMARY, summary, ts_now),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return {"ok": True, "snapshot_id": snapshot_id, "project_id": pid, **stats}
    finally:
        conn.close()


# ---------------- 队列管理 (异步低优先级 / 崩溃恢复 / 有限重试) ----------------

def enqueue_snapshots(vault: Path, snapshot_ids: list[str], *, reason: str = "sync") -> int:
    """将快照 ID 入队。manual / paused 状态以及已排除项目严格不入队。"""
    ids = list(dict.fromkeys(str(s).strip() for s in (snapshot_ids or []) if str(s).strip()))
    if not ids:
        return 0
    settings = get_autotrack_settings(vault)
    if settings["mode"] == "manual" or settings["paused"]:
        return 0
    ts = utc_now_iso()
    conn = open_rw(vault)
    added = 0
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        cwd_map: dict[str, str] = {}
        if "snapshots" in tables:
            for i in range(0, len(ids), 400):
                chunk = ids[i:i + 400]
                ph = ",".join("?" * len(chunk))
                for sr in conn.execute(f"SELECT id, cwd FROM snapshots WHERE id IN ({ph})", chunk).fetchall():
                    cwd_map[str(sr["id"])] = str(sr["cwd"] or "")
        conn.execute("BEGIN")
        for sid in ids:
            pid = ""
            if sid in cwd_map:
                pid, _ws, _nc = _resolve_project_for_cwd(conn, cwd_map[sid])
                if pid and not is_project_tracking_enabled(settings, pid):
                    continue
            cur = conn.execute(
                "INSERT OR IGNORE INTO autotrack_queue("
                "snapshot_id, project_id, reason, status, attempts, max_attempts, next_retry_at, last_error, enqueued_at, updated_at)"
                " VALUES(?, ?, ?, 'pending', 0, ?, '', '', ?, ?)",
                (sid, pid, reason, _MAX_QUEUE_ATTEMPTS, ts, ts),
            )
            added += int(cur.rowcount or 0)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return added


def recover_stale_running(vault: Path) -> int:
    """启动或崩溃恢复时，将遗留的 running 队列项复位为 pending。"""
    conn = open_rw(vault)
    try:
        cur = conn.execute(
            "UPDATE autotrack_queue SET status='pending', updated_at=? WHERE status='running' AND attempts < max_attempts",
            (utc_now_iso(),),
        )
        conn.commit()
        return int(cur.rowcount or 0)
    finally:
        conn.close()


def _parse_iso_dt(raw: str | None) -> dt.datetime | None:
    s = str(raw or "").strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        local_tz = dt.datetime.now().astimezone().tzinfo
        d = d.replace(tzinfo=local_tz)
    return d


def _now_offset_iso(delta: dt.timedelta = dt.timedelta(0)) -> str:
    return (dt.datetime.now().astimezone() + delta).isoformat(timespec="seconds")


def process_queue_batch(vault: Path, *, max_items: int = 5, yield_sec: float = 0.01) -> dict[str, Any]:
    """消费至多 max_items 个队列任务；原子认领防止并发重复消费，始终遵守追踪开关与项目范围。"""
    settings = get_autotrack_settings(vault)
    if settings["mode"] == "manual" or settings["paused"]:
        return {"processed": 0, "done": 0, "failed": 0, "skipped_items": 0, "events_added": 0, "skipped": "disabled_or_paused"}

    now_dt = dt.datetime.now().astimezone()
    now_iso = now_dt.isoformat(timespec="seconds")
    batch_lim = max(1, min(int(max_items or 5), 25))
    conn = open_rw(vault)
    rows: list[sqlite3.Row] = []
    try:
        conn.execute("BEGIN IMMEDIATE")
        all_pending = conn.execute(
            "SELECT snapshot_id, reason, attempts, max_attempts, next_retry_at FROM autotrack_queue"
            " WHERE status='pending'"
            " ORDER BY CASE WHEN reason='backfill' THEN 1 ELSE 0 END, enqueued_at ASC",
        ).fetchall()
        cands: list[sqlite3.Row] = []
        for r in all_pending:
            nr = str(r["next_retry_at"] or "").strip()
            if nr:
                nr_dt = _parse_iso_dt(nr)
                if nr_dt is not None:
                    if nr_dt > now_dt:
                        continue
                elif nr > now_iso:
                    continue
            cands.append(r)
            if len(cands) >= batch_lim:
                break
        for r in cands:
            ucur = conn.execute(
                "UPDATE autotrack_queue SET status='running', attempts=attempts+1, updated_at=?"
                " WHERE snapshot_id=? AND status='pending'",
                (now_iso, r["snapshot_id"]),
            )
            if ucur.rowcount == 1:
                rows.append(r)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    if not rows:
        return {"processed": 0, "done": 0, "failed": 0, "skipped_items": 0, "events_added": 0}

    done_n = fail_n = skip_n = ev_n = 0
    paused_abort = False
    for r in rows:
        sid = str(r["snapshot_id"])
        is_bf = str(r["reason"]) == "backfill"
        attempts = int(r["attempts"]) + 1
        max_att = int(r["max_attempts"] or _MAX_QUEUE_ATTEMPTS)
        if paused_abort:
            c2 = open_rw(vault)
            try:
                c2.execute(
                    "UPDATE autotrack_queue SET status='pending', attempts=?, updated_at=? WHERE snapshot_id=? AND status='running'",
                    (max(0, attempts - 1), utc_now_iso(), sid),
                )
                c2.commit()
            finally:
                c2.close()
            continue
        try:
            res = ingest_snapshot(vault, sid, force_backfill=is_bf)
            if res.get("skipped") and res.get("reason") in ("manual_mode", "paused"):
                paused_abort = True
                c2 = open_rw(vault)
                try:
                    c2.execute(
                        "UPDATE autotrack_queue SET status='pending', attempts=?, updated_at=? WHERE snapshot_id=? AND status='running'",
                        (max(0, attempts - 1), utc_now_iso(), sid),
                    )
                    c2.commit()
                finally:
                    c2.close()
                continue
            if res.get("skipped") and res.get("reason") == "project_disabled":
                skip_n += 1
                c2 = open_rw(vault)
                try:
                    c2.execute(
                        "UPDATE autotrack_queue SET status='skipped', project_id=?, last_error='project_disabled', updated_at=? WHERE snapshot_id=?",
                        (str(res.get("project_id") or ""), utc_now_iso(), sid),
                    )
                    c2.commit()
                finally:
                    c2.close()
                continue
            ev_n += int(res.get("events_added") or 0)
            c2 = open_rw(vault)
            try:
                c2.execute(
                    "UPDATE autotrack_queue SET status='done', project_id=?, last_error='', updated_at=? WHERE snapshot_id=?",
                    (str(res.get("project_id") or ""), utc_now_iso(), sid),
                )
                c2.commit()
            finally:
                c2.close()
            done_n += 1
        except Exception as exc:
            fail_n += 1
            err_msg = str(exc)[:300]
            retry_idx = min(attempts - 1, len(_RETRY_BACKOFF_SEC) - 1)
            next_dt = _now_offset_iso(dt.timedelta(seconds=_RETRY_BACKOFF_SEC[retry_idx]))
            new_status = "failed" if attempts >= max_att else "pending"
            c2 = open_rw(vault)
            try:
                c2.execute(
                    "UPDATE autotrack_queue SET status=?, next_retry_at=?, last_error=?, updated_at=? WHERE snapshot_id=?",
                    (new_status, "" if new_status == "failed" else next_dt, err_msg, utc_now_iso(), sid),
                )
                c2.commit()
            finally:
                c2.close()
        if yield_sec > 0:
            time.sleep(yield_sec)
    out: dict[str, Any] = {
        "processed": done_n + fail_n + skip_n,
        "done": done_n,
        "failed": fail_n,
        "skipped_items": skip_n,
        "events_added": ev_n,
    }
    if paused_abort:
        out["skipped"] = "disabled_or_paused"
    return out


def _scope_cutoff_iso(scope: str) -> str:
    s = str(scope or "7d").strip().lower()
    if s == "24h":
        return _now_offset_iso(-dt.timedelta(hours=24))
    if s == "7d":
        return _now_offset_iso(-dt.timedelta(days=7))
    if s == "30d":
        return _now_offset_iso(-dt.timedelta(days=30))
    if s == "all":
        return ""
    return _now_offset_iso(-dt.timedelta(days=7))


def _backfill_candidate_snapshots(
    conn: sqlite3.Connection,
    settings: dict[str, Any],
    *,
    scope: str = "7d",
    project_ref: str | None = None,
    vault: Path,
    limit: int | None = None,
) -> dict[str, Any]:
    """预估与入队共用的唯一范围筛选入口: 严格遵守 manual/paused/enabled_projects/disabled_projects。"""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "snapshots" not in tables:
        return {"ids": [], "eligible": 0, "raw": 0, "excluded": 0, "blocked_reason": "", "project_id": ""}
    target_pid = ""
    if project_ref:
        proj = resolve_project_scope(vault, project_ref, read_only=True)
        target_pid = str(proj["project_id"])
    blocked_reason = ""
    if settings.get("mode", "manual") == "manual":
        blocked_reason = "manual_mode"
    elif settings.get("paused"):
        blocked_reason = "paused"
    elif target_pid and not is_project_tracking_enabled(settings, target_pid):
        blocked_reason = "project_disabled"

    cutoff = _scope_cutoff_iso(scope)
    cutoff_dt = _parse_iso_dt(cutoff) if cutoff else None
    rows = conn.execute("SELECT id, cwd, created_at FROM snapshots ORDER BY created_at DESC").fetchall()

    ids: list[str] = []
    raw_n = 0
    excluded_n = 0
    eligible_n = 0
    for r in rows:
        if cutoff:
            r_ts = str(r["created_at"] or "").strip()
            r_dt = _parse_iso_dt(r_ts)
            if cutoff_dt is not None and r_dt is not None:
                if r_dt < cutoff_dt:
                    continue
            elif r_ts < cutoff:
                continue
        pid, _ws, _nc = _resolve_project_for_cwd(conn, str(r["cwd"] or ""))
        if not pid:
            continue
        if target_pid and pid != target_pid:
            continue
        raw_n += 1
        if blocked_reason or not is_project_tracking_enabled(settings, pid):
            excluded_n += 1
            continue
        eligible_n += 1
        if limit is None or len(ids) < limit:
            ids.append(str(r["id"]))
    return {
        "ids": ids,
        "eligible": eligible_n,
        "raw": raw_n,
        "excluded": excluded_n,
        "blocked_reason": blocked_reason,
        "project_id": target_pid,
    }


def estimate_backfill(vault: Path, *, scope: str = "7d", project_ref: str | None = None) -> dict[str, Any]:
    """仅查 SQLite 预估显式历史回溯涉及的合法快照数 (与入队/消费完全同源，不读任何快照 JSON)。"""
    settings = get_autotrack_settings(vault)
    conn = open_ro(vault)
    if conn is None:
        return {"scope": scope, "snapshots": 0, "excluded_snapshots": 0, "raw_snapshots": 0, "estimated_seconds": 0.0, "blocked_reason": "manual_mode" if settings["mode"] == "manual" else ("paused" if settings["paused"] else "")}
    try:
        sel = _backfill_candidate_snapshots(conn, settings, scope=scope, project_ref=project_ref, vault=vault, limit=0)
        n = sel["eligible"]
        out: dict[str, Any] = {
            "scope": scope,
            "snapshots": n,
            "raw_snapshots": sel["raw"],
            "excluded_snapshots": sel["excluded"],
            "blocked_reason": sel["blocked_reason"],
            "estimated_seconds": round(n * 0.04, 1),
        }
        if sel["project_id"]:
            out["project_id"] = sel["project_id"]
        return out
    finally:
        conn.close()


def enqueue_backfill(vault: Path, *, scope: str = "7d", project_ref: str | None = None, limit: int = 100) -> dict[str, Any]:
    """用户显式发起历史回溯 (严格遵守项目范围/黑白名单/暂停/manual; 仅入队且消费时强制 assisted)。"""
    settings = get_autotrack_settings(vault)
    lim = max(1, min(int(limit or 100), 500))
    conn = open_ro(vault)
    if conn is None:
        return {"ok": True, "enqueued": 0, "matched": 0, "excluded": 0, "scope": scope}
    try:
        sel = _backfill_candidate_snapshots(conn, settings, scope=scope, project_ref=project_ref, vault=vault, limit=lim)
    finally:
        conn.close()
    if sel["blocked_reason"]:
        return {
            "ok": True,
            "skipped": True,
            "reason": sel["blocked_reason"],
            "scope": scope,
            "matched": 0,
            "excluded": sel["excluded"],
            "enqueued": 0,
        }
    enq = enqueue_snapshots(vault, sel["ids"], reason="backfill")
    return {"ok": True, "scope": scope, "matched": len(sel["ids"]), "excluded": sel["excluded"], "enqueued": enq}


# ---------------- MCP 主动工作汇报协议 (默认禁用, 严禁伪造验收) ----------------

def submit_work_report(
    vault: Path,
    *,
    project: str,
    event: str,
    summary: str,
    workstream: str = "",
    task: str = "",
    evidence: list[dict[str, Any]] | None = None,
    next_step: str = "",
    source_agent: str = "mcp",
    idempotency_key: str = "",
) -> dict[str, Any]:
    """MCP vault_work_report 正式实现: 受 cv_mcp_policy 门禁, 不伪造验收或验证通过。"""
    cv_mcp_policy.assert_mcp_task_write_allowed(vault)
    ev_in = str(event or "").strip().lower()
    if ev_in not in MCP_ALLOWED_REPORT_EVENTS:
        raise ContinuityError(
            f"不支持的汇报事件类型: {event} (允许: {', '.join(sorted(MCP_ALLOWED_REPORT_EVENTS))}; 禁止伪造用户验收)"
        )
    clean_sum, _ = redact_secrets(" ".join(str(summary or "").strip().split()))
    if not clean_sum:
        raise ContinuityError("汇报摘要 summary 不能为空")
    clean_sum = clean_sum[:500]

    proj = resolve_project_scope(vault, project, read_only=True)
    if proj.get("archived"):
        raise ContinuityError(f"项目「{proj['display_name']}」已归档，已拒绝写入工作汇报")
    pid = proj["project_id"]
    cv_mcp_policy.assert_mcp_project_allowed(vault, pid)
    at_settings = get_autotrack_settings(vault)
    if at_settings.get("paused"):
        raise PolicyDeniedError("自动工作追踪当前已暂停，已拒绝写入 MCP 工作汇报")
    if pid in (at_settings.get("disabled_projects") or ()):
        raise PolicyDeniedError(f"项目「{proj['display_name']}」已在自动追踪中排除，已拒绝写入 MCP 工作汇报")

    # 映射 MCP event -> 内部 event_type 与独立 verification_status
    map_ev = {
        "partial_completion": "task_progressed",
        "verification_passed": "verification_recorded",
        "verification_failed": "verification_recorded",
    }
    internal_type = map_ev.get(ev_in, ev_in)
    # 严禁无真实结构化证据时标为 passed/verified!
    verified_refs: list[dict[str, Any]] = []
    has_real_tool_pass = False
    has_real_tool_fail = False
    for ref in (evidence or [])[:10]:
        if not isinstance(ref, dict):
            continue
        sid = str(ref.get("snapshot_id") or "").strip()
        blk = ref.get("block")
        blk_i = int(blk) if isinstance(blk, int) and not isinstance(blk, bool) else None
        if not sid:
            continue
        chk = verify_evidence_ref(vault, sid, blk_i)
        if chk.get("exists"):
            verified_refs.append({"snapshot_id": sid, "block": blk_i, "note": "MCP 汇报引用（已核对存在）"})
            try:
                env = load_snapshot(vault, sid)
                cap = env.get("capture") if isinstance(env.get("capture"), dict) else {}
                ref_cwd = str(cap.get("cwd") or "")
                c_ref = open_ro(vault)
                try:
                    ref_pid, _rws, _rnc = _resolve_project_for_cwd(c_ref, ref_cwd) if c_ref else ("", "", "")
                finally:
                    if c_ref:
                        c_ref.close()
                # 严禁跨项目挪用其他项目的工具输出作为本项目验证通过依据!
                if ref_pid == pid:
                    blocks = env.get("conversation") or []
                    if blk_i is not None and 0 <= blk_i < len(blocks):
                        b = blocks[blk_i]
                        if isinstance(b, dict) and b.get("type") == "tool_result":
                            if b.get("is_error"):
                                has_real_tool_fail = True
                            elif b.get("status_known") is not False and b.get("exit_code") in (None, 0):
                                has_real_tool_pass = True
            except Exception:
                pass

    if ev_in == "verification_passed":
        if has_real_tool_pass and not has_real_tool_fail:
            ver_status = "passed"
            origin = "tool_structured"
            reasons = ["已核验引用的真实工具结果块", "仅证明对应检查通过，不代表整项任务已验收"]
        else:
            ver_status = "unverified"
            origin = "agent_report"
            reasons = ["AI 主动汇报验证通过，但未附可核验的成功工具结果块，已降级为未验证汇报"]
    elif ev_in == "verification_failed":
        ver_status = "failed" if has_real_tool_fail else "unverified"
        origin = "tool_structured" if has_real_tool_fail else "agent_report"
        reasons = ["AI 主动汇报验证失败" + ("（已核验工具失败记录）" if has_real_tool_fail else "（未附结构化失败证据）")]
    else:
        ver_status = "unverified"
        origin = "agent_report"
        reasons = ["AI 主动通过 MCP 提交的结构化工作汇报（待你核验）"]

    raw_idem = str(idempotency_key or "").strip()
    if raw_idem:
        idem = f"mcp:{pid}:{raw_idem}"
    else:
        idem = hashlib.sha256(
            f"mcp|{pid}|{source_agent}|{internal_type}|{clean_sum}".encode("utf-8")
        ).hexdigest()[:24]
    ev_id = "ev_m" + hashlib.sha256(idem.encode("utf-8")).hexdigest()[:15]
    ts = utc_now_iso()

    conn = open_rw(vault)
    try:
        dup = conn.execute("SELECT event_id, workstream_id, matched_task_id FROM work_events WHERE idempotency_key=?", (idem,)).fetchone()
        if dup:
            return {
                "ok": True, "deduplicated": True, "event_id": str(dup["event_id"]),
                "project_id": pid, "verification_status": ver_status,
            }
        ws_id = resolve_workstream_id(conn, pid, workstream) if workstream else ""
        ws_basis = "已授权 AI 汇报指定工作线" if ws_id else ""
        # 暂停保护: 禁止 MCP 汇报自动重启已暂停工作线或项目
        conflict_flags: list[str] = []
        if proj.get("status") == "paused" and internal_type in ("task_started", "task_progressed"):
            conflict_flags.append("PAUSED_SCOPE_PROTECTED")
            reasons.append("目标项目已暂停，汇报仅作记录，不自动恢复")
        elif ws_id:
            wrow = conn.execute("SELECT status FROM project_workstreams WHERE workstream_id=?", (ws_id,)).fetchone()
            if wrow and wrow["status"] == "paused" and internal_type in ("task_started", "task_progressed"):
                conflict_flags.append("PAUSED_SCOPE_PROTECTED")
                reasons.append("目标工作线已暂停，汇报仅作记录，不自动恢复")

        tasks = _load_project_tasks(conn, pid)
        matched_tid = ""
        match_action = "none"
        match_score = 0.0
        match_reasons: list[str] = []
        if task:
            exact = next((t for t in tasks if t["task_id"] == task.strip() or normalize_title(t["title"]) == normalize_title(task)), None)
            if exact:
                # 即使精确命中任务，在用户确认前也仅作为待确认拟关联 (candidate_link)
                matched_tid, match_action, match_score, match_reasons = exact["task_id"], "candidate_link", 1.0, ["精确匹配汇报指定的任务（待用户确认关联）"]
            else:
                tmp_ev = WorkEvent(
                    event_id=ev_id, idempotency_key=idem, message_uid=idem, project_id=pid,
                    session_ref="mcp", snapshot_id="", block_idx=0, clause_idx=0, agent=source_agent,
                    ts=ts, event_type=internal_type, origin=origin, summary=task, excerpt=clean_sum,
                    confidence=0.9, confidence_band="high", reasons=reasons, workstream_id=ws_id,
                )
                matched_tid, match_action, match_score, match_reasons = match_event_to_task(
                    tmp_ev, tasks, last_active_task_by_session={},
                )
                if match_action == "auto_link":
                    match_action = "candidate_link"
                    match_reasons = list(match_reasons) + ["待用户确认后正式关联"]

        first_block_idx = (
            int(verified_refs[0]["block"])
            if verified_refs and verified_refs[0].get("block") is not None
            else 0
        )
        conn.execute(
            "INSERT INTO work_events("
            "event_id, idempotency_key, message_uid, project_id, workstream_id, workstream_basis,"
            " session_ref, snapshot_id, block_idx, clause_idx, agent, ts, event_type, origin,"
            " summary, excerpt, confidence, confidence_band, reasons_json, is_quoted_or_pasted,"
            " is_text_claim_only, is_mcp_report, suggested_exec_status, verification_status,"
            " review_status, acceptance_status, matched_task_id, match_action, match_score,"
            " match_reasons_json, conflict_flags_json, supersedes_event_id, aggregation_key,"
            " evidence_refs_json, next_step, extractor_version, raw_flags_json, user_modified_at, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,0,?,?,?,?,?,?,?,?,?,0,?,1,?,?, 'pending','pending',?,?,?,?,?,'',?,?,?,?,?,?,?)",
            (
                ev_id, idem, idem, pid, ws_id, ws_basis, f"mcp:{source_agent}",
                verified_refs[0]["snapshot_id"] if verified_refs else "",
                first_block_idx,
                source_agent, ts, internal_type, origin, clean_sum[:96], clean_sum,
                0.90, "high", json_dumps(reasons), 1 if origin == "agent_report" else 0,
                None, ver_status, matched_tid, match_action, match_score,
                json_dumps(match_reasons), json_dumps(conflict_flags),
                f"{pid}|{internal_type}|{normalize_title(clean_sum)[:32]}",
                json_dumps(verified_refs), str(next_step or "")[:300],
                "mcp-v0.2.0", json_dumps(["mcp_report"]), "", ts,
            ),
        )
        # v0.20.0 严格隔离: 未经用户确认不写入 autotrack_task_reports
        conn.commit()
    finally:
        conn.close()
    return {
        "ok": True, "deduplicated": False, "event_id": ev_id, "project_id": pid,
        "workstream_id": ws_id, "matched_task_id": matched_tid,
        "event_type": internal_type, "origin": origin,
        "verification_status": ver_status, "acceptance_status": "pending",
        "review_status": "pending", "note": "已保存为未确认汇报，需用户审核确认或验收",
    }


# ---------------- 用户审核 / 纠偏 / 冲突安全撤销 / 清除派生 ----------------

def _record_confirmed_task_report(conn: sqlite3.Connection, row: sqlite3.Row, tid: str, ts: str) -> None:
    """仅在用户明确确认或关联后，将汇报写入 autotrack_task_reports。"""
    if not tid:
        return
    if str(row["event_type"]) not in (
        "completion_reported", "task_progressed", "task_blocked",
        "failure_reported", "verification_recorded", "task_started",
    ):
        return
    rep_id = "rep_" + hashlib.sha256(f"{tid}|{row['event_id']}".encode("utf-8")).hexdigest()[:14]
    conn.execute(
        "INSERT OR IGNORE INTO autotrack_task_reports("
        "report_id, task_id, project_id, event_id, agent, event_type, origin, summary,"
        " verification_status, conflict_flags_json, ts)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            rep_id, tid, str(row["project_id"]), str(row["event_id"]), str(row["agent"]),
            str(row["event_type"]), str(row["origin"]), str(row["summary"]),
            str(row["verification_status"]), str(row["conflict_flags_json"] or "[]"),
            str(row["ts"] or ts),
        ),
    )


def review_work_event(
    vault: Path,
    event_id: str,
    action: str,
    *,
    target_task_id: str = "",
    workstream_id: str = "",
    title: str = "",
    note: str = "",
    expected_user_modified_at: str | None = None,
    expected_task_revision: int | None = None,
) -> dict[str, Any]:
    """仅限用户本人操作 (单 SQLite BEGIN IMMEDIATE 原子事务):
    严格区分 confirm_done (确认完成) / accept (单独验收) / accept_done (确认完成并验收)。"""
    act = str(action or "").strip().lower()
    ts = utc_now_iso()
    conn = open_rw(vault)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute("SELECT * FROM work_events WHERE event_id=?", (event_id,)).fetchone()
            if not row:
                raise ContinuityError(f"未找到自动追踪事件: {event_id}")
            if expected_user_modified_at is not None and str(row["user_modified_at"] or "") != str(expected_user_modified_at):
                raise RevisionConflictError("该记录已被其他操作更新，请先刷新再重试")
            pid = str(row["project_id"])
            before_ev = {
                "review_status": str(row["review_status"]),
                "acceptance_status": str(row["acceptance_status"]),
                "matched_task_id": str(row["matched_task_id"]),
                "match_action": str(row["match_action"]),
                "workstream_id": str(row["workstream_id"]),
                "workstream_basis": str(row["workstream_basis"]),
                "user_modified_at": str(row["user_modified_at"]),
            }

            if act in ("confirm", "add_task"):
                created_tid = ""
                if act == "add_task" and row["match_action"] in ("confirmed_new", "auto_created") and row["matched_task_id"]:
                    conn.rollback()
                    return {"ok": True, "deduplicated": True, "event_id": event_id, "action": act, "task_id": str(row["matched_task_id"])}
                should_create = (act == "add_task") or (row["event_type"] == "task_requested" and not row["matched_task_id"])
                if should_create:
                    clean_title = " ".join(str(title or row["summary"]).strip().split())[:200]
                    t_res = cv_tasks._create_task_in_conn(
                        conn, pid, clean_title,
                        workstream_ref=workstream_id or str(row["workstream_id"] or ""),
                        description=str(row["excerpt"] or "")[:1000],
                        source_agent=str(row["agent"] or "autotrack"),
                        source_snapshot=str(row["snapshot_id"] or ""),
                        source_block=row["block_idx"] if row["snapshot_id"] else None,
                        source_kind="autotrack_confirmed",
                        idempotency_key=f"ev:{event_id}",
                        user_confirmed=True,
                        actor="user",
                        ts=ts,
                    )
                    created_tid = str(t_res["task_id"])
                    conn.execute(
                        "UPDATE work_events SET review_status='confirmed', matched_task_id=?, match_action='confirmed_new', user_modified_at=? WHERE event_id=?",
                        (created_tid, ts, event_id),
                    )
                    _log_undo(
                        conn, pid, "review_add_task", "task", created_tid,
                        {"event_id": event_id, **before_ev},
                        {"task_id": created_tid, "user_modified_at": ts},
                        f"确认加入待办「{clean_title[:28]}」", expected_rev=int(t_res["revision"]), ts=ts,
                    )
                elif row["event_type"] == "requirement_changed" and row["supersedes_event_id"]:
                    sup_row = conn.execute(
                        "SELECT review_status, user_modified_at FROM work_events WHERE event_id=?",
                        (row["supersedes_event_id"],),
                    ).fetchone()
                    conn.execute("UPDATE work_events SET review_status='confirmed', user_modified_at=? WHERE event_id=?", (ts, event_id))
                    conn.execute("UPDATE work_events SET review_status='superseded', user_modified_at=? WHERE event_id=?", (ts, row["supersedes_event_id"]))
                    _log_undo(
                        conn, pid, "review_confirm", "event", event_id,
                        {
                            **before_ev,
                            "supersedes_event_id": str(row["supersedes_event_id"]),
                            "supersedes_before_review_status": str(sup_row["review_status"]) if sup_row else "pending",
                            "supersedes_before_user_modified_at": str(sup_row["user_modified_at"] or "") if sup_row else "",
                        },
                        {"review_status": "confirmed", "user_modified_at": ts},
                        f"确认需求变更「{str(row['summary'])[:28]}」", ts=ts,
                    )
                else:
                    if row["review_status"] == "confirmed":
                        conn.rollback()
                        return {"ok": True, "deduplicated": True, "event_id": event_id, "action": act, "task_id": str(row["matched_task_id"])}
                    conn.execute("UPDATE work_events SET review_status='confirmed', user_modified_at=? WHERE event_id=?", (ts, event_id))
                    if row["matched_task_id"]:
                        conn.execute("UPDATE work_events SET match_action='user_linked' WHERE event_id=? AND match_action IN ('candidate_link','auto_link')", (event_id,))
                        _record_confirmed_task_report(conn, row, str(row["matched_task_id"]), ts)
                    _log_undo(
                        conn, pid, "review_confirm", "event", event_id, before_ev,
                        {"review_status": "confirmed", "user_modified_at": ts},
                        f"确认记录「{str(row['summary'])[:28]}」", ts=ts,
                    )
                conn.commit()
                return {"ok": True, "event_id": event_id, "action": act, "task_id": created_tid or str(row["matched_task_id"])}

            if act in ("confirm_done", "accept", "accept_done"):
                mtid = str(row["matched_task_id"] or target_task_id)
                if act == "confirm_done" and row["review_status"] == "confirmed" and (not mtid or (conn.execute("SELECT status FROM tasks WHERE task_id=?", (mtid,)).fetchone() or {"status": "done"})["status"] == "done"):
                    conn.rollback()
                    return {"ok": True, "deduplicated": True, "event_id": event_id, "action": act, "task_id": mtid}
                if act in ("accept", "accept_done") and row["acceptance_status"] == "accepted":
                    if act == "accept" or not mtid:
                        conn.rollback()
                        return {"ok": True, "deduplicated": True, "event_id": event_id, "action": act, "task_id": mtid}

                task_before: dict[str, Any] | None = None
                task_after_rev: int | None = None
                if mtid:
                    t_row = conn.execute("SELECT * FROM tasks WHERE task_id=?", (mtid,)).fetchone()
                    if t_row:
                        if str(t_row["project_id"]) != pid:
                            raise ContinuityError("拒绝跨项目操作关联任务")
                        task_before = {
                            "task_id": mtid,
                            "status": str(t_row["status"]),
                            "completed_at": str(t_row["completed_at"] or ""),
                            "acceptance_status": str(t_row["acceptance_status"]),
                            "user_confirmed": bool(t_row["user_confirmed"]),
                            "verification_status": str(t_row["verification_status"]),
                            "revision": int(t_row["revision"]),
                        }
                        upd_kw: dict[str, Any] = {"expected_revision": expected_task_revision, "actor": "user", "ts": ts}
                        if act == "confirm_done":
                            upd_kw.update(status="done", user_confirmed=True, note=note or "用户确认完成（未包含正式验收）", action="confirm_done")
                        elif act == "accept":
                            upd_kw.update(acceptance_status="accepted", user_confirmed=True, note=note or "用户单独验收通过", action="accept")
                        else:
                            upd_kw.update(status="done", acceptance_status="accepted", user_confirmed=True, note=note or "用户确认完成并验收", action="accept_done")
                        t_upd = cv_tasks._update_task_in_conn(conn, mtid, **upd_kw)
                        task_after_rev = int(t_upd["revision"])

                new_acc = str(row["acceptance_status"]) if act == "confirm_done" else "accepted"
                conn.execute(
                    "UPDATE work_events SET review_status='confirmed', acceptance_status=?, user_modified_at=? WHERE event_id=?",
                    (new_acc, ts, event_id),
                )
                if mtid:
                    conn.execute("UPDATE work_events SET match_action='user_linked' WHERE event_id=? AND match_action IN ('candidate_link','auto_link')", (event_id,))
                    _record_confirmed_task_report(conn, row, mtid, ts)
                undo_act = {"confirm_done": "review_confirm_done", "accept": "review_accept", "accept_done": "review_accept_done"}[act]
                undo_lbl = {"confirm_done": "确认完成", "accept": "验收通过", "accept_done": "确认完成并验收"}[act]
                before_payload = dict(before_ev)
                if task_before is not None:
                    before_payload["task_before"] = task_before
                _log_undo(
                    conn, pid, undo_act, "event", event_id, before_payload,
                    {"review_status": "confirmed", "acceptance_status": new_acc, "user_modified_at": ts, "task_id": mtid},
                    f"{undo_lbl}「{str(row['summary'])[:28]}」", expected_rev=task_after_rev, ts=ts,
                )
                conn.commit()
                return {"ok": True, "event_id": event_id, "action": act, "task_id": mtid, "acceptance_status": new_acc}

            if act in ("reject", "ignore", "mark_wrong", "keep_in_progress"):
                if row["review_status"] == "rejected" and act != "mark_wrong":
                    conn.rollback()
                    return {"ok": True, "deduplicated": True, "event_id": event_id, "action": act}
                conn.execute("UPDATE work_events SET review_status='rejected', user_modified_at=? WHERE event_id=?", (ts, event_id))
                conn.execute("DELETE FROM autotrack_task_reports WHERE event_id=?", (event_id,))
                if act == "mark_wrong":
                    cue = normalize_title(row["summary"])[:40]
                    if cue:
                        conn.execute(
                            "INSERT OR REPLACE INTO autotrack_corrections("
                            "corr_id, project_id, scope_kind, scope_key, target_value, note, active, created_at, updated_at)"
                            " VALUES(?, ?, 'false_positive', ?, 'ignore', ?, 1, ?, ?)",
                            (new_id("cor"), pid, cue, note or "用户标记为识别错误", ts, ts),
                        )
                _log_undo(
                    conn, pid, "review_reject", "event", event_id, before_ev,
                    {"review_status": "rejected", "user_modified_at": ts},
                    f"忽略候选「{str(row['summary'])[:28]}」", ts=ts,
                )
                conn.commit()
                return {"ok": True, "event_id": event_id, "action": act}

            if act == "link_task":
                tid = str(target_task_id or "").strip()
                t_row = conn.execute("SELECT task_id, project_id, title FROM tasks WHERE task_id=?", (tid,)).fetchone()
                if not t_row:
                    raise ContinuityError(f"未找到目标任务: {tid}")
                if str(t_row["project_id"]) != pid:
                    raise ContinuityError("拒绝跨项目关联任务")
                conn.execute(
                    "UPDATE work_events SET matched_task_id=?, match_action='user_linked', review_status='confirmed', user_modified_at=? WHERE event_id=?",
                    (tid, ts, event_id),
                )
                conn.execute("DELETE FROM autotrack_task_reports WHERE event_id=?", (event_id,))
                _record_confirmed_task_report(conn, row, tid, ts)
                cue = normalize_title(row["summary"])[:28]
                if len(cue) >= 4:
                    conn.execute(
                        "INSERT OR REPLACE INTO autotrack_corrections("
                        "corr_id, project_id, scope_kind, scope_key, target_value, note, active, created_at, updated_at)"
                        " VALUES(?, ?, 'task_link', ?, ?, ?, 1, ?, ?)",
                        (new_id("cor"), pid, cue, tid, f"关联至「{t_row['title'][:28]}」", ts, ts),
                    )
                _log_undo(
                    conn, pid, "link_task", "event", event_id, before_ev,
                    {"matched_task_id": tid, "user_modified_at": ts},
                    f"关联至已有任务「{t_row['title'][:28]}」（已记住偏好）", ts=ts,
                )
                conn.commit()
                return {"ok": True, "event_id": event_id, "matched_task_id": tid}

            if act == "split_task":
                conn.execute(
                    "UPDATE work_events SET matched_task_id='', match_action='new_task_candidate', review_status='pending', user_modified_at=? WHERE event_id=?",
                    (ts, event_id),
                )
                conn.execute("DELETE FROM autotrack_task_reports WHERE event_id=?", (event_id,))
                _log_undo(
                    conn, pid, "split_task", "event", event_id, before_ev,
                    {"matched_task_id": "", "user_modified_at": ts},
                    f"拆分为独立候选「{str(row['summary'])[:28]}」", ts=ts,
                )
                conn.commit()
                return {"ok": True, "event_id": event_id, "action": "split_task"}

            if act == "set_workstream":
                new_ws = resolve_workstream_id(conn, pid, workstream_id) if workstream_id else ""
                conn.execute(
                    "UPDATE work_events SET workstream_id=?, workstream_basis='用户手动纠正归属', user_modified_at=? WHERE event_id=?",
                    (new_ws, ts, event_id),
                )
                sref = str(row["session_ref"] or "").strip()
                if new_ws and sref and sref != "mcp" and not sref.startswith("mcp:"):
                    conn.execute(
                        "INSERT OR REPLACE INTO autotrack_corrections("
                        "corr_id, project_id, scope_kind, scope_key, target_value, note, active, created_at, updated_at)"
                        " VALUES(?, ?, 'sess_ws', ?, ?, ?, 1, ?, ?)",
                        (new_id("cor"), pid, sref, new_ws, "用户纠正工作线归属", ts, ts),
                    )
                _log_undo(
                    conn, pid, "set_workstream", "event", event_id, before_ev,
                    {"workstream_id": new_ws, "user_modified_at": ts},
                    "纠正工作线归属（已记住偏好）", ts=ts,
                )
                conn.commit()
                return {"ok": True, "event_id": event_id, "workstream_id": new_ws}

            raise ContinuityError(f"不支持的审阅操作: {action}")
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


def batch_review_events(vault: Path, event_ids: list[str], action: str) -> dict[str, Any]:
    if action not in ("confirm", "ignore", "reject"):
        raise ContinuityError("批量操作仅支持 confirm / ignore / reject")
    ok_ids: list[str] = []
    errors: list[str] = []
    for eid in (event_ids or [])[:50]:
        try:
            review_work_event(vault, str(eid), action)
            ok_ids.append(str(eid))
        except Exception as exc:
            errors.append(f"{eid}: {exc}")
    return {"ok": len(errors) == 0, "updated": len(ok_ids), "errors": errors}


def undo_autotrack(vault: Path, undo_id: int) -> dict[str, Any]:
    """冲突安全撤销: 若目标记录在之后被用户手动修改，拒绝静默覆盖!"""
    conn = open_rw(vault)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM autotrack_undo_log WHERE undo_id=?", (int(undo_id),)).fetchone()
        if not row or row["undone"]:
            conn.rollback()
            return {"ok": False, "error": "记录不存在或已撤销"}
        act = str(row["action"])
        before = json_loads(row["before_json"], {})
        after = json_loads(row["after_json"], {})
        exp_rev = row["expected_rev"]

        if act in ("auto_create_task", "review_add_task"):
            t = conn.execute("SELECT revision, user_confirmed FROM tasks WHERE task_id=?", (row["target_id"],)).fetchone()
            if t:
                if exp_rev is not None and int(t["revision"]) != int(exp_rev):
                    conn.rollback()
                    return {
                        "ok": False, "conflict": True,
                        "error": "该任务在自动整理后已被你手动修改，已跳过自动撤销以免覆盖你的最新更改。",
                    }
                if act == "auto_create_task" and bool(t["user_confirmed"]):
                    conn.rollback()
                    return {
                        "ok": False, "conflict": True,
                        "error": "该任务已由你确认，不能通过自动撤销删除。",
                    }
                conn.execute("DELETE FROM tasks WHERE task_id=?", (row["target_id"],))
            ev_id = str(before.get("event_id") or "")
            if ev_id:
                conn.execute(
                    "UPDATE work_events SET matched_task_id='', match_action='new_task_candidate', review_status='pending', user_modified_at='' WHERE event_id=?",
                    (ev_id,),
                )
            else:
                conn.execute(
                    "UPDATE work_events SET matched_task_id='', match_action='new_task_candidate' WHERE matched_task_id=? AND user_modified_at=''",
                    (row["target_id"],),
                )
        elif act == "auto_link_event":
            t = conn.execute("SELECT revision, user_confirmed FROM tasks WHERE task_id=?", (row["target_id"],)).fetchone()
            if t and exp_rev is not None and int(t["revision"]) != int(exp_rev):
                conn.rollback()
                return {
                    "ok": False, "conflict": True,
                    "error": "该任务在自动关联后已被你手动修改，已跳过回退以保护你的更改。",
                }
            ev_id = str(after.get("event_id") or "")
            if ev_id:
                ev_chk = conn.execute("SELECT user_modified_at FROM work_events WHERE event_id=?", (ev_id,)).fetchone()
                if ev_chk and str(ev_chk["user_modified_at"] or ""):
                    conn.rollback()
                    return {
                        "ok": False, "conflict": True,
                        "error": "该事件关联已被你手动修改，已跳过回退以保护你的更改。",
                    }
            if t:
                conn.execute(
                    "UPDATE tasks SET evidence_refs_json=?, verification_status=?, updated_at=?, revision=? WHERE task_id=?",
                    (
                        before.get("evidence_refs_json", "[]"),
                        before.get("verification_status", "unverified"),
                        before.get("updated_at", utc_now_iso()),
                        int(before.get("revision", 1)),
                        row["target_id"],
                    ),
                )
            if ev_id:
                conn.execute(
                    "UPDATE work_events SET matched_task_id='', match_action='candidate_link' WHERE event_id=?",
                    (ev_id,),
                )
                conn.execute("DELETE FROM autotrack_task_reports WHERE event_id=?", (ev_id,))
        else:
            ev = conn.execute("SELECT user_modified_at FROM work_events WHERE event_id=?", (row["target_id"],)).fetchone()
            if ev and after.get("user_modified_at") and str(ev["user_modified_at"]) != str(after["user_modified_at"]):
                conn.rollback()
                return {
                    "ok": False, "conflict": True,
                    "error": "该记录在之后又有新的手动调整，已跳过自动撤销以免覆盖最新状态。",
                }
            # 若涉及正式任务状态变更 (review_confirm_done / review_accept / review_accept_done)，同步原子校验并回退任务!
            t_before = before.get("task_before")
            if isinstance(t_before, dict) and t_before.get("task_id"):
                mtid = str(t_before["task_id"])
                t_cur = conn.execute("SELECT revision FROM tasks WHERE task_id=?", (mtid,)).fetchone()
                if t_cur:
                    if exp_rev is not None and int(t_cur["revision"]) != int(exp_rev):
                        conn.rollback()
                        return {
                            "ok": False, "conflict": True,
                            "error": "关联任务在之后已被你手动修改，已跳过自动撤销以免覆盖最新更改。",
                        }
                    ts_undo = utc_now_iso()
                    next_rev = int(t_cur["revision"]) + 1
                    conn.execute(
                        "UPDATE tasks SET status=?, completed_at=?, acceptance_status=?, user_confirmed=?,"
                        " verification_status=?, revision=?, updated_at=? WHERE task_id=?",
                        (
                            t_before.get("status", "todo"),
                            t_before.get("completed_at", ""),
                            t_before.get("acceptance_status", "pending"),
                            1 if t_before.get("user_confirmed") else 0,
                            t_before.get("verification_status", "unverified"),
                            next_rev, ts_undo, mtid,
                        ),
                    )
                    cv_tasks._record_task_event(
                        conn, mtid, str(row["project_id"]), "undo_autotrack",
                        actor="user", before={"action": act}, after={"status": t_before.get("status"), "acceptance_status": t_before.get("acceptance_status")},
                        note=f"撤销操作 #{undo_id}", rev_before=int(t_cur["revision"]), rev_after=next_rev,
                    )
            conn.execute(
                "UPDATE work_events SET review_status=?, acceptance_status=?, matched_task_id=?,"
                " match_action=?, workstream_id=?, workstream_basis=?, user_modified_at=? WHERE event_id=?",
                (
                    before.get("review_status", "pending"),
                    before.get("acceptance_status", "pending"),
                    before.get("matched_task_id", ""),
                    before.get("match_action", "none"),
                    before.get("workstream_id", ""),
                    before.get("workstream_basis", ""),
                    before.get("user_modified_at", ""),
                    row["target_id"],
                ),
            )
            if before.get("review_status", "pending") == "pending":
                conn.execute("DELETE FROM autotrack_task_reports WHERE event_id=?", (row["target_id"],))
            if before.get("supersedes_event_id"):
                conn.execute(
                    "UPDATE work_events SET review_status=?, user_modified_at=? WHERE event_id=?",
                    (
                        before.get("supersedes_before_review_status") or "pending",
                        before.get("supersedes_before_user_modified_at", ""),
                        before["supersedes_event_id"],
                    ),
                )

        conn.execute("UPDATE autotrack_undo_log SET undone=1 WHERE undo_id=?", (int(undo_id),))
        conn.commit()
        return {"ok": True, "undo_id": int(undo_id), "undone_action": act}
    finally:
        conn.close()


def clear_derived_data(
    vault: Path, *, project_id: str | None = None, keep_confirmed: bool = True, include_rejected: bool = False,
) -> dict[str, int]:
    """独立清除自动追踪派生结果；绝不删除原始快照、项目、正式待办、用户已确认记录或已忽略记录(默认)。"""
    conn = open_rw(vault)
    try:
        conn.execute("BEGIN")
        if keep_confirmed:
            ev_cond = "review_status='pending'"
        elif include_rejected:
            ev_cond = "acceptance_status!='accepted'"
        else:
            ev_cond = "acceptance_status!='accepted' AND review_status!='rejected'"
        if project_id:
            c1 = conn.execute(f"DELETE FROM work_events WHERE project_id=? AND {ev_cond}", (project_id,))
            if keep_confirmed:
                c2 = conn.execute(
                    "DELETE FROM autotrack_task_reports WHERE project_id=?"
                    " AND event_id NOT IN (SELECT event_id FROM work_events WHERE project_id=?)",
                    (project_id, project_id),
                )
            else:
                c2 = conn.execute("DELETE FROM autotrack_task_reports WHERE project_id=?", (project_id,))
            c3 = conn.execute("DELETE FROM autotrack_queue WHERE project_id=?", (project_id,))
            conn.commit()
            return {"events_deleted": int(c1.rowcount or 0), "reports_deleted": int(c2.rowcount or 0), "queue_deleted": int(c3.rowcount or 0)}
        c1 = conn.execute(f"DELETE FROM work_events WHERE {ev_cond}")
        if keep_confirmed:
            c2 = conn.execute(
                "DELETE FROM autotrack_task_reports"
                " WHERE event_id NOT IN (SELECT event_id FROM work_events)"
            )
        else:
            c2 = conn.execute("DELETE FROM autotrack_task_reports")
        c3 = conn.execute("DELETE FROM autotrack_queue")
        conn.commit()
        return {"events_deleted": int(c1.rowcount or 0), "reports_deleted": int(c2.rowcount or 0), "queue_deleted": int(c3.rowcount or 0)}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------------- 查询 / 聚合 / 证据解释 (供控制台首页与时间线) ----------------

def _row_to_public_event(r: sqlite3.Row, ws_names: dict[str, str], task_titles: dict[str, str]) -> dict[str, Any]:
    wid = str(r["workstream_id"] or "")
    mtid = str(r["matched_task_id"] or "")
    ev_type = str(r["event_type"])
    origin = str(r["origin"])
    conflicts = json_loads(r["conflict_flags_json"], [])
    return {
        "event_id": str(r["event_id"]),
        "project_id": str(r["project_id"]),
        "workstream_id": wid,
        "workstream_name": ws_names.get(wid, "") if wid else "",
        "workstream_basis": str(r["workstream_basis"] or ""),
        "session_ref": str(r["session_ref"] or ""),
        "snapshot_id": str(r["snapshot_id"] or ""),
        "block_idx": int(r["block_idx"]),
        "agent": str(r["agent"] or ""),
        "ts": str(r["ts"] or ""),
        "event_type": ev_type,
        "event_label": EVENT_LABELS_ZH.get(ev_type, ev_type),
        "progress_kind": EVENT_TO_PROGRESS_KIND.get(ev_type, "execution_report"),
        "origin": origin,
        "origin_label": ORIGIN_LABELS_ZH.get(origin, origin),
        "summary": str(r["summary"]),
        "excerpt": str(r["excerpt"]),
        "confidence_band": str(r["confidence_band"]),
        "reasons": json_loads(r["reasons_json"], []),
        "is_quoted_or_pasted": bool(r["is_quoted_or_pasted"]),
        "is_text_claim_only": bool(r["is_text_claim_only"]),
        "is_mcp_report": bool(r["is_mcp_report"]),
        "verification_status": str(r["verification_status"]),
        "review_status": str(r["review_status"]),
        "acceptance_status": str(r["acceptance_status"]),
        "matched_task_id": mtid,
        "matched_task_title": task_titles.get(mtid, ""),
        "match_action": str(r["match_action"]),
        "match_reasons": json_loads(r["match_reasons_json"], []),
        "conflict_flags": conflicts,
        "has_conflict": bool(conflicts),
        "supersedes_event_id": str(r["supersedes_event_id"] or ""),
        "aggregation_key": str(r["aggregation_key"] or ""),
        "next_step": str(r["next_step"] or ""),
    }


def list_work_events(
    vault: Path,
    *,
    project_id: str | None = None,
    workstream_id: str | None = None,
    agent: str | None = None,
    event_type: str | None = None,
    review_status: str | None = None,
    conflict_only: bool = False,
    since: str | None = None,
    aggregate: bool = True,
    limit: int = 80,
    offset: int = 0,
) -> dict[str, Any]:
    """查询自动追踪事件与时间线 (支持重复汇报聚合与分页)。"""
    conn = open_ro(vault)
    if conn is None:
        return {"events": [], "total": 0, "total_matching": 0, "has_more": False}
    try:
        if not has_continuity_tables(conn):
            return {"events": [], "total": 0, "total_matching": 0, "has_more": False}
        conds: list[str] = []
        params: list[Any] = []
        if project_id:
            conds.append("project_id=?")
            params.append(project_id)
        if workstream_id:
            conds.append("workstream_id=?")
            params.append(workstream_id)
        if agent:
            conds.append("agent=?")
            params.append(agent)
        if event_type:
            et_list = [e.strip() for e in str(event_type).split(",") if e.strip()]
            ph = ",".join("?" * len(et_list))
            conds.append(f"event_type IN ({ph})")
            params.extend(et_list)
        if review_status:
            conds.append("review_status=?")
            params.append(review_status)
        if conflict_only:
            conds.append("conflict_flags_json != '[]'")
        if since:
            conds.append("ts >= ?")
            params.append(since)
        where = f"WHERE {' AND '.join(conds)}" if conds else ""
        lim = max(1, min(int(limit or 80), 500))
        off = max(0, int(offset or 0))
        total_matching = int(conn.execute(f"SELECT COUNT(*) FROM work_events {where}", params).fetchone()[0])
        fetch_lim = (off + lim) * 2 if aggregate else lim
        fetch_off = 0 if aggregate else off
        rows = conn.execute(
            f"SELECT * FROM work_events {where} ORDER BY ts DESC, rowid DESC LIMIT ? OFFSET ?",
            [*params, fetch_lim, fetch_off],
        ).fetchall()
        ws_names: dict[str, str] = {}
        task_titles: dict[str, str] = {}
        for r in conn.execute("SELECT workstream_id, name FROM project_workstreams").fetchall():
            ws_names[str(r["workstream_id"])] = str(r["name"])
        for r in conn.execute("SELECT task_id, title FROM tasks").fetchall():
            task_titles[str(r["task_id"])] = str(r["title"])
        items = [_row_to_public_event(r, ws_names, task_titles) for r in rows]
        if aggregate:
            grouped: dict[str, dict[str, Any]] = {}
            ordered: list[dict[str, Any]] = []
            for it in items:
                ak = it["aggregation_key"] or it["event_id"]
                if ak in grouped and not it["has_conflict"] and it["review_status"] == grouped[ak]["review_status"]:
                    grouped[ak]["aggregated_count"] = grouped[ak].get("aggregated_count", 1) + 1
                    continue
                it["aggregated_count"] = 1
                grouped[ak] = it
                ordered.append(it)
            has_more = len(ordered) > (off + lim) or (fetch_lim < total_matching)
            items = ordered[off:off + lim]
        else:
            has_more = (off + len(items)) < total_matching
        return {"events": items, "total": len(items), "total_matching": total_matching, "has_more": has_more}
    finally:
        conn.close()


def get_autotrack_digest(vault: Path, project_id: str | None = None, workstream_id: str | None = None) -> dict[str, Any]:
    """为继续工作首页生成低打扰摘要 (绝不暴露算法分值噪音或硬编码数据)。"""
    settings = get_autotrack_settings(vault)
    out = {
        "mode": settings["mode"],
        "mode_label": settings["mode_label"],
        "paused": settings["paused"],
        "invite_dismissed": settings.get("invite_dismissed", False),
        "last_run_at": settings["last_run_at"],
        "recent_events_count": 0,
        "pending_count": 0,
        "conflict_count": 0,
        "new_task_candidates": 0,
        "linked_progress_count": 0,
        "pending_items": [],
        "recent_changes": [],
        "conflicts": [],
    }
    conn = open_ro(vault)
    if conn is None:
        return out
    try:
        if not has_continuity_tables(conn):
            return out
        conds: list[str] = []
        params: list[Any] = []
        if project_id:
            conds.append("project_id=?")
            params.append(project_id)
        if workstream_id:
            conds.append("workstream_id=?")
            params.append(workstream_id)
        where = f"WHERE {' AND '.join(conds)}" if conds else ""
        and_prefix = f"{where} AND " if where else "WHERE "
        out["recent_events_count"] = int(conn.execute(f"SELECT COUNT(*) FROM work_events {where}", params).fetchone()[0])
        out["pending_count"] = int(conn.execute(
            f"SELECT COUNT(*) FROM work_events {and_prefix}review_status='pending' AND is_quoted_or_pasted=0"
            " AND event_type NOT IN ('next_step_suggested','task_proposed')", params,
        ).fetchone()[0])
        out["conflict_count"] = int(conn.execute(
            f"SELECT COUNT(*) FROM work_events {and_prefix}conflict_flags_json!='[]' AND review_status='pending'", params,
        ).fetchone()[0])
        out["new_task_candidates"] = int(conn.execute(
            f"SELECT COUNT(*) FROM work_events {and_prefix}event_type='task_requested' AND review_status='pending' AND is_quoted_or_pasted=0", params,
        ).fetchone()[0])
        out["linked_progress_count"] = int(conn.execute(
            f"SELECT COUNT(*) FROM work_events {and_prefix}matched_task_id!='' AND match_action IN ('auto_link','candidate_link','auto_created')", params,
        ).fetchone()[0])

        ws_names = {str(r["workstream_id"]): str(r["name"]) for r in conn.execute("SELECT workstream_id, name FROM project_workstreams").fetchall()}
        task_titles = {str(r["task_id"]): str(r["title"]) for r in conn.execute("SELECT task_id, title FROM tasks").fetchall()}

        p_rows = conn.execute(
            f"SELECT * FROM work_events {and_prefix}review_status='pending' AND is_quoted_or_pasted=0"
            " AND event_type NOT IN ('next_step_suggested','task_proposed')"
            " ORDER BY CASE WHEN conflict_flags_json!='[]' THEN 0 ELSE 1 END, ts DESC, rowid DESC LIMIT 6",
            params,
        ).fetchall()
        out["pending_items"] = [_row_to_public_event(r, ws_names, task_titles) for r in p_rows]
        c_rows = conn.execute(
            f"SELECT * FROM work_events {and_prefix}conflict_flags_json!='[]' AND review_status='pending' ORDER BY ts DESC LIMIT 5",
            params,
        ).fetchall()
        out["conflicts"] = [_row_to_public_event(r, ws_names, task_titles) for r in c_rows]
        r_rows = conn.execute(f"SELECT * FROM work_events {where} ORDER BY ts DESC, rowid DESC LIMIT 8", params).fetchall()
        out["recent_changes"] = [_row_to_public_event(r, ws_names, task_titles) for r in r_rows]
        return out
    finally:
        conn.close()


def get_work_event_evidence(vault: Path, event_id: str) -> dict[str, Any]:
    """返回通俗易懂的“为什么识别为这项工作”依据详情及原始快照校验状态。"""
    conn = open_ro(vault)
    if conn is None:
        raise ContinuityError("Vault 尚未初始化")
    try:
        row = conn.execute("SELECT * FROM work_events WHERE event_id=?", (event_id,)).fetchone()
        if not row:
            raise ContinuityError(f"未找到记录: {event_id}")
        ws_names = {str(r["workstream_id"]): str(r["name"]) for r in conn.execute("SELECT workstream_id, name FROM project_workstreams WHERE project_id=?", (row["project_id"],)).fetchall()}
        task_titles = {str(r["task_id"]): str(r["title"]) for r in conn.execute("SELECT task_id, title FROM tasks WHERE project_id=?", (row["project_id"],)).fetchall()}
        ev = _row_to_public_event(row, ws_names, task_titles)
        sid = str(row["snapshot_id"] or "")
        blk = int(row["block_idx"]) if sid else None
        ev["source_check"] = verify_evidence_ref(vault, sid, blk) if sid else {"status": "mcp" if row["is_mcp_report"] else "manual", "exists": False, "detail": "AI 主动汇报（无快照块）" if row["is_mcp_report"] else "无关联快照"}
        return ev
    finally:
        conn.close()


def list_undo_log(vault: Path, *, project_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    conn = open_ro(vault)
    if conn is None:
        return []
    try:
        if not has_continuity_tables(conn):
            return []
        if project_id:
            rows = conn.execute(
                "SELECT undo_id, project_id, action, target_kind, target_id, label, undone, created_at"
                " FROM autotrack_undo_log WHERE project_id=? ORDER BY undo_id DESC LIMIT ?",
                (project_id, max(1, min(int(limit or 30), 100))),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT undo_id, project_id, action, target_kind, target_id, label, undone, created_at"
                " FROM autotrack_undo_log ORDER BY undo_id DESC LIMIT ?",
                (max(1, min(int(limit or 30), 100)),),
            ).fetchall()
        return [
            {
                "undo_id": int(r["undo_id"]),
                "project_id": str(r["project_id"]),
                "action": str(r["action"]),
                "target_kind": str(r["target_kind"]),
                "target_id": str(r["target_id"]),
                "label": str(r["label"]),
                "undone": bool(r["undone"]),
                "created_at": str(r["created_at"]),
            }
            for r in rows
        ]
    finally:
        conn.close()


def list_corrections(vault: Path, *, project_id: str | None = None) -> list[dict[str, Any]]:
    conn = open_ro(vault)
    if conn is None:
        return []
    try:
        if not has_continuity_tables(conn):
            return []
        if project_id:
            rows = conn.execute(
                "SELECT * FROM autotrack_corrections WHERE project_id=? AND active=1 ORDER BY updated_at DESC",
                (project_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM autotrack_corrections WHERE active=1 ORDER BY updated_at DESC LIMIT 100"
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def delete_correction(vault: Path, corr_id: str) -> dict[str, Any]:
    conn = open_rw(vault)
    try:
        cur = conn.execute("UPDATE autotrack_corrections SET active=0, updated_at=? WHERE corr_id=?", (utc_now_iso(), corr_id))
        conn.commit()
        return {"ok": cur.rowcount > 0, "corr_id": corr_id}
    finally:
        conn.close()
