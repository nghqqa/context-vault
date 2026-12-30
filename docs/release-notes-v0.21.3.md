# Context Vault v0.21.3 — 防串项目匹配、当前会话优先续接包与冷缓存实测校准

> 发布版本：Context Vault v0.21.3（纯 Python 3.9+ 标准库、零第三方依赖）

## 核心修复与改进

- **通用非项目目录防串注修复（P0）**：
  - `tools/cv_server_continuity.py` 新增 `_is_generic_workspace_path()`，识别 `Downloads`、`Desktop`、`Documents`、主目录、盘符根、UNC 共享根及系统临时目录（含中文系统目录名），禁止未建档 `auto_cwd` 虚拟项目在这些通用目录下回退匹配并跨会话串注无关历史记忆（手动建档项目不受影响）；
  - `/handoff/agy-auto` 与 `/agy/pane-state` 补充 `project_is_auto` / `is_auto`，插件卡片与侧边栏如实区分「**已命中项目**」与「**按目录匹配（未建档）**」。
- **重构 `project_handoff` 主次预算分配与文件动作追踪（P1）**：
  - `_parse_agy_transcript_summary()` 改为按**最近访问顺序**去重并附带轻量动作标记（`读` / `改` / `写` / `操作`），避免早期无关文件挤掉最新改动；
  - 有 transcript 时交接包拆分为**主槽（~70% 预算前置：当前会话元信息、近期文件动作、动态裁剪的最近对话摘要、附件）+ 辅槽（~30% 预算封顶：复用原生 `build_project_handoff`，设 `include_unverified=False` 并仅取 `goal`/`constraints`/`decisions`/`blockers_and_pending`/`open_tasks`）**；无 transcript 时向后兼容回退为纯项目交接包；
  - 使用 `cv_core.estimate_text_tokens` / `truncate_to_tokens` 约束总长度，并消除 `current_user_input` 在 `handoff_markdown` 与 `continuation_prompt` 中重复拼接。
- **基于本机 520 会话实测校准冷缓存默认阈值**：
  - 基于 520 份 `transcript.jsonl`（31,237 条 `PLANNER_RESPONSE`，上下文 `≥100K`）实测归零率（`60–90m` 达 `80.8%` / 同模型 `82.2%`，首轮 prompt 中位数 `15.7K`），将 `coldIdleMinutes` 对齐为 **`60`**、`coldMinContextK` 对齐为 **`120`**；
  - 统一 `config.py`、`policy.py`、`sidecar_ui.py` 三处默认值与回退值（清理 UI 中残留的 `?? 45` / `|| 45` / `|| 90`），同步更新插件说明文档。

## 下载与校验

- Windows 免装 Python 单文件托盘版：`ContextVault.exe`（17.91 MiB / 18,778,289 字节）
  - SHA-256：`418cad8e2fc2fd57d51e207bce76fe81b5892ad4a4815cdbe6aa992e490018a2`
- Python Wheel 离线安装包：`context_vault-0.21.3-py3-none-any.whl`（740.6 KiB / 758,372 字节）
  - SHA-256：`82dfc59301ba4110c9c5de3c99e6d1c1b52dc660f3bc479f1bdbeb7af038082b`
