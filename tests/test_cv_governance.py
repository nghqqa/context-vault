"""错误证据治理与弃答测试 (第二阶段 P1-B) — 纯规则、确定性、默认关闭。

覆盖: 消息标记; 治理只调先后不删证据 (旧方案被更晚的声明取代时往后放, 验证过的结论往前提);
弃答判定的每条规则与阈值; observe 模式只上报不丢弃; HTTP 响应里的 confidence 字段;
评测器的弃答指标与阈值曲线。全部使用临时目录。
"""
from __future__ import annotations

import http.client
import json
from pathlib import Path
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "benchmarks" / "aml_bench"))

import aml_adapter  # noqa: E402
import aml_protocol as proto  # noqa: E402
import cv_evidence as E  # noqa: E402
import cv_governance as G  # noqa: E402
import cv_retrieval as R  # noqa: E402

T0 = 1704067200000
MIN = 60 * 1000
HOUR = 60 * MIN


def test_message_flags_are_lexical_and_deterministic():
    assert G.message_flags("验证通过：quota.yaml 的重试改为指数退避。", "assistant") == {"verified", "supersedes"}
    assert G.message_flags("We tried bumping the timeout to 30s but it still timed out.", "assistant") == {"failed_attempt"}
    assert G.message_flags("So why does the retry queue drop webhooks then?", "user") == {"question_only",
                                                                                        "no_technical_content"}
    assert G.message_flags("Root cause: PathCodec dropped the prefix; fixed by decoding per segment.", "assistant") == {
        "root_cause"}
    assert G.message_flags("好的，明白了，谢谢。", "user") == {"no_technical_content"}
    assert G.message_flags("The function was renamed to parse_header_v2 in codec/http.ts.", "assistant") == {"supersedes"}
    # 失败 + 根因 同时出现 = 排查过程 (不是没有结论的失败尝试)
    assert "failed_attempt" not in G.message_flags("Bumping the timeout didn't work; root cause is the lease clock.", "assistant")
    for text in ("x", "决定：改成 A", "Root cause: y. Verified."):
        assert G.message_flags(text, "assistant") == G.message_flags(text, "assistant")


def _history() -> list:
    return [
        {"role": "user", "timestamp": T0, "content": "限流器的配额怎么续期？定了方案记得写下来。"},
        {"role": "assistant", "timestamp": T0 + MIN, "content": "决定：limiter.yaml 的配额每 60 秒由定时任务整体重置。"},
        ]


def _later() -> list:
    return [
        {"role": "user", "timestamp": T0 + 2 * HOUR, "content": "limiter.yaml 的 60 秒整体重置在高峰期还是超发，改一下。"},
        {"role": "tool", "timestamp": T0 + 2 * HOUR + MIN,
         "content": "$ pytest tests/test_limiter.py -q\n1 failed in 0.02s - AssertionError: quota exceeded"},
        {"role": "assistant", "timestamp": T0 + 2 * HOUR + 2 * MIN,
         "content": "根因是整体重置把并发窗口内的配额重复发放。limiter.yaml 的配额改为按请求逐个扣减、惰性补充。"},
        {"role": "assistant", "timestamp": T0 + 2 * HOUR + 3 * MIN, "content": "验证通过：test_limiter_quota 全部通过。"},
    ]


def _adapter(tmp_path, name, **cfg):
    ad = aml_adapter.AMLMemoryAdapter(tmp_path / name, config={"memory": "off", **cfg})
    ad.add(_history(), session_id="s1", extract_memory=True)
    ad.add(_later(), session_id="s2", extract_memory=True)
    return ad


def test_governance_demotes_the_superseded_plan_and_marks_flags(tmp_path):
    plain = _adapter(tmp_path, "plain")
    try:
        query = "limiter.yaml 配额 60 秒整体重置的方案现在还适用吗"     # 查询用的全是旧方案的词
        before = plain.search(query, top_k=20, include_memories=False)["results"]
    finally:
        plain.close()
    plain = _adapter(tmp_path, "plain", govern=True)
    try:
        after = plain.search(query, top_k=20, include_memories=False)["results"]
    finally:
        plain.close()

    def covered(items):
        return {b for i in items for lo, hi in i["metadata"]["blocks"] for b in (i["sid"], lo, hi)}

    assert covered(before) == covered(after), "治理只调整先后, 不删除任何证据"
    assert "stale" not in after[0]["metadata"]["flags"], "排在最前的不是被取代的旧方案"
    assert any("stale" in i["metadata"]["flags"] for i in after), "被更晚的声明取代的旧方案带 stale 标记"
    assert "root_cause" in after[0]["metadata"]["flags"]
    assert all("flags" not in i["metadata"] for i in before), "未开启治理时响应里没有标记"


