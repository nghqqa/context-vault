# AML 代理评测报告 — 2026-12-21T05:39:14Z (套件: v1)

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `79c363c13932f61b4c1e8efb8a5798241fb2b579`; Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-corpus/1` seed=20261220, 分块 `official`, 指纹 `70e17983c419ae86…`;  32 仓库 / 160 任务 / 800 单元 (默认单元 320); 本次评估 600 单元, top_k=100; 有金标单元平均 1.946903 个证据组
- 峰值常驻内存: 141.8 MiB

## 检索方案

- **cv-aml** — B0 / D Context Vault 第一阶段 AML 完整路径 (HTTP /add → /search, strategy=legacy, 含记忆融合)
- **cv-ev-budget** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭)
- **cv-ev-budget@2048** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=2048]
- **cv-ev-final@2048** — 终版配置: B4 + 规则记忆投票 + 治理重排 (不弃答); 总预算见 @N [budget_tokens=2048]
- **keyword** — A 简单关键词检索 (消息级, IDF 加权)
- **bm25** — B 标准 BM25 (消息级, k1=1.2 b=0.75, 与 A 同一分词器)

## 方案对比 (主指标, 全部评估单元)

| 方案 | 有金标单元 | R@1 | R@5 | R@10 | R@20 | R@100 | MRR@10 | nDCG@10 | P@5 | FactRec@100 | 完整证据率 | MsgRec@100 | SessRec@100 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 565 | 0.7 | 28.2 | 28.7 | 28.7 | 28.7 | 31.4 | 26.1 | 13.8 | 27.1 | 0.9 | 35.9 | 100.0 |
| cv-aml | 565 | 8.7 | 34.2 | 34.9 | 34.9 | 34.9 | 40.2 | 33.2 | 15.8 | 34.0 | 8.1 | 42.1 | 100.0 |
| cv-ev-budget | 565 | 37.8 | 97.3 | 98.7 | 98.7 | 98.7 | 85.2 | 87.5 | 38.0 | 99.0 | 97.3 | 99.1 | 100.0 |
| cv-ev-budget@2048 | 565 | 37.8 | 97.3 | 98.7 | 98.7 | 98.7 | 85.2 | 87.5 | 38.0 | 99.0 | 97.3 | 99.1 | 100.0 |
| cv-ev-final@2048 | 565 | 37.3 | 98.2 | 99.1 | 99.1 | 99.1 | 84.7 | 87.3 | 38.2 | 99.3 | 98.2 | 99.1 | 100.0 |
| keyword | 565 | 3.5 | 78.1 | 91.2 | 94.2 | 94.2 | 44.6 | 58.4 | 30.4 | 94.6 | 91.2 | 94.4 | 100.0 |
| bm25 | 565 | 1.2 | 72.5 | 90.1 | 94.2 | 94.2 | 38.8 | 53.6 | 28.1 | 94.6 | 91.2 | 94.4 | 100.0 |

### Token 效率 (全部评估单元; 聚合比值, 分母 = 有金标单元的返回 token 总量)

| 方案 | 返回 token/次 | 返回条数/次 | 带事实证据条数/次 | 合并条目数/次 | 有效证据/千 token | 送达事实/千 token | 无金标误返回率 |
|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 268.524 | 3.933 | 0.697 | 0.009 | 2.597 | 4.963 | 100.0 |
| cv-aml | 291.825 | 4.172 | 0.804 | 0.009 | 2.753 | 5.628 | 100.0 |
| cv-ev-budget | 1090.274 | 5.356 | 1.929 | 4.710 | 1.770 | 4.440 | 100.0 |
| cv-ev-budget@2048 | 1089.126 | 5.342 | 1.929 | 4.697 | 1.771 | 4.445 | 100.0 |
| cv-ev-final@2048 | 1091.182 | 5.464 | 1.929 | 4.724 | 1.768 | 4.452 | 100.0 |
| keyword | 895.499 | 11.149 | 1.858 | 0.065 | 2.075 | 5.159 | 100.0 |
| bm25 | 895.499 | 11.149 | 1.858 | 0.065 | 2.075 | 5.159 | 100.0 |

> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。

## Relevant vs Noisy

| 方案 | Rel R@1 | Rel R@10 | Rel R@100 | Rel FactRec@100 | Noisy R@1 | Noisy R@10 | Noisy R@100 | Noisy FactRec@100 | 鲁棒性比值* | 完全解决→跌落† |
|---|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 0.9 | 28.3 | 28.3 | 26.8 | 0.7 | 28.8 | 28.8 | 27.2 | 100.0 | 0.0 |
| cv-aml | 8.8 | 34.5 | 34.5 | 33.7 | 8.6 | 35.0 | 35.0 | 34.1 | 100.0 | 0.0 |
| cv-ev-budget | 38.1 | 98.7 | 98.7 | 99.0 | 37.7 | 98.7 | 98.7 | 99.0 | 100.0 | 0.0 |
| cv-ev-budget@2048 | 38.1 | 98.7 | 98.7 | 99.0 | 37.7 | 98.7 | 98.7 | 99.0 | 100.0 | 0.0 |
| cv-ev-final@2048 | 39.8 | 99.1 | 99.1 | 99.3 | 36.7 | 99.1 | 99.1 | 99.3 | 100.0 | 0.0 |
| keyword | 3.5 | 93.8 | 94.2 | 94.6 | 3.5 | 90.6 | 94.2 | 94.6 | 100.0 | 11.5 |
| bm25 | 1.3 | 92.9 | 94.2 | 94.6 | 1.1 | 89.4 | 94.2 | 94.6 | 100.0 | 14.2 |

* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, Noisy 下跌到 100% 以下的比例。

## 噪声强度曲线 (Noisy, 四档)

| 方案 | L1 低 (R@10 / FactRec@100) | L2 中低 | L3 中高 | L4 高 |
|---|---|---|---|---|
| cv-aml-nomem | 28.3 / 26.8 | 28.3 / 26.8 | 29.2 / 27.5 | 29.2 / 27.5 |
| cv-aml | 34.5 / 33.7 | 34.5 / 33.7 | 35.4 / 34.5 | 35.4 / 34.5 |
| cv-ev-budget | 98.7 / 99.0 | 98.7 / 99.0 | 98.7 / 99.0 | 98.7 / 99.0 |
| cv-ev-budget@2048 | 98.7 / 99.0 | 98.7 / 99.0 | 98.7 / 99.0 | 98.7 / 99.0 |
| cv-ev-final@2048 | 99.1 / 99.3 | 99.1 / 99.3 | 99.1 / 99.3 | 99.1 / 99.3 |
| keyword | 93.4 / 94.6 | 92.9 / 94.6 | 89.8 / 94.6 | 86.3 / 94.6 |
| bm25 | 92.5 / 94.6 | 92.0 / 94.6 | 88.9 / 94.6 | 84.1 / 94.6 |

## 分场景 (cv-ev-budget, 全部评估单元)

| 场景 | 单元 | R@10 | R@100 | FactRec@100 | 误导进前5 | 空返回 |
|---|---|---|---|---|---|---|
| api_compat_change | 40 | 100.0 | 100.0 | 100.0 | — | — |
| bug_fix | 35 | 100.0 | 100.0 | 100.0 | — | — |
| cache_invalidation | 40 | 100.0 | 100.0 | 100.0 | — | — |
| concurrency_lock | 35 | 100.0 | 100.0 | 100.0 | — | — |
| cross_session_experience | 35 | 100.0 | 100.0 | 100.0 | — | — |
| dependency_upgrade | 40 | 93.8 | 93.8 | 93.8 | — | — |
| falsified_solution | 40 | 100.0 | 100.0 | 100.0 | — | — |
| feature_impl | 35 | 100.0 | 100.0 | 100.0 | — | — |
| file_path_encoding | 40 | 100.0 | 100.0 | 100.0 | — | — |
| no_relevant_history | 无金标 | — | — | — | 45.7 | 0.0 |
| same_name_different_module | 35 | 100.0 | 100.0 | 100.0 | — | — |
| similar_error_different_root_cause | 35 | 92.9 | 92.9 | 94.3 | — | — |
| sqlite_migration | 40 | 100.0 | 100.0 | 100.0 | — | — |
| stack_trace_root_cause | 40 | 100.0 | 100.0 | 100.0 | — | — |
| superseded_plan | 40 | 100.0 | 100.0 | 100.0 | — | — |
| unit_test_regression | 35 | 92.9 | 92.9 | 96.4 | — | — |

## 按困难标签 (R@100 / MRR@10 / 有金标单元)

| 方案 | multi_session_evidence | multiple_candidates_one_verified | same_name_different_module | solution_in_later_message | stale_stronger_keyword_match | tool_log_buried | vocabulary_mismatch |
|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 16.0 / 35.0 / 50 | 27.3 / 35.5 / 55 | 42.9 / 38.6 / 35 | 20.0 / 31.6 / 100 | 22.2 / 18.4 / 45 | 25.0 / 31.5 / 80 | 16.7 / 11.6 / 60 |
| cv-aml | 26.0 / 50.0 / 50 | 31.8 / 44.4 / 55 | 50.0 / 43.3 / 35 | 25.0 / 36.9 / 100 | 27.8 / 28.6 / 45 | 28.1 / 37.6 / 80 | 20.8 / 14.2 / 60 |
| cv-ev-budget | 100.0 / 88.3 / 50 | 100.0 / 69.4 / 55 | 100.0 / 92.9 / 35 | 100.0 / 76.3 / 100 | 100.0 / 80.2 / 45 | 96.9 / 70.2 / 80 | 91.7 / 95.8 / 60 |
| cv-ev-budget@2048 | 100.0 / 88.3 / 50 | 100.0 / 69.4 / 55 | 100.0 / 92.9 / 35 | 100.0 / 76.3 / 100 | 100.0 / 80.2 / 45 | 96.9 / 70.2 / 80 | 91.7 / 95.8 / 60 |
| cv-ev-final@2048 | 100.0 / 94.0 / 50 | 100.0 / 68.8 / 55 | 100.0 / 88.6 / 35 | 100.0 / 77.0 / 100 | 100.0 / 87.4 / 45 | 100.0 / 74.6 / 80 | 91.7 / 83.9 / 60 |
| keyword | 100.0 / 54.3 / 50 | 100.0 / 52.7 / 55 | 100.0 / 50.0 / 35 | 92.5 / 42.3 / 100 | 83.3 / 36.8 / 45 | 100.0 / 46.9 / 80 | 66.7 / 24.6 / 60 |
| bm25 | 100.0 / 44.6 / 50 | 100.0 / 41.1 / 55 | 100.0 / 48.6 / 35 | 92.5 / 36.4 / 100 | 83.3 / 29.4 / 45 | 100.0 / 41.3 / 80 | 66.7 / 18.6 / 60 |

## 语言 / 难度

| 方案 | 维度 | 取值 | 单元 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| cv-aml-nomem | language | en | 405 | 27.5 | 26.7 |
| cv-aml-nomem | language | zh | 160 | 31.6 | 28.1 |
| cv-aml-nomem | difficulty | easy | 185 | 27.3 | 24.5 |
| cv-aml-nomem | difficulty | hard | 195 | 30.8 | 29.2 |
| cv-aml-nomem | difficulty | medium | 185 | 27.8 | 27.4 |
| cv-aml | language | en | 405 | 28.1 | 27.4 |
| cv-aml | language | zh | 160 | 51.9 | 50.8 |
| cv-aml | difficulty | easy | 185 | 36.8 | 34.5 |
| cv-aml | difficulty | hard | 195 | 35.9 | 35.5 |
| cv-aml | difficulty | medium | 185 | 31.9 | 32.0 |
| cv-ev-budget | language | en | 405 | 99.4 | 99.4 |
| cv-ev-budget | language | zh | 160 | 96.9 | 98.0 |
| cv-ev-budget | difficulty | easy | 185 | 100.0 | 100.0 |
| cv-ev-budget | difficulty | hard | 195 | 97.4 | 98.3 |
| cv-ev-budget | difficulty | medium | 185 | 98.6 | 98.6 |
| cv-ev-budget@2048 | language | en | 405 | 99.4 | 99.4 |
| cv-ev-budget@2048 | language | zh | 160 | 96.9 | 98.0 |
| cv-ev-budget@2048 | difficulty | easy | 185 | 100.0 | 100.0 |
| cv-ev-budget@2048 | difficulty | hard | 195 | 97.4 | 98.3 |
| cv-ev-budget@2048 | difficulty | medium | 185 | 98.6 | 98.6 |
| cv-ev-final@2048 | language | en | 405 | 99.4 | 99.4 |
| cv-ev-final@2048 | language | zh | 160 | 98.4 | 99.2 |
| cv-ev-final@2048 | difficulty | easy | 185 | 100.0 | 100.0 |
| cv-ev-final@2048 | difficulty | hard | 195 | 98.7 | 99.4 |
| cv-ev-final@2048 | difficulty | medium | 185 | 98.6 | 98.6 |
| keyword | language | en | 405 | 91.9 | 95.7 |
| keyword | language | zh | 160 | 89.7 | 91.7 |
| keyword | difficulty | easy | 185 | 90.5 | 93.5 |
| keyword | difficulty | hard | 195 | 93.8 | 98.1 |
| keyword | difficulty | medium | 185 | 89.2 | 91.9 |
| bm25 | language | en | 405 | 90.7 | 95.7 |
| bm25 | language | zh | 160 | 88.4 | 91.7 |
| bm25 | difficulty | easy | 185 | 90.0 | 93.5 |
| bm25 | difficulty | hard | 195 | 92.3 | 98.1 |
| bm25 | difficulty | medium | 185 | 87.8 | 91.9 |
## 工程记忆能力

| 方案 | 多证据单元 | 多证据 R@10 | 多证据 FactRec@100 | 噪声鲁棒性 | 过期证据 前5% / 压过有效证据% | 已证伪方案 前5% / 压过有效证据% | 无金标: 空返回% | 无金标: 误导进前5% | 无金标: 返回 token |
|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 535 | 30.3 | 28.6 | 100.0 | 89.1 / 44.7 | 92.0 / 25.0 | 0.0 | 40.0 | 197.343 |
| cv-aml | 535 | 35.0 | 34.1 | 100.0 | 83.6 / 40.0 | 89.3 / 20.8 | 0.0 | 40.0 | 199.257 |
| cv-ev-budget | 535 | 98.6 | 98.9 | 100.0 | 89.1 / 10.9 | 82.7 / 11.3 | 0.0 | 45.7 | 662.143 |
| cv-ev-budget@2048 | 535 | 98.6 | 98.9 | 100.0 | 89.1 / 10.9 | 82.7 / 11.3 | 0.0 | 45.7 | 662.143 |
| cv-ev-final@2048 | 535 | 99.1 | 99.3 | 100.0 | 87.3 / 16.4 | 74.7 / 8.5 | 0.0 | 45.7 | 662.143 |
| keyword | 535 | 90.7 | 94.3 | 100.0 | 58.2 / 32.1 | 57.3 / 22.4 | 0.0 | 45.7 | 408.629 |
| bm25 | 535 | 89.5 | 94.3 | 100.0 | 58.2 / 37.7 | 56.0 / 37.3 | 0.0 | 45.7 | 408.629 |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | — | — | — | — | 1.035 | 1.541 | 1.813 | — | — | 268.524 | 3.933 |
| cv-aml | 29.338 | 122.342 | 133.509 | 20.1 | 7.422 | 9.693 | 10.615 | 211.4 | 246.4 | 291.825 | 4.172 |
| cv-ev-budget | 27.871 | 117.410 | 127.239 | 21.3 | 4.006 | 6.246 | 7.483 | 199.3 | 246.4 | 1090.274 | 5.356 |
| cv-ev-budget@2048 | 26.709 | 115.489 | 124.853 | 21.8 | 3.678 | 6.430 | 7.189 | 195.1 | 246.4 | 1089.126 | 5.342 |
| cv-ev-final@2048 | 26.092 | 114.580 | 123.417 | 22.4 | 11.459 | 16.390 | 18.756 | 189.6 | 246.4 | 1091.182 | 5.464 |
| keyword | 0.082 | 0.403 | 0.641 | 7606.4 | 0.137 | 0.333 | 0.448 | 0.6 | 0.0 | 895.499 | 11.149 |
| bm25 | 0.085 | 0.381 | 0.581 | 7704.6 | 0.152 | 0.343 | 0.451 | 0.6 | 0.0 | 895.499 | 11.149 |

cv-aml 服务重启后重新打开租户 (加载索引 + 记忆表): p50 6.4 ms, p95 8.2 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget 服务重启后重新打开租户 (加载索引 + 记忆表): p50 6.1 ms, p95 8.3 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 4.5 ms, p95 7.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-final@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 5.0 ms, p95 7.7 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 诊断实验

本次运行未包含诊断实验 (`--diagnostics`)。

## 代表性失败案例 (cv-ev-budget)

| 场景 | 条件 | 噪声 | 失败类型 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| dependency_upgrade | noisy | 1 | partially_delivered | 50.0 | 50.0 |
| dependency_upgrade | noisy | 2 | partially_delivered | 50.0 | 50.0 |
| unit_test_regression | noisy | 1 | partially_delivered | 50.0 | 75.0 |
| unit_test_regression | noisy | 2 | partially_delivered | 50.0 | 75.0 |
| similar_error_different_root_cause | noisy | 1 | partially_delivered | 50.0 | 60.0 |
| similar_error_different_root_cause | noisy | 2 | partially_delivered | 50.0 | 60.0 |

### `asyncpg-driver-migration` — dependency_upgrade / noisy / L1 — partially_delivered

- 查询: Platform review failed our control plane: the component that reads and writes the robot state store is pinned to a client library line that went end-of-life back in 2021, and each of those round-trips stalls the whole asyncio loop, so the floor dashboard stutt
- 指标: R@10 50.0, R@100 50.0, FactRec@100 50.0, MsgRec@100 50.0
- 未送达的关键事实: `38 ms to 4 ms`; `200 simulated robots`; `PERSISTENCE_DRIVER=asyncpg`
  - top1 [snapshot]: [user] CU-344 came back red from the platform review. Two findings: our PostgreSQL access still runs on psycopg2-binary, a pin nobody has touched since 2021 that upstream
  - top2 [snapshot]: [user] Battery telemetry from the upper floor drops packets whenever the robots cross between access points — gaps of ten seconds or more, on both floors since Tuesday's 

### `asyncpg-driver-migration` — dependency_upgrade / noisy / L2 — partially_delivered

- 查询: Platform review failed our control plane: the component that reads and writes the robot state store is pinned to a client library line that went end-of-life back in 2021, and each of those round-trips stalls the whole asyncio loop, so the floor dashboard stutt
- 指标: R@10 50.0, R@100 50.0, FactRec@100 50.0, MsgRec@100 50.0
- 未送达的关键事实: `38 ms to 4 ms`; `200 simulated robots`; `PERSISTENCE_DRIVER=asyncpg`
  - top1 [snapshot]: [user] CU-344 came back red from the platform review. Two findings: our PostgreSQL access still runs on psycopg2-binary, a pin nobody has touched since 2021 that upstream
  - top2 [snapshot]: [user] Battery telemetry from the upper floor drops packets whenever the robots cross between access points — gaps of ten seconds or more, on both floors since Tuesday's 
  - top3 [snapshot]: [user] Prometheus stopped scraping half the scheduler pods after Tuesday's scale-out — the fleet dashboards have holes since then.  [assistant] The service monitor's labe

### `inhibit-anchor-test-regression` — unit_test_regression / noisy / L1 — partially_delivered

- 查询: 值班同学投诉：两条毫不相干的事件，一条把另一条压住了，该收到消息的人反而没收到。上个版本还没这个现象。帮忙查一下为什么压制范围变大了。
- 指标: R@10 50.0, R@100 50.0, FactRec@100 75.0, MsgRec@100 50.0
- 未送达的关键事实: `notify 包全绿`
  - top1 [snapshot]: [user] CI 挂了，internal/notify 下有个用例红了，同时值班那边也在投诉压制的问题，先从测试入手看。  [tool] $ go test ./internal/notify/ -run TestInhibitUnrelatedAlertsNotSuppressed -count=1 --- FAIL: TestInh
  - top2 [snapshot]: [user] 另一个事：看板断网重连后收不到实时推送，要手动刷新。  [assistant] 前端 WebSocket 重连后没有重新订阅主题，服务端照常推，客户端没挂上监听；补一个重连后重新订阅的逻辑即可，与通知链路无关。
  - top3 [snapshot]: [user] 这个改在哪儿？改动大吗？  [assistant] 在网关层的连接管理里，十几行的事，先走灰度。

### `inhibit-anchor-test-regression` — unit_test_regression / noisy / L2 — partially_delivered

- 查询: 值班同学投诉：两条毫不相干的事件，一条把另一条压住了，该收到消息的人反而没收到。上个版本还没这个现象。帮忙查一下为什么压制范围变大了。
- 指标: R@10 50.0, R@100 50.0, FactRec@100 75.0, MsgRec@100 50.0
- 未送达的关键事实: `notify 包全绿`
  - top1 [snapshot]: [user] CI 挂了，internal/notify 下有个用例红了，同时值班那边也在投诉压制的问题，先从测试入手看。  [tool] $ go test ./internal/notify/ -run TestInhibitUnrelatedAlertsNotSuppressed -count=1 --- FAIL: TestInh
  - top2 [snapshot]: [user] 另一个事：看板断网重连后收不到实时推送，要手动刷新。  [assistant] 前端 WebSocket 重连后没有重新订阅主题，服务端照常推，客户端没挂上监听；补一个重连后重新订阅的逻辑即可，与通知链路无关。
  - top3 [snapshot]: [user] 这个改在哪儿？改动大吗？  [assistant] 在网关层的连接管理里，十几行的事，先走灰度。

### `search-rejection-export-deep-paging` — similar_error_different_root_cause / noisy / L1 — partially_delivered

- 查询: 大促压测开始二十分钟后，search-api 大量超时，日志里又是 es_rejected_execution_exception，rejecting execution of searching。上半年集群也报过一回同样的异常，当时把批量调小、队列调大就压下去了，这次照方抓药完全没用，队列调大之后超时反而更多。帮我看看这次的拒绝到底发生在哪一侧、卡在什么环节，别再套老结论。
- 指标: R@10 50.0, R@100 50.0, FactRec@100 60.0, MsgRec@100 100.0
- 未送达的关键事实: ``search_after` 游标翻页`; `并发从 8 降到 2`
  - top1 [snapshot]: [user] 压测开始 20 分钟后 search-api 大面积超时，运营侧报表也刷不出来，日志刷屏： ElasticsearchStatusException[Elasticsearch exception [type=es_rejected_execution_exception, reason=rejecting executio
  - top2 [snapshot]: [user] 改造和错峰都上了，重跑一轮大促压测，流量模型跟上次一样。值班要一句能进发布说明的结论，别再靠人肉盯日志发现问题。  [assistant] 复测结论：导出改 `search_after` 游标并错峰后重跑大促压测，search 池 rejected 增长归零，search-api P99 从 2.4s 回到 320ms，全程
  - top3 [snapshot]: 再加一条 rejected 突增告警，以后这类问题要自动浮出来，别等压测才发现。

### `search-rejection-export-deep-paging` — similar_error_different_root_cause / noisy / L2 — partially_delivered

- 查询: 大促压测开始二十分钟后，search-api 大量超时，日志里又是 es_rejected_execution_exception，rejecting execution of searching。上半年集群也报过一回同样的异常，当时把批量调小、队列调大就压下去了，这次照方抓药完全没用，队列调大之后超时反而更多。帮我看看这次的拒绝到底发生在哪一侧、卡在什么环节，别再套老结论。
- 指标: R@10 50.0, R@100 50.0, FactRec@100 60.0, MsgRec@100 100.0
- 未送达的关键事实: ``search_after` 游标翻页`; `并发从 8 降到 2`
  - top1 [snapshot]: [user] 压测开始 20 分钟后 search-api 大面积超时，运营侧报表也刷不出来，日志刷屏： ElasticsearchStatusException[Elasticsearch exception [type=es_rejected_execution_exception, reason=rejecting executio
  - top2 [snapshot]: [user] 改造和错峰都上了，重跑一轮大促压测，流量模型跟上次一样。值班要一句能进发布说明的结论，别再靠人肉盯日志发现问题。  [assistant] 复测结论：导出改 `search_after` 游标并错峰后重跑大促压测，search 池 rejected 增长归零，search-api P99 从 2.4s 回到 320ms，全程
  - top3 [snapshot]: 再加一条 rejected 突增告警，以后这类问题要自动浮出来，别等压测才发现。


## 未运行 / 限制

- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
