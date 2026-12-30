# Context Vault v0.21.4 — 并发续接幂等修复、默认不归档与项目约束相关性过滤

> 发布版本：Context Vault v0.21.4（纯 Python 3.9+ 标准库、零第三方依赖）

## 核心修复与改进

- **修复冷缓存并发触发重复创建两个 `(续接)` 会话**：
  - `plugins/context-vault-agy/src/sidecar_server.py` 在 `execute_handoff()` 持有 `_handoff_lock` 并重新加载 `state.json` 后，对 `triggerType == "cold"` 增加锁内幂等复用检查：若 `handedOff[conv_id]` 已存在 `newConvId`，直接复用并返回 `reused: True`（不再重复调用 `vault.auto_handoff` / `create_conversation` 或覆盖旧记录），`manual` / `hot_confirmed` 仍允许主动再次开窗；
  - 持久化 `projectId` 与 `projectIsAuto` 到 `handedOff[conv_id]`，`hook_pre.py` 在 `reused: True` 时展示明确复用提示。
- **插件默认旧会话策略改为「不归档（`keep`）」**：
  - 统一 `config.py`（默认值与非法值兜底）、`sidecar_server.py` 回退值及 `sidecar_ui.py` 下拉默认选中项为 `keep`（留在列表），需自动归档时可在侧边栏主动切换。
- **修复项目交接 `constraints` 遗漏与未建档 `auto_*` 记忆串注**：
  - `tools/cv_handoff_project.py` 修复按 `include_sections` 筛选时 `constraints` 被误跳过及未渲染的遗漏（自定义/条目级显式勾选仍严禁静默混入）；
  - `tools/cv_server_continuity.py` 新增未建档 `auto_*` 项目记忆约束与当前会话的主题相关性过滤，并按最终写入交接包的 Markdown 文本实算 `summary_stats`（避免截断后虚报记忆/任务/阻塞数）。

## 下载与校验

- Windows 免装 Python 单文件托盘版：`ContextVault.exe`（17.91 MiB / 18,779,407 字节）
  - SHA-256：`de8fa16ef0388a6375494f95dff04060314c9f04183350910e9ed7fbec723851`
- Python Wheel 离线安装包：`context_vault-0.21.4-py3-none-any.whl`（742.4 KiB / 760,267 字节）
  - SHA-256：`5d652a7c1dc3e4b6698e406533d4c679209e2c46bc1ce5ca9b1aabaa5962a6a9`
