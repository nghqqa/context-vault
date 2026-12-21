"""第二阶段 AML 检索策略的 HTTP 契约测试 — 真实回环 HTTP, 官方口径复核。

覆盖: 请求级 strategy 字段 (legacy / message / evidence) 与非法值 422; 服务默认策略; 多消息与多会话召回;
证据元数据 (角色 / 块区间 / 来源时间); 预算裁剪后仍满足官方响应约束; 证据 ID 在服务重启与索引重建后不变;
HTTP 服务与 Python API 结果一致; /health 报告生效的检索策略。
全部服务跑在临时 Vault + 回环随机端口上, 不接触任何真实 Vault。
"""
from __future__ import annotations

import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import aml_adapter  # noqa: E402
import aml_protocol as proto  # noqa: E402
import cv_retrieval  # noqa: E402
from test_aml_contract import ISO_Z, MIN, T0, AmlServer, add_body, copy, data_text, search_body  # noqa: E402

QUESTION = "CsvExporter 为什么把空表也写成了 CSV 文件？"
ROOT_CAUSE = "根因是 CsvExporter 在 rows 为空时仍然走 write_header 分支。"
FIX = "修复：CsvExporter.write 在 rows 为空时直接返回。"
VERIFIED = "验证通过：test_export_empty passed。"
QUERY = "CsvExporter 空表 test_export_empty"


def thread_messages() -> list:
    cases = "\n".join(f"case_{i} ok" for i in range(40))
    return [
        {"role": "user", "timestamp": T0, "content": QUESTION},
        {"role": "tool", "timestamp": T0 + MIN, "content": "$ pytest tests/test_export_empty.py -q\n" + cases +
         "\nFAILED tests/test_export_empty.py::test_no_file_for_empty_table - AssertionError"},
        {"role": "assistant", "timestamp": T0 + 2 * MIN, "content": ROOT_CAUSE},
        {"role": "assistant", "timestamp": T0 + 3 * MIN, "content": FIX},
        {"role": "tool", "timestamp": T0 + 4 * MIN, "content": "$ pytest tests/test_export_empty.py -q\n1 passed in 0.03s"},
        {"role": "assistant", "timestamp": T0 + 5 * MIN, "content": VERIFIED},
    ]


def second_session() -> list:
    return [
        {"role": "user", "timestamp": T0 + 60 * MIN, "content": "空表的回归用例要怎么写才稳定？"},
        {"role": "assistant", "timestamp": T0 + 61 * MIN,
         "content": "验证方式：用 test_export_empty 覆盖 rows 为空与只有表头两种情况，并断言输出目录里没有新文件。"},
    ]


def official(payload: dict) -> tuple:
    """官方只读取的字段: data[].{id, content, score, created_at}。"""
    return tuple((i["id"], i["content"], i["score"], i["created_at"]) for i in payload["data"])


@pytest.fixture
def seeded(tmp_path):
    srv = AmlServer(tmp_path / "vault", config={"memory": "off"}).start()
    try:
        c = srv.client
        assert c.add(add_body("req-ev-thread", session_id="s-thread", messages=thread_messages()))[0] == 200
        assert c.add(add_body("req-ev-second", session_id="s-second", messages=second_session()))[0] == 200
        yield srv
    finally:
        srv.stop()


# ================================================================ 1. 请求级策略

def test_search_strategy_field_selects_the_path_and_rejects_unknown_values(seeded):
    c = seeded.client
    legacy = c.search(search_body(QUERY, strategy="legacy"))[1]
    message = c.search(search_body(QUERY, strategy="message"))[1]
    evidence = c.search(search_body(QUERY, strategy="evidence"))[1]
    default = c.search(search_body(QUERY))[1]
    for data in (legacy, message, evidence, default):
        assert proto.check_search_response(data, top_k=100) == []
    # 第一阶段路径: 每个请求只出一条摘录, 命中的是提问本身 — 修复与验证在任何条目里都不可见
    assert QUESTION in data_text(legacy)
    assert FIX not in data_text(legacy) and VERIFIED not in data_text(legacy)
    assert all("context_blocks" not in i["metadata"] for i in legacy["data"])
    # 消息级: 一条消息一条, 每条只有单条消息的正文
    assert all(len(i["metadata"]["blocks"]) == 1 and i["metadata"]["blocks"][0][0] == i["metadata"]["blocks"][0][1]
               for i in message["data"])
    assert any(i["content"] == ROOT_CAUSE for i in message["data"])
    # 证据组装: 提问 + 报错 + 根因 + 修复 + 验证 合并成一条, ID 仍指向命中的那条消息
    top = evidence["data"][0]
    assert top["metadata"]["blocks"] == [[0, 5]] and top["metadata"]["role"] == "user"
    for needle in (QUESTION, ROOT_CAUSE, FIX, VERIFIED):
        assert needle in top["content"]
    assert "空表的回归用例" not in top["content"], "不跨到下一轮提问"
    assert official(default) == official(evidence), "不带 strategy = 服务默认策略 (evidence)"


