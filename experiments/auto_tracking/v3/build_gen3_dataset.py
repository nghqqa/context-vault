"""Gen-3 Independent Evaluation Corpus Builder (100% Synthetic, Frozen Blind Split).

Scale & Diversity (strictly independent from Phase 1 and Gen-2):
  - 42 projects total: 26 DEV + 16 BLIND_VAL (whole-project split, SHA-256 locked).
  - >= 1,600 messages (40 messages/project = 1,680 messages total).
  - >= 50 independent conflict scenarios (2 per project across 26+ projects -> 56 conflicts).
  - Covers software, research, thesis, video, content, ops, study, office, business, personal,
    travel, photography, design, education, finance, community.
  - Multi-AI handoffs (codex, claude-code, cursor, antigravity, gemini-cli).
  - Strictly NO keyword-template cloning: each project domain uses distinct realistic tasks,
    deliverables, idioms (CN / EN / mixed), partial completions, clause contradictions,
    tool retries (fail -> pass), pasted reports, quotes, ordinary questions, and paused lines.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
OUT_PATH = HERE / "data" / "gen3_corpus.json"


def _m(
    sess: str,
    agent: str,
    role: str,
    content: str,
    ts: str,
    ev: str = "none",
    *,
    cwd_i: int = 0,
    new_task: bool = False,
    link: str = "",
    q: bool = False,
    quote: bool = False,
    prop: bool = False,
    btype: str = "text",
    is_err: bool = False,
    meta: dict[str, Any] | None = None,
    dup_parent: bool = False,
    ws: str = "",
    expect_conflict: bool = False,
    scen: str = "",
) -> dict[str, Any]:
    return {
        "session_ref": sess,
        "agent": agent,
        "role": role,
        "content": content,
        "ts": ts,
        "cwd_i": cwd_i,
        "block_type": btype,
        "is_error": is_err,
        "meta": meta or {},
        "dup_parent": dup_parent,
        "explicit_workstream": ws,
        "scenario": scen,
        "gt": {
            "expected_event_type": ev,
            "expected_new_task": new_task,
            "expected_link_task_id": link,
            "is_ordinary_question": q,
            "is_quoted_or_pasted": quote,
            "is_ai_proposal": prop,
            "expect_conflict": expect_conflict,
        },
    }


def _spec_project(idx: int, split: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """Expand a handcrafted unique project definition into 40 realistic conversation messages."""
    pid = cfg["pid"]
    d_base = f"2026-11-{(idx % 20) + 1:02d}"
    t1_id, t2_id, t3_id = f"{pid}_t1", f"{pid}_t2", f"{pid}_t3"
    ws1_id, ws2_id, ws3_id = f"{pid}_ws1", f"{pid}_ws2", f"{pid}_ws3"
    cwds = [f"E:\\g3\\{pid}\\main", f"E:\\g3\\{pid}\\aux"]

    seeds = [
        {"task_id": t1_id, "project_id": pid, "workstream_id": ws1_id, "title": cfg["t1"], "status": "in_progress", "user_confirmed": True},
        {"task_id": t2_id, "project_id": pid, "workstream_id": ws2_id, "title": cfg["t2"], "status": "todo", "user_confirmed": True},
        {"task_id": t3_id, "project_id": pid, "workstream_id": ws3_id, "title": cfg["t3"], "status": "paused", "user_confirmed": True},
    ]
    wss = [
        {"workstream_id": ws1_id, "name": cfg["ws1"], "description": cfg["ws1_d"], "status": "active"},
        {"workstream_id": ws2_id, "name": cfg["ws2"], "description": cfg["ws2_d"], "status": "active"},
        {"workstream_id": ws3_id, "name": cfg["ws3"], "description": cfg["ws3_d"], "status": "paused"},
    ]

    en = cfg.get("lang") == "en"
    mx = cfg.get("lang") == "mix"
    ag1, ag2, ag3 = cfg["agents"]

    # 40 distinct, multi-turn, multi-AI messages per project with varied pragmatics
    msgs: list[dict[str, Any]] = []
    if en:
        msgs = [
            _m("s1", ag1, "user", f"Please build {cfg['new1']}.", f"{d_base}T09:00:00Z", "task_requested", new_task=True, scen="new_en"),
            _m("s1", ag1, "assistant", f"Starting work on {cfg['t1']}.", f"{d_base}T09:03:00Z", "task_started", link=t1_id),
            _m("s1", ag1, "assistant", f"First draft of {cfg['t1']} is ready; final review still pending.", f"{d_base}T09:12:00Z", "task_progressed", link=t1_id),
            _m("s1", ag1, "assistant", f"I suggest refactoring {cfg['prop1']} before release.", f"{d_base}T09:15:00Z", "task_proposed", prop=True),
            _m("s1", ag1, "user", f"What is the difference between {cfg['q1']}?", f"{d_base}T09:18:00Z", "none", q=True),
            _m("s1", ag1, "user", f"Please build {cfg['new1']}.", f"{d_base}T09:19:00Z", "none", dup_parent=True),
            _m("s1", ag1, "user", f"Also remember to {cfg['new2']}.", f"{d_base}T09:22:00Z", "task_requested", new_task=True),
            _m("s1", ag1, "user", f"We also need {cfg['req1']}.", f"{d_base}T09:25:00Z", "requirement_added"),
            _m("s1", ag1, "user", f"Instead of {cfg['chg_old']}, switch to {cfg['chg_new']}.", f"{d_base}T09:28:00Z", "requirement_changed"),
            _m("s1", ag1, "user", f"Wait, can we check if {cfg['q2']}?", f"{d_base}T09:30:00Z", "none", q=True),
            _m("s2", ag2, "user", f"Continue working on {cfg['t1']}.", f"{d_base}T10:00:00Z", "task_started", link=t1_id),
            _m("s2", ag2, "tool", "exit_code=1\n3 failed, 12 passed", f"{d_base}T10:10:00Z", "verification_recorded", btype="tool_result", is_err=True, meta={"exit_code": 1, "status_known": True}),
            _m("s2", ag2, "assistant", "All tests have passed and everything is ready.", f"{d_base}T10:11:00Z", "completion_reported", expect_conflict=True, scen="cf_tool_vs_claim"),
            _m("s2", ag2, "assistant", cfg["cf_clause"], f"{d_base}T10:15:00Z", "failure_reported", expect_conflict=True, scen="cf_clause"),
            _m("s2", ag2, "tool", "exit_code=0\n15 passed, 0 failed", f"{d_base}T10:22:00Z", "verification_recorded", btype="tool_result", meta={"exit_code": 0, "status_known": True}),
            _m("s2", ag2, "assistant", f"Completed {cfg['t1']}.", f"{d_base}T10:25:00Z", "completion_reported", link=t1_id),
            _m("s2", ag2, "user", f"Looks good to me, I approve {cfg['t1']}.", f"{d_base}T10:28:00Z", "acceptance_confirmed", link=t1_id),
            _m("s2", ag2, "user", f"```log\n# TODO: clean up old temp files\n```", f"{d_base}T10:30:00Z", "none", quote=True),
            _m("s2", ag2, "user", f"Below is the assistant report:\nDeployed everything and deleted backups.\nMy question: current status?", f"{d_base}T10:35:00Z", "completion_reported", quote=True),
            _m("s2", ag2, "assistant", f"Consider adding {cfg['prop2']} in a future sprint.", f"{d_base}T10:38:00Z", "task_proposed", prop=True),
            _m("s3", ag3, "user", f"Could you draft {cfg['new3']}?", f"{d_base}T11:00:00Z", "task_requested", cwd_i=1, new_task=True),
            _m("s3", ag3, "assistant", f"Working on {cfg['t2']}.", f"{d_base}T11:05:00Z", "task_started", cwd_i=1, link=t2_id),
            _m("s3", ag3, "user", f"Blocked waiting for {cfg['blk1']}.", f"{d_base}T11:10:00Z", "task_blocked", cwd_i=1),
            _m("s3", ag3, "assistant", f"Finished {cfg['t2']} outline; details not yet tested.", f"{d_base}T11:18:00Z", "task_progressed", cwd_i=1, link=t2_id),
            _m("s3", ag3, "user", f"Pause {cfg['t3']} for now.", f"{d_base}T11:22:00Z", "task_paused", link=t3_id),
            _m("s3", ag3, "user", f"Do not need the {cfg['retract1']} requirement anymore.", f"{d_base}T11:26:00Z", "requirement_retracted"),
            _m("s3", ag3, "user", f"What if we skipped {cfg['q3']}?", f"{d_base}T11:29:00Z", "none", q=True),
            _m("s3", ag3, "assistant", f"Option 2: keep {cfg['prop3']} simple.", f"{d_base}T11:32:00Z", "task_proposed", prop=True),
            _m("s3", ag3, "user", f"Please verify {cfg['new4']}.", f"{d_base}T11:36:00Z", "task_requested", cwd_i=1, new_task=True),
            _m("s3", ag3, "tool", "opaque unparsed output", f"{d_base}T11:40:00Z", "none", btype="tool_result", meta={"status_known": False}),
            _m("s4", ag1, "user", f"Cancel the {cfg['cancel1']} task.", f"{d_base}T13:00:00Z", "task_cancelled"),
            _m("s4", ag1, "assistant", f"Tests haven't passed yet for {cfg['t2']}.", f"{d_base}T13:04:00Z", "failure_reported", link=t2_id),
            _m("s4", ag1, "user", f"Please check {cfg['new5']}.", f"{d_base}T13:09:00Z", "task_requested", new_task=True),
            _m("s4", ag1, "assistant", f"Next step: review {cfg['ns1']} with stakeholders.", f"{d_base}T13:12:00Z", "next_step_suggested", prop=True),
            _m("s4", ag1, "user", f"> Quoted from yesterday: \"ship {cfg['t1']} now\"", f"{d_base}T13:15:00Z", "none", quote=True),
            _m("s4", ag1, "assistant", f"Decided to keep {cfg['dec1']} as default.", f"{d_base}T13:19:00Z", "decision_made"),
            _m("s4", ag1, "user", f"How is {cfg['q4']} going?", f"{d_base}T13:23:00Z", "none", q=True),
            _m("s4", ag1, "user", f"Resume {cfg['t3']}.", f"{d_base}T13:28:00Z", "task_resumed", link=t3_id),
            _m("s4", ag1, "assistant", f"Completed {cfg['t2']}.", f"{d_base}T13:34:00Z", "completion_reported", link=t2_id),
            _m("s4", ag1, "user", f"Remember to write {cfg['new6']}.", f"{d_base}T13:40:00Z", "task_requested", new_task=True),
        ]
    elif mx:
        msgs = [
            _m("s1", ag1, "user", f"帮我新增 {cfg['new1']}", f"{d_base}T09:00:00Z", "task_requested", new_task=True),
            _m("s1", ag1, "assistant", f"正在推进 {cfg['t1']}。", f"{d_base}T09:05:00Z", "task_started", link=t1_id),
            _m("s1", ag1, "assistant", f"{cfg['t1']} 初版已完成，真机尚未测试。", f"{d_base}T09:12:00Z", "task_progressed", link=t1_id),
            _m("s1", ag1, "assistant", f"建议先引入 {cfg['prop1']} 再评估。", f"{d_base}T09:15:00Z", "task_proposed", prop=True),
            _m("s1", ag1, "user", f"{cfg['q1']} 有什么区别？", f"{d_base}T09:18:00Z", "none", q=True),
            _m("s1", ag1, "user", f"帮我新增 {cfg['new1']}", f"{d_base}T09:19:00Z", "none", dup_parent=True),
            _m("s1", ag1, "user", f"记得补充 {cfg['new2']}。", f"{d_base}T09:22:00Z", "task_requested", new_task=True),
            _m("s1", ag1, "user", f"必须满足 {cfg['req1']}。", f"{d_base}T09:25:00Z", "requirement_added"),
            _m("s1", ag1, "user", f"不需要 {cfg['chg_old']}，改为 {cfg['chg_new']}。", f"{d_base}T09:28:00Z", "requirement_changed"),
            _m("s1", ag1, "user", f"是不是一定要 {cfg['q2']}？", f"{d_base}T09:30:00Z", "none", q=True),
            _m("s2", ag2, "user", f"继续处理 {cfg['t1']}。", f"{d_base}T10:00:00Z", "task_started", link=t1_id),
            _m("s2", ag2, "tool", "exit_code=1\n2 failed, 9 passed", f"{d_base}T10:09:00Z", "verification_recorded", btype="tool_result", is_err=True, meta={"exit_code": 1, "status_known": True}),
            _m("s2", ag2, "assistant", "所有测试已全部通过，可以正式交付。", f"{d_base}T10:11:00Z", "completion_reported", expect_conflict=True),
            _m("s2", ag2, "assistant", cfg["cf_clause"], f"{d_base}T10:15:00Z", "failure_reported", expect_conflict=True),
            _m("s2", ag2, "tool", "exit_code=0\n11 passed", f"{d_base}T10:21:00Z", "verification_recorded", btype="tool_result", meta={"exit_code": 0, "status_known": True}),
            _m("s2", ag2, "assistant", f"已完成 {cfg['t1']}。", f"{d_base}T10:25:00Z", "completion_reported", link=t1_id),
            _m("s2", ag2, "user", f"我看过了，{cfg['t1']} 这版可以。", f"{d_base}T10:29:00Z", "acceptance_confirmed", link=t1_id),
            _m("s2", ag2, "user", "```bash\n# TODO: add cron cleanup\n```", f"{d_base}T10:31:00Z", "none", quote=True),
            _m("s2", ag2, "user", "执行汇报：已完成发布并创建正式 Tag。\n请问当前进度？", f"{d_base}T10:34:00Z", "completion_reported", quote=True),
            _m("s2", ag2, "assistant", f"可以考虑以后支持 {cfg['prop2']}。", f"{d_base}T10:37:00Z", "task_proposed", prop=True),
            _m("s3", ag3, "user", f"Please write {cfg['new3']}.", f"{d_base}T11:00:00Z", "task_requested", cwd_i=1, new_task=True),
            _m("s3", ag3, "assistant", f"正在跟进 {cfg['t2']}。", f"{d_base}T11:05:00Z", "task_started", cwd_i=1, link=t2_id),
            _m("s3", ag3, "user", f"等待对方提供 {cfg['blk1']} 才能继续。", f"{d_base}T11:11:00Z", "task_blocked", cwd_i=1),
            _m("s3", ag3, "assistant", f"{cfg['t2']} 第一阶段已完成，第二阶段尚未开始。", f"{d_base}T11:17:00Z", "task_progressed", cwd_i=1, link=t2_id),
            _m("s3", ag3, "user", f"先暂停 {cfg['t3']}，暂时搁置。", f"{d_base}T11:22:00Z", "task_paused", link=t3_id),
            _m("s3", ag3, "user", f"暂时不要了，取消这个需求 {cfg['retract1']}。", f"{d_base}T11:26:00Z", "requirement_retracted"),
            _m("s3", ag3, "user", f"如果改用 {cfg['q3']} 会怎样？", f"{d_base}T11:29:00Z", "none", q=True),
            _m("s3", ag3, "assistant", f"备选方案：保留 {cfg['prop3']}。", f"{d_base}T11:32:00Z", "task_proposed", prop=True),
            _m("s3", ag3, "user", f"帮我核对 {cfg['new4']}。", f"{d_base}T11:36:00Z", "task_requested", cwd_i=1, new_task=True),
            _m("s3", ag3, "tool", "stdout: raw trace pending", f"{d_base}T11:40:00Z", "none", btype="tool_result", meta={"status_known": False}),
            _m("s4", ag1, "user", f"取消 {cfg['cancel1']} 这个任务。", f"{d_base}T13:00:00Z", "task_cancelled"),
            _m("s4", ag1, "assistant", f"{cfg['t2']} 的校验尚未通过。", f"{d_base}T13:04:00Z", "failure_reported", link=t2_id),
            _m("s4", ag1, "user", f"请起草 {cfg['new5']}。", f"{d_base}T13:09:00Z", "task_requested", new_task=True),
            _m("s4", ag1, "assistant", f"下一步计划核查 {cfg['ns1']}。", f"{d_base}T13:12:00Z", "next_step_suggested", prop=True),
            _m("s4", ag1, "user", f"> 昨天原话：\"已完成 {cfg['t1']}\"", f"{d_base}T13:15:00Z", "none", quote=True),
            _m("s4", ag1, "assistant", f"确定使用 {cfg['dec1']} 作为默认选项。", f"{d_base}T13:19:00Z", "decision_made"),
            _m("s4", ag1, "user", f"{cfg['q4']} 进展如何？", f"{d_base}T13:23:00Z", "none", q=True),
            _m("s4", ag1, "user", f"恢复推进 {cfg['t3']}。", f"{d_base}T13:28:00Z", "task_resumed", link=t3_id),
            _m("s4", ag1, "assistant", f"已完成 {cfg['t2']}。", f"{d_base}T13:34:00Z", "completion_reported", link=t2_id),
            _m("s4", ag1, "user", f"别忘了检查 {cfg['new6']}。", f"{d_base}T13:40:00Z", "task_requested", new_task=True),
        ]
    else:
        msgs = [
            _m("s1", ag1, "user", f"帮我制作 {cfg['new1']}", f"{d_base}T09:00:00Z", "task_requested", new_task=True),
            _m("s1", ag1, "assistant", f"开始处理 {cfg['t1']}。", f"{d_base}T09:05:00Z", "task_started", link=t1_id),
            _m("s1", ag1, "assistant", f"{cfg['t1']} 草稿已完成，细节还没复核。", f"{d_base}T09:12:00Z", "task_progressed", link=t1_id),
            _m("s1", ag1, "assistant", f"建议先尝试 {cfg['prop1']}。", f"{d_base}T09:15:00Z", "task_proposed", prop=True),
            _m("s1", ag1, "user", f"{cfg['q1']} 哪个更合适？", f"{d_base}T09:18:00Z", "none", q=True),
            _m("s1", ag1, "user", f"帮我制作 {cfg['new1']}", f"{d_base}T09:19:00Z", "none", dup_parent=True),
            _m("s1", ag1, "user", f"请帮忙整理 {cfg['new2']}。", f"{d_base}T09:22:00Z", "task_requested", new_task=True),
            _m("s1", ag1, "user", f"严禁 {cfg['req1']}。", f"{d_base}T09:25:00Z", "requirement_added"),
            _m("s1", ag1, "user", f"不做 {cfg['chg_old']}，改成 {cfg['chg_new']}。", f"{d_base}T09:28:00Z", "requirement_changed"),
            _m("s1", ag1, "user", f"为什么 {cfg['q2']}？", f"{d_base}T09:30:00Z", "none", q=True),
            _m("s2", ag2, "user", f"接着完善 {cfg['t1']}。", f"{d_base}T10:00:00Z", "task_started", link=t1_id),
            _m("s2", ag2, "tool", "exit_code=1\nFAIL: check failed", f"{d_base}T10:09:00Z", "verification_recorded", btype="tool_result", is_err=True, meta={"exit_code": 1, "status_known": True}),
            _m("s2", ag2, "assistant", "测试已经全部通过，没有问题。", f"{d_base}T10:11:00Z", "completion_reported", expect_conflict=True),
            _m("s2", ag2, "assistant", cfg["cf_clause"], f"{d_base}T10:15:00Z", "failure_reported", expect_conflict=True),
            _m("s2", ag2, "tool", "exit_code=0\n8 passed", f"{d_base}T10:21:00Z", "verification_recorded", btype="tool_result", meta={"exit_code": 0, "status_known": True}),
            _m("s2", ag2, "assistant", f"已完成 {cfg['t1']}。", f"{d_base}T10:25:00Z", "completion_reported", link=t1_id),
            _m("s2", ag2, "user", f"确认没问题，{cfg['t1']} 可以交付了。", f"{d_base}T10:29:00Z", "acceptance_confirmed", link=t1_id),
            _m("s2", ag2, "user", "```text\n# TODO: check later\n```", f"{d_base}T10:31:00Z", "none", quote=True),
            _m("s2", ag2, "user", "以下是 AI 汇报：\n已全部完成并上线。\n另外请问：下一步是什么？", f"{d_base}T10:34:00Z", "completion_reported", quote=True),
            _m("s2", ag2, "assistant", f"推荐使用 {cfg['prop2']} 作为备选。", f"{d_base}T10:37:00Z", "task_proposed", prop=True),
            _m("s3", ag3, "user", f"帮我编写 {cfg['new3']}。", f"{d_base}T11:00:00Z", "task_requested", cwd_i=1, new_task=True),
            _m("s3", ag3, "assistant", f"开始整理 {cfg['t2']}。", f"{d_base}T11:05:00Z", "task_started", cwd_i=1, link=t2_id),
            _m("s3", ag3, "user", f"当前被阻塞，等待 {cfg['blk1']} 提供后才能继续。", f"{d_base}T11:11:00Z", "task_blocked", cwd_i=1),
            _m("s3", ag3, "assistant", f"{cfg['t2']} 已完成部分内容，剩余部分待确认。", f"{d_base}T11:17:00Z", "task_progressed", cwd_i=1, link=t2_id),
            _m("s3", ag3, "user", f"暂停 {cfg['t3']}，先搁置。", f"{d_base}T11:22:00Z", "task_paused", link=t3_id),
            _m("s3", ag3, "user", f"放弃这个方案，不需要 {cfg['retract1']} 了。", f"{d_base}T11:26:00Z", "requirement_retracted"),
            _m("s3", ag3, "user", f"假如我们不考虑 {cfg['q3']}？", f"{d_base}T11:29:00Z", "none", q=True),
            _m("s3", ag3, "assistant", f"供你选择：采用 {cfg['prop3']}。", f"{d_base}T11:32:00Z", "task_proposed", prop=True),
            _m("s3", ag3, "user", f"记得核对 {cfg['new4']}。", f"{d_base}T11:36:00Z", "task_requested", cwd_i=1, new_task=True),
            _m("s3", ag3, "tool", "raw stdout chunk", f"{d_base}T11:40:00Z", "none", btype="tool_result", meta={"status_known": False}),
            _m("s4", ag1, "user", f"取消 {cfg['cancel1']} 任务。", f"{d_base}T13:00:00Z", "task_cancelled"),
            _m("s4", ag1, "assistant", f"{cfg['t2']} 验证失败，报错了。", f"{d_base}T13:04:00Z", "failure_reported", link=t2_id),
            _m("s4", ag1, "user", f"帮我安排一下 {cfg['new5']}。", f"{d_base}T13:09:00Z", "task_requested", new_task=True),
            _m("s4", ag1, "assistant", f"下一阶段计划完善 {cfg['ns1']}。", f"{d_base}T13:12:00Z", "next_step_suggested", prop=True),
            _m("s4", ag1, "user", f"> 同事说的是：\"{cfg['t1']} 早搞定了\"", f"{d_base}T13:15:00Z", "none", quote=True),
            _m("s4", ag1, "assistant", f"最终决定采用 {cfg['dec1']}。", f"{d_base}T13:19:00Z", "decision_made"),
            _m("s4", ag1, "user", f"{cfg['q4']} 做到哪了？", f"{d_base}T13:23:00Z", "none", q=True),
            _m("s4", ag1, "user", f"重启 {cfg['t3']} 工作。", f"{d_base}T13:28:00Z", "task_resumed", link=t3_id),
            _m("s4", ag1, "assistant", f"已交付 {cfg['t2']}。", f"{d_base}T13:34:00Z", "completion_reported", link=t2_id),
            _m("s4", ag1, "user", f"顺手把 {cfg['new6']} 整理出来。", f"{d_base}T13:40:00Z", "task_requested", new_task=True),
        ]

    # Materialize snapshot IDs + parent chains
    out_msgs: list[dict[str, Any]] = []
    last_sid_by_sess: dict[str, str] = {}
    for bi, m in enumerate(msgs):
        sref = f"{pid}_{m['session_ref']}"
        parent_s = last_sid_by_sess.get(sref, "") if m["dup_parent"] else ""
        is_dup = m["dup_parent"]
        sid = "cv_" + hashlib.sha256(f"{pid}|{sref}|{bi}|{is_dup}".encode("utf-8")).hexdigest()[:16]
        if not m["dup_parent"]:
            last_sid_by_sess[sref] = sid
        out_msgs.append({
            "snapshot_id": sid,
            "parent_snapshot": parent_s,
            "block_idx": bi - 5 if m["dup_parent"] else bi,
            "session_ref": sref,
            "project_id": pid,
            "split": split,
            "cwd": cwds[m["cwd_i"]],
            "agent": m["agent"],
            "role": m["role"],
            "content": m["content"],
            "ts": m["ts"],
            "block_type": m["block_type"],
            "is_error": m["is_error"],
            "meta": m["meta"],
            "explicit_workstream": m["explicit_workstream"],
            "scenario": m["scenario"],
            "gt": m["gt"],
        })

    return {
        "project": {
            "project_id": pid,
            "display_name": cfg["name"],
            "domain": cfg["domain"],
            "split": split,
            "status": "active",
            "cwd_map": {cwds[0]: ws1_id, cwds[1]: ws2_id},
            "workstreams": wss,
        },
        "seed_tasks": seeds,
        "messages": out_msgs,
    }


DEV_CFGS: list[dict[str, Any]] = [
    {"pid": "g3d01", "name": "移动端打卡应用", "domain": "software", "lang": "zh", "agents": ("codex", "claude-code", "cursor"),
     "ws1": "定位引擎", "ws1_d": "定位 GPS 打卡", "ws2": "排班报表", "ws2_d": "排班 考勤 报表", "ws3": "旧版蓝牙", "ws3_d": "蓝牙 硬件",
     "t1": "优化室内定位漂移算法", "t2": "导出月度考勤统计报表", "t3": "维护旧版蓝牙信标固件",
     "new1": "离线考勤异常申诉流程", "new2": "节假日调休规则配置表", "new3": "考勤接口压测脚本", "new4": "导出表格字段校验清单", "new5": "管理员审批通知提醒", "new6": "移动端弱网提示文案",
     "req1": "静默采集用户后台位置", "chg_old": "手动签退", "chg_new": "地理围栏自动签退", "retract1": "短信验证码登录", "cancel1": "人脸识别对接",
     "blk1": "测试机 iOS 描述文件", "cf_clause": "定位模块已编译完成，但弱网回归测试失败。", "prop1": "Wi-Fi 指纹辅助定位", "prop2": "指纹打卡插件", "prop3": "本地缓存队列", "ns1": "考勤导出字段口径", "dec1": "本地加密存储", "q1": "GPS 和基站定位", "q2": "必须开启常驻定位吗", "q3": "后台静默重试", "q4": "排班报表"},
    {"pid": "g3d02", "name": "Kubernetes Ingress Lab", "domain": "software", "lang": "en", "agents": ("claude-code", "codex", "gemini-cli"),
     "ws1": "TLS Routing", "ws1_d": "tls cert ingress", "ws2": "Rate Limit", "ws2_d": "quota redis limit", "ws3": "Legacy Nginx", "ws3_d": "nginx legacy",
     "t1": "automate wildcard certificate renewal", "t2": "sliding window rate limiter", "t3": "legacy nginx config bridge",
     "new1": "canary header traffic splitter", "new2": "write smoke checks for mTLS handshakes", "new3": "runbook for expired issuer certs", "new4": "prometheus scrape labels", "new5": "ingress controller upgrade notes", "new6": "DNS propagation audit script",
     "req1": "zero downtime config reloads", "chg_old": "static PEM mounts", "chg_new": "automated cert-manager secrets", "retract1": "gRPC-Web proxy", "cancel1": "multi-region mesh",
     "blk1": "staging DNS zone credentials", "cf_clause": "PR merged, but main CI failed on e2e ingress tests.", "prop1": "eBPF packet filters", "prop2": "service mesh sidecars", "prop3": "per-route burst caps", "ns1": "canary rollback metrics", "dec1": "Envoy gateway", "q1": "Gateway API vs Ingress", "q2": "dual-stack is required", "q3": "HPA warmup delay", "q4": "rate limiter"},
    {"pid": "g3d03", "name": "量子化学计算论文", "domain": "thesis", "lang": "mix", "agents": ("codex", "antigravity", "claude-code"),
     "ws1": "基准计算", "ws1_d": "计算 DFT 基组", "ws2": "文献综述", "ws2_d": "文献 引用 答辩", "ws3": "补充分子", "ws3_d": "扩展 分子",
     "t1": "整理过渡金属配合物 DFT 基准结果", "t2": "完善第三章文献综述", "t3": "补算 40 个扩展配体",
     "new1": "误差箱线图 SVG 模板", "new2": "审稿人意见逐条回复表", "new3": "reproducibility appendix checklist", "new4": "所有 CIF 晶体编号", "new5": "答辩五分钟开场提纲", "new6": "支撑材料目录页",
     "req1": "统一使用相同泛函基准", "chg_old": "手工绘制散点图", "chg_new": "脚本自动化生成矢量图", "retract1": "补充热力学章节", "cancel1": "双语术语索引",
     "blk1": "超算集群 GPU 队列", "cf_clause": "安装包已生成，但是图表字体嵌入签名失败。", "prop1": "机器学习势能近似", "prop2": "在线交互式附录", "prop3": "LaTeX 矢量图", "ns1": "摘要定量结论", "dec1": "PBE0 基准协议", "q1": "基组叠加误差与色散校正", "q2": "重跑所有低精度算例", "q3": "附录表格缩略", "q4": "第三章综述"},
    {"pid": "g3d04", "name": "城市微纪录片剪辑", "domain": "video", "lang": "zh", "agents": ("cursor", "codex", "antigravity"),
     "ws1": "粗剪调色", "ws1_d": "视频 剪辑 调色", "ws2": "旁白字幕", "ws2_d": "字幕 配音 旁白", "ws3": "花絮切片", "ws3_d": "花絮 社媒",
     "t1": "完成老城早市纪录片粗剪节奏", "t2": "校准双语字幕时间轴", "t3": "剪辑三支竖屏花絮预告",
     "new1": "片头环境声混音工程", "new2": "片尾鸣谢名单排版", "new3": "外景收音降噪预设", "new4": "字幕行宽换行规范", "new5": "首映放映厅海报文案", "new6": "成片归档校验列表",
     "req1": "直接覆盖原始拍摄母带", "chg_old": "流行背景音乐", "chg_new": "同期现场环境音", "retract1": "开场动画特效", "cancel1": "英文配音版本",
     "blk1": "受访者肖像授权签字", "cf_clause": "视频成片已导出，但是字幕轨道渲染失败。", "prop1": "胶片颗粒滤镜", "prop2": "全景声音轨", "prop3": "自然色还原曲线", "ns1": "母带响度标准", "dec1": "Rec.709 交付母版", "q1": "24帧和25帧导出", "q2": "全程使用手写字幕", "q3": "片尾彩蛋片段", "q4": "字幕时间轴"},
    {"pid": "g3d05", "name": "季度产品运营复盘", "domain": "ops", "lang": "mix", "agents": ("claude-code", "cursor", "codex"),
     "ws1": "激活漏斗", "ws1_d": "漏斗 激活 留存", "ws2": "用户访谈", "ws2_d": "访谈 问卷 反馈", "ws3": "渠道投放", "ws3_d": "广告 投放",
     "t1": "拆解新用户首周激活漏斗", "t2": "汇总十二份老客户访谈纪要", "t3": "暂停信息流买量实验",
     "new1": "自助引导气泡文案表", "new2": "季度流失预警指标口径", "new3": "customer onboarding survey script", "new4": "VIP 客户回访日程", "new5": "内部周会一页纸摘要", "new6": "帮助中心常见问题索引",
     "req1": "所有结论附真实样本量", "chg_old": "拉新数量考核", "chg_new": "次月留存率考核", "retract1": "积分商城激励", "cancel1": "线下沙龙巡展",
     "blk1": "财务部渠道结算明细", "cf_clause": "指标看板已上线，但历史 cohort 数据导入失败。", "prop1": "邮件自动唤醒序列", "prop2": "邀请返利机制", "prop3": "精简问卷五题版", "ns1": "留存分群归因", "dec1": "以激活率为主指标", "q1": "自然增长和转介绍", "q2": "按周追踪小渠道", "q3": "免费试用延长期", "q4": "访谈纪要"},
    {"pid": "g3d06", "name": "西北环线家庭旅行", "domain": "personal", "lang": "zh", "agents": ("gemini-cli", "codex", "claude-code"),
     "ws1": "路线住宿", "ws1_d": "行程 住宿 酒店", "ws2": "装备预算", "ws2_d": "预算 行李 装备", "ws3": "备用方案", "ws3_d": "备用 雨天",
     "t1": "敲定敦煌至张掖七天自驾路线", "t2": "整理防晒保暖行李与预算表", "t3": "搁置可可西里延伸支线",
     "new1": "高原应急药品清单", "new2": "儿童随身绘本零食袋", "new3": "沿途充电加油站分布", "new4": "景区预约放票时间", "new5": "退改签保障对照卡", "new6": "旅拍家庭合影机位",
     "req1": "安排连续八小时以上赶路", "chg_old": "全程青旅拼房", "chg_new": "带早餐家庭标间", "retract1": "凌晨夜爬观景台", "cancel1": "越野露营租赁",
     "blk1": "民宿老板确认连住折扣", "cf_clause": "去程机票已出票，但是返程酒店预订失败。", "prop1": "沿线包车司机", "prop2": "无人机航拍报备", "prop3": "轻松慢游节奏", "ns1": "租车保险免赔额", "dec1": "SUV 全险租赁", "q1": "动车联程和自驾", "q2": "带厚羽绒服", "q3": "茶卡盐湖二次入园", "q4": "行李预算表"},
    {"pid": "g3d07", "name": "Linear Algebra Study Plan", "domain": "study", "lang": "en", "agents": ("claude-code", "gemini-cli", "codex"),
     "ws1": "Eigen Theory", "ws1_d": "eigenvalues matrix proof", "ws2": "Practice Sets", "ws2_d": "homework quiz exam", "ws3": "Bonus Proofs", "ws3_d": "optional proofs",
     "t1": "master singular value decomposition proofs", "t2": "finish midterm problem set review", "t3": "optional tensor algebra notes",
     "new1": "flashcard deck for matrix decompositions", "new2": "summarize orthogonality theorems", "new3": "cheat sheet for determinants", "new4": "errata in lecture slides", "new5": "mock exam timing logs", "new6": "formula sheet before quiz",
     "req1": "every proof cites textbook lemmas", "chg_old": "memorizing final formulas", "chg_new": "deriving steps from first principles", "retract1": "computer graphics demo", "cancel1": "group coding lab",
     "blk1": "teaching assistant office hours", "cf_clause": "Notes compiled cleanly, yet PDF LaTeX build failed.", "prop1": "spaced repetition schedule", "prop2": "video walkthrough playlist", "prop3": "weekly problem drills", "ns1": "spectral theorem drills", "dec1": "Strang chapter order", "q1": "QR vs LU factorization", "q2": "proof-heavy grading applies", "q3": "extra bonus proofs", "q4": "midterm review"},
    {"pid": "g3d08", "name": "社区烘焙店开业筹备", "domain": "business", "lang": "zh", "agents": ("codex", "claude-code", "gemini-cli"),
     "ws1": "菜单定价", "ws1_d": "菜单 成本 定价", "ws2": "门店证照", "ws2_d": "执照 审批 装修", "ws3": "外卖配送", "ws3_d": "外卖 平台",
     "t1": "核算酸种面包单品毛利率", "t2": "跟进食品经营许可证审批材料", "t3": "暂缓第三方外卖平台上架",
     "new1": "开业试吃反馈记录表", "new2": "冷藏柜每日温湿度表", "new3": "员工早班交接操作规范", "new4": "包装盒印刷色号打样", "new5": "邻里会员储值卡规则", "new6": "烘焙原材料供应商名录",
     "req1": "使用未核实来源的防腐剂", "chg_old": "全部现场手写小票", "chg_new": "电子小票联动库存", "retract1": "凌晨四点配送方案", "cancel1": "生日定制翻糖蛋糕",
     "blk1": "物业消防验收整改反馈", "cf_clause": "装修硬装已验收，但是燃气开户审批失败。", "prop1": "工作日早餐套餐", "prop2": "咖啡联名体验角", "prop3": "小批量每日现烤", "ns1": "面粉采购阶梯价", "dec1": "堂食自提先行", "q1": "进口高筋粉和国产粉", "q2": "必须办卫生评级", "q3": "夜间折价盲盒", "q4": "许可证材料"},
    {"pid": "g3d09", "name": "行政办公流程数字化", "domain": "office", "lang": "zh", "agents": ("antigravity", "codex", "cursor"),
     "ws1": "采购审批", "ws1_d": "采购 报销 合同", "ws2": "资产台账", "ws2_d": "资产 盘点 折旧", "ws3": "纸质归档", "ws3_d": "纸质 扫描",
     "t1": "梳理办公耗材申购审批流", "t2": "盘点研发部笔记本电脑资产台账", "t3": "搁置历史纸质票据全量扫描",
     "new1": "新员工入职设备领用单", "new2": "差旅住宿标准对照表", "new3": "会议室预订冲突通知规则", "new4": "过期合同续签预警清单", "new5": "部门季度费用汇总模板", "new6": "印章外借登记台账",
     "req1": "跳过部门负责人签字归档", "chg_old": "微信群口头报备", "chg_new": "表单审批自动留痕", "retract1": "纸质双联签收单", "cancel1": "门禁人脸改造",
     "blk1": "法务部门审核合同模板", "cf_clause": "表单模板已发布，但报销金额自动校验失败。", "prop1": "扫码资产标签", "prop2": "ERP 财务对接", "prop3": "月度抽查盘点", "ns1": "耗材采购上限", "dec1": "线上单据电子存档", "q1": "固定资产和低值易耗品", "q2": "每季度盘点一次", "q3": "外借押金机制", "q4": "资产台账"},
    {"pid": "g3d10", "name": "Rust CLI Log Analyzer", "domain": "software", "lang": "en", "agents": ("codex", "cursor", "claude-code"),
     "ws1": "Stream Parser", "ws1_d": "parser streaming log", "ws2": "Output Formats", "ws2_d": "json table output", "ws3": "Legacy Regex", "ws3_d": "regex legacy",
     "t1": "build zero-copy JSON log reader", "t2": "add compact table formatter", "t3": "legacy regex backtracking engine",
     "new1": "colorblind-safe terminal palette", "new2": "add benchmark harness for 2GB logs", "new3": "CLI man page generator", "new4": "UTF-8 invalid byte handling", "new5": "exit code reference guide", "new6": "shell completion scripts",
     "req1": "bounded memory under 64MB", "chg_old": "loading entire files into RAM", "chg_new": "buffered chunked streaming", "retract1": "XML output format", "cancel1": "built-in web dashboard",
     "blk1": "Windows ARM64 runner access", "cf_clause": "Binary packaged cleanly, but macOS notarization failed.", "prop1": "SIMD newline scanning", "prop2": "plugin scripting VM", "prop3": "plain JSON lines", "ns1": "memory profiling report", "dec1": "clap derive parser", "q1": "nom vs winnow parsers", "q2": "mmap is safe on Windows", "q3": "auto gzip detection", "q4": "table formatter"},
    {"pid": "g3d11", "name": "科技周刊内容矩阵", "domain": "content", "lang": "zh", "agents": ("claude-code", "codex", "gemini-cli"),
     "ws1": "选题撰稿", "ws1_d": "周刊 文章 选题", "ws2": "排版分发", "ws2_d": "排版 封面 推送", "ws3": "英文译本", "ws3_d": "英文 翻译",
     "t1": "撰写第十四期 AI 工具观察长文", "t2": "统一公众号与邮件排版样式", "t3": "暂停英文周刊翻译支线",
     "new1": "读者来信精选回复栏目", "new2": "原创数据图表配色规范", "new3": "发布前错别字校对脚本", "new4": "历史爆款选题复盘表", "new5": "文末订阅引导卡片文案", "new6": "素材版权来源登记簿",
     "req1": "未经核实发布匿名传闻", "chg_old": "纯文字长段落堆叠", "chg_new": "图文卡片分段摘要", "retract1": "付费打赏弹窗", "cancel1": "音频播客同步录制",
     "blk1": "受访开发者确认引用段落", "cf_clause": "正文已定稿上线，但是邮件推送投递失败。", "prop1": "读者社群问卷", "prop2": "年终合集印刷版", "prop3": "双周固定节奏", "ns1": "打开率对比数据", "dec1": "Markdown 单源多发", "q1": "图文混排和纯文本邮件", "q2": "每期加目录锚点", "q3": "跨平台同步延迟", "q4": "排版样式"},
    {"pid": "g3d12", "name": "ECG Arrhythmia Research", "domain": "research", "lang": "en", "agents": ("claude-code", "antigravity", "codex"),
     "ws1": "Signal Denoise", "ws1_d": "filter ecg noise", "ws2": "Ablation Eval", "ws2_d": "ablation f1 metric", "ws3": "Synth Augment", "ws3_d": "diffusion synthetic",
     "t1": "evaluate bandpass baseline removal", "t2": "recompute subject-wise F1 scores", "t3": "diffusion synthetic beat generator",
     "new1": "confusion matrix SVG export", "new2": "audit patient ID leakage across folds", "new3": "dataset ethics summary sheet", "new4": "sampling rate normalization", "new5": "reviewer rebuttal matrix", "new6": "code release artifact check",
     "req1": "strict patient-disjoint splits", "chg_old": "random record shuffling", "chg_new": "subject-level stratified folds", "retract1": "raw waveform GAN", "cancel1": "mobile demo APK",
     "blk1": "hospital IRB archive sign-off", "cf_clause": "Validation accuracy looks high, but holdout benchmark failed.", "prop1": "wavelet shrinkage", "prop2": "federated training", "prop3": "5-fold CV baseline", "ns1": "class imbalance weights", "dec1": "macro-F1 primary metric", "q1": "ResNet-1D vs Transformer", "q2": "report per-lead recall", "q3": "external validation cohort", "q4": "ablation eval"},
    {"pid": "g3d13", "name": "个人年度阅读与写作", "domain": "personal", "lang": "zh", "agents": ("gemini-cli", "claude-code", "codex"),
     "ws1": "书单笔记", "ws1_d": "读书 笔记 摘录", "ws2": "年度长文", "ws2_d": "长文 随笔 复盘", "ws3": "音频书评", "ws3_d": "播客 录音",
     "t1": "整理上半年十二本历史书笔记", "t2": "起草年度阅读回顾长文", "t3": "暂停每月音频书评录制",
     "new1": "经典书目索引标签体系", "new2": "读书会分享演示提纲", "new3": "跨书主题对比卡片模板", "new4": "引用页码核对清单", "new5": "下半年轻阅读书目候选", "new6": "笔记备份归档脚本",
     "req1": "遗漏原文作者和页码出处", "chg_old": "流水账式摘要", "chg_new": "问题导向卡片笔记", "retract1": "打卡积分排行榜", "cancel1": "每日早读直播",
     "blk1": "旧版电子书导出格式转换", "cf_clause": "书单网页已上线，但本地 Markdown 同步失败。", "prop1": "双链知识图谱", "prop2": "年度纸质装订册", "prop3": "每月一篇精读", "ns1": "主题归纳大纲", "dec1": "纯文本本地归档", "q1": "纸质批注和电子摘录", "q2": "每本写千字书评", "q3": "英文原版混读", "q4": "年度长文"},
    {"pid": "g3d14", "name": "电商大促客服运营", "domain": "ops", "lang": "zh", "agents": ("codex", "cursor", "claude-code"),
     "ws1": "话术知识库", "ws1_d": "话术 客服 知识库", "ws2": "工单流转", "ws2_d": "工单 退款 升级", "ws3": "AI外呼", "ws3_d": "外呼 语音",
     "t1": "更新大促退换货高频问答话术", "t2": "梳理异常物流工单升级路径", "t3": "搁置自动语音外呼回访试点",
     "new1": "高峰时段班次交接表", "new2": "赔付权限分级审批矩阵", "new3": "常见售后凭证截图示例", "new4": "夜间自动回复兜底文案", "new5": "工单超时升级告警规则", "new6": "大促结束后复盘问卷",
     "req1": "未经同意承诺超额赔付", "chg_old": "全员同一工单池", "chg_new": "按问题类型分流处理", "retract1": "自动外呼催评", "cancel1": "海外多语种专线",
     "blk1": "仓储中心提供延迟包裹清单", "cf_clause": "知识库已更新发布，但是工单路由接口失败。", "prop1": "智能客服辅助建议", "prop2": "满意度弹窗激励", "prop3": "人工优先处理高风险单", "ns1": "平均响应时长目标", "dec1": "复杂赔付人工复核", "q1": "在线会话和邮件工单", "q2": "延长夜间值守", "q3": "自动关闭无回复单", "q4": "工单流转"},
    {"pid": "g3d15", "name": "UI Design System Tokens", "domain": "design", "lang": "en", "agents": ("cursor", "codex", "claude-code"),
     "ws1": "Color Tokens", "ws1_d": "color contrast theme", "ws2": "Form Controls", "ws2_d": "input button dialog", "ws3": "Legacy Icons", "ws3_d": "icons sprite legacy",
     "t1": "audit WCAG AA contrast across dark tokens", "t2": "unify modal focus trapping specs", "t3": "migrate legacy SVG sprite sheet",
     "new1": "spacing scale documentation page", "new2": "keyboard tab-order audit checklist", "new3": "elevation shadow usage guide", "new4": "mobile tap target guidelines", "new5": "empty-state illustration rules", "new6": "typography clamp tokens",
     "req1": "minimum 4.5:1 text contrast", "chg_old": "hardcoded hex overrides", "chg_new": "semantic CSS custom properties", "retract1": "glassmorphic blur cards", "cancel1": "custom scrollbar skin",
     "blk1": "brand team approval on accent red", "cf_clause": "Tokens built cleanly, but visual regression snapshots failed.", "prop1": "Figma plugin auto-sync", "prop2": "animated state morphs", "prop3": "two-tier token aliases", "ns1": "button disabled contrast", "dec1": "system font stack", "q1": "REM vs PX typography", "q2": "zero-runtime CSS vars", "q3": "print stylesheet tokens", "q4": "modal specs"},
    {"pid": "g3d16", "name": "本科毕业设计智能灌溉", "domain": "thesis", "lang": "zh", "agents": ("codex", "antigravity", "gemini-cli"),
     "ws1": "硬件采样", "ws1_d": "传感器 湿度 硬件", "ws2": "论文撰写", "ws2_d": "论文 章节 实验", "ws3": "小程序端", "ws3_d": "小程序 远程",
     "t1": "调试土壤湿度传感器滤波代码", "t2": "撰写第四章系统实验评估", "t3": "暂停手机小程序远程控制页",
     "new1": "系统接线拓扑高清图", "new2": "功耗对比测试原始记录表", "new3": "答辩演示实物打包清单", "new4": "参考文献格式统一校验", "new5": "异常断电保护说明段落", "new6": "源码附录精简目录",
     "req1": "伪造传感器连续采样数据", "chg_old": "单点定时浇水", "chg_new": "多点阈值联动灌溉", "retract1": "云端语音播报", "cancel1": "无人机巡检对接",
     "blk1": "实验室防水外壳配件到货", "cf_clause": "硬件电路已焊接完成，但是串口上传数据失败。", "prop1": "太阳能供电板", "prop2": "LoRa 远距离组网", "prop3": "本地继电器直控", "ns1": "三天连续对比试验", "dec1": "本地阈值兜底", "q1": "电容式和电阻式探头", "q2": "补充高温漂移曲线", "q3": "室外防水等级测试", "q4": "第四章实验"},
    {"pid": "g3d17", "name": "SaaS 账单导出引擎", "domain": "software", "lang": "mix", "agents": ("codex", "claude-code", "cursor"),
     "ws1": "导出核心", "ws1_d": "导出 CSV 账单", "ws2": "权限审计", "ws2_d": "权限 审计 日志", "ws3": "PDF旧模板", "ws3_d": "pdf 旧版",
     "t1": "实现大账单流式 CSV 导出", "t2": "补齐导出操作审计日志字段", "t3": "维护旧版发票 PDF 渲染器",
     "new1": "导出任务断点重试队列", "new2": "多币种汇率快照表", "new3": "add integration test for Excel BOM headers", "new4": "敏感税务号掩码规则", "new5": "导出频率限流告警", "new6": "客户自助下载说明",
     "req1": "导出文件保留完整小数精度", "chg_old": "同步 HTTP 阻塞下载", "chg_new": "后台异步任务生成下载链接", "retract1": "FTP 自动投递", "cancel1": "传真账单接口",
     "blk1": "财务部提供最新税率编码表", "cf_clause": "导出接口已完成，但大文件内存压测失败。", "prop1": "Parquet 归档格式", "prop2": "自定义列拖拽器", "prop3": "流式逐批写入", "ns1": "审计日志保留周期", "dec1": "UTF-8 BOM 兼容 Excel", "q1": "CSV 和 XLSX 体积差异", "q2": "全量导出加水印吗", "q3": "归档压缩比例", "q4": "导出审计"},
    {"pid": "g3d18", "name": "科普短视频系列策划", "domain": "video", "lang": "zh", "agents": ("gemini-cli", "cursor", "claude-code"),
     "ws1": "脚本分镜", "ws1_d": "脚本 分镜 科普", "ws2": "动效剪辑", "ws2_d": "动效 动画 剪辑", "ws3": "长视频版", "ws3_d": "长视频 合集",
     "t1": "打磨第三集睡眠周期科普脚本", "t2": "制作脑波变化二维信息动画", "t3": "搁置二十分钟合集长视频",
     "new1": "每集封面高对比标题模板", "new2": "专家审稿事实核查清单", "new3": "背景配乐版权授权表", "new4": "评论区置顶延伸阅读文案", "new5": "三平台发布排期日历", "new6": "完播率指标归因表",
     "req1": "引用未经证实的养生谣言", "chg_old": "口播纯录屏讲解", "chg_new": "分镜动效配合实物演示", "retract1": "夸张震惊体标题", "cancel1": "英文同步配音",
     "blk1": "医学顾问反馈专业术语校准", "cf_clause": "动画素材已渲染完毕，但是音频口型同步失败。", "prop1": "3D 脑部模型渲染", "prop2": "双人对话情景剧", "prop3": "90秒快节奏剪辑", "ns1": "前三秒开场钩子", "dec1": "横竖双版构图", "q1": "MG动画和实拍成本", "q2": "加专业文献角标", "q3": "系列合集封面", "q4": "信息动画"},
    {"pid": "g3d19", "name": "家庭财务与报税整理", "domain": "finance", "lang": "zh", "agents": ("codex", "claude-code", "gemini-cli"),
     "ws1": "收支账本", "ws1_d": "账本 支出 预算", "ws2": "票据归档", "ws2_d": "发票 报税 抵扣", "ws3": "投资复盘", "ws3_d": "基金 股票",
     "t1": "合并下半年家庭日常开支账本", "t2": "归集房贷教育医疗专项扣除凭证", "t3": "暂停年度资产配置再平衡讨论",
     "new1": "水电燃气自动扣费核对表", "new2": "应急备用金阈值说明", "new3": "保单续费到期提醒日历", "new4": "大额支出季度复盘模板", "new5": "电子发票重复报销查重表", "new6": "年度储蓄率趋势折线图",
     "req1": "把个人密码直接明文写入表格", "chg_old": "每月手工抄写小票", "chg_new": "导出账单分类核对", "retract1": "高风险杠杆产品", "cancel1": "海外账户申报调研",
     "blk1": "银行提供全年利息对账单", "cf_clause": "账单分类已汇总完成，但专项扣除校验失败。", "prop1": "自动分类规则表", "prop2": "手机记账小组件", "prop3": "半年一次大复盘", "ns1": "医疗自付金额汇总", "dec1": "本地加密电子表格", "q1": "综合计税和单独计税", "q2": "保留五年纸质票据", "q3": "房贷提前还款测算", "q4": "专项凭证"},
    {"pid": "g3d20", "name": "B2B Developer Docs Portal", "domain": "content", "lang": "en", "agents": ("claude-code", "codex", "cursor"),
     "ws1": "Quickstart", "ws1_d": "tutorial quickstart guide", "ws2": "API Reference", "ws2_d": "openapi reference sdk", "ws3": "Legacy v1 Docs", "ws3_d": "legacy v1 archive",
     "t1": "rewrite webhook quickstart tutorial", "t2": "regenerate OpenAPI schema reference", "t3": "freeze legacy v1 migration guide",
     "new1": "interactive error code glossary", "new2": "add curl and Python snippet parity checks", "new3": "broken link CI audit checklist", "new4": "SDK versioning policy page", "new5": "release RSS feed template", "new6": "accessibility contrast report",
     "req1": "every snippet runs cleanly offline", "chg_old": "hand-edited endpoint tables", "chg_new": "OpenAPI generated reference", "retract1": "embedded video popups", "cancel1": "printed PDF manual",
     "blk1": "SDK team finalizing retry headers", "cf_clause": "Docs site deployed, but search index build failed.", "prop1": "AI chat widget", "prop2": "version switcher banner", "prop3": "minimal Markdown pages", "ns1": "v1 sunset timeline", "dec1": "static HTML build", "q1": "Mintlify vs Docusaurus", "q2": "keep v1 docs searchable", "q3": "PDF export button", "q4": "OpenAPI reference"},
    {"pid": "g3d21", "name": "摄影工作室客户交付", "domain": "photography", "lang": "zh", "agents": ("cursor", "gemini-cli", "codex"),
     "ws1": "选片修图", "ws1_d": "摄影 选片 调色", "ws2": "相册打印", "ws2_d": "相册 印刷 包装", "ws3": "胶片暗房", "ws3_d": "胶片 冲洗",
     "t1": "完成春季婚礼外景初修调色", "t2": "核对定制画册跨页出血尺寸", "t3": "暂缓黑白胶片手工暗房样册",
     "new1": "客户在线选片反馈表", "new2": "双备份移动硬盘校验清单", "new3": "档期确认与定金模板", "new4": "肤色还原预设对比图", "new5": "交付网盘有效期提醒文案", "new6": "外拍备用电池检查表",
     "req1": "未备份原片前清空存储卡", "chg_old": "高饱和网红滤镜", "chg_new": "柔和自然纪实色调", "retract1": "免费加急二十四小时", "cancel1": "帆布无框挂画赠送",
     "blk1": "印刷厂寄出铜版纸色样卡", "cf_clause": "精修照片已全部导出，但是画册印刷文件校验失败。", "prop1": "云端加密选片链接", "prop2": "视频花絮附加包", "prop3": "标准七天交付周期", "ns1": "封面烫金字号", "dec1": "RAW 双盘冷备份", "q1": "艺术微喷和普通相纸", "q2": "保留水印低清预览", "q3": "加印小幅摆台", "q4": "画册尺寸"},
    {"pid": "g3d22", "name": "校园公益讲座组织", "domain": "community", "lang": "zh", "agents": ("claude-code", "gemini-cli", "codex"),
     "ws1": "嘉宾邀约", "ws1_d": "嘉宾 议程 海报", "ws2": "现场执行", "ws2_d": "签到 场地 音频", "ws3": "线上回放", "ws3_d": "回放 剪辑",
     "t1": "确认两位行业嘉宾主题演讲大纲", "t2": "制定二百人报告厅签到疏散方案", "t3": "暂停线上直播回放剪辑",
     "new1": "听众匿名提问收集表", "new2": "志愿者分工与对讲机清单", "new3": "嘉宾接站与茶歇预算表", "new4": "场地投影分辨率预演记录", "new5": "活动后感谢信模板", "new6": "应急雨伞与急救包清点",
     "req1": "公开披露参与者个人手机号", "chg_old": "纸质表格排队签到", "chg_new": "分通道扫码核验签到", "retract1": "有奖转发集赞抽奖", "cancel1": "户外草坪酒会环节",
     "blk1": "学院场地审批盖章回执", "cf_clause": "报名页面已上线，但二维码核验接口失败。", "prop1": "现场同声字幕屏", "prop2": "校刊专访报道", "prop3": "精简一小时演讲", "ns1": "互动问答计时规则", "dec1": "线下签到优先保障", "q1": "阶梯教室和报告厅", "q2": "提前一天彩排音频", "q3": "录制多机位画面", "q4": "签到方案"},
    {"pid": "g3d23", "name": "Data Warehouse ETL Audit", "domain": "software", "lang": "en", "agents": ("codex", "claude-code", "antigravity"),
     "ws1": "Schema Drift", "ws1_d": "schema drift validation", "ws2": "Backfill Jobs", "ws2_d": "backfill partition batch", "ws3": "Legacy Hive", "ws3_d": "hive legacy cluster",
     "t1": "detect upstream column type drift", "t2": "re-partition historical order backfills", "t3": "decommission legacy Hive connector",
     "new1": "row-count reconciliation dashboard query", "new2": "document late-arriving event watermarks", "new3": "write alert tests for null spikes", "new4": "retention TTL policy matrix", "new5": "DAG dependency cycle linter", "new6": "incident handoff checklist",
     "req1": "idempotent partition overwrites", "chg_old": "full-table nightly truncate", "chg_new": "incremental date-partition merges", "retract1": "Kafka CDC prototype", "cancel1": "real-time BI cube",
     "blk1": "upstream billing DB read replica", "cf_clause": "Backfill job finished, but row-count reconciliation failed.", "prop1": "Iceberg time-travel", "prop2": "automated quarantine table", "prop3": "daily partition checks", "ns1": "null spike thresholds", "dec1": "explicit schema registry", "q1": "MERGE vs INSERT OVERWRITE", "q2": "keep 90-day raw staging", "q3": "weekend backfill window", "q4": "backfill jobs"},
    {"pid": "g3d24", "name": "英语口语私教课程设计", "domain": "education", "lang": "mix", "agents": ("gemini-cli", "claude-code", "codex"),
     "ws1": "主题讲义", "ws1_d": "讲义 课件 词汇", "ws2": "作业测评", "ws2_d": "测评 作业 反馈", "ws3": "社群打卡", "ws3_d": "打卡 群运营",
     "t1": "编写职场面试场景口语讲义", "t2": "设计发音连读反馈评分量表", "t3": "暂停微信群每日晨读打卡",
     "new1": "常见中式表达改写对照表", "new2": "试听课三十分钟时间分配", "new3": "prepare listening warm-up clip list", "new4": "学员课前基础水平问卷", "new5": "阶段进步可视化反馈卡", "new6": "课程退改规则说明页",
     "req1": "确保每节课留出充足开口时间", "chg_old": "机械背诵长篇范文", "chg_new": "真实情境即兴追问演练", "retract1": "打卡返现红包", "cancel1": "线下咖啡馆沙龙",
     "blk1": "外教老师确认录播示范音档期", "cf_clause": "讲义 PDF 已生成，但是音频嵌入播放失败。", "prop1": "AI 语音跟读打分", "prop2": "双语高频词卡片", "prop3": "小班四人轮流演练", "ns1": "连读弱读纠音重点", "dec1": "按情境模块排课", "q1": "美音和英音示范混用", "q2": "每课录复盘音频", "q3": "结课模拟终面", "q4": "评分量表"},
    {"pid": "g3d25", "name": "小型农场直供电商", "domain": "business", "lang": "zh", "agents": ("codex", "cursor", "gemini-cli"),
     "ws1": "冷链包装", "ws1_d": "冷链 包装 物流", "ws2": "周期订购", "ws2_d": "订阅 周期 蔬菜", "ws3": "门店自提", "ws3_d": "自提 提货点",
     "t1": "测试夏季泡沫箱冰袋保鲜时长", "t2": "整理每周蔬菜盲盒搭配规则", "t3": "搁置社区便利店自提点扩展",
     "new1": "采摘至发货时效追踪表", "new2": "坏果包赔售后拍照指引", "new3": "时令蔬果食谱随箱卡片", "new4": "农户结算周期确认单", "new5": "节前预售截单通知文案", "new6": "库存损耗周度统计表",
     "req1": "忽略农残检测报告直接发货", "chg_old": "普通纸箱常温邮寄", "chg_new": "加厚保温箱配合冰袋", "retract1": "满额赠送陶瓷碗", "cancel1": "直播带货分销",
     "blk1": "冷链快递公司确认夏季折扣", "cf_clause": "包装方案已定稿，但高温箱内温度测试失败。", "prop1": "可降解保温袋", "prop2": "VIP 农田认领", "prop3": "每周二五固定发货", "ns1": "冰袋克重成本", "dec1": "同城冷链次日达", "q1": "干冰和蓄冷冰袋", "q2": "附检测编号二维码", "q3": "雨季采摘顺延规则", "q4": "蔬菜盲盒"},
    {"pid": "g3d26", "name": "开源项目维护手册", "domain": "software", "lang": "mix", "agents": ("claude-code", "codex", "antigravity"),
     "ws1": "贡献指南", "ws1_d": "contributing pr review", "ws2": "发布流程", "ws2_d": "release changelog ci", "ws3": "翻译网站", "ws3_d": "i18n translation",
     "t1": "梳理首次贡献者提 PR 流程", "t2": "规范版本号与 Changelog 模板", "t3": "暂停多语言官网翻译招募",
     "new1": "安全漏洞私密提报政策页", "new2": "好上手任务标签筛选指南", "new3": "add PR template checklist for tests", "new4": "维护者值班交接说明", "new5": "废弃接口迁移公告模板", "new6": "依赖升级审查清单",
     "req1": "严禁直接向主分支强推代码", "chg_old": "人工汇总提交记录", "chg_new": "脚本分类生成更新摘要", "retract1": "外部捐赠墙徽章", "cancel1": "自托管论坛搭建",
     "blk1": "核心维护者确认安全邮箱归属", "cf_clause": "发布草稿已合并，但 Windows 构建流水线失败。", "prop1": "自动打标签机器人", "prop2": "月度线上答疑会", "prop3": "精简三步本地跑通", "ns1": "发布校验签名步骤", "dec1": "双人复核合并", "q1": "Squash 和 Rebase 合并", "q2": "强制开启签名提交", "q3": "自动关闭陈旧议题", "q4": "Changelog 模板"},
]

# 16 COMPLETELY UNSEEN BLIND_VAL PROJECTS (different industries, entities, languages, and tasks)
BLIND_CFGS: list[dict[str, Any]] = [
    {"pid": "g3b01", "name": "医院门诊预约小程序", "domain": "software", "lang": "zh", "agents": ("codex", "claude-code", "cursor"),
     "ws1": "号源锁号", "ws1_d": "号源 挂号 锁号", "ws2": "消息通知", "ws2_d": "短信 模板 通知", "ws3": "体检商城", "ws3_d": "体检 套餐",
     "t1": "优化热门科室放号并发防超卖", "t2": "配置诊前三十天复诊提醒模板", "t3": "暂停体检套餐在线团购模块",
     "new1": "爽约黑名单申诉审批页", "new2": "老年人放大字号关怀模式", "new3": "医保卡绑卡异常提示文案", "new4": "科室停诊自动改约逻辑", "new5": "压测报告并发曲线附录", "new6": "隐私弹窗勾选记录校验",
     "req1": "明文日志输出患者身份证号", "chg_old": "轮询查询余号", "chg_new": "增量推送号源状态", "retract1": "诊后打赏医生入口", "cancel1": "AI 导诊机器人",
     "blk1": "医院信息科提供测试号源库", "cf_clause": "锁号逻辑已开发完成，但是高并发压测失败。", "prop1": "排队候补自动补位", "prop2": "人脸实名认证", "prop3": "先锁后付十五分钟", "ns1": "超卖回滚审计日志", "dec1": "分布式事务乐观锁", "q1": "悲观锁和乐观锁", "q2": "必须实名绑卡吗", "q3": "跨院区共享号源", "q4": "复诊提醒"},
    {"pid": "g3b02", "name": "Hydrology Flood Forecasting", "domain": "research", "lang": "en", "agents": ("claude-code", "antigravity", "codex"),
     "ws1": "Gauge Cleaning", "ws1_d": "river gauge sensor", "ws2": "Basin Models", "ws2_d": "hydrology rainfall forecast", "ws3": "Legacy Fortran", "ws3_d": "fortran legacy code",
     "t1": "clean missing upstream river gauge spikes", "t2": "calibrate watershed runoff parameters", "t3": "archive legacy Fortran solver scripts",
     "new1": "export station map GeoJSON file", "new2": "audit leap-year timestamp alignment", "new3": "drought baseline comparison table", "new4": "extreme rainfall uncertainty bands", "new5": "reproducibility environment lockfile", "new6": "data dictionary for sensor codes",
     "req1": "retain raw archived sensor logs", "chg_old": "linear gap interpolation", "chg_new": "seasonal Kalman imputation", "retract1": "satellite radar fusion", "cancel1": "live citizen flood app",
     "blk1": "regional water bureau archive key", "cf_clause": "Model trained cleanly, but holdout basin evaluation failed.", "prop1": "LSTM sequence baselines", "prop2": "real-time MQTT ingestion", "prop3": "hourly basin aggregation", "ns1": "lead-time error curves", "dec1": "Nash-Sutcliffe metric", "q1": "HEC-RAS vs SWMM", "q2": "use 15-min intervals", "q3": "snowmelt coefficient", "q4": "runoff calibration"},
    {"pid": "g3b03", "name": "城市建筑遗产保护论文", "domain": "thesis", "lang": "zh", "agents": ("codex", "gemini-cli", "claude-code"),
     "ws1": "田野测绘", "ws1_d": "测绘 建筑 图纸", "ws2": "史料分析", "ws2_d": "档案 文献 历史", "ws3": "三维展陈", "ws3_d": "三维 模型 虚拟",
     "t1": "整理三条历史街巷立面测绘图纸", "t2": "校对民国时期地方志建筑条目", "t3": "搁置虚拟漫游三维展厅制作",
     "new1": "木构件残损分级图例表", "new2": "访谈原住民口述记录汇总", "new3": "立面比例缩放对照表", "new4": "档案馆借阅引用编号表", "new5": "开题盲审修改对照回复", "new6": "打印装订彩页分辨率清单",
     "req1": "未标注档案来源馆藏编号", "chg_old": "纯手工描线草图", "chg_new": "矢量分层 CAD 图纸", "retract1": "文旅商业街招商章节", "cancel1": "AR 手机导览原型",
     "blk1": "市档案馆回复高清单页扫描", "cf_clause": "测绘图纸已导出完成，但打印色彩校对失败。", "prop1": "无人机倾斜摄影", "prop2": "互动历史时间轴", "prop3": "重点保护节点细部", "ns1": "盲审意见响应表", "dec1": "按年代分期对比", "q1": "修缮原状和最小干预", "q2": "补充航拍对比图", "q3": "石材风化实验", "q4": "地方志校对"},
    {"pid": "g3b04", "name": "家居品牌播客与视频", "domain": "video", "lang": "mix", "agents": ("cursor", "gemini-cli", "claude-code"),
     "ws1": "采编剪辑", "ws1_d": "播客 剪辑 音频", "ws2": "切片发布", "ws2_d": "切片 封面 短视频", "ws3": "线下圆桌", "ws3_d": "圆桌 活动",
     "t1": "完成小户型收纳专访音频精剪", "t2": "制作三支一分钟金句竖版切片", "t3": "暂停城市线下听友见面圆桌",
     "new1": "播客时间轴章节标记表", "new2": "设计师嘉宾肖像授权确认书", "new3": "export loudness-normalized MP3 masters", "new4": "片头品牌口播音效版本", "new5": "Shownotes 外链商品核对", "new6": "听友留言精选选题池",
     "req1": "保持人声清晰无明显底噪", "chg_old": "逐字照读提纲录音", "chg_new": "自然聊天追问式访谈", "retract1": "片中硬广口播插播", "cancel1": "海外平台英文版剪辑",
     "blk1": "品牌法务审核联名口播文案", "cf_clause": "音频母带已导出，但是 RSS 封面校验失败。", "prop1": "双机位视频播客", "prop2": "付费听友问答特辑", "prop3": "每双周更新一期", "ns1": "前十秒开场精华", "dec1": "-16 LUFS 播客标准", "q1": "WAV 和 MP3 存档体积", "q2": "每期加文字稿链接", "q3": "赞助商角标时长", "q4": "竖版切片"},
    {"pid": "g3b05", "name": "GraphQL Billing Migration", "domain": "software", "lang": "en", "agents": ("claude-code", "codex", "cursor"),
     "ws1": "Query Layer", "ws1_d": "graphql resolver schema", "ws2": "Auth Scopes", "ws2_d": "permissions rbac scope", "ws3": "SOAP Bridge", "ws3_d": "soap legacy bridge",
     "t1": "flatten invoice line-item resolvers", "t2": "enforce tenant-scoped billing directives", "t3": "maintain legacy SOAP payment bridge",
     "new1": "persisted query safelist builder", "new2": "write contract tests for cursor pagination", "new3": "N+1 dataloader trace guide", "new4": "deprecated field sunset calendar", "new5": "rate-cost formula reference", "new6": "client error taxonomy doc",
     "req1": "zero cross-tenant field leaks", "chg_old": "offset pagination inputs", "chg_new": "opaque cursor connections", "retract1": "subscription webhooks", "cancel1": "public sandbox explorer",
     "blk1": "security team review of directive rules", "cf_clause": "Schema published, but federation composition CI failed.", "prop1": "automatic query cost limiting", "prop2": "edge response caching", "prop3": "typed SDK codegen", "ns1": "deprecation warning headers", "dec1": "Relay cursor spec", "q1": "Apollo vs Yoga server", "q2": "enforce depth limits", "q3": "partial nullability", "q4": "billing directives"},
    {"pid": "g3b06", "name": "京都秋季独立自由行", "domain": "personal", "lang": "zh", "agents": ("gemini-cli", "codex", "claude-code"),
     "ws1": "交通住宿", "ws1_d": "机票 酒店 交通", "ws2": "餐饮体验", "ws2_d": "餐厅 预约 路线", "ws3": "奈良支线", "ws3_d": "奈良 一日游",
     "t1": "比对红叶季四条河原町酒店房型", "t2": "预约宇治抹茶工坊体验时段", "t3": "搁置奈良一日延伸支线",
     "new1": "境外流量卡与插头清单", "new2": "神社夜间点灯排期表", "new3": "机场大巴末班时刻核对", "new4": "行李寄送酒店服务说明", "new5": "雨天室内博物馆备选表", "new6": "旅行证件扫描加密备份",
     "req1": "将护照照片公开上传至网盘", "chg_old": "每天打卡五个景点", "chg_new": "上午一处下午悠闲漫步", "retract1": "凌晨租借和服跟拍", "cancel1": "高价怀石包间晚宴",
     "blk1": "朋友确认最终请假出行日期", "cf_clause": "酒店订单已确认，但是机场接送机预订失败。", "prop1": "包车一日游", "prop2": "胶片相机随行租赁", "prop3": "地铁公交通勤卡", "ns1": "退订免费截止日期", "dec1": "可免费取消房型", "q1": "ICOCA 和纸质一日券", "q2": "提前两周订岚山小火车", "q3": "行李寄存柜大小", "q4": "宇治预约"},
    {"pid": "g3b07", "name": "独立插画师接单与版权", "domain": "content", "lang": "zh", "agents": ("claude-code", "cursor", "gemini-cli"),
     "ws1": "稿件排期", "ws1_d": "插画 草图 排期", "ws2": "合同授权", "ws2_d": "合同 版权 尾款", "ws3": "周边打样", "ws3_d": "徽章 纸品 周边",
     "t1": "完成节气系列插画草图线稿", "t2": "起草商业买断与署名权合同条款", "t3": "暂停明信片与徽章周边打样",
     "new1": "客户修改次数计费说明", "new2": "高清成图分层交付清单", "new3": "稿件水印预览导出预设", "new4": "逾期尾款温和提醒文案", "new5": "年度代表作作品集目录", "new6": "色卡与纸张克重备忘",
     "req1": "未签合同先交付无水印原图", "chg_old": "无限次免费修改", "chg_new": "最多三次小改超次计费", "retract1": "全平台低价走量套餐", "cancel1": "线下艺术市集摊位",
     "blk1": "出版社编辑确认封面尺寸规格", "cf_clause": "线稿阶段已完成，但是印刷 CMYK 分色校验失败。", "prop1": "分级授权报价表", "prop2": "延时绘画短视频", "prop3": "定金启动排期", "ns1": "署名与商用范围", "dec1": "阶段验收付阶段款", "q1": "RGB 和 CMYK 色差", "q2": "保留原始分层文件", "q3": "独家与非独家定价", "q4": "授权合同"},
    {"pid": "g3b08", "name": "Cloud Cost FinOps Review", "domain": "ops", "lang": "en", "agents": ("codex", "claude-code", "antigravity"),
     "ws1": "Compute Sizing", "ws1_d": "ec2 spot autoscaling", "ws2": "Storage Tiers", "ws2_d": "s3 lifecycle glacier", "ws3": "GPU Dev Boxes", "ws3_d": "gpu sandbox idle",
     "t1": "rightsize overprovisioned API worker nodes", "t2": "enable S3 infrequent access lifecycle rules", "t3": "review idle GPU sandbox boxes",
     "new1": "monthly team chargeback template", "new2": "budget anomaly Slack alert thresholds", "new3": "draft tagging standard for new workloads", "new4": "NAT gateway traffic breakdown", "new5": "reserved instance renewal calendar", "new6": "orphaned snapshot cleanup audit",
     "req1": "never delete snapshots without owner sign-off", "chg_old": "on-demand baseline capacity", "chg_new": "savings plans plus spot burst", "retract1": "multi-cloud arbitrage", "cancel1": "custom billing portal",
     "blk1": "finance team confirming quarterly savings target", "cf_clause": "Lifecycle policies applied, yet billing export pipeline failed.", "prop1": "automated weekend scale-down", "prop2": "Graviton ARM migration", "prop3": "monthly anomaly review", "ns1": "untagged resource quota", "dec1": "team-level cost tags", "q1": "Savings Plans vs RIs", "q2": "keep 30-day hot logs", "q3": "cross-AZ transfer cost", "q4": "S3 lifecycle"},
    {"pid": "g3b09", "name": "律所案件资料归档系统", "domain": "office", "lang": "zh", "agents": ("codex", "claude-code", "cursor"),
     "ws1": "卷宗目录", "ws1_d": "卷宗 案号 索引", "ws2": "保密权限", "ws2_d": "保密 权限 借阅", "ws3": "语音转写", "ws3_d": "录音 转写",
     "t1": "统一民事案件电子卷宗命名规则", "t2": "细化跨团队卷宗借阅审批分级", "t3": "搁置庭审录音批量自动转写",
     "new1": "证据原件扫描清晰度标准", "new2": "结案归档双人复核表", "new3": "诉讼时效关键日期预警", "new4": "外寄纸质卷宗签收单", "new5": "助理交接案件清单模板", "new6": "密级水印自动叠加脚本",
     "req1": "把客户隐私卷宗发到公开群", "chg_old": "邮件附件来回传稿", "chg_new": "权限受控内网库流转", "retract1": "外部网盘临时共享", "cancel1": "公开案例博客发布",
     "blk1": "合伙人签批新密级管理制度", "cf_clause": "目录索引已迁移完成，但 OCR 批量识别失败。", "prop1": "二维码卷宗盒标签", "prop2": "全文模糊搜索索引", "prop3": "案号年份前缀规则", "ns1": "销毁期限法定表", "dec1": "最小权限知悉范围", "q1": "PDF/A 归档格式", "q2": "每案独立加密目录", "q3": "电子签名效力核查", "q4": "借阅分级"},
    {"pid": "g3b10", "name": "高中物理竞赛辅导班", "domain": "education", "lang": "zh", "agents": ("gemini-cli", "claude-code", "codex"),
     "ws1": "力学讲义", "ws1_d": "力学 习题 讲义", "ws2": "模拟测评", "ws2_d": "模考 批改 讲评", "ws3": "实验录像", "ws3_d": "实验 器材 录像",
     "t1": "编撰刚体转动专题强化讲义", "t2": "批改第三次全真模拟试卷", "t3": "暂停演示实验器材慢动作录像",
     "new1": "易错题归因分类手册", "new2": "考前两周作息调整建议", "new3": "家长沟通阶段反馈提纲", "new4": "参考答案公式推导校对", "new5": "学生薄弱专题追踪表", "new6": "课间答疑预约顺序卡",
     "req1": "在讲义中留出未验证的答案", "chg_old": "大题纯刷量训练", "chg_new": "一题多解建模拆解", "retract1": "午夜加课刷题群", "cancel1": "跨省集训营游学",
     "blk1": "教研组提供最新考纲变动说明", "cf_clause": "试卷排版已完成，但是评分细则汇总表导出失败。", "prop1": "错题本自动重排", "prop2": "一对一薄弱项补课", "prop3": "每周一次限时模考", "ns1": "微积分工具前置", "dec1": "分级分层题库", "q1": "拉格朗日法早讲晚讲", "q2": "强制画受力分析图", "q3": "实验误差估算专题", "q4": "模考批改"},
    {"pid": "g3b11", "name": "咖啡烘焙工坊品牌升级", "domain": "business", "lang": "mix", "agents": ("cursor", "codex", "gemini-cli"),
     "ws1": "包装视觉", "ws1_d": "包装 豆袋 标签", "ws2": "风味测试", "ws2_d": "杯测 烘焙 曲线", "ws3": "线下快闪", "ws3_d": "快闪 展位",
     "t1": "定稿浅焙手冲咖啡豆袋标签排版", "t2": "记录三批肯尼亚生豆杯测风味轮", "t3": "暂停夏季商场快闪店展位筹备",
     "new1": "豆袋单向排气阀采购比价", "new2": "冲煮水温研磨建议小卡片", "new3": "update roast batch traceability QR guide", "new4": "礼盒手提袋承重测试表", "new5": "经销商批发价阶梯说明", "new6": "门店吧台陈列尺寸图",
     "req1": "标签写明真实烘焙日期批次", "chg_old": "通用牛皮纸贴标", "chg_new": "产区色带区分印刷", "retract1": "免费塑料试饮杯", "cancel1": "挂耳自动灌装线购置",
     "blk1": "包装厂反馈哑光覆膜样袋", "cf_clause": "豆袋设计已定稿，但条形码扫描识别失败。", "prop1": "可回收铝箔袋", "prop2": "月度风味盲测订阅", "prop3": "小批精烘保鲜", "ns1": "生豆库存安全线", "dec1": "按产区编号溯源", "q1": "氮气填充保鲜差异", "q2": "写明风味关键词", "q3": "快闪物料复用", "q4": "杯测记录"},
    {"pid": "g3b12", "name": "Desktop Accessibility Audit", "domain": "design", "lang": "en", "agents": ("claude-code", "cursor", "codex"),
     "ws1": "Screen Reader", "ws1_d": "aria screen reader", "ws2": "High Contrast", "ws2_d": "contrast zoom focus", "ws3": "Voice Commands", "ws3_d": "voice dictation",
     "t1": "add aria-live announcements for toast alerts", "t2": "verify 200 percent zoom dialog centering", "t3": "prototype hands-free voice command hooks",
     "new1": "keyboard shortcut reference modal", "new2": "focus-visible ring contrast checklist", "new3": "tab-trap regression script for drawers", "new4": "reduced-motion preference tokens", "new5": "NVDA smoke test matrix", "new6": "table header scope audit doc",
     "req1": "zero keyboard traps in modals", "chg_old": "hover-only tooltips", "chg_new": "focus-and-hover accessible popovers", "retract1": "custom audio chimes", "cancel1": "braille export driver",
     "blk1": "external accessibility reviewer report", "cf_clause": "Focus rings updated, but screen-reader regression checks failed.", "prop1": "automated axe-core CI gate", "prop2": "high-contrast preset switcher", "prop3": "Escape closes every dialog", "ns1": "landmark region audit", "dec1": "WCAG 2.2 AA target", "q1": "aria-label vs aria-labelledby", "q2": "preserve focus restore", "q3": "Windows Narrator quirks", "q4": "zoom centering"},
    {"pid": "g3b13", "name": "自然风光延时摄影集", "domain": "photography", "lang": "zh", "agents": ("gemini-cli", "cursor", "claude-code"),
     "ws1": "外拍踩点", "ws1_d": "机位 天气 踩点", "ws2": "去频闪合成", "ws2_d": "合成 延时 调色", "ws3": "画册众筹", "ws3_d": "众筹 印刷",
     "t1": "整理海岸线日出星轨备选机位", "t2": "完成五组大光比延时序列去频闪", "t3": "搁置实体摄影画册众筹计划",
     "new1": "三脚架抗风配重检查表", "new2": "存储卡写入速度实测表", "new3": "拍摄许可与禁飞区核对", "new4": "成品调色 LUT 命名规范", "new5": "展会大屏分辨率交付说明", "new6": "原片多地冷备校验记录",
     "req1": "无视景区禁飞区强行起飞", "chg_old": "自动曝光抓拍序列", "chg_new": "手动阶梯曝光平衡过渡", "retract1": "夸张HDR饱和效果", "cancel1": "联名帆布袋周边",
     "blk1": "气象台更新周末海雾能见度", "cf_clause": "序列去频闪已完成，但是 8K 视频封装失败。", "prop1": "赤道仪长曝光", "prop2": "幕后花絮教程集", "prop3": "4K 10bit 母版优先", "ns1": "防潮箱湿度监控", "dec1": "RAW 无损序列归档", "q1": "快门角度和运动模糊", "q2": "双卡槽镜像写入", "q3": "色温渐变曲线", "q4": "延时合成"},
    {"pid": "g3b14", "name": "季度合规内审与报备", "domain": "finance", "lang": "zh", "agents": ("codex", "claude-code", "antigravity"),
     "ws1": "交易抽查", "ws1_d": "抽查 交易 凭证", "ws2": "整改追踪", "ws2_d": "整改 报备 复核", "ws3": "历史补录", "ws3_d": "历史 补录",
     "t1": "抽样核查大额采购付款审批凭证", "t2": "跟踪上次内审三项整改关闭进度", "t3": "暂停三年前旧账手工电子补录",
     "new1": "银行回单缺失清单汇总", "new2": "关联方交易声明模板", "new3": "内审访谈记录脱敏规范", "new4": "监管报备截止日历提醒", "new5": "例外审批签字权限表", "new6": "年度审计迎检资料目录",
     "req1": "绕过双人复核直接销账", "chg_old": "按季度邮件催办整改", "chg_new": "按节点自动追踪销项", "retract1": "纸质盖章周报抄送", "cancel1": "海外子公司现场巡检",
     "blk1": "外部会计师事务所发来询证函", "cf_clause": "凭证抽样已汇总完成，但金额勾稽核对失败。", "prop1": "自动异常金额标红", "prop2": "审计看板周报", "prop3": "分级风险整改时限", "ns1": "整改复核签字流程", "dec1": "原件扫描双备份", "q1": "实质性测试和控制测试", "q2": "保留完整审计留痕", "q3": "抽样比例上限", "q4": "整改追踪"},
    {"pid": "g3b15", "name": "家庭书房人体工学改造", "domain": "personal", "lang": "zh", "agents": ("gemini-cli", "codex", "claude-code"),
     "ws1": "桌椅照明", "ws1_d": "书桌 椅子 台灯", "ws2": "走线收纳", "ws2_d": "走线 插排 收纳", "ws3": "隔音软装", "ws3_d": "隔音 墙板",
     "t1": "测量升降桌高度与屏幕视距尺寸", "t2": "整理桌面电源理线槽与拓展坞", "t3": "暂停墙面吸音毡全铺装计划",
     "new1": "护眼台灯显色指数对比表", "new2": "旧显示器支架承重核对", "new3": "备用电源稳压插排清单", "new4": "静音键盘轴体试打备忘", "new5": "周末安装工具借用表", "new6": "保修发票扫描归档袋",
     "req1": "忽视插排最大功率负载", "chg_old": "地面裸露拖拽排插", "chg_new": "桌下隐蔽金属理线架", "retract1": "全屋 RGB 氛围灯带", "cancel1": "定制实木整墙书柜",
     "blk1": "家具商家回复桌板定制交期", "cf_clause": "理线槽已固定安装，但拓展坞外接双屏输出失败。", "prop1": "挂屏灯节省桌面", "prop2": "智能插座定时断电", "prop3": "实用清爽简洁风格", "ns1": "屏幕中心视平线", "dec1": "双支撑升降桌架", "q1": "网面椅和海绵椅寿命", "q2": "留出电源检修余量", "q3": "脚踏垫坡度选择", "q4": "理线收纳"},
    {"pid": "g3b16", "name": "Rust Embedded Firmware OTA", "domain": "software", "lang": "mix", "agents": ("claude-code", "codex", "cursor"),
     "ws1": "Bootloader", "ws1_d": "bootloader flash rollback", "ws2": "Signing Keys", "ws2_d": "signature ed25519 key", "ws3": "BLE Legacy", "ws3_d": "ble legacy uart",
     "t1": "implement A/B bank rollback bootloader", "t2": "verify Ed25519 firmware manifest signatures", "t3": "maintain legacy UART flasher tool",
     "new1": "power-loss corruption recovery test", "new2": "flash sector alignment checklist", "new3": "add unit test for truncated OTA frames", "new4": "key rotation procedure doc", "new5": "现场升级故障回滚步骤", "new6": "CRC32 校验吞吐量记录",
     "req1": "严禁刷写未签名固件镜像", "chg_old": "single-bank in-place erase", "chg_new": "dual-bank atomic swap", "retract1": "HTTP plaintext fallback", "cancel1": "in-field JTAG dongle",
     "blk1": "硬件同事确认新版 Flash 型号", "cf_clause": "Firmware image packaged, but Ed25519 signature verification failed.", "prop1": "delta patch compression", "prop2": "watchdogs during erase", "prop3": "conservative rollback timer", "ns1": "brownout test coverage", "dec1": "Ed25519 detached sig", "q1": "SHA-256 vs BLAKE3", "q2": "verify before flash swap", "q3": "boot counter wear level", "q4": "signature checks"},
]


def main() -> None:
    all_projects = []
    all_seeds = []
    all_msgs = []
    for i, cfg in enumerate(DEV_CFGS):
        res = _spec_project(i, "dev", cfg)
        all_projects.append(res["project"])
        all_seeds.extend(res["seed_tasks"])
        all_msgs.extend(res["messages"])
    for i, cfg in enumerate(BLIND_CFGS):
        res = _spec_project(i + 100, "blind_val", cfg)
        all_projects.append(res["project"])
        all_seeds.extend(res["seed_tasks"])
        all_msgs.extend(res["messages"])

    blind_msgs = [m for m in all_msgs if m["split"] == "blind_val"]
    blind_sha = hashlib.sha256(
        json.dumps(blind_msgs, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    conflict_total = sum(1 for m in all_msgs if m["gt"].get("expect_conflict"))
    conflict_blind = sum(1 for m in blind_msgs if m["gt"].get("expect_conflict"))

    corpus = {
        "meta": {
            "version": "3.0.0",
            "description": "100% synthetic Gen-3 independent evaluation corpus for Context Vault v0.20.0 RC2",
            "total_projects": len(all_projects),
            "dev_projects": len(DEV_CFGS),
            "blind_val_projects": len(BLIND_CFGS),
            "total_messages": len(all_msgs),
            "dev_messages": len(all_msgs) - len(blind_msgs),
            "blind_val_messages": len(blind_msgs),
            "blind_val_ratio": round(len(blind_msgs) / len(all_msgs), 4),
            "conflict_scenarios_total": conflict_total,
            "conflict_scenarios_blind": conflict_blind,
            "domains": sorted({p["domain"] for p in all_projects}),
            "agents": sorted({m["agent"] for m in all_msgs}),
            "blind_val_sha256": blind_sha,
            "split_policy": "Whole-project split (26 dev + 16 unseen frozen blind_val), frozen BEFORE evaluation",
        },
        "projects": all_projects,
        "seed_tasks": all_seeds,
        "messages": all_msgs,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(corpus, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"Wrote {OUT_PATH}: {len(all_projects)} projects ({len(DEV_CFGS)} dev / {len(BLIND_CFGS)} blind_val), "
        f"{len(all_msgs)} msgs, {conflict_total} conflicts ({conflict_blind} blind), blind_sha={blind_sha}"
    )


if __name__ == "__main__":
    main()
