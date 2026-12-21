# Context Vault v0.17.1

这次补丁版本聚焦 Web 控制台全站视觉与交互精修、可访问性补强与冗余文案清理（无底层数据格式或 CLI 破坏性变更）。

## 视觉与语义一致性

- 动作色与确认框分级：新增 `.btn.warn` / `.btn.ok`，危险覆盖操作改用 `.btn.danger`；批量应用、回滚、纳管、导入、恢复等常规确认框改用主色确认按钮，关闭弹窗自动复位。
- 远端配额条独立极性：改用 `.rembar` 展示剩余比例，剩余 `0%` 时亮起告警底槽，与本地 5h 消耗条 `.winbar` 清晰区分。
- 图标与术语统一：状态 Emoji（`⚠` / `✅` / `🎉`）全部替换为统一 SVG 图标；简化并统一技术术语表述（`无状态重放`、`头部元数据`、`单一真相源`、`IDE 实时`、`压缩校验`、`协议缓存`）。

## 可访问性、导航与容错

- 对比度与热区：修复开机自启开关圆角与暗色轨道/滑块对比度、暗色滚动条滑块与 Diff 删除行可读性，统一 `:focus-visible` 为 `--link`，小按钮触控热区抬升至 `24–26px`。
- ARIA 与键盘操作：补全 4 组 `tablist` / `tabpanel` 关联、`role="progressbar"`、矩阵单元格 `aria-label`、弹窗 `<h2>` 标题与 `closedby="any"`，以及 `dialog[open]` 热键守卫。
- 导航分层与操作收纳：Level-3 子页签改为下划线 Tab 与二级页签区分；MCP 目标卡片统一展示全部 6 端（未接入端禁用并标注「未接入 MCP」）；迁移目标按「原生目录 / 通用简报」分组；低频维护按钮收纳入「更多」菜单。
- 防连点与真实错误态：所有写操作接入 `withBusy` 防重复提交；概览配额/最近会话/长期记忆、Skill 备份及 Token 保存失败均拆分独立错误提示与重试按钮，同步后自动失效旧缓存。

## 布局修复与冗余文案清理

- 修复预算卡进度条纵向拉伸与标题截断、僵尸体检表 `操作` 表头裁切、宽词断行（`skills` / `plugins`）、快照时间列与概览目录列宽、概览表 `<540px` 容器响应式及 `380px` 窄屏关闭菜单溢出。
- 全站巡检并清理冗余小字：精简迁移预览区说明、合并桌面端过滤重复项、折叠目标端长说明、优化统计与构成标签排布，同步精简概览、快照、记忆、Skill 与运维页重复提示语。

Windows 用户可在托盘菜单选择「检查更新」，或下载下方的 `ContextVault.exe`，用 `Get-FileHash .\ContextVault.exe -Algorithm SHA256` 与 `SHA256SUMS.txt` 核对。

## English

Context Vault v0.17.1 is a polish release focused on Web Console visual consistency, accessibility, error handling, responsive layout fixes, and removing redundant helper prose (no breaking changes to vault data or CLI).

- **Visual Semantics & Icons**: Added `.btn.warn` / `.btn.ok`, reserved `.btn.danger` for destructive overwrites, and switched routine confirmation dialogs to the primary tone. Introduced a dedicated `.rembar` remaining-quota bar (lighting up an alert trough at `0%`) distinct from local `.winbar` consumption bars, replaced status emojis with consistent SVG icons, and tightened technical copy.
- **Accessibility, Navigation & Resilience**: Improved dark-mode contrast (startup switch, scrollbar thumb, diff deletion lines), unified `:focus-visible` outlines, bumped compact control targets to `24–26px`, completed `tablist`/`tabpanel` and `progressbar` ARIA wiring, styled level-3 sub-tabs with underlines, unified 6-harness MCP target gating, grouped migration targets, folded low-frequency tools into menus, added `withBusy` guards, and surfaced independent retryable error states instead of masking failures as empty states.
- **Layout Fixes & Copy Cleanup**: Fixed stretched budget bars, truncated budget card titles, clipped zombie-table action headers, mid-word breaks, narrow-table column widths, `<540px` overview stacking, and `380px` closed-menu overflow. Removed noisy helper copy across migration preview (deduplicating desktop filter lines and collapsing target notes), overview, snapshots, memory, skills, and ops views.
