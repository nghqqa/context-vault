"""Skill 上下文预算红线排行、Top 重型项、同领域重叠检测与僵尸 Skill 真实调用率审计 (纯 Python 3.9+ stdlib)。

依赖方向严格无环: cv_skills_core <- cv_skills_ops <- cv_skills_store <- cv_skills_audit <- cv_skills。
工程护栏:
1. budget_report_api 绝不扫描 vault/snapshots/，保持首屏与 /skills/budget 高速响应;
2. scan_skill_usage 对快照文件先做 1MB 分块字节预筛 (未出现 SKILL.md / skill 标记直接跳过 json.loads),
   超过 32MB 的超大快照走流式正则提取，严禁无上限整份 json.loads;
3. 文件读取与解析完全在 SQLite 锁外完成，仅每批 (batch_limit) 短事务批量落库 (busy_timeout=5000);
4. start_usage_scan_async 为进程内按 Vault 单飞防重入，供 POST /skills/audit/scan 与 _warm_async 共用。
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
import re
import sqlite3
import threading

from cv_core import cv_mod as _cv
from cv_rank import tokenize as _tokenize
import cv_skills_store as _store

AUDIT_SCOPE_NOTE = "统计口径：基于 Vault 已入库快照"
_MAX_FULL_JSON_BYTES = 32 * 1024 * 1024
_PREFILTER_CHUNK_BYTES = 1024 * 1024
_PREFILTER_OVERLAP_BYTES = 256
_STREAM_OVERLAP_BYTES = 512
_NOISE_FANOUT_LIMIT = 8
_DEFAULT_BATCH_LIMIT = 40
_DEFAULT_LOOKBACK_DAYS = 90

_USAGE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS skill_usage_events(
  snapshot_id TEXT, agent TEXT, occurred_at TEXT, slug TEXT,
  signal TEXT, confidence REAL,
  PRIMARY KEY(snapshot_id, slug, signal));
CREATE INDEX IF NOT EXISTS idx_skill_usage_slug_ts ON skill_usage_events(slug, occurred_at);
CREATE TABLE IF NOT EXISTS skill_usage_state(
  snapshot_id TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER,
  is_noise INTEGER, noise_reason TEXT, distinct_skills INTEGER, scanned_at TEXT);
"""

_OVERLAP_STOPWORDS = frozenset({
    "the", "and", "for", "with", "use", "when", "this", "that", "from", "your",
    "into", "skill", "skills", "user", "asks", "used", "using", "support",
    "help", "tool", "tools", "file", "files", "run", "also", "all", "any",
    "can", "will", "not", "are", "you", "its", "via", "new", "more", "most",
    "how", "what", "which", "based", "make", "work", "create", "build", "check",
    "使用", "用于", "支持", "帮助", "用户", "技能", "时候", "以及", "或者",
    "可以", "通过", "进行", "一个", "基于", "生成", "处理", "相关", "需要",
    "要求", "包含", "提供", "自动", "执行", "默认", "当前", "是否", "如何",
})

_SKILL_TOOL_NAMES = frozenset({"skill", "use_skill", "load_skill", "skill_mcp"})
_READ_TOOL_NAMES = frozenset({"read_file", "read", "view_file", "open_file"})
_EXEC_TOOL_NAMES = frozenset({"exec", "bash", "run_command", "shell", "powershell", "cmd"})
_SYSTEM_SLASH_CMDS = frozenset({
    "compact", "help", "clear", "plan", "status", "model", "exit", "quit", "init",
    "config", "mcp", "cost", "resume", "login", "logout", "diff", "review", "bug",
    "doctor", "teamwork", "goal", "boost", "schedule", "browser", "learn", "grill-me",
    "plugin", "theme", "automation",
})
_NOISE_META_KEYWORDS = (
    "skillctl", "skills_manifest", "skills_store", "cv_skills", "迁移 skill",
    "skill 体检", "audit skill", "skill 资产库", "zombie skill", "skill 工作台",
    "skills-audit",
)

_SKILL_MARKER_RE = re.compile(rb"skill(?:\.md)?|use_skill|load_skill|skill_mcp", re.I)
_SKILL_MD_PATH_RE = re.compile(
    r"(?:skills|plugins)[/\\](?:[^/\\\"\'\r\n]+[/\\])*?([A-Za-z0-9._-]+)[/\\]SKILL\.md",
    re.I,
)
_SKILL_MD_BYTES_RE = re.compile(
    rb"(?:skills|plugins)(?:[/\\]+)(?:[^/\\\"\'\r\n]+(?:[/\\]+))*?([A-Za-z0-9._-]+)(?:[/\\]+)SKILL\.md",
    re.I,
)
_TOOL_SKILL_BYTES_RE = re.compile(
    rb'"name"\s*:\s*"(?:skill|use_skill|load_skill|skill_mcp)"[\s\S]{0,400}?"(?:skill_name|skill|name)"\s*:\s*"([A-Za-z0-9._-]+)"',
    re.I,
)
_EXEC_WHOLE_NOISE_RE = re.compile(
    r"git\s+ls-remote|skillctl|skills_manifest|cv_skills|_backups|skills_store",
    re.I,
)
_EXEC_SEG_NOISE_RE = re.compile(
    r"(?<![\\/_A-Za-z0-9-])(?:copy-item|remove-item|move-item|cp|mv|rm|mkdir|rmdir|mklink|stat|ls|dir|findstr|select-string|get-childitem|rg|grep)(?=\s|$)|junction|ln\s+-s",
    re.I,
)
_EXEC_SPLIT_RE = re.compile(r"[;\r\n]+|&&|\|\|")
_SLASH_LINE_RE = re.compile(r"^\s*/([A-Za-z0-9._-]+)(?=\s|$)")

