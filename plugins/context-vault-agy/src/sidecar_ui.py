"""Self-contained, responsive Chinese aux-pane UI for Antigravity WebView (no external CDN)."""
from __future__ import annotations

import html


def render_aux_pane_html() -> str:
    """Render self-contained sidebar HTML. Never embeds ui_token or CV_SERVE_TOKEN.

    NOTE: All custom CSS variables are strictly prefixed with `--cv-*` so Antigravity
    host `theme-change` CSS variables (e.g. Tailwind `--muted` background color) can
    never collide with our text colors and render labels invisible.
    """
    title = html.escape("Context Vault")
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
:root {{
  color-scheme: light dark;
  --cv-bg: #f4f5f7;
  --cv-surface: #ffffff;
  --cv-surface-2: #eef0f4;
  --cv-fg: #111318;
  --cv-fg-2: #2d3340;
  --cv-text-muted: #525b6c;
  --cv-border: #dde1e8;
  --cv-border-strong: #c5ccd8;
  --cv-brand: #e1251b;
  --cv-cta-bg: #16181c;
  --cv-cta-fg: #ffffff;
  --cv-cta-hover: #2a2e37;
  --cv-ok: #15803d;
  --cv-ok-bg: rgba(22, 163, 74, .12);
  --cv-warn: #b45309;
  --cv-warn-bg: rgba(217, 119, 6, .14);
  --cv-hot: #c2410c;
  --cv-hot-bg: rgba(234, 88, 12, .14);
  --cv-danger: #b91c1c;
  --cv-danger-bg: rgba(220, 38, 38, .12);
  --cv-bar-track: #dfe3ea;
  --cv-bar-ok: #16a34a;
  --cv-bar-warn: #d97706;
  --cv-bar-hot: #ea580c;
  --cv-tick: #475569;
  --cv-switch-off: #cbd5e1;
  --cv-switch-on: #16181c;
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    --cv-bg: #0f1116;
    --cv-surface: #171b23;
    --cv-surface-2: #202531;
    --cv-fg: #f4f6fa;
    --cv-fg-2: #d3d9e6;
    --cv-text-muted: #9da6b8;
    --cv-border: #2a303e;
    --cv-border-strong: #3b4356;
    --cv-cta-bg: #f4f6fa;
    --cv-cta-fg: #111318;
    --cv-cta-hover: #ffffff;
    --cv-ok: #4ade80;
    --cv-ok-bg: rgba(74, 222, 128, .14);
    --cv-warn: #fbbf24;
    --cv-warn-bg: rgba(251, 191, 36, .16);
    --cv-hot: #fb923c;
    --cv-hot-bg: rgba(251, 146, 60, .16);
    --cv-danger: #f87171;
    --cv-danger-bg: rgba(248, 113, 113, .16);
    --cv-bar-track: #2a303e;
    --cv-bar-ok: #22c55e;
    --cv-bar-warn: #f59e0b;
    --cv-bar-hot: #f97316;
    --cv-tick: #cbd5e1;
    --cv-switch-off: #3a4254;
    --cv-switch-on: #22c55e;
  }}
}}
*, *::before, *::after {{ box-sizing: border-box; }}
html, body {{
  margin: 0;
  padding: 0;
  width: 100%;
  max-width: 100%;
  overflow-x: hidden;
  background: var(--cv-bg);
  color: var(--cv-fg);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  font-size: 13px;
  line-height: 1.5;
  -webkit-font-smoothing: antialiased;
}}
.shell {{
  width: 100%;
  max-width: 960px;
  margin: 0 auto;
  padding: 14px 16px 24px;
}}

/* Top bar */
.topbar {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 14px;
  min-width: 0;
  flex-wrap: wrap;
}}
.brand {{
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
}}
.brand-name {{
  font-weight: 700;
  font-size: 15px;
  letter-spacing: -0.01em;
  color: var(--cv-fg);
  white-space: nowrap;
}}
.model-pill {{
  font-size: 11.5px;
  color: var(--cv-text-muted);
  background: var(--cv-surface);
  border: 1px solid var(--cv-border);
  padding: 2px 8px;
  border-radius: 999px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 220px;
}}
.conn-pill {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  font-weight: 600;
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid var(--cv-border);
  background: var(--cv-surface);
  color: var(--cv-text-muted);
  white-space: nowrap;
  flex-shrink: 0;
}}
.conn-pill .dot {{
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--cv-text-muted);
}}
.conn-pill.ok {{ color: var(--cv-ok); border-color: transparent; background: var(--cv-ok-bg); }}
.conn-pill.ok .dot {{ background: var(--cv-ok); }}
.conn-pill.warn {{ color: var(--cv-warn); border-color: transparent; background: var(--cv-warn-bg); }}
.conn-pill.warn .dot {{ background: var(--cv-warn); }}
.conn-pill.err {{ color: var(--cv-danger); border-color: transparent; background: var(--cv-danger-bg); }}
.conn-pill.err .dot {{ background: var(--cv-danger); }}

/* Responsive 1-col / 2-col layout */
.layout {{
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 12px;
  align-items: start;
}}
@media (min-width: 640px) {{
  .layout {{
    grid-template-columns: minmax(0, 1.08fr) minmax(0, 0.92fr);
    gap: 14px;
  }}
}}
.col {{
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}}

/* Card */
.card {{
  background: var(--cv-surface);
  border: 1px solid var(--cv-border);
  border-radius: 12px;
  padding: 14px 16px;
  min-width: 0;
}}

/* Gauge card */
.gauge-head {{
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  min-width: 0;
}}
.gauge-kicker {{
  font-size: 12px;
  font-weight: 500;
  color: var(--cv-text-muted);
  margin-bottom: 3px;
}}
.gauge-num-row {{
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
}}
.gauge-num {{
  font-size: 26px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--cv-fg);
  font-variant-numeric: tabular-nums;
  line-height: 1.15;
}}
.gauge-sub {{
  font-size: 12px;
  color: var(--cv-text-muted);
  font-weight: 500;
}}
.state-tag {{
  font-size: 11.5px;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 999px;
  white-space: nowrap;
  flex-shrink: 0;
}}
.state-tag.ok {{ color: var(--cv-ok); background: var(--cv-ok-bg); }}
.state-tag.warn {{ color: var(--cv-warn); background: var(--cv-warn-bg); }}
.state-tag.hot {{ color: var(--cv-hot); background: var(--cv-hot-bg); }}
.state-tag.cold {{ color: var(--cv-danger); background: var(--cv-danger-bg); }}

