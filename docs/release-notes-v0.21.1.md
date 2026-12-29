# Context Vault v0.21.1 — Antigravity 2.0 精确账本直采与侧边栏体验升级

> 发布版本：Context Vault v0.21.1（纯 Python 3.9+ 标准库、零第三方依赖）

## 核心升级

- **Antigravity 2.0 账本精确直采（告别「估算 / 输出 0」）**：
  - [cv_ledger_collect.py](tools/cv_ledger_collect.py) 优先直接采集 `~/.gemini/antigravity/brain/<id>/.system_generated/logs/transcript.jsonl` 中的官方逐调用 `input_tokens`、`output_tokens`、`cache_read_tokens`、`model` 与 `created_at`（`is_estimated=0`），`CHECKPOINT` 自动继承当前模型名；
  - 新增一次性安全迁移 `agv_transcript_exact_v1`，升级后自动清理旧 `blob_bytes/4` 估算垃圾行并全量重采为精确记录；
  - [cv_ledger.py](tools/cv_ledger.py) 计算窗口 `cache_hit_rate` 时优先仅基于精确事件统计，避免无缓存字段的遗留估算事件拉低真实命中率。
- **Antigravity 侧边栏与自动续接插件全面打磨**：
  - **品牌矢量图标**：新增官方红黑保险库 SVG 图标（`plugins/context-vault-agy/assets/logo.svg`）并补齐 `plugin.json` 元数据；
  - **高对比度双栏自适应 UI + 512K 真实窗口进度条**：独立命名空间 `--cv-*` 彻底避免宿主 `theme-change` 的 `--muted` 背景变量覆盖文字色导致灰字不可见；宽屏自动双栏、窄栏单列零裁切；进度条改为 512K 窗口刻度 + 260K 提醒线，拆分展示「Antigravity 近 5 小时（含输出与独立命中率）」与「全端近 5 小时合计」，并补齐全量白话文案与折叠策略抽屉；
  - **热上限提醒补齐 & 自动项目回退匹配**：在 `PreInvocation` 补齐非打断热上限提醒卡片（共享同桶冷却去重），解决纯文本尾轮不触发 `PostInvocation` 的漏提问题；工作区匹配在未手动建档时按精确路径回退匹配已有记忆/任务的自动项目。
- **工程与 CI 修复**：
  - [test_release_smoke.py](tests/test_release_smoke.py) 改为动态读取 `cv.VERSION`，避免后续发版触发硬编码版本断言失败。

## 下载与校验

- Windows 免装 Python 单文件托盘版：`ContextVault.exe`（17.90 MiB / 18,774,360 字节）
  - SHA-256：`0a0a6eed3e8338ebcc2613e2927adae0ba1c75d44b64320e11cbdab6ab62ba69`
- Python Wheel 离线安装包：`context_vault-0.21.1-py3-none-any.whl`（737.8 KiB / 755,472 字节）
  - SHA-256：`305c4588373752a9e6dbb0a0700534e4db57addc689b216e6db87f0e3fad6ce9`
