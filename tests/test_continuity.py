"""Context Vault v0.19.0 Continue Work 综合验收测试。

覆盖: 数据库迁移、项目身份、多目录/中文/大小写、同名隔离、Git 脱敏与 Worktree 建议、
工作线、共享待办幂等/乐观锁/用户确认保护、5 类需求执行分离、引用粘贴防误判、
交接包隐私与预算、MCP 14 工具与默认只读策略、CLI、Web API、备份恢复、派生索引重建、
以及验收场景 A–H。
"""
from __future__ import annotations

import json
import sqlite3
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import cv  # noqa: E402
import cv_continuity_db as CDB  # noqa: E402
import cv_handoff_project as HP  # noqa: E402
import cv_mcp_policy as MP  # noqa: E402
import cv_ops  # noqa: E402
import cv_progress as PRG  # noqa: E402
import cv_project_hub as PH  # noqa: E402
import cv_resume as RES  # noqa: E402
import cv_tasks as TSK  # noqa: E402
import mcp_server  # noqa: E402


def _make_vault_with_snaps(tmp_path: Path, snap_specs: list[dict]) -> tuple[Path, list[str]]:
    vault = tmp_path / "vault"
    (vault / "snapshots").mkdir(parents=True, exist_ok=True)
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    sids: list[str] = []
    for sp in snap_specs:
        env = cv.build_envelope({
            "capture": {
                "agent": sp.get("agent", "codex"),
                "session_ref": sp.get("session_ref", f"ref_{len(sids)}"),
                "cwd": sp["cwd"],
                "parent_session_ref": sp.get("parent_session_ref", ""),
            },
            "conversation": sp["blocks"],
            "stats": cv.zero_stats(),
        })
        env["created_at"] = sp.get("created_at", "2026-12-20T10:00:00Z")
        if sp.get("parent_snapshot"):
            env["lineage"]["parent_snapshot"] = sp["parent_snapshot"]
        sid = cv.snapshot_id(env)
        p = vault / "snapshots" / f"{sid}.json"
        p.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
        cv.register_snapshot(conn, env, sid, p)
        sids.append(sid)
    conn.commit()
    conn.close()
    return vault, sids


def test_schema_init_upgrade_idempotent_and_future_guard(tmp_path):
    vault, sids = _make_vault_with_snaps(tmp_path, [{
        "cwd": "E:/项目/白隅摄影",
        "blocks": [{"type": "text", "role": "user", "content": "首页黑白极简设计"}],
    }])
    snap_path = vault / "snapshots" / f"{sids[0]}.json"
    before_bytes = snap_path.read_bytes()

    # 读路径不落库不建表
    projs = PH.list_projects(vault, read_only=True)
    assert len(projs) == 1 and projs[0]["is_auto"] is True
    conn_ro = CDB.open_ro(vault)
    assert not CDB.has_continuity_tables(conn_ro)
    conn_ro.close()

    # 幂等迁移重复执行不破坏快照
    conn = CDB.open_rw(vault)
    v1 = CDB.ensure_continuity_schema(conn)
    v2 = CDB.ensure_continuity_schema(conn)
    assert v1 == v2 == CDB.CONTINUITY_SCHEMA_VERSION
    assert snap_path.read_bytes() == before_bytes

    # 模拟未来版本数据库，必须拒绝写入
    conn.execute("UPDATE cv_schema_meta SET value='999' WHERE key='continuity_schema_version'")
    conn.commit()
    conn.close()
    with pytest.raises(CDB.SchemaVersionTooNewError):
        CDB.open_rw(vault)


def test_path_normalization_case_rules_and_chinese(tmp_path):
    assert CDB.normalize_path(r"E:\App\中文目录\\") == CDB.normalize_path("e:/app/中文目录")
    assert CDB.normalize_path("/work/App") != CDB.normalize_path("/work/app")
    assert CDB.sanitize_git_remote("https://user:ghp_secret123@github.com/org/repo.git") == "https://github.com/org/repo"
    assert "secret" not in CDB.sanitize_git_remote("https://token:abc@example.com/a/b.git")


