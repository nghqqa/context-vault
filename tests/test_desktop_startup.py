"""Desktop startup: local synthetic Vault, no tray, account or client directories."""
import json
import sqlite3
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop"))
import tray_app as tray
import cv_index
import mcp_server


def _vault(path):
    cv = tray.cv
    (path / "snapshots").mkdir()
    db = cv.db(path)
    db.executescript(cv.SCHEMA)
    for i in range(2):
        env = cv.build_envelope({
            "capture": {"agent": "codex", "session_ref": str(i), "cwd": str(path)},
            "conversation": [{"type": "text", "role": "user", "content": f"sunflower task {i}"}],
            "stats": cv.zero_stats(),
        })
        sid = cv.snapshot_id(env)
        file = path / "snapshots" / (sid + ".json")
        file.write_text(json.dumps(env), encoding="utf-8")
        cv.register_snapshot(db, env, sid, file)
    db.commit()
    db.close()
    return path


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(tray, "SERVICE_PORT", 0)
    monkeypatch.setattr(tray, "log", lambda msg: None)
    monkeypatch.setattr(tray, "toast", lambda *args: None)
    st = tray.TrayState(_vault(tmp_path))
    st.start_service()
    st._srv.warm_async = lambda: None
    try:
        yield st
    finally:
        st.stop_all()


def _get(path, post=False):
    req = urllib.request.Request(f"http://127.0.0.1:{tray.SERVICE_PORT}" + path,
                                 data=b"{}" if post else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3) as r:
        return r.read() if path == "/" else json.load(r)


def test_upgrade_is_nonblocking_and_persists(state, monkeypatch):
    vault = state.vault
    originals = {f: f.read_bytes() for f in (vault / "snapshots").glob("*.json")}
    cv_index.VaultIndex(vault)._close()
    db = sqlite3.connect(vault / "search_index.db")
    hdr = json.loads(db.execute("SELECT value FROM meta WHERE key='hdr'").fetchone()[0])
    hdr["ver"] = 6
    db.execute("UPDATE meta SET value=? WHERE key='hdr'", (json.dumps(hdr).encode(),))
    db.commit()
    db.close()
    started, release = threading.Event(), threading.Event()
    orig = cv_index.VaultIndex._index_one
    visits = []

    def slow(idx, file, *args, **kw):
        visits.append(file)
        if len(visits) == 2:
            started.set()
            assert release.wait(12)
        return orig(idx, file, *args, **kw)

    monkeypatch.setattr(cv_index.VaultIndex, "_index_one", slow)
    state.start_index()
    try:
        assert started.wait(4)
        state.start_index()
        assert b'index_state' in _get("/")
        health = _get("/healthz")
        assert health["index_state"] == "building"
        assert (health["index_done"], health["index_total"]) == (1, 2)
        ops_st = _get("/ops/status")
        assert ops_st["index_state"] == "building"
        assert (ops_st["index_done"], ops_st["index_total"]) == (1, 2)
        assert _get("/continue/projects")["total"] == 1
        project = _get("/continue/resume")["project"]
        assert _get("/tasks")["total"] == 0
        payload = {"project_id": project["project_id"], "title": "Startup task"}
        req = urllib.request.Request(f"http://127.0.0.1:{tray.SERVICE_PORT}/tasks/create",
                                     data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3) as r:
            assert r.status == 200
        assert _get("/tasks")["tasks"][0]["title"] == "Startup task"
        sid = next(iter(originals)).stem
        for endpoint in ("/messages", "/snapshot", "/preview"):
            assert _get(endpoint + "?id=" + sid)["id"] == sid
        assert state.index_label() == "正在重建搜索索引 · 1 / 2"
        with pytest.raises(OSError):
            tray.cv.build_vault_server(vault, tray.SERVICE_PORT)
        for path in ("/search?q=sunflower", "/sync", "/ops/prune", "/evidence/search"):
            with pytest.raises(urllib.error.HTTPError) as exc:
                _get(path, post=not path.startswith("/search"))
            assert exc.value.code == 503
            assert json.load(exc.value)["index_state"] == "building"
        req = urllib.request.Request(f"http://127.0.0.1:{tray.SERVICE_PORT}/search?q=sunflower")
        with pytest.raises(mcp_server._SvcClientError) as exc:
            mcp_server._svc_request(req, 2)
        assert exc.value.code == 503
        # /healthz 预检即拦截依赖索引的 MCP 请求 (默认服务发现模式，不依赖 /search 超时回退冷路径)
        monkeypatch.setattr(mcp_server, "_VAULT", vault)
        monkeypatch.setattr(mcp_server, "SVC_BASE", mcp_server._DEFAULT_SVC)
        monkeypatch.delenv("CV_VAULT_SVC", raising=False)
        with pytest.raises(mcp_server._SvcClientError) as exc2:
            mcp_server._service_headers(f"http://127.0.0.1:{tray.SERVICE_PORT}", require_index=True)
        assert exc2.value.code == 503
        assert "X-Context-Vault-Id" in mcp_server._service_headers(
            f"http://127.0.0.1:{tray.SERVICE_PORT}", require_index=False
        )
    finally:
        release.set()
    state._index_thread.join(5)
    assert not state.index_label()
    ready_h = _get("/healthz")
    assert ready_h["index_state"] == "ready"
    assert ready_h["snapshots"] == 2
    assert (ready_h["index_done"], ready_h["index_total"]) == (2, 2)
    assert _get("/ops/status")["index_state"] == "ready"
    assert _get("/search?q=sunflower")["total"] > 0
    again = cv_index.VaultIndex(vault)
    assert again.stats["cache_load"] == 1 and again.stats["full"] == 0
    again._close()
    assert len(visits) == 2
    assert originals == {f: f.read_bytes() for f in (vault / "snapshots").glob("*.json")}


