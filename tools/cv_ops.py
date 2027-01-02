"""运维与可视化子系统 — 上游哨兵 (probe)、缓存预热 (warm)、切换守望 (watch) 与静态面板 (dashboard)。"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import zipfile
from pathlib import Path

from cv_ui import load_dashboard_html as _load_dashboard_html


from cv_core import cv_mod as _cv, user_agent  # noqa: E402


# ------------------------------------------------- probe: 上游可用性探测

def load_profiles() -> list:
    env = os.environ.get("CV_RELAY_PROFILES")
    if env:
        # 显式设置的环境变量优先于 ~/.headroom 文件 (覆盖语义): 测试/CI 传隔离配置时
        # 不得被真实机器的 profiles 文件反超, 误触真实上游 (复核员曾实际误发请求)
        return json.loads(env)
    p = _cv().HEADROOM_DIR / "switcher-profiles.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    print("提示: 未找到 relay profiles (~/.headroom/switcher-profiles.json);"
          "可用 CV_RELAY_PROFILES='[{\"id\":\"myrelay\",\"openai_api_url\":\"https://host\",\"default_model\":\"m\"}]' 配置",
          file=sys.stderr)
    return []


def models_url(base: str) -> str:
    base = base.rstrip("/")
    if not base.endswith("/v1"):
        base += "/v1"
    return base + "/models"


def fetch_models(url: str, key: str | None, timeout: int = 10) -> tuple:
    req = urllib.request.Request(url, headers={"User-Agent": user_agent()})
    if key:
        req.add_header("Authorization", f"Bearer {key}")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            ids = sorted(m.get("id", "") for m in body.get("data", []))
            return ("ok", resp.status, ids, int((time.time() - t0) * 1000))
    except urllib.error.HTTPError as e:
        return ("http_error", e.code, [], int((time.time() - t0) * 1000))
    except Exception as e:
        return ("error", None, [type(e).__name__ + ": " + str(e)[:80]], int((time.time() - t0) * 1000))


def notify(title: str, msg: str):
    """零依赖告警: 控制台高亮 + BEL; Windows toast 交给 Switcher exe (M2 托盘)。"""
    print(f"\a⚠ {title}: {msg}", file=sys.stderr)


def resolve_key(args) -> str | None:
    """key 解析顺序: CV_RELAY_KEY 环境变量 → --key 参数 → headroom auth-token 脚本。"""
    if os.environ.get("CV_RELAY_KEY"):
        return os.environ["CV_RELAY_KEY"]
    if args.key:
        return args.key
    script = _cv().HOME / ".local" / "bin" / "headroom-auth-token.ps1"
    if script.exists():
        try:
            r = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                capture_output=True, text=True, timeout=8, creationflags=_cv().NO_WINDOW)
            token = (r.stdout or "").strip().splitlines()
            return token[-1].strip() if token else None
        except Exception:
            return None
    return None


def probe_once(vault: Path, profiles: list, key, baseline: dict, verbose=True) -> list:
    """单轮全 profile 探测; 更新 baseline(dict, 调用方负责持久化)并落库, 返回告警结果。"""
    conn = _cv().db(vault)
    try:
        conn.executescript(_cv().SCHEMA)
        alerts = []
        global _PROBE_ALERT_STATE
        try:
            _PROBE_ALERT_STATE
        except NameError:
            _PROBE_ALERT_STATE = set()  # (profile,kind,签名): 持续同样异常只首弹, 防通知轰炸
        for p in profiles:
            pid, url = p["id"], models_url(p["openai_api_url"])
            status, code, ids, ms = fetch_models(url, key)
            watched, missing = p.get("default_model"), []
            if status == "ok":
                if watched and watched not in ids:
                    missing.append(watched)
                # 仅告警基线中消失的模型; 新增模型不打扰
                if pid in baseline and baseline[pid]:
                    missing += [m for m in baseline[pid] if m not in ids]
                missing = list(dict.fromkeys(missing))
                baseline[pid] = ids
                if verbose:
                    flag = "✗" if missing else "✓"
                    print(f"{flag} [{pid}] ok http={code} {ms}ms  models={len(ids)}"
                          + (f"  消失: {missing}" if missing else ""))
                if missing:
                    alerts.append({"profile": pid, "kind": "model_missing", "detail": missing})
                    if (pid, "missing", tuple(missing)) not in _PROBE_ALERT_STATE:
                        _PROBE_ALERT_STATE.add((pid, "missing", tuple(missing)))
                        notify("上游模型变动", f"[{pid}] 消失: {', '.join(missing)}")
            else:
                # 端点异常(网络/鉴权) ≠ 模型下架, 不进入模型消失判定, 防止狼来了效应
                detail = ids[0] if ids else ""
                if verbose:
                    print(f"✗ [{pid}] {status} http={code} {ms}ms  端点异常: {detail}")
                alerts.append({"profile": pid, "kind": "endpoint", "detail": detail})
                if (pid, "endpoint", status, code) not in _PROBE_ALERT_STATE:
                    _PROBE_ALERT_STATE.add((pid, "endpoint", status, code))
                    notify("上游端点异常", f"[{pid}] {status} http={code} — 无法判定模型状态")
            conn.execute("INSERT INTO probe_events(ts,profile,endpoint,status,http_code,latency_ms,models,missing_models)"
                         " VALUES(?,?,?,?,?,?,?,?)",
                         (_cv().now_iso(), pid, url, status, code, ms, json.dumps(ids), json.dumps(missing)))
        conn.commit()
        return alerts
    finally:
        conn.close()


def cmd_probe(args):
    vault = _cv().vault_dir(args)
    baseline_p = vault / "probe_baseline.json"
    baseline = {}
    if baseline_p.exists():
        try:
            loaded = json.loads(baseline_p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                baseline = loaded
        except (ValueError, OSError):
            baseline = {}
    key = resolve_key(args)
    profiles = load_profiles()
    if args.profile:
        # 对齐 cmd_warm: 不存在的 profile 报错退出, 不许静默兜底探测全部
        # (曾 `or profiles` 把 --profile nope 变成全量探测, 误发真实上游请求)
        matched = [p for p in profiles if p["id"] == args.profile]
        if not matched:
            raise SystemExit(f"profile 不存在: {args.profile} (可用: {[p['id'] for p in profiles]})")
        profiles = matched
    while True:
        _cv().probe_once(vault, profiles, key, baseline)
        _cv().atomic_write_text(baseline_p, json.dumps(baseline, ensure_ascii=False, indent=1))
        if not args.watch:
            break
        time.sleep(args.watch)



# ------------------------------------------------- warm: 缓存预热 (M2, Pro 核心能力)

def chat_url(base: str) -> str:
    base = base.rstrip("/")
    if not base.endswith("/v1"):
        base += "/v1"
    return base + "/chat/completions"


def warm_messages(env: dict, cap_chars: int) -> list:
    """活上下文 → chat messages (近似前缀; 精确前缀预热用 --prefix-file)。"""
    live, comp_summary = _cv().live_context(env["conversation"])
    msgs = []
    if comp_summary:
        msgs.append({"role": "user", "content": "[context-vault 迁移摘要] " + comp_summary[:4000]})
    total = 0
    for b in live:
        if b["type"] == "text" and b.get("role") in ("user", "assistant"):
            content = b["content"][:cap_chars]
            total += len(content)
            msgs.append({"role": b["role"], "content": content})
    return msgs


def post_chat(url: str, key: str, model: str, messages: list, timeout: int = 120) -> dict:
    body = json.dumps({"model": model, "messages": messages, "max_tokens": 1,
                       "temperature": 0}).encode("utf-8")
    # 自定义 UA 必需: Python-urllib 默认 UA 会被部分 relay 的 CDN 防护拦截 (实测 502)
    req = urllib.request.Request(url, data=body,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"Bearer {key}",
                                          "User-Agent": user_agent()})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8")), int((time.time() - t0) * 1000)


def cmd_warm(args):
    vault = _cv().vault_dir(args)
    env = _cv().load_snapshot(vault if isinstance(vault, Path) else args, args.snapshot)
    profiles = load_profiles()
    prof = next((p for p in profiles if p["id"] == args.profile), None)
    if not prof:
        raise SystemExit(f"profile 不存在: {args.profile} (可用: {[p['id'] for p in profiles]})")
    key = resolve_key(args)
    if not key:
        raise SystemExit("无 API key (设 CV_RELAY_KEY / --key, 或安装 headroom-auth-token.ps1)")
    model = args.model or prof.get("default_model") or "gpt-5.6-sol"
    if args.prefix_file:
        messages = [{"role": "user", "content": Path(args.prefix_file).read_text(encoding="utf-8")[:args.cap]}]
        mode = f"prefix-file {args.prefix_file}"
    else:
        messages = warm_messages(env, args.cap)
        mode = f"snapshot {args.snapshot} 活上下文"
    nchars = sum(len(m["content"]) for m in messages)
    print(f"预热目标: [{prof['id']}] {model}  模式: {mode}  消息={len(messages)} 字符={nchars:,}")
    url = chat_url(prof["openai_api_url"])
    # 第一次: 填充缓存
    r1, ms1 = post_chat(url, key, model, messages)
    u1 = r1.get("usage", {})
    print(f"  ① 预热请求: {ms1}ms  usage={json.dumps({k: u1.get(k) for k in ('prompt_tokens','completion_tokens')}, ensure_ascii=False)}")
    # 第二次: 验证缓存命中
    r2, ms2 = post_chat(url, key, model, messages)
    u2 = r2.get("usage", {})
    cached = (u2.get("prompt_tokens_details") or {}).get("cached_tokens") or u2.get("cached_tokens") or 0
    print(f"  ② 复验请求: {ms2}ms  prompt={u2.get('prompt_tokens')}  cached={cached}")
    conn = _cv().db(vault)
    conn.executescript(_cv().SCHEMA)
    conn.execute("INSERT INTO probe_events(ts,profile,endpoint,status,http_code,latency_ms,models,missing_models)"
                 " VALUES(?,?,?,?,?,?,?,?)",
                 (_cv().now_iso(), prof["id"], url, "warm", 200, ms1, json.dumps(
                     {"model": model, "messages": len(messages), "chars": nchars,
                      "prompt_tokens": u2.get("prompt_tokens"), "cached_tokens": cached}), None))
    conn.commit()
    if cached:
        print(f"✓ 缓存已生效: 第二次请求 {cached}/{u2.get('prompt_tokens')} tokens 命中缓存 — 切换后真实会话将直接受益")
    else:
        print("⚠ 该上游未返回缓存命中间接信号 (cached_tokens); 前缀是否入缓存取决于供应商实现, 延迟对比可作旁证")


# ==== M2 IMPL (dashboard/watch/serve) ====
# ------------------------------------------------- dashboard: 账本可视化 (M2)

DASH_TMPL = _load_dashboard_html()


def _fmt_tok(n: int | float) -> str:
    v = float(n or 0)
    if v >= 1_000_000_000:
        return f"{v / 1_000_000_000:,.2f}B"
    if v >= 1_000_000:
        return f"{v / 1_000_000:,.1f}M"
    if v >= 1_000:
        return f"{v / 1_000:,.1f}K"
    return f"{int(v):,}"


def render_dashboard_html(vault: Path) -> str:
    """渲染静态 Token 经济面板 HTML (纯本地自有快照 + 多端直采 usage_events, 零 headroom 依赖)。"""
    vault = Path(vault)
    cards, bymodel, months, snaps = [], [], [], []
    usd = lambda v: f"${v:,.2f}" if isinstance(v, (int, float)) else "-"

    own = _cv().owned_stats(vault)
    if own["snapshots"]:
        cards.append(
            f'<div class="card"><div class="v">{_fmt_tok(own["tokens_in"])}</div>'
            f'<div class="k">会话累计输入 tokens ({own["snapshots"]} 快照 · 自有)</div></div>'
        )
        cards.append(
            f'<div class="card alt"><div class="v">{own["cache_hit_rate"] * 100:.1f}%</div>'
            f'<div class="k">快照缓存命中率 (cache 读 {_fmt_tok(own["cache_read"])})</div></div>'
        )
        top = own["by_agent"][0] if own["by_agent"] else None
        if top:
            cards.append(
                f'<div class="card alt"><div class="v">{top["snapshots"]}</div>'
                f'<div class="k">{html.escape(str(top["agent"]))} 快照 · '
                f'{_fmt_tok(top["tokens_in"] or 0)} tok</div></div>'
            )

    ue_events = ue_tin = ue_tout = ue_cr = ue_cw = ue_pk = n_clients = 0
    ue_usd = ue_cache_save = 0.0
    m_rows, t_rows = [], []

    conn = _cv().db(vault)
    try:
        try:
            m_rows = conn.execute(
                "SELECT model, source, COUNT(*) n,"
                " SUM(COALESCE(tokens_in,0)) tin,"
                " SUM(COALESCE(tokens_out,0)) tout,"
                " SUM(COALESCE(cache_read,0)) cr,"
                " SUM(COALESCE(cache_write,0)) cw,"
                " SUM(COALESCE(cost_est_usd,0)) usd,"
                " SUM(CASE WHEN cost_est_usd IS NOT NULL THEN 1 ELSE 0 END) pk"
                " FROM usage_events GROUP BY model, source"
            ).fetchall()
            n_clients = int(
                conn.execute(
                    "SELECT COUNT(DISTINCT COALESCE(NULLIF(client,''), source)) FROM usage_events"
                ).fetchone()[0]
                or 0
            )
            t_rows = conn.execute(
                "SELECT strftime('%Y-%m', occurred_at, 'unixepoch', 'localtime') AS m,"
                " COUNT(*) n,"
                " SUM(COALESCE(tokens_in,0)+COALESCE(cache_read,0)+COALESCE(cache_write,0)+COALESCE(tokens_out,0)) tok,"
                " SUM(COALESCE(cost_est_usd,0)) usd,"
                " SUM(CASE WHEN cost_est_usd IS NOT NULL THEN 1 ELSE 0 END) pk"
                " FROM usage_events WHERE occurred_at IS NOT NULL GROUP BY m ORDER BY m"
            ).fetchall()
        except sqlite3.OperationalError:
            m_rows, t_rows, n_clients = [], [], 0

        has_snapshots = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshots'").fetchone()
        recent = conn.execute("SELECT * FROM snapshots ORDER BY created_at DESC LIMIT 20") if has_snapshots else ()
        for r in recent:
            snaps.append(
                f'<tr><td>{html.escape(str(r["id"] or ""))}</td>'
                f'<td>{html.escape(str(r["agent"] or ""))}</td>'
                f'<td>{int(r["blocks_total"] or 0)}</td>'
                f'<td>{int(r["tokens_in"] or 0):,}</td><td>{int(r["cache_read"] or 0):,}</td>'
                f'<td>{html.escape(str(r["completeness"] or ""))}</td>'
                f'<td>{html.escape(str(r["created_at"] or "")[:19])}</td></tr>'
            )
    finally:
        conn.close()

    import cv_ledger as _cl

    pricing = _cl.load_pricing(vault)
    merged: dict[str, dict] = {}
    for r in m_rows:
        raw_model = r["model"]
        disp_name = raw_model if raw_model else (
            "antigravity · 估算" if r["source"] == "antigravity" else "(未知)"
        )
        n = int(r["n"] or 0)
        tin = int(r["tin"] or 0)
        tout = int(r["tout"] or 0)
        cr = int(r["cr"] or 0)
        cw = int(r["cw"] or 0)
        cost = float(r["usd"] or 0)
        pk = int(r["pk"] or 0)

        ue_events += n
        ue_tin += tin
        ue_tout += tout
        ue_cr += cr
        ue_cw += cw
        ue_usd += cost
        ue_pk += pk

        rule, _ = _cl.price_for(pricing, raw_model)
        if rule:
            cin = float(rule["input"])
            ue_cache_save += (
                cr * (cin - _cl._num(rule.get("cache_read"), cin))
                + cw * (cin - _cl._num(rule.get("cache_write"), cin))
            ) / 1e6

        blk = merged.setdefault(disp_name, {"tok": 0, "usd": 0.0, "n": 0, "pk": 0})
        blk["tok"] += tin + cr + cw + tout
        blk["usd"] += cost
        blk["n"] += n
        blk["pk"] += pk

    ue_denom = ue_tin + ue_cr + ue_cw
    ue_hit = (ue_cr / ue_denom) if ue_denom else None

    if ue_events > 0:
        if ue_pk > 0:
            cards.append(
                f'<div class="card"><div class="v">{usd(ue_usd)}</div>'
                f'<div class="k">多端账本估算费用 ({ue_events:,} 条 · {n_clients} 端)</div></div>'
            )
        else:
            cards.append(
                f'<div class="card"><div class="v">{_fmt_tok(ue_tin + ue_tout)}</div>'
                f'<div class="k">多端账本累计 ({ue_events:,} 条 · {n_clients} 端 · 未定价)</div></div>'
            )
        if ue_cache_save > 0:
            hit_txt = f"{ue_hit * 100:.1f}%" if ue_hit is not None else "0.0%"
            cards.append(
                f'<div class="card alt"><div class="v">{usd(ue_cache_save)}</div>'
                f'<div class="k">缓存折扣估算节省 (命中率 {hit_txt} · 本地价表)</div></div>'
            )
        else:
            hit_val = f"{ue_hit * 100:.1f}%" if ue_hit is not None else "—"
            cards.append(
                f'<div class="card alt"><div class="v">{hit_val}</div>'
                f'<div class="k">多端缓存命中率 (cache 读 {_fmt_tok(ue_cr)})</div></div>'
            )
    else:
        cards.append(
            '<div class="card alt"><div class="v">—</div>'
            '<div class="k">多端账本暂无记录（运行 cv ledger sync 采集）</div></div>'
        )

    top_models = sorted(merged.items(), key=lambda kv: (-kv[1]["tok"], kv[0]))[:15]
    mx_m = max((item["tok"] for _, item in top_models), default=1) or 1
    for name, item in top_models:
        w = int(100 * item["tok"] / mx_m)
        esc_name = html.escape(str(name))
        val_str = (
            f'{usd(item["usd"])} · {_fmt_tok(item["tok"])} tok'
            if item["pk"] > 0
            else f'{_fmt_tok(item["tok"])} tok · {item["n"]:,} 次'
        )
        bymodel.append(
            f'<div class="bar"><div class="name" title="{esc_name}">{esc_name}</div>'
            f'<div class="track"><div class="fill" style="width:{w}%"></div></div>'
            f'<div class="val">{val_str}</div></div>'
        )

    valid_months = [r for r in t_rows if r["m"]][-12:]
    mx_t = max((int(r["tok"] or 0) for r in valid_months), default=1) or 1
    for r in valid_months:
        m_full = str(r["m"])
        m_tok = int(r["tok"] or 0)
        h_pct = int(100 * m_tok / mx_t) if mx_t else 0
        m_txt = html.escape(m_full[2:] if len(m_full) >= 7 else m_full)
        tip_parts = [m_full, f"{_fmt_tok(m_tok)} tok"]
        if int(r["pk"] or 0) > 0:
            tip_parts.append(usd(float(r["usd"] or 0)))
        tip_parts.append(f'{int(r["n"] or 0):,} 条')
        tip = html.escape(" · ".join(tip_parts))
        months.append(
            f'<div class="mcol" title="{tip}"><div class="stick" style="height:{max(h_pct, 3)}%"></div>'
            f'<div class="lb">{m_txt}</div></div>'
        )

    ops_rows = []
    ops_data = ops_log_summary_and_timeline(vault, kind="all", limit=15)
    kind_names = {"sync": "同步", "backup": "备份", "migrate": "迁移", "mcp": "MCP", "error": "失败"}
    for day_blk in ops_data.get("timeline") or []:
        day = str(day_blk.get("day") or "")
        for ev in day_blk.get("events") or []:
            st = str(ev.get("status") or "ok")
            k = str(ev.get("kind") or "ops")
            cls = "err" if st == "error" or k == "error" else "ok"
            k_lbl = kind_names.get(k, k)
            ops_rows.append(
                f'<tr><td><span class="dot {cls}"></span></td>'
                f'<td>{html.escape((day + " " + str(ev.get("ts") or "")).strip())}</td>'
                f'<td>{html.escape(k_lbl)}</td>'
                f'<td><code>{html.escape(str(ev.get("action") or ""))}</code></td>'
                f'<td>{html.escape(str(ev.get("detail") or ""))}</td></tr>'
            )
    if not ops_rows:
        ops_rows.append('<tr><td colspan="5" style="color:var(--ink-3)">暂无本地运维记录</td></tr>')
    ops_html = "".join(ops_rows)
    tmpl = _load_dashboard_html()
    return (
        tmpl.replace("__GENERATED__", _cv().now_iso())
        .replace("__CARDS__", "".join(cards))
        .replace("__BYMODEL__", "".join(bymodel) or '<div class="sub">暂无多端账本记录（运行 cv ledger sync 采集）</div>')
        .replace("__MONTHS__", str(len(months)))
        .replace("__TIMELINE__", "".join(months) or '<div class="sub" style="align-self:center">暂无月度用量记录</div>')
        .replace("__OPS__", ops_html)
        .replace("__PROBE__", ops_html)
        .replace("__NSNAP__", str(len(snaps)))
        .replace("__SNAPS__", "".join(snaps))
    )


def cmd_dashboard(args):
    vault = _cv().vault_dir(args)
    doc_html = render_dashboard_html(vault)
    out = Path(args.out) if args.out else vault / "dashboard.html"
    out.write_text(doc_html, encoding="utf-8")
    print(f"面板已生成: {out.resolve()}")
    if args.open:
        webbrowser.open(out.resolve().as_uri())


# ------------------------------------------------- watch: 切换携带会话 (M2)

def active_sessions(hours: float = 8) -> list:
    import cv_dsh
    cutoff = time.time() - hours * 3600
    found = []
    for f in _cv().CODEX_SESSIONS.glob("*/*/*/rollout-*.jsonl"):
        if f.stat().st_mtime > cutoff:
            found.append(("codex", str(f)))
    for f in (_cv().HOME / ".claude" / "projects").glob("*/*.jsonl"):
        if f.stat().st_mtime > cutoff:
            found.append(("claude-code", str(f)))
    for f in (_cv().HOME / ".claude" / "transcripts").glob("*.jsonl"):
        if f.stat().st_mtime > cutoff:
            found.append(("claude-transcript", str(f)))
    for f in cv_dsh.discover_dsh_session_files():
        try:
            if f.stat().st_mtime > cutoff:
                found.append(("dsh", str(f)))
        except OSError:
            continue
    return sorted(found, key=lambda x: -Path(x[1]).stat().st_mtime)


def toast(title: str, msg: str):
    t_esc = html.escape(str(title), quote=True).replace("'", "''")
    m_esc = html.escape(str(msg), quote=True).replace("'", "''")
    ps = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
          "ContentType=WindowsRuntime] | Out-Null; "
          "$x=New-Object Windows.Data.Xml.Dom.XmlDocument; "
          "$x.LoadXml('<toast><visual><binding template=\"ToastText02\">"
          f"<text id=\"1\">{t_esc}</text><text id=\"2\">{m_esc}</text>"
          "</binding></visual></toast>'); "
          "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Context Vault')"
          ".Show([Windows.UI.Notifications.ToastNotification]::new($x))")
    try:
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps],
                       capture_output=True, timeout=10, creationflags=_cv().NO_WINDOW)
    except Exception:
        pass
    print(f"\a⚠ {title}: {msg}", file=sys.stderr)


def cmd_watch(args):
    vault = _cv().vault_dir(args)
    prof_p = Path(args.file) if args.file else _cv().HEADROOM_DIR / "upstream-profile.json"
    if not prof_p.exists():
        raise SystemExit(f"未找到 {prof_p} (Switcher 未安装?)")
    conn = _cv().db(vault)
    conn.executescript(_cv().SCHEMA)
    last = prof_p.read_text(encoding="utf-8")
    print(f"守望中: 监听 {prof_p} (当前 "
          f"{json.loads(last).get('profile', '?')}), 每 {args.interval}s 检查; Ctrl+C 退出")
    while True:
        time.sleep(args.interval)
        try:
            cur = prof_p.read_text(encoding="utf-8")
        except OSError:
            continue
        if cur == last:
            continue
        last = cur
        try:
            prof = json.loads(cur)
        except ValueError:
            continue
        pid = prof.get("profile", "?")
        acts = active_sessions(args.hours)
        by_agent = {}
        for a, _ in acts:
            by_agent[a] = by_agent.get(a, 0) + 1
        acts_desc = ", ".join(f"{k}×{v}" for k, v in by_agent.items()) or "无"
        msg = (f"已切换到 [{pid}]。最近 {args.hours:.0f}h 活跃会话: {acts_desc}。"
               "携带迁移: cv migrate <会话文件> --target codex|claude")
        toast("Context Vault · 上游已切换", msg)
        conn.execute("INSERT INTO probe_events(ts,profile,endpoint,status,http_code,latency_ms,models,missing_models)"
                     " VALUES(?,?,?,?,?,?,?,?)",
                     (_cv().now_iso(), pid, "switch-detected", "switch", None, None,
                      json.dumps({"active_sessions": len(acts), "by_agent": by_agent},
                                 ensure_ascii=False), None))
        conn.commit()
        for agent, f in acts[:5]:
            print(f"  · [{agent}] {f}")


# ------------------------------------------------- 运维、分支、审计与备份/裁剪

def storm_relink(conn) -> int:
    """断链重链 (2026-11-08 风暴修复): 按快照文件 mtime 恢复每会话链条。"""
    rows = conn.execute("SELECT id, agent, session_ref, parent_snapshot, fork_of, path FROM snapshots").fetchall()
    groups = {}
    for r in rows:
        if not r["session_ref"]:
            continue
        try:
            mt = os.path.getmtime(r["path"]) if r["path"] else 0
        except OSError:
            mt = 0
        groups.setdefault((r["agent"], r["session_ref"], r["fork_of"] or ""), []).append((mt, r))
    n = 0
    for lst in groups.values():
        if len(lst) < 2:
            continue
        roots = [x for x in lst if not x[1]["parent_snapshot"]]
        if roots and len(roots) < 2:
            continue
        if not roots:
            member_ids = {x[1]["id"] for x in lst}
            if not all(x[1]["parent_snapshot"] in member_ids for x in lst):
                continue
        lst = sorted(lst, key=lambda x: x[0])
        prev = None
        for _, r in lst:
            if r["parent_snapshot"] != prev:
                conn.execute("UPDATE snapshots SET parent_snapshot=? WHERE id=?", (prev, r["id"]))
                n += 1
            prev = r["id"]
    conn.commit()
    return n


def backfill_clean_summary_titles(conn, vault: Path) -> int:
    """批量清洗历史快照中被自动续接交接包外壳污染的 summary_title (幂等)。"""
    c = _cv()
    rows = conn.execute(
        "SELECT id, path, originator, summary_title FROM snapshots"
        " WHERE summary_title LIKE '%以下是来自 Context Vault 的自动续接交接包%'"
        "    OR summary_title LIKE '%<CONTEXT_SUMMARY>%'"
        "    OR summary_title LIKE '%<USER_REQUEST>%'"
    ).fetchall()
    updated = 0
    for r in rows:
        sid = r["id"]
        p = Path(r["path"]) if r["path"] else (vault / "snapshots" / f"{sid}.json")
        if not p.is_file():
            alt = vault / "snapshots" / f"{sid}.json"
            if not alt.is_file():
                continue
            p = alt
        try:
            env = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        new_title = c._derive_summary_title(env) or str(r["originator"] or "")
        if new_title != str(r["summary_title"] or ""):
            conn.execute("UPDATE snapshots SET summary_title=? WHERE id=?", (new_title, sid))
            updated += 1
    if updated:
        conn.commit()
    return updated


def cmd_repair(args):
    """一次性数据修复的显式入口: lineage 索引回填 + zcode/antigravity 历史用量回填 + 历史标题与记忆清理 (幂等)。"""
    c = _cv()
    vault = c.vault_dir(args)
    conn = c.db(vault)
    try:
        n_lin = c.backfill_lineage(conn, force=True)
        n_zu = c.backfill_zcode_usage(conn, force=True)
        n_agv = c.backfill_antigravity_usage(conn, force=True)
        n_st = storm_relink(conn)
        n_tit = backfill_clean_summary_titles(conn, vault)
        mclean = c.cleanup_legacy_memories(conn, apply=True)
    finally:
        conn.close()
    own = c.owned_stats(vault)
    print(f"lineage 回填: {n_lin} 行 · zcode 用量回填: {n_zu} 行 · antigravity 用量回填: {n_agv} 行 · "
          f"断链重链: {n_st} 行 · 标题去污: {n_tit} 行")
    print(f"记忆清理: 淘汰旧噪音 {mclean['pruned_noise']} 条 · 清洗链接 {mclean['cleaned_links']} 条 · "
          f"浮点归整 {mclean['rounded_confidence']} 条 · 当前活跃 {mclean['active_after']} 条")
    print(f"账本口径: {own['sessions']} 独立会话 / {own['snapshots']} 快照版本 · "
          f"规范化总输入 {own['input_effective']:,} tok · 命中率 {own['cache_hit_rate']*100:.1f}%")


def fork_snapshot(vault: Path, source_sid: str, message: str | None = None) -> dict:
    """在历史节点开分支: 复制快照为新内容寻址实体, lineage.fork_of 指向原快照 (CLI 与 POST /fork 共用)。"""
    c = _cv()
    env = c.load_snapshot(vault, source_sid)
    env["lineage"]["fork_of"] = source_sid
    if message:
        env["capture"]["fork_note"] = message
    sid = c.snapshot_id(env)
    (vault / "snapshots").mkdir(parents=True, exist_ok=True)
    out = vault / "snapshots" / f"{sid}.json"
    if out.exists():
        try:
            existing_fork_of = (json.loads(out.read_text(encoding="utf-8")).get("lineage") or {}).get("fork_of")
        except (ValueError, OSError):
            existing_fork_of = None
        if existing_fork_of != source_sid:
            sid = "cv_" + hashlib.sha256(
                c.canonical_bytes(env) + b"|fork_of:" + str(source_sid).encode()
            ).hexdigest()[:16]
            out = vault / "snapshots" / f"{sid}.json"
    existed = out.exists()
    if not existed:
        c.atomic_write_text(out, json.dumps(env, ensure_ascii=False, indent=1))
    conn = c.db(vault)
    try:
        conn.executescript(c.SCHEMA)
        c.register_snapshot(conn, env, sid, out)
        conn.commit()
    finally:
        conn.close()
    return {
        "fork_sid": sid, "source_sid": source_sid, "existed": existed,
        "message": message or "", "path": str(out),
    }


def cmd_fork(args):
    """在历史节点开分支: 复制快照为新内容寻址实体, lineage.fork_of 指向原快照。"""
    c = _cv()
    vault = c.vault_dir(args)
    res = fork_snapshot(vault, args.snapshot_id, getattr(args, "message", None))
    sid = res["fork_sid"]
    if res["existed"]:
        print(f"该分叉已存在 (幂等): {sid}.json")
    else:
        print(f"已分叉: {args.snapshot_id} → {sid}"
              + (f" · 备注: {args.message}" if getattr(args, "message", None) else ""))
    print(f"  续写: python tools/cv.py import {sid} --target codex|claude --apply")


def cmd_tree(args):
    """展示快照的 lineage 链: 向上追 parent (同源演进), 向下展 fork 子树。"""
    c = _cv()
    vault = c.vault_dir(args)
    env = c.load_snapshot(vault, args.snapshot_id)
    chain = [args.snapshot_id]
    cur = env
    while cur["lineage"].get("parent_snapshot"):
        p = cur["lineage"]["parent_snapshot"]
        chain.append(p)
        ppath = vault / "snapshots" / f"{p}.json"
        if not ppath.exists():
            break
        cur = json.loads(ppath.read_text(encoding="utf-8"))
    chain.reverse()
    children = {}
    for f in (vault / "snapshots").glob("cv_*.json"):
        try:
            e = json.loads(f.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        fo = e.get("lineage", {}).get("fork_of")
        if fo:
            children.setdefault(fo, []).append(f.stem)
    print(f"快照 {args.snapshot_id} 的谱系:")
    for i, sid in enumerate(chain):
        mark = " → " if i < len(chain) - 1 else " ● "
        print(f"  {mark}{sid}" + ("  (本快照)" if sid == args.snapshot_id else ""))

    def show_forks(sid, depth=0):
        for ch in children.get(sid, []):
            print("  " + "    " * depth + f"↳ fork {ch}")
            show_forks(ch, depth + 1)

    show_forks(args.snapshot_id)


def audit_summary_and_timeline(vault: Path, since: str, kind: str, limit: int = 200,
                               summary_only: bool = False) -> dict:
    """统一事件流: probe/switch/warm + 汇总。"""
    c = _cv()
    conn = c.db(vault)
    rows = []
    try:
        agg = conn.execute(
            "SELECT COUNT(*),"
            " COALESCE(SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END), 0),"
            " COALESCE(SUM(CASE WHEN status='switch' THEN 1 ELSE 0 END), 0),"
            " COALESCE(SUM(CASE WHEN status='prune' THEN 1 ELSE 0 END), 0),"
            " COALESCE(SUM(CASE WHEN missing_models IS NOT NULL AND missing_models != '[]' THEN 1 ELSE 0 END), 0)"
            " FROM probe_events"
        ).fetchone()
        total, ok_probes, switches, prune_n, model_missing = (int(x or 0) for x in agg)
        if not summary_only:
            q = "SELECT * FROM probe_events WHERE 1=1"
            params = []
            if since:
                q += " AND ts >= ?"
                params.append(since)
            k = str(kind or "all").strip().lower()
            if k in ("error", "abnormal"):
                q += (" AND (COALESCE(status,'') NOT IN ('ok','switch','prune')"
                      " OR (missing_models IS NOT NULL AND missing_models != '[]'))")
            elif k == "model_missing":
                q += (" AND (status = 'model_missing'"
                      " OR (missing_models IS NOT NULL AND missing_models != '[]'))")
            elif k and k != "all":
                q += " AND LOWER(COALESCE(status,'')) = ?"
                params.append(k)
            rows = conn.execute(q + " ORDER BY id DESC LIMIT ?", (*params, limit)).fetchall()
    except sqlite3.OperationalError:
        conn.close()
        return {
            "since": since or "(全部)", "total_events": 0,
            "summary": {"ok_probes": 0, "abnormal": 0, "switches": 0, "model_missing_events": 0},
            "timeline": [],
        }
    conn.close()
    err_probes = total - ok_probes - switches - prune_n
    by_day = {}
    for r in rows:
        day = str(r["ts"])[:10]
        by_day.setdefault(day, []).append(r)
    timeline = []
    for day in sorted(by_day, reverse=True):
        events = [
            {
                "ts": str(r["ts"])[11:19], "profile": r["profile"], "status": r["status"],
                "http": r["http_code"], "latency_ms": r["latency_ms"],
                "missing": r["missing_models"] if r["missing_models"] not in ("[]", None) else None,
                "detail": (r["models"] or "")[:80],
            }
            for r in by_day[day]
        ]
        timeline.append({"day": day, "events": events})
    return {
        "since": since or "(全部)", "total_events": total,
        "summary": {
            "ok_probes": ok_probes, "abnormal": err_probes,
            "switches": switches, "model_missing_events": model_missing,
        },
        "timeline": timeline,
    }


def record_ops_event(vault: Path, kind: str, action: str, detail: str = "", status: str = "ok") -> None:
    """Best-effort 写入纯本地运维事件到 vault.db/ops_events (不抛异常打断主流程)。"""
    try:
        c = _cv()
        conn = c.db(vault)
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS ops_events("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, kind TEXT, action TEXT, status TEXT, detail TEXT)"
            )
            conn.execute(
                "INSERT INTO ops_events(ts,kind,action,status,detail) VALUES(?,?,?,?,?)",
                (
                    c.now_iso(),
                    str(kind or "ops").strip().lower(),
                    str(action or "").strip(),
                    str(status or "ok").strip().lower(),
                    str(detail or "")[:300],
                ),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def _backup_zip_ts(path: Path) -> str:
    m = re.search(r"cv-backup-(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})", path.name)
    if m:
        y, mo, d, hh, mm, ss = m.groups()
        return f"{y}-{mo}-{d}T{hh}:{mm}:{ss}"
    try:
        return dt.datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(timespec="seconds")
    except OSError:
        return ""


def ops_log_summary_and_timeline(vault: Path, kind: str = "all", limit: int = 80) -> dict:
    """汇总纯本地运维日志 (ops_events + 本地 backups/zip + migrations.jsonl)，完全不读取 probe_events。"""
    c = _cv()
    merged: list[dict] = []
    seen_backup_names: set[str] = set()
    seen_mig_sigs: set[tuple[str, str]] = set()
    db_path = vault / "vault.db"
    if db_path.exists():
        conn = c.db(vault)
        try:
            rows = conn.execute(
                "SELECT id, ts, kind, action, status, detail FROM ops_events ORDER BY id DESC LIMIT 1000"
            ).fetchall()
            for r in rows:
                ev = {
                    "ts_full": str(r["ts"] or ""),
                    "kind": str(r["kind"] or "ops").lower(),
                    "action": str(r["action"] or ""),
                    "status": str(r["status"] or "ok").lower(),
                    "detail": str(r["detail"] or ""),
                    "_seq": int(r["id"] or 0),
                }
                merged.append(ev)
                if ev["kind"] == "backup":
                    bm = re.search(r"(cv-backup-[^ ·\s]+\.zip)", ev["detail"])
                    if bm:
                        seen_backup_names.add(bm.group(1))
                elif ev["kind"] == "migrate":
                    sm = re.search(r"(cv_[0-9a-f]{8,64})", ev["detail"])
                    if sm:
                        seen_mig_sigs.add((ev["ts_full"][:16], sm.group(1)))
        except sqlite3.OperationalError:
            pass
        finally:
            conn.close()

    bk_dir = vault / "backups"
    if bk_dir.is_dir():
        for idx, bp in enumerate(sorted(bk_dir.glob("cv-backup-*.zip"), reverse=True)[:40]):
            if bp.name in seen_backup_names:
                continue
            try:
                sz_mb = bp.stat().st_size / 1048576.0
            except OSError:
                sz_mb = 0.0
            merged.append({
                "ts_full": _backup_zip_ts(bp),
                "kind": "backup",
                "action": "backup",
                "status": "ok",
                "detail": f"{bp.name} ({sz_mb:.1f} MB)",
                "_seq": -100 - idx,
            })

    mig_file = vault / "migrations.jsonl"
    if mig_file.is_file():
        try:
            lines = [ln for ln in mig_file.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
            for idx, ln in enumerate(lines[-60:]):
                try:
                    rec = json.loads(ln)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                ts_val = str(rec.get("at") or rec.get("created_at") or "")
                src = str(rec.get("source") or rec.get("source_sid") or "")
                tgt = str(rec.get("target") or "")
                dest = str(rec.get("dest") or "")
                if not tgt and dest:
                    low = dest.lower()
                    if ".codex" in low:
                        tgt = "codex"
                    elif ".claude" in low:
                        tgt = "claude"
                    elif ".gemini" in low or "antigravity" in low:
                        tgt = "antigravity"
                    elif ".dsh" in low:
                        tgt = "dsh"
                    elif ".zcode" in low:
                        tgt = "zcode"
                    else:
                        tgt = Path(dest).name
                if src and (ts_val[:16], src) in seen_mig_sigs:
                    continue
                detail = f"{src} → {tgt}".strip(" →") if (src or tgt) else Path(dest).name
                merged.append({
                    "ts_full": ts_val,
                    "kind": "migrate",
                    "action": f"migrate→{tgt}" if tgt else "migrate",
                    "status": "ok",
                    "detail": detail[:300],
                    "_seq": -1000 - idx,
                })
        except OSError:
            pass

    merged.sort(key=lambda e: (e["ts_full"], e["_seq"]), reverse=True)
    summary = {"sync": 0, "backup": 0, "migrate": 0, "mcp": 0, "error": 0}
    for e in merged:
        k = e["kind"]
        if k in summary and k != "error":
            summary[k] += 1
        if e["status"] == "error" or k == "error":
            summary["error"] += 1

    qf = str(kind or "all").strip().lower() or "all"
    if qf == "error":
        filtered = [e for e in merged if e["status"] == "error" or e["kind"] == "error"]
    elif qf != "all":
        filtered = [e for e in merged if e["kind"] == qf]
    else:
        filtered = merged

    shown = filtered[:max(1, min(int(limit or 80), 500))]
    by_day: dict[str, list[dict]] = {}
    for e in shown:
        ts_val = e["ts_full"]
        day = ts_val[:10] if len(ts_val) >= 10 else "未知日期"
        hm = ts_val[11:19] if len(ts_val) >= 19 else ts_val[:8]
        by_day.setdefault(day, []).append({
            "ts": hm,
            "kind": e["kind"],
            "action": e["action"],
            "status": e["status"],
            "detail": e["detail"],
        })
    timeline = [{"day": d, "events": by_day[d]} for d in by_day]
    return {"total_events": len(merged), "summary": summary, "timeline": timeline}


def cmd_audit(args):
    c = _cv()
    vault = c.vault_dir(args)
    r = audit_summary_and_timeline(vault, args.since, args.kind)
    s = r["summary"]
    print(f"== 审计时间线 ({r['since']} 起, 库内共 {r['total_events']} 事件) ==")
    print(f"  探测正常 {s['ok_probes']} · 异常 {s['abnormal']} · 切换检测 {s['switches']}"
          f" · 模型消失事件 {s['model_missing_events']}")
    for day in r["timeline"][:args.days]:
        print(f"  {day['day']}  ({len(day['events'])} 事件)")
        for e in day["events"][:8]:
            mark = {"ok": "·", "switch": "⇄", "warm": "🔥"}.get(e["status"], "!")
            extra = f" 消失{e['missing']}" if e["missing"] else (f" {e['detail'][:40]}" if e["status"] == "switch" else "")
            print(f"    {mark} {e['ts']} [{e['profile']}] {e['status']}{extra}")
        if len(day["events"]) > 8:
            print(f"    … 其余 {len(day['events']) - 8} 条 (cv audit --days 更多)")


def backup_vault_api(vault: Path, keep: int = 5, out_dir: Path | None = None, *, snapshot_lock=None) -> dict:
    """结构化一致性备份接口: sqlite 在线快照 + snapshots + 配置文件打包 + 轮换保留 (不写 stdout)。
    当提供 snapshot_lock 时，仅在 SQLite 在线备份快照阶段持锁（通常 <1s），避免后续数分钟 zip 压缩阻塞常驻写操作。"""
    import zipfile
    from contextlib import nullcontext
    c = _cv()
    if not (vault / "vault.db").exists():
        raise ValueError(f"vault 未初始化: {vault} (先 cv init / cv export)")
    keep_n = max(1, min(int(keep or 5), 50))
    dest_dir = Path(out_dir).expanduser() if out_dir is not None else (vault / "backups")
    dest_dir.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S") + ("-f%03d" % (dt.datetime.now().microsecond // 1000))
    out = dest_dir / f"cv-backup-{ts}.zip"
    tmp_db = dest_dir / f".backup-tmp-{os.getpid()}-{threading.get_ident()}.db"
    n_snap = 0
    try:
        with (snapshot_lock if snapshot_lock is not None else nullcontext()):
            src = c.db(vault)
            try:
                dst = sqlite3.connect(tmp_db)
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(tmp_db, "vault.db")
            snaps_dir = vault / "snapshots"
            if snaps_dir.is_dir():
                for f in sorted(snaps_dir.glob("cv_*.json")):
                    z.write(f, f"snapshots/{f.name}")
                    n_snap += 1
            for name in ("probe_baseline.json", "relay_watermark.json",
                         "migrations.jsonl", "accounts.json", "semantic.json",
                         "pricing.json", "prices.json"):
                p = vault / name
                if p.exists():
                    z.write(p, name)
    finally:
        tmp_db.unlink(missing_ok=True)
    backups = sorted(dest_dir.glob("cv-backup-*.zip"))
    for old in backups[:-keep_n] if len(backups) > keep_n else []:
        old.unlink(missing_ok=True)
    backups = sorted(dest_dir.glob("cv-backup-*.zip"))
    size_mb = out.stat().st_size / 1048576
    msg = f"备份完成: {out} ({n_snap} 快照, {size_mb:.1f} MB, 留存 {len(backups)}/{keep_n} 份)"
    record_ops_event(vault, "backup", "backup", f"{out.name} · {n_snap} 快照 · {size_mb:.1f} MB")
    logs = [msg, "  恢复: 解压到空目录, 以 --vault 指向它 (vault.db + snapshots/ 完整可用)"]
    return {
        "ok": True,
        "name": out.name,
        "path": str(out),
        "size_mb": round(size_mb, 2),
        "snapshots_count": n_snap,
        "backups_count": len(backups),
        "keep": keep_n,
        "message": msg,
        "logs": logs,
    }


def prune_snapshots_api(
    vault: Path,
    apply: bool = False,
    *,
    backup_keep: int = 5,
    skip_backup: bool = False,
    snapshot_lock=None,
) -> dict:
    """中间版本 GC 纯数据接口: 每会话每天保留最后一版 + 每会话最新版本 (叶子), 保留集按时间重链。"""
    c = _cv()
    conn = c.db(vault)
    logs: list[str] = []
    try:
        conn.executescript(c.SCHEMA + c.SYNC_TABLE)
        rows = conn.execute(
            "SELECT id, agent, session_ref, created_at, path, parent_snapshot, fork_of FROM snapshots"
        ).fetchall()
        parents = {r["parent_snapshot"] for r in rows if r["parent_snapshot"]}
        zalive = None
        if c.ZCODE_DB.exists():
            z = sqlite3.connect(f"file:{c.ZCODE_DB}?mode=ro", uri=True)
            try:
                zalive = {x[0] for x in z.execute("SELECT id FROM session WHERE time_deleted IS NULL")}
            finally:
                z.close()
        srcmap = {r[0]: r[1] for r in conn.execute("SELECT snapshot_id, path FROM sync_sources")}
        sess_rows = {}
        for r in rows:
            sess_rows.setdefault((r["agent"], r["session_ref"]), []).append(r)
        sess_alive = {}
        for key, lst in sess_rows.items():
            alive = False
            for r in lst:
                if key[0] == "zcode":
                    alive = zalive is not None and r["session_ref"] in zalive
                else:
                    sp = srcmap.get(r["id"])
                    alive = bool(sp) and Path(sp).exists()
                if alive:
                    break
            sess_alive[key] = alive
        dead_sessions = {k[1] for k, alive in sess_alive.items() if not alive}
        keep = set()
        for r in rows:
            if r["id"] not in parents:
                keep.add(r["id"])
            if r["fork_of"] or r["session_ref"] in dead_sessions:
                keep.add(r["id"])
        day_last = {}
        for r in rows:
            k = (r["agent"], r["session_ref"], (r["created_at"] or "")[:10])
            if k not in day_last or (r["created_at"] or "") > (day_last[k]["created_at"] or ""):
                day_last[k] = r
        for r in day_last.values():
            keep.add(r["id"])
        drop = [r for r in rows if r["id"] not in keep]
        snap_dir = vault.resolve() / "snapshots"
        paths = {}
        for row in drop:
            sid = row["id"]
            if not isinstance(sid, str) or not re.fullmatch(r"cv_[a-zA-Z0-9_-]+", sid):
                raise ValueError("索引中的快照 ID 无效，裁剪已停止")
            path = snap_dir / f"{sid}.json"
            if path.resolve() != path:
                raise ValueError(f"快照路径指向其他位置，裁剪已停止: {path}")
            paths[sid] = path
        reclaim = sum(path.stat().st_size for path in paths.values() if path.is_file())
        kept_cnt = len(rows) - len(drop)
        summary = (
            f"保留 {kept_cnt} / {len(rows)} 版 (叶子 {sum(1 for r in rows if r['id'] in keep and r['id'] not in parents)} · "
            f"每日记录 {len(day_last)} · fork/孤本整链 {sum(1 for r in rows if r['fork_of'] or r['session_ref'] in dead_sessions)}) · "
            f"回收 {len(drop)} 版 / {reclaim/1e6:.0f} MB"
        )
        logs.append(summary)
        removed = 0
        if not drop:
            return {
                "applied": False, "kept": kept_cnt, "total": len(rows),
                "drop_count": 0, "reclaim_mb": 0.0, "removed": 0,
                "message": summary, "logs": logs,
            }
        if not apply:
            logs.append("dry-run — 加 --apply 执行 (执行前自动做一次 vault 备份)")
            return {
                "applied": False, "kept": kept_cnt, "total": len(rows),
                "drop_count": len(drop), "reclaim_mb": round(reclaim / 1e6, 1), "removed": 0,
                "message": "\n".join(logs), "logs": logs,
            }
        if not skip_backup:
            bres = backup_vault_api(vault, keep=backup_keep, snapshot_lock=snapshot_lock)
            logs.extend(bres.get("logs", []))
        for r in drop:
            try:
                paths[r["id"]].unlink()
            except OSError:
                keep.add(r["id"])
                continue
            conn.execute("DELETE FROM snapshots WHERE id=?", (r["id"],))
            removed += 1
        kept = {}
        for r in rows:
            if r["id"] in keep:
                kept.setdefault((r["agent"], r["session_ref"], r["fork_of"] or ""), []).append(r)
                local_path = snap_dir / f"{r['id']}.json"
                if (local_path.parent == snap_dir and local_path.is_file()
                        and local_path.resolve() == local_path and r["path"] != str(local_path)):
                    conn.execute("UPDATE snapshots SET path=? WHERE id=?", (str(local_path), r["id"]))
        for lst in kept.values():
            lst.sort(key=lambda r: (r["created_at"] or "", r["id"]))
            prev = None
            for r in lst:
                if r["parent_snapshot"] != prev:
                    conn.execute("UPDATE snapshots SET parent_snapshot=? WHERE id=?", (prev, r["id"]))
                prev = r["id"]
        conn.execute(
            "INSERT INTO probe_events(ts,profile,endpoint,status,http_code,latency_ms,models,missing_models)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (c.now_iso(), "vault", "gc", "prune", None, None,
             json.dumps({"dropped": removed, "reclaimed_mb": round(reclaim / 1e6, 1),
                         "kept": kept_cnt, "backup": "vault/backups 最新一份"}, ensure_ascii=False), None),
        )
        conn.commit()
        if removed > 0:
            record_ops_event(vault, "backup", "prune", f"回收 {removed} 版 / {reclaim/1e6:.1f} MB · 保留 {kept_cnt} 版")
        done_msg = (
            f"已回收 {removed} 版 / {reclaim/1e6:.0f} MB"
            + (f" ({len(drop) - removed} 版因文件被占用跳过, 下次 prune 再试)" if removed != len(drop) else "")
            + " (GC 事件已写入审计时间线)"
        )
        logs.append(done_msg)
        return {
            "applied": True, "kept": kept_cnt, "total": len(rows),
            "drop_count": len(drop), "reclaim_mb": round(reclaim / 1e6, 1), "removed": removed,
            "message": "\n".join(logs), "logs": logs,
        }
    finally:
        conn.close()


def cmd_prune(args):
    """中间版本 GC CLI 包装。"""
    vault = _cv().vault_dir(args)
    res = prune_snapshots_api(vault, apply=bool(getattr(args, "apply", False)))
    for ln in res["logs"]:
        print(ln)


_AUX_BACKUP_PREFIXES = (
    "skills-sync-",
    "codex-pre-import-",
    "codex-prune-subagents-",
    "dsh-import-",
)


def _path_size_bytes(p: Path) -> int:
    if p.is_file() or p.is_symlink():
        try:
            return p.stat().st_size
        except OSError:
            return 0
    total = 0
    for root, _, files in os.walk(p):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return total


def cleanup_vault_storage_api(
    vault: Path,
    *,
    apply: bool = False,
    outbox_days: int = 14,
    aux_backup_days: int = 14,
    keep_backups: int | None = None,
) -> dict:
    """轻量磁盘瘦身接口 (默认 dry-run):
    - 清理 outbox/ 超过 outbox_days 天的导出/预演临时文件 (0 表示全部清理);
    - 清理 backups/ 下不走 zip 轮转的白名单辅助迁移目录超过 aux_backup_days 天的旧目录;
    - 可选按 keep_backups (>=1) 裁剪最旧的 cv-backup-*.zip。"""
    now = time.time()
    out_days = max(0, int(outbox_days))
    aux_days = max(0, int(aux_backup_days))
    out_cutoff = now - out_days * 86400
    aux_cutoff = now - aux_days * 86400

    outbox_targets: list[tuple[Path, int]] = []
    outbox_dir = vault / "outbox"
    if outbox_dir.is_dir():
        for p in sorted(outbox_dir.iterdir()):
            try:
                mt = p.stat().st_mtime
            except OSError:
                continue
            if out_days == 0 or mt < out_cutoff:
                outbox_targets.append((p, _path_size_bytes(p)))

    aux_targets: list[tuple[Path, int]] = []
    old_zip_targets: list[tuple[Path, int]] = []
    bdir = vault / "backups"
    if bdir.is_dir():
        for p in sorted(bdir.iterdir()):
            if p.is_dir() and not p.is_symlink() and p.name.startswith(_AUX_BACKUP_PREFIXES):
                try:
                    mt = p.stat().st_mtime
                except OSError:
                    continue
                if aux_days == 0 or mt < aux_cutoff:
                    aux_targets.append((p, _path_size_bytes(p)))
        if keep_backups is not None:
            keep_n = max(1, min(int(keep_backups), 50))
            zips = sorted(bdir.glob("cv-backup-*.zip"))
            for old in (zips[:-keep_n] if len(zips) > keep_n else []):
                old_zip_targets.append((old, _path_size_bytes(old)))

    outbox_bytes = sum(sz for _, sz in outbox_targets)
    aux_bytes = sum(sz for _, sz in aux_targets)
    zip_bytes = sum(sz for _, sz in old_zip_targets)
    reclaim_bytes = outbox_bytes + aux_bytes + zip_bytes

    removed_bytes = 0
    removed_count = 0
    if apply:
        for p, sz in (*outbox_targets, *old_zip_targets):
            try:
                if p.is_dir() and not p.is_symlink():
                    shutil.rmtree(p)
                else:
                    p.unlink(missing_ok=True)
                removed_bytes += sz
                removed_count += 1
            except OSError:
                pass
        for p, sz in aux_targets:
            try:
                shutil.rmtree(p)
                removed_bytes += sz
                removed_count += 1
            except OSError:
                pass

    summary = (
        f"outbox 待清 {len(outbox_targets)} 项 ({outbox_bytes/1048576:.1f} MB) · "
        f"辅助备份目录 {len(aux_targets)} 个 ({aux_bytes/1048576:.1f} MB) · "
        f"旧全量 zip {len(old_zip_targets)} 份 ({zip_bytes/1048576:.1f} MB) · "
        f"总计可回收 {reclaim_bytes/1048576:.1f} MB"
    )
    logs = [summary]
    if apply:
        done = f"已回收 {removed_count} 项 / {removed_bytes/1048576:.1f} MB"
        logs.append(done)
        if removed_count > 0:
            record_ops_event(vault, "backup", "cleanup", done)
    else:
        logs.append("dry-run — 加 --apply 执行清理")
    return {
        "applied": bool(apply),
        "outbox_count": len(outbox_targets),
        "outbox_mb": round(outbox_bytes / 1048576, 2),
        "aux_dirs_count": len(aux_targets),
        "aux_dirs_mb": round(aux_bytes / 1048576, 2),
        "old_backups_count": len(old_zip_targets),
        "old_backups_mb": round(zip_bytes / 1048576, 2),
        "reclaim_mb": round(reclaim_bytes / 1048576, 2),
        "removed_count": removed_count,
        "removed_mb": round(removed_bytes / 1048576, 2),
        "message": "\n".join(logs),
        "logs": logs,
    }


def cmd_cleanup(args):
    """磁盘瘦身 CLI 包装 (outbox / 辅助备份目录 / 旧全量备份裁剪)。"""
    vault = _cv().vault_dir(args)
    keep_b = getattr(args, "keep_backups", None)
    res = cleanup_vault_storage_api(
        vault,
        apply=bool(getattr(args, "apply", False)),
        outbox_days=int(getattr(args, "outbox_days", 14)),
        aux_backup_days=int(getattr(args, "aux_backup_days", 14)),
        keep_backups=int(keep_b) if keep_b is not None else None,
    )
    for ln in res["logs"]:
        print(ln)



def _backup_dir(vault: Path, out_dir: Path | None = None) -> Path:
    return Path(out_dir).expanduser() if out_dir is not None else (vault / "backups")


def resolve_backup_file(vault: Path, name: str | None = None, out_dir: Path | None = None) -> Path:
    """安全解析备份 zip 路径 (拒绝路径穿越; name 为空时取最新一份)。"""
    dest_dir = _backup_dir(vault, out_dir)
    if not name or not str(name).strip():
        files = sorted(dest_dir.glob("cv-backup-*.zip")) if dest_dir.is_dir() else []
        if not files:
            raise FileNotFoundError(f"未找到任何备份文件: {dest_dir}")
        return files[-1]
    raw_name = str(name).strip()
    if (
        "\x00" in raw_name
        or "/" in raw_name
        or "\\" in raw_name
        or ".." in raw_name
        or raw_name.startswith(".")
        or Path(raw_name).name != raw_name
        or not raw_name.endswith(".zip")
    ):
        raise ValueError(f"非法备份文件名: {name}")
    base = dest_dir.resolve()
    target = (dest_dir / raw_name).resolve()
    if target.parent != base:
        raise ValueError(f"非法备份文件名: {name}")
    if not target.is_file():
        raise FileNotFoundError(f"备份文件不存在: {raw_name}")
    return target


def list_backups_api(vault: Path, out_dir: Path | None = None) -> dict:
    """列出全部本地备份压缩包 (按时间倒序, 附快照数与 zip 合法性预览)。"""
    dest_dir = _backup_dir(vault, out_dir)
    files = sorted(dest_dir.glob("cv-backup-*.zip"), reverse=True) if dest_dir.is_dir() else []
    items = []
    for p in files:
        try:
            st = p.stat()
        except OSError:
            continue
        valid_zip = False
        has_db = False
        snaps_cnt = 0
        try:
            with zipfile.ZipFile(p, "r") as z:
                names = z.namelist()
                valid_zip = True
                has_db = "vault.db" in names
                snaps_cnt = sum(1 for n in names if n.startswith("snapshots/") and n.endswith(".json"))
        except (zipfile.BadZipFile, OSError):
            valid_zip = False
        items.append({
            "name": p.name,
            "size_bytes": int(st.st_size),
            "size_mb": round(st.st_size / 1048576, 2),
            "mtime": dt.datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds"),
            "has_db": has_db,
            "snapshots_count": snaps_cnt,
            "valid_zip": valid_zip,
        })
    return {
        "backup_dir": str(dest_dir),
        "count": len(items),
        "backups": items,
    }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 256)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_backup_api(vault: Path, name: str | None = None, out_dir: Path | None = None) -> dict:
    """校验备份 zip 的 CRC-32 与内置 vault.db SQLite quick_check 一致性。"""
    target = resolve_backup_file(vault, name, out_dir=out_dir)
    st = target.stat()
    zip_sha = _sha256_file(target)
    crc_ok = False
    bad_member = None
    has_db = False
    db_ok = False
    db_check = "not_checked"
    db_snaps = None
    zip_snaps = 0
    files_cnt = 0
    continuity_info = None
    err_msg = None

    try:
        with zipfile.ZipFile(target, "r") as z:
            names = z.namelist()
            files_cnt = len(names)
            has_db = "vault.db" in names
            zip_snaps = sum(1 for n in names if n.startswith("snapshots/") and n.endswith(".json"))
            bad_member = z.testzip()
            crc_ok = bad_member is None
            if not crc_ok:
                err_msg = f"ZIP CRC 损坏: {bad_member}"
            elif not has_db:
                err_msg = "备份缺少 vault.db"
            else:
                with tempfile.TemporaryDirectory(prefix="cv-verify-") as td:
                    tmp_db = Path(td) / "vault.db"
                    with z.open("vault.db", "r") as src, tmp_db.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
                    conn = None
                    try:
                        conn = sqlite3.connect(str(tmp_db))
                        row = conn.execute("PRAGMA quick_check(1)").fetchone()
                        db_check = str(row[0]) if row else "unknown"
                        db_ok = (db_check.lower() == "ok")
                        if db_ok:
                            try:
                                cnt_r = conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()
                                db_snaps = int(cnt_r[0]) if cnt_r else 0
                            except sqlite3.DatabaseError:
                                db_snaps = None
                            try:
                                from cv_continuity_db import continuity_counts
                                continuity_info = continuity_counts(conn)
                            except Exception:
                                continuity_info = {}
                        else:
                            continuity_info = {}
                            err_msg = f"SQLite quick_check 异常: {db_check}"
                    except sqlite3.DatabaseError as e:
                        db_check = f"error: {e}"
                        db_ok = False
                        continuity_info = {}
                        err_msg = f"SQLite 读取失败: {e}"
                    finally:
                        if conn is not None:
                            conn.close()
    except (zipfile.BadZipFile, OSError) as e:
        continuity_info = {}
        err_msg = f"ZIP 无法读取: {e}"

    return {
        "ok": bool(crc_ok and has_db and db_ok),
        "name": target.name,
        "path": str(target),
        "size_bytes": int(st.st_size),
        "size_mb": round(st.st_size / 1048576, 2),
        "sha256": zip_sha,
        "crc_ok": crc_ok,
        "bad_member": bad_member,
        "has_db": has_db,
        "db_ok": db_ok,
        "db_check": db_check,
        "db_snapshots": db_snaps,
        "zip_snapshots": zip_snaps,
        "continuity": continuity_info,
        "files_count": files_cnt,
        "error": err_msg,
    }


def _validate_update_url(url: str) -> str:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    if parsed.scheme not in ("https", "http"):
        raise ValueError(f"不支持的下载协议: {parsed.scheme or '(空)'}")
    if parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("非本机回环更新源必须使用 HTTPS")
    return url


def parse_sha256sums(text: str) -> dict[str, str]:
    """解析 SHA256SUMS.txt / BSD SHA256 输出为 {basename: hex_digest}。"""
    out = {}
    for raw_ln in str(text or "").splitlines():
        ln = raw_ln.strip()
        if not ln or ln.startswith("#"):
            continue
        m_std = re.match(r"^([0-9a-fA-F]{64})\s+[* ]?(.+?)\s*$", ln)
        if m_std:
            digest = m_std.group(1).lower()
            fname = Path(m_std.group(2).strip()).name
            if fname:
                out[fname] = digest
            continue
        m_bsd = re.match(r"^SHA256\s*\((.+?)\)\s*=\s*([0-9a-fA-F]{64})\s*$", ln, re.I)
        if m_bsd:
            fname = Path(m_bsd.group(1).strip()).name
            digest = m_bsd.group(2).lower()
            if fname:
                out[fname] = digest
    return out


def select_release_assets(
    release_data: dict,
    exe_name: str = "ContextVault.exe",
    checksum_names: tuple[str, ...] = ("SHA256SUMS.txt", "SHA256SUMS"),
) -> dict:
    """从 GitHub Release API 响应中提取版本、热更新业务包、安装程序、便携 EXE 和 SHA256SUMS 资产。"""
    assets = release_data.get("assets") if isinstance(release_data, dict) else None
    if not isinstance(assets, list):
        assets = []
    exe_asset = None
    exe_fallback = None
    bundle_asset = None
    setup_asset = None
    chk_asset = None
    want_exe = str(exe_name or "ContextVault.exe").lower()
    want_chks = {n.lower() for n in checksum_names}

    def _extract_digest(asset: dict | None) -> str | None:
        if not isinstance(asset, dict):
            return None
        raw_d = str(asset.get("digest") or "").strip()
        if raw_d.lower().startswith("sha256:"):
            cand = raw_d.split(":", 1)[1].strip().lower()
            if re.fullmatch(r"[0-9a-f]{64}", cand):
                return cand
        return None

    for a in assets:
        if not isinstance(a, dict):
            continue
        name = str(a.get("name") or "").strip()
        low = name.lower()
        if low == want_exe and exe_asset is None:
            exe_asset = a
        elif (
            low.endswith(".exe")
            and "setup" not in low
            and "installer" not in low
            and want_exe == "contextvault.exe"
            and exe_fallback is None
        ):
            exe_fallback = a
        if (
            low.endswith(".zip")
            and (low.startswith("contextvault-app-") or low.startswith("context-vault-app-"))
            and bundle_asset is None
        ):
            bundle_asset = a
        if (
            low.endswith(".exe")
            and ("setup" in low or "installer" in low)
            and setup_asset is None
        ):
            setup_asset = a
        if (low in want_chks or low.endswith("sha256sums.txt")) and chk_asset is None:
            chk_asset = a

    chosen_exe = exe_asset or exe_fallback
    return {
        "version": str((release_data or {}).get("tag_name") or "").lstrip("vV"),
        "html_url": str((release_data or {}).get("html_url") or ""),
        "exe_name": str(chosen_exe.get("name") or exe_name) if chosen_exe else exe_name,
        "exe_url": str(chosen_exe.get("browser_download_url") or "") if chosen_exe else "",
        "exe_digest": _extract_digest(chosen_exe),
        "bundle_name": str(bundle_asset.get("name") or "") if bundle_asset else "",
        "bundle_url": str(bundle_asset.get("browser_download_url") or "") if bundle_asset else "",
        "bundle_digest": _extract_digest(bundle_asset),
        "setup_name": str(setup_asset.get("name") or "") if setup_asset else "",
        "setup_url": str(setup_asset.get("browser_download_url") or "") if setup_asset else "",
        "setup_digest": _extract_digest(setup_asset),
        "checksum_name": str(chk_asset.get("name") or "") if chk_asset else "",
        "checksum_url": str(chk_asset.get("browser_download_url") or "") if chk_asset else "",
    }


def download_and_verify_exe(
    exe_url: str,
    dest_dir: Path,
    expected_sha256: str | None = None,
    checksum_url: str | None = None,
    filename: str = "ContextVault.exe.new",
    match_name: str = "ContextVault.exe",
    timeout: float = 30.0,
) -> dict:
    """流式下载更新包并强制校验 SHA-256，校验通过才落盘目标文件名。"""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    _validate_update_url(exe_url)
    expected = str(expected_sha256 or "").strip().lower()
    if expected and not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("expected_sha256 格式无效 (需 64 位十六进制)")

    if not expected:
        if not checksum_url:
            raise ValueError("缺少 SHA-256 校验值或 checksum_url，已拒绝无校验更新")
        _validate_update_url(checksum_url)
        req_c = urllib.request.Request(
            checksum_url,
            headers={"User-Agent": user_agent()},
        )
        with urllib.request.urlopen(req_c, timeout=timeout) as r:
            chk_text = r.read().decode("utf-8", errors="replace")
        sums = parse_sha256sums(chk_text)
        m_low = str(match_name or "ContextVault.exe").lower()
        for k, v in sums.items():
            if k.lower() == m_low:
                expected = v
                break
        if not expected:
            raise ValueError(f"校验文件中未找到 {match_name} 的 SHA-256 条目")

    safe_fn = Path(str(filename or "ContextVault.exe.new")).name
    part_path = dest / f".{safe_fn}.{os.getpid()}.part"
    target_path = dest / safe_fn
    h = hashlib.sha256()
    size_bytes = 0
    try:
        req_e = urllib.request.Request(
            exe_url,
            headers={"User-Agent": user_agent()},
        )
        with urllib.request.urlopen(req_e, timeout=timeout) as r, part_path.open("wb") as fh:
            while True:
                chunk = r.read(1024 * 128)
                if not chunk:
                    break
                fh.write(chunk)
                h.update(chunk)
                size_bytes += len(chunk)
        actual = h.hexdigest().lower()
        if actual != expected:
            try:
                part_path.unlink()
            except OSError:
                pass
            raise ValueError(
                f"SHA-256 校验失败: 期望 {expected[:16]}..., 实际 {actual[:16]}..."
            )
        os.replace(part_path, target_path)
    except Exception:
        if part_path.exists():
            try:
                part_path.unlink()
            except OSError:
                pass
        raise

    return {
        "ok": True,
        "path": str(target_path),
        "sha256": actual,
        "size_bytes": size_bytes,
    }


def _safe_cmd_path(p: Path) -> str:
    s = str(p)
    if any(ch in s for ch in ('"', "\r", "\n", "%", "&", "|", "<", ">", "^", "\x00")):
        raise ValueError(f"路径包含不安全字符，无法写入更新脚本: {s}")
    return s


def write_windows_update_script(
    current_exe: Path,
    new_exe: Path,
    pid: int,
    script_path: Path | None = None,
    relaunch: bool = True,
) -> Path:
    """生成 Windows 自替换批处理脚本 (等待进程退出后覆盖 exe 并可选重拉)。"""
    cur_s = _safe_cmd_path(Path(current_exe))
    new_s = _safe_cmd_path(Path(new_exe))
    pid_i = int(pid)
    if pid_i < 0:
        raise ValueError(f"非法 PID: {pid}")
    out_p = Path(script_path) if script_path is not None else (Path(new_exe).parent / f"cv-apply-update-{pid_i}.cmd")
    out_p.parent.mkdir(parents=True, exist_ok=True)
    relaunch_line = f'if exist "%TARGET%" start "" "%TARGET%"\n' if relaunch else ""
    body = (
        "@echo off\n"
        "@chcp 65001 >nul\n"
        "setlocal\n"
        f'set "TARGET={cur_s}"\n'
        f'set "STAGED={new_s}"\n'
        f'set "PID={pid_i}"\n'
        "for /L %%i in (1,1,30) do (\n"
        '  tasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul\n'
        "  if errorlevel 1 goto apply\n"
        "  ping -n 2 127.0.0.1 >nul\n"
        ")\n"
        ":apply\n"
        "for /L %%r in (1,1,10) do (\n"
        '  move /Y "%STAGED%" "%TARGET%" >nul 2>nul\n'
        "  if not errorlevel 1 goto done\n"
        "  ping -n 2 127.0.0.1 >nul\n"
        ")\n"
        ":done\n"
        f"{relaunch_line}"
        '(goto) 2>nul & del "%~f0"\n'
    )
    _cv().atomic_write_text(out_p, body)
    return out_p


def cmd_backup(args):
    """vault 一致性备份 CLI 包装 (含列表/校验与创建)。"""
    vault = _cv().vault_dir(args)
    out_dir = Path(args.out).expanduser() if getattr(args, "out", None) else None
    if getattr(args, "list", False):
        res = list_backups_api(vault, out_dir=out_dir)
        print(f"备份目录: {res['backup_dir']} (共 {res['count']} 份)")
        for it in res["backups"]:
            mark = "OK" if it["valid_zip"] and it["has_db"] else "损坏"
            print(f"  [{mark}] {it['name']}  {it['size_mb']:.2f} MB  "
                  f"{it['snapshots_count']} 快照  {it['mtime']}")
        return
    verify_arg = getattr(args, "verify", None)
    if verify_arg is not None:
        try:
            res = verify_backup_api(vault, verify_arg or None, out_dir=out_dir)
        except (ValueError, FileNotFoundError) as e:
            raise SystemExit(str(e))
        mark = "OK" if res["ok"] else "FAILED"
        print(f"校验 [{mark}]: {res['name']} ({res['size_mb']:.2f} MB · sha256={res['sha256'][:12]}...)")
        print(f"  ZIP CRC={res['crc_ok']} · vault.db={res['db_check']} · 快照={res['zip_snapshots']}")
        if not res["ok"]:
            raise SystemExit(res.get("error") or "备份校验失败")
        return
    try:
        res = backup_vault_api(vault, keep=int(getattr(args, "keep", 5) or 5), out_dir=out_dir)
    except ValueError as e:
        raise SystemExit(str(e))
    for ln in res["logs"]:
        print(ln)


# ---------------- Antigravity 薄插件安装 / 状态 / 卸载 ----------------

def _agy_plugin_source_dir() -> Path:
    app_root = (os.environ.get("CV_APP_ROOT") or "").strip()
    if app_root:
        cand = Path(app_root) / "plugins" / "context-vault-agy"
        if cand.is_dir():
            return cand
    return Path(__file__).resolve().parent.parent / "plugins" / "context-vault-agy"


def _agy_plugin_default_target() -> Path:
    return Path(_cv().HOME) / ".gemini" / "config" / "plugins" / "context-vault-agy"


def _agy_plugin_data_dir() -> Path:
    raw = os.environ.get("PLUGIN_DATA") or os.environ.get("CONTEXT_VAULT_AGY_DATA") or ""
    if raw.strip():
        return Path(raw.strip()).expanduser()
    ag_dir = Path(_cv().HOME) / ".gemini" / "antigravity" / "plugin_data" / "context-vault-agy"
    legacy_dir = Path(_cv().HOME) / ".gemini" / "plugin-data" / "context-vault-agy"
    return ag_dir if (ag_dir.exists() or not legacy_dir.exists()) else legacy_dir


def _probe_healthz_url(url: str, timeout: float = 2.0) -> bool:
    import urllib.request
    if not url:
        return False
    try:
        req = urllib.request.Request(f"{url.rstrip('/')}/healthz", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _read_plugin_version(plugin_dir: Path) -> str:
    pj = plugin_dir / "plugin.json"
    if not pj.is_file():
        return ""
    try:
        data = json.loads(pj.read_text(encoding="utf-8"))
        return str(data.get("version") or "").strip() if isinstance(data, dict) else ""
    except (OSError, ValueError):
        return ""


def _find_system_python() -> str:
    """在冻结桌面版模式下查找本机可用的系统 Python 3.9+ 解释器（跳过 WindowsApps 空壳）。"""
    cands: list[str] = []
    for name in ("python3", "python"):
        found = shutil.which(name)
        if found:
            cands.append(found)
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA") or (Path(_cv().HOME) / "AppData" / "Local"))
        prog_py = local_app / "Programs" / "Python"
        if prog_py.is_dir():
            for p in sorted(prog_py.glob("Python3*/python.exe"), reverse=True):
                cands.append(str(p))
    seen: set[str] = set()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    for raw in cands:
        try:
            rp = str(Path(raw).expanduser().resolve())
        except OSError:
            continue
        key = rp.casefold()
        if key in seen or "windowsapps" in key:
            continue
        seen.add(key)
        p = Path(rp)
        if not p.is_file() or p.name.casefold().startswith("contextvault"):
            continue
        try:
            proc = subprocess.run(
                [rp, "-c", "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}')"],
                capture_output=True,
                text=True,
                timeout=4,
                creationflags=flags,
            )
            if proc.returncode == 0:
                parts = (proc.stdout or "").strip().split(".")
                if len(parts) >= 2 and (int(parts[0]), int(parts[1])) >= (3, 9):
                    return rp
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
    return ""


def _probe_runtime_script_runner(exe_path: Path) -> bool:
    if not exe_path.is_file():
        return False
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            [str(exe_path), "--runtime-info"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=flags,
        )
        if proc.returncode != 0:
            return False
        info = json.loads(proc.stdout or "{}")
        return bool(isinstance(info, dict) and info.get("script_runner"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def _resolve_agy_plugin_runner(python_path: str | None = None) -> tuple[str, list[str], str]:
    """解析插件执行器: (executable, extra_args, mode)。优先系统 Python 3.9+，冻结桌面版可回退内置 --run-script。"""
    if python_path and str(python_path).strip():
        py_resolved = str(Path(str(python_path).strip()).expanduser().resolve())
        if not Path(py_resolved).is_file():
            raise FileNotFoundError(f"指定的 Python 解释器不存在: {py_resolved}")
        return py_resolved, [], "custom_python"

    is_frozen = bool(getattr(sys, "frozen", False))
    if not is_frozen:
        py_resolved = str(Path(sys.executable).expanduser().resolve())
        if not Path(py_resolved).is_file():
            raise FileNotFoundError(f"Python 解释器不存在: {py_resolved}")
        return py_resolved, [], "system_python"

    sys_py = _find_system_python()
    if sys_py:
        return sys_py, [], "system_python"

    rt_exe_raw = (os.environ.get("CV_RUNTIME_EXE") or sys.executable or "").strip()
    if rt_exe_raw:
        rt_exe = Path(rt_exe_raw).expanduser().resolve()
        if _probe_runtime_script_runner(rt_exe):
            return str(rt_exe), ["--run-script"], "bundled_runtime"

    raise RuntimeError(
        "未检测到系统 Python 3.9+，且当前桌面底座暂不支持内置脚本模式；"
        "请升级至最新版 ContextVault 安装程序，或安装 Python 3.9+ 后重试。"
    )


def _replace_plugin_placeholders(
    file_path: Path,
    python_exe: str,
    plugin_root: str,
    *,
    runner_args: list[str] | tuple[str, ...] = (),
) -> None:
    if not file_path.is_file():
        return
    raw = file_path.read_text(encoding="utf-8")
    py_norm = python_exe.replace("\\", "/")
    root_norm = plugin_root.replace("\\", "/")
    extra = [str(a) for a in runner_args if str(a).strip()]
    if file_path.name == "sidecar.json":
        updated = raw.replace("__PYTHON__", py_norm).replace("__PLUGIN_ROOT__", root_norm)
        parsed = json.loads(updated)
        if isinstance(parsed, dict) and extra:
            cur_args = parsed.get("args") if isinstance(parsed.get("args"), list) else []
            if cur_args[:len(extra)] != extra:
                parsed["args"] = [*extra, *cur_args]
            updated = json.dumps(parsed, ensure_ascii=False, indent=2) + "\n"
        _cv().atomic_write_text(file_path, updated)
        return

    if extra:
        # hooks.json 命令格式为 `"\"__PYTHON__\" \"__PLUGIN_ROOT__/src/...\""`
        arg_tail = " ".join(extra)
        updated = raw.replace('\\"__PYTHON__\\"', f'\\"{py_norm}\\" {arg_tail}')
        updated = updated.replace("__PYTHON__", py_norm).replace("__PLUGIN_ROOT__", root_norm)
    else:
        updated = raw.replace("__PYTHON__", py_norm).replace("__PLUGIN_ROOT__", root_norm)
    # 校验替换后仍为合法 JSON
    json.loads(updated)
    _cv().atomic_write_text(file_path, updated)


def agy_plugin_install_api(
    *,
    source: Path | None = None,
    target: Path | None = None,
    python_path: str | None = None,
) -> dict:
    """安装或更新 context-vault-agy 薄插件并固化 Python/内置运行时绝对路径（不改动 config.json）。"""
    src_dir = (Path(source) if source is not None else _agy_plugin_source_dir()).resolve()
    if not src_dir.is_dir() or not (src_dir / "plugin.json").is_file():
        raise FileNotFoundError(
            f"未找到插件源码目录: {src_dir}（PyPI 轻量包不含 Antigravity 插件源码；请使用 Windows 桌面安装版或克隆 GitHub 仓库后安装）"
        )
    dst_dir = (Path(target) if target is not None else _agy_plugin_default_target()).expanduser().resolve()
    py_resolved, runner_args, runner_mode = _resolve_agy_plugin_runner(python_path)

    ignore_names = {"__pycache__", ".pytest_cache", ".git", "data"}
    # 收集源端相对文件清单，清理目标目录中的陈旧文件
    src_files: dict[Path, Path] = {}
    for item in src_dir.rglob("*"):
        if any(part in ignore_names for part in item.relative_to(src_dir).parts):
            continue
        if item.is_file() and item.suffix != ".pyc":
            src_files[item.relative_to(src_dir)] = item

    dst_dir.mkdir(parents=True, exist_ok=True)
    removed_stale = 0
    for existing in sorted(dst_dir.rglob("*"), reverse=True):
        rel = existing.relative_to(dst_dir)
        if any(part in ignore_names for part in rel.parts):
            continue
        if existing.is_file() and rel not in src_files:
            existing.unlink(missing_ok=True)
            removed_stale += 1
        elif existing.is_dir():
            try:
                if not any(existing.iterdir()):
                    existing.rmdir()
            except OSError:
                pass

    copied = 0
    for rel, sp in src_files.items():
        dp = dst_dir / rel
        dp.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sp, dp)
        copied += 1

    # 固化 Python / 内置运行时绝对路径与插件根目录（解决 Windows GUI 子进程 PATH 缺失问题）
    hooks_json = dst_dir / "hooks.json"
    sidecar_json = dst_dir / "sidecars" / "bridge" / "sidecar.json"
    _replace_plugin_placeholders(hooks_json, py_resolved, str(dst_dir), runner_args=runner_args)
    _replace_plugin_placeholders(sidecar_json, py_resolved, str(dst_dir), runner_args=runner_args)

    return {
        "ok": True,
        "source": str(src_dir),
        "target": str(dst_dir),
        "python": py_resolved,
        "runner_args": runner_args,
        "runner_mode": runner_mode,
        "version": _read_plugin_version(dst_dir),
        "copied_files": copied,
        "removed_stale": removed_stale,
        "hooks_json": str(hooks_json),
        "sidecar_json": str(sidecar_json),
    }


def _agy_plugin_bridge_candidates() -> list[Path]:
    cands: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        key = str(p).casefold()
        if key not in seen:
            seen.add(key)
            cands.append(p)

    for env_key in ("PLUGIN_DATA", "CONTEXT_VAULT_AGY_DATA"):
        raw = (os.environ.get(env_key) or "").strip()
        if raw:
            _add(Path(raw).expanduser() / "bridge.json")
    home = Path(_cv().HOME)
    _add(home / ".gemini" / "antigravity" / "plugin_data" / "context-vault-agy" / "bridge.json")
    _add(home / ".gemini" / "plugin-data" / "context-vault-agy" / "bridge.json")
    return cands


def agy_plugin_status_api(
    vault: Path | None = None,
    *,
    target: Path | None = None,
) -> dict:
    """检查插件安装状态、版本一致性、运行器有效性、Sidecar 与 Vault 连通性。"""
    src_dir = _agy_plugin_source_dir()
    source_available = (src_dir / "plugin.json").is_file()
    source_version = _read_plugin_version(src_dir) if source_available else ""
    dst_dir = (Path(target) if target is not None else _agy_plugin_default_target()).expanduser().resolve()
    installed = (dst_dir / "plugin.json").is_file()
    installed_version = _read_plugin_version(dst_dir) if installed else ""
    antigravity_detected = (Path(_cv().HOME) / ".gemini").is_dir()
    python_path = ""
    python_ok = False
    runner_mode = "missing"
    if installed:
        try:
            sc = json.loads((dst_dir / "sidecars" / "bridge" / "sidecar.json").read_text(encoding="utf-8"))
            python_path = str(sc.get("command") or "")
            sc_args = sc.get("args") if isinstance(sc.get("args"), list) else []
            python_ok = bool(python_path and python_path != "__PYTHON__" and Path(python_path).is_file())
            if python_ok:
                if sc_args and str(sc_args[0]) == "--run-script":
                    runner_mode = "bundled_runtime"
                elif Path(python_path).name.casefold().startswith("contextvault"):
                    # 旧版误将裸 ContextVault.exe 写入 command（缺 --run-script）
                    python_ok = False
                    runner_mode = "invalid_frozen_exe"
                else:
                    runner_mode = "system_python"
        except (OSError, ValueError):
            python_ok = False
    needs_update = bool(
        installed
        and (
            (source_version and installed_version and source_version != installed_version)
            or (not python_ok and source_available)
        )
    )

    bridge_path = _agy_plugin_data_dir() / "bridge.json"
    bridge_url = ""
    bridge_alive = False
    for cand in _agy_plugin_bridge_candidates():
        if not cand.is_file():
            continue
        try:
            bd = json.loads(cand.read_text(encoding="utf-8"))
            cand_url = str(bd.get("url") or "")
            cand_alive = _probe_healthz_url(cand_url)
            if not bridge_url:
                bridge_path, bridge_url, bridge_alive = cand, cand_url, cand_alive
            if cand_alive:
                bridge_path, bridge_url, bridge_alive = cand, cand_url, True
                break
        except (OSError, ValueError):
            continue

    serve_candidates: list[Path] = []
    seen_sf: set[str] = set()

    def _add_sf(p: Path) -> None:
        key = str(p).casefold()
        if key not in seen_sf:
            seen_sf.add(key)
            serve_candidates.append(p)

    if vault is not None:
        _add_sf(Path(vault) / "serve.json")
    vdir_env = os.environ.get("CV_VAULT_DIR") or ""
    if vdir_env.strip():
        _add_sf(Path(vdir_env.strip()).expanduser() / "serve.json")
    ptr_file = Path(_cv().HOME) / ".context-vault" / "config.json"
    if ptr_file.is_file():
        try:
            ptr_cfg = json.loads(ptr_file.read_text(encoding="utf-8"))
            if isinstance(ptr_cfg, dict) and str(ptr_cfg.get("vault") or "").strip():
                _add_sf(Path(str(ptr_cfg["vault"]).strip()).expanduser() / "serve.json")
        except (OSError, ValueError):
            pass
    for sf_def in (
        Path(_cv().HOME) / ".context-vault" / "serve.json",
        Path(_cv().HOME) / ".context-vault" / "vault" / "serve.json",
        Path.cwd() / "vault" / "serve.json",
    ):
        _add_sf(sf_def)
    vault_url = ""
    vault_alive = False
    for sf in serve_candidates:
        if not sf.is_file():
            continue
        try:
            sd = json.loads(sf.read_text(encoding="utf-8"))
            cand = str(sd.get("url") or "").strip()
            if not cand and sd.get("port"):
                cand = f"http://127.0.0.1:{int(sd['port'])}"
            if cand:
                vault_url = cand
                vault_alive = _probe_healthz_url(cand)
                if vault_alive:
                    break
        except (OSError, ValueError):
            continue

    return {
        "installed": installed,
        "antigravity_detected": antigravity_detected,
        "source_available": source_available,
        "source_version": source_version,
        "installed_version": installed_version,
        "needs_update": needs_update,
        "target": str(dst_dir),
        "python": python_path,
        "python_ok": python_ok,
        "runner_mode": runner_mode,
        "bridge_json": str(bridge_path),
        "bridge_url": bridge_url,
        "bridge_alive": bridge_alive,
        "vault_url": vault_url,
        "vault_alive": vault_alive,
    }


def agy_plugin_uninstall_api(*, target: Path | None = None) -> dict:
    """安全卸载已安装插件目录（默认保留 PLUGIN_DATA 用户配置与状态）。"""
    dst_dir = (Path(target) if target is not None else _agy_plugin_default_target()).expanduser().resolve()
    existed = dst_dir.exists()
    if existed:
        if not (dst_dir / "plugin.json").is_file() and dst_dir.name != "context-vault-agy":
            raise ValueError(f"拒绝删除非 context-vault-agy 插件目录: {dst_dir}")
        shutil.rmtree(dst_dir)
    return {
        "ok": True,
        "removed": existed,
        "target": str(dst_dir),
        "data_dir_preserved": str(_agy_plugin_data_dir()),
    }


def cmd_agy_plugin(args):
    """CLI 入口: cv agy-plugin install|status|uninstall。"""
    sub = getattr(args, "agy_plugin_cmd", "")
    target = Path(args.target) if getattr(args, "target", None) else None
    if sub == "install":
        res = agy_plugin_install_api(target=target, python_path=getattr(args, "python", None))
        print(f"已安装 Context Vault Antigravity 插件: {res['target']}")
        print(f"  复制文件: {res['copied_files']} 个 · 清理陈旧: {res['removed_stale']} 个")
        print(f"  固化 Python: {res['python']}")
        print("  未修改 ~/.gemini/config/config.json")
        print("下一步: 在 Antigravity 插件管理页重新加载 / 启用 `Context Vault` (context-vault-agy)。")
        return
    if sub == "status":
        vault = _cv().vault_dir(args)
        st = agy_plugin_status_api(vault, target=target)
        print(f"插件目录: {st['target']} ({'已安装' if st['installed'] else '未安装'})")
        print(f"  Python 路径: {st['python'] or '—'} ({'有效' if st['python_ok'] else '无效或缺失'})")
        print(f"  Sidecar Bridge: {st['bridge_url'] or '未启动'} ({'在线' if st['bridge_alive'] else '离线'})")
        print(f"  Context Vault 服务: {st['vault_url'] or '未发现 serve.json'} ({'在线' if st['vault_alive'] else '离线'})")
        return
    if sub == "uninstall":
        res = agy_plugin_uninstall_api(target=target)
        if res["removed"]:
            print(f"已卸载插件目录: {res['target']}")
        else:
            print(f"插件目录不存在，无需卸载: {res['target']}")
        print(f"已保留用户配置与状态目录: {res['data_dir_preserved']}")
        return


# ---------------- 跨平台后台守护服务 (cv daemon) ----------------

_DAEMON_LAUNCHD_LABEL = "cn.nghqqa.context-vault"
_DAEMON_SYSTEMD_NAME = "context-vault.service"


def _resolve_daemon_command(vault: Path | None = None, port: int = 8791, host: str = "127.0.0.1") -> list[str]:
    cv_bin = shutil.which("cv")
    if cv_bin and not Path(cv_bin).name.casefold().startswith("contextvault"):
        base_cmd = [str(Path(cv_bin).resolve())]
    else:
        cv_script = Path(__file__).resolve().parent / "cv.py"
        base_cmd = [str(Path(sys.executable).resolve()), str(cv_script)]
    cmd = [*base_cmd, "serve", "--host", str(host), "--port", str(int(port)), "--no-open"]
    if vault is not None:
        cmd.extend(["--vault", str(Path(vault).expanduser().resolve())])
    return cmd


def _daemon_unit_path(platform_name: str, home: Path) -> tuple[str, Path | None]:
    if platform_name == "darwin":
        return "launchd", home / "Library" / "LaunchAgents" / f"{_DAEMON_LAUNCHD_LABEL}.plist"
    if platform_name.startswith("linux"):
        return "systemd_user", home / ".config" / "systemd" / "user" / _DAEMON_SYSTEMD_NAME
    if platform_name == "win32":
        return "windows_run_key", None
    return "unsupported", None


def close_to_tray_api(enabled: bool | None = None, *, home: Path | None = None) -> dict:
    """读写桌面端关闭窗口行为（True=缩进托盘常驻；False=点关闭直接彻底退出，不留后台）。"""
    h = Path(home).expanduser().resolve() if home is not None else Path(_cv().HOME).expanduser().resolve()
    cfg_path = h / ".context-vault" / "config.json"
    cfg: dict = {}
    if cfg_path.is_file():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg = loaded
        except (OSError, ValueError):
            cfg = {}
    if enabled is not None:
        cfg["close_to_tray"] = bool(enabled)
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        _cv().atomic_write_text(cfg_path, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
    cur = bool(cfg.get("close_to_tray", True))
    desktop_avail = bool(
        (os.environ.get("CV_DESKTOP_WINDOW") or "").strip() == "1"
        or getattr(sys, "frozen", False)
    )
    return {
        "available": desktop_avail,
        "enabled": cur,
        "config_path": str(cfg_path),
        "reason": "" if desktop_avail else "仅 Windows 桌面安装版生效；当前为命令行/浏览器控制台模式，关闭终端即退出。",
    }


def daemon_status_api(
    *,
    platform_name: str | None = None,
    home: Path | None = None,
) -> dict:
    """查询跨平台后台常驻服务配置状态（macOS launchd / Linux systemd --user / Windows Run 键）。"""
    plat = (platform_name or sys.platform).lower()
    h = Path(home).expanduser().resolve() if home is not None else Path(_cv().HOME).expanduser().resolve()
    kind, unit_path = _daemon_unit_path(plat, h)
    installed = False
    command = ""
    if kind in ("launchd", "systemd_user") and unit_path is not None:
        installed = unit_path.is_file()
        if installed:
            try:
                raw = unit_path.read_text(encoding="utf-8", errors="replace")
                for line in raw.splitlines():
                    if line.startswith("ExecStart="):
                        command = line.split("=", 1)[1].strip()
                        break
                if not command and kind == "launchd":
                    import plistlib
                    pdata = plistlib.loads(unit_path.read_bytes())
                    prog = pdata.get("ProgramArguments")
                    if isinstance(prog, list):
                        command = " ".join(str(x) for x in prog)
            except Exception:
                pass
    elif kind == "windows_run_key" and plat == "win32" and sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
                val, _ = winreg.QueryValueEx(key, "ContextVault")
                installed = bool(val)
                command = str(val or "")
        except OSError:
            installed = False
    return {
        "platform": plat,
        "supported": kind != "unsupported",
        "service_kind": kind,
        "unit_path": str(unit_path) if unit_path is not None else "",
        "installed": installed,
        "command": command,
    }


def daemon_install_api(
    *,
    vault: Path | None = None,
    port: int = 8791,
    host: str = "127.0.0.1",
    platform_name: str | None = None,
    home: Path | None = None,
    activate: bool = True,
) -> dict:
    """安装跨平台用户级后台常驻服务（纯标准库，不需管理员权限）。"""
    plat = (platform_name or sys.platform).lower()
    h = Path(home).expanduser().resolve() if home is not None else Path(_cv().HOME).expanduser().resolve()
    kind, unit_path = _daemon_unit_path(plat, h)
    if kind == "unsupported":
        raise RuntimeError(f"当前平台暂不支持自动注册后台守护: {plat}")

    log_dir = h / ".context-vault" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    cmd = _resolve_daemon_command(vault=vault, port=port, host=host)
    activated = False
    note = ""

    if kind == "launchd" and unit_path is not None:
        import plistlib
        unit_path.parent.mkdir(parents=True, exist_ok=True)
        plist_obj = {
            "Label": _DAEMON_LAUNCHD_LABEL,
            "ProgramArguments": cmd,
            "RunAtLoad": True,
            "KeepAlive": True,
            "StandardOutPath": str(log_dir / "daemon.log"),
            "StandardErrorPath": str(log_dir / "daemon.err.log"),
            "EnvironmentVariables": {"PYTHONUTF8": "1"},
        }
        unit_path.write_bytes(plistlib.dumps(plist_obj))
        if activate and sys.platform == "darwin" and shutil.which("launchctl"):
            subprocess.run(["launchctl", "unload", str(unit_path)], capture_output=True, timeout=8)
            proc = subprocess.run(["launchctl", "load", "-w", str(unit_path)], capture_output=True, text=True, timeout=8)
            activated = proc.returncode == 0
            note = (proc.stderr or proc.stdout or "").strip()
    elif kind == "systemd_user" and unit_path is not None:
        import shlex
        unit_path.parent.mkdir(parents=True, exist_ok=True)
        exec_line = " ".join(shlex.quote(x) for x in cmd)
        unit_text = "\n".join([
            "[Unit]",
            "Description=Context Vault Local Knowledge & MCP Server",
            "After=network.target",
            "",
            "[Service]",
            "Type=simple",
            f"ExecStart={exec_line}",
            "Restart=on-failure",
            "RestartSec=3",
            "Environment=PYTHONUTF8=1",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ])
        _cv().atomic_write_text(unit_path, unit_text)
        if activate and sys.platform.startswith("linux") and shutil.which("systemctl"):
            subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, timeout=8)
            proc = subprocess.run(["systemctl", "--user", "enable", "--now", _DAEMON_SYSTEMD_NAME], capture_output=True, text=True, timeout=8)
            activated = proc.returncode == 0
            note = (proc.stderr or proc.stdout or "").strip()
    elif kind == "windows_run_key":
        if sys.platform != "win32":
            raise RuntimeError("Windows Run 键注册只能在 Windows 上执行")
        import winreg
        exe_cand = Path(os.environ.get("LOCALAPPDATA") or (h / "AppData" / "Local")) / "ContextVault" / "ContextVault.exe"
        if exe_cand.is_file():
            run_val = f'"{exe_cand}" --minimized'
        else:
            run_val = subprocess.list2cmdline(cmd)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            winreg.SetValueEx(key, "ContextVault", 0, winreg.REG_SZ, run_val)
        activated = True

    st = daemon_status_api(platform_name=plat, home=h)
    st.update({"ok": True, "activated": activated, "note": note})
    return st


def daemon_uninstall_api(
    *,
    platform_name: str | None = None,
    home: Path | None = None,
    activate: bool = True,
) -> dict:
    """卸载跨平台后台守护配置（不删除 Vault 数据）。"""
    plat = (platform_name or sys.platform).lower()
    h = Path(home).expanduser().resolve() if home is not None else Path(_cv().HOME).expanduser().resolve()
    kind, unit_path = _daemon_unit_path(plat, h)
    removed = False
    if kind == "launchd" and unit_path is not None:
        if activate and sys.platform == "darwin" and unit_path.is_file() and shutil.which("launchctl"):
            subprocess.run(["launchctl", "unload", "-w", str(unit_path)], capture_output=True, timeout=8)
        if unit_path.is_file():
            unit_path.unlink(missing_ok=True)
            removed = True
    elif kind == "systemd_user" and unit_path is not None:
        if activate and sys.platform.startswith("linux") and shutil.which("systemctl"):
            subprocess.run(["systemctl", "--user", "disable", "--now", _DAEMON_SYSTEMD_NAME], capture_output=True, timeout=8)
        if unit_path.is_file():
            unit_path.unlink(missing_ok=True)
            removed = True
        if activate and sys.platform.startswith("linux") and shutil.which("systemctl"):
            subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, timeout=8)
    elif kind == "windows_run_key" and sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, "ContextVault")
                removed = True
        except OSError:
            removed = False
    st = daemon_status_api(platform_name=plat, home=h)
    st.update({"ok": True, "removed": removed})
    return st


def cmd_daemon(args):
    """CLI 入口: cv daemon install|uninstall|status。"""
    sub = getattr(args, "daemon_cmd", "")
    if sub == "status":
        st = daemon_status_api()
        print(f"平台: {st['platform']} · 模式: {st['service_kind']} · 状态: {'已安装' if st['installed'] else '未安装'}")
        if st.get("unit_path"):
            print(f"  配置文件: {st['unit_path']}")
        if st.get("command"):
            print(f"  启动命令: {st['command']}")
        return
    if sub == "install":
        vault = _cv().vault_dir(args) if getattr(args, "vault", None) else None
        res = daemon_install_api(
            vault=vault,
            port=int(getattr(args, "port", 8791) or 8791),
            host=str(getattr(args, "host", "127.0.0.1") or "127.0.0.1"),
            activate=not bool(getattr(args, "no_activate", False)),
        )
        print(f"已注册后台守护 ({res['service_kind']}): {res['unit_path'] or 'HKCU Run'}")
        print(f"  启动命令: {res['command']}")
        print(f"  激活状态: {'已立即启动' if res.get('activated') else '配置已写入（登录时自动生效）'}")
        return
    if sub == "uninstall":
        res = daemon_uninstall_api(activate=not bool(getattr(args, "no_activate", False)))
        print(f"{'已移除' if res.get('removed') else '未发现已安装的'}后台守护配置 ({res['service_kind']})")
        return


# ---------------- 一键脱敏诊断包 (cv doctor / /ops/diagnostics) ----------------

_SECRET_PATTERNS = (
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._\-~+/=]{8,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)((?:api[_-]?key|token|secret|password|authorization|bridgeToken|X-Bridge-Token|X-CV-Ctl-Token)[\"'\s:=]+)([^\s\"',;&}]{6,})"), r"\1[REDACTED]"),
    (re.compile(r"\b(?:sk-[A-Za-z0-9_\-]{12,}|ghp_[A-Za-z0-9]{16,}|gho_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z\-_]{20,})\b"), "[REDACTED]"),
)


def _sanitize_diag_text(text: str, home: Path | None = None) -> str:
    s = str(text or "")
    h = Path(home or _cv().HOME).expanduser()
    for variant in {str(h), str(h).replace("\\", "/"), str(h).replace("/", "\\")}:
        if len(variant) >= 4:
            s = re.sub(re.escape(variant), "<HOME>", s, flags=re.IGNORECASE)
    for pat, repl in _SECRET_PATTERNS:
        s = pat.sub(repl, s)
    return s


def _read_sanitized_log_tail(path: Path, home: Path, max_lines: int = 60) -> list[str]:
    if not path.is_file():
        return []
    try:
        raw = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [_sanitize_diag_text(ln, home)[:320] for ln in raw[-max_lines:]]


def diagnostics_summary_api(vault: Path) -> dict:
    """生成可直接附加到 GitHub Issue 的脱敏诊断摘要（绝不含对话正文、密钥或用户名路径）。"""
    import platform
    home = Path(_cv().HOME).expanduser().resolve()
    counts = {"snapshots": 0, "sessions": 0, "memories": 0, "projects": 0}
    db_ok = False
    db_path = Path(vault) / "vault.db"
    if db_path.is_file():
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=3.0)
            try:
                cur = conn.cursor()
                for tbl, key in (
                    ("snapshots", "snapshots"),
                    ("memories", "memories"),
                    ("projects", "projects"),
                ):
                    try:
                        counts[key] = int(cur.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
                    except sqlite3.Error:
                        pass
                try:
                    counts["sessions"] = int(cur.execute("SELECT COUNT(DISTINCT session_id) FROM snapshots").fetchone()[0])
                except sqlite3.Error:
                    pass
                db_ok = True
            finally:
                conn.close()
        except sqlite3.Error:
            db_ok = False

    mcp_raw = {}
    try:
        mcp_raw = _cv().mcp_status_api(vault, probe_cli=False)
    except Exception as exc:
        mcp_raw = {"error": _sanitize_diag_text(str(exc), home)}
    mcp_clients = []
    for cl in (mcp_raw.get("clients") or []):
        if not isinstance(cl, dict):
            continue
        mcp_clients.append({
            "id": cl.get("id"),
            "name": cl.get("name"),
            "detected": bool(cl.get("detected")),
            "configured": bool(cl.get("configured")),
            "config_exists": bool(cl.get("config_exists")),
            "config_path": _sanitize_diag_text(str(cl.get("config_path") or ""), home),
        })

    agy_raw = {}
    try:
        agy_raw = agy_plugin_status_api(vault)
    except Exception as exc:
        agy_raw = {"error": _sanitize_diag_text(str(exc), home)}
    agy_clean = {
        k: (_sanitize_diag_text(v, home) if isinstance(v, str) else v)
        for k, v in agy_raw.items()
    }

    daemon_raw = daemon_status_api(home=home)
    daemon_clean = {
        k: (_sanitize_diag_text(v, home) if isinstance(v, str) else v)
        for k, v in daemon_raw.items()
    }

    log_files = {
        "launcher.log": home / ".context-vault" / "logs" / "launcher.log",
        "tray.log": home / ".context-vault" / "logs" / "tray.log",
        "agy_hook.log": _agy_plugin_data_dir() / "hook.log",
        "agy_sidecar.log": _agy_plugin_data_dir() / "sidecar.log",
    }
    logs_tail = {
        name: _read_sanitized_log_tail(fp, home, max_lines=50)
        for name, fp in log_files.items()
        if fp.is_file()
    }

    rt_ver_raw = (os.environ.get("CV_RUNTIME_VERSION") or "").strip()
    return {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "version": str(getattr(_cv(), "VERSION", "0.0.0")).lstrip("vV"),
        "runtime_mode": rt_ver_raw.isdigit() and int(rt_ver_raw) > 0,
        "runtime_version": int(rt_ver_raw) if rt_ver_raw.isdigit() else 0,
        "desktop_window": (os.environ.get("CV_DESKTOP_WINDOW") or "").strip() == "1",
        "frozen": bool(getattr(sys, "frozen", False)),
        "os": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "vault": {
            "path": _sanitize_diag_text(str(Path(vault).resolve()), home),
            "db_ok": db_ok,
            "counts": counts,
        },
        "mcp_clients": mcp_clients,
        "agy_plugin": agy_clean,
        "daemon": daemon_clean,
        "logs_tail": logs_tail,
        "privacy_notice": "本诊断包仅包含版本、运行状态与脱敏日志尾部，不含任何对话正文、项目文件内容或访问令牌。",
    }


def diagnostics_bundle_zip_bytes(vault: Path) -> tuple[str, bytes]:
    """生成内存中的脱敏诊断 ZIP 包，返回 (filename, bytes)。"""
    import io
    summary = diagnostics_summary_api(vault)
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    fname = f"context-vault-diagnostics-{ts}.zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        readme = (
            "Context Vault Sanitized Diagnostics Bundle\n"
            "==========================================\n"
            "- No conversation text, prompt content, memories, or API tokens are included.\n"
            "- Local home directory paths have been redacted to <HOME>.\n"
            "- You may safely attach this archive to a GitHub Issue at:\n"
            "  https://github.com/nghqqa/context-vault/issues\n"
        )
        zf.writestr("README.txt", readme.encode("utf-8"))
        summary_no_logs = {k: v for k, v in summary.items() if k != "logs_tail"}
        zf.writestr("summary.json", (json.dumps(summary_no_logs, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        for lname, lines in (summary.get("logs_tail") or {}).items():
            zf.writestr(f"logs/{lname}", ("\n".join(lines) + "\n").encode("utf-8"))
    return fname, buf.getvalue()
    raise SystemExit(f"未知子命令: {sub}")


