#!/usr/bin/env python3
"""Generate real Context Vault v0.18.0 product demo videos, posters, SRT subtitles, and screenshots.

Runs strictly against an isolated temporary synthetic vault (never reads user sessions or personal vaults).
Zero paid APIs, zero external uploads, zero copyrighted audio. Silent-readable high-contrast captions.

Usage:
    python scripts/build_demo_videos.py
    python scripts/build_demo_videos.py --only promo,demo
    python scripts/build_demo_videos.py --screenshots-only
"""
from __future__ import annotations

import argparse
import html as html_mod
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))

import cv  # noqa: E402
import cv_evidence_service as cv_evs  # noqa: E402
import cv_ledger  # noqa: E402
import cv_memory  # noqa: E402
import mcp_server  # noqa: E402
from PIL import Image  # noqa: E402
from playwright.sync_api import Page, sync_playwright  # noqa: E402

DIST_ROOT = ROOT / "dist" / "product-demo-v0.18.0"
VIDEO_DIR = DIST_ROOT / "videos"
POSTER_DIR = DIST_ROOT / "posters"
SHOT_DIR = DIST_ROOT / "screenshots"

# Clearly synthetic placeholder secret for redaction demo (never a real credential).
DEMO_FAKE_SECRET = "sk-demo-0000000000000000placeholder"
EXE_SHA256 = "b71bddcdc33360eb49f9e408743d4c7615ab44951a63365c5f9218f7b0287bc3"
WHL_SHA256 = "54ef69e7332793f78af9e66803a53e91a5d9cc6478a7aa6267d930697aa35c32"


def _add_snapshot(
    vault: Path,
    conn,
    *,
    agent: str,
    session_ref: str,
    cwd: str,
    created_at: str,
    conversation: list[dict[str, Any]],
    tokens_in: int = 12000,
    tokens_out: int = 2400,
) -> str:
    env = cv.build_envelope({
        "capture": {
            "agent": agent,
            "source_format": f"{agent}-demo",
            "completeness": "full",
            "session_ref": session_ref,
            "cwd": cwd,
        },
        "conversation": conversation,
        "stats": {
            **cv.zero_stats(),
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cache_read": int(tokens_in * 0.72),
            "cache_write": int(tokens_in * 0.08),
            "total_tokens": tokens_in + tokens_out,
        },
    })
    env["created_at"] = created_at
    sid = cv.snapshot_id(env)
    path = vault / "snapshots" / f"{sid}.json"
    path.write_text(json.dumps(env, ensure_ascii=False, indent=2), encoding="utf-8")
    cv.register_snapshot(conn, env, sid, path)
    return sid


def build_synthetic_vault(root: Path) -> Path:
    """Create a rich, 100% synthetic multi-agent engineering vault."""
    vault = root / "vault"
    (vault / "snapshots").mkdir(parents=True, exist_ok=True)
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    conn.executescript(cv_ledger.USAGE_TABLE)

    long_trace = "\n".join([
        'sqlite3.OperationalError: database is locked',
        '  File "phoenix/storage/index_store.py", line 412, in _write_batch',
        '    conn.execute("INSERT INTO postings(term, doc_id, tf) VALUES (?, ?, ?)", rows)',
        *[f"  trace frame {i:02d}: waiting on sqlite busy handler ({i * 10}ms)" for i in range(18)],
        'ERROR: write transaction aborted after 5000ms busy timeout',
    ])

    _add_snapshot(
        vault, conn,
        agent="claude-code",
        session_ref="demo_phoenix_sqlite_lock",
        cwd=r"D:\demo-projects\phoenix-api",
        created_at="2026-12-08T10:24:00+08:00",
        tokens_in=48200, tokens_out=6400,
        conversation=[
            {"type": "text", "role": "user", "content": "上次 SQLite 并发写入锁冲突报错怎么解决的？后台同步线程和 HTTP 写入同时触发。"},
            {"type": "tool_call", "name": "pytest", "call_id": "call_01", "arguments": {"cmd": "pytest tests/test_index_concurrency.py -q"}},
            {"type": "tool_result", "call_id": "call_01", "is_error": True, "content": long_trace},
            {"type": "text", "role": "assistant", "content": "先尝试调大 busy_timeout=10000 并开启 WAL 模式，但同一进程多线程复用同一写连接仍偶发 SQLITE_BUSY。"},
            {"type": "text", "role": "assistant", "content": "根因：后台 sync 线程与 HTTP 请求线程没有串行化写事务，且只读路由误跑了 CREATE TABLE DDL。\n修复方案：\n1) 只读路径仅在表缺失时执行 DDL；\n2) 所有 SQLite 写入经 ctx._write_lock 串行化；\n3) 连接设置 timeout=30 与 PRAGMA journal_mode=WAL；\n4) 对瞬时锁竞争做最多 3 次指数退避重试。"},
            {"type": "tool_result", "call_id": "call_02", "is_error": False, "content": "$ pytest tests/test_index_concurrency.py -q\n12 passed in 0.84s\nAll concurrent writer threads completed with 0 OperationalError."},
            {"type": "text", "role": "assistant", "content": "验证通过：12 项并发测试全部通过，不再出现 database is locked。涉及文件：phoenix/storage/index_store.py、tests/test_index_concurrency.py。"},
        ],
    )

    _add_snapshot(
        vault, conn,
        agent="codex",
        session_ref="demo_phoenix_winerror32",
        cwd=r"D:\demo-projects\phoenix-api",
        created_at="2026-12-12T15:40:00+08:00",
        tokens_in=26800, tokens_out=3200,
        conversation=[
            {"type": "text", "role": "user", "content": "补充排查 SQLite 并发写入锁冲突测试在 Windows 清理临时目录时报 PermissionError: [WinError 32]。"},
            {"type": "text", "role": "assistant", "content": "踩坑与根因：关闭测试 HTTP Server 前如果未显式调用 idx._close() 释放 SQLite 文件句柄，Windows 会阻止删除临时目录并报 WinError 32。\n修复：在 finally 块统一执行 server.shutdown()、server.server_close()、idx._close()，回归测试通过。"},
        ],
    )

    _add_snapshot(
        vault, conn,
        agent="claude-code",
        session_ref="demo_phoenix_redact_key",
        cwd=r"D:\demo-projects\phoenix-api",
        created_at="2026-12-15T09:12:00+08:00",
        tokens_in=15400, tokens_out=1900,
        conversation=[
            {"type": "text", "role": "user", "content": f"调试 SQLite 并发写入锁冲突时测试日志不小心打印了合成示例占位符 {DEMO_FAKE_SECRET}，导出交接前要记得脱敏。"},
            {"type": "text", "role": "assistant", "content": "已确认不要把任何密钥写入交接文档。生成交接包或导出 Markdown 时，请勾选「脱敏输出」选项（正则替换常见 API Key 模式，建议导出后再人工复核）。"},
        ],
    )

    _add_snapshot(
        vault, conn,
        agent="dsh",
        session_ref="demo_phoenix_webhook_idem",
        cwd=r"D:\demo-projects\phoenix-api",
        created_at="2026-12-18T19:05:00+08:00",
        tokens_in=34100, tokens_out=4800,
        conversation=[
            {"type": "text", "role": "user", "content": "支付回调 Webhook 偶发重复投递，怎么保证接口严格幂等？"},
            {"type": "text", "role": "assistant", "content": "方案：对 (tenant_id, event_id) 建 UNIQUE 约束，同 request_id 同 payload 直接幂等重放 200；同 request_id 不同 payload 返回 409 Conflict。已补单元测试覆盖并发重复回调。"},
        ],
    )

    # Deliberate decoy in another project to showcase pre-truncation project scoping.
    _add_snapshot(
        vault, conn,
        agent="zcode",
        session_ref="demo_orbit_sqlite_decoy",
        cwd=r"D:\demo-projects\orbit-web",
        created_at="2026-12-19T11:30:00+08:00",
        tokens_in=19800, tokens_out=2100,
        conversation=[
            {"type": "text", "role": "user", "content": "orbit-web 本地预览 SQLite 并发写入锁冲突 notes：前端只读 mock 不涉及数据库事务。"},
            {"type": "text", "role": "assistant", "content": "这是另一个无关项目 orbit-web 的讨论记录。按项目过滤为 phoenix-api 后，这条无关记录不会干扰你的检索结果。"},
        ],
    )

    _add_snapshot(
        vault, conn,
        agent="antigravity",
        session_ref="demo_atlas_utf8_cli",
        cwd=r"D:\demo-projects\atlas-cli",
        created_at="2026-12-14T16:10:00+08:00",
        tokens_in=22600, tokens_out=3100,
        conversation=[
            {"type": "text", "role": "user", "content": "Windows CI 上 CLI 打印中文出现 UnicodeEncodeError: cp1252 怎么修？"},
            {"type": "text", "role": "assistant", "content": "根因：Windows 默认控制台代码页非 UTF-8。\n修复：入口处调用 sys.stdout.reconfigure(encoding='utf-8', errors='replace') 并在测试子进程设置 PYTHONIOENCODING=utf-8。"},
        ],
    )

    _add_snapshot(
        vault, conn,
        agent="codex",
        session_ref="demo_atlas_backup_crc",
        cwd=r"D:\demo-projects\atlas-cli",
        created_at="2026-12-16T20:45:00+08:00",
        tokens_in=17300, tokens_out=2200,
        conversation=[
            {"type": "text", "role": "user", "content": "如何验证备份 zip 包没有损坏，且内嵌 SQLite 可读取？"},
            {"type": "text", "role": "assistant", "content": "使用 zipfile.testzip() 校验 CRC-32，再将 vault.db 解压至临时目录执行 PRAGMA quick_check(1)，确认返回 ok 后清理临时文件。"},
        ],
    )

    # Seed synthetic usage events so Overview quota summary is realistic.
    now_ts = time.time()
    usage_rows = [
        ("ev_d1", "claude", "claude-code", "demo", "claude-sonnet-4-5", "phoenix-api", "demo_phoenix_sqlite_lock", now_ts - 3600 * 1.2, 48200, 6400, 34000, 3800, 0.42),
        ("ev_d2", "codex", "codex", "demo", "gpt-5-codex", "phoenix-api", "demo_phoenix_winerror32", now_ts - 3600 * 2.4, 26800, 3200, 18900, 2000, 0.28),
        ("ev_d3", "dsh", "dsh", "demo", "deepseek-v4", "phoenix-api", "demo_phoenix_webhook_idem", now_ts - 3600 * 3.1, 34100, 4800, 25100, 2600, 0.09),
        ("ev_d4", "zcode", "zcode", "demo", "glm-5", "orbit-web", "demo_orbit_sqlite_decoy", now_ts - 3600 * 20, 19800, 2100, 12000, 1400, 0.06),
        ("ev_d5", "antigravity", "antigravity", "demo", "gemini-2.5-pro", "atlas-cli", "demo_atlas_utf8_cli", now_ts - 3600 * 44, 22600, 3100, 15200, 1900, 0.18),
    ]
    for r in usage_rows:
        conn.execute(
            "INSERT OR IGNORE INTO usage_events("
            "event_key,source,client,account,model,project,session_ref,occurred_at,"
            "tokens_in,tokens_out,cache_read,cache_write,cost_est_usd,is_estimated,price_known,raw"
            ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,1,'{}')",
            r,
        )
    conn.commit()
    conn.close()

    # Seed 2 explicit project memories using official helper.
    cv_memory.memory_add_manual(
        vault,
        "架构红线：HTTP 只读路由不得无条件执行 CREATE TABLE DDL，所有 SQLite 写入须经 ctx._write_lock 串行化。",
        kind="constraint",
        project="phoenix-api",
        pinned=True,
    )
    cv_memory.memory_add_manual(
        vault,
        "设计决策：Webhook 回调幂等性统一基于 (tenant_id, event_id) 唯一约束，载荷冲突返回 409 Conflict。",
        kind="decision",
        project="phoenix-api",
        pinned=False,
    )
    return vault


