# AML 代理评测报告 — 2026-12-21T04:49:35Z (套件: v2)

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `69a5d33ffd0d6f470494a633a9b7694c4526afb0`; Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-corpus/2 (V2 hard tasks)` seed=20261221, 分块 `official`, 指纹 `a41f02bc36525562…`;  8 仓库 / 40 任务 / 80 单元 (默认单元 80); 本次评估 60 单元, top_k=100; 有金标单元平均 2.32 个证据组
- 峰值常驻内存: 132.2 MiB

## 检索方案

- **cv-ev-budget@512** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=512]
- **cv-ev-budget@1024** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=1024]
- **cv-ev-budget@2048** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=2048]
- **cv-ev-budget@4096** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=4096]
- **cv-ev-budget@8192** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=8192]
- **cv-ev-budget-mem@2048** — B4 + 规则记忆投票 (memory=boost) [budget_tokens=2048]
- **cv-ev-gov-only@2048** — B4 + 错误证据治理 (只调排序, 不弃答; 记忆关闭) [budget_tokens=2048]
- **cv-ev-full@2048** — B4 + 全文索引档 (tool 回显与长消息全文进索引) [budget_tokens=2048]
- **keyword@2048** — A 简单关键词检索 (消息级, IDF 加权) [budget_tokens=2048]
- **bm25@2048** — B 标准 BM25 (消息级, k1=1.2 b=0.75, 与 A 同一分词器) [budget_tokens=2048]

## 方案对比 (主指标, 全部评估单元)

| 方案 | 有金标单元 | R@1 | R@5 | R@10 | R@20 | R@100 | MRR@10 | nDCG@10 | P@5 | FactRec@100 | 完整证据率 | MsgRec@100 | SessRec@100 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 50 | 24.7 | 29.0 | 29.0 | 29.0 | 29.0 | 44.0 | 29.2 | 10.8 | 32.3 | 14.0 | 29.0 | 96.0 |
| cv-ev-budget@1024 | 50 | 52.0 | 78.3 | 78.3 | 78.3 | 78.3 | 83.7 | 65.7 | 26.8 | 81.1 | 70.0 | 90.3 | 96.0 |
| cv-ev-budget@2048 | 50 | 52.0 | 80.7 | 80.7 | 80.7 | 80.7 | 83.7 | 67.2 | 28.0 | 83.4 | 76.0 | 92.7 | 96.0 |
| cv-ev-budget@4096 | 50 | 52.0 | 80.7 | 80.7 | 80.7 | 80.7 | 83.7 | 67.2 | 28.0 | 83.4 | 76.0 | 92.7 | 96.0 |
| cv-ev-budget@8192 | 50 | 52.0 | 80.7 | 80.7 | 80.7 | 80.7 | 83.7 | 67.2 | 28.0 | 83.4 | 76.0 | 92.7 | 96.0 |
| cv-ev-budget-mem@2048 | 50 | 51.3 | 79.3 | 79.3 | 79.3 | 79.3 | 85.3 | 70.5 | 29.6 | 82.6 | 72.0 | 91.3 | 96.0 |
| cv-ev-gov-only@2048 | 50 | 52.0 | 80.7 | 80.7 | 80.7 | 80.7 | 84.0 | 67.3 | 28.0 | 83.4 | 76.0 | 92.7 | 96.0 |
| cv-ev-full@2048 | 50 | 52.0 | 80.7 | 80.7 | 80.7 | 80.7 | 84.0 | 67.3 | 28.0 | 83.4 | 76.0 | 92.7 | 96.0 |
| keyword@2048 | 50 | 6.7 | 60.7 | 66.0 | 66.0 | 66.0 | 45.5 | 50.3 | 30.0 | 65.0 | 56.0 | 66.0 | 88.0 |
| bm25@2048 | 50 | 6.0 | 60.7 | 66.0 | 66.0 | 66.0 | 43.6 | 49.4 | 30.0 | 65.0 | 56.0 | 66.0 | 88.0 |

### Token 效率 (全部评估单元; 聚合比值, 分母 = 有金标单元的返回 token 总量)

| 方案 | 返回 token/次 | 返回条数/次 | 带事实证据条数/次 | 合并条目数/次 | 有效证据/千 token | 送达事实/千 token | 无金标误返回率 |
|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 174.220 | 1.100 | 0.540 | 0.640 | 3.099 | 8.265 | 80.0 |
| cv-ev-budget@1024 | 623.400 | 2.000 | 1.340 | 1.920 | 2.150 | 6.416 | 80.0 |
| cv-ev-budget@2048 | 682.900 | 2.200 | 1.400 | 2.120 | 2.050 | 6.033 | 80.0 |
| cv-ev-budget@4096 | 682.900 | 2.200 | 1.400 | 2.120 | 2.050 | 6.033 | 80.0 |
| cv-ev-budget@8192 | 682.900 | 2.200 | 1.400 | 2.120 | 2.050 | 6.033 | 80.0 |
| cv-ev-budget-mem@2048 | 669.460 | 2.280 | 1.480 | 2.120 | 2.211 | 6.095 | 80.0 |
| cv-ev-gov-only@2048 | 681.180 | 2.200 | 1.400 | 2.120 | 2.055 | 6.048 | 80.0 |
| cv-ev-full@2048 | 708.120 | 2.260 | 1.400 | 2.180 | 1.977 | 5.818 | 80.0 |
| keyword@2048 | 631.660 | 4.480 | 1.640 | 0.140 | 2.596 | 5.129 | 80.0 |
| bm25@2048 | 660.760 | 4.340 | 1.640 | 0.120 | 2.482 | 4.903 | 80.0 |

> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。

## Relevant vs Noisy

| 方案 | Rel R@1 | Rel R@10 | Rel R@100 | Rel FactRec@100 | Noisy R@1 | Noisy R@10 | Noisy R@100 | Noisy FactRec@100 | 鲁棒性比值* | 完全解决→跌落† |
|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 24.7 | 30.0 | 30.0 | 33.3 | 24.7 | 28.0 | 28.0 | 31.3 | 95.5 | 4.0 |
| cv-ev-budget@1024 | 52.0 | 79.3 | 79.3 | 82.1 | 52.0 | 77.3 | 77.3 | 80.1 | 97.7 | 4.0 |
| cv-ev-budget@2048 | 52.0 | 80.7 | 80.7 | 83.4 | 52.0 | 80.7 | 80.7 | 83.4 | 100.0 | 0.0 |
| cv-ev-budget@4096 | 52.0 | 80.7 | 80.7 | 83.4 | 52.0 | 80.7 | 80.7 | 83.4 | 100.0 | 0.0 |
| cv-ev-budget@8192 | 52.0 | 80.7 | 80.7 | 83.4 | 52.0 | 80.7 | 80.7 | 83.4 | 100.0 | 0.0 |
| cv-ev-budget-mem@2048 | 51.3 | 79.3 | 79.3 | 82.6 | 51.3 | 79.3 | 79.3 | 82.6 | 100.0 | 0.0 |
| cv-ev-gov-only@2048 | 52.0 | 80.7 | 80.7 | 83.4 | 52.0 | 80.7 | 80.7 | 83.4 | 100.0 | 0.0 |
| cv-ev-full@2048 | 52.0 | 80.7 | 80.7 | 83.4 | 52.0 | 80.7 | 80.7 | 83.4 | 100.0 | 0.0 |
| keyword@2048 | 7.3 | 66.0 | 66.0 | 65.0 | 6.0 | 66.0 | 66.0 | 65.0 | 100.0 | 0.0 |
| bm25@2048 | 6.0 | 66.0 | 66.0 | 65.0 | 6.0 | 66.0 | 66.0 | 65.0 | 100.0 | 0.0 |

* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, Noisy 下跌到 100% 以下的比例。

## 噪声强度曲线 (Noisy, 四档)

| 方案 | L1 低 (R@10 / FactRec@100) | L2 中低 | L3 中高 | L4 高 |
|---|---|---|---|---|
| cv-ev-budget@512 | 16.7 / 23.5 | 40.5 / 40.5 | 20.0 / 20.0 | 36.7 / 42.0 |
| cv-ev-budget@1024 | 81.2 / 85.0 | 85.7 / 85.7 | 73.3 / 78.3 | 63.3 / 66.0 |
| cv-ev-budget@2048 | 81.2 / 85.0 | 85.7 / 85.7 | 80.0 / 85.0 | 73.3 / 76.0 |
| cv-ev-budget@4096 | 81.2 / 85.0 | 85.7 / 85.7 | 80.0 / 85.0 | 73.3 / 76.0 |
| cv-ev-budget@8192 | 81.2 / 85.0 | 85.7 / 85.7 | 80.0 / 85.0 | 73.3 / 76.0 |
| cv-ev-budget-mem@2048 | 77.1 / 82.5 | 85.7 / 85.7 | 80.0 / 85.0 | 73.3 / 76.0 |
| cv-ev-gov-only@2048 | 81.2 / 85.0 | 85.7 / 85.7 | 80.0 / 85.0 | 73.3 / 76.0 |
| cv-ev-full@2048 | 81.2 / 85.0 | 85.7 / 85.7 | 80.0 / 85.0 | 73.3 / 76.0 |
| keyword@2048 | 56.2 / 53.1 | 78.6 / 78.6 | 100.0 / 100.0 | 30.0 / 30.0 |
| bm25@2048 | 56.2 / 53.1 | 78.6 / 78.6 | 100.0 / 100.0 | 30.0 / 30.0 |

## 分场景 (cv-ev-budget@512, 全部评估单元)

| 场景 | 单元 | R@10 | R@100 | FactRec@100 | 误导进前5 | 空返回 |
|---|---|---|---|---|---|---|
| api_compat_change | 2 | 100.0 | 100.0 | 100.0 | — | — |
| bug_fix | 22 | 31.1 | 31.1 | 33.5 | — | — |
| cache_invalidation | 2 | 0.0 | 0.0 | 0.0 | — | — |
| concurrency_lock | 2 | 0.0 | 0.0 | 0.0 | — | — |
| cross_session_experience | 2 | 33.3 | 33.3 | 33.3 | — | — |
| dependency_upgrade | 4 | 0.0 | 0.0 | 0.0 | — | — |
| feature_impl | 6 | 33.3 | 33.3 | 43.3 | — | — |
| no_relevant_history | 无金标 | — | — | — | 10.0 | 20.0 |
| similar_error_different_root_cause | 4 | 0.0 | 0.0 | 0.0 | — | — |
| stack_trace_root_cause | 2 | 100.0 | 100.0 | 100.0 | — | — |
| superseded_plan | 2 | 50.0 | 50.0 | 75.0 | — | — |
| unit_test_regression | 2 | 0.0 | 0.0 | 0.0 | — | — |

## 按困难标签 (R@100 / MRR@10 / 有金标单元)

| 方案 |
|---|
| cv-ev-budget@512 |
| cv-ev-budget@1024 |
| cv-ev-budget@2048 |
| cv-ev-budget@4096 |
| cv-ev-budget@8192 |
| cv-ev-budget-mem@2048 |
| cv-ev-gov-only@2048 |
| cv-ev-full@2048 |
| keyword@2048 |
| bm25@2048 |

## 语言 / 难度

| 方案 | 维度 | 取值 | 单元 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| cv-ev-budget@512 | language | en | 26 | 27.6 | 29.5 |
| cv-ev-budget@512 | language | zh | 24 | 30.6 | 35.3 |
| cv-ev-budget@512 | difficulty | hard | 50 | 29.0 | 32.3 |
| cv-ev-budget@1024 | language | en | 26 | 72.4 | 74.4 |
| cv-ev-budget@1024 | language | zh | 24 | 84.7 | 88.3 |
| cv-ev-budget@1024 | difficulty | hard | 50 | 78.3 | 81.1 |
| cv-ev-budget@2048 | language | en | 26 | 76.9 | 78.8 |
| cv-ev-budget@2048 | language | zh | 24 | 84.7 | 88.3 |
| cv-ev-budget@2048 | difficulty | hard | 50 | 80.7 | 83.4 |
| cv-ev-budget@4096 | language | en | 26 | 76.9 | 78.8 |
| cv-ev-budget@4096 | language | zh | 24 | 84.7 | 88.3 |
| cv-ev-budget@4096 | difficulty | hard | 50 | 80.7 | 83.4 |
| cv-ev-budget@8192 | language | en | 26 | 76.9 | 78.8 |
| cv-ev-budget@8192 | language | zh | 24 | 84.7 | 88.3 |
| cv-ev-budget@8192 | difficulty | hard | 50 | 80.7 | 83.4 |
| cv-ev-budget-mem@2048 | language | en | 26 | 76.9 | 78.8 |
| cv-ev-budget-mem@2048 | language | zh | 24 | 81.9 | 86.7 |
| cv-ev-budget-mem@2048 | difficulty | hard | 50 | 79.3 | 82.6 |
| cv-ev-gov-only@2048 | language | en | 26 | 76.9 | 78.8 |
| cv-ev-gov-only@2048 | language | zh | 24 | 84.7 | 88.3 |
| cv-ev-gov-only@2048 | difficulty | hard | 50 | 80.7 | 83.4 |
| cv-ev-full@2048 | language | en | 26 | 76.9 | 78.8 |
| cv-ev-full@2048 | language | zh | 24 | 84.7 | 88.3 |
| cv-ev-full@2048 | difficulty | hard | 50 | 80.7 | 83.4 |
| keyword@2048 | language | en | 26 | 70.5 | 70.0 |
| keyword@2048 | language | zh | 24 | 61.1 | 59.6 |
| keyword@2048 | difficulty | hard | 50 | 66.0 | 65.0 |
| bm25@2048 | language | en | 26 | 70.5 | 70.0 |
| bm25@2048 | language | zh | 24 | 61.1 | 59.6 |
| bm25@2048 | difficulty | hard | 50 | 66.0 | 65.0 |
## 工程记忆能力

| 方案 | 多证据单元 | 多证据 R@10 | 多证据 FactRec@100 | 噪声鲁棒性 | 过期证据 前5% / 压过有效证据% | 已证伪方案 前5% / 压过有效证据% | 无金标: 空返回% | 无金标: 误导进前5% | 无金标: 返回 token |
|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 42 | 29.8 | 33.7 | 95.5 | — / — | 100.0 / — | 20.0 | 10.0 | 204.600 |
| cv-ev-budget@1024 | 42 | 88.5 | 90.6 | 97.7 | — / — | 100.0 / — | 20.0 | 20.0 | 335.400 |
| cv-ev-budget@2048 | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 335.400 |
| cv-ev-budget@4096 | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 335.400 |
| cv-ev-budget@8192 | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 335.400 |
| cv-ev-budget-mem@2048 | 42 | 89.7 | 92.4 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 335.400 |
| cv-ev-gov-only@2048 | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 335.400 |
| cv-ev-full@2048 | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 335.400 |
| keyword@2048 | 42 | 69.0 | 67.9 | 100.0 | — / — | 100.0 / — | 20.0 | 10.0 | 79.700 |
| bm25@2048 | 42 | 69.0 | 67.9 | 100.0 | — / — | 100.0 / — | 20.0 | 10.0 | 79.700 |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 31.103 | 132.286 | 147.774 | 15.0 | 3.905 | 5.093 | 5.486 | 173.4 | 232.9 | 174.220 | 1.100 |
| cv-ev-budget@1024 | 32.986 | 142.437 | 355.656 | 13.7 | 4.285 | 5.864 | 6.133 | 189.8 | 232.9 | 623.400 | 2.000 |
| cv-ev-budget@2048 | 30.891 | 129.775 | 192.280 | 14.7 | 4.128 | 5.812 | 6.616 | 176.6 | 232.9 | 682.900 | 2.200 |
| cv-ev-budget@4096 | 30.783 | 127.455 | 141.990 | 14.9 | 4.078 | 5.813 | 6.335 | 174.4 | 232.9 | 682.900 | 2.200 |
| cv-ev-budget@8192 | 30.909 | 130.073 | 373.657 | 14.3 | 4.046 | 5.882 | 6.959 | 182.2 | 232.9 | 682.900 | 2.200 |
| cv-ev-budget-mem@2048 | 31.027 | 132.593 | 147.838 | 14.6 | 8.770 | 11.281 | 11.906 | 178.2 | 232.9 | 669.460 | 2.280 |
| cv-ev-gov-only@2048 | 31.843 | 131.993 | 146.284 | 15.0 | 9.261 | 12.678 | 13.362 | 173.9 | 232.9 | 681.180 | 2.200 |
| cv-ev-full@2048 | 33.514 | 131.948 | 141.837 | 14.4 | 4.137 | 5.726 | 6.235 | 180.9 | 235.3 | 708.120 | 2.260 |
| keyword@2048 | 0.349 | 0.941 | 1.303 | 2470.0 | 0.178 | 0.580 | 0.718 | 1.1 | 0.0 | 631.660 | 4.480 |
| bm25@2048 | 0.263 | 0.991 | 1.113 | 2581.2 | 0.183 | 0.611 | 0.950 | 1.0 | 0.0 | 660.760 | 4.340 |

cv-ev-budget@512 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.7 ms, p95 9.2 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@1024 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.9 ms, p95 9.1 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.5 ms, p95 8.7 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@4096 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.1 ms, p95 8.1 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@8192 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.5 ms, p95 8.6 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget-mem@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.4 ms, p95 8.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-gov-only@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.3 ms, p95 8.3 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-full@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 24.5 ms, p95 31.6 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 诊断实验

本次运行未包含诊断实验 (`--diagnostics`)。

## 代表性失败案例 (cv-ev-budget@512)

| 场景 | 条件 | 噪声 | 失败类型 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| concurrency_lock | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| concurrency_lock | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| bug_fix | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| bug_fix | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | noisy | 4 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| unit_test_regression | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| unit_test_regression | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| similar_error_different_root_cause | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| similar_error_different_root_cause | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| feature_impl | noisy | 3 | not_retrieved | 0.0 | 0.0 |
| feature_impl | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| cache_invalidation | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| cache_invalidation | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | noisy | 3 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| bug_fix | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| bug_fix | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| cross_session_experience | noisy | 1 | partially_delivered | 33.3 | 33.3 |
| cross_session_experience | relevant | 0 | partially_delivered | 33.3 | 33.3 |

### `brownout-during-flash-write` — concurrency_lock / noisy / L1 — not_retrieved

- 查询: 设备升级到百分之六十几就重启，然后又从头开始，一直循环。查到最后是什么原因？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `根因是欠压复位`; `小块分片`; `每块之间让电源恢复 2 毫秒`; `连续升级 20 次都没有再复位`
  - top1 [snapshot]: [user] 设备升级到百分之六十几就重启，然后又从头开始，一直循环。台架上三台设备都能复现。  [tool] $ 台架日志 摘要 进度 63% 处 复位原因寄存器 0x12  (欠压)  电源轨 3.3V 最低 2.71V 进度 64% 处 复位原因寄存器 0x12  (欠压)  电源轨 3.3V 最低 2.68V 进度 61% 处 复

### `brownout-during-flash-write` — concurrency_lock / relevant / L0 — not_retrieved

- 查询: 设备升级到百分之六十几就重启，然后又从头开始，一直循环。查到最后是什么原因？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `根因是欠压复位`; `小块分片`; `每块之间让电源恢复 2 毫秒`; `连续升级 20 次都没有再复位`
  - top1 [snapshot]: [user] 设备升级到百分之六十几就重启，然后又从头开始，一直循环。台架上三台设备都能复现。  [tool] $ 台架日志 摘要 进度 63% 处 复位原因寄存器 0x12  (欠压)  电源轨 3.3V 最低 2.71V 进度 64% 处 复位原因寄存器 0x12  (欠压)  电源轨 3.3V 最低 2.68V 进度 61% 处 复

### `deadlock-in-nightly-settlement` — bug_fix / noisy / L1 — not_retrieved

- 查询: The nightly settlement keeps dying with DeadlockDetectedError around 02:10. What was the fix for that one?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `sort the batch by account id`; `advisory lock keyed on the settlement date`; `billing/ledger.py`; `pg_stat_database deadlocks stayed at 0`
  - top1 [snapshot]: The nightly settlement keeps dying with DeadlockDetectedError around 02:10. Here is the traceback: psycopg.errors.DeadlockDetectedError: deadlock detected DETAIL: Process

### `deadlock-in-nightly-settlement` — bug_fix / relevant / L0 — not_retrieved

- 查询: The nightly settlement keeps dying with DeadlockDetectedError around 02:10. What was the fix for that one?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `sort the batch by account id`; `advisory lock keyed on the settlement date`; `billing/ledger.py`; `pg_stat_database deadlocks stayed at 0`
  - top1 [snapshot]: The nightly settlement keeps dying with DeadlockDetectedError around 02:10. Here is the traceback: psycopg.errors.DeadlockDetectedError: deadlock detected DETAIL: Process

### `late-arrival-grace-in-chinese` — dependency_upgrade / noisy / L4 — not_retrieved

- 查询: 升级到新版的调度器以后，补数据的任务每天都会漏掉最后一小时的事件，最后是怎么处理的？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `the warehouse table for the last hour is not complete at 01:00:00`; `still being written`; `waits until io/snapshot.py reports a committed snapshot`; `grace period of up to ninety minutes`

### `late-arrival-grace-in-chinese` — dependency_upgrade / relevant / L0 — not_retrieved

- 查询: 升级到新版的调度器以后，补数据的任务每天都会漏掉最后一小时的事件，最后是怎么处理的？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `the warehouse table for the last hour is not complete at 01:00:00`; `still being written`; `waits until io/snapshot.py reports a committed snapshot`; `grace period of up to ninety minutes`

### `late-rows-duplicate-features` — unit_test_regression / noisy / L1 — not_retrieved

- 查询: After the scheduler upgrade the daily job produces duplicate feature rows for late events. What was the actual cause?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `the job is retried on the same output path after a task failure`; `jobs/daily.py writes with append mode`; `write each run to a run-scoped path`; `publish it with an atomic rename`
  - top1 [snapshot]: After the scheduler upgrade the daily job produces duplicate feature rows for late events. What is the actual cause? The model team noticed the same user twice.

### `late-rows-duplicate-features` — unit_test_regression / relevant / L0 — not_retrieved

- 查询: After the scheduler upgrade the daily job produces duplicate feature rows for late events. What was the actual cause?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `the job is retried on the same output path after a task failure`; `jobs/daily.py writes with append mode`; `write each run to a run-scoped path`; `publish it with an atomic rename`
  - top1 [snapshot]: After the scheduler upgrade the daily job produces duplicate feature rows for late events. What is the actual cause? The model team noticed the same user twice.

### `optimistic-lock-on-reserve` — similar_error_different_root_cause / noisy / L2 — not_retrieved

- 查询: 库存扣减那边报 OptimisticLockError，是哪个模块出的问题，最后是怎么修的？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `根因在出站扣减模块`; `先在事务外读出可售数量`; `带着旧版本号写回`; `一条带条件的更新语句`
  - top1 [snapshot]: 库存扣减那边报 OptimisticLockError，是哪个模块出的问题，最后是怎么修的？大促预热的时候一批订单下不了单。

### `optimistic-lock-on-reserve` — similar_error_different_root_cause / relevant / L0 — not_retrieved

- 查询: 库存扣减那边报 OptimisticLockError，是哪个模块出的问题，最后是怎么修的？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `根因在出站扣减模块`; `先在事务外读出可售数量`; `带着旧版本号写回`; `一条带条件的更新语句`
  - top1 [snapshot]: 库存扣减那边报 OptimisticLockError，是哪个模块出的问题，最后是怎么修的？大促预热的时候一批订单下不了单。

### `partition-naming-rule` — feature_impl / noisy / L3 — not_retrieved

- 查询: What is the rule for naming output partitions now that the date suffix is gone? Why was it dropped, and was every downstream reader updated?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `named by feature set and snapshot id only`; `the date is kept as a column inside the parquet files`; `two runs for the same day indistinguishable`; `Naming by snapshot id makes every output immutable`
  - top1 [snapshot]: Did every downstream reader move to the new names?

### `partition-naming-rule` — feature_impl / relevant / L0 — not_retrieved

- 查询: What is the rule for naming output partitions now that the date suffix is gone? Why was it dropped, and was every downstream reader updated?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `named by feature set and snapshot id only`; `the date is kept as a column inside the parquet files`; `two runs for the same day indistinguishable`; `Naming by snapshot id makes every output immutable`
  - top1 [snapshot]: Did every downstream reader move to the new names?


## 未运行 / 限制

- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
