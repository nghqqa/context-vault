/* ================= 项目与工作线管理 + 统一交接包模型 (RC2 P0-3 / P0-4) ================= */
let contHandoffDirty=false,contHandoffState="idle",contHandoffScopeMode="recommended",contHandoffSeq=0,contHandoffOptSeq=0,contHandoffOpen=false,contHandoffOptions=null;
const contHubSeq=seqGuard(),contHubDetSeq=seqGuard();
let contHandoffLastParams={proj:"",ws:"",budget:4000,confOnly:false,incUnver:true,redact:true,mode:"recommended"};
let contHandoffSelTasks=new Set(),contHandoffSelItems=new Set(),contHandoffSelEv=new Set();
let contHandoffCustomSecs=new Set(["goal","requirements","decisions","open_tasks","blockers_and_pending","recent_done","next_steps","selected_evidence"]);
const CHO_SEC_DEFS=[
  {k:"goal",lbl:"项目目标"},
  {k:"requirements",lbl:"已确认要求"},
  {k:"decisions",lbl:"重要决定"},
  {k:"open_tasks",lbl:"指定/未完成待办"},
  {k:"blockers_and_pending",lbl:"当前阻塞"},
  {k:"recent_done",lbl:"已完成事项"},
  {k:"unverified_reports",lbl:"待确认/未验证汇报"},
  {k:"next_steps",lbl:"下一步计划"},
  {k:"selected_evidence",lbl:"指定原始证据"}
];

