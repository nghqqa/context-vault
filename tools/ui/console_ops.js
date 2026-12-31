/* ================= 设置与运维 (MCP / Ollama 语义层 / 额度 Token / 备份与裁剪) ================= */
const opsSeq=seqGuard();
let opsMcpSel=new Set(),opsMcpBooted=false,opsMcpShowMore=false;
function opsSyncMcpBtn(){
  const btn=$("#ops-mcp-apply-btn");if(!btn)return;
  const n=opsMcpSel.size;
  btn.textContent="接入已选 ("+n+")";
  btn.disabled=(n===0);
}
function opsMcpToggle(id,checked){
  if(!id)return;
  if(checked)opsMcpSel.add(id);else opsMcpSel.delete(id);
  opsSyncMcpBtn();
}
function renderMcpClients(mcp){
  const mb=$("#ops-mcp-box");if(!mb)return;
  mb.dataset.loaded="1";
  const rows=(mcp&&mcp.clients)||[];
  const validIds=new Set();
  if(!opsMcpBooted){
    opsMcpSel.clear();
    rows.forEach(c=>{
      const appDet=(c.app_detected!==undefined)?!!c.app_detected:(!!c.detected&&!c.residual);
      if(!c.installed&&!c.residual&&appDet)opsMcpSel.add(c.id);
    });
    opsMcpBooted=true;
  }else{
    rows.forEach(c=>{if(!c.installed&&c.detected)validIds.add(c.id);});
    opsMcpSel=new Set([...opsMcpSel].filter(id=>validIds.has(id)));
  }
  const renderRow=c=>{
    const appDet=(c.app_detected!==undefined)?!!c.app_detected:(!!c.detected&&!c.residual);
    const residual=!!(c.residual!==undefined?c.residual:(c.detected&&!appDet));
    let dotCls="off",pillCls="muted",statusTxt="未检测到",statusTip="";
    if(c.installed&&residual){
      dotCls="warn";pillCls="warn";statusTxt="已接入 · 未检测到程序";
      statusTip="未检测到主程序，仅存在配置目录或残留 MCP 配置；如已卸载可点击右侧「移除」清理 context-vault 条目";
    }else if(c.installed){
      dotCls="ok";pillCls="ok";statusTxt="已接入";
    }else if(residual){
      dotCls="off";pillCls="muted";statusTxt="仅残留目录";
      statusTip="仅检测到配置目录而未检测到主程序（如已卸载），默认不勾选；如需仍可手动勾选接入";
    }else if(c.detected){
      dotCls="warn";pillCls="warn";statusTxt="已检测到 · 未接入";
    }
    const chkChecked=c.installed||opsMcpSel.has(c.id);
    const chkDisabled=c.installed||!c.detected;
    const actBtn=c.installed
      ?'<button class="btn sm'+(residual?" danger":"")+'" onclick="opsUninstallMcp(\''+esc(c.id)+'\')">移除</button>'
      :'<button class="btn sm" onclick="opsInstallMcp(\''+esc(c.id)+'\')"'+(c.detected?"":" disabled")+'>接入</button>';
    return '<div class="ops-row"><div class="ops-row-l">'+
      '<input type="checkbox" class="ops-mcp-chk" aria-label="选择 '+esc(c.name)+'"'+
      (chkChecked?" checked":"")+(chkDisabled?" disabled":"")+
      ' onchange="opsMcpToggle(\''+esc(c.id)+'\',this.checked)">'+
      '<span class="dot '+dotCls+'"></span>'+
      '<span class="ops-row-name">'+esc(c.name)+'</span>'+
      '<span class="pill '+pillCls+'"'+(statusTip?' title="'+esc(statusTip)+'"':"")+'>'+statusTxt+'</span>'+
      '<span class="ops-row-sub" title="'+esc(c.config||"")+'">'+esc(truncPath(c.config||"",56))+'</span></div>'+
      actBtn+'</div>';
  };
  const isPrimary=c=>{
    const appDet=(c.app_detected!==undefined)?!!c.app_detected:(!!c.detected&&!c.residual);
    return !!(c.installed||appDet);
  };
  let primaryRows=rows.filter(isPrimary);
  let secondaryRows=rows.filter(c=>!isPrimary(c));
  if(!primaryRows.length){primaryRows=rows;secondaryRows=[];}
  const moreHtml=secondaryRows.length
    ?('<details class="ops-mcp-more"'+(opsMcpShowMore?" open":"")+' ontoggle="opsMcpShowMore=this.open">'+
        '<summary>其他受支持的客户端（未检测到程序 · '+secondaryRows.length+'）</summary>'+
        '<div class="ops-mcp-more-body">'+secondaryRows.map(renderRow).join("")+'</div></details>')
    :"";
  mb.innerHTML=
    primaryRows.map(renderRow).join("")+
    moreHtml+
    '<div class="hint" style="margin-top:8px;overflow-wrap:anywhere">MCP 启动命令：<code class="mono">'+esc((mcp&&mcp.server_cmd)||"")+'</code></div>'+
    '<div id="ops-mcp-out"></div>';
  opsSyncMcpBtn();
}
let opsAuditKind="all";
function renderOpsBackupsList(bk){
  const items=(bk&&Array.isArray(bk.backups))?bk.backups:[];
  if(!items.length)return '<div class="hint" style="margin-top:8px">暂无历史 zip 备份</div>';
  return '<details class="ops-mcp-more ops-bk-more"><summary>历史备份清单（'+num(items.length)+' 份 · 校验与下载）</summary>'+
    '<div class="ops-mcp-more-body">'+
    items.slice(0,20).map(it=>{
      const ok=it.valid_zip&&it.has_db;
      const st=ok?'<span class="pill ok">完整</span>':'<span class="pill err">异常</span>';
      const qn=encodeURIComponent(it.name);
      return '<div class="ops-bk-row">'+
        '<div class="ops-bk-meta">'+st+' <code>'+esc(it.name)+'</code> · '+(it.size_mb||0)+' MB · '+num(it.snapshots_count||0)+' 快照</div>'+
        '<div class="ops-bk-acts">'+
          '<button class="btn xs" type="button" data-bk="'+esc(it.name)+'" onclick="opsVerifyBackup(this.dataset.bk)">校验</button>'+
          '<button class="btn xs" type="button" data-bk="'+esc(it.name)+'" onclick="opsDownloadBackup(this.dataset.bk)" data-dl="'+qn+'">下载</button>'+
        '</div></div>';
    }).join("")+
    '</div></details>';
}
function renderOpsAudit(audit){
  const box=$("#ops-audit-box");if(!box)return;
  $$("#ops-audit-filters button").forEach(b=>b.classList.toggle("on",(b.dataset.k||"all")===opsAuditKind));
  if(!audit){box.innerHTML='<div class="hint">本地运维日志暂不可用</div>';return}
  const s=audit.summary||{};
  const tl=Array.isArray(audit.timeline)?audit.timeline:[];
  const kindMeta={
    sync:["同步","ok"],
    backup:["备份","muted"],
    migrate:["迁移","warn"],
    mcp:["MCP","muted"],
    error:["失败","err"]
  };
  const kindPill=(k,st)=>{
    if(String(st||"").toLowerCase()==="error"||k==="error")return '<span class="pill err">失败</span>';
    const m=kindMeta[k];
    if(m)return '<span class="pill '+m[1]+'">'+m[0]+'</span>';
    return '<span class="pill muted">'+esc(k||"ops")+'</span>';
  };
  let html='<div class="ops-audit-sum">'+
    '<span class="pill muted">总记录 '+num(audit.total_events||0)+'</span>'+
    '<span class="pill ok">同步 '+num(s.sync||0)+'</span>'+
    '<span class="pill muted">备份/裁剪 '+num(s.backup||0)+'</span>'+
    '<span class="pill '+((s.migrate||0)>0?"warn":"muted")+'">迁移 '+num(s.migrate||0)+'</span>'+
    '<span class="pill muted">MCP '+num(s.mcp||0)+'</span>'+
    '<span class="pill '+((s.error||0)>0?"err":"muted")+'">失败 '+num(s.error||0)+'</span>'+
    '</div>';
  if(!tl.length){
    box.innerHTML=html+'<div class="hint">暂无本地运维记录</div>';
    return;
  }
  html+=tl.slice(0,7).map(day=>{
    const evs=(day.events||[]).slice(0,12).map(ev=>{
      const detail=ev.detail||"";
      return '<div class="ops-audit-ev">'+
        '<span class="ops-audit-ts">'+esc(ev.ts||"")+'</span>'+
        kindPill(ev.kind,ev.status)+
        (ev.action?'<code>'+esc(ev.action)+'</code>':"")+
        (detail?'<span class="ops-audit-detail">'+esc(detail)+'</span>':"")+
        '</div>';
    }).join("");
    return '<div class="ops-audit-day"><div class="ops-audit-day-h">'+esc(day.day||"")+
      ' ('+num((day.events||[]).length)+' 条)</div>'+evs+'</div>';
  }).join("");
  box.innerHTML=html;
}
async function loadOpsAudit(kind){
  if(kind)opsAuditKind=kind;
  $$("#ops-audit-filters button").forEach(b=>b.classList.toggle("on",(b.dataset.k||"all")===opsAuditKind));
  try{
    const audit=await api("/ops/log?limit=80&kind="+encodeURIComponent(opsAuditKind));
    renderOpsAudit(audit);
  }catch(e){
    const box=$("#ops-audit-box");
    if(box)box.innerHTML='<div class="hint">运维日志加载失败：'+esc((e&&e.message)||e)+'</div>';
  }
}
let startupSaving=false,startupReadId=0;
function renderOpsStartup(data){
  const btn=$("#ops-startup-switch");
  const ok=data&&data.available&&typeof data.enabled==="boolean";
  btn.disabled=!ok;
  btn.setAttribute("aria-checked",String(!!(ok&&data.enabled)));
  $("#ops-startup-state").textContent=ok?(data.enabled?"已开启":"已关闭"):"不可用";
  $("#ops-startup-hint").textContent=ok?"登录 Windows 后自动启动 Context Vault 并常驻托盘。":
    (data&&data.error||"请从 Windows 托盘版打开控制台。");
}
async function refreshOpsStartup(){
  if(startupSaving||!$("#ops-startup-switch"))return;
  const id=++startupReadId;
  try{
    const data=await api("/ops/autostart");
    if(id===startupReadId)renderOpsStartup(data);
  }catch(e){
    if(id===startupReadId)renderOpsStartup({error:"无法读取开机自启设置，请刷新重试。"+e.message});
  }
}
async function setOpsStartup(enabled){
  const btn=$("#ops-startup-switch");
  if(startupSaving||btn.disabled)return;
  startupSaving=true;
  ++startupReadId;
  btn.disabled=true;
  $("#ops-startup-state").textContent="保存中…";
  try{
    const data=await api("/ops/autostart",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({enabled})});
    renderOpsStartup(data);
  }catch(e){
    startupSaving=false;
    toast("开机自启设置失败："+e.message,1);
    await refreshOpsStartup();
  }finally{startupSaving=false}
}
window.addEventListener("focus",()=>{if(curTab==="ops")refreshOpsStartup()});
async function checkDshImports(btn){
  const out=$("#ops-dsh-result");
  btn.disabled=true;
  out.textContent="正在核对本机导入记录和标题缓存…";
  try{
    const d=await api("/ops/dsh-health");
    out.textContent=d.checked?
      "检查 "+num(d.checked)+" 条已导入会话。校验一致 "+num(d.verified)+"，内容有变化 "+num(d.changed)+
      "，旧记录无校验值 "+num(d.legacy)+"。标题缓存缺失 "+num(d.missing_cache)+"，异常 "+num(d.invalid_cache)+
      "，工作区不匹配 "+num(d.unregistered)+"，无法读取 "+num(d.unreadable)+"。"+
      (d.changed||d.legacy?" 重导时将保留已变化或无校验值的会话。":""):
      "当前 Vault 没有可检查的 Harness 导入文件。";
  }catch(e){out.textContent="检查失败："+e.message}
  finally{btn.disabled=false}
}
async function loadOps(probeSem){
  refreshOpsStartup();
  try{
    const [mcp,st,bk,audit,upd]=await opsSeq(()=>Promise.all([
      api("/ops/mcp"),
      api("/ops/status"+(probeSem?"?probe=1":"")),
      api("/ops/backups").catch(()=>null),
      api("/ops/log?limit=80&kind="+encodeURIComponent(opsAuditKind)).catch(()=>null),
      api("/ops/update/status").catch(()=>null),
    ]));
    if(upd&&typeof renderTopUpdateBadge==="function")renderTopUpdateBadge(upd);
    renderMcpClients(mcp);
    const sb=$("#ops-sem-box");
    if(sb){
      const sem=(st&&st.semantic)||{};
      const emb=sem.embeddings||{},llm=sem.llm||{};
      const hostVal=(emb.url||"").replace(/\/v1\/embeddings.*$/,"")||"http://127.0.0.1:11434";
      sb.innerHTML=
        '<div class="ops-kv">'+
        '<b>向量重排</b><span>'+(emb.configured?('<span class="pill ok">已配置</span> '+esc(emb.model||"")+(emb.reachable===true?" · 在线":(emb.reachable===false?" · 不可达":""))):'<span class="pill">未开启 (纯本地零外发)</span>')+'</span>'+
        '<b>本地 LLM</b><span>'+(llm.configured?('<span class="pill ok">已配置</span> '+esc(llm.model||"")+(llm.reachable===true?" · 在线":(llm.reachable===false?" · 不可达":""))):'<span class="pill">未开启</span>')+'</span>'+
        '</div>'+
        '<div class="ops-form">'+
        '<div class="ops-form-row"><div class="ops-form-field"><label for="ops-ol-host">Ollama 服务地址</label><input id="ops-ol-host" value="'+esc(hostVal)+'" placeholder="http://127.0.0.1:11434"></div></div>'+
        '<div class="ops-form-row">'+
          '<div class="ops-form-field"><label for="ops-ol-emb">向量模型（Embedding）</label><input id="ops-ol-emb" value="'+esc(emb.model||"nomic-embed-text")+'" placeholder="nomic-embed-text"></div>'+
          '<div class="ops-form-field"><label for="ops-ol-llm">精炼模型（LLM）</label><input id="ops-ol-llm" value="'+esc(llm.model||"qwen2.5:7b")+'" placeholder="qwen2.5:7b"></div>'+
        '</div></div>'+
        '<div class="ops-acts">'+
          '<button class="btn sm" id="ops-ol-save-btn" onclick="opsConfigureOllama(this)">保存并启用 Ollama</button>'+
          '<button class="btn sm" onclick="opsSemanticRun(\'refine\',this)">LLM 精炼记忆</button>'+
          '<button class="btn sm" onclick="opsSemanticRun(\'titles\',this)">生成会话标题</button>'+
        '</div><div id="ops-sem-out"></div>';
    }
    const qb=$("#ops-quota-box");
    if(qb){
      qb.innerHTML=
        '<div class="ops-kv">'+
        '<b>智谱实时额度</b><span>'+(st&&st.plan_token_set?('<span class="pill ok">已配置</span> '+esc(st.plan_token_hint||"***")):'<span class="pill">未配置</span>')+'</span>'+
        '<b>自定义额度池</b><span>'+(st&&st.accounts_configured?'<span class="pill ok">vault/accounts.json 已生效</span>':'<span class="hint">按 7d 峰值纯消耗模式展示</span>')+'</span>'+
        '</div>'+
        '<div class="ops-form"><div class="ops-form-row">'+
          '<input type="password" id="ops-plan-tok" placeholder="粘贴智谱 Coding Plan Token（仅存本机 vault/plan_token.json）" aria-label="智谱 Coding Plan Token">'+
          '<button class="btn sm" id="ops-tok-save-btn" onclick="opsSavePlanToken(false,this)">保存并校验</button>'+
          (st&&st.plan_token_set?'<button class="btn sm" onclick="opsSavePlanToken(true,this)">清除</button>':"")+
        '</div></div><div id="ops-quota-out"></div>';
    }
    const mt=$("#ops-maint-box");
    if(mt){
      const lb=st&&st.latest_backup;
      const modeLbl=(st&&st.desktop_window)
        ?("Windows 桌面应用 · 底座 v"+((st&&st.runtime_version)||2)+"（支持热更新）")
        :((st&&st.runtime_mode)?("Windows 托盘底座 v"+((st&&st.runtime_version)||1)+"（支持热更新）"):((st&&st.frozen)?"Windows 便携单文件版":"源码模式"));
      const ru=upd&&upd.ready_update;
      const updBadge=ru&&ru.version
        ?('<span class="pill ok">v'+esc(ru.version)+' 已预检就绪'+(ru.size_bytes?' · '+Math.max(1,Math.round(ru.size_bytes/1024))+' KB':'')+'</span>')
        :((upd&&upd.runtime_mode)?'<span class="hint">后台自动检查热更新</span>':'<span class="hint">安装桌面版即可支持应用内热更新</span>');
      mt.innerHTML=
        '<div class="ops-kv">'+
        '<b>当前版本</b><span>v'+esc((st&&st.version)||"?")+' ('+esc(modeLbl)+')</span>'+
        '<b>应用热更新</b><span>'+updBadge+'</span>'+
        '<b>数据目录</b><span>'+esc((st&&st.vault)||"")+'</span>'+
        '<b>存储占用</b><span>vault.db '+((st&&st.db_mb)||0)+' MB · 倒排索引 '+((st&&st.index_mb)||0)+' MB</span>'+
        '<b>本地备份</b><span>'+(lb?(esc(lb.name)+' ('+lb.size_mb+' MB · 共 '+num(st.backups_count||0)+' 份)'):'暂无备份')+'</span>'+
        '</div>'+
        '<div class="ops-acts">'+
          (ru&&ru.version?'<button class="btn sm primary" onclick="applyHotUpdateFromUi(this)">立即热更新至 v'+esc(ru.version)+'</button>':'')+
          '<button class="btn sm" onclick="checkAppUpdateFromUi(this)">检查热更新</button>'+
          '<button class="btn sm" id="ops-bk-btn" onclick="opsBackupNow()">立即备份 (zip)</button>'+
          '<button class="btn sm" onclick="checkDshImports(this)">检查 Harness 导入</button>'+
          '<button class="btn sm" onclick="opsPrune(false)">预览可裁剪版本</button>'+
          '<button class="btn sm danger" onclick="opsPrune(true)">执行裁剪 (自动先备份)</button>'+
        '</div><div class="hint" id="ops-dsh-result" role="status"></div>'+renderOpsBackupsList(bk)+'<div id="ops-maint-out"></div>';
    }
    renderOpsAudit(audit);
    if(typeof loadOpsMcpPolicy==="function")loadOpsMcpPolicy();
    if(typeof loadOpsAutotrack==="function")loadOpsAutotrack();
  }catch(e){
    if(e&&e.stale)return;
    const mb=$("#ops-mcp-box");
    if(mb)mb.innerHTML=errEmpty("设置面板加载失败："+e.message,"loadOps(false)");
  }
}
async function _postMcpOp(url,payload,okToast,errPrefix){
  const out=$("#ops-mcp-out");
  try{
    const r=await api(url,{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify(payload)});
    const lines=((r&&r.results)||[]).map(x=>"["+x.client+"] "+x.message).join("\n");
    if(typeof skData!=="undefined"){skData=null;skSelected.clear();}
    toast(okToast);
    await loadOps(false);
    const out2=$("#ops-mcp-out");
    if(out2&&lines)out2.innerHTML='<div class="ops-out">'+esc(lines)+'</div>';
  }catch(e){
    toast(errPrefix+"："+e.message,1);
    if(out)out.innerHTML='<div class="ops-out">'+esc(e.message)+'</div>';
  }
}
function opsInstallMcp(client){
  if(Array.isArray(client)){
    if(!client.length)return toast("请先勾选要接入的客户端",1);
    return _postMcpOp("/ops/mcp/install",{clients:client},"MCP 已接入所选客户端","MCP 接入失败");
  }
  return _postMcpOp("/ops/mcp/install",{client:client||"all"},"MCP 配置已执行","MCP 接入失败");
}
function opsInstallSelectedMcp(){
  const ids=[...opsMcpSel];
  if(!ids.length)return toast("请先勾选要接入的客户端",1);
  return opsInstallMcp(ids);
}
async function opsUninstallMcp(client){
  if(!client)return;
  if(!await askConfirm("将从该客户端配置中安全移除 context-vault 条目（会自动备份原配置文件为 .bak-cv，不会删除其他 MCP 服务或配置目录）。确认继续？"))return;
  return _postMcpOp("/ops/mcp/uninstall",{client:client},"已移除 context-vault MCP","MCP 移除失败");
}
async function opsConfigureOllama(btn){
  const host=($("#ops-ol-host")&&$("#ops-ol-host").value||"").trim()||"http://127.0.0.1:11434";
  const emb=($("#ops-ol-emb")&&$("#ops-ol-emb").value||"").trim()||"nomic-embed-text";
  const llm=($("#ops-ol-llm")&&$("#ops-ol-llm").value||"").trim()||"qwen2.5:7b";
  await withBusy(btn,"保存中…",async()=>{
    try{
      await api("/semantic/config",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({ollama:true,host:host,embed_model:emb,llm_model:llm,enable_llm:true})});
      toast("已保存本地 Ollama 语义配置");
      await loadOps(true);
    }catch(e){toast("配置保存失败："+e.message,1)}
  });
}
async function opsSemanticRun(kind,btn){
  const out=$("#ops-sem-out");
  await withBusy(btn,"执行中…",async()=>{
    if(out)out.innerHTML='<div class="ops-out">正在执行，请稍候…</div>';
    try{
      const url=kind==="titles"?"/semantic/titles":"/semantic/refine";
      const r=await api(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({limit:15})});
      const raw=JSON.stringify(r,null,2);
      if(r&&r.ok===false){
        const errMsg=String(r.error||"语义服务未就绪或执行失败");
        if(out)out.innerHTML='<div class="ops-out"><div style="color:var(--err)">执行未完成：'+esc(errMsg)+'</div><details style="margin-top:6px"><summary style="cursor:pointer;color:var(--ink-3)">查看详细返回 JSON</summary><pre style="margin:6px 0 0;white-space:pre-wrap;word-break:break-word">'+esc(raw)+'</pre></details></div>';
        toast(errMsg,1);
        return;
      }
      const errCnt=r&&Array.isArray(r.errors)?r.errors.length:(+(r&&r.errors)||0);
      const sum=kind==="titles"
        ?("生成会话标题：处理 "+num((r&&(r.updated??r.processed))||0)+" 条"+(r&&r.skipped!=null?" · 跳过 "+num(r.skipped):"")+(errCnt>0?" · 失败 "+num(errCnt):""))
        :("语义记忆精炼：扫描 "+num((r&&(r.scanned??r.processed))||0)+" 份快照 · 新增 "+num((r&&(r.added??r.refined??r.updated??r.memories))||0)+" 条"+(r&&r.superseded!=null?" · 替代旧记忆 "+num(r.superseded)+" 条":"")+(errCnt>0?" · 失败 "+num(errCnt):""));
      if(out)out.innerHTML='<div class="ops-out"><div>'+esc(sum)+'</div><details style="margin-top:6px"><summary style="cursor:pointer;color:var(--ink-3)">查看详细返回 JSON</summary><pre style="margin:6px 0 0;white-space:pre-wrap;word-break:break-word">'+esc(raw)+'</pre></details></div>';
      toast(errCnt>0?(kind==="titles"?"会话标题生成完成（含 "+num(errCnt)+" 条失败）":"语义记忆精炼完成（含 "+num(errCnt)+" 条失败）"):(kind==="titles"?"会话标题生成完成":"语义记忆精炼完成"),errCnt>0);
      loadOv();
    }catch(e){
      const hint="排查建议：请确认本机 Ollama 服务已启动（默认监听 127.0.0.1:11434），且所填模型已执行过 ollama pull；点击右上角「探测连接」可验证连通性。";
      if(out)out.innerHTML='<div class="ops-out"><div style="color:var(--err)">执行失败：'+esc(e.message)+'</div><div class="hint" style="margin-top:4px">'+hint+'</div><details style="margin-top:6px"><summary style="cursor:pointer;color:var(--ink-3)">查看原始错误信息</summary><pre style="margin:4px 0 0;white-space:pre-wrap;overflow-wrap:anywhere">'+esc(String(e.stack||e.message||e))+'</pre></details></div>';
      toast("执行失败："+e.message,1);
    }
  });
}
async function opsSavePlanToken(clear,btn){
  if(clear&&!await askConfirm("确认清除本机保存的智谱 Coding Plan Token？（不影响本地用量统计，仅停用实时额度探测）"))return;
  const tok=clear?"":(($("#ops-plan-tok")&&$("#ops-plan-tok").value)||"").trim();
  if(!clear&&!tok)return toast("请先粘贴 Token",1);
  await withBusy(btn,clear?"清除中…":"校验中…",async()=>{
    try{
      const r=await api("/ops/plan_token",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify(clear?{clear:true}:{token:tok,verify:true})});
      let probeErr="";
      if(clear){
        toast("已清除 Token");
      }else if(r.probe&&r.probe.ok){
        toast("Token 已保存并验证通过");
      }else if(r.probe&&!r.probe.ok){
        probeErr=(r.probe.error||"实时额度接口返回异常");
        toast("Token 已保存，但校验失败："+probeErr,1);
      }else{
        toast("Token 已保存（未执行在线校验）");
      }
      await loadOps(false);loadOv();
      if(probeErr){
        const out=$("#ops-quota-out");
        if(out)out.innerHTML='<div class="ops-out" style="border-color:var(--err-line);background:var(--err-bg);color:var(--err)">Token 已写入本机，但实时额度校验失败：'+esc(probeErr)+'\n请核对 Token 是否复制完整或是否已过期，然后重新保存。</div>';
      }
    }catch(e){toast("保存失败："+e.message,1)}
  });
}
async function opsLedgerSync(jumpOv){
  const btn=$("#ops-ledger-btn");if(btn)btn.disabled=true;
  try{
    const r=await api("/ops/ledger_sync",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});
    toast((r&&r.message)||"多端账本同步完成");
    const out=$("#ops-quota-out");if(out&&r&&r.message)out.innerHTML='<div class="ops-out">'+esc(r.message)+'</div>';
    loadOv();
    if(jumpOv)setTab("ov");
  }catch(e){toast("账本同步失败："+e.message,1)}
  if(btn)btn.disabled=false;
}
async function opsVerifyBackup(name){
  const out=$("#ops-maint-out");
  if(out)out.innerHTML='<div class="ops-out">正在校验 '+esc(name)+'…</div>';
  try{
    const r=await api("/ops/backup/verify?name="+encodeURIComponent(name));
    const msg=(r.ok?"校验通过: ":"校验失败: ")+esc(r.name)+
      " | 压缩校验="+(r.crc_ok?"OK":"BAD")+
      " | vault.db="+esc(r.db_check||"unknown")+
      " | 快照="+num(r.zip_snapshots||0)+
      (r.sha256?"\nSHA-256: "+esc(r.sha256):"")+
      (r.error?"\n错误: "+esc(r.error):"");
    if(out)out.innerHTML='<div class="ops-out">'+msg+'</div>';
    toast(r.ok?("备份完整: "+r.name):("备份异常: "+(r.error||r.name)),!r.ok);
  }catch(e){
    if(out)out.innerHTML='<div class="ops-out">'+esc((e&&e.message)||e)+'</div>';
    toast("校验失败："+((e&&e.message)||e),1);
  }
}
async function opsDownloadBackup(name){
  const url="/ops/backup/download?name="+encodeURIComponent(name);
  try{
    if(typeof URL!=="undefined"&&typeof URL.createObjectURL==="function"&&typeof Blob!=="undefined"&&typeof document!=="undefined"&&typeof document.createElement==="function"){
      const r=await fetch(url);
      if(!r.ok){
        const j=await r.json().catch(()=>({}));
        throw new ApiError((j&&j.error)||("HTTP "+r.status),r.status);
      }
      const blob=await r.blob();
      const a=document.createElement("a");
      const objUrl=URL.createObjectURL(blob);
      a.href=objUrl;a.download=name;
      if(document.body&&document.body.appendChild)document.body.appendChild(a);
      a.click();
      if(a.remove)a.remove();
      setTimeout(()=>{try{URL.revokeObjectURL(objUrl)}catch(e){}},1000);
      toast("开始下载备份："+name);
      return;
    }
    toast("下载就绪："+url);
  }catch(e){toast("下载失败："+((e&&e.message)||e),1)}
}
async function opsBackupNow(){
  const btn=$("#ops-bk-btn");if(btn){btn.disabled=true;btn.textContent="备份中…"}
  try{
    const r=await api("/ops/backup",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({keep:5})});
    toast("备份完成："+(r.name||"zip"));
    await loadOps(false);
    const out=$("#ops-maint-out");if(out)out.innerHTML='<div class="ops-out">'+esc(r.message||r.path||"")+'</div>';
  }catch(e){toast("备份失败："+e.message,1)}
  if(btn){btn.disabled=false;btn.textContent="立即备份 (zip)"}
}
async function opsPrune(apply){
  if(apply&&!await askConfirm("将清理每个会话同日的冗余中间版本，并保留每日最后一版、最新叶子、fork 与孤本。\n执行前会自动创建一份完整 zip 备份。确认继续？"))return;
  const out=$("#ops-maint-out");
  if(out)out.innerHTML='<div class="ops-out">'+(apply?"正在先备份并裁剪…":"正在扫描可回收版本…")+'</div>';
  try{
    const r=await api("/ops/prune",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({apply:!!apply})});
    if(out)out.innerHTML='<div class="ops-out">'+esc(r.message||"")+'</div>';
    toast(apply?"版本裁剪完成":"可回收 "+num(r.drop_count||0)+" 版 / "+(r.reclaim_mb||0)+" MB");
    if(apply){await checkHealth();loadOv();await loadOps(false);}
  }catch(e){
    if(out)out.innerHTML='<div class="ops-out">'+esc(e.message)+'</div>';
    toast("裁剪失败："+e.message,1);
  }
}

/* ================= 启动 ================= */
if(typeof bindAllTablists==="function")bindAllTablists();
const h0=(location.hash||"").slice(1);
setTab(TABS.includes(h0)?h0:"cont");
boot();
