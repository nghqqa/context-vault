"""Build & freeze Gen-2 synthetic corpus (36 projects, >=1000 messages, 10 domains).

Locks blind_val_sha256 in meta so blind_val is verified immutable on every eval run.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from gen2_projects_blind import get_blind_val_projects  # noqa: E402
from gen2_projects_dev import get_dev_projects  # noqa: E402

OUT_PATH = HERE / "data" / "gen2_corpus.json"


def build_gen2_corpus() -> dict[str, Any]:
    all_raw = get_dev_projects() + get_blind_val_projects()
    projects: list[dict[str, Any]] = []
    seed_tasks: list[dict[str, Any]] = []
    messages: list[dict[str, Any]] = []

    for p in all_raw:
        pid = p["project_id"]
        cwds = p["cwds"]
        cwd_map = {cwds[i]: p["workstreams"][min(i, len(p["workstreams"]) - 1)]["workstream_id"] for i in range(len(cwds))}
        projects.append({
            "project_id": pid,
            "display_name": p["display_name"],
            "domain": p["domain"],
            "split": p["split"],
            "status": p["status"],
            "workstreams": p["workstreams"],
            "cwd_map": cwd_map,
        })
        seed_tasks.extend(p["seed_tasks"])

        # Build realistic snapshot lineage: normal messages land in sess snap; dup_parent lands in child snap copying an earlier message
        last_snap_by_sess: dict[str, str] = {}
        block_idx_by_snap: dict[str, int] = {}
        first_msg_by_sess: dict[str, tuple[str, str]] = {}  # (orig_ts, orig_content)
        for idx, m in enumerate(p["messages"]):
            sess = f"{pid}_{m['session_ref']}"
            cwd = cwds[min(m["cwd_i"], len(cwds) - 1)]
            if m["dup_parent"]:
                # Child snapshot copying block 0's exact (ts, content) from parent snapshot
                parent = last_snap_by_sess.get(sess, "")
                snap_id = f"cv_g2_{pid}_{m['session_ref']}_child_{idx}"
                orig_ts, orig_content = first_msg_by_sess.get(sess, (m["ts"], m["content"]))
                bidx = 0
                ts_use = orig_ts
                content_use = orig_content
            else:
                parent = ""
                snap_id = f"cv_g2_{pid}_{m['session_ref']}"
                bidx = block_idx_by_snap.get(snap_id, 0)
                block_idx_by_snap[snap_id] = bidx + 1
                last_snap_by_sess[sess] = snap_id
                ts_use = m["ts"]
                content_use = m["content"]
                if sess not in first_msg_by_sess and m["role"] == "user" and not m["gt"]["is_quoted_or_pasted"]:
                    first_msg_by_sess[sess] = (ts_use, content_use)

            messages.append({
                "snapshot_id": snap_id,
                "block_idx": bidx,
                "session_ref": sess,
                "project_id": pid,
                "domain": p["domain"],
                "split": p["split"],
                "cwd": cwd,
                "agent": m["agent"],
                "role": m["role"],
                "content": content_use,
                "ts": ts_use,
                "block_type": m["block_type"],
                "is_error": m["is_error"],
                "meta": m["meta"],
                "parent_snapshot": parent,
                "explicit_workstream": m["explicit_workstream"],
                "scenario": m["scenario"] or p["domain"],
                "gt": m["gt"],
            })

    dev_msgs = [m for m in messages if m["split"] == "dev"]
    blind_msgs = [m for m in messages if m["split"] == "blind_val"]
    blind_sha = hashlib.sha256(
        json.dumps(blind_msgs, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()

    domains = sorted({p["domain"] for p in projects})
    dev_domains = sorted({p["domain"] for p in projects if p["split"] == "dev"})
    blind_domains = sorted({p["domain"] for p in projects if p["split"] == "blind_val"})
    agents = sorted({m["agent"] for m in messages})

    corpus = {
        "meta": {
            "version": "2.0.0",
            "description": "100% synthetic Gen-2 multi-AI, bilingual CN/EN, 10-domain evaluation corpus for Context Vault v0.20.0 RC1",
            "total_projects": len(projects),
            "dev_projects": sum(1 for p in projects if p["split"] == "dev"),
            "blind_val_projects": sum(1 for p in projects if p["split"] == "blind_val"),
            "total_messages": len(messages),
            "dev_messages": len(dev_msgs),
            "blind_val_messages": len(blind_msgs),
            "blind_val_ratio": round(len(blind_msgs) / len(messages), 4),
            "domains": domains,
            "dev_domains": dev_domains,
            "blind_val_domains": blind_domains,
            "agents": agents,
            "blind_val_sha256": blind_sha,
            "split_policy": "Whole-project split (24 dev + 12 unseen frozen blind_val across all 10 domains)",
        },
        "projects": projects,
        "seed_tasks": seed_tasks,
        "messages": messages,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(corpus, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return corpus


if __name__ == "__main__":
    c = build_gen2_corpus()
    print(json.dumps(c["meta"], ensure_ascii=False, indent=2))
