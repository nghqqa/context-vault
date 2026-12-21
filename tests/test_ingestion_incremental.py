"""增量写入路径的等价性与恢复测试 (第二阶段 P0-C) — 适配器与记忆层。

快路径 — 单快照记忆抽取 + 按槽位重算覆盖关系 + 单事务提交 — 与慢路径 (每次 Add 全量记忆抽取 + 全量
覆盖关系重放) 在任何数据上必须给出相同的租户状态; 写不进去时必须返回 503 而不是假 200, 中断后重试能补齐。
索引内核自身的快路径测试在 tests/test_index_fast_path.py。全部使用临时目录。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import random
import shutil
import sqlite3
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import aml_adapter  # noqa: E402
import aml_protocol as proto  # noqa: E402
import cv_core  # noqa: E402
import cv_memory  # noqa: E402
from cv_index import VaultIndex  # noqa: E402
# 与内核测试共用同一批造数 / 比较工具 (保证两边说的是同一种「等价」)
from test_index_fast_path import QUERIES, TOPICS, _assert_same_index, _env, _messages, _vault, _write  # noqa: E402

T0 = 1704067200000


# ================================================================ 记忆: 按槽位重算 ≡ 全量重放

def _memory_conn(vault: Path):
    vault.mkdir(parents=True, exist_ok=True)
    conn = cv_core.db(vault)
    conn.executescript(cv_core.SCHEMA)
    cv_memory.ensure_memory_schema(conn)
    conn.commit()
    return conn


def _insert_memory(conn, snapshot_id, kind, content, project, topic_key, event_ts):
    cur = conn.execute(
        "INSERT INTO memory_items(created_at,snapshot_id,kind,content,project,block_idx,event_ts,lineage_root,"
        "topic_key,status,confidence) VALUES(?,?,?,?,?,?,?,?,?,'active',1.0)",
        ("2024-01-01T00:00:00", snapshot_id, kind, content, project, 0, event_ts, snapshot_id, topic_key))
    conn.commit()
    return cur.lastrowid


def _statuses(conn) -> dict:
    return {r[0]: (r[1], r[2]) for r in conn.execute("SELECT id, status, superseded_by FROM memory_items ORDER BY id")}


def test_incremental_supersession_equals_full_replay_on_random_arrival_orders(tmp_path):
    rng = random.Random(5)
    plan = []
    for n in range(90):
        project = rng.choice(("proj-a", "proj-b"))
        topic = rng.choice(TOPICS)
        superseding = rng.random() < 0.4
        content = (f"决定：{topic} 改为方案 v{rng.randint(1, 5)}" if superseding
                   else f"{topic} 现在使用方案 v{rng.randint(1, 5)}")
        event_ts = f"2024-0{rng.randint(1, 9)}-{rng.randint(10, 28)}T00:00:00"    # 乱序到达
        plan.append((project, topic, content, event_ts, rng.random() < 0.08))    # 末位: 是否稍后重抽
    inc = _memory_conn(tmp_path / "incremental")
    full = _memory_conn(tmp_path / "full")
    deleted_slots = {inc: set(), full: set()}      # 与实现一致: 重抽前先记下将被删掉的行所在的槽位
    try:
        for n, (project, topic, content, event_ts, reextract) in enumerate(plan):
            if reextract and n >= 10:
                snap0 = f"cv_{n // 10:04x}"
                deleted_slots[inc] = {(r[0] or "", r[1]) for r in inc.execute(
                    "SELECT project, topic_key FROM memory_items WHERE snapshot_id=?", (snap0,))}
            snap = f"cv_{n // 10:04x}"
            if reextract and n >= 10:      # 重抽同一个快照: 旧行被删, 再插入新行 (槽位 = 被删旧行 ∪ 新行)
                for c in (inc, full):
                    c.execute("DELETE FROM memory_items WHERE snapshot_id=?", (snap,))
                    c.commit()
                for c in (inc, full):
                    _insert_memory(c, snap, "decision", content, project, topic, event_ts)
                cv_memory.recompute_supersession_slots(inc, {(project, topic)} | set(deleted_slots[inc]))
            else:
                _insert_memory(inc, snap, "decision", content, project, topic, event_ts)
                _insert_memory(full, snap, "decision", content, project, topic, event_ts)
                cv_memory.recompute_supersession_slots(inc, {(project, topic)})
            cv_memory.recompute_supersession(full)
            assert _statuses(inc) == _statuses(full), f"第 {n} 条之后状态不一致"
        assert any(s == "superseded" for s, _by in _statuses(full).values()), "样本里确实发生过覆盖"
    finally:
        inc.close()
        full.close()


# ================================================================ 适配器: 快慢两条路径端到端等价

def _requests(n: int, seed: int = 3) -> list:
    rng = random.Random(seed)
    out = []
    for i in range(n):
        out.append({"request_id": f"req-{i:04d}", "session_id": f"ses-{i % 7}", "messages": _messages(rng, i)})
    return out


def _memory_rows(vault: Path) -> list:
    conn = cv_core.db(vault)
    try:
        by_id = {r[0]: r[1] for r in conn.execute("SELECT id, content FROM memory_items")}
        return sorted((r[0], r[1], r[2], r[3], r[4], by_id.get(r[5], "") if r[5] else None, round(r[6] or 0, 3))
                      for r in conn.execute("SELECT kind, content, project, status, event_ts, superseded_by, confidence"
                                            " FROM memory_items"))
    finally:
        conn.close()


def _slow_mode(monkeypatch):
    monkeypatch.setattr(VaultIndex, "index_path", lambda self, path: False)
    monkeypatch.setattr(aml_adapter, "RECONCILE_SECONDS", 0.0)


def test_fast_and_slow_ingestion_paths_produce_identical_tenant_state(tmp_path, monkeypatch):
    reqs = _requests(45)
    fast = aml_adapter.AMLMemoryAdapter(tmp_path / "fast", config={"memory": "off"})
    try:
        for r in reqs:
            fast.add(r["messages"], session_id=r["session_id"], request_id=r["request_id"])
        assert fast._idx.counters["fast"] >= len(reqs) - 3, "绝大多数 Add 走了快路径 (少数让位于周期对账)"
        _slow_mode(monkeypatch)
        slow = aml_adapter.AMLMemoryAdapter(tmp_path / "slow", config={"memory": "off"})
        try:
            for r in reqs:
                slow.add(r["messages"], session_id=r["session_id"], request_id=r["request_id"])
            assert slow._idx.counters["fast"] == 0 and slow._idx.stats["incr"] >= len(reqs) - 2
            _assert_same_index(fast._idx, slow._idx, QUERIES)
        finally:
            slow.close()
    finally:
        fast.close()
    assert _memory_rows(tmp_path / "fast") == _memory_rows(tmp_path / "slow")
    assert {p.name for p in (tmp_path / "fast" / "snapshots").iterdir()} == \
        {p.name for p in (tmp_path / "slow" / "snapshots").iterdir()}
    with sqlite3.connect(tmp_path / "fast" / "vault.db") as a, sqlite3.connect(tmp_path / "slow" / "vault.db") as b:
        assert [tuple(r) for r in a.execute("SELECT request_id, payload_hash FROM aml_requests ORDER BY 1")] == \
            [tuple(r) for r in b.execute("SELECT request_id, payload_hash FROM aml_requests ORDER BY 1")]


def test_interrupted_add_is_healed_by_a_retry_after_restart(tmp_path):
    vault = _vault(tmp_path, "v")
    first = aml_adapter.AMLMemoryAdapter(vault)
    interrupted = [{"role": "user", "content": "续期失败的排查记录 healme"},
                   {"role": "assistant", "content": "决定：healme 模块的超时改为由网关统一重试。"}]
    try:
        first.add([{"role": "user", "content": "更早的一次无关记录 healme"}], session_id="s0", request_id="req-ok")
        # 模拟中断: 另一个适配器 (代表中断前的那次 Add) 已经把内容寻址的快照文件落盘, 但本租户的
        # 索引 / 记忆 / 幂等账本都还没更新 — 直接把那个文件拷进来
        probe = aml_adapter.AMLMemoryAdapter(_vault(tmp_path, "probe"))
        try:
            crash_id = probe.add(interrupted, session_id="s1", request_id="req-crash")["snapshot_id"]
        finally:
            probe.close()
        shutil.copy2(tmp_path / "probe" / "snapshots" / f"{crash_id}.json", vault / "snapshots" / f"{crash_id}.json")
    finally:
        first.close()
    restarted = aml_adapter.AMLMemoryAdapter(vault)
    try:
        assert crash_id in restarted._idx.meta, "重启时的全目录扫描把中断留下的快照补进索引"
        replay = restarted.add(interrupted, session_id="s1", request_id="req-retry")
        assert replay["snapshot_id"] == crash_id, "同一内容的快照不重复创建"
        assert any("统一重试" in i["content"] for i in restarted.search("healme", top_k=10)["results"])
        assert any("统一重试" in row[1] for row in _memory_rows(vault)), "重试时把它的记忆补抽出来"
    finally:
        restarted.close()


# ================================================================ HTTP: 索引写不进去时不得报 200

class _Client:
    def __init__(self, port):
        self.port = port

    def call(self, path, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            conn.request("POST", path, json.dumps(body).encode("utf-8"), {"Content-Type": "application/json"})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))
        finally:
            conn.close()


def test_add_returns_503_while_the_index_is_locked_and_recovers_on_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("CV_INDEX_LOCK_TIMEOUT", "0.3")
    srv, svc = aml_adapter.build_aml_server(tmp_path / "v", "127.0.0.1", 0, None)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    client = _Client(srv.server_address[1])
    body = {"request_id": "req-lock-1", "user_id": "u-lock", "session_id": "s1", "messages": [
        {"role": "user", "content": "lockprobe first message about quota leases"}]}
    try:
        assert client.call("/add", body)[0] == 200
        tenant = tmp_path / "v" / "tenants" / aml_adapter._safe_tenant_id("u-lock")
        blocker = sqlite3.connect(tenant / "search_index.db", timeout=0.3, isolation_level=None)
        blocker.execute("BEGIN EXCLUSIVE")
        second = {**body, "request_id": "req-lock-2", "session_id": "s2", "messages": [
            {"role": "user", "content": "lockprobe second message about shard rebalance"}]}
        status, payload = client.call("/add", second)
        assert status == 503 and "error" in payload, "索引写不进去: 503 让平台重试, 不能报 200"
        status, data = client.call("/search", {"user_id": "u-lock", "query": "lockprobe", "top_k": 10})
        assert status in (200, 503)   # 排它锁期间连读也可能被拒 (503, 平台可重试)
        assert all("rebalance" not in i["content"] for i in data.get("data", [])), "没索引成功的内容不可见"
        with sqlite3.connect(tenant / "vault.db") as c:
            assert c.execute("SELECT COUNT(*) FROM aml_requests").fetchone()[0] == 1, "失败的请求不落幂等账本"
        blocker.execute("ROLLBACK")
        blocker.close()
        status, payload = client.call("/add", second)
        assert status == 200 and proto.check_add_response(payload, second) == []
        status, data = client.call("/search", {"user_id": "u-lock", "query": "lockprobe rebalance", "top_k": 10})
        assert any("rebalance" in i["content"] for i in data["data"]), "重试后立即可检索"
        assert client.call("/add", second)[1]["idempotent_replay"] is True
        with sqlite3.connect(tenant / "vault.db") as c:
            assert c.execute("SELECT COUNT(*) FROM aml_requests").fetchone()[0] == 2
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)


def test_concurrent_adds_on_one_tenant_all_take_the_fast_path_and_are_searchable(tmp_path):
    router = aml_adapter.TenantRouter(tmp_path / "v", max_adapters=2)

    def worker(i):
        ad = router.for_user("u-conc")
        ad.add([{"role": "user", "content": f"并发写入 concprobe 编号 {i} 的独有标记 uniq_{i}"}],
               session_id=f"s{i}", request_id=f"req-conc-{i}")
        return i

    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            done = list(pool.map(worker, range(40)))
        assert sorted(done) == list(range(40))
        ad = router.for_user("u-conc")
        assert len(ad._idx.sids) == 40 and ad._idx.counters["fast"] >= 36
        for i in (0, 17, 39):
            assert any(f"uniq_{i}" in r["content"] for r in ad.search(f"uniq_{i}", top_k=5)["results"])
    finally:
        router.close_all()
