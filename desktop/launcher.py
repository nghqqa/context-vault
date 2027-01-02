#!/usr/bin/env python3
"""Context Vault 固定运行时底座启动器（原生桌面窗口宿主 + 热更新守护底座）。

职责与业务逻辑彻底解耦（除非升级 Python/原生 DLL/窗口底座，否则无需重打 EXE）：
1. 读取 <install_root>/app/current.json 定位当前激活槽位（app/versions/<ver>/）；
2. --mcp / --check / --isolated-test / --tray-worker：将槽位 tools/ 与 desktop/
   插入 sys.path[0] 并原地运行，零额外守护进程开销；
3. 默认双击启动模式：
   - 若本机已有桌面底座在运行，直接唤起现有原生窗口并退出（< 30ms）；
   - 否则在主线程托管原生 Edge WebView2 桌面窗口（pywebview，点关闭默认隐藏到托盘，
     双击图标或点托盘左键瞬间唤回，不再跳转外部浏览器）；
   - 后台守护线程托管 --tray-worker 子进程：
     * 收到 EXIT_HOT_RELOAD (42)：**原生窗口不关闭、不闪烁**，~0.15s 拉起新激活槽位；
     * 新槽位连续快速崩溃 2 次：自动回滚至 previous 槽位并通知用户；
     * 收到 0（托盘点退出）：优雅关闭原生窗口并结束应用。
"""
from __future__ import annotations

import json
import os
import runpy
import secrets
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_DESKTOP_DIR = Path(__file__).resolve().parent
if str(_DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(_DESKTOP_DIR))

import runtime_slots as rs  # noqa: E402

WINDOW_CTL_FILE = "window_ctl.json"

