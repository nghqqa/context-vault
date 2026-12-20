# AML 竞赛研究（competition-research）

> 状态：第一阶段研发文档 · 核实日期 **2026-12-20**（北京时间）
> **规则版本声明**：第三届 Agent Memory Challenge 规则截至该日**尚未公布**。本文凡涉及赛制均以**第二届（AML Cycle 2，2026-09-20 开赛，2026-11-19 放榜）**为**暂定开发基准**，不构成对第三届规则的任何断言。第三届规则公布后须重新核对本文与 `competition/aml/profiles/*.json` 的 `rules_baseline`。
> 标注约定：【原文】= 从官方页面 / 仓库直接读取的原文；【转述】= 经摘要工具获得的二手信息，未见逐字原文；【推断】= 本项目自己的判断。

## 1. 资料核实清单

| 资料 | 地址 | 核实结果 |
|---|---|---|
| 官方仓库 README | github.com/AML-memory/agent-memory-leaderboard | 可访问；含 Cycle 1 / Cycle 2 各赛道前三名、评测契约版本表 |
| 官方比赛页 | agentmemoryleaderboard.ai/competition/ | 可访问；Cycle 2 时间线、赛道、组别、奖励 |
| 官方规则 | agentmemoryleaderboard.ai/rules | 可访问；56k 字符正文，关键条款已逐字摘录（见 §3、§4） |
| 官方 API 指南 | agentmemoryleaderboard.ai/api-guide | 可访问；同步 Add / Search 契约全文（实现依据，见 `api-contract.md`） |
| Coding 开源榜 | agentmemoryleaderboard.ai/leaderboard/academic/coding | 页面为脚本渲染，直接抓取拿不到表格；前三名以官方仓库 README 为准 |
| 第二届开源冠军 InsightMem | github.com/Kline-song/InsightMem | 可访问；README + MIT LICENSE 已读 |
| 第二届开源亚军 Aranea-Agents | github.com/AmarsDing/aranea-agents | **2026-12-20 返回 404**，方案与许可证均无法核实 |
| 第二届开源季军 ZfaiOpen | github.com/ZfaiOpen/ZfaiOpen | 默认分支下 README / LICENSE 取不到，未核实 |
| 官方仓库代码 | api_config.py、requirements.txt | 只含评测侧的环境配置与 `httpx` 依赖，**没有** Add / Search 的 schema 定义或校验器；契约以 api-guide 为准 |

## 2. 赛制要点（第二届）

- **两条互相独立的维度**：评测类型（文本 / 代码 / 多模态记忆）× 参赛组别（开源方法榜 / 商业产品榜）【原文】。
- **统一评测边界**：【原文】"你只负责 Add / Search 环节。回答模型、提示词、评分器、数据集组合、Top K 和汇总规则由我们统一固定"。
- **自行托管**：【原文】"第二期所有参赛组别都必须由参赛方自行部署 Add / Search API……不接受只提交 GitHub 仓库、Docker 镜像或启动说明并由 AML 代为部署"。公开仓库用于开放性、署名与复现审核。
- **配额**【原文】：smoke 每小时 1 次、本届每赛道最多 30 次；full 每个 AML Key 每赛道**最多 2 次**，第 2 次须在首次 Full 完成 30 天后发起。
- **时间线**【原文】：2026-09-20 开赛；10-31 23:59 材料截止；11-04 23:59 正式评测截止；11-19 正式公榜（北京时间）。
- **奖励**【转述】：奖金池仅开源方法榜；每赛道第一约 USD 3,000、第二名 2×USD 1,200、第三名 3×USD 450、最佳技术创新约 USD 750。
- **版本冻结**【原文】：正式 Full 受理后不得因结果不理想更换版本或撤回。
- **原创性与诚信**【原文】：复用论文 / 仓库 / 代码必须披露原作者、技术报告与全部改动；禁止硬编码、数据泄漏、提示词注入、人工实时答题、结果操纵；Search 不得生成最终答案或把答案伪装成记忆；不得跨 `user_id` / 任务 / 样本共享检索。
- **数据义务**【原文】：评测数据只用于当次任务，不得训练 / 微调 / 数据集重建 / 对外传播，任务完成后 30 天内删除。
- **第三届**：规则页与比赛页均**无**任何第三届 / Cycle 3 字样【原文核实：`Cycle 3`、`第三届` 命中 0 次】。

