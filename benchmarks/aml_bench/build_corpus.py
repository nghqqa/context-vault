"""语料构建: 场景任务 → 评测单元 (Add 请求流 + 与之分离的标签文件)。

    python benchmarks/aml_bench/build_corpus.py [--seed 20261220] [--all-noise-levels]

产物 (benchmarks/aml_bench/fixtures/, 派生数据, 不入库; run_bench.py 会在缺失或指纹不符时自动重建):
  - corpus.jsonl   每行一个评测单元: user_id + Add 请求列表。不含 query、标注、task_id — 这就是被测系统
                   能看到的全部数据。
  - labels.jsonl   每行一个评测单元的标签: query、金标证据组与关键事实、逐消息 oracle (用于把返回片段
                   归因到来源消息)、干扰类型。只在本地计算指标时读取。
  - manifest.json  种子、划分、干扰档位分配、规模与指纹。

防泄漏设计:
  - 发往系统的标识符全部是不透明哈希 (user_id / session_id / request_id), 不携带任务 / 仓库 / 场景信息;
  - 标注里的 evidence_id、难度标签、scenario 从不进入 Add 请求;
  - dev / holdout 按仓库隔离 (同仓库的全部任务只落在一侧), 同仓库其它任务的历史会被"借作"背景噪声,
    所以划分发生在仓库层而不是任务层;
  - 所有随机性 (划分、默认干扰档位、消息时间戳抖动) 由 --seed 决定, 逐字节可复现。

评测单元 = 任务 × 条件。Relevant (noise_level=0) 只有相关历史; Noisy 按 4 档累加同仓库干扰:
  L1 + soft 无关会话 → L2 + 1 条借来的背景 → L3 + hard 迷惑会话 → L4 + stale 旧方案 + 再 1 条背景。
默认每个任务生成 1 个 Relevant + 1 个"默认档位"的 Noisy (与官方 150×2 的形状一致);
--all-noise-levels 额外生成其余 3 档, 用于画噪声强度曲线 (建议只在 dev 划分上使用)。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
from collections import Counter, defaultdict
from pathlib import Path
import sys
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from textutil import norm_key, word_count  # noqa: E402
from validate_scenarios import (  # noqa: E402
    NO_GOLD_SCENARIO,
    SCENARIOS,
    TAGS,
    gold_messages,
    iter_messages,
    iter_repos,
    load_repo,
    validate_corpus,
    validate_repo,
)

GENERATOR_VERSION = "aml-proxy-corpus/1"
CORPUS_SCHEMA_VERSION = 1
FIXTURES = HERE / "fixtures"            # 默认单元 (Relevant + 指派档位 Noisy)
FIXTURES_ALL = HERE / "fixtures_all"    # 全部四档 Noisy (噪声曲线用, 建议只在 dev 上评估)
BASE_TS = 1735689600000          # 2025-01-01T00:00:00Z, 缺 started_ts 时的基准时间
DAY = 86400000
OFFICIAL_MAX_MESSAGES = 20       # 官方默认分块: 每个来源会话一次 Add; 超过 20 条消息或 2000 词时在消息边界分段
OFFICIAL_MAX_WORDS = 2000
NOISE_LEVELS = (1, 2, 3, 4)


# ================================================================ 划分与档位分配

def assign_split(repos: list[dict], seed: int, holdout_repos: int) -> dict[str, str]:
    """按仓库划分 dev / holdout: 贪心挑选让 holdout 的场景覆盖最均衡的仓库子集 (种子决定平局顺序)。"""
    rng = random.Random(seed)
    order = list(repos)
    rng.shuffle(order)
    pos = {r["repo_id"]: i for i, r in enumerate(order)}
    by_repo = {r["repo_id"]: Counter(t["scenario"] for t in r["tasks"]) for r in order}
    chosen: list[str] = []
    remaining = [r["repo_id"] for r in order]
    while len(chosen) < holdout_repos:
        # 每步选"加入后 holdout 场景覆盖最均衡"的仓库: 先比最少出现次数, 再比下四分位, 再比最大值, 平局按打乱顺序
        def score(rid):
            cover = Counter()
            for c in chosen:
                cover.update(by_repo[c])
            cover.update(by_repo[rid])
            counts = sorted(cover.get(s, 0) for s in SCENARIOS)
            return (counts[0], counts[len(counts) // 4], -counts[-1], -pos[rid])
        best = max(remaining, key=score)
        chosen.append(best)
        remaining.remove(best)
    split = {}
    for r in repos:
        split[r["repo_id"]] = "holdout" if r["repo_id"] in chosen else "dev"
    return split


def assign_default_noise(tasks: list[dict], seed: int) -> dict[str, int]:
    """为每个任务指派默认 Noisy 档位: 每档 1/4 任务, 且在每个场景、每个困难标签内部尽量均衡。"""
    rng = random.Random(seed + 1)
    levels: dict[str, int] = {}
    by_scenario = defaultdict(list)
    for t in tasks:
        by_scenario[t["task"]["scenario"]].append(t)
    for scn in sorted(by_scenario):
        group = by_scenario[scn]
        rng.shuffle(group)
        offset = rng.randrange(4)
        for i, t in enumerate(group):
            levels[t["key"]] = NOISE_LEVELS[(i + offset) % 4]
    # 标签均衡: 某标签在某档位不足 2 个任务, 且另一档位过剩时, 交换同场景的两个任务
    for _ in range(200):
        moved = False
        for tag in TAGS:
            with_tag = [t for t in tasks if tag in t["task"]["difficulty_tags"]]
            dist = Counter(levels[t["key"]] for t in with_tag)
            poor = [lv for lv in NOISE_LEVELS if dist[lv] < 2]
            rich = [lv for lv in NOISE_LEVELS if dist[lv] > len(with_tag) / 4 + 1]
            if poor and rich:
                a = next((t for t in with_tag if levels[t["key"]] == rich[0]), None)
                b = next((t for t in tasks if levels[t["key"]] == poor[0]
                          and t["task"]["scenario"] == a["task"]["scenario"]
                          and tag not in t["task"]["difficulty_tags"]), None)
                if a and b:
                    levels[a["key"]], levels[b["key"]] = levels[b["key"]], levels[a["key"]]
                    moved = True
        if not moved:
            break
    return levels


# ================================================================ 单元组装

def _h(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()


def _distractors(task: dict, hardness: str) -> list[dict]:
    return [d for d in task.get("distractors") or [] if isinstance(d, dict) and d.get("hardness") == hardness]


def assemble_sessions(task: dict, level: int, borrowed: list[dict]) -> list[dict]:
    """按干扰档位组装单元的全部会话 (尚未排序)。每条会话带 origin / dkind 标记, 供标签使用。"""
    out = [{"session": s, "origin": "history", "dkind": ""} for s in task["history"] if isinstance(s, dict)]
    if level == 0:
        return out
    pool = list(borrowed)
    additions = [(d, "distractor") for d in _distractors(task, "soft")]

    def take(n):
        got = pool[:n]
        del pool[:n]
        return got

    if level >= 2:
        additions += [(s, "background") for s in take(1)]
    if level >= 3:
        hards = _distractors(task, "hard")
        additions += [(d, "distractor") for d in hards] or [(s, "background") for s in take(1)]
    if level >= 4:
        additions += [(d, "distractor") for d in _distractors(task, "stale")]
        additions += [(s, "background") for s in take(1)]
    for sess, origin in additions:
        out.append({"session": sess, "origin": origin, "dkind": sess.get("kind", "") if origin == "distractor" else ""})
    return out


def session_ts(sess: dict, fallback_idx: int) -> int:
    ts = sess.get("started_ts")
    return ts if isinstance(ts, int) else BASE_TS + fallback_idx * DAY


def chunk_session(messages: list[dict], policy: str) -> list[list[dict]]:
    """官方默认分块 (消息边界, ≤20 条且 ≤2000 词) 或整会话一次 Add。"""
    if policy == "session":
        return [list(messages)]
    chunks, cur, words = [], [], 0
    for m in messages:
        w = word_count(str(m.get("content") or ""))
        if cur and (len(cur) >= OFFICIAL_MAX_MESSAGES or words + w > OFFICIAL_MAX_WORDS):
            chunks.append(cur)
            cur, words = [], 0
        cur.append(m)
        words += w
    if cur:
        chunks.append(cur)
    return chunks


def build_unit(task: dict, repo: dict, level: int, split: str, default_level: int, borrowed: list[dict],
               seed: int, policy: str) -> tuple[dict, dict]:
    unit_hash = _h(seed, repo["repo_id"], task["task_slug"], level)[:14]
    user_id = "u" + _h("user", unit_hash)[:16]
    rng = random.Random(int(_h("rng", unit_hash)[:12], 16))

    sessions = assemble_sessions(task, level, borrowed)
    for i, s in enumerate(sessions):
        s["ts"] = session_ts(s["session"], i)
        s["order"] = i
    sessions.sort(key=lambda s: (s["ts"], s["order"]))   # 按时间交织: 干扰不占据固定的位置
    for i, s in enumerate(sessions):
        # 会话标识按"单元内的出现序号"哈希: 借来的背景会话与本任务的干扰会话可能同名 (都叫 d1),
        # 同名会让两个不同 payload 的 Add 请求拿到相同 request_id → 409 冲突
        s["sid"] = "s" + _h("sess", unit_hash, i)[:12]

    add_requests, oracle = [], []
    gold_by_evidence = defaultdict(list)
    misleading = []
    for sess in sessions:
        sid = sess["sid"]
        messages = [m for _i, m in iter_messages(sess["session"])]
        # 消息时间戳: 会话起点 + 累计间隔 (tool 回显间隔短), 由种子决定
        ts_cursor = sess["ts"]
        stamped = []
        for m in messages:
            role = str(m.get("role") or "user")
            ts_cursor += rng.randint(2, 20) * 1000 if role == "tool" else rng.randint(20, 260) * 1000
            stamped.append({"role": role, "timestamp": ts_cursor, "content": str(m.get("content") or "")})
        offset = 0  # 分块保持消息顺序: 第 m 条分块消息对应原会话第 offset + m 条消息
        for c_i, chunk in enumerate(chunk_session(stamped, policy)):
            req_index = len(add_requests)
            add_requests.append({
                "request_id": "r" + _h("req", unit_hash, sid, c_i)[:14],
                "session_id": sid,
                "messages": chunk,
            })
            for m_i, m in enumerate(chunk):
                src = messages[offset + m_i]  # 原始消息 (含 evidence_id 标注)
                ev = len(oracle)
                evidence = src.get("evidence_id") if sess["origin"] == "history" else None
                kind = "gold" if evidence else sess["origin"]
                oracle.append({"ev": ev, "req": req_index, "msg": m_i, "role": m["role"], "kind": kind,
                               "evidence": evidence, "sid": sid, "dkind": sess["dkind"], "chars": len(m["content"])})
                if evidence:
                    gold_by_evidence[evidence].append(ev)
            offset += len(chunk)

    for m in task.get("misleading_evidence") or []:
        # 只在本任务自己的会话里找 (借来的背景会话可能同名)
        own = next((s for s in sessions if s["session"].get("session_id") == m.get("session_id")
                    and s["origin"] != "background"), None)
        if own is None:
            continue
        sid = own["sid"]
        for mi in m.get("message_indexes") or []:
            ev = next((o["ev"] for o in oracle if o["sid"] == sid and o["msg"] == mi), None)
            if ev is not None:
                misleading.append(ev)

    gold = []
    for e in task.get("gold_evidence") or []:
        evs = gold_by_evidence.get(e["evidence_id"], [])
        if evs:
            gold.append({"evidence_id": e["evidence_id"], "key_facts": list(e["key_facts"]), "ev": evs})

    corpus = {"unit_id": unit_hash, "user_id": user_id, "split": split, "add_requests": add_requests}
    labels = {
        "unit_id": unit_hash, "user_id": user_id, "split": split, "repo_id": repo["repo_id"],
        "task_id": task["task_slug"], "language": repo.get("language"),
        "scenario": task["scenario"], "task_type": task["task_type"], "difficulty": task["difficulty"],
        "difficulty_tags": list(task["difficulty_tags"]), "condition": "relevant" if level == 0 else "noisy",
        "noise_level": level, "default_noise_level": default_level, "is_default_unit": level in (0, default_level),
        "chunk_policy": policy, "query": task["query"], "expected_evidence": task["expected_evidence"],
        "gold": gold, "oracle": oracle, "misleading": misleading,
        "n_requests": len(add_requests),
        "n_messages": len(oracle),
        "words": sum(word_count(m["content"]) for r in add_requests for m in r["messages"]),
    }
    # V2 任务的附加字段 (困难族 / 无答案类型) 透传到标签; V1 任务没有这些键, 输出保持逐字节不变
    for key in ("family", "no_answer_type"):
        if task.get(key):
            labels[key] = task[key]
    return corpus, labels


# ================================================================ 主流程

def atomic_write_bytes(path: Path, data: bytes) -> None:
    """同目录临时文件 + os.replace 原子写入 (避免构建中断留下半截文件)。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def source_fingerprint(repos_dir: Path | None) -> str:
    """计算原始场景源文件的确定性指纹 (规范化 CRLF → LF, 忽略 __pycache__ 与非 JSON)。"""
    if repos_dir is None:
        return ""
    base = Path(repos_dir)
    if not base.is_dir():
        return ""
    h = hashlib.sha256()
    files = []
    for repo_dir in iter_repos(base):
        for p in sorted(repo_dir.glob("*.json")):
            if p.is_file():
                files.append(p)
    files.sort(key=lambda p: p.relative_to(base).as_posix())
    for p in files:
        rel = p.relative_to(base).as_posix().encode("utf-8")
        data = p.read_bytes().replace(b"\r\n", b"\n")
        h.update(rel + b"\0" + str(len(data)).encode("ascii") + b"\0" + data + b"\n")
    return h.hexdigest()


