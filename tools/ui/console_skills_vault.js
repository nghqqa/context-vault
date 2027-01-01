/* ================= Vault Skill 资产库: 多端矩阵、漂移对比、预算红线与体检审计 ================= */
let skView="matrix",skmData=null,skmBudget=null,skmFilter="all",skmSelected=new Set();
let skmUsage=null,skmUsageStale=false,skmAuditDays=30,skmAuditSlash=false,skmZombieSel=new Set(),skmPendingKeys=new Set(),_skmAuditTimer=null;
const skmSeq=seqGuard(),skmAuditSeq=seqGuard();
const SKM_ORDER=["zcode","claude","codex","antigravity","gemini","cursor","dsh"];
const SKM_LABEL={zcode:"ZCode",claude:"Claude",codex:"Codex",antigravity:"AGY",gemini:"Gemini",cursor:"Cursor",dsh:"DSH"};
const SKM_TITLE={zcode:"ZCode",claude:"Claude Code",codex:"Codex",antigravity:"Antigravity",gemini:"Gemini CLI",cursor:"Cursor",dsh:"DeepSeek Harness"};

function stopSkmAuditPoll(){
  if(_skmAuditTimer!==null){clearTimeout(_skmAuditTimer);_skmAuditTimer=null;}
}
function _skmCanPollAudit(){
  if(typeof curTab!=="undefined"&&curTab!=="mig")return false;
  if(typeof migMode!=="undefined"&&migMode!=="skills")return false;
  return skView==="audit";
}
if(typeof window!=="undefined"&&window.addEventListener){
  window.addEventListener("beforeunload",stopSkmAuditPoll);
}
function onEnterSkillsTab(){
  setSkTab(skView||"matrix");
}
function setSkTab(tab){
  skView=(tab==="audit"||tab==="migrate")?tab:"matrix";
  if(skView!=="audit")stopSkmAuditPoll();
  ["matrix","audit","migrate"].forEach(k=>{
    const b=$("#sk-tab-"+k),p=$("#sk-pane-"+k);
    if(b){b.classList.toggle("on",skView===k);b.setAttribute("aria-selected",skView===k?"true":"false");}
    if(p)p.hidden=(skView!==k);
  });
  const _tl=$("#sk-tab-matrix");if(_tl)syncTablistOf(_tl);
  if(skView==="migrate"){
    if(!skData&&typeof loadSkills==="function")loadSkills({refresh:true});
  }else if(!skmData||!skmBudget){
    loadSkillVault();
    if(skView==="audit")loadSkmUsage({soft:!!skmUsage&&!skmUsageStale});
  }else if(skView==="audit"){
    renderSkmAudit();
    loadSkmUsage({soft:!!skmUsage&&!skmUsageStale});
  }
}
async function loadSkillVault(opts){
  const o=opts||{};
  const bEl=$("#skm-budget-bar"),mEl=$("#skm-matrix-wrap"),aEl=$("#skm-audit-body");
  if(o.soft&&skmData){
    if(mEl)mEl.style.opacity="0.65";
  }else{
    if(bEl&&!skmBudget)bEl.innerHTML='<div class="skel" style="width:100%;height:56px"></div>';
    if(mEl&&!skmData)mEl.innerHTML='<div style="padding:12px"><div class="skel" style="width:65%"></div><div class="skel" style="width:85%"></div></div>';
  }
  const rq=o.refresh?"?refresh=1":"";
  try{
    const pair=await skmSeq(()=>Promise.all([api("/skills/library"+rq),api("/skills/budget"+rq)]));
    if(mEl)mEl.style.opacity="";
    skmData=pair[0]||{};
    skmBudget=pair[1]||{};
    const valid=new Set(((skmData&&skmData.rows)||[]).map(r=>r.slug));
    skmSelected=new Set([...skmSelected].filter(s=>valid.has(s)));
    renderSkmBudgets();
    renderSkmMatrix();
    renderSkmAudit();
  }catch(e){
    if(mEl)mEl.style.opacity="";
    if(e&&e.stale)return;
    const html=errEmpty("Skill 资产库加载失败："+e.message,"loadSkillVault({refresh:true})");
    if(mEl)mEl.innerHTML=html;
    if(aEl)aEl.innerHTML=html;
  }
}
function _skmBudgetBarCls(level){
  return level==="over"?"hot":(level==="warn"?"warn":"");
}
function _skmFmtMetric(val,unit){
  return unit==="chars"?(num(val)+" chars"):(num(val)+" tok");
}
function renderSkmBudgets(){
  const box=$("#skm-budget-bar");if(!box)return;
  const list=(skmBudget&&skmBudget.harnesses)||(skmData&&skmData.harnesses)||[];
  const byAg={};list.forEach(h=>{byAg[h.agent]=h;});
  const ordered=SKM_ORDER.map(a=>byAg[a]).filter(Boolean);
  if(!ordered.length){box.innerHTML='<div class="hint">暂无 Harness 预算数据</div>';return;}
  box.innerHTML=ordered.map(h=>{
    const b=h.budget||{};
    const pct=Math.min(100,Math.max(0,Number(b.pct)||0));
    const lv=b.level||"ok";
    const lvCls=lv==="over"?"err":(lv==="warn"?"warn":"ok");
    const lvTxt=lv==="over"?"超红线":(lv==="warn"?"预警":"正常");
    const conn=h.mcp_connected?'MCP':'仅本地';
    const warnNote=b.warning_msg?('<div class="skm-bwarn '+lvCls+'" style="display:flex;align-items:flex-start;gap:4px">'+WARN+'<span>'+esc(b.warning_msg)+'</span></div>'):"";
    return '<div class="skm-bcard'+(lv!=="ok"?" "+lv:"")+'">'+
      '<div class="skm-btop"><span class="skm-bname" title="'+esc(SKM_TITLE[h.agent]||h.agent)+'">'+esc(SKM_TITLE[h.agent]||h.agent)+'</span>'+
      '<span class="pill '+lvCls+'" style="margin-left:auto">'+lvTxt+'</span></div>'+
      '<div class="skm-bval"><span class="mono">'+esc(_skmFmtMetric(b.value||0,b.unit))+'</span>'+
      '<span class="hint mono">/ '+esc(_skmFmtMetric(b.limit||0,b.unit))+' ('+esc(String(b.pct||0))+'%)</span></div>'+
      '<div class="winbar '+_skmBudgetBarCls(lv)+'" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+Math.round(pct)+'" aria-label="'+esc((SKM_TITLE[h.agent]||h.agent)+" 预算占比 "+pct+"%")+'"><i style="width:'+pct+'%"></i></div>'+
      '<div class="skm-bmeta">'+conn+' · 已装 '+num(h.installed_count||0)+(h.shared_count?(' (+'+num(h.shared_count)+'共享)'):"")+' · 启用 '+num(h.enabled_count||0)+
      ' · 漂移 '+num(h.drift_count||0)+(h.symlink_count?(' · 软链 '+num(h.symlink_count)):"")+'</div>'+
      warnNote+'</div>';
  }).join("");
}
function setSkmFilter(f){
  skmFilter=f||"all";
  $$("#skm-filters .pill-btn").forEach(b=>b.classList.toggle("on",b.dataset.f===skmFilter));
  renderSkmMatrix();
}
function skmVisibleRows(){
  const rows=(skmData&&skmData.rows)||[];
  const q=(($("#skm-q")&&$("#skm-q").value)||"").trim().toLowerCase();
  return rows.filter(r=>{
    if(skmFilter==="drift"&&!r.has_drift&&r.external_status!=="origin_ahead")return false;
    if(skmFilter==="unmanaged"&&r.status!=="unmanaged"&&!(r.unmanaged_agents&&r.unmanaged_agents.length))return false;
    if(skmFilter==="symlink"&&!r.has_symlink)return false;
    if(skmFilter==="archived"&&r.status!=="archived")return false;
    if(skmFilter==="all"&&r.status==="archived")return false;
    if(!q)return true;
    return (r.slug||"").toLowerCase().includes(q)||(r.raw_name||"").toLowerCase().includes(q)||(r.description||"").toLowerCase().includes(q);
  });
}
function skmToggleRow(slug,checked){
  if(checked)skmSelected.add(slug);else skmSelected.delete(slug);
  _skmUpdateSelCount();
}
function skmSelectVisible(checked){
  skmVisibleRows().forEach(r=>{if(checked)skmSelected.add(r.slug);else skmSelected.delete(r.slug);});
  renderSkmMatrix();
}
function _skmUpdateSelCount(){
  const el=$("#skm-sel-cnt");
  if(el)el.textContent="已选 "+num(skmSelected.size);
}
function _skmUpdatePendingBar(){
  const btn=$("#skm-sync-btn"),bar=$("#skm-pending-bar");
  const rows=(skmData&&skmData.rows)||[];
  let missingCnt=0;
  rows.forEach(r=>{SKM_ORDER.forEach(a=>{if(r.cells&&r.cells[a]&&r.cells[a].state==="missing")missingCnt++;});});
  const totalPend=skmPendingKeys.size||missingCnt;
  if(btn)btn.textContent=totalPend?("执行同步 ("+num(totalPend)+")"):"执行同步";
  if(bar){
    if(skmPendingKeys.size>0||missingCnt>0){
      bar.hidden=false;
      const parts=[];
      if(skmPendingKeys.size>0)parts.push("本次已调整 "+num(skmPendingKeys.size)+" 项启用清单开关");
      if(missingCnt>0)parts.push("发现 "+num(missingCnt)+" 个实盘缺失副本");
      bar.innerHTML='<span>'+parts.join(" · ")+'，尚未写入各端目录。</span>'+
        '<span style="display:inline-flex;gap:6px"><button type="button" class="btn sm" onclick="skmSync(false)">预演差异</button>'+
        (skmPendingKeys.size>0?'<button type="button" class="btn sm" onclick="skmPendingKeys.clear();_skmUpdatePendingBar()">忽略提醒</button>':"")+'</span>';
    }else{bar.hidden=true;bar.innerHTML="";}
  }
}
function _skmCellHtml(r,ag){
  const c=(r.cells&&r.cells[ag])||{state:"off"};
  const st=c.state||"off";
  const linkMark=c.is_link?'<span class="skm-link" aria-hidden="true" title="检测到软链/目录联接，Go/Rust 扫描器可能静默跳过">⛓</span>':"";
  let lbl="·",cls="off",stDesc="未启用",actDesc="在启用清单中启用";
  if(st==="synced"){lbl="✓";cls="synced";stDesc="已与 Vault 一致";actDesc="在启用清单中停用";}
  else if(st==="drift"){
    const dm={disk_ahead:"Δ↑",vault_ahead:"Δ↓",diverged:"Δ≠"};
    const dd={disk_ahead:"磁盘较新",vault_ahead:"Vault 较新",diverged:"双方分歧"};
    lbl=dm[c.drift_dir]||"Δ";cls="drift";
    stDesc="版本漂移（"+(dd[c.drift_dir]||"双方分歧")+"）";actDesc="查看差异对比抽屉";
  }else if(st==="missing"){lbl="!";cls="missing";stDesc="已启用但实盘缺失";actDesc="在启用清单中停用或点击同步补齐";}
  else if(st==="unmanaged"){lbl="+";cls="unmanaged";stDesc="实盘存在但未纳管";actDesc="纳管并启用";}
  else if(st==="shared"){lbl="◎";cls="shared";stDesc="由 ~/.agents/skills 全局共享层自动加载";actDesc="查看说明（无需重复拷贝）";}
  const dupTxt=(c.via_shared&&st!=="shared"&&st!=="off")?" · 全局共享层已有同名技能（注意避免重复加载）":"";
  const linkTxt=c.is_link?" · 检测到软链/目录联接":"";
  const tip=stDesc+dupTxt+linkTxt+" · 点击"+actDesc;
  const aria=(r.slug||"")+" @ "+(SKM_TITLE[ag]||ag)+"："+tip;
  return '<td><button type="button" class="skm-cell '+cls+'" aria-label="'+esc(aria)+'" title="'+esc(tip)+'" data-slug="'+esc(r.slug)+'" data-ag="'+esc(ag)+'" data-st="'+esc(st)+'" onclick="skmCellAction(this.dataset.slug,this.dataset.ag,this.dataset.st)"><span aria-hidden="true">'+lbl+'</span>'+linkMark+'</button></td>';
}
function renderSkmMatrix(){
  const wrap=$("#skm-matrix-wrap");if(!wrap)return;
  const c=(skmData&&skmData.counts)||{};
  const sm=$("#skm-summary");
  if(sm)sm.textContent="活跃 "+num(c.active||0)+" · 未纳管 "+num(c.unmanaged||0)+
    " · 漂移 "+num(c.drift||0)+" · 软链 "+num(c.symlinks||0)+" · 归档 "+num(c.archived||0);
  const fCnt={all:(c.active||0)+(c.unmanaged||0),drift:(c.drift||0)+(c.external_ahead||0),
    unmanaged:c.unmanaged||0,symlink:c.symlinks||0,archived:c.archived||0};
  $$("#skm-filters .pill-btn").forEach(b=>{
    const f=b.dataset.f;
    const base=b.dataset.lbl||b.textContent;
    if(f&&fCnt[f]!=null)b.textContent=base+" ("+num(fCnt[f])+")";
  });
  _skmUpdateSelCount();
  _skmUpdatePendingBar();
  const vis=skmVisibleRows();
  if(!vis.length){
    wrap.innerHTML='<div class="empty"><span>当前筛选条件下没有 Skill 资产</span>'+
      (c.total?'':'<button type="button" class="btn sm primary" onclick="skmAdoptAll(false)">预演从各端纳管</button>')+'</div>';
    return;
  }
  const head='<tr><th style="width:32px"><input type="checkbox" aria-label="全选当前列表" onclick="skmSelectVisible(this.checked)"></th>'+
    '<th>Skill 资产</th>'+SKM_ORDER.map(a=>'<th class="skm-hcol">'+esc(SKM_LABEL[a]||a)+'</th>').join("")+
    '<th style="width:142px;text-align:right">操作</th></tr>';
  const body=vis.map(r=>{
    const ck=skmSelected.has(r.slug)?" checked":"";
    const stPill=r.status==="archived"?'<span class="pill muted">已归档</span>'
      :(r.status==="unmanaged"?'<span class="pill warn">未纳管</span>':"");
    const extPill=r.external_status==="origin_ahead"?'<span class="pill warn">外部更新↑</span>'
      :((r.origin&&r.origin.type==="external")?'<span class="chip">外部源</span>':"");
    const sharedPill=r.shared_global?'<span class="chip" title="'+esc(r.shared_path||"~/.agents/skills")+'">共享层</span>':"";
    const driftCell=SKM_ORDER.find(a=>r.cells&&r.cells[a]&&r.cells[a].state==="drift");
    const acts=[];
    if(r.in_vault){
      const tgt=driftCell||(r.external_status==="origin_ahead"?"origin":"");
      acts.push('<button type="button" class="btn xs'+(driftCell?" warn":"")+'" data-slug="'+esc(r.slug)+'" data-tgt="'+esc(tgt)+'" onclick="skmInspect(this.dataset.slug,this.dataset.tgt)">'+(driftCell?"Diff":"预览")+'</button>');
    }
    if(r.external_status==="origin_ahead"||driftCell){
      const pullFrom=r.external_status==="origin_ahead"?"origin":"auto";
      acts.push('<button type="button" class="btn xs" data-slug="'+esc(r.slug)+'" data-from="'+esc(pullFrom)+'" onclick="skmPull([this.dataset.slug],this.dataset.from,false)">回拉</button>');
    }
    if(r.status==="archived"){
      acts.push('<button type="button" class="btn xs ok" data-slug="'+esc(r.slug)+'" onclick="skmRestore([this.dataset.slug])">恢复</button>');
    }else{
      acts.push('<button type="button" class="btn xs" data-slug="'+esc(r.slug)+'" onclick="skmArchive([this.dataset.slug])">归档</button>');
    }
    return '<tr><td><input type="checkbox"'+ck+' aria-label="选择 '+esc(r.slug)+'" data-slug="'+esc(r.slug)+'" onchange="skmToggleRow(this.dataset.slug,this.checked)"></td>'+
      '<td><div class="skm-name-row"><span class="sk-slug">'+esc(r.slug)+'</span>'+stPill+extPill+sharedPill+
      '<span class="sk-tok">~'+num(r.prompt_tokens||0)+' tok · '+num(r.prompt_chars||0)+' ch</span></div>'+
      '<div class="skm-desc">'+esc(r.description||"")+'</div></td>'+
      SKM_ORDER.map(a=>_skmCellHtml(r,a)).join("")+
      '<td class="skm-acts">'+acts.join("")+'</td></tr>';
  }).join("");
  wrap.innerHTML='<div class="tbl-wrap skm-tbl-wrap"><table class="skm-matrix"><thead>'+head+'</thead><tbody>'+body+'</tbody></table></div>';
}
async function skmCellAction(slug,ag,state){
  const row=((skmData&&skmData.rows)||[]).find(r=>r.slug===slug);
  if(!row)return;
  if(state==="shared"){
    return toast("「"+slug+"」已由 ~/.agents/skills 全局共享层自动加载到 "+(SKM_TITLE[ag]||ag)+"，无需重复拷贝");
  }
  if(state==="drift"){return skmInspect(slug,ag);}
  if(state==="unmanaged"){
    if(row.in_vault&&row.status!=="archived"){return skmToggleManifest(slug,ag,true);}
    if(!await askConfirm("将「"+slug+"」从 "+ag+" 只读纳管入库到 Vault 中央库并标记启用？","纳管 Skill","纳管并入库",{tone:"primary"}))return;
    return skmAdoptAll(true,{source:ag,selected:[slug]});
  }
  if(state==="synced"||state==="missing"){
    return skmToggleManifest(slug,ag,false);
  }
  if(!row.in_vault)return toast("该 Skill 尚未入库，请先执行「从各端纳管」",1);
  if(row.status==="archived")return toast("该 Skill 已归档，请先恢复后再启用",1);
  return skmToggleManifest(slug,ag,true);
}
async function skmToggleManifest(slug,ag,enabled){
  try{
    await api("/skills/manifest/toggle",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({slug:slug,harness:ag,enabled:!!enabled})});
    skmPendingKeys.add(slug+"@"+ag);
    _skmUpdatePendingBar();
    toast((enabled?"已在启用清单中启用 ":"已在启用清单中停用 ")+slug+" @ "+ag+"（点击「执行同步」应用到磁盘）");
    await loadSkillVault({soft:true});
  }catch(e){toast("切换失败："+e.message,1);}
}
function _skmShowResult(title,metaLine,items,err,retryFn){
  const el=$("#skm-result");if(!el)return;
  if(err){el.innerHTML='<div class="result-card err"><div class="rt">'+ERRIC+esc(title)+'</div><div class="hint">'+esc(err)+'</div>'+
    (retryFn?'<div style="margin-top:8px"><button type="button" class="btn sm" onclick="'+retryFn+'">重试</button></div>':"")+'</div>';return;}
  const rows=(items||[]).slice(0,40).map(it=>
    '<div class="sk-res-row"><span class="pill">'+esc(it.action||"-")+'</span>'+
    '<span class="mono">'+esc((it.harness?it.harness+": ":"")+(it.slug||""))+'</span>'+
    (it.drift_dir?'<span class="hint">'+esc(it.drift_dir)+'</span>':"")+'</div>'
  ).join("");
  el.innerHTML='<div class="result-card"><div class="rt">'+GOOD+esc(title)+'</div>'+
    '<div class="hint">'+esc(metaLine)+'</div>'+
    (rows?'<div class="sk-res-tbl">'+rows+'</div>':"")+'</div>';
}
async function skmAdoptAll(apply,opts){
  const o=opts||{};
  if(apply&&!o.selected&&!await askConfirm("将扫描各端未入库 Skill 并原样复制入 Vault 中央库（源目录严格只读）。确认执行？","纳管入库","确认纳管",{tone:"primary"}))return;
  await withBusy("#skm-sync-btn","",async()=>{
    try{
      const r=await api("/skills/adopt",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({source:o.source||"all",selected:o.selected||null,overwrite:false,enable_source:true,apply:!!apply})});
      const c=r.counts||{};
      _skmShowResult(r.applied?"已完成纳管入库":"纳管预演报告（dry-run）",
        "选中 "+num(c.selected)+" · 入库 "+num(c.adopted)+" · 已一致 "+num(c.identical)+" · 冲突跳过 "+num(c.skipped_conflict),r.items);
      toast(r.applied?("入库 "+num(c.adopted)+" 个 Skill"):("预演：待入库 "+num(c.adopted)+" 个 Skill"));
      if(r.applied)await loadSkillVault({refresh:true});
    }catch(e){_skmShowResult("纳管失败","",null,e.message,"skmAdoptAll("+(apply?"true":"false")+")");toast("纳管失败："+e.message,1);}
  });
}
async function skmImportLegacy(apply){
  if(apply&&!await askConfirm("兼容导入本机 ~/.agents/skills_manifest.json 与 skills_store 到 Vault 中央库（原 .agents 目录严格只读）。确认导入？","导入 .agents 资产","确认导入",{tone:"primary"}))return;
  await withBusy("#skm-sync-btn","",async()=>{
    try{
      const r=await api("/skills/import_legacy",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({overwrite:false,apply:!!apply})});
      const c=r.counts||{};
      const skipNote=(r.skipped_harnesses||[]).length?(" · 跳过端 "+r.skipped_harnesses.map(s=>s.name).join("/")):"";
      _skmShowResult(r.applied?"已导入 .agents 资产":"导入 .agents 预演（dry-run）",
        "发现 "+num(c.found)+" · 入库 "+num(c.imported)+" · 已一致 "+num(c.identical)+" · 冲突跳过 "+num(c.skipped_conflict)+skipNote,r.items);
      toast(r.applied?("已导入 "+num(c.imported)+" 项"):("预演发现 "+num(c.found)+" 项"));
      if(r.applied)await loadSkillVault({refresh:true});
    }catch(e){_skmShowResult("导入 .agents 失败","",null,e.message,"skmImportLegacy("+(apply?"true":"false")+")");toast("导入失败："+e.message,1);}
  });
}
async function skmSync(apply,opts){
  const o=opts||{};
  const sel=o.selected||(skmSelected.size?[...skmSelected]:null);
  const tgtLbl=o.harness&&o.harness!=="all"?(" "+o.harness+" "):"所选工具";
  const isOv=(o.conflict==="overwrite");
  if(apply){
    const msg=isOv
      ?("将根据当前启用清单更新"+tgtLbl+"的技能目录，并用中央库版本覆盖存在差异的现有内容。\n\n已有内容在覆盖前会先备份（仅含 SKILL.md 的目录）；如遇到符号链接，会解除链接并改为普通目录复制。")
      :("将根据当前启用清单更新"+tgtLbl+"的技能目录。\n\n默认跳过存在差异的已有目录；如遇到符号链接或目录联接，会先备份（含 SKILL.md 时）再解除链接并改为普通目录复制。");
    if(!await askConfirm(msg,isOv?"确认覆盖同步技能？":"确认同步技能？",isOv?"确认覆盖同步":"确认同步",{tone:isOv?"danger":"primary"}))return;
  }
  await withBusy("#skm-sync-btn",apply?"同步中…":"预演中…",async()=>{
    try{
      const r=await api("/skills/sync",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({harness:o.harness||"all",selected:sel,conflict:o.conflict||"skip",normalize:true,prune:!!o.prune,prune_disabled:o.prune_disabled!==false,apply:!!apply})});
      const c=r.counts||{};
      _skmShowResult(r.applied?"已完成同步对齐":"同步预演报告（dry-run）",
        "同步 "+num(c.synced)+"（软链转真实 "+num(c.replaced_link)+" / 覆盖 "+num(c.overwritten)+"）· 一致跳过 "+num(c.skipped_identical)+" · 冲突跳过 "+num(c.skipped_conflict)+" · 清理 "+num(c.pruned),r.items);
      toast(r.applied?("同步 "+num(c.synced)+" 项，清理 "+num(c.pruned)+" 项"):("预演：待同步 "+num(c.synced)+" 项，待清理 "+num(c.pruned)+" 项"));
      if(r.applied){skmPendingKeys.clear();if(typeof skBackups!=="undefined")skBackups=null;await loadSkillVault({refresh:true});}
    }catch(e){_skmShowResult("同步失败","",null,e.message,"skmSync("+(apply?"true":"false")+")");toast("同步失败："+e.message,1);}
  });
  _skmUpdatePendingBar();
}
async function skmPull(slugs,fromSource,apply){
  if(apply&&!await askConfirm("将从 "+(fromSource||"auto")+" 反向回拉「"+slugs.join(", ")+"」更新 Vault 中央库（旧 store 副本会自动备份）。确认回拉？","反向回拉到 Vault","确认回拉"))return;
  await withBusy("#skm-sync-btn","",async()=>{
    try{
      const r=await api("/skills/pull",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({slugs:slugs,from_source:fromSource||"auto",apply:!!apply})});
      const c=r.counts||{};
      _skmShowResult(r.applied?"已完成反向回拉":"回拉预演报告（dry-run）",
        "选中 "+num(c.selected)+" · 回拉 "+num(c.pulled)+" · 已一致 "+num(c.identical)+" · 分歧跳过 "+num(c.skipped_ambiguous)+" · 缺失 "+num(c.missing),r.items);
      toast(r.applied?("回拉 "+num(c.pulled)+" 项"):("预演：待回拉 "+num(c.pulled)+" 项，点击按钮或抽屉可实写"));
      if(r.applied){closeSkillDrawer();await loadSkillVault({refresh:true});}
    }catch(e){_skmShowResult("回拉失败","",null,e.message,"");toast("回拉失败："+e.message,1);}
  });
}
async function skmArchive(slugs){
  const list=(slugs&&slugs.length)?slugs:[...skmSelected];
  if(!list.length)return toast("请先勾选要归档的 Skill",1);
  if(!await askConfirm("确认归档「"+list.join(", ")+"」？\n\n将先备份再移出各端活跃目录；Vault store 本体永久保留（未入库项会自动先入库），随时可恢复。","归档停用 Skill","备份并归档"))return;
  await withBusy("#skm-z-arch-btn","归档中…",async()=>{
    try{
      const r=await api("/skills/archive",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({slugs:list,reason:"manual",apply:true})});
      const c=r.counts||{};
      _skmShowResult("已归档停用",
        "归档 "+num(c.archived)+" · 移出活跃副本 "+num(c.removed_copies)+" · 自动入库保底 "+num(c.auto_adopted||0)+" · Vault 保留 "+num(c.kept_in_vault),r.items);
      toast("已归档 "+num(c.archived)+" 项（Vault 本体已保留）");
      list.forEach(s=>{skmSelected.delete(s);skmZombieSel.delete(s);});
      if(typeof skBackups!=="undefined")skBackups=null;
      await loadSkillVault({refresh:true});
      if(skView==="audit")await loadSkmUsage({soft:true});
    }catch(e){_skmShowResult("归档失败","",null,e.message,"");toast("归档失败："+e.message,1);}
  });
}
async function skmRestore(slugs){
  if(!await askConfirm("确认恢复「"+slugs.join(", ")+"」并同步回归档前的端？","恢复归档 Skill","确认恢复",{tone:"primary"}))return;
  await withBusy("#skm-sync-btn","",async()=>{
    try{
      const r=await api("/skills/restore",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({slugs:slugs,sync_files:true,apply:true})});
      _skmShowResult("已恢复归档 Skill","恢复 "+num((r.items||[]).length)+" 项并触发对齐同步",r.items);
      toast("已恢复 "+num((r.items||[]).length)+" 项");
      await loadSkillVault({refresh:true});
    }catch(e){_skmShowResult("恢复失败","",null,e.message,"");toast("恢复失败："+e.message,1);}
  });
}
async function skmInspect(slug,target){
  openSkillDrawer();
  $("#sk-dw-title").textContent="正在读取 Vault Skill…";
  $("#sk-dw-sub").textContent=slug+(target?("  vs  "+target):"");
  $("#sk-dw-body").innerHTML='<div class="skel" style="width:65%"></div><div class="skel" style="width:85%"></div>';
  const qs=["slug="+encodeURIComponent(slug||"")];
  if(target)qs.push("target="+encodeURIComponent(target));
  try{
    const d=await api("/skills/vault/inspect?"+qs.join("&"));
    const sk=d.skill||{};
    $("#sk-dw-title").textContent=(sk.slug||slug)+" · Vault 详情"+(target?(" / 漂移 Diff ("+target+")"):"");
    $("#sk-dw-sub").textContent=(sk.path||"")+(d.dest_path?("  <->  "+d.dest_path):"");
    const actBar=[];
    if(target&&d.target_status==="drift"){
      const pullSrc=target==="origin"?"origin":target;
      actBar.push('<button type="button" class="btn sm primary" data-slug="'+esc(sk.slug||slug)+'" data-src="'+esc(pullSrc)+'" onclick="skmPull([this.dataset.slug],this.dataset.src,true)">反向回拉覆盖 Vault</button>');
      if(target!=="origin"){
        actBar.push('<button type="button" class="btn sm danger" data-slug="'+esc(sk.slug||slug)+'" data-tgt="'+esc(target)+'" onclick="closeSkillDrawer();skmSync(true,{harness:this.dataset.tgt,selected:[this.dataset.slug],conflict:\'overwrite\'})">用 Vault 覆盖 '+esc(target)+'</button>');
      }
    }
    const filesHtml=(d.source_files||[]).map(f=>'<span class="chip">'+esc(f.rel)+' ('+num(f.size)+'B)</span>').join(" ");
    $("#sk-dw-body").innerHTML=
      '<div class="dw-chips"><span class="pill">Vault 单一真相源</span><span class="pill">~'+num(sk.prompt_tokens||0)+' tok · '+num(sk.prompt_chars||0)+' ch</span>'+
      '<span class="pill">'+num(sk.files||0)+' 文件 · '+esc(String(sk.size_kb||0))+' KB</span>'+
      (target?'<span class="pill '+(d.target_status==="drift"?"warn":"ok")+'">'+esc(d.target_status||"")+'</span>':"")+
      '</div>'+(actBar.length?'<div class="skm-dw-acts">'+actBar.join("")+'</div>':"")+
      (target?('<h3 class="sec">与 '+esc(target)+' 差异</h3>'+_renderDiffHtml(d)):"")+
      '<h3 class="sec">Vault 原始 SKILL.md</h3><pre class="sk-md-pre">'+esc(d.source_skill_md||"")+'</pre>'+
      (filesHtml?('<h3 class="sec">目录文件清单</h3><div class="dw-chips">'+filesHtml+'</div>'):"");
  }catch(e){$("#sk-dw-body").innerHTML=errEmpty("读取 Vault Skill 详情失败："+e.message,"skmInspect('"+escJs(slug)+"','"+escJs(target||"")+"')");}
}
function renderSkmAudit(){
  const box=$("#skm-audit-body");if(!box)return;
  if(!skmBudget){box.innerHTML='<div class="skel" style="width:70%"></div>';return;}
  const sm=skmBudget.summary||{};
  const hs=skmBudget.harnesses||[];
  const ovs=skmBudget.overlaps||[];
  const cards=hs.map(h=>{
    const b=h.budget||{};
    const lv=b.level||"ok";
    const lvCls=lv==="over"?"err":(lv==="warn"?"warn":"ok");
    const pct=Math.min(100,Math.max(0,Number(b.pct)||0));
    const topRows=(h.top_heavy||[]).slice(0,8).map(t=>
      '<div class="skm-top-row"><span class="mono skm-top-slug">'+esc(t.slug)+'</span>'+
      '<span class="mono hint">'+esc(_skmFmtMetric(t.metric_value,t.unit))+' · '+esc(String(t.share_pct||0))+'%</span>'+
      (t.in_vault?'<button type="button" class="btn xs" data-slug="'+esc(t.slug)+'" onclick="skmInspect(this.dataset.slug,\'\')">预览</button>':"")+'</div>'
    ).join("")||'<div class="hint">当前无已安装 Skill</div>';
    return '<div class="card"><div class="card-h"><span class="ch-l">'+esc(SKM_TITLE[h.agent]||h.agent)+
      (h.mcp_connected?' <span class="pill ok">MCP</span>':' <span class="chip">仅本地</span>')+'</span>'+
      '<span class="pill '+lvCls+'">'+esc(String(b.pct||0))+'%</span></div>'+
      '<div class="card-b"><div class="skm-bval"><span class="mono">'+esc(_skmFmtMetric(b.value||0,b.unit))+
      '</span><span class="hint mono">/ '+esc(_skmFmtMetric(b.limit||0,b.unit))+'</span></div>'+
      '<div class="winbar '+_skmBudgetBarCls(lv)+'" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+Math.round(pct)+'" aria-label="'+esc((SKM_TITLE[h.agent]||h.agent)+" 预算占比 "+pct+"%")+'" style="max-width:none;margin:6px 0"><i style="width:'+pct+'%"></i></div>'+
      (b.warning_msg?'<div class="skm-bwarn '+lvCls+'" style="display:flex;align-items:flex-start;gap:4px">'+WARN+'<span>'+esc(b.warning_msg)+'</span></div>'
        :'<div class="hint">剩余安全余量 '+esc(_skmFmtMetric(b.headroom||0,b.unit))+'</div>')+
      '<div class="skm-top-hd">Top 重型 Skill（已装 '+num(h.installed_count||0)+' 项）</div>'+
      '<div class="skm-top-list">'+topRows+'</div></div></div>';
  }).join("");
  const ovHtml=ovs.length?ovs.map(o=>
    '<div class="skm-ov-row"><div class="skm-ov-top"><span class="mono"><b>'+esc(o.a)+'</b> ↔ <b>'+esc(o.b)+'</b></span>'+
    '<span class="pill warn">相似度 '+Math.round((Number(o.score)||0)*100)+'%</span></div>'+
    '<div class="dw-chips" style="margin:4px 0 0">'+(o.shared_terms||[]).map(t=>'<span class="chip">'+esc(t)+'</span>').join("")+'</div></div>'
  ).join(""):'<div class="hint">未检测到超过阈值（<span title="Jaccard 相似度 ≥ '+esc(String(skmBudget.overlap_threshold||0.45))+'">相似度 ≥ '+Math.round((Number(skmBudget.overlap_threshold)||0.45)*100)+'%</span>）的同领域重叠 Skill。</div>';
  box.innerHTML=
    '<div class="skm-audit-sum"><span class="pill">资产 '+num(sm.total_skills||0)+'</span>'+
    '<span class="pill '+(sm.over_count?"err":"ok")+'">超红线 '+num(sm.over_count||0)+' 端</span>'+
    '<span class="pill '+(sm.warn_count?"warn":"")+'">预警 '+num(sm.warn_count||0)+' 端</span>'+
    '<span class="pill">重叠 '+num(sm.overlap_pairs||0)+' 对</span>'+
    '<span class="hint mono" style="margin-left:auto">总安装副本 '+num(sm.total_installed_copies||0)+' · 合计 ~'+num(sm.total_baseline_tokens||0)+' tok</span></div>'+
    '<div class="skm-audit-grid">'+cards+'</div>'+
    '<div class="card" style="margin-top:12px"><div class="card-h"><span class="ch-l" title="基于描述分词的 Jaccard 相似度检测">同领域重叠建议（文本相似度）</span>'+
    '<button type="button" class="btn xs" onclick="loadSkillVault({refresh:true})">重新测算</button></div>'+
    '<div class="card-b">'+ovHtml+'</div></div>';
}
async function loadSkmUsage(opts){
  const o=opts||{};
  stopSkmAuditPoll();
  const zBox=$("#skm-zombie-box");
  if(zBox&&!o.soft&&!skmUsage)zBox.innerHTML='<div class="card" style="margin-bottom:12px"><div class="card-b"><div class="skel" style="width:70%"></div></div></div>';
  const qs="days="+encodeURIComponent(String(skmAuditDays))+"&include_slash="+(skmAuditSlash?1:0);
  try{
    const d=await skmAuditSeq(()=>api("/skills/audit?"+qs));
    skmUsage=d||{};
    skmUsageStale=false;
    const valid=new Set(((skmUsage&&skmUsage.zombies)||[]).map(z=>z.slug));
    skmZombieSel=new Set([...skmZombieSel].filter(s=>valid.has(s)));
    renderSkmZombies();
    const sc=(skmUsage&&skmUsage.scan)||{};
    if(sc.status==="scanning"&&_skmCanPollAudit()){
      _skmAuditTimer=setTimeout(()=>{
        _skmAuditTimer=null;
        if(_skmCanPollAudit())loadSkmUsage({soft:true});
      },1500);
    }
  }catch(e){
    if(e&&e.stale)return;
    if(zBox)zBox.innerHTML=errEmpty("僵尸体检数据读取失败："+e.message,"loadSkmUsage({soft:false})");
  }
}
function setSkmAuditDays(d){
  skmAuditDays=Number(d)||30;
  loadSkmUsage({soft:true});
}
function toggleSkmAuditSlash(checked){
  skmAuditSlash=!!checked;
  loadSkmUsage({soft:true});
}
async function triggerSkmScan(rescan,btn){
  await withBusy(btn,"扫描中…",async()=>{
    try{
      const r=await api("/skills/audit/scan",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({rescan:!!rescan,include_slash:skmAuditSlash,lookback_days:90})});
      toast(r.started?"已启动后台增量扫描（低优先不阻塞主库）":"后台扫描已在运行中，正在刷新进度");
      await loadSkmUsage({soft:true});
    }catch(e){toast("启动扫描失败："+e.message,1);}
  });
}
function skmZombieToggle(slug,checked){
  if(checked)skmZombieSel.add(slug);else skmZombieSel.delete(slug);
  const btn=$("#skm-z-arch-btn");
  if(btn)btn.textContent="归档已选 ("+num(skmZombieSel.size)+")";
}
function skmZombieSelectAll(checked){
  ((skmUsage&&skmUsage.zombies)||[]).forEach(z=>{if(checked)skmZombieSel.add(z.slug);else skmZombieSel.delete(z.slug);});
  renderSkmZombies();
}
function skmArchiveZombies(slugs){
  const list=(slugs&&slugs.length)?slugs:[...skmZombieSel];
  if(!list.length)return toast("请先勾选要归档的僵尸 Skill",1);
  return skmArchive(list);
}
function renderSkmZombies(){
  const box=$("#skm-zombie-box");if(!box)return;
  if(!skmUsage){box.innerHTML='<div class="card" style="margin-bottom:12px"><div class="card-b"><div class="skel" style="width:65%"></div></div></div>';return;}
  const sc=skmUsage.scan||{};
  const sm=skmUsage.summary||{};
  const zList=skmUsage.zombies||[];
  const stMap={idle:["muted","待扫描"],scanning:["warn","扫描中 "+num(sc.scanned||0)+"/"+num(sc.total||0)],ready:["ok","已就绪"],error:["err","扫描失败"]};
  const stMeta=stMap[sc.status]||["muted",sc.status||"待扫描"];
  const dayBtns=[7,30,90].map(d=>'<button type="button" class="pill-btn'+(skmAuditDays===d?' on':'')+'" onclick="setSkmAuditDays('+d+')">'+d+' 天</button>').join("");
  const bodyHtml=zList.length?('<div class="tbl-wrap skm-tbl-wrap"><table class="skm-matrix skm-z-tbl"><thead><tr>'+
    '<th style="width:32px"><input type="checkbox" aria-label="全选僵尸 Skill" onclick="skmZombieSelectAll(this.checked)"></th>'+
    '<th>Skill</th><th>调用状态</th><th>最后使用</th><th>白占底座</th><th>已装/启用端</th><th style="text-align:right">操作</th></tr></thead><tbody>'+
    zList.map(z=>{
      const ck=skmZombieSel.has(z.slug)?" checked":"";
      const lbl=z.usage_status==="never_used"?'<span class="pill err">0 次实战</span>'
        :'<span class="pill warn">'+num(z.days_since_use||0)+' 天未用</span>';
      const lastTxt=z.last_used_at?esc(String(z.last_used_at).slice(0,10)):'—';
      const ags=(z.installed_harnesses||[]).map(a=>'<span class="chip">'+esc(SKM_LABEL[a]||a)+'</span>').join(" ")||'<span class="hint">—</span>';
      return '<tr><td><input type="checkbox"'+ck+' aria-label="选择 '+esc(z.slug)+'" data-slug="'+esc(z.slug)+'" onchange="skmZombieToggle(this.dataset.slug,this.checked)"></td>'+
        '<td><span class="sk-slug">'+esc(z.slug)+'</span></td><td>'+lbl+'</td>'+
        '<td class="mono hint">'+lastTxt+'</td>'+
        '<td class="mono">~'+num(z.wasted_tokens||0)+' tok <span class="hint">/ '+num(z.wasted_chars||0)+' ch</span></td>'+
        '<td>'+ags+'</td>'+
        '<td class="skm-acts"><button type="button" class="btn xs" data-slug="'+esc(z.slug)+'" onclick="skmArchiveZombies([this.dataset.slug])">归档停用</button></td></tr>';
    }).join("")+'</tbody></table></div>')
    :'<div class="hint" style="padding:8px 0;display:flex;align-items:center;gap:6px">'+(sc.status==="idle"||sc.stale
      ?'<span>尚未扫描快照调用记录，点击「增量扫描」启动后台分析（不阻塞控制台）。</span>'
      :(GOOD+'<span>当前窗口内未发现僵尸 Skill</span>'))+'</div>';
  const scanDetail=sc.status==="scanning"
    ?('正在后台分块预筛与提取信号（已预筛跳过 '+num(sc.skipped_prefilter||0)+' · 解析 '+num(sc.parsed||0)+'）')
    :(sc.status==="error"&&sc.last_error?('错误：'+esc(sc.last_error)):'');
  box.innerHTML='<div class="card" style="margin-bottom:12px"><div class="card-h" style="flex-wrap:wrap">'+
    '<span class="ch-l">僵尸 Skill 真实调用率体检 <span class="pill '+stMeta[0]+'">'+esc(stMeta[1])+'</span><button type="button" class="help-link" onclick="openHelp()" aria-label="查看体检术语说明" title="查看体检术语说明 (?)">?</button></span>'+
    '<div class="skm-toolbar-acts">'+dayBtns+
    '<label class="sk-chk-inline" title="默认仅统计工具调用与读取 SKILL.md，勾选后计入 /slug 斜杠命令"><input type="checkbox"'+(skmAuditSlash?' checked':'')+' onchange="toggleSkmAuditSlash(this.checked)">含 /斜杠</label>'+
    '<button type="button" class="btn sm" onclick="triggerSkmScan(false,this)">增量扫描</button>'+
    '<button type="button" class="btn sm" onclick="triggerSkmScan(true,this)">全量重扫</button>'+
    '<button type="button" class="btn sm" id="skm-z-arch-btn" onclick="skmArchiveZombies()">归档已选 ('+num(skmZombieSel.size)+')</button></div></div>'+
    '<div class="card-b"><div class="skm-audit-sum">'+
    '<span class="chip">'+esc(skmUsage.scope_note||"统计口径：基于 Vault 已入库快照")+'</span>'+
    '<span class="pill">已过滤噪声会话 '+num(skmUsage.noise_filtered||0)+' 条</span>'+
    '<span class="pill '+(sm.zombie_count?"warn":"ok")+'">僵尸 '+num(sm.zombie_count||0)+' / '+num(sm.total_checked||0)+'</span>'+
    '<span class="hint mono" style="margin-left:auto">白占底座 ~'+num(sm.wasted_tokens||0)+' tok · 已扫描 '+num(sc.scanned_in_db||0)+'/'+num(sc.total_snapshots||0)+' 快照</span></div>'+
    (scanDetail?'<div class="hint" style="margin-bottom:6px">'+scanDetail+'</div>':'')+
    bodyHtml+'</div></div>';
}
