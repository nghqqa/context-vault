# Context Vault 完整用户手册

本手册面向日常使用者，覆盖 **3 分钟极速上手**、**Web 控制台速查**，以及会话同步、跨工具迁移、交接简报、跨会话记忆、MCP 接入、本地 Token 账本、AML 标准适配与可选语义增强的完整用法。所有命令基于 [tools/cv.py](../tools/cv.py)（零第三方依赖，Python 3.9+）。

---

## 0. 3 分钟快速上手（90% 用户只需要这 3 步）

> **路径 A · 零常驻一行接入 MCP（全平台推荐 · macOS / Linux / Windows · 0 后台进程）**
> 直接写入 Claude Code / Cursor / Codex / Antigravity 的 MCP 配置，随 IDE 按需启停，无常驻服务时自动按需懒同步最新对话：
> ```json
> { "mcpServers": { "context-vault": { "command": "uvx", "args": ["context-vault-mcp"] } } }
> ```
> 或从 PyPI 安装完整 CLI 与按需控制台（Python 3.9+ 纯标准库，零第三方依赖）：
> ```bash
> pip install context-vault-mcp             # 注册全局命令 context-vault-mcp / cv / cv-mcp / cv-aml
> cv serve --open                           # 按需启动本地控制台（支持中/英双语），关掉即零常驻进程
> cv daemon install                         # 可选：注册 macOS launchd / Linux systemd --user / Windows 后台常驻
> ```

