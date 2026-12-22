# Context Vault v0.19.0 — Continue Work

> **欢迎回来，你上次做到这里。**（Welcome back — pick up where you left off.）  
> **AI 可以换，进度不用重来。**（Switch AI. Keep your progress.）

v0.19.0 把 Context Vault 从「保存和查找历史 AI 对话」正式推进到「每天打开就能接着上次继续工作」：无需配置 API Key、无需购买大模型服务、默认完全本地运行。

## 核心更新

1. **从上次停下的地方继续（Continue Work 首页）**：控制台默认打开「继续工作」首页（快捷键 `1`，原有「概览 / 快照资产 / 迁移 / 设置与运维」顺移为 `2–5`），集中展示最近项目、正在进行、当前阻塞、等待处理、待确认事项、最近完成、重要决定与上次对话；没有 AI 回复的新提问不会被错误匹配到上一轮回答，也不会虚构完成百分比或进度。
2. **把不同 AI 的工作集中到同一个项目（统一项目中心）**：为项目建立稳定 ID，支持手动绑定多个本地目录与 Git Worktree、非 Git 项目、目录重定位、已确认别名、父项目下多工作线、合并影响预览与可撤销关联历史；同名目录严格隔离，绝不因名称相似自动合并。
3. **跨 AI 共享待办与状态保护**：支持 `todo / in_progress / blocked / paused / done / cancelled`、幂等去重、`revision` 乐观并发锁、状态变化历史、重新打开与从证据创建待办；用户已确认的任务受保护，不会被 AI 静默覆盖。
4. **区分用户要求、AI 建议、执行汇报、验证与用户验收**：将 `requirement`、`proposal`、`execution_report`、`verification`、`acceptance` 独立建模，区分引用/粘贴文本与用户新要求，支持需求替代链、用户确认/驳回/回退与完整审计历史；AI 声称完成不会自动变成用户已验收。
5. **可检查、可编辑、可控范围的交接包（「交给另一个 AI 继续」）**：支持推荐交接、按工作线交接与自定义精确勾选（空选择绝不退化为全量导出，拒绝跨项目混入），Token 预算同步裁剪正文与结构化结果；默认开启规则脱敏，复制到剪贴板、Markdown 导出与 JSON 导出严格遵循同一份用户最终确认内容（中性文件名 `context-vault-handoff.md` / `.json`，不通过隐藏字段带回已删除项目名或内容）。**绝不自动向外部 AI 发送任何内容。**
6. **公共弹窗定位与交互修复**：修复全局确认弹窗定位偏差，短窗口与超长内容正常内部滚动，取消 / Esc 绝不触发写入，默认焦点停留在安全选项。
7. **MCP 与 CLI 扩展（14 个 MCP 工具）**：保留原 9 个工具完全兼容，新增 `vault_project_list`、`vault_resume`、`vault_task_list`、`vault_task_create`、`vault_task_update`，并扩展 `vault_handoff` 支持 `project_id` / `workstream` / `task_id` / `confirmed_only`。**新增 MCP 任务写入默认关闭（`mcp_write_mode=disabled`）**，需用户显式开启并可限制可访问项目；Agent 永远不能伪造用户确认或用户验收。CLI 新增 `cv project`、`cv task`、`cv mcp-policy` 并完善 `cv resume` 与 `cv handoff --project-id`。

## 升级、备份与回退说明（v0.18.1 → v0.19.0）

- **无需手动迁移**：升级后首次只读浏览不会改写旧库；首次创建或维护项目、待办或追踪记录时，自动在 `vault.db` 增量创建连续工作表（`continuity_schema_version = 1`）。
- **原始证据不变**：不可变 `snapshots/` 历史快照文件不会被修改，可重建的 `search_index.db` 与用户维护数据严格分离——删除并重建派生索引后，项目关系、共享待办与用户确认完整保留。
- **建议先备份**：升级前建议先执行一次 `cv backup --keep 10`（或托盘右键「立即备份 Vault」）。新增持久化数据均已纳入 `cv backup` 与 `--verify` 校验。
- **回退限制（诚实说明）**：v0.18.1 及更早版本不识别 v0.19.0 新增的连续工作数据结构，也不支持管理共享待办与需求确认记录。如需从 v0.19.0 回退到旧版，请勿直接在已写入新数据的 `vault.db` 上降级覆盖，应恢复升级前的备份文件（单独保留新库副本以免丢失新增记录）。
- **零第三方依赖与安全边界**：继续保持 Python 3.9+ 纯标准库零第三方运行依赖；`cv serve` 仅绑 `127.0.0.1`。如启用规则脱敏，分享前仍请人工复核敏感信息。

