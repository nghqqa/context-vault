"""Context Vault v0.20.0 自动工作追踪 — 事件模型与独立状态维度定义.

纯 Python 3.9+ 标准库, 零第三方依赖。
五个状态维度严格分离:
  - exec_status: 执行状态
  - verification_status: 验证状态 (AI 文本声称 != 工具真实通过 != 未知)
  - review_status: 用户审阅态度
  - acceptance_status: 用户最终验收
  - origin: 来源身份
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

EXTRACTOR_VERSION = "rule-v0.2.0"

AUTOMATION_MODES = ("manual", "assisted", "auto_organize")
PUBLIC_AUTOMATION_MODES = ("manual", "assisted")

MODE_LABELS_ZH = {
    "manual": "手动管理",
    "assisted": "智能辅助（实验功能）",
    "auto_organize": "自动整理（暂未开放）",
}

EXEC_STATUSES = ("todo", "in_progress", "blocked", "paused", "done", "cancelled")

# 严格区分 "unknown" (缺少退出码或明确结论) 与 "passed" (结构化成功证据)
VERIFICATION_STATUSES = ("unverified", "unknown", "evidence_recorded", "passed", "failed")

REVIEW_STATUSES = ("pending", "confirmed", "rejected", "superseded")

ACCEPTANCE_STATUSES = ("pending", "accepted", "rejected", "not_required")

ORIGINS = (
    "user_direct",       # 用户直接发言（非引用/非粘贴）
    "agent_proposal",    # AI 提出的建议 / 计划
    "agent_report",      # AI 汇报的执行进度或主动 MCP 汇报
    "tool_structured",   # 客户端提供的真实结构化工具结果
    "user_pasted",       # 用户粘贴的报告、引用、代码块或日志
    "rule_inferred",     # 本地规则推断产生的辅助记录
)

ORIGIN_LABELS_ZH = {
    "user_direct": "用户直接表达",
    "agent_proposal": "AI 建议（未批准）",
    "agent_report": "AI 汇报（未独立验证）",
    "tool_structured": "工具执行结果",
    "user_pasted": "引用 / 粘贴内容",
    "rule_inferred": "规则推断",
}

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
    "task_proposed": "AI 建议",
    "task_requested": "发现新任务",
    "task_started": "开始执行",
    "task_progressed": "工作进展",
    "task_blocked": "遇到阻塞",
    "task_paused": "暂停任务",
    "task_resumed": "恢复请求",
    "task_cancelled": "取消任务",
    "completion_reported": "汇报完成（待核验）",
    "verification_recorded": "验证结果",
    "acceptance_confirmed": "疑似验收（待确认）",
    "requirement_added": "新增要求",
    "requirement_changed": "需求变更",
    "requirement_retracted": "撤回/否决",
    "decision_made": "候选决定",
    "failure_reported": "失败记录",
    "next_step_suggested": "下一步计划",
}

# 禁止仅靠规则或 AI 自动执行的红线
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
    "cross_project_migrate",
})

# 在 assisted 模式下须用户显式确认的事件类型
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

# 可映射为 MCP 主动汇报的事件名 (严禁 acceptance_confirmed!)
MCP_ALLOWED_REPORT_EVENTS = frozenset({
    "task_started",
    "task_progressed",
    "partial_completion",
    "completion_reported",
    "task_blocked",
    "task_paused",
    "decision_made",
    "failure_reported",
    "next_step_suggested",
    "verification_passed",
    "verification_failed",
})


@dataclass
class RawMessage:
    """规范化单条消息输入（兼容快照 conversation[] 块结构）。"""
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
    """从单条消息分句或结构化工具结果提取的工作事件。"""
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
    is_mcp_report: bool = False
    suggested_exec_status: str | None = None
    verification_status: str = "unverified"
    review_status: str = "pending"
    acceptance_status: str = "pending"
    workstream_id: str = ""
    workstream_basis: str = ""
    matched_task_id: str = ""
    match_action: str = "none"    # "auto_link" | "candidate_link" | "new_task_candidate" | "none"
    match_score: float = 0.0
    match_reasons: list[str] = field(default_factory=list)
    conflict_flags: list[str] = field(default_factory=list)
    supersedes_event_id: str = ""
    aggregation_key: str = ""
    next_step: str = ""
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
            "origin_label": ORIGIN_LABELS_ZH.get(self.origin, self.origin),
            "summary": self.summary,
            "excerpt": self.excerpt,
            "confidence": round(self.confidence, 3),
            "confidence_band": self.confidence_band,
            "reasons": list(self.reasons),
            "is_quoted_or_pasted": self.is_quoted_or_pasted,
            "is_text_claim_only": self.is_text_claim_only,
            "is_mcp_report": self.is_mcp_report,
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
            "aggregation_key": self.aggregation_key,
            "next_step": self.next_step,
            "extractor_version": self.extractor_version,
            "raw_flags": list(self.raw_flags),
        }


@dataclass
class SemanticAnalysisResult:
    """可选第三层语义分析器抽象契约 (v0.20.0 默认零调用、零联网)。"""
    event_type: str | None
    related_task_id: str | None
    confidence: float
    rationale: str
    provider: str
    used_cache: bool = False
    estimated_tokens: int = 0
