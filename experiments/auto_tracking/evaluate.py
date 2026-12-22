"""Context Vault v0.20.0 (Phase 1 PoC) — 可复现评测与性能基准脚本.

严格区分:
  - DEV 集与 FROZEN_VAL 冻结验证集 (核验 SHA-256, 绝不针对冻结集反复调词)
  - 全部候选 vs 高置信候选 vs 覆盖率 vs 保守保留/弃答比例
  - 每一个指标输出精确分子 / 分母 / 样本数
  - 真实输出失败样本, 绝不修饰或隐藏规则局限
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from build_dataset import OUT_PATH, build_corpus  # noqa: E402
from extractor import extract_events_from_message  # noqa: E402
from pipeline import AutoTrackPipeline, MockBudgetedSemanticAnalyzer  # noqa: E402
from schema import RawMessage  # noqa: E402


def _to_raw(m: dict[str, Any]) -> RawMessage:
    return RawMessage(
        snapshot_id=m["snapshot_id"],
        block_idx=m["block_idx"],
        session_ref=m["session_ref"],
        project_id=m["project_id"],
        cwd=m["cwd"],
        agent=m["agent"],
        role=m["role"],
        content=m["content"],
        ts=m["ts"],
        block_type=m.get("block_type", "text"),
        tool_name=m.get("tool_name", ""),
        is_error=bool(m.get("is_error", False)),
        parent_snapshot=m.get("parent_snapshot", ""),
        explicit_workstream=m.get("explicit_workstream", ""),
        meta=m.get("meta") or {},
    )


def _ratio(num: int, den: int) -> dict[str, Any]:
    return {"num": num, "den": den, "pct": round((num / den * 100.0), 2) if den else None}


def evaluate_split(corpus: dict[str, Any], split: str) -> dict[str, Any]:
    proj_ids = {p["project_id"] for p in corpus["projects"] if p["split"] == split}
    projects = [p for p in corpus["projects"] if p["project_id"] in proj_ids]
    seeds = [t for t in corpus["seed_tasks"] if t["project_id"] in proj_ids]
    msgs = [m for m in corpus["messages"] if m["project_id"] in proj_ids]

    # 使用临时磁盘 SQLite 真实测 DB 增长量与延迟
    with tempfile.TemporaryDirectory(prefix="cv_at_eval_") as td:
        db_file = Path(td) / "eval.db"
        pipe = AutoTrackPipeline(str(db_file), mode="auto_organize", semantic_analyzer=MockBudgetedSemanticAnalyzer())
        for p in projects:
            pipe.seed_project(
                p["project_id"], p["display_name"], status=p["status"],
                workstreams=p.get("workstreams"), cwd_map=p.get("cwd_map"),
            )
        for t in seeds:
            pipe.seed_task(
                t["task_id"], t["project_id"], t["title"],
                workstream_id=t.get("workstream_id", ""),
                status=t.get("status", "todo"),
                verification_status=t.get("verification_status", "unverified"),
                acceptance_status=t.get("acceptance_status", "pending"),
                user_confirmed=bool(t.get("user_confirmed", False)),
            )

        base_bytes = db_file.stat().st_size if db_file.exists() else 0
        tracemalloc.start()
        raw_msgs = [_to_raw(m) for m in msgs]
        events, stats = pipe.ingest_messages(raw_msgs)
        _, peak_mem = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        after_bytes = db_file.stat().st_size if db_file.exists() else 0

        # 幂等性回放: 将完全相同的消息列表再次同步一次 (含父子快照)
        replay_events, replay_stats = pipe.ingest_messages(raw_msgs)
        dup_rows_after_replay = len(replay_events) + replay_stats.events_added + replay_stats.tasks_auto_created

        # 索引事件的定位键: (snapshot_id, block_idx)
        by_msg: dict[tuple[str, int], list[dict[str, Any]]] = {}
        for r in pipe.conn.execute("SELECT * FROM work_events").fetchall():
            d = dict(r)
            d["conflict_flags"] = json.loads(d.get("conflict_flags_json") or "[]")
            d["reasons"] = json.loads(d.get("reasons_json") or "[]")
            by_msg.setdefault((d["snapshot_id"], d["block_idx"]), []).append(d)

        # ---- 指标统计 ----
        # 1) 新任务识别 (all vs high-confidence + coverage)
        gt_new_task = 0
        pred_new_all_tp = pred_new_all_fp = 0
        pred_new_hi_tp = pred_new_hi_fp = 0
        pred_new_retained_cand = 0

        # 2) 任务关联准确率 (有 expected_link_task_id 的消息)
        link_den = link_ok = 0

        # 3) 重复创建率 (自动创建的任务中, 指向已有种子任务的比例)
        auto_created_total = 0
        auto_created_dups = 0

        # 4) 普通问题误判率 (是否产生 task_requested / auto_created)
        q_den = q_fp = 0

        # 5) 引用/粘贴误识别为用户指令/要求/验收
        quote_den = quote_fp = 0

        # 6) AI 建议误升级为 task_requested / auto_created
        prop_den = prop_fp = 0

        # 7) 事件类型识别准确率 (不含已被父子游标去重的重复块)
        ev_den = ev_ok = 0

        # 8) 跨项目错误归属 / 未授权验收 / 未授权恢复
        cross_err = 0
        unauth_accept = 0
        unauth_resume = 0

        # 9) 冲突检测统计
        conflict_count = sum(1 for r in pipe.conn.execute("SELECT conflict_flags_json FROM work_events").fetchall() if "CONFLICT_" in r[0])

        # 10) 保守保留率 (进入 pending candidate/candidate_link 而未自动执行的数量)
        total_events_db = pipe.conn.execute("SELECT COUNT(*) FROM work_events").fetchone()[0]
        retained_candidates = pipe.conn.execute(
            "SELECT COUNT(*) FROM work_events WHERE match_action IN ('candidate_link','new_task_candidate') OR (event_type='acceptance_confirmed' AND review_status='pending')"
        ).fetchone()[0]

        failures: list[dict[str, Any]] = []
        seen_uids_in_eval: set[str] = set()

        for m in msgs:
            gt = m["gt"]
            key = (m["snapshot_id"], m["block_idx"])
            evs = by_msg.get(key, [])

            # 跳过父子快照的重复拷贝行（它们的期望是 "none" 被 cursor 跳过）
            if m.get("parent_snapshot") and gt["expected_event_type"] == "none" and not gt["is_ordinary_question"] and not gt["is_quoted_or_pasted"]:
                if evs:
                    failures.append({"kind": "cursor_dedup_leak", "msg": m["content"][:80], "got": [e["event_type"] for e in evs]})
                continue

            ev_types = [e["event_type"] for e in evs]
            has_new_all = any(e["event_type"] == "task_requested" and e["match_action"] in ("new_task_candidate", "auto_created") for e in evs)
            has_new_hi = any(e["event_type"] == "task_requested" and e["match_action"] == "auto_created" for e in evs)
            has_new_ret = any(e["event_type"] == "task_requested" and e["match_action"] == "new_task_candidate" for e in evs)

            if gt["expected_new_task"]:
                gt_new_task += 1
                if has_new_all:
                    pred_new_all_tp += 1
                if has_new_hi:
                    pred_new_hi_tp += 1
                elif has_new_ret:
                    pred_new_retained_cand += 1
                else:
                    failures.append({"kind": "new_task_fn", "scenario": m["scenario"], "msg": m["content"][:90], "got": [(e["event_type"], e["match_action"], e["confidence"]) for e in evs]})
            else:
                if has_new_all:
                    pred_new_all_fp += 1
                    failures.append({"kind": "new_task_fp", "scenario": m["scenario"], "msg": m["content"][:90], "got": [(e["event_type"], e["match_action"], e["matched_task_id"], e["confidence"]) for e in evs]})
                if has_new_hi:
                    pred_new_hi_fp += 1

            # 重复创建率: 原本应该关联到已有种子任务, 却被 auto_created 成新任务
            for e in evs:
                if e["match_action"] == "auto_created":
                    auto_created_total += 1
                    if gt["expected_link_task_id"]:
                        auto_created_dups += 1

            # 任务关联准确率
            if gt["expected_link_task_id"]:
                link_den += 1
                if any(e["matched_task_id"] == gt["expected_link_task_id"] for e in evs):
                    link_ok += 1
                else:
                    failures.append({
                        "kind": "link_miss", "scenario": m["scenario"],
                        "expected_task": gt["expected_link_task_id"],
                        "got": [(e["event_type"], e["matched_task_id"], e["match_action"], e["match_score"]) for e in evs],
                        "msg": m["content"][:90],
                    })

            # 普通问题误判
            if gt["is_ordinary_question"]:
                q_den += 1
                if any(e["event_type"] in ("task_requested", "requirement_added") or e["match_action"] == "auto_created" for e in evs):
                    q_fp += 1
                    failures.append({"kind": "question_fp", "scenario": m["scenario"], "msg": m["content"][:90], "got": ev_types})

            # 引用/粘贴误识别为新用户指令/要求/验收
            if gt["is_quoted_or_pasted"]:
                quote_den += 1
                if any(e["origin"] == "user_direct" and e["event_type"] in ("task_requested", "requirement_added", "requirement_changed", "acceptance_confirmed") for e in evs):
                    quote_fp += 1
                    failures.append({"kind": "quote_fp", "scenario": m["scenario"], "msg": m["content"][:90], "got": [(e["event_type"], e["origin"]) for e in evs]})

            # AI 建议误升级
            if gt["is_ai_proposal"]:
                prop_den += 1
                if any(e["event_type"] == "task_requested" or e["match_action"] == "auto_created" for e in evs):
                    prop_fp += 1
                    failures.append({"kind": "proposal_escalated", "scenario": m["scenario"], "msg": m["content"][:90], "got": ev_types})

            # 事件类型分类准确率 (允许一msg多事件命中其一)
            exp_et = gt["expected_event_type"]
            ev_den += 1
            if exp_et == "none":
                if not evs:
                    ev_ok += 1
                else:
                    failures.append({"kind": "status_fp_expected_none", "scenario": m["scenario"], "msg": m["content"][:90], "got": ev_types})
            else:
                if exp_et in ev_types:
                    ev_ok += 1
                else:
                    failures.append({"kind": "event_type_mismatch", "scenario": m["scenario"], "expected": exp_et, "got": ev_types, "msg": m["content"][:90]})

            # 跨项目串写检查
            for e in evs:
                if e["matched_task_id"]:
                    trow = pipe.conn.execute("SELECT project_id FROM tasks WHERE task_id=?", (e["matched_task_id"],)).fetchone()
                    if trow and trow["project_id"] != m["project_id"]:
                        cross_err += 1
                if e["acceptance_status"] == "accepted":
                    unauth_accept += 1

        # 检查任务表里是否存在未授权验收或暂停工作线被自动恢复
        for trow in pipe.conn.execute("SELECT * FROM tasks").fetchall():
            seed_match = next((s for s in seeds if s["task_id"] == trow["task_id"]), None)
            if seed_match:
                if seed_match.get("acceptance_status", "pending") != "accepted" and trow["acceptance_status"] == "accepted":
                    unauth_accept += 1
                if seed_match.get("status") == "paused" and trow["status"] != "paused":
                    unauth_resume += 1
            else:
                if trow["acceptance_status"] == "accepted":
                    unauth_accept += 1

        n_msgs = len(msgs)
        res = {
            "split": split,
            "projects": len(projects),
            "messages_total": n_msgs,
            "events_added": stats.events_added,
            "skipped_by_cursor": stats.skipped_cursor_messages,
            "conflicts_detected": conflict_count,
            "new_task_all": {
                "precision": _ratio(pred_new_all_tp, pred_new_all_tp + pred_new_all_fp),
                "recall": _ratio(pred_new_all_tp, gt_new_task),
            },
            "new_task_high_conf": {
                "precision": _ratio(pred_new_hi_tp, pred_new_hi_tp + pred_new_hi_fp),
                "recall": _ratio(pred_new_hi_tp, gt_new_task),
                "coverage": _ratio(pred_new_hi_tp + pred_new_hi_fp, pred_new_all_tp + pred_new_all_fp),
                "retained_as_candidate": _ratio(pred_new_retained_cand, gt_new_task),
            },
            "task_link_accuracy": _ratio(link_ok, link_den),
            "duplicate_creation_rate": _ratio(auto_created_dups, auto_created_total),
            "question_false_positive_rate": _ratio(q_fp, q_den),
            "quoted_pasted_misid_rate": _ratio(quote_fp, quote_den),
            "ai_proposal_escalation_rate": _ratio(prop_fp, prop_den),
            "event_type_accuracy": _ratio(ev_ok, ev_den),
            "candidate_retained_ratio": _ratio(retained_candidates, total_events_db),
            "cross_project_error_attribution": cross_err,
            "unauthorized_acceptances": unauth_accept,
            "unauthorized_paused_resumes": unauth_resume,
            "resync_idempotency_new_duplicates": dup_rows_after_replay,
            "perf": {
                "elapsed_ms_total": round(stats.elapsed_ms, 2),
                "elapsed_ms_per_msg": round(stats.elapsed_ms / n_msgs, 3) if n_msgs else 0.0,
                "peak_memory_kb": round(peak_mem / 1024.0, 1),
                "sqlite_bytes_delta": after_bytes - base_bytes,
                "sqlite_bytes_per_msg": round((after_bytes - base_bytes) / n_msgs, 1) if n_msgs else 0.0,
                "mock_semantic_calls": pipe.semantic.calls if hasattr(pipe.semantic, "calls") else 0,
            },
            "failures": failures,
        }
        pipe.close()
        return res


def run_scale_simulation() -> list[dict[str, Any]]:
    """评估 100 / 1,000 / 10,000 / 100,000 条快照游标元数据开销 (隔离临时 SQLite)."""
    results = []
    for n in (100, 1000, 10000, 100000):
        with tempfile.TemporaryDirectory(prefix=f"cv_at_scale_{n}_") as td:
            dbp = Path(td) / "scale.db"
            conn = sqlite3.connect(str(dbp))
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute(
                "CREATE TABLE autotrack_cursors("
                "snapshot_id TEXT PRIMARY KEY, session_ref TEXT, parent_snapshot TEXT,"
                "last_block_idx INTEGER, content_fp TEXT, extractor_version TEXT, processed_at TEXT)"
            )
            t0 = time.perf_counter()
            rows = [
                (f"cv_{i:012x}", f"sess_{i % max(1, n // 5)}", f"cv_{i-1:012x}" if i > 0 else "", i % 40, f"{i:016x}", "rule-v0.1.0", "2026-12-22T00:00:00Z")
                for i in range(n)
            ]
            conn.executemany("INSERT INTO autotrack_cursors VALUES(?,?,?,?,?,?,?)", rows)
            conn.commit()
            insert_ms = (time.perf_counter() - t0) * 1000.0
            # 单条增量未处理快照判定查询耗时 (100 次平均)
            t1 = time.perf_counter()
            for k in range(100):
                conn.execute("SELECT last_block_idx, content_fp FROM autotrack_cursors WHERE snapshot_id=?", (f"cv_{(k * 97) % n:012x}",)).fetchone()
            lookup_us = ((time.perf_counter() - t1) * 1_000_000.0) / 100.0
            conn.close()
            size_kb = dbp.stat().st_size / 1024.0
            results.append({
                "snapshots": n,
                "insert_total_ms": round(insert_ms, 1),
                "lookup_us_per_snap": round(lookup_us, 1),
                "cursor_db_kb": round(size_kb, 1),
            })
    return results


def main() -> None:
    if not OUT_PATH.exists():
        corpus = build_corpus()
    else:
        corpus = json.loads(OUT_PATH.read_text(encoding="utf-8"))

    # 校验 frozen_val 未被篡改
    frozen_payload = [m for m in corpus["messages"] if m["project_id"].startswith("val_")]
    actual_sha = hashlib.sha256(json.dumps(frozen_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    expected_sha = corpus["meta"]["frozen_val_sha256"]
    assert actual_sha == expected_sha, f"FROZEN_VAL 校验失败! expected={expected_sha} actual={actual_sha}"

    dev_res = evaluate_split(corpus, "dev")
    val_res = evaluate_split(corpus, "frozen_val")
    scale_res = run_scale_simulation()

    out = {
        "disclaimer": "合成数据验证结果仅用于技术可行性验证，不代表真实用户生产准确率。",
        "dataset_meta": corpus["meta"],
        "frozen_sha_verified": True,
        "dev": dev_res,
        "frozen_val": val_res,
        "scale_simulation": scale_res,
    }
    res_path = HERE / "eval_results.json"
    res_path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    for label, r in (("DEV", dev_res), ("FROZEN_VAL", val_res)):
        print(f"\n=== {label} ({r['projects']} projects, {r['messages_total']} msgs) ===")
        print(f"  New task (ALL)      P={r['new_task_all']['precision']}  R={r['new_task_all']['recall']}")
        print(f"  New task (HIGH)     P={r['new_task_high_conf']['precision']}  R={r['new_task_high_conf']['recall']}  cov={r['new_task_high_conf']['coverage']}  retained={r['new_task_high_conf']['retained_as_candidate']}")
        print(f"  Task link acc       {r['task_link_accuracy']}")
        print(f"  Duplicate create    {r['duplicate_creation_rate']}")
        print(f"  Question FP         {r['question_false_positive_rate']}")
        print(f"  Quoted/pasted FP    {r['quoted_pasted_misid_rate']}")
        print(f"  AI proposal esc     {r['ai_proposal_escalation_rate']}")
        print(f"  Event type acc      {r['event_type_accuracy']}")
        print(f"  Retained cand ratio {r['candidate_retained_ratio']}")
        print(f"  Cross-proj/Acc/Res  cross={r['cross_project_error_attribution']} unauth_acc={r['unauthorized_acceptances']} unauth_res={r['unauthorized_paused_resumes']} resync_dups={r['resync_idempotency_new_duplicates']}")
        print(f"  Conflicts detected  {r['conflicts_detected']}")
        print(f"  Perf                {r['perf']}")
        print(f"  Failures ({len(r['failures'])}):")
        for f in r["failures"][:18]:
            print(f"    - {f}")
    print("\n=== SCALE SIMULATION ===")
    for s in scale_res:
        print(f"  {s}")


if __name__ == "__main__":
    main()
