# Context Vault v0.24.0 — 面向公开用户的全链路软件形态升级（免 Python 插件运行时 / 一键脱敏诊断 / 跨平台守护 / 中英双语控制台）

> 发布版本：Context Vault v0.24.0（含更新底座的 Windows 原生安装版 + 881 KiB 热更新业务包 + Python Wheel 同步发布 · 纯 Python 3.9+ 标准库核心 · 全量自动化测试通过）

## 核心升级与改进

- **Windows 桌面版免 Python 一键安装与自动同步 Antigravity 插件**：
  - 固定底座 [desktop/launcher.py](https://github.com/nghqqa/context-vault/blob/main/desktop/launcher.py) 新增 `--run-script <script.py>` 与 `--cli [args...]` 运行器；
  - 控制台「设置与运维」新增 **Antigravity 自动续接插件** 卡片（`GET /ops/agy-plugin`、`POST /ops/agy-plugin/install`、`POST /ops/agy-plugin/uninstall`），优先使用系统 Python 3.9+，在无 Python 的 Windows 桌面版自动启用内置零依赖运行时（`ContextVault.exe --run-script`），且应用启动与热更新时自动同步落后插件版本。
- **一键导出脱敏诊断包 & 外部 MCP 一键全部回滚**：
  - 新增 `cv doctor --bundle` / `cv doctor --json` 与 `GET /ops/diagnostics` / `GET /ops/diagnostics/download`，并在设置页新增「**导出脱敏诊断包**」按钮；自动将用户路径脱敏为 `<HOME>`、掩码全部令牌（`Bearer` / `sk-*` / `ghp_*` / `token` 等），且**绝不包含任何对话正文或记忆内容**，便于安全反馈问题；
  - MCP 设置卡片新增「**全部移除**」一键回滚入口（自动保留 `.bak-cv` 备份）。
- **跨平台后台常驻守护（`cv daemon`）与 Windows 桌面版 `cv` CLI 垫片**：
  - 新增 `cv daemon install | status | uninstall`，纯标准库支持 macOS `launchd`、Linux `systemd --user` 与 Windows Run 键；
  - Windows 安装版内置免 Python `bin/cv.cmd` 垫片，安装向导支持可选加入当前用户 `PATH`（免管理员权限，卸载自动清理），桌面版用户打开终端即可直接使用 `cv` 命令。
- **控制台轻量中/英双语切换 & 30 秒首启引导升级**：
  - 侧边栏左下新增 `中文 / EN` 一键切换器（默认跟随浏览器语言，纯零依赖实现）；
  - 空库首启 3 步引导补齐「**一键接入本机 AI 工具（MCP & 插件）**」直达入口。
- **国内 HTTPS 热更新镜像自动回退与安装信任优化**：
  - 当 GitHub Releases API 不可达或限流时，应用内更新检查自动回退至官网公开 HTTPS 镜像 `https://vault.nghqqa.cn/releases/latest.json`（同等强制 SHA-256 校验）；
  - 全面刷新官网、中英文 `README` 与 SmartScreen 校验引导。

## 下载与校验

- **推荐 · Windows 原生桌面安装版（免 Python 免管理员权限，含最新 `--run-script` / `--cli` 底座与 `bin/cv.cmd`）**：`ContextVault-Setup-v0.24.0.exe`（16.27 MiB / 17,064,334 字节）
  - SHA-256：`e2c1ab580733efe23968d0514f9034369f031630fc49ce36e20928c14d2ea491`
- **热更新业务包（已装 v0.22+ 底座可窗口内一键热更并自动同步 AGY 插件）**：`ContextVault-app-v0.24.0.zip`（880.7 KiB / 901,793 字节）
  - SHA-256：`40bca83aef481e9d5d930fccc0ccbd337761718d9ddf218f6320fe21a4440c7e`
- **Python Wheel 离线安装包（macOS / Linux / 命令行）**：`context_vault-0.24.0-py3-none-any.whl`（784.1 KiB / 802,923 字节）
  - SHA-256：`17b29dabc84d6d84295ec38934b4e4f46257e543969920b1cd1e849381949bf0`