def capture_real_cli_mcp_outputs(vault: Path) -> dict[str, str]:
    """Run real CLI/service/MCP calls against the isolated synthetic vault."""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("CV_VAULT_SVC", None)

    ev_cmd = [
        sys.executable, str(TOOLS / "cv.py"),
        "--vault", str(vault),
        "evidence", "SQLite 并发写入锁冲突",
        "--project", "phoenix-api",
        "--budget-tokens", "2048",
    ]
    ev_out = subprocess.check_output(ev_cmd, text=True, encoding="utf-8", errors="replace", env=env)

    ho_cmd = [
        sys.executable, str(TOOLS / "cv.py"),
        "--vault", str(vault),
        "handoff", "--query", "继续处理 SQLite 并发写入锁冲突",
        "--project", "phoenix-api",
        "--budget-tokens", "2048",
        "--redact",
    ]
    ho_out = subprocess.check_output(ho_cmd, text=True, encoding="utf-8", errors="replace", env=env)

    tool_names = [t["name"] for t in mcp_server.TOOLS]
    mcp_res = mcp_server.dispatch(
        "vault_evidence",
        {"query": "SQLite 并发写入锁冲突", "project": "phoenix-api", "budget_tokens": 1024},
        vault,
    )
    transcript = (
        "=== CLI: cv evidence ===\n" + ev_out.strip()
        + "\n\n=== CLI: cv handoff --query --redact ===\n" + ho_out.strip()
        + f"\n\n=== MCP: vault_evidence ({len(tool_names)} tools) ===\n"
        + f"Tools ({len(tool_names)}): {tool_names}\n\n" + str(mcp_res).strip() + "\n"
    )
    (DIST_ROOT / "terminal_transcript.txt").write_text(transcript, encoding="utf-8")
    return {
        "ev_out": ev_out.strip(),
        "ho_out": ho_out.strip(),
        "mcp_out": str(mcp_res).strip(),
        "tool_names": ", ".join(tool_names),
        "tool_count": str(len(tool_names)),
    }


