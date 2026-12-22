# Context Vault v0.18.1

**AI 可以换，进度不用重来。**（Switch AI. Keep your progress.）

v0.18.1 是一次面向日常体验与统计准确性的维护升级：在不改变快照格式、数据库结构与 `INDEX_VER`（无需迁移）的前提下，优化控制台「深度检索」与任务交接的新手引导，并修复独立/空 Vault 下「累计输入 tokens」误混入宿主机外部 ZCode 全局统计的问题。

## 更新内容

1. **深度检索与普通搜索更容易理解**：检索模式按钮新增悬停说明；深度检索空态新增「普通搜索 vs 深度检索」对比卡片，帮助快速判断何时查会话、何时找报错与修复方案。
2. **示例检索词一键体验**：深度检索空态内置 3 个常用示例查询按钮，新用户无需记忆格式即可快速上手。
3. **无结果态快速回退**：深度检索无匹配结果时，新增「切到普通搜索试试」按钮，保留当前关键词一键扩大检索范围。
4. **原始来源定位更加明确**：点击「查看来源」跳入阅读器抽屉时，顶部显示高亮来源块范围提示条与 Toast，明确说明关闭抽屉后保留当前检索与勾选状态。
5. **任务交接下一步指引更清晰**：任务交接包预览弹窗底部补充说明，提示复制或导出 `.md` 后可直接粘贴到受支持的 AI 编程助手新会话中继续工作。
6. **空库 3 步新手引导改善**：将「深度检索与交接经验」前置为第二步，并明确标注源会话只读、无需 API Key、核心功能本地运行。
7. **修复统计范围与隔离问题**：
   - 概览 KPI 卡片更名为「当前 Vault 输入」，**仅统计当前 Vault 自身快照内嵌用量**，不再静默混入宿主机 `ZCODE_DB` 全局累计值。
   - `/ledger` 明确区分统计范围（返回 `zcode_usage_scope` / `zcode_usage_source` / `zcode_included_in_owned: false`）；独立/自定义 Vault 默认不访问宿主机 `~/.zcode/cli/db/db.sqlite`。
   - 默认个人主库仍保留宿主机 ZCode `model_usage` 外部参考展示（位于配额区底部并明确标注「非当前 Vault 统计」）。
8. **兼容性与升级说明**：
   - 零数据库结构变更、零 `INDEX_VER` 变更、无需重建索引，原有 9 个 MCP 工具集合完全不变。
   - Windows 托盘用户可右键「检查更新」经 SHA-256 校验后自动升级，或下载本页 `ContextVault.exe` 覆盖启动（数据位于 `~/.context-vault/vault/` 不会丢失）。
   - Python Wheel 尚未发布到 PyPI，请从本页附件下载本地安装：`pip install --no-deps ./context_vault-0.18.1-py3-none-any.whl`。

## 下载与校验

- Windows 免 Python 单文件托盘版：`ContextVault.exe`
- Python Wheel（本地离线安装）：`context_vault-0.18.1-py3-none-any.whl`
- 校验清单：`SHA256SUMS.txt`（第一行 EXE，第二行 Wheel）

```powershell
Get-FileHash .\ContextVault.exe -Algorithm SHA256
Get-FileHash .\context_vault-0.18.1-py3-none-any.whl -Algorithm SHA256
Get-Content .\SHA256SUMS.txt
```

## English

Context Vault **v0.18.1** (*Switch AI. Keep your progress.*) is a focused UX and stats-isolation patch release with **zero schema or index migration required** and all 9 MCP tools preserved.

- Clearer **Normal Search vs. Deep Search** comparison card, hover tooltips, and 3 clickable example queries in the empty Deep Search state.
- One-click **switch to Normal Search** fallback on empty Deep Search results while keeping the current query.
- Explicit source-block location banner and toast when jumping from evidence into the reader drawer (preserving search and selection on close).
- Clearer next-step guidance in the **task handoff preview** dialog (copy or export `.md`, then paste into your next supported AI coding assistant).
- Reordered 3-step empty-vault onboarding card putting Deep Search & handoff front and center.
- **Stats scope & isolation fix**: overview KPI **Current Vault Input** now counts strictly the active vault's own snapshots (`owned.input_effective`), never mixing host `ZCODE_DB` totals. `/ledger` now reports explicit `zcode_usage_scope` / `zcode_usage_source` / `zcode_included_in_owned: false`, and custom/isolated vaults skip opening the host `~/.zcode/cli/db/db.sqlite` by default while preserving external reference display on the default personal vault.
- **Upgrade**: drop-in replacement for v0.18.0 (via tray update check or downloading `ContextVault.exe` / local `.whl` from this release). Not published on PyPI yet.
