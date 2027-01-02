"""Regression tests for v0.24 public UX & platform form-factor upgrades."""
from __future__ import annotations

import json
import plistlib
import subprocess
import sys
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
DESKTOP = ROOT / "desktop"
for p in (str(TOOLS), str(DESKTOP)):
    if p not in sys.path:
        sys.path.insert(0, p)

import cv_ops  # noqa: E402
import cv_ui  # noqa: E402
import launcher  # noqa: E402
import sync_site  # noqa: E402


def test_launcher_run_script_executes_and_passes_args(tmp_path: Path):
    script = tmp_path / "echo_args.py"
    script.write_text(
        "import json, sys\nprint(json.dumps({'argv': sys.argv[1:]}))\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(DESKTOP / "launcher.py"), "--run-script", str(script), "alpha", "--flag"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout.strip()) == {"argv": ["alpha", "--flag"]}


def test_launcher_runtime_info_reports_runners():
    proc = subprocess.run(
        [sys.executable, str(DESKTOP / "launcher.py"), "--runtime-info"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    info = json.loads(proc.stdout)
    assert info["script_runner"] is True
    assert info["cli_runner"] is True


def test_agy_plugin_bundled_runtime_fallback_and_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fake_exe = tmp_path / "ContextVault.exe"
    fake_exe.write_bytes(b"stub")
    dst = tmp_path / "installed_plugin"

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("CV_RUNTIME_EXE", str(fake_exe))
    monkeypatch.setattr(cv_ops, "_find_system_python", lambda: "")
    monkeypatch.setattr(cv_ops, "_probe_runtime_script_runner", lambda p: Path(p) == fake_exe)

    res = cv_ops.agy_plugin_install_api(target=dst)
    assert res["ok"] is True
    assert res["runner_mode"] == "bundled_runtime"
    assert res["runner_args"] == ["--run-script"]

    hooks = json.loads((dst / "hooks.json").read_text(encoding="utf-8"))
    pre_cmd = hooks["context-vault-agy"]["PreInvocation"][0]["command"]
    assert "--run-script" in pre_cmd
    assert "ContextVault.exe" in pre_cmd

    sidecar = json.loads((dst / "sidecars" / "bridge" / "sidecar.json").read_text(encoding="utf-8"))
    assert sidecar["command"].endswith("ContextVault.exe")
    assert sidecar["args"][0] == "--run-script"

    st = cv_ops.agy_plugin_status_api(target=dst)
    assert st["installed"] is True
    assert st["python_ok"] is True
    assert st["runner_mode"] == "bundled_runtime"
    assert st["needs_update"] is False

    # Simulate legacy broken install where ContextVault.exe was written without --run-script
    sidecar["args"] = [sidecar["args"][1]]
    (dst / "sidecars" / "bridge" / "sidecar.json").write_text(json.dumps(sidecar), encoding="utf-8")
    st_bad = cv_ops.agy_plugin_status_api(target=dst)
    assert st_bad["python_ok"] is False
    assert st_bad["runner_mode"] == "invalid_frozen_exe"
    assert st_bad["needs_update"] is True


def test_cross_platform_daemon_darwin_and_linux(tmp_path: Path):
    # macOS launchd plist
    res_mac = cv_ops.daemon_install_api(platform_name="darwin", home=tmp_path, port=8791, activate=False)
    assert res_mac["ok"] is True
    assert res_mac["service_kind"] == "launchd"
    assert res_mac["installed"] is True
    plist_path = Path(res_mac["unit_path"])
    assert plist_path.is_file()
    parsed = plistlib.loads(plist_path.read_bytes())
    assert parsed["Label"] == "cn.nghqqa.context-vault"
    assert parsed["RunAtLoad"] is True
    assert "--port" in parsed["ProgramArguments"]

    un_mac = cv_ops.daemon_uninstall_api(platform_name="darwin", home=tmp_path, activate=False)
    assert un_mac["removed"] is True
    assert not plist_path.exists()

    # Linux systemd --user unit
    res_lin = cv_ops.daemon_install_api(platform_name="linux", home=tmp_path, port=18791, activate=False)
    assert res_lin["ok"] is True
    assert res_lin["service_kind"] == "systemd_user"
    assert res_lin["installed"] is True
    unit_path = Path(res_lin["unit_path"])
    unit_txt = unit_path.read_text(encoding="utf-8")
    assert "ExecStart=" in unit_txt
    assert "18791" in unit_txt

    un_lin = cv_ops.daemon_uninstall_api(platform_name="linux", home=tmp_path, activate=False)
    assert un_lin["removed"] is True
    assert not unit_path.exists()


def test_diagnostics_sanitization_and_zip_bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fake_home = tmp_path / "home_alice"
    fake_vault = tmp_path / "vault"
    log_dir = fake_home / ".context-vault" / "logs"
    log_dir.mkdir(parents=True)
    fake_vault.mkdir(parents=True)
    (log_dir / "launcher.log").write_text(
        f"started in {fake_home}\\project Bearer secretToken1234567890 sk-abcdef12345678901234\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(cv_ops._cv(), "HOME", fake_home)
    sanitized = cv_ops._sanitize_diag_text(
        f"path={fake_home}\\foo token=mySecretToken999 ghp_1234567890abcdef123456",
        fake_home,
    )
    assert str(fake_home) not in sanitized
    assert "<HOME>" in sanitized
    assert "mySecretToken999" not in sanitized
    assert "ghp_1234567890abcdef123456" not in sanitized

    fname, zbytes = cv_ops.diagnostics_bundle_zip_bytes(fake_vault)
    assert fname.startswith("context-vault-diagnostics-") and fname.endswith(".zip")
    with zipfile.ZipFile(BytesIO(zbytes), "r") as zf:
        names = set(zf.namelist())
        assert "README.txt" in names
        assert "summary.json" in names
        assert "logs/launcher.log" in names
        log_content = zf.read("logs/launcher.log").decode("utf-8")
        assert "home_alice" not in log_content
        assert "secretToken1234567890" not in log_content
        assert "sk-abcdef12345678901234" not in log_content
        assert "[REDACTED]" in log_content


def test_build_release_mirror_manifest(tmp_path: Path):
    ver = "0.24.0"
    (tmp_path / f"ContextVault-Setup-v{ver}.exe").write_bytes(b"setup-bytes")
    (tmp_path / f"ContextVault-app-v{ver}.zip").write_bytes(b"bundle-bytes")
    (tmp_path / f"context_vault_mcp-{ver}-py3-none-any.whl").write_bytes(b"whl-bytes")
    (tmp_path / "SHA256SUMS.txt").write_text("dummy\n", encoding="utf-8")

    manifest = sync_site.build_release_mirror_manifest(tmp_path, ver)
    assert manifest["tag_name"] == f"v{ver}"
    names = {a["name"]: a for a in manifest["assets"]}
    assert f"ContextVault-app-v{ver}.zip" in names
    assert names[f"ContextVault-app-v{ver}.zip"]["digest"].startswith("sha256:")
    assert names[f"ContextVault-app-v{ver}.zip"]["browser_download_url"].startswith(
        f"https://vault.nghqqa.cn/releases/v{ver}/"
    )


def test_console_html_includes_i18n_and_agy_plugin_card():
    html = cv_ui.load_console_html()
    assert html.count("<script>") == 1
    assert html.count("<style>") == 1
    assert "setUiLang('en')" in html
    assert "ops-agy-box" in html
    assert "opsDownloadDiagnostics" in html
    assert "ops-tray-switch" in html
    assert "setOpsCloseToTray" in html


def test_mcp_lazy_auto_sync_throttle_and_opt_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import cv_sync
    import mcp_server

    vault = tmp_path / "vault"
    vault.mkdir()
    calls: list[Path] = []
    monkeypatch.setattr(cv_sync, "sync_vault", lambda v, **kw: calls.append(Path(v)) or {"ok": True})
    mcp_server._AUTO_SYNC_LAST.clear()
    mcp_server._AUTO_SYNC_INFLIGHT.clear()

    # Temp vault without explicit CV_MCP_AUTO_SYNC=1 stays isolated (never scans host home)
    monkeypatch.delenv("CV_MCP_AUTO_SYNC", raising=False)
    assert mcp_server._maybe_lazy_sync_cold(vault, "vault_search") is False
    assert calls == []

    # Explicit opt-in runs once and throttles within TTL
    monkeypatch.setenv("CV_MCP_AUTO_SYNC", "1")
    monkeypatch.setenv("CV_MCP_AUTO_SYNC_TTL", "60")
    monkeypatch.setenv("CV_MCP_AUTO_SYNC_WAIT", "2.0")
    assert mcp_server._maybe_lazy_sync_cold(vault, "vault_search") is True
    assert len(calls) == 1
    assert mcp_server._maybe_lazy_sync_cold(vault, "vault_recent") is False
    assert len(calls) == 1

    # Explicit opt-out disables completely
    mcp_server._AUTO_SYNC_LAST.clear()
    monkeypatch.setenv("CV_MCP_AUTO_SYNC", "0")
    assert mcp_server._maybe_lazy_sync_cold(vault, "vault_search") is False
    assert len(calls) == 1


def test_agy_offline_local_vault_project_context_and_handoff(tmp_path: Path):
    import sqlite3

    agy_src = str(ROOT / "plugins" / "context-vault-agy" / "src")
    if agy_src not in sys.path:
        sys.path.insert(0, agy_src)
    import handoff_fallback as hf
    import vault_client as vc

    vault = tmp_path / "vault"
    vault.mkdir()
    proj_dir = tmp_path / "my-zero-daemon-app"
    proj_dir.mkdir()
    db_path = vault / "vault.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE projects(project_id TEXT PRIMARY KEY, display_name TEXT, archived INTEGER DEFAULT 0);
        CREATE TABLE project_sources(source_id TEXT PRIMARY KEY, project_id TEXT, path TEXT, norm_path TEXT, active INTEGER DEFAULT 1);
        CREATE TABLE memory_items(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, content TEXT, project TEXT, status TEXT DEFAULT 'active', superseded_by INTEGER, pinned INTEGER DEFAULT 0);
        CREATE TABLE tasks(task_id TEXT PRIMARY KEY, project_id TEXT, title TEXT, status TEXT, priority TEXT, blocked_reason TEXT, updated_at TEXT, archived INTEGER DEFAULT 0);
        """
    )
    conn.execute("INSERT INTO projects VALUES ('p_demo', 'my-zero-daemon-app', 0)")
    conn.execute(
        "INSERT INTO project_sources VALUES ('s1', 'p_demo', ?, ?, 1)",
        (str(proj_dir), str(proj_dir).replace("\\", "/").lower()),
    )
    conn.execute(
        "INSERT INTO memory_items(kind, content, project, status, pinned) VALUES ('decision', 'Prefer zero-daemon MCP mode', 'my-zero-daemon-app', 'active', 1)"
    )
    conn.execute(
        "INSERT INTO tasks VALUES ('t1', 'p_demo', 'Publish to PyPI', 'todo', 'high', '', '2027-01-02T00:00:00Z', 0)"
    )
    conn.execute(
        "INSERT INTO tasks VALUES ('t2', 'p_demo', 'Wait for token', 'blocked', 'high', 'Need PyPI OIDC setup', '2027-01-02T00:00:00Z', 0)"
    )
    conn.execute(
        "INSERT INTO tasks VALUES ('t3_arch', 'p_demo', 'Old archived task', 'todo', 'low', '', '2027-01-01T00:00:00Z', 1)"
    )
    conn.commit()
    conn.close()

    lp = vc.read_local_vault_project_context(str(proj_dir / "src"), vault_dir=vault)
    assert lp is not None
    assert lp["project_id"] == "p_demo"
    assert lp["project_name"] == "my-zero-daemon-app"
    assert len(lp["memories"]) == 1
    assert len(lp["open_tasks"]) == 1
    assert len(lp["blockers"]) == 1
    assert lp["open_tasks_total"] == 1
    assert lp["blockers_total"] == 1
    assert all(t["task_id"] != "t3_arch" for t in lp["open_tasks"] + lp["blockers"])

    # URI special characters in vault path (#, %) still open cleanly in mode=ro
    special_vault = tmp_path / "vault#hash%dir"
    special_vault.mkdir()
    (special_vault / "vault.db").write_bytes(db_path.read_bytes())
    lp_special = vc.read_local_vault_project_context(str(proj_dir / "src"), vault_dir=special_vault)
    assert lp_special is not None and lp_special["project_id"] == "p_demo"

    handoff = hf.build_offline_handoff(
        conversation_id="conv-123",
        workspace_paths=[str(proj_dir)],
        tx_summary={"recentFiles": [], "recentTurns": []},
        trigger_type="cold",
        context_tokens=150000,
        idle_minutes=70.0,
        current_user_input="continue",
        attached_files=[],
        data_dir=tmp_path / "pdata",
        local_project=lp,
    )
    assert handoff["mode"] == "project_handoff"
    assert handoff["project_name"] == "my-zero-daemon-app"
    assert handoff["summary_stats"] == {"memories": 1, "open_tasks": 1, "blockers": 1}
    assert "Prefer zero-daemon MCP mode" in handoff["handoff_markdown"]
    assert "Publish to PyPI" in handoff["handoff_markdown"]
    assert "Need PyPI OIDC setup" in handoff["handoff_markdown"]


def test_close_to_tray_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("CV_DESKTOP_WINDOW", raising=False)
    st0 = cv_ops.close_to_tray_api(home=tmp_path)
    assert st0["enabled"] is True
    assert st0["available"] is False
    assert st0["reason"]
    st1 = cv_ops.close_to_tray_api(False, home=tmp_path)
    assert st1["enabled"] is False
    assert cv_ops.close_to_tray_api(home=tmp_path)["enabled"] is False
    monkeypatch.setenv("CV_DESKTOP_WINDOW", "1")
    st2 = cv_ops.close_to_tray_api(True, home=tmp_path)
    assert st2["enabled"] is True
    assert st2["available"] is True
    assert st2["reason"] == ""


def test_serve_json_cleanup_and_stale_lazy_sync(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import json
    import cv
    import cv_sync
    import mcp_server

    vault = tmp_path / "vault"
    vault.mkdir()
    srv, _ = cv.build_vault_server(vault, 0, defer_index=True)
    serve_file = vault / "serve.json"
    assert serve_file.is_file()
    srv.server_close()
    assert not serve_file.exists()

    # Simulate stale serve.json left behind after a crash: local_only tool still triggers lazy sync
    serve_file.write_text(json.dumps({"url": "http://127.0.0.1:1", "port": 1, "pid": 999999}), encoding="utf-8")
    calls: list[Path] = []
    monkeypatch.setattr(cv_sync, "sync_vault", lambda v, **kw: calls.append(Path(v)) or {"ok": True})
    monkeypatch.setenv("CV_MCP_AUTO_SYNC", "1")
    monkeypatch.setenv("CV_MCP_AUTO_SYNC_TTL", "60")
    monkeypatch.setenv("CV_MCP_AUTO_SYNC_WAIT", "2.0")
    mcp_server._AUTO_SYNC_LAST.clear()
    mcp_server._AUTO_SYNC_INFLIGHT.clear()
    mcp_server._svc_clear_neg()

    out = mcp_server.dispatch("vault_project_list", {}, vault)
    assert isinstance(out, str)
    assert len(calls) == 1


def test_cv_mcp_cmd_parts_uvx_and_non_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import cv_mcp

    vault = tmp_path / "vault"
    vault.mkdir()
    fake_uv_file = tmp_path / ".cache" / "uv" / "archive-v0" / "abc123" / "site-packages" / "cv_mcp.py"
    fake_uv_file.parent.mkdir(parents=True)
    fake_uv_file.write_text("", encoding="utf-8")
    monkeypatch.setattr(cv_mcp, "__file__", str(fake_uv_file))
    monkeypatch.setattr(cv_mcp.shutil, "which", lambda name: "/usr/local/bin/uvx" if name == "uvx" else None)

    cmd, args = cv_mcp._mcp_cmd_parts(vault)
    assert cmd == "uvx"
    assert args == ["context-vault-mcp", "--vault", str(vault.resolve())]