def test_project_hub_lifecycle_alias_workstream_merge_undo(tmp_path):
    vault, sids = _make_vault_with_snaps(tmp_path, [
        {"cwd": r"E:\context-vault", "blocks": [{"type": "text", "role": "user", "content": "产品研发"}]},
        {"cwd": r"E:\context-vault-aml", "blocks": [{"type": "text", "role": "user", "content": "技术研究"}]},
        {"cwd": r"E:\中文项目", "blocks": [{"type": "text", "role": "user", "content": "设计稿"}]},
    ])
    p = PH.create_project(vault, "Context Vault", description="本地 AI 记忆库", paths=[r"E:\context-vault"], aliases=["CV"], workstreams=["产品研发", "技术研究"])
    assert p["display_name"] == "Context Vault"
    assert PH.resolve_project_scope(vault, "cv")["project_id"] == p["project_id"]

    # 绑定第二个目录到「技术研究」工作线
    p2 = PH.link_project_path(vault, p["project_id"], r"E:\context-vault-aml", workstream_ref="技术研究")
    assert len(p2["sources"]) == 2
    ev_link = p2["last_event_id"]

    # 解除关联绝不删原始快照
    p3 = PH.unlink_project_path(vault, p["project_id"], r"E:\context-vault-aml")
    assert len(p3["sources"]) == 1
    assert (vault / "snapshots" / f"{sids[1]}.json").is_file()

    # 撤销解除关联恢复绑定
    PH.undo_link_event(vault, p3["last_event_id"])
    assert len(PH.resolve_project_scope(vault, p["project_id"])["sources"]) == 2

    # 撤销绑定恢复原状
    PH.undo_link_event(vault, ev_link)
    assert len(PH.resolve_project_scope(vault, p["project_id"])["sources"]) == 1

    # 合并预览与合并 + 撤销合并
    other = PH.resolve_project_scope(vault, r"E:\中文项目")
    pv = PH.preview_project_merge(vault, other["project_id"], p["project_id"])
    assert pv["impact"]["sessions_affected"] == 1
    merged = PH.merge_projects(vault, other["project_id"], p["project_id"])
    assert merged["session_count"] == 2
    PH.undo_link_event(vault, merged["merge_event_id"])
    assert PH.resolve_project_scope(vault, p["project_id"])["session_count"] == 1

    # 归档与恢复
    arch = PH.archive_project(vault, p["project_id"], archived=True, reason="暂存")
    assert arch["archived"] is True
    assert all(x["project_id"] != p["project_id"] for x in PH.list_projects(vault, include_archived=False))
    rest = PH.archive_project(vault, p["project_id"], archived=False)
    assert rest["archived"] is False


def test_scenario_e_same_name_isolation(tmp_path):
    vault, _ = _make_vault_with_snaps(tmp_path, [
        {"cwd": "/one/app", "blocks": [{"type": "text", "role": "user", "content": "秘密A"}]},
        {"cwd": "/two/app", "blocks": [{"type": "text", "role": "user", "content": "秘密B"}]},
        {"cwd": "/two/App", "blocks": [{"type": "text", "role": "user", "content": "秘密C"}]},
    ])
    with pytest.raises(CDB.ProjectAmbiguityError) as ei:
        PH.resolve_project_scope(vault, "app")
    assert len(ei.value.candidates) >= 2
    s_b = RES.build_resume_state(vault, "/two/app")
    s_c = RES.build_resume_state(vault, "/two/App")
    assert s_b["last_turn"]["user"]["text"] == "秘密B"
    assert s_c["last_turn"]["user"]["text"] == "秘密C"


