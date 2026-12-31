"""Antigravity PreInvocation hook — cold-cache auto-handoff (Fail-Open).

Strictly emits valid protojson output (`injectSteps` and optional `terminationBehavior`).
Never terminates on hot-cache limit. Returns `{}` on any error or timeout.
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

from account import normalize_account_key  # noqa: E402
from config import load_config  # noqa: E402
from paths import (  # noqa: E402
    append_log,
    loopback_urlopen,
    plugin_data_dir,
    read_json,
    read_stdin_json,
    resolve_transcript_path,
    sanitize_utf8,
    write_stdout_json,
)
from policy import evaluate_pre_invocation  # noqa: E402
from state import load_state, now_ms, record_session_meta, update_state  # noqa: E402
from transcript import parse_transcript  # noqa: E402


def _call_bridge(url: str, token: str, method: str, path: str, body: dict[str, Any] | None = None, timeout: float = 35.0) -> dict[str, Any]:
    full = f"{url.rstrip('/')}{path}"
    data = json.dumps(sanitize_utf8(body), ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"X-Bridge-Token": token}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(full, data=data, headers=headers, method=method)
    with loopback_urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw.strip() else {}


def _format_k(tokens: int) -> str:
    return f"{tokens / 1000.0:.0f}K" if tokens >= 1000 else str(tokens)


def _build_handoff_card(res: dict[str, Any], idle_min: float, context_tokens: int) -> str:
    new_id = str(res.get("newConversationId") or "")
    new_title = str(res.get("newTitle") or "续接会话")
    mode = str(res.get("mode") or "")
    proj = res.get("projectName")
    proj_is_auto = bool(res.get("projectIsAuto"))
    stats = res.get("summaryStats") or {}
    mem_cnt = int(stats.get("memories") or 0)
    task_cnt = int(stats.get("open_tasks") or 0)
    blk_cnt = int(stats.get("blockers") or 0)
    ingested = bool(res.get("ingested"))
    action = str(res.get("oldSessionAction") or "keep")

    lines = [
        f"**Context Vault · 冷缓存自动交接**（闲置 {idle_min:.0f} 分钟 · 上下文 {_format_k(context_tokens)}）",
        "",
    ]
    if mode == "project_handoff" and proj:
        if proj_is_auto:
            if mem_cnt > 0:
                lines.append(f"- 按目录匹配：**{proj}**（未建档 · 注入 {mem_cnt} 条记忆 · {task_cnt} 个未完成任务 · {blk_cnt} 个阻塞项）")
            else:
                lines.append(f"- 按目录匹配：**{proj}**（未建档 · 未注入记忆 · {task_cnt} 个未完成任务 · {blk_cnt} 个阻塞项）")
        else:
            lines.append(f"- 已命中项目：**{proj}**（注入 {mem_cnt} 条记忆 · {task_cnt} 个未完成任务 · {blk_cnt} 个阻塞项）")
    elif mode == "offline_fallback":
        lines.append("- Context Vault 服务当前离线，已降级使用本地 `transcript.jsonl` 生成续接摘要。")
    else:
        lines.append("- 未匹配到已建项目，已生成当前会话的轻量续接摘要。")
    if res.get("reused"):
        lines.append("- 检测到重复/并发触发，已直接复用已有续接会话。")
    if ingested and action == "archive":
        lines.append("- 旧会话已入库 Vault，将在新会话完成首轮回复后自动归档。")
    elif ingested:
        lines.append("- 旧会话已入库 Vault，按当前设置保留在列表中（`keep`）。")
    else:
        lines.append("- 为防止内容丢失，旧会话将保持保留（`keep`）。")
    if new_id:
        lines.append(f"- [进入新会话：{new_title}](conversation://{new_id})")
    return "\n".join(lines)


def _extract_inp_attachments(inp: dict[str, Any]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for field in ("media", "attachments", "files", "images"):
        items = inp.get(field)
        if not isinstance(items, list):
            continue
        for item in items:
            raw = ""
            if isinstance(item, str):
                raw = item.strip()
            elif isinstance(item, dict):
                raw = str(
                    item.get("path")
                    or item.get("file_path")
                    or item.get("filePath")
                    or item.get("uri")
                    or item.get("local_path")
                    or item.get("localPath")
                    or ""
                ).strip()
            if not raw or raw.startswith("data:"):
                continue
            if raw.lower().startswith("file://"):
                from urllib.parse import unquote, urlparse
                parsed = urlparse(raw)
                p = unquote(parsed.path or "")
                if parsed.netloc and parsed.netloc.lower() != "localhost":
                    p = f"//{parsed.netloc}{p}"
                elif len(p) >= 3 and p[0] == "/" and p[1].isalpha() and p[2] == ":":
                    p = p[1:]
                raw = p
            if raw and raw not in seen:
                seen.add(raw)
                out.append(raw)
    return out


def _build_hot_card(decision: dict[str, Any], old_session_action: str = "keep") -> str:
    ctx_k = _format_k(int(decision.get("contextTokens") or 0))
    hr = decision.get("latestCacheHitRate")
    hr_txt = f"{hr * 100:.1f}%" if isinstance(hr, (int, float)) else "暂无"
    old_tail = "并按设置归档旧窗" if old_session_action == "archive" else "（旧对话按设置保留在列表中）"
    if decision.get("reason") == "cache_reset_confirmed":
        return "\n".join([
            f"**Context Vault · 检测到服务端缓存重置**（当前 {ctx_k} · 本步命中率 {hr_txt}）",
            "",
            "- **未自动打断，继续响应本轮请求，等待你确认**。",
            f"- 当前上下文缓存已回落，继续在旧对话聊容易重复计费；点击右上角 **Context Vault 侧边栏** 的「**带着进度开新对话**」，或回复「**确认交接**」，即可保留项目记忆无缝换新{old_tail}。",
        ])
    reset_note = "（检测到缓存命中率突降）" if decision.get("latestCacheReset") else ""
    return "\n".join([
        f"**Context Vault · 上下文已达热上限**（当前 {ctx_k} · 实时缓存命中率 {hr_txt}{reset_note}）",
        "",
        "- **未自动打断，继续响应本轮请求，等待你确认**。",
        f"- 点击右上角 **Context Vault 侧边栏** 的「**带着进度开新对话**」，或在对话中回复「**确认交接**」，即可保留项目记忆无缝换窗{old_tail}。",
    ])


def handle_pre_invocation(inp: dict[str, Any], *, data_dir: Path | None = None, timeout: float = 35.0) -> dict[str, Any]:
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

    bridge = read_json(dd / "bridge.json", default=None)
    bridge_url = str((bridge or {}).get("url") or "").strip()
    bridge_tok = str((bridge or {}).get("bridgeToken") or "").strip()

    # Best-effort delayed archive check when a new turn begins with plannerStepCount >= 1
    inv_raw = inp.get("invocationNum")
    if inv_raw is None:
        inv_raw = inp.get("invocation_num", 0)
    try:
        inv_num = int(inv_raw or 0) if not isinstance(inv_raw, bool) else 0
    except (TypeError, ValueError):
        inv_num = 0
    if bridge_url and bridge_tok and inv_num == 0 and int(tx.get("plannerStepCount") or 0) >= 1 and (state.get("pendingArchive") or {}):
        try:
            _call_bridge(bridge_url, bridge_tok, "POST", "/_internal/archive", {}, timeout=2.0)
            state = load_state(dd)
        except Exception:
            pass

    account_key = "default"
    if bridge_url and bridge_tok:
        try:
            acct_resp = _call_bridge(bridge_url, bridge_tok, "GET", "/_internal/account", timeout=2.0)
            account_key = normalize_account_key(acct_resp)
        except Exception:
            account_key = "default"

    decision = evaluate_pre_invocation(inp, cfg, state, tx, account_key=account_key)
    action = decision.get("action")
    if action == "hot_confirm_card":
        bucket = int(decision.get("bucket", 0))
        bucket_kind = str(decision.get("bucketKind") or "hot")
        ctx_tokens = int(decision.get("contextTokens", 0))
        ts = now_ms()
        if conv_id:
            def _mark_hot(st: dict[str, Any]) -> None:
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
            update_state(_mark_hot, dd)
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
    if action != "auto_handoff":
        return {}

    if not bridge_url or not bridge_tok:
        append_log("hook.log", "PreInvocation skipped: bridge.json missing", dd)
        return {}

    latest_user = tx.get("latestUserInput") or {}
    inp_text = ""
    for k in ("lastUserInput", "userInput", "prompt"):
        v = inp.get(k)
        if isinstance(v, str) and v.strip():
            inp_text = v.strip()
            break
    tx_user_text = str(latest_user.get("text") or "").strip()
    is_fresh_unflushed_turn = bool(inp_text and tx_user_text and inp_text != tx_user_text)
    current_input = inp_text or tx_user_text
    attached = _extract_inp_attachments(inp)
    if not is_fresh_unflushed_turn:
        for fp in (latest_user.get("attachedPaths") or []):
            if fp and fp not in attached:
                attached.append(fp)

    payload = {
        "conversationId": conv_id,
        "workspacePaths": ws_paths,
        "transcriptPath": tx_path,
        "triggerType": "cold",
        "contextTokens": decision["contextTokens"],
        "idleMinutes": decision["idleMinutes"],
        "currentUserInput": current_input,
        "attachedFiles": attached,
    }
    res = _call_bridge(bridge_url, bridge_tok, "POST", "/_internal/handoff", payload, timeout=timeout)
    if not res.get("ok"):
        append_log("hook.log", f"PreInvocation handoff returned non-ok: {res}", dd)
        return {}

    card_md = _build_handoff_card(res, decision["idleMinutes"], decision["contextTokens"])
    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": "",
                    "metadata": {
                        "user_markdown": card_md,
                    },
                }
            }
        ],
        "terminationBehavior": "terminate",
    }


def main() -> None:
    dd = plugin_data_dir()
    try:
        inp = read_stdin_json()
        out = handle_pre_invocation(inp, data_dir=dd)
    except Exception as exc:
        append_log("hook.log", f"PreInvocation fail-open: {exc}", dd)
        out = {}
    write_stdout_json(out)


if __name__ == "__main__":
    main()
