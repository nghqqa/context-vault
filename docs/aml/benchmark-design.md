# AML 代理评测设计（benchmark-design）

> 名称：**AML-inspired Coding Memory Proxy Benchmark**（`benchmarks/aml_bench/`）。
> 这是自建的工程记忆代理评测，**不是**官方 CAMBench，不产出也不等价于任何 AML 官方成绩。它回答的问题是：
> "面对一个工程任务，记忆系统能不能把历史里真正有用的证据返回来？"

## 1. 为什么需要它

官方 Coding 赛道每个 AML Key、每条赛道只有 **2 次 full 机会**（第二届规则），且评测数据不公开、任务结束后须删除。
没有本地尺子就只能靠两次正式评测试错。代理评测把可以在本地确定的事（协议、检索质量、噪声鲁棒性、性能）提前测清楚，
让正式评测只用来确认。

与官方的**形状对齐**（内容完全独立）：

| 维度 | 官方（第二届） | 本评测 |
|---|---|---|
| 任务数 | 150 个软件工程任务 | 160 个（32 个虚构仓库 × 5） |
| 条件 | relevant + noisy = 300 次尝试 | Relevant + Noisy = 320 个默认单元 |
| 噪声 | 4 档 | 4 档（累加） |
| 任务类型 | 99 缺陷修复 + 51 功能增强 | 110 bug_fix + 50 feature |
| 检索 | `top_k=100`，智能体可多次 Search | `top_k=100`，单次 Search |
| 写入 | 同步 Add，按会话 / 轨迹分块 | 同步 Add，默认 ≤ 20 条消息且 ≤ 2000 词 |
| 指标 | 端到端任务解决率 | 证据返回质量（检索口径） |

## 2. 数据模型

```
repo.json                  虚构仓库: 语言 / 领域 / 技术栈 / 模块表 / 约定
task_0N_<slug>.json        一个工程任务
├── query                  编码智能体动手前的检索问句 (不含答案)
├── history[]              相关历史会话 (user / assistant / tool 回显), 金标消息带 evidence_id
├── gold_evidence[]        证据组 → key_facts (金标消息原文子串) + why
├── distractors[]          同仓库干扰: soft / hard / stale
└── expected_evidence, annotation_rationale
```

**关键事实（key_facts）** 是整个设计的核心：它把"相关"落到"返回内容里必须出现什么"。一条摘录即使命中了正确的消息，
只要没带上关键事实，就不算把证据交给智能体。

### 场景与困难标签

16 类场景各 10 个任务（见 `scenarios/SCHEMA.md` §5）。7 类困难标签各 ≥ 10 个，**每个标签都有可计算的结构条件**
（如 `stale_stronger_keyword_match` 要求旧方案会话与查询的共同内容词数大于金标；`tool_log_buried` 要求含金标的会话
里工具输出 ≥ 1500 字符且金标占比 ≤ 25%），校验器逐个核验，不成立即报错。

### 干扰四档（累加）

| 档 | 加入 | 对应官方 |
|---|---|---|
| L1 | soft 无关会话（同仓库另一子系统） | 低 |
| L2 | + 1 条借来的背景（同仓库其它任务的无关历史） | 中低 |
| L3 | + hard 迷惑会话（相似症状不同根因 / 同名 API / 失败尝试） | 中高 |
| L4 | + stale 旧方案 + 再 1 条背景 | 高 |

所有会话按时间戳交织排序，干扰不占据固定位置；`stale` 会话必须早于金标所在会话。

## 3. 防泄漏

见 `benchmarks/aml_bench/README.md`"防泄漏"表。要点：`corpus.jsonl`（发给系统的全部内容）与 `labels.jsonl`（查询、金标、
逐消息 oracle）是两个文件；标识符全部是不透明哈希；每个任务至少一条只存在于金标的 delta 事实；同仓库任务之间不共享任何
关键事实（因为会被借作背景）；任务间 / 会话间近重复检测；种子决定一切随机性；引擎代码不得出现评测标识。

**dev / holdout 按仓库隔离**（32 个仓库中 8 个为 holdout，贪心选取使 holdout 的场景覆盖最均衡）。holdout 每次评估都登记到
`results/holdout_runs.jsonl`，只应用于最终确认。

## 4. 指标

### 归因

返回的 `content` 用 6 词 shingle 映射回来源消息：≥ 50% 的 shingle 来自同一条消息即归因到它。对 Context Vault 变体同时用
精确出处（快照 id → Add 请求序号，`metadata.block` → 块序号）交叉验证，一致率写入报告。

### 三层命中

| 层 | 指标 | 定义 |
|---|---|---|
| L1 | Session Recall@k | 前 k 条里有条目归因到"含金标证据的会话"中的任意消息 |
| L2 | Message Recall@k | 前 k 条里被归因到的金标消息数 / 金标消息总数 |
| **L3** | **Recall@k** | 前 k 条内被**完整送达**的证据组数 / 证据组数。完整送达 = 该组全部 key_fact 都出现在归因到它的条目内容里 |