/* Dual-scale bar */
.gauge-track-wrap {{
  position: relative;
  margin: 14px 0 4px;
}}
.gauge-track {{
  position: relative;
  height: 9px;
  border-radius: 999px;
  background: var(--cv-bar-track);
  overflow: visible;
}}
.gauge-fill {{
  height: 100%;
  width: 0%;
  border-radius: 999px;
  background: var(--cv-bar-ok);
  transition: width .25s ease, background-color .2s ease;
}}
.gauge-fill.warn {{ background: var(--cv-bar-warn); }}
.gauge-fill.hot {{ background: var(--cv-bar-hot); }}
.gauge-tick {{
  position: absolute;
  top: -4px;
  bottom: -4px;
  width: 2px;
  background: var(--cv-tick);
  border-radius: 2px;
  pointer-events: none;
  left: 50.8%;
}}
.gauge-scale {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 11.5px;
  color: var(--cv-text-muted);
  margin-top: 7px;
  gap: 8px;
  font-variant-numeric: tabular-nums;
}}
.advice {{
  margin-top: 11px;
  padding: 10px 12px;
  border-radius: 9px;
  background: var(--cv-surface-2);
  color: var(--cv-fg-2);
  font-size: 12.5px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}}
.advice.alert {{
  background: var(--cv-danger-bg);
  color: var(--cv-danger);
}}

/* Metric tiles (2x2) */
.tiles {{
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
  margin-top: 12px;
}}
.tile {{
  background: var(--cv-surface-2);
  border-radius: 9px;
  padding: 9px 11px;
  min-width: 0;
}}
.tile-k {{
  font-size: 11.5px;
  color: var(--cv-text-muted);
}}
.tile-v {{
  font-size: 16px;
  font-weight: 650;
  color: var(--cv-fg);
  margin-top: 2px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}}

/* Primary action */
.cta-btn {{
  width: 100%;
  padding: 11px 16px;
  border-radius: 10px;
  border: none;
  background: var(--cv-cta-bg);
  color: var(--cv-cta-fg);
  font-size: 13.5px;
  font-weight: 700;
  cursor: pointer;
  transition: opacity .15s ease, background-color .15s ease;
}}
.cta-btn:hover {{ background: var(--cv-cta-hover); }}
.cta-btn:disabled {{ opacity: .5; cursor: not-allowed; }}
.cta-desc {{
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--cv-text-muted);
  line-height: 1.5;
}}
.sub-actions {{
  display: flex;
  gap: 8px;
  margin-top: 12px;
}}
.ghost-btn {{
  flex: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 8px 12px;
  border-radius: 8px;
  border: 1px solid var(--cv-border-strong);
  background: transparent;
  color: var(--cv-fg);
  font-size: 12.5px;
  font-weight: 500;
  text-decoration: none;
  cursor: pointer;
  min-width: 0;
  white-space: nowrap;
}}
.ghost-btn:hover {{ background: var(--cv-surface-2); }}
.ghost-btn.compact {{ flex: 0 0 auto; color: var(--cv-fg-2); }}
.ghost-btn[aria-disabled="true"] {{ opacity: .48; pointer-events: none; }}
.feedback {{
  margin-top: 9px;
  font-size: 12px;
  color: var(--cv-fg-2);
  overflow-wrap: anywhere;
  display: none;
}}
.feedback.show {{ display: block; }}
.feedback.ok {{ color: var(--cv-ok); }}
.feedback.err {{ color: var(--cv-danger); }}
.feedback a {{
  color: inherit;
  font-weight: 650;
  text-decoration: underline;
}}

/* Project & recent files card */
.sec-title {{
  font-size: 12px;
  font-weight: 600;
  color: var(--cv-text-muted);
  margin-bottom: 8px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}}
.proj-name {{
  font-size: 16px;
  font-weight: 700;
  color: var(--cv-fg);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}}
.proj-chips {{
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 9px;
}}
.cand-box {{
  display: none;
  margin-top: 10px;
  padding: 9px 10px;
  border-radius: 9px;
  background: var(--cv-surface-2);
  border: 1px solid var(--cv-border);
  font-size: 12px;
  color: var(--cv-fg-2);
  line-height: 1.5;
}}
.cand-box.show {{ display: block; }}
.cand-btn {{
  margin-top: 7px;
  width: 100%;
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid var(--cv-border-strong);
  background: var(--cv-surface);
  color: var(--cv-fg);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}}
.cand-btn:hover:not(:disabled) {{ filter: brightness(1.06); }}
.cand-btn:disabled {{ opacity: 0.6; cursor: wait; }}
.chip {{
  font-size: 12px;
  padding: 4px 9px;
  border-radius: 7px;
  background: var(--cv-surface-2);
  color: var(--cv-fg-2);
  font-variant-numeric: tabular-nums;
}}
.chip strong {{ color: var(--cv-fg); font-weight: 700; }}
.task-list, .file-list {{
  margin: 8px 0 0;
  padding-left: 16px;
  color: var(--cv-fg-2);
}}
.task-list li, .file-list li {{
  margin: 3px 0;
  font-size: 12px;
  overflow-wrap: anywhere;
}}
.file-block {{
  margin-top: 11px;
  padding-top: 10px;
  border-top: 1px solid var(--cv-border);
}}
.file-list {{
  list-style: none;
  padding-left: 0;
  margin: 6px 0 0;
}}
.file-list li {{
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.5px;
  color: var(--cv-fg-2);
  padding: 3px 7px;
  border-radius: 6px;
  background: var(--cv-surface-2);
  margin: 4px 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}}
