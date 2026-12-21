# Context Vault — AML 竞赛就绪 第二阶段验收报告（phase2-report）

> 时间：2026-12-21（北京时间）。分支 `aml-competition`（worktree `E:\context-vault-aml`），**未 push、未合并**。
> 规则基准：第二届（第三届规则未公布）。本地代理评测不是官方 CAMBench，不能与官方成绩换算，也不预测排名。
> 数字出处：`phase2-ablation.md`（检索质量）、`ingestion-performance.md`（写入与规模性能）、`evidence-engine.md`（实现）。

## 1. 分支与提交

| | |
|---|---|
| 起点 | `cc019dd`（第一阶段结束：15 提交、421 测试；分支基于 main @ `fc0d2e5` = v0.16.5） |
| 终点 | 见下表列出的 21 个提交，其后是文档提交（本报告在其后） |
| 主检出 `E:\context-vault` | 未改动。main 在第二阶段期间已前进到 `cfd65ff`（v0.17.1）；本分支**没有同步 main 的新提交**，合并前需要先处理集成 |
| 测试 | 421 → **524 通过**（+103，`python -m pytest tests -q -p no:cacheprovider`，192 s） |
| 版本号 | 未改（产品版本仍是 v0.17.0 系列） |

21 个提交（按时间）：

```
ab49508 feat(index): expose message-level block candidates with path-independent tie-breaking
b43c2a9 feat(retrieval): add message-level evidence retrieval and assembly for the AML path
be78bb9 test(aml): freeze the phase-one reference runs and harden the benchmark evaluator
6e3186f perf(index): append new snapshots without a directory scan and keep postings in tail chunks
cf1ce6b perf(ingest): make each Add one durable commit and keep memory work proportional to the snapshot
a220271 fix(evidence): keep short narrative neighbours whole instead of splitting the context budget evenly
c26c497 feat(retrieval): add evidence governance and abstention as opt-in switches
f217b45 fix(semantic): keep the fused order in the legacy AML search when dense reranking is on
97568ee feat(bench): add hard coding-memory benchmark v2 with a separate scale suite
afd0c02 perf(evidence): stop assembling once the response budget is full; add the phase-two experiment runner and scale test
fc65d5b fix(index): settle duplicate-block ownership by chain-walk order on incremental writes
15401c7 fix(index): fold duplicate-block adoption into the commit transaction
246c827 bench(aml): compare memory boost at several budgets and governance without abstention in the budget experiments
69a5d33 bench(aml): make the phase-two runner resumable and fix run.log writing on Python 3.9
0473526 fix(evidence): stop the budget from cutting the answer out of long tool outputs
79c363c bench(aml): add wide-budget and final-config variants; keep the scale suite out of the holdout ledger
d527cb0 fix(evidence): apply governance multipliers before memory fusion
4117ba9 bench(aml): final config is the plain budgeted evidence path; add the opt-in combination variant, gold columns in units.csv and the tables script
6bdbd71 docs(aml): set the competition profiles to the phase-two final retrieval config and describe the evidence path
6abae8d bench(aml): record phase-two dev experiments, scale suite and the single holdout confirmation
31a1360 bench(aml): pass an explicit ledger directory instead of forcing the canonical ledger path
```

之后另有文档提交（7 篇文档与本报告）。

## 2. 修改文件与架构

