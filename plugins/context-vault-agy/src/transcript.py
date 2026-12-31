"""Antigravity transcript.jsonl parser (pure stdlib, zero external deps).

Handles both live Antigravity transcript schema (`input_tokens`, `cache_read_tokens`,
`cache_write_tokens`, `output_tokens`, `created_at`, `status`, `tool_calls`, `model`)
and common nested `usage` / `media` / `CHECKPOINT` variants.
"""
from __future__ import annotations

from collections import OrderedDict
import copy
import datetime as dt
import json
import math
import re
import threading
from pathlib import Path
from typing import Any

_FILE_ARG_KEYS = ("Path", "path", "TargetFile", "file_path", "file", "AbsolutePath")
_PATH_IN_TEXT_RE = re.compile(
    r"(?:[A-Za-z]:[/\\][^\s\"'<>|]+|/[^\s\"'<>|]+\.user_uploaded/[^\s\"'<>|]+)"
)
_TX_CACHE_LOCK = threading.Lock()
_TX_CACHE: "OrderedDict[tuple[str, int, int], dict[str, Any]]" = OrderedDict()
_TX_CACHE_MAX = 32


def parse_timestamp_ms(raw: Any) -> int | None:
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        try:
            val = float(raw)
            if not math.isfinite(val) or val <= 0:
                return None
            scaled = val if val >= 1e12 else val * 1000.0
            if not math.isfinite(scaled):
                return None
            return int(scaled)
        except (TypeError, ValueError, OverflowError):
            return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        num = float(s)
        if not math.isfinite(num):
            return None
        if num > 0:
            scaled = num if num >= 1e12 else num * 1000.0
            if not math.isfinite(scaled):
                return None
            return int(scaled)
    except (TypeError, ValueError, OverflowError):
        pass
    try:
        norm = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
        parsed = dt.datetime.fromisoformat(norm)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        ts = parsed.timestamp() * 1000.0
        if not math.isfinite(ts):
            return None
        return int(ts)
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def _to_int(val: Any) -> int:
    if isinstance(val, bool) or val is None:
        return 0
    try:
        if isinstance(val, int):
            return max(0, val)
        f = float(val)
        if not math.isfinite(f):
            return 0
        return max(0, int(f))
    except (TypeError, ValueError, OverflowError):
        return 0


def _first_present(*vals: Any) -> Any:
    for v in vals:
        if v is not None:
            return v
    return None


def _extract_tokens(obj: dict[str, Any]) -> tuple[int, int, int, int]:
    """Return (uncached_in, cache_read, cache_write, output)."""
    usage = obj.get("usage") or obj.get("token_usage") or obj.get("tokenUsage") or {}
    if not isinstance(usage, dict):
        usage = {}
    prompt_details = usage.get("prompt_tokens_details") or usage.get("promptTokensDetails") or {}
    if not isinstance(prompt_details, dict):
        prompt_details = {}

    c_read = _to_int(_first_present(
        obj.get("cache_read_tokens"),
        obj.get("cacheReadTokens"),
        usage.get("cache_read_tokens"),
        usage.get("cache_read_input_tokens"),
        usage.get("cacheReadTokens"),
        usage.get("cached_tokens"),
        prompt_details.get("cached_tokens"),
    ))
    c_write = _to_int(_first_present(
        obj.get("cache_write_tokens"),
        obj.get("cacheWriteTokens"),
        usage.get("cache_write_tokens"),
        usage.get("cache_creation_input_tokens"),
        usage.get("cacheWriteTokens"),
    ))
    t_out = _to_int(_first_present(
        obj.get("output_tokens"),
        obj.get("outputTokens"),
        usage.get("output_tokens"),
        usage.get("outputTokens"),
        usage.get("completion_tokens"),
    ))

    # Anthropic/Antigravity `input_tokens` excludes cache_read/cache_write,
    # whereas OpenAI/Gemini `prompt_tokens` already includes `cached_tokens`.
    in_raw = _first_present(
        obj.get("input_tokens"),
        obj.get("inputTokens"),
        usage.get("input_tokens"),
        usage.get("inputTokens"),
    )
    if in_raw is not None:
        t_in = _to_int(in_raw)
    else:
        prompt_raw = _first_present(
            obj.get("prompt_tokens"),
            obj.get("promptTokens"),
            usage.get("prompt_tokens"),
            usage.get("promptTokens"),
        )
        if prompt_raw is not None:
            t_in = max(0, _to_int(prompt_raw) - c_read - c_write)
        else:
            t_in = 0
    return t_in, c_read, c_write, t_out


