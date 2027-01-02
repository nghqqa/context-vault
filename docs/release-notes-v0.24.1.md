# Context Vault v0.24.1 — Zero-Daemon First：PyPI `uvx context-vault-mcp` 零常驻一键接入、MCP 懒同步与关闭即退出

> 发布版本：Context Vault v0.24.1（PyPI `context-vault-mcp` 首发 + Windows 原生安装版 + 885 KiB 热更新包同步发布 · 纯 Python 3.9+ 标准库零依赖）

## 核心升级与改进

- **正式登陆 PyPI（`context-vault-mcp`），解锁全球一行 `uvx` 零安装零常驻 MCP**：
  - 无需下载 EXE、无需常驻后台进程、无需 `git clone`，在 Claude Code / Cursor / Codex / Antigravity 任意 MCP 配置中写入一行即可即插即用：
    ```json
    {
      "mcpServers": {
        "context-vault": {
          "command": "uvx",
          "args": ["context-vault-mcp"]
        }
      }
    }
    ```
  - 同时支持 `uvx --from context-vault-mcp cv serve --open` 按需启动临时控制台（关掉即零进程），或 `pip install context-vault-mcp`。
- **MCP 无常驻按需懒同步（Lazy Auto-Sync）**：
  - 当未启动 `8791` 常驻服务时，读查询工具（`vault_search` / `vault_context` / `vault_recent` / `vault_evidence` / `vault_remember` / `vault_resume` / `vault_handoff` 等）前自动节流触发一次极速增量同步（默认 120s 节流、最多等待 1.5s 防阻塞，可用 `CV_MCP_AUTO_SYNC=0` 关闭），纯 MCP 形态也能实时查到刚刚结束的会话。
- **Antigravity 插件离线只读直读 `vault.db`**：
  - 即使完全不开常驻桌面服务，Antigravity 自动换窗交接与侧边栏也会以只读模式（`mode=ro`）直接读取本地 `vault.db` 注入项目长期记忆、未完成待办与阻塞项。
- **桌面端新增「关闭窗口时常驻托盘」开关**：
  - 在控制台「设置与运维」顶部支持一键关闭托盘常驻——关闭后点窗口 `×` 直接彻底退出主进程与子进程，不留任何后台常驻。
- **热更新镜像回退修复**：
  - 修复 403/429 限流时与 GitHub 重定向探测的顺序兼容性（网络不可达秒切官网镜像，限流先走重定向失败再切镜像）。

## 下载与校验

- **方式一 · 零常驻 MCP（推荐开发者，macOS / Linux / Windows 通用）**：`uvx context-vault-mcp` 或 `pip install context-vault-mcp`（PyPI：[context-vault-mcp](https://pypi.org/project/context-vault-mcp/)）
- **方式二 · Windows 原生桌面安装版（免 Python 免管理员权限，可选不常驻）**：`ContextVault-Setup-v0.24.1.exe`（16.28 MiB / 17,068,981 字节）
  - SHA-256：`7ec5fd109ef0a242f0a9010a1d7a1b1aad3f7399e1605a0f4207b4bdddd708d1`
- **热更新业务包**：`ContextVault-app-v0.24.1.zip`（885.0 KiB / 906,261 字节）
  - SHA-256：`74e8466ed37ecb8e4d2b5aecd1142c925ba71412a27cdcd6abe2097ea62f8e0c`
- **Python Wheel 离线包**：`context_vault_mcp-0.24.1-py3-none-any.whl`（786.5 KiB / 805,370 字节）
  - SHA-256：`aee2183e64d9a37cda0cffbdb20e2860f222f1c19fca54e532b98d56b653616e`