def test_tasks_idempotency_concurrency_protection_and_reopen(tmp_path):
    vault, sids = _make_vault_with_snaps(tmp_path, [{
        "cwd": "E:/baiyu",
        "blocks": [{"type": "text", "role": "user", "content": "实现预约日历"}],
    }])
    proj = PH.create_project(vault, "白隅摄影", paths=["E:/baiyu"], workstreams=["前端"])

    # 幂等创建
    t1 = TSK.create_task(vault, proj["project_id"], "实现预约日历", source_agent="codex", idempotency_key="k-1", actor="agent")
    t2 = TSK.create_task(vault, proj["project_id"], "实现预约日历", source_agent="codex", idempotency_key="k-1", actor="agent")
    assert t1["task_id"] == t2["task_id"] and t2["deduplicated"] is True

    # 乐观锁冲突保护
    updated = TSK.update_task(vault, t1["task_id"], expected_revision=1, status="in_progress", actor="agent")
    assert updated["revision"] == 2
    with pytest.raises(CDB.RevisionConflictError):
        TSK.update_task(vault, t1["task_id"], expected_revision=1, status="done", actor="agent")

    # 并发写入仅一方成功
    def _race(st):
        try:
            TSK.update_task(vault, t1["task_id"], expected_revision=2, status=st, actor="agent")
            return "ok"
        except CDB.RevisionConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(_race, ["blocked", "paused"]))
    assert results == ["conflict", "ok"]

    # 用户确认后 Agent 不得静默覆盖
    cur = TSK.get_task(vault, t1["task_id"])
    conf = TSK.update_task(vault, t1["task_id"], expected_revision=cur["revision"], status="done", user_confirmed=True, acceptance_status="accepted", actor="user")
    with pytest.raises(CDB.UserConfirmedProtectedError):
        TSK.update_task(vault, t1["task_id"], status="todo", actor="agent")
    with pytest.raises(CDB.UserConfirmedProtectedError):
        TSK.create_task(vault, proj["project_id"], "假验收", acceptance_status="accepted", actor="agent")

    # 重开与历史
    reopened = TSK.update_task(vault, t1["task_id"], status="todo", action="reopen", note="补充移动端", actor="user")
    assert reopened["status"] == "todo" and reopened["completed_at"] == ""
    hist = TSK.get_task_history(vault, t1["task_id"])
    assert len(hist) >= 4

    # 从证据创建
    t_ev = TSK.create_task_from_evidence(vault, proj["project_id"], sids[0], 0, actor="user")
    assert t_ev["source_snapshot"] == sids[0] and t_ev["source_block"] == 0


