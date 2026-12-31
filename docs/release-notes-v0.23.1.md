# Context Vault v0.23.1 — 修复 Windows 原生桌面窗口跨线程死锁（未响应）

> 发布版本：Context Vault v0.23.1（固定底座 Runtime v2 热修复 · 纯 Python 3.9+ 标准库核心 · 722 项自动化测试全通过）

## 核心修复

- **彻底修复 `v0.23.0` 原生桌面窗口启动「未响应」卡死问题（`desktop/launcher.py`）**：
  - 移除后台线程对 `pywebview` WinForms `win.on_top`（`Form.TopMost`）的直接跨线程赋值（`pywebview` WinForms 后端未对该属性加 `Control.Invoke`，在后台线程修改会导致 UI 消息循环互锁并触发 Windows「未响应」）；
  - 修复点击窗口右上角 `×` 触发 `WM_CLOSE` 回调时同步调用 `win.hide()` 导致的 WinForms `Invoke` 重入风险，改为独立线程异步隐藏并串行加锁（`win_lock`）；
  - 显式指定 WebView2 用户数据目录为 `~/.context-vault/webview2`（`private_mode=False`），确保深/浅色主题与本地状态持久保留且避免安装目录写锁冲突。

## 下载与校验

- **推荐 · Windows 原生桌面安装版（免 Python 免管理员权限，内置修复后 WebView2 窗口底座）**：`ContextVault-Setup-v0.23.1.exe`（16.26 MiB / 17,046,094 字节）
  - SHA-256：`bd36c659d80cf56cb85fe77b98e3ba33f505b87ce2d7d7fbcab1243a0b5e6b94`
- **热更新业务包**：`ContextVault-app-v0.23.1.zip`（858.3 KiB / 878,889 字节）
  - SHA-256：`d8c160d767701e0a714d9a09b255bdfc6fb949a4d8952eb91ad94e29d54c0869`
- **Python Wheel 离线安装包**：`context_vault-0.23.1-py3-none-any.whl`（767.8 KiB / 786,247 字节）
  - SHA-256：`d6240444e3c5e95b55276738ca2e9aa796c6262142716ad791b58140a04ee193`
