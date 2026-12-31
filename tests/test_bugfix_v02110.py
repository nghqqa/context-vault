"""v0.21.10 全面 Bug 修复回归测试（覆盖 P0/P1/P2 共 13 项修复）。"""
from __future__ import annotations

import csv
import io
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "desktop"))
sys.path.insert(0, str(ROOT / "plugins" / "context-vault-agy" / "src"))

import account as agy_account
import cv
import cv_ledger
import cv_ledger_collect
import cv_migrate_core
import cv_ops
import cv_server_assets
import cv_server_common
import cv_server_migrate
import cv_skills_core
import cv_skills_store
import hook_pre as agy_hook_pre
import mcp_server
import transcript as agy_transcript


def test_price_for_handles_uppercase_exact_and_wildcard(tmp_path):
    """#1: price_for 遇到自定义价目中的大写精确键/通配键不再抛 KeyError 且正确命中。"""
    p = tmp_path / "pricing.json"
    p.write_text(json.dumps({
        "Claude-Opus-4*": {"input": 15.0, "output": 75.0},
        "Gemini-Custom-Exact": {"input": 2.0, "output": 8.0},
    }), encoding="utf-8")
    pricing = cv_ledger.load_pricing(tmp_path)
    rule1, pat1 = cv_ledger.price_for(pricing, "claude-opus-4-2026")
    assert rule1 and rule1["input"] == 15.0 and pat1 == "claude-opus-4*"
    rule2, pat2 = cv_ledger.price_for(pricing, "gemini-custom-exact")
    assert rule2 and rule2["input"] == 2.0 and pat2 == "gemini-custom-exact"

    # 直接传未规范化的大写 dict 也绝不抛 KeyError
    raw_dict = {"GPT-5-Special*": {"input": 3.0, "output": 9.0}, "MyModel": {"input": 1.0, "output": 2.0}}
    r3, p3 = cv_ledger.price_for(raw_dict, "gpt-5-special-preview")
    assert r3 == {"input": 3.0, "output": 9.0} and p3 == "gpt-5-special*"
    r4, p4 = cv_ledger.price_for(raw_dict, "mymodel")
    assert r4 == {"input": 1.0, "output": 2.0} and p4 == "mymodel"
    # 新收录的 Antigravity/Codex 模型能命中内置表
    assert cv_ledger.price_for(cv_ledger.DEFAULT_PRICING, "gemini-helium-xhigh")[0] is not None
    assert cv_ledger.price_for(cv_ledger.DEFAULT_PRICING, "gemini-pro-orchestrator")[0] is not None
    assert cv_ledger.price_for(cv_ledger.DEFAULT_PRICING, "gemini-flash-worker-agy")[0] is not None
    assert cv_ledger.price_for(cv_ledger.DEFAULT_PRICING, "codex-auto-review")[0] is not None


def test_fmt_eta_handles_naive_iso_without_typeerror():
    """#2: _fmt_eta 遇到无时区偏移的 naive ISO 字符串不再抛 TypeError。"""
    res = cv_ledger._fmt_eta("2099-12-31T18:00:00")
    assert isinstance(res, str) and ("天后" in res or "小时" in res)
    assert cv_ledger._fmt_eta("2020-01-01T00:00:00") == "已恢复"


