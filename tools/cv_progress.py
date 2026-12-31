"""用户需求与执行追踪 (严格分离 5 类核心信息: 要求 / 建议 / 汇报 / 验证 / 验收)。

原则:
1. 自动提取仅产生 review_status='candidate' 候选，永不伪造用户确认或验收；
2. 用户粘贴的 AI 报告、引用文本、代码块、工具输出即使位于 user 消息中，也不自动视为新要求；
3. “准备部署” ≠ “已经部署”，“测试通过” ≠ “用户认可”，“可以试试” ≠ “正式批准”；
4. 用户确认/驳回/回退均保留完整 progress_events 历史，支持撤销错误确认。
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path
from typing import Any

from cv_continuity_db import (
    ContinuityError,
    UserConfirmedProtectedError,
    has_continuity_tables,
    json_dumps,
    json_loads,
    new_id,
    open_ro,
    open_rw,
    utc_now_iso,
)
from cv_project_hub import materialize_project, project_norm_paths, resolve_project_scope, resolve_workstream_id

PROGRESS_KINDS = (
    "requirement",
    "proposal",
    "execution_report",
    "verification",
    "acceptance",
    "decision",
    "blocker",
    "failure",
    "next_step",
)
KIND_LABELS = {
    "requirement": "用户要求",
    "proposal": "AI 建议",
    "execution_report": "执行汇报",
    "verification": "验证证据",
    "acceptance": "用户验收",
    "decision": "重要决定",
    "blocker": "当前阻塞",
    "failure": "失败方法",
    "next_step": "下一步计划",
}
REVIEW_STATUSES = ("candidate", "confirmed", "rejected", "superseded")
VERIFICATION_STATUSES = ("unverified", "partial", "verified", "failed")
ACCEPTANCE_STATUSES = ("pending", "accepted", "rejected")

_PASTED_PREFIXES = (
    "<environment_context>",
    "<external_browser_tabs>",
    "<permissions instructions>",
    "# AGENTS.md instructions",
    "```",
    "stdout:",
    "stderr:",
    "Traceback (most recent call last)",
)
_QUOTED_REPORT_MARKERS = (
    "以下是 ai",
    "以下是助手",
    "执行汇报：",
    "工作汇报：",
    "## 汇报",
    "## 总结",
    "## 完成情况",
    "tool_result",
)


def is_quoted_or_pasted_content(text: str) -> bool:
    """保守识别 user 消息中粘贴的报告、引用聊天、代码块或工具输出。"""
    s = str(text or "").strip()
    if not s:
        return True
    low = s.lower()
    if any(low.startswith(p.lower()) for p in _PASTED_PREFIXES):
        return True
    # 引号/引用块占主导
    lines = [ln.strip() for ln in s.splitlines() if ln.strip()]
    if lines:
        quoted = sum(1 for ln in lines if ln.startswith(">"))
        if quoted >= max(2, len(lines) // 2 + (len(lines) % 2)):
            return True
    # 大段围栏代码块占主导
    code_blocks = re.findall(r"```[\s\S]*?```", s)
    if code_blocks:
        code_len = sum(len(cb) for cb in code_blocks)
        if code_len >= len(s) * 0.6:
            return True
    # 明确报告抬头
    if any(m in low[:200] for m in _QUOTED_REPORT_MARKERS):
        return True
    return False


def classify_text_candidate(text: str, role: str) -> dict | None:
    """确定性保守分类器：只产候选建议，永不产生 acceptance 或 confirmed。"""
    s = str(text or "").strip()
    if not s or len(s) < 3:
        return None
    low = s.lower()
    if role == "user":
        if is_quoted_or_pasted_content(s):
            return {
                "kind": "proposal",
                "is_quoted_or_pasted": True,
                "confidence_note": "检测到引用/粘贴/代码或报告格式，未自动认定为用户新要求",
            }
        if any(w in low for w in ("可以试试", "试试看", "先试一下", "maybe try", "let's try")):
            return {
                "kind": "proposal",
                "is_quoted_or_pasted": False,
                "confidence_note": "试探性表述，不等同于正式批准或验收",
            }
        if any(w in low for w in ("不要", "必须", "禁止", "严禁", "无需", "改成", "改为", "需要", "请", "要求", "must", "do not", "don't", "never")):
            return {
                "kind": "requirement",
                "is_quoted_or_pasted": False,
                "confidence_note": "自动提取自用户输入，仅作候选，需用户确认后生效",
            }
        return None

    if role == "assistant":
        if any(w in low for w in ("测试通过", "pytest", "passed", "验证通过", "已验证", "校验通过", "build succeeded")):
            return {
                "kind": "verification",
                "is_quoted_or_pasted": False,
                "confidence_note": "AI 提及测试/验证结果，不等同于用户验收，请核对原始输出",
            }
        if any(w in low for w in ("阻塞", "卡住", "无法", "报错", "失败原因", "blocked", "timeout", "403", "401")):
            return {
                "kind": "blocker",
                "is_quoted_or_pasted": False,
                "confidence_note": "AI 提及潜在阻塞或错误（候选）",
            }
        if any(w in low for w in ("行不通", "已失败", "踩坑", "死路", "failed because", "didn't work")):
            return {
                "kind": "failure",
                "is_quoted_or_pasted": False,
                "confidence_note": "AI 提及失败尝试（候选）",
            }
        if any(w in low for w in ("准备部署", "计划部署", "下一步", "建议", "打算", "plan to", "next step")):
            return {
                "kind": "next_step" if any(k in low for k in ("下一步", "next step")) else "proposal",
                "is_quoted_or_pasted": False,
                "confidence_note": "计划/建议表述，不代表已完成",
            }
        if any(w in low for w in ("已经完成", "已完成", "已经部署", "已上线", "已创建", "已修改", "已修复", "已上传")):
            return {
                "kind": "execution_report",
                "is_quoted_or_pasted": False,
                "confidence_note": "AI 汇报完成状态，尚未等同于验证证据或用户验收",
            }
        if any(w in low for w in ("决定", "采用", "方案是", "结论", "we decide")):
            return {
                "kind": "decision",
                "is_quoted_or_pasted": False,
                "confidence_note": "AI 汇总的候选决定，需用户确认",
            }
    return None


def _row_to_item(row: sqlite3.Row, ws_names: dict[str, str] | None = None) -> dict:
    wid = row["workstream_id"] or ""
    return {
        "item_id": row["item_id"],
        "project_id": row["project_id"],
        "workstream_id": wid,
        "workstream_name": (ws_names or {}).get(wid, ""),
        "task_id": row["task_id"] or "",
        "kind": row["kind"],
        "kind_label": KIND_LABELS.get(row["kind"], row["kind"]),
        "content": row["content"],
        "excerpt": row["excerpt"],
        "origin": row["origin"],
        "review_status": row["review_status"],
        "verification_status": row["verification_status"],
        "acceptance_status": row["acceptance_status"],
        "supersedes_id": row["supersedes_id"],
        "superseded_by": row["superseded_by"],
        "source_agent": row["source_agent"],
        "source_snapshot": row["source_snapshot"],
        "source_block": row["source_block"],
        "evidence_refs": json_loads(row["evidence_refs_json"], []),
        "confidence_note": row["confidence_note"],
        "is_quoted_or_pasted": bool(row["is_quoted_or_pasted"]),
        "active": bool(row["active"]),
        "revision": int(row["revision"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "confirmed_at": row["confirmed_at"],
        "confirmed_by": row["confirmed_by"],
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


def _record_progress_event(
    conn: sqlite3.Connection,
    item_id: str,
    project_id: str,
    action: str,
    *,
    actor: str,
    before: dict | None = None,
    after: dict | None = None,
    note: str = "",
) -> int:
    cur = conn.execute(
        "INSERT INTO progress_events(item_id, project_id, action, actor, before_json, after_json, note, created_at)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (
            item_id,
            project_id,
            action,
            actor,
            json_dumps(before or {}),
            json_dumps(after or {}),
            str(note or "").strip()[:500],
            utc_now_iso(),
        ),
    )
    return int(cur.lastrowid)


def verify_evidence_ref(vault: Path, snapshot_id: str, block_idx: int | None = None) -> dict:
    """诚实检查来源快照与消息块是否存在，缺失时明确标记，绝不伪造证据。"""
    sid = str(snapshot_id or "").strip()
    if not sid:
        return {"status": "manual", "exists": False, "detail": "无快照来源（手动或文字记录）"}
    if not re.fullmatch(r"cv_[0-9a-f]{8,64}", sid):
        return {"status": "invalid_ref", "exists": False, "detail": f"无效快照引用: {sid}"}
    p = Path(vault) / "snapshots" / f"{sid}.json"
    if not p.is_file() or p.is_symlink():
        return {"status": "missing_snapshot", "exists": False, "detail": f"来源快照不存在或已清理: {sid}"}
    try:
        import json
        env = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"status": "corrupt", "exists": False, "detail": f"来源快照损坏或不可读: {sid}"}
    blocks = env.get("conversation") if isinstance(env, dict) else None
    if not isinstance(blocks, list):
        return {"status": "corrupt", "exists": False, "detail": f"来源快照缺少对话块列表: {sid}"}
    if block_idx is not None:
        if not (0 <= int(block_idx) < len(blocks)):
            return {"status": "missing_block", "exists": False, "detail": f"快照 {sid} 中不存在块 #{block_idx}"}
    return {"status": "present", "exists": True, "detail": "来源可回溯"}


def add_progress_item(
    vault: Path,
    project_ref: str,
    kind: str,
    content: str,
    *,
    workstream_ref: str = "",
    task_id: str = "",
    excerpt: str = "",
    origin: str = "user",
    review_status: str | None = None,
    verification_status: str = "unverified",
    acceptance_status: str = "pending",
    supersedes_id: str = "",
    source_agent: str = "user",
    source_snapshot: str = "",
    source_block: int | None = None,
    evidence_refs: list[dict] | None = None,
    confidence_note: str = "",
    is_quoted_or_pasted: bool = False,
    actor: str = "user",
) -> dict:
    """新增需求/建议/汇报/验证/验收/决定/阻塞/失败/下一步记录。"""
    k = str(kind or "").strip().lower()
    if k not in PROGRESS_KINDS:
        raise ContinuityError(f"无效信息类型: {kind} (可选: {', '.join(PROGRESS_KINDS)})")
    text = " ".join(str(content or "").strip().split())
    if not text:
        raise ContinuityError("内容不能为空")
    text = text[:2000]

    actor_norm = str(actor or "").strip().lower()
    origin_norm = str(origin or "").strip().lower()
    vs = str(verification_status or "unverified").strip().lower()
    if vs not in VERIFICATION_STATUSES:
        raise ContinuityError(f"无效验证状态: {verification_status}")
    acs = str(acceptance_status or "pending").strip().lower()
    if acs not in ACCEPTANCE_STATUSES:
        raise ContinuityError(f"无效验收状态: {acceptance_status}")
    rs_in = str(review_status).strip().lower() if review_status is not None and str(review_status).strip() else None

    is_user = (actor_norm == "user" and origin_norm == "user")
    if not is_user:
        if k == "acceptance":
            raise UserConfirmedProtectedError("AI 或自动提取无权创建用户验收记录")
        if rs_in == "confirmed":
            raise UserConfirmedProtectedError("AI 或自动提取只能创建候选记录 (candidate)，需用户显式确认")
        if acs == "accepted":
            raise UserConfirmedProtectedError("AI 或自动提取无权标记用户验收通过")
        if vs == "verified":
            raise UserConfirmedProtectedError("AI 或自动提取无权直接标记已验证")
        rs = "candidate"
    else:
        rs = rs_in or "confirmed"
        if rs not in REVIEW_STATUSES:
            raise ContinuityError(f"无效审核状态: {rs}")
        if k == "acceptance" and acs == "pending":
            acs = "accepted"
        if k == "verification" and vs == "unverified":
            vs = "verified"
    verification_status = vs
    acceptance_status = acs
    origin = origin_norm or "user"

    proj = materialize_project(vault, project_ref)
    pid = proj["project_id"]
    ts = utc_now_iso()
    iid = new_id("prg")
    refs = evidence_refs if isinstance(evidence_refs, list) else []
    if source_snapshot and not any((r or {}).get("snapshot_id") == source_snapshot and (r or {}).get("block") == source_block for r in refs if isinstance(r, dict)):
        refs = [{"snapshot_id": source_snapshot, "block": source_block, "note": "来源"}] + list(refs)

    conn = open_rw(vault)
    try:
        ws_id = resolve_workstream_id(conn, pid, workstream_ref) if workstream_ref else ""
        sup_id = str(supersedes_id or "").strip()
        conn.execute("BEGIN")
        try:
            if sup_id:
                old = conn.execute("SELECT * FROM progress_items WHERE item_id=? AND project_id=?", (sup_id, pid)).fetchone()
                if not old:
                    raise ContinuityError(f"未找到待替代的历史记录: {sup_id}")
                if not is_user and old["review_status"] == "confirmed":
                    raise UserConfirmedProtectedError("AI 无权替代用户已确认的要求或决定")
                conn.execute(
                    "UPDATE progress_items SET review_status='superseded', superseded_by=?, revision=revision+1, updated_at=?"
                    " WHERE item_id=?",
                    (iid, ts, sup_id),
                )
                _record_progress_event(
                    conn, sup_id, pid, "superseded",
                    actor=actor,
                    before={"review_status": old["review_status"], "superseded_by": old["superseded_by"]},
                    after={"review_status": "superseded", "superseded_by": iid},
                    note="被新记录替代",
                )
            conn.execute(
                "INSERT INTO progress_items(item_id, project_id, workstream_id, task_id, kind, content, excerpt,"
                " origin, review_status, verification_status, acceptance_status, supersedes_id, superseded_by,"
                " source_agent, source_snapshot, source_block, evidence_refs_json, confidence_note,"
                " is_quoted_or_pasted, dedup_key, active, revision, created_at, updated_at, confirmed_at, confirmed_by)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?, '', ?,?,?,?,?,?, '', 1, 1, ?,?,?,?)",
                (
                    iid, pid, ws_id, str(task_id or "").strip(), k, text, str(excerpt or "")[:800],
                    origin, rs, verification_status, acceptance_status, sup_id,
                    str(source_agent or actor)[:60], str(source_snapshot or "").strip(), source_block,
                    json_dumps(refs[:30]), str(confidence_note or "").strip()[:300],
                    1 if is_quoted_or_pasted else 0, ts, ts,
                    ts if rs == "confirmed" else "",
                    actor if rs == "confirmed" else "",
                ),
            )
            _record_progress_event(
                conn, iid, pid, "create",
                actor=actor, after={"kind": k, "review_status": rs, "content": text[:160]},
            )
            if task_id:
                conn.execute(
                    "INSERT OR IGNORE INTO task_requirement_links(task_id, item_id, created_at, created_by) VALUES(?,?,?,?)",
                    (str(task_id).strip(), iid, ts, actor),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        row = conn.execute("SELECT * FROM progress_items WHERE item_id=?", (iid,)).fetchone()
        return _row_to_item(row, _ws_name_map(conn, pid))
    finally:
        conn.close()


def review_progress_item(
    vault: Path,
    item_id: str,
    action: str,
    *,
    note: str = "",
    verification_status: str | None = None,
    acceptance_status: str | None = None,
    actor: str = "user",
) -> dict:
    """用户审核/驳回/回退错误确认/标记验证或验收状态；保留完整操作历史。"""
    if str(actor or "").strip().lower() != "user":
        raise UserConfirmedProtectedError("仅用户本人可以确认、驳回、回退或验收记录")
    act = str(action or "").strip().lower()
    if act not in ("confirm", "reject", "revert", "set_verification", "set_acceptance"):
        raise ContinuityError(f"无效审核动作: {action}")
    ts = utc_now_iso()
    conn = open_rw(vault)
    try:
        row = conn.execute("SELECT * FROM progress_items WHERE item_id=?", (item_id,)).fetchone()
        if not row:
            raise ContinuityError(f"未找到记录: {item_id}")
        before = {
            "review_status": row["review_status"],
            "verification_status": row["verification_status"],
            "acceptance_status": row["acceptance_status"],
            "confirmed_at": row["confirmed_at"],
            "confirmed_by": row["confirmed_by"],
        }
        new_rs = row["review_status"]
        new_vs = row["verification_status"]
        new_as = row["acceptance_status"]
        conf_at = row["confirmed_at"]
        conf_by = row["confirmed_by"]
        if act == "confirm":
            new_rs = "confirmed"
            conf_at, conf_by = ts, actor
            if row["kind"] == "acceptance":
                new_as = "accepted"
        elif act == "reject":
            new_rs = "rejected"
            conf_at, conf_by = ts, actor
            if row["kind"] == "acceptance":
                new_as = "rejected"
        elif act == "revert":
            # 回退错误确认或审核状态到上一条事件之前的状态（默认回到 candidate）
            prev_ev = conn.execute(
                "SELECT before_json FROM progress_events WHERE item_id=? AND action IN ('confirm','reject','set_verification','set_acceptance','superseded')"
                " ORDER BY event_id DESC LIMIT 1",
                (item_id,),
            ).fetchone()
            prev = json_loads(prev_ev["before_json"], {}) if prev_ev else {}
            new_rs = str(prev.get("review_status") or "candidate")
            new_vs = str(prev.get("verification_status") or "unverified")
            new_as = str(prev.get("acceptance_status") or "pending")
            conf_at = str(prev.get("confirmed_at") or "")
            conf_by = str(prev.get("confirmed_by") or "")
        elif act == "set_verification":
            vs = str(verification_status or "").strip().lower()
            if vs not in VERIFICATION_STATUSES:
                raise ContinuityError(f"无效验证状态: {verification_status}")
            new_vs = vs
        elif act == "set_acceptance":
            acs = str(acceptance_status or "").strip().lower()
            if acs not in ACCEPTANCE_STATUSES:
                raise ContinuityError(f"无效验收状态: {acceptance_status}")
            new_as = acs

        after = {
            "review_status": new_rs,
            "verification_status": new_vs,
            "acceptance_status": new_as,
            "confirmed_at": conf_at,
            "confirmed_by": conf_by,
        }
        conn.execute(
            "UPDATE progress_items SET review_status=?, verification_status=?, acceptance_status=?,"
            " confirmed_at=?, confirmed_by=?, revision=revision+1, updated_at=? WHERE item_id=?",
            (new_rs, new_vs, new_as, conf_at, conf_by, ts, item_id),
        )
        _record_progress_event(conn, item_id, row["project_id"], act, actor=actor, before=before, after=after, note=note)
        conn.commit()
        updated = conn.execute("SELECT * FROM progress_items WHERE item_id=?", (item_id,)).fetchone()
        return _row_to_item(updated, _ws_name_map(conn, updated["project_id"]))
    finally:
        conn.close()


def list_progress_items(
    vault: Path,
    *,
    project_ref: str,
    workstream_ref: str | None = None,
    kinds: list[str] | None = None,
    review_status: str | None = None,
    include_superseded: bool = False,
    include_rejected: bool = False,
    limit: int = 100,
) -> list[dict]:
    proj = resolve_project_scope(vault, project_ref, read_only=True)
    conn = open_ro(vault)
    if conn is None:
        return []
    try:
        if not has_continuity_tables(conn):
            return []
        conds = ["project_id=?", "active=1"]
        params: list[Any] = [proj["project_id"]]
        if workstream_ref:
            ws_id = resolve_workstream_id(conn, proj["project_id"], workstream_ref)
            conds.append("workstream_id=?")
            params.append(ws_id)
        if kinds:
            clean_k = [k.strip().lower() for k in kinds if k.strip()]
            for k in clean_k:
                if k not in PROGRESS_KINDS:
                    raise ContinuityError(f"无效信息类型: {k}")
            ph = ",".join("?" * len(clean_k))
            conds.append(f"kind IN ({ph})")
            params.extend(clean_k)
        if review_status:
            rs = str(review_status).strip().lower()
            if rs not in REVIEW_STATUSES:
                raise ContinuityError(f"无效审核状态: {rs}")
            conds.append("review_status=?")
            params.append(rs)
        else:
            excluded = []
            if not include_superseded:
                excluded.append("'superseded'")
            if not include_rejected:
                excluded.append("'rejected'")
            if excluded:
                conds.append(f"review_status NOT IN ({','.join(excluded)})")
        lim = max(1, min(int(limit or 100), 300))
        rows = conn.execute(
            f"SELECT * FROM progress_items WHERE {' AND '.join(conds)} ORDER BY updated_at DESC, item_id DESC LIMIT ?",
            [*params, lim],
        ).fetchall()
        ws_names = _ws_name_map(conn, proj["project_id"])
        return [_row_to_item(r, ws_names) for r in rows]
    finally:
        conn.close()


def get_progress_history(vault: Path, item_id: str, *, limit: int = 50) -> list[dict]:
    conn = open_ro(vault)
    if conn is None:
        return []
    try:
        if not has_continuity_tables(conn):
            return []
        rows = conn.execute(
            "SELECT * FROM progress_events WHERE item_id=? ORDER BY event_id DESC LIMIT ?",
            (str(item_id or "").strip(), max(1, min(int(limit or 50), 200))),
        ).fetchall()
        return [
            {
                "event_id": r["event_id"],
                "item_id": r["item_id"],
                "project_id": r["project_id"],
                "action": r["action"],
                "actor": r["actor"],
                "before": json_loads(r["before_json"], {}),
                "after": json_loads(r["after_json"], {}),
                "note": r["note"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    finally:
        conn.close()


def extract_progress_candidates(
    vault: Path,
    project_ref: str,
    *,
    workstream_ref: str = "",
    limit_snapshots: int = 5,
    rebuild_auto: bool = False,
) -> dict:
    """增量从项目最近叶子快照提取候选进度项 (绝不覆盖用户确认/手动内容)。"""
    from cv_export import load_snapshot, redact_secrets

    proj = materialize_project(vault, project_ref)
    pid = proj["project_id"]
    norm_paths = set(project_norm_paths(proj))
    if not norm_paths:
        return {"project_id": pid, "scanned": 0, "added": 0, "skipped_existing": 0}

    # 从 SQLite 仅定位最近 N 个叶子快照 ID (不扫描全部 JSON!)
    from cv_continuity_db import normalize_path
    conn = open_rw(vault)
    try:
        ws_id = resolve_workstream_id(conn, pid, workstream_ref) if workstream_ref else ""
        if rebuild_auto:
            # 安全重建派生层: 只清理 origin='auto' 且仍为 candidate 的未确认项!
            conn.execute(
                "DELETE FROM progress_items WHERE project_id=? AND origin='auto' AND review_status='candidate'",
                (pid,),
            )
            conn.commit()
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "snapshots" not in tables:
            return {"project_id": pid, "scanned": 0, "added": 0, "skipped_existing": 0}
        snap_rows = conn.execute(
            "SELECT id, agent, cwd, created_at, parent_snapshot, COALESCE(parent_session_ref,'') AS p_sref"
            " FROM snapshots WHERE cwd IS NOT NULL AND cwd != '' ORDER BY created_at DESC"
        ).fetchall()
        parents = {r["parent_snapshot"] for r in snap_rows if r["parent_snapshot"]}
        targets = []
        for r in snap_rows:
            if r["id"] in parents or r["p_sref"]:
                continue
            if normalize_path(r["cwd"]) in norm_paths:
                targets.append(r)
                if len(targets) >= max(1, min(int(limit_snapshots or 5), 20)):
                    break

        added = 0
        skipped = 0
        ts = utc_now_iso()
        for sr in targets:
            sid = sr["id"]
            try:
                env = load_snapshot(vault, sid)
            except Exception:
                continue
            blocks = env.get("conversation") if isinstance(env, dict) else None
            if not isinstance(blocks, list):
                continue
            agent = str(sr["agent"] or "agent")
            # 只检查末尾 20 块，避免大对话噪音淹没
            start_i = max(0, len(blocks) - 20)
            for idx in range(start_i, len(blocks)):
                b = blocks[idx]
                if not isinstance(b, dict) or b.get("type") not in ("text", "agent_message"):
                    continue
                role = "assistant" if b["type"] == "agent_message" else b.get("role")
                if role not in ("user", "assistant"):
                    continue
                raw_txt = str(b.get("content") or "").strip()
                if not raw_txt:
                    continue
                info = classify_text_candidate(raw_txt, role)
                if not info:
                    continue
                clean = " ".join(redact_secrets(raw_txt)[0].split())
                excerpt = clean[:480]
                dedup_raw = f"{sid}:{idx}:{info['kind']}"
                dedup_key = "auto:" + hashlib.sha256(dedup_raw.encode("utf-8")).hexdigest()[:24]
                exists = conn.execute(
                    "SELECT 1 FROM progress_items WHERE project_id=? AND dedup_key=? AND active=1",
                    (pid, dedup_key),
                ).fetchone()
                if exists:
                    skipped += 1
                    continue
                iid = new_id("prg")
                conn.execute(
                    "INSERT INTO progress_items(item_id, project_id, workstream_id, task_id, kind, content, excerpt,"
                    " origin, review_status, verification_status, acceptance_status, supersedes_id, superseded_by,"
                    " source_agent, source_snapshot, source_block, evidence_refs_json, confidence_note,"
                    " is_quoted_or_pasted, dedup_key, active, revision, created_at, updated_at, confirmed_at, confirmed_by)"
                    " VALUES(?,?,?,'',?,?,?,'auto','candidate','unverified','pending','','',?,?,?,?,?,?,?,1,1,?,?,'','')",
                    (
                        iid, pid, ws_id, info["kind"], excerpt[:320], excerpt,
                        agent, sid, idx, json_dumps([{"snapshot_id": sid, "block": idx, "note": "自动候选提取"}]),
                        info["confidence_note"], 1 if info["is_quoted_or_pasted"] else 0, dedup_key, ts, ts,
                    ),
                )
                added += 1
        conn.commit()
        return {"project_id": pid, "scanned": len(targets), "added": added, "skipped_existing": skipped}
    finally:
        conn.close()
