"""Isolated tests for Context Vault Antigravity auto-handoff plugin and server endpoints.

All tests operate strictly in temporary directories (`tmp_path`); never touch real
`~/.gemini` or the user's real Vault.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT / "tools"
PLUGIN_DIR = ROOT / "plugins" / "context-vault-agy"
PLUGIN_SRC = PLUGIN_DIR / "src"

for _p in (str(TOOLS_DIR), str(PLUGIN_SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import cv  # noqa: E402
import cv_memory  # noqa: E402
import cv_ops  # noqa: E402
import cv_project_hub as PH  # noqa: E402
import cv_server  # noqa: E402
import cv_tasks as TSK  # noqa: E402

import account  # noqa: E402
import config as agy_config  # noqa: E402
import hook_post  # noqa: E402
import hook_pre  # noqa: E402
import hook_stop  # noqa: E402
import ls_client  # noqa: E402
import policy  # noqa: E402
import sidecar_server  # noqa: E402
import sidecar_ui  # noqa: E402
import state as agy_state  # noqa: E402
import transcript as agy_tx  # noqa: E402
import vault_client  # noqa: E402


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return path


def _http_json(url: str, *, method: str = "GET", body: dict | None = None, headers: dict | None = None, timeout: float = 20.0) -> tuple[int, dict]:
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"raw": raw}


def _make_mock_ls(meta: dict[str, Any] | None = None, *, include_steps_in_get: bool = False):
    """Spin up a mock Antigravity Connect-RPC server matching real Antigravity 2.0 protocol."""
    state: dict[str, Any] = {
        "meta": dict(meta or {
            "metadata": {"projectId": "proj-123", "environmentId": "env-456"},
            "model": "gemini-pro",
            "annotations": {
                "title": "登录态修复",
                "pinned": True,
                "starred": True,
                "conversationGroupId": "grp-789",
            },
            "state": {"summary": "备用摘要标题"},
        }),
        "new_conv_steps": 0,
        "created_calls": [],
        "update_calls": [],
        "archived_calls": [],
        "csrf_headers": [],
        "auth_email": "dev@example.com",
    }

    class MockLSHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            state["csrf_headers"].append(self.headers.get("x-antigravity-csrf-token") or "")
            length = int(self.headers.get("Content-Length", 0) or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}") if length else {}
            resp: dict[str, Any] = {}
            if self.path.endswith("/GetConversation"):
                cid = body.get("conversationId", "")
                if cid == "new-conv-001":
                    if include_steps_in_get:
                        resp = {"conversation": {"id": cid, "plannerStepCount": state["new_conv_steps"]}}
                    else:
                        # Real Antigravity GetConversation does NOT return steps / plannerStepCount
                        resp = {"conversation": {"id": cid, "metadata": {"projectId": "proj-123"}}}
                else:
                    resp = {"conversation": {"id": cid, **state["meta"]}}
            elif self.path.endswith("/CreateConversation"):
                state["created_calls"].append(body)
                resp = {"conversationId": "new-conv-001"}
            elif self.path.endswith("/UpdateConversation"):
                state["update_calls"].append(body)
                if (body.get("annotations") or {}).get("archived") is True:
                    state["archived_calls"].append(body.get("conversationId"))
                resp = {"ok": True}
            elif self.path.endswith("/GetAuthStatus"):
                resp = {"email": state["auth_email"]}
            raw = json.dumps(resp, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), MockLSHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    addr = f"http://127.0.0.1:{srv.server_address[1]}"
    return srv, addr, state


# ------------------------------------------------------------------ 1. Transcript parsing

def test_transcript_parsing_tokens_reset_checkpoint_and_media(tmp_path: Path):
    tx_file = _write_jsonl(tmp_path / "transcript.jsonl", [
        {
            "step_index": 0,
            "type": "USER_INPUT",
            "content": "看看这张截图",
            "media": [{"path": r"C:\tmp\.user_uploaded\shot.png"}],
            "created_at": "2026-12-29T10:00:00Z",
        },
        {
            "step_index": 1,
            "type": "PLANNER_RESPONSE",
            "input_tokens": 20000,
            "cache_read_tokens": 80000,
            "output_tokens": 500,
            "model": "gemini-test",
            "tool_calls": [{"name": "read_file", "arguments": {"Path": "e:/context-vault/tools/cv.py"}}],
            "created_at": "2026-12-29T10:01:00Z",
        },
        {
            "step_index": 2,
            "type": "PLANNER_RESPONSE",
            "input_tokens": 115000,
            "cache_read_tokens": 5000,
            "output_tokens": 600,
            "model": "gemini-test",
            "status": "DONE",
            "created_at": "2026-12-29T10:02:00Z",
        },
    ])
    tx = agy_tx.parse_transcript(tx_file)
    assert tx["plannerStepCount"] == 2
    assert tx["contextTokens"] == 120000  # 115000 + 5000
    assert tx["latestCacheHitRate"] == pytest.approx(5000 / 120000, rel=1e-3)
    assert tx["cacheHitRate"] == pytest.approx(85000 / 220000, rel=1e-3)
    assert tx["latestCacheReset"] is True
    assert tx["hasFreshCheckpoint"] is False
    assert tx["latestUserInput"]["attachedPaths"] == [r"C:\tmp\.user_uploaded\shot.png"]
    assert tx["latestUserInput"]["hasUnresolvedAttachment"] is False
    assert "e:/context-vault/tools/cv.py" in tx["recentFiles"]
    assert tx["lastModel"] == "gemini-test"

    # Append CHECKPOINT -> hasFreshCheckpoint == True
    with tx_file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"step_index": 3, "type": "CHECKPOINT", "created_at": "2026-12-29T10:03:00Z"}) + "\n")
    tx2 = agy_tx.parse_transcript(tx_file)
    assert tx2["hasFreshCheckpoint"] is True


def test_transcript_unresolved_attachment(tmp_path: Path):
    tx_file = _write_jsonl(tmp_path / "unresolved.jsonl", [
        {"step_index": 0, "type": "USER_INPUT", "content": "看图", "media": [{"mimeType": "image/png"}]},
        {"step_index": 1, "type": "PLANNER_RESPONSE", "input_tokens": 120000, "cache_read_tokens": 0, "created_at": "2026-12-29T08:00:00Z"},
    ])
    tx = agy_tx.parse_transcript(tx_file)
    assert tx["latestUserInput"]["hasUnresolvedAttachment"] is True


# ------------------------------------------------------------------ 2. Policy guardrails

def _base_tx(context_tokens: int, last_ms: int, **overrides) -> dict[str, Any]:
    d = agy_tx.empty_transcript_summary()
    d.update({
        "exists": True,
        "plannerStepCount": 3,
        "contextTokens": context_tokens,
        "latestCacheHitRate": 0.88,
        "cacheHitRate": 0.85,
        "lastModel": "gemini-test",
        "lastAssistantTimestampMs": last_ms,
        "lastUserInput": "继续修登录态",
    })
    d.update(overrides)
    return d


def test_policy_cold_hot_healthy_and_cooldown():
    now_ms = int(time.time() * 1000)
    cfg = agy_config.validate_config({})
    st = agy_state.empty_state()

    # Healthy: 100K even if idle 90m (below 120K default)
    d = policy.evaluate_pre_invocation(
        {"conversationId": "c1", "invocationNum": 0}, cfg, st,
        _base_tx(100_000, now_ms - 90 * 60_000), now_ms=now_ms,
    )
    assert d["action"] == "pass" and d["reason"] == "healthy"

    # Healthy: 150K idle 10m
    d = policy.evaluate_pre_invocation(
        {"conversationId": "c1", "invocationNum": 0}, cfg, st,
        _base_tx(150_000, now_ms - 10 * 60_000), now_ms=now_ms,
    )
    assert d["action"] == "pass"

    # Still warm at 50m under 60m empirical default
    d = policy.evaluate_pre_invocation(
        {"conversationId": "c1", "invocationNum": 0}, cfg, st,
        _base_tx(145_000, now_ms - 50 * 60_000), now_ms=now_ms,
    )
    assert d["action"] == "pass" and d["reason"] == "healthy"

    # Cold cache: 145K idle 65m -> auto_handoff
    d = policy.evaluate_pre_invocation(
        {"conversationId": "c1", "invocationNum": 0}, cfg, st,
        _base_tx(145_000, now_ms - 65 * 60_000), now_ms=now_ms,
    )
    assert d["action"] == "auto_handoff" and d["triggerType"] == "cold"

    # Real cache reset at 140K (below 260K hot limit) -> PostInvocation emits confirm card
    tx_reset = _base_tx(140_000, now_ms - 5 * 60_000, latestCacheHitRate=0.05, latestCacheReset=True)
    d_reset = policy.evaluate_post_hot_reminder(
        {"conversationId": "c-reset"}, cfg, st, tx_reset, now_ms=now_ms,
    )
    assert d_reset["action"] == "hot_confirm_card" and d_reset["reason"] == "cache_reset_confirmed"

    # Hot limit: 280K idle 2m -> PreInvocation emits non-blocking hot_confirm_card (NEVER auto_handoff/terminate)
    tx_hot = _base_tx(280_000, now_ms - 2 * 60_000)
    d_pre = policy.evaluate_pre_invocation(
        {"conversationId": "c2", "invocationNum": 0}, cfg, st, tx_hot, now_ms=now_ms,
    )
    assert d_pre["action"] == "hot_confirm_card" and d_pre["bucket"] == 0

    d_post = policy.evaluate_post_hot_reminder(
        {"conversationId": "c2"}, cfg, st, tx_hot, now_ms=now_ms,
    )
    assert d_post["action"] == "hot_confirm_card" and d_post["bucket"] == 0

    # Same bucket cooldown dedup shared by PreInvocation and PostInvocation
    st["hotRemindedBuckets"]["c2"] = {"lastBucket": 0, "lastRemindedMs": now_ms - 5 * 60_000, "lastContextTokens": 280_000}
    d_pre_dedup = policy.evaluate_pre_invocation(
        {"conversationId": "c2", "invocationNum": 0}, cfg, st, _base_tx(295_000, now_ms - 1 * 60_000), now_ms=now_ms,
    )
    assert d_pre_dedup["action"] == "pass" and d_pre_dedup["reason"] == "hot_limit_cooldown"
    d_dedup = policy.evaluate_post_hot_reminder(
        {"conversationId": "c2"}, cfg, st, _base_tx(295_000, now_ms - 1 * 60_000), now_ms=now_ms,
    )
    assert d_dedup["action"] == "skip" and d_dedup["reason"] == "cooldown_same_bucket"

    # Next bucket (+40K -> 305K -> bucket 1) triggers again
    d_next = policy.evaluate_post_hot_reminder(
        {"conversationId": "c2"}, cfg, st, _base_tx(305_000, now_ms - 1 * 60_000), now_ms=now_ms,
    )
    assert d_next["action"] == "hot_confirm_card" and d_next["bucket"] == 1


def test_policy_all_exemptions():
    now_ms = int(time.time() * 1000)
    cfg = agy_config.validate_config({})
    cold_tx = _base_tx(180_000, now_ms - 100 * 60_000)

    # Disabled
    assert policy.evaluate_pre_invocation({"conversationId": "c1"}, {**cfg, "enabled": False}, agy_state.empty_state(), cold_tx, now_ms=now_ms)["reason"] == "disabled"
    # Subagent
    assert policy.evaluate_pre_invocation({"conversationId": "sub", "rootConversationId": "root"}, cfg, agy_state.empty_state(), cold_tx, now_ms=now_ms)["reason"] == "subagent"
    # Mid-turn
    assert policy.evaluate_pre_invocation({"conversationId": "c1", "invocationNum": 2}, cfg, agy_state.empty_state(), cold_tx, now_ms=now_ms)["reason"] == "mid_turn"
    # Slash command
    assert policy.evaluate_pre_invocation({"conversationId": "c1", "lastUserInput": "/compact"}, cfg, agy_state.empty_state(), cold_tx, now_ms=now_ms)["reason"] == "slash_command"
    # Handoff target first turn
    st_tgt = agy_state.empty_state()
    st_tgt["handoffTargets"]["new1"] = {"fromConvId": "old1"}
    assert policy.evaluate_pre_invocation({"conversationId": "new1"}, cfg, st_tgt, _base_tx(180_000, now_ms - 100 * 60_000, plannerStepCount=0), now_ms=now_ms)["reason"] == "handoff_target_first_turn"
    # Fresh checkpoint
    assert policy.evaluate_pre_invocation({"conversationId": "c1"}, cfg, agy_state.empty_state(), _base_tx(180_000, now_ms - 100 * 60_000, hasFreshCheckpoint=True), now_ms=now_ms)["reason"] == "fresh_checkpoint"
    # Unresolved attachment
    tx_bad_att = _base_tx(180_000, now_ms - 100 * 60_000, latestUserInput={"text": "img", "media": [{}], "attachedPaths": [], "hasUnresolvedAttachment": True})
    assert policy.evaluate_pre_invocation({"conversationId": "c1"}, cfg, agy_state.empty_state(), tx_bad_att, now_ms=now_ms)["reason"] == "unresolved_attachment"
    # PostInvocation skipped when tool calls or running steps exist
    hot_tc = _base_tx(280_000, now_ms - 60_000, latestPlannerHasToolCalls=True)
    assert policy.evaluate_post_hot_reminder({"conversationId": "c1"}, cfg, agy_state.empty_state(), hot_tc, now_ms=now_ms)["reason"] == "planner_has_tool_calls"
    hot_run = _base_tx(280_000, now_ms - 60_000, hasRunningSteps=True)
    assert policy.evaluate_post_hot_reminder({"conversationId": "c1"}, cfg, agy_state.empty_state(), hot_run, now_ms=now_ms)["reason"] == "has_running_steps"


def test_config_forbids_delete(tmp_path: Path):
    assert agy_config.DEFAULT_CONFIG["oldSessionAction"] == "keep"
    assert agy_config.load_config(tmp_path)["oldSessionAction"] == "keep"
    with pytest.raises(ValueError):
        agy_config.save_config({"oldSessionAction": "delete"}, tmp_path)
    cfg = agy_config.validate_config({"oldSessionAction": "delete"})
    assert cfg["oldSessionAction"] == "keep"


# ------------------------------------------------------------------ 3. Hook protocol & Fail-Open

def test_hooks_fail_open_on_malformed_stdin_and_unreachable_bridge(tmp_path: Path):
    env = {**os.environ, "PLUGIN_DATA": str(tmp_path)}
    for script in ("hook_pre.py", "hook_post.py", "hook_stop.py"):
        proc = subprocess.run(
            [sys.executable, str(PLUGIN_SRC / script)],
            input="{not valid json",
            text=True,
            capture_output=True,
            env=env,
            timeout=10,
        )
        assert proc.returncode == 0
        assert json.loads(proc.stdout.strip()) == {}
    assert (tmp_path / "hook.log").is_file()

    # PreInvocation with cold transcript but unreachable bridge -> {}
    old_ts = "2020-01-01T00:00:00Z"
    tx = _write_jsonl(tmp_path / "cold.jsonl", [
        {"step_index": 0, "type": "USER_INPUT", "content": "hi"},
        {"step_index": 1, "type": "PLANNER_RESPONSE", "input_tokens": 150000, "cache_read_tokens": 0, "created_at": old_ts},
    ])
    (tmp_path / "bridge.json").write_text(json.dumps({"url": "http://127.0.0.1:1", "bridgeToken": "tok"}), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(PLUGIN_SRC / "hook_pre.py")],
        input=json.dumps({"conversationId": "c1", "transcriptPath": str(tx)}),
        text=True,
        capture_output=True,
        env=env,
        timeout=10,
    )
    assert proc.returncode == 0
    assert json.loads(proc.stdout.strip()) == {}


def test_hook_windows_gbk_locale_emits_valid_utf8_ascii_json(tmp_path: Path):
    """Regression: Antigravity spawns hooks without PYTHONUTF8=1 on Windows (CP936/GBK).
    Hook stdout MUST remain pure UTF-8/ASCII JSON so Go protojson honors terminationBehavior and injectSteps.
    """
    import datetime as dt
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    hot_tx = _write_jsonl(tmp_path / "gbk_hot.jsonl", [
        {"step_index": 0, "type": "USER_INPUT", "content": "去优化吧"},
        {"step_index": 1, "type": "PLANNER_RESPONSE", "input_tokens": 20000, "cache_read_tokens": 265000,
         "status": "DONE", "created_at": now_iso},
    ])
    env = {**os.environ, "PLUGIN_DATA": str(tmp_path), "PYTHONUTF8": "0", "PYTHONIOENCODING": "gbk"}
    payload = json.dumps(
        {"conversationId": "gbk-conv-1", "invocationNum": 0, "lastUserInput": "去优化吧 · 测试中文", "transcriptPath": str(hot_tx)},
        ensure_ascii=False,
    ).encode("utf-8")
    proc = subprocess.run(
        [sys.executable, str(PLUGIN_SRC / "hook_pre.py")],
        input=payload,
        capture_output=True,
        env=env,
        timeout=10,
    )
    assert proc.returncode == 0
    # Raw stdout bytes MUST decode strictly as ASCII/UTF-8 (never raw GBK bytes)
    raw_text = proc.stdout.decode("ascii")
    parsed = json.loads(raw_text)
    assert "injectSteps" in parsed
    md = parsed["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
    assert "Context Vault · 上下文已达热上限" in md
    assert "带着进度开新对话" in md


def test_hook_post_and_stop_protojson_compliance(tmp_path: Path):
    # PostInvocation emits only `injectSteps`
    hot_tx = _write_jsonl(tmp_path / "hot.jsonl", [
        {"step_index": 0, "type": "USER_INPUT", "content": "继续"},
        {"step_index": 1, "type": "PLANNER_RESPONSE", "input_tokens": 20000, "cache_read_tokens": 260000, "status": "DONE",
         "created_at": "2026-12-29T12:00:00Z"},
    ])
    import datetime as dt
    cur_ms = int(dt.datetime.fromisoformat("2026-12-29T12:02:00+00:00").timestamp() * 1000)
    out_post = hook_post.handle_post_invocation(
        {"conversationId": "hot-1", "transcriptPath": str(hot_tx)},
        data_dir=tmp_path,
        cur_ms=cur_ms,
    )
    assert set(out_post.keys()) == {"injectSteps"}
    md = out_post["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
    assert "未自动打断" in md
    assert "确认交接" in md

    # Stop always returns {} and updates account×model clock
    out_stop = hook_stop.handle_stop(
        {"conversationId": "hot-1", "transcriptPath": str(hot_tx), "model": "gemini-test"},
        data_dir=tmp_path,
    )
    assert out_stop == {}
    st = agy_state.load_state(tmp_path)
    assert "default|gemini-test" in st["accountClocks"]


# ------------------------------------------------------------------ 4. End-to-end Sidecar + Real Vault + Mock LS

def test_sidecar_vault_e2e_cold_archive_gate_manual_and_offline(tmp_path: Path, monkeypatch):
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    data_dir = tmp_path / "plugin-data"
    data_dir.mkdir()
    ws_dir = tmp_path / "my-proj"
    ws_dir.mkdir()
    fake_agy_data = tmp_path / "agy-data"
    fake_agy_data.mkdir()
    monkeypatch.setenv("ANTIGRAVITY_DATA_DIR", str(fake_agy_data))

    # Seed a real Vault project with task, blocker, and memory
    proj = PH.create_project(vault_dir, "MyProj", description="核心项目", paths=[str(ws_dir)])
    TSK.create_task(vault_dir, proj["project_id"], "修复登录态", status="in_progress")
    TSK.create_task(vault_dir, proj["project_id"], "等待测试账号", status="blocked", blocked_reason="测试账号未发放")
    conn = cv.db(vault_dir)
    conn.executescript(cv.SCHEMA)
    conn.commit()
    conn.close()

    # Start real temporary Vault HTTP server
    vault_srv, vault_idx = cv_server.build_vault_server(vault_dir, 0, token="secret-vault-tok", strict_port=True)
    vault_url = f"http://127.0.0.1:{vault_srv.server_address[1]}"
    vault_thread = threading.Thread(target=vault_srv.serve_forever, daemon=True)
    vault_thread.start()

    # Start Mock Antigravity LS (GetConversation does NOT return steps!)
    ls_srv, ls_addr, ls_state = _make_mock_ls(include_steps_in_get=False)

    # Start real Sidecar bridge server
    sc_srv, sc_ctx = sidecar_server.build_sidecar_server(
        data_dir=data_dir,
        ui_token="ui-tok-xyz",
        bridge_token="bridge-tok-abc",
        ls_client=ls_client.LSClient(ls_addr, "csrf-1"),
        vault_client=vault_client.VaultClient(vault_url, "secret-vault-tok"),
    )
    sc_url = f"http://127.0.0.1:{sc_srv.server_address[1]}"
    sc_thread = threading.Thread(target=sc_srv.serve_forever, daemon=True)
    sc_thread.start()

    try:
        # Enable auto-archive explicitly to verify the delayed safe archive gate (default is keep)
        assert agy_config.load_config(data_dir)["oldSessionAction"] == "keep"
        agy_config.save_config({"oldSessionAction": "archive"}, data_dir)

        # 4a. Check UI does NOT leak CV_SERVE_TOKEN or ui_token, has no iframe, and supports host config/theme
        with urllib.request.urlopen(f"{sc_url}/", timeout=5) as r:
            html_body = r.read().decode("utf-8")
        assert "secret-vault-tok" not in html_body
        assert "ui-tok-xyz" not in html_body
        assert "<iframe" not in html_body.lower()
        assert "__ANTIGRAVITY_SIDECAR_CONFIG__" in html_body
        assert "__ANTIGRAVITY_SIDECAR_SEARCH__" in html_body
        assert "conversationId" in html_body
        assert "theme-change" in html_body

        # 4b. Check pane-state aggregation via Sidecar (supports camelCase conversationId)
        code, ps = _http_json(
            f"{sc_url}/api/state?cwd={urllib.parse.quote(str(ws_dir))}&conversationId=old-1",
            headers={"X-Sidecar-Token": "ui-tok-xyz"},
        )
        assert code == 200 and ps["vaultOnline"] is True
        assert ps["vault"]["project"]["name"] == "MyProj"
        assert ps["vault"]["project"]["open_tasks_count"] == 1
        assert ps["vault"]["project"]["blockers_count"] == 1

        # 4c. Cold-cache auto handoff via PreInvocation hook
        tx_cold = _write_jsonl(tmp_path / "cold_e2e.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "继续修一下登录态问题"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "input_tokens": 150000, "cache_read_tokens": 0,
             "model": "gemini-pro", "created_at": "2020-01-01T00:00:00Z"},
        ])
        out_pre = hook_pre.handle_pre_invocation(
            {"conversationId": "old-1", "workspacePaths": [str(ws_dir)], "transcriptPath": str(tx_cold)},
            data_dir=data_dir,
        )
        assert set(out_pre.keys()) == {"injectSteps", "terminationBehavior"}
        assert out_pre["terminationBehavior"] == "terminate"
        card = out_pre["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
        assert "MyProj" in card and "conversation://new-conv-001" in card

        # Verify sessionMeta recorded
        st_after_pre = agy_state.load_state(data_dir)
        assert st_after_pre["sessionMeta"]["old-1"]["workspacePaths"] == [str(ws_dir)]
        assert st_after_pre["sessionMeta"]["old-1"]["transcriptPath"] == str(tx_cold)

        # Verify LSClient sent real Antigravity 2.0 CSRF header & CreateConversation schema
        assert all(h == "csrf-1" for h in ls_state["csrf_headers"])
        assert len(ls_state["created_calls"]) == 1
        cc = ls_state["created_calls"][0]
        assert cc["projectId"] == "proj-123"
        assert cc["environmentId"] == "env-456"
        assert cc["model"] == "gemini-pro"
        assert cc["tags"] == ["context-vault-handoff"]
        assert cc["title"].endswith("(待发首句续接)")
        # Default hook_inject mode omits prompt on CreateConversation to preserve Turn-2 KV cache
        assert "prompt" not in cc
        assert "保缓存自动注入模式" in card
        for forbidden in ("initialMessage", "workspacePaths", "pinned", "starred", "conversationGroupId"):
            assert forbidden not in cc

        # /api/state on new-conv-001 before Turn 1 reports pendingHandoff ready banner metadata
        code_ps_new, ps_new = _http_json(
            f"{sc_url}/api/state?cwd={urllib.parse.quote(str(ws_dir))}&conversationId=new-conv-001",
            headers={"X-Sidecar-Token": "ui-tok-xyz"},
        )
        assert code_ps_new == 200
        assert ps_new["pendingHandoff"]["ready"] is True
        assert ps_new["pendingHandoff"]["projectName"] == "MyProj"
        assert "登录态" in ps_new["pendingHandoff"]["pendingUserInputPreview"]

        # Simulate user opening new-conv-001 in Desktop UI and sending Turn 1 ("继续")
        out_new_t1 = hook_pre.handle_pre_invocation(
            {
                "conversationId": "new-conv-001",
                "workspacePaths": [str(ws_dir)],
                "invocationNum": 0,
                "lastUserInput": "继续",
            },
            data_dir=data_dir,
        )
        assert set(out_new_t1.keys()) == {"injectSteps"}
        inj_msg = out_new_t1["injectSteps"][0]["systemMessage"]
        assert "修复登录态" in inj_msg["systemMessage"]
        assert "继续修一下登录态问题" in inj_msg["systemMessage"]
        assert "当前输入仅为续接触发词" in inj_msg["systemMessage"]
        assert "首轮已自动注入续接上下文" in inj_msg["metadata"]["user_markdown"]
        assert "已同步恢复旧对话原请求" in inj_msg["metadata"]["user_markdown"]

        # Title is automatically renamed back to "(续接)" after Turn 1 injection, and banner clears
        rename_calls = [
            u for u in ls_state["update_calls"]
            if u.get("conversationId") == "new-conv-001" and "title" in (u.get("annotations") or {})
        ]
        assert len(rename_calls) == 1
        assert rename_calls[0]["annotations"]["title"].endswith("(续接)")
        assert "(待发首句续接)" not in rename_calls[0]["annotations"]["title"]

        code_ps_after, ps_after = _http_json(
            f"{sc_url}/api/state?cwd={urllib.parse.quote(str(ws_dir))}&conversationId=new-conv-001",
            headers={"X-Sidecar-Token": "ui-tok-xyz"},
        )
        assert code_ps_after == 200 and ps_after["pendingHandoff"] is None

        # Atomic single consumption: subsequent invocation must NOT inject again
        out_new_again = hook_pre.handle_pre_invocation(
            {
                "conversationId": "new-conv-001",
                "workspacePaths": [str(ws_dir)],
                "invocationNum": 0,
                "lastUserInput": "继续",
            },
            data_dir=data_dir,
        )
        assert out_new_again == {}

        # Verify pinned/starred/conversationGroupId inherited via UpdateConversation
        inherit_calls = [
            u for u in ls_state["update_calls"]
            if u.get("conversationId") == "new-conv-001" and "pinned" in (u.get("annotations") or {})
        ]
        assert len(inherit_calls) == 1
        assert inherit_calls[0]["annotations"] == {
            "pinned": True,
            "starred": True,
            "conversationGroupId": "grp-789",
        }

        # 4d. Archive safety gate: no transcript.jsonl yet & GetConversation has no steps -> must NOT archive!
        code, arch1 = _http_json(
            f"{sc_url}/_internal/archive",
            method="POST", body={}, headers={"X-Bridge-Token": "bridge-tok-abc"},
        )
        assert code == 200 and arch1["archived"] == []
        assert ls_state["archived_calls"] == []

        # Create new conversation's local transcript.jsonl with a PLANNER_RESPONSE -> now ArchiveConversation fires!
        new_tx = fake_agy_data / "brain" / "new-conv-001" / ".system_generated" / "logs" / "transcript.jsonl"
        _write_jsonl(new_tx, [
            {"step_index": 0, "type": "USER_INPUT", "content": "handoff"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "已收到交接", "input_tokens": 5000, "cache_read_tokens": 0},
        ])
        code, arch2 = _http_json(
            f"{sc_url}/_internal/archive",
            method="POST", body={}, headers={"X-Bridge-Token": "bridge-tok-abc"},
        )
        assert code == 200 and arch2["archived"] == ["old-1"]
        assert ls_state["archived_calls"] == ["old-1"]

        # 4e. Manual confirm handoff via /api/handoff (hot_confirmed) relying on sessionMeta lookup for old-1
        code, man = _http_json(
            f"{sc_url}/api/handoff",
            method="POST",
            body={"conversationId": "hot-2", "workspacePaths": [str(ws_dir)], "transcriptPath": str(tx_cold), "triggerType": "hot_confirmed"},
            headers={"X-Sidecar-Token": "ui-tok-xyz"},
        )
        assert code == 200 and man["ok"] is True and man["mode"] == "project_handoff" and man["ingested"] is True

        # Verify /api/state resolves workspacePaths & transcriptPath via sessionMeta when omitted
        code, ps_meta = _http_json(
            f"{sc_url}/api/state?conversationId=hot-2",
            headers={"X-Sidecar-Token": "ui-tok-xyz"},
        )
        assert code == 200 and ps_meta["transcript"]["contextTokens"] == 150000
        assert ps_meta["vault"]["project"]["name"] == "MyProj"

        # 4f. Gate check: if pendingArchive has ingested=False, never archive even if new transcript has replies
        def _inject_un_ingested(st):
            st["pendingArchive"]["unsafe-old"] = {"newConvId": "new-conv-001", "ingested": False, "createdAtMs": 1}
        agy_state.update_state(_inject_un_ingested, data_dir)
        ls_state["archived_calls"].clear()
        code, arch3 = _http_json(
            f"{sc_url}/_internal/archive",
            method="POST", body={}, headers={"X-Bridge-Token": "bridge-tok-abc"},
        )
        assert code == 200 and "unsafe-old" not in arch3["archived"]
        assert "unsafe-old" not in ls_state["archived_calls"]
        assert "hot-2" in arch3["archived"]

        # 4g. Vault offline fallback + .user_uploaded attachment rescue + keep downgrade
        vault_srv.shutdown()
        vault_srv.server_close()
        vault_idx._close()

        upload_dir = tmp_path / ".user_uploaded"
        upload_dir.mkdir()
        shot = upload_dir / "diag.png"
        shot.write_bytes(b"PNGDATA")
        tx_att = _write_jsonl(tmp_path / "offline.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "参考截图", "media": [{"path": str(shot)}]},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "input_tokens": 130000, "cache_read_tokens": 0,
             "model": "gemini-pro", "created_at": "2020-01-01T00:00:00Z"},
        ])
        code, off_res = _http_json(
            f"{sc_url}/api/handoff",
            method="POST",
            body={"conversationId": "off-1", "workspacePaths": [str(tmp_path / "unmanaged")], "transcriptPath": str(tx_att)},
            headers={"X-Sidecar-Token": "ui-tok-xyz"},
        )
        assert code == 200 and off_res["ok"] is True
        assert off_res["mode"] == "offline_fallback"
        assert off_res["ingested"] is False
        assert off_res["oldSessionAction"] == "keep"
        assert (data_dir / "assets" / "off-1" / "diag.png").is_file()
        assert "off-1" not in agy_state.load_state(data_dir)["pendingArchive"]
    finally:
        sc_srv.shutdown()
        sc_srv.server_close()
        ls_srv.shutdown()
        ls_srv.server_close()
        try:
            vault_srv.shutdown()
            vault_srv.server_close()
        except Exception:
            pass


def test_vault_handoff_agy_auto_unmatched_session_fallback(tmp_path: Path):
    vault_dir = tmp_path / "vault2"
    vault_dir.mkdir()
    srv, idx = cv_server.build_vault_server(vault_dir, 0, strict_port=True)
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        tx = _write_jsonl(tmp_path / "unmatched.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "帮我重构脚本"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "已完成第一步", "input_tokens": 50000, "cache_read_tokens": 60000},
        ])
        code, res = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "unm-1",
                "workspace_paths": [str(tmp_path / "brand-new-dir")],
                "transcript_path": str(tx),
                "trigger_type": "cold",
                "context_tokens": 110000,
                "idle_minutes": 48.0,
                "current_user_input": "继续第二步",
                "attached_files": [],
                "budget_tokens": 4000,
                "sync_before_handoff": True,
            },
        )
        assert code == 200 and res["ok"] is True
        assert res["mode"] == "session_fallback"
        assert res["ingested"] is True
        assert "继续第二步" in res["continuation_prompt"]

        # pane-state returns project=null cleanly
        code, ps = _http_json(f"{url}/agy/pane-state?cwd={urllib.parse.quote(str(tmp_path / 'brand-new-dir'))}")
        assert code == 200 and ps["project"] is None and ps["vault_url"].startswith("http://127.0.0.1:")
    finally:
        srv.shutdown()
        srv.server_close()
        idx._close()


def test_generic_downloads_dir_does_not_auto_match_project(tmp_path: Path):
    """Downloads/Desktop 等通用目录不得作为 auto_cwd 虚拟项目串注其他会话的记忆。"""
    vault_dir = tmp_path / "vault_generic"
    vault_dir.mkdir()
    srv, idx = cv_server.build_vault_server(vault_dir, 0, strict_port=True)
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        dl_dir = r"C:\Users\demo_user\Downloads"
        # Seed a historical snapshot + active memory under Downloads
        import cv_memory
        conn = cv.db(vault_dir)
        conn.executescript(cv.SCHEMA)
        cv_memory.ensure_memory_schema(conn)
        conn.execute(
            "INSERT INTO snapshots (id, created_at, agent, source_format, session_ref, cwd, path, completeness) "
            "VALUES ('cv_dl_001', '2026-12-29T10:00:00+08:00', 'antigravity', 'antigravity-db', 'sess-dl-old', ?, 'dl.json', 'full')",
            (dl_dir,),
        )
        conn.execute(
            "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status) "
            "VALUES ('2026-12-29T10:05:00+08:00', 'cv_dl_001', 'constraint', '禁止裸机直连跑任务', 'Downloads', 'active')",
        )
        conn.commit()
        conn.close()

        tx = _write_jsonl(tmp_path / "quota_chat.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "排查 API 额度消耗过快"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "开始排查日志", "input_tokens": 180000, "cache_read_tokens": 0},
        ])
        code, res = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-quota-new",
                "workspace_paths": [dl_dir],
                "transcript_path": str(tx),
                "trigger_type": "cold",
                "context_tokens": 180000,
                "idle_minutes": 120.0,
                "current_user_input": "继续看",
                "sync_before_handoff": True,
            },
        )
        assert code == 200 and res["ok"] is True
        assert res["mode"] == "session_fallback"
        assert res["project_id"] is None and res["project_name"] is None
        assert res["project_is_auto"] is False
        assert "禁止裸机直连跑任务" not in res["continuation_prompt"]

        code, ps = _http_json(f"{url}/agy/pane-state?cwd={urllib.parse.quote(dl_dir)}")
        assert code == 200 and ps["project"] is None

        # Non-generic unmanaged repo directory also stays in session_fallback until explicitly registered
        repo_dir = r"E:\my-unmanaged-repo"
        conn = cv.db(vault_dir)
        conn.execute(
            "INSERT INTO snapshots (id, created_at, agent, source_format, session_ref, cwd, path, completeness) "
            "VALUES ('cv_repo_001', '2026-12-29T11:00:00+08:00', 'antigravity', 'antigravity-db', 'sess-repo-old', ?, 'repo.json', 'full')",
            (repo_dir,),
        )
        conn.execute(
            "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status) "
            "VALUES ('2026-12-29T11:05:00+08:00', 'cv_repo_001', 'constraint', '必须保留向后兼容', 'my-unmanaged-repo', 'active')",
        )
        conn.commit()
        conn.close()

        code, res_repo = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-repo-new",
                "workspace_paths": [repo_dir],
                "transcript_path": str(tx),
                "trigger_type": "cold",
                "context_tokens": 180000,
                "idle_minutes": 120.0,
                "sync_before_handoff": False,
            },
        )
        assert code == 200 and res_repo["ok"] is True
        assert res_repo["mode"] == "session_fallback"
        assert res_repo["project_id"] is None and res_repo["project_name"] is None
        assert res_repo["project_is_auto"] is False
        assert "必须保留向后兼容" not in res_repo["continuation_prompt"]

        code, ps_repo = _http_json(f"{url}/agy/pane-state?cwd={urllib.parse.quote(repo_dir)}")
        assert code == 200 and ps_repo["project"] is None

        # Hook card still cleanly formats legacy auto-match payloads if received
        card_auto = hook_pre._build_handoff_card(
            {
                "newConversationId": "nc-1",
                "newTitle": "续接",
                "mode": "project_handoff",
                "projectName": "my-unmanaged-repo",
                "projectIsAuto": True,
                "summaryStats": {"memories": 1, "open_tasks": 0, "blockers": 0},
                "ingested": True,
                "oldSessionAction": "archive",
            },
            idle_min=120.0,
            context_tokens=180000,
        )
        assert "按目录匹配：**my-unmanaged-repo**（未建档" in card_auto
        assert "已命中项目" not in card_auto
    finally:
        srv.shutdown()
        srv.server_close()
        idx._close()


def test_project_handoff_prioritizes_current_session_budget_and_dedup(tmp_path: Path):
    """project_handoff 命中真实项目且有 transcript 时：当前会话主槽前置、排除未验证汇报、去重 current_user_input、小预算安全。"""
    import cv_core
    import cv_progress as PRG

    vault_dir = tmp_path / "vault_prio"
    vault_dir.mkdir()
    ws_dir = tmp_path / "real-proj"
    ws_dir.mkdir()

    proj = PH.create_project(vault_dir, "RealProj", description="核心服务项目目标", paths=[str(ws_dir)])
    TSK.create_task(vault_dir, proj["project_id"], "完成鉴权中间件重构", status="in_progress")
    PRG.add_progress_item(vault_dir, proj["project_id"], "decision", "使用 HS256 过渡到 RS256", origin="user", actor="user", review_status="confirmed")
    PRG.add_progress_item(vault_dir, proj["project_id"], "execution_report", "UNVERIFIED_BLOAT_MARKER 未验证的长篇 AI 自述", origin="agent", actor="agent", verification_status="unverified")

    srv, idx = cv_server.build_vault_server(vault_dir, 0, strict_port=True)
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        tx = _write_jsonl(tmp_path / "sess_prio.jsonl", [
            {
                "step_index": 0,
                "type": "USER_INPUT",
                "content": "帮我排查 token 刷新竞态问题",
            },
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "content": "我先读取 auth.py 确认锁逻辑",
                "tool_calls": [
                    {"name": "read_file", "arguments": {"Path": str(ws_dir / "auth.py")}},
                    {"name": "edit_file", "arguments": {"TargetFile": str(ws_dir / "refresh.py")}},
                ],
                "input_tokens": 140000,
                "cache_read_tokens": 0,
            },
            {
                "step_index": 2,
                "type": "PLANNER_RESPONSE",
                "content": "已发现 refresh.py 缺少并发互斥锁，建议下一步加 asyncio.Lock",
                "tool_calls": [
                    {"name": "read_file", "arguments": {"Path": str(ws_dir / "auth.py")}},
                ],
                "input_tokens": 145000,
                "cache_read_tokens": 0,
            },
        ])
        cur_q = "UNIQUE_CURRENT_QUESTION_XYZ 把锁加上并补测试"
        code, res = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-prio-1",
                "workspace_paths": [str(ws_dir)],
                "transcript_path": str(tx),
                "trigger_type": "cold",
                "context_tokens": 145000,
                "idle_minutes": 75.0,
                "current_user_input": cur_q,
                "budget_tokens": 1600,
                "sync_before_handoff": False,
            },
        )
        assert code == 200 and res["ok"] is True and res["mode"] == "project_handoff"
        md = res["handoff_markdown"]
        prompt = res["continuation_prompt"]

        # 当前会话摘要与关键文件（含动作标记）必须在项目背景之前
        idx_turn = md.find("已发现 refresh.py 缺少并发互斥锁")
        idx_file = md.find("refresh.py")
        idx_proj = md.find("项目背景参考")
        assert idx_turn != -1 and idx_file != -1 and idx_proj != -1
        assert idx_turn < idx_proj and idx_file < idx_proj
        assert "[改]" in md and "[读]" in md
        # 再次读取 auth.py 后在「近期关键文件」里应排在 refresh.py 之后（最近访问顺序）
        files_start = md.find("## 近期关键文件")
        turns_start = md.find("## 近期对话摘要")
        assert files_start != -1 and turns_start != -1 and files_start < turns_start
        files_sec = md[files_start:turns_start]
        assert files_sec.find("refresh.py") != -1 and files_sec.find("auth.py") != -1
        assert files_sec.find("refresh.py") < files_sec.find("auth.py")
        # 确认过的决策仍保留在辅槽
        assert "使用 HS256 过渡到 RS256" in md

        # 未验证汇报不得混入
        assert "UNVERIFIED_BLOAT_MARKER" not in md
        assert "UNVERIFIED_BLOAT_MARKER" not in prompt

        # current_user_input 不得重复出现在 handoff_markdown 与 continuation_prompt 中
        assert cur_q not in md
        assert prompt.count(cur_q) == 1

        # 小预算 (600) 不得触发 build_project_handoff 下限异常且总长度受控
        code_s, res_s = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-prio-small",
                "workspace_paths": [str(ws_dir)],
                "transcript_path": str(tx),
                "trigger_type": "cold",
                "context_tokens": 145000,
                "idle_minutes": 75.0,
                "budget_tokens": 600,
                "sync_before_handoff": False,
            },
        )
        assert code_s == 200 and res_s["ok"] is True
        assert cv_core.estimate_text_tokens(res_s["handoff_markdown"]) <= 620

        # 无 transcript 时向后兼容回退为纯项目交接包
        code_nt, res_nt = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-no-tx",
                "workspace_paths": [str(ws_dir)],
                "transcript_path": "",
                "trigger_type": "manual",
                "context_tokens": 120000,
                "idle_minutes": 10.0,
                "current_user_input": cur_q,
                "budget_tokens": 2000,
                "sync_before_handoff": False,
            },
        )
        assert code_nt == 200 and res_nt["ok"] is True and res_nt["mode"] == "project_handoff"
        assert "项目背景参考" not in res_nt["handoff_markdown"]
        assert "完成鉴权中间件重构" in res_nt["handoff_markdown"]
        assert res_nt["continuation_prompt"].count(cur_q) == 1
    finally:
        srv.shutdown()
        srv.server_close()
        idx._close()


def test_handoff_constraints_injection_real_counts_and_auto_relevance(tmp_path: Path):
    """验证：1) include_sections 含 constraints 时实际渲染长期记忆约束；
    2) summary_stats.memories 统计实际注入条数（而非 limit=100 总数）；
    3) 未建档 auto_* 项目记忆与当前会话无关时不注入，相关时正常注入。"""
    import cv_handoff_project as HP
    import cv_memory

    vault_dir = tmp_path / "vault_constraints"
    vault_dir.mkdir()
    reg_dir = tmp_path / "reg-proj"
    reg_dir.mkdir()
    auto_dir = r"E:\COLING_MOCK"

    proj = PH.create_project(vault_dir, "RegProj", description="已建档项目", paths=[str(reg_dir)])
    conn = cv.db(vault_dir)
    conn.executescript(cv.SCHEMA)
    cv_memory.ensure_memory_schema(conn)
    conn.execute(
        "INSERT INTO snapshots (id, created_at, agent, source_format, session_ref, cwd, path, completeness) "
        "VALUES ('cv_reg_001', '2026-12-29T10:00:00+08:00', 'antigravity', 'antigravity-db', 'sess-reg-0', ?, 'r.json', 'full')",
        (str(reg_dir),),
    )
    conn.execute(
        "INSERT INTO snapshots (id, created_at, agent, source_format, session_ref, cwd, path, completeness) "
        "VALUES ('cv_col_001', '2026-12-29T10:00:00+08:00', 'antigravity', 'antigravity-db', 'sess-col-0', ?, 'c.json', 'full')",
        (auto_dir,),
    )
    # 已建档项目写入 15 条 constraint，验证不会报总数 15 或 100
    for i in range(15):
        conn.execute(
            "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status) "
            "VALUES (?, 'cv_reg_001', 'constraint', ?, 'RegProj', 'active')",
            (f"2026-12-29T10:{i:02d}:00+08:00", f"REG_CONSTRAINT_{i:02d} 必须遵循安全审计规范"),
        )
    # 未建档项目写入 COLING 风格约束
    conn.execute(
        "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status) "
        "VALUES ('2026-12-29T11:00:00+08:00', 'cv_col_001', 'constraint', '审稿期间绝不公开非匿名 arXiv 预印本，避免 desk reject', 'COLING_MOCK', 'active')",
    )
    conn.commit()
    conn.close()

    # 1. 直接验证 build_project_handoff: include_sections 含 constraints 正常渲染；scope_mode="custom" 仍严格屏蔽记忆
    ho_sec = HP.build_project_handoff(
        vault_dir, proj["project_id"],
        include_memories=True,
        include_sections=["goal", "constraints"],
        budget_tokens=1500,
        redact=True,
    )
    assert "## 必须遵守的约束" in ho_sec["brief"]
    assert "REG_CONSTRAINT_" in ho_sec["brief"]
    assert ho_sec["counts"]["constraints"] > 0

    ho_custom = HP.build_project_handoff(
        vault_dir, proj["project_id"],
        scope_mode="custom",
        include_memories=True,
        include_sections=["goal", "constraints"],
        budget_tokens=1500,
        redact=True,
    )
    assert "REG_CONSTRAINT_" not in ho_custom["brief"]
    assert ho_custom["counts"]["constraints"] == 0

    srv, idx = cv_server.build_vault_server(vault_dir, 0, strict_port=True)
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        # 2. 已建档项目: 即使会话未提约束词也正常注入，summary_stats.memories == 实际渲染条数
        tx_reg = _write_jsonl(tmp_path / "tx_reg.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "帮我重构登录界面样式"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "已查看登录组件", "input_tokens": 130000, "cache_read_tokens": 0},
        ])
        code, res_reg = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-reg-1",
                "workspace_paths": [str(reg_dir)],
                "transcript_path": str(tx_reg),
                "trigger_type": "cold",
                "context_tokens": 130000,
                "idle_minutes": 90.0,
                "budget_tokens": 3000,
                "sync_before_handoff": False,
            },
        )
        assert code == 200 and res_reg["ok"] is True
        assert res_reg["project_is_auto"] is False
        assert "REG_CONSTRAINT_" in res_reg["handoff_markdown"]
        import re as _re
        actual_in_md = len(_re.findall(r"\[来源:\s*记忆\s*#", res_reg["handoff_markdown"]))
        assert actual_in_md > 0
        assert res_reg["summary_stats"]["memories"] == actual_in_md
        assert actual_in_md <= 12

        # 3. 未建档 auto_* 目录: 自动交接不再按目录强行匹配项目，直接走 session_fallback，绝不串注历史记忆
        tx_unrel = _write_jsonl(tmp_path / "tx_unrel.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "当前是研究生专硕论文《多标签文本分类方法研究》，帮我看盲审逻辑"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "图 3-5 与表 3-4 存在数值不一致", "input_tokens": 235000, "cache_read_tokens": 0},
        ])
        code_u, res_u = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-col-unrel",
                "workspace_paths": [auto_dir],
                "transcript_path": str(tx_unrel),
                "trigger_type": "cold",
                "context_tokens": 235000,
                "idle_minutes": 4500.0,
                "budget_tokens": 3000,
                "sync_before_handoff": False,
            },
        )
        assert code_u == 200 and res_u["ok"] is True
        assert res_u["mode"] == "session_fallback"
        assert res_u["project_id"] is None and res_u["project_name"] is None
        assert res_u["project_is_auto"] is False
        assert "arXiv" not in res_u["handoff_markdown"]
        assert res_u["summary_stats"]["memories"] == 0

        # 4. 未建档 auto_* 目录即使聊相关话题也保持 session_fallback，需显式建档后才启用跨会话项目记忆注入
        tx_rel = _write_jsonl(tmp_path / "tx_rel.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "投稿期间能不能先挂 arXiv 预印本？"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "需要核对匿名评审声明", "input_tokens": 150000, "cache_read_tokens": 0},
        ])
        code_r, res_r = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-col-rel",
                "workspace_paths": [auto_dir],
                "transcript_path": str(tx_rel),
                "trigger_type": "cold",
                "context_tokens": 150000,
                "idle_minutes": 100.0,
                "budget_tokens": 3000,
                "sync_before_handoff": False,
            },
        )
        assert code_r == 200 and res_r["ok"] is True
        assert res_r["mode"] == "session_fallback"
        assert res_r["summary_stats"]["memories"] == 0
        assert "desk reject" not in res_r["handoff_markdown"]
        assert "[来源: 记忆 #" not in res_r["handoff_markdown"]

        # 5. 已建档项目若借壳处理外部目录文档（run_command 脚本 + assistant 回复链接外部 .docx，用户仅发短句），同样跳过项目注入
        tx_reg_ext = _write_jsonl(tmp_path / "tx_reg_ext.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "我们论文内容没有明显逻辑错误吗"},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "content": "已落盘：[论文_按样稿格式同步版.docx](file:///d:/wx_files/temp/论文_按样稿格式同步版.docx)",
                "tool_calls": [
                    {
                        "name": "run_command",
                        "args": {"CommandLine": "python -c \"dst = r'd:\\\\wx_files\\\\temp\\\\论文_按样稿格式同步版.docx'\""},
                    }
                ],
                "input_tokens": 213000,
                "cache_read_tokens": 0,
            },
            {"step_index": 2, "type": "USER_INPUT", "content": "引用为什么无法点击"},
        ])
        code_re, res_re = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-reg-ext",
                "workspace_paths": [str(reg_dir)],
                "transcript_path": str(tx_reg_ext),
                "trigger_type": "cold",
                "context_tokens": 213000,
                "idle_minutes": 920.0,
                "current_user_input": "引用为什么无法点击",
                "budget_tokens": 3000,
                "sync_before_handoff": False,
            },
        )
        assert code_re == 200 and res_re["ok"] is True
        assert res_re["mode"] == "session_fallback"
        assert res_re["project_id"] is None and res_re["project_name"] is None
        assert res_re["summary_stats"]["memories"] == 0
        assert "REG_CONSTRAINT_" not in res_re["handoff_markdown"]

        # 6. 已建档项目同时操作工作区内文件 + 调用系统 Python + 引用外部资料时，不得误判为借壳，正常命中项目
        tx_reg_mix = _write_jsonl(tmp_path / "tx_reg_mix.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "参考 d:\\docs\\spec.pdf 修改登录模块"},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "content": "已更新登录组件",
                "tool_calls": [
                    {"name": "edit_file", "args": {"Path": str(reg_dir / "src" / "login.py")}},
                    {"name": "run_command", "args": {"CommandLine": r"C:\Python311\python.exe -m pytest"}},
                ],
                "input_tokens": 135000,
                "cache_read_tokens": 0,
            },
        ])
        code_rm, res_rm = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-reg-mix",
                "workspace_paths": [str(reg_dir)],
                "transcript_path": str(tx_reg_mix),
                "trigger_type": "cold",
                "context_tokens": 135000,
                "idle_minutes": 90.0,
                "budget_tokens": 3000,
                "sync_before_handoff": False,
            },
        )
        assert code_rm == 200 and res_rm["ok"] is True
        assert res_rm["mode"] == "project_handoff"
        assert res_rm["project_is_auto"] is False
        assert "REG_CONSTRAINT_" in res_rm["handoff_markdown"]
        assert res_rm["summary_stats"]["memories"] > 0
    finally:
        srv.shutdown()
        srv.server_close()
        idx._close()


def test_cold_defaults_aligned_across_config_policy_and_ui():
    """确保 config.py、policy.py 与 sidecar_ui.py 的冷缓存默认值完全一致。"""
    import re
    import sidecar_ui

    cfg = agy_config.validate_config({})
    assert cfg["coldIdleMinutes"] == 60
    assert cfg["coldMinContextK"] == 120

    # policy.py 在缺失配置字段时应使用相同回退值 (60m / 120K)
    now_ms = int(time.time() * 1000)
    d_warm = policy.evaluate_pre_invocation(
        {"conversationId": "c-def", "invocationNum": 0}, {}, agy_state.empty_state(),
        _base_tx(130_000, now_ms - 50 * 60_000), now_ms=now_ms,
    )
    assert d_warm["action"] == "pass"
    d_small = policy.evaluate_pre_invocation(
        {"conversationId": "c-def", "invocationNum": 0}, {}, agy_state.empty_state(),
        _base_tx(110_000, now_ms - 90 * 60_000), now_ms=now_ms,
    )
    assert d_small["action"] == "pass"
    d_cold = policy.evaluate_pre_invocation(
        {"conversationId": "c-def", "invocationNum": 0}, {}, agy_state.empty_state(),
        _base_tx(130_000, now_ms - 65 * 60_000), now_ms=now_ms,
    )
    assert d_cold["action"] == "auto_handoff"

    ui_src = Path(sidecar_ui.__file__).read_text(encoding="utf-8")
    assert "?? 45" not in ui_src and "|| 45" not in ui_src
    assert "|| 90" not in ui_src and "?? 90" not in ui_src
    assert re.search(r"coldIdleMinutes\s*\?\?\s*60", ui_src)
    assert re.search(r"coldIdleMinutes\s*\|\|\s*60", ui_src)
    assert re.search(r"cfgColdIdle'\)\.value\s*\|\|\s*60", ui_src)
    assert re.search(r"coldMinContextK\s*\?\?\s*120", ui_src)
    assert re.search(r"coldMinContextK\s*\|\|\s*120", ui_src)
    assert re.search(r"cfgColdMin'\)\.value\s*\|\|\s*120", ui_src)


# ------------------------------------------------------------------ 5. CLI install / status / uninstall

def test_cli_agy_plugin_install_status_uninstall(tmp_path: Path, monkeypatch):
    fake_home = tmp_path / "home"
    cfg_file = fake_home / ".gemini" / "config" / "config.json"
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    cfg_file.write_text('{"keepMe": true}\n', encoding="utf-8")
    monkeypatch.setattr(cv, "HOME", fake_home)

    target = tmp_path / "installed-plugin"
    target.mkdir()
    stale = target / "stale_old_file.txt"
    stale.write_text("old", encoding="utf-8")

    res_i = cv_ops.agy_plugin_install_api(target=target, python_path=sys.executable)
    assert res_i["ok"] is True and res_i["removed_stale"] == 1
    assert not stale.exists()
    assert cfg_file.read_text(encoding="utf-8") == '{"keepMe": true}\n'

    hooks_text = (target / "hooks.json").read_text(encoding="utf-8")
    sidecar_text = (target / "sidecars" / "bridge" / "sidecar.json").read_text(encoding="utf-8")
    assert "__PYTHON__" not in hooks_text and "__PLUGIN_ROOT__" not in hooks_text
    assert "__PYTHON__" not in sidecar_text and "__PLUGIN_ROOT__" not in sidecar_text
    hooks_json = json.loads(hooks_text)
    assert "context-vault-agy" in hooks_json and "hooks" not in hooks_json
    sc_json = json.loads(sidecar_text)
    assert Path(sc_json["command"]).is_file()
    assert sc_json["has_web_ui"] is True
    assert sc_json["restart_policy"] == "always"
    assert sc_json["ui_config"]["views"][0]["entrypoint"] == "SIDECAR_UI_ENTRYPOINT_AUX_PANE"
    assert sc_json["ui_config"]["views"][0]["show_in_toolbar"] is True

    # Status discovers bridge.json under ~/.gemini/antigravity/plugin_data/context-vault-agy
    alt_bridge = fake_home / ".gemini" / "antigravity" / "plugin_data" / "context-vault-agy" / "bridge.json"
    alt_bridge.parent.mkdir(parents=True, exist_ok=True)
    alt_bridge.write_text(json.dumps({"url": "http://127.0.0.1:1"}), encoding="utf-8")

    st = cv_ops.agy_plugin_status_api(tmp_path / "no-vault", target=target)
    assert st["installed"] is True and st["python_ok"] is True
    assert st["bridge_url"] == "http://127.0.0.1:1"
    assert Path(st["bridge_json"]) == alt_bridge

    res_u = cv_ops.agy_plugin_uninstall_api(target=target)
    assert res_u["removed"] is True and not target.exists()


def test_sidecar_concurrent_cold_handoff_is_idempotent(tmp_path: Path):
    """并发或重复的 cold 自动交接在锁内必须复用已有新会话，禁止创建两个续接窗口。"""
    data_dir = tmp_path / "plugin_data"
    data_dir.mkdir(parents=True)
    ws_dir = tmp_path / "proj"
    ws_dir.mkdir()
    tx_path = _write_jsonl(tmp_path / "src.jsonl", [
        {"step_index": 0, "type": "USER_INPUT", "content": "继续审查"},
        {
            "step_index": 1,
            "type": "PLANNER_RESPONSE",
            "input_tokens": 130000,
            "cache_read_tokens": 0,
            "model": "gemini-4-neon-high",
            "created_at": "2020-01-01T00:00:00Z",
        },
    ])

    class _FakeLS:
        configured = True

        def __init__(self):
            self._lock = threading.Lock()
            self.created_calls = 0

        def get_auth_status(self):
            return {"email": "test@example.com"}

        def get_conversation(self, conv_id: str):
            return {"conversation": {"state": {"summary": "When More Calls Hurt投稿"}}}

        def create_conversation(self, **kwargs):
            time.sleep(0.15)
            with self._lock:
                self.created_calls += 1
                idx = self.created_calls
            return {"conversationId": f"new-conv-{idx}"}

        def update_conversation(self, conv_id: str, annotations: dict[str, Any]):
            return {"ok": True}

    class _FakeVault:
        def __init__(self):
            self.handoff_calls = 0

        def auto_handoff(self, payload: dict[str, Any], timeout: float = 10.0):
            self.handoff_calls += 1
            return {
                "ok": True,
                "ingested": True,
                "mode": "project_handoff",
                "project_id": "proj-1",
                "project_name": "COLING",
                "project_is_auto": True,
                "summary_stats": {"memories": 10, "open_tasks": 0, "blockers": 0},
                "continuation_prompt": "handoff prompt",
            }

    fake_ls = _FakeLS()
    fake_vault = _FakeVault()
    ctx = sidecar_server.SidecarContext(
        data_dir=data_dir,
        ui_token="u",
        bridge_token="b",
        ls_client=fake_ls,
        vault_client=fake_vault,
    )

    barrier = threading.Barrier(2)
    results: list[dict[str, Any]] = []
    errors: list[Exception] = []

    def _worker(user_text: str):
        try:
            barrier.wait(timeout=5)
            res = ctx.execute_handoff({
                "conversationId": "src-conv-1",
                "workspacePaths": [str(ws_dir)],
                "transcriptPath": str(tx_path),
                "triggerType": "cold",
                "contextTokens": 130000,
                "idleMinutes": 120.0,
                "currentUserInput": user_text,
            })
            results.append(res)
        except Exception as exc:
            errors.append(exc)

    t1 = threading.Thread(target=_worker, args=("当前审查已经",))
    t2 = threading.Thread(target=_worker, args=("当前审查意见",))
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    assert not errors
    assert len(results) == 2
    assert all(r["ok"] is True for r in results)
    assert {r["newConversationId"] for r in results} == {"new-conv-1"}
    assert sum(1 for r in results if r.get("reused")) == 1
    assert fake_ls.created_calls == 1
    assert fake_vault.handoff_calls == 1

    st = agy_state.load_state(data_dir)
    matching_targets = [
        tid for tid, info in st["handoffTargets"].items()
        if info.get("fromConvId") == "src-conv-1"
    ]
    assert matching_targets == ["new-conv-1"]
    assert st["handedOff"]["src-conv-1"]["newConvId"] == "new-conv-1"
    assert st["handedOff"]["src-conv-1"]["projectId"] == "proj-1"
    assert st["handedOff"]["src-conv-1"]["projectIsAuto"] is True

    # 卡片对 reused=True 应给出明确提示
    reused_res = next(r for r in results if r.get("reused"))
    card = hook_pre._build_handoff_card(reused_res, 120.0, 130000)
    assert "复用已有续接会话" in card
    assert "按目录匹配：**COLING**" in card

    # 手动再次交接（manual）仍应允许用户主动开新窗
    man = ctx.execute_handoff({
        "conversationId": "src-conv-1",
        "workspacePaths": [str(ws_dir)],
        "transcriptPath": str(tx_path),
        "triggerType": "manual",
    })
    assert man["ok"] is True and not man.get("reused")
    assert man["newConversationId"] == "new-conv-2"
    assert fake_ls.created_calls == 2


def test_ls_client_omits_auto_model_and_orphan_env_id():
    ls_srv, ls_addr, ls_state = _make_mock_ls()
    try:
        cli = ls_client.LSClient(ls_addr, "csrf-check")
        cli.create_conversation(
            initial_prompt="hello",
            title="t",
            project_id="",
            environment_id="env-should-omit",
            model="auto",
        )
        assert len(ls_state["created_calls"]) == 1
        cc = ls_state["created_calls"][0]
        assert cc["prompt"] == [{"text": "hello"}]
        assert cc["tags"] == ["context-vault-handoff"]
        assert "environmentId" not in cc
        assert "model" not in cc
        assert ls_state["csrf_headers"] == ["csrf-check"]
        # Metadata extraction prefers metadata/annotations/state.summary
        meta = ls_client.extract_conversation_meta({
            "conversation": {
                "metadata": {"projectId": "p1", "environmentId": "e1"},
                "state": {"summary": "来自 state 的标题"},
            }
        })
        assert meta["projectId"] == "p1"
        assert meta["environmentId"] == "e1"
        assert meta["title"] == "来自 state 的标题"
    finally:
        ls_srv.shutdown()
        ls_srv.server_close()


def test_transcript_ignores_historical_generic_running_and_caches(tmp_path: Path):
    """历史 GENERIC/RUNNING 行与已被覆盖的 RUNNING 步骤不得把 hasRunningSteps 永久锁死为 True。"""
    import transcript as tx_mod

    tx_file = _write_jsonl(tmp_path / "dirty_running.jsonl", [
        {"step_index": 0, "type": "USER_INPUT", "content": "开始分析"},
        {"step_index": 1, "type": "GENERIC", "status": "RUNNING", "source": "MODEL", "created_at": "2026-12-21T01:36:12Z"},
        {"step_index": 2, "type": "TOOL_CALL", "status": "RUNNING", "created_at": "2026-12-30T10:00:00Z"},
        {"step_index": 2, "type": "TOOL_CALL", "status": "DONE", "created_at": "2026-12-30T10:00:01Z"},
        {
            "step_index": 5, "type": "PLANNER_RESPONSE", "status": "DONE",
            "model": "gemini-4-neon-high", "input_tokens": 130000, "cache_read_tokens": 0,
            "created_at": "2026-12-30T10:01:00Z",
        },
    ])
    parsed = tx_mod.parse_transcript(tx_file)
    assert parsed["hasRunningSteps"] is False

    # Cached wrapper returns equal result and invalidates when file changes
    c1 = tx_mod.parse_transcript_cached(tx_file)
    c2 = tx_mod.parse_transcript_cached(tx_file)
    assert c1 == parsed and c2 == parsed
    c1["recentFiles"].append("mutated-locally")
    assert "mutated-locally" not in tx_mod.parse_transcript_cached(tx_file)["recentFiles"]

    # Real active tail TOOL_CALL RUNNING after latest planner step must still be detected
    with tx_file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"step_index": 6, "type": "TOOL_CALL", "status": "RUNNING"}) + "\n")
    c3 = tx_mod.parse_transcript_cached(tx_file)
    assert c3["hasRunningSteps"] is True


def test_hot_bucket_isolated_from_cache_reset_and_pre_cache_reset_symmetric(tmp_path: Path):
    """240K 触发缓存重置(bucket=3)后，涨到 270K 跨过 260K 热上限不得被冷却吞掉；
    PreInvocation 也应对称支持 cache_reset_confirmed 提醒，且卡片文案尊重 keep/archive 设置。"""
    now_ms = int(time.time() * 1000)
    cfg = agy_config.validate_config({"oldSessionAction": "keep"})
    st = agy_state.empty_state()

    tx_reset_240k = _base_tx(240_000, now_ms - 60_000, latestCacheHitRate=0.05, latestCacheReset=True)
    d_pre_reset = policy.evaluate_pre_invocation(
        {"conversationId": "c-iso", "invocationNum": 0}, cfg, st, tx_reset_240k, now_ms=now_ms,
    )
    assert d_pre_reset["action"] == "hot_confirm_card"
    assert d_pre_reset["reason"] == "cache_reset_confirmed"
    assert d_pre_reset["bucketKind"] == "cache_reset"
    assert d_pre_reset["bucket"] == 3

    # Record cache_reset bucket (3) into state
    st["hotRemindedBuckets"]["c-iso"] = {
        "lastResetBucket": 3,
        "lastResetRemindedMs": now_ms - 2 * 60_000,
        "lastContextTokens": 240_000,
    }
    # 5 minutes later context crosses 260K -> 270K (hot bucket=0): MUST NOT be suppressed!
    tx_hot_270k = _base_tx(270_000, now_ms - 30_000, latestCacheHitRate=0.95, latestCacheReset=False)
    d_post_hot = policy.evaluate_post_hot_reminder(
        {"conversationId": "c-iso"}, cfg, st, tx_hot_270k, now_ms=now_ms,
    )
    assert d_post_hot["action"] == "hot_confirm_card"
    assert d_post_hot["reason"] == "hot_limit_reached"
    assert d_post_hot["bucketKind"] == "hot" and d_post_hot["bucket"] == 0

    # Card copy must match keep vs archive
    card_keep_pre = hook_pre._build_hot_card(d_post_hot, old_session_action="keep")
    card_keep_post = hook_post._build_hot_card(d_post_hot, old_session_action="keep")
    assert "归档旧窗" not in card_keep_pre and "保留在列表中" in card_keep_pre
    assert "归档旧窗" not in card_keep_post and "保留在列表中" in card_keep_post
    card_arch = hook_pre._build_hot_card(d_post_hot, old_session_action="archive")
    assert "归档旧窗" in card_arch


def test_pre_hook_prompt_and_media_and_stale_unresolved_attachment(tmp_path: Path):
    """历史旧轮次的 hasUnresolvedAttachment 不得阻塞本轮纯文本冷交接；hook_pre 须读取 prompt 与 inp.media。"""
    now_ms = int(time.time() * 1000)
    cfg = agy_config.validate_config({})
    st = agy_state.empty_state()
    tx_stale_bad = _base_tx(
        160_000,
        now_ms - 90 * 60_000,
        latestUserInput={
            "text": "60分钟前发了一张损坏附件",
            "media": [{}],
            "attachedPaths": [],
            "hasUnresolvedAttachment": True,
        },
    )
    # New turn sends plain text via `prompt` -> should NOT be blocked by previous turn's unresolved attachment
    d = policy.evaluate_pre_invocation(
        {"conversationId": "c-att", "invocationNum": 0, "prompt": "现在直接继续写代码"},
        cfg, st, tx_stale_bad, now_ms=now_ms,
    )
    assert d["action"] == "auto_handoff" and d["triggerType"] == "cold"

    # Extract media paths from PreInvocation input payload
    att = hook_pre._extract_inp_attachments({
        "media": [{"filePath": "C:/tmp/a.png"}, {"uri": "file:///C:/tmp/b.pdf"}],
        "attachments": ["C:/tmp/a.png"],
    })
    assert att == ["C:/tmp/a.png", "C:/tmp/b.pdf"]


def test_state_multiprocess_file_lock_no_lost_updates(tmp_path: Path):
    """多进程并发执行 update_state 不得丢失任何进程写入的 key，也不得在 Windows 触发 WinError 5/32。"""
    worker_code = "\n".join([
        "import sys",
        "from pathlib import Path",
        f"sys.path.insert(0, {str(PLUGIN_SRC)!r})",
        "import state as st",
        "dd = Path(sys.argv[1])",
        "wid = sys.argv[2]",
        "for i in range(6):",
        "    st.update_state(lambda s, k=f'{wid}_{i}': s['sessionMeta'].__setitem__(k, {'updatedAtMs': i + 1}), dd)",
    ])
    procs = [
        subprocess.Popen([sys.executable, "-c", worker_code, str(tmp_path), f"p{w}"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for w in range(4)
    ]
    for p in procs:
        _out, err = p.communicate(timeout=20)
        assert p.returncode == 0, err.decode("utf-8", errors="replace")
    final_st = agy_state.load_state(tmp_path)
    expected = {f"p{w}_{i}" for w in range(4) for i in range(6)}
    assert expected.issubset(set(final_st["sessionMeta"].keys()))


def test_sidecar_tracks_latest_active_session_and_ui_copy(tmp_path: Path):
    """无 query conversationId 时 /api/state 与 execute_handoff 自动跟随 sessionMeta 最新未交接会话，
    交接后 active_context 切换到新会话；UI 区分 is_auto 与 keep/archive 文案。"""
    import sidecar_ui

    ui_src = Path(sidecar_ui.__file__).read_text(encoding="utf-8")
    assert "proj.match_kind === 'auto_repo' ? '代码仓库自动命中' : '按目录匹配（未建档）'" in ui_src
    assert "'已命中项目'" in ui_src
    assert "updateCtaDesc" in ui_src
    assert "resolvedConvId" in ui_src

    data_dir = tmp_path / "data"
    ws_old = tmp_path / "ws_old"
    ws_new = tmp_path / "ws_new"
    ws_old.mkdir()
    ws_new.mkdir()
    tx_new = _write_jsonl(tmp_path / "tx_new.jsonl", [
        {"step_index": 0, "type": "USER_INPUT", "content": "新会话任务"},
        {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "处理中", "input_tokens": 25000, "cache_read_tokens": 0},
    ])
    agy_state.update_state(lambda s: (
        agy_state.record_session_meta(s, "conv-old", workspace_paths=[str(ws_old)], ts_ms=1000),
        agy_state.record_session_meta(s, "conv-active", workspace_paths=[str(ws_new)], transcript_path=str(tx_new), ts_ms=2000),
        s["handedOff"].__setitem__("conv-old", {"newConvId": "conv-old-2"}),
    ), data_dir)

    ls_srv, ls_addr, _ls_state = _make_mock_ls()
    srv, ctx = sidecar_server.build_sidecar_server(
        port=0,
        data_dir=data_dir,
        ui_token="ui-tok",
        bridge_token="br-tok",
        ls_client=ls_client.LSClient(ls_addr, "csrf"),
        vault_client=vault_client.VaultClient(base_url="http://127.0.0.1:1"),
    )
    sc_url = f"http://127.0.0.1:{srv.server_address[1]}"
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        code, st_resp = _http_json(f"{sc_url}/api/state", headers={"X-Sidecar-Token": "ui-tok"})
        assert code == 200 and st_resp["ok"] is True
        assert st_resp["conversationId"] == "conv-active"
        assert st_resp["workspacePath"] == str(ws_new)
        assert st_resp["transcript"]["contextTokens"] == 25000

        # Manual handoff without explicit conversationId picks conv-active and advances active_context to new conv
        code_h, h_resp = _http_json(
            f"{sc_url}/api/handoff",
            method="POST",
            body={"triggerType": "hot_confirmed"},
            headers={"X-Sidecar-Token": "ui-tok"},
        )
        assert code_h == 200 and h_resp["ok"] is True
        new_id = h_resp["newConversationId"]
        assert new_id and ctx.active_context["conversationId"] == new_id
    finally:
        srv.shutdown()
        srv.server_close()
        ls_srv.shutdown()
        ls_srv.server_close()


def test_vault_client_skips_dead_serve_json_and_subdir_matches_parent_project(tmp_path: Path, monkeypatch):
    """vault_client.discover_vault_url 跳过已死亡的旧 serve.json；
    已建档项目支持子目录回退匹配；截断后的任务计数不虚报；空自动项目不输出空壳参考节。"""
    import cv_server_continuity

    vault_dir = tmp_path / "vault_sub"
    vault_dir.mkdir()
    parent_dir = tmp_path / "real-repo"
    sub_dir = parent_dir / "packages" / "subpkg"
    sub_dir.mkdir(parents=True)

    proj = PH.create_project(vault_dir, "RealRepo", description="主仓库", paths=[str(parent_dir)])
    for i in range(6):
        TSK.create_task(
            vault_dir,
            proj["project_id"],
            f"子任务 {i} " + ("详细说明" * 12),
            status="todo",
            priority="normal",
        )

    srv, idx = cv_server.build_vault_server(vault_dir, 0, strict_port=True)
    live_url = f"http://127.0.0.1:{srv.server_address[1]}"
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        # 1. discover_vault_url skips dead serve.json and picks live serve.json
        dead_sf = tmp_path / "dead" / "serve.json"
        live_sf = tmp_path / "live" / "serve.json"
        dead_sf.parent.mkdir()
        live_sf.parent.mkdir()
        dead_sf.write_text(json.dumps({"url": "http://127.0.0.1:1"}), encoding="utf-8")
        live_sf.write_text(json.dumps({"url": live_url}), encoding="utf-8")
        monkeypatch.delenv("CV_VAULT_SVC", raising=False)
        monkeypatch.setattr(vault_client, "_candidate_serve_files", lambda: [dead_sf, live_sf])
        assert vault_client.discover_vault_url() == live_url

        # 2. Subdirectory workspace matches registered parent project, and tight budget counts only surviving bullets
        tx_sub = _write_jsonl(tmp_path / "tx_sub.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "修改子包逻辑"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "正在处理", "input_tokens": 130000, "cache_read_tokens": 0},
        ])
        code, res = _http_json(
            f"{live_url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-sub-1",
                "workspace_paths": [str(sub_dir)],
                "transcript_path": str(tx_sub),
                "trigger_type": "cold",
                "context_tokens": 130000,
                "idle_minutes": 80.0,
                "budget_tokens": 360,
                "sync_before_handoff": False,
            },
        )
        assert code == 200 and res["ok"] is True
        assert res["mode"] == "project_handoff" and res["project_name"] == "RealRepo"
        assert res["project_is_auto"] is False
        # Verify open_tasks count never exceeds actual task bullets present in handoff_markdown
        actual_bullets = cv_server_continuity._count_section_bullets(res["handoff_markdown"], "尚未完成的任务")
        assert res["summary_stats"]["open_tasks"] == actual_bullets
    finally:
        srv.shutdown()
        srv.server_close()
        idx._close()


def test_auto_handoff_echo_dedup_per_item_filter_and_external_file_guard(tmp_path: Path):
    """验证 3 项回归修复：
    1) extract_memories_v2 剥离自动续接交接包外壳与 [来源: 记忆 #] 回声行，只保留本轮真实用户约束；
    2) build_project_handoff 清洗旧库残留尾部来源标签并去重，_count_injected_project_stats 按行计数；
    3) 未建档 auto_* 项目支持外部文件借壳屏蔽、中文泛词防误碰、以及单条级相关性过滤。"""
    import cv_handoff_project as HP
    import cv_memory
    import cv_server_continuity

    # 1. 回声记忆阻断：自动续接首条 USER_INPUT 不得把历史约束再抽一遍，但新请求里的约束应正常提取
    echo_env = {
        "_sid": "cv_echo_001",
        "created_at": "2026-12-31T00:10:00+08:00",
        "capture": {"cwd": r"e:\COLING"},
        "conversation": [
            {
                "type": "text",
                "role": "user",
                "content": (
                    "以下是来自 Context Vault 的自动续接交接包（旧会话已完成保存或摘要提取）：\n\n"
                    "## 项目背景参考（COLING）\n\n"
                    "## 必须遵守的约束\n"
                    "- 绝不公开非匿名 arXiv 预印本，违者直接 desk reject [来源: 记忆 #101 cv_aaa11111]\n"
                    "- 禁止使用预计算汇总结果倒推逐句数据 [来源: 记忆 #102 cv_aaa11111]\n\n"
                    "---\n"
                    "请直接回应用户本轮最新请求：\n"
                    "禁止在导出脚本中硬编码绝对路径，必须通过参数传入。\n"
                ),
            }
        ],
    }
    extracted = cv_memory.extract_memories_v2(echo_env)
    texts = [m["content"] for m in extracted]
    assert not any("arXiv" in t or "预计算" in t or "[来源: 记忆 #" in t for t in texts)
    assert any("硬编码绝对路径" in t for t in texts)

    # 1b. AI 诊断/驳回解释性话术与冒号结尾引出句不得误抽为 constraint
    diag_env = {
        "_sid": "cv_diag_001",
        "created_at": "2026-12-31T00:15:00+08:00",
        "capture": {"cwd": r"e:\smart-tools"},
        "conversation": [
            {
                "type": "text",
                "role": "assistant",
                "content": (
                    "这条驳回非常典型，原因是**个人主体小程序严格禁止涉及「AI / 生成式模型 / 深度合成」**，而且我们目前小程序里同时命中了**实质模型**和**高频敏感词**：\n"
                    "这条驳回非常典型，原因是个人主体小程序严格禁止涉及生成式模型与深度合成。\n"
                    "架构铁律：snapshots 目录绝不可写入，所有派生数据只住索引层。"
                ),
            }
        ],
    }
    diag_items = cv_memory.extract_memories_v2(diag_env)
    diag_texts = [m["content"] for m in diag_items]
    assert not any("驳回" in t or "敏感词" in t for t in diag_texts)
    assert any("snapshots 目录绝不可写入" in t for t in diag_texts)

    # 2 & 3. 构造含重复回声记忆 + 多条无关/相关约束的未建档项目
    vault_dir = tmp_path / "vault_echo"
    vault_dir.mkdir()
    auto_dir = r"E:\COLING_ECHO"
    conn = cv.db(vault_dir)
    conn.executescript(cv.SCHEMA)
    cv_memory.ensure_memory_schema(conn)
    conn.execute(
        "INSERT INTO snapshots (id, created_at, agent, source_format, session_ref, cwd, path, completeness) "
        "VALUES ('cv_ce_001', '2026-12-30T10:00:00+08:00', 'antigravity', 'antigravity-db', 'sess-ce-0', ?, 'c.json', 'full')",
        (auto_dir,),
    )
    # 原记忆 + 旧库已产生的带尾部 [来源: 记忆 #...] 的回声拷贝
    conn.execute(
        "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status) "
        "VALUES ('2026-12-30T10:01:00+08:00', 'cv_ce_001', 'constraint', '明确使用真实标签，仅用于事后机制分析，不允许部署阶段读取测试 Gold。', 'COLING_ECHO', 'active')",
    )
    conn.execute(
        "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status) "
        "VALUES ('2026-12-30T10:02:00+08:00', 'cv_ce_001', 'constraint', '以上数字只能作为比对参考，不得写入计算逻辑作为结果来源。', 'COLING_ECHO', 'active')",
    )
    conn.execute(
        "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status) "
        "VALUES ('2026-12-30T10:03:00+08:00', 'cv_ce_001', 'constraint', '审稿期间绝不公开非匿名 arXiv 预印本，避免 desk reject', 'COLING_ECHO', 'active')",
    )
    conn.execute(
        "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status) "
        "VALUES ('2026-12-30T10:04:00+08:00', 'cv_ce_001', 'constraint', '审稿期间绝不公开非匿名 arXiv 预印本，避免 desk reject [来源: 记忆 #99 cv_old12345]', 'COLING_ECHO', 'active')",
    )
    conn.commit()
    conn.close()

    # 验证 _count_injected_project_stats 对单行多来源标签也只计 1 条
    multi_src_md = "## 必须遵守的约束\n- 某条旧约束 [来源: 记忆 #1 cv_a] [来源: 记忆 #2 cv_b]\n"
    assert cv_server_continuity._count_injected_project_stats(multi_src_md, {}, {})["memories"] == 1

    # 验证 build_project_handoff 去重且剥离尾部残留来源标签
    proj = PH.list_projects(vault_dir, include_archived=False, include_auto=True, read_only=True)[0]
    ho = HP.build_project_handoff(
        vault_dir,
        proj["project_id"],
        include_memories=True,
        include_sections=["constraints"],
        budget_tokens=2000,
    )
    arxiv_lines = [ln for ln in ho["brief"].splitlines() if "arXiv" in ln]
    assert len(arxiv_lines) == 1
    assert arxiv_lines[0].count("[来源: 记忆 #") == 1

    srv, idx = cv_server.build_vault_server(vault_dir, 0, strict_port=True)
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        # 3a. 未建档目录全部降级 session_fallback，绝不命中项目、绝不注入任何历史记忆
        tx_thesis = _write_jsonl(tmp_path / "tx_thesis.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "@[d:\\wx_files\\temp\\基于大语言模型的多标签文本分类方法研究_盲审版.docx] 帮我检查参考文献交叉引用和逻辑，先给明确结论"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "已完成 74 篇参考文献和逻辑核查，整体合规性良好。", "input_tokens": 156000, "cache_read_tokens": 0},
        ])
        code_t, res_t = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-ce-thesis",
                "workspace_paths": [auto_dir],
                "transcript_path": str(tx_thesis),
                "trigger_type": "cold",
                "context_tokens": 156000,
                "idle_minutes": 776.0,
                "current_user_input": "@[d:\\wx_files\\temp\\基于大语言模型的多标签文本分类方法研究_盲审版.docx] 去修改这个保证文献交叉引用和合规性",
                "budget_tokens": 3000,
                "sync_before_handoff": False,
            },
        )
        assert code_t == 200 and res_t["ok"] is True
        assert res_t["mode"] == "session_fallback"
        assert res_t["project_id"] is None and res_t["project_is_auto"] is False
        assert res_t["summary_stats"]["memories"] == 0
        assert "arXiv" not in res_t["handoff_markdown"]
        assert "Gold" not in res_t["handoff_markdown"]

        # 3b. 即使没有外部路径（纯文本聊大论文或聊 arXiv），未建档目录也绝不自动命中项目
        tx_arxiv = _write_jsonl(tmp_path / "tx_arxiv.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "COLING 匿名投稿期间能不能先挂 arXiv 预印本？"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "正在核对匿名评审政策", "input_tokens": 150000, "cache_read_tokens": 0},
        ])
        code_a, res_a = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-ce-arxiv",
                "workspace_paths": [auto_dir],
                "transcript_path": str(tx_arxiv),
                "trigger_type": "cold",
                "context_tokens": 150000,
                "idle_minutes": 90.0,
                "budget_tokens": 3000,
                "sync_before_handoff": False,
            },
        )
        assert code_a == 200 and res_a["ok"] is True
        assert res_a["mode"] == "session_fallback"
        assert res_a["summary_stats"]["memories"] == 0
        assert "desk reject" not in res_a["handoff_markdown"]
        assert "[来源: 记忆 #" not in res_a["handoff_markdown"]

        # 3c. 显式建档后：重复回声约束仍被清洗去重并正常注入
        PH.create_project(vault_dir, "COLING_ECHO", description="正式建档论文项目", paths=[auto_dir])
        code_reg, res_reg = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-ce-reg",
                "workspace_paths": [auto_dir],
                "transcript_path": str(tx_arxiv),
                "trigger_type": "cold",
                "context_tokens": 150000,
                "idle_minutes": 90.0,
                "budget_tokens": 3000,
                "sync_before_handoff": False,
            },
        )
        assert code_reg == 200 and res_reg["ok"] is True
        assert res_reg["mode"] == "project_handoff" and res_reg["project_is_auto"] is False
        assert res_reg["summary_stats"]["memories"] == 3
        assert res_reg["handoff_markdown"].count("desk reject") == 1
    finally:
        srv.shutdown()
        srv.server_close()
        idx._close()


def test_hook_inject_launch_modes_and_first_turn_injection(tmp_path: Path):
    """Verify hook_inject (default), legacy_direct fallback, empty_copy isolation, new-prompt vs continue trigger, and stale cleanup."""
    data_dir = tmp_path / "pd"
    data_dir.mkdir()

    # 1. Config defaults and validation
    cfg = agy_config.load_config(data_dir)
    assert cfg["handoffLaunchMode"] == "hook_inject"
    with pytest.raises(ValueError):
        agy_config.save_config({"handoffLaunchMode": "invalid_mode"}, data_dir)

    created_payloads: list[dict[str, Any]] = []

    class _DummyLS:
        configured = True

        def get_conversation(self, conv_id: str, *, timeout: float | None = None):
            return {"conversation": {"metadata": {"projectId": "p1"}, "state": {"summary": "测试标题"}}}

        def create_conversation(self, *, initial_prompt: str, **kwargs):
            created_payloads.append({"initial_prompt": initial_prompt, **kwargs})
            return {"conversation": {"id": f"conv-new-{len(created_payloads)}"}}

        def update_conversation(self, conv_id: str, annotations: dict[str, Any], *, timeout: float | None = None):
            return {}

        def get_auth_status(self):
            return {}

    class _DummyVault:
        def auto_handoff(self, payload: dict[str, Any], timeout: float = 12.0):
            return {
                "ok": True,
                "ingested": True,
                "mode": "project_handoff",
                "project_id": "p1",
                "project_name": "DemoProj",
                "project_is_auto": False,
                "summary_stats": {"memories": 3, "open_tasks": 2, "blockers": 1},
                "handoff_markdown": "## 交接摘要\n- 待完成：修缓存",
                "continuation_prompt": "FULL_CONTINUATION_PROMPT",
            }

    ctx = sidecar_server.SidecarContext(
        data_dir=data_dir,
        ls_client=_DummyLS(),
        vault_client=_DummyVault(),
    )

    # 2. Default hook_inject: empty CreateConversation + pending file saved + new substantive UI prompt prioritized
    r1 = ctx.execute_handoff({
        "conversationId": "old-a",
        "triggerType": "cold",
        "currentUserInput": "旧对话里未完成的原问题",
    })
    assert r1["ok"] is True and r1["launchMode"] == "hook_inject" and r1["autoInjectPending"] is True
    assert r1["emptyConversation"] is False
    assert created_payloads[0]["initial_prompt"] == ""

    out_new_q = hook_pre.handle_pre_invocation(
        {
            "conversationId": "conv-new-1",
            "invocationNum": 0,
            "lastUserInput": "先别管旧问题，直接帮我跑一下集成测试",
        },
        data_dir=data_dir,
    )
    sys_msg = out_new_q["injectSteps"][0]["systemMessage"]
    assert "待完成：修缓存" in sys_msg["systemMessage"]
    assert "请优先响应用户当前消息" in sys_msg["systemMessage"]
    assert "旧对话里未完成的原问题" in sys_msg["systemMessage"]
    assert "已同步恢复旧对话原请求" not in sys_msg["metadata"]["user_markdown"]

    # 3. Stale pending handoff is discarded if plannerStepCount > 0 (never injects mid-session)
    agy_state.save_pending_handoff("conv-stale", {"handoffMarkdown": "SHOULD_NOT_INJECT"}, data_dir)
    tx_nonempty = _write_jsonl(tmp_path / "tx_nonempty.jsonl", [
        {"step_index": 0, "type": "USER_INPUT", "content": "hi"},
        {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "hello", "input_tokens": 20000, "cache_read_tokens": 0},
    ])
    out_stale = hook_pre.handle_pre_invocation(
        {"conversationId": "conv-stale", "transcriptPath": str(tx_nonempty), "invocationNum": 0},
        data_dir=data_dir,
    )
    assert out_stale == {}
    assert not (agy_state.pending_handoffs_dir(data_dir) / "conv-stale.json").exists()

    # 4. emptyConversation=True (manual copy mode) must NOT create a pending auto-inject file
    r2 = ctx.execute_handoff({
        "conversationId": "old-b",
        "triggerType": "hot_confirmed",
        "emptyConversation": True,
    })
    assert r2["launchMode"] == "empty_copy" and r2["emptyConversation"] is True and r2["autoInjectPending"] is False
    assert r2["continuationPrompt"] == "FULL_CONTINUATION_PROMPT"
    assert not (agy_state.pending_handoffs_dir(data_dir) / "conv-new-2.json").exists()

    # 5. legacy_direct mode sends prompt directly and does not create pending file
    agy_config.save_config({"handoffLaunchMode": "legacy_direct"}, data_dir)
    r3 = ctx.execute_handoff({
        "conversationId": "old-c",
        "triggerType": "manual",
    })
    assert r3["launchMode"] == "legacy_direct" and r3["autoInjectPending"] is False
    assert created_payloads[2]["initial_prompt"] == "FULL_CONTINUATION_PROMPT"
    assert not (agy_state.pending_handoffs_dir(data_dir) / "conv-new-3.json").exists()

    # 6. Sidecar UI renders launch mode selector & pending ready banner cleanly without raw braces
    html = sidecar_ui.render_aux_pane_html()
    assert "cfgLaunchMode" in html and "hook_inject" in html and "legacy_direct" in html
    assert "pendingBanner" in html and "续接交接包已就绪" in html
    assert "{{" not in html and "}}" not in html


def test_auto_code_repo_matching_generic_guard_and_card_hints(tmp_path: Path, monkeypatch):
    """真实代码仓库自动命中项目；杂烩目录(default-workspace)拦截；普通目录携带建档引导；仓库内插件源码不误判借壳。"""
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    monkeypatch.setenv("CV_TRANSCRIPT_ALLOW_DIRS", str(tmp_path))

    # 1) 真实代码仓库（含 .git 与 pyproject.toml），未显式建档
    repo_dir = tmp_path / "context-vault"
    (repo_dir / ".git").mkdir(parents=True)
    (repo_dir / "pyproject.toml").write_text("[project]\nname='cv'\n", encoding="utf-8")
    repo_sub = repo_dir / "desktop"
    repo_sub.mkdir()

    # 2) 非仓库普通目录（无仓库根标记，如论文目录）
    doc_dir = tmp_path / "COLING"
    doc_dir.mkdir()

    # 3) 通用杂烩目录 default-workspace（即便被误放 .git 也必须拦截）
    generic_ws = tmp_path / "deepseek-harness" / "default-workspace"
    (generic_ws / ".git").mkdir(parents=True)

    conn = cv.db(vault_dir)
    conn.executescript(cv.SCHEMA)
    cv_memory.ensure_memory_schema(conn)
    conn.execute(
        "INSERT INTO snapshots (id, created_at, agent, source_format, session_ref, cwd, path, completeness) "
        "VALUES ('cv_ar_1', '2026-12-30T10:00:00+08:00', 'antigravity', 'antigravity-db', 'sess-ar-1', ?, 'ar1.json', 'full')",
        (str(repo_dir),),
    )
    conn.execute(
        "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status) "
        "VALUES ('2026-12-30T10:05:00+08:00', 'cv_ar_1', 'constraint', '核心引擎必须零第三方依赖', 'context-vault', 'active')",
    )
    conn.execute(
        "INSERT INTO snapshots (id, created_at, agent, source_format, session_ref, cwd, path, completeness) "
        "VALUES ('cv_doc_1', '2026-12-30T11:00:00+08:00', 'antigravity', 'antigravity-db', 'sess-doc-1', ?, 'doc1.json', 'full')",
        (str(doc_dir),),
    )
    conn.execute(
        "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status) "
        "VALUES ('2026-12-30T11:05:00+08:00', 'cv_doc_1', 'constraint', '匿名投稿禁止挂 arXiv', 'COLING', 'active')",
    )
    conn.execute(
        "INSERT INTO snapshots (id, created_at, agent, source_format, session_ref, cwd, path, completeness) "
        "VALUES ('cv_dw_1', '2026-12-30T12:00:00+08:00', 'antigravity', 'antigravity-db', 'sess-dw-1', ?, 'dw1.json', 'full')",
        (str(generic_ws),),
    )
    conn.execute(
        "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status) "
        "VALUES ('2026-12-30T12:05:00+08:00', 'cv_dw_1', 'constraint', '杂烩目录测试记忆绝不可串注', 'default-workspace', 'active')",
    )
    conn.commit()
    conn.close()

    srv, idx = cv_server.build_vault_server(vault_dir, 0, strict_port=True)
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        # 1a. 真实代码仓库根目录：自动命中并注入仓库记忆，同时返回 auto_candidate
        tx_repo = _write_jsonl(tmp_path / "tx_repo.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "继续排查插件交接逻辑"},
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "content": "已更新插件源码，参考外部设计文档 d:\\notes\\spec.md",
                "tool_calls": [
                    {"name": "edit_file", "args": {"Path": str(repo_dir / "plugins" / "context-vault-agy" / "src" / "hook_pre.py")}},
                ],
                "input_tokens": 180000,
                "cache_read_tokens": 0,
            },
        ])
        code, res_repo = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-repo-auto",
                "workspace_paths": [str(repo_dir)],
                "transcript_path": str(tx_repo),
                "trigger_type": "cold",
                "context_tokens": 180000,
                "idle_minutes": 110.0,
                "sync_before_handoff": False,
            },
        )
        assert code == 200 and res_repo["ok"] is True
        assert res_repo["mode"] == "project_handoff"
        assert res_repo["project_name"] == "context-vault"
        assert res_repo["project_is_auto"] is True
        assert res_repo["project_match_kind"] == "auto_repo"
        assert res_repo["skipped_outside_workspace"] is False
        assert res_repo["summary_stats"]["memories"] == 1
        assert "核心引擎必须零第三方依赖" in res_repo["handoff_markdown"]
        assert res_repo["auto_candidate"] is not None and res_repo["auto_candidate"]["is_code_repo"] is True

        # 1b. 代码仓库子目录打开：按父仓库根自动命中
        code_sub, ps_sub = _http_json(f"{url}/agy/pane-state?cwd={urllib.parse.quote(str(repo_sub))}")
        assert code_sub == 200 and ps_sub["project"] is not None
        assert ps_sub["project"]["name"] == "context-vault"
        assert ps_sub["project"]["is_auto"] is True
        assert ps_sub["project"]["match_kind"] == "auto_repo"
        assert ps_sub["project"]["active_memories_count"] == 1

        # 1c. 代码仓库内借壳处理外部 .docx：依然跳过项目注入并标记 skipped_outside_workspace
        tx_ext = _write_jsonl(tmp_path / "tx_ext_in_repo.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "@[d:\\wx_files\\temp\\thesis.docx] 帮我看格式"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "已修复目录格式", "input_tokens": 160000, "cache_read_tokens": 0},
        ])
        code_ext, res_ext = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-repo-ext",
                "workspace_paths": [str(repo_dir)],
                "transcript_path": str(tx_ext),
                "trigger_type": "cold",
                "context_tokens": 160000,
                "idle_minutes": 90.0,
                "sync_before_handoff": False,
            },
        )
        assert code_ext == 200 and res_ext["mode"] == "session_fallback"
        assert res_ext["skipped_outside_workspace"] is True
        assert "核心引擎必须零第三方依赖" not in res_ext["handoff_markdown"]

        # 2. 非仓库普通目录：保持 session_fallback 不串记忆，但透传 auto_candidate 供卡片提示建档
        tx_doc = _write_jsonl(tmp_path / "tx_doc.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "帮我改摘要"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "已润色摘要", "input_tokens": 150000, "cache_read_tokens": 0},
        ])
        code_doc, res_doc = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-doc-new",
                "workspace_paths": [str(doc_dir)],
                "transcript_path": str(tx_doc),
                "trigger_type": "cold",
                "context_tokens": 150000,
                "idle_minutes": 95.0,
                "sync_before_handoff": False,
            },
        )
        assert code_doc == 200 and res_doc["mode"] == "session_fallback"
        assert res_doc["project_id"] is None and res_doc["skipped_outside_workspace"] is False
        assert "匿名投稿禁止挂 arXiv" not in res_doc["handoff_markdown"]
        assert res_doc["auto_candidate"] is not None
        assert res_doc["auto_candidate"]["name"] == "COLING"
        assert res_doc["auto_candidate"]["has_history"] is True
        assert res_doc["auto_candidate"]["is_code_repo"] is False
        assert res_doc["auto_candidate"]["active_memories_count"] == 1

        # 3. default-workspace 杂烩目录：即便存在 .git 也绝不命中且无 auto_candidate
        code_dw, res_dw = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-dw-new",
                "workspace_paths": [str(generic_ws)],
                "transcript_path": str(tx_doc),
                "trigger_type": "cold",
                "context_tokens": 150000,
                "idle_minutes": 95.0,
                "sync_before_handoff": False,
            },
        )
        assert code_dw == 200 and res_dw["mode"] == "session_fallback"
        assert res_dw["project_id"] is None and res_dw["auto_candidate"] is None
        assert "杂烩目录测试记忆绝不可串注" not in res_dw["handoff_markdown"]

        # 4. 交接卡片与首轮自动注入文案校验
        card_repo = hook_pre._build_handoff_card(
            {
                "newConversationId": "nc-repo",
                "newTitle": "续接",
                "mode": "project_handoff",
                "projectName": "context-vault",
                "projectIsAuto": True,
                "projectMatchKind": "auto_repo",
                "summaryStats": {"memories": 6, "open_tasks": 1, "blockers": 0},
                "ingested": True,
                "oldSessionAction": "keep",
            },
            idle_min=110.0,
            context_tokens=252000,
        )
        assert "已自动命中代码仓库：**context-vault**" in card_repo

        card_cand = hook_pre._build_handoff_card(
            {
                "newConversationId": "nc-doc",
                "newTitle": "续接",
                "mode": "session_fallback",
                "autoCandidate": {"name": "COLING", "session_count": 85, "active_memories_count": 12, "has_history": True},
                "ingested": True,
                "oldSessionAction": "keep",
            },
            idle_min=95.0,
            context_tokens=150000,
        )
        assert "检测到目录 **COLING**" in card_cand and "一键建档" in card_cand

        card_ext = hook_pre._build_handoff_card(
            {
                "newConversationId": "nc-ext",
                "newTitle": "续接",
                "mode": "session_fallback",
                "skippedOutsideWorkspace": True,
                "ingested": True,
                "oldSessionAction": "keep",
            },
            idle_min=90.0,
            context_tokens=160000,
        )
        assert "主要操作工作区外部文件" in card_ext

        _, inj_md = hook_pre._build_first_turn_injection(
            {
                "mode": "project_handoff",
                "projectName": "context-vault",
                "projectIsAuto": True,
                "projectMatchKind": "auto_repo",
                "summaryStats": {"memories": 6, "open_tasks": 0, "blockers": 0},
                "handoffMarkdown": "# body",
            },
            "继续",
        )
        assert "代码仓库 **context-vault**" in inj_md
    finally:
        srv.shutdown()
        srv.server_close()
        idx._close()


def test_antigravity_native_project_registry_matching(tmp_path: Path, monkeypatch):
    """直接读取 ~/.gemini/config/projects/*.json 与 agy_project_id：覆盖非 git 论文项目、重命名项目、outside-of-project 拦截与借壳防护。"""
    fake_home = tmp_path / "home"
    proj_cfg_dir = fake_home / ".gemini" / "config" / "projects"
    proj_cfg_dir.mkdir(parents=True)
    monkeypatch.setattr(cv, "HOME", fake_home)
    monkeypatch.setenv("CV_TRANSCRIPT_ALLOW_DIRS", str(tmp_path))

    paper_dir = tmp_path / "论文项目"
    paper_dir.mkdir()
    isoda_dir = tmp_path / "test"
    isoda_dir.mkdir()
    new_empty_dir = tmp_path / "brand-new-agy"
    new_empty_dir.mkdir()

    def _to_file_uri(p: Path) -> str:
        return p.resolve().as_uri()

    # 1) 无 .git 的中文论文项目
    paper_pid = "a7556f86-6a39-42fa-98ac-e47f62dba538"
    (proj_cfg_dir / f"{paper_pid}.json").write_text(json.dumps({
        "id": paper_pid,
        "name": "论文项目",
        "projectResources": {"resources": [{"folderUri": _to_file_uri(paper_dir)}]},
        "isWorkspaceOnly": False,
    }, ensure_ascii=False), encoding="utf-8")

    # 2) 目录名与项目名不同的重命名项目（目录 test -> 项目名 IsoDA）
    isoda_pid = "decfbe4b-a07b-4bcb-b654-3c48878ec1ba"
    (proj_cfg_dir / f"{isoda_pid}.json").write_text(json.dumps({
        "id": isoda_pid,
        "name": "IsoDA",
        "projectResources": {"resources": [{"folderUri": _to_file_uri(isoda_dir)}]},
        "isWorkspaceOnly": False,
    }, ensure_ascii=False), encoding="utf-8")

    # 3) 尚无历史快照的新建 Antigravity 项目
    new_pid = "11111111-2222-3333-4444-555555555555"
    (proj_cfg_dir / f"{new_pid}.json").write_text(json.dumps({
        "id": new_pid,
        "name": "BrandNewAgy",
        "projectResources": {"resources": [{"folderUri": _to_file_uri(new_empty_dir)}]},
        "isWorkspaceOnly": False,
    }, ensure_ascii=False), encoding="utf-8")

    # 4) 内置 sidecar 项（必须被过滤）
    (proj_cfg_dir / "6bf4ee29-0000-0000-0000-000000000000.json").write_text(json.dumps({
        "id": "6bf4ee29-0000-0000-0000-000000000000",
        "name": "context-vault-agy/bridge",
        "projectResources": {},
        "sidecar": {"sidecarId": "context-vault-agy/bridge"},
    }, ensure_ascii=False), encoding="utf-8")

    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    conn = cv.db(vault_dir)
    conn.executescript(cv.SCHEMA)
    cv_memory.ensure_memory_schema(conn)
    conn.execute(
        "INSERT INTO snapshots (id, created_at, agent, source_format, session_ref, cwd, path, completeness) "
        "VALUES ('cv_p1', '2026-12-30T10:00:00+08:00', 'antigravity', 'antigravity-db', 's-p1', ?, 'p1.json', 'full')",
        (str(paper_dir),),
    )
    conn.execute(
        "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status) "
        "VALUES ('2026-12-30T10:05:00+08:00', 'cv_p1', 'constraint', '盲审稿不得出现导师与学校名称', '论文项目', 'active')",
    )
    conn.execute(
        "INSERT INTO snapshots (id, created_at, agent, source_format, session_ref, cwd, path, completeness) "
        "VALUES ('cv_i1', '2026-12-30T11:00:00+08:00', 'antigravity', 'antigravity-db', 's-i1', ?, 'i1.json', 'full')",
        (str(isoda_dir),),
    )
    conn.execute(
        "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status) "
        "VALUES ('2026-12-30T11:05:00+08:00', 'cv_i1', 'constraint', 'IsoDA 基准必须固定随机种子 42', 'test', 'active')",
    )
    conn.commit()
    conn.close()

    srv, idx = cv_server.build_vault_server(vault_dir, 0, strict_port=True)
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        tx_paper = _write_jsonl(tmp_path / "tx_paper.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "帮我检查第三章致谢部分合规性"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "正在核对盲审规范", "input_tokens": 160000, "cache_read_tokens": 0},
        ])
        # A. 无 .git 的论文项目通过 Antigravity 注册表自动命中
        code, res_p = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-paper-1",
                "workspace_paths": [str(paper_dir)],
                "transcript_path": str(tx_paper),
                "trigger_type": "cold",
                "context_tokens": 160000,
                "idle_minutes": 90.0,
                "sync_before_handoff": False,
            },
        )
        assert code == 200 and res_p["mode"] == "project_handoff"
        assert res_p["project_name"] == "论文项目"
        assert res_p["project_match_kind"] == "antigravity_project"
        assert res_p["project_is_auto"] is True
        assert res_p["summary_stats"]["memories"] == 1
        assert "盲审稿不得出现导师与学校名称" in res_p["handoff_markdown"]

        # B. 重命名项目 IsoDA（目录 test）：按 agy_project_id 精确命中，展示名为 IsoDA，记忆来自 test
        code_i, res_i = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-isoda-1",
                "agy_project_id": isoda_pid,
                "workspace_paths": [str(isoda_dir)],
                "transcript_path": str(tx_paper),
                "trigger_type": "cold",
                "context_tokens": 160000,
                "idle_minutes": 90.0,
                "sync_before_handoff": False,
            },
        )
        assert code_i == 200 and res_i["mode"] == "project_handoff"
        assert res_i["project_name"] == "IsoDA"
        assert res_i["project_match_kind"] == "antigravity_project"
        assert res_i["summary_stats"]["memories"] == 1
        assert "IsoDA 基准必须固定随机种子 42" in res_i["handoff_markdown"]

        code_ps, ps_i = _http_json(f"{url}/agy/pane-state?cwd={urllib.parse.quote(str(isoda_dir))}")
        assert code_ps == 200 and ps_i["project"] is not None
        assert ps_i["project"]["name"] == "IsoDA"
        assert ps_i["project"]["match_kind"] == "antigravity_project"
        assert ps_i["project"]["active_memories_count"] == 1

        # C. 尚无历史快照的新建 Antigravity 项目：pane-state 正常展示且不抛错
        code_new, ps_new = _http_json(f"{url}/agy/pane-state?cwd={urllib.parse.quote(str(new_empty_dir))}")
        assert code_new == 200 and ps_new["project"] is not None
        assert ps_new["project"]["name"] == "BrandNewAgy"
        assert ps_new["project"]["match_kind"] == "antigravity_project"

        # D. outside-of-project 显式项目外自由对话：即使目录相同也拦截不套项目
        code_out, res_out = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-free-1",
                "agy_project_id": "outside-of-project",
                "workspace_paths": [str(paper_dir)],
                "transcript_path": str(tx_paper),
                "trigger_type": "cold",
                "context_tokens": 160000,
                "idle_minutes": 90.0,
                "sync_before_handoff": False,
            },
        )
        assert code_out == 200 and res_out["mode"] == "session_fallback"
        assert res_out["project_id"] is None and res_out["auto_candidate"] is None
        assert "盲审稿不得出现导师与学校名称" not in res_out["handoff_markdown"]

        # E. Antigravity 项目下借壳处理外部目录文档：依然跳过项目记忆注入
        tx_ext = _write_jsonl(tmp_path / "tx_agy_ext.jsonl", [
            {"step_index": 0, "type": "USER_INPUT", "content": "@[d:\\wx_files\\temp\\other.docx] 改格式"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "已改完", "input_tokens": 150000, "cache_read_tokens": 0},
        ])
        code_e, res_e = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": "sess-paper-ext",
                "agy_project_id": paper_pid,
                "workspace_paths": [str(paper_dir)],
                "transcript_path": str(tx_ext),
                "trigger_type": "cold",
                "context_tokens": 150000,
                "idle_minutes": 90.0,
                "sync_before_handoff": False,
            },
        )
        assert code_e == 200 and res_e["mode"] == "session_fallback"
        assert res_e["skipped_outside_workspace"] is True
        assert "盲审稿不得出现导师与学校名称" not in res_e["handoff_markdown"]

        # F. 卡片与首轮注入文案校验
        card = hook_pre._build_handoff_card(
            {
                "newConversationId": "nc-agy",
                "newTitle": "续接",
                "mode": "project_handoff",
                "projectName": "IsoDA",
                "projectIsAuto": True,
                "projectMatchKind": "antigravity_project",
                "summaryStats": {"memories": 1, "open_tasks": 0, "blockers": 0},
                "ingested": True,
                "oldSessionAction": "keep",
            },
            idle_min=90.0,
            context_tokens=160000,
        )
        assert "已命中 Antigravity 项目：**IsoDA**" in card
        _, inj_md = hook_pre._build_first_turn_injection(
            {
                "mode": "project_handoff",
                "projectName": "IsoDA",
                "projectIsAuto": True,
                "projectMatchKind": "antigravity_project",
                "summaryStats": {"memories": 1, "open_tasks": 0, "blockers": 0},
                "handoffMarkdown": "# body",
            },
            "继续",
        )
        assert "Antigravity 项目 **IsoDA**" in inj_md
    finally:
        srv.shutdown()
        srv.server_close()
        idx._close()


import urllib.parse  # noqa: E402
