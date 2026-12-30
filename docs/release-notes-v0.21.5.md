# Context Vault v0.21.5 — Antigravity 插件并发稳定性、活跃会话跟踪与账本防双计全面加固

> 发布版本：Context Vault v0.21.5（纯 Python 3.9+ 标准库、零第三方依赖）

## 核心修复与改进

- **修复 `PostInvocation` 31% 会话误杀与冷却桶冲突（P0）**：
  - `plugins/context-vault-agy/src/transcript.py` 改为按 `step_index` 追踪步骤最终状态，仅将末尾非 `GENERIC` 的 `RUNNING` 步骤判定为运行中，消除历史 `GENERIC/RUNNING` 行永久锁死 `PostInvocation` 提醒的问题，并新增按 `(mtime_ns, size)` 缓存的 `parse_transcript_cached()`；
  - `plugins/context-vault-agy/src/policy.py`、`hook_pre.py`、`hook_post.py` 拆分热上限（`lastBucket`）与缓存重置（`lastResetBucket`）独立冷却状态，补齐 `PreInvocation` 对 `latestCacheReset` 的对称非打断提醒，对齐 `prompt` / `media` 提取逻辑，修复历史轮次未解析附件永久阻塞纯文本冷交接的问题，并使卡片文案随 `keep` / `archive` 设置动态展示。
- **修复多进程状态覆盖与侧边栏会话跟随（P0）**：
  - `plugins/context-vault-agy/src/paths.py` 与 `state.py` 新增纯标准库跨进程文件锁（Windows `msvcrt.locking` / POSIX `fcntl.flock`）及 Windows 共享锁退避重试，根治多进程 Hook + Sidecar 并发写丢状态与 `WinError 5/32` 冲突；
  - `sidecar_server.py` 与 `sidecar_ui.py` 新增基于 `sessionMeta.updatedAtMs` 的最新活跃会话自动跟踪（交接后 `active_context` 自动切换到新会话），侧边栏如实区分「已命中项目」与「按目录匹配（未建档）」，按钮说明随 `keep` / `archive` 动态更新；`vault_client.py` 与 `cv_ops.py` 统一数据目录与活跃 `serve.json` 探活发现。
- **连续性服务端与 Antigravity 2.0 账本防双计加固（P1）**：
  - `tools/cv_server_continuity.py` 新增已建档项目子目录最长前缀匹配、轻同步优先实时 `transcript.jsonl`、按最终写入 Markdown 实算任务/阻塞数（截断不虚报）及空自动项目免拼空壳；
  - `tools/cv_ledger_collect.py` 阻止存在空 `transcript.jsonl` 的新建会话回退扫 `.db` 写估算行，入库精确事件时自动清理同 `session_ref` 历史估算行，并补全 `upsert` 字段更新，彻底杜绝估算+精确双计。

## 下载与校验

- Windows 免装 Python 单文件托盘版：`ContextVault.exe`（17.91 MiB / 18,781,205 字节）
  - SHA-256：`9cc6d98eec1ce97f1b4a99670b68ab35b58007e45bbef337f39d337eab19a10f`
- Python Wheel 离线安装包：`context_vault-0.21.5-py3-none-any.whl`（743.5 KiB / 761,381 字节）
  - SHA-256：`acf8ee54dec6dee5366ce1a164c390f10e3f960df3fd776dc2487c12a928676c`
