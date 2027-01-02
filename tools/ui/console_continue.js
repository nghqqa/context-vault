/* ================= 继续工作中心 (v0.19.0 Continue Work — RC2 精修版) ================= */
let contProjects=[],contCurProjId="",contCurWs="",contSubTab="home",contResumeData=null,contWsCache={},contTaskFilter="all",contProgKind="all",contProgShowHist=false,contHandoffRes=null,contDemoMode=false,contDemoData=null;
const contSeq=seqGuard(),contTasksSeq=seqGuard(),contProgSeq=seqGuard(),contWsSeq=seqGuard();
const CONT_TASK_LBL={todo:"待处理",in_progress:"进行中",blocked:"已阻塞",paused:"已暂停",done:"已完成",cancelled:"已取消"};
const CONT_VER_LBL={unverified:"未验证",partial:"部分验证",verified:"已验证",failed:"验证失败"};
const CONT_ACC_LBL={pending:"待验收",accepted:"已验收",rejected:"已驳回"};
const CONT_KIND_LBL={requirement:"用户要求",proposal:"AI 建议",execution_report:"执行汇报",verification:"验证证据",acceptance:"用户验收",decision:"重要决定",blocker:"当前阻塞",failure:"失败方法",next_step:"下一步计划"};
const CONT_REVIEW_LBL={candidate:"候选·待确认",confirmed:"已确认",rejected:"已驳回",superseded:"已被替代"};
const CONT_PRIO_LBL={low:"低",normal:"普通",high:"高",critical:"紧急"};

