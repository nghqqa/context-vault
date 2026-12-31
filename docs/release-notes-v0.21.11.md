# Context Vault v0.21.11 — 全仓深度安全、并发、存储、前端与插件缺陷治理

> 发布版本：Context Vault v0.21.11（纯 Python 3.9+ 标准库、零第三方依赖 · 715 项自动化测试全通过）

## 核心修复与加固

- **核心存储、索引、检索、同步与 Autotrack（19 文件）**：
  - `tools/cv_index.py` 补全多线程 `RLock`（`_store_lock`）保护，二进制数组升级 `CVA2` 长度前缀格式（向下兼容旧 `b"|S|"`），只读 SQLite URI 改用 `as_uri()`；
  - `tools/cv_antigravity_pb.py` 原生导出工具块字段对齐全库契约 `"arguments"` / `"content"`，并为 `_antigravity_resolve_project_id` 加线程锁防止并发重复建项目；
  - `tools/cv_autotrack.py` 修复 `clear_derived_data(keep_confirmed=True)` 保留已确认任务汇报、统一时区基准修复退避与回溯偏移、修复 MCP `block_idx` / `mcp:*` 纠偏前缀与撤销状态恢复；
  - `tools/cv_evidence.py`、`cv_governance.py`、`cv_tasks.py`、`cv_progress.py` 补全 `materialize` 的 `env`（恢复 `session_budget` 与时间回退），兼容 `govern(VaultIndex)`，先规范化再做 Agent 权限守卫与进度枚举校验；
  - `tools/cv_memory.py`、`cv_sync.py`、`repair_dsh.py`、`cv_dsh.py`、`cv_dsh_import.py`、`cv_project_hub.py`、`cv_handoff_project.py`、`cv_projects.py`、`cv_antigravity.py`、`cv_codex.py`、`cv_export.py`、`cv_evidence_service.py` 修复 `NULL` 项目覆盖、跨斜杠 `cwd` 切分、按行提取、重复注册保护、新版 DSH schema 与 `migrations.jsonl` 哈希同步、`merge_projects` 迁移 5 张 Autotrack 表、解耦 `include_archived`、protobuf `(1, 2)` 工作区字段、解除 500 条记忆回查上限及全量连接关闭/URI 编码。
- **HTTP 服务、Ops、MCP、账本、迁移与 CLI（17 文件）**：
  - `tools/cv_server_continuity.py`、`cv_server_assets.py`、`cv_semantic.py` 拦截 `/handoff/agy-auto` 路径穿越与任意文件读取；`/semantic/config` 增加 SSRF/`file://` 校验与 `_write_lock`；`/recent` 统一 `match_agent_scope` 修复 `claude` 筛选；统一 `embeddings.cache` 字段；
  - `tools/cv_ops.py`、`mcp_server.py`、`cv_server.py` 初始化 `verify_backup_api` 的 `continuity_info`、MCP/HTTP 全面清洗孤立 UTF-16 代理字符、`prune` 按 `fork_of` 分组、Windows 更新脚本加 `@chcp 65001 >nul`，修复 `probe_once` 句柄泄漏、`/dashboard` `NULL` 崩溃与 `do_POST` 断连捕获；
  - `tools/cv_mcp.py`、`cv_server_ops.py`、`cv_server_migrate.py`、`cv_ledger.py`、`cv_ledger_collect.py`、`cv_ledger_cli.py`、`cv_migrate_core.py`、`cv_migrate_batch.py`、`cv_migrate_brief.py`、`cv_skills_audit.py`、`cv_cli_continuity.py` 为 `claude mcp` 加超时防死锁、`_REMOTE_Q` 按 vault+token 隔离加锁、`usage_events` upsert 补全 `account`/`project`、ZCode 备份升级 SQLite Online Backup、修复 `_num()` 浮点解析、`window="all"` 导出、`/probe_events` limit 钳制、Skills 审计时区与空库容错、CLI `--redact` 与简报计数。
- **Web 控制台前端与官网（14 文件）**：
  - `tools/ui/console_core.js`、`console_skills_vault.js`、`console_skills.js`、`console_overview.js`、`console_snapshots.js`、`console_reader.js` 为 `esc()` 补全 `'` 转义并新增 `escJs()`，动态交互统一改用 `data-*`/`this.dataset.*`，彻底消除 Skill 与快照存储型 XSS；
  - `tools/ui/console.html`、`console_ops.js`、`console_continue.js`、`console_continue_hub.js`、`console_autotrack.js` 修复 `Claude Code` 来源筛选、普通搜索透传 `agent`、LLM 精炼响应契约、非首页切换项目刷新工作线、全子视图 `seqGuard()` 与分页失败回滚；
  - `docs/site/` 修复失效 `fallbackShot` 致白屏、更新日志计数与全量筛选矛盾、历史版本下载错链及 `.shot-chip[aria-pressed="true"]` 选中态，并刷新带哈希静态资源指纹。
- **桌面托盘、构建发布脚本与 AML（14 文件）**：
  - `desktop/tray_app.py`、`tray_ui.py`、`build.py`、`release.py`、`sync_site.py` 实现托盘跨线程 `WM_CLOSE` 优雅退出、锁保护活跃任务计数、`stop_all()` 等待写任务、`run_check` 透传 `strict_port`、自启忽略大小写且不误删他处安装；`sync_site` 原子 `.gz` 替换 + gzip 核验；`release` 构建前校验 `main` 分支与干净工作区；
  - `tools/aml_protocol.py`、`aml_adapter.py`、`aml_profile.py`、`antigravity_batch.py` 及 `scripts/` 拒绝负 chunk size 与截断体、409 冲突先占位+回滚、`TenantRouter.borrow()` 引用计数防淘汰竞态、`evidence`/`message` 接入 `DenseProvider` RRF 重排、批量迁移 `SAVEPOINT`、拦截 `deploy_media` 与 `preview_site` 路径穿越并修复 `Range: bytes=-N`。
- **Antigravity 插件 `context-vault-agy` 安全与稳定性加固（12 文件）**：
  - `plugins/context-vault-agy/src/` 移除不受信任的 `CWD/vault/serve.json` 并强制回环 URL 校验，补齐无 Token 时的 CSRF（`Origin`/`Referer` + `application/json`）防线；全插件 `127.0.0.1` 请求改用 `ProxyHandler({})` 彻底绕过 Windows 系统代理；修复孤立代理项序列化、手动交接重放旧指令、`data:` 附件护栏、`step_index` 去重与 `prompt_tokens` 双重计数、`inf`/`1e309` 崩溃及侧边栏表单/状态同步。

## 下载与校验

- Windows 免装 Python 单文件托盘版：`ContextVault.exe`（18.43 MiB / 19,324,289 字节）
  - SHA-256：`33f2517d1c4f61b834e1025dd00975a02d29d2f82b58fc3913ab68dfaf4af707`
- Python Wheel 离线安装包：`context_vault-0.21.11-py3-none-any.whl`（764.8 KiB / 783,144 字节）
  - SHA-256：`0d66edd336618daccf6ef57a9039127cdc955e62f1d2768f7a8832a74dd71dcc`
