# AML 代理评测基线报告 — 2026-12-20T13:39:29Z

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `cc019dd3bafb54981ecefd900eb080876cd18f80`; Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-corpus/1` seed=20261220, 分块 `official`, 指纹 `450eb511eccfe056…`; 32 仓库 / 160 任务 / 320 单元 (默认单元 320); 本次评估 240 单元, top_k=100; 有金标单元平均 1.946903 个证据组
- 峰值常驻内存: 75.6 MiB

## 检索方案

- **keyword** — A 简单关键词检索 (消息级)
- **bm25** — B 标准 BM25 (消息级)
- **cv-default** — C Context Vault 默认检索 (进程内, 无记忆融合)
- **cv-aml** — D Context Vault AML Add/Search 完整路径 (HTTP)
- **cv-context-fullblock** — 诊断: C 的排序 + 返回整条消息
- **cv-block-bm25** — 诊断: Context Vault 自己的块级打分器对所有块排序, 按消息粒度返回整条消息

## 方案对比 (主指标, 全部评估单元)

| 方案 | 有金标单元 | R@1 | R@5 | R@10 | R@20 | R@100 | MRR@10 | nDCG@10 | P@5 | FactRec@100 | MsgRec@100 | SessRec@100 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| keyword | 226 | 3.5 | 80.3 | 92.3 | 94.2 | 94.2 | 45.5 | 59.5 | 31.4 | 94.6 | 94.4 | 100.0 |
| bm25 | 226 | 1.3 | 74.8 | 91.2 | 94.2 | 94.2 | 40.5 | 55.3 | 29.0 | 94.6 | 94.4 | 100.0 |
| cv-default | 226 | 0.7 | 28.3 | 28.5 | 28.5 | 28.5 | 32.6 | 26.6 | 13.8 | 27.0 | 35.8 | 100.0 |
| cv-aml | 226 | 8.6 | 34.3 | 34.7 | 34.7 | 34.7 | 41.7 | 33.8 | 15.8 | 33.9 | 42.0 | 100.0 |
| cv-aml-nomem | 226 | 0.7 | 28.3 | 28.5 | 28.5 | 28.5 | 32.6 | 26.6 | 13.8 | 27.0 | 35.8 | 100.0 |
| cv-context-fullblock | 226 | 1.5 | 35.4 | 35.6 | 35.6 | 35.6 | 33.5 | 27.2 | 14.2 | 30.8 | 35.8 | 100.0 |
| cv-block-bm25 | 226 | 1.5 | 82.1 | 93.6 | 95.1 | 95.1 | 45.0 | 60.0 | 32.1 | 95.2 | 95.1 | 100.0 |

> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。

## Relevant vs Noisy

| 方案 | Rel R@1 | Rel R@10 | Rel R@100 | Rel FactRec@100 | Noisy R@1 | Noisy R@10 | Noisy R@100 | Noisy FactRec@100 | 鲁棒性比值* | 完全解决→跌落† |
|---|---|---|---|---|---|---|---|---|---|---|
| keyword | 3.5 | 93.8 | 94.2 | 94.6 | 3.5 | 90.7 | 94.2 | 94.6 | 100.0 | 5.3 |
| bm25 | 1.3 | 92.9 | 94.2 | 94.6 | 1.3 | 89.4 | 94.2 | 94.6 | 100.0 | 6.2 |
| cv-default | 0.9 | 28.3 | 28.3 | 26.8 | 0.4 | 28.8 | 28.8 | 27.2 | 100.0 | 0.0 |
| cv-aml | 8.8 | 34.5 | 34.5 | 33.7 | 8.4 | 35.0 | 35.0 | 34.1 | 100.0 | 0.0 |
| cv-aml-nomem | 0.9 | 28.3 | 28.3 | 26.8 | 0.4 | 28.8 | 28.8 | 27.2 | 100.0 | 0.0 |
| cv-context-fullblock | 1.8 | 35.4 | 35.4 | 30.7 | 1.3 | 35.8 | 35.8 | 31.0 | 100.0 | 0.0 |
| cv-block-bm25 | 1.8 | 94.2 | 95.1 | 95.2 | 1.3 | 92.9 | 95.1 | 95.2 | 100.0 | 1.8 |

* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, Noisy 下跌到 100% 以下的比例。

## 噪声强度曲线 (Noisy, 四档)

| 方案 | L1 低 (R@10 / FactRec@100) | L2 中低 | L3 中高 | L4 高 |
|---|---|---|---|---|
| keyword | 91.7 / 94.8 | 93.3 / 95.0 | 95.3 / 98.4 | 81.5 / 89.3 |
| bm25 | 91.7 / 94.8 | 90.0 / 95.0 | 95.3 / 98.4 | 79.6 / 89.3 |
| cv-default | 27.1 / 25.9 | 25.0 / 24.7 | 28.1 / 25.6 | 35.2 / 32.8 |
| cv-aml | 35.4 / 36.5 | 35.0 / 35.4 | 32.8 / 30.6 | 37.0 / 34.6 |
| cv-aml-nomem | 27.1 / 25.9 | 25.0 / 24.7 | 28.1 / 25.6 | 35.2 / 32.8 |
| cv-context-fullblock | 35.4 / 30.1 | 35.0 / 29.1 | 34.4 / 30.0 | 38.9 / 35.2 |
| cv-block-bm25 | 91.7 / 93.8 | 95.0 / 96.7 | 96.9 / 98.4 | 87.0 / 91.1 |

## 分场景 (cv-aml, 全部评估单元)

| 场景 | 单元 | R@10 | R@100 | FactRec@100 | 误导进前5 | 空返回 |
|---|---|---|---|---|---|---|
| api_compat_change | 16 | 37.5 | 37.5 | 29.2 | — | — |
| bug_fix | 14 | 42.9 | 42.9 | 42.1 | — | — |
| cache_invalidation | 16 | 31.2 | 31.2 | 31.5 | — | — |
| concurrency_lock | 14 | 28.6 | 28.6 | 27.9 | — | — |
| cross_session_experience | 14 | 28.6 | 28.6 | 35.0 | — | — |
| dependency_upgrade | 16 | 37.5 | 37.5 | 34.2 | — | — |
| falsified_solution | 16 | 25.0 | 25.0 | 27.5 | — | — |
| feature_impl | 14 | 21.4 | 21.4 | 21.4 | — | — |
| file_path_encoding | 16 | 37.5 | 37.5 | 35.4 | — | — |
| no_relevant_history | 无金标 | — | — | — | 14.3 | 0.0 |
| same_name_different_module | 14 | 50.0 | 50.0 | 41.9 | — | — |
| similar_error_different_root_cause | 14 | 50.0 | 50.0 | 47.1 | — | — |
| sqlite_migration | 16 | 15.6 | 15.6 | 20.4 | — | — |
| stack_trace_root_cause | 16 | 25.0 | 25.0 | 28.1 | — | — |
| superseded_plan | 16 | 25.0 | 25.0 | 22.5 | — | — |
| unit_test_regression | 14 | 71.4 | 71.4 | 70.7 | — | — |

## 按困难标签 (R@100 / MRR@10 / 有金标单元)

| 方案 | multi_session_evidence | multiple_candidates_one_verified | same_name_different_module | solution_in_later_message | stale_stronger_keyword_match | tool_log_buried | vocabulary_mismatch |
|---|---|---|---|---|---|---|---|
| keyword | 100.0 / 54.2 / 20 | 100.0 / 52.7 / 22 | 100.0 / 50.0 / 14 | 92.5 / 42.9 / 40 | 83.3 / 41.2 / 18 | 100.0 / 48.2 / 32 | 66.7 / 27.4 / 24 |
| bm25 | 100.0 / 44.3 / 20 | 100.0 / 44.3 / 22 | 100.0 / 50.0 / 14 | 92.5 / 37.2 / 40 | 83.3 / 32.6 / 18 | 100.0 / 43.1 / 32 | 66.7 / 21.4 / 24 |
| cv-default | 15.0 / 35.0 / 20 | 27.3 / 38.6 / 22 | 42.9 / 38.7 / 14 | 20.0 / 33.1 / 40 | 22.2 / 19.9 / 18 | 25.0 / 32.3 / 32 | 16.7 / 12.5 / 24 |
| cv-aml | 25.0 / 50.0 / 20 | 31.8 / 46.9 / 22 | 50.0 / 45.2 / 14 | 25.0 / 38.1 / 40 | 27.8 / 31.0 / 18 | 28.1 / 38.8 / 32 | 20.8 / 15.2 / 24 |
| cv-aml-nomem | 15.0 / 35.0 / 20 | 27.3 / 38.6 / 22 | 42.9 / 38.7 / 14 | 20.0 / 33.1 / 40 | 22.2 / 19.9 / 18 | 25.0 / 32.3 / 32 | 16.7 / 12.5 / 24 |
| cv-context-fullblock | 25.0 / 35.0 / 20 | 40.9 / 38.6 / 22 | 42.9 / 38.7 / 14 | 37.5 / 33.1 / 40 | 22.2 / 19.9 / 18 | 34.4 / 32.3 / 32 | 16.7 / 12.5 / 24 |
| cv-block-bm25 | 100.0 / 53.3 / 20 | 100.0 / 41.4 / 22 | 100.0 / 48.8 / 14 | 95.0 / 45.8 / 40 | 83.3 / 34.7 / 18 | 100.0 / 47.4 / 32 | 66.7 / 24.1 / 24 |

## 语言 / 难度

| 方案 | 维度 | 取值 | 单元 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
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
| cv-default | language | en | 162 | 27.5 | 26.6 |
| cv-default | language | zh | 64 | 31.2 | 27.9 |
| cv-default | difficulty | easy | 74 | 27.0 | 24.3 |
| cv-default | difficulty | hard | 78 | 30.8 | 29.2 |
| cv-default | difficulty | medium | 74 | 27.7 | 27.3 |
| cv-aml | language | en | 162 | 28.1 | 27.4 |
| cv-aml | language | zh | 64 | 51.6 | 50.5 |
| cv-aml | difficulty | easy | 74 | 36.5 | 34.3 |
| cv-aml | difficulty | hard | 78 | 35.9 | 35.5 |
| cv-aml | difficulty | medium | 74 | 31.8 | 31.9 |
| cv-aml-nomem | language | en | 162 | 27.5 | 26.6 |
| cv-aml-nomem | language | zh | 64 | 31.2 | 27.9 |
| cv-aml-nomem | difficulty | easy | 74 | 27.0 | 24.3 |
| cv-aml-nomem | difficulty | hard | 78 | 30.8 | 29.2 |
| cv-aml-nomem | difficulty | medium | 74 | 27.7 | 27.3 |
| cv-context-fullblock | language | en | 162 | 37.3 | 32.0 |
| cv-context-fullblock | language | zh | 64 | 31.2 | 27.9 |
| cv-context-fullblock | difficulty | easy | 74 | 31.1 | 26.7 |
| cv-context-fullblock | difficulty | hard | 78 | 41.0 | 34.6 |
| cv-context-fullblock | difficulty | medium | 74 | 34.5 | 31.0 |
| cv-block-bm25 | language | en | 162 | 95.7 | 97.5 |
| cv-block-bm25 | language | zh | 64 | 88.3 | 89.4 |
| cv-block-bm25 | difficulty | easy | 74 | 93.9 | 94.9 |
| cv-block-bm25 | difficulty | hard | 78 | 94.9 | 97.4 |
| cv-block-bm25 | difficulty | medium | 74 | 91.9 | 93.2 |
## 工程记忆能力

| 方案 | 多证据单元 | 多证据 R@10 | 多证据 FactRec@100 | 噪声鲁棒性 | 过期证据 前5% / 压过有效证据% | 已证伪方案 前5% / 压过有效证据% | 无金标: 空返回% | 无金标: 误导进前5% | 无金标: 返回 token |
|---|---|---|---|---|---|---|---|---|---|
| keyword | 214 | 91.8 | 94.3 | 100.0 | 46.7 / 15.4 | 56.2 / 21.4 | 0.0 | 14.3 | 288.500 |
| bm25 | 214 | 90.7 | 94.3 | 100.0 | 53.3 / 23.1 | 62.5 / 35.7 | 0.0 | 14.3 | 288.500 |
| cv-default | 214 | 30.1 | 28.5 | 100.0 | 86.7 / 27.3 | 100.0 / 10.0 | 0.0 | 14.3 | 128.286 |
| cv-aml | 214 | 34.8 | 34.0 | 100.0 | 86.7 / 27.3 | 93.8 / 10.0 | 0.0 | 14.3 | 128.286 |
| cv-aml-nomem | 214 | 30.1 | 28.5 | 100.0 | 86.7 / 27.3 | 100.0 / 10.0 | 0.0 | 14.3 | 128.286 |
| cv-context-fullblock | 214 | 37.6 | 32.6 | 100.0 | 86.7 / 27.3 | 100.0 / 9.1 | 0.0 | 14.3 | 130.000 |
| cv-block-bm25 | 214 | 93.2 | 95.0 | 100.0 | 60.0 / 15.4 | 56.2 / 6.7 | 0.0 | 14.3 | 333.071 |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| keyword | 0.070 | 0.301 | 0.430 | 9359.8 | 0.093 | 0.145 | 0.189 | 0.4 | 0.0 | 833.257 | 9.982 |
| bm25 | 0.069 | 0.299 | 0.390 | 9570.0 | 0.107 | 0.166 | 0.231 | 0.4 | 0.0 | 833.257 | 9.982 |
| cv-default | 33.962 | 38.522 | 40.983 | 29.1 | 1.292 | 2.106 | 2.862 | 117.3 | 223.8 | 233.177 | 3.243 |
| cv-aml | 46.968 | 118.058 | 126.141 | 15.0 | 4.288 | 15.000 | 16.341 | 227.3 | 223.8 | 254.712 | 3.456 |
| cv-aml-nomem | — | — | — | — | 0.599 | 0.833 | 1.017 | — | — | 233.177 | 3.243 |
| cv-context-fullblock | 32.898 | 36.046 | 38.128 | 30.2 | 0.994 | 1.567 | 2.133 | 112.8 | 223.8 | 251.735 | 3.243 |
| cv-block-bm25 | 32.879 | 36.028 | 39.094 | 29.7 | 0.900 | 1.384 | 1.980 | 114.9 | 223.8 | 854.942 | 10.903 |

cv-aml 服务重启后重新打开租户 (加载索引 + 记忆表): p50 3.6 ms, p95 4.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 诊断实验

本次运行未包含诊断实验 (`--diagnostics`)。

## 代表性失败案例 (cv-aml)

| 场景 | 条件 | 噪声 | 失败类型 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| superseded_plan | noisy | 4 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| cross_session_experience | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| cross_session_experience | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| cache_invalidation | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| cache_invalidation | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| feature_impl | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| feature_impl | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| concurrency_lock | noisy | 3 | not_retrieved | 0.0 | 0.0 |
| concurrency_lock | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| file_path_encoding | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| file_path_encoding | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| falsified_solution | noisy | 3 | not_retrieved | 0.0 | 0.0 |
| falsified_solution | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| api_compat_change | noisy | 3 | not_retrieved | 0.0 | 0.0 |
| api_compat_change | relevant | 0 | not_retrieved | 0.0 | 0.0 |

### `alert-grouping-fingerprint` — superseded_plan / noisy / L4 — not_retrieved

- 查询: 告警聚合现在线上跑的是哪种分组策略？早先那版按标签分组、靠时间窗攒一波再发的设计，在告警量上来之后还适用吗？群里说法不一，我该按哪版理解？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `把 labels 排序后哈希成 alert fingerprint`; `按 fingerprint 前缀聚类`; `旧的攒批窗口实现随本次上线一并废弃`; `比旧的攒批窗口少发 62% 的通知`
  - top1 [memory]: 聚合这块今天必须定稿：之前按标签分组攒批的那版，告警量破千之后通知延迟明显，群里倾向换掉。先把取舍讲清楚。
  - top2 [snapshot]: 旧方案：在 internal/grouping/cluster.go 里按标签的 job 与 severity 两个维度做分组，同一分组内的告警用 5 分钟时间窗攒一波，窗口关闭才统一外发；group_interval 固定 5 分钟，当时评估对每天几百条的告警量是适用的，聚合能省下八成重复通知；这只是过渡实现。
  - top3 [snapshot]: 上线前把效果量化，不然群里又要各说各话。

### `alert-grouping-fingerprint` — superseded_plan / relevant / L0 — not_retrieved

- 查询: 告警聚合现在线上跑的是哪种分组策略？早先那版按标签分组、靠时间窗攒一波再发的设计，在告警量上来之后还适用吗？群里说法不一，我该按哪版理解？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `把 labels 排序后哈希成 alert fingerprint`; `按 fingerprint 前缀聚类`; `旧的攒批窗口实现随本次上线一并废弃`; `比旧的攒批窗口少发 62% 的通知`
  - top1 [memory]: 聚合这块今天必须定稿：之前按标签分组攒批的那版，告警量破千之后通知延迟明显，群里倾向换掉。先把取舍讲清楚。
  - top2 [snapshot]: 上线前把效果量化，不然群里又要各说各话。

### `appeal-trace-lookup` — cross_session_experience / noisy / L2 — not_retrieved

- 查询: 客服组转来一个投诉：有条评论被拦了，用户喊冤说没违规。我得把这一单当时的判断依据整个调出来，弄清是词库拦的还是算法判的、分数各是多少，好跟用户交代。当初这套追查链路是怎么做的？去哪儿能查到？最久能查到多久之前的单子？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `appeal:trace:{trace_id}`; `键 TTL 设 30 天`; `命中的词表条目`; `build_trace_report(trace_id)`
  - top1 [snapshot]: 客服真拿着一单来问了：一条被拦的内容要给对方解释。别让值班再翻原始日志了，给我一个能直接跑的查法。
  - top2 [snapshot]: 上面要求申诉处理提速，现在人工翻原始日志对一单误杀的来龙去脉要个把小时。追查需要的要素得在设计阶段就定下来，别等事到临头再补。
  - top3 [snapshot]: 升级窗口放在月底，先在灰度节点跑回归集对比分数漂移，差异小于千分之一再全量；推理封装不用改接口。

### `appeal-trace-lookup` — cross_session_experience / relevant / L0 — not_retrieved

- 查询: 客服组转来一个投诉：有条评论被拦了，用户喊冤说没违规。我得把这一单当时的判断依据整个调出来，弄清是词库拦的还是算法判的、分数各是多少，好跟用户交代。当初这套追查链路是怎么做的？去哪儿能查到？最久能查到多久之前的单子？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `appeal:trace:{trace_id}`; `键 TTL 设 30 天`; `命中的词表条目`; `build_trace_report(trace_id)`
  - top1 [snapshot]: 客服真拿着一单来问了：一条被拦的内容要给对方解释。别让值班再翻原始日志了，给我一个能直接跑的查法。
  - top2 [snapshot]: 上面要求申诉处理提速，现在人工翻原始日志对一单误杀的来龙去脉要个把小时。追查需要的要素得在设计阶段就定下来，别等事到临头再补。

### `asyncpg-driver-migration` — dependency_upgrade / noisy / L1 — not_retrieved

- 查询: Platform review failed our control plane: the component that reads and writes the robot state store is pinned to a client library line that went end-of-life back in 2021, and each of those round-trips stalls the whole asyncio loop, so the floor dashboard stutt
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `psycopg2 2.8.6`; `asyncpg 0.29`; `$1 numbered placeholders`; `38 ms to 4 ms`
  - top1 [snapshot]: CU-344 came back red from the platform review. Two findings: our PostgreSQL access still runs on psycopg2-binary, a pin nobody has touched since 2021 that upstream no lon
  - top2 [snapshot]: Battery telemetry from the upper floor drops packets whenever the robots cross between access points — gaps of ten seconds or more, on both floors since Tuesday's access-

### `asyncpg-driver-migration` — dependency_upgrade / relevant / L0 — not_retrieved

- 查询: Platform review failed our control plane: the component that reads and writes the robot state store is pinned to a client library line that went end-of-life back in 2021, and each of those round-trips stalls the whole asyncio loop, so the floor dashboard stutt
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `psycopg2 2.8.6`; `asyncpg 0.29`; `$1 numbered placeholders`; `38 ms to 4 ms`
  - top1 [snapshot]: CU-344 came back red from the platform review. Two findings: our PostgreSQL access still runs on psycopg2-binary, a pin nobody has touched since 2021 that upstream no lon

### `chunk-concat-audio-drift` — superseded_plan / noisy / L1 — not_retrieved

- 查询: Ever since the recorder firmware update, hour-long lectures come out of the nightly batch with audio drifting ahead of the video by more than a second at the end. We already tried forcing a constant 30 fps frame rate (-vsync cfr) on the transcode and it did no
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `-ignore_editlist 1`; `audio edit list`; `-avoid_negative_ts make_zero`; `within 40 ms`
  - top1 [snapshot]: Firmware 2.4 makes the recorder split every capture into 10-minute chunk files, and transcoder/pipeline.py glues them with the concat demuxer before segmentation. Since t
  - top2 [snapshot]: Ops re-ran the Circuits 301 batch overnight with the normalization pass in place. Did the drift actually disappear?
  - top3 [snapshot]: The nightly retranscode backfill is starving fresh uploads. Split them in worker/celery_app.py?

### `chunk-concat-audio-drift` — superseded_plan / relevant / L0 — not_retrieved

- 查询: Ever since the recorder firmware update, hour-long lectures come out of the nightly batch with audio drifting ahead of the video by more than a second at the end. We already tried forcing a constant 30 fps frame rate (-vsync cfr) on the transcode and it did no
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `-ignore_editlist 1`; `audio edit list`; `-avoid_negative_ts make_zero`; `within 40 ms`
  - top1 [snapshot]: Firmware 2.4 makes the recorder split every capture into 10-minute chunk files, and transcoder/pipeline.py glues them with the concat demuxer before segmentation. Since t
  - top2 [snapshot]: Ops re-ran the Circuits 301 batch overnight with the normalization pass in place. Did the drift actually disappear?

### `dashboard-stale-after-backfill` — cache_invalidation / noisy / L2 — not_retrieved

- 查询: Since the December backfill the exec retention tile has served pre-backfill numbers for hours. The backfill job calls cache.invalidate('retention_daily') when it starts, so why does dashboard/cache.py keep serving stale rows, and what ordering fix did we land?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `repopulation race`; `system.view_refreshes.last_success_time`; `after the watermark advances`; `byte-identical to a direct MV query`
  - top1 [snapshot]: The exec dashboard retention tile still shows pre-backfill December numbers hours after ingest/backfill.py finished re-writing beacon_events. The job calls cache.invalida
  - top2 [snapshot]: $ pytest tests/ -k invalidation -q .. test_invalidation_after_refresh PASSED 2 passed in 0.84s  $ python -m dashboard.cache_probe --view retention_daily --replay-staging 
  - top3 [snapshot]: Design finalized the dashboard grid redesign — tiles move to a CSS grid with drag-and-drop.

### `dashboard-stale-after-backfill` — cache_invalidation / relevant / L0 — not_retrieved

- 查询: Since the December backfill the exec retention tile has served pre-backfill numbers for hours. The backfill job calls cache.invalidate('retention_daily') when it starts, so why does dashboard/cache.py keep serving stale rows, and what ordering fix did we land?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `repopulation race`; `system.view_refreshes.last_success_time`; `after the watermark advances`; `byte-identical to a direct MV query`
  - top1 [snapshot]: The exec dashboard retention tile still shows pre-backfill December numbers hours after ingest/backfill.py finished re-writing beacon_events. The job calls cache.invalida
  - top2 [snapshot]: $ pytest tests/ -k invalidation -q .. test_invalidation_after_refresh PASSED 2 passed in 0.84s  $ python -m dashboard.cache_probe --view retention_daily --replay-staging 

### `edition-remaining-counter` — feature_impl / noisy / L2 — not_retrieved

- 查询: Collectors keep phoning to ask how many prints are left in a limited run, and last month two buyers both walked away with 'edition 43 of 50' for the same print. We need a live remaining counter on the print page and a guarantee that concurrent checkouts can ne
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `remaining_count integer column on print_editions`; `remaining_count = remaining_count - 1`; `remaining_count > 0`; `raising SoldOutError`
  - top1 [snapshot]: Collectors keep calling to ask how many prints are left in a run, and twice this month the studio promised the same '43 of 50' slot to two different buyers. I want a live
  - top2 [snapshot]: Ops wants proof before this goes anywhere near the live print page. Show me two buyers can't take the last slot.
  - top3 [snapshot]: New studio assistant starts Monday — refresh the About page bio and swap in the group portrait.

### `edition-remaining-counter` — feature_impl / relevant / L0 — not_retrieved

- 查询: Collectors keep phoning to ask how many prints are left in a limited run, and last month two buyers both walked away with 'edition 43 of 50' for the same print. We need a live remaining counter on the print page and a guarantee that concurrent checkouts can ne
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `remaining_count integer column on print_editions`; `remaining_count = remaining_count - 1`; `remaining_count > 0`; `raising SoldOutError`
  - top1 [snapshot]: Collectors keep calling to ask how many prints are left in a run, and twice this month the studio promised the same '43 of 50' slot to two different buyers. I want a live
  - top2 [snapshot]: Ops wants proof before this goes anywhere near the live print page. Show me two buyers can't take the last slot.


## 未运行 / 限制

- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
