"""Antigravity Stop hook — updates (account, model) cache clock and checks pending archives.

Strict protojson contract: Stop hook does NOT support `injectSteps`; always outputs `{}`.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from account import normalize_account_key, record_account_clock  # noqa: E402
from paths import append_log, plugin_data_dir, read_json, resolve_transcript_path  # noqa: E402
from state import now_ms, record_session_meta, update_state  # noqa: E402
from transcript import parse_transcript  # noqa: E402


def _call_bridge(url: str, token: str, method: str, path: str, body: dict[str, Any] | None = None, timeout: float = 5.0) -> dict[str, Any]:
    full = f"{url.rstrip('/')}{path}"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"X-Bridge-Token": token}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(full, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw.strip() else {}


def handle_stop(inp: dict[str, Any], *, data_dir: Path | None = None, timeout: float = 5.0) -> dict[str, Any]:
    dd = data_dir or plugin_data_dir()
    conv_id = str(inp.get("conversationId") or inp.get("conversation_id") or "").strip()
    ws_paths = inp.get("workspacePaths") or inp.get("workspace_paths") or []
    if isinstance(ws_paths, str):
        ws_paths = [ws_paths] if ws_paths.strip() else []
    raw_tx = str(inp.get("transcriptPath") or inp.get("transcript_path") or "").strip()
    tx_path = resolve_transcript_path(conv_id, raw_tx)
    tx = parse_transcript(tx_path) if tx_path else {}
    model = str(tx.get("lastModel") or inp.get("model") or "unknown")
    ts_ms = int(tx.get("lastAssistantTimestampMs") or now_ms())

    bridge = read_json(dd / "bridge.json", default=None)
    bridge_url = str((bridge or {}).get("url") or "").strip()
    bridge_tok = str((bridge or {}).get("bridgeToken") or "").strip()

    account_key = "default"
    if bridge_url and bridge_tok:
        try:
            acct_resp = _call_bridge(bridge_url, bridge_tok, "GET", "/_internal/account", timeout=2.0)
            account_key = normalize_account_key(acct_resp)
        except Exception:
            account_key = "default"

    def _mut(st: dict[str, Any]) -> None:
        if conv_id:
            record_session_meta(st, conv_id, workspace_paths=ws_paths, transcript_path=tx_path)
        record_account_clock(st, account_key, model, ts_ms)

    update_state(_mut, dd)

    if bridge_url and bridge_tok:
        try:
            _call_bridge(bridge_url, bridge_tok, "POST", "/_internal/archive", {}, timeout=timeout)
        except Exception as exc:
            append_log("hook.log", f"Stop archive trigger failed: {exc}", dd)

    # Stop hook strictly returns empty object
    return {}


def main() -> None:
    dd = plugin_data_dir()
    try:
        raw = sys.stdin.read()
        inp = json.loads(raw) if raw.strip() else {}
        if not isinstance(inp, dict):
            raise ValueError("stdin JSON is not an object")
        handle_stop(inp, data_dir=dd)
    except Exception as exc:
        append_log("hook.log", f"Stop fail-open: {exc}", dd)
    sys.stdout.write("{}\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
