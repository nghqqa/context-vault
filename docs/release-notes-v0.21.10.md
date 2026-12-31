# Context Vault v0.21.10 — 账本/MCP/ZCode/Skill 资产库全项缺陷修复与插件保缓存增强

> 发布版本：Context Vault v0.21.10（纯 Python 3.9+ 标准库、零第三方依赖）

## 核心修复与增强

- **账本计价、采集与报表口径全面修复**：
  - `tools/cv_ledger.py` 修复 `price_for()` 在自定义价目含大写通配键时必抛 `KeyError` 及大写精确键永不命中问题，内置价目（`PRICING_REV=6`）补充 `gemini-helium*`、`gemini-pro-orchestrator*`、`gemini-flash-worker*`、`codex-auto-review*`；
  - 修复 `_fmt_eta()` 遇到无时区偏移 ISO 时间抛出 `TypeError`；
  - 补全默认窗口 `usage_payload()["by_day"]` 全部细项字段，修复 CSV 导出每日细项列恒为 `0`；`window="all"` 移除只读导出路径 DDL 写锁并对齐精确缓存命中率与 `cache_save_est_usd` 计算；
  - 修复 `_fiveh_accounts()` 对按美元上限配置账号错误拿美元除以 token 数的问题；
  - `tools/cv_ledger_collect.py` 为 Claude Code / DSH 采集事件补全 `"upsert": True` 防止活跃流式会话被冻结在中间低值，修复 `_agv_base_state()` 查 SHA-1 哈希列导致老库增量记账恒空。
- **MCP 兼容、HTTP 路由写锁与开机自启接管**：
  - `tools/mcp_server.py` 新增 `_opt_int()`，修复 6 个核心查询工具在客户端显式传入 `"limit": null` 时直接崩溃；
  - `tools/cv_server_assets.py`、`cv_server_migrate.py`、`cv_server_common.py` 为记忆删除/置顶、分支 fork 与 `--apply` 单条迁移补齐 `_write_lock`，`/search` 与 `/context` 钳制 `limit` 到 `[1, 200]` 防负切片，防御坏 `ledger_events.raw` JSON 与非法 `budget_tokens` 返回 500；
  - `desktop/tray_app.py` 解除开机自启指向旧安装路径时的 HTTP 409 死锁，开启即平滑接管至当前运行程序；`tools/cv_ops.py` 在 `cv repair` 中新增批量历史污染 `summary_title` 去污回填。
- **ZCode 迁移保真 & Skill 资产库闭环修复**：
  - `tools/cv_migrate_core.py` 的 `blocks_to_zcode()` 改为按 `call_id` 精确挂载并行多工具调用的 `tool_result` 且不再覆写清空 `arguments`，并修复批量模式 `quick_check` 失败分支的 `UnboundLocalError`；
  - `tools/cv_skills_core.py`、`cv_skills_store.py`、`tools/ui/console_skills_vault.js` 新增安全 `prune_disabled=True` 同步模式，使矩阵停用 Skill 后点击「执行同步」可安全备份并移出已停用副本且绝不误删未纳管 Skill；放开非路径穿越中文/空格 Skill 目录名校验、规范化改写完整保留扩展 YAML frontmatter 字段（`allowed-tools`/`model`/`metadata` 等）、对齐 `adopt` 预演与实盘判定。
- **Antigravity 插件健壮性与保缓存模式增强**：
  - `plugins/context-vault-agy/src/` 修复 Hook 账号键识别顶层 `accountKey` 与 `file://` 附件 URI URL 解码/POSIX 根斜杠截断；
  - 新增 `Vault auto_handoff` 重启瞬断 1 次短退避重试、早期旧默认阈值（`45m/100K/200K`）一次性平滑迁移至 `60m/120K/260K`，以及侧边栏「开空窗 + 复制交接包（保缓存）」可选入口（手动换窗时由桌面端直发首轮避免第 2 轮缓存重置）。

## 下载与校验

- Windows 免装 Python 单文件托盘版：`ContextVault.exe`（18.41 MiB / 19,308,801 字节）
  - SHA-256：`37a19578c89e1c38e927985e9b264a5aba5bc04b0e409993398e97aed0358763`
- Python Wheel 离线安装包：`context_vault-0.21.10-py3-none-any.whl`（755.5 KiB / 773,652 字节）
  - SHA-256：`345189139224993ea02e17a8bc398cbdb4c8e3ec7cbe512153875a1f04042d7c`
