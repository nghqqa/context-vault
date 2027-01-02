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
from contextlib import contextmanager
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS))
import cv  # noqa: E402  开源引擎 (同仓库 tools/cv.py)
import cv_ledger  # noqa: E402  本地多端账本 (usage_events 直采)

APP_NAME = "ContextVault"
_ICON = None  # run_tray 注册后, toast 走 pystray 气泡 (零 subprocess, 不弹 cmd 窗)


def toast(title: str, msg: str):
    if _is_isolated_mode():
        return
    if _ICON is not None:
        try:
            _ICON.notify(msg, title)  # 托盘气泡: 不 spawn powershell
            return
        except Exception:
            pass
    try:
        cv.toast(title, msg)  # CLI/无托盘回退 (cv.toast 已带 CREATE_NO_WINDOW)
    except Exception as e:
        log(f"toast error: {e}")
SYNC_INTERVAL = 120    # 自动入库周期 (秒): 会话资产近实时入库
MEMORY_EVERY = 5      # 记忆提取每 N 轮 sync 跑一次 (较贵的全量重扫, ~10 分钟)
SERVICE_PORT = 8791
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_ISOLATED_CFG: dict | None = None  # 仅在显式 --isolated-test 模式下激活，绝不影响默认行为


def _is_isolated_mode() -> bool:
    return _ISOLATED_CFG is not None


