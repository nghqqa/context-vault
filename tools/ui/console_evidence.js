/* ================= 深度证据检索与任务交接包 ================= */
const evSeq=seqGuard();
let evMode=false,evQuery="",evData=null,evSelected=new Set(),evHandoffRes=null,evExpandedAll=false;
const EV_REDACT_NOTE="已应用正则脱敏，不保证识别全部敏感信息";
const EV_FOLD_CHARS=360,EV_FOLD_LINES=8;

function _evId(it){
  if(it&&it.evidence_id)return String(it.evidence_id);
  const sid=it&&it.snapshot_id?String(it.snapshot_id):"mem";
  const bs=(it&&it.block_start!=null)?it.block_start:0;
  const be=(it&&it.block_end!=null)?it.block_end:bs;
  return sid+":"+bs+"-"+be;
}
function _evItems(){return (evData&&Array.isArray(evData.results))?evData.results:[]}
function _evFind(id){return _evItems().find(it=>_evId(it)===String(id||""))||null}
function _evToSelection(it){
  const sel={evidence_id:_evId(it),snapshot_id:String(it.snapshot_id||"")};
  if(Array.isArray(it.blocks)&&it.blocks.length){sel.blocks=it.blocks.slice();}
  else if(it.block_start!=null){
    const bs=Number(it.block_start),be=(it.block_end!=null?Number(it.block_end):bs);
    const arr=[];for(let i=bs;i<=be&&arr.length<128;i++)arr.push(i);
    if(arr.length)sel.blocks=arr;
  }
  return sel;
}
function _evSelectionsPayload(){
  return _evItems().filter(it=>evSelected.has(_evId(it))).map(_evToSelection);
}
function _evSelectedTokenEst(){
  return _evItems().reduce((sum,it)=>sum+(evSelected.has(_evId(it))?(+it.token_estimate||0):0),0);
}
function _evRoleInfo(role,type,srcType){
  const r=String(role||"").toLowerCase(),t=String(type||"").toLowerCase(),st=String(srcType||"").toLowerCase();
  if(st==="memory"||t==="memory"||r==="memory")return{label:"记忆",cls:"memory"};
  if(r==="user")return{label:"用户",cls:"user"};
  if(r==="tool"||t==="tool_result"||t==="tool_call")return{label:"工具输出",cls:"tool"};
  if(r==="system"||t==="system"||t==="developer")return{label:"系统",cls:"system"};
  return{label:"助手",cls:"assistant"};
}
function _evBlockRangeText(it){
  if(String(it.source_type||"").toLowerCase()==="memory"||!it.snapshot_id)return "记忆条目";
  const bs=it.block_start,be=it.block_end;
  if(bs==null)return "片段";
  const a=Number(bs)+1,b=(be!=null?Number(be):Number(bs))+1;
  return a===b?("消息 "+a):("消息 "+a+"–"+b);
}
function _evParams(){
  const qEl=$("#snap-q"),pEl=$("#ev-project"),aEl=$("#ev-agent"),sEl=$("#ev-since"),bEl=$("#ev-budget"),mEl=$("#ev-inc-mem");
  return {
    query:String((qEl&&qEl.value)||"").trim(),
    project:String((pEl&&pEl.value)||"").trim()||null,
    agent:String((aEl&&aEl.value)||"").trim()||null,
    since:String((sEl&&sEl.value)||"").trim()||null,
    limit:8,
    budget_tokens:Number((bEl&&bEl.value)||2048)||2048,
    include_memories:!!(mEl&&mEl.checked),
    include_history:false
  };
}
function _evRedactOn(){const el=$("#ev-redact");return !!(el&&el.checked)}
function _evIsLongText(txt){
  const s=String(txt||"");
  if(s.length>EV_FOLD_CHARS)return true;
  let nl=0;for(let i=0;i<s.length;i++){if(s.charCodeAt(i)===10&&++nl>EV_FOLD_LINES)return true;}
  return false;
}
function _evLocalFormatText(items){
  return items.map((it,i)=>{
    const head="[E"+(i+1)+"] "+(it.agent||"?")+" · "+(it.project_name||it.project||"未分组")+
      " · "+(it.snapshot_id||"memory")+" · "+_evBlockRangeText(it);
    const segs=Array.isArray(it.segments)&&it.segments.length?it.segments:[{role:it.role,type:it.source_type,text:it.content||""}];
    const body=segs.map(sg=>{
      const ri=_evRoleInfo(sg.role,sg.type,it.source_type);
      return ri.label+": "+String(sg.text||"");
    }).join("\n\n");
    return head+"\n"+body;
  }).join("\n\n---\n\n");
}
function _evTriggerDownload(content,filename){
  const fn=String(filename||"context-vault-evidence.md");
  try{
    if(typeof Blob==="undefined"||typeof URL==="undefined"||typeof URL.createObjectURL!=="function"||!document.createElement){
      copyText(content,"当前环境不支持文件下载，已复制到剪贴板");return false;
    }
    const blob=new Blob([String(content||"")],{type:"text/markdown;charset=utf-8"});
    const url=URL.createObjectURL(blob);
    const a=document.createElement("a");
    a.href=url;a.download=fn;
    if(document.body&&document.body.appendChild)document.body.appendChild(a);
    if(a.click)a.click();
    if(a.remove)a.remove();
    setTimeout(()=>{try{URL.revokeObjectURL(url)}catch(e){}},1200);
    return true;
  }catch(e){
    toast("导出失败："+String(e&&e.message||e),1);return false;
  }
}