_SCAN_LOCK = threading.Lock()
_SCAN_STATES: dict[str, dict] = {}


def _vault_key(vault: Path) -> str:
    return os.path.normcase(os.path.abspath(str(Path(vault))))


def _meaningful_terms(row: dict) -> set[str]:
    # 优先基于 description 计算同领域重合度，避免不同 slug 的 kebab/复合词项人为稀释 Jaccard
    desc = str(row.get("description") or "").strip()
    text = desc if desc else f"{row.get('slug') or ''} {row.get('raw_name') or ''}"
    out: set[str] = set()
    for tok in _tokenize(text, code_aware=False):
        tl = tok.lower()
        if len(tl) < 2 or tl in _OVERLAP_STOPWORDS or tl.isdigit():
            continue
        out.add(tl)
    return out


def _warning_text(agent: str, budget: dict) -> str:
    level = str(budget.get("level") or "ok")
    if level == "ok":
        return ""
    unit = str(budget.get("unit") or "tokens")
    val = int(budget.get("value") or 0)
    limit = int(budget.get("limit") or 0)
    pct = float(budget.get("pct") or 0.0)
    unit_lbl = "字符" if unit == "chars" else "tokens"
    if agent == "claude":
        prefix = "已达到/超过" if level == "over" else "接近"
        return f"{prefix} ~{limit:,} 字符上限（当前 {val:,} 字符，{pct:.1f}%），即将触发隐性截断丢弃（claude-code#13099）"
    if agent == "codex":
        prefix = "已达到/超过" if level == "over" else "接近"
        return f"{prefix} ~{limit:,} 字符上限（当前 {val:,} 字符，{pct:.1f}%），接近默认元数据预算上限"
    prefix = "已达到/超过" if level == "over" else "接近"
    return f"{prefix} {limit:,} {unit_lbl} 红线（当前 {val:,} {unit_lbl}，{pct:.1f}%），建议精简或归档低频重型 Skill"


def _detect_overlaps(
    rows: list[dict],
    term_map: dict[str, set[str]],
    *,
    threshold: float = 0.45,
    max_pairs: int = 30,
) -> list[dict]:
    th = max(0.1, min(1.0, float(threshold)))
    candidates = [r for r in rows if len(term_map.get(r["slug"], ())) >= 2]
    pairs: list[dict] = []
    n = len(candidates)
    for i in range(n):
        ra = candidates[i]
        ta = term_map[ra["slug"]]
        for j in range(i + 1, n):
            rb = candidates[j]
            tb = term_map[rb["slug"]]
            inter = ta & tb
            if len(inter) < 2:
                continue
            union_len = len(ta | tb)
            if union_len <= 0:
                continue
            score = len(inter) / union_len
            if score < th:
                continue
            pairs.append({
                "a": ra["slug"],
                "b": rb["slug"],
                "score": round(score, 3),
                "shared_terms": sorted(inter)[:8],
                "a_tokens": int(ra.get("prompt_tokens") or 0),
                "b_tokens": int(rb.get("prompt_tokens") or 0),
                "a_chars": int(ra.get("prompt_chars") or 0),
                "b_chars": int(rb.get("prompt_chars") or 0),
                "a_status": str(ra.get("status") or ""),
                "b_status": str(rb.get("status") or ""),
            })
    pairs.sort(key=lambda p: (-p["score"], -(p["a_tokens"] + p["b_tokens"]), p["a"], p["b"]))
    return pairs[:max(1, int(max_pairs))]


