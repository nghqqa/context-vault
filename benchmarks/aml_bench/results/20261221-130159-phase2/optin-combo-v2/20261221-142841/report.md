# AML 代理评测报告 — 2026-12-21T06:28:41Z (套件: v2)

> **定位**: 自建代理评测, 不是官方 CAMBench, 不等价于任何 AML 官方成绩。 指标口径是「金标证据的关键事实是否出现在返回内容中」, 衡量记忆系统返回证据的能力, 不是端到端任务解决率。

## 运行信息

- Git commit: `6bdbd71738b68b1469f74f5729d4f124ad85f630` (工作树有未提交改动); Context Vault `0.16.5`; Python 3.9.25; Windows-10-10.0.26100-SP0
- 语料: `aml-proxy-corpus/2 (V2 hard tasks)` seed=20261221, 分块 `official`, 指纹 `a41f02bc36525562…`;  8 仓库 / 40 任务 / 80 单元 (默认单元 80); 本次评估 60 单元, top_k=100; 有金标单元平均 2.32 个证据组
- 峰值常驻内存: 78.8 MiB

## 检索方案

- **cv-ev-budget@2048** — B4 消息级 + 预算约束证据组装 (单条 1024 / 相邻 512; 总预算见 @N; 记忆关闭) [budget_tokens=2048]
- **cv-ev-mem-gov@2048** — 可选组合: B4 + 规则记忆投票 + 治理重排 (不弃答); 总预算见 @N [budget_tokens=2048]

## 方案对比 (主指标, 全部评估单元)

| 方案 | 有金标单元 | R@1 | R@5 | R@10 | R@20 | R@100 | MRR@10 | nDCG@10 | P@5 | FactRec@100 | 完整证据率 | MsgRec@100 | SessRec@100 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@2048 | 50 | 64.0 | 92.7 | 92.7 | 92.7 | 92.7 | 91.7 | 72.5 | 29.6 | 94.4 | 88.0 | 92.7 | 96.0 |
| cv-ev-mem-gov@2048 | 50 | 63.3 | 91.3 | 91.3 | 91.3 | 91.3 | 93.3 | 75.8 | 31.2 | 93.6 | 84.0 | 91.3 | 96.0 |

### Token 效率 (全部评估单元; 聚合比值, 分母 = 有金标单元的返回 token 总量)

| 方案 | 返回 token/次 | 返回条数/次 | 带事实证据条数/次 | 合并条目数/次 | 有效证据/千 token | 送达事实/千 token | 无金标误返回率 |
|---|---|---|---|---|---|---|---|
| cv-ev-budget@2048 | 1055.300 | 2.160 | 1.480 | 2.080 | 1.402 | 4.321 | 80.0 |
| cv-ev-mem-gov@2048 | 1006.900 | 2.240 | 1.560 | 2.080 | 1.549 | 4.489 | 80.0 |

> 数值为百分比。R@k = Recall@k (证据组全部关键事实都被送达); MsgRec / SessRec 为更宽松的 L2 / L1 口径, 只作诊断。绝大多数任务含 2 个证据组, 因此 R@1 的上限只有 50% —— 排序质量请看 R@5 / R@10 与 MRR@10。

## Relevant vs Noisy

| 方案 | Rel R@1 | Rel R@10 | Rel R@100 | Rel FactRec@100 | Noisy R@1 | Noisy R@10 | Noisy R@100 | Noisy FactRec@100 | 鲁棒性比值* | 完全解决→跌落† |
|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@2048 | 64.0 | 92.7 | 92.7 | 94.4 | 64.0 | 92.7 | 92.7 | 94.4 | 100.0 | 0.0 |
| cv-ev-mem-gov@2048 | 63.3 | 91.3 | 91.3 | 93.6 | 63.3 | 91.3 | 91.3 | 93.6 | 100.0 | 0.0 |

* 鲁棒性比值 = 同任务 Noisy / Relevant 的 FactRec@100 (上限 1) 的均值; † Relevant 下 R@10 = 100% 的配对里, Noisy 下跌到 100% 以下的比例。

## 噪声强度曲线 (Noisy, 四档)

| 方案 | L1 低 (R@10 / FactRec@100) | L2 中低 | L3 中高 | L4 高 |
|---|---|---|---|---|
| cv-ev-budget@2048 | 93.8 / 97.5 | 100.0 / 100.0 | 100.0 / 100.0 | 73.3 / 76.0 |
| cv-ev-mem-gov@2048 | 89.6 / 95.0 | 100.0 / 100.0 | 100.0 / 100.0 | 73.3 / 76.0 |

