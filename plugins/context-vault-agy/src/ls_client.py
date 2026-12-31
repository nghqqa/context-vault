"""Antigravity local Connect-RPC client (pure stdlib urllib.request).

Encapsulates all private Antigravity RPC calls strictly inside the plugin boundary
so Context Vault core (`tools/`) remains vendor-neutral.
"""
from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.request
from typing import Any

from paths import loopback_urlopen, sanitize_utf8

CONVERSATION_SERVICE = "product.v1.ConversationService"
LANGUAGE_SERVER_SERVICE = "exa.language_server_pb.LanguageServerService"


def _loopback_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


class LSRPCError(RuntimeError):
    """Raised when an Antigravity local RPC call fails."""


class LSClient:
    def __init__(
        self,
        address: str | None = None,
        csrf_token: str | None = None,
        *,
        scheme: str | None = None,
        timeout: float = 10.0,
    ):
        raw_addr = str(address if address is not None else os.environ.get("ANTIGRAVITY_LS_ADDRESS") or "").strip()
        if raw_addr.startswith("http://"):
            self.scheme = scheme or "http"
            self.address = raw_addr[7:].rstrip("/")
        elif raw_addr.startswith("https://"):
            self.scheme = scheme or "https"
            self.address = raw_addr[8:].rstrip("/")
        else:
            self.scheme = scheme or "http"
            self.address = raw_addr.rstrip("/")
        self.csrf_token = str(csrf_token if csrf_token is not None else os.environ.get("ANTIGRAVITY_CSRF_TOKEN") or "").strip()
        self.timeout = float(timeout)

    @property
    def configured(self) -> bool:
        return bool(self.address)

    def _call(self, service: str, method: str, body: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        if not self.address:
            raise LSRPCError("ANTIGRAVITY_LS_ADDRESS is not configured")
        url = f"{self.scheme}://{self.address}/{service}/{method}"
        data = json.dumps(sanitize_utf8(body or {}), ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
        }
        if self.csrf_token:
            headers["x-antigravity-csrf-token"] = self.csrf_token
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        ctx = _loopback_ssl_context() if self.scheme == "https" else None
        try:
            with loopback_urlopen(req, timeout=timeout or self.timeout, context=ctx) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            raise LSRPCError(f"{service}/{method} HTTP {exc.code}: {detail}") from exc
        except Exception as exc:
            raise LSRPCError(f"{service}/{method} failed: {exc}") from exc

    def get_conversation(self, conversation_id: str, *, timeout: float | None = None) -> dict[str, Any]:
        return self._call(CONVERSATION_SERVICE, "GetConversation", {"conversationId": conversation_id}, timeout=timeout)

    def create_conversation(
        self,
        *,
        initial_prompt: str,
        title: str = "",
        project_id: str = "",
        environment_id: str = "",
        model: str = "",
        tags: list[str] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "tags": list(tags) if tags is not None else ["context-vault-handoff"],
        }
        prompt_text = str(initial_prompt or "")
        if prompt_text.strip():
            payload["prompt"] = [{"text": prompt_text}]
        pid = str(project_id or "").strip()
        if pid:
            payload["projectId"] = pid
            env_id = str(environment_id or "").strip()
            if env_id:
                payload["environmentId"] = env_id
        if title:
            payload["title"] = str(title)
        mdl = str(model or "").strip()
        if mdl and mdl.lower() != "auto":
            payload["model"] = mdl
        return self._call(CONVERSATION_SERVICE, "CreateConversation", payload, timeout=timeout)

    def update_conversation(self, conversation_id: str, annotations: dict[str, Any], *, timeout: float | None = None) -> dict[str, Any]:
        return self._call(
            CONVERSATION_SERVICE,
            "UpdateConversation",
            {
                "conversationId": conversation_id,
                "annotations": dict(annotations or {}),
            },
            timeout=timeout,
        )

    def archive_conversation(self, conversation_id: str) -> dict[str, Any]:
        return self.update_conversation(conversation_id, {"archived": True})

    def get_auth_status(self) -> dict[str, Any]:
        return self._call(LANGUAGE_SERVER_SERVICE, "GetAuthStatus", {}, timeout=5.0)


def extract_conversation_meta(conv_resp: dict[str, Any]) -> dict[str, Any]:
    """Normalize metadata fields from a GetConversation response."""
    root = conv_resp.get("conversation") if isinstance(conv_resp.get("conversation"), dict) else conv_resp
    if not isinstance(root, dict):
        root = {}
    meta = root.get("metadata") if isinstance(root.get("metadata"), dict) else {}
    ann = root.get("annotations") if isinstance(root.get("annotations"), dict) else {}
    conv_state = root.get("state") if isinstance(root.get("state"), dict) else {}
    return {
        "projectId": str(
            meta.get("projectId")
            or meta.get("project_id")
            or root.get("projectId")
            or root.get("project_id")
            or ""
        ),
        "environmentId": str(
            meta.get("environmentId")
            or meta.get("environment_id")
            or root.get("environmentId")
            or root.get("environment_id")
            or ""
        ),
        "model": str(root.get("model") or meta.get("model") or ""),
        "pinned": bool(ann.get("pinned") if "pinned" in ann else root.get("pinned")),
        "starred": bool(ann.get("starred") if "starred" in ann else root.get("starred")),
        "conversationGroupId": str(
            ann.get("conversationGroupId")
            or ann.get("conversation_group_id")
            or root.get("conversationGroupId")
            or root.get("conversation_group_id")
            or ""
        ),
        "title": str(
            ann.get("title")
            or conv_state.get("summary")
            or root.get("title")
            or ""
        ),
    }


def extract_planner_step_count(conv_resp: dict[str, Any]) -> int:
    root = conv_resp.get("conversation") if isinstance(conv_resp.get("conversation"), dict) else conv_resp
    if not isinstance(root, dict):
        return 0
    for key in ("plannerStepCount", "planner_step_count"):
        if key in root and not isinstance(root[key], bool):
            try:
                return max(0, int(root[key] or 0))
            except (TypeError, ValueError):
                pass
    steps = root.get("steps") or []
    if isinstance(steps, list):
        cnt = 0
        for st in steps:
            if isinstance(st, dict) and str(st.get("type") or "").upper() == "PLANNER_RESPONSE":
                cnt += 1
        return cnt
    return 0