def test_ledger_csv_export_by_day_and_all_window_consistency(tmp_path):
    """#3 & #7: 默认窗口 CSV by_day 细项列非零，window=all 算真实 cache_save_est_usd 且不触发写 DDL；usd 账号 pct_of_peak/share 单位一致。"""
    vault = tmp_path / "vault"
    vault.mkdir()
    now = time.time()
    conn = cv.db(vault)
    try:
        cv_ledger.ensure_schema(conn)
        conn.execute(
            "INSERT INTO usage_events(event_key, source, client, account, model, project, occurred_at,"
            " tokens_in, tokens_out, reasoning_tokens, cache_read, cache_write, cost_est_usd, is_estimated, price_known, raw)"
            " VALUES('k1', 'claude', 'claude-code', 'acct_usd', 'claude-sonnet-4', '/repo/demo', ?, 10000, 2000, 500, 50000, 1000, 0.5, 0, 1, '{}')",
            (now - 60,),
        )
        conn.commit()
    finally:
        conn.close()

    (vault / "accounts.json").write_text(json.dumps({
        "profiles": [{"name": "acct_usd", "window_5h": {"usd": 20.0}}]
    }), encoding="utf-8")

    # 1) 默认 30d CSV 导出 by_day 细项列不再全为 0
    rep30 = cv_ledger.export_ledger_report(vault, fmt="csv", window="30d", now=now)
    rows = list(csv.DictReader(io.StringIO(rep30["content"])))
    day_rows = [r for r in rows if r["section"] == "by_day"]
    assert len(day_rows) == 1
    assert int(day_rows[0]["tokens_in"]) == 10000
    assert int(day_rows[0]["tokens_out"]) == 2000
    assert int(day_rows[0]["reasoning_tokens"]) == 500
    assert int(day_rows[0]["cache_read"]) == 50000
    assert int(day_rows[0]["cache_write"]) == 1000

    # 2) window=all 缓存节省非 0 且与 30d 口径一致
    rep_all = cv_ledger._report_rows_from_all(vault)
    assert rep_all["cache_save_est_usd"] > 0

    # 3) _fiveh_accounts 美元账号 pct_of_peak == 1.0，share == 1.0（不再用 0.5 / 63000 ≈ 0）
    pl = cv_ledger.usage_payload(vault, window="5h", now=now)
    accts = pl["fiveh"]["accounts"]
    assert len(accts) == 1
    assert accts[0]["weight"] == "usd"
    assert accts[0]["pct_of_peak"] == 1.0
    assert accts[0]["share"] == 1.0


def test_agv_base_state_and_claude_dsh_upsert(tmp_path):
    """#4 & #5: _agv_base_state 能查到 SHA-1 event_key 的 base 事件；Claude/DSH 事件含 upsert=True 允许流式刷新。"""
    vault = tmp_path / "vault"
    vault.mkdir()
    conn = cv.db(vault)
    try:
        cv_ledger.ensure_schema(conn)
        key = cv_ledger._sha("agv|conv123|base")
        conn.execute(
            "INSERT INTO usage_events(event_key, source, client, account, model, project, session_ref, occurred_at,"
            " tokens_in, tokens_out, reasoning_tokens, cache_read, cache_write, cost_est_usd, is_estimated, price_known, raw)"
            " VALUES(?, 'antigravity', 'antigravity', 'antigravity', 'antigravity (估算)', '', 'conv123', 1700000000,"
            " 250, 0, 0, 0, 0, 0.0, 1, 0, ?)",
            (key, json.dumps({"step_idx": "base", "estimate_basis": "blob_bytes/4"})),
        )
        conn.commit()
        st = cv_ledger_collect._agv_base_state(conn)
        assert "conv123" in st and st["conv123"]["base_bytes"] == 1000
    finally:
        conn.close()

    # Claude collector sets upsert=True
    cdir = tmp_path / "claude" / "proj"
    cdir.mkdir(parents=True)
    f = cdir / "s1.jsonl"
    f.write_text(json.dumps({
        "type": "assistant", "sessionId": "s1", "timestamp": "2026-12-30T10:00:00Z", "cwd": "/repo",
        "message": {"id": "m1", "model": "claude-sonnet-4", "usage": {"input_tokens": 100, "output_tokens": 50}},
    }) + "\n", encoding="utf-8")
    evs, _ = cv_ledger_collect.collect_claude(base_dir=tmp_path / "claude")
    assert len(evs) == 1 and evs[0].get("upsert") is True


def test_mcp_dispatch_handles_null_limit_gracefully(tmp_path, monkeypatch):
    """#6: 6 个核心 MCP 工具传入 limit=None 不再抛 TypeError/ValueError。"""
    vault = tmp_path / "vault"
    vault.mkdir()
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    conn.close()
    monkeypatch.setattr(mcp_server, "_svc_skip", lambda: True)

    for tool, args in (
        ("vault_search", {"query": "hello", "limit": None}),
        ("vault_context", {"query": "hello", "limit": None}),
        ("vault_recent", {"limit": None}),
        ("vault_remember", {"query": "hello", "limit": None}),
        ("vault_project_list", {"limit": None}),
        ("vault_task_list", {"limit": None, "budget_tokens": None}),
    ):
        out = mcp_server.dispatch(tool, args, vault)
        assert isinstance(out, str)