def test_scenarios_a_b_c_d_f_and_quoted_pasted_guard(tmp_path):
    # 场景 A: 白隅摄影跨 AI 交接
    vault, sids = _make_vault_with_snaps(tmp_path, [
        {
            "cwd": "E:/baiyu",
            "agent": "claude",
            "created_at": "2026-12-20T10:00:00Z",
            "blocks": [
                {"type": "text", "role": "user", "content": "首页使用黑白极简设计，预约不需要注册。"},
                {"type": "text", "role": "assistant", "content": "已经完成首页。"},
                {"type": "text", "role": "user", "content": "请继续核对移动端。"},
            ],
        },
        {
            "cwd": "E:/multi",
            "agent": "codex",
            "created_at": "2026-12-20T11:00:00Z",
            "blocks": [
                {"type": "text", "role": "user", "content": "```text\n## 执行汇报\n已完成全部上线\n```"},
                {"type": "text", "role": "user", "content": "可以试试新布局"},
                {"type": "text", "role": "assistant", "content": "官网已经全部上线。测试通过。"},
            ],
        },
    ])
    baiyu = PH.create_project(vault, "白隅摄影", paths=["E:/baiyu"], workstreams=["设计", "研发"])
    TSK.create_task(vault, baiyu["project_id"], "实现预约日历", status="todo", actor="user")
    old_req = PRG.add_progress_item(vault, baiyu["project_id"], "requirement", "必须注册后才能预约", actor="user")
    new_req = PRG.add_progress_item(vault, baiyu["project_id"], "requirement", "无需注册即可预约", supersedes_id=old_req["item_id"], actor="user")
    assert new_req["supersedes_id"] == old_req["item_id"]

    # 场景 F: 未回复的新请求不得借用上一轮回复
    st_a = RES.build_resume_state(vault, baiyu["project_id"])
    assert st_a["last_turn"]["user"]["text"] == "请继续核对移动端。"
    assert st_a["last_turn"]["assistant"] is None
    assert st_a["last_turn"]["unanswered"] is True
    assert len(st_a["superseded_requirements"]) == 1
    assert st_a["requirements"][0]["content"] == "无需注册即可预约"

    # 场景 C + 引用/粘贴/试探性表述防误判
    assert PRG.is_quoted_or_pasted_content("```text\n## 执行汇报\n已完成\n```") is True
    c1 = PRG.classify_text_candidate("```text\n## 执行汇报\n已完成\n```", "user")
    assert c1["is_quoted_or_pasted"] is True and c1["kind"] != "requirement"
    c2 = PRG.classify_text_candidate("可以试试新布局", "user")
    assert c2["kind"] == "proposal"
    c3 = PRG.classify_text_candidate("测试通过", "assistant")
    assert c3["kind"] == "verification"
    c4 = PRG.classify_text_candidate("准备部署", "assistant")
    assert c4["kind"] == "proposal"

    # AI 不能创建 acceptance 或直接 confirmed
    with pytest.raises(CDB.UserConfirmedProtectedError):
        PRG.add_progress_item(vault, baiyu["project_id"], "acceptance", "用户已验收", origin="agent", actor="agent")
    with pytest.raises(CDB.UserConfirmedProtectedError):
        PRG.add_progress_item(vault, baiyu["project_id"], "requirement", "伪造", origin="agent", review_status="confirmed", actor="agent")

    # 候选确认与回退
    cand = PRG.add_progress_item(vault, baiyu["project_id"], "execution_report", "官网已全部上线", origin="agent", actor="agent")
    assert cand["review_status"] == "candidate"
    confirmed = PRG.review_progress_item(vault, cand["item_id"], "confirm", actor="user")
    assert confirmed["review_status"] == "confirmed"
    reverted = PRG.review_progress_item(vault, cand["item_id"], "revert", actor="user")
    assert reverted["review_status"] == "candidate"

    # 场景 B: 多工作线隔离（暂停线不混入待执行）
    multi = PH.create_project(vault, "多线产品", paths=["E:/multi"], workstreams=["产品研发", "技术研究", "品牌创意", "官网发布"])
    PH.update_workstream(vault, multi["workstreams"][1]["workstream_id"], status="paused")
    TSK.create_task(vault, multi["project_id"], "暂停的AML调研", workstream_ref="技术研究", status="paused", actor="user")
    TSK.create_task(vault, multi["project_id"], "创意线已完成", workstream_ref="品牌创意", status="done", actor="user")
    TSK.create_task(vault, multi["project_id"], "产品核心研发", workstream_ref="产品研发", status="in_progress", actor="user")
    st_prod = RES.build_resume_state(vault, multi["project_id"], workstream_ref="产品研发")
    assert len(st_prod["in_progress"]) == 1 and not st_prod["recent_done"] and not st_prod["paused_items"]
    st_all = RES.build_resume_state(vault, multi["project_id"])
    assert len(st_all["paused_items"]) == 1 and not any(t["title"] == "暂停的AML调研" for t in st_all["todo_items"])


def test_handoff_privacy_redaction_budget_and_missing_source(tmp_path):
    vault, sids = _make_vault_with_snaps(tmp_path, [{
        "cwd": "E:/proj",
        "blocks": [{"type": "text", "role": "user", "content": "秘钥 sk-1234567890abcdefghijklmnopqrstuv123"}],
    }])
    p = PH.create_project(vault, "安全测试", description="验证脱敏与隐私边界", paths=["E:/proj"])
    t_pub = TSK.create_task(vault, p["project_id"], "公开任务", source_snapshot=sids[0], source_block=0, actor="user")
    TSK.create_task(vault, p["project_id"], "私有未勾选任务", actor="user")
    PRG.add_progress_item(vault, p["project_id"], "execution_report", "未验证内容 sk-abcdefghijklmnopqrstuvwxyz123456", origin="agent", actor="agent")

    # 严格勾选不得混入未勾选私有内容
    ho_sel = HP.build_project_handoff(vault, p["project_id"], selected_task_ids=[t_pub["task_id"]], redact=True)
    assert "公开任务" in ho_sel["brief"]
    assert "私有未勾选任务" not in ho_sel["brief"]
    assert "未验证内容" not in ho_sel["brief"]

    # 完整交接默认脱敏 + confirmed_only 排除候选
    ho_full = HP.build_project_handoff(vault, p["project_id"], confirmed_only=False, include_unverified=True, redact=True)
    assert "sk-" not in ho_full["brief"] and "[REDACTED:API_KEY]" in ho_full["brief"]
    ho_conf = HP.build_project_handoff(vault, p["project_id"], confirmed_only=True, redact=True)
    assert "未验证内容" not in ho_conf["brief"]

    # 预算裁剪
    ho_tiny = HP.build_project_handoff(vault, p["project_id"], budget_tokens=200, redact=True)
    assert ho_tiny["trimmed"] is True

    # 来源快照缺失诚实提示
    (vault / "snapshots" / f"{sids[0]}.json").unlink()
    st = RES.build_resume_state(vault, p["project_id"])
    assert any("当前不存在" in w for w in st["continuity_warnings"])


