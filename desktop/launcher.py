#!/usr/bin/env python3
"""Context Vault 固定运行时底座启动器（PyInstaller --onedir 唯一入口）。

职责极简、与业务逻辑彻底解耦（除非升级 Python/原生 DLL，否则无需重打底座）：
1. 读取 <install_root>/app/current.json 定位当前激活槽位（app/versions/<ver>/）；
2. --mcp / --check / --isolated-test / --tray-worker：将槽位 tools/ 与 desktop/
   插入 sys.path[0] 并原地运行，零额外守护进程开销；
3. 默认双击启动模式：运行极简无 UI 守护循环，拉起 --tray-worker 子进程；
   - 收到 EXIT_HOT_RELOAD (42)：~0.3s 拉起新激活槽位，免 .bat、免替换 EXE；
   - 新槽位连续快速崩溃：自动回滚至 previous 槽位并携带 CV_ROLLBACK_NOTICE 通知用户。
"""
from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
import time
import traceback
from pathlib import Path

_DESKTOP_DIR = Path(__file__).resolve().parent
if str(_DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(_DESKTOP_DIR))

import runtime_slots as rs  # noqa: E402


def _base_dir() -> Path:
    env_root = (os.environ.get("CV_RUNTIME_ROOT") or "").strip()
    if env_root:
        return Path(env_root).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return _DESKTOP_DIR.parent


def _launcher_log(base: Path, msg: str) -> None:
    try:
        log_dir = Path.home() / ".context-vault" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with (log_dir / "launcher.log").open("a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] {msg}\n")
    except OSError:
        pass


def _extract_slot_arg(argv: list[str]) -> tuple[str | None, list[str]]:
    slot_ver: str | None = None
    rest: list[str] = []
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--slot" and i + 1 < len(argv):
            slot_ver = argv[i + 1]
            i += 2
            continue
        if tok.startswith("--slot="):
            slot_ver = tok.split("=", 1)[1]
            i += 1
            continue
        rest.append(tok)
        i += 1
    return slot_ver, rest


def _prepare_slot_env(base: Path, ver: str, slot_dir: Path) -> None:
    tools_dir = str((slot_dir / "tools").resolve())
    desktop_dir = str((slot_dir / "desktop").resolve())
    # 确保激活槽位优先于任何冻结包或宿主源码目录
    for p in (desktop_dir, tools_dir):
        while p in sys.path:
            sys.path.remove(p)
        sys.path.insert(0, p)
    os.environ["CV_RUNTIME_VERSION"] = str(rs.RUNTIME_VERSION)
    os.environ["CV_RUNTIME_ROOT"] = str(base.resolve())
    os.environ["CV_RUNTIME_EXE"] = str(Path(sys.executable).resolve())
    os.environ["CV_APP_ROOT"] = str(slot_dir.resolve())
    os.environ["CV_APP_VERSION"] = str(ver)


def _exec_in_slot(base: Path, slot_override: str | None, pass_argv: list[str]) -> int:
    ver, slot_dir, _ = rs.resolve_active_slot(base, explicit_slot=slot_override)
    _prepare_slot_env(base, ver, slot_dir)

    if "--mcp" in pass_argv:
        clean_argv = [sys.argv[0]] + [a for a in pass_argv if a != "--mcp"]
        sys.argv = clean_argv
        import importlib
        mcp_mod = importlib.import_module("mcp_server")
        rc = mcp_mod.main()
        return int(rc or 0)

    entry = slot_dir / "desktop" / "tray_app.py"
    sys.argv = [str(entry), *pass_argv]
    try:
        runpy.run_path(str(entry), run_name="__main__")
        return 0
    except SystemExit as exc:
        if exc.code is None:
            return 0
        if isinstance(exc.code, int):
            return exc.code
        print(exc.code, file=sys.stderr)
        return 1


def _build_worker_cmd(pass_argv: list[str]) -> list[str]:
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).resolve()), "--tray-worker", *pass_argv]
    return [sys.executable, str(Path(__file__).resolve()), "--tray-worker", *pass_argv]


def _run_supervisor(base: Path, pass_argv: list[str]) -> int:
    """无 UI 守护循环：处理热更新切换 (42) 与启动快速崩溃自动回滚。"""
    rollback_notice = ""
    while True:
        try:
            ver, slot_dir, _ = rs.resolve_active_slot(base)
        except Exception as exc:
            _launcher_log(base, f"resolve_active_slot failed: {exc}")
            return 1

        env = os.environ.copy()
        env["CV_RUNTIME_VERSION"] = str(rs.RUNTIME_VERSION)
        env["CV_RUNTIME_ROOT"] = str(base.resolve())
        env["CV_RUNTIME_EXE"] = str(Path(sys.executable).resolve())
        env["CV_APP_ROOT"] = str(slot_dir.resolve())
        env["CV_APP_VERSION"] = str(ver)
        if rollback_notice:
            env["CV_ROLLBACK_NOTICE"] = rollback_notice
            rollback_notice = ""
        else:
            env.pop("CV_ROLLBACK_NOTICE", None)

        cmd = _build_worker_cmd(pass_argv)
        _launcher_log(base, f"spawn tray-worker v{ver}: {cmd}")
        t0 = time.monotonic()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        proc = subprocess.Popen(cmd, cwd=str(base), env=env, creationflags=flags)
        rc = proc.wait()
        uptime = time.monotonic() - t0

        decision = rs.record_worker_exit(base, ver, rc, uptime)
        action = decision.get("action")
        _launcher_log(base, f"worker v{ver} exited rc={rc} uptime={uptime:.2f}s -> {decision}")

        if action == "reload":
            time.sleep(0.15)
            continue
        if action == "rollback":
            rollback_notice = f"{decision.get('failed', '')}->{decision.get('target', '')}"
            time.sleep(0.3)
            continue
        if action == "retry":
            time.sleep(0.5)
            continue
        return int(decision.get("code", rc))


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    base = _base_dir()
    slot_override, rest = _extract_slot_arg(raw_argv)

    if "--runtime-info" in rest:
        ptr = rs.read_current_pointer(base)
        info = {
            "runtime_version": rs.RUNTIME_VERSION,
            "install_root": str(base),
            "is_runtime_install": rs.is_runtime_install(base),
            "exe": str(Path(sys.executable).resolve()),
            "pointer": ptr,
            "valid_slots": rs.list_valid_slots(base),
        }
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    direct_modes = ("--tray-worker", "--mcp", "--check", "--isolated-test")
    is_direct = any(flag in rest for flag in direct_modes) or (slot_override is not None)
    if is_direct:
        pass_argv = [a for a in rest if a != "--tray-worker"]
        return _exec_in_slot(base, slot_override, pass_argv)

    return _run_supervisor(base, rest)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        _launcher_log(_base_dir(), "launcher fatal:\n" + traceback.format_exc())
        raise