def budget_report_api(
    vault: Path,
    *,
    refresh: bool = False,
    top_n: int = 10,
    overlap_threshold: float = 0.45,
    matrix: dict | None = None,
) -> dict:
    """按 Harness 输出上下文预算红线排行、Top 重型 Skill 与同领域描述重叠项 (零快照扫描)。"""
    mx = matrix if matrix is not None else _store.build_skill_matrix_api(
        Path(vault),
        include_unmanaged=True,
        include_archived=True,
        refresh=refresh,
    )
    rows = list(mx.get("rows") or [])
    non_archived = [r for r in rows if r.get("status") != "archived"]
    term_map = {r["slug"]: _meaningful_terms(r) for r in non_archived}
    limit_top = max(1, min(50, int(top_n)))

    harnesses_out: list[dict] = []
    over_count = 0
    warn_count = 0
    total_installed_copies = 0
    total_baseline_tokens = 0
    total_baseline_chars = 0

    for h in mx.get("harnesses") or []:
        ag = str(h.get("agent") or "")
        budget = dict(h.get("budget") or {})
        unit = str(budget.get("unit") or "tokens")
        val = int(budget.get("value") or 0)
        limit = int(budget.get("limit") or 0)
        level = str(budget.get("level") or "ok")
        if level == "over":
            over_count += 1
        elif level == "warn":
            warn_count += 1
        total_installed_copies += int(h.get("installed_count") or 0)
        total_baseline_tokens += int(h.get("prompt_tokens") or 0)
        total_baseline_chars += int(h.get("prompt_chars") or 0)

        installed_rows = [r for r in rows if (r.get("cells") or {}).get(ag, {}).get("exists")]
        heavy_list: list[dict] = []
        for r in installed_rows:
            cell = r["cells"][ag]
            p_chars = int(cell.get("prompt_chars") or 0)
            p_toks = int(cell.get("prompt_tokens") or 0)
            mval = p_chars if unit == "chars" else p_toks
            heavy_list.append({
                "slug": r["slug"],
                "status": str(r.get("status") or ""),
                "in_vault": bool(r.get("in_vault")),
                "is_link": bool(cell.get("is_link")),
                "state": str(cell.get("state") or ""),
                "prompt_chars": p_chars,
                "prompt_tokens": p_toks,
                "metric_value": mval,
                "unit": unit,
                "share_pct": round((mval / val) * 100.0, 1) if val > 0 else 0.0,
            })
        heavy_list.sort(key=lambda x: (-x["metric_value"], x["slug"].lower()))
        h_overlaps = _detect_overlaps(
            [r for r in installed_rows if r.get("status") != "archived"],
            term_map,
            threshold=overlap_threshold,
            max_pairs=15,
        )
        harnesses_out.append({
            "agent": ag,
            "dest_root": str(h.get("dest_root") or ""),
            "exists": bool(h.get("exists")),
            "app_detected": bool(h.get("app_detected")),
            "mcp_connected": bool(h.get("mcp_connected")),
            "installed_count": int(h.get("installed_count") or 0),
            "enabled_count": int(h.get("enabled_count") or 0),
            "drift_count": int(h.get("drift_count") or 0),
            "symlink_count": int(h.get("symlink_count") or 0),
            "budget": {
                **budget,
                "headroom": max(0, limit - val) if limit > 0 else 0,
                "over_by": max(0, val - limit) if limit > 0 else 0,
                "warning_msg": _warning_text(ag, budget),
            },
            "top_heavy": heavy_list[:limit_top],
            "overlaps": h_overlaps,
        })

    harnesses_out.sort(key=lambda x: (-float(x["budget"].get("pct") or 0.0), -x["installed_count"], x["agent"]))
    global_overlaps = _detect_overlaps(non_archived, term_map, threshold=overlap_threshold, max_pairs=30)

    c = mx.get("counts") or {}
    return {
        "updated_at": str(mx.get("updated_at") or ""),
        "manifest_exists": bool(mx.get("manifest_exists")),
        "top_n": limit_top,
        "overlap_threshold": round(float(overlap_threshold), 3),
        "harnesses": harnesses_out,
        "overlaps": global_overlaps,
        "summary": {
            "total_skills": int(c.get("total") or len(rows)),
            "active": int(c.get("active") or 0),
            "archived": int(c.get("archived") or 0),
            "unmanaged": int(c.get("unmanaged") or 0),
            "drift": int(c.get("drift") or 0),
            "symlinks": int(c.get("symlinks") or 0),
            "over_count": over_count,
            "warn_count": warn_count,
            "overlap_pairs": len(global_overlaps),
            "total_installed_copies": total_installed_copies,
            "total_baseline_tokens": total_baseline_tokens,
            "total_baseline_chars": total_baseline_chars,
        },
    }


# ---------------------------------------------------------------- P2: 僵尸 Skill 真实调用率体检

def _open_usage_db(vault: Path) -> sqlite3.Connection:
    db_path = Path(vault) / "vault.db"
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError:
        pass
    return conn


def _ensure_usage_tables(conn: sqlite3.Connection) -> None:
    cnt = conn.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE "
        "(type='table' AND name IN ('skill_usage_events','skill_usage_state')) "
        "OR (type='index' AND name='idx_skill_usage_slug_ts')"
    ).fetchone()[0]
    if cnt < 3:
        conn.executescript(_USAGE_SCHEMA_SQL)
        conn.commit()


def _parse_iso_dt(raw: str) -> dt.datetime | None:
    s = str(raw or "").strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d


def _build_slash_prefilter_re(known_slugs: set[str]) -> re.Pattern | None:
    cands = [s.encode("utf-8", "ignore") for s in sorted(known_slugs) if len(s) >= 3 and s.lower() not in _SYSTEM_SLASH_CMDS]
    if not cands:
        return None
    pat = b"/(?:" + b"|".join(re.escape(c) for c in cands[:300]) + rb")(?![A-Za-z0-9._-])"
    return re.compile(pat, re.I)


def _prefilter_snapshot_file(path: Path, slash_re: re.Pattern | None = None) -> bool:
    """分块字节预筛: 未命中 SKILL.md / skill 标记直接跳过 json.loads (O(1) 内存)。"""
    overlap = b""
    try:
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(_PREFILTER_CHUNK_BYTES)
                if not chunk:
                    return False
                buf = overlap + chunk
                if _SKILL_MARKER_RE.search(buf):
                    return True
                if slash_re is not None and slash_re.search(buf):
                    return True
                overlap = buf[-_PREFILTER_OVERLAP_BYTES:]
    except OSError:
        return False


def _match_known_slug(raw: str, known_lower: dict[str, str]) -> str | None:
    s = str(raw or "").strip()
    if not s:
        return None
    return known_lower.get(s.lower())


