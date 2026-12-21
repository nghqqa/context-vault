# AML 竞赛架构（architecture）

> 描述**第一阶段结束时**的真实实现。算法不足与第二阶段改造见 `baseline-report.md` 与 `roadmap.md`。

## 1. 设计原则

Context Vault 首先是正式开源产品，其次才是参赛系统。本阶段所有改动都遵守：

| 原则 | 落地方式 |
|---|---|
| 本地优先、零第三方依赖 | 契约层 / 适配器 / 配置档 / 评测工具链只用标准库 |
| 不可变快照 + 可重建派生索引 | AML 写入仍是内容寻址的 `context-snapshot/0.1`；索引、记忆表、幂等账本都是派生数据 |
| 兼容既有 CLI / MCP / Web / 桌面端 | 只改 AML 边界；Python API 签名与返回结构不变；`cv serve` 路由表不变 |
| 默认模式与竞赛模式隔离 | 竞赛走独立服务 + 独立 Vault + 配置档；个人主库对 AML 流量零污染 |
| 可选语义增强 | dense / LLM / reranker 全部显式开关，默认关闭，未启用的组件启动时清空环境变量 |
| 真实可追溯的记忆证据 | 每条返回证据有稳定 `id`（快照 + 块序号 / 内容哈希）与来源时间 |
| 不针对评测做特判 | 引擎代码不得出现评测标识（`tests/test_aml_bench.py` 守卫）；查询、标注与写入流分离 |

## 2. 组件

```
                 ┌──────────────────────── competition/aml ────────────────────────┐
                 │ profiles/local.json  profiles/coding.json   deployment/smoke_check.py │
                 └───────────────┬──────────────────────────────────────┬───────────────┘
                                 │ --profile                            │ 提交前预检 (HTTP)
                                 ▼                                      ▼
   评测平台 / 编码智能体 ──HTTP──► cv-aml 独立服务 (tools/aml_adapter.py)          运行中的端点
                                   │  add_via_http / search_via_http
                                   ▼
                 tools/aml_protocol.py  ← 唯一契约实现 (校验 / 映射 / 错误体 / 鉴权 / HTTP 原语)
                                   ▲
                 cv serve /aml/add /aml/search ──┘  (同一套编排, 仅本机)

                 tools/aml_profile.py  配置档加载与运行时解析 (隔离硬规则 / 显式开关)
```

| 模块 | 职责 |
|---|---|
| `aml_protocol.py` | `validate_add_request` / `validate_search_request`（必填严格校验 → 422）、`add_response` / `search_response`（官方字段映射）、`error_body` / `ContractError`、`check_add_response` / `check_search_response`（官方验收口径复核）、`read_json_body` / `check_auth` / `send_json` / `lingering_close` |
| `aml_adapter.py` | `TenantRouter`（按 `user_id` 隔离 + LRU）、`AMLMemoryAdapter`（add / search）、`add_via_http` / `search_via_http`、`build_aml_server` / `serve_aml`、CLI |
| `aml_profile.py` | 配置档校验（禁止内嵌密钥、未实现组件不得启用）、`resolve_runtime`（CLI > 环境变量 > 配置档 > 默认） |
| `cv_server_assets.py` / `cv_server_common.py` | `cv serve` 侧的两个路由改为调用共用编排；路由器懒初始化加锁 |
| `cv_index.py` / `cv_rank.py` | `context()` 结果增量附带块级 `ts`（冷热两条路径同步） |
| `competition/aml/` | 配置档、预检脚本、README（规则版本声明、隔离规则、合规事项） |
| `benchmarks/aml_bench/` | 本地代理评测：语料、指标、运行器、诊断实验 |
| `docs/aml/` | 研发文档 |

## 3. 请求流

### Add

1. 鉴权（三种官方方式）→ 路由判断（未知路径不读包、不建租户）→ 读取请求体（容量上限、排空保护）。
2. `validate_add_request`：三个 ID、`messages`、可选 `timestamp` 逐项校验，收集**全部**错误后一次性返回 422。
3. `TenantRouter.for_user(user_id)`：`user_id` → 安全目录名（`<前缀40>_<sha256前8>`），租户 Vault 位于 `<根>/tenants/<名>/`。
4. `AMLMemoryAdapter.add`：消息 → 块（保序、保角色、块级 `ts`）→ 可选脱敏 → payload 指纹（含时间戳）→ 查幂等账本 `aml_requests`（相同 → 重放；不同 → 409）→ 写不可变快照 `snapshots/cv_<hash>.json` → 登记 `snapshots` 表 → **同步** `VaultIndex.rebuild()`（纯新增走增量）→ **同步** 规则记忆抽取 `extract_memories_incremental` → 落账本。
5. `add_response` 映射为官方四字段后返回 200——此时数据已可检索。

