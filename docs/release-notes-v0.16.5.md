# Context Vault v0.16.5

这次更新全面开源 Windows 托盘程序与构建脚本（`desktop/`），修复检索索引同秒原地改写漏检，并完成核心引擎模块解耦。

## 桌面托盘全面开源与构建保障

- Windows 托盘源码、品牌图标与打包/发布脚本正式迁入开源目录 `desktop/`（`tray_app.py`、`tray_ui.py`、`build.py`、`release.py`、`sync_site.py`、`assets/icon.ico`），同时对站点同步脚本脱敏，改为通过 `--host` 或环境变量 `CV_SITE_HOST` 指定目标主机。
- `desktop/build.py` 改为直接从 `pyproject.toml` 读取 `[tool.setuptools].py-modules` 作为唯一数据源；`desktop/release.py` 冒烟阶段新增对 `ContextVault.exe` 内置模块目录的 100% 覆盖校验。

## 检索索引可靠性修复

- `search_index.db` 升级至 `INDEX_VER = 6`：文件变更指纹与 `sid_mtimes` 表由整数秒升级为 `(mtime_ns, size)` 纳秒时间戳与文件大小双校验，修复已有快照在同一秒内被原地改写时 `rebuild()` 漏检的问题。
- 索引单文件解析时前置 `stat()` 消除读盘竞态，并在全量与增量重建路径直接复用已扫描的谱系父快照，避免每份快照重复读取 4 KiB 文件尾。
- 首次从旧版索引升级后会触发一次全量重建，完成后恢复增量更新。

## 核心引擎模块解耦

- 彻底消除 `tools/` 全部 7 对循环依赖，将模块依赖图收敛为严格 DAG（并纳入 `pytest` 永久 AST 强连通分量回归检查）。
- 按领域拆分 `cv_server.py`（`cv_server_{common,assets,migrate,ops}`）、`cv_migrate.py`（`cv_migrate_{brief,core,batch}`）与 `cv_skills.py`（`cv_skills_core`），保持纯 Python 3.9+ 标准库零第三方依赖与完整向后兼容。

Windows 用户可在托盘菜单选择「检查更新」，或下载下方的 `ContextVault.exe`，用 `Get-FileHash .\ContextVault.exe -Algorithm SHA256` 与 `SHA256SUMS.txt` 核对。

## English

Context Vault v0.16.5 open-sources the Windows system tray app and packaging scripts under `desktop/` (with host settings externalized via `CV_SITE_HOST`), aligns `desktop/build.py` directly with `pyproject.toml` `py-modules`, and verifies complete module coverage inside the built `ContextVault.exe` during release smoke tests.

The search index (`INDEX_VER = 6`) now tracks `(mtime_ns, size)` instead of whole seconds to catch same-second in-place snapshot overwrites, stats files before reading to close the read race, and reuses scanned parent lineage to avoid redundant 4 KiB tail reads (existing indexes rebuild once on upgrade). Core modules (`cv_server`, `cv_migrate`, `cv_skills`) were split and all circular imports under `tools/` were removed with a permanent zero-cycle AST test while keeping zero third-party dependencies.
