# Context Vault — Phase 2.5 主线集成与发布前验收报告

> 时间：2026-12-21。集成分支 `codex/aml-integration`（worktree `E:\context-vault-integration`），**未 push、未合并 `main`、未修改版本号 `0.17.1`**。

## 1. 验收结论

**CONDITIONAL GO**：所有核心功能、旧库升级/异常恢复/回退、AML 检索质量与契约、性能回归、Python Wheel 离线安装及 WSL Linux 跨平台核心路径均已通过；尚存 **Docker 实机构建/运行**、**Windows EXE 全量 PyInstaller 重打包**、**远端 GitHub Actions CI** 与 **Chromium 多视口溢出探测** 为 `NOT RUN`。

## 2. 分支与工作区状态

| 分支 / Worktree | 基准 / 起始 Commit | 结束状态 |
|---|---|---|
| `main` (`E:\context-vault`) | `cfd65ff81593998951357c89647bc75212d70e55` (`v0.17.1`) | 未改分支、未执行 merge/rebase；仅保留既有 `?? output/` |
| `aml-competition` (`E:\context-vault-aml`) | `7cc987a5acfe4510d69ae8dbd80e5308de768ea2` | 未改动，工作树干净 |
| 共同基准 (`merge-base`) | `fc0d2e507e86c1727bbd89184e0018341d58caa0` (`v0.16.5`) | `main` 前进 3 提交，`aml-competition` 前进 37 提交 |
| `codex/aml-integration` (`E:\context-vault-integration`) | 基于 `cfd65ff` 合并 `7cc987a` (`--no-ff`) | 见提交历史；工作树干净 |

## 3. 冲突与集成问题处理

- `git merge --no-commit --no-ff aml-competition` **零文本冲突**。
- 5 个共同修改文件已人工核查：
  - `pyproject.toml`：保留 `version = "0.17.1"`，完整保留两侧新增模块（共 **43** 个 `py-modules`，零第三方依赖）。
  - `README.md` / `README.zh.md`：保留 v0.17.x 技能库与产品功能，并合入 AML 官方同步契约与配置档说明。
  - `docs/USAGE.md`：保留 main 全部章节并合入 §7 AML 契约与第二阶段参数。
  - `docs/USAGE.en.md`：补齐第二阶段 `strategy="evidence"` 及 `CV_AML_*` 环境变量；将不存在的 `CV_VAULT` 修正为 `CV_VAULT_SVC` 并注明 CLI 使用 `--vault <dir>`。
- 跨分支 `tools/` 零文件重叠，依赖图无环（`test_tools_import_dag_zero_cycles` 通过）。9 个 AML/索引/记忆/证据/治理核心模块与 `aml-competition` **逐字节一致**。
- `.github/workflows/ci.yml`：补齐 `stdlib-only check` 中漏列的 11 个 `py-modules`（含 `cv_skills_core` / `cv_skills_store` / `cv_skills_audit` / `cv_migrate_*` / `cv_dsh_import` / `cv_server_*`）。
- `tests/test_aml_bench_v2.py`：修复 Windows `core.autocrlf=true` 检出 CRLF 导致的 `filecmp.cmp` 字节误报（规范化 `\r\n → \n` 后比较）。

## 4. 全量测试结果

- 首跑全量 `pytest`（`E:\context-vault-integration`）：**536 passed, 1 failed**（共 **537** 项，较 AML 分支 524 项新增 13 项主线技能库测试）。
- 唯一失败 `tests/test_aml_bench_v2.py::test_authoring_scripts_reproduce_the_committed_task_files` 已定位为 Windows CRLF 行尾差异并修复，复跑 `test_aml_bench_v2.py`：**7 passed**（1 个既有 `DeprecationWarning` 来自 `repo_g.py:75` 无效转义）。
- Web 控制台 JS 检查（`emit` + `node --check` / `run` / `unit`）：全部 exit 0。

## 5. 旧版数据库升级、恢复与回退（P0）

使用只读导出的 `main`（`cfd65ff`，`INDEX_VER=6`）构造隔离合成 Vault（多项目、多 Agent、同会话多快照、父子/fork 链、重复块、Unicode、长路径、空快照、孤立损坏 JSON 文件、置顶/覆盖/已证伪记忆、`usage_events`、`ops_events`、`probe_events`、`skill_usage_events`/`skill_usage_state`），再由集成版（`INDEX_VER=7`）打开验收：

