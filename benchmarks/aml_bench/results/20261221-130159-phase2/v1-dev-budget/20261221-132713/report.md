# AML 代理评测报告 — 2026-12-21T05:27:13Z (套件: v1)

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `79c363c13932f61b4c1e8efb8a5798241fb2b579`; Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-corpus/1` seed=20261220, 分块 `official`, 指纹 `450eb511eccfe056…`;  32 仓库 / 160 任务 / 320 单元 (默认单元 320); 本次评估 240 单元, top_k=100; 有金标单元平均 1.946903 个证据组
- 峰值常驻内存: 126.9 MiB

## 检索方案

- **cv-ev-budget@512** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=512]
- **cv-ev-budget@1024** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=1024]
- **cv-ev-budget@2048** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=2048]
- **cv-ev-budget@4096** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=4096]
- **cv-ev-budget@8192** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=8192]
- **cv-ev-budget-mem@1024** — B4 + 规则记忆投票 (memory=boost) [budget_tokens=1024]
- **cv-ev-budget-mem@2048** — B4 + 规则记忆投票 (memory=boost) [budget_tokens=2048]
- **cv-ev-budget-mem@4096** — B4 + 规则记忆投票 (memory=boost) [budget_tokens=4096]
- **cv-ev-gov-only@2048** — B4 + 错误证据治理 (只调排序, 不弃答; 记忆关闭) [budget_tokens=2048]
- **cv-ev-full@2048** — B4 + 全文索引档 (tool 回显与长消息全文进索引) [budget_tokens=2048]
- **cv-ev-budget-l@2048** — B4 的宽档 (单条 2048 / 相邻 1024; 记忆关闭) [budget_tokens=2048]
- **cv-ev-budget-l@4096** — B4 的宽档 (单条 2048 / 相邻 1024; 记忆关闭) [budget_tokens=4096]
- **cv-ev-final@1024** — 终版配置: B4 + 规则记忆投票 + 治理重排 (不弃答); 总预算见 @N [budget_tokens=1024]
- **cv-ev-final@2048** — 终版配置: B4 + 规则记忆投票 + 治理重排 (不弃答); 总预算见 @N [budget_tokens=2048]
- **cv-ev-final@4096** — 终版配置: B4 + 规则记忆投票 + 治理重排 (不弃答); 总预算见 @N [budget_tokens=4096]
- **keyword@2048** — A 简单关键词检索 (消息级, IDF 加权) [budget_tokens=2048]
- **bm25@2048** — B 标准 BM25 (消息级, k1=1.2 b=0.75, 与 A 同一分词器) [budget_tokens=2048]

## 方案对比 (主指标, 全部评估单元)

| 方案 | 有金标单元 | R@1 | R@5 | R@10 | R@20 | R@100 | MRR@10 | nDCG@10 | P@5 | FactRec@100 | 完整证据率 | MsgRec@100 | SessRec@100 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 226 | 37.6 | 42.3 | 42.3 | 42.3 | 42.3 | 72.6 | 49.2 | 16.2 | 47.5 | 11.5 | 42.6 | 96.9 |
| cv-ev-budget@1024 | 226 | 37.6 | 88.1 | 88.1 | 88.1 | 88.1 | 85.0 | 82.0 | 34.3 | 89.2 | 78.3 | 88.5 | 100.0 |
| cv-ev-budget@2048 | 226 | 37.6 | 98.2 | 98.7 | 98.7 | 98.7 | 85.5 | 88.4 | 38.4 | 99.0 | 97.3 | 99.1 | 100.0 |
| cv-ev-budget@4096 | 226 | 37.6 | 98.2 | 98.7 | 98.7 | 98.7 | 85.5 | 88.4 | 38.4 | 99.0 | 97.3 | 99.1 | 100.0 |
| cv-ev-budget@8192 | 226 | 37.6 | 98.2 | 98.7 | 98.7 | 98.7 | 85.5 | 88.4 | 38.4 | 99.0 | 97.3 | 99.1 | 100.0 |
| cv-ev-budget-mem@1024 | 226 | 38.5 | 88.1 | 88.1 | 88.1 | 88.1 | 85.3 | 81.5 | 34.2 | 89.0 | 77.9 | 88.1 | 99.6 |
| cv-ev-budget-mem@2048 | 226 | 38.5 | 98.0 | 98.7 | 98.7 | 98.7 | 85.9 | 88.2 | 38.3 | 99.0 | 97.3 | 99.1 | 100.0 |
| cv-ev-budget-mem@4096 | 226 | 38.5 | 98.0 | 98.7 | 98.7 | 98.7 | 85.9 | 88.2 | 38.3 | 99.0 | 97.3 | 99.1 | 100.0 |
| cv-ev-gov-only@2048 | 226 | 37.8 | 98.5 | 98.7 | 98.7 | 98.7 | 86.1 | 89.0 | 38.5 | 99.0 | 97.3 | 99.1 | 100.0 |
| cv-ev-full@2048 | 226 | 37.6 | 98.2 | 98.7 | 98.7 | 98.7 | 85.5 | 88.5 | 38.4 | 99.0 | 97.3 | 99.1 | 100.0 |
| cv-ev-budget-l@2048 | 226 | 38.1 | 98.7 | 99.1 | 99.1 | 99.1 | 85.5 | 88.4 | 38.4 | 99.3 | 98.2 | 99.1 | 100.0 |
| cv-ev-budget-l@4096 | 226 | 38.1 | 98.7 | 99.1 | 99.1 | 99.1 | 85.5 | 88.4 | 38.4 | 99.3 | 98.2 | 99.1 | 100.0 |
| cv-ev-final@1024 | 226 | 38.9 | 89.6 | 89.8 | 89.8 | 89.8 | 86.2 | 83.3 | 34.8 | 91.1 | 80.5 | 89.8 | 99.6 |
| cv-ev-final@2048 | 226 | 38.9 | 98.7 | 99.1 | 99.1 | 99.1 | 86.5 | 89.0 | 38.4 | 99.3 | 98.2 | 99.1 | 100.0 |
| cv-ev-final@4096 | 226 | 38.9 | 98.7 | 99.1 | 99.1 | 99.1 | 86.5 | 89.0 | 38.4 | 99.3 | 98.2 | 99.1 | 100.0 |
| keyword@2048 | 226 | 3.5 | 80.1 | 92.3 | 94.2 | 94.2 | 45.5 | 59.5 | 31.3 | 94.6 | 91.2 | 94.4 | 100.0 |
| bm25@2048 | 226 | 1.3 | 74.8 | 91.2 | 94.2 | 94.2 | 40.5 | 55.3 | 29.0 | 94.6 | 91.2 | 94.4 | 100.0 |

### Token 效率 (全部评估单元; 聚合比值, 分母 = 有金标单元的返回 token 总量)

| 方案 | 返回 token/次 | 返回条数/次 | 带事实证据条数/次 | 合并条目数/次 | 有效证据/千 token | 送达事实/千 token | 无金标误返回率 |
|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 457.323 | 1.301 | 0.810 | 1.252 | 1.771 | 4.934 | 100.0 |
| cv-ev-budget@1024 | 827.031 | 3.265 | 1.717 | 2.920 | 2.076 | 5.270 | 100.0 |
| cv-ev-budget@2048 | 996.478 | 4.584 | 1.929 | 3.991 | 1.936 | 4.858 | 100.0 |
| cv-ev-budget@4096 | 996.478 | 4.584 | 1.929 | 3.991 | 1.936 | 4.858 | 100.0 |
| cv-ev-budget@8192 | 996.478 | 4.584 | 1.929 | 3.991 | 1.936 | 4.858 | 100.0 |
| cv-ev-budget-mem@1024 | 816.217 | 3.301 | 1.708 | 2.925 | 2.092 | 5.329 | 100.0 |
| cv-ev-budget-mem@2048 | 996.425 | 4.611 | 1.929 | 3.991 | 1.936 | 4.858 | 100.0 |
| cv-ev-budget-mem@4096 | 996.425 | 4.611 | 1.929 | 3.991 | 1.936 | 4.858 | 100.0 |
| cv-ev-gov-only@2048 | 996.850 | 4.593 | 1.929 | 3.996 | 1.935 | 4.856 | 100.0 |
| cv-ev-full@2048 | 995.624 | 4.580 | 1.929 | 3.987 | 1.938 | 4.862 | 100.0 |
| cv-ev-budget-l@2048 | 1004.429 | 4.580 | 1.929 | 3.991 | 1.921 | 4.837 | 100.0 |
| cv-ev-budget-l@4096 | 1004.690 | 4.584 | 1.929 | 3.991 | 1.920 | 4.836 | 100.0 |
| cv-ev-final@1024 | 821.801 | 3.363 | 1.743 | 2.956 | 2.121 | 5.422 | 100.0 |
| cv-ev-final@2048 | 998.341 | 4.681 | 1.929 | 4.013 | 1.932 | 4.867 | 100.0 |
| cv-ev-final@4096 | 998.602 | 4.686 | 1.929 | 4.013 | 1.932 | 4.865 | 100.0 |
| keyword@2048 | 833.257 | 9.982 | 1.858 | 0.066 | 2.230 | 5.544 | 100.0 |
| bm25@2048 | 833.257 | 9.982 | 1.858 | 0.066 | 2.230 | 5.544 | 100.0 |

> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。

## Relevant vs Noisy

| 方案 | Rel R@1 | Rel R@10 | Rel R@100 | Rel FactRec@100 | Noisy R@1 | Noisy R@10 | Noisy R@100 | Noisy FactRec@100 | 鲁棒性比值* | 完全解决→跌落† |
|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 38.1 | 43.4 | 43.4 | 48.5 | 37.2 | 41.2 | 41.2 | 46.5 | 96.7 | 3.5 |
| cv-ev-budget@1024 | 38.1 | 90.3 | 90.3 | 91.3 | 37.2 | 85.8 | 85.8 | 87.1 | 95.1 | 8.0 |
| cv-ev-budget@2048 | 38.1 | 98.7 | 98.7 | 99.0 | 37.2 | 98.7 | 98.7 | 99.0 | 100.0 | 0.0 |
| cv-ev-budget@4096 | 38.1 | 98.7 | 98.7 | 99.0 | 37.2 | 98.7 | 98.7 | 99.0 | 100.0 | 0.0 |
| cv-ev-budget@8192 | 38.1 | 98.7 | 98.7 | 99.0 | 37.2 | 98.7 | 98.7 | 99.0 | 100.0 | 0.0 |
| cv-ev-budget-mem@1024 | 39.8 | 90.7 | 90.7 | 91.5 | 37.2 | 85.4 | 85.4 | 86.5 | 94.0 | 8.8 |
| cv-ev-budget-mem@2048 | 39.8 | 98.7 | 98.7 | 99.0 | 37.2 | 98.7 | 98.7 | 99.0 | 100.0 | 0.0 |
| cv-ev-budget-mem@4096 | 39.8 | 98.7 | 98.7 | 99.0 | 37.2 | 98.7 | 98.7 | 99.0 | 100.0 | 0.0 |
| cv-ev-gov-only@2048 | 38.5 | 98.7 | 98.7 | 99.0 | 37.2 | 98.7 | 98.7 | 99.0 | 100.0 | 0.0 |
| cv-ev-full@2048 | 38.1 | 98.7 | 98.7 | 99.0 | 37.2 | 98.7 | 98.7 | 99.0 | 100.0 | 0.0 |
| cv-ev-budget-l@2048 | 38.5 | 99.1 | 99.1 | 99.3 | 37.6 | 99.1 | 99.1 | 99.3 | 100.0 | 0.0 |
| cv-ev-budget-l@4096 | 38.5 | 99.1 | 99.1 | 99.3 | 37.6 | 99.1 | 99.1 | 99.3 | 100.0 | 0.0 |
| cv-ev-final@1024 | 39.8 | 91.6 | 91.6 | 92.8 | 38.1 | 88.1 | 88.1 | 89.4 | 95.8 | 5.3 |
| cv-ev-final@2048 | 39.8 | 99.1 | 99.1 | 99.3 | 38.1 | 99.1 | 99.1 | 99.3 | 100.0 | 0.0 |
| cv-ev-final@4096 | 39.8 | 99.1 | 99.1 | 99.3 | 38.1 | 99.1 | 99.1 | 99.3 | 100.0 | 0.0 |
| keyword@2048 | 3.5 | 93.8 | 94.2 | 94.6 | 3.5 | 90.7 | 94.2 | 94.6 | 100.0 | 5.3 |
| bm25@2048 | 1.3 | 92.9 | 94.2 | 94.6 | 1.3 | 89.4 | 94.2 | 94.6 | 100.0 | 6.2 |

* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, Noisy 下跌到 100% 以下的比例。

## 噪声强度曲线 (Noisy, 四档)

| 方案 | L1 低 (R@10 / FactRec@100) | L2 中低 | L3 中高 | L4 高 |
|---|---|---|---|---|
| cv-ev-budget@512 | 41.7 / 47.8 | 45.0 / 51.8 | 42.2 / 46.3 | 35.2 / 39.6 |
| cv-ev-budget@1024 | 83.3 / 85.2 | 93.3 / 94.2 | 89.1 / 90.2 | 75.9 / 77.4 |
| cv-ev-budget@2048 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 98.5 |
| cv-ev-budget@4096 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 98.5 |
| cv-ev-budget@8192 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 98.5 |
| cv-ev-budget-mem@1024 | 83.3 / 85.2 | 93.3 / 94.2 | 89.1 / 90.2 | 74.1 / 74.8 |
| cv-ev-budget-mem@2048 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 98.5 |
| cv-ev-budget-mem@4096 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 98.5 |
| cv-ev-gov-only@2048 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 98.5 |
| cv-ev-full@2048 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 98.5 |
| cv-ev-budget-l@2048 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 |
| cv-ev-budget-l@4096 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 |
| cv-ev-final@1024 | 85.4 / 88.5 | 91.7 / 93.5 | 90.6 / 90.6 | 83.3 / 84.1 |
| cv-ev-final@2048 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 |
| cv-ev-final@4096 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 |
| keyword@2048 | 91.7 / 94.8 | 93.3 / 95.0 | 95.3 / 98.4 | 81.5 / 89.3 |
| bm25@2048 | 91.7 / 94.8 | 90.0 / 95.0 | 95.3 / 98.4 | 79.6 / 89.3 |

## 分场景 (cv-ev-budget@512, 全部评估单元)

| 场景 | 单元 | R@10 | R@100 | FactRec@100 | 误导进前5 | 空返回 |
|---|---|---|---|---|---|---|
| api_compat_change | 16 | 43.8 | 43.8 | 52.1 | — | — |
| bug_fix | 14 | 42.9 | 42.9 | 45.7 | — | — |
| cache_invalidation | 16 | 50.0 | 50.0 | 61.5 | — | — |
| concurrency_lock | 14 | 28.6 | 28.6 | 33.6 | — | — |
| cross_session_experience | 14 | 64.3 | 64.3 | 65.7 | — | — |
| dependency_upgrade | 16 | 50.0 | 50.0 | 55.8 | — | — |
| falsified_solution | 16 | 31.2 | 31.2 | 33.8 | — | — |
| feature_impl | 14 | 50.0 | 50.0 | 58.1 | — | — |
| file_path_encoding | 16 | 37.5 | 37.5 | 40.0 | — | — |
| no_relevant_history | 无金标 | — | — | — | 14.3 | 0.0 |
| same_name_different_module | 14 | 57.1 | 57.1 | 62.9 | — | — |
| similar_error_different_root_cause | 14 | 35.7 | 35.7 | 38.6 | — | — |
| sqlite_migration | 16 | 31.2 | 31.2 | 37.1 | — | — |
| stack_trace_root_cause | 16 | 25.0 | 25.0 | 30.8 | — | — |
| superseded_plan | 16 | 56.2 | 56.2 | 61.3 | — | — |
| unit_test_regression | 14 | 32.1 | 32.1 | 37.1 | — | — |

## 按困难标签 (R@100 / MRR@10 / 有金标单元)

| 方案 | multi_session_evidence | multiple_candidates_one_verified | same_name_different_module | solution_in_later_message | stale_stronger_keyword_match | tool_log_buried | vocabulary_mismatch |
|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 55.0 / 83.3 / 20 | 27.3 / 45.5 / 22 | 57.1 / 85.7 / 14 | 25.0 / 55.0 / 40 | 50.0 / 68.5 / 18 | 21.9 / 37.5 / 32 | 52.1 / 91.7 / 24 |
| cv-ev-budget@1024 | 87.5 / 88.3 / 20 | 88.6 / 71.2 / 22 | 92.9 / 92.9 / 14 | 85.0 / 76.2 / 40 | 88.9 / 79.6 / 18 | 65.6 / 70.3 / 32 | 79.2 / 95.8 / 24 |
| cv-ev-budget@2048 | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 96.9 / 71.4 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-budget@4096 | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 96.9 / 71.4 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-budget@8192 | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 96.9 / 71.4 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-budget-mem@1024 | 87.5 / 95.0 / 20 | 86.4 / 68.9 / 22 | 92.9 / 91.7 / 14 | 85.0 / 78.3 / 40 | 88.9 / 88.9 / 18 | 68.8 / 72.9 / 32 | 79.2 / 89.6 / 24 |
| cv-ev-budget-mem@2048 | 100.0 / 95.0 / 20 | 100.0 / 70.5 / 22 | 100.0 / 91.7 / 14 | 100.0 / 79.2 / 40 | 100.0 / 88.9 / 18 | 96.9 / 74.0 / 32 | 91.7 / 89.6 / 24 |
| cv-ev-budget-mem@4096 | 100.0 / 95.0 / 20 | 100.0 / 70.5 / 22 | 100.0 / 91.7 / 14 | 100.0 / 79.2 / 40 | 100.0 / 88.9 / 18 | 96.9 / 74.0 / 32 | 91.7 / 89.6 / 24 |
| cv-ev-gov-only@2048 | 100.0 / 90.0 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 83.3 / 18 | 96.9 / 71.4 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-full@2048 | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 96.9 / 71.4 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-budget-l@2048 | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 100.0 / 71.4 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-budget-l@4096 | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 100.0 / 71.4 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-final@1024 | 87.5 / 95.0 / 20 | 84.1 / 68.9 / 22 | 96.4 / 92.9 / 14 | 86.2 / 78.8 / 40 | 88.9 / 88.9 / 18 | 70.3 / 73.4 / 32 | 85.4 / 87.5 / 24 |
| cv-ev-final@2048 | 100.0 / 95.0 / 20 | 100.0 / 70.5 / 22 | 100.0 / 92.9 / 14 | 100.0 / 79.6 / 40 | 100.0 / 88.9 / 18 | 100.0 / 74.5 / 32 | 91.7 / 87.5 / 24 |
| cv-ev-final@4096 | 100.0 / 95.0 / 20 | 100.0 / 70.5 / 22 | 100.0 / 92.9 / 14 | 100.0 / 79.6 / 40 | 100.0 / 88.9 / 18 | 100.0 / 74.5 / 32 | 91.7 / 87.5 / 24 |
| keyword@2048 | 100.0 / 54.2 / 20 | 100.0 / 52.7 / 22 | 100.0 / 50.0 / 14 | 92.5 / 42.9 / 40 | 83.3 / 41.2 / 18 | 100.0 / 48.2 / 32 | 66.7 / 27.4 / 24 |
| bm25@2048 | 100.0 / 44.3 / 20 | 100.0 / 44.3 / 22 | 100.0 / 50.0 / 14 | 92.5 / 37.2 / 40 | 83.3 / 32.6 / 18 | 100.0 / 43.1 / 32 | 66.7 / 21.4 / 24 |

## 语言 / 难度

| 方案 | 维度 | 取值 | 单元 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| cv-ev-budget@512 | language | en | 162 | 36.7 | 42.8 |
| cv-ev-budget@512 | language | zh | 64 | 56.2 | 59.5 |
| cv-ev-budget@512 | difficulty | easy | 74 | 51.4 | 56.6 |
| cv-ev-budget@512 | difficulty | hard | 78 | 32.7 | 38.1 |
| cv-ev-budget@512 | difficulty | medium | 74 | 43.2 | 48.4 |
| cv-ev-budget@1024 | language | en | 162 | 87.0 | 88.0 |
| cv-ev-budget@1024 | language | zh | 64 | 90.6 | 92.4 |
| cv-ev-budget@1024 | difficulty | easy | 74 | 96.6 | 97.0 |
| cv-ev-budget@1024 | difficulty | hard | 78 | 80.1 | 83.1 |
| cv-ev-budget@1024 | difficulty | medium | 74 | 87.8 | 88.0 |
| cv-ev-budget@2048 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget@2048 | language | zh | 64 | 96.9 | 98.0 |
| cv-ev-budget@2048 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget@2048 | difficulty | hard | 78 | 97.4 | 98.3 |
| cv-ev-budget@2048 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-budget@4096 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget@4096 | language | zh | 64 | 96.9 | 98.0 |
| cv-ev-budget@4096 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget@4096 | difficulty | hard | 78 | 97.4 | 98.3 |
| cv-ev-budget@4096 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-budget@8192 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget@8192 | language | zh | 64 | 96.9 | 98.0 |
| cv-ev-budget@8192 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget@8192 | difficulty | hard | 78 | 97.4 | 98.3 |
| cv-ev-budget@8192 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-budget-mem@1024 | language | en | 162 | 86.4 | 87.4 |
| cv-ev-budget-mem@1024 | language | zh | 64 | 92.2 | 93.1 |
| cv-ev-budget-mem@1024 | difficulty | easy | 74 | 95.9 | 96.3 |
| cv-ev-budget-mem@1024 | difficulty | hard | 78 | 81.4 | 83.6 |
| cv-ev-budget-mem@1024 | difficulty | medium | 74 | 87.2 | 87.4 |
| cv-ev-budget-mem@2048 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget-mem@2048 | language | zh | 64 | 96.9 | 98.0 |
| cv-ev-budget-mem@2048 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget-mem@2048 | difficulty | hard | 78 | 97.4 | 98.3 |
| cv-ev-budget-mem@2048 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-budget-mem@4096 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget-mem@4096 | language | zh | 64 | 96.9 | 98.0 |
| cv-ev-budget-mem@4096 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget-mem@4096 | difficulty | hard | 78 | 97.4 | 98.3 |
| cv-ev-budget-mem@4096 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-gov-only@2048 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-gov-only@2048 | language | zh | 64 | 96.9 | 98.0 |
| cv-ev-gov-only@2048 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-gov-only@2048 | difficulty | hard | 78 | 97.4 | 98.3 |
| cv-ev-gov-only@2048 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-full@2048 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-full@2048 | language | zh | 64 | 96.9 | 98.0 |
| cv-ev-full@2048 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-full@2048 | difficulty | hard | 78 | 97.4 | 98.3 |
| cv-ev-full@2048 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-budget-l@2048 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget-l@2048 | language | zh | 64 | 98.4 | 99.2 |
| cv-ev-budget-l@2048 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget-l@2048 | difficulty | hard | 78 | 98.7 | 99.4 |
| cv-ev-budget-l@2048 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-budget-l@4096 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget-l@4096 | language | zh | 64 | 98.4 | 99.2 |
| cv-ev-budget-l@4096 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget-l@4096 | difficulty | hard | 78 | 98.7 | 99.4 |
| cv-ev-budget-l@4096 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-final@1024 | language | en | 162 | 88.0 | 89.3 |
| cv-ev-final@1024 | language | zh | 64 | 94.5 | 95.8 |
| cv-ev-final@1024 | difficulty | easy | 74 | 98.0 | 98.0 |
| cv-ev-final@1024 | difficulty | hard | 78 | 83.3 | 86.0 |
| cv-ev-final@1024 | difficulty | medium | 74 | 88.5 | 89.6 |
| cv-ev-final@2048 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-final@2048 | language | zh | 64 | 98.4 | 99.2 |
| cv-ev-final@2048 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-final@2048 | difficulty | hard | 78 | 98.7 | 99.4 |
| cv-ev-final@2048 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-final@4096 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-final@4096 | language | zh | 64 | 98.4 | 99.2 |
| cv-ev-final@4096 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-final@4096 | difficulty | hard | 78 | 98.7 | 99.4 |
| cv-ev-final@4096 | difficulty | medium | 74 | 98.6 | 98.6 |
| keyword@2048 | language | en | 162 | 93.2 | 95.7 |
| keyword@2048 | language | zh | 64 | 89.8 | 91.7 |
| keyword@2048 | difficulty | easy | 74 | 91.2 | 93.5 |
| keyword@2048 | difficulty | hard | 78 | 95.5 | 98.1 |
| keyword@2048 | difficulty | medium | 74 | 89.9 | 91.9 |
| bm25@2048 | language | en | 162 | 92.3 | 95.7 |
| bm25@2048 | language | zh | 64 | 88.3 | 91.7 |
| bm25@2048 | difficulty | easy | 74 | 91.2 | 93.5 |
| bm25@2048 | difficulty | hard | 78 | 92.9 | 98.1 |
| bm25@2048 | difficulty | medium | 74 | 89.2 | 91.9 |
## 工程记忆能力

| 方案 | 多证据单元 | 多证据 R@10 | 多证据 FactRec@100 | 噪声鲁棒性 | 过期证据 前5% / 压过有效证据% | 已证伪方案 前5% / 压过有效证据% | 无金标: 空返回% | 无金标: 误导进前5% | 无金标: 返回 token |
|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 214 | 40.0 | 45.5 | 96.7 | 20.0 / 33.3 | 12.5 / — | 0.0 | 14.3 | 345.357 |
| cv-ev-budget@1024 | 214 | 87.4 | 88.6 | 95.1 | 53.3 / 12.5 | 37.5 / 20.0 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget@2048 | 214 | 98.6 | 98.9 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget@4096 | 214 | 98.6 | 98.9 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget@8192 | 214 | 98.6 | 98.9 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget-mem@1024 | 214 | 87.4 | 88.4 | 94.0 | 53.3 / 0.0 | 37.5 / 20.0 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget-mem@2048 | 214 | 98.6 | 98.9 | 100.0 | 86.7 / 0.0 | 81.2 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget-mem@4096 | 214 | 98.6 | 98.9 | 100.0 | 86.7 / 0.0 | 81.2 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-gov-only@2048 | 214 | 98.6 | 98.9 | 100.0 | 86.7 / 6.7 | 93.8 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-full@2048 | 214 | 98.6 | 98.9 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget-l@2048 | 214 | 99.1 | 99.3 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget-l@4096 | 214 | 99.1 | 99.3 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-final@1024 | 214 | 89.3 | 90.6 | 95.8 | 46.7 / 14.3 | 43.8 / 16.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-final@2048 | 214 | 99.1 | 99.3 | 100.0 | 86.7 / 6.7 | 81.2 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-final@4096 | 214 | 99.1 | 99.3 | 100.0 | 86.7 / 6.7 | 81.2 / 6.7 | 0.0 | 14.3 | 465.000 |
| keyword@2048 | 214 | 91.8 | 94.3 | 100.0 | 46.7 / 15.4 | 56.2 / 21.4 | 0.0 | 14.3 | 288.500 |
| bm25@2048 | 214 | 90.7 | 94.3 | 100.0 | 53.3 / 23.1 | 68.8 / 35.7 | 0.0 | 14.3 | 288.500 |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 30.447 | 126.094 | 135.622 | 17.4 | 3.934 | 7.114 | 8.290 | 195.6 | 241.6 | 457.323 | 1.301 |
| cv-ev-budget@1024 | 30.626 | 126.568 | 136.616 | 17.1 | 4.021 | 5.594 | 6.100 | 200.0 | 241.6 | 827.031 | 3.265 |
| cv-ev-budget@2048 | 31.006 | 130.359 | 136.881 | 16.9 | 4.251 | 6.652 | 7.618 | 201.6 | 241.6 | 996.478 | 4.584 |
| cv-ev-budget@4096 | 30.961 | 128.653 | 136.986 | 16.8 | 4.309 | 6.792 | 7.463 | 202.9 | 241.6 | 996.478 | 4.584 |
| cv-ev-budget@8192 | 32.010 | 134.445 | 145.102 | 16.8 | 4.513 | 6.643 | 7.551 | 202.7 | 241.6 | 996.478 | 4.584 |
| cv-ev-budget-mem@1024 | 31.040 | 128.691 | 135.548 | 17.1 | 8.936 | 10.322 | 11.209 | 199.5 | 241.6 | 816.217 | 3.301 |
| cv-ev-budget-mem@2048 | 30.804 | 129.556 | 138.078 | 16.8 | 8.969 | 11.363 | 12.400 | 202.8 | 241.6 | 996.425 | 4.611 |
| cv-ev-budget-mem@4096 | 30.852 | 129.567 | 142.993 | 16.9 | 8.875 | 10.960 | 12.667 | 201.7 | 241.6 | 996.425 | 4.611 |
| cv-ev-gov-only@2048 | 30.765 | 129.220 | 133.243 | 17.2 | 9.960 | 13.830 | 15.391 | 197.9 | 241.6 | 996.850 | 4.593 |
| cv-ev-full@2048 | 30.999 | 130.793 | 146.644 | 16.8 | 4.282 | 6.556 | 7.274 | 203.3 | 242.0 | 995.624 | 4.580 |
| cv-ev-budget-l@2048 | 31.110 | 129.662 | 136.632 | 17.0 | 4.258 | 6.237 | 7.306 | 201.3 | 241.6 | 1004.429 | 4.580 |
| cv-ev-budget-l@4096 | 31.120 | 130.632 | 139.809 | 16.7 | 4.302 | 6.468 | 7.481 | 204.7 | 241.6 | 1004.690 | 4.584 |
| cv-ev-final@1024 | 30.940 | 130.335 | 139.037 | 17.1 | 14.514 | 17.832 | 19.034 | 199.5 | 241.6 | 821.801 | 3.363 |
| cv-ev-final@2048 | 31.096 | 131.150 | 140.493 | 16.7 | 14.488 | 18.474 | 19.339 | 204.4 | 241.6 | 998.341 | 4.681 |
| cv-ev-final@4096 | 31.563 | 132.253 | 146.142 | 16.7 | 14.732 | 18.635 | 21.496 | 204.0 | 241.6 | 998.602 | 4.686 |
| keyword@2048 | 0.129 | 0.536 | 0.714 | 5268.3 | 0.406 | 0.730 | 0.835 | 0.6 | 0.0 | 833.257 | 9.982 |
| bm25@2048 | 0.127 | 0.562 | 0.741 | 5292.0 | 0.436 | 0.741 | 0.876 | 0.6 | 0.0 | 833.257 | 9.982 |

cv-ev-budget@512 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.6 ms, p95 8.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@1024 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.7 ms, p95 8.7 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 8.1 ms, p95 9.6 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@4096 服务重启后重新打开租户 (加载索引 + 记忆表): p50 8.0 ms, p95 9.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@8192 服务重启后重新打开租户 (加载索引 + 记忆表): p50 8.0 ms, p95 9.0 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget-mem@1024 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.6 ms, p95 8.6 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget-mem@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.6 ms, p95 8.8 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget-mem@4096 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.6 ms, p95 8.8 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-gov-only@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.7 ms, p95 8.6 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-full@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 25.0 ms, p95 33.4 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget-l@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.6 ms, p95 9.0 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget-l@4096 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.8 ms, p95 9.0 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-final@1024 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.6 ms, p95 9.0 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-final@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.5 ms, p95 8.8 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-final@4096 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.7 ms, p95 9.3 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 诊断实验

本次运行未包含诊断实验 (`--diagnostics`)。

## 代表性失败案例 (cv-ev-budget@512)

| 场景 | 条件 | 噪声 | 失败类型 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| stack_trace_root_cause | noisy | 4 | not_retrieved | 0.0 | 0.0 |
| stack_trace_root_cause | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| file_path_encoding | noisy | 3 | not_retrieved | 0.0 | 0.0 |
| file_path_encoding | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| falsified_solution | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| falsified_solution | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| bug_fix | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| bug_fix | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| concurrency_lock | noisy | 3 | not_retrieved | 0.0 | 0.0 |
| concurrency_lock | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| falsified_solution | noisy | 3 | not_retrieved | 0.0 | 0.0 |
| falsified_solution | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| bug_fix | noisy | 3 | not_retrieved | 0.0 | 0.0 |
| bug_fix | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| similar_error_different_root_cause | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| similar_error_different_root_cause | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| sqlite_migration | noisy | 4 | not_retrieved | 0.0 | 0.0 |
| sqlite_migration | relevant | 0 | not_retrieved | 0.0 | 0.0 |

### `anchor-regex-nonetype-crash` — stack_trace_root_cause / noisy / L4 — not_retrieved

- 查询: oakdoc build --strict started crashing on ordinary pages after I pulled main. It dies with AttributeError: 'NoneType' object has no attribute 'strip' in oakdoc/parser.py extract_anchors on any page with a normal ## heading, while pages using the new {#custom-i
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `m.group(3) or m.group(2)`; `leaves group 3 as None`; `tests/test_parser.py`; `a heading with an explicit {#id} directive`
  - top1 [snapshot]: [user] After pulling main this morning, oakdoc build --strict dies on the first ordinary page of our docs tree:  AttributeError: 'NoneType' object has no attribute 'strip

### `anchor-regex-nonetype-crash` — stack_trace_root_cause / relevant / L0 — not_retrieved

- 查询: oakdoc build --strict started crashing on ordinary pages after I pulled main. It dies with AttributeError: 'NoneType' object has no attribute 'strip' in oakdoc/parser.py extract_anchors on any page with a normal ## heading, while pages using the new {#custom-i
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `m.group(3) or m.group(2)`; `leaves group 3 as None`; `tests/test_parser.py`; `a heading with an explicit {#id} directive`
  - top1 [snapshot]: [user] After pulling main this morning, oakdoc build --strict dies on the first ordinary page of our docs tree:  AttributeError: 'NoneType' object has no attribute 'strip

### `chunk-concat-audio-drift` — superseded_plan / noisy / L1 — not_retrieved

- 查询: Ever since the recorder firmware update, hour-long lectures come out of the nightly batch with audio drifting ahead of the video by more than a second at the end. We already tried forcing a constant 30 fps frame rate (-vsync cfr) on the transcode and it did no
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `-ignore_editlist 1`; `audio edit list`; `-avoid_negative_ts make_zero`; `within 40 ms`
  - top1 [snapshot]: [user] Firmware 2.4 makes the recorder split every capture into 10-minute chunk files, and transcoder/pipeline.py glues them with the concat demuxer before segmentation. 

### `chunk-concat-audio-drift` — superseded_plan / relevant / L0 — not_retrieved

- 查询: Ever since the recorder firmware update, hour-long lectures come out of the nightly batch with audio drifting ahead of the video by more than a second at the end. We already tried forcing a constant 30 fps frame rate (-vsync cfr) on the transcode and it did no
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `-ignore_editlist 1`; `audio edit list`; `-avoid_negative_ts make_zero`; `within 40 ms`
  - top1 [snapshot]: [user] Firmware 2.4 makes the recorder split every capture into 10-minute chunk files, and transcoder/pipeline.py glues them with the concat demuxer before segmentation. 

### `concat-manifest-ascii-locale` — file_path_encoding / noisy / L3 — not_retrieved

- 查询: Prod workers crash on the Japanese course uploads with UnicodeEncodeError: 'ascii' codec can't encode character '\u7b2c' while the job writes the concat manifest in transcoder/segmenter.py. The same recording transcodes fine on my laptop. What is the real root
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `PEP 538`; `LC_ALL is set`; `encoding="utf-8"`; `tests/test_segmenter.py`
  - top1 [snapshot]: [user] Since Monday the nightly batch fails for the 線形代数入門 course on every prod worker, always in the same place:    File "transcoder/segmenter.py", line 141, in write_co

### `concat-manifest-ascii-locale` — file_path_encoding / relevant / L0 — not_retrieved

- 查询: Prod workers crash on the Japanese course uploads with UnicodeEncodeError: 'ascii' codec can't encode character '\u7b2c' while the job writes the concat manifest in transcoder/segmenter.py. The same recording transcodes fine on my laptop. What is the real root
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `PEP 538`; `LC_ALL is set`; `encoding="utf-8"`; `tests/test_segmenter.py`
  - top1 [snapshot]: [user] Since Monday the nightly batch fails for the 線形代数入門 course on every prod worker, always in the same place:    File "transcoder/segmenter.py", line 141, in write_co

### `depot-fence-ring-validity` — falsified_solution / noisy / L2 — not_retrieved

- 查询: Since the fence import finished early this morning, every truck parked inside the main depot reports outside on the dwell board, and point-in-fence lookups return false for coordinates that are clearly in the yard. Which candidate explanation did we rule out, 
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `Ring Self-intersection`; `ST_MakeValid on every imported ring`; `verified `st_contains` now returns true`; `two other customer fences had the same latent bowtie`
  - top1 [snapshot]: [user] Alert flood since 06:10: the dwell board shows every truck in the main depot as outside, including three that are physically parked in the yard right now. The fenc

### `depot-fence-ring-validity` — falsified_solution / relevant / L0 — not_retrieved

- 查询: Since the fence import finished early this morning, every truck parked inside the main depot reports outside on the dwell board, and point-in-fence lookups return false for coordinates that are clearly in the yard. Which candidate explanation did we rule out, 
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `Ring Self-intersection`; `ST_MakeValid on every imported ring`; `verified `st_contains` now returns true`; `two other customer fences had the same latent bowtie`
  - top1 [snapshot]: [user] Alert flood since 06:10: the dwell board shows every truck in the main depot as outside, including three that are physically parked in the yard right now. The fenc

### `duplicate-price-alerts` — bug_fix / noisy / L1 — not_retrieved

- 查询: Meridian Suites subscribers get the same price-drop alert on every poll even though the rate has not moved, and price_points keeps filling with rows valued 1.24 for a room that costs 1,240.50. Something in the parsing looks like it is eating most of the number
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `European number formatting`; `decimal separator`; `quantized Decimal`; `tests/test_dedup.py`
  - top1 [snapshot]: [user] Since Tuesday every Meridian Suites subscriber gets the same 'price dropped' email on each poll, roughly every 15 minutes. The room has held at 1,240.50 for two we

### `duplicate-price-alerts` — bug_fix / relevant / L0 — not_retrieved

- 查询: Meridian Suites subscribers get the same price-drop alert on every poll even though the rate has not moved, and price_points keeps filling with rows valued 1.24 for a room that costs 1,240.50. Something in the parsing looks like it is eating most of the number
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `European number formatting`; `decimal separator`; `quantized Decimal`; `tests/test_dedup.py`
  - top1 [snapshot]: [user] Since Tuesday every Meridian Suites subscriber gets the same 'price dropped' email on each poll, roughly every 15 minutes. The room has held at 1,240.50 for two we

### `event-queue-foreground-flush-race` — concurrency_lock / noisy / L3 — not_retrieved

- 查询: Play Console is spiking with ConcurrentModificationException at beacon.EventQueue.drainForFlush, and two partner apps report duplicate batches right after the app resumes to the foreground. Where exactly is the race in sdk/android/src/EventQueue.kt and what fi
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `drain by swap under one lock`; `synchronized(flushLock)`; `no two flushes can hand out overlapping events`; `zero CMEs`
  - top1 [snapshot]: [user] Crash cluster since the 2.9.2 rollout:  java.util.ConcurrentModificationException   at beacon.EventQueue.drainForFlush(EventQueue.kt:58)   at beacon.EventQueue.flu

### `event-queue-foreground-flush-race` — concurrency_lock / relevant / L0 — not_retrieved

- 查询: Play Console is spiking with ConcurrentModificationException at beacon.EventQueue.drainForFlush, and two partner apps report duplicate batches right after the app resumes to the foreground. Where exactly is the race in sdk/android/src/EventQueue.kt and what fi
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `drain by swap under one lock`; `synchronized(flushLock)`; `no two flushes can hand out overlapping events`; `zero CMEs`
  - top1 [snapshot]: [user] Crash cluster since the 2.9.2 rollout:  java.util.ConcurrentModificationException   at beacon.EventQueue.drainForFlush(EventQueue.kt:58)   at beacon.EventQueue.flu


## 未运行 / 限制

- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
