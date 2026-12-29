"""Self-contained, responsive Chinese aux-pane UI for Antigravity WebView (no external CDN)."""
from __future__ import annotations

import html


def render_aux_pane_html() -> str:
    """Render self-contained sidebar HTML. Never embeds ui_token or CV_SERVE_TOKEN."""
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
  --bg: #f5f6f8;
  --surface: #ffffff;
  --surface-2: #f0f2f5;
  --fg: #14171f;
  --fg-2: #3f4654;
  --muted: #6b7280;
  --border: #e5e7eb;
  --border-strong: #d1d5db;
  --brand: #e1251b;
  --cta-bg: #16181c;
  --cta-fg: #ffffff;
  --cta-hover: #272b33;
  --ok: #15803d;
  --ok-bg: rgba(22, 163, 74, .12);
  --warn: #b45309;
  --warn-bg: rgba(217, 119, 6, .13);
  --hot: #c2410c;
  --hot-bg: rgba(234, 88, 12, .13);
  --danger: #b91c1c;
  --danger-bg: rgba(220, 38, 38, .12);
  --bar-track: #e5e7eb;
  --bar-ok: #16a34a;
  --bar-warn: #d97706;
  --bar-hot: #ea580c;
  --tick: #64748b;
  --switch-off: #cbd5e1;
  --switch-on: #16181c;
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    --bg: #0f1116;
    --surface: #171a21;
    --surface-2: #1e222b;
    --fg: #f1f3f7;
    --fg-2: #c8ceda;
    --muted: #8b94a5;
    --border: #262b36;
    --border-strong: #343b4a;
    --cta-bg: #f1f3f7;
    --cta-fg: #111318;
    --cta-hover: #ffffff;
    --ok: #4ade80;
    --ok-bg: rgba(74, 222, 128, .12);
    --warn: #fbbf24;
    --warn-bg: rgba(251, 191, 36, .14);
    --hot: #fb923c;
    --hot-bg: rgba(251, 146, 60, .14);
    --danger: #f87171;
    --danger-bg: rgba(248, 113, 113, .14);
    --bar-track: #262b36;
    --bar-ok: #22c55e;
    --bar-warn: #f59e0b;
    --bar-hot: #f97316;
    --tick: #94a3b8;
    --switch-off: #343b4a;
    --switch-on: #4ade80;
  }}
}}
*, *::before, *::after {{ box-sizing: border-box; }}
html, body {{
  margin: 0;
  padding: 0;
  width: 100%;
  max-width: 100%;
  overflow-x: hidden;
  background: var(--bg);
  color: var(--fg);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  font-size: 13px;
  line-height: 1.5;
  -webkit-font-smoothing: antialiased;
}}
.shell {{
  width: 100%;
  max-width: 440px;
  margin: 0 auto;
  padding: 14px 12px 24px;
}}

/* Header */
.topbar {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 12px;
  min-width: 0;
}}
.brand {{
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}}
.brand-name {{
  font-weight: 650;
  font-size: 14px;
  letter-spacing: -0.01em;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}}
.conn-pill {{
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  font-weight: 500;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--muted);
  white-space: nowrap;
  flex-shrink: 0;
}}
.conn-pill .dot {{
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--muted);
}}
.conn-pill.ok {{ color: var(--ok); border-color: transparent; background: var(--ok-bg); }}
.conn-pill.ok .dot {{ background: var(--ok); }}
.conn-pill.warn {{ color: var(--warn); border-color: transparent; background: var(--warn-bg); }}
.conn-pill.warn .dot {{ background: var(--warn); }}
.conn-pill.err {{ color: var(--danger); border-color: transparent; background: var(--danger-bg); }}
.conn-pill.err .dot {{ background: var(--danger); }}

/* Card */
.card {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 13px 14px;
  margin-bottom: 10px;
  min-width: 0;
}}

