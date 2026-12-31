"""资产读/检/记忆/账本/语义/AML 相关 HTTP 路由处理器。"""
from __future__ import annotations

from collections import Counter
import datetime as dt
import json
import sqlite3
import time
from pathlib import Path

from cv_core import cv_mod as _cv
from cv_index import VaultIndex, block_text, format_snapshot_messages
from cv_rank import match_agent_scope
from cv_server_common import (
    _ServerCtx,
    _db_stamp,
    _parse_int_arg,
    _sid_ok,
    _validate_rule_out_path,
)


def _get_memory(h, ctx: _ServerCtx, q: dict):
    try:
        mlim = _parse_int_arg(q.get("limit", 8), "limit", lo=1, hi=200)
    except ValueError:
        return h._json({"error": "invalid limit: 需要整数"}, 400)
    mkind = q.get("kind", "")
    proj = q.get("project") or None
    since = q.get("since") or None
    try:
        memories = _cv().memory_search_api(
            ctx.vault, q.get("q", ""), mlim, kind=mkind,
            include_history=(q.get("history") == "1"),
            project=proj, since=since,
        )
    except ValueError as e:
        return h._json({"error": str(e)}, 400)
    h._json({
        "query": q.get("q", ""),
        "kind": mkind,
        "project": proj or "",
        "since": since or "",
        "counts": _cv().memory_counts_api(ctx.vault),
        "projects": _cv().memory_projects_api(ctx.vault),
        "memories": memories,
    })


def _get_memory_compile_rules(h, ctx: _ServerCtx, q: dict):
    try:
        bt = _parse_int_arg(q.get("budget", 2000), "budget_tokens")
        out_p = _validate_rule_out_path(q.get("out"), apply=False)
        res = _cv().compile_project_rules(
            ctx.vault,
            q.get("project", ""),
            target=q.get("target") or "agents",
            out_path=out_p,
            budget_tokens=bt,
            include_summary=(q.get("include_summary") == "1"),
            apply=False,
        )
        h._json(res)
    except (ValueError, OSError) as e:
        h._json({"error": str(e)}, 400)


def _parse_bool_arg(raw, name: str, *, default: bool = False) -> bool:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return bool(raw)
    if isinstance(raw, str):
        v = raw.strip().lower()
        if v in ("1", "true", "yes", "on"):
            return True
        if v in ("0", "false", "no", "off"):
            return False
    raise ValueError(f"invalid {name}: 需要布尔值")


def _parse_budget_arg(raw, *, default: int = 2048, lo: int = 128, hi: int = 32000, allow_zero: bool = True) -> int:
    if raw is None or raw == "":
        return default
    val = _parse_int_arg(raw, "budget_tokens")
    if allow_zero and val == 0:
        return 0
    if val < 0:
        raise ValueError("invalid budget_tokens: 不能为负数")
    return max(lo, min(hi, val))


def _get_handoff(h, ctx: _ServerCtx, q: dict):
    c = _cv()
    has_id = bool(str(q.get("id") or "").strip())
    has_query = bool(str(q.get("query") or "").strip())
    if has_id and has_query:
        return h._json({"error": "id 与 query 不能同时传入"}, 400)
    try:
        if has_query:
            import cv_evidence_service as _evs
            bt = _parse_budget_arg(q.get("budget_tokens"), default=4000, lo=200, hi=32000, allow_zero=False)
            lim = _parse_int_arg(q.get("limit", 8) or 8, "limit", lo=1, hi=50)
            inc_mem = _parse_bool_arg(q.get("include_memories"), "include_memories", default=True)
            redact = _parse_bool_arg(q.get("redact"), "redact", default=False)
            ctx.idx.rebuild()
            res = _evs.build_task_handoff_api(
                ctx.vault,
                str(q.get("query") or "").strip(),
                index=ctx.idx,
                project=str(q.get("project") or "").strip() or None,
                agent=str(q.get("agent") or "").strip() or None,
                since=str(q.get("since") or "").strip() or None,
                limit=lim,
                budget_tokens=bt,
                include_memories=inc_mem,
                redact=redact,
            )
            return h._json(res)
        bt = _parse_int_arg(q.get("budget_tokens", 4000), "budget_tokens")
        inc_raw = str(q.get("include_memories", "1")).strip().lower()
        inc_mem = inc_raw not in ("0", "false", "no", "off")
        res = c.build_handoff_api(
            ctx.vault,
            sid=q.get("id") or None,
            project=q.get("project") or None,
            budget_tokens=bt,
            include_memories=inc_mem,
        )
        h._json(res)
    except c.SnapshotNotFound as e:
        h._json({"error": str(e)}, 404)
    except (ValueError, TypeError) as e:
        h._json({"error": str(e)}, 400)


