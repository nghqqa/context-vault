"""Benchmark V2 语料构建: 高难任务套件 (scenarios_v2) 与独立的规模压力套件。

    python benchmarks/aml_bench/build_v2.py                 # 高难任务套件 → fixtures_v2/
    python benchmarks/aml_bench/build_v2.py --scale         # 规模压力套件 → fixtures_scale/<N 会话>/
    python benchmarks/aml_bench/build_v2.py --all

高难任务套件复用 V1 的构建器 (build_corpus.build): 相同的分块、噪声档位、标识符哈希与防泄漏规则, 只是换了任务源、
种子与输出目录, 并有独立的 dev / holdout 划分 (按仓库, 与 V1 互不影响) 和独立的 holdout 账本。

规模压力套件是**另一套**评测单元, 与人工语义质量集分开报告: 以若干个 V2 dev 任务作为「针」, 用程序化生成的
背景会话把它埋起来 (10 / 50 / 100 / 500 条历史会话)。背景来自其它任务的会话 (V2 + V1 的合成场景) 以及由针自身的
非金标工具日志派生的近重复日志 (改数字、改标识符、打乱行序), 全部按种子可复现; 任何包含针的关键事实的会话都会被
剔除。它回答的是「候选变多之后还能不能找到」, 不回答语义难度。
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_corpus  # noqa: E402
import synth  # noqa: E402
import validate_scenarios as V  # noqa: E402
import validate_v2 as V2  # noqa: E402
from textutil import norm_key  # noqa: E402

GENERATOR_V2_VERSION = "aml-proxy-corpus/2 (V2 hard tasks)"
GENERATOR_SCALE_VERSION = "aml-proxy-scale/1"
SCENARIOS_V2 = V2.SCENARIOS_V2
FIXTURES_V2 = HERE / "fixtures_v2"
FIXTURES_SCALE = HERE / "fixtures_scale"
SCALE_SIZES = (10, 50, 100, 500)
SCALE_NEEDLES = 8
V2_SEED = 20261221


def scale_source_fingerprint() -> str:
    """规模套件同时使用 V2 针与 V1 背景池, 指纹合并两侧场景源。"""
    h = hashlib.sha256()
    h.update(build_corpus.source_fingerprint(SCENARIOS_V2).encode("ascii"))
    h.update(b"|")
    h.update(build_corpus.source_fingerprint(HERE / "scenarios" / "repos").encode("ascii"))
    return h.hexdigest()
# dev / holdout 按仓库划分, 人工指定而不是按种子抽取, 目的: dev 覆盖全部 15 个困难族 (调参用),
# holdout 取中英文各一个仓库、共 10 个任务 20 个单元, 只在最终配置确定后跑一次。两边的仓库没有任何交集。
V2_SPLIT = {
    "ferry-toll-billing": "dev", "xinghuo-alert-desk": "holdout", "larkfield-notes-sync": "holdout",
    "qingshan-inventory": "dev", "granary-feature-pipeline": "dev", "pinegap-device-ota": "dev",
    "spruce-docs-builder": "dev", "weian-access-hub": "dev",
}
V2_HOLDOUT_REPOS = sorted(r for r, s in V2_SPLIT.items() if s == "holdout")


def _load_all() -> list:
    """[(repo_dir, repo, tasks)] — 先整体校验, 有错误就拒绝构建。"""
    errors, _w, summary = V2.validate_v2(SCENARIOS_V2)
    if errors:
        raise SystemExit("V2 场景校验失败, 先修复再构建:\n  " + "\n  ".join(errors[:40]))
    loaded = []
    for repo_dir in V.iter_repos(SCENARIOS_V2):
        loaded.append((repo_dir, *V.load_repo(repo_dir)))
    return loaded


def build_v2(seed: int = V2_SEED, all_noise_levels: bool = False, policy: str = "official",
             out_dir: Path = FIXTURES_V2, quiet: bool = False) -> dict:
    loaded = _load_all()
    manifest = build_corpus.build(seed=seed, all_noise_levels=all_noise_levels,
                                  holdout_repos=len(V2_HOLDOUT_REPOS), policy=policy, out_dir=out_dir,
                                  quiet=True, repos_dir=SCENARIOS_V2, preloaded=loaded, split_map=V2_SPLIT)
    labels = [json.loads(l) for l in (out_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines() if l]
    manifest = dict(manifest)
    manifest["generator"] = GENERATOR_V2_VERSION
    manifest["corpus_schema_version"] = build_corpus.CORPUS_SCHEMA_VERSION
    manifest["suite"] = "v2"
    manifest["holdout_repos_n"] = len(V2_HOLDOUT_REPOS)
    by_split = {}
    for side in ("dev", "holdout"):
        rows = [r for r in labels if r["split"] == side]
        by_split[side] = {"units": len(rows), "tasks": len({(r["repo_id"], r["task_id"]) for r in rows}),
                          "families": dict(sorted(Counter(r.get("family") for r in rows if r.get("family")).items())),
                          "no_answer_types": dict(Counter(r.get("no_answer_type") for r in rows if r.get("no_answer_type"))),
                          "languages": dict(Counter(r["language"] for r in rows))}
    manifest["by_split_detail"] = by_split
    build_corpus.atomic_write_text(out_dir / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1) + "\n")
    if not quiet:
        print(json.dumps({k: manifest[k] for k in ("units", "units_by_split", "default_units", "words_per_unit",
                                                   "holdout_repos")}, ensure_ascii=False, indent=1))
        print(json.dumps(by_split, ensure_ascii=False, indent=1))
    return manifest


# ================================================================ 规模压力套件

def _perturb_log(text: str, rng: random.Random, tag: str) -> str:
    """近重复日志: 改数字、给标识符加后缀、打乱行序 (保持可读, 但与原文不再逐字相同)。"""
    def digits(m):
        tok = m.group(0)
        if "." in tok or len(tok) >= 9:          # 版本号、长编号保持原样
            return tok
        return str(int(tok) + rng.randint(1, 97))

    body = re.sub(r"\b\d+(\.\d+)?\b", digits, text)
    body = re.sub(r"\b([A-Za-z_][A-Za-z0-9_]{3,})\b", lambda m: m.group(1) + "_" + tag if rng.random() < 0.3 else m.group(1), body)
    lines = body.split("\n")
    if len(lines) > 6:
        head, tail = lines[:2], lines[2:]
        rng.shuffle(tail)
        lines = head + tail
    return "\n".join(lines)


def build_scale_unit(task: dict, repo: dict, n_sessions: int, pool: list, seed: int, policy: str,
                     split: str = "dev") -> tuple:
    """针任务 + (n_sessions - 自带会话数) 条背景 → 一个评测单元 (Add 请求流 + 标签)。"""
    unit_hash = build_corpus._h("scale", seed, repo["repo_id"], task["task_slug"], n_sessions)[:14]
    user_id = "u" + build_corpus._h("user", unit_hash)[:16]
    rng = random.Random(int(build_corpus._h("rng", unit_hash)[:12], 16))
    delta = {norm_key(f) for e in task["gold_evidence"] for f in e["key_facts"]} | \
            {norm_key(f) for e in task["gold_evidence"] for f in e["key_facts"] if norm_key(f) not in norm_key(task["query"])}
    own = [{"session": s, "origin": "history", "dkind": ""} for s in task["history"]]
    own += [{"session": d, "origin": "distractor", "dkind": d.get("kind", "")} for d in task["distractors"]]
    gold_text = "\n".join(g[3] for g in V.gold_messages(task))
    n_noise = max(1, n_sessions // 20)                    # 5% 是近重复日志
    noise_msgs = [m["content"] for s in task["history"] for _i, m in V.iter_messages(s)
                  if m.get("role") == "tool" and not m.get("evidence_id") and len(m["content"]) > 200]
    noise = []
    for k in range(min(n_noise, len(noise_msgs))):
        body = _perturb_log(noise_msgs[k], rng, f"n{k}")
        if any(d in norm_key(body) for d in delta):
            continue
        noise.append({"session": {"session_id": f"z{k}", "title": "near-duplicate log", "started_ts": None,
                                 "messages": [{"role": "tool", "content": body},
                                              {"role": "assistant", "content": f"这份日志来自第 {k + 1} 次复跑，和上一次的输出只有细节差别。"}]},
                      "origin": "distractor", "dkind": "tool_log_noise"})
    sessions = list(own) + noise
    cand = [s for s in pool if s is not task and not any(d in norm_key(V.session_text(s)) for d in delta)
            and V.session_text(s) not in gold_text]
    rng.shuffle(cand)
    for s in cand:
        if len(sessions) >= n_sessions:
            break
        sessions.append({"session": s, "origin": "background", "dkind": ""})
    for i, s in enumerate(sessions):
        s["ts"] = build_corpus.session_ts(s["session"], i)
        s["order"] = i
    sessions.sort(key=lambda s: (s["ts"], s["order"]))
    for i, s in enumerate(sessions):
        s["sid"] = "s" + build_corpus._h("sess", unit_hash, i)[:12]
    add_requests, oracle = [], []
    gold_by_evidence: dict = {}
    for sess in sessions:
        sid = sess["sid"]
        messages = [m for _i, m in V.iter_messages(sess["session"])]
        ts_cursor = sess["ts"]
        stamped = []
        for m in messages:
            role = str(m.get("role") or "user")
            ts_cursor += rng.randint(2, 20) * 1000 if role == "tool" else rng.randint(20, 260) * 1000
            stamped.append({"role": role, "timestamp": ts_cursor, "content": str(m.get("content") or "")})
        for c_i, chunk in enumerate(build_corpus.chunk_session(stamped, policy)):
            req_index = len(add_requests)
            add_requests.append({"request_id": "r" + build_corpus._h("req", unit_hash, sid, c_i)[:14],
                                 "session_id": sid, "messages": chunk})
            for m_i, m in enumerate(chunk):
                src = messages[m_i]
                evidence = src.get("evidence_id") if sess["origin"] == "history" else None
                ev = len(oracle)
                oracle.append({"ev": ev, "req": req_index, "msg": m_i, "role": m["role"],
                               "kind": "gold" if evidence else sess["origin"], "evidence": evidence, "sid": sid,
                               "dkind": sess["dkind"], "chars": len(m["content"])})
                if evidence:
                    gold_by_evidence.setdefault(evidence, []).append(ev)
    gold = [{"evidence_id": e["evidence_id"], "key_facts": list(e["key_facts"]), "ev": gold_by_evidence.get(e["evidence_id"], [])}
            for e in task.get("gold_evidence") or []]
    words = sum(build_corpus.word_count(m["content"]) for r in add_requests for m in r["messages"])
    corpus = {"unit_id": unit_hash, "user_id": user_id, "split": split, "add_requests": add_requests}
    labels = {"unit_id": unit_hash, "user_id": user_id, "split": split, "repo_id": repo["repo_id"],
              "task_id": task["task_slug"], "language": repo.get("language"), "scenario": task["scenario"],
              "task_type": task["task_type"], "difficulty": task["difficulty"], "difficulty_tags": list(task["difficulty_tags"]),
              "condition": "scale", "noise_level": 0, "default_noise_level": 0, "is_default_unit": True,
              "chunk_policy": policy, "query": task["query"], "expected_evidence": task["expected_evidence"],
              "gold": gold, "oracle": oracle, "misleading": [], "family": task.get("family"),
              "no_answer_type": task.get("no_answer_type"), "suite": "scale", "n_sessions": n_sessions,
              "n_requests": len(add_requests), "n_messages": len(oracle), "words": words}
    return corpus, labels


def build_scale(seed: int = V2_SEED, sizes=SCALE_SIZES, needles: int = SCALE_NEEDLES, policy: str = "official",
                out_dir: Path = FIXTURES_SCALE, quiet: bool = False) -> dict:
    loaded = _load_all()
    repos = [repo for _d, repo, _t in loaded]
    split_of = dict(V2_SPLIT)     # 规模套件只从 dev 仓库里挑针, 与高难任务套件使用同一个划分
    flat = [(repo, task) for _d, repo, tasks in loaded for _p, task in tasks]
    dev = [(repo, task) for repo, task in flat if split_of[repo["repo_id"]] == "dev" and task["gold_evidence"]]
    picked, seen_fam = [], set()
    for repo, task in dev:                                   # 每个困难族取一个针, 最多 needles 个
        if task["family"] not in seen_fam:
            seen_fam.add(task["family"])
            picked.append((repo, task))
        if len(picked) >= needles:
            break
    # 背景池: V2 其它任务的全部会话 + V1 的合成场景会话
    pool = [s for _r, t in flat for s in V.all_sessions(t)]
    v1_dir = HERE / "scenarios" / "repos"
    if v1_dir.is_dir():
        for repo_dir in V.iter_repos(v1_dir):
            _repo, tasks = V.load_repo(repo_dir)
            pool += [s for _p, t in tasks for s in V.all_sessions(t)]
    # 同名会话 (s1 / d1 …) 太多: 统一改成带序号的唯一会话号, 避免不同任务的会话在标签里撞名
    for i, s in enumerate(pool):
        s["session_id"] = f"b{i:05d}"
    src_fp = scale_source_fingerprint()
    manifest = {"generator": GENERATOR_SCALE_VERSION, "corpus_schema_version": build_corpus.CORPUS_SCHEMA_VERSION,
                "suite": "scale", "seed": seed, "chunk_policy": policy, "source_fingerprint": src_fp,
                "sizes": list(sizes), "needles": [{"repo": r["repo_id"], "task": t["task_slug"], "family": t["family"]}
                                                  for r, t in picked],
                "pool_sessions": len(pool), "units": {}}
    # 合并顶层 manifest 中其它规模档位的信息, 避免重建单个 size 抹掉其它档位记录
    top_manifest_path = out_dir / "manifest.json"
    existing_units = {}
    if top_manifest_path.is_file():
        try:
            old_top = json.loads(top_manifest_path.read_text(encoding="utf-8"))
            if (isinstance(old_top, dict) and old_top.get("seed") == seed
                    and old_top.get("chunk_policy") == policy
                    and old_top.get("source_fingerprint") == src_fp):
                existing_units = dict(old_top.get("units") or {})
        except (OSError, ValueError):
            existing_units = {}
    manifest["units"] = existing_units
    for n in sizes:
        rows_c, rows_l = [], []
        for repo, task in picked:
            c, l = build_scale_unit(task, repo, n, pool, seed, policy)
            rows_c.append(c)
            rows_l.append(l)
        d = out_dir / f"sessions_{n}"
        d.mkdir(parents=True, exist_ok=True)
        corpus_bytes = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows_c).encode("utf-8")
        labels_bytes = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows_l).encode("utf-8")
        fps = {
            "corpus_sha256": hashlib.sha256(corpus_bytes).hexdigest(),
            "labels_sha256": hashlib.sha256(labels_bytes).hexdigest(),
        }
        info = {"units": len(rows_l), "sessions": n,
                "requests_per_unit_mean": round(sum(r["n_requests"] for r in rows_l) / max(len(rows_l), 1), 1),
                "words_per_unit_mean": round(sum(r["words"] for r in rows_l) / max(len(rows_l), 1), 1),
                "messages_per_unit_mean": round(sum(r["n_messages"] for r in rows_l) / max(len(rows_l), 1), 1),
                "families": [r["family"] for r in rows_l]}
        size_manifest = {
            "generator": GENERATOR_SCALE_VERSION,
            "corpus_schema_version": build_corpus.CORPUS_SCHEMA_VERSION,
            "seed": seed,
            "suite": "scale",
            "chunk_policy": policy,
            "source_fingerprint": src_fp,
            "needles": len(picked),
            "fingerprints": fps,
            **info,
        }
        build_corpus.atomic_write_bytes(d / "corpus.jsonl", corpus_bytes)
        build_corpus.atomic_write_bytes(d / "labels.jsonl", labels_bytes)
        build_corpus.atomic_write_text(d / "manifest.json", json.dumps(size_manifest, ensure_ascii=False, indent=1) + "\n")
        manifest["units"][str(n)] = info
    manifest["sizes"] = sorted({int(k) for k in manifest["units"]})
    build_corpus.atomic_write_text(top_manifest_path, json.dumps(manifest, ensure_ascii=False, indent=1) + "\n")
    if not quiet:
        print(json.dumps(manifest["units"], ensure_ascii=False, indent=1))
    return manifest


def load_scale(out_dir: Path = FIXTURES_SCALE, n: int = 10) -> tuple:
    d = out_dir / f"sessions_{n}"
    corpus = [json.loads(l) for l in (d / "corpus.jsonl").read_text(encoding="utf-8").splitlines() if l]
    labels = [json.loads(l) for l in (d / "labels.jsonl").read_text(encoding="utf-8").splitlines() if l]
    per_size_manifest = d / "manifest.json"
    if per_size_manifest.is_file():
        return corpus, labels, json.loads(per_size_manifest.read_text(encoding="utf-8"))
    return corpus, labels, json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="构建 Benchmark V2 语料")
    ap.add_argument("--seed", type=int, default=V2_SEED)
    ap.add_argument("--all-noise-levels", action="store_true")
    ap.add_argument("--scale", action="store_true", help="构建规模压力套件")
    ap.add_argument("--all", action="store_true", help="两个套件都构建")
    ap.add_argument("--sizes", nargs="+", type=int, default=list(SCALE_SIZES))
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    if args.all or not args.scale:
        build_v2(args.seed, args.all_noise_levels, quiet=args.quiet)
    if args.all or args.scale:
        build_scale(args.seed, args.sizes, quiet=args.quiet)
    return 0


if __name__ == "__main__":
    sys.exit(main())
