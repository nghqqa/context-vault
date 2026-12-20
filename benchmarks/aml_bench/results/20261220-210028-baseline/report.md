# AML 代理评测基线报告 — 2026-12-20T13:00:28Z

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `604f113041ac6d8565948ef958027d7a9f3c348e`; Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-corpus/1` seed=20261220, 分块 `official`, 指纹 `450eb511eccfe056…`; 32 仓库 / 160 任务 / 320 单元 (默认单元 320); 本次评估 320 单元, top_k=100; 有金标单元平均 1.926667 个证据组
- 峰值常驻内存: 85.8 MiB

## 检索方案

- **keyword** — A 简单关键词检索 (消息级)
- **bm25** — B 标准 BM25 (消息级)
- **cv-default** — C Context Vault 默认检索 (进程内, 无记忆融合)
- **cv-context-fullblock** — 诊断: C 的排序 + 返回整条消息
- **cv-block-bm25** — 诊断: Context Vault 自己的块级打分器对所有块排序, 按消息粒度返回整条消息
- **cv-aml** — D Context Vault AML Add/Search 完整路径 (HTTP)
- **cv-aml-dense** — NOT RUN: 未提供 Embedding 端点 (--embed-url / --embed-model)。本机无已授权、零费用的向量服务, 不以模拟结果冒充真实模型成绩。

## 方案对比 (主指标, 全部评估单元)

| 方案 | 有金标单元 | R@1 | R@5 | R@10 | R@20 | R@100 | MRR@10 | nDCG@10 | P@5 | FactRec@100 | MsgRec@100 | SessRec@100 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| keyword | 300 | 3.8 | 81.2 | 92.3 | 94.7 | 94.7 | 46.0 | 59.5 | 31.3 | 95.0 | 94.8 | 100.0 |
| bm25 | 300 | 1.5 | 74.7 | 91.3 | 94.7 | 94.7 | 40.4 | 55.0 | 28.5 | 95.0 | 94.8 | 100.0 |
| cv-default | 300 | 1.3 | 27.8 | 28.0 | 28.0 | 28.0 | 31.1 | 25.4 | 13.0 | 25.6 | 33.8 | 100.0 |
| cv-context-fullblock | 300 | 2.0 | 33.5 | 33.7 | 33.7 | 33.7 | 31.8 | 25.8 | 13.3 | 28.6 | 33.8 | 100.0 |
| cv-block-bm25 | 300 | 2.0 | 81.2 | 93.5 | 95.3 | 95.3 | 44.6 | 59.4 | 31.3 | 95.5 | 95.3 | 100.0 |
| cv-aml | 300 | 11.0 | 36.0 | 36.3 | 36.3 | 36.3 | 42.2 | 34.6 | 15.6 | 35.2 | 42.1 | 100.0 |
| cv-aml-nomem | 300 | 1.3 | 27.8 | 28.0 | 28.0 | 28.0 | 31.1 | 25.4 | 13.0 | 25.6 | 33.8 | 100.0 |

> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。

## Relevant vs Noisy

| 方案 | Rel R@1 | Rel R@10 | Rel R@100 | Rel FactRec@100 | Noisy R@1 | Noisy R@10 | Noisy R@100 | Noisy FactRec@100 | 鲁棒性比值* | 完全解决→跌落† |
|---|---|---|---|---|---|---|---|---|---|---|
| keyword | 3.7 | 94.3 | 94.7 | 95.0 | 4.0 | 90.3 | 94.7 | 95.0 | 100.0 | 7.3 |
| bm25 | 1.7 | 93.7 | 94.7 | 95.0 | 1.3 | 89.0 | 94.7 | 95.0 | 100.0 | 8.7 |
| cv-default | 1.3 | 27.7 | 27.7 | 25.3 | 1.3 | 28.3 | 28.3 | 25.9 | 100.0 | 0.0 |
| cv-context-fullblock | 2.0 | 33.3 | 33.3 | 28.3 | 2.0 | 34.0 | 34.0 | 28.9 | 100.0 | 0.0 |
| cv-block-bm25 | 2.0 | 94.7 | 95.3 | 95.5 | 2.0 | 92.3 | 95.3 | 95.5 | 100.0 | 4.0 |
| cv-aml | 11.0 | 36.0 | 36.0 | 34.9 | 11.0 | 36.7 | 36.7 | 35.5 | 100.0 | 0.0 |
| cv-aml-nomem | 1.3 | 27.7 | 27.7 | 25.3 | 1.3 | 28.3 | 28.3 | 25.9 | 100.0 | 0.0 |

* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, Noisy 下跌到 100% 以下的比例。

## 噪声强度曲线 (Noisy, 四档)

| 方案 | L1 低 (R@10 / FactRec@100) | L2 中低 | L3 中高 | L4 高 |
|---|---|---|---|---|
| keyword | 91.2 / 93.4 | 93.6 / 96.2 | 95.1 / 98.8 | 80.6 / 90.8 |
| bm25 | 91.2 / 93.4 | 91.0 / 96.2 | 95.1 / 98.8 | 77.8 / 90.8 |
| cv-default | 29.4 / 26.6 | 24.4 / 22.6 | 29.3 / 26.2 | 30.6 / 28.5 |
| cv-context-fullblock | 35.3 / 29.6 | 32.1 / 25.9 | 34.1 / 29.6 | 34.7 / 30.7 |
| cv-block-bm25 | 91.2 / 92.6 | 96.2 / 97.4 | 95.1 / 98.8 | 86.1 / 92.2 |
| cv-aml | 41.2 / 40.9 | 34.6 / 33.4 | 32.9 / 30.1 | 38.9 / 38.7 |
| cv-aml-nomem | 29.4 / 26.6 | 24.4 / 22.6 | 29.3 / 26.2 | 30.6 / 28.5 |

## 分场景 (cv-aml, 全部评估单元)

| 场景 | 单元 | R@10 | R@100 | FactRec@100 | 误导进前5 | 空返回 |
|---|---|---|---|---|---|---|
| api_compat_change | 20 | 35.0 | 35.0 | 27.3 | — | — |
| bug_fix | 20 | 40.0 | 40.0 | 42.0 | — | — |
| cache_invalidation | 20 | 40.0 | 40.0 | 39.2 | — | — |
| concurrency_lock | 20 | 25.0 | 25.0 | 23.5 | — | — |
| cross_session_experience | 20 | 30.0 | 30.0 | 34.5 | — | — |
| dependency_upgrade | 20 | 30.0 | 30.0 | 30.2 | — | — |
| falsified_solution | 20 | 30.0 | 30.0 | 33.5 | — | — |
| feature_impl | 20 | 25.0 | 25.0 | 22.5 | — | — |
| file_path_encoding | 20 | 50.0 | 50.0 | 48.3 | — | — |
| no_relevant_history | 无金标 | — | — | — | 15.0 | 0.0 |
| same_name_different_module | 20 | 45.0 | 45.0 | 37.3 | — | — |
| similar_error_different_root_cause | 20 | 50.0 | 50.0 | 45.0 | — | — |
| sqlite_migration | 20 | 12.5 | 12.5 | 16.3 | — | — |
| stack_trace_root_cause | 20 | 35.0 | 35.0 | 36.5 | — | — |
| superseded_plan | 20 | 27.5 | 27.5 | 23.8 | — | — |
| unit_test_regression | 20 | 70.0 | 70.0 | 67.5 | — | — |

## 按困难标签 (R@100 / MRR@10 / 有金标单元)

| 方案 | multi_session_evidence | multiple_candidates_one_verified | same_name_different_module | solution_in_later_message | stale_stronger_keyword_match | tool_log_buried | vocabulary_mismatch |
|---|---|---|---|---|---|---|---|
| keyword | 100.0 / 52.0 / 34 | 100.0 / 51.6 / 26 | 100.0 / 46.0 / 20 | 94.0 / 44.0 / 50 | 86.4 / 42.8 / 22 | 100.0 / 46.4 / 42 | 65.6 / 28.4 / 32 |
| bm25 | 100.0 / 44.0 / 34 | 100.0 / 43.3 / 26 | 100.0 / 46.2 / 20 | 94.0 / 38.2 / 50 | 86.4 / 32.7 / 22 | 100.0 / 41.8 / 42 | 65.6 / 22.3 / 32 |
| cv-default | 16.2 / 31.1 / 34 | 26.9 / 36.5 / 26 | 40.0 / 37.1 / 20 | 23.0 / 34.0 / 50 | 25.0 / 25.4 / 22 | 21.4 / 27.0 / 42 | 15.6 / 12.5 / 32 |
| cv-context-fullblock | 25.0 / 31.1 / 34 | 38.5 / 36.5 / 26 | 40.0 / 37.1 / 20 | 37.0 / 34.0 / 50 | 25.0 / 25.4 / 22 | 28.6 / 27.0 / 42 | 15.6 / 12.5 / 32 |
| cv-block-bm25 | 100.0 / 52.5 / 34 | 100.0 / 42.1 / 26 | 100.0 / 44.2 / 20 | 96.0 / 47.3 / 50 | 86.4 / 39.8 / 22 | 100.0 / 46.0 / 42 | 65.6 / 24.3 / 32 |
| cv-aml | 25.0 / 42.7 / 34 | 34.6 / 51.2 / 26 | 45.0 / 41.7 / 20 | 29.0 / 39.9 / 50 | 29.5 / 34.5 / 22 | 28.6 / 41.5 / 42 | 18.8 / 14.5 / 32 |
| cv-aml-nomem | 16.2 / 31.1 / 34 | 26.9 / 36.5 / 26 | 40.0 / 37.1 / 20 | 23.0 / 34.0 / 50 | 25.0 / 25.4 / 22 | 21.4 / 27.0 / 42 | 15.6 / 12.5 / 32 |

## 语言 / 难度

| 方案 | 维度 | 取值 | 单元 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| keyword | language | en | 200 | 92.5 | 95.5 |
| keyword | language | zh | 100 | 92.0 | 93.9 |
| keyword | difficulty | easy | 100 | 91.0 | 93.2 |
| keyword | difficulty | hard | 100 | 94.5 | 98.5 |
| keyword | difficulty | medium | 100 | 91.5 | 93.2 |
| bm25 | language | en | 200 | 91.8 | 95.5 |
| bm25 | language | zh | 100 | 90.5 | 93.9 |
| bm25 | difficulty | easy | 100 | 91.0 | 93.2 |
| bm25 | difficulty | hard | 100 | 92.5 | 98.5 |
| bm25 | difficulty | medium | 100 | 90.5 | 93.2 |
| cv-default | language | en | 200 | 26.5 | 25.4 |
| cv-default | language | zh | 100 | 31.0 | 26.1 |
| cv-default | difficulty | easy | 100 | 28.0 | 24.1 |
| cv-default | difficulty | hard | 100 | 30.0 | 28.0 |
| cv-default | difficulty | medium | 100 | 26.0 | 24.7 |
| cv-context-fullblock | language | en | 200 | 35.0 | 29.9 |
| cv-context-fullblock | language | zh | 100 | 31.0 | 26.1 |
| cv-context-fullblock | difficulty | easy | 100 | 31.0 | 25.9 |
| cv-context-fullblock | difficulty | hard | 100 | 38.0 | 32.2 |
| cv-context-fullblock | difficulty | medium | 100 | 32.0 | 27.8 |
| cv-block-bm25 | language | en | 200 | 94.8 | 97.0 |
| cv-block-bm25 | language | zh | 100 | 91.0 | 92.4 |
| cv-block-bm25 | difficulty | easy | 100 | 93.0 | 94.2 |
| cv-block-bm25 | difficulty | hard | 100 | 94.5 | 98.0 |
| cv-block-bm25 | difficulty | medium | 100 | 93.0 | 94.2 |
| cv-aml | language | en | 200 | 27.0 | 26.0 |
| cv-aml | language | zh | 100 | 55.0 | 53.5 |
| cv-aml | difficulty | easy | 100 | 37.0 | 33.5 |
| cv-aml | difficulty | hard | 100 | 38.0 | 37.4 |
| cv-aml | difficulty | medium | 100 | 34.0 | 34.6 |
| cv-aml-nomem | language | en | 200 | 26.5 | 25.4 |
| cv-aml-nomem | language | zh | 100 | 31.0 | 26.1 |
| cv-aml-nomem | difficulty | easy | 100 | 28.0 | 24.1 |
| cv-aml-nomem | difficulty | hard | 100 | 30.0 | 28.0 |
| cv-aml-nomem | difficulty | medium | 100 | 26.0 | 24.7 |
## 工程记忆能力

| 方案 | 多证据单元 | 多证据 R@10 | 多证据 FactRec@100 | 噪声鲁棒性 | 过期证据 前5% / 压过有效证据% | 已证伪方案 前5% / 压过有效证据% | 无金标: 空返回% | 无金标: 误导进前5% | 无金标: 返回 token |
|---|---|---|---|---|---|---|---|---|---|
| keyword | 278 | 91.7 | 94.6 | 100.0 | 44.4 / 12.5 | 65.2 / 19.0 | 0.0 | 20.0 | 348.250 |
| bm25 | 278 | 90.6 | 94.6 | 100.0 | 44.4 / 25.0 | 65.2 / 42.9 | 0.0 | 20.0 | 348.250 |
| cv-default | 278 | 29.5 | 26.9 | 100.0 | 88.9 / 33.3 | 100.0 / 28.6 | 0.0 | 15.0 | 162.700 |
| cv-context-fullblock | 278 | 35.6 | 30.2 | 100.0 | 88.9 / 33.3 | 100.0 / 26.7 | 0.0 | 15.0 | 164.100 |
| cv-block-bm25 | 278 | 93.0 | 95.1 | 100.0 | 55.6 / 18.8 | 60.9 / 18.2 | 0.0 | 20.0 | 398.150 |
| cv-aml | 278 | 34.9 | 33.6 | 100.0 | 83.3 / 30.8 | 95.7 / 26.7 | 0.0 | 15.0 | 162.700 |
| cv-aml-nomem | 278 | 29.5 | 26.9 | 100.0 | 88.9 / 33.3 | 100.0 / 28.6 | 0.0 | 15.0 | 162.700 |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| keyword | 0.071 | 0.307 | 0.398 | 9316.7 | 0.093 | 0.148 | 0.221 | 0.4 | 0.0 | 838.283 | 9.903 |
| bm25 | 0.070 | 0.292 | 0.380 | 9815.5 | 0.104 | 0.164 | 0.210 | 0.3 | 0.0 | 838.283 | 9.903 |
| cv-default | 34.592 | 41.018 | 44.736 | 27.9 | 1.371 | 2.418 | 3.445 | 121.9 | 224.9 | 230.870 | 3.220 |
| cv-context-fullblock | 32.716 | 37.938 | 42.715 | 29.9 | 0.978 | 1.711 | 2.092 | 113.9 | 224.9 | 248.313 | 3.220 |
| cv-block-bm25 | 33.008 | 38.122 | 44.174 | 29.4 | 0.915 | 1.784 | 2.407 | 115.8 | 224.9 | 851.320 | 10.733 |
| cv-aml | 47.743 | 120.589 | 129.258 | 14.7 | 4.265 | 15.176 | 16.853 | 231.8 | 224.9 | 258.280 | 3.460 |
| cv-aml-nomem | — | — | — | — | 0.580 | 0.853 | 1.173 | — | — | 230.870 | 3.220 |

cv-aml 服务重启后重新打开租户 (加载索引 + 记忆表): p50 3.5 ms, p95 4.6 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 诊断实验

### Q1 context_results 每条演进链只返回一条约 400 字符摘录, 是否损失关键工程证据?

方法: 不依赖任何一次检索运行: 逐条金标关键事实检查它能否通过引擎的三道结构性闸门 —— G1 索引头部 (tool 前 500 字符 / 叙述前 180 词)、G2 摘录窗口 (按首个查询词定位取 400 字符, 否则取开头)、G3 每个 Add 请求只出一条摘录。

```json
{
 "gold_facts": 1454,
 "facts_outside_excerpt_window": 280,
 "facts_outside_excerpt_window_rate": 0.1926,
 "facts_beyond_indexed_head": 32,
 "facts_beyond_indexed_head_rate": 0.022,
 "facts_lost_to_tool_truncation": 0,
 "add_requests_with_gold": 570,
 "add_requests_with_multiple_gold_messages": 16,
 "per_scenario": {
  "api_compat_change": {
   "facts": 100,
   "outside_window": 28
  },
  "bug_fix": {
   "facts": 88,
   "outside_window": 18
  },
  "cache_invalidation": {
   "facts": 94,
   "outside_window": 26
  },
  "concurrency_lock": {
   "facts": 90,
   "outside_window": 28
  },
  "cross_session_experience": {
   "facts": 98,
   "outside_window": 10
  },
  "dependency_upgrade": {
   "facts": 106,
   "outside_window": 18
  },
  "falsified_solution": {
   "facts": 98,
   "outside_window": 18
  },
  "feature_impl": {
   "facts": 102,
   "outside_window": 22
  },
  "file_path_encoding": {
   "facts": 84,
   "outside_window": 18
  },
  "no_relevant_history": {
   "facts": 0,
   "outside_window": 0
  },
  "same_name_different_module": {
   "facts": 100,
   "outside_window": 10
  },
  "similar_error_different_root_cause": {
   "facts": 96,
   "outside_window": 12
  },
  "sqlite_migration": {
   "facts": 110,
   "outside_window": 30
  },
  "stack_trace_root_cause": {
   "facts": 98,
   "outside_window": 30
  },
  "superseded_plan": {
   "facts": 102,
   "outside_window": 4
  },
  "unit_test_regression": {
   "facts": 88,
   "outside_window": 8
  }
 }
}
```

### Q1 (运行时对照) 命中了金标消息的单元里, 有多少没带回任何关键事实?

方法: 同一批单元上对比 L2 / L3 指标; cv-context-fullblock 与 cv-default 排序相同但返回整条消息, 二者之差即'内容窗口'单独造成的损失。

```json
{
 "findings": {
  "bm25": {
   "units": 300,
   "message_hit_units": 292,
   "message_hit_but_zero_fact_units": 0,
   "message_hit_but_zero_fact_rate": 0.0,
   "mean_message_recall@100": 0.947778,
   "mean_fact_recall@100": 0.949667,
   "mean_recall@100": 0.946667,
   "mean_items_returned": 9.903333
  },
  "cv-aml": {
   "units": 300,
   "message_hit_units": 216,
   "message_hit_but_zero_fact_units": 4,
   "message_hit_but_zero_fact_rate": 0.0185,
   "mean_message_recall@100": 0.421111,
   "mean_fact_recall@100": 0.351683,
   "mean_recall@100": 0.363333,
   "mean_items_returned": 3.46
  },
  "cv-aml-nomem": {
   "units": 300,
   "message_hit_units": 194,
   "message_hit_but_zero_fact_units": 4,
   "message_hit_but_zero_fact_rate": 0.0206,
   "mean_message_recall@100": 0.337778,
   "mean_fact_recall@100": 0.256238,
   "mean_recall@100": 0.28,
   "mean_items_returned": 3.22
  },
  "cv-block-bm25": {
   "units": 300,
   "message_hit_units": 290,
   "message_hit_but_zero_fact_units": 0,
   "message_hit_but_zero_fact_rate": 0.0,
   "mean_message_recall@100": 0.953333,
   "mean_fact_recall@100": 0.954667,
   "mean_recall@100": 0.953333,
   "mean_items_returned": 10.733333
  },
  "cv-context-fullblock": {
   "units": 300,
   "message_hit_units": 194,
   "message_hit_but_zero_fact_units": 2,
   "message_hit_but_zero_fact_rate": 0.0103,
   "mean_message_recall@100": 0.337778,
   "mean_fact_recall@100": 0.286302,
   "mean_recall@100": 0.336667,
   "mean_items_returned": 3.22
  },
  "cv-default": {
   "units": 300,
   "message_hit_units": 194,
   "message_hit_but_zero_fact_units": 4,
   "message_hit_but_zero_fact_rate": 0.0206,
   "mean_message_recall@100": 0.337778,
   "mean_fact_recall@100": 0.256238,
   "mean_recall@100": 0.28,
   "mean_items_returned": 3.22
  },
  "keyword": {
   "units": 300,
   "message_hit_units": 292,
   "message_hit_but_zero_fact_units": 0,
   "message_hit_but_zero_fact_rate": 0.0,
   "mean_message_recall@100": 0.947778,
   "mean_fact_recall@100": 0.949667,
   "mean_recall@100": 0.946667,
   "mean_items_returned": 9.903333
  }
 }
}
```

### Q2 cv_semantic 主要对首条用户消息与目录做向量表示, 是否遗漏后续解决方案?

方法: 构造两个快照: 首条用户消息与 cwd 相同, 后续 assistant 给出完全不同的根因与修复; 比较 _snapshot_repr。

```json
{
 "repr_identical": true,
 "repr": "/aml/aml\nThe nightly export job fails intermittently with a timeout.",
 "finding": "两个修复方案完全不同的快照得到逐字节相同的向量表示 → 稠密路径无法区分它们, 后续解决方案对向量不可见"
}
```

### Q3 混合检索是否只对 BM25 候选重排而无独立向量召回; Q4 适配器最终按原始分数重排是否抵消 RRF?

方法: 把 DenseProvider 换成理想 Embedding (查询向量恒等于金标快照的向量), 对每个有金标的单元观察: (a) BM25 零命中的单元最终是否返回结果; (b) 最终顺序 / hybrid 顺序 / BM25 原始顺序 两两的 Kendall tau。

```json
{
 "units_with_gold": 300,
 "bm25_zero_hit_units": 0,
 "bm25_zero_hit_rate": 0.0,
 "dense_rescued_zero_hit_units": 0,
 "zero_hit_examples": [],
 "units_with_comparable_order": 296,
 "mean_tau_final_vs_bm25_raw": 1.0,
 "mean_tau_hybrid_vs_bm25_raw": 0.8448
}
```

### Q5 记忆与快照分别归一化后合并, 是否导致低价值记忆占据高排名?

方法: 同一批租户 Vault 上对比 include_memories=True / False 的逐单元配对结果, 并统计 top-5 中记忆条目占比。

```json
{
 "pairs": 300,
 "recall10_memory_wins": 40,
 "recall10_memory_losses": 0,
 "recall10_ties": 260,
 "mean_memory_share_top5": 0.088722,
 "metrics": {
  "recall@1": {
   "with_memory": 0.11,
   "without_memory": 0.013333,
   "delta": 0.096667
  },
  "recall@5": {
   "with_memory": 0.36,
   "without_memory": 0.278333,
   "delta": 0.081667
  },
  "recall@10": {
   "with_memory": 0.363333,
   "without_memory": 0.28,
   "delta": 0.083333
  },
  "recall@100": {
   "with_memory": 0.363333,
   "without_memory": 0.28,
   "delta": 0.083333
  },
  "fact_recall@100": {
   "with_memory": 0.351683,
   "without_memory": 0.256238,
   "delta": 0.095445
  },
  "mrr@10": {
   "with_memory": 0.422365,
   "without_memory": 0.310944,
   "delta": 0.111421
  },
  "ndcg@10": {
   "with_memory": 0.345807,
   "without_memory": 0.253593,
   "delta": 0.092214
  }
 }
}
```

### Q6 历史演进链合并、时间衰减和去重策略在工程场景中是否产生负面影响?

方法: 把前 80 个任务 (每任务一个单元) 的 Add 请求写入同一租户 (含记忆提取), 统计: 带 parent 的快照数 (链折叠的触发条件)、被全局块去重排除的块数、时间衰减因子在'入库时刻 created_at'与'消息来源时间 ts'两种口径下的取值范围。

```json
{
 "snapshots": 163,
 "snapshots_with_parent": 0,
 "chain_folding_triggered": false,
 "blocks_written": 798,
 "blocks_indexed": 798,
 "blocks_dropped_by_global_dedup": 0,
 "decay_factor_range_ingest_time": [
  1.0,
  1.0
 ],
 "decay_factor_range_source_time": [
  0.650889,
  0.993389
 ],
 "source_time_span_days": 773.4
}
```

### Q7 Add 时索引更新与记忆提取是否存在明显扩展性问题?

方法: 同一租户持续写入 (内容取自评测语料, 每条消息加批次前缀), 在若干规模点测量最近 40 次 Add 的 p50 / p95、重新打开租户 (加载索引) 耗时与 Vault 磁盘占用。

```json
{
 "snapshots_growth_ratio": 10.0,
 "add_p50_growth_ratio": 4.11
}
```
- 100 快照: Add p50 56.07 ms / p95 63.93 ms, 重载索引 10.31 ms, 磁盘 0.78 MiB
- 300 快照: Add p50 83.98 ms / p95 96.1 ms, 重载索引 23.79 ms, 磁盘 1.86 MiB
- 600 快照: Add p50 126.68 ms / p95 134.32 ms, 重载索引 44.44 ms, 磁盘 3.49 MiB
- 1000 快照: Add p50 230.22 ms / p95 354.78 ms, 重载索引 72.66 ms, 磁盘 5.58 MiB

### 冷回退 (ColdRanker, 无索引文件) 与热索引 (VaultIndex) 在 AML 数据上结果是否一致?

方法: 每个单元写入后, 比较 idx.context() 与 ColdRanker(...).context() 返回的 (sid, block) 序列 (前 20 条)。

```json
{
 "units_checked": 120,
 "units_identical": 120,
 "parity_rate": 1.0,
 "mismatch_examples": []
}
```


## 代表性失败案例 (cv-aml)

| 场景 | 条件 | 噪声 | 失败类型 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| superseded_plan | noisy | 4 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| cross_session_experience | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| cross_session_experience | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| concurrency_lock | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| concurrency_lock | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| sqlite_migration | noisy | 4 | not_retrieved | 0.0 | 0.0 |
| sqlite_migration | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| feature_impl | noisy | 4 | not_retrieved | 0.0 | 0.0 |
| feature_impl | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | noisy | 1 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| cross_session_experience | noisy | 3 | not_retrieved | 0.0 | 0.0 |
| cross_session_experience | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| cache_invalidation | noisy | 2 | not_retrieved | 0.0 | 0.0 |
| cache_invalidation | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| superseded_plan | noisy | 4 | not_retrieved | 0.0 | 0.0 |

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

### `audit-recorder-torn-lines` — concurrency_lock / noisy / L2 — not_retrieved

- 查询: On the prod fleet, bastiond's audit JSONL occasionally contains torn lines - two events fused into one line, or a line cut mid-object. It only shows up when several leases renew in the same instant, and go test -race ./internal/audit/ reports a DATA RACE aroun
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `one shared json encoder with no lock`; `guard the append path with a sync.Mutex`; `preserves write order`; `64 concurrent writers`
  - top1 [snapshot]: Two incidents this week where the compliance ingest choked on bastiond's audit file: line 88241 held two events fused together, and line 90107 stopped mid-object. Both po
  - top2 [snapshot]: Ops wants bastiond to pick up a rotated client CA bundle without a restart - today every cert bump means a rolling redeploy of the fleet.
  - top3 [snapshot]: Reads of the same prod/db path repeat hundreds of times a second and each one round-trips to Vault. Can we cache briefly?

### `audit-recorder-torn-lines` — concurrency_lock / relevant / L0 — not_retrieved

- 查询: On the prod fleet, bastiond's audit JSONL occasionally contains torn lines - two events fused into one line, or a line cut mid-object. It only shows up when several leases renew in the same instant, and go test -race ./internal/audit/ reports a DATA RACE aroun
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `one shared json encoder with no lock`; `guard the append path with a sync.Mutex`; `preserves write order`; `64 concurrent writers`
  - top1 [snapshot]: Two incidents this week where the compliance ingest choked on bastiond's audit file: line 88241 held two events fused together, and line 90107 stopped mid-object. Both po
  - top2 [snapshot]: $ go test -race ./internal/audit/ -count=1 ok      internal/audit  2.87s $ go test ./internal/audit/ -run TestRecorderStress -count=1 -v === RUN   TestRecorderStress     

### `audit-typed-columns-online-backfill` — sqlite_migration / noisy / L4 — not_retrieved

- 查询: Compliance needs audit lookups filtered by principal and action; today those queries run json_extract over audit_events.payload and scan the whole table - 40+ seconds on the prod database with ~38M rows. We need typed columns plus an index, but bastiond must s
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `batches of 10,000 rows per transaction`; `audit_backfill_progress`; `after the final batch commits`; `user_version to 9`
  - top1 [memory]: Dead end: the module graph forces grpc v1.61 or newer through the vault client and genproto regardless of what we pin, so the replace directive is reverted. The migration
  - top2 [snapshot]: The quarterly access review query took 52 minutes last night - it is three json_extract full scans over audit_events on a ~38M row database. Compliance wants principal, a
  - top3 [snapshot]: Different query shape, different fix: that export filtered on occurred_at with no index, so a plain index dropped it from 20 minutes to 6 seconds - no schema change, no b

### `audit-typed-columns-online-backfill` — sqlite_migration / relevant / L0 — not_retrieved

- 查询: Compliance needs audit lookups filtered by principal and action; today those queries run json_extract over audit_events.payload and scan the whole table - 40+ seconds on the prod database with ~38M rows. We need typed columns plus an index, but bastiond must s
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `batches of 10,000 rows per transaction`; `audit_backfill_progress`; `after the final batch commits`; `user_version to 9`
  - top1 [snapshot]: The quarterly access review query took 52 minutes last night - it is three json_extract full scans over audit_events on a ~38M row database. Compliance wants principal, a
  - top2 [snapshot]: $ go test ./internal/db/ -run TestBackfillResume -count=1 -v === RUN   TestBackfillResume     migrate_test.go:88: seeded 250,000 audit rows (typed columns null)     migra

### `backfill-watermark-rename-plan` — superseded_plan / relevant / L0 — not_retrieved

- 查询: For the January fraud backfill do we still replay whole partitions and overwrite the online keys with the 24-hour TTL fallback, or did that plan change after the incident? Also — when a rerun dies halfway through a partition, what happens on resume?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `staging key per rerun`; `atomic RENAME swaps`; `per-partition watermark`; `rows at or below the watermark are skipped`
  - top1 [snapshot]: The January fraud backfill melted the online keys again — three hours of replaying overwrote live values while scoring was reading them. Platform wants the old full-parti
  - top2 [snapshot]: Ops killed a rerun halfway through the dt=2026-01-08 partition on purpose during today's drill — walk me through what happened on resume, step by step.

### `chargeback-ratio-feature` — feature_impl / noisy / L4 — not_retrieved

- 查询: 风控运营提了个新要求: 判定一家店铺时, 要看它最近 7 天被买家发起拒付的订单占比, 占比过高就直接拒绝。这个数现在系统里没有吧? 要新接的话应该从哪儿接入, 写规则条件的时候又怎么引用这个占比?
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `新增一个只读特征 `chargeback_ratio_7d``; `internal/feature/provider.go`; `每小时由离线回填任务写入`; `先补 14 天历史`
  - top1 [snapshot]: 运营想按拒付率拦高风险店铺: 最近 7 天被买家拒付的订单占比超过阈值就直接拒绝。现在库里没有这个数据吧? 从哪儿接进来比较顺?
  - top2 [snapshot]: 运营自己写规则老写错字段名, 编译报错看不懂, 能不能友好一点?
  - top3 [snapshot]: 之前是不是讨论过把拒付数据直接写死到规则参数里? 后来怎么不了了之了?


## 未运行 / 限制

- cv-aml-dense: NOT RUN: 未提供 Embedding 端点 (--embed-url / --embed-model)。本机无已授权、零费用的向量服务, 不以模拟结果冒充真实模型成绩。
- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