### Search

1. 鉴权、读包、`validate_search_request`（`query` / `user_id` / `top_k` 必填，`top_k` 收敛到 ≤ 1000）。
2. 路由到租户适配器，`AMLMemoryAdapter.search`：
   - **记忆路**：`memory_search_api`（规则记忆表上的子串计数打分，默认只取 active，最多 50 条）；
   - **快照路**：`VaultIndex.context()`（块级角色加权 BM25 → 快照聚合 → 演进链折叠 → 时间衰减 → 每链一条 400 字符摘录）；
   - 可选 dense：`DenseProvider` 可用时在 BM25 候选上做 RRF 重排（本阶段默认关闭）；
   - 两路分数各自归一化后合并排序 → 去重（内容前 160 字符）→ 截断到 `top_k` → 可选 token 预算裁剪。
3. `search_response`：`results` → `data[]`，附 `id` / `created_at`，丢弃空内容条目。

## 4. 数据布局（竞赛 Vault）

```
<独立根目录>/                      # 配置档 isolation.vault_dir (默认 competition/aml/work/vault-coding)
└── tenants/
    └── <safe>_<hash8>/            # 每个 user_id 一个
        ├── snapshots/cv_*.json    # 不可变快照 (一次 Add 一个)
        ├── vault.db               # snapshots / memory_items / memory_extracted / aml_requests
        ├── search_index.db        # 倒排索引 (派生, 可 100% 重建)
        └── embeddings.db          # 可选向量缓存 (仅启用 dense 时)
```

- 根目录若已存在 `vault.db`（真实 Vault）则拒绝启动；指向个人默认 Vault 也拒绝。
- 评测结束后删除整个根目录即满足官方"30 天内删除"的要求。
- 访问日志（stderr）与错误体都不含 `user_id` / `request_id` / 消息正文 / 密钥。

## 5. 配置档

`cv-aml --serve --profile competition/aml/profiles/{local,coding}.json`：声明独立 Vault、鉴权策略、容量、以及 Embedding / LLM / Reranker 的环境变量名与启用状态。解析顺序 CLI > 环境变量 > 配置档 > 内置默认；启动打印生效配置与每个组件的 启用 / 关闭 / 未实现 状态。硬规则见 `competition/aml/README.md`。

## 6. 扩展点（第二阶段可用的接缝）

| 扩展点 | 现状 | 接缝 |
|---|---|---|
| 稠密召回 | 仅候选重排，无独立召回 | `cv_semantic.DenseProvider`（OpenAI 兼容）+ `hybrid_search`；需要新的"块级向量 + 独立召回"通路 |
| 记忆抽取 | 零依赖规则引擎 v2（中英标记词） | `CV_MEMORY_ENGINE=module:Class` 协议（`extract(env)` / `search(vault, query, limit)`） |
| LLM 抽取 / 查询改写 | 未实现 | 配置已预留（`gpt-4o-mini` 规则）；需在 Add 流程接入并保证同步语义 |
| Reranker | 未实现 | 规则不限模型；可在融合之后、截断之前接入 |
| 证据组装 | 每链一条 400 字符摘录 | `cv_rank.context_results` 是唯一样本出口 |

## 7. 已知限制（均有基线报告中的实测证据）

1. 每个 Add 请求最多返回一条 400 字符摘录；同一请求里的其它证据不可见。
2. 索引只覆盖叙述块前 180 词、工具块前 500 字符；长消息后部的证据无法被词法召回。
3. dense 向量只表示"目录 + 首条用户消息前 400 字符"，对后续解决方案不可见，且无独立召回。
4. 适配器最终按归一化原始分重排，RRF 的顺序被覆盖。
5. Add 延迟随租户规模增长（全目录扫描 + 全量覆盖关系重算）。
6. 规则记忆抽取对英文工程会话覆盖有限。

## 8. 验证矩阵

| 层 | 手段 |
|---|---|
| 协议 | `tests/test_aml_contract.py`：真实回环 HTTP、两个入口一致性、重启 / 并发 / 鉴权 / 超长消息 |
| 配置档 | `tests/test_aml_profile.py`：无密钥、隔离硬规则、显式开关、真实进程启动 |
| 评测工具链 | `tests/test_aml_bench.py`：确定性、防泄漏、指标口径、校验器、运行器冒烟、引擎无评测标识守卫 |
| 回归 | 既有全部测试（CLI / MCP / HTTP / 冷热一致性） |
| 基线 | `python benchmarks/aml_bench/run_bench.py --diagnostics` |
| 部署预检 | `competition/aml/deployment/smoke_check.py`；`Dockerfile.aml`（本阶段未构建，守护进程未运行） |