| 规模 | 索引升级 | 首次重建 | 正常重开（不重建） | 索引体积 | 原始快照 SHA-256 | 业务表一致性 | 检索差异 | 增量写入+重启 |
|---|---|---|---|---|---|---|---|---|
| 10 | `6 → 7` | 22.1 ms | 21.0 ms (`cache_load=1, full=0`) | 120 KB | 100% 一致 (11 文件) | 100% 一致 | `{}` | PASS (`full=0`) |
| 100 | `6 → 7` | 65.4 ms | 40.4 ms (`cache_load=1, full=0`) | 184 KB | 100% 一致 (101 文件) | 100% 一致 | `{}` | PASS (`full=0`) |
| 1000 | `6 → 7` | 506.9 ms | 181.2 ms (`cache_load=1, full=0`) | 848 KB | 100% 一致 (1001 文件) | 100% 一致 | `{}` | PASS (`full=0`) |

- **异常恢复（全部通过）**：索引缺失（75.9 ms 重建）、索引损坏（79.0 ms）、索引截断（77.0 ms）、SQLite 排他锁冲突（无报错降级返回 5 条命中，释放后升至 v7）、部分注册快照立即可检索、双进程并发打开旧库（均 `rc=0`，数据完整）。
- **旧版回退（通过）**：升级至 v7 的库被旧版 `cfd65ff` 打开时，自动检测版本失配并安全重建回 v6（70.3 ms），原始快照与全部业务表零改动。来回切换版本每次会重建派生索引一次。
- **规模参考**：10,000 真实量级快照完整重建耗时见 §7（14.60 s，`rebuild_equal = 8/8`）。

## 6. AML 质量回归（终版 `cv-ev-budget@2048`，未运行 holdout）

| 套件 | 指标 | 第二阶段 | 集成版 | 差异 |
|---|---|---|---|---|
| V1 dev (`seed=20261220`) | Recall@10 / 完整证据率 / MRR@10 / 平均 Token | 98.7% / 97.3% / 0.85472 / 996.48 | 98.7% / 97.3% / 0.85472 / 996.48 | **0.000000** |
| V2 dev (`seed=20261221`) | Recall@10 / 完整证据率 / MRR@10 / 平均 Token | 92.7% / 88.0% / 0.916667 / 1055.30 | 92.7% / 88.0% / 0.916667 / 1055.30 | **0.000000** (`FP match: True`) |
| 规模 500 (`seed=20261221`) | Recall@10 / 完整证据率 / MRR@10 / 平均 Token | 89.6% / 75.0% / 0.854167 / 1705.75 | 89.6% / 75.0% / 0.854167 / 1705.75 | **0.000000** (`FP match: True`) |

> 竞赛档配置（`coding.json` / `local.json`）明确为 `strategy=evidence`、`item_budget=1024`、`context_budget=512`、`total_budget=2048`、`memory=off`、`govern=off`、`abstain=off`、`index_text=default`。注意：`EvidenceConfig` 代码默认值为 `total_budget=0`、`memory='boost'`，与竞赛档不同。

## 7. 性能回归（HTTP 串行，竞赛档 `memory=off, total_budget=2048`）

| 指标 | 第二阶段参考值 | 集成版实测 |
|---|---|---|
| 100 Add P50 / P95 | 27.4 / 40.8 ms | 25.43 / 29.15 ms (38.11 req/s) |
| 1,000 Add P50 / P95 | 48.1–54.1 / 54.6–62.3 ms | 39.89 / 46.63 ms (25.09 req/s) |
| 10,000 Add P50 / P95 | 80.3 / 105.5 ms | 70.75 / 79.39 ms (16.82 req/s) |
| 10,000 Search (`evidence@2048`) P50 / P95 | 72.6 / 94.3 ms | 54.03 / 86.56 ms |
| 10,000 Search (`legacy`) P50 | 304.5 ms | 243.60 ms |
| 10,000 完整重建 / `rebuild_equal` | 28.2 s / `8/8` | 14.60 s / `8/8` |
| 峰值 RSS (100 / 1,000 / 10,000) | 127 / 140 / 215 MiB | 128.1 / 139.4 / 199.7 MiB |
| 租户磁盘 / 派生索引 (10,000) | 86.6 MB / 13.6 MB | 86.84 MB / 13.55 MB |

非独占测试机存在 ±15% 波动，未见任何退化。上述 Search 延迟仅代表竞赛档（`memory=off`），不代表开启记忆投票的默认服务配置。