.quota-line {{
  margin-top: 11px;
  padding-top: 10px;
  border-top: 1px solid var(--cv-border);
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--cv-text-muted);
}}
.quota-line strong {{
  color: var(--cv-fg);
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}}

/* Settings drawer */
details.settings {{
  background: var(--cv-surface);
  border: 1px solid var(--cv-border);
  border-radius: 12px;
  overflow: hidden;
}}
details.settings > summary {{
  list-style: none;
  cursor: pointer;
  padding: 12px 16px;
  font-size: 13px;
  font-weight: 650;
  color: var(--cv-fg);
  display: flex;
  align-items: center;
  justify-content: space-between;
  user-select: none;
}}
details.settings > summary::-webkit-details-marker {{ display: none; }}
details.settings > summary::after {{
  content: "▸";
  font-size: 13px;
  color: var(--cv-text-muted);
  transition: transform .15s ease;
}}
details.settings[open] > summary::after {{ transform: rotate(90deg); }}
.settings-body {{
  padding: 2px 16px 14px;
  border-top: 1px solid var(--cv-border);
}}
.set-item {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 0;
  border-bottom: 1px solid var(--cv-border);
  min-width: 0;
}}
.set-item:last-of-type {{ border-bottom: none; }}
.set-text {{ min-width: 0; }}
.set-title {{ font-size: 12.5px; font-weight: 600; color: var(--cv-fg); }}
.set-hint {{ font-size: 11.5px; color: var(--cv-text-muted); margin-top: 2px; }}

/* Toggle switch */
.sw {{
  position: relative;
  display: inline-block;
  width: 38px;
  height: 21px;
  flex-shrink: 0;
}}
.sw input {{ opacity: 0; width: 0; height: 0; }}
.sw span {{
  position: absolute;
  inset: 0;
  border-radius: 999px;
  background: var(--cv-switch-off);
  transition: background-color .18s ease;
  cursor: pointer;
}}
.sw span::before {{
  content: "";
  position: absolute;
  width: 15px;
  height: 15px;
  left: 3px;
  top: 3px;
  border-radius: 50%;
  background: #ffffff;
  transition: transform .18s ease;
}}
.sw input:checked + span {{ background: var(--cv-switch-on); }}
.sw input:checked + span::before {{ transform: translateX(17px); }}

.num-grid {{
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin: 10px 0 12px;
}}
.num-field {{
  background: var(--cv-surface-2);
  border-radius: 8px;
  padding: 7px 8px;
  min-width: 0;
}}
.num-field label {{
  display: block;
  font-size: 11px;
  color: var(--cv-text-muted);
  margin-bottom: 4px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}}
.num-field input {{
  width: 100%;
  padding: 5px 7px;
  border-radius: 6px;
  border: 1px solid var(--cv-border-strong);
  background: var(--cv-surface);
  color: var(--cv-fg);
  font-size: 12.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}}
select.sel {{
  padding: 6px 9px;
  border-radius: 7px;
  border: 1px solid var(--cv-border-strong);
  background: var(--cv-surface-2);
  color: var(--cv-fg);
  font-size: 12px;
  flex-shrink: 0;
}}
.save-btn {{
  width: 100%;
  padding: 9px 12px;
  border-radius: 8px;
  border: 1px solid var(--cv-border-strong);
  background: var(--cv-surface-2);
  color: var(--cv-fg);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}}