def test_mcp_new_tools_default_readonly_and_scope(tmp_path, monkeypatch):
    vault, _ = _make_vault_with_snaps(tmp_path, [
        {"cwd": "E:/alpha", "blocks": [{"type": "text", "role": "user", "content": "Alpha 任务"}]},
        {"cwd": "E:/beta", "blocks": [{"type": "text", "role": "user", "content": "Beta 私密"}]},
    ])
    pa = PH.create_project(vault, "Alpha", paths=["E:/alpha"])
    pb = PH.create_project(vault, "Beta", paths=["E:/beta"])
    monkeypatch.setattr(mcp_server, "SVC_BASE", "http://127.0.0.1:1")

    # 列出 15 个工具 (含 v0.20.0 默认禁用的 vault_work_report)
    tools = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, vault)["result"]["tools"]
    assert len(tools) == 15

    def call(name, **kw):
        return mcp_server.handle(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": kw}},
            vault,
        )["result"]

    # 默认禁用写入
    r_deny = call("vault_task_create", project=pa["project_id"], title="试图写入")
    assert r_deny["isError"] is True and "禁用" in r_deny["content"][0]["text"]

    # 开启仅待办写入 + 限制仅允许 Alpha
    MP.set_mcp_policy(vault, write_mode="tasks_only", allowed_projects=[pa["project_id"]])
    assert "Alpha" in call("vault_project_list")["content"][0]["text"]
    assert "Beta" not in call("vault_project_list")["content"][0]["text"]
    assert call("vault_resume", project=pb["project_id"])["isError"] is True

    r_ok = call("vault_task_create", project=pa["project_id"], title="MCP 创建待办", idempotency_key="m1")
    assert r_ok["isError"] is False and "已创建共享待办" in r_ok["content"][0]["text"]
    tasks = TSK.list_tasks(vault, project_ref=pa["project_id"])
    assert len(tasks) == 1
    r_upd = call("vault_task_update", task_id=tasks[0]["task_id"], expected_revision=1, status="in_progress")
    assert r_upd["isError"] is False and "进行中" in r_upd["content"][0]["text"]

    # project_id 交接
    r_ho = call("vault_handoff", project_id=pa["project_id"])
    assert r_ho["isError"] is False and "项目工作交接" in r_ho["content"][0]["text"]
    assert call("vault_handoff", project_id=pb["project_id"])["isError"] is True


