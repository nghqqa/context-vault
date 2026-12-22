# Context Vault v0.18.0 产品上线准备、视频验收与 v0.18.1 候选评估报告

- **分支 / 基线**：`codex/product-growth`（worktree: `E:\context-vault-product`，主线 `main @ 96a97ca`，上一提交 `dec16e2`）
- **协作边界**：未修改 `E:\context-vault`（`main`）、`E:\context-vault-phase3`（AML Phase 3.5）与创意线目录 `E:\context-vault-creative`（当前不存在）。
- **核心叙事**：「换一个 AI，之前解决过的问题也不用重新解决。」
- **数据来源声明**：全部演示与验收均运行在隔离临时合成 Vault（`D:\demo-projects\*`、`C:\Users\demo\.context-vault\vault`、`sk-demo-0000...placeholder`）；**已额外发现并记录** `tutorial-3m` 空库页一处宿主机 `ZCODE_DB` 数字聚合（`27,258` tokens）泄漏，见 §1.3。

---

## 一、媒体成品与 108 帧密集视觉 QA（定位已调整）

目录：`E:\context-vault-product\dist\product-demo-v0.18.0\`（未入 Git；上一版 v2 备份在 `backups\v2-before-spot-fix\`）
配套清单：`manifest.json`、`SHA256SUMS.txt`、`.srt`（3 份）、`.vtt`（3 份）、`posters\poster-*.{png,webp}`（3 套）、`screenshots\01..09_*.{png,webp}`（9 套）、`terminal_transcript.txt`。

### 1.1 最终媒体规格与 SHA-256

| 新定位 | 文件名 / 指纹远端名 | 编码 / 分辨率 / FPS | 时长 | 体积 | 字幕 (SRT/VTT) | SHA-256 |
|---|---|---|---:|---:|---:|---|
| **开发者功能速览** | `context-vault-promo-30s.mp4`<br>`context-vault-promo-30s.v0.18.0.f2a15c01.mp4` | H.264 High L4.1 `yuv420p` · `1920×1080` · 25fps · `faststart` | `31.44s` | `2.27 MB` | 6 / 6 | `f2a15c01c96f39e2d436038c17b807648a2a129066a96c8890175818a3d9d653` |
| **技术功能演示（默认预览）** | `context-vault-demo-80s.mp4`<br>`context-vault-demo-80s.v0.18.0.8bba764e.mp4` | H.264 High L4.1 `yuv420p` · `1920×1080` · 25fps · `faststart` | `82.32s` | `6.37 MB` | 13 / 13 | `8bba764e5f76d552c188898dfb1ef13b1f90d0ebcdebbcf696bca43a39854fb1` |
| **开发者进阶教程** | `context-vault-tutorial-3m.mp4`<br>`context-vault-tutorial-3m.v0.18.0.c5ddb59f.mp4` | H.264 High L4.1 `yuv420p` · `1920×1080` · 25fps · `faststart` | `175.48s` | `9.91 MB` | 17 / 17 | `c5ddb59f8b5046c70124089014b845a2db8696ae1138dc2235d85d9943b774a4` |

> 三部视频不再作为最终品牌主宣传片；`45–60s` 品牌故事片（`brandFilm`）与 `15s` 宣传短片（`quickLook`）已由独立创意线制作，并在官网 [index.html](site/index.html) 预留 `enabled: false` 配置槽位。

### 1.2 红框过渡修复与重新录制

- 已在 `scripts/build_demo_videos.py` 生效 `#cv-demo-spot` 仅透明度过渡 + 新增 `spot_selector()` 先滚入视口再取框 + 自动生成 `.vtt` 字幕 + `--skip-shots` 参数 + `install_privacy_mocks()` 剥离 `/ledger` 中的宿主机 `zcode_usage`。
- 按增量原则仅重录了 `promo-30s` 与 `tutorial-3m`（`demo-80s` 复用既有成品并补生成 `.vtt`）；3 张较旧的 `docs/site/*.webp`（`poster-demo-80s`、`demo-deep-search-dark`、`demo-handoff-preview`）已从 `dist/` 同步对齐。
- 未覆盖创意线可复用的源素材备份；未来若重录建议写入新版本目录（如 `dist/product-demo-v0.18.1/`）。

### 1.3 108 帧密集视觉 QA 审计结论（独立只读子代理复审 11 张联系表）

