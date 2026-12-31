"""HTTP 服务共享无状态校验、缓存、日志与上下文原语 (零循环依赖)。"""
from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

from cv_core import cv_mod as _cv, vault_identity
from cv_index import VaultIndex
from cv_ui import load_console_html as _load_console_html


CONSOLE_HTML = _load_console_html()


_CLIENT_DISCONNECT = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


MAX_POST_BYTES = 32 * 1024 * 1024  # 单次 POST 上限 32 MiB, 防异常大包 OOM


GZIP_MIN_BYTES = 4096              # ≥4KB 响应在客户端声明 gzip 时自动压缩 (零依赖)


SERVE_FALLBACK_PORTS = [18791, 28791]


_SID_RE = re.compile(r"cv_[0-9a-f]{8,64}")


def _file_stamp(p: Path):
    try:
        st = p.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _db_stamp(p: Path):
    """同时采集主库与 -wal 文件指纹: SQLite WAL 写入会先改 -wal 而不立刻动主库 mtime。"""
    return (_file_stamp(p), _file_stamp(Path(str(p) + "-wal")))


def _real_host_zcode_db() -> Path:
    return Path.home() / ".zcode" / "cli" / "db" / "db.sqlite"


def _is_default_personal_vault(vault: Path) -> bool:
    """仅默认个人主库 (~/.context-vault/vault 或仓库根目录 vault/) 允许按需关联宿主机全局工具库。"""
    try:
        vr = vault.resolve()
        home_vault = (Path.home() / ".context-vault" / "vault").resolve()
        repo_vault = (Path(__file__).resolve().parent.parent / "vault").resolve()
        return vr == home_vault or vr == repo_vault
    except OSError:
        return False


class _ServerCache:
    """进程内轻量结果缓存 (隔离在每个 build_vault_server 实例内, 避免单测串态)。
    key 纳入 DB + WAL 文件指纹, 外部进程写入自动失效; 服务内写接口亦会显式 clear()。"""

    def __init__(self, max_entries: int = 128):
        self._lock = threading.Lock()
        self._data: dict = {}
        self._max = max_entries

    def get_or_compute(self, key, fn):
        with self._lock:
            if key in self._data:
                return self._data[key]
        val = fn()
        with self._lock:
            if len(self._data) >= self._max:
                self._data.clear()
            self._data[key] = val
        return val

    def clear(self):
        with self._lock:
            self._data.clear()


def _ensure_vault_tables_if_missing(conn: sqlite3.Connection) -> None:
    """热读路径只在核心表或二级索引缺失时补齐, 避免每次 GET 跑 DDL 与后台 sync 争 SQLite 写锁。"""
    n = conn.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE"
        " (type='table' AND name IN ('snapshots','ledger_events','memory_items','probe_events'))"
        " OR (type='index' AND name IN ('idx_snapshots_parent','idx_snapshots_agent_ref','idx_probe_status_id'))"
    ).fetchone()[0]
    if n < 7:
        conn.executescript(_cv().SCHEMA)
        conn.commit()


class _KeyStub:
    key = None


def _make_http_logger(log_path: Path) -> logging.Logger:
    """使用标准库 RotatingFileHandler 记录脱敏后的访问日志 (delay=True, 无请求不开句柄)。"""
    logger = logging.getLogger(f"cv.http.{id(log_path)}.{time.monotonic_ns()}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = RotatingFileHandler(
        str(log_path), maxBytes=5 * 1024 * 1024, backupCount=1, encoding="utf-8", delay=True
    )
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    return logger


