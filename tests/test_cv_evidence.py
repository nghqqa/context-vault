"""第二阶段证据引擎单元测试 — 消息级候选 (cv_retrieval) 与证据组装 (cv_evidence)。

全部使用临时目录里的独立 Vault, 不接触任何真实数据。覆盖:
稳定 ID / 一条消息一条候选 / 冷热一致 / 全文索引档 / 查询内容单元与置信特征 / 长文本截取
(行边界、不切断标识符、日志尾部根因、重复行折叠、多区间) / 相邻扩展规则 / 合并去重 /
四级 Token 预算 / 记忆三种用法 / 索引重建后 ID 不变。
"""
from __future__ import annotations

from pathlib import Path
import shutil
import sys
import tempfile

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import aml_adapter  # noqa: E402
import cv_core  # noqa: E402
import cv_evidence as E  # noqa: E402
import cv_retrieval as R  # noqa: E402

T0 = 1704067200000
MIN = 60 * 1000
STACK = "\n".join(f"  at layer{i} (svc/ingest.js:{12 + i}:5) stream closed mid-frame" for i in range(60))
PYTEST_OUT = "$ pytest tests/test_ingest_roundtrip.py -q\n" + "\n".join(f"case_{i} ok" for i in range(40)) \
             + "\n1 passed in 0.04s"


def ingest_session():
    """一次典型的工程会话: 提问 → 报错堆栈 → 根因 → 修复 → 验证; 之后是另一个话题的新一轮提问。"""
    return [
        {"role": "user", "timestamp": T0, "content": "IngestWorker 为什么在转义路径上丢数据？"},
        {"role": "tool", "timestamp": T0 + MIN, "content": "Traceback (most recent call last):\n" + STACK +
         "\nIngestError: frame prefix dropped for 'a%2Fb'\n    at parse (svc/ingest.js:214:9)"},
        {"role": "assistant", "timestamp": T0 + 2 * MIN, "content": "根因是 IngestWorker 的路径拆分没有先做 unescape。"},
        {"role": "assistant", "timestamp": T0 + 3 * MIN, "content": "修复：IngestWorker.parse 先按段拆分再逐段 unescape。"},
        {"role": "tool", "timestamp": T0 + 4 * MIN, "content": PYTEST_OUT},
        {"role": "assistant", "timestamp": T0 + 5 * MIN, "content": "验证通过：test_ingest_roundtrip passed。"},
        {"role": "user", "timestamp": T0 + 40 * MIN, "content": "另外导出器为什么把空表也写成 CSV 文件？"},
        {"role": "assistant", "timestamp": T0 + 41 * MIN, "content": "导出器只有拿到至少一行才创建文件，已改。"},
    ]


@pytest.fixture
def ad(tmp_path):
    adapter = aml_adapter.AMLMemoryAdapter(tmp_path / "v", config={"memory": "off"})
    try:
        yield adapter
    finally:
        adapter.close()


_WORDS = ("alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike").split()


def _filler(n: int, start: int = 0, tag: str = "poll") -> list:
    """彼此不同的日志行 (数字不同之外字母组合也不同, 不会被当成重复行折叠)。"""
    return [f"{tag} tick {start + i}: {_WORDS[(start + i) % 13]} {_WORDS[(3 * (start + i) + 5) % 13]} "
            f"queue depth {start + i} latency {3 + i % 7}ms" for i in range(n)]


# ================================================================ 基础原语

@pytest.mark.parametrize("text", ["", "abc", "hello world " * 7, "中文混排 with English 123", "a" * 999,
                                  "缓存失效了，\n\tRedis key 过期", "emoji 🙂 ok"])
def test_estimate_tokens_matches_core_estimator(text):
    assert R.estimate_tokens(text) == cv_core.estimate_text_tokens(text)


def test_content_units_split_code_words_and_cjk_and_drop_stopwords():
    units = R.content_units("How does PathCodec.decode handle retry-queue and 转义路径 in the app?")
    by = {u.text: u for u in units}
    assert by["pathcodec.decode"].kind == "code" and by["retry-queue"].kind == "code"
    assert by["handle"].kind == "word"
    assert "the" not in by and "in" not in by and "does" not in by
    assert "转义" in by and "义路" in by and "路径" in by
    # 宽松: 子词命中即可; 严格: 整标识符
    assert set(by["pathcodec.decode"].terms) >= {"pathcodec", "decode", "path", "codec"}
    assert by["pathcodec.decode"].strict == ("pathcodecdecode",)