_BOOT_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="color-scheme" content="light dark">
<title>Context Vault</title>
<style>
  :root{--bg:#f4f4f2;--card:#ffffff;--ink:#0a0a0a;--muted:#666662;--line:#d4d4d0;--acc:#e1251b}
  @media (prefers-color-scheme: dark){
    :root{--bg:#18191b;--card:#202225;--ink:#ededeb;--muted:#9aa0a8;--line:#383c42;--acc:#ff786e}
  }
  *{box-sizing:border-box;margin:0;padding:0}
  body{height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--ink);
       font:14px/1.6 "Segoe UI Variable Text","Microsoft YaHei UI",system-ui,sans-serif}
  .box{width:360px;padding:28px 26px;background:var(--card);border:1px solid var(--line);
       border-radius:4px;text-align:center}
  .logo{width:36px;height:36px;margin:0 auto 14px;display:block}
  h1{font-size:17px;font-weight:650;margin-bottom:6px;letter-spacing:.01em}
  p{font-size:13px;color:var(--muted)}
  .bar{height:2px;background:var(--line);margin-top:18px;overflow:hidden;border-radius:2px}
  .bar i{display:block;height:100%;width:42%;background:var(--acc);animation:slide 1.1s ease-in-out infinite}
  @keyframes slide{0%{transform:translateX(-110%)}100%{transform:translateX(260%)}}
</style>
</head>
<body>
  <div class="box">
    <svg class="logo" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect x="1.5" y="1.5" width="21" height="21" rx="3" fill="#16181c"/>
      <path d="M7 4.8H18a1 1 0 0 1 1 1V7.9H9.3a.8.8 0 0 0-.8.8v6.6a.8.8 0 0 0 .8.8H19v2.1a1 1 0 0 1-1 1H7a2 2 0 0 1-2-2V6.8a2 2 0 0 1 2-2Z" fill="#ffffff"/>
      <rect x="10.8" y="10.2" width="8.2" height="3.6" rx="0.7" fill="#e1251b"/>
    </svg>
    <h1>Context Vault</h1>
    <p>正在连接本地资产库与热索引服务…</p>
    <div class="bar"><i></i></div>
  </div>
</body>
</html>
"""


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


def _no_proxy_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _window_ctl_path(base: Path) -> Path:
    return rs.app_dir(base) / WINDOW_CTL_FILE


def _post_window_ctl(url: str, token: str, endpoint: str, payload: dict | None = None, timeout: float = 1.2) -> bool:
    data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url.rstrip("/") + endpoint,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-CV-Ctl-Token": token,
        },
    )
    try:
        with _no_proxy_opener().open(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def _try_wake_existing_window(base: Path, *, show_window: bool = True) -> bool:
    """若已有底座窗口实例在运行，发控制指令唤起窗口并立即返回 True。"""
    p = _window_ctl_path(base)
    if not p.is_file():
        return False
    try:
        info = json.loads(p.read_text(encoding="utf-8"))
        url = str(info.get("url") or "").strip()
        tok = str(info.get("token") or "").strip()
    except (OSError, ValueError):
        return False
    if not url or not tok:
        return False
    if show_window:
        return _post_window_ctl(url, tok, "/show", {})
    return _post_window_ctl(url, tok, "/ping", {})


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
    for p in (desktop_dir, tools_dir):
        while p in sys.path:
            sys.path.remove(p)
        sys.path.insert(0, p)
    os.environ["CV_RUNTIME_VERSION"] = str(rs.RUNTIME_VERSION)
    os.environ["CV_RUNTIME_ROOT"] = str(base.resolve())
    os.environ["CV_RUNTIME_EXE"] = str(Path(sys.executable).resolve())
    os.environ["CV_APP_ROOT"] = str(slot_dir.resolve())
    os.environ["CV_APP_VERSION"] = str(ver)


def _exec_run_script(script_args: list[str]) -> int:
    """以底座内置标准库运行时原地执行独立 Python 脚本（供无系统 Python 时的 AGY 插件 Hook/Sidecar 使用）。"""
    if not script_args:
        print("usage: ContextVault.exe --run-script <script.py> [args...]", file=sys.stderr)
        return 2
    script = Path(script_args[0]).expanduser().resolve()
    if not script.is_file():
        print(f"script not found: {script}", file=sys.stderr)
        return 2
    parent_str = str(script.parent)
    if parent_str not in sys.path:
        sys.path.insert(0, parent_str)
    sys.argv = [str(script), *script_args[1:]]
    try:
        runpy.run_path(str(script), run_name="__main__")
        return 0
    except SystemExit as exc:
        if exc.code is None:
            return 0
        if isinstance(exc.code, int):
            return exc.code
        print(exc.code, file=sys.stderr)
        return 1


def _exec_in_slot(base: Path, slot_override: str | None, pass_argv: list[str]) -> int:
    ver, slot_dir, _ = rs.resolve_active_slot(base, explicit_slot=slot_override)
    _prepare_slot_env(base, ver, slot_dir)

    if pass_argv and pass_argv[0] == "--cli":
        sys.argv = ["cv", *pass_argv[1:]]
        import importlib
        cv_mod = importlib.import_module("cv")
        try:
            rc = cv_mod.main()
            return int(rc or 0)
        except SystemExit as exc:
            if exc.code is None:
                return 0
            if isinstance(exc.code, int):
                return exc.code
            print(exc.code, file=sys.stderr)
            return 1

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


def _read_close_to_tray() -> bool:
    """读取用户是否希望点窗口关闭时缩进托盘常驻（默认 True；设为 False 时关闭窗口即彻底退出）。"""
    cfg_path = Path.home() / ".context-vault" / "config.json"
    if not cfg_path.is_file():
        return True
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "close_to_tray" in data:
            return bool(data["close_to_tray"])
    except (OSError, ValueError):
        pass
    return True


def _run_supervisor_loop(
    base: Path,
    pass_argv: list[str],
    *,
    extra_env: dict[str, str] | None = None,
    stop_event: threading.Event | None = None,
    on_final_exit=None,
    worker_ref: list | None = None,
) -> int:
    """无 UI 守护循环：处理热更新切换 (42) 与启动快速崩溃自动回滚。"""
    rollback_notice = ""
    final_rc = 0
    while True:
        if stop_event is not None and stop_event.is_set():
            final_rc = 0
            break
        try:
            ver, slot_dir, _ = rs.resolve_active_slot(base)
        except Exception as exc:
            _launcher_log(base, f"resolve_active_slot failed: {exc}")
            final_rc = 1
            break

        env = os.environ.copy()
        env["CV_RUNTIME_VERSION"] = str(rs.RUNTIME_VERSION)
        env["CV_RUNTIME_ROOT"] = str(base.resolve())
        env["CV_RUNTIME_EXE"] = str(Path(sys.executable).resolve())
        env["CV_APP_ROOT"] = str(slot_dir.resolve())
        env["CV_APP_VERSION"] = str(ver)
        if extra_env:
            env.update(extra_env)
        if rollback_notice:
            env["CV_ROLLBACK_NOTICE"] = rollback_notice
            rollback_notice = ""
        else:
            env.pop("CV_ROLLBACK_NOTICE", None)

        cmd = _build_worker_cmd(pass_argv)
        _launcher_log(base, f"spawn tray-worker v{ver}: {cmd}")
        t0 = time.monotonic()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        use_stdin_quit = bool(extra_env and extra_env.get("CV_LAUNCHER_STDIN_QUIT") == "1")
        proc = subprocess.Popen(
            cmd,
            cwd=str(base),
            env=env,
            creationflags=flags,
            stdin=subprocess.PIPE if use_stdin_quit else None,
        )
        if worker_ref is not None:
            worker_ref[0] = proc
        rc = proc.wait()
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass
        if worker_ref is not None and worker_ref[0] is proc:
            worker_ref[0] = None
        uptime = time.monotonic() - t0

        if stop_event is not None and stop_event.is_set():
            final_rc = 0
            break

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
        final_rc = int(decision.get("code", rc))
        break

    if on_final_exit is not None:
        try:
            on_final_exit(final_rc)
        except Exception:
            pass
    return final_rc


def _can_use_desktop_window(rest: list[str]) -> bool:
    if os.name != "nt":
        return False
    if "--no-window" in rest or "--browser" in rest:
        return False
    if (os.environ.get("CV_NO_WINDOW") or "").strip().lower() in ("1", "true", "yes"):
        return False
    try:
        import webview  # noqa: F401
        return True
    except Exception:
        return False


def _run_desktop_host(base: Path, pass_argv: list[str], *, start_minimized: bool) -> int:
    """在主线程托管原生 WebView2 桌面窗口，后台守护线程管理热更新业务槽位。"""
    import webview

    ctl_token = secrets.token_hex(16)
    stop_event = threading.Event()
    win_lock = threading.Lock()
    state = {
        "allow_close": False,
        "window": None,
        "current_url": "",
        "visible": not start_minimized,
        "ready": threading.Event(),
        "final_rc": 0,
    }

    def _safe_show(url: str = "") -> None:
        win = state["window"]
        if win is None:
            return
        with win_lock:
            if url and url != state["current_url"]:
                state["current_url"] = url
                try:
                    win.load_url(url)
                except Exception as exc:
                    _launcher_log(base, f"window load_url error: {exc}")
            try:
                win.show()
                state["visible"] = True
            except Exception as exc:
                _launcher_log(base, f"window show error: {exc}")
            try:
                win.restore()
            except Exception:
                pass

    def _safe_navigate(url: str, *, reveal: bool = False) -> None:
        win = state["window"]
        if win is None or not url:
            return
        with win_lock:
            if url != state["current_url"]:
                state["current_url"] = url
                try:
                    win.load_url(url)
                except Exception as exc:
                    _launcher_log(base, f"window navigate error: {exc}")
            if reveal and not state["visible"]:
                try:
                    win.show()
                    state["visible"] = True
                except Exception as exc:
                    _launcher_log(base, f"window reveal error: {exc}")

    def _safe_hide() -> None:
        win = state["window"]
        if win is None:
            return
        with win_lock:
            try:
                win.hide()
                state["visible"] = False
            except Exception as exc:
                _launcher_log(base, f"window hide error: {exc}")

    def _safe_destroy(rc: int = 0) -> None:
        state["final_rc"] = rc
        state["allow_close"] = True
        win = state["window"]
        if win is not None:
            with win_lock:
                try:
                    win.destroy()
                except Exception:
                    pass

    class _CtlHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_POST(self):
            if self.headers.get("X-CV-Ctl-Token") != ctl_token:
                self.send_response(403)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length") or "0")
            body = {}
            if 0 < length <= 65536:
                try:
                    body = json.loads(self.rfile.read(length).decode("utf-8"))
                except Exception:
                    body = {}
            path = self.path.split("?", 1)[0]
            url = str(body.get("url") or "").strip()
            if path == "/ping":
                self.send_response(200)
                self.end_headers()
                return
            if path == "/show":
                state["ready"].wait(timeout=4.0)
                threading.Thread(target=_safe_show, args=(url,), daemon=True).start()
                self.send_response(200)
                self.end_headers()
                return
            if path == "/navigate":
                state["ready"].wait(timeout=4.0)
                reveal = bool(body.get("reveal", False))
                threading.Thread(target=_safe_navigate, args=(url,), kwargs={"reveal": reveal}, daemon=True).start()
                self.send_response(200)
                self.end_headers()
                return
            if path == "/hide":
                threading.Thread(target=_safe_hide, daemon=True).start()
                self.send_response(200)
                self.end_headers()
                return
            if path == "/quit":
                stop_event.set()
                threading.Thread(target=_safe_destroy, args=(0,), daemon=True).start()
                self.send_response(200)
                self.end_headers()
                return
            self.send_response(404)
            self.end_headers()

    ctl_srv = ThreadingHTTPServer(("127.0.0.1", 0), _CtlHandler)
    ctl_port = ctl_srv.server_address[1]
    ctl_url = f"http://127.0.0.1:{ctl_port}"
    ctl_thread = threading.Thread(target=ctl_srv.serve_forever, name="launcher-ctl", daemon=True)
    ctl_thread.start()

    ctl_file = _window_ctl_path(base)
    try:
        rs.atomic_write_json(ctl_file, {"url": ctl_url, "token": ctl_token, "pid": os.getpid()})
    except OSError as exc:
        _launcher_log(base, f"write window_ctl.json error: {exc}")

    extra_env = {
        "CV_WINDOW_CTL_URL": ctl_url,
        "CV_WINDOW_CTL_TOKEN": ctl_token,
        "CV_DESKTOP_WINDOW": "1",
        "CV_WINDOW_START_MINIMIZED": "1" if start_minimized else "0",
        "CV_LAUNCHER_STDIN_QUIT": "1",
    }

    win = webview.create_window(
        "Context Vault",
        html=_BOOT_HTML,
        width=1320,
        height=860,
        min_size=(960, 640),
        hidden=start_minimized,
    )
    state["window"] = win

    worker_ref: list = [None]

    def _signal_worker_quit(*, wait_sec: float = 0.0) -> None:
        """向 tray-worker 发送优雅退出指令（触发 stop_all + icon.stop），仅超时时强杀兜底。"""
        proc = worker_ref[0]
        if proc is None:
            return
        if proc.poll() is not None:
            return
        if proc.stdin is not None:
            try:
                proc.stdin.write(b"QUIT\n")
                proc.stdin.flush()
            except OSError:
                pass
            try:
                proc.stdin.close()
            except OSError:
                pass
        if wait_sec > 0:
            try:
                proc.wait(timeout=wait_sec)
            except subprocess.TimeoutExpired:
                try:
                    proc.terminate()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=2.0)
                except Exception:
                    pass

    def _on_closing():
        if state["allow_close"]:
            return True
        if not _read_close_to_tray():
            # 用户选择「关闭窗口即直接退出，不留后台常驻」：先发优雅退出信号，finally 中等待收敛
            stop_event.set()
            state["allow_close"] = True
            _signal_worker_quit(wait_sec=0.0)
            return True
        # 在独立线程异步触发 hide()，避免在 WinForms WM_CLOSE 回调内同步 Invoke 重入卡死
        def _defer_hide():
            time.sleep(0.03)
            _safe_hide()
        threading.Thread(target=_defer_hide, daemon=True).start()
        return False

    win.events.closing += _on_closing

    def _on_started():
        state["ready"].set()
        sup = threading.Thread(
            target=_run_supervisor_loop,
            args=(base, pass_argv),
            kwargs={
                "extra_env": extra_env,
                "stop_event": stop_event,
                "on_final_exit": _safe_destroy,
                "worker_ref": worker_ref,
            },
            name="launcher-supervisor",
            daemon=True,
        )
        sup.start()

    icon_file = None
    try:
        _, slot_dir, _ = rs.resolve_active_slot(base)
        cand_ico = slot_dir / "desktop" / "assets" / "icon.ico"
        if cand_ico.is_file():
            icon_file = str(cand_ico)
    except Exception:
        pass

    wv_storage = Path.home() / ".context-vault" / "webview2"
    try:
        wv_storage.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

    try:
        start_kwargs = {
            "gui": "edgechromium",
            "private_mode": False,
            "storage_path": str(wv_storage),
        }
        if icon_file:
            start_kwargs["icon"] = icon_file
        try:
            webview.start(_on_started, **start_kwargs)
        except TypeError:
            start_kwargs.pop("icon", None)
            webview.start(_on_started, **start_kwargs)
    finally:
        stop_event.set()
        _signal_worker_quit(wait_sec=8.0)
        try:
            ctl_srv.shutdown()
            ctl_srv.server_close()
        except Exception:
            pass
        try:
            if ctl_file.is_file():
                cur = json.loads(ctl_file.read_text(encoding="utf-8"))
                if cur.get("pid") == os.getpid():
                    ctl_file.unlink()
        except OSError:
            pass
    return int(state["final_rc"])


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    base = _base_dir()
    slot_override, rest = _extract_slot_arg(raw_argv)

    if rest and rest[0] == "--run-script":
        return _exec_run_script(rest[1:])

    if "--runtime-info" in rest:
        ptr = rs.read_current_pointer(base)
        info = {
            "runtime_version": rs.RUNTIME_VERSION,
            "install_root": str(base),
            "is_runtime_install": rs.is_runtime_install(base),
            "exe": str(Path(sys.executable).resolve()),
            "desktop_window_capable": _can_use_desktop_window([]),
            "script_runner": True,
            "cli_runner": True,
            "pointer": ptr,
            "valid_slots": rs.list_valid_slots(base),
        }
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    direct_modes = ("--tray-worker", "--mcp", "--cli", "--check", "--isolated-test")
    is_direct = any(flag in rest for flag in direct_modes) or (slot_override is not None)
    if is_direct:
        if rest and rest[0] == "--cli":
            return _exec_in_slot(base, slot_override, rest)
        pass_argv = [a for a in rest if a != "--tray-worker"]
        return _exec_in_slot(base, slot_override, pass_argv)

    start_minimized = ("--minimized" in rest) or ("--tray-only" in rest)
    worker_argv = [a for a in rest if a not in ("--minimized", "--tray-only", "--no-window", "--browser")]

    if _can_use_desktop_window(rest):
        # 单实例快速唤起：若主窗口底座已在运行，直接把现有窗口唤到前台
        if _try_wake_existing_window(base, show_window=not start_minimized):
            return 0
        return _run_desktop_host(base, worker_argv, start_minimized=start_minimized)

    return _run_supervisor_loop(base, worker_argv)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        _launcher_log(_base_dir(), "launcher fatal:\n" + traceback.format_exc())
        raise