- **自动检查**：`promo-30s`（18 帧）/ `demo-80s`（39 帧）/ `tutorial-3m`（51 帧）全部 `0` 黑屏帧、`faststart=true`、SRT/VTT 条数 100% 一致、文本/字幕隐私正则 `[]` 命中、`terminal_transcript.txt` 隐私命中 `[]`。
- **隐私检查**：无真实用户名（`ngh`）、无 `E:\context-vault` 路径、无个人对话内容、无真实 API Key/Token。
- **检出的真实问题（未反复重录打磨，已诚实记录）**：
  1. **[P0 数值隔离] `tutorial-3m` 空库页 KPI 显示 `27,258` tokens**：根因是 `tools/cv_server_common.py:155` 直接读取宿主机 `_cv().ZCODE_DB` 汇总（**仅泄漏数字，无文本/路径/密钥**）。`build_demo_videos.py` 已在 `/ledger` mock 中剥离 `zcode_usage` 供后续新目录重录；**建议 `tutorial-3m` 暂勿直接对外发布**。
  2. **[MAJOR] `demo-80s` / `tutorial-3m` 开头 `0.3s` 闪现浅色 UI 帧**（`promo-30s` 正常）。
  3. **[MAJOR] 打开「查看来源」抽屉时底部字幕条遮挡 `ASSISTANT #2` 下半部**（`demo-80s` `c08-M..c09-S`、`tutorial-3m` `c11-M`）。
  4. **[MAJOR/MINOR] 顶部步骤胶囊紧贴 `深度检索` 聚焦框上沿**；片尾静止页仍残留鼠标指针；`tutorial-3m` 封面写 5 步而角标为 `1/7..7/7`。
- **各片处置建议**：
  - `promo-30s`：**最干净（PASS with minor polish）**，可作开发者功能速览候选。
  - `demo-80s`：**条件通过**，可作临时内部预览，对外正式托管前建议在新目录修开头闪帧与抽屉字幕高度。
  - `tutorial-3m`：**待修**，对外发布前需在新目录重录以清零空库 `27,258` 与抽屉遮挡。

---

## 二、正式版（v0.18.0）一致性核对

`codex/product-growth` 相比正式版 `v0.18.0`（`96a97ca`）改动了 5 个前端文件（`tools/ui/console.{html,css}`、`console_evidence.js`、`console_overview.js`、`console_reader.js`）：

1. 检索模式切换按钮悬停 `title` 提示；
2. 深度检索空态 `.ev-diff-grid`（普通搜索 vs 深度检索对比）与 3 个示例检索词按钮；
3. 无结果态「切到普通搜索试试」按钮；
4. 来源阅读器 `.ev-src-banner` 定位提示条 + Toast；
5. 交接包弹窗底部 `#ev-ho-next` 下一步指引；
6. 空库 3 步新手引导卡重排（`② 深度检索与交接经验`，`③ 接入 MCP 或同步账本`）。

> **结论**：当前下载到的正式版 `v0.18.0` EXE **不含**上述 6 项控制台 UX 细节。官网 `#demo` 与 `#console` 已明确标注其对应 `v0.18.1` 候选 UX 优化；**推荐发布 `v0.18.1` 与新官网/视频同步对齐**。

---

## 三、视频正式托管方案与服务器只读预检

- **独立官网只读实测（2026-12-22）**：
  - `https://vault.nghqqa.cn/` → `200 OK`、`nginx`、`Cache-Control: no-cache, must-revalidate`、无 `CORS` 头；**注**：线上 Nginx 响应注入了自建统计脚本 `https://tongji.nghqqa.cn/pulse.js`（仓库内 `docs/site/index.html` 本身零追踪脚本）。
  - `https://vault.nghqqa.cn/robots.txt` 与 `/sitemap.xml` → `200 OK`、`Accept-Ranges: bytes`、`Cache-Control: public, max-age=3600`。
  - `https://vault.nghqqa.cn/media/` → `404 Not Found`（符合尚未上传预期）。
  - `https://nghqqa.github.io/context-vault/` → `200 OK`、`Access-Control-Allow-Origin: *`。
- **新增部署脚本**：`scripts/deploy_media.py`（纯 Python 标准库）：
  - 默认 `--dry-run`，需显式 `--apply` 与 `--host`（或 `CV_MEDIA_HOST` / `CV_SITE_HOST`）才执行远端写入；
  - 无硬编码 IP/用户名/凭据；远端备份置于 webroot 外 `/var/backups/context-vault-media/<ts>`；
  - 内容指纹命名 `<stem>.v0.18.0.<sha8>.<ext>`、增量 SHA-256 跳过未变更文件、临时文件上传 + 失败清理 + 原子 `mv -f` + `--rollback <backup_id>`；
  - 不修改 Nginx/SSL/DNS，不重启服务，不删除其他媒体或站点文件；内置 `--verify-url` 校验 HTTP 200 / Content-Type / Range 206 / CORS / VTT / HTTPS / Cache-Control。
