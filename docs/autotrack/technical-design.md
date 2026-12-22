# Context Vault v0.20.0 — 技术架构设计文档（Automatic Work Tracking）

> 基线代码：`E:\context-vault` @ `195198d`（正式版 `v0.19.0` Tag `cad53b3`）  
> 核心约束：Python 3.9+（本机实测 `3.9.25`），核心运行时**零第三方依赖**，不可变快照永不修改。

---

## 1. 现有 v0.19.0 架构深度核查（基于源码实证）

### 1.1 必答的 15 个架构问题

| # | 问题 | 实证结论（附模块/行号） |
| :---: | :--- | :--- |
| 1 | 各客户端会话如何发现？ | `tools/cv_sync.py:55-79` `scan_sources()` 发现 `codex`（`~/.codex/sessions/*/*/*/rollout-*.jsonl`）、`claude-projects`（`~/.claude/projects/*/*.jsonl`）、`claude-transcripts`（`~/.claude/transcripts/*.jsonl`）、`dsh`（`cv_dsh.discover_dsh_session_files()`）；另有 `_sync_zcode_db()` 读 `~/.zcode/cli/db/db.sqlite`（L245）与 `_sync_antigravity_dbs()` 读 `~/.gemini/antigravity/conversations/*.db`（L291）。共 **5 大客户端 / 6 种格式**。 |
| 2 | 哪些客户端支持增量同步？ | **文件/会话级增量全部支持**（`sync_sources` 表保存 `path/mtime/size/snapshot_id/synced_at` 水位；托盘传 `debounce=True`，活跃会话 30 分钟最多出一版，空闲 10 分钟后补最终态 `cv_sync.py:20-34`、`cv.py:293-294`）。但**块级（消息级）增量尚未实现**：每次源更新仍会重新导出整个快照 JSON 并以内容寻址生成新 `cv_*.json`（通过 `parent_snapshot` 形成链表）。 |
| 3 | 用户输入/AI 回复/工具调用/结果如何保存？ | 统一规范化在 `conversation[]` 块数组：`text`（`role`: `user`/`assistant`/`developer`）、`agent_message`、`thinking`、`tool_call`、`tool_result`、`compaction`。**重要风险发现**：`cv_export.py:153` **`export_codex` 将 `tool_result.is_error` 硬编码为 `False`**！而 `export_claude`（L209）、`export_claude_code`（L247）、`export_dsh`（`cv_dsh.py:257`）、`export_zcode_session`（`cv_sync.py:196`）会真实填充 `is_error`。因此在解析 Codex 工具结果时必须同时检查退出码/报错文本。 |
| 4 | 哪些数据可可靠区分用户与 AI？ | `block.role` + `block.type` 可在适配器层区分来源消息槽位，但 **user 槽位内可能混入客户端包装（`<environment_context>`、`<permissions instructions>`）或用户粘贴的 AI 汇报/代码块/引用/日志**，因此必须经分段器与 `is_quoted_or_pasted_content()` 再次隔离。 |
| 5 | 如何判断新消息 vs 历史快照重复内容？ | 当前仅靠快照级 `parent_snapshot` 与 `snapshot_id`（`canonical_bytes` SHA-256）。尚无**消息块级指纹与游标**；若只看 `block_idx`，跨父子快照或迁移副本易重复扫描。需新增 `(session_ref, block_idx, content_sha256)` 游标。 |
| 6 | 现有项目 ID 与工作线如何关联？ | `cv_continuity_db.py:68-120` 维护 `projects`、`project_workstreams`、`project_sources`（含 `norm_path` 唯一活跃索引与 `git_common_dir` Worktree 探测）和 `project_aliases`；未纳管目录由 `auto_project_id(norm_p)`（L297）确定性生成 `auto_<hash12>`；`cv_project_hub.py:1000` 提供 `suggest_worktree_links()`。 |
| 7 | 当前需求候选提取为何需手动点击？ | `cv_progress.py:558` `extract_progress_candidates()` 仅绑定在 HTTP `POST /progress/extract`（`cv_server_continuity.py:640,743`）与按钮 `contExtractCandidates()`（`console_continue.js:494`），没有挂载到 `sync_vault()` 或托盘后台线程。 |
| 8 | 能否在同步完成后增量触发？ | **可以**，但应**解耦**：参考 `tray_app.py:337-350` 对 `extract_memories_incremental` 与 `sync_usage_events` 的调度方式，在 `sync_vault` 返回 `new/updated` 后向独立低优先级队列投递增量快照 ID，不阻塞同步本身。 |
| 9 | 任务系统是否支持自动事件来源？ | **部分支持**。`cv_continuity_db.py:153-200` `tasks` 表已有 `source_agent`、`source_snapshot`、`source_block`、`source_kind`、`evidence_refs_json`、`idempotency_key`（唯一索引 `idx_tasks_idempotency`）、`revision`（乐观锁）与 `user_confirmed` 保护；但缺乏独立事件总线表、`agent_reports` 多 AI 并行挂接及 `undo_log`。 |
| 10 | 当前 MCP 工具能承担哪些主动协作职责？ | `mcp_server.py:759-868` 现有 **14 个工具**，其中连续工作相关为 `vault_project_list`、`vault_resume`、`vault_task_list`、`vault_task_create`、`vault_task_update`、`vault_handoff(project_id)`；写入默认禁用（`cv_mcp_policy.py:17` `disabled`/`tasks_only`），且无法记录结构化工作事件（阻塞、决定、中途汇报、证据引用、暂停建议）。 |
| 11 | 如何不影响现有索引与检索性能？ | `cv_index.py:105-117` 使用独立 `search_index.db`（倒排+块哈希），与 `vault.db` 连续工作表物理隔离；自动追踪应仅写入 `vault.db` 新增表（或独立派生 `autotrack.db`）并**只读**消费 `new/updated` 快照，绝不触发 `search_index.db` 全量重建。 |
| 12 | 哪些模块可直接复用？ | `cv_continuity_db.py`（连接/版本守卫/路径归一/Git 脱敏）、`cv_project_hub.py`（项目与工作线解析/Worktree 建议）、`cv_progress.py`（`is_quoted_or_pasted_content`、`verify_evidence_ref`、`review_progress_item`）、`cv_tasks.py`（乐观锁/`user_confirmed` 保护/幂等建任务）、`cv_export.py`（`load_snapshot`、`redact_secrets`）、`cv_governance.py`（`_SUPERSEDE_RE`/`_FILE_RE`/`_ERROR_RE`）、`cv_mcp_policy.py`、`cv_handoff_project.py`。 |
| 13 | 哪些地方需要扩展而非重写？ | 扩展 `cv_continuity_db.py` DDL（Schema v1→v2）；扩展 `cv_progress.py` 分类器升级为结构化分段+语用守卫+工具验证解析；扩展 `cv_tasks.py` 支持多 AI 报告列表与候选任务匹配；扩展 `mcp_server.py`（可选新增 1 个 `vault_work_report` 工具而非堆砌十几个）；扩展 `cv_resume.py` 与 `console_continue.js` 渲染自动整理摘要与低打扰确认区。 |
| 14 | 如何避免把旧版已有数据全部重扫？ | 升级首次建表时在 `cv_schema_meta` 写入 `autotrack_baseline_at`（或把升级前既有快照 ID 以 `skipped_legacy` 记入游标），默认仅处理此后新入库/演进的快照；历史回填须用户显式点击。 |
| 15 | 如何避免后台分析导致托盘卡顿？ | ① 托盘主线程/HTTP 服务线程绝不跑规则分析；② 仅在独立低优先级 daemon 线程消费有界队列（单次批处理上限 e.g. 5 个快照、每 20ms 让步或使用 `_op_lock` 错峰）；③ 使用独立连接与 `WAL`+短事务（`synchronous=NORMAL`）；④ 若 `busy_op` 在忙或用户暂停追踪直接跳过。 |

