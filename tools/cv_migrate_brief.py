"""交接简报与五槽位压缩 (纯 Python 3.9+ 标准库, 零第三方依赖)。"""
from __future__ import annotations

from collections import Counter
import datetime as dt
import json
import re
import sqlite3
from pathlib import Path

from cv_core import cv_mod as _cv, estimate_text_tokens, live_context


def estimate_tokens(blocks: list) -> int:
    n = 0
    for b in blocks:
        n += len(b.get("content", "") or "") + len(b.get("summary", "") or "")
        if b["type"] == "tool_call":
            n += len(json.dumps(b.get("arguments", ""), ensure_ascii=False))
    return n // 4  # 粗估: 4 字符 ≈ 1 token


_BRIEF_LINE_CAP = 220   # 槽位单行截断 (v0 同款视觉)


def _brief_stop_point(blocks: list) -> str:
    """停点 = 最后一条 assistant 文本 / agent_message (2026-11-02 审查 #5 契约, 两类都认)。"""
    for b in reversed(blocks):
        if not isinstance(b, dict):
            continue
        if b.get("type") == "agent_message" or (b.get("type") == "text" and b.get("role") == "assistant"):
            txt = (b.get("content") or "").strip()
            if txt:
                return txt[:2000] + ("…[截断]" if len(txt) > 2000 else "")
    return "(会话中无 assistant 文本输出)"