def test_query_profile_hits_are_positioned_and_coverage_is_absolute():
    p = R.QueryProfile("PathCodec.decode 转义路径")
    text = "The PathCodec.decode step failed; 转义路径 bug."
    hits = p.hits(text)
    assert [(s, e, u) for s, e, u in hits] == [(4, 20, "pathcodec.decode"), (34, 36, "转义"), (35, 37, "义路"),
                                                (36, 38, "路径")]
    assert p.text_coverage("only 路径 here") == pytest.approx(1 / 4, abs=1e-4)
    assert p.text_coverage("nothing relevant") == 0.0
    assert R.QueryProfile("的 了 吗").n_units == 0


def test_config_resolves_from_env_then_overrides_and_rejects_bad_values():
    cfg = E.EvidenceConfig.resolve(None, {"CV_AML_EVIDENCE_TOTAL_BUDGET": "2048", "CV_AML_EVIDENCE_MERGE": "off"})
    assert cfg.total_budget == 2048 and cfg.merge is False and cfg.item_budget == 1024
    cfg = E.EvidenceConfig.resolve({"total_budget": 512, "memory": "boost"}, {"CV_AML_EVIDENCE_TOTAL_BUDGET": "2048"})
    assert cfg.total_budget == 512 and cfg.memory == "boost"
    with pytest.raises(ValueError, match="strategy"):
        E.EvidenceConfig.resolve({"strategy": "magic"})
    with pytest.raises(ValueError, match="memory"):
        E.EvidenceConfig.resolve({"memory": "vector"})
    with pytest.raises(ValueError, match="index_text"):
        E.EvidenceConfig.resolve({"index_text": "huge"})
    with pytest.raises(ValueError, match="未知的证据配置项"):
        E.EvidenceConfig.resolve({"nope": 1})
    with pytest.raises(ValueError, match="pool"):
        E.EvidenceConfig.resolve(None, {"CV_AML_EVIDENCE_POOL": "0"})
    with pytest.raises(ValueError, match="布尔值"):
        E.EvidenceConfig.resolve(None, {"CV_AML_EVIDENCE_MERGE": "maybe"})


# ================================================================ 消息级候选

def test_message_candidates_are_one_per_message_with_stable_ids(ad):
    ad.add(ingest_session(), session_id="s1", extract_memory=False)
    ad.add([{"role": "assistant", "timestamp": T0 + 9 * MIN, "content": "RetryQueue 改为按租户分片。"}],
           session_id="s2", extract_memory=False)
    cands, stats = R.message_candidates(ad._idx, "IngestWorker unescape", pool=50)
    assert stats["n_docs"] == 9 and len(cands) >= 2
    ids = [c.evidence_id for c in cands]
    assert len(ids) == len(set(ids)), "同一快照里的不同消息必须各有自己的 ID"
    again = [c.evidence_id for c in R.message_candidates(ad._idx, "IngestWorker unescape", pool=50)[0]]
    assert again == ids, "重复检索 ID 与顺序都不变"
    by_role = {c.role for c in cands}
    assert {"user", "assistant"} <= by_role, "不因消息角色丢弃内容"
    top = cands[0]
    assert top.evidence_id == f"{top.snapshot_id}:b{top.anchor}"
    assert top.source_timestamp.startswith("2024-01-01T") and top.session_id == "s1"
    assert top.features["coverage"] == 1.0 and top.features["rank"] == 0
    assert 0.0 < top.features["rel_idf"] <= 1.0
    assert all(c.score >= n.score for c, n in zip(cands, cands[1:])), "按分数降序"
    # 跨会话: 两个会话的消息都可作为候选被召回
    assert {c.session_id for c in R.message_candidates(ad._idx, "RetryQueue 租户 分片", pool=50)[0]} == {"s2"}