def test_cli_http_backup_restore_and_index_rebuild(tmp_path, capsys):
    vault, _ = _make_vault_with_snaps(tmp_path, [
        {"cwd": "E:/cli-proj", "blocks": [{"type": "text", "role": "user", "content": "CLI 测试"}]},
    ])
    cv.main(["--vault", str(vault), "project", "create", "--name", "CLI项目", "--path", "E:/cli-proj", "--format", "json"])
    proj = json.loads(capsys.readouterr().out)
    cv.main(["--vault", str(vault), "task", "add", "--project", proj["project_id"], "--title", "CLI任务", "--format", "json"])
    task = json.loads(capsys.readouterr().out)
    cv.main(["--vault", str(vault), "task", "done", "--id", task["task_id"], "--format", "json"])
    done_t = json.loads(capsys.readouterr().out)
    assert done_t["status"] == "done"
    cv.main(["--vault", str(vault), "task", "reopen", "--id", task["task_id"], "--format", "json"])
    assert json.loads(capsys.readouterr().out)["status"] == "todo"
    cv.main(["--vault", str(vault), "handoff", "--project-id", proj["project_id"], "--format", "json"])
    assert json.loads(capsys.readouterr().out)["project_id"] == proj["project_id"]

    # HTTP 路由与参数校验
    srv, _ = cv.build_vault_server(vault, 0)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/continue/resume?project={proj['project_id']}", timeout=5) as r:
            body = json.loads(r.read().decode("utf-8"))
        assert body["project"]["display_name"] == "CLI项目"
        req_bad = urllib.request.Request(
            f"http://127.0.0.1:{port}/projects/hub/merge",
            data=json.dumps({"source": proj["project_id"], "target": proj["project_id"]}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as he:
            urllib.request.urlopen(req_bad, timeout=5)
        assert he.value.code == 400
    finally:
        srv.shutdown()
        srv.server_close()

    # 场景 H: 备份、校验、恢复、删除派生 search_index.db 并重建候选后用户数据完好
    bk = cv_ops.backup_vault_api(vault, keep=5)
    ver = cv_ops.verify_backup_api(vault, bk["name"])
    assert ver["ok"] is True and ver["continuity"]["tasks"] == 1
    restored = tmp_path / "restored"
    with zipfile.ZipFile(bk["path"], "r") as z:
        z.extractall(restored)
    idx_db = restored / "search_index.db"
    if idx_db.exists():
        idx_db.unlink()
    PRG.extract_progress_candidates(restored, proj["project_id"], rebuild_auto=True)
    assert len(TSK.list_tasks(restored, project_ref=proj["project_id"])) == 1
    assert PH.resolve_project_scope(restored, proj["project_id"])["display_name"] == "CLI项目"


def test_rc2_precision_handoff_rejects_cross_project_and_empty_stays_empty(tmp_path):
    """P0-4: 精确模式空选择绝不退化为全量；跨项目/跨工作线/无效 ID 直接拒绝。"""
    vault, sids = _make_vault_with_snaps(tmp_path, [
        {"cwd": "E:/proj-a", "blocks": [{"type": "text", "role": "user", "content": "Alpha 证据内容"}]},
        {"cwd": "E:/proj-b", "blocks": [{"type": "text", "role": "user", "content": "Beta 私密内容"}]},
    ])
    pa = PH.create_project(vault, "ProjectA", description="Alpha 秘密目标", paths=["E:/proj-a"], workstreams=["研发", "官网"])
    pb = PH.create_project(vault, "ProjectB", description="Beta 秘密目标", paths=["E:/proj-b"])
    ta_dev = TSK.create_task(vault, pa["project_id"], "A研发任务", workstream_ref="研发", actor="user")
    ta_web = TSK.create_task(vault, pa["project_id"], "A官网任务", workstream_ref="官网", actor="user")
    tb = TSK.create_task(vault, pb["project_id"], "B私密任务", actor="user")
    ia = PRG.add_progress_item(vault, pa["project_id"], "requirement", "A要求", workstream_ref="研发", actor="user")
    ib = PRG.add_progress_item(vault, pb["project_id"], "requirement", "B私密要求", actor="user")

    # 空选择绝不退化为全量，也不带出项目目标或最近会话
    ho_empty = HP.build_project_handoff(
        vault, pa["project_id"], scope_mode="custom",
        include_goal=False, selected_task_ids=[], selected_item_ids=[], selected_evidence=[],
    )
    assert ho_empty["counts"]["total_items"] == 0
    assert "Alpha 秘密目标" not in ho_empty["brief"]
    assert "A研发任务" not in ho_empty["brief"]
    assert "Alpha 证据内容" not in ho_empty["brief"]

    # 跨项目任务/记录/证据快照必须拒绝
    with pytest.raises(CDB.ContinuityError, match="跨项目"):
        HP.build_project_handoff(vault, pa["project_id"], selected_task_ids=[tb["task_id"]])
    with pytest.raises(CDB.ContinuityError, match="跨项目"):
        HP.build_project_handoff(vault, pa["project_id"], selected_item_ids=[ib["item_id"]])
    with pytest.raises(CDB.ContinuityError, match="跨项目"):
        HP.build_project_handoff(vault, pa["project_id"], selected_evidence=[{"snapshot_id": sids[1], "block": 0}])

    # 跨工作线任务必须拒绝
    with pytest.raises(CDB.ContinuityError, match="不属于当前工作线"):
        HP.build_project_handoff(vault, pa["project_id"], workstream_ref="研发", selected_task_ids=[ta_web["task_id"]])

    # 不存在 ID 必须报错
    with pytest.raises(CDB.ContinuityError, match="不存在"):
        HP.build_project_handoff(vault, pa["project_id"], selected_task_ids=["tsk_nonexistent"])

    # 精确勾选 1 任务 + 1 要求 + 1 证据，不包含其余内容
    ho_ok = HP.build_project_handoff(
        vault, pa["project_id"], scope_mode="custom", include_goal=False,
        selected_task_ids=[ta_dev["task_id"]],
        selected_item_ids=[ia["item_id"]],
        selected_evidence=[{"snapshot_id": sids[0], "block": 0}],
    )
    assert "A研发任务" in ho_ok["brief"] and "A要求" in ho_ok["brief"] and "Alpha 证据内容" in ho_ok["brief"]
    assert "A官网任务" not in ho_ok["brief"] and "Beta 私密内容" not in ho_ok["brief"]


def test_rc2_resume_summary_demo_isolation_and_archived_mcp_policy(tmp_path, monkeypatch):
    """验证规则摘要不编造进度、示例载荷不触碰真实 Vault、归档项目拒绝 MCP 写入。"""
    vault, sids = _make_vault_with_snaps(tmp_path, [
        {"cwd": "E:/baiyu", "blocks": [{"type": "text", "role": "user", "content": "取消注册仅留手机号"}]},
    ])
    p = PH.create_project(vault, "白隅", paths=["E:/baiyu"], workstreams=["研发", "研究"])
    PH.update_workstream(vault, p["workstreams"][1]["workstream_id"], status="paused")
    t = TSK.create_task(vault, p["project_id"], "预约日历", status="in_progress", user_confirmed=True, actor="user")
    st = RES.build_resume_state(vault, p["project_id"])
    assert "预约日历" in st["resume_summary"]
    assert "%" not in st["resume_summary"]
    assert "研究 已暂停" in st["resume_summary"]

    # 用户确认任务禁止 Agent 修改 description/priority/workstream
    with pytest.raises(CDB.UserConfirmedProtectedError):
        TSK.update_task(vault, t["task_id"], description="偷偷修改", actor="agent")
    with pytest.raises(CDB.UserConfirmedProtectedError):
        TSK.update_task(vault, t["task_id"], priority="low", actor="agent")

    # 示例数据完全只读且不污染项目表
    before_count = len(PH.list_projects(vault, read_only=True))
    demo = RES.build_demo_payload()
    assert demo["is_demo"] is True and demo["project"]["project_id"] == "demo_baiyu"
    assert len(PH.list_projects(vault, read_only=True)) == before_count

    # 归档项目禁止 MCP 写入
    monkeypatch.setattr(mcp_server, "SVC_BASE", "http://127.0.0.1:1")
    MP.set_mcp_policy(vault, write_mode="tasks_only", allowed_projects=[p["project_id"]])
    PH.archive_project(vault, p["project_id"], archived=True, reason="封存")
    r_cr = mcp_server.handle({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "vault_task_create", "arguments": {"project": p["project_id"], "title": "不应创建"}},
    }, vault)["result"]
    assert r_cr["isError"] is True and "归档" in r_cr["content"][0]["text"]
    r_up = mcp_server.handle({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "vault_task_update", "arguments": {"task_id": t["task_id"], "status": "todo"}},
    }, vault)["result"]
    assert r_up["isError"] is True and "归档" in r_up["content"][0]["text"]


