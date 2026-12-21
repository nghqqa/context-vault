# 第二阶段架构（phase2-architecture）

> 描述第二阶段结束时的真实实现。第一阶段架构见 `architecture.md`（已冻结，不改写）。规则基准仍为第二届（第三届规则未公布时
> 的暂定基准，2026-12-20 核对）。所有数字出自本地代理评测，不是官方成绩。终版配置与依据见 `phase2-ablation.md`。

## 1. 第二阶段改了什么、没改什么

| | 第一阶段 | 第二阶段 |
|---|---|---|
| AML 服务的检索结果 | 每个演进链一条 400 字符摘录 | 一条消息一条证据，带相邻上下文、按 Token 预算裁剪 |
| 候选来源 | 每个请求最多出一条 | 所有命中消息（不折叠、不按请求截断） |
| 长文本 | 固定 400 字符窗口，只围绕首个查询词 | 多区间截取，对齐行边界，折叠重复行，保留错误码 |
| Add 写入 | 每次 Add 全目录扫描 ×2、全量覆盖关系重算、3 个事务 4 个连接 | 追加单个快照、按槽位重算、1 个事务 1 个连接 |
| 倒排追加 | 每次追加重写整条 posting 表 | 主块 + 追加尾块，摊还常数 |
| 检索路径的写入 | 每条记忆命中提交一次 | 默认不写遥测；需要时一次批量提交 |
| 日常 CLI / MCP / 控制台检索 | `cv search` / `cv context` | **不变**（同一个 `search()` / `context()`，语义与排序不变） |
| 配置 | 环境变量 + 配置档 | 配置档可声明检索策略、证据参数、索引文本档 |

默认策略从 `legacy` 切到 `evidence` 只发生在 **AML 边界**（独立 `cv-aml` 服务、`cv serve` 的 `/aml/add` `/aml/search`、
以及直接调用 `AMLMemoryAdapter.search` 的 Python 代码）。产品的普通用户路径不经过 AML 适配器，不受影响。

## 2. 模块

```
tools/
├── cv_rank.py        排序原语: rank_blocks (新增稳定并列键 tie_key)、TextCaps、make_block_text、ColdRanker.block_hits
├── cv_index.py       VaultIndex: block_hits (消息级候选出口)、index_path (增量快路径)、term_tail (尾块 postings)、
│                     目录修改时间对账、去重账本常驻镜像
├── cv_retrieval.py   消息级候选 → Evidence (稳定 ID、来源时间、角色、绝对置信特征)；懒加载 materialize
├── cv_evidence.py    相邻扩展 / 合并去重 / 长文本截取 / 四级 Token 预算 / 记忆融合 / EvidenceConfig
├── cv_governance.py  可选: 证据标记与重排 (govern)、置信度与弃答 (abstain: off | observe | on)
├── cv_memory.py      按槽位增量重算覆盖关系、单快照抽取模式、(kind, content) 去重索引、两段式记忆检索
├── aml_protocol.py   唯一契约层 (新增非官方扩展字段 search.strategy)
├── aml_adapter.py    TenantRouter / AMLMemoryAdapter: 策略解析、单事务 Add、legacy 路径 (对照, 原样保留)
└── aml_profile.py    配置档: retrieval.strategy / retrieval.evidence / retrieval.index_text
```

导入关系保持无环（`tests/test_build_manifest.py::test_tools_import_dag_zero_cycles`）：
`cv_governance → cv_retrieval → cv_rank`，`cv_evidence → cv_retrieval, cv_memory`，`aml_adapter → 全部`，
`cv_evidence` 只在开关打开时才导入 `cv_governance`。

## 3. 检索数据流

```
query
  │ block_index_terms (代码感知分词: 标识符 / 子词 / 中文 bigram)
  ▼
VaultIndex.block_hits(query, pool)            块级角色加权 BM25, 每个 doc 一条, 不折叠演进链
  │  每条命中附: matched (命中的查询词项)、df (词项文档频率)
  │  并列按 (快照 ID, 块序号) 打破 —— 与 doc 编号无关, 增量写入 / 全量重建 / 冷回退同序
  ▼
cv_retrieval.message_candidates(load=False)    只凭索引信息建候选: 证据 ID、分数、置信特征
  │  特征是绝对量: 查询内容单元覆盖率 (宽松 / 严格)、代码符号覆盖率、命中词项相对区分度
  ▼
cv_evidence.search_evidence
  ├─ govern (可选, 默认关闭): 证据标记 + 固定乘数重排, 不删除任何证据; 先于记忆融合 (乘数按词法分标定)
  ├─ 记忆融合 (memory=boost, 可选): 规则记忆为自己的来源消息投票, 与 (治理后的) 位次做 RRF (不新增候选)
  ├─ abstain (可选): 置信度 + 规则判定; observe 只上报, on 才返回空数组
  ├─ 逐条 materialize (读快照) → 相邻扩展 → 合并去重 → 渲染 (长文本截取 + 单条预算)
  │  有总预算时, 预算一满立即停止, 不再为后面的候选读快照
  └─ 预算选择: 排序后的连续前缀; 首条就超总预算时以总预算为单条上限重渲染 (锚点 + 截取后的相邻上下文)
  ▼
aml_protocol.search_response                {"data":[{id, content, score, created_at}], query, total, trimmed}
```

