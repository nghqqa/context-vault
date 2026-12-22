# Context Vault v0.18.1 发布候选验收与分批上线记录

- **分支**：`codex/product-growth`（worktree: `E:\context-vault-product`，主线基线 `main @ 96a97ca` / `v0.18.0`）
- **品牌主语**：「AI 可以换，进度不用重来。」（*Switch AI. Keep your progress.*）
- **隔离边界**：未修改 `E:\context-vault`、`E:\context-vault-creative`、`E:\context-vault-phase3`、`E:\context-vault-aml`、`E:\context-vault-integration`；未集成任何未验收 Phase 3 算法；未触碰生产 `ContextVault.exe` 或真实用户 Vault。

---

## 一、前向提交与分批发布架构（防止 Pages 抢跑断链）

`pages.yml` 仅在 `push` 到 `main` 且改动 `docs/site/**` 时触发；`ci.yml` 在 `push main` / `pull_request` 触发。为彻底避免 v0.18.0 曾出现的「Pages 先于 Release 更新导致下载 404」问题，本次用清晰的前向提交拆分为三阶段：

- **Stage A（软件发布提交）**：`adf7467`（含前一提交 `d55b9d3`）
  - 内容：版本号升至 `0.18.1`、`docs/release-notes-v0.18.1.md`、P0 空库/隔离 Vault `ZCODE_DB` 统计隔离修复、P0 官网未托管媒体零播放按钮/零无效请求修复、品牌文案对齐、`snapInputTimer` 防抖竞态修复及全部新增测试；**此提交中官网下载链接仍指向已在线的 `v0.18.0`**。
  - 验证：`desktop/release.py` `check_version_alignment("0.18.1", check_site=False)` 通过。
- **Stage B（GitHub Release，待授权）**：
  - 在 Stage A 提交上打 annotated tag `v0.18.1`，上传 `dist\v0.18.1-rc2\` 三件套并核验线上 `200 OK` 与 `SHA256SUMS.txt`。
- **Stage C（官网下载入口切换提交）**：本记录所在 HEAD 提交
  - 内容：官网、`README*.md`、`docs/USAGE*.md`、`llms.txt` 的最新下载链接/字节数/SHA-256 切换至 `v0.18.1`（保留历史 `#v0.18.0`）；5 个视频槽位仍保持 `hosted: false`（零死链）。
  - 验证：`desktop/release.py` `check_version_alignment("0.18.1", check_site=True)` 通过。

> **合并提示**：正式上线时**禁止直接一次性合并 HEAD 到 `main`**，应先 `git merge --no-ff adf7467`（Stage A）→ 推 `main` → 等 CI → 执行 Stage B Release → 确认下载 200 OK 后再合并 Stage C 提交推 `main`。

---

## 二、P0 修复核验结果

### 2.1 空库 / 隔离 Vault 显示宿主机 `27,258` tokens（已根治）

- **根因**：`tools/cv_server_common.py` 无条件直读 `_cv().ZCODE_DB`，且 `tools/ui/console_overview.js` 将宿主机 `zcode_usage` 强行叠加进概览第 3 张 KPI 卡。
- **修复**：
  - 后端新增 `_zcode_usage_source()`（零数据库/索引迁移）：自定义/隔离 Vault 默认不打开宿主机 `~/.zcode/cli/db/db.sqlite`（返回 `zcode_usage: {}`、`zcode_usage_scope: "disabled_isolated"`）；默认个人主库（`~/.context-vault/vault` 或仓库 `vault/`）与显式重定向路径保留读取并标注 `host_global` / `explicit_override`；缺失/损坏降级 `{}`；恒返回 `zcode_included_in_owned: false`。
  - 前端概览 KPI 更名为 **「当前 Vault 输入」**，仅计当前 Vault 自身 `owned.input_effective`；宿主机外部 `zcode_usage` 仅在配额区底部独立展示并标注「非当前 Vault 统计」。
  - `tools/check_console_js.py` 的 `B04`/`Q1e` 与新增 `tests/test_ledger_isolation.py`（5 项函数覆盖全部 9 个隔离场景）均通过。
- **最终产品语义**：当前 Vault 的统计永远严格局限于本库快照；外部工具全局库仅作为默认主库配额区底部的显式参考信息。

### 2.2 官网未托管视频误导性播放按钮（已根治）

- `docs/site/index.html` 中 5 个角色（`brandFilm`、`quickLook`、`demo80`、`promo30`、`tut3m`）全部改为独立 `enabled` + `hosted` 配置项。
- **未托管视频隐藏 `#demo-poster-btn`，改为显示 `#demo-still` 实拍截图与文字说明，且零 MP4/VTT/SRT 网络请求**；字幕加载失败仅显示 `#demo-sub-note` 非阻塞提示而不中断播放；全部停用或无可用视频时自然退化为截图预览。
- 新增真实浏览器测试 `tests/test_site_media_matrix.py` 覆盖全部 7 种矩阵（无视频 / 仅品牌片 / 仅技术演示 / 部分托管 / 全部 5 角色 / 视频 404 / 字幕 VTT 404），全部通过。

### 2.3 端到端发现的额外 UI 竞态缺陷（已修复）