def test_governance_promotes_verified_conclusions_over_a_failed_attempt(tmp_path):
    ad = aml_adapter.AMLMemoryAdapter(tmp_path / "v", config={"memory": "off", "govern": True})
    try:
        ad.add([
            {"role": "user", "timestamp": T0, "content": "限流器 limiter_service 的配额是怎么续期的？"},
            {"role": "assistant", "timestamp": T0 + MIN,
             "content": "We tried raising the limiter_service quota to 1000 but it didn't work, same error."},
            {"role": "assistant", "timestamp": T0 + 2 * MIN,
             "content": "limiter_service 配额由网关每次放行后扣减。验证通过：limiter_service 回归用例全部通过。"},
        ], session_id="s1", extract_memory=False)
        # 消息粒度上看排序 (证据模式会把这三条合并成一条, 锚点是治理后排最前的那条)
        res = ad.search("limiter_service 配额 续期", top_k=20, include_memories=False, strategy="message")["results"]
        flags = [i["metadata"].get("flags") for i in res]
        assert len(res) == 3
        pos = {name: i for i, fl in enumerate(flags) for name in fl}
        assert pos["verified"] < pos["failed_attempt"], "验证过的结论排在失败尝试之前"
        assert flags[pos["verified"]] == ["verified"]
    finally:
        ad.close()


def test_abstain_rules_and_thresholds(tmp_path):
    th = G.AbstainThresholds()
    assert G.decide({"coverage": 0.9, "ident_coverage": 1.0, "ident_coverage_loose": 1.0, "cov_union": 0.9}, th) == ""
    assert G.decide({"coverage": 0.9}, th, has_candidates=False) == "no_candidates"
    assert G.decide({"coverage": 0.9}, th, has_candidates=True, has_units=False) == "query_has_no_units"
    assert G.decide({"coverage": 0.05, "cov_union": 0.05, "ident_coverage": None, "ident_coverage_loose": None},
                    G.AbstainThresholds(min_union_coverage=0.2)) == "low_union_coverage"
    assert G.decide({"coverage": 0.3, "cov_union": 0.3, "ident_coverage": None, "ident_coverage_loose": None},
                    G.AbstainThresholds(min_coverage=0.34)) == "low_coverage"
    assert G.decide({"coverage": 0.3, "cov_union": 0.3, "rel_idf": 0.5, "ident_coverage": 0.0,
                     "ident_coverage_loose": 0.0}, th) == "code_symbols_unmatched"
    assert G.decide({"coverage": 0.3, "cov_union": 0.3, "rel_idf": 0.5, "ident_coverage": 0.0,
                     "ident_coverage_loose": 0.5}, th) == "", "子词对上 (PathCodec ↔ path) 就不算代码符号未命中"
    assert G.decide({"coverage": 0.3, "cov_union": 0.3, "rel_idf": 0.01, "ident_coverage": None,
                     "ident_coverage_loose": None}, th) == "only_common_terms"
    assert G.AbstainThresholds.from_cfg(E.EvidenceConfig()).as_dict() == G.ABSTAIN_DEFAULTS
    assert G.AbstainThresholds.from_cfg(E.EvidenceConfig.resolve({"thresholds": {"min_union_coverage": 0.3}})).min_union_coverage == 0.3


def test_confidence_is_absolute_not_normalised(tmp_path):
    ad = aml_adapter.AMLMemoryAdapter(tmp_path / "v", config={"memory": "off"})
    try:
        ad.add(_history(), session_id="s1", extract_memory=False)
        cfg = E.EvidenceConfig.resolve({"memory": "off", "abstain": "observe"}, environ={})
        hi = E.search_evidence(ad, "limiter.yaml 配额 重置", top_k=20, include_memories=False, cfg=cfg, strategy="evidence")
        lo = E.search_evidence(ad, "定时任务 续期", top_k=20, include_memories=False, cfg=cfg, strategy="evidence")
        assert hi["evidence"]["confidence"] > lo["evidence"]["confidence"] > 0.0
        assert hi["evidence"]["abstained"] is False and hi["total"] >= 1
        assert set(hi["evidence"]["abstain_features"]) >= {"coverage", "cov_union", "rel_idf", "n_strong"}
    finally:
        ad.close()


def test_observe_reports_but_never_drops_and_on_abstains(tmp_path):
    off = E.EvidenceConfig.resolve({"memory": "off"}, environ={})
    observe = E.EvidenceConfig.resolve({"memory": "off", "abstain": "observe"}, environ={})
    on = E.EvidenceConfig.resolve({"memory": "off", "abstain": "on"}, environ={})
    ad = aml_adapter.AMLMemoryAdapter(tmp_path / "v", config=off)
    try:
        ad.add(_history(), session_id="s1", extract_memory=False)
        for query in ("limiter.yaml 配额 重置", "顺便问一下网关那边怎么配"):
            plain = E.search_evidence(ad, query, top_k=20, include_memories=False, cfg=off)
            obs = E.search_evidence(ad, query, top_k=20, include_memories=False, cfg=observe)
            live = E.search_evidence(ad, query, top_k=20, include_memories=False, cfg=on)
            assert [(i["id"], i["content"]) for i in plain["results"]] == [(i["id"], i["content"]) for i in obs["results"]]
            assert obs["evidence"]["abstained"] is False and "confidence" in obs["evidence"]
            assert "confidence" not in plain["evidence"]
            assert live["evidence"]["abstained"] == bool(live["evidence"]["abstain_reason"])
            if live["evidence"]["abstained"]:
                assert live["results"] == [] and live["total"] == 0
        nobody = E.search_evidence(ad, "zzzqxu gibberish", top_k=20, include_memories=False, cfg=on)
        assert nobody["evidence"]["abstain_reason"] == "no_candidates" and nobody["results"] == []
    finally:
        ad.close()
    with pytest.raises(ValueError, match="abstain"):
        E.EvidenceConfig.resolve({"abstain": "maybe"})