function setSnapSearchMode(mode){
  if(typeof snapInputTimer!=="undefined"&&snapInputTimer){clearTimeout(snapInputTimer);snapInputTimer=null;}
  const deep=(mode==="deep");
  evMode=deep;
  if(deep){snapTreeMode=false;snapMemMode=false;snapMode="evidence";}
  else if(snapMode==="evidence"){snapMode="recent";}
  if(typeof updateSnapTreeBtn==="function")updateSnapTreeBtn();
  const q=String(($("#snap-q")&&$("#snap-q").value)||"").trim();
  if(deep){
    if(q){
      if(evData&&evQuery===q){renderEvidenceResults(evData);return;}
      runEvidenceSearch();
    }else if(evData&&evData.results){
      renderEvidenceResults(evData);
    }else{
      renderEvidenceIdle();
    }
  }else{
    if(q)snapSearch();else renderSnaps();
  }
}
function onEvFilterChange(){
  if(!evMode)return;
  const q=String(($("#snap-q")&&$("#snap-q").value)||"").trim();
  if(q)runEvidenceSearch();
}
function clearEvidenceSearch(){
  const qEl=$("#snap-q"),pEl=$("#ev-project"),aEl=$("#ev-agent"),sEl=$("#ev-since"),bEl=$("#ev-budget"),mEl=$("#ev-inc-mem"),rEl=$("#ev-redact");
  if(qEl)qEl.value="";
  if(pEl)pEl.value="";
  if(aEl)aEl.value="";
  if(sEl)sEl.value="";
  if(bEl)bEl.value="2048";
  if(mEl)mEl.checked=false;
  if(rEl)rEl.checked=false;
  evQuery="";evData=null;evSelected=new Set();evExpandedAll=false;
  renderEvidenceIdle();
}
function applyEvidenceExample(q){
  const qEl=$("#snap-q");
  if(qEl)qEl.value=String(q||"");
  if(!evMode){setSnapSearchMode("deep");return;}
  runEvidenceSearch();
}
function switchToNormalSearchKeepQuery(){
  setSnapSearchMode("normal");
}
function renderEvidenceIdle(){
  const meta=$("#snap-meta"),list=$("#snap-list");
  if(meta)meta.textContent="深度证据检索 · 返回带来源定位的原始对话片段";
  if(!list)return;
  list.innerHTML=
    '<div class="ev-idle card">'+
      '<div class="ev-idle-t">找回报错、根因与修复过程，而不只是找到哪段对话</div>'+
      '<div class="ev-idle-d">输入报错信息、文件名、决策关键词或问题描述，按回车开始深度检索。</div>'+
      '<div class="ev-diff-grid">'+
        '<div class="ev-diff-box"><b>普通搜索</b><span>按关键词列出匹配的会话，适合快速找回某段聊天</span></div>'+
        '<div class="ev-diff-box deep"><b>深度检索</b><span>跨会话提取消息级证据（报错 / 根因 / 修复 / 验证），可溯源并打包交接给另一个 AI</span></div>'+
      '</div>'+
      '<div class="ev-ex-row"><span class="ev-ex-lbl">示例检索：</span>'+
        '<button type="button" class="pill-btn" onclick="applyEvidenceExample(\'SQLite 并发写入锁冲突\')">SQLite 并发写入锁冲突</button>'+
        '<button type="button" class="pill-btn" onclick="applyEvidenceExample(\'WinError 32\')">WinError 32</button>'+
        '<button type="button" class="pill-btn" onclick="applyEvidenceExample(\'回调幂等性\')">回调幂等性</button>'+
      '</div>'+
    '</div>';
}

