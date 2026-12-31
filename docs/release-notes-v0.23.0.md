# Context Vault v0.23.0 — 独立原生桌面应用窗口（Edge WebView2）与应用内无感热更新

> 发布版本：Context Vault v0.23.0（固定底座 Runtime v2 · 纯 Python 3.9+ 标准库核心 · 722 项自动化测试全通过）

## 核心升级

- **真正的独立原生桌面应用窗口（告别“只能弹外部浏览器”）**：
  - 固定底座升级至 `Runtime v2`，集成 `pywebview` 复用 Windows 10/11 系统内置 Edge WebView2 运行时（安装包仅 **16.26 MiB**，无需打包上百 MB 的 Electron）；
  - 双击桌面/开始菜单图标直接打开独立的 Context Vault 原生桌面窗口（独立任务栏图标、无浏览器地址栏、最小宽高 960×640）；
  - 点击右上角关闭按钮默认隐藏至系统托盘继续后台同步与 MCP 服务，再次双击图标或左键单击托盘图标瞬间唤回窗口（`< 30ms` 单实例唤醒，不再重复弹窗或跳转外部浏览器）；开机自启默认 `--minimized` 静默常驻托盘不打扰。
- **应用内无感热更新闭环（窗口不关闭、自动刷新）**：
  - 新增本地回环热更新接口 `GET /ops/update/status`、`POST /ops/update/check`、`POST /ops/update/apply` 与 `/healthz` 版本字段；
  - 后台静默下载并完成 SHA-256 校验与隔离沙箱预检后，**应用窗口顶栏自动亮起「热更 vX.Y.Z」按钮**，同时在「设置与运维」页可直接查看版本、检查更新或一键热切换；
  - 点击「立即热更新」后，当前桌面窗口展示平滑过渡条且**窗口本身绝不关闭**，底座在 ~0.3 秒内完成新槽位切换（失败连续崩溃 2 次自动回滚），前端检测到新版本上线后自动无缝刷新界面，并顺带同步本机 AGY 插件。

## 下载与校验

- **推荐 · Windows 原生桌面安装版（免 Python 免管理员权限，内置 WebView2 窗口底座 v2）**：`ContextVault-Setup-v0.23.0.exe`（16.26 MiB / 17,047,444 字节）
  - SHA-256：`c61af7c89c784b5b8c9f8305cb7deec6a6a702adaaae838608ac1e05156bab28`
- **热更新业务包（供已安装 Runtime v2 底座增量升级）**：`ContextVault-app-v0.23.0.zip`（858.3 KiB / 878,892 字节）
  - SHA-256：`57866e2fad600254516b837614831c147ee9962be1756180d3eb7c016b61bf69`
- **Python Wheel 离线安装包**：`context_vault-0.23.0-py3-none-any.whl`（767.8 KiB / 786,249 字节）
  - SHA-256：`a13c2693c67e1782ef885dbdbfe71fd4d2b2f52285bd9ad50851b3f624f0ad78`
