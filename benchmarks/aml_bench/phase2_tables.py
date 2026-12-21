#!/usr/bin/env python3
"""把第二阶段实验的输出汇总成 Markdown 表 (phase2-ablation.md 与验收报告的数据来源)。

    python benchmarks/aml_bench/phase2_tables.py results/<时间戳>-phase2 > tables.md
    python benchmarks/aml_bench/phase2_tables.py results/<时间戳>-phase2 --experiment v1-dev-ladder

每个实验目录下有 run_bench 写出的 summary.json (聚合指标) 与 units.csv (逐单元)。本脚本只读这些文件, 不重跑任何东西。
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys
from collections import defaultdict

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

COLS = [("recall@5", "R@5"), ("recall@10", "R@10"), ("recall@20", "R@20"), ("recall@100", "R@100"),
        ("mrr@10", "MRR@10"), ("ndcg@10", "nDCG@10"), ("precision@5", "P@5"), ("fact_recall@100", "FactRec@100"),
        ("all_groups_delivered@100", "完整证据率")]


def pct(v):
    return "—" if v is None else f"{v * 100:.1f}"


def num(v, nd=1):
    if v is None or isinstance(v, (str, bytes)) and not str(v).replace(".", "", 1).isdigit():
        return "—"
    try:
        return f"{float(v):.{nd}f}"
    except (TypeError, ValueError):
        return "—"


def table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def load(exp_dir: Path) -> dict:
    # 两种布局: run_bench 直接输出 (summary.json 就在本目录) 与 run_phase2 (多一层时间戳目录)
    sub = exp_dir if (exp_dir / "summary.json").is_file() else \
        next(p for p in exp_dir.iterdir() if p.is_dir() and (p / "summary.json").is_file())
    summary = json.loads((sub / "summary.json").read_text(encoding="utf-8"))
    units = defaultdict(list)
    with open(sub / "units.csv", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            for k in ("recall@1", "recall@5", "recall@10", "recall@20", "recall@100", "fact_recall@100",
                      "message_recall@100", "mrr@10", "ndcg@10", "returned_tokens", "search_latency_ms", "n_items",
                      "n_groups", "gold_items"):
                if row.get(k) not in (None, ""):
                    row[k] = float(row[k])
            units[row["variant"]].append(row)
    return {"summary": summary, "units": units, "dir": sub}


def main_table(res: dict, variants=None) -> str:
    perf, summary = res["summary"]["performance"], res["summary"]["summary"]
    names = variants or list(summary)
    rows = []
    for v in names:
        if v not in summary:
            continue
        a = summary[v]["all"]
        p = perf.get(v) or {}
        s = p.get("search") or {}
        rows.append([v, *(_fmt(a, k) for k, _c in COLS), num(a.get("returned_tokens")), num(s.get("p50")), num(s.get("p95")),
                     pct(a.get("no_gold_false_positive_rate")) if a.get("no_gold_units") else "—"])
    return table(["方案", *[c for _k, c in COLS], "平均 token", "Search p50 ms", "Search p95 ms", "无金标误返回率"], rows)


def _fmt(a: dict, key: str) -> str:
    v = a.get(key)
    return "—" if v is None else f"{v * 100:.1f}"


def by_key(res: dict, key: str, variants=None, metrics=("recall@10", "recall@100", "fact_recall@100")) -> str:
    summary = res["summary"]["summary"]
    names = variants or [v for v in summary if v in summary]
    keys = []
    for v in names:
        for k in summary[v].get(f"by_{key}", {}):
            if k not in keys:
                keys.append(k)
    rows = []
    for k in keys:
        row = [k]
        for v in names:
            g = summary[v].get(f"by_{key}", {}).get(k)
            if not g or not g.get("gold_units"):
                row.append("—")
            else:
                row.append(" / ".join(_fmt(g, m) for m in metrics) + f" ({g['gold_units']})")
        rows.append(row)
    return table([key, *names], rows)


def no_answer_table(res: dict, variants=None) -> str:
    units, summary = res["units"], res["summary"]["summary"]
    names = variants or list(summary)
    types = []
    for v in names:
        for r in units.get(v, []):
            if r.get("no_gold") == "True" and r.get("no_answer_type") and r["no_answer_type"] not in types:
                types.append(r["no_answer_type"])
    rows = []
    for t in types or ["(未标注)"]:
        for v in names:
            rs = [r for r in units.get(v, []) if r.get("no_gold") == "True"
                  and (r.get("no_answer_type") or "(未标注)") == (t if types else "(未标注)")]
            if not rs:
                continue
            empty = sum(1 for r in rs if not r.get("n_items")) / len(rs)
            rows.append([t, v, len(rs), pct(empty), num(sum(r.get("returned_tokens") or 0 for r in rs) / len(rs))])
    return table(["无答案类型", "方案", "单元", "空返回率", "返回 token/次"], rows)


def failures(res: dict, variant: str, limit: int = 40) -> list:
    rows = [r for r in res["units"].get(variant, []) if r.get("no_gold") != "True" and (r.get("recall@100") or 0) < 1.0]
    rows.sort(key=lambda r: (r.get("family") or r.get("scenario") or "", r.get("task_id")))
    return rows[:limit]


def failure_table(res: dict, variant: str, limit: int = 40) -> str:
    rows = failures(res, variant, limit)
    out = []
    for r in rows:
        out.append([r.get("task_id"), r.get("family") or "", r.get("language"), r.get("condition"),
                    pct(r.get("recall@10") / 100 if r.get("recall@10") is not None else None) if False else num(r.get("recall@100"), 2),
                    num(r.get("fact_recall@100"), 2), num(r.get("message_recall@100"), 2), int(r.get("n_items") or 0)])
    return table(["任务", "困难族", "语言", "条件", "R@100", "FactRec@100", "MsgRec@100", "返回条数"], out)


CASE_HEAD = ["任务", "困难族 / 场景", "语言", "类型", "难度", "条件", "噪声",
             "R@10 基线", "R@10 终版", "R@100 基线", "R@100 终版", "FactRec 基线", "FactRec 终版", "token 基线", "token 终版"]


def _case_row(br: dict, fr: dict) -> list:
    return [fr.get("task_id"), fr.get("family") or fr.get("scenario") or "", fr.get("language"), fr.get("task_type"),
            fr.get("difficulty"), fr.get("condition"), fr.get("noise_level"),
            num(br.get("recall@10"), 2), num(fr.get("recall@10"), 2), num(br.get("recall@100"), 2),
            num(fr.get("recall@100"), 2), num(br.get("fact_recall@100"), 2), num(fr.get("fact_recall@100"), 2),
            int(br.get("returned_tokens") or 0), int(fr.get("returned_tokens") or 0)]


def case_lists(res: dict, base: str, final: str) -> dict:
    """逐单元比较两个方案 (只看有金标的单元): 改善 = 终版 R@10 更高; 退化 = 终版 R@100 更低;
    仍失败 = 终版 R@100 < 1 或 FactRec@100 < 1。"""
    base_rows = {r["unit_id"]: r for r in res["units"].get(base, []) if r.get("no_gold") != "True"}
    out = {"improved": [], "regressed": [], "failing": []}
    for fr in res["units"].get(final, []):
        br = base_rows.get(fr["unit_id"])
        if br is None:
            continue
        row = _case_row(br, fr)
        if (fr.get("recall@10") or 0) > (br.get("recall@10") or 0):
            out["improved"].append(row)
        if (fr.get("recall@100") or 0) < (br.get("recall@100") or 0):
            out["regressed"].append(row)
        if (fr.get("recall@100") or 0) < 1.0 or (fr.get("fact_recall@100") or 0) < 1.0:
            out["failing"].append(row)
    for k in out:
        out[k].sort(key=lambda r: (str(r[1]), str(r[0]), str(r[5]), int(float(r[6] or 0))))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="汇总第二阶段实验输出为 Markdown 表")
    ap.add_argument("root")
    ap.add_argument("--experiment", default=None)
    ap.add_argument("--cases", nargs=2, metavar=("BASE", "FINAL"),
                    help="逐单元列出改善 / 退化 / 仍失败的单元 (配合 --experiment)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    root = Path(args.root)
    index = json.loads((root / "index.json").read_text(encoding="utf-8"))
    parts = []
    for run in index["runs"]:
        name = run["name"]
        if args.experiment and name != args.experiment:
            continue
        res = load(root / name)
        if args.cases:
            lists = case_lists(res, *args.cases)
            parts.append(f"\n## {name}: {args.cases[0]} → {args.cases[1]}\n")
            for title, key in (("改善", "improved"), ("退化", "regressed"), ("仍失败", "failing")):
                parts.append(f"\n### {title} ({len(lists[key])} 个单元)\n")
                parts.append(table(CASE_HEAD, lists[key]))
            continue
        parts.append(f"\n## {name}\n\n{run['units']} 单元; {run['seconds']} s; commit {run['git_commit']}"
                     f"{' (dirty)' if run['git_dirty'] else ''}\n")
        parts.append(main_table(res))
        if "v2" in name:
            parts.append("\n按困难族 (R@10 / R@100 / FactRec@100, 括号内为有金标单元数):\n")
            parts.append(by_key(res, "family"))
            parts.append("\n无答案单元:\n")
            parts.append(no_answer_table(res))
        if "noise" in name:
            parts.append("\n按噪声档 (R@10 / R@100 / FactRec@100):\n")
            parts.append(by_key(res, "noise_level"))
        if "scale" in name:
            parts.append("\n按困难族 (R@10 / R@100 / FactRec@100):\n")
            parts.append(by_key(res, "family"))
        # 终版配置 = cv-ev-budget@2048 (V1 dev 上与不设总预算逐项相同, 阶梯实验里用 cv-ev-budget 那一行)
        final = next((v for v in ("cv-ev-budget@2048", "cv-ev-budget") if v in res["units"]), None)
        if final and ("ladder" in name or "scale" in name):
            parts.append(f"\n终版 {final} 未完全送达的单元:\n")
            parts.append(failure_table(res, final))
        base = "cv-aml" if "cv-aml" in res["units"] else None
        cand = final or next((v for v in ("cv-ev-budget", "cv-ev-msg") if v in res["units"]), None)
        if base and cand:
            lists = case_lists(res, base, cand)
            n_gold = sum(1 for r in res["units"][base] if r.get("no_gold") != "True")
            parts.append(f"\n逐单元 {base} → {cand}: 改善 {len(lists['improved'])} / 退化 {len(lists['regressed'])} / "
                         f"仍失败 {len(lists['failing'])}（有金标单元 {n_gold}）\n")
    text = "\n".join(parts) + "\n"
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print(f"written to {args.out}")
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
