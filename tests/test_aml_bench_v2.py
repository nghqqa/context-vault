"""Benchmark V2 测试 — 高难任务套件与规模压力套件的结构、隔离与可复现性。

V1 的冻结语料不受影响 (build_corpus 的 V1 输出逐字节不变由 tests/test_aml_bench.py 的确定性测试守卫)。
"""
from __future__ import annotations

import filecmp
import hashlib
import json
import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "benchmarks" / "aml_bench"
sys.path.insert(0, str(BENCH))
sys.path.insert(0, str(ROOT / "tools"))

import build_corpus  # noqa: E402
import build_v2  # noqa: E402
import validate_v2 as V2  # noqa: E402
import validate_scenarios as V  # noqa: E402
from textutil import norm_key  # noqa: E402


@pytest.fixture(scope="module")
def v2_built(tmp_path_factory):
    out = tmp_path_factory.mktemp("v2") / "fixtures"
    manifest = build_v2.build_v2(out_dir=out, quiet=True)
    return out, manifest


def test_v2_scenarios_validate_with_at_least_forty_tasks_in_fifteen_families():
    errors, _warnings, summary = V2.validate_v2(V2.SCENARIOS_V2)
    assert not errors, errors[:5]
    assert summary["tasks"] >= 40 and summary["repos"] == 8
    assert set(summary["families"]) == set(V2.FAMILIES) and min(summary["families"].values()) >= 2
    assert summary["languages"] == {"en": 4, "zh": 4}
    assert set(summary["no_answer_types"]) == {"none", "similar_error_no_fix", "only_stale_or_failed"}
    assert min(summary["no_answer_types"].values()) >= 2


def test_v2_tasks_are_hard_for_structural_reasons_not_declaration():
    """每个任务的困难族都有可计算的结构条件; 把任务改回「简单」形态时校验器必须报错。"""
    errors, _w, _s = V2.validate_v2(V2.SCENARIOS_V2)
    assert not errors
    repo_dir = V.iter_repos(V2.SCENARIOS_V2)[0]
    repo, tasks = V.load_repo(repo_dir)
    for _path, task in tasks:
        probe = json.loads(json.dumps(task))
        probe["family"] = "three_session_conclusion"          # 声明一个结构上不成立的族
        e, _w, _st = V2.validate_v2_task(repo, probe)
        if task["family"] != "three_session_conclusion" and task["scenario"] != "no_relevant_history":
            assert any("V203" in x for x in e), task["task_slug"]


def test_v2_corpus_is_deterministic_and_split_by_repo_family(v2_built, tmp_path):
    out, manifest = v2_built
    again = tmp_path / "again"
    m2 = build_v2.build_v2(out_dir=again, quiet=True)
    for name in ("corpus.jsonl", "labels.jsonl"):
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == \
            hashlib.sha256((again / name).read_bytes()).hexdigest()
    assert manifest["units"] == m2["units"] == 80 and manifest["default_units"] == 80
    dev, holdout = manifest["by_split_detail"]["dev"], manifest["by_split_detail"]["holdout"]
    assert set(dev["families"]) == set(V2.FAMILIES), "dev 必须覆盖全部 15 个困难族 (调参只在这里做)"
    assert dev["units"] >= 40 and holdout["units"] >= 20
    assert dev["languages"]["en"] > 0 and dev["languages"]["zh"] > 0
    assert holdout["languages"]["en"] > 0 and holdout["languages"]["zh"] > 0
    assert set(manifest["holdout_repos"]) == set(build_v2.V2_HOLDOUT_REPOS)
    assert not (set(build_v2.V2_HOLDOUT_REPOS) & {r for r, s in build_v2.V2_SPLIT.items() if s == "dev"})
    # dev / holdout 按仓库隔离: 同一仓库的任务只落一侧
    labels = [json.loads(l) for l in (out / "labels.jsonl").read_text(encoding="utf-8").splitlines() if l]
    side = {}
    for lab in labels:
        side.setdefault(lab["repo_id"], set()).add(lab["split"])
    assert all(len(s) == 1 for s in side.values())