/* Hero gauge */
.gauge-head {{
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}}
.gauge-kicker {{
  font-size: 11.5px;
  color: var(--muted);
  margin-bottom: 2px;
}}
.gauge-num {{
  font-size: 24px;
  font-weight: 700;
  letter-spacing: -0.02em;
  font-variant-numeric: tabular-nums;
  line-height: 1.15;
}}
.gauge-sub {{
  font-size: 11.5px;
  color: var(--muted);
  margin-left: 5px;
  font-weight: 500;
}}
.state-tag {{
  font-size: 11px;
  font-weight: 600;
  padding: 3px 8px;
  border-radius: 999px;
  white-space: nowrap;
  flex-shrink: 0;
}}
.state-tag.ok {{ color: var(--ok); background: var(--ok-bg); }}
.state-tag.warn {{ color: var(--warn); background: var(--warn-bg); }}
.state-tag.hot {{ color: var(--hot); background: var(--hot-bg); }}
.state-tag.cold {{ color: var(--danger); background: var(--danger-bg); }}

/* Dual-scale bar (512K window + 260K reminder tick) */
.gauge-track-wrap {{
  position: relative;
  margin: 12px 0 4px;
  padding-top: 2px;
}}
.gauge-track {{
  position: relative;
  height: 8px;
  border-radius: 999px;
  background: var(--bar-track);
  overflow: visible;
}}
.gauge-fill {{
  height: 100%;
  width: 0%;
  border-radius: 999px;
  background: var(--bar-ok);
  transition: width .25s ease, background-color .2s ease;
}}
.gauge-fill.warn {{ background: var(--bar-warn); }}
.gauge-fill.hot {{ background: var(--bar-hot); }}
.gauge-tick {{
  position: absolute;
  top: -3px;
  bottom: -3px;
  width: 2px;
  background: var(--tick);
  border-radius: 1px;
  pointer-events: none;
  left: 50.8%;
}}
.gauge-scale {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 11px;
  color: var(--muted);
  margin-top: 6px;
  gap: 8px;
  font-variant-numeric: tabular-nums;
}}
.advice {{
  margin-top: 9px;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--surface-2);
  color: var(--fg-2);
  font-size: 12px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}}
.advice.alert {{
  background: var(--danger-bg);
  color: var(--danger);
}}

/* Mini metric tiles */
.tiles {{
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  margin-top: 10px;
}}
.tile {{
  background: var(--surface-2);
  border-radius: 9px;
  padding: 8px 10px;
  min-width: 0;
}}
.tile-k {{
  font-size: 11px;
  color: var(--muted);
}}
.tile-v {{
  font-size: 15px;
  font-weight: 650;
  margin-top: 2px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}}

/* Primary Action */
.cta-btn {{
  width: 100%;
  padding: 10px 14px;
  border-radius: 10px;
  border: none;
  background: var(--cta-bg);
  color: var(--cta-fg);
  font-size: 13px;
  font-weight: 650;
  cursor: pointer;
  transition: opacity .15s ease, background-color .15s ease;
}}
.cta-btn:hover {{ background: var(--cta-hover); }}
.cta-btn:disabled {{ opacity: .5; cursor: not-allowed; }}
.cta-desc {{
  margin: 7px 0 0;
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.45;
}}
.sub-actions {{
  display: flex;
  gap: 8px;
  margin-top: 10px;
}}
.ghost-btn {{
  flex: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 7px 10px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: transparent;
  color: var(--fg);
  font-size: 12px;
  font-weight: 500;
  text-decoration: none;
  cursor: pointer;
  min-width: 0;
  white-space: nowrap;
}}
.ghost-btn:hover {{ background: var(--surface-2); }}
.ghost-btn.compact {{ flex: 0 0 auto; color: var(--muted); }}
.ghost-btn[aria-disabled="true"] {{ opacity: .48; pointer-events: none; }}
.feedback {{
  margin-top: 8px;
  font-size: 12px;
  color: var(--muted);
  overflow-wrap: anywhere;
  display: none;
}}
.feedback.show {{ display: block; }}
.feedback.ok {{ color: var(--ok); }}
.feedback.err {{ color: var(--danger); }}
.feedback a {{
  color: inherit;
  font-weight: 600;
  text-decoration: underline;
}}

/* Project & 5h summary */
.sec-title {{
  font-size: 11.5px;
  font-weight: 600;
  color: var(--muted);
  margin-bottom: 8px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}}
.proj-row {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}}
.proj-name {{
  font-size: 14px;
  font-weight: 650;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}}
