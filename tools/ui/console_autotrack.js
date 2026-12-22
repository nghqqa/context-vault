/* ================= 自动工作追踪 (v0.20.0 Automatic Work Tracking) ================= */
let atTimelineEvents=[],atTlFilterAgent="",atTlFilterType="",atTlConflictOnly=false,atTlShowAll=false,atCurEvDetail=null,atLastFocusEl=null,atSettingsData=null,atSelIds=new Set();
const AT_ORIGIN_LBL={user_direct:"用户直接表达",agent_proposal:"AI 建议（未批准）",agent_report:"AI 汇报（未验证）",tool_structured:"工具执行结果",user_pasted:"引用 / 粘贴",rule_inferred:"规则推断"};
const AT_VER_LBL={unverified:"待验证",unknown:"状态未知",evidence_recorded:"已有证据",passed:"检查通过",failed:"执行失败"};
const AT_MODE_CARDS=[
  {id:"manual",title:"手动管理",desc:"保持原有方式，不自动分析新增对话，也不产生任何自动候选。"},
  {id:"assisted",title:"智能辅助（推荐）",desc:"后台安静整理新增对话，发现待办、进展与冲突，重要变化留给你确认。"},
  {id:"auto_organize",title:"自动整理（高级）",desc:"除上述整理外，会将明确的新任务加入未确认待办并挂接证据，所有变更可撤销。"},
];

function _atDayLabel(iso){
  if(!iso)return "较早";
  const d=String(iso).slice(0,10);
  const now=new Date();
  const fmt=x=>x.getFullYear()+"-"+String(x.getMonth()+1).padStart(2,"0")+"-"+String(x.getDate()).padStart(2,"0");
  if(d===fmt(now))return "今天";
  const y=new Date(now.getTime()-86400000);
  if(d===fmt(y))return "昨天";
  return d;
}
function _atClock(iso){
  const s=String(iso||"");
  return s.length>=16?s.slice(11,16):"";
}
function _atRenderHomeSection(d){
  if(contDemoMode)return "";
  const at=d&&d.autotrack;
  if(!at)return "";
  if(at.mode==="manual"&&!(at.recent_events_count>0)){
    return '<div class="cont-calm-note at-invite"><span><b>自动工作追踪尚未开启</b> · 开启后会在本机安静整理新增 AI 对话，帮你发现待办、进展与冲突，随时可关闭或撤销。</span>'+
      '<button type="button" class="btn xs" onclick="openAutotrackSettings()">前往设置</button></div>';
  }
  const bits=[];
  if(at.recent_events_count>0)bits.push("已整理 <b>"+num(at.recent_events_count)+"</b> 条工作进展");
  if(at.new_task_candidates>0)bits.push("发现 <b>"+num(at.new_task_candidates)+"</b> 项可能待办");
  if(at.pending_count>0)bits.push("<b>"+num(at.pending_count)+"</b> 项待确认");
  if(at.conflict_count>0)bits.push('<span class="is-err"><b>'+num(at.conflict_count)+'</b> 处证据冲突</span>');
  const pausedTag=at.paused?' <span class="chip warn">已暂停</span>':"";
  const digestBar='<div class="at-digest-bar" role="region" aria-label="自动工作追踪摘要">'+
    '<div class="at-digest-main"><span class="chip">'+esc(at.mode_label||"智能辅助")+'</span>'+pausedTag+
      '<span class="at-digest-txt">'+(bits.length?bits.join(" · "):"暂未发现新增工作进展")+'</span></div>'+
    '<div class="at-digest-acts">'+
      '<button type="button" class="btn xs" onclick="setContSubTab(\'timeline\')">查看时间线</button>'+
      '<button type="button" class="btn xs" onclick="openAutotrackSettings()">追踪设置</button>'+
    '</div></div>';

  const items=at.pending_items||[];
  if(!items.length)return digestBar;
  const rowsHtml=items.slice(0,5).map(ev=>{
    const isCf=!!ev.has_conflict;
    const isNew=ev.event_type==="task_requested"&&!ev.matched_task_id;
    const isDone=ev.event_type==="completion_reported"||ev.event_type==="acceptance_confirmed";
    const meta=[esc(ev.agent||"?"),ev.ts?esc(frel(ev.ts)):"",esc(AT_ORIGIN_LBL[ev.origin]||ev.origin||"")].filter(Boolean).join(" · ");
    const btns=[];
    if(isCf){
      btns.push('<button type="button" class="btn xs" onclick="atReview(\''+esc(ev.event_id)+'\',\'keep_in_progress\')">保留失败状态</button>');
    }else if(isNew){
      btns.push('<button type="button" class="btn xs primary" onclick="atReview(\''+esc(ev.event_id)+'\',\'add_task\')">加入待办</button>');
    }else if(isDone){
      btns.push('<button type="button" class="btn xs" onclick="atReview(\''+esc(ev.event_id)+'\',\'accept_done\')">确认完成</button>');
      btns.push('<button type="button" class="btn xs" onclick="atReview(\''+esc(ev.event_id)+'\',\'keep_in_progress\')">仍在处理</button>');
    }else{
      btns.push('<button type="button" class="btn xs" onclick="atReview(\''+esc(ev.event_id)+'\',\'confirm\')">确认</button>');
    }
    btns.push('<button type="button" class="btn xs" onclick="atReview(\''+esc(ev.event_id)+'\',\'ignore\')">忽略</button>');
    btns.push('<button type="button" class="btn xs" onclick="openAutotrackEvidence(\''+esc(ev.event_id)+'\',this)">查看依据</button>');
    const firstReason=(ev.reasons&&ev.reasons[0])||"";
    return '<div class="at-pend-row'+(isCf?' is-conflict':'')+'">'+
      '<div class="at-pend-main">'+
        '<div class="at-pend-t">'+
          (isCf?'<span class="chip err">证据冲突</span> ':'<span class="chip">'+esc(ev.event_label||ev.event_type)+'</span> ')+
          '<b>'+esc(ev.summary)+'</b>'+
          (ev.workstream_name?' <span class="cont-meta-chip">'+esc(ev.workstream_name)+'</span>':"")+
        '</div>'+
        (firstReason?'<div class="cont-row-sub'+(isCf?' is-err':'')+'">'+esc(firstReason)+'</div>':"")+
        '<div class="cont-item-meta">'+meta+(ev.matched_task_title?' · 拟关联「'+esc(ev.matched_task_title)+'」':"")+'</div>'+
      '</div>'+
      '<div class="at-pend-acts">'+btns.join("")+'</div>'+
    '</div>';
  }).join("");

  return digestBar+
    '<section class="cont-panel at-pend-panel" aria-label="自动发现与待确认事项">'+
      '<div class="cont-panel-h">'+
        '<h3>发现 '+num(at.pending_count)+' 项可能需要跟进的事情</h3>'+
        '<button type="button" class="ch-link" onclick="setContSubTab(\'timeline\')">全部时间线 →</button>'+
      '</div>'+
      rowsHtml+
    '</section>';
}

