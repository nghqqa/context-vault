"""Context Vault v0.19.0 连续工作持久化底座 (纯 Python 3.9+ 标准库, 零第三方依赖)。

数据分层原则:
- A. 不可变原始证据: snapshots/cv_*.json 与 snapshots 表 (本模块永不改写);
- B. 可重建派生数据: search_index.db 及 origin='auto' 的候选进度项 (删库重建不丢用户数据);
- C. 用户维护持久化数据: projects / project_workstreams / project_sources /
  project_aliases / project_link_history / tasks / task_events /
  progress_items / progress_events / task_requirement_links / continuity_settings。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from cv_core import db as core_db, now_iso

CONTINUITY_SCHEMA_VERSION = 2
MIN_READER_VERSION = 1


class SchemaVersionTooNewError(RuntimeError):
    """数据库中的连续工作 schema 版本高于当前程序支持版本。"""


class ContinuityError(ValueError):
    """连续工作领域层可诊断错误。"""


class ProjectNotFoundError(LookupError):
    """未找到匹配项目。"""


class ProjectAmbiguityError(ContinuityError):
    """项目名称或别名命中多个候选，需要用户显式消歧。"""

    def __init__(self, message: str, candidates: list[dict] | None = None):
        super().__init__(message)
        self.candidates = candidates or []


class RevisionConflictError(ContinuityError):
    """乐观锁 revision 不匹配，防止多 Agent 互相覆盖进度。"""


class UserConfirmedProtectedError(PermissionError):
    """用户已确认或已验收内容不允许 Agent 静默覆盖。"""


class PolicyDeniedError(PermissionError):
    """本地 MCP 权限策略拒绝访问或写入。"""


CONTINUITY_DDL = """
CREATE TABLE IF NOT EXISTS cv_schema_meta(
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects(
  project_id TEXT PRIMARY KEY,
  display_name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active',
  git_repo_key TEXT NOT NULL DEFAULT '',
  git_remote_sanitized TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  last_activity_at TEXT NOT NULL DEFAULT '',
  archived INTEGER NOT NULL DEFAULT 0,
  archive_reason TEXT NOT NULL DEFAULT '',
  source_kind TEXT NOT NULL DEFAULT 'manual',
  metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS project_workstreams(
  workstream_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  archived INTEGER NOT NULL DEFAULT 0,
  sort_order INTEGER NOT NULL DEFAULT 0,
  UNIQUE(project_id, name)
);

CREATE TABLE IF NOT EXISTS project_sources(
  source_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  workstream_id TEXT NOT NULL DEFAULT '',
  path TEXT NOT NULL,
  norm_path TEXT NOT NULL,
  platform_kind TEXT NOT NULL,
  source_kind TEXT NOT NULL DEFAULT 'manual',
  git_common_dir TEXT NOT NULL DEFAULT '',
  git_repo_key TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  linked_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  unlinked_at TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  basis TEXT NOT NULL DEFAULT ''
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_project_sources_active_norm
  ON project_sources(norm_path) WHERE active = 1;
CREATE INDEX IF NOT EXISTS idx_project_sources_project
  ON project_sources(project_id, active);
CREATE INDEX IF NOT EXISTS idx_project_sources_git
  ON project_sources(git_common_dir) WHERE active = 1 AND git_common_dir != '';

CREATE TABLE IF NOT EXISTS project_aliases(
  alias_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  alias TEXT NOT NULL,
  norm_alias TEXT NOT NULL,
  confirmed INTEGER NOT NULL DEFAULT 1,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_project_aliases_norm
  ON project_aliases(norm_alias, active);
CREATE INDEX IF NOT EXISTS idx_project_aliases_project
  ON project_aliases(project_id, active);

CREATE TABLE IF NOT EXISTS project_link_history(
  event_id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id TEXT NOT NULL,
  action TEXT NOT NULL,
  target_kind TEXT NOT NULL,
  target_id TEXT NOT NULL,
  before_json TEXT NOT NULL DEFAULT '{}',
  after_json TEXT NOT NULL DEFAULT '{}',
  actor TEXT NOT NULL DEFAULT 'user',
  undone INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_project_link_history_project
  ON project_link_history(project_id, event_id DESC);

CREATE TABLE IF NOT EXISTS tasks(
  task_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  workstream_id TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'todo',
  priority TEXT NOT NULL DEFAULT 'normal',
  blocked_reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  completed_at TEXT NOT NULL DEFAULT '',
  source_agent TEXT NOT NULL DEFAULT 'user',
  source_snapshot TEXT NOT NULL DEFAULT '',
  source_block INTEGER,
  source_kind TEXT NOT NULL DEFAULT 'manual',
  evidence_refs_json TEXT NOT NULL DEFAULT '[]',
  idempotency_key TEXT NOT NULL DEFAULT '',
  revision INTEGER NOT NULL DEFAULT 1,
  user_confirmed INTEGER NOT NULL DEFAULT 0,
  verification_status TEXT NOT NULL DEFAULT 'unverified',
  acceptance_status TEXT NOT NULL DEFAULT 'pending',
  archived INTEGER NOT NULL DEFAULT 0
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_idempotency
  ON tasks(project_id, source_agent, idempotency_key) WHERE idempotency_key != '';
CREATE INDEX IF NOT EXISTS idx_tasks_proj_status
  ON tasks(project_id, archived, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_tasks_proj_ws
  ON tasks(project_id, workstream_id, archived);

CREATE TABLE IF NOT EXISTS task_events(
  event_id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  action TEXT NOT NULL,
  actor TEXT NOT NULL,
  source_agent TEXT NOT NULL DEFAULT '',
  source_snapshot TEXT NOT NULL DEFAULT '',
  source_block INTEGER,
  before_json TEXT NOT NULL DEFAULT '{}',
  after_json TEXT NOT NULL DEFAULT '{}',
  note TEXT NOT NULL DEFAULT '',
  revision_before INTEGER,
  revision_after INTEGER,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_task_events_task
  ON task_events(task_id, event_id DESC);
CREATE INDEX IF NOT EXISTS idx_task_events_proj
  ON task_events(project_id, event_id DESC);

CREATE TABLE IF NOT EXISTS progress_items(
  item_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  workstream_id TEXT NOT NULL DEFAULT '',
  task_id TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL,
  content TEXT NOT NULL,
  excerpt TEXT NOT NULL DEFAULT '',
  origin TEXT NOT NULL DEFAULT 'user',
  review_status TEXT NOT NULL DEFAULT 'candidate',
  verification_status TEXT NOT NULL DEFAULT 'unverified',
  acceptance_status TEXT NOT NULL DEFAULT 'pending',
  supersedes_id TEXT NOT NULL DEFAULT '',
  superseded_by TEXT NOT NULL DEFAULT '',
  source_agent TEXT NOT NULL DEFAULT 'user',
  source_snapshot TEXT NOT NULL DEFAULT '',
  source_block INTEGER,
  evidence_refs_json TEXT NOT NULL DEFAULT '[]',
  confidence_note TEXT NOT NULL DEFAULT '',
  is_quoted_or_pasted INTEGER NOT NULL DEFAULT 0,
  dedup_key TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  revision INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  confirmed_at TEXT NOT NULL DEFAULT '',
  confirmed_by TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_progress_proj_kind
  ON progress_items(project_id, active, kind, review_status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_progress_proj_ws
  ON progress_items(project_id, workstream_id, active);
CREATE UNIQUE INDEX IF NOT EXISTS idx_progress_auto_dedup
  ON progress_items(project_id, dedup_key) WHERE dedup_key != '' AND active = 1;

CREATE TABLE IF NOT EXISTS progress_events(
  event_id INTEGER PRIMARY KEY AUTOINCREMENT,
  item_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  action TEXT NOT NULL,
  actor TEXT NOT NULL,
  before_json TEXT NOT NULL DEFAULT '{}',
  after_json TEXT NOT NULL DEFAULT '{}',
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_progress_events_item
  ON progress_events(item_id, event_id DESC);

CREATE TABLE IF NOT EXISTS task_requirement_links(
  task_id TEXT NOT NULL,
  item_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  created_by TEXT NOT NULL DEFAULT 'user',
  PRIMARY KEY(task_id, item_id)
);

CREATE TABLE IF NOT EXISTS continuity_settings(
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS work_events(
  event_id TEXT PRIMARY KEY,
  idempotency_key TEXT NOT NULL UNIQUE,
  message_uid TEXT NOT NULL,
  project_id TEXT NOT NULL,
  workstream_id TEXT NOT NULL DEFAULT '',
  workstream_basis TEXT NOT NULL DEFAULT '',
  session_ref TEXT NOT NULL,
  snapshot_id TEXT NOT NULL,
  block_idx INTEGER NOT NULL,
  clause_idx INTEGER NOT NULL DEFAULT 0,
  agent TEXT NOT NULL,
  ts TEXT NOT NULL,
  event_type TEXT NOT NULL,
  origin TEXT NOT NULL,
  summary TEXT NOT NULL,
  excerpt TEXT NOT NULL,
  confidence REAL NOT NULL,
  confidence_band TEXT NOT NULL,
  reasons_json TEXT NOT NULL DEFAULT '[]',
  is_quoted_or_pasted INTEGER NOT NULL DEFAULT 0,
  is_text_claim_only INTEGER NOT NULL DEFAULT 0,
  is_mcp_report INTEGER NOT NULL DEFAULT 0,
  suggested_exec_status TEXT,
  verification_status TEXT NOT NULL DEFAULT 'unverified',
  review_status TEXT NOT NULL DEFAULT 'pending',
  acceptance_status TEXT NOT NULL DEFAULT 'pending',
  matched_task_id TEXT NOT NULL DEFAULT '',
  match_action TEXT NOT NULL DEFAULT 'none',
  match_score REAL NOT NULL DEFAULT 0,
  match_reasons_json TEXT NOT NULL DEFAULT '[]',
  conflict_flags_json TEXT NOT NULL DEFAULT '[]',
  supersedes_event_id TEXT NOT NULL DEFAULT '',
  aggregation_key TEXT NOT NULL DEFAULT '',
  evidence_refs_json TEXT NOT NULL DEFAULT '[]',
  next_step TEXT NOT NULL DEFAULT '',
  extractor_version TEXT NOT NULL,
  raw_flags_json TEXT NOT NULL DEFAULT '[]',
  user_modified_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_we_proj_ts ON work_events(project_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_we_proj_review ON work_events(project_id, review_status, ts DESC);
CREATE INDEX IF NOT EXISTS idx_we_task ON work_events(matched_task_id);
CREATE INDEX IF NOT EXISTS idx_we_agg ON work_events(project_id, aggregation_key);

CREATE TABLE IF NOT EXISTS autotrack_cursors(
  snapshot_id TEXT PRIMARY KEY,
  session_ref TEXT NOT NULL DEFAULT '',
  parent_snapshot TEXT NOT NULL DEFAULT '',
  last_block_idx INTEGER NOT NULL DEFAULT -1,
  seen_uids_json TEXT NOT NULL DEFAULT '[]',
  extractor_version TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'done',
  retry_count INTEGER NOT NULL DEFAULT 0,
  last_error TEXT NOT NULL DEFAULT '',
  processed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_at_cur_status ON autotrack_cursors(status);

CREATE TABLE IF NOT EXISTS autotrack_queue(
  snapshot_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT 'sync',
  status TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 3,
  next_retry_at TEXT NOT NULL DEFAULT '',
  last_error TEXT NOT NULL DEFAULT '',
  enqueued_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_at_q_status ON autotrack_queue(status, next_retry_at, enqueued_at);

CREATE TABLE IF NOT EXISTS autotrack_corrections(
  corr_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  scope_kind TEXT NOT NULL,
  scope_key TEXT NOT NULL,
  target_value TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_at_corr_uniq
  ON autotrack_corrections(project_id, scope_kind, scope_key) WHERE active = 1;
CREATE INDEX IF NOT EXISTS idx_at_corr_proj ON autotrack_corrections(project_id, active);

CREATE TABLE IF NOT EXISTS autotrack_undo_log(
  undo_id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id TEXT NOT NULL,
  action TEXT NOT NULL,
  target_kind TEXT NOT NULL,
  target_id TEXT NOT NULL,
  before_json TEXT NOT NULL DEFAULT '{}',
  after_json TEXT NOT NULL DEFAULT '{}',
  expected_rev INTEGER,
  label TEXT NOT NULL DEFAULT '',
  undone INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_at_undo_proj ON autotrack_undo_log(project_id, undo_id DESC);

CREATE TABLE IF NOT EXISTS autotrack_task_reports(
  report_id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  event_id TEXT NOT NULL,
  agent TEXT NOT NULL,
  event_type TEXT NOT NULL,
  origin TEXT NOT NULL,
  summary TEXT NOT NULL,
  verification_status TEXT NOT NULL DEFAULT 'unverified',
  conflict_flags_json TEXT NOT NULL DEFAULT '[]',
  ts TEXT NOT NULL,
  UNIQUE(task_id, event_id)
);
CREATE INDEX IF NOT EXISTS idx_at_rep_task ON autotrack_task_reports(task_id, ts DESC);
"""

_CORE_CONTINUITY_TABLES = frozenset({
    "cv_schema_meta",
    "projects",
    "project_workstreams",
    "project_sources",
    "project_aliases",
    "project_link_history",
    "tasks",
    "task_events",
    "progress_items",
    "progress_events",
    "task_requirement_links",
    "continuity_settings",
    "work_events",
    "autotrack_cursors",
    "autotrack_queue",
    "autotrack_corrections",
    "autotrack_undo_log",
    "autotrack_task_reports",
})


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def utc_now_iso() -> str:
    return now_iso()


def auto_project_id(norm_p: str) -> str:
    digest = hashlib.sha256(norm_p.encode("utf-8", errors="replace")).hexdigest()[:12]
    return f"auto_{digest}"


def is_windows_path(path: str) -> bool:
    s = str(path or "").replace("\\", "/")
    return (len(s) >= 2 and s[1] == ":" and s[0].isalpha()) or s.startswith("//")


def path_platform_kind(path: str) -> str:
    return "windows" if is_windows_path(path) else "posix"


def normalize_path(path: str) -> str:
    """跨平台目录归一化: Windows 盘符与 UNC 忽略大小写; POSIX 严格区分大小写。"""
    s = str(path or "").strip()
    if not s:
        return ""
    s = s.replace("\\", "/")
    is_unc = s.startswith("//")
    while "//" in s:
        s = s.replace("//", "/")
    if is_unc:
        s = "//" + s.lstrip("/")
    if len(s) > 3 or not (len(s) == 3 and s[1] == ":" and s[2] == "/"):
        if s != "/":
            s = s.rstrip("/")
    if is_windows_path(s):
        return s.casefold()
    return s


def path_basename(path: str) -> str:
    s = str(path or "").strip().replace("\\", "/").rstrip("/")
    if not s:
        return ""
    if len(s) == 2 and s[1] == ":":
        return s
    return s.rsplit("/", 1)[-1] or s


def normalize_alias(alias: str) -> str:
    return " ".join(str(alias or "").strip().split()).casefold()


def normalize_text_key(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip()).casefold()


def is_ungrouped_cwd(cwd: str) -> bool:
    s = str(cwd or "").strip()
    if not s:
        return True
    return "/.zcode/workspace/" in s.replace("\\", "/").lower()


def json_dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def json_loads(raw: Any, default: Any):
    if raw is None or raw == "":
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def _check_schema_version(conn: sqlite3.Connection) -> int:
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "cv_schema_meta" not in tables:
        return 0
    row = conn.execute("SELECT value FROM cv_schema_meta WHERE key='continuity_schema_version'").fetchone()
    if not row:
        return 0
    try:
        ver = int(row[0])
    except (TypeError, ValueError):
        ver = 0
    if ver > CONTINUITY_SCHEMA_VERSION:
        raise SchemaVersionTooNewError(
            f"当前 Vault 连续工作数据结构版本为 v{ver}，高于本程序支持的 v{CONTINUITY_SCHEMA_VERSION}；"
            "已拒绝写入以防损坏数据，请升级 Context Vault。"
        )
    return ver


def has_continuity_tables(conn: sqlite3.Connection) -> bool:
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return _CORE_CONTINUITY_TABLES <= tables


def ensure_continuity_schema(conn: sqlite3.Connection) -> int:
    """幂等初始化或升级连续工作表；绝不改动 snapshots 与不可变历史快照。"""
    cur_ver = _check_schema_version(conn)
    if cur_ver == CONTINUITY_SCHEMA_VERSION and has_continuity_tables(conn):
        return cur_ver
    ts = utc_now_iso()
    conn.execute("BEGIN")
    try:
        for stmt in CONTINUITY_DDL.split(";"):
            s = stmt.strip()
            if s:
                conn.execute(s)
        conn.execute(
            "INSERT OR REPLACE INTO cv_schema_meta(key, value) VALUES(?, ?)",
            ("continuity_schema_version", str(CONTINUITY_SCHEMA_VERSION)),
        )
        conn.execute(
            "INSERT OR REPLACE INTO cv_schema_meta(key, value) VALUES(?, ?)",
            ("min_reader_version", str(MIN_READER_VERSION)),
        )
        conn.execute(
            "INSERT OR IGNORE INTO cv_schema_meta(key, value) VALUES(?, ?)",
            ("continuity_initialized_at", ts),
        )
        conn.execute(
            "INSERT OR REPLACE INTO cv_schema_meta(key, value) VALUES(?, ?)",
            ("continuity_updated_at", ts),
        )
        # 升级零惊喜: 记录自动追踪基线时间, 并将迁移前既有快照标记为 skipped_legacy,
        # 绝不在升级时自动全量回扫历史对话 (用户可随后显式选择回溯范围)。
        conn.execute(
            "INSERT OR IGNORE INTO continuity_settings(key, value, updated_at) VALUES(?, ?, ?)",
            ("autotrack_mode", "manual", ts),
        )
        conn.execute(
            "INSERT OR IGNORE INTO continuity_settings(key, value, updated_at) VALUES(?, ?, ?)",
            ("autotrack_baseline_at", ts, ts),
        )
        all_tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if cur_ver < 2 and "snapshots" in all_tables:
            snap_cols = {r[1] for r in conn.execute("PRAGMA table_info(snapshots)")}
            sref_expr = "COALESCE(session_ref, '')" if "session_ref" in snap_cols else "''"
            psnap_expr = "COALESCE(parent_snapshot, '')" if "parent_snapshot" in snap_cols else "''"
            conn.execute(
                f"INSERT OR IGNORE INTO autotrack_cursors("
                f"snapshot_id, session_ref, parent_snapshot, last_block_idx, seen_uids_json,"
                f" extractor_version, status, retry_count, last_error, processed_at)"
                f" SELECT id, {sref_expr}, {psnap_expr}, -1, '[]', 'legacy-skip', 'skipped_legacy', 0, '', ?"
                f" FROM snapshots",
                (ts,),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return CONTINUITY_SCHEMA_VERSION


def open_rw(vault: Path) -> sqlite3.Connection:
    """打开可写 vault.db 连接并幂等校验/升级连续工作 schema。"""
    vp = Path(vault)
    vp.mkdir(parents=True, exist_ok=True)
    conn = core_db(vp)
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        ensure_continuity_schema(conn)
    except Exception:
        conn.close()
        raise
    return conn


def open_ro(vault: Path) -> sqlite3.Connection | None:
    """严格只读打开 vault.db (不存在返回 None，不创建文件或目录)。"""
    db_path = Path(vault) / "vault.db"
    if not db_path.is_file():
        return None
    uri = db_path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        _check_schema_version(conn)
    except Exception:
        conn.close()
        raise
    return conn


def sanitize_git_remote(raw_url: str) -> str:
    """移除 Git 远端地址中的用户名/密码/token 敏感信息，绝不进入界面或交接包。"""
    s = str(raw_url or "").strip()
    if not s:
        return ""
    # SCP 风格 git@github.com:org/repo.git
    scp_m = re.match(r"^(?:[^@/\s:]+(?::[^@/\s]+)?@)?([^:/\s]+):(.+)$", s)
    if "://" not in s and scp_m and not is_windows_path(s):
        host, path = scp_m.group(1), scp_m.group(2)
        if path.endswith(".git"):
            path = path[:-4]
        return f"{host}/{path.lstrip('/')}"
    try:
        p = urlsplit(s)
    except ValueError:
        return ""
    if not p.scheme:
        return ""
    if p.scheme == "file":
        return ""
    host = p.hostname or ""
    if p.port:
        host = f"{host}:{p.port}"
    path = (p.path or "").rstrip("/")
    if path.endswith(".git"):
        path = path[:-4]
    clean = urlunsplit((p.scheme, host, path, "", ""))
    return clean


def inspect_local_git_identity(directory: str | Path) -> dict:
    """本地只读探测 Git Worktree 与远端标识 (禁联网、禁 hook/fsmonitor 脚本执行)。"""
    p = Path(str(directory or ""))
    if not p.is_dir():
        return {"is_git": False, "git_common_dir": "", "git_repo_key": "", "git_remote_sanitized": "", "toplevel": ""}
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    base_cmd = [
        "git",
        "-c", "core.fsmonitor=false",
        "-c", "core.hooksPath=",
        "-c", "protocol.allow=never",
        "-C", str(p),
    ]
    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        res = subprocess.run(
            [*base_cmd, "rev-parse", "--show-toplevel", "--git-common-dir"],
            env=env,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            creationflags=no_win,
        )
    except (OSError, subprocess.SubprocessError):
        return {"is_git": False, "git_common_dir": "", "git_repo_key": "", "git_remote_sanitized": "", "toplevel": ""}
    if res.returncode != 0:
        return {"is_git": False, "git_common_dir": "", "git_repo_key": "", "git_remote_sanitized": "", "toplevel": ""}
    lines = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
    if len(lines) < 2:
        return {"is_git": False, "git_common_dir": "", "git_repo_key": "", "git_remote_sanitized": "", "toplevel": ""}
    toplevel, common_raw = lines[0], lines[1]
    common_p = Path(common_raw)
    if not common_p.is_absolute():
        common_p = (p / common_p)
    try:
        common_abs = str(common_p.resolve())
    except OSError:
        common_abs = str(common_p)
    norm_common = normalize_path(common_abs)
    repo_key = "gitdir:" + hashlib.sha256(norm_common.encode("utf-8")).hexdigest()[:16] if norm_common else ""

    remote_sanitized = ""
    try:
        r2 = subprocess.run(
            [*base_cmd, "config", "--get", "remote.origin.url"],
            env=env,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2,
            creationflags=no_win,
        )
        if r2.returncode == 0:
            remote_sanitized = sanitize_git_remote(r2.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        remote_sanitized = ""

    return {
        "is_git": True,
        "toplevel": toplevel,
        "git_common_dir": norm_common,
        "git_repo_key": repo_key,
        "git_remote_sanitized": remote_sanitized,
    }


def continuity_counts(conn: sqlite3.Connection) -> dict:
    """读取连续工作持久化表记录数，供备份校验与状态诊断使用。"""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    out: dict[str, Any] = {"schema_version": 0, "projects": 0, "workstreams": 0, "tasks": 0, "progress_items": 0}
    if "cv_schema_meta" in tables:
        row = conn.execute("SELECT value FROM cv_schema_meta WHERE key='continuity_schema_version'").fetchone()
        if row:
            try:
                out["schema_version"] = int(row[0])
            except (TypeError, ValueError):
                out["schema_version"] = 0
    for key, tbl in (
        ("projects", "projects"),
        ("workstreams", "project_workstreams"),
        ("tasks", "tasks"),
        ("progress_items", "progress_items"),
        ("work_events", "work_events"),
        ("autotrack_cursors", "autotrack_cursors"),
        ("autotrack_corrections", "autotrack_corrections"),
        ("autotrack_undo_log", "autotrack_undo_log"),
    ):
        if tbl in tables:
            out[key] = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
    return out


def validate_iso_or_empty(ts: str) -> str:
    s = str(ts or "").strip()
    if not s:
        return ""
    try:
        dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return s
    except ValueError:
        return ""