async function runEvidenceSearch(){
  if(!evMode){setSnapSearchMode("deep");return;}
  const params=_evParams();
  if(!params.query){
    evQuery="";evData=null;evSelected=new Set();
    renderEvidenceIdle();return;
  }
  evQuery=params.query;
  const list=$("#snap-list"),meta=$("#snap-meta");
  if(meta)meta.textContent="深度检索「"+params.query+"」…";
  if(list)list.innerHTML='<div class="skel" style="width:48%"></div><div class="skel" style="width:86%;height:68px"></div><div class="skel" style="width:80%;height:68px"></div>';
  try{
    const d=await evSeq(()=>api("/evidence/search",{
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify(params)
    }));
    evData=d||{query:params.query,results:[]};
    const validIds=new Set(_evItems().map(_evId));
    const nextSel=new Set();
    evSelected.forEach(id=>{if(validIds.has(id))nextSel.add(id)});
    evSelected=nextSel;
    evExpandedAll=false;
    renderEvidenceResults(evData);
  }catch(e){
    if(e&&e.stale)return;
    if(meta)meta.textContent="";
    if(list)list.innerHTML=indexErrHtml(e,"深度检索失败："+String(e&&e.message||e),"runEvidenceSearch()");
  }
}

function _evRenderSegment(sg,srcType,query,cardKey){
  const ri=_evRoleInfo(sg.role,sg.type,srcType);
  const raw=String(sg.text||"");
  const isLong=_evIsLongText(raw);
  const blkTag=(sg.block!=null&&Number(sg.block)>=0)?('<span class="ev-seg-blk">#'+(Number(sg.block)+1)+'</span>'):"";
  const tsTag=sg.ts?('<span class="ev-seg-ts">'+esc(ftime(sg.ts))+'</span>'):"";
  const truncTag=sg.truncated?'<span class="chip warn">已截断</span>':"";
  const bodyHtml=isLong
    ?('<details class="ev-fold" data-ev-fold="'+esc(cardKey)+'"'+(evExpandedAll?' open':'')+'>'+
        '<summary><span class="ev-fold-pv">'+esc(raw.replace(/\s+/g," ").trim().slice(0,110))+'…</span>'+
        '<span class="ev-fold-act"><span class="ev-fold-lbl-c">展开 ('+num(raw.length)+' 字)</span><span class="ev-fold-lbl-o">收起 ('+num(raw.length)+' 字)</span></span></summary>'+
        '<pre class="ev-pre">'+esc(raw)+'</pre></details>')
    :('<pre class="ev-pre">'+esc(raw)+'</pre>');
  return '<div class="ev-seg '+ri.cls+'">'+
    '<div class="ev-seg-hd"><span class="ev-role '+ri.cls+'">'+esc(ri.label)+'</span>'+blkTag+tsTag+truncTag+'</div>'+
    bodyHtml+
  '</div>';
}