| 层 | 文件 | 变化 |
|---|---|---|
| 内核 | `tools/cv_index.py`（+482 / −…） | `block_hits` 消息级候选出口；`index_path` 增量快路径；目录对账；尾块 postings（`term_tail`，`INDEX_VER` 6 → 7）；去重账本常驻镜像；重复块归属按链走序迁移并并入提交事务 |
| 内核 | `tools/cv_rank.py` | `rank_blocks(tie_key=…)` 稳定并列键；`make_block_text` / `TextCaps`（索引文本上限可配）；`ColdRanker.block_hits` |
| 内核 | `tools/cv_memory.py` | 单快照增量抽取、按槽位重算覆盖关系、`(kind, content)` 索引、两段式记忆检索 |
| 检索 | `tools/cv_retrieval.py`（新） | `Evidence` 模型、`QueryProfile`、`message_candidates`（懒加载）、`materialize` |
| 检索 | `tools/cv_evidence.py`（新） | 相邻扩展、合并去重、`fit_text` 长文本截取、四级预算、记忆融合、`EvidenceConfig`、`search_evidence` |
| 检索 | `tools/cv_governance.py`（新） | 证据标记、治理重排、置信特征、弃答判定（默认关闭） |
| 服务 | `tools/aml_adapter.py` | 三种策略；Add 单事务；503 语义；`TenantRouter` / `AMLMemoryAdapter` 的新参数 |
| 服务 | `tools/aml_protocol.py`、`tools/aml_profile.py` | 非官方 `search.strategy`；配置档的 `retrieval.strategy / index_text / evidence` |
| 配置 | `competition/aml/profiles/{local,coding}.json`、`README.md` | 终版检索配置与依据 |
| 评测 | `benchmarks/aml_bench/`（68 个文件） | 评测器 v2、V2 语料（40 任务 / 15 族）与校验器、规模套件、`run_phase2.py`、`scale_perf.py`、`profile_add.py`、`phase2_tables.py` |
| 文档 | `docs/aml/` 7 篇 + `docs/USAGE.md` | 见 §22 |
| 打包 | `pyproject.toml`、`.github/workflows/ci.yml`、`.gitignore` | 新模块登记；CI 导入检查；忽略嵌套的 `results.json` 与 `_phase2_work/` |

架构（检索数据流与写入数据流）见 `phase2-architecture.md` §3 / §5。第一阶段文档（`architecture.md`、`baseline-report.md` 等）未改写。

## 3. 检索数据流与证据组装

```
POST /search {query, user_id, top_k, [strategy], [budget_tokens]}
 → AMLMemoryAdapter.search（默认 strategy = evidence）
 → VaultIndex.block_hits(query, pool=400)        块级代码感知 BM25，每个命中块各占一位，(快照ID, 块序号) 打破并列
 → message_candidates(load=False)                一条消息一条候选，正文先不读
 → [可选] govern / [可选] memory boost / [可选] abstain
 → 逐条 materialize → _expand_range（按对话轮次带相邻块）→ 合并去重（已返回的块不再出现）
 → _render：fit_text（行边界、重复行折叠、末尾 25% 先保留）+ 单条预算 1024 / 相邻 512
 → 总预算 2048：取排序后的连续前缀，装不下即停；首条超预算时以总预算为上限重渲染
 → search_response {data:[{id, content, score, created_at, …}], query, total, trimmed}
```

全部是确定性规则，没有模型参与。证据 ID = `快照ID:b块序号`，重复检索 / 重启 / 索引重建后不变。

## 4. 写入路径：优化前后的调用链

见 `ingestion-performance.md` §2 / §3。要点：每次 Add 从「2 次全目录扫描 + 1 次全量指纹装载 + 1 次全量覆盖重放 + 约 170 次整条
posting 重写 + 3 个 fsync 事务 + 4 个短连接」变成「1 次只处理新文件的增量索引 + 只抽取这一个快照 + **1 个持久化事务 + 1 个连接**」。
没有关闭任何事务、fsync 或持久化保证。

## 5. 新增测试与全量结果

| 测试文件 | 数量 | 覆盖 |
|---|---|---|
| `test_cv_evidence.py` | 39 | 稳定 ID、多消息 / 多会话、相邻规则、长文本截取、四级预算、记忆三种用法、重复块归属 |
| `test_aml_evidence.py` | 11 | 真实回环 HTTP：策略字段、重启 / 重建后 ID 不变、HTTP 与 Python API 一致、RRF 顺序回归 |
| `test_index_fast_path.py` | 12 | 快路径 ≡ 增量 ≡ 全量重建、尾块、目录对账、写侧缓存作废、归属迁移（4 个场景 + 80 组随机链图） |
| `test_block_hits.py` | 8 | 消息级候选、并列键、冷热一致 |
| `test_cv_governance.py` | 8 | 标记、乘数、置信特征、弃答曲线、执行顺序回归 |
| `test_ingestion_incremental.py` | 5 | 快慢路径租户状态逐一相同、503 与恢复、中断后重试 |
| `test_aml_bench_v2.py` | 7 | V2 语料可由脚本逐字节重建、校验器拒绝违规、规模套件守卫 |
| `test_aml_bench.py` / `test_aml_profile.py`（增量） | 13 | 参照方案跨哈希种子确定性、归因交叉验证、配置档检索字段 |

