"""Context Vault v0.20.0 (Phase 1 PoC) — 工作追踪事件与状态独立数据模型.

纯 Python 3.9+ 标准库, 零第三方依赖。
严格对齐 v0.19.0 既有模块 (cv_continuity_db / cv_tasks / cv_progress) 语义:
  - 执行状态 (exec_status)
  - 验证状态 (verification_status)
  - 用户审阅态度 (review_status)
  - 验收状态 (acceptance_status)
  - 来源身份 (origin)
五个维度严格分离, 绝不将 AI 文本自述混同为验证通过或用户验收。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

EXTRACTOR_VERSION = "rule-v0.1.0-poc"

AUTOMATION_MODES = ("manual", "assisted", "auto_organize")

# 严格对齐 cv_tasks.TASK_STATUSES
EXEC_STATUSES = ("todo", "in_progress", "blocked", "paused", "done", "cancelled")

# 扩展自 cv_progress.VERIFICATION_STATUSES (PoC 中明确区分 evidence_recorded / passed / failed)
VERIFICATION_STATUSES = ("unverified", "evidence_recorded", "passed", "failed")

# 严格对齐 cv_progress.REVIEW_STATUSES
REVIEW_STATUSES = ("pending", "confirmed", "rejected", "superseded")

# 严格对齐 cv_tasks / cv_progress 并增加 not_required
ACCEPTANCE_STATUSES = ("pending", "accepted", "rejected", "not_required")

# 严格区分来源身份 (§7.2)
ORIGINS = (
    "user_direct",       # 用户直接输入（非引用/非粘贴）
    "agent_proposal",    # AI 提出的建议 / 计划
    "agent_report",      # AI 汇报的执行进度 / 文本声明
    "tool_structured",   # 客户端提供的真实结构化工具结果
    "user_pasted",       # 用户粘贴的报告、引用聊天、代码块或日志
    "rule_inferred",     # 本地规则推断产生的辅助事件
)

# 17 类工作事件 (§7.1) + 兼容映射到 v0.19.0 progress_items.kind
EVENT_TYPES = (
    "task_proposed",
    "task_requested",
    "task_started",
    "task_progressed",
    "task_blocked",
    "task_paused",
    "task_resumed",
    "task_cancelled",
    "completion_reported",
    "verification_recorded",
    "acceptance_confirmed",
    "requirement_added",
    "requirement_changed",
    "requirement_retracted",
    "decision_made",
    "failure_reported",
    "next_step_suggested",
)

EVENT_TO_PROGRESS_KIND = {
    "task_proposed": "proposal",
    "task_requested": "requirement",
    "task_started": "execution_report",
    "task_progressed": "execution_report",
    "task_blocked": "blocker",
    "task_paused": "decision",
    "task_resumed": "decision",
    "task_cancelled": "decision",
    "completion_reported": "execution_report",
    "verification_recorded": "verification",
    "acceptance_confirmed": "acceptance",
    "requirement_added": "requirement",
    "requirement_changed": "requirement",
    "requirement_retracted": "requirement",
    "decision_made": "decision",
    "failure_reported": "failure",
    "next_step_suggested": "next_step",
}

EVENT_LABELS_ZH = {
    "task_proposed": "AI 建议任务",
    "task_requested": "用户提出任务",
    "task_started": "开始执行",
    "task_progressed": "进度更新",
    "task_blocked": "遇到阻塞",
    "task_paused": "明确暂停",
    "task_resumed": "请求恢复",
    "task_cancelled": "取消任务",
    "completion_reported": "汇报完成（待核验）",
    "verification_recorded": "验证记录",
    "acceptance_confirmed": "疑似验收（待点击确认）",
    "requirement_added": "新增要求",
    "requirement_changed": "要求变更",
    "requirement_retracted": "撤回/否定要求",
    "decision_made": "候选决定",
    "failure_reported": "失败记录",
    "next_step_suggested": "下一步建议",
}

# 禁止自动执行的行为红线 (§10)
FORBIDDEN_AUTO_ACTIONS = frozenset({
    "forge_user_acceptance",
    "delete_raw_snapshot",
    "delete_user_data",
    "modify_permissions",
    "resume_paused_project",
    "cancel_confirmed_critical_task",
    "upgrade_history_to_auth",
    "send_private_data_externally",
    "execute_code_or_deploy",
})

# 低打扰分级: 是否在 assisted 模式下要求用户确认
REQUIRES_USER_CONFIRM_EVENTS = frozenset({
    "task_requested",
    "task_cancelled",
    "task_paused",
    "task_resumed",
    "completion_reported",
    "acceptance_confirmed",
    "requirement_added",
    "requirement_changed",
    "requirement_retracted",
    "decision_made",
})


@dataclass
class RawMessage:
    """规范化的单条输入消息（兼容 Context Vault 快照 conversation 块格式）。"""
    snapshot_id: str
    block_idx: int
    session_ref: str
    project_id: str
    cwd: str
    agent: str
    role: str                     # "user" | "assistant" | "tool"
    content: str
    ts: str = ""
    block_type: str = "text"      # "text" | "agent_message" | "tool_result" | "tool_call" | "compaction"
    tool_name: str = ""
    is_error: bool = False
    call_id: str = ""
    explicit_workstream: str = ""
    parent_snapshot: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class WorkEvent:
    """从单条消息分句或结构化工具块提取的候选工作事件。"""
    event_id: str
    idempotency_key: str
    message_uid: str
    project_id: str
    session_ref: str
    snapshot_id: str
    block_idx: int
    clause_idx: int
    agent: str
    ts: str
    event_type: str
    origin: str
    summary: str
    excerpt: str
    confidence: float
    confidence_band: str          # "high" | "medium" | "low"
    reasons: list[str]
    is_quoted_or_pasted: bool = False
    is_text_claim_only: bool = False
    suggested_exec_status: str | None = None
    verification_status: str = "unverified"
    review_status: str = "pending"
    acceptance_status: str = "pending"
    # 归属与任务匹配结果 (由 matcher 填充)
    workstream_id: str = ""
    workstream_basis: str = ""
    matched_task_id: str = ""
    match_action: str = "none"    # "auto_link" | "candidate_link" | "new_task_candidate" | "none"
    match_score: float = 0.0
    match_reasons: list[str] = field(default_factory=list)
    conflict_flags: list[str] = field(default_factory=list)
    supersedes_event_id: str = ""
    extractor_version: str = EXTRACTOR_VERSION
    raw_flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "idempotency_key": self.idempotency_key,
            "message_uid": self.message_uid,
            "project_id": self.project_id,
            "session_ref": self.session_ref,
            "snapshot_id": self.snapshot_id,
            "block_idx": self.block_idx,
            "clause_idx": self.clause_idx,
            "agent": self.agent,
            "ts": self.ts,
            "event_type": self.event_type,
            "event_label": EVENT_LABELS_ZH.get(self.event_type, self.event_type),
            "progress_kind": EVENT_TO_PROGRESS_KIND.get(self.event_type, "execution_report"),
            "origin": self.origin,
            "summary": self.summary,
            "excerpt": self.excerpt,
            "confidence": round(self.confidence, 3),
            "confidence_band": self.confidence_band,
            "reasons": list(self.reasons),
            "is_quoted_or_pasted": self.is_quoted_or_pasted,
            "is_text_claim_only": self.is_text_claim_only,
            "suggested_exec_status": self.suggested_exec_status,
            "verification_status": self.verification_status,
            "review_status": self.review_status,
            "acceptance_status": self.acceptance_status,
            "workstream_id": self.workstream_id,
            "workstream_basis": self.workstream_basis,
            "matched_task_id": self.matched_task_id,
            "match_action": self.match_action,
            "match_score": round(self.match_score, 3),
            "match_reasons": list(self.match_reasons),
            "conflict_flags": list(self.conflict_flags),
            "supersedes_event_id": self.supersedes_event_id,
            "extractor_version": self.extractor_version,
            "raw_flags": list(self.raw_flags),
        }


@dataclass
class SemanticAnalysisResult:
    """第三层可选语义分析器抽象契约 (本阶段仅定义接口与 Mock)."""
    event_type: str | None
    related_task_id: str | None
    confidence: float
    rationale: str
    provider: str
    used_cache: bool = False
    estimated_tokens: int = 0