### 主指标（均按 L3；分母只含有金标的单元）

| 指标 | 公式 |
|---|---|
| Recall@k | 上面 L3；k ∈ {1, 5, 10, 20, 100}，宏平均 |
| Key-Fact Recall@k（Relevant Evidence Coverage） | 前 k 条内被送达的关键事实数 / 关键事实总数 |
| MRR@10 | 1 / 首个 L3 命中条目的位次；前 10 条无命中记 0 |
| nDCG@10 | DCG = Σ (2^grade − 1) / log2(rank + 1)，grade：2 = 金标消息且含关键事实，1 = 金标消息但无关键事实，0 = 其它；IDCG = Σ_{j=1..G} 3 / log2(j + 1) |
| Precision@5 | 前 5 条中 grade = 2 的条目数 / 5 |

### 工程记忆能力

| 指标 | 定义 |
|---|---|
| Multi-evidence Coverage | 证据组数 ≥ 2 的单元上的 Recall@k / Key-Fact Recall@k |
| Noise Robustness | 同任务配对：mean(min(1, Noisy / Relevant))，指标取 Key-Fact Recall@100；另给均值差与"Relevant 下 R@10=100% 的配对在 Noisy 下跌落"的比例 |
| Stale Evidence Rate | 单元里含"已废弃方案"干扰时，该类条目进入前 5 的比例 |
| Failed Solution Retrieval Rate | 单元里含"已证伪方案"干扰时，该类条目进入前 5 的比例 |
| 无金标查询 | 不进任何分母；单独报告空返回率、误导条目进入前 5 的比例、返回体量 |

### 工程性能

Add / Search 的 p50 / p95 / p99（最近秩分位数）、Add 吞吐（条/秒）、每单元建索引耗时（Add 延迟之和）、服务重启后重载索引耗时、
磁盘占用（KiB/单元）、峰值常驻内存、平均返回字符数与 token 估计（CJK 每字 1 token，其余每 4 字符 1 token）。

### 空集处理

无金标单元（`no_relevant_history`）不进入 Recall / nDCG 等的分母，单独统计；某划分 / 分组没有有金标单元时该格为 `—`。

## 5. 检索方案

A 关键词、B 标准 BM25、C Context Vault 默认检索（进程内、无记忆融合）、D Context Vault AML 完整路径（真实 HTTP）、
E Context Vault 语义路径（需显式 Embedding 端点，否则 NOT RUN）；诊断用 `cv-context-fullblock`（C 的排序 + 整条消息）与
`cv-aml-nomem`（D 关闭记忆融合）。A / B 是消息级检索，用来回答"如果按消息粒度返回完整内容，同一批查询能拿到多少证据"。

## 6. 诊断实验

`diagnostics.py` 为 P3 的 7 个问题各提供一个可复现实验（不联网、不调用外部模型）：

| 问题 | 实验 |
|---|---|
| Q1 摘录窗口 | 逐条关键事实过三道结构闸门（索引头部 / 400 字符窗口 / 每 Add 一条）；运行时对比 L2 与 L3；对照 fullblock 变体 |
| Q2 向量表示 | 构造首条用户消息相同、后续修复不同的两个快照，比较 `_snapshot_repr` |
| Q3 独立稠密召回 | 换上"理想 Embedding"（查询向量恒等于金标向量），看 BM25 零命中的单元能否被救回 |
| Q4 RRF 被覆盖 | 同一实验里比较最终顺序 / hybrid 顺序 / BM25 原始顺序的 Kendall tau |
| Q5 记忆融合 | 同一批租户 Vault 上 `include_memories` 开 / 关的逐单元配对 |
| Q6 折叠 / 衰减 / 去重 | 统计带 parent 的快照数、被全局去重排除的块数、两种时间口径下的衰减因子范围 |
| Q7 Add 扩展性 | 同一租户持续写入，在 100 / 300 / 600 / 1000 快照处测 Add 延迟、重载耗时、磁盘 |
| 冷热一致性 | ColdRanker（无索引文件）与 VaultIndex 的 (sid, block) 序列比对；服务重启后热 / 冷结果 ID 比对 |

## 7. 局限

- 合成语料，单单元约 0.6–5k 词，远小于官方规模（约 1.8B token / 300 单元）；规模结论来自受控探针。
- 只测单次 Search，不测"智能体多次检索 + 自行判断"的端到端效果。
- 归因假设系统返回原文摘录；改写型系统需要出处映射。
- D / E 的 HTTP 往返在同进程内完成，延迟含 GIL 共享。
- 语料由多个撰写者（含自动化代理）并行完成，风格存在差异；校验器 + 近重复检测 + 人工抽检把关，但不排除个别标注争议。