def _parse_tool_args(raw_args) -> tuple[dict | None, str]:
    if isinstance(raw_args, dict):
        return raw_args, ""
    if isinstance(raw_args, str):
        s = raw_args.strip()
        if s.startswith("{"):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, dict):
                    return parsed, s
            except ValueError:
                pass
        return None, raw_args
    return None, ""


def _extract_exec_skill_hits(cmd_text: str, known_lower: dict[str, str]) -> list[str]:
    if not cmd_text or _EXEC_WHOLE_NOISE_RE.search(cmd_text):
        return []
    found: list[str] = []
    for seg in _EXEC_SPLIT_RE.split(cmd_text):
        st = seg.strip()
        if not st or _EXEC_SEG_NOISE_RE.search(st):
            continue
        for m in _SKILL_MD_PATH_RE.finditer(st):
            hit = _match_known_slug(m.group(1), known_lower)
            if hit:
                found.append(hit)
    return found


def _noise_from_meta(summary_title: str, cwd: str, first_user: str) -> str:
    hay = f"{summary_title} {cwd} {first_user[:400]}".lower()
    for kw in _NOISE_META_KEYWORDS:
        if kw in hay:
            return f"maintenance:{kw}"
    return ""


def _extract_signals_from_env(
    env: dict,
    known_lower: dict[str, str],
    *,
    summary_title: str = "",
    cwd: str = "",
) -> tuple[dict[tuple[str, str], float], str]:
    """从单个解析后的快照 dict 提取 (slug, signal) -> confidence 与噪声原因。"""
    hits: dict[tuple[str, str], float] = {}
    conv = env.get("conversation")
    if not isinstance(conv, list):
        conv = []
    cap = env.get("capture") if isinstance(env.get("capture"), dict) else {}
    cwd_val = cwd or str(cap.get("cwd") or "")
    first_user = ""

    def _add(slug: str | None, signal: str, conf: float) -> None:
        if not slug:
            return
        key = (slug, signal)
        if conf > hits.get(key, 0.0):
            hits[key] = conf

    for blk in conv:
        if not isinstance(blk, dict):
            continue
        btype = str(blk.get("type") or "").strip().lower()
        role = str(blk.get("role") or "").strip().lower()

        if btype == "text" and role == "user":
            txt = str(blk.get("content") or blk.get("text") or "")
            if not first_user and txt.strip():
                first_user = txt.strip()
            for ln in txt.splitlines()[:40]:
                m = _SLASH_LINE_RE.match(ln)
                if not m:
                    continue
                cand = m.group(1)
                if cand.lower() in _SYSTEM_SLASH_CMDS:
                    continue
                _add(_match_known_slug(cand, known_lower), "slash_cmd", 0.5)
            continue

        if btype == "tool_call" or ("name" in blk and any(k in blk for k in ("arguments", "args", "input"))):
            tname = str(blk.get("name") or "").strip().lower()
            raw_args = blk.get("arguments") if "arguments" in blk else (blk.get("args") if "args" in blk else blk.get("input"))
            adict, astr = _parse_tool_args(raw_args)

            if tname in _SKILL_TOOL_NAMES:
                keys = ("skill_name", "name", "skill") if tname == "skill_mcp" else ("name", "skill", "skill_name")
                val = ""
                if adict is not None:
                    for k in keys:
                        if adict.get(k):
                            val = str(adict[k])
                            break
                elif astr:
                    val = astr.strip()
                _add(_match_known_slug(val, known_lower), "tool_skill", 1.0)
                continue

            if tname in _READ_TOOL_NAMES:
                p_val = ""
                if adict is not None:
                    for k in ("Path", "path", "file_path", "filepath", "file"):
                        if adict.get(k):
                            p_val = str(adict[k])
                            break
                elif astr:
                    p_val = astr
                if p_val:
                    for m in _SKILL_MD_PATH_RE.finditer(p_val):
                        _add(_match_known_slug(m.group(1), known_lower), "skill_md_read", 0.8)
                continue

            if tname in _EXEC_TOOL_NAMES:
                cmd_val = ""
                if adict is not None:
                    for k in ("CommandLine", "command", "cmd", "script"):
                        if adict.get(k):
                            cmd_val = str(adict[k])
                            break
                if not cmd_val and astr:
                    cmd_val = astr
                for slug in _extract_exec_skill_hits(cmd_val, known_lower):
                    _add(slug, "exec_read", 0.6)

    distinct_slugs = {slug for slug, _ in hits}
    noise_reason = _noise_from_meta(summary_title, cwd_val, first_user)
    if not noise_reason and len(distinct_slugs) > _NOISE_FANOUT_LIMIT:
        noise_reason = "fan_out"
    return hits, noise_reason