def _run_evidence(h, ctx: _ServerCtx, params: dict):
    import cv_evidence_service as _evs
    raw_q = params.get("query")
    if raw_q is None:
        raw_q = params.get("q")
    query = str(raw_q or "").strip()
    if not query:
        return h._json({"error": "query 不能为空"}, 400)
    try:
        lim_raw = params.get("limit")
        limit = 8 if lim_raw is None or lim_raw == "" else _parse_int_arg(lim_raw, "limit", lo=1, hi=50)
        budget_tokens = _parse_budget_arg(params.get("budget_tokens"), default=2048, lo=128, hi=32000, allow_zero=True)
        include_memories = _parse_bool_arg(params.get("include_memories"), "include_memories", default=False)
        include_history = _parse_bool_arg(params.get("include_history"), "include_history", default=False)
        project = str(params.get("project") or "").strip() or None
        agent = str(params.get("agent") or "").strip() or None
        since = str(params.get("since") or "").strip() or None
        ctx.idx.rebuild()
        res = _evs.search_vault_evidence(
            ctx.vault,
            query,
            index=ctx.idx,
            project=project,
            agent=agent,
            since=since,
            limit=limit,
            budget_tokens=budget_tokens,
            include_memories=include_memories,
            include_history=include_history,
        )
        h._json(res)
    except (ValueError, TypeError) as e:
        h._json({"error": str(e)}, 400)


def _get_evidence(h, ctx: _ServerCtx, q: dict):
    return _run_evidence(h, ctx, q)


def _post_evidence_search(h, ctx: _ServerCtx, body: dict):
    return _run_evidence(h, ctx, body)


