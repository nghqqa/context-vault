# Context Vault v0.20.0 — Automatic Work Tracking（自动工作追踪）RC1 草案

> 发布状态：RC1 候选版本（本地验收草案，尚未合并 `main`、未推送远端、未正式发布）

## 核心变化

- **自动工作追踪引擎（纯本地零第三方依赖）**：新增 `tools/cv_autotrack_schema.py`、`tools/cv_autotrack_extract.py`、`tools/cv_autotrack_match.py`、`tools/cv_autotrack.py`，完全离线运行，不要求配置 API Key，不上传聊天记录。
- **三种可理解追踪模式**：
  - `manual`（手动管理）：老用户升级默认模式，零自动分析，保持 v0.19.1 行为。
  - `assisted`（智能辅助，推荐）：后台低优先级增量分析新增快照，发现候选任务、工作进度、阻塞与冲突；正式待办变更与验收始终由用户确认。
  - `auto_organize`（自动整理，高级）：仅限用户显式开启，仅执行可完整撤销的低风险记录整理（追加来源证据、创建未确认候选待办），绝不自动验收或恢复已暂停范围。
- **完成、验证与验收严格分离**：修复 `cv_export.py` 中 Codex `tool_result` 的 `is_error=False` 硬编码问题；解析真实 `exit_code` 与结构化错误状态，缺失信息严格保留 `unknown`。AI 文本声明测试通过但工具实际失败时自动触发双向冲突预警。
- **跨会话任务关联与防串线**：引入中英双语规范概念簇、互斥领域硬阻断（阻止同会话切换话题时错误延续）、复合标识符拆分、歧义间隔降级与项目级隔离的用户纠偏记忆。
- **数据库 Schema v2 兼容迁移**：`CONTINUITY_SCHEMA_VERSION` 升级至 `2`（保留 `MIN_READER_VERSION=1`）；新增 6 张派生表，旧库迁移时将既有快照标记为 `skipped_legacy`，默认不回扫历史。
- **后台增量消费与安全范围**：接入 `cv_sync.py`、`desktop/tray_app.py` 与 `cv_server_ops.py`；保持 v0.19.1 异步启动与单实例保护。历史回溯在预估、入队、消费三阶段严格遵守 `manual`、`paused`、`enabled_projects`、`disabled_projects`，且回溯消费强制以 `assisted` 模式运行。
- **第 15 个 MCP 工具 `vault_work_report`**：继承 `cv_mcp_policy`（默认禁用写入，支持按项目授权与项目隔离幂等键）；无同项目真实结构化工具证据时强制降级为 `agent_report` + `unverified`，严禁伪造用户验收或重启暂停范围。
- **正式控制台升级**：新增自动工作时间线、首页低打扰待确认摘要、原始依据弹窗（居中模态框）、工作线与关联纠偏、冲突安全撤销及「设置与运维 → 自动工作追踪」。

## 安全与边界说明

- 原始会话快照只读不可变，派生候选与正式待办分离。
- 清除派生结果不会删除原始快照、项目、工作线、正式待办或已确认记录。
- 撤销操作校验 `tasks.revision` 与 `work_events.user_modified_at`，存在后续人工修改时返回冲突保护提示，绝不静默覆盖。
- 评测指标来自完全隔离的合成数据集，不代表真实用户生产环境准确率。
