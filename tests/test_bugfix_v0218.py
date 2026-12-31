"""回归测试：覆盖审计发现并修复的真实 Bug 与工程缺陷。"""
from __future__ import annotations

import json
import sqlite3
import sys
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT / "tools"
PLUGIN_SRC = ROOT / "plugins" / "context-vault-agy" / "src"
for p in (str(TOOLS_DIR), str(PLUGIN_SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)


def _http_json(url: str, *, method: str = "GET", body: dict | None = None, headers: dict | None = None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    hdrs = dict(headers or {})
    if data is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode("utf-8")
        return resp.status, (json.loads(raw) if raw.strip() else {})


def test_dsh_audit_imports_and_attach_workspace_new_schema(tmp_path: Path, monkeypatch):
    """新版 DSH workspace.json 中 workspaces 无 path 字段，需从 defaultEnvironmentId -> environments 读取且不报 KeyError。"""
    import cv_dsh as dsh
    import cv_dsh_import as dsh_imp

    fake_home = tmp_path / "dsh_home"
    storages = fake_home / "storages"
    storages.mkdir(parents=True)
    (fake_home / "sessions").mkdir(parents=True)
    ws_data = {
        "unit": "workspace",
        "global": {"workspaceIds": ["ws-1"], "archivedSessionIds": []},
        "tables": {
            "workspaces": {
                "ws-1": {
                    "title": "my-proj",
                    "defaultEnvironmentId": "env-1",
                    "sessionIds": ["session-abc"],
                    "createdAt": "2026-12-01T00:00:00.000Z",
                    "updatedAt": "2026-12-01T00:00:00.000Z",
                }
            },
            "environments": {
                "env-1": {
                    "resources": [{"kind": "dir", "path": r"E:\work\my-proj"}],
                }
            },
        },
    }
    (storages / "workspace.json").write_text(json.dumps(ws_data), encoding="utf-8")
    monkeypatch.setattr(dsh, "dsh_home", lambda: fake_home)

    vault = tmp_path / "vault"
    vault.mkdir()
    res = dsh_imp.audit_imports(vault)
    assert res["checked"] == 0
    assert dsh.workspace_dir_path(ws_data, ws_data["tables"]["workspaces"]["ws-1"]) == r"E:\work\my-proj"

    # attach_workspace 应命中已有新版 workspace，而非重复新建
    dsh.attach_workspace(ws_data, "session-xyz", r"E:\work\my-proj")
    assert len(ws_data["tables"]["workspaces"]) == 1
    assert "session-xyz" in ws_data["tables"]["workspaces"]["ws-1"]["sessionIds"]


def test_backup_download_streaming_and_snapshot_lock_split(tmp_path: Path):
    """备份下载使用流式传输返回完整有效 zip；backup_vault_api 仅在 SQLite 快照期间持有 snapshot_lock。"""
    import cv
    import cv_ops
    import cv_server

    vault = tmp_path / "vault"
    vault.mkdir()
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    conn.commit()
    conn.close()
    (vault / "snapshots").mkdir()
    (vault / "snapshots" / "cv_11223344.json").write_text(
        json.dumps({"capture": {"agent": "codex"}, "conversation": [], "stats": cv.zero_stats()}),
        encoding="utf-8",
    )

    events: list[str] = []

    class TrackingLock:
        def __enter__(self):
            events.append("enter")
            return self

        def __exit__(self, exc_type, exc, tb):
            events.append("exit")
            return False

    bres = cv_ops.backup_vault_api(vault, keep=3, snapshot_lock=TrackingLock())
    assert bres["ok"] is True
    assert events == ["enter", "exit"]

    srv, idx = cv_server.build_vault_server(vault, 0, strict_port=True)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        assert hasattr(srv, "write_lock")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/ops/backup/download?name={urllib.parse.quote(bres['name'])}"
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            assert resp.status == 200
            raw = resp.read()
        expected = Path(bres["path"]).read_bytes()
        assert raw == expected
        out_zip = tmp_path / "dl.zip"
        out_zip.write_bytes(raw)
        with ZipFile(out_zip) as zf:
            assert "vault.db" in zf.namelist()
            assert "snapshots/cv_11223344.json" in zf.namelist()
    finally:
        srv.shutdown()
        srv.server_close()
        idx._close()


def test_derive_summary_title_strips_handoff_wrapper_and_backfills(tmp_path: Path):
    """自动续接会话的标题应剥离交接包外壳还原真实请求，并在查询 /projects 时自动清洗旧污染标题。"""
    import cv
    import cv_export
    import cv_projects

    handoff_prompt = (
        "以下是来自 Context Vault 的自动续接交接包（旧会话已完成保存或摘要提取，请直接基于此无缝继续，不要重复询问已记录的背景）：\n\n"
        "# 当前会话续接上下文\n\n"
        "> 触发方式：`cold` · 原上下文：`198,915` tokens\n\n"
        "---\n"
        "请直接回应用户本轮最新请求：\n"
        "修复 Antigravity 插件和服务端全部已知 Bug\n\n"
        "（请先读取上述附件路径以获取完整上下文。）"
    )
    env = {
        "capture": {
            "agent": "antigravity",
            "source_format": "antigravity-db",
            "session_ref": "conv-clean-title",
            "originator": "antigravity",
            "cwd": r"E:\demo-proj",
            "completeness": "full",
        },
        "conversation": [
            {"type": "text", "role": "user", "content": handoff_prompt},
            {"type": "text", "role": "assistant", "content": "好的，马上开始修复。"},
        ],
        "stats": {**cv.zero_stats(), "blocks_total": 2},
        "created_at": "2026-12-31T17:40:00+08:00",
        "lineage": {"parent_snapshot": None, "fork_of": None},
    }
    title = cv_export._derive_summary_title(env)
    assert title == "修复 Antigravity 插件和服务端全部已知 Bug"

    # 模拟旧库里已被污染的 summary_title，确认 resolve_top_conversations 自动清洗并回填
    vault = tmp_path / "vault"
    (vault / "snapshots").mkdir(parents=True)
    sid = "cv_abcdef123456"
    snap_path = vault / "snapshots" / f"{sid}.json"
    snap_path.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    cv.register_snapshot(conn, env, sid, snap_path)
    conn.execute(
        "UPDATE snapshots SET summary_title=? WHERE id=?",
        ("以下是来自 Context Vault 的自动续接交接包（旧会话已完成保存...", sid),
    )
    conn.commit()
    conn.close()

    items = cv_projects.resolve_top_conversations(vault, include_subagents=True, include_archived=True)
    assert len(items) == 1
    assert items[0]["title"] == "修复 Antigravity 插件和服务端全部已知 Bug"

    conn2 = cv.db(vault)
    fixed = conn2.execute("SELECT summary_title FROM snapshots WHERE id=?", (sid,)).fetchone()[0]
    conn2.close()
    assert fixed == "修复 Antigravity 插件和服务端全部已知 Bug"


def test_antigravity_usage_backfill_and_light_sync_lineage(tmp_path: Path):
    """export_antigravity_db 合并 transcript.jsonl 用量；轻同步维护 parent_snapshot 不产生双叶子。"""
    import cv
    import cv_antigravity_pb as pb
    import cv_server

    agv_root = tmp_path / "antigravity"
    conv_dir = agv_root / "conversations"
    conv_dir.mkdir(parents=True)
    cid = "11111111-2222-3333-4444-555555555555"
    dbp = conv_dir / f"{cid}.db"
    c = sqlite3.connect(dbp)
    c.execute("CREATE TABLE trajectory_meta (cascade_id TEXT)")
    c.execute("INSERT INTO trajectory_meta VALUES (?)", (cid,))
    c.execute("CREATE TABLE steps (idx INTEGER, step_type INTEGER, metadata BLOB, step_payload BLOB)")
    c.commit()
    c.close()

    tx_dir = agv_root / "brain" / cid / ".system_generated" / "logs"
    tx_dir.mkdir(parents=True)
    tx_path = tx_dir / "transcript.jsonl"
    tx_lines = [
        {"type": "USER_INPUT", "content": "第一轮问题", "created_at": "2026-12-31T10:00:00Z"},
        {
            "type": "PLANNER_RESPONSE",
            "content": "第一轮回复",
            "input_tokens": 2000,
            "cache_read_tokens": 8000,
            "cache_write_tokens": 500,
            "output_tokens": 300,
            "created_at": "2026-12-31T10:00:05Z",
        },
    ]
    tx_path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in tx_lines), encoding="utf-8")

    exported = pb.export_antigravity_db(dbp)
    assert exported["stats"]["tokens_in"] == 10500
    assert exported["stats"]["cache_read"] == 8000
    assert exported["stats"]["cache_write"] == 500
    assert exported["stats"]["tokens_out"] == 300
    assert exported["stats"]["usage_events"] == 1

    # 通过 /handoff/agy-auto 连续两次轻同步同一会话（第二轮增长内容），验证单叶子链与非零用量
    vault = tmp_path / "vault"
    vault.mkdir()
    srv, idx = cv_server.build_vault_server(vault, 0, strict_port=True)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        url = f"http://127.0.0.1:{port}"
        code1, r1 = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": cid,
                "workspace_paths": [str(tmp_path / "repo")],
                "transcript_path": str(tx_path),
                "trigger_type": "cold",
                "context_tokens": 10500,
                "idle_minutes": 70.0,
                "sync_before_handoff": True,
            },
        )
        assert code1 == 200 and r1["ingested"] is True

        tx_lines.append({"type": "USER_INPUT", "content": "第二轮追加问题", "created_at": "2026-12-31T10:10:00Z"})
        tx_lines.append({
            "type": "PLANNER_RESPONSE",
            "content": "第二轮追加回复",
            "input_tokens": 1000,
            "cache_read_tokens": 10000,
            "output_tokens": 400,
            "created_at": "2026-12-31T10:10:05Z",
        })
        tx_path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in tx_lines), encoding="utf-8")

        code2, r2 = _http_json(
            f"{url}/handoff/agy-auto",
            method="POST",
            body={
                "conversation_id": cid,
                "workspace_paths": [str(tmp_path / "repo")],
                "transcript_path": str(tx_path),
                "trigger_type": "manual",
                "context_tokens": 11000,
                "idle_minutes": 5.0,
                "sync_before_handoff": True,
            },
        )
        assert code2 == 200 and r2["ingested"] is True

        conn = cv.db(vault)
        snaps = conn.execute(
            "SELECT id, parent_snapshot, tokens_in, cache_read, tokens_out FROM snapshots"
            " WHERE agent='antigravity' AND session_ref=?",
            (cid,),
        ).fetchall()
        leaves = conn.execute(
            "SELECT id, tokens_in FROM snapshots WHERE agent='antigravity' AND session_ref=?"
            " AND id NOT IN (SELECT parent_snapshot FROM snapshots WHERE parent_snapshot IS NOT NULL)",
            (cid,),
        ).fetchall()
        conn.close()
        assert len(snaps) == 2
        assert len(leaves) == 1
        assert leaves[0]["tokens_in"] == 21500
    finally:
        srv.shutdown()
        srv.server_close()
        idx._close()


