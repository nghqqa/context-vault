# Context Vault v0.18.0 产品体验、官网优化与演示验收报告

- **分支 / 基线**：`codex/product-growth`（worktree: `E:\context-vault-product`，基线 `96a97ca`）
- **核心叙事**：「换一个 AI，之前解决过的问题也不用重新解决。」
- **数据来源声明**：全部视频、截图与端到端演示均运行在隔离临时合成 Vault（`D:\demo-projects\*`、`C:\Users\demo\.context-vault\vault`、`sk-demo-0000...placeholder`），未读取个人 Vault 或真实会话。

## 一、第一阶段用户路径审计发现与处理

| 优先级 | 问题 | 类型 | 处理状态 |
|---|---|---|---|
| **P0** | 官网卡片/下载区仍写「8 工具 MCP」、`README*.md` API 表格漏掉第 9 个工具 `vault_evidence`、`llms.txt` 停留在旧版 8 工具 / `17.8 MiB` / `292 tests` / `27 modules` | 实际复现 | 已全部修复为 9 工具、精确体积、`44` 模块与最新口径（历史更新日志 `v0.14.0` 原貌保留） |
| **P0** | `ContextVault.exe` 体积写成 `17.6 MiB`（实测 `18,543,921` B = `17.68 MiB` / `18.54 MB`），缺少 `.whl`（`567,929` B = `554.6 KiB`）本地安装说明及 SHA-256 校验入口 | 实际复现 | 已对照在线 GitHub Release `200 OK` 与 `SHA256SUMS.txt` 全量核实修正，并明确标注尚未发布到 PyPI |
| **P0** | 首版演示视频存在隐私路径暴露（`tutorial-3m` 运维页显示本机路径）与原生 `<dialog>` Top Layer 遮挡字幕条 | 实际复现（QA 拦截） | 已通过 `page.route()` 隐私 mock 与 `popover="manual"` + `MutationObserver` Top Layer 置顶修复并重录 v2 |
| **P1** | 官网首屏偏重术语罗列，缺少「换一个 AI 也不用重来」主叙事、三个真实场景、演示视频入口及「是否需要 Python / API Key / 云服务」直白回答 | 产品体验 | 已重构官网 Hero、新增 `01 · 三个真实场景`、`02 · 真实产品演示`（静音/封面/404 降级）、`04 · v0.18.0 真实界面预览` 及顶栏 `EN` 入口 |
| **P1** | `docs/USAGE.md` 存在两个重复的 `### 5.2` 章节标题；`docs/USAGE.en.md` 缺少普通搜索 vs 深度检索英文对照 | 实际复现 | 已修正为 `### 5.3` 并补齐英文对照引导 |
| **P1** | 控制台普通搜索 vs 深度检索区别不够直观；无结果态缺少一键切回普通搜索；跳入来源阅读器与生成交接包后缺少明确下一步提示 | 产品体验 | 已在 `tools/ui/` 做低风险轻量增强（不改后端/数据结构/检索逻辑） |
| **P2** | 首版 `promo-30s` 剪贴板写入报错 Toast、步骤角标轻压 Logo、官网 1440px 个别孤字断词 | 实际复现（QA 拦截） | 已授剪贴板权限、步骤角标居中、微调 `text-wrap: balance` 与断行 |
| **P2** | 重录 v2 中因红框 `transition: all .28s` 飞行动画，个别抽帧显示红框位于过渡位置（`tutorial-3m` 第 5 帧、`promo-30s` 第 5 帧） | 已知小瑕疵 | 已在脚本将 `#cv-demo-spot` 改为仅透明度过渡（后续重录即生效）；当前成片不影响理解与播放 |

> 未验证/建议后续评估（未直接实施）：英文用户界面 i18n 全量翻译（当前控制台为中文，已在官网和 `USAGE.en.md` 提供英文导览）、视频正式 CDN / GitHub Release 资产托管。

## 二、真实产品演示视频交付物（本地 `dist/`，未入 Git）