> **路径 B · Windows 原生桌面应用安装版（免 Python 免管理员权限，16.28 MiB / 17.07 MB，支持关闭即退出与 ~887 KiB 无感热更新）**
> 1. 前往 [GitHub Releases (v0.24.3)](https://github.com/nghqqa/context-vault/releases/tag/v0.24.3)（或 [官网高速镜像](https://vault.nghqqa.cn/releases/v0.24.3/ContextVault-Setup-v0.24.3.exe)）下载 [`ContextVault-Setup-v0.24.3.exe`](https://github.com/nghqqa/context-vault/releases/download/v0.24.3/ContextVault-Setup-v0.24.3.exe)（SHA-256：`b0307f929fad007ab08534244d7381d71886515966a40a8886e64e22cbdd3b5c`；可用同页 [`SHA256SUMS.txt`](https://github.com/nghqqa/context-vault/releases/download/v0.24.3/SHA256SUMS.txt) 校验：`Get-FileHash .\ContextVault-Setup-v0.24.3.exe -Algorithm SHA256`）。
> 2. 免管理员安装至 `%LOCALAPPDATA%\ContextVault\`：如首次触发 Windows SmartScreen 未知发布者提示，核验 SHA-256 后点击「更多信息 → 仍要运行」即可。双击打开原生 Edge WebView2 桌面窗口（无浏览器地址栏）；可在「设置与运维」关闭「关闭窗口时常驻托盘」，实现点 `×` 直接优雅退出零常驻。安装时也可选将 `cv` CLI 加入用户 PATH。
> 3. **免命令行用满全部功能**：首次空库会在「继续工作」提供 **3 步起点**——点击即可同步本机对话、体验隔离的合成示例项目或创建首个项目；在「设置与运维（`5`）」可一键勾选将原生 `--mcp`（15 工具，新增任务写入与汇报默认关闭）接入 Claude Code / Codex / Cursor / Antigravity / DeepSeek Harness，并一键安装/同步 **Antigravity 自动续接插件**（内置免 Python 运行时）。
> 4. **数据存放在哪 / 如何更新与卸载**：数据固定保存在 `~/.context-vault/vault`，并在 `~/.context-vault/config.json` 记录正本路径（升级或卸载程序不会丢失记录）。应用内顶栏与设置页支持一键 ~887 KiB 无感热更新（强制 SHA-256 校验与官网镜像回退，崩溃自动回滚）。彻底卸载：通过 Windows「已安装的应用」卸载程序，如需清空本地记录再删除 `~/.context-vault/` 即可。

### 路径 C · 离线 Wheel 或源码安装（Windows / Linux / macOS，Python 3.9+ 零依赖）

> **说明**：PyPI 正式包名为 **`context-vault-mcp`**（请勿安装其他无关同名包）。离线环境可从 GitHub Release 下载 `.whl`，或直接从源码目录安装：

```bash
# 方式 1：PyPI 一键安装（推荐）或离线 Wheel 安装（788.3 KiB，SHA-256: e937e5d97aba857e424997d5777ef1d8178557ecde7ee5193455d71a40965a78）
pip install context-vault-mcp
# 或离线包：
pip install --no-deps ./context_vault_mcp-0.24.3-py3-none-any.whl

# 方式 2：从源码安装（注册全局命令 context-vault-mcp / cv / cv-mcp / cv-aml，零外部依赖）
git clone https://github.com/nghqqa/context-vault
cd context-vault
pip install -e .
```
> 若不想安装，直接把下文所有 `cv <命令>` 替换为 `python tools/cv.py <命令>` 即可。全局参数 `--vault <目录>` 需放在子命令之前（默认 `./vault`）。

### 第二步：一键初始化并接入 MCP
```bash
cv setup --mcp                       # 自动接入检测到主程序的客户端（跳过残留目录）
cv setup --mcp --mcp-clients claude,dsh  # 或显式指定要接入的客户端列表
```
这一条命令会自动完成：**建库 → 扫描同步本机全部会话（Claude Code / Codex / ZCode / Antigravity / DeepSeek Harness）→ 同步多端 token 账本 → 提取跨会话长期记忆 → 自动将 MCP 记忆后端写入已检测到主程序的客户端（跳过卸载残留目录）**。

### 第三步：启动本地控制台（自动打开浏览器）
```bash
cv serve --open
```
浏览器自动打开 `http://127.0.0.1:8791/`。之后在任意已接入 MCP 的客户端里直接问你的 Agent：
> *“关于 XX 我们之前定过什么方案？”*

### 按你想做的事情速查

| 我想做什么 | 最短入口 | 详细章节 |
|---|---|---|
| 在浏览器里浏览、检索、管理所有历史会话与配额 | `cv serve --open`（`Ctrl/Cmd+K` 全局联想） | [§2 Web 控制台速查](#2-web-控制台速查) |
| 把 Claude / Codex / ZCode / Antigravity / DSH 会话互转 | 控制台「迁移」页 或 `cv migrate <文件> --target codex` | [§4 跨工具迁移与交接简报](#4-跨工具迁移与交接简报) |
| 在各端间集中纳管、对齐同步与审计 `SKILL.md` 技能包 | 控制台「迁移 → Skill 资产库」或 `cv skills matrix` / `audit` | [§4.5 跨工具 Skill 资产库与体检审计](#45-跨工具-skill-资产库与体检审计) |
| 让 Agent 记住我的决策、踩坑与架构红线 | `cv mcp install --all` / `--client <名>` + 记忆置顶 | [§5 跨会话记忆与 MCP 接入](#5-跨会话记忆与-mcp-接入) |
| 看 5h 额度窗口、冷却倒计时与各模型真实消耗 | 控制台「概览 → 用量与配额窗口」或 `cv ledger quota` | [§6 本地 Token 账本与额度监控](#6-本地-token-账本与额度监控) |
| 给第三方 Agent / 评测框架提供标准 Add/Search 接口 | `cv serve` 内置 `/aml/add` `/aml/search` 或 `cv-aml --serve` | [§7 AML 标准接口与容器部署](#7-aml-标准接口与容器部署) |
| 接入本地 Ollama 做语义向量重排 / LLM 记忆精炼 | `cv semantic setup --ollama` | [§8 可选语义增强层](#8-可选语义增强层ollama--本地-llm) |

---

## 1. 环境准备与两条安全铁律

### 1.1 前置要求
- **核心功能**：Python **3.9+**，**纯标准库零第三方依赖**（`setup` / `sync` / `migrate` / `skills` / `memory` / `ledger` / `serve` / `mcp` / `semantic` / `aml` / `backup` 全部开箱即用）。
- **Antigravity 与 DeepSeek Harness 原生读取**：内置零依赖 SQLite + Protobuf 直读器（支持 WAL 实时同步）；DeepSeek Harness (`~/.dsh/sessions`) 原生兼容 V4/V3/V2 `.jsonl` 及拼接式 `.jsonl.zstd`（通过 stdlib / PyPI / `node:zlib` / `zstd` 五级兜底链无缝编解码）。
- **18 种外部 harness 桥接**（仅 `ingest` 与 `export-harness` 需要）：安装 `session-migrate`（Python ≥ 3.11）：
  ```bash
  uv tool install session-migrate
  ```

### 1.2 两条安全铁律
1. **源会话文件只读**：`sync`、`export`、`ledger sync` 绝不修改各 Agent 写入的原始文件；派生数据全部存放在 `vault.db` / `search_index.db`。
2. **写入真实目录默认 dry-run**：`import`、`migrate`、`prune`、`sync-antigravity` 默认只预览或输出到 `vault/outbox/`，**必须显式追加 `--apply`** 才会写入真实目标目录。

### 1.3 环境体检与脱敏诊断包
```bash
cv doctor            # 检查 Python 版本、本机各 Agent 会话目录、DSH Zstd 后端、MCP/AGY 插件与后台守护状态
cv doctor --bundle   # 一键导出脱敏诊断 zip 包（自动隐藏 <HOME> 与全部密钥，绝不含对话正文，便于提交 Issue）
cv init              # 如需显式初始化空 vault（setup / sync 也会按需自动初始化）
```

---

## 2. Web 控制台速查

运行 `cv serve --open` 或打开 Windows 原生桌面版后访问 `http://127.0.0.1:8791/`（仅绑本地回环，带 Host/Origin 跨站防护、自动 gzip 压缩与 SWR 后台预热，首屏并发渲染 < 100ms，支持浅色/深色/跟随三态主题以及侧边栏左下 **中文 / EN 双语切换**）：

![Context Vault 概览视图](assets/console-overview-dark.png)

### 快捷键一览
- **`1` / `2` / `3` / `4` / `5`**：切换「继续工作」「概览」「快照资产」「迁移」「设置与运维」五大分区
- **`Ctrl + K` / `Cmd + K`**（或点击顶栏 `/ · ⌘K`）：打开**全局快速命令面板**，实时并发联想「跨会话记忆 + 历史快照」，`↑↓` 选择、`Enter` 直达详情抽屉
- **`/`**：快速聚焦顶部全局搜索框，`Enter` 跳转全库搜索
- **`Esc`**：关闭抽屉或命令面板

### 核心视图亮点
1. **概览页**：空库时自动呈现 3 步新手向导；4 格核心资产台账 + 最近入库会话 + 多端资产分布 + 最新记忆摘要 + **「用量与配额窗口」**（5h/24h/7d/30d 切换、4 列 KPI 带、智谱与 Antigravity IDE 实时配额胶囊条、5h 冷却倒计时 ETA、多维排行，并支持一键 **「导出 CSV」「导出 MD」** 报表）。
2. **快照资产页**：
   - **最近列表**：按来源胶囊筛选（全部 / Antigravity / ZCode / Codex / Claude Code / DeepSeek Harness），支持按时间/相关性排序、切换「仅最新版本 / 全部历史版本」与 **「不衰减 (`no_decay`)」** 开关、点击任意行打开右侧详情抽屉（代码块复制、工具调用折叠、会话内搜索高亮、不可变分叉与「迁移此快照 →」直达）。
   - **项目树**：按项目文件夹折叠主对话，来源筛选支持 `ZCode` / `Antigravity` / `Claude Code` / `Codex` / `DeepSeek Harness` 及库内动态发现的其他来源，支持整项或单条一键迁移，以及 Antigravity 免命令行双向清理/补齐。
   - **记忆库**：按「决策 / 偏好 / 踩坑 / 红线 / 压缩摘要」筛选；支持 **「+ 手动记一条」** 直接录入个人红线、**置顶优先**、**删除**、**增量提取** 与 **去重合并**。
3. **迁移工作台**：顶部可切换 **「会话迁移」** 与 **「Skill 技能迁移」**。会话迁移内置 **「单条精调 / 整端批量迁移」** 双粒度切换：单条支持 Codex / Claude Code / Antigravity / DeepSeek Harness (`dsh`) / ZCode / Markdown 交接简报（可选 Token 预算档位与一键复制正文）；**整端批量迁移** 支持按源 Harness（自动聚合 `claude` 系列）/ 项目目录 / 关键词盘点全部顶层主对话，自动跳过同源与 `migrations.jsonl` 已迁会话、单条异常不影响整批，ZCode 写回整批前仅备份 1 次主库（命中超 300 条预览上限时保持「全选整端待迁」即由后端全量处理）；Skill 迁移与「设置与运维」已接入 MCP 后端强一致——仅展示已接入且非零 Skill 的源端和已接入的目标端（自动隐藏 0 Skill 与未接入工具，切源撞同源时自动切换目标），每行可点击 **「预览 / 对比差异」** 查看 unified diff 与文件增删清单，支持 **「目标端管理与历史备份」**（移除或覆盖前自动完整备份至 `vault/backups/`，支持一键恢复），迁往 Antigravity 时可自由切换 **直写全局目录** 或 **打包为可一键开关的独立插件**。
4. **设置与运维页（`5`）**：免命令行管理 **MCP 客户端按需勾选与单项安全移除**（精确探测真实主程序并识别卸载残留目录，默认折叠未检测到/未接入客户端，移除时仅删除 `context-vault` 条目并自动备份 `.bak-cv`）、**本地 Ollama 语义重排与 LLM 记忆精炼/自动标题**、**智谱 Coding Plan Token 配置与多端账本同步**、**一致性 zip 备份管理（含历史清单逐份 CRC+SQLite 校验与下载）/ 中间版本裁剪**，以及全宽 **「审计与运维时间线」**（支持按全部 / 异常失败 / 模型切换 / 正常探测筛选），以及 **AI 共享待办写入权限**（默认关闭，仅在用户显式开启后才允许 MCP 客户端创建/更新指定项目的待办）。

![Context Vault 设置与运维工作台](assets/console-ops-dark.png)

---

## 3. 会话同步、脱敏导出与浏览

### 3.1 增量扫描全部本地会话
```bash
# 扫描本机全部已支持的会话源（Claude / Codex / ZCode / Antigravity / DeepSeek Harness，含 WAL 与 V4 Zstd 崩溃截断恢复）
cv sync

# 额外指定自定义扫描目录（可多次传入）
cv sync --root D:\extra-sessions --root E:\archive

# 周期后台同步模式：活跃会话默认 30 分钟最多存一版（可通过 CV_SNAPSHOT_INTERVAL_MIN 调整）
cv sync --debounce
```

### 3.2 导出单个会话文件（支持敏感信息脱敏）
```bash
cv export ~/.claude/transcripts/ses_xxx.jsonl

# 过滤 developer 注入块
cv export ~/.claude/transcripts/ses_xxx.jsonl --drop-developer

# 导出前自动脱敏常见 API Key (sk-*) / GitHub Token / AWS Key / JWT / PEM 私钥块
# （也可全局设置环境变量 CV_REDACT_SECRETS=1 自动生效）
cv export ~/.claude/transcripts/ses_xxx.jsonl --redact
```

### 3.3 命令行浏览快照
```bash
cv list                                                # 列出快照
cv list --top                                          # 仅列出各项目顶层主对话（过滤历史版本与子代理）
cv list --top --project context-vault --agent codex    # 按项目或来源过滤（支持逗号分隔多来源）
cv list --top --agent antigravity                      # 查看 Antigravity 主对话
cv list --top --include-archived                       # 包含 ZCode 已归档会话
cv show cv_xxxxxxxx                                    # 打印单条快照详情
```

---

### 继续工作：项目进度中心、共享待办与工作交接 (v0.19.0)

#### 普通用户完整例子：昨天用一个 AI 做预约网站，今天换另一个 AI 接着完善

以「白隅摄影工作室」为例（无需学习 CLI 或 MCP）：

1. **找回原有对话**：点击「同步本机对话」或托盘右键「立即同步全部会话」，原有 AI 会话只读入库为不可变快照。
2. **打开「继续工作」**：启动控制台默认进入「继续工作」（快捷键 `1`）。
3. **选择项目**：在顶部项目选择器切换到「白隅摄影工作室」（若项目有多个工作目录，可在「项目与工作线」里绑定在一起；同名不同目录绝不会自动合并）。
4. **切换或建立工作线**：比如把「网站首页」「预约功能」「品牌视觉」拆成独立工作线，切换后互不串数据，已暂停的研究线也不会混入正在进行的任务。
5. **查看进度和待确认事项**：确认「首页已完成」等有依据事项、「实现预约日历」等当前任务与阻塞原因；在「需求与执行」里将用户要求、AI 建议、执行汇报、验证证据与用户验收分开确认或驳回。
6. **维护共享待办**：新建、编辑、标为阻塞、完成或重新打开待办；用户已确认的任务不会被 AI 静默覆盖。
7. **生成交接包**：点击唯一主按钮「交给另一个 AI 继续」，选择「推荐交接」「按工作线交接」或「自定义交接」（空选择不会退化为全量内容）。
8. **编辑并检查内容**：在预览框删去不想分享的段落，确认提示「内容已编辑，请在分享前再次检查敏感信息」。
9. **复制给另一个 AI**：点击复制或导出 `context-vault-handoff.md` / `.json`，手动粘贴到新 AI 对话中继续。复制、Markdown 与 JSON 严格一致，绝不会通过隐藏字段带回已删掉的项目名或正文。

**安全与边界说明**：
- Context Vault **不会自动把任何内容发送给其他 AI**，也不会操作其他 AI 客户端。
- Context Vault **不会自动把 AI 执行汇报当作用户验收**，引用/粘贴文本也不会自动视为新授权。
- **新增 MCP 任务写入默认关闭**（`mcp_write_mode=disabled`），如需让 AI 读写待办，须在「设置与运维（`5`）」或用 `cv mcp-policy` 显式开启并限定项目范围。
- 脱敏基于确定性规则辅助，**分享前仍建议人工复核敏感信息**。

**升级与回退（v0.18.1 → v0.19.0）**：
- 升级前建议先执行 `cv backup --keep 10`（或托盘右键「立即备份 Vault」）。
- 无需手动迁移：首次只读浏览不会改写旧数据库；首次写入连续工作数据时才会在 `vault.db` 增量建表，原有 `snapshots/` 永远只读不变，`search_index.db` 删除重建也不会丢失项目、任务与确认记录。
- 旧版本（v0.18.1 及更早）不识别 v0.19.0 新增的连续工作数据表；如需回退，请恢复升级前备份，避免直接在已写入新数据的 `vault.db` 上降级覆盖。

#### 搜索索引后台整理与启动异常处理 (v0.19.1)

当历史记录较多或搜索功能升级时，Context Vault 会在后台整理搜索索引。期间你仍可查看项目、管理待办和阅读已知历史会话。整理完成后，搜索功能将自动恢复。

- **重复双击托盘程序**：同一 Windows 会话和同一 Vault 只保留一个后台托盘实例。如果控制台已在运行，再次双击会直接打开现有页面；如果刚启动尚未就绪，会提示稍候从右下角托盘打开，不会重复重建索引。
- **看到「搜索索引失败，请重启服务」**：原始快照、项目和待办不受影响。请从右下角托盘菜单选择「重启服务」，或确认没有其他进程占用 `search_index.db`、磁盘空间充足后再重新启动。
- **检查更新提示 GitHub 限流**：无账号访问 GitHub API 有小时限流；此时程序会提示本地恢复时间，并尝试跳转官方 Releases 页面让你手动下载核对。

```bash
cv resume --project phoenix                                      # 查看项目最近进度、任务与末次对话
cv resume --project phoenix --workstream 产品研发 --format json  # 按工作线过滤
cv project list                                                  # 列出受管项目与自动识别目录
cv project create --name "白隅摄影" --path E:/baiyu --workstream 产品研发
cv project link --project <id> --path E:/baiyu-site --workstream 官网发布
cv project unlink --project <id> --path E:/baiyu-site            # 仅解除关联，不删原始快照
cv task list --project <id>                                      # 查看共享待办
cv task add --project <id> --title "实现预约日历" --priority high
cv task update --id <task_id> --status blocked --blocked-reason "待确认接口"
cv task done --id <task_id>
cv task reopen --id <task_id>
cv handoff --project-id <id> --confirmed-only --format markdown  # 生成项目级可信交接包（默认脱敏）
cv mcp-policy show                                               # 查看本地 MCP 写入策略（默认 disabled）
cv mcp-policy set --mode tasks_only --allow-project <id>         # 显式开启待办写入并限制项目
```

控制台默认打开「继续工作」首页（快捷键 `1`，原「概览 / 快照资产 / 迁移 / 设置与运维」顺移为 `2–5`）。
持久化项目、工作线、待办与需求追踪表存储在 `vault.db` 中，与可重建的 `search_index.db` 严格分离，并随 `cv backup` 一并备份校验；原始 `snapshots/` 永远只读。

MCP 新增 6 个工具（总计 15 个，兼容原 9 个）：`vault_project_list`、`vault_resume`、`vault_task_list`、`vault_task_create`、`vault_task_update`、`vault_work_report`（v0.20.0 新增），且 `vault_handoff` 新增可选 `project_id` / `workstream` / `task_id` / `confirmed_only`。新增写入工具默认受 `mcp_write_mode=disabled` 保护，且 Agent 无权伪造用户确认或验收状态。

### 3.x 工作追踪与智能辅助（v0.20.0，纯本地零依赖）

> 本版本正式定位为 **工作追踪与智能辅助（Work Tracking & Assisted Organization）**：帮助你清楚知道正在做什么、已经做了什么、还有什么未完成，并从历史 AI 对话中快速找回依据；无需 API Key，不上传聊天内容。

- **两种开放模式**：
  - `manual`（手动管理，**正式功能 · 默认启用**）：新装与升级用户均默认进入，零自动事件、零自动待办，完整保留手动待办、时间线、来源与撤销。
  - `assisted`（智能辅助，**可选实验功能**）：需用户明确知情开启，仅在本机从新增对话生成**待确认建议**（识别可能不准确）；未经确认绝不创建正式待办、修改状态、建立正式关联或执行验收。
  - 注：`auto_organize`（自动整理）在 v0.20.0 正式版中暂不开放，已在控制台、API、CLI 与底层接口全链路关闭；旧库遗留配置将安全降级为 `manual` 并保留备份，不删原有数据。
- **常用命令**：
  ```bash
  cv autotrack status                                      # 查看当前模式、队列与最近整理摘要
  cv autotrack mode assisted                               # 切换模式（可选 manual / assisted）
  cv autotrack events --limit 30                           # 查看工作记录与冲突标记
  cv autotrack backfill --scope 7d --dry-run               # 预估合法范围内待回溯历史快照数（严格遵守黑白名单与暂停状态）
  cv autotrack undo <undo_id>                              # 冲突安全撤销（检测到后续手动编辑时拒绝覆盖）
  cv autotrack clear --confirm                             # 清除未确认派生候选（不删原始快照、项目或已确认待办）
  ```
- **数据安全与权限边界**：
  - 原始 `snapshots/` 只读不可变；自动提取事件保存在 `vault.db` 的独立派生表中（Schema v2，兼容 `MIN_READER_VERSION=1`，旧库迁移自动将既有快照标记为 `skipped_legacy`，默认不回扫历史）。
  - 历史回溯在预估、入队、消费三阶段严格遵守 `manual`、`paused`、`enabled_projects`、`disabled_projects`，且回溯消费强制以 `assisted` 模式运行，不自动修改正式待办。
  - 完成、验证与验收严格分离：AI 文本声称测试通过仅记为未验证汇报；仅同项目真实结构化 `tool_result` 的 `exit_code`/错误状态可产生验证状态；缺失状态保留 `unknown`。
  - 所有纠偏记忆按项目隔离，支持随时查看、撤销和清除派生数据。

## 4. 跨工具迁移与交接简报

### 4.1 原生迁移（支持 `codex` / `claude` / `antigravity` / `dsh` / `zcode` / `markdown`）
推荐流程：**先 `list --top` 找快照 → `diff` 预检损益 → `import` dry-run → `--apply` 落盘**（或在控制台「迁移」页可视化完成）：

```bash
cv list --top                                          # 1. 找到要迁移的快照 ID
cv diff cv_xxxxxxxx                                    # 2. 预检保留项与不可迁移项
cv import cv_xxxxxxxx --target codex                   # 3. dry-run（产物落 vault/outbox/，零副作用）
cv import cv_xxxxxxxx --target codex --apply           # 4. 确认后写入目标真实会话目录
cv import cv_xxxxxxxx --target dsh --apply             # 或写为 DeepSeek Harness V4 .jsonl.zstd 并登记工作区
```

常用选项：
- `--strip-thinking`：不迁移 reasoning/thinking 摘要。
- **一步到位命令 `migrate`**（等价于 `export` → `diff` → `import`）：
  ```bash
  cv migrate ~/.claude/transcripts/ses_xxx.jsonl --target codex
  cv migrate ~/.claude/transcripts/ses_xxx.jsonl --target codex --apply --yes
  ```

#### 安全迁入 DeepSeek Harness

写入真实目录前请退出 DeepSeek Harness。预演到 outbox 不需要退出。批量迁移会跳过有冲突的会话。其余会话先暂存，写入失败时会尝试回滚。覆盖已有文件前的备份保存在当前库的 `backups/dsh-import-*` 目录。

在「设置与运维」中点击「检查 Harness 导入」，可以只读核对当前库里能找到的迁入文件、工作区归属和标题缓存。旧记录缺少 SHA-256 时无法确认是否有续聊，程序会阻止直接覆盖。文件变化也可能来自标题修改。

如果断电或进程异常退出，`.dsh/.cv-import-pending.json` 会阻止再次写入。请先保留现场副本，再核对清单中每个文件的路径、写入前后的 SHA-256 和备份路径。备份为空表示原来没有该文件。对与两种校验值均不匹配的文件，应保留并单独检查。确认整个批次已恢复或完成后，再移走清单。

### 4.2 整端全量 / 按项目批量导入与 Antigravity / Codex 桌面端维护
```bash
# 整端全量盘点与批量迁移（按来源 Harness 一键迁出，自动跳过已迁与同源，默认 dry-run）
cv import --agent claude --target codex
cv import --agent zcode --target dsh --apply
cv import --agent claude --target codex --no-skip-migrated --apply  # 强制重跑含已迁会话

# Antigravity / 其他源 → Codex / ChatGPT 桌面端保留项目目录直写（仅保留本机真实存在的非临时目录）
# 若本机已安装 Codex / ChatGPT 桌面端，请先完全关闭桌面端（ChatGPT.exe）；写入前自动整批备份 1 次至 vault/backups/
cv import --agent antigravity --target codex --valid-projects-only --apply

# 按项目将顶层主对话批量导入 Antigravity（默认 dry-run）
cv import --project context-vault --target antigravity
cv import --project context-vault --agent zcode --limit 10 --target antigravity --apply

# 清理已导入 Antigravity 的 ZCode 已归档/已删会话或重复副本（建议先关闭 Antigravity）
cv sync-antigravity --project context-vault --dedup
cv sync-antigravity --project context-vault --dedup --apply
```

### 4.3 生成 Token 预算受限的 Markdown 交接简报（及网页版按项目导出）
将长会话按五槽位效用（停靠态 / 关键裁决 / 已证伪死路 / 触碰文件拓扑 / 活上下文尾部）压缩成结构化简报：
```bash
# 建议预算：2000 | 4000 | 8000（缺省按 48KB 推导）
cv import cv_xxxxxxxx --target markdown --budget-tokens 4000

# 按项目分文件夹导出至 vault/outbox/projects/<项目名>/ 并生成 _INDEX.md（直接上传到 ChatGPT / Claude 网页版 Projects）
cv import --agent antigravity --target markdown --valid-projects-only --group-by-project
```

### 4.4 桥接 18 种外部 Harness（需 `session-migrate`）
```bash
cv ingest ./session.json --format opencode --cwd D:\my-project
cv export-harness cv_xxxxxxxx --to opencode
cv export-harness --project context-vault --to cursor --limit 5
```

### 4.5 跨工具 Skill 资产库与体检审计（中央 SSOT / 7 端纳管 / 预算红线 / 僵尸体检）
支持 `zcode`、`claude`、`codex`、`antigravity`、`gemini`（Gemini CLI `~/.gemini/skills`）、`cursor`、`dsh` **七端**，自动识别 `~/.agents/skills/` 公共共享层防双轨加载，以 `vault/skills/`（`store/` + `manifest.json`）作为唯一权威副本，落盘始终采用真实目录复制 + 哈希增量跳过 + 备份回滚（绝不创建 Windows Symlink/Junction）：
```bash
# 中央资产库与多端矩阵
cv skills import-legacy --apply                                                  # 兼容只读导入 ~/.agents/skills_manifest.json 与 skills_store
cv skills adopt --from all --apply                                               # 从各端只读纳管入库到 vault/skills/store/（保留原始 SKILL.md）
cv skills matrix                                                                 # 查看 Skill × Harness 激活矩阵、漂移、软链与预算水位
cv skills pull --slugs qiu-resume --from auto --apply                            # 外部源 (origin_ahead) 或实盘漂移反向回拉更新 Vault（自动备份旧版）
cv skills sync --harness all --apply                                             # 按 manifest 对齐各端（默认 skip 冲突；加 --prune 先备份再清理未启用项）
cv skills archive unused-skill --reason "unused" --apply                         # 归档停用：未入库项自动先入库保底，备份后移出活跃目录，保留 Vault 本体
cv skills restore unused-skill --apply                                           # 恢复归档并同步回归档前各端

# 预算红线排行、同领域重叠与僵尸 Skill 调用率体检（统计口径：基于 Vault 已入库快照）
cv skills audit --scan --days 30                                                 # 增量扫描（1MB 分块预筛跳过 json.loads，过滤噪声与谱系重复）并输出报告
cv skills audit --days 30                                                        # 直接读取 SQLite 水位与事件缓存（毫秒级）

# 点对点迁移、预览与回滚（原能力完整保留）
cv skills list --source zcode                                                    # 盘点本地 Skill 与 System Prompt Token 开销
cv skills inspect academic-figure-prompt --source zcode --target antigravity     # 预览规范化 SKILL.md 与逐行 Diff / 附属文件变更
cv skills migrate --from zcode --to dsh                                          # dry-run 迁移报告（零改动磁盘）
cv skills migrate --from zcode --to antigravity --agy-mode plugin --apply        # 打包为可一键停用的 Antigravity 独立插件
cv skills remove --target antigravity --slugs archify --apply                    # 移除前自动完整备份到 vault/backups/ 并联动更新 plugin.json
cv skills backups                                                                # 查看 Skill 覆盖/移除/归档/回拉留存的历史备份清单
cv skills rollback skills-20261125-000001-remove --apply                         # 校验 manifest 安全路径后一键恢复原目标目录（支持 vault_store）
```
默认预算红线：Claude `12k / 15k chars`（`claude-code#13099` 隐性截断预警）、Codex `6.4k / 8k chars`（默认元数据预算上限预警）、Antigravity / ZCode / Cursor / DSH `3k / 5k tokens`。

---

## 5. 跨会话记忆与 MCP 接入

### 5.1 提取、检索与维护记忆
```bash
cv memory extract                                      # 增量提取决策/偏好/踩坑/红线/摘要（默认 v2 双时态引擎）
cv memory extract --snapshot cv_xxxxxxxx               # 仅提取单条快照
cv memory extract --force --engine rule                # 全量重提或切换引擎
cv memory search "token 预算" --limit 8 --project context-vault --since 7d  # 按项目与时间下界检索当前有效记忆
cv memory search "记忆引擎" --history                  # 追溯决策演变链（含已 superseded 历史记录）
cv memory list --limit 20 --project context-vault      # 按项目/类型/时间列出最近记忆（支持 --kind/--since/--history）
cv memory dedup                                        # 合并跨快照重复摘录
cv memory compile-rules --project context-vault --target agents  # 编译为 AGENTS.md/CLAUDE.md/.cursorrules（默认 dry-run；--apply 原地写入并备份 .bak-cv）
```
> 提示：可在 Web 控制台「快照资产 → 记忆库」中直接**手动新增、置顶优先、删除或一键编译项目规则**（立即对 MCP `vault_remember` 生效）。

### 5.2 按需接入与安全移除 MCP 客户端
支持 `claude`、`codex`、`cursor`、`antigravity`、`dsh`（DeepSeek Harness 注入 `$DSH_HOME/cordis.patch.yml`，全局跨 profile 生效）：
```bash
cv mcp status                            # 查看各客户端安装态与卸载残留识别
cv mcp install --all                     # 接入已检测到主程序的客户端（自动跳过仅残留配置目录）
cv mcp install --clients claude,dsh      # 或按需显式指定多个客户端接入
cv mcp uninstall --client cursor         # 安全摘除 context-vault 条目（支持 --clients a,b；自动 .bak-cv 备份）
```

接入后 Agent 获得 15 个纯本地 MCP 工具（兼容原 9 个工具 + 5 个继续工作工具 + 1 个自动工作追踪汇报工具；检索类工具均支持 `project` / `agent` / `since` 作用域过滤与可选 `budget_tokens` 预算裁剪；**新增任务写入与汇报工具默认关闭，需显式配置开启**）：
- `vault_work_report(project, event, summary, workstream?, task?, evidence?, next_step?, idempotency_key?)`：主动提交结构化工作汇报（默认受 `mcp_write_mode=disabled` 保护，支持按项目授权与项目隔离幂等键；无同项目真实结构化工具证据时强制降级为 `agent_report` + `unverified`；禁止伪造 `acceptance_confirmed` 或重启已暂停工作线）
- `vault_project_list(include_archived?, limit?)`：读取可用项目与工作线列表（受 `allowed_projects` 约束）
- `vault_resume(project, workstream?, budget_tokens?)`：读取指定项目的最近进度、用户要求、待办、阻塞与来源证据
- `vault_task_list(project, workstream?, status?, limit?)`：按项目、工作线与状态查询共享待办
- `vault_task_create(project, title, ...)`：创建共享待办（默认受 `mcp_write_mode=disabled` 保护；幂等去重；拒绝写入已归档项目）
- `vault_task_update(task_id, ...)`：更新待办状态或进展（默认禁用；支持 `expected_revision` 乐观锁；保护用户已确认任务，禁止伪造验收）
- `vault_evidence(query, project?, agent?, since?, limit?, budget_tokens?, include_memories?, include_history?, redact?)`：工程证据检索（处理 Bug、复用历史方案、追查根因与验证过程时使用，返回带出处的多条消息级证据；热服务 401 鉴权失败拒绝绕过）
- `vault_remember(query, limit?, kind?, project?, since?, include_history?, budget_tokens?)`：跨会话长期记忆（含 `#id`、出处与演变链）
- `vault_memorize(content, kind?, project?, pinned?, supersedes?)`：Agent 直接写入长期记忆（支持置顶与显式推翻旧 `#id`）
- `vault_handoff(id?, query?, project_id?, workstream?, task_id?, confirmed_only?, project?, agent?, since?, limit?, budget_tokens?, include_memories?, redact?)`：生成交接简报（`id` 为单快照五槽位交接，`query` 为按任务跨会话交接，`project_id` 为项目级可信交接）
- `vault_context(query, limit?, project?, agent?, since?, no_decay?, budget_tokens?)`：与当前任务相关的历史对话摘录（支持关闭时间衰减）
- `vault_search(query, limit?, project?, agent?, since?, no_decay?, budget_tokens?)`：全库快照搜索（支持 `no_decay` 按原始相关度检索）
- `vault_recent(limit?)`：最近快照列表
- `vault_snapshot(id)`：单快照详情（来源/块分布/活上下文/token）
- `vault_stats()`：多端 token 账本汇总

### 5.3 工程证据检索与任务交接 CLI（免常驻服务）
```bash
cv evidence "SQLite database is locked" --project context-vault --limit 8 --budget-tokens 2048
cv evidence "支付回调幂等性" --agent claude --since 30d --format markdown --output evidence.md
cv evidence "路径转义失败" --format json --redact   # 纯 JSON 输出 + 正则脱敏
cv handoff --query "继续支付回调幂等性重构" --project phoenix --budget-tokens 4000
cv handoff --id cv_xxxx --budget-tokens 4000       # 单快照五槽位交接（与 --query 互斥）
```
`--output` 默认拒绝静默覆盖已有文件（需显式加 `--force`）。

---

## 6. 本地 Token 账本与额度监控

### 6.1 多端直采、5h 窗口查询与报表导出（纯离线，无需 headroom）
```bash
cv ledger sync                                         # 从 Claude/Codex/ZCode/Antigravity/DeepSeek Harness 日志增量采集
cv ledger sync --sources claude,dsh                    # 仅采集指定端
cv ledger sync --recompute                             # 修改 pricing.json / accounts.json 后重算存量事件（含 DeepSeek V4/Flash 费率）
cv ledger quota                                        # 查看 5h 滚动窗口、恢复 ETA、跑道与排行
cv ledger quota --window 7d --account my-pro --json    # 切换窗口 (5h|24h|7d|30d) 或输出 JSON
cv ledger export --format csv --window 30d --out report.csv      # 导出 CSV 账本报表 (支持 5h|24h|7d|30d|all)
cv ledger export --format markdown --window all --out report.md  # 导出 Markdown 报表（支持 --account 过滤）
```

### 6.2 账号额度池、厂商实时额度与静态面板
```bash
cv ledger limit --list                                 # 查看内置套餐预设与实时额度接入说明
cv ledger limit --name my-zhipu --preset max --tokens-5h 20000000 --source zcode --model-prefix "glm-*"
cv ledger plan-token "<your-coding-plan-token>"        # 配置智谱 Coding Plan 用户 Token（--clear 可清除）
cv ledger import-zcode                                 # 导入 ZCode model-io 审计日志
cv ledger import-relay --url https://api.example.com --mode billing --days 30 --key "$CV_RELAY_KEY"
cv ledger import-headroom                              # 导入旧 headroom 节省记录（可选）
cv ledger stats                                        # 账本汇总（--legacy-headroom 可看旧段落）
cv dashboard --open                                    # 生成并打开自包含 HTML 静态经济面板
```

---

## 7. AML 标准接口与容器部署

Context Vault 实现 AML（Agent Memory Leaderboard）的**同步 Add / Search 契约**——依据[官方 API Guide](https://agentmemoryleaderboard.ai/api-guide)（2026-12-20 核对）。规则基准为**第二届**（2026-09-20 ~ 2026-11-19）；第三届规则公布后须重新核对。协议层只有一份实现（`tools/aml_protocol.py`），下面三个入口共用：

- **Add**：`POST /add`，必填 `request_id` / `messages` / `user_id` / `session_id`；消息保持原始顺序、角色与 `timestamp`（Unix 毫秒）。**写入并立即可检索后**才返回 `200 {"success": true, "request_id", "user_id", "session_id"}`（三个 ID 逐字节回显）。
- **幂等**：相同 `request_id` + 相同 payload → 重放（`idempotent_replay: true`，跨服务重启保持）；相同 `request_id` + 不同 payload → `409`。
- **Search**：`POST /search`，必填 `query` / `user_id` / `top_k`（可选 `options`）。响应 `{"data": [{"id", "content", "score", "created_at"}]}`，按相关性降序，条数不超过 `top_k`（上限 1000）；无结果返回 `{"data": []}`。`id` 稳定（快照 ID + 块序号 / 记忆内容哈希），`created_at` 回溯到消息来源时间。
  默认走**消息级证据路径**：一条结果是一条完整消息（不是 400 字符摘录），命中一句提问时连同同一轮对话里的工具回显、根因、修复与验证一起返回（按 `[role]` 分段），超长日志按行边界截取并保留结尾的结论；每次响应有 Token 预算（默认单条 1024、单次响应总量见配置档）。非官方可选字段：`strategy`（`evidence` / `message` / `legacy`）、`budget_tokens`（本次响应的总预算）；条目上另带非官方的 `metadata`（角色、截取区间、是否截取、治理标记），评测方可以忽略。
- **隔离**：`user_id` 是唯一检索边界——每个租户独立的 Vault 目录、索引与记忆表；`session_id` 只用于组织来源，不限制跨会话检索。**`user_id` 缺失返回 422**：AML 流量永远不会读写你的个人主库。
- **鉴权**：`Authorization: Token <k>` / `Authorization: Bearer <k>` / `X-Api-Key: <k>`（常量时间比较）；`GET /health` 免鉴权，任意 2xx 即健康。
- **错误**：字段校验失败 `422`（`detail.errors` 给出字段位置）；无法解析 `400`；超过请求体上限 `413`（默认 64 MiB，`CV_AML_MAX_BODY_MB` 可调）；存储暂不可用 `503`；内部错误 `500`。错误体统一为 `{"error", "detail": {"reason", "errors"}}`，不含密钥与消息正文；访问日志只记录租户哈希，不记录 `user_id` / `request_id` / 消息内容。

```bash
# Add
curl -s http://127.0.0.1:8792/add -H 'Content-Type: application/json' -d '{
  "request_id": "eval:run1:chunk0", "user_id": "eval:run1:user1", "session_id": "eval:run1:session1",
  "messages": [{"role": "user", "timestamp": 1704067200000, "content": "The parser fails on escaped paths."}]}'
# -> {"success": true, "request_id": "eval:run1:chunk0", "user_id": "eval:run1:user1", "session_id": "eval:run1:session1", ...}

# Search
curl -s http://127.0.0.1:8792/search -H 'Content-Type: application/json' -d '{"user_id": "eval:run1:user1", "query": "How was the parser failure fixed?", "top_k": 100}'
# -> {"data": [{"id": "cv_...:b0", "content": "...", "score": 1.0, "created_at": "2024-01-01T00:00:00Z"}], ...}
```

### 方式一：独立服务（评测 / 对外接入用）
```bash
cv-aml --serve --vault ./aml-vault --port 8792          # 鉴权令牌取 CV_AML_TOKEN 或 --token
python competition/aml/deployment/smoke_check.py --url http://127.0.0.1:8792   # 提交前按官方口径预检
```
独立服务的 Vault 必须是**独立目录**：若该目录已是一个真实 Vault（存在 `vault.db`）会拒绝启动，防止评测数据污染日常 Vault（确属有意共享可加 `--allow-shared-vault`）。竞赛用配置档（独立 Vault / 强制鉴权 / 容量 / 可选模型显式开关）见 [competition/aml/README.md](../competition/aml/README.md)。

### 方式二：随 `cv serve` 挂载（仅本机）
`cv serve` 启动后在 `http://127.0.0.1:8791/aml/add`、`/aml/search` 提供同一套契约（鉴权沿用控制台的 `X-Vault-Token`，并受回环 Host 校验保护）。该入口面向本机验证，**不要直接暴露到公网**。

### 方式三：Docker
```bash
# 零依赖镜像 (0.0.0.0:8000, /health 健康检查, 非 root 运行); Vault 落在独立卷 /data/aml, 绝不挂载个人 vault/
docker build -f Dockerfile.aml -t context-vault-aml .
docker run -p 8000:8000 -e CV_AML_TOKEN="$CV_AML_TOKEN" -v aml-vault:/data/aml context-vault-aml
```

> Python API 保持兼容：`AMLMemoryAdapter.add(...) / search(...)` 签名与返回结构不变（结果条目增量附带 `id` / `created_at`；`search` 多两个可选参数 `strategy` / `budget_tokens`，返回里多一个 `evidence` 诊断字典）。第一阶段的检索路径以 `strategy="legacy"` 原样保留。检索策略与证据组装的说明见 [docs/aml/evidence-engine.md](aml/evidence-engine.md)。

---

## 8. 可选语义增强层（Ollama / 本地 LLM）

默认完全关闭（零网络请求、零额外文件）。当本机装有 [Ollama](https://ollama.com/download) 或任意 OpenAI 兼容服务端时，可解锁**混合语义向量重排（RRF）**、**本地 LLM 隐式记忆精炼**和**自动会话标题清洗**：

```bash
# 1. 拉取本地模型（Ollama 示例）
ollama pull nomic-embed-text
ollama pull qwen2.5:7b

# 2. 一键写入持久化配置到 vault/ai_config.json（此后 serve / MCP / AML 自动生效）
cv semantic setup --ollama

# 或接入自定义 OpenAI 兼容端点
cv semantic setup --embeddings-url http://127.0.0.1:11434/v1/embeddings --embed-model nomic-embed-text \
                  --llm-url http://127.0.0.1:11434/v1/chat/completions --llm-model qwen2.5:7b

# 3. 查看状态（加 --probe 实时探活本机 Ollama 模型）
cv semantic status --probe

# 4. 用本地 LLM 精炼近期快照里的隐式决策/踩坑/红线（按水位幂等）
cv semantic refine --limit 10

# 5. 自动清洗低信息量会话标题（如 "看一下这个项目"；未装 Ollama 时也会走零依赖启发式提炼）
cv semantic titles --limit 30
cv semantic titles --limit 30 --heuristic-only
```

---

## 9. 常驻服务、上游哨兵与日常运维

```bash
# 跨平台后台守护（可选，支持 macOS launchd / Linux systemd --user / Windows）与 Antigravity 插件管理
cv daemon install | status | uninstall
cv agy-plugin install | status | uninstall

# 常驻服务与鉴权（首访 http://127.0.0.1:8791/?token=xxx 自动种 cookie）
cv serve --open --port 8791 --token my-secret-token

# 一致性备份、清单/校验、磁盘瘦身、中间版本 GC 与数据修复
cv backup --out D:\backups\cv --keep 5
cv backup --list                           # 列出全部本地备份并检查 zip 有效性
cv backup --verify                         # 校验最新备份 ZIP CRC-32 与 vault.db quick_check(1)
cv cleanup                                 # 默认 dry-run 清理过期 outbox 与超额旧备份（--apply 执行）
cv prune                  # 默认 dry-run 预览
cv prune --apply          # 执行前自动先做一次 backup
cv repair                 # 一次性 lineage 与历史用量回填（幂等）
```

---

## 10. 环境变量参考

| 变量名 | 用途 | 说明 / 示例 |
|---|---|---|
| `CV_SERVE_TOKEN` | `cv serve` 鉴权密钥 | 服务端与 MCP/脚本侧设为同值 |
| `CV_VAULT_SVC` | 显式覆盖常驻服务地址 | 默认由 `vault/serve.json` 自动发现 |
| `CV_REDACT_SECRETS` | 全局入库敏感信息脱敏 | 设为 `1` 时 `export` / AML `add` 自动对常见密钥打码 |
| `CV_EMBEDDINGS_URL` | 可选稠密向量端点 | 优先于 `vault/ai_config.json`；配置后 `/search` 自动启用 RRF 重排；AML Search 只在 `strategy=legacy` 时启用（默认的 `evidence` 路径是纯词法的，见 [docs/aml/evidence-engine.md](aml/evidence-engine.md)） |
| `CV_EMBEDDINGS_MODEL` | 向量模型名 | 默认 `nomic-embed-text` |
| `CV_LLM_URL` | 本地/兼容 LLM 对话端点 | 供 `cv semantic refine` / `titles` 使用 |
| `CV_LLM_MODEL` | LLM 模型名 | 默认 `qwen2.5:7b` |
| `CV_OLLAMA_HOST` | Ollama 服务地址 | 默认 `http://127.0.0.1:11434` |
| `CV_AML_TOKEN` | `cv-aml` 服务鉴权令牌 | 支持 `Authorization: Token` / `Bearer` 或 `X-Api-Key` |
| `CV_AML_MAX_BODY_MB` | AML 请求体上限 (MiB) | 默认 64；范围 1~1024，超限返回 413 |
| `CV_AML_MAX_TENANTS` | 租户适配器 LRU 上限 | 默认 64；淘汰后下次访问自动重开 |
| `CV_AML_LOG_LEVEL` | AML 服务日志级别 | 默认 `INFO`（每请求一行，只记租户哈希）；高吞吐评测可设 `WARNING` |
| `CV_AML_WORKDIR` | 配置档工作目录 | 存放配置档声明的独立 Vault；默认 `<配置档目录>/../work` |
| `CV_AML_STRATEGY` | AML Search 的默认检索策略 | 默认 `evidence`（消息级证据）；`message` 只返回整条消息不带相邻；`legacy` = 第一阶段路径（含记忆融合与可选的稠密 RRF 重排）。请求里的 `strategy` 字段优先 |
| `CV_AML_EVIDENCE_<参数>` | 证据路径的可调参数（名称大写） | 如 `CV_AML_EVIDENCE_TOTAL_BUDGET=2048`、`ITEM_BUDGET`、`CONTEXT_BUDGET`、`MEMORY`（off / boost / items）、`GOVERN`、`ABSTAIN`（off / observe / on）、`INDEX_TEXT`（default / full）；完整列表见 `tools/cv_evidence.py` 的 `EvidenceConfig` |
| `CV_SNAPSHOT_INTERVAL_MIN` | `sync --debounce` 最小快照间隔（分钟） | 默认 `30`；设为 `0` 关闭节流 |
| `CV_MEMORY_ENGINE` | 默认记忆提取引擎 | 默认 `v2`；可选 `rule` 或 `module:Class` |
| `CV_DECAY_FLOOR` | 检索时间衰减保底值 (`0.0`–`1.0`) | 默认 `0.65`（精确标识符/错误码查询自动抬高至 `0.80`） |
| `CV_PLAN_TOKEN` | 智谱 Coding Plan 用户 Token | 也可通过 `cv ledger plan-token` 持久化 |
| `CV_RELAY_PROFILES` | 无 headroom 时的 relay 配置 | JSON 数组，见 README 依赖边界说明 |
| `CV_RELAY_KEY` | `probe` / `warm` / `import-relay` API Key | 优先级高于 `--key` |
| `DSH_HOME` | DeepSeek Harness 主目录覆盖 | 默认 `~/.dsh`；同时影响会话、Skill 与 `cordis.patch.yml` |
| `CV_ALLOW_RUNNING_CODEX` | 跳过 Codex / ChatGPT 桌面端运行中进程拦截 | 设为 `1` 允许在桌面端开启时强制写入（默认关闭以防覆盖 SQLite 状态） |

---

## 11. 常见问题排查

1. **`ingest` / `export-harness` 提示缺少 `smigrate` / `session-migrate`**
   - 运行 `uv tool install session-migrate`（需 Python ≥ 3.11），再用 `cv doctor` 验证。
   - 注：同步本机 Antigravity / Claude / Codex / ZCode / DeepSeek Harness 会话均为**纯 Python 原生实现**，不依赖 `smigrate`。
2. **执行 `import` 或 `migrate` 后目标客户端里看不到新会话（或接入 MCP 后工具未出现）**
   - 检查是否漏加 `--apply`（不加 `--apply` 只写 `vault/outbox/` 而不写真实目录）。
   - 若目标为 **Codex / ChatGPT 桌面端**，请先完全关闭桌面端（`ChatGPT.exe`）后再执行 `import --target codex --apply`（默认会在写入前拦截运行中进程并自动备份 4 个 SQLite 库至 `vault/backups/`），写入完成后重新打开 ChatGPT / Codex 即可在左侧按原项目目录查看。
   - 若目标为 **Antigravity**，执行 `import --apply` 或 `sync-antigravity --apply` 前请先完全退出 Antigravity 客户端，避免内存状态覆盖磁盘索引。
   - 若目标为 **DeepSeek Harness**，迁移会话与写入 `$DSH_HOME/cordis.patch.yml` 后**重启 DeepSeek Harness 桌面端**即可自动加载新会话与 `context-vault` MCP；若本机同时无 `zstandard` 与 `node` / `zstd`，`--apply` 写入 V4 `.jsonl.zstd` 时会明确提示安装其一。
3. **`cv serve` 控制台打开返回 401 / 403**
   - 若启用了 `--token` / `CV_SERVE_TOKEN`，首访请带 `?token=...`；另 `serve` 仅允许本机回环 Host/Origin，请通过 `http://127.0.0.1:8791` 访问。
4. **本地端口 `8791` 被系统保留导致无法绑定**
   - `cv serve` 会自动顺延到备用端口并写入 `vault/serve.json`，MCP 与托盘会自动发现实际端口；终端打印行也会显示实际可访问地址。
