# Context Vault User Guide (English)

> Looking for the full Chinese reference? See [docs/USAGE.md](USAGE.md).

Context Vault is a **100% free, local-first, zero-dependency** asset vault for AI coding agent sessions (Claude Code, Codex, Antigravity, DeepSeek Harness, ZCode, plus 18 bridged harnesses). All data stays on your machine; source session files are strictly read-only.

---

## 1. 3-Minute Quick Start

### Option A — Zero-Daemon One-Line MCP via PyPI (Recommended · macOS / Linux / Windows · 0 Background Processes)
Add one entry to your Claude Code / Cursor / Codex / Antigravity MCP config (`uvx` runs on demand, exits with your IDE, and automatically lazy-syncs recent sessions when no resident server is running):
```json
{ "mcpServers": { "context-vault": { "command": "uvx", "args": ["context-vault-mcp"] } } }
```
Or install the full CLI & on-demand Web Console via PyPI (Python 3.9+, zero third-party deps):
```bash
pip install context-vault-mcp            # registers global `context-vault-mcp`, `cv`, `cv-mcp`, `cv-aml`
cv serve --open                          # launch bilingual (中文 / EN) Web Console on demand; exits cleanly with 0 daemon
cv daemon install                        # optional: register macOS launchd / Linux systemd --user / Windows background service
```

