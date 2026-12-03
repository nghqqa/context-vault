# Context Vault v0.16.2

重复导入 Codex 会话时，Vault 会核对上次写入的 SHA-256。目标端已有续写、或旧回执无法验证原文时，导入会报告冲突并保留目标会话。桌面端和纯 CLI 均有此保护。更新已有会话前会备份会话正文。

- **迁移恢复**。桌面端批量导入先准备会话文件，每条会话使用数据库保存点。单条冲突或数据错误会列入批量回执。发布文件或提交数据库发生错误时，Vault 会还原已写部分。桌面端写入前仍需关闭客户端。
- **裁剪与恢复**。从 ZIP 恢复到其他目录后，裁剪根据所选库和快照 ID 定位文件。
- **多库 MCP 与首次启动**。自动发现会验证常驻服务的库身份，无法确认时使用所选库的本地数据。显式配置的 `CV_VAULT_SVC` 继续指向指定服务。两个库可在不同端口并行运行，全新空库也能生成静态面板。
- **脱敏导出**。`cv export --redact` 也处理工具调用参数内的字典与列表。
- **迁移预演与账本**。桌面端预演和写入共用会话转换规则，回执按类型列出过滤的块。迁入后续聊新增的 token 计入自有账本。纯 CLI 预演遇到没有消息时间戳的快照，会使用快照时间生成稳定文件名。
- **Markdown 项目导出**。新导出目录使用项目名和路径摘要区分同名项目。增量导出的索引包含该目录中的全部简报。旧版已导出的目录保留在原位置。

如果系统在桌面迁移发布过程中断电或强制退出，目标 Codex 目录中的 `.context-vault-import-pending.json` 会阻止再次写入。请关闭目标客户端，先保留现场副本，再核对清单中的备份目录和文件。备份目录中的 SQLite 文件是包含当时 WAL 数据的一致性副本；恢复数据库时须一并隔离当前库的 WAL/SHM。清单中有备份路径的文件可从对应副本恢复，值为 null 的项目是迁移开始时尚不存在的文件。完成核对和恢复后再移走清单并重试。

**English.** This release protects Codex conversations that continued after import, rolls back failed desktop imports, scopes pruning and automatic MCP routing to the selected vault, and redacts nested tool arguments. Desktop previews report filtered blocks, the owned ledger counts subsequent usage, and incremental Markdown exports keep separate directories for projects with identical names.

The Windows release includes `ContextVault.exe` and `SHA256SUMS.txt`. Verify the executable with `Get-FileHash .\ContextVault.exe -Algorithm SHA256`.