function openAutotrackSettings(){
  setTab("ops");
  setTimeout(()=>{
    const el=$("#ops-autotrack-card");
    if(el&&typeof el.scrollIntoView==="function")el.scrollIntoView({behavior:"smooth",block:"start"});
  },60);
}

async function atReview(eventId,action,extra){
  try{
    const body={event_id:eventId,action:action,...(extra||{})};
    const r=await _contPost("/autotrack/review",body);
    if(action==="add_task")toast("已正式加入共享待办");
    else if(action==="accept_done")toast("已确认完成并记录验收");
    else if(action==="link_task")toast("已关联至已有任务（已记住偏好）");
    else if(action==="set_workstream")toast("已调整工作线归属（已记住偏好）");
    else if(action==="split_task")toast("已拆分为独立候选");
    else if(action==="mark_wrong")toast("已标记为识别错误，后续同类将不再提示");
    else if(action==="ignore"||action==="keep_in_progress")toast("已更新处理状态");
    else toast("已确认");
    if(r&&r.ok){
      if(contSubTab==="timeline")loadAutotrackTimeline();
      else loadContinueHome();
    }
  }catch(e){toast("操作失败："+String(e&&e.message||e),1);}
}

/* ---------- 自动工作时间线子视图 ---------- */
function setAtTlFilter(kind,val){
  if(kind==="agent")atTlFilterAgent=String(val||"");
  else if(kind==="type")atTlFilterType=String(val||"");
  else if(kind==="conflict")atTlConflictOnly=!!val;
  else if(kind==="all")atTlShowAll=!!val;
  loadAutotrackTimeline();
}
function toggleAtSelect(id,on){
  if(on)atSelIds.add(id);else atSelIds.delete(id);
  const bar=$("#at-bulk-bar");
  if(bar){
    bar.hidden=(atSelIds.size===0);
    const cnt=$("#at-bulk-cnt");if(cnt)cnt.textContent="已选 "+atSelIds.size+" 项";
  }
}
async function atBatchReview(action){
  const ids=Array.from(atSelIds);
  if(!ids.length)return;
  try{
    const r=await _contPost("/autotrack/batch-review",{event_ids:ids,action:action});
    atSelIds.clear();
    toast("已批量处理 "+num(r.updated||0)+" 条记录");
    loadAutotrackTimeline();
  }catch(e){toast("批量操作失败："+String(e&&e.message||e),1);}
}
async function loadAutotrackTimeline(){
  const box=$("#cont-timeline-list");
  if(!box)return;
  if(contDemoMode){box.innerHTML=_contDemoBanner()+'<div class="cont-quiet-empty">示例体验模式暂不包含自动追踪时间线</div>';return;}
  if(!contCurProjId){box.innerHTML='<div class="empty">请先选择或创建一个项目</div>';return;}
  box.innerHTML='<div class="skel" style="width:60%;height:20px;margin-bottom:10px"></div><div class="skel" style="width:100%;height:110px"></div>';
  const params=["project_id="+encodeURIComponent(contCurProjId),"limit=120","aggregate=1"];
  if(contCurWs)params.push("workstream_id="+encodeURIComponent(contCurWs));
  if(atTlFilterAgent)params.push("agent="+encodeURIComponent(atTlFilterAgent));
  if(atTlFilterType)params.push("event_type="+encodeURIComponent(atTlFilterType));
  if(atTlConflictOnly)params.push("conflict_only=1");
  try{
    const d=await api("/autotrack/events?"+params.join("&"));
    let evs=(d&&d.events)||[];
    if(!atTlShowAll)evs=evs.filter(e=>e.review_status!=="rejected");
    atTimelineEvents=evs;
    atSelIds.clear();
    const bulk=$("#at-bulk-bar");if(bulk)bulk.hidden=true;
    if(!evs.length){
      box.innerHTML='<div class="cont-quiet-empty">当前筛选条件下暂无自动追踪记录 · <button type="button" class="linklike" onclick="openAutotrackSettings()">查看追踪设置与历史整理 →</button></div>';
      return;
    }
    const groups={};
    evs.forEach(e=>{
      const day=_atDayLabel(e.ts);
      (groups[day]||(groups[day]=[])).push(e);
    });
    const html=Object.keys(groups).map(day=>{
      const rows=groups[day].map(e=>{
        const cf=!!e.has_conflict;
        const stChip=e.acceptance_status==="accepted"?'<span class="chip ok">已验收</span>':
          (e.review_status==="confirmed"?'<span class="chip ok">已确认</span>':
          (e.review_status==="superseded"?'<span class="chip">已替代</span>':
          (e.review_status==="rejected"?'<span class="chip">已忽略</span>':
          (e.verification_status==="passed"?'<span class="chip ok">检查通过</span>':
          (e.verification_status==="failed"?'<span class="chip err">验证失败</span>':'<span class="chip">待核验</span>')))));
        const aggTag=(e.aggregated_count>1)?' <span class="cont-meta-chip">合并 '+num(e.aggregated_count)+' 条</span>':"";
        const chk=(e.review_status==="pending"&&!cf)?'<input type="checkbox" class="at-row-chk" aria-label="选择此条记录" onchange="toggleAtSelect(\''+esc(e.event_id)+'\',this.checked)">':'';
        return '<div class="at-tl-row'+(cf?' is-conflict':'')+'">'+
          '<div class="at-tl-time mono">'+esc(_atClock(e.ts)||"—")+'</div>'+
          '<div class="at-tl-main">'+
            '<div class="at-tl-title">'+chk+
              (cf?'<span class="chip err">证据冲突</span> ':'')+
              '<span class="chip">'+esc(e.event_label||e.event_type)+'</span> '+
              '<span>'+esc(e.summary)+'</span>'+aggTag+
            '</div>'+
            '<div class="cont-item-meta">'+
              esc(AT_ORIGIN_LBL[e.origin]||e.origin)+' · '+esc(e.agent||"?")+
              (e.workstream_name?' · '+esc(e.workstream_name):"")+
              (e.matched_task_title?' · 关联「'+esc(e.matched_task_title)+'」':"")+
              ' · '+stChip+
            '</div>'+
          '</div>'+
          '<div class="at-tl-acts">'+
            '<button type="button" class="btn xs" onclick="openAutotrackEvidence(\''+esc(e.event_id)+'\',this)">查看依据</button>'+
            (e.snapshot_id?'<button type="button" class="btn xs" onclick="_contOpenSource(\''+esc(e.snapshot_id)+'\','+(e.block_idx!=null?+e.block_idx:'null')+')">原文</button>':"")+
          '</div>'+
        '</div>';
      }).join("");
      return '<div class="at-tl-day"><div class="at-tl-day-h">'+esc(day)+'</div>'+rows+'</div>';
    }).join("");
    box.innerHTML=html;
  }catch(e){box.innerHTML=errEmpty("加载自动追踪时间线失败："+String(e&&e.message||e),"loadAutotrackTimeline()");}
}