三种策略共用一条代码路径与同一个响应结构，`strategy` 只决定从哪一步开始：

| 策略 | 行为 | 用途 |
|---|---|---|
| `legacy` | 第一阶段路径（`_search_legacy`，代码原样保留） | 对照 |
| `message` | 一条消息一条，整条正文，不扩展相邻 | 消融 B1 |
| `evidence` | 消息级 + 相邻组装 + 合并去重 + 预算 | 默认 |

`strategy` 的解析顺序：请求体 `search.strategy`（非官方扩展字段，非法值 422）> 服务默认（`CV_AML_STRATEGY` 或配置档
`retrieval.strategy`）> `evidence`。

## 4. 证据组装规则（全部是确定性规则）

**相邻扩展**（`_expand_range`），以命中消息为锚：

| 锚的角色 | 向前 | 向后 |
|---|---|---|
| 用户提问 | — | 到下一条用户提问为止：最多 `answer_blocks`(2) 条 assistant 回答，其间的 tool 回显、紧随的验证输出与那句验证结论一并带上；总数 ≤ `neighbors`(6) |
| assistant | 回看 ≤ `lookback`(3) 个块，遇到本轮提问即停并带上 | 紧随的 tool 输出与下一条 assistant（验证 / 结论），不跨到下一条提问 |
| tool 回显 | 发起这次调用的 assistant 说明 | 最多 `answer_blocks` 条 assistant 解读与其间的 tool 输出 |

**合并去重**：相邻或重叠的命中区间合并为一条，锚是合并后排序最靠前的消息；已经返回过的块不再出现；正文完全相同的块只出一次。

**长文本**（`fit_text`）：装得下原样返回；装不下时先折叠连续的近似重复行（只有数字 / 地址不同的行），**末尾若干行（至多
25% 预算）先保留**——长工具回显的最终结果、修复后的验证、堆栈的最后一行都在末尾，而且往往不含查询词；其余预算按「查询命中 +
报错信号行」权重最大的区间截取（首个区间至多占 60%，未覆盖的查询词用剩余预算补区间，最多 3 个；命中都已覆盖时剩余预算全部
还给首个区间），区间对齐行边界；单行长文本在命中附近按空白 / 分隔符截断，不切断标识符。

**Token 预算**（全部是估算值：`cv_retrieval.estimate_tokens`，与 `cv_core.estimate_text_tokens` 逐字符等价，不是任何官方
tokenizer 的精确计数）：

| 预算 | 含义 | 默认 |
|---|---|---|
| `item_budget` | 单条证据总量（锚 + 相邻）的硬上限 | 1024 |
| `context_budget` | 锚点必须让给相邻上下文的份额；锚点用不完的那一份也让给上下文（一句用户提问只占几十 token，证据在它后面的长工具回显里）。不超过 256 token 的 user / assistant 结论块整块带入、只受 `item_budget` 约束 | 512 |
| `session_budget` | 单会话软上限：超出后该会话的后续证据只保留锚点 | 0（不限） |
| `total_budget` | 单次响应总预算（请求里的 `budget_tokens` 可覆盖） | 0（不限） |

## 5. 写入数据流

见 `ingestion-performance.md`（含优化前后的调用链与分阶段耗时）。

## 6. 配置

| 层 | 来源 | 说明 |
|---|---|---|
| 请求 | `search.strategy`、`search.budget_tokens` | 非官方扩展字段；官方流量不带 |
| 环境 | `CV_AML_STRATEGY`、`CV_AML_EVIDENCE_<字段名大写>` | 服务级默认；Linux 上环境变量名区分大小写 |
| 配置档 | `competition/aml/profiles/*.json` 的 `retrieval.strategy / evidence / index_text` | 启动时由 `aml_profile` 解析写进环境变量；运行环境里已显式设置的值优先于配置档 |