def test_blocks_to_zcode_preserves_tool_args_and_parallel_results():
    """#8: blocks_to_zcode 保留 tool_call 参数且支持并行多工具调用的 tool_result 精确挂载。"""
    env = {
        "capture": {"agent": "codex", "cwd": "/repo", "session_ref": "s1"},
        "created_at": "2026-12-30T10:00:00+08:00",
        "conversation": [
            {"type": "text", "role": "user", "content": "查两个文件"},
            {"type": "tool_call", "call_id": "c1", "name": "read_file", "arguments": {"path": "a.py"}},
            {"type": "tool_call", "call_id": "c2", "name": "read_file", "arguments": {"path": "b.py"}},
            {"type": "tool_result", "call_id": "c1", "content": "content_a", "is_error": False},
            {"type": "tool_result", "call_id": "c2", "content": "content_b", "is_error": False},
        ],
    }
    res = cv_migrate_core.blocks_to_zcode(env, False)
    tool_parts = [p["data"] for p in res["parts"] if p["data"].get("type") == "tool"]
    assert len(tool_parts) == 2
    by_cid = {tp["callID"]: tp["state"] for tp in tool_parts}
    assert by_cid["c1"]["input"] == {"path": "a.py"}
    assert by_cid["c1"]["output"] == "content_a"
    assert by_cid["c2"]["input"] == {"path": "b.py"}
    assert by_cid["c2"]["output"] == "content_b"


def test_skills_unicode_slug_frontmatter_and_prune_disabled(tmp_path, monkeypatch):
    """#9 & #10: 支持中文 Skill 目录名、normalize 保留扩展字段、adopt 预演与实盘一致、sync prune_disabled 只清已纳管停用副本。"""
    # 1) 中文 slug 合法，路径穿越仍拒绝
    assert cv_skills_core._validate_skill_slug("周报助手") == "周报助手"
    assert cv_skills_core._validate_skill_slug("my skill") == "my skill"
    with pytest.raises(ValueError):
        cv_skills_core._validate_skill_slug("../evil")
    with pytest.raises(ValueError):
        cv_skills_core._validate_skill_slug("a/b")

    # 2) normalize_skill_md 保留 allowed-tools / model / metadata 扩展字段
    raw_md = (
        "---\n"
        "name: My_Upper_Skill\n"
        "description: Demo\n"
        "allowed-tools:\n"
        "  - Read\n"
        "  - Bash\n"
        "model: sonnet\n"
        "metadata:\n"
        "  owner: team\n"
        "---\n\nBody text.\n"
    )
    new_md, rewrites = cv_skills_core.normalize_skill_md(raw_md, "my-upper-skill")
    assert rewrites
    assert "name: my-upper-skill" in new_md
    assert "allowed-tools:" in new_md and "  - Read" in new_md
    assert "model: sonnet" in new_md
    assert "metadata:" in new_md and "  owner: team" in new_md

    # 3) adopt dry-run vs apply 一致，且 sync prune_disabled 只移出已纳管停用副本，不删未纳管副本
    fake_home = tmp_path / "home"
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setattr(cv, "HOME", fake_home)
    for ag_dir in (fake_home / ".claude" / "skills", fake_home / ".codex" / "skills"):
        d = ag_dir / "周报助手"
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text("---\nname: 周报助手\ndescription: test\n---\nhello\n", encoding="utf-8")
    # 在 claude 放一个未纳管 skill
    unmanaged = fake_home / ".claude" / "skills" / "unmanaged-local"
    unmanaged.mkdir(parents=True)
    (unmanaged / "SKILL.md").write_text("---\nname: unmanaged-local\ndescription: local\n---\nhi\n", encoding="utf-8")

    dry = cv_skills_store.adopt_skills_api(vault, source="all", selected=["周报助手"], apply=False)
    assert dry["counts"]["adopted"] == 1
    assert dry["counts"]["identical"] == 1
    assert dry["counts"]["skipped_conflict"] == 0

    app = cv_skills_store.adopt_skills_api(vault, source="all", selected=["周报助手"], apply=True)
    assert app["counts"]["adopted"] == 1
    assert app["counts"]["identical"] == 1

    # 停用 claude 的「周报助手」并用 prune_disabled=True 同步
    cv_skills_store.toggle_manifest_skill_api(vault, slug="周报助手", harness="claude", enabled=False)
    sres = cv_skills_store.sync_skills_api(vault, harness="claude", prune_disabled=True, apply=True)
    assert sres["counts"]["pruned"] == 1
    assert not (fake_home / ".claude" / "skills" / "周报助手").exists()
    assert unmanaged.exists(), "prune_disabled 绝不可误删未纳管 Skill"