全量：**524 passed**。第一阶段 421 项全部保持通过；唯一的既有断言改动是 `test_cv_index_fix.py` 里 `INDEX_VER` 的期望值 6 → 7
（索引格式升版，旧库首次打开自动重建，有专门的迁移测试）。其余既有测试一行未动。

## 6. V1 dev：优化前后

| 方案 | R@5 | R@10 | R@100 | MRR | nDCG | 完整证据率 | 平均Token | P95延迟 | 无证据误返回率 |
|---|---|---|---|---|---|---|---|---|---|
| 第一阶段路径（原始基线） | 34.3 | 34.7 | 34.7 | 41.7 | 33.8 | 8.0 | 255 | 15.0 | 100 |
| **终版** | 98.2 | 98.7 | 98.7 | 85.5 | 88.4 | 97.3 | 996 | 6.7 | 100 |

逐单元（226 个有金标单元）：改善 204、退化 0、仍失败 6。英文 R@10 28.1 → 99.4，中文 51.6 → 96.9。

## 7. V2 dev（高难任务）

| 方案 | R@5 | R@10 | R@100 | MRR | nDCG | 完整证据率 | 平均Token | P95延迟 | 无证据误返回率 |
|---|---|---|---|---|---|---|---|---|---|
| 第一阶段路径 | 23.3 | 23.3 | 23.3 | 41.7 | 28.5 | 12.0 | 90 | 7.5 | 80 |
| **终版** | 92.7 | 92.7 | 92.7 | 91.7 | 72.5 | 88.0 | 1055 | 5.1 | 80 |
| keyword 参照 | 64.7 | 70.0 | 70.0 | 47.5 | 52.8 | 60.0 | 784 | 0.1 | 80 |

按困难族（终版 R@10）：14 个有金标的族里 13 个 100%，`cross_language_query` 38.9%。逐单元（50 个）：改善 40、退化 0、仍失败 6（全部是跨语言族）。

## 8. 各 Token 预算的真实数据

| 总预算 | V1 dev R@10 / 完整 / 平均token | V2 dev R@10 / 完整 / 平均token |
|---|---|---|
| 512 | 42.3 / 11.5 / 457 | 60.0 / 40.0 / 324 |
| 1024 | 88.1 / 78.3 / 827 | 77.0 / 60.0 / 726 |
| **2048（终版）** | 98.7 / 97.3 / 997 | 92.7 / 88.0 / 1055 |
| 4096 | 98.7 / 97.3 / 997 | 92.7 / 88.0 / 1067 |
| 8192 / 不限 | 98.7 / 97.3 / 997 | 92.7 / 88.0 / 1067 |

规模套件 500 条会话：不限 28,541 token（R@10 93.8）→ 2048：1,706 token（89.6）。全部是估算 token（`cv_retrieval.estimate_tokens`），
不是官方 tokenizer。

## 9. 消融结果

完整表见 `phase2-ablation.md` §2–§7。