function _contPost(url,body){
  return api(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body||{})});
}
function _contDemoGuard(){
  if(contDemoMode){toast("示例模式仅作只读预览，退出后可在真实项目中修改");return true;}
  return false;
}
function _contOpenSource(sid,blk){
  if(contDemoMode){toast("示例数据不包含本机原始快照");return;}
  if(!sid||!/^cv_[0-9a-f]{8,64}$/i.test(String(sid))){toast("该记录暂无可打开的原始快照",1);return;}
  if(typeof snapDetail==="function"){
    const opts=(blk!=null&&!isNaN(+blk))?{view:"msg",focusBlock:+blk,focusEnd:+blk}:{view:"msg"};
    snapDetail(String(sid),"",opts);
  }
}
function _contSrcBtn(sid,blk,missing){
  if(!sid)return '<span class="hint mono">'+(contDemoMode?"示例记录":"手动记录")+'</span>';
  if(missing)return '<span class="chip err" title="引用的原始快照当前不存在">来源快照缺失</span>';
  const lbl=(blk!=null&&!isNaN(+blk))?("来源 #"+(+blk+1)):"查看来源";
  return '<button type="button" class="linklike cont-src-btn" data-sid="'+esc(sid)+'" data-blk="'+(blk!=null?esc(blk):"")+'" onclick="_contOpenSource(this.dataset.sid,this.dataset.blk===\'\'?null:+this.dataset.blk)">'+esc(lbl)+'</button>';
}
async function enterContDemoMode(){
  try{
    const d=await api("/continue/demo");
    if(!d||!d.is_demo)return;
    contDemoMode=true;
    contDemoData=d;
    contCurWs="";
    _contSyncProjSelect();
    setContSubTab("home");
    toast("已进入示例体验（完全合成数据，不读写你的真实 Vault）");
  }catch(e){toast("无法打开示例项目："+String(e&&e.message||e),1);}
}
function exitContDemoMode(){
  contDemoMode=false;
  contDemoData=null;
  contCurWs="";
  _contSyncProjSelect();
  loadContinueBoot(true);
  toast("已退出示例模式，返回真实工作区");
}
function _contDemoBanner(){
  if(!contDemoMode)return "";
  return '<div class="cont-demo-bar" role="status"><span><b>示例体验模式</b> · 正在预览合成项目「白隅摄影工作室」，未读取或写入任何真实数据。</span>'+
    '<button type="button" class="btn sm" onclick="exitContDemoMode()">退出示例</button></div>';
}
function setContSubTab(tab,opts){
  const o=opts||{};
  const valid=["home","tasks","progress","timeline","hub"];
  contSubTab=valid.includes(tab)?tab:"home";
  valid.forEach(k=>{
    const btn=$("#cont-sub-"+k);
    const pane=$("#cont-pane-"+k);
    if(btn){const on=k===contSubTab;btn.classList.toggle("on",on);btn.setAttribute("aria-selected",on?"true":"false");}
    if(pane)pane.hidden=(k!==contSubTab);
  });
  if(typeof syncTablistOf==="function"&&$("#cont-sub-"+contSubTab))syncTablistOf($("#cont-sub-"+contSubTab));
  const hh=$("#cont-hero-handoff-btn");
  if(hh)hh.hidden=(contSubTab==="home");
  if(o.skipLoad)return;
  if(contSubTab==="home")loadContinueHome();
  else if(contSubTab==="tasks")loadContTasks();
  else if(contSubTab==="progress")loadContProgress();
  else if(contSubTab==="timeline"){if(typeof loadAutotrackTimeline==="function")loadAutotrackTimeline();}
  else if(contSubTab==="hub")loadContHub();
}
function _contSyncProjSelect(){
  const sel=$("#cont-proj-sel");
  if(!sel)return;
  if(contDemoMode&&contDemoData&&contDemoData.project){
    sel.disabled=true;
    sel.innerHTML='<option value="demo_baiyu">'+esc(contDemoData.project.display_name)+'</option>';
    return;
  }
  if(!contProjects.length){
    sel.innerHTML='<option value="">暂无项目</option>';
    sel.disabled=true;
    return;
  }
  sel.disabled=false;
  sel.innerHTML=contProjects.map(p=>{
    const tag=p.is_auto?" · 自动识别":"";
    return '<option value="'+esc(p.project_id)+'"'+(p.project_id===contCurProjId?" selected":"")+'>'+esc(p.display_name+tag)+'</option>';
  }).join("");
}
async function loadContinueBoot(keepProject){
  if(contDemoMode){_contSyncProjSelect();await loadContinueHome();return;}
  try{
    const d=await api("/continue/projects");
    contProjects=(d&&Array.isArray(d.projects))?d.projects:[];
  }catch(e){
    const box=$("#cont-home-body");
    if(box)box.innerHTML=errEmpty("加载项目列表失败："+String(e&&e.message||e),"loadContinueBoot()");
    return;
  }
  if(!keepProject||!contProjects.some(p=>p.project_id===contCurProjId)){
    contCurProjId=contProjects.length?contProjects[0].project_id:"";
    contCurWs="";
  }
  _contSyncProjSelect();
  if(contSubTab==="home")await loadContinueHome();
  else if(contSubTab==="tasks"){_contRefreshProjectWs(contCurProjId);await loadContTasks();}
  else if(contSubTab==="progress"){_contRefreshProjectWs(contCurProjId);await loadContProgress();}
  else if(contSubTab==="timeline"){_contRefreshProjectWs(contCurProjId);if(typeof loadAutotrackTimeline==="function")await loadAutotrackTimeline();}
  else if(contSubTab==="hub")await loadContHub();
}
function _contGetWorkstreams(pid){
  if(contDemoMode&&contDemoData&&contDemoData.project&&Array.isArray(contDemoData.project.workstreams)){
    return contDemoData.project.workstreams;
  }
  const p=String(pid||"");
  if(!p)return [];
  if(contResumeData&&contResumeData.project&&contResumeData.project.project_id===p&&Array.isArray(contResumeData.project.workstreams)){
    return contResumeData.project.workstreams;
  }
  if(Array.isArray(contWsCache[p]))return contWsCache[p];
  return [];
}
function _contSyncTaskWsSelect(pid){
  const wsSel=$("#cont-new-task-ws");
  if(!wsSel)return;
  const prev=String(wsSel.value||"");
  const wss=_contGetWorkstreams(pid).filter(w=>!w.archived);
  wsSel.innerHTML='<option value="">不限工作线</option>'+wss.map(w=>'<option value="'+esc(w.workstream_id)+'">'+esc(w.name)+'</option>').join("");
  wsSel.value=wss.some(w=>w.workstream_id===prev)?prev:"";
}
async function _contRefreshProjectWs(pid){
  const p=String(pid||"");
  if(contDemoMode)return;
  if(!p){_contRenderWsBar(null,"");_contSyncTaskWsSelect("");return;}
  if(Array.isArray(contWsCache[p])){
    _contRenderWsBar({workstreams:contWsCache[p]},contCurWs);
    _contSyncTaskWsSelect(p);
  }else{
    _contRenderWsBar(null,"");
    _contSyncTaskWsSelect(p);
  }
  try{
    const d=await contWsSeq(()=>api("/projects/hub/detail?project_id="+encodeURIComponent(p)));
    if(contDemoMode||p!==contCurProjId)return;
    const wss=(d&&d.project&&Array.isArray(d.project.workstreams))?d.project.workstreams:[];
    contWsCache[p]=wss;
    if(contResumeData&&contResumeData.project&&contResumeData.project.project_id===p){
      contResumeData.project.workstreams=wss;
    }
    _contRenderWsBar({workstreams:wss},contCurWs);
    _contSyncTaskWsSelect(p);
  }catch(e){
    if(e&&e.stale)return;
  }
}
function onContProjectChange(pid){
  if(contDemoMode)return;
  contCurProjId=String(pid||"");
  contCurWs="";
  if(contResumeData&&contResumeData.project&&contResumeData.project.project_id!==contCurProjId){
    contResumeData=null;
  }
  _contRenderWsBar(contCurProjId&&Array.isArray(contWsCache[contCurProjId])?{workstreams:contWsCache[contCurProjId]}:null,"");
  _contSyncTaskWsSelect(contCurProjId);
  if(contSubTab==="home")loadContinueHome();
  else if(contSubTab==="tasks"){_contRefreshProjectWs(contCurProjId);loadContTasks();}
  else if(contSubTab==="progress"){_contRefreshProjectWs(contCurProjId);loadContProgress();}
  else if(contSubTab==="timeline"){_contRefreshProjectWs(contCurProjId);if(typeof loadAutotrackTimeline==="function")loadAutotrackTimeline();}
  else if(contSubTab==="hub")loadContHub(contCurProjId);
}
function onContWsChange(wsId){
  contCurWs=String(wsId||"");
  if(contSubTab==="home")loadContinueHome();
  else if(contSubTab==="tasks")loadContTasks();
  else if(contSubTab==="progress")loadContProgress();
  else if(contSubTab==="timeline"){if(typeof loadAutotrackTimeline==="function")loadAutotrackTimeline();}
}
function _contRenderWsBar(proj,activeWs){
  const el=$("#cont-ws-bar");
  if(!el)return;
  const wss=(proj&&Array.isArray(proj.workstreams))?proj.workstreams.filter(w=>!w.archived):[];
  if(!wss.length){el.innerHTML="";el.hidden=true;return;}
  el.hidden=false;
  const btns=['<button type="button" class="pill-btn'+(activeWs?"":" on")+'" onclick="onContWsChange(\'\')">全部工作线</button>'];
  wss.forEach(w=>{
    const stTag=w.status==="paused"?' <span class="cont-ws-tag">暂停</span>':(w.status==="completed"?' <span class="cont-ws-tag ok">完成</span>':"");
    btns.push('<button type="button" class="pill-btn'+(activeWs===w.workstream_id?" on":"")+'" data-ws="'+esc(w.workstream_id)+'" onclick="onContWsChange(this.dataset.ws)">'+esc(w.name)+stTag+'</button>');
  });
  el.innerHTML=btns.join("");
}

