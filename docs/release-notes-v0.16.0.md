# Context Vault v0.16.0 — Codex / ChatGPT Desktop Project-Aware Migration, Valid-Project Filter & Grouped Markdown Export

> **EN** | Engineered full native **Codex / ChatGPT Desktop** (`OpenAI.Codex` / `ChatGPT.exe` + `state_5.sqlite`) migration directly into the pure-stdlib engine (**27 modules**, zero third-party deps): preserves original project directories (`project_id`, `project_roots`, `local-projects`, dual Electron sidebar ID mappings), exact byte-offset multi-turn `thread_history_1.sqlite` projections, `local_thread_catalog`, and `session_index.jsonl`, with running-process protection and automatic pre-write backups (seamlessly falling back to pure CLI rollouts when `state_5.sqlite` is absent). Also adds **valid-project directory filtering** (`--valid-projects-only` / `valid_projects=1`) and **grouped-by-project Markdown handoff export** (`--group-by-project` → `vault/outbox/projects/<project>/...` + `_INDEX.md`) tailored for ChatGPT / Claude Web Projects.

> **中文** | 正式落地经实机验证的 **Codex / ChatGPT 桌面端原生保留项目目录迁移**、**有效项目目录过滤** 与 **Markdown 按项目分文件夹导出**：新增第 27 个纯标准库模块 `tools/cv_codex.py`（零第三方依赖），自动识别桌面端 `~/.codex/state_5.sqlite`，写入前校验运行中进程并自动整批备份 1 次，同步写入 `0.171+` 多轮 JSONL、`state_5.sqlite`（`projects`/`project_roots`/`project_idempotency_keys`/`threads`）、精确字节偏移 `thread_history_1.sqlite`、`sqlite/codex.db`、Electron 双 ID `.codex-global-state.sqlite` 与 `session_index.jsonl`（未装桌面端时自动无损回退既有 CLI rollout）；新增 `--valid-projects-only` 过滤空/已删/`dist`/`tmp` 目录，以及 `--group-by-project` 将交接简报按项目分文件夹产出并生成 `_INDEX.md`（直接拖入 ChatGPT / Claude 网页版 Projects）。

## ✨ Highlights / 更新亮点

- **Pure-Stdlib Codex / ChatGPT Desktop Migration Engine (`tools/cv_codex.py`, `tools/cv_migrate.py`)**:
  - Automatically detects installed Codex / ChatGPT Desktop (`state_5.sqlite` beside `cv.CODEX_SESSIONS`), prevents unsafe writes while `ChatGPT.exe` / `Codex` is running (when targeting `~/.codex`, overridable via `CV_ALLOW_RUNNING_CODEX=1`), creates a pre-write backup under `vault/backups/codex-import-backup-<ts>/`, strips incompatible foreign tool calls / developer prompts, and writes multi-turn `0.171+` rollouts (`source="vscode"`, `originator="Codex Desktop"`) with byte-exact `thread_turns` / `thread_items` / `thread_history_projection_state` + `local_thread_catalog` + Electron dual-ID sidebar project assignments (`local-projects`, `unified-sidebar-project-order-v1`, `app-server-project-id-by-legacy-project-id-by-host`, `thread-project-assignments`).
  - Uses `CodexDesktopSession` context manager in `run_batch_migration`, `cmd_import --project`, and `POST /migrate_project` so multi-session batch runs perform only **one** running-process check, **one** full backup, and **one** atomic commit across all 4 SQLite DBs + `session_index.jsonl` + `migrations.jsonl`.
  - Automatically degrades to existing `blocks_to_codex()` rollout generation on dry-runs or pure-CLI hosts without `state_5.sqlite` (zero regressions to existing CLI behavior).
- **Valid-Project Filter & Clean Antigravity Title Normalization (`tools/cv_codex.py`, `tools/cv_migrate.py`, `tools/cv_server.py`, `tools/cv.py`)**:
  - Added `is_valid_project_cwd()` and `clean_display_title()` (skipping `Analyzed ` / `<CONTEXT_SUMMARY>` / `[context-vault` / `[迁移自` noise prefixes).
  - Wired `valid_projects_only` across `plan_batch_migration()`, `run_batch_migration()`, `GET /migrate/batch?valid_projects=1`, `POST /migrate/batch`, `cv import --valid-projects-only`, and Web Console checkbox `#mb-valid-proj` (“仅有效项目目录”).
- **Grouped-by-Project Markdown Handoff Export for Web Projects (`tools/cv_migrate.py`, `tools/ui/console.html`, `tools/ui/console_migrate.js`)**:
  - Added `group_by_project: bool = False` across `do_import()`, `run_batch_migration()`, `POST /migrate/batch`, `POST /migrate_project`, CLI `cv import --target markdown --group-by-project`, and Web Console `#mb-group-proj` (“按项目分文件夹导出（适合 ChatGPT 网页版 Projects）”): outputs `<YYYY-MM-DD>-<slug>-<sid>.md` + per-project `_INDEX.md` navigation tables under `vault/outbox/projects/<project>/` (while keeping `brief-<sid>.md` as the default when omitted).
- **Web Console & Build/CI Sync (`tools/cv_ui.py`, `tools/ui/console_snapshots.js`, `tools/check_console_js.py`, `pyproject.toml`, `pro/build.py`, `.github/workflows/ci.yml`)**:
  - Updated Codex target cards, action hints, backup receipts (`r.codex_backup`), and command previews (verified zero overflow across all 5 viewports); added `MB5a–MB5d` batch UI unit tests; registered 27th pure-stdlib module `cv_codex`.

## ✅ Verification receipts / 验证回执
- `py_compile` with `-W error::SyntaxWarning` (`tools/*.py`, `pro/*.py`, `tests/*.py`): **52 files OK** (zero warnings).
- `python -m pytest -W error::SyntaxWarning -q`: **278 passed in 96.97s** (0 failed, 0 skipped; includes new sandbox suite `tests/test_v016_codex_desktop.py`).
- `python tools/check_console_js.py` (`emit` + `node --check` + `run` + `unit`): **`console unit OK`** (covers `B03`–`B07`, `T1`, `T4`, `M1`–`M3`, `F1`, `Q1`–`Q7`, `O1`–`O5`, `S1`–`S8`, `MB1`–`MB5`).
- `python tools/check_console_overflow.py`: **5 viewports × 8 routes/tabs (40/40 OK)** (`380 / 900 / 1000 / 1440 / 2560px` — zero page-level overflow).
- Stdlib-only 27-module engine import smoke check (forward & reverse load order): **27 modules fwd+rev OK**, zero third-party deps.
- `dist/ContextVault.exe` (`17.49 MiB`, `18,339,770 bytes`, SHA-256 `eef1e948e27a8a3989aa16aca29cf74df64349e239d44f7d3658f0456a93ced7`): verified `--check` (`自检结论: OK`, `3107 快照 / 999258 词项`) and `--mcp` stdio JSON-RPC `initialize` (`v0.16.0`) + `tools/list` (`8` tools).

**Full diff**: https://github.com/nghqqa/context-vault/compare/v0.15.3...v0.16.0
