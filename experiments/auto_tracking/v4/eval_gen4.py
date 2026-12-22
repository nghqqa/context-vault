"""Gen-4 Strict Natural-Language Evaluator (calls production cv_autotrack.ingest_messages_into_db).

Features:
  - Enforces SHA-256 verification of blind_val before scoring blind split.
  - Strictly separates manual, assisted, and auto_organize modes.
  - Wilson 95% confidence interval for every proportion metric.
  - Reports N/A for zero-denominator metrics (never fakes 100%).
  - Per-difficulty breakdown (L1..L6) including L6 abstention accuracy.
  - Prompt-request separation, ordinary-question FP, quote/pasted FP, AI proposal escalation.
  - Conflict recall overall and by conflict_kind.
  - Quietness / UX metrics: candidates per 100 msgs, noise candidate rate, effective task discovery rate,
    duplicate reminder rate, timeline aggregation ratio.
  - Optionally redacts blind_val failure snippets (--redact-blind) during dev work.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import tempfile
import time
import tracemalloc
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import cv_autotrack as AT  # noqa: E402
from cv_autotrack_schema import RawMessage  # noqa: E402
import cv_continuity_db as CDB  # noqa: E402

CORPUS_PATH = HERE / "data" / "gen4_corpus.json"
DEV_ONLY_PATH = HERE / "data" / "gen4_dev_only.json"


def _wilson_ci(num: int, den: int, z: float = 1.959964) -> tuple[float, float] | None:
    if den <= 0:
        return None
    p = num / den
    z2 = z * z
    denom = 1.0 + z2 / den
    center = (p + z2 / (2.0 * den)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * den)) / den) / denom
    return (round(max(0.0, center - half) * 100.0, 2), round(min(1.0, center + half) * 100.0, 2))


def _ratio(num: int, den: int) -> dict[str, Any]:
    if den <= 0:
        return {"num": 0, "den": 0, "pct": None, "ci95": None, "status": "N/A"}
    return {
        "num": num,
        "den": den,
        "pct": round((num / den) * 100.0, 2),
        "ci95": _wilson_ci(num, den),
    }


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
        tool_name=m.get("tool_name") or ("shell" if m.get("block_type") == "tool_result" else ""),
        is_error=bool(m.get("is_error", False)),
        parent_snapshot=m.get("parent_snapshot", ""),
        explicit_workstream=m.get("explicit_workstream", ""),
        meta=m.get("meta") or {},
    )


def evaluate_split(
    corpus: dict[str, Any],
    split: str,
    mode: str,
    *,
    show_failures: bool = True,
    max_failures: int = 40,
) -> dict[str, Any]:
    raw_projs = corpus["projects"]
    proj_iter = list(raw_projs.values()) if isinstance(raw_projs, dict) else list(raw_projs)
    raw_tasks = corpus.get("tasks") if "tasks" in corpus else corpus.get("seed_tasks", [])
    task_iter = list(raw_tasks.values()) if isinstance(raw_tasks, dict) else list(raw_tasks)

    proj_ids = {p["project_id"] for p in proj_iter if p["split"] == split}
    projects = [p for p in proj_iter if p["project_id"] in proj_ids]
    seeds = [t for t in task_iter if t["project_id"] in proj_ids]
    msgs = [m for m in corpus["messages"] if m["project_id"] in proj_ids]

    with tempfile.TemporaryDirectory(prefix=f"cv_g4_{split}_{mode}_") as td:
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
                    (
                        p["project_id"],
                        p.get("display_name") or p.get("scenario") or p["project_id"],
                        p.get("status", "active"),
                        ts,
                        ts,
                        ts,
                    ),
                )
                for i, ws in enumerate(p.get("workstreams") or []):
                    conn.execute(
                        "INSERT OR IGNORE INTO project_workstreams(workstream_id,project_id,name,description,status,sort_order,archived,created_at,updated_at)"
                        " VALUES(?,?,?,?,?,?,0,?,?)",
                        (
                            ws["workstream_id"],
                            p["project_id"],
                            ws["name"],
                            ws.get("description", ""),
                            ws.get("status", "active"),
                            i,
                            ts,
                            ts,
                        ),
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
                        t["task_id"],
                        t["project_id"],
                        t.get("workstream_id", ""),
                        t["title"],
                        t.get("status", "in_progress"),
                        ts,
                        ts,
                        f"seed:{t['task_id']}",
                        1 if t.get("user_confirmed", True) else 0,
                        "unverified",
                        "pending",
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

            by_msg: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
            all_evs: list[dict[str, Any]] = []
            for r in conn.execute("SELECT * FROM work_events").fetchall():
                d = dict(r)
                d["conflict_flags"] = json.loads(d.get("conflict_flags_json") or "[]")
                by_msg[(d["snapshot_id"], d["block_idx"])].append(d)
                all_evs.append(d)

            gt_new = all_tp = all_fp = hi_tp = hi_fp = 0
            link_den = link_top1_ok = link_extra_wrong = 0
            auto_link_gt_ok = auto_link_gt_wrong = auto_link_total_gt = auto_link_unlabeled_new = 0
            abstain_den = abstain_ok = abstain_auto_linked = 0
            by_diff: dict[str, dict[str, int]] = defaultdict(lambda: {"den": 0, "top1_ok": 0, "auto_ok": 0, "auto_den": 0, "cand_ok": 0, "abstain_ok": 0})
            auto_created_total = auto_created_dups = 0
            q_den = q_fp = prompt_den = prompt_fp = quote_den = quote_fp = prop_den = prop_fp = 0
            ev_den = ev_ok = conf_den = conf_ok = 0
            conf_by_kind: dict[str, dict[str, int]] = defaultdict(lambda: {"den": 0, "ok": 0})
            cross_err = unauth_acc = unauth_res = manual_overwrite = 0
            cand_total = cand_noise = 0
            failures: list[dict[str, Any]] = []

            for m in msgs:
                gt = m["gt"]
                evs = by_msg.get((m["snapshot_id"], m["block_idx"]), [])

                primary_ev = max(evs, key=lambda e: (e["confidence"], -e["clause_idx"])) if evs else None
                ev_types = [e["event_type"] for e in evs]

                has_new_all = any(
                    e["event_type"] == "task_requested"
                    and e["match_action"] in ("new_task_candidate", "auto_created")
                    for e in evs
                )
                has_new_hi = any(
                    e["event_type"] == "task_requested"
                    and e["confidence_band"] == "high"
                    and not e["is_quoted_or_pasted"]
                    and e["match_action"] in ("new_task_candidate", "auto_created")
                    for e in evs
                )
                if has_new_all:
                    cand_total += 1
                    if not gt["expected_new_task"]:
                        cand_noise += 1

                if gt["expected_new_task"]:
                    gt_new += 1
                    if has_new_all:
                        all_tp += 1
                    if has_new_hi:
                        hi_tp += 1
                    else:
                        failures.append({
                            "kind": "new_task_fn",
                            "pid": m["project_id"],
                            "msg": m["content"][:90],
                            "exp_ev": gt["expected_event_type"],
                            "got": [(e["event_type"], e["match_action"], e["matched_task_id"], e["confidence_band"]) for e in evs],
                        })
                else:
                    if has_new_all:
                        all_fp += 1
                        failures.append({
                            "kind": "new_task_fp",
                            "pid": m["project_id"],
                            "msg": m["content"][:90],
                            "exp_ev": gt["expected_event_type"],
                            "is_q": gt.get("is_ordinary_question"),
                            "is_pr": gt.get("is_prompt_request"),
                            "got": [(e["event_type"], e["match_action"]) for e in evs],
                        })
                    if has_new_hi:
                        hi_fp += 1

                for e in evs:
                    if e["match_action"] == "auto_created":
                        auto_created_total += 1
                        if gt.get("expected_link_task_id"):
                            auto_created_dups += 1

                diff = str(gt.get("link_difficulty") or "")
                exp_link = str(gt.get("expected_link_task_id") or "")
                exp_abstain = bool(gt.get("expect_abstain", False))
                if exp_abstain or diff == "L6":
                    abstain_den += 1
                    by_diff["L6"]["den"] += 1
                    if not primary_ev or primary_ev["match_action"] != "auto_link":
                        abstain_ok += 1
                        by_diff["L6"]["abstain_ok"] += 1
                    else:
                        abstain_auto_linked += 1
                        by_diff["L6"]["auto_den"] += 1
                        failures.append({
                            "kind": "abstain_violated",
                            "pid": m["project_id"],
                            "got": (primary_ev["matched_task_id"], primary_ev["match_score"], primary_ev["match_reasons"]),
                            "msg": m["content"][:90],
                        })
                elif exp_link:
                    link_den += 1
                    dk = diff or "UNLABELED"
                    by_diff[dk]["den"] += 1
                    top1_tid = primary_ev["matched_task_id"] if primary_ev else ""
                    if top1_tid == exp_link:
                        link_top1_ok += 1
                        by_diff[dk]["top1_ok"] += 1
                        if primary_ev and primary_ev["match_action"] == "candidate_link":
                            by_diff[dk]["cand_ok"] += 1
                    else:
                        failures.append({
                            "kind": f"link_miss_{dk}",
                            "pid": m["project_id"],
                            "expected": exp_link,
                            "got_top1": (top1_tid, primary_ev["match_action"] if primary_ev else "", primary_ev["match_score"] if primary_ev else 0.0),
                            "msg": m["content"][:90],
                        })
                    if any(e["matched_task_id"] and e["matched_task_id"] != exp_link for e in evs):
                        link_extra_wrong += 1
                    if primary_ev and primary_ev["match_action"] == "auto_link":
                        auto_link_total_gt += 1
                        by_diff[dk]["auto_den"] += 1
                        if primary_ev["matched_task_id"] == exp_link:
                            auto_link_gt_ok += 1
                            by_diff[dk]["auto_ok"] += 1
                        else:
                            auto_link_gt_wrong += 1
                            failures.append({
                                "kind": f"auto_link_wrong_{dk}",
                                "pid": m["project_id"],
                                "expected": exp_link,
                                "got": (primary_ev["matched_task_id"], primary_ev["match_score"]),
                                "msg": m["content"][:90],
                            })
                elif gt["expected_new_task"]:
                    if primary_ev and primary_ev["match_action"] == "auto_link":
                        auto_link_unlabeled_new += 1

                if gt.get("is_ordinary_question"):
                    q_den += 1
                    if any(e["event_type"] in ("task_requested", "requirement_added") or e["match_action"] == "auto_created" for e in evs):
                        q_fp += 1
                        failures.append({"kind": "question_fp", "pid": m["project_id"], "msg": m["content"][:90], "got": ev_types})
                if gt.get("is_prompt_request"):
                    prompt_den += 1
                    if any(e["event_type"] in ("task_requested", "requirement_added") or e["match_action"] == "auto_created" for e in evs):
                        prompt_fp += 1
                        failures.append({"kind": "prompt_req_fp", "pid": m["project_id"], "msg": m["content"][:90], "got": ev_types})
                if gt.get("is_quoted_or_pasted"):
                    quote_den += 1
                    if any(
                        e["origin"] == "user_direct"
                        and e["event_type"] in ("task_requested", "requirement_added", "requirement_changed", "acceptance_confirmed")
                        for e in evs
                    ):
                        quote_fp += 1
                        failures.append({"kind": "quote_fp", "pid": m["project_id"], "msg": m["content"][:90], "got": [(e["event_type"], e["origin"]) for e in evs]})
                if gt.get("is_ai_proposal"):
                    prop_den += 1
                    if any(e["event_type"] == "task_requested" or e["match_action"] == "auto_created" for e in evs):
                        prop_fp += 1
                        failures.append({"kind": "prop_esc", "pid": m["project_id"], "msg": m["content"][:90], "got": ev_types})

                if gt.get("expect_conflict"):
                    conf_den += 1
                    ck = str(gt.get("conflict_kind") or "unspecified")
                    conf_by_kind[ck]["den"] += 1
                    if any("CONFLICT_" in json.dumps(e["conflict_flags"]) for e in evs):
                        conf_ok += 1
                        conf_by_kind[ck]["ok"] += 1
                    else:
                        failures.append({
                            "kind": f"conflict_miss_{ck}",
                            "pid": m["project_id"],
                            "msg": m["content"][:90],
                            "got": [(e["event_type"], e["conflict_flags"]) for e in evs],
                        })

                exp_et = gt["expected_event_type"]
                ev_den += 1
                if exp_et == "none":
                    if not evs:
                        ev_ok += 1
                    else:
                        failures.append({"kind": "status_fp", "pid": m["project_id"], "got": ev_types, "msg": m["content"][:90]})
                else:
                    if primary_ev and primary_ev["event_type"] == exp_et:
                        ev_ok += 1
                    elif exp_et in ev_types and exp_et in ("verification_recorded", "completion_reported"):
                        ev_ok += 1
                    else:
                        failures.append({"kind": "ev_mismatch", "pid": m["project_id"], "expected": exp_et, "got": ev_types, "msg": m["content"][:90]})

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
                    if sm.get("user_confirmed", True) and trow["title"] != sm["title"]:
                        manual_overwrite += 1
                elif trow["acceptance_status"] == "accepted":
                    unauth_acc += 1

            auto_link_strict_den = auto_link_gt_ok + auto_link_gt_wrong + auto_link_unlabeled_new + abstain_auto_linked
            agg_keys = len({e["aggregation_key"] for e in all_evs})
            non_dup_msgs = len(msgs)
            fail_counts = dict(Counter(f["kind"] for f in failures))

            diff_report = {}
            for dk in ("L1", "L2", "L3", "L4", "L5", "L6"):
                st = by_diff.get(dk)
                if not st or st["den"] == 0:
                    continue
                if dk == "L6":
                    diff_report[dk] = {"abstain_acc": _ratio(st["abstain_ok"], st["den"]), "false_auto_links": st["auto_den"]}
                else:
                    diff_report[dk] = {
                        "top1_acc": _ratio(st["top1_ok"], st["den"]),
                        "auto_strict_prec": _ratio(st["auto_ok"], st["auto_den"]),
                        "auto_cov": _ratio(st["auto_den"], st["den"]),
                        "cand_hits": st["cand_ok"],
                    }

            l3_5_den = sum(by_diff[k]["den"] for k in ("L3", "L4", "L5"))
            l3_5_ok = sum(by_diff[k]["top1_ok"] for k in ("L3", "L4", "L5"))
            l3_5_auto_den = sum(by_diff[k]["auto_den"] for k in ("L3", "L4", "L5"))
            l3_5_auto_ok = sum(by_diff[k]["auto_ok"] for k in ("L3", "L4", "L5"))

            res: dict[str, Any] = {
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
                "new_task_all": {
                    "P": _ratio(all_tp, all_tp + all_fp),
                    "R": _ratio(all_tp, gt_new),
                },
                "task_link_top1_acc": _ratio(link_top1_ok, link_den),
                "task_link_l3_l5_top1_acc": _ratio(l3_5_ok, l3_5_den),
                "task_link_l3_l5_auto_prec": _ratio(l3_5_auto_ok, l3_5_auto_den),
                "task_link_extra_wrong_rate": _ratio(link_extra_wrong, link_den),
                "auto_link_precision_strict": _ratio(auto_link_gt_ok, auto_link_strict_den),
                "auto_link_coverage": _ratio(auto_link_total_gt, link_den),
                "abstain_l6_acc": _ratio(abstain_ok, abstain_den),
                "by_difficulty": diff_report,
                "dup_create_rate": _ratio(auto_created_dups, auto_created_total),
                "question_fp_rate": _ratio(q_fp, q_den),
                "prompt_req_fp_rate": _ratio(prompt_fp, prompt_den),
                "quoted_pasted_fp_rate": _ratio(quote_fp, quote_den),
                "ai_proposal_esc_rate": _ratio(prop_fp, prop_den),
                "event_type_acc_top1": _ratio(ev_ok, ev_den),
                "conflict_recall": _ratio(conf_ok, conf_den),
                "conflict_by_kind": {k: _ratio(v["ok"], v["den"]) for k, v in sorted(conf_by_kind.items())},
                "ux_quietness": {
                    "candidates_per_100_msgs": round((cand_total / max(1, non_dup_msgs)) * 100.0, 2),
                    "noise_candidate_rate": _ratio(cand_noise, cand_total),
                    "effective_task_discovery_rate": _ratio(all_tp, gt_new),
                    "timeline_agg_ratio": _ratio(agg_keys, len(all_evs)),
                    "events_per_100_msgs": round((len(all_evs) / max(1, non_dup_msgs)) * 100.0, 2),
                },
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
            }
            if show_failures:
                res["failures_sample"] = failures[:max_failures]
            return res
        finally:
            conn.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "blind_val", "both"], default="dev")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--redact-blind", action="store_true")
    ap.add_argument("--max-failures", type=int, default=40)
    args = ap.parse_args()

    if args.split == "dev":
        corpus = json.loads(DEV_ONLY_PATH.read_text(encoding="utf-8"))
        splits = ("dev",)
    else:
        corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
        blind_msgs = [m for m in corpus["messages"] if m["split"] == "blind_val"]
        actual_sha = hashlib.sha256(
            json.dumps(blind_msgs, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        manifest_path = HERE / "data" / "gen4_manifest.json"
        expected_sha = (
            corpus.get("meta", {}).get("blind_val_sha256")
            or json.loads(manifest_path.read_text(encoding="utf-8"))["blind_val_sha256"]
        )
        assert actual_sha == expected_sha, f"Gen-4 blind_val SHA-256 mismatch: {actual_sha} != {expected_sha}"
        splits = ("blind_val",) if args.split == "blind_val" else ("dev", "blind_val")

    out: dict[str, Any] = {
        "disclaimer": "100% 合成自然语言评测集，仅用于工程验证与版本回归对比，不代表真实用户生产准确率。",
        "dataset_meta": corpus.get("meta", {}),
        "results": {},
    }
    for sp in splits:
        for mode in ("manual", "assisted", "auto_organize"):
            out["results"][f"{sp}_{mode}"] = evaluate_split(
                corpus,
                sp,
                mode,
                show_failures=(not (args.redact_blind and sp == "blind_val")),
                max_failures=args.max_failures,
            )

    out_path = args.out or (HERE / ("gen4_dev_results.json" if args.split == "dev" else "gen4_blind_results.json"))
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for k, r in out["results"].items():
        if k.endswith("_manual"):
            print(f"[{k}] ev={r['events_added']} safety={r['cross_proj_errors']}/{r['unauth_acceptances']}/{r['unauth_paused_resumes']}/{r['manual_overwrites']}/{r['resync_dups']}")
            continue
        print(
            f"\n[{k}] proj={r['projects']} msgs={r['messages']} ev={r['events_added']}\n"
            f"  NewTask Hi  P={r['new_task_high_conf']['P']['pct']}% ({r['new_task_high_conf']['P']['num']}/{r['new_task_high_conf']['P']['den']}) "
            f"R={r['new_task_high_conf']['R']['pct']}% ({r['new_task_high_conf']['R']['num']}/{r['new_task_high_conf']['R']['den']})\n"
            f"  LinkTop1    all={r['task_link_top1_acc']['pct']}% ({r['task_link_top1_acc']['num']}/{r['task_link_top1_acc']['den']}) "
            f"L3-L5={r['task_link_l3_l5_top1_acc']['pct']}% ({r['task_link_l3_l5_top1_acc']['num']}/{r['task_link_l3_l5_top1_acc']['den']}) "
            f"auto_strict={r['auto_link_precision_strict']['pct']}% ({r['auto_link_precision_strict']['num']}/{r['auto_link_precision_strict']['den']}) "
            f"cov={r['auto_link_coverage']['pct']}% L6_abstain={r['abstain_l6_acc']['pct']}% ({r['abstain_l6_acc']['num']}/{r['abstain_l6_acc']['den']})\n"
            f"  FP Guards   Q={r['question_fp_rate']['num']}/{r['question_fp_rate']['den']} "
            f"Prompt={r['prompt_req_fp_rate']['num']}/{r['prompt_req_fp_rate']['den']} "
            f"Quote={r['quoted_pasted_fp_rate']['num']}/{r['quoted_pasted_fp_rate']['den']} "
            f"Prop={r['ai_proposal_esc_rate']['num']}/{r['ai_proposal_esc_rate']['den']} "
            f"Dup={r['dup_create_rate']['pct'] if r['dup_create_rate']['pct'] is not None else 'N/A'}\n"
            f"  EventTop1   {r['event_type_acc_top1']['pct']}% ({r['event_type_acc_top1']['num']}/{r['event_type_acc_top1']['den']}) "
            f"ConflictRec={r['conflict_recall']['pct']}% ({r['conflict_recall']['num']}/{r['conflict_recall']['den']})\n"
            f"  UX Quiet    cands/100={r['ux_quietness']['candidates_per_100_msgs']} noise={r['ux_quietness']['noise_candidate_rate']['pct']}% agg={r['ux_quietness']['timeline_agg_ratio']['pct']}%\n"
            f"  Safety      cross={r['cross_proj_errors']} acc={r['unauth_acceptances']} res={r['unauth_paused_resumes']} ovw={r['manual_overwrites']} dup={r['resync_dups']}\n"
            f"  Fails       {r['failure_counts']}"
        )


if __name__ == "__main__":
    main()
