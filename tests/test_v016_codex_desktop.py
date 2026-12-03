"""v0.16.0: Codex / ChatGPT Desktop 保留项目目录迁移、有效项目过滤与 Markdown 按项目分文件夹导出测试。"""
from __future__ import annotations

import json
import sqlite3
import sys
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import cv  # noqa: E402
import cv_codex  # noqa: E402
import cv_migrate  # noqa: E402


def _init_vault(root: Path) -> Path:
    vault = root / "vault"
    vault.mkdir(parents=True, exist_ok=True)
    (vault / "snapshots").mkdir(parents=True, exist_ok=True)
    (vault / "outbox").mkdir(parents=True, exist_ok=True)
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    conn.commit()
    conn.close()
    return vault


def _add_snapshot(
    vault: Path,
    *,
    sid: str,
    agent: str,
    session_ref: str,
    cwd: str,
    created_at: str,
    summary_title: str = "",
    conversation: list[dict],
) -> str:
    env = {
        "schema": "context-snapshot/0.1",
        "created_at": created_at,
        "capture": {
            "agent": agent,
            "source_format": f"{agent}-native",
            "session_ref": session_ref,
            "cwd": cwd,
            "completeness": "full",
            "model": "gemini-3-pro",
        },
        "lineage": {"parent_snapshot": None},
        "conversation": conversation,
        "stats": {
            "blocks_total": len(conversation),
            "blocks_dropped": 0,
            "tokens_in": 100,
            "tokens_out": 80,
            "reasoning_tokens": 0,
            "cache_read": 0,
            "cache_write": 0,
            "total_tokens": 180,
            "cost_usd": 0.0,
            "usage_events": 1,
        },
    }
    (vault / "snapshots" / f"{sid}.json").write_text(
        json.dumps(env, ensure_ascii=False), encoding="utf-8"
    )
    conn = cv.db(vault)
    try:
        conn.execute(
            "INSERT INTO snapshots(id, created_at, agent, source_format, provider, model,"
            " session_ref, originator, completeness, tokens_in, tokens_out, reasoning_tokens,"
            " cache_read, cache_write, total_tokens, cost_usd, usage_events, blocks_total,"
            " blocks_dropped, path, cwd, summary_title)"
            " VALUES(?, ?, ?, ?, 'google', 'gemini-3-pro', ?, ?, 'full', 100, 80, 0, 0, 0, 180, 0.0, 1, ?, 0, ?, ?, ?)",
            (
                sid,
                created_at,
                agent,
                f"{agent}-native",
                session_ref,
                f"{agent}-cli",
                len(conversation),
                f"/fake/{sid}",
                cwd,
                summary_title,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return sid


def _init_codex_desktop_sandbox(codex_home: Path) -> None:
    codex_home.mkdir(parents=True, exist_ok=True)
    (codex_home / "sessions").mkdir(parents=True, exist_ok=True)
    (codex_home / "sqlite").mkdir(parents=True, exist_ok=True)

    st = sqlite3.connect(codex_home / "state_5.sqlite")
    st.executescript(
        """
        CREATE TABLE projects (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          metadata TEXT NOT NULL,
          position INTEGER NOT NULL,
          created_at_ms INTEGER NOT NULL,
          updated_at_ms INTEGER NOT NULL
        );
        CREATE TABLE project_roots (
          project_id TEXT NOT NULL,
          position INTEGER NOT NULL,
          path TEXT NOT NULL,
          PRIMARY KEY (project_id, position)
        );
        CREATE TABLE project_idempotency_keys (
          key TEXT PRIMARY KEY,
          project_id TEXT NOT NULL,
          created_at_ms INTEGER NOT NULL
        );
        CREATE TABLE threads (
          id TEXT PRIMARY KEY,
          rollout_path TEXT NOT NULL,
          created_at INTEGER NOT NULL,
          updated_at INTEGER NOT NULL,
          source TEXT NOT NULL,
          model_provider TEXT NOT NULL,
          cwd TEXT NOT NULL,
          title TEXT NOT NULL,
          sandbox_policy TEXT NOT NULL,
          approval_mode TEXT NOT NULL,
          tokens_used INTEGER NOT NULL,
          has_user_event INTEGER NOT NULL,
          archived INTEGER NOT NULL,
          archived_at INTEGER,
          cli_version TEXT NOT NULL,
          first_user_message TEXT NOT NULL,
          memory_mode TEXT NOT NULL,
          model TEXT,
          reasoning_effort TEXT,
          created_at_ms INTEGER NOT NULL,
          updated_at_ms INTEGER NOT NULL,
          thread_source TEXT,
          preview TEXT,
          recency_at INTEGER,
          recency_at_ms INTEGER,
          history_mode TEXT,
          name TEXT,
          is_pinned INTEGER NOT NULL,
          project_id TEXT,
          originator TEXT,
          creator_user_id TEXT,
          creator_account_id TEXT
        );
        INSERT INTO threads(
          id, rollout_path, created_at, updated_at, source, model_provider,
          cwd, title, sandbox_policy, approval_mode, tokens_used, has_user_event,
          archived, cli_version, first_user_message, memory_mode, created_at_ms,
          updated_at_ms, is_pinned, originator, creator_user_id, creator_account_id
        ) VALUES(
          '00000000-0000-4000-8000-000000000001', '/seed/rollout.jsonl', 1700000000,
          1700000000, 'vscode', 'custom', '/seed', 'seed', '{}', 'never', 0, 1,
          0, '0.171.0', 'seed', 'enabled', 1700000000000, 1700000000000, 0,
          'Codex Desktop', 'usr_test_1', 'acc_test_1'
        );
        """
    )
    st.commit()
    st.close()

    th = sqlite3.connect(codex_home / "thread_history_1.sqlite")
    th.executescript(
        """
        CREATE TABLE thread_turns (
          thread_id TEXT NOT NULL,
          turn_id TEXT NOT NULL,
          rollout_ordinal INTEGER NOT NULL,
          status TEXT NOT NULL,
          error_json TEXT,
          started_at INTEGER NOT NULL,
          completed_at INTEGER,
          duration_ms INTEGER,
          first_user_item_id TEXT,
          final_agent_item_id TEXT,
          rollout_byte_offset INTEGER NOT NULL,
          rollout_end_ordinal INTEGER NOT NULL,
          rollout_end_byte_offset INTEGER NOT NULL,
          root_turn_id TEXT NOT NULL,
          PRIMARY KEY (thread_id, turn_id)
        );
        CREATE TABLE thread_items (
          thread_id TEXT NOT NULL,
          turn_id TEXT NOT NULL,
          item_id TEXT NOT NULL,
          rollout_ordinal INTEGER NOT NULL,
          created_at_ms INTEGER NOT NULL,
          item_json TEXT NOT NULL,
          item_type TEXT NOT NULL,
          updated_at_ordinal INTEGER NOT NULL,
          started_at_ms INTEGER NOT NULL,
          completed_at_ms INTEGER NOT NULL,
          PRIMARY KEY (thread_id, item_id)
        );
        CREATE TABLE thread_history_projection_state (
          thread_id TEXT PRIMARY KEY,
          next_rollout_byte_offset INTEGER NOT NULL,
          next_rollout_ordinal INTEGER NOT NULL
        );
        """
    )
    th.commit()
    th.close()

    cdb = sqlite3.connect(codex_home / "sqlite" / "codex.db")
    cdb.executescript(
        """
        CREATE TABLE local_thread_catalog_hosts (
          host_id TEXT PRIMARY KEY,
          host_kind TEXT NOT NULL
        );
        CREATE TABLE local_thread_catalog (
          host_id TEXT NOT NULL,
          thread_id TEXT NOT NULL,
          display_title TEXT,
          source_created_at REAL NOT NULL,
          source_updated_at REAL NOT NULL,
          cwd TEXT,
          source_kind TEXT,
          source_detail TEXT,
          model_provider TEXT,
          git_branch TEXT,
          observation_sequence INTEGER NOT NULL,
          missing_candidate INTEGER NOT NULL,
          thread_source TEXT,
          source_recency_at REAL,
          pending_observed_title INTEGER NOT NULL,
          project_id TEXT,
          PRIMARY KEY (host_id, thread_id)
        );
        CREATE TABLE local_thread_catalog_metadata (
          id INTEGER PRIMARY KEY,
          catalog_revision INTEGER NOT NULL
        );
        INSERT INTO local_thread_catalog_metadata(id, catalog_revision) VALUES(1, 0);
        CREATE TABLE local_thread_catalog_sync_state (
          host_id TEXT PRIMARY KEY,
          watermark_updated_at REAL,
          observation_sequence INTEGER NOT NULL,
          last_full_reconciled_at INTEGER
        );
        INSERT INTO local_thread_catalog_sync_state(
          host_id, watermark_updated_at, observation_sequence, last_full_reconciled_at
        ) VALUES('local', 0, 0, 0);
        """
    )
    cdb.commit()
    cdb.close()

    gs = sqlite3.connect(codex_home / ".codex-global-state.sqlite")
    gs.execute(
        "CREATE TABLE settings(scope TEXT NOT NULL, key TEXT NOT NULL, value TEXT, PRIMARY KEY(scope, key))"
    )
    gs.commit()
    gs.close()


class V016CodexDesktopTests(unittest.TestCase):
    def test_desktop_roundtrip_idempotency_and_filters(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vault = _init_vault(root)
            proj_a = root / "alpha-app"
            proj_b = root / "beta-service"
            dist_dir = root / "dist"
            deleted_dir = root / "gone-project"
            for d in (proj_a, proj_b, dist_dir):
                d.mkdir(parents=True, exist_ok=True)

            codex_home = root / "sandbox_codex"
            _init_codex_desktop_sandbox(codex_home)
            fake_sessions = codex_home / "sessions"

            s1 = _add_snapshot(
                vault,
                sid="cv_agv_alpha_1",
                agent="antigravity",
                session_ref="agv-ref-1",
                cwd=str(proj_a),
                created_at="2026-12-01T10:00:00+08:00",
                summary_title="Analyzed foo.py:L1-20",
                conversation=[
                    {"type": "compaction", "summary": "先前完成初始化设计"},
                    {"type": "text", "role": "developer", "content": "hidden dev prompt"},
                    {"type": "text", "role": "user", "content": "实现 Alpha 模块并修复认证流程", "ts": "2026-12-01T10:00:01+08:00"},
                    {"type": "tool_call", "call_id": "tc1", "name": "view_file", "arguments": {"path": "foo.py"}},
                    {"type": "tool_result", "call_id": "tc1", "content": "ok"},
                    {"type": "text", "role": "assistant", "content": "已完成 Alpha 模块认证重构。", "ts": "2026-12-01T10:02:00+08:00"},
                    {"type": "text", "role": "user", "content": "补充单元测试", "ts": "2026-12-01T10:03:00+08:00"},
                    {"type": "agent_message", "author": "reviewer", "recipient": "user", "content": "测试全绿", "ts": "2026-12-01T10:04:00+08:00"},
                ],
            )
            s2 = _add_snapshot(
                vault,
                sid="cv_agv_beta_1",
                agent="antigravity",
                session_ref="agv-ref-2",
                cwd=str(proj_b),
                created_at="2026-12-02T11:00:00+08:00",
                summary_title="Beta 队列消费者重构",
                conversation=[
                    {"type": "text", "role": "user", "content": "重构 Beta 队列消费", "ts": "2026-12-02T11:00:01+08:00"},
                    {"type": "text", "role": "assistant", "content": "已切换到死信队列。", "ts": "2026-12-02T11:01:00+08:00"},
                ],
            )
            s_dist = _add_snapshot(
                vault,
                sid="cv_agv_dist_1",
                agent="antigravity",
                session_ref="agv-ref-dist",
                cwd=str(dist_dir),
                created_at="2026-12-02T12:00:00+08:00",
                summary_title="dist temp build",
                conversation=[{"type": "text", "role": "user", "content": "构建 dist"}],
            )
            s_gone = _add_snapshot(
                vault,
                sid="cv_agv_gone_1",
                agent="antigravity",
                session_ref="agv-ref-gone",
                cwd=str(deleted_dir),
                created_at="2026-12-02T13:00:00+08:00",
                summary_title="deleted proj",
                conversation=[{"type": "text", "role": "user", "content": "旧项目"}],
            )
            s_empty = _add_snapshot(
                vault,
                sid="cv_agv_empty_1",
                agent="antigravity",
                session_ref="agv-ref-empty",
                cwd="",
                created_at="2026-12-02T14:00:00+08:00",
                summary_title="empty workspace",
                conversation=[{"type": "text", "role": "user", "content": "无目录对话"}],
            )

            with (
                mock.patch.object(cv, "HOME", root),
                mock.patch.object(cv, "CODEX_SESSIONS", fake_sessions),
            ):
                # 1) valid_projects_only 过滤应仅保留真实非临时项目 (alpha-app + beta-service)
                plan_all = cv_migrate.plan_batch_migration(
                    vault, source="antigravity", target="codex", valid_projects_only=False
                )
                self.assertEqual(plan_all["counts"]["total"], 5)
                self.assertTrue(plan_all["codex_desktop_detected"])

                plan_valid = cv_migrate.plan_batch_migration(
                    vault, source="antigravity", target="codex", valid_projects_only=True
                )
                self.assertEqual(plan_valid["counts"]["total"], 2)
                self.assertEqual({it["id"] for it in plan_valid["items"]}, {s1, s2})
                self.assertTrue(plan_valid["valid_projects_only"])

                # 2) HTTP GET /migrate/batch?valid_projects=1 & POST /migrate/batch 校验
                srv, _idx = cv.build_vault_server(vault, 0)
                port = srv.server_address[1]
                import threading
                threading.Thread(target=srv.serve_forever, daemon=True).start()
                try:
                    c = HTTPConnection("127.0.0.1", port, timeout=5)
                    c.request("GET", "/migrate/batch?source=antigravity&target=codex&valid_projects=1")
                    r_get = json.loads(c.getresponse().read().decode("utf-8"))
                    c.close()
                    self.assertEqual(r_get["counts"]["total"], 2)

                    c2 = HTTPConnection("127.0.0.1", port, timeout=5)
                    c2.request(
                        "POST",
                        "/migrate/batch",
                        body=json.dumps({
                            "source": "antigravity",
                            "target": "markdown",
                            "valid_projects_only": True,
                            "group_by_project": True,
                        }).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                    )
                    r_md_http = json.loads(c2.getresponse().read().decode("utf-8"))
                    c2.close()
                    self.assertFalse(r_md_http["applied"])
                    self.assertTrue(r_md_http["group_by_project"])
                    self.assertEqual(r_md_http["counts"]["migrated"], 2)
                    proj_root = vault / "outbox" / "projects"
                    alpha = proj_root / cv_migrate._md_project_folder_name(str(proj_a))
                    beta = proj_root / cv_migrate._md_project_folder_name(str(proj_b))
                    self.assertTrue((alpha / "_INDEX.md").is_file())
                    self.assertTrue((beta / "_INDEX.md").is_file())
                    alpha_mds = list(alpha.glob("2026-12-01-*.md"))
                    self.assertEqual(len(alpha_mds), 1)
                finally:
                    srv.shutdown()
                    srv.server_close()
                    _idx._close()

                # 默认 group_by_project=False 保持 brief-*.md
                md_default = cv_migrate.run_batch_migration(
                    vault, source="antigravity", target="markdown", valid_projects_only=True
                )
                self.assertFalse(md_default["group_by_project"])
                self.assertTrue(all(Path(it["dest"]).name.startswith("brief-") for it in md_default["items"]))

                # 3) 整批写入 Codex Desktop 沙箱 (仅备份 1 次 + 写满 4 库 + 清洗噪声标题 + 字节偏移对齐)
                res = cv_migrate.run_batch_migration(
                    vault, source="antigravity", target="codex", valid_projects_only=True, apply=True
                )
                self.assertTrue(res["applied"])
                self.assertTrue(res["codex_desktop"])
                self.assertIsNotNone(res["codex_backup"])
                self.assertEqual(res["counts"]["migrated"], 2)
                bdir = vault / "backups" / res["codex_backup"]
                self.assertTrue((bdir / "state_5.sqlite").is_file())
                self.assertTrue((bdir / "thread_history_1.sqlite").is_file())
                self.assertTrue((bdir / "sqlite" / "codex.db").is_file())
                self.assertTrue((bdir / ".codex-global-state.sqlite").is_file())

                st = sqlite3.connect(codex_home / "state_5.sqlite")
                st.row_factory = sqlite3.Row
                prows = st.execute("SELECT * FROM projects").fetchall()
                self.assertEqual(len(prows), 2)
                self.assertEqual(st.execute("SELECT COUNT(*) FROM project_roots").fetchone()[0], 2)
                self.assertEqual(st.execute("SELECT COUNT(*) FROM project_idempotency_keys").fetchone()[0], 2)

                trows = {r["cwd"]: dict(r) for r in st.execute("SELECT * FROM threads WHERE originator='Codex Desktop' AND id != '00000000-0000-4000-8000-000000000001'")}
                self.assertEqual(len(trows), 2)
                ta = trows[cv_codex.norm_cwd(str(proj_a))]
                self.assertEqual(ta["source"], "vscode")
                self.assertTrue(ta["project_id"])
                self.assertFalse(ta["name"].startswith("Analyzed "))
                self.assertIn("实现 Alpha 模块", ta["name"])
                self.assertEqual(ta["creator_user_id"], "usr_test_1")

                # 校验 rollout & thread_history_1 字节偏移对齐 + 过滤 foreign tool_call/developer
                rollout_a = Path(ta["rollout_path"])
                raw_bytes = rollout_a.read_bytes()
                raw_text = raw_bytes.decode("utf-8")
                self.assertNotIn("hidden dev prompt", raw_text)
                self.assertNotIn("view_file", raw_text)
                self.assertIn("先前完成初始化设计", raw_text)
                self.assertIn("[reviewer → user] 测试全绿", raw_text)

                th = sqlite3.connect(codex_home / "thread_history_1.sqlite")
                th.row_factory = sqlite3.Row
                turns_a = th.execute(
                    "SELECT * FROM thread_turns WHERE thread_id=? ORDER BY rollout_ordinal", (ta["id"],)
                ).fetchall()
                self.assertEqual(len(turns_a), 2)
                pstate = th.execute(
                    "SELECT * FROM thread_history_projection_state WHERE thread_id=?", (ta["id"],)
                ).fetchone()
                self.assertEqual(pstate["next_rollout_byte_offset"], len(raw_bytes))
                self.assertEqual(pstate["next_rollout_ordinal"], len(raw_text.splitlines()))
                th.close()

                cdb = sqlite3.connect(codex_home / "sqlite" / "codex.db")
                cat_cnt = cdb.execute("SELECT COUNT(*) FROM local_thread_catalog").fetchone()[0]
                self.assertEqual(cat_cnt, 2)
                cdb.close()

                gs = sqlite3.connect(codex_home / ".codex-global-state.sqlite")
                lprojs = cv_codex._get_json_setting(gs, "global", "local-projects", {})
                uorder = cv_codex._get_json_setting(
                    gs, "electron-owner-atoms:signed-out", "unified-sidebar-project-order-v1", []
                )
                assign = cv_codex._get_json_setting(gs, "global", "thread-project-assignments", {})
                roots_cfg = cv_codex._get_json_setting(
                    gs, "global", "electron-owner-value:electron-saved-workspace-roots:signed-out", []
                )
                self.assertEqual(len(lprojs), 2)
                self.assertEqual(len(uorder), 2)
                self.assertIn(ta["id"], assign)
                self.assertEqual(len(roots_cfg), 2)
                gs.close()
                st.close()

                # session_index.jsonl 与 migrations.jsonl 校验
                si_rows = [
                    json.loads(ln)
                    for ln in (codex_home / "session_index.jsonl").read_text(encoding="utf-8").splitlines()
                    if ln.strip()
                ]
                self.assertEqual(len(si_rows), 2)

                # 4) 幂等重跑: skip_migrated=False 再次应用后不应产生任何重复项目/线程/索引行
                res2 = cv_migrate.run_batch_migration(
                    vault,
                    source="antigravity",
                    target="codex",
                    valid_projects_only=True,
                    skip_migrated=False,
                    apply=True,
                )
                self.assertEqual(res2["counts"]["migrated"], 2)
                st2 = sqlite3.connect(codex_home / "state_5.sqlite")
                self.assertEqual(st2.execute("SELECT COUNT(*) FROM projects").fetchone()[0], 2)
                self.assertEqual(st2.execute("SELECT COUNT(*) FROM threads").fetchone()[0], 3)  # seed + 2
                st2.close()
                si_rows2 = [
                    ln
                    for ln in (codex_home / "session_index.jsonl").read_text(encoding="utf-8").splitlines()
                    if ln.strip()
                ]
                self.assertEqual(len(si_rows2), 2)

                # 5) 运行中进程安全拦截
                with mock.patch.object(cv_codex, "check_codex_desktop_running", return_value=["ChatGPT.exe"]):
                    with self.assertRaises(cv.BadMigrateTarget):
                        cv_migrate.do_import(vault, s1, "codex", apply=True)

                # 6) CLI cv.main --valid-projects-only / --group-by-project 参数解析与执行
                cv.main([
                    "--vault", str(vault), "import",
                    "--agent", "antigravity", "--target", "markdown",
                    "--valid-projects-only", "--group-by-project",
                ])
                self.assertTrue((alpha / "_INDEX.md").is_file())

    def test_cli_fallback_when_no_state5_db(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vault = _init_vault(root)
            proj = root / "pure-cli-proj"
            proj.mkdir()
            s1 = _add_snapshot(
                vault,
                sid="cv_cli_only_1",
                agent="claude",
                session_ref="cl-ref-1",
                cwd=str(proj),
                created_at="2026-12-01T09:00:00+08:00",
                conversation=[
                    {"type": "text", "role": "user", "content": "hi"},
                    {"type": "text", "role": "assistant", "content": "hello"},
                ],
            )
            fake_sessions = root / "codex_cli_only" / "sessions"
            with mock.patch.object(cv, "CODEX_SESSIONS", fake_sessions):
                self.assertFalse(cv_codex.has_codex_desktop())
                res = cv_migrate.do_import(vault, s1, "codex", apply=True)
                self.assertTrue(res["applied"])
                self.assertFalse(res.get("desktop_registered", False))
                self.assertTrue(Path(res["dest"]).is_file())
                self.assertFalse((fake_sessions.parent / "state_5.sqlite").exists())

    def test_antigravity_subagent_filtering_and_generic_title_skip(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vault = _init_vault(root)
            proj = root / "agv-main-proj"
            proj.mkdir()

            agv_root = root / ".gemini" / "antigravity"
            agv_root.mkdir(parents=True, exist_ok=True)
            cs = sqlite3.connect(agv_root / "conversation_summaries.db")
            cs.executescript(
                """
                CREATE TABLE conversation_summaries (
                  conversation_id TEXT PRIMARY KEY,
                  parent_conversation_id TEXT,
                  nesting_depth INTEGER
                );
                CREATE TABLE conversation_parents (
                  conversation_id TEXT NOT NULL,
                  parent_id TEXT NOT NULL
                );
                INSERT INTO conversation_summaries VALUES('agv_main_1', '', 0);
                INSERT INTO conversation_summaries VALUES('agv_sub_depth_1', 'agv_main_1', 1);
                INSERT INTO conversation_parents VALUES('agv_sub_par_1', 'agv_main_1');
                """
            )
            cs.commit()
            cs.close()

            s_main = _add_snapshot(
                vault, sid="cv_agv_main_1", agent="antigravity", session_ref="agv_main_1",
                cwd=str(proj), created_at="2026-12-03T10:00:00+08:00",
                summary_title="主对话标题", conversation=[{"type": "text", "role": "user", "content": "主任务"}],
            )
            _add_snapshot(
                vault, sid="cv_agv_sub_1", agent="antigravity", session_ref="agv_sub_depth_1",
                cwd=str(proj), created_at="2026-12-03T10:01:00+08:00",
                summary_title="antigravity", conversation=[{"type": "text", "role": "assistant", "content": "子代理汇报"}],
            )
            _add_snapshot(
                vault, sid="cv_agv_sub_2", agent="antigravity", session_ref="agv_sub_par_1",
                cwd=str(proj), created_at="2026-12-03T10:02:00+08:00",
                summary_title="antigravity", conversation=[{"type": "text", "role": "assistant", "content": "子代理2汇报"}],
            )

            with mock.patch.object(cv, "HOME", root):
                tops = cv.resolve_top_conversations(vault, agent="antigravity", include_subagents=False)
                self.assertEqual([x["id"] for x in tops], [s_main])

                plan = cv_migrate.plan_batch_migration(vault, source="antigravity")
                self.assertEqual([x["id"] for x in plan["items"]], [s_main])

                all_with_sub = cv.resolve_top_conversations(vault, agent="antigravity", include_subagents=True)
                self.assertEqual(len(all_with_sub), 3)

            # generic title 'antigravity' / '[迁移自历史上下文]' 跳过，优先提取助手实质摘要
            self.assertEqual(
                cv_codex.clean_display_title(
                    "antigravity",
                    [{"user_text": "[迁移自历史上下文]", "assistants": [("核心重构结果摘要", 1.0)]}],
                ),
                "核心重构结果摘要",
            )
            self.assertEqual(
                cv_codex.clean_display_title(
                    "antigravity",
                    [{"user_text": "[迁移自历史上下文]", "assistants": []}],
                    raw_preview="antigravity",
                ),
                "迁移会话",
            )


if __name__ == "__main__":
    unittest.main()
