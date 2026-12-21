# AML 竞赛配置（`competition/aml`）

Context Vault 参加 Agent Memory Challenge（AML）Coding Memory 赛道时使用的**独立配置与部署物料**。
Context Vault 首先是正式开源产品；本目录只把"竞赛怎么跑"声明出来，不给日常使用引入任何行为变化。

> **规则版本**：第三届规则截至 2026-12-20 尚未公布。本目录以**第二届**（2026-09-20 开赛、11-19 放榜）为暂定开发基准：
> 开源方法榜要求 Embedding 使用 `text-embedding-v4`、LLM 组件使用 `gpt-4o-mini`，Reranker 不限。
> 第三届规则公布后须重新核对 `profiles/*.json` 的 `rules_baseline` 与各 `rules_required_model` 字段。

## 两种配置档

| | `profiles/local.json` | `profiles/coding.json` |
|---|---|---|
| 定位 | 离线基线（第二阶段配置） | Coding Memory 竞赛档 |
| 第三方依赖 / 外部 API | 无 / 不连接 | 无 / 默认不连接 |
| 检索 | 消息级证据路径：代码感知角色加权 BM25 → 按对话轮次组装相邻证据 → 合并去重 → Token 预算裁剪（单次响应 2048 token） | 同左 |
| 规则记忆投票 / 治理重排 / 弃答 | 关闭（可选开关） | 关闭（可选开关） |
| Vault | `work/vault-local`（独立） | `work/vault-coding`（独立） |
| 监听 | `127.0.0.1:8793` | `127.0.0.1:8794` |
| 鉴权 | 可选（设了 `CV_AML_TOKEN` 即生效） | **强制**（缺失拒绝启动） |
| 请求体上限 / 租户 LRU | 64 MiB / 64 | 64 MiB / 128 |
| Embedding / LLM / Reranker | 关闭（环境里设了也不接） | 默认关闭；仅预留环境变量名 |

两档共用同一份代码（`tools/aml_adapter.py` + `tools/aml_protocol.py`），差别只在配置档。

## 第二阶段（竞赛就绪）之后的检索配置

两档的检索配置相同，取值依据是 `docs/aml/phase2-ablation.md` 里的 dev 与规模套件实验：

| 开关 | 取值 | 依据 |
|---|---|---|
| `retrieval.strategy` | `evidence` | V1 dev：R@10 34.7（第一阶段路径）→ 98.7；完整证据率 8.0 → 97.3 |
| `retrieval.evidence.total_budget` | 2048 | V1 / V2 dev 上与不设总预算同分（最长单元 2017 token）；规模套件 500 会话时不设上限会返回 28,541 token |
| `retrieval.evidence.memory` | `off` | 规则记忆投票在 500 会话规模上把 MRR 从 85.4 压到 72.9，并让「同一种报错出现在两个模块」的任务丢证据 |
| `retrieval.evidence.govern` | `off` | 治理重排在小语料上 MRR +0.3 ~ +0.6，在 500 会话规模上 R@10 −12.5、检索延迟 ×10 |
| `retrieval.evidence.abstain` | `off` | 词法置信特征上没有「零误拒」的工作点（见 phase2-ablation） |
| `retrieval.index_text` | `default` | 全文索引档在 V1 / V2 dev 上没有可测增益 |

请求里的 `strategy` / `budget_tokens` 仍可逐次覆盖（非官方扩展字段）。第一阶段的 `legacy` 路径原样保留，作为对照。

## 启动

```bash
# 离线基线档 (仓库根目录执行)
python tools/aml_adapter.py --serve --profile competition/aml/profiles/local.json --port 8793

# 竞赛档: 凭据只经环境变量注入, 启动报告不回显密钥
export CV_AML_TOKEN='<memory-system-key>'     # Windows PowerShell: $env:CV_AML_TOKEN = '...'
python tools/aml_adapter.py --serve --profile competition/aml/profiles/coding.json

# 提交前按官方口径预检 (探针消息即时生成, 不调用官方平台、不上传本地数据)
python competition/aml/deployment/smoke_check.py --url http://127.0.0.1:8794 --scheme token
```

启动时打印生效配置：配置档与规则基准、Vault 路径、监听地址、鉴权状态、容量、每个可选组件的**启用 / 关闭 / 未实现**状态。

## 隔离硬规则

1. **独立 Vault**：配置档的 `isolation.vault_dir` 相对工作目录（默认 `<本目录>/work`，可用 `--workdir` 或 `CV_AML_WORKDIR` 覆盖，已加入 `.gitignore`）。
2. **拒绝个人 Vault**：Vault 指向个人默认 Vault，或目录里已存在 `vault.db`（真实 Vault）→ 拒绝启动。确属有意共享须显式 `--allow-shared-vault`。
3. **不自动启用收费 API**：配置档未声明 `enabled: true` 的组件，启动时清空进程内对应环境变量（`CV_EMBEDDINGS_*` / `CV_LLM_*`）。即便 shell 里为了日常使用配置了语义端点，竞赛服务也不会"顺手"接上。
4. **启用即必须可用**：声明启用 dense 但未提供环境变量 → 拒绝启动，不会静默降级成纯词法检索后上报成绩。
5. **不挂日常控制台**：`cv serve` 只绑定回环地址并做 Host 校验，评测流量走独立服务；不要用反向代理把个人控制台的 `/aml/*` 暴露到公网。

## 可选语义组件（预留）

| 组件 | 规则（第二届） | 实现状态 | 启用方式 |
|---|---|---|---|
| Embedding | 必须 `text-embedding-v4` | **部分**：仅在 BM25 候选池上做 RRF 重排，无独立稠密召回 | 配置档 `retrieval.dense.enabled: true` + `CV_AML_EMBED_URL` / `CV_AML_EMBED_MODEL` / `CV_AML_EMBED_KEY` |
| LLM | 必须 `gpt-4o-mini` | **未实现**（Add 时不调用任何 LLM；规则记忆抽取为零依赖规则引擎） | 声明 `enabled` 会被拒绝启动 |
| Reranker | 不限 | **未实现** | 同上 |

实际生效的组件清单以配置档的 `components.implemented` / `components.not_implemented` 与启动报告为准。

## Docker

```bash
docker build -f Dockerfile.aml -t context-vault-aml .
docker run -p 8000:8000 -e CV_AML_TOKEN="$CV_AML_TOKEN" -v aml-vault:/data/aml context-vault-aml
```

镜像内置 `coding` 配置档：监听 `0.0.0.0:8000`，评测数据只落独立卷 `/data/aml/vault-coding`。**不要把个人 `vault/` 挂进容器**。

## 数据保留与合规

官方规则要求评测数据只用于当次任务、不得用于训练 / 微调 / 数据集重建，并在任务结束后 30 天内删除。评测结束后清理：

```bash
rm -rf competition/aml/work/vault-coding        # 或 docker volume rm aml-vault
```

本地代理评测（`benchmarks/aml_bench/`）只使用自建的合成语料，不读取任何个人会话。

## 目录

```
competition/aml/
├── README.md
├── profiles/
│   ├── local.json      # 离线基线档
│   └── coding.json     # 竞赛档
└── deployment/
    └── smoke_check.py  # 对运行中端点做官方口径预检
```