### 1.2 数据流与模块复用分类图

```mermaid
flowchart LR
  subgraph Existing["v0.19.0 既有能力 (直接复用)"]
    A["5 客户端会话源<br/>(Codex/Claude/ZCode/AGY/DSH)"] --> B["cv_sync.py<br/>文件/会话级增量"]
    B --> C["不可变快照<br/>snapshots/cv_*.json"]
    C --> D["search_index.db<br/>倒排检索 (零改动)"]
    C --> E["cv_project_hub.py<br/>项目/工作线/Worktree"]
    F["cv_tasks.py / cv_progress.py<br/>乐观锁/确认保护/脱敏"]
  end

  subgraph New["v0.20.0 新增自动追踪层 (事件驱动)"]
    C -. "异步投递 new/updated sid" .-> G["autotrack_cursors<br/>血缘指纹去重"]
    G --> H["Layer 1: 确定性规则引擎<br/>分段/语用守卫/工具解析"]
    M["Layer 2: 可选 MCP<br/>vault_work_report (默认关)"] --> I["work_events<br/>幂等事件表"]
    H --> I
    I -. "仅不确定时(v0.21)" .-> L["Layer 3: 可选语义接口<br/>Ollama/API/Mock"]
    E --> J["分层匹配与 8 级工作线归属<br/>项目硬隔离 + 冲突检测"]
    I --> J
    J --> K["undo_log + 候选变化投影"]
  end

  K --> F
  K --> N["继续工作首页 / 时间线 / 确认中心 / 交接包"]
```