def _extract_signals_streaming(
    path: Path,
    known_lower: dict[str, str],
    *,
    summary_title: str = "",
    cwd: str = "",
) -> tuple[dict[tuple[str, str], float], str]:
    """超大快照 (>32MB) 流式分块提取，严禁整份 json.loads 撑爆内存。"""
    hits: dict[tuple[str, str], float] = {}
    overlap = b""
    try:
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(_PREFILTER_CHUNK_BYTES)
                if not chunk:
                    break
                buf = overlap + chunk
                for m in _TOOL_SKILL_BYTES_RE.finditer(buf):
                    slug = _match_known_slug(m.group(1).decode("utf-8", "ignore"), known_lower)
                    if slug:
                        hits[(slug, "tool_skill")] = max(hits.get((slug, "tool_skill"), 0.0), 1.0)
                for m in _SKILL_MD_BYTES_RE.finditer(buf):
                    slug = _match_known_slug(m.group(1).decode("utf-8", "ignore"), known_lower)
                    if slug:
                        hits[(slug, "skill_md_read")] = max(hits.get((slug, "skill_md_read"), 0.0), 0.7)
                overlap = buf[-_STREAM_OVERLAP_BYTES:]
    except OSError:
        pass
    distinct_slugs = {slug for slug, _ in hits}
    noise_reason = _noise_from_meta(summary_title, cwd, "")
    if not noise_reason and len(distinct_slugs) > _NOISE_FANOUT_LIMIT:
        noise_reason = "fan_out"
    return hits, noise_reason


def _collect_known_slugs(vault: Path, matrix: dict | None = None) -> tuple[set[str], dict[str, str]]:
    mx = matrix if matrix is not None else _store.build_skill_matrix_api(
        Path(vault), include_unmanaged=True, include_archived=True, refresh=False,
    )
    slugs = {str(r.get("slug") or "").strip() for r in (mx.get("rows") or []) if str(r.get("slug") or "").strip()}
    return slugs, {s.lower(): s for s in slugs}


def _snapshot_file_path(vault: Path, row: sqlite3.Row) -> Path:
    raw_p = str(row["path"] or "").strip()
    if raw_p:
        p = Path(raw_p)
        if p.is_file():
            return p
    return Path(vault) / "snapshots" / f"{row['id']}.json"


def _set_scan_state(vkey: str, **updates) -> dict:
    with _SCAN_LOCK:
        cur = dict(_SCAN_STATES.get(vkey) or {
            "status": "idle",
            "scanned": 0,
            "total": 0,
            "skipped_prefilter": 0,
            "parsed": 0,
            "oversized_streamed": 0,
            "events_added": 0,
            "noise_filtered": 0,
            "last_error": "",
            "started_at": "",
            "finished_at": "",
            "updated_at": "",
            "thread_active": False,
        })
        cur.update(updates)
        _SCAN_STATES[vkey] = cur
        return dict(cur)


def _snapshot_rows_in_window(conn: sqlite3.Connection, lookback_days: int) -> list[sqlite3.Row]:
    cutoff_dt = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=max(1, int(lookback_days)))
    rows = conn.execute(
        "SELECT id, agent, created_at, path, parent_snapshot, migrated_from, cwd, summary_title FROM snapshots"
    ).fetchall()
    out: list[sqlite3.Row] = []
    for r in rows:
        ts_raw = str(r["created_at"] or "")
        if not ts_raw:
            out.append(r)
            continue
        pdt = _parse_iso_dt(ts_raw)
        if pdt is None or pdt >= cutoff_dt:
            out.append(r)
    return out


