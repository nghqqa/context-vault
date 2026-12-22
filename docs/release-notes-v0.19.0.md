# Context Vault v0.19.0 Release Notes (Local RC)

> 主题：「欢迎回来，你上次做到这里。」  
> 核心主张：「AI 可以换，进度不用重来。」

## 新增能力

- **统一项目中心（Project Hub）**：稳定 `project_id`、多目录/多 Git Worktree 关联、非 Git 目录支持、目录重定位、已确认别名、父项目下分工作线、合并影响预览与可撤销关联历史；本地只读 Git 识别禁用 hooks/fsmonitor 与联网并剥离远端 URL 凭据。
- **继续工作首页（Continue Work）**：控制台默认打开「继续工作」分区（快捷键 `1`，原 4 个分区顺移为 `2–5`），集中呈现最近项目、正在进行、当前阻塞、等待处理、最近完成（区分已验证/待验收）、已暂停工作线、上次对话（未回复不借用上一轮回答）、重要决定与待确认候选。
- **跨 AI 共享待办**：支持 `todo / in_progress / blocked / paused / done / cancelled`、幂等键去重、`revision` 乐观并发锁、状态事件历史、重新打开、从原始证据创建待办，以及用户确认任务防 AI 静默覆盖保护。
- **用户需求与执行追踪**：严格分离 `requirement` / `proposal` / `execution_report` / `verification` / `acceptance` 五类核心信息（及 `decision` / `blocker` / `failure` / `next_step`），区分引用粘贴文本与用户新要求，支持需求替代链、用户确认/驳回/回退与操作审计。
- **项目级可信交接包（「交给另一个 AI 继续」）**：支持完整项目、指定工作线、指定任务与严格勾选模式（不混入未勾选私有内容），默认开启正则脱敏，明确标注未验证汇报与来源引用，可编辑预览并导出 Markdown / JSON。
- **MCP & CLI 扩展**：MCP 新增 5 个工具（总计 14 个，兼容原 9 个）及本地默认只读权限策略（`mcp_write_mode=disabled`，可显式开启 `tasks_only` 并限制项目范围）；CLI 新增 `cv project`、`cv task`、`cv mcp-policy` 并增强 `cv resume` 与 `cv handoff --project-id`。

## 数据可靠性与兼容

- 持久化表位于 `vault.db`，与可重建 `search_index.db` 严格分离；不改写历史不可变快照；支持幂等迁移与未来 schema 版本写入保护（`SchemaVersionTooNewError`）。
- 完整保持 Python 3.9+ 标准库零第三方运行依赖与离线可用。
- 本阶段仅为本地发布候选，未推送、未合并至 `main`、未创建正式 Tag / Release，亦未修改 `docs/site/`。