.save-btn:hover {{ opacity: .9; }}
.pending-banner {{
  display: none;
  margin-bottom: 12px;
  padding: 11px 13px;
  border-radius: 10px;
  border: 1px solid rgba(16, 185, 129, 0.45);
  background: rgba(16, 185, 129, 0.11);
  color: var(--cv-fg);
}}
.pending-banner.show {{ display: block; }}
.pending-title {{
  font-size: 12.5px;
  font-weight: 700;
  color: #10b981;
  margin-bottom: 4px;
}}
.pending-body {{
  font-size: 12px;
  line-height: 1.5;
  color: var(--cv-fg);
}}
.pending-preview {{
  margin-top: 6px;
  padding: 6px 8px;
  border-radius: 6px;
  background: var(--cv-surface-2);
  font-size: 11.5px;
  color: var(--cv-text-muted);
  word-break: break-word;
}}
</style>
</head>
<body>
<div class="shell">
  <header class="topbar">
    <div class="brand">
      <svg width="22" height="22" viewBox="0 0 128 128" fill="none" aria-hidden="true">
        <rect x="6" y="6" width="116" height="116" rx="24" fill="#16181C" stroke="#303642" stroke-width="5"/>
        <path d="M38 26H96C99.3 26 102 28.7 102 32V43H49C46.8 43 45 44.8 45 47V81C45 83.2 46.8 85 49 85H102V96C102 99.3 99.3 102 96 102H38C31.4 102 26 96.6 26 90V38C26 31.4 31.4 26 38 26Z" fill="#FFFFFF"/>
        <rect x="58" y="54" width="44" height="20" rx="5" fill="#E1251B"/>
      </svg>
      <span class="brand-name">Context Vault</span>
      <span id="modelPill" class="model-pill" style="display:none"></span>
    </div>
    <span id="vaultBadge" class="conn-pill"><i class="dot"></i><span id="vaultBadgeText">检测中</span></span>
  </header>

  <section id="pendingBanner" class="pending-banner" aria-live="polite">
    <div class="pending-title">✓ 续接交接包已就绪 · 等待你发首句</div>
    <div id="pendingBannerBody" class="pending-body"></div>
    <div id="pendingBannerPreview" class="pending-preview" style="display:none"></div>
  </section>

  <main class="layout">
    <div class="col">
      <section class="card" aria-label="当前对话状态">
        <div class="gauge-head">
          <div>
            <div class="gauge-kicker">当前对话长度</div>
            <div class="gauge-num-row">
              <span id="ctxVal" class="gauge-num">—</span>
              <span id="ctxPct" class="gauge-sub"></span>
            </div>
          </div>
          <span id="stateTag" class="state-tag ok">状态轻松</span>
        </div>

        <div class="gauge-track-wrap">
          <div class="gauge-track">
            <div id="ctxBar" class="gauge-fill"></div>
            <div id="ctxTick" class="gauge-tick" title="建议换新对话提醒线"></div>
          </div>
          <div class="gauge-scale">
            <span>0</span>
            <span id="scaleTick">提醒线 260K</span>
            <span id="scaleMax">窗口 512K</span>
          </div>
        </div>

        <div id="adviceBox" class="advice">正在读取当前对话数据…</div>

        <div class="tiles">
          <div class="tile">
            <div class="tile-k">省流缓存命中率</div>
            <div id="hitVal" class="tile-v">—</div>
          </div>
          <div class="tile">
            <div class="tile-k">距上次回复</div>
            <div id="idleVal" class="tile-v">—</div>
          </div>
          <div class="tile">
            <div class="tile-k">本对话综合命中</div>
            <div id="avgHitVal" class="tile-v">—</div>
          </div>
          <div class="tile">
            <div class="tile-k">已对话轮次</div>
            <div id="stepsVal" class="tile-v">—</div>
          </div>
        </div>
      </section>

      <section class="card" aria-label="交接与控制台操作">
        <button id="handoffBtn" class="cta-btn" type="button">带着进度开新对话</button>
        <div class="sub-actions" style="margin-top:8px">
          <button id="handoffEmptyBtn" class="ghost-btn" type="button" title="创建空新对话并把交接包复制到剪贴板，适合手动粘贴发问">开空窗 + 复制交接包（手动粘贴）</button>
        </div>
        <p id="ctaDesc" class="cta-desc">点击即秒开保缓存新对话，切入后直接输入问题（或回「继续」）即自动带入记忆，无需复制粘贴且第 2 轮缓存不重置。</p>
        <div class="sub-actions">
          <a id="openConsoleLink" class="ghost-btn" href="http://127.0.0.1:8791/" target="_blank" rel="noopener noreferrer" aria-disabled="true">打开完整控制台 ↗</a>
          <button id="copyConsoleBtn" class="ghost-btn compact" type="button">复制地址</button>
        </div>
        <div id="statusMsg" class="feedback"></div>
      </section>
    </div>

    <div class="col">
      <section class="card" aria-label="关联项目与用量">
        <div class="sec-title">
          <span>当前关联项目</span>
          <span id="projTag">自动匹配</span>
        </div>
        <div id="projName" class="proj-name">未匹配项目</div>
        <div class="proj-chips">
          <span class="chip">已记住 <strong id="memCnt">0</strong> 条</span>
          <span class="chip">待办 <strong id="taskCnt">0</strong> 项</span>
          <span class="chip">阻塞 <strong id="blkCnt">0</strong> 项</span>
        </div>
        <div id="candBox" class="cand-box">
          <div id="candText"></div>
          <button id="registerProjBtn" type="button" class="cand-btn">一键建档当前目录以启用记忆注入</button>
        </div>
        <ul id="taskList" class="task-list"></ul>

        <div id="fileBlock" class="file-block" style="display:none">
          <div class="sec-title" style="margin-bottom:4px">
            <span>本次对话近期文件</span>
            <span id="fileCount"></span>
          </div>
          <ul id="fileList" class="file-list"></ul>
        </div>

        <div class="quota-line">
          <span>Antigravity 近 5 小时</span>
          <strong id="agvQuotaVal">—</strong>
        </div>
        <div class="quota-line" style="margin-top:6px;padding-top:6px;border-top:none;font-size:11.5px">
          <span>全端近 5 小时合计</span>
          <strong id="quotaVal">—</strong>
        </div>
      </section>

      <details class="settings" id="settingsDrawer">
        <summary>自动省额度策略与阈值设置</summary>
        <div class="settings-body">
          <div class="set-item">
            <div class="set-text">
              <div class="set-title">启用自动续接插件</div>
              <div class="set-hint">关闭后暂停一切自动换新与提醒</div>
            </div>
            <label class="sw"><input id="cfgEnabled" type="checkbox"><span></span></label>
          </div>
          <div class="set-item">
            <div class="set-text">
              <div class="set-title">久未对话自动换新</div>
              <div class="set-hint">放凉后缓存已失效，自动开新对话避免重算烧额度</div>
            </div>
            <label class="sw"><input id="cfgColdAuto" type="checkbox"><span></span></label>
          </div>
          <div class="set-item">
            <div class="set-text">
              <div class="set-title">对话过长先提醒我</div>
              <div class="set-hint">超过提醒线时在聊天里发提示卡，不打断当前回答</div>
            </div>
            <label class="sw"><input id="cfgHotRemind" type="checkbox"><span></span></label>
          </div>
          <div class="set-item">
            <div class="set-text">
              <div class="set-title">换新后旧对话处理</div>
              <div class="set-hint">归档仅收纳列表，历史记录永不删除</div>
            </div>
            <select id="cfgAction" class="sel">
              <option value="keep" selected>留在列表</option>
              <option value="archive">自动归档</option>
            </select>
          </div>
          <div class="set-item">
            <div class="set-text">
              <div class="set-title">新对话启动方式</div>
              <div class="set-hint">首轮自动注入由桌面端直发首轮，保第 2 轮缓存不重置</div>
            </div>
            <select id="cfgLaunchMode" class="sel">
              <option value="hook_inject" selected>首轮自动注入（保缓存）</option>
              <option value="legacy_direct">后台直发首轮（兼容）</option>
            </select>
          </div>

          <div class="num-grid">
            <div class="num-field">
              <label for="cfgColdIdle">放凉分钟</label>
              <input id="cfgColdIdle" type="number" min="1" max="1440">
            </div>
            <div class="num-field">
              <label for="cfgColdMin">冷换新门槛(K)</label>
              <input id="cfgColdMin" type="number" min="10" max="2000">
            </div>
            <div class="num-field">
              <label for="cfgHotMax">过长提醒线(K)</label>
              <input id="cfgHotMax" type="number" min="20" max="4000">
            </div>
          </div>

          <button id="saveCfgBtn" class="save-btn" type="button">保存设置</button>
        </div>
      </details>
    </div>
  </main>