@pytest.mark.parametrize("index_text", ["default", "full"])
def test_block_hits_hot_equals_cold_ranker(tmp_path, index_text):
    """冷热一致: 无索引文件的冷回退 (ColdRanker) 与热索引 (同一套块文本 / 索引词上限) 给出相同的消息级候选。"""
    from cv_rank import ColdRanker
    a = aml_adapter.AMLMemoryAdapter(tmp_path / index_text, config={"memory": "off", "index_text": index_text})
    try:
        for n in range(4):
            msgs = [{**m, "content": f"[round {n}] {m['content']}"} for m in ingest_session()]   # 标记放开头: tool 块只索引前 500 字符
            a.add(msgs, session_id=f"s{n}", extract_memory=False)
        for query in ("IngestWorker unescape", "ingest.js stream closed", "test_ingest_roundtrip"):
            hot = a._idx.block_hits(query, limit=30)["hits"]
            envs = [a._idx.load_env(s) for s in sorted(a._idx.sids)]   # 与产品冷路径一致: 按文件名序枚举
            cold = ColdRanker(envs, query, block_text_fn=a._idx.block_text, text_caps=a._idx.text_caps,
                              fold=False, decay=False).block_hits(30)["hits"]
            assert [(h["sid"], h["block"], h["score"]) for h in hot] == [(h["sid"], h["block"], h["score"]) for h in cold]
            assert all(h["matched"] for h in hot)
    finally:
        a.close()


def test_duplicate_blocks_across_snapshots_stay_equal_by_content(tmp_path):
    """完全相同的块跨快照重复时只索引一份, 归属 = 链走序里最先出现的快照 (全量重建 / 冷回退的首见规则;
    这里的快照都是链根, 所以就是 ID 最小的那个)。快照 ID 是内容哈希, 到达顺序与 ID 顺序无关 —
    增量路径在后排到的快照排在既有归属之前时把归属迁过去, 所以热索引、冷回退、强制全量重建、重启
    四者在每一步都返回同一个证据 ID。(此前增量路径把归属记给先到的快照, 重建后证据 ID 会变。)"""
    from cv_rank import ColdRanker
    vault = tmp_path / "v"
    msg = [{"role": "assistant", "timestamp": T0, "content": "重复的结论: ledger rebased onto quartz_v2."}]
    moved = 0

    def hot_ids(ad):
        return [(h["sid"], h["block"], h["score"]) for h in ad._idx.block_hits("quartz_v2", limit=10)["hits"]]

    a = aml_adapter.AMLMemoryAdapter(vault, config={"memory": "off"})
    try:
        for n in range(6):
            before = hot_ids(a)
            a.add(msg, session_id=f"copy-{n}", extract_memory=False)
            owner = min(a._idx.sids)
            if before and hot_ids(a)[0][0] != before[0][0]:
                moved += 1
            assert [h[0] for h in hot_ids(a)] == [owner], "第 %d 个副本到达后归属应为链走序最前的快照" % n
            cold = ColdRanker([a._idx.load_env(s) for s in sorted(a._idx.sids)], "quartz_v2",
                              block_text_fn=a._idx.block_text, text_caps=a._idx.text_caps,
                              fold=False, decay=False).block_hits(10)["hits"]
            assert [(h["sid"], h["block"], h["score"]) for h in cold] == hot_ids(a)
        assert moved >= 1, "6 个哈希 ID 的快照按与 ID 无关的顺序到达, 应当至少发生一次归属迁移"
        expected = hot_ids(a)
        results = [r["id"] for r in a.search("quartz_v2", top_k=10)["results"]]
        assert len(expected) == 1 and results == [f"{expected[0][0]}:b{expected[0][1]}"]
    finally:
        a.close()
    b = aml_adapter.AMLMemoryAdapter(vault, config={"memory": "off"})       # 重启: 不重建, 从索引库装载
    try:
        assert b._idx.stats["full"] == 0, "重启走的是装载路径"
        assert hot_ids(b) == expected, "增量迁移后立即重启, 证据 ID 变了"
        assert [r["id"] for r in b.search("quartz_v2", top_k=10)["results"]] == results
        b._idx.rebuild(force=True)
        assert hot_ids(b) == expected, "全量重建后证据 ID 变了"
        assert [r["id"] for r in b.search("quartz_v2", top_k=10)["results"]] == results
    finally:
        b.close()


def test_full_text_index_makes_log_tail_searchable(tmp_path):
    tail = "\n" + "\n".join(_filler(120)) + "\nRootCauseMarker: quota lease expired for tenant purple"
    msgs = [{"role": "tool", "timestamp": T0, "content": "$ kubectl logs worker-7" + tail}]
    results = {}
    for index_text in ("default", "full"):
        a = aml_adapter.AMLMemoryAdapter(tmp_path / index_text, strategy="message",
                                         config={"memory": "off", "index_text": index_text})
        try:
            a.add(msgs, session_id="s", extract_memory=False)
            results[index_text] = a.search("RootCauseMarker", top_k=10)["results"]
        finally:
            a.close()
    assert results["default"] == [], "默认档只索引 tool 前 500 字符, 尾部标记不可召回"
    assert len(results["full"]) == 1 and "RootCauseMarker" in results["full"][0]["content"]
    full = results["full"][0]
    assert full["metadata"]["truncated"] is True and R.estimate_tokens(full["content"]) <= 1024, "超预算时长日志只取区间"
    assert any(s > 500 for s, _e in full["metadata"]["spans"]["0"]), "带回的是日志尾部, 不再是前 500 字符"


