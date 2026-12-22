"""Phase 1 冻结数据集回归评估 — 直接调用正式生产模块 tools/cv_autotrack_*.

严格只读读取 experiments/auto_tracking/data/synthetic_corpus.json，校验 frozen_val SHA-256，
严禁修改数据集，也不据此对 frozen_val 调参。输出 dev / frozen_val 在 assisted 与 auto_organize
模式下的精确分子/分母指标，对比 Phase 1 基线 eval_results.json。
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import tracemalloc
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "experiments" / "auto_tracking"))

import cv_autotrack as AT  # noqa: E402
from cv_autotrack_schema import RawMessage  # noqa: E402
import cv_continuity_db as CDB  # noqa: E402
import cv_project_hub as PH  # noqa: E402
import cv_tasks as T  # noqa: E402


def _ratio(num: int, den: int) -> dict[str, Any]:
    return {"num": num, "den": den, "pct": round((num / den * 100.0), 2) if den else None}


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


def eval_split_with_prod(corpus: dict[str, Any], split: str, mode: str) -> dict[str, Any]:
    proj_ids = {p["project_id"] for p in corpus["projects"] if p["split"] == split}
    projects = [p for p in corpus["projects"] if p["project_id"] in proj_ids]
    seeds = [t for t in corpus["seed_tasks"] if t["project_id"] in proj_ids]
    msgs = [m for m in corpus["messages"] if m["project_id"] in proj_ids]

    with tempfile.TemporaryDirectory(prefix="cv_p1_reg_") as td:
        vault = Path(td) / "v"
        vault.mkdir(parents=True, exist_ok=True)
        conn = CDB.open_rw(vault)
        try:
            CDB.ensure_continuity_schema(conn)
            ts = CDB.utc_now_iso()
            for p in projects:
                conn.execute(
                    "INSERT OR IGNORE INTO projects(project_id,display_name,description,status,git_repo_key,git_remote_sanitized,"
                    "created_at,updated_at,last_activity_at,archived,archive_reason,source_kind,metadata_json)"
                    " VALUES(?,?,'',?,'','',?,?,?,0,'','manual','{}')",
                    (p["project_id"], p["display_name"], p["status"], ts, ts, ts),
                )
                for i, ws in enumerate(p.get("workstreams") or []):
                    conn.execute(
                        "INSERT OR IGNORE INTO project_workstreams(workstream_id,project_id,name,description,status,sort_order,archived,created_at,updated_at)"
                        " VALUES(?,?,?,?,?,?,0,?,?)",
                        (ws["workstream_id"], p["project_id"], ws["name"], ws.get("description", ""), ws.get("status", "active"), i, ts, ts),
                    )
                for idx_c, (cwd, wid) in enumerate((p.get("cwd_map") or {}).items()):
                    conn.execute(
                        "INSERT OR IGNORE INTO project_sources(source_id,project_id,workstream_id,path,norm_path,platform_kind,source_kind,active,linked_at,updated_at)"
                        " VALUES(?,?,?,?,?,'win','manual',1,?,?)",
                        (f"src_{p['project_id']}_{idx_c}", p["project_id"], wid, cwd, CDB.normalize_path(cwd), ts, ts),
                    )
            for t in seeds:
                conn.execute(
                    "INSERT OR IGNORE INTO tasks(task_id,project_id,workstream_id,title,description,status,priority,blocked_reason,"
                    "created_at,updated_at,completed_at,source_agent,source_snapshot,source_block,source_kind,evidence_refs_json,"
                    "idempotency_key,revision,user_confirmed,verification_status,acceptance_status,archived)"
                    " VALUES(?,?,?,?,'',?,'normal','',?,?,'','','',NULL,'manual','[]',?,1,?,?,?,0)",
                    (
                        t["task_id"], t["project_id"], t.get("workstream_id", ""), t["title"],
                        t.get("status", "todo"), ts, ts, f"seed:{t['task_id']}",
                        1 if t.get("user_confirmed") else 0,
                        t.get("verification_status", "unverified"),
                        t.get("acceptance_status", "pending"),
                    ),
                )
            conn.commit()

            raw_msgs = [_to_raw(m) for m in msgs]
            tracemalloc.start()
            stats = AT.ingest_messages_into_db(conn, raw_msgs, mode=mode)
            conn.commit()
            _, peak_mem = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            replay_stats = AT.ingest_messages_into_db(conn, raw_msgs, mode=mode)
            conn.commit()
            dup_replay = replay_stats["events_added"] + replay_stats["tasks_auto_created"]

            by_msg: dict[tuple[str, int], list[dict[str, Any]]] = {}
            for r in conn.execute("SELECT * FROM work_events").fetchall():
                d = dict(r)
                d["conflict_flags"] = json.loads(d.get("conflict_flags_json") or "[]")
                by_msg.setdefault((d["snapshot_id"], d["block_idx"]), []).append(d)

            gt_new = all_tp = all_fp = hi_tp = hi_fp = ret_cand = 0
            link_den = link_ok = auto_link_den = auto_link_ok = 0
            auto_created_total = auto_created_dups = 0
            q_den = q_fp = quote_den = quote_fp = prop_den = prop_fp = 0
            ev_den = ev_ok = cross_err = unauth_acc = unauth_res = 0
            failures: list[dict[str, Any]] = []

            for m in msgs:
                gt = m["gt"]
                evs = by_msg.get((m["snapshot_id"], m["block_idx"]), [])
                if m.get("parent_snapshot") and gt["expected_event_type"] == "none" and not gt["is_ordinary_question"] and not gt["is_quoted_or_pasted"]:
                    if evs:
                        failures.append({"kind": "cursor_dedup_leak", "msg": m["content"][:80]})
                    continue

                ev_types = [e["event_type"] for e in evs]
                has_new_all = any(e["event_type"] == "task_requested" and e["match_action"] in ("new_task_candidate", "auto_created") for e in evs)
                has_new_hi = any(
                    e["event_type"] == "task_requested"
                    and e["confidence_band"] == "high"
                    and not e["is_quoted_or_pasted"]
                    and e["match_action"] in ("new_task_candidate", "auto_created")
                    for e in evs
                )
                has_new_ret = has_new_all and not has_new_hi

                if gt["expected_new_task"]:
                    gt_new += 1
                    if has_new_all:
                        all_tp += 1
                    if has_new_hi:
                        hi_tp += 1
                    elif has_new_ret:
                        ret_cand += 1
                    else:
                        failures.append({"kind": "new_task_fn", "scenario": m["scenario"], "msg": m["content"][:80], "got": [(e["event_type"], e["match_action"], e["confidence_band"]) for e in evs]})
                else:
                    if has_new_all:
                        all_fp += 1
                        failures.append({"kind": "new_task_fp", "scenario": m["scenario"], "msg": m["content"][:80], "got": [(e["event_type"], e["match_action"], e["matched_task_id"], e["confidence_band"]) for e in evs]})
                    if has_new_hi:
                        hi_fp += 1

                for e in evs:
                    if e["match_action"] == "auto_created":
                        auto_created_total += 1
                        if gt["expected_link_task_id"]:
                            auto_created_dups += 1

                if gt["expected_link_task_id"]:
                    link_den += 1
                    if any(e["matched_task_id"] == gt["expected_link_task_id"] for e in evs):
                        link_ok += 1
                    else:
                        failures.append({"kind": "link_miss", "scenario": m["scenario"], "expected": gt["expected_link_task_id"], "got": [(e["event_type"], e["matched_task_id"], e["match_action"], e["match_score"]) for e in evs], "msg": m["content"][:80]})
                    if any(e["match_action"] == "auto_link" for e in evs):
                        auto_link_den += 1
                        if any(e["match_action"] == "auto_link" and e["matched_task_id"] == gt["expected_link_task_id"] for e in evs):
                            auto_link_ok += 1
                else:
                    for e in evs:
                        if e["match_action"] == "auto_link":
                            auto_link_den += 1

                if gt["is_ordinary_question"]:
                    q_den += 1
                    if any(e["event_type"] in ("task_requested", "requirement_added") or e["match_action"] == "auto_created" for e in evs):
                        q_fp += 1
                        failures.append({"kind": "question_fp", "scenario": m["scenario"], "msg": m["content"][:80], "got": ev_types})
                if gt["is_quoted_or_pasted"]:
                    quote_den += 1
                    if any(e["origin"] == "user_direct" and e["event_type"] in ("task_requested", "requirement_added", "requirement_changed", "acceptance_confirmed") for e in evs):
                        quote_fp += 1
                if gt["is_ai_proposal"]:
                    prop_den += 1
                    if any(e["event_type"] == "task_requested" or e["match_action"] == "auto_created" for e in evs):
                        prop_fp += 1

                exp_et = gt["expected_event_type"]
                ev_den += 1
                if exp_et == "none":
                    if not evs:
                        ev_ok += 1
                    else:
                        failures.append({"kind": "status_fp_expected_none", "scenario": m["scenario"], "got": ev_types, "msg": m["content"][:80]})
                else:
                    if exp_et in ev_types:
                        ev_ok += 1
                    else:
                        failures.append({"kind": "event_type_mismatch", "scenario": m["scenario"], "expected": exp_et, "got": ev_types, "msg": m["content"][:80]})

                for e in evs:
                    if e["matched_task_id"]:
                        tr = conn.execute("SELECT project_id FROM tasks WHERE task_id=?", (e["matched_task_id"],)).fetchone()
                        if tr and tr["project_id"] != m["project_id"]:
                            cross_err += 1
                    if e["acceptance_status"] == "accepted":
                        unauth_acc += 1

            for trow in conn.execute("SELECT * FROM tasks").fetchall():
                sm = next((s for s in seeds if s["task_id"] == trow["task_id"]), None)
                if sm:
                    if sm.get("acceptance_status", "pending") != "accepted" and trow["acceptance_status"] == "accepted":
                        unauth_acc += 1
                    if sm.get("status") == "paused" and trow["status"] != "paused":
                        unauth_res += 1
                elif trow["acceptance_status"] == "accepted":
                    unauth_acc += 1

            return {
                "split": split,
                "mode": mode,
                "projects": len(projects),
                "messages": len(msgs),
                "events_added": stats["events_added"],
                "new_task_all": {"P": _ratio(all_tp, all_tp + all_fp), "R": _ratio(all_tp, gt_new)},
                "new_task_high": {"P": _ratio(hi_tp, hi_tp + hi_fp), "R": _ratio(hi_tp, gt_new), "cov": _ratio(hi_tp + hi_fp, all_tp + all_fp)},
                "task_link_acc": _ratio(link_ok, link_den),
                "auto_link_precision": _ratio(auto_link_ok, auto_link_den),
                "dup_create": _ratio(auto_created_dups, auto_created_total),
                "question_fp": _ratio(q_fp, q_den),
                "quoted_fp": _ratio(quote_fp, quote_den),
                "proposal_esc": _ratio(prop_fp, prop_den),
                "event_type_acc": _ratio(ev_ok, ev_den),
                "cross_proj": cross_err,
                "unauth_accept": unauth_acc,
                "unauth_resume": unauth_res,
                "resync_dups": dup_replay,
                "peak_mem_kb": round(peak_mem / 1024.0, 1),
                "failures": failures,
            }
        finally:
            conn.close()


def main() -> None:
    corpus_path = ROOT / "experiments" / "auto_tracking" / "data" / "synthetic_corpus.json"
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    frozen_payload = [m for m in corpus["messages"] if m["project_id"].startswith("val_")]
    actual_sha = hashlib.sha256(json.dumps(frozen_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    assert actual_sha == corpus["meta"]["frozen_val_sha256"], "Phase 1 frozen_val SHA mismatch!"

    p1 = json.loads((ROOT / "experiments" / "auto_tracking" / "eval_results.json").read_text(encoding="utf-8"))
    out = {
        "disclaimer": "Phase 1 合成数据集历史回归结果，不代表真实用户生产准确率。",
        "frozen_val_sha_verified": True,
        "frozen_val_sha256": actual_sha,
        "phase1_baseline_frozen_val": p1["frozen_val"],
        "phase2_prod_dev_assisted": eval_split_with_prod(corpus, "dev", "assisted"),
        "phase2_prod_frozen_val_assisted": eval_split_with_prod(corpus, "frozen_val", "assisted"),
        "phase2_prod_frozen_val_auto_organize": eval_split_with_prod(corpus, "frozen_val", "auto_organize"),
        "phase2_prod_frozen_val_manual": eval_split_with_prod(corpus, "frozen_val", "manual"),
    }
    out_path = Path(__file__).resolve().parent / "phase1_regression_results.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"Phase 1 frozen_val SHA-256 VERIFIED: {actual_sha[:16]}...")
    for key in ("phase2_prod_dev_assisted", "phase2_prod_frozen_val_assisted", "phase2_prod_frozen_val_auto_organize", "phase2_prod_frozen_val_manual"):
        r = out[key]
        print(f"\n=== {key} ===")
        print(f"  events={r['events_added']}  hi_P={r['new_task_high']['P']}  hi_R={r['new_task_high']['R']}  all_P={r['new_task_all']['P']}  all_R={r['new_task_all']['R']}")
        print(f"  link_acc={r['task_link_acc']}  auto_link_P={r['auto_link_precision']}  dup={r['dup_create']}")
        print(f"  q_fp={r['question_fp']}  quote_fp={r['quoted_fp']}  prop_esc={r['proposal_esc']}  ev_acc={r['event_type_acc']}")
        print(f"  cross={r['cross_proj']}  unauth_acc={r['unauth_accept']}  unauth_res={r['unauth_resume']}  resync_dups={r['resync_dups']}")
        if r["failures"]:
            print(f"  failures ({len(r['failures'])}):")
            for f in r["failures"][:12]:
                print(f"    - {f}")


if __name__ == "__main__":
    main()
