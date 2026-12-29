"""mcp_server 测试: stdio JSON-RPC 分发 + 冷热双路径等价 (铁律: 常驻只是加速, 不是依赖)。

运行: python -m pytest tests/ -v
隔离: SVC_BASE 指向不可达端口强制冷回退; 热路径用随机端口的临时 serve 实例。
"""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import cv  # noqa: E402
import cv_core  # noqa: E402
import mcp_server  # noqa: E402

EXPECTED_MCP_TOOLS = frozenset({
    "vault_search",
    "vault_context",
    "vault_recent",
    "vault_snapshot",
    "vault_remember",
    "vault_memorize",
    "vault_handoff",
    "vault_stats",
    "vault_evidence",
    "vault_project_list",
    "vault_resume",
    "vault_task_list",
    "vault_task_create",
    "vault_task_update",
    "vault_work_report",
})


def mk_vault(tmp_path: Path):
    """最小可搜 vault: 1 个含 'hello vault' 的快照。返回 (vault, sid)。"""
    vault = tmp_path / "vault"
    (vault / "snapshots").mkdir(parents=True)
    env = cv.build_envelope({"capture": {"agent": "codex", "cwd": "D:\\proj"},
                             "conversation": [{"type": "text", "role": "user",
                                               "content": "hello vault"}],
                             "stats": cv.zero_stats()})
    sid = cv.snapshot_id(env)
    cv.atomic_write_text(vault / "snapshots" / f"{sid}.json", json.dumps(env, ensure_ascii=False))
    return vault, sid


def test_mcp_rpc_dispatch(tmp_path, monkeypatch):
    """initialize / tools/list / tools/call 全走本地冷路径 (SVC_BASE 不可达)。"""
    vault, sid = mk_vault(tmp_path)
    monkeypatch.setattr(mcp_server, "SVC_BASE", "http://127.0.0.1:1")  # 不可达 → 回退文件扫描

    r = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, vault)
    assert r["result"]["serverInfo"]["name"] == "context-vault"

    tools = mcp_server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                              vault)["result"]["tools"]
    assert len(tools) == 15 and {t["name"] for t in tools} == EXPECTED_MCP_TOOLS

    call = lambda name, **kw: mcp_server.handle(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": name, "arguments": kw}}, vault)["result"]["content"][0]["text"]

    out = call("vault_search", query="hello vault")
    assert sid in out and "命中 1 个快照" in out
    out = call("vault_recent", limit=5)
    assert sid in out
    out = call("vault_stats")
    assert "账本为空" in out  # 空 vault 的诚实回退
    out = call("vault_snapshot", id=sid)
    assert "codex" in out and "hello vault" in out
    # 未知方法报 -32601; 未知工具按 MCP 规范返回 isError 而非炸 server
    assert mcp_server.handle({"jsonrpc": "2.0", "id": 4, "method": "nope"}, vault)["error"]["code"] == -32601
    err = mcp_server.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                             "params": {"name": "nope_tool", "arguments": {}}}, vault)["result"]
    assert err["isError"] is True


