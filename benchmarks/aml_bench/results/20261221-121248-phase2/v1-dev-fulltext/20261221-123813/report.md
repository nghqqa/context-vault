# AML 代理评测报告 — 2026-12-21T04:38:13Z (套件: v1)

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `69a5d33ffd0d6f470494a633a9b7694c4526afb0`; Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-corpus/1` seed=20261220, 分块 `official`, 指纹 `450eb511eccfe056…`;  32 仓库 / 160 任务 / 320 单元 (默认单元 320); 本次评估 240 单元, top_k=100; 有金标单元平均 1.946903 个证据组
- 峰值常驻内存: 100.2 MiB

## 检索方案

- **cv-ev-budget** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭)
- **cv-ev-full** — B4 + 全文索引档 (tool 回显与长消息全文进索引)
- **cv-ev-full@2048** — B4 + 全文索引档 (tool 回显与长消息全文进索引) [budget_tokens=2048]

## 方案对比 (主指标, 全部评估单元)

| 方案 | 有金标单元 | R@1 | R@5 | R@10 | R@20 | R@100 | MRR@10 | nDCG@10 | P@5 | FactRec@100 | 完整证据率 | MsgRec@100 | SessRec@100 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget | 226 | 37.6 | 98.2 | 98.7 | 98.7 | 98.7 | 85.0 | 88.0 | 38.2 | 98.8 | 97.3 | 99.1 | 100.0 |
| cv-ev-full | 226 | 37.6 | 98.2 | 98.7 | 98.7 | 98.7 | 85.0 | 88.1 | 38.2 | 98.8 | 97.3 | 99.1 | 100.0 |
| cv-ev-full@2048 | 226 | 37.6 | 98.2 | 98.7 | 98.7 | 98.7 | 85.0 | 88.1 | 38.2 | 98.8 | 97.3 | 99.1 | 100.0 |

### Token 效率 (全部评估单元; 聚合比值, 分母 = 有金标单元的返回 token 总量)

| 方案 | 返回 token/次 | 返回条数/次 | 带事实证据条数/次 | 合并条目数/次 | 有效证据/千 token | 送达事实/千 token | 无金标误返回率 |
|---|---|---|---|---|---|---|---|
| cv-ev-budget | 949.792 | 4.584 | 1.920 | 3.991 | 2.022 | 5.087 | 100.0 |
| cv-ev-full | 948.673 | 4.580 | 1.920 | 3.987 | 2.024 | 5.093 | 100.0 |
| cv-ev-full@2048 | 948.673 | 4.580 | 1.920 | 3.987 | 2.024 | 5.093 | 100.0 |

> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。

## Relevant vs Noisy

| 方案 | Rel R@1 | Rel R@10 | Rel R@100 | Rel FactRec@100 | Noisy R@1 | Noisy R@10 | Noisy R@100 | Noisy FactRec@100 | 鲁棒性比值* | 完全解决→跌落† |
|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget | 38.1 | 98.7 | 98.7 | 98.8 | 37.2 | 98.7 | 98.7 | 98.8 | 100.0 | 0.0 |
| cv-ev-full | 38.1 | 98.7 | 98.7 | 98.8 | 37.2 | 98.7 | 98.7 | 98.8 | 100.0 | 0.0 |
| cv-ev-full@2048 | 38.1 | 98.7 | 98.7 | 98.8 | 37.2 | 98.7 | 98.7 | 98.8 | 100.0 | 0.0 |

* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, Noisy 下跌到 100% 以下的比例。

## 噪声强度曲线 (Noisy, 四档)

| 方案 | L1 低 (R@10 / FactRec@100) | L2 中低 | L3 中高 | L4 高 |
|---|---|---|---|---|
| cv-ev-budget | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 97.8 |
| cv-ev-full | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 97.8 |
| cv-ev-full@2048 | 95.8 / 96.9 | 100.0 / 100.0 | 100.0 / 100.0 | 98.1 / 97.8 |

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
| similar_error_different_root_cause | 14 | 92.9 | 92.9 | 91.4 | — | — |
| sqlite_migration | 16 | 100.0 | 100.0 | 100.0 | — | — |
| stack_trace_root_cause | 16 | 100.0 | 100.0 | 100.0 | — | — |
| superseded_plan | 16 | 100.0 | 100.0 | 100.0 | — | — |
| unit_test_regression | 14 | 92.9 | 92.9 | 96.4 | — | — |

## 按困难标签 (R@100 / MRR@10 / 有金标单元)

| 方案 | multi_session_evidence | multiple_candidates_one_verified | same_name_different_module | solution_in_later_message | stale_stronger_keyword_match | tool_log_buried | vocabulary_mismatch |
|---|---|---|---|---|---|---|---|
| cv-ev-budget | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 96.9 / 67.7 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-full | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 96.9 / 67.7 / 32 | 91.7 / 95.8 / 24 |
| cv-ev-full@2048 | 100.0 / 88.3 / 20 | 100.0 / 71.2 / 22 | 100.0 / 92.9 / 14 | 100.0 / 77.1 / 40 | 100.0 / 79.6 / 18 | 96.9 / 67.7 / 32 | 91.7 / 95.8 / 24 |

## 语言 / 难度

| 方案 | 维度 | 取值 | 单元 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| cv-ev-budget | language | en | 162 | 99.4 | 99.4 |
| cv-ev-budget | language | zh | 64 | 96.9 | 97.3 |
| cv-ev-budget | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-budget | difficulty | hard | 78 | 97.4 | 97.8 |
| cv-ev-budget | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-full | language | en | 162 | 99.4 | 99.4 |
| cv-ev-full | language | zh | 64 | 96.9 | 97.3 |
| cv-ev-full | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-full | difficulty | hard | 78 | 97.4 | 97.8 |
| cv-ev-full | difficulty | medium | 74 | 98.6 | 98.6 |
| cv-ev-full@2048 | language | en | 162 | 99.4 | 99.4 |
| cv-ev-full@2048 | language | zh | 64 | 96.9 | 97.3 |
| cv-ev-full@2048 | difficulty | easy | 74 | 100.0 | 100.0 |
| cv-ev-full@2048 | difficulty | hard | 78 | 97.4 | 97.8 |
| cv-ev-full@2048 | difficulty | medium | 74 | 98.6 | 98.6 |
## 工程记忆能力

| 方案 | 多证据单元 | 多证据 R@10 | 多证据 FactRec@100 | 噪声鲁棒性 | 过期证据 前5% / 压过有效证据% | 已证伪方案 前5% / 压过有效证据% | 无金标: 空返回% | 无金标: 误导进前5% | 无金标: 返回 token |
|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget | 214 | 98.6 | 98.7 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-full | 214 | 98.6 | 98.7 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |
| cv-ev-full@2048 | 214 | 98.6 | 98.7 | 100.0 | 86.7 / 6.7 | 87.5 / 6.7 | 0.0 | 14.3 | 465.000 |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget | 30.937 | 127.617 | 136.047 | 16.8 | 4.525 | 6.900 | 7.986 | 203.5 | 241.6 | 949.792 | 4.584 |
| cv-ev-full | 32.086 | 134.588 | 152.167 | 16.1 | 4.613 | 7.445 | 8.347 | 211.8 | 242.0 | 948.673 | 4.580 |
| cv-ev-full@2048 | 34.400 | 148.473 | 159.884 | 15.5 | 5.006 | 7.758 | 8.646 | 219.7 | 242.0 | 948.673 | 4.580 |

cv-ev-budget 服务重启后重新打开租户 (加载索引 + 记忆表): p50 8.1 ms, p95 9.2 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-full 服务重启后重新打开租户 (加载索引 + 记忆表): p50 30.2 ms, p95 43.6 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-full@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 24.9 ms, p95 33.5 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 诊断实验

本次运行未包含诊断实验 (`--diagnostics`)。

## 代表性失败案例 (cv-ev-budget)

| 场景 | 条件 | 噪声 | 失败类型 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| dependency_upgrade | noisy | 1 | partially_delivered | 50.0 | 50.0 |
| dependency_upgrade | relevant | 0 | partially_delivered | 50.0 | 50.0 |
| unit_test_regression | noisy | 1 | partially_delivered | 50.0 | 75.0 |
| unit_test_regression | relevant | 0 | partially_delivered | 50.0 | 75.0 |
| similar_error_different_root_cause | noisy | 4 | partially_delivered | 50.0 | 40.0 |
| similar_error_different_root_cause | relevant | 0 | partially_delivered | 50.0 | 40.0 |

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
- 指标: R@10 50.0, R@100 50.0, FactRec@100 40.0, MsgRec@100 100.0
- 未送达的关键事实: `拒绝全部落在 search 线程池`; ``search_after` 游标翻页`; `并发从 8 降到 2`
  - top1 [snapshot]: [user] 压测开始 20 分钟后 search-api 大面积超时，运营侧报表也刷不出来，日志刷屏： ElasticsearchStatusException[Elasticsearch exception [type=es_rejected_execution_exception, reason=rejecting executio
  - top2 [snapshot]: [user] 昨晚类目重建任务一跑，sync-worker 全线报 es_rejected_execution_exception，bulk 大面积失败，跟这次压测报的是同一个异常吗？值班的都想直接套上次的方案，我先拦一下来对齐。  [tool] $ curl -s "es-data-02:9200/_cat/thread_pool/wr
  - top3 [snapshot]: [user] 改造和错峰都上了，重跑一轮大促压测，流量模型跟上次一样。值班要一句能进发布说明的结论，别再靠人肉盯日志发现问题。  [assistant] 复测结论：导出改 `search_after` 游标并错峰后重跑大促压测，search 池 rejected 增长归零，search-api P99 从 2.4s 回到 320ms，全程

### `search-rejection-export-deep-paging` — similar_error_different_root_cause / relevant / L0 — partially_delivered

- 查询: 大促压测开始二十分钟后，search-api 大量超时，日志里又是 es_rejected_execution_exception，rejecting execution of searching。上半年集群也报过一回同样的异常，当时把批量调小、队列调大就压下去了，这次照方抓药完全没用，队列调大之后超时反而更多。帮我看看这次的拒绝到底发生在哪一侧、卡在什么环节，别再套老结论。
- 指标: R@10 50.0, R@100 50.0, FactRec@100 40.0, MsgRec@100 100.0
- 未送达的关键事实: `拒绝全部落在 search 线程池`; ``search_after` 游标翻页`; `并发从 8 降到 2`
  - top1 [snapshot]: [user] 压测开始 20 分钟后 search-api 大面积超时，运营侧报表也刷不出来，日志刷屏： ElasticsearchStatusException[Elasticsearch exception [type=es_rejected_execution_exception, reason=rejecting executio
  - top2 [snapshot]: [user] 改造和错峰都上了，重跑一轮大促压测，流量模型跟上次一样。值班要一句能进发布说明的结论，别再靠人肉盯日志发现问题。  [assistant] 复测结论：导出改 `search_after` 游标并错峰后重跑大促压测，search 池 rejected 增长归零，search-api P99 从 2.4s 回到 320ms，全程
  - top3 [snapshot]: 再加一条 rejected 突增告警，以后这类问题要自动浮出来，别等压测才发现。


## 未运行 / 限制

- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
