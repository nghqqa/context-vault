"""Context Vault local HTTP client with serve.json discovery and token auth."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from paths import loopback_urlopen, read_json, sanitize_utf8

_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def _validate_loopback_url(raw: Any) -> str | None:
    s = str(raw or "").strip().rstrip("/")
    if not s:
        return None
    try:
        parsed = urllib.parse.urlsplit(s)
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https"):
        return None
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return None
    if parsed.query or parsed.fragment:
        return None
    hn = (parsed.hostname or "").strip().lower()
    if hn not in _LOOPBACK_HOSTS:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    if port is not None and not (1 <= port <= 65535):
        return None
    return s


def _candidate_serve_files() -> list[Path]:
    cands: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        key = str(p).casefold()
        if key not in seen:
            seen.add(key)
            cands.append(p)

    vdir = os.environ.get("CV_VAULT_DIR") or ""
    if vdir.strip():
        _add(Path(vdir.strip()).expanduser() / "serve.json")
    # Follow canonical vault pointer written by ContextVault tray/CLI (`~/.context-vault/config.json`)
    ptr_cfg = read_json(Path.home() / ".context-vault" / "config.json", default=None)
    if isinstance(ptr_cfg, dict):
        ptr_vault = str(ptr_cfg.get("vault") or "").strip()
        if ptr_vault:
            _add(Path(ptr_vault).expanduser() / "serve.json")
    _add(Path.home() / ".context-vault" / "serve.json")
    _add(Path.home() / ".context-vault" / "vault" / "serve.json")
    return cands


def _probe_vault_healthz(base_url: str, timeout: float = 0.8) -> bool:
    try:
        req = urllib.request.Request(f"{base_url.rstrip('/')}/healthz", method="GET")
        with loopback_urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def discover_vault_url() -> str | None:
    explicit = str(os.environ.get("CV_VAULT_SVC") or "").strip()
    if explicit:
        return _validate_loopback_url(explicit)
    urls: list[str] = []
    seen: set[str] = set()
    for sf in _candidate_serve_files():
        data = read_json(sf, default=None)
        if not isinstance(data, dict):
            continue
        raw_url = str(data.get("url") or "").strip()
        url = _validate_loopback_url(raw_url) if raw_url else None
        raw_port = data.get("port")
        if not url and raw_port is not None and not isinstance(raw_port, bool):
            try:
                port = int(raw_port)
            except (ValueError, TypeError):
                port = 0
            if 1 <= port <= 65535:
                url = f"http://127.0.0.1:{port}"
        if url and url not in seen:
            seen.add(url)
            urls.append(url)
    if not urls:
        return None
    if len(urls) == 1:
        return urls[0]
    for cand in urls:
        if _probe_vault_healthz(cand):
            return cand
    return urls[0]


def _vault_token() -> str:
    return str(os.environ.get("CV_SERVE_TOKEN") or "").strip()


def discover_vault_dir() -> Path | None:
    """Locate local Context Vault directory containing `vault.db` (zero-daemon read-only fallback)."""
    for sf in _candidate_serve_files():
        cand = sf.parent
        if (cand / "vault.db").is_file():
            return cand
    return None


def _norm_fs_path(raw: str) -> str:
    s = str(raw or "").strip().replace("\\", "/").rstrip("/")
    return s.lower() if (os.name == "nt" or sys.platform == "darwin") else s


def read_local_vault_project_context(
    cwd: str,
    *,
    vault_dir: Path | None = None,
    max_memories: int = 8,
    max_tasks: int = 8,
) -> dict[str, Any] | None:
    """Read project memories & open tasks directly from local `vault.db` in read-only mode (no daemon needed)."""
    vdir = Path(vault_dir) if vault_dir is not None else discover_vault_dir()
    if vdir is None:
        return None
    db_path = vdir / "vault.db"
    if not db_path.is_file():
        return None
    cwd_norm = _norm_fs_path(cwd)
    if not cwd_norm:
        return None
    cwd_name = Path(cwd.replace("\\", "/")).name.strip()

    try:
        db_uri = db_path.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(db_uri, uri=True, timeout=1.5)
        conn.row_factory = sqlite3.Row
    except (sqlite3.Error, ValueError, OSError):
        return None

    try:
        proj_id = ""
        proj_name = ""
        best_len = -1
        # 1. Match active project_sources by exact or ancestor path
        try:
            rows = conn.execute(
                "SELECT ps.project_id, ps.path, ps.norm_path, p.display_name "
                "FROM project_sources ps JOIN projects p ON p.project_id = ps.project_id "
                "WHERE ps.active = 1 AND p.archived = 0"
            ).fetchall()
            for r in rows:
                for raw_cand in (r["path"], r["norm_path"]):
                    cand_p = _norm_fs_path(raw_cand or "")
                    if not cand_p:
                        continue
                    if cwd_norm == cand_p or cwd_norm.startswith(cand_p + "/") or (
                        cwd_norm.lower() == cand_p.lower() or cwd_norm.lower().startswith(cand_p.lower() + "/")
                    ):
                        if len(cand_p) > best_len:
                            best_len = len(cand_p)
                            proj_id = str(r["project_id"])
                            proj_name = str(r["display_name"] or "").strip()
        except sqlite3.Error:
            pass

        # 2. Fallback: match by display_name or alias if cwd basename matches an active project
        if not proj_id and cwd_name:
            try:
                r = conn.execute(
                    "SELECT project_id, display_name FROM projects "
                    "WHERE archived = 0 AND LOWER(display_name) = LOWER(?) LIMIT 1",
                    (cwd_name,),
                ).fetchone()
                if r:
                    proj_id = str(r["project_id"])
                    proj_name = str(r["display_name"] or "").strip()
            except sqlite3.Error:
                pass

        if not proj_id and not cwd_name:
            return None

        # 3. Query active memories & open tasks/blockers (plus accurate total counts)
        mem_names = {x.lower() for x in (proj_name, cwd_name) if x}
        memories: list[dict[str, Any]] = []
        memories_total = 0
        if mem_names:
            try:
                placeholders = ",".join("?" for _ in mem_names)
                mem_where = (
                    "(status IS NULL OR status = 'active') AND superseded_by IS NULL "
                    f"AND LOWER(COALESCE(project, '')) IN ({placeholders})"
                )
                cnt_row = conn.execute(
                    f"SELECT COUNT(*) FROM memory_items WHERE {mem_where}",
                    [*mem_names],
                ).fetchone()
                memories_total = int(cnt_row[0]) if cnt_row else 0
                mrows = conn.execute(
                    f"SELECT id, kind, content, pinned FROM memory_items "
                    f"WHERE {mem_where} "
                    f"ORDER BY pinned DESC, id DESC LIMIT ?",
                    [*mem_names, max(1, int(max_memories))],
                ).fetchall()
                for mr in mrows:
                    txt = str(mr["content"] or "").strip()
                    if txt:
                        memories.append({
                            "id": int(mr["id"]),
                            "kind": str(mr["kind"] or "note"),
                            "content": txt,
                            "pinned": bool(mr["pinned"]),
                        })
            except sqlite3.Error:
                pass

        open_tasks: list[dict[str, Any]] = []
        blockers: list[dict[str, Any]] = []
        open_tasks_total = 0
        blockers_total = 0
        if proj_id:
            try:
                tcols = {str(r[1]) for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
                arch_clause = "AND COALESCE(archived, 0) = 0 " if "archived" in tcols else ""
                cnt_rows = conn.execute(
                    f"SELECT status, COUNT(*) FROM tasks "
                    f"WHERE project_id = ? {arch_clause}AND status IN ('todo', 'in_progress', 'blocked') "
                    f"GROUP BY status",
                    (proj_id,),
                ).fetchall()
                for cr in cnt_rows:
                    st_name = str(cr[0] or "")
                    cnt = int(cr[1] or 0)
                    if st_name == "blocked":
                        blockers_total += cnt
                    else:
                        open_tasks_total += cnt
                trows = conn.execute(
                    f"SELECT task_id, title, status, priority, blocked_reason FROM tasks "
                    f"WHERE project_id = ? {arch_clause}AND status IN ('todo', 'in_progress', 'blocked') "
                    f"ORDER BY CASE status WHEN 'blocked' THEN 0 WHEN 'in_progress' THEN 1 ELSE 2 END, updated_at DESC LIMIT ?",
                    (proj_id, max(1, int(max_tasks))),
                ).fetchall()
                for tr in trows:
                    item = {
                        "task_id": str(tr["task_id"]),
                        "title": str(tr["title"] or "").strip(),
                        "status": str(tr["status"] or "todo"),
                        "priority": str(tr["priority"] or "normal"),
                        "blocked_reason": str(tr["blocked_reason"] or "").strip(),
                    }
                    if item["status"] == "blocked":
                        blockers.append(item)
                    else:
                        open_tasks.append(item)
            except sqlite3.Error:
                pass

        if not proj_id and not memories:
            return None
        return {
            "project_id": proj_id or f"local_{cwd_name.lower()}",
            "project_name": proj_name or cwd_name,
            "memories": memories,
            "open_tasks": open_tasks,
            "blockers": blockers,
            "memories_total": max(memories_total, len(memories)),
            "open_tasks_total": max(open_tasks_total, len(open_tasks)),
            "blockers_total": max(blockers_total, len(blockers)),
            "vault_dir": str(vdir),
        }
    finally:
        try:
            conn.close()
        except Exception:
            pass


class VaultClient:
    def __init__(self, base_url: str | None = None, token: str | None = None, *, timeout: float = 15.0):
        self._explicit_url = str(base_url).strip().rstrip("/") if base_url else None
        self._explicit_token = token
        self.timeout = float(timeout)

    def resolve_url(self) -> str | None:
        return self._explicit_url or discover_vault_url()

    def _headers(self, *, is_post: bool = False) -> dict[str, str]:
        hdrs = {"User-Agent": "context-vault-agy/0.1"}
        if is_post:
            hdrs["Content-Type"] = "application/json"
        tok = self._explicit_token if self._explicit_token is not None else _vault_token()
        if tok:
            hdrs["X-Vault-Token"] = tok
        return hdrs

    def _request_json(self, method: str, path: str, body: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        base = self.resolve_url()
        if not base:
            raise ConnectionError("Context Vault serve.json not found")
        safe_base = _validate_loopback_url(base)
        if not safe_base:
            raise ValueError(f"Refusing non-loopback Context Vault URL: {base}")
        url = f"{safe_base}{path}"
        data = json.dumps(sanitize_utf8(body), ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, headers=self._headers(is_post=(method == "POST")), method=method)
        with loopback_urlopen(req, timeout=timeout or self.timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}

    def check_health(self, *, timeout: float = 2.0) -> tuple[bool, str | None]:
        base = self.resolve_url()
        if not base:
            return False, None
        try:
            res = self._request_json("GET", "/healthz", timeout=timeout)
            return bool(res.get("status") == "ok"), base
        except Exception:
            return False, base

    def auto_handoff(self, payload: dict[str, Any], *, timeout: float = 15.0) -> dict[str, Any]:
        return self._request_json("POST", "/handoff/agy-auto", payload, timeout=timeout)

    def get_pane_state(
        self,
        cwd: str,
        conversation_id: str = "",
        *,
        agy_project_id: str = "",
        timeout: float = 5.0,
    ) -> dict[str, Any]:
        params = {"cwd": cwd or "", "conversation_id": conversation_id or ""}
        if agy_project_id:
            params["agy_project_id"] = agy_project_id
        q = urllib.parse.urlencode(params)
        return self._request_json("GET", f"/agy/pane-state?{q}", timeout=timeout)

    def create_project(self, name: str, path: str, *, description: str = "", timeout: float = 5.0) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "display_name": str(name or "").strip(),
            "paths": [str(path).strip()] if str(path or "").strip() else [],
        }
        if description:
            payload["description"] = str(description).strip()
        return self._request_json("POST", "/projects/hub/create", payload, timeout=timeout)
