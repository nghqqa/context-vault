"""全仓深度审计 P0–P3 修复回归测试套件。"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
import zipfile
from array import array
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
PLUGIN_SRC = ROOT / "plugins" / "context-vault-agy" / "src"
SCRIPTS = ROOT / "scripts"
for _p in (str(TOOLS), str(PLUGIN_SRC), str(SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


# ── P0 #2: VaultIndex CVA2 binary framing (no b"|S|" corruption) ──────────────

def test_cv_index_arrays_blob_handles_separator_bytes():
    import cv_index

    # Construct arrays whose raw bytes explicitly contain b"|S|" (0x7c, 0x53, 0x7c)
    doc_sid = array("I", [0x007C537C, 1, 2])
    doc_bidx = array("I", [0, 0x7C537C00, 3])
    doc_len = array("H", [0x537C, 0x007C, 100])
    doc_w = array("d", [1.0, 2.0, 3.0])

    blob = cv_index.VaultIndex._arrays_blob(doc_sid, doc_bidx, doc_len, doc_w)
    assert blob.startswith(b"CVA2")
    assert b"|S|" in blob
    parsed = cv_index.VaultIndex._arrays_from_blob(blob)
    assert parsed is not None
    r_sid, r_bidx, r_len, r_w = parsed
    assert list(r_sid) == list(doc_sid)
    assert list(r_bidx) == list(doc_bidx)
    assert list(r_len) == list(doc_len)
    assert list(r_w) == list(doc_w)

    # Legacy b"|S|" format remains readable when no collision occurs
    legacy_blob = b"|S|".join((
        array("I", [1]).tobytes(),
        array("I", [2]).tobytes(),
        array("H", [3]).tobytes(),
        array("d", [1.5]).tobytes(),
    ))
    parsed_legacy = cv_index.VaultIndex._arrays_from_blob(legacy_blob)
    assert parsed_legacy is not None
    assert list(parsed_legacy[0]) == [1]


# ── P0 #4: Autotrack clear_derived_data preserves confirmed task reports ──────

def test_autotrack_clear_derived_keeps_confirmed_reports(tmp_path):
    import cv_autotrack
    import cv_continuity_db
    import cv_project_hub
    import cv_tasks

    vault = tmp_path / "v"
    vault.mkdir()
    proj = cv_project_hub.create_project(vault, "P1")
    pid = proj["project_id"]
    task = cv_tasks.create_task(vault, pid, title="T1", actor="user")
    tid = task["task_id"]

    conn = cv_continuity_db.open_rw(vault)
    try:
        now = cv_continuity_db.utc_now_iso()
        conn.execute(
            "INSERT INTO work_events(event_id, idempotency_key, message_uid, project_id, session_ref, "
            "snapshot_id, block_idx, agent, ts, event_type, origin, summary, excerpt, confidence, "
            "confidence_band, review_status, acceptance_status, extractor_version, created_at) "
            "VALUES('e_conf','ik1','m1',?,'s1','snap1',0,'codex',?,'task_completed','agent_report',"
            "'done','done',0.9,'high','confirmed','accepted','rule-v0.2.0',?)",
            (pid, now, now),
        )
        conn.execute(
            "INSERT INTO work_events(event_id, idempotency_key, message_uid, project_id, session_ref, "
            "snapshot_id, block_idx, agent, ts, event_type, origin, summary, excerpt, confidence, "
            "confidence_band, review_status, acceptance_status, extractor_version, created_at) "
            "VALUES('e_pend','ik2','m2',?,'s1','snap1',1,'codex',?,'task_requested','user_direct',"
            "'todo','todo',0.9,'high','pending','pending','rule-v0.2.0',?)",
            (pid, now, now),
        )
        conn.execute(
            "INSERT INTO autotrack_task_reports(report_id, task_id, project_id, event_id, agent, "
            "event_type, origin, summary, ts) VALUES('r_conf',?,?,'e_conf','codex','task_completed',"
            "'agent_report','ok',?)",
            (tid, pid, now),
        )
        conn.execute(
            "INSERT INTO autotrack_task_reports(report_id, task_id, project_id, event_id, agent, "
            "event_type, origin, summary, ts) VALUES('r_pend',?,?,'e_pend','codex','task_requested',"
            "'user_direct','p',?)",
            (tid, pid, now),
        )
        conn.commit()
    finally:
        conn.close()

    res = cv_autotrack.clear_derived_data(vault, project_id=pid, keep_confirmed=True)
    assert res["events_deleted"] == 1
    conn2 = cv_continuity_db.open_ro(vault)
    try:
        rids = [r[0] for r in conn2.execute("SELECT report_id FROM autotrack_task_reports").fetchall()]
        assert "r_conf" in rids
    finally:
        conn2.close()


# ── P0 #5: verify_backup_api no UnboundLocalError on corrupt/missing-db zip ──

def test_verify_backup_api_missing_db_no_unboundlocal(tmp_path):
    import cv_ops

    vault = tmp_path / "v"
    backups = vault / "backups"
    backups.mkdir(parents=True)
    zp = backups / "bad.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("readme.txt", "no vault db here")

    res = cv_ops.verify_backup_api(vault, "bad.zip")
    assert res["ok"] is False
    assert "continuity" in res
    assert res["continuity"] is None


# ── P0 #6: MCP & HTTP surrogate safety ────────────────────────────────────────

def test_mcp_and_http_surrogate_serialization():
    import mcp_server

    s = mcp_server._safe_json_dumps({"text": "bad\ud83dsurrogate"})
    encoded = s.encode("utf-8")
    assert b"surrogate" in encoded
    assert "\ud83d" not in s


# ── P0 #8: POST /handoff/agy-auto conversation_id & transcript_path guards ────

def test_agy_auto_path_traversal_guards(tmp_path):
    import cv_server_continuity as sc

    with pytest.raises(ValueError):
        sc._validate_agy_conversation_id("../../etc/passwd")
    with pytest.raises(ValueError):
        sc._validate_agy_conversation_id("a/b")
    assert sc._validate_agy_conversation_id("55639db1-ca0b-4051-9378-839817bef2e8")

    # Arbitrary non-.jsonl / outside-whitelist file must be rejected
    secret = tmp_path / "outside" / "secret.txt"
    secret.parent.mkdir(parents=True)
    secret.write_text("topsecret", encoding="utf-8")
    vault = tmp_path / "other_dir" / "vault"
    vault.mkdir(parents=True)
    with pytest.raises(ValueError):
        sc._validate_agy_transcript_path(str(secret), vault=vault)


# ── P0 #9: Semantic URL SSRF / file:// validation ─────────────────────────────

def test_semantic_url_ssrf_guard():
    import cv_semantic

    for bad in (
        "file:///etc/passwd",
        "http://169.254.169.254/latest/meta-data",
        "http://user:pass@127.0.0.1:11434",
        "ftp://127.0.0.1:21",
    ):
        with pytest.raises(ValueError):
            cv_semantic._validate_endpoint_url(bad)

    assert cv_semantic._validate_endpoint_url("http://127.0.0.1:11434/v1").startswith("http://")


# ── P0 #10 & #11: AGY plugin SSRF & CSRF guards ───────────────────────────────

def test_agy_plugin_vault_client_loopback_validation():
    import vault_client

    for bad in (
        "https://attacker.example/api",
        "http://127.0.0.1@attacker.example:8765",
        "file:///etc/passwd",
        "http://127.0.0.1:99999",
    ):
        assert vault_client._validate_loopback_url(bad) is None

    assert vault_client._validate_loopback_url("http://127.0.0.1:8765/") == "http://127.0.0.1:8765"
    assert vault_client._validate_loopback_url("http://localhost:8765") == "http://localhost:8765"


def test_agy_plugin_transcript_dedup_and_inf_and_data_uri(tmp_path):
    import config as agy_config
    import transcript

    # inf / 1e309 must not crash config clamping or transcript parsing
    cfg = agy_config.validate_config({"coldMinContextK": "inf", "hotMaxContextK": 1e309})
    assert isinstance(cfg["coldMinContextK"], int)

    txp = tmp_path / "transcript.jsonl"
    rows = [
        {
            "step_index": 0,
            "type": "USER_INPUT",
            "created_at": "inf",
            "content": "check screenshot",
            "media": [{"uri": "data:image/png;base64,AAAA"}],
        },
        {
            "step_index": 1,
            "type": "PLANNER_RESPONSE",
            "status": "RUNNING",
            "usage": {"prompt_tokens": 1000, "cached_tokens": 800, "completion_tokens": 10},
        },
        {
            "step_index": 1,
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "usage": {"prompt_tokens": 1000, "cached_tokens": 800, "completion_tokens": 50},
        },
    ]
    txp.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    parsed = transcript.parse_transcript(txp)
    # data: URI must not enter attachedPaths and must mark hasUnresolvedAttachment
    assert parsed["latestUserInput"]["attachedPaths"] == []
    assert parsed["latestUserInput"]["hasUnresolvedAttachment"] is True
    # step_index=1 deduplicated (count=1, not 2) and prompt_tokens not double-counted with cached_tokens
    assert parsed["plannerStepCount"] == 1
    assert parsed["contextTokens"] == 1000
    assert parsed["lastUserReplied"] is True


# ── P0 #12: deploy_media --rollback traversal guard ───────────────────────────

def test_deploy_media_rollback_rejects_traversal():
    import deploy_media

    for bad in ("..", ".", "../etc", "a/b"):
        with pytest.raises(ValueError):
            deploy_media.deploy_media(host="root@127.0.0.1", apply=False, rollback_id=bad)


# ── P0 #13: AML protocol negative chunk size & truncated body ─────────────────

def test_aml_protocol_negative_chunk_and_truncated_body():
    import aml_protocol

    class _FakeHandler:
        def __init__(self, headers, raw: bytes):
            self.headers = headers
            self.rfile = io.BytesIO(raw)

    h_neg = _FakeHandler({"Transfer-Encoding": "chunked"}, b"-1\r\nhello\r\n0\r\n\r\n")
    _, status, _ = aml_protocol.read_json_body(h_neg, max_bytes=1024)
    assert status == 400

    h_trunc = _FakeHandler({"Content-Length": "20"}, b"")
    _, status2, _ = aml_protocol.read_json_body(h_trunc, max_bytes=1024)
    assert status2 == 400


# ── P1: Tasks/Progress actor guard, Memory NULL supersession, Ledger _num ─────

def test_tasks_and_progress_actor_guard_normalized(tmp_path):
    import cv_continuity_db
    import cv_progress
    import cv_project_hub
    import cv_tasks

    vault = tmp_path / "v"
    vault.mkdir()
    proj = cv_project_hub.create_project(vault, "P1")
    pid = proj["project_id"]

    t = cv_tasks.create_task(vault, pid, title="T1", actor="user")
    with pytest.raises(cv_continuity_db.UserConfirmedProtectedError):
        cv_tasks.update_task(vault, t["task_id"], acceptance_status=" ACCEPTED ", actor="agent")
    with pytest.raises(cv_continuity_db.UserConfirmedProtectedError):
        cv_tasks.update_task(vault, t["task_id"], user_confirmed=1, actor="agent")
    with pytest.raises(cv_continuity_db.UserConfirmedProtectedError):
        cv_progress.add_progress_item(
            vault, pid, "requirement", "P", verification_status=" VERIFIED ", actor="agent"
        )
    with pytest.raises(cv_continuity_db.ContinuityError):
        cv_progress.add_progress_item(
            vault, pid, "requirement", "P", verification_status="bogus_state", actor="user"
        )


def test_ledger_num_float_and_windows_update_chcp(tmp_path):
    import cv_ledger
    import cv_ops

    assert cv_ledger._num("0.75") == pytest.approx(0.75)
    assert cv_ledger._num("42.5") == pytest.approx(42.5)
    assert cv_ledger._num("bad", 9.0) == 9.0

    cmd_path = cv_ops.write_windows_update_script(
        current_exe=tmp_path / "中文目录" / "ContextVault.exe",
        new_exe=tmp_path / "staged.exe",
        pid=12345,
        script_path=tmp_path / "apply.cmd",
    )
    txt = cmd_path.read_text(encoding="utf-8")
    assert "chcp 65001" in txt.lower()


def test_preview_site_suffix_range_and_traversal(tmp_path, monkeypatch):
    import http.client
    import threading
    from http.server import ThreadingHTTPServer
    import preview_site

    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "sample.bin").write_bytes(bytes(range(100)))
    sibling = tmp_path / "site_other"
    sibling.mkdir()
    (sibling / "secret.txt").write_text("SECRET", encoding="utf-8")

    monkeypatch.setattr(preview_site, "SITE_DIR", site_dir)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), preview_site.SitePreviewHandler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/sample.bin", headers={"Range": "bytes=-5"})
        r1 = conn.getresponse()
        body1 = r1.read()
        assert r1.status == 206
        assert body1 == bytes(range(95, 100))

        conn.request("GET", "/sample.bin", headers={"Range": "bytes=-"})
        r2 = conn.getresponse()
        r2.read()
        assert r2.status == 416

        conn.request("GET", "/../site_other/secret.txt")
        r3 = conn.getresponse()
        r3.read()
        assert r3.status in (403, 404)
        conn.close()
    finally:
        srv.shutdown()
        srv.server_close()
