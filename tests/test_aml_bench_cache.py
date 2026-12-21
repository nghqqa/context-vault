"""Benchmark 语料缓存一致性与故障恢复测试 (小型临时语料与独立缓存目录)。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "benchmarks" / "aml_bench"
sys.path.insert(0, str(BENCH))
sys.path.insert(0, str(ROOT / "tools"))

import build_corpus  # noqa: E402
import build_v2  # noqa: E402
import run_bench  # noqa: E402

EXAMPLES = BENCH / "scenarios" / "_examples"


def _make_args(**over) -> argparse.Namespace:
    base = dict(
        suite="v1",
        seed=101,
        noise="default",
        chunk_policy="official",
        rebuild=False,
        scenarios=str(EXAMPLES),
        fixtures_dir=None,
        scale_size=10,
        top_k=10,
        split="dev",
        variants=["keyword"],
        primary="keyword",
    )
    base.update(over)
    return argparse.Namespace(**base)


def test_cache_hit_and_invalidation_dimensions(tmp_path):
    cache = tmp_path / "v1_cache"
    scenarios = tmp_path / "scenarios"
    shutil.copytree(EXAMPLES, scenarios)

    # 1. 首次构建
    _c, _l, m1, ci1 = run_bench.ensure_fixtures(_make_args(scenarios=str(scenarios), fixtures_dir=str(cache)))
    assert ci1["cache_hit"] is False and ci1["cache_rebuilt"] is True
    assert "manifest_missing" in ci1["rebuild_reason"]

    # 2. 相同参数命中缓存
    _c, _l, m2, ci2 = run_bench.ensure_fixtures(_make_args(scenarios=str(scenarios), fixtures_dir=str(cache)))
    assert ci2["cache_hit"] is True and ci2["cache_rebuilt"] is False
    assert ci2["rebuild_reason"] == []
    assert m2["fingerprints"] == m1["fingerprints"]

    # 3. 改变 seed → 缓存失效并重建
    _c, _l, m3, ci3 = run_bench.ensure_fixtures(_make_args(seed=202, scenarios=str(scenarios), fixtures_dir=str(cache)))
    assert ci3["cache_rebuilt"] is True and any(r.startswith("seed:") for r in ci3["rebuild_reason"])
    assert m3["seed"] == 202 and m3["fingerprints"] != m1["fingerprints"]

    # 4. 改变 chunk_policy → 缓存失效
    _c, _l, m4, ci4 = run_bench.ensure_fixtures(
        _make_args(seed=202, chunk_policy="session", scenarios=str(scenarios), fixtures_dir=str(cache))
    )
    assert ci4["cache_rebuilt"] is True and any(r.startswith("chunk_policy:") for r in ci4["rebuild_reason"])
    assert m4["chunk_policy"] == "session"

    # 5. 改变 noise 档位 → 缓存失效
    _c, _l, m5, ci5 = run_bench.ensure_fixtures(
        _make_args(seed=202, chunk_policy="session", noise="all", scenarios=str(scenarios), fixtures_dir=str(cache))
    )
    assert ci5["cache_rebuilt"] is True and any(r.startswith("all_noise_levels:") for r in ci5["rebuild_reason"])
    assert m5["all_noise_levels"] is True

    # 6. 修改场景源文件 (仅改描述文本, 保持合法 schema) → source_fingerprint 失效
    repo_json = next(scenarios.rglob("repo.json"))
    data = json.loads(repo_json.read_text(encoding="utf-8"))
    data["description"] = (data.get("description") or "") + " [cache-invalidation-probe]"
    repo_json.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    _c, _l, m6, ci6 = run_bench.ensure_fixtures(
        _make_args(seed=202, chunk_policy="session", noise="all", scenarios=str(scenarios), fixtures_dir=str(cache))
    )
    assert ci6["cache_rebuilt"] is True and any(r.startswith("source_fingerprint:") for r in ci6["rebuild_reason"])
    assert m6["source_fingerprint"] != m5["source_fingerprint"]

    # 7. --rebuild 强制重建
    _c, _l, _m7, ci7 = run_bench.ensure_fixtures(
        _make_args(seed=202, chunk_policy="session", noise="all", rebuild=True,
                   scenarios=str(scenarios), fixtures_dir=str(cache))
    )
    assert ci7["cache_rebuilt"] is True and ci7["rebuild_reason"] == ["forced_rebuild"]


def test_corrupt_missing_and_interrupted_cache_recovery(tmp_path):
    cache = tmp_path / "recover"
    args = _make_args(fixtures_dir=str(cache))
    run_bench.ensure_fixtures(args)

    # manifest 缺失
    (cache / "manifest.json").unlink()
    _c, _l, _m, ci = run_bench.ensure_fixtures(args)
    assert ci["cache_rebuilt"] is True and "manifest_missing" in ci["rebuild_reason"]

    # manifest 损坏
    (cache / "manifest.json").write_text("{broken json", encoding="utf-8")
    _c, _l, _m, ci = run_bench.ensure_fixtures(args)
    assert ci["cache_rebuilt"] is True and "manifest_corrupt" in ci["rebuild_reason"]

    # 语料文件部分缺失
    (cache / "labels.jsonl").unlink()
    _c, _l, _m, ci = run_bench.ensure_fixtures(args)
    assert ci["cache_rebuilt"] is True and "missing_file:labels.jsonl" in ci["rebuild_reason"]

    # 构建中断 (corpus.jsonl 被截断, 与 manifest 指纹不一致)
    orig = (cache / "corpus.jsonl").read_bytes()
    (cache / "corpus.jsonl").write_bytes(orig[: max(1, len(orig) // 2)])
    _c, _l, _m, ci = run_bench.ensure_fixtures(args)
    assert ci["cache_rebuilt"] is True and "fingerprint_mismatch:corpus.jsonl" in ci["rebuild_reason"]
    assert (cache / "corpus.jsonl").read_bytes() == orig


def test_v1_v2_and_scale_caches_are_isolated(tmp_path):
    v1_dir = tmp_path / "v1"
    v2_dir = tmp_path / "v2"
    sc_dir = tmp_path / "scale"

    _c1, _l1, m1, ci1 = run_bench.ensure_fixtures(_make_args(suite="v1", seed=303, fixtures_dir=str(v1_dir)))
    _c2, _l2, m2, ci2 = run_bench.ensure_fixtures(_make_args(suite="v2", seed=404, fixtures_dir=str(v2_dir)))
    assert ci1["cache_rebuilt"] and ci2["cache_rebuilt"]
    assert m1["generator"] != m2["generator"]
    assert m1["seed"] == 303 and m2["seed"] == 404

    # 用 v2 缓存目录请求 v1 不会静默复用 v2
    _c, _l, m_re, ci_re = run_bench.ensure_fixtures(_make_args(suite="v1", seed=404, fixtures_dir=str(v2_dir)))
    assert ci_re["cache_rebuilt"] is True and any(r.startswith("generator:") for r in ci_re["rebuild_reason"])
    assert m_re["generator"] == build_corpus.GENERATOR_VERSION

    # scale 不同 size 互不污染: 先建 size=10, 再建 size=50, 再读 size=10 仍命中缓存
    _cs10, _ls10, ms10, cis10 = run_bench.ensure_fixtures(
        _make_args(suite="scale", scale_size=10, seed=505, fixtures_dir=str(sc_dir))
    )
    _cs50, _ls50, ms50, cis50 = run_bench.ensure_fixtures(
        _make_args(suite="scale", scale_size=50, seed=505, fixtures_dir=str(sc_dir))
    )
    _cs10b, _ls10b, _ms10b, cis10b = run_bench.ensure_fixtures(
        _make_args(suite="scale", scale_size=10, seed=505, fixtures_dir=str(sc_dir))
    )
    assert cis10["cache_rebuilt"] and cis50["cache_rebuilt"] and cis10b["cache_hit"]
    assert ms10["sessions"] == 10 and ms50["sessions"] == 50
    # 修改 size=10 的 seed 会只重建 size=10, 不破坏 size=50
    _cs10c, _ls10c, ms10c, cis10c = run_bench.ensure_fixtures(
        _make_args(suite="scale", scale_size=10, seed=606, fixtures_dir=str(sc_dir))
    )
    _cs50b, _ls50b, ms50b, cis50b = run_bench.ensure_fixtures(
        _make_args(suite="scale", scale_size=50, seed=505, fixtures_dir=str(sc_dir))
    )
    assert cis10c["cache_rebuilt"] and ms10c["seed"] == 606
    assert cis50b["cache_hit"] and ms50b["seed"] == 505


def test_run_meta_records_requested_and_actual_seed_and_cache_status(tmp_path):
    cache = tmp_path / "meta_cache"
    results = tmp_path / "meta_results"
    argv = [
        "--suite", "v1", "--split", "all", "--limit", "2",
        "--seed", "707", "--scenarios", str(EXAMPLES),
        "--fixtures-dir", str(cache), "--results-dir", str(results),
        "--ledger-dir", str(tmp_path / "ledger"),
        "--variants", "keyword", "--primary", "keyword",
    ]
    assert run_bench.main(argv) == 0
    first_dir = sorted(results.iterdir())[0]
    res1 = json.loads((first_dir / "results.json").read_text(encoding="utf-8"))
    meta1 = res1["meta"]
    assert meta1["requested_seed"] == 707
    assert meta1["actual_corpus_seed"] == 707
    assert meta1["corpus_fingerprint"]
    assert meta1["generator_version"] == build_corpus.GENERATOR_VERSION
    assert meta1["cache_hit"] is False and meta1["cache_rebuilt"] is True

    # 第二次相同参数: 命中缓存
    assert run_bench.main(argv + ["--tag", "hit"]) == 0
    second_dir = sorted(p for p in results.iterdir() if p.name.endswith("-hit"))[0]
    meta2 = json.loads((second_dir / "results.json").read_text(encoding="utf-8"))["meta"]
    assert meta2["requested_seed"] == 707 and meta2["actual_corpus_seed"] == 707
    assert meta2["cache_hit"] is True and meta2["cache_rebuilt"] is False
    assert meta2["rebuild_reason"] == []
