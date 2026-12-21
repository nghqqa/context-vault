# AML Add / Search 契约与 Context Vault 实现（api-contract）

> 契约依据：[官方 API Guide](https://agentmemoryleaderboard.ai/api-guide) 同步 Add / Search 规范，2026-12-20 逐字核对；规则条款取自 [rules](https://agentmemoryleaderboard.ai/rules)（第二届，第三届未公布）。
> 实现位置：`tools/aml_protocol.py`（唯一契约实现）、`tools/aml_adapter.py`（编排与存储）。独立 `cv-aml` 服务与 `cv serve` 的 `/aml/add`、`/aml/search` 共用同一份逻辑。

## 1. Add

### 请求（必填字段严格校验）

```json
{
  "request_id": "eval:run1:chunk0",
  "user_id": "eval:run1:user1",
  "session_id": "eval:run1:session1",
  "messages": [
    {"role": "user", "timestamp": 1704067200000, "content": "The parser fails on escaped paths."}
  ]
}
```

| 字段 | 官方要求 | 本实现 |
|---|---|---|
| `request_id` | 必填，唯一；响应原样回显 | 非空白字符串 ≤ 1024 字符；**逐字节回显**（不 strip）。缺省时兼容 `Idempotency-Key` / `X-Idempotency-Key` 请求头（非官方扩展） |
| `messages` | 必填有序数组；每条含 `role` 与非空 `content`；`timestamp` 可选（Unix 毫秒） | 数组非空；每条必须是对象；`role` 非空字符串（原样保留，规范化为小写）；`content` 非空字符串（兼容多模态分块数组，但展平后必须有文本）；`timestamp` 接受整数 / 整数值浮点 / 数字字符串，其余 422 |
| `user_id` | 必填；Search 唯一的检索范围标识 | 非空白字符串；**原样存储、精确匹配**（大小写、首尾空格都视为不同租户） |
| `session_id` | 必填；只用于组织来源，**不是** Search 过滤条件 | 非空白字符串；写入快照的 `capture.source_session_id`，不参与检索过滤 |

未知字段被忽略（兼容旧契约里的 `metadata` / `app_id` / `agent_id` / `async_mode`）。Context Vault 私有扩展字段（`project` / `cwd` / `agent` / `parent_snapshot` / `extract_memory` / `redact`）继续接受，类型不合法返回 422。

### 成功响应（HTTP 200，写入完成且立即可检索之后才返回）

```json
{"success": true, "request_id": "eval:run1:chunk0", "user_id": "eval:run1:user1", "session_id": "eval:run1:session1"}
```

另带向后兼容附加字段：`snapshot_id`、`blocks`、`memories_extracted`、`idempotent_replay`。官方只读取 `success` 与三个 ID；不返回 202 / task ID / 轮询地址。

### 幂等与冲突

| 情形 | 行为 |
|---|---|
| 相同 `request_id` + 相同 payload | 200，重放首次结果，`idempotent_replay: true`，不产生第二个快照；**跨服务重启保持**（账本落 SQLite 表 `aml_requests`） |
| 相同 `request_id` + 不同 payload | **409**，`{"error", "detail": {"reason"}}`；原始数据不受影响 |
| 并发相同请求 | 租户内串行 + 主键冲突裁决：恰好 1 次真实写入，其余重放 |
| 并发冲突请求 | 恰好 1 个 200，其余 409 |
| 不同 `user_id` 复用同一 `request_id` | 互不影响（账本按租户隔离） |

payload 指纹覆盖消息顺序、角色、时间戳、会话与全部元数据；只有时间戳不同也算不同 payload。官方平台对 Add 的 409 会以相同 `request_id` + payload 重试（最多 32 次）——重试命中的是幂等重放路径，返回 200。

### 消息保真

快照不可变，块顺序 = 消息顺序；角色保留（`tool` → `tool_result` 块，其余 → `text` 块）；带 `timestamp` 的消息在块上落 `ts`（UTC ISO），记忆引擎据此取真实事件时间，Search 的 `created_at` 也回溯到它。

## 2. Search

### 请求

```json
{"query": "How was the parser failure fixed?", "user_id": "eval:run1:user1", "top_k": 100, "options": ["A. …", "B. …"]}
```

| 字段 | 官方要求 | 本实现 |
|---|---|---|
| `query` | 必填，按原文检索 | 非空白字符串；空 / 纯空白 → 422 |
| `user_id` | 必填，只能在该 `user_id` 的记忆范围内检索 | 必填；缺失 → 422（**不再回落到共享主库**） |
| `top_k` | 必填；返回条数不得超过 | 必须是整数且 ≥ 1；字符串 / 布尔 / 非整数浮点 → 422；大于官方上限 1000 时收敛到 1000 |
| `options` | 可选字符串数组（选择题候选项） | 校验类型，本阶段不参与排序 |

### 响应

```json
{"data": [{"id": "cv_1a2b3c4d5e6f7a8b:b0", "content": "…", "score": 1.0, "created_at": "2024-01-01T00:00:00Z"}]}
```

- `data` 必为数组，按相关性降序；无结果 `{"data": []}`（不是 `items` 包装，也不是顶层数组）。
- 每条必有非空 `id` 与非空 `content`——官方规定任一条目缺这两者整阶段失败，所以边界层直接丢弃空内容条目。
- `id` 稳定：快照摘录 = `快照ID:块序号`（快照不可变）；记忆条目 = `mem_<内容哈希>`（派生表重建后不变）。
- `created_at`：UTC ISO-8601（`…Z`），优先取消息来源时间，缺失时取持久化时间。
- `score`：归一化到 (0, 1]，越大越相关；有限数值。
- 附加字段（官方忽略）：顶层 `query` / `total` / `trimmed`，条目内 `source` / `sid` / `metadata`（含块序号，便于出处回溯）。

## 3. 鉴权、健康检查与错误

| 项 | 官方 | 本实现 |
|---|---|---|
| 鉴权 | `Token` / `Bearer` / `X-Api-Key`；`none` 仅限公开 smoke | 三种都支持，常量时间比较；未配置 token 时放行并在启动行标注 `OFF (smoke only)` |
| Health | 免鉴权 GET，任意 2xx 即健康；未单独配置时检查 Add 同源的 `/health` | `GET /health` → 200（含契约版本、规则基准、鉴权状态）；`HEAD /health` 同样 200 |
| 字段校验失败 | 400 / 422，结构化明细 | **422** + `detail.errors[]`（字段位置 `loc` + `msg`） |
| 无法解析 | 400 | 400（非 JSON、非对象、Content-Length 非法） |
| 超限 | 清晰的 4xx | **413**，先排空请求体再应答（排不空则半关闭排空），客户端稳定收到状态码而不是连接重置 |
| 鉴权失败 | 401 | 401，响应体不回显 token，且不创建租户目录 |
| 冲突 | 409（Add 重试、Search 不重试） | 409 仅用于 Add 的 `request_id` 冲突 |
| 存储暂不可用 | 5xx 可重试 | 503（SQLite 锁等瞬时错误） |
| 内部错误 | 5xx 可重试 | 500，统一 `{"error": "internal error", "detail": {...}}`，栈只进服务端日志 |
| 读超时 | — | 客户端停发 → 408；空闲 keep-alive 300 秒后线程回收 |

统一错误体：`{"error": "<可读原因>", "detail": {"reason": "<同上>", "errors": [{"loc": [...], "msg": "..."}]}}`，不含密钥与消息正文。访问日志每请求一行，只记录方法、路径、状态、耗时、字节数与**租户哈希**（不落 `user_id` / `request_id` / 内容）。

## 4. 运行可靠性

| 关注点 | 实现 |
|---|---|
| 请求体容量 | 默认 64 MiB（`CV_AML_MAX_BODY_MB` / `--max-body-mb`，范围 1–1024）；不取消保护 |
| 长轨迹 | 已实测 3 MiB 单条消息 Add + 即时检索；索引对叙述块只取前 180 词、工具块前 500 字符（检索质量影响见基线报告） |
| 传输编码 | Content-Length 与 chunked 都支持 |
| SQLite 并发 | 租户内 Add 串行（RLock），跨租户并行；WAL + busy timeout；锁冲突 → 503 |
| 租户生命周期 | `TenantRouter` LRU（默认 64，`CV_AML_MAX_TENANTS` 可调），淘汰时等在途写入完成后关闭，下次访问自动重开（从磁盘加载索引） |
| 重启恢复 | 幂等账本、快照、索引、记忆表全部落盘；重启后重放 / 冲突检测 / 结果 ID 均保持（契约测试覆盖） |
| 日志脱敏 | 见 §3；`CV_AML_LOG_LEVEL=WARNING` 可关闭逐请求日志 |

## 5. 两个 HTTP 入口与 Python API

| 入口 | 地址 | 鉴权 | 用途 |
|---|---|---|---|
| 独立服务 | `POST /add`、`POST /search`、`GET /health` | Token / Bearer / X-Api-Key | 评测与对外接入（可容器化、可绑 0.0.0.0） |
| `cv serve` 挂载 | `POST /aml/add`、`POST /aml/search` | 控制台 `X-Vault-Token`，且只绑回环 + Host 校验 | 本机验证；**不要暴露到公网** |

两个入口经 `add_via_http` / `search_via_http` 走同一套校验、映射与错误码；契约测试对同一串请求比对两个入口的官方字段视图完全一致。

Python API `AMLMemoryAdapter.add(messages, *, session_id, request_id, …)` / `.search(query, *, top_k, budget_tokens, include_memories, include_history)` 签名与返回结构不变（结果条目增量附带 `id` / `created_at`）；`TenantRouter.for_user(user_id)` 负责租户路由。

### 相对旧版本的兼容性变更

| 变更 | 旧行为 | 新行为 | 原因 |
|---|---|---|---|
| Add 响应 | `{"snapshot_id", …}` | 官方四字段 + 附加字段 | 官方要求 `success` 与三个 ID |
| Search 响应 | `{"results": [...]}` | `{"data": [...]}` | 官方要求数组名为 `data` |
| 条目 `id` | 无 | 稳定非空 | 官方必填 |
| `user_id` 缺失 | 落到共享主库（可读个人 Vault） | 422 | 隔离 + 官方必填 |
| `request_id` / `session_id` / `top_k` 缺失 | 有默认值 | 422 | 官方必填 |
| 校验失败状态码 | 400 | 422（无法解析仍 400） | 对齐官方"400 / 422 接口格式错误" |
| `Token` 鉴权头 | 不支持 | 支持 | 官方三种方式 |
| 独立服务 Vault | 可指向个人 Vault | 已存在的真实 Vault 拒绝启动 | 评测数据不得污染日常 Vault |

## 6. 官方契约测试映射

`tests/test_aml_contract.py`（真实回环 HTTP，按官方验收口径复核）与 `tests/test_aml_profile.py`：

| 要求 | 测试 |
|---|---|
| 正常 Add | `test_add_returns_official_success_and_echoes_ids_exactly`、`…_even_with_odd_characters` |
| 正常 Search | `test_search_returns_data_array_ranked_by_relevance`、`test_search_accepts_optional_options_field` |
| 空检索 | `test_search_with_no_memory_returns_empty_data_array`、`test_search_for_unmatched_query_…` |
| 即时可见性 | `test_added_memory_is_searchable_immediately_after_add_returns` |
| 必填字段缺失 | `test_add_missing_required_field_is_422_…`、`test_search_missing_required_field_is_422` |
| 非法字段类型 | `test_add_invalid_field_types_are_422`、`test_search_invalid_top_k_is_422`、`test_search_invalid_field_types_are_422`、`test_malformed_json_and_non_object_bodies_are_400` |
| 多用户隔离 | `test_search_is_isolated_by_exact_user_id`、`test_same_request_id_under_different_users_is_independent` |
| 跨会话检索 | `test_search_spans_sessions_and_session_id_is_not_a_filter` |
| 重复请求 / 冲突请求 | `test_same_request_id_and_payload_replays_idempotently`、`test_same_request_id_with_different_payload_is_409` |
| 并发请求 | `test_concurrent_distinct_adds_…`、`…_identical_requests_…`、`…_conflicting_requests_…`、`…_adds_and_searches_…` |
| 重启恢复 | `test_restart_preserves_idempotency_conflict_detection_and_stable_ids` |
| 鉴权 | `test_health_is_public_and_add_search_accept_token_bearer_and_api_key`、`test_unauthorized_request_creates_no_tenant` |
| 超长代码消息 | `test_multi_megabyte_code_message_is_accepted_and_searchable`、`test_body_over_configured_limit_is_413_…`、`test_chunked_transfer_encoding_is_accepted` |
| top_k 边界 | `test_top_k_bounds_are_respected` |
| 稳定证据 ID | `test_evidence_ids_are_stable_and_unique` |
| 两个入口一致性 | `test_cv_serve_mount_matches_standalone_service`、`test_cv_serve_mount_requires_its_own_token_…` |
| 消息保真 | `test_add_preserves_message_order_role_and_timestamp` |
| 配置档隔离 | `tests/test_aml_profile.py`（无密钥、独立 Vault、显式开关、真实进程启动） |

提交前可对运行中的端点做官方口径预检：`python competition/aml/deployment/smoke_check.py --url http://127.0.0.1:8794 --scheme token`。