## 3. 模型限制（对架构影响最大的条款）

【原文，rules §01】"开源方法榜（学术榜）的 Embedding 模型须使用 `text-embedding-v4`，LLM 相关组件须使用 `gpt-4o-mini`；Reranker 不作限制。商业产品榜（工业榜）不受上述模型限制。"

【原文，Full 前置检查清单】"Open-source Methods entries are expected to use gpt-4o-mini during Add."

对本项目的含义【推断】：

1. 语义层只能接 **text-embedding-v4**（OpenAI 兼容端点；冠军仓库用的是 DashScope compatible-mode、1024 维）。现有 `DenseProvider` 走 OpenAI 兼容接口，可直接对接；配置已在 `competition/aml/profiles/coding.json` 预留环境变量名。
2. 任何 LLM 抽取 / 改写只能用 **gpt-4o-mini**。Context Vault 目前 Add 阶段**不调用任何 LLM**（零依赖规则记忆抽取），是否满足 "expected to use gpt-4o-mini during Add" 需要向主办方确认——字面是"若用则必须是它"还是"必须使用"，原文不明确。
3. **Reranker 不限**：这是开源组相对自由的组件，第二阶段可作为独立收益项评估。
4. 收费组件只在**显式启用**时生效：配置档未 `enabled` 的组件在启动时清空环境变量，避免"顺手"接上付费端点。

## 4. Coding Memory 赛道

| 项 | 内容 | 来源 |
|---|---|---|
| 正式计分基准 | CAMBench Coding：【原文】"150 个软件工程任务分别在 relevant 与 noisy 记忆条件下运行，共 300 次评测尝试" | rules |
| 参考目录 | SWEContextBench：【原文】"当前不作为 AML 代码赛道的正式计分基准" | rules |
| 评测契约版本 | `coding-v1` / `cambench-coding-relevant-noisy-300-v1` | 官方 README【原文】 |
| 任务构成 | 99 个缺陷修复 + 51 个功能增强 | 比赛页【转述】 |
| 噪声 | 4 档（低 / 中低 / 中高 / 高），覆盖全部 150 题 | 比赛页【转述】 |
| 规模 | 300 评测实例，约 1.8B token | 官方 README【原文】 |
| 评测方式 | 参赛方提供 Add / Search；AML 提供编码智能体与验证器；**智能体在一个任务内可多次调用 Search** | 官方 README【原文】 |
| 检索 | Search 默认 `top_k=100`，最多 1,000 条；回答上下文 128,000 token（预留 8,192 输出 + 2,048 安全，输入预算 117,760） | rules / 官方 README【原文】 |
| 写入分块 | 【原文】"Coding preserves repository/session trajectories"；单个请求最长 30 分钟 | rules |
| 重试 | 【原文】Add 对 408/409/425/429/500/502/503/504/524 重试，**最多 32 次请求尝试**，同一逻辑写入保持相同 `request_id` 与 payload；Search 对 408/425/429/5xx 有限指数退避，**Search 409 与其它永久 4xx 不重试**；429 尊重 `Retry-After`（上限 60 秒） | rules |
| 失败码 | 【原文】"Use 400 or 422 for invalid payloads, 401 for invalid credentials, and 403 for…" | rules |

对实现的要求【推断】：Add 必须严格幂等（平台会用同一 `request_id` + payload 重试最多 32 次）；Search 绝不能返回 409；返回条数不得超过 `top_k`（"excess items are a contract error"）；单个 Add 可能很大且耗时长。

## 5. 第二届成绩与目标线

Coding Memory 开源方法榜【原文，官方 README】：

| 名次 | 系统 | 分数 |
|---|---|---|
| 1 | InsightMem | 63.33% |
| 2 | Aranea-Agents Memory | 62.00% |
| 3 | ZfaiOpen | 61.00% |
| （闭源组） | MemoraX / atlas-harness / Mem-Pro | 68.00% / 63.00% / 62.67% |
| （商业组） | MemoraX | 68.00% |

