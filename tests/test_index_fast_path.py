"""索引增量快路径的内核测试 — VaultIndex.index_path / 尾块 postings / 目录对账 / 去重镜像。

只测排序与索引内核 (不经过 AML 适配器)。快路径与常规增量 / 全量重建在任何数据上必须给出相同的
postings 与查询结果; 快路径走不通 (损坏、提交失败、他进程改动、上一版布局) 时必须回退并被对账纠正。
"""
from __future__ import annotations

import json
from pathlib import Path
import random
import sqlite3
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import cv_index  # noqa: E402
from cv_index import INDEX_VER, VaultIndex  # noqa: E402
from cv_rank import ColdRanker  # noqa: E402

T0 = 1704067200000
MIN = 60 * 1000
TOPICS = ("quota lease", "shard rebalance", "token refresh", "log rotation", "cache warmup", "retry budget")
MODS = ("ingest", "export", "auth", "cache", "queue", "ledger")


def _env(sid: str, messages: list, parent=None, created="2024-01-01T00:00:00") -> dict:
    conv = []
    for m in messages:
        if m["role"] == "tool":
            conv.append({"type": "tool_result", "role": "tool", "content": m["content"]})
        else:
            conv.append({"type": "text", "role": m["role"], "content": m["content"]})
    return {"spec": "context-snapshot/0.1", "id": sid, "created_at": created,
            "capture": {"agent": "test", "source_format": "test", "session_ref": sid, "cwd": "/repo",
                        "completeness": "full"},
            "stats": {"blocks_total": len(conv), "tokens_in": 0, **{k: 0 for k in (
                "tokens_out", "reasoning_tokens", "cache_read", "cache_write", "total_tokens", "cost_usd",
                "usage_events", "blocks_dropped")}},
            "conversation": conv, "lineage": {"parent_snapshot": parent, "fork_of": None}}


def _vault(tmp_path: Path, name: str) -> Path:
    """与适配器一致: Vault 目录先存在再打开索引 (目录不存在时索引会落到内存兜底, 快路径按设计不启用)。"""
    v = tmp_path / name
    v.mkdir(parents=True, exist_ok=True)
    return v


def _write(vault: Path, env: dict) -> Path:
    (vault / "snapshots").mkdir(parents=True, exist_ok=True)
    path = vault / "snapshots" / f"{env['id']}.json"
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(env, fh, ensure_ascii=False)
    return path


def _messages(rng: random.Random, i: int) -> list:
    """词汇高度重叠的消息 (postings 会随快照数增长), 间或带一条规则记忆能抽取的决策句。"""
    topic = rng.choice(TOPICS)
    mod = rng.choice(MODS)
    msgs = [
        {"role": "user", "timestamp": T0 + i * 10 * MIN,
         "content": f"{mod} {topic} 第 {i} 轮：配额又不够了，看一下原因。"},
        {"role": "tool", "timestamp": T0 + i * 10 * MIN + MIN,
         "content": "$ kubectl logs " + mod + "\n" + "\n".join(f"  at {mod}_handler ({mod}/svc.py:{100 + i}:{j}) lease wait"
                                                          for j in range(6))},
        {"role": "assistant", "timestamp": T0 + i * 10 * MIN + 2 * MIN,
         "content": f"根因是 {topic} 的租约没有续期。"},
    ]
    if i % 3 == 0:
        msgs.append({"role": "assistant", "timestamp": T0 + i * 10 * MIN + 3 * MIN,
                     "content": f"决定：{mod}.yaml 的 {topic} 改为每 {30 + i} 秒续期一次。"})
    if i % 5 == 0:
        msgs.append({"role": "user", "timestamp": T0 + i * 10 * MIN + 4 * MIN, "content": "记得以后都先看租约。"})
    return msgs


def _all_terms(idx: VaultIndex) -> set:
    with idx._store_lock:
        return {r[0] for r in idx._state[9].execute("SELECT term FROM terms")}


def _postings(idx: VaultIndex, term: str):
    with idx._store_lock:
        return idx._postings_for([term]).get(term)


def _strip_time(meta: dict) -> dict:
    return {sid: {k: v for k, v in row.items() if k != "created_at"} for sid, row in meta.items()}


def _assert_same_index(a: VaultIndex, b: VaultIndex, queries) -> None:
    assert sorted(a.sids) == sorted(b.sids) and _strip_time(a.meta) == _strip_time(b.meta)
    terms = _all_terms(a)
    assert terms == _all_terms(b)
    for t in terms:
        assert _postings(a, t) == _postings(b, t), f"postings 不一致: {t}"
    for q in queries:
        assert a.block_hits(q, limit=50)["hits"] == b.block_hits(q, limit=50)["hits"], q
        # context / search 的时间衰减按入库时刻计算 (秒精度), 两次独立写入的入库时刻不同会让并列项换位 —
        # 这里比较不衰减的排序结果
        assert a.context(q, limit=20, decay=False)["results"] == b.context(q, limit=20, decay=False)["results"], q
        # search() 的并列按入库时刻 (秒精度) 降序 — 两次独立写入的入库时刻不同, 只比较 (快照, 分数) 集合
        assert sorted((h["sid"], h["score"]) for h in a.search(q, limit=60, decay=False)["hits"]) ==             sorted((h["sid"], h["score"]) for h in b.search(q, limit=60, decay=False)["hits"]), q


