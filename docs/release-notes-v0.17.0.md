# Context Vault v0.17.0

这次更新将 Skill 工作台从「点对点一次性迁移」升级为「Vault 中央 Skill 资产库（SSOT）+ 多端激活矩阵 + 上下文预算红线 + 僵尸 Skill 真实调用率体检」。

## 中央 Skill 资产库（SSOT）与多端激活矩阵

- 在 `vault/skills/` 下建立受管理的中央 Skill 存储（`store/`）与声明式激活清单（`manifest.json`），记录各 Harness（Antigravity / Claude Code / Codex / ZCode / Cursor / DSH）的启用状态与来源谱系。
- 严格坚持真实目录复制 + 内容哈希增量跳过 + 备份回滚（`vault/backups/skills-*`），不引入 Windows Symlink/Junction，并支持检测与安全清理已有重解析点。
- 支持一键纳管/入库（`adopt`）、跨端漂移检测与对齐（`sync`）、反向回拉刷新（`pull`，适配 `origin.type = "external"` 与实盘领先 `disk_ahead`）、从本机旧版 `~/.agents/skills_manifest.json` 导入（`import-legacy`，对未纳入默认 6 端的条目诚实跳过并报告）、以及归档与恢复（`archive` / `restore`，仅停用活跃端副本、保留 `store/` 本体；归档未入库但各端一致的 Skill 时先自动入库以防丢失本体）。
- 所有涉及 `manifest.json` 写入的操作均在 `_writer_lock` 内读取最新清单，避免 CLI 并发写入覆盖。

## 按 Harness 上下文预算红线与重叠检测

- 新增 `tools/cv_skills_audit.py`，按端实时计算底座占用排行、余量/超额与红线预警：
  - Claude Code：`12,000 / 15,000` 字符（预警即将触发隐性截断 `claude-code#13099`）
  - Codex：`6,400 / 8,000` 字符（预警接近默认元数据预算上限）
  - Antigravity / ZCode / Cursor / DSH：`3,000 / 5,000` 估算 Token
- 展示 Top 重型 Skill，并基于 `cv_rank.tokenize` 计算 `description` 的两两 Jaccard 重叠对，辅助精简同领域冗余 Skill。

## 僵尸 Skill 真实调用率体检与 SWR 增量扫描

- 在 `vault.db` 新增 `skill_usage_events` 与 `skill_usage_state` 表，按 `(mtime_ns, size)` 增量水位扫描 `vault/snapshots/`，统计过去 7 / 30 / 90 天每个 Skill 的真实触发次数与最后使用时间。
- 面向大快照库优化内存与锁开销：先做 1 MB 分块字节预筛跳过无关文件的 `json.loads`，超大文件（> 32 MB）走流式分块正则提取；锁外解析、短事务分批提交，并由 `POST /skills/audit/scan` 与服务端 `_warm_async` 共享单飞状态防重复扫描。
- 识别多端真实调用信号（`tool_skill` / `skill_md_read` / `exec_read` / 可选 `slash_cmd`），过滤 fan-out > 8 与盘点迁移类噪声会话，按 `parent_snapshot` / `migrated_from` 折叠去重，并在 CLI 与控制台透明标注「统计口径：基于 Vault 已入库快照」与 `noise_filtered` 数量。
- 跨进程读取缓存时按数据库扫描水位返回 `ready` 状态与 `stale` 标记。

## CLI、HTTP API 与控制台工作台

- 新增 CLI 子命令：`cv skills matrix | adopt | pull | import-legacy | sync | archive | restore | audit`（默认 dry-run，显式 `--apply` 执行）。
- 新增 HTTP 接口：`GET /skills/library`、`/skills/budget`、`/skills/audit`、`/skills/vault/inspect` 与 `POST /skills/adopt`、`/skills/pull`、`/skills/import_legacy`、`/skills/manifest/toggle`、`/skills/sync`、`/skills/archive`、`/skills/restore`、`/skills/audit/scan`。
- 控制台新增 `tools/ui/console_skills_vault.js`，默认展示「资产矩阵」（顶部预算红线条、筛选与漂移 Diff 抽屉复用）与「体检审计」（僵尸清单、多选一键归档、切离页签自动清理 SWR 轮询定时器），完整保留「点对点迁移」子页签零回归。
- 维持 Python 3.9+ 纯标准库零第三方依赖、`cv_skills.py` 门面 100% 向后兼容与 `tools/` 严格无环 DAG。

Windows 用户可在托盘菜单选择「检查更新」，或下载下方的 `ContextVault.exe`，用 `Get-FileHash .\ContextVault.exe -Algorithm SHA256` 与 `SHA256SUMS.txt` 核对。

## English

Context Vault v0.17.0 upgrades the Skill workbench from one-off point-to-point migration into a Vault-managed Skill Asset Library (SSOT) with a multi-harness activation matrix, per-harness context budget redlines, and real usage auditing for zombie skills.

- **Central Skill SSOT & Activation Matrix (`vault/skills/`)**: Stores managed skills under `store/` with a declarative `manifest.json` across Antigravity, Claude Code, Codex, ZCode, Cursor, and DSH. Keeps real directory copies with hash-based incremental skip and rollbackable backups (`vault/backups/skills-*`), avoiding Windows symlinks/junctions. Adds `adopt`, `pull` (reverse sync from external origins or disk-ahead harnesses), `import-legacy` (from `~/.agents/skills_manifest.json`), `sync`, and `archive`/`restore` (auto-adopts consistent unmanaged copies before disabling active directories so originals stay restorable). All manifest mutations load the latest manifest inside `_writer_lock`.
- **Per-Harness Budget Redlines & Overlap Detection (`tools/cv_skills_audit.py`)**: Tracks Claude Code (`12k / 15k` chars, flagging silent truncation risk `claude-code#13099`), Codex (`6.4k / 8k` chars), and Antigravity / ZCode / Cursor / DSH (`3k / 5k` estimated tokens), surfaces top heavy skills, and flags pairwise Jaccard overlaps using `cv_rank.tokenize`.
- **Zombie Skill Usage Audit & Incremental SWR Scan**: Adds `skill_usage_events` and `skill_usage_state` tables with `(mtime_ns, size)` watermarks. Uses 1 MB chunked byte pre-filtering before `json.loads`, streaming regex extraction for snapshots over 32 MB, lock-free parsing with short batched SQLite commits, and single-flight background scanning shared between `POST /skills/audit/scan` and `_warm_async`. Extracts multi-harness signals (`tool_skill`, `skill_md_read`, `exec_read`, optional `slash_cmd`), filters fan-out > 8 and maintenance/inventory noise sessions, folds snapshot lineage (`parent_snapshot` / `migrated_from`), and exposes transparent scope notes and noise counts.
- **CLI, HTTP API & Console UI**: Adds `cv skills matrix|adopt|pull|import-legacy|sync|archive|restore|audit`, corresponding `/skills/*` endpoints, and `tools/ui/console_skills_vault.js` with the default Asset Matrix, Audit tab (7/30/90-day zombie view, bulk archive, leak-free polling cleanup), and zero-regression Point-to-Point Migration tab while keeping zero third-party dependencies and a strict acyclic module DAG.