async function loadContHub(focusPid){
  const listEl=$("#cont-hub-list"),detEl=$("#cont-hub-detail");
  if(!listEl||!detEl)return;
  if(contDemoMode&&contDemoData){
    const p=contDemoData.project;
    listEl.innerHTML='<button type="button" class="cont-hub-item on"><div class="chi-top"><b>'+esc(p.display_name)+'</b><span class="cont-meta-chip">示例</span></div><div class="hint">3 会话 · 3 工作线</div></button>';
    detEl.innerHTML=_contDemoBanner()+'<div class="cont-panel"><div class="cont-panel-h"><h3>'+esc(p.display_name)+'</h3></div><p class="hint">示例模式下仅作只读展示。退出示例后可创建真实项目、绑定多个工作目录或 Git Worktree、配置别名与工作线。</p></div>';
    return;
  }
  try{
    const d=await contHubSeq(()=>api("/projects/hub?archived=1&suggestions=1"));
    const projs=(d&&d.projects)||[];
    const sugs=(d&&d.worktree_suggestions)||[];
    contProjects=projs.filter(p=>!p.archived);
    _contSyncProjSelect();
    if(!projs.length){
      listEl.innerHTML='<div class="cont-quiet-empty">暂无项目</div>';
      detEl.innerHTML='<div class="cont-quiet-empty">在上方创建一个项目，或先同步本地会话。</div>';
      return;
    }
    const targetPid=focusPid||contCurProjId||projs[0].project_id;
    listEl.innerHTML=projs.map(p=>'<button type="button" class="cont-hub-item'+(p.project_id===targetPid?" on":"")+'" data-pid="'+esc(p.project_id)+'" onclick="loadContHub(this.dataset.pid)">'+
      '<div class="chi-top"><b>'+esc(p.display_name)+'</b>'+(p.archived?'<span class="chip">已归档</span>':(p.is_auto?'<span class="cont-meta-chip">自动识别</span>':""))+'</div>'+
      '<div class="hint">'+num(p.session_count||0)+' 会话 · '+num(p.workstream_count||0)+' 工作线</div></button>').join("");
    if(sugs.length){
      listEl.innerHTML+='<div class="cont-sug-box"><div class="cont-grp-h">Git Worktree 关联建议</div>'+sugs.map(s=>'<div class="cont-sug-item"><div class="hint">'+esc(s.basis)+'</div><div>'+s.projects.map(m=>esc(m.display_name)).join(" / ")+'</div></div>').join("")+'</div>';
    }
    await renderContHubDetail(targetPid);
  }catch(e){
    if(e&&e.stale)return;
    listEl.innerHTML=errEmpty("加载项目中心失败："+String(e&&e.message||e),"loadContHub()");
  }
}
async function renderContHubDetail(pid){
  const detEl=$("#cont-hub-detail");
  if(!detEl||!pid)return;
  try{
    const d=await contHubDetSeq(()=>api("/projects/hub/detail?project_id="+encodeURIComponent(pid)));
    const p=d.project,hist=d.history||[];
    if(p&&p.project_id&&Array.isArray(p.workstreams)){
      if(typeof contWsCache!=="undefined")contWsCache[p.project_id]=p.workstreams;
      if(p.project_id===contCurProjId){
        if(typeof _contRenderWsBar==="function")_contRenderWsBar(p,contCurWs);
        if(typeof _contSyncTaskWsSelect==="function")_contSyncTaskWsSelect(p.project_id);
      }
    }
    const srcs=(p.sources||[]).map(s=>'<div class="cont-src-row"><span class="mono" style="word-break:break-all">'+esc(s.path)+'</span><span class="hint">'+num(s.session_count||0)+' 会话</span>'+(p.is_auto?"":'<button type="button" class="btn xs" data-pid="'+esc(p.project_id)+'" data-p="'+esc(s.path)+'" onclick="contUnlinkPath(this.dataset.pid,this.dataset.p)">解除关联</button>')+'</div>').join("")||'<div class="hint">尚未绑定目录</div>';
    const wss=(p.workstreams||[]).map(w=>'<div class="cont-src-row"><b>'+esc(w.name)+'</b><span class="chip '+(w.status==="paused"?"warn":(w.status==="completed"?"ok":""))+'">'+esc(w.status==="paused"?"已暂停":(w.status==="completed"?"已完成":"进行中"))+'</span><div class="cont-item-acts"><button type="button" class="btn xs" onclick="contSetWsStatus(\''+esc(w.workstream_id)+'\',\'active\',\''+esc(p.project_id)+'\')">活跃</button><button type="button" class="btn xs" onclick="contSetWsStatus(\''+esc(w.workstream_id)+'\',\'paused\',\''+esc(p.project_id)+'\')">暂停</button><button type="button" class="btn xs" onclick="contSetWsStatus(\''+esc(w.workstream_id)+'\',\'completed\',\''+esc(p.project_id)+'\')">完成</button></div></div>').join("")||'<div class="hint">暂无工作线（可按研发/研究/官网等拆分）</div>';
    const als=(p.aliases||[]).map(a=>'<span class="chip">'+esc(a.alias)+' <button type="button" class="xbtn" onclick="contRemoveAlias(\''+esc(p.project_id)+'\',\''+esc(a.alias_id)+'\')">×</button></span>').join(" ")||'<span class="hint">暂无别名</span>';
    const histHtml=hist.slice(0,8).map(h=>'<div class="cont-hist-row"><span class="mono hint">'+esc(ftime(h.created_at))+'</span> <b>'+esc(h.action)+'</b>'+(h.undone?' <span class="hint">（已撤销）</span>':(['link_path','unlink_path','relocate_path','add_alias','remove_alias','merge_project'].includes(h.action)?' <button type="button" class="linklike" onclick="contUndoEvent('+h.event_id+',\''+esc(p.project_id)+'\')">撤销</button>':""))+'</div>').join("")||'<div class="hint">暂无变更记录</div>';
    const mergeOpts=contProjects.filter(x=>x.project_id!==p.project_id).map(x=>'<option value="'+esc(x.project_id)+'">'+esc(x.display_name)+'</option>').join("");
    detEl.innerHTML=
      '<div class="cont-panel"><div class="cont-panel-h"><h3>'+esc(p.display_name)+'</h3><div class="cont-item-acts"><button type="button" class="btn sm" onclick="contCurProjId=\''+esc(p.project_id)+'\';_contSyncProjSelect();setContSubTab(\'home\')">打开继续工作</button><button type="button" class="btn sm" onclick="contToggleArchive(\''+esc(p.project_id)+'\','+(p.archived?"false":"true")+')">'+(p.archived?"恢复项目":"归档项目")+'</button></div></div>'+
        '<div class="cont-hub-form"><input type="text" id="ch-rename" value="'+esc(p.display_name)+'" aria-label="项目名称"><input type="text" id="ch-desc" value="'+esc(p.description||"")+'" placeholder="项目目标或简介（可选）" aria-label="项目目标"><button type="button" class="btn sm" onclick="contUpdateProj(\''+esc(p.project_id)+'\')">保存名称/目标</button></div>'+
        (p.git_remote_sanitized?'<div class="hint" style="margin-top:6px">仓库标识（已脱敏）：<code>'+esc(p.git_remote_sanitized)+'</code></div>':"")+
      '</div>'+
      '<div class="cont-panel"><div class="cont-panel-h"><h3>关联目录</h3><span class="hint">解除关联不会删除任何原始会话快照</span></div>'+srcs+
        '<div class="cont-hub-form" style="margin-top:8px"><input type="text" id="ch-link-path" placeholder="添加本地工作目录路径（支持非 Git）" aria-label="新增工作目录"><button type="button" class="btn sm" onclick="contLinkPath(\''+esc(p.project_id)+'\')">关联目录</button></div></div>'+
      '<div class="cont-panel"><div class="cont-panel-h"><h3>工作线</h3></div>'+wss+
        '<div class="cont-hub-form" style="margin-top:8px"><input type="text" id="ch-ws-name" placeholder="例如：产品研发 / 技术研究 / 官网发布" aria-label="新工作线名称"><button type="button" class="btn sm" onclick="contAddWs(\''+esc(p.project_id)+'\')">新增工作线</button></div></div>'+
      '<div class="cont-panel"><div class="cont-panel-h"><h3>已确认别名</h3></div><div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px">'+als+'</div>'+
        '<div class="cont-hub-form"><input type="text" id="ch-alias-in" placeholder="添加常用别名" aria-label="新别名"><button type="button" class="btn sm" onclick="contAddAlias(\''+esc(p.project_id)+'\')">添加别名</button></div></div>'+
      (mergeOpts?'<div class="cont-panel"><div class="cont-panel-h"><h3>合并到其他项目</h3><span class="hint">先预览影响，确认后再执行，可撤销</span></div><div class="cont-hub-form"><select id="ch-merge-tgt" aria-label="合并目标项目">'+mergeOpts+'</select><button type="button" class="btn sm" onclick="contMergePreview(\''+esc(p.project_id)+'\')">预览影响</button></div><div id="ch-merge-out" style="margin-top:8px"></div></div>':'')+
      '<div class="cont-panel"><div class="cont-panel-h"><h3>最近关联历史</h3></div>'+histHtml+'</div>';
  }catch(e){
    if(e&&e.stale)return;
    detEl.innerHTML=errEmpty("加载项目详情失败："+String(e&&e.message||e),"loadContHub('"+escJs(pid)+"')");
  }
}
async function contCreateProjSubmit(){
  if(_contDemoGuard())return;
  const nEl=$("#cont-new-proj-name"),pEl=$("#cont-new-proj-path");
  const name=String(nEl&&nEl.value||"").trim();
  const path=String(pEl&&pEl.value||"").trim();
  if(!name){toast("请输入项目名称",1);return;}
  try{
    const res=await _contPost("/projects/hub/create",{name:name,paths:path?[path]:[]});
    if(nEl)nEl.value="";if(pEl)pEl.value="";
    contCurProjId=res.project_id;
    toast("已创建项目："+res.display_name);
    await loadContHub(res.project_id);
  }catch(e){toast("创建项目失败："+String(e&&e.message||e),1);}
}
async function contUpdateProj(pid){
  try{
    await _contPost("/projects/hub/update",{project_id:pid,display_name:($("#ch-rename")&&$("#ch-rename").value)||"",description:($("#ch-desc")&&$("#ch-desc").value)||""});
    toast("项目信息已保存");loadContHub(pid);
  }catch(e){toast("保存失败："+String(e&&e.message||e),1);}
}
async function contToggleArchive(pid,arch){
  try{await _contPost("/projects/hub/archive",{project_id:pid,archived:arch});toast(arch?"已归档项目":"已恢复项目");loadContHub(pid);}catch(e){toast(e.message,1);}
}
async function contLinkPath(pid){
  const p=String(($("#ch-link-path")&&$("#ch-link-path").value)||"").trim();
  if(!p){toast("请输入目录路径",1);return;}
  try{await _contPost("/projects/hub/link",{project_id:pid,path:p});toast("已关联目录");loadContHub(pid);}catch(e){toast(e.message,1);}
}
async function contUnlinkPath(pid,path){
  try{await _contPost("/projects/hub/unlink",{project_id:pid,path:path});toast("已解除关联（原始快照已保留）");loadContHub(pid);}catch(e){toast(e.message,1);}
}
async function contAddWs(pid){
  const name=String(($("#ch-ws-name")&&$("#ch-ws-name").value)||"").trim();
  if(!name){toast("请输入工作线名称",1);return;}
  try{await _contPost("/projects/hub/workstream/create",{project_id:pid,name:name});toast("已新增工作线");loadContHub(pid);}catch(e){toast(e.message,1);}
}
async function contSetWsStatus(wid,status,pid){
  try{await _contPost("/projects/hub/workstream/update",{workstream_id:wid,status:status});toast("工作线状态已更新");loadContHub(pid);}catch(e){toast(e.message,1);}
}
async function contAddAlias(pid){
  const al=String(($("#ch-alias-in")&&$("#ch-alias-in").value)||"").trim();
  if(!al){toast("请输入别名",1);return;}
  try{await _contPost("/projects/hub/alias/add",{project_id:pid,alias:al});toast("已添加别名");loadContHub(pid);}catch(e){toast(e.message,1);}
}
async function contRemoveAlias(pid,aid){
  try{await _contPost("/projects/hub/alias/remove",{project_id:pid,alias_id:aid});toast("已移除别名");loadContHub(pid);}catch(e){toast(e.message,1);}
}
async function contUndoEvent(eid,pid){
  try{await _contPost("/projects/hub/undo",{event_id:eid});toast("已撤销操作");loadContHub(pid);}catch(e){toast(e.message,1);}
}
async function contMergePreview(srcPid){
  const tgt=String(($("#ch-merge-tgt")&&$("#ch-merge-tgt").value)||"");
  const out=$("#ch-merge-out");if(!out||!tgt)return;
  try{
    const r=await api("/projects/hub/merge-preview?source="+encodeURIComponent(srcPid)+"&target="+encodeURIComponent(tgt));
    const im=r.impact||{};
    out.innerHTML='<div class="cont-merge-pv"><div>将合并 <b>'+esc(r.source.display_name)+'</b> → <b>'+esc(r.target.display_name)+'</b></div>'+
      '<div class="hint">移动目录 '+num((im.paths_to_move||[]).length)+' · 会话 '+num(im.sessions_affected||0)+' · 任务 '+num(im.tasks_to_move||0)+' · 进度记录 '+num(im.progress_items_to_move||0)+'</div>'+
      '<button type="button" class="btn sm danger" style="margin-top:6px" onclick="contDoMerge(\''+esc(srcPid)+'\',\''+esc(tgt)+'\')">确认合并</button></div>';
  }catch(e){out.innerHTML='<div class="hint">'+esc(e.message)+'</div>';}
}
async function contDoMerge(srcPid,tgtPid){
  try{await _contPost("/projects/hub/merge",{source:srcPid,target:tgtPid,confirm:true});contCurProjId=tgtPid;toast("合并完成，可在目标项目历史中撤销");loadContHub(tgtPid);}catch(e){toast(e.message,1);}
}

