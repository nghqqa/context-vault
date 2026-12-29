"""Minimal inline Chinese aux-pane HTML for Antigravity WebView (no external CDN)."""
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
  --bg: #f6f7f9;
  --card: #ffffff;
  --fg: #181a1f;
  --muted: #667085;
  --border: #e4e7ec;
  --accent: #2563eb;
  --accent-fg: #ffffff;
  --ok: #16a34a;
  --warn: #d97706;
  --danger: #dc2626;
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    --bg: #111318;
    --card: #1a1d24;
    --fg: #e6e8ec;
    --muted: #98a2b3;
    --border: #2a2f3a;
    --accent: #3b82f6;
  }}
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  padding: 12px;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  background: var(--bg);
  color: var(--fg);
  font-size: 12.5px;
  line-height: 1.45;
}}
.header {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}}
.title {{ font-weight: 600; font-size: 14px; }}
.badge {{
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 999px;
  border: 1px solid var(--border);
  color: var(--muted);
}}
.badge.ok {{ color: var(--ok); border-color: rgba(22,163,74,.35); }}
.badge.warn {{ color: var(--warn); border-color: rgba(217,119,6,.4); }}
.badge.err {{ color: var(--danger); border-color: rgba(220,38,38,.4); }}
.card {{
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 12px;
  margin-bottom: 10px;
}}
.row {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin: 4px 0;
}}
.label {{ color: var(--muted); }}
.val {{ font-weight: 600; font-variant-numeric: tabular-nums; }}
.bar {{
  height: 7px;
  border-radius: 999px;
  background: var(--border);
  overflow: hidden;
  margin: 7px 0 4px;
}}
.bar > i {{
  display: block;
  height: 100%;
  background: var(--accent);
  width: 0%;
  transition: width .2s ease;
}}
.bar > i.warn {{ background: var(--warn); }}
.bar > i.danger {{ background: var(--danger); }}
.alert {{
  margin-top: 6px;
  padding: 6px 8px;
  border-radius: 7px;
  font-size: 11.5px;
  background: rgba(220,38,38,.12);
  color: var(--danger);
  display: none;
}}
.btn {{
  width: 100%;
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--card);
  color: var(--fg);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  margin-top: 6px;
}}
.btn.primary {{
  background: var(--accent);
  color: var(--accent-fg);
  border-color: transparent;
}}
.btn:disabled {{ opacity: .55; cursor: not-allowed; }}
.task-list {{ margin: 6px 0 0; padding-left: 16px; color: var(--fg); }}
.task-list li {{ margin: 2px 0; font-size: 12px; }}
.grid {{
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 6px 8px;
  align-items: center;
}}
input[type="number"], select {{
  padding: 3px 6px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--fg);
  font-size: 12px;
}}
input[type="number"] {{
  width: 82px;
}}
select {{
  min-width: 118px;
  width: auto;
}}
.msg {{ font-size: 11.5px; color: var(--muted); margin-top: 6px; min-height: 16px; word-break: break-all; }}
</style>
</head>
<body>
<div class="header">
  <span class="title">Context Vault</span>
  <span id="vaultBadge" class="badge">检测中</span>
</div>

<div class="card">
  <div class="row"><span class="label">当前上下文</span><span id="ctxVal" class="val">—</span></div>
  <div class="bar"><i id="ctxBar"></i></div>
  <div class="row"><span class="label">实时缓存命中</span><span id="hitVal" class="val">—</span></div>
  <div class="row"><span class="label">闲置计时</span><span id="idleVal" class="val">—</span></div>
  <div id="resetAlert" class="alert">检测到缓存命中率突降（可能已触发缓存重置），建议交接换窗。</div>
</div>

<div class="card">
  <div class="row"><span class="label">5h 额度窗口</span><span id="quotaVal" class="val">—</span></div>
  <div class="row"><span class="label">关联项目</span><span id="projName" class="val">未匹配</span></div>
  <div class="row"><span class="label">记忆 / 待办 / 阻塞</span><span id="projStats" class="val">—</span></div>
  <ul id="taskList" class="task-list"></ul>