/* ---------- 视图 1: 继续工作首页 (4 层信息架构) ---------- */
function _contRenderTaskLine(t,mode){
  const wsTag=t.workstream_name?'<span class="cont-meta-chip">'+esc(t.workstream_name)+'</span>':"";
  const prioTag=(t.priority==="critical")?'<span class="chip err">紧急</span>':(t.priority==="high"?'<span class="chip warn">高优</span>':"");
  let statusHint="";
  if(mode==="done"){
    if(t.acceptance_status==="accepted")statusHint='<span class="chip ok">已验收</span>';
    else if(t.verification_status==="verified")statusHint='<span class="chip">已验证·待验收</span>';
    else statusHint='<span class="chip">未附验证</span>';
  }else if(mode==="blocked"){
    statusHint=t.blocked_reason?'<div class="cont-row-sub is-err">原因：'+esc(t.blocked_reason)+'</div>':"";
  }else if(t.user_confirmed){
    statusHint='<span class="chip ok">已确认</span>';
  }
  const acts=[];
  if(!contDemoMode){
    if(mode==="in_progress"||mode==="todo"){
      acts.push('<button type="button" class="btn xs" onclick="contQuickTask(\''+esc(t.task_id)+'\',\'done\','+t.revision+')">完成</button>');
      acts.push('<button type="button" class="btn xs" onclick="contPromptBlock(\''+esc(t.task_id)+'\','+t.revision+')">阻塞</button>');
    }else if(mode==="blocked"||mode==="paused"){
      acts.push('<button type="button" class="btn xs" onclick="contQuickTask(\''+esc(t.task_id)+'\',\'in_progress\','+t.revision+')">继续</button>');
    }else if(mode==="done"){
      acts.push('<button type="button" class="btn xs" onclick="contReopenTask(\''+esc(t.task_id)+'\','+t.revision+')">重开</button>');
    }
  }
  return '<div class="cont-item">'+
    '<div class="cont-item-main">'+
      '<div class="cont-item-title">'+esc(t.title)+' '+wsTag+prioTag+(mode==="done"?" "+statusHint:(t.user_confirmed?" "+statusHint:""))+'</div>'+
      (mode==="blocked"?statusHint:"")+
      '<div class="cont-item-meta">'+_contSrcBtn(t.source_snapshot,t.source_block,t.source_missing)+(t.updated_at?' · <span>'+esc(frel(t.updated_at))+'</span>':"")+'</div>'+
    '</div>'+
    (acts.length?'<div class="cont-item-acts">'+acts.join("")+'</div>':"")+
  '</div>';
}
function _contRenderHomeFromState(d){
  const box=$("#cont-home-body");
  if(!box)return;
  contResumeData=d;
  const proj=d.project,c=d.counts||{};
  if(proj&&proj.project_id&&Array.isArray(proj.workstreams)){
    contWsCache[proj.project_id]=proj.workstreams;
  }
  _contRenderWsBar(proj,contCurWs);
  _contSyncTaskWsSelect(proj&&proj.project_id);
  const metaParts=[
    d.last_activity_at?("最近活动 "+esc(frel(d.last_activity_at))):"暂无活动时间",
    num(c.sessions||0)+" 个会话",
    (c.workstreams||0)+" 条工作线"
  ];
  const warns=(d.continuity_warnings||[]).filter(w=>w.indexOf("暂停中的工作线")!==0)
    .map(w=>'<div class="cont-warn-line">'+WARN+'<span>'+esc(w)+'</span></div>').join("");
  const pausedWs=d.paused_workstreams||[];
  const pausedNote=pausedWs.length?('<div class="cont-calm-note"><span>已暂停的工作线：<b>'+esc(pausedWs.join("、"))+'</b>（不会混入待执行列表，也不会自动建议重启）</span></div>'):"";

  // 第 1 层: 继续上次工作摘要
  const sumTxt=d.resume_summary||(d.has_sufficient_info?"已记录项目上下文，可从下方待办或对话继续。":"暂未记录足够进度信息，可直接查看原始对话或添加一条待办。");
  const summaryHtml=
    '<section class="cont-summary-card" aria-label="项目恢复摘要">'+
      '<div class="cont-sum-main">'+
        '<div class="cont-sum-top"><b class="cont-proj-name">'+esc(proj.display_name)+'</b>'+(d.workstream?'<span class="chip">'+esc(d.workstream.name)+'</span>':'')+'</div>'+
        '<p class="cont-sum-line">'+esc(sumTxt)+'</p>'+
        '<div class="cont-sum-meta">'+metaParts.map(m=>'<span class="cont-pm-seg">'+m+'</span>').join("")+'</div>'+
      '</div>'+
      '<div class="cont-sum-acts">'+
        '<button type="button" class="btn sm primary" onclick="openContHandoff()">交给另一个 AI 继续</button>'+
        '<button type="button" class="btn sm" onclick="setContSubTab(\'tasks\')">查看待办</button>'+
      '</div>'+
    '</section>';

  // 第 2 层: 当前进度（正在进行 / 当前阻塞 / 等待处理） + 待你确认
  const progGroups=[];
  if((d.in_progress||[]).length)progGroups.push('<div class="cont-grp"><div class="cont-grp-h">正在进行</div>'+d.in_progress.map(t=>_contRenderTaskLine(t,"in_progress")).join("")+'</div>');
  if((d.blockers||[]).length)progGroups.push('<div class="cont-grp"><div class="cont-grp-h is-err">当前阻塞（需优先处理）</div>'+d.blockers.map(b=>{
    const sub=b.source_type==="task"?('<div class="cont-row-sub">任务：'+esc(b.title||"")+(b.workstream_name?' · '+esc(b.workstream_name):"")+'</div>'):"";
    const act=b.source_type==="task"?('<div class="cont-item-acts"><button type="button" class="btn xs" onclick="setContSubTab(\'tasks\')">处理</button></div>'):"";
    return '<div class="cont-item"><div class="cont-item-main"><div class="cont-item-title">'+esc(b.text)+'</div>'+sub+'<div class="cont-item-meta">'+_contSrcBtn(b.source_snapshot,b.source_block,false)+'</div></div>'+act+'</div>';
  }).join("")+'</div>');
  if((d.todo_items||[]).length)progGroups.push('<div class="cont-grp"><div class="cont-grp-h">等待处理</div>'+d.todo_items.slice(0,5).map(t=>_contRenderTaskLine(t,"todo")).join("")+'</div>');
  const progHtml=progGroups.length?progGroups.join(""):'<div class="cont-quiet-empty">当前没有正在进行或阻塞的任务 · <button type="button" class="linklike" onclick="setContSubTab(\'tasks\')">添加一条待办 →</button></div>';

  const pends=d.pending_confirmations||[];
  const pendHtml=pends.length?pends.slice(0,5).map(x=>'<div class="cont-side-row"><div class="cont-side-txt"><span class="chip">'+esc(CONT_KIND_LBL[x.kind]||x.kind)+'</span> '+esc(x.content)+(x.confidence_note?'<div class="cont-row-sub">'+esc(x.confidence_note)+'</div>':"")+'<div class="cont-item-meta">'+(x.is_quoted_or_pasted?'<span class="chip warn">引用/粘贴</span> ':'')+_contSrcBtn(x.source_snapshot,x.source_block,false)+'</div>'+(contDemoMode?"":'<div class="cont-inline-acts"><button type="button" class="btn xs" onclick="contReviewItem(\''+esc(x.item_id)+'\',\'confirm\')">确认</button><button type="button" class="btn xs" onclick="contReviewItem(\''+esc(x.item_id)+'\',\'reject\')">驳回</button></div>')+'</div></div>').join(""):'<div class="cont-quiet-empty">没有等待确认的候选项</div>';

  // 第 3 层: 辅助信息（上次对话 / 重要决定 / 最近完成 / 下一步）
  const lt=d.last_turn;
  let turnHtml="";
  if(lt){
    const uHtml=lt.user?'<div class="cont-turn-blk"><div class="cont-turn-lbl">你提出的要求 <span class="hint mono">#'+(+lt.user.block+1)+'</span></div><p>'+esc(lt.user.text)+(lt.user.truncated?"…":"")+'</p></div>':'<div class="cont-turn-blk"><div class="cont-turn-lbl">你提出的要求</div><p class="hint">暂未记录</p></div>';
    const aHtml=lt.assistant?'<div class="cont-turn-blk"><div class="cont-turn-lbl">AI 的最后回复 <span class="hint mono">#'+(+lt.assistant.block+1)+'</span></div><p>'+esc(lt.assistant.text)+(lt.assistant.truncated?"…":"")+'</p></div>':'<div class="cont-turn-blk is-unanswered"><div class="cont-turn-lbl">AI 的最后回复</div><p class="hint">尚无回复（不会借用上一轮回答）</p></div>';
    turnHtml='<div class="cont-turn-head"><span class="chip">'+esc(lt.agent||"?")+'</span><span class="hint">'+esc(ftime(lt.created_at))+'</span>'+(lt.snapshot_id?'<button type="button" class="btn xs" style="margin-left:auto" onclick="_contOpenSource(\''+esc(lt.snapshot_id)+'\',null)">查看原始会话</button>':"")+'</div>'+uHtml+aHtml;
  }else{
    turnHtml='<div class="cont-quiet-empty">该项目暂未关联对话快照</div>';
  }
  const doneHtml=(d.recent_done||[]).length?'<div class="cont-grp">'+d.recent_done.slice(0,4).map(t=>_contRenderTaskLine(t,"done")).join("")+'</div>':"";
  const pausedTaskHtml=(d.paused_items||[]).length?'<div class="cont-grp"><div class="cont-grp-h">已暂停的任务（不计入待执行）</div>'+d.paused_items.slice(0,3).map(t=>_contRenderTaskLine(t,"paused")).join("")+'</div>':"";
  const decs=(d.decisions||[]).concat((d.requirements||[]).slice(0,3));
  const decHtml=decs.length?decs.slice(0,5).map(x=>'<div class="cont-side-row"><div class="cont-side-txt"><span class="cont-meta-chip">'+esc(CONT_KIND_LBL[x.kind]||x.kind)+'</span> '+esc(x.content)+'<div class="cont-item-meta">'+_contSrcBtn(x.source_snapshot,x.source_block,false)+'</div></div></div>').join(""):'<div class="cont-quiet-empty">暂未记录已确认决定</div>';
  const nexts=d.next_steps||[];
  const nextHtml=nexts.length?nexts.map(x=>'<div class="cont-side-row"><div class="cont-side-txt">'+esc(x.content)+'<div class="cont-item-meta">'+_contSrcBtn(x.source_snapshot,x.source_block,false)+'</div></div></div>').join(""):'<div class="cont-quiet-empty">尚无明确下一步</div>';

  const atSection=(typeof _atRenderHomeSection==="function")?_atRenderHomeSection(d):"";
  box.innerHTML=
    _contDemoBanner()+
    summaryHtml+
    pausedNote+
    warns+
    atSection+
    '<div class="cont-grid">'+
      '<div class="cont-main-col">'+
        '<section class="cont-panel"><div class="cont-panel-h"><h3>当前进度</h3><button type="button" class="ch-link" onclick="setContSubTab(\'tasks\')">管理待办 →</button></div>'+progHtml+doneHtml+pausedTaskHtml+'</section>'+
        '<section class="cont-panel"><div class="cont-panel-h"><h3>上次对话</h3><span class="hint">仅作历史摘录，不代表新授权或验收</span></div>'+turnHtml+'</section>'+
      '</div>'+
      '<div class="cont-side-col">'+
        '<section class="cont-panel"><div class="cont-panel-h"><h3>待你确认'+(pends.length?' ('+pends.length+')':'')+'</h3></div>'+pendHtml+'</section>'+
        '<section class="cont-panel"><div class="cont-panel-h"><h3>重要决定与要求</h3><button type="button" class="ch-link" onclick="setContSubTab(\'progress\')">需求追踪 →</button></div>'+decHtml+'</section>'+
        '<section class="cont-panel"><div class="cont-panel-h"><h3>下一步已有计划</h3></div>'+nextHtml+'</section>'+
        '<div class="cont-adv-link"><button type="button" class="linklike hint" onclick="setContSubTab(\'hub\')">高级管理：项目目录、工作线与关联历史 →</button></div>'+
      '</div>'+
    '</div>';
}
async function loadContinueHome(){
  const box=$("#cont-home-body");
  if(!box)return;
  if(contDemoMode&&contDemoData){
    const st=contDemoData;
    if(contCurWs){
      const ws=(st.project.workstreams||[]).find(w=>w.workstream_id===contCurWs);
      const filt={
        ...st,
        workstream:ws||null,
        in_progress:(st.in_progress||[]).filter(t=>t.workstream_id===contCurWs),
        todo_items:(st.todo_items||[]).filter(t=>t.workstream_id===contCurWs),
        recent_done:(st.recent_done||[]).filter(t=>t.workstream_id===contCurWs),
        paused_items:(st.paused_items||[]).filter(t=>t.workstream_id===contCurWs),
        blockers:(st.blockers||[]).filter(b=>!ws||b.workstream_name===ws.name),
      };
      _contRenderHomeFromState(filt);
      return;
    }
    _contRenderHomeFromState(st);
    return;
  }
  if(!contCurProjId){
    _contRenderWsBar(null,"");
    box.innerHTML=
      '<div class="cont-onboard" aria-label="首次使用引导">'+
        '<div class="cont-onboard-h">'+
          '<h2>欢迎使用 Context Vault</h2>'+
          '<p>找回以前的 AI 对话，从上次停下的地方继续。全程本机运行，无需账号、无需配置 API Key。</p>'+
        '</div>'+
        '<div class="cont-onboard-grid">'+
          '<div class="cont-ob-card"><b>1. 同步已有 AI 对话</b><p>只读扫描本机 Claude Code、Codex、ZCode、Antigravity 等会话，30 秒内自动按项目归组。</p><button type="button" class="btn sm primary" onclick="syncVaultNow()">立即同步本机会话</button></div>'+
          '<div class="cont-ob-card"><b>2. 一键接入本机 AI 工具</b><p>自动探测本机 Claude Code / Codex / Cursor / Antigravity，一键接入 MCP 与自动保缓存续接插件。</p><button type="button" class="btn sm" onclick="setTab(\'ops\')">立即配置 MCP 与插件</button></div>'+
          '<div class="cont-ob-card"><b>3. 体验示例或新建项目</b><p>用合成的「白隅摄影工作室」预览进度与交接包（不写入真实数据），或直接建档开启新项目。</p><div style="display:flex;gap:6px;flex-wrap:wrap"><button type="button" class="btn sm" onclick="enterContDemoMode()">预览示例项目</button><button type="button" class="btn sm" onclick="setContSubTab(\'hub\')">新建项目</button></div></div>'+
        '</div>'+
        '<div class="cont-ob-foot">AI 可以换，进度不用重来 · 无需学习 CLI 或 MCP 即可开始使用。</div>'+
      '</div>';
    return;
  }
  box.innerHTML='<div class="skel" style="width:45%;height:20px;margin-bottom:12px"></div><div class="skel" style="width:100%;height:140px"></div>';
  try{
    const qs="project="+encodeURIComponent(contCurProjId)+(contCurWs?"&workstream="+encodeURIComponent(contCurWs):"")+"&limit=2";
    const d=await contSeq(()=>api("/continue/resume?"+qs));
    if(!d||d.empty_vault||!d.project){
      box.innerHTML='<div class="empty">暂无可恢复的项目进度</div>';return;
    }
    _contRenderHomeFromState(d);
  }catch(e){
    if(e&&e.stale)return;
    box.innerHTML=errEmpty("加载项目进度失败："+String(e&&e.message||e),"loadContinueHome()");
  }
}
async function contQuickTask(tid,status,rev){
  if(_contDemoGuard())return;
  try{
    await _contPost("/tasks/update",{task_id:tid,status:status,expected_revision:rev});
    toast("任务已更新为「"+(CONT_TASK_LBL[status]||status)+"」");
    if(contSubTab==="home")loadContinueHome();else loadContTasks();
  }catch(e){toast("更新失败："+String(e&&e.message||e),1);}
}
async function contPromptBlock(tid,rev){
  if(_contDemoGuard())return;
  const reason=typeof prompt==="function"?prompt("可选：简要说明当前阻塞原因",""):null;
  if(reason===null)return;
  try{
    await _contPost("/tasks/update",{task_id:tid,status:"blocked",blocked_reason:String(reason||""),expected_revision:rev});
    toast("已标记为阻塞");
    if(contSubTab==="home")loadContinueHome();else loadContTasks();
  }catch(e){toast("更新失败："+String(e&&e.message||e),1);}
}
async function contReopenTask(tid,rev){
  if(_contDemoGuard())return;
  try{
    await _contPost("/tasks/reopen",{task_id:tid,expected_revision:rev,status:"todo"});
    toast("任务已重新打开");
    if(contSubTab==="home")loadContinueHome();else loadContTasks();
  }catch(e){toast("重开失败："+String(e&&e.message||e),1);}
}
async function contReviewItem(iid,action){
  if(_contDemoGuard())return;
  try{
    await _contPost("/progress/review",{item_id:iid,action:action});
    toast(action==="confirm"?"已确认记录":action==="reject"?"已驳回候选":"已回退状态");
    if(contSubTab==="home")loadContinueHome();else loadContProgress();
  }catch(e){toast("操作失败："+String(e&&e.message||e),1);}
}