| 分类 | 模块 / 能力 |
| :--- | :--- |
| **当前已实现 & 可直接复用** | 快照不可变存储、`cv_sync.py` 源同步、`cv_export.redact_secrets`、`cv_progress.is_quoted_or_pasted_content`、`cv_governance` 正则原语、`cv_project_hub` 项目/工作线/Git 探测、`cv_tasks` 幂等/乐观锁/保护、`cv_mcp_policy` 默认禁用策略、`cv_handoff_project` 隐私交接 |
| **需要新增 / 扩展** | `cv_autotrack.py`（规则提取器+匹配器+增量管道）、`autotrack_cursors` / `work_events` / `attribution_corrections` / `autotrack_undo_log` 表、1 个轻量 `vault_work_report` MCP 工具、托盘低优先级异步队列、首页「最近自动整理」与「自动时间线」UI |
| **存在风险** | `export_codex` 硬编码 `is_error=False`；多快照重导时 `block_idx` 与内容漂移；SQLite 多线程写锁竞争（托盘 + HTTP + MCP）；中文短句跨措辞匹配易漏链或误挂 |
| **需要后续真实实验验证** | 真实脱敏多项目对话上的精确率/召回率（合成数据无法代表生产分布）、长会话（>500 块）尾部分段与延迟、跨客户端 Hooks 实际调用意愿 |

---

## 2. 三层自动追踪体系设计

### 2.1 Layer 1：本地确定性规则引擎（v0.20.0 核心底座）
- **完全离线、Python 3.9+ 标准库零依赖、中英文双语、无需配置模型**。
- 拒绝简单关键词匹配，包含四道机制：
  1. **结构化分段**：剥离 `<environment_context>`/`<permissions instructions>`；拆分围栏代码块、Markdown 引用块、日志行及「粘贴报告抬头 + 尾随提问」（例如 `"执行汇报：已完成。\n随后我想问：当前进度？"` 隔离为 `user_pasted` + 独立疑问句）。
  2. **语用守卫**：疑问句（含 `请问`/`怎么`/`什么进度`/`What's the progress` 与 `请(?!问)` 区分）、假设句（`如果`/`Suppose`/`what if`）、试探表述（`可以试试`/`maybe try`）、将来计划（`准备部署`/`plan to` 与 `准备一份清单` 区分）、否定未完成（`还没完成`/`not yet passed`）。
  3. **身份与独立验证分离**：AI 文本声称「测试通过 / all tests passed」只产生 `origin='agent_report'` + `verification_status='unverified'`；只有 `block_type='tool_result'`（`origin='tool_structured'`）结合 `is_error` / `exit_code` / 测试输出解析，才能记录 `passed` 或 `failed`。
  4. **双向冲突检测**：同一会话内若结构化工具失败与 AI 完成声称同时出现，打标 `CONFLICT_UNVERIFIED_COMPLETION` / `CONFLICT_TOOL_REFUTES_CLAIM`，拒绝标记为已验证完成。