/* ---------- 统一最终分享内容模型: 交给另一个 AI 继续 ---------- */
function _choEstTokens(txt){
  const s=String(txt||"");
  if(!s)return 0;
  let cjk=0;
  for(let i=0;i<s.length;i++)if(s.charCodeAt(i)>0x7f)cjk++;
  return Math.max(1,Math.ceil(cjk*0.65+(s.length-cjk)/3.8));
}
function _choCanShare(){
  if(contHandoffState!=="ready"&&contHandoffState!=="edited")return false;
  const ta=$("#cho-text");
  const val=ta?String(ta.value):"";
  return val.trim().length>0;
}
function _choSyncActions(){
  const cp=$("#cho-copy-btn"),dl=$("#cho-dl-btn"),dlj=$("#cho-dl-json-btn"),st=$("#cho-edit-state");
  const can=_choCanShare();
  if(cp)cp.disabled=!can;
  if(dl)dl.disabled=!can;
  if(dlj)dlj.disabled=!can;
  if(st){
    if(contHandoffState==="loading")st.innerHTML='<span class="hint">正在本机组装预览…</span>';
    else if(contHandoffState==="error")st.innerHTML='<span class="cho-edited-chip empty">生成失败（不可导出）</span>';
    else if(contHandoffState==="empty")st.innerHTML='<span class="cho-edited-chip empty">内容为空（不会回退旧文本）</span>';
    else if(contHandoffState==="edited")st.innerHTML='<span class="cho-edited-chip">已手动编辑 · 请在分享前复核敏感信息</span>';
    else if(contHandoffState==="ready")st.innerHTML='<span class="hint">与生成预览一致</span>';
    else st.innerHTML='<span class="hint">等待生成预览</span>';
  }
}
function _choSyncModeButtons(){
  ["recommended","workstream","custom"].forEach(m=>{
    const b=$("#cho-mode-"+m);
    if(b)b.classList.toggle("on",contHandoffScopeMode===m);
  });
  const cbox=$("#cho-custom-box");
  if(cbox)cbox.hidden=(contHandoffScopeMode!=="custom");
}
function _choResetControlsToLast(){
  const p=$("#cho-proj"),w=$("#cho-ws"),b=$("#cho-budget"),cf=$("#cho-conf-only"),uv=$("#cho-inc-unver"),rd=$("#cho-redact");
  if(p&&contHandoffLastParams.proj)p.value=contHandoffLastParams.proj;
  if(w)w.value=contHandoffLastParams.ws||"";
  if(b)b.value=String(contHandoffLastParams.budget||4000);
  if(cf)cf.checked=!!contHandoffLastParams.confOnly;
  if(uv)uv.checked=!!contHandoffLastParams.incUnver;
  if(rd)rd.checked=!!contHandoffLastParams.redact;
  contHandoffScopeMode=contHandoffLastParams.mode||"recommended";
  _choSyncModeButtons();
}
async function _choConfirmOverwrite(){
  if(!contHandoffDirty)return true;
  if(typeof askConfirm==="function"){
    return !!(await askConfirm(
      "当前预览包含手动修改。重新生成将覆盖这些修改，是否继续？",
      "覆盖手动修改？",
      "重新生成",
      {tone:"primary"}
    ));
  }
  return false;
}
function _choRenderMeta(txt){
  const meta=$("#cho-meta");
  if(!meta)return;
  if(contHandoffState==="loading"){
    meta.innerHTML='<span class="chip">正在本机组装交接包…</span>';
    return;
  }
  if(contHandoffState==="error"||!contHandoffRes)return;
  const budget=contHandoffRes.budget_tokens||4000;
  const est=_choEstTokens(txt);
  const redChip=contHandoffDirty
    ?'<span class="chip warn">内容已编辑，请在分享前再次检查敏感信息</span>'
    :(contHandoffRes.redacted
      ?'<span class="chip ok">规则脱敏已开（替换 '+num(contHandoffRes.redacted_count||0)+' 处 · 分享前请复核）</span>'
      :'<span class="chip warn">未开启脱敏</span>');
  const cts=contHandoffRes.counts||{};
  const itemCnt=(!contHandoffDirty&&cts.total_items!=null)?('<span class="chip">已含 '+num(cts.total_items)+' 项</span>'):"";
  meta.innerHTML=(contHandoffRes.is_demo?'<span class="chip">示例数据</span>':"")+itemCnt+
    '<span class="chip">约 '+num(String(txt||"").length)+' 字符 / '+num(est)+' / '+num(budget)+' tokens</span>'+
    redChip+
    (!contHandoffDirty&&contHandoffRes.trimmed?'<span class="chip warn">已按预算裁剪</span>':"")+
    (contHandoffDirty?'<span class="cho-edited-chip">已编辑</span>':"");
}
function onContHandoffEdit(){
  if(contHandoffState==="loading"||contHandoffState==="error")return;
  const ta=$("#cho-text");
  const cur=ta?String(ta.value):"";
  const base=(contHandoffRes&&typeof contHandoffRes.brief==="string")?contHandoffRes.brief:"";
  contHandoffDirty=(cur!==base);
  if(!cur.trim()){
    contHandoffState="empty";
  }else if(contHandoffDirty){
    contHandoffState="edited";
  }else if(contHandoffRes){
    contHandoffState="ready";
  }else{
    contHandoffState="edited";
  }
  _choSyncActions();
  _choRenderMeta(cur);
}
function _choRenderCustomPicker(){
  const box=$("#cho-custom-box");
  if(!box)return;
  const opts=contHandoffOptions;
  if(!opts){box.innerHTML='<div class="hint">正在读取当前项目可选项…</div>';return;}
  const secHtml=CHO_SEC_DEFS.map(s=>'<label class="ev-chk"><input type="checkbox" '+(contHandoffCustomSecs.has(s.k)?"checked":"")+' onchange="onChoSecToggle(\''+s.k+'\',this.checked)"><span>'+esc(s.lbl)+'</span></label>').join("");
  const tasksHtml=(opts.tasks||[]).map(t=>'<label class="cho-pick-row"><input type="checkbox" '+(contHandoffSelTasks.has(t.task_id)?"checked":"")+' onchange="onChoTaskToggle(\''+esc(t.task_id)+'\',this.checked)"><span>['+esc(t.status_label)+'] '+esc(t.title)+(t.workstream_name?' · '+esc(t.workstream_name):"")+'</span></label>').join("")||'<div class="hint">暂无可选待办</div>';
  const itemsHtml=(opts.progress_items||[]).map(it=>'<label class="cho-pick-row"><input type="checkbox" '+(contHandoffSelItems.has(it.item_id)?"checked":"")+' onchange="onChoItemToggle(\''+esc(it.item_id)+'\',this.checked)"><span>['+esc(it.kind_label)+'] '+esc(it.content)+'</span></label>').join("")||'<div class="hint">暂无可选需求或决定记录</div>';
  const evHtml=(opts.evidence_blocks||[]).map((ev,idx)=>{
    const key=ev.snapshot_id+"#"+ev.block;
    return '<label class="cho-pick-row"><input type="checkbox" '+(contHandoffSelEv.has(key)?"checked":"")+' onchange="onChoEvToggle(\''+esc(key)+'\',this.checked)"><span>['+esc(ev.role==="user"?"用户":"AI")+' #'+esc(ev.block+1)+'] '+esc(ev.preview)+'</span></label>';
  }).join("")||'<div class="hint">暂无最近原始证据块</div>';
  box.innerHTML=
    '<div class="hint">精确模式：只导出下方明确勾选的内容；全部取消时不会退化为全量交接。</div>'+
    '<div class="cho-sec-grid">'+secHtml+'</div>'+
    '<details class="cho-pick-fold"><summary>指定待办（已选 '+contHandoffSelTasks.size+' / '+(opts.tasks||[]).length+'）</summary><div class="cho-pick-list">'+tasksHtml+'</div></details>'+
    '<details class="cho-pick-fold"><summary>指定需求 / 决定 / 汇报（已选 '+contHandoffSelItems.size+' / '+(opts.progress_items||[]).length+'）</summary><div class="cho-pick-list">'+itemsHtml+'</div></details>'+
    '<details class="cho-pick-fold"><summary>指定原始证据（已选 '+contHandoffSelEv.size+' / '+(opts.evidence_blocks||[]).length+'）</summary><div class="cho-pick-list">'+evHtml+'</div></details>';
}
async function onChoSecToggle(k,on){
  if(!await _choConfirmOverwrite()){_choRenderCustomPicker();return;}
  if(on)contHandoffCustomSecs.add(k);else contHandoffCustomSecs.delete(k);
  _choRenderCustomPicker();
  await generateContHandoff();
}
async function onChoTaskToggle(id,on){
  if(!await _choConfirmOverwrite()){_choRenderCustomPicker();return;}
  if(on)contHandoffSelTasks.add(id);else contHandoffSelTasks.delete(id);
  _choRenderCustomPicker();
  await generateContHandoff();
}
async function onChoItemToggle(id,on){
  if(!await _choConfirmOverwrite()){_choRenderCustomPicker();return;}
  if(on)contHandoffSelItems.add(id);else contHandoffSelItems.delete(id);
  _choRenderCustomPicker();
  await generateContHandoff();
}
async function onChoEvToggle(key,on){
  if(!await _choConfirmOverwrite()){_choRenderCustomPicker();return;}
  if(on)contHandoffSelEv.add(key);else contHandoffSelEv.delete(key);
  _choRenderCustomPicker();
  await generateContHandoff();
}
async function _choLoadOptions(pid,ws){
  if(contDemoMode||!pid){contHandoffOptions=null;return;}
  const mySeq=++contHandoffOptSeq;
  try{
    const opts=await api("/handoff/project/options?project_id="+encodeURIComponent(pid)+(ws?"&workstream="+encodeURIComponent(ws):""));
    if(mySeq!==contHandoffOptSeq||!contHandoffOpen)return;
    contHandoffOptions=opts;
    const wSel=$("#cho-ws");
    const prevWsVal=wSel?String(wSel.value||""):"";
    let autoGen=false;
    if(wSel&&Array.isArray(opts.workstreams)){
      if(typeof contWsCache!=="undefined")contWsCache[pid]=opts.workstreams;
      const curW=ws||prevWsVal||"";
      wSel.innerHTML='<option value="">全部工作线</option>'+opts.workstreams.map(w=>'<option value="'+esc(w.workstream_id)+'"'+(w.workstream_id===curW?" selected":"")+'>'+esc(w.name)+'</option>').join("");
      const hasCurW=!!(curW&&opts.workstreams.some(w=>w.workstream_id===curW));
      wSel.value=hasCurW?curW:"";
      if(!prevWsVal&&wSel.value&&contHandoffScopeMode==="workstream"&&contHandoffState==="empty"&&!contHandoffDirty){
        autoGen=true;
      }
    }
    if(contHandoffScopeMode==="custom")_choRenderCustomPicker();
    if(autoGen)generateContHandoff();
  }catch(e){
    if(mySeq!==contHandoffOptSeq||!contHandoffOpen)return;
    contHandoffOptions=null;
    if(contHandoffScopeMode==="custom")_choRenderCustomPicker();
  }
}
async function setContHandoffMode(mode){
  if(!["recommended","workstream","custom"].includes(mode))return;
  if(mode!==contHandoffScopeMode&&!await _choConfirmOverwrite())return;
  contHandoffScopeMode=mode;
  _choSyncModeButtons();
  if(mode==="custom"){
    _choRenderCustomPicker();
    if(!contHandoffOptions)_choLoadOptions(($("#cho-proj")&&$("#cho-proj").value)||contCurProjId,($("#cho-ws")&&$("#cho-ws").value)||"");
  }
  if(mode==="workstream"){
    const wSel=$("#cho-ws");
    if(wSel&&!wSel.value){
      contHandoffSeq++;
      const ta=$("#cho-text");
      if(ta){ta.disabled=false;ta.value="";ta.placeholder="请先选择一条工作线";}
      contHandoffRes=null;contHandoffDirty=false;contHandoffState="empty";_choSyncActions();
      const meta=$("#cho-meta");if(meta)meta.innerHTML='<span class="chip warn">请先选择一条工作线后再生成按工作线交接包</span>';
      return;
    }
  }
  await generateContHandoff();
}
async function onContHandoffControlChange(which){
  if(!await _choConfirmOverwrite()){_choResetControlsToLast();return;}
  if(which==="proj"){
    contHandoffSelTasks.clear();contHandoffSelItems.clear();contHandoffSelEv.clear();
    contHandoffOptions=null;
    const wSel=$("#cho-ws");if(wSel)wSel.value="";
    const pid=String(($("#cho-proj")&&$("#cho-proj").value)||"");
    if(wSel)wSel.innerHTML='<option value="">全部工作线</option>';
    _choLoadOptions(pid,"");
  }else if(which==="ws"){
    contHandoffSelTasks.clear();contHandoffSelItems.clear();contHandoffSelEv.clear();
    contHandoffOptions=null;
    _choLoadOptions(String(($("#cho-proj")&&$("#cho-proj").value)||""),String(($("#cho-ws")&&$("#cho-ws").value)||""));
  }
  await generateContHandoff();
}
function _choOnDlgClose(){
  contHandoffSeq++;
  contHandoffOptSeq++;
  contHandoffOpen=false;
  contHandoffState="idle";
}
function openContHandoff(){
  const dlg=$("#cont-ho-dlg");if(!dlg)return;
  if(dlg.addEventListener&&(!dlg.dataset||dlg.dataset.boundClose!=="1")){
    if(dlg.dataset)dlg.dataset.boundClose="1";
    dlg.addEventListener("close",_choOnDlgClose);
  }
  contHandoffSeq++;
  contHandoffOptSeq++;
  contHandoffOpen=true;
  contHandoffRes=null;
  contHandoffDirty=false;
  contHandoffState="idle";
  contHandoffOptions=null;
  contHandoffSelTasks.clear();contHandoffSelItems.clear();contHandoffSelEv.clear();
  contHandoffScopeMode=contCurWs?"workstream":"recommended";
  const ta=$("#cho-text"),meta=$("#cho-meta");
  if(ta){ta.disabled=false;ta.value="";ta.placeholder="生成完成后将在此显示可编辑的交接内容";}
  if(meta)meta.innerHTML="";
  _choSyncActions();
  _choSyncModeButtons();
  const pSel=$("#cho-proj"),wSel=$("#cho-ws");
  if(contDemoMode&&contDemoData){
    if(pSel)pSel.innerHTML='<option value="demo_baiyu">'+esc(contDemoData.project.display_name)+'</option>';
    if(wSel)wSel.innerHTML='<option value="">全部工作线</option>';
    try{if(!dlg.open&&dlg.showModal)dlg.showModal();}catch(e){}
    const brief=String(contDemoData.handoff_brief||"");
    contHandoffRes={mode:"project",scope_mode:"recommended",is_demo:true,project_id:"demo_baiyu",project_name:contDemoData.project.display_name,workstream:null,redacted:true,redacted_count:0,budget_tokens:4000,tokens_est:_choEstTokens(brief),trimmed:false,filename:"context-vault-handoff.md",disclaimer:"示例合成数据，不读取或写入真实 Vault。",brief:brief};
    contHandoffState=brief.trim()?"ready":"empty";
    if(ta){ta.disabled=false;ta.value=brief;}
    _choRenderMeta(brief);
    _choSyncActions();
    return;
  }
  if(pSel){
    pSel.innerHTML=contProjects.map(p=>'<option value="'+esc(p.project_id)+'"'+(p.project_id===contCurProjId?" selected":"")+'>'+esc(p.display_name)+'</option>').join("");
  }
  if(wSel){
    const wss=((typeof _contGetWorkstreams==="function")?_contGetWorkstreams(contCurProjId):((contResumeData&&contResumeData.project&&contResumeData.project.project_id===contCurProjId&&contResumeData.project.workstreams)||[])).filter(w=>!w.archived);
    wSel.innerHTML='<option value="">全部工作线</option>'+wss.map(w=>'<option value="'+esc(w.workstream_id)+'"'+(w.workstream_id===contCurWs?" selected":"")+'>'+esc(w.name)+'</option>').join("");
    wSel.value=wss.some(w=>w.workstream_id===contCurWs)?contCurWs:"";
  }
  try{if(!dlg.open&&dlg.showModal)dlg.showModal();}catch(e){}
  if(contCurProjId){
    _choLoadOptions(contCurProjId,contCurWs||"");
    generateContHandoff();
  }
}
function closeContHandoff(){
  _choOnDlgClose();
  const d=$("#cont-ho-dlg");if(d&&d.open&&d.close)d.close();
}
async function generateContHandoff(opts){
  const manualRegen=!!(opts&&opts.manualRegen);
  if(manualRegen&&!await _choConfirmOverwrite())return;
  if(contDemoMode&&contDemoData){
    const brief=String(contDemoData.handoff_brief||"");
    contHandoffRes={mode:"project",scope_mode:"recommended",is_demo:true,project_id:"demo_baiyu",project_name:contDemoData.project.display_name,workstream:null,redacted:true,redacted_count:0,budget_tokens:4000,tokens_est:_choEstTokens(brief),trimmed:false,filename:"context-vault-handoff.md",disclaimer:"示例合成数据，不读取或写入真实 Vault。",brief:brief};
    contHandoffDirty=false;
    contHandoffState=brief.trim()?"ready":"empty";
    const ta=$("#cho-text");if(ta){ta.disabled=false;ta.value=brief;}
    _choRenderMeta(brief);
    _choSyncActions();
    return;
  }
  const pid=String(($("#cho-proj")&&$("#cho-proj").value)||contCurProjId||"");
  if(!pid){toast("请先选择项目",1);return;}
  const ws=String(($("#cho-ws")&&$("#cho-ws").value)||"");
  if(contHandoffScopeMode==="workstream"&&!ws){
    contHandoffSeq++;
    const ta=$("#cho-text");if(ta){ta.disabled=false;ta.value="";ta.placeholder="请先选择一条工作线";}
    contHandoffRes=null;contHandoffDirty=false;contHandoffState="empty";_choSyncActions();
    const meta=$("#cho-meta");if(meta)meta.innerHTML='<span class="chip warn">请选择一条工作线</span>';
    return;
  }
  const confOnly=!!($("#cho-conf-only")&&$("#cho-conf-only").checked);
  const incUnver=!!($("#cho-inc-unver")&&$("#cho-inc-unver").checked);
  const redact=($("#cho-redact")?!!$("#cho-redact").checked:true);
  const budget=+($("#cho-budget")&&$("#cho-budget").value)||4000;
  contHandoffLastParams={proj:pid,ws:ws,budget:budget,confOnly:confOnly,incUnver:incUnver,redact:redact,mode:contHandoffScopeMode};
  const mySeq=++contHandoffSeq;
  const ta=$("#cho-text"),meta=$("#cho-meta");
  contHandoffRes=null;
  contHandoffDirty=false;
  contHandoffState="loading";
  if(ta){ta.disabled=true;ta.value="";ta.placeholder="正在本机组装交接包…";}
  _choRenderMeta("");
  _choSyncActions();
  const payload={
    project_id:pid,
    workstream:ws||null,
    scope_mode:contHandoffScopeMode,
    confirmed_only:confOnly,
    include_unverified:confOnly?false:incUnver,
    redact:redact,
    budget_tokens:budget,
    format:"markdown"
  };
  if(contHandoffScopeMode==="custom"){
    const evArr=[...contHandoffSelEv].map(k=>{const p=k.split("#");return {snapshot_id:p[0],block:+p[1]};});
    payload.include_goal=contHandoffCustomSecs.has("goal");
    payload.include_sections=[...contHandoffCustomSecs];
    payload.selected_task_ids=[...contHandoffSelTasks];
    payload.selected_item_ids=[...contHandoffSelItems];
    payload.selected_evidence=evArr;
  }
  try{
    const r=await _contPost("/handoff/project",payload);
    const dlg=$("#cont-ho-dlg");
    if(mySeq!==contHandoffSeq||(dlg&&dlg.open===false&&!contHandoffOpen))return;
    contHandoffRes=r;
    contHandoffDirty=false;
    const isEmptyCustom=!!(r.explicit_selection&&r.counts&&Number(r.counts.total_items)===0);
    const brief=isEmptyCustom?"":String(r.brief||"");
    if(ta){
      ta.disabled=false;
      ta.value=brief;
      ta.placeholder=isEmptyCustom?"当前未勾选任何交接项，请在上方选择需要分享的内容":"生成完成后将在此显示可编辑的交接内容";
    }
    contHandoffState=brief.trim()?"ready":"empty";
    if(isEmptyCustom&&meta){
      meta.innerHTML='<span class="chip warn">当前未勾选任何交接项（精确模式不会退化为全量交接）</span>';
    }else{
      _choRenderMeta(brief);
    }
    _choSyncActions();
  }catch(e){
    const dlg=$("#cont-ho-dlg");
    if(mySeq!==contHandoffSeq||(dlg&&dlg.open===false&&!contHandoffOpen))return;
    contHandoffRes=null;contHandoffDirty=false;contHandoffState="error";
    if(ta){ta.disabled=true;ta.value="";ta.placeholder="生成失败，请调整条件后重试";}
    if(meta)meta.innerHTML='<span class="chip err">生成失败：'+esc(String(e&&e.message||e))+'</span>';
    _choSyncActions();
    toast("生成交接包失败："+String(e&&e.message||e),1);
  }
}
function buildContHandoffExportObject(){
  // 统一最终分享模型：无论是否手动编辑，严禁透传原始 sections、project_id、project_name、workstream 或文件名元数据
  if(!_choCanShare())return null;
  const ta=$("#cho-text");
  const curTxt=ta?String(ta.value):"";
  if(!curTxt.trim())return null;
  return {
    format:"context-vault-handoff",
    schema_version:1,
    content_markdown:curTxt,
    edited:!!contHandoffDirty,
    char_count:curTxt.length,
    tokens_est:_choEstTokens(curTxt),
    exported_at:new Date().toISOString()
  };
}
async function copyContHandoff(){
  if(!_choCanShare()){toast("当前预览不可分享，请先生成或填写有效内容",1);return;}
  const ta=$("#cho-text");
  const txt=ta?String(ta.value):"";
  if(!txt.trim()){toast("当前内容为空，已阻止复制",1);return;}
  await copyText(txt,"已复制当前预览内容，可粘贴到另一个 AI 新会话继续");
}
function downloadContHandoff(fmt){
  if(!_choCanShare()){toast("当前预览不可导出，请先生成或填写有效内容",1);return;}
  const ta=$("#cho-text");
  const txt=ta?String(ta.value):"";
  if(!txt.trim()){toast("当前内容为空，已阻止导出",1);return;}
  if(fmt==="json"){
    const obj=buildContHandoffExportObject();
    if(!obj)return;
    _evTriggerDownload(JSON.stringify(obj,null,2),"context-vault-handoff.json");
    toast(obj.edited?"已导出编辑后的 JSON 交接包（仅含当前确认正文）":"已导出 JSON 交接包（仅含当前确认正文）");
    return;
  }
  _evTriggerDownload(txt,"context-vault-handoff.md");
  toast("已导出 Markdown 交接包");
}

