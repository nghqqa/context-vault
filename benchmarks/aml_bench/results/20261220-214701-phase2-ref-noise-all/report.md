# AML 代理评测基线报告 — 2026-12-20T13:47:01Z

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `cc019dd3bafb54981ecefd900eb080876cd18f80`; Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-corpus/1` seed=20261220, 分块 `official`, 指纹 `70e17983c419ae86…`; 32 仓库 / 160 任务 / 800 单元 (默认单元 320); 本次评估 600 单元, top_k=100; 有金标单元平均 1.946903 个证据组
- 峰值常驻内存: 109.1 MiB

## 检索方案

- **keyword** — A 简单关键词检索 (消息级)
- **bm25** — B 标准 BM25 (消息级)
- **cv-default** — C Context Vault 默认检索 (进程内, 无记忆融合)
- **cv-aml** — D Context Vault AML Add/Search 完整路径 (HTTP)
- **cv-block-bm25** — 诊断: Context Vault 自己的块级打分器对所有块排序, 按消息粒度返回整条消息

## 方案对比 (主指标, 全部评估单元)

| 方案 | 有金标单元 | R@1 | R@5 | R@10 | R@20 | R@100 | MRR@10 | nDCG@10 | P@5 | FactRec@100 | MsgRec@100 | SessRec@100 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| keyword | 565 | 3.5 | 78.1 | 91.2 | 94.2 | 94.2 | 44.6 | 58.4 | 30.4 | 94.6 | 94.4 | 100.0 |
| bm25 | 565 | 1.2 | 72.5 | 90.1 | 94.2 | 94.2 | 38.8 | 53.6 | 28.1 | 94.6 | 94.4 | 100.0 |
| cv-default | 565 | 0.7 | 28.2 | 28.7 | 28.7 | 28.7 | 31.4 | 26.1 | 13.8 | 27.1 | 35.9 | 100.0 |
| cv-aml | 565 | 8.7 | 34.2 | 34.9 | 34.9 | 34.9 | 40.2 | 33.2 | 15.8 | 34.0 | 42.1 | 100.0 |
| cv-aml-nomem | 565 | 0.7 | 28.2 | 28.7 | 28.7 | 28.7 | 31.4 | 26.1 | 13.8 | 27.1 | 35.9 | 100.0 |
| cv-block-bm25 | 565 | 1.6 | 80.1 | 92.6 | 95.1 | 95.1 | 43.3 | 58.2 | 31.3 | 95.2 | 95.1 | 100.0 |

> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。

## Relevant vs Noisy

| 方案 | Rel R@1 | Rel R@10 | Rel R@100 | Rel FactRec@100 | Noisy R@1 | Noisy R@10 | Noisy R@100 | Noisy FactRec@100 | 鲁棒性比值* | 完全解决→跌落† |
|---|---|---|---|---|---|---|---|---|---|---|
| keyword | 3.5 | 93.8 | 94.2 | 94.6 | 3.5 | 90.6 | 94.2 | 94.6 | 100.0 | 11.5 |
| bm25 | 1.3 | 92.9 | 94.2 | 94.6 | 1.1 | 89.4 | 94.2 | 94.6 | 100.0 | 14.2 |
| cv-default | 0.9 | 28.3 | 28.3 | 26.8 | 0.7 | 28.8 | 28.8 | 27.2 | 100.0 | 0.0 |
| cv-aml | 8.8 | 34.5 | 34.5 | 33.7 | 8.6 | 35.0 | 35.0 | 34.1 | 100.0 | 0.0 |
| cv-aml-nomem | 0.9 | 28.3 | 28.3 | 26.8 | 0.7 | 28.8 | 28.8 | 27.2 | 100.0 | 0.0 |
| cv-block-bm25 | 1.8 | 94.2 | 95.1 | 95.2 | 1.5 | 92.1 | 95.1 | 95.2 | 100.0 | 9.7 |

* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, Noisy 下跌到 100% 以下的比例。

## 噪声强度曲线 (Noisy, 四档)

| 方案 | L1 低 (R@10 / FactRec@100) | L2 中低 | L3 中高 | L4 高 |
|---|---|---|---|---|
| keyword | 93.4 / 94.6 | 92.9 / 94.6 | 89.8 / 94.6 | 86.3 / 94.6 |
| bm25 | 92.5 / 94.6 | 92.0 / 94.6 | 88.9 / 94.6 | 84.1 / 94.6 |
| cv-default | 28.3 / 26.8 | 28.3 / 26.8 | 29.2 / 27.5 | 29.2 / 27.5 |
| cv-aml | 34.5 / 33.7 | 34.5 / 33.7 | 35.4 / 34.5 | 35.4 / 34.5 |
| cv-aml-nomem | 28.3 / 26.8 | 28.3 / 26.8 | 29.2 / 27.5 | 29.2 / 27.5 |
| cv-block-bm25 | 94.2 / 95.2 | 94.2 / 95.2 | 91.2 / 95.2 | 88.9 / 95.2 |

## 分场景 (cv-aml, 全部评估单元)

| 场景 | 单元 | R@10 | R@100 | FactRec@100 | 误导进前5 | 空返回 |
|---|---|---|---|---|---|---|
| api_compat_change | 40 | 37.5 | 37.5 | 29.2 | — | — |
| bug_fix | 35 | 42.9 | 42.9 | 42.1 | — | — |
| cache_invalidation | 40 | 32.5 | 32.5 | 32.5 | — | — |
| concurrency_lock | 35 | 28.6 | 28.6 | 27.9 | — | — |
| cross_session_experience | 35 | 30.0 | 30.0 | 36.1 | — | — |
| dependency_upgrade | 40 | 37.5 | 37.5 | 34.2 | — | — |
| falsified_solution | 40 | 25.0 | 25.0 | 27.5 | — | — |
| feature_impl | 35 | 21.4 | 21.4 | 21.4 | — | — |
| file_path_encoding | 40 | 37.5 | 37.5 | 35.4 | — | — |
| no_relevant_history | 无金标 | — | — | — | 40.0 | 0.0 |
| same_name_different_module | 35 | 50.0 | 50.0 | 41.9 | — | — |
| similar_error_different_root_cause | 35 | 50.0 | 50.0 | 47.1 | — | — |
| sqlite_migration | 40 | 15.0 | 15.0 | 19.9 | — | — |
| stack_trace_root_cause | 40 | 25.0 | 25.0 | 28.1 | — | — |
| superseded_plan | 40 | 25.0 | 25.0 | 22.5 | — | — |
| unit_test_regression | 35 | 71.4 | 71.4 | 70.7 | — | — |

## 按困难标签 (R@100 / MRR@10 / 有金标单元)

| 方案 | multi_session_evidence | multiple_candidates_one_verified | same_name_different_module | solution_in_later_message | stale_stronger_keyword_match | tool_log_buried | vocabulary_mismatch |
|---|---|---|---|---|---|---|---|
| keyword | 100.0 / 54.3 / 50 | 100.0 / 52.7 / 55 | 100.0 / 50.0 / 35 | 92.5 / 42.3 / 100 | 83.3 / 36.8 / 45 | 100.0 / 46.9 / 80 | 66.7 / 24.6 / 60 |
| bm25 | 100.0 / 44.6 / 50 | 100.0 / 41.1 / 55 | 100.0 / 48.6 / 35 | 92.5 / 36.4 / 100 | 83.3 / 29.4 / 45 | 100.0 / 41.3 / 80 | 66.7 / 18.6 / 60 |
| cv-default | 16.0 / 35.0 / 50 | 27.3 / 35.5 / 55 | 42.9 / 38.6 / 35 | 20.0 / 31.6 / 100 | 22.2 / 18.4 / 45 | 25.0 / 31.5 / 80 | 16.7 / 11.6 / 60 |
| cv-aml | 26.0 / 50.0 / 50 | 31.8 / 44.4 / 55 | 50.0 / 43.3 / 35 | 25.0 / 36.9 / 100 | 27.8 / 28.6 / 45 | 28.1 / 37.6 / 80 | 20.8 / 14.2 / 60 |
| cv-aml-nomem | 16.0 / 35.0 / 50 | 27.3 / 35.5 / 55 | 42.9 / 38.6 / 35 | 20.0 / 31.6 / 100 | 22.2 / 18.4 / 45 | 25.0 / 31.5 / 80 | 16.7 / 11.6 / 60 |
| cv-block-bm25 | 100.0 / 53.1 / 50 | 100.0 / 38.5 / 55 | 100.0 / 48.1 / 35 | 95.0 / 44.5 / 100 | 83.3 / 31.3 / 45 | 100.0 / 45.7 / 80 | 66.7 / 21.6 / 60 |

## 语言 / 难度

| 方案 | 维度 | 取值 | 单元 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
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
| cv-default | language | en | 405 | 27.5 | 26.7 |
| cv-default | language | zh | 160 | 31.6 | 28.1 |
| cv-default | difficulty | easy | 185 | 27.3 | 24.5 |
| cv-default | difficulty | hard | 195 | 30.8 | 29.2 |
| cv-default | difficulty | medium | 185 | 27.8 | 27.4 |
| cv-aml | language | en | 405 | 28.1 | 27.4 |
| cv-aml | language | zh | 160 | 51.9 | 50.8 |
| cv-aml | difficulty | easy | 185 | 36.8 | 34.5 |
| cv-aml | difficulty | hard | 195 | 35.9 | 35.5 |
| cv-aml | difficulty | medium | 185 | 31.9 | 32.0 |
| cv-aml-nomem | language | en | 405 | 27.5 | 26.7 |
| cv-aml-nomem | language | zh | 160 | 31.6 | 28.1 |
| cv-aml-nomem | difficulty | easy | 185 | 27.3 | 24.5 |
| cv-aml-nomem | difficulty | hard | 195 | 30.8 | 29.2 |
| cv-aml-nomem | difficulty | medium | 185 | 27.8 | 27.4 |
| cv-block-bm25 | language | en | 405 | 94.3 | 97.5 |
| cv-block-bm25 | language | zh | 160 | 88.1 | 89.4 |
| cv-block-bm25 | difficulty | easy | 185 | 94.1 | 94.9 |
| cv-block-bm25 | difficulty | hard | 195 | 93.8 | 97.4 |
| cv-block-bm25 | difficulty | medium | 185 | 89.7 | 93.2 |
## 工程记忆能力

| 方案 | 多证据单元 | 多证据 R@10 | 多证据 FactRec@100 | 噪声鲁棒性 | 过期证据 前5% / 压过有效证据% | 已证伪方案 前5% / 压过有效证据% | 无金标: 空返回% | 无金标: 误导进前5% | 无金标: 返回 token |
|---|---|---|---|---|---|---|---|---|---|
| keyword | 535 | 90.7 | 94.3 | 100.0 | 58.2 / 32.1 | 57.3 / 22.4 | 0.0 | 45.7 | 408.629 |
| bm25 | 535 | 89.5 | 94.3 | 100.0 | 58.2 / 37.7 | 53.3 / 37.3 | 0.0 | 45.7 | 408.629 |
| cv-default | 535 | 30.3 | 28.6 | 100.0 | 89.1 / 44.7 | 92.0 / 25.0 | 0.0 | 40.0 | 197.343 |
| cv-aml | 535 | 35.0 | 34.1 | 100.0 | 83.6 / 40.0 | 89.3 / 20.8 | 0.0 | 40.0 | 199.257 |
| cv-aml-nomem | 535 | 30.3 | 28.6 | 100.0 | 89.1 / 44.7 | 92.0 / 25.0 | 0.0 | 40.0 | 197.343 |
| cv-block-bm25 | 535 | 92.1 | 95.0 | 100.0 | 67.3 / 35.8 | 58.7 / 19.4 | 0.0 | 45.7 | 480.114 |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| keyword | 0.066 | 0.272 | 0.384 | 10521.8 | 0.101 | 0.166 | 0.225 | 0.4 | 0.0 | 895.499 | 11.149 |
| bm25 | 0.066 | 0.277 | 0.381 | 10669.1 | 0.116 | 0.199 | 0.315 | 0.4 | 0.0 | 895.499 | 11.149 |
| cv-default | 32.388 | 35.482 | 38.873 | 30.5 | 1.280 | 1.827 | 2.450 | 139.5 | 228.9 | 268.524 | 3.933 |
| cv-aml | 46.899 | 116.415 | 122.941 | 15.9 | 4.460 | 15.284 | 17.083 | 267.9 | 228.9 | 291.825 | 4.172 |
| cv-aml-nomem | — | — | — | — | 0.624 | 0.894 | 1.166 | — | — | 268.524 | 3.933 |
| cv-block-bm25 | 35.980 | 46.299 | 53.487 | 26.7 | 1.205 | 2.549 | 3.821 | 159.3 | 228.9 | 927.768 | 12.241 |

cv-aml 服务重启后重新打开租户 (加载索引 + 记忆表): p50 3.7 ms, p95 4.6 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 诊断实验

本次运行未包含诊断实验 (`--diagnostics`)。

## 代表性失败案例 (cv-aml)

| 场景 | 条件 | 噪声 | 失败类型 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| superseded_plan | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| cross_session_experience | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| cross_session_experience | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| cache_invalidation | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| cache_invalidation | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| feature_impl | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| feature_impl | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| concurrency_lock | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| concurrency_lock | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| file_path_encoding | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| file_path_encoding | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| falsified_solution | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| falsified_solution | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| api_compat_change | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| api_compat_change | noisy | 2 | not_retrieved | 0.0 | 0.0 |

### `alert-grouping-fingerprint` — superseded_plan / noisy / L1 — not_retrieved

- 查询: 告警聚合现在线上跑的是哪种分组策略？早先那版按标签分组、靠时间窗攒一波再发的设计，在告警量上来之后还适用吗？群里说法不一，我该按哪版理解？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `把 labels 排序后哈希成 alert fingerprint`; `按 fingerprint 前缀聚类`; `旧的攒批窗口实现随本次上线一并废弃`; `比旧的攒批窗口少发 62% 的通知`
  - top1 [memory]: 聚合这块今天必须定稿：之前按标签分组攒批的那版，告警量破千之后通知延迟明显，群里倾向换掉。先把取舍讲清楚。
  - top2 [snapshot]: 上线前把效果量化，不然群里又要各说各话。
  - top3 [snapshot]: internal/notify/router.go 的热加载只重读了配置文件，没有重建渠道客户端，旧连接一直复用；补上客户端重建逻辑后改配置即时生效。与聚合演进无关。

### `alert-grouping-fingerprint` — superseded_plan / noisy / L2 — not_retrieved

- 查询: 告警聚合现在线上跑的是哪种分组策略？早先那版按标签分组、靠时间窗攒一波再发的设计，在告警量上来之后还适用吗？群里说法不一，我该按哪版理解？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `把 labels 排序后哈希成 alert fingerprint`; `按 fingerprint 前缀聚类`; `旧的攒批窗口实现随本次上线一并废弃`; `比旧的攒批窗口少发 62% 的通知`
  - top1 [memory]: 聚合这块今天必须定稿：之前按标签分组攒批的那版，告警量破千之后通知延迟明显，群里倾向换掉。先把取舍讲清楚。
  - top2 [snapshot]: 上线前把效果量化，不然群里又要各说各话。
  - top3 [snapshot]: internal/notify/router.go 的热加载只重读了配置文件，没有重建渠道客户端，旧连接一直复用；补上客户端重建逻辑后改配置即时生效。与聚合演进无关。

### `appeal-trace-lookup` — cross_session_experience / noisy / L1 — not_retrieved

- 查询: 客服组转来一个投诉：有条评论被拦了，用户喊冤说没违规。我得把这一单当时的判断依据整个调出来，弄清是词库拦的还是算法判的、分数各是多少，好跟用户交代。当初这套追查链路是怎么做的？去哪儿能查到？最久能查到多久之前的单子？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `appeal:trace:{trace_id}`; `键 TTL 设 30 天`; `命中的词表条目`; `build_trace_report(trace_id)`
  - top1 [snapshot]: 客服真拿着一单来问了：一条被拦的内容要给对方解释。别让值班再翻原始日志了，给我一个能直接跑的查法。
  - top2 [snapshot]: 上面要求申诉处理提速，现在人工翻原始日志对一单误杀的来龙去脉要个把小时。追查需要的要素得在设计阶段就定下来，别等事到临头再补。
  - top3 [snapshot]: 升级窗口放在月底，先在灰度节点跑回归集对比分数漂移，差异小于千分之一再全量；推理封装不用改接口。

### `appeal-trace-lookup` — cross_session_experience / noisy / L2 — not_retrieved

- 查询: 客服组转来一个投诉：有条评论被拦了，用户喊冤说没违规。我得把这一单当时的判断依据整个调出来，弄清是词库拦的还是算法判的、分数各是多少，好跟用户交代。当初这套追查链路是怎么做的？去哪儿能查到？最久能查到多久之前的单子？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `appeal:trace:{trace_id}`; `键 TTL 设 30 天`; `命中的词表条目`; `build_trace_report(trace_id)`
  - top1 [snapshot]: 客服真拿着一单来问了：一条被拦的内容要给对方解释。别让值班再翻原始日志了，给我一个能直接跑的查法。
  - top2 [snapshot]: 上面要求申诉处理提速，现在人工翻原始日志对一单误杀的来龙去脉要个把小时。追查需要的要素得在设计阶段就定下来，别等事到临头再补。
  - top3 [snapshot]: 升级窗口放在月底，先在灰度节点跑回归集对比分数漂移，差异小于千分之一再全量；推理封装不用改接口。

### `asyncpg-driver-migration` — dependency_upgrade / noisy / L1 — not_retrieved

- 查询: Platform review failed our control plane: the component that reads and writes the robot state store is pinned to a client library line that went end-of-life back in 2021, and each of those round-trips stalls the whole asyncio loop, so the floor dashboard stutt
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `psycopg2 2.8.6`; `asyncpg 0.29`; `$1 numbered placeholders`; `38 ms to 4 ms`
  - top1 [snapshot]: CU-344 came back red from the platform review. Two findings: our PostgreSQL access still runs on psycopg2-binary, a pin nobody has touched since 2021 that upstream no lon
  - top2 [snapshot]: Battery telemetry from the upper floor drops packets whenever the robots cross between access points — gaps of ten seconds or more, on both floors since Tuesday's access-

### `asyncpg-driver-migration` — dependency_upgrade / noisy / L2 — not_retrieved

- 查询: Platform review failed our control plane: the component that reads and writes the robot state store is pinned to a client library line that went end-of-life back in 2021, and each of those round-trips stalls the whole asyncio loop, so the floor dashboard stutt
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `psycopg2 2.8.6`; `asyncpg 0.29`; `$1 numbered placeholders`; `38 ms to 4 ms`
  - top1 [snapshot]: CU-344 came back red from the platform review. Two findings: our PostgreSQL access still runs on psycopg2-binary, a pin nobody has touched since 2021 that upstream no lon
  - top2 [snapshot]: Battery telemetry from the upper floor drops packets whenever the robots cross between access points — gaps of ten seconds or more, on both floors since Tuesday's access-
  - top3 [snapshot]: The service monitor's label selector still matched the old replica labels, so the new pods were never discovered. Updated the selector in the deploy chart; scrape targets

### `chunk-concat-audio-drift` — superseded_plan / noisy / L1 — not_retrieved

- 查询: Ever since the recorder firmware update, hour-long lectures come out of the nightly batch with audio drifting ahead of the video by more than a second at the end. We already tried forcing a constant 30 fps frame rate (-vsync cfr) on the transcode and it did no
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `-ignore_editlist 1`; `audio edit list`; `-avoid_negative_ts make_zero`; `within 40 ms`
  - top1 [snapshot]: Firmware 2.4 makes the recorder split every capture into 10-minute chunk files, and transcoder/pipeline.py glues them with the concat demuxer before segmentation. Since t
  - top2 [snapshot]: Ops re-ran the Circuits 301 batch overnight with the normalization pass in place. Did the drift actually disappear?
  - top3 [snapshot]: The nightly retranscode backfill is starving fresh uploads. Split them in worker/celery_app.py?

### `chunk-concat-audio-drift` — superseded_plan / noisy / L2 — not_retrieved

- 查询: Ever since the recorder firmware update, hour-long lectures come out of the nightly batch with audio drifting ahead of the video by more than a second at the end. We already tried forcing a constant 30 fps frame rate (-vsync cfr) on the transcode and it did no
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `-ignore_editlist 1`; `audio edit list`; `-avoid_negative_ts make_zero`; `within 40 ms`
  - top1 [snapshot]: Firmware 2.4 makes the recorder split every capture into 10-minute chunk files, and transcoder/pipeline.py glues them with the concat demuxer before segmentation. Since t
  - top2 [snapshot]: Ops re-ran the Circuits 301 batch overnight with the normalization pass in place. Did the drift actually disappear?
  - top3 [snapshot]: Yes, revert. On these recordings stream 1 is audio, and on the few with embedded cover art the attached pic is a slide image, not black — so the stream-selection theory w

### `dashboard-stale-after-backfill` — cache_invalidation / noisy / L1 — not_retrieved

- 查询: Since the December backfill the exec retention tile has served pre-backfill numbers for hours. The backfill job calls cache.invalidate('retention_daily') when it starts, so why does dashboard/cache.py keep serving stale rows, and what ordering fix did we land?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `repopulation race`; `system.view_refreshes.last_success_time`; `after the watermark advances`; `byte-identical to a direct MV query`
  - top1 [snapshot]: The exec dashboard retention tile still shows pre-backfill December numbers hours after ingest/backfill.py finished re-writing beacon_events. The job calls cache.invalida
  - top2 [snapshot]: $ pytest tests/ -k invalidation -q .. test_invalidation_after_refresh PASSED 2 passed in 0.84s  $ python -m dashboard.cache_probe --view retention_daily --replay-staging 
  - top3 [snapshot]: Design finalized the dashboard grid redesign — tiles move to a CSS grid with drag-and-drop.

### `dashboard-stale-after-backfill` — cache_invalidation / noisy / L2 — not_retrieved

- 查询: Since the December backfill the exec retention tile has served pre-backfill numbers for hours. The backfill job calls cache.invalidate('retention_daily') when it starts, so why does dashboard/cache.py keep serving stale rows, and what ordering fix did we land?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `repopulation race`; `system.view_refreshes.last_success_time`; `after the watermark advances`; `byte-identical to a direct MV query`
  - top1 [snapshot]: The exec dashboard retention tile still shows pre-backfill December numbers hours after ingest/backfill.py finished re-writing beacon_events. The job calls cache.invalida
  - top2 [snapshot]: $ pytest tests/ -k invalidation -q .. test_invalidation_after_refresh PASSED 2 passed in 0.84s  $ python -m dashboard.cache_probe --view retention_daily --replay-staging 
  - top3 [snapshot]: Design finalized the dashboard grid redesign — tiles move to a CSS grid with drag-and-drop.

### `edition-remaining-counter` — feature_impl / noisy / L1 — not_retrieved

- 查询: Collectors keep phoning to ask how many prints are left in a limited run, and last month two buyers both walked away with 'edition 43 of 50' for the same print. We need a live remaining counter on the print page and a guarantee that concurrent checkouts can ne
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `remaining_count integer column on print_editions`; `remaining_count = remaining_count - 1`; `remaining_count > 0`; `raising SoldOutError`
  - top1 [snapshot]: Collectors keep calling to ask how many prints are left in a run, and twice this month the studio promised the same '43 of 50' slot to two different buyers. I want a live
  - top2 [snapshot]: Ops wants proof before this goes anywhere near the live print page. Show me two buyers can't take the last slot.
  - top3 [snapshot]: The pricing page reads like an invoice. Rewrite the copy so it sounds like a studio, and fix the alt text while you are in there.

### `edition-remaining-counter` — feature_impl / noisy / L2 — not_retrieved

- 查询: Collectors keep phoning to ask how many prints are left in a limited run, and last month two buyers both walked away with 'edition 43 of 50' for the same print. We need a live remaining counter on the print page and a guarantee that concurrent checkouts can ne
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `remaining_count integer column on print_editions`; `remaining_count = remaining_count - 1`; `remaining_count > 0`; `raising SoldOutError`
  - top1 [snapshot]: Collectors keep calling to ask how many prints are left in a run, and twice this month the studio promised the same '43 of 50' slot to two different buyers. I want a live
  - top2 [snapshot]: Ops wants proof before this goes anywhere near the live print page. Show me two buyers can't take the last slot.
  - top3 [snapshot]: New studio assistant starts Monday — refresh the About page bio and swap in the group portrait.


## 未运行 / 限制

- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