def test_invalid_strategy_is_422_with_loc(seeded):
    status, body = seeded.client.search(search_body(QUERY, strategy="turbo"))
    assert status == 422 and body["detail"]["errors"][0]["loc"] == ["strategy"]
    status, body = seeded.client.search(search_body(QUERY, strategy=3))
    assert status == 422 and body["detail"]["errors"][0]["loc"] == ["strategy"]
    status, body = seeded.client.search(search_body(QUERY, strategy=" MESSAGE "))
    assert status == 200, "首尾空白与大小写宽松处理"


# ================================================================ 2. 多消息 / 多会话 / 元数据

def test_evidence_spans_messages_and_sessions_with_role_and_time(seeded):
    data = seeded.client.search(search_body(QUERY, top_k=100))[1]
    assert proto.check_search_response(data, top_k=100) == []
    assert len(data["data"]) >= 2
    assert {i["sid"] for i in data["data"]}.__len__() == 2, "两个会话 (两个快照) 的证据都要能返回"
    ids = [i["id"] for i in data["data"]]
    assert len(ids) == len(set(ids)) and all(i["id"] == f"{i['sid']}:b{i['metadata']['block']}" for i in data["data"])
    assert {i["metadata"]["role"] for i in data["data"]} == {"user", "assistant"}, "角色信息保留在元数据里"
    assert all(ISO_Z.fullmatch(i["created_at"]) for i in data["data"]), "created_at 取消息自带的 timestamp"
    assert data["data"][0]["created_at"] == "2024-01-01T00:00:00Z"
    assert any(i["created_at"] == "2024-01-01T01:01:00Z" for i in data["data"])
    scores = [i["score"] for i in data["data"]]
    assert scores == sorted(scores, reverse=True) and scores[0] == 1.0
    assert all(set(i) >= {"id", "content", "score", "created_at"} for i in data["data"])
    for item in data["data"]:      # 内部诊断对象不进响应
        assert not any(k.startswith("_") for k in item["metadata"])


def test_evidence_budget_trims_but_stays_within_contract(seeded):
    status, data = seeded.client.search(search_body(QUERY, top_k=100, budget_tokens=64))
    assert status == 200 and proto.check_search_response(data, top_k=100) == []
    assert data["trimmed"] is True and 1 <= len(data["data"]) <= 2
    assert data["data"][0]["content"].strip(), "预算再紧也不能返回空条目"
    assert all(cv_retrieval.estimate_tokens(i["content"]) <= 64 for i in data["data"])


def test_unmatched_query_returns_empty_under_default_strategy(seeded):
    status, data = seeded.client.search(search_body("zzzqxu unknowable gibberish vvvqxz"))
    assert status == 200 and data["data"] == []


# ================================================================ 3. 稳定性: 重启 / 索引重建 / HTTP ↔ Python API

def test_evidence_ids_and_content_survive_restart_and_index_rebuild(tmp_path):
    vault = tmp_path / "vault"
    srv = AmlServer(vault).start()
    try:
        c = srv.client
        c.add(add_body("req-re-1", session_id="s-a", messages=thread_messages()))
        c.add(add_body("req-re-2", session_id="s-b", messages=second_session()))
        before = c.search(search_body(QUERY))[1]
    finally:
        srv.stop()
    for variant in ("restart", "rebuild"):
        if variant == "rebuild":       # 派生索引可删除重建, 重建后结果必须一致
            for db in vault.glob("tenants/*/search_index.db*"):
                db.unlink()
        srv = AmlServer(vault).start()
        try:
            after = srv.client.search(search_body(QUERY))[1]
        finally:
            srv.stop()
        assert official(after) == official(before), variant


def test_http_service_and_python_api_return_the_same_evidence(tmp_path):
    api = aml_adapter.AMLMemoryAdapter(tmp_path / "api", config={"memory": "off"})
    srv = AmlServer(tmp_path / "http", config={"memory": "off"}).start()
    try:
        for request_id, session_id, messages in (("req-parity-1", "s-1", thread_messages()),
                                                 ("req-parity-2", "s-2", second_session())):
            api.add(messages, session_id=session_id, request_id=request_id)
            assert srv.client.add(add_body(request_id, session_id=session_id, messages=messages))[0] == 200
        for strategy in (None, "message", "legacy"):
            internal = proto.search_response(api.search(QUERY, top_k=100, include_memories=True, strategy=strategy))
            body = search_body(QUERY)
            if strategy:
                body["strategy"] = strategy
            status, via_http = srv.client.search(body)
            assert status == 200
            assert official(via_http) == official(internal), strategy or "default"
    finally:
        srv.stop()
        api.close()