def compress_brief(env: dict, budget_tokens: int | None = None,
                   max_chars: int = 48 * 1024) -> tuple:
    """预算受限交接简报装配器 (W3): 显式 token 预算下的效用最大化 —
    槽位优先级 ① 任务目标与最终停靠态 (必保) ② 关键架构裁决 ③ 已证伪死路与踩坑
    ④ 触碰文件与工具拓扑 ⑤ 活上下文尾部。同文件多次读取折叠为 ×N 末次态,
    重复报错去重计数, 长回显只留锚点行。返回 (markdown, stats 元数据)。"""
    from collections import Counter
    from cv_memory import CONSTRAINT_MARKERS, DECISION_MARKERS, PITFALL_MARKERS
    c, s = env.get("capture") or {}, env.get("stats") or {}
    blocks = env.get("conversation") or []
    dist = Counter(b.get("type") for b in blocks if isinstance(b, dict))
    budget = max(300, int(budget_tokens)) if budget_tokens else max_chars // 2
    orig_tokens = estimate_tokens(blocks)
    used = 0
    kept = {"decisions": 0, "pitfalls": 0, "files": 0, "tail": 0}

    # ---- ① 任务目标与最终停靠态 (强制保留 — 简报的存在意义) ----
    first_task = ""
    for b in blocks:
        if isinstance(b, dict) and b.get("type") == "text" and b.get("role") == "user":
            t = (b.get("content") or "").strip()
            if t and not t.startswith(("<environment_context>", "<permissions")):
                first_task = " ".join(t.split())[:300]
                break
    goal_lines = ([f"- 任务: {first_task}"] if first_task else [])
    goal_lines.append(f"- 停点: {_brief_stop_point(blocks)}")

    # ---- ② 关键架构裁决 (assistant 决策/红线句, 行级去重) ----
    decisions, seen_dec = [], set()
    for b in blocks:
        if not isinstance(b, dict) or b.get("type") != "text" or b.get("role") != "assistant":
            continue
        for ln in (b.get("content") or "").splitlines():
            t = ln.strip()
            if not (12 <= len(t) <= 400):
                continue
            low = t.lower()
            if any(m in low[:32] for m in DECISION_MARKERS) \
                    or any(m in low[:48] for m in CONSTRAINT_MARKERS):
                key = t[:80]
                if key not in seen_dec:
                    seen_dec.add(key)
                    decisions.append("- " + t[:_BRIEF_LINE_CAP])

    # ---- ③ 已证伪死路与踩坑 (assistant pitfall 句 + 报错去重 ×N) ----
    pitfalls, seen_pit = [], set()
    for b in blocks:
        if not isinstance(b, dict) or b.get("type") != "text" or b.get("role") != "assistant":
            continue
        for ln in (b.get("content") or "").splitlines():
            t = ln.strip()
            low = t.lower()
            if 12 <= len(t) <= 400 and any(m in low[:48] for m in PITFALL_MARKERS):
                key = t[:80]
                if key not in seen_pit:
                    seen_pit.add(key)
                    pitfalls.append("- " + t[:_BRIEF_LINE_CAP])
    call_names = {}
    for b in blocks:
        if isinstance(b, dict) and b.get("type") == "tool_call" and b.get("call_id"):
            call_names[str(b["call_id"])] = str(b.get("name") or "call")
    err_counts, err_order = {}, []
    for b in blocks:
        if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
            key = " ".join(str(b.get("content") or "").split())[:100]
            if key:
                if key not in err_counts:
                    err_counts[key] = [0, str(b.get("call_id") or "")]
                    err_order.append(key)
                err_counts[key][0] += 1
    err_lines = [f"- [报错×{cnt} · {call_names.get(cid, cid[:20])}] {key[:160]}"
                 for key in err_order[:8]
                 for cnt, cid in (err_counts[key],)]

    # ---- ④ 触碰文件拓扑 + 工具统计 + 最近动作 (v0 契约段名保留) ----
    file_stats, tool_counts, calls = {}, Counter(), []
    path_arg_keys = ("path", "file", "file_path", "notebook_path", "abs_path")
    for b in blocks:
        if not isinstance(b, dict) or b.get("type") != "tool_call":
            continue
        name = str(b.get("name") or "?")
        tool_counts[name] += 1
        calls.append(b)
        args = b.get("arguments") if isinstance(b.get("arguments"), dict) else {}
        for k in path_arg_keys:
            v = args.get(k)
            if isinstance(v, str) and v:
                st = file_stats.setdefault(v, {"n": 0, "last": name})
                st["n"] += 1
                st["last"] = name
                break
    file_lines = [f"- `{p}` ×{st['n']} (末次: {st['last']})"
                  for p, st in sorted(file_stats.items(), key=lambda kv: -kv[1]["n"])]
    recent_lines = [f"- `{b.get('name', '?')}` {json.dumps(b.get('arguments', {}), ensure_ascii=False)[:110]}"
                    for b in reversed(calls[-12:])]

    # ---- ⑤ 活上下文尾部 (v0 行格式) ----
    tail_lines = []
    for b in blocks[-30:]:
        if not isinstance(b, dict):
            continue
        role = b.get("role") or b.get("type")
        text = (b.get("content") or b.get("summary") or "").strip().replace("\n", " ")
        if b.get("type") == "compaction":
            text = "(压缩边界) " + (b.get("summary") or "")[:150]
        if b.get("type") == "tool_call":
            text = (b.get("name") or "") + " " + text[:110]
        elif b.get("type") == "tool_result":
            nm = call_names.get(str(b.get("call_id") or ""), "tool")
            note = "回显略 → 见死路/文件段" if b.get("is_error") else "回显略"
            text = "[" + nm + " " + note + "]"
        if text:
            tail_lines.append(f"- **{role}**: {text[:_BRIEF_LINE_CAP]}")

    # ---- 按预算装配 (优先级 ①→②→③→④→⑤; 段头成本忽略, ≪预算) ----
    out = [f"# 会话交接简报 — {c.get('agent', '?')} · {str(env.get('created_at', ''))[:10]}",
           "",
           f"- 工作目录: `{c.get('cwd', '?')}`",
           f"- 完整性: {c.get('completeness', '?')} · 块 {s.get('blocks_total', 0)} · "
           f"输入 {s.get('tokens_in', 0):,} tok · 压缩边界 {dist.get('compaction', 0)}",
           f"- 来源快照: `{env.get('_sid', _cv().snapshot_id(env))}` (可用 cv import --target codex|claude 精确迁移)"]

    def fit(title: str, lines: list, force: bool = False) -> list:
        nonlocal used
        body = []
        for ln in lines:
            cost = estimate_text_tokens(ln) + 1
            if used + cost > budget and body and not force:
                body.append("…[预算截断]")
                break
            if used + cost > budget and not force:
                continue
            body.append(ln)
            used += cost
        if not body:
            return []
        return ["", f"## {title}", ""] + body

    out += fit("它停在哪儿", goal_lines, force=True)
    if decisions:
        sec = fit("关键架构裁决", decisions)
        kept["decisions"] = sum(1 for ln in sec if ln.startswith("- "))
        out += sec
    pit_all = pitfalls + err_lines
    if pit_all:
        sec = fit("已证伪死路与踩坑", pit_all)
        kept["pitfalls"] = sum(1 for ln in sec if ln.startswith("- "))
        out += sec
    out += fit("最近动作 (工具调用, 末 12 条)", recent_lines or ["(无工具调用)"])
    if file_lines:
        top_tools = ", ".join(f"{k}×{v}" for k, v in tool_counts.most_common(5))
        sec = fit("触碰文件与工具", file_lines + [f"- 工具用量: {top_tools}"])
        kept["files"] = sum(1 for ln in sec if ln.startswith("- `"))
        out += sec
    if tail_lines:
        sec = fit("活上下文尾部 (最后 30 块)", tail_lines)
        kept["tail"] = sum(1 for ln in sec if ln.startswith("- **"))
        out += sec

    out_tokens = estimate_text_tokens("\n".join(out))
    stats = {"budget_tokens": budget, "orig_tokens": orig_tokens, "out_tokens": out_tokens,
             "ratio": round(out_tokens / max(orig_tokens, 1), 4),
             "decisions_kept": kept["decisions"], "decisions_total": len(decisions),
             "pitfalls_kept": kept["pitfalls"], "pitfalls_total": len(pit_all),
             "files_kept": kept["files"], "files_total": len(file_lines),
             "tail_blocks_kept": kept["tail"]}
    out += ["", "## 压缩统计", "",
            f"- 预算 {budget} tok → 输出约 {stats['out_tokens']} tok"
            f" (原始估算 {orig_tokens} tok, 压缩比 {stats['ratio']:.2f})",
            f"- 保留: 裁决 {stats['decisions_kept']}/{stats['decisions_total']}"
            f" · 死路 {stats['pitfalls_kept']}/{stats['pitfalls_total']}"
            f" · 文件 {stats['files_kept']}/{stats['files_total']}"
            f" · 尾部块 {stats['tail_blocks_kept']}",
            "- token 数为估算值 (CJK≈1 字/tok, ASCII≈4 字符/tok)"]
    return "\n".join(out), stats