| 组件 / 选择 | V1 dev | V2 dev | 规模 500 | 结论 |
|---|---|---|---|---|
| 消息级返回（B0 → B1） | R@10 34.7 → 93.6 | 23.3 → 85.3 | — | 瓶颈在返回形式 |
| 相邻扩展 + 合并（→ B3） | 99.1，MRR 85.5，1005 token | 92.7，1578 token | — | 采用 |
| 预算组装（→ B4） | 98.7，997 token | 92.7，1055 token | — | 采用（修正后） |
| 总预算 2048 | 同上 | 同上 | 89.6 / 1,706 token | 采用（封顶） |
| 记忆投票 | MRR +0.4 | R@10 −1.4，MRR +1.6 | MRR 85.4 → 72.9 | 不用 |
| 治理重排 | MRR +0.6 | 持平 | R@10 → 77.1，延迟 ×12 | 不用 |
| 弃答 | R@100 −3.1，误返回 100 → 57.1 | 无零误拒工作点 | — | 不用 |
| 全文索引档 | 无变化 | 无变化 | — | 不用 |
| 宽档单条（2048/1024） | +0.4 R@10 | −1.0 R@10 | — | 不用 |

**发现的退化（未隐藏）**：初版预算组装在 V2 dev 上 R@10 92.7 → 80.7（`fix_buried_in_tool_output` 100 → 0、`diff_only` 100 → 50），
已修复（`0473526`）；记忆投票 + 治理同时开启在 500 会话上曾塌到 33.3，已修复执行顺序（`d527cb0`，修后 83.3，仍不如都不开）。修正前的
结果保留在 `results/20261221-121248-phase2/`。

## 10. 无答案行为与误拒绝

- 终版不弃答：无金标单元的误返回率 100%（V1）/ 80%（V2）。V2 的三类里，`similar_error_no_fix`、`only_stale_or_failed` 返回那段
  记录不算错；`none`（从未讨论过）6 个单元里 4 个被误返回。
- 弃答曲线：并集覆盖率阈值从 0 扫到 1，没有「零误拒」的工作点——要让无答案单元全部判空，至少误拒 6.6%（V1）/ 12%（V2）的有答案
  单元。按 P1-B 要求放弃默认启用，`observe` 模式保留。

## 11. 写入分阶段耗时（最终代码，进程内，p50 ms）

| 阶段 | 100 快照 | 1000 | 3000 |
|---|---|---|---|
| 幂等查询 | 1.6 | 2.2 | 2.2 |
| 快照文件写入（fsync） | 4.0 | 4.5 | 4.4 |
| 新快照解析 + 分词 | 1.8 | 2.5 | 2.6 |
| 倒排落库（含尾块并入） | 7.8 | 18.7 | 31.3 |
| 记忆抽取（单快照 + 槽位重放） | 0.8 | 2.0 | 3.0 |
| 唯一的持久化提交 | 6.6 | 7.4 | 7.3 |
| 连接关闭 | 4.5 | 5.0 | 5.0 |
| 其余 | 11.7 | 13.9 | 13.8 |
| **合计（p50 / p95）** | **29.1 / 43.2** | **46.0 / 53.8** | **61.5 / 72.8** |

优化前（`cc019dd`）：72.0 / 161.7 / 268.2（p50，100 / 500 / 1000 快照），p95 301（1000）。

## 12. 各规模 Add / Search 性能（HTTP，正式服务路径）

终版配置（`scale_perf.py --http`，服务进程带 `CV_AML_EVIDENCE_MEMORY=off`，与竞赛配置档一致）：

| 快照数 | Add p50 | Add p95 | Search p50（终版，2048 总预算） | Search p95 | Search p99 | 第一阶段路径 Search p50（同一引擎的 legacy） |
|---|---|---|---|---|---|---|
| 100 | 27.4 | 40.8 | 5.2 | 8.2 | 9.0 | 41.7 |
| 500 | 49.4 | 58.0 | 10.4 | 17.9 | 22.5 | 60.5 |
| 1000 | 54.1 | 62.3 | 16.3 | 28.5 | 29.0 | 99.2 |
| 3000 | 66.4 | 75.2 | 28.4 | 49.9 | 53.1 | 145.9 |
| 10000 | 80.3 | 105.5 | 72.6 | 94.3 | 111.4 | 304.5 |

同一脚本、同一语料下第一阶段的旧版（`cc019dd`）：Add p50 / p95 = 95.7 / 113.1（100 快照）、210.2 / 243.0（500）、339.1 / 437.8
（1000）、827.4 / 859.4（2000）；Search p50 = 172.2 / 191.0 / 207.2 / 276.7。