def scan_skill_usage(
    vault: Path,
    *,
    rescan: bool = False,
    batch_limit: int = _DEFAULT_BATCH_LIMIT,
    lookback_days: int = _DEFAULT_LOOKBACK_DAYS,
    include_slash: bool = False,
    max_files: int = 0,
) -> dict:
    """增量扫描 Vault 已入库快照中的 Skill 真实调用信号 (锁外解析 + 短事务批量落库)。"""
    vdir = Path(vault)
    vkey = _vault_key(vdir)
    db_path = vdir / "vault.db"
    if not db_path.is_file():
        return _set_scan_state(vkey, status="ready", total=0, scanned=0, finished_at=_cv().now_iso(), updated_at=_cv().now_iso())

    known_slugs, known_lower = _collect_known_slugs(vdir)
    slash_re = _build_slash_prefilter_re(known_slugs) if include_slash else None
    batch_sz = max(1, min(200, int(batch_limit)))

    # 阶段 1: 短事务建表并读取候选快照与既有水位, 立即关闭连接不占锁
    conn = _open_usage_db(vdir)
    has_snapshots = False
    try:
        _ensure_usage_tables(conn)
        has_snapshots = bool(
            conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshots'").fetchone()
        )
        if not has_snapshots:
            snap_rows = []
            existing_state = {}
        else:
            if rescan:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("DELETE FROM skill_usage_events")
                conn.execute("DELETE FROM skill_usage_state")
                conn.commit()
            snap_rows = _snapshot_rows_in_window(conn, lookback_days)
            existing_state = {
                r["snapshot_id"]: (int(r["mtime_ns"] or 0), int(r["size"] or 0))
                for r in conn.execute("SELECT snapshot_id, mtime_ns, size FROM skill_usage_state").fetchall()
            }
    finally:
        conn.close()
    if not has_snapshots:
        now_s = _cv().now_iso()
        return _set_scan_state(
            vkey,
            status="ready",
            total=0,
            scanned=0,
            skipped_prefilter=0,
            parsed=0,
            oversized_streamed=0,
            events_added=0,
            noise_filtered=0,
            last_error="",
            finished_at=now_s,
            updated_at=now_s,
        )

    # 阶段 2: 锁外 stat 比对水位
    pending: list[tuple[sqlite3.Row, Path, int, int]] = []
    for r in snap_rows:
        fp = _snapshot_file_path(vdir, r)
        try:
            st = fp.stat()
        except OSError:
            continue
        prev = existing_state.get(r["id"])
        if not rescan and prev == (st.st_mtime_ns, st.st_size):
            continue
        pending.append((r, fp, st.st_mtime_ns, st.st_size))
    if max_files > 0:
        pending = pending[:int(max_files)]

    total_pending = len(pending)
    now_s = _cv().now_iso()
    _set_scan_state(
        vkey,
        status="scanning",
        scanned=0,
        total=total_pending,
        skipped_prefilter=0,
        parsed=0,
        oversized_streamed=0,
        events_added=0,
        noise_filtered=0,
        last_error="",
        started_at=now_s,
        updated_at=now_s,
    )

    scanned = 0
    skipped_prefilter = 0
    parsed = 0
    oversized_streamed = 0
    events_added = 0
    noise_in_run = 0

    # 阶段 3: 按批执行 (锁外预筛/解析 -> 短事务批量写入 commit)
    for idx in range(0, total_pending, batch_sz):
        batch = pending[idx:idx + batch_sz]
        ev_rows: list[tuple[str, str, str, str, str, float]] = []
        st_rows: list[tuple[str, int, int, int, str, int, str]] = []
        del_ids: list[str] = []
        scan_ts = _cv().now_iso()

        for r, fp, mtime_ns, size in batch:
            sid = str(r["id"])
            ag = str(r["agent"] or "")
            ts = str(r["created_at"] or "")
            title = str(r["summary_title"] or "")
            cwd = str(r["cwd"] or "")
            del_ids.append(sid)

            if not _prefilter_snapshot_file(fp, slash_re=slash_re):
                skipped_prefilter += 1
                st_rows.append((sid, mtime_ns, size, 0, "", 0, scan_ts))
                continue

            if size > _MAX_FULL_JSON_BYTES:
                oversized_streamed += 1
                hits, noise_reason = _extract_signals_streaming(fp, known_lower, summary_title=title, cwd=cwd)
            else:
                try:
                    raw_txt = fp.read_text(encoding="utf-8", errors="replace")
                    env = json.loads(raw_txt)
                except (OSError, ValueError):
                    st_rows.append((sid, mtime_ns, size, 0, "parse_error", 0, scan_ts))
                    continue
                if not isinstance(env, dict):
                    st_rows.append((sid, mtime_ns, size, 0, "", 0, scan_ts))
                    continue
                parsed += 1
                hits, noise_reason = _extract_signals_from_env(env, known_lower, summary_title=title, cwd=cwd)

            distinct_cnt = len({slug for slug, _ in hits})
            is_noise = 1 if noise_reason else 0
            if is_noise:
                noise_in_run += 1
            else:
                for (slug, sig), conf in hits.items():
                    ev_rows.append((sid, ag, ts, slug, sig, float(conf)))
            st_rows.append((sid, mtime_ns, size, is_noise, noise_reason, distinct_cnt, scan_ts))

        # 短事务批量写入并立即释放
        wconn = _open_usage_db(vdir)
        try:
            _ensure_usage_tables(wconn)
            wconn.execute("BEGIN IMMEDIATE")
            if del_ids:
                wconn.executemany("DELETE FROM skill_usage_events WHERE snapshot_id=?", [(x,) for x in del_ids])
            if ev_rows:
                wconn.executemany(
                    "INSERT OR REPLACE INTO skill_usage_events"
                    "(snapshot_id, agent, occurred_at, slug, signal, confidence) VALUES (?,?,?,?,?,?)",
                    ev_rows,
                )
            if st_rows:
                wconn.executemany(
                    "INSERT OR REPLACE INTO skill_usage_state"
                    "(snapshot_id, mtime_ns, size, is_noise, noise_reason, distinct_skills, scanned_at) VALUES (?,?,?,?,?,?,?)",
                    st_rows,
                )
            wconn.commit()
        finally:
            wconn.close()

        scanned += len(batch)
        events_added += len(ev_rows)
        _set_scan_state(
            vkey,
            status="scanning" if scanned < total_pending else "ready",
            scanned=scanned,
            total=total_pending,
            skipped_prefilter=skipped_prefilter,
            parsed=parsed,
            oversized_streamed=oversized_streamed,
            events_added=events_added,
            noise_filtered=noise_in_run,
            updated_at=_cv().now_iso(),
        )

    fin = _cv().now_iso()
    return _set_scan_state(
        vkey,
        status="ready",
        scanned=scanned,
        total=total_pending,
        skipped_prefilter=skipped_prefilter,
        parsed=parsed,
        oversized_streamed=oversized_streamed,
        events_added=events_added,
        noise_filtered=noise_in_run,
        finished_at=fin,
        updated_at=fin,
    )