/* ---------- 原始证据与纠偏弹窗 (居中 modal, Esc & 焦点恢复) ---------- */
async function openAutotrackEvidence(eventId,opener){
  const dlg=$("#at-ev-dlg");
  if(!dlg)return;
  atLastFocusEl=opener||document.activeElement||null;
  const body=$("#at-ev-body");
  if(body)body.innerHTML='<div class="skel" style="height:120px"></div>';
  if(typeof dlg.showModal==="function"&&!dlg.open)dlg.showModal();
  try{
    const ev=await api("/autotrack/event/evidence?event_id="+encodeURIComponent(eventId));
    atCurEvDetail=ev;
    let tasks=[],wss=[];
    try{
      const tr=await api("/tasks?project="+encodeURIComponent(ev.project_id)+"&limit=60");
      tasks=(tr&&tr.tasks)||[];
    }catch(_){}
    try{
      const pd=await api("/projects/hub/detail?project="+encodeURIComponent(ev.project_id));
      wss=(pd&&pd.project&&pd.project.workstreams)||[];
    }catch(_){}
    const taskOpts='<option value="">选择要关联的已有任务…</option>'+tasks.map(t=>'<option value="'+esc(t.task_id)+'"'+(t.task_id===ev.matched_task_id?" selected":"")+'>'+esc(t.title)+'</option>').join("");
    const wsOpts='<option value="">保留为项目级（不指定工作线）</option>'+wss.filter(w=>!w.archived).map(w=>'<option value="'+esc(w.workstream_id)+'"'+(w.workstream_id===ev.workstream_id?" selected":"")+'>'+esc(w.name)+'</option>').join("");
    const reasons=(ev.reasons||[]).concat(ev.match_reasons||[]).filter(Boolean);
    const verTxt=AT_VER_LBL[ev.verification_status]||ev.verification_status;
    const statusDesc=ev.acceptance_status==="accepted"?"你已确认验收":(ev.origin==="tool_structured"?"来自真实工具执行结果（"+verTxt+"）":"来自 "+((AT_ORIGIN_LBL[ev.origin]||ev.origin))+"，尚未经过用户最终确认");
    body.innerHTML=
      '<div class="at-ev-kv">'+
        '<b>来源</b><span>'+esc(ev.agent||"?")+(ev.ts?' · '+esc(ftime(ev.ts)):"")+(ev.is_mcp_report?' · 主动汇报':"")+'</span>'+
        '<b>识别类型</b><span>'+esc(ev.event_label||ev.event_type)+(ev.has_conflict?' <span class="chip err">证据冲突</span>':"")+'</span>'+
        '<b>当前状态</b><span>'+esc(statusDesc)+'</span>'+
        '<b>工作线</b><span>'+esc(ev.workstream_name||"未分线（项目级）")+(ev.workstream_basis?' · '+esc(ev.workstream_basis):"")+'</span>'+
      '</div>'+
      '<div class="ev-ho-label" style="margin-top:8px">原始内容</div>'+
      '<pre class="at-ev-quote">'+esc(ev.excerpt||ev.summary)+'</pre>'+
      (reasons.length?'<div class="ev-ho-label" style="margin-top:8px">为什么识别为这项工作</div><ul class="at-ev-reasons">'+reasons.map(r=>'<li>'+esc(r)+'</li>').join("")+'</ul>':"")+
      '<div class="at-ev-fix">'+
        '<div class="at-ev-fix-row"><label for="at-fix-task">关联已有任务</label><select id="at-fix-task">'+taskOpts+'</select><button type="button" class="btn xs" onclick="atFixLinkTask()">关联</button></div>'+
        '<div class="at-ev-fix-row"><label for="at-fix-ws">调整工作线</label><select id="at-fix-ws">'+wsOpts+'</select><button type="button" class="btn xs" onclick="atFixWorkstream()">保存归属</button></div>'+
      '</div>'+
      '<div class="ev-ho-foot">'+
        '<div class="ev-ho-foot-acts">'+
          (ev.snapshot_id?'<button type="button" class="btn sm" onclick="closeAutotrackEvidence();_contOpenSource(\''+esc(ev.snapshot_id)+'\','+(ev.block_idx!=null?+ev.block_idx:'null')+')">跳转原始会话</button>':"")+
          (ev.matched_task_id?'<button type="button" class="btn sm" onclick="atFixSplit()">拆分独立候选</button>':"")+
          '<button type="button" class="btn sm" onclick="atFixMarkWrong()">标记识别错误</button>'+
          '<button type="button" class="btn sm primary" onclick="closeAutotrackEvidence()">关闭</button>'+
        '</div>'+
      '</div>';
  }catch(e){
    if(body)body.innerHTML=errEmpty("读取依据详情失败："+String(e&&e.message||e),"");
  }
}
function closeAutotrackEvidence(){
  const dlg=$("#at-ev-dlg");
  if(dlg&&dlg.open&&typeof dlg.close==="function")dlg.close();
  if(atLastFocusEl&&typeof atLastFocusEl.focus==="function"){try{atLastFocusEl.focus();}catch(_){}}
  atLastFocusEl=null;
}
async function atFixLinkTask(){
  if(!atCurEvDetail)return;
  const sel=$("#at-fix-task");const tid=String(sel&&sel.value||"").trim();
  if(!tid){toast("请先选择要关联的任务",1);return;}
  await atReview(atCurEvDetail.event_id,"link_task",{target_task_id:tid});
  closeAutotrackEvidence();
}
async function atFixWorkstream(){
  if(!atCurEvDetail)return;
  const sel=$("#at-fix-ws");
  await atReview(atCurEvDetail.event_id,"set_workstream",{workstream_id:String(sel&&sel.value||"")});
  closeAutotrackEvidence();
}
async function atFixSplit(){
  if(!atCurEvDetail)return;
  await atReview(atCurEvDetail.event_id,"split_task");
  closeAutotrackEvidence();
}
async function atFixMarkWrong(){
  if(!atCurEvDetail)return;
  await atReview(atCurEvDetail.event_id,"mark_wrong");
  closeAutotrackEvidence();
}

