# Context Vault v0.23.2 — 彻底根治 Antigravity 自动续接第 2 轮缓存清零

> 发布版本：Context Vault v0.23.2（热更新业务包 + Windows 原生安装包同步发布 · 纯 Python 3.9+ 标准库核心 · 723 项自动化测试全通过）

## 核心修复与体验升级

- **彻底根治 Antigravity 续接新会话第 2 轮 KV Cache 100% 清零问题（`plugins/context-vault-agy/`）**：
  - 根因：官方 `CreateConversation(prompt=...)` 后台直发首轮时不会补齐桌面端 UI 的客户端 `skills/metadata`（`f12`），导致用户在 UI 中发送第 2 轮消息时 System Prompt 前缀变化，将首轮累计的 25K–171K 缓存全部清零重算；
  - 新默认模式 **`handoffLaunchMode: "hook_inject"`**：交接时调用官方 `CreateConversation` 省略 `prompt` 创建干净空闲新对话（0 token 消耗），并将完整交接包、旧对话未执行原提问与已抢救附件写入跨进程锁保护的 `PLUGIN_DATA/pending_handoffs/<convId>.json`；
  - 当用户切入新对话并在桌面端 UI 发出第 1 条消息时，由 `PreInvocation` Hook 在首轮（`invocationNum == 0`）原子消费并注入持久化 `systemMessage` 与清爽的 `metadata.user_markdown` 卡片——从第 1 轮起自带完整桌面端前缀，实测 Turn 2 缓存命中率由 **0%** 跃升至 **94.9%–96.9%**，零复制粘贴且零首轮浪费；
  - 智能区分首轮输入：回复简短触发词（如「继续」「ok」「1」）自动恢复执行旧对话被拦截的原请求；输入新问题则以交接包为背景优先响应新指令；同时在设置抽屉提供兼容开关（`hook_inject` / `legacy_direct`）。
- **空窗续接可视化引导优化（`sidecar_server.py` / `hook_pre.py` / `sidecar_ui.py`）**：
  - 刚创建待续接空窗时标题自动标记为 `xxx (待发首句续接)`，首轮自动注入完成后通过 `/_internal/rename` 自动改回 `xxx (续接)`；
  - `/api/state` 透出 `pendingHandoff` 摘要，侧边栏顶部在待发首句状态展示绿色「✓ 续接交接包已就绪」横幅（含项目/记忆数与待恢复原提问预览），消除初始空白误解。

## 下载与校验

- **推荐 · Windows 原生桌面安装版（免 Python 免管理员权限，内置 WebView2 窗口底座）**：`ContextVault-Setup-v0.23.2.exe`（16.26 MiB / 17,050,693 字节）
  - SHA-256：`7650f413bf6788cce64c701fd4955f500cbffa1aed918496f45ed277e12050c9`
- **热更新业务包（已装 v0.22+ 底座可窗口内一键热更并自动同步 AGY 插件）**：`ContextVault-app-v0.23.2.zip`（862.5 KiB / 883,211 字节）
  - SHA-256：`1f7dd7f719588c433d904ac5859f4d2b9e97528594c1e48773af2f6b25ebaa87`
- **Python Wheel 离线安装包**：`context_vault-0.23.2-py3-none-any.whl`（767.8 KiB / 786,250 字节）
  - SHA-256：`017bd0f8292ce7f5359c8449fa187fec67460c826fd786d80a974c21b4f7bacc`