**验收点交错对比**（HTTP，1000 快照，优化前 / 后交替各两轮）：**Add p50 422.0 / 421.4 → 48.1 / 48.1 ms（−88.6%）；p95 444.3 / 452.1
→ 54.6 / 55.2 ms（−87.7%）**。P0-C 目标（p50 −50%、p95 明显改善、曲线平缓、无泄漏、正确性一致）全部达成。

说明：不设总预算时终版的 Search p50 是 29.5 → 95.3 ms（100 → 10000 快照），2048 总预算的「装不下即停」把它压到 5.2 → 72.6 ms；
服务默认配置（含记忆投票）下 1 万快照是 310 ms——延迟的大头是记忆投票对全部记忆的扫描，这也是竞赛档关掉它的原因之一。测试机
不是独占的（后台另有约 2 个核的桌面进程），不同时段漂移约 ±15%，结论全部来自交错样本。

## 13. 峰值内存与磁盘

| | 100 快照 | 1000 | 10000 |
|---|---|---|---|
| 峰值 RSS | 127 MiB | 140 MiB | 215 MiB |
| 租户磁盘 | 1.4 MB | 9.7 MB | 86.6 MB（≈ 8.7 KB / 快照） |
| 派生索引 | 0.6 MB | 2.2 MB | 13.6 MB |
| 重开 | 25 ms | 177 ms | 1788 ms |
| 完整重建（仅索引缺失 / 损坏时） | 0.38 s | 3.1 s | 28.2 s |

浸泡检查：1500 快照的租户上 10 轮（每轮 133 次 Search + 40 个新 Add + 40 次幂等重放），规模 1620 → 1900 快照期间 RSS 70.3 → 72.8 MiB，
第 5 轮后不再变化。

## 14. 正确性等价验证

| 验证 | 结果 |
|---|---|
| 增量写入 ≡ 全量重建（逐词项 postings + 同一批查询） | 一致（`test_index_fast_path.py`） |
| 快路径 ≡ 慢路径（索引、记忆表、幂等账本、快照集合） | 一致（`test_ingestion_incremental.py`） |
| 删掉派生索引重建后前 10 条证据 ID | 优化后 5 个规模点全部 8/8（修复前 1000 快照 7/8；第一阶段路径 1000 快照 7/8） |
| 重复块归属：热 / 冷 / 立即重启 / 强制重建 / 删库重开 | 五处同一个证据 ID |
| 冷回退 ≡ 热索引；重启前后 ID 序列 | 一致；全部 HTTP 方案 240 / 240 |
| 评测器归因 vs 精确出处 | 100% 一致 |
| HTTP 与 Python API | 官方字段逐一相同 |
| V1 dev 上参照方案与第一阶段冻结结果 | `cv-block-bm25`、`bm25` 逐项相同；`keyword` 只有 R@5 80.3 → 80.1 的差别，来自评测器 v2 对一个重复块单元的归因修正（已单独核对） |

## 15. 改善案例（≥ 10）