def test_v2_corpus_stream_carries_no_labels_and_every_family_is_labelled(v2_built):
    out, _m = v2_built
    corpus = [json.loads(l) for l in (out / "corpus.jsonl").read_text(encoding="utf-8").splitlines() if l]
    labels = {lab["unit_id"]: lab for lab in
              (json.loads(l) for l in (out / "labels.jsonl").read_text(encoding="utf-8").splitlines() if l)}
    blob = json.dumps(corpus, ensure_ascii=False)
    for leak in ('"query"', '"gold"', '"evidence"', '"key_facts"', '"scenario"', '"task_id"', '"repo_id"',
                 '"difficulty', '"expected_evidence"', '"oracle"', '"family"', '"no_answer_type"', '"misleading"'):
        assert leak not in blob, f"写入流泄漏了标注键: {leak}"
    for c in corpus:
        assert set(c) == {"unit_id", "user_id", "split", "add_requests"}
        assert c["unit_id"] in labels and labels[c["unit_id"]]["family"] in V2.FAMILIES
    assert all("family" in lab for lab in labels.values())


def test_scale_suite_buries_a_needle_in_exactly_n_sessions_without_leaking_facts(tmp_path):
    out = tmp_path / "scale"
    manifest = build_v2.build_scale(out_dir=out, sizes=(10, 50), needles=4, quiet=True)
    assert manifest["pool_sessions"] > 500
    for n in (10, 50):
        corpus, labels, _m = build_v2.load_scale(out, n)
        assert len(corpus) == len(labels) == 4
        for c, lab in zip(corpus, labels):
            sids = {r["session_id"] for r in c["add_requests"]}
            assert len(sids) == n, f"规模 {n}: 实际 {len(sids)} 条会话"
            assert lab["suite"] == "scale" and lab["split"] == "dev" and lab["n_sessions"] == n
            assert lab["gold"], "针必须带金标"
            # 任何被借来的会话都不包含针的关键事实
            gold_sids = {lab["oracle"][ev]["sid"] for g in lab["gold"] for ev in g["ev"]}
            facts = {norm_key(f) for g in lab["gold"] for f in g["key_facts"]}
            for req in c["add_requests"]:
                if req["session_id"] in gold_sids:
                    continue
                for m in req["messages"]:
                    low = norm_key(m["content"])
                    assert not any(f in low for f in facts), "背景会话里出现了针的关键事实"
    a = build_v2.load_scale(out, 10)[0]
    out2 = tmp_path / "scale2"
    build_v2.build_scale(out_dir=out2, sizes=(10,), needles=4, quiet=True)
    assert a == build_v2.load_scale(out2, 10)[0], "规模套件按种子逐字节可复现"


def test_authoring_scripts_reproduce_the_committed_task_files(tmp_path, monkeypatch):
    """提交的任务 JSON 必须能由 _authoring 下的编写脚本逐字节重建 (来源可检查, 不是手改出来的)。"""
    authoring = V2.SCENARIOS_V2 / "_authoring"
    sys.path.insert(0, str(authoring))
    import common
    out = tmp_path / "repos"
    monkeypatch.setattr(common, "REPOS", out)
    for name in sorted(p for p in os.listdir(authoring) if p.startswith("repo_") and p.endswith(".py")):
        mod = __import__(name[:-3])
        common.write_repo(mod.REPO, mod.REPO_TASKS)
    committed = V2.SCENARIOS_V2 / "repos"
    files = sorted(p.relative_to(committed) for p in committed.rglob("*.json"))
    assert len(files) == 48       # 8 个 repo.json + 40 个任务
    for rel in files:
        # 兼容 Windows core.autocrlf=true 检出产生的 CRLF 行尾差异 (Git 索引内仍为 LF)
        got = (committed / rel).read_bytes().replace(b"\r\n", b"\n")
        exp = (out / rel).read_bytes().replace(b"\r\n", b"\n")
        assert got == exp, f"{rel} 与编写脚本的输出不一致"


def test_v1_corpus_output_is_unchanged_by_the_v2_hooks(tmp_path):
    """build_corpus 为 V2 加的两个钩子 (preloaded / split_map / family 透传) 不得改变 V1 的输出。"""
    ref = tmp_path / "v1a"
    m1 = build_corpus.build(seed=20261220, out_dir=ref, quiet=True)
    corpus = (ref / "corpus.jsonl").read_bytes()
    labels = (ref / "labels.jsonl").read_bytes()
    assert m1["units"] == 320 and b'"family"' not in labels and b'"family"' not in corpus
