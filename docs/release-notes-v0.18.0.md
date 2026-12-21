# Context Vault v0.18.0

**找回解决方案，而不只是找到过去的对话**（Find the fix, not just the conversation）。

这次版本在保持本地优先、快照不可变、源会话只读与 Python 3.9+ 纯标准库零第三方依赖的前提下，将 AML 工程证据检索引擎全面产品化到普通用户日常使用的 CLI、MCP 与 Web 控制台，同时保留增量索引尾块持久化、重复块归属一致性、AML 隔离契约与 v0.17.1 全部既有能力。

## 核心升级

### 1. 通用工程证据检索引擎（全面接入普通用户入口）

- **统一解耦服务（`tools/cv_evidence_service.py`）**：把消息级候选召回与相邻证据组装从 AML 适配器解耦，CLI / MCP / Web / 交接包与 AML 共用同一内核（不创建 AML 请求表、不改写原始快照、零第三方依赖）。
- **截断前作用域过滤**：`VaultIndex.block_hits()` 与 `ColdRanker.block_hits()` 在候选池截断前执行 `project` / `agent` / `since` 过滤，防止其他项目高分记录挤掉当前目标项目证据；同名不同完整路径按归一化全路径精确隔离。
- **CLI（`cv evidence` / `cv handoff`）**：支持 `text` / `markdown` / `json` 输出、`--project` / `--agent` / `--since` / `--limit` / `--budget-tokens` / `--include-memories` / `--redact` 与防静默覆盖 `--output`（需 `--force` 覆盖）；`cv handoff --query` 与 `--id` 互斥。
- **MCP（新增第 9 个工具 `vault_evidence`）**：提供热服务调用、旧服务 404 冷回退、401/403 鉴权失败拒绝绕过及 128 KiB 输出上限（避免无提示截断）；`vault_handoff` 新增可选 `query` 参数（与 `id` 互斥）按任务跨会话生成交接包。
- **Web 控制台深度检索**：在「快照资产」内直接切换 **普通搜索 / 深度检索**，提供项目/Agent/时间/预算（`1K–8K`）筛选、过期响应防护、角色分层证据卡片（中性标签、无假置信度）、长工具输出折叠与固定高度滚动、点击「查看来源」跳入阅读器并高亮命中块（关闭后保留搜索与勾选状态）、可选正则脱敏复制/浏览器原生 Markdown 下载，以及**任务交接包预览弹窗**（严格区分「基于已选证据生成」与「按当前任务重新检索生成」）。

### 2. 增量索引与写入性能（`INDEX_VER 6 → 7`）

- `tools/cv_index.py` 引入**主块 + 追加尾块（`term_tail`）**持久化结构：增量新增已知快照时不再重写整条 posting 表，并减少重复目录扫描与重复记忆重算。
- 改善重复块归属在增量写入、进程重启与完整重建之间的一致性（按演进链顺序迁移归属）。
- 新增写入快路径、尾块合并与重启一致性专项回归测试。

### 3. AML 接口契约与竞赛配置档

- 独立 `cv-aml` 服务与 `cv serve` 挂载的 `/aml/*` 路由共享同一协议层（`tools/aml_protocol.py` + `tools/aml_adapter.py`），支持严格字段校验、`request_id` 幂等重放与 `409 Conflict`、重启安全的 `user_id` 租户隔离及 `Token` / `Bearer` / `X-Api-Key` 鉴权。
- 独立配置档 `competition/aml/profiles/coding.json` 与 `local.json` 明确钉住竞赛参数，默认关闭外部语义端点、规则记忆投票、治理重排与弃答开关，并拒绝把个人主库用作评测数据目录。
- 新增 `.dockerignore` 收敛 `Dockerfile.aml` 构建上下文。

### 4. 可复现代理评测体系与工程保障

