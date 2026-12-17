# Context Vault v0.16.4

这次更新保护你在 DeepSeek Harness 里继续写过的对话，并把导入检查和开机自启开关放进「设置与运维」。

## 迁移保护

- 新导入的会话会记录 SHA-256。再次写入同一文件前，Context Vault 会核对上次的校验值。目标已修改、已归档或旧记录缺少校验值时，保留原文件并报告冲突。
- 批量导入会跳过冲突项，先暂存其余会话，再统一写入工作区和迁移记录。写入失败时自动尝试回滚。覆盖前的备份在当前库的 `backups/dsh-import-*` 目录。
- 写入前请退出 DeepSeek Harness。预演到 outbox 无需退出。若断电或强制退出留下 `.cv-import-pending.json`，后续导入会暂停，请按[恢复说明](https://github.com/nghqqa/context-vault/blob/v0.16.4/docs/USAGE.md#安全迁入-deepseek-harness)核对备份。

## 设置与运维

- 点击「检查 Harness 导入」可只读检查本机仍存在的导入文件、标题缓存和工作区归属。标题改动也可能使校验值发生变化。
- Windows 托盘版支持在网页和托盘菜单中管理同一个「开机自启」开关。升级保留原设置。

Windows 用户可在托盘菜单选择「检查更新」，或下载下方的 `ContextVault.exe`，用 `Get-FileHash .\ContextVault.exe -Algorithm SHA256` 与 `SHA256SUMS.txt` 核对。

## English

Harness imports now check SHA-256 before replacing existing sessions and preserve modified, archived or unverifiable files. Batches skip conflicts, stage writes and attempt rollback on failure. Close Harness before applying changes. A pending recovery manifest blocks further imports after an interrupted write.

The operations panel adds a read-only check for imported sessions, workspace assignments and title caches. The Windows tray app also lets you manage launch at sign-in from the web console.
