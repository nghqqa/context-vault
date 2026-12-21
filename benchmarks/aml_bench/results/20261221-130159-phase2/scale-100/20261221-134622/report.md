# AML 代理评测报告 — 2026-12-21T05:46:22Z (套件: scale, 100 条历史会话)

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `79c363c13932f61b4c1e8efb8a5798241fb2b579`; Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-scale/1` seed=20261221, 分块 `official`,  — 仓库 / — 任务 / {'10': {'units': 8, 'sessions': 10, 'requests_per_unit_mean': 10.0, 'words_per_unit_mean': 2391.9, 'messages_per_unit_mean': 37.5, 'families': ['lexical_gap', 'same_error_different_module', 'long_failure_chain', 'diff_only', 'complementary_multi_evidence', 'three_session_conclusion', 'sibling_bugs_same_repo', 'fix_buried_in_tool_output']}, '50': {'units': 8, 'sessions': 50, 'requests_per_unit_mean': 50.0, 'words_per_unit_mean': 10715.5, 'messages_per_unit_mean': 184.4, 'families': ['lexical_gap', 'same_error_different_module', 'long_failure_chain', 'diff_only', 'complementary_multi_evidence', 'three_session_conclusion', 'sibling_bugs_same_repo', 'fix_buried_in_tool_output']}, '100': {'units': 8, 'sessions': 100, 'requests_per_unit_mean': 100.0, 'words_per_unit_mean': 21581.8, 'messages_per_unit_mean': 370.5, 'families': ['lexical_gap', 'same_error_different_module', 'long_failure_chain', 'diff_only', 'complementary_multi_evidence', 'three_session_conclusion', 'sibling_bugs_same_repo', 'fix_buried_in_tool_output']}, '500': {'units': 8, 'sessions': 500, 'requests_per_unit_mean': 500.0, 'words_per_unit_mean': 103833.1, 'messages_per_unit_mean': 1849.2, 'families': ['lexical_gap', 'same_error_different_module', 'long_failure_chain', 'diff_only', 'complementary_multi_evidence', 'three_session_conclusion', 'sibling_bugs_same_repo', 'fix_buried_in_tool_output']}} 单元 ; 本次评估 8 单元, top_k=100; 有金标单元平均 2.125 个证据组
- 峰值常驻内存: 141.8 MiB

## 检索方案

- **cv-aml** — B0 / D Context Vault 第一阶段 AML 完整路径 (HTTP /add → /search, strategy=legacy, 含记忆融合)
- **cv-ev-msg** — B1 消息级返回 (strategy=message; 无相邻扩展; 记忆关闭; 单条不设预算)
- **cv-ev-budget** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭)
- **cv-ev-budget@2048** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=2048]
- **cv-ev-final@2048** — 终版配置: B4 + 规则记忆投票 + 治理重排 (不弃答); 总预算见 @N [budget_tokens=2048]
- **keyword** — A 简单关键词检索 (消息级, IDF 加权)
- **bm25** — B 标准 BM25 (消息级, k1=1.2 b=0.75, 与 A 同一分词器)

## 方案对比 (主指标, 全部评估单元)

| 方案 | 有金标单元 | R@1 | R@5 | R@10 | R@20 | R@100 | MRR@10 | nDCG@10 | P@5 | FactRec@100 | 完整证据率 | MsgRec@100 | SessRec@100 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 8 | 0.0 | 16.7 | 16.7 | 16.7 | 16.7 | 12.5 | 12.9 | 10.0 | 16.7 | 12.5 | 16.7 | 100.0 |
| cv-aml | 8 | 10.4 | 22.9 | 22.9 | 22.9 | 22.9 | 40.6 | 29.2 | 15.0 | 29.2 | 12.5 | 27.1 | 100.0 |
| cv-ev-msg | 8 | 0.0 | 35.4 | 64.6 | 70.8 | 95.8 | 26.8 | 40.0 | 20.0 | 95.0 | 87.5 | 95.8 | 100.0 |
| cv-ev-budget | 8 | 60.4 | 93.8 | 93.8 | 93.8 | 100.0 | 87.5 | 72.3 | 30.0 | 100.0 | 100.0 | 100.0 | 100.0 |
| cv-ev-budget@2048 | 8 | 60.4 | 89.6 | 89.6 | 89.6 | 89.6 | 87.5 | 69.8 | 27.5 | 89.6 | 75.0 | 89.6 | 100.0 |
| cv-ev-final@2048 | 8 | 22.9 | 41.7 | 41.7 | 41.7 | 41.7 | 43.8 | 33.8 | 17.5 | 41.7 | 25.0 | 41.7 | 50.0 |
| keyword | 8 | 8.3 | 47.9 | 64.6 | 70.8 | 77.1 | 43.5 | 48.5 | 22.5 | 76.2 | 62.5 | 77.1 | 100.0 |
| bm25 | 8 | 0.0 | 35.4 | 70.8 | 70.8 | 77.1 | 28.6 | 43.5 | 20.0 | 76.2 | 62.5 | 77.1 | 100.0 |

### Token 效率 (全部评估单元; 聚合比值, 分母 = 有金标单元的返回 token 总量)

| 方案 | 返回 token/次 | 返回条数/次 | 带事实证据条数/次 | 合并条目数/次 | 有效证据/千 token | 送达事实/千 token | 无金标误返回率 |
|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 2581.500 | 40.250 | 0.500 | 0.250 | 0.194 | 0.387 | — |
| cv-aml | 2927.000 | 44.375 | 0.750 | 0.250 | 0.256 | 0.512 | — |
| cv-ev-msg | 6699.000 | 67.875 | 2.125 | 0.750 | 0.317 | 0.690 | — |
| cv-ev-budget | 13171.875 | 46.250 | 1.625 | 44.125 | 0.123 | 0.370 | — |
| cv-ev-budget@2048 | 1654.375 | 4.250 | 1.375 | 4.000 | 0.831 | 2.569 | — |
| cv-ev-final@2048 | 1846.125 | 5.375 | 0.875 | 5.250 | 0.474 | 1.083 | — |
| keyword | 4822.250 | 50.875 | 1.875 | 0.125 | 0.389 | 0.778 | — |
| bm25 | 4822.250 | 50.875 | 1.875 | 0.125 | 0.389 | 0.778 | — |

> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。

## Relevant vs Noisy

| 方案 | Rel R@1 | Rel R@10 | Rel R@100 | Rel FactRec@100 | Noisy R@1 | Noisy R@10 | Noisy R@100 | Noisy FactRec@100 | 鲁棒性比值* | 完全解决→跌落† |
|---|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | — | — | — | — | — | — | — | — | — | — |
| cv-aml | — | — | — | — | — | — | — | — | — | — |
| cv-ev-msg | — | — | — | — | — | — | — | — | — | — |
| cv-ev-budget | — | — | — | — | — | — | — | — | — | — |
| cv-ev-budget@2048 | — | — | — | — | — | — | — | — | — | — |
| cv-ev-final@2048 | — | — | — | — | — | — | — | — | — | — |
| keyword | — | — | — | — | — | — | — | — | — | — |
| bm25 | — | — | — | — | — | — | — | — | — | — |

* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, Noisy 下跌到 100% 以下的比例。

## 分场景 (cv-ev-budget, 全部评估单元)

| 场景 | 单元 | R@10 | R@100 | FactRec@100 | 误导进前5 | 空返回 |
|---|---|---|---|---|---|---|
| bug_fix | 5 | 90.0 | 100.0 | 100.0 | — | — |
| cross_session_experience | 1 | 100.0 | 100.0 | 100.0 | — | — |
| feature_impl | 1 | 100.0 | 100.0 | 100.0 | — | — |
| unit_test_regression | 1 | 100.0 | 100.0 | 100.0 | — | — |

## 按困难标签 (R@100 / MRR@10 / 有金标单元)

| 方案 |
|---|
| cv-aml-nomem |
| cv-aml |
| cv-ev-msg |
| cv-ev-budget |
| cv-ev-budget@2048 |
| cv-ev-final@2048 |
| keyword |
| bm25 |

## 语言 / 难度

| 方案 | 维度 | 取值 | 单元 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| cv-aml-nomem | language | en | 8 | 16.7 | 16.7 |
| cv-aml-nomem | difficulty | hard | 8 | 16.7 | 16.7 |
| cv-aml | language | en | 8 | 22.9 | 29.2 |
| cv-aml | difficulty | hard | 8 | 22.9 | 29.2 |
| cv-ev-msg | language | en | 8 | 64.6 | 95.0 |
| cv-ev-msg | difficulty | hard | 8 | 64.6 | 95.0 |
| cv-ev-budget | language | en | 8 | 93.8 | 100.0 |
| cv-ev-budget | difficulty | hard | 8 | 93.8 | 100.0 |
| cv-ev-budget@2048 | language | en | 8 | 89.6 | 89.6 |
| cv-ev-budget@2048 | difficulty | hard | 8 | 89.6 | 89.6 |
| cv-ev-final@2048 | language | en | 8 | 41.7 | 41.7 |
| cv-ev-final@2048 | difficulty | hard | 8 | 41.7 | 41.7 |
| keyword | language | en | 8 | 64.6 | 76.2 |
| keyword | difficulty | hard | 8 | 64.6 | 76.2 |
| bm25 | language | en | 8 | 70.8 | 76.2 |
| bm25 | difficulty | hard | 8 | 70.8 | 76.2 |
## 工程记忆能力

| 方案 | 多证据单元 | 多证据 R@10 | 多证据 FactRec@100 | 噪声鲁棒性 | 过期证据 前5% / 压过有效证据% | 已证伪方案 前5% / 压过有效证据% | 无金标: 空返回% | 无金标: 误导进前5% | 无金标: 返回 token |
|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 6 | 22.2 | 22.2 | — | — / — | — / — | — | — | — |
| cv-aml | 6 | 30.6 | 38.9 | — | — / — | — / — | — | — | — |
| cv-ev-msg | 6 | 69.4 | 93.3 | — | — / — | — / — | — | — | — |
| cv-ev-budget | 6 | 91.7 | 100.0 | — | — / — | — / — | — | — | — |
| cv-ev-budget@2048 | 6 | 86.1 | 86.1 | — | — / — | — / — | — | — | — |
| cv-ev-final@2048 | 6 | 55.6 | 55.6 | — | — / — | — / — | — | — | — |
| keyword | 6 | 69.4 | 85.0 | — | — / — | — / — | — | — | — |
| bm25 | 6 | 77.8 | 85.0 | — | — / — | — / — | — | — | — |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | — | — | — | — | 1.721 | 3.954 | 3.954 | — | — | 2581.500 | 40.250 |
| cv-aml | 24.688 | 32.546 | 92.073 | 37.8 | 12.862 | 18.157 | 18.157 | 2642.1 | 999.2 | 2927.000 | 44.375 |
| cv-ev-msg | 24.035 | 32.044 | 44.538 | 39.0 | 10.931 | 20.551 | 20.551 | 2565.0 | 1000.2 | 6699.000 | 67.875 |
| cv-ev-budget | 24.187 | 32.230 | 99.547 | 37.6 | 18.710 | 36.939 | 36.939 | 2659.1 | 1000.2 | 13171.875 | 46.250 |
| cv-ev-budget@2048 | 24.931 | 33.793 | 94.222 | 36.6 | 5.379 | 9.534 | 9.534 | 2731.6 | 1001.2 | 1654.375 | 4.250 |
| cv-ev-final@2048 | 26.018 | 34.056 | 111.309 | 34.3 | 29.027 | 40.063 | 40.063 | 2916.3 | 1001.2 | 1846.125 | 5.375 |
| keyword | 0.115 | 0.534 | 0.903 | 5726.6 | 0.658 | 1.095 | 1.095 | 17.5 | 0.0 | 4822.250 | 50.875 |
| bm25 | 0.090 | 0.458 | 0.682 | 6922.3 | 0.465 | 1.782 | 1.782 | 14.4 | 0.0 | 4822.250 | 50.875 |

cv-aml 服务重启后重新打开租户 (加载索引 + 记忆表): p50 12.9 ms, p95 23.8 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-msg 服务重启后重新打开租户 (加载索引 + 记忆表): p50 15.2 ms, p95 21.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget 服务重启后重新打开租户 (加载索引 + 记忆表): p50 17.9 ms, p95 22.4 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 17.5 ms, p95 23.8 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-final@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 18.8 ms, p95 23.7 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 诊断实验

本次运行未包含诊断实验 (`--diagnostics`)。

## 代表性失败案例 (cv-ev-budget)

cv-ev-budget 在全部有金标单元上 R@100 = 100%, 无失败案例。

## 未运行 / 限制

- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