OVERLAY_INIT_JS = r"""
(() => {
  if (window.__cvDemoReady) return;
  window.__cvDemoReady = true;

  function ensureOverlay() {
    if (document.getElementById('cv-demo-root')) return;
    const style = document.createElement('style');
    style.id = 'cv-demo-style';
    style.textContent = `
      #cv-demo-root { position: fixed; inset: 0; width: 100vw; height: 100vh; margin: 0; padding: 0;
        border: 0; background: transparent; overflow: visible; pointer-events: none; z-index: 2147483600;
        font-family: "Microsoft YaHei UI", "Segoe UI", "Helvetica Neue", system-ui, sans-serif; }
      #cv-demo-root::backdrop { background: transparent; pointer-events: none; }
      #cv-demo-badge { position: fixed; top: 14px; right: 20px; display: inline-flex; align-items: center; gap: 7px;
        padding: 4px 11px; border-radius: 999px; background: rgba(18,20,24,.84); color: #f3f4f6;
        border: 1px solid rgba(255,255,255,.16); font-size: 12.5px; font-weight: 600; letter-spacing: .01em;
        backdrop-filter: blur(8px); z-index: 2147483645; }
      #cv-demo-badge i { width: 7px; height: 7px; border-radius: 50%; background: #e1251b; display: inline-block; }
      #cv-demo-step { position: fixed; top: 14px; left: 50%; transform: translateX(-50%); display: none; align-items: center; gap: 8px;
        padding: 5px 14px; border-radius: 4px; background: rgba(18,20,24,.90); color: #fff;
        border-left: 3px solid #e1251b; border-right: 1px solid rgba(255,255,255,.14);
        font-size: 14px; font-weight: 650; backdrop-filter: blur(8px); box-shadow: 0 6px 18px rgba(0,0,0,.28);
        z-index: 2147483645; }
      #cv-demo-spot { position: fixed; display: none; border: 3px solid #e1251b; border-radius: 6px;
        box-shadow: 0 0 0 4px rgba(225,37,27,.18), 0 0 26px rgba(225,37,27,.22);
        transition: opacity .15s ease; z-index: 2147483642; }
      #cv-demo-cursor { position: fixed; width: 22px; height: 22px; left: -40px; top: -40px;
        transform: translate(-3px, -2px); z-index: 2147483646; transition: left .42s cubic-bezier(.22,.8,.26,1), top .42s cubic-bezier(.22,.8,.26,1); }
      .cv-demo-ripple { position: fixed; width: 12px; height: 12px; border-radius: 50%;
        border: 3px solid #e1251b; background: rgba(225,37,27,.22); transform: translate(-50%,-50%) scale(1);
        animation: cvDemoRipple .55s ease-out forwards; z-index: 2147483644; }
      @keyframes cvDemoRipple { to { transform: translate(-50%,-50%) scale(4.8); opacity: 0; } }
      #cv-demo-cap-wrap { position: fixed; left: 50%; bottom: 26px; transform: translateX(-50%);
        width: min(1240px, calc(100vw - 64px)); display: none; flex-direction: column; align-items: center;
        z-index: 2147483645; }
      #cv-demo-cap { width: 100%; background: rgba(14,16,20,.90); color: #ffffff;
        border: 1px solid rgba(255,255,255,.16); border-radius: 6px; padding: 14px 24px 16px;
        text-align: center; box-shadow: 0 12px 32px rgba(0,0,0,.38); backdrop-filter: blur(10px);
        position: relative; overflow: hidden; }
      #cv-demo-cap-main { font-size: 27px; font-weight: 700; line-height: 1.38; letter-spacing: .01em; }
      #cv-demo-cap-sub { font-size: 17px; color: #c7cdd6; margin-top: 4px; line-height: 1.35; }
      #cv-demo-prog { position: absolute; left: 0; bottom: 0; height: 4px; background: #e1251b;
        width: 0%; transition: width .25s linear; }
      #cv-demo-stage { position: fixed; inset: 0; display: none; align-items: center; justify-content: center;
        background: #111317; color: #f4f4f2; z-index: 2147483640; padding: 64px 96px; }
      #cv-demo-stage::before { content: ""; position: absolute; inset: 0; pointer-events: none;
        background: radial-gradient(760px 360px at 50% 0%, rgba(225,37,27,.18), transparent 72%),
                    radial-gradient(rgba(255,255,255,.06) 1px, transparent 1px);
        background-size: auto, 28px 28px; opacity: .85; }
      .cv-st-in { position: relative; max-width: 1360px; width: 100%; }
      .cv-st-kicker { display: inline-flex; align-items: center; gap: 10px; font-family: "Cascadia Code", Consolas, monospace;
        font-size: 18px; font-weight: 700; color: #ff786e; letter-spacing: .08em; text-transform: uppercase; margin-bottom: 18px; }
      .cv-st-h1 { font-size: 62px; font-weight: 800; line-height: 1.22; letter-spacing: -.025em; margin: 0 0 20px; }
      .cv-st-h1 em { font-style: normal; color: #ff786e; }
      .cv-st-p { font-size: 26px; color: #c4cad3; line-height: 1.55; margin: 0; max-width: 1120px; }
      .cv-st-pills { display: flex; flex-wrap: wrap; gap: 14px; margin-top: 34px; }
      .cv-st-pill { padding: 10px 20px; border: 1px solid rgba(255,255,255,.18); border-radius: 4px;
        background: rgba(255,255,255,.06); font-size: 20px; color: #ededeb; font-weight: 600; }
      .cv-st-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 20px; margin-top: 32px; }
      .cv-st-card { border: 1px solid rgba(255,255,255,.16); border-radius: 6px; padding: 22px 26px;
        background: rgba(255,255,255,.04); }
      .cv-st-card b { display: block; font-size: 24px; color: #fff; margin-bottom: 8px; }
      .cv-st-card code { font-family: "Cascadia Code", Consolas, monospace; font-size: 18px; color: #7ee787; }
      .cv-st-card p { font-size: 19px; color: #bcc3cd; margin: 6px 0 0; line-height: 1.5; }
      .cv-st-term { margin-top: 24px; background: #0b0d11; border: 1px solid #2b323d; border-radius: 8px; overflow: hidden;
        box-shadow: 0 22px 48px rgba(0,0,0,.48); }
      .cv-st-term-hd { display: flex; align-items: center; justify-content: space-between; padding: 12px 20px;
        background: #161b22; border-bottom: 1px solid #2b323d; font-family: "Cascadia Code", Consolas, monospace;
        font-size: 16px; color: #9aa4b2; }
      .cv-st-term pre { margin: 0; padding: 20px 26px; font-family: "Cascadia Code", Consolas, monospace;
        font-size: 19px; line-height: 1.52; color: #e6edf3; white-space: pre-wrap; word-break: break-word; max-height: 600px; overflow: hidden; }
      .cv-st-brand { display: flex; align-items: center; gap: 18px; margin-bottom: 26px; }
      .cv-st-brand-name { font-size: 30px; font-weight: 750; letter-spacing: .01em; color: #fff; }
      .cv-st-errbox { margin-top: 28px; background: #191315; border: 1px solid rgba(255,100,90,.42);
        border-left: 5px solid #e1251b; border-radius: 6px; padding: 22px 28px;
        font-family: "Cascadia Code", Consolas, monospace; font-size: 24px; color: #ff9c95; line-height: 1.5; }
    `;
    document.head.appendChild(style);

    const root = document.createElement('div');
    root.id = 'cv-demo-root';
    root.setAttribute('popover', 'manual');
    root.innerHTML = `
      <div id="cv-demo-stage"></div>
      <div id="cv-demo-spot"></div>
      <div id="cv-demo-step"></div>
      <div id="cv-demo-badge"><i></i><span>合成演示数据 · Synthetic Demo</span></div>
      <div id="cv-demo-cap-wrap">
        <div id="cv-demo-cap">
          <div id="cv-demo-cap-main"></div>
          <div id="cv-demo-cap-sub"></div>
          <div id="cv-demo-prog"></div>
        </div>
      </div>
      <svg id="cv-demo-cursor" viewBox="0 0 24 24" fill="none">
        <path d="M4 3l15 9.2-6.7 1.4L9.2 20 4 3Z" fill="#ffffff" stroke="#111111" stroke-width="1.8" stroke-linejoin="round"/>
      </svg>
    `;
    document.body.appendChild(root);
    try { if (root.showPopover) root.showPopover(); } catch (e) {}

    // Keep overlay above native <dialog>.showModal() top layer at all times.
    function raiseTopLayer() {
      try {
        if (root.matches(':popover-open') && root.hidePopover) root.hidePopover();
        if (root.showPopover) root.showPopover();
      } catch (e) {}
    }
    const mo = new MutationObserver(() => {
      if (document.querySelector('dialog[open]')) raiseTopLayer();
    });
    mo.observe(document.body, { attributes: true, subtree: true, attributeFilter: ['open'] });
    window.__cvRaiseDemo = raiseTopLayer;
  }

  window.__cvDemo = {
    init: ensureOverlay,
    raise() { ensureOverlay(); if (window.__cvRaiseDemo) window.__cvRaiseDemo(); },
    stage(htmlStr) {
      ensureOverlay();
      const s = document.getElementById('cv-demo-stage');
      s.innerHTML = htmlStr;
      s.style.display = 'flex';
      document.getElementById('cv-demo-spot').style.display = 'none';
      if (window.__cvRaiseDemo) window.__cvRaiseDemo();
    },
    hideStage() {
      ensureOverlay();
      document.getElementById('cv-demo-stage').style.display = 'none';
    },
    caption(main, sub = '', prog = 0) {
      ensureOverlay();
      const w = document.getElementById('cv-demo-cap-wrap');
      if (!main) { w.style.display = 'none'; return; }
      w.style.display = 'flex';
      document.getElementById('cv-demo-cap-main').textContent = main;
      const sEl = document.getElementById('cv-demo-cap-sub');
      sEl.textContent = sub || '';
      sEl.style.display = sub ? 'block' : 'none';
      document.getElementById('cv-demo-prog').style.width = Math.max(0, Math.min(100, prog)) + '%';
      if (window.__cvRaiseDemo) window.__cvRaiseDemo();
    },
    step(label) {
      ensureOverlay();
      const el = document.getElementById('cv-demo-step');
      if (!label) { el.style.display = 'none'; return; }
      el.textContent = label;
      el.style.display = 'inline-flex';
    },
    badge(show) {
      ensureOverlay();
      document.getElementById('cv-demo-badge').style.display = show ? 'inline-flex' : 'none';
    },
    cursor(x, y) {
      ensureOverlay();
      const c = document.getElementById('cv-demo-cursor');
      c.style.left = x + 'px';
      c.style.top = y + 'px';
    },
    ripple(x, y) {
      ensureOverlay();
      const r = document.createElement('div');
      r.className = 'cv-demo-ripple';
      r.style.left = x + 'px';
      r.style.top = y + 'px';
      document.getElementById('cv-demo-root').appendChild(r);
      setTimeout(() => r.remove(), 620);
    },
    spotRect(r) {
      ensureOverlay();
      const sp = document.getElementById('cv-demo-spot');
      if (!r || r.width <= 0 || r.height <= 0) { sp.style.display = 'none'; return; }
      sp.style.display = 'block';
      sp.style.left = Math.max(2, r.x - 5) + 'px';
      sp.style.top = Math.max(2, r.y - 5) + 'px';
      sp.style.width = Math.min(window.innerWidth - 4, r.width + 10) + 'px';
      sp.style.height = Math.min(window.innerHeight - 4, r.height + 10) + 'px';
    },
    spot(selector) {
      ensureOverlay();
      const sp = document.getElementById('cv-demo-spot');
      if (!selector) { sp.style.display = 'none'; return; }
      let el = null;
      try { el = document.querySelector(selector); } catch (e) { el = null; }
      if (!el) { sp.style.display = 'none'; return; }
      const r = el.getBoundingClientRect();
      this.spotRect({ x: r.left, y: r.top, width: r.width, height: r.height });
    },
  };
})();
"""

LOGO_SVG = (
    '<svg width="56" height="56" viewBox="0 0 24 24" fill="none">'
    '<rect x="1.5" y="1.5" width="21" height="21" rx="3" fill="#16181c" stroke="#424852" stroke-width="0.8"/>'
    '<path d="M7 4.8H18a1 1 0 0 1 1 1V7.9H9.3a.8.8 0 0 0-.8.8v6.6a.8.8 0 0 0 .8.8H19v2.1a1 1 0 0 1-1 1H7a2 2 0 0 1-2-2V6.8a2 2 0 0 1 2-2Z" fill="#ffffff"/>'
    '<rect x="10.8" y="10.2" width="8.2" height="3.6" rx="0.7" fill="#e1251b"/></svg>'
)


class RecorderTimeline:
    def __init__(self, page: Page, total_est_sec: float):
        self.page = page
        self.t_start = time.monotonic()
        self.total_est = max(1.0, total_est_sec)
        self.cues: list[tuple[float, float, str]] = []
        self._open_cue: tuple[float, str] | None = None

    def elapsed(self) -> float:
        return time.monotonic() - self.t_start

    def _close_open(self, end_t: float) -> None:
        if self._open_cue is not None:
            st, txt = self._open_cue
            if end_t > st + 0.25 and txt.strip():
                self.cues.append((st, end_t, txt))
            self._open_cue = None

    def say(self, main: str, sub: str = "", hold: float = 0.0) -> None:
        now = self.elapsed()
        self._close_open(now)
        prog = min(99.0, now / self.total_est * 100.0)
        self.page.evaluate(
            "([m,s,p]) => window.__cvDemo.caption(m,s,p)",
            [main, sub, prog],
        )
        full_txt = f"{main}\n{sub}" if sub else main
        self._open_cue = (now, full_txt)
        if hold > 0:
            self.page.wait_for_timeout(int(hold * 1000))

    def hide_cap(self) -> None:
        now = self.elapsed()
        self._close_open(now)
        self.page.evaluate("() => window.__cvDemo.caption('')")

    def finish(self, srt_path: Path) -> float:
        end_t = self.elapsed()
        self._close_open(end_t)
        write_srt(self.cues, srt_path)
        return end_t