.proj-chips {{
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}}
.chip {{
  font-size: 11.5px;
  padding: 3px 8px;
  border-radius: 7px;
  background: var(--surface-2);
  color: var(--fg-2);
  font-variant-numeric: tabular-nums;
}}
.chip strong {{ color: var(--fg); font-weight: 650; }}
.task-list {{
  margin: 8px 0 0;
  padding-left: 16px;
  color: var(--fg-2);
}}
.task-list li {{
  margin: 3px 0;
  font-size: 12px;
  overflow-wrap: anywhere;
}}
.quota-line {{
  margin-top: 10px;
  padding-top: 9px;
  border-top: 1px solid var(--border);
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--muted);
}}
.quota-line strong {{
  color: var(--fg);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}}

/* Collapsible settings drawer */
details.settings {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  overflow: hidden;
}}
details.settings > summary {{
  list-style: none;
  cursor: pointer;
  padding: 11px 14px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--fg-2);
  display: flex;
  align-items: center;
  justify-content: space-between;
  user-select: none;
}}
details.settings > summary::-webkit-details-marker {{ display: none; }}
details.settings > summary::after {{
  content: "▸";
  font-size: 12px;
  color: var(--muted);
  transition: transform .15s ease;
}}
details.settings[open] > summary::after {{ transform: rotate(90deg); }}
.settings-body {{
  padding: 2px 14px 14px;
  border-top: 1px solid var(--border);
}}
.set-item {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 0;
  border-bottom: 1px solid var(--border);
  min-width: 0;
}}
.set-item:last-of-type {{ border-bottom: none; }}
.set-text {{ min-width: 0; }}
.set-title {{ font-size: 12.5px; font-weight: 550; color: var(--fg); }}
.set-hint {{ font-size: 11px; color: var(--muted); margin-top: 1px; }}

/* Toggle switch */
.sw {{
  position: relative;
  display: inline-block;
  width: 36px;
  height: 20px;
  flex-shrink: 0;
}}
.sw input {{ opacity: 0; width: 0; height: 0; }}
.sw span {{
  position: absolute;
  inset: 0;
  border-radius: 999px;
  background: var(--switch-off);
  transition: background-color .18s ease;
  cursor: pointer;
}}
.sw span::before {{
  content: "";
  position: absolute;
  width: 14px;
  height: 14px;
  left: 3px;
  top: 3px;
  border-radius: 50%;
  background: #ffffff;
  transition: transform .18s ease;
}}
.sw input:checked + span {{ background: var(--switch-on); }}
.sw input:checked + span::before {{ transform: translateX(16px); }}

.num-grid {{
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin: 10px 0 12px;
}}
.num-field {{
  background: var(--surface-2);
  border-radius: 8px;
  padding: 7px 8px;
  min-width: 0;
}}
.num-field label {{
  display: block;
  font-size: 10.5px;
  color: var(--muted);
  margin-bottom: 4px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}}
.num-field input {{
  width: 100%;
  padding: 4px 6px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--fg);
  font-size: 12.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}}
select.sel {{
  padding: 5px 8px;
  border-radius: 7px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--fg);
  font-size: 12px;
  flex-shrink: 0;
}}
.save-btn {{
  width: 100%;
  padding: 8px 12px;
  border-radius: 8px;
  border: 1px solid var(--border-strong);
  background: var(--surface-2);
  color: var(--fg);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}}
