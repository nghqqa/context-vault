"""Sidecar Bridge HTTP Server for Context Vault Antigravity plugin (pure stdlib).

Design reference:
  Hook + Sidecar Bridge pattern inspired by MIT-licensed `xiaobang1010/agy-auto-context`.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from account import effective_idle_minutes, normalize_account_key
from config import load_config, save_config
from handoff_fallback import build_offline_handoff, rescue_attachments
from ls_client import LSClient, LSRPCError, extract_conversation_meta, extract_planner_step_count
from paths import append_log, atomic_write_json, plugin_data_dir, resolve_transcript_path, sanitize_utf8
from sidecar_ui import render_aux_pane_html
from state import (
    latest_active_session,
    load_state,
    now_ms,
    peek_pending_handoff,
    record_session_meta,
    save_pending_handoff,
    update_state,
)
from transcript import parse_transcript, parse_transcript_cached
from vault_client import VaultClient, read_local_vault_project_context

MAX_BODY_BYTES = 2 * 1024 * 1024

_HANDOFF_CMD_RE = re.compile(
    r"^(?:/(?:compact|handoff|new|reset)\b|(?:请|帮我|直接|现在|马上|立即)?(?:确认交接|执行交接|开始交接|交接吧|确认换窗|立即换窗|马上换窗|换窗|换新窗|开新窗|开新对话|新开对话|带着进度开新对话|confirm\s*handoff|handoff)(?:[。！!？?,.，\s]*))$",
    re.IGNORECASE,
)


def _is_handoff_command(text: str) -> bool:
    s = str(text or "").strip()
    return bool(s and _HANDOFF_CMD_RE.match(s))


class SidecarContext:
    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        ui_token: str | None = None,
        bridge_token: str | None = None,
        ls_client: LSClient | None = None,
        vault_client: VaultClient | None = None,
    ):
        self.data_dir = (data_dir or plugin_data_dir()).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.ui_token = str(
            ui_token if ui_token is not None else os.environ.get("ANTIGRAVITY_SIDECAR_UI_TOKEN") or ""
        ).strip()
        self.bridge_token = str(bridge_token or secrets.token_urlsafe(32))
        self.ls = ls_client if ls_client is not None else LSClient()
        self.vault = vault_client if vault_client is not None else VaultClient()
        self._handoff_lock = threading.Lock()
        self._account_cache: tuple[float, dict[str, Any]] | None = None
        self.active_context: dict[str, Any] = {}

    def get_account_info(self) -> dict[str, Any]:
        if not self.ls.configured:
            return {"accountKey": "default", "authStatus": None}
        now_mono = time.monotonic()
        cached = self._account_cache
        if cached is not None and now_mono < cached[0]:
            return dict(cached[1])
        try:
            auth = self.ls.get_auth_status()
            info = {"accountKey": normalize_account_key(auth), "authStatus": auth}
            self._account_cache = (now_mono + 60.0, info)
            return dict(info)
        except Exception:
            fallback = {"accountKey": "default", "authStatus": None}
            self._account_cache = (now_mono + 10.0, fallback)
            return fallback

    def _resolve_active_conv_id(self, explicit_conv_id: str, state: dict[str, Any]) -> str:
        cid = str(explicit_conv_id or "").strip()
        if cid:
            return cid
        latest = latest_active_session(state)
        if latest:
            return latest[0]
        return str(self.active_context.get("conversationId") or "").strip()

    def _resolve_session_inputs(
        self,
        *,
        conv_id: str,
        ws_paths: list[str],
        transcript_path: str,
        state: dict[str, Any],
    ) -> tuple[list[str], str]:
        meta_map = state.get("sessionMeta") or {}
        meta = meta_map.get(conv_id) if (conv_id and isinstance(meta_map.get(conv_id), dict)) else {}
        eff_ws = list(ws_paths) if ws_paths else list(meta.get("workspacePaths") or [])
        if not eff_ws and self.active_context.get("workspacePaths"):
            eff_ws = list(self.active_context["workspacePaths"])
        raw_tx = str(transcript_path or meta.get("transcriptPath") or "").strip()
        eff_tx = resolve_transcript_path(conv_id, raw_tx)
        return eff_ws, eff_tx

    def execute_handoff(self, body: dict[str, Any]) -> dict[str, Any]:
        with self._handoff_lock:
            conv_id = str(body.get("conversationId") or body.get("conversation_id") or "").strip()
            ws_raw = body.get("workspacePaths") or body.get("workspace_paths") or body.get("cwd") or []
            if isinstance(ws_raw, str):
                ws_paths = [ws_raw] if ws_raw.strip() else []
            elif isinstance(ws_raw, list):
                ws_paths = [str(x).strip() for x in ws_raw if str(x).strip()]
            else:
                ws_paths = []
            raw_tx = str(body.get("transcriptPath") or body.get("transcript_path") or "").strip()

            cfg = load_config(self.data_dir)
            st = load_state(self.data_dir)
            if not conv_id:
                conv_id = self._resolve_active_conv_id("", st)
            ws_paths, transcript_path = self._resolve_session_inputs(
                conv_id=conv_id, ws_paths=ws_paths, transcript_path=raw_tx, state=st
            )
            trigger_type = str(body.get("triggerType") or body.get("trigger_type") or "cold").strip().lower()
            if trigger_type not in ("cold", "hot_confirmed", "manual"):
                trigger_type = "manual"
            if trigger_type == "cold" and conv_id:
                existing = (st.get("handedOff") or {}).get(conv_id)
                existing_new_id = str((existing or {}).get("newConvId") or "").strip() if isinstance(existing, dict) else ""
                if existing_new_id:
                    append_log(
                        "sidecar.log",
                        f"Reusing existing cold handoff {conv_id} -> {existing_new_id}",
                        self.data_dir,
                    )
                    return {
                        "ok": True,
                        "reused": True,
                        "newConversationId": existing_new_id,
                        "newTitle": str(existing.get("title") or "续接会话"),
                        "mode": str(existing.get("mode") or "session_fallback"),
                        "projectId": existing.get("projectId"),
                        "projectName": existing.get("projectName"),
                        "projectIsAuto": bool(existing.get("projectIsAuto")),
                        "projectMatchKind": str(existing.get("projectMatchKind") or ""),
                        "skippedOutsideWorkspace": bool(existing.get("skippedOutsideWorkspace")),
                        "autoCandidate": existing.get("autoCandidate"),
                        "ingested": bool(existing.get("ingested")),
                        "oldSessionAction": str(existing.get("action") or "keep"),
                        "summaryStats": existing.get("summaryStats") or {"memories": 0, "open_tasks": 0, "blockers": 0},
                        "contextTokens": int(body.get("contextTokens") or 0),
                        "idleMinutes": float(body.get("idleMinutes") or 0.0),
                        "triggerType": trigger_type,
                        "rescuedFiles": [],
                        "launchMode": str(existing.get("launchMode") or "hook_inject"),
                        "autoInjectPending": bool(existing.get("autoInjectPending")),
                    }
            current_user_input = str(body.get("currentUserInput") or body.get("current_user_input") or "").strip()
            attached_files = [
                str(x).strip() for x in (body.get("attachedFiles") or body.get("attached_files") or []) if str(x).strip()
            ]
            if conv_id or ws_paths or transcript_path:
                self.active_context = {
                    "conversationId": conv_id,
                    "workspacePaths": ws_paths,
                    "transcriptPath": transcript_path,
                }
            tx = parse_transcript(transcript_path) if transcript_path else {}
            tx_last_input = str(tx.get("lastUserInput") or "").strip()
            tx_user_replied = bool(tx.get("lastUserReplied"))
            allow_tx_backfill = (
                trigger_type == "cold"
                or (not tx_user_replied and bool(tx_last_input) and not _is_handoff_command(tx_last_input))
            )
            if not attached_files and allow_tx_backfill:
                attached_files = list(((tx.get("latestUserInput") or {}).get("attachedPaths")) or [])
            # Always rescue .user_uploaded/ attachments before handing off
            rescued_files = rescue_attachments(conv_id, attached_files, data_dir=self.data_dir)
            if not current_user_input and allow_tx_backfill and not _is_handoff_command(tx_last_input):
                current_user_input = tx_last_input
            context_tokens = int(body.get("contextTokens") or tx.get("contextTokens") or 0)
            idle_minutes = float(body.get("idleMinutes") or 0.0)
            if idle_minutes <= 0 and tx.get("lastAssistantTimestampMs"):
                acct = self.get_account_info()["accountKey"]
                idle_minutes = effective_idle_minutes(
                    st, acct, str(tx.get("lastModel") or "unknown"), tx.get("lastAssistantTimestampMs")
                )

            # 1. Fetch source conversation metadata from LS RPC (best-effort, bounded timeout)
            src_meta: dict[str, Any] = {}
            if conv_id and self.ls.configured:
                try:
                    try:
                        src_conv = self.ls.get_conversation(conv_id, timeout=3.0)
                    except TypeError:
                        src_conv = self.ls.get_conversation(conv_id)
                    src_meta = extract_conversation_meta(src_conv)
                except Exception as exc:
                    append_log("sidecar.log", f"GetConversation failed for {conv_id}: {exc}", self.data_dir)

            # 2. Request Vault handoff package; fall back cleanly if Vault is offline
            # Keep total worst-case budget (3s + 11s + 0.4s + 6s + 8s + 3s = 31.4s) under hook_pre's 35s timeout
            vault_payload = {
                "conversation_id": conv_id,
                "agy_project_id": str(src_meta.get("projectId") or body.get("agyProjectId") or body.get("projectId") or "").strip(),
                "workspace_paths": ws_paths,
                "transcript_path": transcript_path,
                "trigger_type": trigger_type,
                "context_tokens": context_tokens,
                "idle_minutes": idle_minutes,
                "current_user_input": current_user_input,
                "attached_files": rescued_files,
                "budget_tokens": int(cfg.get("handoffBudgetTokens", 4000)),
                "sync_before_handoff": True,
            }
            vault_res: dict[str, Any] | None = None
            vault_error: str | None = None
            for attempt in range(2):
                try:
                    vault_res = self.vault.auto_handoff(vault_payload, timeout=11.0 if attempt == 0 else 6.0)
                    if not isinstance(vault_res, dict) or not vault_res.get("ok"):
                        vault_error = str((vault_res or {}).get("error") or "Vault returned non-ok")
                        vault_res = None
                    break
                except Exception as exc:
                    vault_error = str(exc)
                    vault_res = None
                    transient = any(
                        tok in vault_error.lower()
                        for tok in ("10061", "connection refused", "connection reset", "remote end closed", "积极拒绝")
                    )
                    if attempt == 0 and transient:
                        time.sleep(0.4)
                        continue
                    append_log("sidecar.log", f"Vault auto_handoff offline/failed, using fallback: {exc}", self.data_dir)
                    break

            if vault_res is None:
                allow_local_db = not getattr(self.vault, "_explicit_url", None)
                local_proj = None
                if allow_local_db:
                    for raw_ws in ws_paths:
                        ws_cwd = str(raw_ws or "").strip()
                        if not ws_cwd:
                            continue
                        local_proj = read_local_vault_project_context(ws_cwd)
                        if local_proj is not None:
                            break
                vault_res = build_offline_handoff(
                    conversation_id=conv_id,
                    workspace_paths=ws_paths,
                    tx_summary=tx,
                    trigger_type=trigger_type,
                    context_tokens=context_tokens,
                    idle_minutes=idle_minutes,
                    current_user_input=current_user_input,
                    attached_files=rescued_files,
                    data_dir=self.data_dir,
                    local_project=local_proj,
                )

            ingested = bool(vault_res.get("ingested"))
            mode = str(vault_res.get("mode") or "session_fallback")
            proj_name = vault_res.get("project_name")
            summary_stats = vault_res.get("summary_stats") or {"memories": 0, "open_tasks": 0, "blockers": 0}
            continuation_prompt = str(vault_res.get("continuation_prompt") or vault_res.get("handoff_markdown") or "")

            # Safety gate: downgrade to "keep" whenever not ingested or user configured "keep"
            configured_action = str(cfg.get("oldSessionAction") or "keep")
            effective_action = "archive" if (configured_action == "archive" and ingested) else "keep"

            # 3. Create new conversation via Antigravity LS RPC (real Connect-RPC schema)
            # Launch modes:
            # - "empty_copy": explicit empty conversation + caller copies continuationPrompt manually
            # - "hook_inject" (default): empty conversation + PreInvocation auto-injects handoff on Turn 1
            #   so Desktop UI sends Turn 1 with full skills/metadata (`f12`), preserving Turn-2 KV cache.
            # - "legacy_direct": pass continuation_prompt directly to CreateConversation(prompt=...)
            explicit_empty = bool(
                body.get("emptyConversation")
                or str(body.get("createMode") or "").strip().lower() == "empty_copy"
            )
            req_launch = str(body.get("launchMode") or body.get("createMode") or "").strip().lower()
            if explicit_empty:
                launch_mode = "empty_copy"
            elif req_launch in ("hook_inject", "legacy_direct"):
                launch_mode = req_launch
            else:
                launch_mode = str(cfg.get("handoffLaunchMode") or "hook_inject").strip().lower()
                if launch_mode not in ("hook_inject", "legacy_direct"):
                    launch_mode = "hook_inject"
            empty_conv = launch_mode == "empty_copy"
            auto_inject = launch_mode == "hook_inject"

            base_title = str(src_meta.get("title") or (f"{proj_name}" if proj_name else "续接会话")).strip()
            clean_title = re.sub(r"\s*[（(](?:待发首句续接|待续接|续接)[)）]\s*$", "", base_title).strip() or "续接会话"
            final_title = f"{clean_title} (续接)"
            new_title = f"{clean_title} (待发首句续接)" if auto_inject else final_title
            model = str(src_meta.get("model") or tx.get("lastModel") or body.get("model") or "")
            send_prompt = continuation_prompt if launch_mode == "legacy_direct" else ""
            try:
                created = self.ls.create_conversation(
                    initial_prompt=send_prompt,
                    title=new_title,
                    project_id=str(src_meta.get("projectId") or ""),
                    environment_id=str(src_meta.get("environmentId") or ""),
                    model=model,
                    tags=["context-vault-handoff"],
                    timeout=8.0,
                )
            except TypeError:
                created = self.ls.create_conversation(
                    initial_prompt=send_prompt,
                    title=new_title,
                    project_id=str(src_meta.get("projectId") or ""),
                    environment_id=str(src_meta.get("environmentId") or ""),
                    model=model,
                    tags=["context-vault-handoff"],
                )
            new_conv_id = str(
                created.get("conversationId")
                or created.get("conversation_id")
                or (created.get("conversation") or {}).get("id")
                or (created.get("conversation") or {}).get("conversationId")
                or created.get("id")
                or ""
            ).strip()
            if not new_conv_id:
                raise LSRPCError(f"CreateConversation did not return a conversationId: {created}")

            ts = now_ms()
            if auto_inject:
                handoff_md_only = str(vault_res.get("handoff_markdown") or continuation_prompt or "")
                save_pending_handoff(
                    new_conv_id,
                    {
                        "conversationId": new_conv_id,
                        "fromConvId": conv_id,
                        "finalTitle": final_title,
                        "triggerType": trigger_type,
                        "mode": mode,
                        "projectId": vault_res.get("project_id"),
                        "projectName": proj_name,
                        "projectIsAuto": bool(vault_res.get("project_is_auto")),
                        "projectMatchKind": str(vault_res.get("project_match_kind") or ""),
                        "skippedOutsideWorkspace": bool(vault_res.get("skipped_outside_workspace")),
                        "autoCandidate": vault_res.get("auto_candidate"),
                        "summaryStats": summary_stats,
                        "handoffMarkdown": handoff_md_only,
                        "continuationPrompt": continuation_prompt,
                        "pendingUserInput": current_user_input,
                        "rescuedFiles": rescued_files,
                        "contextTokens": context_tokens,
                        "idleMinutes": idle_minutes,
                        "createdAtMs": ts,
                    },
                    self.data_dir,
                )

            # Inherit pinned / starred / conversationGroupId via UpdateConversation (best-effort)
            inherit_ann: dict[str, Any] = {}
            if src_meta.get("pinned"):
                inherit_ann["pinned"] = True
            if src_meta.get("starred"):
                inherit_ann["starred"] = True
            if src_meta.get("conversationGroupId"):
                inherit_ann["conversationGroupId"] = str(src_meta["conversationGroupId"])
            if inherit_ann and self.ls.configured:
                try:
                    try:
                        self.ls.update_conversation(new_conv_id, inherit_ann, timeout=3.0)
                    except TypeError:
                        self.ls.update_conversation(new_conv_id, inherit_ann)
                except Exception as exc:
                    append_log("sidecar.log", f"UpdateConversation inherit annotations failed for {new_conv_id}: {exc}", self.data_dir)

            def _mut(state: dict[str, Any]) -> None:
                if conv_id:
                    record_session_meta(state, conv_id, workspace_paths=ws_paths, transcript_path=transcript_path, ts_ms=ts)
                record_session_meta(state, new_conv_id, workspace_paths=ws_paths, ts_ms=ts)
                state["handoffTargets"][new_conv_id] = {
                    "fromConvId": conv_id,
                    "createdAtMs": ts,
                    "workspace": ws_paths[0] if ws_paths else "",
                    "launchMode": launch_mode,
                }
                if conv_id:
                    state["handedOff"][conv_id] = {
                        "newConvId": new_conv_id,
                        "ingested": ingested,
                        "action": effective_action,
                        "title": new_title,
                        "mode": mode,
                        "projectId": vault_res.get("project_id"),
                        "projectName": proj_name,
                        "projectIsAuto": bool(vault_res.get("project_is_auto")),
                        "projectMatchKind": str(vault_res.get("project_match_kind") or ""),
                        "skippedOutsideWorkspace": bool(vault_res.get("skipped_outside_workspace")),
                        "autoCandidate": vault_res.get("auto_candidate"),
                        "summaryStats": summary_stats,
                        "launchMode": launch_mode,
                        "autoInjectPending": auto_inject,
                        "createdAtMs": ts,
                    }
                    if effective_action == "archive" and ingested:
                        state["pendingArchive"][conv_id] = {
                            "newConvId": new_conv_id,
                            "ingested": True,
                            "createdAtMs": ts,
                            "workspace": ws_paths[0] if ws_paths else "",
                        }
                    else:
                        state["pendingArchive"].pop(conv_id, None)

            update_state(_mut, self.data_dir)
            self.active_context = {
                "conversationId": new_conv_id,
                "workspacePaths": ws_paths,
                "transcriptPath": "",
            }
            out: dict[str, Any] = {
                "ok": True,
                "newConversationId": new_conv_id,
                "newTitle": new_title,
                "mode": mode,
                "projectId": vault_res.get("project_id"),
                "projectName": proj_name,
                "projectIsAuto": bool(vault_res.get("project_is_auto")),
                "projectMatchKind": str(vault_res.get("project_match_kind") or ""),
                "skippedOutsideWorkspace": bool(vault_res.get("skipped_outside_workspace")),
                "autoCandidate": vault_res.get("auto_candidate"),
                "ingested": ingested,
                "oldSessionAction": effective_action,
                "summaryStats": summary_stats,
                "contextTokens": context_tokens,
                "idleMinutes": idle_minutes,
                "triggerType": trigger_type,
                "rescuedFiles": rescued_files,
                "emptyConversation": empty_conv,
                "launchMode": launch_mode,
                "autoInjectPending": auto_inject,
            }
            if empty_conv:
                out["continuationPrompt"] = continuation_prompt
            if vault_error:
                out["vaultFallbackReason"] = vault_error
            return out

    def process_pending_archives(self) -> dict[str, Any]:
        """Delayed safe archive gate: requires ingested==True AND new conv plannerStepCount>=1."""
        cfg = load_config(self.data_dir)
        st = load_state(self.data_dir)
        pending = dict(st.get("pendingArchive") or {})
        archived: list[str] = []
        skipped: list[dict[str, str]] = []
        removed: list[str] = []

        if cfg.get("oldSessionAction") != "archive":
            return {"ok": True, "archived": archived, "skipped": [{"reason": "action_is_keep"}]}

        for old_id, info in pending.items():
            if not isinstance(info, dict):
                removed.append(old_id)
                continue
            new_id = str(info.get("newConvId") or "").strip()
            ingested = bool(info.get("ingested"))
            if not ingested:
                skipped.append({"oldConvId": old_id, "reason": "not_ingested"})
                removed.append(old_id)
                continue
            if not new_id:
                removed.append(old_id)
                continue
            # Primary gate: inspect local transcript.jsonl for plannerStepCount >= 1
            step_cnt = 0
            new_tx_path = resolve_transcript_path(new_id, "")
            if new_tx_path and Path(new_tx_path).is_file():
                try:
                    new_tx = parse_transcript(new_tx_path)
                    step_cnt = int(new_tx.get("plannerStepCount") or 0)
                except Exception as exc:
                    append_log("sidecar.log", f"parse_transcript failed for {new_id}: {exc}", self.data_dir)
            # Fallback compatibility for mocks/environments returning steps via GetConversation
            if step_cnt < 1 and self.ls.configured:
                try:
                    conv_resp = self.ls.get_conversation(new_id)
                    step_cnt = max(step_cnt, extract_planner_step_count(conv_resp))
                except Exception as exc:
                    if not new_tx_path:
                        skipped.append({"oldConvId": old_id, "reason": f"ls_check_failed:{exc}"})
                        continue
            if step_cnt < 1:
                skipped.append({"oldConvId": old_id, "reason": "waiting_first_planner_reply"})
                continue
            try:
                self.ls.archive_conversation(old_id)
                archived.append(old_id)
                removed.append(old_id)
            except Exception as exc:
                append_log("sidecar.log", f"ArchiveConversation failed for {old_id}: {exc}", self.data_dir)
                skipped.append({"oldConvId": old_id, "reason": f"archive_failed:{exc}"})

        if archived or removed:
            def _mut(state: dict[str, Any]) -> None:
                for oid in removed:
                    state["pendingArchive"].pop(oid, None)
                for oid in archived:
                    if oid not in state["cleanedUp"]:
                        state["cleanedUp"].append(oid)
            update_state(_mut, self.data_dir)

        return {"ok": True, "archived": archived, "skipped": skipped}


def _make_handler(ctx: SidecarContext):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _send(self, body: bytes, ctype: str, code: int = 200) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

        def _json(self, obj: Any, code: int = 200) -> None:
            raw = json.dumps(sanitize_utf8(obj), ensure_ascii=False).encode("utf-8")
            self._send(raw, "application/json; charset=utf-8", code)

        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").strip().lower()
            try:
                hn = (urllib.parse.urlsplit("//" + host).hostname or "").lower() if host else ""
            except ValueError:
                hn = ""
            return hn in ("127.0.0.1", "localhost", "::1")

        def _origin_matches_host(self, raw_url: str) -> bool:
            s = str(raw_url or "").strip()
            if not s or s.lower() == "null":
                return False
            try:
                u = urllib.parse.urlsplit(s)
            except ValueError:
                return False
            if u.scheme.lower() not in ("http", "https"):
                return False
            hn = (u.hostname or "").strip().lower()
            if hn not in ("127.0.0.1", "localhost", "::1"):
                return False
            host = (self.headers.get("Host") or "").strip().lower()
            try:
                hu = urllib.parse.urlsplit("//" + host) if host else None
            except ValueError:
                return False
            if hu is None:
                return False
            host_hn = (hu.hostname or "").strip().lower()
            if host_hn not in ("127.0.0.1", "localhost", "::1"):
                return False
            try:
                u_port = u.port or (443 if u.scheme.lower() == "https" else 80)
                h_port = hu.port or 80
            except ValueError:
                return False
            return hn == host_hn and u_port == h_port

        def _csrf_origin_ok(self) -> bool:
            if "Origin" in self.headers:
                if not self._origin_matches_host(self.headers.get("Origin") or ""):
                    return False
            if "Referer" in self.headers:
                if not self._origin_matches_host(self.headers.get("Referer") or ""):
                    return False
            return True

        def _json_content_type_ok(self) -> bool:
            ct = (self.headers.get("Content-Type") or "").strip()
            media_type = ct.split(";", 1)[0].strip().lower()
            return media_type == "application/json"

        def _check_bridge_token(self) -> bool:
            cand = (self.headers.get("X-Bridge-Token") or "").strip()
            if not cand:
                auth = (self.headers.get("Authorization") or "").strip()
                if auth.lower().startswith("bearer "):
                    cand = auth[7:].strip()
            return bool(cand and hmac.compare_digest(cand, ctx.bridge_token))

        def _check_api_token(self, query: dict[str, str]) -> bool:
            # Allow bridgeToken (CLI/Skill) or ANTIGRAVITY_SIDECAR_UI_TOKEN (when configured)
            if self._check_bridge_token():
                return True
            if not ctx.ui_token:
                return True
            cand = (self.headers.get("X-Sidecar-Token") or "").strip()
            if not cand:
                auth = (self.headers.get("Authorization") or "").strip()
                if auth.lower().startswith("bearer "):
                    cand = auth[7:].strip()
            if not cand:
                cand = str(query.get("token") or "").strip()
            return bool(cand and hmac.compare_digest(cand, ctx.ui_token))

        def _read_body(self) -> dict[str, Any]:
            try:
                n = int(self.headers.get("Content-Length", 0) or 0)
            except ValueError:
                raise ValueError("invalid Content-Length")
            if n < 0 or n > MAX_BODY_BYTES:
                raise ValueError("payload size out of range")
            raw = self.rfile.read(n) if n > 0 else b""
            if not raw:
                return {}
            parsed = json.loads(raw.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise ValueError("JSON body must be an object")
            return parsed

        def do_GET(self):
            if not self._host_ok():
                return self._json({"error": "forbidden host"}, 403)
            u = urllib.parse.urlparse(self.path)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}

            if u.path == "/healthz":
                return self._json({"ok": True, "service": "context-vault-agy-bridge"})

            if u.path == "/":
                html_doc = render_aux_pane_html()
                return self._send(html_doc.encode("utf-8"), "text/html; charset=utf-8", 200)

            if u.path == "/_internal/account":
                if not self._check_bridge_token():
                    return self._json({"error": "unauthorized"}, 401)
                return self._json({"ok": True, **ctx.get_account_info()})

            if u.path == "/api/state":
                if not self._check_api_token(q):
                    return self._json({"error": "unauthorized"}, 401)
                cfg = load_config(ctx.data_dir)
                st = load_state(ctx.data_dir)
                explicit_conv_id = str(q.get("conversationId") or q.get("conversation_id") or "").strip()
                conv_id = ctx._resolve_active_conv_id(explicit_conv_id, st)
                raw_cwd = str(q.get("cwd") or q.get("workspacePath") or "").strip()
                raw_tx = str(q.get("transcriptPath") or q.get("transcript_path") or "").strip()
                eff_ws, tx_path = ctx._resolve_session_inputs(
                    conv_id=conv_id,
                    ws_paths=[raw_cwd] if raw_cwd else [],
                    transcript_path=raw_tx,
                    state=st,
                )
                cwd = eff_ws[0] if eff_ws else ""
                tx = parse_transcript_cached(tx_path) if tx_path else {}
                idle_min = 0.0
                if tx.get("lastAssistantTimestampMs"):
                    acct = ctx.get_account_info()["accountKey"]
                    idle_min = effective_idle_minutes(
                        st, acct, str(tx.get("lastModel") or "unknown"), tx.get("lastAssistantTimestampMs")
                    )
                vault_online = False
                vault_state = None
                try:
                    vault_state = ctx.vault.get_pane_state(cwd, conv_id, timeout=4.0)
                    vault_online = True
                except Exception:
                    vault_online = False
                    allow_local_db = not getattr(ctx.vault, "_explicit_url", None)
                    lp = read_local_vault_project_context(cwd) if (cwd and allow_local_db) else None
                    if lp:
                        top_tasks = [
                            {"status": t.get("status", "todo"), "title": t.get("title", "")}
                            for t in ([*(lp.get("blockers") or []), *(lp.get("open_tasks") or [])])[:5]
                            if t.get("title")
                        ]
                        vault_state = {
                            "offline_local_db": True,
                            "project": {
                                "project_id": lp["project_id"],
                                "name": lp["project_name"],
                                "is_auto": False,
                                "match_kind": "local_db_readonly",
                                "active_memories_count": int(lp.get("memories_total", len(lp.get("memories") or []))),
                                "open_tasks_count": int(lp.get("open_tasks_total", len(lp.get("open_tasks") or []))),
                                "blockers_count": int(lp.get("blockers_total", len(lp.get("blockers") or []))),
                                "top_tasks": top_tasks,
                            },
                        }
                pending_info = None
                if conv_id and int(tx.get("plannerStepCount") or 0) == 0:
                    raw_pend = peek_pending_handoff(conv_id, ctx.data_dir)
                    if raw_pend:
                        p_inp = str(raw_pend.get("pendingUserInput") or "").strip()
                        if len(p_inp) > 90:
                            p_inp = p_inp[:89] + "…"
                        pending_info = {
                            "ready": True,
                            "fromConvId": str(raw_pend.get("fromConvId") or ""),
                            "mode": str(raw_pend.get("mode") or ""),
                            "projectName": raw_pend.get("projectName"),
                            "projectIsAuto": bool(raw_pend.get("projectIsAuto")),
                            "summaryStats": raw_pend.get("summaryStats") or {"memories": 0, "open_tasks": 0, "blockers": 0},
                            "pendingUserInputPreview": p_inp,
                            "rescuedFileCount": len(raw_pend.get("rescuedFiles") or []),
                        }
                return self._json({
                    "ok": True,
                    "conversationId": conv_id,
                    "workspacePath": cwd,
                    "vaultOnline": vault_online,
                    "vault": vault_state,
                    "config": cfg,
                    "transcript": tx,
                    "idleMinutes": idle_min,
                    "pendingArchiveCount": len(st.get("pendingArchive") or {}),
                    "pendingHandoff": pending_info,
                })

            return self._json({"error": "not found"}, 404)

        def do_POST(self):
            if not self._host_ok():
                return self._json({"error": "forbidden host"}, 403)
            u = urllib.parse.urlparse(self.path)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
            if u.path.startswith("/api/"):
                if not self._csrf_origin_ok():
                    return self._json({"error": "forbidden origin"}, 403)
                if not self._json_content_type_ok():
                    return self._json({"error": "Content-Type must be application/json"}, 415)
            try:
                body = self._read_body()
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)

            if u.path == "/api/config":
                if not self._check_api_token(q):
                    return self._json({"error": "unauthorized"}, 401)
                try:
                    updated = save_config(body, ctx.data_dir)
                    return self._json({"ok": True, "config": updated})
                except ValueError as exc:
                    return self._json({"error": str(exc)}, 400)

            if u.path == "/api/project/register":
                if not self._check_api_token(q):
                    return self._json({"error": "unauthorized"}, 401)
                path = str(body.get("path") or body.get("cwd") or body.get("workspacePath") or "").strip()
                if not path:
                    st = load_state(ctx.data_dir)
                    conv_id = ctx._resolve_active_conv_id(
                        str(body.get("conversationId") or body.get("conversation_id") or ""),
                        st,
                    )
                    eff_ws, _ = ctx._resolve_session_inputs(
                        conv_id=conv_id, ws_paths=[], transcript_path="", state=st
                    )
                    path = eff_ws[0] if eff_ws else ""
                if not path:
                    return self._json({"ok": False, "error": "缺少工作区路径"}, 400)
                name = str(body.get("name") or body.get("display_name") or "").strip() or Path(path).name or path
                try:
                    created = ctx.vault.create_project(name, path, timeout=6.0)
                    return self._json({"ok": True, "project": created.get("project") or created})
                except Exception as exc:
                    append_log("sidecar.log", f"/api/project/register failed: {exc}", ctx.data_dir)
                    return self._json({"ok": False, "error": str(exc)}, 500)

            if u.path == "/api/handoff":
                if not self._check_api_token(q):
                    return self._json({"error": "unauthorized"}, 401)
                try:
                    return self._json(ctx.execute_handoff(body))
                except Exception as exc:
                    append_log("sidecar.log", f"/api/handoff failed: {exc}", ctx.data_dir)
                    return self._json({"ok": False, "error": str(exc)}, 500)

            if u.path == "/_internal/handoff":
                if not self._check_bridge_token():
                    return self._json({"error": "unauthorized"}, 401)
                try:
                    return self._json(ctx.execute_handoff(body))
                except Exception as exc:
                    append_log("sidecar.log", f"/_internal/handoff failed: {exc}", ctx.data_dir)
                    return self._json({"ok": False, "error": str(exc)}, 500)

            if u.path == "/_internal/archive":
                if not self._check_bridge_token():
                    return self._json({"error": "unauthorized"}, 401)
                try:
                    return self._json(ctx.process_pending_archives())
                except Exception as exc:
                    append_log("sidecar.log", f"/_internal/archive failed: {exc}", ctx.data_dir)
                    return self._json({"ok": False, "error": str(exc)}, 500)

            if u.path == "/_internal/rename":
                if not self._check_bridge_token():
                    return self._json({"error": "unauthorized"}, 401)
                cid = str(body.get("conversationId") or body.get("conversation_id") or "").strip()
                new_t = str(body.get("title") or "").strip()
                if not cid or not new_t:
                    return self._json({"ok": False, "error": "missing conversationId or title"}, 400)
                if not ctx.ls.configured:
                    return self._json({"ok": False, "error": "ls_not_configured"})
                try:
                    try:
                        ctx.ls.update_conversation(cid, {"title": new_t}, timeout=2.0)
                    except TypeError:
                        ctx.ls.update_conversation(cid, {"title": new_t})
                    return self._json({"ok": True, "conversationId": cid, "title": new_t})
                except Exception as exc:
                    append_log("sidecar.log", f"/_internal/rename failed for {cid}: {exc}", ctx.data_dir)
                    return self._json({"ok": False, "error": str(exc)})

            return self._json({"error": "not found"}, 404)

    return Handler


def build_sidecar_server(
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    data_dir: Path | None = None,
    ui_token: str | None = None,
    bridge_token: str | None = None,
    ls_client: LSClient | None = None,
    vault_client: VaultClient | None = None,
) -> tuple[ThreadingHTTPServer, SidecarContext]:
    ctx = SidecarContext(
        data_dir=data_dir,
        ui_token=ui_token,
        bridge_token=bridge_token,
        ls_client=ls_client,
        vault_client=vault_client,
    )
    srv = ThreadingHTTPServer((host, int(port)), _make_handler(ctx))
    actual_port = srv.server_address[1]
    bridge_info = {
        "url": f"http://127.0.0.1:{actual_port}",
        "port": actual_port,
        "pid": os.getpid(),
        "bridgeToken": ctx.bridge_token,
        "uiTokenSet": bool(ctx.ui_token),
        "startedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    atomic_write_json(ctx.data_dir / "bridge.json", bridge_info)
    return srv, ctx


def main() -> None:
    port = int(os.environ.get("ANTIGRAVITY_SIDECAR_WEB_PORT") or 0)
    srv, ctx = build_sidecar_server(port=port)
    actual_port = srv.server_address[1]
    append_log("sidecar.log", f"Sidecar bridge started on http://127.0.0.1:{actual_port}", ctx.data_dir)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
