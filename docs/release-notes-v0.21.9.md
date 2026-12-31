# Context Vault v0.21.9 — 冻结版 Zstd 原生提速、非阻塞裁剪、磁盘瘦身维护与历史数据回填清理

> 发布版本：Context Vault v0.21.9（纯 Python 3.9+ 标准库、零第三方依赖）

## 核心优化与修复

- **冻结版 EXE 补齐 `zstd.dll` & `/ops/dsh-health` 无锁极速化**：
  - `desktop/build.py` 的原生 DLL 列表补齐 `zstd.dll` 与 `libzstd.dll`，修复冻结版 `ContextVault.exe` 中 `zstandard.backend_c` 动态链接失败静默回退 `node` 子进程导致 `/ops/dsh-health` 耗时达 36 秒的问题；
  - `tools/cv_server_ops.py` 移除纯只读接口 `_get_dsh_health` 不必要的 `_write_lock` 写锁占用，同时为 `_post_ops_prune` 拆分前置备份锁粒度，仅在 SQLite 在线快照阶段短时持写锁；
  - `tools/cv_dsh_import.py` 的 `audit_imports()` 改用字节级预过滤，仅反序列化 `session/title` 与末条非空事件，跳过大型工具输出全量 JSON 解析。
- **轻量磁盘瘦身治理 & 备份留存默认优化**：
  - 新增 `cleanup_vault_storage_api()`、CLI `cv cleanup` 与 `POST /ops/cleanup`（默认 `dry-run`），支持按龄安全清理过期 `outbox/` 预演文件、白名单辅助迁移备份目录（`skills-sync-*` / `codex-*` / `dsh-import-*`）以及按需裁剪超额旧全量备份 zip（强制保留 ≥1 份）；
  - 托盘自动备份、CLI 与 Web 控制台的默认备份保留份数由 `10` 调优为 `5`，防止单份 1–2 GB 全量备份长期堆积；
  - `tools/cv_core.py` 的 `vault_dir()` 在当前目录与仓库同级均无 `vault.db` 时回退读取 `~/.context-vault/config.json`，与桌面托盘保持一致，避免 CLI 从任意目录误建空库。
- **Antigravity 历史用量回填 & 记忆库存量噪音清洗（集成入 `cv repair`）**：
  - `tools/cv_sync.py` 新增幂等的 `backfill_antigravity_usage()`，仅在索引层为历史 `tokens_in=0` 的 Antigravity 最新叶子快照无损回填 `transcript.jsonl` 精确 token 用量，不改写不可变快照文件；
  - `tools/cv_memory.py` 在 `_memory_line_noise()` 中拦截 Markdown 表格行碎片，并新增 `cleanup_legacy_memories()` 归整浮点漂移 `confidence`、规范化旧 `file:///` 链接、将非置顶旧噪音软淘汰为 `status='pruned'`（`recompute_supersession*` 永不复活 `pruned` 行）；
  - `desktop/sync_site.py` 线上校验规则同步兼容服务端站长验证 `<meta>` 注入标签。

## 下载与校验

- Windows 免装 Python 单文件托盘版：`ContextVault.exe`（18.41 MiB / 19,305,992 字节）
  - SHA-256：`231342295bce12972de48d5818873f2d1b18a7a900a226f633f9671439a592a1`
- Python Wheel 离线安装包：`context_vault-0.21.9-py3-none-any.whl`（753.9 KiB / 771,966 字节）
  - SHA-256：`64958cd7aa18155dd7c13c6c11c49104925c19adcb991e2b9f58ea0af26caeec`