| # | 任务 | 集合 | 困难族 / 场景 | 第一阶段路径 → 终版（R@10 / FactRec@100） |
|---|---|---|---|---|
| 1 | admin-api-v1-response-compat | V1 dev | api_compat_change | 0.50 / 0.40 → 1.00 / 1.00 |
| 2 | alert-grouping-fingerprint | V1 dev | superseded_plan（过期方案字面更像） | 0.00 / 0.00 → 1.00 / 1.00 |
| 3 | anchor-regex-nonetype-crash | V1 dev | stack_trace_root_cause | 0.00 / 0.25 → 1.00 / 1.00 |
| 4 | appeal-trace-lookup | V1 dev | cross_session_experience | 0.00 / 0.00 → 1.00 / 1.00 |
| 5 | atomic-job-claim | V1 dev | concurrency_lock（hard） | 0.50 / 0.25 → 1.00 / 1.00 |
| 6 | black-poster-fade-in | V1 dev | falsified_solution | 0.00 / 0.20 → 1.00 / 1.00 |
| 7 | concat-manifest-ascii-locale | V1 dev | file_path_encoding（hard） | 0.00 / 0.20 → 1.00 / 1.00 |
| 8 | eta-chip-stale-memo | V1 dev | same_name_different_module | 0.50 / 0.40 → 1.00 / 1.00 |
| 9 | half-cent-rounding-diff | V2 dev | diff_only | 0.00 / 0.00 → 1.00 / 1.00（初版预算下 0.50） |
| 10 | how-duplicates-were-removed | V2 dev | fix_buried_in_tool_output | 0.00 / 0.00 → 1.00 / 1.00（初版预算下 0.00） |
| 11 | brownout-during-flash-write | V2 dev | long_failure_chain | 0.00 / 0.00 → 1.00 / 1.00 |
| 12 | signature-check-after-mbedtls-upgrade | V2 dev | upgrade_breaks_old_fix | 0.00 / 0.00 → 1.00 / 1.00 |
| 13 | partition-naming-rule | V2 dev | three_session_conclusion | 0.33 / 0.33 → 1.00 / 1.00 |
| 14 | chargeback… 等 60 个单元 | V1 holdout | — | 逐单元改善 60 / 退化 0 |

## 16. 仍失败 / 退化的案例（≥ 10）

| # | 任务 | 集合 | 原因 |
|---|---|---|---|
| 1 | late-arrival-grace-in-chinese | V2 dev | 跨语言：英文查中文历史，零共同词项，返回 0 条 |
| 2 | org-sync-loses-access-in-english | V2 dev | 跨语言：只对上代码符号，R@10 0.67 |
| 3 | reservation-hold-decision | V2 dev | 跨语言，R@10 0.50 |
| 4 | asyncpg-driver-migration | V1 dev | 词表对不上：关键事实在另一条消息里，0.50 |
| 5 | inhibit-anchor-test-regression | V1 dev | 词表对不上：验证结论没被召回，FactRec 0.75 |
| 6 | search-rejection-export-deep-paging | V1 dev | 373 字符中文结论（估算 270 token）超过整块带入门槛 256 被截，FactRec 0.60（预算造成，修法已知） |
| 7 | chargeback-ratio-feature | V1 holdout | 词表对不上，0.50 |
| 8 | duplicate-charge-follow-up | 规模 50–500 | 埋进 50 条以上会话后 lexical gap 的一半证据找不到 |
| 9 | partition-naming-rule | 规模 100 | 总预算截掉三条结论里的一条，0.67 |
| 10 | backfill-snapshot-three-parts | 规模 500 | 三条互补证据只送到两条（不设预算 100） |
| 11 | offline-conflict-resolution-rule | V2 holdout | 同上，0.67 |
| 12 | 无答案 `none` 类 4 个单元 | V2 dev | 字面相近的内容被返回，终版不弃答 |
| 13 | 规模 500 上启用治理 / 记忆投票 | 规模 500 | R@10 89.6 → 77.1 / MRR → 72.9；两者同开曾 33.3（已修执行顺序，仍不如都不开） |
| 14 | 总预算 1024 及以下 | V1 / V2 dev | V1 88.1、V2 77.0：预算太紧时装不下足够条数 |

## 17. 兼容性影响