def test_agy_plugin_account_key_and_file_uri_decoding():
    """#11: normalize_account_key 识别 accountKey；file:// URI 正确保留 POSIX 根斜杠并 URL 解码。"""
    assert agy_account.normalize_account_key({"ok": True, "accountKey": "Alice@Example.com", "authStatus": {}}) == "alice@example.com"

    paths_hook = agy_hook_pre._extract_inp_attachments({
        "attachments": [
            "file:///Users/alice/My%20Docs/.user_uploaded/pic.png",
            "file:///C:/Users/My%20User/.user_uploaded/%E6%B5%8B%E8%AF%95.png",
        ]
    })
    assert "/Users/alice/My Docs/.user_uploaded/pic.png" in paths_hook
    assert "C:/Users/My User/.user_uploaded/测试.png" in paths_hook

    _, tx_paths, _ = agy_transcript._extract_user_media({
        "attachments": [
            "file:///Users/alice/My%20Docs/.user_uploaded/pic.png",
            "file:///C:/Users/My%20User/.user_uploaded/%E6%B5%8B%E8%AF%95.png",
        ]
    })
    assert "/Users/alice/My Docs/.user_uploaded/pic.png" in tx_paths
    assert "C:/Users/My User/.user_uploaded/测试.png" in tx_paths


def test_server_negative_limit_clamped_and_corrupt_ledger_raw_safe(tmp_path):
    """#12 & #13: /search 负 limit 钳制、compute_ledger 坏 raw JSON 不 500、backfill_clean_summary_titles 批量去污。"""
    vault = tmp_path / "vault"
    (vault / "snapshots").mkdir(parents=True)
    conn = cv.db(vault)
    try:
        conn.executescript(cv.SCHEMA)
        conn.execute(
            "INSERT INTO ledger_events(source, occurred_at, kind, tokens_saved, cost_usd, raw)"
            " VALUES('headroom-lifetime', '2026-12-30', 'summary', 100, 0.1, 'not-valid-json')"
        )
        snap_p = vault / "snapshots" / "cv_polluted1.json"
        snap_p.write_text(json.dumps({
            "capture": {"agent": "antigravity", "cwd": "/repo", "originator": "antigravity"},
            "conversation": [
                {"type": "text", "role": "user", "content": "以下是来自 Context Vault 的自动续接交接包\n请直接回应用户本轮最新请求：\n修复登录页按钮错位"}
            ],
        }, ensure_ascii=False), encoding="utf-8")
        conn.execute(
            "INSERT INTO snapshots(id, created_at, agent, source_format, path, summary_title)"
            " VALUES('cv_polluted1', '2026-12-30T10:00:00+08:00', 'antigravity', 'antigravity-db', ?, ?)",
            (str(snap_p), "以下是来自 Context Vault 的自动续接交接包 # 会话续接摘要"),
        )
        conn.commit()
        n = cv_ops.backfill_clean_summary_titles(conn, vault)
        assert n == 1
        got = conn.execute("SELECT summary_title FROM snapshots WHERE id='cv_polluted1'").fetchone()[0]
        assert "修复登录页按钮错位" in got
        assert "自动续接交接包" not in got
    finally:
        conn.close()

    # compute_ledger 坏 raw 不崩
    ctx = cv_server_common._ServerCtx(vault, None, "tok", cv_ledger, lambda: {})
    data = ctx.compute_ledger()
    assert data["lifetime"]["tokens_saved"] == 100

    # _get_search limit=-1 被钳制为 1 而非负切片
    got_lim = {}
    class FakeIdx:
        def rebuild(self): pass
        def search(self, q, lim, **kw):
            got_lim["lim"] = lim
            return {"query": q, "terms": [q], "total": 0, "hits": []}
    class FakeH:
        def _json(self, payload, code=200):
            got_lim["code"] = code
    cv_server_assets._get_search(FakeH(), SimpleNamespace(vault=vault, idx=FakeIdx()), {"q": "abc", "limit": "-1"})
    assert got_lim["lim"] == 1 and got_lim["code"] == 200


