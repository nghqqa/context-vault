"""Release regressions using disposable native stores and synthetic conversations."""

import json
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from test_v016_codex_desktop import (
    _add_snapshot,
    _init_codex_desktop_sandbox,
    _init_vault,
)
import cv
import cv_codex
import cv_migrate
import cv_ops
import mcp_server


def add(vault, n, *, ref=None, cwd=None, extra=()):
    return _add_snapshot(
        vault,
        sid=f"cv_{n:016x}",
        agent="claude-code",
        session_ref=ref or str(n),
        cwd=str(cwd or vault.parent),
        created_at=f"2026-12-01T01:{n:02}:00Z",
        conversation=[
            {"type": "text", "role": "user", "content": f"request {n}"},
            *extra,
        ],
    )


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    home = tmp_path / "codex"
    _init_codex_desktop_sandbox(home)
    monkeypatch.setattr(cv, "CODEX_SESSIONS", home / "sessions")
    return _init_vault(tmp_path), home


def sync(vault, path):
    with closing(cv.db(vault)) as conn:
        conn.executescript(cv.SYNC_TABLE)
        result = cv.sync_one(conn, vault, path, cv.load_migrations(vault))
        conn.commit()
        return result


@pytest.mark.parametrize("native", [False, True])
def test_reimport_conflict_and_old_receipts(tmp_path, monkeypatch, native):
    home = tmp_path / "codex"
    if native:
        _init_codex_desktop_sandbox(home)
    monkeypatch.setattr(cv, "CODEX_SESSIONS", home / "sessions")
    vault = _init_vault(tmp_path)
    first = add(vault, 1, ref="same")
    path = Path(cv.do_import(vault, first, "codex", True)["dest"])
    initial = path.read_bytes()
    second = add(vault, 2, ref="same")
    assert cv.do_import(vault, second, "codex", True)["dest"] == str(path)
    assert any(p.read_bytes() == initial for p in (vault / "backups").rglob(path.name))
    with path.open("ab") as fh:
        fh.write(
            b'{"type":"event_msg","payload":{"type":"user_message","message":"local follow-up"}}\n'
        )
    continued = path.read_bytes()
    third = add(vault, 3, ref="same")
    result = cv_migrate.run_batch_migration(
        vault, source="claude", target="codex", apply=True
    )
    assert [(r["id"], r["action"]) for r in result["issues"]] == [(third, "conflict")]
    receipts = vault / "migrations.jsonl"
    history = [
        json.loads(line) for line in receipts.read_text(encoding="utf-8").splitlines()
    ]
    for entry in history:
        entry.pop("sha256", None)
    receipts.write_text(
        "".join(json.dumps(e) + "\n" for e in history), encoding="utf-8"
    )
    with pytest.raises(cv_codex.MigrationConflict):
        cv.do_import(vault, third, "codex", True)
    assert path.read_bytes() == continued


def test_desktop_preview_and_owned_usage(desktop):
    vault, home = desktop
    sid = add(
        vault,
        1,
        extra=[
            {"type": "tool_call", "name": "read", "call_id": "a", "arguments": {}},
            {"type": "tool_result", "call_id": "a", "content": "ok"},
        ],
    )
    preview = cv.do_import(vault, sid, "codex", False)
    assert not list((home / "sessions").rglob("*.jsonl"))
    actual = cv.do_import(vault, sid, "codex", True)
    assert (
        preview["dropped_by_type"]
        == actual["dropped_by_type"]
        == {"tool_call": 1, "tool_result": 1}
    )
    assert preview["lines"] == actual["lines"] and actual["dropped"] == 2
    path = Path(actual["dest"])

    def event_types(p):
        return [
            (o["type"], o["payload"].get("type"))
            for o in map(json.loads, p.read_text(encoding="utf-8").splitlines())
        ]

    assert event_types(path) == event_types(Path(preview["dest"]))
    usage = {
        "type": "token_usage_record",
        "payload": {
            "turn_id": "continued",
            "turn_token_usage": {
                "input_tokens": 20,
                "output_tokens": 10,
                "total_tokens": 30,
            },
        },
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(usage) + "\n")
    assert sync(vault, path) == "new"
    assert cv.owned_stats(vault)["total_tokens"] == 210
    assert sync(vault, path) == "skip"
    assert cv.owned_stats(vault)["total_tokens"] == 210


