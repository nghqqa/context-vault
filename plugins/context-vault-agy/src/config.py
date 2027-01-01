"""Plugin configuration load, validation, and atomic persistence."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from paths import atomic_write_json, plugin_data_dir, read_json

DEFAULT_CONFIG: dict[str, Any] = {
    "configVersion": 2,
    "enabled": True,
    "coldAutoEnabled": True,
    "coldIdleMinutes": 60,
    "coldMinContextK": 120,
    "hotReminderEnabled": True,
    "hotMaxContextK": 260,
    "hotMode": "confirm_card",
    "hotReminderBucketK": 40,
    "hotReminderCooldownMinutes": 15,
    "oldSessionAction": "keep",
    "handoffBudgetTokens": 4000,
    "handoffLaunchMode": "hook_inject",
}

_ALLOWED_OLD_ACTIONS = ("archive", "keep")
_ALLOWED_HOT_MODES = ("confirm_card", "off")
_ALLOWED_LAUNCH_MODES = ("hook_inject", "legacy_direct")


def _clamp_int(val: Any, default: int, lo: int, hi: int) -> int:
    if isinstance(val, bool) or val is None:
        return default
    try:
        f = float(val)
        if not math.isfinite(f):
            return default
        n = int(f)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(lo, min(hi, n))


def _clamp_float(val: Any, default: float, lo: float, hi: float) -> float:
    if isinstance(val, bool) or val is None:
        return default
    try:
        n = float(val)
        if not math.isfinite(n):
            return default
    except (TypeError, ValueError, OverflowError):
        return default
    return max(lo, min(hi, n))


def validate_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULT_CONFIG)
    for bkey in ("enabled", "coldAutoEnabled", "hotReminderEnabled"):
        if bkey in src and isinstance(src[bkey], bool):
            out[bkey] = src[bkey]
    out["coldIdleMinutes"] = _clamp_float(src.get("coldIdleMinutes"), 60.0, 1.0, 1440.0)
    out["coldMinContextK"] = _clamp_int(src.get("coldMinContextK"), 120, 10, 2000)
    out["hotMaxContextK"] = _clamp_int(src.get("hotMaxContextK"), 260, 20, 4000)
    out["hotReminderBucketK"] = _clamp_int(src.get("hotReminderBucketK"), 40, 10, 500)
    out["hotReminderCooldownMinutes"] = _clamp_float(src.get("hotReminderCooldownMinutes"), 15.0, 1.0, 240.0)
    out["handoffBudgetTokens"] = _clamp_int(src.get("handoffBudgetTokens"), 4000, 500, 32000)

    hot_mode = str(src.get("hotMode") or out["hotMode"]).strip().lower()
    out["hotMode"] = hot_mode if hot_mode in _ALLOWED_HOT_MODES else "confirm_card"

    action = str(src.get("oldSessionAction") or out["oldSessionAction"]).strip().lower()
    # Safety gate: never allow "delete"
    out["oldSessionAction"] = action if action in _ALLOWED_OLD_ACTIONS else "keep"

    launch_mode = str(src.get("handoffLaunchMode") or out["handoffLaunchMode"]).strip().lower()
    out["handoffLaunchMode"] = launch_mode if launch_mode in _ALLOWED_LAUNCH_MODES else "hook_inject"
    return out


def config_path(data_dir: Path | None = None) -> Path:
    return (data_dir or plugin_data_dir()) / "config.json"


def load_config(data_dir: Path | None = None) -> dict[str, Any]:
    cp = config_path(data_dir)
    raw = read_json(cp, default={})
    if isinstance(raw, dict) and raw and not raw.get("configVersion"):
        # 一次性平滑迁移早期版本遗留默认值 (45m / 100K / 200K -> 60m / 120K / 260K)，绝不覆盖用户自定义值
        migrated = dict(raw)
        changed = False
        if (
            _clamp_float(raw.get("coldIdleMinutes"), -1.0, 0.0, 1440.0) == 45.0
            and _clamp_int(raw.get("coldMinContextK"), -1, 0, 2000) == 100
        ):
            migrated["coldIdleMinutes"] = 60.0
            migrated["coldMinContextK"] = 120
            if _clamp_int(raw.get("hotMaxContextK"), -1, 0, 4000) == 200:
                migrated["hotMaxContextK"] = 260
            changed = True
        migrated["configVersion"] = 2
        out = validate_config(migrated)
        out["configVersion"] = 2
        if changed and cp.is_file():
            try:
                atomic_write_json(cp, out)
            except OSError:
                pass
        return out
    out = validate_config(raw if isinstance(raw, dict) else {})
    out["configVersion"] = 2
    return out


def save_config(updates: dict[str, Any], data_dir: Path | None = None) -> dict[str, Any]:
    if not isinstance(updates, dict):
        raise ValueError("config updates must be an object")
    if "oldSessionAction" in updates:
        act = str(updates["oldSessionAction"] or "").strip().lower()
        if act not in _ALLOWED_OLD_ACTIONS:
            raise ValueError("oldSessionAction only supports 'archive' or 'keep' (delete is forbidden)")
    if "handoffLaunchMode" in updates:
        lm = str(updates["handoffLaunchMode"] or "").strip().lower()
        if lm not in _ALLOWED_LAUNCH_MODES:
            raise ValueError("handoffLaunchMode only supports 'hook_inject' or 'legacy_direct'")
    merged = load_config(data_dir)
    merged.update(updates)
    validated = validate_config(merged)
    atomic_write_json(config_path(data_dir), validated)
    return validated