- 清空普通搜索框后 180ms 内切到「深度检索」时，未取消的 `snapInputTimer` 会触发 `loadSnaps()` 重置 `evMode=false` 并覆盖界面。
- 已在 `console_evidence.js` 的 `setSnapSearchMode()` 取消 `snapInputTimer`，并在 `console_snapshots.js` 的 `snapSearch()` / `renderSnaps()` `await` 后补齐模式守卫，已通过 Chromium 端到端竞态测试并据此重建 `v0.18.1-rc2`。

---

## 三、v0.18.1 正式构建候选产物（冻结提交 `adf7467`）

输出目录：`E:\context-vault-product\dist\v0.18.1-rc2\`（已保留 `dist\v0.18.1-rc1\`、`dist\candidate-v0.18.1-preview\`、`dist\product-demo-v0.18.0\` 未动）

| 产物 | 绝对路径 | 字节数 | SHA-256 |
|---|---|---:|---|
| **Windows EXE** | `E:\context-vault-product\dist\v0.18.1-rc2\ContextVault.exe` | `18,544,864` (`17.69 MiB`) | `6031492df392bb18046ec419aef12c93b1e6ead3ee3c83230baf777b5d2141d3` |
| **Python Wheel** | `E:\context-vault-product\dist\v0.18.1-rc2\context_vault-0.18.1-py3-none-any.whl` | `570,975` (`557.6 KiB`) | `24c8264ab0ed089dc1c8e79b7477272f5e7cb3baeea39064ca2081779a937939` |
| **SHA256SUMS.txt** | `E:\context-vault-product\dist\v0.18.1-rc2\SHA256SUMS.txt` | Line 1 EXE / Line 2 Wheel | `cv_ops.parse_sha256sums()` 校验匹配 |

- 构建参数：`--version 0.18.1 --no-kill --no-regen-ico --no-icon-cache --no-sha256`（独立 temp `workpath`/`specpath`）。
- 版本一致性：`cv.VERSION`、`mcp_server.SERVER_VERSION`、`pyproject.toml`、`importlib.metadata`、`cv --version`、`EXE --check`、`EXE --mcp serverInfo.version` 全部为 **`0.18.1`**；注：`desktop/build.py` 当前未嵌入 Win32 `--version-file` PE 资源，版本由运行时 `cv.VERSION` 统一提供。

---

## 四、测试与未执行项

| 检查项 | 结果 |
|---|---|
| `python -m pytest tests/ -q`（Stage A `d55b9d3`） | **584 passed in 225.38s**（0 warning） |
| `tests/test_ledger_isolation.py` + `tests/test_site_media_matrix.py` + `test_release_smoke.py` + `test_release_integrity.py` + `test_build_manifest.py` | **33 passed**（全部通过） |
| `tools/check_console_js.py` + Node（`rc2` / `adf7467` 含防抖修复） | **syntax / run / unit 全部 `rc=0`**（含更新后的 `B04` / `Q1e` / `E1-E5`） |
| `tools/check_console_overflow.py`（5 档视口 × 10 视图） | **50/50 零溢出** |
| `rc2` EXE 隔离冒烟（`--check --vault <tmp> --port 0` / `--mcp` 9 工具 / 44 模块） | **PASS** |
| `rc2` Wheel 全新隔离 `--target` 安装与版本/UI/MCP 导入 | **PASS** |
| 自动更新 `parse_sha256sums()` + `select_release_assets()` | **PASS** |
| 官网 5 档视口（390/768/1024/1440/1920）× 根/子路径 × 浅/深色 | **PASS（0 溢出、0 JS 错误）** |
| 控制台 E2E（空库 KPI=0 / 快切竞态 / 示例词 / 来源提示条 / 脱敏交接 / 主题 / 重启） | **PASS（`adf7467` 实测）** |
| `sync_site.py --dry-run --expect-version 0.18.1` / `deploy_media.py` dry-run | **PASS**（见最终提交校验） |

### 明确标记 `NOT RUN` 的非阻塞项目

1. **真实 Windows 托盘 GUI 交互手测（`NOT RUN`）**：`desktop/tray_app.py` 会自动扫描默认 `HOME` 并在共享桌面创建 `pystray` 图标，为严守不干扰生产实例（PID 32776 / 37776）边界，未启动第二个交互式托盘实例。建议人工在测试账号或沙箱 `HOME` 中核验：启动托盘 → 确认菜单显示 `v0.18.1` → 打开控制台 → 切换主题 → 退出托盘。
2. **重录 `demo80` / `tut3m`（`NOT RUN` / 非阻塞）**：当前机器同时存在创意线 `node` 进程；软件 RC2 已独立完成，技术视频可在创意线空闲后按新目录 `dist/product-demo-v0.18.1/` 增量重录，不影响 `v0.18.1` 软件发布。
3. **AML Holdout（按要求 `NOT RUN`）**：本次纯产品发布未触碰任何 AML 评测数据。

---

## 五、发布阻塞与待最终批准操作

- **软件发布阻塞**：**无**（`v0.18.1-rc2` 已就绪）。
- **需你最终批准**：
  1. 是否按 Stage A (`adf7467`) → push `main` → 等 CI → Stage B (`v0.18.1` Tag + 上传 `rc2` 三件套) → Stage C (官网下载入口切换提交) 执行上线；
  2. 是否在人工沙箱完成托盘 GUI 快速手测；
  3. 品牌片交付与 `/media/` Nginx `CORS` / `text/vtt` / `Cache-Control` 就绪后再授权 `deploy_media.py --apply` 与开启对应 `hosted: true`。
