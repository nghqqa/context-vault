"""Codex / ChatGPT 桌面端原生保留项目目录迁移引擎 (纯 stdlib, 零第三方依赖)。

当检测到本机已安装 Codex / ChatGPT 桌面端 (~/.codex/state_5.sqlite) 时，
以原生 0.171+ 多轮 JSONL 格式与 4 个 SQLite 状态库写入迁移会话，保留各会话原属项目目录：
- state_5.sqlite: projects / project_roots / project_idempotency_keys / threads
- thread_history_1.sqlite: thread_turns / thread_items / thread_history_projection_state
- sqlite/codex.db: local_thread_catalog / sync_state
- .codex-global-state.sqlite: Electron 侧边栏双 ID 映射与展开状态
- session_index.jsonl & vault/migrations.jsonl

未检测到 state_5.sqlite 时使用 CLI rollout。桌面端预演与写入共用转换规则。
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from contextlib import ExitStack, closing
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from cv_core import BadMigrateTarget, cv_mod as _cv, live_context, writer_lock

CLI_VERSION = "0.171.0-alpha.13.2"
ORIGINATOR = "Codex Desktop"
EXCLUDED_LEAF_DIR_NAMES = frozenset({"dist", "tmp", "temp", "build", "node_modules"})
BAD_TITLE_PREFIXES = ("Analyzed ", "<CONTEXT_SUMMARY>", "[context-vault", "[迁移自")
GENERIC_TITLES = frozenset({"antigravity", "codex", "claude", "claude-code", "zcode", "dsh"})

_BACKUP_TARGETS = (
    "state_5.sqlite",
    "thread_history_1.sqlite",
    ".codex-global-state.sqlite",
    "sqlite/codex.db",
    "session_index.jsonl",
)


def codex_home() -> Path:
    """基于 cv.CODEX_SESSIONS 推导 ~/.codex 根目录（支持测试 monkeypatch 隔离）。"""
    return Path(_cv().CODEX_SESSIONS).parent


def has_codex_desktop(home: Path | None = None) -> bool:
    """检测目标 Codex 目录是否包含桌面端核心状态库 state_5.sqlite。"""
    h = home if home is not None else codex_home()
    return (h / "state_5.sqlite").is_file()


def norm_cwd(raw: str | None) -> str:
    """规范化工作区路径（去除 \\\\?\\ 与多余尾斜杠，保留盘符根路径）。"""
    s = (raw or "").strip()
    if s.startswith("\\\\?\\"):
        s = s[4:]
    if not s:
        return ""
    s = os.path.normpath(s)
    if len(s) > 3 and s.endswith(("\\", "/")):
        s = s.rstrip("\\/")
    return s


def is_valid_project_cwd(cwd: str | None) -> bool:
    """判断路径是否为本机真实存在的有效项目目录（排除空/未关联/临时产物目录）。"""
    norm = norm_cwd(cwd)
    if not norm or _cv()._is_ungrouped_cwd(norm):
        return False
    p = Path(norm)
    if p.name.lower() in EXCLUDED_LEAF_DIR_NAMES:
        return False
    return p.is_dir()


def _det_uuid4(ns_tag: str) -> str:
    """确定性派生符合 UUIDv4/RFC4122 位标记的 UUID 字符串。"""
    b = bytearray(uuid.uuid5(uuid.NAMESPACE_URL, ns_tag).bytes)
    b[6] = (b[6] & 0x0F) | 0x40
    b[8] = (b[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(b)))


def _parse_ts(raw: str | None, fallback: float) -> float:
    if not raw:
        return fallback
    s = str(raw).strip()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return dt.datetime.fromisoformat(s).timestamp()
    except ValueError:
        return fallback


def _iso_z(epoch: float) -> str:
    return (
        dt.datetime.fromtimestamp(epoch, tz=dt.timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _strip_summary_prefix(txt: str) -> str:
    s = txt.strip()
    if s.startswith("[context-vault 迁移摘要]") and "\n\n" in s:
        _, rest = s.split("\n\n", 1)
        if rest.strip():
            return rest.strip()
    return s


def clean_display_title(
    summary_title: str,
    turns: list[dict],
    raw_preview: str = "",
    fallback: str = "迁移会话",
) -> str:
    """选取干净的会话显示标题，跳过通用来源名及 Analyzed / <CONTEXT_SUMMARY> 等噪声前缀。"""
    def clean_one(s: str) -> str:
        return " ".join(str(s or "").replace("\r", " ").replace("\n", " ").split())

    def is_bad(s: str) -> bool:
        return (not s) or (s.lower() in GENERIC_TITLES) or s.startswith(BAD_TITLE_PREFIXES)

    st = clean_one(summary_title)
    if not is_bad(st):
        return st[:80]
    for t in turns:
        cand = clean_one(_strip_summary_prefix(str(t.get("user_text") or "")))
        if not is_bad(cand):
            return cand[:80]
    rp = clean_one(raw_preview)
    if not is_bad(rp):
        return rp[:80]
    for t in turns:
        for a in (t.get("assistants") or ()):
            raw_a = a[0] if isinstance(a, (tuple, list)) and a else a
            cand_a = clean_one(str(raw_a or ""))
            if not is_bad(cand_a):
                return cand_a[:80]
    safe_st = st if st and st.lower() not in GENERIC_TITLES else ""
    safe_rp = rp if rp and rp.lower() not in GENERIC_TITLES else ""
    return (safe_st or safe_rp or fallback)[:80]


def check_codex_desktop_running(home: Path | None = None) -> list[str]:
    """检测真实 Codex / ChatGPT 桌面端是否正在运行。

    仅当目标为真实用户主目录 ~/.codex 且未设置 CV_ALLOW_RUNNING_CODEX=1 时执行，
    避免临时目录测试被宿主打开的桌面端误拦截。
    """
    allow = os.environ.get("CV_ALLOW_RUNNING_CODEX", "").strip().lower()
    if allow in ("1", "true", "yes", "on"):
        return []
    target_home = (home if home is not None else codex_home()).resolve()
    real_home = (Path.home() / ".codex").resolve()
    if target_home != real_home:
        return []

    found: list[str] = []
    if sys.platform == "win32":
        try:
            proc = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq ChatGPT.exe", "/NH", "/FO", "CSV"],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for line in (proc.stdout or "").splitlines():
                if line.strip().lower().startswith('"chatgpt.exe"'):
                    found.append("ChatGPT.exe")
                    break
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            proc = subprocess.run(
                ["pgrep", "-x", "Codex"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if proc.returncode == 0 and (proc.stdout or "").strip():
                found.append("Codex")
        except (OSError, subprocess.TimeoutExpired):
            pass
    return found


class MigrationConflict(BadMigrateTarget):
    """Target history may have changed independently of the source."""


def _copy_database(source: Path, dest: Path) -> None:
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(dest)) as dst:
        src.backup(dst)


def backup_codex_desktop(vault: Path, home: Path | None = None) -> str:
    """备份 Codex Desktop 核心 SQLite 状态库与会话索引至 vault/backups/。"""
    src_home = home if home is not None else codex_home()
    broot = vault / "backups"
    broot.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    bdir = Path(tempfile.mkdtemp(prefix=f"codex-import-backup-{stamp}-", dir=broot))

    for rel in _BACKUP_TARGETS:
        sp, dp = src_home / rel, bdir / rel
        if sp.is_file():
            dp.parent.mkdir(parents=True, exist_ok=True)
            if rel.endswith((".sqlite", ".db")):
                _copy_database(sp, dp)
            else:
                shutil.copy2(sp, dp)
    return bdir.name


def extract_turns(env: dict, default_ts: float) -> tuple[list[dict], dict, float, float]:
    """从快照提取干净的多轮 (user, assistants[]) 结构（过滤 developer 与外部工具块）。"""
    conv = env.get("conversation") or []
    live, comp_summary = live_context(conv)
    all_ts = [_parse_ts(b.get("ts"), default_ts) for b in conv if b.get("ts")]
    created_ts = min(all_ts) if all_ts else default_ts
    updated_ts = max(all_ts) if all_ts else default_ts
    if updated_ts < created_ts:
        updated_ts = created_ts

    events: list[tuple[str, str, float]] = []
    losses = Counter()
    cur_ts = created_ts
    for b in live:
        if b.get("ts"):
            cur_ts = _parse_ts(b.get("ts"), cur_ts)
        bt = b.get("type")
        if bt == "text":
            role = b.get("role")
            txt = (b.get("content") or "").strip()
            if not txt or role == "developer":
                losses["developer" if role == "developer" else "empty text"] += 1
                continue
            if role in ("user", "assistant"):
                events.append((role, txt, cur_ts))
            else:
                losses[f"text:{role}"] += 1
        elif bt == "agent_message":
            txt = (b.get("content") or "").strip()
            if txt:
                author = b.get("author") or "agent"
                recipient = b.get("recipient") or "user"
                events.append(("assistant", f"[{author} → {recipient}] {txt}", cur_ts))
            else:
                losses["empty agent_message"] += 1
        else:
            losses[str(bt or "unknown")] += 1

    if comp_summary and comp_summary.strip():
        prefix = f"[context-vault 迁移摘要] 此前会话经过压缩, 摘要如下:\n\n{comp_summary.strip()}"
        if events and events[0][0] == "user":
            events[0] = ("user", f"{prefix}\n\n{events[0][1]}", events[0][2])
        else:
            events.insert(0, ("user", prefix, created_ts))

    if not events:
        cap = env.get("capture") or {}
        ag = cap.get("agent") or "unknown"
        sid = env.get("_sid") or env.get("id") or ""
        events = [("user", f"[迁移自 {ag} 会话 {sid}]", created_ts)]

    turns: list[dict] = []
    cur_turn: dict | None = None
    for role, txt, ts in events:
        if role == "user":
            if cur_turn is not None:
                turns.append(cur_turn)
            cur_turn = {"user_text": txt, "user_ts": ts, "assistants": []}
        else:
            if cur_turn is None:
                cur_turn = {
                    "user_text": "[迁移自历史上下文]",
                    "user_ts": created_ts,
                    "assistants": [],
                }
            cur_turn["assistants"].append((txt, ts))
    if cur_turn is not None:
        turns.append(cur_turn)

    return turns, dict(losses), created_ts, updated_ts


def desktop_preview(vault: Path, env: dict, tid: str) -> dict:
    turns, losses, start, end = extract_turns(env, _parse_ts(env.get("created_at"), time.time()))
    cwd = norm_cwd(env["capture"].get("cwd")) or str(Path.cwd())
    raw, lines, _, _ = build_desktop_rollout(env, tid, cwd, turns, start, end)
    dest = vault / "outbox" / f"rollout-desktop-{tid}.jsonl"
    _atomic_bytes(dest, raw)
    return {"dest": str(dest), "new_sid": tid, "applied": False, "lines": lines,
            "dropped": sum(losses.values()), "dropped_by_type": losses}


def _atomic_bytes(dest: Path, raw: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".cv-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, dest)
    finally:
        Path(tmp).unlink(missing_ok=True)


def build_desktop_rollout(
    env: dict,
    tid: str,
    cwd: str,
    turns: list[dict],
    created_ts: float,
    updated_ts: float,
    creator_user_id: str | None = None,
    creator_account_id: str | None = None,
) -> tuple[bytes, int, list[dict], list[dict]]:
    """构造 Codex Desktop 0.171+ JSONL rollout 字节流与精确字节偏移投影表。"""
    cap = env.get("capture") or {}
    src_agent = cap.get("agent") or "external"
    model_name = cap.get("model") or "gpt-6.1-sol"
    meta_payload = {
        "account_scoped": bool(creator_user_id and creator_account_id),
        "creator_user_id": creator_user_id,
        "creator_account_id": creator_account_id,
        "session_id": tid,
        "id": tid,
        "timestamp": _iso_z(created_ts),
        "cwd": cwd,
        "runtime_workspace_roots": [cwd],
        "originator": ORIGINATOR,
        "cli_version": CLI_VERSION,
        "source": "vscode",
        "thread_source": "user",
        "model_provider": "custom",
        "base_instructions": {
            "text": f"You are Codex, an agent based on GPT-6. [context-vault migrated session from {src_agent}]",
            "provenance": {"type": "model", "model": model_name},
        },
        "history_mode": "paginated",
        "context_window": {"window_id": _det_uuid4(f"ctxwin:{tid}")},
    }

    chunks: list[bytes] = []
    byte_off = 0
    ord_ = 0

    def push(obj: dict, ts_epoch: float) -> tuple[int, int, int]:
        nonlocal byte_off, ord_
        o = ord_
        obj_out = {"timestamp": _iso_z(ts_epoch), "ordinal": o, **obj}
        raw = (json.dumps(obj_out, ensure_ascii=False) + "\n").encode("utf-8")
        start_b = byte_off
        byte_off += len(raw)
        ord_ += 1
        chunks.append(raw)
        return o, start_b, byte_off

    push({"type": "session_meta", "payload": meta_payload}, created_ts)

    db_turns: list[dict] = []
    db_items: list[dict] = []

    for idx, t in enumerate(turns):
        turn_id = _det_uuid4(f"turn:{tid}:{idx}")
        t_start = float(t["user_ts"])
        t_end = float(t["assistants"][-1][1]) if t["assistants"] else t_start
        if t_end < t_start:
            t_end = t_start
        cur_date = dt.datetime.fromtimestamp(t_start).strftime("%Y-%m-%d")

        start_ord, start_byte, _ = push(
            {
                "type": "event_msg",
                "payload": {
                    "type": "task_started",
                    "turn_attribution": {
                        "turn_id": turn_id,
                        "turn_trigger": "composer",
                        "parent_turn_id": None,
                        "initiating_agent_path": None,
                        "root_turn_id": turn_id,
                    },
                    "turn_id": turn_id,
                    "root_turn_id": turn_id,
                    "started_at": int(t_start),
                    "model_context_window": 258400,
                    "collaboration_mode_kind": "default",
                },
            },
            t_start,
        )

        push(
            {
                "type": "turn_context",
                "payload": {
                    "turn_id": turn_id,
                    "root_turn_id": turn_id,
                    "disabled_plugin_ids": [],
                    "cwd": cwd,
                    "current_date": cur_date,
                    "approval_policy": "never",
                    "approvals_reviewer": "user",
                    "sandbox_policy": {"type": "disabled"},
                },
            },
            t_start,
        )

        u_item_id = _det_uuid4(f"uitem:{tid}:{idx}")
        u_client_id = _det_uuid4(f"ucli:{tid}:{idx}")
        u_text = str(t["user_text"])
        u_ms = int(t_start * 1000)

        push(
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "id": f"msg_{hashlib.sha1(u_item_id.encode()).hexdigest()[:24]}",
                    "role": "user",
                    "content": [{"type": "input_text", "text": u_text}],
                },
            },
            t_start,
        )
        u_ord, _, _ = push(
            {
                "type": "event_msg",
                "payload": {
                    "type": "item_completed",
                    "thread_id": tid,
                    "turn_id": turn_id,
                    "item": {
                        "type": "UserMessage",
                        "id": u_item_id,
                        "client_id": u_client_id,
                        "content": [{"type": "text", "text": u_text, "text_elements": []}],
                    },
                    "started_at_ms": u_ms,
                    "completed_at_ms": u_ms,
                },
            },
            t_start,
        )
        db_items.append(
            {
                "thread_id": tid,
                "turn_id": turn_id,
                "item_id": u_item_id,
                "rollout_ordinal": u_ord,
                "created_at_ms": u_ms,
                "item_type": "userMessage",
                "updated_at_ordinal": u_ord,
                "started_at_ms": u_ms,
                "completed_at_ms": u_ms,
                "item_json": json.dumps(
                    {
                        "type": "userMessage",
                        "id": u_item_id,
                        "clientId": u_client_id,
                        "content": [{"type": "text", "text": u_text, "text_elements": []}],
                    },
                    ensure_ascii=False,
                ),
            }
        )

        final_agent_id = None
        last_agent_text = ""
        for a_idx, (a_text, a_ts) in enumerate(t["assistants"]):
            if a_ts < t_start:
                a_ts = t_start
            a_ms = int(a_ts * 1000)
            a_item_id = "msg_" + hashlib.sha1(f"aitem:{tid}:{idx}:{a_idx}".encode()).hexdigest()[:44]
            a_ord, _, _ = push(
                {
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "thread_id": tid,
                        "turn_id": turn_id,
                        "item": {
                            "type": "AgentMessage",
                            "id": a_item_id,
                            "content": [{"type": "Text", "text": a_text}],
                            "phase": "final_answer",
                        },
                        "started_at_ms": a_ms,
                        "completed_at_ms": a_ms,
                    },
                },
                a_ts,
            )
            push(
                {
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "status": "completed",
                        "id": a_item_id,
                        "role": "assistant",
                        "content": [
                            {
                                "type": "output_text",
                                "text": a_text,
                                "annotations": [],
                                "logprobs": [],
                            }
                        ],
                        "phase": "final_answer",
                    },
                },
                a_ts,
            )
            db_items.append(
                {
                    "thread_id": tid,
                    "turn_id": turn_id,
                    "item_id": a_item_id,
                    "rollout_ordinal": a_ord,
                    "created_at_ms": a_ms,
                    "item_type": "agentMessage",
                    "updated_at_ordinal": a_ord,
                    "started_at_ms": a_ms,
                    "completed_at_ms": a_ms,
                    "item_json": json.dumps(
                        {
                            "type": "agentMessage",
                            "moderation": None,
                            "id": a_item_id,
                            "text": a_text,
                            "phase": "final_answer",
                            "memoryCitation": None,
                            "delivery": None,
                            "questions": None,
                        },
                        ensure_ascii=False,
                    ),
                }
            )
            final_agent_id = a_item_id
            last_agent_text = a_text

        end_ord, _, end_byte = push(
            {
                "type": "event_msg",
                "payload": {
                    "type": "task_complete",
                    "root_turn_id": turn_id,
                    "turn_id": turn_id,
                    "last_agent_message": last_agent_text[:2000],
                    "started_at": int(t_start),
                    "completed_at": int(t_end),
                    "duration_ms": max(0, int((t_end - t_start) * 1000)),
                },
            },
            t_end,
        )
        db_turns.append(
            {
                "thread_id": tid,
                "turn_id": turn_id,
                "rollout_ordinal": start_ord,
                "status": "completed",
                "error_json": None,
                "started_at": int(t_start),
                "completed_at": int(t_end),
                "duration_ms": max(0, int((t_end - t_start) * 1000)),
                "first_user_item_id": u_item_id,
                "final_agent_item_id": final_agent_id,
                "rollout_byte_offset": start_byte,
                "rollout_end_ordinal": end_ord,
                "rollout_end_byte_offset": end_byte,
                "root_turn_id": turn_id,
            }
        )

    return b"".join(chunks), ord_, db_turns, db_items


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _table_cols(conn: sqlite3.Connection, name: str) -> set[str]:
    return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({name})").fetchall()}


def _get_json_setting(conn: sqlite3.Connection, scope: str, key: str, default):
    row = conn.execute(
        "SELECT value FROM settings WHERE scope=? AND key=?", (scope, key)
    ).fetchone()
    if not row or row[0] is None:
        return default
    try:
        return json.loads(row[0])
    except Exception:
        return default


def _set_json_setting(conn: sqlite3.Connection, scope: str, key: str, val) -> None:
    conn.execute(
        "INSERT INTO settings(scope, key, value) VALUES(?, ?, ?)"
        " ON CONFLICT(scope, key) DO UPDATE SET value=excluded.value",
        (scope, key, json.dumps(val, ensure_ascii=False)),
    )


class CodexDesktopSession:
    """可复用的 Codex Desktop 状态写入上下文（支持整批只检查一次、仅备份一次、原子提交）。"""

    def __init__(self, vault: Path, *, home: Path | None = None):
        self.vault = Path(vault)
        self.home = Path(home) if home is not None else codex_home()
        self.backup_name: str | None = None
        self.imported_count = 0

        self.st_conn: sqlite3.Connection | None = None
        self.th_conn: sqlite3.Connection | None = None
        self.cdb_conn: sqlite3.Connection | None = None
        self.gs_conn: sqlite3.Connection | None = None

        self._creator_uid: str | None = None
        self._creator_acc: str | None = None
        self._threads_cols: set[str] = set()
        self._projects_cols: set[str] = set()
        self._has_projects_tbl = False
        self._has_project_roots_tbl = False
        self._has_idempotency_tbl = False
        self._has_th_tables = False
        self._has_cdb_catalog = False
        self._has_cdb_hosts = False
        self._has_cdb_meta = False
        self._has_cdb_sync = False
        self._has_gs_settings = False

        self._existing_roots: dict[str, str] = {}
        self._existing_legacy_by_path: dict[str, str] = {}
        self._next_pos = 0
        self._obs_seq = 0
        self._max_upd = 0.0

        self._local_projs: dict = {}
        self._proj_order: list = []
        self._unified_order: list = []
        self._map_by_host: dict = {}
        self._host_map: dict = {}
        self._t_assignments: dict = {}
        self._t_host_ids: dict = {}
        self._saved_roots: list = []
        self._saved_roots_lower: set[str] = set()
        self._gs_raw_inserts: list[tuple[str, str, str]] = []

        self._proj_cache: dict[str, tuple[str, str]] = {}
        self._session_index_updates: dict[str, dict] = {}
        self._receipts: dict[str, dict] = {}
        self._new_migrations: list[str] = []
        self._resources = ExitStack()
        self._staged: dict[Path, tuple[Path, str | None]] = {}
        self._pending = self.home / ".context-vault-import-pending.json"

    def __enter__(self) -> "CodexDesktopSession":
        c = _cv()
        if not has_codex_desktop(self.home):
            raise c.BadMigrateTarget(f"未检测到 Codex Desktop 状态库: {self.home / 'state_5.sqlite'}")
        running = check_codex_desktop_running(self.home)
        if running:
            raise c.BadMigrateTarget(
                "检测到 ChatGPT / Codex 桌面端正在运行 ("
                + ", ".join(running)
                + ")，请先完全关闭桌面端再执行写入，避免覆盖 SQLite 状态"
                "（或在确知安全时设置环境变量 CV_ALLOW_RUNNING_CODEX=1）"
            )
        try:
            self._resources.enter_context(writer_lock(self.home / ".context-vault-import-lock.sqlite"))
            if self._pending.exists():
                raise BadMigrateTarget(f"上次迁移中断，请先核对恢复清单: {self._pending}")
            self._open_all()
            for conn in (self.st_conn, self.th_conn, self.cdb_conn, self.gs_conn):
                if conn is not None and not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE")
            self.backup_name = backup_codex_desktop(self.vault, self.home)
            self._backup = self.vault / "backups" / self.backup_name
            self._stage = Path(self._resources.enter_context(tempfile.TemporaryDirectory(dir=self._backup)))
        except Exception:
            self._close_all()
            self._resources.close()
            raise
        return self

    def _open_all(self) -> None:
        st_path = self.home / "state_5.sqlite"
        self.st_conn = sqlite3.connect(st_path, timeout=30)
        self.st_conn.row_factory = sqlite3.Row

        if not _table_exists(self.st_conn, "threads"):
            raise _cv().BadMigrateTarget(f"Codex state_5.sqlite 缺少 threads 表: {st_path}")

        self._threads_cols = _table_cols(self.st_conn, "threads")
        self._has_projects_tbl = _table_exists(self.st_conn, "projects")
        if self._has_projects_tbl:
            self._projects_cols = _table_cols(self.st_conn, "projects")
            if "position" in self._projects_cols:
                row = self.st_conn.execute("SELECT COALESCE(MAX(position), -1) FROM projects").fetchone()
                self._next_pos = int(row[0]) + 1
        self._has_project_roots_tbl = _table_exists(self.st_conn, "project_roots")
        if self._has_project_roots_tbl:
            for pr in self.st_conn.execute("SELECT project_id, path FROM project_roots"):
                nk = norm_cwd(pr["path"]).lower()
                if nk:
                    self._existing_roots[nk] = str(pr["project_id"])
        self._has_idempotency_tbl = _table_exists(self.st_conn, "project_idempotency_keys")

        if {"source", "creator_user_id", "creator_account_id", "updated_at"} <= self._threads_cols:
            cr = self.st_conn.execute(
                "SELECT creator_user_id, creator_account_id FROM threads"
                " WHERE source='vscode' AND creator_user_id IS NOT NULL"
                " ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
            if cr:
                self._creator_uid = cr["creator_user_id"]
                self._creator_acc = cr["creator_account_id"]

        th_path = self.home / "thread_history_1.sqlite"
        if th_path.is_file():
            self.th_conn = sqlite3.connect(th_path, timeout=30)
            self._has_th_tables = (
                _table_exists(self.th_conn, "thread_turns")
                and _table_exists(self.th_conn, "thread_items")
                and _table_exists(self.th_conn, "thread_history_projection_state")
            )

        cdb_path = self.home / "sqlite" / "codex.db"
        if cdb_path.is_file():
            self.cdb_conn = sqlite3.connect(cdb_path, timeout=30)
            self._has_cdb_catalog = _table_exists(self.cdb_conn, "local_thread_catalog")
            self._has_cdb_hosts = _table_exists(self.cdb_conn, "local_thread_catalog_hosts")
            self._has_cdb_meta = _table_exists(self.cdb_conn, "local_thread_catalog_metadata")
            self._has_cdb_sync = _table_exists(self.cdb_conn, "local_thread_catalog_sync_state")
            if self._has_cdb_catalog:
                obs_row = self.cdb_conn.execute(
                    "SELECT COALESCE(MAX(observation_sequence), 0) FROM local_thread_catalog"
                ).fetchone()
                self._obs_seq = int((obs_row and obs_row[0]) or 0)
            if self._has_cdb_hosts:
                self.cdb_conn.execute(
                    "INSERT OR IGNORE INTO local_thread_catalog_hosts(host_id, host_kind) VALUES('local', 'local')"
                )

        gs_path = self.home / ".codex-global-state.sqlite"
        if gs_path.is_file():
            self.gs_conn = sqlite3.connect(gs_path, timeout=30)
            self._has_gs_settings = _table_exists(self.gs_conn, "settings")
            if self._has_gs_settings:
                lp = _get_json_setting(self.gs_conn, "global", "local-projects", {})
                self._local_projs = lp if isinstance(lp, dict) else {}
                for lpid, meta in self._local_projs.items():
                    if not isinstance(meta, dict):
                        continue
                    for rp in meta.get("rootPaths") or []:
                        nk = norm_cwd(rp).lower()
                        if nk:
                            self._existing_legacy_by_path[nk] = lpid

                po = _get_json_setting(self.gs_conn, "global", "project-order", [])
                self._proj_order = po if isinstance(po, list) else []

                uo = _get_json_setting(
                    self.gs_conn, "electron-owner-atoms:signed-out", "unified-sidebar-project-order-v1", []
                )
                self._unified_order = uo if isinstance(uo, list) else []

                mbh = _get_json_setting(
                    self.gs_conn, "global", "app-server-project-id-by-legacy-project-id-by-host", {}
                )
                self._map_by_host = mbh if isinstance(mbh, dict) else {}
                host_key = f"local:{norm_cwd(str(self.home)) or str(self.home)}"
                hm = self._map_by_host.get(host_key)
                if not isinstance(hm, dict):
                    hm = {}
                    self._map_by_host[host_key] = hm
                self._host_map = hm

                ta = _get_json_setting(self.gs_conn, "global", "thread-project-assignments", {})
                self._t_assignments = ta if isinstance(ta, dict) else {}

                thi = _get_json_setting(self.gs_conn, "global", "thread-project-membership-host-ids", {})
                self._t_host_ids = thi if isinstance(thi, dict) else {}

                ws_key = "electron-owner-value:electron-saved-workspace-roots:signed-out"
                sr = _get_json_setting(self.gs_conn, "global", ws_key, [])
                self._saved_roots = sr if isinstance(sr, list) else []
                self._saved_roots_lower = {norm_cwd(r).lower() for r in self._saved_roots if r}

        mig_path = self.vault / "migrations.jsonl"
        if mig_path.is_file():
            for line in mig_path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    e = json.loads(line)
                    src = str(e.get("source") or "").strip()
                    dest = str(e.get("dest") or "").strip()
                    if src and dest:
                        self._receipts[_cv()._norm_path(dest)] = e
                except ValueError:
                    pass

    def _lookup_summary_title(self, sid: str) -> str:
        vdb = self.vault / "vault.db"
        if not vdb.is_file():
            return ""
        conn = None
        try:
            conn = sqlite3.connect(vdb, timeout=10)
            row = conn.execute("SELECT summary_title FROM snapshots WHERE id=?", (sid,)).fetchone()
            return str(row[0] or "") if row else ""
        except sqlite3.Error:
            return ""
        finally:
            if conn is not None:
                conn.close()

    def _ensure_project(self, cwd: str, c_ms: int, u_ms: int) -> tuple[str, str]:
        assert self.st_conn is not None
        key = cwd.lower()
        cached = self._proj_cache.get(key)
        if cached is not None:
            server_pid, legacy_pid = cached
        else:
            server_pid = self._existing_roots.get(key) or _det_uuid4(f"codex-project:{key}")
            legacy_pid = self._existing_legacy_by_path.get(key) or _det_uuid4(f"codex-legacy-project:{key}")

        pname = Path(cwd).name or cwd

        if self._has_projects_tbl:
            if self.st_conn.execute("SELECT id FROM projects WHERE id=?", (server_pid,)).fetchone():
                self.st_conn.execute(
                    "UPDATE projects SET name=?, created_at_ms=MIN(created_at_ms, ?),"
                    " updated_at_ms=MAX(updated_at_ms, ?) WHERE id=?",
                    (pname, c_ms, u_ms, server_pid),
                )
            else:
                if "position" in self._projects_cols:
                    self.st_conn.execute(
                        "INSERT INTO projects(id, name, metadata, position, created_at_ms, updated_at_ms)"
                        " VALUES(?, ?, '{}', ?, ?, ?)",
                        (server_pid, pname, self._next_pos, c_ms, u_ms),
                    )
                    self._next_pos += 1
                else:
                    self.st_conn.execute(
                        "INSERT INTO projects(id, name, metadata, created_at_ms, updated_at_ms)"
                        " VALUES(?, ?, '{}', ?, ?)",
                        (server_pid, pname, c_ms, u_ms),
                    )

        if self._has_project_roots_tbl:
            self.st_conn.execute(
                "INSERT OR IGNORE INTO project_roots(project_id, position, path) VALUES(?, 0, ?)",
                (server_pid, cwd),
            )

        if self._has_idempotency_tbl:
            self.st_conn.execute(
                "INSERT OR REPLACE INTO project_idempotency_keys(key, project_id, created_at_ms)"
                " VALUES(?, ?, ?)",
                (legacy_pid, server_pid, c_ms),
            )

        return server_pid, legacy_pid

    def _remember_project(self, cwd, c_ms, u_ms, server_pid, legacy_pid):
        key = cwd.lower()
        pname = Path(cwd).name or cwd
        if self._has_gs_settings:
            if legacy_pid not in self._local_projs or not isinstance(self._local_projs[legacy_pid], dict):
                self._local_projs[legacy_pid] = {
                    "id": legacy_pid,
                    "name": pname,
                    "rootPaths": [cwd],
                    "createdAt": c_ms,
                    "updatedAt": u_ms,
                }
            else:
                meta = self._local_projs[legacy_pid]
                prev_c = int(meta.get("createdAt") or c_ms)
                prev_u = int(meta.get("updatedAt") or 0)
                meta["createdAt"] = min(prev_c, c_ms)
                meta["updatedAt"] = max(prev_u, u_ms)
            self._existing_legacy_by_path.setdefault(key, legacy_pid)

            if legacy_pid not in self._proj_order:
                self._proj_order.append(legacy_pid)
            u_entry = f"codex:project:{legacy_pid}"
            if u_entry not in self._unified_order:
                self._unified_order.append(u_entry)
            self._host_map[legacy_pid] = server_pid
            self._gs_raw_inserts.append(
                ("electron-owner-atoms:signed-out", f"sidebar-project-expanded-v1-codex:{legacy_pid}", "false")
            )
            if key not in self._saved_roots_lower:
                self._saved_roots.append(cwd)
                self._saved_roots_lower.add(key)

        self._proj_cache[key] = (server_pid, legacy_pid)

    def import_one(self, env: dict, sid: str, session_id: str, *, summary_title: str = "") -> dict:
        connections = [c for c in (self.st_conn, self.th_conn, self.cdb_conn, self.gs_conn) if c is not None]
        for conn in connections:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            conn.execute("SAVEPOINT import_thread")
        counters = self._next_pos, self._obs_seq, self._max_upd
        try:
            return self._import_one(env, sid, session_id, summary_title=summary_title)
        except Exception:
            self._next_pos, self._obs_seq, self._max_upd = counters
            for conn in connections:
                conn.execute("ROLLBACK TO import_thread")
            raise
        finally:
            for conn in connections:
                conn.execute("RELEASE import_thread")

    def _import_one(
        self,
        env: dict,
        sid: str,
        session_id: str,
        *,
        summary_title: str = "",
    ) -> dict:
        """写入单条会话至 Codex Desktop rollout + 全部已发现状态库。"""
        assert self.st_conn is not None
        cap = env.get("capture") or {}
        cwd = norm_cwd(cap.get("cwd")) or norm_cwd(str(Path.cwd()))
        tid = str(session_id)
        fallback_ts = _parse_ts(env.get("created_at"), time.time())
        turns, losses, created_ts, updated_ts = extract_turns(env, fallback_ts)
        c_sec, u_sec = int(created_ts), int(updated_ts)
        c_ms, u_ms = int(created_ts * 1000), int(updated_ts * 1000)
        self._max_upd = max(self._max_upd, float(updated_ts))

        st_title = summary_title or self._lookup_summary_title(sid)
        raw_preview = _strip_summary_prefix(str(turns[0].get("user_text") or ""))
        disp_name = clean_display_title(st_title, turns, raw_preview)
        title_str = (
            disp_name
            if disp_name and not raw_preview.startswith("<CONTEXT_SUMMARY>")
            else (raw_preview or disp_name)
        )[:500]
        if not title_str:
            title_str = "迁移会话"

        sessions_root = self.home / "sessions"
        existing_rollouts = (
            sorted(sessions_root.glob(f"*/*/*/rollout-*-{tid}.jsonl"))
            if sessions_root.is_dir()
            else []
        )
        if existing_rollouts:
            dest = existing_rollouts[-1]
        else:
            day = dt.datetime.fromtimestamp(created_ts)
            fname_ts = day.strftime("%Y-%m-%dT%H-%M-%S")
            dest = sessions_root / f"{day:%Y}" / f"{day:%m}" / f"{day:%d}" / f"rollout-{fname_ts}-{tid}.jsonl"
        raw_bytes, next_ord, db_turns, db_items = build_desktop_rollout(
            env, tid, cwd, turns, created_ts, updated_ts, self._creator_uid, self._creator_acc
        )
        digest = hashlib.sha256(raw_bytes).hexdigest()
        norm_dest = _cv()._norm_path(dest)
        previous = self._receipts.get(norm_dest, {})
        original = hashlib.sha256(dest.read_bytes()).hexdigest() if dest.is_file() else None
        if tid in self._session_index_updates or (original and original not in (previous.get("sha256"), digest)):
            raise MigrationConflict(f"迁移冲突，目标会话已续写或旧记录缺少可验证的校验值，已保留: {dest}")
        tmp_dest = self._stage / f"{tid}.jsonl"
        tmp_dest.write_bytes(raw_bytes)
        server_pid, legacy_pid = self._ensure_project(cwd, c_ms, u_ms)

        model_name = cap.get("model") or "gpt-6.1-sol"
        full_cols = {
            "id": tid,
            "rollout_path": str(dest),
            "created_at": c_sec,
            "updated_at": u_sec,
            "source": "vscode",
            "model_provider": "custom",
            "cwd": cwd,
            "title": title_str,
            "sandbox_policy": '{"type":"disabled"}',
            "approval_mode": "never",
            "tokens_used": 0,
            "has_user_event": 1,
            "archived": 0,
            "archived_at": None,
            "cli_version": CLI_VERSION,
            "first_user_message": title_str,
            "memory_mode": "enabled",
            "model": model_name,
            "reasoning_effort": "high",
            "created_at_ms": c_ms,
            "updated_at_ms": u_ms,
            "thread_source": "user",
            "preview": title_str,
            "recency_at": u_sec,
            "recency_at_ms": u_ms,
            "history_mode": "paginated",
            "name": disp_name,
            "is_pinned": 0,
            "project_id": server_pid,
            "originator": ORIGINATOR,
            "creator_user_id": self._creator_uid,
            "creator_account_id": self._creator_acc,
        }
        col_names = [k for k in full_cols if k in self._threads_cols]
        update_cols = [
            k for k in (
                "rollout_path", "updated_at", "cwd", "title", "first_user_message",
                "model", "updated_at_ms", "preview", "recency_at", "recency_at_ms",
                "history_mode", "name", "project_id", "originator",
                "creator_user_id", "creator_account_id",
            )
            if k in col_names
        ]
        placeholders = ",".join("?" for _ in col_names)
        updates = ",".join(f"{k}=excluded.{k}" for k in update_cols)
        sql = f"INSERT INTO threads({','.join(col_names)}) VALUES({placeholders})"
        if updates:
            sql += f" ON CONFLICT(id) DO UPDATE SET {updates}"
        self.st_conn.execute(sql, [full_cols[k] for k in col_names])

        if self.th_conn is not None and self._has_th_tables:
            self.th_conn.execute("DELETE FROM thread_items WHERE thread_id=?", (tid,))
            self.th_conn.execute("DELETE FROM thread_turns WHERE thread_id=?", (tid,))
            self.th_conn.execute("DELETE FROM thread_history_projection_state WHERE thread_id=?", (tid,))
            self.th_conn.executemany(
                """
                INSERT INTO thread_turns(
                    thread_id, turn_id, rollout_ordinal, status, error_json,
                    started_at, completed_at, duration_ms, first_user_item_id,
                    final_agent_item_id, rollout_byte_offset, rollout_end_ordinal,
                    rollout_end_byte_offset, root_turn_id
                ) VALUES(:thread_id, :turn_id, :rollout_ordinal, :status, :error_json,
                         :started_at, :completed_at, :duration_ms, :first_user_item_id,
                         :final_agent_item_id, :rollout_byte_offset, :rollout_end_ordinal,
                         :rollout_end_byte_offset, :root_turn_id)
                """,
                db_turns,
            )
            self.th_conn.executemany(
                """
                INSERT INTO thread_items(
                    thread_id, turn_id, item_id, rollout_ordinal, created_at_ms,
                    item_json, item_type, updated_at_ordinal, started_at_ms, completed_at_ms
                ) VALUES(:thread_id, :turn_id, :item_id, :rollout_ordinal, :created_at_ms,
                         :item_json, :item_type, :updated_at_ordinal, :started_at_ms, :completed_at_ms)
                """,
                db_items,
            )
            self.th_conn.execute(
                "INSERT INTO thread_history_projection_state(thread_id, next_rollout_byte_offset, next_rollout_ordinal)"
                " VALUES(?, ?, ?)",
                (tid, len(raw_bytes), next_ord),
            )

        if self.cdb_conn is not None and self._has_cdb_catalog:
            self._obs_seq += 1
            self.cdb_conn.execute(
                """
                INSERT INTO local_thread_catalog(
                    host_id, thread_id, display_title, source_created_at, source_updated_at,
                    cwd, source_kind, source_detail, model_provider, git_branch,
                    observation_sequence, missing_candidate, thread_source,
                    source_recency_at, pending_observed_title, project_id
                ) VALUES('local', ?, ?, ?, ?, ?, 'vscode', NULL, 'custom', NULL, ?, 0, 'user', ?, 0, ?)
                ON CONFLICT(host_id, thread_id) DO UPDATE SET
                    display_title=excluded.display_title,
                    source_updated_at=excluded.source_updated_at,
                    cwd=excluded.cwd,
                    observation_sequence=excluded.observation_sequence,
                    missing_candidate=0,
                    source_recency_at=excluded.source_recency_at,
                    project_id=excluded.project_id
                """,
                (tid, disp_name, float(c_sec), float(u_sec), cwd, self._obs_seq, float(u_sec), server_pid),
            )

        self._remember_project(cwd, c_ms, u_ms, server_pid, legacy_pid)
        self._staged[dest] = (tmp_dest, original)
        if self._has_gs_settings:
            self._t_assignments[tid] = {"projectKind": "local", "projectId": legacy_pid}
            self._t_host_ids[tid] = "local"

        self._session_index_updates[tid] = {
            "id": tid,
            "thread_name": disp_name,
            "updated_at": _iso_z(updated_ts),
        }

        if previous.get("source") != sid or previous.get("sha256") != digest:
            self._new_migrations.append(
                json.dumps(
                    {
                        "dest": norm_dest,
                        "source": sid,
                        "baseline": None,
                        "sha256": digest,
                        "at": _cv().now_iso(),
                        "target": "codex",
                    },
                    ensure_ascii=False,
                )
            )

        self.imported_count += 1
        return {
            "lines": next_ord,
            "dropped": sum(losses.values()),
            "dropped_by_type": losses,
            "dest": str(dest),
            "new_sid": tid,
            "applied": True,
            "desktop_registered": True,
            "project_id": server_pid,
            "backup": self.backup_name,
        }

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        try:
            if exc_type is None and self.imported_count > 0:
                with writer_lock(self.vault / ".migration-lock.sqlite"):
                    self._commit_all()
        finally:
            self._close_all()
            self._resources.close()

    def _commit_all(self) -> None:
        now_ms = int(time.time() * 1000)
        if self.cdb_conn is not None:
            if self._has_cdb_meta:
                self.cdb_conn.execute(
                    "UPDATE local_thread_catalog_metadata SET catalog_revision = catalog_revision + 1 WHERE id=1"
                )
            if self._has_cdb_sync:
                self.cdb_conn.execute(
                    "UPDATE local_thread_catalog_sync_state"
                    " SET watermark_updated_at = MAX(COALESCE(watermark_updated_at, 0), ?),"
                    " observation_sequence = MAX(observation_sequence, ?),"
                    " last_full_reconciled_at = ?"
                    " WHERE host_id='local'",
                    (self._max_upd, self._obs_seq, now_ms),
                )

        if self.gs_conn is not None and self._has_gs_settings:
            for scope, key, val in self._gs_raw_inserts:
                self.gs_conn.execute(
                    "INSERT OR IGNORE INTO settings(scope, key, value) VALUES(?, ?, ?)",
                    (scope, key, val),
                )
            _set_json_setting(self.gs_conn, "global", "local-projects", self._local_projs)
            _set_json_setting(self.gs_conn, "global", "project-order", self._proj_order)
            _set_json_setting(
                self.gs_conn,
                "electron-owner-atoms:signed-out",
                "unified-sidebar-project-order-v1",
                self._unified_order,
            )
            _set_json_setting(
                self.gs_conn,
                "global",
                "app-server-project-id-by-legacy-project-id-by-host",
                self._map_by_host,
            )
            _set_json_setting(self.gs_conn, "global", "thread-project-assignments", self._t_assignments)
            _set_json_setting(
                self.gs_conn, "global", "thread-project-membership-host-ids", self._t_host_ids
            )
            _set_json_setting(
                self.gs_conn,
                "global",
                "electron-owner-value:electron-saved-workspace-roots:signed-out",
                self._saved_roots,
            )

        files = {}
        for dest, (staged, original) in self._staged.items():
            current = hashlib.sha256(dest.read_bytes()).hexdigest() if dest.exists() else None
            if current != original:
                raise MigrationConflict(f"迁移冲突，准备期间目标已改变，已保留: {dest}")
            files[dest] = (staged, self._backup / dest.relative_to(self.home))
        if self._session_index_updates:
            si_path = self.home / "session_index.jsonl"
            si_lines: list[str] = []
            if si_path.is_file():
                for ln in si_path.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not ln.strip():
                        continue
                    try:
                        obj = json.loads(ln)
                        if obj.get("id") in self._session_index_updates:
                            continue
                    except ValueError:
                        pass
                    si_lines.append(ln)
            for obj in self._session_index_updates.values():
                si_lines.append(json.dumps(obj, ensure_ascii=False))
            stage_index = self._stage / "index"
            stage_index.write_bytes(("\n".join(si_lines) + "\n").encode("utf-8"))
            files[si_path] = (stage_index, self._backup / "session_index.jsonl")

        if self._new_migrations:
            mig_path = self.vault / "migrations.jsonl"
            stage_receipts = self._stage / "receipts"
            previous = mig_path.read_bytes() if mig_path.exists() else b""
            separator = b"\n" if previous and not previous.endswith(b"\n") else b""
            stage_receipts.write_bytes(previous + separator + ("\n".join(self._new_migrations) + "\n").encode("utf-8"))
            files[mig_path] = (stage_receipts, self._backup / "vault-migrations.jsonl")

        preimages = {}
        for dest, (_, backup) in files.items():
            if dest.is_file():
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, backup)
                preimages[dest] = backup
            else:
                preimages[dest] = None
        manifest = {"backup": str(self._backup.resolve()), "vault": str(self.vault.resolve()),
                    "files": {str(p.resolve()): str(b.resolve()) if b else None for p, b in preimages.items()}}
        _cv().atomic_write_text(self._pending, json.dumps(manifest, ensure_ascii=False), fsync=True)
        published, committed = [], []
        try:
            for dest, (staged, _) in files.items():
                _atomic_bytes(dest, staged.read_bytes())
                published.append(dest)
            databases = (("state_5.sqlite", self.st_conn), ("thread_history_1.sqlite", self.th_conn),
                         ("sqlite/codex.db", self.cdb_conn), (".codex-global-state.sqlite", self.gs_conn))
            for rel, conn in databases:
                if conn is not None:
                    conn.commit()
                    committed.append(rel)
            self._pending.unlink()
        except BaseException:
            self._close_all()
            try:
                for rel in committed:
                    _copy_database(self._backup / rel, self.home / rel)
                for dest in reversed(published):
                    backup = preimages[dest]
                    if backup is None:
                        dest.unlink(missing_ok=True)
                    else:
                        _atomic_bytes(dest, backup.read_bytes())
                self._pending.unlink(missing_ok=True)
            except Exception as recovery_error:
                raise BadMigrateTarget(f"迁移恢复未完成，保留了备份及恢复清单: {self._pending}") from recovery_error
            raise

    def _close_all(self) -> None:
        for attr in ("st_conn", "th_conn", "cdb_conn", "gs_conn"):
            conn = getattr(self, attr, None)
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
                setattr(self, attr, None)


def import_to_codex_desktop(
    vault: Path,
    env: dict,
    sid: str,
    session_id: str,
    *,
    summary_title: str = "",
    batch: CodexDesktopSession | None = None,
) -> dict:
    """向 Codex / ChatGPT 桌面端导入单条或复用批次上下文导入会话。"""
    if batch is not None:
        return batch.import_one(env, sid, session_id, summary_title=summary_title)
    with CodexDesktopSession(vault) as ctx:
        return ctx.import_one(env, sid, session_id, summary_title=summary_title)
