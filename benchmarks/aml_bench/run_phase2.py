#!/usr/bin/env python3
"""第二阶段实验编排 — 一条命令跑完消融阶梯、预算档位、记忆开关、全文索引、噪声曲线、V2 高难任务与规模套件。

    python benchmarks/aml_bench/run_phase2.py                       # 全部 dev 实验 (不含 holdout)
    python benchmarks/aml_bench/run_phase2.py --only v1-dev-ladder v2-dev-ladder
    python benchmarks/aml_bench/run_phase2.py --holdout-final        # 配置冻结后: V1 / V2 holdout 各跑一次

每个实验是一次 run_bench.run(): 固定语料 (种子决定)、固定查询、固定 top_k, 只改变被比较的那一个变量。
结果写在 results/<时间戳>-phase2/<实验名>/ (summary.json / report.md / metrics.csv / units.csv; 完整 results.json
体积大, 只留本地)。dev 实验不写 holdout 账本; --holdout-final 才会各登记一次。

实验与它回答的问题:
  v1-dev-ladder     B0 原始路径 → B1 消息级 → B2 固定相邻扩展 → B3 相邻合并去重 → B4 预算组装 → B5 治理; 记忆开关
  v1-dev-budget     同一方案在 512 / 1024 / 2048 / 4096 / 8192 token 总预算下的质量与体量; 参照方案套同一预算
  v1-dev-fulltext   全文索引档 (tool 回显与长消息全文进索引) 的增益与代价
  v1-dev-noise      四档噪声曲线 (Relevant vs Noisy)
  v2-dev-ladder     高难任务套件上的同一阶梯 (按困难族分项)
  v2-dev-budget     高难任务套件上的预算档位
  scale-10/50/100/500  规模压力套件: 历史会话从 10 条到 500 条时的召回与延迟
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import io
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import run_bench  # noqa: E402

RESULTS = HERE / "results"
BUDGETS = (512, 1024, 2048, 4096, 8192)
LADDER = ["cv-aml", "cv-ev-msg", "cv-ev-nb", "cv-ev-merge", "cv-ev-budget", "cv-ev-gov-only", "cv-ev-gov",
          "cv-ev-msg-mem", "cv-ev-budget-mem"]
EXPERIMENTS = {
    "v1-dev-ladder": ["--suite", "v1", "--split", "dev", "--noise", "default",
                      "--variants", *LADDER, "cv-ev-abstain-observe", "cv-block-bm25", "keyword", "bm25"],
    "v1-dev-budget": ["--suite", "v1", "--split", "dev", "--noise", "default",
                      "--variants", *["cv-ev-budget@" + str(b) for b in BUDGETS], "cv-ev-budget-mem@1024",
                      "cv-ev-budget-mem@2048", "cv-ev-budget-mem@4096", "cv-ev-gov-only@2048", "cv-ev-full@2048",
                      "cv-ev-budget-l@2048", "cv-ev-budget-l@4096", "keyword@2048", "bm25@2048"],
    "v1-dev-fulltext": ["--suite", "v1", "--split", "dev", "--noise", "default",
                        "--variants", "cv-ev-budget", "cv-ev-full", "cv-ev-full@2048"],
    "v1-dev-noise": ["--suite", "v1", "--split", "dev", "--noise", "all",
                     "--variants", "cv-aml", "cv-ev-budget", "cv-ev-budget@2048", "keyword", "bm25"],
    "v2-dev-ladder": ["--suite", "v2", "--split", "dev", "--noise", "default",
                      "--variants", "cv-aml", "cv-ev-msg", "cv-ev-nb", "cv-ev-merge", "cv-ev-budget", "cv-ev-full",
                      "cv-ev-gov-only", "cv-ev-abstain-observe", "cv-block-bm25", "keyword", "bm25"],
    "v2-dev-budget": ["--suite", "v2", "--split", "dev", "--noise", "default",
                      "--variants", *["cv-ev-budget@" + str(b) for b in BUDGETS], "cv-ev-budget-mem@2048",
                      "cv-ev-gov-only@2048", "cv-ev-full@2048", "cv-ev-budget-l@2048", "cv-ev-budget-l@4096", "keyword@2048", "bm25@2048"],
}
for _n in (10, 50, 100, 500):
    # 规模套件没有 dev / holdout 之分, 也不登记 holdout 账本; --split dev 只是为了不触发账本逻辑
    EXPERIMENTS[f"scale-{_n}"] = ["--suite", "scale", "--split", "dev", "--scale-size", str(_n),
                                  "--variants", "cv-aml", "cv-ev-msg", "cv-ev-budget", "cv-ev-budget@2048", "keyword", "bm25"]
# 规模套件上的组件拆解: 记忆投票 / 治理重排 各自在候选变多之后是帮忙还是添乱
for _n in (100, 500):
    EXPERIMENTS[f"scale-{_n}-ab"] = ["--suite", "scale", "--split", "dev", "--scale-size", str(_n),
                                     "--variants", "cv-ev-budget@2048", "cv-ev-budget-mem@2048",
                                     "cv-ev-gov-only@2048"]
# 可选组合 (记忆投票 + 治理) 在修复执行顺序 (治理先于记忆融合, 见 cv_evidence.search_evidence) 之后的数字
EXPERIMENTS["optin-combo"] = ["--suite", "v1", "--split", "dev", "--noise", "default",
                              "--variants", "cv-ev-budget@2048", "cv-ev-mem-gov@2048"]
EXPERIMENTS["optin-combo-v2"] = ["--suite", "v2", "--split", "dev", "--noise", "default",
                                 "--variants", "cv-ev-budget@2048", "cv-ev-mem-gov@2048"]
for _n in (100, 500):
    EXPERIMENTS[f"scale-{_n}-ab2"] = ["--suite", "scale", "--split", "dev", "--scale-size", str(_n),
                                      "--variants", "cv-ev-budget@2048", "cv-ev-mem-gov@2048"]
# 配置冻结后的最终确认: 各跑一次, 登记 holdout 账本
FINAL = ["cv-aml", "cv-ev-budget", "cv-ev-budget@2048", "cv-block-bm25", "keyword", "bm25"]
HOLDOUT_FINAL = {
    "v1-holdout-final": ["--suite", "v1", "--split", "holdout", "--noise", "default", "--variants", *FINAL],
    "v2-holdout-final": ["--suite", "v2", "--split", "holdout", "--noise", "default", "--variants", *FINAL],
}


def _summary_of(out: Path):
    """实验目录下已有的 summary.json (没有则 None)。"""
    if not out.is_dir():
        return None
    for p in out.iterdir():
        if p.is_dir() and (p / "summary.json").is_file():
            return p / "summary.json"
    return None


def run_experiment(name: str, argv: list, out_root: Path) -> dict:
    out = out_root / name
    summary_path = _summary_of(out)
    if summary_path is None:
        t0 = time.perf_counter()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            extra = ["--ledger-dir", str(RESULTS)]   # 正式评估的 holdout 账本登记在 results/ 下的规范位置
            code = run_bench.main([*argv, "--results-dir", str(out), *extra, "--primary",
                                   "cv-ev-budget" if "cv-ev-budget" in argv else argv[argv.index("--variants") + 1]])
        if code != 0:
            raise RuntimeError(f"{name}: run_bench 退出码 {code}\n{buf.getvalue()[-2000:]}")
        with open(out / "run.log", "w", encoding="utf-8", newline="\n") as fh:   # Python 3.9: write_text 没有 newline 参数
            fh.write(buf.getvalue())
        summary_path = _summary_of(out)
        seconds = round(time.perf_counter() - t0, 1)
    else:
        seconds = None   # 续跑: 结果已在, 不重跑
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    return {"name": name, "argv": argv, "seconds": seconds,
            "dir": str(summary_path.parent.relative_to(out_root.parent)), "units": summary["meta"]["units_evaluated"],
            "variants": list(summary["summary"]), "git_commit": summary["meta"]["git_commit"][:7],
            "git_dirty": summary["meta"]["git_dirty"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="第二阶段实验编排")
    ap.add_argument("--only", nargs="+", default=None, choices=list(EXPERIMENTS) + list(HOLDOUT_FINAL))
    ap.add_argument("--seed", type=int, default=20261220)
    ap.add_argument("--holdout-final", action="store_true",
                    help="配置冻结之后才用: V1 / V2 的 holdout 各评估一次并登记账本")
    ap.add_argument("--tag", default="phase2")
    ap.add_argument("--resume", default=None,
                    help="续跑: 指向已有的 results/<时间戳>-phase2 目录, 已有 summary.json 的实验跳过")
    args = ap.parse_args(argv)
    names = args.only or list(HOLDOUT_FINAL if args.holdout_final else EXPERIMENTS)
    table = HOLDOUT_FINAL if args.holdout_final else EXPERIMENTS
    for n in names:
        if n not in table:
            raise SystemExit(f"实验 {n} 不在 {'--holdout-final' if args.holdout_final else 'dev'} 集合里")
    if args.resume:
        out_root = Path(args.resume)
        if not out_root.is_dir():
            raise SystemExit(f"--resume 目录不存在: {out_root}")
    else:
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        out_root = RESULTS / f"{stamp}-{args.tag}"
        out_root.mkdir(parents=True, exist_ok=True)
    runs = []
    for name in names:
        info = run_experiment(name, [*table[name], "--seed", str(args.seed)], out_root)
        runs.append(info)
        took = "已有结果, 跳过" if info["seconds"] is None else f"{info['seconds']} s"
        print(f"=== {name}: {info['units']} 单元, {len(info['variants'])} 个方案, {took}  →  {info['dir']}", flush=True)
    prior_path = out_root / "index.json"
    if args.resume and prior_path.is_file():
        # 续跑: index.json 里既有实验的记录保留, 同名实验以这次为准
        prior = json.loads(prior_path.read_text(encoding="utf-8")).get("runs", [])
        fresh = {r["name"] for r in runs}
        runs = [*[r for r in prior if r["name"] not in fresh], *runs]
    with open(prior_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps({"generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "seed": args.seed, "runs": runs}, ensure_ascii=False, indent=1) + "\n")
    print(f"\n全部完成: {out_root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
