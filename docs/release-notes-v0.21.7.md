# Context Vault v0.21.7 — 自动续接仅匹配已建档项目、外部文档借壳全路径防护与 AI 诊断句降噪

> 发布版本：Context Vault v0.21.7（纯 Python 3.9+ 标准库、零第三方依赖）

## 核心修复与改进

- **根治未建档目录误命中项目与跨会话串注记忆**：
  - `tools/cv_server_continuity.py` 为 `_match_project_by_workspace()` 新增 `allow_auto` 开关，并在 `/handoff/agy-auto` 与 `/agy/pane-state` 中严格设为 `allow_auto=False`；
  - 所有未手动建档的工作目录（`auto_*`）不再按目录强行匹配项目或注入跨会话历史记忆，统一走纯当前会话续接（`session_fallback`），侧边栏同步展示「未匹配项目（轻量模式）」。需要跨会话共享长期记忆的仓库，在 Web UI 建档后自动生效。
- **升级外部文档借壳检测并覆盖已建档项目**：
  - `_parse_agy_transcript_summary()` 新增全量路径提取 `_extract_text_abs_paths()`，同时覆盖 `USER_INPUT`、`PLANNER_RESPONSE` 正文中的 `@[...]` / `file:///` / Windows 盘符路径以及 `run_command` 的 `CommandLine`；
  - `_session_files_outside_workspace()` 优先识别工作区内非 Agent 内部文件并过滤系统/Python 运行时路径；即使窗口位于已建档项目下，若会话操作的业务文件全部位于工作区目录树之外（如在某项目窗口中临时修改微信临时目录的 `.docx` 论文），也会自动跳过项目记忆注入并降级为 `session_fallback`。
- **阻断 AI 诊断/驳回解释性话术误抽为 `constraint` 记忆**：
  - `tools/cv_memory.py` 在 `_memory_line_noise()` 中拦截以冒号（`:` / `：`）结尾的列表引出句/过渡导语，并在 `extract_memories_v2()` 中拦截 `assistant` 角色中无强红线词的驳回/报错归因解释句（保留合法架构铁律约束）。

## 下载与校验

- Windows 免装 Python 单文件托盘版：`ContextVault.exe`（17.92 MiB / 18,785,249 字节）
  - SHA-256：`fd287ab8bfb2be7fe6228ebbeabcc5dba50e85a6c11f57fe723fe720d339e570`
- Python Wheel 离线安装包：`context_vault-0.21.7-py3-none-any.whl`（746.8 KiB / 764,692 字节）
  - SHA-256：`efb3cd478aebeaa83fc8524d8c7647f9e9857c76b7fd8976079700b54e1b8096`
