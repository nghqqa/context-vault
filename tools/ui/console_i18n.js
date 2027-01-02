/* ================= 轻量中英双语切换 (zh-CN / en, 零依赖) ================= */
const CV_I18N_EN={
  "继续工作":"Continue",
  "概览":"Overview",
  "快照资产":"Snapshots",
  "迁移":"Migrate",
  "设置与运维":"Settings & Ops",
  "本地回环 · 不出机器":"Localhost only · Private",
  "跟随":"Auto",
  "浅色":"Light",
  "深色":"Dark",
  "同步":"Sync",
  "连接中":"Connecting",
  "服务正常":"Online",
  "欢迎回来，你上次做到这里。":"Welcome back — pick up where you left off.",
  "AI 可以换，进度不用重来。":"Switch AI tools without restarting your work.",
  "新建待办":"New Task",
  "交给另一个 AI 继续":"Hand off to another AI",
  "共享待办":"Tasks",
  "需求与执行":"Progress",
  "自动时间线":"Timeline",
  "项目与工作线":"Projects & Streams",
  "开机自启":"Launch at Login",
  "登录 Windows 后自动启动 Context Vault 并常驻托盘。":"Start Context Vault automatically in the tray when you sign in.",
  "关闭窗口时常驻托盘":"Minimize to Tray on Close",
  "开启后点关闭缩回托盘继续同步；关闭则点 × 直接退出应用（零后台进程，纯 MCP 仍可按需懒同步）。":"Keep syncing in the tray when closed; turn off to exit completely with zero background processes (MCP still auto-syncs on demand).",
  "缩回托盘常驻":"Minimize to tray",
  "关闭即退出":"Exit completely",
  "仅桌面版":"Desktop app only",
  "仅 Windows 桌面安装版生效；当前为命令行/浏览器控制台模式，关闭终端即退出。":"Applies to the Windows Desktop app only; in CLI/browser console mode, closing the terminal exits directly.",
  "当前为 PyPI 轻量运行态，不含 Antigravity 插件源码；如需安装或升级此插件，请使用桌面安装版或源码仓库。":"Running from the lightweight PyPI package without Antigravity plugin sources; install via the Desktop app or GitHub repo.",
  "MCP 记忆后端按需接入":"MCP Memory Integrations",
  "Antigravity 自动续接插件":"Antigravity Auto-Handoff Plugin",
  "本地语义增强（Ollama / LLM）":"Local Semantic Search (Ollama / LLM)",
  "多端账本与实时额度":"Usage Ledger & Quotas",
  "备份、裁剪与空间体检":"Backup, Pruning & Diagnostics",
  "MCP 新增写入权限":"MCP Write Permissions",
  "自动工作追踪":"Automatic Work Tracking",
  "本地运维日志":"Local Ops Audit Log",
  "刷新":"Refresh",
  "探测连接":"Probe",
  "立即同步账本":"Sync Ledger",
  "立即备份 (zip)":"Backup Now (.zip)",
  "导出脱敏诊断包":"Export Sanitized Diagnostics",
  "检查热更新":"Check Updates",
  "检查 Harness 导入":"Verify Harness Imports",
  "预览可裁剪版本":"Preview Prune",
  "执行裁剪 (自动先备份)":"Prune (Auto-Backup)",
  "全部移除":"Disconnect All",
  "一键安装插件":"Install Plugin",
  "升级插件":"Update Plugin",
  "安全卸载":"Uninstall",
  "欢迎使用 Context Vault":"Welcome to Context Vault",
  "找回以前的 AI 对话，从上次停下的地方继续。全程本机运行，无需账号、无需配置 API Key。":"Resume work across AI coding tools. 100% local, no account or API key required.",
  "1. 同步已有 AI 对话":"1. Sync Existing AI Chats",
  "立即同步本机会话":"Sync Local Chats Now",
  "2. 一键接入本机 AI 工具":"2. Connect Your AI Tools",
  "立即配置 MCP 与插件":"Setup MCP & Plugin",
  "3. 体验示例或新建项目":"3. Try Demo or Create Project",
  "预览示例项目":"Try Demo Project",
  "新建项目":"New Project",
  "快捷键与术语说明":"Shortcuts & Glossary",
  "全部":"All",
  "待处理":"Todo",
  "进行中":"In Progress",
  "已阻塞":"Blocked",
  "已暂停":"Paused",
  "已完成":"Done",
  "已取消":"Cancelled",
  "已接入":"Connected",
  "已检测到 · 未接入":"Detected · Not connected",
  "未检测到":"Not detected",
  "已安装":"Installed",
  "未安装":"Not installed",
  "在线":"Online",
  "离线":"Offline",
  "取消":"Cancel",
  "确认写入":"Confirm",
  "重试":"Retry",
};
const CV_I18N_ATTR_EN={
  "全局检索历史会话 — 项目名、模型或关键词":"Search sessions — project, model, or keyword",
  "记录一条要继续处理的待办…":"Add a task to continue later…",
  "补充说明或预期验收条件（可选）":"Notes or acceptance criteria (optional)",
  "筛选 Skill slug、名称或描述…":"Filter skills by slug, name, or description…",
  "检索跨会话记忆、快照或输入快捷操作… (↑↓ 选择 · Enter 直达 · Esc 关闭)":"Search memories, snapshots, or commands… (↑↓ Enter Esc)",
};
const _cvOrigText=typeof WeakMap!=="undefined"?new WeakMap():null;
const _cvOrigPh=typeof WeakMap!=="undefined"?new WeakMap():null;
let _cvUiLang="zh";
let _cvI18nObserver=null;