- 新增 `benchmarks/aml_bench/` 本地 Coding Memory 代理评测（合成语料、L1/L2/L3 三层指标、防泄漏校验、语料配置指纹与原子缓存失效修复）。
- 新增 `tests/_isolation.py` 测试环境隔离辅助模块并接入关键子进程 CLI 冒烟；隔离构建与隔离 EXE 自检现支持：
  - `desktop/build.py --distpath <dir> --workpath <dir> --no-kill --no-regen-ico --no-icon-cache`（不终止正在运行的生产实例）。
  - `ContextVault.exe --check --vault <tmp_abs_path> --port 0`（独立临时库与系统动态空闲端口自检，启动失败绝不回退连接常驻实例）。

## 实测结果与复现（本地合成代理评测）

> **声明**：以下结果来自自建合成工程语料与特定本机硬件（Windows, Python 3.9.25）的**本地代理评测**，**不是 AML 官方比赛成绩或官方 CAMBench 榜单结果**；竞赛配置档（`strategy=evidence`, `item_budget=1024`, `context_budget=512`, `total_budget=2048`, `memory=off`, `govern=off`, `abstain=off`）不等同于普通用户默认 CLI / MCP 检索入口。

| 基准集 / 指标 | Recall@10 | 完整证据率 | 备注 |
|---|---:|---:|---|
| V1 dev (`cv-ev-budget@2048`) | **98.7%** | **97.3%** | 平均约 996.5 tokens |
| V2 dev (`cv-ev-budget@2048`) | **92.7%** | **88.0%** | 平均约 1,055.3 tokens |
| Scale 500 (`cv-ev-budget@2048`) | **89.6%** | **75.0%** | 平均约 1,705.8 tokens |

吞吐参考（合成语料，实际延迟取决于硬件、消息长度与磁盘）：
- 1,000 快照增量 Add P50：约 **40–48 ms**。
- 10,000 快照竞赛档 Search P50：约 **54–73 ms**。

复现入口：

```bash
# 经典 162 题 CodingVault-Bench 消融（~30s）
python benchmarks/run_bench.py

# AML Coding Memory 代理评测（合成语料，dev 划分）
python benchmarks/aml_bench/run_bench.py --split dev

# 独立启动 AML 竞赛档服务与官方口径预检
export CV_AML_TOKEN="<your-token>"
python tools/aml_adapter.py --serve --profile competition/aml/profiles/coding.json
python competition/aml/deployment/smoke_check.py --url http://127.0.0.1:8794 --scheme token
```

## 兼容性与升级注意事项

1. **派生索引升级（`INDEX_VER 6 → 7`）**：
   - 旧 Vault 首次被 v0.18.0 打开时会触发一次派生索引（`search_index.db`）重建，**原始不可变快照与业务表（`vault.db`）无需转换、不受影响**。
   - 合成环境重建耗时参考：1,000 快照约 **0.5 秒**；10,000 快照约 **14–28 秒**（取决于消息长度、CPU 与磁盘 IO）。
2. **AML HTTP 契约变更（`422`）**：
   - 缺少 `user_id` 的 `/aml/*` 请求现在严格返回 **`422 Unprocessable Entity`**，不再回退至个人默认 Vault。旧调用方需补充 `user_id`。
3. **默认策略与竞赛配置差异**：
   - AML 适配器默认检索策略为 `evidence`；第一阶段路径保留为 `legacy`（可通过请求参数或 `CV_AML_STRATEGY=legacy` 对照使用）。
   - `EvidenceConfig` 代码默认为 `total_budget=0`、`memory="boost"`；竞赛配置档 `competition/aml/profiles/coding.json` 与 `local.json` 显式钉住 `total_budget=2048`、`memory="off"`、`govern=false`、`abstain="off"`。

## 已知限制

- **跨语言纯词法召回有限**：中文查询英文历史（或反之）在纯词法路径下召回仍较弱，需后续引入可选稠密语义召回或跨语言桥接。
- **证据不足弃答与复杂多证据预算**：`abstain`（`observe`/`on`）与 `govern` 治理重排在规模语料上尚未证明稳定正收益，默认保持关闭。
- **尚未实现的语义组件**：独立稠密向量召回（当前仅在 BM25 候选池上做可选 RRF 重排）、LLM 记忆抽取/查询改写与独立 Reranker 仍为后续方向。

## 下载与校验

