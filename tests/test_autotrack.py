"""Context Vault v0.20.0 自动工作追踪专项端到端测试 (20+ 核心用户故事与安全红线)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import cv  # noqa: E402
import cv_autotrack as AT  # noqa: E402
import cv_autotrack_extract as AE  # noqa: E402
import cv_autotrack_match as AM  # noqa: E402
from cv_autotrack_schema import RawMessage  # noqa: E402
import cv_continuity_db as CDB  # noqa: E402
import cv_export as EX  # noqa: E402
import cv_mcp_policy as MP  # noqa: E402
import cv_ops  # noqa: E402
import cv_project_hub as PH  # noqa: E402
import cv_resume  # noqa: E402
import cv_tasks as T  # noqa: E402
import mcp_server  # noqa: E402


def _write_snap(vault: Path, *, agent: str, cwd: str, session_ref: str, blocks: list[dict], parent: str = "", created_at: str = "") -> str:
    (vault / "snapshots").mkdir(parents=True, exist_ok=True)
    env = cv.build_envelope({
        "capture": {"agent": agent, "cwd": cwd, "session_ref": session_ref, "completeness": "full"},
        "conversation": blocks,
        "stats": cv.zero_stats(),
    })
    if created_at:
        env["created_at"] = created_at
    if parent:
        env["lineage"]["parent_snapshot"] = parent
    sid = cv.snapshot_id(env)
    p = vault / "snapshots" / f"{sid}.json"
    cv.atomic_write_text(p, json.dumps(env, ensure_ascii=False))
    conn = cv.db(vault)
    try:
        conn.executescript(cv.SCHEMA)
        cv.register_snapshot(conn, env, sid, p)
        conn.commit()
    finally:
        conn.close()
    return sid


def test_legacy_upgrade_preserves_data_and_skips_history(tmp_path):
    """故事 1 & 2: 老库 v1→v2 迁移保留既有项目/待办，升级默认 manual 且历史快照标记 skipped_legacy。"""
    vault = tmp_path / "v"
    sid = _write_snap(vault, agent="codex", cwd="E:\\demo_proj", session_ref="s_old", blocks=[
        {"type": "text", "role": "user", "content": "帮我修复 Windows 启动阻塞问题", "ts": "2026-12-01T10:00:00Z"},
    ])
    # 模拟旧版 v1 标记与已有待办
    conn = CDB.open_rw(vault)
    try:
        conn.execute("INSERT OR REPLACE INTO cv_schema_meta(key,value) VALUES('continuity_schema_version','1')")
        conn.execute("DELETE FROM autotrack_cursors")
        conn.execute("DELETE FROM continuity_settings WHERE key='autotrack_mode'")
        conn.commit()
    finally:
        conn.close()
    proj = PH.create_project(vault, "Demo", paths=["E:\\demo_proj"], workstreams=["产品研发"])
    tsk = T.create_task(vault, proj["project_id"], "已有正式待办", user_confirmed=True, actor="user")

    # 重新打开触发 v1→v2 迁移
    conn2 = CDB.open_rw(vault)
    try:
        assert CDB.ensure_continuity_schema(conn2) == 2
        cur = conn2.execute("SELECT status FROM autotrack_cursors WHERE snapshot_id=?", (sid,)).fetchone()
        assert cur is not None and cur["status"] == "skipped_legacy"
    finally:
        conn2.close()

    # 升级默认 manual，不会自动产生事件，既有待办完整保留
    st = AT.get_autotrack_settings(vault)
    assert st["mode"] == "manual"
    assert len(T.list_tasks(vault, project_ref=proj["project_id"])) == 1
    assert T.get_task(vault, tsk["task_id"])["title"] == "已有正式待办"
    r = AT.ingest_snapshot(vault, sid)
    assert r["skipped"] is True and r["reason"] == "manual_mode"

    # 即使切换到 assisted，未显式回溯时也不重扫旧快照
    AT.update_autotrack_settings(vault, mode="assisted")
    r2 = AT.ingest_snapshot(vault, sid)
    assert r2["events_added"] == 0 and r2["skipped_cursor_messages"] == 1


def test_assisted_flow_confirm_idempotency_and_cross_ai_link(tmp_path):
    """故事 3, 4, 5, 6: 开启 assisted 后发现候选→确认入待办→重放零重复→切换 AI 续接关联。"""
    vault = tmp_path / "v"
    proj = PH.create_project(vault, "VaultApp", paths=["E:\\vault_app"], workstreams=["产品研发", "官网设计"])
    AT.update_autotrack_settings(vault, mode="assisted")

    s1 = _write_snap(vault, agent="codex", cwd="E:\\vault_app", session_ref="s1", blocks=[
        {"type": "text", "role": "user", "content": "帮我修复桌面托盘启动阻塞问题", "ts": "2026-12-22T09:00:00Z"},
        {"type": "text", "role": "assistant", "content": "正在排查桌面托盘启动阻塞问题。", "ts": "2026-12-22T09:02:00Z"},
    ])
    res1 = AT.ingest_snapshot(vault, s1)
    assert res1["events_added"] >= 2
    # assisted 模式下不擅自写 formal tasks 表
    assert len(T.list_tasks(vault, project_ref=proj["project_id"])) == 0

    # 再次同步/父子快照重放零重复
    res_dup = AT.ingest_snapshot(vault, s1)
    assert res_dup["events_added"] == 0
    s1_child = _write_snap(vault, agent="codex", cwd="E:\\vault_app", session_ref="s1", parent=s1, blocks=[
        {"type": "text", "role": "user", "content": "帮我修复桌面托盘启动阻塞问题", "ts": "2026-12-22T09:00:00Z"},
        {"type": "text", "role": "assistant", "content": "正在排查桌面托盘启动阻塞问题。", "ts": "2026-12-22T09:02:00Z"},
        {"type": "text", "role": "assistant", "content": "桌面托盘启动阻塞修复初版已完成，真机尚未测试。", "ts": "2026-12-22T09:20:00Z"},
    ])
    res_child = AT.ingest_snapshot(vault, s1_child)
    assert res_child["skipped_cursor_messages"] >= 2
    assert res_child["events_added"] == 1

    evs = AT.list_work_events(vault, project_id=proj["project_id"])["events"]
    partial = [e for e in evs if "尚未测试" in e["summary"]][0]
    assert partial["event_type"] == "task_progressed"  # 部分完成绝不误判为全部完成!

    req_ev = [e for e in evs if e["event_type"] == "task_requested"][0]
    rev = AT.review_work_event(vault, req_ev["event_id"], "add_task")
    assert rev["ok"] and rev["task_id"]
    tid = rev["task_id"]

    # 切换 Claude Code 继续汇报同一任务
    s2 = _write_snap(vault, agent="claude-code", cwd="E:\\vault_app", session_ref="s2", blocks=[
        {"type": "text", "role": "assistant", "content": "已修复桌面托盘启动阻塞问题，等待回归验证。", "ts": "2026-12-22T10:00:00Z"},
    ])
    AT.ingest_snapshot(vault, s2)
    evs2 = AT.list_work_events(vault, project_id=proj["project_id"], agent="claude-code")["events"]
    assert evs2 and evs2[0]["matched_task_id"] == tid

    # 继续工作摘要自动汇总 autotrack
    resume = cv_resume.build_resume_state(vault, proj["project_id"])
    assert resume["autotrack"]["recent_events_count"] >= 3


def test_domain_exclusivity_blocks_cross_workstream_mislink(tmp_path):
    """故事 7: 同一会话内从酒店预订切到英文幻灯片时，互斥领域硬阻断会话延续误关联。"""
    tasks = [{
        "task_id": "t_hotel", "project_id": "p1", "workstream_id": "ws_trip",
        "title": "预订京都站附近酒店", "description": "对比房型和住宿价格",
        "status": "in_progress", "session_refs": ["s_mix"], "archived": False,
    }]
    msg = RawMessage(
        snapshot_id="cv_a", block_idx=2, session_ref="s_mix", project_id="p1",
        cwd="E:\\mix", agent="codex", role="user",
        content="继续完善会议英文幻灯片的实验结果页",
    )
    evs, _ = AE.extract_events_from_message(msg)
    assert len(evs) == 1
    tid, act, score, _reasons = AM.match_event_to_task(evs[0], tasks, last_active_task_by_session={"s_mix": "t_hotel"})
    assert tid == "" and act != "auto_link" and score < AM.CANDIDATE_LINK_THRESHOLD


def test_guards_question_pasted_and_codex_tool_error(tmp_path):
    """故事 8, 9, 10, 11: 疑问不建任务、粘贴汇报不升级、Codex is_error 真实解析、冲突检测。"""
    # 普通咨询与可行性提问
    for q in ("这个项目和另一个项目有什么区别？", "Can we support dark theme widgets on iOS 18?"):
        evs, _ = AE.extract_events_from_message(RawMessage("cv_q", 0, "sq", "p1", "E:\\p", "codex", "user", q))
        assert not any(e.event_type == "task_requested" for e in evs), f"误判问题为任务: {q} -> {evs}"

    # 粘贴执行报告 + 尾随问题
    pasted = "## 汇报\n已完成部署、删除旧文件、创建正式 Release。\n另外请问：当前进度？"
    evs_p, _ = AE.extract_events_from_message(RawMessage("cv_p", 0, "sp", "p1", "E:\\p", "codex", "user", pasted))
    assert not any(e.event_type in ("task_requested", "acceptance_confirmed", "requirement_added") for e in evs_p)
    assert all(e.origin == "user_pasted" for e in evs_p)

    # Codex tool_result 错误推断 (修复 Phase 1 硬编码 False!)
    is_err, ec, known = EX.infer_codex_tool_status('{"output":"1 failed","metadata":{"exit_code":1}}')
    assert is_err is True and ec == 1 and known is True
    is_err2, ec2, known2 = EX.infer_codex_tool_status("some opaque text without status")
    assert is_err2 is False and ec2 is None and known2 is False  # 未知绝不伪装成已验证成功!

    # AI 声称测试通过 + 真实工具失败 -> 双向冲突预警
    vault = tmp_path / "v_cf"
    proj = PH.create_project(vault, "ConflictApp", paths=["E:\\cf"])
    AT.update_autotrack_settings(vault, mode="assisted")
    sc = _write_snap(vault, agent="codex", cwd="E:\\cf", session_ref="s_cf", blocks=[
        {"type": "tool_result", "call_id": "c1", "content": "2 failed, 10 passed\nexit_code=1", "is_error": True, "exit_code": 1, "status_known": True},
        {"type": "text", "role": "assistant", "content": "所有测试已全部通过，可以上线。"},
    ])
    AT.ingest_snapshot(vault, sc)
    dig = AT.get_autotrack_digest(vault, project_id=proj["project_id"])
    assert dig["conflict_count"] >= 1


def test_paused_protection_undo_conflict_and_clear_safety(tmp_path):
    """故事 12, 14, 15, 18: 暂停不可自动恢复、撤销不覆盖手动编辑、清除不删原始与已确认。"""
    vault = tmp_path / "v_safe"
    proj = PH.create_project(vault, "SafeApp", paths=["E:\\safe"], workstreams=["AML技术线"])
    ws_id = proj["workstreams"][0]["workstream_id"]
    PH.update_workstream(vault, ws_id, status="paused")
    AT.update_autotrack_settings(vault, mode="assisted")

    s_p = _write_snap(vault, agent="codex", cwd="E:\\safe", session_ref="sp", blocks=[
        {"type": "text", "role": "user", "content": "帮我恢复推进 AML技术线 的训练实验"},
    ])
    AT.ingest_snapshot(vault, s_p)
    # 暂停工作线绝不自动恢复!
    w_now = PH.resolve_project_scope(vault, proj["project_id"], read_only=True)["workstreams"][0]
    assert w_now["status"] == "paused"

    # assisted 仅产生待确认建议，绝不自动建任务 -> 用户确认加入待办 -> 手动编辑 -> 撤销必须拒绝覆盖!
    s_new = _write_snap(vault, agent="codex", cwd="E:\\safe", session_ref="sn", blocks=[
        {"type": "text", "role": "user", "content": "帮我起草发布校验检查清单"},
    ])
    AT.ingest_snapshot(vault, s_new)
    assert len(T.list_tasks(vault, project_ref=proj["project_id"])) == 0
    ev_new = [e for e in AT.list_work_events(vault, project_id=proj["project_id"])["events"] if "检查清单" in e["summary"]][0]
    rev_add = AT.review_work_event(vault, ev_new["event_id"], "add_task")
    tasks_after = T.list_tasks(vault, project_ref=proj["project_id"])
    assert len(tasks_after) == 1
    auto_t = tasks_after[0]
    assert auto_t["task_id"] == rev_add["task_id"]

    # 用户手动修改任务 -> revision 递增
    T.update_task(vault, auto_t["task_id"], title="用户手动修改后的清单", actor="user")
    undos = AT.list_undo_log(vault, project_id=proj["project_id"])
    assert undos
    u_res = AT.undo_autotrack(vault, undos[0]["undo_id"])
    assert u_res["ok"] is False and u_res.get("conflict") is True
    assert T.get_task(vault, auto_t["task_id"])["title"] == "用户手动修改后的清单"

    # 清除派生结果绝不删快照与已确认/手动任务
    clr = AT.clear_derived_data(vault, project_id=proj["project_id"], keep_confirmed=True)
    assert clr["events_deleted"] >= 0
    assert (vault / "snapshots" / f"{s_new}.json").is_file()
    assert T.get_task(vault, auto_t["task_id"]) is not None

    # 备份校验包含 v2 连续工作计数
    bk = cv_ops.backup_vault_api(vault)
    vf = cv_ops.verify_backup_api(vault, bk["name"])
    assert vf["ok"] is True and vf["continuity"]["schema_version"] == 2


def test_mcp_work_report_policy_and_unverified_downgrade(tmp_path, monkeypatch):
    """故事 20: vault_work_report 默认拒绝写入；授权后无工具证据强制降级为未验证，严禁验收伪造。"""
    vault = tmp_path / "v_mcp"
    proj = PH.create_project(vault, "McpApp", paths=["E:\\mcpapp"])
    monkeypatch.setattr(mcp_server, "SVC_BASE", "http://127.0.0.1:1")

    # 默认禁用写入
    r_deny = mcp_server.handle({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "vault_work_report", "arguments": {
            "project": proj["project_id"], "event": "task_progressed", "summary": "完成接口",
        }},
    }, vault)["result"]
    assert r_deny["isError"] is True

    # 显式开启 tasks_only 并限定项目
    MP.set_mcp_policy(vault, write_mode="tasks_only", allowed_projects=[proj["project_id"]])
    r_ok = mcp_server.handle({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "vault_work_report", "arguments": {
            "project": proj["project_id"], "event": "verification_passed",
            "summary": "宣称所有测试通过但无工具证据", "idempotency_key": "k1",
        }},
    }, vault)["result"]
    assert r_ok["isError"] is False
    assert "验证:unverified" in r_ok["content"][0]["text"]
    assert "验收:pending" in r_ok["content"][0]["text"]

    # 幂等重试不重复
    r_dup = mcp_server.handle({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "vault_work_report", "arguments": {
            "project": proj["project_id"], "event": "verification_passed",
            "summary": "宣称所有测试通过但无工具证据", "idempotency_key": "k1",
        }},
    }, vault)["result"]
    assert "幂等复用" in r_dup["content"][0]["text"]

    # 严禁伪造 acceptance_confirmed
    r_acc = mcp_server.handle({
        "jsonrpc": "2.0", "id": 4, "method": "tools/call",
        "params": {"name": "vault_work_report", "arguments": {
            "project": proj["project_id"], "event": "acceptance_confirmed", "summary": "已验收",
        }},
    }, vault)["result"]
    assert r_acc["isError"] is True


def test_queue_retry_isolation_and_recovery(tmp_path):
    """故事 19: 损坏快照队列项有界重试并隔离失败，绝不阻塞正常快照或无限重试。"""
    vault = tmp_path / "v_q"
    PH.create_project(vault, "QApp", paths=["E:\\qapp"])
    AT.update_autotrack_settings(vault, mode="assisted")
    good_sid = _write_snap(vault, agent="codex", cwd="E:\\qapp", session_ref="sq", blocks=[
        {"type": "text", "role": "user", "content": "帮我编写本地备份脚本"},
    ])
    AT.enqueue_snapshots(vault, ["cv_deadbeef00000000", good_sid])
    # 模拟异常退出留下的 running 状态
    conn = CDB.open_rw(vault)
    try:
        conn.execute("UPDATE autotrack_queue SET status='running', attempts=1 WHERE snapshot_id=?", (good_sid,))
        conn.commit()
    finally:
        conn.close()
    assert AT.recover_stale_running(vault) == 1

    res = AT.process_queue_batch(vault, max_items=5, yield_sec=0.0)
    assert res["done"] == 1 and res["failed"] == 1 and res["events_added"] >= 1
    conn = CDB.open_ro(vault)
    try:
        bad = conn.execute("SELECT status, attempts FROM autotrack_queue WHERE snapshot_id='cv_deadbeef00000000'").fetchone()
        assert bad["status"] == "pending" and bad["attempts"] == 1
    finally:
        conn.close()


def test_backfill_scope_whitelist_blacklist_pause_and_no_auto_mutate(tmp_path):
    """P0 回归: 历史回溯在预估/入队/消费三阶段严格遵守黑白名单、暂停与 manual，且不自动修改正式待办。"""
    vault = tmp_path / "v_bf"
    proj_a = PH.create_project(vault, "ProjA", paths=["E:\\proj_a"])
    proj_b = PH.create_project(vault, "ProjB", paths=["E:\\proj_b"])
    proj_c = PH.create_project(vault, "ProjC", paths=["E:\\proj_c"])
    s_a = _write_snap(vault, agent="codex", cwd="E:\\proj_a", session_ref="sa", blocks=[
        {"type": "text", "role": "user", "content": "帮我重构项目 A 的缓存层", "ts": "2026-12-20T10:00:00Z"},
    ], created_at="2026-12-20T10:00:00Z")
    s_b = _write_snap(vault, agent="codex", cwd="E:\\proj_b", session_ref="sb", blocks=[
        {"type": "text", "role": "user", "content": "帮我优化项目 B 的导出速度", "ts": "2026-12-20T10:05:00Z"},
    ], created_at="2026-12-20T10:05:00Z")
    s_c = _write_snap(vault, agent="codex", cwd="E:\\proj_c", session_ref="sc", blocks=[
        {"type": "text", "role": "user", "content": "帮我编写项目 C 的发布脚本", "ts": "2026-12-20T10:10:00Z"},
    ], created_at="2026-12-20T10:10:00Z")

    # 1. manual 模式下预估/入队/消费均为 0
    est_m = AT.estimate_backfill(vault, scope="all")
    assert est_m["snapshots"] == 0 and est_m["blocked_reason"] == "manual_mode"
    enq_m = AT.enqueue_backfill(vault, scope="all")
    assert enq_m["enqueued"] == 0 and enq_m.get("skipped") is True
    assert AT.process_queue_batch(vault, max_items=10, yield_sec=0.0)["events_added"] == 0

    # 2. assisted + disabled_projects=[B]: 仅 A, C 可被预估/入队/消费
    AT.update_autotrack_settings(vault, mode="assisted", disabled_projects=[proj_b["project_id"]])
    est = AT.estimate_backfill(vault, scope="all")
    assert est["snapshots"] == 2 and est["excluded_snapshots"] == 1
    est_b = AT.estimate_backfill(vault, scope="all", project_ref=proj_b["project_id"])
    assert est_b["snapshots"] == 0 and est_b["blocked_reason"] == "project_disabled"
    enq = AT.enqueue_backfill(vault, scope="all")
    assert enq["matched"] == 2 and enq["enqueued"] == 2 and enq["excluded"] == 1
    proc = AT.process_queue_batch(vault, max_items=10, yield_sec=0.0)
    assert proc["done"] == 2
    assert len(AT.list_work_events(vault, project_id=proj_a["project_id"])["events"]) == 1
    assert len(AT.list_work_events(vault, project_id=proj_b["project_id"])["events"]) == 0
    assert len(AT.list_work_events(vault, project_id=proj_c["project_id"])["events"]) == 1

    # 3. enabled_projects 白名单 + 黑名单叠加 (B 同时出现在黑白名单仍须被排除)
    AT.clear_derived_data(vault, keep_confirmed=False)
    conn = CDB.open_rw(vault)
    try:
        conn.execute("DELETE FROM work_events")
        conn.execute("DELETE FROM autotrack_cursors")
        conn.execute("DELETE FROM autotrack_queue")
        conn.commit()
    finally:
        conn.close()
    AT.update_autotrack_settings(
        vault, mode="assisted",
        enabled_projects=[proj_a["project_id"], proj_b["project_id"]],
        disabled_projects=[proj_b["project_id"]],
    )
    assert AT.estimate_backfill(vault, scope="all")["snapshots"] == 1
    assert AT.enqueue_backfill(vault, scope="all")["enqueued"] == 1
    AT.process_queue_batch(vault, max_items=10, yield_sec=0.0)
    assert len(AT.list_work_events(vault, project_id=proj_a["project_id"])["events"]) == 1
    assert len(AT.list_work_events(vault, project_id=proj_b["project_id"])["events"]) == 0
    assert len(AT.list_work_events(vault, project_id=proj_c["project_id"])["events"]) == 0

    # 4. 已入队后才被用户排除的项目，消费前必须重新检查并跳过；paused 时不得静默消费存量队列
    conn = CDB.open_rw(vault)
    try:
        conn.execute("DELETE FROM autotrack_cursors WHERE snapshot_id=?", (s_c,))
        conn.commit()
    finally:
        conn.close()
    AT.update_autotrack_settings(vault, mode="assisted", enabled_projects=[], disabled_projects=[])
    assert AT.enqueue_backfill(vault, scope="all", project_ref=proj_c["project_id"])["enqueued"] == 1
    AT.update_autotrack_settings(vault, paused=True)
    p_paused = AT.process_queue_batch(vault, max_items=10, yield_sec=0.0)
    assert p_paused["processed"] == 0 and p_paused["skipped"] == "disabled_or_paused"
    # 恢复后将 C 加入黑名单再消费 -> 必须被跳过且零新增事件
    AT.update_autotrack_settings(vault, paused=False, disabled_projects=[proj_c["project_id"]])
    p_skip = AT.process_queue_batch(vault, max_items=10, yield_sec=0.0)
    assert p_skip["skipped_items"] == 1 and p_skip["events_added"] == 0
    assert len(AT.list_work_events(vault, project_id=proj_c["project_id"])["events"]) == 0

    # 5. v0.20.0 正式版禁止启用 auto_organize；模拟旧库遗留 auto_organize 行时须安全降级为 manual（遵循主动开启原则），零事件且不创建正式待办
    with pytest.raises(CDB.PolicyDeniedError):
        AT.update_autotrack_settings(vault, mode="auto_organize")
    conn = CDB.open_rw(vault)
    try:
        conn.execute("DELETE FROM autotrack_cursors WHERE snapshot_id=?", (s_b,))
        conn.execute("DELETE FROM autotrack_queue WHERE snapshot_id=?", (s_b,))
        conn.execute(
            "INSERT OR REPLACE INTO continuity_settings(key, value, updated_at) VALUES('autotrack_mode', 'auto_organize', '2026-12-22T00:00:00Z')"
        )
        conn.commit()
    finally:
        conn.close()
    downgraded = AT.get_autotrack_settings(vault)
    assert downgraded["mode"] == "manual" and downgraded["legacy_mode_downgraded_from"] == "auto_organize"
    assert downgraded["auto_organize_enabled"] is False
    assert AT.enqueue_backfill(vault, scope="all", project_ref=proj_b["project_id"])["enqueued"] == 0
    assert AT.process_queue_batch(vault, max_items=10, yield_sec=0.0)["events_added"] == 0
    assert len(AT.list_work_events(vault, project_id=proj_b["project_id"])["events"]) == 0
    assert len(T.list_tasks(vault, project_ref=proj_b["project_id"])) == 0


def test_concurrent_queue_accept_done_deadlock_and_mcp_cross_project(tmp_path, monkeypatch):
    """P0 安全回归: 并发消费零重复、accept_done 无死锁且防跨项目、MCP 证据/幂等键项目隔离。"""
    import concurrent.futures

    vault = tmp_path / "v_sec"
    proj_a = PH.create_project(vault, "SecA", paths=["E:\\sec_a"])
    proj_b = PH.create_project(vault, "SecB", paths=["E:\\sec_b"])
    AT.update_autotrack_settings(vault, mode="assisted")
    s_a = _write_snap(vault, agent="codex", cwd="E:\\sec_a", session_ref="sa", blocks=[
        {"type": "text", "role": "user", "content": "帮我编写数据库备份校验工具", "ts": "2026-12-22T10:00:00Z"},
    ])
    s_b_pass = _write_snap(vault, agent="codex", cwd="E:\\sec_b", session_ref="sb", blocks=[
        {"type": "tool_result", "call_id": "c1", "content": "615 passed", "is_error": False, "exit_code": 0, "status_known": True},
    ])
    AT.enqueue_snapshots(vault, [s_a])

    # 并发消费同一队列仅产出 1 条事件
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(AT.process_queue_batch, vault, max_items=5, yield_sec=0.0) for _ in range(4)]
        results = [f.result() for f in futs]
    assert sum(r["done"] for r in results) == 1
    evs = AT.list_work_events(vault, project_id=proj_a["project_id"])["events"]
    assert len(evs) == 1

    # confirm + accept_done 无 SQLite 自死锁，且拒绝跨项目 target_task_id
    t_b = T.create_task(vault, proj_b["project_id"], "B项目任务", user_confirmed=True, actor="user")
    with pytest.raises(CDB.ContinuityError):
        AT.review_work_event(vault, evs[0]["event_id"], "accept_done", target_task_id=t_b["task_id"])
    add_res = AT.review_work_event(vault, evs[0]["event_id"], "add_task")
    acc_res = AT.review_work_event(vault, evs[0]["event_id"], "accept_done")
    assert acc_res["ok"] is True
    assert T.get_task(vault, add_res["task_id"])["acceptance_status"] == "accepted"

    # MCP 跨项目挪用工具证据必须降级为 unverified；相同 idempotency_key 跨项目隔离
    monkeypatch.setattr(mcp_server, "SVC_BASE", "http://127.0.0.1:1")
    MP.set_mcp_policy(vault, write_mode="tasks_only", allowed_projects=[proj_a["project_id"], proj_b["project_id"]])
    r_a = AT.submit_work_report(
        vault, project=proj_a["project_id"], event="verification_passed",
        summary="A 项目验证", evidence=[{"snapshot_id": s_b_pass, "block": 0}], idempotency_key="shared-k",
    )
    assert r_a["verification_status"] == "unverified" and r_a["origin"] == "agent_report"
    r_b = AT.submit_work_report(
        vault, project=proj_b["project_id"], event="verification_passed",
        summary="B 项目验证", evidence=[{"snapshot_id": s_b_pass, "block": 0}], idempotency_key="shared-k",
    )
    assert r_b["deduplicated"] is False and r_b["event_id"] != r_a["event_id"]
    assert r_b["verification_status"] == "passed" and r_b["origin"] == "tool_structured"

    # 切回 manual 后存量队列绝不继续后台消费
    s_a2 = _write_snap(vault, agent="codex", cwd="E:\\sec_a", session_ref="sa2", blocks=[
        {"type": "text", "role": "user", "content": "帮我追加日志脱敏测试", "ts": "2026-12-22T11:00:00Z"},
    ])
    AT.enqueue_snapshots(vault, [s_a2])
    AT.update_autotrack_settings(vault, mode="manual")
    res_off = AT.process_queue_batch(vault, max_items=5, yield_sec=0.0)
    assert res_off["processed"] == 0 and res_off["skipped"] == "disabled_or_paused"
    assert len(AT.list_work_events(vault, project_id=proj_a["project_id"])["events"]) == 2  # 仅原事件 + r_a


def test_rc2_confirm_done_vs_accept_atomicity_and_undo(tmp_path):
    """RC2 P0: confirm_done 不自动验收、accept 单独验收、单事务故障回滚、并发 revision 冲突、撤销回退正式任务。"""
    import sqlite3

    vault = tmp_path / "v_rc2_tx"
    proj = PH.create_project(vault, "TxApp", paths=["E:\\tx_app"], workstreams=["研发", "官网"])
    AT.update_autotrack_settings(vault, mode="assisted")
    s1 = _write_snap(vault, agent="codex", cwd="E:\\tx_app", session_ref="s_tx", blocks=[
        {"type": "text", "role": "user", "content": "帮我实现 SQLite 数据库迁移校验", "ts": "2026-12-22T09:00:00Z"},
        {"type": "text", "role": "assistant", "content": "已完成 SQLite 数据库迁移校验代码开发。", "ts": "2026-12-22T09:10:00Z"},
    ])
    AT.ingest_snapshot(vault, s1)
    evs = AT.list_work_events(vault, project_id=proj["project_id"])["events"]
    req_ev = [e for e in evs if e["event_type"] == "task_requested"][0]
    done_ev = [e for e in evs if e["event_type"] == "completion_reported"][0]

    # 1. 加入待办 + 重复点击幂等
    r_add = AT.review_work_event(vault, req_ev["event_id"], "add_task", title="SQLite 数据库迁移校验")
    r_add2 = AT.review_work_event(vault, req_ev["event_id"], "add_task", title="重复标题")
    assert r_add["ok"] and r_add2.get("deduplicated") is True and r_add2["task_id"] == r_add["task_id"]
    tid = r_add["task_id"]

    # 2. 确认完成 != 验收通过
    r_cd = AT.review_work_event(vault, done_ev["event_id"], "confirm_done", target_task_id=tid)
    assert r_cd["ok"] and r_cd["acceptance_status"] == "pending"
    t_mid = T.get_task(vault, tid)
    assert t_mid["status"] == "done" and t_mid["acceptance_status"] == "pending" and t_mid["user_confirmed"] is True

    # 3. 撤销 confirm_done 必须原子回退正式任务状态 (不再残留错误 done 状态!)
    undos = AT.list_undo_log(vault, project_id=proj["project_id"])
    cd_undo = [u for u in undos if u["action"] == "review_confirm_done"][0]
    u_ok = AT.undo_autotrack(vault, cd_undo["undo_id"])
    assert u_ok["ok"] is True
    t_back = T.get_task(vault, tid)
    assert t_back["status"] == "todo" and t_back["acceptance_status"] == "pending"

    # 4. 单独验收 accept 不修改任务 status 为 done；revision 过期冲突拒写
    with pytest.raises(CDB.RevisionConflictError):
        AT.review_work_event(vault, done_ev["event_id"], "accept", target_task_id=tid, expected_task_revision=999)
    r_acc = AT.review_work_event(vault, done_ev["event_id"], "accept", target_task_id=tid)
    assert r_acc["ok"] and r_acc["acceptance_status"] == "accepted"
    t_acc = T.get_task(vault, tid)
    assert t_acc["status"] == "todo" and t_acc["acceptance_status"] == "accepted"

    # 5. 故障注入: 模拟在更新 work_events 时触发 SQLite 异常 -> tasks 与 work_events 均必须完整回滚!
    s2 = _write_snap(vault, agent="codex", cwd="E:\\tx_app", session_ref="s_tx2", blocks=[
        {"type": "text", "role": "user", "content": "帮我制作版本变更说明文档", "ts": "2026-12-22T09:20:00Z"},
    ])
    AT.ingest_snapshot(vault, s2)
    ev2 = [e for e in AT.list_work_events(vault, project_id=proj["project_id"])["events"] if "变更说明" in e["summary"]][0]
    conn = CDB.open_rw(vault)
    try:
        conn.execute(
            f"CREATE TRIGGER fail_we_upd BEFORE UPDATE ON work_events WHEN NEW.event_id='{ev2['event_id']}' BEGIN SELECT RAISE(ABORT,'injected failure'); END"
        )
        conn.commit()
    finally:
        conn.close()
    tasks_before = len(T.list_tasks(vault, project_ref=proj["project_id"]))
    with pytest.raises(sqlite3.DatabaseError):
        AT.review_work_event(vault, ev2["event_id"], "add_task")
    # 任务没有多出一条，事件仍保持 pending!
    assert len(T.list_tasks(vault, project_ref=proj["project_id"])) == tasks_before
    ev2_now = AT.get_work_event_evidence(vault, ev2["event_id"])
    assert ev2_now["review_status"] == "pending" and ev2_now["matched_task_id"] == ""


def test_rc2_deliverable_separation_retry_recovery_and_ignore_sticky(tmp_path):
    """RC2 P0: SQLite 迁移 vs 备份不误并、官网首页 vs 视频旁白不误并、重试成功不被旧失败永久污染、清除派生保留已忽略记录。"""
    tasks = [
        {"task_id": "t_mig", "project_id": "p1", "workstream_id": "ws1", "title": "实现 SQLite 数据库迁移", "description": "", "status": "in_progress", "user_confirmed": True, "source_kind": "manual", "archived": False},
        {"task_id": "t_web", "project_id": "p1", "workstream_id": "ws2", "title": "完成官网首页重构", "description": "", "status": "in_progress", "user_confirmed": True, "source_kind": "manual", "archived": False},
    ]
    e_bak, _ = AE.extract_events_from_message(RawMessage("cv_1", 0, "s1", "p1", "E:\\p", "codex", "user", "帮我做一个 SQLite 数据库备份功能"))
    tid1, act1, _, _ = AM.match_event_to_task(e_bak[0], tasks, last_active_task_by_session={"s1": "t_mig"})
    assert act1 == "new_task_candidate" and tid1 == ""

    e_vid, _ = AE.extract_events_from_message(RawMessage("cv_2", 0, "s1", "p1", "E:\\p", "codex", "user", "我们继续优化官网视频旁白"))
    tid2, act2, _, _ = AM.match_event_to_task(e_vid[0], tasks, last_active_task_by_session={"s1": "t_web"})
    assert act2 != "auto_link" and tid2 != "t_web"

    # 句内转折冲突 + 重试后通过不被旧失败永久污染
    e_cf, _ = AE.extract_events_from_message(RawMessage("cv_3", 0, "s2", "p1", "E:\\p", "codex", "assistant", "测试已经通过，正式部署失败。"))
    assert e_cf and "CONFLICT_PARTIAL_FAILURE" in e_cf[0].conflict_flags

    vault = tmp_path / "v_rc2_retry"
    proj = PH.create_project(vault, "RetryApp", paths=["E:\\retry_app"])
    AT.update_autotrack_settings(vault, mode="assisted")
    sr = _write_snap(vault, agent="codex", cwd="E:\\retry_app", session_ref="sr", blocks=[
        {"type": "tool_result", "call_id": "c1", "content": "1 failed\nexit_code=1", "is_error": True, "exit_code": 1, "status_known": True},
        {"type": "tool_result", "call_id": "c2", "content": "10 passed\nexit_code=0", "is_error": False, "exit_code": 0, "status_known": True},
        {"type": "text", "role": "assistant", "content": "所有测试已全部通过，可以检查效果。"},
    ])
    AT.ingest_snapshot(vault, sr)
    evs_r = AT.list_work_events(vault, project_id=proj["project_id"])["events"]
    claim = [e for e in evs_r if e["event_type"] == "completion_reported"][0]
    assert not claim["conflict_flags"]  # 后续重试已通过，不再永久标冲突!
    assert any("重试" in r for r in claim["reasons"])

    # 已忽略事项在普通重扫及默认 clear_derived_data 后不重复出现
    s_ig = _write_snap(vault, agent="codex", cwd="E:\\retry_app", session_ref="sig", blocks=[
        {"type": "text", "role": "user", "content": "帮我补充一段临时测试备注"},
    ])
    AT.ingest_snapshot(vault, s_ig)
    ig_ev = [e for e in AT.list_work_events(vault, project_id=proj["project_id"])["events"] if "临时测试备注" in e["summary"]][0]
    AT.review_work_event(vault, ig_ev["event_id"], "ignore")
    AT.clear_derived_data(vault, project_id=proj["project_id"], keep_confirmed=False)  # 默认 include_rejected=False
    AT.ingest_snapshot(vault, s_ig)
    ig_after = [e for e in AT.list_work_events(vault, project_id=proj["project_id"])["events"] if "临时测试备注" in e["summary"]]
    assert len(ig_after) == 1 and ig_after[0]["review_status"] == "rejected"

    # 暂停/排除后 MCP 主动汇报亦被拒绝
    MP.set_mcp_policy(vault, write_mode="tasks_only", allowed_projects=[proj["project_id"]])
    AT.update_autotrack_settings(vault, disabled_projects=[proj["project_id"]])
    with pytest.raises(CDB.PolicyDeniedError):
        AT.submit_work_report(vault, project=proj["project_id"], event="task_progressed", summary="排除项目不得写入")

    # 邀请条关闭持久化
    AT.update_autotrack_settings(vault, mode="manual", disabled_projects=[], invite_dismissed=True)
    assert AT.get_autotrack_settings(vault)["invite_dismissed"] is True


def test_v0200_final_product_convergence_matrix(tmp_path):
    """Phase A/C 最终安全矩阵: Manual 默认 0/0, Assisted 零正式任务篡改, auto_organize 全入口封禁且旧库安全降级。"""
    import cv_server as S
    import urllib.request, urllib.error, json as _json, threading

    vault = tmp_path / "v_final_gate"
    proj = PH.create_project(vault, "FinalProj", paths=["E:\\final_p"])
    pid = proj["project_id"]
    t0 = T.create_task(vault, pid, "修复登录超时问题", status="in_progress", user_confirmed=True, actor="user")
    rev0 = t0["revision"]

    # 1. Manual 默认: 0 工作事件、0 自动任务
    assert AT.get_autotrack_settings(vault)["mode"] == "manual"
    s1 = _write_snap(vault, agent="codex", cwd="E:\\final_p", session_ref="fs1", blocks=[
        {"type": "text", "role": "user", "content": "帮我新增导出 PDF 报告功能", "ts": "2026-12-22T10:00:00Z"},
        {"type": "text", "role": "assistant", "content": "已完成修复登录超时问题，所有测试全部通过。", "ts": "2026-12-22T10:05:00Z"},
    ])
    assert AT.enqueue_snapshots(vault, [s1]) == 0
    assert AT.process_queue_batch(vault, max_items=10, yield_sec=0.0)["events_added"] == 0
    assert len(AT.list_work_events(vault, project_id=pid)["events"]) == 0
    assert len(T.list_tasks(vault, project_ref=pid)) == 1

    # 2. Assisted 模式: 只写独立候选，绝不写正式 tasks 表、不写 autotrack_task_reports、不产生 auto_link、不污染会话缓存
    AT.update_autotrack_settings(vault, mode="assisted")
    AT.ingest_snapshot(vault, s1)
    evs_s1 = AT.list_work_events(vault, project_id=pid)["events"]
    assert len(evs_s1) >= 1
    assert all(e["match_action"] != "auto_link" for e in evs_s1)
    assert any(e["match_action"] == "candidate_link" and e["matched_task_id"] == t0["task_id"] for e in evs_s1)
    assert len(T.list_tasks(vault, project_ref=pid)) == 1
    t_after = T.get_task(vault, t0["task_id"])
    assert t_after["status"] == "in_progress"
    assert t_after["acceptance_status"] == "pending"
    assert t_after["revision"] == rev0
    conn = CDB.open_ro(vault)
    try:
        assert conn.execute("SELECT COUNT(*) FROM autotrack_task_reports").fetchone()[0] == 0
        _sw, _lt = AT._load_session_context(conn, pid)
        assert "fs1" not in _lt  # 未确认候选不得进入后续会话活动任务缓存!
    finally:
        conn.close()

    # 2b. 忽略/拆分候选必须清理任何遗留 autotrack_task_reports 行
    linked_cand = next(e for e in evs_s1 if e["matched_task_id"] == t0["task_id"])
    conn = CDB.open_rw(vault)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO autotrack_task_reports VALUES('rep_legacy',?,?,?,?,?,?,?,?,?,?)",
            (t0["task_id"], pid, linked_cand["event_id"], "codex", "completion_reported", "agent_report", "legacy", "unverified", "[]", "2026-12-22T10:05:00Z"),
        )
        conn.commit()
    finally:
        conn.close()
    AT.review_work_event(vault, linked_cand["event_id"], "ignore")
    conn = CDB.open_ro(vault)
    try:
        assert conn.execute("SELECT COUNT(*) FROM autotrack_task_reports WHERE event_id=?", (linked_cand["event_id"],)).fetchone()[0] == 0
    finally:
        conn.close()

    # 2c. MCP 主动汇报在用户确认前同样只写 candidate_link，不写入 autotrack_task_reports
    MP.set_mcp_policy(vault, write_mode="tasks_only", allowed_projects=[pid])
    mcp_rep = AT.submit_work_report(vault, project=pid, task=t0["task_id"], event="task_progressed", summary="MCP 汇报进度（待确认）")
    conn = CDB.open_ro(vault)
    try:
        ev_m = conn.execute("SELECT match_action FROM work_events WHERE event_id=?", (mcp_rep["event_id"],)).fetchone()
        assert ev_m and ev_m["match_action"] == "candidate_link"
        assert conn.execute("SELECT COUNT(*) FROM autotrack_task_reports WHERE event_id=?", (mcp_rep["event_id"],)).fetchone()[0] == 0
    finally:
        conn.close()
    # 用户确认后才正式写入 user_linked 与 autotrack_task_reports；撤销后清除!
    AT.review_work_event(vault, mcp_rep["event_id"], "link_task", target_task_id=t0["task_id"])
    undo_link_id = AT.list_undo_log(vault, project_id=pid)[0]["undo_id"]
    conn = CDB.open_ro(vault)
    try:
        assert conn.execute("SELECT match_action FROM work_events WHERE event_id=?", (mcp_rep["event_id"],)).fetchone()["match_action"] == "user_linked"
        assert conn.execute("SELECT COUNT(*) FROM autotrack_task_reports WHERE event_id=?", (mcp_rep["event_id"],)).fetchone()[0] == 1
    finally:
        conn.close()
    AT.undo_autotrack(vault, undo_link_id)
    conn = CDB.open_ro(vault)
    try:
        assert conn.execute("SELECT COUNT(*) FROM autotrack_task_reports WHERE event_id=?", (mcp_rep["event_id"],)).fetchone()[0] == 0
    finally:
        conn.close()
    MP.set_mcp_policy(vault, write_mode="disabled")

    # 3. 模拟 DB 被旧版写入 auto_organize -> 读取安全降级为 manual 且 ingest 零事件/零任务
    conn = CDB.open_rw(vault)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO continuity_settings(key, value, updated_at) VALUES('autotrack_mode','auto_organize','2026-12-22T00:00:00Z')"
        )
        conn.commit()
    finally:
        conn.close()
    assert AT.get_autotrack_settings(vault)["mode"] == "manual"
    assert AT.get_autotrack_settings(vault)["legacy_mode_downgraded_from"] == "auto_organize"
    s2 = _write_snap(vault, agent="codex", cwd="E:\\final_p", session_ref="fs2", blocks=[
        {"type": "text", "role": "user", "content": "帮我编写发布前检查脚本", "ts": "2026-12-22T10:15:00Z"},
    ])
    assert AT.ingest_snapshot(vault, s2)["events_added"] == 0
    assert len(T.list_tasks(vault, project_ref=pid)) == 1  # 仍为 1，绝未 auto_create!

    # 4. HTTP API 封禁 auto_organize -> 403 且不破坏原数据; 更新设置时保存 legacy 备份
    srv, _ = S.build_vault_server(vault, 0, strict_port=True)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        port = srv.server_address[1]
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/autotrack/settings",
            data=_json.dumps({"mode": "auto_organize"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req, timeout=5)
        assert exc_info.value.code == 403
        # 切换为 manual 时保留 legacy backup
        AT.update_autotrack_settings(vault, mode="manual")
        conn = CDB.open_ro(vault)
        try:
            bak = conn.execute("SELECT value FROM continuity_settings WHERE key='autotrack_legacy_mode_backup'").fetchone()
            assert bak and bak["value"] == "auto_organize"
        finally:
            conn.close()
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=3)

    # 5. CLI 不再接受 auto_organize
    import argparse, cv_cli_continuity as CLI_C
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    CLI_C.register_continuity_cli(sub)
    with pytest.raises(SystemExit):
        ap.parse_args(["autotrack", "mode", "auto_organize"])

    # 6. 撤销保护: 用户后续手动编辑任务后，撤销旧事件操作绝不覆盖新内容
    AT.update_autotrack_settings(vault, mode="assisted")
    AT.ingest_snapshot(vault, s2)
    evs_f = [e for e in AT.list_work_events(vault, project_id=pid)["events"] if "发布前检查脚本" in e["summary"]]
    r_add = AT.review_work_event(vault, evs_f[0]["event_id"], "add_task")
    undo_id = AT.list_undo_log(vault, project_id=pid)[0]["undo_id"]
    T.update_task(vault, r_add["task_id"], title="手动修改后的新标题")
    u_res = AT.undo_autotrack(vault, undo_id)
    assert u_res["ok"] is False
    assert T.get_task(vault, r_add["task_id"])["title"] == "手动修改后的新标题"

    # 7. MCP 默认禁写未扩大
    assert MP.get_mcp_policy(vault)["write_mode"] == "disabled"

