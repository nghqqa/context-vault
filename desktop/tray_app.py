#!/usr/bin/env python3
"""Context Vault — Windows 开源托盘常驻程序.

打包: python desktop/build.py (PyInstaller 单文件, ContextVault.exe)
形态: 托盘图标 + 右键菜单, 后台双线程复用开源 cv.py 引擎:
    ① 常驻热索引服务 (cv serve, 127.0.0.1:8791, Web 控制台 + MCP 自动联动)
    ② 周期自动入库 (cv sync 增量同步、记忆提取、本地账本直采与每日自动备份)

无头自检 (CI/无桌面环境): ContextVault.exe --check
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS))
import cv  # noqa: E402  开源引擎 (同仓库 tools/cv.py)
import cv_ledger  # noqa: E402  本地多端账本 (usage_events 直采)

APP_NAME = "ContextVault"
_ICON = None  # run_tray 注册后, toast 走 pystray 气泡 (零 subprocess, 不弹 cmd 窗)


def toast(title: str, msg: str):
    if _ICON is not None:
        try:
            _ICON.notify(msg, title)  # 托盘气泡: 不 spawn powershell
            return
        except Exception:
            pass
    cv.toast(title, msg)  # CLI/无托盘回退 (cv.toast 已带 CREATE_NO_WINDOW)
SYNC_INTERVAL = 120    # 自动入库周期 (秒): 会话资产近实时入库
MEMORY_EVERY = 5      # 记忆提取每 N 轮 sync 跑一次 (较贵的全量重扫, ~10 分钟)
SERVICE_PORT = 8791
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


# ---------------- 定位 vault 与日志 ----------------

def _user_config_paths():
    home_dir = Path.home() / ".context-vault"
    return home_dir, home_dir / "config.json"


def _has_vault_db(p: Path) -> bool:
    try:
        return p.is_dir() and (p / "vault.db").is_file()
    except OSError:
        return False


def _save_vault_pointer(vault: Path) -> None:
    """将已确认的正本 vault 路径记录到 ~/.context-vault/config.json, 便于任意位置启动 exe."""
    try:
        home_dir, cfg_path = _user_config_paths()
        target = str(vault.resolve())
        home_dir.mkdir(parents=True, exist_ok=True)
        if cfg_path.is_file():
            try:
                cur = json.loads(cfg_path.read_text(encoding="utf-8"))
                if isinstance(cur, dict) and cur.get("vault") == target:
                    return
            except (OSError, ValueError):
                pass
        cv.atomic_write_text(
            cfg_path,
            json.dumps({"vault": target}, ensure_ascii=False, indent=2) + "\n",
        )
    except Exception:
        pass


def _discover_mcp_vaults():
    """从已安装的 MCP 客户端配置提取 --vault 参数指向的主库目录."""
    import re
    home = Path.home()
    found = []
    for cfg in (
        home / ".gemini" / "antigravity" / "mcp_config.json",
        home / ".gemini" / "config" / "mcp_config.json",
        home / ".cursor" / "mcp.json",
        home / ".claude.json",
    ):
        try:
            if not cfg.is_file():
                continue
            data = json.loads(cfg.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        stacks = [data]
        while stacks:
            node = stacks.pop()
            if not isinstance(node, dict):
                continue
            ms = node.get("mcpServers")
            if isinstance(ms, dict):
                entry = ms.get("context-vault")
                if isinstance(entry, dict):
                    args = entry.get("args") or []
                    if isinstance(args, list):
                        for i, tok in enumerate(args[:-1]):
                            if tok == "--vault" and isinstance(args[i + 1], str):
                                found.append(Path(args[i + 1]).expanduser())
            for v in node.values():
                if isinstance(v, dict):
                    stacks.append(v)
    codex_cfg = home / ".codex" / "config.toml"
    try:
        if codex_cfg.is_file():
            txt = codex_cfg.read_text(encoding="utf-8")
            for m in re.finditer(r'["\']--vault["\']\s*,\s*["\']([^"\']+)["\']', txt):
                found.append(Path(m.group(1).replace("\\\\", "\\")).expanduser())
    except OSError:
        pass
    return found


def resolve_vault() -> Path:
    env = (os.environ.get("CV_VAULT") or "").strip()
    if env:
        d = Path(env).expanduser()
        d.mkdir(parents=True, exist_ok=True)
        return d

    frozen = bool(getattr(sys, "frozen", False))
    exe_dir = Path(sys.executable).resolve().parent if frozen else None
    try:
        cwd_resolved = Path.cwd().resolve()
    except OSError:
        cwd_resolved = Path.cwd()

    # 1) 从含有效 vault/vault.db 的工程目录启动 (排除冻结 exe 旁边的副本陷阱)
    cwd_vault = cwd_resolved / "vault"
    if _has_vault_db(cwd_vault) and (exe_dir is None or cwd_resolved != exe_dir):
        _save_vault_pointer(cwd_vault)
        return cwd_vault

    # 2) 用户级正本指针 (~/.context-vault/config.json): 保证 exe 复制到桌面或开机自启(System32)都能命中主库
    home_dir, cfg_path = _user_config_paths()
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(cfg, dict) and isinstance(cfg.get("vault"), str) and cfg["vault"].strip():
                saved = Path(cfg["vault"]).expanduser()
                if _has_vault_db(saved):
                    return saved
        except (OSError, ValueError):
            pass

    # 3) 从 dist/ 直接启动时检查仓库上级 (<repo>/dist/ContextVault.exe -> <repo>/vault)
    parent_vault = (exe_dir.parent / "vault") if exe_dir is not None else (Path(__file__).resolve().parent.parent / "vault")
    if _has_vault_db(parent_vault):
        _save_vault_pointer(parent_vault)
        return parent_vault

    # 4) 从已安装的 MCP 配置自动发现主库路径 (首次把 exe 拷到桌面时也能直连)
    for mcp_v in _discover_mcp_vaults():
        if _has_vault_db(mcp_v):
            _save_vault_pointer(mcp_v)
            return mcp_v

    # 5) 用户目录标准正本 ~/.context-vault/vault
    home_vault = home_dir / "vault"
    if _has_vault_db(home_vault):
        _save_vault_pointer(home_vault)
        return home_vault

    # 6) 独立便携包 (非 dist/ 目录, 且 exe 旁已有完整 vault.db)
    if exe_dir is not None and exe_dir.name.lower() != "dist":
        exe_vault = exe_dir / "vault"
        if _has_vault_db(exe_vault):
            _save_vault_pointer(exe_vault)
            return exe_vault

    # 7) 全新机器首次使用: 初始化到用户目录 ~/.context-vault/vault, 绝不在桌面/dist/System32 建空库
    home_vault.mkdir(parents=True, exist_ok=True)
    return home_vault


def log(msg: str):
    line = f"{cv.now_iso()} {msg}"
    try:
        vault = resolve_vault()
        lp = vault / "tray.log"
        cv.rotate_log_if_needed(lp)
        with lp.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def make_icon_image():
    try:
        import tray_ui
        return tray_ui.make_brand_icon(64)
    except Exception:
        from PIL import Image, ImageDraw
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([4, 4, 59, 59], radius=8, fill=(22, 24, 28, 255), outline=(66, 72, 82, 255), width=2)
        d.rounded_rectangle([13, 13, 51, 51], radius=5, fill=(255, 255, 255, 255))
        d.rounded_rectangle([23, 21, 52, 43], radius=2, fill=(22, 24, 28, 255))
        d.rounded_rectangle([29, 27, 51, 37], radius=2, fill=(225, 37, 27, 255))
        return img


# ---------------- 后台线程 ----------------

class TrayState:
    def __init__(self, vault: Path):
        self.vault = vault
        self.service_on = False
        self.sync_on = False
        self.n_snapshots = 0
        self.last_sync_ts = 0.0
        self.busy_op = ""
        self._on_state_change = None
        self._idx = None
        self._srv = None
        self.stop = threading.Event()
        self._sync_stop = threading.Event()
        self._op_lock = threading.Lock()
        self._threads = []

    def notify_ui(self) -> None:
        cb = self._on_state_change
        if cb is not None:
            try:
                cb()
            except Exception:
                pass

    def last_sync_label(self) -> str:
        if self.busy_op == "sync":
            return "同步中…"
        if self.last_sync_ts <= 0:
            return "等待首次"
        delta = max(0, int(time.time() - self.last_sync_ts))
        if delta < 60:
            return "刚刚"
        if delta < 3600:
            return f"{delta // 60} 分钟前"
        return f"{delta // 3600} 小时前"

    def stop_all(self):
        self.stop.set()
        self._sync_stop.set()
        srv = self._srv
        self._srv = None
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass
        idx = self._idx
        self._idx = None
        if idx is not None:
            try:
                idx._close()
            except Exception:
                pass

    # ① 热索引服务
    def start_service(self):
        global SERVICE_PORT
        if self.service_on:
            return
        try:
            srv, idx = cv.build_vault_server(self.vault, SERVICE_PORT)
            if sys.platform == "win32":
                srv.manage_autostart = manage_autostart
            self._srv = srv
            self._idx = idx
            self.n_snapshots = len(idx.meta)  # v2: _state 已移除 (SQLite 倒排, meta/sids 为公开属性)
        except OSError as e:
            # build_vault_server 只在首选端口上探活到另一个 Context Vault 实例时才抛:
            # 端口被系统保留 (WinError 10013) 会自动退到备用端口, 不再误判成重复实例退出
            toast(APP_NAME, f"服务端口 {SERVICE_PORT} 已有一个 Context Vault 实例在运行: {e}")
            raise SystemExit(1)
        actual = srv.server_address[1]
        if actual != SERVICE_PORT:
            log(f"首选端口 {SERVICE_PORT} 不可用 (系统保留区段?), 改用 {actual}")
            SERVICE_PORT = actual  # 菜单/自检/打开控制台都用实际端口
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        if hasattr(srv, "warm_async"):
            srv.warm_async()  # 后台预热账本与实时额度缓存, 浏览器首次打开即秒回
        self.service_on = True
        self._threads.append(t)
        log(f"服务启动: 127.0.0.1:{SERVICE_PORT}, 快照 {self.n_snapshots}")

    def stop_service(self):
        # 单文件常驻场景下服务与托盘同生命周期, 菜单只切换"未来是否自启"没有意义;
        # 因此服务一旦启动不提供运行时关闭 (避免 MCP 回退抖动), 状态仅展示
        pass

    # ② 周期入库 (cv sync)
    def start_sync(self):
        if self.sync_on:
            return
        self.sync_on = True
        ev = threading.Event()
        self._sync_stop = ev

        def loop():
            n_round = 0
            while not self.stop.is_set() and not ev.is_set() and self.sync_on:
                n_round += 1
                self.busy_op = "sync"
                self.notify_ui()
                try:
                    with self._op_lock:
                        # 周期同步去抖: 活跃会话 30 分钟最多一版 (每 2 分钟全量复制曾 4 天 +2.98GB)
                        sres = cv.sync_vault(self.vault, root=None, debounce=True, quiet=True)
                    self.last_sync_ts = time.time()
                    log(f"sync: 新增 {sres.get('new', 0)} · 更新 {sres.get('updated', 0)} · 累计 {sres.get('total', 0)}")
                    # 空闲期主动推进热索引与刷新微缓存, 避免等用户打开网页时临时重建撞抢 CPU/锁
                    if sres.get("new") or sres.get("updated"):
                        self.n_snapshots = int(sres.get("total", self.n_snapshots))
                        if self._idx is not None:
                            self._idx.request_rebuild(0)
                        if self._srv is not None and hasattr(self._srv, "clear_cache"):
                            self._srv.clear_cache()
                    if n_round % MEMORY_EVERY == 0:  # 记忆提取解耦: 不拖慢高频 sync
                        with self._op_lock:
                            mres = cv.extract_memories_incremental(self.vault)
                        log(f"memory: 新增 {mres.get('added', 0)} · 活跃 {mres.get('active', 0)} / 总计 {mres.get('total', 0)}")
                        try:  # 本地多端账本直采 (claude/codex/zcode/antigravity/dsh, 幂等; 同 10 分钟节奏)
                            with self._op_lock:
                                lres = cv_ledger.sync_usage_events(self.vault)
                            log("ledger-sync: " + str(lres.get("message", ""))[:80])
                            if self._srv is not None and hasattr(self._srv, "clear_cache"):
                                self._srv.clear_cache()
                            if self._srv is not None and hasattr(self._srv, "warm_async"):
                                self._srv.warm_async()
                        except Exception as e:
                            log(f"ledger-sync error: {e}")
                except Exception as e:
                    log(f"sync error: {e}")
                finally:
                    self.busy_op = ""
                    self.notify_ui()
                try:  # 每日自动备份: 当天尚无备份文件时补一份 (独立 try, 失败只记日志)
                    if not list((self.vault / "backups").glob(
                            f"cv-backup-{time.strftime('%Y%m%d')}-*.zip")):
                        with self._op_lock:
                            bres = cv.backup_vault_api(self.vault, keep=10)
                        log("backup: " + str(bres.get("message", ""))[:100])
                except Exception as e:
                    log(f"backup error: {e}")
                ev.wait(SYNC_INTERVAL)

        t = threading.Thread(target=loop, daemon=True)
        t.start()
        self._threads.append(t)
        log("周期入库启动")

    def stop_sync(self):
        self.sync_on = False
        self._sync_stop.set()


# ---------------- 启动命令与自启 (兼容 EXE 与 pythonw 源码热载模式) ----------------

def _launch_argv() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable]
    py = Path(sys.executable)
    pyw = py.parent / "pythonw.exe"
    exe = str(pyw) if pyw.is_file() else str(py)
    return [exe, str(Path(__file__).resolve())]


def _autostart_cmd() -> str:
    return " ".join(f'"{a}"' for a in _launch_argv())


_startup_lock = threading.RLock()


def _startup_entry():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return str(winreg.QueryValueEx(key, APP_NAME)[0]).strip()
    except FileNotFoundError:
        return ""


def manage_autostart(enabled=None):
    """托盘和本地控制台共用。只管理当前安装的登录启动项。"""
    import winreg
    with _startup_lock:
        value = _startup_entry()
        command = _autostart_cmd()
        if value and value != command and not (getattr(sys, "frozen", False) and value == sys.executable):
            raise OSError("启动项指向另一个安装位置，请先在原来的托盘程序中关闭开机自启。")
        if enabled is not None and bool(value) != enabled:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                if enabled:
                    winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, command)
                else:
                    winreg.DeleteValue(key, APP_NAME)
            if bool(_startup_entry()) != enabled:
                raise OSError("无法确认启动项已保存，请刷新后重试。")
            return enabled
        return bool(value)


def autostart_on() -> bool:
    try:
        return manage_autostart()
    except OSError:
        return False


def toggle_autostart():
    with _startup_lock:
        manage_autostart(not manage_autostart())


# ---------------- 托盘 UI ----------------

def run_tray():
    import tray_ui
    tray_ui.enable_dpi_awareness()
    tray_ui.enable_win32_dark_menus()

    vault = resolve_vault()
    st = TrayState(vault)
    st.start_service()
    st.start_sync()

    import pystray

    popover_ref = [None]

    def open_console(icon, item=None):
        def work():
            try:
                webbrowser.open(f"http://127.0.0.1:{SERVICE_PORT}/")
            except Exception as e:
                log(f"console error: {e}")
        threading.Thread(target=work, daemon=True).start()

    def open_dashboard(icon, item=None):
        def work():
            from types import SimpleNamespace
            args = SimpleNamespace(out=None, open=True, vault=str(vault))
            try:
                cv.cmd_dashboard(args)
            except Exception as e:
                log(f"dashboard error: {e}")
        threading.Thread(target=work, daemon=True).start()

    def backup_now(icon, item=None):
        def work():
            st.busy_op = "backup"
            st.notify_ui()
            try:
                with st._op_lock:
                    bres = cv.backup_vault_api(vault, keep=10)
                toast(APP_NAME, "备份完成: " + str(bres.get("message", ""))[:90])
            except Exception as e:
                log(f"backup-now error: {e}")
                toast(APP_NAME, f"备份失败: {str(e)[:80]}")
            finally:
                st.busy_op = ""
                st.notify_ui()
        threading.Thread(target=work, daemon=True).start()

    def sync_now(icon, item=None):
        def work():
            st.busy_op = "sync"
            st.notify_ui()
            try:
                with st._op_lock:
                    sres = cv.sync_vault(vault, root=None, debounce=False, quiet=True)
                st.last_sync_ts = time.time()
                st.n_snapshots = int(sres.get("total", st.n_snapshots))
                if sres.get("new") or sres.get("updated"):
                    if st._idx is not None:
                        st._idx.request_rebuild(0)
                    if st._srv is not None and hasattr(st._srv, "clear_cache"):
                        st._srv.clear_cache()
                msg = f"新增 {sres.get('new', 0)} · 更新 {sres.get('updated', 0)} · 累计 {sres.get('total', 0)} 快照"
                cv.record_ops_event(vault, "sync", "tray-sync", msg)
                toast(APP_NAME, "同步完成: " + msg[:90])
            except Exception as e:
                log(f"sync-now error: {e}")
                cv.record_ops_event(vault, "sync", "tray-sync", str(e)[:120], status="error")
                toast(APP_NAME, f"同步失败: {str(e)[:80]}")
            finally:
                st.busy_op = ""
                st.notify_ui()
        threading.Thread(target=work, daemon=True).start()

    def toggle_sync(icon, item=None):
        if st.sync_on:
            st.stop_sync()
        else:
            st.start_sync()
        log(f"自动入库 {'开' if st.sync_on else '关'}")

    def status_text(item):
        n = len(st._idx.meta) if st._idx is not None else st.n_snapshots
        ver = str(getattr(cv, "VERSION", "")).lstrip("vV")
        return f"Context Vault v{ver} · 127.0.0.1:{SERVICE_PORT} · 快照 {n}"

    def _shutdown_tray(icon):
        if st.busy_op:
            op_name = "全量会话同步" if st.busy_op == "sync" else "Vault 备份"
            try:
                if not tray_ui.confirm_box(
                    APP_NAME,
                    f"后台正在执行{op_name}，立即退出可能中断当前任务。\n\n确定仍要退出 {APP_NAME} 吗？",
                ):
                    return
            except Exception:
                pass
        pop = popover_ref[0]
        if pop is not None:
            pop.destroy()
        st.stop_all()
        icon.stop()

    def restart_tray(icon, item=None):
        def _do_restart():
            log("托盘重载启动...")
            pop = popover_ref[0]
            if pop is not None:
                pop.destroy()
            st.stop_all()
            time.sleep(0.25)
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            try:
                _restart_cwd = (
                    Path(sys.executable).resolve().parent
                    if getattr(sys, "frozen", False)
                    else Path(__file__).resolve().parent.parent
                )
                subprocess.Popen(
                    _launch_argv(),
                    cwd=str(_restart_cwd),
                    creationflags=flags,
                    close_fds=True,
                )
            except Exception as e:
                log(f"托盘重载失败: {e}")
            icon.stop()
        threading.Thread(target=_do_restart, daemon=True).start()

    def check_update(icon, item):
        def work():
            import urllib.request
            import cv_ops
            try:
                req = urllib.request.Request(
                    "https://api.github.com/repos/nghqqa/context-vault/releases/latest",
                    headers={"User-Agent": f"ContextVault/{cv.VERSION}", "Accept": "application/vnd.github+json"},
                )
                with urllib.request.urlopen(req, timeout=8) as r:
                    data = json.loads(r.read().decode("utf-8", errors="replace"))
                assets = cv_ops.select_release_assets(data)
                tag = assets.get("version") or str(data.get("tag_name") or "").lstrip("vV")
                url = assets.get("html_url") or str(data.get("html_url") or "https://github.com/nghqqa/context-vault/releases")
                cur = str(getattr(cv, "VERSION", "0.0.0")).lstrip("vV")
                parse_v = lambda s: tuple(int(x) for x in s.split("-", 1)[0].split(".") if x.isdigit())
                if not (tag and parse_v(tag) > parse_v(cur)):
                    toast(APP_NAME, f"当前已是最新版本 (v{cur})")
                    return

                can_self_update = (
                    bool(getattr(sys, "frozen", False))
                    and os.name == "nt"
                    and bool(assets.get("exe_url"))
                    and bool(assets.get("checksum_url") or assets.get("exe_digest"))
                )
                if not can_self_update:
                    toast(APP_NAME, f"发现新版本 v{tag}（当前 v{cur}），已打开下载页")
                    webbrowser.open(url)
                    return

                try:
                    import ctypes
                    ans = ctypes.windll.user32.MessageBoxW(
                        0,
                        f"发现新版本 v{tag}（当前 v{cur}）。\n\n是否立即下载并通过 SHA-256 校验后自动更新重启？",
                        f"{APP_NAME} 版本更新",
                        0x04 | 0x40,  # MB_YESNO | MB_ICONINFORMATION
                    )
                except Exception:
                    ans = 0
                if ans != 6:  # IDYES
                    return

                cur_exe = Path(sys.executable).resolve()
                toast(APP_NAME, f"正在下载并校验 v{tag} 安装包…")
                try:
                    dl = cv_ops.download_and_verify_exe(
                        assets["exe_url"],
                        cur_exe.parent,
                        expected_sha256=assets.get("exe_digest"),
                        checksum_url=assets.get("checksum_url") or None,
                        filename=f"ContextVault-{tag}.exe.new",
                        match_name=assets.get("exe_name") or "ContextVault.exe",
                    )
                    bat = cv_ops.write_windows_update_script(
                        cur_exe,
                        Path(dl["path"]),
                        os.getpid(),
                        relaunch=True,
                    )
                except PermissionError:
                    toast(APP_NAME, f"安装目录无写入权限，已打开 v{tag} 下载页")
                    webbrowser.open(url)
                    return

                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
                subprocess.Popen(
                    ["cmd.exe", "/c", str(bat)],
                    creationflags=flags,
                    close_fds=True,
                )
                toast(APP_NAME, f"v{tag} 校验通过，正在重启应用完成替换…")
                try:
                    pop = popover_ref[0]
                    if pop is not None:
                        pop.destroy()
                    icon.stop()
                finally:
                    os._exit(0)
            except Exception as e:
                log(f"check-update error: {e}")
                toast(APP_NAME, f"检查更新失败: {str(e)[:80]}")
        threading.Thread(target=work, daemon=True).start()

    restart_menu_label = "重启服务" if getattr(sys, "frozen", False) else "重启重载"
    menu = pystray.Menu(
        pystray.MenuItem(status_text, None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("打开 Web 控制台", open_console, default=True),
        pystray.MenuItem("打开 Token 报表", open_dashboard),
        pystray.MenuItem("立即同步全部会话", sync_now),
        pystray.MenuItem("立即备份 Vault", backup_now),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("自动入库 (每 2 分钟)", toggle_sync, checked=lambda item: st.sync_on),
        pystray.MenuItem("开机自启", toggle_autostart, checked=lambda item: autostart_on()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("检查更新", check_update),
        pystray.MenuItem(restart_menu_label, restart_tray),
        pystray.MenuItem("退出", lambda icon, item: _shutdown_tray(icon)),
    )

    def _build_model() -> tray_ui.TrayPopoverModel:
        n = len(st._idx.meta) if st._idx is not None else st.n_snapshots
        return tray_ui.TrayPopoverModel(
            version=str(getattr(cv, "VERSION", "0.0.0")).lstrip("vV"),
            port=SERVICE_PORT,
            snapshots=n,
            service_on=st.service_on,
            sync_on=st.sync_on,
            syncing=(st.busy_op == "sync"),
            last_sync_label=st.last_sync_label(),
            autostart=autostart_on(),
            frozen=bool(getattr(sys, "frozen", False)),
            dark=tray_ui.is_system_dark_mode(),
        )

    def _handle_action(action_id: str) -> None:
        if action_id == "open_console":
            open_console(icon)
        elif action_id == "open_dashboard":
            open_dashboard(icon)
        elif action_id == "sync_now":
            sync_now(icon)
        elif action_id == "backup_now":
            backup_now(icon)
        elif action_id == "toggle_sync":
            toggle_sync(icon)
        elif action_id == "toggle_autostart":
            try:
                toggle_autostart()
            except Exception as e:
                log(f"autostart error: {e}")
        elif action_id == "check_update":
            check_update(icon, None)
        elif action_id == "restart":
            restart_tray(icon)
        elif action_id == "quit":
            _shutdown_tray(icon)

    popover = tray_ui.TrayPopoverWindow(_build_model, _handle_action)
    popover_ref[0] = popover
    st._on_state_change = popover.refresh_if_visible

    class _SwissTrayIcon(pystray.Icon):
        def _on_notify(self, wparam, lparam):
            if lparam == tray_ui.WM_LBUTTONUP:
                popover.hide()
                open_console(self)
                return
            if lparam == tray_ui.WM_RBUTTONUP:
                try:
                    popover.toggle()
                    return
                except Exception as exc:
                    log(f"popover error, fallback to native menu: {exc}")
            return super()._on_notify(wparam, lparam)

    ver_tip = str(getattr(cv, "VERSION", "")).lstrip("vV")
    tip = f"Context Vault v{ver_tip} · 本地上下文资产库" if ver_tip else "Context Vault · 本地上下文资产库"
    icon = _SwissTrayIcon(APP_NAME, make_icon_image(), tip, menu)
    global _ICON
    _ICON = icon  # 之后 toast 全走气泡
    log("托盘启动")
    try:
        icon.run()
    finally:
        popover.destroy()


# ---------------- 无头自检 ----------------

def _parse_check_args(argv: list[str]) -> tuple[Path | None, int | None]:
    """解析 --check 模式的隔离参数 (--vault <path> --port <int>)。"""
    import argparse

    ap = argparse.ArgumentParser(prog="ContextVault --check", add_help=False)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--vault", default=None)
    ap.add_argument("--port", type=int, default=None)
    ns, unknown = ap.parse_known_args(argv)
    if unknown:
        raise ValueError(f"--check 存在未识别参数: {' '.join(unknown)}")
    if ns.port is not None and not (0 <= ns.port <= 65535):
        raise ValueError(f"--port 必须在 0..65535 之间，得到 {ns.port}")
    vault_path = Path(ns.vault).expanduser().resolve() if ns.vault else None
    return vault_path, ns.port


def run_check(vault_override: Path | str | None = None, port_override: int | None = None) -> int:
    isolated = (vault_override is not None) or (port_override is not None)
    if vault_override is not None:
        vault = Path(vault_override).expanduser().resolve()
        vault.mkdir(parents=True, exist_ok=True)
    else:
        vault = resolve_vault()
    target_port = SERVICE_PORT if port_override is None else int(port_override)
    print(f"vault: {vault}")
    print(f"version: {getattr(cv, 'VERSION', '')}")
    if isolated:
        print(f"mode: isolated (port={target_port})")
    ok = True
    srv = None
    idx = None
    srv_thread = None
    import urllib.request
    try:
        try:
            srv, idx = cv.build_vault_server(vault, target_port)
            srv_thread = threading.Thread(target=srv.serve_forever, daemon=True)
            srv_thread.start()
        except OSError as e:
            if isolated:
                ok = False
                print(f"✗ 服务 (隔离自检禁止回退连接常驻实例): {e}")
                print("自检结论: FAIL")
                return 1
            srv = None  # 非隔离模式: 首选端口绑定失败 = 常驻实例在跑 (或系统保留), 转为验证实际地址
        try:
            port = srv.server_address[1] if srv is not None else target_port
            if srv is None and (vault / "serve.json").exists():
                port = json.loads((vault / "serve.json").read_text(encoding="utf-8")).get("port", port)
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=5) as r:
                h = json.loads(r.read())
            assert h["status"] == "ok" and h["snapshots"] >= 0
            print(f"✓ 热索引服务{'(常驻实例)' if srv is None else ''}: 127.0.0.1:{port} · "
                  f"{h['snapshots']} 快照 / {h['terms']} 词项")
        except Exception as e:
            ok = False
            print(f"✗ 服务: {e}")
        try:
            from types import SimpleNamespace
            cv.cmd_dashboard(SimpleNamespace(out=None, open=False, vault=str(vault)))
            print("✓ 面板生成")
        except Exception as e:
            ok = False
            print(f"✗ 面板: {e}")
    finally:
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass
            if srv_thread is not None:
                srv_thread.join(timeout=5)
        elif idx is not None:
            try:
                idx._close()
            except Exception:
                pass
    print("自检结论:", "OK" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    if "--mcp" in sys.argv:
        # 冻结单文件 exe 原生充当 MCP stdio 服务器 (免装 Python 也能一键接入 Claude/Codex/Cursor)
        import mcp_server
        sys.argv = [sys.argv[0]] + [a for a in sys.argv[1:] if a != "--mcp"]
        sys.exit(mcp_server.main())
    if "--check" in sys.argv:
        # noconsole exe 的 stdout 是 GBK 管道, ✓ 等字符会 UnicodeEncodeError
        for stream in (sys.stdout, sys.stderr):
            if stream and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        try:
            check_vault, check_port = _parse_check_args(sys.argv[1:])
        except ValueError as e:
            print(f"✗ 参数错误: {e}", file=sys.stderr)
            sys.exit(2)
        sys.exit(run_check(vault_override=check_vault, port_override=check_port))
    try:
        run_tray()
    except SystemExit:
        raise
    except Exception:
        log("fatal:\n" + traceback.format_exc())
        raise