def _fmt_srt_time(sec: float) -> str:
    ms = int(round(max(0.0, sec) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(cues: list[tuple[float, float, str]], out_path: Path) -> None:
    lines = []
    for i, (st, et, txt) in enumerate(cues, 1):
        lines.append(f"{i}\n{_fmt_srt_time(st)} --> {_fmt_srt_time(et)}\n{txt}\n")
    srt_text = "\n".join(lines)
    out_path.write_text(srt_text, encoding="utf-8")
    write_vtt_from_srt(srt_text, out_path.with_suffix(".vtt"))


def write_vtt_from_srt(srt_text: str, out_path: Path) -> None:
    vtt_lines = ["WEBVTT", ""]
    for block in srt_text.strip().replace("\r\n", "\n").split("\n\n"):
        parts = [ln for ln in block.splitlines() if ln.strip()]
        if len(parts) < 2:
            continue
        if "-->" in parts[0]:
            ts_line, text_lines = parts[0], parts[1:]
        elif len(parts) >= 3 and "-->" in parts[1]:
            ts_line, text_lines = parts[1], parts[2:]
        else:
            continue
        vtt_lines.append(ts_line.replace(",", "."))
        vtt_lines.extend(text_lines)
        vtt_lines.append("")
    out_path.write_text("\n".join(vtt_lines).rstrip() + "\n", encoding="utf-8")


def spot_selector(page: Page, selector: str, wait_ms: int = 120) -> None:
    loc = page.locator(selector).first
    if loc.count() == 0:
        page.evaluate("() => window.__cvDemo.spot('')")
        return
    try:
        loc.scroll_into_view_if_needed()
    except Exception:
        pass
    page.wait_for_timeout(wait_ms)
    box = loc.bounding_box()
    if box:
        page.evaluate("(r) => window.__cvDemo.spotRect(r)", box)
    else:
        page.evaluate("(s) => window.__cvDemo.spot(s)", selector)
    page.evaluate("() => window.__cvDemo.raise()")


def move_and_click(page: Page, selector: str, wait_ms: int = 450, spot: bool = True, keep_spot: bool = False) -> None:
    loc = page.locator(selector).first
    loc.scroll_into_view_if_needed()
    page.wait_for_timeout(120)
    box = loc.bounding_box()
    if box:
        cx = box["x"] + box["width"] / 2
        cy = box["y"] + box["height"] / 2
        if spot:
            page.evaluate("(r) => window.__cvDemo.spotRect(r)", box)
        page.evaluate("([x,y]) => window.__cvDemo.cursor(x,y)", [cx, cy])
        page.wait_for_timeout(wait_ms)
        page.evaluate("([x,y]) => window.__cvDemo.ripple(x,y)", [cx, cy])
        page.wait_for_timeout(160)
    loc.click()
    if not keep_spot:
        page.evaluate("() => window.__cvDemo.spot('')")
    page.evaluate("() => window.__cvDemo.raise()")


def install_privacy_mocks(ctx) -> None:
    """Mask host usernames, local paths, and temp vault paths in Ops/MCP views during demo recording."""
    fake_mcp = {
        "server_cmd": "ContextVault.exe --mcp --vault C:\\Users\\demo\\.context-vault\\vault",
        "installed_count": 2,
        "detected_count": 4,
        "app_detected_count": 4,
        "clients": [
            {"id": "claude", "name": "Claude Code", "detected": True, "app_detected": True, "residual": False, "installed": True, "config": "~/.claude.json"},
            {"id": "codex", "name": "Codex", "detected": True, "app_detected": True, "residual": False, "installed": True, "config": "~/.codex/config.toml"},
            {"id": "antigravity", "name": "Antigravity", "detected": True, "app_detected": True, "residual": False, "installed": False, "config": "~/.gemini/config/mcp.json"},
            {"id": "dsh", "name": "DeepSeek Harness", "detected": True, "app_detected": True, "residual": False, "installed": False, "config": "~/.dsh/cordis.patch.yml"},
        ],
    }
    fake_status = {
        "version": "0.18.0",
        "vault": "C:\\Users\\demo\\.context-vault\\vault",
        "frozen": False,
        "snapshots": 7,
        "terms": 1420,
        "db_mb": 0.8,
        "index_mb": 0.4,
        "backups_count": 2,
        "latest_backup": {"name": "cv-backup-20261218.zip", "size_mb": 0.6},
        "plan_token_set": False,
        "plan_token_hint": "",
        "accounts_configured": False,
        "semantic": {"embeddings": {"configured": False}, "llm": {"configured": False}},
    }
    def _strip_host_zcode(route):
        resp = route.fetch()
        try:
            data = resp.json()
            if isinstance(data, dict):
                data["zcode_usage"] = {}
                data["zcode_snapshots"] = 0
                route.fulfill(response=resp, body=json.dumps(data, ensure_ascii=False))
                return
        except Exception:
            pass
        route.fulfill(response=resp)

    ctx.route("**/ledger", _strip_host_zcode)
    ctx.route("**/ops/mcp", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(fake_mcp, ensure_ascii=False)))
    ctx.route("**/ops/status", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(fake_status, ensure_ascii=False)))
    ctx.route("**/ops/backups", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({
        "backup_dir": "C:\\Users\\demo\\.context-vault\\vault\\backups",
        "count": 2,
        "backups": [
            {"name": "cv-backup-20261218.zip", "size_mb": 0.6, "snapshots_count": 7, "has_db": True, "valid_zip": True, "mtime": "2026-12-18T20:00:00+08:00"},
            {"name": "cv-backup-20261215.zip", "size_mb": 0.5, "snapshots_count": 5, "has_db": True, "valid_zip": True, "mtime": "2026-12-15T20:00:00+08:00"},
        ],
    }, ensure_ascii=False)))


def type_slow(page: Page, selector: str, text: str, delay_ms: int = 65) -> None:
    move_and_click(page, selector, wait_ms=300, spot=True)
    page.fill(selector, "")
    page.type(selector, text, delay=delay_ms)


def transcode_to_mp4(webm_path: Path, mp4_path: Path) -> dict[str, Any]:
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(webm_path),
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-profile:v", "high", "-level", "4.1",
        "-crf", "22", "-preset", "medium",
        "-r", "25", "-movflags", "+faststart", "-an",
        str(mp4_path),
    ]
    subprocess.run(cmd, check=True)
    probe_cmd = [
        "ffprobe", "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,width,height,r_frame_rate,pix_fmt,duration",
        "-show_entries", "format=duration,size",
        "-of", "json",
        str(mp4_path),
    ]
    info = json.loads(subprocess.check_output(probe_cmd, text=True, encoding="utf-8"))
    stream = info["streams"][0]
    fmt = info["format"]
    return {
        "file": str(mp4_path),
        "bytes": int(fmt["size"]),
        "size_mb": round(int(fmt["size"]) / 1_000_000, 2),
        "duration_s": round(float(fmt.get("duration") or stream.get("duration") or 0), 2),
        "width": int(stream["width"]),
        "height": int(stream["height"]),
        "codec": stream["codec_name"],
        "pix_fmt": stream["pix_fmt"],
        "fps": stream["r_frame_rate"],
    }


def save_webp(png_path: Path, webp_path: Path, quality: int = 84) -> int:
    with Image.open(png_path) as im:
        im.save(webp_path, "WEBP", quality=quality, method=6)
    return webp_path.stat().st_size


def stage_intro_html(kicker: str, title_html: str, sub: str, pills: list[str], err_box: str = "") -> str:
    pill_html = "".join(f'<span class="cv-st-pill">{html_mod.escape(p)}</span>' for p in pills)
    err_html = f'<div class="cv-st-errbox">{html_mod.escape(err_box)}</div>' if err_box else ""
    return (
        f'<div class="cv-st-in">'
        f'<div class="cv-st-brand">{LOGO_SVG}<span class="cv-st-brand-name">Context Vault</span>'
        f'<span style="font-family:Cascadia Code,Consolas,monospace;font-size:15px;color:#ff786e;border:1px solid rgba(255,120,110,.4);padding:3px 10px;border-radius:4px;">v0.18.0</span></div>'
        f'<div class="cv-st-kicker">{html_mod.escape(kicker)}</div>'
        f'<h1 class="cv-st-h1">{title_html}</h1>'
        f'<p class="cv-st-p">{html_mod.escape(sub)}</p>'
        f'{err_html}'
        f'<div class="cv-st-pills">{pill_html}</div>'
        f'</div>'
    )


def stage_outro_html(title: str, sub: str) -> str:
    return (
        f'<div class="cv-st-in" style="text-align:center;display:flex;flex-direction:column;align-items:center;">'
        f'<div class="cv-st-brand">{LOGO_SVG}<span class="cv-st-brand-name" style="font-size:40px;">Context Vault</span></div>'
        f'<h1 class="cv-st-h1" style="font-size:58px;">{html_mod.escape(title)}</h1>'
        f'<p class="cv-st-p" style="font-size:26px;text-align:center;">{html_mod.escape(sub)}</p>'
        f'<div class="cv-st-pills" style="justify-content:center;">'
        f'<span class="cv-st-pill">Windows EXE · 17.68 MiB 免装 Python</span>'
        f'<span class="cv-st-pill">Python 3.9+ 零第三方依赖</span>'
        f'<span class="cv-st-pill">9 工具原生 MCP</span>'
        f'<span class="cv-st-pill">MIT 开源免费</span></div>'
        f'<p style="margin-top:30px;font-family:Cascadia Code,Consolas,monospace;font-size:22px;color:#6ea8fe;">vault.nghqqa.cn  ·  github.com/nghqqa/context-vault</p>'
        f'</div>'
    )