## 下载与校验

- Windows 免 Python 单文件托盘版：`ContextVault.exe`
- Python Wheel（尚未发布到 PyPI，仅支持本地离线安装）：`context_vault-0.19.0-py3-none-any.whl`
- 校验清单：`SHA256SUMS.txt`（第一行 EXE，第二行 Wheel）

```powershell
Get-FileHash .\ContextVault.exe -Algorithm SHA256
Get-FileHash .\context_vault-0.19.0-py3-none-any.whl -Algorithm SHA256
Get-Content .\SHA256SUMS.txt
```

## English

Context Vault **v0.19.0 — Continue Work** (*Welcome back — pick up where you left off. Switch AI. Keep your progress.*) helps you resume ongoing work across AI assistants locally, with zero API keys and zero third-party runtime dependencies (Python 3.9+ stdlib).

- **Continue Work Home (`1`, existing tabs shift to `2–5`)**: Shows the active project, ongoing and blocked tasks, pending items, confirmations, key decisions, and the last exchange — never pairing an unanswered user prompt with an earlier AI reply, and never inventing percentages or progress.
- **Unified Project Hub**: Stable `project_id`, multi-directory / Git worktree binding, non-Git projects, directory relocation, confirmed aliases, workstreams, merge-impact preview, and undoable link history. Identical folder names stay strictly isolated.
- **Cross-AI Shared Tasks**: Supports `todo / in_progress / blocked / paused / done / cancelled`, idempotency keys, optimistic `revision` locking, event history, reopen, and user-confirmation protection against silent AI overwrites.
- **Requirements, Proposals, Reports, Verification & Acceptance**: Kept strictly distinct so an AI claim of "done" never turns into user acceptance; quoted/pasted content is guarded from being treated as new user authorization.
- **Trusted Project Handoff ("Hand off to another AI")**: Recommended, workstream-scoped, and custom precision selection modes with token-budget-synced trimming and default regex redaction. Clipboard copy, Markdown export, and JSON export strictly match the exact text you reviewed and confirmed (neutral filenames `context-vault-handoff.md` / `.json`; no hidden metadata bringing back deleted names or text). **Nothing is ever sent automatically to another AI.**
- **Dialog Positioning & Interaction Fix**: Shared confirmation dialogs (`#confirm-dlg`) now stay centered across desktop, short, and mobile viewports with internal scrolling and safe-cancel defaults.
- **MCP & CLI (14 MCP tools)**: Preserves all 9 existing tools and adds `vault_project_list`, `vault_resume`, `vault_task_list`, `vault_task_create`, `vault_task_update`, plus extended `vault_handoff` scoping (`project_id`, `workstream`, `task_id`, `confirmed_only`). **New MCP task writes are disabled by default (`mcp_write_mode=disabled`)** until explicitly enabled per vault/project; agents cannot forge user confirmations or acceptance.
- **Upgrade, Backup & Downgrade**: Additive schema in `vault.db` (`continuity_schema_version = 1`); immutable `snapshots/` are never modified and `search_index.db` stays strictly separate and rebuildable. Run `cv backup --keep 10` before upgrading. Older releases do not understand v0.19.0 continuity tables — restore your pre-upgrade backup instead of running v0.18.1 directly against a modified v0.19.0 database.
- **Downloads**: `ContextVault.exe`, local Wheel `context_vault-0.19.0-py3-none-any.whl` (`pip install --no-deps`), and `SHA256SUMS.txt`. Not published to PyPI yet.
