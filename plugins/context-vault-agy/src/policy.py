"""Pure decision policy for PreInvocation and PostInvocation hooks.

Design reference:
  Anti-misfire guardrail pattern inspired by MIT-licensed `xiaobang1010/agy-auto-context`.
"""
from __future__ import annotations

import time
from typing import Any

from account import effective_idle_minutes


def _get_conv_id(inp: dict[str, Any]) -> str:
    return str(inp.get("conversationId") or inp.get("conversation_id") or "").strip()


def _get_root_conv_id(inp: dict[str, Any]) -> str:
    return str(inp.get("rootConversationId") or inp.get("root_conversation_id") or "").strip()


def _get_invocation_num(inp: dict[str, Any]) -> int:
    raw = inp.get("invocationNum")
    if raw is None:
        raw = inp.get("invocation_num", 0)
    if isinstance(raw, bool):
        return 0
    try:
        return int(raw or 0)
    except (TypeError, ValueError):
        return 0


def _get_user_input(inp: dict[str, Any], tx: dict[str, Any]) -> str:
    for key in ("lastUserInput", "userInput", "prompt"):
        val = inp.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return str(tx.get("lastUserInput") or "").strip()


def _base_guardrails(
    inp: dict[str, Any],
    cfg: dict[str, Any],
    state: dict[str, Any],
    tx: dict[str, Any],
    *,
    check_invocation_num: bool = True,
) -> str | None:
    if not cfg.get("enabled", True):
        return "disabled"
    conv_id = _get_conv_id(inp)
    if not conv_id:
        return "missing_conversation_id"
    root_id = _get_root_conv_id(inp)
    if root_id and root_id != conv_id:
        return "subagent"
    if check_invocation_num and _get_invocation_num(inp) > 0:
        return "mid_turn"
    user_input = _get_user_input(inp, tx)
    if user_input.startswith("/"):
        return "slash_command"
    planner_count = int(tx.get("plannerStepCount") or 0)
    targets = state.get("handoffTargets") or {}
    if conv_id in targets and planner_count == 0:
        return "handoff_target_first_turn"
    if planner_count == 0:
        return "no_planner_steps"
    if tx.get("hasFreshCheckpoint"):
        return "fresh_checkpoint"
    return None


