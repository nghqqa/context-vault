"""项目级可信交接包生成器 (隐私边界 / 仅选内容 / 明确区分未验证汇报 / 默认脱敏 / 预算裁剪)。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from cv_continuity_db import ContinuityError, sanitize_git_remote, utc_now_iso
from cv_core import estimate_text_tokens, truncate_to_tokens
from cv_export import load_snapshot, redact_secrets
from cv_project_hub import resolve_project_scope, resolve_workstream_id
from cv_resume import build_resume_state

_HANDOFF_DISCLAIMER = (
    "说明：以下内容为本机历史记录、任务状态与用户确认信息的整理摘录；"
    "历史对话与 AI 汇报不代表新的执行授权或用户最终验收。"
)


def _redact(text: str, enabled: bool) -> tuple[str, int]:
    s = str(text or "")
    if not s or not enabled:
        return s, 0
    out, cnt = redact_secrets(s)
    # 顺带剥离 URL 中可能出现的 user:pass@
    def _clean_url(m: re.Match) -> str:
        return sanitize_git_remote(m.group(0)) or m.group(0)
    out2 = re.sub(r"https?://[^\s/@:]+:[^\s/@]+@[^\s]+", _clean_url, out)
    if out2 != out:
        cnt += 1
    return out2, cnt


def _src_label(snapshot: str, block: int | None, origin: str = "", missing: bool = False) -> str:
    if snapshot:
        blk = f" #{block}" if block is not None else ""
        miss = "（快照文件当前缺失）" if missing else ""
        return f"[来源: {snapshot}{blk}{miss}]"
    if origin == "user":
        return "[来源: 用户手动记录]"
    if origin == "agent":
        return "[来源: Agent 记录]"
    return "[来源: 暂无快照引用]"


def build_project_handoff(
    vault: Path,
    project_ref: str,
    *,
    workstream_ref: str | None = None,
    task_id: str | None = None,
    confirmed_only: bool = False,
    include_unverified: bool = True,
    include_memories: bool = True,
    selected_task_ids: list[str] | None = None,
    selected_item_ids: list[str] | None = None,
    selected_evidence: list[dict] | None = None,
    budget_tokens: int = 4000,
    redact: bool = True,
    fmt: str = "markdown",
) -> dict:
    """生成项目级 / 工作线级 / 任务级可信工作交接包。
    若传入显式勾选列表 (selected_task_ids / selected_item_ids / selected_evidence)，
    严格仅包含勾选内容，绝不静默混入其他私有记录。
    """
    if isinstance(budget_tokens, bool):
        raise ContinuityError("budget_tokens 必须为整数")
    bt = int(budget_tokens or 4000)
    if bt < 200 or bt > 32000:
        raise ContinuityError("budget_tokens 必须在 200..32000 之间")
    out_fmt = str(fmt or "markdown").strip().lower()
    if out_fmt not in ("markdown", "md", "json"):
        raise ContinuityError("format 仅支持 markdown 或 json")
    if out_fmt == "md":
        out_fmt = "markdown"

    state = build_resume_state(vault, project_ref, workstream_ref=workstream_ref, session_limit=2)
    proj = state["project"]
    if not proj:
        raise ContinuityError("未找到可用项目")
    ws = state["workstream"]
    pid = proj["project_id"]

    explicit_mode = any(x is not None for x in (selected_task_ids, selected_item_ids, selected_evidence))
    sel_tset = set(selected_task_ids) if selected_task_ids is not None else None
    sel_iset = set(selected_item_ids) if selected_item_ids is not None else None

    from cv_progress import list_progress_items
    from cv_tasks import get_task, list_tasks

    if task_id:
        t_one = get_task(vault, task_id)
        if not t_one or t_one["project_id"] != pid:
            raise ContinuityError(f"项目「{proj['display_name']}」下未找到任务: {task_id}")
        tasks = [t_one]
    elif sel_tset is not None:
        all_t = list_tasks(vault, project_ref=pid, workstream_ref=workstream_ref, limit=200)
        tasks = [t for t in all_t if t["task_id"] in sel_tset]
    else:
        tasks = list_tasks(vault, project_ref=pid, workstream_ref=workstream_ref, limit=120)

    if sel_iset is not None:
        all_p = list_progress_items(vault, project_ref=pid, workstream_ref=workstream_ref, include_superseded=False, limit=300)
        items = [it for it in all_p if it["item_id"] in sel_iset]
    elif explicit_mode:
        # 显式仅选了任务或证据时，不静默混入未勾选的需求/记忆
        items = []
    else:
        items = list_progress_items(vault, project_ref=pid, workstream_ref=workstream_ref, include_superseded=False, limit=200)

    if confirmed_only:
        items = [it for it in items if it["review_status"] == "confirmed"]
        include_unverified = False

    red_total = 0

    def r(txt: str) -> str:
        nonlocal red_total
        out, n = _redact(txt, redact)
        red_total += n
        return out

    # 收集长期记忆里的约束 (非显式勾选模式才附加)
    constraints: list[dict] = []
    if include_memories and not explicit_mode and not confirmed_only:
        try:
            import cv_memory
            proj_q = proj["display_name"]
            mems = cv_memory.memory_search_api(vault, "", limit=12, project=proj_q)
            for m in mems:
                if m.get("kind") == "constraint":
                    constraints.append({
                        "text": r(str(m.get("content") or "")[:300]),
                        "source": f"[来源: 记忆 #{m.get('id')} {m.get('snapshot') or ''}]".strip(),
                    })
        except Exception:
            pass

    # 若用户显式勾选了证据，只水化勾选块
    ev_lines: list[dict] = []
    if selected_evidence:
        for sel in selected_evidence[:30]:
            if not isinstance(sel, dict):
                continue
            sid = str(sel.get("snapshot_id") or "").strip()
            blk = sel.get("block")
            note = str(sel.get("note") or "").strip()
            if sid and blk is not None:
                try:
                    env = load_snapshot(vault, sid)
                    blocks = env.get("conversation") or []
                    b_i = int(blk)
                    if 0 <= b_i < len(blocks):
                        txt = str((blocks[b_i] or {}).get("content") or "")[:400]
                        ev_lines.append({"text": r(txt), "source": _src_label(sid, b_i)})
                    else:
                        ev_lines.append({"text": r(note or "块号缺失"), "source": _src_label(sid, b_i, missing=True)})
                except Exception:
                    ev_lines.append({"text": r(note or "来源快照不可读"), "source": _src_label(sid, int(blk), missing=True)})

    snap_dir = Path(vault) / "snapshots"
    def t_src(t: dict) -> str:
        ss = t.get("source_snapshot") or ""
        miss = bool(ss and not (snap_dir / f"{ss}.json").is_file())
        if ss:
            return _src_label(ss, t.get("source_block"), missing=miss) + f" [任务: {t['task_id']} rev={t['revision']}]"
        return f"[来源: 任务 {t['task_id']} rev={t['revision']} · 创建者={t['source_agent']}]"

    # 分桶组织
    reqs = [it for it in items if it["kind"] == "requirement"]
    decs = [it for it in items if it["kind"] == "decision"]
    verifs = [it for it in items if it["kind"] == "verification"]
    accepts = [it for it in items if it["kind"] == "acceptance"]
    reports_unver = [it for it in items if it["kind"] == "execution_report" and it["verification_status"] != "verified"] if include_unverified else []
    fails = [it for it in items if it["kind"] == "failure"]
    nexts = [it for it in items if it["kind"] == "next_step"]
    blockers_prog = [it for it in items if it["kind"] == "blocker"]

    done_tasks = [t for t in tasks if t["status"] == "done"]
    open_tasks = [t for t in tasks if t["status"] in ("todo", "in_progress", "paused")]
    blocked_tasks = [t for t in tasks if t["status"] == "blocked"]

    ws_label = f" / 工作线：{ws['name']}" if ws else ""
    goal_text = r(proj.get("description") or "") or "暂未记录项目目标"

    sections_data = {
        "goal": goal_text,
        "requirements": [
            {"text": r(it["content"]), "review_status": it["review_status"],
             "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in reqs
        ],
        "constraints": constraints,
        "decisions": [
            {"text": r(it["content"]), "review_status": it["review_status"],
             "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in decs
        ],
        "recent_done": [
            {"task_id": t["task_id"], "title": r(t["title"]),
             "verification_status": t["verification_status"],
             "acceptance_status": t["acceptance_status"],
             "source": t_src(t)}
            for t in done_tasks
        ],
        "verified_results": [
            {"text": r(it["content"]), "review_status": it["review_status"],
             "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in verifs
        ] + [
            {"text": f"用户验收：{r(it['content'])}", "review_status": it["review_status"],
             "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in accepts if it["review_status"] == "confirmed"
        ],
        "unverified_reports": [
            {"text": r(it["content"]), "note": "AI 汇报，尚未验证/验收",
             "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in reports_unver
        ],
        "open_tasks": [
            {"task_id": t["task_id"], "title": r(t["title"]), "status": t["status"],
             "priority": t["priority"], "workstream_name": t["workstream_name"], "source": t_src(t)}
            for t in open_tasks
        ],
        "blockers_and_pending": [
            {"text": r(t["blocked_reason"] or t["title"]), "kind": "blocked_task", "source": t_src(t)}
            for t in blocked_tasks
        ] + [
            {"text": r(it["content"]), "kind": it["review_status"],
             "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in blockers_prog
        ] + (
            [
                {"text": f"[待确认] {r(it['content'])}", "kind": "candidate",
                 "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
                for it in state["pending_confirmations"][:6]
            ] if (not confirmed_only and not explicit_mode and include_unverified) else []
        ),
        "failed_methods": [
            {"text": r(it["content"]), "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in fails
        ],
        "next_steps": [
            {"text": r(it["content"]), "source": _src_label(it["source_snapshot"], it["source_block"], it["origin"])}
            for it in nexts
        ],
        "selected_evidence": ev_lines,
    }

    # 拼装 Markdown 并严格按预算裁剪
    header_lines = [
        f"# 项目工作交接 — {r(proj['display_name'])}{ws_label}",
        "",
        f"> {_HANDOFF_DISCLAIMER}",
        f"> 生成时间：{utc_now_iso()} · 项目 ID：`{pid}` · 模式：{'仅已确认' if confirmed_only else ('严格勾选' if explicit_mode else '完整交接')} · 脱敏：{'已开启（规则脱敏，分享前请复核）' if redact else '未开启'}",
    ]
    if proj.get("git_remote_sanitized"):
        header_lines.append(f"> 仓库标识（已脱敏）：`{proj['git_remote_sanitized']}`")
    if task_id:
        header_lines.append(f"> 任务范围：`{task_id}`")

    blocks_md: list[tuple[str, list[str]]] = [
        ("项目目标", [f"- {goal_text}"]),
        ("用户当前明确要求", [
            f"- [{'已确认' if x['review_status']=='confirmed' else '候选·待确认'}] {x['text']} {x['source']}"
            for x in sections_data["requirements"]
        ] or ["- 暂未记录"]),
        ("必须遵守的约束", [f"- {x['text']} {x['source']}" for x in sections_data["constraints"]] or ["- 暂未记录"]),
        ("已确认的重要决定", [
            f"- [{'已确认' if x['review_status']=='confirmed' else '候选·待确认'}] {x['text']} {x['source']}"
            for x in sections_data["decisions"]
        ] or ["- 暂未记录"]),
        ("最近完成的工作", [
            f"- {x['title']}（验证：{x['verification_status']} / 验收：{x['acceptance_status']}） {x['source']}"
            for x in sections_data["recent_done"]
        ] or ["- 暂未记录"]),
        ("已验证结果", [f"- {x['text']} {x['source']}" for x in sections_data["verified_results"]] or ["- 暂未记录"]),
        ("AI 汇报但尚未验证的工作", [
            f"- [未验证] {x['text']} {x['source']}" for x in sections_data["unverified_reports"]
        ] or ["- 暂无未验证汇报" if include_unverified else "- 已按设置隐藏未验证汇报"]),
        ("尚未完成的任务", [
            f"- [{x['status']}{' · ' + x['workstream_name'] if x['workstream_name'] else ''}] {x['title']} {x['source']}"
            for x in sections_data["open_tasks"]
        ] or ["- 暂未记录"]),
        ("当前阻塞与待确认事项", [
            f"- {x['text']} {x['source']}" for x in sections_data["blockers_and_pending"]
        ] or ["- 暂未记录"]),
        ("已失败的方法与原因", [f"- {x['text']} {x['source']}" for x in sections_data["failed_methods"]] or ["- 暂未记录"]),
        ("下一步已有计划", [f"- {x['text']} {x['source']}" for x in sections_data["next_steps"]] or ["- 尚无明确下一步"]),
    ]
    if ev_lines:
        blocks_md.append(("显式选择的原始证据", [f"- {x['text']} {x['source']}" for x in ev_lines]))

    src_footer_lines = [
        f"- 关联目录：{', '.join(r(s['path']) for s in proj['sources']) or '无'}",
        f"- 最近活动时间：{state.get('last_activity_at') or '未知'}",
        f"- 关联顶层会话数：{state['counts']['sessions']}",
    ]
    if state.get("last_turn") and not explicit_mode:
        lt = state["last_turn"]
        u_txt = r(lt["user"]["text"]) if lt.get("user") else "未记录"
        a_txt = r(lt["assistant"]["text"]) if lt.get("assistant") else "尚无回复"
        src_footer_lines.append(f"- 最近主对话：`{lt['snapshot_id']}` ({lt['agent']} · {lt['created_at']})")
        src_footer_lines.append(f"  - 用户末次要求：{u_txt[:220]}")
        src_footer_lines.append(f"  - AI 最后回复：{a_txt[:220]}")
    blocks_md.append(("来源与时间", src_footer_lines))

    used = estimate_text_tokens("\n".join(header_lines))
    assembled = list(header_lines)
    trimmed = False
    for sec_title, sec_lines in blocks_md:
        sec_head = f"\n## {sec_title}\n"
        head_cost = estimate_text_tokens(sec_head)
        if used + head_cost > bt:
            trimmed = True
            assembled.append("\n…[已达 Token 预算上限，其余章节已省略]")
            break
        used += head_cost
        assembled.append(sec_head)
        for ln in sec_lines:
            cost = estimate_text_tokens(ln) + 1
            if used + cost > bt:
                rem = max(8, bt - used - 4)
                if rem > 16:
                    assembled.append(truncate_to_tokens(ln, rem))
                assembled.append("…[预算截断]")
                trimmed = True
                break
            assembled.append(ln)
            used += cost
        if trimmed:
            break

    brief_md = "\n".join(assembled)
    tokens_est = estimate_text_tokens(brief_md)
    result = {
        "mode": "project",
        "project_id": pid,
        "project_name": proj["display_name"],
        "workstream": ws["name"] if ws else None,
        "task_id": task_id,
        "confirmed_only": bool(confirmed_only),
        "include_unverified": bool(include_unverified),
        "explicit_selection": explicit_mode,
        "redacted": bool(redact),
        "redacted_count": red_total,
        "budget_tokens": bt,
        "tokens_est": tokens_est,
        "trimmed": trimmed,
        "generated_at": utc_now_iso(),
        "disclaimer": _HANDOFF_DISCLAIMER,
        "filename": f"context-vault-handoff-{re.sub(r'[^0-9A-Za-z_-]+', '-', pid)}.md",
        "sections": sections_data,
        "brief": brief_md,
    }
    return result
