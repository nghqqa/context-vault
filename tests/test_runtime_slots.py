"""固定底座槽位管理、热更新业务包、自动回滚、资产解析与构建模式回归测试。"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DESKTOP = ROOT / "desktop"
TOOLS = ROOT / "tools"
for _p in (str(DESKTOP), str(TOOLS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import build as desktop_build  # noqa: E402
import cv_ops  # noqa: E402
import cv_ui  # noqa: E402
import runtime_slots as rs  # noqa: E402


def _make_fake_bundle_zip(
    zip_path: Path,
    version: str,
    *,
    min_runtime_version: int = 1,
    tray_script: str = "print('ok')\n",
    extra_entries: list[tuple[str, bytes, int | None]] | None = None,
) -> Path:
    manifest = {
        "version": version,
        "min_runtime_version": min_runtime_version,
        "entry": "desktop/tray_app.py",
    }
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(rs.MANIFEST_NAME, json.dumps(manifest))
        zf.writestr("tools/cv.py", f'VERSION = "{version}"\n')
        zf.writestr("tools/mcp_server.py", "def main(): return 0\n")
        zf.writestr("desktop/tray_app.py", tray_script)
        for name, data, mode in extra_entries or []:
            info = zipfile.ZipInfo(name)
            if mode is not None:
                info.external_attr = (mode & 0xFFFF) << 16
            zf.writestr(info, data)
    return zip_path


def test_validate_version_str_rejects_traversal():
    assert rs.validate_version_str("v0.21.12") == "0.21.12"
    assert rs.validate_version_str("0.22.0-rc1") == "0.22.0-rc1"
    for bad in ("", "..", "../0.22.0", "0.22.0/evil", r"0.22.0\evil", "0.22.0;rm"):
        with pytest.raises(ValueError):
            rs.validate_version_str(bad)


def test_install_bundle_security_guards(tmp_path: Path):
    base = tmp_path / "install"
    base.mkdir()

    # 1) 拦截 ZipSlip 路径穿越
    z_trav = _make_fake_bundle_zip(
        tmp_path / "trav.zip",
        "0.22.0",
        extra_entries=[("../escape.txt", b"boom", None)],
    )
    with pytest.raises(ValueError, match="路径穿越"):
        rs.install_bundle_zip(base, z_trav)

    # 2) 拦截符号链接成员
    z_sym = _make_fake_bundle_zip(
        tmp_path / "sym.zip",
        "0.22.0",
        extra_entries=[("tools/link.py", b"/etc/passwd", stat.S_IFLNK | 0o777)],
    )
    with pytest.raises(ValueError, match="符号链接"):
        rs.install_bundle_zip(base, z_sym)

    # 3) 拦截 min_runtime_version 超出当前底座
    z_future = _make_fake_bundle_zip(
        tmp_path / "future.zip",
        "0.99.0",
        min_runtime_version=rs.RUNTIME_VERSION + 5,
    )
    with pytest.raises(RuntimeError, match="底座 Runtime"):
        rs.install_bundle_zip(base, z_future, runtime_version=rs.RUNTIME_VERSION)


def test_slot_activation_pruning_and_rollback(tmp_path: Path):
    base = tmp_path / "install"
    base.mkdir()

    for ver in ("0.21.11", "0.21.12", "0.21.13"):
        zp = _make_fake_bundle_zip(tmp_path / f"app-{ver}.zip", ver)
        rs.install_bundle_zip(base, zp, expected_version=ver)
        rs.activate_slot(base, ver)

    ptr = rs.read_current_pointer(base)
    assert ptr["active"] == "0.21.13"
    assert ptr["previous"] == "0.21.12"
    assert ptr["pending_verify"] is True
    # 最老的 0.21.11 应被自动清理，保留 active + previous
    assert not (rs.versions_dir(base) / "0.21.11").exists()
    assert (rs.versions_dir(base) / "0.21.12").is_dir()
    assert (rs.versions_dir(base) / "0.21.13").is_dir()

    # 连续快速崩溃 2 次触发自动回滚至 0.21.12
    d1 = rs.record_worker_exit(base, "0.21.13", 1, uptime_sec=1.2)
    assert d1["action"] == "retry"
    d2 = rs.record_worker_exit(base, "0.21.13", 1, uptime_sec=0.8)
    assert d2["action"] == "rollback"
    assert d2["target"] == "0.21.12"
    assert d2["failed"] == "0.21.13"

    ptr_after = rs.read_current_pointer(base)
    assert ptr_after["active"] == "0.21.12"
    assert ptr_after["rolled_back_from"] == "0.21.13"

    # 热切退出码 42 直接返回 reload
    d_reload = rs.record_worker_exit(base, "0.21.12", rs.EXIT_HOT_RELOAD, uptime_sec=2.0)
    assert d_reload["action"] == "reload"


def test_select_release_assets_distinguishes_setup_bundle_and_portable():
    rel = {
        "tag_name": "v0.22.0",
        "html_url": "https://github.com/nghqqa/context-vault/releases/tag/v0.22.0",
        "assets": [
            {
                "name": "ContextVault-Setup-v0.22.0.exe",
                "browser_download_url": "https://example.test/ContextVault-Setup-v0.22.0.exe",
                "digest": "sha256:" + "a" * 64,
            },
            {
                "name": "ContextVault-app-v0.22.0.zip",
                "browser_download_url": "https://example.test/ContextVault-app-v0.22.0.zip",
                "digest": "sha256:" + "b" * 64,
            },
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://example.test/SHA256SUMS.txt",
            },
        ],
    }
    parsed = cv_ops.select_release_assets(rel)
    assert parsed["version"] == "0.22.0"
    assert parsed["setup_name"] == "ContextVault-Setup-v0.22.0.exe"
    assert parsed["setup_digest"] == "a" * 64
    assert parsed["bundle_name"] == "ContextVault-app-v0.22.0.zip"
    assert parsed["bundle_digest"] == "b" * 64
    # 不能把 Setup.exe 错当成便携单文件 ContextVault.exe
    assert parsed["exe_url"] == ""
    assert parsed["checksum_name"] == "SHA256SUMS.txt"


def test_launcher_e2e_hot_reload_and_crash_rollback(tmp_path: Path):
    """端到端验证 launcher.py 守护进程：v1.0.0 -> 热切(42) -> v1.0.1 -> 崩溃2次自动回滚 -> v1.0.0。"""
    base = tmp_path / "runtime_root"
    base.mkdir()
    trace_file = tmp_path / "trace.log"

    script_v1 = (
        "import os, pathlib, sys\n"
        f"tf = pathlib.Path({str(trace_file)!r})\n"
        "rb = os.environ.get('CV_ROLLBACK_NOTICE', '')\n"
        "with tf.open('a', encoding='utf-8') as f:\n"
        "    f.write(f'run:1.0.0:rb={rb}\\n')\n"
        "if not rb:\n"
        "    sys.path.insert(0, str(pathlib.Path(os.environ['CV_RUNTIME_ROOT']).parent))\n"
        f"    sys.path.insert(0, {str(DESKTOP)!r})\n"
        "    import runtime_slots as _rs\n"
        "    _rs.activate_slot(pathlib.Path(os.environ['CV_RUNTIME_ROOT']), '1.0.1')\n"
        "    raise SystemExit(_rs.EXIT_HOT_RELOAD)\n"
        "raise SystemExit(0)\n"
    )
    script_v2_crash = (
        "import pathlib\n"
        f"tf = pathlib.Path({str(trace_file)!r})\n"
        "with tf.open('a', encoding='utf-8') as f:\n"
        "    f.write('run:1.0.1:crash\\n')\n"
        "raise SystemExit(1)\n"
    )

    z1 = _make_fake_bundle_zip(tmp_path / "v1.zip", "1.0.0", tray_script=script_v1)
    z2 = _make_fake_bundle_zip(tmp_path / "v2.zip", "1.0.1", tray_script=script_v2_crash)
    rs.install_bundle_zip(base, z1, expected_version="1.0.0")
    rs.install_bundle_zip(base, z2, expected_version="1.0.1")
    rs.write_current_pointer(base, "1.0.0", pending_verify=False)

    env = os.environ.copy()
    env["CV_RUNTIME_ROOT"] = str(base)
    env["CV_NO_WINDOW"] = "1"
    res = subprocess.run(
        [sys.executable, str(DESKTOP / "launcher.py")],
        cwd=str(base),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, res.stderr
    lines = trace_file.read_text(encoding="utf-8").splitlines()
    assert lines == [
        "run:1.0.0:rb=",
        "run:1.0.1:crash",
        "run:1.0.1:crash",
        "run:1.0.0:rb=1.0.1->1.0.0",
    ]
    assert rs.read_current_pointer(base)["active"] == "1.0.0"


def test_build_app_bundle_and_slot_ui_resolution(tmp_path: Path, monkeypatch):
    import cv as _cv
    ver = str(_cv.VERSION).lstrip("vV")
    zp = desktop_build.build_app_bundle(ver, tmp_path / "dist")
    assert zp.is_file()
    assert zp.stat().st_size < 2 * 1024 * 1024  # 应远小于 2 MiB（实际 ~800 KiB）

    base = tmp_path / "rt"
    base.mkdir()
    info = rs.install_bundle_zip(base, zp, expected_version=ver)
    slot_dir = Path(info["slot_dir"])
    assert (slot_dir / "tools" / "ui" / "console.html").is_file()
    assert (slot_dir / "plugins" / "context-vault-agy" / "plugin.json").is_file()

    monkeypatch.setenv("CV_APP_ROOT", str(slot_dir))
    assert cv_ui.ui_dir().resolve() == (slot_dir / "tools" / "ui").resolve()
    assert cv_ops._agy_plugin_source_dir().resolve() == (slot_dir / "plugins" / "context-vault-agy").resolve()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows tray popover")
def test_tray_popover_renders_ready_update_badge():
    pytest.importorskip("PIL")
    import cv as _cv
    import tray_ui

    ver = str(_cv.VERSION).lstrip("vV")
    # 校验托盘浮窗渲染兼容 ready_update_version 强调态
    model = tray_ui.TrayPopoverModel(
        version=ver,
        port=8791,
        snapshots=12,
        service_on=True,
        sync_on=True,
        syncing=False,
        last_sync_label="刚刚",
        autostart=False,
        frozen=True,
        dark=True,
        ready_update_version="0.22.0",
    )
    img, hits, _ = tray_ui.render_popover_card(model, scale=1.0)
    assert img.width > 0 and "check_update" in hits


def test_in_app_update_http_endpoints(tmp_path: Path):
    """验证 /healthz 版本号与 /ops/update/status|check|apply 三个应用内热更新接口。"""
    import threading
    import urllib.request
    import cv as _cv

    vault = tmp_path / "vault"
    vault.mkdir()
    srv, _ = _cv.build_vault_server(vault, 0, defer_index=True, strict_port=True)
    port = srv.server_address[1]
    called = {"check": 0, "apply": 0}
    srv.get_update_status = lambda: {
        "current_version": str(_cv.VERSION),
        "runtime_mode": True,
        "runtime_version": rs.RUNTIME_VERSION,
        "desktop_window": True,
        "checking": False,
        "applying": False,
        "ready_update": {"kind": "hot", "version": "9.9.9", "size_bytes": 874000},
    }
    def _mock_check():
        called["check"] += 1
        return {**srv.get_update_status(), "up_to_date": False, "message": "ok"}
    def _mock_apply():
        called["apply"] += 1
        return {"ok": True, "kind": "hot", "reloading": True, "target_version": "9.9.9"}
    srv.check_update_now = _mock_check
    srv.apply_hot_update = _mock_apply

    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/healthz", timeout=3) as r:
            h = json.loads(r.read().decode("utf-8"))
        assert h["status"] == "ok"
        assert h["version"] == str(_cv.VERSION).lstrip("vV")

        with opener.open(f"http://127.0.0.1:{port}/ops/update/status", timeout=3) as r:
            st = json.loads(r.read().decode("utf-8"))
        assert st["runtime_mode"] is True
        assert st["desktop_window"] is True
        assert st["ready_update"]["version"] == "9.9.9"

        req_c = urllib.request.Request(
            f"http://127.0.0.1:{port}/ops/update/check",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with opener.open(req_c, timeout=3) as r:
            cr = json.loads(r.read().decode("utf-8"))
        assert cr["up_to_date"] is False and called["check"] == 1

        req_a = urllib.request.Request(
            f"http://127.0.0.1:{port}/ops/update/apply",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with opener.open(req_a, timeout=3) as r:
            ar = json.loads(r.read().decode("utf-8"))
        assert ar["ok"] is True and ar["reloading"] is True and called["apply"] == 1
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=3)