/* ---------- 视图 2: 共享待办 ---------- */
function setContTaskFilter(st){
  contTaskFilter=String(st||"all");
  $$("#cont-task-filters button").forEach(b=>b.classList.toggle("on",b.dataset.s===contTaskFilter));
  loadContTasks();
}
function _contRenderTaskRows(box,rows){
  if(!rows.length){box.innerHTML=_contDemoBanner()+'<div class="cont-quiet-empty">当前筛选条件下暂无待办任务</div>';return;}
  box.innerHTML=_contDemoBanner()+rows.map(t=>{
    const acts=[];
    if(!contDemoMode){
      if(t.status==="todo")acts.push('<button type="button" class="btn xs" onclick="contQuickTask(\''+esc(t.task_id)+'\',\'in_progress\','+t.revision+')">开始</button>');
      if(t.status!=="done"&&t.status!=="cancelled")acts.push('<button type="button" class="btn xs" onclick="contQuickTask(\''+esc(t.task_id)+'\',\'done\','+t.revision+')">完成</button>');
      if(t.status==="todo"||t.status==="in_progress")acts.push('<button type="button" class="btn xs" onclick="contPromptBlock(\''+esc(t.task_id)+'\','+t.revision+')">阻塞</button>');
      if(t.status==="todo"||t.status==="in_progress")acts.push('<button type="button" class="btn xs" onclick="contQuickTask(\''+esc(t.task_id)+'\',\'paused\','+t.revision+')">暂停</button>');
      if(t.status==="blocked"||t.status==="paused")acts.push('<button type="button" class="btn xs" onclick="contQuickTask(\''+esc(t.task_id)+'\',\'in_progress\','+t.revision+')">继续</button>');
      if(t.status==="done"||t.status==="cancelled")acts.push('<button type="button" class="btn xs" onclick="contReopenTask(\''+esc(t.task_id)+'\','+t.revision+')">重开</button>');
      acts.push('<button type="button" class="btn xs" id="ctask-hbtn-'+esc(t.task_id)+'" aria-expanded="false" onclick="contToggleTaskHist(\''+esc(t.task_id)+'\')">历史</button>');
    }
    return '<div class="cont-row-card" id="ctask-'+esc(t.task_id)+'">'+
      '<div class="cont-item">'+
        '<div class="cont-item-main">'+
          '<div class="cont-item-title"><span class="chip '+(t.status==="blocked"?"err":t.status==="done"?"ok":t.status==="paused"?"warn":"")+'">'+esc(CONT_TASK_LBL[t.status]||t.status)+'</span> '+esc(t.title)+(t.workstream_name?' <span class="cont-meta-chip">'+esc(t.workstream_name)+'</span>':"")+'</div>'+
          (t.description?'<div class="cont-row-sub">'+esc(t.description)+'</div>':"")+
          (t.blocked_reason?'<div class="cont-row-sub is-err">阻塞原因：'+esc(t.blocked_reason)+'</div>':"")+
          '<div class="cont-item-meta">验证：'+esc(CONT_VER_LBL[t.verification_status]||t.verification_status)+' · 验收：'+esc(CONT_ACC_LBL[t.acceptance_status]||t.acceptance_status)+' · 来源：'+esc(t.source_agent||"user")+' · '+_contSrcBtn(t.source_snapshot,t.source_block,false)+'</div>'+
        '</div>'+
        (acts.length?'<div class="cont-item-acts">'+acts.join("")+'</div>':"")+
      '</div>'+
      '<div class="cont-hist-box" id="ctask-hist-'+esc(t.task_id)+'" hidden></div>'+
    '</div>';
  }).join("");
}
async function loadContTasks(){
  const box=$("#cont-tasks-list");
  if(!box)return;
  if(contDemoMode&&contDemoData){
    let rows=(contDemoData.tasks||[]).slice();
    if(contCurWs)rows=rows.filter(t=>t.workstream_id===contCurWs);
    if(contTaskFilter!=="all")rows=rows.filter(t=>t.status===contTaskFilter);
    _contRenderTaskRows(box,rows);
    return;
  }
  if(!contCurProjId){box.innerHTML='<div class="empty">请先选择或创建一个项目</div>';return;}
  _contSyncTaskWsSelect(contCurProjId);
  const qs="project="+encodeURIComponent(contCurProjId)+(contCurWs?"&workstream="+encodeURIComponent(contCurWs):"")+(contTaskFilter!=="all"?"&status="+encodeURIComponent(contTaskFilter):"");
  try{
    const d=await contTasksSeq(()=>api("/tasks?"+qs));
    _contRenderTaskRows(box,(d&&d.tasks)||[]);
  }catch(e){
    if(e&&e.stale)return;
    box.innerHTML=errEmpty("读取待办失败："+String(e&&e.message||e),"loadContTasks()");
  }
}
async function contCreateTaskSubmit(){
  if(_contDemoGuard())return;
  const inp=$("#cont-new-task-title"),descEl=$("#cont-new-task-desc"),prEl=$("#cont-new-task-prio"),wsEl=$("#cont-new-task-ws");
  const title=String(inp&&inp.value||"").trim();
  if(!contCurProjId){toast("请先选择项目",1);return;}
  if(!title){toast("请输入待办标题",1);return;}
  try{
    await _contPost("/tasks/create",{
      project_id:contCurProjId,title:title,
      description:String(descEl&&descEl.value||"").trim(),
      priority:(prEl&&prEl.value)||"normal",
      workstream:(wsEl&&wsEl.value)||contCurWs||""
    });
    if(inp)inp.value="";if(descEl)descEl.value="";
    toast("已添加待办");
    loadContTasks();
  }catch(e){toast("添加失败："+String(e&&e.message||e),1);}
}
async function contToggleTaskHist(tid){
  const el=$("#ctask-hist-"+tid),btn=$("#ctask-hbtn-"+tid);
  if(!el)return;
  if(!el.hidden){el.hidden=true;if(btn){btn.classList.remove("on");btn.setAttribute("aria-expanded","false");}return;}
  el.hidden=false;if(btn){btn.classList.add("on");btn.setAttribute("aria-expanded","true");}el.innerHTML='<span class="hint">加载历史…</span>';
  try{
    const d=await api("/tasks/history?id="+encodeURIComponent(tid));
    const evs=(d&&d.events)||[];
    el.innerHTML=evs.length?evs.map(e=>'<div class="cont-hist-row"><span class="mono hint">'+esc(ftime(e.created_at))+'</span> <b>'+esc(e.action)+'</b> <span class="hint">('+esc(e.actor)+')</span> '+(e.note?esc(e.note):"")+'</div>').join(""):'<div class="hint">暂无历史变更</div>';
  }catch(e){el.innerHTML='<div class="hint">加载失败：'+esc(e.message)+'</div>';}
}

