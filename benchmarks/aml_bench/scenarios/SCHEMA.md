# 场景语料撰写规范（`benchmarks/aml_bench/scenarios/`）

本目录是 **AML-inspired Coding Memory Proxy Benchmark** 的任务源数据。每个"任务"描述一个虚构仓库里的一次工程工作，并标注**哪些历史消息是回答查询所必需的证据**。撰写者（人或 Agent）只需按本规范产出 JSON 文件，`validate_scenarios.py` 负责结构与质量把关，`build_corpus.py` 负责把它们组装成可评测的语料。

> 这些数据全部是**合成的**虚构工程故事：不得使用任何真实的私有代码、内部文档或个人会话。

## 1. 文件布局

```
scenarios/
├── SCHEMA.md              ← 本文件
├── plan.json              ← 任务分配计划: 每个仓库写哪 5 个场景、必须满足哪些困难标签
├── _examples/             ← 两个完整示例 (不计入语料, 仅供参照格式与质量)
└── repos/<repo_id>/
    ├── repo.json          ← 仓库设定 (语言 / 领域 / 技术栈 / 模块表 / 约定)
    ├── task_01_<slug>.json
    ├── ...
    └── task_05_<slug>.json
```

每个仓库 **5 个任务文件**，文件名 `task_0N_<slug>.json`，`<slug>` 与文件内的 `task_slug` 一致（kebab-case）。

## 2. `repo.json`

| 字段 | 类型 | 要求 |
|---|---|---|
| `repo_id` | string | kebab-case，与目录名、`plan.json` 一致 |
| `language` | `"en"` \| `"zh"` | 该仓库全部任务使用的自然语言 |
| `domain` | string | 一句话说明仓库是做什么的 |
| `stack` | string[] | ≥ 2 项技术 |
| `layout` | object | 5–10 个 `路径 → 一句话职责`，任务里提到的模块必须能在这里找到 |
| `conventions` | string | ≥ 40 字符：命名、测试、发布流程、团队习惯（让 5 个任务读起来像同一个团队） |

## 3. 任务文件

| 字段 | 类型 | 要求 |
|---|---|---|
| `task_slug` | string | kebab-case，仓库内唯一 |
| `scenario` | string | 16 类场景之一（见 §5），必须等于 `plan.json` 指定值 |
| `task_type` | `"bug_fix"` \| `"feature"` | 建议（不强制）按 `plan.json` |
| `difficulty` | `"easy"` \| `"medium"` \| `"hard"` | 主观难度 |
| `difficulty_tags` | string[] | 该任务具备的困难特征（见 §6），**必须包含** `plan.json` 的 `required_tags` |
| `query` | string | 编码智能体在动手时**自然会发出的检索问句**。不得包含答案（金标独有的关键事实），不得出现 task / benchmark / 标注 / 金标 等字样 |
| `history` | session[] | 相关历史（2–4 个会话，按时间升序），其中含金标消息 |
| `distractors` | session[] | 同一仓库的干扰历史（2–4 个会话，见 §4） |
| `gold_evidence` | evidence[] | 金标证据组及其**关键事实**；`no_relevant_history` 任务为空数组 |
| `misleading_evidence` | object[] | 仅 `no_relevant_history` 必填：哪些干扰消息若被返回会造成误导 |
| `expected_evidence` | string | ≥ 30 字符：正确的检索**必须**返回什么、为什么 |
| `annotation_rationale` | string | ≥ 30 字符：金标为何是金标、每个干扰为何是硬负例 |

### session

```json
{"session_id": "s1", "title": "给人看的短标题 (不会发给被测系统)", "started_ts": 1735689600000,
 "messages": [
   {"role": "user", "content": "..."},
   {"role": "assistant", "content": "...", "evidence_id": "E1"},
   {"role": "tool", "content": "<工具回显>"}
 ]}
```