# ================================================================ 长文本截取

def _whole_lines(body: str, lines: set) -> bool:
    return all(ln in lines or ln == E.ELLIPSIS or "similar lines collapsed" in ln
               for ln in body.split("\n") if ln)


def test_fit_text_returns_whole_text_when_it_fits():
    text = "short\nmessage\n"
    assert E.fit_text(text, 1000, R.QueryProfile("x")) == (text, [[0, len(text)]], False)
    assert E.fit_text(text, 0, R.QueryProfile("x")) == (text, [[0, len(text)]], False)
    assert E.fit_text("", 10, None) == ("", [], False)


def test_fit_text_keeps_root_cause_at_log_tail_on_line_boundaries():
    lines = ["$ kubectl logs worker-7 (ingestworker)"] + _filler(160) + \
            ["RootCauseMarker: quota lease expired for tenant purple"] + _filler(20, 500)
    text = "\n".join(lines) + "\n"
    profile = R.QueryProfile("ingestworker RootCauseMarker")
    body, spans, truncated = E.fit_text(text, 220, profile)
    assert truncated and spans and all(0 <= s < e <= len(text) for s, e in spans)
    assert "RootCauseMarker: quota lease expired for tenant purple" in body, "日志尾部的根因必须被带回"
    assert "ingestworker" in body, "命中的查询词所在行必须被带回"
    assert _whole_lines(body, set(lines)), "区间边界必须落在行边界上, 不能从一行中间切断"
    assert R.estimate_tokens(body) <= 220
    if spans[-1][1] < len(text):               # 末尾被截掉时才有尾部省略标记 (尾部保留可能正好把结尾带回)
        assert body.rstrip().endswith(E.ELLIPSIS), "尾部有省略标记"
    if not body.startswith(lines[0]):
        assert body.startswith(E.ELLIPSIS), "起点之前的省略要有标记"
    assert E.ELLIPSIS in body.split("\n", 1)[1], "区间之间 / 折叠处要有标记"
    for s, e in spans:                       # 每个区间都是原文的连续切片
        assert text[s:e] in text


def test_fit_text_takes_several_windows_for_separated_hits():
    lines = ["E4901 quota lease expired at ingest start"] + _filler(200) + \
            ["PASS test_ingest_roundtrip"] + _filler(200, 900)
    text = "\n".join(lines) + "\n"
    body, spans, _ = E.fit_text(text, 260, R.QueryProfile("E4901 test_ingest_roundtrip"))
    assert "E4901 quota lease expired" in body and "PASS test_ingest_roundtrip" in body
    assert len(spans) >= 2 and len(body) < len(text) // 2
    assert _whole_lines(body, set(lines))


def test_fit_text_collapses_repeated_stack_frames():
    text = "Traceback (most recent call last):\n" + STACK + "\nIngestError: frame prefix dropped\n"
    body, spans, truncated = E.fit_text(text, 120, R.QueryProfile("IngestError"))
    assert truncated and "IngestError: frame prefix dropped" in body
    assert "similar lines collapsed" in body and body.count("at layer") <= 3
    assert _whole_lines(body, set(text.split("\n")))


def test_fit_text_cuts_a_single_long_line_at_word_boundary():
    text = " ".join(f"token{i:03d}" for i in range(600))
    body, spans, truncated = E.fit_text(text, 60, R.QueryProfile("token555"))
    assert truncated and "token555" in body and R.estimate_tokens(body) <= 60
    first, last = body.strip(E.ELLIPSIS).strip().split(" ")[0], body.strip(E.ELLIPSIS).strip().split(" ")[-1]
    assert first.startswith("token") and last.startswith("token"), "不能从标识符中间切断"
    s, e = spans[0]
    assert text[s:e] in body and s > 0 and e < len(text)