def test_agy_config_migration_empty_handoff_and_vault_retry(tmp_path):
    """插件补充修复: 旧默认 45m/100K/200K 自动迁移至 60m/120K/260K、CreateConversation 空 prompt 省略、Vault 瞬断 1 次重试。"""
    import config as agy_config
    import ls_client as agy_ls
    import sidecar_server as agy_sidecar
    import sidecar_ui as agy_ui

    # 1) 旧默认自动迁移且不覆盖自定义值
    dd1 = tmp_path / "legacy_cfg"
    dd1.mkdir()
    (dd1 / "config.json").write_text(json.dumps({
        "coldIdleMinutes": 45.0, "coldMinContextK": 100, "hotMaxContextK": 200
    }), encoding="utf-8")
    c1 = agy_config.load_config(dd1)
    assert c1["coldIdleMinutes"] == 60.0 and c1["coldMinContextK"] == 120 and c1["hotMaxContextK"] == 260
    assert json.loads((dd1 / "config.json").read_text(encoding="utf-8"))["coldIdleMinutes"] == 60.0

    dd2 = tmp_path / "custom_cfg"
    dd2.mkdir()
    (dd2 / "config.json").write_text(json.dumps({
        "coldIdleMinutes": 30.0, "coldMinContextK": 80, "hotMaxContextK": 180
    }), encoding="utf-8")
    c2 = agy_config.load_config(dd2)
    assert c2["coldIdleMinutes"] == 30.0 and c2["coldMinContextK"] == 80

    # 2) LSClient.create_conversation(initial_prompt="") 省略 prompt 字段
    captured = {}
    class DummyLS(agy_ls.LSClient):
        def _call(self, service, method, body=None, *, timeout=None):
            captured["method"] = method
            captured["body"] = dict(body or {})
            return {"conversation": {"id": "new-empty-1"}}
    ls = DummyLS("127.0.0.1:9999", "tok")
    ls.create_conversation(initial_prompt="", title="Empty Test")
    assert captured["method"] == "CreateConversation"
    assert "prompt" not in captured["body"]

    # 3) SidecarContext.execute_handoff 支持 emptyConversation + Vault 瞬断重试 1 次
    calls = {"n": 0}
    class FlakyVault:
        def auto_handoff(self, payload, timeout=12.0):
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError("[WinError 10061] 由于目标计算机积极拒绝，无法连接。")
            return {"ok": True, "ingested": True, "mode": "session_fallback", "continuation_prompt": "HANDOFF_BODY"}

    ctx = agy_sidecar.SidecarContext(data_dir=tmp_path / "sc", ls_client=ls, vault_client=FlakyVault())
    res = ctx.execute_handoff({"conversationId": "c-old", "triggerType": "hot_confirmed", "emptyConversation": True})
    assert calls["n"] == 2
    assert res["ok"] is True and res["emptyConversation"] is True
    assert res["continuationPrompt"] == "HANDOFF_BODY"
    assert "prompt" not in captured["body"]

    # 4) sidecar_ui 渲染无未转义花括号且含新按钮
    html = agy_ui.render_aux_pane_html()
    assert "handoffEmptyBtn" in html and "{{" not in html and "}}" not in html

