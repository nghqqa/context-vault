# AML 代理评测报告 — 2026-12-21T04:47:53Z (套件: v2)

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `69a5d33ffd0d6f470494a633a9b7694c4526afb0`; Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-corpus/2 (V2 hard tasks)` seed=20261221, 分块 `official`, 指纹 `a41f02bc36525562…`;  8 仓库 / 40 任务 / 80 单元 (默认单元 80); 本次评估 60 单元, top_k=100; 有金标单元平均 2.291667 个证据组
- 峰值常驻内存: 132.2 MiB

## 检索方案

- **cv-aml** — B0 / D Context Vault 第一阶段 AML 完整路径 (HTTP /add → /search, strategy=legacy, 含记忆融合)
- **cv-ev-msg** — B1 消息级返回 (strategy=message; 无相邻扩展; 记忆关闭; 单条不设预算)
- **cv-ev-nb** — B2 消息级 + 固定相邻扩展 (不合并; 记忆关闭; 不设预算)
- **cv-ev-merge** — B3 消息级 + 相邻合并去重 (记忆关闭; 不设预算)
- **cv-ev-budget** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭)
- **cv-ev-full** — B4 + 全文索引档 (tool 回显与长消息全文进索引)
- **cv-ev-gov-only** — B4 + 错误证据治理 (只调排序, 不弃答; 记忆关闭)
- **cv-ev-abstain-observe** — B4 + 治理 + 弃答 observe (只上报置信特征, 不丢弃; 阈值曲线用)
- **cv-block-bm25** — 诊断: Context Vault 块级打分器对所有块排序, 按消息粒度返回整条消息 (第一阶段诊断上限)
- **keyword** — A 简单关键词检索 (消息级, IDF 加权)
- **bm25** — B 标准 BM25 (消息级, k1=1.2 b=0.75, 与 A 同一分词器)

## 方案对比 (主指标, 全部评估单元)

| 方案 | 有金标单元 | R@1 | R@5 | R@10 | R@20 | R@100 | MRR@10 | nDCG@10 | P@5 | FactRec@100 | 完整证据率 | MsgRec@100 | SessRec@100 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 48 | 9.7 | 19.4 | 19.4 | 19.4 | 19.4 | 26.7 | 20.7 | 10.8 | 22.0 | 12.5 | 19.4 | 100.0 |
| cv-aml | 50 | 14.0 | 23.3 | 23.3 | 23.3 | 23.3 | 41.7 | 28.5 | 13.6 | 28.7 | 12.0 | 24.7 | 96.0 |
| cv-ev-msg | 50 | 9.3 | 81.3 | 85.3 | 85.3 | 85.3 | 56.7 | 63.8 | 37.2 | 85.8 | 76.0 | 85.3 | 96.0 |
| cv-ev-nb | 50 | 64.0 | 92.7 | 92.7 | 92.7 | 92.7 | 91.7 | 72.2 | 29.6 | 94.4 | 88.0 | 92.7 | 96.0 |
| cv-ev-merge | 50 | 64.0 | 92.7 | 92.7 | 92.7 | 92.7 | 91.7 | 72.5 | 29.6 | 94.4 | 88.0 | 92.7 | 96.0 |
| cv-ev-budget | 50 | 52.0 | 80.7 | 80.7 | 80.7 | 80.7 | 83.7 | 67.2 | 28.0 | 83.4 | 76.0 | 92.7 | 96.0 |
| cv-ev-full | 50 | 52.0 | 80.7 | 80.7 | 80.7 | 80.7 | 84.0 | 67.3 | 28.0 | 83.4 | 76.0 | 92.7 | 96.0 |
| cv-ev-gov-only | 50 | 52.0 | 80.7 | 80.7 | 80.7 | 80.7 | 84.0 | 67.3 | 28.0 | 83.4 | 76.0 | 92.7 | 96.0 |
| cv-ev-abstain-observe | 50 | 52.0 | 80.7 | 80.7 | 80.7 | 80.7 | 84.0 | 67.3 | 28.0 | 83.4 | 76.0 | 92.7 | 96.0 |
| cv-block-bm25 | 50 | 9.3 | 65.3 | 69.3 | 69.3 | 69.3 | 50.7 | 58.7 | 34.8 | 70.8 | 60.0 | 85.3 | 96.0 |
| keyword | 50 | 6.7 | 64.7 | 70.0 | 70.0 | 70.0 | 47.5 | 52.8 | 30.8 | 69.0 | 60.0 | 70.0 | 88.0 |
| bm25 | 50 | 6.0 | 64.7 | 70.0 | 70.0 | 70.0 | 45.6 | 51.9 | 30.8 | 69.0 | 60.0 | 70.0 | 88.0 |

### Token 效率 (全部评估单元; 聚合比值, 分母 = 有金标单元的返回 token 总量)

| 方案 | 返回 token/次 | 返回条数/次 | 带事实证据条数/次 | 合并条目数/次 | 有效证据/千 token | 送达事实/千 token | 无金标误返回率 |
|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 79.521 | 1.854 | 0.542 | 0.021 | 6.812 | 14.671 | 100.0 |
| cv-aml | 90.380 | 1.980 | 0.680 | 0.020 | 7.524 | 16.375 | 80.0 |
| cv-ev-msg | 886.820 | 5.020 | 1.960 | 0.220 | 2.210 | 4.691 | 80.0 |
| cv-ev-nb | 2724.360 | 3.560 | 1.480 | 3.400 | 0.543 | 1.674 | 80.0 |
| cv-ev-merge | 1577.600 | 2.200 | 1.480 | 2.120 | 0.938 | 2.890 | 80.0 |
| cv-ev-budget | 682.900 | 2.200 | 1.400 | 2.120 | 2.050 | 6.033 | 80.0 |
| cv-ev-full | 708.120 | 2.260 | 1.400 | 2.180 | 1.977 | 5.818 | 80.0 |
| cv-ev-gov-only | 681.180 | 2.200 | 1.400 | 2.120 | 2.055 | 6.048 | 80.0 |
| cv-ev-abstain-observe | 681.180 | 2.200 | 1.400 | 2.120 | 2.055 | 6.048 | 80.0 |
| cv-block-bm25 | 359.180 | 5.020 | 1.840 | 0.220 | 5.123 | 9.912 | 80.0 |
| keyword | 783.840 | 4.620 | 1.680 | 0.220 | 2.143 | 4.338 | 80.0 |
| bm25 | 783.840 | 4.620 | 1.680 | 0.220 | 2.143 | 4.338 | 80.0 |

> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。

## Relevant vs Noisy

| 方案 | Rel R@1 | Rel R@10 | Rel R@100 | Rel FactRec@100 | Noisy R@1 | Noisy R@10 | Noisy R@100 | Noisy FactRec@100 | 鲁棒性比值* | 完全解决→跌落† |
|---|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 9.7 | 19.4 | 19.4 | 22.0 | 9.7 | 19.4 | 19.4 | 22.0 | 100.0 | 0.0 |
| cv-aml | 14.0 | 23.3 | 23.3 | 28.7 | 14.0 | 23.3 | 23.3 | 28.7 | 100.0 | 0.0 |
| cv-ev-msg | 9.3 | 85.3 | 85.3 | 85.8 | 9.3 | 85.3 | 85.3 | 85.8 | 100.0 | 0.0 |
| cv-ev-nb | 64.0 | 92.7 | 92.7 | 94.4 | 64.0 | 92.7 | 92.7 | 94.4 | 100.0 | 0.0 |
| cv-ev-merge | 64.0 | 92.7 | 92.7 | 94.4 | 64.0 | 92.7 | 92.7 | 94.4 | 100.0 | 0.0 |
| cv-ev-budget | 52.0 | 80.7 | 80.7 | 83.4 | 52.0 | 80.7 | 80.7 | 83.4 | 100.0 | 0.0 |
| cv-ev-full | 52.0 | 80.7 | 80.7 | 83.4 | 52.0 | 80.7 | 80.7 | 83.4 | 100.0 | 0.0 |
| cv-ev-gov-only | 52.0 | 80.7 | 80.7 | 83.4 | 52.0 | 80.7 | 80.7 | 83.4 | 100.0 | 0.0 |
| cv-ev-abstain-observe | 52.0 | 80.7 | 80.7 | 83.4 | 52.0 | 80.7 | 80.7 | 83.4 | 100.0 | 0.0 |
| cv-block-bm25 | 9.3 | 69.3 | 69.3 | 70.8 | 9.3 | 69.3 | 69.3 | 70.8 | 100.0 | 0.0 |
| keyword | 7.3 | 70.0 | 70.0 | 69.0 | 6.0 | 70.0 | 70.0 | 69.0 | 100.0 | 0.0 |
| bm25 | 6.0 | 70.0 | 70.0 | 69.0 | 6.0 | 70.0 | 70.0 | 69.0 | 100.0 | 0.0 |

* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, Noisy 下跌到 100% 以下的比例。

## 噪声强度曲线 (Noisy, 四档)

| 方案 | L1 低 (R@10 / FactRec@100) | L2 中低 | L3 中高 | L4 高 |
|---|---|---|---|---|
| cv-aml-nomem | 25.0 / 31.9 | 14.3 / 14.3 | 6.7 / 6.7 | 33.3 / 35.0 |
| cv-aml | 29.2 / 40.0 | 19.0 / 21.4 | 16.7 / 21.7 | 26.7 / 28.0 |
| cv-ev-msg | 75.0 / 75.6 | 100.0 / 100.0 | 100.0 / 100.0 | 66.7 / 68.0 |
| cv-ev-nb | 93.8 / 97.5 | 100.0 / 100.0 | 100.0 / 100.0 | 73.3 / 76.0 |
| cv-ev-merge | 93.8 / 97.5 | 100.0 / 100.0 | 100.0 / 100.0 | 73.3 / 76.0 |
| cv-ev-budget | 81.2 / 85.0 | 85.7 / 85.7 | 80.0 / 85.0 | 73.3 / 76.0 |
| cv-ev-full | 81.2 / 85.0 | 85.7 / 85.7 | 80.0 / 85.0 | 73.3 / 76.0 |
| cv-ev-gov-only | 81.2 / 85.0 | 85.7 / 85.7 | 80.0 / 85.0 | 73.3 / 76.0 |
| cv-ev-abstain-observe | 81.2 / 85.0 | 85.7 / 85.7 | 80.0 / 85.0 | 73.3 / 76.0 |
| cv-block-bm25 | 62.5 / 63.1 | 71.4 / 71.4 | 80.0 / 85.0 | 66.7 / 68.0 |
| keyword | 56.2 / 53.1 | 92.9 / 92.9 | 100.0 / 100.0 | 30.0 / 30.0 |
| bm25 | 56.2 / 53.1 | 92.9 / 92.9 | 100.0 / 100.0 | 30.0 / 30.0 |

## 分场景 (cv-ev-budget, 全部评估单元)

| 场景 | 单元 | R@10 | R@100 | FactRec@100 | 误导进前5 | 空返回 |
|---|---|---|---|---|---|---|
| api_compat_change | 2 | 100.0 | 100.0 | 100.0 | — | — |
| bug_fix | 22 | 78.8 | 78.8 | 82.3 | — | — |
| cache_invalidation | 2 | 0.0 | 0.0 | 0.0 | — | — |
| concurrency_lock | 2 | 100.0 | 100.0 | 100.0 | — | — |
| cross_session_experience | 2 | 100.0 | 100.0 | 100.0 | — | — |
| dependency_upgrade | 4 | 50.0 | 50.0 | 50.0 | — | — |
| feature_impl | 6 | 83.3 | 83.3 | 93.3 | — | — |
| no_relevant_history | 无金标 | — | — | — | 20.0 | 20.0 |
| similar_error_different_root_cause | 4 | 100.0 | 100.0 | 100.0 | — | — |
| stack_trace_root_cause | 2 | 100.0 | 100.0 | 100.0 | — | — |
| superseded_plan | 2 | 100.0 | 100.0 | 100.0 | — | — |
| unit_test_regression | 2 | 100.0 | 100.0 | 100.0 | — | — |

## 按困难标签 (R@100 / MRR@10 / 有金标单元)

| 方案 |
|---|
| cv-aml-nomem |
| cv-aml |
| cv-ev-msg |
| cv-ev-nb |
| cv-ev-merge |
| cv-ev-budget |
| cv-ev-full |
| cv-ev-gov-only |
| cv-ev-abstain-observe |
| cv-block-bm25 |
| keyword |
| bm25 |

## 语言 / 难度

| 方案 | 维度 | 取值 | 单元 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| cv-aml-nomem | language | en | 24 | 15.3 | 17.4 |
| cv-aml-nomem | language | zh | 24 | 23.6 | 26.7 |
| cv-aml-nomem | difficulty | hard | 48 | 19.4 | 22.0 |
| cv-aml | language | en | 26 | 17.9 | 23.7 |
| cv-aml | language | zh | 24 | 29.2 | 34.2 |
| cv-aml | difficulty | hard | 50 | 23.3 | 28.7 |
| cv-ev-msg | language | en | 26 | 89.7 | 89.2 |
| cv-ev-msg | language | zh | 24 | 80.6 | 82.1 |
| cv-ev-msg | difficulty | hard | 50 | 85.3 | 85.8 |
| cv-ev-nb | language | en | 26 | 92.3 | 92.3 |
| cv-ev-nb | language | zh | 24 | 93.1 | 96.7 |
| cv-ev-nb | difficulty | hard | 50 | 92.7 | 94.4 |
| cv-ev-merge | language | en | 26 | 92.3 | 92.3 |
| cv-ev-merge | language | zh | 24 | 93.1 | 96.7 |
| cv-ev-merge | difficulty | hard | 50 | 92.7 | 94.4 |
| cv-ev-budget | language | en | 26 | 76.9 | 78.8 |
| cv-ev-budget | language | zh | 24 | 84.7 | 88.3 |
| cv-ev-budget | difficulty | hard | 50 | 80.7 | 83.4 |
| cv-ev-full | language | en | 26 | 76.9 | 78.8 |
| cv-ev-full | language | zh | 24 | 84.7 | 88.3 |
| cv-ev-full | difficulty | hard | 50 | 80.7 | 83.4 |
| cv-ev-gov-only | language | en | 26 | 76.9 | 78.8 |
| cv-ev-gov-only | language | zh | 24 | 84.7 | 88.3 |
| cv-ev-gov-only | difficulty | hard | 50 | 80.7 | 83.4 |
| cv-ev-abstain-observe | language | en | 26 | 76.9 | 78.8 |
| cv-ev-abstain-observe | language | zh | 24 | 84.7 | 88.3 |
| cv-ev-abstain-observe | difficulty | hard | 50 | 80.7 | 83.4 |
| cv-block-bm25 | language | en | 26 | 66.7 | 68.1 |
| cv-block-bm25 | language | zh | 24 | 72.2 | 73.8 |
| cv-block-bm25 | difficulty | hard | 50 | 69.3 | 70.8 |
| keyword | language | en | 26 | 70.5 | 70.0 |
| keyword | language | zh | 24 | 69.4 | 67.9 |
| keyword | difficulty | hard | 50 | 70.0 | 69.0 |
| bm25 | language | en | 26 | 70.5 | 70.0 |
| bm25 | language | zh | 24 | 69.4 | 67.9 |
| bm25 | difficulty | hard | 50 | 70.0 | 69.0 |
## 工程记忆能力

| 方案 | 多证据单元 | 多证据 R@10 | 多证据 FactRec@100 | 噪声鲁棒性 | 过期证据 前5% / 压过有效证据% | 已证伪方案 前5% / 压过有效证据% | 无金标: 空返回% | 无金标: 误导进前5% | 无金标: 返回 token |
|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 40 | 23.3 | 26.4 | 100.0 | — / — | 100.0 / — | 0.0 | 12.5 | 45.125 |
| cv-aml | 42 | 27.8 | 34.2 | 100.0 | — / — | 100.0 / — | 20.0 | 10.0 | 41.100 |
| cv-ev-msg | 42 | 82.5 | 83.1 | 100.0 | — / — | 100.0 / — | 20.0 | 10.0 | 79.700 |
| cv-ev-nb | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 1005.300 |
| cv-ev-merge | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 994.700 |
| cv-ev-budget | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 335.400 |
| cv-ev-full | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 335.400 |
| cv-ev-gov-only | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 335.400 |
| cv-ev-abstain-observe | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 335.400 |
| cv-block-bm25 | 42 | 82.5 | 83.1 | 100.0 | — / — | 100.0 / — | 20.0 | 10.0 | 79.700 |
| keyword | 42 | 69.0 | 67.9 | 100.0 | — / — | 100.0 / — | 20.0 | 10.0 | 79.700 |
| bm25 | 42 | 69.0 | 67.9 | 100.0 | — / — | 100.0 / — | 20.0 | 10.0 | 79.700 |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | — | — | — | — | 0.806 | 1.157 | 1.371 | — | — | 79.521 | 1.854 |
| cv-aml | 30.957 | 128.407 | 141.731 | 15.0 | 6.618 | 7.921 | 8.075 | 172.8 | 232.9 | 90.380 | 1.980 |
| cv-ev-msg | 31.191 | 129.554 | 137.212 | 14.4 | 3.045 | 4.096 | 4.279 | 180.5 | 232.9 | 886.820 | 5.020 |
| cv-ev-nb | 31.131 | 134.399 | 138.237 | 14.9 | 3.094 | 5.458 | 6.457 | 174.7 | 232.9 | 2724.360 | 3.560 |
| cv-ev-merge | 30.922 | 129.088 | 143.851 | 14.8 | 2.957 | 4.434 | 4.587 | 175.8 | 232.9 | 1577.600 | 2.200 |
| cv-ev-budget | 31.000 | 127.279 | 133.482 | 14.8 | 4.134 | 5.827 | 7.242 | 175.6 | 232.9 | 682.900 | 2.200 |
| cv-ev-full | 33.068 | 132.769 | 138.054 | 14.9 | 4.068 | 5.657 | 6.520 | 174.8 | 235.3 | 708.120 | 2.260 |
| cv-ev-gov-only | 31.063 | 129.985 | 134.837 | 15.2 | 9.112 | 12.454 | 13.580 | 171.3 | 232.9 | 681.180 | 2.200 |
| cv-ev-abstain-observe | 31.568 | 129.073 | 134.138 | 14.7 | 9.195 | 12.773 | 14.077 | 177.1 | 232.9 | 681.180 | 2.200 |
| cv-block-bm25 | 28.023 | 31.601 | 33.828 | 32.9 | 1.038 | 1.654 | 1.758 | 78.9 | 232.9 | 359.180 | 5.020 |
| keyword | 0.301 | 0.982 | 1.184 | 2568.7 | 0.089 | 0.188 | 0.240 | 1.0 | 0.0 | 783.840 | 4.620 |
| bm25 | 0.285 | 1.051 | 1.206 | 2552.4 | 0.114 | 0.237 | 0.264 | 1.0 | 0.0 | 783.840 | 4.620 |

cv-aml 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.7 ms, p95 8.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-msg 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.3 ms, p95 8.3 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-nb 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.5 ms, p95 8.7 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-merge 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.4 ms, p95 8.3 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.7 ms, p95 9.0 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-full 服务重启后重新打开租户 (加载索引 + 记忆表): p50 25.2 ms, p95 31.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-gov-only 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.6 ms, p95 8.7 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-abstain-observe 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.5 ms, p95 8.6 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 弃答阈值曲线 (observe 方案: cv-ev-abstain-observe)

对记录下来的置信特征离线重放弃答判定。误弃答 = 有相关证据却返回空 (代价最高); 真负例空返回 = 无相关历史的查询返回空 (期望的行为)。

| min_union_coverage | 误弃答率 (有金标) | 真负例空返回率 (无金标) | 误返回率 (无金标) |
|---|---|---|---|
| 0.00 | 4.0 | 40.0 | 60.0 |
| 0.10 | 8.0 | 70.0 | 30.0 |
| 0.20 | 12.0 | 90.0 | 10.0 |
| 0.30 | 12.0 | 90.0 | 10.0 |
| 0.40 | 12.0 | 90.0 | 10.0 |
| 0.50 | 12.0 | 90.0 | 10.0 |
| 0.60 | 12.0 | 90.0 | 10.0 |
| 0.70 | 16.0 | 100.0 | 0.0 |
| 0.80 | 32.0 | 100.0 | 0.0 |
| 0.90 | 44.0 | 100.0 | 0.0 |
| 1.00 | 44.0 | 100.0 | 0.0 |


## 诊断实验

本次运行未包含诊断实验 (`--diagnostics`)。

## 代表性失败案例 (cv-ev-budget)

| 场景 | 条件 | 噪声 | 失败类型 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| dependency_upgrade | noisy | 4 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| bug_fix | noisy | 1 | retrieved_without_facts | 0.0 | 0.0 |
| bug_fix | relevant | 0 | retrieved_without_facts | 0.0 | 0.0 |
| cache_invalidation | noisy | 2 | retrieved_without_facts | 0.0 | 0.0 |
| cache_invalidation | relevant | 0 | retrieved_without_facts | 0.0 | 0.0 |
| bug_fix | noisy | 3 | partially_delivered | 0.0 | 25.0 |
| bug_fix | relevant | 0 | partially_delivered | 0.0 | 25.0 |
| feature_impl | noisy | 1 | partially_delivered | 50.0 | 80.0 |
| feature_impl | relevant | 0 | partially_delivered | 50.0 | 80.0 |
| bug_fix | noisy | 4 | partially_delivered | 66.7 | 80.0 |
| bug_fix | relevant | 0 | partially_delivered | 66.7 | 80.0 |

### `late-arrival-grace-in-chinese` — dependency_upgrade / noisy / L4 — not_retrieved

- 查询: 升级到新版的调度器以后，补数据的任务每天都会漏掉最后一小时的事件，最后是怎么处理的？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `the warehouse table for the last hour is not complete at 01:00:00`; `still being written`; `waits until io/snapshot.py reports a committed snapshot`; `grace period of up to ninety minutes`

### `late-arrival-grace-in-chinese` — dependency_upgrade / relevant / L0 — not_retrieved

- 查询: 升级到新版的调度器以后，补数据的任务每天都会漏掉最后一小时的事件，最后是怎么处理的？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `the warehouse table for the last hour is not complete at 01:00:00`; `still being written`; `waits until io/snapshot.py reports a committed snapshot`; `grace period of up to ninety minutes`

### `how-duplicates-were-removed` — bug_fix / noisy / L1 — retrieved_without_facts

- 查询: The duplicate feature rows are gone since the 20th. What exactly was changed to make that happen?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 100.0
- 未送达的关键事实: `run_scoped_then_rename`; `"append_enabled": false`; `every attempt writes to its own run-scoped path`; `publish is an atomic rename, never an append`
  - top1 [snapshot]: [user] The duplicate feature rows are gone since the 20th. What exactly was changed to make that happen? I only have the publish task log.  [tool] … collected 95 items te

### `how-duplicates-were-removed` — bug_fix / relevant / L0 — retrieved_without_facts

- 查询: The duplicate feature rows are gone since the 20th. What exactly was changed to make that happen?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 100.0
- 未送达的关键事实: `run_scoped_then_rename`; `"append_enabled": false`; `every attempt writes to its own run-scoped path`; `publish is an atomic rename, never an append`
  - top1 [snapshot]: [user] The duplicate feature rows are gone since the 20th. What exactly was changed to make that happen? I only have the publish task log.  [tool] … collected 95 items te

### `policy-cache-what-changed` — cache_invalidation / noisy / L2 — retrieved_without_facts

- 查询: 策略缓存串租户那个问题，上次上线到底改了什么？想看一下现在的缓存键长什么样。
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 100.0
- 未送达的关键事实: `auth/policy.py`; `key = f"policy:{tenant_id}:{role_id}"`; `POLICY_CACHE_TENANT_SCOPED`; `tenant_id is required for policy cache`
  - top1 [snapshot]: [user] 策略缓存串租户那个问题，上次上线到底改了什么？想看一下现在的缓存键长什么样。  [tool] $ 发布记录 回放 最近一次策略缓存修复 $ 回归测试 全量模块 详细模式 测试会话开始 共采集 75 条用例 策略判定模块 重复告警用例 第 00 条 执行通过 [  1%] 耗时 0.00 秒 策略判定模块 空输入用例 第 01

### `policy-cache-what-changed` — cache_invalidation / relevant / L0 — retrieved_without_facts

- 查询: 策略缓存串租户那个问题，上次上线到底改了什么？想看一下现在的缓存键长什么样。
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 100.0
- 未送达的关键事实: `auth/policy.py`; `key = f"policy:{tenant_id}:{role_id}"`; `POLICY_CACHE_TENANT_SCOPED`; `tenant_id is required for policy cache`
  - top1 [snapshot]: [user] 策略缓存串租户那个问题，上次上线到底改了什么？想看一下现在的缓存键长什么样。  [tool] $ 发布记录 回放 最近一次策略缓存修复 $ 回归测试 全量模块 详细模式 测试会话开始 共采集 75 条用例 策略判定模块 重复告警用例 第 00 条 执行通过 [  1%] 耗时 0.00 秒 策略判定模块 空输入用例 第 01

### `half-cent-rounding-diff` — bug_fix / noisy / L3 — partially_delivered

- 查询: Which change in billing/rounding.py fixed the half-cent rounding mismatch between the CSV export and the invoices? I need to see the actual code that changed.
- 指标: R@10 0.0, R@100 0.0, FactRec@100 25.0, MsgRec@100 100.0
- 未送达的关键事实: `ROUND_HALF_UP`; `to_integral_value(rounding=ROUND_HALF_UP)`; `exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP)`
  - top1 [snapshot]: [user] Which change in billing/rounding.py fixed the half-cent rounding mismatch between the CSV export and the invoices? I need to see the actual code that changed.  [to
  - top2 [snapshot]: [user] The CSV export shows 12.5 for amounts below ten euros. Was that the rounding change?  [assistant] No, that is formatting: billing/exports.py writes the amount with
  - top3 [snapshot]: [user] The reconcile backfill also hit DeadlockDetectedError, on billing/reconcile.py this time. Same fix?  [assistant] No. Here the deadlock comes from gap locks: the ba

### `half-cent-rounding-diff` — bug_fix / relevant / L0 — partially_delivered

- 查询: Which change in billing/rounding.py fixed the half-cent rounding mismatch between the CSV export and the invoices? I need to see the actual code that changed.
- 指标: R@10 0.0, R@100 0.0, FactRec@100 25.0, MsgRec@100 100.0
- 未送达的关键事实: `ROUND_HALF_UP`; `to_integral_value(rounding=ROUND_HALF_UP)`; `exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP)`
  - top1 [snapshot]: [user] Which change in billing/rounding.py fixed the half-cent rounding mismatch between the CSV export and the invoices? I need to see the actual code that changed.  [to

### `reservation-hold-decision` — feature_impl / noisy / L1 — partially_delivered

- 查询: Is there a way to put a stock reservation on hold without releasing it back to the pool? What did we decide, and where is the entry point?
- 指标: R@10 50.0, R@100 50.0, FactRec@100 80.0, MsgRec@100 50.0
- 未送达的关键事实: `对账任务只处理已释放和已过期的预留`
  - top1 [snapshot]: [user] 那就加一个挂起状态，方案你定一下。  [assistant] 决定：预留新增「挂起」状态。挂起期间不释放回可售池，也不计入可以超时回收的范围；超过 48 小时还没有恢复的挂起预留自动释放。入口在 outbound/hold.py，对外提供挂起和恢复两个方法。

### `reservation-hold-decision` — feature_impl / relevant / L0 — partially_delivered

- 查询: Is there a way to put a stock reservation on hold without releasing it back to the pool? What did we decide, and where is the entry point?
- 指标: R@10 50.0, R@100 50.0, FactRec@100 80.0, MsgRec@100 50.0
- 未送达的关键事实: `对账任务只处理已释放和已过期的预留`
  - top1 [snapshot]: [user] 那就加一个挂起状态，方案你定一下。  [assistant] 决定：预留新增「挂起」状态。挂起期间不释放回可售池，也不计入可以超时回收的范围；超过 48 小时还没有恢复的挂起预留自动释放。入口在 outbound/hold.py，对外提供挂起和恢复两个方法。

### `org-sync-loses-access-in-english` — bug_fix / noisy / L4 — partially_delivered

- 查询: After the org structure sync ran last night, users lost access to projects they should still have. What was the actual cause and how was it fixed?
- 指标: R@10 66.7, R@100 66.7, FactRec@100 80.0, MsgRec@100 66.7
- 未送达的关键事实: `同步期间权限判定全部正常`
  - top1 [snapshot]: [user] 昨天夜里组织架构同步之后，很多人反馈本来能进的项目进不去了。  [tool] $ 同步任务日志 摘要 删除旧关系 18420 条 写入新关系 17931 条 耗时 41 秒  中间状态持续 41 秒 期间权限判定请求数 81204 次  [assistant] 根因：sync/org.py 同步的时候先把旧的关系全部删掉，再

### `org-sync-loses-access-in-english` — bug_fix / relevant / L0 — partially_delivered

- 查询: After the org structure sync ran last night, users lost access to projects they should still have. What was the actual cause and how was it fixed?
- 指标: R@10 66.7, R@100 66.7, FactRec@100 80.0, MsgRec@100 66.7
- 未送达的关键事实: `同步期间权限判定全部正常`
  - top1 [snapshot]: [user] 昨天夜里组织架构同步之后，很多人反馈本来能进的项目进不去了。  [tool] $ 同步任务日志 摘要 删除旧关系 18420 条 写入新关系 17931 条 耗时 41 秒  中间状态持续 41 秒 期间权限判定请求数 81204 次  [assistant] 根因：sync/org.py 同步的时候先把旧的关系全部删掉，再


## 未运行 / 限制

- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