@pytest.mark.parametrize("budget", [16, 64, 256, 1024])
def test_fit_text_is_deterministic_and_within_budget(budget):
    lines = ["ingest start"] + _filler(300) + ["IngestError mid"] + _filler(300, 5000) + ["ingest done"]
    text = "\n".join(lines) + "\n"
    profile = R.QueryProfile("ingest ingesterror")
    a = E.fit_text(text, budget, profile)
    assert a == E.fit_text(text, budget, profile)
    assert R.estimate_tokens(a[0]) <= budget and a[2] is True
    assert "IngestError mid" in a[0] or budget < 32


# ================================================================ 相邻扩展

def _view(messages):
    class _Idx:
        pass
    blocks = aml_adapter._to_blocks(messages)
    return E._SnapshotView({"conversation": blocks})


def _cfg(**kw):
    return E.EvidenceConfig.resolve({"memory": "off", **kw}, environ={})


def test_expand_range_follows_turn_structure_and_never_crosses_into_next_question():
    view = _view(ingest_session())
    cfg = _cfg()
    assert E._expand_range(view, 0, cfg) == [0, 1, 2, 3, 4, 5], "提问 → 回答链 (报错、根因、修复、验证输出、验证结论)"
    assert E._expand_range(view, 1, cfg) == [1, 2, 3], "报错堆栈 → 其后的解读"
    assert E._expand_range(view, 3, cfg) == [0, 1, 2, 3, 4, 5], "回答 → 回看本轮提问与报错, 向后带验证"
    assert E._expand_range(view, 5, cfg) == [2, 3, 4, 5] and 6 not in E._expand_range(view, 5, cfg), "不跨到下一条提问"
    assert E._expand_range(view, 7, cfg) == [6, 7], "最后一轮回答带上它的提问"
    only = E._expand_range(view, 0, _cfg(neighbors=0, lookback=0))
    assert only == [0], "关闭相邻扩展后只有锚点本身"
    assert E._expand_range(_view([{"role": "user", "content": "x"}]), 0, cfg) == [0]


# ================================================================ 证据组装

def test_evidence_merges_the_answer_chain_into_one_item(ad):
    ad.add(ingest_session(), session_id="s1", extract_memory=False)
    res = ad.search("IngestWorker", top_k=100, include_memories=False)
    assert res["total"] == 1, "回答链合并成一条; 另一轮提问 (导出器) 不带入"
    item = res["results"][0]
    assert item["id"].endswith(":b0") and item["metadata"]["role"] == "user"
    assert item["metadata"]["blocks"] == [[0, 5]] and item["metadata"]["context_blocks"] == 5
    assert item["created_at"] == "2024-01-01T00:00:00Z"
    for needle in ("IngestWorker 为什么", "根因是 IngestWorker", "修复：IngestWorker.parse", "test_ingest_roundtrip passed"):
        assert needle in item["content"]
    assert "导出器" not in item["content"]
    assert item["content"].index("[user]") < item["content"].index("根因是") < item["content"].index("验证通过")
    assert set(item["metadata"]["spans"]) == {"0", "1", "2", "3", "4", "5"}


def test_evidence_dedups_blocks_and_is_stable_across_repeated_queries(ad):
    ad.add(ingest_session(), session_id="s1", extract_memory=False)
    first = ad.search("IngestWorker unescape", top_k=100, include_memories=False)
    again = ad.search("IngestWorker unescape", top_k=100, include_memories=False)
    assert [i["id"] for i in first["results"]] == [i["id"] for i in again["results"]]
    assert [i["content"] for i in first["results"]] == [i["content"] for i in again["results"]]
    covered = [b for i in first["results"] for lo, hi in i["metadata"]["blocks"] for b in range(lo, hi + 1)]
    assert len(covered) == len(set(covered)), "同一个块不能出现在两条结果里"
    scores = [i["score"] for i in first["results"]]
    assert scores == sorted(scores, reverse=True) and scores[0] == 1.0


def test_message_strategy_returns_whole_messages_without_neighbors(ad):
    ad.add(ingest_session(), session_id="s1", extract_memory=False)
    res = ad.search("IngestWorker", top_k=100, include_memories=False, strategy="message")
    assert res["total"] >= 3
    assert all(i["metadata"]["blocks"] == [[i["metadata"]["block"]] * 2] for i in res["results"])
    msgs = ingest_session()
    assert all(i["content"] == msgs[i["metadata"]["block"]]["content"] for i in res["results"])
    top = res["results"][0]
    assert top["content"] == "IngestWorker 为什么在转义路径上丢数据？"
    assert "evidence" in res and res["evidence"]["strategy"] == "message"


