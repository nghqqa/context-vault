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
    (tmp_path / f"context_vault-{ver}-py3-none-any.whl").write_bytes(b"whl-bytes")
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
