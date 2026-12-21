# AML-inspired Coding Memory Proxy Benchmark

本地、可复现的**工程记忆代理代理评测**（proxy benchmark）：构造带消息级证据标注的软件工程任务，走真实的
AML Add / Search 协议，衡量一个记忆系统**能否把历史里的关键工程证据返回给编码智能体**。

> 这不是官方 CAMBench，也不是 AML 成绩。官方指标是端到端任务解决率（由平台统一跑编码智能体与验证器）；
> 本评测只测"返回的证据对不对"，Recall 数字不能与官方分数互相换算。全部语料为合成数据，不含任何个人会话。

## 一条命令

```bash
python benchmarks/aml_bench/run_bench.py                         # A/B/C/D 四个方案, dev + holdout, 默认单元
python benchmarks/aml_bench/run_bench.py --split dev --noise all # dev 划分的四档噪声曲线
python benchmarks/aml_bench/run_bench.py --diagnostics           # 附带 7 个已知问题的诊断实验
python benchmarks/aml_bench/run_bench.py --variants cv-aml-dense --embed-url <openai 兼容端点> --embed-model <模型>
```

结果写到 `benchmarks/aml_bench/results/<时间戳>/`：`report.md`（人读）、`summary.json`（机器可读，不含逐单元行）、
`metrics.csv`（方案 × 范围 × 指标）、`units.csv`（逐单元）；完整的 `results.json` 体积大，只留本地（已忽略），可由种子确定性重建。
首次运行会按 `scenarios/` + 种子自动构建语料；派生产物 `fixtures/`、`fixtures_all/` 不入库。第一阶段基线见 `docs/aml/baseline-report.md`。

## 语料

```
scenarios/
├── SCHEMA.md      撰写规范 (字段、16 类场景、7 类困难标签的结构条件、质量与防泄漏规则)
├── plan.json      任务分配计划: 32 个虚构仓库 × 5 任务 = 160 任务
├── _examples/     两个完整示例 (不计入语料)
└── repos/<repo>/  repo.json + task_01..05_<slug>.json
```

- **任务**：一个虚构仓库里的一次具体工程工作。`history` 是相关历史会话（用户 ↔ 智能体 ↔ 工具回显），
  其中被标为金标的消息带 `evidence_id`；`gold_evidence` 给出每组证据的**关键事实**（原文子串）与标注依据。
- **干扰**：同仓库的其它历史，分 `soft`（无关工作）/ `hard`（相似症状不同根因、同名 API、失败尝试…）/
  `stale`（已废弃或已证伪的旧方案）。
- **场景**：16 类（Bug 修复、Feature 实现、堆栈根因、API 兼容、依赖升级、SQLite 迁移、并发锁、缓存失效、
  路径编码、单测回归、跨会话经验、旧方案被推翻、已证伪方案、同名不同模块、相似报错不同根因、无相关历史），各 10 个。
- **困难标签**（7 类，每类 ≥ 10 个任务）：解决方案在后续消息、多候选仅一个被验证、同名不同模块、
  旧方案关键词更强、证据跨会话、证据淹没在工具日志、查询与历史用词不一致。**标签不是声明即成立**——
  `validate_scenarios.py` 用可计算的结构条件逐个核验。
- **评测单元** = 任务 × 条件。Relevant 只有相关历史；Noisy 按官方形状提供四档干扰强度，同一仓库其它任务的
  无关历史会被"借作"背景噪声。默认每个任务 1 个 Relevant + 1 个指派档位的 Noisy（160 × 2 = 320 单元）；
  `--noise all` 额外生成其余档位（共 800 单元，建议只在 dev 上评估）。
- **划分**：dev / holdout **按仓库隔离**（同仓库任务只落一侧），种子决定；holdout 只应用于最终确认，每次评估都会
  登记到 `results/holdout_runs.jsonl`。

### 防泄漏

| 措施 | 做法 |
|---|---|
| 查询 / 标注 / 写入流分离 | `corpus.jsonl`（发给系统的 Add 请求）不含 query、evidence、场景、任务标识；`labels.jsonl` 只在本地算指标时读取 |
| 不透明标识 | user_id / session_id / request_id 全是哈希，不携带任务、仓库、场景信息 |
| delta 事实 | 每个任务至少一条关键事实只存在于金标（不在 query、不在任何干扰里），否则校验失败 |
| 跨任务隔离 | 同仓库其它任务的历史会被借作背景，因此一个任务的任何关键事实不得出现在其它任务的会话里 |
| 近重复检测 | 任务间 (query + 金标) Jaccard ≥ 0.5、会话间 ≥ 0.6 即报错 |
| 可复现 | 种子决定划分、档位、消息时间戳抖动；manifest 记录语料与标签的 SHA-256 |
| 引擎无特判 | `tests/test_aml_bench.py` 守卫 `tools/` 里不得出现评测标识 / 标签 / 路径 |