- **线上 `Nginx` 最小建议配置（未授权不得修改）**：对 `/media/` 增加 `Access-Control-Allow-Origin "https://nghqqa.github.io";`（或 `*`）、确保 `types { text/vtt vtt; }` 存在、对指纹文件名设 `add_header Cache-Control "public, max-age=31536000, immutable";`、`add_header Accept-Ranges bytes;`（如已默认开启可省略）。
- **自动更新隔离**：`desktop/tray_app.py:572` 查询 `releases/latest`。因媒体托管在 `vault.nghqqa.cn/media/`，**不会**干扰软件最新版本识别。

---

## 四、官网最终产品体验、SEO 与可访问性验收

- **第一屏**：主叙事清晰、Windows EXE 下载入口醒目、免 Python / 零 API Key / 仅本机一目了然；已补齐**可选外部增强服务边界说明**（`text-wrap: balance`）与直达演示/安装入口。
- **三场景决策路径**：A/B/C 均已补充直达下一步的行动链接（Scenario C 直切交接包截图 tab）。
- **下载与安装**：EXE（`17.68 MiB` / `18,543,921 B`）、Wheel（`554.6 KiB` / 标注**尚未发布到 PyPI**）、完整 64 位 SHA-256 与 `SHA256SUMS.txt`、源码安装、MCP 9 工具、**旧版升级/自动更新/数据存储路径**（`~/.context-vault/vault/`）均已核对补齐；未宣传任何 Phase 3 未合并能力。
- **播放器架构**：默认 `demo80`（技术功能演示），支持切换 `promo30` / `tut3m`；已预留 `brandFilm` / `quickLook`（`enabled: false`）；`preload="none"`、`muted`、`playsinline`、`crossorigin="anonymous"`、`<track kind="subtitles">` `.vtt` 外挂字幕、MP4/VTT/SRT 下载入口、404 优雅降级；**`PUBLIC_MEDIA_READY=false`**，上线前不请求不存在的远端地址。
- **SEO & A11y**：`title` / `description` / `canonical` / `robots` / `og:*` / `twitter:*` / `JSON-LD` / `robots.txt` / `sitemap.xml` / 全图 `alt` / 移动端点击热区 / 零追踪脚本全部通过 **17/17** 静态核验；`site_final_1440/390_{light,dark}.png` 视觉 QA **PASS**。
- **本地预览**：`python E:\context-vault-product\scripts\preview_site.py --port 8799 --open`（支持 HTTP Range、`.vtt` MIME、CORS 与 `/context-vault/` 子路径）。

---

## 五、v0.18.1 发布候选评估与隔离构建

### 5.1 评估结论：**建议发布 `v0.18.1`**

- **用户可感知改进**：6 项直接 UX 优化（引导对比卡、示例词、无结果一键切回普通搜索、来源定位提示条、交接下一步引导、空库引导顺序），新手首屏理解成本明显下降。
- **兼容性与风险**：仅改 `tools/ui/`（5 文件，零后端逻辑/数据结构/索引/配置迁移变化），**无破坏性变更、风险极低**。
- **核心理由**：让用户下载到的 EXE/Wheel 与官网截图及演示视频保持 1:1 一致，彻底消除「下载后找不到演示中引导功能」的落差。
- **顺带建议（可选评估）**：是否一并修复 `cv_server_common.py:155` 空库时仍展示宿主机 `ZCODE_DB` token 合计的问题。

### 5.2 v0.18.1 Release Notes 草案

> **Context Vault v0.18.1 — 控制台深度检索引导与交接体验优化**
> - 深度检索空态新增「普通搜索 vs 深度检索」对比说明与示例检索词按钮；
> - 无结果态新增「切到普通搜索试试」一键回退按钮；
> - 来源阅读器抽屉新增高亮定位提示条，明确关闭后保留检索与勾选状态；
> - 任务交接包预览弹窗底部补充下一步使用引导；
> - 优化空库 3 步新手向导顺序，将深度检索与交接前置；
> - 零数据结构变更、无需迁移，覆盖升级即用。

### 5.3 隔离候选构建验证结果（未修改正式版本号、未签发）