def _evaluate_hot_bucket(
    conv_id: str,
    context_tokens: int,
    hot_max_tokens: int,
    cfg: dict[str, Any],
    state: dict[str, Any],
    *,
    now_ms: int | None = None,
    kind: str = "hot",
) -> tuple[bool, int]:
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    bucket_size = max(10000, int(cfg.get("hotReminderBucketK", 40)) * 1000)
    cooldown_ms = int(float(cfg.get("hotReminderCooldownMinutes", 15)) * 60000)
    bucket = max(0, (context_tokens - hot_max_tokens) // bucket_size)
    reminded = (state.get("hotRemindedBuckets") or {}).get(conv_id)
    if isinstance(reminded, dict):
        if kind == "cache_reset":
            last_bucket = int(reminded.get("lastResetBucket", -1))
            last_ms = int(reminded.get("lastResetRemindedMs", 0))
        else:
            last_bucket = int(reminded.get("lastBucket", -1))
            last_ms = int(reminded.get("lastRemindedMs", 0))
        if last_ms > 0 and bucket <= last_bucket and (now - last_ms) < cooldown_ms:
            return False, bucket
    return True, bucket


def evaluate_pre_invocation(
    inp: dict[str, Any],
    cfg: dict[str, Any],
    state: dict[str, Any],
    tx: dict[str, Any],
    *,
    account_key: str = "default",
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Decide whether PreInvocation should pass through or trigger cold auto-handoff.

    Hard guarantee: NEVER returns auto_handoff/terminate for hot-cache limit.
    """
    skip_reason = _base_guardrails(inp, cfg, state, tx, check_invocation_num=True)
    if skip_reason:
        return {"action": "skip", "reason": skip_reason, "contextTokens": int(tx.get("contextTokens") or 0), "idleMinutes": 0.0}

    conv_id = _get_conv_id(inp)
    handed_off = state.get("handedOff") or {}
    if conv_id in handed_off:
        return {"action": "skip", "reason": "already_handed_off", "contextTokens": int(tx.get("contextTokens") or 0), "idleMinutes": 0.0}

    latest_user = tx.get("latestUserInput") or {}
    inp_text = ""
    for k in ("lastUserInput", "userInput", "prompt"):
        v = inp.get(k)
        if isinstance(v, str) and v.strip():
            inp_text = v.strip()
            break
    tx_user_text = str(latest_user.get("text") or "").strip()
    is_fresh_unflushed_turn = bool(inp_text and tx_user_text and inp_text != tx_user_text)

    inp_media: list[Any] = []
    for mkey in ("media", "attachments", "files", "images"):
        raw_items = inp.get(mkey)
        if isinstance(raw_items, list):
            inp_media.extend(raw_items)
    if inp_media:
        has_missing = False
        has_resolved = False
        for item in inp_media:
            raw_path = ""
            if isinstance(item, str):
                raw_path = item.strip()
            elif isinstance(item, dict):
                raw_path = str(
                    item.get("path")
                    or item.get("file_path")
                    or item.get("filePath")
                    or item.get("uri")
                    or item.get("local_path")
                    or item.get("localPath")
                    or ""
                ).strip()
            if not raw_path or raw_path.lower().startswith("data:"):
                has_missing = True
            else:
                has_resolved = True
        if has_missing and not has_resolved:
            return {"action": "skip", "reason": "unresolved_attachment", "contextTokens": int(tx.get("contextTokens") or 0), "idleMinutes": 0.0}
    elif latest_user.get("hasUnresolvedAttachment") and not is_fresh_unflushed_turn:
        return {"action": "skip", "reason": "unresolved_attachment", "contextTokens": int(tx.get("contextTokens") or 0), "idleMinutes": 0.0}

    context_tokens = int(tx.get("contextTokens") or 0)
    cold_min_tokens = int(cfg.get("coldMinContextK", 120)) * 1000
    cold_idle_min = float(cfg.get("coldIdleMinutes", 60))
    hot_max_tokens = int(cfg.get("hotMaxContextK", 260)) * 1000
    model = str(tx.get("lastModel") or inp.get("model") or "unknown")
    idle_min = effective_idle_minutes(
        state,
        account_key,
        model,
        tx.get("lastAssistantTimestampMs"),
        now_ms=now_ms,
    )

    # Cold-cache auto handoff
    if cfg.get("coldAutoEnabled", True) and context_tokens >= cold_min_tokens and idle_min >= cold_idle_min:
        return {
            "action": "auto_handoff",
            "reason": "cold_cache",
            "triggerType": "cold",
            "contextTokens": context_tokens,
            "idleMinutes": idle_min,
            "coldMinContextK": int(cfg.get("coldMinContextK", 120)),
            "coldIdleMinutes": cold_idle_min,
        }

    # Hot-cache limit: NEVER terminate on PreInvocation; emit non-blocking confirm card once per bucket/cooldown
    if context_tokens >= hot_max_tokens:
        if cfg.get("hotReminderEnabled", True) and str(cfg.get("hotMode") or "confirm_card") == "confirm_card":
            should_remind, bucket = _evaluate_hot_bucket(
                conv_id, context_tokens, hot_max_tokens, cfg, state, now_ms=now_ms, kind="hot"
            )
            if should_remind:
                return {
                    "action": "hot_confirm_card",
                    "reason": "hot_limit_remind_nonblocking",
                    "bucketKind": "hot",
                    "bucket": bucket,
                    "contextTokens": context_tokens,
                    "idleMinutes": idle_min,
                    "latestCacheHitRate": tx.get("latestCacheHitRate"),
                    "cacheHitRate": tx.get("cacheHitRate"),
                    "latestCacheReset": bool(tx.get("latestCacheReset")),
                }
            return {
                "action": "pass",
                "reason": "hot_limit_cooldown",
                "bucketKind": "hot",
                "bucket": bucket,
                "contextTokens": context_tokens,
                "idleMinutes": idle_min,
            }
        return {
            "action": "pass",
            "reason": "hot_limit_reminder_disabled",
            "contextTokens": context_tokens,
            "idleMinutes": idle_min,
        }

    # Symmetric cache-reset confirm card on PreInvocation (covers text-only turns that skip PostInvocation)
    if bool(tx.get("latestCacheReset")) and context_tokens >= cold_min_tokens:
        if cfg.get("hotReminderEnabled", True) and str(cfg.get("hotMode") or "confirm_card") == "confirm_card":
            should_remind, bucket = _evaluate_hot_bucket(
                conv_id, context_tokens, cold_min_tokens, cfg, state, now_ms=now_ms, kind="cache_reset"
            )
            if should_remind:
                return {
                    "action": "hot_confirm_card",
                    "reason": "cache_reset_confirmed",
                    "bucketKind": "cache_reset",
                    "bucket": bucket,
                    "contextTokens": context_tokens,
                    "idleMinutes": idle_min,
                    "latestCacheHitRate": tx.get("latestCacheHitRate"),
                    "cacheHitRate": tx.get("cacheHitRate"),
                    "latestCacheReset": True,
                }

    return {
        "action": "pass",
        "reason": "healthy",
        "contextTokens": context_tokens,
        "idleMinutes": idle_min,
    }


def evaluate_post_hot_reminder(
    inp: dict[str, Any],
    cfg: dict[str, Any],
    state: dict[str, Any],
    tx: dict[str, Any],
    *,
    account_key: str = "default",
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Decide whether PostInvocation should inject a non-disruptive hot-limit confirm card."""
    if not cfg.get("enabled", True):
        return {"action": "skip", "reason": "disabled"}
    if not cfg.get("hotReminderEnabled", True) or str(cfg.get("hotMode") or "confirm_card") != "confirm_card":
        return {"action": "skip", "reason": "hot_reminder_disabled"}

    conv_id = _get_conv_id(inp)
    if not conv_id:
        return {"action": "skip", "reason": "missing_conversation_id"}
    root_id = _get_root_conv_id(inp)
    if root_id and root_id != conv_id:
        return {"action": "skip", "reason": "subagent"}
    if int(tx.get("plannerStepCount") or 0) == 0:
        return {"action": "skip", "reason": "no_planner_steps"}
    if tx.get("hasFreshCheckpoint"):
        return {"action": "skip", "reason": "fresh_checkpoint"}
    if tx.get("latestPlannerHasToolCalls"):
        return {"action": "skip", "reason": "planner_has_tool_calls"}
    if tx.get("hasRunningSteps"):
        return {"action": "skip", "reason": "has_running_steps"}
    if conv_id in (state.get("handedOff") or {}):
        return {"action": "skip", "reason": "already_handed_off"}

    context_tokens = int(tx.get("contextTokens") or 0)
    hot_max_tokens = int(cfg.get("hotMaxContextK", 260)) * 1000
    cold_min_tokens = int(cfg.get("coldMinContextK", 120)) * 1000
    cache_reset_triggered = bool(tx.get("latestCacheReset")) and context_tokens >= cold_min_tokens
    if context_tokens < hot_max_tokens and not cache_reset_triggered:
        return {"action": "skip", "reason": "below_hot_limit", "contextTokens": context_tokens}

    # Skip if already cold (next PreInvocation will handle cold auto-handoff)
    model = str(tx.get("lastModel") or inp.get("model") or "unknown")
    idle_min = effective_idle_minutes(
        state,
        account_key,
        model,
        tx.get("lastAssistantTimestampMs"),
        now_ms=now_ms,
    )
    if cfg.get("coldAutoEnabled", True) and idle_min >= float(cfg.get("coldIdleMinutes", 60)):
        return {"action": "skip", "reason": "already_cold", "contextTokens": context_tokens, "idleMinutes": idle_min}

    is_hot_limit = context_tokens >= hot_max_tokens
    bucket_kind = "hot" if is_hot_limit else "cache_reset"
    effective_base = hot_max_tokens if is_hot_limit else cold_min_tokens
    should_remind, bucket = _evaluate_hot_bucket(
        conv_id, context_tokens, effective_base, cfg, state, now_ms=now_ms, kind=bucket_kind
    )
    if not should_remind:
        return {
            "action": "skip",
            "reason": "cooldown_same_bucket",
            "bucketKind": bucket_kind,
            "bucket": bucket,
            "contextTokens": context_tokens,
        }

    return {
        "action": "hot_confirm_card",
        "reason": "hot_limit_reached" if is_hot_limit else "cache_reset_confirmed",
        "bucketKind": bucket_kind,
        "bucket": bucket,
        "contextTokens": context_tokens,
        "idleMinutes": idle_min,
        "latestCacheHitRate": tx.get("latestCacheHitRate"),
        "cacheHitRate": tx.get("cacheHitRate"),
        "latestCacheReset": bool(tx.get("latestCacheReset")),
    }