## 指标

三层命中口径回答三个不同的问题：

| 层 | 名称 | 含义 |
|---|---|---|
| L1 | Session Recall | 找到了**正确的会话**吗（返回条目归因到含金标的会话） |
| L2 | Message Recall | 找到了**正确的消息**吗（归因到金标消息，但摘录可能没带上答案） |
| L3 | **Recall / Key-Fact Recall** | **返回内容里真的有关键证据吗**（归因到金标且含关键事实） |

主指标 Recall@k / MRR@10 / nDCG@10 / Precision@5 一律按 L3 计——命中了包含答案的快照但摘录里没有答案，不算成功。
工程记忆能力：Relevant Evidence Coverage、Multi-evidence Coverage、Noise Robustness（同任务 Noisy/Relevant 配对比值）、
Stale Evidence Rate、Failed Solution Retrieval Rate、无金标查询单独统计（空返回率 / 误导条目进前 5 的比例）。
工程性能：Add / Search 的 p50 / p95 / p99、写入吞吐、建索引耗时、磁盘占用、峰值内存、返回体量。完整公式、分母与
空集处理见 `metrics.py` 模块文档与 `docs/aml/benchmark-design.md`。

返回片段 → 来源消息的**归因**用 6 词 shingle 多数票完成；对 Context Vault 变体同时用精确出处（快照 id + 块序号）
交叉验证，一致率写入报告。

## 检索方案

| 代号 | 方案 | 说明 |
|---|---|---|
| A | `keyword` | 消息级关键词检索（IDF 加权，无词频饱和与长度归一） |
| B | `bm25` | 标准 BM25（k1=1.2, b=0.75，消息级，与 A 同一分词器） |
| C | `cv-default` | Context Vault 默认检索（`AMLMemoryAdapter.search`，进程内，无记忆融合） |
| D | `cv-aml` | Context Vault AML 完整路径（HTTP `/add` → `/search`，含记忆抽取与融合） |
| E | `cv-aml-dense` | Context Vault 语义路径（BM25 候选池上的稠密 RRF 重排）——需显式提供 Embedding 端点，否则 NOT RUN |

诊断用附加方案（不进主表）：`cv-context-fullblock`（C 的排序 + 返回整条消息）、`cv-block-bm25`（Context Vault 自己的块级
打分器对所有块排序、按消息粒度返回，用来隔离"结果组装"造成的损失）、`cv-aml-nomem`（D 关闭记忆融合）。
运行器在开始前清空 `CV_EMBEDDINGS_*` / `CV_LLM_*` 等环境变量，除 E 之外任何方案都不会"顺手"接上外部端点。

## 工具

| 文件 | 作用 |
|---|---|
| `validate_scenarios.py` | 校验场景语料：结构、标注质量、困难标签结构条件、泄漏与近重复 |
| `build_corpus.py` | 场景 → 评测单元（分块、四档噪声、借背景、划分、指纹） |
| `metrics.py` | 归因、三层指标、聚合、分位数 |
| `run_bench.py` | 运行器：方案适配、性能、报告（JSON / Markdown / CSV） |
| `diagnostics.py` | 7 个已知问题的可复现实验（摘录窗口、向量表示、稠密召回、RRF、记忆融合、折叠/衰减/去重、Add 扩展性） |
| `textutil.py` | 评测自带的分词 / 归一（独立于被测引擎） |

## 已知限制

- 语料为合成的虚构工程故事，规模（每单元约 0.6–5k 词）远小于官方 Coding 赛道（约 1.8B token / 300 单元）；
  规模相关的结论来自 `diagnostics.py` 的受控扩展性探针，而不是语料本身。
- 归因假设系统返回**原文摘录 / 单行记忆**；会改写原文的系统需要另行提供出处映射。
- D / E 的 HTTP 往返发生在同一进程内的服务线程与客户端之间，延迟含 GIL 共享，不代表独立进程部署的绝对延迟。