</div>

<script>
// Never embed ui_token or CV_SERVE_TOKEN in HTML; read host-injected config/search only.
const hostCfg = window.__ANTIGRAVITY_SIDECAR_CONFIG__ || {{}};
const rawSearch = (typeof window.__ANTIGRAVITY_SIDECAR_SEARCH__ === 'string' && window.__ANTIGRAVITY_SIDECAR_SEARCH__)
  ? window.__ANTIGRAVITY_SIDECAR_SEARCH__
  : (location.search || '');
const params = new URLSearchParams(rawSearch.startsWith('?') ? rawSearch.slice(1) : rawSearch);

function getParam(camel, snake) {{
  return (hostCfg && hostCfg[camel]) || (hostCfg && hostCfg[snake]) || params.get(camel) || params.get(snake) || '';
}}

const UI_TOKEN = hostCfg.token || params.get('token') || '';
const CONV_ID = getParam('conversationId', 'conversation_id');
const CWD_PARAM = getParam('cwd', 'workspace');
const TX_PARAM = getParam('transcriptPath', 'transcript_path');
let resolvedConvId = CONV_ID;
let resolvedCwd = CWD_PARAM;
let lastVaultUrl = '';
let latestCandidate = null;

// Open settings automatically in wide split-pane so right column feels balanced
if (window.innerWidth >= 640) {{
  document.getElementById('settingsDrawer').setAttribute('open', '');
}}

// Safely map host theme-change without allowing Tailwind `--muted` background to overwrite our text color
window.addEventListener('message', (ev) => {{
  const data = ev && ev.data;
  if (!data || data.type !== 'theme-change') return;
  const vars = data.variables || data.cssVars || (data.payload && data.payload.cssVariables) || data.theme || {{}};
  if (!vars || typeof vars !== 'object') return;
  const rootStyle = document.documentElement.style;
  if (typeof vars['--background'] === 'string') rootStyle.setProperty('--cv-bg', vars['--background']);
  if (typeof vars['--card'] === 'string') rootStyle.setProperty('--cv-surface', vars['--card']);
  if (typeof vars['--foreground'] === 'string') rootStyle.setProperty('--cv-fg', vars['--foreground']);
  if (typeof vars['--muted-foreground'] === 'string') rootStyle.setProperty('--cv-text-muted', vars['--muted-foreground']);
  if (typeof vars['--border'] === 'string') rootStyle.setProperty('--cv-border', vars['--border']);
}});

function headers(isPost) {{
  const h = {{}};
  if (isPost) h['Content-Type'] = 'application/json';
  if (UI_TOKEN) h['X-Sidecar-Token'] = UI_TOKEN;
  return h;
}}

function fmtTokens(n) {{
  if (n === null || n === undefined || Number.isNaN(Number(n))) return '—';
  const v = Number(n);
  if (v >= 1000000) return (v / 1000000).toFixed(2) + 'M';
  if (v >= 1000) return (v / 1000).toFixed(1) + 'K';
  return String(Math.round(v));
}}

function fmtPct(v) {{
  if (v === null || v === undefined) return '—';
  return (Number(v) * 100).toFixed(1) + '%';
}}

function shortPath(p) {{
  const s = String(p || '').replace(/\\\\/g, '/');
  const parts = s.split('/').filter(Boolean);
  if (parts.length <= 2) return s;
  return parts.slice(-2).join('/');
}}

function setFeedback(txt, kind, convIdLink) {{
  const el = document.getElementById('statusMsg');
  el.textContent = '';
  el.className = 'feedback' + (txt ? ' show' : '') + (kind ? (' ' + kind) : '');
  if (!txt) return;
  el.appendChild(document.createTextNode(txt));
  if (convIdLink) {{
    el.appendChild(document.createTextNode(' '));
    const a = document.createElement('a');
    a.href = 'conversation://' + convIdLink;
    a.textContent = '点此进入新对话 ↗';
    el.appendChild(a);
  }}
}}

function updateCtaDesc(action, launchMode) {{
  const el = document.getElementById('ctaDesc');
  if (!el) return;
  const tail = (action === 'archive')
    ? '旧对话会在新对话跑通后自动收进归档（绝不删除）。'
    : '旧对话按当前设置保留在列表中（绝不删除）。';
  if (launchMode === 'legacy_direct') {{
    el.textContent = '把当前项目的记忆、待办和进展直接发进新对话开启首轮；' + tail;
  }} else {{
    el.textContent = '秒开保缓存新对话，切入后直接输入问题（或回「继续」）即自动带入记忆，无需复制粘贴且第 2 轮缓存不重置；' + tail;
  }}
}}

function fillConfig(cfg) {{
  if (!cfg) return;
  document.getElementById('cfgEnabled').checked = !!cfg.enabled;
  document.getElementById('cfgColdAuto').checked = !!cfg.coldAutoEnabled;
  document.getElementById('cfgHotRemind').checked = !!cfg.hotReminderEnabled;
  document.getElementById('cfgColdIdle').value = cfg.coldIdleMinutes ?? 60;
  document.getElementById('cfgColdMin').value = cfg.coldMinContextK ?? 120;
  document.getElementById('cfgHotMax').value = cfg.hotMaxContextK ?? 260;
  const act = (cfg.oldSessionAction === 'archive') ? 'archive' : 'keep';
  document.getElementById('cfgAction').value = act;
  const lm = (cfg.handoffLaunchMode === 'legacy_direct') ? 'legacy_direct' : 'hook_inject';
  const lmEl = document.getElementById('cfgLaunchMode');
  if (lmEl) lmEl.value = lm;
  updateCtaDesc(act, lm);
}}

function chooseWindowMax(ctx, hotLim) {{
  if (ctx > 512000 || hotLim > 480000) return 1024000;
  return 512000;
}}

