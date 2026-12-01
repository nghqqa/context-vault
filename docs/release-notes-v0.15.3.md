# Context Vault v0.15.3 — Pure Local Static Dashboard, `/dashboard` Route, Dark AA Calibration & Live Website Screenshots

> **EN** | Final feature-complete closure release following `v0.15.2`: eliminates the last legacy `headroom` dependency from the offline static Token Dashboard (`tools/cv_ops.py`, `tools/ui/dashboard.html`) by switching all summary cards, model rankings, and monthly timelines directly to local `usage_events` + built-in pricing estimates; registers the `GET /dashboard` HTTP route (`tools/cv_server.py`) so the Web Console command palette opens the static dashboard cleanly instead of returning 404; calibrates dark-mode red emphasis contrast (`#ff786e` / `rgba(255,100,90,.11)`) to WCAG AA across Console, Dashboard, and website; and ships real 1440px WebP Console screenshots, `favicon.ico` / `apple-touch-icon.png`, and `content-visibility: auto` rendering optimization on the project website.

> **中文** | `v0.15.2` 之后的正式封板收官版本：彻底移除离线静态 Token 经济面板（`tools/cv_ops.py`、`tools/ui/dashboard.html`）对已下线 `headroom` 账本的依赖，改为直读纯本地多端账本 `usage_events` 与内置价表计算模型明细、月度走势及缓存折扣节省（并在 `file:///` 下防误跳）；在 `tools/cv_server.py` 补齐 `GET /dashboard` 路由修复控制台 `Ctrl/Cmd+K` 打开独立面板 404 问题；统一校准控制台、静态面板与官网的暗色模式强调红文字对比度至 WCAG AA 达标（`#ff786e`）；并在官网加入 3 张 1440px WebP 真机截图、`favicon.ico`/`apple-touch-icon.png`、首屏 `content-visibility: auto` 优化及文档对齐。

## ✨ Highlights / 更新亮点

- **Pure Local Multi-Client Static Dashboard (`tools/cv_ops.py`, `tools/ui/dashboard.html`, `tests/test_cv_ledger.py`)**:
  - Added `_fmt_tok()` and `render_dashboard_html()` for `cmd_dashboard()`, completely dropping `ledger_events` (`headroom-lifetime` / `compression`) queries in favor of read-only aggregation over `usage_events` (gracefully degrading when fresh/legacy vaults lack the table) and aligning cache-discount savings with `cv_ledger.py`.
  - Widened `.bar .name` (`240px`) / `.bar .val` (`200px`), updated section headings to multi-client token usage, added local `file:///` back-link guard (`http://127.0.0.1:8791/`), and added regression test `test_dashboard_uses_usage_events_and_ignores_headroom`.
- **`GET /dashboard` Route in Resident Server (`tools/cv_server.py`)**:
  - Added `_get_dashboard()` and registered `"/dashboard": _get_dashboard` in `GET_ROUTES` so triggering “打开独立 Token 经济面板” from the Web Console `Ctrl/Cmd+K` command palette serves the live rendered HTML (`200 OK`) instead of 404.
- **Dark-Mode WCAG AA Contrast Calibration (`tools/ui/console.css`, `tools/ui/dashboard.html`, `docs/site/index.html`)**:
  - Calibrated dark-mode accent text (`#ff786e`) and translucent tint fills (`rgba(255,100,90,.11)`) so small badges, action links, and active filter pills satisfy WCAG AA `>= 4.5:1` contrast across every surface.
- **Website Visuals, Performance & Docs Sync (`docs/site/`, `README.md`, `README.zh.md`, `llms.txt`)**:
  - Embedded three lazy-loaded 1440px Retina WebP Console screenshots (`console-overview-light.webp`, `console-overview-dark.webp`, `console-ops-dark.webp`), multi-resolution `favicon.ico` + `apple-touch-icon.png`, and `content-visibility: auto` below the fold; updated test counts (`276`) and removed outdated headroom wording across README / USAGE / `llms.txt`.

## ✅ Verification receipts / 验证回执
- `py_compile` with `-W error::SyntaxWarning` (`tools/*.py`, `pro/*.py`, `tests/*.py`): **50 files OK** (zero warnings).
- `python -m pytest -W error::SyntaxWarning -q`: **276 passed in 92.24s** (0 failed, 0 skipped).
- `python tools/check_console_js.py` (`emit` + `node --check` + `run` + `unit`): **`console unit OK`**.
- `python tools/check_console_overflow.py`: **5 viewports × 8 routes/tabs (40/40 OK)** (`380 / 900 / 1000 / 1440 / 2560px` — zero page-level overflow).
- Stdlib-only 26-module engine import smoke check (forward & reverse load order): **26 modules fwd+rev OK**, `UA=ContextVault/0.15.3`.
- `dist/ContextVault.exe` (`17.47 MiB`, `18,320,872 bytes`, SHA-256 `5864d9ce565d17990f4a830aedc97e79342a283bb212ea006d72ad1c3dbf9236`): verified `--check` (`自检结论: OK`, `2901 快照 / 986186 词项`) and `--mcp` stdio JSON-RPC `initialize` (`v0.15.3`) + `tools/list` (`8` tools).

**Full diff**: https://github.com/nghqqa/context-vault/compare/v0.15.2...v0.15.3
