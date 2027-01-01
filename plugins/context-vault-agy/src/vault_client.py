"""Context Vault local HTTP client with serve.json discovery and token auth."""
from __future__ import annotations

import json
import os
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