def _iso_record(event: str, value=None) -> None:
    cfg = _ISOLATED_CFG
    if not cfg:
        return
    t0 = cfg["t0"]
    ms = round((time.perf_counter() - t0) * 1000.0, 2)
    cfg["marks"][event] = ms if value is None else value
    tel_path = cfg.get("telemetry")
    if tel_path:
        try:
            Path(tel_path).parent.mkdir(parents=True, exist_ok=True)
            cv.atomic_write_text(
                Path(tel_path),
                json.dumps(
                    {
                        "pid": os.getpid(),
                        "frozen": bool(getattr(sys, "frozen", False)),
                        "isolated": True,
                        "vault": str(cfg["vault"]),
                        "port": SERVICE_PORT,
                        "marks": cfg["marks"],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
            )
        except Exception:
            pass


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
    if _ISOLATED_CFG is not None:
        return Path(_ISOLATED_CFG["vault"])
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

@contextmanager
def _tray_instance(vault: Path):
    """Windows 命名对象的生命周期即锁；进程崩溃也会释放，不依赖过期 PID。"""
    if sys.platform != "win32":
        yield True
        return
    import ctypes
    from ctypes import wintypes
    from cv_core import vault_identity

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL
    ctypes.set_last_error(0)
    handle = create(None, False, "Local\\ContextVault.Tray." + vault_identity(vault))
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    try:
        yield error != 183  # ERROR_ALREADY_EXISTS
    finally:
        close(handle)


_INDEX_LABELS = {
    "loading": "正在加载搜索索引", "scanning": "正在扫描快照", "building": "正在重建搜索索引",
    "updating": "正在更新搜索索引", "saving": "正在保存搜索索引", "failed": "搜索索引失败，请重启服务",
}

class TrayState:
    def __init__(self, vault: Path):
        self.vault = vault
        self.service_on = False
        self.sync_on = False
        self.n_snapshots = 0
        self.last_sync_ts = 0.0
        self._busy_lock = threading.Lock()
        self._busy_ops: dict[str, int] = {}
        self._on_state_change = None
        self._idx = None
        self._srv = None
        self._srv_thread = None
        self.stop = threading.Event()
        self._sync_stop = threading.Event()
        self._op_lock = threading.Lock()
        self._stop_lock = threading.Lock()
        self._workers_lock = threading.Lock()
        self._active_workers: set[threading.Thread] = set()
        self._last_stop_clean = True
        self._threads = []
        self.index_progress = ("loading", 0, 0)
        self._index_thread = None
        self._on_index_tip = None
        self.ready_update: dict | None = None
        self.update_checking: bool = False
        self.update_applying: bool = False
        self.last_update_check_at: str = ""
        self.last_update_error: str = ""
        self._update_lock = threading.Lock()

    @property
    def busy_op(self) -> str:
        with self._busy_lock:
            if self._busy_ops.get("sync", 0) > 0:
                return "sync"
            for op, cnt in self._busy_ops.items():
                if cnt > 0:
                    return op
            return ""

    def begin_op(self, op: str) -> None:
        if not op:
            return
        with self._busy_lock:
            self._busy_ops[op] = self._busy_ops.get(op, 0) + 1
        self.notify_ui()

    def end_op(self, op: str) -> None:
        if not op:
            return
        with self._busy_lock:
            cnt = self._busy_ops.get(op, 0)
            if cnt <= 1:
                self._busy_ops.pop(op, None)
            else:
                self._busy_ops[op] = cnt - 1
        self.notify_ui()

    def track_worker(self, thread: threading.Thread) -> threading.Thread:
        with self._workers_lock:
            self._active_workers = {t for t in self._active_workers if t.is_alive()}
            self._active_workers.add(thread)
        return thread

    def index_label(self):
        phase, done, total = self.index_progress
        if phase == "ready":
            return ""
        base = _INDEX_LABELS.get(phase, "正在准备搜索索引")
        suffix = f" · {done:,} / {total:,}" if total and phase not in ("saving", "failed") else ""
        return base + suffix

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
        with self._stop_lock:
            self.stop.set()
            self._sync_stop.set()
            self.sync_on = False
            srv = self._srv
            self._srv = None
            srv_thread = self._srv_thread
            self._srv_thread = None
            if srv is None and self._idx is None and self._index_thread is None:
                return self._last_stop_clean

            cur = threading.current_thread()
            with self._workers_lock:
                workers = [t for t in self._active_workers if t is not cur and t.is_alive()]
            workers_alive = False
            deadline = time.monotonic() + 15.0
            for wt in workers:
                rem = max(0.0, deadline - time.monotonic())
                if rem > 0:
                    wt.join(timeout=rem)
                if wt.is_alive():
                    workers_alive = True
            if workers_alive:
                log("警告：后台同步/备份线程在 15s 内未退出，跳过关闭连接以避免并发写盘。")

            if srv is not None:
                try:
                    srv.shutdown()
                except Exception:
                    pass
                if srv_thread is not None and srv_thread is not cur and srv_thread.is_alive():
                    srv_thread.join(timeout=5.0)

            idx_alive = False
            idx_thread = self._index_thread
            if idx_thread is not None:
                if idx_thread is not cur:
                    idx_thread.join(timeout=30)
                idx_alive = idx_thread.is_alive()
                if not idx_alive:
                    self._index_thread = None
                else:
                    log("警告：搜索索引线程在 30s 内未退出，跳过关闭连接与自动重启以避免并发写盘。")

            lock_busy = False
            if self._op_lock.acquire(timeout=15.0):
                self._op_lock.release()
            else:
                lock_busy = True
                log("警告：等待写入锁超时 (15s)，跳过关闭连接与自动重启以避免损坏数据库。")

            clean = not (idx_alive or workers_alive or lock_busy)
            if srv is not None and clean:
                try:
                    srv.server_close()
                except Exception:
                    pass
            if clean:
                idx = self._idx
                self._idx = None
                if idx is not None:
                    try:
                        idx._close()
                    except Exception:
                        pass
            self._last_stop_clean = clean
            return clean

    # ① 热索引服务
    def start_service(self):
        global SERVICE_PORT
        if self.service_on:
            return
        try:
            iso = _is_isolated_mode()
            srv, _ = cv.build_vault_server(
                self.vault, SERVICE_PORT, defer_index=True, strict_port=iso,
            )
            if sys.platform == "win32" and not iso:
                srv.manage_autostart = manage_autostart
            self._srv = srv
            srv_lock = getattr(srv, "write_lock", None)
            if srv_lock is not None:
                self._op_lock = srv_lock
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
        self.service_on = True
        self._srv_thread = t
        self._threads.append(t)
        _iso_record("http_bound_ms")
        log(f"控制台已启动: 127.0.0.1:{SERVICE_PORT}，准备加载搜索索引")
        # 若由原生桌面窗口底座托管，立即将主窗口导航至本机控制台地址
        if _desktop_window_enabled():
            start_min = (os.environ.get("CV_WINDOW_START_MINIMIZED") or "").strip() == "1"
            threading.Thread(
                target=_notify_desktop_window,
                args=("/navigate", {"url": f"http://127.0.0.1:{SERVICE_PORT}/", "reveal": not start_min}),
                name="notify-desktop-nav",
                daemon=True,
            ).start()

    def start_index(self):
        srv = self._srv
        if self.stop.is_set() or srv is None or self._index_thread is not None:
            return

        def run():
            started = time.monotonic()
            last_notify = started
            last_phase = ""
            announced = False

            def _push_tip(text: str):
                cb = self._on_index_tip
                if cb is not None:
                    try:
                        cb(text[:120])
                    except Exception:
                        pass

            def progress(phase, done, total):
                nonlocal last_notify, last_phase, announced
                if self.stop.is_set():
                    raise InterruptedError("托盘退出，停止构建")
                self.index_progress = (phase, done, total)
                now = time.monotonic()
                phase_changed = phase != last_phase
                if phase_changed or now - last_notify >= 1:
                    last_notify = now
                    last_phase = phase
                    label = self.index_label()
                    self.notify_ui()
                    _push_tip(f"Context Vault · {label}")
                    if not announced and now - started >= 1:
                        announced = True
                        toast(APP_NAME, f"{label}，可先打开控制台使用项目和待办。")

            try:
                idx = srv.load_index(progress)
            except InterruptedError:
                return
            except Exception:
                if not self.stop.is_set():
                    self.index_progress = ("failed", 0, 0)
                    log("搜索索引加载失败：\n" + traceback.format_exc())
                    self.notify_ui()
                    _push_tip("Context Vault · 搜索索引失败，请重启服务")
                    toast(APP_NAME, "搜索索引加载失败，请重启服务。项目和待办仍可使用。")
                return
            if self.stop.is_set():
                return
            self._idx = idx
            self.n_snapshots = len(idx.meta)
            self.index_progress = ("ready", self.n_snapshots, self.n_snapshots)
            _iso_record("index_ready_ms")
            _iso_record("index_snapshots", self.n_snapshots)
            log(f"搜索索引就绪：{self.n_snapshots} 快照，耗时 {time.monotonic()-started:.1f}s")
            self.notify_ui()
            _push_tip(f"Context Vault v{str(getattr(cv, 'VERSION', '')).lstrip('vV')} · 搜索索引已就绪")
            if announced:
                toast(APP_NAME, "搜索索引已就绪")
            if not self.stop.is_set() and not _is_isolated_mode():
                srv.warm_async()

        self._index_thread = threading.Thread(target=run, name="vault-index-init", daemon=True)
        self._index_thread.start()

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
            # 初次扫描与全库构建错峰，防止快照集合在重建期间变化。
            while self.index_progress[0] not in ("ready", "failed"):
                if self.stop.is_set() or ev.wait(0.25):
                    return
            while not self.stop.is_set() and not ev.is_set() and self.sync_on:
                n_round += 1
                self.begin_op("sync")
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
                    # 自动工作追踪低优先级增量消费 (manual 或 paused 状态零开销旁路, 失败隔离不阻断同步)
                    try:
                        import cv_autotrack as _at
                        if n_round == 1:
                            _at.recover_stale_running(self.vault)
                        at_res = _at.process_queue_batch(self.vault, max_items=5, yield_sec=0.02)
                        if at_res.get("processed"):
                            log(f"autotrack: 处理 {at_res['processed']} · 新增事件 {at_res['events_added']} · 失败 {at_res['failed']}")
                            if self._srv is not None and hasattr(self._srv, "clear_cache"):
                                self._srv.clear_cache()
                    except Exception as e:
                        log(f"autotrack error: {e}")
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
                    self.end_op("sync")
                try:  # 每日自动备份: 当天尚无备份文件时补一份 (独立 try, 失败只记日志; 仅 SQLite 快照阶段持写锁, 默认留存 5 份防磁盘膨胀)
                    if not self.stop.is_set() and not list((self.vault / "backups").glob(
                            f"cv-backup-{time.strftime('%Y%m%d')}-*.zip")):
                        self.begin_op("backup")
                        try:
                            bres = cv.backup_vault_api(self.vault, keep=5, snapshot_lock=self._op_lock)
                            log("backup: " + str(bres.get("message", ""))[:100])
                        finally:
                            self.end_op("backup")
                except Exception as e:
                    log(f"backup error: {e}")
                ev.wait(SYNC_INTERVAL)

        t = threading.Thread(target=loop, name="tray-sync-loop", daemon=True)
        t.start()
        self.track_worker(t)
        self._threads.append(t)
        log("周期入库启动")

    def stop_sync(self):
        self.sync_on = False
        self._sync_stop.set()


# ---------------- 固定底座热更新辅助 ----------------

UPDATE_CHECK_INITIAL_DELAY = 25   # 托盘就绪后首次后台静默检查延迟 (秒)
UPDATE_CHECK_INTERVAL = 6 * 3600  # 后台定期静默预检间隔 (6 小时)


def _runtime_context() -> dict | None:
    """若当前运行于固定底座槽位模式（launcher.py），返回底座上下文信息，否则返回 None。"""
    rt_root_raw = (os.environ.get("CV_RUNTIME_ROOT") or "").strip()
    rt_ver_raw = (os.environ.get("CV_RUNTIME_VERSION") or "").strip()
    if not rt_root_raw or not rt_ver_raw:
        return None
    try:
        rt_ver = int(rt_ver_raw)
    except ValueError:
        return None
    rt_root = Path(rt_root_raw).expanduser().resolve()
    rt_exe_raw = (os.environ.get("CV_RUNTIME_EXE") or "").strip()
    rt_exe = Path(rt_exe_raw).expanduser().resolve() if rt_exe_raw else Path(sys.executable).resolve()
    return {
        "root": rt_root,
        "runtime_version": rt_ver,
        "exe": rt_exe,
        "app_root": Path(os.environ.get("CV_APP_ROOT") or Path(__file__).resolve().parent.parent).resolve(),
        "app_version": (os.environ.get("CV_APP_VERSION") or str(getattr(cv, "VERSION", ""))).lstrip("vV"),
    }


def _import_runtime_slots():
    desktop_dir = str(Path(__file__).resolve().parent)
    if desktop_dir not in sys.path:
        sys.path.insert(0, desktop_dir)
    import runtime_slots
    return runtime_slots


def _preflight_slot(rt_ctx: dict, version: str) -> None:
    """在完全隔离的沙箱中运行 --slot <ver> --check 预检，不触碰生产 Vault 或 8791。"""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="cv_hot_preflight_") as td:
        sb = Path(td)
        iso_vault = sb / "vault"
        home = sb / "home"
        cfg = sb / "config"
        cache = sb / "cache"
        tmp = sb / "tmp"
        for d in (iso_vault, home, cfg, cache, tmp):
            d.mkdir(parents=True, exist_ok=True)
        env = {
            k: v for k, v in os.environ.items()
            if not k.upper().startswith("CV_") and k.upper() != "HEADROOM_DIR"
        }
        env.update({
            "HOME": str(home),
            "USERPROFILE": str(home),
            "APPDATA": str(cfg),
            "LOCALAPPDATA": str(cache),
            "XDG_CONFIG_HOME": str(cfg),
            "XDG_CACHE_HOME": str(cache),
            "TMP": str(tmp),
            "TEMP": str(tmp),
            "TMPDIR": str(tmp),
            "CV_RUNTIME_ROOT": str(rt_ctx["root"]),
            "CV_RUNTIME_VERSION": str(rt_ctx["runtime_version"]),
            "CV_RUNTIME_EXE": str(rt_ctx["exe"]),
            "CV_VAULT_SVC": "http://127.0.0.1:1",
            "CV_SERVE_NEG_TTL": "0",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        })
        if getattr(sys, "frozen", False):
            cmd = [str(rt_ctx["exe"]), "--slot", version, "--check", "--vault", str(iso_vault), "--port", "0"]
        else:
            launcher_py = rt_ctx["root"] / "desktop" / "launcher.py"
            if not launcher_py.is_file():
                launcher_py = Path(__file__).resolve().parent / "launcher.py"
            cmd = [str(rt_ctx["exe"]), str(launcher_py), "--slot", version, "--check", "--vault", str(iso_vault), "--port", "0"]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        res = subprocess.run(
            cmd,
            cwd=str(sb),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=35,
            creationflags=flags,
        )
        if res.returncode != 0 or "自检结论: OK" not in res.stdout:
            raise RuntimeError(f"新版本槽位 v{version} 隔离预检失败 (rc={res.returncode}): {(res.stdout + res.stderr)[:300]}")
        if f"version: {version}" not in res.stdout:
            raise RuntimeError(f"新版本槽位 v{version} 版本号校验失败: {res.stdout[:200]}")


def _stage_hot_update(rt_ctx: dict, assets: dict) -> dict:
    """下载、SHA-256 校验、解压并隔离预检业务热更包（不中断当前运行进程）。"""
    import cv_ops

    rs = _import_runtime_slots()
    tag = str(assets.get("version") or "").lstrip("vV")
    bundle_url = str(assets.get("bundle_url") or "")
    bundle_name = str(assets.get("bundle_name") or f"ContextVault-app-v{tag}.zip")
    if not (tag and bundle_url and (assets.get("bundle_digest") or assets.get("checksum_url"))):
        raise ValueError("发布页未提供完整的热更业务包或 SHA-256 校验源")

    dl_dir = rs.app_dir(rt_ctx["root"]) / ".downloads"
    dl = cv_ops.download_and_verify_exe(
        bundle_url,
        dl_dir,
        expected_sha256=assets.get("bundle_digest"),
        checksum_url=assets.get("checksum_url") or None,
        filename=bundle_name,
        match_name=bundle_name,
    )
    zip_path = Path(dl["path"])
    try:
        installed = rs.install_bundle_zip(
            rt_ctx["root"],
            zip_path,
            runtime_version=rt_ctx["runtime_version"],
            expected_version=tag,
        )
        _preflight_slot(rt_ctx, tag)
    finally:
        try:
            zip_path.unlink()
        except OSError:
            pass
    return {
        "kind": "hot",
        "version": tag,
        "slot_dir": installed["slot_dir"],
        "manifest": installed["manifest"],
        "size_bytes": dl.get("size_bytes", 0),
        "sha256": dl.get("sha256", ""),
    }


def _sync_agy_plugin_from_slot(slot_dir: Path) -> None:
    """热更新切换或启动时，若本机已安装 AGY 插件且槽位包含插件源码，则顺带同步更新插件。"""
    try:
        import cv_ops
        st = cv_ops.agy_plugin_status_api()
        if not st.get("installed"):
            return
        src = Path(slot_dir) / "plugins" / "context-vault-agy"
        if not (src / "plugin.json").is_file():
            return
        py_path = st.get("python") if (st.get("python_ok") and st.get("runner_mode") == "system_python") else None
        cv_ops.agy_plugin_install_api(source=src, python_path=py_path or None)
        log(f"热更新已同步刷新 AGY 插件 ({src})")
    except Exception as exc:
        log(f"热更新同步 AGY 插件跳过: {exc}")


def _desktop_window_enabled() -> bool:
    return bool(
        (os.environ.get("CV_DESKTOP_WINDOW") or "").strip() == "1"
        and (os.environ.get("CV_WINDOW_CTL_URL") or "").strip()
        and (os.environ.get("CV_WINDOW_CTL_TOKEN") or "").strip()
    )


def _notify_desktop_window(endpoint: str, payload: dict | None = None, timeout: float = 1.5) -> bool:
    """向固定底座原生窗口发送免代理控制信号（/show、/navigate、/hide、/quit）。"""
    ctl_url = (os.environ.get("CV_WINDOW_CTL_URL") or "").strip()
    ctl_tok = (os.environ.get("CV_WINDOW_CTL_TOKEN") or "").strip()
    if not ctl_url or not ctl_tok:
        return False
    import urllib.request
    data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        ctl_url.rstrip("/") + endpoint,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-CV-Ctl-Token": ctl_tok,
        },
    )
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


