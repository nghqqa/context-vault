# Context Vault v0.23.4 — Skills 资产库七端全量纳管（Gemini CLI / 公共共享层 / 精确对齐与外部源自动刷新）

> 发布版本：Context Vault v0.23.4（热更新业务包 + Windows 原生安装包同步发布 · 纯 Python 3.9+ 标准库核心 · 全量自动化测试通过）

## 核心升级与改进

- **Skills 资产库正式纳入 Gemini CLI（七端全量覆盖）**：
  - 将 `gemini`（`~/.gemini/skills`，预算阈值 `12`）全面纳入 `ALL_AGENTS`、`VALID_TARGETS`、`DEFAULT_SKILL_BUDGETS`、CLI 命令选项（`cv skills`）、HTTP API（`/skills/*`）与 Web 控制台资产矩阵和预算状态卡；
  - 统一托管 **ZCode / Claude Code / Codex / Antigravity / Gemini CLI / Cursor / DSH** 七端 Skill 资产，告别多套配置脚本割裂维护。
- **识别 `~/.agents/skills/` 公共共享层（防重复拷贝与准确计入预算）**：
  - 新增 `shared_skills_dir()`（`~/.agents/skills`）与 `SHARED_LAYER_AGENTS` 共享层声明，控制台资产矩阵自动识别由外部 CLI（如 `npx skills` / 抖音兴趣卡 CLI）安装的公共共享技能；
  - 在矩阵行与单元格清晰展示「`共享层`」徽章与 `◎` 虚线共享态，自动计入 Antigravity 实际生效预算，避免再向单端热区重复拷贝引发双轨加载或冲突。
- **支持 `replace_enabled` 精确对齐旧清单（消除历史残余 `missing`）**：
  - `import_legacy_manifest_api()` 与 `/skills/import-legacy`、CLI 新增 `replace_enabled` 开关，可按旧清单（如 `~/.agents/skills_manifest.json`）精确替换各端启用列表，而非仅做并集合并，一次清零停用技能残留的 `missing` 告警。
- **支持 `refresh_external` 外部私有源同步前自动刷新**：
  - `sync_skills_api()`、`POST /skills/sync` 与 `cv skills sync` 新增 `refresh_external=True`（默认开启），分发前自动从 `external` 声明的私有外部源目录拉取最新改动刷新 Vault store（带自动备份与内容哈希增量跳过），确保私有外链技能跨端同步始终保持最新；
  - 继续坚持**真实目录复制 + 内容哈希增量跳过 + 备份回滚**（绝不使用脆弱的 Windows symlink / Junction）。

## 下载与校验

- **推荐 · Windows 原生桌面安装版（免 Python 免管理员权限，内置 WebView2 窗口底座）**：`ContextVault-Setup-v0.23.4.exe`（16.27 MiB / 17,055,646 字节）
  - SHA-256：`bf2b05eb48cf47a0500c5673b184babe8fa571537331fe736645690e853f41e9`
- **热更新业务包（已装 v0.22+ 底座可窗口内一键热更并自动同步 AGY 插件）**：`ContextVault-app-v0.23.4.zip`（867.7 KiB / 888,522 字节）
  - SHA-256：`4538813c753994f2dedc5799a4d854e6e831cfe884176f70df951a1ac1cf6dc0`
- **Python Wheel 离线安装包**：`context_vault-0.23.4-py3-none-any.whl`（772.2 KiB / 790,741 字节）
  - SHA-256：`231220f47eb08f0b2f2531519b3d5157b9368ff6b5c22181a420acc1f04a3fd3`
