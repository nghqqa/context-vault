# AML 代理评测报告 — 2026-12-21T05:56:00Z (套件: scale, 500 条历史会话)

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `79c363c13932f61b4c1e8efb8a5798241fb2b579`; Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-scale/1` seed=20261221, 分块 `official`,  — 仓库 / — 任务 / {'10': {'units': 8, 'sessions': 10, 'requests_per_unit_mean': 10.0, 'words_per_unit_mean': 2391.9, 'messages_per_unit_mean': 37.5, 'families': ['lexical_gap', 'same_error_different_module', 'long_failure_chain', 'diff_only', 'complementary_multi_evidence', 'three_session_conclusion', 'sibling_bugs_same_repo', 'fix_buried_in_tool_output']}, '50': {'units': 8, 'sessions': 50, 'requests_per_unit_mean': 50.0, 'words_per_unit_mean': 10715.5, 'messages_per_unit_mean': 184.4, 'families': ['lexical_gap', 'same_error_different_module', 'long_failure_chain', 'diff_only', 'complementary_multi_evidence', 'three_session_conclusion', 'sibling_bugs_same_repo', 'fix_buried_in_tool_output']}, '100': {'units': 8, 'sessions': 100, 'requests_per_unit_mean': 100.0, 'words_per_unit_mean': 21581.8, 'messages_per_unit_mean': 370.5, 'families': ['lexical_gap', 'same_error_different_module', 'long_failure_chain', 'diff_only', 'complementary_multi_evidence', 'three_session_conclusion', 'sibling_bugs_same_repo', 'fix_buried_in_tool_output']}, '500': {'units': 8, 'sessions': 500, 'requests_per_unit_mean': 500.0, 'words_per_unit_mean': 103833.1, 'messages_per_unit_mean': 1849.2, 'families': ['lexical_gap', 'same_error_different_module', 'long_failure_chain', 'diff_only', 'complementary_multi_evidence', 'three_session_conclusion', 'sibling_bugs_same_repo', 'fix_buried_in_tool_output']}} 单元 ; 本次评估 8 单元, top_k=100; 有金标单元平均 2.125 个证据组
- 峰值常驻内存: 166.1 MiB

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
| cv-aml-nomem | 8 | 0.0 | 16.7 | 16.7 | 16.7 | 16.7 | 12.5 | 12.6 | 10.0 | 16.7 | 12.5 | 16.7 | 100.0 |
| cv-aml | 8 | 0.0 | 14.6 | 22.9 | 22.9 | 22.9 | 25.0 | 21.4 | 10.0 | 29.2 | 12.5 | 27.1 | 100.0 |
| cv-ev-msg | 8 | 0.0 | 29.2 | 47.9 | 70.8 | 77.1 | 22.4 | 31.6 | 17.5 | 76.2 | 62.5 | 77.1 | 100.0 |
| cv-ev-budget | 8 | 60.4 | 93.8 | 93.8 | 93.8 | 93.8 | 85.4 | 71.4 | 30.0 | 93.8 | 87.5 | 93.8 | 100.0 |
| cv-ev-budget@2048 | 8 | 60.4 | 89.6 | 89.6 | 89.6 | 89.6 | 85.4 | 69.2 | 27.5 | 89.6 | 75.0 | 89.6 | 100.0 |
| cv-ev-final@2048 | 8 | 8.3 | 33.3 | 33.3 | 33.3 | 33.3 | 29.2 | 23.2 | 15.0 | 33.3 | 25.0 | 33.3 | 37.5 |
| keyword | 8 | 8.3 | 35.4 | 56.2 | 60.4 | 70.8 | 43.8 | 44.6 | 17.5 | 70.0 | 62.5 | 70.8 | 100.0 |
| bm25 | 8 | 8.3 | 35.4 | 47.9 | 70.8 | 70.8 | 38.9 | 39.5 | 20.0 | 70.0 | 62.5 | 70.8 | 100.0 |

### Token 效率 (全部评估单元; 聚合比值, 分母 = 有金标单元的返回 token 总量)

| 方案 | 返回 token/次 | 返回条数/次 | 带事实证据条数/次 | 合并条目数/次 | 有效证据/千 token | 送达事实/千 token | 无金标误返回率 |
|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 5514.375 | 100.000 | 0.500 | 1.250 | 0.091 | 0.181 | — |
| cv-aml | 5970.875 | 100.000 | 0.750 | 1.250 | 0.126 | 0.251 | — |
| cv-ev-msg | 6298.875 | 100.000 | 1.875 | 1.875 | 0.298 | 0.595 | — |
| cv-ev-budget | 28540.750 | 100.000 | 1.500 | 96.125 | 0.053 | 0.158 | — |
| cv-ev-budget@2048 | 1705.750 | 3.875 | 1.375 | 3.750 | 0.806 | 2.492 | — |
| cv-ev-final@2048 | 1707.250 | 4.875 | 0.750 | 4.625 | 0.439 | 1.098 | — |
| keyword | 8817.375 | 100.000 | 1.750 | 2.750 | 0.199 | 0.383 | — |
| bm25 | 6870.625 | 100.000 | 1.750 | 3.125 | 0.255 | 0.491 | — |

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
| bug_fix | 5 | 90.0 | 90.0 | 90.0 | — | — |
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
| cv-ev-msg | language | en | 8 | 47.9 | 76.2 |
| cv-ev-msg | difficulty | hard | 8 | 47.9 | 76.2 |
| cv-ev-budget | language | en | 8 | 93.8 | 93.8 |
| cv-ev-budget | difficulty | hard | 8 | 93.8 | 93.8 |
| cv-ev-budget@2048 | language | en | 8 | 89.6 | 89.6 |
| cv-ev-budget@2048 | difficulty | hard | 8 | 89.6 | 89.6 |
| cv-ev-final@2048 | language | en | 8 | 33.3 | 33.3 |
| cv-ev-final@2048 | difficulty | hard | 8 | 33.3 | 33.3 |
| keyword | language | en | 8 | 56.2 | 70.0 |
| keyword | difficulty | hard | 8 | 56.2 | 70.0 |
| bm25 | language | en | 8 | 47.9 | 70.0 |
| bm25 | difficulty | hard | 8 | 47.9 | 70.0 |
## 工程记忆能力

| 方案 | 多证据单元 | 多证据 R@10 | 多证据 FactRec@100 | 噪声鲁棒性 | 过期证据 前5% / 压过有效证据% | 已证伪方案 前5% / 压过有效证据% | 无金标: 空返回% | 无金标: 误导进前5% | 无金标: 返回 token |
|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | 6 | 22.2 | 22.2 | — | — / — | — / — | — | — | — |
| cv-aml | 6 | 30.6 | 38.9 | — | — / — | — / — | — | — | — |
| cv-ev-msg | 6 | 63.9 | 85.0 | — | — / — | — / — | — | — | — |
| cv-ev-budget | 6 | 91.7 | 91.7 | — | — / — | — / — | — | — | — |
| cv-ev-budget@2048 | 6 | 86.1 | 86.1 | — | — / — | — / — | — | — | — |
| cv-ev-final@2048 | 6 | 44.4 | 44.4 | — | — / — | — / — | — | — | — |
| keyword | 6 | 58.3 | 76.7 | — | — / — | — / — | — | — | — |
| bm25 | 6 | 63.9 | 76.7 | — | — / — | — / — | — | — | — |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-aml-nomem | — | — | — | — | 32.736 | 55.478 | 55.478 | — | — | 5514.375 | 100.000 |
| cv-aml | 26.782 | 36.069 | 44.293 | 35.4 | 42.366 | 66.226 | 66.226 | 14129.9 | 3846.5 | 5970.875 | 100.000 |
| cv-ev-msg | 25.661 | 34.972 | 42.006 | 36.6 | 20.670 | 28.981 | 28.981 | 13672.4 | 3848.0 | 6298.875 | 100.000 |
| cv-ev-budget | 25.663 | 35.154 | 42.827 | 36.4 | 41.504 | 61.656 | 61.656 | 13740.4 | 3849.0 | 28540.750 | 100.000 |
| cv-ev-budget@2048 | 26.073 | 35.461 | 42.596 | 36.3 | 7.355 | 13.810 | 13.810 | 13759.9 | 3852.0 | 1705.750 | 3.875 |
| cv-ev-final@2048 | 25.738 | 34.985 | 41.377 | 36.7 | 113.794 | 208.840 | 208.840 | 13637.6 | 3851.5 | 1707.250 | 4.875 |
| keyword | 0.088 | 0.454 | 0.726 | 6814.4 | 1.423 | 3.541 | 3.541 | 73.4 | 0.0 | 8817.375 | 100.000 |
| bm25 | 0.083 | 0.423 | 0.715 | 7186.7 | 1.834 | 2.760 | 2.760 | 69.6 | 0.0 | 6870.625 | 100.000 |

cv-aml 服务重启后重新打开租户 (加载索引 + 记忆表): p50 48.1 ms, p95 65.3 ms; 热 / 冷结果 ID 序列一致率 62.5%。

cv-ev-msg 服务重启后重新打开租户 (加载索引 + 记忆表): p50 59.6 ms, p95 86.3 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget 服务重启后重新打开租户 (加载索引 + 记忆表): p50 69.4 ms, p95 85.8 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-budget@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 52.6 ms, p95 81.8 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-final@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 50.7 ms, p95 78.9 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 诊断实验

本次运行未包含诊断实验 (`--diagnostics`)。

## 代表性失败案例 (cv-ev-budget)

| 场景 | 条件 | 噪声 | 失败类型 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| bug_fix | scale | 0 | partially_delivered | 50.0 | 50.0 |

### `duplicate-charge-follow-up` — bug_fix / scale / L0 — partially_delivered

- 查询: Finance flagged that a handful of fleet customers got billed twice for one trip through a plaza in early March. What ended up being done about it afterwards, and how do we know it actually holds?
- 指标: R@10 50.0, R@100 50.0, FactRec@100 50.0, MsgRec@100 50.0
- 未送达的关键事实: `replayed 1.2M crossings through the shadow ledger`; `from 214 to 0`; `reversing entry`
  - top1 [snapshot]: [user] Finance flagged that a handful of fleet customers got billed twice for one trip through a plaza in early March. Can you find where that comes from?  [assistant] Lo
  - top2 [snapshot]: [user] Finance says the monthly CSV and the invoice total differ by one cent for some customers. Is that the same doubling problem as before?  [assistant] No. The CSV pat
  - top3 [snapshot]: [user] Filling in the March retro: renders mostly z14+ died with context deadline exceeded out of SegmentInBox while db CPU sat at 100%. EXPLAIN said Seq Scan on segments


## 未运行 / 限制

- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
