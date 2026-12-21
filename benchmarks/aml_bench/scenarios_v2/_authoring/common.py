"""Benchmark V2 任务落盘工具 (编写脚本共用)。任务内容全部人工撰写在各个 repo_*.py 里; 这里只负责
把会话 / 干扰写成与 V1 相同结构的 JSON, 以及生成冗长的工具日志填充 (长日志本身不是证据, 证据的位置由作者指定)。
"""
from __future__ import annotations

import json
from pathlib import Path

REPOS = Path(__file__).resolve().parent.parent / "repos"
DAY = 86_400_000
BASE = 1735689600000          # 2025-01-01T00:00:00Z

_NAMES = ["test_roundtrip", "test_no_duplicate", "test_escaped_paths", "test_empty_input", "test_retry_once",
          "test_lock_release", "test_idempotency", "test_encoding", "test_boundary_values", "test_timezone",
          "test_unicode", "test_large_payload", "test_expired_entry", "test_reconnect", "test_backpressure"]


def S(sid: str, title: str, ts: int, msgs: list, **extra) -> dict:
    """history 会话: msgs = [(role, content) | (role, content, evidence_id), ...]"""
    out = []
    for m in msgs:
        role, content = m[0], m[1]
        item = {"role": role, "content": content}
        if len(m) > 2 and m[2]:
            item["evidence_id"] = m[2]
        out.append(item)
    return {"session_id": sid, "title": title, "started_ts": ts, "messages": out, **extra}


def D(hardness: str, kind: str, sid: str, title: str, ts: int, msgs: list, why: str) -> dict:
    return {"hardness": hardness, "kind": kind, "session_id": sid, "title": title, "started_ts": ts,
            "messages": [{"role": r, "content": c} for r, c in msgs], "why": why}


def G(evidence_id: str, key_facts: list, why: str) -> dict:
    return {"evidence_id": evidence_id, "key_facts": key_facts, "why": why}


def T(slug, scenario, query, history, gold, distractors, expected, rationale, family, source, **extra) -> dict:
    task_type = "feature" if extra.pop("is_feature", False) else "bug_fix"
    task = {"task_slug": slug, "scenario": scenario, "task_type": task_type, "difficulty": "hard",
            "difficulty_tags": [], "family": family, "source": source, "query": query, "history": history,
            "gold_evidence": gold, "distractors": distractors, "expected_evidence": expected,
            "annotation_rationale": rationale}
    task.update(extra)
    return task


def pytest_log(n_pass: int, failing: str = "", seed: int = 0, per_line: int = 1, rootdir: str = "/srv/app") -> str:
    """生成一段 pytest 详细输出 (n_pass 组通过用例 + 可选一条失败)。每行是一条用例的 PASSED 行。"""
    lines = ["$ pytest tests/ -vv --tb=short",
             "============================= test session starts ==============================",
             "platform linux -- Python 3.11.9, pytest-8.2.0, pluggy-1.5.0", f"rootdir: {rootdir}",
             "collected " + str(n_pass * per_line) + " items"]
    total = n_pass * per_line
    for i in range(n_pass):
        name = _NAMES[(i + seed) % len(_NAMES)]
        for j in range(per_line):
            pct = int((i * per_line + j + 1) * 100 / total)
            lines.append(f"tests/{name}.py::case_{i:02d}_{j} PASSED                          [ {pct:3d}%]  ({0.01 + (i % 7) / 100:.2f}s)")
    lines.append("============================= test session ends ===============================")
    if failing:
        lines += ["", "FAILED " + failing, "1 failed, " + f"{n_pass} passed in {0.4 + n_pass * 0.013:.2f}s"]
    else:
        lines += ["", f"{total} passed in {0.4 + total * 0.013:.2f}s"]
    return "\n".join(lines)


def ci_log(steps: list, seed: int = 0, failing_step: str = "") -> str:
    lines = ["$ git ci --trace"]
    for i, step in enumerate(steps):
        mark = "ok" if step != failing_step else "FAIL"
        lines.append(f"[{i + 1:02d}/{len(steps)}] {step} ... {mark}  ({12 + (i * 7 + seed) % 40}s)")
    lines.append("done" if not failing_step else f"exit status 1 ({failing_step})")
    return "\n".join(lines)


def table_log(header: str, rows: int, cols: list, seed: int = 0, width: int = 9) -> str:
    """生成一张带表头的命令行表格输出 (rows 行 × cols 列, 数值确定可复现)。"""
    out = ["$ " + header]
    out.append(" ".join(f"{c:>{width}}" for c in cols))
    for r in range(rows):
        out.append(" ".join(f"{(r * 131 + k * 17 + seed) % 9973:{width}}" for k in range(len(cols))))
    return "\n".join(out)


def zh_log(n: int, module: str = "聚合器", seed: int = 0, failing: str = "") -> str:
    """生成一段中文的测试 / 回归输出 (n 条通过用例, 可选一条失败)。中文为主, 符合中文仓库的语言占比约束。"""
    kinds = ["基础窗口", "边界值", "重复告警", "空输入", "超时重试", "并发", "编码", "时区", "恢复", "降级"]
    lines = ["$ 回归测试 全量模块 详细模式", "测试会话开始", "共采集 " + str(n) + " 条用例"]
    for i in range(n):
        kind = kinds[(i + seed) % len(kinds)]
        lines.append(f"{module}模块 {kind}用例 第 {i:02d} 条 执行通过 [{(i + 1) * 100 // n:3d}%] 耗时 0.0{i % 10} 秒")
    if failing:
        lines += ["", "失败 " + failing, "1 条失败 " + str(n) + " 条通过"]
    else:
        lines += ["", str(n) + " 条全部通过 总耗时 " + f"{0.4 + n * 0.013:.2f}" + " 秒"]
    return "\n".join(lines)


def write_repo(repo: dict, tasks: list) -> None:
    out = REPOS / repo["repo_id"]
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "repo.json", "w", encoding="utf-8", newline="\n") as fh:
        json.dump(repo, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    for i, task in enumerate(tasks, start=1):
        path = out / f"task_{i:02d}_{task['task_slug']}.json"
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(task, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
    print(repo["repo_id"], "tasks:", len(tasks))