def test_index_failure_keeps_projects_available(state, monkeypatch):
    def fail(*args):
        raise RuntimeError("synthetic failure")
    monkeypatch.setattr(cv_index.VaultIndex, "_rebuild_full", fail)
    state.start_index()
    state._index_thread.join(5)
    assert _get("/healthz")["index_state"] == "failed"
    assert _get("/continue/projects")["total"] == 1
    with pytest.raises(urllib.error.HTTPError) as exc:
        _get("/search?q=sunflower")
    assert exc.value.code == 503


@pytest.mark.skipif(sys.platform != "win32", reason="Windows kernel mutex")
def test_second_process_does_not_start_tray(tmp_path):
    script = ("import sys, pathlib; sys.path.insert(0,'desktop'); import tray_app; "
              "ctx=tray_app._tray_instance(pathlib.Path(sys.argv[1])); print(ctx.__enter__())")
    with tray._tray_instance(tmp_path) as first:
        assert first
        assert subprocess.check_output([sys.executable, "-c", script, str(tmp_path)],
                                       cwd=ROOT, text=True, timeout=10).strip() == "False"
        with tray._tray_instance(tmp_path / "other") as other:
            assert other
    with tray._tray_instance(tmp_path) as reacquired:
        assert reacquired


@pytest.mark.parametrize("target", ["https://github.com/nghqqa/context-vault/releases/tag/v0.19.2",
                                    "https://example.org/releases/tag/v0.19.2"])
