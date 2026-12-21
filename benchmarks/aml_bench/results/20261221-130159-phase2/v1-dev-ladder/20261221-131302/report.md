# AML 代理评测报告 — 2026-12-21T05:13:02Z (套件: v1)

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `79c363c13932f61b4c1e8efb8a5798241fb2b579`; Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-corpus/1` seed=20261220, 分块 `official`, 指纹 `450eb511eccfe056…`;  32 仓库 / 160 任务 / 320 单元 (默认单元 320); 本次评估 240 单元, top_k=100; 有金标单元平均 1.946903 个证据组
- 峰值常驻内存: 107.5 MiB

## 检索方案

- **cv-aml** — B0 / D Context Vault 第一阶段 AML 完整路径 (HTTP /add → /search, strategy=legacy, 含记忆融合)
- **cv-ev-msg** — B1 消息级返回 (strategy=message; 无相邻扩展; 记忆关闭; 单条不设预算)
- **cv-ev-nb** — B2 消息级 + 固定相邻扩展 (不合并; 记忆关闭; 不设预算)
- **cv-ev-merge** — B3 消息级 + 相邻合并去重 (记忆关闭; 不设预算)
- **cv-ev-budget** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭)
- **cv-ev-gov-only** — B4 + 错误证据治理 (只调排序, 不弃答; 记忆关闭)
- **cv-ev-gov** — B5 消息级 + 预算 + 错误证据治理与弃答 (记忆关闭)
- **cv-ev-msg-mem** — B1 + 规则记忆投票 (memory=boost)
- **cv-ev-budget-mem** — B4 + 规则记忆投票 (memory=boost)
- **cv-ev-abstain-observe** — B4 + 治理 + 弃答 observe (只上报置信特征, 不丢弃; 阈值曲线用)
- **cv-ev-final@2048** — 终版配置: B4 + 规则记忆投票 + 治理重排 (不弃答); 总预算见 @N [budget_tokens=2048]
- **cv-block-bm25** — 诊断: Context Vault 块级打分器对所有块排序, 按消息粒度返回整条消息 (第一阶段诊断上限)
- **keyword** — A 简单关键词检索 (消息级, IDF 加权)
- **bm25** — B 标准 BM25 (消息级, k1=1.2 b=0.75, 与 A 同一分词器)

## 方案对比 (主指标, 全部评估单元)

| 方案 | 有金标单元 | R@1 | R@5 | R@10 | R@20 | R@100 | MRR@10 | nDCG@10 | P@5 | FactRec@100 | 完整证据率 | MsgRec@100 | SessRec@100 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 226 | 0.7 | 28.3 | 28.5 | 28.5 | 28.5 | 32.6 | 26.6 | 13.8 | 27.0 | 0.9 | 35.8 | 100.0 |
| cv-aml | 226 | 8.6 | 34.3 | 34.7 | 34.7 | 34.7 | 41.7 | 33.8 | 15.8 | 33.9 | 8.0 | 42.0 | 100.0 |
| cv-ev-msg | 226 | 1.5 | 82.1 | 93.6 | 95.1 | 95.1 | 45.0 | 59.9 | 32.1 | 95.2 | 93.8 | 95.1 | 100.0 |
| cv-ev-nb | 226 | 38.1 | 97.6 | 99.1 | 99.1 | 99.1 | 85.5 | 85.5 | 38.0 | 99.3 | 98.2 | 99.1 | 100.0 |
| cv-ev-merge | 226 | 38.1 | 98.7 | 99.1 | 99.1 | 99.1 | 85.5 | 88.4 | 38.4 | 99.3 | 98.2 | 99.1 | 100.0 |
| cv-ev-budget | 226 | 37.6 | 98.2 | 98.7 | 98.7 | 98.7 | 85.5 | 88.4 | 38.4 | 99.0 | 97.3 | 99.1 | 100.0 |
| cv-ev-gov-only | 226 | 37.8 | 98.5 | 98.7 | 98.7 | 98.7 | 86.1 | 89.0 | 38.5 | 99.0 | 97.3 | 99.1 | 100.0 |
| cv-ev-gov | 226 | 36.5 | 95.4 | 95.6 | 95.6 | 95.6 | 83.2 | 86.2 | 37.3 | 95.9 | 94.2 | 96.0 | 96.9 |
| cv-ev-msg-mem | 226 | 9.5 | 81.4 | 93.6 | 95.1 | 95.1 | 52.2 | 63.3 | 31.9 | 95.2 | 93.8 | 95.1 | 100.0 |
| cv-ev-budget-mem | 226 | 38.5 | 98.0 | 98.7 | 98.7 | 98.7 | 85.9 | 88.2 | 38.3 | 99.0 | 97.3 | 99.1 | 100.0 |
| cv-ev-abstain-observe | 226 | 37.8 | 98.5 | 98.7 | 98.7 | 98.7 | 86.1 | 89.0 | 38.5 | 99.0 | 97.3 | 99.1 | 100.0 |
| cv-ev-final@2048 | 226 | 38.9 | 98.7 | 99.1 | 99.1 | 99.1 | 86.5 | 89.0 | 38.4 | 99.3 | 98.2 | 99.1 | 100.0 |
| cv-block-bm25 | 226 | 1.5 | 82.1 | 93.6 | 95.1 | 95.1 | 45.0 | 59.9 | 32.1 | 95.2 | 93.8 | 95.1 | 100.0 |
| keyword | 226 | 3.5 | 80.1 | 92.3 | 94.2 | 94.2 | 45.5 | 59.5 | 31.3 | 94.6 | 91.2 | 94.4 | 100.0 |
| bm25 | 226 | 1.3 | 74.8 | 91.2 | 94.2 | 94.2 | 40.5 | 55.3 | 29.0 | 94.6 | 91.2 | 94.4 | 100.0 |

### Token 效率 (全部评估单元; 聚合比值, 分母 = 有金标单元的返回 token 总量)

| 方案 | 返回 token/次 | 返回条数/次 | 带事实证据条数/次 | 合并条目数/次 | 有效证据/千 token | 送达事实/千 token | 无金标误返回率 |
|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 233.177 | 3.243 | 0.695 | 0.009 | 2.979 | 5.693 | 100.0 |
| cv-aml | 254.712 | 3.456 | 0.801 | 0.009 | 3.144 | 6.428 | 100.0 |
| cv-ev-msg | 898.040 | 10.903 | 1.867 | 0.066 | 2.079 | 5.193 | 100.0 |
| cv-ev-nb | 1861.332 | 6.681 | 1.929 | 6.239 | 1.036 | 2.610 | 100.0 |
| cv-ev-merge | 1004.690 | 4.584 | 1.929 | 3.991 | 1.920 | 4.836 | 100.0 |
| cv-ev-budget | 996.478 | 4.584 | 1.929 | 3.991 | 1.936 | 4.858 | 100.0 |
| cv-ev-gov-only | 996.850 | 4.593 | 1.929 | 3.996 | 1.935 | 4.856 | 100.0 |
| cv-ev-gov | 964.739 | 4.438 | 1.867 | 3.867 | 1.935 | 4.862 | 57.1 |
| cv-ev-msg-mem | 898.040 | 10.903 | 1.867 | 0.066 | 2.079 | 5.193 | 100.0 |
| cv-ev-budget-mem | 996.425 | 4.611 | 1.929 | 3.991 | 1.936 | 4.858 | 100.0 |
| cv-ev-abstain-observe | 996.850 | 4.593 | 1.929 | 3.996 | 1.935 | 4.856 | 100.0 |
| cv-ev-final@2048 | 998.341 | 4.681 | 1.929 | 4.013 | 1.932 | 4.867 | 100.0 |
| cv-block-bm25 | 854.942 | 10.903 | 1.867 | 0.066 | 2.184 | 5.455 | 100.0 |
| keyword | 833.257 | 9.982 | 1.858 | 0.066 | 2.230 | 5.544 | 100.0 |
| bm25 | 833.257 | 9.982 | 1.858 | 0.066 | 2.230 | 5.544 | 100.0 |

> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。

## Relevant vs Noisy

| 方案 | Rel R@1 | Rel R@10 | Rel R@100 | Rel FactRec@100 | Noisy R@1 | Noisy R@10 | Noisy R@100 | Noisy FactRec@100 | 鲁棒性比值* | 完全解决→跌落† |
|---|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 0.9 | 28.3 | 28.3 | 26.8 | 0.4 | 28.8 | 28.8 | 27.2 | 100.0 | 0.0 |
| cv-aml | 8.8 | 34.5 | 34.5 | 33.7 | 8.4 | 35.0 | 35.0 | 34.1 | 100.0 | 0.0 |
| cv-ev-msg | 1.8 | 94.2 | 95.1 | 95.2 | 1.3 | 92.9 | 95.1 | 95.2 | 100.0 | 1.8 |
| cv-ev-nb | 38.5 | 99.1 | 99.1 | 99.3 | 37.6 | 99.1 | 99.1 | 99.3 | 100.0 | 0.0 |
| cv-ev-merge | 38.5 | 99.1 | 99.1 | 99.3 | 37.6 | 99.1 | 99.1 | 99.3 | 100.0 | 0.0 |
| cv-ev-budget | 38.1 | 98.7 | 98.7 | 99.0 | 37.2 | 98.7 | 98.7 | 99.0 | 100.0 | 0.0 |
| cv-ev-gov-only | 38.5 | 98.7 | 98.7 | 99.0 | 37.2 | 98.7 | 98.7 | 99.0 | 100.0 | 0.0 |
| cv-ev-gov | 37.2 | 96.0 | 96.0 | 96.3 | 35.8 | 95.1 | 95.1 | 95.4 | 99.1 | 0.9 |
| cv-ev-msg-mem | 9.7 | 94.2 | 95.1 | 95.2 | 9.3 | 92.9 | 95.1 | 95.2 | 100.0 | 1.8 |
| cv-ev-budget-mem | 39.8 | 98.7 | 98.7 | 99.0 | 37.2 | 98.7 | 98.7 | 99.0 | 100.0 | 0.0 |
| cv-ev-abstain-observe | 38.5 | 98.7 | 98.7 | 99.0 | 37.2 | 98.7 | 98.7 | 99.0 | 100.0 | 0.0 |
| cv-ev-final@2048 | 39.8 | 99.1 | 99.1 | 99.3 | 38.1 | 99.1 | 99.1 | 99.3 | 100.0 | 0.0 |
| cv-block-bm25 | 1.8 | 94.2 | 95.1 | 95.2 | 1.3 | 92.9 | 95.1 | 95.2 | 100.0 | 1.8 |
| keyword | 3.5 | 93.8 | 94.2 | 94.6 | 3.5 | 90.7 | 94.2 | 94.6 | 100.0 | 5.3 |
| bm25 | 1.3 | 92.9 | 94.2 | 94.6 | 1.3 | 89.4 | 94.2 | 94.6 | 100.0 | 6.2 |

* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, Noisy 下跌到 100% 以下的比例。

## 噪声强度曲线 (Noisy, 四档)

| 方案 | L1 低 (R@10 / FactRec@100) | L2 中低 | L3 中高 | L4 高 |
|---|---|---|---|---|
| cv-aml-nomem | 27.1 / 25.9 | 25.0 / 24.7 | 28.1 / 25.6 | 35.2 / 32.8 |
| cv-aml | 35.4 / 36.5 | 35.0 / 35.4 | 32.8 / 30.6 | 37.0 / 34.6 |
| cv-ev-msg | 91.7 / 93.8 | 95.0 / 96.7 | 96.9 / 98.4 | 87.0 / 91.1 |
| cv-ev-nb | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 |
| cv-ev-merge | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 |
| cv-ev-budget | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 98.5 |
| cv-ev-gov-only | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 98.5 |
| cv-ev-gov | 95.8 / 96.9 | 93.3 / 93.3 | 100.0 / 100.0 | 90.7 / 91.1 |
| cv-ev-msg-mem | 91.7 / 93.8 | 95.0 / 96.7 | 96.9 / 98.4 | 87.0 / 91.1 |
| cv-ev-budget-mem | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 98.5 |
| cv-ev-abstain-observe | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 98.5 |
| cv-ev-final@2048 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 100.0 / 100.0 |
| cv-block-bm25 | 91.7 / 93.8 | 95.0 / 96.7 | 96.9 / 98.4 | 87.0 / 91.1 |
| keyword | 91.7 / 94.8 | 93.3 / 95.0 | 95.3 / 98.4 | 81.5 / 89.3 |
| bm25 | 91.7 / 94.8 | 90.0 / 95.0 | 95.3 / 98.4 | 79.6 / 89.3 |

## 分场景 (cv-ev-budget, 全部评估单元)

| 场景 | 单元 | R@10 | R@100 | FactRec@100 | 误导进前5 | 空返回 |
|---|---|---|---|---|---|---|
| api_compat_change | 16 | 100.0 | 100.0 | 100.0 | — | — |
| bug_fix | 14 | 100.0 | 100.0 | 100.0 | — | — |
| cache_invalidation | 16 | 100.0 | 100.0 | 100.0 | — | — |
| concurrency_lock | 14 | 100.0 | 100.0 | 100.0 | — | — |
| cross_session_experience | 14 | 100.0 | 100.0 | 100.0 | — | — |
| dependency_upgrade | 16 | 93.8 | 93.8 | 93.8 | — | — |
| falsified_solution | 16 | 100.0 | 100.0 | 100.0 | — | — |
| feature_impl | 14 | 100.0 | 100.0 | 100.0 | — | — |
| file_path_encoding | 16 | 100.0 | 100.0 | 100.0 | — | — |
| no_relevant_history | 无金标 | — | — | — | 14.3 | 0.0 |
| same_name_different_module | 14 | 100.0 | 100.0 | 100.0 | — | — |
| similar_error_different_root_cause | 14 | 92.9 | 92.9 | 94.3 | — | — |
| sqlite_migration | 16 | 100.0 | 100.0 | 100.0 | — | — |
| stack_trace_root_cause | 16 | 100.0 | 100.0 | 100.0 | — | — |
| superseded_plan | 16 | 100.0 | 100.0 | 100.0 | — | — |
| unit_test_regression | 14 | 92.9 | 92.9 | 96.4 | — | — |

## 按困难标签 (R@100 / MRR@10 / 有金标单元)

| 方案 | multi_session_evidence | multiple_candidates_one_verified | same_name_different_module | solution_in_later_message | stale_stronger_keyword_match | tool_log_buried | vocabulary_mismatch |
|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 15.0 / 35.0 / 20 | 27.3 / 38.6 / 22 | 42.9 / 38.7 / 14 | 20.0 / 33.1 / 40 | 22.2 / 19.9 / 18 | 25.0 / 32.3 / 32 | 16.7 / 12.5 / 24 |
| cv-aml | 25.0 / 50.0 / 20 | 31.8 / 46.9 / 22 | 50.0 / 45.2 / 14 | 25.0 / 38.1 / 40 | 27.8 / 31.0 / 18 | 28.1 / 38.8 / 32 | 20.8 / 15.2 / 24 |
| cv-ev-msg | 100.0 / 53.3 / 20 | 100.0 / 41.4 / 22 | 100.0 / 48.8 / 14 | 95.0 / 45.8 / 40 | 83.3 / 34.7 / 18 | 100.0 / 47.4 / 32 | 66.7 / 24.1 / 24 |
| cv-ev-nb | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 100.0 / 71.4 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-merge | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 100.0 / 71.4 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-budget | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 96.9 / 71.4 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-gov-only | 100.0 / 90.0 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 83.3 / 18 | 96.9 / 71.4 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-gov | 100.0 / 90.0 / 20 | 81.8 / 53.0 / 22 | 85.7 / 78.6 / 14 | 100.0 / 77.1 / 40 | 94.4 / 80.6 / 18 | 96.9 / 71.4 / 32 | 83.3 / 87.5 / 24 |
| cv-ev-msg-mem | 100.0 / 65.0 / 20 | 100.0 / 49.5 / 22 | 100.0 / 54.8 / 14 | 95.0 / 50.4 / 40 | 83.3 / 41.2 / 18 | 100.0 / 53.6 / 32 | 66.7 / 23.5 / 24 |
| cv-ev-budget-mem | 100.0 / 95.0 / 20 | 100.0 / 70.5 / 22 | 100.0 / 91.7 / 14 | 100.0 / 79.2 / 40 | 100.0 / 88.9 / 18 | 96.9 / 74.0 / 32 | 91.7 / 89.6 / 24 |
| cv-ev-abstain-observe | 100.0 / 90.0 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 83.3 / 18 | 96.9 / 71.4 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-final@2048 | 100.0 / 95.0 / 20 | 100.0 / 70.5 / 22 | 100.0 / 92.9 / 14 | 100.0 / 79.6 / 40 | 100.0 / 88.9 / 18 | 100.0 / 74.5 / 32 | 91.7 / 87.5 / 24 |
| cv-block-bm25 | 100.0 / 53.3 / 20 | 100.0 / 41.4 / 22 | 100.0 / 48.8 / 14 | 95.0 / 45.8 / 40 | 83.3 / 34.7 / 18 | 100.0 / 47.4 / 32 | 66.7 / 24.1 / 24 |
| keyword | 100.0 / 54.2 / 20 | 100.0 / 52.7 / 22 | 100.0 / 50.0 / 14 | 92.5 / 42.9 / 40 | 83.3 / 41.2 / 18 | 100.0 / 48.2 / 32 | 66.7 / 27.4 / 24 |
| bm25 | 100.0 / 44.3 / 20 | 100.0 / 44.3 / 22 | 100.0 / 50.0 / 14 | 92.5 / 37.2 / 40 | 83.3 / 32.6 / 18 | 100.0 / 43.1 / 32 | 66.7 / 21.4 / 24 |

## 语言 / 难度

| 方案 | 维度 | 取值 | 单元 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| cv-aml-nomem | language | en | 162 | 27.5 | 26.6 |
| cv-aml-nomem | language | zh | 64 | 31.2 | 27.9 |
| cv-aml-nomem | difficulty | easy | 74 | 27.0 | 24.3 |
| cv-aml-nomem | difficulty | hard | 78 | 30.8 | 29.2 |
| cv-aml-nomem | difficulty | medium | 74 | 27.7 | 27.3 |
| cv-aml | language | en | 162 | 28.1 | 27.4 |
| cv-aml | language | zh | 64 | 51.6 | 50.5 |
| cv-aml | difficulty | easy | 74 | 36.5 | 34.3 |
| cv-aml | difficulty | hard | 78 | 35.9 | 35.5 |
| cv-aml | difficulty | medium | 74 | 31.8 | 31.9 |
| cv-ev-msg | language | en | 162 | 95.7 | 97.5 |
| cv-ev-msg | language | zh | 64 | 88.3 | 89.4 |
| cv-ev-msg | difficulty | easy | 74 | 93.9 | 94.9 |
| cv-ev-msg | difficulty | hard | 78 | 94.9 | 97.4 |
| cv-ev-msg | difficulty | medium | 74 | 91.9 | 93.2 |
| cv-ev-nb | language | en | 162 | 99.4 | 99.4 |
| cv-ev-nb | language | zh | 64 | 98.4 | 99.2 |
| cv-ev-nb | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-nb | difficulty | hard | 78 | 98.7 | 99.4 |
| cv-ev-nb | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-merge | language | en | 162 | 99.4 | 99.4 |
| cv-ev-merge | language | zh | 64 | 98.4 | 99.2 |
| cv-ev-merge | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-merge | difficulty | hard | 78 | 98.7 | 99.4 |
| cv-ev-merge | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-budget | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget | language | zh | 64 | 96.9 | 98.0 |
| cv-ev-budget | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget | difficulty | hard | 78 | 97.4 | 98.3 |
| cv-ev-budget | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-gov-only | language | en | 162 | 99.4 | 99.4 |
| cv-ev-gov-only | language | zh | 64 | 96.9 | 98.0 |
| cv-ev-gov-only | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-gov-only | difficulty | hard | 78 | 97.4 | 98.3 |
| cv-ev-gov-only | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-gov | language | en | 162 | 96.9 | 96.9 |
| cv-ev-gov | language | zh | 64 | 92.2 | 93.3 |
| cv-ev-gov | difficulty | easy | 74 | 97.3 | 97.3 |
| cv-ev-gov | difficulty | hard | 78 | 93.6 | 94.5 |
| cv-ev-gov | difficulty | medium | 74 | 95.9 | 95.9 |
| cv-ev-msg-mem | language | en | 162 | 95.7 | 97.5 |
| cv-ev-msg-mem | language | zh | 64 | 88.3 | 89.4 |
| cv-ev-msg-mem | difficulty | easy | 74 | 93.9 | 94.9 |
| cv-ev-msg-mem | difficulty | hard | 78 | 94.9 | 97.4 |
| cv-ev-msg-mem | difficulty | medium | 74 | 91.9 | 93.2 |
| cv-ev-budget-mem | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget-mem | language | zh | 64 | 96.9 | 98.0 |
| cv-ev-budget-mem | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget-mem | difficulty | hard | 78 | 97.4 | 98.3 |
| cv-ev-budget-mem | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-abstain-observe | language | en | 162 | 99.4 | 99.4 |
| cv-ev-abstain-observe | language | zh | 64 | 96.9 | 98.0 |
| cv-ev-abstain-observe | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-abstain-observe | difficulty | hard | 78 | 97.4 | 98.3 |
| cv-ev-abstain-observe | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-final@2048 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-final@2048 | language | zh | 64 | 98.4 | 99.2 |
| cv-ev-final@2048 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-final@2048 | difficulty | hard | 78 | 98.7 | 99.4 |
| cv-ev-final@2048 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-block-bm25 | language | en | 162 | 95.7 | 97.5 |
| cv-block-bm25 | language | zh | 64 | 88.3 | 89.4 |
| cv-block-bm25 | difficulty | easy | 74 | 93.9 | 94.9 |
| cv-block-bm25 | difficulty | hard | 78 | 94.9 | 97.4 |
| cv-block-bm25 | difficulty | medium | 74 | 91.9 | 93.2 |
| keyword | language | en | 162 | 93.2 | 95.7 |
| keyword | language | zh | 64 | 89.8 | 91.7 |
| keyword | difficulty | easy | 74 | 91.2 | 93.5 |
| keyword | difficulty | hard | 78 | 95.5 | 98.1 |
| keyword | difficulty | medium | 74 | 89.9 | 91.9 |
| bm25 | language | en | 162 | 92.3 | 95.7 |
| bm25 | language | zh | 64 | 88.3 | 91.7 |
| bm25 | difficulty | easy | 74 | 91.2 | 93.5 |
| bm25 | difficulty | hard | 78 | 92.9 | 98.1 |
| bm25 | difficulty | medium | 74 | 89.2 | 91.9 |
## 工程记忆能力

| 方案 | 多证据单元 | 多证据 R@10 | 多证据 FactRec@100 | 噪声鲁棒性 | 过期证据 前5% / 压过有效证据% | 已证伪方案 前5% / 压过有效证据% | 无金标: 空返回% | 无金标: 误导进前5% | 无金标: 返回 token |
|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 214 | 30.1 | 28.5 | 100.0 | 86.7 / 27.3 | 100.0 / 10.0 | 0.0 | 14.3 | 128.286 |
| cv-aml | 214 | 34.8 | 34.0 | 100.0 | 86.7 / 27.3 | 93.8 / 10.0 | 0.0 | 14.3 | 128.286 |
| cv-ev-msg | 214 | 93.2 | 95.0 | 100.0 | 60.0 / 15.4 | 56.2 / 6.7 | 0.0 | 14.3 | 333.071 |
| cv-ev-nb | 214 | 99.1 | 99.3 | 100.0 | 73.3 / 6.7 | 68.8 / 6.7 | 0.0 | 14.3 | 685.571 |
| cv-ev-merge | 214 | 99.1 | 99.3 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget | 214 | 98.6 | 98.9 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-gov-only | 214 | 98.6 | 98.9 | 100.0 | 86.7 / 6.7 | 93.8 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-gov | 214 | 95.3 | 95.7 | 99.1 | 86.7 / 6.7 | 87.5 / 7.1 | 42.9 | 7.1 | 269.071 |
| cv-ev-msg-mem | 214 | 93.2 | 95.0 | 100.0 | 60.0 / 15.4 | 50.0 / 6.7 | 0.0 | 14.3 | 333.071 |
| cv-ev-budget-mem | 214 | 98.6 | 98.9 | 100.0 | 86.7 / 0.0 | 81.2 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-abstain-observe | 214 | 98.6 | 98.9 | 100.0 | 86.7 / 6.7 | 93.8 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-final@2048 | 214 | 99.1 | 99.3 | 100.0 | 86.7 / 6.7 | 81.2 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-block-bm25 | 214 | 93.2 | 95.0 | 100.0 | 60.0 / 15.4 | 56.2 / 6.7 | 0.0 | 14.3 | 333.071 |
| keyword | 214 | 91.8 | 94.3 | 100.0 | 46.7 / 15.4 | 56.2 / 21.4 | 0.0 | 14.3 | 288.500 |
| bm25 | 214 | 90.7 | 94.3 | 100.0 | 53.3 / 23.1 | 68.8 / 35.7 | 0.0 | 14.3 | 288.500 |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | — | — | — | — | 0.840 | 1.248 | 1.487 | — | — | 233.177 | 3.243 |
| cv-aml | 30.918 | 128.991 | 148.958 | 17.2 | 7.616 | 9.530 | 10.576 | 198.9 | 241.6 | 254.712 | 3.456 |
| cv-ev-msg | 30.755 | 126.784 | 134.846 | 17.5 | 4.684 | 6.479 | 7.108 | 194.8 | 241.6 | 898.040 | 10.903 |
| cv-ev-nb | 30.991 | 127.199 | 136.859 | 16.8 | 4.635 | 6.907 | 8.172 | 202.9 | 241.6 | 1861.332 | 6.681 |
| cv-ev-merge | 30.886 | 127.576 | 135.559 | 16.9 | 4.155 | 6.170 | 6.890 | 201.4 | 241.6 | 1004.690 | 4.584 |
| cv-ev-budget | 31.010 | 129.820 | 138.632 | 17.1 | 4.175 | 6.451 | 6.890 | 199.3 | 241.6 | 996.478 | 4.584 |
| cv-ev-gov-only | 30.984 | 128.148 | 135.754 | 17.1 | 10.142 | 13.713 | 14.890 | 199.9 | 241.6 | 996.850 | 4.593 |
| cv-ev-gov | 30.750 | 128.178 | 138.230 | 17.0 | 9.942 | 14.270 | 15.780 | 200.3 | 241.6 | 964.739 | 4.438 |
| cv-ev-msg-mem | 30.801 | 128.226 | 138.028 | 17.3 | 8.775 | 11.170 | 12.093 | 197.6 | 241.6 | 898.040 | 10.903 |
| cv-ev-budget-mem | 30.963 | 129.002 | 135.993 | 16.8 | 9.028 | 11.317 | 12.241 | 203.0 | 241.6 | 996.425 | 4.611 |
| cv-ev-abstain-observe | 30.957 | 128.852 | 136.606 | 16.9 | 10.129 | 13.602 | 14.728 | 201.8 | 241.6 | 996.850 | 4.593 |
| cv-ev-final@2048 | 30.851 | 127.540 | 135.039 | 17.2 | 14.345 | 17.950 | 19.166 | 198.3 | 241.6 | 998.341 | 4.681 |
| cv-block-bm25 | 27.896 | 33.162 | 37.586 | 34.1 | 1.723 | 2.869 | 3.078 | 100.2 | 241.6 | 854.942 | 10.903 |
| keyword | 0.129 | 0.558 | 0.722 | 5263.3 | 0.200 | 0.375 | 0.459 | 0.6 | 0.0 | 833.257 | 9.982 |
| bm25 | 0.130 | 0.552 | 0.682 | 5251.1 | 0.232 | 0.369 | 0.477 | 0.7 | 0.0 | 833.257 | 9.982 |

cv-aml 服务重启后重新打开租户 (加载索引 + 记忆表): p50 5.0 ms, p95 6.3 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-msg 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.7 ms, p95 8.9 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-nb 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.5 ms, p95 8.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-merge 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.7 ms, p95 9.0 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.9 ms, p95 9.2 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-gov-only 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.8 ms, p95 8.9 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-gov 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.9 ms, p95 8.9 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-msg-mem 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.5 ms, p95 8.7 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget-mem 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.6 ms, p95 9.0 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-abstain-observe 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.6 ms, p95 8.8 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-final@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.4 ms, p95 8.6 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 弃答阈值曲线 (observe 方案: cv-ev-gov)

对记录下来的置信特征离线重放弃答判定。误弃答 = 有相关证据却返回空 (代价最高); 真负例空返回 = 无相关历史的查询返回空 (期望的行为)。

| min_union_coverage | 误弃答率 (有金标) | 真负例空返回率 (无金标) | 误返回率 (无金标) |
|---|---|---|---|
| 0.00 | 3.1 | 42.9 | 57.1 |
| 0.10 | 3.5 | 50.0 | 50.0 |
| 0.20 | 5.8 | 92.9 | 7.1 |
| 0.30 | 10.2 | 100.0 | 0.0 |
| 0.40 | 15.9 | 100.0 | 0.0 |
| 0.50 | 31.0 | 100.0 | 0.0 |
| 0.60 | 44.2 | 100.0 | 0.0 |
| 0.70 | 63.7 | 100.0 | 0.0 |
| 0.80 | 88.5 | 100.0 | 0.0 |
| 0.90 | 96.0 | 100.0 | 0.0 |
| 1.00 | 99.1 | 100.0 | 0.0 |


## 诊断实验

本次运行未包含诊断实验 (`--diagnostics`)。

## 代表性失败案例 (cv-ev-budget)

| 场景 | 条件 | 噪声 | 失败类型 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| dependency_upgrade | noisy | 1 | partially_delivered | 50.0 | 50.0 |
| dependency_upgrade | relevant | 0 | partially_delivered | 50.0 | 50.0 |
| unit_test_regression | noisy | 1 | partially_delivered | 50.0 | 75.0 |
| unit_test_regression | relevant | 0 | partially_delivered | 50.0 | 75.0 |
| similar_error_different_root_cause | noisy | 4 | partially_delivered | 50.0 | 60.0 |
| similar_error_different_root_cause | relevant | 0 | partially_delivered | 50.0 | 60.0 |

### `asyncpg-driver-migration` — dependency_upgrade / noisy / L1 — partially_delivered

- 查询: Platform review failed our control plane: the component that reads and writes the robot state store is pinned to a client library line that went end-of-life back in 2021, and each of those round-trips stalls the whole asyncio loop, so the floor dashboard stutt
- 指标: R@10 50.0, R@100 50.0, FactRec@100 50.0, MsgRec@100 50.0
- 未送达的关键事实: `38 ms to 4 ms`; `200 simulated robots`; `PERSISTENCE_DRIVER=asyncpg`
  - top1 [snapshot]: [user] CU-344 came back red from the platform review. Two findings: our PostgreSQL access still runs on psycopg2-binary, a pin nobody has touched since 2021 that upstream
  - top2 [snapshot]: [user] Battery telemetry from the upper floor drops packets whenever the robots cross between access points — gaps of ten seconds or more, on both floors since Tuesday's 

### `asyncpg-driver-migration` — dependency_upgrade / relevant / L0 — partially_delivered

- 查询: Platform review failed our control plane: the component that reads and writes the robot state store is pinned to a client library line that went end-of-life back in 2021, and each of those round-trips stalls the whole asyncio loop, so the floor dashboard stutt
- 指标: R@10 50.0, R@100 50.0, FactRec@100 50.0, MsgRec@100 50.0
- 未送达的关键事实: `38 ms to 4 ms`; `200 simulated robots`; `PERSISTENCE_DRIVER=asyncpg`
  - top1 [snapshot]: [user] CU-344 came back red from the platform review. Two findings: our PostgreSQL access still runs on psycopg2-binary, a pin nobody has touched since 2021 that upstream

### `inhibit-anchor-test-regression` — unit_test_regression / noisy / L1 — partially_delivered

- 查询: 值班同学投诉：两条毫不相干的事件，一条把另一条压住了，该收到消息的人反而没收到。上个版本还没这个现象。帮忙查一下为什么压制范围变大了。
- 指标: R@10 50.0, R@100 50.0, FactRec@100 75.0, MsgRec@100 50.0
- 未送达的关键事实: `notify 包全绿`
  - top1 [snapshot]: [user] CI 挂了，internal/notify 下有个用例红了，同时值班那边也在投诉压制的问题，先从测试入手看。  [tool] $ go test ./internal/notify/ -run TestInhibitUnrelatedAlertsNotSuppressed -count=1 --- FAIL: TestInh
  - top2 [snapshot]: [user] 另一个事：看板断网重连后收不到实时推送，要手动刷新。  [assistant] 前端 WebSocket 重连后没有重新订阅主题，服务端照常推，客户端没挂上监听；补一个重连后重新订阅的逻辑即可，与通知链路无关。
  - top3 [snapshot]: [user] 这个改在哪儿？改动大吗？  [assistant] 在网关层的连接管理里，十几行的事，先走灰度。

### `inhibit-anchor-test-regression` — unit_test_regression / relevant / L0 — partially_delivered

- 查询: 值班同学投诉：两条毫不相干的事件，一条把另一条压住了，该收到消息的人反而没收到。上个版本还没这个现象。帮忙查一下为什么压制范围变大了。
- 指标: R@10 50.0, R@100 50.0, FactRec@100 75.0, MsgRec@100 50.0
- 未送达的关键事实: `notify 包全绿`
  - top1 [snapshot]: [user] CI 挂了，internal/notify 下有个用例红了，同时值班那边也在投诉压制的问题，先从测试入手看。  [tool] $ go test ./internal/notify/ -run TestInhibitUnrelatedAlertsNotSuppressed -count=1 --- FAIL: TestInh
  - top2 [snapshot]: [user] 这测试是老用例还是新加的？怎么现在才红？  [assistant] 用例上周就合进 inhibit_test.go，一直全绿；这次重构改了匹配语义才踩中。单测先红比线上炸幸运，修复后我再补两条锚定场景的用例，防止下次又被改回去。
  - top3 [snapshot]: [user] 值班那边要不要发个说明？他们被这个事烦了一上午。  [assistant] 发，把误伤的时段、修复时间写清楚，附上回归结果的截图，群里同步一份；再留一句如果还有类似反馈直接找值班平台组。

### `search-rejection-export-deep-paging` — similar_error_different_root_cause / noisy / L4 — partially_delivered

- 查询: 大促压测开始二十分钟后，search-api 大量超时，日志里又是 es_rejected_execution_exception，rejecting execution of searching。上半年集群也报过一回同样的异常，当时把批量调小、队列调大就压下去了，这次照方抓药完全没用，队列调大之后超时反而更多。帮我看看这次的拒绝到底发生在哪一侧、卡在什么环节，别再套老结论。
- 指标: R@10 50.0, R@100 50.0, FactRec@100 60.0, MsgRec@100 100.0
- 未送达的关键事实: ``search_after` 游标翻页`; `并发从 8 降到 2`
  - top1 [snapshot]: [user] 压测开始 20 分钟后 search-api 大面积超时，运营侧报表也刷不出来，日志刷屏： ElasticsearchStatusException[Elasticsearch exception [type=es_rejected_execution_exception, reason=rejecting executio
  - top2 [snapshot]: [user] 昨晚类目重建任务一跑，sync-worker 全线报 es_rejected_execution_exception，bulk 大面积失败，跟这次压测报的是同一个异常吗？值班的都想直接套上次的方案，我先拦一下来对齐。  [tool] $ curl -s "es-data-02:9200/_cat/thread_pool/wr
  - top3 [snapshot]: [user] 改造和错峰都上了，重跑一轮大促压测，流量模型跟上次一样。值班要一句能进发布说明的结论，别再靠人肉盯日志发现问题。  [assistant] 复测结论：导出改 `search_after` 游标并错峰后重跑大促压测，search 池 rejected 增长归零，search-api P99 从 2.4s 回到 320ms，全程

### `search-rejection-export-deep-paging` — similar_error_different_root_cause / relevant / L0 — partially_delivered

- 查询: 大促压测开始二十分钟后，search-api 大量超时，日志里又是 es_rejected_execution_exception，rejecting execution of searching。上半年集群也报过一回同样的异常，当时把批量调小、队列调大就压下去了，这次照方抓药完全没用，队列调大之后超时反而更多。帮我看看这次的拒绝到底发生在哪一侧、卡在什么环节，别再套老结论。
- 指标: R@10 50.0, R@100 50.0, FactRec@100 60.0, MsgRec@100 100.0
- 未送达的关键事实: ``search_after` 游标翻页`; `并发从 8 降到 2`
  - top1 [snapshot]: [user] 压测开始 20 分钟后 search-api 大面积超时，运营侧报表也刷不出来，日志刷屏： ElasticsearchStatusException[Elasticsearch exception [type=es_rejected_execution_exception, reason=rejecting executio
  - top2 [snapshot]: [user] 改造和错峰都上了，重跑一轮大促压测，流量模型跟上次一样。值班要一句能进发布说明的结论，别再靠人肉盯日志发现问题。  [assistant] 复测结论：导出改 `search_after` 游标并错峰后重跑大促压测，search 池 rejected 增长归零，search-api P99 从 2.4s 回到 320ms，全程
  - top3 [snapshot]: 再加一条 rejected 突增告警，以后这类问题要自动浮出来，别等压测才发现。


## 未运行 / 限制

- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
