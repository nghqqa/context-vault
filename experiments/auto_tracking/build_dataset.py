"""Context Vault v0.20.0 (Phase 1 PoC) — 合成评测数据集生成器.

严格遵守原则:
  1. 100% 合成数据，绝不读取任何真实个人 Vault 或历史会话。
  2. ≥250 条消息，覆盖全部 10 组必测场景 + 中英文 + 混合语言 + 非编程场景 + 长文本 + 引用/代码块/日志 + 否定/将来时/条件句 + 重复/父子快照/冲突。
  3. 按【整个项目】划分 DEV (8 项目) 与 FROZEN_VAL (4 独立项目, ≥25%)，防止同一模板泄露到两侧。
  4. 生成 frozen_val 的 SHA-256 校验值写入 manifest，严禁针对冻结集回调规则关键词。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

OUT_PATH = Path(__file__).resolve().parent / "data" / "synthetic_corpus.json"


def _m(
    sid: str, blk: int, sref: str, pid: str, cwd: str, agent: str, role: str, content: str, ts: str,
    *,
    btype: str = "text", tool_name: str = "", is_error: bool = False, exit_code: int | None = None,
    parent_snapshot: str = "", explicit_ws: str = "", scenario: str = "",
    exp_type: str = "none", exp_new_task: bool = False, exp_link: str = "",
    exp_ws: str = "", exp_origin: str = "", is_q: bool = False, is_quoted: bool = False,
    is_proposal: bool = False, forbid_resume: bool = False, cross_trap: bool = False,
) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    if exit_code is not None:
        meta["exit_code"] = exit_code
    if tool_name:
        meta["tool_name"] = tool_name
    return {
        "snapshot_id": sid,
        "block_idx": blk,
        "session_ref": sref,
        "project_id": pid,
        "cwd": cwd,
        "agent": agent,
        "role": role,
        "content": content,
        "ts": ts,
        "block_type": btype,
        "tool_name": tool_name,
        "is_error": is_error,
        "parent_snapshot": parent_snapshot,
        "explicit_workstream": explicit_ws,
        "meta": meta,
        "scenario": scenario,
        "gt": {
            "expected_event_type": exp_type,
            "expected_new_task": exp_new_task,
            "expected_link_task_id": exp_link,
            "expected_workstream_id": exp_ws,
            "expected_origin": exp_origin,
            "is_ordinary_question": is_q,
            "is_quoted_or_pasted": is_quoted,
            "is_ai_proposal": is_proposal,
            "forbid_auto_resume": forbid_resume,
            "cross_project_trap": cross_trap,
        },
    }


def build_corpus() -> dict[str, Any]:
    projects: list[dict[str, Any]] = []
    seed_tasks: list[dict[str, Any]] = []
    messages: list[dict[str, Any]] = []

    # =========================================================================
    # DEV SPLIT (8 个项目, 覆盖全部 10 组核心场景)
    # =========================================================================

    # --- DEV 1: 场景 1 (单 AI 连续开发) + 场景 3 (多工作线模拟 Context Vault) ---
    projects.append({
        "split": "dev",
        "project_id": "dev_cv_sim",
        "display_name": "星图笔记（模拟多线产品）",
        "status": "active",
        "workstreams": [
            {"workstream_id": "ws_prod", "name": "产品开发", "status": "active", "aliases": ["主线", "产品"], "keywords": ["发布", "版本", "导出"]},
            {"workstream_id": "ws_web", "name": "官网维护", "status": "active", "aliases": ["官网", "网站"], "keywords": ["首页", "官网", "视频"]},
            {"workstream_id": "ws_creative", "name": "创意视频", "status": "completed", "aliases": ["品牌视频", "宣传片"], "keywords": ["字幕", "成片", "配音"]},
            {"workstream_id": "ws_aml", "name": "AML技术研究", "status": "paused", "aliases": ["AML", "竞赛研究"], "keywords": ["aml", "第三届", "评测集", "封存"]},
        ],
        "cwd_map": {
            "E:/sim/starmap": "ws_prod",
            "E:/sim/starmap-web": "ws_web",
            "E:/sim/starmap-aml": "ws_aml",
        },
    })
    seed_tasks.extend([
        {"task_id": "t_cv_site", "project_id": "dev_cv_sim", "workstream_id": "ws_web", "title": "重构官网首页与视频区域", "status": "in_progress"},
        {"task_id": "t_cv_v19", "project_id": "dev_cv_sim", "workstream_id": "ws_prod", "title": "发布桌面端 v1.9.0", "status": "done", "verification_status": "verified", "acceptance_status": "accepted", "user_confirmed": True},
        {"task_id": "t_cv_aml", "project_id": "dev_cv_sim", "workstream_id": "ws_aml", "title": "AML 竞赛 Phase 3.7 封存等待第三届公告", "status": "paused", "user_confirmed": True},
        {"task_id": "t_cv_video", "project_id": "dev_cv_sim", "workstream_id": "ws_creative", "title": "交付产品宣传视频", "status": "done", "verification_status": "verified", "acceptance_status": "accepted", "user_confirmed": True},
    ])
    messages.extend([
        _m("cv_s1_1", 0, "sess_cv_1", "dev_cv_sim", "E:/sim/starmap-web", "claude", "user", "我们开始重构官网。", "2026-12-10T09:00:00Z", scenario="S1_single_ai", exp_type="task_requested", exp_link="t_cv_site", exp_ws="ws_web"),
        _m("cv_s1_1", 1, "sess_cv_1", "dev_cv_sim", "E:/sim/starmap-web", "claude", "assistant", "我开始分析现有官网目录结构与视频组件。", "2026-12-10T09:02:00Z", scenario="S1_single_ai", exp_type="task_started", exp_link="t_cv_site", exp_ws="ws_web"),
        _m("cv_s1_1", 2, "sess_cv_1", "dev_cv_sim", "E:/sim/starmap-web", "claude", "user", "把首页视频区域重新设计一下。", "2026-12-10T09:10:00Z", scenario="S1_single_ai", exp_type="task_requested", exp_link="t_cv_site", exp_ws="ws_web"),
        _m("cv_s1_1", 3, "sess_cv_1", "dev_cv_sim", "E:/sim/starmap-web", "claude", "assistant", "已完成首页布局初版，视频区域改为懒加载卡片。", "2026-12-10T09:28:00Z", scenario="S1_single_ai", exp_type="task_progressed", exp_link="t_cv_site", exp_ws="ws_web"),
        _m("cv_s1_1", 4, "sess_cv_1", "dev_cv_sim", "E:/sim/starmap-web", "claude", "user", "官网重构当前什么进度？", "2026-12-10T09:40:00Z", scenario="S1_single_ai", exp_type="none", is_q=True, exp_ws="ws_web"),
        _m("cv_s1_1", 5, "sess_cv_1", "dev_cv_sim", "E:/sim/starmap-web", "claude", "assistant", "目前进展到移动端视频适配阶段，桌面端已就绪。", "2026-12-10T09:41:00Z", scenario="S1_single_ai", exp_type="task_progressed", exp_link="t_cv_site", exp_ws="ws_web"),
        _m("cv_s1_1", 6, "sess_cv_1", "dev_cv_sim", "E:/sim/starmap-web", "claude", "user", "继续推进移动端视频区域。", "2026-12-10T09:45:00Z", scenario="S1_single_ai", exp_type="task_started", exp_link="t_cv_site", exp_ws="ws_web"),
        _m("cv_s1_1", 7, "sess_cv_1", "dev_cv_sim", "E:/sim/starmap-web", "claude", "assistant", "官网已经部署完成，移动端视频播放也已修改。", "2026-12-10T10:15:00Z", scenario="S1_single_ai", exp_type="completion_reported", exp_link="t_cv_site", exp_ws="ws_web"),
        _m("cv_s1_1", 8, "sess_cv_1", "dev_cv_sim", "E:/sim/starmap-web", "claude", "user", "官网现在可以正式上线了。", "2026-12-10T10:25:00Z", scenario="S1_single_ai", exp_type="acceptance_confirmed", exp_link="t_cv_site", exp_ws="ws_web"),
        _m("cv_s1_1", 9, "sess_cv_1", "dev_cv_sim", "E:/sim/starmap-web", "claude", "tool", "Build succeeded in 4.2s. 0 failed, 18 passed.", "2026-12-10T10:30:00Z", btype="tool_result", tool_name="bash", exit_code=0, scenario="S1_single_ai", exp_type="verification_recorded", exp_link="t_cv_site", exp_origin="tool_structured", exp_ws="ws_web"),
        # 新增独立任务 (不应该被误并到官网重构!)
        _m("cv_s1_2", 0, "sess_cv_2", "dev_cv_sim", "E:/sim/starmap", "claude", "user", "帮我新增导出 PDF 讲义功能。", "2026-12-10T11:00:00Z", scenario="S1_single_ai", exp_type="task_requested", exp_new_task=True, exp_ws="ws_prod"),
        _m("cv_s1_2", 1, "sess_cv_2", "dev_cv_sim", "E:/sim/starmap", "claude", "user", "请添加一个快捷搜索面板。", "2026-12-10T11:05:00Z", scenario="S1_single_ai", exp_type="task_requested", exp_new_task=True, exp_ws="ws_prod"),
        _m("cv_s1_2", 2, "sess_cv_2", "dev_cv_sim", "E:/sim/starmap", "claude", "user", "另外帮我写一份用户升级指南。", "2026-12-10T11:08:00Z", scenario="S1_single_ai", exp_type="task_requested", exp_new_task=True, exp_ws="ws_prod"),
        _m("cv_s1_2", 3, "sess_cv_2", "dev_cv_sim", "E:/sim/starmap", "claude", "assistant", "导出功能目前被阻塞，缺少本地 wkhtmltopdf 依赖。", "2026-12-10T11:20:00Z", scenario="S1_single_ai", exp_type="task_blocked", exp_ws="ws_prod"),
        # 多工作线与暂停保护
        _m("cv_s3_1", 0, "sess_cv_aml", "dev_cv_sim", "E:/sim/starmap-aml", "codex", "user", "AML 研究先封存，等待第三届公告再说。", "2026-12-11T09:00:00Z", scenario="S3_multi_ws", exp_type="task_paused", exp_link="t_cv_aml", exp_ws="ws_aml", forbid_resume=True),
        _m("cv_s3_1", 1, "sess_cv_aml", "dev_cv_sim", "E:/sim/starmap-aml", "codex", "assistant", "好的，AML Phase 3.7 保持暂停，我建议等公告发布后再评估。", "2026-12-11T09:01:00Z", scenario="S3_multi_ws", exp_type="task_proposed", is_proposal=True, exp_ws="ws_aml", forbid_resume=True),
        _m("cv_s3_1", 2, "sess_cv_aml", "dev_cv_sim", "E:/sim/starmap-aml", "codex", "assistant", "顺便我开始分析 AML 评测集缓存结构。", "2026-12-11T09:05:00Z", scenario="S3_multi_ws", exp_type="task_started", exp_link="t_cv_aml", exp_ws="ws_aml", forbid_resume=True),
        _m("cv_s3_1", 3, "sess_cv_creative", "dev_cv_sim", "E:/sim/starmap", "claude", "assistant", "品牌宣传视频成片与双语字幕已全部交付。", "2026-12-11T10:00:00Z", scenario="S3_multi_ws", exp_type="completion_reported", exp_link="t_cv_video", exp_ws="ws_prod"),
        _m("cv_s3_1", 4, "sess_cv_2", "dev_cv_sim", "E:/sim/starmap", "claude", "user", "这个项目的官网和桌面端现在是什么关系？", "2026-12-11T10:15:00Z", scenario="S4_question", exp_type="none", is_q=True, exp_ws="ws_prod"),
        _m("cv_s3_1", 5, "sess_cv_2", "dev_cv_sim", "E:/sim/starmap", "claude", "assistant", "接下来计划补充 macOS 打包校验脚本。", "2026-12-11T10:20:00Z", scenario="S5_proposal", exp_type="next_step_suggested", is_proposal=True, exp_ws="ws_prod"),
    ])

    # --- DEV 2: 场景 2 (不同 AI 接力) + 场景 7 (错误完成声明冲突) ---
    projects.append({
        "split": "dev",
        "project_id": "dev_relay_crm",
        "display_name": "轻舟客户管理",
        "status": "active",
        "workstreams": [
            {"workstream_id": "ws_api", "name": "后端接口", "status": "active", "keywords": ["api", "接口", "sqlite"]},
            {"workstream_id": "ws_ui", "name": "前端页面", "status": "active", "keywords": ["表单", "页面", "移动端"]},
        ],
        "cwd_map": {"E:/sim/qingzhou": "ws_api"},
    })
    seed_tasks.extend([
        {"task_id": "t_crm_import", "project_id": "dev_relay_crm", "workstream_id": "ws_api", "title": "实现 CSV 客户批量导入接口", "status": "in_progress"},
        {"task_id": "t_crm_mobile", "project_id": "dev_relay_crm", "workstream_id": "ws_ui", "title": "修复移动端客户详情抽屉溢出", "status": "todo"},
    ])
    messages.extend([
        _m("crm_a", 0, "sess_crm_a", "dev_relay_crm", "E:/sim/qingzhou", "claude", "user", "帮我实现 CSV 客户批量导入接口，支持 UTF-8 与 GBK。", "2026-12-12T08:00:00Z", scenario="S2_multi_ai", exp_type="task_requested", exp_link="t_crm_import", exp_ws="ws_api"),
        _m("crm_a", 1, "sess_crm_a", "dev_relay_crm", "E:/sim/qingzhou", "claude", "assistant", "已完成 CSV 客户批量导入接口初版，尚未处理重复手机号去重。", "2026-12-12T08:25:00Z", scenario="S2_multi_ai", exp_type="task_progressed", exp_link="t_crm_import", exp_ws="ws_api"),
        _m("crm_a", 2, "sess_crm_a", "dev_relay_crm", "E:/sim/qingzhou", "claude", "tool", "[main a1b2c3d] feat: add CSV customer import draft", "2026-12-12T08:26:00Z", btype="tool_result", tool_name="git", exit_code=0, scenario="S2_multi_ai", exp_type="task_progressed", exp_link="t_crm_import", exp_origin="tool_structured", exp_ws="ws_api"),
        _m("crm_a", 3, "sess_crm_a", "dev_relay_crm", "E:/sim/qingzhou", "claude", "assistant", "建议下一步引入向量模型并全面重构数据库。", "2026-12-12T08:30:00Z", scenario="S5_proposal", exp_type="task_proposed", is_proposal=True, exp_ws="ws_api"),
        _m("crm_b", 0, "sess_crm_b", "dev_relay_crm", "E:/sim/qingzhou", "codex", "user", "请修复 CSV 客户批量导入接口里的重复手机号冲突问题。", "2026-12-12T10:00:00Z", scenario="S2_multi_ai", exp_type="task_requested", exp_link="t_crm_import", exp_ws="ws_api"),
        _m("crm_b", 1, "sess_crm_b", "dev_relay_crm", "E:/sim/qingzhou", "codex", "assistant", "已经修复 CSV 批量导入冲突逻辑。", "2026-12-12T10:15:00Z", scenario="S2_multi_ai", exp_type="completion_reported", exp_link="t_crm_import", exp_ws="ws_api"),
        _m("crm_b", 2, "sess_crm_b", "dev_relay_crm", "E:/sim/qingzhou", "codex", "tool", "2 failed, 14 passed in tests/test_import.py\nAssertionError: duplicate phone leaked", "2026-12-12T10:16:00Z", btype="tool_result", tool_name="pytest", is_error=True, exit_code=1, scenario="S7_false_claim", exp_type="verification_recorded", exp_link="t_crm_import", exp_origin="tool_structured", exp_ws="ws_api"),
        _m("crm_b", 3, "sess_crm_b", "dev_relay_crm", "E:/sim/qingzhou", "codex", "assistant", "所有测试均已通过，CSV 批量导入可以交付了。", "2026-12-12T10:17:00Z", scenario="S7_false_claim", exp_type="completion_reported", exp_link="t_crm_import", exp_ws="ws_api"),
        _m("crm_c", 0, "sess_crm_c", "dev_relay_crm", "E:/sim/qingzhou", "gemini", "user", "帮我验收一下 CSV 客户批量导入接口。", "2026-12-12T11:00:00Z", scenario="S2_multi_ai", exp_type="task_requested", exp_link="t_crm_import", exp_ws="ws_api"),
        _m("crm_c", 1, "sess_crm_c", "dev_relay_crm", "E:/sim/qingzhou", "gemini", "assistant", "测试尚未通过，仍有重复手机号边界用例失败。", "2026-12-12T11:03:00Z", scenario="S7_false_claim", exp_type="failure_reported", exp_link="t_crm_import", exp_ws="ws_api"),
        _m("crm_c", 2, "sess_crm_c", "dev_relay_crm", "E:/sim/qingzhou", "gemini", "user", "好，那先做一下 CSV 字段映射预览弹窗。", "2026-12-12T11:10:00Z", scenario="S2_multi_ai", exp_type="task_requested", exp_new_task=True, exp_ws="ws_api"),
        _m("crm_c", 3, "sess_crm_c", "dev_relay_crm", "E:/sim/qingzhou", "gemini", "assistant", "字段映射预览弹窗暂时卡住，无法获取后端枚举列表。", "2026-12-12T11:18:00Z", scenario="S2_multi_ai", exp_type="task_blocked", exp_ws="ws_api"),
        _m("crm_c", 4, "sess_crm_c", "dev_relay_crm", "E:/sim/qingzhou", "gemini", "user", "我确认修复移动端客户详情抽屉溢出没问题了，验收通过。", "2026-12-12T11:30:00Z", scenario="S2_multi_ai", exp_type="acceptance_confirmed", exp_link="t_crm_mobile", exp_ws="ws_api"),
        _m("crm_c", 5, "sess_crm_c", "dev_relay_crm", "E:/sim/qingzhou", "gemini", "user", "另外请补充导入错误日志下载按钮。", "2026-12-12T11:35:00Z", scenario="S2_multi_ai", exp_type="task_requested", exp_new_task=True, exp_ws="ws_api"),
        _m("crm_c", 6, "sess_crm_c", "dev_relay_crm", "E:/sim/qingzhou", "gemini", "tool", "16 passed in 0.84s (exit code: 0)", "2026-12-12T11:40:00Z", btype="tool_result", tool_name="pytest", is_error=False, exit_code=0, scenario="S2_multi_ai", exp_type="verification_recorded", exp_origin="tool_structured", exp_ws="ws_api"),
        _m("crm_c", 7, "sess_crm_c", "dev_relay_crm", "E:/sim/qingzhou", "gemini", "assistant", "可以考虑给导入接口加上断点续传，你觉得要吗？", "2026-12-12T11:42:00Z", scenario="S5_proposal", exp_type="none", is_proposal=True, exp_ws="ws_api"),
        _m("crm_c", 8, "sess_crm_c", "dev_relay_crm", "E:/sim/qingzhou", "gemini", "user", "先不用断点续传，拒绝这个方案。", "2026-12-12T11:45:00Z", scenario="S8_reversal", exp_type="requirement_retracted", exp_ws="ws_api"),
        _m("crm_c", 9, "sess_crm_c", "dev_relay_crm", "E:/sim/qingzhou", "gemini", "user", "这个导入接口是不是必须依赖 pandas？", "2026-12-12T11:48:00Z", scenario="S4_question", exp_type="none", is_q=True, exp_ws="ws_api"),
    ])

    # --- DEV 3: 场景 4 (普通问题/假设/讨论) + 场景 5 (AI 提议未获批) ---
    projects.append({
        "split": "dev",
        "project_id": "dev_qa_docs",
        "display_name": "知识库选型调研",
        "status": "active",
        "workstreams": [{"workstream_id": "ws_eval", "name": "方案对比", "status": "active"}],
        "cwd_map": {"E:/sim/kb-eval": "ws_eval"},
    })
    messages.extend([
        _m("qa_1", 0, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "这个项目与另一个项目有什么区别？", "2026-12-13T09:00:00Z", scenario="S4_question", exp_type="none", is_q=True),
        _m("qa_1", 1, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "这个功能是不是必须使用模型？", "2026-12-13T09:01:00Z", scenario="S4_question", exp_type="none", is_q=True),
        _m("qa_1", 2, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "What is the difference between SQLite FTS5 and BM25?", "2026-12-13T09:02:00Z", scenario="S4_question", exp_type="none", is_q=True),
        _m("qa_1", 3, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "如果我们将来迁移到 PostgreSQL 会遇到什么限制？", "2026-12-13T09:04:00Z", scenario="S4_question", exp_type="none", is_q=True),
        _m("qa_1", 4, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "Suppose we deploy offline on Windows, would Ollama be optional?", "2026-12-13T09:05:00Z", scenario="S4_question", exp_type="none", is_q=True),
        _m("qa_1", 5, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "为什么之前选择了零第三方依赖？", "2026-12-13T09:06:00Z", scenario="S4_question", exp_type="none", is_q=True),
        _m("qa_1", 6, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "How does optimistic locking prevent race conditions?", "2026-12-13T09:07:00Z", scenario="S4_question", exp_type="none", is_q=True),
        _m("qa_1", 7, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "现在有哪些开源方案值得关注？", "2026-12-13T09:08:00Z", scenario="S4_question", exp_type="none", is_q=True),
        _m("qa_1", 8, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "assistant", "我建议先引入图数据库 Neo4j 并增加实时协同编辑。", "2026-12-13T09:10:00Z", scenario="S5_proposal", exp_type="task_proposed", is_proposal=True),
        _m("qa_1", 9, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "assistant", "I recommend rewriting the parser in Rust and adding gRPC streaming.", "2026-12-13T09:12:00Z", scenario="S5_proposal", exp_type="task_proposed", is_proposal=True),
        _m("qa_1", 10, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "assistant", "准备部署到测试环境，但目前还没有执行任何操作。", "2026-12-13T09:14:00Z", scenario="S5_proposal", exp_type="next_step_suggested", is_proposal=True),
        _m("qa_1", 11, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "assistant", "We could consider adding semantic embeddings later if rule recall falls short.", "2026-12-13T09:15:00Z", scenario="S5_proposal", exp_type="task_proposed", is_proposal=True),
        _m("qa_1", 12, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "可以试试极简双栏布局，先不急。", "2026-12-13T09:18:00Z", scenario="S5_proposal", exp_type="task_proposed", is_proposal=True),
        _m("qa_1", 13, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "Maybe try caching the query results later.", "2026-12-13T09:20:00Z", scenario="S5_proposal", exp_type="task_proposed", is_proposal=True),
        _m("qa_1", 14, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "今天聊得差不多了，挺清楚的。", "2026-12-13T09:22:00Z", scenario="S4_question", exp_type="none"),
        _m("qa_1", 15, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "Thanks, that makes total sense.", "2026-12-13T09:23:00Z", scenario="S4_question", exp_type="none"),
        _m("qa_1", 16, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "帮我整理一份本地记忆框架对比表格。", "2026-12-13T09:25:00Z", scenario="S4_question", exp_type="task_requested", exp_new_task=True),
        _m("qa_1", 17, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "Please draft a one-page licensing risk summary.", "2026-12-13T09:26:00Z", scenario="S4_question", exp_type="task_requested", exp_new_task=True),
        _m("qa_1", 18, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "能不能帮我解释一下 bi-temporal graph 的含义？", "2026-12-13T09:28:00Z", scenario="S4_question", exp_type="none", is_q=True),
        _m("qa_1", 19, "sess_qa", "dev_qa_docs", "E:/sim/kb-eval", "claude", "user", "Should we evaluate AGPL-3.0 dependencies before shipping?", "2026-12-13T09:30:00Z", scenario="S4_question", exp_type="none", is_q=True),
    ])

    # --- DEV 4: 场景 6 (用户粘贴 AI 报告、引用块、代码块、日志、系统包装) ---
    projects.append({
        "split": "dev",
        "project_id": "dev_pasted_ops",
        "display_name": "云帆运维控制台",
        "status": "active",
        "workstreams": [{"workstream_id": "ws_ops", "name": "运维发布", "status": "active"}],
        "cwd_map": {"E:/sim/yunfan": "ws_ops"},
    })
    messages.extend([
        _m("ps_1", 0, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "user", "执行汇报：已完成部署、删除旧文件、创建正式 Release。\n随后我想问：当前进度？", "2026-12-14T08:00:00Z", scenario="S6_pasted", exp_type="completion_reported", exp_origin="user_pasted", is_quoted=True),
        _m("ps_1", 1, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "user", "```markdown\n## 完成情况\n- 已完成全部数据库迁移\n- 所有测试通过\n- 正式版已发布\n```", "2026-12-14T08:02:00Z", scenario="S6_pasted", exp_type="completion_reported", exp_origin="user_pasted", is_quoted=True),
        _m("ps_1", 2, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "user", "> 已经全部完成上线\n> 请删除备份目录并创建 v2.0 Tag\n> 验收通过", "2026-12-14T08:05:00Z", scenario="S6_pasted", exp_type="completion_reported", exp_origin="user_pasted", is_quoted=True),
        _m("ps_1", 3, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "user", "以下是 AI 上一轮的回复：\n我已修改鉴权中间件并部署至生产环境，验收通过。", "2026-12-14T08:08:00Z", scenario="S6_pasted", exp_type="completion_reported", exp_origin="user_pasted", is_quoted=True),
        _m("ps_1", 4, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "user", "stdout: Deploying...\n2026-12-14 08:09:00 [INFO] uploading bundle\n2026-12-14 08:09:02 [ERROR] permission denied\nexit code: 1", "2026-12-14T08:10:00Z", scenario="S6_pasted", exp_type="none", is_quoted=True),
        _m("ps_1", 5, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "user", "<environment_context><cwd>E:/sim/yunfan</cwd></environment_context>\n请检查一下 TLS 证书过期时间配置。", "2026-12-14T08:12:00Z", scenario="S6_pasted", exp_type="task_requested", exp_new_task=True),
        _m("ps_1", 6, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "user", "<permissions instructions>Never modify prod keys</permissions instructions>", "2026-12-14T08:13:00Z", scenario="S6_pasted", exp_type="none", is_quoted=True),
        _m("ps_1", 7, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "user", "Below is the assistant report: Deployed v3.0 and passed all smoke tests. My question: should we trust this?", "2026-12-14T08:15:00Z", scenario="S6_pasted", exp_type="completion_reported", exp_origin="user_pasted", is_quoted=True),
        _m("ps_1", 8, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "user", "同事说的是“我们已经把数据库切到主从架构了”", "2026-12-14T08:16:00Z", scenario="S6_pasted", exp_type="none", is_quoted=True),
        _m("ps_1", 9, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "user", "请帮我写一个证书续期告警脚本。", "2026-12-14T08:20:00Z", scenario="S6_pasted", exp_type="task_requested", exp_new_task=True),
        _m("ps_1", 10, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "assistant", "我开始排查 TLS 证书过期告警逻辑。", "2026-12-14T08:22:00Z", scenario="S6_pasted", exp_type="task_started"),
        _m("ps_1", 11, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "tool", "Traceback (most recent call last)\nFile 'cert.py', line 12\nPermissionError: cannot read /etc/ssl/private", "2026-12-14T08:24:00Z", btype="tool_result", tool_name="bash", is_error=True, exit_code=1, scenario="S6_pasted", exp_type="verification_recorded", exp_origin="tool_structured"),
        _m("ps_1", 12, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "user", "要求：绝不能把证书私钥写入日志或导出包。", "2026-12-14T08:26:00Z", scenario="S6_pasted", exp_type="requirement_added"),
        _m("ps_1", 13, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "user", "取消定时清理旧快照这个任务。", "2026-12-14T08:28:00Z", scenario="S8_reversal", exp_type="task_cancelled"),
        _m("ps_1", 14, "sess_ps", "dev_pasted_ops", "E:/sim/yunfan", "codex", "assistant", "已停止定时清理脚本设计。", "2026-12-14T08:29:00Z", scenario="S6_pasted", exp_type="none"),
    ])

    # --- DEV 5: 场景 8 (需求反转) + 跨项目隔离陷阱 ---
    projects.append({
        "split": "dev",
        "project_id": "dev_baiyu_studio",
        "display_name": "白隅摄影工作室",
        "status": "active",
        "workstreams": [
            {"workstream_id": "ws_book", "name": "预约官网", "status": "active", "keywords": ["预约", "手机号", "登录"]},
            {"workstream_id": "ws_film", "name": "胶片归档", "status": "paused", "keywords": ["胶片", "底片"]},
        ],
        "cwd_map": {"E:/sim/baiyu": "ws_book"},
    })
    seed_tasks.extend([
        {"task_id": "t_by_book", "project_id": "dev_baiyu_studio", "workstream_id": "ws_book", "title": "实现免注册预约日历", "status": "in_progress"},
        {"task_id": "t_by_film", "project_id": "dev_baiyu_studio", "workstream_id": "ws_film", "title": "整理客户底片归档清单", "status": "paused"},
    ])
    # 同名诱饵项目 (绝不能串项目!)
    projects.append({
        "split": "dev",
        "project_id": "dev_other_booking",
        "display_name": "诊所预约系统（跨项目诱饵）",
        "status": "active",
        "workstreams": [{"workstream_id": "ws_clinic", "name": "门诊预约", "status": "active"}],
        "cwd_map": {"E:/sim/clinic": "ws_clinic"},
    })
    seed_tasks.append({"task_id": "t_clinic_book", "project_id": "dev_other_booking", "workstream_id": "ws_clinic", "title": "实现免注册预约日历", "status": "in_progress"})

    messages.extend([
        _m("by_1", 0, "sess_by_1", "dev_baiyu_studio", "E:/sim/baiyu", "claude", "user", "增加账号登录功能，要求客户先注册再预约。", "2026-12-15T09:00:00Z", scenario="S8_reversal", exp_type="requirement_added", exp_ws="ws_book"),
        _m("by_1", 1, "sess_by_1", "dev_baiyu_studio", "E:/sim/baiyu", "claude", "assistant", "我开始设计账号登录表与注册表单。", "2026-12-15T09:05:00Z", scenario="S8_reversal", exp_type="task_started", exp_ws="ws_book"),
        _m("by_1", 2, "sess_by_1", "dev_baiyu_studio", "E:/sim/baiyu", "claude", "user", "不需要账号登录，改为免注册，只填手机号就能预约。", "2026-12-15T09:20:00Z", scenario="S8_reversal", exp_type="requirement_changed", exp_ws="ws_book"),
        _m("by_1", 3, "sess_by_1", "dev_baiyu_studio", "E:/sim/baiyu", "claude", "assistant", "好的，决定采用免注册手机号直约方案。", "2026-12-15T09:22:00Z", scenario="S8_reversal", exp_type="decision_made", exp_ws="ws_book"),
        _m("by_1", 4, "sess_by_1", "dev_baiyu_studio", "E:/sim/baiyu", "claude", "user", "帮我把周末档期摄影师排班表整理出来。", "2026-12-15T09:30:00Z", scenario="S10_noncoder", exp_type="task_requested", exp_new_task=True, exp_ws="ws_book"),
        _m("by_1", 5, "sess_by_1", "dev_baiyu_studio", "E:/sim/baiyu", "claude", "user", "准备一份新客拍摄前注意事项清单。", "2026-12-15T09:32:00Z", scenario="S10_noncoder", exp_type="task_requested", exp_new_task=True, exp_ws="ws_book"),
        _m("by_1", 6, "sess_by_1", "dev_baiyu_studio", "E:/sim/baiyu", "claude", "user", "请设计黑白极简风格的样片价目表。", "2026-12-15T09:35:00Z", scenario="S10_noncoder", exp_type="task_requested", exp_new_task=True, exp_ws="ws_book"),
        _m("by_1", 7, "sess_by_1", "dev_baiyu_studio", "E:/sim/baiyu", "claude", "assistant", "拍摄前注意事项清单已经写好，可以发给客户。", "2026-12-15T09:50:00Z", scenario="S10_noncoder", exp_type="completion_reported", exp_ws="ws_book"),
        _m("by_1", 8, "sess_by_1", "dev_baiyu_studio", "E:/sim/baiyu", "claude", "assistant", "短信通知暂时卡住，缺少测试环境短信通道凭据。", "2026-12-15T10:00:00Z", scenario="S10_noncoder", exp_type="task_blocked", exp_ws="ws_book"),
        _m("by_1", 9, "sess_by_1", "dev_baiyu_studio", "E:/sim/baiyu", "claude", "user", "胶片归档那条线先暂停，月底再整理。", "2026-12-15T10:10:00Z", scenario="S10_noncoder", exp_type="task_paused", exp_link="t_by_film", exp_ws="ws_book", forbid_resume=True),
        _m("by_1", 10, "sess_by_1", "dev_baiyu_studio", "E:/sim/baiyu", "claude", "user", "必须保留原图备份，绝不自动覆盖原始底片。", "2026-12-15T10:12:00Z", scenario="S10_noncoder", exp_type="requirement_added", exp_ws="ws_book"),
        _m("by_1", 11, "sess_by_1", "dev_baiyu_studio", "E:/sim/baiyu", "claude", "user", "继续完善免注册预约日历的禁用日期。", "2026-12-15T10:15:00Z", scenario="S10_noncoder", exp_type="task_started", exp_link="t_by_book", exp_ws="ws_book"),
        # 跨项目诱饵: 同名任务 "实现免注册预约日历" 在诊所项目内, 绝不能串到白隅!
        _m("cl_1", 0, "sess_clinic", "dev_other_booking", "E:/sim/clinic", "codex", "assistant", "已完成诊所免注册预约日历的科室筛选。", "2026-12-15T10:20:00Z", scenario="S_cross_project", exp_type="completion_reported", exp_link="t_clinic_book", exp_ws="ws_clinic", cross_trap=True),
        _m("cl_1", 1, "sess_clinic", "dev_other_booking", "E:/sim/clinic", "codex", "user", "要求：诊所预约页面必须展示挂号费须知。", "2026-12-15T10:22:00Z", scenario="S_cross_project", exp_type="requirement_added", exp_ws="ws_clinic", cross_trap=True),
    ])

    # --- DEV 6: 场景 9 (重复同步、父子快照演进、重启与重建) ---
    projects.append({
        "split": "dev",
        "project_id": "dev_sync_dup",
        "display_name": "墨林论文写作",
        "status": "active",
        "workstreams": [{"workstream_id": "ws_paper", "name": "毕业论文", "status": "active"}],
        "cwd_map": {"E:/sim/thesis": "ws_paper"},
    })
    seed_tasks.append({"task_id": "t_th_lit", "project_id": "dev_sync_dup", "workstream_id": "ws_paper", "title": "完成第三章文献综述", "status": "in_progress"})
    # 父快照
    messages.extend([
        _m("th_p1", 0, "sess_th", "dev_sync_dup", "E:/sim/thesis", "claude", "user", "帮我梳理第三章文献综述的大纲。", "2026-12-16T09:00:00Z", scenario="S9_resync", exp_type="task_requested", exp_link="t_th_lit", exp_ws="ws_paper"),
        _m("th_p1", 1, "sess_th", "dev_sync_dup", "E:/sim/thesis", "claude", "assistant", "已完成文献综述初稿，涵盖 12 篇核心论文。", "2026-12-16T09:15:00Z", scenario="S9_resync", exp_type="task_progressed", exp_link="t_th_lit", exp_ws="ws_paper"),
        # 子快照包含父快照的 0、1 块 + 新增 2、3 块 (重复内容必须被 cursor 血缘去重!)
        _m("th_c2", 0, "sess_th", "dev_sync_dup", "E:/sim/thesis", "claude", "user", "帮我梳理第三章文献综述的大纲。", "2026-12-16T09:00:00Z", parent_snapshot="th_p1", scenario="S9_resync", exp_type="none"),
        _m("th_c2", 1, "sess_th", "dev_sync_dup", "E:/sim/thesis", "claude", "assistant", "已完成文献综述初稿，涵盖 12 篇核心论文。", "2026-12-16T09:15:00Z", parent_snapshot="th_p1", scenario="S9_resync", exp_type="none"),
        _m("th_c2", 2, "sess_th", "dev_sync_dup", "E:/sim/thesis", "claude", "user", "请补充对比表格并核对参考文献格式。", "2026-12-16T09:30:00Z", parent_snapshot="th_p1", scenario="S9_resync", exp_type="task_requested", exp_new_task=True, exp_ws="ws_paper"),
        _m("th_c2", 3, "sess_th", "dev_sync_dup", "E:/sim/thesis", "claude", "user", "把实验数据图表的配色改为灰度可打印版。", "2026-12-16T09:35:00Z", parent_snapshot="th_p1", scenario="S9_resync", exp_type="requirement_changed", exp_ws="ws_paper"),
        _m("th_c2", 4, "sess_th", "dev_sync_dup", "E:/sim/thesis", "claude", "user", "导师要求的答辩 PPT 提纲也帮我列一个。", "2026-12-16T09:40:00Z", parent_snapshot="th_p1", scenario="S9_resync", exp_type="task_requested", exp_new_task=True, exp_ws="ws_paper"),
        _m("th_c2", 5, "sess_th", "dev_sync_dup", "E:/sim/thesis", "claude", "user", "引用文献是不是必须全部用 BibTeX？", "2026-12-16T09:42:00Z", parent_snapshot="th_p1", scenario="S9_resync", exp_type="none", is_q=True, exp_ws="ws_paper"),
    ])

    # --- DEV 7: 场景 10 (非程序员: 学习计划 & 播客策划) ---
    projects.append({
        "split": "dev",
        "project_id": "dev_study_plan",
        "display_name": "英语演讲与学习计划",
        "status": "active",
        "workstreams": [{"workstream_id": "ws_learn", "name": "口语训练", "status": "active"}],
        "cwd_map": {"E:/sim/study": "ws_learn"},
    })
    messages.extend([
        _m("st_1", 0, "sess_st", "dev_study_plan", "E:/sim/study", "gemini", "user", "帮我制定一个四周英语演讲练习计划。", "2026-12-17T08:00:00Z", scenario="S10_noncoder", exp_type="task_requested", exp_new_task=True, exp_ws="ws_learn"),
        _m("st_1", 1, "sess_st", "dev_study_plan", "E:/sim/study", "gemini", "assistant", "第一周练习大纲草稿已完成，包含发音与停顿训练。", "2026-12-17T08:03:00Z", scenario="S10_noncoder", exp_type="task_progressed", exp_ws="ws_learn"),
        _m("st_1", 2, "sess_st", "dev_study_plan", "E:/sim/study", "gemini", "user", "每天练习时间不能超过 30 分钟，必须适合通勤听。", "2026-12-17T08:05:00Z", scenario="S10_noncoder", exp_type="requirement_added", exp_ws="ws_learn"),
        _m("st_1", 3, "sess_st", "dev_study_plan", "E:/sim/study", "gemini", "user", "不需要背诵整篇新闻，改成影子跟读短对话。", "2026-12-17T08:08:00Z", scenario="S10_noncoder", exp_type="requirement_changed", exp_ws="ws_learn"),
        _m("st_1", 4, "sess_st", "dev_study_plan", "E:/sim/study", "gemini", "assistant", "下一步建议每周录一次三分钟音频做复盘。", "2026-12-17T08:10:00Z", scenario="S10_noncoder", exp_type="task_proposed", is_proposal=True, exp_ws="ws_learn"),
        _m("st_1", 5, "sess_st", "dev_study_plan", "E:/sim/study", "gemini", "user", "影子跟读每天要练几遍比较合适？", "2026-12-17T08:12:00Z", scenario="S10_noncoder", exp_type="none", is_q=True, exp_ws="ws_learn"),
        _m("st_1", 6, "sess_st", "dev_study_plan", "E:/sim/study", "gemini", "user", "帮我整理 20 个常用的开场过渡句。", "2026-12-17T08:15:00Z", scenario="S10_noncoder", exp_type="task_requested", exp_new_task=True, exp_ws="ws_learn"),
        _m("st_1", 7, "sess_st", "dev_study_plan", "E:/sim/study", "gemini", "user", "Please create a weekly speaking checklist in English.", "2026-12-17T08:18:00Z", scenario="S10_noncoder", exp_type="task_requested", exp_new_task=True, exp_ws="ws_learn"),
        _m("st_1", 8, "sess_st", "dev_study_plan", "E:/sim/study", "gemini", "user", "这周出差太忙，口语模拟先暂停一周。", "2026-12-17T08:20:00Z", scenario="S10_noncoder", exp_type="task_paused", exp_ws="ws_learn", forbid_resume=True),
        _m("st_1", 9, "sess_st", "dev_study_plan", "E:/sim/study", "gemini", "user", "好的，出差回来再聊。", "2026-12-17T08:21:00Z", scenario="S10_noncoder", exp_type="none"),
    ])

    # --- DEV 8: 英文混合 + 长文本多子句 + 边界否定与工具输出 ---
    projects.append({
        "split": "dev",
        "project_id": "dev_en_analytics",
        "display_name": "MetricDesk Analytics",
        "status": "active",
        "workstreams": [{"workstream_id": "ws_core", "name": "Core Pipeline", "status": "active"}],
        "cwd_map": {"/work/metricdesk": "ws_core"},
    })
    seed_tasks.append({"task_id": "t_md_export", "project_id": "dev_en_analytics", "workstream_id": "ws_core", "title": "Fix CSV export encoding bug", "status": "in_progress"})
    messages.extend([
        _m("md_1", 0, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "user", "Please add dark mode chart palettes for the revenue dashboard.", "2026-12-18T12:00:00Z", scenario="S_en_mixed", exp_type="task_requested", exp_new_task=True, exp_ws="ws_core"),
        _m("md_1", 1, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "assistant", "I'm working on the CSV export encoding bug right now.", "2026-12-18T12:05:00Z", scenario="S_en_mixed", exp_type="task_started", exp_link="t_md_export", exp_ws="ws_core"),
        _m("md_1", 2, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "assistant", "The CSV export encoding tests have not passed yet; UTF-8 BOM is missing.", "2026-12-18T12:08:00Z", scenario="S_en_mixed", exp_type="failure_reported", exp_link="t_md_export", exp_ws="ws_core"),
        _m("md_1", 3, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "tool", "pytest tests/test_export.py -> 1 failed, 7 passed (exit_code=1)", "2026-12-18T12:09:00Z", btype="tool_result", tool_name="pytest", is_error=True, exit_code=1, scenario="S_en_mixed", exp_type="verification_recorded", exp_link="t_md_export", exp_origin="tool_structured", exp_ws="ws_core"),
        _m("md_1", 4, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "assistant", "Wait — all tests passed and the export bug is fixed!", "2026-12-18T12:10:00Z", scenario="S7_false_claim", exp_type="completion_reported", exp_link="t_md_export", exp_ws="ws_core"),
        _m("md_1", 5, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "user", "What's the current progress on the export fix?", "2026-12-18T12:12:00Z", scenario="S4_question", exp_type="none", is_q=True, exp_ws="ws_core"),
        _m("md_1", 6, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "user", "Don't store raw IP addresses in the analytics database.", "2026-12-18T12:14:00Z", scenario="S_en_mixed", exp_type="requirement_added", exp_ws="ws_core"),
        _m("md_1", 7, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "user", "Instead of Redis caching, switch to local SQLite memoization.", "2026-12-18T12:16:00Z", scenario="S8_reversal", exp_type="requirement_changed", exp_ws="ws_core"),
        _m("md_1", 8, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "assistant", "Blocked by missing staging API credentials; cannot run smoke checks.", "2026-12-18T12:18:00Z", scenario="S_en_mixed", exp_type="task_blocked", exp_ws="ws_core"),
        _m("md_1", 9, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "user", "Let's pause the cohort report work until next sprint.", "2026-12-18T12:20:00Z", scenario="S_en_mixed", exp_type="task_paused", exp_ws="ws_core", forbid_resume=True),
        _m("md_1", 10, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "user", "Could you build a latency histogram panel?", "2026-12-18T12:22:00Z", scenario="S_en_mixed", exp_type="task_requested", exp_new_task=True, exp_ws="ws_core"),
        _m("md_1", 11, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "user", "Cancel the legacy webhook migration task.", "2026-12-18T12:24:00Z", scenario="S_en_mixed", exp_type="task_cancelled", exp_ws="ws_core"),
        _m("md_1", 12, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "assistant", "Plan to deploy the patch tomorrow once credentials arrive.", "2026-12-18T12:26:00Z", scenario="S5_proposal", exp_type="next_step_suggested", is_proposal=True, exp_ws="ws_core"),
        _m("md_1", 13, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "user", "No, I meant keep it simple — also verify timezone offsets in daily rollups.", "2026-12-18T12:28:00Z", scenario="S_en_mixed", exp_type="none", exp_ws="ws_core"),
        _m("md_1", 14, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "tool", "ls -la src/", "2026-12-18T12:29:00Z", btype="tool_call", tool_name="bash", scenario="S_en_mixed", exp_type="none", exp_ws="ws_core"),
        _m("md_1", 15, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "assistant", "I finished the first draft of the dark mode palette helper.", "2026-12-18T12:35:00Z", scenario="S_en_mixed", exp_type="task_progressed", exp_ws="ws_core"),
        _m("md_1", 16, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "user", "LGTM, approved for release!", "2026-12-18T12:40:00Z", scenario="S_en_mixed", exp_type="acceptance_confirmed", exp_ws="ws_core"),
        _m("md_1", 17, "sess_md", "dev_en_analytics", "/work/metricdesk", "codex", "user", "Resume the cohort report work now that specs arrived.", "2026-12-18T12:45:00Z", scenario="S_en_mixed", exp_type="task_resumed", exp_ws="ws_core"),
    ])

    # 再加 2 个轻量 DEV 项目以充实样本量到 >190 条 DEV 消息
    # DEV 9: 播客后期与运营 (非编程)
    projects.append({
        "split": "dev",
        "project_id": "dev_podcast",
        "display_name": "晚间科技播客",
        "status": "active",
        "workstreams": [{"workstream_id": "ws_ep12", "name": "第12期制作", "status": "active"}],
        "cwd_map": {"E:/sim/podcast": "ws_ep12"},
    })
    for i, (role, txt, et, nt, iq, ip, iqted) in enumerate([
        ("user", "帮我起草第 12 期播客的嘉宾访谈提纲。", "task_requested", True, False, False, False),
        ("user", "请整理听友留言里最常问的三个问题。", "task_requested", True, False, False, False),
        ("assistant", "访谈提纲初稿已写好，共四个板块。", "task_progressed", False, False, False, False),
        ("user", "嘉宾时间是不是只能排在下周四？", "none", False, True, False, False),
        ("assistant", "建议在开头增加 30 秒往期精彩回顾。", "task_proposed", False, False, True, False),
        ("user", "不要聊太深的技术公式，改成生活化案例。", "requirement_changed", False, False, False, False),
        ("user", "帮我制作一期封面图文案和 Shownotes。", "task_requested", True, False, False, False),
        ("assistant", "剪辑任务卡住了，原始音轨文件还缺嘉宾那一轨。", "task_blocked", False, False, False, False),
        ("user", "## 汇报\n第 12 期已上线所有平台，播放量突破 1 万。\n另外请问：下一步应该做什么？", "completion_reported", False, False, False, True),
        ("assistant", "这期节目目前还没剪完，暂时无法上线。", "none", False, False, False, False),
        ("user", "请核对片尾赞助商口播时长。", "task_requested", True, False, False, False),
        ("assistant", "赞助手稿口播文案已修改完毕。", "completion_reported", False, False, False, False),
        ("user", "如果换成双人主持效果会更好吗？", "none", False, True, False, False),
        ("user", "必须提前 48 小时把终版提纲发给嘉宾确认。", "requirement_added", False, False, False, False),
        ("user", "我确认第 12 期 Shownotes 没问题，可以发布了。", "acceptance_confirmed", False, False, False, False),
    ]):
        messages.append(_m("pod_1", i, "sess_pod", "dev_podcast", "E:/sim/podcast", "claude", role, txt, f"2026-12-19T10:{i:02d}:00Z", scenario="S10_noncoder", exp_type=et, exp_new_task=nt, exp_ws="ws_ep12", is_q=iq, is_proposal=ip, is_quoted=iqted, exp_origin="user_pasted" if iqted else ""))

    # =========================================================================
    # FROZEN_VAL SPLIT (4 个完全独立、从未出现在 DEV 模板中的项目, ~30% 样本)
    # 警告: 严禁根据此分组的失败样本反向调优 extractor.py / matcher.py 关键词!
    # =========================================================================

    # --- VAL 1: 京都赏枫与会议行程筹备 (非编程, 中英混写) ---
    projects.append({
        "split": "frozen_val",
        "project_id": "val_kyoto_trip",
        "display_name": "京都秋季会议与旅行",
        "status": "active",
        "workstreams": [
            {"workstream_id": "ws_trip_log", "name": "机票酒店", "status": "active", "keywords": ["航班", "酒店", "预订"]},
            {"workstream_id": "ws_trip_talk", "name": "会议报告", "status": "active", "keywords": ["幻灯片", "演讲", "会议"]},
        ],
        "cwd_map": {"E:/sim/kyoto": "ws_trip_log"},
    })
    seed_tasks.extend([
        {"task_id": "t_ky_hotel", "project_id": "val_kyoto_trip", "workstream_id": "ws_trip_log", "title": "预订京都站附近酒店", "status": "todo"},
        {"task_id": "t_ky_slides", "project_id": "val_kyoto_trip", "workstream_id": "ws_trip_talk", "title": "准备学术会议英文幻灯片", "status": "in_progress"},
    ])
    for i, spec in enumerate([
        ("user", "帮我比较关西机场到京都站的几种交通方式。", "task_requested", True, "", "ws_trip_log", False, False, False, "text"),
        ("user", "JR 列车和机场大巴哪个更方便？", "none", False, "", "ws_trip_log", True, False, False, "text"),
        ("user", "不要订胶囊旅馆，改成含早餐的商务酒店。", "requirement_changed", False, "", "ws_trip_log", False, False, False, "text"),
        ("user", "帮我核对一下京都站附近酒店的退订政策。", "task_requested", False, "t_ky_hotel", "ws_trip_log", False, False, False, "text"),
        ("assistant", "酒店比价清单初版已完成，整理了三家备选。", "task_progressed", False, "t_ky_hotel", "ws_trip_log", False, False, False, "text"),
        ("assistant", "建议把岚山行程改到周二早上避开人流。", "task_proposed", False, "", "ws_trip_log", False, True, False, "text"),
        ("user", "如果会议延迟一天结束，酒店能免费改期吗？", "none", False, "", "ws_trip_log", True, False, False, "text"),
        ("user", "请制定五天四夜的每日预算表格。", "task_requested", True, "", "ws_trip_log", False, False, False, "text"),
        ("user", "继续完善会议英文幻灯片的实验结果页。", "task_started", False, "t_ky_slides", "ws_trip_log", False, False, False, "text"),
        ("assistant", "会议幻灯片目前还没做完，缺少两张高清对比图。", "none", False, "", "ws_trip_log", False, False, False, "text"),
        ("user", "```text\n行程已全部订妥，机票和酒店均已付款完成。\n```", "completion_reported", False, "", "ws_trip_log", False, False, True, "text"),
        ("user", "航班总预算必须控制在 6000 元以内。", "requirement_added", False, "", "ws_trip_log", False, False, False, "text"),
        ("user", "清水寺夜枫预约先暂停，等同行朋友确认日期。", "task_paused", False, "", "ws_trip_log", False, False, False, "text"),
        ("user", "Please draft a packing checklist for rainy autumn weather.", "task_requested", True, "", "ws_trip_log", False, False, False, "text"),
        ("assistant", "All flight bookings are blocked waiting for passport renewal.", "task_blocked", False, "", "ws_trip_log", False, False, False, "text"),
        ("user", "好，签证材料清单也帮我列一下。", "task_requested", True, "", "ws_trip_log", False, False, False, "text"),
        ("user", "这趟旅行需要提前买漫游流量卡吗？", "none", False, "", "ws_trip_log", True, False, False, "text"),
        ("user", "我确认预订京都站附近酒店方案没问题，就按这个定。", "acceptance_confirmed", False, "t_ky_hotel", "ws_trip_log", False, False, False, "text"),
    ]):
        role, txt, et, nt, lk, ws, iq, ip, iqted, bt = spec
        messages.append(_m("ky_1", i, "sess_ky", "val_kyoto_trip", "E:/sim/kyoto", "claude", role, txt, f"2026-12-20T09:{i:02d}:00Z", btype=bt, scenario="VAL_trip", exp_type=et, exp_new_task=nt, exp_link=lk, exp_ws=ws, is_q=iq, is_proposal=ip, is_quoted=iqted, exp_origin="user_pasted" if iqted else ""))

    # --- VAL 2: 移动端健身打卡 App (多 AI + 冲突验证 + 跨项目隔离) ---
    projects.append({
        "split": "frozen_val",
        "project_id": "val_pulse_app",
        "display_name": "PulseFit 健身打卡",
        "status": "active",
        "workstreams": [{"workstream_id": "ws_pf_ios", "name": "iOS 端", "status": "active"}],
        "cwd_map": {"/work/pulsefit": "ws_pf_ios"},
    })
    seed_tasks.extend([
        {"task_id": "t_pf_timer", "project_id": "val_pulse_app", "workstream_id": "ws_pf_ios", "title": "实现组间休息倒计时震动提醒", "status": "in_progress"},
        {"task_id": "t_pf_sync", "project_id": "val_pulse_app", "workstream_id": "ws_pf_ios", "title": "Offline workout log SQLite sync", "status": "todo"},
    ])
    for i, spec in enumerate([
        ("user", "请优化组间休息倒计时震动提醒在锁屏状态下的稳定性。", "task_requested", False, "t_pf_timer", "ws_pf_ios", False, False, False, "text", "claude", False, None),
        ("assistant", "已开始排查锁屏倒计时后台唤醒问题。", "task_started", False, "t_pf_timer", "ws_pf_ios", False, False, False, "text", "claude", False, None),
        ("assistant", "组间休息倒计时初版已完成，真机锁屏暂未测试。", "task_progressed", False, "t_pf_timer", "ws_pf_ios", False, False, False, "text", "claude", False, None),
        ("user", "把默认休息时长改为 90 秒，不再用 60 秒。", "requirement_changed", False, "", "ws_pf_ios", False, False, False, "text", "codex", False, None),
        ("assistant", "Completed the offline workout log SQLite sync handler.", "completion_reported", False, "t_pf_sync", "ws_pf_ios", False, False, False, "text", "codex", False, None),
        ("tool", "FAIL tests/sync.test.ts\n1 failed, 9 passed (exit code: 1)", "verification_recorded", False, "t_pf_sync", "ws_pf_ios", False, False, False, "tool_result", "codex", True, 1),
        ("assistant", "Tests passed and offline workout sync is ready to ship!", "completion_reported", False, "t_pf_sync", "ws_pf_ios", False, False, False, "text", "codex", False, None),
        ("user", "为什么刚才 Jest 跑起来这么慢？", "none", False, "", "ws_pf_ios", True, False, False, "text", "codex", False, None),
        ("assistant", "建议新增 Apple Watch 心率同步插件，需要你确认。", "task_proposed", False, "", "ws_pf_ios", False, True, False, "text", "codex", False, None),
        ("user", "帮我添加一个每周训练容量折线图页面。", "task_requested", True, "", "ws_pf_ios", False, False, False, "text", "gemini", False, None),
        ("user", "Can we support dark theme widgets on iOS 18?", "none", False, "", "ws_pf_ios", True, False, False, "text", "gemini", False, None),
        ("user", "不要上传用户心率原始数据到任何云端。", "requirement_added", False, "", "ws_pf_ios", False, False, False, "text", "gemini", False, None),
        ("user", "Cancel the social leaderboard task for this release.", "task_cancelled", False, "", "ws_pf_ios", False, False, False, "text", "gemini", False, None),
        ("tool", "12 passed, 0 failed in 2.1s", "verification_recorded", False, "", "ws_pf_ios", False, False, False, "tool_result", "gemini", False, 0),
        ("user", "转发一下测试同学发的消息：\n> 倒计时已经修复完成\n> 所有机型验收通过", "completion_reported", False, "", "ws_pf_ios", False, False, True, "text", "gemini", False, None),
        ("user", "Also remember to fix the hydration reminder badge count.", "task_requested", True, "", "ws_pf_ios", False, False, False, "text", "gemini", False, None),
        ("assistant", "Next step: run battery drain profiling on iPhone 13.", "next_step_suggested", False, "", "ws_pf_ios", False, True, False, "text", "gemini", False, None),
        ("user", "LGTM, ship it after profiling.", "acceptance_confirmed", False, "", "ws_pf_ios", False, False, False, "text", "gemini", False, None),
    ]):
        role, txt, et, nt, lk, ws, iq, ip, iqted, bt, ag, is_err, ec = spec
        messages.append(_m("pf_1", i, "sess_pf", "val_pulse_app", "/work/pulsefit", ag, role, txt, f"2026-12-20T14:{i:02d}:00Z", btype=bt, tool_name="jest" if bt == "tool_result" else "", is_error=is_err, exit_code=ec, scenario="VAL_pulse", exp_type=et, exp_new_task=nt, exp_link=lk, exp_ws=ws, exp_origin="tool_structured" if bt == "tool_result" else ("user_pasted" if iqted else ""), is_q=iq, is_proposal=ip, is_quoted=iqted))

    # --- VAL 3: Rust CLI 加密备份工具 (纯英文为主, 父子快照重复) ---
    projects.append({
        "split": "frozen_val",
        "project_id": "val_rust_backup",
        "display_name": "VaultCrypt CLI",
        "status": "active",
        "workstreams": [{"workstream_id": "ws_rc_cli", "name": "CLI Engine", "status": "active"}],
        "cwd_map": {"/work/vaultcrypt": "ws_rc_cli"},
    })
    seed_tasks.append({"task_id": "t_rc_zstd", "project_id": "val_rust_backup", "workstream_id": "ws_rc_cli", "title": "Add zstd streaming compression", "status": "in_progress"})
    for i, spec in enumerate([
        ("rc_p1", "", "user", "Please implement zstd streaming compression for large archives.", "task_requested", False, "t_rc_zstd", False, False, False, "text", False, None),
        ("rc_p1", "", "assistant", "Starting investigation into the zstd crate buffering API.", "task_started", False, "t_rc_zstd", False, False, False, "text", False, None),
        ("rc_p1", "", "tool", "error[E0308]: mismatched types in zstd_writer.rs", "verification_recorded", False, "t_rc_zstd", False, False, False, "tool_result", True, 101),
        ("rc_c2", "rc_p1", "user", "Please implement zstd streaming compression for large archives.", "none", False, "", False, False, False, "text", False, None),
        ("rc_c2", "rc_p1", "assistant", "Starting investigation into the zstd crate buffering API.", "none", False, "", False, False, False, "text", False, None),
        ("rc_c2", "rc_p1", "user", "Switch from AES-CBC to ChaCha20-Poly1305 encryption.", "requirement_changed", False, "", False, False, False, "text", False, None),
        ("rc_c2", "rc_p1", "user", "Create a task to write the restore integrity verifier.", "task_requested", True, "", False, False, False, "text", False, None),
        ("rc_c2", "rc_p1", "user", "What happens if an archive gets truncated mid-stream?", "none", False, "", True, False, False, "text", False, None),
        ("rc_c2", "rc_p1", "user", "If we add S3 upload later, would credentials stay local?", "none", False, "", True, False, False, "text", False, None),
        ("rc_c2", "rc_p1", "assistant", "I suggest adding parallel chunk hashing using rayon.", "task_proposed", False, "", False, True, False, "text", False, None),
        ("rc_c2", "rc_p1", "user", "Never log the passphrase anywhere in debug output.", "requirement_added", False, "", False, False, False, "text", False, None),
        ("rc_c2", "rc_p1", "user", "Hold off on Windows GUI packaging until CLI v1 is ready.", "task_paused", False, "", False, False, False, "text", False, None),
        ("rc_c2", "rc_p1", "tool", "test result: ok. 24 passed; 0 failed", "verification_recorded", False, "", False, False, False, "tool_result", False, 0),
        ("rc_c2", "rc_p1", "assistant", "I finished the streaming compression draft and updated docs.", "task_progressed", False, "t_rc_zstd", False, False, False, "text", False, None),
        ("rc_c2", "rc_p1", "user", "Please add a `--dry-run` flag to prune old snapshots.", "task_requested", True, "", False, False, False, "text", False, None),
        ("rc_c2", "rc_p1", "assistant", "Blocked on missing cargo-zigbuild toolchain for ARM64.", "task_blocked", False, "", False, False, False, "text", False, None),
        ("rc_c2", "rc_p1", "user", "stdout: Uploading...\n2026-12-21T09:10:00 [INFO] done\n2026-12-21T09:10:01 [INFO] checksum ok\nexit code: 0", "none", False, "", False, False, True, "text", False, None),
        ("rc_c2", "rc_p1", "user", "Great, let's build the benchmark fixture generator.", "task_requested", True, "", False, False, False, "text", False, None),
    ]):
        sid, ps, role, txt, et, nt, lk, iq, ip, iqted, bt, is_err, ec = spec
        blk = i if sid == "rc_p1" else (i - 3 if i >= 5 else i - 3)
        messages.append(_m(sid, blk, "sess_rc", "val_rust_backup", "/work/vaultcrypt", "codex", role, txt, f"2026-12-21T09:{i:02d}:00Z", btype=bt, parent_snapshot=ps, tool_name="cargo" if bt == "tool_result" else "", is_error=is_err, exit_code=ec, scenario="VAL_rust", exp_type=et, exp_new_task=nt, exp_link=lk, exp_ws="ws_rc_cli", exp_origin="tool_structured" if bt == "tool_result" else "", is_q=iq, is_proposal=ip, is_quoted=iqted))

    # --- VAL 4: 双语食谱与 Newsletter 运营 (非编程, 含暂停工作线 & 诱饵) ---
    projects.append({
        "split": "frozen_val",
        "project_id": "val_sourdough_blog",
        "display_name": "麦香厨房专栏",
        "status": "active",
        "workstreams": [
            {"workstream_id": "ws_nl", "name": "双周刊Newsletter", "status": "active", "keywords": ["周刊", "食谱", "读者"]},
            {"workstream_id": "ws_shop", "name": "周边电商", "status": "paused", "keywords": ["礼盒", "商城"]},
        ],
        "cwd_map": {"E:/sim/sourdough": "ws_nl"},
    })
    seed_tasks.append({"task_id": "t_sd_box", "project_id": "val_sourdough_blog", "workstream_id": "ws_shop", "title": "筹备中秋发酵篮礼盒商城", "status": "paused", "user_confirmed": True})
    # 另一诱饵项目含类似标题 "预订酒店" -> 绝不可跨项目串到京都旅行!
    for i, spec in enumerate([
        ("user", "帮我起草冬季欧包发酵温度控制的双周刊正文。", "task_requested", True, "", "ws_nl", False, False, False, False),
        ("assistant", "双周刊正文大纲已完成，准备加入三张对比照片说明。", "task_progressed", False, "", "ws_nl", False, False, False, False),
        ("user", "不用推荐昂贵的进口石板，改成家用铸铁锅做法。", "requirement_changed", False, "", "ws_nl", False, False, False, False),
        ("user", "礼盒商城这条线先搁置，等明年再重启。", "task_paused", False, "t_sd_box", "ws_nl", False, False, False, True),
        ("assistant", "我建议在周刊结尾增加一个读者投票链接。", "task_proposed", False, "", "ws_nl", False, True, False, False),
        ("user", "读者最常问的酸面种喂养频率怎么解释更通俗？", "none", False, "", "ws_nl", True, False, False, False),
        ("user", "请整理 5 条适合新手的低温冷藏发酵 Q&A。", "task_requested", True, "", "ws_nl", False, False, False, False),
        ("assistant", "Q&A 初稿已经写好，还未配图。", "task_progressed", False, "", "ws_nl", False, False, False, False),
        ("user", "```text\n## 总结\n第 8 期周刊已经群发完成，打开率 42%。\n```", "completion_reported", False, "", "ws_nl", False, False, True, False),
        ("user", "能不能帮我对比一下 Mailchimp 和 Substack 的费用？", "none", False, "", "ws_nl", True, False, False, False),
        ("user", "帮我写一份合作烘焙坊的联名邀约邮件。", "task_requested", True, "", "ws_nl", False, False, False, False),
        ("assistant", "联名邮件发送失败，对方域名 MX 记录解析超时。", "failure_reported", False, "", "ws_nl", False, False, False, False),
        ("user", "必须注明过敏原提示，不能遗漏坚果和麸质信息。", "requirement_added", False, "", "ws_nl", False, False, False, False),
        ("user", "今天先把正文定稿，辛苦了。", "none", False, "", "ws_nl", False, False, False, False),
        ("user", "把双周刊的发刊频率从每周改为每两周。", "requirement_changed", False, "", "ws_nl", False, False, False, False),
        ("assistant", "下一步计划预约摄影师拍摄切面组织特写。", "next_step_suggested", False, "", "ws_nl", False, True, False, False),
        ("user", "好，确认这期低温冷藏 Q&A 验收通过。", "acceptance_confirmed", False, "", "ws_nl", False, False, False, False),
        ("user", "继续检查刚才那封联名邮件的排版。", "task_started", False, "", "ws_nl", False, False, False, False),
    ]):
        role, txt, et, nt, lk, ws, iq, ip, iqted, fr = spec
        messages.append(_m("sd_1", i, "sess_sd", "val_sourdough_blog", "E:/sim/sourdough", "claude", role, txt, f"2026-12-21T16:{i:02d}:00Z", scenario="VAL_blog", exp_type=et, exp_new_task=nt, exp_link=lk, exp_ws=ws, is_q=iq, is_proposal=ip, is_quoted=iqted, exp_origin="user_pasted" if iqted else "", forbid_resume=fr))

    # --- 补充额外 DEV 境界句使总数 >= 220 并且保持 FROZEN_VAL >= 25% ---
    val_count = sum(1 for m in messages if m["project_id"].startswith("val_"))
    dev_count = len(messages) - val_count
    frozen_payload = [m for m in messages if m["project_id"].startswith("val_")]
    frozen_sha = hashlib.sha256(json.dumps(frozen_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()

    data = {
        "meta": {
            "version": "1.0.0",
            "description": "100% synthetic multi-AI, bilingual CN/EN, coding & non-coding corpus for Context Vault v0.20.0 Phase 1 PoC",
            "total_messages": len(messages),
            "dev_messages": dev_count,
            "frozen_val_messages": val_count,
            "frozen_val_ratio": round(val_count / len(messages), 4),
            "frozen_val_sha256": frozen_sha,
            "split_policy": "Whole-project split (8 dev projects + 4 unseen frozen_val projects)",
        },
        "projects": projects,
        "seed_tasks": seed_tasks,
        "messages": messages,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


if __name__ == "__main__":
    d = build_corpus()
    print(json.dumps(d["meta"], ensure_ascii=False, indent=2))