第一届开源组有 8 个系统并列 52.67%【原文】。

- 目标"开源方法榜前三"在第二届对应 **≥ 61%**；官方 FAQ 明确不同周期分数不可直接比较【原文】，第三届难度未知，这里只作为量级参考。
- 开源组与商业组的差距（63% vs 68%）说明**模型预算不是唯一瓶颈**，检索与证据组装的质量本身有 5 个点左右的空间。
- 官方分数是端到端任务解决率；本项目的本地代理评测（`benchmarks/aml_bench/`）只测证据返回质量，两者**不可换算**。

## 6. 对家公开方案研究（只读公开 README，不复制实现）

### InsightMem（第二届开源冠军，MIT License）

README 自述的检索画像【原文摘要】：

- 逐条消息原样存储，**chunk 级**建索引（默认 320 token 一块、相邻重叠 40、单块上限 6,000 字符）；
- Search 融合**三路召回**：源 chunk BM25、代码扩展视图 BM25、稠密余弦相似度，用 RRF（k=60）融合，每路最多 200 个候选；
- **合并同一消息的相邻切片**（合并上限 4,000 字符，单条证据上限 12,000 字符），丢弃完全重复与"纯过程叙述"；
- 按相关性与**查询覆盖率**排序；检索结果确定性（同一库同一查询结果不随写入时间变化）；
- Embedding：DashScope `text-embedding-v4`，1024 维，批量 10、并发 4；库文件记录配置与 Embedding 身份指纹，不一致时拒绝启动；
- `user_id` 是唯一隔离边界；仅做 Add / Search，不生成答案。

许可：MIT（"This license applies to the original contributions in this repository"，第三方衍生成列在 NOTICE.md）。

### Aranea-Agents、ZfaiOpen

- Aranea-Agents 仓库在核实日返回 404，无法研究其方案或许可证；
- ZfaiOpen 未能取到 README / LICENSE。

**本项目不从上述仓库引入任何代码**；其公开描述只用于交叉验证方向。本项目的路线来自自身基线数据（见 `baseline-report.md`），与冠军方案在"chunk 级检索、独立稠密召回、多路 RRF、相邻证据合并、噪声过滤"上收敛，属于业界常见做法，不构成许可义务。

## 7. 风险与未决问题

| # | 事项 | 性质 | 处理 |
|---|---|---|---|
| R1 | 第三届规则未公布 | 不确定性 | 全部以第二届为暂定基准并显式标注；公布后复核 |
| R2 | "Add 阶段是否必须使用 gpt-4o-mini"不明确 | 合规 | 提交前向主办方确认；零 LLM 方案与 gpt-4o-mini 抽取方案都保留 |
| R3 | 官方 Coding 数据的语言、单条 Add 的体量与消息角色（是否有 `tool` 角色）未知 | 未知 | 契约层已对 `tool` / `system` 角色与大请求体做兼容；本地评测覆盖中英双语与超长消息 |
| R4 | 规模：约 1.8B token / 300 单元 | 工程风险 | 现有 Add 路径的扩展性是已知瓶颈（见基线报告 Q7），列入第二阶段 |
| R5 | full 每赛道最多 2 次 | 流程 | 用本地代理评测 + 官方 smoke 把问题挡在 full 之前 |
| R6 | 需公网稳定 endpoint（提交后至少 30 天） | 运维 | 独立 `cv-aml` 服务 + Dockerfile；不挂个人控制台 |
| R7 | 评测数据 30 天内删除 | 合规 | 独立竞赛 Vault，评测后整目录删除 |
| R8 | 第三方代码许可 | 合规 | 目前零第三方实现；若后续引入须核实许可证并在本文披露 |

## 8. 参考链接

- 官方仓库：https://github.com/AML-memory/agent-memory-leaderboard
- 比赛页：https://agentmemoryleaderboard.ai/competition/
- 规则：https://agentmemoryleaderboard.ai/rules
- API 指南：https://agentmemoryleaderboard.ai/api-guide
- Coding 开源榜：https://agentmemoryleaderboard.ai/leaderboard/academic/coding
- InsightMem：https://github.com/Kline-song/InsightMem （MIT）
