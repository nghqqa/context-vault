#!/usr/bin/env python3
"""context-vault MCP server — 把 Vault 变成所有 MCP 客户端的记忆后端。

零第三方依赖 (Python 3.9+ stdlib only), stdio transport, 换行分隔 JSON-RPC 2.0 (MCP 规范)。

工具 (15 个):
    vault_recent(limit)          最近快照列表 (id/agent/token/完整性)
    vault_search(query, limit)   全库文本搜索, 词频评分 (支持 project/agent/since 过滤)
    vault_context(query, limit)  记忆检索: 命中块 + 前后文摘录 (支持 project/agent/since 过滤)
    vault_snapshot(id)           单快照详情 (capture/stats/块分布/活上下文)
    vault_remember(query, limit) 跨会话长期记忆检索 (含演变链, 支持 project/since/kind 过滤)
    vault_memorize(content, ...) Agent 直接写入长期记忆 (支持置顶与 supersedes 推翻链)
    vault_handoff(id|query|...)  生成带预算的跨工具交接简报 (id 五槽位 / query 任务交接 / project_id 项目交接)
    vault_evidence(query, ...)   跨会话多条可溯源工程证据检索 (Bug 排障/方案复用/根因与验证过程)
    vault_stats()                token 账本汇总 (本地多端直采)
    vault_project_list(...)      列出受管与自动识别的项目及工作线 (只读，受 allowed_projects 限制)
    vault_resume(project, ...)   读取项目最近进度、用户要求、待办、阻塞与上次对话 (只读)
    vault_task_list(...)         按项目、工作线与状态查询跨 AI 共享待办 (只读)
    vault_task_create(...)       创建共享待办 (默认受本地策略禁用，需显式开启 tasks_only)
    vault_task_update(...)       更新共享待办状态与进展 (默认禁用，乐观锁与用户确认保护)
    vault_work_report(...)       提交结构化工作事件汇报 (默认受本地策略禁用，需显式开启 tasks_only)

接入 (任一 MCP 客户端):
    claude mcp add context-vault -s user -- python /path/to/mcp_server.py --vault /path/to/vault
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SERVER_NAME = "context-vault"
SERVER_VERSION = "0.24.2"
PROTO = "2025-06-18"
SERVER_INSTRUCTIONS = (
    "Context Vault is a local-first, privacy-preserving cross-agent memory, session history, "
    "and project continuity backend for coding agents (Claude Code, Codex, Cursor, Windsurf, Antigravity, etc.).\n\n"
    "Recommended workflow:\n"
    "1. Starting a task: call `vault_remember` to check prior decisions, constraints, pitfalls, and user preferences, "
    "or call `vault_resume` (discover projects via `vault_project_list`) to restore active project progress and open tasks.\n"
    "2. Searching past sessions: use `vault_search` to locate matching session snapshots, `vault_context` for short matched excerpts, "
    "`vault_evidence` for multi-source cited engineering evidence (debugging, root-cause analysis, past verifications), "
    "`vault_recent` to browse the latest snapshots, and `vault_snapshot` to inspect a specific snapshot ID.\n"
    "3. Cross-agent handoff: call `vault_handoff` using `id` (single snapshot), `query` (task-level synthesis; mutually exclusive with `id`), "
    "or `project_id` (trusted project handoff).\n"
    "4. Persisting durable knowledge: call `vault_memorize` when a high-value decision, constraint, preference, or pitfall is agreed upon "
    "(use `supersedes` to replace outdated memories rather than duplicating).\n"
    "5. Shared tasks & reporting: `vault_task_list` is read-only; write tools (`vault_task_create`, `vault_task_update`, `vault_work_report`) "
    "are disabled by default unless explicitly enabled by the user via local `tasks_only` policy. Never fabricate user acceptance, "
    "overwrite user-confirmed tasks, or restart paused workstreams without explicit user instruction."
)
SEARCH_CONTEXT_CHARS = 400  # vault_context 每个命中块返回的摘录长度
MAX_TEXT_LEN = 2000


# ---------------- vault 读取 ----------------

from cv_core import (  # noqa: E402
    estimate_text_tokens as _estimate_tokens,
    parse_budget_tokens as _parse_budget_tokens,
    truncate_to_tokens as _truncate_to_tokens,
    user_agent as _user_agent,
    vault_dir,
    vault_identity,
)
from cv_index import VaultIndex, block_text  # noqa: F401,E402


def _debug_log(ctx: str, exc: BaseException) -> None:
    """仅当 CV_MCP_DEBUG 为真值时将冷回退调试异常写入 stderr, 默认静默."""
    if os.environ.get("CV_MCP_DEBUG", "").strip().lower() in ("1", "true", "yes", "on"):
        sys.stderr.write(f"[context-vault mcp] {ctx}: {type(exc).__name__}: {exc}\n")


def load_all_snapshots(vault: Path) -> list:
    out = []
    snap_dir = vault / "snapshots"
    if not snap_dir.exists():
        return out
    for f in sorted(snap_dir.glob("cv_*.json")):
        try:
            env = json.loads(f.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        if not isinstance(env, dict) or not isinstance(env.get("capture"), dict) \
                or not isinstance(env.get("stats"), dict) or not isinstance(env.get("conversation"), list):
            continue  # 可解析但结构不完整: 与热索引一致地跳过, 不让单文件废掉冷路径 (全面测试 M6)
        env["_sid"] = f.stem  # 文件名即快照 id (内容寻址)
        out.append(env)
    out.sort(key=lambda e: e.get("created_at") or "", reverse=True)
    return out


def ledger_summary(vault: Path) -> dict:
    db = vault / "vault.db"
    if not db.exists():
        return {}
    conn = sqlite3.connect(db, timeout=10)
    conn.row_factory = sqlite3.Row
    out = {}
    try:
        row = conn.execute("SELECT tokens_saved, cost_usd, raw FROM ledger_events "
                           "WHERE source='headroom-lifetime'").fetchone()
        if row:
            out["lifetime_compression_saved_usd"] = row["cost_usd"]
            out["lifetime_tokens_saved"] = row["tokens_saved"]
            try:
                raw = json.loads(row["raw"]) if row["raw"] else {}
            except (ValueError, TypeError):
                raw = {}
            if isinstance(raw, dict):
                out["lifetime_cache_saved_usd"] = raw.get("cache_savings_usd")
                out["lifetime_total_input_tokens"] = raw.get("total_input_tokens")
        r2 = conn.execute("SELECT COUNT(*) n FROM snapshots").fetchone()
        out["snapshots"] = r2["n"] if r2 else 0
    except sqlite3.OperationalError:
        return {}  # 零表空库 (曾由只 connect 不建表的 /stats 路径造出): 诚实按无账本处理, 不毒化冷路径
    finally:
        conn.close()
    return out


def brief(env: dict) -> str:
    c, s = env["capture"], env["stats"]
    return (f"{env.get('_sid')} | {c.get('agent')} | {str(env.get('created_at') or '')[:19]} | "
            f"块={s['blocks_total']} 入={s['tokens_in']} cache读={s['cache_read']} | "
            f"{c.get('completeness')} | cwd={c.get('cwd', '?')}")


# ---------------- 工具实现 ----------------

def t_recent(args_vault, limit: int) -> str:
    snaps = load_all_snapshots(args_vault)
    if not snaps:
        return "vault 为空。先运行: python tools/cv.py export <会话文件>"
    limit = max(1, min(int(limit if limit is not None else 5), 200))  # limit=0 同服务端 /recent 钳 1, hot==cold (修复5)
    lines = [f"vault 内 {len(snaps)} 个快照, 最近 {min(limit, len(snaps))} 个:"]
    for env in snaps[:limit]:
        lines.append("  " + brief(env))
    return "\n".join(lines)


def _readonly_index(args_vault):
    """只读直查 search_index.db (常驻服务未启动时的毫秒级冷路径):
    装载失败/无索引文件返回 None (调用方回退全量扫描)。绝不重建/落盘/删文件。"""
    try:
        idx = VaultIndex(args_vault, block_text, readonly=True)
        return None if getattr(idx, "_broken", False) else idx
    except Exception as exc:
        _debug_log("_readonly_index", exc)
        return None


def _trim_by_budget(header: str, items: list[str], footer: str,
                    budget_tokens: int | None, hard_cap: int = 12000) -> str:
    """按显式 token 预算从尾部裁剪检索条目 (AML 预算裁剪契约)。"""
    parsed = _parse_budget_tokens(budget_tokens)
    if parsed is None or parsed <= 0:
        parts = [header, *items] + ([footer] if footer else [])
        return "\n".join(parts)[:hard_cap]
    budget = max(64, parsed)
    base_used = _estimate_tokens(header) + (_estimate_tokens(footer) if footer else 0)
    used = base_used
    kept: list[str] = []
    truncated = False
    for item in items:
        cost = _estimate_tokens(item)
        if kept and used + cost > budget:
            truncated = True
            break
        if not kept and used + cost > budget:
            # 至少保留首条: 扣除裁剪提示本身开销后按 token 预算精确截断
            notice_est = _estimate_tokens(
                f"... (已按 budget_tokens={budget} 从尾部裁剪: 保留 1/{len(items)} 条)"
            )
            avail_tokens = max(8, budget - base_used - notice_est)
            kept.append(_truncate_to_tokens(item, avail_tokens))
            used = budget
            truncated = True
            break
        kept.append(item)
        used += cost
    # 若已保留部分条目触发了裁剪, 检查加上裁剪提示后是否仍超预算 (仅多条时再退一条)
    if (len(kept) < len(items) or truncated) and len(kept) > 1:
        notice_cost = _estimate_tokens(
            f"... (已按 budget_tokens={budget} 从尾部裁剪: 保留 {len(kept)}/{len(items)} 条)"
        )
        while len(kept) > 1 and used + notice_cost > budget:
            removed = kept.pop()
            used -= _estimate_tokens(removed)
    parts = [header, *kept]
    if len(kept) < len(items) or truncated:
        parts.append(f"... (已按 budget_tokens={budget} 从尾部裁剪: 保留 {len(kept)}/{len(items)} 条)")
    if footer:
        parts.append(footer)
    return "\n".join(parts)[:hard_cap]


def t_search(args_vault, query: str, limit: int, budget_tokens: int | None = None,
             project: str | None = None, agent: str | None = None,
             since: str | None = None, no_decay: bool = False) -> str:
    """冷回退搜索 — 三级路径: 常驻服务热索引 > 只读 search_index.db 直查 (毫秒级)
    > 全量文件扫描 ColdRanker。三级共用同一评分/折叠/衰减数学, 命中集一致
    (铁律: 常驻只是加速, 不是依赖)。"""
    from cv_core import cv_mod
    from cv_index import ColdRanker, normalize_since, tokenize
    normalize_since(since)
    if not tokenize(query):
        return "查询词太短"
    limit = max(1, min(int(limit), 200))  # limit<=0 → 1: 0 曾把真实命中报成"未命中"而热路径报"命中 N" (修复4)
    idx = _readonly_index(args_vault)
    if idx is not None:
        try:
            r = idx.search(query, limit, project=project, agent=agent,
                           since=since, decay=(not no_decay))
        finally:
            idx._close()  # 立即释放 Windows SQLite 只读句柄
        via = " (via 本地索引)"
    else:
        snaps = load_all_snapshots(args_vault)
        ranker_cls = getattr(cv_mod(), "ColdRanker", ColdRanker)
        r = ranker_cls(snaps, query, decay=(not no_decay)).search(
            limit, project=project, agent=agent, since=since, decay=(not no_decay),
        )
        via = ""
    if not r["hits"]:
        return f"未命中: {query}"
    folded = sum(int(h.get("folded", 0) or 0) for h in r["hits"])
    suffix = f" (折叠 {folded} 个历史版本)" if folded else ""
    lines = []
    for h in r["hits"]:
        lines.append(f"  [{h['sid']}] {h['agent']} 得分={h['score']}"
                     f" — {h.get('cwd', '?')} ({str(h.get('created_at', ''))[:10]})")
    header = f"搜索 '{query}' 命中 {r['total']} 个快照{suffix}{via}:"
    return _trim_by_budget(header, lines, "", budget_tokens)


def t_context(args_vault, query: str, limit: int, budget_tokens: int | None = None,
              project: str | None = None, agent: str | None = None,
              since: str | None = None, no_decay: bool = False) -> str:
    """记忆检索: 跨快照找最相关的上下文摘录, 供当前会话引用。
    三级路径同 t_search (同分词/评分/折叠), 保证启停常驻服务不改变命中集合。"""
    from cv_core import cv_mod
    from cv_index import ColdRanker, normalize_since, tokenize
    normalize_since(since)
    if not tokenize(query):
        return "查询词太短"
    limit = max(1, min(int(limit), 200))  # 同修复4: 0/负数钳 1, 冷热语义一致
    idx = _readonly_index(args_vault)
    if idx is not None:
        try:
            r = idx.context(query, limit, project=project, agent=agent,
                            since=since, decay=(not no_decay))
        finally:
            idx._close()  # 立即释放 Windows SQLite 只读句柄
        via = " (via 本地索引)"
    else:
        snaps = load_all_snapshots(args_vault)
        ranker_cls = getattr(cv_mod(), "ColdRanker", ColdRanker)
        r = ranker_cls(snaps, query, decay=(not no_decay)).context(
            limit, project=project, agent=agent, since=since, decay=(not no_decay),
        )
        via = ""
    if not r["results"]:
        return f"vault 中无相关上下文: {query}"
    items = []
    for res in r["results"]:
        ver = f", 版本链 {res['versions']}" if res.get("versions", 1) > 1 else ""
        items.append(f"\n--- 快照 {res['sid']} 块#{res['block']} ({res['role']}, "
                     f"cwd={res['cwd']}{ver}) 相关度={res['score']} ---\n{res['excerpt']}")
    return _trim_by_budget(
        f"来自 context-vault 的相关历史上下文 (查询: '{query}'):",
        items,
        "\n(以上为历史会话摘录; 引用时注明来源快照)",
        budget_tokens,
    )


def t_snapshot(args_vault, sid: str) -> str:
    vault = args_vault
    if not re.fullmatch(r"cv_[0-9a-f]{8,64}", str(sid or "")):
        # HTTP 侧同端点有 _sid_ok 同款守卫: MCP 面 id 由模型决定, 直拼路径曾可越 vault
        # 读本机任意 *.json (会话内注入可诱导外带 cwd/内容) — 二轮 mcp-4 high
        return "无效 id: 需要 cv_ 前缀的快照 id"
    p = vault / "snapshots" / f"{sid}.json"
    if not p.exists():
        return f"快照不存在: {sid}"
    try:
        env = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"快照文件损坏或不可读: {sid}"
    if not isinstance(env, dict) or not isinstance(env.get("capture"), dict) \
            or not isinstance(env.get("stats"), dict) or not isinstance(env.get("conversation"), list):
        return f"快照结构不完整: {sid}"
    from collections import Counter
    dist = Counter(b.get("type", "unknown") for b in env["conversation"] if isinstance(b, dict))
    c, s = env["capture"], env["stats"]
    lines = [f"快照 {sid}",
             f"  来源: {c.get('agent')} ({c.get('source_format')}), session_ref={c.get('session_ref')}",
             f"  完整性: {c.get('completeness')} | cwd: {c.get('cwd')} | 创建: {env.get('created_at')}",
             f"  块分布: {dict(dist)}",
             f"  token: 入={s.get('tokens_in', 0):,} 出={s.get('tokens_out', 0):,} "
             f"cache读={s.get('cache_read', 0):,} (events={s.get('usage_events', 0)})"]
    # 活上下文开头
    last = -1
    for i, b in enumerate(env["conversation"]):
        if isinstance(b, dict) and b.get("type") == "compaction":
            last = i
    live = [b for b in env["conversation"][last + 1:] if isinstance(b, dict)]
    head = []
    for b in live[:8]:
        t = block_text(b)[:200]
        if t:
            head.append(f"    [{b.get('role') or b.get('type', '?')}] {t}")
    if head:
        lines.append(f"  活上下文前 {len(live)} 块 (压缩边界后), 开头:")
        lines += head
    return "\n".join(lines)[:8000]


def _format_stats_text(s: dict, own: dict | None, usage: dict | None = None,
                       via_hot: bool = False) -> str:
    """s=headroom/snapshots 汇总, own=owned_stats, usage=cv_ledger 本地多端直采块 (可空)。"""
    usd = lambda v: f"${v:,.2f}" if isinstance(v, (int, float)) else "-"
    hdr = "token 账本 (context-vault, via 热索引):" if via_hot else "token 账本 (context-vault):"
    own = own or {}
    usage = usage or {}
    snaps = own.get("snapshots") if own.get("snapshots") is not None else s.get("snapshots", 0)
    sessions = own.get("sessions", 0)
    in_eff = own.get("input_effective") or own.get("tokens_in") or 0
    hit_pct = (own.get("cache_hit_rate") or 0.0) * 100
    lines = [
        hdr,
        f"  快照数: {snaps} (独立会话 {sessions})",
        f"  自有累计输入: {in_eff:,} tokens (缓存命中率 {hit_pct:.1f}%)",
    ]
    if usage.get("events_total"):
        # 本地多端直采账本: 无 headroom 也完整可用 (与 /ledger/usage 同源同口径)
        hit = usage.get("cache_hit_rate")
        hit_s = f"{hit * 100:.1f}%" if isinstance(hit, (int, float)) else "—"
        srcs = usage.get("sources") or {}
        lines += [
            f"  本地多端直采 ({usage['events_total']} 事件"
            + (", 来源 " + " · ".join(f"{k} {v}" for k, v in sorted(srcs.items())) if srcs else "")
            + "):",
            f"    近 5 小时: 总输入 {usage.get('window_5h_total_input', 0):,} · "
            f"输出 {usage.get('window_5h_tokens_out', 0):,} · 费用估算 {usd(usage.get('window_5h_cost_est_usd'))}",
            f"    近 24 小时: 总输入 {usage.get('window_24h_total_input', 0):,} · "
            f"输出 {usage.get('window_24h_tokens_out', 0):,} · 费用估算 {usd(usage.get('window_24h_cost_est_usd'))}",
            f"    缓存命中率 {hit_s} · 缓存节省约 {usd(usage.get('cache_save_est_usd'))} · "
            f"估算事件占比 {(usage.get('estimated_share') or 0) * 100:.0f}%",
        ]
    # 旧 headroom 通路层 lifetime 段落已从 vault_stats 彻底移除 (控制台/CLI 同口径,
    # 仅 cv ledger stats --legacy-headroom 可显式查看)
    return "\n".join(lines)


def t_stats(args_vault) -> str:
    sys.path.insert(0, str(Path(__file__).parent))
    import cv_ledger as _cl
    import cv_ledger_cli as _clc
    s = ledger_summary(args_vault)
    own = _clc.owned_stats(args_vault)
    usage = _cl.usage_stats_summary(args_vault)
    if (not usage.get("events_total") and not own.get("snapshots")
            and not s.get("snapshots") and s.get("lifetime_tokens_saved") is None):
        # 全空 (无库/零表 + 无 usage_events + 无快照 + 无 headroom) 诚实回退 — 按值判断:
        # 零表库返回的 {"snapshots": 0} 是真值字典, 不能用 not s 判空 (修正5)
        return "账本为空。先运行: python tools/cv.py ledger sync (本地多端直采) 或 cv export 建库"
    return _format_stats_text(s, own, usage=usage, via_hot=False)


# ---------------- MCP 工具表 ----------------

# ---------------- 常驻服务联动 (cv serve) ----------------

_DEFAULT_SVC = "http://127.0.0.1:8791"
SVC_BASE = os.environ.get("CV_VAULT_SVC", _DEFAULT_SVC)
_VAULT = None  # dispatch 时设置: 用于读 vault/serve.json 发现服务实际地址

try:  # 死服务负缓存时长 (秒, 可配 CV_SERVE_NEG_TTL; 垃圾值/负值按默认或关闭处理, 不炸启动)
    _NEG_TTL = max(0.0, float(os.environ.get("CV_SERVE_NEG_TTL", "300")))
except ValueError:
    _NEG_TTL = 300.0
_svc_neg_until = 0.0   # 负缓存到期时刻 (time.monotonic()); <=0 = 未启用
_svc_neg_base = None   # 负缓存记录的服务地址 (换了目标即失效)
_svc_neg_stamp = None  # 负缓存记录的 serve.json mtime (文件变了即失效 → 服务恢复能被重新发现)
_SERVE_WARN_MTIME = None  # 已告警过的 serve.json mtime: 同一坏文件只告警一行, 变更后重新告警


def _svc_url_ok(url) -> bool:
    """serve.json 条目严格校验 (修复2): scheme 必须 http、禁止 userinfo、host 必须回环。
    旧 startswith("http://127.0.0.1:") 前缀检查可被 "http://127.0.0.1:80@evil.example/"
    绕过 — urlparse 的真实 host 是 evil.example, 可写 serve.json 的进程借此把
    MCP 查询词与 X-Vault-Token 头外带。"""
    if not isinstance(url, str):
        return False
    try:
        p = urllib.parse.urlparse(url)
    except ValueError:
        return False
    return (p.scheme == "http"
            and p.username is None and p.password is None
            and p.hostname in ("127.0.0.1", "::1", "localhost"))


def _resolve_base() -> str:
    """服务地址: 显式 (CV_VAULT_SVC / 注入) > vault/serve.json 发现 > 默认 8791。
    首选端口可能落进 Windows 动态保留区段 (Hyper-V/WinNAT 重启后漂移, 绑定报 10013),
    服务会退到别的端口并把实际地址写进 serve.json; 只接受严格回环地址 (修复2),
    不合格条目视为无效 — 等效文件缺失/坏 JSON 的现有处理路径, 走默认发现并告警一行。"""
    global _SERVE_WARN_MTIME
    if SVC_BASE != _DEFAULT_SVC or os.environ.get("CV_VAULT_SVC"):
        return SVC_BASE
    if _VAULT is not None:
        p = Path(_VAULT) / "serve.json"
        try:
            url = json.loads(p.read_text(encoding="utf-8")).get("url")
        except (OSError, ValueError, AttributeError):
            return _DEFAULT_SVC  # 文件缺失/坏 JSON/非对象: 原有静默回退
        if _svc_url_ok(url):
            return url
        try:  # 条目存在但不合格 (恶意串/损坏): 绝不原样使用, 告警一行
            mtime = p.stat().st_mtime
        except OSError:
            mtime = None
        if mtime != _SERVE_WARN_MTIME:
            _SERVE_WARN_MTIME = mtime
            print(f"mcp_server: serve.json 的 url 不合格 (需 http 回环且无 userinfo), 已忽略: {url!r}",
                  file=sys.stderr)
    return _DEFAULT_SVC


def _serve_stamp():
    if _VAULT is None:
        return None
    try:
        return (Path(_VAULT) / "serve.json").stat().st_mtime
    except OSError:
        return None


def _svc_skip() -> bool:
    """死服务负缓存 (修复3): TTL 内且目标 (地址 + serve.json mtime) 未变 → 本调用直接走冷
    路径, 不再每个工具调用先耗 2s 探活; mtime 变化 (服务恢复重写 serve.json) 即重新探测。"""
    if _svc_neg_until <= 0 or time.monotonic() >= _svc_neg_until:
        return False
    return (_resolve_base(), _VAULT) == _svc_neg_base and _serve_stamp() == _svc_neg_stamp


def _svc_mark_down():
    global _svc_neg_until, _svc_neg_base, _svc_neg_stamp
    _svc_neg_until = time.monotonic() + _NEG_TTL
    _svc_neg_base = (_resolve_base(), _VAULT)
    _svc_neg_stamp = _serve_stamp()


def _svc_clear_neg():
    global _svc_neg_until
    _svc_neg_until = 0.0


# ---------------- 无常驻按需懒同步 (Zero-Daemon Lazy Auto-Sync) ----------------

_AUTO_SYNC_LOCK = threading.Lock()
_AUTO_SYNC_LAST: dict[str, float] = {}
_AUTO_SYNC_INFLIGHT: set[str] = set()
_AUTO_SYNC_READ_TOOLS = frozenset({
    "vault_search", "vault_context", "vault_recent", "vault_evidence",
    "vault_remember", "vault_stats", "vault_project_list", "vault_resume",
    "vault_task_list", "vault_handoff",
})


def _is_temp_vault_path(vault: Path) -> bool:
    try:
        vp = Path(vault).expanduser().resolve()
        tp = Path(tempfile.gettempdir()).expanduser().resolve()
        vp.relative_to(tp)
        return True
    except (OSError, ValueError):
        return False


def _serve_json_alive(vault: Path, timeout: float = 0.35) -> bool:
    """快速判断 vault/serve.json 指向的常驻服务是否真正在线（避免历史残留 serve.json 阻断懒同步）。"""
    p = Path(vault) / "serve.json"
    if not p.is_file():
        return False
    if _svc_skip():
        return False
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        url = data.get("url") if isinstance(data, dict) else None
    except (OSError, ValueError):
        return False
    if not _svc_url_ok(url):
        return False
    try:
        req = urllib.request.Request(f"{url.rstrip('/')}/healthz", method="GET")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            if resp.status == 200:
                _svc_clear_neg()
                return True
    except Exception:
        pass
    _svc_mark_down()
    return False


def _maybe_lazy_sync_cold(vault: Path, tool_name: str) -> bool:
    """无常驻 8791 服务时，在读查询前节流触发一次极速增量同步，确保纯 MCP 模式也能查到刚结束的会话。"""
    if tool_name not in _AUTO_SYNC_READ_TOOLS:
        return False
    raw_flag = (os.environ.get("CV_MCP_AUTO_SYNC") or "").strip().lower()
    if raw_flag in ("0", "false", "off", "no"):
        return False
    # 测试隔离护栏：临时目录中的测试 vault 未显式设 CV_MCP_AUTO_SYNC=1 时绝不扫描宿主机家目录
    if raw_flag not in ("1", "true", "on", "yes") and _is_temp_vault_path(vault):
        return False
    try:
        ttl = max(5.0, float(os.environ.get("CV_MCP_AUTO_SYNC_TTL", "120")))
    except ValueError:
        ttl = 120.0
    try:
        wait_sec = max(0.0, min(5.0, float(os.environ.get("CV_MCP_AUTO_SYNC_WAIT", "1.5"))))
    except ValueError:
        wait_sec = 1.5

    key = str(Path(vault).expanduser().resolve()).casefold()
    now = time.monotonic()
    with _AUTO_SYNC_LOCK:
        last = _AUTO_SYNC_LAST.get(key, 0.0)
        if key in _AUTO_SYNC_INFLIGHT or (last > 0.0 and (now - last) < ttl):
            return False
        _AUTO_SYNC_INFLIGHT.add(key)

    def _run_sync():
        try:
            import cv_sync
            cv_sync.sync_vault(Path(vault), debounce=True, quiet=True)
        except Exception:
            pass
        finally:
            with _AUTO_SYNC_LOCK:
                _AUTO_SYNC_LAST[key] = time.monotonic()
                _AUTO_SYNC_INFLIGHT.discard(key)

    t = threading.Thread(target=_run_sync, name="mcp-lazy-sync", daemon=True)
    t.start()
    if wait_sec > 0:
        t.join(timeout=wait_sec)
    return True


def _qs(params: dict) -> str:
    clean = [(k, str(v)) for k, v in params.items() if v is not None and str(v) != ""]
    return urllib.parse.urlencode(clean)


class _SvcClientError(Exception):
    """常驻服务明确返回的可诊断客户端错误 (400 参数错或真实业务 404), 不触发负缓存."""

    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code
        self.msg = msg


class _SvcRouteMissing(Exception):
    """旧版常驻服务缺少新增端点 (404 unknown route), 静默回退本地且不触发负缓存."""


class _SvcAuthError(OSError):
    """常驻服务鉴权失败 (401/403). 继承 OSError 以兼容旧工具回退语义, 供证据/任务交接严格拒绕过."""

    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code
        self.msg = msg


def _svc_http_err_info(exc: urllib.error.HTTPError) -> tuple[str, dict | None]:
    try:
        raw = exc.read().decode("utf-8", errors="replace")
        obj = json.loads(raw) if raw else None
        if isinstance(obj, dict):
            msg = str(obj.get("error") or f"HTTP {exc.code}: {exc.reason}")
            return msg, obj
    except Exception:
        pass
    return f"HTTP {exc.code}: {exc.reason}", None


def _svc_request(req: urllib.request.Request, timeout: float):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        msg, obj = _svc_http_err_info(exc)
        if exc.code == 503 and isinstance(obj, dict) and obj.get("index_state"):
            # 服务在线但索引尚未就绪：不要回退冷路径触发第二次全库扫描。
            raise _SvcClientError(503, msg) from exc
        if exc.code in (401, 403):
            raise _SvcAuthError(exc.code, f"HTTP {exc.code}: {msg}") from exc
        if exc.code == 400 and isinstance(obj, dict) and isinstance(obj.get("error"), str):
            raise _SvcClientError(400, msg) from exc
        if exc.code == 404 and isinstance(obj, dict) and isinstance(obj.get("error"), str):
            if obj["error"] == "unknown route" or "routes" in obj:
                raise _SvcRouteMissing(msg) from exc
            raise _SvcClientError(404, msg) from exc
        raise OSError(f"HTTP {exc.code}: {msg}") from exc
    _svc_clear_neg()  # 一次成功请求即证明服务活着: 负缓存立即失效 (修复3)
    return data


def _service_headers(base: str, *, require_index: bool = False) -> dict:
    headers = {"User-Agent": _user_agent()}
    tok = os.environ.get("CV_SERVE_TOKEN")  # 与 cv serve --token 配对: 鉴权档热索引联动
    if tok:
        headers["X-Vault-Token"] = tok
    if _VAULT is not None and SVC_BASE == _DEFAULT_SVC and not os.environ.get("CV_VAULT_SVC"):
        if _serve_stamp() is None:
            raise OSError("所选 Vault 没有常驻服务记录")
        expected = vault_identity(Path(_VAULT))
        health = _svc_request(urllib.request.Request(base + "/healthz", headers=headers), 1.0)
        if not isinstance(health, dict) or health.get("vault_id") != expected:
            raise OSError("常驻服务与所选 Vault 不匹配")
        state = health.get("index_state")
        if require_index and state and state != "ready":
            msg = ("搜索索引加载失败，请从托盘重启服务" if state == "failed"
                   else "正在准备搜索索引，请稍后重试。项目和待办仍可使用。")
            raise _SvcClientError(503, msg)
        headers["X-Context-Vault-Id"] = expected
    return headers


def _svc_get(path: str, timeout: float = 0.5, *, require_index: bool = False):
    base = _resolve_base()
    req = urllib.request.Request(base + path, headers=_service_headers(base, require_index=require_index))
    return _svc_request(req, timeout)


def _svc_post(path: str, payload: dict, timeout: float = 2.0, *, require_index: bool = False):
    base = _resolve_base()
    headers = _service_headers(base, require_index=require_index)
    headers.update({"Content-Type": "application/json; charset=utf-8", "Origin": base})
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(base + path, data=raw, headers=headers, method="POST")
    return _svc_request(req, timeout)


def _format_memorize_text(res: dict, via_hot: bool = False) -> str:
    status = "已更新/去重复用" if res.get("existed") else "已写入"
    via = " (via 热索引)" if via_hot else ""
    pin_tag = " · 已置顶" if res.get("pinned") else ""
    lines = [
        f"{status}长期记忆 #{res['id']} [{res['kind']}] · 项目 {res.get('project') or 'manual'}{pin_tag}{via}"
    ]
    if res.get("superseded_id"):
        lines.append(f"  已标记推翻旧记忆: #{res['superseded_id']} (superseded_by=#{res['id']})")
    lines.append(f"  内容: {str(res.get('content') or '')[:300]}")
    return "\n".join(lines)


def _parse_int_strict(val, name: str) -> int:
    if isinstance(val, bool):
        raise ValueError(f"{name} 必须为整数, 不能是布尔值")
    try:
        return int(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"无效的 {name}: {val!r}") from exc


def _check_handoff_args(args_dict: dict) -> tuple[str | None, str | None]:
    raw_id = str(args_dict.get("id") or "").strip() or None
    raw_query = str(args_dict.get("query") or "").strip() or None
    if raw_id and raw_query:
        raise ValueError("id 与 query 不能同时传入: 请二选一 (按快照交接传 id，按任务交接传 query)")
    return raw_id, raw_query


def _format_handoff_text(res: dict, via_hot: bool = False) -> str:
    via = " · via 热索引" if via_hot else ""
    hdr = (
        f"[vault_handoff{via}] 快照 {res['id']} ({res.get('agent', '?')}"
        f" · 估算 {res.get('tokens_est', 0)}/{res.get('budget_tokens', 4000)} tok"
        f" · 附带记忆 {res.get('memories_count', 0)} 条)\n\n"
    )
    return hdr + str(res.get("brief") or "")


def _format_task_handoff_text(res: dict, via_hot: bool = False) -> str:
    via = " · via 热索引" if via_hot else ""
    ev_cnt = res.get("evidence_count")
    if ev_cnt is None:
        ev_items = res.get("evidence") or res.get("items") or []
        ev_cnt = len(ev_items) if isinstance(ev_items, list) else 0
    hdr = (
        f"[vault_handoff · 任务交接{via}] "
        f"估算 {res.get('tokens_est', 0)}/{res.get('budget_tokens', 4000)} tok"
        f" · 证据 {ev_cnt} 条"
        f" · 附带记忆 {res.get('memories_count', 0)} 条\n\n"
    )
    return hdr + str(res.get("brief") or "")


def _opt_int(val, default: int, *, lo: int | None = None, hi: int | None = None, name: str = "limit") -> int:
    """解析可选整数参数: None 视为未传回落 default, 其他按严格整数校验并可选钳制。"""
    if val is None:
        out = default
    else:
        out = _parse_int_strict(val, name)
    if lo is not None:
        out = max(lo, out)
    if hi is not None:
        out = min(hi, out)
    return out


def _via_service(name: str, args_dict: dict):
    """常驻服务活着时走热索引; 挂了/超时返回 None 回退文件扫描。
    4xx 业务/参数校验错 (HTTPError < 500) 直接转抛 ValueError, 绝不触发负缓存也不吞掉。"""
    try:
        if name == "vault_search":
            lim = _opt_int(args_dict.get("limit"), 5, lo=1, hi=200)  # limit<=0 → 1, None → 5 (修复4)
            bt = args_dict.get("budget_tokens")
            qs = _qs({
                "q": args_dict.get("query", ""),
                "limit": lim,
                "project": args_dict.get("project"),
                "agent": args_dict.get("agent"),
                "since": args_dict.get("since"),
                "no_decay": "1" if args_dict.get("no_decay") else None,
            })
            r = _svc_get(f"/search?{qs}", require_index=True)
            if not r.get("terms"):
                return "查询词太短"  # 与冷回退同口径: 参数无效不是一次真实搜索的无命中
            # 判空用服务端 total (截断前的真实命中数): limit=0 曾把真实命中报成"未命中" (二轮 mcp-6)
            if not r.get("total"):
                return f"未命中: {r['query']} (via 热索引)"
            folded = sum(int(h.get("folded", 0) or 0) for h in r.get("hits", []))
            suffix = f" (折叠 {folded} 个历史版本)" if folded else ""
            items = [
                f"  [{h['sid']}] {h['agent']} 得分={h['score']} — "
                f"{h.get('cwd', '?')} ({str(h.get('created_at', ''))[:10]})"
                for h in r["hits"]
            ]
            return _trim_by_budget(
                f"搜索 '{r['query']}' 命中 {r['total']} 个快照{suffix} (via 热索引):",
                items, "", bt,
            )
        if name == "vault_context":
            lim = _opt_int(args_dict.get("limit"), 3, lo=1, hi=200)  # 同修复4: 0/负数钳 1, None → 3
            bt = args_dict.get("budget_tokens")
            qs = _qs({
                "q": args_dict.get("query", ""),
                "limit": lim,
                "project": args_dict.get("project"),
                "agent": args_dict.get("agent"),
                "since": args_dict.get("since"),
                "no_decay": "1" if args_dict.get("no_decay") else None,
            })
            r = _svc_get(f"/context?{qs}", require_index=True)
            if not r.get("terms"):
                return "查询词太短"  # 与冷回退同口径
            if not r.get("total"):  # 截断前真实命中数, 同 mcp-6 口径
                return f"vault 中无相关上下文: {r['query']}"
            items = []
            for h in r["results"]:
                ver = f", 版本链 {h['versions']}" if h.get("versions", 1) > 1 else ""
                items.append(
                    f"\n--- 快照 {h['sid']} 块#{h['block']} ({h['role']}, "
                    f"cwd={h.get('cwd')}{ver}) 相关度={h['score']} ---\n{h['excerpt']}"
                )
            return _trim_by_budget(
                f"来自 context-vault 的相关历史上下文 (查询: '{r['query']}', via 热索引):",
                items,
                "\n(以上为历史会话摘录; 引用时注明来源快照)",
                bt,
            )
        if name == "vault_recent":
            lim = _opt_int(args_dict.get("limit"), 5, lo=1, hi=200)  # 与 /recent 服务端钳制同口径 (修复5)
            r = _svc_get(f"/recent?limit={lim}", require_index=True)
            rows = r.get("rows", []) if isinstance(r, dict) else r  # /recent 契约 {total, rows[]} (2026-11-01); 兼容旧数组形态
            lines = [f"最近 {len(rows)} 个快照 (via 热索引):"]
            for h in rows:
                lines.append(f"  [{h['sid']}] {h['agent']} 块={h.get('blocks')} "
                             f"入={h.get('tokens_in')} | {str(h.get('created_at', ''))[:19]}")
            return "\n".join(lines)
        if name == "vault_stats":
            full = _svc_get("/stats")
            r = full.get("stats") or {}
            usage = full.get("usage") or {}
            if not r and not usage.get("events_total"):
                return None  # 空库交冷路径输出一致的"账本为空"提示
            return _format_stats_text(r, full.get("owned"), usage=usage, via_hot=True)
        if name == "vault_memorize":
            payload = {
                "content": args_dict.get("content", ""),
                "kind": args_dict.get("kind") or "decision",
                "project": args_dict.get("project") or "manual",
                "pinned": bool(args_dict.get("pinned", False)),
                "source": "mcp",
            }
            if args_dict.get("supersedes") is not None:
                payload["supersedes"] = args_dict.get("supersedes")
            res = _svc_post("/memory/add", payload)
            return _format_memorize_text(res, via_hot=True)
        if name == "vault_evidence":
            raw_bt = args_dict.get("budget_tokens")
            bt = 2048 if raw_bt is None else _parse_budget_tokens(raw_bt)
            raw_lim = args_dict.get("limit")
            lim = 8 if raw_lim is None else max(1, min(_parse_int_strict(raw_lim, "limit"), 100))
            payload = {
                "query": args_dict.get("query", ""),
                "project": args_dict.get("project") or None,
                "agent": args_dict.get("agent") or None,
                "since": args_dict.get("since") or None,
                "limit": lim,
                "budget_tokens": bt,
                "include_memories": bool(args_dict.get("include_memories", False)),
                "include_history": bool(args_dict.get("include_history", False)),
            }
            res = _svc_post("/evidence/search", payload, timeout=3.0, require_index=True)
            sys.path.insert(0, str(Path(__file__).parent))
            from cv_evidence_service import format_evidence_text
            return format_evidence_text(res, via_hot=True, redact=bool(args_dict.get("redact", False)))
        if name == "vault_handoff":
            sid, query = _check_handoff_args(args_dict)
            raw_bt = args_dict.get("budget_tokens")
            bt = 4000 if raw_bt is None else _parse_budget_tokens(raw_bt)
            inc_mem = True if args_dict.get("include_memories") is None else bool(args_dict.get("include_memories"))
            if query:
                raw_lim = args_dict.get("limit")
                lim = 8 if raw_lim is None else max(1, min(_parse_int_strict(raw_lim, "limit"), 100))
                payload = {
                    "query": query,
                    "project": args_dict.get("project") or None,
                    "agent": args_dict.get("agent") or None,
                    "since": args_dict.get("since") or None,
                    "limit": lim,
                    "budget_tokens": bt,
                    "include_memories": inc_mem,
                    "redact": bool(args_dict.get("redact", False)),
                }
                res = _svc_post("/handoff/task", payload, timeout=3.0, require_index=True)
                return _format_task_handoff_text(res, via_hot=True)
            qs = _qs({
                "id": sid,
                "project": args_dict.get("project"),
                "budget_tokens": bt,
                "include_memories": "1" if inc_mem else "0",
            })
            res = _svc_get(f"/handoff?{qs}", timeout=2.0, require_index=True)
            return _format_handoff_text(res, via_hot=True)
    except _SvcRouteMissing:
        return None
    except _SvcAuthError as exc:
        strict_auth = name == "vault_evidence" or (
            name == "vault_handoff" and bool(str(args_dict.get("query") or "").strip())
        )
        if strict_auth:
            raise ValueError("常驻服务鉴权失败，已拒绝回退本地绕过 (请检查 CV_SERVE_TOKEN)") from exc
        _svc_mark_down()
        return None
    except _SvcClientError as exc:
        if name == "vault_handoff" and exc.code == 404:
            return f"未找到可用会话快照: {exc.msg}"
        raise ValueError(exc.msg) from exc
    except OSError:  # 连接拒绝/超时/401/403 = 服务失活或未鉴权: 记负缓存, TTL 内不再逐调用重试 (修复3)
        _svc_mark_down()
        return None
    except Exception as exc:
        if isinstance(exc, ValueError):
            raise
        _debug_log("_via_service", exc)
        return None
    return None  # vault_snapshot 等复杂工具直接走本地, 避免双实现漂移


_RO_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

_WRITE_ANNOTATIONS = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": False,
    "openWorldHint": False,
}

TOOLS = [
    {
        "name": "vault_search",
        "description": (
            "Search all locally archived session snapshots by keyword and return a ranked list of matching snapshots "
            "(ID, source agent, timestamp, token stats, and snippet). Use this to locate relevant past sessions before "
            "calling `vault_snapshot` or `vault_handoff`; for short inline excerpts use `vault_context`, and for curated "
            "long-term decisions use `vault_remember`. Read-only; supports filtering by project, agent, and time window. "
            "(查找相关历史会话和快照，返回排序后的快照列表；支持 project/agent/since 范围过滤)"
        ),
        "annotations": {"title": "Search Session Snapshots", **_RO_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "query": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Search keywords separated by spaces (搜索词，空格分隔多个关键词).",
                },
                "limit": {
                    "type": "integer",
                    "default": 5,
                    "minimum": 1,
                    "maximum": 50,
                    "description": "Maximum number of matching snapshots to return, from 1 to 50 (默认 5，返回快照数量上限).",
                },
                "project": {
                    "type": "string",
                    "description": "Optional project name or working directory filter, e.g. 'context-vault' (可选项目名或路径过滤).",
                },
                "agent": {
                    "type": "string",
                    "description": "Optional source agent filter, comma-separated, e.g. 'codex,claude,zcode,antigravity,dsh' (可选来源客户端过滤，逗号多选).",
                },
                "since": {
                    "type": "string",
                    "description": "Optional lower time bound such as '2026-11-01', '7d', or '24h' (可选起始时间下界).",
                },
                "no_decay": {
                    "type": "boolean",
                    "default": False,
                    "description": "When true, disables recency decay and ranks older history purely by lexical relevance (true = 关闭时间衰减，按纯相关性检索远期历史).",
                },
                "budget_tokens": {
                    "type": "integer",
                    "minimum": 100,
                    "maximum": 32000,
                    "description": "Optional output token budget cap; results exceeding the budget are trimmed from the tail (可选输出 token 预算上限，超出部分尾部裁剪).",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "vault_context",
        "description": (
            "Retrieve short, high-signal contextual excerpts around keyword hits across archived sessions without loading "
            "full transcripts. Use this when you need quick snippets of what was discussed about a topic; use `vault_evidence` "
            "when you need multi-source cited engineering evidence with provenance for debugging or verification. Read-only. "
            "(快速获取命中位置的简短摘录，跨快照检索最相关的上下文片段；支持 project/agent/since 过滤)"
        ),
        "annotations": {"title": "Retrieve Contextual Excerpts", **_RO_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "query": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Task, symbol, or topic keywords to match across session blocks (当前任务/问题关键词).",
                },
                "limit": {
                    "type": "integer",
                    "default": 3,
                    "minimum": 1,
                    "maximum": 30,
                    "description": "Maximum number of matched contextual excerpts to return, from 1 to 30 (默认 3，返回上下文摘录条数上限).",
                },
                "project": {
                    "type": "string",
                    "description": "Optional project name or working directory filter (可选项目名或路径过滤).",
                },
                "agent": {
                    "type": "string",
                    "description": "Optional source agent filter; supports standard aliases such as 'claude', 'codex', 'cursor' (可选来源客户端过滤，支持标准别名).",
                },
                "since": {
                    "type": "string",
                    "description": "Optional lower time bound such as '2026-11-01', '7d', or '24h' (可选起始时间下界).",
                },
                "no_decay": {
                    "type": "boolean",
                    "default": False,
                    "description": "When true, disables recency decay to retrieve older history purely by relevance (true = 关闭时间衰减，按纯相关性检索远期历史).",
                },
                "budget_tokens": {
                    "type": "integer",
                    "minimum": 100,
                    "maximum": 32000,
                    "description": "Optional token budget cap, e.g. 2000 or 4000; excess excerpts are trimmed from the tail (可选 token 预算上限，超出部分尾部裁剪).",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "vault_recent",
        "description": (
            "List the most recently captured session snapshots in the local Context Vault in reverse chronological order, "
            "including snapshot ID, source agent, timestamp, block count, token totals, completeness status, and working directory. "
            "Use this to discover recent sessions when you do not have a keyword or snapshot ID yet. Read-only. "
            "(按时间倒序列出 vault 中最近的会话快照，包含 ID、来源客户端、时间、token 与工作目录)"
        ),
        "annotations": {"title": "List Recent Snapshots", **_RO_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "limit": {
                    "type": "integer",
                    "default": 5,
                    "minimum": 1,
                    "maximum": 50,
                    "description": "Maximum number of recent snapshots to list, from 1 to 50 (默认 5，返回最近快照条数上限).",
                },
            },
        },
    },
    {
        "name": "vault_snapshot",
        "description": (
            "Inspect detailed metadata and opening live-context blocks for a single session snapshot by its snapshot ID "
            "(source agent, capture completeness, token/cache breakdown, block distribution, and live context preview). "
            "Obtain valid `cv_`-prefixed IDs from `vault_recent` or `vault_search`. Read-only. "
            "(查看单个快照的详情：来源、token、块分布与活上下文开头)"
        ),
        "annotations": {"title": "Inspect Snapshot Details", **_RO_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "id": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Exact snapshot ID starting with 'cv_' obtained from vault_recent or vault_search (快照 ID，cv_ 开头).",
                },
            },
            "required": ["id"],
        },
    },
    {
        "name": "vault_remember",
        "description": (
            "Query explicitly stored long-term memories (architectural decisions, project conclusions, user preferences, "
            "known pitfalls, and hard constraints). Call this at the start of a new task to check prior agreements before "
            "re-deciding. Returns active memories by default; set `include_history=true` to inspect superseded decision chains. Read-only. "
            "(检索明确保存的长期决策和记忆；默认只返回当前有效记忆，支持 project/since/kind 过滤)"
        ),
        "annotations": {"title": "Recall Long-Term Memories", **_RO_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Topic keywords such as 'RBAC design' or 'deploy target'; pass an empty string '' to list the latest active memories (主题关键词，空串返回最新有效记忆).",
                },
                "limit": {
                    "type": "integer",
                    "default": 6,
                    "minimum": 1,
                    "maximum": 200,
                    "description": "Maximum number of long-term memories to return, from 1 to 200 (默认 6，返回长期记忆条数上限).",
                },
                "kind": {
                    "type": "string",
                    "enum": ["decision", "preference", "pitfall", "constraint", "summary"],
                    "description": "Optional memory category filter: decision, preference, pitfall, constraint, or summary (可选按记忆类型过滤).",
                },
                "project": {
                    "type": "string",
                    "description": "Optional project name or path filter (可选按归属项目名或路径过滤).",
                },
                "since": {
                    "type": "string",
                    "description": "Optional lower time bound such as '2026-11-01', '7d', or '24h' (可选起始时间下界).",
                },
                "include_history": {
                    "type": "boolean",
                    "default": False,
                    "description": "When true, includes superseded older memories and their replacement links to trace decision evolution (true = 追溯决策演变链，含已推翻旧记忆).",
                },
                "budget_tokens": {
                    "type": "integer",
                    "minimum": 100,
                    "maximum": 32000,
                    "description": "Optional output token budget cap; entries beyond the cap are trimmed from the tail (可选 token 预算上限，超出部分尾部裁剪).",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "vault_memorize",
        "description": (
            "Persist a high-value decision, architectural constraint, pitfall lesson, user preference, or summary into the "
            "long-term local memory store. Append-only with explicit supersession (`supersedes`) to mark outdated memories "
            "without mutating original session snapshots. Use this only for durable conclusions worth recalling in future sessions. "
            "(将当前对话达成的高价值决策/架构红线/踩坑教训/用户偏好持久化到长期记忆库，支持置顶与 supersedes 显式推翻旧记忆，永不修改原快照)"
        ),
        "annotations": {"title": "Save Long-Term Memory", **_WRITE_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "content": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 2000,
                    "description": "Concise, self-contained memory statement of up to 2000 characters (记忆正文结论，简明清晰，不超过 2000 字符).",
                },
                "kind": {
                    "type": "string",
                    "enum": ["decision", "preference", "pitfall", "constraint", "summary"],
                    "default": "decision",
                    "description": "Memory category: decision, preference, pitfall, constraint, or summary (记忆类型，默认 decision).",
                },
                "project": {
                    "type": "string",
                    "default": "manual",
                    "description": "Project scope name that owns this memory, e.g. 'context-vault' (归属项目名，默认 manual).",
                },
                "pinned": {
                    "type": "boolean",
                    "default": False,
                    "description": "When true, pins this memory so it is prioritized in recall and rule compilation (true = 置顶优先返回并编入规则编译器).",
                },
                "supersedes": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Optional integer memory #id that this new entry supersedes; marks the old entry as superseded (可选被本条推翻的旧记忆 #id).",
                },
            },
            "required": ["content"],
        },
    },
    {
        "name": "vault_evidence",
        "description": (
            "Gather multiple provenance-cited engineering evidence items across past sessions when debugging bugs, "
            "reusing prior solutions, investigating root causes, or auditing previous verification runs. Each item includes "
            "snapshot ID, block index, timestamp provenance, and token-budget trimming. Read-only. "
            "(在处理 Bug、复用历史方案、追查根因、分析过去尝试及验证过程时，获取多条具有出处的工程证据，含快照/块/时间出处与预算裁剪)"
        ),
        "annotations": {"title": "Gather Cited Engineering Evidence", **_RO_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "query": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Bug symptom, error message, subsystem, or engineering question to investigate (任务/问题/排障关键词).",
                },
                "project": {
                    "type": "string",
                    "description": "Optional project name or directory filter (可选项目名或路径过滤).",
                },
                "agent": {
                    "type": "string",
                    "description": "Optional comma-separated source agent filter, e.g. 'codex,claude,zcode,antigravity,dsh' (可选来源客户端过滤，逗号多选).",
                },
                "since": {
                    "type": "string",
                    "description": "Optional lower time bound such as '2026-11-01', '7d', or '24h' (可选起始时间下界).",
                },
                "limit": {
                    "type": "integer",
                    "default": 8,
                    "minimum": 1,
                    "maximum": 50,
                    "description": "Maximum number of cited evidence items to return, from 1 to 50 (返回证据条数上限，默认 8).",
                },
                "budget_tokens": {
                    "type": "integer",
                    "default": 2048,
                    "minimum": 200,
                    "maximum": 32000,
                    "description": "Token budget for the assembled evidence bundle, 200..32000 (证据上下文 token 预算，默认 2048).",
                },
                "include_memories": {
                    "type": "boolean",
                    "default": False,
                    "description": "When true, appends relevant active long-term memories alongside session evidence (是否同时附带相关活跃长期记忆).",
                },
                "include_history": {
                    "type": "boolean",
                    "default": False,
                    "description": "When true, includes superseded or historical versions in memory/evidence results (是否包含历史版本或已推翻项).",
                },
                "redact": {
                    "type": "boolean",
                    "default": False,
                    "description": "When true, redacts common API keys, bearer tokens, and private keys before returning text (是否自动脱敏常见 API Key/Token/私钥).",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "vault_handoff",
        "description": (
            "Generate a token-budgeted context handoff brief for another session or AI agent. Supports three modes: "
            "(1) pass `id` for a 5-slot snapshot handoff, (2) pass `query` for cross-session task handoff synthesis "
            "(`id` and `query` are mutually exclusive / id 与 query 互斥), or (3) pass `project_id` for a trusted "
            "project-level continuity handoff. Read-only. "
            "(将当前任务上下文交接给其他会话或 Agent：传 id 按快照五槽位交接，传 query 按任务跨会话组装交接包，id 与 query 互斥；传 project_id 生成项目级可信交接包)"
        ),
        "annotations": {"title": "Build Cross-Agent Handoff Brief", **_RO_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "id": {
                    "type": "string",
                    "description": "Optional snapshot ID (starts with 'cv_') for single-snapshot handoff; mutually exclusive with 'query'; if omitted, selects the latest main session for the project (可选快照 ID，cv_ 开头，与 query 互斥).",
                },
                "query": {
                    "type": "string",
                    "description": "Optional task description to synthesize a cross-session handoff bundle; mutually exclusive with 'id' (可选任务描述，按任务跨会话组装交接包，与 id 互斥).",
                },
                "project": {
                    "type": "string",
                    "description": "Optional project name or path used to locate the latest session or scope evidence and memories (可选项目名或路径).",
                },
                "project_id": {
                    "type": "string",
                    "description": "Optional stable managed project ID to generate a trusted project-level handoff package (可选稳定项目 ID，启用项目级可信交接包).",
                },
                "workstream": {
                    "type": "string",
                    "description": "Optional workstream name or ID; applies only in project_id mode (可选工作线名称或 ID，仅 project_id 模式生效).",
                },
                "task_id": {
                    "type": "string",
                    "description": "Optional single task ID (starts with 'tsk_') to focus the handoff; applies only in project_id mode (可选指定单个任务 ID，仅 project_id 模式生效).",
                },
                "confirmed_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "When true, includes only user-confirmed records; applies only in project_id mode (true = 仅含用户已确认记录，仅 project_id 模式生效).",
                },
                "agent": {
                    "type": "string",
                    "description": "Optional source agent filter; applies only in query mode (可选来源客户端过滤，仅 query 模式生效).",
                },
                "since": {
                    "type": "string",
                    "description": "Optional lower time bound such as '2026-11-01', '7d', or '24h'; applies only in query mode (可选起始时间下界，仅 query 模式生效).",
                },
                "limit": {
                    "type": "integer",
                    "default": 8,
                    "minimum": 1,
                    "maximum": 50,
                    "description": "Optional maximum evidence items to synthesize in query mode, 1..50 (可选证据上限，默认 8，仅 query 模式生效).",
                },
                "budget_tokens": {
                    "type": "integer",
                    "default": 4000,
                    "minimum": 200,
                    "maximum": 32000,
                    "description": "Token budget for the generated handoff brief, 200..32000 (简报 token 预算，200..32000，默认 4000).",
                },
                "include_memories": {
                    "type": "boolean",
                    "default": True,
                    "description": "When true, appends active project long-term memories to the handoff brief (是否在末尾附带当前项目活跃记忆，默认 true).",
                },
                "redact": {
                    "type": "boolean",
                    "default": False,
                    "description": "When true, redacts common API keys, tokens, and private keys; applies in query and project_id modes (是否自动脱敏常见敏感凭据).",
                },
            },
        },
    },
    {
        "name": "vault_stats",
        "description": (
            "Return a local multi-agent token ledger and vault summary, including 5-hour and 24-hour usage windows, "
            "prompt cache hit rates, lifetime savings, and archived snapshot counts. Takes no parameters. Read-only. "
            "(token 账本与快照库汇总：本地多端直采 5h/24h 窗口、缓存命中率与快照数)"
        ),
        "annotations": {"title": "Get Vault & Token Ledger Stats", **_RO_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {},
        },
    },
    {
        "name": "vault_project_list",
        "description": (
            "List locally managed and auto-detected projects along with their workstreams, aliases, and recent activity. "
            "Use this to discover valid `project` or `project_id` identifiers before calling `vault_resume` or `vault_task_list`. "
            "Read-only and scoped by the user's local MCP `allowed_projects` policy. "
            "(列出本地受管项目与自动识别的项目及工作线，只读，受本地 MCP 允许项目范围限制)"
        ),
        "annotations": {"title": "List Projects & Workstreams", **_RO_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "include_archived": {
                    "type": "boolean",
                    "default": False,
                    "description": "When true, includes archived or inactive projects in the returned list (true = 包含已归档项目，默认 false).",
                },
                "limit": {
                    "type": "integer",
                    "default": 20,
                    "minimum": 1,
                    "maximum": 50,
                    "description": "Maximum number of projects to return, from 1 to 50 (返回项目数上限，1..50，默认 20).",
                },
            },
        },
    },
    {
        "name": "vault_resume",
        "description": (
            "Restore continuity context for a specific project (and optional workstream): latest progress, confirmed user "
            "requirements, open tasks, active blockers, and last conversation source. Call this when resuming work in a "
            "new chat or switching AI tools. Read-only; historical reports are informational and never count as fresh user acceptance. "
            "(读取指定项目及可选工作线的最近进度、用户要求、待办、阻塞与上次对话来源；只读，不将历史汇报当作验收或新授权)"
        ),
        "annotations": {"title": "Resume Project Continuity", **_RO_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "project": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Project ID, confirmed alias, unique project name, or full local directory path (项目 ID、已确认别名、唯一项目名或完整目录).",
                },
                "workstream": {
                    "type": "string",
                    "description": "Optional workstream name or ID to narrow the resumed context (可选工作线名称或 ID).",
                },
                "budget_tokens": {
                    "type": "integer",
                    "default": 2500,
                    "minimum": 200,
                    "maximum": 32000,
                    "description": "Optional token budget cap for the resumed brief, 200..32000 (可选 token 预算上限，默认 2500).",
                },
            },
            "required": ["project"],
        },
    },
    {
        "name": "vault_task_list",
        "description": (
            "List cross-agent shared tasks filtered by project, workstream, and task status (todo, in_progress, blocked, "
            "paused, done, cancelled). Returns task IDs (`tsk_...`), revision numbers, priorities, and status notes for "
            "coordination across AI coding tools. Read-only. "
            "(按项目、工作线和状态查询跨 AI 共享待办，返回任务 ID、版本号与进展，只读)"
        ),
        "annotations": {"title": "List Shared Tasks", **_RO_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "project": {
                    "type": "string",
                    "description": "Optional project ID, confirmed alias, unique project name, or full directory path (可选项目 ID、已确认别名、唯一项目名或完整目录).",
                },
                "workstream": {
                    "type": "string",
                    "description": "Optional workstream name or ID filter (可选工作线名称或 ID).",
                },
                "status": {
                    "type": "string",
                    "description": "Optional comma-separated status filter: todo, in_progress, blocked, paused, done, cancelled (可选状态过滤，逗号多选).",
                },
                "limit": {
                    "type": "integer",
                    "default": 20,
                    "minimum": 1,
                    "maximum": 100,
                    "description": "Maximum number of tasks to return, from 1 to 100 (返回任务上限，1..100，默认 20).",
                },
                "budget_tokens": {
                    "type": "integer",
                    "default": 2000,
                    "minimum": 200,
                    "maximum": 32000,
                    "description": "Optional output token budget cap for the formatted task list, 200..32000 (可选输出 token 预算上限，默认 2000).",
                },
            },
        },
    },
    {
        "name": "vault_task_create",
        "description": (
            "Create a new cross-agent shared task under a managed project. Disabled by default by local permission policy "
            "unless the user explicitly enables `tasks_only` mode. Supports `idempotency_key` to prevent duplicate creation "
            "on retries; never fabricates user confirmation or acceptance. "
            "(在指定项目下创建共享待办；默认受本地权限策略禁用，需用户显式开启 tasks_only；支持幂等键，不能伪造用户确认或验收)"
        ),
        "annotations": {"title": "Create Shared Task", **_WRITE_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "project": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Project ID, confirmed alias, unique project name, or full local directory path (项目 ID、已确认别名、唯一项目名或完整目录).",
                },
                "title": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Concise action-oriented task title (任务标题).",
                },
                "workstream": {
                    "type": "string",
                    "description": "Optional workstream name or ID to attach the task to (可选工作线名称或 ID).",
                },
                "description": {
                    "type": "string",
                    "description": "Optional detailed task description, acceptance criteria, or context (可选详细说明).",
                },
                "priority": {
                    "type": "string",
                    "enum": ["low", "normal", "high", "critical"],
                    "default": "normal",
                    "description": "Task priority level: low, normal, high, or critical (任务优先级，默认 normal).",
                },
                "source_agent": {
                    "type": "string",
                    "default": "mcp",
                    "description": "Identifier of the calling agent creating this task, e.g. 'claude', 'codex', or 'mcp' (发起创建的客户端标识，默认 mcp).",
                },
                "source_snapshot": {
                    "type": "string",
                    "description": "Optional source snapshot ID (cv_...) for provenance tracking (可选来源快照 ID).",
                },
                "source_block": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Optional 0-based message block index inside source_snapshot (可选来源消息块号，0 起).",
                },
                "idempotency_key": {
                    "type": "string",
                    "description": "Optional caller-supplied deduplication key so retries do not create duplicate tasks (可选幂等键，重试不会重复创建).",
                },
            },
            "required": ["project", "title"],
        },
    },
    {
        "name": "vault_task_update",
        "description": (
            "Update an existing shared task's status, title, description, blocker reason, or progress note. Disabled by "
            "default unless the user enables local `tasks_only` policy. Supports `expected_revision` optimistic locking "
            "and strictly refuses to overwrite user-confirmed tasks or fabricate acceptance. "
            "(更新指定共享待办状态与进展；默认受本地权限策略禁用；支持 expected_revision 乐观锁；禁止覆盖用户已确认任务或伪造验收)"
        ),
        "annotations": {"title": "Update Shared Task", **_WRITE_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "task_id": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Target task ID starting with 'tsk_' obtained from vault_task_list or vault_task_create (任务 ID，tsk_ 开头).",
                },
                "expected_revision": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Optional optimistic-concurrency revision number to guard against stale overwrites (可选乐观锁版本号).",
                },
                "status": {
                    "type": "string",
                    "enum": ["todo", "in_progress", "blocked", "paused", "done", "cancelled"],
                    "description": "Updated task lifecycle status: todo, in_progress, blocked, paused, done, or cancelled (更新后的任务状态).",
                },
                "title": {
                    "type": "string",
                    "description": "Optional revised task title (可选修改后的任务标题).",
                },
                "description": {
                    "type": "string",
                    "description": "Optional revised task description (可选修改后的详细说明).",
                },
                "blocked_reason": {
                    "type": "string",
                    "description": "Optional explanation of what is blocking the task, typically set when status is 'blocked' (可选阻塞原因说明).",
                },
                "note": {
                    "type": "string",
                    "description": "Optional changelog or progress note recorded with this update (本次变更说明).",
                },
                "source_agent": {
                    "type": "string",
                    "default": "mcp",
                    "description": "Identifier of the calling agent performing the update, e.g. 'claude', 'codex', or 'mcp' (发起变更的客户端标识，默认 mcp).",
                },
                "source_snapshot": {
                    "type": "string",
                    "description": "Optional source snapshot ID (cv_...) linking this update to a conversation (可选来源快照 ID).",
                },
                "source_block": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Optional 0-based message block index inside source_snapshot (可选来源消息块号，0 起).",
                },
            },
            "required": ["task_id"],
        },
    },
    {
        "name": "vault_work_report",
        "description": (
            "Submit a structured work-progress or verification event for a project/task to keep cross-agent continuity "
            "accurate. Disabled by default unless the user explicitly enables local `tasks_only` policy. Supports "
            "per-project authorization and `idempotency_key`; reports without real tool_result evidence are marked "
            "unverified, and fabricating user acceptance or restarting paused workstreams is forbidden. "
            "(主动提交结构化工作事件汇报；默认受本地权限策略禁用，需显式开启 tasks_only；无真实工具输出证据时记为未验证汇报；禁止伪造验收或重启已暂停工作线)"
        ),
        "annotations": {"title": "Submit Structured Work Report", **_WRITE_ANNOTATIONS},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "project": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Project ID, confirmed alias, unique project name, or full local directory path (项目 ID、已确认别名、唯一项目名或完整目录).",
                },
                "workstream": {
                    "type": "string",
                    "description": "Optional workstream name or ID (可选工作线名称或 ID).",
                },
                "task": {
                    "type": "string",
                    "description": "Optional task ID ('tsk_...') or exact task title associated with this report (可选任务 ID 或任务标题).",
                },
                "event": {
                    "type": "string",
                    "enum": [
                        "task_started",
                        "task_progressed",
                        "partial_completion",
                        "completion_reported",
                        "task_blocked",
                        "task_paused",
                        "decision_made",
                        "failure_reported",
                        "next_step_suggested",
                        "verification_passed",
                        "verification_failed",
                    ],
                    "description": "Structured work event type; never use this to fabricate user acceptance (工作事件类型，严禁伪造用户验收).",
                },
                "summary": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Concise factual summary of work performed, findings, or verification outcome (简明工作进展摘要).",
                },
                "evidence": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "snapshot_id": {
                                "type": "string",
                                "description": "Snapshot ID (cv_...) containing the referenced tool output block (引用证据所在的快照 ID).",
                            },
                            "block": {
                                "type": "integer",
                                "minimum": 0,
                                "description": "0-based index of the tool_result block within snapshot_id (快照内 tool_result 块号，0 起).",
                            },
                        },
                        "required": ["snapshot_id", "block"],
                    },
                    "description": "Optional list of provenance citations; only genuine tool_result blocks qualify as structured verification evidence (可选证据引用列表，仅真实 tool_result 块可构成结构化验证).",
                },
                "next_step": {
                    "type": "string",
                    "description": "Optional recommended next action for the next session or agent (可选下一步建议).",
                },
                "source_agent": {
                    "type": "string",
                    "default": "mcp",
                    "description": "Identifier of the calling agent submitting the report, e.g. 'claude', 'codex', or 'mcp' (发起汇报的客户端标识，默认 mcp).",
                },
                "idempotency_key": {
                    "type": "string",
                    "description": "Optional caller-supplied deduplication key so retries do not write duplicate events (可选幂等键，重试不会重复写入).",
                },
            },
            "required": ["project", "event", "summary"],
        },
    },
]


def t_remember(vault: Path, query: str, limit: int, include_history: bool = False,
               budget_tokens: int | None = None, project: str | None = None,
               since: str | None = None, kind: str | None = None) -> str:
    limit = max(1, min(int(limit), 200))
    ms = None
    if not _svc_skip():  # 负缓存生效时不重复探活 (修复3)
        try:  # 常驻服务热路径
            qs = _qs({
                "q": query,
                "limit": limit,
                "history": "1" if include_history else None,
                "kind": kind,
                "project": project,
                "since": since,
            })
            r = _svc_get(f"/memory?{qs}")
            ms = r["memories"]
        except _SvcRouteMissing:
            pass
        except _SvcClientError as exc:
            raise ValueError(exc.msg) from exc
        except OSError:  # 服务失活/401/403: 记负缓存再走本地 (修复3)
            _svc_mark_down()
        except Exception as exc:
            _debug_log("t_remember", exc)
    if ms is None:
        ms = _local_memory(vault, query, limit, include_history,
                           project=project, since=since, kind=kind)
    if not ms:
        return f"vault 中没有关于「{query}」的记忆。可先运行: python tools/cv.py memory extract 或通过 vault_memorize 写入。"
    items = []
    for m in ms:
        snap_raw = str(m.get("snapshot") or "")
        if snap_raw == "mcp":
            src_lbl = "Agent 录入"
        elif snap_raw == "manual":
            src_lbl = "手动录入"
        elif snap_raw:
            src_lbl = f"快照 {snap_raw[:18]}"
        else:
            src_lbl = "未知来源"
        provenance = f"项目 {m.get('project') or '?'} · {src_lbl}"
        if m.get("block_idx") is not None:
            provenance += f" 块#{m['block_idx']}"
        if m.get("event_ts"):
            provenance += f" · {str(m['event_ts'])[:16]}"
        status = m.get("status") or "active"
        pin_tag = " [置顶]" if m.get("pinned") else ""
        tag = "" if status == "active" else f" [已推翻 ← 见 #{m.get('superseded_by')}]"
        conf = f" · 置信 {m['confidence']:.1f}" if m.get("confidence") else ""
        id_part = f"#{m['id']} " if m.get("id") is not None else ""
        items.append(f"  [{id_part}{m['kind']}]{pin_tag}{tag} {m['content'][:200]}\n"
                     f"      ({provenance}{conf})")
    header = (f"跨会话记忆 ({query}) — 来自 context-vault 的长期记忆"
              + (" (含历史演变链):" if include_history else " (仅当前有效记忆):"))
    return _trim_by_budget(
        header,
        items,
        "引用时注明记忆 #id 或来源快照; 如需纠正旧结论可调用 vault_memorize(supersedes=#id)。",
        budget_tokens,
        hard_cap=9000,
    )


def _local_memory(vault: Path, query: str, limit: int, include_history: bool = False,
                  project: str | None = None, since: str | None = None,
                  kind: str | None = None) -> list:
    sys.path.insert(0, str(Path(__file__).parent))
    import cv_memory
    return cv_memory.memory_search_api(
        vault, query, limit, kind=kind, include_history=include_history,
        project=project, since=since,
    )


def t_memorize(args_vault: Path, content: str, kind: str = "decision",
               project: str = "manual", pinned: bool = False,
               supersedes: int | None = None) -> str:
    sys.path.insert(0, str(Path(__file__).parent))
    import cv_memory
    res = cv_memory.memory_add_manual(
        args_vault,
        content,
        kind=kind,
        project=project,
        pinned=pinned,
        supersedes=supersedes,
        source="mcp",
    )
    return _format_memorize_text(res, via_hot=False)


def t_evidence(args_vault: Path, query: str, *, project: str | None = None,
               agent: str | None = None, since: str | None = None,
               limit: int = 8, budget_tokens: int = 2048,
               include_memories: bool = False, include_history: bool = False,
               redact: bool = False) -> str:
    sys.path.insert(0, str(Path(__file__).parent))
    from cv_evidence_service import format_evidence_text, search_vault_evidence
    res = search_vault_evidence(
        args_vault,
        query,
        project=project,
        agent=agent,
        since=since,
        limit=limit,
        budget_tokens=budget_tokens,
        include_memories=include_memories,
        include_history=include_history,
    )
    return format_evidence_text(res, via_hot=False, redact=redact)


def t_handoff(args_vault: Path, sid: str | None = None, project: str | None = None,
              budget_tokens: int = 4000, include_memories: bool = True,
              *, query: str | None = None, agent: str | None = None,
              since: str | None = None, limit: int = 8,
              redact: bool = False, project_id: str | None = None,
              workstream: str | None = None, task_id: str | None = None,
              confirmed_only: bool = False) -> str:
    sys.path.insert(0, str(Path(__file__).parent))
    if project_id:
        import cv_handoff_project as HP
        import cv_mcp_policy as MP
        import cv_project_hub as PH
        proj = PH.resolve_project_scope(args_vault, project_id, read_only=True)
        MP.assert_mcp_project_allowed(args_vault, proj["project_id"])
        res = HP.build_project_handoff(
            args_vault,
            proj["project_id"],
            workstream_ref=workstream,
            task_id=task_id,
            confirmed_only=confirmed_only,
            include_unverified=not confirmed_only,
            include_memories=include_memories,
            budget_tokens=budget_tokens,
            redact=bool(redact),
            fmt="markdown",
        )
        return str(res.get("brief") or "")
    if query:
        from cv_evidence_service import build_task_handoff_api
        res = build_task_handoff_api(
            args_vault,
            query,
            project=project,
            agent=agent,
            since=since,
            limit=limit,
            budget_tokens=budget_tokens,
            include_memories=include_memories,
            redact=redact,
        )
        return _format_task_handoff_text(res, via_hot=False)
    from cv_core import SnapshotNotFound
    from cv_migrate import build_handoff_api
    try:
        res = build_handoff_api(
            args_vault,
            sid=sid,
            project=project,
            budget_tokens=budget_tokens,
            include_memories=include_memories,
        )
    except SnapshotNotFound as exc:
        return f"未找到可用会话快照: {exc}"
    return _format_handoff_text(res, via_hot=False)


def t_project_list(vault: Path, *, include_archived: bool = False, limit: int = 20) -> str:
    sys.path.insert(0, str(Path(__file__).parent))
    import cv_mcp_policy as MP
    import cv_project_hub as PH
    pol = MP.get_mcp_policy(vault)
    allowed = pol["allowed_projects"] or None
    lim = max(1, min(_parse_int_strict(limit, "limit"), 50))
    items = PH.list_projects(vault, include_archived=include_archived, allowed_project_ids=allowed, read_only=True)[:lim]
    if not items:
        return "当前没有可见项目。"
    lines = [f"可见项目 ({len(items)} 个):"]
    for p in items:
        tag = "[自动识别] " if p["is_auto"] else ""
        ws = [w["name"] for w in p["workstreams"] if not w["archived"]]
        ws_s = f" | 工作线: {', '.join(ws)}" if ws else ""
        lines.append(f"  - {tag}{p['display_name']} (project_id={p['project_id']}) · 会话 {p['session_count']}{ws_s}")
    return "\n".join(lines)


def t_resume(vault: Path, project: str, *, workstream: str | None = None, budget_tokens: int | None = 2500) -> str:
    sys.path.insert(0, str(Path(__file__).parent))
    import cv_mcp_policy as MP
    import cv_project_hub as PH
    import cv_resume as R
    pol = MP.get_mcp_policy(vault)
    allowed = pol["allowed_projects"] or None
    proj = PH.resolve_project_scope(vault, project, read_only=True)
    MP.assert_mcp_project_allowed(vault, proj["project_id"])
    st = R.build_resume_state(vault, proj["project_id"], workstream_ref=workstream, session_limit=1, allowed_project_ids=allowed)
    ws_s = f" / 工作线: {st['workstream']['name']}" if st.get("workstream") else ""
    hdr = f"继续工作 — {st['project']['display_name']} ({st['project']['project_id']}){ws_s}"
    items = []
    lt = st.get("last_turn")
    if lt:
        u = f"#{lt['user']['block']} {lt['user']['text']}" if lt.get("user") else "未记录"
        a = f"#{lt['assistant']['block']} {lt['assistant']['text']}" if lt.get("assistant") else "尚无回复"
        items.append(f"上次对话 [来源: {lt['snapshot_id']} · {lt['agent']} · {lt['created_at']}]:\n  用户要求: {u}\n  AI 回复: {a}")
    else:
        items.append("上次对话: 暂未记录")
    for label, rows in (
        ("正在进行", st["in_progress"]),
        ("等待处理", st["todo_items"]),
        ("已暂停", st["paused_items"]),
        ("最近完成", st["recent_done"]),
    ):
        if rows:
            lines = [f"{label}:"]
            for t in rows[:6]:
                lines.append(f"  - {t['task_id']} (rev={t['revision']}) {t['title']} [验证:{t['verification_status']} 验收:{t['acceptance_status']}]")
            items.append("\n".join(lines))
    if st["blockers"]:
        items.append("当前阻塞:\n" + "\n".join(f"  - {b['text']}" for b in st["blockers"][:5]))
    if st["requirements"]:
        items.append("已确认要求:\n" + "\n".join(f"  - {r['content']} [来源:{r['source_snapshot'] or '手动'}]" for r in st["requirements"][:5]))
    if st["decisions"]:
        items.append("重要决定:\n" + "\n".join(f"  - {d['content']}" for d in st["decisions"][:5]))
    return _trim_by_budget(hdr, items, "说明：历史摘录与 AI 汇报不代表新的执行授权或用户验收。", budget_tokens)


def t_task_list(vault: Path, *, project: str | None = None, workstream: str | None = None,
                status: str | None = None, limit: int = 20, budget_tokens: int | None = 2000) -> str:
    sys.path.insert(0, str(Path(__file__).parent))
    import cv_mcp_policy as MP
    import cv_project_hub as PH
    import cv_tasks as T
    pol = MP.get_mcp_policy(vault)
    allowed = pol["allowed_projects"] or None
    pref = None
    if project:
        proj = PH.resolve_project_scope(vault, project, read_only=True)
        MP.assert_mcp_project_allowed(vault, proj["project_id"])
        pref = proj["project_id"]
    lim = max(1, min(_parse_int_strict(limit, "limit"), 100))
    rows = T.list_tasks(vault, project_ref=pref, workstream_ref=workstream, status=status, allowed_project_ids=allowed, limit=lim)
    if not rows:
        return "当前条件下没有待办任务。"
    items = [
        f"  - [{t['status_label']}] {t['task_id']} (rev={t['revision']} · proj={t['project_id']}) {t['title']}"
        + (f" | 阻塞: {t['blocked_reason']}" if t.get("blocked_reason") else "")
        + (f" | 来源: {t['source_snapshot']}" if t.get("source_snapshot") else "")
        for t in rows
    ]
    return _trim_by_budget(f"共享待办 ({len(rows)} 条):", items, "", budget_tokens)


def t_task_create(vault: Path, args_dict: dict) -> str:
    sys.path.insert(0, str(Path(__file__).parent))
    import cv_mcp_policy as MP
    import cv_project_hub as PH
    import cv_tasks as T
    MP.assert_mcp_task_write_allowed(vault)
    proj = PH.resolve_project_scope(vault, str(args_dict.get("project") or ""), read_only=True)
    if proj.get("archived"):
        raise ValueError(f"项目「{proj['display_name']}」已归档，请先在项目中心恢复后再创建待办")
    MP.assert_mcp_project_allowed(vault, proj["project_id"])
    t = T.create_task(
        vault,
        proj["project_id"],
        str(args_dict.get("title") or ""),
        workstream_ref=str(args_dict.get("workstream") or ""),
        description=str(args_dict.get("description") or ""),
        priority=str(args_dict.get("priority") or "normal"),
        source_agent=str(args_dict.get("source_agent") or "mcp"),
        source_snapshot=str(args_dict.get("source_snapshot") or ""),
        source_block=args_dict.get("source_block"),
        source_kind="mcp",
        idempotency_key=str(args_dict.get("idempotency_key") or ""),
        actor="agent",
    )
    dup = "（幂等复用）" if t.get("deduplicated") else ""
    return f"已创建共享待办 {t['task_id']} (rev={t['revision']}){dup}: {t['title']} [项目:{t['project_id']}]"


def t_task_update(vault: Path, args_dict: dict) -> str:
    sys.path.insert(0, str(Path(__file__).parent))
    import cv_mcp_policy as MP
    import cv_project_hub as PH
    import cv_tasks as T
    MP.assert_mcp_task_write_allowed(vault)
    tid = str(args_dict.get("task_id") or "").strip()
    existing = T.get_task(vault, tid, read_only=True)
    if not existing:
        raise ValueError(f"未找到任务: {tid}")
    proj = PH.resolve_project_scope(vault, existing["project_id"], read_only=True)
    if proj.get("archived"):
        raise ValueError(f"项目「{proj['display_name']}」已归档，已拒绝通过 MCP 修改其待办")
    MP.assert_mcp_project_allowed(vault, existing["project_id"])
    t = T.update_task(
        vault,
        tid,
        expected_revision=args_dict.get("expected_revision"),
        status=args_dict.get("status"),
        title=args_dict.get("title"),
        description=args_dict.get("description"),
        blocked_reason=args_dict.get("blocked_reason"),
        note=str(args_dict.get("note") or ""),
        source_agent=str(args_dict.get("source_agent") or "mcp"),
        source_snapshot=str(args_dict.get("source_snapshot") or ""),
        source_block=args_dict.get("source_block"),
        actor="agent",
    )
    return f"已更新共享待办 {t['task_id']} → [{t['status_label']}] (rev={t['revision']})"


def t_work_report(vault: Path, args_dict: dict) -> str:
    sys.path.insert(0, str(Path(__file__).parent))
    import cv_autotrack as AT
    res = AT.submit_work_report(
        vault,
        project=str(args_dict.get("project") or ""),
        workstream=str(args_dict.get("workstream") or ""),
        task=str(args_dict.get("task") or ""),
        event=str(args_dict.get("event") or ""),
        summary=str(args_dict.get("summary") or ""),
        evidence=args_dict.get("evidence") if isinstance(args_dict.get("evidence"), list) else None,
        next_step=str(args_dict.get("next_step") or ""),
        source_agent=str(args_dict.get("source_agent") or "mcp"),
        idempotency_key=str(args_dict.get("idempotency_key") or ""),
    )
    dup = "（幂等复用）" if res.get("deduplicated") else ""
    return (
        f"已记录工作汇报 {res['event_id']}{dup} "
        f"[项目:{res['project_id']} · 验证:{res.get('verification_status', 'unverified')} · 验收:pending]"
    )


def dispatch(name: str, args_dict: dict, vault: Path) -> str:
    # 优先走常驻服务热索引 (cv serve); 失活自动回退本地文件扫描 — 常驻只是加速, 不是依赖
    global _VAULT
    _VAULT = vault  # 供 _resolve_base 读 vault/serve.json 发现服务实际地址
    if "budget_tokens" in args_dict:
        _parse_budget_tokens(args_dict.get("budget_tokens"))
    if name == "vault_handoff":
        _check_handoff_args(args_dict)
    local_only = name in ("vault_project_list", "vault_resume", "vault_task_list", "vault_task_create", "vault_task_update", "vault_work_report") or (
        name == "vault_handoff" and bool(str(args_dict.get("project_id") or "").strip())
    )
    svc = None if (local_only or _svc_skip()) else _via_service(name, args_dict)  # 负缓存期内直接冷路径 (修复3)
    if svc is not None:
        return svc
    # 常驻服务未在线（零常驻纯 MCP 形态）：按需节流增量同步最新会话
    if not local_only or _svc_skip():
        _maybe_lazy_sync_cold(vault, name)
    elif name in _AUTO_SYNC_READ_TOOLS:
        # local_only 读工具未探活过服务时，快速核验 serve.json 指向服务是否真正在线（防止历史残留文件阻断懒同步）
        if not _serve_json_alive(vault):
            _maybe_lazy_sync_cold(vault, name)
    if name == "vault_search":
        return t_search(vault, args_dict.get("query", ""), _opt_int(args_dict.get("limit"), 5, lo=1, hi=200),
                        args_dict.get("budget_tokens"),
                        project=args_dict.get("project") or None,
                        agent=args_dict.get("agent") or None,
                        since=args_dict.get("since") or None,
                        no_decay=bool(args_dict.get("no_decay", False)))
    if name == "vault_context":
        return t_context(vault, args_dict.get("query", ""), _opt_int(args_dict.get("limit"), 3, lo=1, hi=200),
                         args_dict.get("budget_tokens"),
                         project=args_dict.get("project") or None,
                         agent=args_dict.get("agent") or None,
                         since=args_dict.get("since") or None,
                         no_decay=bool(args_dict.get("no_decay", False)))
    if name == "vault_recent":
        return t_recent(vault, _opt_int(args_dict.get("limit"), 5, lo=1, hi=200))
    if name == "vault_snapshot":
        return t_snapshot(vault, args_dict.get("id", ""))
    if name == "vault_remember":
        return t_remember(vault, args_dict.get("query", ""), _opt_int(args_dict.get("limit"), 6, lo=1, hi=200),
                          bool(args_dict.get("include_history", False)),
                          args_dict.get("budget_tokens"),
                          project=args_dict.get("project") or None,
                          since=args_dict.get("since") or None,
                          kind=args_dict.get("kind") or None)
    if name == "vault_memorize":
        return t_memorize(
            vault,
            args_dict.get("content", ""),
            kind=args_dict.get("kind") or "decision",
            project=args_dict.get("project") or "manual",
            pinned=bool(args_dict.get("pinned", False)),
            supersedes=args_dict.get("supersedes"),
        )
    if name == "vault_evidence":
        raw_bt = args_dict.get("budget_tokens")
        bt = 2048 if raw_bt is None else _parse_budget_tokens(raw_bt)
        raw_lim = args_dict.get("limit")
        lim = 8 if raw_lim is None else max(1, min(_parse_int_strict(raw_lim, "limit"), 100))
        return t_evidence(
            vault,
            args_dict.get("query", ""),
            project=args_dict.get("project") or None,
            agent=args_dict.get("agent") or None,
            since=args_dict.get("since") or None,
            limit=lim,
            budget_tokens=bt,
            include_memories=bool(args_dict.get("include_memories", False)),
            include_history=bool(args_dict.get("include_history", False)),
            redact=bool(args_dict.get("redact", False)),
        )
    if name == "vault_handoff":
        sid, query = _check_handoff_args(args_dict)
        raw_bt = args_dict.get("budget_tokens")
        bt = 4000 if raw_bt is None else _parse_budget_tokens(raw_bt)
        inc_mem = True if args_dict.get("include_memories") is None else bool(args_dict.get("include_memories"))
        raw_lim = args_dict.get("limit")
        lim = 8 if raw_lim is None else max(1, min(_parse_int_strict(raw_lim, "limit"), 100))
        return t_handoff(
            vault,
            sid=sid,
            project=args_dict.get("project") or None,
            budget_tokens=bt,
            include_memories=inc_mem,
            query=query,
            agent=args_dict.get("agent") or None,
            since=args_dict.get("since") or None,
            limit=lim,
            redact=(True if args_dict.get("redact") is None else bool(args_dict.get("redact"))) if args_dict.get("project_id") else bool(args_dict.get("redact", False)),
            project_id=args_dict.get("project_id") or None,
            workstream=args_dict.get("workstream") or None,
            task_id=args_dict.get("task_id") or None,
            confirmed_only=bool(args_dict.get("confirmed_only", False)),
        )
    if name == "vault_stats":
        return t_stats(vault)
    if name == "vault_project_list":
        return t_project_list(
            vault,
            include_archived=bool(args_dict.get("include_archived", False)),
            limit=20 if args_dict.get("limit") is None else args_dict.get("limit"),
        )
    if name == "vault_resume":
        return t_resume(
            vault,
            str(args_dict.get("project") or ""),
            workstream=args_dict.get("workstream") or None,
            budget_tokens=2500 if args_dict.get("budget_tokens") is None else args_dict.get("budget_tokens"),
        )
    if name == "vault_task_list":
        return t_task_list(
            vault,
            project=args_dict.get("project") or None,
            workstream=args_dict.get("workstream") or None,
            status=args_dict.get("status") or None,
            limit=20 if args_dict.get("limit") is None else args_dict.get("limit"),
            budget_tokens=2000 if args_dict.get("budget_tokens") is None else args_dict.get("budget_tokens"),
        )
    if name == "vault_task_create":
        return t_task_create(vault, args_dict)
    if name == "vault_task_update":
        return t_task_update(vault, args_dict)
    if name == "vault_work_report":
        return t_work_report(vault, args_dict)
    raise ValueError(f"未知工具: {name}")


# ---------------- JSON-RPC / stdio 主循环 ----------------

def handle(msg: dict, vault: Path) -> dict | None:
    if not isinstance(msg, dict):
        # 修复1: 合法 JSON 但非对象帧 ([1,2,3]/null/"str"/42) 无 id 可回显 — 忽略该帧。
        # 曾直接 msg.get(...) 抛 AttributeError 杀死整个 server, 单条坏帧毁掉整个 MCP 会话
        return None
    method = msg.get("method", "")
    mid = msg.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": PROTO,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": SERVER_INSTRUCTIONS}}
    if method == "notifications/initialized" or method.startswith("notifications/"):
        return None
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = msg.get("params", {})
        try:
            tool_name = params.get("name", "")
            text = dispatch(tool_name, params.get("arguments", {}) or {}, vault)
            cap = 131072 if tool_name in ("vault_handoff", "vault_evidence") else 12000
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": text[:cap]}], "isError": False}}
        except Exception as e:  # 工具错误按 MCP 规范返回 isError, 不炸 server
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": f"工具执行失败: {e}"}], "isError": True}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if mid is not None:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return None


def _safe_json_dumps(obj) -> str:
    """将响应序列化为合法 UTF-8 JSON 字符串（清理孤立 UTF-16 代理字符，防止 stdout 编码异常杀死进程）。"""
    raw = json.dumps(obj, ensure_ascii=False)
    return raw.encode("utf-8", "replace").decode("utf-8")


def main():
    try:  # 中文 Windows 管道默认 GBK, MCP 规范要求 UTF-8
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        # stdin 同样必须 UTF-8: 按 cp936 解码 UTF-8 中文 query 会产生孤立代理字符,
        # 响应写回 UnicodeEncodeError 直接杀死 server (全面测试 H3); 坏字节替换为
        # U+FFFD — 乱码 query 顶多搜不到, 不再致命
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(prog="context-vault-mcp")
    ap.add_argument("--vault", default=str(Path.cwd() / "vault"))
    args = ap.parse_args()
    vault = vault_dir(args)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        mid = msg.get("id") if isinstance(msg, dict) else None
        # server 无状态: 每次调用即时重扫快照目录, cv CLI 与 MCP 永远看到同一份资产
        try:
            resp = handle(msg, vault)
        except Exception as e:  # 修复1: 帧级异常兜底 — 任何单帧异常都不终止进程
            if mid is None:  # 无 id 可回显 (通知/坏帧): 静默忽略
                print(f"mcp_server: 已忽略无法处理的帧: {e}", file=sys.stderr)
                continue
            resp = {"jsonrpc": "2.0", "id": mid,
                    "error": {"code": -32603, "message": f"internal error: {e}"}}
        if resp is not None:
            try:
                out_line = _safe_json_dumps(resp) + "\n"
                sys.stdout.write(out_line)
                sys.stdout.flush()
            except (BrokenPipeError, OSError):
                break
            except Exception as e:
                print(f"mcp_server: 响应编码/写入失败: {e}", file=sys.stderr)
                if mid is not None:
                    try:
                        fallback = json.dumps(
                            {"jsonrpc": "2.0", "id": mid,
                             "error": {"code": -32603, "message": f"response serialization error: {e}"}},
                            ensure_ascii=True,
                        )
                        sys.stdout.write(fallback + "\n")
                        sys.stdout.flush()
                    except (BrokenPipeError, OSError):
                        break
                    except Exception:
                        pass


if __name__ == "__main__":
    main()
