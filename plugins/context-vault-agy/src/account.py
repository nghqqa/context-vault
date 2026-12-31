"""Account × Model isolated cache clock tracking."""
from __future__ import annotations

import hashlib
import time
from typing import Any


def normalize_account_key(account_info: dict[str, Any] | str | None) -> str:
    if isinstance(account_info, str):
        raw = account_info.strip().lower()
        return raw or "default"
    if not isinstance(account_info, dict):
        return "default"
    for key in ("accountKey", "account_key", "email", "account", "userEmail", "user_email", "id", "fingerprint"):
        val = str(account_info.get(key) or "").strip().lower()
        if val:
            if key in ("email", "account", "userEmail", "user_email") and "@" in val:
                return val
            return val
    # Fallback fingerprint from available non-empty identity fields
    auth = account_info.get("authStatus") or account_info.get("userStatus") or {}
    if isinstance(auth, dict):
        for key in ("email", "userId", "name"):
            val = str(auth.get(key) or "").strip().lower()
            if val:
                return val
    ls_addr = str(account_info.get("lsAddress") or "").strip()
    if ls_addr:
        return "ls_" + hashlib.sha256(ls_addr.encode("utf-8")).hexdigest()[:10]
    return "default"


def clock_key(account_key: str, model: str) -> str:
    ak = str(account_key or "default").strip().lower() or "default"
    mk = str(model or "unknown").strip().lower() or "unknown"
    return f"{ak}|{mk}"


def record_account_clock(
    state: dict[str, Any],
    account_key: str,
    model: str,
    ts_ms: int | None = None,
) -> str:
    clocks = state.setdefault("accountClocks", {})
    key = clock_key(account_key, model)
    cur_ts = int(ts_ms if ts_ms is not None else time.time() * 1000)
    prev = clocks.get(key)
    prev_ts = int(prev.get("lastSeenMs") or 0) if isinstance(prev, dict) else 0
    clocks[key] = {
        "account": str(account_key or "default").strip().lower() or "default",
        "model": str(model or "unknown").strip().lower() or "unknown",
        "lastSeenMs": max(prev_ts, cur_ts),
    }
    return key


def get_account_clock_ms(state: dict[str, Any], account_key: str, model: str) -> int | None:
    clocks = state.get("accountClocks") or {}
    entry = clocks.get(clock_key(account_key, model))
    if isinstance(entry, dict) and entry.get("lastSeenMs"):
        try:
            return int(entry["lastSeenMs"])
        except (TypeError, ValueError):
            return None
    return None


def effective_idle_minutes(
    state: dict[str, Any],
    account_key: str,
    model: str,
    transcript_last_ms: int | None,
    now_ms: int | None = None,
) -> float:
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    ref_ms = transcript_last_ms
    if ref_ms is None or ref_ms <= 0:
        ref_ms = get_account_clock_ms(state, account_key, model)
    if ref_ms is None or ref_ms <= 0:
        return 0.0
    delta_ms = max(0, now - int(ref_ms))
    return round(delta_ms / 60000.0, 2)