function _evSyncBulkBar(){
  const items=_evItems();
  const selCount=evSelected.size;
  const selTok=_evSelectedTokenEst();
  const cntEl=$("#ev-sel-count");
  if(cntEl)cntEl.textContent="已选 "+num(selCount)+" 条 · 约 "+num(selTok)+" tokens（估算）";
  const allBtn=$("#ev-sel-all-btn");
  if(allBtn)allBtn.textContent=(items.length&&selCount>=items.length)?"取消全选":"全选";
  const cpBtn=$("#ev-copy-sel-btn"),mdBtn=$("#ev-exp-md-btn");
  if(cpBtn)cpBtn.disabled=(selCount===0);
  if(mdBtn)mdBtn.disabled=(selCount===0);
}

function renderEvidenceResults(d){
  const list=$("#snap-list"),meta=$("#snap-meta");
  if(!list)return;
  const items=Array.isArray(d&&d.results)?d.results:[];
  const q=String((d&&d.query)||evQuery||"");
  const total=d&&d.total!=null?d.total:items.length;
  const sessN=d&&d.sessions_count!=null?d.sessions_count:new Set(items.map(x=>x.snapshot_id||x.session_id||"").filter(Boolean)).size;
  const estTok=d&&d.estimated_tokens!=null?d.estimated_tokens:items.reduce((s,x)=>s+(+x.token_estimate||0),0);
  const budTok=d&&d.budget_tokens!=null?d.budget_tokens:(_evParams().budget_tokens||2048);
  const trimmed=!!(d&&(d.trimmed||d.truncated_any));
  if(meta){
    meta.innerHTML='深度检索「'+esc(q)+'」 <button type="button" class="xbtn" onclick="clearEvidenceSearch()">清空 ×</button>';
  }
  if(!items.length){
    list.innerHTML=
      '<div class="empty">'+WARN+
      '<div>未找到与「'+esc(q)+'」相关的证据片段 — 可放宽项目/时间筛选、开启「含记忆」，或切回普通搜索扩大范围</div>'+
      '<div class="ev-empty-acts">'+
        '<button type="button" class="btn sm" onclick="switchToNormalSearchKeepQuery()">切到普通搜索试试</button>'+
        '<button type="button" class="btn sm" onclick="clearEvidenceSearch()">清空筛选条件</button>'+
      '</div></div>';
    return;
  }
  const summaryHtml=
    '<div class="ev-summary">'+
      '<div class="ev-sum-main">找到 <b class="num">'+num(total)+'</b> 条相关证据 · 来自 <b class="num">'+num(sessN)+'</b> 个会话 · 约 <b class="num">'+num(estTok)+'</b> / <b class="num">'+num(budTok)+'</b> tokens（估算）</div>'+
      '<div class="ev-sum-tags">'+
        (trimmed?'<span class="chip warn" title="超出预算或单块长度上限，部分内容已裁剪">已裁剪</span>':'')+
        (_evRedactOn()?'<span class="chip">脱敏导出已开启</span>':'')+
      '</div>'+
    '</div>';
  const selCount=evSelected.size,selTok=_evSelectedTokenEst();
  const bulkHtml=
    '<div class="ev-bulk" role="toolbar" aria-label="证据批量操作">'+
      '<button type="button" class="btn sm" id="ev-sel-all-btn" onclick="toggleEvidenceSelectAll()">'+(selCount>=items.length?'取消全选':'全选')+'</button>'+
      '<span class="ev-sel-count" id="ev-sel-count">已选 '+num(selCount)+' 条 · 约 '+num(selTok)+' tokens（估算）</span>'+
      '<div class="ev-bulk-acts">'+
        '<button type="button" class="btn sm" id="ev-fold-all-btn" onclick="toggleEvidenceAllFolds()">'+(evExpandedAll?'全部折叠':'全部展开')+'</button>'+
        '<button type="button" class="btn sm" id="ev-copy-sel-btn" onclick="copyEvidenceSelected()"'+(selCount===0?' disabled':'')+'>复制选中</button>'+
        '<button type="button" class="btn sm" id="ev-exp-md-btn" onclick="exportEvidenceMarkdown()"'+(selCount===0?' disabled':'')+'>导出 Markdown</button>'+
        '<button type="button" class="btn sm primary" id="ev-handoff-btn" onclick="openEvidenceHandoff()">生成任务交接包</button>'+
      '</div>'+
    '</div>';
  const cardsHtml=items.map((it,idx)=>{
    const eid=_evId(it);
    const checked=evSelected.has(eid);
    const sid=String(it.snapshot_id||"");
    const hasSid=!!sid;
    const proj=it.project_name||it.project||"未分组";
    const segs=Array.isArray(it.segments)&&it.segments.length
      ?it.segments
      :[{block:it.block_start,role:it.role,type:it.source_type,text:it.content||"",truncated:!!it.truncated,ts:it.timestamp}];
    const segsHtml=segs.map(sg=>_evRenderSegment(sg,it.source_type,q,eid)).join("");
    const memTag=(String(it.source_type||"").toLowerCase()==="memory"||it.memory_kind)
      ?'<span class="chip pin">'+esc(it.memory_kind?("记忆 · "+it.memory_kind):"记忆")+'</span>':"";
    const bs=(it.block_start!=null)?Number(it.block_start):0;
    const be=(it.block_end!=null)?Number(it.block_end):bs;
    const srcBtn=hasSid
      ?'<button type="button" class="btn sm" data-ev-id="'+esc(eid)+'" onclick="viewEvidenceSource(this.dataset.evId)">查看来源</button>'
      :'<button type="button" class="btn sm" disabled title="该记忆未关联快照">无来源快照</button>';
    const sidHtml=hasSid
      ?'<button type="button" class="linklike sid" title="'+esc(sid)+'" data-ev-id="'+esc(eid)+'" onclick="viewEvidenceSource(this.dataset.evId)">'+esc(shortSid(sid))+'</button>'
      :'<span class="mono hint">memory</span>';
    return '<article class="ev-card'+(checked?' sel':'')+'" data-ev-id="'+esc(eid)+'">'+
      '<div class="ev-card-hd">'+
        '<label class="ev-card-chk"><input type="checkbox" aria-label="选择证据 E'+(idx+1)+'"'+(checked?' checked':'')+' data-ev-chk="'+esc(eid)+'" onchange="toggleEvidenceSelect(this.dataset.evChk,this.checked)"><span class="ev-badge">E'+(idx+1)+'</span></label>'+
        agentCell(it.agent)+memTag+
        '<span class="ev-proj" title="'+esc(it.project||proj)+'">'+esc(proj)+'</span>'+
        '<span class="ev-meta-r">'+
          sidHtml+
          '<span class="chip">'+esc(_evBlockRangeText(it))+'</span>'+
          '<span class="mono hint" title="'+esc(it.timestamp||"")+'">'+esc(ftime(it.timestamp))+'</span>'+
          (it.token_estimate?'<span class="mono hint">~'+num(it.token_estimate)+' tok</span>':'')+
          (it.truncated?'<span class="chip warn">已截断</span>':'')+
        '</span>'+
      '</div>'+
      '<div class="ev-segs">'+segsHtml+'</div>'+
      '<div class="ev-card-foot">'+
        '<span class="hint mono">'+(hasSid?("块 "+num(bs+1)+(be>bs?("–"+num(be+1)):"")):"长期记忆")+'</span>'+
        '<div class="ev-card-acts">'+
          '<button type="button" class="btn sm" data-ev-id="'+esc(eid)+'" onclick="toggleEvidenceCardFold(this.dataset.evId)">展开/收起长输出</button>'+
          srcBtn+
          '<button type="button" class="btn sm" data-ev-id="'+esc(eid)+'" onclick="copyEvidenceOne(this.dataset.evId)">复制</button>'+
        '</div>'+
      '</div>'+
    '</article>';
  }).join("");
  list.innerHTML=summaryHtml+bulkHtml+'<div class="ev-list">'+cardsHtml+'</div>';
}