function _detectDefaultUiLang(){
  try{
    if(typeof localStorage!=="undefined"){
      const s=localStorage.getItem("cv-lang");
      if(s==="zh"||s==="en")return s;
    }
  }catch(e){}
  try{
    const navLang=(typeof navigator!=="undefined"&&navigator&&navigator.language)?String(navigator.language).toLowerCase():"";
    if(navLang&&!navLang.startsWith("zh"))return "en";
  }catch(e){}
  return "zh";
}
function getUiLang(){return _cvUiLang;}

function _translateNodeTree(root,lang){
  if(!root||typeof document==="undefined"||typeof document.createTreeWalker!=="function"||typeof NodeFilter==="undefined")return;
  try{
    const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT,null);
    let node;
    while((node=walker.nextNode())){
      const p=node.parentElement;
      if(!p)continue;
      const tag=p.tagName;
      if(tag==="SCRIPT"||tag==="STYLE"||tag==="CODE"||tag==="PRE"||tag==="TEXTAREA")continue;
      const cur=node.nodeValue||"";
      const trimmed=cur.trim();
      if(!trimmed)continue;
      if(_cvOrigText&&!_cvOrigText.has(node)){
        if(Object.prototype.hasOwnProperty.call(CV_I18N_EN,trimmed)){
          _cvOrigText.set(node,cur);
        }else{
          continue;
        }
      }
      const orig=_cvOrigText?_cvOrigText.get(node):null;
      if(!orig)continue;
      if(lang==="en"){
        const rep=CV_I18N_EN[orig.trim()];
        if(rep){
          const lead=orig.slice(0,orig.indexOf(orig.trim()));
          const trail=orig.slice(orig.indexOf(orig.trim())+orig.trim().length);
          const next=lead+rep+trail;
          if(node.nodeValue!==next)node.nodeValue=next;
        }
      }else{
        if(node.nodeValue!==orig)node.nodeValue=orig;
      }
    }
    if(typeof root.querySelectorAll==="function"){
      root.querySelectorAll("input[placeholder],textarea[placeholder]").forEach(el=>{
        const ph=el.getAttribute("placeholder")||"";
        if(_cvOrigPh&&!_cvOrigPh.has(el)){
          if(Object.prototype.hasOwnProperty.call(CV_I18N_ATTR_EN,ph))_cvOrigPh.set(el,ph);
          else return;
        }
        const orig=_cvOrigPh?_cvOrigPh.get(el):null;
        if(!orig)return;
        const target=lang==="en"?(CV_I18N_ATTR_EN[orig]||orig):orig;
        if(el.getAttribute("placeholder")!==target)el.setAttribute("placeholder",target);
      });
    }
  }catch(e){}
}

function applyUiLang(v){
  const lang=(v==="en")?"en":"zh";
  _cvUiLang=lang;
  try{if(document.documentElement)document.documentElement.lang=(lang==="en"?"en":"zh-CN");}catch(e){}
  $$(".lang-sw button").forEach(b=>b.setAttribute("aria-pressed",(b.dataset.lang===lang)?"true":"false"));
  if(typeof document!=="undefined"&&document.body){
    _translateNodeTree(document.body,lang);
  }
}

function setUiLang(v){
  const lang=(v==="en")?"en":"zh";
  try{if(typeof localStorage!=="undefined")localStorage.setItem("cv-lang",lang);}catch(e){}
  applyUiLang(lang);
}

(()=>{
  const initLang=_detectDefaultUiLang();
  applyUiLang(initLang);
  try{
    window.addEventListener("storage",e=>{if(e&&e.key==="cv-lang")applyUiLang(e.newValue||"zh");});
  }catch(e){}
  if(typeof MutationObserver!=="undefined"&&typeof document!=="undefined"&&document.body){
    let rafId=null;
    _cvI18nObserver=new MutationObserver(()=>{
      if(_cvUiLang!=="en")return;
      if(rafId)return;
      const run=()=>{rafId=null;if(_cvUiLang==="en")_translateNodeTree(document.body,"en");};
      rafId=(typeof requestAnimationFrame==="function")?requestAnimationFrame(run):setTimeout(run,16);
    });
    try{_cvI18nObserver.observe(document.body,{childList:true,subtree:true});}catch(e){}
  }
})();
