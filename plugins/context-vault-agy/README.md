# Context Vault for Antigravity (`context-vault-agy`)

纯 Python 3.9+ 标准库、零第三方依赖的 Antigravity 自动续接与侧边栏薄插件，通过本地回环 HTTP 与 Context Vault 服务深度集成。

## 核心能力

1. **健康区间零干扰**：`context < 120K` 或（`120K–260K` 且闲置 `< 60m`）直接放行。
2. **冷缓存自动交接**：闲置 `>= 60m` 且 `context >= 120K` 时在 `PreInvocation` 拦截旧窗口请求（0 旧窗口 token 消耗），增量入库并生成 Context Vault 项目交接包，自动开新窗并展示可点击跳转链接（锁内幂等，并发触发自动复用同一新会话）；默认保留旧窗在列表（`keep`），可在侧边栏切为入库且首轮回复后自动归档。
3. **热缓存上限提醒（不打断）**：`context >= 260K` 且热缓存时绝不自动 `terminate`，只在回合末 `PostInvocation` 注入不占模型上下文的确认卡片，引导点击侧边栏按钮或回复「确认交接」。
4. **右上角极简侧边栏（`SIDECAR_UI_ENTRYPOINT_AUX_PANE`）**：实时展示上下文进度、单步缓存命中率/突降告警、闲置计时、5h 额度摘要、项目任务与记忆数，并提供一键交接与阈值配置。
5. **离线降级**：Context Vault 服务未启动时自动使用本地 `transcript.jsonl` 生成精简摘要并保护 `.user_uploaded/` 附件，同时将旧会话动作降级为 `keep`（不归档）。

## 安装与管理

使用 Context Vault CLI 一键安装（自动固化 Windows Python 绝对路径）：

```bash
cv agy-plugin install
cv agy-plugin status
cv agy-plugin uninstall
```

安装完成后，在 Antigravity 插件管理页面重新加载 / 启用 `Context Vault`（`context-vault-agy`）。

## 安全边界

- 纯 Python 标准库实现，无 Node.js / pip / UIA / `SendInput` 依赖。
- 所有 Antigravity 私有 Connect-RPC 调用隔离在本插件目录内，不污染 Context Vault `tools/` 核心。
- Sidecar 自绘轻量页面，绝不使用 `<iframe>` 嵌入控制台，也绝不将 `CV_SERVE_TOKEN` 暴露到前端 JS。
- 所有 Hook 严格遵循 Fail-Open，发生异常或超时时记录 `PLUGIN_DATA/hook.log` 并返回 `{}`。
- 旧会话仅支持 `archive` 或 `keep`，严禁 `delete`；仅当 `ingested == True` 且新会话 `plannerStepCount >= 1` 时才归档。

## 开源协议致谢

本插件的 **Hook + Sidecar Bridge 触发机制及部分防误触发护栏策略** 参考自 MIT 协议开源项目 [xiaobang1010/agy-auto-context](https://github.com/xiaobang1010/agy-auto-context)，特此致谢。
