# Context Vault v0.18.0 Release Candidate 验收清单（Phase 2.6）

> 候选分支：`codex/aml-integration`（基于 `main@cfd65ff` 本地合入 `aml-competition@7cc987a`）。
> **未合并 `main`、未 push、未修改正式版本号 `0.17.1`、未重跑 holdout。**

## 1. 最终验收结论（三项独立判断）

| 维度 | 结论 | 依据 |
|---|---|---|
| A. 合并 `main` | **GO** | 全量 548 passed / 1 skipped / 0 failed、零依赖导入与 CI 100% 对齐、测试隔离与缓存一致性已修复、Chromium 多视口无溢出无报错、Wheel 离线安装通过、主线与 AML 分支均未被修改。 |
| B. 正式发布 `v0.18.0` | **CONDITIONAL GO** | Windows EXE 已隔离构建且 `--mcp` 冒烟通过，但 `EXE --check`（因本机 `8791` 被现有实例占用）与真实 GUI 托盘交互为 `NOT RUN`，且需完成正式版本升号 (`0.18.0`)、远端 CI 与发布页校验。 |
| C. AML 竞赛部署 | **CONDITIONAL GO** | 独立 `cv-aml`（`coding.json`）`smoke_check.py` 8/8、V1/V2/Scale-500 检索零退化、`.dockerignore` 已补齐；但 Docker 守护进程未运行（`Dockerfile.aml` 容器实机构建/重启持久性为 `NOT RUN`），且本地代理基准不代表官方参赛成绩。 |

## 2. 本阶段实际修复

1. **强制测试环境隔离**（`tests/_isolation.py` + `tests/test_isolation.py`）：路径归一化、Windows 大小写/目录联接与 `..` 逃逸拦截、净化危险环境变量并断开 `CV_VAULT_SVC` 服务发现、CLI 强制显式 `--vault <abs_path>`。
2. **Benchmark 缓存一致性**（`benchmarks/aml_bench/build_corpus.py` / `build_v2.py` / `run_bench.py` + `tests/test_aml_bench_cache.py`）：原子写入（`manifest.json` 最后替换）；复用前校验 `seed` / `generator` / `corpus_schema_version` / `chunk_policy` / `all_noise_levels` / `source_fingerprint` / 文件 SHA-256；报告区分 `requested_seed` / `actual_corpus_seed` / `cache_hit` / `cache_rebuilt` / `rebuild_reason`；Scale 按 `sessions_<n>/manifest.json` 独立隔离。
3. **Docker 构建上下文收敛**（`.dockerignore`）：排除 `.git`、`benchmarks`、`docs`、`tests`、`desktop`、`vault`、`dist`、`build`、缓存与数据库文件。

## 3. 验证状态总表

| 项目 | 状态 | 实测摘要 |
|---|---|---|
| 全量 `pytest`（干净隔离环境） | **PASS** | `548 passed, 1 skipped, 0 failed`（194.21s，Py 3.9.25，0 warning）；跳过 `test_cv_dsh.py:814`（无真实 `~/.dsh/sessions`） |
| 标准库零依赖 + CI 模块对齐 | **PASS** | `43 py-modules` / `45 hidden_imports`，`dependencies = []`，`ci.yml` 零漏列零多列 |
| CLI / MCP / Web + `/aml/*` / `cv-aml` | **PASS** | 隔离沙盒 8 条 CLI、MCP `v0.17.1` 8 工具往返、`cv serve` 鉴权与 `/aml/*` (`422/200/200/409`/隔离)、`coding.json` `smoke_check` 8/8 (107 ms) |
| AML 检索回归（`cv-ev-budget@2048`） | **PASS** | V1 dev `98.7% / 97.3% / 996.48`；V2 dev `92.7% / 88.0% / 1055.30`；Scale 500 `89.6% / 75.0% / 1705.75`（均 `0.000000` 差异，`req_seed == act_seed`） |
| 控制台 JS 检查 + Chromium 多视口 | **PASS** | `node --check`/run/unit 全过；`check_console_overflow.py` 50/50 OK；扩展探测 5 视口、空/数据态、亮/暗色 **0 溢出 / 0 JS 错误 / 0 API 失败** |
| Python Wheel 离线安装 | **PASS** | `context_vault-0.17.1-py3-none-any.whl`（535,446 B，61 条目，0 泄漏），离线 venv 导入与 `cv`/`cv-aml` 入口通过 |
| Windows EXE 隔离构建 & `--mcp` | **PASS** | `dist/rc/ContextVault.exe`（18,503,388 B / 17.65 MiB，SHA-256 `f3b40a67edaf8656382643c67a45a382b77ff315177806e4fb3bdb747c0543af`），TOC 43/43 + UI 齐全，`--mcp` 往返通过，0 残留 |
| `EXE --check` 与 GUI 托盘交互 | **NOT RUN** | 本机 `127.0.0.1:8791` 已有实例占用，为避免接触线上服务主动跳过 |
| Docker（`Dockerfile.aml`） | **NOT RUN** | 本机 Docker Desktop 守护进程未运行（按边界不自动启动） |
| GitHub Actions 远端 CI | **NOT RUN** | 未 push / 未建 PR |

## 4. 升级注意与已知限制

- 首次打开旧 Vault 会触发一次派生索引重建（`INDEX_VER 6 → 7`，1,000 快照 ~0.5 s，10,000 快照 ~14–28 s），原始快照与业务表不受影响（详见 Phase 2.5 报告）。
- `/aml/*` 缺少 `user_id` 时严格返回 `422`，不再回退个人默认 Vault。
- `EvidenceConfig` 代码默认值为 `total_budget=0, memory='boost'`；竞赛档 `coding.json`/`local.json` 显式钉住 `total_budget=2048, memory='off'`。

## 5. 审核通过后建议的本地合并命令（未执行）

```powershell
git -C E:\context-vault status --short --branch
git -C E:\context-vault merge --no-ff codex/aml-integration -m "merge: v0.18.0 release candidate (AML Phase 2.6)"
```