> 注：`desktop/build.py --version` 仅**校验**而非覆盖 `cv.VERSION`，因此本次候选构建内部版本号仍为 `0.18.0`，存放于独立目录 `dist\candidate-v0.18.1-preview\`，未覆盖正式产物，未结束运行中的生产 `ContextVault.exe`。

- **Wheel 候选**：`context_vault-0.18.0-py3-none-any.whl`（`570,117 B`，SHA-256 `ebc426774901df677a30e64cd0b84e01ad6fd73e3ec3d374c04d4e56673db60f`）——隔离 `--target` 安装与导入冒烟通过，确认含 `ev-diff-grid` / `ev-ho-next` / `ev-src-banner` 与 9 工具 MCP。
- **EXE 候选**：`ContextVault.exe`（`18,544,390 B` / `17.69 MiB`，SHA-256 `800bc2dfcde36fb87c8c3577e7f961f68cb6924e10f14086f18b3f015c6bb4f5`）——`--no-kill --no-regen-ico --no-icon-cache` 构建，`release.smoke_test_exe()` 通过（`--check --vault <tmp> --port 0` OK、`--mcp` 9 工具 OK、`44` 个 `py-modules` 全覆盖）。

---

## 六、正式回归测试总表（全部实测通过）

| 检查项 | 结果 |
|---|---|
| `python -m pytest tests/ -q` | **578 passed, 1 warning** (`226.65s`, `rc=0`) |
| `tools/check_console_js.py` (`emit`/`run`/`unit` + `node`) | **syntax/run/unit 全部 `rc=0`**（含 `E1-E5` 深度检索、`MB1-MB5`、`SM1-SM5`、`S1-S8`） |
| `tools/check_console_overflow.py` | **50/50 零溢出**（`380/900/1000/1440/2560` × 10 视图） |
| 44 模块纯标准库导入校验 | **OK**（零第三方依赖） |
| 9 个 MCP 工具集合校验 | **完全匹配**（`vault_evidence` 等 9 工具） |
| 隔离 CLI 冒烟 (`--help`/`init`/`evidence`/`handoff --query`) | **全部 `rc=0`** |
| `scripts/verify_product_release.py`（官网 5 档 × 根/子路径 × 浅/深色） | **0 溢出、0 断图（含全部 Tab 懒加载图片）、0 JS 错误、0 4xx/5xx** |
| 官网视频播放器实测（3 Tab 切换 + `.vtt` 字幕 + 404 降级） | **3/3 `readyState=4`, `1920×1080`, `muted=true`, 404 平滑降级** |
| 控制台 5 档 × 浅/深色 × 7 业务状态 | **全部通过、0 JS 错误** |
| `desktop/sync_site.py --dry-run --expect-version 0.18.0` | **通过**（15 个静态文件，不触碰 `media/`） |
| `scripts/deploy_media.py`（dry-run + 脱敏/路径防护检查） | **通过**（12 个指纹资产，默认零远端写入） |

---

## 七、推荐正式上线顺序与回滚方案

1. **决策媒体与版本**：决定是否由创意线接手最终 `brandFilm` / `quickLook`，以及是否批准先在新目录重录 `demo-80s` / `tutorial-3m`（修复 `27,258` 空库数字、开头闪帧与抽屉遮挡）。
2. **授权发布 `v0.18.1`（推荐）**：在独立发版步骤中对齐 `cv.py` / `mcp_server.py` / `pyproject.toml` 为 `0.18.1`、编写正式 `docs/release-notes-v0.18.1.md`、更新官网下载链接与 SHA-256、重新隔离构建 EXE + Wheel 并冒烟，再走正常 `main` 合并 + Tag + GitHub Release（先发布软件，消除「新界面未上线」空窗期）。
3. **授权服务器 Nginx 最小配置与上传媒体**：确认 `/media/` 的 `CORS` / `text/vtt` / `Cache-Control` 就绪 → `python scripts/deploy_media.py --host <host> --apply` 上传指纹文件并确认 `verify_public_media` 全部 `all_ok: true`（零死链空窗期）。
4. **启用官网媒体配置**：将 `docs/site/index.html` 中已核验的 `remoteMp4/Vtt/Srt` 填入对应槽位并置 `PUBLIC_MEDIA_READY=true`（品牌片交付后再置 `brandFilm.enabled=true`）。
5. **合并推送与双站验收**：合并 `codex/product-growth` → 推 `main` → 等 GitHub Actions CI & Pages → 校验 `https://nghqqa.github.io/context-vault/` → `desktop/sync_site.py --host <host> --expect-version <ver>` 同步 `https://vault.nghqqa.cn/` → 双站点真实播放/拖动/字幕/跨域/移动端验收。
6. **回滚方案**：媒体执行 `scripts/deploy_media.py --host <host> --rollback <backup_id> --apply`（或将 `PUBLIC_MEDIA_READY` 切回 `false` 重同步 HTML，保留截图降级）；官网回退上一提交重跑 `sync_site.py`；软件如异常则保留 `v0.18.0` Release 为 `latest` 并撤回新 Tag/Release 标记。

## 八、待你最终授权事项

- 是否批准发布 **`v0.18.1`**（以及是否顺带修复 `cv_server_common.py` 空库读取宿主机 `ZCODE_DB` 数字聚合）？
- 现有 `demo-80s` / `tutorial-3m` 是否先维持不上传、等待新目录修复或品牌创意线成品？`promo-30s` 是否需随媒体试上线？
- 生产服务器 SSH 主机、`/media/` 目录与 Nginx `CORS` / `text/vtt` / `Cache-Control` 配置变更授权。
- `git merge main`、`git push`、打 Tag、创建 GitHub Release 与替换正式版本号授权。