def _extract_content_text(obj: dict[str, Any]) -> str:
    content = obj.get("content")
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                txt = item.get("text")
                if txt:
                    parts.append(str(txt))
            elif item is not None:
                parts.append(str(item))
        return "\n".join(parts).strip()
    if content is None:
        return ""
    return str(content).strip()


def _extract_user_media(obj: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str], bool]:
    media_items: list[dict[str, Any]] = []
    paths: list[str] = []
    seen: set[str] = set()
    unresolved = False

    def _add_path(raw: Any) -> bool:
        s = str(raw or "").strip()
        if not s or s.lower().startswith("data:"):
            return False
        if s.lower().startswith("file://"):
            from urllib.parse import unquote, urlparse
            parsed = urlparse(s)
            p = unquote(parsed.path or "")
            if parsed.netloc and parsed.netloc.lower() != "localhost":
                p = f"//{parsed.netloc}{p}"
            elif len(p) >= 3 and p[0] == "/" and p[1].isalpha() and p[2] == ":":
                p = p[1:]
            s = p
        if s and s not in seen:
            seen.add(s)
            paths.append(s)
        return bool(s)

    for field in ("media", "attachments", "files", "images"):
        raw_list = obj.get(field)
        if not isinstance(raw_list, list):
            continue
        for item in raw_list:
            if isinstance(item, str):
                media_items.append({"path": item})
                if not _add_path(item):
                    unresolved = True
            elif isinstance(item, dict):
                media_items.append(item)
                cand = (
                    item.get("path")
                    or item.get("file_path")
                    or item.get("filePath")
                    or item.get("uri")
                    or item.get("local_path")
                    or item.get("localPath")
                )
                if not _add_path(cand):
                    unresolved = True

    content = obj.get("content")
    if isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                continue
            itype = str(item.get("type") or "").lower()
            if itype in ("image", "file", "media", "attachment", "image_url"):
                media_items.append(item)
                cand = (
                    item.get("path")
                    or item.get("file_path")
                    or item.get("filePath")
                    or item.get("uri")
                    or item.get("local_path")
                    or item.get("localPath")
                )
                if not _add_path(cand):
                    unresolved = True

    # Also detect `.user_uploaded/` paths embedded directly in user text
    txt = _extract_content_text(obj)
    for m in _PATH_IN_TEXT_RE.finditer(txt):
        cand = m.group(0).rstrip(".,);]")
        if ".user_uploaded" in cand:
            _add_path(cand)

    return media_items, paths, unresolved


def _extract_tool_call_files(obj: dict[str, Any]) -> list[str]:
    tcs = obj.get("tool_calls") or obj.get("toolCalls") or []
    if not isinstance(tcs, list):
        return []
    out: list[str] = []
    for tc in tcs:
        if not isinstance(tc, dict):
            continue
        args = tc.get("arguments") or tc.get("args") or tc.get("input") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {}
        if isinstance(args, dict):
            for k in _FILE_ARG_KEYS:
                val = args.get(k)
                if isinstance(val, str) and val.strip() and len(val) <= 400 and "\n" not in val:
                    out.append(val.strip())
    return out


def empty_transcript_summary() -> dict[str, Any]:
    return {
        "exists": False,
        "stepCount": 0,
        "plannerStepCount": 0,
        "contextTokens": 0,
        "totalInputTokens": 0,
        "totalCacheReadTokens": 0,
        "totalOutputTokens": 0,
        "cacheHitRate": None,
        "latestCacheHitRate": None,
        "latestCacheReset": False,
        "latestPlannerHasToolCalls": False,
        "hasRunningSteps": False,
        "checkpoints": [],
        "hasFreshCheckpoint": False,
        "lastModel": "",
        "lastAssistantTimestampMs": None,
        "lastUserInput": "",
        "lastUserReplied": False,
        "latestUserInput": {
            "text": "",
            "media": [],
            "attachedPaths": [],
            "hasUnresolvedAttachment": False,
        },
        "recentFiles": [],
        "recentTurns": [],
    }


