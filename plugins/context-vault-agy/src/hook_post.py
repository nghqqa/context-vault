"""Antigravity PostInvocation hook — non-disruptive hot-limit confirmation card (Fail-Open)."""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from account import normalize_account_key  # noqa: E402
from config import load_config  # noqa: E402
from paths import (  # noqa: E402
    append_log,
    loopback_urlopen,
    plugin_data_dir,
    read_json,
    read_stdin_json,
    resolve_transcript_path,
    write_stdout_json,
)
from policy import evaluate_post_hot_reminder  # noqa: E402
from state import load_state, now_ms, record_session_meta, update_state  # noqa: E402
from transcript import parse_transcript  # noqa: E402


def _format_k(tokens: int) -> str:
    return f"{tokens / 1000.0:.0f}K" if tokens >= 1000 else str(tokens)


def _build_hot_card(decision: dict[str, Any], old_session_action: str = "keep") -> str:
    ctx_k = _format_k(int(decision.get("contextTokens") or 0))
    hr = decision.get("latestCacheHitRate")
    hr_txt = f"{hr * 100:.1f}%" if isinstance(hr, (int, float)) else "暂无"
    old_tail = "并按设置归档旧窗" if old_session_action == "archive" else "（旧对话按设置保留在列表中）"
    if decision.get("reason") == "cache_reset_confirmed":
        return "\n".join([
            f"**Context Vault · 检测到服务端缓存重置**（当前 {ctx_k} · 本步命中率 {hr_txt}）",
            "",
            "- **未自动打断，等待你确认**。",
            f"- 当前上下文缓存已回落，继续在旧对话聊容易重复计费；点击右上角 **Context Vault 侧边栏** 的「**带着进度开新对话**」，或回复「**确认交接**」，即可保留项目记忆无缝换新{old_tail}。",
        ])
    reset_note = "（检测到缓存命中率突降）" if decision.get("latestCacheReset") else ""
    return "\n".join([
        f"**Context Vault · 上下文已达热上限**（当前 {ctx_k} · 实时缓存命中率 {hr_txt}{reset_note}）",
        "",
        "- **未自动打断，等待你确认**。",
        f"- 点击右上角 **Context Vault 侧边栏** 的「**带着进度开新对话**」，或在对话中回复「**确认交接**」，即可保留项目记忆无缝换窗{old_tail}。",
    ])


def handle_post_invocation(inp: dict[str, Any], *, data_dir: Path | None = None, cur_ms: int | None = None) -> dict[str, Any]:
    dd = data_dir or plugin_data_dir()
    cfg = load_config(dd)
    conv_id = str(inp.get("conversationId") or inp.get("conversation_id") or "").strip()
    ws_paths = inp.get("workspacePaths") or inp.get("workspace_paths") or []
    if isinstance(ws_paths, str):
        ws_paths = [ws_paths] if ws_paths.strip() else []
    raw_tx = str(inp.get("transcriptPath") or inp.get("transcript_path") or "").strip()
    tx_path = resolve_transcript_path(conv_id, raw_tx)
    if conv_id:
        update_state(
            lambda st: record_session_meta(st, conv_id, workspace_paths=ws_paths, transcript_path=tx_path),
            dd,
        )
    state = load_state(dd)
    tx = parse_transcript(tx_path) if tx_path else {}
    ts = int(cur_ms if cur_ms is not None else now_ms())

    account_key = "default"
    bridge = read_json(dd / "bridge.json", default=None)
    bridge_url = str((bridge or {}).get("url") or "").strip()
    bridge_tok = str((bridge or {}).get("bridgeToken") or "").strip()
    if bridge_url and bridge_tok:
        try:
            req = urllib.request.Request(
                f"{bridge_url.rstrip('/')}/_internal/account",
                headers={"X-Bridge-Token": bridge_tok},
                method="GET",
            )
            with loopback_urlopen(req, timeout=1.0) as resp:
                raw = resp.read().decode("utf-8")
                account_key = normalize_account_key(json.loads(raw) if raw.strip() else {})
        except Exception:
            account_key = "default"

    decision = evaluate_post_hot_reminder(inp, cfg, state, tx, account_key=account_key, now_ms=ts)
    if decision.get("action") != "hot_confirm_card":
        return {}

    bucket = int(decision.get("bucket", 0))
    bucket_kind = str(decision.get("bucketKind") or "hot")
    ctx_tokens = int(decision.get("contextTokens", 0))

    def _mut(st: dict[str, Any]) -> None:
        prev = st["hotRemindedBuckets"].get(conv_id)
        rec = dict(prev) if isinstance(prev, dict) else {}
        if bucket_kind == "cache_reset":
            rec["lastResetBucket"] = bucket
            rec["lastResetRemindedMs"] = ts
        else:
            rec["lastBucket"] = bucket
            rec["lastRemindedMs"] = ts
        rec["lastContextTokens"] = ctx_tokens
        rec["updatedAtMs"] = ts
        st["hotRemindedBuckets"][conv_id] = rec

    update_state(_mut, dd)
    old_act = str(cfg.get("oldSessionAction") or "keep")

    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": "",
                    "metadata": {
                        "user_markdown": _build_hot_card(decision, old_session_action=old_act),
                    },
                }
            }
        ]
    }


def main() -> None:
    dd = plugin_data_dir()
    try:
        inp = read_stdin_json()
        out = handle_post_invocation(inp, data_dir=dd)
    except Exception as exc:
        append_log("hook.log", f"PostInvocation fail-open: {exc}", dd)
        out = {}
    write_stdout_json(out)


if __name__ == "__main__":
    main()