QUERIES = ["租约 续期", "quota lease", "ingest_handler lease wait", "决定 续期", "租约 没有续期 根因",
           "cache warmup", "export.yaml"]


# ================================================================ 索引快路径

@pytest.mark.parametrize("tail_min", [7, 512])
def test_fast_path_equals_regular_incremental_and_full_rebuild(tmp_path, tail_min):
    rng = random.Random(11)
    envs = [_env(f"cv_{i:08x}", _messages(rng, i)) for i in range(60)]
    fast_dir, slow_dir = _vault(tmp_path, "fast"), _vault(tmp_path, "slow")
    fast = VaultIndex(fast_dir)
    slow = VaultIndex(slow_dir)
    try:
        fast.tail_min = slow.tail_min = tail_min
        used = 0
        for env in envs:
            used += 1 if fast.index_path(_write(fast_dir, env)) else 0
            _write(slow_dir, env)
            slow.rebuild()
        assert used == len(envs), "每个新文件都应走快路径"
        assert fast.counters["fast"] == len(envs)
        assert slow.stats["incr"] >= len(envs) - 1 and slow.counters["fast"] == 0
        _assert_same_index(fast, slow, QUERIES)
        # 与全量重建等价 (删掉派生库重开), 也与冷回退等价
        fast._close()
        (fast_dir / "search_index.db").unlink()
        rebuilt = VaultIndex(fast_dir)
        try:
            assert rebuilt.stats["full"] == 1
            _assert_same_index(rebuilt, slow, QUERIES)
            cold = ColdRanker([rebuilt.load_env(s) for s in sorted(rebuilt.sids)], "租约 续期",
                              block_text_fn=rebuilt.block_text, text_caps=rebuilt.text_caps,
                              fold=False, decay=False).block_hits(30)["hits"]
            assert ([(h["sid"], h["block"]) for h in cold]
                    == [(h["sid"], h["block"]) for h in rebuilt.block_hits("租约 续期", limit=30)["hits"]])
        finally:
            rebuilt._close()
            fast = rebuilt
        if tail_min == 512:
            assert fast.counters["tail_merge"] == 0, "尾块未达阈值: 全部留在 term_tail 里也能正确检索"
    finally:
        fast._close()
        slow._close()


