# Context Vault v0.23.3 — 接入 Antigravity 原生项目聚合、代码仓库自动命中与跨平台 CI 修复

> 发布版本：Context Vault v0.23.3（热更新业务包 + Windows 原生安装包同步发布 · 纯 Python 3.9+ 标准库核心 · 全量 702 项自动化测试通过）

## 核心修复与体验升级

- **接入 Antigravity 原生项目聚合逻辑（`tools/cv_server_continuity.py` / `plugins/context-vault-agy/`）**：
  - 直接读取 Antigravity 左侧栏权威项目注册表 `~/.gemini/config/projects/*.json`（自动排除带 `sidecar` 字段的内置插件条目与已归档项）以及会话级 `projectId`（LS RPC `GetConversation` 透传 + 会话 `.db` field 18 只读兜底）；
  - 完整覆盖你在 Antigravity 中手动管理的全部项目，包括无 `.git` 的文档/论文项目（如 `COLING`、`论文项目`、`简历材料`）以及与文件夹不同名的自定义项目名（如 `IsoDA` → `d:\test`、`cuckoo` → `e:\cuko`），同时自动按对应 Vault 目录关联历史记忆并在卡片与侧边栏以 Antigravity 项目名展示；
  - 显式尊重 `outside-of-project` 自由对话标记，绝不强行按目录套项目；并继续保留 `_session_files_outside_workspace()` 外部文档借壳防护，在项目窗口内临时处理外部目录文件时自动跳过项目记忆注入。
- **本机代码仓库自动命中兜底与杂烩目录护栏升级**：
  - 对未加入 Antigravity 左侧栏且尚未在 Vault 手动建档的真实代码仓库（含 `.git` / `pyproject.toml` / `package.json` / `Cargo.toml` / `go.mod` 等根标记，含子目录打开）自动命中并启用项目记忆注入；
  - 扩充 `_is_generic_workspace_path()` 拦截 `default-workspace` / `scratch` / `playground` 等通用杂烩目录（即便误含 `.git` 也不命中），并收窄 `_is_strict_agent_artifact()` 中的 `/context-vault-agy/` 为 `/.gemini/config/plugins/context-vault-agy/`，防止修改插件源码被误判为运行时产物；
  - 优化交接卡片与侧边栏状态提示：清晰区分「Antigravity 项目」「代码仓库自动命中」「外部文件跳过」与「未建档历史目录一键建档引导」。
- **修复跨平台 CI 测试收集失败（`tests/test_runtime_slots.py`）**：
  - 移除测试模块顶层无条件 `import tray_ui`，将 Windows 托盘浮窗渲染用例拆分为独立测试并补充 `skipif(sys.platform != "win32")` 与 `pytest.importorskip("PIL")`，恢复 Ubuntu / macOS / Windows × Python 3.9 / 3.10 / 3.12 全矩阵 6/6 绿灯。
- **官网转化事件埋点（`docs/site/`）**：为官网核心下载与安装命令 CTA 补充 Umami 转化事件追踪。

## 下载与校验

- **推荐 · Windows 原生桌面安装版（免 Python 免管理员权限，内置 WebView2 窗口底座）**：`ContextVault-Setup-v0.23.3.exe`（16.26 MiB / 17,052,504 字节）
  - SHA-256：`30dfa49d5365557614b819a136250907fc3ba5ce7b4be32eb307fefc42b18ed1`
- **热更新业务包（已装 v0.22+ 底座可窗口内一键热更并自动同步 AGY 插件）**：`ContextVault-app-v0.23.3.zip`（866.3 KiB / 887,117 字节）
  - SHA-256：`c9869f971cabb375cf57eed06d354842d2e71d442eaa323cdb84a134016ec83d`
- **Python Wheel 离线安装包**：`context_vault-0.23.3-py3-none-any.whl`（770.8 KiB / 789,350 字节）
  - SHA-256：`8a194a88719848c9399d9828d8427870b21c5ffb022f9c199db137a40719849d`
