"""AML 官方契约端到端测试 — 真实启动隔离的本地 HTTP 服务, 只按官方验收口径断言。

不依赖内部返回结构: 所有成功响应都用 aml_protocol.check_add_response / check_search_response
(与官方 "格式错误立即终止" 规则同口径) 复核。覆盖:
正常 Add / Search、空检索、即时可见、必填缺失、非法类型、多用户隔离、跨会话检索、
重复请求、冲突请求、并发请求、重启恢复、鉴权、超长代码消息、top_k 边界、稳定证据 ID、
两个 HTTP 入口 (独立 cv-aml 与 cv serve 的 /aml/add、/aml/search) 响应一致性。

契约依据: https://agentmemoryleaderboard.ai/api-guide (同步 Add / Search, 2026-12-20 核对)。
所有服务都跑在临时 Vault + 回环随机端口上, 不接触任何真实 Vault。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import re
import sys
import threading
import time

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import aml_adapter  # noqa: E402
import aml_protocol as proto  # noqa: E402

T0 = 1704067200000  # 2024-01-01T00:00:00Z
MIN = 60 * 1000
ISO_Z = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


# ================================================================ 测试基础设施

class Client:
    """真实 HTTP 客户端: 每次请求新建连接, 只走 socket (不依赖任何内部 Python API)。"""

    def __init__(self, port: int, base_headers: dict | None = None):
        self.port = port
        self.base = dict(base_headers or {})

    def request(self, method: str, path: str, body=None, headers: dict | None = None, raw: bytes | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        try:
            hdrs = {**self.base, **(headers or {})}
            payload = raw
            if payload is None and body is not None:
                payload = json.dumps(body).encode("utf-8")
            if payload is not None and not any(k.lower() == "content-type" for k in hdrs):
                hdrs["Content-Type"] = "application/json"
            conn.request(method, path, body=payload, headers=hdrs)
            resp = conn.getresponse()
            data = resp.read()
            ctype = resp.getheader("Content-Type") or ""
            parsed = json.loads(data.decode("utf-8")) if data and "json" in ctype else None
            return resp.status, parsed, ctype
        finally:
            conn.close()

    def add(self, body, **kw):
        return self.request("POST", "/add", body, **kw)[:2]

    def search(self, body, **kw):
        return self.request("POST", "/search", body, **kw)[:2]


class AmlServer:
    """独立 cv-aml 服务: 真实 socket + 随机回环端口 + 指定 Vault 目录。"""

    def __init__(self, vault: Path, token: str | None = None, **kw):
        self.vault = Path(vault)
        self.token = token
        self.kw = kw
        self.port = None
        self._srv = None
        self._th = None

    def start(self):
        srv, _svc = aml_adapter.build_aml_server(self.vault, "127.0.0.1", 0, self.token, **self.kw)
        self._srv = srv
        self.port = srv.server_address[1]
        self._th = threading.Thread(target=srv.serve_forever, daemon=True)
        self._th.start()
        return self

    def stop(self):
        if self._srv is not None:
            self._srv.shutdown()
            self._srv.server_close()
            self._th.join(timeout=5)
            self._srv = None

    @property
    def client(self) -> Client:
        return Client(self.port)

    def snapshot_count(self) -> int:
        return sum(1 for _ in self.vault.glob("tenants/*/snapshots/cv_*.json"))


@pytest.fixture
def aml(tmp_path):
    srv = AmlServer(tmp_path / "vault").start()
    try:
        yield srv
    finally:
        srv.stop()


class MountedServe:
    """cv serve 挂载入口: 真实 build_vault_server (临时 Vault, 随机端口, 控制台 token 鉴权)。"""

    def __init__(self, vault: Path):
        from cv_server import build_vault_server
        self.srv, self.idx = build_vault_server(vault, 0, token="vault-token")

    def start(self):
        self._th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self._th.start()
        self.client = Client(self.srv.server_address[1], {"X-Vault-Token": "vault-token"})
        self.anon = Client(self.srv.server_address[1])
        return self

    def call(self, kind, body):
        status, payload, _ = self.client.request("POST", f"/aml/{kind}", body)
        return status, payload

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.idx._close()
        self._th.join(timeout=5)


def add_body(request_id, user_id="eval:run1:user1", session_id="eval:run1:session1",
             messages=None, **extra):
    body = {
        "request_id": request_id,
        "user_id": user_id,
        "session_id": session_id,
        "messages": messages if messages is not None else [
            {"role": "user", "timestamp": T0, "content": "The parser fails on escaped paths."},
        ],
    }
    body.update(extra)
    return body


def search_body(query, user_id="eval:run1:user1", top_k=100, **extra):
    body = {"query": query, "user_id": user_id, "top_k": top_k}
    body.update(extra)
    return body


def data_text(payload) -> str:
    return "\n".join(item.get("content", "") for item in payload.get("data", []))


def copy(body):
    return json.loads(json.dumps(body))


# ================================================================ 1 / 2. 正常 Add 与 Search

def test_add_returns_official_success_and_echoes_ids_exactly(aml):
    req = add_body("eval:run_abc123:locomo_refined:conv-0:chunk-0",
                   user_id="eval:run_abc123:locomo:conv-0",
                   session_id="eval:run_abc123:sample:0")
    status, data = aml.client.add(req)
    assert status == 200
    assert data["success"] is True
    assert data["request_id"] == "eval:run_abc123:locomo_refined:conv-0:chunk-0"
    assert data["user_id"] == "eval:run_abc123:locomo:conv-0"
    assert data["session_id"] == "eval:run_abc123:sample:0"
    assert proto.check_add_response(data, req) == []


def test_add_echoes_ids_byte_for_byte_even_with_odd_characters(aml):
    for odd in ("  padded-id  ", "id/with:colons#and?query=1", "中文-请求-①", "x" * 600):
        req = add_body(odd, user_id=odd + "/u", session_id=odd + "/s")
        status, data = aml.client.add(req)
        assert status == 200, odd
        assert proto.check_add_response(data, req) == []
        assert data["request_id"] == odd and data["user_id"] == odd + "/u"


def test_search_returns_data_array_ranked_by_relevance(aml):
    c = aml.client
    for i, text in enumerate([
        "Decision: the retry queue uses exponential backoff with jitter for webhook delivery.",
        "Decision: the invoice exporter writes CSV with a BOM so Excel opens UTF-8 correctly.",
        "Decision: the image thumbnails are generated lazily by a background worker pool.",
    ]):
        assert c.add(add_body(f"req-{i}", session_id=f"s-{i}", messages=[
            {"role": "assistant", "timestamp": T0 + i * MIN, "content": text}]))[0] == 200
    req = search_body("How does the retry queue handle webhook delivery backoff?")
    status, data = c.search(req)
    assert status == 200
    assert isinstance(data, dict) and isinstance(data["data"], list)
    assert proto.check_search_response(data, top_k=100) == []
    assert data["data"], "must return results for a matching query"
    top = data["data"][0]
    assert set(top) >= {"id", "content", "score", "created_at"}
    assert "exponential backoff" in top["content"]
    scores = [item["score"] for item in data["data"]]
    assert scores == sorted(scores, reverse=True), "data must be ordered most relevant first"
    assert top["created_at"] == "2024-01-01T00:00:00Z", "created_at traces back to the source timestamp"


def test_search_accepts_optional_options_field(aml):
    c = aml.client
    assert c.add(add_body("req-opt", messages=[
        {"role": "assistant", "content": "The nightly reconciliation job runs in the UTC+8 billing window."}]))[0] == 200
    status, data = c.search(search_body("When does the nightly reconciliation job run?",
                                         options=["A. UTC+8 billing window", "B. UTC midnight"]))
    assert status == 200
    assert proto.check_search_response(data, top_k=100) == []
    assert "reconciliation" in data["data"][0]["content"]


# ================================================================ 3 / 4. 空检索与即时可见

def test_search_with_no_memory_returns_empty_data_array(aml):
    status, data = aml.client.search(search_body("anything about the parser?", user_id="eval:run1:nobody"))
    assert status == 200
    assert isinstance(data, dict) and data["data"] == []
    assert proto.check_search_response(data, top_k=100) == []
    assert "items" not in data, "official contract: no items wrapper, data is the array"


def test_search_for_unmatched_query_returns_empty_data_array(aml):
    c = aml.client
    assert c.add(add_body("req-empty"))[0] == 200
    status, data = c.search(search_body("zzzqxu unknowable gibberish vvvqxz"))
    assert status == 200
    assert data["data"] == []


def test_added_memory_is_searchable_immediately_after_add_returns(aml):
    c = aml.client
    for i in range(5):
        req = add_body(f"req-imm-{i}", session_id=f"s-{i}", messages=[
            {"role": "assistant", "timestamp": T0 + i * MIN,
             "content": f"Root cause {i}: the lease renewal timer used wall-clock time instead of a "
                        f"monotonic clock (marker{i}lease)."}])
        assert c.add(req)[0] == 200
        # Add 返回后立刻检索 (不 sleep): 同步语义要求此刻已可检索
        st, data = c.search(search_body(f"marker{i}lease lease renewal", top_k=5))
        assert st == 200
        assert f"marker{i}lease" in data_text(data)


# ================================================================ 5. 必填字段缺失

@pytest.mark.parametrize("missing", ["request_id", "messages", "user_id", "session_id"])
def test_add_missing_required_field_is_422_with_structured_error(aml, missing):
    body = add_body("req-missing")
    body.pop(missing)
    status, data = aml.client.add(body)
    assert status == 422
    assert data["error"] and data["detail"]["reason"]
    assert [missing] in [e["loc"] for e in data["detail"]["errors"]]


@pytest.mark.parametrize("missing", ["query", "user_id", "top_k"])
def test_search_missing_required_field_is_422(aml, missing):
    body = search_body("parser escaped paths")
    body.pop(missing)
    status, data = aml.client.search(body)
    assert status == 422
    assert [missing] in [e["loc"] for e in data["detail"]["errors"]]


def test_invalid_request_never_creates_tenant_directory(aml):
    bad = add_body("req-bad")
    bad["messages"] = []
    assert aml.client.add(bad)[0] == 422
    assert aml.client.search(search_body(""))[0] == 422
    assert not (aml.vault / "tenants").exists()


# ================================================================ 6. 非法字段类型

@pytest.mark.parametrize("mutate", [
    lambda b: b.update(messages="not a list"),
    lambda b: b.update(messages=[]),
    lambda b: b.update(messages=["not an object"]),
    lambda b: b.update(messages=[{"role": "user"}]),
    lambda b: b.update(messages=[{"role": "user", "content": ""}]),
    lambda b: b.update(messages=[{"role": "user", "content": "   "}]),
    lambda b: b.update(messages=[{"role": "user", "content": 12345}]),
    lambda b: b.update(messages=[{"content": "no role"}]),
    lambda b: b.update(messages=[{"role": "", "content": "blank role"}]),
    lambda b: b.update(messages=[{"role": "user", "content": "ts", "timestamp": "yesterday"}]),
    lambda b: b.update(messages=[{"role": "user", "content": "ts", "timestamp": True}]),
    lambda b: b.update(messages=[{"role": "user", "content": "ts", "timestamp": 1.5}]),
    lambda b: b.update(messages=[{"role": "user", "content": "ts", "timestamp": -1}]),
    lambda b: b.update(user_id=42),
    lambda b: b.update(session_id=["s"]),
    lambda b: b.update(request_id=7),
    lambda b: b.update(extract_memory="yes"),
])
def test_add_invalid_field_types_are_422(aml, mutate):
    body = add_body("req-type")
    mutate(body)
    status, data = aml.client.add(body)
    assert status == 422, data
    assert data["detail"]["errors"]


@pytest.mark.parametrize("top_k", ["100", True, 2.5, 0, -5, None, [100]])
def test_search_invalid_top_k_is_422(aml, top_k):
    status, data = aml.client.search(search_body("parser", top_k=top_k))
    assert status == 422
    assert ["top_k"] in [e["loc"] for e in data["detail"]["errors"]]


@pytest.mark.parametrize("body", [
    {"query": 5, "user_id": "u", "top_k": 10},
    {"query": "", "user_id": "u", "top_k": 10},
    {"query": "   ", "user_id": "u", "top_k": 10},
    {"query": "ok", "user_id": "u", "top_k": 10, "options": "A. not a list"},
    {"query": "ok", "user_id": "u", "top_k": 10, "options": [1, 2]},
    {"query": "ok", "user_id": "u", "top_k": 10, "include_memories": "yes"},
])
def test_search_invalid_field_types_are_422(aml, body):
    status, data = aml.client.search(body)
    assert status == 422
    assert data["detail"]["errors"]


def test_malformed_json_and_non_object_bodies_are_400(aml):
    c = aml.client
    status, data, _ = c.request("POST", "/add", raw=b"{not json")
    assert status == 400 and "JSON object" in data["error"]
    status, data, _ = c.request("POST", "/add", raw=b"[1, 2, 3]")
    assert status == 400 and "JSON object" in data["error"]
    status, data, _ = c.request("POST", "/search", raw=b'"a string"')
    assert status == 400 and "JSON object" in data["error"]


def test_unknown_route_is_404_without_creating_tenant(aml):
    status, _, _ = aml.client.request("POST", "/not-found", {"user_id": "ghost"})
    assert status == 404
    assert not (aml.vault / "tenants").exists()


# ================================================================ 7 / 8. 多用户隔离与跨会话检索

def test_search_is_isolated_by_exact_user_id(aml):
    c = aml.client
    assert c.add(add_body("req-a", user_id="alice", messages=[
        {"role": "assistant", "content": "Decision: Alice's metrics pipeline stores aggregates in ClickHouse."}]))[0] == 200
    assert c.add(add_body("req-b", user_id="bob", messages=[
        {"role": "assistant", "content": "Decision: Bob's analytics notebooks query DuckDB locally."}]))[0] == 200
    assert c.search(search_body("DuckDB", user_id="alice"))[1]["data"] == []
    assert c.search(search_body("ClickHouse", user_id="bob"))[1]["data"] == []
    assert "ClickHouse" in data_text(c.search(search_body("ClickHouse", user_id="alice"))[1])
    assert "DuckDB" in data_text(c.search(search_body("DuckDB", user_id="bob"))[1])
    # user_id 精确匹配: 大小写 / 首尾空格都是另一个隔离域
    assert c.search(search_body("ClickHouse", user_id="Alice"))[1]["data"] == []
    assert c.search(search_body("ClickHouse", user_id="alice "))[1]["data"] == []


def test_same_request_id_under_different_users_is_independent(aml):
    c = aml.client
    body = add_body("shared-req", messages=[{"role": "user", "content": "shared request id across users"}])
    assert c.add({**body, "user_id": "u1"})[0] == 200
    assert c.add({**body, "user_id": "u2"})[0] == 200
    other = add_body("shared-req", messages=[{"role": "user", "content": "different payload for u1 only"}])
    assert c.add({**other, "user_id": "u1"})[0] == 409     # u1 已有同 id 不同 payload
    assert c.add({**other, "user_id": "u3"})[0] == 200     # u3 的命名空间独立


def test_search_spans_sessions_and_session_id_is_not_a_filter(aml):
    c = aml.client
    assert c.add(add_body("req-s1", session_id="eval:run1:session1", messages=[
        {"role": "user", "timestamp": T0, "content": "The path parser fails on escaped Windows paths in the sandbox."},
        {"role": "assistant", "timestamp": T0 + MIN,
         "content": "Root cause: Path.resolve() follows symlinks before the sandbox containment check."},
    ]))[0] == 200
    assert c.add(add_body("req-s2", session_id="eval:run1:session2", messages=[
        {"role": "assistant", "timestamp": T0 + 10 * MIN,
         "content": "Verified fix: compare os.path.realpath() output against the sandbox root before reading."},
    ]))[0] == 200
    status, data = c.search(search_body("How was the escaped path parser failure in the sandbox fixed?"))
    assert status == 200
    text = data_text(data).lower()
    assert "symlinks" in text and "realpath()" in text, "evidence from both sessions must be reachable"
    assert len({item["sid"] for item in data["data"]}) == 2


# ================================================================ 9 / 10. 重复请求与冲突请求

def test_same_request_id_and_payload_replays_idempotently(aml):
    c = aml.client
    body = add_body("eval:run1:chunk-0", messages=[
        {"role": "user", "timestamp": T0, "content": "The parser fails on escaped paths."},
        {"role": "assistant", "timestamp": T0 + MIN, "content": "Fix: decode path segments before the sandbox check."},
    ])
    st1, first = c.add(body)
    st2, replay = c.add(copy(body))
    assert st1 == st2 == 200
    assert proto.check_add_response(first, body) == [] and proto.check_add_response(replay, body) == []
    assert first["idempotent_replay"] is False and replay["idempotent_replay"] is True
    assert replay["snapshot_id"] == first["snapshot_id"]
    assert aml.snapshot_count() == 1, "replay must not create a second snapshot"
    ids_1 = [i["id"] for i in c.search(search_body("escaped paths sandbox check"))[1]["data"]]
    ids_2 = [i["id"] for i in c.search(search_body("escaped paths sandbox check"))[1]["data"]]
    assert ids_1 and ids_1 == ids_2


def test_same_request_id_with_different_payload_is_409(aml):
    c = aml.client
    original = add_body("eval:run1:chunk-1", messages=[{"role": "user", "content": "original payload"}])
    assert c.add(original)[0] == 200
    variants = [
        {**original, "messages": [{"role": "user", "content": "different payload"}]},
        {**original, "session_id": "eval:run1:other-session"},
        {**original, "messages": [{"role": "user", "content": "original payload", "timestamp": T0}]},
    ]
    for variant in variants:
        status, data = c.add(variant)
        assert status == 409, variant
        assert "冲突" in data["detail"]["reason"] and data["error"]
    assert aml.snapshot_count() == 1
    # 冲突请求不影响原数据, 也不阻塞其它 request_id 写入"冲突内容"
    assert c.add(add_body("eval:run1:chunk-2", messages=[{"role": "user", "content": "different payload"}]))[0] == 200


# ================================================================ 11. 并发请求

def test_concurrent_distinct_adds_are_all_consistent(aml):
    c = aml.client

    def worker(i):
        return c.add(add_body(f"req-conc-{i}", session_id=f"s-conc-{i}", messages=[
            {"role": "assistant", "content": f"Finding {i}: the shard compactor{i}marker skips locked ranges."}]))[0]

    with ThreadPoolExecutor(max_workers=12) as pool:
        statuses = list(pool.map(worker, range(24)))
    assert statuses == [200] * 24
    assert aml.snapshot_count() == 24
    for i in range(24):
        data = c.search(search_body(f"compactor{i}marker locked ranges", top_k=5))[1]
        assert f"compactor{i}marker" in data_text(data)


def test_concurrent_identical_requests_create_exactly_one_snapshot(aml):
    c = aml.client
    body = add_body("req-race-same", messages=[{"role": "user", "content": "identical concurrent payload racetoken"}])
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: c.add(copy(body)), range(8)))
    assert [s for s, _ in results] == [200] * 8
    for _, payload in results:
        assert proto.check_add_response(payload, body) == []
    assert sum(1 for _, p in results if p["idempotent_replay"]) == 7
    assert len({p["snapshot_id"] for _, p in results}) == 1
    assert aml.snapshot_count() == 1


def test_concurrent_conflicting_requests_admit_exactly_one(aml):
    c = aml.client
    base = add_body("req-race-conflict")

    def worker(i):
        return c.add({**base, "messages": [{"role": "user", "content": f"conflicting concurrent payload #{i}"}]})[0]

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(worker, range(8)))
    assert statuses.count(200) == 1 and statuses.count(409) == 7
    assert aml.snapshot_count() == 1


def test_concurrent_adds_and_searches_on_same_tenant_stay_consistent(aml):
    c = aml.client

    def writer(i):
        status, payload = c.add(add_body(f"req-mix-{i}", session_id=f"s-mix-{i}", messages=[
            {"role": "assistant", "content": f"mixmarker{i} the connection pool drains before the worker exits."}]))
        assert status == 200 and payload["success"] is True

    def reader(_):
        for _ in range(5):
            status, data = c.search(search_body("connection pool drains worker exits", top_k=10))
            assert status == 200 and proto.check_search_response(data, top_k=10) == []

    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = [pool.submit(writer, i) for i in range(16)] + [pool.submit(reader, i) for i in range(6)]
        for f in futures:
            f.result()
    assert aml.snapshot_count() == 16


# ================================================================ 12. 重启恢复

def test_restart_preserves_idempotency_conflict_detection_and_stable_ids(tmp_path):
    vault = tmp_path / "vault"
    srv = AmlServer(vault).start()
    body = add_body("eval:restart:chunk-0", messages=[
        {"role": "user", "timestamp": T0, "content": "The parser fails on escaped paths."},
        {"role": "assistant", "timestamp": T0 + MIN,
         "content": "Fix: decode path segments before the sandbox check (restarttoken)."},
    ])
    assert srv.client.add(body)[0] == 200
    before = srv.client.search(search_body("escaped paths sandbox check restarttoken"))
    srv.stop()

    srv = AmlServer(vault).start()
    try:
        c = srv.client
        status, replay = c.add(copy(body))
        assert status == 200 and replay["idempotent_replay"] is True
        assert proto.check_add_response(replay, body) == []
        status, _ = c.add({**body, "messages": [{"role": "user", "content": "changed after restart"}]})
        assert status == 409
        after = c.search(search_body("escaped paths sandbox check restarttoken"))
        assert after[0] == 200
        assert [i["id"] for i in after[1]["data"]] == [i["id"] for i in before[1]["data"]]
        assert [i["created_at"] for i in after[1]["data"]] == [i["created_at"] for i in before[1]["data"]]
    finally:
        srv.stop()


# ================================================================ 13. 鉴权

def test_health_is_public_and_add_search_accept_token_bearer_and_api_key(tmp_path):
    srv = AmlServer(tmp_path / "vault", token="s3cret-key").start()
    try:
        c = srv.client
        assert c.request("GET", "/health")[0] == 200
        assert c.request("HEAD", "/health")[0] == 200
        body = add_body("req-auth", messages=[{"role": "user", "content": "authenticated payload authtoken"}])
        q = search_body("authtoken")
        for method, req in (("add", body), ("search", q)):
            call = getattr(c, method)
            assert call(req)[0] == 401, "no credentials → 401"
            status, data = call(req, headers={"Authorization": "Bearer wrong"})
            assert status == 401 and "s3cret-key" not in json.dumps(data)
            assert call(req, headers={"Authorization": "Token s3cret-key"})[0] == 200
            assert call(req, headers={"Authorization": "Bearer s3cret-key"})[0] == 200
            assert call(req, headers={"X-Api-Key": "s3cret-key"})[0] == 200
            assert call(req, headers={"x-api-key": "s3cret-key"})[0] == 200
        assert c.request("GET", "/health")[0] == 200, "health stays unauthenticated"
    finally:
        srv.stop()


def test_unauthorized_request_creates_no_tenant(tmp_path):
    srv = AmlServer(tmp_path / "vault", token="s3cret-key").start()
    try:
        assert srv.client.add(add_body("req-noauth"))[0] == 401
        assert not (srv.vault / "tenants").exists()
    finally:
        srv.stop()


# ================================================================ 14. 超长代码消息

def _code_blob(target_bytes: int) -> str:
    """生成指定字节数的类代码长消息 (首行带可检索标记)。"""
    head = "// LONGCODEMARKER: escaped path decoder used by the sandbox CLI\n"
    line = "// module {i}: export function parseEscapedPath_{i}(input) {{ return input.replace(/\\\\\\\\/g, '/'); }}\n"
    parts, size, i = [head], len(head), 0
    while size < target_bytes:
        s = line.format(i=i)
        parts.append(s)
        size += len(s)
        i += 1
    return "".join(parts)


def test_multi_megabyte_code_message_is_accepted_and_searchable(tmp_path):
    srv = AmlServer(tmp_path / "vault").start()
    try:
        blob = _code_blob(3 * 1024 * 1024)
        assert len(blob.encode("utf-8")) >= 3 * 1024 * 1024
        t0 = time.perf_counter()
        status, data = srv.client.add(add_body("req-long", messages=[
            {"role": "assistant", "timestamp": T0, "content": blob}]))
        assert status == 200, data
        assert data["success"] is True and data["request_id"] == "req-long"
        assert time.perf_counter() - t0 < 90
        st, found = srv.client.search(search_body("LONGCODEMARKER sandbox CLI", top_k=5))
        assert st == 200 and proto.check_search_response(found, top_k=5) == []
        assert "LONGCODEMARKER" in data_text(found)
    finally:
        srv.stop()


def test_body_over_configured_limit_is_413_and_service_keeps_working(tmp_path):
    srv = AmlServer(tmp_path / "vault", max_body_mb=1).start()
    try:
        big = add_body("req-big", messages=[{"role": "user", "content": "x" * 1_200_000}])
        status, data = srv.client.add(big)
        assert status == 413 and "payload too large" in data["error"]
        assert srv.client.add(add_body("req-small", messages=[
            {"role": "user", "content": "still alive after 413 (smalltoken)"}]))[0] == 200
        assert "smalltoken" in data_text(srv.client.search(search_body("smalltoken"))[1])
        # 声明超限 Content-Length 但不真正发送 body: 同样 413 (不为超限请求读包)
        conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
        try:
            conn.putrequest("POST", "/add")
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(2 * 1024 * 1024))
            conn.endheaders()
            assert conn.getresponse().status == 413
        finally:
            conn.close()
    finally:
        srv.stop()


def test_chunked_transfer_encoding_is_accepted(aml):
    body = json.dumps(add_body("req-chunked", messages=[
        {"role": "user", "content": "chunked upload chunkedtoken payload"}])).encode("utf-8")
    half = len(body) // 2
    stream = b"%x\r\n%s\r\n%x\r\n%s\r\n0\r\n\r\n" % (half, body[:half], len(body) - half, body[half:])
    conn = http.client.HTTPConnection("127.0.0.1", aml.port, timeout=10)
    try:
        conn.putrequest("POST", "/add")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Transfer-Encoding", "chunked")
        conn.endheaders(stream)
        resp = conn.getresponse()
        status, data = resp.status, json.loads(resp.read())
    finally:
        conn.close()
    assert status == 200 and proto.check_add_response(data, add_body("req-chunked")) == []
    assert "chunkedtoken" in data_text(aml.client.search(search_body("chunkedtoken"))[1])


# ================================================================ 15 / 16. top_k 边界与稳定证据 ID

def test_top_k_bounds_are_respected(aml):
    c = aml.client
    for i in range(6):
        assert c.add(add_body(f"req-k-{i}", session_id=f"s-k-{i}", messages=[
            {"role": "assistant", "content": f"Decision {i}: the rate limiter keeps a sliding window of quota tokens."}]))[0] == 200
    for top_k, ceiling in ((1, 1), (3, 3), (100, 100), (1000, 1000), (5000, 1000)):
        status, data = c.search(search_body("rate limiter sliding window quota tokens", top_k=top_k))
        assert status == 200
        assert proto.check_search_response(data, top_k=ceiling) == []
        assert 1 <= len(data["data"]) <= ceiling
    assert len(c.search(search_body("rate limiter sliding window", top_k=1))[1]["data"]) == 1
    assert len(c.search(search_body("rate limiter sliding window", top_k=3))[1]["data"]) == 3


def test_evidence_ids_are_stable_and_unique(aml):
    c = aml.client
    c.add(add_body("req-id-1", session_id="s-id-1", messages=[
        {"role": "user", "timestamp": T0, "content": "The uploader rejects filenames with non-ASCII characters."},
        {"role": "assistant", "timestamp": T0 + MIN,
         "content": "决定：上传器文件名先做 NFKC 归一化再校验，非 ASCII 文件名不再被拒绝。"}]))
    c.add(add_body("req-id-2", session_id="s-id-2", messages=[
        {"role": "assistant", "timestamp": T0 + 5 * MIN,
         "content": "Follow-up: the uploader now logs every rejected filename with its Unicode category."}]))
    first = c.search(search_body("uploader rejected non-ASCII filename"))[1]
    again = c.search(search_body("uploader rejected non-ASCII filename"))[1]
    ids = [item["id"] for item in first["data"]]
    assert ids and all(isinstance(i, str) and i for i in ids)
    assert len(ids) == len(set(ids)), "ids must be unique within one response"
    assert ids == [item["id"] for item in again["data"]], "same evidence, same id on repeat queries"
    assert all(ISO_Z.fullmatch(item["created_at"]) for item in first["data"])


# ================================================================ 17. 两个 HTTP 入口一致性

def _official_view(kind, status, payload):
    """官方只读取的字段: Add = success + 三个 ID; Search = data[].{id,content,score,created_at}。"""
    if status != 200:
        return (status,)
    if kind == "add":
        return (payload["success"], payload["request_id"], payload["user_id"], payload["session_id"])
    return tuple((i["id"], i["content"], i["score"], i["created_at"]) for i in payload["data"])


def _run_scenario(call):
    """同一串请求: 正常 Add ×2 → Search → 缺字段 → 冲突 → 重放。返回官方口径视图序列。"""
    a = add_body("eval:parity:c0", messages=[
        {"role": "user", "timestamp": T0, "content": "The parser fails on escaped paths."},
        {"role": "assistant", "timestamp": T0 + MIN, "content": "Fix: decode path segments before the sandbox check."}])
    b = add_body("eval:parity:c1", messages=[
        {"role": "assistant", "timestamp": T0 + 9 * MIN, "content": "决定：沙箱路径校验统一改用 realpath，escaped path 不再绕过。"}])
    missing = add_body("eval:parity:c2")
    missing.pop("session_id")
    steps = [
        ("add", a), ("add", b),
        ("search", search_body("escaped path sandbox check")),
        ("add", missing),
        ("add", {**b, "messages": [{"role": "user", "content": "conflict"}]}),
        ("add", copy(b)),
    ]
    return [_official_view(kind, *call(kind, body)) for kind, body in steps]


def test_cv_serve_mount_matches_standalone_service(tmp_path):
    standalone = AmlServer(tmp_path / "standalone").start()
    mounted = MountedServe(tmp_path / "mounted").start()
    try:
        standalone_view = _run_scenario(lambda kind, body: getattr(standalone.client, kind)(body))
        mounted_view = _run_scenario(mounted.call)
        assert mounted_view[:2] == [(True, "eval:parity:c0", "eval:run1:user1", "eval:run1:session1"),
                                    (True, "eval:parity:c1", "eval:run1:user1", "eval:run1:session1")]
        assert mounted_view == standalone_view
        assert mounted_view[3] == (422,) and mounted_view[4] == (409,)
        assert isinstance(mounted_view[5][0], bool), "replay still returns the official success body"
        # 两个入口的 200 响应都必须独立通过官方复核
        st, payload = mounted.call("search", search_body("escaped path sandbox check"))
        assert st == 200 and proto.check_search_response(payload, top_k=100) == []
        st, payload = mounted.call("add", add_body("eval:parity:mounted-only"))
        assert st == 200 and proto.check_add_response(payload, add_body("eval:parity:mounted-only")) == []
    finally:
        standalone.stop()
        mounted.stop()


def test_cv_serve_mount_requires_its_own_token_and_never_touches_main_vault(tmp_path):
    mounted = MountedServe(tmp_path / "vault").start()
    try:
        assert mounted.anon.add(add_body("eval:noauth"))[0] == 401
        assert not (tmp_path / "vault" / "tenants").exists()
        # 缺 user_id: 两个入口都拒绝, 不再写入主库 (个人日常 Vault)
        no_uid = {"request_id": "eval:nouid", "session_id": "s", "messages": [{"role": "user", "content": "x"}]}
        assert mounted.call("add", no_uid)[0] == 422
        assert mounted.call("search", {"query": "x", "top_k": 5})[0] == 422
        assert not (tmp_path / "vault" / "tenants").exists()
        assert not list((tmp_path / "vault" / "snapshots").glob("cv_*.json"))
    finally:
        mounted.stop()


# ================================================================ 消息保真 (内部结构补充校验)

def test_add_preserves_message_order_role_and_timestamp(tmp_path):
    srv = AmlServer(tmp_path / "vault").start()
    try:
        messages = [
            {"role": "user", "timestamp": T0, "content": "first message from the user"},
            {"role": "assistant", "timestamp": T0 + MIN, "content": "second message from the assistant"},
            {"role": "tool", "timestamp": T0 + 2 * MIN, "content": "third message is a tool result"},
            {"role": "Assistant", "timestamp": T0 + 3 * MIN, "content": "fourth message keeps its meaning"},
        ]
        status, _ = srv.client.add(add_body("eval:fidelity:c0", messages=messages))
        assert status == 200
        snaps = list((tmp_path / "vault").glob("tenants/*/snapshots/cv_*.json"))
        assert len(snaps) == 1
        env = json.loads(snaps[0].read_text(encoding="utf-8"))
        blocks = env["conversation"]
        assert [b["content"] for b in blocks] == [m["content"] for m in messages], "original order"
        assert [b["role"] for b in blocks] == ["user", "assistant", "tool", "assistant"]
        assert [b["ts"] for b in blocks] == ["2024-01-01T00:00:00Z", "2024-01-01T00:01:00Z",
                                              "2024-01-01T00:02:00Z", "2024-01-01T00:03:00Z"]
        assert env["capture"]["source_session_id"] == "eval:run1:session1"
        # created_at 回溯到消息的来源时间 (而非持久化时间)
        found = srv.client.search(search_body("third message tool result", top_k=5))[1]
        assert found["data"][0]["created_at"] == "2024-01-01T00:02:00Z"
    finally:
        srv.stop()


def test_content_without_text_is_rejected_not_stored_silently(aml):
    status, data = aml.client.add(add_body("req-notext", messages=[
        {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]}]))
    assert status == 422
    assert aml.snapshot_count() == 0


def test_empty_content_items_are_never_returned(aml):
    """官方: 任一条目缺 id / content 即整阶段失败 — 空内容条目必须在边界被丢弃。"""
    c = aml.client
    assert c.add(add_body("req-nonempty", messages=[
        {"role": "user", "content": "Only text evidence with content should ever be returned nonemptytoken"}]))[0] == 200
    for top_k in (1, 5, 100):
        status, data = c.search(search_body("nonemptytoken", top_k=top_k))
        assert status == 200
        assert proto.check_search_response(data, top_k=top_k) == []
        assert all(item["content"].strip() for item in data["data"])


# ================================================================ 协议层单元测试 (不起服务)

class _Headers(dict):
    """大小写不敏感的请求头 (模拟 http.client 的 HTTPMessage 查找语义)。"""

    def get(self, key, default=None):
        for k, v in self.items():
            if k.lower() == key.lower():
                return v
        return default


class TestProtocolValidators:
    def test_valid_add_request_normalizes_fields(self):
        req = proto.validate_add_request(add_body("r1", messages=[
            {"role": "User", "content": "hello", "timestamp": 1704067200123},
            {"role": "assistant", "content": [{"type": "text", "text": "part one"}, " plain"]}]))
        assert req["request_id"] == "r1" and req["user_id"] == "eval:run1:user1"
        assert req["messages"][0]["timestamp"] == 1704067200123
        assert proto.timestamp_ms_to_iso(1704067200123) == "2024-01-01T00:00:00Z"

    def test_add_rejects_non_object_and_collects_all_errors(self):
        with pytest.raises(proto.ContractError) as e:
            proto.validate_add_request(add_body("r1", messages=[{"role": "user"}], user_id=""))
        assert e.value.status == 422
        locs = [x["loc"] for x in e.value.errors]
        assert ["user_id"] in locs and ["messages", "0", "content"] in locs
        assert e.value.body()["detail"]["errors"][0]["loc"] == ["user_id"]
        with pytest.raises(proto.ContractError) as e2:
            proto.validate_add_request([])
        assert e2.value.status == 400

    def test_add_request_id_falls_back_to_idempotency_header(self):
        body = add_body("r1")
        body.pop("request_id")
        headers = {"Idempotency-Key": "from-header"}
        assert proto.validate_add_request(body, headers)["request_id"] == "from-header"
        with pytest.raises(proto.ContractError):
            proto.validate_add_request(body, None)
        with pytest.raises(proto.ContractError):
            proto.validate_add_request(body, {"Idempotency-Key": "   "})

    def test_search_top_k_clamped_to_official_maximum(self):
        assert proto.validate_search_request(search_body("q", top_k=5000))["top_k"] == 1000
        assert proto.validate_search_request(search_body("q", top_k=100.0))["top_k"] == 100
        with pytest.raises(proto.ContractError):
            proto.validate_search_request(search_body("q", top_k=0))

    def test_error_body_and_response_mappers(self):
        body = proto.error_body("boom", errors=[{"loc": ["a", 0], "msg": "bad"}])
        assert body == {"error": "boom", "detail": {"reason": "boom", "errors": [{"loc": ["a", 0], "msg": "bad"}]}}
        res = proto.search_response({"query": "q", "results": [
            {"id": "x:1", "content": "ok", "score": 1.0, "created_at": "2024-01-01T00:00:00Z"},
            {"id": "x:2", "content": "   ", "score": 0.5},
            {"id": "", "content": "no id", "score": 0.5},
        ]})
        assert [i["id"] for i in res["data"]] == ["x:1"] and res["total"] == 1
        out = proto.add_response({"snapshot_id": "cv_1", "blocks": 2, "memories_extracted": 0},
                                 {"request_id": "r", "user_id": "u", "session_id": "s"})
        assert out["success"] is True and out["request_id"] == "r"
        assert out["user_id"] == "u" and out["session_id"] == "s"

    def test_check_functions_report_official_violations(self):
        req = {"request_id": "r", "user_id": "u", "session_id": "s"}
        assert proto.check_add_response({"success": True, **req}, req) == []
        assert proto.check_add_response({"success": 1, **req}, req), "success must be boolean true"
        assert proto.check_add_response({"success": True, **req, "user_id": "other"}, req)
        assert proto.check_search_response({"items": []})
        assert proto.check_search_response({"data": [{"id": "a", "content": "x"}]}, top_k=5) == []
        assert proto.check_search_response({"data": [{"id": "", "content": "x"}]})
        assert proto.check_search_response({"data": [{"id": "a", "content": ""}]})
        assert proto.check_search_response({"data": [{"id": "a", "content": "x", "score": True}]})
        assert proto.check_search_response({"data": [{"id": "a", "content": "x"}] * 2}, top_k=5)
        assert proto.check_search_response({"data": [{"id": "a", "content": "x"}]}, top_k=0)

    def test_check_auth_accepts_three_official_schemes_only(self):
        assert proto.check_auth(_Headers(Authorization="Token k1"), "k1")
        assert proto.check_auth(_Headers(Authorization="Bearer k1"), "k1")
        assert proto.check_auth(_Headers(**{"X-Api-Key": "k1"}), "k1")
        assert proto.check_auth(_Headers(Authorization="Bearer wrong", **{"X-Api-Key": "k1"}), "k1")
        assert proto.check_auth(_Headers(Authorization="Token k1 "), "k1")
        assert not proto.check_auth(_Headers(Authorization="Token k2"), "k1")
        assert not proto.check_auth(_Headers(Authorization="Basic k1"), "k1")
        assert not proto.check_auth(_Headers(Authorization="Token"), "k1")
        assert not proto.check_auth(_Headers(), "k1")
        assert proto.check_auth(_Headers(), ""), "no token configured → auth disabled (smoke only)"

    def test_to_utc_iso_handles_local_offset_z_and_naive(self):
        assert proto.to_utc_iso("2026-12-20T17:21:25+08:00") == "2026-12-20T09:21:25Z"
        assert proto.to_utc_iso("2026-12-01T10:00:00Z") == "2026-12-01T10:00:00Z"
        assert proto.to_utc_iso("2026-12-01T10:00:00") == "2026-12-01T10:00:00Z"
        assert proto.to_utc_iso("") == "" and proto.to_utc_iso(None) == ""
