[**简体中文**](README.zh.md) | **English**

# Context Vault

[Website](https://vault.nghqqa.cn/) · [![CI](https://github.com/nghqqa/context-vault/actions/workflows/ci.yml/badge.svg)](https://github.com/nghqqa/context-vault/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/nghqqa/context-vault)](https://github.com/nghqqa/context-vault/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/)

> **Welcome back — pick up where you left off. Switch AI. Keep your progress.** Resume ongoing projects across AI coding assistants, track shared tasks, keep user requirements distinct from AI claims, and hand off exactly what you review — local-first, zero third-party dependencies.

Your AI coding sessions are your most valuable engineering asset — yet they're locked inside each agent's private format. Switch models, switch relays, switch tools, and you end up re-explaining the whole project and re-debugging the same issues. Context Vault turns history into a **reusable local asset on your own machine**. Agents come and go; the vault stays.

| Scenario | What Context Vault does |
|---|---|
| **A. Switch AI coding tools** | Continue previous tasks across Claude Code, Codex, Antigravity, DeepSeek Harness, ZCode, and 18 bridged formats |
| **B. Find a bug you solved weeks ago** | Use **Deep Search** (`cv evidence` / Web Console / MCP `vault_evidence`) to recover the error log, root cause, fix, and source snapshot |
| **C. Hand off across multiple sessions** | Select evidence items and generate a budgeted Markdown handoff brief with optional regex redaction |

- **Zero setup friction**: One-line zero-daemon MCP via PyPI (`uvx context-vault-mcp`, 0 background processes, macOS / Linux / Windows) or Windows native desktop installer (no Python needed) — pure Python 3.9+ stdlib (`57` packaged modules, zero third-party deps).
- **100% local & free**: No API keys, no cloud account, no telemetry. MIT licensed.
- 79.7% of developers use two or more AI coding tools every week (Stack Overflow 2026) — context scattered across vendors.
- Every migration tool on the market is a one-shot **porter**. None of them is an **asset vault** (persistent store, content addressing, lineage, ledger, audit trail).

## 🖥️ Product Demo & Console Preview

> Loopback-only `http://127.0.0.1:8791/` · Swiss International Style · Light / Dark / System · **Parallel SWR first-load (< 100ms)**

- **Product films & walkthroughs**: Watch the official **52s Brand Film** and **15s Quick Look** live at [vault.nghqqa.cn/#demo](https://vault.nghqqa.cn/#demo), or regenerate local developer screen recordings from an isolated synthetic vault (`python scripts/build_demo_videos.py`):
  - `context-vault-promo-30s.mp4` — Developer quick overview (switch AI → deep search → evidence → handoff)
  - `context-vault-demo-80s.mp4` — Technical feature demo (end-to-end search, source jump, redacted handoff, CLI & 15-tool MCP)
  - `context-vault-tutorial-3m.mp4` — Developer walkthrough tutorial (install → first launch → sync → deep search → handoff → MCP)

<p>
  <img src="docs/assets/console-overview-dark.png" alt="Context Vault Overview and Quota Capsules (Dark Theme)" width="100%" />
</p>
<details>
  <summary>Expand: Settings &amp; Ops Workbench (1-click MCP / Ollama / Backup &amp; Prune) &amp; Light Theme</summary>
  <p><img src="docs/assets/console-ops-dark.png" alt="Context Vault Settings &amp; Ops Workbench" width="100%" /></p>
  <p><img src="docs/assets/console-overview-light.png" alt="Context Vault Overview (Light Theme)" width="100%" /></p>
</details>

## ✨ Features

- **Snapshot vault** — export Codex / Claude Code / ZCode / Antigravity / DeepSeek Harness (`dsh`) / 18 bridged harnesses into the vendor-neutral [context-snapshot](docs/snapshot-format.md) format: content-addressed, immutable, idempotent, with automatic lineage (`parent_snapshot` trees & forks) and daily retention pruning (`cv prune`).
- **Handoff brief & Web Projects folders** — `--target markdown --budget-tokens 4000` assembles a utility-maximized brief under an explicit token budget (stop state / active decisions / disproven dead-ends / touched-file topology / live-context tail), folding repeated file reads and duplicate errors; add `--group-by-project` (or toggle it in the Web Console) to organize briefs into `vault/outbox/projects/<project>/` folders with `_INDEX.md` ready for ChatGPT / Claude Web Projects.
- **Vault backup & verification** — `cv backup` (`--list`, `--verify` for ZIP CRC + SQLite `PRAGMA quick_check`), consistent sqlite snapshots + rotated zips, plus `cv audit` filtering and SHA-256-verified Windows tray updates; optional `CV_SERVE_TOKEN` auth for the resident console.
- **Honest migration & bidirectional sync** — **native Codex / ChatGPT Desktop project-aware migration** (auto-detects `~/.codex/state_5.sqlite`, prevents writes while Desktop is open, creates automatic pre-write backups, preserves `project_id`/`project_roots`/dual Electron sidebar IDs, multi-turn `thread_history_1.sqlite` projections & `session_index.jsonl`, and seamlessly falls back to pure CLI rollouts when Desktop state is absent), bidirectional Codex ⇄ Claude Code, native Antigravity `.db`/Proto round-trip & project-tree batch sync/cleanup, native DeepSeek Harness V4 concatenated-Zstd write-back (`workspace.json` + `session_projcache` sync), experimental ZCode write-back (with auto-backup), **full-harness batch session migration** (`cv import --agent <src> --target <tgt> [--valid-projects-only] [--no-skip-migrated]` and Web Console **Migrate → Session Migration → Full-Harness Batch**, supporting source/project/query filters, valid non-temp directory filtering, automatic same-origin & `migrations.jsonl` deduplication, per-item fault tolerance, and single bulk backup), dry-run by default, and a per-migration report of exactly what survives and what doesn't.
- **Cross-agent Skill asset library & audit** — `cv skills` (`matrix|adopt|pull|import-legacy|sync|archive|restore|audit|list|inspect|migrate|remove|backups|rollback`) and the Web Console **Migrate → Skill Asset Library** tab turn `vault/skills/` (`store/` + `manifest.json`) into a central SSOT across **7 harnesses**: ZCode, Claude Code, Codex, Antigravity, Gemini CLI, Cursor, and DeepSeek Harness (recognizing the `~/.agents/skills/` shared layer). Real directory copies (never Windows symlinks/Junctions) with content-hash incremental skipping, drift detection & unified diffs, reverse `pull` from `external` origins, `~/.agents` legacy import, safe `archive`/`restore` with auto-adopt backup guarantees, per-harness context budget redlines (Claude `12k/15k` chars, Codex `6.4k/8k` chars, AGY/ZCode `3k/5k` tokens) + description Jaccard overlap detection, and a snapshot-backed zombie Skill usage audit (`skill_usage_events`/`skill_usage_state` with 1MB chunked pre-filtering, noise filtering, lineage folding, and single-flight SWR background scans).
- **Deep retrieval core** — code-aware tokenization (camelCase/snake_case/path/error-code composite+subword dual indexing), block-role-weighted BM25 (global IDF + length normalization), lineage folding (chain hits collapse to the latest version), bounded & identifier-aware time decay (`DEFAULT_DECAY_FLOOR=0.65`, identifiers `0.80`, plus `no_decay` toggle raising `Ours` Recall@1 to `0.9298`) and optional dense-vector RRF; a compact SQLite inverted index replaces the giant pickle.
- **Open reproducible benchmark** — `python benchmarks/run_bench.py` reproduces a 162-query, 5-dimension ablation (full v0→v2+ evolution) in ~30s; see [docs/BENCHMARK.md](docs/BENCHMARK.md).
- **Token ledger & report export** — per-model costs, cache hit rates aggregated from usage records *inside your own session files*. No proxy required. `cv ledger sync` harvests Claude Code / Codex / ZCode / Antigravity / DeepSeek Harness local logs into `usage_events`, `cv ledger quota` reports 5-hour windows, cooldown ETA, 7d/monthly runway, and `cv ledger export --format csv|markdown` exports multi-window reports (also in Web Console).
- **Cross-session temporal memory & rules compiler** — decisions, preferences, summaries, pitfalls and hard constraints auto-extracted from history with exact provenance (snapshot#block + real session time) and topic signatures; when a decision is superseded, stale memories are marked and hidden by default (`include_history` traces the full evolution chain). `cv memory compile-rules` (and the Web Console Memory view) compiles active project memories within a token budget into sentinel-protected `AGENTS.md` / `CLAUDE.md` / `.cursorrules` files while preserving handwritten sections.
- **Continue Work Home & Project Hub (v0.19.0)** — Default console view (`1`, existing tabs shift to `2–5`) for resuming ongoing projects, binding multiple local folders/worktrees and workstreams under stable `project_id`, managing cross-AI shared tasks (`todo / in_progress / blocked / paused / done / cancelled`) with optimistic `revision` locking and user-confirmation protection, separating requirements/proposals/execution reports/verification/acceptance, and exporting trusted project handoffs (recommended, workstream, or custom precision — clipboard, Markdown, and JSON match your exact final preview with neutral filenames and default regex redaction).
- **Bidirectional MCP backend** — **15 tools** (preserving all 9 legacy tools + 5 Continue Work tools + `vault_work_report`: `vault_project_list`, `vault_resume`, `vault_task_list`, `vault_task_create`, `vault_task_update`, `vault_work_report`; legacy tools: `vault_evidence`, `vault_remember`, `vault_memorize`, `vault_handoff`, `vault_context`, `vault_search`, `vault_recent`, `vault_snapshot`, `vault_stats`). **New MCP task writes and work reports are disabled by default (`mcp_write_mode=disabled`)** until explicitly enabled per vault/project; agents cannot forge user confirmations or acceptance. Works zero-daemon via `uvx context-vault-mcp` (automatic lazy incremental sync when no resident server is running) with selective multi-client onboarding (`--clients`) & safe uninstall (`cv mcp uninstall`, skipping uninstalled residual dirs).
- **Universal Engineering Evidence Engine & AML adapter** — `tools/cv_evidence_service.py` brings message-level engineering evidence assembly (neighbor expansion, overlap dedup, signal-preserving log truncation, 4-tier token budgets, pre-truncation project/agent/time scoping) to **all ordinary user entry points**: CLI (`cv evidence`, `cv handoff --query`), MCP (`vault_evidence`, `vault_handoff(query=...)`), and Web Console (**Deep Search** mode with role-separated cards, source block jump/highlight, copy/Markdown export with optional redaction, and task-scoped handoff preview). The AML adapter (`cv-aml` / `/aml/*`) shares the same retrieval core with strict `user_id` isolation (`422` when missing), `request_id` idempotency / `409 Conflict`, auth, `Dockerfile.aml`, and pinned `competition/aml/` profiles.
- **Optional secret redaction** — `cv export --redact` or `CV_REDACT_SECRETS=1` masks common API keys, GitHub/AWS tokens, JWTs and PEM private keys before persisting snapshots.
- **Optional local semantic layer (Ollama / LLM)** — `cv semantic` (and the Console **Settings & Ops** tab) configures local Ollama dense reranking, LLM memory distillation, and automatic session titles; off by default with zero outbound traffic.
- **Instant local Web Console** — `Ctrl/Cmd+K` global palette, empty-vault 3-step onboarding, Snapshots `no_decay` toggle, Overview CSV/Markdown ledger export, manual memory pinning & rules compiler, budgeted Markdown brief 1-click copy, Ops backup verify/download & local Ops log filter, selective MCP controls, and non-blocking SWR quota caching.

## 🚀 Quick Start

> **Option 1 — Zero-Daemon One-Line MCP via PyPI (recommended for developers, macOS / Linux / Windows — 0 background processes)**: Add to Claude Code / Cursor / Codex / Antigravity MCP config (`uvx` runs on demand, exits with your IDE, and automatically lazy-syncs recent chats):
> ```json
> { "mcpServers": { "context-vault": { "command": "uvx", "args": ["context-vault-mcp"] } } }
> ```
> Or install CLI + on-demand Web Console via PyPI: `pip install context-vault-mcp` (or `uvx --from context-vault-mcp cv serve --open`).
>
> **Option 2 — Windows Desktop App Installer (no Python or admin UAC required, 16.28 MiB / 17.07 MB, in-app ~887 KiB hot updates, optional close-to-exit without tray daemon)**: Download [ContextVault-Setup-v0.24.2.exe](https://github.com/nghqqa/context-vault/releases/download/v0.24.2/ContextVault-Setup-v0.24.2.exe) (`SHA-256: 24fb7c75a3971e8204bc17b1311546aed0242fe5e6d629490e2f2d519422c35f`) · [Hot-update bundle `ContextVault-app-v0.24.2.zip` (887.2 KiB)](https://github.com/nghqqa/context-vault/releases/download/v0.24.2/ContextVault-app-v0.24.2.zip) · [Offline Wheel `context_vault_mcp-0.24.2-py3-none-any.whl` (788.1 KiB)](https://github.com/nghqqa/context-vault/releases/download/v0.24.2/context_vault_mcp-0.24.2-py3-none-any.whl) (`SHA-256: f04e4c1b2337dbf934b660874544ea91bc0d2c8b2ac3ec9bd90bb35fde0f57b6`) · [Release notes & SHA256SUMS.txt](https://github.com/nghqqa/context-vault/releases/tag/v0.24.2).
>
> *Windows SmartScreen note*: As an independent open-source release without a paid EV code-signing certificate, Windows may show a SmartScreen prompt on first launch — verify the `SHA-256` above against `SHA256SUMS.txt`, then click **More info → Run anyway**. Installs cleanly into `%LOCALAPPDATA%\ContextVault\` (optional user-level `cv` CLI in PATH, zero-Python Antigravity plugin runtime, close-to-exit toggle, in-app hot updates with HTTPS mirror fallback, and crash auto-rollback).

## ✨ Recent Platform Highlights

- **Cache-preserving Antigravity Auto-Handoff & Native Project Registry**: One-click install & auto-sync right inside **Settings & Ops** (supports bundled zero-Python runtime on Windows), preserves Turn-2 KV cache via empty-session `PreInvocation` injection, and reads native Antigravity projects (`~/.gemini/config/projects/*.json`).
- **7-Harness Central Skills Library**: Unified asset vault and drift audit across ZCode, Claude Code, Codex, Antigravity, Gemini CLI, Cursor, and DeepSeek Harness (real-directory copy only, no brittle symlinks; recognizes `~/.agents/skills/` shared layer).
- **Bilingual Console (中文 / EN) & Diagnostics Bundle**: Built-in language switcher (`Auto` follows browser locale) in the local console, one-click disconnect of external MCP entries, and `cv doctor --bundle` / **Export Sanitized Diagnostics** (redacts `<HOME>`, tokens, and omits all conversation content for safe GitHub Issue reporting).
- **Cross-Platform Daemon & Deep Evidence Retrieval**: `cv daemon install|status|uninstall` sets up user-level `launchd` (macOS), `systemd --user` (Linux), or Windows Run key; `cv evidence` and `vault_evidence` retrieve sourced engineering fixes (`V1 dev 98.7% Recall@10`, `V2 dev 92.7%` on local synthetic proxy benchmark — see `benchmarks/aml_bench/`).

```bash
pip install -e .                   # optional: installs global `cv`, `cv-mcp`, `cv-aml` commands (zero deps)
cv setup --mcp                     # one-shot onboarding: init → sync → ledger → memory → MCP install
cv daemon install                  # optional: register macOS launchd / Linux systemd --user / Windows background service
cv serve --open                    # start web console (中文 / EN) + hot index & open browser
cv doctor --bundle                 # export sanitized diagnostics zip (no chat text or tokens)
```

Or run directly without installation (zero dependencies, Python 3.9+):

```bash
python tools/cv.py doctor              # environment check (Python, Vault, MCP, AGY plugin, daemon status)
python tools/cv.py sync                # auto-ingest all local session sources (incremental + lineage)
python tools/cv.py serve               # web console at http://127.0.0.1:8791
python tools/cv.py mcp install --all   # register MCP in detected apps (or --clients claude,dsh)
python tools/cv.py agy-plugin install  # install/sync Antigravity auto-handoff & live side-pane plugin
python tools/cv.py mcp uninstall --client cursor  # safely remove context-vault entry (.bak-cv backup)
```

> **If `8791` is unavailable** — taken by another program, or inside a port range reserved by Windows (a known quirk once Hyper-V / WSL / Docker are enabled) — the service automatically falls back to `18791`, then `28791`, then any free port. The `cv serve` terminal and the tray menu show the address actually in use, and MCP clients discover it through `vault/serve.json`; nothing needs reconfiguring.

Migrate a session (dry-run by default — nothing touches real session dirs without `--apply`):

```bash
python tools/cv.py migrate ~/.claude/transcripts/ses_xxx.jsonl --target codex
python tools/cv.py import cv_xxxx --target codex --apply
python tools/cv.py import --agent antigravity --target codex --valid-projects-only --apply  # project-aware Codex Desktop sync (close Desktop first; auto-backups)
python tools/cv.py import --agent antigravity --target markdown --valid-projects-only --group-by-project  # grouped folders for ChatGPT/Claude Web Projects
```

For the full CLI reference, Windows `.exe` guide, scenario playbooks, environment variables, and troubleshooting, see **[docs/USAGE.en.md](docs/USAGE.en.md)** (English) or **[docs/USAGE.md](docs/USAGE.md)** (中文完整手册).

## 📦 What survives a migration

Honesty first — this is the whole table, not a highlight reel:

| Data | Status | Notes |
|---|---|---|
| Conversation & paired tool calls/results | ✅ carried | unpaired results are dropped and **counted** in the report |
| Reasoning / thinking summaries | ⚠️ partial | signatures & encrypted content are not portable — dropped by [spec §3.2](docs/snapshot-format.md) |
| Compaction boundaries | ✅ carried | become summary blocks; stateless-replay semantics |
| Developer-injected blocks (env etc.) | ❌ filtered | re-injected by the target agent's runtime |
| Token usage records | ✅ carried | lands in the ledger, not the migrated session |
| Sub-agent transcripts · images | ❌ not yet | |
| env / hooks / MCP config / permissions | ❌ stays with source | cannot and should not be moved |

## 🧠 Memory & Continuity backend — API at a glance (15 MCP tools)

| MCP tool | Purpose |
|---|---|
| `vault_project_list([include_archived, limit])` | list available projects and workstreams (respects `allowed_projects`) |
| `vault_resume(project[, workstream, budget_tokens])` | resume summary, user requirements, shared tasks, blockers, and sourced evidence |
| `vault_task_list(project[, workstream, status, limit])` | query cross-AI shared tasks by project, workstream, and status |
| `vault_task_create(project, title[, ...])` | create a shared task (disabled by default via `mcp_write_mode=disabled`; idempotent; rejects archived projects) |
| `vault_task_update(task_id[, ...])` | update task status/progress (disabled by default; optimistic `revision` lock; protects user-confirmed tasks) |
| `vault_work_report(project, summary[, ...])` | submit structured AI execution report / verification evidence for user review (disabled by default) |
| `vault_evidence(query[, project, agent, since, limit, budget_tokens, include_memories, include_history, redact])` | message-level engineering evidence (error logs, root cause, fix, verification, and source snapshot blocks) |
| `vault_remember(query[, kind, project, since, include_history])` | long-term memory with `#id` and snapshot/time provenance (superseded-chain aware) |
| `vault_memorize(content[, kind, project, pinned, supersedes])` | persist a new decision, constraint, pitfall, or preference directly to `memory_items` (snapshots stay immutable) |
| `vault_handoff([id, query, project_id, workstream, task_id, confirmed_only, project, agent, since, limit, budget_tokens, include_memories, redact])` | budgeted cross-tool handoff brief (`id` for single-snapshot 5-slot brief, `query` for task-scoped handoff, or `project_id` for project continuation brief) |
| `vault_context(query[, project, agent, since, no_decay, budget_tokens])` | relevant excerpts from history for the task at hand |
| `vault_search(query[, project, agent, since, no_decay, budget_tokens])` | full-text search over all snapshots (hot index & cold scan equivalent) |
| `vault_recent(limit)` | recent snapshots |
| `vault_snapshot(id)` | single snapshot detail (block distribution, live context, tokens) |
| `vault_stats()` | token ledger summary |

Ask your agent at the start of a task: *"what did we decide about X before?"* — it queries your own history, locally.

## 🗄️ How it works

```
vault/
├── snapshots/cv_*.json   # immutable, content-addressed (sha256 → id); lineage inside
├── vault.db              # index: search terms, ledger + usage_events, memories, audit, sync watermarks
├── outbox/               # dry-run migration output (never touches real dirs)
└── backups/              # cv backup: consistent zips, rotated
```

Two rules that don't bend: **snapshots are immutable** (any derived data lives in the index layer, never rewritten into snapshots), and **source session files are read-only** (the vault never modifies what an agent wrote). `cv serve` binds to loopback only, validates Host/Origin, and requires JSON content-type on writes — local processes work, drive-by web pages don't.

## Verified on a real machine (2026-10-27/12-03)

- 195 MB Codex rollout → 12 MB snapshot in **1.5 s**; 39 compaction boundaries, 224M tokens of usage, 838 tool-call pairs intact.
- **Bidirectional migration, both directions real-machine verified**: Codex→Claude resumes and continues accurately in Claude 2.1.181; Claude→Codex restores **373,160 tokens of full context** in Codex 0.153.4; Antigravity→**Codex / ChatGPT Desktop (`0.173.0`)** preserves project directories cleanly across `state_5.sqlite` + `thread_history_1.sqlite` + `.codex-global-state.sqlite`.
- Reverse-engineered and dodged both generations of Codex storage (`ordinal` integer schema + SQLite thread-store + Electron dual-ID `.codex-global-state.sqlite` project mappings).
- Test suite: **576 passed** (v0.18.0 release verification in isolated env; includes universal evidence service, pre-truncation scoping, `vault_evidence`, `cv evidence`, `cv handoff --query`, Web Deep Search & export, AML evidence/protocol/incremental index, isolation guards, cache fingerprints, isolated build & `--check`, Codex / ChatGPT Desktop sandbox round-trip & idempotency, Skill asset library & audit, and everything below) — legacy notes: Codex / ChatGPT Desktop sandbox round-trip & idempotency (`cv_codex.py`), automatic Antigravity subagent filtering (`conversation_summaries.db`), generic origin title skipping, `--valid-projects-only` and grouped-by-project Markdown exports (`_INDEX.md`), bounded/differentiated time decay (`DEFAULT_DECAY_FLOOR` / `no_decay`), long-path project scoping (`<=512` chars + basename fallback), hot/cold three-way equivalence with `project`/`agent`/`since` scoped filtering (and evolution-chain leaf `since`), bidirectional MCP (`vault_memorize` with `supersedes`, `vault_handoff`, 401/legacy-404 cold fallback), project rules compiler (`cv memory compile-rules` sentinel safety, `.bak-cv` backups & HTTP path guards), ledger CSV/Markdown export, backup CRC/SQLite verification & traversal guards, audit SQL filtering, Windows SHA-256 tray self-updater, SWR non-blocking caching, DeepSeek Harness V4/Zstd/Cordis round-trip, full-harness batch session migration (`plan_batch_migration` / `run_batch_migration` / `/migrate/batch` / `cv import --agent`), selective MCP install/uninstall with residual isolation, cross-agent skill workbench (`inspect` diff, safe `remove`, verified `rollback`, `connected_only` enforcement & self-invalidating caches), HTTP security headers / IPv6 guard / pre-body auth rejection, `/stats` & DB migration caching, 413 payload guards, and gzip compression — the resident index and the file-scan fallback must return identical results. Real-machine verified in **Codex / ChatGPT Desktop**, **DeepSeek Harness Desktop** (live MCP tool invocation, migrated Antigravity V4 `.jsonl.zstd` session rendering, and `/tdd` Skill recognition), **Claude Code 2.1.181**, and **Codex CLI 0.153.4**. CI runs JS syntax/runtime/unit checks (`S1-S8`, `MB1-MB5`, `MR1a-MR1d`, `B07`, `Q7`, `O4-O5`), a real-browser visibility + layout probe (5 viewports 380–2560px × 8 routes, 40/40 OK, zero overflow), stdlib-only module verification, and package smoke tests across Linux, Windows, and macOS.

## Design principles

1. **Read-only sources, never rewrite traffic** — the asset layer is strictly separate from the transport layer (proxies/gateways). Remove the proxy, reinstall it: the vault loses nothing.
2. **Honest over complete** — snapshots carry `completeness` flags; migration diffs list what cannot move; ledger estimates are labeled as estimates.
3. **Stateless replay** — server-side state is not portable; the live context is what follows the last compaction boundary, with summaries injected as the new session's first message.

## Dependencies & data sources

**Core features have zero external dependencies** (pure Python 3.9+ stdlib, modular architecture, `pip install -e .`). The token ledger works from usage records inside your own session files. Optional integrations (headroom proxy, relay billing APIs) are enhancements with environment-variable fallbacks (`CV_RELAY_PROFILES`, `CV_RELAY_KEY`):

| Feature | Provided by headroom | Without headroom |
|---|---|---|
| Savings-ledger import | `~/.headroom/savings_events.jsonl` + `proxy_savings.json` | built-in multi-client local collection (`cv ledger sync` / `quota`, no proxy) plus generic relay billing / web API (`cv ledger import-relay`) |
| Relay discovery for upstream probe / warm-up | `switcher-profiles.json` | environment variable `CV_RELAY_PROFILES='[{"id":"x","openai_api_url":"https://…","default_model":"…"}]'` |
| Auth for probe / warm-up | `headroom-auth-token.ps1` fetches the token automatically | environment variable `CV_RELAY_KEY` |
| Switch watch | listens for the `upstream-profile.json` written by Switcher | any program writing that file triggers it; or `cv watch --file` to watch any config |

Uninstall every integration: the vault loses one byte of nothing — only the enhancements above degrade, and imported ledger history belongs to the vault for good.

## 🆚 How this relates to neighbors

| | Context Vault | porters (session-migrate · txcript · `/import`) | memory layers (Mem0 · Letta) | proxies (headroom · LiteLLM) |
|---|---|---|---|---|
| Layer | **asset vault** | converter | memory | transport |
| Immutable content-addressed store + lineage | ✅ | — | — | — |
| Bidirectional migration | ✅ native 5 + bridged 18 | ✅ | — | — |
| Token ledger from session files | ✅ | — | — | own traffic only |
| Memory with provenance | ✅ (temporal engine v2, with conflict superseding; pluggable) | — | ✅ | — |
| Open format spec | ✅ [CC-BY](docs/snapshot-format.md) (txcript mapping included) | txcript `Simple` | — | — |

Porters are upstream adapters, not competitors — `cv ingest` and `cv export-harness` literally shell out to session-migrate for 18 formats. The vault owns what they don't: storage, lineage, ledger, audit.

## Harness matrix

| Channel | Coverage |
|---|---|
| Native read+write (real-machine verified) | Codex · Claude Code · Antigravity `.db`/Proto · DeepSeek Harness V4 Zstd · ZCode transcripts (read + experimental write-back) |
| Bridged read (`cv ingest`, 18 formats) | opencode · cursor · qwen · kimi · grok · antigravity · copilot · devin · hermes · kilo · mastracode · muse · omp · pi · vibe · openhands … |
| Bridged write (`cv export-harness`, 18 targets) | same list |
| Ledger sources | Claude Code · Codex · Antigravity · DeepSeek Harness · headroom · relay billing API · ZCode usage audit |
| Not supported | harnesses with encrypted local stores (e.g. Windsurf) |

## Roadmap

- **M0 ✅** format spec v0.1 · dual-source export · ledger import · probe
- **M1 ✅** SQLite vault · bidirectional migration (verified both ways) · diff preview
- **M2 ✅** resident service + web console · MCP backend · cache warming · sentry/watch · 18-format bridged intake
- **M3 ✅** memory layer (pluggable engine) · fork/tree lineage · audit timeline
- **M4 ✅** deep retrieval core (code-aware BM25 + lineage folding + SQLite inverted index) · temporal memory (superseded conflict resolution) · budgeted handoff compression · CodingVault-Bench open ablation
- **M5 ✅** local multi-client ledger & 5h quota ETA · native Antigravity WAL sync · AML multi-tenant adapter · local Ollama semantic layer (`cv semantic`) · Web Console Settings & Ops workbench · parallel SWR sub-100ms load
- **M6 ✅** Windows native Edge WebView2 desktop installer + ~887 KiB atomic hot-update slots · Antigravity cache-preserving auto-handoff & native project registry · 7-harness Skills library · bilingual console (`中文 / EN`) & sanitized diagnostics bundle · Zero-Daemon First PyPI release (`uvx context-vault-mcp`) with MCP lazy sync and optional close-to-exit
- **Next** macOS/Linux native desktop companion · optional encrypted backups · community feedback iterations

## FAQ

**How is this different from just reading `~/.claude/projects` myself?** You can — once, for one format, on one machine. The vault gives you one queryable store across every harness and month, with lineage when sessions evolve, an audit trail when upstreams change, and memory extraction over all of it.

**Does anything leave my machine?** No. No telemetry, no accounts, no API keys needed for core features. `serve` binds to 127.0.0.1; `probe` only calls the relay endpoints you configure.

**Is it free?** Completely free, with no paid plans. Core code is MIT open source and the format spec is CC-BY; both the PyPI package (`context-vault-mcp`) and the Windows native desktop installer (`ContextVault-Setup-v0.24.2.exe`) are distributed free on [PyPI](https://pypi.org/project/context-vault-mcp/) and [GitHub Releases](https://github.com/nghqqa/context-vault/releases).

## Contributing

Issues and PRs welcome. Format-spec discussions are the highest-value contributions — [snapshot-format.md](docs/snapshot-format.md) is the product.

## Glama MCP Registry

<a href="https://glama.ai/mcp/servers/nghqqa/context-vault">
  <img width="380" height="200" src="https://glama.ai/mcp/servers/nghqqa/context-vault/badge" alt="Context Vault MCP server" />
</a>

Browse Context Vault's MCP tools, quality score, and test it interactively on [Glama MCP Registry](https://glama.ai/mcp/servers/nghqqa/context-vault) or [MCP Inspector](https://glama.ai/mcp/inspector).

## License

Code **MIT** · format spec **CC-BY** ([snapshot-format.md](docs/snapshot-format.md)). All features, the PyPI package, and the Windows desktop app release are free to use.