# ---------------- 启动命令与自启 (兼容底座 EXE、单文件 EXE 与 pythonw 源码热载模式) ----------------

def _launch_argv() -> list[str]:
    rt_exe = (os.environ.get("CV_RUNTIME_EXE") or "").strip()
    if rt_exe and getattr(sys, "frozen", False):
        return [str(Path(rt_exe).resolve())]
    if getattr(sys, "frozen", False):
        return [sys.executable]
    py = Path(sys.executable)
    pyw = py.parent / "pythonw.exe"
    exe = str(pyw) if pyw.is_file() else str(py)
    return [exe, str(Path(__file__).resolve())]


def _autostart_cmd() -> str:
    argv = _launch_argv()
    if _runtime_context() is not None and getattr(sys, "frozen", False):
        return " ".join([*(f'"{a}"' for a in argv), "--minimized"])
    return " ".join(f'"{a}"' for a in argv)


_startup_lock = threading.RLock()


def _startup_entry():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return str(winreg.QueryValueEx(key, APP_NAME)[0]).strip()
    except FileNotFoundError:
        return ""


def manage_autostart(enabled=None):
    """托盘和本地控制台共用。管理当前安装的登录启动项；若旧启动项指向其他安装位置，
    读取时返回 False（不抛 409 锁死开关），开启时自动接管并指向当前运行的程序。"""
    if _is_isolated_mode():
        raise OSError("隔离测试模式禁止读写开机自启项")
    import winreg
    with _startup_lock:
        value = _startup_entry()
        command = _autostart_cmd()
        norm_val = os.path.normcase(value)
        norm_cmd = os.path.normcase(command)
        norm_exe = os.path.normcase(sys.executable)
        norm_quoted_exe = os.path.normcase(f'"{sys.executable}"')
        is_mine = bool(value) and (
            norm_val == norm_cmd
            or (getattr(sys, "frozen", False) and norm_val in (norm_exe, norm_quoted_exe))
        )
        if enabled is None:
            return is_mine
        if enabled and not is_mine:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, command)
            if os.path.normcase(_startup_entry()) != norm_cmd:
                raise OSError("无法确认启动项已保存，请刷新后重试。")
            return True
        if not enabled and is_mine:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
            if _startup_entry():
                raise OSError("无法确认启动项已关闭，请刷新后重试。")
            return False
        return is_mine