.save-btn:hover {{ opacity: .9; }}
</style>
</head>
<body>
<div class="shell">
  <header class="topbar">
    <div class="brand">
      <svg width="20" height="20" viewBox="0 0 128 128" fill="none" aria-hidden="true">
        <rect x="6" y="6" width="116" height="116" rx="24" fill="#16181C" stroke="#303642" stroke-width="5"/>
        <path d="M38 26H96C99.3 26 102 28.7 102 32V43H49C46.8 43 45 44.8 45 47V81C45 83.2 46.8 85 49 85H102V96C102 99.3 99.3 102 96 102H38C31.4 102 26 96.6 26 90V38C26 31.4 31.4 26 38 26Z" fill="#FFFFFF"/>
        <rect x="58" y="54" width="44" height="20" rx="5" fill="#E1251B"/>
      </svg>
      <span class="brand-name">Context Vault</span>
    </div>
    <span id="vaultBadge" class="conn-pill"><i class="dot"></i><span id="vaultBadgeText">检测中</span></span>
  </header>

  <section class="card" aria-label="当前对话状态">
    <div class="gauge-head">
      <div>
        <div class="gauge-kicker">当前对话长度</div>
        <div><span id="ctxVal" class="gauge-num">—</span><span id="ctxPct" class="gauge-sub"></span></div>
      </div>
      <span id="stateTag" class="state-tag ok">状态轻松</span>
    </div>

    <div class="gauge-track-wrap">
      <div class="gauge-track">
        <div id="ctxBar" class="gauge-fill"></div>
        <div id="ctxTick" class="gauge-tick" title="建议换新对话提醒线"></div>
      </div>
      <div class="gauge-scale">
        <span id="scaleStart">0</span>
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
    </div>
  </section>

  <section class="card" aria-label="交接与控制台操作">
    <button id="handoffBtn" class="cta-btn" type="button">带着进度开新对话</button>
    <p class="cta-desc">把当前项目的记忆、待办和刚才的进展打包带进一个干净的新对话，旧对话会自动收进归档（不会删除）。</p>
    <div class="sub-actions">
      <a id="openConsoleLink" class="ghost-btn" href="http://127.0.0.1:8791/" target="_blank" rel="noopener noreferrer" aria-disabled="true">打开完整控制台 ↗</a>
      <button id="copyConsoleBtn" class="ghost-btn compact" type="button">复制地址</button>
    </div>
    <div id="statusMsg" class="feedback"></div>
  </section>

  <section class="card" aria-label="关联项目与用量">
    <div class="sec-title">
      <span>当前关联项目</span>
      <span id="projTag">自动匹配</span>
    </div>
    <div class="proj-row">
      <span id="projName" class="proj-name">未匹配项目</span>
    </div>
    <div class="proj-chips">
      <span class="chip">已记住 <strong id="memCnt">0</strong> 条</span>
      <span class="chip">待办 <strong id="taskCnt">0</strong> 项</span>
      <span class="chip">阻塞 <strong id="blkCnt">0</strong> 项</span>
    </div>
    <ul id="taskList" class="task-list"></ul>
    <div class="quota-line">
      <span>近 5 小时总用量</span>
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
          <option value="archive">自动归档</option>
          <option value="keep">留在列表</option>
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
let lastVaultUrl = '';

