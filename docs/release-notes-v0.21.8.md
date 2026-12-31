# Context Vault v0.21.8 — DSH 健康检查兼容、流式备份与非阻塞写锁、续接标题去污与侧边栏一键建档

> 发布版本：Context Vault v0.21.8（纯 Python 3.9+ 标准库、零第三方依赖）

## 核心修复与改进

- **修复 DeepSeek Harness 健康检查 `KeyError: 'path'`（HTTP 500）**：
  - `tools/cv_dsh.py` 新增 `workspace_dir_path()`，同时兼容旧版 `workspaces[].path` 与新版 `defaultEnvironmentId -> tables.environments[env_id].resources[].path`；`tools/cv_dsh_import.py` 的 `audit_imports()` 与 `attach_workspace()` 同步升级，彻底消除新版 DSH 下的 `/ops/dsh-health` 500 崩溃。
- **备份下载流式化 + 写锁拆分解耦**：
  - `tools/cv_server_ops.py` 的 `GET /ops/backup/download` 改用 256 KB 分块流式传输，彻底消除 2GB+ 大备份全量读入内存导致的 OOM 风险；
  - `tools/cv_ops.py` 的 `backup_vault_api()` 拆分 `snapshot_lock` 粒度，仅在 SQLite 在线快照阶段（`<1s`）持锁，后续数分钟 zip 压缩不再阻塞写接口与自动续接；`tools/cv_server.py` 与 `desktop/tray_app.py` 共享同一把写锁，并为 `toast()` 补充异常防护。
- **修复 Antigravity 续接标题污染、用量归零、轻同步断链与记忆数 100 截断**：
  - `tools/cv_export.py` 的 `_derive_summary_title()` 剥离 Context Vault 自动续接交接包外壳还原真实用户请求，`tools/cv_projects.py` 自动清洗回填旧库已被污染的 `summary_title`；
  - `tools/cv_antigravity_pb.py` 与 `tools/cv_server_continuity.py` 同步汇总同会话 `transcript.jsonl` 精确 token 用量写入快照统计，修复 `owned.by_agent` 中 Antigravity `tokens_in` 恒为 0；轻同步正确链接 `parent_snapshot` 并触发热索引重建；
  - `_count_active_memories()` 改为直查 `memory_items` 单列精确计数，解除原先 `limit=100` 截断。
- **保留防误命中底线 + 侧边栏「一键建档」闭环 & 插件超时预算对齐**：
  - `GET /agy/pane-state` 在未命中显式项目时仍返回 `project: null`，但同步提供 `auto_candidate`（目录历史会话数与记忆数）；侧边栏新增 `POST /api/project/register` 与「一键建档当前目录以启用记忆注入」按钮；
  - `plugins/context-vault-agy/src/sidecar_server.py` 将 `execute_handoff()` 串行最坏超时收紧至 26s（低于 `hook_pre.py` 的 28s 超时），避免 Fail-Open 产生幽灵新对话；`hook_post.py` 补全 `account_key` 传递；
  - `tools/cv_memory.py` 清理行内 `file:///` 链接并拦截 AI 改动汇报误抽为 `constraint`，同时用 `ROUND(..., 2)` 消除 `confidence` 浮点尾差。

## 下载与校验

- Windows 免装 Python 单文件托盘版：`ContextVault.exe`（17.92 MiB / 18,789,740 字节）
  - SHA-256：`1bbb1e23af46b70f1e6a724d3ece8b8f5af76e7712323fdff160958bc77b7ba2`
- Python Wheel 离线安装包：`context_vault-0.21.8-py3-none-any.whl`（750.2 KiB / 768,229 字节）
  - SHA-256：`a7bcf1c0241e9dbedba36972e52431286d919cfcc578262aea441f86554b404e`