class _ServerCtx:
    """单个服务实例的共享状态、缓存与资源清理上下文 (替代巨型闭包的扁平持参对象)。"""

    def __init__(self, vault: Path, idx: VaultIndex | None, token: str | None, cv_ledger_mod, ledger_summary_fn):
        self.vault = vault
        self.vault_id = vault_identity(vault)
        self.idx = idx
        self.index_progress = ("loading", 0, 0)
        self.token = token
        self.cache = _ServerCache()
        self.cv_ledger = cv_ledger_mod
        self.ledger_summary = ledger_summary_fn
        self._aml_router = None
        self._aml_router_lock = threading.Lock()  # 懒初始化: 并发首请求不得各建一个路由器 (同租户双适配器)
        self._write_lock = threading.Lock()
        self._backup_lock = threading.Lock()
        self.http_logger = _make_http_logger(vault / "serve_http.log")

    def _zcode_usage_source(self) -> tuple[str, Path | None]:
        """区分当前 Vault 隔离运行与默认个人主库，避免自定义/隔离 Vault 静默探测宿主机 ZCode 全局库。"""
        raw_zdb = getattr(_cv(), "ZCODE_DB", None)
        if not raw_zdb:
            return "unavailable", None
        zdb_path = Path(raw_zdb)
        try:
            is_real_default = zdb_path.resolve() == _real_host_zcode_db().resolve()
        except OSError:
            is_real_default = False
        if is_real_default and not _is_default_personal_vault(self.vault):
            return "disabled_isolated", None
        if not zdb_path.is_file():
            return "unavailable", zdb_path
        return ("host_global" if is_real_default else "explicit_override"), zdb_path

    def compute_zcode_usage(self, zdb_path: Path | None = None) -> dict:
        zcode_usage = {}
        if zdb_path is None:
            _, zdb_path = self._zcode_usage_source()
        if zdb_path is None:
            return zcode_usage
        try:  # 外部全局参考源: zcode 主库 model_usage (与当前 Vault 自有 owned_stats 严格分离)
            zdb = sqlite3.connect(f"file:{zdb_path}?mode=ro", uri=True)
            try:
                for r in zdb.execute("SELECT model_id, COUNT(*), COALESCE(SUM(input_tokens),0),"
                                     " COALESCE(SUM(output_tokens),0), COALESCE(SUM(cache_read_input_tokens),0)"
                                     " FROM model_usage GROUP BY model_id"):
                    zcode_usage.setdefault(r[0] or "未知",
                                           {"n": r[1], "tin": r[2], "tout": r[3], "cr": r[4]})
            finally:
                zdb.close()
        except (sqlite3.Error, OSError):
            return {}
        return zcode_usage

    def compute_ledger(self) -> dict:
        conn = _cv().db(self.vault)
        try:
            _ensure_vault_tables_if_missing(conn)
            try:
                mem_n = conn.execute("SELECT COUNT(*) n FROM memory_items").fetchone()["n"]
            except sqlite3.OperationalError:
                mem_n = 0
            prices = {}
            prices_p = self.vault / "prices.json"
            num_ok = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
            if prices_p.exists():
                try:
                    pj = json.loads(prices_p.read_text(encoding="utf-8"))
                    prices = {m: v for m, v in pj.items()
                              if isinstance(v, dict) and num_ok(v.get("input")) and num_ok(v.get("output"))}
                except (ValueError, AttributeError, OSError):
                    pass
            z_scope, z_path = self._zcode_usage_source()
            if z_path is not None and z_scope in ("host_global", "explicit_override"):
                zcode_raw = self.cache.get_or_compute(
                    ("zcode_usage", z_scope, str(z_path), _db_stamp(z_path)),
                    lambda: self.compute_zcode_usage(z_path),
                )
            else:
                zcode_raw = {}
            zcode_usage = {m: dict(v) for m, v in zcode_raw.items()}
            zcode_snapshots = 0
            try:
                zn = conn.execute("SELECT COUNT(*) FROM snapshots WHERE agent='zcode'").fetchone()[0]
                if zn:
                    zcode_snapshots = zn
            except sqlite3.Error:
                pass
            for m, a in zcode_usage.items():
                pr = prices.get(m)
                if pr is None:
                    a["cost"] = None
                    continue
                try:
                    crp = pr.get("cache_read")
                    a["cost"] = round((a["tin"] * float(pr["input"]) + a["tout"] * float(pr["output"])
                                       + a["cr"] * (float(crp) if num_ok(crp) else 0)) / 1e6, 2)
                except (TypeError, ValueError):
                    a["cost"] = None
            lt = conn.execute("SELECT tokens_saved, cost_usd, raw FROM ledger_events"
                              " WHERE source='headroom-lifetime'").fetchone()
            by_model = conn.execute("SELECT model, COUNT(*) n, SUM(tokens_saved) t, SUM(cost_usd) c"
                                    " FROM ledger_events WHERE kind='compression'"
                                    " GROUP BY model ORDER BY c DESC").fetchall()
            monthly = conn.execute("SELECT substr(occurred_at,1,7) m, SUM(cost_usd) c"
                                   " FROM ledger_events WHERE kind='compression'"
                                   " GROUP BY m ORDER BY m").fetchall()
        finally:
            conn.close()
        try:
            parsed_raw = json.loads(lt["raw"]) if (lt and lt["raw"]) else {}
            raw = parsed_raw if isinstance(parsed_raw, dict) else {}
        except (ValueError, TypeError):
            raw = {}
        scope_desc = {
            "host_global": "宿主机 ZCode 全局 model_usage（外部参考，不计入当前 Vault 会话统计）",
            "explicit_override": "显式指定的 ZCode model_usage 外部库（不计入当前 Vault 会话统计）",
            "disabled_isolated": "当前为独立/自定义 Vault，已隔离宿主机全局 ZCode 数据库",
            "unavailable": "未检测到可读的 ZCode 全局数据库",
        }.get(z_scope, z_scope)
        return {"lifetime": {"tokens_saved": lt["tokens_saved"] if lt else 0,
                             "saved_usd": lt["cost_usd"] if lt else 0, **raw},
                "by_model": [dict(r) for r in by_model],
                "monthly": [dict(r) for r in monthly],
                "owned": _cv().owned_stats(self.vault), "memories": mem_n,
                "zcode_usage": zcode_usage, "zcode_snapshots": zcode_snapshots,
                "zcode_usage_scope": z_scope, "zcode_usage_source": scope_desc,
                "zcode_included_in_owned": False}

    def get_ledger_cached(self) -> dict:
        z_scope, z_path = self._zcode_usage_source()
        key = (
            "ledger",
            _db_stamp(self.vault / "vault.db"),
            _file_stamp(self.vault / "snapshots"),
            _file_stamp(self.vault / "prices.json"),
            z_scope,
            str(z_path) if z_path is not None else "",
            _db_stamp(z_path) if z_path is not None else None,
        )
        return self.cache.get_or_compute(key, self.compute_ledger)

    def get_stats_cached(self) -> dict:
        key = (
            "stats",
            _db_stamp(self.vault / "vault.db"),
            _file_stamp(self.vault / "snapshots"),
        )
        return self.cache.get_or_compute(
            key,
            lambda: {
                "stats": self.ledger_summary(self.vault),
                "owned": _cv().owned_stats(self.vault),
                "usage": self.cv_ledger.usage_stats_summary(self.vault),
            },
        )

    def get_usage_base_cached(self, w: str, acct) -> dict:
        key = (
            "usage",
            _db_stamp(self.vault / "vault.db"),
            _file_stamp(self.vault / "accounts.json"),
            _file_stamp(self.vault / "prices.json"),
            _file_stamp(self.vault / "pricing.json"),
            w,
            acct,
            int(time.time() // 30),
        )
        return self.cache.get_or_compute(key, lambda: self.cv_ledger.usage_payload(self.vault, window=w, account=acct))

    def get_projects_cached(self, p_proj, p_sub: bool, p_arch: bool, p_ag):
        key = (
            "projects",
            _db_stamp(self.vault / "vault.db"),
            str(_cv().ZCODE_DB),
            int(time.time() // 30),
            p_proj,
            p_sub,
            p_arch,
            p_ag,
        )
        return self.cache.get_or_compute(
            key,
            lambda: _cv().group_conversations_by_project(
                self.vault, project=p_proj, include_subagents=p_sub, include_archived=p_arch, agent=p_ag
            ),
        )

    def get_aml_router(self):
        if self._aml_router is None:
            with self._aml_router_lock:
                if self._aml_router is None:
                    import aml_adapter as _aml
                    self._aml_router = _aml.TenantRouter(self.vault, default_idx=self.idx)
        return self._aml_router

    def stats_overlay(self, sid: str, s: dict) -> dict:
        """快照文件不可变: zcode 历史版本的用量在索引层回填, 详情/预览优先展示回填值。"""
        if s.get("usage_events"):
            return s
        try:
            c = _cv().db(self.vault)
            r = c.execute("SELECT tokens_in, tokens_out, reasoning_tokens, cache_read, cache_write,"
                          " total_tokens, usage_events FROM snapshots WHERE id=?", (sid,)).fetchone()
            c.close()
        except sqlite3.Error:
            return s
        return {**s, **dict(r)} if r and r["usage_events"] else s

    def close(self) -> None:
        idx = self.idx
        self.idx = None
        if idx is not None:
            try:
                idx._close()
            except Exception:
                pass
        if self._aml_router is not None:
            self._aml_router.close_all()
        for h in list(self.http_logger.handlers):
            try:
                h.flush()
                h.close()
            except Exception:
                pass
            self.http_logger.removeHandler(h)


def _sid_ok(sid: str) -> bool:
    return bool(_SID_RE.fullmatch(str(sid or "")))


def _parse_int_arg(raw, name: str, *, lo: int | None = None, hi: int | None = None) -> int:
    if isinstance(raw, bool):
        raise ValueError(f"invalid {name}: 需要整数")
    try:
        v = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid {name}: 需要整数") from exc
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return v


_RULE_OUT_NAMES = frozenset({"agents.md", "claude.md", ".cursorrules", "copilot-instructions.md"})


_RULE_OUT_EXTS = frozenset({".md", ".mdc", ".cursorrules"})


def _validate_rule_out_path(out_raw, apply: bool = False) -> str | None:
    s = str(out_raw or "").strip()
    if not s:
        return None
    p = Path(s).expanduser()
    if p.exists() and p.is_dir():
        raise ValueError("规则文件路径不能是目录")
    if p.name.lower() not in _RULE_OUT_NAMES and p.suffix.lower() not in _RULE_OUT_EXTS:
        raise ValueError("规则文件仅允许 AGENTS.md / CLAUDE.md / .cursorrules 或 .md/.mdc 文件")
    return str(p)
