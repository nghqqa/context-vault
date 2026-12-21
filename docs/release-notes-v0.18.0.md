# Context Vault v0.18.0

**工程证据检索与增量索引升级**（Evidence Retrieval & Incremental Indexing）。

这次版本在保持本地优先、快照不可变、源会话只读与 Python 3.9+ 纯标准库零第三方依赖的前提下，完成了工程证据检索组装层（AML `evidence` 路径）、增量索引尾块持久化、重复块链序归属一致性与 AML 隔离契约升级，同时保留 v0.17.1 全部控制台、迁移与 Skill 资产库能力。

## 核心升级

### 1. 消息级工程证据检索（AML `evidence` 路径）

- **范围说明**：消息级证据组装默认在 AML 适配路径（`cv-aml` / `tools/aml_adapter.py` 及 `cv serve` 挂载的 `/aml/search`）启用；普通 CLI / MCP / Web 检索入口保持既有快照与摘录行为不变。
- 新增 `tools/cv_retrieval.py` 与 `tools/cv_evidence.py`：从第一阶段「每演进链一条 400 字符摘录」升级为**多条消息级工程证据**，每条证据带稳定 ID（`快照ID:b块序号`）与来源块列表。
- **确定性相邻证据组装**：命中问题、错误、根因或修复消息后，按对话轮次向前后有限补全相关回答、工具回显与验证消息，自动合并重叠区间并去重重复文本。
- **多级 Token 预算与长文本截取**：支持 `item_budget`（单条）、`context_budget`（相邻上下文）、`session_budget`（单会话）与 `total_budget`（单次响应）四级预算；超长工具输出按查询命中密度与信号行截取，对齐行边界、折叠连续重复日志并保留末尾结论。
- 全部规则为确定性词法算法，不调用任何外部 API，返回文本均为已写入消息的原文区间。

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

Context Vault **v0.18.0** (*Evidence Retrieval & Incremental Indexing*) adds message-level engineering evidence assembly for the AML retrieval path, incremental tail-chunk inverted indexing (`INDEX_VER 6 → 7`), stronger multi-tenant AML contract enforcement, and isolated build/self-check tooling — while preserving zero third-party dependencies, immutable snapshots, read-only source sessions, and every v0.17.1 console, migration, and Skill asset library feature.

- **Message-Level Evidence Retrieval (AML `evidence` path)**: Adds `tools/cv_retrieval.py` and `tools/cv_evidence.py` with deterministic neighbor expansion, overlap merging/deduplication, signal-preserving log truncation, and 4-tier token budgets (`item`, `context`, `session`, `total`). Applies to `cv-aml` / `/aml/search`; default CLI / MCP / Web search flows remain unchanged.
- **Incremental Indexing (`INDEX_VER 6 → 7`)**: Stores incremental postings in `term_tail` chunks instead of rewriting full posting lists on append and keeps duplicate-block lineage ownership consistent across incremental writes, restarts, and full rebuilds.
- **AML Contract & Competition Profiles**: Unified `aml_protocol.py` + `aml_adapter.py` with strict `user_id` isolation, `request_id` idempotency / `409 Conflict`, auth (`Token`/`Bearer`/`X-Api-Key`), explicit `competition/aml/profiles/coding.json` & `local.json`, and a lean `.dockerignore`.
- **Reproducible Local Proxy Benchmark & Safe Packaging**: Adds `benchmarks/aml_bench/` (synthetic engineering corpus with manifest fingerprint/SHA-256 cache validation), `tests/_isolation.py` test-isolation helpers, non-destructive `desktop/build.py` options (`--distpath`, `--no-kill`, `--no-regen-ico`), and isolated `ContextVault.exe --check --vault <tmp> --port 0` self-checks.
- **Measured Local Proxy Results (not official AML/CAMBench scores)**: Under the competition profile (`evidence`, `1024/512/2048` budgets, `memory=off`, `govern=off`, `abstain=off`), synthetic proxy Recall@10 / complete-evidence rate: V1 dev **98.7% / 97.3%**, V2 dev **92.7% / 88.0%**, Scale 500 **89.6% / 75.0%**; synthetic 1k-snapshot Add P50 ~40–48 ms and 10k-snapshot Search P50 ~54–73 ms.
- **Upgrade Notes & Known Limitations**: Opening an older vault rebuilds the derived index once (`INDEX_VER 6 → 7`; ~0.5 s at 1k snapshots, ~14–28 s at 10k snapshots; raw snapshots untouched). `/aml/*` requests missing `user_id` now return **`422`** instead of falling back to your personal vault. `EvidenceConfig` code defaults (`total_budget=0`, `memory="boost"`) differ from competition profiles (`2048`, `off`); `legacy` strategy remains selectable. Cross-lingual lexical recall, abstention, and standalone dense/LLM/reranker stages remain future work.