def stage_terminal_html(title: str, body: str, badge: str = "REAL OUTPUT · SYNTHETIC VAULT") -> str:
    return (
        f'<div class="cv-st-in">'
        f'<div class="cv-st-kicker">{html_mod.escape(badge)}</div>'
        f'<div class="cv-st-term">'
        f'<div class="cv-st-term-hd"><span>{html_mod.escape(title)}</span><span>127.0.0.1 · Local Only</span></div>'
        f'<pre>{html_mod.escape(body)}</pre>'
        f'</div></div>'
    )


def stage_download_html() -> str:
    return (
        f'<div class="cv-st-in">'
        f'<div class="cv-st-kicker">STEP 1 · GET CONTEXT VAULT v0.18.0</div>'
        f'<h1 class="cv-st-h1" style="font-size:48px;">两种方式开始，无需 API Key 或云账号</h1>'
        f'<div class="cv-st-grid">'
        f'<div class="cv-st-card"><b>方式 A · Windows 绿色托盘版（推荐）</b>'
        f'<code>ContextVault.exe · 17.68 MiB (18.54 MB)</code>'
        f'<p>免安装 Python，双击启动本地控制台与原生 9 工具 MCP 服务。<br>SHA-256: {EXE_SHA256[:24]}…</p></div>'
        f'<div class="cv-st-card"><b>方式 B · Python Wheel / 源码安装</b>'
        f'<code>pip install --no-deps ./context_vault-0.18.0-py3-none-any.whl</code>'
        f'<p>尚未发布到 PyPI，请从 GitHub Release 下载 .whl (554.6 KiB) 本地安装。<br>SHA-256: {WHL_SHA256[:24]}…</p></div>'
        f'</div>'
        f'<div class="cv-st-term" style="margin-top:24px;"><div class="cv-st-term-hd"><span>PowerShell · 校验 SHA-256</span><span>SHA256SUMS.txt</span></div>'
        f'<pre>PS&gt; Get-FileHash .\\ContextVault.exe -Algorithm SHA256\n'
        f'Algorithm  Hash\n'
        f'SHA256     {EXE_SHA256.upper()}\n\n'
        f'PS&gt; .\\ContextVault.exe   # 默认监听 http://127.0.0.1:8791/</pre></div>'
        f'</div>'
    )


def stage_empty_onboard_html() -> str:
    return (
        f'<div class="cv-st-in">'
        f'<div class="cv-st-kicker">STEP 2 · FIRST LAUNCH & LOCAL STORAGE</div>'
        f'<h1 class="cv-st-h1" style="font-size:46px;">首次启动：数据始终留在你自己的硬盘</h1>'
        f'<div class="cv-st-grid">'
        f'<div class="cv-st-card"><b>1. 默认数据目录</b><code>~/.context-vault/vault/</code>'
        f'<p>移动 ContextVault.exe 位置也不丢数据；snapshots/ 不可变，源会话文件严格只读。</p></div>'
        f'<div class="cv-st-card"><b>2. 零外发回环服务</b><code>http://127.0.0.1:8791/</code>'
        f'<p>仅绑定本机回环地址，无账号、无遥测、核心功能无需任何 API Key。</p></div>'
        f'<div class="cv-st-card"><b>3. 3 步新手向导</b><code>同步会话 → 深度检索 → 接入 MCP</code>'
        f'<p>空 Vault 打开控制台自动引导，无需先背任何命令行参数。</p></div>'
        f'<div class="cv-st-card"><b>4. 备份与卸载</b><code>vault/backups/ · CRC + quick_check</code>'
        f'<p>支持一致性 ZIP 备份校验。卸载只需退出托盘并删除 exe 与 ~/.context-vault/。</p></div>'
        f'</div></div>'
    )


def capture_screenshots(browser, base_url: str, empty_url: str) -> list[str]:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    POSTER_DIR.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    def snap(page: Page, name: str, w: int = 1440, h: int = 900) -> Path:
        p_png = SHOT_DIR / f"{name}.png"
        p_webp = SHOT_DIR / f"{name}.webp"
        page.set_viewport_size({"width": w, "height": h})
        page.wait_for_timeout(250)
        page.screenshot(path=str(p_png))
        save_webp(p_png, p_webp)
        saved.append(str(p_png))
        return p_png

    # Empty Vault onboarding shot (light)
    p_empty = browser.new_page(viewport={"width": 1440, "height": 900})
    p_empty.goto(empty_url, wait_until="networkidle")
    p_empty.evaluate("() => setTheme('light')")
    p_empty.wait_for_timeout(550)
    snap(p_empty, "08_empty_onboard_light_1440")
    p_empty.close()

    # Main synthetic Vault shots
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(base_url, wait_until="networkidle")
    page.evaluate("() => setTheme('light')")
    page.wait_for_timeout(500)
    snap(page, "01_overview_light_1440")

    # Deep Search light
    page.click('button[data-t="snap"]')
    page.wait_for_timeout(250)
    page.click("#snap-mode-deep")
    page.wait_for_timeout(250)
    snap(page, "02_deep_search_idle_light_1440")

    page.fill("#snap-q", "SQLite 并发写入锁冲突")
    page.fill("#ev-project", "phoenix-api")
    page.click("#snap-go-btn")
    page.wait_for_timeout(550)
    snap(page, "03_multi_evidence_scoped_1440")

    # Expand long tool output
    first_fold = page.locator("details.ev-fold").first
    if first_fold.count() > 0:
        first_fold.locator("summary").click()
        page.wait_for_timeout(260)
    snap(page, "04_evidence_expanded_1440")

    # Source jump highlight
    page.locator('button:has-text("查看来源")').first.click()
    page.wait_for_timeout(550)
    snap(page, "05_source_jump_highlight_1440")
    page.click("#dw-close")
    page.wait_for_timeout(250)

    # Select multiple + handoff preview with redaction
    chks = page.locator('#snap-list input[data-ev-chk]')
    for i in range(min(3, chks.count())):
        chks.nth(i).check()
        page.wait_for_timeout(80)
    page.check("#ev-redact")
    page.click("#ev-handoff-btn")
    page.wait_for_timeout(650)
    snap(page, "06_handoff_preview_1440")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)

    # Dark mode deep search
    page.evaluate("() => setTheme('dark')")
    page.wait_for_timeout(300)
    snap(page, "07_deep_search_dark_1440")

    # Mobile 390px
    page.evaluate("() => setTheme('light')")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(350)
    snap(page, "09_mobile_390", 390, 844)
    page.close()

    return saved


