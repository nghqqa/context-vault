# Context Vault v0.24.3 — 三端零常驻双形态口径统一、窄屏控制台布局修复与 PyPI 首页同步

> 发布版本：Context Vault v0.24.3（PyPI `context-vault-mcp` + Windows 原生安装版 + 887 KiB 热更新包同步发布 · 纯 Python 3.9+ 标准库零依赖）

## 核心改进与修复

- **控制台移动端窄屏（360px / 380px）布局修复**：
  - 修复 `v0.24.0` 新增 `中文 / EN` 语言切换器后，侧边栏顶栏在 360px / 380px 窄视口下产生横向溢出（`docW=391`）的问题（`tools/ui/console.css`），全视口恢复零溢出。
- **产品内提示与安装向导对齐「零常驻优先」形态**：
  - 控制台索引失败提示（`tools/ui/console_core.js`）由「请从托盘重启服务」改为跨平台通用的「请重启本地服务」，适配无托盘的浏览器控制台、`uvx` 及关闭常驻托盘场景；
  - Windows 安装向导（`desktop/installer.iss`）将「开机静默常驻托盘」由默认推荐项调整为可选且默认不勾选，与零常驻优先定位保持一致。
- **官网、GitHub / PyPI 首页与中英文手册三端描述全面统一**：
  - 同步刷新 PyPI 展示页（`README.md`）与 `README.zh.md`：统一双形态卖点（PyPI `uvx context-vault-mcp` + Windows 原生桌面安装版）、`15` 个 MCP 工具、`57` 个纯标准库模块、`7` 端 Skills 库、已上线官方宣传片与 M6 路线图；
  - 全面更新 `docs/USAGE.md` / `docs/USAGE.en.md`、`llms.txt` 与官网复制命令脚本/FAQ/JSON-LD；
  - 同步 `tests/test_release_smoke.py` 对 `serve.json` 退出自清理行为的回归断言。

## 下载与校验

- **方式一 · 零常驻 MCP（推荐开发者，macOS / Linux / Windows 通用）**：`uvx context-vault-mcp` 或 `pip install context-vault-mcp`（PyPI：[context-vault-mcp](https://pypi.org/project/context-vault-mcp/)）
- **方式二 · Windows 原生桌面安装版（免 Python 免管理员权限，可选不常驻）**：`ContextVault-Setup-v0.24.3.exe`（16.28 MiB / 17,071,490 字节）
  - SHA-256：`b0307f929fad007ab08534244d7381d71886515966a40a8886e64e22cbdd3b5c`
- **热更新业务包**：`ContextVault-app-v0.24.3.zip`（887.3 KiB / 908,580 字节）
  - SHA-256：`bbb39ecc0531ac2d168b9b3ef3a30285a1ace7aa64e382b58fa2a2d8e03f2dca`
- **Python Wheel 离线包**：`context_vault_mcp-0.24.3-py3-none-any.whl`（788.3 KiB / 807,179 字节）
  - SHA-256：`e937e5d97aba857e424997d5777ef1d8178557ecde7ee5193455d71a40965a78`