function toggleEvidenceSelect(id,checked){
  const k=String(id||"");if(!k)return;
  if(checked)evSelected.add(k);else evSelected.delete(k);
  const cards=$$("#snap-list .ev-card");
  cards.forEach(c=>{if(c.dataset&&c.dataset.evId===k&&c.classList)c.classList.toggle("sel",!!checked)});
  _evSyncBulkBar();
}
function toggleEvidenceSelectAll(){
  const items=_evItems();if(!items.length)return;
  const allOn=evSelected.size>=items.length;
  evSelected=new Set();
  if(!allOn)items.forEach(it=>evSelected.add(_evId(it)));
  $$("#snap-list input[data-ev-chk]").forEach(el=>{el.checked=!allOn});
  $$("#snap-list .ev-card").forEach(c=>{if(c.classList)c.classList.toggle("sel",!allOn)});
  _evSyncBulkBar();
}
function toggleEvidenceCardFold(id){
  const folds=$$('#snap-list details[data-ev-fold="'+String(id||"").replace(/"/g,"")+'"]');
  if(!folds.length)return;
  const anyClosed=[...folds].some(f=>!f.open);
  folds.forEach(f=>{f.open=anyClosed});
}
function toggleEvidenceAllFolds(){
  evExpandedAll=!evExpandedAll;
  $$("#snap-list details.ev-fold").forEach(f=>{f.open=evExpandedAll});
  const btn=$("#ev-fold-all-btn");
  if(btn)btn.textContent=evExpandedAll?"全部折叠":"全部展开";
}
function viewEvidenceSource(id){
  const it=_evFind(id);
  if(!it||!it.snapshot_id){toast("该条证据未关联快照",1);return;}
  const bs=it.block_start!=null?Number(it.block_start):0;
  const be=it.block_end!=null?Number(it.block_end):bs;
  const rng=be>bs?("#"+(bs+1)+"–#"+(be+1)):("#"+(bs+1));
  toast("已定位到来源块 "+rng+" · 关闭抽屉后保留检索与勾选");
  snapDetail(it.snapshot_id,it.timestamp||"",{
    view:"msg",
    focusBlock:bs,
    focusEnd:be,
    focusQuery:evQuery||""
  });
}

async function copyEvidenceOne(id){
  const it=_evFind(id);if(!it)return;
  const redact=_evRedactOn();
  try{
    const r=await api("/evidence/export",{
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({
        query:evQuery,
        task:evQuery,
        selections:[_evToSelection(it)],
        format:"text",
        redact:redact,
        budget_tokens:Math.max(512,_evParams().budget_tokens||2048)
      })
    });
    const note=redact?(" · "+EV_REDACT_NOTE+(r.redacted_count?("（替换 "+num(r.redacted_count)+" 处）"):"")):"";
    await copyText(String(r.content||""),"已复制证据片段"+note);
  }catch(e){
    if(redact){toast("脱敏导出失败，未执行复制："+String(e&&e.message||e),1);return;}
    await copyText(_evLocalFormatText([it]),"已复制证据片段");
  }
}
async function copyEvidenceSelected(){
  const sels=_evSelectionsPayload();
  if(!sels.length){toast("请先勾选至少一条证据",1);return;}
  const redact=_evRedactOn();
  try{
    const r=await api("/evidence/export",{
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({
        query:evQuery,
        task:evQuery,
        selections:sels,
        format:"text",
        redact:redact,
        budget_tokens:Math.max(2048,_evParams().budget_tokens||2048)
      })
    });
    const note=redact?(" · "+EV_REDACT_NOTE+(r.redacted_count?("（替换 "+num(r.redacted_count)+" 处）"):"")):"";
    await copyText(String(r.content||""),"已复制 "+num(sels.length)+" 条证据"+note);
  }catch(e){
    if(redact){toast("脱敏复制失败："+String(e&&e.message||e),1);return;}
    const items=_evItems().filter(it=>evSelected.has(_evId(it)));
    await copyText(_evLocalFormatText(items),"已复制 "+num(items.length)+" 条证据");
  }
}
async function exportEvidenceMarkdown(){
  const sels=_evSelectionsPayload();
  if(!sels.length){toast("请先勾选至少一条证据",1);return;}
  const redact=_evRedactOn();
  try{
    const r=await api("/evidence/export",{
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify({
        query:evQuery,
        task:evQuery,
        selections:sels,
        format:"markdown",
        redact:redact,
        budget_tokens:Math.max(2048,_evParams().budget_tokens||2048)
      })
    });
    const ok=_evTriggerDownload(String(r.content||""),r.filename||"context-vault-evidence.md");
    if(ok){
      const note=redact?(" · "+EV_REDACT_NOTE+(r.redacted_count?("（替换 "+num(r.redacted_count)+" 处）"):"")):"";
      toast("已导出 Markdown（"+num(r.evidence_count||sels.length)+" 条 · 约 "+num(r.tokens_est||0)+" tok）"+note);
    }
  }catch(e){
    toast("导出 Markdown 失败："+String(e&&e.message||e),1);
  }
}

/* ================= 任务交接包预览对话框 ================= */
function _evHandoffMode(){
  const selR=$("#ev-ho-mode-sel");
  return (selR&&selR.checked&&!selR.disabled)?"selected":"query";
}
function onEvidenceHandoffModeChange(){
  const mode=_evHandoffMode();
  const note=$("#ev-ho-note");
  if(note){
    if(mode==="selected"){
      note.hidden=false;
      note.textContent="严格模式：仅使用已勾选的 "+num(evSelected.size)+" 条证据，不会混入未选中的其他会话。";
    }else{
      note.hidden=false;
      note.textContent="重新检索模式：将按当前任务描述与筛选条件重新召回证据。";
    }
  }
}
function openEvidenceHandoff(){
  const dlg=$("#ev-handoff-dlg");if(!dlg)return;
  evHandoffRes=null;
  const taskEl=$("#ev-ho-task");
  if(taskEl)taskEl.value=evQuery||String(($("#snap-q")&&$("#snap-q").value)||"").trim();
  const redEl=$("#ev-ho-redact");
  if(redEl)redEl.checked=_evRedactOn();
  const selN=evSelected.size;
  const selR=$("#ev-ho-mode-sel"),qryR=$("#ev-ho-mode-qry"),selH=$("#ev-ho-sel-hint");
  if(selR){selR.disabled=(selN===0);selR.checked=(selN>0);}
  if(qryR){qryR.checked=(selN===0);}
  if(selH){selH.textContent=selN>0?("仅使用当前勾选的 "+num(selN)+" 条证据"):"当前未勾选证据，请先勾选或切换重新检索";}
  const pre=$("#ev-ho-pre"),meta=$("#ev-ho-meta"),cp=$("#ev-ho-copy-btn"),dl=$("#ev-ho-dl-btn");
  if(pre)pre.textContent="选择生成方式后点击「生成预览」。";
  if(meta)meta.innerHTML="";
  if(cp)cp.disabled=true;
  if(dl)dl.disabled=true;
  onEvidenceHandoffModeChange();
  try{if(!dlg.open&&dlg.showModal)dlg.showModal()}catch(e){}
  if(selN>0||(taskEl&&taskEl.value.trim())){generateEvidenceHandoff();}
}
function closeEvidenceHandoff(){
  const dlg=$("#ev-handoff-dlg");
  if(dlg&&dlg.open&&dlg.close)dlg.close();
}
async function generateEvidenceHandoff(){
  const mode=_evHandoffMode();
  const task=String(($("#ev-ho-task")&&$("#ev-ho-task").value)||"").trim();
  const budget=Number(($("#ev-ho-budget")&&$("#ev-ho-budget").value)||4000)||4000;
  const incMem=!!($("#ev-ho-mem")&&$("#ev-ho-mem").checked);
  const redact=!!($("#ev-ho-redact")&&$("#ev-ho-redact").checked);
  const payload={
    query:task,
    task:task,
    budget_tokens:budget,
    include_memories:incMem,
    redact:redact
  };
  if(mode==="selected"){
    const sels=_evSelectionsPayload();
    if(!sels.length){toast("请先勾选至少一条证据",1);return;}
    payload.selections=sels;
  }else{
    if(!task){toast("请输入任务描述后再生成交接包",1);return;}
    const fp=_evParams();
    payload.limit=8;
    if(fp.project)payload.project=fp.project;
    if(fp.agent)payload.agent=fp.agent;
    if(fp.since)payload.since=fp.since;
  }
  const btn=$("#ev-ho-gen-btn"),pre=$("#ev-ho-pre"),meta=$("#ev-ho-meta"),cp=$("#ev-ho-copy-btn"),dl=$("#ev-ho-dl-btn");
  if(btn){btn.disabled=true;btn.textContent="生成中…"}
  if(pre)pre.textContent="正在本地组装任务交接包…";
  try{
    const r=await api("/handoff/task",{
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body:JSON.stringify(payload)
    });
    evHandoffRes=r;
    const md=String((r&&(r.brief||r.markdown||r.content))||"");
    if(pre)pre.textContent=md||"(无匹配内容)";
    const evN=(r&&r.evidence_count!=null)?r.evidence_count:(Array.isArray(r&&r.evidence)?r.evidence.length:0);
    const sN=(r&&r.sessions_count!=null)?r.sessions_count:0;
    const mN=(r&&r.memories_count!=null)?r.memories_count:(Array.isArray(r&&r.memories)?r.memories.length:0);
    const tok=(r&&(r.tokens_est!=null?r.tokens_est:r.estimated_tokens))||0;
    const redN=(r&&r.redacted_count)||0;
    const trimmed=!!(r&&r.trimmed);
    if(meta){
      meta.innerHTML=
        '<span class="chip">证据 '+num(evN)+' 条</span>'+
        (sN?'<span class="chip">会话 '+num(sN)+' 个</span>':'')+
        '<span class="chip">记忆 '+num(mN)+' 条</span>'+
        '<span class="chip">约 '+num(tok)+' tokens（估算）</span>'+
        (trimmed?'<span class="chip warn">超出预算已裁剪</span>':'')+
        ((redact||redN>0)?'<span class="chip warn">'+esc(EV_REDACT_NOTE+(redN?(' · 替换 '+num(redN)+' 处'):''))+'</span>':'');
    }
    if(cp)cp.disabled=!md;
    if(dl)dl.disabled=!md;
  }catch(e){
    evHandoffRes=null;
    if(pre)pre.textContent="生成失败："+String(e&&e.message||e);
    if(meta)meta.innerHTML="";
    if(cp)cp.disabled=true;
    if(dl)dl.disabled=true;
    toast("生成任务交接包失败："+String(e&&e.message||e),1);
  }
  if(btn){btn.disabled=false;btn.textContent="生成预览"}
}
async function copyEvidenceHandoff(){
  const md=String((evHandoffRes&&(evHandoffRes.brief||evHandoffRes.markdown||evHandoffRes.content))||"");
  if(!md)return;
  const redact=!!($("#ev-ho-redact")&&$("#ev-ho-redact").checked);
  const redN=(evHandoffRes&&evHandoffRes.redacted_count)||0;
  const note=(redact||redN>0)?(" · "+EV_REDACT_NOTE):"";
  await copyText(md,"已复制任务交接包"+note);
}
function downloadEvidenceHandoff(){
  const md=String((evHandoffRes&&(evHandoffRes.brief||evHandoffRes.markdown||evHandoffRes.content))||"");
  if(!md)return;
  const ok=_evTriggerDownload(md,(evHandoffRes&&evHandoffRes.filename)||"context-vault-handoff.md");
  if(ok)toast("已导出任务交接包 .md 文件");
}