@pytest.mark.parametrize(
    "fault", ["session_index.jsonl", "migrations.jsonl", "database"]
)
def test_failed_publish_restores_prior_state_and_can_retry(desktop, monkeypatch, fault):
    vault, home = desktop
    sid = add(vault, 1, ref="same")
    initial = cv.do_import(vault, sid, "codex", True)
    dest = Path(initial["dest"])
    original = [dest, home / "session_index.jsonl", vault / "migrations.jsonl"]
    before = [p.read_bytes() for p in original]
    newer = add(vault, 2, ref="same")
    real_write = cv_codex._atomic_bytes

    def fail_once(path, data):
        if path.name == fault:
            raise OSError("simulated IO failure")
        real_write(path, data)

    class CommitFailure:
        def __init__(self, conn):
            self.conn = conn

        def __getattr__(self, name):
            return getattr(self.conn, name)

        def commit(self):
            raise sqlite3.OperationalError("simulated commit failure")

    with monkeypatch.context() as m:
        m.setattr(cv_codex, "_atomic_bytes", fail_once)
        with pytest.raises((OSError, sqlite3.OperationalError)):
            with cv_codex.CodexDesktopSession(vault) as batch:
                cv.do_import(vault, newer, "codex", True, codex_ctx=batch)
                if fault == "database":
                    batch.th_conn = CommitFailure(batch.th_conn)
    assert [p.read_bytes() for p in original] == before
    with closing(sqlite3.connect(home / "state_5.sqlite")) as db:
        assert (
            db.execute(
                "SELECT name FROM threads WHERE id=?", (initial["new_sid"],)
            ).fetchone()[0]
            == "request 1"
        )
    assert cv.do_import(vault, newer, "codex", True)["dest"] == str(dest)
    assert len(list((home / "sessions").rglob("*.jsonl"))) == 1


def test_batch_isolates_database_failure(desktop, monkeypatch):
    vault, home = desktop
    good = add(vault, 1, cwd=home / "good")
    bad = add(vault, 2, cwd=home / "bad")
    ensure = cv_codex.CodexDesktopSession._ensure_project

    def injected(self, cwd, start, end):
        result = ensure(self, cwd, start, end)
        if Path(cwd).name == "bad":
            raise sqlite3.IntegrityError("simulated row failure")
        return result

    with monkeypatch.context() as m:
        m.setattr(cv_codex.CodexDesktopSession, "_ensure_project", injected)
        result = cv_migrate.run_batch_migration(
            vault, target="codex", source="claude", apply=True
        )
    assert result["counts"]["migrated"] == result["counts"]["failed"] == 1
    assert result["issues"][0]["id"] == bad
    with closing(sqlite3.connect(home / "state_5.sqlite")) as db:
        assert db.execute("SELECT name FROM projects").fetchall() == [("good",)]
    assert len(list((home / "sessions").rglob("*.jsonl"))) == 1
    assert (
        cv_migrate.run_batch_migration(
            vault, target="codex", source="claude", apply=True
        )["counts"]["migrated"]
        == 1
    )
    assert {r["source"] for r in cv.load_migrations(vault).values()} == {good, bad}


def test_restore_prunes_only_selected_vault(tmp_path, monkeypatch):
    vault = _init_vault(tmp_path)
    monkeypatch.setattr(cv, "ZCODE_DB", tmp_path / "absent")
    source = tmp_path / "rollout-example.jsonl"
    source.write_text(
        json.dumps({"type": "session_meta", "payload": {"session_id": "same"}}) + "\n",
        encoding="utf-8",
    )
    for i in range(2):
        with source.open("a", encoding="utf-8") as fh:
            fh.write(
                json.dumps(
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [{"text": str(i)}],
                        },
                    }
                )
                + "\n"
            )
        monkeypatch.setattr(cv, "now_iso", lambda: f"2026-12-01T01:0{i}:00Z")
        sync(vault, source)
    original = {p.name: p.read_bytes() for p in (vault / "snapshots").glob("*.json")}
    restored = tmp_path / "restored"
    with ZipFile(cv_ops.backup_vault_api(vault)["path"]) as z:
        z.extractall(restored)
    assert cv_ops.prune_snapshots_api(restored, False)["drop_count"] == 1
    assert cv_ops.prune_snapshots_api(restored, True)["removed"] == 1
    assert {
        p.name: p.read_bytes() for p in (vault / "snapshots").glob("*.json")
    } == original
    for folder, count in ((vault, 2), (restored, 1)):
        with closing(cv.db(folder)) as db:
            rows = db.execute("SELECT id, path FROM snapshots").fetchall()
            ids = {row[0] for row in rows}
            assert all(Path(row[1]).parent == folder / "snapshots" for row in rows)
        assert len(ids) == count and ids == {
            p.stem for p in (folder / "snapshots").glob("*.json")
        }


