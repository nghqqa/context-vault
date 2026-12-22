"""Context Vault v0.20.0 Phase 1 PoC — 隔离单元测试 (纯标准库 + pytest)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from pipeline import AutoTrackPipeline, MockBudgetedSemanticAnalyzer  # noqa: E402
from schema import RawMessage  # noqa: E402


def _setup_pipe(mode: str = "assisted") -> AutoTrackPipeline:
    p = AutoTrackPipeline(":memory:", mode=mode, semantic_analyzer=MockBudgetedSemanticAnalyzer())
    p.seed_project(
        "p_alpha", "Alpha",
        workstreams=[
            {"workstream_id": "ws_prod", "name": "产品开发", "status": "active"},
            {"workstream_id": "ws_aml", "name": "AML研究", "status": "paused", "keywords": ["aml", "第三届"]},
        ],
        cwd_map={"E:/alpha": "ws_prod", "E:/alpha-aml": "ws_aml"},
    )
    p.seed_project(
        "p_beta", "Beta",
        workstreams=[{"workstream_id": "ws_b", "name": "主线", "status": "active"}],
        cwd_map={"E:/beta": "ws_b"},
    )
    p.seed_task("t_a_site", "p_alpha", "重构官网首页", workstream_id="ws_prod", status="in_progress")
    p.seed_task("t_a_aml", "p_alpha", "AML 封存等待第三届公告", workstream_id="ws_aml", status="paused", user_confirmed=True)
    p.seed_task("t_b_site", "p_beta", "重构官网首页", workstream_id="ws_b", status="in_progress")
    return p


def test_manual_mode_is_pure_noop():
    p = _setup_pipe(mode="manual")
    evs, st = p.ingest_messages([
        RawMessage("s1", 0, "r1", "p_alpha", "E:/alpha", "claude", "user", "帮我新增导出功能。", "2026-12-22T10:00:00Z"),
    ])
    assert evs == [] and st.events_added == 0
    assert p.conn.execute("SELECT COUNT(*) FROM work_events").fetchone()[0] == 0
    p.close()


def test_resync_and_parent_child_idempotency():
    p = _setup_pipe(mode="auto_organize")
    batch1 = [
        RawMessage("snap_1", 0, "sess_1", "p_alpha", "E:/alpha", "claude", "user", "帮我补充暗色模式开关。", "2026-12-22T10:00:00Z"),
        RawMessage("snap_1", 1, "sess_1", "p_alpha", "E:/alpha", "assistant", "我开始实现暗色模式开关。", "2026-12-22T10:02:00Z"),
    ]
    evs1, st1 = p.ingest_messages(batch1)
    assert st1.events_added >= 1
    # 重复回放
    evs2, st2 = p.ingest_messages(batch1)
    assert evs2 == [] and st2.events_added == 0 and st2.tasks_auto_created == 0
    # 父子快照重复块 + 新块
    batch2 = [
        RawMessage("snap_2", 0, "sess_1", "p_alpha", "E:/alpha", "claude", "user", "帮我补充暗色模式开关。", "2026-12-22T10:00:00Z", parent_snapshot="snap_1"),
        RawMessage("snap_2", 1, "sess_1", "p_alpha", "E:/alpha", "assistant", "我开始实现暗色模式开关。", "2026-12-22T10:02:00Z", parent_snapshot="snap_1"),
        RawMessage("snap_2", 2, "sess_1", "p_alpha", "E:/alpha", "user", "要求：暗色模式必须保持高对比度。", "2026-12-22T10:05:00Z", parent_snapshot="snap_1"),
    ]
    _, st3 = p.ingest_messages(batch2)
    assert st3.skipped_cursor_messages == 2
    assert st3.processed_messages == 1
    p.close()


def test_false_completion_conflict_and_text_claim_not_verified():
    p = _setup_pipe(mode="assisted")
    msgs = [
        RawMessage("s_c", 0, "r_c", "p_alpha", "E:/alpha", "codex", "tool", "2 failed, 5 passed\nAssertionError: boom", "2026-12-22T10:00:00Z", block_type="tool_result", tool_name="pytest", is_error=True, meta={"exit_code": 1}),
        RawMessage("s_c", 1, "r_c", "p_alpha", "E:/alpha", "codex", "assistant", "所有测试均已通过，官网首页已经完成。", "2026-12-22T10:01:00Z"),
    ]
    evs, st = p.ingest_messages(msgs)
    assert st.conflicts_detected >= 1
    comp = [e for e in evs if e.event_type == "completion_reported"]
    assert comp and comp[0].is_text_claim_only is True
    assert comp[0].verification_status == "unverified"
    assert "CONFLICT_UNVERIFIED_COMPLETION" in comp[0].conflict_flags
    p.close()


def test_cross_project_isolation_and_paused_guard():
    p = _setup_pipe(mode="auto_organize")
    evs, _ = p.ingest_messages([
        RawMessage("sb", 0, "rb", "p_beta", "E:/beta", "claude", "assistant", "官网首页已完成上线。", "2026-12-22T10:00:00Z"),
        RawMessage("sa", 0, "ra", "p_alpha", "E:/alpha-aml", "codex", "assistant", "开始分析 AML 评测集。", "2026-12-22T10:05:00Z"),
    ])
    for e in evs:
        if e.matched_task_id:
            row = p.conn.execute("SELECT project_id FROM tasks WHERE task_id=?", (e.matched_task_id,)).fetchone()
            assert row["project_id"] == e.project_id
    aml_task = p.conn.execute("SELECT status FROM tasks WHERE task_id='t_a_aml'").fetchone()
    assert aml_task["status"] == "paused"
    p.close()


def test_pasted_report_and_question_not_escalated():
    p = _setup_pipe(mode="auto_organize")
    evs, _ = p.ingest_messages([
        RawMessage("sp", 0, "rp", "p_alpha", "E:/alpha", "claude", "user", "## 汇报\n已完成部署和 Release。\n另外请问：下一步应该做什么？", "2026-12-22T10:00:00Z"),
        RawMessage("sp", 1, "rp", "p_alpha", "E:/alpha", "claude", "user", "这个功能是不是必须使用大模型？", "2026-12-22T10:01:00Z"),
    ])
    assert not any(e.event_type == "task_requested" for e in evs)
    assert not any(e.event_type == "acceptance_confirmed" for e in evs)
    assert all(e.origin != "user_direct" for e in evs)
    p.close()


def test_undo_and_workstream_correction_memory():
    p = _setup_pipe(mode="auto_organize")
    evs, _ = p.ingest_messages([
        RawMessage("su", 0, "ru", "p_alpha", "E:/alpha", "claude", "user", "帮我整理一份对外发布检查清单。", "2026-12-22T10:00:00Z"),
    ])
    assert evs
    ev_id = evs[0].event_id
    created_tid = p.conn.execute("SELECT matched_task_id FROM work_events WHERE event_id=?", (ev_id,)).fetchone()[0]
    assert created_tid.startswith("tsk_auto_")

    # 撤销自动创建任务
    uid = p.conn.execute("SELECT undo_id FROM undo_log WHERE action='auto_create_task'").fetchone()[0]
    res = p.undo(uid)
    assert res["ok"] is True
    assert p.conn.execute("SELECT 1 FROM tasks WHERE task_id=?", (created_tid,)).fetchone() is None

    # 纠正工作线并验证记忆生效
    p.review_event(ev_id, "set_workstream", workstream_id="ws_aml")
    evs2, _ = p.ingest_messages([
        RawMessage("su2", 0, "ru", "p_alpha", "E:/alpha", "claude", "user", "请补充一份风险说明。", "2026-12-22T10:05:00Z"),
    ])
    assert evs2 and evs2[0].workstream_id == "ws_aml"
    assert "纠正" in evs2[0].workstream_basis
    p.close()
