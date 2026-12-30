"""Persistent plugin runtime state with atomic updates."""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Callable

from paths import atomic_write_json, file_lock, plugin_data_dir, read_json

_STATE_LOCK = threading.Lock()
_MAX_CLEANED_UP = 500
_MAX_RECORDS = 400


def empty_state() -> dict[str, Any]:
    return {
        "handoffTargets": {},
        "handedOff": {},
        "pendingArchive": {},
        "hotRemindedBuckets": {},
        "accountClocks": {},
        "sessionMeta": {},
        "cleanedUp": [],
    }


def _normalize_state(raw: Any) -> dict[str, Any]:
    st = empty_state()
    if not isinstance(raw, dict):
        return st
    for key in ("handoffTargets", "handedOff", "pendingArchive", "hotRemindedBuckets", "accountClocks", "sessionMeta"):
        if isinstance(raw.get(key), dict):
            st[key] = dict(raw[key])
    if isinstance(raw.get("cleanedUp"), list):
        st["cleanedUp"] = [str(x) for x in raw["cleanedUp"] if x][-_MAX_CLEANED_UP:]
    return st


def state_path(data_dir: Path | None = None) -> Path:
    return (data_dir or plugin_data_dir()) / "state.json"


def load_state(data_dir: Path | None = None) -> dict[str, Any]:
    return _normalize_state(read_json(state_path(data_dir), default={}))


def _trim_dict_by_ts(d: dict[str, Any], limit: int = _MAX_RECORDS) -> dict[str, Any]:
    if len(d) <= limit:
        return d
    items = sorted(
        d.items(),
        key=lambda kv: (
            kv[1].get("updatedAtMs")
            or kv[1].get("createdAtMs")
            or kv[1].get("lastSeenMs")
            or kv[1].get("lastRemindedMs")
            or 0
        )
        if isinstance(kv[1], dict) else 0,
    )
    return dict(items[-limit:])


def save_state(state: dict[str, Any], data_dir: Path | None = None) -> dict[str, Any]:
    norm = _normalize_state(state)
    for key in ("handoffTargets", "handedOff", "pendingArchive", "hotRemindedBuckets", "accountClocks", "sessionMeta"):
        norm[key] = _trim_dict_by_ts(norm[key])
    norm["cleanedUp"] = norm["cleanedUp"][-_MAX_CLEANED_UP:]
    atomic_write_json(state_path(data_dir), norm)
    return norm


def record_session_meta(
    state: dict[str, Any],
    conv_id: str,
    *,
    workspace_paths: list[str] | str | None = None,
    transcript_path: str | None = None,
    ts_ms: int | None = None,
) -> None:
    cid = str(conv_id or "").strip()
    if not cid:
        return
    meta_map = state.setdefault("sessionMeta", {})
    prev = meta_map.get(cid) if isinstance(meta_map.get(cid), dict) else {}
    ws_list: list[str] = []
    if isinstance(workspace_paths, str) and workspace_paths.strip():
        ws_list = [workspace_paths.strip()]
    elif isinstance(workspace_paths, list):
        ws_list = [str(x).strip() for x in workspace_paths if str(x).strip()]
    eff_ws = ws_list if ws_list else list(prev.get("workspacePaths") or [])
    tp = str(transcript_path or "").strip() or str(prev.get("transcriptPath") or "")
    meta_map[cid] = {
        "workspacePaths": eff_ws,
        "transcriptPath": tp,
        "updatedAtMs": int(ts_ms if ts_ms is not None else now_ms()),
    }


def latest_active_session(state: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """Return the most recently updated session from sessionMeta, preferring non-handed-off conversations."""
    meta_map = state.get("sessionMeta")
    if not isinstance(meta_map, dict) or not meta_map:
        return None
    handed_off = state.get("handedOff") if isinstance(state.get("handedOff"), dict) else {}
    entries: list[tuple[int, str, dict[str, Any]]] = []
    for cid, meta in meta_map.items():
        if not cid or not isinstance(meta, dict):
            continue
        try:
            ts = int(meta.get("updatedAtMs") or 0)
        except (TypeError, ValueError):
            ts = 0
        entries.append((ts, str(cid), meta))
    if not entries:
        return None
    entries.sort(key=lambda item: (item[0], item[1]), reverse=True)
    for _ts, cid, meta in entries:
        if cid not in handed_off:
            return cid, meta
    _ts, cid, meta = entries[0]
    return cid, meta


def update_state(mutator: Callable[[dict[str, Any]], Any], data_dir: Path | None = None) -> dict[str, Any]:
    sp = state_path(data_dir)
    lock_path = sp.with_suffix(".lock")
    with _STATE_LOCK:
        with file_lock(lock_path, timeout=5.0):
            st = load_state(data_dir)
            mutator(st)
            return save_state(st, data_dir)


def now_ms() -> int:
    return int(time.time() * 1000)