def start_usage_scan_async(
    vault: Path,
    *,
    rescan: bool = False,
    batch_limit: int = _DEFAULT_BATCH_LIMIT,
    lookback_days: int = _DEFAULT_LOOKBACK_DAYS,
    include_slash: bool = False,
) -> dict:
    """单飞启动后台增量扫描线程 (POST /skills/audit/scan 与 _warm_async 共用)。"""
    vdir = Path(vault)
    vkey = _vault_key(vdir)
    with _SCAN_LOCK:
        cur = _SCAN_STATES.get(vkey)
        if cur and cur.get("thread_active"):
            return {**dict(cur), "started": False}
        now_s = _cv().now_iso()
        state = {
            "status": "scanning",
            "scanned": 0,
            "total": 0,
            "skipped_prefilter": 0,
            "parsed": 0,
            "oversized_streamed": 0,
            "events_added": 0,
            "noise_filtered": 0,
            "last_error": "",
            "started_at": now_s,
            "finished_at": "",
            "updated_at": now_s,
            "thread_active": True,
        }
        _SCAN_STATES[vkey] = state

    def _runner() -> None:
        try:
            scan_skill_usage(
                vdir,
                rescan=rescan,
                batch_limit=batch_limit,
                lookback_days=lookback_days,
                include_slash=include_slash,
            )
        except Exception as exc:
            _set_scan_state(vkey, status="error", last_error=str(exc)[:300], updated_at=_cv().now_iso())
        finally:
            with _SCAN_LOCK:
                if vkey in _SCAN_STATES:
                    _SCAN_STATES[vkey]["thread_active"] = False

    threading.Thread(target=_runner, daemon=True, name=f"cv-skill-audit-{os.path.basename(vkey) or 'vault'}").start()
    return {**state, "started": True}


def get_usage_scan_status(vault: Path) -> dict:
    vdir = Path(vault)
    vkey = _vault_key(vdir)
    with _SCAN_LOCK:
        st = dict(_SCAN_STATES.get(vkey) or {
            "status": "idle",
            "scanned": 0,
            "total": 0,
            "skipped_prefilter": 0,
            "parsed": 0,
            "oversized_streamed": 0,
            "events_added": 0,
            "noise_filtered": 0,
            "last_error": "",
            "started_at": "",
            "finished_at": "",
            "updated_at": "",
            "thread_active": False,
        })
    db_path = vdir / "vault.db"
    scanned_db = 0
    total_snaps = 0
    noise_db = 0
    if db_path.is_file():
        conn = _open_usage_db(vdir)
        try:
            has_t = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='skill_usage_state'"
            ).fetchone()[0]
            if has_t:
                row = conn.execute(
                    "SELECT COUNT(*), SUM(CASE WHEN is_noise=1 THEN 1 ELSE 0 END) FROM skill_usage_state"
                ).fetchone()
                scanned_db = int(row[0] or 0)
                noise_db = int(row[1] or 0)
            has_s = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='snapshots'"
            ).fetchone()[0]
            if has_s:
                total_snaps = int(conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0] or 0)
        finally:
            conn.close()
    st["scanned_in_db"] = scanned_db
    st["total_snapshots"] = total_snaps
    st["noise_filtered"] = max(int(st.get("noise_filtered") or 0), noise_db) if st.get("status") == "scanning" else noise_db
    if st.get("status") == "idle" and total_snaps > 0 and scanned_db >= total_snaps:
        st["status"] = "ready"
    st["stale"] = bool(total_snaps > scanned_db)
    return st


def _build_lineage_roots(snap_links: list[tuple[str, str, str]]) -> dict[str, str]:
    """按 parent_snapshot 与 migrated_from 并查集折叠谱系链，确保迁徙副本仅计 1 次真实触发。"""
    parent: dict[str, str] = {}

    def _find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(a: str, b: str) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    for sid, p_sid, m_sid in snap_links:
        _find(sid)
        if p_sid:
            _union(sid, p_sid)
        if m_sid:
            _union(sid, m_sid)
    return {x: _find(x) for x in parent}