let cfgDirty = false;
let lastRefreshFailed = false;
['cfgEnabled', 'cfgColdAuto', 'cfgHotRemind', 'cfgColdIdle', 'cfgColdMin', 'cfgHotMax', 'cfgAction', 'cfgLaunchMode'].forEach((id) => {{
  const el = document.getElementById(id);
  if (el) {{
    el.addEventListener('input', () => {{ cfgDirty = true; }});
    el.addEventListener('change', () => {{ cfgDirty = true; }});
  }}
}});

async function refresh() {{
  try {{
    const qs = new URLSearchParams();
    if (CONV_ID) qs.set('conversationId', CONV_ID);
    if (CWD_PARAM) qs.set('cwd', CWD_PARAM);
    if (TX_PARAM) qs.set('transcriptPath', TX_PARAM);
    const resp = await fetch('/api/state?' + qs.toString(), {{ headers: headers(false) }});
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    const data = await resp.json();
    if (lastRefreshFailed) {{
      lastRefreshFailed = false;
      const statusEl = document.getElementById('statusMsg');
      if (statusEl && statusEl.classList.contains('err')) {{
        setFeedback('', '');
      }}
    }}

    const badge = document.getElementById('vaultBadge');
    const badgeText = document.getElementById('vaultBadgeText');
    if (data.vaultOnline) {{
      badgeText.textContent = 'Vault 已连接';
      badge.className = 'conn-pill ok';
    }} else {{
      badgeText.textContent = '本地降级';
      badge.className = 'conn-pill warn';
    }}

    const tx = data.transcript || {{}};
    const cfg = data.config || {{}};
    if (!CONV_ID && data.conversationId) resolvedConvId = data.conversationId;
    if (!CWD_PARAM && data.workspacePath) resolvedCwd = data.workspacePath;
    updateCtaDesc((cfg.oldSessionAction === 'archive') ? 'archive' : 'keep', cfg.handoffLaunchMode || 'hook_inject');
    const modelEl = document.getElementById('modelPill');
    if (tx.lastModel) {{
      modelEl.textContent = tx.lastModel;
      modelEl.style.display = 'inline-block';
    }} else {{
      modelEl.style.display = 'none';
    }}

    const ctx = Number(tx.contextTokens || 0);
    const hotK = Number(cfg.hotMaxContextK || 260);
    const coldMinK = Number(cfg.coldMinContextK || 120);
    const coldIdleM = Number(cfg.coldIdleMinutes || 60);
    const hotLim = hotK * 1000;
    const idleMin = Number(data.idleMinutes ?? 0);
    const winMax = chooseWindowMax(ctx, hotLim);
    const winLabel = winMax >= 1024000 ? '1M' : '512K';
    const winPct = Math.min(100, Math.round((ctx / winMax) * 100));
    const tickPct = Math.min(96, Math.max(4, (hotLim / winMax) * 100));

    document.getElementById('ctxVal').textContent = ctx > 0 ? fmtTokens(ctx) : '0';
    document.getElementById('ctxPct').textContent = ctx > 0 ? `约占 ${{winLabel}} 窗口 ${{winPct}}%` : '';
    const bar = document.getElementById('ctxBar');
    bar.style.width = winPct + '%';
    document.getElementById('ctxTick').style.left = tickPct.toFixed(1) + '%';
    document.getElementById('scaleTick').textContent = `提醒线 ${{hotK}}K`;
    document.getElementById('scaleMax').textContent = `窗口 ${{winLabel}}`;

    const pending = data.pendingHandoff || null;
    const pBanner = document.getElementById('pendingBanner');
    const pBody = document.getElementById('pendingBannerBody');
    const pPrev = document.getElementById('pendingBannerPreview');
    if (pBanner && pBody && pPrev) {{
      if (pending && pending.ready) {{
        const st = pending.summaryStats || {{}};
        const srcTag = pending.projectName
          ? `项目「${{pending.projectName}}」（${{st.memories || 0}} 条记忆 · ${{st.open_tasks || 0}} 项待办）`
          : '上一段会话摘要';
        pBody.textContent = `当前新对话初始为空白属正常（用于保留第 2 轮缓存）。已挂载${{srcTag}}，直接在底部输入框发问题或回复「继续」即可自动注入。`;
        if (pending.pendingUserInputPreview) {{
          pPrev.textContent = '待恢复原提问：' + pending.pendingUserInputPreview;
          pPrev.style.display = 'block';
        }} else {{
          pPrev.style.display = 'none';
        }}
        pBanner.classList.add('show');
      }} else {{
        pBanner.classList.remove('show');
      }}
    }}

    const tag = document.getElementById('stateTag');
    const adv = document.getElementById('adviceBox');
    const isCold = ctx >= coldMinK * 1000 && idleMin >= coldIdleM;
    if (tx.latestCacheReset) {{
      bar.className = 'gauge-fill hot';
      tag.textContent = '缓存已重置';
      tag.className = 'state-tag cold';
      adv.className = 'advice alert';
      adv.textContent = '检测到省流缓存刚发生重置，继续在旧对话聊容易重复计费，建议点下方按钮带进度开新对话。';
    }} else if (isCold) {{
      bar.className = 'gauge-fill hot';
      tag.textContent = '缓存已放凉';
      tag.className = 'state-tag cold';
      adv.className = 'advice';
      if (cfg.enabled && cfg.coldAutoEnabled) {{
        adv.textContent = `已超过 ${{coldIdleM}} 分钟未对话，缓存大概率已过期；下次发消息将自动带进度换新对话以省额度。`;
      }} else {{
        adv.textContent = `已超过 ${{coldIdleM}} 分钟未对话，缓存大概率已过期（未开启冷缓存自动换窗，可点下方按钮手动带进度开新对话）。`;
      }}
    }} else if (ctx >= hotLim) {{
      bar.className = 'gauge-fill hot';
      tag.textContent = '建议换新对话';
      tag.className = 'state-tag hot';
      adv.className = 'advice';
      adv.textContent = `已超过 ${{hotK}}K 省额度提醒线（窗口仍够用）。点下方「带着进度开新对话」可立刻降回几 K，更省额度、响应更快。`;
    }} else if (ctx >= hotLim * 0.78) {{
      bar.className = 'gauge-fill warn';
      tag.textContent = '接近提醒线';
      tag.className = 'state-tag warn';
      adv.className = 'advice';
      adv.textContent = `距离 ${{hotK}}K 提醒线还有 ${{fmtTokens(Math.max(0, hotLim - ctx))}}，当前缓存热乎，可安心继续聊。`;
    }} else {{
      bar.className = 'gauge-fill';
      tag.textContent = '状态轻松';
      tag.className = 'state-tag ok';
      adv.className = 'advice';
      adv.textContent = ctx > 0
        ? `对话很轻量，缓存命中 ${{fmtPct(tx.latestCacheHitRate)}}，直接继续聊即可。`
        : ((pending && pending.ready)
          ? '交接包已挂载就绪（空白属正常），直接在下方输入问题或回复「继续」即自动注入。'
          : '等待当前对话产生首轮回复后显示实时状态。');
    }}

    document.getElementById('hitVal').textContent = fmtPct(tx.latestCacheHitRate);
    document.getElementById('idleVal').textContent = idleMin < 1 ? '刚刚' : (idleMin.toFixed(1) + ' 分钟');
    document.getElementById('avgHitVal').textContent = fmtPct(tx.cacheHitRate);
    document.getElementById('stepsVal').textContent = tx.plannerStepCount ? `${{tx.plannerStepCount}} 步` : '—';

    const vp = data.vault || {{}};
    lastVaultUrl = vp.vault_url || (data.vaultOnline ? 'http://127.0.0.1:8791/' : '');
    const openLink = document.getElementById('openConsoleLink');
    if (lastVaultUrl) {{
      openLink.href = lastVaultUrl;
      openLink.setAttribute('aria-disabled', 'false');
    }} else {{
      openLink.setAttribute('aria-disabled', 'true');
    }}

    const aq = vp.agv_5h;
    document.getElementById('agvQuotaVal').textContent = aq
      ? `${{fmtTokens(aq.total_tokens)}} · 输出 ${{fmtTokens(aq.total_output)}} · 命中 ${{fmtPct(aq.cache_hit_rate)}}`
      : '—';
    const q = vp.quota_5h;
    document.getElementById('quotaVal').textContent = q
      ? `${{fmtTokens(q.total_tokens)}} · 命中 ${{fmtPct(q.cache_hit_rate)}}`
      : '—';

    const proj = vp.project;
    const cand = vp.auto_candidate || null;
    latestCandidate = cand;
    const tl = document.getElementById('taskList');
    const candBox = document.getElementById('candBox');
    const candText = document.getElementById('candText');
    const registerBtn = document.getElementById('registerProjBtn');
    tl.innerHTML = '';
    if (proj) {{
      document.getElementById('projName').textContent = proj.name || proj.project_id;
      document.getElementById('projTag').textContent = proj.is_auto
        ? (proj.match_kind === 'antigravity_project'
          ? 'Antigravity 项目'
          : (proj.match_kind === 'auto_repo' ? '代码仓库自动命中' : '按目录匹配（未建档）'))
        : '已命中项目';
      document.getElementById('memCnt').textContent = String(proj.active_memories_count ?? 0);
      document.getElementById('taskCnt').textContent = String(proj.open_tasks_count ?? 0);
      document.getElementById('blkCnt').textContent = String(proj.blockers_count ?? 0);
      (proj.top_tasks || []).forEach(t => {{
        const li = document.createElement('li');
        li.textContent = `[${{t.status}}] ${{t.title}}`;
        tl.appendChild(li);
      }});
      if (proj.is_auto && cand && data.vaultOnline) {{
        candText.textContent = proj.match_kind === 'antigravity_project'
          ? `已同步识别 Antigravity 左侧栏项目并启用记忆注入；如需跨客户端共享或多工作流任务，可一键转为正式建档。`
          : `已按代码仓库自动命中并启用记忆注入；如需管理多路径或工作流任务，可一键转为正式建档项目。`;
        if (registerBtn) registerBtn.textContent = '转为正式建档项目（可选）';
        candBox.className = 'cand-box show';
      }} else {{
        candBox.className = 'cand-box';
      }}
    }} else {{
      document.getElementById('projName').textContent = cand
        ? `${{cand.name}}（未建档 · 轻量模式）`
        : '未匹配项目（将按当前对话摘要续接）';
      document.getElementById('projTag').textContent = '轻量模式';
      document.getElementById('memCnt').textContent = '0';
      document.getElementById('taskCnt').textContent = '0';
      document.getElementById('blkCnt').textContent = '0';
      if (cand && data.vaultOnline) {{
        candText.textContent = cand.has_history
          ? `检测到该目录已有 ${{cand.session_count || 0}} 次历史会话、${{cand.active_memories_count || 0}} 条记忆；建档后自动续接即可带入项目记忆与任务。`
          : `当前目录「${{cand.name}}」尚未在 Vault 建档；建档后即可关联项目记忆与待办。`;
        if (registerBtn) registerBtn.textContent = '一键建档当前目录以启用记忆注入';
        candBox.className = 'cand-box show';
      }} else {{
        candBox.className = 'cand-box';
      }}
    }}

    const files = Array.isArray(tx.recentFiles) ? tx.recentFiles.slice(-5).reverse() : [];
    const fb = document.getElementById('fileBlock');
    const fl = document.getElementById('fileList');
    fl.innerHTML = '';
    if (files.length > 0) {{
      fb.style.display = 'block';
      document.getElementById('fileCount').textContent = `最近 ${{files.length}} 个`;
      files.forEach(f => {{
        const li = document.createElement('li');
        li.title = f;
        li.textContent = shortPath(f);
        fl.appendChild(li);
      }});
    }} else {{
      fb.style.display = 'none';
    }}

    if (!cfgDirty) {{
      fillConfig(cfg);
    }}
  }} catch (err) {{
    lastRefreshFailed = true;
    document.getElementById('vaultBadgeText').textContent = '连接异常';
    document.getElementById('vaultBadge').className = 'conn-pill err';
    setFeedback('状态刷新失败：' + err.message, 'err');
  }}
}}

