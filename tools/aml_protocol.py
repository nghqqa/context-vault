"""AML (Agent Memory Leaderboard) Add / Search 官方契约层 — 零第三方依赖。

独立 `cv-aml --serve` 与 `cv serve` 挂载的 `/aml/add`、`/aml/search` 共用本模块,
协议语义只此一份 (不维护两份实现):
  - validate_add_request / validate_search_request: 必填字段严格校验, 失败抛 ContractError (HTTP 422)
  - add_response / search_response: 内部结果 → 官方响应 (官方必填字段 + 少量向后兼容附加字段)
  - check_add_response / check_search_response: 按官方验收口径复核响应 (测试与自检用)
  - read_json_body / check_auth / send_json: HTTP 原语 (Content-Length / chunked, Token / Bearer / X-Api-Key)

契约依据: https://agentmemoryleaderboard.ai/api-guide 的同步 Add / Search 规范
(2026-12-20 核对)。规则版本: AML 第二届 (2026-09-20 ~ 2026-11-19); 第三届规则
截至 2026-12-20 尚未公布 — 本层只实现上述同步契约, 不预设届次专属规则。

原有 Python API (AMLMemoryAdapter.add / search) 签名与返回结构不变; 官方字段映射
只发生在 HTTP 边界。
"""
from __future__ import annotations

import datetime as dt
import hmac
import json
import socket
import time
from urllib.parse import urlsplit

from cv_rank import _parse_iso_dt

CONTRACT_VERSION = "aml-sync-v1"
SEARCH_STRATEGIES = ("legacy", "message", "evidence")   # 非官方扩展字段 search.strategy 的合法值
RULES_BASELINE = "AML Cycle 2 (2026-09-20 ~ 2026-11-19); Cycle 3 rules unpublished as of 2026-12-20"
DEFAULT_TOP_K = 100      # 正式评测固定 top_k
MAX_TOP_K = 1000         # 官方: Search 最多 1000 条
MAX_ID_LEN = 1024
MIN_TIMESTAMP_MS = 1
MAX_TIMESTAMP_MS = 4102444800000  # 2100-01-01T00:00:00Z
DEFAULT_HOST = "127.0.0.1"  # 独立服务默认监听地址 (配置档解析据此判断 CLI / 环境是否显式覆盖)
DEFAULT_PORT = 8792
DEFAULT_VAULT = "vault"

# 非官方扩展: body 缺 request_id 时兼容幂等请求头 (官方流量始终在 body 携带 request_id)
_IDEMPOTENCY_HEADERS = ("Idempotency-Key", "X-Idempotency-Key")
# Context Vault 私有扩展字段 (官方契约不发送; 保留给既有内部调用方)
_ADD_EXTRA_STR_FIELDS = ("project", "cwd", "agent", "parent_snapshot")
_ADD_EXTRA_BOOL_FIELDS = ("extract_memory", "redact")


class ContractError(ValueError):
    """请求不符合官方契约。status: 422 字段校验 / 400 无法解析 / 409 状态冲突 / 413 超限。"""

    def __init__(self, status: int, reason: str, *, errors: list | None = None):
        super().__init__(reason)
        self.status = int(status)
        self.reason = reason
        self.errors = [dict(e) for e in (errors or [])]

    def body(self) -> dict:
        return error_body(self.reason, errors=self.errors)


def error_body(reason: str, *, errors: list | None = None) -> dict:
    """统一错误体: 顶层 error (向后兼容) + 官方风格的 detail.{reason,errors}。不含任何密钥。"""
    detail: dict = {"reason": reason}
    if errors:
        detail["errors"] = [{"loc": list(e.get("loc", [])), "msg": e.get("msg", "")} for e in errors]
    return {"error": reason, "detail": detail}


# ================================================================ 通用原语