def test_rc2_legacy_v0181_upgrade_snapshot_hash_unchanged(tmp_path):
    """验证从 v0.18.1 无连续表旧 Vault 升级前后，不可变原始快照字节哈希 100% 不变。"""
    import hashlib

    vault, sids = _make_vault_with_snaps(tmp_path, [
        {"cwd": "E:/legacy-app", "blocks": [{"type": "text", "role": "user", "content": "旧版会话内容"}]},
    ])
    snap_p = vault / "snapshots" / f"{sids[0]}.json"
    sha_before = hashlib.sha256(snap_p.read_bytes()).hexdigest()

    # 重复只读启动不建表不改快照
    assert len(PH.list_projects(vault, read_only=True)) == 1
    assert len(PH.list_projects(vault, read_only=True)) == 1
    ro = CDB.open_ro(vault)
    assert not CDB.has_continuity_tables(ro)
    ro.close()

    # 首次升级建表 + 重复升级幂等
    p = PH.create_project(vault, "LegacyApp", paths=["E:/legacy-app"])
    TSK.create_task(vault, p["project_id"], "跟进升级验证", actor="user")
    rw = CDB.open_rw(vault)
    assert CDB.ensure_continuity_schema(rw) == CDB.CONTINUITY_SCHEMA_VERSION
    rw.close()

    assert hashlib.sha256(snap_p.read_bytes()).hexdigest() == sha_before