def _make_poster(browser, html_body: str, out_stem: str) -> dict[str, str]:
    POSTER_DIR.mkdir(parents=True, exist_ok=True)
    p = browser.new_page(viewport={"width": 1280, "height": 720})
    p.set_content(f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>
      *{{box-sizing:border-box;margin:0;padding:0}}
      body{{width:1280px;height:720px;background:#111317;color:#f4f4f2;overflow:hidden;
        font-family:"Microsoft YaHei UI","Segoe UI",sans-serif;display:flex;align-items:center;
        justify-content:center;padding:56px 76px;position:relative}}
      body::before{{content:"";position:absolute;inset:0;
        background:radial-gradient(640px 300px at 18% 0%,rgba(225,37,27,.22),transparent 72%),
                   radial-gradient(rgba(255,255,255,.06) 1px,transparent 1px);
        background-size:auto,24px 24px}}
      .wrap{{position:relative;width:100%;display:grid;grid-template-columns:1.08fr .92fr;gap:40px;align-items:center}}
      .tag{{display:inline-flex;align-items:center;gap:8px;font-family:"Cascadia Code",Consolas,monospace;
        font-size:13px;font-weight:700;color:#ff786e;border:1px solid rgba(255,120,110,.4);
        background:rgba(225,37,27,.12);border-radius:999px;padding:4px 12px;margin-bottom:18px}}
      h1{{font-size:42px;line-height:1.22;font-weight:800;letter-spacing:-.02em;margin-bottom:14px}}
      h1 em{{font-style:normal;color:#ff786e}}
      p{{font-size:18px;line-height:1.55;color:#c3c9d2}}
      .play{{display:inline-flex;align-items:center;gap:10px;margin-top:24px;padding:11px 22px;
        background:#e1251b;color:#fff;font-size:16px;font-weight:700;border-radius:4px}}
      .shot{{border:1px solid rgba(255,255,255,.18);border-radius:6px;overflow:hidden;
        box-shadow:0 22px 54px rgba(0,0,0,.55);background:#202225}}
      .shot img{{display:block;width:100%;height:auto}}
      .foot{{position:absolute;bottom:20px;left:76px;right:76px;display:flex;justify-content:space-between;
        font-family:"Cascadia Code",Consolas,monospace;font-size:12px;color:#8e97a4}}
    </style></head><body>{html_body}</body></html>""")
    p.wait_for_timeout(150)
    png_p = POSTER_DIR / f"{out_stem}.png"
    webp_p = POSTER_DIR / f"{out_stem}.webp"
    p.screenshot(path=str(png_p))
    save_webp(png_p, webp_p, quality=86)
    p.close()
    return {"png": str(png_p), "webp": str(webp_p)}


def _img_data_uri(path: Path) -> str:
    import base64
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/webp;base64,{b64}"


def record_promo_30s(browser, base_url: str, tmp_rec: Path) -> dict[str, Any]:
    """Video A: 30s product promo."""
    ctx = browser.new_context(
        viewport={"width": 1920, "height": 1080},
        permissions=["clipboard-read", "clipboard-write"],
        record_video_dir=str(tmp_rec / "promo"),
        record_video_size={"width": 1920, "height": 1080},
    )
    install_privacy_mocks(ctx)
    page = ctx.new_page()
    page.add_init_script(OVERLAY_INIT_JS)
    page.goto(base_url, wait_until="networkidle")
    page.evaluate("() => { setTheme('light'); window.__cvDemo.init(); }")
    tl = RecorderTimeline(page, 31.0)

    # 0-5s Pain point intro
    page.evaluate("(h) => window.__cvDemo.stage(h)", stage_intro_html(
        "CONTEXT VAULT · 30s OVERVIEW",
        '换了一个 AI，<br>又要<em>重新解释整个项目</em>？',
        "几周前修好的问题，今天换到另一个工具，又要从头排查。",
        ["Claude Code", "Codex", "DeepSeek Harness", "Antigravity"],
        "sqlite3.OperationalError: database is locked  —  同样的坑，不要再踩第二次。",
    ))
    tl.say("换了一个 AI，又要重新解释整个项目？", "Context Vault · 本地 AI 工程记忆系统", hold=4.8)

    # 5-10s Unified overview
    page.evaluate("() => window.__cvDemo.hideStage()")
    page.evaluate("() => window.__cvDemo.step('多端会话统一管理')")
    tl.say("多个 AI 编程助手的历史会话，统一沉淀在本地 Vault", "只读源会话 · 内容寻址快照 · 零 API Key", hold=3.6)
    move_and_click(page, 'button[data-t="snap"]', wait_ms=420)
    page.wait_for_timeout(600)

    # 10-18s Deep search
    page.evaluate("() => window.__cvDemo.step('深度检索 · 找解决方案')")
    tl.say("输入曾经遇到的工程问题，切换到「深度检索」", "普通搜索找对话，深度检索直接找回报错、根因与修复", hold=1.4)
    move_and_click(page, "#snap-mode-deep", wait_ms=420)
    type_slow(page, "#snap-q", "SQLite 并发写入锁冲突", delay_ms=65)
    move_and_click(page, "#snap-go-btn", wait_ms=350)
    page.wait_for_timeout(1800)

    # 18-24s Evidence details & source jump
    page.evaluate("() => window.__cvDemo.step('展开工程证据 · 溯源原块')")
    tl.say("报错日志、根因分析、修复步骤与测试验证，每条都可溯源", "长工具输出默认折叠，点击即可展开完整堆栈", hold=1.5)
    first_fold = page.locator("details.ev-fold summary").first
    if first_fold.count() > 0:
        move_and_click(page, "details.ev-fold summary", wait_ms=450)
    page.wait_for_timeout(2000)
    spot_selector(page, ".ev-card")
    page.wait_for_timeout(1200)

    # 24-30s Handoff & outro
    page.evaluate("() => window.__cvDemo.step('生成任务交接包')")
    tl.say("一键勾选生成任务交接包，直接粘贴给下一个 AI 继续工作", "支持可选正则脱敏与 Markdown 导出", hold=0.8)
    page.locator('#snap-list input[data-ev-chk]').first.check()
    move_and_click(page, "#ev-handoff-btn", wait_ms=400)
    page.wait_for_timeout(1800)
    move_and_click(page, "#ev-ho-copy-btn", wait_ms=300)
    page.wait_for_timeout(600)
    page.keyboard.press("Escape")
    page.evaluate("() => { const t=document.getElementById('toast'); if(t&&t.hidePopover) t.hidePopover(); }")

    page.evaluate("() => window.__cvDemo.step('')")
    page.evaluate("(h) => window.__cvDemo.stage(h)", stage_outro_html(
        "让 AI 记住你解决过的问题",
        "本地优先 · 数据不出机器 · 免费开源",
    ))
    tl.say("Context Vault — 让 AI 记住你解决过的问题", "Windows 17.68 MiB 免装 Python · MIT 开源", hold=3.6)

    srt_path = VIDEO_DIR / "context-vault-promo-30s.srt"
    dur = tl.finish(srt_path)
    video = page.video
    ctx.close()
    webm = Path(video.path())
    mp4 = VIDEO_DIR / "context-vault-promo-30s.mp4"
    meta = transcode_to_mp4(webm, mp4)
    meta["srt"] = str(srt_path)
    meta["recorded_sec"] = round(dur, 2)
    return meta


def record_demo_80s(browser, base_url: str, term_data: dict[str, str], tmp_rec: Path) -> dict[str, Any]:
    """Video B (highest priority): 60-90s full website demo."""
    ctx = browser.new_context(
        viewport={"width": 1920, "height": 1080},
        permissions=["clipboard-read", "clipboard-write"],
        record_video_dir=str(tmp_rec / "demo80"),
        record_video_size={"width": 1920, "height": 1080},
    )
    install_privacy_mocks(ctx)
    page = ctx.new_page()
    page.add_init_script(OVERLAY_INIT_JS)
    page.goto(base_url, wait_until="networkidle")
    page.evaluate("() => { setTheme('light'); window.__cvDemo.init(); }")
    tl = RecorderTimeline(page, 82.0)

    # 0-7s Intro
    page.evaluate("(h) => window.__cvDemo.stage(h)", stage_intro_html(
        "CONTEXT VAULT v0.18.0 · PRODUCT DEMO",
        '换一个 AI，<br>之前解决过的问题也不用<em>重新解决</em>',
        "看一次真实端到端操作：从跨助手会话资产，到深度检索、溯源、脱敏交接与 MCP 接入。",
        ["本地优先", "零 API Key", "9 工具 MCP", "Windows 免装 Python"],
    ))
    tl.say("换一个 AI，之前解决过的问题也不用重新解决", "Context Vault v0.18.0 真实操作演示（合成演示数据）", hold=5.5)

    # 7-17s Overview + theme switch
    page.evaluate("() => window.__cvDemo.hideStage()")
    page.evaluate("() => window.__cvDemo.step('1 / 6 · 会话资产总览')")
    tl.say("打开本地控制台，汇总 Claude Code / Codex / DSH / ZCode 等历史会话", "默认监听 127.0.0.1:8791 · 原始会话文件严格只读", hold=4.5)
    page.evaluate("() => window.__cvDemo.spot('#ov-agents')")
    page.wait_for_timeout(2200)
    move_and_click(page, '.theme-sw button[data-theme="dark"]', wait_ms=350)
    tl.say("支持浅色 / 深色 / 跟随系统，瑞士国际主义高对比网格", "", hold=2.4)
    move_and_click(page, '.theme-sw button[data-theme="light"]', wait_ms=300)
    page.wait_for_timeout(600)

    # 17-27s Normal search
    page.evaluate("() => window.__cvDemo.step('2 / 6 · 普通搜索（对比基准）')")
    move_and_click(page, 'button[data-t="snap"]', wait_ms=420)
    tl.say("先看「普通搜索」：快速告诉你是哪段对话提到了关键词", "但跨会话的报错日志、根因与验证分散在多条消息里", hold=1.6)
    type_slow(page, "#snap-q", "SQLite 并发写入锁冲突", delay_ms=55)
    move_and_click(page, "#snap-go-btn", wait_ms=350)
    page.wait_for_timeout(3200)
    page.evaluate("() => window.__cvDemo.spot('#snap-list')")
    page.wait_for_timeout(2000)

    # 27-44s Deep search + project filter + expand logs
    page.evaluate("() => window.__cvDemo.step('3 / 6 · 深度检索与项目过滤')")
    tl.say("切换到「深度检索」：直接召回带角色与出处的消息级工程证据", "可按项目、来源 Agent、时间范围与 Token 预算筛选", hold=1.6)
    move_and_click(page, "#snap-mode-deep", wait_ms=420)
    page.wait_for_timeout(2800)
    tl.say("按项目过滤为 phoenix-api：无关项目 orbit-web 不会挤占结果", "截断前作用域过滤（INDEX_VER = 7）", hold=1.2)
    type_slow(page, "#ev-project", "phoenix-api", delay_ms=65)
    move_and_click(page, "#snap-go-btn", wait_ms=350)
    page.wait_for_timeout(2800)
    page.evaluate("() => window.__cvDemo.spot('details.ev-fold')")
    tl.say("超长报错日志默认折叠保持清爽，点击展开完整堆栈与修复验证", "", hold=1.3)
    first_fold = page.locator("details.ev-fold summary").first
    if first_fold.count() > 0:
        move_and_click(page, "details.ev-fold summary", wait_ms=400)
    page.wait_for_timeout(3500)

    # 44-53s Source jump & return preserving state
    page.evaluate("() => window.__cvDemo.step('4 / 6 · 原始来源定位高亮')")
    tl.say("点击「查看来源」，直接跳回原始快照并高亮命中消息块", "每条经验都能核对原文，不编造历史结论", hold=1.0)
    move_and_click(page, '#snap-list button:has-text("查看来源")', wait_ms=400)
    page.wait_for_timeout(4400)
    tl.say("关闭抽屉后，完整保留刚才的检索结果与筛选状态", "", hold=0.8)
    move_and_click(page, "#dw-close", wait_ms=350)
    page.wait_for_timeout(1200)

    # 53-68s Multi-evidence + redacted handoff + copy/download
    page.evaluate("() => window.__cvDemo.step('5 / 6 · 多条证据与脱敏交接包')")
    tl.say("勾选多条跨会话证据（含带合成示例密钥的调试记录）", "同时开启「脱敏复制/导出」正则遮蔽常见密钥", hold=1.2)
    chks = page.locator('#snap-list input[data-ev-chk]')
    for i in range(min(3, chks.count())):
        chks.nth(i).scroll_into_view_if_needed()
        chks.nth(i).check()
        page.wait_for_timeout(450)
    move_and_click(page, "#ev-redact", wait_ms=350)
    page.wait_for_timeout(700)
    move_and_click(page, "#ev-handoff-btn", wait_ms=420)
    page.wait_for_timeout(1800)
    tl.say("严格区分「基于已选证据」与「按任务重新检索」，脱敏自动生效", "点击复制或导出 .md，直接粘贴到另一个 AI 继续开发", hold=4.0)
    page.evaluate("() => window.__cvDemo.spot('#ev-ho-pre')")
    page.wait_for_timeout(2400)
    move_and_click(page, "#ev-ho-copy-btn", wait_ms=350)
    page.wait_for_timeout(1600)
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)

    # 68-78s Real CLI & 9-tool MCP terminal output
    page.evaluate("() => window.__cvDemo.step('6 / 6 · CLI 与 9 工具 MCP 原生接入')")
    term_body = (
        "$ cv evidence \"SQLite 并发写入锁冲突\" --project phoenix-api --budget-tokens 2048\n"
        + "\n".join(term_data["ev_out"].splitlines()[:15])
        + f"\n\n# MCP Server ({term_data['tool_count']} tools · ContextVault.exe --mcp 免 Python 直出)\n"
        + f"Tools: {term_data['tool_names']}"
    )
    page.evaluate("(h) => window.__cvDemo.stage(h)", stage_terminal_html("shell · cv evidence & MCP vault_evidence", term_body))
    tl.say("同样支持命令行 cv evidence 与第 9 个 MCP 工具 vault_evidence", "Claude Code / Codex / Cursor / Antigravity / DSH 可自动调用", hold=6.8)

    # 78-84s Outro
    page.evaluate("() => window.__cvDemo.step('')")
    page.evaluate("(h) => window.__cvDemo.stage(h)", stage_outro_html(
        "让每一次排障，都成为可复用的资产",
        "Context Vault v0.18.0 · 完全免费 · 本地优先 · MIT 开源",
    ))
    tl.say("立即下载 Context Vault v0.18.0", "vault.nghqqa.cn · github.com/nghqqa/context-vault", hold=4.8)

    srt_path = VIDEO_DIR / "context-vault-demo-80s.srt"
    dur = tl.finish(srt_path)
    video = page.video
    ctx.close()
    webm = Path(video.path())
    mp4 = VIDEO_DIR / "context-vault-demo-80s.mp4"
    meta = transcode_to_mp4(webm, mp4)
    meta["srt"] = str(srt_path)
    meta["recorded_sec"] = round(dur, 2)
    return meta


def record_tutorial_3m(browser, base_url: str, empty_url: str, term_data: dict[str, str], tmp_rec: Path) -> dict[str, Any]:
    """Video C: ~3 minute quickstart tutorial."""
    ctx = browser.new_context(
        viewport={"width": 1920, "height": 1080},
        permissions=["clipboard-read", "clipboard-write"],
        record_video_dir=str(tmp_rec / "tut3m"),
        record_video_size={"width": 1920, "height": 1080},
    )
    install_privacy_mocks(ctx)
    page = ctx.new_page()
    page.add_init_script(OVERLAY_INIT_JS)
    page.goto(empty_url, wait_until="networkidle")
    page.evaluate("() => { setTheme('light'); window.__cvDemo.init(); }")
    tl = RecorderTimeline(page, 175.0)

    # Step 0 Intro (0-10s)
    page.evaluate("(h) => window.__cvDemo.stage(h)", stage_intro_html(
        "QUICKSTART TUTORIAL · 3 MINUTES",
        '3 分钟上手 <em>Context Vault</em>',
        "从下载安装、首次启动、同步历史会话，到深度检索、生成任务交接包与接入 MCP。",
        ["1. 获取软件", "2. 首次启动", "3. 深度检索", "4. 任务交接", "5. MCP 与本地存储"],
    ))
    tl.say("3 分钟快速入门：把你的 AI 编程历史变成可复用资产", "全程使用隔离合成演示数据 · 静音观看也能完全理解", hold=8.5)

    # Step 1 Download & SHA-256 (10-32s)
    page.evaluate("() => window.__cvDemo.step('步骤 1 / 7 · 获取软件与校验')")
    page.evaluate("(h) => window.__cvDemo.stage(h)", stage_download_html())
    tl.say("方式 A：下载 Windows 免装 Python 绿色版 ContextVault.exe（17.68 MiB）", "如遇 SmartScreen 提示，点击「更多信息 → 仍要运行」", hold=10.0)
    tl.say("方式 B：Python 用户从 Release 下载 .whl 本地安装（尚未发布到 PyPI）", "使用 Get-FileHash 对照 SHA256SUMS.txt 核验完整性", hold=10.0)

    # Step 2 First launch empty vault onboard (32-55s)
    page.evaluate("() => window.__cvDemo.hideStage()")
    page.evaluate("() => window.__cvDemo.step('步骤 2 / 7 · 首次启动空库向导')")
    tl.say("首次启动打开 http://127.0.0.1:8791/，看到 3 步新手引导卡", "无需先记命令行，按卡片顺序点击即可完成配置", hold=7.0)
    spot_selector(page, "#ov-onboard")
    page.wait_for_timeout(6.0 * 1000)
    page.evaluate("(h) => window.__cvDemo.stage(h)", stage_empty_onboard_html())
    tl.say("数据存放在 ~/.context-vault/vault/，移动 exe 位置也不丢数据", "默认仅绑定回环地址，不上传任何云端服务器", hold=9.5)

    # Switch to populated synthetic vault (avoid scanning real machine!)
    page.goto(base_url, wait_until="networkidle")
    page.evaluate("() => { setTheme('light'); window.__cvDemo.init(); }")
    page.evaluate("() => window.__cvDemo.step('步骤 3 / 7 · 导入并浏览历史会话')")
    tl.say("点击「同步」后，自动只读汇集本机多端历史会话（此处展示合成演示库）", "原始会话文件永远只读，快照以内容寻址 JSON 不可变保存", hold=9.0)
    spot_selector(page, "#ov-latest")
    page.wait_for_timeout(5.5 * 1000)
    spot_selector(page, "#ov-agents")
    tl.say("右侧按工具统计独立会话与 Token 用量，点击任意来源直达快照列表", "", hold=5.5)

    # Step 4 Normal search (75-95s)
    page.evaluate("() => window.__cvDemo.step('步骤 4 / 7 · 用普通搜索定位对话')")
    move_and_click(page, 'button[data-t="snap"]', wait_ms=450)
    tl.say("进入「快照资产」：先输入关键词进行普通搜索", "适合回答「哪段历史对话提到过这个问题？」", hold=3.5)
    type_slow(page, "#snap-q", "SQLite 并发写入锁冲突", delay_ms=65)
    move_and_click(page, "#snap-go-btn", wait_ms=400)
    page.wait_for_timeout(5.0 * 1000)
    spot_selector(page, "#snap-search-mode")
    tl.say("需要直接找回报错堆栈、根因和修复步骤？切换到「深度检索」", "", hold=5.5)

    # Step 5 Deep search + filters + expand + source jump (95-128s)
    page.evaluate("() => window.__cvDemo.step('步骤 5 / 7 · 深度检索与来源溯源')")
    move_and_click(page, "#snap-mode-deep", wait_ms=450)
    page.wait_for_timeout(4.5 * 1000)
    tl.say("深度检索支持按「项目 / 来源 / 时间 / Token 预算」精确筛选", "并可勾选「含记忆」与「脱敏复制/导出」", hold=5.5)
    spot_selector(page, "#ev-filter-bar")
    page.wait_for_timeout(3.5 * 1000)
    type_slow(page, "#ev-project", "phoenix-api", delay_ms=65)
    move_and_click(page, "#snap-go-btn", wait_ms=350)
    page.wait_for_timeout(4.0 * 1000)
    first_fold = page.locator("details.ev-fold summary").first
    if first_fold.count() > 0:
        move_and_click(page, "details.ev-fold summary", wait_ms=400)
    tl.say("展开长工具输出核对原始报错，再点「查看来源」跳入原文定位", "", hold=5.0)
    move_and_click(page, '#snap-list button:has-text("查看来源")', wait_ms=450)
    page.wait_for_timeout(6.0 * 1000)
    move_and_click(page, "#dw-close", wait_ms=350)
    page.wait_for_timeout(1.5 * 1000)

    # Step 6 Task Handoff (128-150s)
    page.evaluate("() => window.__cvDemo.step('步骤 6 / 7 · 生成任务交接包')")
    tl.say("勾选需要移交的证据，点击「生成任务交接包」", "严防无关对话混入：可选择「仅使用已选证据」", hold=3.5)
    chks = page.locator('#snap-list input[data-ev-chk]')
    for i in range(min(3, chks.count())):
        chks.nth(i).check()
        page.wait_for_timeout(450)
    move_and_click(page, "#ev-redact", wait_ms=350)
    move_and_click(page, "#ev-handoff-btn", wait_ms=450)
    page.wait_for_timeout(5.5 * 1000)
    tl.say("确认预览无误后，复制或导出 .md 文件，粘贴到任意新 AI 会话", "导出前可勾选正则脱敏，但仍建议人工复核敏感信息", hold=5.5)
    move_and_click(page, "#ev-ho-copy-btn", wait_ms=350)
    page.wait_for_timeout(2.2 * 1000)
    page.keyboard.press("Escape")
    page.wait_for_timeout(600)

    # Step 7 MCP + Ops + local storage (150-175s)
    page.evaluate("() => window.__cvDemo.step('步骤 7 / 7 · MCP 接入与本地备份')")
    move_and_click(page, 'button[data-t="ops"]', wait_ms=450)
    page.wait_for_timeout(2.5 * 1000)
    spot_selector(page, "#ops-mcp-box")
    tl.say("在「设置与运维」按需接入 MCP（移除时自动 .bak-cv 备份）", "Windows EXE 内置 --mcp 服务，无需安装 Python", hold=6.5)
    spot_selector(page, "#ops-maint-box")
    tl.say("同页提供一致性 ZIP 备份、CRC + SQLite 校验与纯本地运维日志", "", hold=5.0)
    mcp_body = (
        f"MCP Tools ({term_data['tool_count']}): {term_data['tool_names']}\n\n"
        "$ cv evidence \"SQLite 并发写入锁冲突\" --project phoenix-api\n"
        + "\n".join(term_data["ev_out"].splitlines()[:11])
        + "\n\n# 完整文档见 docs/USAGE.md（中文） / docs/USAGE.en.md（English）"
    )
    page.evaluate("(h) => window.__cvDemo.stage(h)", stage_terminal_html("MCP (9 Tools) · 真实输出示例", mcp_body))
    tl.say("接入后，你的 AI 助手可直接调用 vault_evidence 检索历史经验", "完整命令参考 docs/USAGE.md 与 docs/USAGE.en.md", hold=6.5)

    page.evaluate("() => window.__cvDemo.step('')")
    page.evaluate("(h) => window.__cvDemo.stage(h)", stage_outro_html(
        "恭喜完成 3 分钟快速入门",
        "本地存储 · 零第三方依赖 · 随时可备份与迁移",
    ))
    tl.say("Context Vault v0.18.0 — 换一个 AI，经验也不用清零", "vault.nghqqa.cn · github.com/nghqqa/context-vault", hold=4.5)

    srt_path = VIDEO_DIR / "context-vault-tutorial-3m.srt"
    dur = tl.finish(srt_path)
    video = page.video
    ctx.close()
    webm = Path(video.path())
    mp4 = VIDEO_DIR / "context-vault-tutorial-3m.mp4"
    meta = transcode_to_mp4(webm, mp4)
    meta["srt"] = str(srt_path)
    meta["recorded_sec"] = round(dur, 2)
    return meta


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="promo,demo,tutorial", help="Comma list: promo,demo,tutorial")
    ap.add_argument("--screenshots-only", action="store_true")
    ap.add_argument("--skip-shots", action="store_true", help="Keep existing screenshots and posters untouched")
    args = ap.parse_args()
    targets = {x.strip() for x in args.only.split(",") if x.strip()}

    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    POSTER_DIR.mkdir(parents=True, exist_ok=True)
    SHOT_DIR.mkdir(parents=True, exist_ok=True)

    root = Path(tempfile.mkdtemp(prefix="cv_demo_"))
    tmp_rec = Path(tempfile.mkdtemp(prefix="cv_rec_"))
    srv_main = srv_empty = None
    idx_main = idx_empty = None
    try:
        print("[demo] building isolated synthetic vault...")
        vault_main = build_synthetic_vault(root / "main")
        vault_empty = root / "empty" / "vault"
        (vault_empty / "snapshots").mkdir(parents=True)

        print("[demo] capturing real CLI & MCP outputs...")
        term_data = capture_real_cli_mcp_outputs(vault_main)

        srv_main, idx_main = cv.build_vault_server(vault_main, 0)
        srv_empty, idx_empty = cv.build_vault_server(vault_empty, 0)
        threading.Thread(target=srv_main.serve_forever, daemon=True).start()
        threading.Thread(target=srv_empty.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{srv_main.server_address[1]}/"
        empty_url = f"http://127.0.0.1:{srv_empty.server_address[1]}/"

        manifest_path = DIST_ROOT / "manifest.json"
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest.setdefault("videos", {})
                manifest.setdefault("posters", {})
                manifest.setdefault("screenshots", [])
            except Exception:
                manifest = {"version": "0.18.0", "synthetic_data": True, "videos": {}, "posters": {}, "screenshots": []}
        else:
            manifest = {"version": "0.18.0", "synthetic_data": True, "videos": {}, "posters": {}, "screenshots": []}
        with sync_playwright() as p:
            browser = p.chromium.launch()
            if not args.skip_shots:
                print("[demo] capturing screenshots...")
                manifest["screenshots"] = capture_screenshots(browser, base_url, empty_url)

                # Build crisp posters from real screenshots
                s_ev = _img_data_uri(SHOT_DIR / "04_evidence_expanded_1440.webp")
                s_ho = _img_data_uri(SHOT_DIR / "06_handoff_preview_1440.webp")
                s_ob = _img_data_uri(SHOT_DIR / "08_empty_onboard_light_1440.webp")
                manifest["posters"]["promo"] = _make_poster(browser, (
                    f'<div class="wrap"><div><div class="tag">30s 产品宣传版</div>'
                    f'<h1>换一个 AI，<br>踩过的坑<em>不重踩</em></h1>'
                    f'<p>从多端历史会话中秒级找回报错、根因与修复，打包交给下一个 AI。</p>'
                    f'<span class="play">▶ 观看 30 秒宣传版</span></div>'
                    f'<div class="shot"><img src="{s_ev}" alt="Evidence preview"></div></div>'
                    f'<div class="foot"><span>Context Vault v0.18.0 · 合成演示数据</span><span>1920×1080 · H.264</span></div>'
                ), "poster-promo-30s")
                manifest["posters"]["demo"] = _make_poster(browser, (
                    f'<div class="wrap"><div><div class="tag">80s 官网演示版 · 推荐</div>'
                    f'<h1>找回解决方案，<br>而不只是<em>找对话</em></h1>'
                    f'<p>完整演示：会话总览 → 普通搜索对比 → 深度检索 → 溯源高亮 → 脱敏交接包 → CLI &amp; 9 工具 MCP。</p>'
                    f'<span class="play">▶ 观看完整演示</span></div>'
                    f'<div class="shot"><img src="{s_ho}" alt="Handoff preview"></div></div>'
                    f'<div class="foot"><span>Context Vault v0.18.0 · 合成演示数据 · 无声也可看懂</span><span>1920×1080 · H.264</span></div>'
                ), "poster-demo-80s")
                manifest["posters"]["tutorial"] = _make_poster(browser, (
                    f'<div class="wrap"><div><div class="tag">3 分钟快速入门教程</div>'
                    f'<h1>从下载到 MCP，<br>一次<em>跑通全流程</em></h1>'
                    f'<p>覆盖软件获取、SHA-256 校验、首次启动、深度检索、交接导出、MCP 接入与本地备份。</p>'
                    f'<span class="play">▶ 观看入门教程</span></div>'
                    f'<div class="shot"><img src="{s_ob}" alt="Onboarding preview"></div></div>'
                    f'<div class="foot"><span>Context Vault v0.18.0 · 合成演示数据</span><span>1920×1080 · H.264</span></div>'
                ), "poster-tutorial-3m")
            else:
                print("[demo] skipping screenshot & poster regeneration (--skip-shots)")

            if not args.screenshots_only:
                if "promo" in targets:
                    print("[demo] recording Video A (30s promo)...")
                    manifest["videos"]["promo_30s"] = record_promo_30s(browser, base_url, tmp_rec)
                    print("[demo] promo done:", manifest["videos"]["promo_30s"])
                if "demo" in targets:
                    print("[demo] recording Video B (80s demo)...")
                    manifest["videos"]["demo_80s"] = record_demo_80s(browser, base_url, term_data, tmp_rec)
                    print("[demo] demo done:", manifest["videos"]["demo_80s"])
                if "tutorial" in targets:
                    print("[demo] recording Video C (3m tutorial)...")
                    manifest["videos"]["tutorial_3m"] = record_tutorial_3m(browser, base_url, empty_url, term_data, tmp_rec)
                    print("[demo] tutorial done:", manifest["videos"]["tutorial_3m"])
            browser.close()

        (DIST_ROOT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print("[demo] ALL DONE ->", DIST_ROOT)
        return 0
    finally:
        for srv, idx in ((srv_main, idx_main), (srv_empty, idx_empty)):
            if srv is not None:
                try:
                    srv.shutdown()
                    srv.server_close()
                except Exception:
                    pass
            if idx is not None:
                try:
                    idx._close()
                except Exception:
                    pass
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(tmp_rec, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
