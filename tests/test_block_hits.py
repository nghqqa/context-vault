"""消息级候选出口的内核测试 — VaultIndex.block_hits / ColdRanker.block_hits / TextCaps / make_block_text。

只测排序与索引内核 (不经过 AML 适配器): 第二阶段证据路径的召回层直接消费这里的输出。
铁律: 日常检索语义 (search / context) 不因新增出口而改变; 默认配置的索引指纹与第一阶段一致
(老用户升级后不会被迫全量重建)。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from cv_index import VaultIndex  # noqa: E402
from cv_rank import (  # noqa: E402
    DEFAULT_WEIGHTS, NARR_CJK_CAP, NARR_WORDS_CAP, TOOL_CJK_CAP, ColdRanker, TextCaps, block_index_terms,
    block_text, make_block_text,
)

T0 = "2024-01-01T00:00:00"


def _env(sid: str, messages, parent=None, created=T0) -> dict:
    conv = []
    for role, text in messages:
        if role == "tool":
            conv.append({"type": "tool_result", "role": "tool", "content": text})
        else:
            conv.append({"type": "text", "role": role, "content": text})
    return {"spec": "context-snapshot/0.1", "id": sid, "created_at": created,
            "capture": {"agent": "test", "source_format": "test", "session_ref": sid, "cwd": "/repo",
                        "completeness": "full"},
            "stats": {"blocks_total": len(conv), "tokens_in": 0, **{k: 0 for k in (
                "tokens_out", "reasoning_tokens", "cache_read", "cache_write", "total_tokens", "cost_usd",
                "usage_events", "blocks_dropped")}},
            "conversation": conv,
            "lineage": {"parent_snapshot": parent, "fork_of": None}}


def _write(vault: Path, env: dict) -> None:
    (vault / "snapshots").mkdir(parents=True, exist_ok=True)
    with open(vault / "snapshots" / f"{env['id']}.json", "w", encoding="utf-8") as fh:
        json.dump(env, fh, ensure_ascii=False)


def _cold(vault: Path, envs: list, query: str, **kw) -> list:
    for i, env in enumerate(envs):
        env["_sid"] = env["id"]
    return ColdRanker(envs, query, fold=False, decay=False, **kw).block_hits(50)["hits"]


def _triples(hits: list) -> list:
    return [(h["sid"], h["block"], h["score"]) for h in hits]


# ================================================================ 出口语义

def test_block_hits_returns_every_block_sorted_with_matched_terms(tmp_path):
    vault = tmp_path / "v"
    envs = [
        _env("cv_a1", [("user", "The retry queue drops delayed webhooks." ),
                       ("assistant", "Retry queue uses exponential backoff with jitter for webhooks."),
                       ("tool", "$ pytest tests/test_retry_queue.py -q\n1 passed in 0.01s")]),
        _env("cv_b2", [("assistant", "Invoice exporter writes CSV with a BOM for Excel.")]),
    ]
    for env in envs:
        _write(vault, env)
    idx = VaultIndex(vault)
    try:
        res = idx.block_hits("retry queue webhooks")
        assert res["total"] == 3 and res["n_docs"] == 4 and [h["sid"] for h in res["hits"]] == ["cv_a1"] * 3
        assert sorted(h["block"] for h in res["hits"]) == [0, 1, 2], "同一快照的多条消息各占一位, 不折叠成一条"
        scores = [h["score"] for h in res["hits"]]
        assert scores == sorted(scores, reverse=True)
        assert all(h["matched"] for h in res["hits"])
        assert set(res["df"]) == set(res["terms"]) and res["df"]["webhooks"] == 2 and res["df"]["retry"] == 3
        assert idx.block_hits("retry queue webhooks", limit=2)["total"] == 3
        assert len(idx.block_hits("retry queue webhooks", limit=2)["hits"]) == 2
        assert idx.block_hits("zzzqxu gibberish")["hits"] == []
        assert idx.block_hits("zzzqxu gibberish")["total"] == 0
        # 日常语义不变: context() 仍然每条演进链只出一条摘录
        ctx = idx.context("retry queue webhooks", limit=10)["results"]
        assert len(ctx) == 1 and ctx[0]["sid"] == "cv_a1" and len(ctx[0]["excerpt"]) <= 400
        assert len(idx.search("retry queue webhooks", limit=10)["hits"]) == 1
    finally:
        idx._close()


def test_block_hits_break_ties_by_snapshot_id_not_by_arrival_order(tmp_path):
    """增量写入时 doc 序号是到达序, 冷回退 / 全量重建是文件名序; 并列只按 (快照ID, 块序号) 打破才与路径无关。"""
    vault = tmp_path / "v"
    # 内容只在会话号上不同 → 两条消息的 BM25 分完全相同
    late = _env("cv_0001zzzz", [("user", "quota lease expired for tenant alpha session one")])
    early = _env("cv_ffff0000", [("user", "quota lease expired for tenant alpha session two")])
    _write(vault, early)                    # 先到达的是 sid 靠后的快照
    idx = VaultIndex(vault)
    _write(vault, late)                     # 后到达, 但 sid 排序靠前
    try:
        idx.rebuild()
        hot = _triples(idx.block_hits("quota lease expired")["hits"])
        cold = _triples(_cold(vault, [early, late], "quota lease expired"))
        assert [h[0] for h in hot] == [h[0] for h in cold] == ["cv_0001zzzz", "cv_ffff0000"]
    finally:
        idx._close()


@pytest.mark.parametrize("query", ["retry queue webhooks", "ingest.js stream closed", "test_retry_queue"])
def test_block_hits_hot_equals_cold_ranker(tmp_path, query):
    vault = tmp_path / "v"
    stack = "\n".join(f"  at layer{i} (svc/ingest.js:{12 + i}:5) stream closed mid-frame" for i in range(30))
    envs = [_env(f"cv_{n:08x}", [("user", f"round {n}: why does the retry queue drop webhooks?"),
                                 ("tool", "Traceback (most recent call last):\n" + stack +
                                  "\nRetryQueueError: lease expired"),
                                 ("assistant", f"round {n}: root cause is the retry queue lease."),
                                 ("tool", "$ pytest tests/test_retry_queue.py -q\n1 passed in 0.01s")])
            for n in range(5)]
    for env in reversed(envs):              # 到达序与文件名序相反
        _write(vault, env)
    idx = VaultIndex(vault)
    try:
        assert _triples(idx.block_hits(query)["hits"]) == _triples(_cold(vault, envs, query))
    finally:
        idx._close()


def test_cold_block_hits_agrees_with_cold_context_ordering(tmp_path):
    vault = tmp_path / "v"
    envs = [_env("cv_a", [("user", "cache invalidation misses the second level cache"),
                          ("assistant", "cache invalidation now evicts both levels together"),
                          ("user", "and what about the stale TTL entries in the cache?")])]
    _write(vault, envs[0])
    hits = _cold(vault, envs, "cache invalidation")
    assert hits[0]["block"] == 0 and len(hits) == 3
    assert [h["score"] for h in hits] == sorted((h["score"] for h in hits), reverse=True)


# ================================================================ 索引文本与上限

def test_text_caps_and_block_text_factory_are_opt_in_and_enter_the_config_fingerprint(tmp_path):
    long_text = " ".join(f"word{i:03d}" for i in range(400))
    assert len(block_index_terms(long_text, "text")) == NARR_WORDS_CAP
    assert len(block_index_terms(long_text, "text", caps=TextCaps(narr_words=1000))) == 400
    zh = "中文字符" * 200
    base = block_index_terms(zh, "text")
    assert sum(1 for t in base if len(t) == 2) == NARR_CJK_CAP
    assert sum(1 for t in block_index_terms(zh, "text", caps=TextCaps(narr_cjk=600)) if len(t) == 2) == 600
    tool = "中文日志" * 200
    assert sum(1 for t in block_index_terms(tool, "tool_result") if len(t) == 2) == TOOL_CJK_CAP
    # 默认上限的指纹 = 第一阶段的公式 (不加任何新键); 非默认才入指纹
    def config_fp(index) -> str:
        return index.config_fp
    idx_default = VaultIndex(tmp_path / "a")
    idx_caps = VaultIndex(tmp_path / "b", text_caps=TextCaps(narr_words=2000))
    idx_full = VaultIndex(tmp_path / "c", make_block_text(32768), text_caps=TextCaps(2000, 1500, 400))
    try:
        legacy = hashlib.sha256(json.dumps({
            "w": DEFAULT_WEIGHTS, "ib": 1.0, "hl": 90.0, "ca": True, "cid": "", "sv": 2,
        }, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
        assert config_fp(idx_default) == legacy
        assert len({config_fp(idx_default), config_fp(idx_caps), config_fp(idx_full)}) == 3
        assert idx_default.text_caps.is_default and not idx_caps.text_caps.is_default
    finally:
        for idx in (idx_default, idx_caps, idx_full):
            idx._close()


def test_full_text_block_text_makes_tool_tail_searchable(tmp_path):
    tail = "\n" + "\n".join(f"poll tick {i}: queue depth {i}" for i in range(120)) + "\nRootCauseMarker: lease expired"
    env = _env("cv_log", [("tool", "$ kubectl logs worker-7" + tail)])
    _write(tmp_path / "v", env)
    default_idx = VaultIndex(tmp_path / "v")
    full_idx = VaultIndex(tmp_path / "v2", make_block_text(32768), text_caps=TextCaps(2000, 1500, 400))
    try:
        _write(tmp_path / "v2", env)
        full_idx.rebuild()
        assert default_idx.block_hits("RootCauseMarker")["hits"] == []
        assert [h["sid"] for h in full_idx.block_hits("RootCauseMarker")["hits"]] == ["cv_log"]
        assert block_text({"type": "tool_result", "content": "x" * 900}) == "x" * 500
        assert len(make_block_text(32768)({"type": "tool_result", "content": "x" * 900})) == 900
    finally:
        default_idx._close()
        full_idx._close()