def test_pane_state_memory_count_over_100_and_one_click_register(tmp_path: Path):
    """活跃记忆超过 100 条不截断；未建档目录暴露 auto_candidate，经侧边栏一键建档后立刻命中项目。"""
    import cv
    import cv_memory
    import cv_server
    import sidecar_server
    from vault_client import VaultClient

    vault = tmp_path / "vault"
    vault.mkdir()
    repo_dir = str(tmp_path / "demo-app")
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    cv_memory.ensure_memory_schema(conn)
    conn.execute(
        "INSERT INTO snapshots (id, created_at, agent, source_format, session_ref, cwd, path, completeness)"
        " VALUES ('cv_demo_001', '2026-12-31T10:00:00+08:00', 'antigravity', 'antigravity-db', 'sess-1', ?, 'demo.json', 'full')",
        (repo_dir,),
    )
    for i in range(125):
        conn.execute(
            "INSERT INTO memory_items (created_at, snapshot_id, kind, content, project, status)"
            " VALUES ('2026-12-31T10:01:00+08:00', 'cv_demo_001', 'constraint', ?, 'demo-app', 'active')",
            (f"项目规范条目 #{i}",),
        )
    conn.commit()
    conn.close()

    vault_srv, vault_idx = cv_server.build_vault_server(vault, 0, strict_port=True)
    vport = vault_srv.server_address[1]
    vt = threading.Thread(target=vault_srv.serve_forever, daemon=True)
    vt.start()

    sc_dir = tmp_path / "sidecar_data"
    sc_srv, _ = sidecar_server.build_sidecar_server(
        port=0,
        data_dir=sc_dir,
        ui_token="ui-tok",
        bridge_token="br-tok",
        vault_client=VaultClient(base_url=f"http://127.0.0.1:{vport}"),
    )
    sport = sc_srv.server_address[1]
    st = threading.Thread(target=sc_srv.serve_forever, daemon=True)
    st.start()
    try:
        # 1. 未建档前：project 仍为 None，但 auto_candidate 准确报告 125 条记忆（>100 不截断）
        code, ps = _http_json(
            f"http://127.0.0.1:{vport}/agy/pane-state?cwd={urllib.parse.quote(repo_dir)}"
        )
        assert code == 200
        assert ps["project"] is None
        assert ps["auto_candidate"] is not None
        assert ps["auto_candidate"]["name"] == "demo-app"
        assert ps["auto_candidate"]["has_history"] is True
        assert ps["auto_candidate"]["active_memories_count"] == 125

        # 2. 通过 Sidecar 一键建档
        code, reg = _http_json(
            f"http://127.0.0.1:{sport}/api/project/register",
            method="POST",
            body={"path": repo_dir, "name": "demo-app"},
            headers={"X-Sidecar-Token": "ui-tok"},
        )
        assert code == 200 and reg["ok"] is True

        # 3. 再次查询 pane-state：已命中正式项目且记忆数完整为 125，auto_candidate 消失
        code, ps2 = _http_json(
            f"http://127.0.0.1:{vport}/agy/pane-state?cwd={urllib.parse.quote(repo_dir)}"
        )
        assert code == 200
        assert ps2["project"] is not None
        assert ps2["project"]["name"] == "demo-app"
        assert ps2["project"]["active_memories_count"] == 125
        assert ps2["auto_candidate"] is None
    finally:
        sc_srv.shutdown()
        sc_srv.server_close()
        vault_srv.shutdown()
        vault_srv.server_close()
        vault_idx._close()