def test_mcp_hot_cold_equivalence(tmp_path, monkeypatch):
    """铁律验证: 热索引 (via serve) 与冷回退 (文件扫描) 的搜索结果一致。"""
    vault, sid = mk_vault(tmp_path)
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    conn.commit()
    srv, _ = cv.build_vault_server(vault, 0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(mcp_server, "SVC_BASE", f"http://127.0.0.1:{port}")
        hot = mcp_server.dispatch("vault_search", {"query": "hello vault"}, vault)
        hot_recent = mcp_server.dispatch("vault_recent", {"limit": 5}, vault)
    finally:
        srv.shutdown()
        srv.server_close()
    monkeypatch.setattr(mcp_server, "SVC_BASE", "http://127.0.0.1:1")
    cold = mcp_server.dispatch("vault_search", {"query": "hello vault"}, vault)
    cold_recent = mcp_server.dispatch("vault_recent", {"limit": 5}, vault)
    assert "via 热索引" in hot and "via 热索引" not in cold   # 两条路径确实各自命中
    assert sid in hot and sid in cold
    assert "命中 1 个快照" in hot and "命中 1 个快照" in cold
    assert sid in hot_recent and sid in cold_recent


def test_mcp_hot_cold_equivalence_cjk(tmp_path, monkeypatch):
    """回归 (2026-11-02 审查 #7): 冷回退曾按整段查询子串匹配, 中文 query 在冷热两侧
    命中的快照集合不同 — 库里只有"数据库迁移"时, 搜"数据库备份"热命中 (bigram) /
    冷未命中 (整段子串)。两侧现共用 cv.tokenize + cv.score_blocks, 命中集必须一致。"""
    vault, _ = mk_vault(tmp_path)
    env2 = cv.build_envelope({"capture": {"agent": "codex", "cwd": "D:\\proj"},
                              "conversation": [{"type": "text", "role": "user",
                                                "content": "数据库迁移的回滚方案"}],
                              "stats": cv.zero_stats()})
    sid2 = cv.snapshot_id(env2)
    cv.atomic_write_text(vault / "snapshots" / f"{sid2}.json",
                         json.dumps(env2, ensure_ascii=False))
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    conn.commit()
    srv, _ = cv.build_vault_server(vault, 0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(mcp_server, "SVC_BASE", f"http://127.0.0.1:{port}")
        hot_hit = mcp_server.dispatch("vault_search", {"query": "数据库备份"}, vault)
        hot_miss = mcp_server.dispatch("vault_search", {"query": "联邦学习调度"}, vault)
    finally:
        srv.shutdown()
        srv.server_close()
    monkeypatch.setattr(mcp_server, "SVC_BASE", "http://127.0.0.1:1")
    cold_hit = mcp_server.dispatch("vault_search", {"query": "数据库备份"}, vault)
    cold_miss = mcp_server.dispatch("vault_search", {"query": "联邦学习调度"}, vault)
    assert sid2 in hot_hit and sid2 in cold_hit        # bigram 部分重叠 → 两侧同命中
    assert "未命中" in hot_miss and "未命中" in cold_miss  # 无重叠 → 两侧同未命中


def test_short_query_hot_cold_same(tmp_path, monkeypatch):
    """mcp-6 回归: <2 字符 query 热路径不再把参数无效伪装成"未命中", 两侧同口径。"""
    vault, _ = mk_vault(tmp_path)
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    conn.commit()
    srv, _ = cv.build_vault_server(vault, 0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(mcp_server, "SVC_BASE", f"http://127.0.0.1:{port}")
        hot = mcp_server.dispatch("vault_search", {"query": "a"}, vault)
        hot_ctx = mcp_server.dispatch("vault_context", {"query": "a"}, vault)
    finally:
        srv.shutdown()
        srv.server_close()
    monkeypatch.setattr(mcp_server, "SVC_BASE", "http://127.0.0.1:1")
    cold = mcp_server.dispatch("vault_search", {"query": "a"}, vault)
    cold_ctx = mcp_server.dispatch("vault_context", {"query": "a"}, vault)
    assert hot == cold == "查询词太短"
    assert hot_ctx == cold_ctx == "查询词太短"


def test_install_mcp_antigravity(tmp_path, monkeypatch):
    """验证 cv mcp install --client antigravity 对缺失目录、空文件及幂等重复安装的行为。"""
    monkeypatch.setattr(cv, "HOME", tmp_path)
    vault = tmp_path / "vault"

    assert cv._install_mcp_antigravity(vault) == "未找到 ~/.gemini (antigravity 未安装)"

    cfg = tmp_path / ".gemini" / "config" / "mcp_config.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("", encoding="utf-8")  # 复现 0 字节文件

    res1 = cv._install_mcp_antigravity(vault)
    assert res1 == "已写入 ~/.gemini/config/mcp_config.json"
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert "context-vault" in data["mcpServers"]
    entry = data["mcpServers"]["context-vault"]
    assert entry["command"] == "python"
    assert entry["args"][0].endswith("mcp_server.py")
    assert entry["args"][1:] == ["--vault", str(vault.resolve())]

    assert cv._install_mcp_antigravity(vault) == "已安装 (跳过)"


def test_vault_evidence_schema_and_cold_path(tmp_path, monkeypatch):
    """vault_evidence schema 完整、工具描述区分清晰、冷路径可返回带出处证据。"""
    vault, sid = mk_vault(tmp_path)
    monkeypatch.setattr(mcp_server, "SVC_BASE", "http://127.0.0.1:1")
    mcp_server._svc_clear_neg()

    tools = {
        t["name"]: t
        for t in mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, vault)["result"]["tools"]
    }
    assert set(tools.keys()) == EXPECTED_MCP_TOOLS
    ev_tool = tools["vault_evidence"]
    ev_props = ev_tool["inputSchema"]["properties"]
    assert ev_tool["inputSchema"]["required"] == ["query"]
    for prop in ("query", "project", "agent", "since", "limit", "budget_tokens",
                 "include_memories", "include_history", "redact"):
        assert prop in ev_props
    assert ev_props["limit"]["default"] == 8
    assert ev_props["budget_tokens"]["default"] == 2048
    assert ev_props["include_memories"]["default"] is False
    assert ev_props["include_history"]["default"] is False
    assert ev_props["redact"]["default"] is False

    ho_props = tools["vault_handoff"]["inputSchema"]["properties"]
    for prop in ("id", "query", "project", "agent", "since", "limit",
                 "budget_tokens", "include_memories", "redact"):
        assert prop in ho_props
    assert "互斥" in tools["vault_handoff"]["description"]

    resp = mcp_server.handle({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "vault_evidence", "arguments": {"query": "hello vault", "limit": 4}},
    }, vault)["result"]
    assert resp["isError"] is False
    text = resp["content"][0]["text"]
    assert sid in text and "hello vault" in text


def test_vault_evidence_hot_and_stale_route_fallback(tmp_path, monkeypatch):
    """热路径调用 POST /evidence/search; 旧版服务 404 unknown route 静默回退本地且不污染负缓存。"""
    import cv_evidence_service

    vault, sid = mk_vault(tmp_path)
    seen = {}

    def _make_handler(stale: bool):
        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(length).decode("utf-8")
                seen["path"] = self.path
                seen["body"] = json.loads(raw) if raw else {}
                if stale:
                    body = json.dumps({"error": "unknown route", "routes": ["/healthz", "/search"]}).encode("utf-8")
                    self.send_response(404)
                else:
                    body = json.dumps({
                        "query": "hello vault",
                        "scope": {"project": "proj", "agent": "", "since": ""},
                        "total": 1,
                        "total_hits": 1,
                        "budget_tokens": 3000,
                        "estimated_tokens": 12,
                        "sessions_count": 1,
                        "trimmed": False,
                        "results": [{
                            "evidence_id": f"{sid}:b0",
                            "snapshot_id": sid,
                            "session_id": "s1",
                            "project": "D:\\proj",
                            "project_name": "proj",
                            "agent": "codex",
                            "timestamp": "2026-12-01T00:00:00Z",
                            "role": "user",
                            "source_type": "message",
                            "content": "hello vault hot result",
                            "segments": [{"block": 0, "role": "user", "type": "text",
                                          "text": "hello vault hot result", "truncated": False,
                                          "ts": "2026-12-01T00:00:00Z"}],
                            "score": 1.0,
                            "block_start": 0,
                            "block_end": 0,
                            "blocks": [[0, 0]],
                            "token_estimate": 12,
                            "truncated": False,
                            "sources": [{"snapshot_id": sid, "blocks": [[0, 0]], "role": "user"}],
                        }],
                    }).encode("utf-8")
                    self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return _Handler

    called_via_hot = []
    orig_fmt = cv_evidence_service.format_evidence_text

    def spy_fmt(res, *, via_hot=False, redact=False):
        called_via_hot.append((via_hot, redact))
        return orig_fmt(res, via_hot=via_hot, redact=redact)

    monkeypatch.setattr(cv_evidence_service, "format_evidence_text", spy_fmt)

    srv_hot = cv_core.LocalThreadingHTTPServer(("127.0.0.1", 0), _make_handler(stale=False))
    port_hot = srv_hot.server_address[1]
    threading.Thread(target=srv_hot.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(mcp_server, "SVC_BASE", f"http://127.0.0.1:{port_hot}")
        mcp_server._svc_clear_neg()
        out_hot = mcp_server.dispatch("vault_evidence", {
            "query": "hello vault", "project": "proj", "limit": 5,
            "budget_tokens": 3000, "include_memories": True, "redact": True,
        }, vault)
    finally:
        srv_hot.shutdown()
        srv_hot.server_close()

    assert seen["path"] == "/evidence/search"
    assert seen["body"]["project"] == "proj"
    assert seen["body"]["limit"] == 5
    assert seen["body"]["budget_tokens"] == 3000
    assert seen["body"]["include_memories"] is True
    assert called_via_hot[-1] == (True, True)
    assert sid in out_hot

    srv_stale = cv_core.LocalThreadingHTTPServer(("127.0.0.1", 0), _make_handler(stale=True))
    port_stale = srv_stale.server_address[1]
    threading.Thread(target=srv_stale.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(mcp_server, "SVC_BASE", f"http://127.0.0.1:{port_stale}")
        mcp_server._svc_clear_neg()
        out_cold = mcp_server.dispatch("vault_evidence", {"query": "hello vault"}, vault)
        assert mcp_server._svc_skip() is False
    finally:
        srv_stale.shutdown()
        srv_stale.server_close()

    assert called_via_hot[-1] == (False, False)
    assert sid in out_cold


def test_vault_evidence_and_task_handoff_reject_auth_bypass(tmp_path, monkeypatch):
    """401/403 鉴权失败时, vault_evidence 与 vault_handoff(query) 严格拒绝回退本地绕过, 且不污染负缓存。"""
    vault, _ = mk_vault(tmp_path)

    class _AuthHandler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or "0")
            self.rfile.read(length)
            body = json.dumps({"error": "unauthorized"}).encode("utf-8")
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = cv_core.LocalThreadingHTTPServer(("127.0.0.1", 0), _AuthHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.delenv("CV_SERVE_TOKEN", raising=False)
        monkeypatch.setattr(mcp_server, "SVC_BASE", f"http://127.0.0.1:{port}")
        mcp_server._svc_clear_neg()

        for _ in range(2):  # 连续两次都必须拒绝, 不得因负缓存绕过
            r_ev = mcp_server.handle({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "vault_evidence", "arguments": {"query": "hello vault"}},
            }, vault)["result"]
            assert r_ev["isError"] is True
            assert "常驻服务鉴权失败，已拒绝回退本地绕过" in r_ev["content"][0]["text"]
            assert mcp_server._svc_skip() is False

        r_ho = mcp_server.handle({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "vault_handoff", "arguments": {"query": "hello vault"}},
        }, vault)["result"]
        assert r_ho["isError"] is True
        assert "常驻服务鉴权失败，已拒绝回退本地绕过" in r_ho["content"][0]["text"]
        assert mcp_server._svc_skip() is False
    finally:
        srv.shutdown()
        srv.server_close()


def test_vault_evidence_output_not_truncated_at_12k(tmp_path, monkeypatch):
    """vault_evidence 的外层输出上限应与 vault_handoff 一致 (131072), 超过 12k 不截断。"""
    import cv_evidence_service

    vault, _ = mk_vault(tmp_path)
    monkeypatch.setattr(mcp_server, "SVC_BASE", "http://127.0.0.1:1")
    mcp_server._svc_clear_neg()

    big_text = "E" * 18000
    monkeypatch.setattr(cv_evidence_service, "search_vault_evidence", lambda *a, **kw: {"items": []})
    monkeypatch.setattr(cv_evidence_service, "format_evidence_text", lambda *a, **kw: big_text)

    r = mcp_server.handle({
        "jsonrpc": "2.0", "id": 7, "method": "tools/call",
        "params": {"name": "vault_evidence", "arguments": {"query": "hello vault", "budget_tokens": 8000}},
    }, vault)["result"]
    assert r["isError"] is False
    assert len(r["content"][0]["text"]) == 18000


def test_vault_handoff_query_mode_conflict_and_compat(tmp_path, monkeypatch):
    """vault_handoff: id 与 query 互斥报错; query 走 POST /handoff/task 或冷路径; 无 query 兼容 GET /handoff。"""
    vault, sid = mk_vault(tmp_path)
    monkeypatch.setattr(mcp_server, "SVC_BASE", "http://127.0.0.1:1")
    mcp_server._svc_clear_neg()

    # 1) 互斥冲突
    r_cf = mcp_server.handle({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "vault_handoff", "arguments": {"id": sid, "query": "hello vault"}},
    }, vault)["result"]
    assert r_cf["isError"] is True
    assert "id 与 query 不能同时传入" in r_cf["content"][0]["text"]

    # 2) 无 query 兼容旧快照模式
    out_id = mcp_server.dispatch("vault_handoff", {"id": sid}, vault)
    assert f"[vault_handoff] 快照 {sid}" in out_id

    # 3) query 冷路径
    out_q_cold = mcp_server.dispatch("vault_handoff", {"query": "hello vault"}, vault)
    assert "[vault_handoff · 任务交接]" in out_q_cold
    assert "hello vault" in out_q_cold

    # 4) query 热路径 POST /handoff/task + 无 query 热路径 GET /handoff
    seen = []

    class _HandoffHandler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or "0")
            body_in = json.loads(self.rfile.read(length).decode("utf-8"))
            seen.append(("POST", self.path, body_in))
            body = json.dumps({
                "brief": "HOT_TASK_BRIEF",
                "tokens_est": 120,
                "budget_tokens": body_in.get("budget_tokens", 4000),
                "evidence_count": 2,
                "memories_count": 1,
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            seen.append(("GET", self.path, None))
            body = json.dumps({
                "id": sid,
                "agent": "codex",
                "brief": "HOT_SNAP_BRIEF",
                "tokens_est": 80,
                "budget_tokens": 4000,
                "memories_count": 0,
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = cv_core.LocalThreadingHTTPServer(("127.0.0.1", 0), _HandoffHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(mcp_server, "SVC_BASE", f"http://127.0.0.1:{port}")
        mcp_server._svc_clear_neg()
        out_q_hot = mcp_server.dispatch("vault_handoff", {
            "query": "hello vault", "agent": "codex", "limit": 5, "redact": True,
        }, vault)
        out_id_hot = mcp_server.dispatch("vault_handoff", {"id": sid}, vault)
    finally:
        srv.shutdown()
        srv.server_close()

    assert "[vault_handoff · 任务交接 · via 热索引]" in out_q_hot
    assert "HOT_TASK_BRIEF" in out_q_hot
    assert ("POST", "/handoff/task") == (seen[0][0], seen[0][1])
    assert seen[0][2]["agent"] == "codex" and seen[0][2]["redact"] is True
    assert "[vault_handoff · via 热索引]" in out_id_hot
    assert "HOT_SNAP_BRIEF" in out_id_hot
    assert seen[1][0] == "GET" and seen[1][1].startswith("/handoff?")


def test_mcp_tool_contract_matches_release_py():
    """防止 desktop/release.py EXPECTED_MCP_TOOLS 与 mcp_server.TOOLS 再次漂移或出现重复项。"""
    import importlib.util

    rel_path = Path(__file__).resolve().parent.parent / "desktop" / "release.py"
    spec = importlib.util.spec_from_file_location("_cv_release_contract", rel_path)
    assert spec is not None and spec.loader is not None
    rel_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rel_mod)

    names_list = [t["name"] for t in mcp_server.TOOLS]
    assert len(names_list) == len(set(names_list)) == 15, f"重复或数量异常: {names_list}"
    assert set(names_list) == EXPECTED_MCP_TOOLS
    assert rel_mod.EXPECTED_MCP_TOOLS == EXPECTED_MCP_TOOLS


def test_mcp_schema_quality_and_initialize_instructions(tmp_path):
    """确保 initialize 返回 instructions，且 15 个工具的 annotations 与每个参数描述完整（面向 Glama TDQS / MCP 规范）。"""
    vault, _ = mk_vault(tmp_path)
    init_res = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, vault)["result"]
    assert isinstance(init_res.get("instructions"), str) and len(init_res["instructions"]) >= 100

    tools = mcp_server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, vault)["result"]["tools"]
    assert len(tools) == 15
    write_tools = {"vault_memorize", "vault_task_create", "vault_task_update", "vault_work_report"}
    for tool in tools:
        assert len(tool["description"]) >= 60, f"{tool['name']} description too short"
        ann = tool.get("annotations")
        assert isinstance(ann, dict), f"{tool['name']} missing annotations"
        for k in ("title", "readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            assert k in ann, f"{tool['name']} missing annotation {k}"
        assert ann["readOnlyHint"] is (tool["name"] not in write_tools)
        assert ann["openWorldHint"] is False

        schema = tool["inputSchema"]
        assert schema.get("type") == "object"
        assert schema.get("additionalProperties") is False
        for prop_name, prop_def in schema.get("properties", {}).items():
            assert prop_def.get("description"), f"{tool['name']}.{prop_name} missing description"
            if prop_def.get("type") == "array" and isinstance(prop_def.get("items"), dict):
                for sub_name, sub_def in prop_def["items"].get("properties", {}).items():
                    assert sub_def.get("description"), f"{tool['name']}.{prop_name}[].{sub_name} missing description"