def test_item_and_context_budgets_bound_each_piece(ad):
    ad.add(ingest_session(), session_id="s1", extract_memory=False)
    res = ad.search("IngestWorker", top_k=100, include_memories=False,
                    strategy="evidence", budget_tokens=None)
    assert res["total"] == 1 and R.estimate_tokens(res["results"][0]["content"]) <= 1024
    small = aml_adapter.AMLMemoryAdapter(ad.vault, config={"memory": "off", "item_budget": 200, "context_budget": 80})
    try:
        item = small.search("IngestWorker", top_k=100, include_memories=False)["results"][0]
        assert R.estimate_tokens(item["content"]) <= 200 + 8 and item["metadata"]["truncated"] is True
        assert "根因是 IngestWorker" in item["content"], "预算再紧, 也要保住最近的结论句"
    finally:
        small.close()


def test_total_budget_keeps_a_contiguous_prefix_and_never_returns_nothing_for_a_fit(ad):
    ad.add(ingest_session(), session_id="s1", extract_memory=False)
    ad.add([{"role": "assistant", "timestamp": T0 + 9 * MIN, "content": "IngestWorker 的重试队列改为按租户分片。"}],
           session_id="s2", extract_memory=False)
    full = ad.search("IngestWorker", top_k=100, include_memories=False)["results"]
    tight = ad.search("IngestWorker", top_k=100, include_memories=False, budget_tokens=96)
    assert tight["trimmed"] is True and 1 <= tight["total"] <= len(full)
    assert [i["id"] for i in tight["results"]] == [i["id"] for i in full[:tight["total"]]], "取排序的连续前缀"
    assert R.estimate_tokens(full[0]["content"]) > 96, "不设预算时首条证据明显大于 96 token"
    assert all(R.estimate_tokens(i["content"]) <= 96 for i in tight["results"])
    first = tight["results"][0]
    assert "IngestWorker" in first["content"]
    assert "根因是" in first["content"] and first["metadata"]["context_blocks"] >= 1, \
        "首条装不下时以总预算为单条上限重渲染: 锚点 + 截取后的相邻上下文, 而不是只留一句提问"


def test_session_budget_limits_how_much_one_session_can_take(ad):
    cfg = {"memory": "off", "session_budget": 64, "item_budget": 64, "context_budget": 0}
    ad.evidence_config = E.EvidenceConfig.resolve(cfg, environ={})
    for n in range(3):
        ad.add([{"role": "assistant", "timestamp": T0 + n, "content": f"ledger note {n}:wal_batch about sqlite wal_batch"}],
               session_id="a", extract_memory=False)
    for n in range(3):
        ad.add([{"role": "assistant", "timestamp": T0 + 10 + n, "content": f"cache note {n}:wal_batch about redis wal_batch"}],
               session_id="b", extract_memory=False)
    res = ad.search("wal_batch", top_k=100, include_memories=False)
    per_session = {}
    for i in res["results"]:
        per_session[i["sid"]] = per_session.get(i["sid"], 0) + R.estimate_tokens(i["content"])
    assert len(res["results"]) == 6 and max(per_session.values()) <= 64 * 2, "超出软上限的会话只保留锚点摘录"


def test_evidence_ids_survive_index_rebuild_and_restart(ad):
    ad.add(ingest_session(), session_id="s1", extract_memory=False)
    before = [(i["id"], i["content"]) for i in ad.search("IngestWorker unescape", top_k=100, include_memories=False)["results"]]
    vault = ad.vault
    ad._idx._close()
    (vault / "search_index.db").unlink()            # 派生索引可删除重建, 结果必须一致
    reopened = aml_adapter.AMLMemoryAdapter(vault, config={"memory": "off"})
    try:
        after = [(i["id"], i["content"]) for i in reopened.search("IngestWorker unescape", top_k=100, include_memories=False)["results"]]
    finally:
        reopened.close()
    assert before == after and before