def test_memory_changelog_filter_link_cleanup_and_confidence_rounding(tmp_path: Path):
    """过滤 AI 带 file:/// 的改动汇报误入 constraint，清理行内 file:/// 链接，且 confidence 无浮点尾差。"""
    import cv
    import cv_memory

    env = {
        "capture": {"agent": "antigravity", "cwd": r"E:\context-vault"},
        "created_at": "2026-12-31T17:00:00+08:00",
        "conversation": [
            {
                "type": "text",
                "role": "assistant",
                "content": (
                    "- **阻断 AI 诊断/驳回解释话术误入 `constraint` 记忆（[cv_memory.py](file:///e:/context-vault/tools/cv_memory.py#L102-L120)）：禁止此类噪声进入记忆库。\n"
                    "- 铁律：修改 [cv_ops.py](file:///e:/context-vault/tools/cv_ops.py#L960) 时永远不要持有全局写锁执行长压缩。"
                ),
            }
        ],
        "stats": cv.zero_stats(),
    }
    items = cv_memory.extract_memories_v2(env)
    contents = [it["content"] for it in items]
    assert not any("阻断 AI 诊断" in c for c in contents)
    assert any("永远不要持有全局写锁" in c and "file:///" not in c and "`cv_ops.py`" in c for c in contents)

    # 多次重复抽取，验证 confidence 精确舍入无 1.2000000000000002 / 2.000000000000001 浮点漂移
    vault = tmp_path / "vault"
    (vault / "snapshots").mkdir(parents=True)
    for idx in range(11):
        snap_env = json.loads(json.dumps(env))
        snap_env["created_at"] = f"2026-12-31T17:{idx:02d}:00+08:00"
        (vault / "snapshots" / f"cv_conf_{idx:02d}.json").write_text(
            json.dumps(snap_env, ensure_ascii=False), encoding="utf-8"
        )
    cv_memory.extract_memories_incremental(vault)
    conn = cv.db(vault)
    confs = [r[0] for r in conn.execute("SELECT confidence FROM memory_items WHERE status='active'").fetchall()]
    conn.close()
    assert confs
    for cval in confs:
        assert cval == round(cval, 2)
        assert cval == 2.0
