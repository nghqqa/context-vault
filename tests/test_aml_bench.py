"""AML 代理评测工具链测试: 语料构建的确定性与防泄漏、指标口径、校验器把关、运行器冒烟。

评测代码独立于被测引擎 (textutil 自带分词 / 归一), 这些测试保证"尺子本身"可信。
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "benchmarks" / "aml_bench"
sys.path.insert(0, str(BENCH))
sys.path.insert(0, str(ROOT / "tools"))

import build_corpus  # noqa: E402
import metrics as M  # noqa: E402
import validate_scenarios as V  # noqa: E402

EXAMPLES = BENCH / "scenarios" / "_examples"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("fixtures")
    manifest = build_corpus.build(seed=7, all_noise_levels=True, holdout_repos=1, out_dir=out,
                                  repos_dir=EXAMPLES, quiet=True)
    corpus, labels, _m = build_corpus.load_fixtures(out)
    return out, manifest, corpus, labels


# ================================================================ 语料构建

def test_build_is_deterministic(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    m1 = build_corpus.build(seed=11, out_dir=a, repos_dir=EXAMPLES, quiet=True)
    m2 = build_corpus.build(seed=11, out_dir=b, repos_dir=EXAMPLES, quiet=True)
    assert m1["fingerprints"] == m2["fingerprints"]
    assert (a / "corpus.jsonl").read_bytes() == (b / "corpus.jsonl").read_bytes()
    m3 = build_corpus.build(seed=12, out_dir=tmp_path / "c", repos_dir=EXAMPLES, quiet=True)
    assert m3["fingerprints"] != m1["fingerprints"], "换种子必须改变划分 / 档位 / 时间戳抖动"


def test_corpus_stream_carries_no_labels_and_only_opaque_ids(built):
    _out, _manifest, corpus, labels = built
    blob = json.dumps(corpus, ensure_ascii=False)
    for leak in ('"query"', '"gold"', '"evidence"', '"key_facts"', '"scenario"', '"task_id"', '"repo_id"',
                 '"difficulty', '"expected_evidence"', '"oracle"'):
        assert leak not in blob, f"写入流泄漏了标注键: {leak}"
    for unit in corpus:
        assert set(unit) == {"unit_id", "user_id", "split", "add_requests"}
        assert unit["user_id"].startswith("u") and len(unit["user_id"]) == 17
        req_ids = [r["request_id"] for r in unit["add_requests"]]
        assert len(set(req_ids)) == len(req_ids), "同一单元内 request_id 必须唯一 (否则会触发 409 冲突)"
        for req in unit["add_requests"]:
            assert set(req) == {"request_id", "session_id", "messages"}
            assert req["request_id"].startswith("r") and req["session_id"].startswith("s")
            for m in req["messages"]:
                assert set(m) == {"role", "timestamp", "content"}
                assert isinstance(m["timestamp"], int) and m["content"]
            ts = [m["timestamp"] for m in req["messages"]]
            assert ts == sorted(ts), "消息时间戳必须随原始顺序递增"
    # 同一单元里两个不同会话不得共用 session_id (借来的背景会话可能与本任务干扰会话同名)
    for lab in labels:
        sid_first_msg = {}
        for o in lab["oracle"]:
            sids = sid_first_msg.setdefault(o["sid"], set())
            sids.add(o["req"])
        for sid, reqs in sid_first_msg.items():
            assert len(reqs) == 1 or all(
                lab["oracle"][i]["req"] in reqs for i in range(len(lab["oracle"])) if lab["oracle"][i]["sid"] == sid)


def test_gold_key_facts_are_verifiable_and_unit_isolation_holds(built):
    from textutil import norm_key
    _out, _manifest, corpus, labels = built
    by_id = {c["unit_id"]: c for c in corpus}
    assert len(by_id) == len(corpus)
    users = [c["user_id"] for c in corpus]
    assert len(set(users)) == len(users), "每个评测单元必须是独立的 user_id"
    for lab in labels:
        c = by_id[lab["unit_id"]]
        assert len(lab["oracle"]) == sum(len(r["messages"]) for r in c["add_requests"])
        for g in lab["gold"]:
            text = "\n".join(c["add_requests"][o["req"]]["messages"][o["msg"]]["content"]
                             for o in lab["oracle"] if o["ev"] in g["ev"])
            for f in g["key_facts"]:
                assert norm_key(f) in norm_key(text), (lab["task_id"], f)
                assert norm_key(f) not in norm_key(lab["query"]), "金标关键事实不得出现在 query 里"
        if lab["scenario"] == "no_relevant_history":
            assert lab["gold"] == [] and lab["misleading"]
        else:
            assert lab["gold"]


def test_noise_tiers_are_cumulative_and_levels_balanced(built):
    _out, manifest, _corpus, labels = built
    by_task = {}
    for lab in labels:
        by_task.setdefault(lab["task_id"], {})[lab["noise_level"]] = lab
    for task, levels in by_task.items():
        assert sorted(levels) == [0, 1, 2, 3, 4]
        sizes = [levels[lv]["n_messages"] for lv in range(5)]
        assert sizes == sorted(sizes) and sizes[0] < sizes[-1], (task, sizes)
        assert levels[0]["condition"] == "relevant" and levels[4]["condition"] == "noisy"
        default = levels[levels[0]["default_noise_level"]]
        assert default["is_default_unit"] and levels[0]["is_default_unit"]
        assert sum(1 for lv in levels.values() if lv["is_default_unit"]) == 2
    assert manifest["units_by_noise_level"] == {"0": 2, "1": 2, "2": 2, "3": 2, "4": 2}


def test_builder_refuses_invalid_scenarios(tmp_path):
    bad = tmp_path / "repos" / "broken-repo"
    bad.mkdir(parents=True)
    src = json.loads((EXAMPLES / "quill-pdf-renderer" / "repo.json").read_text(encoding="utf-8"))
    src["repo_id"] = "broken-repo"
    (bad / "repo.json").write_text(json.dumps(src, ensure_ascii=False), encoding="utf-8")
    task = json.loads((EXAMPLES / "quill-pdf-renderer" / "task_03_sandbox-path-check-bypass.json").read_text(encoding="utf-8"))
    task["gold_evidence"][0]["key_facts"][0] = "this fact is not in the gold message"
    (bad / "task_01_broken.json").write_text(json.dumps(task, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        build_corpus.build(out_dir=tmp_path / "out", repos_dir=tmp_path / "repos", quiet=True)
    assert "E004" in str(e.value)


# ================================================================ 指标

def _unit(messages, gold_idx, facts, query="how was it fixed"):
    """构造一个最小单元: messages → 1 个 Add 请求; gold_idx 的消息构成证据组 E1。"""
    corpus = {"unit_id": "u1", "user_id": "u1", "split": "dev",
              "add_requests": [{"request_id": "r1", "session_id": "s1", "messages": [
                  {"role": "user", "timestamp": 1, "content": c} for c in messages]}]}
    oracle = [{"ev": i, "req": 0, "msg": i, "role": "user", "kind": "gold" if i in gold_idx else "context",
               "evidence": "E1" if i in gold_idx else None, "sid": "s1", "dkind": "", "chars": len(c)}
              for i, c in enumerate(messages)]
    label = {"unit_id": "u1", "gold": ([{"evidence_id": "E1", "key_facts": facts, "ev": list(gold_idx)}] if gold_idx else []),
             "oracle": oracle, "misleading": []}
    return corpus, label


def test_metric_tiers_distinguish_session_message_and_fact_delivery():
    noise = "Unrelated chatter about the font cache eviction policy for rendered pages in the worker pool."
    report = "Rendering fails intermittently in the sandbox for uploaded files with odd names and paths."
    fix = ("Root cause: the path check compared unresolved strings. Fix: compare os.path.realpath() "
           "against SANDBOX_ROOT before opening any uploaded file in the renderer.")
    corpus, label = _unit([noise, report, fix], gold_idx={2}, facts=["os.path.realpath()", "SANDBOX_ROOT"])
    index = M.build_unit_index(corpus, label)
    # 只返回报错消息 (L1 会话命中, 但既不是金标消息也没有关键事实)
    only_report = M.evaluate_unit([{"id": "a", "content": report}], index, label)
    assert only_report["session_recall@100"] == 1.0
    assert only_report["message_recall@100"] == 0.0 and only_report["recall@100"] == 0.0
    # 返回金标消息但摘录截掉了关键事实: L2 命中, L3 不算
    truncated = M.evaluate_unit([{"id": "b", "content": fix[:60]}], index, label)
    assert truncated["message_recall@100"] == 1.0
    assert truncated["recall@100"] == 0.0 and truncated["mrr@10"] == 0.0
    assert truncated["grade_counts"] == {"gold_no_fact": 1}
    # 完整返回: L3 命中
    full = M.evaluate_unit([{"id": "c", "content": noise}, {"id": "d", "content": fix}], index, label)
    assert full["recall@1"] == 0.0 and full["recall@5"] == 1.0 and full["recall@10"] == 1.0
    assert full["recall@100"] == 1.0 and full["fact_recall@100"] == 1.0
    assert full["mrr@10"] == 0.5 and full["precision@5"] == 0.2
    assert full["ndcg@10"] == pytest.approx((3.0 / math.log2(3)) / 3.0, rel=1e-9)   # 单证据组: 位次 2 的 grade-2 条目
    assert [d["rank"] for d in full["fact_delivery"]] == [2, 2]


def test_metric_empty_gold_unit_is_excluded_and_reported_separately():
    corpus, label = _unit(["Some unrelated history about deployments and rollbacks."], gold_idx=set(), facts=[])
    res = M.evaluate_unit([], M.build_unit_index(corpus, label), label)
    assert res["no_gold"] and res["empty_return"]
    assert "recall@100" not in res
    summary = M.summarize([res])
    assert summary["gold_units"] == 0 and summary["no_gold_empty_return_rate"] == 1.0
    assert "recall@100" not in summary


def test_attribution_ignores_foreign_and_unattributable_content():
    corpus, label = _unit(["alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu",
                           "one two three four five six seven eight nine ten eleven twelve"],
                          gold_idx={1}, facts=["seven eight"])
    index = M.build_unit_index(corpus, label)
    assert M.attribute("one two three four five six seven eight", index)[0] == 1
    assert M.attribute("completely different tokens that appear nowhere in the unit at all", index)[0] is None
    assert M.estimate_tokens("abcd" * 4) == 4 and M.estimate_tokens("中文事实") == 4


def test_percentile_uses_nearest_rank():
    assert M.percentile([], 50) is None
    assert M.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 50) == 5
    assert M.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 95) == 10
    assert M.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 99) == 10


def test_paired_noise_robustness():
    base = {"task_id": "t", "no_gold": False, "fact_recall@100": 0.8, "recall@10": 1.0}
    rows = [{**base, "unit_id": "a", "condition": "relevant"},
            {**base, "unit_id": "b", "condition": "noisy", "fact_recall@100": 0.4, "recall@10": 0.5}]
    out = M.paired_noise(rows)
    assert out["pairs"] == 1 and out["robustness_ratio"] == pytest.approx(0.5)
    assert out["mean_delta_noisy_minus_relevant"] == pytest.approx(-0.4)
    assert out["recall10_fully_solved_relevant_dropped_under_noise"] == 1.0


# ================================================================ 校验器

def test_validator_accepts_examples_and_rejects_a_fabricated_tag(tmp_path):
    repo_dir = EXAMPLES / "quill-pdf-renderer"
    errors, warnings, _ = V.validate_repo(*V.load_repo(repo_dir)[:1], V.load_repo(repo_dir)[1], min_tasks=1)
    assert errors == [] and warnings == []
    repo, tasks = V.load_repo(repo_dir)
    path, task = tasks[0]
    broken = json.loads(json.dumps(task))
    broken["difficulty_tags"].append("vocabulary_mismatch")      # 示例的 query 与金标大量重合, 不满足该标签
    errors, _w, _s = V.validate_repo(repo, [(path, broken)], min_tasks=1)
    assert any("E008" in e and "vocabulary_mismatch" in e for e in errors)


def test_validator_requires_a_gold_only_delta_fact(tmp_path):
    """金标必须至少有一条只存在于金标的关键事实 (delta): 把全部 delta 事实都塞进干扰会话 → E005。"""
    repo, tasks = V.load_repo(EXAMPLES / "lantern-rtc-signaling")
    path, task = tasks[0]
    leaky = json.loads(json.dumps(task))
    stale = next(d for d in leaky["distractors"] if d["hardness"] == "stale")
    leaked = [f for e in leaky["gold_evidence"] for f in e["key_facts"]
              if f not in leaky["query"] and f not in stale["messages"][1]["content"]]
    stale["messages"][1]["content"] += " " + "；".join(leaked) + "。"
    errors, _w, _s = V.validate_repo(repo, [(path, leaky)], min_tasks=1)
    assert any("E005" in e and "delta" in e for e in errors), errors


# ================================================================ 运行器冒烟 (真实 HTTP, 仅 4 个单元)

def test_run_bench_smoke_on_exemplars(tmp_path):
    import run_bench
    results = tmp_path / "results"
    real_ledger = BENCH / "results" / "holdout_runs.jsonl"
    ledger_before = real_ledger.read_bytes() if real_ledger.is_file() else None
    argv = ["--scenarios", str(EXAMPLES), "--split", "holdout", "--limit", "4", "--results-dir", str(results),
            "--variants", "keyword", "bm25", "cv-default", "cv-aml"]
    assert run_bench.main(argv) == 0
    out = next(results.iterdir())
    res = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert (out / "report.md").is_file() and (out / "metrics.csv").is_file() and (out / "units.csv").is_file()
    assert set(res["summary"]) == {"keyword", "bm25", "cv-default", "cv-aml", "cv-aml-nomem"}
    assert res["meta"]["units_evaluated"] == 4 and res["meta"]["git_commit"]
    assert res["attribution_parity"]["cv-aml"]["agreement_rate"] == 1.0
    assert res["attribution_parity"]["cv-aml-restart"]["restart_parity_rate"] == 1.0
    assert res["summary"]["keyword"]["all"]["recall@100"] == 1.0
    assert res["summary"]["keyword"]["by_tag"], "逐单元记录必须带困难标签, 否则按标签分项为空"
    for key in ("CV_EMBEDDINGS_URL", "CV_EMBEDDINGS_MODEL", "CV_EMBEDDINGS_KEY"):
        assert key not in os.environ, "运行器结束后不得残留 Embedding 环境变量"
    assert (results / "holdout_runs.jsonl").is_file(), "评估 holdout 必须留痕"
    ledger_after = real_ledger.read_bytes() if real_ledger.is_file() else None
    assert ledger_after == ledger_before, "冒烟 / 自测不得改动真实 holdout 账本"


def test_engine_never_references_benchmark_identifiers():
    """防作弊守卫: 被测引擎代码里不得出现本评测的标识 / 路径 / 标签 (禁止针对 Benchmark 做特判)。"""
    banned = ("aml_bench", "aml-proxy", "key_facts", "gold_evidence", "no_relevant_history", "vocabulary_mismatch",
              "tool_log_buried", "stale_stronger", "difficulty_tags", "CAMBench", "cambench")
    hits = []
    for path in (ROOT / "tools").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        hits += [f"{path.name}:{b}" for b in banned if b in text]
    assert not hits, f"引擎代码出现了评测标识: {hits}"