def test_memory_modes_off_boost_items(tmp_path):
    for mode in ("off", "boost", "items"):
        a = aml_adapter.AMLMemoryAdapter(tmp_path / mode, config={"memory": mode, "strategy": "message"})
        try:
            a.add([
                {"role": "user", "content": "IngestWorker 的批量写入一直超时，得定个方案。"},
                {"role": "assistant", "content": "决定：IngestWorker 的批量写入改为分批提交，每批 500 条。"},
            ], session_id="s1", extract_memory=True)
            a.add([{"role": "user", "content": "IngestWorker 日志里偶尔看到 wal_batch 字样，是什么意思？"},
                   {"role": "assistant", "content": "wal_batch 是写前日志的批次编号，不影响数据。"}], session_id="s2", extract_memory=True)
            res = a.search("wal_batch 批量写入", top_k=100, include_memories=(mode != "off"))
            ids = [i["id"] for i in res["results"]]
            assert len(ids) == len(set(ids))
            assert any("wal_batch" in i["content"] for i in res["results"])
            mem = [i for i in res["results"] if i["source"] == "memory"]
            if mode == "items":
                assert len(mem) == 1 and mem[0]["id"].startswith("mem_") and "每批 500 条" in mem[0]["content"], \
                    "items 模式下命中的规则记忆单独成条 (内容寻址 ID)"
            else:
                assert not mem
        finally:
            a.close()


def test_strategy_resolution_prefers_explicit_argument_then_env(monkeypatch):
    monkeypatch.delenv(R.STRATEGY_ENV, raising=False)
    assert aml_adapter.resolve_strategy(None) == "evidence"
    assert aml_adapter.resolve_strategy("Legacy ") == "legacy"
    monkeypatch.setenv(R.STRATEGY_ENV, "message")
    assert aml_adapter.resolve_strategy(None) == "message"
    assert aml_adapter.resolve_strategy("evidence") == "evidence"
    with pytest.raises(ValueError, match="strategy"):
        aml_adapter.resolve_strategy("fast")
    with pytest.raises(ValueError, match="strategy"):
        aml_adapter.TenantRouter(tempfile.mkdtemp(prefix="cv_strategy_"), strategy="turbo")


def test_short_narrative_neighbours_are_kept_whole_under_budget(ad):
    """预算均分的回归测试: 用户提问作锚、后面跟着一条长日志和三条短结论时, 结论必须整句带回。
    此前相邻预算 (512) 在各块之间均分, 长日志吃掉自己那一份, 而带着根因 / 修复 / 验证的结论句各只分到
    ~85 token 被截成半句 — dev 上完整证据率因此从 98.2 掉到 77.0, 而条目离单条上限还差一半。"""
    long_log = "$ pytest tests/test_ingest_roundtrip.py -q\n" + "\n".join(_filler(160))
    ad.add([
        {"role": "user", "timestamp": T0, "content": "IngestWorker 为什么在转义路径上丢数据？"},
        {"role": "tool", "timestamp": T0 + MIN, "content": long_log},
        {"role": "assistant", "timestamp": T0 + 2 * MIN, "content": "根因是 IngestWorker 的路径拆分没有先做 unescape。"},
        {"role": "assistant", "timestamp": T0 + 3 * MIN, "content": "修复：IngestWorker.parse 先按段拆分再逐段 unescape。"},
        {"role": "tool", "timestamp": T0 + 4 * MIN, "content": "$ pytest tests/test_ingest_roundtrip.py -q\n1 passed in 0.04s"},
        {"role": "assistant", "timestamp": T0 + 5 * MIN, "content": "验证通过：test_ingest_roundtrip passed。"},
    ], session_id="s1", extract_memory=False)
    top = ad.search("IngestWorker", top_k=100, include_memories=False)["results"][0]
    for needle in ("根因是 IngestWorker 的路径拆分没有先做 unescape。",
                   "修复：IngestWorker.parse 先按段拆分再逐段 unescape。", "验证通过：test_ingest_roundtrip passed。"):
        assert needle in top["content"], "结论句必须整句带回, 不能参与预算均分"
    assert R.estimate_tokens(top["content"]) <= 1024 + 16, "单条证据的总预算仍是硬上限"
    assert top["metadata"]["truncated"] is True and "… " in top["content"] or "…" in top["content"]


