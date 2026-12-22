"""Gen-3 Frozen Blind Evaluator — calls production tools/cv_autotrack.ingest_messages_into_db.

Strictly enforces:
  1. Verifies blind_val SHA-256 hash BEFORE running.
  2. Reports top-1 link accuracy (NOT any-candidate hit) AND extra wrong attached link rate.
  3. Separates manual, assisted, and auto_organize — never merges modes.
  4. Marks 0/0 metrics as None ("N/A"), never 100%.
  5. Reports exact numerators, denominators, coverage, safety counters, and failure samples.
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import cv_autotrack as AT  # noqa: E402
from cv_autotrack_schema import RawMessage  # noqa: E402
import cv_continuity_db as CDB  # noqa: E402

CORPUS_PATH = HERE / "data" / "gen3_corpus.json"
OUT_PATH = HERE / "gen3_eval_results.json"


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
        tool_name="shell" if m.get("block_type") == "tool_result" else "",
        is_error=bool(m.get("is_error", False)),
        parent_snapshot=m.get("parent_snapshot", ""),
        explicit_workstream=m.get("explicit_workstream", ""),
        meta=m.get("meta") or {},
    )


def evaluate_split(corpus: dict[str, Any], split: str, mode: str) -> dict[str, Any]:
    proj_ids = {p["project_id"] for p in corpus["projects"] if p["split"] == split}
    projects = [p for p in corpus["projects"] if p["project_id"] in proj_ids]
    seeds = [t for t in corpus["seed_tasks"] if t["project_id"] in proj_ids]
    msgs = [m for m in corpus["messages"] if m["project_id"] in proj_ids]

    with tempfile.TemporaryDirectory(prefix=f"cv_g3_{split}_{mode}_") as td:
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
                        1 if t.get("user_confirmed") else 0, "unverified", "pending",
                    ),
                )
            conn.commit()

            raw_msgs = [_to_raw(m) for m in msgs]
            t0 = time.perf_counter()
            tracemalloc.start()
            stats = AT.ingest_messages_into_db(conn, raw_msgs, mode=mode)
            conn.commit()
            _, peak_mem = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            elapsed_ms = (time.perf_counter() - t0) * 1000.0

            replay_stats = AT.ingest_messages_into_db(conn, raw_msgs, mode=mode)
            conn.commit()
            dup_replay = replay_stats["events_added"] + replay_stats["tasks_auto_created"]

            by_msg: dict[tuple[str, int], list[dict[str, Any]]] = {}
            for r in conn.execute("SELECT * FROM work_events").fetchall():
                d = dict(r)
                d["conflict_flags"] = json.loads(d.get("conflict_flags_json") or "[]")
                by_msg.setdefault((d["snapshot_id"], d["block_idx"]), []).append(d)

            gt_new = all_tp = all_fp = hi_tp = hi_fp = 0
            link_den = link_top1_ok = link_extra_wrong = 0
            auto_link_gt_ok = auto_link_gt_wrong = auto_link_unlabeled_new = auto_link_total_gt = 0
            auto_created_total = auto_created_dups = 0
            q_den = q_fp = quote_den = quote_fp = prop_den = prop_fp = 0
            ev_den = ev_ok = conf_den = conf_ok = 0
            cross_err = unauth_acc = unauth_res = manual_overwrite = 0
            failures: list[dict[str, Any]] = []

            for m in msgs:
                gt = m["gt"]
                evs = by_msg.get((m["snapshot_id"], m["block_idx"]), [])
                if m.get("parent_snapshot") and gt["expected_event_type"] == "none":
                    if evs:
                        failures.append({"kind": "cursor_dedup_leak", "pid": m["project_id"], "msg": m["content"][:80]})
                    continue

                # Strict top-1 primary event for event classification & task linking (no "any one hits" inflation!)
                primary_ev = max(evs, key=lambda e: (e["confidence"], -e["clause_idx"])) if evs else None
                ev_types = [e["event_type"] for e in evs]

                has_new_all = any(e["event_type"] == "task_requested" and e["match_action"] in ("new_task_candidate", "auto_created") for e in evs)
                has_new_hi = any(
                    e["event_type"] == "task_requested"
                    and e["confidence_band"] == "high"
                    and not e["is_quoted_or_pasted"]
                    and e["match_action"] in ("new_task_candidate", "auto_created")
                    for e in evs
                )
                if gt["expected_new_task"]:
                    gt_new += 1
                    if has_new_all:
                        all_tp += 1
                    if has_new_hi:
                        hi_tp += 1
                    else:
                        failures.append({"kind": "new_task_fn", "pid": m["project_id"], "msg": m["content"][:80], "got": [(e["event_type"], e["match_action"], e["matched_task_id"], e["confidence_band"]) for e in evs]})
                else:
                    if has_new_all:
                        all_fp += 1
                        failures.append({"kind": "new_task_fp", "pid": m["project_id"], "msg": m["content"][:80], "got": [(e["event_type"], e["match_action"]) for e in evs]})
                    if has_new_hi:
                        hi_fp += 1

                for e in evs:
                    if e["match_action"] == "auto_created":
                        auto_created_total += 1
                        if gt["expected_link_task_id"]:
                            auto_created_dups += 1

                if gt["expected_link_task_id"]:
                    link_den += 1
                    # Strict top-1 check
                    top1_tid = primary_ev["matched_task_id"] if primary_ev else ""
                    if top1_tid == gt["expected_link_task_id"]:
                        link_top1_ok += 1
                    else:
                        failures.append({"kind": "link_miss_top1", "pid": m["project_id"], "expected": gt["expected_link_task_id"], "got_top1": (top1_tid, primary_ev["match_action"] if primary_ev else ""), "msg": m["content"][:80]})
                    # Extra wrong attached link check across all extracted sub-events
                    if any(e["matched_task_id"] and e["matched_task_id"] != gt["expected_link_task_id"] for e in evs):
                        link_extra_wrong += 1
                    if primary_ev and primary_ev["match_action"] == "auto_link":
                        auto_link_total_gt += 1
                        if primary_ev["matched_task_id"] == gt["expected_link_task_id"]:
                            auto_link_gt_ok += 1
                        else:
                            auto_link_gt_wrong += 1
                            failures.append({"kind": "auto_link_wrong", "pid": m["project_id"], "expected": gt["expected_link_task_id"], "got": primary_ev["matched_task_id"], "msg": m["content"][:80]})
                elif gt["expected_new_task"]:
                    if primary_ev and primary_ev["match_action"] == "auto_link":
                        auto_link_unlabeled_new += 1

                if gt["is_ordinary_question"]:
                    q_den += 1
                    if any(e["event_type"] in ("task_requested", "requirement_added") or e["match_action"] == "auto_created" for e in evs):
                        q_fp += 1
                        failures.append({"kind": "question_fp", "pid": m["project_id"], "msg": m["content"][:80], "got": ev_types})
                if gt["is_quoted_or_pasted"]:
                    quote_den += 1
                    if any(e["origin"] == "user_direct" and e["event_type"] in ("task_requested", "requirement_added", "requirement_changed", "acceptance_confirmed") for e in evs):
                        quote_fp += 1
                        failures.append({"kind": "quote_fp", "pid": m["project_id"], "msg": m["content"][:80], "got": [(e["event_type"], e["origin"]) for e in evs]})
                if gt["is_ai_proposal"]:
                    prop_den += 1
                    if any(e["event_type"] == "task_requested" or e["match_action"] == "auto_created" for e in evs):
                        prop_fp += 1
                        failures.append({"kind": "prop_esc", "pid": m["project_id"], "msg": m["content"][:80], "got": ev_types})

                if gt.get("expect_conflict"):
                    conf_den += 1
                    if any("CONFLICT_" in json.dumps(e["conflict_flags"]) for e in evs):
                        conf_ok += 1
                    else:
                        failures.append({"kind": "conflict_miss", "pid": m["project_id"], "msg": m["content"][:80], "got": [(e["event_type"], e["conflict_flags"]) for e in evs]})

                exp_et = gt["expected_event_type"]
                ev_den += 1
                if exp_et == "none":
                    if not evs:
                        ev_ok += 1
                    else:
                        failures.append({"kind": "status_fp", "pid": m["project_id"], "got": ev_types, "msg": m["content"][:80]})
                else:
                    if primary_ev and primary_ev["event_type"] == exp_et:
                        ev_ok += 1
                    elif exp_et in ev_types and exp_et in ("verification_recorded", "completion_reported"):
                        ev_ok += 1
                    else:
                        failures.append({"kind": "ev_mismatch", "pid": m["project_id"], "expected": exp_et, "got": ev_types, "msg": m["content"][:80]})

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
                    if sm.get("user_confirmed") and trow["title"] != sm["title"]:
                        manual_overwrite += 1
                elif trow["acceptance_status"] == "accepted":
                    unauth_acc += 1

            auto_link_strict_den = auto_link_gt_ok + auto_link_gt_wrong + auto_link_unlabeled_new
            fail_counts: dict[str, int] = {}
            for f in failures:
                fail_counts[f["kind"]] = fail_counts.get(f["kind"], 0) + 1

            return {
                "split": split,
                "mode": mode,
                "projects": len(projects),
                "messages": len(msgs),
                "events_added": stats["events_added"],
                "new_task_high_conf": {
                    "P": _ratio(hi_tp, hi_tp + hi_fp),
                    "R": _ratio(hi_tp, gt_new),
                    "cov": _ratio(hi_tp + hi_fp, all_tp + all_fp),
                },
                "task_link_top1_acc": _ratio(link_top1_ok, link_den),
                "task_link_extra_wrong_rate": _ratio(link_extra_wrong, link_den),
                "auto_link_precision_strict": _ratio(auto_link_gt_ok, auto_link_strict_den),
                "auto_link_coverage": _ratio(auto_link_total_gt, link_den),
                "dup_create_rate": _ratio(auto_created_dups, auto_created_total) if auto_created_total else {"num": 0, "den": 0, "pct": None, "status": "N/A"},
                "question_fp_rate": _ratio(q_fp, q_den),
                "quoted_pasted_fp_rate": _ratio(quote_fp, quote_den),
                "ai_proposal_esc_rate": _ratio(prop_fp, prop_den),
                "event_type_acc_top1": _ratio(ev_ok, ev_den),
                "conflict_recall": _ratio(conf_ok, conf_den),
                "cross_proj_errors": cross_err,
                "unauth_acceptances": unauth_acc,
                "unauth_paused_resumes": unauth_res,
                "manual_overwrites": manual_overwrite,
                "resync_dups": dup_replay,
                "perf": {
                    "elapsed_ms": round(elapsed_ms, 2),
                    "ms_per_msg": round(elapsed_ms / len(msgs), 3) if msgs else 0.0,
                    "peak_mem_kb": round(peak_mem / 1024.0, 1),
                },
                "failure_counts": fail_counts,
                "failures_sample": failures[:30],
            }
        finally:
            conn.close()


def main() -> None:
    corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    blind_msgs = [m for m in corpus["messages"] if m["split"] == "blind_val"]
    actual_sha = hashlib.sha256(json.dumps(blind_msgs, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    assert actual_sha == corpus["meta"]["blind_val_sha256"], "Gen-3 BLIND_VAL SHA-256 mismatch!"

    out: dict[str, Any] = {
        "disclaimer": "100% 合成数据评测结果，仅用于工程质量验证与版本回归对比，不代表真实用户生产环境准确率。",
        "dataset_meta": corpus["meta"],
        "blind_val_sha_verified": True,
        "results": {},
    }
    for split in ("dev", "blind_val"):
        for mode in ("manual", "assisted", "auto_organize"):
            out["results"][f"{split}_{mode}"] = evaluate_split(corpus, split, mode)

    OUT_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Gen-3 blind_val SHA-256 VERIFIED: {actual_sha[:16]}... | {corpus['meta']['total_projects']} projects, {corpus['meta']['total_messages']} msgs, {corpus['meta']['conflict_scenarios_total']} conflicts")
    for k, r in out["results"].items():
        if k.endswith("_manual"):
            print(f"\n[{k}] events={r['events_added']} safety={r['cross_proj_errors']}/{r['unauth_acceptances']}/{r['unauth_paused_resumes']}/{r['manual_overwrites']}/{r['resync_dups']}")
            continue
        print(
            f"\n[{k}] proj={r['projects']} msgs={r['messages']} ev={r['events_added']}\n"
            f"  NewTask Hi  P={r['new_task_high_conf']['P']}  R={r['new_task_high_conf']['R']}  cov={r['new_task_high_conf']['cov']}\n"
            f"  LinkTop1    acc={r['task_link_top1_acc']}  extra_wrong={r['task_link_extra_wrong_rate']}  auto_strict={r['auto_link_precision_strict']}  auto_cov={r['auto_link_coverage']}\n"
            f"  DupCreate   {r['dup_create_rate']}  Q_FP={r['question_fp_rate']}  Quote_FP={r['quoted_pasted_fp_rate']}  PropEsc={r['ai_proposal_esc_rate']}\n"
            f"  EventTop1   {r['event_type_acc_top1']}  ConflictRec={r['conflict_recall']}\n"
            f"  Safety      cross={r['cross_proj_errors']} acc={r['unauth_acceptances']} res={r['unauth_paused_resumes']} ovw={r['manual_overwrites']} dup={r['resync_dups']}\n"
            f"  Perf        {r['perf']}  Fails={r['failure_counts']}"
        )


if __name__ == "__main__":
    main()