- Windows 免 Python 单文件托盘版：下载本页附件 `ContextVault.exe`（与 `SHA256SUMS.txt`）。
- Python 包：在源码根目录执行 `pip install --no-build-isolation --no-deps .` 或安装本页 Python Wheel（零第三方依赖，Python 3.9+）。
- 校验示例（PowerShell）：

```powershell
Get-FileHash .\ContextVault.exe -Algorithm SHA256
Get-Content .\SHA256SUMS.txt
```

Windows 用户也可在托盘菜单点击「检查更新」，经 SHA-256 校验后自动更新重启。

## English

Context Vault **v0.18.0** (*Find the fix, not just the conversation*) brings the message-level engineering evidence engine to **all ordinary user entry points** via the decoupled `cv_evidence_service.py` — CLI (`cv evidence`, `cv handoff --query`), MCP (new 9th tool `vault_evidence` + task-scoped `vault_handoff(query=...)`), and Web Console (**Deep Search** mode with role-separated cards, folded scrollable logs, source block jump/highlight, optional regex-redacted copy/Markdown export, and task handoff preview) — alongside pre-truncation scoping, incremental tail-chunk inverted indexing (`INDEX_VER 6 → 7`), stronger AML multi-tenant enforcement, and isolated build/self-check tooling. Zero third-party dependencies (44 stdlib modules), immutable snapshots, and all v0.17.1 features preserved.

- **Universal Evidence Retrieval (CLI / MCP / Web / Handoff)**: Shares one deterministic retrieval and formatting service with `project`/`agent`/`since` filtering applied *before* candidate pool truncation, stable snapshot provenance, nested-fence-safe Markdown exports, optional regex redaction (with honest disclaimer), and strict selected-only task handoffs.
- **MCP 9 Tools & CLI**: `vault_evidence` adds hot-service calls, legacy 404 cold fallback, strict 401/403 auth refusal (no silent bypass), and a 128 KiB output cap; `vault_handoff` accepts `query` (mutually exclusive with `id`). CLI exposes `cv evidence` (`text`/`markdown`/`json`, safe `--output`) and `cv handoff`.
- **Incremental Indexing (`INDEX_VER 6 → 7`)**: Stores incremental postings in `term_tail` chunks instead of rewriting full posting lists on append and keeps duplicate-block lineage ownership consistent across incremental writes, restarts, and full rebuilds.
- **AML Contract & Competition Profiles**: Unified `aml_protocol.py` + `aml_adapter.py` with strict `user_id` isolation, `request_id` idempotency / `409 Conflict`, auth (`Token`/`Bearer`/`X-Api-Key`), explicit `competition/aml/profiles/coding.json` & `local.json`, and a lean `.dockerignore`.
- **Reproducible Local Proxy Benchmark & Safe Packaging**: Adds `benchmarks/aml_bench/` (synthetic engineering corpus with manifest fingerprint/SHA-256 cache validation), `tests/_isolation.py` test-isolation helpers, non-destructive `desktop/build.py` options (`--distpath`, `--no-kill`, `--no-regen-ico`), and isolated `ContextVault.exe --check --vault <tmp> --port 0` self-checks.
- **Measured Local Proxy Results (not official AML/CAMBench scores)**: Under the competition profile (`evidence`, `1024/512/2048` budgets, `memory=off`, `govern=off`, `abstain=off`), synthetic proxy Recall@10 / complete-evidence rate: V1 dev **98.7% / 97.3%**, V2 dev **92.7% / 88.0%**, Scale 500 **89.6% / 75.0%**; synthetic 1k-snapshot Add P50 ~40–48 ms and 10k-snapshot Search P50 ~54–73 ms.
- **Upgrade Notes & Known Limitations**: Opening an older vault rebuilds the derived index once (`INDEX_VER 6 → 7`; ~0.5 s at 1k snapshots, ~14–28 s at 10k snapshots; raw snapshots untouched). `/aml/*` requests missing `user_id` now return **`422`** instead of falling back to your personal vault. `EvidenceConfig` code defaults (`total_budget=0`, `memory="boost"`) differ from competition profiles (`2048`, `off`); `legacy` strategy remains selectable. Cross-lingual lexical recall, abstention, and standalone dense/LLM/reranker stages remain future work.
