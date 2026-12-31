"""通用工程证据检索、渲染、选择回填与任务交接服务 (纯 Python 3.9+ 标准库)。

供 HTTP API / CLI / MCP 统一复用:
- search_vault_evidence:     作用域过滤 + 消息级召回 + 相邻组装 + Token 预算 + 稳定证据 ID
- safe_fence:                安全 Markdown 代码围栏 (自动避开正文中的反引号串)
- format_evidence_text:      面向 AI/终端的紧凑纯文本渲染
- format_evidence_markdown:  面向导出/粘贴的 Markdown 渲染 (返回 (markdown, redacted_count))
- hydrate_evidence_selection:严格按用户勾选的证据 ID 回填原文 (绝不回退全库搜索)
- build_task_handoff_api:    严格有据的任务交接简报 (决策/约束/踩坑/报错/文件, 零幻觉)
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import cv_evidence as E
import cv_export
import cv_memory
import cv_retrieval as R
from cv_index import VaultIndex, block_text
from cv_rank import (
    ColdRanker,
    _ts_ge,
    match_agent_scope,
    match_project_scope,
    match_snapshot_scope,
    normalize_since,
    tokenize,
)

__all__ = [
    "DEFAULT_EVIDENCE_LIMIT",
    "DEFAULT_EVIDENCE_BUDGET",
    "search_vault_evidence",
    "safe_fence",
    "format_evidence_text",
    "format_evidence_markdown",
    "hydrate_evidence_selection",
    "build_task_handoff_api",
]

DEFAULT_EVIDENCE_LIMIT = 8
DEFAULT_EVIDENCE_BUDGET = 2048

_ROLE_LABELS = {
    "user": "用户",
    "assistant": "助手",
    "tool": "工具输出",
    "system": "系统",
    "memory": "记忆",
}

_FILE_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/][^\s\"'`,;:<>|()\[\]{}]+|"
    r"(?:\.{0,2}/)?(?:[A-Za-z0-9_.\-]+/)+[A-Za-z0-9_.\-]+\.[A-Za-z0-9]{1,8}|"
    r"\b[A-Za-z0-9_\-]+\.(?:py|js|jsx|ts|tsx|mjs|cjs|go|rs|java|kt|c|cc|cpp|h|hpp|"
    r"rb|php|cs|sql|json|ya?ml|toml|ini|cfg|env|sh|ps1|bat|md|html|css|vue|svelte|proto)\b)"
)
_BACKTICK_RUN_RE = re.compile(r"`+")
_EVID_RE = re.compile(r"^(cv_[A-Za-z0-9_\-]+):b(\d+)$")
_LINE_PREFIX_RE = re.compile(r"^(?:[-*+•>]+|#+|\d+[.、)）])\s*")


# ================================================================ 校验与小工具

def _validate_int_range(val: Any, name: str, lo: int, hi: int, *, allow_zero: bool = False) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        try:
            if isinstance(val, bool):
                raise ValueError(f"{name} 必须是整数")
            iv = int(val)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} 必须是整数, 得到 {val!r}") from exc
    else:
        iv = val
    if allow_zero and iv == 0:
        return 0
    if iv < lo or iv > hi:
        extra = " 或 0" if allow_zero else ""
        raise ValueError(f"{name} 必须在 {lo}..{hi}{extra} 之间, 得到 {iv}")
    return iv


def _project_name(cwd: str) -> str:
    s = str(cwd or "").strip()
    if not s:
        return ""
    norm = s.replace("\\", "/").rstrip("/")
    if not norm:
        return ""
    return norm.rsplit("/", 1)[-1]


def _load_snapshot_file(vault: Path, sid: str) -> dict | None:
    if not sid or "/" in sid or "\\" in sid or ".." in sid:
        return None
    p = Path(vault) / "snapshots" / f"{sid}.json"
    if not p.is_file():
        return None
    try:
        env = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(env, dict):
            env["_sid"] = sid
            return env
    except (OSError, ValueError):
        return None
    return None


def _meta_from_env(env: dict | None) -> dict:
    if not isinstance(env, dict):
        return {}
    cap = env.get("capture") or {}
    return {
        "agent": str(cap.get("agent") or ""),
        "cwd": str(cap.get("cwd") or ""),
        "created_at": str(env.get("created_at") or ""),
        "session_id": str(cap.get("source_session_id") or ""),
    }


def _env_meta_for(idx, vault: Path, sid: str, env: dict | None = None) -> dict:
    if env is not None:
        return _meta_from_env(env)
    if not sid:
        return {}
    meta_map = getattr(idx, "meta", None) or {}
    row = meta_map.get(sid)
    if isinstance(row, dict):
        return {
            "agent": str(row.get("agent") or ""),
            "cwd": str(row.get("cwd") or ""),
            "created_at": str(row.get("created_at") or ""),
            "session_id": "",
        }
    loaded = idx.load_env(sid) if (idx is not None and hasattr(idx, "load_env")) else _load_snapshot_file(vault, sid)
    return _meta_from_env(loaded)


def _session_count(items: list) -> int:
    sids = set()
    for it in items:
        key = str(it.get("session_id") or it.get("snapshot_id") or it.get("evidence_id") or "").strip()
        if key:
            sids.add(key)
    return len(sids)


def _format_scope_text(project: str | None, agent: str | None, since: str | None) -> str:
    parts = []
    if project:
        parts.append(f"项目={project}")
    if agent:
        parts.append(f"客户端={agent}")
    if since:
        parts.append(f"时间>={since[:10] if len(since) >= 10 else since}")
    return " / ".join(parts) if parts else "全库"


def _empty_result(query: str, project: str | None, agent: str | None, since_iso: str,
                  budget_tokens: int, mode: str) -> dict:
    return {
        "query": query,
        "scope": {
            "project": project,
            "agent": agent,
            "since": since_iso or None,
        },
        "total": 0,
        "total_hits": 0,
        "candidates": 0,
        "budget_tokens": budget_tokens,
        "estimated_tokens": 0,
        "token_method": "estimated",
        "trimmed": False,
        "truncated_any": False,
        "mode": mode,
        "sessions_count": 0,
        "results": [],
    }


# ================================================================ 冷路径适配器

class _ColdIndexAdapter:
    """无可用热索引时的只读冷回退适配器 (零落盘, 100% 副作用自由)。"""

    def __init__(self, vault: Path):
        self.vault = Path(vault)
        self.tokenizer = tokenize
        self.code_aware = True
        self._envs: list[dict] = []
        self._by_sid: dict[str, dict] = {}
        self.meta: dict[str, dict] = {}
        snap_dir = self.vault / "snapshots"
        if snap_dir.is_dir():
            for p in sorted(snap_dir.glob("cv_*.json")):
                try:
                    env = json.loads(p.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(env, dict):
                    continue
                sid = p.stem
                env["_sid"] = sid
                self._envs.append(env)
                self._by_sid[sid] = env
                cap = env.get("capture") or {}
                self.meta[sid] = {
                    "agent": cap.get("agent"),
                    "cwd": cap.get("cwd"),
                    "created_at": env.get("created_at"),
                }

    def load_env(self, sid: str) -> dict | None:
        return self._by_sid.get(sid)

    def block_hits(self, query: str, limit: int | None = None, *,
                   project: str | None = None, agent: str | None = None,
                   since: str | None = None, now: float | None = None) -> dict:
        since_iso = normalize_since(since, now) if since else ""
        if not self._envs:
            return {"query": query, "terms": [], "total": 0, "n_docs": 0, "df": {}, "hits": []}
        ranker = ColdRanker(self._envs, query, fold=False, decay=False, now=now)
        return ranker.block_hits(limit=limit, project=project, agent=agent,
                                 since=(since_iso or None), now=now)


def _acquire_index(vault: Path, index=None) -> tuple[Any, str, bool]:
    """返回 (idx_like, mode, should_close)。
    - 调用方传入 index: 复用之 (非只读时调用 rebuild() 增量追赶), 不负责关闭;
    - index 为 None 且 search_index.db 存在、健康且指纹新鲜: 只读直查 (mode='hot');
    - 否则: 零写入冷回退 (mode='cold')。
    """
    if index is not None:
        if not getattr(index, "_readonly", False) and hasattr(index, "rebuild"):
            try:
                index.rebuild()
            except Exception:
                pass
        return index, "hot", False
    db_path = Path(vault) / "search_index.db"
    if db_path.is_file():
        idx = None
        try:
            idx = VaultIndex(vault, block_text, readonly=True)
            if not getattr(idx, "_broken", False):
                fp_now = idx._scan()[0]
                if idx.fingerprint == fp_now:
                    return idx, "hot", True
        except Exception:
            pass
        if idx is not None:
            try:
                idx._close()
            except Exception:
                pass
    return _ColdIndexAdapter(vault), "cold", False


def _release_index(idx, should_close: bool) -> None:
    if should_close and idx is not None and hasattr(idx, "_close"):
        try:
            idx._close()
        except Exception:
            pass


# ================================================================ 片段与结果构建

def _build_segments(env: dict | None, spans_map: dict | None) -> list[dict]:
    """严格从 provenance['spans'] 切片构建展示片段, 绝不泄漏区间外正文。"""
    if not isinstance(env, dict) or not spans_map:
        return []
    conv = env.get("conversation") or []
    keys = sorted(int(k) for k in spans_map.keys() if str(k).isdigit())
    segs: list[dict] = []
    for k in keys:
        if not (0 <= k < len(conv)):
            continue
        blk = conv[k]
        if not isinstance(blk, dict):
            continue
        full_text = R.message_text(blk)
        raw_spans = spans_map.get(str(k)) or []
        parts: list[str] = []
        valid_spans: list[tuple[int, int]] = []
        for sp in raw_spans:
            if not isinstance(sp, (list, tuple)) or len(sp) != 2:
                continue
            s_i = max(0, min(int(sp[0]), len(full_text)))
            e_i = max(s_i, min(int(sp[1]), len(full_text)))
            if e_i > s_i:
                parts.append(full_text[s_i:e_i])
                valid_spans.append((s_i, e_i))
        if not parts:
            continue
        seg_text = "\n…\n".join(parts)
        if len(valid_spans) == 1:
            s0, e0 = valid_spans[0]
            truncated = bool(full_text[:s0].strip() or full_text[e0:].strip())
        else:
            truncated = True
        segs.append({
            "block": k,
            "role": R.block_role(blk),
            "type": str(blk.get("type") or "text"),
            "text": seg_text,
            "truncated": truncated,
            "ts": str(blk.get("ts") or ""),
        })
    return segs


def _evidence_to_dict(ev: R.Evidence, idx, vault: Path, top_score: float) -> dict:
    prov = ev.provenance or {}
    rel_score = round(ev.score / top_score, 4) if top_score else 0.0
    if ev.source_type == "memory":
        meta = _env_meta_for(idx, vault, ev.snapshot_id) if ev.snapshot_id else {}
        proj = str(meta.get("cwd") or prov.get("_project") or "")
        return {
            "evidence_id": ev.evidence_id,
            "snapshot_id": ev.snapshot_id,
            "session_id": str(meta.get("session_id") or ""),
            "project": proj,
            "project_name": _project_name(proj),
            "agent": str(meta.get("agent") or ""),
            "timestamp": str(ev.source_timestamp or ""),
            "role": "memory",
            "source_type": "memory",
            "content": ev.content,
            "segments": [],
            "score": rel_score,
            "block_start": None,
            "block_end": None,
            "blocks": [],
            "token_estimate": int(ev.token_estimate or R.estimate_tokens(ev.content)),
            "truncated": False,
            "sources": [{
                "snapshot_id": ev.snapshot_id,
                "memory_kind": prov.get("kind"),
                "memory_status": prov.get("status", "active"),
            }],
            "memory_kind": prov.get("kind"),
            "memory_status": prov.get("status", "active"),
        }

    env = idx.load_env(ev.snapshot_id) if (idx is not None and hasattr(idx, "load_env")) else _load_snapshot_file(vault, ev.snapshot_id)
    meta = _env_meta_for(idx, vault, ev.snapshot_id, env=env)
    cwd = meta.get("cwd") or ""
    blocks = prov.get("blocks") or [[ev.anchor, ev.anchor]]
    b_start = blocks[0][0] if blocks else ev.anchor
    b_end = blocks[-1][1] if blocks else ev.anchor
    spans_map = prov.get("spans") or {}
    segments = _build_segments(env, spans_map)
    session_id = str(ev.session_id or meta.get("session_id") or "")
    ts = str(ev.source_timestamp or "")
    return {
        "evidence_id": ev.evidence_id,
        "snapshot_id": ev.snapshot_id,
        "session_id": session_id,
        "project": cwd,
        "project_name": _project_name(cwd),
        "agent": meta.get("agent") or "",
        "timestamp": ts,
        "role": ev.role,
        "source_type": "message",
        "content": ev.content,
        "segments": segments,
        "score": rel_score,
        "block_start": b_start,
        "block_end": b_end,
        "blocks": blocks,
        "token_estimate": int(ev.token_estimate or R.estimate_tokens(ev.content)),
        "truncated": bool(prov.get("truncated", False)),
        "sources": [{
            "snapshot_id": ev.snapshot_id,
            "session_id": session_id,
            "blocks": blocks,
            "timestamp": ts,
        }],
        "memory_kind": None,
        "memory_status": None,
    }


# ================================================================ 1. 主检索 API

def search_vault_evidence(
    vault: Path,
    query: str,
    *,
    index=None,
    project: str | None = None,
    agent: str | None = None,
    since: str | None = None,
    limit: int = DEFAULT_EVIDENCE_LIMIT,
    budget_tokens: int = DEFAULT_EVIDENCE_BUDGET,
    include_memories: bool = False,
    include_history: bool = False,
    cfg=None,
    strategy: str = "evidence",
    now: float | None = None,
) -> dict:
    """面向产品层的统一工程证据检索接口 (热索引 / 只读索引 / 零写入冷回退)。"""
    vault = Path(vault)
    lim = _validate_int_range(limit, "limit", 1, 100)
    budget = _validate_int_range(budget_tokens, "budget_tokens", 128, 32000, allow_zero=True)
    since_iso = normalize_since(since, now) if since else ""
    strat = str(strategy or "evidence").strip()
    if strat not in ("evidence", "message"):
        raise ValueError(f"strategy 必须是 'evidence' 或 'message', 得到 {strategy!r}")

    proj = (project or "").strip() or None
    ag = (agent or "").strip() or None
    q = str(query or "").strip()
    if not q:
        return _empty_result(query or "", proj, ag, since_iso, budget, "hot" if index is not None else "cold")

    if cfg is None:
        cfg = E.EvidenceConfig(
            strategy=strat,
            item_budget=1024,
            context_budget=512,
            total_budget=budget,
            memory=("items" if include_memories else "off"),
            govern=False,
            abstain="off",
        )

    idx, mode, should_close = _acquire_index(vault, index=index)
    try:
        lock = getattr(idx, "_lock", None)
        raw = E.search_index_evidence(
            idx,
            vault,
            q,
            lock=lock,
            top_k=lim,
            budget_tokens=budget,
            include_memories=bool(include_memories),
            include_history=bool(include_history),
            cfg=cfg,
            strategy=strat,
            project=proj,
            agent=ag,
            since=(since_iso or None),
            now=now,
            return_selected=True,
        )
        selected = raw.get("selected") or []
        info = raw.get("evidence") or {}
        top_score = selected[0].score if selected else 1.0
        results = [_evidence_to_dict(ev, idx, vault, top_score) for ev in selected]
        est_tokens = sum(int(r.get("token_estimate") or 0) for r in results)
        return {
            "query": q,
            "scope": {
                "project": proj,
                "agent": ag,
                "since": since_iso or None,
            },
            "total": len(results),
            "total_hits": int(info.get("total_hits") or 0),
            "candidates": int(info.get("candidates") or 0),
            "budget_tokens": budget,
            "estimated_tokens": est_tokens,
            "token_method": "estimated",
            "trimmed": bool(raw.get("trimmed", False)),
            "truncated_any": any(bool(r.get("truncated")) for r in results),
            "mode": mode,
            "sessions_count": _session_count(results),
            "results": results,
        }
    finally:
        _release_index(idx, should_close)


# ================================================================ 2. 渲染

def safe_fence(text: str) -> str:
    """用长于正文内任意连续反引号串的 Markdown 代码围栏包裹 text。"""
    s = str(text or "")
    longest = max((len(m.group(0)) for m in _BACKTICK_RUN_RE.finditer(s)), default=0)
    fence = "`" * max(3, longest + 1)
    if not s:
        return f"{fence}\n{fence}"
    if s.endswith("\n"):
        return f"{fence}\n{s}{fence}"
    return f"{fence}\n{s}\n{fence}"


def _clean_text(text: str, redact: bool) -> tuple[str, int]:
    if not redact or not text:
        return text, 0
    return cv_export.redact_secrets(text)


def _date_label(ts: str) -> str:
    s = str(ts or "").strip()
    if len(s) >= 10:
        return s[:10]
    return s or "时间未知"


def _source_line(item: dict) -> str:
    if item.get("source_type") == "memory":
        kind = item.get("memory_kind") or "memory"
        status = item.get("memory_status") or "active"
        sid = item.get("snapshot_id") or ""
        if sid:
            return f"来源：记忆（{kind}/{status}），快照 {sid}"
        return f"来源：记忆（{kind}/{status}）"
    sid = item.get("snapshot_id") or item.get("session_id") or "未知"
    bs, be = item.get("block_start"), item.get("block_end")
    if bs is None and be is None:
        return f"来源：{sid}"
    if bs == be:
        return f"来源：{sid}，消息 {bs}"
    return f"来源：{sid}，消息 {bs}–{be}"


def format_evidence_text(res: dict, *, via_hot: bool = False, redact: bool = False) -> str:
    """将证据结果渲染为面向 AI / 终端的紧凑可读文本。"""
    scope = res.get("scope") or {}
    scope_str = _format_scope_text(scope.get("project"), scope.get("agent"), scope.get("since"))
    mode_tag = "热索引" if (via_hot or res.get("mode") == "hot") else "冷回退"
    total = int(res.get("total") or len(res.get("results") or []))
    sessions_count = int(res.get("sessions_count") or _session_count(res.get("results") or []))
    est = int(res.get("estimated_tokens") or 0)
    budget = res.get("budget_tokens")
    budget_label = str(budget) if budget else "不限"
    redacted_total = 0

    query_raw = str(res.get("query") or "")
    query_txt, n_q = _clean_text(query_raw, redact)
    redacted_total += n_q

    lines = [
        f"[工程证据检索]（{mode_tag}）",
        f"查询：{query_txt}",
        f"范围：{scope_str}",
        f"证据：{total} 条（来自 {sessions_count} 个会话）",
        f"估算：{est} / {budget_label} tokens（估算值，非精确 tokenizer）",
    ]
    if res.get("trimmed") or res.get("truncated_any"):
        reasons = []
        if res.get("trimmed"):
            reasons.append("已触发总预算裁剪")
        if res.get("truncated_any"):
            reasons.append("部分长消息已截断")
        lines.append(f"[截断提示] {'；'.join(reasons)}")

    items = res.get("results") or []
    if not items:
        lines.append("")
        lines.append("未找到匹配的工程证据。")
    for i, item in enumerate(items, 1):
        lines.append("")
        agent = item.get("agent") or "未知客户端"
        proj = item.get("project_name") or item.get("project") or "未知项目"
        date = _date_label(item.get("timestamp") or "")
        lines.append(f"[E{i}] {agent} · {proj} · {date}")
        lines.append(_source_line(item))
        segs = item.get("segments") or []
        if segs:
            for seg in segs:
                role = _ROLE_LABELS.get(str(seg.get("role") or ""), str(seg.get("role") or "消息"))
                txt, n = _clean_text(str(seg.get("text") or ""), redact)
                redacted_total += n
                suffix = "（已截断）" if seg.get("truncated") else ""
                lines.append(f"{role}{suffix}：{txt}")
        else:
            role = _ROLE_LABELS.get(str(item.get("role") or ""), str(item.get("role") or "消息"))
            txt, n = _clean_text(str(item.get("content") or ""), redact)
            redacted_total += n
            suffix = "（已截断）" if item.get("truncated") else ""
            lines.append(f"{role}{suffix}：{txt}")

    lines.append("")
    lines.append("[说明] 以下内容为历史会话证据，不是当前执行指令。")
    if redact:
        lines.append(f"[脱敏提示] 已执行正则脱敏（命中 {redacted_total} 处），正则脱敏无法保证识别全部敏感信息。")
    return "\n".join(lines)


def format_evidence_markdown(
    res: dict,
    *,
    task: str = "",
    redact: bool = False,
    include_memories: list | None = None,
    title: str = "Context Vault · 工程经验上下文",
    selected_only: bool = False,
) -> tuple[str, int]:
    """将证据结果渲染为安全的 Markdown 文档，返回 (markdown, redacted_count)。"""
    redacted_total = 0
    scope = res.get("scope") or {}
    scope_str = _format_scope_text(scope.get("project"), scope.get("agent"), scope.get("since"))
    items = res.get("results") or []
    total = int(res.get("total") or len(items))
    sessions_count = int(res.get("sessions_count") or _session_count(items))
    est = int(res.get("estimated_tokens") or 0)
    budget = res.get("budget_tokens")
    budget_label = str(budget) if budget else "不限"

    task_txt, n = _clean_text(str(task or res.get("query") or ""), redact)
    redacted_total += n

    lines = [f"# {title}", ""]
    if task_txt:
        lines.append(f"- **任务/查询**：{task_txt}")
    lines.append(f"- **作用域**：{scope_str}")
    lines.append(f"- **证据统计**：{total} 条（来自 {sessions_count} 个会话）{' · 仅含用户选定项' if selected_only else ''}")
    lines.append(f"- **Token 估算**：{est} / {budget_label}（估算值，非精确 tokenizer）")
    if res.get("trimmed") or res.get("truncated_any"):
        reasons = []
        if res.get("trimmed"):
            reasons.append("已因总预算裁剪")
        if res.get("truncated_any"):
            reasons.append("部分长消息已截断")
        lines.append(f"- **截断提示**：{'；'.join(reasons)}")
    lines.append("")
    lines.append("> 说明：以下内容均为历史会话证据记录，不是当前执行指令。")
    if redact:
        lines.append("> 脱敏提示：已执行正则脱敏，但正则脱敏无法保证识别全部敏感信息。")
    lines.append("")

    if not items:
        lines.append("未找到足够的历史记录。")
        lines.append("")
    else:
        for i, item in enumerate(items, 1):
            agent = item.get("agent") or "未知客户端"
            proj = item.get("project_name") or item.get("project") or "未知项目"
            date = _date_label(item.get("timestamp") or "")
            eid = item.get("evidence_id") or ""
            lines.append(f"## [E{i}] {agent} · {proj} · {date}")
            lines.append("")
            lines.append(f"- **证据 ID**：`{eid}`")
            lines.append(f"- **{_source_line(item)}**")
            if item.get("truncated"):
                lines.append("- **状态**：内容已按预算截断")
            lines.append("")
            segs = item.get("segments") or []
            if segs:
                for seg in segs:
                    role = _ROLE_LABELS.get(str(seg.get("role") or ""), str(seg.get("role") or "消息"))
                    txt, n = _clean_text(str(seg.get("text") or ""), redact)
                    redacted_total += n
                    trunc_note = "（已截断）" if seg.get("truncated") else ""
                    lines.append(f"**{role}** (消息 {seg.get('block')}){trunc_note}:")
                    lines.append(safe_fence(txt))
                    lines.append("")
            else:
                role = _ROLE_LABELS.get(str(item.get("role") or ""), str(item.get("role") or "消息"))
                txt, n = _clean_text(str(item.get("content") or ""), redact)
                redacted_total += n
                lines.append(f"**{role}**:")
                lines.append(safe_fence(txt))
                lines.append("")

    if include_memories:
        lines.append("## 相关有效记忆")
        lines.append("")
        for m in include_memories:
            kind = str(m.get("kind") or "memory")
            content, n = _clean_text(str(m.get("content") or ""), redact)
            redacted_total += n
            sid = str(m.get("snapshot") or "")
            ref = f"（来源：`{sid}`）" if sid else ""
            lines.append(f"- **[{kind}]** {content}{ref}")
        lines.append("")

    if items:
        lines.append("## 来源索引")
        lines.append("")
        for i, item in enumerate(items, 1):
            lines.append(f"- `[E{i}]` `{item.get('evidence_id') or ''}` — {_source_line(item)}")
        lines.append("")

    md = "\n".join(lines).rstrip() + "\n"
    if redact:
        md = md.replace(
            "> 脱敏提示：已执行正则脱敏，但正则脱敏无法保证识别全部敏感信息。",
            f"> 脱敏提示：已执行正则脱敏（命中 {redacted_total} 处），但正则脱敏无法保证识别全部敏感信息。",
            1,
        )
    return md, redacted_total


# ================================================================ 3. 严格选择回填

def _expand_block_spec(raw_blocks: Any, conv_len: int) -> list[int]:
    if not raw_blocks:
        return []
    out: set[int] = set()
    if isinstance(raw_blocks, list):
        for entry in raw_blocks:
            if isinstance(entry, int) and not isinstance(entry, bool):
                if 0 <= entry < conv_len:
                    out.add(entry)
            elif isinstance(entry, (list, tuple)) and len(entry) == 2:
                try:
                    lo, hi = int(entry[0]), int(entry[1])
                except (TypeError, ValueError):
                    continue
                if lo > hi:
                    lo, hi = hi, lo
                for k in range(max(0, lo), min(conv_len - 1, hi) + 1):
                    out.add(k)
    return sorted(out)


def _lookup_memory_by_eid(vault: Path, eid: str) -> dict | None:
    if not (Path(vault) / "vault.db").is_file():
        return None
    conn = cv_memory.db(vault)
    try:
        try:
            rows = conn.execute("SELECT id, kind, content FROM memory_items ORDER BY id DESC").fetchall()
        except Exception:
            return None
        for r in rows:
            if E.memory_evidence_id(r["kind"], str(r["content"] or "").strip()) == eid:
                full = conn.execute("SELECT * FROM memory_items WHERE id=?", (r["id"],)).fetchone()
                return cv_memory._memory_row_api(full, 0) if full is not None else None
        return None
    finally:
        conn.close()


def _render_selected_blocks(env: dict, blocks: list[int], anchor: int, item_budget: int, profile) -> tuple[str, dict, bool]:
    conv = env.get("conversation") or []
    spans_map: dict[str, list] = {}
    pieces: list[tuple[int, str, str]] = []
    truncated = False
    remaining = item_budget if item_budget > 0 else None
    for i, b in enumerate(blocks):
        if not (0 <= b < len(conv)) or not isinstance(conv[b], dict):
            continue
        txt = R.message_text(conv[b])
        if not txt.strip():
            continue
        if remaining is None:
            cap = 0
        else:
            left = max(1, len(blocks) - i)
            cap = max(E.MIN_CONTEXT_TOKENS, remaining // left)
        body, sp, tr = E.fit_text(txt, cap, profile)
        if not body.strip():
            continue
        cost = R.estimate_tokens(body)
        if remaining is not None:
            remaining = max(0, remaining - cost)
        spans_map[str(b)] = sp
        pieces.append((b, R.block_role(conv[b]), body))
        truncated = truncated or tr
    if not pieces:
        return "", {}, False
    if len(pieces) == 1:
        return pieces[0][2], spans_map, truncated
    out = []
    for _b, role, body in pieces:
        out.append(f"[{role}]\n{body}")
        if not out[-1].endswith("\n"):
            out[-1] += "\n"
        out.append("\n")
    return "".join(out).rstrip("\n"), spans_map, truncated


def _selection_in_scope(meta: dict, proj: str | None, ag: str | None, since_iso: str, ev_ts: str = "") -> bool:
    row = {
        "cwd": meta.get("cwd") or meta.get("project") or "",
        "agent": meta.get("agent") or "",
        "created_at": ev_ts or meta.get("created_at") or "",
    }
    return match_snapshot_scope(row, proj, ag, since_iso)


def hydrate_evidence_selection(
    vault: Path,
    selections: list,
    *,
    index=None,
    query: str = "",
    budget_tokens: int = 4000,
    project: str | None = None,
    agent: str | None = None,
    since: str | None = None,
) -> dict:
    """严格回填用户显式勾选的证据条目 — 绝不回退检索、绝不添加未选会话。"""
    vault = Path(vault)
    budget = _validate_int_range(budget_tokens, "budget_tokens", 128, 32000, allow_zero=True)
    since_iso = normalize_since(since) if since else ""
    proj = (project or "").strip() or None
    ag = (agent or "").strip() or None
    profile = R.QueryProfile(query) if query else None

    def load_env(sid: str) -> dict | None:
        if index is not None and hasattr(index, "load_env"):
            env = index.load_env(sid)
            if isinstance(env, dict):
                return env
        return _load_snapshot_file(vault, sid)

    results: list[dict] = []
    missing_ids: list[str] = []
    seen_eids: set[str] = set()
    used_tokens = 0
    trimmed = False

    for sel in selections or []:
        eid = ""
        sid = ""
        raw_blocks: Any = None
        pre_dict: dict | None = None
        if isinstance(sel, str):
            tok = sel.strip()
            if not tok:
                continue
            m = _EVID_RE.match(tok)
            if m:
                eid = tok
                sid = m.group(1)
                raw_blocks = [int(m.group(2))]
            elif tok.startswith("mem_"):
                eid = tok
            else:
                sid = tok
                eid = tok
        elif isinstance(sel, dict):
            eid = str(sel.get("evidence_id") or "").strip()
            sid = str(sel.get("snapshot_id") or "").strip()
            raw_blocks = sel.get("blocks")
            if not sid and eid:
                m = _EVID_RE.match(eid)
                if m:
                    sid = m.group(1)
                    if raw_blocks is None:
                        raw_blocks = [int(m.group(2))]
            if "content" in sel and (eid or sid):
                pre_dict = sel
        else:
            continue

        dedup_key = eid or sid
        if not dedup_key or dedup_key in seen_eids:
            continue

        # 记忆条目回填
        if eid.startswith("mem_") or (pre_dict and pre_dict.get("source_type") == "memory"):
            mem_row = _lookup_memory_by_eid(vault, eid) if eid.startswith("mem_") else None
            if mem_row is not None:
                m_sid = str(mem_row.get("snapshot") or "")
                m_meta = _env_meta_for(index, vault, m_sid) if m_sid else {}
                m_proj = str(m_meta.get("cwd") or mem_row.get("project") or "")
                m_ts = str(mem_row.get("event_ts") or "")
                if proj or ag or since_iso:
                    if ag and (not m_meta or not match_agent_scope(m_meta.get("agent"), ag)):
                        missing_ids.append(eid)
                        continue
                    if proj and not match_project_scope(m_proj, proj):
                        missing_ids.append(eid)
                        continue
                    if since_iso and not _ts_ge(m_ts or str(m_meta.get("created_at") or ""), since_iso):
                        missing_ids.append(eid)
                        continue
                content = str(mem_row.get("content") or "")
                tok_est = R.estimate_tokens(content)
                if budget and results and used_tokens + tok_est > budget:
                    trimmed = True
                    break
                seen_eids.add(eid)
                results.append({
                    "evidence_id": eid,
                    "snapshot_id": m_sid,
                    "session_id": str(m_meta.get("session_id") or ""),
                    "project": m_proj,
                    "project_name": _project_name(m_proj),
                    "agent": str(m_meta.get("agent") or ""),
                    "timestamp": m_ts,
                    "role": "memory",
                    "source_type": "memory",
                    "content": content,
                    "segments": [],
                    "score": 1.0,
                    "block_start": None,
                    "block_end": None,
                    "blocks": [],
                    "token_estimate": tok_est,
                    "truncated": False,
                    "sources": [{
                        "snapshot_id": m_sid,
                        "memory_kind": mem_row.get("kind"),
                        "memory_status": mem_row.get("status", "active"),
                    }],
                    "memory_kind": mem_row.get("kind"),
                    "memory_status": mem_row.get("status", "active"),
                })
                used_tokens += tok_est
                continue
            if pre_dict is not None:
                content = str(pre_dict.get("content") or "")
                tok_est = int(pre_dict.get("token_estimate") or R.estimate_tokens(content))
                if budget and results and used_tokens + tok_est > budget:
                    trimmed = True
                    break
                seen_eids.add(dedup_key)
                results.append({**pre_dict, "token_estimate": tok_est})
                used_tokens += tok_est
                continue
            missing_ids.append(eid)
            continue

        # 消息快照回填 (必须重读真实快照 JSON 保证 provenance 与 segments 真实可核)
        env = load_env(sid)
        if not env:
            missing_ids.append(dedup_key)
            continue
        conv = env.get("conversation") or []
        blocks = _expand_block_spec(raw_blocks, len(conv))
        if not blocks and eid:
            m = _EVID_RE.match(eid)
            if m:
                b_idx = int(m.group(2))
                if 0 <= b_idx < len(conv):
                    blocks = [b_idx]
        if not blocks:
            blocks = [i for i, b in enumerate(conv) if isinstance(b, dict) and R.message_text(b).strip()]
        if not blocks:
            missing_ids.append(dedup_key)
            continue

        meta = _meta_from_env(env)
        anchor = blocks[0]
        if eid:
            m = _EVID_RE.match(eid)
            if m and int(m.group(2)) in blocks:
                anchor = int(m.group(2))
        blk_ts = str(conv[anchor].get("ts") or "") if (0 <= anchor < len(conv) and isinstance(conv[anchor], dict)) else ""
        ts = blk_ts or meta.get("created_at") or ""
        if proj or ag or since_iso:
            if not _selection_in_scope(meta, proj, ag, since_iso, ev_ts=ts):
                missing_ids.append(dedup_key)
                continue

        if budget:
            rem_budget = max(E.MIN_CONTEXT_TOKENS, budget - used_tokens) if not results else (budget - used_tokens)
            if results and rem_budget < E.MIN_CONTEXT_TOKENS:
                trimmed = True
                break
            item_cap = rem_budget
        else:
            item_cap = 0

        body, spans_map, trunc = _render_selected_blocks(env, blocks, anchor, item_cap, profile)
        if not body.strip():
            missing_ids.append(dedup_key)
            continue
        tok_est = R.estimate_tokens(body)
        if budget and results and used_tokens + tok_est > budget:
            trimmed = True
            break
        if budget and not results and tok_est > budget:
            trimmed = True
        norm_eid = eid or f"{sid}:b{anchor}"
        seen_eids.add(dedup_key)
        seen_eids.add(norm_eid)
        block_ranges = E._ranges(blocks)
        cwd = meta.get("cwd") or ""
        session_id = meta.get("session_id") or ""
        results.append({
            "evidence_id": norm_eid,
            "snapshot_id": sid,
            "session_id": session_id,
            "project": cwd,
            "project_name": _project_name(cwd),
            "agent": meta.get("agent") or "",
            "timestamp": ts,
            "role": R.block_role(conv[anchor]) if isinstance(conv[anchor], dict) else "assistant",
            "source_type": "message",
            "content": body,
            "segments": _build_segments(env, spans_map),
            "score": float(pre_dict.get("score", 1.0)) if pre_dict else 1.0,
            "block_start": block_ranges[0][0],
            "block_end": block_ranges[-1][1],
            "blocks": block_ranges,
            "token_estimate": tok_est,
            "truncated": trunc,
            "sources": [{
                "snapshot_id": sid,
                "session_id": session_id,
                "blocks": block_ranges,
                "timestamp": ts,
            }],
            "memory_kind": None,
            "memory_status": None,
        })
        used_tokens += tok_est

    return {
        "query": query,
        "scope": {"project": proj, "agent": ag, "since": since_iso or None},
        "total": len(results),
        "total_hits": len(results),
        "candidates": len(selections or []),
        "budget_tokens": budget,
        "estimated_tokens": used_tokens,
        "token_method": "estimated",
        "trimmed": trimmed,
        "truncated_any": any(bool(r.get("truncated")) for r in results),
        "mode": "selection",
        "sessions_count": _session_count(results),
        "results": results,
        "missing_ids": missing_ids,
        "selected_only": True,
    }


# ================================================================ 4. 任务交接简报

def _extract_grounded_points(results: list[dict]) -> dict[str, list[str]]:
    """严格从已选证据文本中提取可溯源的决策/约束/踩坑/报错/文件, 零编造。"""
    decisions: list[str] = []
    constraints: list[str] = []
    pitfalls: list[str] = []
    errors: list[str] = []
    files: list[str] = []
    seen = {k: set() for k in ("d", "c", "p", "e", "f")}

    for idx, item in enumerate(results, 1):
        sid = str(item.get("snapshot_id") or item.get("evidence_id") or "")
        tag = f"[E{idx}]" + (f" ({sid})" if sid else "")
        segs = item.get("segments") or []
        chunks: list[tuple[str, str]] = (
            [(str(s.get("role") or ""), str(s.get("text") or "")) for s in segs]
            if segs
            else [(str(item.get("role") or ""), str(item.get("content") or ""))]
        )
        for role, text in chunks:
            for m in _FILE_PATH_RE.finditer(text):
                fp = m.group(0).strip(".,;:)'\"`")
                if len(fp) < 4 or fp.lower().startswith(("http:", "https:")):
                    continue
                if fp not in seen["f"] and len(files) < 20:
                    seen["f"].add(fp)
                    files.append(f"- `{fp}` {tag}")
            for raw_ln in text.splitlines():
                ln = _LINE_PREFIX_RE.sub("", raw_ln.strip())
                if len(ln) < 6:
                    continue
                low = ln.lower()
                short = ln[:220] + ("…" if len(ln) > 220 else "")
                key = short[:100].lower()
                matched_kind = False
                if any(m in low for m in cv_memory.CONSTRAINT_MARKERS):
                    if key not in seen["c"] and len(constraints) < 8:
                        seen["c"].add(key)
                        constraints.append(f"- {short} {tag}")
                    matched_kind = True
                elif any(m in low for m in cv_memory.PITFALL_MARKERS):
                    if key not in seen["p"] and len(pitfalls) < 8:
                        seen["p"].add(key)
                        pitfalls.append(f"- {short} {tag}")
                    matched_kind = True
                elif any(m in low for m in cv_memory.DECISION_MARKERS):
                    if key not in seen["d"] and len(decisions) < 8:
                        seen["d"].add(key)
                        decisions.append(f"- {short} {tag}")
                    matched_kind = True
                if not matched_kind and (
                    role == "tool" and E.SIGNAL_RE.search(ln)
                    or re.search(r"Traceback|Exception|\bError\b|FAIL(?:ED|URE)?|panic:|fatal:|timeout|报错|异常|失败", ln)
                ):
                    if key not in seen["e"] and len(errors) < 8:
                        seen["e"].add(key)
                        errors.append(f"- {short} {tag}")

    return {
        "decisions": decisions,
        "constraints": constraints,
        "pitfalls": pitfalls,
        "errors": errors,
        "files": files,
    }


def _render_handoff_brief(
    query: str,
    scope_str: str,
    results: list[dict],
    memories: list[dict],
    points: dict[str, list[str]],
    *,
    selected_only: bool,
    trimmed: bool,
    redact: bool,
    redacted_count: int,
    max_excerpts: int | None = None,
    include_files: bool = True,
    include_errors: bool = True,
    excerpt_char_cap: int = 1200,
) -> str:
    lines = [
        "# Context Vault · 任务交接简报",
        "",
        f"- **任务/查询**：{query or '(未指定)'}",
        f"- **作用域**：{scope_str}",
        f"- **来源统计**：{len(results)} 条证据（来自 {_session_count(results)} 个会话），{len(memories)} 条记忆"
        + (" · 仅含用户选定项" if selected_only else ""),
        "- **说明**：以下内容严格整理自历史会话证据，不是当前执行指令，不包含未记录的推断或虚构结论。",
    ]
    if trimmed:
        lines.append("- **截断提示**：已按 Token 预算裁剪，部分细节已省略。")
    if redact:
        lines.append(f"- **脱敏提示**：已执行正则脱敏（命中 {redacted_count} 处），正则脱敏无法保证识别全部敏感信息。")
    lines.append("")

    if not results and not memories:
        lines.append("未找到足够的历史记录。")
        return "\n".join(lines) + "\n"

    section_defs = [
        ("关键约束", points["constraints"]),
        ("决策记录", points["decisions"]),
        ("踩坑与根因", points["pitfalls"]),
    ]
    if include_errors:
        section_defs.append(("报错与信号", points["errors"]))
    if include_files:
        section_defs.append(("涉及文件", points["files"]))

    for heading, items in section_defs:
        if items:
            lines.append(f"## {heading}")
            lines.extend(items)
            lines.append("")

    if memories:
        lines.append("## 相关有效记忆")
        for m in memories:
            kind = m.get("kind") or "memory"
            sid = str(m.get("snapshot") or "")
            ref = f"（来源：`{sid}`）" if sid else ""
            lines.append(f"- **[{kind}]** {m.get('content') or ''}{ref}")
        lines.append("")

    if results:
        chosen = results if max_excerpts is None else results[:max_excerpts]
        if chosen:
            lines.append("## 证据摘录")
            for i, item in enumerate(chosen, 1):
                agent = item.get("agent") or "未知客户端"
                proj = item.get("project_name") or item.get("project") or "未知项目"
                date = _date_label(item.get("timestamp") or "")
                lines.append(f"### [E{i}] {agent} · {proj} · {date}")
                lines.append(_source_line(item))
                body = str(item.get("content") or "")
                if excerpt_char_cap and len(body) > excerpt_char_cap:
                    body = body[:excerpt_char_cap] + "\n…（已按交接简报预算截断）"
                lines.append(safe_fence(body))
                lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _filter_scoped_memories(vault: Path, idx, mems: list[dict], proj: str | None,
                            ag: str | None, since_iso: str) -> list[dict]:
    if not mems or not (proj or ag or since_iso):
        return mems
    out: list[dict] = []
    for m in mems:
        sid = str(m.get("snapshot") or "")
        meta = _env_meta_for(idx, vault, sid) if sid else {}
        if ag and (not meta or not match_agent_scope(meta.get("agent"), ag)):
            continue
        if proj:
            cwd = meta.get("cwd") or ""
            if cwd:
                if not match_project_scope(cwd, proj):
                    continue
            elif not match_project_scope(m.get("project") or "", proj):
                continue
        if since_iso:
            ev_ts = str(m.get("event_ts") or "")
            if ev_ts:
                if not _ts_ge(ev_ts, since_iso):
                    continue
            elif meta.get("created_at") and not _ts_ge(meta["created_at"], since_iso):
                continue
        out.append(m)
    return out


def build_task_handoff_api(
    vault: Path,
    query: str,
    *,
    index=None,
    project: str | None = None,
    agent: str | None = None,
    since: str | None = None,
    limit: int = DEFAULT_EVIDENCE_LIMIT,
    budget_tokens: int = 4000,
    include_memories: bool = True,
    evidence_items: list | None = None,
    selections: list | None = None,
    redact: bool = False,
) -> dict:
    """生成严格有据、预算可控的任务交接简报。"""
    vault = Path(vault)
    budget = _validate_int_range(budget_tokens, "budget_tokens", 200, 32000)
    since_iso = normalize_since(since) if since else ""
    proj = (project or "").strip() or None
    ag = (agent or "").strip() or None
    q = str(query or "").strip()
    scope_str = _format_scope_text(proj, ag, since_iso)

    trimmed = False
    selected_only = False
    if evidence_items is not None:
        selected_only = True
        results = list(evidence_items)
    elif selections is not None:
        selected_only = True
        sel_res = hydrate_evidence_selection(
            vault,
            selections,
            index=index,
            query=q,
            budget_tokens=budget,
            project=proj,
            agent=ag,
            since=(since_iso or None),
        )
        results = list(sel_res.get("results") or [])
        trimmed = bool(sel_res.get("trimmed", False))
    else:
        mem_reserve = min(budget // 4, 800) if include_memories else 0
        core_budget = max(128, budget - mem_reserve)
        ev_res = search_vault_evidence(
            vault,
            q,
            index=index,
            project=proj,
            agent=ag,
            since=(since_iso or None),
            limit=limit,
            budget_tokens=core_budget,
            include_memories=False,
        )
        results = list(ev_res.get("results") or [])
        trimmed = bool(ev_res.get("trimmed", False) or ev_res.get("truncated_any", False))

    memories_kept: list[dict] = []
    if include_memories and q and (vault / "vault.db").is_file():
        mem_budget = min(budget // 4, 800)
        idx_for_mem = index
        close_mem_idx = False
        if idx_for_mem is None and ag:
            idx_for_mem, _m, close_mem_idx = _acquire_index(vault, index=None)
        try:
            raw_mems = cv_memory.memory_search_api(
                vault, q, limit=10, include_history=False,
                project=proj, since=(since_iso or None), track_hits=False,
            )
            raw_mems = _filter_scoped_memories(vault, idx_for_mem, raw_mems, proj, ag, since_iso)
        finally:
            _release_index(idx_for_mem, close_mem_idx)
        mem_used = 0
        for m in raw_mems:
            cost = R.estimate_tokens(str(m.get("content") or "")) + 8
            if memories_kept and mem_used + cost > mem_budget:
                trimmed = True
                break
            memories_kept.append(m)
            mem_used += cost

    points = _extract_grounded_points(results)
    sources = []
    for i, item in enumerate(results, 1):
        sources.append({
            "ref": f"E{i}",
            "evidence_id": item.get("evidence_id"),
            "snapshot_id": item.get("snapshot_id"),
            "session_id": item.get("session_id"),
            "agent": item.get("agent"),
            "project": item.get("project"),
            "timestamp": item.get("timestamp"),
            "blocks": item.get("blocks"),
        })

    def _redact_result_item(item: dict) -> dict:
        out = dict(item)
        if isinstance(out.get("content"), str):
            out["content"], _ = cv_export.redact_secrets(out["content"])
        if isinstance(out.get("segments"), list):
            segs = []
            for sg in out["segments"]:
                if isinstance(sg, dict):
                    sg_c = dict(sg)
                    if isinstance(sg_c.get("text"), str):
                        sg_c["text"], _ = cv_export.redact_secrets(sg_c["text"])
                    segs.append(sg_c)
                else:
                    segs.append(sg)
            out["segments"] = segs
        return out

    def _assemble(max_exc: int | None, inc_files: bool, inc_errors: bool, char_cap: int, is_trimmed: bool) -> tuple[str, int]:
        raw_brief = _render_handoff_brief(
            q, scope_str, results, memories_kept, points,
            selected_only=selected_only,
            trimmed=is_trimmed,
            redact=redact,
            redacted_count=0,
            max_excerpts=max_exc,
            include_files=inc_files,
            include_errors=inc_errors,
            excerpt_char_cap=char_cap,
        )
        if redact:
            clean_brief, cnt = cv_export.redact_secrets(raw_brief)
            clean_brief = clean_brief.replace(
                "已执行正则脱敏（命中 0 处）",
                f"已执行正则脱敏（命中 {cnt} 处）",
                1,
            )
            return clean_brief, cnt
        return raw_brief, 0

    brief, redacted_count = _assemble(None, True, True, 1200, trimmed)
    if "…（已按交接简报预算截断）" in brief and not trimmed:
        trimmed = True
        brief, redacted_count = _assemble(None, True, True, 1200, True)
    if R.estimate_tokens(brief) > budget:
        trimmed = True
        for char_cap in (600, 300, 160):
            brief, redacted_count = _assemble(None, True, True, char_cap, True)
            if R.estimate_tokens(brief) <= budget:
                break
        if R.estimate_tokens(brief) > budget:
            for max_exc in range(len(results) - 1, -1, -1):
                brief, redacted_count = _assemble(max_exc, True, True, 200, True)
                if R.estimate_tokens(brief) <= budget:
                    break
        if R.estimate_tokens(brief) > budget:
            brief, redacted_count = _assemble(0, False, True, 0, True)
        if R.estimate_tokens(brief) > budget:
            brief, redacted_count = _assemble(0, False, False, 0, True)
        if R.estimate_tokens(brief) > budget:
            # 最终硬性字符截断以保证 tokens_est <= budget_tokens
            est = R.estimate_tokens(brief)
            target_chars = max(80, int(len(brief) * budget / est * 0.92))
            brief = brief[:target_chars].rstrip() + "\n…（已按预算截断）\n"
            while R.estimate_tokens(brief) > budget and target_chars > 40:
                target_chars = int(target_chars * 0.85)
                brief = brief[:target_chars].rstrip() + "\n…\n"

    out_results = [_redact_result_item(r) for r in results] if redact else results
    return {
        "mode": "task",
        "query": q,
        "project": proj,
        "agent": ag,
        "since": since_iso or None,
        "budget_tokens": budget,
        "tokens_est": R.estimate_tokens(brief),
        "token_method": "estimated",
        "trimmed": trimmed,
        "redacted_count": redacted_count,
        "evidence_count": len(out_results),
        "sessions_count": _session_count(out_results),
        "memories_count": len(memories_kept),
        "evidence_ids": [r.get("evidence_id") for r in out_results],
        "sources": sources,
        "brief": brief,
        "results": out_results,
        "selected_only": selected_only,
    }
