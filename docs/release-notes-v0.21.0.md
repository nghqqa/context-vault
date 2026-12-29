# Context Vault v0.21.0 — Antigravity 自动续接与实时侧边栏插件

> 发布版本：Context Vault v0.21.0（纯 Python 3.9+ 标准库、零第三方依赖）

## 核心亮点

- **Antigravity 自动续接与实时侧边栏薄插件（`plugins/context-vault-agy/`）**：
  - **冷缓存 0-token 自动交接**（默认闲置 ≥ 45 分钟且上下文 ≥ 100K）：在 `PreInvocation` 拦截旧窗口请求，调用 Context Vault 增量入库并按当前工作区自动生成结构化项目交接包，通过本地 RPC 无感开启新会话（继承项目/环境/模型/置顶/星标/分组，自动抢救当轮 `.user_uploaded/` 附件），并在旧窗口原地展示一键跳转卡片。
  - **热上限温和确认卡片**（默认上下文 ≥ 260K）：在回合末通过 `PostInvocation` 静默注入不占模型上下文的提醒卡片（不自动打断、不模拟按键敲 `/compact`），等待你点击侧边栏按钮或在对话中回复「确认交接」后再换窗。
  - **入库门禁 + 自动归档（`archive` 替代 `delete`）**：默认仅在旧会话已确认入库 Context Vault 且新会话产生首轮回复后自动归档旧窗口，保持左侧栏整洁；严禁自动删除，Vault 服务离线时自动降级本地摘要并强制保留旧窗（`keep`）。
  - **右上角极简实时侧边栏（`SIDECAR_UI_ENTRYPOINT_AUX_PANE`）**：实时展示当前会话上下文水位、单步缓存命中率与缓存重置突降告警、闲置计时、5h 额度窗口、当前项目活跃记忆与待办，支持一键确认交接与阈值配置。
  - **内置交互 Skill（`vault-handoff`）**：支持在对话中直接说「确认交接 / 立即换窗 / 查看缓存状态 / 修改阈值」。
- **Context Vault 本地服务扩展（`tools/cv_server_continuity.py`）**：
  - 新增 `POST /handoff/agy-auto`（轻量增量入库 + 按 `workspace_paths` 自动匹配项目生成交接包，未匹配时平滑退化为会话摘要）与 `GET /agy/pane-state`（单次聚合项目待办/记忆与 5h 额度）。
- **CLI 一键安装管理（`tools/cv.py` / `tools/cv_ops.py`）**：
  - 新增 `cv agy-plugin install | status | uninstall`，一键安装到 `~/.gemini/config/plugins/context-vault-agy/` 并固化 Python 解释器绝对路径，不修改用户 `~/.gemini/config/config.json`。
- **架构边界与验证**：
  - Antigravity 私有 RPC 与 Hook/Sidecar 逻辑严格隔离在 `plugins/context-vault-agy/` 中，`tools/` 主库保持 100% 厂商中立与零第三方依赖；
  - 新增 `tests/test_agy_auto_plugin.py` 完整隔离单元与端到端闭环测试。

## 致谢

`plugins/context-vault-agy/` 的 Hook + Sidecar Bridge 触发架构与部分防误触发护栏思路参考了 MIT 协议开源项目 [`xiaobang1010/agy-auto-context`](https://github.com/xiaobang1010/agy-auto-context)。

## 下载与校验

- Windows 免装 Python 单文件托盘版：`ContextVault.exe`（17.90 MiB / 18,773,250 字节）
  - SHA-256：`a504c1e4c0ab75d9800c624b0c237455beee293da5104cf7f6768e926ebd9ad4`
- Python Wheel 离线安装包：`context_vault-0.21.0-py3-none-any.whl`（736.0 KiB / 753,714 字节）
  - SHA-256：`9bc0fb0f0089e46974648a001ec261579dce25abc7b4f06192dfb9e95ff3f2d3`
