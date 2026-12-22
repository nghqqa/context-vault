/* ================= 项目与工作线管理 + 交给另一个 AI 继续交接对话框 ================= */
async function loadContHub(focusPid){
  const listEl=$("#cont-hub-list"),detEl=$("#cont-hub-detail");
  if(!listEl||!detEl)return;
  try{
    const d=await api("/projects/hub?archived=1&suggestions=1");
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
  }catch(e){listEl.innerHTML=errEmpty("加载项目中心失败："+String(e&&e.message||e),"loadContHub()");}
}
async function renderContHubDetail(pid){
  const detEl=$("#cont-hub-detail");
  if(!detEl||!pid)return;
  try{
    const d=await api("/projects/hub/detail?project_id="+encodeURIComponent(pid));
    const p=d.project,hist=d.history||[];
    const srcs=(p.sources||[]).map(s=>'<div class="cont-src-row"><span class="mono" style="word-break:break-all">'+esc(s.path)+'</span><span class="hint">'+num(s.session_count||0)+' 会话</span>'+(p.is_auto?"":'<button type="button" class="btn xs" data-pid="'+esc(p.project_id)+'" data-p="'+esc(s.path)+'" onclick="contUnlinkPath(this.dataset.pid,this.dataset.p)">解除关联</button>')+'</div>').join("")||'<div class="hint">尚未绑定目录</div>';
    const wss=(p.workstreams||[]).map(w=>'<div class="cont-src-row"><b>'+esc(w.name)+'</b><span class="chip '+(w.status==="paused"?"warn":(w.status==="completed"?"ok":""))+'">'+esc(w.status)+'</span><div class="cont-item-acts"><button type="button" class="btn xs" onclick="contSetWsStatus(\''+esc(w.workstream_id)+'\',\'active\',\''+esc(p.project_id)+'\')">活跃</button><button type="button" class="btn xs" onclick="contSetWsStatus(\''+esc(w.workstream_id)+'\',\'paused\',\''+esc(p.project_id)+'\')">暂停</button><button type="button" class="btn xs" onclick="contSetWsStatus(\''+esc(w.workstream_id)+'\',\'completed\',\''+esc(p.project_id)+'\')">完成</button></div></div>').join("")||'<div class="hint">暂无工作线（可按研发/研究/官网等拆分）</div>';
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
  }catch(e){detEl.innerHTML=errEmpty("加载项目详情失败："+String(e&&e.message||e),"loadContHub('"+esc(pid)+"')");}
}
async function contCreateProjSubmit(){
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

/* ---------- 对话框: 交给另一个 AI 继续 ---------- */
function openContHandoff(){
  const dlg=$("#cont-ho-dlg");if(!dlg)return;
  const pSel=$("#cho-proj"),wSel=$("#cho-ws");
  if(pSel){
    pSel.innerHTML=contProjects.map(p=>'<option value="'+esc(p.project_id)+'"'+(p.project_id===contCurProjId?" selected":"")+'>'+esc(p.display_name)+'</option>').join("");
  }
  if(wSel){
    const wss=(contResumeData&&contResumeData.project&&contResumeData.project.project_id===contCurProjId&&contResumeData.project.workstreams)||[];
    wSel.innerHTML='<option value="">全部工作线</option>'+wss.filter(w=>!w.archived).map(w=>'<option value="'+esc(w.workstream_id)+'"'+(w.workstream_id===contCurWs?" selected":"")+'>'+esc(w.name)+'</option>').join("");
  }
  try{if(!dlg.open&&dlg.showModal)dlg.showModal();}catch(e){}
  if(contCurProjId)generateContHandoff();
}
function closeContHandoff(){const d=$("#cont-ho-dlg");if(d&&d.open&&d.close)d.close();}
async function generateContHandoff(){
  const pid=String(($("#cho-proj")&&$("#cho-proj").value)||contCurProjId||"");
  if(!pid){toast("请先选择项目",1);return;}
  const ws=String(($("#cho-ws")&&$("#cho-ws").value)||"");
  const confOnly=!!($("#cho-conf-only")&&$("#cho-conf-only").checked);
  const incUnver=!!($("#cho-inc-unver")&&$("#cho-inc-unver").checked);
  const redact=($("#cho-redact")?!!$("#cho-redact").checked:true);
  const budget=+($("#cho-budget")&&$("#cho-budget").value)||4000;
  const ta=$("#cho-text"),meta=$("#cho-meta"),cp=$("#cho-copy-btn"),dl=$("#cho-dl-btn"),dlj=$("#cho-dl-json-btn");
  if(ta)ta.value="正在本机组装交接包…";
  try{
    const r=await _contPost("/handoff/project",{
      project_id:pid,workstream:ws||null,confirmed_only:confOnly,include_unverified:confOnly?false:incUnver,redact:redact,budget_tokens:budget,format:"markdown"
    });
    contHandoffRes=r;
    if(ta)ta.value=String(r.brief||"");
    if(meta){
      meta.innerHTML='<span class="chip">约 '+num(r.tokens_est||0)+' / '+num(r.budget_tokens||4000)+' tokens</span>'+
        (r.redacted?'<span class="chip ok">已开启脱敏（替换 '+num(r.redacted_count||0)+' 处）</span>':'<span class="chip warn">未开启脱敏</span>')+
        (r.trimmed?'<span class="chip warn">已按预算裁剪</span>':"");
    }
    if(cp)cp.disabled=!r.brief;
    if(dl)dl.disabled=!r.brief;
    if(dlj)dlj.disabled=!r.brief;
  }catch(e){
    contHandoffRes=null;
    if(ta)ta.value="生成失败："+String(e&&e.message||e);
    toast("生成交接包失败："+String(e&&e.message||e),1);
  }
}
async function copyContHandoff(){
  const ta=$("#cho-text"),txt=String((ta&&ta.value)||(contHandoffRes&&contHandoffRes.brief)||"");
  if(!txt)return;
  await copyText(txt,"已复制交接包，可粘贴到另一个 AI 新会话继续");
}
function downloadContHandoff(fmt){
  const ta=$("#cho-text");
  if(fmt==="json"&&contHandoffRes){
    _evTriggerDownload(JSON.stringify(contHandoffRes,null,2),(contHandoffRes.filename||"context-vault-handoff.md").replace(/\.md$/,".json"));
    toast("已导出 JSON 交接包");return;
  }
  const txt=String((ta&&ta.value)||(contHandoffRes&&contHandoffRes.brief)||"");
  if(!txt)return;
  _evTriggerDownload(txt,(contHandoffRes&&contHandoffRes.filename)||"context-vault-handoff.md");
  toast("已导出 Markdown 交接包");
}

/* ---------- 设置与运维: 本地 MCP 写入权限控制 ---------- */
async function loadOpsMcpPolicy(){
  const box=$("#ops-policy-box");if(!box)return;
  try{
    const pol=await api("/ops/mcp-policy");
    const dis=(pol.write_mode!=="tasks_only");
    box.innerHTML='<div class="hint" style="margin-bottom:8px">控制外部 AI 客户端通过新增 MCP 工具（<code>vault_task_create</code> / <code>vault_task_update</code>）写入待办的权限。用户确认与验收状态始终不允许 AI 修改。</div>'+
      '<div class="cont-hub-form"><select id="ops-pol-mode" aria-label="MCP 写入模式">'+
      '<option value="disabled"'+(dis?" selected":"")+'>禁用新增写入（默认，只读最安全）</option>'+
      '<option value="tasks_only"'+(!dis?" selected":"")+'>仅允许待办写入（tasks_only）</option></select>'+
      '<input type="text" id="ops-pol-allow" value="'+esc((pol.allowed_projects||[]).join(","))+'" placeholder="可选：允许项目 ID（逗号分隔，留空不限）" aria-label="允许的项目 ID">'+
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