def test_health_reports_the_effective_retrieval_strategy(tmp_path):
    srv = AmlServer(tmp_path / "vault", strategy="message", config={"memory": "off", "index_text": "full"}).start()
    try:
        status, health, _ctype = srv.client.request("GET", "/health")
        assert status == 200 and health["strategy"] == "message" and health["index_text"] == "full"
    finally:
        srv.stop()


# ================================================================ 4. 服务级配置: 环境变量

def test_service_level_strategy_from_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("CV_AML_STRATEGY", raising=False)
    monkeypatch.setenv("CV_AML_STRATEGY", "legacy")
    monkeypatch.setenv("CV_AML_EVIDENCE_MEMORY", "off")
    srv = AmlServer(tmp_path / "vault").start()
    try:
        c = srv.client
        c.add(add_body("req-env-1", messages=thread_messages()))
        data = c.search(search_body(QUERY))[1]
        assert data["data"] and any(i["content"] == QUESTION for i in data["data"])
        assert all("context_blocks" not in i["metadata"] for i in data["data"]), "环境变量把服务默认策略切回 legacy"
        assert c.search(search_body(QUERY, strategy="evidence"))[1]["data"][0]["metadata"]["context_blocks"] >= 1, \
            "请求级字段仍然可以覆盖服务默认"
    finally:
        srv.stop()


def test_invalid_environment_strategy_fails_fast(tmp_path, monkeypatch):
    monkeypatch.setenv("CV_AML_STRATEGY", "turbo")
    with pytest.raises(ValueError, match="strategy"):
        aml_adapter.TenantRouter(tmp_path / "vault")


# ================================================================ 5. legacy 路径: 稠密重排的顺序必须被最终排序采用

def _dense_vec(text: str) -> list:
    low = text.lower()
    for key, vec in (("alpha", [0.0, 1.0]), ("beta", [0.3, 0.95]), ("gamma", [0.9, 0.436]), ("delta", [0.8, 0.6])):
        if key in low:
            return vec
    return [1.0, 0.0]          # 查询向量


class _FakeDense:
    """确定性的假 Embedding 服务: 只用于验证融合排序的逻辑正确性, 不代表任何真实模型的语义质量。"""
    available = True

    def __init__(self, url=None, model=None, key=None, vault=None):
        self.model = "fake-deterministic"

    def embed(self, texts):
        return [_dense_vec(t) for t in texts]


def test_legacy_path_keeps_the_fused_order_when_dense_reranking_is_active(tmp_path, monkeypatch):
    import cv_semantic
    assert aml_adapter.HYBRID_K_CONST == cv_semantic.HYBRID_K
    ad = aml_adapter.AMLMemoryAdapter(tmp_path / "v", strategy="legacy", config={"memory": "off"})
    docs = [("alpha", "alpha w1 w2 w3 w4"), ("beta", "beta w1 w2 w3 pad"),
            ("gamma", "gamma w1 w2 pad pad"), ("delta", "delta w1 pad pad pad pad")]
    try:
        for i, (_key, text) in enumerate(docs):
            ad.add([{"role": "user", "timestamp": T0 + i * MIN, "content": text}], session_id=f"s{i}")
        by_text = {r["content"]: r for r in ad.search("w1 w2 w3 w4", top_k=10, include_memories=False)["results"]}
        lexical = [r["content"].split()[0] for r in sorted(by_text.values(), key=lambda r: -r["score"])]
        assert lexical == ["alpha", "beta", "gamma", "delta"], "词法序: 命中的查询词越多越靠前"
        monkeypatch.setattr(cv_semantic, "DenseProvider", _FakeDense)
        fused = ad.search("w1 w2 w3 w4", top_k=10, include_memories=False)["results"]
        order = [r["content"].split()[0] for r in fused]
        # RRF: gamma (词法 3 / 稠密 1) 升到第一; alpha (词法 1 / 稠密 4) 跌出首位
        assert order[0] == "gamma" and order[-1] in ("alpha", "delta"), order
        scores = [r["score"] for r in fused]
        assert scores == sorted(scores, reverse=True) and scores[0] == 1.0
        assert all(0.0 < s <= 1.0 for s in scores)
    finally:
        ad.close()
