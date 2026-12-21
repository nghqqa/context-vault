"""合成工程会话生成器 (确定性, 纯标准库) — 规模测试与写入路径剖析的数据源。

第二阶段的两个需求都要求「成千上万条互不相同的 Add 请求」:
  - 写入路径剖析 / 规模测试 (P0-C): 100 ~ 10000 个快照, 每个都要有真实的多消息结构与足够多的不同标识符
    (倒排索引的 postings 长度分布才有代表性);
  - Benchmark V2 的规模压力套件 (P1-A): 10 / 50 / 100 / 500 条历史会话的背景噪声。
本模块按固定种子生成「像工程会话」的内容: 用户描述问题 → 工具回显 (测试输出 / 堆栈 / diff) →
智能体给出根因与修复 → 验证。词汇表是通用的软件工程词, 与任何评测任务的金标无关;
**不得**用本生成器的内容去凑人工语义质量集的任务数 (两者分别报告)。
"""
from __future__ import annotations

import random

BASE_TS = 1735689600000          # 2025-01-01T00:00:00Z
MIN = 60 * 1000

_MODULES = ("ingest export auth cache queue ledger parser renderer scheduler billing search upload "
            "notify webhook sync replay retry shard tenant policy metric audit token wallet").split()
_FILES = ("service.py adapter.js worker.go handler.ts store.rs model.py queue.ts client.go codec.py "
          "repo.ts engine.rs api.js core.py util.go index.ts").split()
_FUNCS = ("handle flush decode validate resolve encode dispatch refresh revoke commit rollback upsert "
          "evict retry acknowledge checkpoint normalize").split()
_ERRORS = ("ECONNRESET ETIMEDOUT EPIPE EACCES EEXIST EINVAL EBUSY ENOSPC AssertionError KeyError "
           "TypeError ValueError TimeoutError OverflowError").split()
_SYMP = ("times out intermittently returns duplicate rows drops the last page leaks file handles "
         "fails on escaped paths writes an empty file double-charges retries blocks the event loop").split()
_VERBS = ("parse decode validate cache lock shard replay retry export encode evict").split()
_TESTS = ("test_roundtrip test_no_duplicate test_escaped_paths test_empty_input test_retry_once "
          "test_lock_release test_idempotency test_encoding").split()
_ZH = ("批量写入一直超时 分片之后偶发重复 行数对不上 日志里看到报错 升级依赖后失效 重启后缓存为空 "
       "并发时偶发死锁 路径里的空格被截断").split()


def _code_lines(rng: random.Random, n: int) -> list:
    out = []
    for _ in range(n):
        kind = rng.random()
        mod, fn, err = rng.choice(_MODULES), rng.choice(_FUNCS), rng.choice(_ERRORS)
        if kind < 0.35:
            out.append(f"    at {mod}_{fn} (svc/{mod}/{rng.choice(_FILES)}:{rng.randint(10, 420)}:{rng.randint(1, 40)})")
        elif kind < 0.55:
            out.append(f"{rng.choice(_TESTS)} ... {'ok' if rng.random() < 0.7 else 'FAILED'}")
        elif kind < 0.75:
            out.append(f"  {err}: {rng.choice(_SYMP)} for tenant_{rng.randint(1, 999)}")
        else:
            out.append(f"-{mod}.{fn}() +{mod}_{fn}_v2()  # {rng.choice(_VERBS)} {rng.choice(_FILES)}")
    return out


def gen_messages(rng: random.Random, n_turns: int = None) -> list:
    """一次会话的消息序列 (带时间戳), 3 ~ 8 轮「问题 / 工具回显 / 结论」。"""
    turns = n_turns or rng.randint(2, 4)
    msgs, ts = [], BASE_TS + rng.randint(0, 300) * 86_400_000
    for _ in range(turns):
        mod, fn, err = rng.choice(_MODULES), rng.choice(_FUNCS), rng.choice(_ERRORS)
        zh = rng.random() < 0.4
        if zh:
            msgs.append({"role": "user", "timestamp": ts,
                         "content": f"{mod} 模块的 {fn} {rng.choice(_ZH)}，能定位一下原因吗？"})
        else:
            msgs.append({"role": "user", "timestamp": ts,
                         "content": f"The {mod} {fn} path {rng.choice(_SYMP)} on and off, can you find the cause?"})
        ts += rng.randint(20, 200) * 1000
        msgs.append({"role": "tool", "timestamp": ts,
                     "content": "$ pytest tests/ -q -k " + mod + "\n" + "\n".join(_code_lines(rng, rng.randint(6, 24)))})
        ts += rng.randint(2, 20) * 1000
        if zh:
            msgs.append({"role": "assistant", "timestamp": ts,
                         "content": f"根因是 {mod}.{fn}() 没有释放 {err} 之后的锁。修复：{mod}_{fn}_v2 先 {rng.choice(_VERBS)} 再提交。"})
        else:
            msgs.append({"role": "assistant", "timestamp": ts,
                         "content": f"Root cause: {mod}.{fn}() held the lock after {err}. Fix: {mod}_{fn}_v2 "
                                    f"{rng.choice(_VERBS)}s first, then commits through {rng.choice(_FILES)}."})
        ts += rng.randint(20, 120) * 1000
        msgs.append({"role": "tool", "timestamp": ts, "content": f"$ pytest tests/ -q -k {mod}\n1 passed in 0.0{rng.randint(10, 90)}s"})
        ts += rng.randint(2, 15) * 1000
        msgs.append({"role": "assistant", "timestamp": ts, "content": f"验证通过：{mod} 的回归用例全部通过。"
                     if zh else f"Verified: the {mod} regression test passes after the {fn} fix."})
        ts += rng.randint(30, 300) * 1000
    return msgs


def gen_requests(seed: int, n: int, tag: str = "scale") -> list:
    """n 个互不相同的 Add 请求 (每个 = 一次官方分块: 一条会话的全部消息)。"""
    rng = random.Random(seed)
    out = []
    for i in range(n):
        out.append({"request_id": f"{tag}-{seed}-{i:06d}", "session_id": f"{tag}-{seed}-s{i:06d}",
                    "messages": gen_messages(rng)})
    return out


def word_count(messages: list) -> int:
    return sum(len(m["content"].split()) + sum(1 for c in m["content"] if "\u4e00" <= c <= "\u9fff")
               for m in messages)
