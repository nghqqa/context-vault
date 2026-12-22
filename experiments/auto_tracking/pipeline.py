"""Context Vault v0.20.0 (Phase 1 PoC) — 增量事件管道、冲突检测、撤销栈与模拟第三层契约.

完全隔离于正式 vault.db (仅写入传入的独立实验 SQLite 路径或 :memory:)。
实现:
  - 增量游标 (autotrack_cursors): 支持 parent_snapshot 血缘去重, 避免重复扫描已处理块。
  - 幂等事件写入 (work_events): 同一消息重放/重新同步新增重复行恒为 0。
  - 冲突检测: AI 文本声称完成/测试通过 vs 结构化工具返回失败 -> CONFLICT_UNVERIFIED_COMPLETION。
  - 多 AI 并行报告保留: 不同 Agent 对同一任务汇报均独立挂接并留存分歧。
  - 暂停工作线保护: 绝不因自动规则将 paused 工作线/任务恢复为 in_progress。
  - 用户确认保护: user_confirmed 任务与 acceptance 状态严禁自动覆写。
  - 完整撤销栈 (undo_log): 每次自动变更记录 before/after, 一键撤销。
  - 第三层可选语义分析器抽象协议 (NullSemanticAnalyzer / MockBudgetedSemanticAnalyzer, 零联网零收费)。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from typing import Any, Protocol

from extractor import compute_message_uid, extract_events_from_message
from matcher import attribute_workstream, match_event_to_task, normalize_title
from schema import (
    AUTOMATION_MODES,
    EVENT_LABELS_ZH,
    EXTRACTOR_VERSION,
    REQUIRES_USER_CONFIRM_EVENTS,
    RawMessage,
    SemanticAnalysisResult,
    WorkEvent,
)

POC_DDL = """
CREATE TABLE IF NOT EXISTS projects(
  project_id TEXT PRIMARY KEY,
  display_name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS workstreams(
  workstream_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  aliases_json TEXT NOT NULL DEFAULT '[]',
  keywords_json TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS tasks(
  task_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  workstream_id TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'todo',
  verification_status TEXT NOT NULL DEFAULT 'unverified',
  acceptance_status TEXT NOT NULL DEFAULT 'pending',
  user_confirmed INTEGER NOT NULL DEFAULT 0,
  origin TEXT NOT NULL DEFAULT 'user_direct',
  source_agent TEXT NOT NULL DEFAULT 'user',
  source_snapshot TEXT NOT NULL DEFAULT '',
  source_block INTEGER,
  evidence_refs_json TEXT NOT NULL DEFAULT '[]',
  session_refs_json TEXT NOT NULL DEFAULT '[]',
  agent_reports_json TEXT NOT NULL DEFAULT '[]',
  archived INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS work_events(
  event_id TEXT PRIMARY KEY,
  idempotency_key TEXT NOT NULL UNIQUE,
  message_uid TEXT NOT NULL,
  project_id TEXT NOT NULL,
  workstream_id TEXT NOT NULL DEFAULT '',
  workstream_basis TEXT NOT NULL DEFAULT '',
  session_ref TEXT NOT NULL,
  snapshot_id TEXT NOT NULL,
  block_idx INTEGER NOT NULL,
  clause_idx INTEGER NOT NULL,
  agent TEXT NOT NULL,
  ts TEXT NOT NULL,
  event_type TEXT NOT NULL,
  origin TEXT NOT NULL,
  summary TEXT NOT NULL,
  excerpt TEXT NOT NULL,
  confidence REAL NOT NULL,
  confidence_band TEXT NOT NULL,
  reasons_json TEXT NOT NULL,
  is_quoted_or_pasted INTEGER NOT NULL DEFAULT 0,
  is_text_claim_only INTEGER NOT NULL DEFAULT 0,
  suggested_exec_status TEXT,
  verification_status TEXT NOT NULL DEFAULT 'unverified',
  review_status TEXT NOT NULL DEFAULT 'pending',
  acceptance_status TEXT NOT NULL DEFAULT 'pending',
  matched_task_id TEXT NOT NULL DEFAULT '',
  match_action TEXT NOT NULL DEFAULT 'none',
  match_score REAL NOT NULL DEFAULT 0,
  match_reasons_json TEXT NOT NULL DEFAULT '[]',
  conflict_flags_json TEXT NOT NULL DEFAULT '[]',
  supersedes_event_id TEXT NOT NULL DEFAULT '',
  extractor_version TEXT NOT NULL,
  raw_flags_json TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_we_proj_ts ON work_events(project_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_we_task ON work_events(matched_task_id);
CREATE TABLE IF NOT EXISTS autotrack_cursors(
  snapshot_id TEXT PRIMARY KEY,
  session_ref TEXT NOT NULL,
  parent_snapshot TEXT NOT NULL DEFAULT '',
  last_block_idx INTEGER NOT NULL DEFAULT -1,
  seen_uids_json TEXT NOT NULL DEFAULT '[]',
  extractor_version TEXT NOT NULL,
  processed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attribution_corrections(
  corr_key TEXT PRIMARY KEY,
  workstream_id TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS undo_log(
  undo_id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id TEXT NOT NULL,
  action TEXT NOT NULL,
  target_kind TEXT NOT NULL,
  target_id TEXT NOT NULL,
  before_json TEXT NOT NULL,
  after_json TEXT NOT NULL,
  label TEXT NOT NULL,
  undone INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings(
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""


# ---------------- 第三层: 可选语义分析抽象接口 (本阶段仅 Mock, 零联网零收费) ----------------

class SemanticAnalyzer(Protocol):
    name: str
    def analyze(
        self,
        message_text: str,
        role: str,
        candidate_tasks: list[dict[str, Any]],
        *,
        privacy_redacted: bool = True,
    ) -> SemanticAnalysisResult: ...


class NullSemanticAnalyzer:
    name = "none (pure-local-rules)"
    def analyze(self, message_text: str, role: str, candidate_tasks: list[dict[str, Any]], *, privacy_redacted: bool = True) -> SemanticAnalysisResult:
        return SemanticAnalysisResult(
            event_type=None, related_task_id=None, confidence=0.0,
            rationale="未配置语义模型，使用纯本地规则结果", provider=self.name,
        )


class MockBudgetedSemanticAnalyzer:
    """模拟“仅在规则不确定时触发、带本地缓存与预算上限”的第三层接口 (不发起任何网络请求)."""
    name = "mock-uncertainty-gated"
    def __init__(self, max_calls: int = 20):
        self.max_calls = max_calls
        self.calls = 0
        self.cache: dict[str, SemanticAnalysisResult] = {}

    def analyze(self, message_text: str, role: str, candidate_tasks: list[dict[str, Any]], *, privacy_redacted: bool = True) -> SemanticAnalysisResult:
        key = hashlib.sha256(f"{role}|{message_text[:120]}".encode("utf-8")).hexdigest()[:16]
        if key in self.cache:
            hit = self.cache[key]
            return SemanticAnalysisResult(
                hit.event_type, hit.related_task_id, hit.confidence,
                hit.rationale + " (命中本地缓存)", self.name, used_cache=True, estimated_tokens=0,
            )
        if self.calls >= self.max_calls:
            return SemanticAnalysisResult(None, None, 0.0, "已达本轮预算上限，回退到本地规则", self.name)
        self.calls += 1
        res = SemanticAnalysisResult(
            event_type=None, related_task_id=None, confidence=0.5,
            rationale="Mock 接口（Phase 1 不调用外部或收费模型）",
            provider=self.name, estimated_tokens=max(40, len(message_text) // 4),
        )
        self.cache[key] = res
        return res


@dataclass
class PipelineStats:
    processed_messages: int = 0
    skipped_cursor_messages: int = 0
    events_added: int = 0
    events_deduped: int = 0
    tasks_auto_created: int = 0
    tasks_auto_linked: int = 0
    conflicts_detected: int = 0
    elapsed_ms: float = 0.0
    unauthorized_acceptances: int = 0
    unauthorized_resumes: int = 0


class AutoTrackPipeline:
    """隔离的自动工作追踪 PoC 管道。"""

    def __init__(
        self,
        db_path: str = ":memory:",
        *,
        mode: str = "assisted",
        semantic_analyzer: SemanticAnalyzer | None = None,
    ):
        self.conn = sqlite3.connect(db_path, timeout=10, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(POC_DDL)
        self.mode = mode if mode in AUTOMATION_MODES else "assisted"
        self.semantic = semantic_analyzer or NullSemanticAnalyzer()
        self.cwd_to_ws: dict[str, str] = {}
        self.session_to_ws: dict[str, str] = {}
        self._last_active_task_by_session: dict[str, str] = {}
        self._seen_global_uids: set[str] = set()
        self.conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('mode', ?)", (self.mode,))
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def set_mode(self, mode: str) -> None:
        if mode not in AUTOMATION_MODES:
            raise ValueError(f"无效模式: {mode}")
        self.mode = mode
        self.conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('mode', ?)", (mode,))
        self.conn.commit()

    def seed_project(
        self,
        project_id: str,
        display_name: str,
        *,
        status: str = "active",
        workstreams: list[dict[str, Any]] | None = None,
        cwd_map: dict[str, str] | None = None,
    ) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO projects(project_id, display_name, status) VALUES(?,?,?)",
            (project_id, display_name, status),
        )
        for w in workstreams or []:
            self.conn.execute(
                "INSERT OR REPLACE INTO workstreams(workstream_id, project_id, name, status, aliases_json, keywords_json)"
                " VALUES(?,?,?,?,?,?)",
                (
                    w["workstream_id"], project_id, w["name"], w.get("status", "active"),
                    json.dumps(w.get("aliases") or [], ensure_ascii=False),
                    json.dumps(w.get("keywords") or [], ensure_ascii=False),
                ),
            )
        for cwd, wid in (cwd_map or {}).items():
            norm = str(cwd).strip().replace("\\", "/")
            if len(norm) >= 2 and norm[1] == ":":
                norm = norm.casefold()
            self.cwd_to_ws[norm.rstrip("/")] = wid
        self.conn.commit()

    def seed_task(
        self,
        task_id: str,
        project_id: str,
        title: str,
        *,
        workstream_id: str = "",
        description: str = "",
        status: str = "todo",
        verification_status: str = "unverified",
        acceptance_status: str = "pending",
        user_confirmed: bool = False,
        origin: str = "user_direct",
        source_agent: str = "user",
        updated_at: str = "",
    ) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO tasks(task_id, project_id, workstream_id, title, description, status,"
            " verification_status, acceptance_status, user_confirmed, origin, source_agent, updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                task_id, project_id, workstream_id, title, description, status,
                verification_status, acceptance_status, 1 if user_confirmed else 0,
                origin, source_agent, updated_at,
            ),
        )
        self.conn.commit()

    def _project_workstreams(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM workstreams WHERE project_id=?", (project_id,)
        ).fetchall()
        return [
            {
                "workstream_id": r["workstream_id"],
                "project_id": r["project_id"],
                "name": r["name"],
                "status": r["status"],
                "aliases": json.loads(r["aliases_json"] or "[]"),
                "keywords": json.loads(r["keywords_json"] or "[]"),
            }
            for r in rows
        ]

    def _project_tasks(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM tasks WHERE project_id=? AND archived=0", (project_id,)).fetchall()
        return [
            {
                "task_id": r["task_id"],
                "project_id": r["project_id"],
                "workstream_id": r["workstream_id"],
                "title": r["title"],
                "description": r["description"],
                "status": r["status"],
                "verification_status": r["verification_status"],
                "acceptance_status": r["acceptance_status"],
                "user_confirmed": bool(r["user_confirmed"]),
                "origin": r["origin"],
                "source_agent": r["source_agent"],
                "source_snapshot": r["source_snapshot"],
                "source_block": r["source_block"],
                "evidence_refs": json.loads(r["evidence_refs_json"] or "[]"),
                "session_refs": json.loads(r["session_refs_json"] or "[]"),
                "agent_reports": json.loads(r["agent_reports_json"] or "[]"),
                "archived": bool(r["archived"]),
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def _user_corrections(self) -> dict[str, str]:
        return {
            r["corr_key"]: r["workstream_id"]
            for r in self.conn.execute("SELECT corr_key, workstream_id FROM attribution_corrections").fetchall()
        }

    def _log_undo(self, project_id: str, action: str, target_kind: str, target_id: str, before: dict, after: dict, label: str, ts: str) -> int:
        cur = self.conn.execute(
            "INSERT INTO undo_log(project_id, action, target_kind, target_id, before_json, after_json, label, undone, created_at)"
            " VALUES(?,?,?,?,?,?,?,0,?)",
            (
                project_id, action, target_kind, target_id,
                json.dumps(before, ensure_ascii=False),
                json.dumps(after, ensure_ascii=False),
                label[:160], ts,
            ),
        )
        return int(cur.lastrowid)

    def ingest_messages(self, messages: list[RawMessage], *, is_trusted_mcp: bool = False) -> tuple[list[WorkEvent], PipelineStats]:
        """增量处理消息列表: 手动模式下直接旁路 (零分析、零副作用)。"""
        t0 = time.perf_counter()
        stats = PipelineStats()
        if self.mode == "manual":
            stats.elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return [], stats

        emitted: list[WorkEvent] = []
        corrections = self._user_corrections()
        ws_cache: dict[str, list[dict[str, Any]]] = {}

        # 按快照载入既有游标及父快照已见指纹, 解决 parent→child 快照重复内容
        parent_seen_cache: dict[str, set[str]] = {}
        snap_seen_updates: dict[str, tuple[str, str, int, set[str]]] = {}

        for msg in messages:
            sid = msg.snapshot_id
            if sid not in snap_seen_updates:
                cur_row = self.conn.execute(
                    "SELECT last_block_idx, seen_uids_json FROM autotrack_cursors WHERE snapshot_id=?",
                    (sid,),
                ).fetchone()
                seen_set: set[str] = set(json.loads(cur_row["seen_uids_json"] or "[]")) if cur_row else set()
                last_blk = int(cur_row["last_block_idx"]) if cur_row else -1
                if msg.parent_snapshot:
                    if msg.parent_snapshot not in parent_seen_cache:
                        prow = self.conn.execute(
                            "SELECT seen_uids_json FROM autotrack_cursors WHERE snapshot_id=?",
                            (msg.parent_snapshot,),
                        ).fetchone()
                        parent_seen_cache[msg.parent_snapshot] = set(json.loads(prow["seen_uids_json"] or "[]")) if prow else set()
                    seen_set |= parent_seen_cache[msg.parent_snapshot]
                snap_seen_updates[sid] = (msg.session_ref, msg.parent_snapshot, last_blk, seen_set)

            s_ref, p_snap, last_blk, seen_set = snap_seen_updates[sid]
            m_uid = compute_message_uid(msg)

            # 增量去重: 同快照已扫过或父快照血缘中已存在完全相同的 (session_ref:block_idx:fingerprint)
            if m_uid in seen_set or m_uid in self._seen_global_uids:
                stats.skipped_cursor_messages += 1
                continue

            seen_set.add(m_uid)
            self._seen_global_uids.add(m_uid)
            snap_seen_updates[sid] = (s_ref, p_snap, max(last_blk, msg.block_idx), seen_set)
            stats.processed_messages += 1

            raw_events, _diag = extract_events_from_message(msg)
            if not raw_events:
                continue

            if msg.project_id not in ws_cache:
                ws_cache[msg.project_id] = self._project_workstreams(msg.project_id)
            proj_ws = ws_cache[msg.project_id]
            ws_status_map = {w["workstream_id"]: w["status"] for w in proj_ws}
            proj_row = self.conn.execute("SELECT status FROM projects WHERE project_id=?", (msg.project_id,)).fetchone()
            proj_paused = bool(proj_row and proj_row["status"] == "paused")

            for ev in raw_events:
                # 幂等键检查
                dup = self.conn.execute(
                    "SELECT 1 FROM work_events WHERE idempotency_key=?", (ev.idempotency_key,)
                ).fetchone()
                if dup:
                    stats.events_deduped += 1
                    continue

                # 任务匹配 (严格项目隔离)
                tasks = self._project_tasks(ev.project_id)

                # 先按目录/会话/显式参数初步归属工作线 (辅助匹配)
                init_ws, init_basis = attribute_workstream(
                    ev, cwd=msg.cwd, project_workstreams=proj_ws,
                    cwd_to_ws=self.cwd_to_ws, session_to_ws=self.session_to_ws,
                    user_corrections=corrections, explicit_ws=msg.explicit_workstream,
                    is_trusted_mcp=is_trusted_mcp,
                )
                ev.workstream_id, ev.workstream_basis = init_ws, init_basis

                tid, match_act, m_score, m_reasons = match_event_to_task(
                    ev, tasks, last_active_task_by_session=self._last_active_task_by_session,
                )
                ev.matched_task_id = tid
                ev.match_action = match_act
                ev.match_score = m_score
                ev.match_reasons = m_reasons

                # 若任务已明确工作线且事件此前未归属, 继承任务工作线 (§9 #4)
                if tid and not ev.workstream_id:
                    t_obj = next((x for x in tasks if x["task_id"] == tid), None)
                    if t_obj and t_obj.get("workstream_id"):
                        ev.workstream_id = t_obj["workstream_id"]
                        ev.workstream_basis = "继承已关联任务的工作线"
                if ev.workstream_id:
                    self.session_to_ws.setdefault(ev.session_ref, ev.workstream_id)

                # 检测需求反转 -> 查找历史同类要求并标为关联替代候选
                if ev.event_type in ("requirement_changed", "requirement_retracted"):
                    prev_req = self.conn.execute(
                        "SELECT event_id, excerpt FROM work_events"
                        " WHERE project_id=? AND event_type IN ('requirement_added','requirement_changed')"
                        " AND review_status != 'rejected' ORDER BY ts DESC, rowid DESC LIMIT 5",
                        (ev.project_id,),
                    ).fetchall()
                    for pr in prev_req:
                        # 简易主题词交集 (如 "账号登录" / "login")
                        if any(kw in (ev.excerpt or "").casefold() and kw in (pr["excerpt"] or "").casefold()
                               for kw in ("账号", "登录", "注册", "login", "account", "auth", "sqlite", "暗色", "主题", "短信", "离线")):
                            ev.supersedes_event_id = pr["event_id"]
                            ev.reasons.append(f"疑似替代历史要求 {pr['event_id']}")
                            break

                # 检测 AI 文本完成声称 vs 结构化工具失败冲突 (§12 场景 7)
                if ev.event_type == "completion_reported" and ev.is_text_claim_only:
                    recent_fail = self.conn.execute(
                        "SELECT event_id, summary FROM work_events"
                        " WHERE project_id=? AND session_ref=? AND origin='tool_structured'"
                        " AND verification_status='failed' ORDER BY rowid DESC LIMIT 1",
                        (ev.project_id, ev.session_ref),
                    ).fetchone()
                    if recent_fail:
                        ev.conflict_flags.append("CONFLICT_UNVERIFIED_COMPLETION")
                        ev.reasons.append(f"冲突：AI 声称完成/通过，但结构化工具结果 {recent_fail['event_id']} 为失败")
                        stats.conflicts_detected += 1

                # 反向冲突: 先有 AI 声称完成, 后出现结构化工具失败
                if ev.origin == "tool_structured" and ev.verification_status == "failed":
                    prev_claim = self.conn.execute(
                        "SELECT event_id FROM work_events"
                        " WHERE project_id=? AND session_ref=? AND event_type='completion_reported'"
                        " AND is_text_claim_only=1 ORDER BY rowid DESC LIMIT 1",
                        (ev.project_id, ev.session_ref),
                    ).fetchone()
                    if prev_claim:
                        ev.conflict_flags.append("CONFLICT_TOOL_REFUTES_CLAIM")
                        ev.reasons.append(f"工具失败推翻了此前 AI 完成声明 {prev_claim['event_id']}")
                        self.conn.execute(
                            "UPDATE work_events SET conflict_flags_json=? WHERE event_id=?",
                            (json.dumps(["CONFLICT_UNVERIFIED_COMPLETION"]), prev_claim["event_id"]),
                        )
                        stats.conflicts_detected += 1

                # 暂停工作线 / 项目保护
                target_ws_paused = bool(ev.workstream_id and ws_status_map.get(ev.workstream_id) == "paused")
                if (proj_paused or target_ws_paused) and ev.event_type in ("task_started", "task_progressed", "task_resumed"):
                    ev.conflict_flags.append("PAUSED_SCOPE_PROTECTED")
                    ev.reasons.append("目标项目或工作线已暂停，禁止自动恢复为进行中")

                # 写入 work_events (永远保持 acceptance_status='pending', review_status='pending'!)
                self.conn.execute(
                    "INSERT INTO work_events(event_id, idempotency_key, message_uid, project_id, workstream_id,"
                    " workstream_basis, session_ref, snapshot_id, block_idx, clause_idx, agent, ts, event_type,"
                    " origin, summary, excerpt, confidence, confidence_band, reasons_json, is_quoted_or_pasted,"
                    " is_text_claim_only, suggested_exec_status, verification_status, review_status, acceptance_status,"
                    " matched_task_id, match_action, match_score, match_reasons_json, conflict_flags_json,"
                    " supersedes_event_id, extractor_version, raw_flags_json)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        ev.event_id, ev.idempotency_key, ev.message_uid, ev.project_id, ev.workstream_id,
                        ev.workstream_basis, ev.session_ref, ev.snapshot_id, ev.block_idx, ev.clause_idx,
                        ev.agent, ev.ts, ev.event_type, ev.origin, ev.summary, ev.excerpt, ev.confidence,
                        ev.confidence_band, json.dumps(ev.reasons, ensure_ascii=False),
                        1 if ev.is_quoted_or_pasted else 0, 1 if ev.is_text_claim_only else 0,
                        ev.suggested_exec_status, ev.verification_status, "pending", "pending",
                        ev.matched_task_id, ev.match_action, ev.match_score,
                        json.dumps(ev.match_reasons, ensure_ascii=False),
                        json.dumps(ev.conflict_flags, ensure_ascii=False),
                        ev.supersedes_event_id, ev.extractor_version, json.dumps(ev.raw_flags, ensure_ascii=False),
                    ),
                )
                stats.events_added += 1

                # 更新活动任务追踪 & 在 auto_organize 模式下执行有限可逆整理
                if tid and match_act == "auto_link":
                    self._last_active_task_by_session[ev.session_ref] = tid
                    self._apply_auto_link(ev, tid, stats, target_ws_paused or proj_paused)
                elif self.mode == "auto_organize" and match_act == "new_task_candidate" and ev.event_type == "task_requested" and ev.confidence_band == "high":
                    # 高置信新任务在 auto_organize 模式下自动创建为未确认待办 (可一键撤销)
                    new_tid = self._auto_create_task(ev, stats)
                    if new_tid:
                        self._last_active_task_by_session[ev.session_ref] = new_tid
                        ev.matched_task_id = new_tid
                        ev.match_action = "auto_created"

                # 规则不确定时仅触发 Mock 第三层接口 (零网络, 仅记录演示)
                if ev.confidence_band == "medium" and ev.match_action == "candidate_link":
                    _ = self.semantic.analyze(ev.excerpt, "user" if ev.origin == "user_direct" else "assistant", tasks[:5])

                emitted.append(ev)

        # 持久化游标
        for sid, (s_ref, p_snap, last_blk, seen_set) in snap_seen_updates.items():
            # 限制单快照存储的 fingerprint 集合 (保留最新 2000 条, 防止无限膨胀)
            uids_list = sorted(seen_set)[-2000:]
            self.conn.execute(
                "INSERT OR REPLACE INTO autotrack_cursors(snapshot_id, session_ref, parent_snapshot,"
                " last_block_idx, seen_uids_json, extractor_version, processed_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (sid, s_ref, p_snap, last_blk, json.dumps(uids_list), EXTRACTOR_VERSION, time.strftime("%Y-%m-%dT%H:%M:%SZ")),
            )

        self.conn.commit()
        stats.elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return emitted, stats

    def _auto_create_task(self, ev: WorkEvent, stats: PipelineStats) -> str:
        # 再次归一化查重, 防止同批次重复建任务
        nt = normalize_title(ev.summary)
        for t in self._project_tasks(ev.project_id):
            if normalize_title(t["title"]) == nt:
                return t["task_id"]
        tid = "tsk_auto_" + ev.event_id[3:13]
        self.conn.execute(
            "INSERT OR IGNORE INTO tasks(task_id, project_id, workstream_id, title, description, status,"
            " verification_status, acceptance_status, user_confirmed, origin, source_agent, source_snapshot,"
            " source_block, evidence_refs_json, session_refs_json, agent_reports_json, archived, updated_at)"
            " VALUES(?,?,?,?,?,'todo','unverified','pending',0,'rule_inferred',?,?,?,?,?,?,0,?)",
            (
                tid, ev.project_id, ev.workstream_id, ev.summary[:80], ev.excerpt[:400],
                ev.agent, ev.snapshot_id, ev.block_idx,
                json.dumps([{"snapshot_id": ev.snapshot_id, "block": ev.block_idx, "agent": ev.agent}], ensure_ascii=False),
                json.dumps([ev.session_ref]),
                json.dumps([], ensure_ascii=False),
                ev.ts,
            ),
        )
        self.conn.execute("UPDATE work_events SET matched_task_id=?, match_action='auto_created' WHERE event_id=?", (tid, ev.event_id))
        self._log_undo(
            ev.project_id, "auto_create_task", "task", tid,
            {}, {"task_id": tid, "title": ev.summary[:80]},
            f"自动创建待办候选「{ev.summary[:36]}」", ev.ts,
        )
        stats.tasks_auto_created += 1
        return tid

    def _apply_auto_link(self, ev: WorkEvent, tid: str, stats: PipelineStats, scope_paused: bool) -> None:
        row = self.conn.execute("SELECT * FROM tasks WHERE task_id=?", (tid,)).fetchone()
        if not row:
            return
        before = {
            "evidence_refs_json": row["evidence_refs_json"],
            "session_refs_json": row["session_refs_json"],
            "agent_reports_json": row["agent_reports_json"],
            "verification_status": row["verification_status"],
            "updated_at": row["updated_at"],
        }
        ev_refs = json.loads(row["evidence_refs_json"] or "[]")
        new_ref = {"snapshot_id": ev.snapshot_id, "block": ev.block_idx, "agent": ev.agent, "event_type": ev.event_type}
        if new_ref not in ev_refs:
            ev_refs.append(new_ref)
        sess_refs = list(dict.fromkeys(json.loads(row["session_refs_json"] or "[]") + [ev.session_ref]))
        reports = json.loads(row["agent_reports_json"] or "[]")
        if ev.event_type in ("completion_reported", "task_progressed", "task_blocked", "failure_reported", "verification_recorded"):
            reports.append({
                "event_id": ev.event_id,
                "agent": ev.agent,
                "event_type": ev.event_type,
                "origin": ev.origin,
                "summary": ev.summary,
                "verification_status": ev.verification_status,
                "conflict_flags": ev.conflict_flags,
                "ts": ev.ts,
            })

        new_ver = row["verification_status"]
        # 只有真实结构化工具返回才允许更新验证状态 (且绝不覆写 acceptance_status / user_confirmed!)
        if ev.origin == "tool_structured" and ev.verification_status in ("passed", "failed") and not row["user_confirmed"]:
            new_ver = ev.verification_status

        self.conn.execute(
            "UPDATE tasks SET evidence_refs_json=?, session_refs_json=?, agent_reports_json=?,"
            " verification_status=?, updated_at=? WHERE task_id=?",
            (
                json.dumps(ev_refs[-40:], ensure_ascii=False),
                json.dumps(sess_refs[-20:], ensure_ascii=False),
                json.dumps(reports[-20:], ensure_ascii=False),
                new_ver,
                ev.ts or row["updated_at"],
                tid,
            ),
        )
        # 如果检测到已暂停范围或受保护任务, 确保绝不自动更改 status
        if not scope_paused and not row["user_confirmed"]:
            pass  # Phase 1 保守原则: 连 auto_organize 模式也只追加汇报与结构化验证, 状态跃迁交用户一键确认

        self._log_undo(
            ev.project_id, "auto_link_event", "task", tid,
            before, {"event_id": ev.event_id, "verification_status": new_ver},
            f"关联「{EVENT_LABELS_ZH.get(ev.event_type, ev.event_type)}」到任务「{row['title'][:28]}」",
            ev.ts,
        )
        stats.tasks_auto_linked += 1

    # ---------------- 用户控制: 确认 / 驳回 / 关联 / 改工作线 / 撤销 ----------------

    def review_event(self, event_id: str, action: str, *, target_task_id: str = "", workstream_id: str = "") -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM work_events WHERE event_id=?", (event_id,)).fetchone()
        if not row:
            raise KeyError(f"未找到事件: {event_id}")
        before = dict(row)
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ")
        if action == "confirm":
            self.conn.execute("UPDATE work_events SET review_status='confirmed' WHERE event_id=?", (event_id,))
            if row["event_type"] == "acceptance_confirmed":
                self.conn.execute("UPDATE work_events SET acceptance_status='accepted' WHERE event_id=?", (event_id,))
                if row["matched_task_id"]:
                    self.conn.execute("UPDATE tasks SET acceptance_status='accepted', status='done', user_confirmed=1 WHERE task_id=?", (row["matched_task_id"],))
            elif row["event_type"] == "task_requested" and not row["matched_task_id"]:
                tid = "tsk_user_" + event_id[3:13]
                self.conn.execute(
                    "INSERT OR IGNORE INTO tasks(task_id, project_id, workstream_id, title, description, status,"
                    " verification_status, acceptance_status, user_confirmed, origin, source_agent, source_snapshot,"
                    " source_block, evidence_refs_json, session_refs_json, archived, updated_at)"
                    " VALUES(?,?,?,?,?,'todo','unverified','pending',1,'user_direct',?,?,?,?,?,0,?)",
                    (
                        tid, row["project_id"], row["workstream_id"], row["summary"][:80], row["excerpt"][:400],
                        row["agent"], row["snapshot_id"], row["block_idx"],
                        json.dumps([{"snapshot_id": row["snapshot_id"], "block": row["block_idx"], "agent": row["agent"]}], ensure_ascii=False),
                        json.dumps([row["session_ref"]]), ts,
                    ),
                )
                self.conn.execute("UPDATE work_events SET matched_task_id=?, match_action='confirmed_new' WHERE event_id=?", (tid, event_id))
            elif row["event_type"] == "requirement_changed" and row["supersedes_event_id"]:
                self.conn.execute("UPDATE work_events SET review_status='superseded' WHERE event_id=?", (row["supersedes_event_id"],))
            elif row["event_type"] == "completion_reported" and row["matched_task_id"]:
                self.conn.execute("UPDATE tasks SET status='done', acceptance_status='accepted', user_confirmed=1 WHERE task_id=?", (row["matched_task_id"],))
        elif action == "reject":
            self.conn.execute("UPDATE work_events SET review_status='rejected' WHERE event_id=?", (event_id,))
        elif action == "link_task" and target_task_id:
            self.conn.execute(
                "UPDATE work_events SET matched_task_id=?, match_action='user_linked', review_status='confirmed' WHERE event_id=?",
                (target_task_id, event_id),
            )
            self._log_undo(row["project_id"], "link_task", "event", event_id, {"matched_task_id": row["matched_task_id"], "review_status": row["review_status"]}, {"matched_task_id": target_task_id}, "用户手动关联到已有任务", ts)
            self.conn.commit()
            return {"ok": True, "event_id": event_id, "matched_task_id": target_task_id}
        elif action == "set_workstream":
            self.conn.execute(
                "UPDATE work_events SET workstream_id=?, workstream_basis='用户手动纠正' WHERE event_id=?",
                (workstream_id, event_id),
            )
            corr_key = f"{row['project_id']}|sess:{row['session_ref']}"
            self.conn.execute(
                "INSERT OR REPLACE INTO attribution_corrections(corr_key, workstream_id, updated_at) VALUES(?,?,?)",
                (corr_key, workstream_id, ts),
            )
            self._log_undo(row["project_id"], "set_workstream", "event", event_id, {"workstream_id": row["workstream_id"], "workstream_basis": row["workstream_basis"]}, {"workstream_id": workstream_id}, "用户纠正工作线归属（已记住偏好）", ts)
            self.conn.commit()
            return {"ok": True, "event_id": event_id, "workstream_id": workstream_id}
        else:
            raise ValueError(f"无效操作: {action}")

        self._log_undo(row["project_id"], f"review_{action}", "event", event_id, {"review_status": before["review_status"], "acceptance_status": before["acceptance_status"]}, {"action": action}, f"审阅事件「{row['summary'][:28]}」→ {action}", ts)
        self.conn.commit()
        return {"ok": True, "event_id": event_id, "action": action}

    def undo(self, undo_id: int) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM undo_log WHERE undo_id=?", (undo_id,)).fetchone()
        if not row or row["undone"]:
            return {"ok": False, "error": "记录不存在或已撤销"}
        before = json.loads(row["before_json"] or "{}")
        act = row["action"]
        if act == "auto_create_task":
            self.conn.execute("DELETE FROM tasks WHERE task_id=?", (row["target_id"],))
            self.conn.execute("UPDATE work_events SET matched_task_id='', match_action='new_task_candidate' WHERE matched_task_id=?", (row["target_id"],))
        elif act == "auto_link_event":
            self.conn.execute(
                "UPDATE tasks SET evidence_refs_json=?, session_refs_json=?, agent_reports_json=?,"
                " verification_status=?, updated_at=? WHERE task_id=?",
                (
                    before.get("evidence_refs_json", "[]"),
                    before.get("session_refs_json", "[]"),
                    before.get("agent_reports_json", "[]"),
                    before.get("verification_status", "unverified"),
                    before.get("updated_at", ""),
                    row["target_id"],
                ),
            )
            after = json.loads(row["after_json"] or "{}")
            if after.get("event_id"):
                self.conn.execute("UPDATE work_events SET matched_task_id='', match_action='candidate_link' WHERE event_id=?", (after["event_id"],))
        elif act.startswith("review_"):
            self.conn.execute(
                "UPDATE work_events SET review_status=?, acceptance_status=? WHERE event_id=?",
                (before.get("review_status", "pending"), before.get("acceptance_status", "pending"), row["target_id"]),
            )
        elif act == "link_task":
            self.conn.execute(
                "UPDATE work_events SET matched_task_id=?, review_status=? WHERE event_id=?",
                (before.get("matched_task_id", ""), before.get("review_status", "pending"), row["target_id"]),
            )
        elif act == "set_workstream":
            self.conn.execute(
                "UPDATE work_events SET workstream_id=?, workstream_basis=? WHERE event_id=?",
                (before.get("workstream_id", ""), before.get("workstream_basis", ""), row["target_id"]),
            )
        self.conn.execute("UPDATE undo_log SET undone=1 WHERE undo_id=?", (undo_id,))
        self.conn.commit()
        return {"ok": True, "undo_id": undo_id, "undone_action": act}

    def clear_unconfirmed_candidates(self, project_id: str | None = None) -> int:
        if project_id:
            cur = self.conn.execute("DELETE FROM work_events WHERE project_id=? AND review_status='pending'", (project_id,))
        else:
            cur = self.conn.execute("DELETE FROM work_events WHERE review_status='pending'")
        self.conn.commit()
        return cur.rowcount

    def build_projection(self, project_id: str) -> dict[str, Any]:
        """构建给交互原型和未来控制台消费的结构化视图投影。"""
        proj = self.conn.execute("SELECT * FROM projects WHERE project_id=?", (project_id,)).fetchone()
        if not proj:
            raise KeyError(f"项目不存在: {project_id}")
        workstreams = self._project_workstreams(project_id)
        ws_names = {w["workstream_id"]: w["name"] for w in workstreams}
        tasks = self._project_tasks(project_id)
        for t in tasks:
            t["workstream_name"] = ws_names.get(t["workstream_id"], "")
        events = [
            {
                "event_id": r["event_id"],
                "project_id": r["project_id"],
                "workstream_id": r["workstream_id"],
                "workstream_name": ws_names.get(r["workstream_id"], "未分线（项目级）"),
                "workstream_basis": r["workstream_basis"],
                "session_ref": r["session_ref"],
                "snapshot_id": r["snapshot_id"],
                "block_idx": r["block_idx"],
                "agent": r["agent"],
                "ts": r["ts"],
                "event_type": r["event_type"],
                "event_label": EVENT_LABELS_ZH.get(r["event_type"], r["event_type"]),
                "origin": r["origin"],
                "summary": r["summary"],
                "excerpt": r["excerpt"],
                "confidence": round(r["confidence"], 3),
                "confidence_band": r["confidence_band"],
                "reasons": json.loads(r["reasons_json"] or "[]"),
                "is_quoted_or_pasted": bool(r["is_quoted_or_pasted"]),
                "is_text_claim_only": bool(r["is_text_claim_only"]),
                "verification_status": r["verification_status"],
                "review_status": r["review_status"],
                "acceptance_status": r["acceptance_status"],
                "matched_task_id": r["matched_task_id"],
                "match_action": r["match_action"],
                "match_score": round(r["match_score"], 3),
                "match_reasons": json.loads(r["match_reasons_json"] or "[]"),
                "conflict_flags": json.loads(r["conflict_flags_json"] or "[]"),
                "supersedes_event_id": r["supersedes_event_id"],
            }
            for r in self.conn.execute(
                "SELECT * FROM work_events WHERE project_id=? ORDER BY ts DESC, rowid DESC",
                (project_id,),
            ).fetchall()
        ]
        undo_rows = [
            {
                "undo_id": r["undo_id"],
                "action": r["action"],
                "label": r["label"],
                "undone": bool(r["undone"]),
                "created_at": r["created_at"],
            }
            for r in self.conn.execute(
                "SELECT * FROM undo_log WHERE project_id=? ORDER BY undo_id DESC LIMIT 20",
                (project_id,),
            ).fetchall()
        ]
        pending = [
            e for e in events
            if e["review_status"] == "pending"
            and (
                (e["event_type"] in REQUIRES_USER_CONFIRM_EVENTS and not e["is_quoted_or_pasted"])
                or bool(e["conflict_flags"])
            )
        ]
        req_changes = [e for e in events if e["event_type"] in ("requirement_added", "requirement_changed", "requirement_retracted")]
        return {
            "project": dict(proj),
            "mode": self.mode,
            "workstreams": workstreams,
            "tasks": tasks,
            "events": events,
            "pending_confirmations": pending,
            "requirement_changes": req_changes,
            "conflicts": [e for e in events if e["conflict_flags"]],
            "recent_summary": {
                "new_task_candidates": sum(1 for e in events if e["event_type"] == "task_requested" and e["match_action"] == "new_task_candidate" and e["review_status"] == "pending"),
                "linked_progress": sum(1 for e in events if e["match_action"] in ("auto_link", "auto_created", "user_linked")),
                "possible_done": sum(1 for e in events if e["event_type"] in ("completion_reported", "acceptance_confirmed") and e["review_status"] == "pending" and not e["is_quoted_or_pasted"]),
                "conflicts": sum(1 for e in events if e["conflict_flags"]),
                "pending_total": len(pending),
            },
            "undo_log": undo_rows,
        }