def parse_transcript(transcript_path: str | Path | None) -> dict[str, Any]:
    summary = empty_transcript_summary()
    if not transcript_path:
        return summary
    p = Path(transcript_path)
    if not p.is_file():
        return summary
    summary["exists"] = True

    planner_steps_by_idx: "OrderedDict[int, dict[str, Any]]" = OrderedDict()
    checkpoints: list[dict[str, Any]] = []
    recent_files: list[str] = []
    seen_files: set[str] = set()
    recent_turns: list[dict[str, Any]] = []
    step_latest_status: dict[int, tuple[str, str]] = {}
    last_user_idx = -1
    last_planner_idx = -1
    last_checkpoint_idx = -1
    latest_user: dict[str, Any] = {
        "text": "",
        "media": [],
        "attachedPaths": [],
        "hasUnresolvedAttachment": False,
    }
    step_count = 0
    last_model = ""
    last_assistant_ms: int | None = None

    try:
        with p.open("r", encoding="utf-8", errors="replace") as fh:
            for line_no, raw_line in enumerate(fh):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                step_count += 1
                idx = obj.get("step_index")
                eff_idx = int(idx) if isinstance(idx, int) and not isinstance(idx, bool) else line_no
                stype = str(obj.get("type") or "").upper()
                status = str(obj.get("status") or "").upper()
                ts_ms = parse_timestamp_ms(
                    obj.get("created_at") or obj.get("createdAt") or obj.get("timestamp")
                )
                step_latest_status[eff_idx] = (stype, status)

                if stype in ("CHECKPOINT", "COMPACTED", "COMPACTION"):
                    last_checkpoint_idx = eff_idx
                    checkpoints.append({"stepIndex": eff_idx, "tsMs": ts_ms})
                    continue

                if stype == "USER_INPUT":
                    last_user_idx = eff_idx
                    txt = _extract_content_text(obj)
                    media, attached, unresolved = _extract_user_media(obj)
                    latest_user = {
                        "text": txt,
                        "media": media,
                        "attachedPaths": attached,
                        "hasUnresolvedAttachment": unresolved,
                    }
                    if txt:
                        turn = {
                            "role": "user",
                            "text": txt[:600],
                            "ts": str(obj.get("created_at") or obj.get("timestamp") or ""),
                            "_idx": eff_idx,
                        }
                        if recent_turns and recent_turns[-1]["role"] == "user" and recent_turns[-1].get("_idx") == eff_idx:
                            recent_turns[-1] = turn
                        else:
                            recent_turns.append(turn)
                    continue

                if stype == "PLANNER_RESPONSE":
                    last_planner_idx = eff_idx
                    t_in, c_read, c_write, t_out = _extract_tokens(obj)
                    step_in = t_in + c_read + c_write
                    model = str(obj.get("model") or "").strip()
                    if model:
                        last_model = model
                    if ts_ms is not None:
                        last_assistant_ms = ts_ms
                    tcs = obj.get("tool_calls") or obj.get("toolCalls") or []
                    has_tcs = isinstance(tcs, list) and len(tcs) > 0
                    for fp in _extract_tool_call_files(obj):
                        if fp not in seen_files:
                            seen_files.add(fp)
                            recent_files.append(fp)
                    txt = _extract_content_text(obj)
                    if txt:
                        turn = {
                            "role": "assistant",
                            "text": txt[:600],
                            "ts": str(obj.get("created_at") or obj.get("timestamp") or ""),
                            "_idx": eff_idx,
                        }
                        if recent_turns and recent_turns[-1]["role"] == "assistant" and recent_turns[-1].get("_idx") == eff_idx:
                            recent_turns[-1] = turn
                        else:
                            recent_turns.append(turn)
                    step_hit = (c_read / step_in) if step_in > 0 else None
                    step_rec = {
                        "stepIndex": eff_idx,
                        "stepIn": step_in,
                        "cacheRead": c_read,
                        "outputTokens": t_out,
                        "hitRate": step_hit,
                        "hasToolCalls": has_tcs,
                    }
                    prev_rec = planner_steps_by_idx.get(eff_idx)
                    if prev_rec is not None and step_in == 0 and t_out == 0 and (prev_rec["stepIn"] > 0 or prev_rec["outputTokens"] > 0):
                        step_rec["stepIn"] = prev_rec["stepIn"]
                        step_rec["cacheRead"] = prev_rec["cacheRead"]
                        step_rec["outputTokens"] = prev_rec["outputTokens"]
                        step_rec["hitRate"] = prev_rec["hitRate"]
                    planner_steps_by_idx[eff_idx] = step_rec
                    planner_steps_by_idx.move_to_end(eff_idx)
    except OSError:
        return summary

    planner_steps = list(planner_steps_by_idx.values())
    total_in = sum(s["stepIn"] for s in planner_steps)
    total_cr = sum(s["cacheRead"] for s in planner_steps)
    total_out = sum(s["outputTokens"] for s in planner_steps)

    # Determine latest contextTokens (prefer most recent planner step with token data)
    context_tokens = 0
    latest_hit: float | None = None
    steps_with_tokens = [s for s in planner_steps if s["stepIn"] > 0]
    if steps_with_tokens:
        context_tokens = steps_with_tokens[-1]["stepIn"]
        latest_hit = round(steps_with_tokens[-1]["hitRate"], 4) if steps_with_tokens[-1]["hitRate"] is not None else None

    latest_cache_reset = False
    if len(steps_with_tokens) >= 2:
        prev_s = steps_with_tokens[-2]
        cur_s = steps_with_tokens[-1]
        prev_hr = prev_s["hitRate"] or 0.0
        cur_hr = cur_s["hitRate"] or 0.0
        if prev_s["stepIn"] >= 20000 and prev_hr >= 0.50:
            if cur_hr < 0.25:
                latest_cache_reset = True
            elif (prev_hr - cur_hr) >= 0.45 and prev_s["cacheRead"] > 0 and cur_s["cacheRead"] <= prev_s["cacheRead"] * 0.30:
                latest_cache_reset = True

    # Only treat active tail non-GENERIC steps (at/after latest planner step) as truly running.
    # Antigravity transcripts frequently retain historical `type="GENERIC", status="RUNNING"` rows.
    has_running = any(
        (st_type != "GENERIC" and st_status == "RUNNING")
        for s_idx, (st_type, st_status) in step_latest_status.items()
        if (last_planner_idx < 0 or s_idx >= last_planner_idx)
    )

    has_fresh_checkpoint = False
    if last_checkpoint_idx >= 0:
        if last_planner_idx < last_checkpoint_idx:
            has_fresh_checkpoint = True
        else:
            steps_after_cp = [s for s in planner_steps if s["stepIndex"] > last_checkpoint_idx]
            if len(steps_after_cp) == 0:
                has_fresh_checkpoint = True

    summary.update({
        "stepCount": step_count,
        "plannerStepCount": len(planner_steps),
        "contextTokens": context_tokens,
        "totalInputTokens": total_in,
        "totalCacheReadTokens": total_cr,
        "totalOutputTokens": total_out,
        "cacheHitRate": round(total_cr / total_in, 4) if total_in > 0 else None,
        "latestCacheHitRate": latest_hit,
        "latestCacheReset": latest_cache_reset,
        "latestPlannerHasToolCalls": bool(planner_steps[-1]["hasToolCalls"]) if planner_steps else False,
        "hasRunningSteps": has_running,
        "checkpoints": checkpoints,
        "hasFreshCheckpoint": has_fresh_checkpoint,
        "lastModel": last_model,
        "lastAssistantTimestampMs": last_assistant_ms,
        "lastUserInput": latest_user["text"],
        "lastUserReplied": bool(last_user_idx >= 0 and last_planner_idx > last_user_idx),
        "latestUserInput": latest_user,
        "recentFiles": recent_files[-20:],
        "recentTurns": [{"role": t["role"], "text": t["text"], "ts": t["ts"]} for t in recent_turns[-8:]],
    })
    return summary


def parse_transcript_cached(transcript_path: str | Path | None) -> dict[str, Any]:
    """Cached wrapper keyed by (resolved path, mtime_ns, size) for repeated polling."""
    if not transcript_path:
        return empty_transcript_summary()
    p = Path(transcript_path)
    try:
        st = p.stat()
    except OSError:
        return empty_transcript_summary()
    key = (str(p.resolve()), int(st.st_mtime_ns), int(st.st_size))
    with _TX_CACHE_LOCK:
        hit = _TX_CACHE.get(key)
        if hit is not None:
            _TX_CACHE.move_to_end(key)
            return copy.deepcopy(hit)
    parsed = parse_transcript(p)
    with _TX_CACHE_LOCK:
        _TX_CACHE[key] = copy.deepcopy(parsed)
        _TX_CACHE.move_to_end(key)
        while len(_TX_CACHE) > _TX_CACHE_MAX:
            _TX_CACHE.popitem(last=False)
    return parsed