document.getElementById('saveCfgBtn').addEventListener('click', async () => {{
  const payload = {{
    enabled: document.getElementById('cfgEnabled').checked,
    coldAutoEnabled: document.getElementById('cfgColdAuto').checked,
    hotReminderEnabled: document.getElementById('cfgHotRemind').checked,
    coldIdleMinutes: Number(document.getElementById('cfgColdIdle').value || 60),
    coldMinContextK: Number(document.getElementById('cfgColdMin').value || 120),
    hotMaxContextK: Number(document.getElementById('cfgHotMax').value || 260),
    oldSessionAction: document.getElementById('cfgAction').value,
    handoffLaunchMode: (document.getElementById('cfgLaunchMode') && document.getElementById('cfgLaunchMode').value) || 'hook_inject',
  }};
  try {{
    const resp = await fetch('/api/config', {{
      method: 'POST',
      headers: headers(true),
      body: JSON.stringify(payload),
    }});
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.error || ('HTTP ' + resp.status));
    cfgDirty = false;
    fillConfig(res.config);
    setFeedback('设置已保存，立即生效。', 'ok');
    refresh();
  }} catch (err) {{
    setFeedback('保存失败：' + err.message, 'err');
  }}
}});

async function triggerManualHandoff(emptyConv) {{
  const btn = document.getElementById(emptyConv ? 'handoffEmptyBtn' : 'handoffBtn');
  const otherBtn = document.getElementById(emptyConv ? 'handoffBtn' : 'handoffEmptyBtn');
  btn.disabled = true;
  if (otherBtn) otherBtn.disabled = true;
  setFeedback(emptyConv ? '正在打包交接包并创建空新对话…' : '正在打包当前项目记忆并创建新对话…', '');
  try {{
    const effConvId = CONV_ID || resolvedConvId || '';
    const effCwd = CWD_PARAM || resolvedCwd || '';
    const body = {{
      conversationId: effConvId,
      workspacePaths: effCwd ? [effCwd] : [],
      transcriptPath: TX_PARAM,
      triggerType: 'hot_confirmed',
      emptyConversation: !!emptyConv,
    }};
    const resp = await fetch('/api/handoff', {{
      method: 'POST',
      headers: headers(true),
      body: JSON.stringify(body),
    }});
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.error || ('HTTP ' + resp.status));
    if (res.newConversationId) {{
      resolvedConvId = res.newConversationId;
    }}
    if (emptyConv) {{
      let copied = false;
      if (res.continuationPrompt && navigator.clipboard && navigator.clipboard.writeText) {{
        try {{
          await navigator.clipboard.writeText(res.continuationPrompt);
          copied = true;
        }} catch (_e) {{}}
      }}
      const msg = copied
        ? '已创建空新对话并复制交接包，切入新对话粘贴发问即可完整保留第 2 轮缓存。'
        : '已创建空新对话（剪贴板未授权，请从控制台复制交接包）。';
      setFeedback(msg, 'ok', res.newConversationId || '');
    }} else {{
      const modeLabel = res.mode === 'project_handoff'
        ? (res.projectIsAuto
          ? `已按「${{res.projectName || '当前目录'}}」目录记忆开启新对话`
          : `已带入「${{res.projectName || '项目'}}」记忆开启新对话`)
        : '已整理当前对话摘要并开启新对话';
      const suffix = res.autoInjectPending
        ? '（点开后初始为空白属正常，直接发问或回「继续」即自动注入记忆且保第 2 轮缓存）。'
        : '。';
      setFeedback(modeLabel + suffix, 'ok', res.newConversationId || '');
    }}
    refresh();
  }} catch (err) {{
    setFeedback('开新对话失败：' + err.message, 'err');
  }} finally {{
    btn.disabled = false;
    if (otherBtn) otherBtn.disabled = false;
  }}
}}