</div>

<div class="card">
  <button id="handoffBtn" class="btn primary">确认交接并开新窗</button>
  <button id="openConsoleBtn" class="btn">打开完整控制台</button>
  <div id="statusMsg" class="msg"></div>
</div>

<div class="card">
  <div class="grid">
    <span class="label">总开关</span><input id="cfgEnabled" type="checkbox">
    <span class="label">冷缓存自动交接</span><input id="cfgColdAuto" type="checkbox">
    <span class="label">热上限卡片提醒</span><input id="cfgHotRemind" type="checkbox">
    <span class="label">冷缓存闲置 (分钟)</span><input id="cfgColdIdle" type="number" min="1" max="1440">
    <span class="label">冷缓存阈值 (K)</span><input id="cfgColdMin" type="number" min="10" max="2000">
    <span class="label">热上限阈值 (K)</span><input id="cfgHotMax" type="number" min="20" max="4000">
    <span class="label">旧会话动作</span>
    <select id="cfgAction">
      <option value="archive">归档 (archive)</option>
      <option value="keep">保留 (keep)</option>
    </select>
  </div>
  <button id="saveCfgBtn" class="btn">保存配置</button>
</div>

<script>
const hostCfg = window.__ANTIGRAVITY_SIDECAR_CONFIG__ || {{}};
const rawSearch = (typeof window.__ANTIGRAVITY_SIDECAR_SEARCH__ === 'string' && window.__ANTIGRAVITY_SIDECAR_SEARCH__)
  ? window.__ANTIGRAVITY_SIDECAR_SEARCH__
  : location.search;
const params = new URLSearchParams(rawSearch);

function getParam(camel, snake) {{
  return params.get(camel) || params.get(snake) || hostCfg[camel] || hostCfg[snake] || '';
}}

const UI_TOKEN = hostCfg.token || params.get('token') || '';
const CONV_ID = getParam('conversationId', 'conversation_id');
const CWD = getParam('cwd', 'workspacePath');
const TX_PATH = getParam('transcriptPath', 'transcript_path');
let lastVaultUrl = '';

window.addEventListener('message', (ev) => {{
  const data = ev && ev.data;
  if (!data || data.type !== 'theme-change') return;
  const vars = data.vars || data.cssVars || data.tokens || data.theme;
  if (!vars || typeof vars !== 'object') return;
  const root = document.documentElement;
  for (const [k, v] of Object.entries(vars)) {{
    if (typeof v === 'string' && k.startsWith('--')) {{
      root.style.setProperty(k, v);
    }}
  }}
}});

function headers(isPost) {{
  const h = {{}};
  if (isPost) h['Content-Type'] = 'application/json';
  if (UI_TOKEN) h['X-Sidecar-Token'] = UI_TOKEN;
  return h;
}}

function fmtK(n) {{
  if (!n && n !== 0) return '—';
  if (n >= 1000000) return (n / 1000000).toFixed(2) + 'M';
  return (n >= 1000) ? (n / 1000).toFixed(1) + 'K' : String(n);
}}

function fmtPct(v) {{
  if (v === null || v === undefined) return '—';
  return (v * 100).toFixed(1) + '%';
}}

