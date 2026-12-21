# Benchmark V2 — 高难度工程记忆任务

第二阶段新增的评测套件。**V1（`../scenarios/`）保持冻结不变**；V2 是一套独立任务源、独立 dev / holdout 划分和独立
holdout 账本，只用于第二阶段的调参与最终确认。仍然不是官方 CAMBench，数字不能与官方成绩互相换算。

## 为什么要有 V2

V1 的语料偏容易：每单元约 660 词、多数任务只有 2 个历史会话、简单关键词检索的 R@100 就有 94.7%，噪声几乎挤不掉相关
证据。V1 无法区分检索算法的优劣。V2 不追求任务数量，而是让每个任务在**结构上**对一个只做词法匹配的系统构成困难。

## 一条命令

```bash
python benchmarks/aml_bench/validate_v2.py                 # 校验全部任务 (结构 / 泄漏 / 困难族结构条件)
python benchmarks/aml_bench/build_v2.py                    # 高难任务套件 → fixtures_v2/ (不入库)
python benchmarks/aml_bench/build_v2.py --scale            # 规模压力套件 → fixtures_scale/ (不入库)
python benchmarks/aml_bench/run_bench.py --suite v2 --split dev --variants cv-aml cv-ev-msg cv-ev-budget
python benchmarks/aml_bench/run_bench.py --suite scale --scale-size 100 --variants cv-aml cv-ev-budget
```

## 内容

- **8 个虚构仓库 × 5 个任务 = 40 个高难任务**，英文 20 / 中文 20，每个任务总词数 600–3700。
- **15 个困难族**，每族至少 2 个任务。任务文件沿用 V1 的字段与全部结构 / 泄漏规则，另外必填：
  - `family`：15 个困难族之一。**声明了就必须成立**——`validate_v2.py` 对每一族都有可计算的结构条件（见下表），
    不成立即报错，不能靠声明获得「困难」标签。
  - `source`：≥ 30 字符，说明这个任务镜像的是哪一类真实工程情形、为什么难检索。
  - `no_answer_type`（仅 `no_verifiable_evidence` 族）：`none`（真无相关历史）/ `similar_error_no_fix`（同样的报错查过但
    没结论）/ `only_stale_or_failed`（只做过又放弃的方案）。
- 规模压力套件（`--scale`）：从 dev 仓库的 8 个不同困难族各取一个任务作「针」，用其它任务的会话（V2 + V1 的合成场景）
  和由针自身非金标工具日志派生的近重复日志把它埋起来，每个针分别埋在 **10 / 50 / 100 / 500 条历史会话**里。
  它回答的是「候选变多之后还能不能找到」，与人工语义质量集**分开报告**，不混在一起。

| 困难族 | 结构条件（校验器逐个核验） |
|---|---|
| `lexical_gap` | 查询的内容词只有 ≤ 20% 出现在金标里 |
| `same_error_different_module` | 查询与金标含同一个异常 / 错误码；某个 hard / stale 干扰抛出同样的异常却落在不同文件上 |
| `api_behavior_flip` | 金标写明版本号；某个干扰用同一个 API 标识符、另一个版本号 |
| `long_failure_chain` | 金标之前有 ≥ 3 条含失败表述的消息（连续多次失败尝试） |
| `stale_outscores_fresh` | 某个 stale 干扰与查询的内容词重合数**大于**金标 |
| `fix_buried_in_tool_output` | 金标是 ≥ 2000 字符的 tool 消息，且其全部 key_fact 位于 1200 字符之后 |
| `three_session_conclusion` | ≥ 3 个证据组，各自落在互不相同的历史会话里 |
| `diff_only` | 金标全部是含 unified diff 的 tool 消息；金标会话里的 assistant 消息没有结论 |
| `stack_trace_only` | 查询直接引用报错；金标会话里的用户消息没有用自然语言复述问题 |
| `rename_refactor_move` | 金标含重命名 / 迁移表述；查询里的旧标识符出现在金标里，金标同时给出新名或新位置 |
| `sibling_bugs_same_repo` | ≥ 2 个 hard / stale 干扰与查询共享 ≥ 3 个内容词 |
| `upgrade_breaks_old_fix` | 金标含版本号与升级表述，且存在一个 stale 干扰（升级前有效的旧方案） |
| `cross_language_query` | 查询与历史的中文占比一中一英 |
| `complementary_multi_evidence` | ≥ 3 个证据组；任何单独一组覆盖查询内容词 < 60%，合起来 ≥ 80% |
| `no_verifiable_evidence` | 无金标；按 `no_answer_type` 再分：任何会话与查询最多 1 个共同内容词 / 同样报错但以「未解决」收尾且无验证表述 / 只有失败或废弃方案且 history 无验证表述 |

## 来源与可复现性

`_authoring/repo_*.py` 是这些任务的**编写脚本**：所有对话内容由人（项目负责人委托的研发过程）逐句撰写在脚本里；脚本只负责
把会话落成 JSON，以及生成冗长的测试 / 回归日志填充（`common.pytest_log` / `zh_log`），长日志本身不是证据，证据的位置由作者
用 `evidence_id` 指定。提交的任务 JSON 必须能由脚本逐字节重建（`tests/test_aml_bench_v2.py` 守卫）。

**没有**用大批量子代理生成语料；没有变量名替换式的模板复制（校验器做任务间、会话间近重复检测，Jaccard ≥ 0.5 / 0.6 即报错）。

## 划分与数据隔离

| | dev | holdout |
|---|---|---|
| 仓库 | ferry-toll-billing, qingshan-inventory, granary-feature-pipeline, pinegap-device-ota, spruce-docs-builder, weian-access-hub | xinghuo-alert-desk（中文）, larkfield-notes-sync（英文） |
| 单元 | 60（30 任务，中英各半，覆盖全部 15 族） | 20（10 任务，中英各半） |

- 划分按仓库**人工指定**（`build_v2.V2_SPLIT`），不是按种子抽取：目的是让 dev 覆盖全部 15 个困难族（调参只在 dev 做），
  holdout 中英文各一个仓库。两边仓库没有交集，同一仓库的任务只落一侧。
- V2 的 holdout 账本是 `results/holdout_runs_v2.jsonl`，与 V1 的账本分开；**holdout 只在最终配置确定后跑一次**。
- V1 后续调参只用 V1 dev；不得反复查看或运行 V1 holdout。
- 全部随机性（噪声档位、消息时间戳抖动、规模套件的背景抽取）由 `--seed`（默认 20261221）决定，逐字节可复现。
- 语料、代码与配置指纹写进每次运行的 `summary.json`。

## 文件

```
scenarios_v2/
├── README.md
├── _authoring/            编写脚本 (common.py + repo_a.py … repo_h.py)
└── repos/<repo>/          repo.json + task_01..05_<slug>.json  (由编写脚本生成并提交)
```