def flatten_content(content) -> str:
    """将纯文本或 OpenAI 多模态/分块数组统一展平为文本。"""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if "text" in item:
                    parts.append(str(item["text"]))
                elif "content" in item:
                    parts.append(flatten_content(item["content"]))
        return "\n".join(p for p in parts if p)
    return str(content)


def _type_name(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__


def _err(errors: list, loc, msg: str) -> None:
    errors.append({"loc": [str(x) for x in loc], "msg": msg})


def _require_id(body: dict, field: str, errors: list) -> str | None:
    """必填字符串 ID: 必须是非空白字符串。返回原值 (不 strip — 响应必须逐字节回显)。"""
    if field not in body or body[field] is None:
        _err(errors, [field], "field required")
        return None
    v = body[field]
    if not isinstance(v, str):
        _err(errors, [field], f"must be a string, got {_type_name(v)}")
        return None
    if not v.strip():
        _err(errors, [field], "must be a non-empty string")
        return None
    if len(v) > MAX_ID_LEN:
        _err(errors, [field], f"must be at most {MAX_ID_LEN} characters, got {len(v)}")
        return None
    return v


def _require_str(body: dict, field: str, errors: list) -> str | None:
    return _require_id(body, field, errors)


def _require_bool(body: dict, field: str, errors: list) -> bool | None:
    """可选布尔扩展字段: 缺省 None; 给了就必须是 bool (拒绝 0/1/"true" 等宽松转换)。"""
    if field not in body or body[field] is None:
        return None
    v = body[field]
    if not isinstance(v, bool):
        _err(errors, [field], f"must be a boolean, got {_type_name(v)}")
        return None
    return v


def coerce_timestamp(value, loc, errors: list) -> int | None:
    """可选 timestamp: Unix 毫秒事件时间。接受整数 / 整数值浮点 / 纯数字字符串; 其余 → 422。"""
    if isinstance(value, bool):
        _err(errors, loc, f"must be an integer (Unix milliseconds), got boolean")
        return None
    if isinstance(value, int):
        ms = value
    elif isinstance(value, float):
        if not value.is_integer():
            _err(errors, loc, "must be an integer (Unix milliseconds), got non-integral number")
            return None
        ms = int(value)
    elif isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
        ms = int(value.strip())
    else:
        _err(errors, loc, f"must be an integer (Unix milliseconds), got {_type_name(value)}")
        return None
    if not (MIN_TIMESTAMP_MS <= ms <= MAX_TIMESTAMP_MS):
        _err(errors, loc, f"out of Unix-millisecond range: {ms}")
        return None
    return ms


def timestamp_ms_to_iso(ms: int) -> str:
    """Unix 毫秒 → UTC ISO-8601 (秒精度, Z 后缀), 与官方 created_at 示例同形。"""
    secs, rem = divmod(int(ms), 1000)
    if rem >= 500:  # 四舍五入到秒, 避免截断造成的 1 秒偏移
        secs += 1
    return dt.datetime.fromtimestamp(secs, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_utc_iso(value) -> str:
    """Context Vault 内部时间 (本地 ISO / 带偏移 / UTC-Z / 无时区) → UTC ISO-8601; 解析失败返回空串。"""
    s = str(value or "").strip()
    if not s:
        return ""
    d = _parse_iso_dt(s)
    if d is None:
        return ""
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _finite_score(v) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    if f != f or f in (float("inf"), float("-inf")):
        return 0.0
    return f


# ================================================================ 请求校验

def validate_add_request(body: dict, headers=None) -> dict:
    """校验 Add 请求 (官方同步契约)。返回规范化请求; 任一必填字段不合法 → ContractError(422)。

    messages 原样保留顺序 / 角色 / 时间: 每条为 {"role", "content", "timestamp"}。
    """
    if not isinstance(body, dict):
        raise ContractError(400, "request body must be a JSON object")
    errors: list = []

    request_id = None
    if body.get("request_id") is not None:
        request_id = _require_id(body, "request_id", errors)
    else:
        for name in _IDEMPOTENCY_HEADERS:
            raw = headers.get(name) if headers is not None else None
            if raw:
                request_id = _require_id({"request_id": raw}, "request_id", errors)
                break
        if request_id is None and not errors:
            _err(errors, ["request_id"], "field required")

    user_id = _require_id(body, "user_id", errors)
    session_id = _require_id(body, "session_id", errors)

    messages = body.get("messages")
    norm_msgs: list = []
    if messages is None:
        _err(errors, ["messages"], "field required")
    elif not isinstance(messages, list):
        _err(errors, ["messages"], f"must be an array, got {_type_name(messages)}")
    elif not messages:
        _err(errors, ["messages"], "must contain at least one message")
    else:
        for i, msg in enumerate(messages):
            loc = ["messages", i]
            if not isinstance(msg, dict):
                _err(errors, loc, f"must be an object, got {_type_name(msg)}")
                continue
            role = msg.get("role")
            if role is None:
                _err(errors, loc + ["role"], "field required")
            elif not isinstance(role, str) or not role.strip():
                _err(errors, loc + ["role"], "must be a non-empty string")
            content = msg.get("content")
            if content is None:
                _err(errors, loc + ["content"], "field required")
            elif isinstance(content, str):
                if not content.strip():
                    _err(errors, loc + ["content"], "must be a non-empty string")
            elif isinstance(content, list):
                if not flatten_content(content).strip():
                    _err(errors, loc + ["content"], "must contain non-empty text")
            else:
                _err(errors, loc + ["content"], f"must be a string, got {_type_name(content)}")
            ts = None
            if msg.get("timestamp") is not None:
                ts = coerce_timestamp(msg["timestamp"], loc + ["timestamp"], errors)
            norm_msgs.append({"role": role, "content": content, "timestamp": ts})

    extra: dict = {}
    for field in _ADD_EXTRA_STR_FIELDS:
        v = body.get(field)
        if v is not None and not isinstance(v, str):
            _err(errors, [field], f"must be a string, got {_type_name(v)}")
        else:
            extra[field] = v
    for field in _ADD_EXTRA_BOOL_FIELDS:
        extra[field] = _require_bool(body, field, errors)

    if errors:
        raise ContractError(422, "invalid add request", errors=errors)
    return {
        "request_id": request_id,
        "user_id": user_id,
        "session_id": session_id,
        "messages": norm_msgs,
        "project": extra["project"] or "aml",
        "cwd": extra["cwd"] or "",
        "agent": extra["agent"] or "aml",
        "parent_snapshot": extra["parent_snapshot"],
        "extract_memory": True if extra["extract_memory"] is None else extra["extract_memory"],
        "redact": extra["redact"],
    }


def validate_search_request(body: dict) -> dict:
    """校验 Search 请求 (官方同步契约)。top_k 必填且 ≥1; 大于官方上限时收敛到 1000。"""
    if not isinstance(body, dict):
        raise ContractError(400, "request body must be a JSON object")
    errors: list = []
    query = _require_str(body, "query", errors)
    user_id = _require_id(body, "user_id", errors)

    top_k = None
    if body.get("top_k") is None:
        _err(errors, ["top_k"], "field required")
    elif isinstance(body["top_k"], bool):
        _err(errors, ["top_k"], "must be an integer, got boolean")
    elif isinstance(body["top_k"], int):
        top_k = body["top_k"]
    elif isinstance(body["top_k"], float) and body["top_k"].is_integer():
        top_k = int(body["top_k"])
    else:
        _err(errors, ["top_k"], f"must be an integer, got {_type_name(body['top_k'])}")
    if top_k is not None and top_k < 1:
        _err(errors, ["top_k"], f"must be >= 1, got {top_k}")
        top_k = None
    if top_k is not None:
        top_k = min(top_k, MAX_TOP_K)

    options = body.get("options")
    if options is not None:
        if not isinstance(options, list) or any(not isinstance(o, str) for o in options):
            _err(errors, ["options"], "must be an array of strings")

    for field in ("include_memories", "include_history"):
        _require_bool(body, field, errors)
    strategy = body.get("strategy")
    if strategy is not None and (not isinstance(strategy, str) or strategy.strip().lower() not in SEARCH_STRATEGIES):
        _err(errors, ["strategy"], f"must be one of {', '.join(SEARCH_STRATEGIES)}, got {_type_name(strategy)}")
        strategy = None
    elif strategy is not None:
        strategy = strategy.strip().lower()
    budget = body.get("budget_tokens")
    if budget is not None:
        if isinstance(budget, bool) or not isinstance(budget, (int, str)):
            _err(errors, ["budget_tokens"], f"must be an integer, got {_type_name(budget)}")
        elif isinstance(budget, str):
            s = budget.strip()
            digits = s[1:] if s.startswith(("+", "-")) else s
            if not digits or not (digits.isascii() and digits.isdigit()):
                _err(errors, ["budget_tokens"], f"must be an integer, got invalid string {budget!r}")

    if errors:
        raise ContractError(422, "invalid search request", errors=errors)
    return {
        "query": query,
        "user_id": user_id,
        "top_k": top_k,
        "options": options,
        "budget_tokens": body.get("budget_tokens"),
        "include_memories": body.get("include_memories") if isinstance(body.get("include_memories"), bool) else True,
        "include_history": body.get("include_history") if isinstance(body.get("include_history"), bool) else False,
        "strategy": strategy,
    }


# ================================================================ 响应映射

def add_response(internal: dict, request: dict) -> dict:
    """Add 内部结果 → 官方响应: success + 三个 ID 原样回显 (另带少量向后兼容附加字段)。"""
    return {
        "success": True,
        "request_id": request["request_id"],
        "user_id": request["user_id"],
        "session_id": request["session_id"],
        "snapshot_id": internal.get("snapshot_id"),
        "blocks": internal.get("blocks"),
        "memories_extracted": internal.get("memories_extracted"),
        "idempotent_replay": bool(internal.get("idempotent_replay")),
    }


def search_response(internal: dict) -> dict:
    """Search 内部结果 → 官方响应 {"data": [...]}。

    官方校验: data 必须是数组; 任一条目缺 id / content 即整阶段失败 → 空 content 条目绝不下发。
    附加字段 (query/total/trimmed 与条目内的 source/sid/metadata) 供既有内部调用方与调试使用,
    官方只读取 id/content/score/created_at。
    """
    data: list = []
    for item in internal.get("results") or []:
        content = item.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        eid = item.get("id")
        if not isinstance(eid, str) or not eid:
            continue
        entry = {"id": eid, "content": content, "score": round(_finite_score(item.get("score")), 6)}
        created = item.get("created_at")
        if created:
            entry["created_at"] = created
        for key in ("source", "sid", "metadata"):
            if key in item:
                entry[key] = item[key]
        data.append(entry)
    out = {
        "data": data,
        "query": internal.get("query", ""),
        "total": len(data),
        "trimmed": bool(internal.get("trimmed")),
    }
    # 证据路径开启了弃答 (observe / on) 时, 把置信度与弃答原因附在响应里 (非官方字段, 供调用方与评测分析)
    extra = internal.get("evidence")
    if isinstance(extra, dict) and "confidence" in extra:
        out["evidence"] = {k: extra[k] for k in ("confidence", "abstained", "abstain_reason", "abstain_features",
                                                 "abstain_thresholds") if k in extra}
    return out


# ================================================================ 官方口径复核 (测试 / 自检)

def check_add_response(obj, request: dict) -> list[str]:
    """按官方验收口径检查 Add 响应, 返回违规说明 (空列表 = 合规)。"""
    bad: list[str] = []
    if not isinstance(obj, dict):
        return ["response is not a JSON object"]
    if obj.get("success") is not True:
        bad.append("success must be the boolean true")
    for key in ("request_id", "user_id", "session_id"):
        if key in request and obj.get(key) != request[key]:
            bad.append(f"{key} must match the request byte for byte")
    return bad


def check_search_response(obj, top_k: int | None = None) -> list[str]:
    """按官方验收口径检查 Search 响应, 返回违规说明 (空列表 = 合规)。"""
    if not isinstance(obj, dict):
        return ["response is not a JSON object"]
    bad: list[str] = []
    data = obj.get("data")
    if not isinstance(data, list):
        return ["data must be an array"]
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            bad.append(f"data[{i}] is not an object")
            continue
        eid = item.get("id")
        if not isinstance(eid, str) or not eid:
            bad.append(f"data[{i}].id must be a non-empty string")
        content = item.get("content")
        if not isinstance(content, str) or not content:
            bad.append(f"data[{i}].content must be a non-empty string")
        score = item.get("score")
        if score is not None and (isinstance(score, bool) or not isinstance(score, (int, float))):
            bad.append(f"data[{i}].score must be a number")
    if top_k is not None and len(data) > top_k:
        bad.append(f"returned {len(data)} items, more than top_k={top_k}")
    ids = [item.get("id") for item in data if isinstance(item, dict)]
    if len(ids) != len(set(ids)):
        bad.append("data contains duplicate ids")
    return bad


# ================================================================ HTTP 原语

DRAIN_CAP_BYTES = 256 * 1024 * 1024  # 超限请求体最多读取丢弃的字节数
DRAIN_IDLE_TIMEOUT = 2.0            # 排空时的空闲超时 (秒): 对端停发即放弃, 不让超限请求拖住线程


def _drain(handler, n: int) -> bool:
    """读取并丢弃 n 字节 (封顶 DRAIN_CAP_BYTES)。返回是否已完整排空。

    只在"对端持续发送"时继续读 (空闲超过 DRAIN_IDLE_TIMEOUT 即放弃): 客户端通常先把请求体发完
    才读响应, 排空后它才能稳定读到 413; 而声明了长度却停发的客户端不会拖住工作线程。
    """
    remaining = min(max(int(n), 0), DRAIN_CAP_BYTES)
    conn = handler.connection
    try:
        previous = conn.gettimeout()
        conn.settimeout(DRAIN_IDLE_TIMEOUT)
    except OSError:
        previous = None
    drained_all = False
    try:
        while remaining > 0:
            try:
                chunk = handler.rfile.read(min(remaining, 1 << 20))
            except (TimeoutError, socket.timeout, OSError):
                break
            if not chunk:
                drained_all = True  # 对端已关闭: 连接上不再有未读数据
                break
            remaining -= len(chunk)
        else:
            drained_all = True
    finally:
        try:
            conn.settimeout(previous)
        except OSError:
            pass
    return drained_all


def lingering_close(handler, max_wait: float = 2.0) -> None:
    """半关闭后排空对端残余发送: 带未读数据直接 close 在 Windows 上会发 RST, 客户端读不到错误响应。

    直接读裸 socket (不经 rfile 缓冲): 排空超时后 rfile 已不可用, 且 RST 只取决于内核接收缓冲区。
    """
    conn = handler.connection
    try:
        conn.shutdown(socket.SHUT_WR)
        conn.settimeout(0.25)
        deadline = time.monotonic() + max_wait
        while time.monotonic() < deadline:
            try:
                if not conn.recv(65536):
                    break
            except (TimeoutError, socket.timeout):
                continue
            except OSError:
                break
    except OSError:
        pass


def read_json_body(handler, max_bytes: int) -> tuple[dict | None, int, str]:
    """读取并解析 JSON 对象请求体 (Content-Length 或 chunked)。

    返回 (body, status, reason): 成功时 body 为 dict (空请求体按 {} 处理, 交给字段校验报 422);
    失败时 body=None, status ∈ {400, 408, 413}, reason 为可直接下发的错误说明。
    超限请求先排空请求体再报 413 (排不空时置 handler._aml_undrained, 由调用方半关闭排空) —
    带未读数据关闭连接会让客户端收到连接重置而非 413。
    """
    handler._aml_undrained = False
    handler._aml_bytes_read = 0
    try:
        te = (handler.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te:
            chunks: list = []
            total = 0
            while True:
                size_line = handler.rfile.readline(128)
                if not size_line:
                    return None, 400, "invalid chunked body: truncated size line"
                size_bytes = size_line.split(b";", 1)[0].strip()
                if not size_bytes or any(b not in b"0123456789abcdefABCDEF" for b in size_bytes):
                    return None, 400, "invalid chunked body: invalid chunk size"
                size = int(size_bytes, 16)
                if size < 0:
                    return None, 400, "invalid chunked body: negative chunk size"
                if size == 0:
                    while True:  # trailer 部分, 空行结束
                        trailer = handler.rfile.readline(65536)
                        if trailer in (b"\r\n", b"\n", b""):
                            break
                    break
                total += size
                if total > max_bytes:
                    handler._aml_undrained = True
                    return None, 413, f"payload too large (max {max_bytes} bytes)"
                data = handler.rfile.read(size)
                if len(data) != size:
                    return None, 400, "invalid chunked body: truncated chunk"
                chunks.append(data)
                handler.rfile.read(2)  # 块尾 CRLF
            raw = b"".join(chunks)
        else:
            raw_len = handler.headers.get("Content-Length")
            if raw_len is None or raw_len == "":
                length = 0
            else:
                try:
                    length = int(raw_len)
                except ValueError:
                    return None, 400, "invalid Content-Length"
                if length < 0:
                    return None, 400, "invalid Content-Length"
                if length > max_bytes:
                    handler._aml_undrained = not _drain(handler, length)
                    return None, 413, f"payload too large (max {max_bytes} bytes)"
            if length > 0:
                raw = handler.rfile.read(length)
                if len(raw) < length:
                    return None, 400, "invalid request body: truncated body"
            else:
                raw = b""
    except (TimeoutError, socket.timeout):
        return None, 408, "request body read timed out"
    except (ValueError, OSError):
        return None, 400, "invalid request body"
    handler._aml_bytes_read = len(raw)
    if not raw:
        return {}, 200, ""
    try:
        body = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None, 400, "request body must be a JSON object: invalid JSON"
    if not isinstance(body, dict):
        return None, 400, "request body must be a JSON object"
    return body, 200, ""


def check_auth(headers, token) -> bool:
    """官方三种鉴权方式: Authorization: Token <k> / Bearer <k> / X-Api-Key: <k> (常量时间比较)。

    未配置 token 时放行 (仅限本地 smoke; 正式部署必须配置 token)。
    """
    if not token:
        return True
    want = str(token).encode("utf-8")
    auth = headers.get("Authorization") or ""
    scheme, _, cred = auth.partition(" ")
    cred = cred.strip()
    if scheme.lower() in ("token", "bearer") and cred:
        if hmac.compare_digest(cred.encode("utf-8"), want):
            return True
    api_key = (headers.get("X-Api-Key") or "").strip()
    if api_key and hmac.compare_digest(api_key.encode("utf-8"), want):
        return True
    return False


def send_json(handler, status: int, obj: dict, *, close: bool = False) -> None:
    """发送 JSON 响应 (HTTP/1.1 keep-alive 靠 Content-Length 保证); close=True 时带 Connection: close。"""
    body = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("X-Content-Type-Options", "nosniff")
    if close or getattr(handler, "close_connection", False):
        handler.send_header("Connection", "close")
        handler.close_connection = True
    handler.end_headers()
    handler.wfile.write(body)


def request_path(raw_path: str) -> str:
    """去掉查询串与 fragment, 只保留路径部分 (/add?x=1 → /add)。"""
    try:
        return urlsplit(raw_path).path or "/"
    except ValueError:
        return raw_path or "/"
