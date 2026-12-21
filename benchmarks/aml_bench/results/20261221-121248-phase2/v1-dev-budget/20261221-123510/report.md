# AML 代理评测报告 — 2026-12-21T04:35:10Z (套件: v1)

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `69a5d33ffd0d6f470494a633a9b7694c4526afb0`; Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-corpus/1` seed=20261220, 分块 `official`, 指纹 `450eb511eccfe056…`;  32 仓库 / 160 任务 / 320 单元 (默认单元 320); 本次评估 240 单元, top_k=100; 有金标单元平均 1.946903 个证据组
- 峰值常驻内存: 100.2 MiB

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
- **keyword@2048** — A 简单关键词检索 (消息级, IDF 加权) [budget_tokens=2048]
- **bm25@2048** — B 标准 BM25 (消息级, k1=1.2 b=0.75, 与 A 同一分词器) [budget_tokens=2048]

## 方案对比 (主指标, 全部评估单元)

| 方案 | 有金标单元 | R@1 | R@5 | R@10 | R@20 | R@100 | MRR@10 | nDCG@10 | P@5 | FactRec@100 | 完整证据率 | MsgRec@100 | SessRec@100 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 226 | 19.9 | 24.6 | 24.6 | 24.6 | 24.6 | 37.2 | 27.0 | 9.1 | 27.1 | 10.6 | 24.1 | 96.9 |
| cv-ev-budget@1024 | 226 | 37.6 | 92.0 | 92.0 | 92.0 | 92.0 | 84.5 | 84.4 | 35.8 | 92.6 | 85.4 | 92.5 | 100.0 |
| cv-ev-budget@2048 | 226 | 37.6 | 98.2 | 98.7 | 98.7 | 98.7 | 85.0 | 88.0 | 38.2 | 98.8 | 97.3 | 99.1 | 100.0 |
| cv-ev-budget@4096 | 226 | 37.6 | 98.2 | 98.7 | 98.7 | 98.7 | 85.0 | 88.0 | 38.2 | 98.8 | 97.3 | 99.1 | 100.0 |
| cv-ev-budget@8192 | 226 | 37.6 | 98.2 | 98.7 | 98.7 | 98.7 | 85.0 | 88.0 | 38.2 | 98.8 | 97.3 | 99.1 | 100.0 |
| cv-ev-budget-mem@1024 | 226 | 38.5 | 92.0 | 92.0 | 92.0 | 92.0 | 85.6 | 84.4 | 35.8 | 92.5 | 85.0 | 92.5 | 100.0 |
| cv-ev-budget-mem@2048 | 226 | 38.5 | 98.0 | 98.7 | 98.7 | 98.7 | 85.9 | 88.0 | 38.1 | 98.8 | 97.3 | 99.1 | 100.0 |
| cv-ev-budget-mem@4096 | 226 | 38.5 | 98.0 | 98.7 | 98.7 | 98.7 | 85.9 | 88.0 | 38.1 | 98.8 | 97.3 | 99.1 | 100.0 |
| cv-ev-gov-only@2048 | 226 | 37.8 | 98.5 | 98.7 | 98.7 | 98.7 | 85.5 | 88.6 | 38.3 | 98.8 | 97.3 | 99.1 | 100.0 |
| cv-ev-full@2048 | 226 | 37.6 | 98.2 | 98.7 | 98.7 | 98.7 | 85.0 | 88.1 | 38.2 | 98.8 | 97.3 | 99.1 | 100.0 |
| keyword@2048 | 226 | 3.5 | 80.1 | 92.3 | 94.2 | 94.2 | 45.5 | 59.5 | 31.3 | 94.6 | 91.2 | 94.4 | 100.0 |
| bm25@2048 | 226 | 1.3 | 74.8 | 91.2 | 94.2 | 94.2 | 40.5 | 55.3 | 29.0 | 94.6 | 91.2 | 94.4 | 100.0 |

### Token 效率 (全部评估单元; 聚合比值, 分母 = 有金标单元的返回 token 总量)

| 方案 | 返回 token/次 | 返回条数/次 | 带事实证据条数/次 | 合并条目数/次 | 有效证据/千 token | 送达事实/千 token | 无金标误返回率 |
|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 289.659 | 1.301 | 0.456 | 0.796 | 1.573 | 4.430 | 100.0 |
| cv-ev-budget@1024 | 813.695 | 3.482 | 1.788 | 3.084 | 2.197 | 5.552 | 100.0 |
| cv-ev-budget@2048 | 949.792 | 4.584 | 1.920 | 3.991 | 2.022 | 5.087 | 100.0 |
| cv-ev-budget@4096 | 949.792 | 4.584 | 1.920 | 3.991 | 2.022 | 5.087 | 100.0 |
| cv-ev-budget@8192 | 949.792 | 4.584 | 1.920 | 3.991 | 2.022 | 5.087 | 100.0 |
| cv-ev-budget-mem@1024 | 814.296 | 3.527 | 1.788 | 3.102 | 2.195 | 5.543 | 100.0 |
| cv-ev-budget-mem@2048 | 949.739 | 4.611 | 1.920 | 3.991 | 2.022 | 5.088 | 100.0 |
| cv-ev-budget-mem@4096 | 949.739 | 4.611 | 1.920 | 3.991 | 2.022 | 5.088 | 100.0 |
| cv-ev-gov-only@2048 | 951.460 | 4.593 | 1.920 | 3.996 | 2.018 | 5.078 | 100.0 |
| cv-ev-full@2048 | 948.673 | 4.580 | 1.920 | 3.987 | 2.024 | 5.093 | 100.0 |
| keyword@2048 | 833.257 | 9.982 | 1.858 | 0.066 | 2.230 | 5.544 | 100.0 |
| bm25@2048 | 833.257 | 9.982 | 1.858 | 0.066 | 2.230 | 5.544 | 100.0 |

> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。

## Relevant vs Noisy

| 方案 | Rel R@1 | Rel R@10 | Rel R@100 | Rel FactRec@100 | Noisy R@1 | Noisy R@10 | Noisy R@100 | Noisy FactRec@100 | 鲁棒性比值* | 完全解决→跌落† |
|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 20.4 | 25.7 | 25.7 | 28.1 | 19.5 | 23.5 | 23.5 | 26.0 | 93.6 | 3.5 |
| cv-ev-budget@1024 | 38.1 | 94.7 | 94.7 | 94.9 | 37.2 | 89.4 | 89.4 | 90.3 | 94.7 | 9.7 |
| cv-ev-budget@2048 | 38.1 | 98.7 | 98.7 | 98.8 | 37.2 | 98.7 | 98.7 | 98.8 | 100.0 | 0.0 |
| cv-ev-budget@4096 | 38.1 | 98.7 | 98.7 | 98.8 | 37.2 | 98.7 | 98.7 | 98.8 | 100.0 | 0.0 |
| cv-ev-budget@8192 | 38.1 | 98.7 | 98.7 | 98.8 | 37.2 | 98.7 | 98.7 | 98.8 | 100.0 | 0.0 |
| cv-ev-budget-mem@1024 | 39.8 | 94.7 | 94.7 | 94.9 | 37.2 | 89.4 | 89.4 | 90.1 | 95.1 | 10.6 |
| cv-ev-budget-mem@2048 | 39.8 | 98.7 | 98.7 | 98.8 | 37.2 | 98.7 | 98.7 | 98.8 | 100.0 | 0.0 |
| cv-ev-budget-mem@4096 | 39.8 | 98.7 | 98.7 | 98.8 | 37.2 | 98.7 | 98.7 | 98.8 | 100.0 | 0.0 |
| cv-ev-gov-only@2048 | 38.5 | 98.7 | 98.7 | 98.8 | 37.2 | 98.7 | 98.7 | 98.8 | 100.0 | 0.0 |
| cv-ev-full@2048 | 38.1 | 98.7 | 98.7 | 98.8 | 37.2 | 98.7 | 98.7 | 98.8 | 100.0 | 0.0 |
| keyword@2048 | 3.5 | 93.8 | 94.2 | 94.6 | 3.5 | 90.7 | 94.2 | 94.6 | 100.0 | 5.3 |
| bm25@2048 | 1.3 | 92.9 | 94.2 | 94.6 | 1.3 | 89.4 | 94.2 | 94.6 | 100.0 | 6.2 |

* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, Noisy 下跌到 100% 以下的比例。

## 噪声强度曲线 (Noisy, 四档)

| 方案 | L1 低 (R@10 / FactRec@100) | L2 中低 | L3 中高 | L4 高 |
|---|---|---|---|---|
| cv-ev-budget@512 | 31.2 / 35.8 | 23.3 / 25.1 | 25.0 / 27.2 | 14.8 / 17.0 |
| cv-ev-budget@1024 | 87.5 / 88.5 | 96.7 / 97.5 | 90.6 / 91.5 | 81.5 / 82.6 |
| cv-ev-budget@2048 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 97.8 |
| cv-ev-budget@4096 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 97.8 |
| cv-ev-budget@8192 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 97.8 |
| cv-ev-budget-mem@1024 | 87.5 / 88.5 | 96.7 / 97.5 | 90.6 / 91.5 | 81.5 / 81.9 |
| cv-ev-budget-mem@2048 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 97.8 |
| cv-ev-budget-mem@4096 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 97.8 |
| cv-ev-gov-only@2048 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 97.8 |
| cv-ev-full@2048 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 97.8 |
| keyword@2048 | 91.7 / 94.8 | 93.3 / 95.0 | 95.3 / 98.4 | 81.5 / 89.3 |
| bm25@2048 | 91.7 / 94.8 | 90.0 / 95.0 | 95.3 / 98.4 | 79.6 / 89.3 |

## 分场景 (cv-ev-budget@512, 全部评估单元)

| 场景 | 单元 | R@10 | R@100 | FactRec@100 | 误导进前5 | 空返回 |
|---|---|---|---|---|---|---|
| api_compat_change | 16 | 25.0 | 25.0 | 29.6 | — | — |
| bug_fix | 14 | 14.3 | 14.3 | 14.3 | — | — |
| cache_invalidation | 16 | 31.2 | 31.2 | 36.9 | — | — |
| concurrency_lock | 14 | 7.1 | 7.1 | 7.1 | — | — |
| cross_session_experience | 14 | 50.0 | 50.0 | 51.4 | — | — |
| dependency_upgrade | 16 | 18.8 | 18.8 | 22.1 | — | — |
| falsified_solution | 16 | 12.5 | 12.5 | 12.5 | — | — |
| feature_impl | 14 | 35.7 | 35.7 | 41.0 | — | — |
| file_path_encoding | 16 | 12.5 | 12.5 | 12.5 | — | — |
| no_relevant_history | 无金标 | — | — | — | 14.3 | 0.0 |
| same_name_different_module | 14 | 50.0 | 50.0 | 54.3 | — | — |
| similar_error_different_root_cause | 14 | 28.6 | 28.6 | 30.0 | — | — |
| sqlite_migration | 16 | 6.2 | 6.2 | 8.3 | — | — |
| stack_trace_root_cause | 16 | 6.2 | 6.2 | 8.3 | — | — |
| superseded_plan | 16 | 50.0 | 50.0 | 53.8 | — | — |
| unit_test_regression | 14 | 25.0 | 25.0 | 28.6 | — | — |

## 按困难标签 (R@100 / MRR@10 / 有金标单元)

| 方案 | multi_session_evidence | multiple_candidates_one_verified | same_name_different_module | solution_in_later_message | stale_stronger_keyword_match | tool_log_buried | vocabulary_mismatch |
|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 45.0 / 63.3 / 20 | 9.1 / 9.1 / 22 | 50.0 / 71.4 / 14 | 5.0 / 10.0 / 40 | 44.4 / 57.4 / 18 | 0.0 / 0.0 / 32 | 35.4 / 58.3 / 24 |
| cv-ev-budget@1024 | 92.5 / 88.3 / 20 | 97.7 / 71.2 / 22 | 92.9 / 92.9 / 14 | 92.5 / 77.1 / 40 | 94.4 / 79.6 / 18 | 85.9 / 66.7 / 32 | 81.2 / 95.8 / 24 |
| cv-ev-budget@2048 | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 96.9 / 67.7 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-budget@4096 | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 96.9 / 67.7 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-budget@8192 | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 96.9 / 67.7 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-budget-mem@1024 | 92.5 / 95.0 / 20 | 95.5 / 70.5 / 22 | 92.9 / 91.7 / 14 | 92.5 / 79.2 / 40 | 94.4 / 88.9 / 18 | 87.5 / 74.0 / 32 | 81.2 / 89.6 / 24 |
| cv-ev-budget-mem@2048 | 100.0 / 95.0 / 20 | 100.0 / 70.5 / 22 | 100.0 / 91.7 / 14 | 100.0 / 79.2 / 40 | 100.0 / 88.9 / 18 | 96.9 / 74.0 / 32 | 91.7 / 89.6 / 24 |
| cv-ev-budget-mem@4096 | 100.0 / 95.0 / 20 | 100.0 / 70.5 / 22 | 100.0 / 91.7 / 14 | 100.0 / 79.2 / 40 | 100.0 / 88.9 / 18 | 96.9 / 74.0 / 32 | 91.7 / 89.6 / 24 |
| cv-ev-gov-only@2048 | 100.0 / 90.0 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 83.3 / 18 | 96.9 / 67.7 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-full@2048 | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 96.9 / 67.7 / 32 | 91.7 / 95.8 / 24 |
| keyword@2048 | 100.0 / 54.2 / 20 | 100.0 / 52.7 / 22 | 100.0 / 50.0 / 14 | 92.5 / 42.9 / 40 | 83.3 / 41.2 / 18 | 100.0 / 48.2 / 32 | 66.7 / 27.4 / 24 |
| bm25@2048 | 100.0 / 44.3 / 20 | 100.0 / 44.3 / 22 | 100.0 / 50.0 / 14 | 92.5 / 37.2 / 40 | 83.3 / 32.6 / 18 | 100.0 / 43.1 / 32 | 66.7 / 21.4 / 24 |

## 语言 / 难度

| 方案 | 维度 | 取值 | 单元 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| cv-ev-budget@512 | language | en | 162 | 13.9 | 16.3 |
| cv-ev-budget@512 | language | zh | 64 | 51.6 | 54.2 |
| cv-ev-budget@512 | difficulty | easy | 74 | 29.7 | 32.5 |
| cv-ev-budget@512 | difficulty | hard | 78 | 13.5 | 15.5 |
| cv-ev-budget@512 | difficulty | medium | 74 | 31.1 | 33.8 |
| cv-ev-budget@1024 | language | en | 162 | 92.3 | 92.7 |
| cv-ev-budget@1024 | language | zh | 64 | 91.4 | 92.4 |
| cv-ev-budget@1024 | difficulty | easy | 74 | 98.0 | 98.3 |
| cv-ev-budget@1024 | difficulty | hard | 78 | 86.5 | 87.5 |
| cv-ev-budget@1024 | difficulty | medium | 74 | 91.9 | 92.3 |
| cv-ev-budget@2048 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget@2048 | language | zh | 64 | 96.9 | 97.3 |
| cv-ev-budget@2048 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget@2048 | difficulty | hard | 78 | 97.4 | 97.8 |
| cv-ev-budget@2048 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-budget@4096 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget@4096 | language | zh | 64 | 96.9 | 97.3 |
| cv-ev-budget@4096 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget@4096 | difficulty | hard | 78 | 97.4 | 97.8 |
| cv-ev-budget@4096 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-budget@8192 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget@8192 | language | zh | 64 | 96.9 | 97.3 |
| cv-ev-budget@8192 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget@8192 | difficulty | hard | 78 | 97.4 | 97.8 |
| cv-ev-budget@8192 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-budget-mem@1024 | language | en | 162 | 92.0 | 92.3 |
| cv-ev-budget-mem@1024 | language | zh | 64 | 92.2 | 93.1 |
| cv-ev-budget-mem@1024 | difficulty | easy | 74 | 98.0 | 98.3 |
| cv-ev-budget-mem@1024 | difficulty | hard | 78 | 87.2 | 88.0 |
| cv-ev-budget-mem@1024 | difficulty | medium | 74 | 91.2 | 91.5 |
| cv-ev-budget-mem@2048 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget-mem@2048 | language | zh | 64 | 96.9 | 97.3 |
| cv-ev-budget-mem@2048 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget-mem@2048 | difficulty | hard | 78 | 97.4 | 97.8 |
| cv-ev-budget-mem@2048 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-budget-mem@4096 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget-mem@4096 | language | zh | 64 | 96.9 | 97.3 |
| cv-ev-budget-mem@4096 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget-mem@4096 | difficulty | hard | 78 | 97.4 | 97.8 |
| cv-ev-budget-mem@4096 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-gov-only@2048 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-gov-only@2048 | language | zh | 64 | 96.9 | 97.3 |
| cv-ev-gov-only@2048 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-gov-only@2048 | difficulty | hard | 78 | 97.4 | 97.8 |
| cv-ev-gov-only@2048 | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-full@2048 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-full@2048 | language | zh | 64 | 96.9 | 97.3 |
| cv-ev-full@2048 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-full@2048 | difficulty | hard | 78 | 97.4 | 97.8 |
| cv-ev-full@2048 | difficulty | medium | 74 | 98.6 | 98.6 |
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
| cv-ev-budget@512 | 214 | 22.2 | 24.8 | 93.6 | 20.0 / 33.3 | 12.5 / — | 0.0 | 14.3 | 345.357 |
| cv-ev-budget@1024 | 214 | 91.6 | 92.2 | 94.7 | 73.3 / 9.1 | 50.0 / 14.3 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget@2048 | 214 | 98.6 | 98.7 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget@4096 | 214 | 98.6 | 98.7 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget@8192 | 214 | 98.6 | 98.7 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget-mem@1024 | 214 | 91.6 | 92.1 | 95.1 | 73.3 / 0.0 | 50.0 / 14.3 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget-mem@2048 | 214 | 98.6 | 98.7 | 100.0 | 86.7 / 0.0 | 81.2 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-budget-mem@4096 | 214 | 98.6 | 98.7 | 100.0 | 86.7 / 0.0 | 81.2 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-gov-only@2048 | 214 | 98.6 | 98.7 | 100.0 | 86.7 / 6.7 | 93.8 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-full@2048 | 214 | 98.6 | 98.7 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| keyword@2048 | 214 | 91.8 | 94.3 | 100.0 | 46.7 / 15.4 | 56.2 / 21.4 | 0.0 | 14.3 | 288.500 |
| bm25@2048 | 214 | 90.7 | 94.3 | 100.0 | 53.3 / 23.1 | 68.8 / 35.7 | 0.0 | 14.3 | 288.500 |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@512 | 31.667 | 132.562 | 143.832 | 16.8 | 4.306 | 6.051 | 6.823 | 203.0 | 241.6 | 289.659 | 1.301 |
| cv-ev-budget@1024 | 31.907 | 133.859 | 143.224 | 16.7 | 4.571 | 6.329 | 7.104 | 204.3 | 241.6 | 813.695 | 3.482 |
| cv-ev-budget@2048 | 31.042 | 131.416 | 141.206 | 17.0 | 4.564 | 6.896 | 8.045 | 200.2 | 241.6 | 949.792 | 4.584 |
| cv-ev-budget@4096 | 32.016 | 140.236 | 165.960 | 16.6 | 4.583 | 7.144 | 8.086 | 206.1 | 241.6 | 949.792 | 4.584 |
| cv-ev-budget@8192 | 30.677 | 129.983 | 150.374 | 16.9 | 4.342 | 6.774 | 7.985 | 201.8 | 241.6 | 949.792 | 4.584 |
| cv-ev-budget-mem@1024 | 30.829 | 127.758 | 139.678 | 17.4 | 8.741 | 10.823 | 11.958 | 195.8 | 241.6 | 814.296 | 3.527 |
| cv-ev-budget-mem@2048 | 30.712 | 126.631 | 132.870 | 17.1 | 9.122 | 11.346 | 12.932 | 200.0 | 241.6 | 949.739 | 4.611 |
| cv-ev-budget-mem@4096 | 30.991 | 128.230 | 136.815 | 17.1 | 9.021 | 11.728 | 12.958 | 200.1 | 241.6 | 949.739 | 4.611 |
| cv-ev-gov-only@2048 | 30.378 | 126.010 | 132.468 | 17.3 | 10.108 | 13.603 | 15.248 | 197.5 | 241.6 | 951.460 | 4.593 |
| cv-ev-full@2048 | 30.248 | 125.465 | 131.942 | 17.4 | 4.407 | 7.016 | 8.101 | 195.8 | 242.0 | 948.673 | 4.580 |
| keyword@2048 | 0.128 | 0.544 | 0.699 | 5373.4 | 0.390 | 0.695 | 0.826 | 0.6 | 0.0 | 833.257 | 9.982 |
| bm25@2048 | 0.128 | 0.538 | 0.668 | 5428.2 | 0.412 | 0.718 | 0.857 | 0.6 | 0.0 | 833.257 | 9.982 |

cv-ev-budget@512 服务重启后重新打开租户 (加载索引 + 记忆表): p50 8.0 ms, p95 9.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@1024 服务重启后重新打开租户 (加载索引 + 记忆表): p50 8.1 ms, p95 9.8 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.6 ms, p95 9.0 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@4096 服务重启后重新打开租户 (加载索引 + 记忆表): p50 8.3 ms, p95 10.4 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@8192 服务重启后重新打开租户 (加载索引 + 记忆表): p50 5.0 ms, p95 6.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget-mem@1024 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.5 ms, p95 8.6 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget-mem@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.5 ms, p95 8.6 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget-mem@4096 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.5 ms, p95 8.4 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-gov-only@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 7.5 ms, p95 8.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-full@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 24.2 ms, p95 33.0 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 诊断实验

本次运行未包含诊断实验 (`--diagnostics`)。

## 代表性失败案例 (cv-ev-budget@512)

| 场景 | 条件 | 噪声 | 失败类型 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| stack_trace_root_cause | noisy | 4 | not_retrieved | 0.0 | 0.0 |
| stack_trace_root_cause | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| concurrency_lock | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| concurrency_lock | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| feature_impl | noisy | 3 | not_retrieved | 0.0 | 0.0 |
| feature_impl | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| falsified_solution | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| falsified_solution | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| sqlite_migration | noisy | 4 | not_retrieved | 0.0 | 0.0 |
| sqlite_migration | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| file_path_encoding | noisy | 3 | not_retrieved | 0.0 | 0.0 |
| file_path_encoding | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| cache_invalidation | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| cache_invalidation | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| similar_error_different_root_cause | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| similar_error_different_root_cause | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | relevant | 0 | not_retrieved | 0.0 | 0.0 |

### `anchor-regex-nonetype-crash` — stack_trace_root_cause / noisy / L4 — not_retrieved

- 查询: oakdoc build --strict started crashing on ordinary pages after I pulled main. It dies with AttributeError: 'NoneType' object has no attribute 'strip' in oakdoc/parser.py extract_anchors on any page with a normal ## heading, while pages using the new {#custom-i
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `m.group(3) or m.group(2)`; `leaves group 3 as None`; `tests/test_parser.py`; `a heading with an explicit {#id} directive`
  - top1 [snapshot]: After pulling main this morning, oakdoc build --strict dies on the first ordinary page of our docs tree:  AttributeError: 'NoneType' object has no attribute 'strip'   Fil

### `anchor-regex-nonetype-crash` — stack_trace_root_cause / relevant / L0 — not_retrieved

- 查询: oakdoc build --strict started crashing on ordinary pages after I pulled main. It dies with AttributeError: 'NoneType' object has no attribute 'strip' in oakdoc/parser.py extract_anchors on any page with a normal ## heading, while pages using the new {#custom-i
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `m.group(3) or m.group(2)`; `leaves group 3 as None`; `tests/test_parser.py`; `a heading with an explicit {#id} directive`
  - top1 [snapshot]: After pulling main this morning, oakdoc build --strict dies on the first ordinary page of our docs tree:  AttributeError: 'NoneType' object has no attribute 'strip'   Fil

### `atomic-job-claim` — concurrency_lock / noisy / L2 — not_retrieved

- 查询: Something embarrassing happened on our staging box this week: one pipeline executed twice from beginning to end. Two containers spun up for build 4819, both pushed log chunks, and the artifact upload ran twice, so the release notes listed duplicate entries. It
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `BEGIN IMMEDIATE`; `RowsAffected == 0`; `TestClaimRace`; `TestClaimRace is green across 200 iterations`
  - top1 [snapshot]: Something embarrassing happened on our staging box this week: one pipeline executed twice, beginning to end. Two containers spun up for build 4819, both pushed log chunks

### `atomic-job-claim` — concurrency_lock / relevant / L0 — not_retrieved

- 查询: Something embarrassing happened on our staging box this week: one pipeline executed twice from beginning to end. Two containers spun up for build 4819, both pushed log chunks, and the artifact upload ran twice, so the release notes listed duplicate entries. It
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `BEGIN IMMEDIATE`; `RowsAffected == 0`; `TestClaimRace`; `TestClaimRace is green across 200 iterations`
  - top1 [snapshot]: Something embarrassing happened on our staging box this week: one pipeline executed twice, beginning to end. Two containers spun up for build 4819, both pushed log chunks

### `baseline-anomaly-checks` — feature_impl / noisy / L3 — not_retrieved

- 查询: Every Monday the on-call gets paged by the nightly row-count checks: a weekend backfill halves one table for a day and the static 'swing over 20% vs yesterday' rule fires. It can't tell a backfill from real drift, and it never learns what a table normally look
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `rivulet/checks/anomaly.py`; `baseline window of 14 runs`; `median absolute deviation`; `test_baseline_ignores_single_spike`
  - top1 [snapshot]: Paging story, again: Sunday's backfill cut the orders table to half its usual rows for one day, and the static rule ('row count swings more than 20% vs yesterday') woke e

### `baseline-anomaly-checks` — feature_impl / relevant / L0 — not_retrieved

- 查询: Every Monday the on-call gets paged by the nightly row-count checks: a weekend backfill halves one table for a day and the static 'swing over 20% vs yesterday' rule fires. It can't tell a backfill from real drift, and it never learns what a table normally look
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `rivulet/checks/anomaly.py`; `baseline window of 14 runs`; `median absolute deviation`; `test_baseline_ignores_single_spike`
  - top1 [snapshot]: Paging story, again: Sunday's backfill cut the orders table to half its usual rows for one day, and the static rule ('row count swings more than 20% vs yesterday') woke e

### `black-poster-fade-in` — falsified_solution / noisy / L2 — not_retrieved

- 查询: Posters for the Circuits 201 batch render as solid black images while the recordings themselves play fine. We had several competing explanations floating around. Which candidate was actually verified when we ran this down, and what change did we make in transc
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `fade-in from black`; `poster_seek_seconds`; `mean luma stays under 16`; `tests/test_thumbnails.py`
  - top1 [snapshot]: Instructors flagged the new Circuits 201 batch: every poster on the course page is pure black. The recordings themselves play fine. Slack has three theories going: (a) we

### `black-poster-fade-in` — falsified_solution / relevant / L0 — not_retrieved

- 查询: Posters for the Circuits 201 batch render as solid black images while the recordings themselves play fine. We had several competing explanations floating around. Which candidate was actually verified when we ran this down, and what change did we make in transc
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `fade-in from black`; `poster_seek_seconds`; `mean luma stays under 16`; `tests/test_thumbnails.py`
  - top1 [snapshot]: Instructors flagged the new Circuits 201 batch: every poster on the course page is pure black. The recordings themselves play fine. Slack has three theories going: (a) we

### `cache-schema-v2-migration` — sqlite_migration / noisy / L4 — not_retrieved

- 查询: A no-op oakdoc build re-parses all 214 pages after every branch switch because oakdoc/cache.py invalidates on mtime alone. We want content-hash invalidation in 2.0, but plenty of teammates still run 1.8 caches on disk — the upgrade has to migrate those in plac
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `PRAGMA user_version`; `ALTER TABLE entries ADD COLUMN content_hash`; `discarded and rebuilt`; `user_version == 2`
  - top1 [snapshot]: Profile from yesterday: after a branch switch, a no-op oakdoc build re-parses the whole tree — 9.4s that should be near zero. Cause is clear: cache validity is pure mtime

### `cache-schema-v2-migration` — sqlite_migration / relevant / L0 — not_retrieved

- 查询: A no-op oakdoc build re-parses all 214 pages after every branch switch because oakdoc/cache.py invalidates on mtime alone. We want content-hash invalidation in 2.0, but plenty of teammates still run 1.8 caches on disk — the upgrade has to migrate those in plac
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `PRAGMA user_version`; `ALTER TABLE entries ADD COLUMN content_hash`; `discarded and rebuilt`; `user_version == 2`
  - top1 [snapshot]: Profile from yesterday: after a branch switch, a no-op oakdoc build re-parses the whole tree — 9.4s that should be near zero. Cause is clear: cache validity is pure mtime

### `chunk-concat-audio-drift` — superseded_plan / noisy / L1 — not_retrieved

- 查询: Ever since the recorder firmware update, hour-long lectures come out of the nightly batch with audio drifting ahead of the video by more than a second at the end. We already tried forcing a constant 30 fps frame rate (-vsync cfr) on the transcode and it did no
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `-ignore_editlist 1`; `audio edit list`; `-avoid_negative_ts make_zero`; `within 40 ms`
  - top1 [snapshot]: Firmware 2.4 makes the recorder split every capture into 10-minute chunk files, and transcoder/pipeline.py glues them with the concat demuxer before segmentation. Since t

### `chunk-concat-audio-drift` — superseded_plan / relevant / L0 — not_retrieved

- 查询: Ever since the recorder firmware update, hour-long lectures come out of the nightly batch with audio drifting ahead of the video by more than a second at the end. We already tried forcing a constant 30 fps frame rate (-vsync cfr) on the transcode and it did no
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `-ignore_editlist 1`; `audio edit list`; `-avoid_negative_ts make_zero`; `within 40 ms`
  - top1 [snapshot]: Firmware 2.4 makes the recorder split every capture into 10-minute chunk files, and transcoder/pipeline.py glues them with the concat demuxer before segmentation. Since t


## 未运行 / 限制

- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