/* ---------- 视图 3: 需求与执行追踪 ---------- */
function setContProgKind(k){
  contProgKind=String(k||"all");
  $$("#cont-prog-filters button").forEach(b=>b.classList.toggle("on",b.dataset.k===contProgKind));
  loadContProgress();
}
function toggleContProgHist(on){contProgShowHist=!!on;loadContProgress();}
function _contRenderProgRows(box,items){
  if(!items.length){box.innerHTML=_contDemoBanner()+'<div class="cont-quiet-empty">暂无记录 · 可手动录入或点击「提取候选」</div>';return;}
  box.innerHTML=_contDemoBanner()+items.map(it=>{
    const rCls=it.review_status==="confirmed"?"ok":(it.review_status==="rejected"?"err":(it.review_status==="superseded"?"":"warn"));
    const srcWarn=(it.source_check&&it.source_snapshot&&!it.source_check.exists)?' <span class="chip err">'+esc(it.source_check.detail)+'</span>':"";
    const acts=[];
    if(!contDemoMode){
      if(it.review_status==="candidate"){
        acts.push('<button type="button" class="btn xs" onclick="contReviewItem(\''+esc(it.item_id)+'\',\'confirm\')">确认</button>');
        acts.push('<button type="button" class="btn xs" onclick="contReviewItem(\''+esc(it.item_id)+'\',\'reject\')">驳回</button>');
      }else if(it.review_status==="confirmed"||it.review_status==="rejected"){
        acts.push('<button type="button" class="btn xs" onclick="contReviewItem(\''+esc(it.item_id)+'\',\'revert\')">回退</button>');
      }
      acts.push('<button type="button" class="btn xs" onclick="contToggleProgHist(\''+esc(it.item_id)+'\')">历史</button>');
    }
    return '<div class="cont-row-card">'+
      '<div class="cont-item">'+
        '<div class="cont-item-main">'+
          '<div class="cont-item-title"><span class="chip">'+esc(CONT_KIND_LBL[it.kind]||it.kind)+'</span> <span class="chip '+rCls+'">'+esc(CONT_REVIEW_LBL[it.review_status]||it.review_status)+'</span>'+(it.is_quoted_or_pasted?' <span class="chip warn">引用/粘贴</span>':"")+(it.origin==="auto"?' <span class="cont-meta-chip">自动候选</span>':"")+'</div>'+
          '<div class="cont-prog-txt">'+esc(it.content)+'</div>'+
          (it.confidence_note?'<div class="cont-row-sub">'+esc(it.confidence_note)+'</div>':"")+
          '<div class="cont-item-meta">验证：'+esc(CONT_VER_LBL[it.verification_status]||it.verification_status)+' · 验收：'+esc(CONT_ACC_LBL[it.acceptance_status]||it.acceptance_status)+' · '+_contSrcBtn(it.source_snapshot,it.source_block,false)+srcWarn+'</div>'+
        '</div>'+
        (acts.length?'<div class="cont-item-acts">'+acts.join("")+'</div>':"")+
      '</div>'+
      '<div class="cont-hist-box" id="cprog-hist-'+esc(it.item_id)+'" hidden></div>'+
    '</div>';
  }).join("");
}
async function loadContProgress(){
  const box=$("#cont-prog-list");
  if(!box)return;
  if(contDemoMode&&contDemoData){
    let items=(contDemoData.progress_items||[]).slice();
    if(contCurWs)items=items.filter(it=>it.workstream_id===contCurWs);
    if(contProgKind!=="all")items=items.filter(it=>it.kind===contProgKind);
    _contRenderProgRows(box,items);
    return;
  }
  if(!contCurProjId){box.innerHTML='<div class="empty">请先选择项目</div>';return;}
  const qs="project="+encodeURIComponent(contCurProjId)+(contCurWs?"&workstream="+encodeURIComponent(contCurWs):"")+(contProgKind!=="all"?"&kind="+encodeURIComponent(contProgKind):"")+(contProgShowHist?"&include_superseded=1&include_rejected=1":"");
  try{
    const d=await contProgSeq(()=>api("/progress?"+qs));
    _contRenderProgRows(box,(d&&d.items)||[]);
  }catch(e){
    if(e&&e.stale)return;
    box.innerHTML=errEmpty("加载需求追踪失败："+String(e&&e.message||e),"loadContProgress()");
  }
}
async function contAddProgSubmit(){
  if(_contDemoGuard())return;
  const kEl=$("#cont-new-prog-kind"),tEl=$("#cont-new-prog-text");
  const txt=String(tEl&&tEl.value||"").trim();
  if(!contCurProjId){toast("请先选择项目",1);return;}
  if(!txt){toast("请输入内容",1);return;}
  try{
    await _contPost("/progress/add",{project_id:contCurProjId,kind:(kEl&&kEl.value)||"requirement",content:txt,workstream:contCurWs||""});
    if(tEl)tEl.value="";
    toast("已记录并标记为用户确认");
    loadContProgress();
  }catch(e){toast("记录失败："+String(e&&e.message||e),1);}
}
async function contExtractCandidates(){
  if(_contDemoGuard())return;
  if(!contCurProjId)return;
  try{
    const r=await _contPost("/progress/extract",{project_id:contCurProjId,workstream:contCurWs||"",limit_snapshots:5});
    toast("已扫描 "+num(r.scanned||0)+" 个会话，新增 "+num(r.added||0)+" 条待确认候选");
    loadContProgress();
  }catch(e){toast("提取失败："+String(e&&e.message||e),1);}
}
async function contToggleProgHist(iid){
  const el=$("#cprog-hist-"+iid);
  if(!el)return;
  if(!el.hidden){el.hidden=true;return;}
  el.hidden=false;el.innerHTML='<span class="hint">加载历史…</span>';
  try{
    const d=await api("/progress/history?id="+encodeURIComponent(iid));
    const evs=(d&&d.events)||[];
    el.innerHTML=evs.length?evs.map(e=>'<div class="cont-hist-row"><span class="mono hint">'+esc(ftime(e.created_at))+'</span> <b>'+esc(e.action)+'</b> <span class="hint">('+esc(e.actor)+')</span></div>').join(""):'<div class="hint">暂无操作历史</div>';
  }catch(e){el.innerHTML='<div class="hint">加载失败：'+esc(e.message)+'</div>';}
}