## 8. 平台、打包与入口验收状态

| 项目 | 状态 | 实测摘要 |
|---|---|---|
| CLI (`cv` / `cv-aml`) | PASS | 隔离 Vault（显式 `--vault`）12 条常用子命令 + `cv-aml --help` 全部 exit 0 |
| MCP (`mcp_server.py`) | PASS | stdio `v0.17.1`、8 个工具、`vault_memorize → vault_remember` 等全通过 |
| Web 控制台 + 挂载 `/aml/*` | PASS | `GET /` 200 (325 KB)；`/healthz`（带 token）200；`/aml/*` `422`/`200`/幂等/`409`/租户隔离全通过 |
| 独立 `cv-aml` (`coding.json`) | PASS | `smoke_check.py` 8/8 通过（Add 往返 101 ms） |
| Python Wheel + 隔离 venv | PASS | `context_vault-0.17.1-py3-none-any.whl`（522.9 KB，61 条目，0 benchmark/db 泄漏），非仓库目录导入与 UI 加载通过 |
| WSL Linux (`Ubuntu-22.04`, Py 3.10.12) | PASS | 43 模块零依赖导入、大小写敏感/原子写、SQLite 锁、索引损坏重建 (`INDEX_VER=7`)、`cv-aml` `smoke_check` 8/8、`SIGTERM` 退出码 0 |
| Windows 桌面模块覆盖 | PASS（部分） | `py_modules=43`、`hidden_imports=44`、`tray_ui` 导入与 `tray_app.py` AST 通过；全量 PyInstaller `.exe` 构建 **NOT RUN** |
| Docker (`Dockerfile.aml`) | **NOT RUN** | 本机 Docker Desktop 守护进程未运行（按边界不自动启动） |
| GitHub Actions 远端 CI | **NOT RUN** | 未 push / 未建 PR；本地等价检查已通过 |
| Playwright Chromium 布局探测 | **NOT RUN** | 本阶段未执行（控制台 JS 语法/运行/单元测试已通过） |

## 9. 仓库体积审查

`tools/`: 1.72 MB (58 文件)；`tests/`: 0.83 MB (32 文件)；`competition/`: 0.02 MB (4 文件)；`docs/aml/`: 0.19 MB (13 文件)；`benchmarks/aml_bench` 代码+语料: 2.41 MB (271 文件)；`benchmarks/aml_bench/results`: **21.37 MB** (140 文件，最大单文件 `summary.json` 1.10 MB)；无 `.db` / `.sqlite` / `_phase2_work` 入库。Wheel 仅含 `tools/`（522.9 KB），Docker 镜像仅拷贝 `tools/` 与 `competition/`，不受研究语料与结果膨胀影响。

## 10. 风险与后续建议

- **用户升级注意**：首次打开旧 Vault 会触发一次派生索引重建（`INDEX_VER 6 → 7`，1,000 快照约 0.5 s，10,000 快照约 14–28 s），原始快照与业务表不受影响；`cv serve` 的 `/aml/*` 缺少 `user_id` 时现返回 `422`（不再回退个人主库）。
- **测试过程中诚实记录**：早期 `task-70` 冒烟脚本误信 `docs/USAGE.en.md` 旧记载而依赖 `CV_VAULT`（实际 `cv.py` 忽略该变量），在 `E:\context-vault` 下短时执行了 `init`/只读命令及轮询 `/health` 的 `cv serve`（`E:\context-vault\vault\vault.db` mtime 更新至 `2026/12/21 15:22:49`），未修改/删除快照或业务数据；已同步修正 `docs/USAGE.en.md` 并改用显式 `--vault <隔离目录>` 重跑全部冒烟测试。
- **建议合并前补做**：在运行 Docker 的环境完成 `Dockerfile.aml` 构建与容器重启持久性冒烟；发版前执行一次 Windows PyInstaller `.exe` 构建冒烟。
- **建议版本号**：`v0.18.0`（含 AML 证据引擎与 `INDEX_VER 6 → 7` 增量化升级，保留现有 `0.17.1` 未改）。
- **Phase 3 前最值得先做的 3 件事**：(1) 放宽中文结论句整块带入门槛；(2) 总预算 2048 下的跨会话证据多样性；(3) 跨语言查询词法桥接与可选 Embedding 第二路召回（以及产品默认 `memory='boost'` 的倒排化）。