def blocks_to_brief(env: dict, max_chars: int = 48 * 1024, budget_tokens: int | None = None) -> str:
    """Markdown 交接简报: 精确迁移之外的可携降级档 (Beacon 模式) — 任何 agent 都吃 Markdown。
    v2: 预算受限五槽位效用装配 (compress_brief); budget_tokens=None 时按 max_chars 推导宽预算,
    小会话内容与 v0 一致。密钥类内容不特殊处理 (简报只含会话内已明文的内容)。"""
    brief, _stats = compress_brief(env, budget_tokens=budget_tokens, max_chars=max_chars)
    if len(brief) > max_chars:
        brief = brief[:max_chars] + "\n\n…[简报超限截断; 完整内容请用精确迁移 cv import]"
    return brief


def build_handoff_api(
    vault: Path,
    sid: str | None = None,
    project: str | None = None,
    budget_tokens: int = 4000,
    include_memories: bool = True,
) -> dict:
    """生成带预算的五槽位跨工具交接简报 (MCP vault_handoff 与 HTTP /handoff 共用)。"""
    from cv_rank import match_project_scope, project_match_rank
    import cv_memory as _mem

    c = _cv()
    if isinstance(budget_tokens, bool):
        raise ValueError("budget_tokens 必须为整数")
    try:
        bt = int(budget_tokens)
    except (TypeError, ValueError):
        raise ValueError("budget_tokens 必须为整数")
    if bt < 200 or bt > 32000:
        raise ValueError("budget_tokens 必须在 200..32000 之间")

    proj_q = str(project or "").strip()
    target_sid = str(sid or "").strip()
    env = None
    if target_sid:
        if not re.fullmatch(r"cv_[0-9a-f]{8,64}", target_sid):
            raise ValueError("无效 id: 需要 cv_ 前缀的快照 id")
        p = vault / "snapshots" / f"{target_sid}.json"
        if not p.is_file():
            raise c.SnapshotNotFound(f"快照不存在: {target_sid}")
        try:
            env = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"快照损坏或不可读: {target_sid} ({exc})")
    else:
        has_db_snaps = False
        if (vault / "vault.db").is_file():
            try:
                conn = c.db(vault)
                try:
                    has_db_snaps = conn.execute("SELECT 1 FROM snapshots LIMIT 1").fetchone() is not None
                except sqlite3.OperationalError:
                    has_db_snaps = False
                finally:
                    conn.close()
            except (sqlite3.Error, OSError):
                has_db_snaps = False
        if has_db_snaps:
            try:
                tops = (
                    c._resolve_project_items(vault, proj_q)
                    if proj_q
                    else c.resolve_top_conversations(vault, limit=1)
                )
                if proj_q:
                    tops = [it for it in tops if match_project_scope(it.get("cwd"), proj_q)]
                if tops:
                    cand_sid = tops[0].get("id") or ""
                    cp = vault / "snapshots" / f"{cand_sid}.json"
                    if cand_sid and cp.is_file():
                        target_sid = cand_sid
                        env = json.loads(cp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                env = None
            if env is None:
                hint = f" (项目: {proj_q})" if proj_q else ""
                raise c.SnapshotNotFound(f"未找到可用会话快照{hint}")
        else:
            snap_dir = vault / "snapshots"
            files = sorted(snap_dir.glob("cv_*.json")) if snap_dir.is_dir() else []
            loaded: list[tuple[str, dict]] = []
            parent_sids: set[str] = set()
            for f in files:
                try:
                    cand_env = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(cand_env, dict) or not isinstance(cand_env.get("capture"), dict) \
                        or not isinstance(cand_env.get("conversation"), list):
                    continue
                lin = cand_env.get("lineage")
                if isinstance(lin, dict) and lin.get("parent_snapshot"):
                    parent_sids.add(str(lin["parent_snapshot"]))
                loaded.append((f.stem, cand_env))
            best_key = None
            best_pair = None
            for fsid, cand_env in loaded:
                if fsid in parent_sids:
                    continue
                cap_cand = cand_env["capture"]
                if cap_cand.get("parent_session_ref") \
                        or str(cap_cand.get("originator") or "").startswith("workflow subagent"):
                    continue
                cwd_cand = str(cap_cand.get("cwd") or "")
                prank = project_match_rank(cwd_cand, proj_q) if proj_q else 1
                if proj_q and prank <= 0:
                    continue
                key = (prank, str(cand_env.get("created_at") or ""), fsid)
                if best_key is None or key > best_key:
                    best_key = key
                    best_pair = (fsid, cand_env)
            if best_pair is None:
                hint = f" (项目: {proj_q})" if proj_q else ""
                raise c.SnapshotNotFound(f"未找到可用会话快照{hint}")
            target_sid, env = best_pair

    if not isinstance(env, dict) or not isinstance(env.get("capture"), dict) \
            or not isinstance(env.get("stats"), dict) or not isinstance(env.get("conversation"), list):
        raise ValueError(f"快照结构不完整: {target_sid}")
    env = dict(env)
    env["_sid"] = target_sid

    cap = env["capture"]
    cwd = str(cap.get("cwd") or "")
    proj_label = proj_q or (Path(cwd).name if cwd else "")

    mem_section = ""
    mem_items: list = []
    mem_tokens = 0
    if include_memories and bt >= 500:
        mem_query_proj = proj_q or cwd or proj_label
        if mem_query_proj:
            try:
                raw_mems = _mem.memory_search_api(vault, "", limit=8, project=mem_query_proj)
            except sqlite3.OperationalError:
                raw_mems = []
            if raw_mems:
                mem_budget = min(bt // 4, 800)
                mem_lines = ["", "## 项目当前有效记忆 (Active Project Memories)", ""]
                for m in raw_mems:
                    pin = "**[置顶]** " if m.get("pinned") else ""
                    txt = re.sub(r"\s+", " ", str(m.get("content") or "")).strip()[:220]
                    cand_line = f"- [{m['kind']}] {pin}{txt}"
                    cand_sec = "\n".join(mem_lines + [cand_line])
                    if estimate_text_tokens(cand_sec) <= mem_budget:
                        mem_lines.append(cand_line)
                        mem_items.append(m)
                if mem_items:
                    mem_section = "\n".join(mem_lines)
                    mem_tokens = estimate_text_tokens(mem_section)

    core_budget = max(200, bt - mem_tokens)
    brief, stats = compress_brief(env, budget_tokens=core_budget)
    full_brief = f"{brief}\n{mem_section}" if mem_section else brief
    return {
        "id": target_sid,
        "agent": cap.get("agent") or "?",
        "cwd": cwd,
        "project": proj_label,
        "created_at": env.get("created_at") or "",
        "budget_tokens": bt,
        "tokens_est": estimate_text_tokens(full_brief),
        "memories_count": len(mem_items),
        "stats": stats,
        "brief": full_brief,
    }
