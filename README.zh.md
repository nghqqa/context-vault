**简体中文** | [**English**](README.md)

# Context Vault

[官网](https://vault.nghqqa.cn/) · [![CI](https://github.com/nghqqa/context-vault/actions/workflows/ci.yml/badge.svg)](https://github.com/nghqqa/context-vault/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/nghqqa/context-vault)](https://github.com/nghqqa/context-vault/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/)

> **欢迎回来，你上次做到这里。AI 可以换，进度不用重来。** 找回过去的对话、决定和解决方案，带着项目进度与共享待办，在受支持的 AI 编程助手之间继续工作——默认本地运行、快照不可变、源会话只读。

你的 AI 编程会话是最有价值的工程资产，却分散锁在每家 Agent 的私有格式里。换模型、换中转站、换工具，往往又要重新解释整个项目、重新排查踩过的坑。Context Vault 把历史经验变成**你自己机器上的中立资产**：Agent 来来去去，Vault 一直在。

| 典型场景 | Context Vault 怎么做 |
|---|---|
| **A. 换个 AI 工具继续开发** | 在 Claude Code、Codex、Antigravity、DeepSeek Harness、ZCode 与 18 种桥接格式之间诚实迁移会话 |
| **B. 找回几周前解决过的 Bug** | 在控制台切换「深度检索」（或 `cv evidence` / MCP `vault_evidence`），直接找回报错、根因、修复、验证与原始快照出处 |
| **C. 多会话打包为任务交接** | 勾选多条证据生成带 Token 预算的 Markdown 交接包，支持可选正则脱敏，直接粘贴给下一个 AI |

- **零配置门槛**：Windows 免装 Python 单文件 EXE 双击即用，或 Python 3.9+ 纯标准库（`53` 模块零第三方依赖）。
- **本地运行、完全免费**：不需要 API Key、不需要账号、无遥测，MIT 开源。
- 79.7% 的开发者每周使用两种以上 AI 编程工具（Stack Overflow 2026）——上下文散落各家。
- 市面上的迁移工具全是**一次性搬运工**；没有一个是**资产库**（持久存储、内容寻址、谱系、账本、审计）。

## 🖥️ 产品演示与控制台预览

> 本地回环 `http://127.0.0.1:8791/` · 瑞士国际主义网格 · 亮/暗/跟随三态 · **首屏并发秒开（< 100ms）**

- **技术演示与开发者教程视频**（基于隔离合成 Vault 本地录制的 1080p H.264 MP4，大型视频放在本地 `dist/` 目录不提交进 Git；45–60 秒品牌故事片与 15 秒宣传短片已由独立创意线另行制作）：
  - `context-vault-promo-30s.mp4` — 开发者功能速览（换工具痛点 → 深度检索 → 工程证据 → 交接包）
  - `context-vault-demo-80s.mp4` — 技术功能演示（会话资产 → 普通搜索 vs 深度检索 → 溯源 → 脱敏交接 → CLI / 9 工具 MCP）
  - `context-vault-tutorial-3m.mp4` — 开发者进阶教程（获取软件 → 首次启动 → 同步 → 深度检索 → 交接 → MCP）
  - 前往 [官网演示区](https://vault.nghqqa.cn/#demo) 查看场景截图与分步说明，或本地运行 `python scripts/build_demo_videos.py` 复现生成视频、封面与 `.srt` 字幕。

<p>
  <img src="docs/assets/console-overview-dark.png" alt="Context Vault 概览与多端配额窗口（深色主题）" width="100%" />
</p>
<details>
  <summary>展开查看：设置与运维工作台（MCP 一键接入 / Ollama 语义层 / 备份裁剪）与浅色主题预览</summary>
  <p><img src="docs/assets/console-ops-dark.png" alt="Context Vault 设置与运维工作台" width="100%" /></p>
  <p><img src="docs/assets/console-overview-light.png" alt="Context Vault 概览（浅色主题）" width="100%" /></p>
</details>

## ✨ 核心能力

- **快照资产库**——把 Codex / Claude Code / ZCode / Antigravity / DeepSeek Harness (`dsh`) / 18 种桥接 harness 的会话导出为供应商中立的 [context-snapshot](docs/snapshot-format.md) 格式：内容寻址、不可变、幂等、自动 lineage（会话树与 fork），并支持按天保留裁剪（`cv prune`）。
- **交接简报与网页版按项目导出**——`--target markdown --budget-tokens 4000` 在显式 token 预算下按五槽位效用装配（停靠态/关键裁决/已证伪死路/触碰文件拓扑/活上下文尾部），自动折叠重复读文件与重复报错；追加 `--group-by-project`（或在控制台勾选「按项目分文件夹导出」）按项目拆分子目录至 `vault/outbox/projects/<项目名>/` 并生成 `_INDEX.md`，适合直接上传至 ChatGPT / Claude 网页版 Projects。
- **vault 备份与校验**——`cv backup`（新增 `--list`、`--verify` 校验 ZIP CRC 与 SQLite `PRAGMA quick_check`）：一致性快照 + 轮换 zip，支持审计筛选（`cv audit --kind`）与托盘 SHA-256 自动更新；常驻控制台可选 `CV_SERVE_TOKEN` 鉴权。
- **诚实迁移与双向同步**——**Codex / ChatGPT 桌面端原生保留项目目录直写**（自动检测 `~/.codex/state_5.sqlite`，写入前拦截运行中桌面端并自动整批备份 1 次，同步写入 `project_id`/`project_roots`/Electron 侧栏双 ID 映射、精确字节偏移 `thread_history_1.sqlite` 与 `session_index.jsonl`；未装桌面端自动回退纯 CLI rollout）、Codex ⇄ Claude Code 双向（双端真机验证）、Antigravity 原生 `.db`/Proto 双向迁回与项目树批量清理/补齐、DeepSeek Harness 原生 V4 拼接式 `.jsonl.zstd` 迁入与 `workspace.json` 工作区自动登记、实验性 ZCode 写回（自动备份），以及**整端全量 / 批量会话迁移**（控制台「迁移工作台 → 会话迁移 → 整端批量迁移」与 `cv import --agent <src> --target <tgt> [--valid-projects-only] [--no-skip-migrated]`，支持按源 Harness/项目/关键词与有效真实项目过滤、同源与 `migrations.jsonl` 已迁会话自动去重、单条失败隔离与整批仅备份 1 次主库/桌面端状态），默认 dry-run，每次迁移产出"什么保住了/什么丢了"的完整报告。
- **跨工具 Skill 资产库与体检审计**——`cv skills`（`matrix|adopt|pull|import-legacy|sync|archive|restore|audit|list|inspect|migrate|remove|backups|rollback`）与控制台「迁移工作台 → Skill 资产库」在 `vault/skills/`（`store/` + `manifest.json`）建立中央 SSOT，统一纳管 ZCode / Claude Code / Codex / Antigravity / Cursor / DeepSeek Harness 六端：坚持真实目录复制 + 哈希增量跳过（禁用并自动解绑 Windows 软链/Junction）、跨端漂移检测与逐行 Diff、外部源反向 `pull`、`~/.agents` 兼容导入、保留本体的安全归档/恢复（未入库项自动先入库保底）；内置按端上下文预算红线排行（Claude `12k/15k` chars、Codex `6.4k/8k` chars、AGY/ZCode `3k/5k` tokens）、描述分词 Jaccard 重叠检测，以及基于 Vault 已入库快照的僵尸 Skill 真实调用率体检（1MB 分块预筛跳过 `json.loads`、噪声与谱系去重、单飞 SWR 后台增量扫描与一键归档）。原「点对点迁移」与 Antigravity 双模式完整保留。
- **深度检索内核**——代码感知分词（camel/snake/路径/错误码复合+子词双索引）、块角色加权 BM25（全局 IDF + 长度归一）、Lineage 折叠（演进链命中折叠到最新版）、有界分化时间衰减（自然语言 `0.65` / 标识符 `0.80` + `no_decay` 开关，`Ours Recall@1` 达 `0.9298`）与可选稠密向量 RRF；SQLite 紧凑倒排取代巨型 pickle。
- **公开可复现 Benchmark**——`python benchmarks/run_bench.py` 30 秒复现 162 题五维度消融（v0→v2+ 全演进链），见 [docs/BENCHMARK.md](docs/BENCHMARK.md)。
- **token 账本与报表导出**——从你自己会话文件内嵌的 usage 记录聚合出按模型成本、缓存命中率，不需要任何代理。`cv ledger sync` 直接只读采集 Claude Code / Codex / ZCode / Antigravity / DeepSeek Harness（内置 DeepSeek V4/Flash 费率）本地日志形成 `usage_events` 事件流，`cv ledger quota` 输出 5 小时滚动窗口、恢复 ETA 与多维排行，`cv ledger export --format csv|markdown`（含 Web 控制台一键导出）可输出多窗口统计报表——纯本地离线，无需 headroom。
- **跨会话双时态记忆与规则编译器**——从历史自动提取决策/偏好/摘要/踩坑/架构红线，每条带精确出处（快照#块 + 会话真实时间）与主题签名；方案被推翻时旧记忆自动标记 `superseded` 并默认不再返回，`include_history` 可追溯完整演变链。`cv memory compile-rules`（及 Web 控制台「记忆库 → 编译项目规则」）可将项目有效记忆按 token 预算编译为受哨兵保护的 `AGENTS.md` / `CLAUDE.md` / `.cursorrules`，保留手写段落。
- **继续工作首页与统一项目中心（v0.19.0）**——控制台默认打开「继续工作」首页（快捷键 `1`，原 4 页顺移为 `2–5`），为项目建立稳定 `project_id`，支持多目录/多 Git Worktree 绑定、工作线隔离、跨 AI 共享待办（`todo / in_progress / blocked / paused / done / cancelled`、幂等去重、`revision` 乐观并发锁与用户确认保护）、需求/建议/执行汇报/验证/验收五类分离，以及「交给另一个 AI 继续」可信交接包（推荐/按工作线/自定义精确选择，默认正则脱敏，复制/Markdown/JSON 严格与最终预览一致，中性文件名且不隐藏带回已删除信息）。
- **双向 MCP 记忆与进度后端**——**14 个工具**（保留原 9 个兼容 + 新增 5 个：`vault_project_list`、`vault_resume`、`vault_task_list`、`vault_task_create`、`vault_task_update`；原 9 个：`vault_evidence`、`vault_remember`、`vault_memorize`、`vault_handoff`、`vault_context`、`vault_search`、`vault_recent`、`vault_snapshot`、`vault_stats`）。**新增任务写入默认关闭（`mcp_write_mode=disabled`）**，需显式开启并可限制可访问项目；Agent 禁止伪造用户确认或验收。精确识别卸载残留目录，支持 `--clients` 多选接入与 `.bak-cv` 安全移除（`cv mcp uninstall`）。
- **通用工程证据检索引擎与 AML 适配**——`tools/cv_evidence_service.py` 把消息级工程证据检索（相邻补全、去重、长日志保尾截取、四级 Token 预算、候选截断前项目/Agent/时间过滤）正式开放给**全部普通用户入口**：CLI（`cv evidence`、`cv handoff --query`）、MCP（`vault_evidence`、`vault_handoff(query=...)`）与 Web 控制台（**深度检索**模式、角色分层卡片、来源定位高亮、可选正则脱敏复制/Markdown 导出与按任务交接包预览）。AML 适配器（`cv-aml` / `/aml/*`）共用同一检索内核，保持严格 `user_id` 隔离（缺失返回 `422`）、`request_id` 幂等重放与 `409 Conflict`、鉴权、`Dockerfile.aml` 及 `competition/aml/` 竞赛配置档。
- **可选敏感信息脱敏**——`cv export --redact` 或 `CV_REDACT_SECRETS=1` 在入库前自动对常见 API Key / GitHub Token / AWS Key / JWT / PEM 私钥打码。
- **可选本地语义增强（Ollama / LLM）**——`cv semantic`（及控制台「设置与运维」页）支持接入本地 Ollama 做向量混合重排、LLM 记忆精炼与自动会话标题；默认关闭零外发。
- **开箱即用 Web 控制台**——支持 `Ctrl/Cmd+K` 全局联想、空库 3 步新手向导、快照「不衰减」开关、概览账本「导出 CSV/MD」、记忆手动置顶与项目规则一键编译、Markdown 预算简报一键复制、运维备份校验下载与纯本地运维日志筛查，以及 SWR 异步秒开。

## 🚀 快速开始

> **Windows 安装版（推荐 · 免 Python 免管理员权限，13.62 MiB / 14.28 MB，支持后续 854 KiB 秒级热更新与崩溃自动回滚）**：直接下载 [ContextVault-Setup-v0.22.0.exe](https://github.com/nghqqa/context-vault/releases/download/v0.22.0/ContextVault-Setup-v0.22.0.exe)（`SHA-256: 6aeb99181be73b49aedd473fe5897a01a7770f8e44ccc53e91d4c2113c03fd58`）· [热更新包 `ContextVault-app-v0.22.0.zip`（854.1 KiB）](https://github.com/nghqqa/context-vault/releases/download/v0.22.0/ContextVault-app-v0.22.0.zip) · [过渡期便携单文件 `ContextVault.exe`（18.44 MiB）](https://github.com/nghqqa/context-vault/releases/download/v0.22.0/ContextVault.exe) · [Release 页与 SHA256SUMS.txt](https://github.com/nghqqa/context-vault/releases/tag/v0.22.0)。默认装至 `%LOCALAPPDATA%\ContextVault\`，内置 Web 控制台（`127.0.0.1:8791`）、**Antigravity 2.0 精确账本直采与自动续接实时侧边栏插件（`cv agy-plugin install`）**、**免 Python 原生 MCP 服务（`--mcp`，15 工具，新增写入与工作汇报默认关闭）**、零解压秒开与 SHA-256 隔离预检热更新。
>
> **Python Wheel（尚未发布到 PyPI，仅支持本地安装 · 765.1 KiB）**：从 Release 下载 [context_vault-0.22.0-py3-none-any.whl](https://github.com/nghqqa/context-vault/releases/download/v0.22.0/context_vault-0.22.0-py3-none-any.whl)（`SHA-256: 8b80ba835475ac04a09c8b2aa2fdf170e4b13b547122e6f9be384e5f45e91d6a`），执行 `pip install --no-deps ./context_vault-0.22.0-py3-none-any.whl` 即可离线安装。校验清单：[SHA256SUMS.txt](https://github.com/nghqqa/context-vault/releases/download/v0.22.0/SHA256SUMS.txt)。

> **v0.18.1 维护升级摘要**（[docs/release-notes-v0.18.1.md](docs/release-notes-v0.18.1.md)）：优化深度检索对比引导与示例查询、无结果一键切回普通搜索、来源定位提示条、交接下一步引导、空库向导顺序；**修复空库/隔离 Vault 混入宿主机 ZCode 全局统计**（零数据库迁移）与快切深度检索防抖竞态。

## v0.18.0 发布摘要 — 找回解决方案，而不只是找到过去的对话

完整说明见 [docs/release-notes-v0.18.0.md](docs/release-notes-v0.18.0.md)。本版本保留 v0.17.1 全部功能，核心升级包括：

- **面向全体普通用户的工程证据深度检索**：新增解耦服务 `cv_evidence_service.py`，全面打通：
  - **CLI**：`cv evidence "SQLite database is locked" --project context-vault --format markdown|json` 与 `cv handoff --query "..." --budget-tokens 4000`（与 `--id` 互斥）。
  - **MCP（9 工具）**：新增 `vault_evidence`（热服务/冷回退，401 鉴权失败拒绝绕过），`vault_handoff(query=...)` 支持按任务跨会话生成交接简报。
  - **Web 控制台**：快照工作台内直接切换 **普通搜索 / 深度检索**，支持项目/Agent/时间/预算（`1K–8K`）筛选、长日志折叠与滚动展开、查看来源并高亮消息块、可选正则脱敏复制/导出 Markdown，以及任务交接包预览（严格区分「基于已选证据」与「按任务重新检索」）。
- **截断前作用域过滤与增量索引（`INDEX_VER 6 → 7`）**：`VaultIndex.block_hits()` 与 `ColdRanker.block_hits()` 在候选池截断前执行 `project` / `agent` / `since` 过滤，避免跨项目高分噪声挤掉目标证据。追加尾块（`term_tail`）减少增量写入重写并保持重复块归属一致（1k 快照重建约 0.5 s，10k 约 14–28 s，原始快照不受影响）。
- **严格 AML 隔离与配置档区分**：`/aml/*` 缺少 `user_id` 严格返回 `422`（不再回退个人主库）。竞赛档 `competition/aml/profiles/coding.json` 显式钉住 `strategy=evidence`、`1024/512/2048` 预算、`memory=off`、`govern=off`、`abstain=off`，与代码默认值（`total_budget=0`、`memory="boost"`）区分。
- **本地合成代理评测实测**（Windows, Python 3.9.25 —— **非官方 CAMBench / AML 榜单成绩**，竞赛档指标不代表默认用户入口）：

| 评测集 / 指标 | Recall@10 | 完整证据率 | 备注 |
|---|---:|---:|---|
| V1 dev (`cv-ev-budget@2048`) | 98.7% | 97.3% | 平均约 996.5 tokens |
| V2 dev (`cv-ev-budget@2048`) | 92.7% | 88.0% | 平均约 1,055.3 tokens |
| Scale 500 (`cv-ev-budget@2048`) | 89.6% | 75.0% | 平均约 1,705.8 tokens |
| 吞吐参考（合成语料） | — | — | 1k Add P50 约 40–48 ms；10k Search P50 约 54–73 ms |

```bash
python benchmarks/aml_bench/run_bench.py --split dev   # 复现本地合成代理评测
python tools/aml_adapter.py --serve --profile competition/aml/profiles/coding.json   # 独立启动 AML 服务 (需设 CV_AML_TOKEN)
```

- **安全构建与隔离自检**：`desktop/build.py` 支持 `--distpath` / `--no-kill` / `--no-regen-ico`，避免终止运行中的生产实例；`ContextVault.exe --check --vault <临时绝对路径> --port 0` 支持独立端口自检且失败绝不回退连接常驻服务。

> 实际延迟取决于硬件、消息长度与磁盘 IO。跨语言纯词法召回、弃答与独立稠密/LLM/Reranker 仍为后续方向。

```bash
pip install -e .                   # 可选：注册全局命令 cv / cv-mcp / cv-aml (零第三方依赖)
cv setup --mcp                     # 一步式初始化：建库 → 同步全端会话 → 账本 → 提取记忆 → 接入 MCP (支持 --mcp-clients a,b)
cv serve --open                    # 启动 Web 控制台 + 热索引 + 统一 /aml/* 接口并自动打开浏览器
```

或免安装直接运行（Python 3.9+ 零依赖）：

```bash
python tools/cv.py doctor              # 环境体检（Python、会话源、DSH Zstd 后端、MCP 摘要）
python tools/cv.py sync                # 自动入库: 扫描全部本地会话源 (增量 + lineage)
python tools/cv.py serve               # Web 控制台 http://127.0.0.1:8791
python tools/cv.py mcp install --all   # 接入已检测到主程序的客户端 (或 --clients claude,dsh 多选)
python tools/cv.py mcp uninstall --client cursor  # 安全移除指定客户端 context-vault 配置 (.bak-cv 备份)
```

> **端口回退**：`8791` 不可用时（被其他程序占用，或落在 Windows 保留端口段——启用 Hyper-V / WSL / Docker 后的已知现象），服务自动顺延到 `18791`、`28791`，仍不可用则取任意空闲端口。`cv serve` 终端与托盘菜单都会显示实际地址，MCP 客户端经 `vault/serve.json` 自动发现，无需改任何配置。

迁移（默认 dry-run，不加 `--apply` 绝不碰真实会话目录）：

```bash
python tools/cv.py migrate ~/.claude/transcripts/ses_xxx.jsonl --target codex
python tools/cv.py import cv_xxxx --target codex --apply
python tools/cv.py import --agent antigravity --target codex --valid-projects-only --apply  # 保留项目目录写入 Codex/ChatGPT 桌面端（写入前自动备份，需先关闭桌面端）
python tools/cv.py import --agent antigravity --target markdown --valid-projects-only --group-by-project  # 按项目分文件夹导出（适合 ChatGPT/Claude 网页版 Projects）
```

更多：`cv ingest <会话文件>`（桥接读 18 种格式，经 session-migrate）、`cv export-harness cv_xxxx --to opencode`（桥接写 18 个目标）、`cv memory extract`（记忆提取）、`cv probe --watch 300`（哨兵）、`cv backup`（一致性备份轮换）、`cv dashboard --open`（自包含面板）。完整命令与场景指南见 [docs/USAGE.md](docs/USAGE.md)。

## 📦 迁移保真度表（What survives）

诚实优先——这是完整清单，不是精选集：

| 数据 | 状态 | 说明 |
|---|---|---|
| 对话与配对的工具调用/结果 | ✅ 迁移 | 未配对的结果被丢弃并**逐条计数**进报告 |
| 思考摘要（reasoning/thinking） | ⚠️ 部分 | 签名与加密内容不可移植——按[规范 §3.2](docs/snapshot-format.md) 丢弃 |
| 压缩边界（compaction） | ✅ 迁移 | 转为摘要块；stateless-replay 语义 |
| developer 注入块（env 等） | ❌ 过滤 | 由目标 agent 运行时重新注入 |
| token 用量记录 | ✅ 迁移 | 进账本，不进迁移会话 |
| 子代理转录 · 图片 | ❌ 暂不支持 | |
| env / hooks / MCP 配置 / 权限 | ❌ 留在源端 | 搬不走，也不该搬 |

## 🧠 记忆与进度后端 —— API 一览（v0.19.0 共 14 个 MCP 工具）

| MCP 工具 | 用途 |
|---|---|
| `vault_project_list([include_archived, limit])` | 读取可用项目与工作线列表（受 `allowed_projects` 约束） |
| `vault_resume(project[, workstream, budget_tokens])` | 读取项目最近进度、用户要求、待办、阻塞与来源证据 |
| `vault_task_list(project[, workstream, status, limit])` | 按项目、工作线与状态查询跨 AI 共享待办 |
| `vault_task_create(project, title[, ...])` | 创建共享待办（默认禁用，幂等去重，拒绝写入已归档项目） |
| `vault_task_update(task_id[, ...])` | 更新待办状态/进展（默认禁用，`revision` 乐观锁，保护用户已确认任务） |
| `vault_evidence(query[, project, agent, since, limit, budget_tokens, include_memories, include_history, redact])` | 工程证据深度检索：返回含报错日志、根因、修复、验证与原始快照块出处的消息级证据 |
| `vault_remember(query[, kind, project, since, include_history])` | 长期记忆检索：返回带 `#id` 与快照/时间出处的有效记忆（支持历史演变链） |
| `vault_memorize(content[, kind, project, pinned, supersedes])` | Agent 直接写入决策/红线/踩坑/偏好（支持置顶与 `supersedes` 推翻旧记忆，永不改快照） |
| `vault_handoff([id, query, project_id, workstream, task_id, confirmed_only, project, agent, since, limit, budget_tokens, include_memories, redact])` | 生成带预算的跨工具交接简报（`id` 单快照五槽位 / `query` 任务交接 / `project_id` 项目可信交接） |
| `vault_context(query[, project, agent, since, no_decay, budget_tokens])` | 与当前任务相关的历史摘录 |
| `vault_search(query[, project, agent, since, no_decay, budget_tokens])` | 全库文本搜索（热索引与冷扫严格等价） |
| `vault_recent(limit)` | 最近快照列表 |
| `vault_snapshot(id)` | 单快照详情（块分布/活上下文/token） |
| `vault_stats()` | token 账本汇总 |

新任务开始时问你的 agent 一句："关于 X 我们之前定过什么？"——它查的是你自己的历史，本地。

## 🗄️ 工作原理

```
vault/
├── snapshots/cv_*.json   # 不可变, 内容寻址 (sha256 → id); lineage 在信封内
├── vault.db              # 索引: 搜索词项/账本/usage_events 多端用量/记忆/审计/同步水位
├── outbox/               # dry-run 迁移产物 (绝不碰真实目录)
└── backups/              # cv backup: 一致性 zip, 自动轮换
```

两条铁律不打折：**快照不可变**（任何派生数据住索引层，绝不回写快照）；**源会话文件只读**（vault 永不修改 agent 写下的东西）。`cv serve` 只绑回环地址，校验 Host/Origin、写入强制 JSON content-type——本地进程畅通，恶意网页 403。

## 真实数据验证（2026-10-27 ~ 12-03，本机）

- 195MB Codex rollout → **1.5 秒**导出 → 12MB 快照；39 个压缩边界、2.24 亿 token 用量、838 对工具调用全部保真。
- **多端双向迁移真机验证全部通过**：Codex→Claude 在 2.1.181 里 resume 续写；Claude→Codex 在 0.153.4 里恢复 **373,160 tokens 全量上下文**；Antigravity → **Codex / ChatGPT 桌面端 (`0.173.0`)** 原生保留项目目录、精确字节偏移投影与 Electron 侧栏双 ID 映射全部直通。
- 逆向并规避 codex 两代格式与桌面端状态陷阱（`ordinal` 数字/字符串互不兼容、SQLite thread-store + `.codex-global-state.sqlite` 侧栏双 ID 映射）。
- 测试 **576 passed**（v0.18.0 隔离环境全量实测，含通用证据服务、截断前作用域过滤、`vault_evidence`、`cv evidence`、`cv handoff --query`、Web 深度检索与导出、AML 证据组装、增量索引尾块、隔离防护、缓存指纹、隔离构建与 `--check`、Skill 资产库与体检审计），并完整保留此前 Codex / ChatGPT 桌面端沙箱全链路与幂等重跑（`cv_codex.py`）、Antigravity 子代理自动识别与默认隐藏（`conversation_summaries.db`）、通用来源噪声标题过滤、`--valid-projects-only` 与按项目分文件夹 Markdown 导出（`_INDEX.md`）、有界分化时间衰减（`DEFAULT_DECAY_FLOOR` / `no_decay`）、长项目路径匹配（`<=512` 字符完整保留与跨平台基名兜底）、冷热三路等价与 `project`/`agent`/`since` 作用域过滤（及演进链叶子 `since`）、双向 MCP（`vault_memorize` 推翻链 / `vault_handoff` / 401 与旧版 404 回退保护）、`cv memory compile-rules`（哨兵保护/预算裁剪/`.bak-cv` 备份/HTTP 白名单校验）、账本 CSV/Markdown 导出、备份 ZIP CRC+SQLite 校验与路径穿越防护、审计 SQL 过滤、托盘 SHA-256 自更新、SWR 非阻塞缓存、DeepSeek Harness V4/Zstd/Cordis 全链路、整端全量批量会话迁移（`plan_batch_migration` / `run_batch_migration` / `/migrate/batch` / `cv import --agent`）、MCP 按需自选与卸载残留隔离、Skill 工作台（Diff 预览 / 路径安全移除 / 备份一键回滚 / `connected_only` 与自失效缓存）、HTTP 安全响应头与 IPv6 `[::1]` 守卫、`/stats` 与数据库迁移缓存、POST 413 限流与 gzip 压测——常驻索引与文件扫描回退必须结果一致；并在 **Codex / ChatGPT 桌面端**、**DeepSeek Harness Desktop**（MCP 工具调用、V4 压缩会话渲染、`/tdd` Skill 识别）、**Claude Code 2.1.181** 与 **Codex CLI 0.153.4** 完成真机实测；CI 另有控制台 JS 执行/单元回归（`S1-S8`、`MB1-MB5`、`MR1a-MR1d`、`B07`、`Q7`、`O4-O5`）、真实浏览器多视口显隐与布局探针、44 模块纯标准库导入校验与安装包冒烟测试。

## 设计原则

1. **只读源、永不改写流量**——资产层与通路层（代理/网关）严格分离；代理删了重装，Vault 一个字节不丢。
2. **诚实优于完整**——快照带 `completeness` 标记；迁移 diff 列出不可迁移项；账本估算标注为估算。
3. **stateless replay**——服务端状态不可搬运；活上下文 = 最后一个压缩边界之后的内容，摘要注入为新会话首条消息。

## 依赖与数据源（架构边界）

**核心功能零外部依赖**（纯 Python 3.9+ 标准库，模块化架构，支持 `pip install -e .`）。token 账本直接提取自你会话文件自带的 usage 记录（实测本机按天裁剪后 2,870+ 快照版本 / 1,860+ 独立会话 / 463 亿+ 输入 tokens / 缓存命中率 97.5%——命中率分母按各来源 usage 语义归一，演进版本按 lineage 去重，全部零外部依赖）。多端直采的 `usage_events` 与本地内置价表可直接汇总估算费用与缓存折扣节省（旧版 `headroom` 导入仅作兼容保留）。

| 功能 | headroom 提供 | 无 headroom 的替代 |
|---|---|---|
| 省钱账本导入 | `~/.headroom/savings_events.jsonl` + `proxy_savings.json` | 内置多端本地直采（`cv ledger sync` / `quota`，零代理）与通用 relay billing/web API（`cv ledger import-relay`） |
| 上游探测/预热的 relay 发现 | `switcher-profiles.json` | 环境变量 `CV_RELAY_PROFILES='[{"id":"x","openai_api_url":"https://…","default_model":"…"}]'` |
| 探测/预热的认证 | `headroom-auth-token.ps1` 自动取 token | 环境变量 `CV_RELAY_KEY` |
| 切换守望 | 监听 Switcher 写的 `upstream-profile.json` | 任何程序写该文件均触发；或 `cv watch --file` 监听任意配置 |

架构铁律：**headroom 卸载/停用，Vault 资产一个字节不丢**，仅上表增强项降级。账本历史一经导入即永久归属 vault。

## 🆚 与同类的关系

| | Context Vault | 搬运工（session-migrate · txcript · `/import`） | 记忆层（Mem0 · Letta） | 代理（headroom · LiteLLM） |
|---|---|---|---|---|
| 层次 | **资产库** | 转换器 | 记忆 | 通路 |
| 不可变内容寻址存储 + lineage | ✅ | — | — | — |
| 双向迁移 | ✅ 原生 5 + 桥接 18 | ✅ | — | — |
| 从会话文件出账本 | ✅ | — | — | 仅自家流量 |
| 带出处的记忆 | ✅（双时态引擎 v2，含冲突覆盖；可插拔） | — | ✅ | — |
| 开放格式规范 | ✅ [CC-BY](docs/snapshot-format.md)（含 txcript 映射） | txcript `Simple` | — | — |

搬运工是上游适配器而非竞品——`cv ingest` / `cv export-harness` 的 18 格式桥接正是驱动 session-migrate 实现的。Vault 拥有它们不做的部分：存储、谱系、账本、审计。

## harness 支持矩阵

| 通道 | 覆盖 |
|---|---|
| 原生读+写（真机验证） | Codex · Claude Code · Antigravity `.db`/Proto · DeepSeek Harness V4 Zstd · ZCode 转录（读 + 实验性写回） |
| 桥接读（`cv ingest`，18 格式） | opencode · cursor · qwen · kimi · grok · antigravity · copilot · devin · hermes · kilo · mastracode · muse · omp · pi · vibe · openhands … |
| 桥接写（`cv export-harness`，18 目标） | 同上清单 |
| 账本数据源 | Claude Code · Codex · Antigravity · DeepSeek Harness · headroom · relay billing API · ZCode 用量审计 |
| 无法支持 | 加密存储的 harness（如 Windsurf——本地会话加密，无格式可适配） |

## 路线图

- **M0 ✅** 格式 spec v0.1 · 双源导出 · 账本导入 · 可用性探测
- **M1 ✅** SQLite 资产库 · 双向迁移（双端真机验证）· diff 预览
- **M2 ✅** 常驻服务 + Web 控制台 · MCP 后端 · 缓存预热 · 哨兵/守望 · 18 格式桥接接入
- **M3 ✅** 记忆层（引擎可插拔）· fork/谱系 · 审计时间线
- **M4 ✅** 深度检索内核（代码感知 BM25 + Lineage 折叠 + SQLite 倒排）· 双时态记忆（superseded 覆盖）· 预算受限交接压缩 · CodingVault-Bench 公开消融基准
- **M5 ✅** 本地多端账本与 5h 配额 ETA · 原生 Antigravity WAL 同步 · AML 多租户适配 · 本地 Ollama 语义层（`cv semantic`）· 控制台「设置与运维」工作台 · 首屏并发 SWR 秒开 · 免 Python 单文件 Windows 托盘与原生 `--mcp` 直出
- **下一步** macOS/Linux 托盘支持 · 可选端到端加密备份 · 持续社区反馈迭代

## FAQ

**和直接翻 `~/.claude/projects` 有什么区别？** 你可以——一次性、单一格式、单机。Vault 给你的是跨 harness、跨月份的统一可查询存储：会话演进的 lineage、上游变动的审计痕、以及全部历史之上的记忆提取。

**有数据离开我的机器吗？** 没有。无遥测、无账号、核心功能不需要任何 API key。`serve` 只绑 127.0.0.1；`probe` 只访问你配置的 relay 端点。

**免费吗？** 完全免费，目前没有任何付费计划。核心代码 MIT 永久开源，格式规范 CC-BY；Windows 绿色托盘版（`ContextVault.exe`）也在 [GitHub Releases](https://github.com/nghqqa/context-vault/releases) 免费提供下载。

## 贡献

Issue 与 PR 欢迎。格式规范的讨论是最高价值的贡献——[snapshot-format.md](docs/snapshot-format.md) 才是产品。

## 许可

代码 **MIT** · 格式规范 **CC-BY**（[snapshot-format.md](docs/snapshot-format.md)）。目前所有功能与 Windows 托盘发行版均免费使用。