def build(seed: int = 20261220, all_noise_levels: bool = False, holdout_repos: int = 8,
          policy: str = "official", out_dir: Path = FIXTURES, quiet: bool = False,
          repos_dir: Path | None = None, preloaded: list | None = None,
          split_map: dict | None = None) -> dict:
    repos_dir = Path(repos_dir) if repos_dir else HERE / "scenarios"
    if preloaded is not None:
        # 调用方已经加载并按它自己的 (更严格的) 规则校验过 (例如 V2 的 build_v2)
        loaded = preloaded
    else:
        loaded = []
        for repo_dir in iter_repos(repos_dir):
            repo, tasks = load_repo(repo_dir)
            loaded.append((repo_dir, repo, tasks))
        if not loaded:
            raise SystemExit(f"在 {repos_dir} 下没有找到任何仓库 (需要 <repo>/repo.json); 拒绝构建空语料。")
        errors, _w, _s = validate_corpus(loaded)
        for _d, repo, tasks in loaded:
            e, _ww, _st = validate_repo(repo, tasks, min_tasks=1)
            errors.extend(e)
        if errors:
            raise SystemExit("场景语料校验失败, 先修复再构建:\n  " + "\n  ".join(errors[:40]))

    repos = [repo for _d, repo, _t in loaded]
    if split_map:
        # 调用方指定的划分 (例如 V2 按困难族人工指定的保留集); 仓库必须都有归属
        missing = [r["repo_id"] for r in repos if r["repo_id"] not in split_map]
        if missing:
            raise SystemExit("split_map 缺少这些仓库的划分: " + ", ".join(sorted(missing)))
        split_of = {rid: ("holdout" if split_map[rid] == "holdout" else "dev") for rid in split_map}
    else:
        split_of = assign_split([{"repo_id": repo["repo_id"], "tasks": [t for _p, t in tasks]}
                                 for _d, repo, tasks in loaded], seed, min(holdout_repos, len(repos)))
    flat = []
    for _d, repo, tasks in loaded:
        for _p, task in tasks:
            flat.append({"key": f"{repo['repo_id']}/{task['task_slug']}", "repo": repo, "task": task})
    default_level = assign_default_noise(flat, seed)

    corpus_rows, label_rows = [], []
    borrowed_stats = Counter()
    for item in flat:
        repo, task = item["repo"], item["task"]
        split = split_of[repo["repo_id"]]
        # 可借的背景: 同仓库其它任务的 soft 干扰会话 (同仓库无关工作), 不足时再借 hard
        siblings = [t for t in flat if t["repo"] is repo and t is not item]
        pool = [d for s in siblings for d in _distractors(s["task"], "soft")]
        pool += [d for s in siblings for d in _distractors(s["task"], "hard")]
        rng = random.Random(int(_h("borrow", seed, item["key"])[:12], 16))
        rng.shuffle(pool)
        levels = [0, default_level[item["key"]]] if not all_noise_levels else [0, 1, 2, 3, 4]
        for level in sorted(set(levels)):
            c, l = build_unit(task, repo, level, split, default_level[item["key"]], pool, seed, policy)
            corpus_rows.append(c)
            label_rows.append(l)
            borrowed_stats[(level, l["n_requests"])] += 1

    out_dir.mkdir(parents=True, exist_ok=True)
    corpus_path, labels_path = out_dir / "corpus.jsonl", out_dir / "labels.jsonl"
    corpus_bytes = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in corpus_rows).encode("utf-8")
    labels_bytes = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in label_rows).encode("utf-8")
    corpus_fp = hashlib.sha256(corpus_bytes).hexdigest()
    labels_fp = hashlib.sha256(labels_bytes).hexdigest()
    src_fp = source_fingerprint(repos_dir)

    def dist(field, rows):
        return dict(sorted(Counter(str(r[field]) for r in rows).items()))

    tasks_by_split = Counter(split_of[t["repo"]["repo_id"]] for t in flat)
    manifest = {
        "generator": GENERATOR_VERSION,
        "corpus_schema_version": CORPUS_SCHEMA_VERSION,
        "seed": seed,
        "all_noise_levels": all_noise_levels,
        "chunk_policy": policy,
        "source_fingerprint": src_fp,
        "fingerprints": {"corpus_sha256": corpus_fp, "labels_sha256": labels_fp},
        "repos": len(repos),
        "tasks": len(flat),
        "tasks_by_split": dict(tasks_by_split),
        "holdout_repos": sorted(r for r, s in split_of.items() if s == "holdout"),
        "units": len(corpus_rows),
        "units_by_split": dist("split", label_rows),
        "units_by_condition": dist("condition", label_rows),
        "units_by_noise_level": dist("noise_level", label_rows),
        "default_units": sum(1 for r in label_rows if r["is_default_unit"]),
        "by_scenario": dist("scenario", label_rows),
        "by_language": dist("language", label_rows),
        "by_difficulty": dist("difficulty", label_rows),
        "by_task_type": dist("task_type", label_rows),
        "tag_counts": dict(sorted(Counter(t for r in label_rows for t in r["difficulty_tags"]).items())),
        "messages_total": sum(r["n_messages"] for r in label_rows),
        "words_total": sum(r["words"] for r in label_rows),
        "words_per_unit": round(sum(r["words"] for r in label_rows) / max(len(label_rows), 1), 1),
        "requests_per_unit": round(sum(r["n_requests"] for r in label_rows) / max(len(label_rows), 1), 2),
        "no_gold_units": sum(1 for r in label_rows if not r["gold"]),
        "multi_evidence_units": sum(1 for r in label_rows if len(r["gold"]) >= 2),
    }
    # 原子替换: 先写 corpus / labels, 最后替换 manifest.json; 中断后校验必能识别不一致
    atomic_write_bytes(corpus_path, corpus_bytes)
    atomic_write_bytes(labels_path, labels_bytes)
    atomic_write_text(out_dir / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1) + "\n")
    if not quiet:
        print(json.dumps({k: manifest[k] for k in ("units", "units_by_split", "units_by_noise_level", "default_units",
                                                    "messages_total", "words_per_unit", "requests_per_unit")},
                         ensure_ascii=False, indent=1))
    return manifest


def load_fixtures(out_dir: Path = FIXTURES) -> tuple[list[dict], list[dict], dict]:
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    corpus = [json.loads(l) for l in (out_dir / "corpus.jsonl").read_text(encoding="utf-8").splitlines() if l]
    labels = [json.loads(l) for l in (out_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines() if l]
    return corpus, labels, manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="构建 AML 代理评测语料")
    ap.add_argument("--seed", type=int, default=20261220)
    ap.add_argument("--all-noise-levels", action="store_true", help="每个任务生成全部 4 档 Noisy 单元 (默认只生成指派档位)")
    ap.add_argument("--holdout-repos", type=int, default=8, help="保留测试集的仓库数 (默认 8 / 32)")
    ap.add_argument("--chunk-policy", choices=("official", "session"), default="official")
    ap.add_argument("--out", default=None, help="输出目录 (缺省: fixtures/; 带 --all-noise-levels 时为 fixtures_all/)")
    args = ap.parse_args(argv)
    out = Path(args.out) if args.out else (FIXTURES_ALL if args.all_noise_levels else FIXTURES)
    build(args.seed, args.all_noise_levels, args.holdout_repos, args.chunk_policy, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
