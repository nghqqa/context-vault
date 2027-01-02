# Context Vault v0.24.2 — 零常驻稳定性强化：优雅退出通道、僵尸 `serve.json` 自清理与跨平台 MCP/AGY 修复

> 发布版本：Context Vault v0.24.2（PyPI `context-vault-mcp` + Windows 原生安装版 + 887 KiB 热更新包同步发布 · 纯 Python 3.9+ 标准库零依赖）

## 核心修复与改进

- **桌面端「关闭即退出」改为优雅退出通道（零幽灵托盘、零中断写盘）**：
  - 修复关闭「关闭窗口时常驻托盘」后点窗口 `×` 直接强杀后台进程的问题：桌面壳（`desktop/launcher.py`）现通过 `stdin` 控制通道向 `tray-worker` 发送 `QUIT` 指令，触发完整的 `st.stop_all()`（等待写盘与索引安全收尾）及 `icon.stop()`（注销托盘图标），仅在 8 秒超时后才兜底强杀。
- **服务退出自动清理 `serve.json` & 僵尸文件不再阻断 MCP 懒同步**：
  - `cv serve` / 桌面版退出时自动清理匹配自身 PID/端口的 `vault/serve.json`。
  - `mcp_server.py` 对 `vault_project_list` / `vault_resume` / `vault_task_list` / `vault_handoff(project_id=...)` 等只读本地工具改用快速 `/healthz` 探活（复用负缓存），彻底消除残留 `serve.json` 阻断零常驻按需懒同步的问题。
- **PyPI / `uvx` / macOS / Linux 一键 MCP 接入修复**：
  - 修复 `cv mcp install` / 控制台「一键接入 MCP」在非冻结环境下硬编码 `"python"` 且可能把 `uvx` 临时缓存路径写入 IDE 配置的问题：PyPI / `uvx` 运行态自动写入 `uvx context-vault-mcp` 或持久 `context-vault-mcp` 入口（退化时使用 `sys.executable`），兼容无裸 `python` 命令的 macOS / Linux。
  - 为 PyPI 轻量运行态下的 Antigravity 插件卡片与 CLI 补齐明确来源提示。
- **Antigravity 插件离线直读 `vault.db` 完善（含 macOS/Linux 路径修复入包）**：
  - 离线查询 `tasks` 表自动过滤 `archived = 0`，避免已归档历史待办混入交接摘要；
  - 使用标准 `Path.as_uri()` 拼装只读 SQLite URI，兼容路径含 `#`、`?`、`%` 等特殊字符；
  - 离线侧边栏改为真实总数统计（不再被 `LIMIT 8` 封顶）并补齐 `top_tasks` 展示，同时支持多工作区顺序匹配；
  - 正式将 `38ea859`（macOS/Linux 离线路径大小写匹配修复）纳入 `v0.24.2` 全渠道产物。
- **控制台托盘开关按运行环境精准呈现**：
  - `close_to_tray_api` 准确识别桌面壳环境（`CV_DESKTOP_WINDOW=1` / 冻结桌面版）；在 `cv serve` 浏览器模式或 macOS / Linux 下自动置为「仅桌面版」并展示清晰提示，避免误导。

## 下载与校验

- **方式一 · 零常驻 MCP（推荐开发者，macOS / Linux / Windows 通用）**：`uvx context-vault-mcp` 或 `pip install context-vault-mcp`（PyPI：[context-vault-mcp](https://pypi.org/project/context-vault-mcp/)）
- **方式二 · Windows 原生桌面安装版（免 Python 免管理员权限，可选不常驻）**：`ContextVault-Setup-v0.24.2.exe`（16.28 MiB / 17,071,298 字节）
  - SHA-256：`24fb7c75a3971e8204bc17b1311546aed0242fe5e6d629490e2f2d519422c35f`
- **热更新业务包**：`ContextVault-app-v0.24.2.zip`（887.2 KiB / 908,532 字节）
  - SHA-256：`50ba275ce8bb1fa0b8b44dfe5fa4dc5c4fc153a3ca50207016e64aec62823ec7`
- **Python Wheel 离线包**：`context_vault_mcp-0.24.2-py3-none-any.whl`（788.1 KiB / 807,058 字节）
  - SHA-256：`f04e4c1b2337dbf934b660874544ea91bc0d2c8b2ac3ec9bd90bb35fde0f57b6`