def test_empty_dashboard_and_second_vault_on_busy_port(tmp_path, monkeypatch):
    a = _init_vault(tmp_path / "a")
    b = tmp_path / "empty"
    b.mkdir()
    assert "<html" in cv_ops.render_dashboard_html(b)
    monkeypatch.setattr(cv, "SERVE_FALLBACK_PORTS", [])
    first, _ = cv.build_vault_server(a, 0)
    threading.Thread(target=first.serve_forever, daemon=True).start()
    try:
        second, _ = cv.build_vault_server(b, first.server_address[1])
        try:
            assert first.server_address != second.server_address
            assert (
                json.loads((b / "serve.json").read_text(encoding="utf-8"))["port"]
                == second.server_address[1]
            )
        finally:
            second.server_close()
    finally:
        first.shutdown()
        first.server_close()


def test_nested_export_redaction(tmp_path):
    vault = _init_vault(tmp_path)
    token = "sk-" + "test" * 8
    args = {"list": [{"value": token}, 7, None, True]}
    source = tmp_path / "rollout-example.jsonl"
    source.write_text(
        "\n".join(
            map(
                json.dumps,
                [
                    {"type": "session_meta", "payload": {"session_id": "redaction"}},
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "function_call",
                            "call_id": "a",
                            "name": "sample",
                            "arguments": args,
                        },
                    },
                ],
            )
        ),
        encoding="utf-8",
    )
    sid = cv.cmd_export(
        SimpleNamespace(source=source, vault=vault, drop_developer=False, redact=True)
    )
    cleaned = cv.load_snapshot(vault, sid)["conversation"][0]["arguments"]
    assert cleaned["list"] == [{"value": "[REDACTED:API_KEY]"}, 7, None, True]
    assert token in source.read_text(encoding="utf-8")
    legacy = {"conversation": [{"args": args}]}
    assert cv.redact_envelope(legacy)[1] == 1
    assert legacy["conversation"][0]["args"] == cleaned


def test_grouped_markdown_incremental(tmp_path):
    vault = _init_vault(tmp_path)
    a, b = [tmp_path / company / "api" for company in ("a", "b")]
    ids = [add(vault, i, cwd=cwd) for i, cwd in enumerate((a, b, a), 1)]
    result = cv_migrate.run_batch_migration(
        vault, target="markdown", group_by_project=True
    )
    paths = {r["id"]: Path(r["dest"]) for r in result["items"]}
    assert paths[ids[0]].parent != paths[ids[1]].parent
    cv.do_import(vault, ids[0], "markdown", False, group_by_project=True)
    index = (paths[ids[0]].parent / "_INDEX.md").read_text(encoding="utf-8")
    assert ids[0] in index and ids[2] in index and ids[1] not in index


@pytest.mark.parametrize("stale", [False, True])
def test_mcp_auto_discovery_respects_selected_vault(tmp_path, monkeypatch, stale):
    a, b = [_init_vault(tmp_path / k) for k in ("a", "b")]
    add(a, 1)
    sid = add(b, 2)
    srv, idx = cv.build_vault_server(a, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.delenv("CV_VAULT_SVC", raising=False)
    monkeypatch.setattr(mcp_server, "_DEFAULT_SVC", base)
    monkeypatch.setattr(mcp_server, "SVC_BASE", base)
    if stale:
        (b / "serve.json").write_text(json.dumps({"url": base}), encoding="utf-8")
    try:
        mcp_server._svc_clear_neg()
        assert sid in mcp_server.dispatch("vault_recent", {}, b)
        assert sid in mcp_server.dispatch("vault_handoff", {"id": sid}, b)
        mcp_server._svc_clear_neg()
        mcp_server.dispatch("vault_memorize", {"content": "selected vault only"}, b)
        with closing(cv.db(b)) as db:
            assert (
                db.execute(
                    "SELECT count(*) FROM memory_items WHERE content='selected vault only'"
                ).fetchone()[0]
                == 1
            )
        with closing(cv.db(a)) as db:
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='memory_items'"
            ).fetchone():
                assert not db.execute(
                    "SELECT 1 FROM memory_items WHERE content='selected vault only'"
                ).fetchone()
    finally:
        srv.shutdown()
        srv.server_close()
        idx._close()
        mcp_server._svc_clear_neg()