`EvidenceConfig.resolve(overrides, environ)` 是唯一解析入口，校验枚举与范围，非法值启动即报错。

## 7. 兼容性与数据

- **默认索引配置指纹不变**：`TextCaps` 与自定义块文本函数只在非默认时才进 `VaultIndex` 的配置指纹，不会因为「多了两个可选项」
  而让老用户的索引被判成配置变更。但布局版本升了（下一条），所以升级后首次打开仍会重建一次。
- **索引布局升级 6 → 7**（`INDEX_VER`）：`term_tail` 表。旧布局的索引文件在首次打开时从快照重建（派生数据，可 100% 重建）。
- **`memory_items` 新增索引** `(kind, content)`：`ensure_memory_schema` 用 `CREATE INDEX IF NOT EXISTS` 增量补上，旧库无需迁移。
- **快照只读铁律不变**：所有新增状态都是派生的（`search_index.db`、`memory_items`、`aml_requests` 之外没有任何新表）。
- **幂等性 / 多租户隔离 / 同步语义不变**：返回 200 时索引、记忆与幂等账本已在同一事务里持久化。
- **行为变化（有意）**：索引写不进去时 Add 返回 503 而不是 200；AML 证据路径的记忆检索不再逐条写 `hits` 遥测
  （`track_hits=False`；其它调用方默认值不变，仍然记遥测）。

## 8. 验证

| 层 | 手段 |
|---|---|
| 内核 | `tests/test_block_hits.py`、`tests/test_index_fast_path.py`：消息级候选、稳定并列、冷热一致、尾块、快路径回退 |
| 证据引擎 | `tests/test_cv_evidence.py`：稳定 ID、多消息 / 多会话、相邻规则、长文本截取、四级预算、记忆三种用法 |
| 治理 / 弃答 | `tests/test_cv_governance.py` |
| 契约 | `tests/test_aml_evidence.py`（真实回环 HTTP：策略字段、重启 / 重建后 ID 不变、HTTP 与 Python API 一致、RRF 顺序回归） |
| 写入 | `tests/test_ingestion_incremental.py`：快慢路径租户状态逐一相同、增量 ≡ 全量覆盖重放、503 与恢复、中断后重试 |
| 评测 | `tests/test_aml_bench.py`、`tests/test_aml_bench_v2.py` |

## 9. 已知限制

1. **完全相同的块跨快照重复时只索引一份**，归属 = 链走序里最先出现的快照。第一阶段增量路径把归属记给先到的快照，
   全量重建 / 冷回退记给链走序最前的那个，所以这种块的证据 ID 在重建后会变（规模测试 `rebuild_equal` 只有 6/8 ~ 8/8）。
   第二阶段已修：增量写入在 staging 阶段按链走序决定归属（`VaultIndex._dup_collector` / `_chain_rank`），迁移并入同一提交事务
   （`_commit_staging`，与 arrays 快照同事务落盘），
   热、冷、立即重启、强制重建、删库重开五处一致。两点仍然成立：(a) 修复之前建好的索引库保留原来的归属，直到下一次全量重建；
   (b) 解析失败的文件如果恰好是另一个快照的父快照，全量重建仍把它算进链结构而冷回退不算（第一阶段即如此，增量路径与冷回退一致）。
2. **记忆检索仍是全表扫描**：先取窄列在 Python 计分再按主键取回胜出行。小库 10–20 ms；1 万快照的服务默认配置（含记忆投票）
   Search 310 ms，关掉记忆投票 95 ms（`ingestion-performance.md` §4.4.1）。竞赛档 `memory=off`；产品默认若保留 `boost`，需要把
   `memory_search_api` 倒排化。
3. **`legacy` 路径每次检索要读每个命中快照的文件**才能生成摘录（返回 100 条就要解析 100 个文件；1 万快照 304.5 ms）。它是对照路径，未优化。
4. **弃答在词法特征下没有可用工作点**，治理重排与记忆投票在 500 会话规模上都会压掉真证据（`phase2-ablation.md` §6、§8），三者默认关闭、
   竞赛档不用。
5. `cv_semantic` 的两个结构性问题未动：向量只表示目录 + 首条用户消息；稠密路径只在词法候选非空时运行、没有独立召回。
   第二阶段只修了「融合顺序被最终排序覆盖」这一处逻辑错误（`f217b45`），没有可用的 Embedding 服务，不声称语义质量提升。
6. 写侧常驻内存（去重镜像、归属表、链排名）随已索引块数线性：峰值 RSS 从 100 快照的 127 MiB 到 1 万快照的 215 MiB（含 SQLite 缓存）。
