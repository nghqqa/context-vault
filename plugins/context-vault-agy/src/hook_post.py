"""Antigravity PostInvocation hook — non-disruptive hot-limit confirmation card (Fail-Open)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config import load_config  # noqa: E402
from paths import append_log, plugin_data_dir, resolve_transcript_path  # noqa: E402
from policy import evaluate_post_hot_reminder  # noqa: E402
from state import load_state, now_ms, record_session_meta, update_state  # noqa: E402
from transcript import parse_transcript  # noqa: E402


def _format_k(tokens: int) -> str:
    return f"{tokens / 1000.0:.0f}K" if tokens >= 1000 else str(tokens)


def _build_hot_card(decision: dict[str, Any]) -> str:
    ctx_k = _format_k(int(decision.get("contextTokens") or 0))
    hr = decision.get("latestCacheHitRate")
    hr_txt = f"{hr * 100:.1f}%" if isinstance(hr, (int, float)) else "暂无"
    reset_note = "（检测到缓存命中率突降）" if decision.get("latestCacheReset") else ""
    return "\n".join([
        f"**Context Vault · 上下文已达热上限**（当前 {ctx_k} · 实时缓存命中率 {hr_txt}{reset_note}）",
        "",
        "- **未自动打断，等待你确认**。",
        "- 点击右上角 **Context Vault 侧边栏** 的「**确认交接并开新窗**」，或在对话中回复「**确认交接**」，即可保留项目记忆无缝换窗并归档旧窗。",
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

    decision = evaluate_post_hot_reminder(inp, cfg, state, tx, now_ms=ts)
    if decision.get("action") != "hot_confirm_card":
        return {}

    bucket = int(decision.get("bucket", 0))
    ctx_tokens = int(decision.get("contextTokens", 0))

    def _mut(st: dict[str, Any]) -> None:
        st["hotRemindedBuckets"][conv_id] = {
            "lastBucket": bucket,
            "lastRemindedMs": ts,
            "lastContextTokens": ctx_tokens,
        }

    update_state(_mut, dd)

    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": "",
                    "metadata": {
                        "user_markdown": _build_hot_card(decision),
                    },
                }
            }
        ]
    }


def main() -> None:
    dd = plugin_data_dir()
    try:
        raw = sys.stdin.read()
        inp = json.loads(raw) if raw.strip() else {}
        if not isinstance(inp, dict):
            raise ValueError("stdin JSON is not an object")
        out = handle_post_invocation(inp, data_dir=dd)
    except Exception as exc:
        append_log("hook.log", f"PostInvocation fail-open: {exc}", dd)
        out = {}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