def test_fit_text_reserves_the_tail_for_conclusions_without_query_words():
    """尾部保留的回归测试: 长工具回显的结论在末尾, 且不含任何查询词 — 只按「查询命中 + 信号行」选区间会把它截掉
    (V2 fix_buried_in_tool_output: 不设预算 100% → 设预算 0%)。"""
    head = "$ python scripts/dedupe_features.py --dry-run"
    lines = [head] + _filler(200) + ["summary: run_scoped_then_rename enabled, append_enabled: false"]
    text = "\n".join(lines) + "\n"
    profile = R.QueryProfile("duplicate feature rows")
    body, spans, truncated = E.fit_text(text, 300, profile)
    assert truncated and "run_scoped_then_rename" in body and body.rstrip().endswith(lines[-1]), "末尾的结论必须带回"
    assert head in body, "开头 (命令行) 也要带回"
    assert R.estimate_tokens(body) <= 300 and _whole_lines(body, set(lines))
    assert E.ELLIPSIS in body, "中间被截掉的部分要有省略标记"


def _long_log_session(n: int = 140) -> list:
    log = "$ kubectl logs worker-7\n" + "\n".join(_filler(n))
    return [{"role": "user", "timestamp": T0, "content": "IngestWorker 为什么丢数据？"},
            {"role": "tool", "timestamp": T0 + MIN, "content": log}]


def test_anchor_yields_its_unused_budget_to_a_long_tool_output(ad):
    """锚点 (一句用户提问) 用不完的单条预算让给相邻的长工具回显: 相邻预算 512 不再是死上限
    (此前一条 ~1900 token 的日志只带回 512 token 的开头), 单条总预算仍是硬上限。"""
    ad.add(_long_log_session(), session_id="s1", extract_memory=False)
    item = ad.search("IngestWorker", top_k=10, include_memories=False)["results"][0]
    assert item["metadata"]["truncated"] is True
    tokens = R.estimate_tokens(item["content"])
    assert 512 + 200 < tokens <= 1024 + 8, f"工具回显应拿到远多于 512 token, 得到 {tokens}"


def test_first_item_over_total_budget_keeps_truncated_context(ad):
    """首条证据超出总预算时, 返回锚点 + 截取后的相邻上下文 (以总预算为单条上限), 而不是只留一句提问。"""
    ad.add(_long_log_session(), session_id="s1", extract_memory=False)
    res = ad.search("IngestWorker", top_k=10, include_memories=False, budget_tokens=400)
    top = res["results"][0]
    assert res["trimmed"] is True and R.estimate_tokens(top["content"]) <= 400
    assert top["metadata"]["context_blocks"] == 1 and "kubectl logs" in top["content"]
    assert R.estimate_tokens(top["content"]) > 300, "截取后的上下文要真的占用预算, 而不是象征性带一行"


def test_governance_multipliers_apply_before_memory_fusion(tmp_path):
    """治理与记忆投票同时开启的回归测试: 治理的固定乘数必须作用在词法分上。记忆投票会把分数换成压缩过的 RRF 位次分
    (第 1 名 0.0164、第 12 名 0.0139), 之后再乘 0.65 会把第一名直接压到最后 — 规模套件上两个开关一起打开时
    R@10 从 89.6 塌到 33.3 (第二阶段实测)。"""
    a = aml_adapter.AMLMemoryAdapter(tmp_path / "v", config={"memory": "boost", "govern": True})
    try:
        a.add([{"role": "user", "content": "wal_batch 批量写入一直超时，得定个方案。"},
               {"role": "assistant", "content": "决定：wal_batch 的批量写入改为分批提交，每批 500 条。"}],
              session_id="s0", extract_memory=True)
        # 词法分最高的一条是一次失败的尝试 (治理标记 failed_attempt, ×0.65); 其余各只提到一次查询词, 分数明显更低
        a.add([{"role": "assistant",
                "content": "尝试了 wal_batch 批量写入：wal_batch wal_batch wal_batch，没用，先放一放。"}],
              session_id="s-top", extract_memory=True)
        for n in range(10):
            a.add([{"role": "assistant", "content": f"wal_batch 说明第 {n} 条：它是写前日志的批次编号。"}],
                  session_id=f"s-{n}", extract_memory=True)
        res = a.search("wal_batch 批量写入", top_k=100)
        assert res["evidence"]["memory_hits"] >= 1, "记忆投票必须真的生效, 否则测不到两条路径的差别"
        ids = [i["id"] for i in res["results"]]
        rank = next(k for k, i in enumerate(res["results"]) if "没用，先放一放" in i["content"])
        assert 0 < rank <= 3, f"失败尝试被压到了第 {rank + 1} 位 (共 {len(ids)} 条): 乘数作用在了压缩过的 RRF 分数上"
        assert ids and "每批 500 条" in res["results"][0]["content"], "被记忆投票抬高的结论仍在最前"
    finally:
        a.close()