## 分场景 (cv-ev-budget@2048, 全部评估单元)

| 场景 | 单元 | R@10 | R@100 | FactRec@100 | 误导进前5 | 空返回 |
|---|---|---|---|---|---|---|
| api_compat_change | 2 | 100.0 | 100.0 | 100.0 | — | — |
| bug_fix | 22 | 97.0 | 97.0 | 98.2 | — | — |
| cache_invalidation | 2 | 100.0 | 100.0 | 100.0 | — | — |
| concurrency_lock | 2 | 100.0 | 100.0 | 100.0 | — | — |
| cross_session_experience | 2 | 100.0 | 100.0 | 100.0 | — | — |
| dependency_upgrade | 4 | 50.0 | 50.0 | 50.0 | — | — |
| feature_impl | 6 | 83.3 | 83.3 | 93.3 | — | — |
| no_relevant_history | 无金标 | — | — | — | 20.0 | 20.0 |
| similar_error_different_root_cause | 4 | 100.0 | 100.0 | 100.0 | — | — |
| stack_trace_root_cause | 2 | 100.0 | 100.0 | 100.0 | — | — |
| superseded_plan | 2 | 100.0 | 100.0 | 100.0 | — | — |
| unit_test_regression | 2 | 100.0 | 100.0 | 100.0 | — | — |

## 按困难标签 (R@100 / MRR@10 / 有金标单元)

| 方案 |
|---|
| cv-ev-budget@2048 |
| cv-ev-mem-gov@2048 |

## 语言 / 难度

| 方案 | 维度 | 取值 | 单元 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| cv-ev-budget@2048 | language | en | 26 | 92.3 | 92.3 |
| cv-ev-budget@2048 | language | zh | 24 | 93.1 | 96.7 |
| cv-ev-budget@2048 | difficulty | hard | 50 | 92.7 | 94.4 |
| cv-ev-mem-gov@2048 | language | en | 26 | 92.3 | 92.3 |
| cv-ev-mem-gov@2048 | language | zh | 24 | 90.3 | 95.0 |
| cv-ev-mem-gov@2048 | difficulty | hard | 50 | 91.3 | 93.6 |
## 工程记忆能力

| 方案 | 多证据单元 | 多证据 R@10 | 多证据 FactRec@100 | 噪声鲁棒性 | 过期证据 前5% / 压过有效证据% | 已证伪方案 前5% / 压过有效证据% | 无金标: 空返回% | 无金标: 误导进前5% | 无金标: 返回 token |
|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@2048 | 42 | 91.3 | 93.3 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 638.400 |
| cv-ev-mem-gov@2048 | 42 | 89.7 | 92.4 | 100.0 | — / — | 100.0 / — | 20.0 | 20.0 | 638.400 |

> 「压过有效证据」= 该类干扰条目的位次早于第一条带关键事实的金标条目; 只在两者都出现的单元上统计。无金标列为 `no_relevant_history` 任务 (未评估时为 —)。

## 工程性能

| 方案 | Add p50 ms | Add p95 ms | Add p99 ms | Add/s | Search p50 ms | Search p95 ms | Search p99 ms | 建索引 ms/单元 | 磁盘 KiB/单元 | 返回 token/次 | 返回条数/次 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cv-ev-budget@2048 | 28.971 | 124.166 | 142.049 | 15.7 | 3.740 | 5.732 | 6.316 | 165.1 | 232.9 | 1055.300 | 2.160 |
| cv-ev-mem-gov@2048 | 30.194 | 122.479 | 131.967 | 16.1 | 11.409 | 15.094 | 22.898 | 161.0 | 232.9 | 1006.900 | 2.240 |

cv-ev-budget@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 5.8 ms, p95 7.1 ms; 热 / 冷结果 ID 序列一致率 100.0%。

cv-ev-mem-gov@2048 服务重启后重新打开租户 (加载索引 + 记忆表): p50 6.2 ms, p95 7.3 ms; 热 / 冷结果 ID 序列一致率 100.0%。

## 诊断实验

本次运行未包含诊断实验 (`--diagnostics`)。

## 代表性失败案例 (cv-ev-budget@2048)

