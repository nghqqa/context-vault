---
name: vault-handoff
description: 处理用户的“确认交接”、“立即换窗”、“查看 Context Vault 缓存状态”、“修改阈值”等请求，通过本地 Context Vault Sidecar Bridge 安全执行交接、查询实时状态或更新配置。
---

# Context Vault 自动续接与状态管理

当用户提出以下意图时使用本 Skill：
- **确认交接 / 立即换窗**（例如热缓存上限提醒卡片后回复「确认交接」）
- **查看 Context Vault 缓存命中率 / 上下文水位 / 5h 额度**
- **修改冷缓存或热上限阈值、旧会话归档策略（`archive` / `keep`）**

## 定位 Sidecar Bridge

Sidecar 运行信息保存在 `$PLUGIN_DATA/bridge.json`（默认优先查找 `~/.gemini/antigravity/plugin_data/context-vault-agy/bridge.json`，其次 `~/.gemini/plugin-data/context-vault-agy/bridge.json`）。

字段：
- `url`: 本地监听地址（如 `http://127.0.0.1:49152`）
- `bridgeToken`: 仅用于本机鉴权的 `X-Bridge-Token` 请求头

> **安全边界**：绝不将 `bridgeToken` 或 `CV_SERVE_TOKEN` 打印到公开报告；`oldSessionAction` 仅支持 `archive` 或 `keep`，严禁设置为 `delete`。

## 执行操作（纯 Python 标准库示例）

### 1. 确认交接并开新窗
```python
import json, os, urllib.request
from pathlib import Path

def _find_bridge():
    cands = [
        Path(os.environ["PLUGIN_DATA"]) if os.environ.get("PLUGIN_DATA") else None,
        Path.home() / ".gemini" / "antigravity" / "plugin_data" / "context-vault-agy",
        Path.home() / ".gemini" / "plugin-data" / "context-vault-agy",
    ]
    for d in cands:
        if d and (d / "bridge.json").is_file():
            return json.loads((d / "bridge.json").read_text(encoding="utf-8"))
    raise FileNotFoundError("bridge.json not found")

b = _find_bridge()
payload = {
    "conversationId": "<当前会话ID>",
    "workspacePaths": ["<当前工作区路径>"],
    "transcriptPath": "<transcript.jsonl路径>",
    "triggerType": "hot_confirmed",
}
req = urllib.request.Request(
    b["url"] + "/api/handoff",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json", "X-Bridge-Token": b["bridgeToken"]},
    method="POST",
)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
print(opener.open(req, timeout=35).read().decode("utf-8"))
```
成功后，将返回的 `[进入新会话](conversation://<newConversationId>)` 可点击链接展示给用户；若返回 `autoInjectPending: true`（默认保缓存模式），提示用户点进新对话后直接发问题或回复「继续」即可自动带入完整记忆（无需复制粘贴，第 2 轮缓存不重置）。

### 2. 查看缓存状态
向 `GET {url}/api/state?cwd=<工作区>&conversation_id=<会话ID>&transcript_path=<路径>` 发送请求（携带 `X-Bridge-Token`），简要汇总：
- 当前上下文大小与热上限阈值
- 实时单步缓存命中率与是否发生缓存重置
- 闲置计时、5h 额度摘要、匹配项目的记忆/待办/阻塞数

### 3. 修改阈值或开关
向 `POST {url}/api/config` 发送 JSON（携带 `X-Bridge-Token`）：
- `enabled` (`bool`)
- `coldAutoEnabled` (`bool`), `coldIdleMinutes` (`1..1440`), `coldMinContextK` (`10..2000`)
- `hotReminderEnabled` (`bool`), `hotMaxContextK` (`20..4000`)
- `oldSessionAction` (`"archive"` | `"keep"`)
- `handoffLaunchMode` (`"hook_inject"` 默认保缓存首轮自动注入 | `"legacy_direct"` 兼容直发首轮)