def _post_evidence_export(h, ctx: _ServerCtx, body: dict):
    import cv_evidence_service as _evs
    c = _cv()
    try:
        raw_q = body.get("query")
        if raw_q is None:
            raw_q = body.get("q")
        query = str(raw_q or "").strip()
        task = str(body.get("task") or query).strip()
        selections = body.get("selections")
        if selections is not None and not isinstance(selections, list):
            raise ValueError("invalid selections: 需要数组")
        if selections is not None and not selections:
            raise ValueError("请至少选择一条证据")
        if selections is None and not query:
            raise ValueError("query 或 selections 至少需要提供一项")
        budget_tokens = _parse_budget_arg(body.get("budget_tokens"), default=4000, lo=128, hi=32000, allow_zero=True)
        redact = _parse_bool_arg(body.get("redact"), "redact", default=False)
        include_memories = _parse_bool_arg(body.get("include_memories"), "include_memories", default=False)
        fmt_raw = str(body.get("format") or "markdown").strip().lower()
        if fmt_raw in ("markdown", "md"):
            fmt = "markdown"
        elif fmt_raw in ("text", "txt"):
            fmt = "text"
        else:
            raise ValueError("invalid format: 仅支持 markdown 或 text")
        project = str(body.get("project") or "").strip() or None
        agent = str(body.get("agent") or "").strip() or None
        since = str(body.get("since") or "").strip() or None
        lim_raw = body.get("limit")
        limit = 8 if lim_raw is None or lim_raw == "" else _parse_int_arg(lim_raw, "limit", lo=1, hi=50)

        ctx.idx.rebuild()
        if selections is not None:
            res = _evs.hydrate_evidence_selection(
                ctx.vault,
                selections,
                index=ctx.idx,
                query=query,
                budget_tokens=budget_tokens,
                project=project,
                agent=agent,
                since=since,
            )
            selected_only = True
        else:
            res = _evs.search_vault_evidence(
                ctx.vault,
                query,
                index=ctx.idx,
                project=project,
                agent=agent,
                since=since,
                limit=limit,
                budget_tokens=budget_tokens,
                include_memories=include_memories,
            )
            selected_only = False

        if fmt == "text":
            content = _evs.format_evidence_text(res, redact=redact)
            redacted_count = 0
            if redact:
                _, redacted_count = _evs.format_evidence_markdown(
                    res, task=task, redact=True, include_memories=include_memories, selected_only=selected_only
                )
            filename = "context-vault-evidence.txt"
        else:
            content, redacted_count = _evs.format_evidence_markdown(
                res,
                task=task,
                redact=redact,
                include_memories=include_memories,
                selected_only=selected_only,
            )
            filename = "context-vault-evidence.md"

        est = int(res.get("estimated_tokens") or 0)
        tokens_est = est if est > 0 else (max(1, (len(content.encode("utf-8")) + 3) // 4) if content else 0)
        h._json({
            "format": fmt,
            "content": content,
            "tokens_est": tokens_est,
            "redacted_count": int(redacted_count or 0),
            "evidence_count": len(res.get("results") or []),
            "trimmed": bool(res.get("trimmed")),
            "filename": filename,
        })
    except c.SnapshotNotFound as e:
        h._json({"error": str(e)}, 404)
    except (ValueError, TypeError) as e:
        h._json({"error": str(e)}, 400)


def _post_handoff_task(h, ctx: _ServerCtx, body: dict):
    import cv_evidence_service as _evs
    c = _cv()
    try:
        raw_q = body.get("query")
        if raw_q is None:
            raw_q = body.get("task")
        query = str(raw_q or "").strip()
        selections = body.get("selections")
        if selections is not None and not isinstance(selections, list):
            raise ValueError("invalid selections: 需要数组")
        if selections is not None and not selections:
            raise ValueError("请至少选择一条证据")
        if selections is None and not query:
            raise ValueError("query 或 selections 至少需要提供一项")
        lim_raw = body.get("limit")
        limit = 8 if lim_raw is None or lim_raw == "" else _parse_int_arg(lim_raw, "limit", lo=1, hi=50)
        budget_tokens = _parse_budget_arg(body.get("budget_tokens"), default=4000, lo=200, hi=32000, allow_zero=False)
        include_memories = _parse_bool_arg(body.get("include_memories"), "include_memories", default=True)
        redact = _parse_bool_arg(body.get("redact"), "redact", default=False)
        project = str(body.get("project") or "").strip() or None
        agent = str(body.get("agent") or "").strip() or None
        since = str(body.get("since") or "").strip() or None

        ctx.idx.rebuild()
        res = _evs.build_task_handoff_api(
            ctx.vault,
            query,
            index=ctx.idx,
            project=project,
            agent=agent,
            since=since,
            limit=limit,
            budget_tokens=budget_tokens,
            include_memories=include_memories,
            selections=selections,
            redact=redact,
        )
        h._json(res)
    except c.SnapshotNotFound as e:
        h._json({"error": str(e)}, 404)
    except (ValueError, TypeError) as e:
        h._json({"error": str(e)}, 400)


def _get_semantic_status(h, ctx: _ServerCtx, q: dict):
    import cv_semantic as _sem
    h._json(_sem.semantic_status(ctx.vault, probe=(q.get("probe") == "1")))


def _get_ledger(h, ctx: _ServerCtx, q: dict):
    h._json(ctx.get_ledger_cached())


def _get_ledger_usage(h, ctx: _ServerCtx, q: dict):
    w = q.get("window", "5h") or "5h"
    if w not in ctx.cv_ledger.WINDOW_CHOICES:
        return h._json({"error": "invalid window: 可选 5h|24h|7d|30d"}, 400)
    acct = q.get("account") or None
    payload = dict(ctx.get_usage_base_cached(w, acct))
    fast = (q.get("fast") == "1")
    pending = False
    rq = ctx.cv_ledger.remote_quota_cached(ctx.vault, swr=True, nonblocking_cold=fast)
    if isinstance(rq, dict) and rq.get("_pending"):
        pending = True
    elif rq is not None:
        payload["remote_quota"] = rq
    aq = ctx.cv_ledger.agv_quota_cached(swr=True, nonblocking_cold=fast)
    if isinstance(aq, dict) and aq.get("_pending"):
        pending = True
    elif aq is not None:
        payload["remote_quota_agv"] = aq
    if pending:
        payload["quota_pending"] = True
    h._json(payload)


def _get_ledger_export(h, ctx: _ServerCtx, q: dict):
    fmt = q.get("format") or q.get("fmt") or "csv"
    win = q.get("window") or "30d"
    acct = q.get("account") or None
    try:
        res = ctx.cv_ledger.export_ledger_report(ctx.vault, fmt=fmt, window=win, account=acct)
    except ValueError as e:
        h._json({"error": str(e)}, 400)
        return
    if q.get("json") == "1":
        h._json(res)
        return
    fname = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in str(res["filename"]))
    h._send(
        res["content"].encode("utf-8"),
        res["content_type"],
        extra_headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


def _load_snapshot(ctx: _ServerCtx, sid: str):
    return ctx.idx.load_env(sid) if ctx.idx is not None else VaultIndex.read_env(ctx.vault, sid)


def _get_preview(h, ctx: _ServerCtx, q: dict):
    import cv_codex
    qid = q.get("id", "")
    if not _sid_ok(qid):
        return h._json({"error": "invalid id: 需要 cv_ 前缀的快照 id"}, 400)
    env2 = _load_snapshot(ctx, qid)
    if not env2:
        return h._json({"error": "not found"}, 404)
    blocks = env2["conversation"]
    dist = dict(Counter(b["type"] for b in blocks))
    live, comp = _cv().live_context(blocks)
    live_dist = dict(Counter(b["type"] for b in live))
    s = ctx.stats_overlay(qid, env2["stats"])
    desktop_losses = cv_codex.extract_turns(env2, 0)[1] if cv_codex.has_codex_desktop() else None
    h._json({"id": qid, "agent": env2["capture"].get("agent"),
             "codex_desktop_losses": desktop_losses,
             "completeness": env2["capture"].get("completeness"),
             "cwd": env2["capture"].get("cwd"),
             "block_dist": dist, "live_blocks": len(live),
             "live_dist": live_dist, "compactions": dist.get("compaction", 0),
             "live_tokens_est": _cv().estimate_tokens(live),
             "history_tokens_in": s["tokens_in"],
             "thinking": dist.get("thinking", 0),
             "agent_messages": dist.get("agent_message", 0),
             "dropped_source": s["blocks_dropped"],
             "no_assistant": env2["capture"].get("completeness") == "no_assistant_text"})


def _get_search(h, ctx: _ServerCtx, q: dict):
    ctx.idx.rebuild()
    try:
        lim = _parse_int_arg(q.get("limit", 5), "limit", lo=1, hi=200)
    except ValueError:
        return h._json({"error": "invalid limit: 需要整数"}, 400)
    proj = q.get("project") or None
    ag = q.get("agent") or None
    since = q.get("since") or None
    no_decay = (
        str(q.get("no_decay") or "").strip().lower() in ("1", "true", "yes")
        or str(q.get("decay") or "").strip().lower() in ("0", "false", "no")
    )
    hyb = q.get("hybrid")
    use_dense = (hyb == "1")
    if hyb is None:
        try:
            from cv_semantic import DenseProvider
            use_dense = DenseProvider(vault=ctx.vault).available
        except Exception:
            use_dense = False
    if use_dense:
        try:
            from cv_semantic import DenseProvider, hybrid_search
            return h._json(hybrid_search(
                ctx.idx, ctx.vault, q.get("q", ""), lim,
                provider=DenseProvider(vault=ctx.vault),
                project=proj, agent=ag, since=since, decay=(not no_decay)))
        except ValueError as e:
            return h._json({"error": str(e)}, 400)
        except Exception:
            pass
    try:
        h._json(ctx.idx.search(q.get("q", ""), lim, project=proj, agent=ag,
                               since=since, decay=(not no_decay)))
    except ValueError as e:
        h._json({"error": str(e)}, 400)


def _get_context(h, ctx: _ServerCtx, q: dict):
    ctx.idx.rebuild()
    try:
        lim = _parse_int_arg(q.get("limit", 3), "limit", lo=1, hi=200)
    except ValueError:
        return h._json({"error": "invalid limit: 需要整数"}, 400)
    proj = q.get("project") or None
    ag = q.get("agent") or None
    since = q.get("since") or None
    no_decay = (
        str(q.get("no_decay") or "").strip().lower() in ("1", "true", "yes")
        or str(q.get("decay") or "").strip().lower() in ("0", "false", "no")
    )
    try:
        h._json(ctx.idx.context(q.get("q", ""), lim, project=proj, agent=ag,
                                since=since, decay=(not no_decay)))
    except ValueError as e:
        h._json({"error": str(e)}, 400)


def _get_recent(h, ctx: _ServerCtx, q: dict):
    ctx.idx.request_rebuild(60)
    meta, sids = ctx.idx.recent_pair()
    total = len(meta)
    try:
        lim = _parse_int_arg(q.get("limit", 5), "limit/offset", lo=1, hi=200)
        off = _parse_int_arg(q.get("offset", 0), "limit/offset", lo=0)
    except ValueError:
        return h._json({"error": "invalid limit/offset: 需要整数"}, 400)
    desc = q.get("order", "desc") != "asc"
    agent_f = (q.get("agent") or "").strip().lower()
    pairs = [(sid, meta[sid]) for sid in sids]
    if agent_f:
        pairs = [(sid, m) for sid, m in pairs if match_agent_scope(m.get("agent"), agent_f)]
        total = len(pairs)
    versions = {}
    if q.get("leaves") == "1":
        def _load_leaves():
            c = _cv().db(ctx.vault)
            try:
                parents_ = {r[0] for r in c.execute(
                    "SELECT parent_snapshot FROM snapshots WHERE parent_snapshot IS NOT NULL")}
                per_sess_ = {(r[0], r[1]): r[2] for r in c.execute(
                    "SELECT agent, session_ref, COUNT(*) FROM snapshots GROUP BY agent, session_ref")}
                sess_of_ = {r[0]: (r[1], r[2]) for r in c.execute(
                    "SELECT id, agent, session_ref FROM snapshots")}
                return parents_, per_sess_, sess_of_
            finally:
                c.close()
        try:
            parents, per_sess, sess_of = ctx.cache.get_or_compute(
                ("recent_leaves", _db_stamp(ctx.vault / "vault.db")), _load_leaves)
            pairs = [kv for kv in pairs if kv[0] not in parents]
            versions = {sid: per_sess.get(sess_of.get(sid), 1) for sid, _ in pairs}
        except sqlite3.Error:
            pass
        total = len(pairs)
    rows = sorted(pairs, key=lambda kv: kv[1]["created_at"] or "", reverse=desc)[off:off + lim]
    h._json({"total": total, "versions_total": len(meta),
             "rows": [{"sid": k, **v, **({"versions": versions[k]} if k in versions else {})}
                      for k, v in rows]})


def _get_timeline(h, ctx: _ServerCtx, q: dict):
    ref = q.get("session", "")
    agent = q.get("agent", "")
    if not ref:
        return h._json({"error": "invalid session: 需要 session_ref"}, 400)
    try:
        c = _cv().db(ctx.vault)
        try:
            if agent:
                rows = c.execute("SELECT id, created_at, tokens_in, total_tokens, blocks_total,"
                                 " parent_snapshot FROM snapshots WHERE session_ref=? AND agent=?"
                                 " ORDER BY created_at", (ref, agent)).fetchall()
            else:
                rows = c.execute("SELECT id, created_at, tokens_in, total_tokens, blocks_total,"
                                 " parent_snapshot FROM snapshots WHERE session_ref=?"
                                 " ORDER BY created_at", (ref,)).fetchall()
        finally:
            c.close()
    except sqlite3.Error:
        rows = []
    child = {r[5] for r in rows if r[5]}
    days = {}
    for r in rows:
        days.setdefault(str(r["created_at"] or "")[:10], []).append(
            {"sid": r["id"], "time": str(r["created_at"] or "")[11:19],
             "tokens_in": r["tokens_in"] or 0, "total_tokens": r["total_tokens"] or 0,
             "blocks": r["blocks_total"] or 0, "leaf": r["id"] not in child})
    h._json({"session": ref, "agent": agent,
             "days": [{"day": d, "versions": days[d]} for d in sorted(days)]})


def _get_stats(h, ctx: _ServerCtx, q: dict):
    h._json(ctx.get_stats_cached())


def _get_projects(h, ctx: _ServerCtx, q: dict):
    h._json(ctx.get_projects_cached(
        q.get("project") or None,
        q.get("subagents") == "1",
        q.get("archived") == "1",
        q.get("agent") or None,
    ))


def _get_messages(h, ctx: _ServerCtx, q: dict):
    qid = q.get("id", "")
    if not _sid_ok(qid):
        return h._json({"error": "invalid id: 需要 cv_ 前缀的快照 id"}, 400)
    try:
        off = _parse_int_arg(q.get("offset", 0) or 0, "offset/limit", lo=0)
        lim = _parse_int_arg(q.get("limit", 40) or 40, "offset/limit", lo=1, hi=100)
    except ValueError:
        return h._json({"error": "invalid offset/limit: 需要整数"}, 400)
    env_m = _load_snapshot(ctx, qid)
    if not env_m:
        return h._json({"error": "not found"}, 404)
    res_m = format_snapshot_messages(
        env_m, scope=q.get("scope", "live"), offset=off, limit=lim, query=q.get("q", ""),
    )
    res_m["id"] = qid
    h._json(res_m)


def _get_snapshot(h, ctx: _ServerCtx, q: dict):
    qid = q.get("id", "")
    if not _sid_ok(qid):
        return h._json({"error": "invalid id: 需要 cv_ 前缀的快照 id"}, 400)
    env = _load_snapshot(ctx, qid)
    if not env:
        return h._json({"error": "not found"}, 404)
    dist = dict(Counter(b["type"] for b in env["conversation"]))
    h._json({"id": qid, "capture": env["capture"], "lineage": env.get("lineage") or {},
             "stats": ctx.stats_overlay(qid, env["stats"]), "block_dist": dist})


def _post_memory_extract(h, ctx: _ServerCtx, body: dict):
    with ctx._write_lock:
        mres = _cv().extract_memories_incremental(ctx.vault, force=bool(body.get("force")))
        ctx.cache.clear()
    h._json(mres)


def _post_memory_dedup(h, ctx: _ServerCtx, body: dict):
    with ctx._write_lock:
        dres = _cv().memory_dedup(ctx.vault)
        ctx.cache.clear()
    h._json(dres)


def _post_memory_add(h, ctx: _ServerCtx, body: dict):
    try:
        with ctx._write_lock:
            mres = _cv().memory_add_manual(
                ctx.vault,
                body.get("content", ""),
                kind=body.get("kind") or "decision",
                project=body.get("project") or "manual",
                pinned=bool(body.get("pinned", False)),
                supersedes=body.get("supersedes"),
                source=body.get("source") or "manual",
            )
            ctx.cache.clear()
        h._json(mres)
    except (TypeError, ValueError) as e:
        h._json({"error": str(e)}, 400)


def _post_memory_compile_rules(h, ctx: _ServerCtx, body: dict):
    try:
        apply_flag = bool(body.get("apply", False))
        raw_bt = body.get("budget_tokens", body.get("budget", 2000))
        bt = _parse_int_arg(2000 if raw_bt is None else raw_bt, "budget_tokens")
        out_p = _validate_rule_out_path(body.get("out_path", body.get("out")), apply=apply_flag)
        if apply_flag:
            with ctx._write_lock:
                res = _cv().compile_project_rules(
                    ctx.vault,
                    body.get("project", ""),
                    target=body.get("target") or "agents",
                    out_path=out_p,
                    budget_tokens=bt,
                    include_summary=bool(body.get("include_summary", False)),
                    apply=True,
                )
            _cv().record_ops_event(
                ctx.vault,
                "mcp",
                "compile-rules",
                f"{body.get('project', '') or 'all'} → {res.get('out_path', '')}",
            )
        else:
            res = _cv().compile_project_rules(
                ctx.vault,
                body.get("project", ""),
                target=body.get("target") or "agents",
                out_path=out_p,
                budget_tokens=bt,
                include_summary=bool(body.get("include_summary", False)),
                apply=False,
            )
        h._json(res)
    except (ValueError, OSError) as e:
        h._json({"error": str(e)}, 400)


def _post_memory_delete(h, ctx: _ServerCtx, body: dict):
    try:
        with ctx._write_lock:
            dres = _cv().memory_delete(ctx.vault, body.get("id"))
            ctx.cache.clear()
        h._json(dres)
    except (TypeError, ValueError) as e:
        h._json({"error": str(e)}, 400)


def _post_memory_pin(h, ctx: _ServerCtx, body: dict):
    try:
        with ctx._write_lock:
            pres = _cv().memory_set_pin(ctx.vault, body.get("id"), pinned=bool(body.get("pinned", True)))
            ctx.cache.clear()
        h._json(pres)
    except (TypeError, ValueError) as e:
        h._json({"error": str(e)}, 400)


def _post_aml_add(h, ctx: _ServerCtx, body: dict):
    # 官方契约 (校验 / 响应映射 / 409 / 422) 由 aml_adapter.add_via_http 统一实现, 与独立 cv-aml 同一份
    import aml_adapter as _aml
    status, payload = _aml.add_via_http(ctx.get_aml_router(), body, h.headers)
    h._json(payload, status)


def _post_aml_search(h, ctx: _ServerCtx, body: dict):
    import aml_adapter as _aml
    status, payload = _aml.search_via_http(ctx.get_aml_router(), body)
    h._json(payload, status)


def _post_fork(h, ctx: _ServerCtx, body: dict):
    fid = str(body.get("id") or "")
    if not _sid_ok(fid):
        return h._json({"error": "invalid id: 需要 cv_ 前缀的快照 id"}, 400)
    msg = str(body.get("message") or "").strip()[:200] or None
    try:
        with ctx._write_lock:
            fres = _cv().fork_snapshot(ctx.vault, fid, msg)
            ctx.idx.rebuild()
            ctx.cache.clear()
    except _cv().SnapshotNotFound as e:
        return h._json({"error": str(e)}, 404)
    h._json(fres)


def _post_semantic_config(h, ctx: _ServerCtx, body: dict):
    import cv_semantic as _sem
    try:
        if body.get("ollama"):
            with ctx._write_lock:
                res = _sem.configure_ollama(
                    ctx.vault, host=str(body.get("host") or "http://127.0.0.1:11434"),
                    embed_model=body.get("embeddings_model") or body.get("embed_model"),
                    llm_model=body.get("llm_model"), enable_llm=bool(body.get("enable_llm", True)),
                )
            return h._json(res)
        with ctx._write_lock:
            _sem.save_ai_config(ctx.vault, body)
        h._json(_sem.semantic_status(ctx.vault, probe=False))
    except ValueError as e:
        h._json({"error": str(e)}, 400)


def _post_semantic_refine(h, ctx: _ServerCtx, body: dict):
    import cv_semantic as _sem
    try:
        lim = _parse_int_arg(body.get("limit") or 10, "limit", lo=1, hi=100)
    except ValueError:
        return h._json({"error": "invalid limit: 需要整数"}, 400)
    sid = str(body.get("snapshot_id") or "").strip() or None
    if sid and not _sid_ok(sid):
        return h._json({"error": "invalid snapshot_id"}, 400)
    h._json(_sem.refine_memories_with_llm(ctx.vault, limit=lim, snapshot_id=sid, force=bool(body.get("force"))))


def _post_semantic_titles(h, ctx: _ServerCtx, body: dict):
    import cv_semantic as _sem
    try:
        lim = _parse_int_arg(body.get("limit") or 30, "limit", lo=1, hi=200)
    except ValueError:
        return h._json({"error": "invalid limit: 需要整数"}, 400)
    h._json(_sem.generate_session_titles(
        ctx.vault, limit=lim, force=bool(body.get("force")), use_llm=bool(body.get("use_llm", True)),
    ))


GET_ROUTES = {
    "/memory": _get_memory,
    "/memory/compile_rules": _get_memory_compile_rules,
    "/handoff": _get_handoff,
    "/evidence": _get_evidence,
    "/semantic/status": _get_semantic_status,
    "/ledger": _get_ledger,
    "/ledger/usage": _get_ledger_usage,
    "/ledger/export": _get_ledger_export,
    "/preview": _get_preview,
    "/search": _get_search,
    "/context": _get_context,
    "/recent": _get_recent,
    "/timeline": _get_timeline,
    "/stats": _get_stats,
    "/projects": _get_projects,
    "/messages": _get_messages,
    "/snapshot": _get_snapshot,
}


POST_ROUTES = {
    "/evidence/search": _post_evidence_search,
    "/evidence/export": _post_evidence_export,
    "/handoff/task": _post_handoff_task,
    "/memory/extract": _post_memory_extract,
    "/memory/dedup": _post_memory_dedup,
    "/memory/add": _post_memory_add,
    "/memory/compile_rules": _post_memory_compile_rules,
    "/memory/delete": _post_memory_delete,
    "/memory/pin": _post_memory_pin,
    "/aml/add": _post_aml_add,
    "/aml/search": _post_aml_search,
    "/fork": _post_fork,
    "/semantic/config": _post_semantic_config,
    "/semantic/refine": _post_semantic_refine,
    "/semantic/titles": _post_semantic_titles,
}