| 场景 | 条件 | 噪声 | 失败类型 | R@10 | FactRec@100 |
|---|---|---|---|---|---|
| dependency_upgrade | noisy | 4 | not_retrieved | 0.0 | 0.0 |
| dependency_upgrade | relevant | 0 | not_retrieved | 0.0 | 0.0 |
| feature_impl | noisy | 1 | partially_delivered | 50.0 | 80.0 |
| feature_impl | relevant | 0 | partially_delivered | 50.0 | 80.0 |
| bug_fix | noisy | 4 | partially_delivered | 66.7 | 80.0 |
| bug_fix | relevant | 0 | partially_delivered | 66.7 | 80.0 |

### `late-arrival-grace-in-chinese` — dependency_upgrade / noisy / L4 — not_retrieved

- 查询: 升级到新版的调度器以后，补数据的任务每天都会漏掉最后一小时的事件，最后是怎么处理的？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `the warehouse table for the last hour is not complete at 01:00:00`; `still being written`; `waits until io/snapshot.py reports a committed snapshot`; `grace period of up to ninety minutes`

### `late-arrival-grace-in-chinese` — dependency_upgrade / relevant / L0 — not_retrieved

- 查询: 升级到新版的调度器以后，补数据的任务每天都会漏掉最后一小时的事件，最后是怎么处理的？
- 指标: R@10 0.0, R@100 0.0, FactRec@100 0.0, MsgRec@100 0.0
- 未送达的关键事实: `the warehouse table for the last hour is not complete at 01:00:00`; `still being written`; `waits until io/snapshot.py reports a committed snapshot`; `grace period of up to ninety minutes`

### `reservation-hold-decision` — feature_impl / noisy / L1 — partially_delivered

- 查询: Is there a way to put a stock reservation on hold without releasing it back to the pool? What did we decide, and where is the entry point?
- 指标: R@10 50.0, R@100 50.0, FactRec@100 80.0, MsgRec@100 50.0
- 未送达的关键事实: `对账任务只处理已释放和已过期的预留`
  - top1 [snapshot]: [user] 那就加一个挂起状态，方案你定一下。  [assistant] 决定：预留新增「挂起」状态。挂起期间不释放回可售池，也不计入可以超时回收的范围；超过 48 小时还没有恢复的挂起预留自动释放。入口在 outbound/hold.py，对外提供挂起和恢复两个方法。

### `reservation-hold-decision` — feature_impl / relevant / L0 — partially_delivered

- 查询: Is there a way to put a stock reservation on hold without releasing it back to the pool? What did we decide, and where is the entry point?
- 指标: R@10 50.0, R@100 50.0, FactRec@100 80.0, MsgRec@100 50.0
- 未送达的关键事实: `对账任务只处理已释放和已过期的预留`
  - top1 [snapshot]: [user] 那就加一个挂起状态，方案你定一下。  [assistant] 决定：预留新增「挂起」状态。挂起期间不释放回可售池，也不计入可以超时回收的范围；超过 48 小时还没有恢复的挂起预留自动释放。入口在 outbound/hold.py，对外提供挂起和恢复两个方法。

### `org-sync-loses-access-in-english` — bug_fix / noisy / L4 — partially_delivered

- 查询: After the org structure sync ran last night, users lost access to projects they should still have. What was the actual cause and how was it fixed?
- 指标: R@10 66.7, R@100 66.7, FactRec@100 80.0, MsgRec@100 66.7
- 未送达的关键事实: `同步期间权限判定全部正常`
  - top1 [snapshot]: [user] 昨天夜里组织架构同步之后，很多人反馈本来能进的项目进不去了。  [tool] $ 同步任务日志 摘要 删除旧关系 18420 条 写入新关系 17931 条 耗时 41 秒  中间状态持续 41 秒 期间权限判定请求数 81204 次  [assistant] 根因：sync/org.py 同步的时候先把旧的关系全部删掉，再

### `org-sync-loses-access-in-english` — bug_fix / relevant / L0 — partially_delivered

- 查询: After the org structure sync ran last night, users lost access to projects they should still have. What was the actual cause and how was it fixed?
- 指标: R@10 66.7, R@100 66.7, FactRec@100 80.0, MsgRec@100 66.7
- 未送达的关键事实: `同步期间权限判定全部正常`
  - top1 [snapshot]: [user] 昨天夜里组织架构同步之后，很多人反馈本来能进的项目进不去了。  [tool] $ 同步任务日志 摘要 删除旧关系 18420 条 写入新关系 17931 条 耗时 41 秒  中间状态持续 41 秒 期间权限判定请求数 81204 次  [assistant] 根因：sync/org.py 同步的时候先把旧的关系全部删掉，再


## 未运行 / 限制

- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间 (回环), 延迟含 GIL 共享, 不代表独立进程部署的绝对延迟。