| 影响 | 范围 | 说明 |
|---|---|---|
| AML Search 默认策略变为 `evidence` | 只影响 AML 三个入口（`cv-aml --serve`、`cv serve` 的 `/aml/*`、Python `AMLMemoryAdapter.search`） | 返回内容从 400 字符摘录变成整条消息（可能多段、带 `[role]` 标签），条目多出非官方 `metadata`；请求可用 `strategy` / `budget_tokens` 逐次覆盖；`strategy=legacy` 原样保留第一阶段行为 |
| 稠密 RRF 重排在 AML 上只对 `legacy` 生效 | 配置了 `CV_EMBEDDINGS_URL` 且走 AML 的用户 | `evidence` 是纯词法路径；要继续用稠密重排须显式 `CV_AML_STRATEGY=legacy`（已写进 `docs/USAGE.md`） |
| 竞赛配置档关闭记忆投票 | `competition/aml/profiles/*.json` | 规则记忆照常抽取保存，只是不参与排序；代码默认值仍是 `boost`，日常使用不变 |
| 派生索引格式升版（`INDEX_VER` 6 → 7） | 所有 Vault | 首次打开自动完整重建一次（1 万快照约 28 s），之后增量；在新旧版本之间来回切换时每次都会重建一遍派生索引（可重建数据，无丢失） |
| 记忆表新增索引 `(kind, content)` | 所有 Vault | `ensure_memory_schema` 自动补上 |
| Add 在索引写不进去时返回 503 | AML | 第一阶段会返回 200 但快照未入索引（下一次重建才可检索）；现在 503 且不落账，重试可恢复 |
| 幂等 / 冲突语义 | 不变 | 相同 `request_id` 重放、不同 payload 409 的行为与第一阶段相同 |
| 日常控制台、MCP、CLI 检索 | 不变 | `context()` / `search()` 的结果与排序没有改；写入变快是所有入口共享的 |
| 去重镜像、归属表与链排名常驻内存 | 所有 Vault | 随已索引块数线性：峰值 RSS 从 100 快照的 127 MiB 到 1 万快照的 215 MiB（含 SQLite 缓存） |

## 18. 未完成 / NOT RUN / 风险

**未完成（有数据、未做）**

- 结论句整块带入门槛对中文过严（案例 6）：改引擎需重新冻结并重跑 holdout，留到第三阶段。
- 跨语言查询（V2 dev 38.9%）：纯词法到顶，需要 Embedding。
- 总预算下的证据多样性（规模与 `three_session_conclusion`）。
- 1 万快照的 Search 延迟：终版配置 72.6 ms p50 / 94.3 ms p95（已经约为第一阶段路径的 1/4）；服务默认配置含记忆投票时 310 ms。
- 治理重排与记忆投票在规模上的重新设计（已实现，默认关闭）。

**NOT RUN**

- 方案 E（稠密召回）：本机没有已授权、零费用的 Embedding 服务；不以模拟结果冒充。
- Docker 构建（`Dockerfile.aml`）与 Linux 实机运行：第二阶段没有重试（第一阶段 Docker 守护进程未运行、WSL 无 Python，未擅自安装）。
- 官方平台 / 官方参赛 Key / 官方成绩：未申请、未提交。
- 全文索引档在「查询词只出现在长输出后半段」语料上的收益：V2 没有这类任务，无法下结论。
- 多租户并发压测、无上限压力测试。

**风险**

- 评测是自建合成语料：V2 只有 40 个任务（每族 2–6 个），规模套件只有 8 根针；holdout 的 V2 不含跨语言族，97.9 高于整体水平。
- 第三届规则未公布；公布后须重新核对配置档与模型要求。
- 性能测试机非独占（后台有桌面进程），单次数字有 ±15% 漂移；结论只依据交错对比。
- `fit_text` 的截取规则（末尾 25%、命中 + 信号行）是启发式；长输出里的中段事实仍可能被截。
- 英文规则记忆抽取弱于中文（第一阶段结论）：记忆投票关闭后不影响检索，记忆表本身仍受影响。

## 19. 本地提交清单

见 §1（21 个提交，`git log --oneline cc019dd..aml-competition`）。全部在本地分支，未 push、未建 PR、未合并 main。

## 20. 完整复现命令