### Option B — Windows Native Desktop App Installer (No Python or Admin UAC Required, 16.28 MiB / 17.07 MB)
1. Download [`ContextVault-Setup-v0.24.3.exe`](https://github.com/nghqqa/context-vault/releases/download/v0.24.3/ContextVault-Setup-v0.24.3.exe) (`SHA-256: b0307f929fad007ab08534244d7381d71886515966a40a8886e64e22cbdd3b5c`) from [GitHub Releases (v0.24.3)](https://github.com/nghqqa/context-vault/releases/tag/v0.24.3) (or the [fast mirror](https://vault.nghqqa.cn/releases/v0.24.3/ContextVault-Setup-v0.24.3.exe)) and verify against [`SHA256SUMS.txt`](https://github.com/nghqqa/context-vault/releases/download/v0.24.3/SHA256SUMS.txt):
   ```powershell
   Get-FileHash .\ContextVault-Setup-v0.24.3.exe -Algorithm SHA256
   ```
2. Install cleanly into `%LOCALAPPDATA%\ContextVault\` (no UAC required; if Windows SmartScreen prompts on first run, verify the SHA-256 above and click **More info → Run anyway**). Launches a native Edge WebView2 desktop window; disable **Minimize to Tray on Close** in **Settings & Ops** to exit completely with zero background processes when closing the window. Optionally adds `cv` CLI to user PATH.
3. **Zero-CLI Onboarding**: On an empty vault, Continue Work offers a 3-step starting point. In **Settings & Ops (`5`)**, connect MCP clients (`--mcp` stdio server, **15 tools**; new task writes & work reports default to disabled) and install/sync the **Antigravity Auto-Handoff Plugin** using the bundled zero-Python runtime.
4. **Data location, hot updates & uninstall**: Data lives in `~/.context-vault/vault` (recorded in `~/.context-vault/config.json`; upgrades and uninstalls never delete your data). In-app topbar/settings support one-click ~887 KiB SHA-256-verified hot updates with HTTPS mirror fallback and crash rollback. Uninstall via Windows *Installed Apps*, then optionally remove `~/.context-vault/`.

### Option C — Offline Wheel or Source CLI (Windows / Linux / macOS, Python 3.9+, Zero Dependencies)
> **Note**: The official PyPI package name is **`context-vault-mcp`**. For offline environments, download the `.whl` from GitHub Releases or install from source:

```bash
# Option C1: Offline Wheel install (788.3 KiB, SHA-256: e937e5d97aba857e424997d5777ef1d8178557ecde7ee5193455d71a40965a78)
pip install --no-deps ./context_vault_mcp-0.24.3-py3-none-any.whl

# Option C2: Install from source
git clone https://github.com/nghqqa/context-vault && cd context-vault
pip install -e .        # registers global `context-vault-mcp`, `cv`, `cv-mcp`, `cv-aml` (0 third-party deps)
cv setup --mcp                       # init -> sync sessions -> ledger -> memory -> install MCP (skips residuals)
cv setup --mcp --mcp-clients claude,dsh  # or choose explicit MCP clients
cv serve --open                      # start local Web Console (中文 / EN) & open browser automatically
```
> Without `pip install -e .`, replace `cv <cmd>` with `python tools/cv.py <cmd>`. Pass `--vault <dir>` before the subcommand to target a custom directory (default `./vault`).

---

## 2. Web Console Tour & Shortcuts

![Context Vault Overview](assets/console-overview-dark.png)

- **`1` – `5`**: Switch between **Continue Work**, **Overview**, **Snapshots**, **Migrate**, and **Settings & Ops**.
- **`Ctrl+K` / `Cmd+K`**: Open the global command palette (instant live search across both cross-session memories and snapshots).
- **`/`**: Focus global search; **`Esc`**: close drawer or palette.
- **Settings & Ops (`5`)**: Selective MCP detection, per-client installation & safe removal (distinguishes real client binaries from uninstall residual dirs, collapses undetected entries, creates `.bak-cv` backups), local Ollama embeddings/LLM setup & distillation, quota token config & ledger sync, consistent zip backup list / CRC+SQLite verification / download, snapshot pruning, and the full-width **Audit Timeline** filterable by `all` / `error` / `switch` / `ok`. (In **Overview**, export CSV/Markdown quota reports; in **Snapshots**, toggle **不衰减 (`no_decay`)**.)

![Context Vault Settings & Ops](assets/console-ops-dark.png)

---

## 3. Core Playbooks

### Normal Search vs. Deep Search (Snapshots Tab)
The Web Console includes a built-in **中文 / EN** language switcher (sidebar bottom-left; `Auto` follows your browser locale):
- **Normal Search (普通搜索)**: Fast full-text lookup across sessions — tells you *which conversation* mentioned a keyword.
- **Deep Search (深度检索)**: Message-level engineering evidence search — filters by project / agent / time / token budget (`1K–8K`), returns role-separated cards (user / tool error / assistant root cause & fix), lets you expand folded logs, click **View Source (查看来源)** to jump to highlighted original blocks, and click **Build Task Handoff (生成任务交接包)** to copy or export a Markdown brief (with optional regex redaction).

### Sync & Redacted Export
```bash
cv sync                                           # incremental scan across Claude / Codex / ZCode / Antigravity / DSH
cv sync --debounce                                # background cadence (max 1 snapshot per 30 min per active session)
cv export ~/.claude/transcripts/ses_xxx.jsonl --redact  # redact API keys / JWTs / PEM keys before storing
```

### Honest Bidirectional Migration & Budgeted Markdown Briefs
Migrations are **dry-run by default** (written to `vault/outbox/`). Pass `--apply` only when ready to write into the target agent's live directory.
```bash
cv migrate ~/.claude/transcripts/ses_xxx.jsonl --target codex      # preview + outbox
cv import cv_xxxx --target codex --apply                           # write into Codex CLI or project-aware Codex / ChatGPT Desktop (close Desktop app first)
cv import --agent antigravity --target codex --valid-projects-only --apply  # batch write real project dirs into Codex Desktop (auto-backups state once)
cv import cv_xxxx --target dsh --apply                             # write DSH V4 .jsonl.zstd + workspace registration
cv import cv_xxxx --target markdown --budget-tokens 4000           # 5-slot utility handoff brief
cv import --agent antigravity --target markdown --valid-projects-only --group-by-project  # export per-project folders + _INDEX.md for ChatGPT/Claude Web Projects
cv import --agent claude --target codex                            # full-harness batch dry-run (add --no-skip-migrated --apply to force overwrite)
```
In the Web Console **Migrate (`3`)** tab, switch between **Single Session** and **Full-Harness Batch** (filter by source harness/project/query or **仅有效项目目录** `valid_projects=1`, auto-skip same-origin & already-migrated sessions recorded in `migrations.jsonl`, automatically preserve project directories when Codex / ChatGPT Desktop is installed, isolate per-session failures, and export all matching sessions beyond the 300-row UI preview limit); selecting **Markdown** lets you choose a token budget (`2K / 4K / 8K / Unlimited`), copy briefs in one click, or group outputs by project folder (`--group-by-project`) for ChatGPT / Claude Web Projects.

### Cross-Agent Skill Asset Library & Audit (`vault/skills/` SSOT)
```bash
# Central SSOT store & multi-harness matrix (real dir copies only; no Windows symlinks/Junctions)
cv skills import-legacy --apply                                                  # read-only import of ~/.agents/skills_manifest.json & skills_store
cv skills adopt --from all --apply                                               # ingest local skills into vault/skills/store/ (raw SKILL.md preserved)
cv skills matrix                                                                 # Skill × Harness matrix, drift direction, symlinks & budget bars
cv skills pull --slugs qiu-resume --from auto --apply                            # reverse-pull external origin or disk_ahead drift back to Vault (backed up)
cv skills sync --harness all --apply                                             # align harnesses with manifest (skip conflicts by default; --prune backs up first)
cv skills archive unused-skill --reason "unused" --apply                         # backup & deactivate across harnesses while keeping store/ body (auto-adopts if needed)
cv skills restore unused-skill --apply                                           # reactivate archived skill and sync back to prior harnesses

# Context budget redlines, overlap detection & zombie usage audit (based on ingested Vault snapshots)
cv skills audit --scan --days 30                                                 # incremental scan (chunked pre-filter, noise & lineage dedup) + audit report
cv skills audit --days 30                                                        # fast SQLite-cached read (no snapshot file I/O)

# Point-to-point migration & rollback (preserved intact)
cv skills list --source zcode                                                    # inspect local skills & prompt-token cost
cv skills inspect academic-figure-prompt --source zcode --target antigravity     # inspect normalized SKILL.md, unified diff & file deltas
cv skills migrate --from zcode --to dsh                                          # dry-run for DeepSeek Harness (~/.dsh/skills/)
cv skills migrate --from zcode --to antigravity --agy-mode plugin --apply        # bundle as toggleable Antigravity plugin
cv skills remove --target antigravity --slugs archify --apply                    # backup to vault/backups/ before safely deleting
cv skills backups                                                                # list restorable overwrite/removal/archive/store backups
cv skills rollback skills-20261125-000001-remove --apply                         # restore backed-up skill directory (including vault_store)
```
Default redlines: Claude `12k / 15k chars` (`claude-code#13099` truncation warning), Codex `6.4k / 8k chars` (default metadata budget), Antigravity / ZCode / Cursor / DSH `3k / 5k tokens`, Gemini CLI (`~/.gemini/skills`, 12-skill budget; automatically recognizes `~/.agents/skills/` shared layer). In the Web Console **Migrate (`4`) → Skill Asset Library**, the default **Matrix** view shows the 7-harness budget bar, drift Diff drawer, and archive/restore actions; **Audit** runs single-flight SWR background scans with noise-filtered zombie rankings (`7 / 30 / 90` days); **Point-to-Point Migration** keeps the legacy A→B flow intact.

### Cross-Session Temporal Memory & MCP
```bash
cv memory extract                        # extract decisions, preferences, pitfalls, constraints with provenance
cv memory search "SQLite WAL" --project my-proj --since 7d  # scoped active facts only
cv memory search "SQLite WAL" --history  # trace full A -> B -> C evolution chain
cv memory compile-rules --project my-proj --target agents   # dry-run AGENTS.md/CLAUDE.md/.cursorrules compiler (--apply writes with sentinel + .bak-cv)
cv mcp status                            # inspect detected binaries vs uninstall residual dirs
cv mcp install --all                     # register MCP in detected apps (or --clients claude,dsh)
cv mcp uninstall --client cursor         # remove context-vault safely (supports --clients a,b; writes .bak-cv backup)
```
MCP tools exposed (`cv-mcp` / `ContextVault.exe --mcp`, **15 tools** — preserving all 9 legacy tools + 5 Continue Work tools + `vault_work_report`): `vault_project_list`, `vault_resume`, `vault_task_list`, `vault_task_create`, `vault_task_update`, `vault_work_report` (task writes & work reports default to **disabled** via `mcp_write_mode=disabled`), `vault_evidence` (multi-message sourced engineering evidence for debugging/root-cause/fix lookup; refuses silent fallback on 401 auth errors), `vault_remember`, `vault_memorize` (write back with `pinned`/`supersedes`), `vault_handoff` (`id` for 5-slot single-snapshot brief, `query` for task-scoped cross-session handoff, or `project_id` for project-scoped continuation brief), `vault_context`, `vault_search` (supporting `project`/`agent`/`since` scoped filtering, `no_decay`, & `budget_tokens` trimming), `vault_recent`, `vault_snapshot`, `vault_stats`.

CLI equivalents (no resident server required):
```bash
cv evidence "SQLite database is locked" --project context-vault --limit 8 --budget-tokens 2048
cv evidence "webhook idempotency" --agent claude --since 30d --format markdown --output evidence.md
cv evidence "path escaping" --format json --redact
cv handoff --query "continue webhook idempotency refactor" --project phoenix --budget-tokens 4000
cv handoff --id cv_xxxx --budget-tokens 4000   # single-snapshot 5-slot brief (mutually exclusive with --query)
```
`--output` refuses to overwrite existing files silently unless `--force` is passed.

### Continue Work: Project Hub, Shared Tasks & Handoff (v0.19.0)

#### Everyday Walkthrough: Switching AIs Mid-Project (Booking Website Example)
1. **Sync past conversations**: Click **Sync** (or tray → *Sync now*) to ingest existing sessions read-only into immutable snapshots.
2. **Open Continue Work (`1`)**: The console now opens directly to **Continue Work**.
3. **Select your project**: Choose *Baiyu Studio* from the top selector (bind multiple folders/worktrees under **Project & Workstreams**; identical folder names are never merged automatically).
4. **Switch or create workstreams**: Keep web pages, booking logic, and visual work cleanly separated; paused workstreams stay out of active work.
5. **Review progress & confirmations**: Inspect ongoing/blocked tasks, key decisions, and separate user requirements, AI proposals, execution reports, verification evidence, and user acceptance.
6. **Update shared tasks**: Add, edit, block, complete, or reopen tasks — user-confirmed tasks are protected from silent AI overwrites.
7. **Build a handoff package**: Click the single primary button **交给另一个 AI 继续** (*Hand off to another AI*), choosing Recommended, Workstream, or Custom Precision mode (empty custom selections never fall back to full project content).
8. **Edit & review**: Delete anything you don't want to share; edited previews honestly remind you to double-check sensitive content.
9. **Copy or export manually**: Copy or download `context-vault-handoff.md` / `.json` and paste it into your next AI. Clipboard, Markdown, and JSON match your exact final preview with no hidden metadata restoring deleted names or text.

**Important guardrails**: Nothing is ever sent automatically to external AIs; AI execution reports never become user acceptance automatically; new MCP task writes are **disabled by default** until explicitly opted in via **Settings & Ops (`5`)** or `cv mcp-policy`; regex redaction is assistive — review before sharing.

**Upgrade & rollback (v0.18.1 → v0.19.0)**: Run `cv backup --keep 10` before upgrading. Read-only browsing does not modify old databases; the first continuity write adds tables to `vault.db` (`continuity_schema_version = 1`), leaving `snapshots/` immutable and `search_index.db` rebuildable. Older releases (v0.18.1 and earlier) do not understand v0.19.0 continuity tables — restore your pre-upgrade backup rather than running an older version directly against a modified v0.19.0 database.

#### Background Search Indexing & Startup Recovery (v0.19.1)

When you have a large history or upgrade search indexing, Context Vault organizes the search index in the background. You can keep viewing projects, managing tasks, and reading known past conversations while it works. Search resumes automatically once ready.

- **Double-clicking twice**: Only one tray instance runs per Windows user session and Vault. A second launch opens the existing console when ready (or shows a friendly hint while starting) instead of triggering a duplicate rebuild.
- **If the index reports a failure**: Your raw snapshots, projects, and tasks remain intact. Use **Restart service** from the tray menu, or ensure `search_index.db` is not locked by another process and disk space is available.
- **If update checks hit GitHub rate limits**: Unauthenticated GitHub API requests are rate-limited per hour. Context Vault displays the local reset time and falls back to checking the official Releases page for manual download (never bypassing SHA-256 verification).

```bash
cv resume --project phoenix
cv resume --project phoenix --workstream core --format json
cv project list
cv project create --name "Baiyu Studio" --path E:/baiyu --workstream core
cv project link --project <id> --path E:/baiyu-site --workstream web
cv project unlink --project <id> --path E:/baiyu-site       # preserves raw snapshots
cv task list --project <id>
cv task add --project <id> --title "Build booking calendar" --priority high
cv task update --id <task_id> --status blocked --blocked-reason "waiting on API"
cv task done --id <task_id>
cv task reopen --id <task_id>
cv handoff --project-id <id> --confirmed-only --format markdown
cv mcp-policy show                                          # default: disabled (read-only)
cv mcp-policy set --mode tasks_only --allow-project <id>    # opt-in scoped task writes
```

The Web Console opens to **Continue Work** (`1`), keeping Overview / Snapshots / Migrate / Ops on shortcuts `2–5`. All project identities, workstreams, tasks, requirement/report/verification/acceptance records, and audit events live in `vault.db` (separate from rebuildable `search_index.db` and included in `cv backup`). Immutable `snapshots/` files are never modified.

Six MCP tools are added in v0.19–v0.20 (15 total, preserving all 9 existing tools): `vault_project_list`, `vault_resume`, `vault_task_list`, `vault_task_create`, `vault_task_update`, and `vault_work_report`. `vault_handoff` also accepts `project_id`, `workstream`, `task_id`, and `confirmed_only`. New MCP write/report tools are disabled by default until explicitly enabled via `cv mcp-policy` or Console Settings, and agents can never forge user confirmations, acceptance, or cross-project tool verification.

### Work Tracking & Assisted Organization (v0.20.0, Local & Zero-Dependency)
- **Positioning**: Helps you know what is in progress, what is done, what remains, and where the evidence came from — without promising unsupervised task management.
- **Modes**: `manual` (default, formal feature, zero auto-analysis) and `assisted` (optional experimental feature: local incremental pending suggestions only; recognition may be inaccurate and never creates, modifies, links, completes, or accepts formal tasks without confirmation). `auto_organize` is disabled across all entry points in v0.20.0 (legacy saved configs safely downgrade to `manual` while preserving a backup and all user data).
- **Commands**: `cv autotrack status`, `cv autotrack mode <manual|assisted>`, `cv autotrack events`, `cv autotrack backfill --scope <24h|7d|30d|all> --dry-run`, `cv autotrack undo <id>`, `cv autotrack clear --confirm`.
- **Safety & Scope**: Pre-existing snapshots are marked `skipped_legacy` during `v1→v2` schema migration (no automatic rescan). Backfill strictly honors `manual`, `paused`, `enabled_projects`, and `disabled_projects` across estimate, enqueue, and consume phases, and always runs in `assisted` mode. Clearing derived candidates never deletes raw snapshots, projects, formal todos, or user-confirmed items. Undo checks `revision` / `user_modified_at` and refuses to overwrite subsequent manual edits.

### Local Multi-Client Token Ledger, Quota ETA & Export
```bash
cv ledger sync                       # read-only harvest from Claude / Codex / ZCode / Antigravity / DeepSeek Harness
cv ledger quota --window 5h          # rolling 5h window, cooldown ETA, per-model/project/client rankings
cv ledger export --format csv --window 30d --out ledger.csv  # export CSV / Markdown across 5h|24h|7d|30d|all
cv ledger limit --list               # optional custom quota caps in vault/accounts.json
```

### AML Add/Search Contract & Docker
Context Vault implements the AML **synchronous Add / Search contract** ([official API guide](https://agentmemoryleaderboard.ai/api-guide), verified 2026-12-20; rules baseline: Cycle 2 — re-check once Cycle 3 rules are published). One protocol implementation (`tools/aml_protocol.py`) serves every entry point: `request_id` / `messages` / `user_id` / `session_id` are required on Add (`200 {"success": true, ...}` with all three IDs echoed byte for byte only after the write is searchable); same `request_id` + same payload replays idempotently across restarts while a different payload returns `409`; Search returns `{"data": [{"id", "content", "score", "created_at"}]}` ranked by relevance within `top_k` (empty -> `{"data": []}`). By default, Search uses the **message-level evidence path** (`strategy="evidence"`): full matched messages with turn-local neighbor assembly, line-boundary truncation keeping log tails, and token budgets (unofficial optional request fields: `strategy` in `evidence` / `message` / `legacy`, `budget_tokens`; unofficial `metadata` on items). `user_id` is the only retrieval boundary (per-tenant vault / index / memory; missing -> `422`, so AML traffic never touches your personal vault). Auth accepts `Token` / `Bearer` / `X-Api-Key`; `GET /health` is public. See [docs/aml/evidence-engine.md](aml/evidence-engine.md) and [competition/aml/README.md](../competition/aml/README.md).
```bash
cv-aml --serve --vault ./aml-vault --port 8792          # token from CV_AML_TOKEN or --token
python competition/aml/deployment/smoke_check.py --url http://127.0.0.1:8792   # official-style pre-submit check
# container (0.0.0.0:8000; isolated volume, never mount your personal vault/)
docker build -f Dockerfile.aml -t context-vault-aml .
docker run -p 8000:8000 -e CV_AML_TOKEN="$CV_AML_TOKEN" -v aml-vault:/data/aml context-vault-aml
```
`cv serve` mounts the same contract at `/aml/add` and `/aml/search` for local verification only (console token, loopback-guarded).
### Optional Local Semantic Layer (Ollama / Local LLM)
Off by default (zero outbound traffic unless explicitly configured):
```bash
cv semantic setup --ollama --host http://127.0.0.1:11434 --embed-model nomic-embed-text --llm-model qwen2.5:7b
cv semantic status --probe
cv semantic refine --limit 10        # distill cross-session memories with local LLM
cv semantic titles --limit 30        # generate concise session titles
```

### Backup, Verification, Pruning, Daemon & Diagnostics
```bash
cv backup --keep 5                   # consistent online SQLite backup + snapshots zip rotation
cv backup --list                     # list local backups & ZIP integrity
cv backup --verify                   # verify ZIP CRC-32 & embedded vault.db PRAGMA quick_check
cv cleanup                           # dry-run stale outbox / backup cleanup (--apply to execute)
cv audit --kind error --days 7       # filter probe/switch/model_missing audit timeline
cv prune                             # dry-run: keep daily last + leaves + forks + orphaned chains
cv prune --apply                     # auto-backup first, then prune intermediate versions
cv daemon install | status | uninstall     # optional macOS launchd / Linux systemd --user / Windows background service
cv agy-plugin install | status | uninstall # manage Antigravity cache-preserving auto-handoff & live side-pane plugin
cv doctor                            # inspect Python, local agent dirs, DSH Zstd backend, MCP/AGY plugin & daemon health
cv doctor --bundle                   # export sanitized diagnostics zip (redacts <HOME> & tokens; zero chat text)
```

---

## 4. Security, Privacy & Key Environment Variables

- **Read-only source files**: Context Vault never modifies original agent session logs.
- **Loopback-only HTTP**: `cv serve` binds strictly to `127.0.0.1` with Host/Origin checks, `POST` JSON enforcement, 32 MB body cap (`413`), and optional `--token` / `CV_SERVE_TOKEN` auth.
- **No telemetry, no accounts, 100% free**: Core code is MIT; format spec is CC-BY; both the PyPI package (`context-vault-mcp`) and the Windows desktop app installer are free on PyPI and GitHub Releases.

| Variable | Purpose |
|---|---|
| `CV_VAULT_SVC` | Explicitly override resident console URL (defaults to `vault/serve.json`; CLI selects vault with `--vault <dir>`) |
| `CV_SERVE_TOKEN` | Enable auth token for `cv serve` & Web Console |
| `CV_REDACT_SECRETS=1` | Automatically redact API keys / tokens / PEM blocks on export |
| `CV_EMBEDDINGS_URL` / `CV_EMBEDDINGS_MODEL` | Optional OpenAI-compatible embeddings endpoint for hybrid reranking (AML Search only uses it with `strategy=legacy`; default `evidence` is pure lexical) |
| `CV_AML_TOKEN` | Auth token for standalone `cv-aml` (`Authorization: Token`/`Bearer` or `X-Api-Key`) |
| `CV_AML_MAX_BODY_MB` | AML request body limit in MiB (default `64`, range `1–1024`, returns `413`) |
| `CV_AML_MAX_TENANTS` | LRU cache limit for tenant adapters (default `64`) |
| `CV_AML_LOG_LEVEL` | AML service log level (default `INFO`; hashes tenant IDs only) |
| `CV_AML_WORKDIR` | Working directory for profile-declared isolated AML vaults |
| `CV_AML_STRATEGY` | Default AML Search strategy: `evidence` (default), `message`, or `legacy` |
| `CV_AML_EVIDENCE_<PARAM>` | Evidence engine overrides (e.g. `TOTAL_BUDGET=2048`, `ITEM_BUDGET`, `CONTEXT_BUDGET`, `MEMORY`, `GOVERN`, `ABSTAIN`, `INDEX_TEXT`) |
| `CV_LLM_URL` / `CV_LLM_MODEL` | Optional OpenAI-compatible LLM endpoint for memory refinement & titles |
| `CV_PLAN_TOKEN` | Optional Coding Plan token for live remote quota bars |
| `CV_DECAY_FLOOR` | Optional floor for search decay (`0.65` default; identifiers auto-lift to `0.80`) |
| `CV_RELAY_PROFILES` / `CV_RELAY_KEY` | Optional upstream relay endpoints for `cv probe` sentinel |
| `DSH_HOME` | Override DeepSeek Harness home dir (defaults to `~/.dsh`) |