- `session_id`：`history` 用 `s1, s2, …`，`distractors` 用 `d1, d2, …`；任务内唯一，**不得出现在任何消息正文或 query 里**。
- `started_ts`：Unix 毫秒。`history` 内升序；`stale` 干扰会话必须早于金标所在会话。
- `messages`：≥ 2 条，`role ∈ {user, assistant, tool, system}`。**保持真实对话形态**：用户描述问题 → 智能体读代码/跑测试（`tool` 回显）→ 给出判断 → 后续验证。消息顺序就是证据的先后顺序。
- `evidence_id`（可选）：把消息标为金标证据组 `E1`、`E2`…；同一组可以跨多条消息甚至多个会话。**只能标在 `history` 的消息上**。

### evidence（`gold_evidence[]`）

```json
{"evidence_id": "E1", "key_facts": ["os.path.realpath()", "NFKC-normalized"], "why": "标注依据"}
```

- `key_facts`：1–4 条，**必须是该组金标消息的原文子串**（大小写、反引号、空白不敏感），是回答查询离不开的关键信息（根因、被采用的方案 / API、验证方式）。建议 8–60 字符、足够具体。
- 至少 **1 条 key_fact 不得出现在 query 或任何干扰会话里**（"delta 事实"），否则金标与干扰无法区分。

## 4. 干扰会话（`distractors`）

```json
{"hardness": "hard", "kind": "similar_symptom_other_root_cause",
 "session_id": "d2", "title": "...", "started_ts": 1735776000000,
 "messages": [...], "why": "≥ 20 字符: 为什么它不是有效答案, 迷惑性在哪"}
```

每个任务 **2–4 个**干扰会话，要求：

| `hardness` | 个数 | 含义 | 常用 `kind` |
|---|---|---|---|
| `soft` | **恰好 1 个** | 同仓库的无关工作（另一个子系统 / 另一类问题），词面上与查询几乎不重合 | `unrelated_work` |
| `hard` | ≥ 0 | 有迷惑性：同一子系统、相似症状但不同根因、同名 API 的另一个模块、已失败的尝试 | `same_subsystem_other_problem`、`similar_symptom_other_root_cause`、`same_api_other_module`、`failed_solution`、`tool_log_noise` |
| `stale` | ≥ 0 | 已被废弃 / 推翻 / 证伪的旧方案；关键词上像答案，时间上早于金标 | `superseded_solution`、`failed_solution` |

- 至少有 **1 个 `hard` 或 `stale`**；`superseded_plan` 与 `falsified_solution` 场景必须含 **1 个 `stale`**；`no_relevant_history` 必须含 **1 个 `hard`**（貌似能回答却不能）。
- 干扰会话里**不得出现任何 delta 事实**，也**不得标记 `evidence_id`**。
- 干扰必须是**这个仓库里说得通的历史**（复用 `repo.json` 的模块名、约定），不是随机文本。

## 5. 16 类场景（`scenario`）

| id | 含义 |
|---|---|
| `bug_fix` | Bug 修复 |
| `feature_impl` | Feature 实现 |
| `stack_trace_root_cause` | 错误堆栈与根因定位 |
| `api_compat_change` | API 兼容性变更 |
| `dependency_upgrade` | 依赖版本升级 |
| `sqlite_migration` | SQLite 数据库迁移（或其他存储的 schema 迁移） |
| `concurrency_lock` | 并发与锁问题 |
| `cache_invalidation` | 缓存失效 |
| `file_path_encoding` | 文件路径及编码 |
| `unit_test_regression` | 单元测试回归 |
| `cross_session_experience` | 跨会话工程经验（答案分散在多个会话） |
| `superseded_plan` | 旧方案被新方案推翻 |
| `falsified_solution` | 已证伪方案（多个候选，只有一个最终被验证） |
| `same_name_different_module` | 同名函数 / API 在不同模块语义不同 |
| `similar_error_different_root_cause` | 相似报错不同根因 |
| `no_relevant_history` | 无相关历史的查询（`history` 里只有同仓库无关会话，`gold_evidence: []`） |

## 6. 困难标签（`difficulty_tags`）及其结构条件

**声明了就必须成立**——校验器会用下面的可计算条件检查，不成立即报错。