def test_tail_merge_is_amortized_and_postings_stay_sorted(tmp_path):
    vault = _vault(tmp_path, "v")
    idx = VaultIndex(vault)
    try:
        idx.tail_min = 8
        for i in range(200):
            assert idx.index_path(_write(vault, _env(f"cv_{i:08x}", [
                {"role": "user", "content": f"shared marker note number {i}"}])))
        docs, _tfs = _postings(idx, "shared")
        assert list(docs) == list(range(200)), "主块 + 尾块拼起来是升序的全体 doc"
        # 每条消息 5 个词项 × 200 次追加 = 1000 次 posting 并入; 折回只发生 ~几十次 (与阈值成反比)
        assert 1 <= idx.counters["tail_merge"] <= 5 * (200 // 8 + 2), "折回次数与阈值成反比, 不是每次追加都重写主块"
        assert [h["block"] for h in idx.block_hits("shared", limit=5)["hits"]] == [0] * 5
    finally:
        idx._close()


def test_fast_path_declines_when_not_applicable_and_never_leaves_a_half_state(tmp_path):
    vault = _vault(tmp_path, "v")
    good = _write(vault, _env("cv_good000000001", [{"role": "user", "content": "first snapshot alpha token"}]))
    idx = VaultIndex(vault)
    try:
        assert idx.index_path(good) is False, "构造时已经索引过的文件不是新文件"
        second = _write(vault, _env("cv_second00000001", [{"role": "user", "content": "second snapshot beta token"}]))
        assert idx.index_path(second) is True and "beta" in _all_terms(idx)
        broken = _write(vault, {"id": "cv_broken00000001"})        # 不是合法快照
        assert idx.index_path(broken) is False
        assert len(idx.sids) == 2 and idx.fingerprint, "失败不留残迹"
        _write(vault, _env("cv_broken00000001", [{"role": "user", "content": "repaired snapshot gamma token"}]))
        idx.rebuild()                                               # 常规对账把它补上
        assert "gamma" in _all_terms(idx) and len(idx.sids) == 3
        plain = vault / "notes.txt"
        plain.write_text("not a snapshot", encoding="utf-8")
        assert idx.index_path(plain) is False
    finally:
        idx._close()
    ro = VaultIndex(vault, readonly=True)
    try:
        assert ro.index_path(good) is False
    finally:
        ro._close()


def test_reconciliation_finds_external_changes_and_stale_after_throttles_scans(tmp_path, monkeypatch):
    vault = _vault(tmp_path, "v")
    idx = VaultIndex(vault)
    try:
        for i in range(2):
            assert idx.index_path(_write(vault, _env(f"cv_{i:08x}", [{"role": "user", "content": f"note {i} extchk"}])))
        calls = []
        original = VaultIndex._scan

        def counting(self):
            calls.append(1)
            return original(self)
        monkeypatch.setattr(VaultIndex, "_scan", counting)
        idx.rebuild(stale_after=60.0)
        assert not calls, "刚对账过 (stale_after 内) 不扫描"
        assert idx.dir_changed() is False
        _write(vault, _env("cv_000000ff", [{"role": "user", "content": "note external extchk"}]))   # 他进程写入
        assert idx.dir_changed() is True, "目录被外部改动: O(1) 即可发现"
        idx.rebuild(stale_after=60.0)
        assert len(calls) == 1 and len(idx.sids) == 3, "节流期内发现外部改动也立即对账"
        idx.rebuild(stale_after=60.0)
        assert len(calls) == 1, "无差异的对账也算一次检查, 否则节流永远不生效"
        # 原地改写 (内容变、目录不变) 只能靠周期性扫描发现: 节流期内看不到, 窗口过后被纠正
        p0 = vault / "snapshots" / "cv_00000000.json"
        text = p0.read_text(encoding="utf-8")
        with open(p0, "w", encoding="utf-8") as fh:
            fh.write(text.replace("note 0 extchk", "note zero rewritten extchk2"))
        assert idx.dir_changed() is False
        idx.rebuild(stale_after=60.0)
        assert idx.block_hits("rewritten")["hits"] == []
        idx.rebuild(stale_after=0.0)
        assert idx.block_hits("rewritten")["hits"], "窗口过后全量对账发现原地改写"
        (vault / "snapshots" / "cv_00000000.json").unlink()          # 他进程删除
        idx.rebuild(stale_after=0.0)
        assert len(idx.sids) == 2 and "cv_00000000" not in idx.meta
    finally:
        idx._close()


def test_failed_commit_invalidates_the_dedup_cache(tmp_path, monkeypatch):
    vault = _vault(tmp_path, "v")
    idx = VaultIndex(vault)
    try:
        assert idx.index_path(_write(vault, _env("cv_base00000001", [{"role": "user", "content": "base note dupcheck"}])))
        seen_before = idx._dedup_cache()
        assert seen_before
        target = _write(vault, _env("cv_next000000001", [{"role": "user", "content": "another note dupcheck"}]))
        original = VaultIndex._write_staging_txn

        def failing(self, *a, **kw):
            raise sqlite3.OperationalError("database is locked")
        monkeypatch.setattr(VaultIndex, "_write_staging_txn", failing)
        assert idx.index_path(target) is False
        assert idx._dedup_seen is None, "提交失败后去重镜像必须作废 (里面混进了没提交的指纹)"
        monkeypatch.setattr(VaultIndex, "_write_staging_txn", original)
        assert idx.index_path(target) is True, "重试成功"
        assert len(idx.block_hits("another", limit=5)["hits"]) == 1, "重试的块不能被当成重复块丢掉"
        assert len(idx.block_hits("dupcheck", limit=5)["hits"]) == 2
    finally:
        idx._close()


def test_index_file_from_the_previous_layout_is_rebuilt(tmp_path):
    sid = "cv_0000000aaaaa"
    vault = _vault(tmp_path, "v")
    _write(vault, _env(sid, [{"role": "text", "role": "user", "content": "layout migration token"}]))
    db = vault / "search_index.db"
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE sids(ord INTEGER PRIMARY KEY, sid TEXT UNIQUE, created_at TEXT, parent TEXT);
        CREATE TABLE sid_rows(sid TEXT PRIMARY KEY, row_json BLOB);
        CREATE TABLE sid_mtimes(sid TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER);
        CREATE TABLE terms(term TEXT PRIMARY KEY, df INTEGER, docs BLOB, tfs BLOB);
        CREATE TABLE blockhash(h INTEGER, sid_ord INTEGER, doc INTEGER);
        CREATE TABLE meta(key TEXT PRIMARY KEY, value BLOB);
    """)
    conn.execute("INSERT INTO meta VALUES('hdr', ?)",
                 (json.dumps({"ver": INDEX_VER - 1, "fp": "stale", "cfg": "stale"}).encode(),))
    conn.commit()
    conn.close()
    idx = VaultIndex(vault)
    try:
        assert idx.stats["full"] == 1 and idx.block_hits("layout migration")["hits"]
        with sqlite3.connect(db) as c:
            hdr = json.loads(bytes(c.execute("SELECT value FROM meta WHERE key='hdr'").fetchone()[0]).decode())
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert hdr["ver"] == INDEX_VER and "term_tail" in tables
    finally:
        idx._close()