function setMsg(txt) {{
  document.getElementById('statusMsg').textContent = txt || '';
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

let cfgLoaded = false;
async function refresh() {{
  try {{
    const qs = new URLSearchParams();
    if (CWD) qs.set('cwd', CWD);
    if (CONV_ID) qs.set('conversationId', CONV_ID);
    if (TX_PATH) qs.set('transcriptPath', TX_PATH);
    const resp = await fetch('/api/state?' + qs.toString(), {{ headers: headers(false) }});
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    const data = await resp.json();
    const badge = document.getElementById('vaultBadge');
    if (data.vaultOnline) {{
      badge.textContent = 'Vault 在线';
      badge.className = 'badge ok';
    }} else {{
      badge.textContent = '离线降级';
      badge.className = 'badge warn';
    }}
    const tx = data.transcript || {{}};
    const cfg = data.config || {{}};
    const ctx = tx.contextTokens || 0;
    const hotLim = (cfg.hotMaxContextK || 260) * 1000;
    const ratio = Math.min(100, hotLim > 0 ? Math.round((ctx / hotLim) * 100) : 0);
    document.getElementById('ctxVal').textContent = fmtK(ctx) + ' / ' + (cfg.hotMaxContextK || 260) + 'K';
    const bar = document.getElementById('ctxBar');
    bar.style.width = ratio + '%';
    bar.className = ratio >= 100 ? 'danger' : (ratio >= 75 ? 'warn' : '');
    document.getElementById('hitVal').textContent = fmtPct(tx.latestCacheHitRate);
    document.getElementById('idleVal').textContent = (data.idleMinutes ?? 0).toFixed(1) + ' 分钟';
    document.getElementById('resetAlert').style.display = tx.latestCacheReset ? 'block' : 'none';

    const vp = data.vault || {{}};
    lastVaultUrl = vp.vault_url || '';
    const q = vp.quota_5h;
    document.getElementById('quotaVal').textContent = q
      ? (fmtK(q.total_tokens) + ' · 命中 ' + fmtPct(q.cache_hit_rate))
      : '—';

    const proj = vp.project;
    const tl = document.getElementById('taskList');
    tl.innerHTML = '';
    if (proj) {{
      document.getElementById('projName').textContent = proj.name || proj.project_id;
      document.getElementById('projStats').textContent =
        `${{proj.active_memories_count ?? 0}} / ${{proj.open_tasks_count ?? 0}} / ${{proj.blockers_count ?? 0}}`;
      (proj.top_tasks || []).forEach(t => {{
        const li = document.createElement('li');
        li.textContent = `[${{t.status}}] ${{t.title}}`;
        tl.appendChild(li);
      }});
    }} else {{
      document.getElementById('projName').textContent = '未匹配';
      document.getElementById('projStats').textContent = '—';
    }}
    if (!cfgLoaded) {{
      fillConfig(cfg);
      cfgLoaded = true;
    }}
  }} catch (err) {{
    const badge = document.getElementById('vaultBadge');
    badge.textContent = '连接异常';
    badge.className = 'badge err';
    setMsg('状态拉取失败: ' + err.message);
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
    setMsg('配置已保存');
    refresh();
  }} catch (err) {{
    setMsg('保存失败: ' + err.message);
  }}
}});

document.getElementById('handoffBtn').addEventListener('click', async () => {{
  const btn = document.getElementById('handoffBtn');
  btn.disabled = true;
  setMsg('正在生成交接包并创建新会话...');
  try {{
    const body = {{
      conversationId: CONV_ID,
      workspacePaths: CWD ? [CWD] : [],
      transcriptPath: TX_PATH,
      triggerType: 'hot_confirmed',
    }};
    const resp = await fetch('/api/handoff', {{
      method: 'POST',
      headers: headers(true),
      body: JSON.stringify(body),
    }});
    const res = await resp.json();
    if (!resp.ok) throw new Error(res.error || ('HTTP ' + resp.status));
    const link = res.newConversationId ? `conversation://${{res.newConversationId}}` : '';
    setMsg(`已开新窗 (${{res.mode}}) ${{link}}`);
  }} catch (err) {{
    setMsg('交接失败: ' + err.message);
  }} finally {{
    btn.disabled = false;
  }}
}});

document.getElementById('openConsoleBtn').addEventListener('click', () => {{
  if (lastVaultUrl) {{
    window.open(lastVaultUrl, '_blank');
  }} else {{
    setMsg('未检测到在线的 Context Vault 服务');
  }}
}});

refresh();
setInterval(refresh, 10000);
</script>
</body>
</html>
"""