window.addEventListener('message', (ev) => {{
  const data = ev && ev.data;
  if (!data || data.type !== 'theme-change') return;
  const vars = data.variables || data.cssVars || (data.payload && data.payload.cssVariables) || data.theme || {{}};
  if (vars && typeof vars === 'object') {{
    for (const [k, v] of Object.entries(vars)) {{
      if (typeof k === 'string' && k.startsWith('--') && typeof v === 'string') {{
        document.documentElement.style.setProperty(k, v);
      }}
    }}
  }}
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

function fillConfig(cfg) {{
  if (!cfg) return;
  document.getElementById('cfgEnabled').checked = !!cfg.enabled;
  document.getElementById('cfgColdAuto').checked = !!cfg.coldAutoEnabled;
  document.getElementById('cfgHotRemind').checked = !!cfg.hotReminderEnabled;
  document.getElementById('cfgColdIdle').value = cfg.coldIdleMinutes ?? 45;
  document.getElementById('cfgColdMin').value = cfg.coldMinContextK ?? 100;
  document.getElementById('cfgHotMax').value = cfg.hotMaxContextK ?? 260;
  document.getElementById('cfgAction').value = (cfg.oldSessionAction === 'keep') ? 'keep' : 'archive';
}}

function chooseWindowMax(ctx, hotLim) {{
  if (ctx > 512000 || hotLim > 480000) return 1024000;
  return 512000;
}}

let cfgLoaded = false;
async function refresh() {{
  try {{
    const qs = new URLSearchParams();
    if (CONV_ID) qs.set('conversationId', CONV_ID);
    if (CWD_PARAM) qs.set('cwd', CWD_PARAM);
    if (TX_PARAM) qs.set('transcriptPath', TX_PARAM);
    const resp = await fetch('/api/state?' + qs.toString(), {{ headers: headers(false) }});
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    const data = await resp.json();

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
    const ctx = Number(tx.contextTokens || 0);
    const hotK = Number(cfg.hotMaxContextK || 260);
    const coldMinK = Number(cfg.coldMinContextK || 100);
    const coldIdleM = Number(cfg.coldIdleMinutes || 45);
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
      adv.textContent = `已超过 ${{coldIdleM}} 分钟未对话，缓存大概率已过期；下次发消息将自动带进度换新对话以省额度。`;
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
        : '等待当前对话产生首轮回复后显示实时状态。';
    }}

    document.getElementById('hitVal').textContent = fmtPct(tx.latestCacheHitRate);
    document.getElementById('idleVal').textContent = idleMin < 1 ? '刚刚' : (idleMin.toFixed(1) + ' 分钟');

    const vp = data.vault || {{}};
    lastVaultUrl = vp.vault_url || (data.vaultOnline ? 'http://127.0.0.1:8791/' : '');
    const openLink = document.getElementById('openConsoleLink');
    if (lastVaultUrl) {{
      openLink.href = lastVaultUrl;
      openLink.setAttribute('aria-disabled', 'false');
    }} else {{
      openLink.setAttribute('aria-disabled', 'true');
    }}

    const q = vp.quota_5h;
    document.getElementById('quotaVal').textContent = q
      ? `${{fmtTokens(q.total_tokens)}} · 命中 ${{fmtPct(q.cache_hit_rate)}}`
      : '—';

    const proj = vp.project;
    const tl = document.getElementById('taskList');
    tl.innerHTML = '';
    if (proj) {{
      document.getElementById('projName').textContent = proj.name || proj.project_id;
      document.getElementById('projTag').textContent = '已关联';
      document.getElementById('memCnt').textContent = String(proj.active_memories_count ?? 0);
      document.getElementById('taskCnt').textContent = String(proj.open_tasks_count ?? 0);
      document.getElementById('blkCnt').textContent = String(proj.blockers_count ?? 0);
      (proj.top_tasks || []).forEach(t => {{
        const li = document.createElement('li');
        li.textContent = `[${{t.status}}] ${{t.title}}`;
        tl.appendChild(li);
      }});
    }} else {{
      document.getElementById('projName').textContent = '未匹配项目（将按当前对话摘要续接）';
      document.getElementById('projTag').textContent = '轻量模式';
      document.getElementById('memCnt').textContent = '0';
      document.getElementById('taskCnt').textContent = '0';
      document.getElementById('blkCnt').textContent = '0';
    }}
    if (!cfgLoaded) {{
      fillConfig(cfg);
      cfgLoaded = true;
    }}
  }} catch (err) {{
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
    coldIdleMinutes: Number(document.getElementById('cfgColdIdle').value || 45),
    coldMinContextK: Number(document.getElementById('cfgColdMin').value || 100),
    hotMaxContextK: Number(document.getElementById('cfgHotMax').value || 260),
    oldSessionAction: document.getElementById('cfgAction').value,
  }};
  try {{
    const resp = await fetch('/api/config', {{
      method: 'POST',
      headers: headers(true),
      body: JSON.stringify(payload),
    }});
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.error || ('HTTP ' + resp.status));
    fillConfig(res.config);
    setFeedback('设置已保存，立即生效。', 'ok');
    refresh();
  }} catch (err) {{
    setFeedback('保存失败：' + err.message, 'err');
  }}
}});

document.getElementById('handoffBtn').addEventListener('click', async () => {{
  const btn = document.getElementById('handoffBtn');
  btn.disabled = true;
  setFeedback('正在打包当前项目记忆并创建新对话…', '');
  try {{
    const body = {{
      conversationId: CONV_ID,
      workspacePaths: CWD_PARAM ? [CWD_PARAM] : [],
      transcriptPath: TX_PARAM,
      triggerType: 'hot_confirmed',
    }};
    const resp = await fetch('/api/handoff', {{
      method: 'POST',
      headers: headers(true),
      body: JSON.stringify(body),
    }});
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.error || ('HTTP ' + resp.status));
    const modeLabel = res.mode === 'project_handoff'
      ? `已带入「${{res.projectName || '项目'}}」记忆开启新对话`
      : '已整理当前对话摘要并开启新对话';
    setFeedback(modeLabel + '。', 'ok', res.newConversationId || '');
  }} catch (err) {{
    setFeedback('开新对话失败：' + err.message, 'err');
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