def usage_audit_api(
    vault: Path,
    *,
    days: int = 30,
    include_slash: bool = False,
    matrix: dict | None = None,
) -> dict:
    """只读 SQLite 返回僵尸 Skill 真实调用率报告 (绝不在 HTTP 热路径同步扫描快照文件)。"""
    vdir = Path(vault)
    win_days = max(1, min(3650, int(days)))
    now_dt = dt.datetime.now(dt.timezone.utc)
    cutoff_dt = now_dt - dt.timedelta(days=win_days)

    mx = matrix if matrix is not None else _store.build_skill_matrix_api(
        vdir, include_unmanaged=True, include_archived=True, refresh=False,
    )
    scan_info = get_usage_scan_status(vdir)

    ev_rows: list[sqlite3.Row] = []
    snap_links: list[tuple[str, str, str]] = []
    noise_breakdown: dict[str, int] = {}
    noise_filtered = 0

    db_path = vdir / "vault.db"
    if db_path.is_file():
        conn = _open_usage_db(vdir)
        try:
            has_ev = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='skill_usage_events'"
            ).fetchone()[0]
            has_st = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='skill_usage_state'"
            ).fetchone()[0]
            if has_st:
                for nr in conn.execute(
                    "SELECT noise_reason, COUNT(*) AS c FROM skill_usage_state WHERE is_noise=1 GROUP BY noise_reason"
                ).fetchall():
                    rk = str(nr["noise_reason"] or "unknown")
                    cnt = int(nr["c"] or 0)
                    noise_breakdown[rk] = cnt
                    noise_filtered += cnt
            if has_ev:
                if include_slash:
                    ev_rows = conn.execute(
                        "SELECT snapshot_id, agent, occurred_at, slug, signal FROM skill_usage_events"
                    ).fetchall()
                else:
                    ev_rows = conn.execute(
                        "SELECT snapshot_id, agent, occurred_at, slug, signal FROM skill_usage_events WHERE signal != 'slash_cmd'"
                    ).fetchall()
            has_sn = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='snapshots'"
            ).fetchone()[0]
            if has_sn:
                snap_links = [
                    (str(r["id"] or ""), str(r["parent_snapshot"] or ""), str(r["migrated_from"] or ""))
                    for r in conn.execute("SELECT id, parent_snapshot, migrated_from FROM snapshots").fetchall()
                ]
        finally:
            conn.close()

    roots = _build_lineage_roots(snap_links)

    per_slug: dict[str, dict] = {}
    for er in ev_rows:
        sid = str(er["snapshot_id"] or "")
        slug = str(er["slug"] or "")
        ag = str(er["agent"] or "")
        sig = str(er["signal"] or "")
        ts = str(er["occurred_at"] or "")
        root = roots.get(sid, sid)
        bucket = per_slug.setdefault(slug, {
            "all_roots": set(),
            "win_roots": set(),
            "agent_roots": {},
            "signals": {},
            "last_used_dt": None,
            "last_used_at": "",
        })
        bucket["all_roots"].add(root)
        pdt = _parse_iso_dt(ts)
        in_win = (pdt is not None and pdt >= cutoff_dt) or pdt is None
        if in_win:
            bucket["win_roots"].add(root)
            if ag:
                bucket["agent_roots"].setdefault(ag, set()).add(root)
            bucket["signals"][sig] = bucket["signals"].get(sig, 0) + 1
        if pdt is not None:
            if bucket["last_used_dt"] is None or pdt > bucket["last_used_dt"]:
                bucket["last_used_dt"] = pdt
                bucket["last_used_at"] = ts
        elif not bucket["last_used_at"] and ts:
            bucket["last_used_at"] = ts

    skills_out: list[dict] = []
    zombies_out: list[dict] = []
    active_used = 0
    never_used = 0
    stale_cnt = 0
    wasted_tokens = 0
    wasted_chars = 0

    for r in mx.get("rows") or []:
        if r.get("status") == "archived":
            continue
        slug = str(r.get("slug") or "")
        cells = r.get("cells") or {}
        installed_h = sorted(ag for ag, c in cells.items() if c.get("exists"))
        enabled_h = sorted(ag for ag, c in cells.items() if c.get("enabled"))
        if not installed_h and not enabled_h:
            continue
        b = per_slug.get(slug)
        hits_window = len(b["win_roots"]) if b else 0
        hits_all = len(b["all_roots"]) if b else 0
        last_at = b["last_used_at"] if b else ""
        last_dt = b["last_used_dt"] if b else None
        days_since = None
        if last_dt is not None:
            days_since = max(0, int((now_dt - last_dt).total_seconds() // 86400))

        if hits_window > 0:
            usage_status = "active_used"
            is_zombie = False
            active_used += 1
        elif hits_all == 0:
            usage_status = "never_used"
            is_zombie = True
            never_used += 1
        else:
            usage_status = "stale"
            is_zombie = True
            stale_cnt += 1

        cost_tokens = sum(int(cells[ag].get("prompt_tokens") or 0) for ag in installed_h)
        cost_chars = sum(int(cells[ag].get("prompt_chars") or 0) for ag in installed_h)
        if is_zombie:
            wasted_tokens += cost_tokens
            wasted_chars += cost_chars

        item = {
            "slug": slug,
            "in_vault": bool(r.get("in_vault")),
            "status": str(r.get("status") or ""),
            "usage_status": usage_status,
            "is_zombie": is_zombie,
            "hits": hits_window,
            "hits_all_time": hits_all,
            "last_used_at": last_at,
            "days_since_use": days_since,
            "installed_harnesses": installed_h,
            "enabled_harnesses": enabled_h,
            "wasted_tokens": cost_tokens if is_zombie else 0,
            "wasted_chars": cost_chars if is_zombie else 0,
            "prompt_tokens": int(r.get("prompt_tokens") or 0),
            "prompt_chars": int(r.get("prompt_chars") or 0),
            "per_agent_hits": {ag: len(rs) for ag, rs in (b["agent_roots"].items() if b else ())},
            "signals": dict(b["signals"]) if b else {},
        }
        skills_out.append(item)
        if is_zombie:
            zombies_out.append(item)

    zombies_out.sort(key=lambda x: (-x["wasted_tokens"], -x["wasted_chars"], x["slug"].lower()))
    skills_out.sort(key=lambda x: (0 if x["is_zombie"] else 1, -x["wasted_tokens"], -x["hits"], x["slug"].lower()))

    return {
        "scope_note": AUDIT_SCOPE_NOTE,
        "days": win_days,
        "include_slash": bool(include_slash),
        "noise_filtered": noise_filtered,
        "noise_breakdown": noise_breakdown,
        "scan": scan_info,
        "skills": skills_out,
        "zombies": zombies_out,
        "summary": {
            "total_checked": len(skills_out),
            "active_used": active_used,
            "zombie_count": len(zombies_out),
            "never_used_count": never_used,
            "stale_count": stale_cnt,
            "wasted_tokens": wasted_tokens,
            "wasted_chars": wasted_chars,
            "noise_filtered": noise_filtered,
            "total_events": len(ev_rows),
            "scan_status": str(scan_info.get("status") or "idle"),
        },
    }