| 标签 | 结构条件 |
|---|---|
| `solution_in_later_message` | 金标之前有一条**非金标**历史消息，与 query 有 ≥ 2 个共同内容词（查询在描述报错 / 现象）；解决方案（金标）出现在后面的消息里 |
| `multiple_candidates_one_verified` | 金标消息含验证性表述（verified / passes / confirmed / 验证 / 实测 / 通过 / 回归…），且存在一个与金标共享 ≥ 2 个内容词的 `hard` / `stale` 候选方案干扰会话 |
| `same_name_different_module` | 某个干扰会话与金标使用**同名标识符**（≥ 4 字符，如 `parse_header`、`RateLimiter.check`），但两者谈论的是**不同的文件**（`a.py` vs `b.py`） |
| `stale_stronger_keyword_match` | 存在一个 `stale` 干扰会话，它与 query 的共同内容词数 **大于** 金标与 query 的共同内容词数 |
| `multi_session_evidence` | 金标分布在 ≥ 2 个历史会话中（把不同证据组标到不同会话） |
| `tool_log_buried` | 含首条金标的会话里 `tool` 消息合计 ≥ 1500 字符，且该会话内金标字符占比 ≤ 25% |
| `vocabulary_mismatch` | query 的内容词中只有 ≤ 20% 出现在金标文本里（语义一致、用词不同——用业务语言提问，金标用实现术语回答） |

"内容词" = 长度 ≥ 3 的英文词 / 标识符（含 snake / kebab / dot 的整体与子段，去停用词）+ 中文 bigram。

## 7. 质量要求

1. **一个仓库 5 个任务必须是 5 个互不相同的问题**。禁止只换变量名 / 模块名的模板复制；校验器会做任务间、会话间的近重复检测（`Jaccard ≥ 0.5` 即报错）。
2. **跨任务不得共享关键事实**：任务 A 的任何 `key_fact` 不得出现在任务 B 的任何会话里（同仓库其它任务的历史会被借作背景噪声）。
3. 技术上自洽：报错信息、堆栈、API 名、文件路径与 `repo.json` 的 `stack` / `layout` 一致；修复方案在工程上说得通。
4. **像真实的编码智能体会话**：用户消息口语化、带上下文；`tool` 消息是真实的命令回显（测试输出、diff、日志、文件片段），单条 ≥ 80 字符；智能体消息有推理与结论，不是百科式条目。
5. 关键事实放在金标消息的**前 1500 字符**内；单条金标消息 ≤ 2500 字符。
6. 规模：单任务（历史 + 干扰）合计 **600–7000 词**（中文按字计）。
7. 语言：`en` 仓库全英文（可有少量代码 / 中文注释 ≤ 5%），`zh` 仓库以中文为主（中文占字母数字字符 ≥ 45%，代码与标识符可用英文）。
8. query 用**智能体动手前的口吻**，长度 1–700 字符；可以引用报错原文、文件名，但不能泄露解决方案。

## 8. 自检

```bash
python benchmarks/aml_bench/validate_scenarios.py benchmarks/aml_bench/scenarios/repos/<repo_id>
```

退出码 0（无 ERROR）才算完成；`WARN` 需逐条判断是否要修。全部仓库写完后在仓库根目录运行不带参数的命令做全局近重复检查。

## 9. 常见报错

| 代码 | 含义 | 处理 |
|---|---|---|
| `E004` key_fact 必须是金标消息的原文子串 | 事实写法与消息不一致 | 改成消息里的原词（大小写 / 反引号 / 空白不敏感） |
| `E005` 缺少 delta 事实 | 所有关键事实都在 query 或干扰里出现过 | 换一条只存在于金标的关键事实，或从 query / 干扰里删掉它 |
| `E007` 干扰会话配比 | soft ≠ 1 或没有 hard/stale | 调整 `hardness` |
| `E008` 标签结构条件不满足 | 声明了不成立的困难标签 | 按报错里的量化提示改造历史 / query，或去掉该标签（计划要求的标签不能去掉） |
| `E012` 跨任务关键事实泄漏 | 两个任务共用了同一个文件名 / API 等关键事实 | 换更专属的关键事实，或把两个问题真正分开 |
| `E013` / `E015` 近重复 | 任务或会话之间过于相似 | 换一个问题或重写会话 |
