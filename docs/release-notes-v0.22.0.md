# Context Vault v0.22.0 — Windows 免管理员安装版固定底座与 ~854 KiB 热更新架构（过渡版）

> 发布版本：Context Vault v0.22.0（纯 Python 3.9+ 标准库、零第三方依赖 · 721 项自动化测试全通过）

## 核心升级：安装版固定底座 + 轻量业务包热更新

- **全新 Windows 免管理员安装版（`ContextVault-Setup-v0.22.0.exe`，仅 13.62 MiB）**：
  - 使用 Inno Setup 6 编译，免 UAC 管理员权限默认安装至 `%LOCALAPPDATA%\ContextVault\`，启动彻底告别 `--onefile` 临时目录解压延迟，且固定路径解决开机自启与 MCP 配置漂移问题；
  - 覆盖升级保留历史槽位与全部 `~/.context-vault/vault/` 个人资产数据；卸载仅清理程序与槽位缓存，绝不删除用户 Vault 数据。
- **固定运行时底座 + 854 KiB 业务包原子热更新（免重打 EXE、免 `.bat` 替进程）**：
  - 新增 `desktop/runtime_slots.py` 与 `desktop/launcher.py`：PyInstaller `--onedir` 极简无 UI 守护底座冻结 Python 3.9 与 `sqlite3`/`zstd`/`ssl`/Pillow/pystray 原生运行库（0 业务模块泄露），通过 `app/current.json` 动态加载 `app/versions/<ver>/` 槽位；
  - 托盘常驻服务在后台静默检查并预下载 ~854 KiB 的 `ContextVault-app-vX.Y.Z.zip`（覆盖全部 57 个核心模块 + Web 控制台 + 托盘界面 + AGY 插件），强制 SHA-256 校验、拦截 ZipSlip 与符号链接，并先在完全隔离沙箱中执行 `--slot <ver> --check` 预检；
  - 预检就绪后绝不打断正在进行的同步/备份任务，仅气泡提醒并在托盘浮窗/右键菜单高亮「热更 vX.Y.Z」，点击确认即在 ~0.3 秒内原子切换槽位并顺带刷新本机 AGY 插件；
  - 若新槽位在启动 15 秒内连续快速崩溃 2 次，底座自动将 `current.json` 回滚至上一稳定版本并通知用户；`--mcp` / `--check` 原地直跑零额外守护开销。
- **构建与发版流水线升级（含本过渡版双形态兼容）**：
  - `desktop/build.py` 新增 `--mode app-bundle | runtime | installer`，`desktop/release.py` 新增 `--release-kind hot | full | transition`；
  - **过渡期说明**：本版本（`v0.22.0`）同时提供推荐的 `ContextVault-Setup-v0.22.0.exe` 安装版、日常热更新业务包 `ContextVault-app-v0.22.0.zip` 与过渡期便携单文件 `ContextVault.exe`（方便 `v0.21.11` 及更早单文件老用户平滑迁移）；后续常规补丁版本将优先以 ~854 KiB 热更新业务包 + Python Wheel 快速交付。

## 下载与校验

- **推荐 · Windows 免管理员安装版（支持后续 854 KiB 秒级热更新）**：`ContextVault-Setup-v0.22.0.exe`（13.62 MiB / 14,281,362 字节）
  - SHA-256：`6aeb99181be73b49aedd473fe5897a01a7770f8e44ccc53e91d4c2113c03fd58`
- **热更新业务包（供已安装固定底座增量升级）**：`ContextVault-app-v0.22.0.zip`（854.1 KiB / 874,556 字节）
  - SHA-256：`274d658f5c23fa29664775eda651803bf7b61e8c915457c226cf94a9ca6597f2`
- **过渡期便携单文件版（无需安装）**：`ContextVault.exe`（18.44 MiB / 19,337,786 字节）
  - SHA-256：`819cea094989f7c8d425c1a79d40e3e4e523987f6795a4ac510dff25e295f8d4`
- **Python Wheel 离线安装包**：`context_vault-0.22.0-py3-none-any.whl`（765.1 KiB / 783,487 字节）
  - SHA-256：`8b80ba835475ac04a09c8b2aa2fdf170e4b13b547122e6f9be384e5f45e91d6a`
