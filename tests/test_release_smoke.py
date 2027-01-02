"""v0.18.1 隔离构建、EXE 隔离自检与版本对齐回归测试。"""
from __future__ import annotations

import importlib.util
import json
import re
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
DESKTOP = ROOT / "desktop"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(DESKTOP))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_build_isolated_skips_taskkill_and_uses_custom_paths(tmp_path, monkeypatch):
    build = _load("_test_build_isolated", DESKTOP / "build.py")
    dist_dir = tmp_path / "out_dist"
    work_dir = tmp_path / "out_work"
    spec_dir = tmp_path / "out_spec"
    calls: list[list[str]] = []

    def fake_run(cmd, *args, **kwargs):
        calls.append(list(cmd))
        if cmd and cmd[0] == "pyinstaller":
            (dist_dir / "ContextVault.exe").write_bytes(b"fake-exe-bytes")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(build, "_regenerate_ico", lambda: pytest.fail("should not regenerate ico"))
    monkeypatch.setattr(build, "_refresh_icon_cache", lambda p: pytest.fail("should not refresh icon cache"))

    import cv as _cv
    with pytest.raises(SystemExit) as ei:
        build.main([
            "--version", _cv.VERSION,
            "--distpath", str(dist_dir),
            "--workpath", str(work_dir),
            "--specpath", str(spec_dir),
            "--no-kill",
            "--no-regen-ico",
            "--no-icon-cache",
        ])
    assert ei.value.code == 0
    assert not any(c and str(c[0]).lower() == "taskkill" for c in calls)
    py_cmds = [c for c in calls if c and c[0] == "pyinstaller"]
    assert len(py_cmds) == 1
    cmd = py_cmds[0]
    assert str(dist_dir.resolve()) in cmd
    assert str(work_dir.resolve()) in cmd
    assert str(spec_dir.resolve()) in cmd
    assert (dist_dir / "SHA256SUMS.txt").is_file()


def test_build_custom_distpath_auto_skips_taskkill(tmp_path, monkeypatch):
    build = _load("_test_build_auto_nokill", DESKTOP / "build.py")
    dist_dir = tmp_path / "isolated_dist"
    work_dir = tmp_path / "isolated_work"
    calls: list[list[str]] = []

    def fake_run(cmd, *args, **kwargs):
        calls.append(list(cmd))
        if cmd and cmd[0] == "pyinstaller":
            (dist_dir / "ContextVault.exe").write_bytes(b"fake")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(build, "_regenerate_ico", lambda: None)

    with pytest.raises(SystemExit) as ei:
        build.main([
            "--distpath", str(dist_dir),
            "--workpath", str(work_dir),
            "--no-sha256",
        ])
    assert ei.value.code == 0
    assert not any(c and str(c[0]).lower() == "taskkill" for c in calls)


def test_tray_parse_check_args(tmp_path):
    tray = _load("_test_tray_parse", DESKTOP / "tray_app.py")
    v = tmp_path / "v"
    got_v, got_p = tray._parse_check_args(["--check", "--vault", str(v), "--port", "0"])
    assert got_v == v.resolve()
    assert got_p == 0
    assert tray._parse_check_args(["--check"]) == (None, None)
    with pytest.raises(ValueError):
        tray._parse_check_args(["--check", "--port", "70000"])
    with pytest.raises(ValueError):
        tray._parse_check_args(["--check", "--bogus"])


def test_tray_isolated_run_check_uses_ephemeral_port_and_cleans_up(tmp_path, monkeypatch, capsys):
    tray = _load("_test_tray_check_ok", DESKTOP / "tray_app.py")
    iso_vault = tmp_path / "iso_vault"
    monkeypatch.setattr(tray, "resolve_vault", lambda: pytest.fail("isolated --check must not call resolve_vault"))

    rc = tray.run_check(vault_override=iso_vault, port_override=0)
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "mode: isolated (port=0)" in out
    assert f"version: {tray.cv.VERSION}" in out
    assert "自检结论: OK" in out
    assert (iso_vault / "dashboard.html").is_file()
    # 服务正常退出后应自动清理 serve.json，避免残留文件误导零常驻 MCP
    assert not (iso_vault / "serve.json").exists()
    m_port = re.search(r"127\.0\.0\.1:(\d+)", out)
    assert m_port is not None, out
    port = int(m_port.group(1))
    assert port > 0
    # 服务已关闭，不应残留监听端口
    with pytest.raises(OSError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1)


def test_tray_isolated_run_check_refuses_fallback_on_busy_port(tmp_path, monkeypatch, capsys):
    tray = _load("_test_tray_check_busy", DESKTOP / "tray_app.py")
    iso_vault = tmp_path / "iso_vault"
    # 模拟一个已被占用的端口
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    busy_port = sock.getsockname()[1]
    try:
        # 即使 build_vault_server 抛 OSError (模拟常驻实例占用), 隔离模式也不得回退连接
        def fail_bind(vault, port, token=None):
            raise OSError(f"port {port} in use")

        monkeypatch.setattr(tray.cv, "build_vault_server", fail_bind)
        monkeypatch.setattr(tray, "resolve_vault", lambda: pytest.fail("must not call resolve_vault"))
        rc = tray.run_check(vault_override=iso_vault, port_override=busy_port)
        out = capsys.readouterr().out
        assert rc == 1
        assert "禁止回退连接常驻实例" in out
        assert "自检结论: FAIL" in out
    finally:
        sock.close()


def test_release_version_alignment():
    import cv as _cv
    rel = _load("_test_release_align", DESKTOP / "release.py")
    notes = rel.check_version_alignment(_cv.VERSION, check_site=False)
    assert notes.name == f"release-notes-v{_cv.VERSION}.md"
    assert notes.is_file()