```bash
cd /e/context-vault-aml && git status && git branch --show-current      # aml-competition
python -m pytest tests -q -p no:cacheprovider                           # 524 passed

# 检索质量 (dev; holdout 各一次)
python benchmarks/aml_bench/run_phase2.py
python benchmarks/aml_bench/run_phase2.py --holdout-final
python benchmarks/aml_bench/phase2_tables.py benchmarks/aml_bench/results/<时间戳>-phase2 > tables.md

# 写入与规模性能 (串行; 不要与其它重型任务并行)
python benchmarks/aml_bench/scale_perf.py --http --checkpoints 100 500 1000 3000 10000
git archive cc019dd tools | tar -x -C /tmp/cv_before
python benchmarks/aml_bench/scale_perf.py --http --checkpoints 100 500 1000 2000 --tools-dir /tmp/cv_before/tools
python benchmarks/aml_bench/profile_add.py --checkpoints 100 1000 3000 --sample 60

# 竞赛档冒烟 (本机回环; 不调用官方平台)
python tools/aml_adapter.py --serve --profile competition/aml/profiles/coding.json
python competition/aml/deployment/smoke_check.py --url http://127.0.0.1:8794 --scheme token
```

## 21. 是否建议合并 main、哪些先合

**建议合并，但分批、先低风险**。分支未 push，等项目负责人审核。合并前要先与 main 集成：main 在第二阶段期间已前进到
`cfd65ff`（v0.17.1），本分支基于 `fc0d2e5`。两边改过的文件没有 `tools/` 上的重叠（main 新增技能库与控制台改动）；重叠的只有
`README.md`、`README.zh.md`、`docs/USAGE.md`、`pyproject.toml`，多半是文本层面的合并；main 新增的 `docs/USAGE.en.md` 在本分支
没有对应的 AML 章节更新，集成时要补。合并与重跑全量测试都在研发 worktree 里做，**不要在生产检出里做**。

| 批次 | 内容 | 影响面 | 理由 |
|---|---|---|---|
| 1 | AML 证据路径：`cv_retrieval.py`、`cv_evidence.py`、`aml_protocol.py`、`aml_profile.py`、`aml_adapter.py` 的策略部分、配置档、测试 | 只影响 AML 入口；默认行为变化已在 §17 列出 | 收益最大（R@10 34.7 → 98.7），对日常使用零影响 |
| 2 | 写入增量化：`cv_index.py`、`cv_memory.py`、`cv_rank.py`、`aml_adapter.py` 的 Add 部分 | 所有 Vault（首次打开重建一次派生索引） | Add 延迟 −88%，等价性有逐词项 / 逐状态测试；核心改动，值得单独审 |
| 3 | `cv_governance.py` 与 `f217b45`（legacy 融合顺序修复） | 默认关闭 / 只修一处逻辑错误 | 可选组件；`f217b45` 本身应随批次 1 |
| 4 | 评测（`benchmarks/aml_bench/`）、文档 | 无产品影响 | 可随时合 |

合并前建议在负责人的机器上做三件事：跑一遍全量测试；用自己的真实 Vault 副本（不是生产目录）验证首次打开的重建时间；
确认 `strategy=legacy` 仍满足需要旧返回形式的调用方。

## 22. 文档与第三阶段建议

7 篇文档：`docs/aml/phase2-architecture.md`、`evidence-engine.md`、`ingestion-performance.md`、`benchmark-v2.md`、
`phase2-ablation.md`、`phase2-report.md`（本文）、`phase3-roadmap.md`。另更新 `docs/USAGE.md` §7 与 `competition/aml/README.md`。

第三阶段建议（依据见 `phase3-roadmap.md`）：

1. 结论句整块带入门槛按语言 / 字符数计（V1 dev 唯一一类预算造成的失败）。
2. 总预算下的证据多样性（500 会话上三条互补证据只到两条）。
3. 跨语言查询：先用代码符号与记忆主题锚点做词法桥，再上 `text-embedding-v4` 第二路召回。
4. 大租户的 Search 延迟（终版 1 万快照 72.6 ms p50 → 目标 p95 < 50 ms；默认配置的记忆投票 310 ms 需要倒排化），不改排序结果。
5. 治理 / 记忆投票重新设计（作用范围限定在同一会话或主题；只给要返回的前 N 条算特征）；弃答等语义特征。
6. 评测 V2.1：跨语言加任务、补「查询词只在长输出后半段」的任务、规模套件扩到 ≥ 24 根针；第三届规则公布后核对配置档并补 Docker / Linux 实测。