/* ---------- 设置与运维：自动工作追踪卡片 ---------- */
async function loadOpsAutotrack(){
  const box=$("#ops-autotrack-box");
  if(!box)return;
  try{
    const [st,undoRes,corrRes,projRes]=await Promise.all([
      api("/autotrack/settings"),
      api("/autotrack/undo-log?limit=10"),
      api("/autotrack/corrections"),
      api("/continue/projects"),
    ]);
    atSettingsData=st;
    const undos=(undoRes&&undoRes.items)||[];
    const corrs=(corrRes&&corrRes.items)||[];
    const projs=(projRes&&projRes.projects)||[];
    const disSet=new Set(st.disabled_projects||[]);

    const modeHtml=AT_MODE_CARDS.map(m=>
      '<label class="at-mode-opt'+(st.mode===m.id?' on':'')+'">'+
        '<input type="radio" name="at-mode" value="'+m.id+'"'+(st.mode===m.id?' checked':'')+' onchange="saveAutotrackMode(this.value)">'+
        '<span><b>'+esc(m.title)+'</b><small>'+esc(m.desc)+'</small></span>'+
      '</label>'
    ).join("");

    const projChecks=projs.length?projs.map(p=>
      '<label class="sk-chk-inline"><input type="checkbox" '+(disSet.has(p.project_id)?'':'checked')+' onchange="toggleAutotrackProject(\''+esc(p.project_id)+'\',this.checked)">'+esc(p.display_name)+'</label>'
    ).join(""):'<span class="hint">暂无受管项目（同步会话后自动出现）</span>';

    const undoHtml=undos.length?undos.slice(0,6).map(u=>
      '<div class="ops-row"><div class="ops-row-l"><span>'+esc(u.label)+'</span><span class="hint mono">'+esc(ftime(u.created_at))+'</span></div>'+
      (u.undone?'<span class="chip">已撤销</span>':'<button type="button" class="btn xs" onclick="opsUndoAutotrack('+u.undo_id+')">撤销</button>')+
      '</div>'
    ).join(""):'<div class="hint">暂无自动整理记录</div>';

    const corrHtml=corrs.length?corrs.slice(0,6).map(c=>
      '<div class="ops-row"><div class="ops-row-l"><span>'+esc(c.note||c.scope_kind)+'</span><span class="hint mono">'+esc(c.scope_key)+'</span></div>'+
      '<button type="button" class="btn xs" onclick="opsDeleteCorrection(\''+esc(c.corr_id)+'\')">移除</button></div>'
    ).join(""):'<div class="hint">暂无已记住的纠偏偏好</div>';

    box.innerHTML=
      '<p class="ops-mcp-note">开启后，Context Vault 会在本机整理新增的 AI 对话，帮助你发现待办、记录工作进度，并提醒你哪些事情还没有完成。<b>本地处理 · 不上传对话 · 随时关闭 · 不会替你执行任何操作</b></p>'+
      '<div class="at-mode-grid" role="radiogroup" aria-label="自动追踪模式">'+modeHtml+'</div>'+
      '<div class="ops-row" style="margin-top:10px">'+
        '<div class="ops-row-l"><b>运行状态</b><span class="chip '+(st.paused?'warn':'ok')+'">'+(st.mode==="manual"?"未启用":(st.paused?"已暂停":"运行中"))+'</span>'+
        (st.last_run_at?'<span class="hint">最近整理 '+esc(frel(st.last_run_at))+(st.last_summary?' · '+esc(st.last_summary):"")+'</span>':'<span class="hint">升级后默认不主动扫描历史会话</span>')+
        '</div>'+
        '<div class="ops-bk-acts">'+
          (st.mode!=="manual"?'<button type="button" class="btn sm" onclick="opsToggleAutotrackPause('+(!st.paused)+')">'+(st.paused?"继续追踪":"暂停追踪")+'</button>':"")+
          '<button type="button" class="btn sm" onclick="opsClearAutotrackDerived()">清除未确认候选</button>'+
        '</div>'+
      '</div>'+
      '<details class="ops-mcp-more" style="margin-top:8px"><summary>项目范围、历史整理与撤销记录</summary><div class="ops-mcp-more-body">'+
        '<div class="ev-ho-label" style="margin:6px 0">启用项目（取消勾选即排除）</div>'+
        '<div class="at-proj-checks">'+projChecks+'</div>'+
        '<div class="ev-ho-label" style="margin:10px 0 6px">显式整理历史对话（默认不回扫）</div>'+
        '<div class="ops-form-row">'+
          '<select id="at-bf-scope" aria-label="历史整理范围"><option value="24h">近 24 小时</option><option value="7d" selected>近 7 天</option><option value="30d">近 30 天</option><option value="all">全部历史</option></select>'+
          '<button type="button" class="btn sm" onclick="opsEstimateBackfill()">预估数量</button>'+
          '<button type="button" class="btn sm primary" onclick="opsRunBackfill()">开始整理</button>'+
          '<span class="hint" id="at-bf-hint"></span>'+
        '</div>'+
        '<div class="ev-ho-label" style="margin:10px 0 4px">最近整理与撤销</div>'+undoHtml+
        '<div class="ev-ho-label" style="margin:10px 0 4px">已记住的纠偏偏好</div>'+corrHtml+
      '</div></details>';
  }catch(e){
    box.innerHTML=errEmpty("加载自动工作追踪设置失败："+String(e&&e.message||e),"loadOpsAutotrack()");
  }
}
async function saveAutotrackMode(mode){
  try{
    await _contPost("/autotrack/settings",{mode:mode});
    toast("已切换为「"+(mode==="manual"?"手动管理":(mode==="assisted"?"智能辅助":"自动整理"))+"」");
    loadOpsAutotrack();
    if(typeof loadContinueHome==="function"&&curTab==="cont")loadContinueHome();
  }catch(e){toast("保存失败："+String(e&&e.message||e),1);}
}
async function opsToggleAutotrackPause(paused){
  try{
    await _contPost("/autotrack/pause",{paused:!!paused});
    toast(paused?"已暂停自动追踪":"已恢复自动追踪");
    loadOpsAutotrack();
  }catch(e){toast("操作失败："+String(e&&e.message||e),1);}
}
async function toggleAutotrackProject(pid,enabled){
  if(!atSettingsData)return;
  const dis=new Set(atSettingsData.disabled_projects||[]);
  if(enabled)dis.delete(pid);else dis.add(pid);
  try{
    atSettingsData=await _contPost("/autotrack/settings",{disabled_projects:Array.from(dis)});
    toast(enabled?"已启用该项目自动追踪":"已排除该项目");
  }catch(e){toast("更新项目范围失败："+String(e&&e.message||e),1);}
}
async function opsEstimateBackfill(){
  const sel=$("#at-bf-scope"),hint=$("#at-bf-hint");
  const scope=(sel&&sel.value)||"7d";
  try{
    const r=await api("/autotrack/backfill/estimate?scope="+encodeURIComponent(scope));
    if(hint)hint.textContent="预计涉及 "+num(r.snapshots||0)+" 份快照（约 "+r.estimated_seconds+" 秒）";
  }catch(e){if(hint)hint.textContent="预估失败："+String(e&&e.message||e);}
}
async function opsRunBackfill(){
  const sel=$("#at-bf-scope");
  const scope=(sel&&sel.value)||"7d";
  try{
    const r=await _contPost("/autotrack/backfill",{scope:scope,limit:50,process_now:true});
    const proc=r.processed||{};
    toast("已整理 "+num(proc.processed||0)+" 份历史快照，新增 "+num(proc.events_added||0)+" 条事件");
    loadOpsAutotrack();
  }catch(e){toast("历史整理失败："+String(e&&e.message||e),1);}
}
async function opsUndoAutotrack(undoId){
  try{
    const r=await _contPost("/autotrack/undo",{undo_id:undoId});
    toast(r&&r.ok?"已撤销本次操作":String(r&&r.error||"撤销未执行"),!(r&&r.ok));
    loadOpsAutotrack();
  }catch(e){toast("撤销冲突或失败："+String(e&&e.message||e),1);}
}
async function opsDeleteCorrection(corrId){
  try{
    await _contPost("/autotrack/correction/delete",{corr_id:corrId});
    toast("已移除该纠偏偏好");
    loadOpsAutotrack();
  }catch(e){toast("移除失败："+String(e&&e.message||e),1);}
}
async function opsClearAutotrackDerived(){
  const ok=typeof askConfirm==="function"?await askConfirm("清除全部未确认候选？此操作不会删除任何原始聊天记录、项目或你已确认的待办。","清除未确认候选"):{ok:true};
  if(ok===false||(ok&&ok.ok===false))return;
  try{
    const r=await _contPost("/autotrack/clear",{confirm:true,keep_confirmed:true});
    toast("已清除 "+num(r.events_deleted||0)+" 条未确认候选");
    loadOpsAutotrack();
  }catch(e){toast("清除失败："+String(e&&e.message||e),1);}
}
if(typeof document!=="undefined"&&document.addEventListener){
  document.addEventListener("DOMContentLoaded",()=>{
    const dlg=$("#at-ev-dlg");
    if(dlg&&dlg.addEventListener){
      dlg.addEventListener("click",e=>{
        if(e.target===dlg){
          const r=dlg.getBoundingClientRect();
          if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)closeAutotrackEvidence();
        }
      });
      dlg.addEventListener("cancel",e=>{e.preventDefault();closeAutotrackEvidence();});
    }
  });
}