def test_http_response_carries_confidence_only_when_abstain_is_enabled(tmp_path):
    srv, svc = aml_adapter.build_aml_server(tmp_path / "v", "127.0.0.1", 0, None,
                                            config={"memory": "off", "abstain": "observe"})
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=30)

        def call(path, body):
            conn.request("POST", path, json.dumps(body).encode("utf-8"), {"Content-Type": "application/json"})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))

        body = {"request_id": "r1", "user_id": "u-gov", "session_id": "s1", "messages": _history()}
        assert call("/add", body)[0] == 200
        status, data = call("/search", {"user_id": "u-gov", "query": "limiter.yaml 配额 重置", "top_k": 10})
        assert status == 200 and proto.check_search_response(data) == []
        assert data["evidence"]["abstained"] is False and 0.0 < data["evidence"]["confidence"] <= 1.0
        assert set(data["evidence"]) == {"confidence", "abstained", "abstain_reason", "abstain_features", "abstain_thresholds"}
        conn.close()
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)
    srv, svc = aml_adapter.build_aml_server(tmp_path / "v", "127.0.0.1", 0, None, config={"memory": "off"})
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=30)
        conn.request("POST", "/search", json.dumps({"user_id": "u-gov", "query": "limiter.yaml", "top_k": 10}).encode(),
                     {"Content-Type": "application/json"})
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        assert "evidence" not in data, "未开启弃答时不附带置信度字段"
        conn.close()
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)


def test_benchmark_abstain_metrics_and_curve():
    import metrics as M
    import run_bench
    corpus, label = _unit_for_metrics()
    index = M.build_unit_index(corpus, label)
    s = M.summarize([M.evaluate_unit([], index, label)])
    assert s["false_abstention_rate"] == 1.0 and s["relevant_query_coverage"] == 0.0
    s = M.summarize([M.evaluate_unit([{"id": "a", "content": "x"}], index, label)])
    assert s["false_abstention_rate"] == 0.0 and s["relevant_query_coverage"] == 1.0
    rows = [
        {"variant": "obs", "no_gold": False,
         "abstain": {"abstain_features": {"coverage": 0.8, "cov_union": 0.9, "rel_idf": 0.5}}},
        {"variant": "obs", "no_gold": False,
         "abstain": {"abstain_features": {"coverage": 0.2, "cov_union": 0.1, "rel_idf": 0.5}}},
        {"variant": "obs", "no_gold": True,
         "abstain": {"abstain_features": {"coverage": 0.1, "cov_union": 0.05, "rel_idf": 0.5}}},
        {"variant": "plain", "no_gold": True},
    ]
    curve = run_bench.abstain_curve(rows)
    assert curve["gold_units"] == 2 and curve["no_gold_units"] == 1
    at = {t["min_union_coverage"]: t for t in curve["table"]}
    assert at[0.0]["false_abstention_rate"] == 0.0 and at[0.0]["true_negative_empty_rate"] == 0.0
    assert at[0.5]["false_abstention_rate"] == 0.5 and at[0.5]["true_negative_empty_rate"] == 1.0
    assert run_bench.abstain_curve([rows[3]]) == {}


def _unit_for_metrics():
    msgs = ["Unrelated chatter about the font cache eviction policy for rendered pages in the worker pool.",
            "Root cause: the path check compared unresolved strings. Fix: compare os.path.realpath() "
            "against SANDBOX_ROOT before opening any uploaded file in the renderer."]
    corpus = {"unit_id": "u1", "user_id": "u1", "split": "dev",
              "add_requests": [{"request_id": "r1", "session_id": "s1",
                                "messages": [{"role": "user", "timestamp": 1, "content": c} for c in msgs]}]}
    oracle = [{"ev": i, "req": 0, "msg": i, "role": "user", "kind": "gold" if i else "context",
               "evidence": "E1" if i else None, "sid": "s1", "dkind": "", "chars": len(c)} for i, c in enumerate(msgs)]
    label = {"unit_id": "u1", "gold": [{"evidence_id": "E1", "key_facts": ["os.path.realpath()", "SANDBOX_ROOT"],
                                        "ev": [1]}], "oracle": oracle, "misleading": []}
    return corpus, label