def autostart_on() -> bool:
    if _is_isolated_mode():
        return False
    try:
        return manage_autostart()
    except OSError:
        return False


def toggle_autostart():
    with _startup_lock:
        manage_autostart(not manage_autostart())


# ---------------- 托盘 UI ----------------

def _fetch_mirror_release(headers: dict) -> dict | None:
    """GitHub 不可达或限流时，回退官网公开 HTTPS 镜像元数据（后续仍强制 SHA-256 验签）。"""
    import urllib.request

    mirror_url = (os.environ.get("CV_RELEASE_MIRROR_URL") or "").strip()
    if mirror_url.lower() in ("off", "none", "0", "false"):
        return None
    if not mirror_url:
        mirror_url = "https://vault.nghqqa.cn/releases/latest.json"
    req = urllib.request.Request(mirror_url, headers={**headers, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=8) as response:
            data = json.loads(response.read().decode("utf-8"))
            if isinstance(data, dict) and str(data.get("tag_name") or "").strip():
                return data
    except Exception:
        return None
    return None


def _latest_release():
    """优先 GitHub Releases API；网络超时或限流时回退官网公开 HTTPS 镜像（均强制 SHA-256 校验）。"""
    import re
    import urllib.error
    import urllib.request

    api_url = (os.environ.get("CV_RELEASE_API_URL") or "").strip() or (
        "https://api.github.com/repos/nghqqa/context-vault/releases/latest"
    )
    headers = {"User-Agent": f"ContextVault/{cv.VERSION}"}
    req = urllib.request.Request(
        api_url,
        headers={**headers, "Accept": "application/vnd.github+json"})
    limited = False
    reset = None
    retry = None
    net_err: Exception | None = None
    try:
        with urllib.request.urlopen(req, timeout=8) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code not in (403, 429):
            mirror_data = _fetch_mirror_release(headers)
            if mirror_data is not None:
                return mirror_data
            raise
        limited = exc.code == 429 or (exc.headers or {}).get("X-RateLimit-Remaining") == "0"
        reset = (exc.headers or {}).get("X-RateLimit-Reset")
        retry = (exc.headers or {}).get("Retry-After")
        exc.close()
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        net_err = exc

    if net_err is not None:
        mirror_data = _fetch_mirror_release(headers)
        if mirror_data is not None:
            return mirror_data
        raise net_err

    hint = "GitHub 暂时限流" if limited else "GitHub 暂时拒绝检查更新"
    try:
        if retry:
            hint += f"，请 {int(retry)} 秒后重试"
        elif reset and limited:
            local_ts = time.strftime("%m-%d %H:%M", time.localtime(int(reset)))
            hint += f"，请在本地时间 {local_ts} 后重试"
        else:
            hint += "，请稍后重试"
    except (OSError, ValueError, OverflowError):
        hint += "，请稍后重试"
    root = "https://github.com/nghqqa/context-vault/releases/"
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(root + "latest", headers=headers, method=method)
            with urllib.request.urlopen(req, timeout=8) as response:
                url = response.geturl()
            match = re.fullmatch(re.escape(root) + r"tag/(v\d+\.\d+\.\d+)", url)
            if match:
                return {"tag_name": match[1], "html_url": url}
            break
        except urllib.error.HTTPError as exc:
            exc.close()
            if method == "HEAD" and exc.code == 405:
                continue
            break
        except OSError:
            break
    mirror_data = _fetch_mirror_release(headers)
    if mirror_data is not None:
        return mirror_data
    raise RuntimeError(hint)


def _open_existing_console(vault: Path) -> bool:
    """重复双击时：已有控制台已响应则直接打开，否则返回 False 提示正在准备。"""
    import urllib.request
    from cv_core import vault_identity

    try:
        info = json.loads((vault / "serve.json").read_text(encoding="utf-8"))
        port = int(info.get("port") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return False
    if not (1 <= port <= 65535):
        return False
    expected = vault_identity(vault)
    url = f"http://127.0.0.1:{port}/"
    try:
        req = urllib.request.Request(
            url + "healthz",
            headers={"User-Agent": f"ContextVault/{cv.VERSION}", "X-Context-Vault-Id": expected},
        )
        with urllib.request.urlopen(req, timeout=0.8) as resp:
            health = json.loads(resp.read().decode("utf-8"))
        if not isinstance(health, dict) or health.get("service") != "context-vault":
            return False
        if health.get("vault_id") and health["vault_id"] != expected:
            return False
    except Exception:
        return False
    try:
        if not (_ISOLATED_CFG and _ISOLATED_CFG.get("no_browser")):
            webbrowser.open(url)
    except Exception:
        pass
    state = health.get("index_state")
    if state and state not in ("ready", "failed"):
        toast(APP_NAME, "已在后台准备搜索索引，已为你打开现有控制台。")
    elif state == "failed":
        toast(APP_NAME, "已为你打开现有控制台；搜索索引加载失败，可从托盘重启服务。")
    return True


def run_tray():
    vault = resolve_vault()
    with _tray_instance(vault) as first:
        _iso_record("mutex_ms")
        _iso_record("single_instance_primary", bool(first))
        if not first:
            opened = _open_existing_console(vault)
            _iso_record("secondary_opened_existing", bool(opened))
            if not opened:
                toast(APP_NAME, "正在启动或准备中，请稍候从任务栏托盘打开控制台。")
            return
        log("启动托盘：已取得单实例锁")
        exit_action = _run_primary(vault)
    if exit_action == "hot_reload":
        rs = _import_runtime_slots()
        raise SystemExit(rs.EXIT_HOT_RELOAD)
    if exit_action:
        # 重启必须在旧监听器和互斥句柄释放后发起。
        cwd = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
               else Path(__file__).resolve().parent.parent)
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(_launch_argv(), cwd=str(cwd), creationflags=flags, close_fds=True)


def _run_primary(vault):
    import tray_ui
    tray_ui.enable_dpi_awareness()
    tray_ui.enable_win32_dark_menus()

    st = TrayState(vault)
    st.start_service()
    restart = False
    hot_reload = False
    rt_ctx = _runtime_context()

    import pystray

    popover_ref = [None]

    def open_console(icon, item=None):
        def work():
            url = f"http://127.0.0.1:{SERVICE_PORT}/"
            try:
                if _desktop_window_enabled() and _notify_desktop_window("/show", {"url": url}):
                    return
                webbrowser.open(url)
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
            st.begin_op("backup")
            try:
                bres = cv.backup_vault_api(vault, keep=5, snapshot_lock=st._op_lock)
                toast(APP_NAME, "备份完成: " + str(bres.get("message", ""))[:90])
            except Exception as e:
                log(f"backup-now error: {e}")
                toast(APP_NAME, f"备份失败: {str(e)[:80]}")
            finally:
                st.end_op("backup")
        t = threading.Thread(target=work, name="tray-backup-now", daemon=True)
        t.start()
        st.track_worker(t)

    def sync_now(icon, item=None):
        label = st.index_label()
        if label:
            toast(APP_NAME, label + "，请在搜索就绪后再同步。")
            return
        def work():
            st.begin_op("sync")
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
                st.end_op("sync")
        t = threading.Thread(target=work, name="tray-sync-now", daemon=True)
        t.start()
        st.track_worker(t)

    def toggle_sync(icon, item=None):
        if st.sync_on:
            st.stop_sync()
        else:
            st.start_sync()
        log(f"自动入库 {'开' if st.sync_on else '关'}")

    def status_text(item):
        label = st.index_label()
        if label:
            return "Context Vault · " + label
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
        icon.stop()

    def restart_tray(icon, item=None):
        nonlocal restart, hot_reload
        if restart or hot_reload:
            return
        if rt_ctx is not None:
            hot_reload = True
        else:
            restart = True
        if st.busy_op:
            toast(APP_NAME, "正在等待当前后台写入完成后重启…")

        def _do_restart():
            try:
                st.stop_all()
            finally:
                try:
                    icon.stop()
                except Exception:
                    pass

        threading.Thread(target=_do_restart, name="tray-restart", daemon=True).start()

    def _apply_staged_hot_update(icon, staged: dict) -> None:
        """用户确认后原子切换槽位并通知底座 ~0.3s 拉起新版本。"""
        nonlocal hot_reload
        if rt_ctx is None or hot_reload:
            return
        tag = str(staged.get("version") or "").lstrip("vV")
        slot_dir = Path(str(staged.get("slot_dir") or ""))
        if st.busy_op:
            op_name = "全量会话同步" if st.busy_op == "sync" else "Vault 备份"
            toast(APP_NAME, f"正在等待当前{op_name}完成后切换至 v{tag}…")
        rs = _import_runtime_slots()
        rs.activate_slot(rt_ctx["root"], tag, runtime_version=rt_ctx["runtime_version"])
        _sync_agy_plugin_from_slot(slot_dir)
        hot_reload = True
        toast(APP_NAME, f"v{tag} 校验通过，正在无感热切换…")
        pop = popover_ref[0]
        if pop is not None:
            try:
                pop.destroy()
            except Exception:
                pass
        try:
            st.stop_all()
        except Exception:
            pass
        try:
            icon.stop()
        except Exception:
            pass

    def _build_update_status() -> dict:
        cur = str(getattr(cv, "VERSION", "0.0.0")).lstrip("vV")
        ru = st.ready_update
        ru_pub = None
        if isinstance(ru, dict):
            ru_pub = {
                "kind": ru.get("kind") or "hot",
                "version": ru.get("version") or "",
                "size_bytes": int(ru.get("size_bytes") or 0),
                "reason": ru.get("reason") or "",
                "html_url": ru.get("html_url") or "",
            }
        return {
            "current_version": cur,
            "runtime_mode": rt_ctx is not None,
            "runtime_version": int(rt_ctx["runtime_version"]) if rt_ctx is not None else 0,
            "desktop_window": _desktop_window_enabled(),
            "checking": bool(st.update_checking),
            "applying": bool(st.update_applying),
            "busy_op": st.busy_op,
            "ready_update": ru_pub,
            "last_checked_at": st.last_update_check_at,
            "last_error": st.last_update_error,
        }

    def _background_stage_update(*, notify: bool = True) -> dict | None:
        """后台静默检查并预下载/预检热更新包（不中断当前服务）。"""
        if rt_ctx is None or st.stop.is_set():
            return None
        import cv_ops
        rs = _import_runtime_slots()
        with st._update_lock:
            st.update_checking = True
            st.last_update_error = ""
            try:
                data = _latest_release()
                st.last_update_check_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                assets = cv_ops.select_release_assets(data)
                tag = assets.get("version") or str(data.get("tag_name") or "").lstrip("vV")
                cur = str(getattr(cv, "VERSION", "0.0.0")).lstrip("vV")
                if not (tag and rs.is_newer_version(tag, cur)):
                    st.ready_update = None
                    return None
                if st.ready_update and st.ready_update.get("version") == tag:
                    return st.ready_update
                if not (assets.get("bundle_url") and (assets.get("bundle_digest") or assets.get("checksum_url"))):
                    return None
                try:
                    staged = _stage_hot_update(rt_ctx, assets)
                except RuntimeError as exc:
                    if "Runtime v" in str(exc) or "底座" in str(exc):
                        st.ready_update = {
                            "kind": "runtime_upgrade",
                            "version": tag,
                            "reason": str(exc),
                            "setup_url": assets.get("setup_url") or "",
                            "setup_name": assets.get("setup_name") or "",
                            "setup_digest": assets.get("setup_digest"),
                            "checksum_url": assets.get("checksum_url") or "",
                            "html_url": assets.get("html_url") or "",
                        }
                        st.notify_ui()
                        if notify and not st.busy_op:
                            toast(APP_NAME, f"发现新版本 v{tag}（需升级底座安装器），可在设置页或托盘升级。")
                        return st.ready_update
                    raise
                st.ready_update = staged
                st.notify_ui()
                if notify and not st.busy_op:
                    kb = max(1, int((staged.get("size_bytes") or 0) / 1024))
                    toast(
                        APP_NAME,
                        f"新版本 v{tag} 已在后台预检就绪（{kb} KB 热更新），可在应用内或托盘一键热切换。",
                    )
                return staged
            except Exception as exc:
                st.last_update_error = str(exc)[:180]
                raise
            finally:
                st.update_checking = False

    def _api_check_update() -> dict:
        if rt_ctx is None:
            res = _build_update_status()
            res["message"] = "当前非固定底座安装版，请从 Release 页面下载新版安装程序。"
            return res
        try:
            staged = _background_stage_update(notify=False)
            res = _build_update_status()
            if staged is None:
                res["up_to_date"] = True
                res["message"] = f"当前已是最新版本 (v{res['current_version']})"
            elif staged.get("kind") == "runtime_upgrade":
                res["up_to_date"] = False
                res["message"] = f"发现新版本 v{staged.get('version')}（需要升级底座安装程序）"
            else:
                kb = max(1, int((staged.get("size_bytes") or 0) / 1024))
                res["up_to_date"] = False
                res["message"] = f"新版本 v{staged.get('version')} 已通过 SHA-256 校验与隔离预检（{kb} KB），可立即热更新。"
            return res
        except Exception as exc:
            res = _build_update_status()
            res["error"] = str(exc)
            return res

    def _api_apply_hot_update() -> dict:
        nonlocal hot_reload
        if rt_ctx is None:
            raise ValueError("当前不是固定底座安装模式，无法执行应用内槽位热更新")
        staged = st.ready_update
        if not staged or not staged.get("version"):
            raise ValueError("尚未有已预检就绪的新版本，请先点击检查更新")
        if staged.get("kind") == "runtime_upgrade":
            import cv_ops
            tag = str(staged.get("version") or "").lstrip("vV")
            if staged.get("setup_url") and (staged.get("setup_digest") or staged.get("checksum_url")):
                rs = _import_runtime_slots()
                dl_dir = rs.app_dir(rt_ctx["root"]) / ".downloads"
                dl = cv_ops.download_and_verify_exe(
                    staged["setup_url"],
                    dl_dir,
                    expected_sha256=staged.get("setup_digest"),
                    checksum_url=staged.get("checksum_url") or None,
                    filename=staged.get("setup_name") or f"ContextVault-Setup-v{tag}.exe",
                    match_name=staged.get("setup_name") or f"ContextVault-Setup-v{tag}.exe",
                )
                subprocess.Popen([str(dl["path"]), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"], close_fds=True)
                return {"ok": True, "kind": "runtime_upgrade", "reloading": False, "target_version": tag, "message": f"已启动 v{tag} 底座安装程序"}
            raise ValueError(staged.get("reason") or "该版本需手动下载新版安装程序升级底座")

        if st.update_applying or hot_reload:
            return {"ok": True, "reloading": True, "target_version": str(staged.get("version") or "")}

        tag = str(staged.get("version") or "").lstrip("vV")
        slot_dir = Path(str(staged.get("slot_dir") or ""))
        st.update_applying = True
        rs = _import_runtime_slots()
        rs.activate_slot(rt_ctx["root"], tag, runtime_version=rt_ctx["runtime_version"])
        _sync_agy_plugin_from_slot(slot_dir)
        hot_reload = True

        def _delayed_reload():
            time.sleep(0.22)
            pop = popover_ref[0]
            if pop is not None:
                try:
                    pop.destroy()
                except Exception:
                    pass
            try:
                st.stop_all()
            except Exception:
                pass
            try:
                icon.stop()
            except Exception:
                pass

        threading.Thread(target=_delayed_reload, name="api-hot-reload", daemon=True).start()
        return {
            "ok": True,
            "kind": "hot",
            "reloading": True,
            "target_version": tag,
            "message": f"正在无感热切换至 v{tag}…",
        }

    if st._srv is not None:
        st._srv.get_update_status = _build_update_status
        st._srv.check_update_now = _api_check_update
        st._srv.apply_hot_update = _api_apply_hot_update

    def check_update(icon, item):
        def work():
            import cv_ops
            try:
                cur = str(getattr(cv, "VERSION", "0.0.0")).lstrip("vV")
                # 1) 固定底座模式：优先使用已静默预下载好的热更新槽位，实现一键 0.3s 切换
                if rt_ctx is not None:
                    staged = st.ready_update
                    if staged is None:
                        toast(APP_NAME, "正在检查新版本…")
                        staged = _background_stage_update(notify=False)
                    if staged is None:
                        # 再做一次明确检查：是已是最新，还是该版本暂无热更包需回退打开页面
                        data = _latest_release()
                        assets = cv_ops.select_release_assets(data)
                        tag = assets.get("version") or str(data.get("tag_name") or "").lstrip("vV")
                        url = assets.get("html_url") or str(data.get("html_url") or "https://github.com/nghqqa/context-vault/releases")
                        rs = _import_runtime_slots()
                        if not (tag and rs.is_newer_version(tag, cur)):
                            toast(APP_NAME, f"当前已是最新版本 (v{cur})")
                            return
                        toast(APP_NAME, f"发现新版本 v{tag}（当前 v{cur}），已打开下载页")
                        webbrowser.open(url)
                        return

                    tag = str(staged.get("version") or "").lstrip("vV")
                    if staged.get("kind") == "runtime_upgrade":
                        url = staged.get("html_url") or "https://github.com/nghqqa/context-vault/releases"
                        try:
                            import ctypes
                            ans = ctypes.windll.user32.MessageBoxW(
                                0,
                                f"发现新版本 v{tag}（当前 v{cur}）。\n\n{staged.get('reason', '该版本需要升级运行底座。')}\n\n是否下载并运行新版安装程序？",
                                f"{APP_NAME} 底座升级",
                                0x04 | 0x40,
                            )
                        except Exception:
                            ans = 0
                        if ans != 6:
                            return
                        if staged.get("setup_url") and (staged.get("setup_digest") or staged.get("checksum_url")):
                            rs = _import_runtime_slots()
                            dl_dir = rs.app_dir(rt_ctx["root"]) / ".downloads"
                            toast(APP_NAME, f"正在下载并校验 v{tag} 安装程序…")
                            dl = cv_ops.download_and_verify_exe(
                                staged["setup_url"],
                                dl_dir,
                                expected_sha256=staged.get("setup_digest"),
                                checksum_url=staged.get("checksum_url") or None,
                                filename=staged.get("setup_name") or f"ContextVault-Setup-v{tag}.exe",
                                match_name=staged.get("setup_name") or f"ContextVault-Setup-v{tag}.exe",
                            )
                            subprocess.Popen([str(dl["path"]), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"], close_fds=True)
                            return
                        webbrowser.open(url)
                        return

                    busy_note = "\n（当前有后台同步/备份任务，确认后会在本轮写入完成后自动切换）" if st.busy_op else ""
                    try:
                        import ctypes
                        ans = ctypes.windll.user32.MessageBoxW(
                            0,
                            f"新版本 v{tag}（当前 v{cur}）已完成 SHA-256 校验与隔离预检。\n\n是否立即执行热切换（约 0.3 秒，无需重装）？{busy_note}",
                            f"{APP_NAME} 热更新就绪",
                            0x04 | 0x40,
                        )
                    except Exception:
                        ans = 0
                    if ans != 6:
                        return
                    _apply_staged_hot_update(icon, staged)
                    return

                # 2) 兼容旧版 --onefile 便携单文件模式
                data = _latest_release()
                assets = cv_ops.select_release_assets(data)
                tag = assets.get("version") or str(data.get("tag_name") or "").lstrip("vV")
                url = assets.get("html_url") or str(data.get("html_url") or "https://github.com/nghqqa/context-vault/releases")
                parse_v = lambda s: tuple(int(x) for x in str(s).split("-", 1)[0].split(".") if x.isdigit())
                if not (tag and parse_v(tag) and parse_v(tag) > parse_v(cur)):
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
                pop = popover_ref[0]
                if pop is not None:
                    try:
                        pop.destroy()
                    except Exception:
                        pass
                try:
                    st.stop_all()
                except Exception:
                    pass
                try:
                    icon.stop()
                except Exception:
                    pass
                return
            except Exception as e:
                log(f"check-update error: {e}")
                toast(APP_NAME, f"检查更新失败: {str(e)[:80]}")
        threading.Thread(target=work, daemon=True).start()

    def _update_menu_label(item):
        ru = st.ready_update
        if ru and ru.get("version"):
            return f"热更新至 v{ru['version']} (已就绪)"
        return "检查更新"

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
        pystray.MenuItem(_update_menu_label, check_update),
        pystray.MenuItem(restart_menu_label, restart_tray),
        pystray.MenuItem("退出", lambda icon, item: _shutdown_tray(icon)),
    )

    def _build_model() -> tray_ui.TrayPopoverModel:
        n = len(st._idx.meta) if st._idx is not None else st.n_snapshots
        ru_ver = str((st.ready_update or {}).get("version") or "")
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
            index_label=st.index_label(),
            ready_update_version=ru_ver,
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
    st._on_index_tip = lambda text: setattr(icon, "title", text[:120])
    global _ICON
    _ICON = icon  # 之后 toast 全走气泡
    log("托盘启动")
    def setup(active_icon):
        active_icon.visible = True
        _iso_record("tray_visible_ms")
        st.start_index()
        if _ISOLATED_CFG is None:
            st.start_sync()
            # 固定底座模式：回滚提示、健康打标与后台静默热更预下载
            if rt_ctx is not None:
                rb = (os.environ.get("CV_ROLLBACK_NOTICE") or "").strip()
                if rb:
                    toast(APP_NAME, f"检测到新版本启动异常，已自动回滚 ({rb})。")
                def _slot_health_and_autocheck():
                    rs = _import_runtime_slots()
                    if not st.stop.wait(rs.CRASH_WINDOW_SEC):
                        try:
                            rs.mark_slot_healthy(rt_ctx["root"], rt_ctx["app_version"])
                        except Exception as exc:
                            log(f"mark_slot_healthy error: {exc}")
                        try:
                            import cv_ops as _cvo
                            pst = _cvo.agy_plugin_status_api(vault)
                            if pst.get("installed") and pst.get("needs_update"):
                                _sync_agy_plugin_from_slot(rt_ctx["app_root"])
                        except Exception as exc:
                            log(f"startup agy-plugin sync skipped: {exc}")
                    if (os.environ.get("CV_DISABLE_AUTO_UPDATE_CHECK") or "").strip() in ("1", "true", "yes"):
                        return
                    delay = max(0.0, UPDATE_CHECK_INITIAL_DELAY - rs.CRASH_WINDOW_SEC)
                    if st.stop.wait(delay):
                        return
                    while not st.stop.is_set():
                        try:
                            _background_stage_update(notify=True)
                        except Exception as exc:
                            log(f"background update check skipped: {exc}")
                        if st.stop.wait(UPDATE_CHECK_INTERVAL):
                            break
                threading.Thread(target=_slot_health_and_autocheck, name="tray-hot-update", daemon=True).start()
        else:
            def _iso_autotrack_init():
                try:
                    import cv_autotrack as _at
                    _at.recover_stale_running(vault)
                    at_cfg = _at.get_autotrack_settings(vault)
                    res = _at.process_queue_batch(vault, max_items=5, yield_sec=0.0)
                    _iso_record("autotrack_mode", at_cfg.get("mode"))
                    _iso_record("autotrack_processed", res.get("processed", 0))
                    _iso_record("autotrack_events_added", res.get("events_added", 0))
                    _iso_record("autotrack_init_ms")
                except Exception as exc:
                    _iso_record("autotrack_error", str(exc)[:200])
                if not _ISOLATED_CFG.get("no_sync"):
                    st.start_sync()
            threading.Thread(target=_iso_autotrack_init, name="iso-autotrack-init", daemon=True).start()
            exit_ms = int(_ISOLATED_CFG.get("exit_after_ms") or 0)
            if exit_ms > 0:
                def _auto_exit():
                    deadline = time.monotonic() + max(5.0, exit_ms / 1000.0 + 30.0)
                    while st.index_progress[0] not in ("ready", "failed") and time.monotonic() < deadline:
                        time.sleep(0.05)
                    time.sleep(exit_ms / 1000.0)
                    _iso_record("auto_exit_ms")
                    try:
                        active_icon.stop()
                    except Exception:
                        pass
                threading.Thread(target=_auto_exit, name="iso-auto-exit", daemon=True).start()

        if (os.environ.get("CV_LAUNCHER_STDIN_QUIT") or "").strip() == "1":
            def _watch_launcher_quit():
                try:
                    stream = sys.stdin
                    if stream is None:
                        return
                    while not st.stop.is_set():
                        line = stream.readline()
                        if line == "" or line.strip().upper() == "QUIT":
                            break
                except Exception:
                    return
                if st.stop.is_set():
                    return
                log("收到桌面壳关闭退出指令，正在优雅停止服务与托盘…")
                try:
                    popover.destroy()
                except Exception:
                    pass
                try:
                    active_icon.stop()
                except Exception:
                    pass

            threading.Thread(target=_watch_launcher_quit, name="tray-stdin-quit", daemon=True).start()

    try:
        icon.run(setup=setup)
    finally:
        st._on_state_change = None
        st._on_index_tip = None
        popover.destroy()
        clean_exit = st.stop_all()
        _ICON = None
    if hot_reload and clean_exit:
        return "hot_reload"
    return bool(restart and clean_exit)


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
            try:
                srv, idx = cv.build_vault_server(vault, target_port, strict_port=isolated)
            except TypeError as exc:
                if "strict_port" not in str(exc):
                    raise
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


def _parse_isolated_args(argv: list[str]) -> dict:
    """解析 --isolated-test 参数并执行强隔离边界校验 (禁止生产 Vault/端口 8791)。"""
    import argparse

    ap = argparse.ArgumentParser(prog="ContextVault --isolated-test", add_help=False)
    ap.add_argument("--isolated-test", action="store_true")
    ap.add_argument("--vault", required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-sync", action="store_true")
    ap.add_argument("--telemetry", default=None)
    ap.add_argument("--exit-after-ms", type=int, default=0)
    ns, unknown = ap.parse_known_args(argv)
    if unknown:
        raise ValueError(f"--isolated-test 存在未识别参数: {' '.join(unknown)}")
    if not (1 <= ns.port <= 65535) or ns.port == 8791:
        raise ValueError(f"隔离测试禁止占用生产端口 8791，--port 必须为 1..65535 且 != 8791，得到 {ns.port}")
    vp = Path(ns.vault).expanduser().resolve()
    prod_home_vault = (Path.home() / ".context-vault" / "vault").resolve()
    if vp == prod_home_vault or str(vp).lower().startswith(str(prod_home_vault).lower() + os.sep):
        raise ValueError(f"隔离测试禁止指向用户生产 Vault: {vp}")
    vp_low = str(vp).lower().replace("/", "\\")
    if vp_low.rstrip("\\").endswith("\\context-vault\\vault"):
        raise ValueError(f"隔离测试禁止指向生产仓库 Vault: {vp}")
    vp.mkdir(parents=True, exist_ok=True)
    return {
        "vault": vp,
        "port": int(ns.port),
        "no_browser": bool(ns.no_browser),
        "no_sync": bool(ns.no_sync),
        "telemetry": str(Path(ns.telemetry).expanduser().resolve()) if ns.telemetry else None,
        "exit_after_ms": max(0, int(ns.exit_after_ms or 0)),
        "t0": time.perf_counter(),
        "marks": {},
    }


if __name__ == "__main__":
    if "--mcp" in sys.argv:
        # 冻结单文件 exe 原生充当 MCP stdio 服务器 (免装 Python 也能一键接入 Claude/Codex/Cursor)
        import mcp_server
        sys.argv = [sys.argv[0]] + [a for a in sys.argv[1:] if a != "--mcp"]
        sys.exit(mcp_server.main())
    if "--isolated-test" in sys.argv:
        for stream in (sys.stdout, sys.stderr):
            if stream and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        try:
            _ISOLATED_CFG = _parse_isolated_args(sys.argv[1:])
            SERVICE_PORT = _ISOLATED_CFG["port"]
            _iso_record("entry_ms")
        except ValueError as e:
            print(f"✗ 隔离参数错误: {e}", file=sys.stderr)
            sys.exit(2)
        run_tray()
        sys.exit(0)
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
