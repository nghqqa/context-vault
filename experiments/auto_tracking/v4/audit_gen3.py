"""Reproducible Gen-3 Dataset Independence & Quality Audit (Read-only, does not modify Gen-3)."""
from __future__ import annotations

import collections
import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
GEN3_PATH = HERE.parent / "v3" / "data" / "gen3_corpus.json"
OUT_PATH = HERE / "gen3_quality_audit.json"


def _char_bigrams(s: str) -> set[str]:
    clean = re.sub(r"\s+", "", s.casefold())
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i:i + 2] for i in range(len(clean) - 1)}


def main() -> None:
    c = json.loads(GEN3_PATH.read_text(encoding="utf-8"))
    dev = [m for m in c["messages"] if m["split"] == "dev"]
    blind = [m for m in c["messages"] if m["split"] == "blind_val"]
    tasks = {t["task_id"]: t["title"] for t in c["seed_tasks"]}

    dev_texts = {m["content"] for m in dev}
    exact_overlap = [m for m in blind if m["content"] in dev_texts]

    link_dev = [m for m in dev if m["gt"]["expected_link_task_id"]]
    link_blind = [m for m in blind if m["gt"]["expected_link_task_id"]]
    full_title_dev = sum(
        1 for m in link_dev if tasks[m["gt"]["expected_link_task_id"]].lower() in m["content"].lower()
    )
    full_title_blind = sum(
        1 for m in link_blind if tasks[m["gt"]["expected_link_task_id"]].lower() in m["content"].lower()
    )

    dev_link_tpl = {
        m["content"].replace(tasks[m["gt"]["expected_link_task_id"]], "<T>")
        for m in link_dev
    }
    blind_link_tpl_hit = sum(
        1 for m in link_blind if m["content"].replace(tasks[m["gt"]["expected_link_task_id"]], "<T>") in dev_link_tpl
    )

    # Near-duplicate check (Jaccard >= 0.8 on char bigrams, non-empty)
    dev_bgs = [_char_bigrams(m["content"]) for m in dev]
    near_dup_blind = 0
    for m in blind:
        bg = _char_bigrams(m["content"])
        if not bg:
            continue
        for dbg in dev_bgs:
            if not dbg:
                continue
            inter = len(bg & dbg)
            if inter and (inter / (len(bg) + len(dbg) - inter)) >= 0.8:
                near_dup_blind += 1
                break

    blind_sha = hashlib.sha256(
        json.dumps(blind, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()

    cnt_blind = collections.Counter(m["content"] for m in blind)
    report = {
        "source": str(GEN3_PATH),
        "blind_val_sha256": blind_sha,
        "projects_total": len(c["projects"]),
        "projects_dev": sum(1 for p in c["projects"] if p["split"] == "dev"),
        "projects_blind": sum(1 for p in c["projects"] if p["split"] == "blind_val"),
        "messages_dev": len(dev),
        "messages_blind": len(blind),
        "blind_exact_dup_with_dev": {
            "num": len(exact_overlap),
            "den": len(blind),
            "pct": round(len(exact_overlap) / len(blind) * 100.0, 2),
        },
        "blind_near_dup_jaccard_080_with_dev": {
            "num": near_dup_blind,
            "den": len(blind),
            "pct": round(near_dup_blind / len(blind) * 100.0, 2),
        },
        "dev_link_full_title": {
            "num": full_title_dev,
            "den": len(link_dev),
            "pct": round(full_title_dev / len(link_dev) * 100.0, 2),
        },
        "blind_link_full_title": {
            "num": full_title_blind,
            "den": len(link_blind),
            "pct": round(full_title_blind / len(link_blind) * 100.0, 2),
        },
        "blind_link_exact_template_in_dev": {
            "num": blind_link_tpl_hit,
            "den": len(link_blind),
            "pct": round(blind_link_tpl_hit / len(link_blind) * 100.0, 2),
        },
        "unique_exact_overlap_count": len({m["content"] for m in exact_overlap}),
        "top_repeated_in_blind": [
            {"text": k.replace("\n", " ")[:70], "count": v}
            for k, v in cnt_blind.most_common(10)
            if v > 1
        ],
        "conclusion": (
            "Gen-3 适合作为多领域结构化回归测试，但因开发/盲测共享固定句式骨架且 "
            "100% 关联样本完整包含目标任务标题、15% 盲测消息与开发集完全一致，"
            "不能独立证明开放自然语言表达下的泛化准确率。"
        ),
    }
    OUT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