目录：`E:\context-vault-product\dist\product-demo-v0.18.0\videos\`

| 视频 | 文件名 | 分辨率 / 编码 | 时长 | 体积 | 字幕条数 | 黑屏帧 / 隐私命中 |
|---|---|---|---:|---:|---:|---|
| **A · 30 秒宣传版** | `context-vault-promo-30s.mp4` | `1920×1080` H.264 `yuv420p` 25fps | `31.88s` | `2.65 MB` | 6 | `0` / `[]` |
| **B · 80 秒官网演示版（推荐）** | `context-vault-demo-80s.mp4` | `1920×1080` H.264 `yuv420p` 25fps | `82.32s` | `6.37 MB` | 13 | `0` / `[]` |
| **C · 3 分钟入门教程** | `context-vault-tutorial-3m.mp4` | `1920×1080` H.264 `yuv420p` 25fps | `173.48s` | `10.31 MB` | 17 | `0` / `[]` |

配套产物：同名 `.srt` 外挂字幕（3 份）、`posters/poster-*.{png,webp}`（3 套，WebP 已同步 `docs/site/`）、`screenshots/01..09_*.{png,webp}`（9 套，精选 3 张 v0.18.0 WebP 已同步 `docs/site/`）、`terminal_transcript.txt`（真实 CLI/MCP 输出）、可复现脚本 `scripts/build_demo_videos.py` / `scripts/preview_site.py` / `scripts/verify_product_release.py`。

## 三、自动化与多视口验收结果

- `python -m pytest tests/test_improvements.py tests/test_cv_evidence.py tests/test_evidence_service.py tests/test_cli_evidence.py tests/test_build_manifest.py tests/test_mcp_server.py -q`：**86 passed**
- `tools/check_console_js.py` (`emit` / `run` / `unit`)：**全部通过**（含 `E1-E5` 深度证据检索、XSS 转义、交接包双模式、过期响应丢弃）
- `tools/check_console_overflow.py`：**5 档视口 × 全部面板零溢出**
- `desktop/sync_site.py --dry-run --expect-version 0.18.0`：**通过**（含 6 张新增轻量 WebP）
- `scripts/verify_product_release.py`（`390 / 768 / 1024 / 1440 / 1920`）：
  - 官网根路径与 GitHub Pages `/context-vault/` 子路径 × 浅/深色：**20/20 零横向溢出、0 控制台错误**
  - 视频播放器实播：`readyState=4`、`videoWidth=1920`、`muted=true`；模拟 MP4 404 时平滑降级回封面与截图说明
  - 控制台空 Vault 新手向导、深度检索对比说明、无结果一键切回普通搜索、项目作用域过滤（`phoenix-api` 未混入 `orbit-web`）、来源定位提示条、交接包预览与下一步引导：**全部通过、0 控制台错误**
- 独立视觉 QA 子代理复审（3 张 6 帧联系表 + 1440px/390px 首屏截图）：无黑屏/空白帧、无中文乱码、隐私路径已清除、抽屉字幕置顶修复、Logo 无遮挡、官网首屏布局与移动端适配良好。

## 四、正式视频托管建议

大体积 MP4（合计 `19.33 MB`）未提交进 Git。推荐在确认发布后选择其一：
1. 将 3 个 MP4 与 `.srt` 作为独立附件上传至 GitHub Release `demo-media-v0.18.0`（或对象存储/CDN），并更新 `docs/site/index.html` 中 `DEMOS.*.src`；
2. 若在独立官网 Nginx 部署，直接放置于 `/var/www/vault-website/media/` 并开启 `Accept-Ranges`（GitHub Pages 仍可指向独立域名 `https://vault.nghqqa.cn/media/...`）。

## 五、本地预览方式

```powershell
python E:\context-vault-product\scripts\preview_site.py --port 8799 --open
```

支持 HTTP Range 拖动进度条，同时提供根路径（`http://127.0.0.1:8799/`）与 GitHub Pages 子路径（`http://127.0.0.1:8799/context-vault/`）预览。