document.getElementById('handoffBtn').addEventListener('click', () => triggerManualHandoff(false));
document.getElementById('handoffEmptyBtn').addEventListener('click', () => triggerManualHandoff(true));

document.getElementById('registerProjBtn').addEventListener('click', async () => {{
  const btn = document.getElementById('registerProjBtn');
  const effCwd = (latestCandidate && latestCandidate.path) || CWD_PARAM || resolvedCwd || '';
  const effName = (latestCandidate && latestCandidate.name) || '';
  if (!effCwd) {{
    setFeedback('未检测到当前工作区路径，请在项目中心手动建档。', 'err');
    return;
  }}
  btn.disabled = true;
  try {{
    const resp = await fetch('/api/project/register', {{
      method: 'POST',
      headers: headers(true),
      body: JSON.stringify({{
        path: effCwd,
        name: effName,
        conversationId: CONV_ID || resolvedConvId || '',
      }}),
    }});
    const res = await resp.json();
    if (!resp.ok || !res.ok) throw new Error(res.error || ('HTTP ' + resp.status));
    setFeedback(`已建档项目「${{(res.project && res.project.display_name) || effName || effCwd}}」，后续续接将自动注入记忆。`, 'ok');
    refresh();
  }} catch (err) {{
    setFeedback('一键建档失败：' + err.message, 'err');
  }} finally {{
    btn.disabled = false;
  }}
}});

document.getElementById('copyConsoleBtn').addEventListener('click', async () => {{
  const target = lastVaultUrl || 'http://127.0.0.1:8791/';
  try {{
    if (navigator.clipboard && navigator.clipboard.writeText) {{
      await navigator.clipboard.writeText(target);
      setFeedback('已复制控制台地址：' + target, 'ok');
    }} else {{
      setFeedback('请在浏览器打开：' + target, '');
    }}
  }} catch {{
    setFeedback('请在浏览器打开：' + target, '');
  }}
}});

refresh();
setInterval(refresh, 10000);
</script>
</body>
</html>
"""
