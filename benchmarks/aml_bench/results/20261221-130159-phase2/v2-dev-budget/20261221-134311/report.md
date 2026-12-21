# AML 代理评测报告 — 2026-12-21T05:43:11Z (套件: v2)

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `79c363c13932f61b4c1e8efb8a5798241fb2b579`; Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-corpus/2 (V2 hard tasks)` seed=20261221, 分块 `official`, 指纹 `a41f02bc36525562…`;  8 仓库 / 40 任务 / 80 单元 (默认单元 80); 本次评估 60 单元, top_k=100; 有金标单元平均 2.32 个证据组
- 峰值常驻内存: 141.8 MiB

## 检索方案

- **cv-ev-budget@512** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=512]
- **cv-ev-budget@1024** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=1024]
- **cv-ev-budget@2048** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=2048]
- **cv-ev-budget@4096** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=4096]
- **cv-ev-budget@8192** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=8192]
- **cv-ev-budget-mem@2048** — B4 + 规则记忆投票 (memory=boost) [budget_tokens=2048]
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
| cv-ev-budget@512 | 50 | 60.0 | 60.0 | 60.0 | 60.0 | 60.0 | 88.0 | 53.8 | 17.6 | 65.7 | 40.0 | 64.0 | 96.0 |
| cv-ev-budget@1024 | 50 | 64.0 | 77.0 | 77.0 | 77.0 | 77.0 | 90.7 | 61.6 | 22.4 | 79.7 | 60.0 | 77.0 | 96.0 |
| cv-ev-budget@2048 | 50 | 64.0 | 92.7 | 92.7 | 92.7 | 92.7 | 91.7 | 72.5 | 29.6 | 94.4 | 88.0 | 92.7 | 96.0 |
| cv-ev-budget@4096 | 50 | 64.0 | 92.7 | 92.7 | 92.7 | 92.7 | 91.7 | 72.5 | 29.6 | 94.4 | 88.0 | 92.7 | 96.0 |
| cv-ev-budget@8192 | 50 | 64.0 | 92.7 | 92.7 | 92.7 | 92.7 | 91.7 | 72.5 | 29.6 | 94.4 | 88.0 | 92.7 | 96.0 |
| cv-ev-budget-mem@2048 | 50 | 63.3 | 91.3 | 91.3 | 91.3 | 91.3 | 93.3 | 75.8 | 31.2 | 93.6 | 84.0 | 91.3 | 96.0 |
| cv-ev-gov-only@2048 | 50 | 64.0 | 92.7 | 92.7 | 92.7 | 92.7 | 92.0 | 72.6 | 29.6 | 94.4 | 88.0 | 92.7 | 96.0 |
| cv-ev-full@2048 | 50 | 64.0 | 92.7 | 92.7 | 92.7 | 92.7 | 92.0 | 72.6 | 29.6 | 94.4 | 88.0 | 92.7 | 96.0 |
| cv-ev-budget-l@2048 | 50 | 64.0 | 91.7 | 91.7 | 91.7 | 91.7 | 91.7 | 72.0 | 29.2 | 93.4 | 86.0 | 91.7 | 96.0 |
| cv-ev-budget-l@4096 | 50 | 64.0 | 92.7 | 92.7 | 92.7 | 92.7 | 91.7 | 72.5 | 29.6 | 94.4 | 88.0 | 92.7 | 96.0 |
| cv-ev-final@1024 | 50 | 67.3 | 78.3 | 78.3 | 78.3 | 78.3 | 96.0 | 67.8 | 24.8 | 81.7 | 54.0 | 78.3 | 96.0 |
| cv-ev-final@2048 | 50 | 67.3 | 91.3 | 91.3 | 91.3 | 91.3 | 96.0 | 76.9 | 31.2 | 93.6 | 84.0 | 91.3 | 96.0 |
| cv-ev-final@4096 | 50 | 67.3 | 91.3 | 91.3 | 91.3 | 91.3 | 96.0 | 76.9 | 31.2 | 93.6 | 84.0 | 91.3 | 96.0 |
| keyword@2048 | 50 | 6.7 | 60.7 | 66.0 | 66.0 | 66.0 | 45.5 | 50.3 | 30.0 | 65.0 | 56.0 | 66.0 | 88.0 |
| bm25@2048 | 50 | 6.0 | 60.7 | 66.0 | 66.0 | 66.0 | 43.6 | 49.4 | 30.0 | 65.0 | 56.0 | 66.0 | 88.0 |

### Token 效率 (全部评估单元; 聚合比值, 分母 = 有金标单元的返回 token 总量)

| 方案 | 返回 token/次 | 返回条数/次 | 带事实证据条数/次 | 合并条目数/次 | 有效证据/千 token | 送达事实/千 token | 无金标误返回率 |
|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 324.040 | 1.000 | 0.880 | 0.980 | 2.716 | 9.875 | 80.0 |
| cv-ev-budget@1024 | 726.320 | 1.320 | 1.120 | 1.260 | 1.542 | 5.232 | 80.0 |
| cv-ev-budget@2048 | 1055.300 | 2.160 | 1.480 | 2.080 | 1.402 | 4.321 | 80.0 |
| cv-ev-budget@4096 | 1066.660 | 2.200 | 1.480 | 2.120 | 1.387 | 4.275 | 80.0 |
| cv-ev-budget@8192 | 1066.660 | 2.200 | 1.480 | 2.120 | 1.387 | 4.275 | 80.0 |
| cv-ev-budget-mem@2048 | 1006.900 | 2.240 | 1.560 | 2.080 | 1.549 | 4.489 | 80.0 |
| cv-ev-gov-only@2048 | 1047.140 | 2.160 | 1.480 | 2.080 | 1.413 | 4.355 | 80.0 |
| cv-ev-full@2048 | 1069.360 | 2.220 | 1.480 | 2.140 | 1.384 | 4.264 | 80.0 |
| cv-ev-budget-l@2048 | 1400.680 | 2.060 | 1.460 | 1.980 | 1.042 | 3.227 | 80.0 |
| cv-ev-budget-l@4096 | 1460.500 | 2.200 | 1.480 | 2.120 | 1.013 | 3.122 | 80.0 |
| cv-ev-final@1024 | 717.940 | 1.500 | 1.240 | 1.380 | 1.727 | 5.432 | 80.0 |
| cv-ev-final@2048 | 1005.760 | 2.300 | 1.560 | 2.080 | 1.551 | 4.494 | 80.0 |
| cv-ev-final@4096 | 1017.120 | 2.340 | 1.560 | 2.120 | 1.534 | 4.444 | 80.0 |
| keyword@2048 | 631.660 | 4.480 | 1.640 | 0.140 | 2.596 | 5.129 | 80.0 |
| bm25@2048 | 660.760 | 4.340 | 1.640 | 0.120 | 2.482 | 4.903 | 80.0 |

> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。

## Relevant vs Noisy

| 方案 | Rel R@1 | Rel R@10 | Rel R@100 | Rel FactRec@100 | Noisy R@1 | Noisy R@10 | Noisy R@100 | Noisy FactRec@100 | 鲁棒性比值* | 完全解决→跌落† |
|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 60.0 | 60.0 | 60.0 | 65.7 | 60.0 | 60.0 | 60.0 | 65.7 | 100.0 | 0.0 |
| cv-ev-budget@1024 | 64.0 | 76.0 | 76.0 | 78.7 | 64.0 | 78.0 | 78.0 | 80.7 | 97.8 | 4.0 |
| cv-ev-budget@2048 | 64.0 | 92.7 | 92.7 | 94.4 | 64.0 | 92.7 | 92.7 | 94.4 | 100.0 | 0.0 |
| cv-ev-budget@4096 | 64.0 | 92.7 | 92.7 | 94.4 | 64.0 | 92.7 | 92.7 | 94.4 | 100.0 | 0.0 |
| cv-ev-budget@8192 | 64.0 | 92.7 | 92.7 | 94.4 | 64.0 | 92.7 | 92.7 | 94.4 | 100.0 | 0.0 |
| cv-ev-budget-mem@2048 | 63.3 | 91.3 | 91.3 | 93.6 | 63.3 | 91.3 | 91.3 | 93.6 | 100.0 | 0.0 |
| cv-ev-gov-only@2048 | 64.0 | 92.7 | 92.7 | 94.4 | 64.0 | 92.7 | 92.7 | 94.4 | 100.0 | 0.0 |
| cv-ev-full@2048 | 64.0 | 92.7 | 92.7 | 94.4 | 64.0 | 92.7 | 92.7 | 94.4 | 100.0 | 0.0 |
| cv-ev-budget-l@2048 | 64.0 | 92.7 | 92.7 | 94.4 | 64.0 | 90.7 | 90.7 | 92.4 | 97.9 | 4.0 |
| cv-ev-budget-l@4096 | 64.0 | 92.7 | 92.7 | 94.4 | 64.0 | 92.7 | 92.7 | 94.4 | 100.0 | 0.0 |
| cv-ev-final@1024 | 67.3 | 78.7 | 78.7 | 82.5 | 67.3 | 78.0 | 78.0 | 81.0 | 96.9 | 4.0 |
| cv-ev-final@2048 | 67.3 | 91.3 | 91.3 | 93.6 | 67.3 | 91.3 | 91.3 | 93.6 | 100.0 | 0.0 |
| cv-ev-final@4096 | 67.3 | 91.3 | 91.3 | 93.6 | 67.3 | 91.3 | 91.3 | 93.6 | 100.0 | 0.0 |
| keyword@2048 | 7.3 | 66.0 | 66.0 | 65.0 | 6.0 | 66.0 | 66.0 | 65.0 | 100.0 | 0.0 |
| bm25@2048 | 6.0 | 66.0 | 66.0 | 65.0 | 6.0 | 66.0 | 66.0 | 65.0 | 100.0 | 0.0 |

* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, Noisy 下跌到 100% 以下的比例。

## 噪声强度曲线 (Noisy, 四档)

| 方案 | L1 低 (R@10 / FactRec@100) | L2 中低 | L3 中高 | L4 高 |
|---|---|---|---|---|
| cv-ev-budget@512 | 54.2 / 67.3 | 83.3 / 83.3 | 56.7 / 60.0 | 40.0 / 44.0 |
| cv-ev-budget@1024 | 79.2 / 86.0 | 88.1 / 88.1 | 86.7 / 86.7 | 53.3 / 56.0 |
| cv-ev-budget@2048 | 93.8 / 97.5 | 100.0 / 100.0 | 100.0 / 100.0 | 73.3 / 76.0 |
| cv-ev-budget@4096 | 93.8 / 97.5 | 100.0 / 100.0 | 100.0 / 100.0 | 73.3 / 76.0 |
| cv-ev-budget@8192 | 93.8 / 97.5 | 100.0 / 100.0 | 100.0 / 100.0 | 73.3 / 76.0 |
| cv-ev-budget-mem@2048 | 89.6 / 95.0 | 100.0 / 100.0 | 100.0 / 100.0 | 73.3 / 76.0 |
| cv-ev-gov-only@2048 | 93.8 / 97.5 | 100.0 / 100.0 | 100.0 / 100.0 | 73.3 / 76.0 |
| cv-ev-full@2048 | 93.8 / 97.5 | 100.0 / 100.0 | 100.0 / 100.0 | 73.3 / 76.0 |
| cv-ev-budget-l@2048 | 93.8 / 97.5 | 100.0 / 100.0 | 100.0 / 100.0 | 63.3 / 66.0 |
| cv-ev-budget-l@4096 | 93.8 / 97.5 | 100.0 / 100.0 | 100.0 / 100.0 | 73.3 / 76.0 |
| cv-ev-final@1024 | 79.2 / 87.7 | 88.1 / 88.1 | 93.3 / 93.3 | 46.7 / 48.0 |
| cv-ev-final@2048 | 89.6 / 95.0 | 100.0 / 100.0 | 100.0 / 100.0 | 73.3 / 76.0 |
| cv-ev-final@4096 | 89.6 / 95.0 | 100.0 / 100.0 | 100.0 / 100.0 | 73.3 / 76.0 |
| keyword@2048 | 56.2 / 53.1 | 78.6 / 78.6 | 100.0 / 100.0 | 30.0 / 30.0 |
| bm25@2048 | 56.2 / 53.1 | 78.6 / 78.6 | 100.0 / 100.0 | 30.0 / 30.0 |

## 分场景 (cv-ev-budget@512, 全部评估单元)

| 场景 | 单元 | R@10 | R@100 | FactRec@100 | 误导进前5 | 空返回 |
|---|---|---|---|---|---|---|
| api_compat_change | 2 | 50.0 | 50.0 | 66.7 | — | — |
| bug_fix | 22 | 57.6 | 57.6 | 63.9 | — | — |
| cache_invalidation | 2 | 100.0 | 100.0 | 100.0 | — | — |
| concurrency_lock | 2 | 0.0 | 0.0 | 0.0 | — | — |
| cross_session_experience | 2 | 33.3 | 33.3 | 33.3 | — | — |
| dependency_upgrade | 4 | 50.0 | 50.0 | 50.0 | — | — |
| feature_impl | 6 | 44.4 | 44.4 | 54.4 | — | — |
| no_relevant_history | 无金标 | — | — | — | 10.0 | 20.0 |
| similar_error_different_root_cause | 4 | 100.0 | 100.0 | 100.0 | — | — |
| stack_trace_root_cause | 2 | 100.0 | 100.0 | 100.0 | — | — |
| superseded_plan | 2 | 50.0 | 50.0 | 75.0 | — | — |
| unit_test_regression | 2 | 100.0 | 100.0 | 100.0 | — | — |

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
| cv-ev-budget-l@2048 |
| cv-ev-budget-l@4096 |
| cv-ev-final@1024 |
| cv-ev-final@2048 |
| cv-ev-final@4096 |
| keyword@2048 |
| bm25@2048 |

## 语言 / 难度

| 方案 | 维度 | 取值 | 单元 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| cv-ev-budget@512 | language | en | 26 | 55.1 | 60.9 |
| cv-ev-budget@512 | language | zh | 24 | 65.3 | 70.8 |
| cv-ev-budget@512 | difficulty | hard | 50 | 60.0 | 65.7 |
| cv-ev-budget@1024 | language | en | 26 | 68.6 | 70.5 |
| cv-ev-budget@1024 | language | zh | 24 | 86.1 | 89.7 |
| cv-ev-budget@1024 | difficulty | hard | 50 | 77.0 | 79.7 |
| cv-ev-budget@2048 | language | en | 26 | 92.3 | 92.3 |
| cv-ev-budget@2048 | language | zh | 24 | 93.1 | 96.7 |
| cv-ev-budget@2048 | difficulty | hard | 50 | 92.7 | 94.4 |
| cv-ev-budget@4096 | language | en | 26 | 92.3 | 92.3 |
| cv-ev-budget@4096 | language | zh | 24 | 93.1 | 96.7 |
| cv-ev-budget@4096 | difficulty | hard | 50 | 92.7 | 94.4 |
| cv-ev-budget@8192 | language | en | 26 | 92.3 | 92.3 |
| cv-ev-budget@8192 | language | zh | 24 | 93.1 | 96.7 |
| cv-ev-budget@8192 | difficulty | hard | 50 | 92.7 | 94.4 |
| cv-ev-budget-mem@2048 | language | en | 26 | 92.3 | 92.3 |
| cv-ev-budget-mem@2048 | language | zh | 24 | 90.3 | 95.0 |
| cv-ev-budget-mem@2048 | difficulty | hard | 50 | 91.3 | 93.6 |
| cv-ev-gov-only@2048 | language | en | 26 | 92.3 | 92.3 |
| cv-ev-gov-only@2048 | language | zh | 24 | 93.1 | 96.7 |
| cv-ev-gov-only@2048 | difficulty | hard | 50 | 92.7 | 94.4 |
| cv-ev-full@2048 | language | en | 26 | 92.3 | 92.3 |
| cv-ev-full@2048 | language | zh | 24 | 93.1 | 96.7 |
| cv-ev-full@2048 | difficulty | hard | 50 | 92.7 | 94.4 |
| cv-ev-budget-l@2048 | language | en | 26 | 90.4 | 90.4 |
| cv-ev-budget-l@2048 | language | zh | 24 | 93.1 | 96.7 |
| cv-ev-budget-l@2048 | difficulty | hard | 50 | 91.7 | 93.4 |
| cv-ev-budget-l@4096 | language | en | 26 | 92.3 | 92.3 |
| cv-ev-budget-l@4096 | language | zh | 24 | 93.1 | 96.7 |
| cv-ev-budget-l@4096 | difficulty | hard | 50 | 92.7 | 94.4 |
| cv-ev-final@1024 | language | en | 26 | 76.3 | 78.2 |
| cv-ev-final@1024 | language | zh | 24 | 80.6 | 85.6 |
| cv-ev-final@1024 | difficulty | hard | 50 | 78.3 | 81.7 |
| cv-ev-final@2048 | language | en | 26 | 92.3 | 92.3 |
| cv-ev-final@2048 | language | zh | 24 | 90.3 | 95.0 |
| cv-ev-final@2048 | difficulty | hard | 50 | 91.3 | 93.6 |
| cv-ev-final@4096 | language | en | 26 | 92.3 | 92.3 |
| cv-ev-final@4096 | language | zh | 24 | 90.3 | 95.0 |
| cv-ev-final@4096 | difficulty | hard | 50 | 91.3 | 93.6 |
| keyword@2048 | language | en | 26 | 70.5 | 70.0 |
| keyword@2048 | language | zh | 24 | 61.1 | 59.6 |
| keyword@2048 | difficulty | hard | 50 | 66.0 | 65.0 |
| bm25@2048 | language | en | 26 | 70.5 | 70.0 |
| bm25@2048 | language | zh | 24 | 61.1 | 59.6 |
| bm25@2048 | difficulty | hard | 50 | 66.0 | 65.0 |
## 工程记忆能力

| 方案 | 多证据单元 | 多证据 R@10 | 多证据 FactRec@100 | 噪声鲁棒性 | 过期证据 前5% / 压过有效证据% | 已证伪方案 前5% / 压过有效证据% | 无金标: 空返回% | 无金标: 误导进前5% | 无金标: 返回 token |
|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 42 | 57.1 | 61.5 | 100.0 | — / — | 100.0 / — | 20.0 | 10.0 | 283.900 |
| cv-ev-budget@1024 | 42 | 72.6 | 75.9 | 97.8 | — / — | 100.0 / — | 20.0 | 10.0 | 480.000 |
| cv-ev-budget@2048 | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 638.400 |
| cv-ev-budget@4096 | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 638.400 |
| cv-ev-budget@8192 | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 638.400 |
| cv-ev-budget-mem@2048 | 42 | 89.7 | 92.4 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 638.400 |
| cv-ev-gov-only@2048 | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 638.400 |
| cv-ev-full@2048 | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 638.400 |
| cv-ev-budget-l@2048 | 42 | 90.1 | 92.1 | 97.9 | — / — | 100.0 / — | 20.0 | 20.0 | 712.100 |
| cv-ev-budget-l@4096 | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 917.300 |
| cv-ev-final@1024 | 42 | 74.2 | 78.3 | 96.9 | — / — | 100.0 / — | 20.0 | 10.0 | 382.200 |
| cv-ev-final@2048 | 42 | 89.7 | 92.4 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 638.400 |
| cv-ev-final@4096 | 42 | 89.7 | 92.4 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 638.400 |
| keyword@2048 | 42 | 69.0 | 67.9 | 100.0 | — / — | 100.0 / — | 20.0 | 10.0 | 79.700 |
| bm25@2048 | 42 | 69.0 | 67.9 | 100.0 | — / — | 100.0 / — | 20.0 | 10.0 | 79.700 |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 27.599 | 116.875 | 239.904 | 17.2 | 3.418 | 5.617 | 7.820 | 150.7 | 232.9 | 324.040 | 1.000 |
| cv-ev-budget@1024 | 26.578 | 115.787 | 186.876 | 16.9 | 2.988 | 4.692 | 5.879 | 154.1 | 232.9 | 726.320 | 1.320 |
| cv-ev-budget@2048 | 27.356 | 114.859 | 119.785 | 17.5 | 3.036 | 5.121 | 6.070 | 148.7 | 232.9 | 1055.300 | 2.160 |
| cv-ev-budget@4096 | 27.171 | 114.659 | 121.122 | 18.0 | 2.884 | 5.296 | 6.497 | 144.3 | 232.9 | 1066.660 | 2.200 |
| cv-ev-budget@8192 | 27.538 | 116.576 | 124.125 | 17.9 | 2.743 | 4.749 | 6.243 | 145.5 | 232.9 | 1066.660 | 2.200 |
| cv-ev-budget-mem@2048 | 26.942 | 114.053 | 126.119 | 18.1 | 5.781 | 10.036 | 11.575 | 143.9 | 232.9 | 1006.900 | 2.240 |
| cv-ev-gov-only@2048 | 27.938 | 115.775 | 124.340 | 17.8 | 6.995 | 10.869 | 13.124 | 146.3 | 232.9 | 1047.140 | 2.160 |
| cv-ev-full@2048 | 27.840 | 116.489 | 121.492 | 17.8 | 2.758 | 5.260 | 7.118 | 146.1 | 235.3 | 1069.360 | 2.220 |
| cv-ev-budget-l@2048 | 26.648 | 117.956 | 127.375 | 18.1 | 2.286 | 5.564 | 6.996 | 143.9 | 232.9 | 1400.680 | 2.060 |
| cv-ev-budget-l@4096 | 28.035 | 118.206 | 123.921 | 18.0 | 2.216 | 5.083 | 5.997 | 144.6 | 232.9 | 1460.500 | 2.200 |
| cv-ev-final@1024 | 27.322 | 116.701 | 125.159 | 17.3 | 9.394 | 14.891 | 15.611 | 149.9 | 232.9 | 717.940 | 1.500 |
| cv-ev-final@2048 | 25.870 | 109.804 | 127.588 | 18.1 | 8.709 | 14.177 | 17.564 | 143.4 | 232.9 | 1005.760 | 2.300 |
| cv-ev-final@4096 | 27.239 | 116.367 | 127.734 | 17.8 | 9.573 | 14.934 | 18.726 | 145.7 | 232.9 | 1017.120 | 2.340 |
| keyword@2048 | 0.237 | 0.899 | 1.034 | 3267.1 | 0.121 | 0.426 | 0.764 | 0.8 | 0.0 | 631.660 | 4.480 |
| bm25@2048 | 0.198 | 0.671 | 1.258 | 3660.6 | 0.136 | 0.527 | 1.009 | 0.7 | 0.0 | 660.760 | 4.340 |

cv-ev-budget@512 服务重启后重新打开租户 (加载索引 + 记忆表): p50 4.4 ms, p95 6.9 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@1024 服务重启后重新打开租户 (加载索引 + 记忆表): p50 4.5 ms, p95 6.7 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 4.6 ms, p95 6.9 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@4096 服务重启后重新打开租户 (加载索引 + 记忆表): p50 4.3 ms, p95 7.9 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@8192 服务重启后重新打开租户 (加载索引 + 记忆表): p50 5.8 ms, p95 7.4 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget-mem@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 4.0 ms, p95 7.2 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-gov-only@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 5.8 ms, p95 7.2 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-full@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 17.0 ms, p95 28.0 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget-l@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 3.7 ms, p95 4.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget-l@4096 服务重启后重新打开租户 (加载索引 + 记忆表): p50 3.8 ms, p95 5.8 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-final@1024 服务重启后重新打开租户 (加载索引 + 记忆表): p50 3.7 ms, p95 7.8 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-final@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 4.9 ms, p95 7.1 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-final@4096 服务重启后重新打开租户 (加载索引 + 记忆表): p50 3.9 ms, p95 6.9 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 诊断实验

本次运行未包含诊断实验 (`--diagnostics`)。

## 代表性失败案例 (cv-ev-budget@512)

| 场景 | 条件 | 噪声 | 失败类型 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| concurrency_lock | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| concurrency_lock | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | noisy | 4 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| bug_fix | noisy | 3 | not_retrieved | 0.0 | 0.0 |
| bug_fix | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| bug_fix | noisy | 1 | partially_delivered | 0.0 | 50.0 |
| bug_fix | relevant | 0 | partially_delivered | 0.0 | 50.0 |
| cross_session_experience | noisy | 1 | partially_delivered | 33.3 | 33.3 |
| cross_session_experience | relevant | 0 | partially_delivered | 33.3 | 33.3 |
| feature_impl | noisy | 3 | partially_delivered | 33.3 | 33.3 |
| feature_impl | relevant | 0 | partially_delivered | 33.3 | 33.3 |
| bug_fix | noisy | 2 | partially_delivered | 33.3 | 33.3 |
| bug_fix | relevant | 0 | partially_delivered | 33.3 | 33.3 |
| feature_impl | noisy | 2 | partially_delivered | 50.0 | 50.0 |
| feature_impl | relevant | 0 | partially_delivered | 50.0 | 50.0 |
| api_compat_change | noisy | 3 | partially_delivered | 50.0 | 66.7 |
| api_compat_change | relevant | 0 | partially_delivered | 50.0 | 66.7 |
| superseded_plan | noisy | 1 | partially_delivered | 50.0 | 75.0 |
| superseded_plan | relevant | 0 | partially_delivered | 50.0 | 75.0 |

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

### `late-arrival-grace-in-chinese` — dependency_upgrade / noisy / L4 — not_retrieved

- 查询: 升级到新版的调度器以后，补数据的任务每天都会漏掉最后一小时的事件，最后是怎么处理的？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `the warehouse table for the last hour is not complete at 01:00:00`; `still being written`; `waits until io/snapshot.py reports a committed snapshot`; `grace period of up to ninety minutes`

### `late-arrival-grace-in-chinese` — dependency_upgrade / relevant / L0 — not_retrieved

- 查询: 升级到新版的调度器以后，补数据的任务每天都会漏掉最后一小时的事件，最后是怎么处理的？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `the warehouse table for the last hour is not complete at 01:00:00`; `still being written`; `waits until io/snapshot.py reports a committed snapshot`; `grace period of up to ninety minutes`

### `prepared-statement-after-pooler` — bug_fix / noisy / L3 — not_retrieved

- 查询: Since the connection pooler went in, the deploy migrations fail with 'prepared statement already exists' about one time in three. What turned out to be the real reason?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `transaction pooling shares server connections between clients`; `prepared_statement_cache_size to 0`; `session-pooling`; `ten consecutive dry-run deploys behind the pooler all succeeded`
  - top1 [snapshot]: [user] Since the connection pooler went in, the deploy migrations fail with 'prepared statement already exists' about one time in three. The pooler is PgBouncer in transa
  - top2 [snapshot]: Third attempt: switched the runner to a fresh connection per step, in case a connection carried state over. No effect either; the pooler hands back a server connection th

### `prepared-statement-after-pooler` — bug_fix / relevant / L0 — not_retrieved

- 查询: Since the connection pooler went in, the deploy migrations fail with 'prepared statement already exists' about one time in three. What turned out to be the real reason?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `transaction pooling shares server connections between clients`; `prepared_statement_cache_size to 0`; `session-pooling`; `ten consecutive dry-run deploys behind the pooler all succeeded`
  - top1 [snapshot]: [user] Since the connection pooler went in, the deploy migrations fail with 'prepared statement already exists' about one time in three. The pooler is PgBouncer in transa

### `how-duplicates-were-removed` — bug_fix / noisy / L1 — partially_delivered

- 查询: The duplicate feature rows are gone since the 20th. What exactly was changed to make that happen?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 50.0, MsgRec@100 100.0
- 未送达的关键事实: `run_scoped_then_rename`; `"append_enabled": false`
  - top1 [snapshot]: [user] The duplicate feature rows are gone since the 20th. What exactly was changed to make that happen? I only have the publish task log.  [tool] … collected 95 items te

### `how-duplicates-were-removed` — bug_fix / relevant / L0 — partially_delivered

- 查询: The duplicate feature rows are gone since the 20th. What exactly was changed to make that happen?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 50.0, MsgRec@100 100.0
- 未送达的关键事实: `run_scoped_then_rename`; `"append_enabled": false`
  - top1 [snapshot]: [user] The duplicate feature rows are gone since the 20th. What exactly was changed to make that happen? I only have the publish task log.  [tool] … collected 95 items te

### `backfill-snapshot-three-parts` — cross_session_experience / noisy / L1 — partially_delivered

- 查询: Why did the daily feature backfill read the wrong events snapshot, and what guard stops it from happening again?
- 指标: R@10 33.3, R@100 33.3, FactRec@100 33.3, MsgRec@100 33.3
- 未送达的关键事实: `resolves the latest partition at start time instead of pinning a snapshot id`; `read the wrong state of a moving events table`; `writes the snapshot id into the run manifest`; `every task reads from that id`
  - top1 [snapshot]: [user] If someone adds a task that ignores the manifest, do we notice?  [assistant] Yes. Guard: a pre-flight check in checks/preflight.py stops the run when a task's reso

### `backfill-snapshot-three-parts` — cross_session_experience / relevant / L0 — partially_delivered

- 查询: Why did the daily feature backfill read the wrong events snapshot, and what guard stops it from happening again?
- 指标: R@10 33.3, R@100 33.3, FactRec@100 33.3, MsgRec@100 33.3
- 未送达的关键事实: `resolves the latest partition at start time instead of pinning a snapshot id`; `read the wrong state of a moving events table`; `writes the snapshot id into the run manifest`; `every task reads from that id`
  - top1 [snapshot]: [user] If someone adds a task that ignores the manifest, do we notice?  [assistant] Yes. Guard: a pre-flight check in checks/preflight.py stops the run when a task's reso

### `partition-naming-rule` — feature_impl / noisy / L3 — partially_delivered

- 查询: What is the rule for naming output partitions now that the date suffix is gone? Why was it dropped, and was every downstream reader updated?
- 指标: R@10 33.3, R@100 33.3, FactRec@100 33.3, MsgRec@100 33.3
- 未送达的关键事实: `named by feature set and snapshot id only`; `the date is kept as a column inside the parquet files`; `two runs for the same day indistinguishable`; `Naming by snapshot id makes every output immutable`
  - top1 [snapshot]: [user] Did every downstream reader move to the new names?  [assistant] Yes: the training loader, the monitoring job and the notebook templates were updated; the feature r

### `partition-naming-rule` — feature_impl / relevant / L0 — partially_delivered

- 查询: What is the rule for naming output partitions now that the date suffix is gone? Why was it dropped, and was every downstream reader updated?
- 指标: R@10 33.3, R@100 33.3, FactRec@100 33.3, MsgRec@100 33.3
- 未送达的关键事实: `named by feature set and snapshot id only`; `the date is kept as a column inside the parquet files`; `two runs for the same day indistinguishable`; `Naming by snapshot id makes every output immutable`
  - top1 [snapshot]: [user] Did every downstream reader move to the new names?  [assistant] Yes: the training loader, the monitoring job and the notebook templates were updated; the feature r


## 未运行 / 限制

- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