/* ---------- 设置与运维: 本地 MCP 写入权限控制 ---------- */
async function loadOpsMcpPolicy(){
  const box=$("#ops-policy-box");if(!box)return;
  try{
    const pol=await api("/ops/mcp-policy");
    const dis=(pol.write_mode!=="tasks_only");
    box.innerHTML='<div class="ops-pol-scope"><b>允许连接的 AI 创建和更新待办</b>：默认关闭（最安全）。<br>'+
      '作用范围：仅约束新增的项目/待办工具（<code>vault_project_list</code> / <code>vault_resume</code> / <code>vault_task_*</code> 与 <code>vault_handoff(project_id)</code>）。AI 始终无法修改用户确认、验收状态或本策略。如需关闭，切回“禁用新增写入”并保存即可。</div>'+
      '<div class="cont-hub-form"><select id="ops-pol-mode" aria-label="MCP 写入模式">'+
      '<option value="disabled"'+(dis?" selected":"")+'>禁用新增写入（默认，只读最安全）</option>'+
      '<option value="tasks_only"'+(!dis?" selected":"")+'>仅允许创建与更新待办（tasks_only）</option></select>'+
      '<input type="text" id="ops-pol-allow" value="'+esc((pol.allowed_projects||[]).join(","))+'" placeholder="可选：仅允许的项目 ID（逗号分隔，留空不限）" aria-label="允许的项目 ID">'+
      '<button type="button" class="btn sm" onclick="saveOpsMcpPolicy()">保存策略</button></div>';
  }catch(e){box.innerHTML='<div class="hint">策略读取失败：'+esc(e.message)+'</div>';}
}
async function saveOpsMcpPolicy(){
  const m=($("#ops-pol-mode")&&$("#ops-pol-mode").value)||"disabled";
  const raw=String(($("#ops-pol-allow")&&$("#ops-pol-allow").value)||"");
  const allowed=raw.split(",").map(x=>x.trim()).filter(Boolean);
  try{
    await _contPost("/ops/mcp-policy",{write_mode:m,allowed_projects:allowed});
    toast("已保存本地 MCP 写入策略");
    loadOpsMcpPolicy();
  }catch(e){toast("保存策略失败："+String(e&&e.message||e),1);}
}