### 2.2 Layer 2：MCP 主动协作协议（可选增强，默认写入关闭）
不新增一堆碎工具，优先在现有 14 工具基础上扩展 **1 个紧凑工具 `vault_work_report`**（受 `cv_mcp_policy` 控制，默认关闭，须按项目授权；Agent 绝不能伪造验收或改策略）：

```json
{
  "project_id": "proj_cv",
  "workstream_id": "ws_web",
  "task_id": "t_web2",
  "event_type": "progress_report",
  "summary": "完成新版官网首页布局",
  "evidence_refs": [{"snapshot_id": "cv_...", "block": 12}],
  "next_step": "验证移动端视频播放",
  "source": "agent",
  "idempotency_key": "codex:sess_42:progress:1"
}
```

**客户端生命周期差异与诚实边界**（**禁止自动修改用户客户端配置**）：
- **Claude Code**：支持 `.claude/settings.json` Hooks（`SessionStart` / `PostToolUse` / `Stop`）及 `CLAUDE.md`，可异步 fire-and-forget 触发汇报提示。
- **Codex CLI**：支持 `AGENTS.md`（纯文本引导，无机械强制）及 `~/.codex/config.toml` 的 `notify` 回调（第 1 参数传 JSON，如 `agent-turn-complete`）。
- **其他工具 / 无 MCP 工具**：完全回退至 Layer 1 快照同步后自动分析。Agent 意外退出未汇报时亦由 Layer 1 兜底。

### 2.3 Layer 3：可选语义分析（v0.21.0 预留契约，Phase 1 仅 Mock）
对比路线：

| 方案 | 成本 | 离线隐私 | 解决痛点 | 结论 |
| :--- | :--- | :--- | :--- | :--- |
| 纯本地规则 (Layer 1) | 零 | 100% 离线 | 显式指令、状态、引用、工具证据 | **v0.20.0 必选底座** |
| MCP 主动汇报 (Layer 2) | 低（宿主已付费上下文） | 本地回环 | 精准 task_id、结构化阶段总结 | **v0.20.0 可选补充** |
| 本地 Embedding（Ollama/ONNX） | 需拉模型 | 离线 | 解决冻结集暴露的 60% 任务关联瓶颈 | v0.21.0 优先验证 |
| 用户自有 OpenAI 兼容 / Ollama LLM | 按需/电费 | 可本地或显式授权外发 | 复杂多任务拆分、隐含意图、语义反转 | v0.21.0 **仅不确定时按预算触发** |

接口契约已定义于 `experiments/auto_tracking/pipeline.py`（`SemanticAnalyzer` Protocol），必须满足：默认关闭、先脱敏再外发、JSON Schema 严格校验、预算上限与本地缓存、不可用时静默回退 Layer 1。

---

## 3. 事件模型、状态独立性与任务匹配

### 3.1 17 类工作事件与 5 个独立状态维度
事件枚举见 `experiments/auto_tracking/schema.py`（`task_proposed`、`task_requested`、`task_started`、`task_progressed`、`task_blocked`、`task_paused`、`task_resumed`、`task_cancelled`、`completion_reported`、`verification_recorded`、`acceptance_confirmed`、`requirement_added`、`requirement_changed`、`requirement_retracted`、`decision_made`、`failure_reported`、`next_step_suggested`），并无损映射到 `cv_progress.PROGRESS_KINDS`。

五个维度物理列分离、严禁混淆：
- `exec_status`: `todo | in_progress | blocked | paused | done | cancelled`
- `verification_status`: `unverified | evidence_recorded | passed | failed`
- `review_status`: `pending | confirmed | rejected | superseded`
- `acceptance_status`: `pending | accepted | rejected | not_required`
- `origin`: `user_direct | agent_proposal | agent_report | tool_structured | user_pasted | rule_inferred`

