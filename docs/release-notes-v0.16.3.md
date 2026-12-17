# Context Vault v0.16.3

从 Antigravity、ZCode 和 Codex 迁入 DeepSeek Harness 时，同一 Git 仓库下的会话会归入项目根目录。导入时会写入侧栏标题缓存，优先使用来源端保存的名称，缺失时尝试从用户消息提取标题。

- ZCode 草稿、Codex 临时任务和未关联项目的会话归入默认工作区。勾选「仅有效项目目录」可以排除这些会话。
- 批量迁移会核对目标项目、来源会话 ID 和完整对话内容，三者一致时跳过重复副本。
- 导入前请退出 DeepSeek Harness，写入完成后重新打开。

## 以前导入过的会话

升级 EXE 不会自动重写历史数据。需要整理旧工作区或补齐「未命名」会话时，请下载本版源码，使用 Python 3.9+ 在仓库根目录运行以下预演。把路径换成原来的 Vault 目录，里面应有 `migrations.jsonl` 和 `snapshots`。压缩会话需要可用的 Zstd 编解码器，例如 Python 的 `zstandard` 包。

```powershell
python tools/repair_dsh.py --vault "D:\path\to\vault"
python tools/repair_dsh.py --vault "D:\path\to\vault" --titles
```

确认预演后，退出 DeepSeek Harness，给需要执行的命令加上 `--apply`。如果两项都需要，请先整理工作区，再补标题。重复会话会归档，原文件修改前会备份到 Harness 数据目录的 `cv-backups`。已经有缓存的会话会跳过标题修复。

## English

DeepSeek Harness imports now group sessions by Git root, collect unassigned drafts in the default workspace and populate sidebar titles. Batch imports skip copies with matching project, session reference and conversation content. For previous imports, the optional source script above previews workspace cleanup and title repair. Close Harness before adding `--apply`.

Windows downloads include `ContextVault.exe` and `SHA256SUMS.txt`. Verify with `Get-FileHash .\ContextVault.exe -Algorithm SHA256`.