def test_update_rate_limit(monkeypatch, target):
    from contextlib import nullcontext
    from io import BytesIO
    from types import SimpleNamespace

    def limited(req, timeout):
        if req.get_method() == "HEAD":
            return nullcontext(SimpleNamespace(geturl=lambda: target))
        raise urllib.error.HTTPError(req.full_url, 403, "limit",
                                     {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1800000000"}, BytesIO())
    monkeypatch.setattr(urllib.request, "urlopen", limited)
    if "example.org" in target:
        with pytest.raises(RuntimeError, match="本地时间"):
            tray._latest_release()
    else:
        assert tray._latest_release() == {"tag_name": "v0.19.2", "html_url": target}


def test_update_head_405_falls_back_to_get(monkeypatch):
    from contextlib import nullcontext
    from io import BytesIO
    from types import SimpleNamespace

    target = "https://github.com/nghqqa/context-vault/releases/tag/v0.19.3"
    methods = []

    def handler(req, timeout):
        methods.append(req.get_method())
        if "api.github.com" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 429, "limit", {"Retry-After": "60"}, BytesIO())
        if req.get_method() == "HEAD":
            raise urllib.error.HTTPError(req.full_url, 405, "Method Not Allowed", {}, BytesIO())
        return nullcontext(SimpleNamespace(geturl=lambda: target))

    monkeypatch.setattr(urllib.request, "urlopen", handler)
    assert tray._latest_release() == {"tag_name": "v0.19.3", "html_url": target}
    assert methods == ["GET", "HEAD", "GET"]


def test_open_existing_console(state, monkeypatch):
    opened = []
    monkeypatch.setattr(tray.webbrowser, "open", lambda url: opened.append(url) or True)
    assert tray._open_existing_console(state.vault) is True
    assert opened == [f"http://127.0.0.1:{tray.SERVICE_PORT}/"]
    empty_dir = state.vault / "not-started"
    empty_dir.mkdir()
    assert tray._open_existing_console(empty_dir) is False


def test_corrupt_index_rebuilds_and_stop_interrupts_cleanly(tmp_path, monkeypatch):
    monkeypatch.setattr(tray, "SERVICE_PORT", 0)
    monkeypatch.setattr(tray, "log", lambda msg: None)
    monkeypatch.setattr(tray, "toast", lambda *args: None)
    vault = _vault(tmp_path)
    (vault / "search_index.db").write_bytes(b"NOT A VALID SQLITE DATABASE" * 16)
    originals = {f: f.read_bytes() for f in (vault / "snapshots").glob("*.json")}
    st = tray.TrayState(vault)
    st.start_service()
    st._srv.warm_async = lambda: None
    try:
        st.start_index()
        st._index_thread.join(10)
        assert _get("/healthz")["index_state"] == "ready"
        assert _get("/search?q=sunflower")["total"] > 0
        assert originals == {f: f.read_bytes() for f in (vault / "snapshots").glob("*.json")}
    finally:
        st.stop_all()


def test_disk_full_not_masked_as_memory_index(state, monkeypatch):
    def disk_full(self, *args, **kwargs):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(cv_index.VaultIndex, "_commit_staging", disk_full)
    state.start_index()
    state._index_thread.join(5)
    assert _get("/healthz")["index_state"] == "failed"
    assert _get("/continue/projects")["total"] == 1


def test_stop_mid_rebuild_does_not_corrupt_or_mark_failed(tmp_path, monkeypatch):
    monkeypatch.setattr(tray, "SERVICE_PORT", 0)
    monkeypatch.setattr(tray, "log", lambda msg: None)
    monkeypatch.setattr(tray, "toast", lambda *args: None)
    vault = _vault(tmp_path)
    originals = {f: f.read_bytes() for f in (vault / "snapshots").glob("*.json")}
    entered = threading.Event()
    orig = cv_index.VaultIndex._index_one

    def pause_first(idx, file, *args, **kw):
        entered.set()
        threading.Event().wait(0.15)
        return orig(idx, file, *args, **kw)

    monkeypatch.setattr(cv_index.VaultIndex, "_index_one", pause_first)
    st = tray.TrayState(vault)
    st.start_service()
    st._srv.warm_async = lambda: None
    st.start_index()
    assert entered.wait(4)
    st.stop_all()
    assert st.index_progress[0] != "failed"
    assert originals == {f: f.read_bytes() for f in (vault / "snapshots").glob("*.json")}
    # 退出后重启应正常重建并就绪
    monkeypatch.setattr(cv_index.VaultIndex, "_index_one", orig)
    st2 = tray.TrayState(vault)
    st2.start_service()
    st2._srv.warm_async = lambda: None
    try:
        st2.start_index()
        st2._index_thread.join(10)
        assert _get("/healthz")["index_state"] == "ready"
        assert _get("/search?q=sunflower")["total"] > 0
    finally:
        st2.stop_all()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows tray popover")
def test_tray_popover_renders_long_index_label():
    pytest.importorskip("PIL")
    import tray_ui
    for dark in (False, True):
        for label in ("正在重建搜索索引 · 3280 / 5850", "搜索索引失败，请重启服务"):
            model = tray_ui.TrayPopoverModel(
                version="0.19.1", port=8791, snapshots=5850,
                service_on=True, sync_on=True, syncing=False,
                last_sync_label="等待首次", autostart=False, frozen=True,
                dark=dark, index_label=label,
            )
            img, hits, _ = tray_ui.render_popover_card(model, scale=1.25)
            assert img.width > 0 and "open_console" in hits


def test_stop_all_timeout_skips_close_and_returns_false(tmp_path, monkeypatch):
    closed = []
    class FakeSrv:
        def shutdown(self): pass
        def server_close(self): closed.append("srv")
    class FakeThread:
        def join(self, timeout=None): pass
        def is_alive(self): return True
    class FakeIdx:
        def _close(self): closed.append("idx")
    monkeypatch.setattr(tray, "log", lambda msg: None)
    st = tray.TrayState(tmp_path)
    st._srv = FakeSrv()
    st._index_thread = FakeThread()
    st._idx = FakeIdx()
    assert st.stop_all() is False
    assert closed == []