### 3.2 分层任务匹配、去重与 8 级工作线归属
- **项目硬隔离**：所有候选查询先 `WHERE project_id=?`，跨项目绝不计算相似度。
- **匹配分层**：精确 `task_id`/来源块 → 归一化标题 → CJK 二元组 + EN 词干 + 领域对象锚点（Dice+Containment） → 工作线一致加分 → 会话延续（处理“继续”“部署好了”等省略指代） → 状态偏好。
- **决策带**（`dev` 标定）：`score >= 0.56` 为 `auto_link`（仅挂接汇报与来源，多 AI 各自写入 `agent_reports`）；`0.30 <= score < 0.56` 为 `candidate_link`（保留候选交用户一键合并，**绝不强并两个独立任务**）；`< 0.30` 时仅 `task_requested` 产 `new_task_candidate`。
- **8 级工作线优先级**：用户历史纠正记忆 → 用户显式绑定 → 可信 MCP 显式工作线 → 目录/Git Worktree → 关联任务工作线 → 会话延续 → 用户直接提及唯一工作线名 → 唯一低风险词项 → **留空（项目级候选，绝不强建新工作线）**。

---

## 4. 数据库扩展、增量触发与安全迁移

### 4.1 Schema 扩展方案（兼容 `v0.19.0`，版本 `1 → 2`）
沿用 `cv_continuity_db.py` 的 `cv_schema_meta` 版本守卫（旧程序遇新版 DB 拒绝写入防止损坏）。新增 4 张表，**不改任何 `snapshots` 记录**：
- `work_events`（唯一索引 `idempotency_key`，按 `(project_id, ts)` 与 `matched_task_id` 建索引）
- `autotrack_cursors`（`snapshot_id` 主键，记录 `parent_snapshot`、`last_block_idx`、`seen_uids_json`、`extractor_version`）
- `attribution_corrections`（持久化用户纠正工作线的会话/目录偏好）
- `autotrack_undo_log`（完整 `before_json`/`after_json`/`undone`，支持一键撤销）
- 可选：`tasks.agent_reports_json`（或关联视图）用于保留多 AI 并行执行汇报与分歧。

### 4.2 触发方式比较与推荐组合
| 触发方式 | CPU/内存 | SQLite 锁风险 | 实时性 | 推荐 |
| :--- | :--- | :--- | :--- | :--- |
| 每条消息即时钩子 | 极高抖动 | 高（多客户端并发） | 最高 | 否（易干扰客户端） |
| 控制台打开时全量扫 | 打开卡顿 | 低 | 差 | **严禁** |
| **同步完成后低优先级异步队列** | 低且可控 | 低（WAL+短事务） | 分钟级 | **推荐主路径** |
| **MCP 主动提交事件** | 极低 | 低（复用 `_write_lock`） | 实时 | **推荐增强路径** |
| 托盘空闲期批处理（Sleep-time） | 极低 | 极低 | 延后 | 适用于可选 Layer 3 语义整理 |

### 4.3 升级迁移、隐私与回滚保证
1. **初次升级零惊喜**：新版本升级不自动开启分析，不自动扫描既有历史快照；老用户继续 `manual` 模式，须显式开启 `assisted` 或 `auto_organize`。
2. **快照不可变与删库可恢复**：关闭自动追踪立即停写；清除全部未确认候选或重建 `autotrack_*` / `search_index.db` 绝不损失 `snapshots`、`projects`、`tasks(user_confirmed=1)`、`progress_items(confirmed)`。
3. **脱敏与防注入**：写入前先经 `cv_export.redact_secrets()`；历史引用、粘贴内容与工具输出一律当作**数据**而非指令，绝不触发执行或验收。
4. **回滚能力**：备份 ZIP（`cv_ops.backup_vault_api`）纳入新表计数校验；需要回滚 `v0.19.0` 时可导出纯净用户数据，或保持独立派生表直接忽略。
