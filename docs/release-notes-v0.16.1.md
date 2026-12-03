# Context Vault v0.16.1 — Auto-Filter Antigravity Subagent Sessions & Generic Origin Titles

> **EN** | Patch release building on `v0.16.0`: automatically filters out Antigravity subagent / parallel worker sessions from top-level conversation discovery and batch migrations by inspecting `~/.gemini/antigravity/conversation_summaries.db` (`parent_conversation_id`, `nesting_depth > 0`, and `conversation_parents`) unless `--include-subagents` is explicitly set; skips generic harness origin names (`antigravity`, `codex`, `claude`, `claude-code`, `zcode`, `dsh`) when selecting Codex Desktop display titles in `cv_codex.clean_display_title()`, falling back cleanly to meaningful assistant replies when no user turn exists; and adds regression tests in `tests/test_v016_codex_desktop.py`.

> **中文** | 基于 `v0.16.0` 的体验修复版本：在 [tools/cv_projects.py](tools/cv_projects.py) 中新增 `_antigravity_subagent_refs()`，自动读取 `~/.gemini/antigravity/conversation_summaries.db` 中的 `parent_conversation_id`、`nesting_depth > 0` 与 `conversation_parents`，默认隐藏 Antigravity 子代理 / 并行 Worker 会话（与 ZCode 子代理过滤逻辑对齐，仅显式传 `--include-subagents` 时包含），避免批量导入 Codex Desktop 时混入无人类首句的汇报碎片；同时升级 `cv_codex.clean_display_title()` 跳过 `antigravity` / `codex` / `claude` / `zcode` / `dsh` 等通用来源名称，必要时提取助手实质答复或退回默认标题；并补充完整单元测试。

## ✨ Highlights / 更新亮点

- **Antigravity Subagent Auto-Filtering (`tools/cv_projects.py`, `tools/cv.py`)**:
  - Added `_antigravity_subagent_refs()` reading `_cv().HOME / ".gemini" / "antigravity" / "conversation_summaries.db"` (`COALESCE(parent_conversation_id, '') != '' OR COALESCE(nesting_depth, 0) > 0` union `conversation_parents`), and wired it into `resolve_top_conversations(..., include_subagents=False)` alongside ZCode subagents.
  - Prevents child subagent / worker sessions (`user=0, assistant=1` report-back threads) from appearing as top-level conversations in `cv list --top`, Web Console, and `plan_batch_migration` / `run_batch_migration`.
- **Generic Origin Title Filtering (`tools/cv_codex.py`)**:
  - Added `GENERIC_TITLES = frozenset({"antigravity", "codex", "claude", "claude-code", "zcode", "dsh"})` and updated `clean_display_title()` so generic origin strings are ignored in `summary_title`, `user_text`, and `raw_preview`, falling back to substantial assistant output before using the `"迁移会话"` fallback.
- **Regression Coverage (`tests/test_v016_codex_desktop.py`, `tools/check_console_js.py`)**:
  - Added `test_antigravity_subagent_filtering_and_generic_title_skip` verifying both `parent_conversation_id` / `nesting_depth > 0` and `conversation_parents` exclusion, `--include-subagents` opt-in, and generic title fallback.

## ✅ Verification receipts / 验证回执
- `py_compile` with `-W error::SyntaxWarning` (`tools/*.py`, `pro/*.py`, `tests/*.py`): **52 files OK** (zero warnings).
- `python -m pytest -W error::SyntaxWarning -q`: **279 passed in 95.56s** (0 failed, 0 skipped).
- `python tools/check_console_js.py` (`emit` + `node --check` + `run` + `unit`): **`console unit OK`** (`B03`–`B07`, `T1`, `T4`, `M1`–`M3`, `F1`, `Q1`–`Q7`, `O1`–`O5`, `S1`–`S8`, `MB1`–`MB5`).
- `python tools/check_console_overflow.py`: **5 viewports × 8 routes/tabs (40/40 OK)** (`380 / 900 / 1000 / 1440 / 2560px`).
- Stdlib-only 27-module engine import smoke check (forward & reverse load order): **27 modules fwd+rev OK**, zero third-party deps.
- `dist/ContextVault.exe` (`17.49 MiB`, `18,341,869 bytes`, SHA-256 `34da2d3478b13c8c31a3a5689164d7949c841f05d7913e0bb1bb365ce325dac0`): verified `--check` (`自检结论: OK`, `3113 快照 / 999569 词项`) and `--mcp` stdio JSON-RPC `initialize` (`v0.16.1`) + `tools/list` (`8` tools).

**Full diff**: https://github.com/nghqqa/context-vault/compare/v0.16.0...v0.16.1