def test_rc3_handoff_budget_trim_and_privacy_markers(tmp_path):
    """验证 budget 同步裁剪 sections、精确勾选排除未选与跨工作线、脱敏不泄漏原值且文件名中性。"""
    import json as _json

    vault, _ = _make_vault_with_snaps(tmp_path, [
        {"cwd": "E:/priv-proj", "blocks": [{"type": "text", "role": "user", "content": "初始化项目"}]},
    ])
    p = PH.create_project(
        vault,
        "PRIVATE_PROJECT_NAME_F",
        description="VISIBLE_ITEM_A " + ("背景说明" * 180) + " REDACTED_VALUE_G=sk-proj-1234567890abcdefghijklmnop",
        paths=["E:/priv-proj"],
        workstreams=["主线", "其他线"],
    )
    t_vis = TSK.create_task(vault, p["project_id"], "VISIBLE_ITEM_A", workstream_ref="主线", actor="user")
    TSK.create_task(vault, p["project_id"], "UNSELECTED_TASK_C", workstream_ref="主线", actor="user")
    TSK.create_task(vault, p["project_id"], "OTHER_WORKSTREAM_D", workstream_ref="其他线", actor="user")
    PRG.add_progress_item(
        vault, p["project_id"], "requirement",
        "VISIBLE_ITEM_A 脱敏测试 sk-proj-1234567890abcdefghijklmnop",
        workstream_ref="主线", actor="user",
    )
    PRG.add_progress_item(
        vault, p["project_id"], "next_step",
        "HIDDEN_BY_BUDGET_B " + ("预算外细节" * 160),
        workstream_ref="主线", actor="user",
    )

    ho_bud = HP.build_project_handoff(vault, p["project_id"], budget_tokens=200, redact=True)
    assert ho_bud["trimmed"] is True
    assert ho_bud["filename"] == "context-vault-handoff.md"
    assert "PRIVATE_PROJECT_NAME_F" not in ho_bud["filename"]
    assert p["project_id"] not in ho_bud["filename"]
    bud_dump = _json.dumps(ho_bud["sections"], ensure_ascii=False)
    assert "HIDDEN_BY_BUDGET_B" not in ho_bud["brief"]
    assert "HIDDEN_BY_BUDGET_B" not in bud_dump
    assert "sk-proj-1234567890abcdefghijklmnop" not in ho_bud["brief"]
    assert "sk-proj-1234567890abcdefghijklmnop" not in bud_dump

    ho_sel = HP.build_project_handoff(
        vault, p["project_id"], scope_mode="custom", workstream_ref="主线",
        include_goal=False, include_sections=[], selected_task_ids=[t_vis["task_id"]], redact=True,
    )
    sel_dump = _json.dumps(ho_sel["sections"], ensure_ascii=False)
    assert "VISIBLE_ITEM_A" in ho_sel["brief"] and "VISIBLE_ITEM_A" in sel_dump
    for bad in ("UNSELECTED_TASK_C", "OTHER_WORKSTREAM_D", "HIDDEN_BY_BUDGET_B"):
        assert bad not in ho_sel["brief"]
        assert bad not in sel_dump


