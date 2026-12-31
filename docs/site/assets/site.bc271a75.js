(function(){
"use strict";

/* ============ 1. 主题切换与跟随系统 ============ */
var KEY="cv-color-scheme";
var meta=document.querySelector('meta[name="color-scheme"]');
var themeBtns=Array.prototype.slice.call(document.querySelectorAll(".theme-sw button"));
var heroStageImg=document.getElementById("hero-stage-img");
var shotHomeImg=document.getElementById("shot-home-img");
var shotHomeTrigger=document.getElementById("shot-home-trigger");
var shotHomeZoom=document.getElementById("shot-home-zoom");
var userPickedShot=false;
var currentTheme="light dark";

function isDarkMode(v){
  return (v==="dark")||(v==="light dark"&&window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches);
}
function syncVisualsToTheme(v){
  var dark=isDarkMode(v);
  var homeSrc=dark?"continue-home-dark.webp":"continue-home-light.webp";
  if(heroStageImg){
    heroStageImg.src=homeSrc;
  }
  if(shotHomeImg){
    shotHomeImg.src=homeSrc;
  }
  if(shotHomeTrigger){shotHomeTrigger.setAttribute("data-zoom",homeSrc);}
  if(shotHomeZoom){shotHomeZoom.setAttribute("data-zoom",homeSrc);}
  if(!userPickedShot){
    activateShot("home",false);
  }
}
function applyTheme(v){
  var norm=(v==="light"||v==="dark"||v==="light dark")?v:"light dark";
  currentTheme=norm;
  if(meta)meta.setAttribute("content",norm);
  themeBtns.forEach(function(b){b.setAttribute("aria-pressed",String(b.dataset.theme===norm));});
  syncVisualsToTheme(norm);
}
function setTheme(v){
  try{
    if(v==="light dark"){localStorage.removeItem(KEY);}
    else{localStorage.setItem(KEY,v);}
  }catch(e){}
  applyTheme(v);
}
themeBtns.forEach(function(b){
  b.addEventListener("click",function(){setTheme(b.dataset.theme||"light dark");});
});
window.addEventListener("storage",function(e){
  if(e.key===KEY){
    var val=null;
    try{val=localStorage.getItem(KEY);}catch(_){}
    applyTheme(val||"light dark");
  }
});
if(window.matchMedia){
  var mq=window.matchMedia("(prefers-color-scheme: dark)");
  var onMq=function(){if(currentTheme==="light dark")syncVisualsToTheme("light dark");};
  if(typeof mq.addEventListener==="function")mq.addEventListener("change",onMq);
}

/* ============ 2. 移动端导航抽屉 ============ */
var navToggle=document.getElementById("nav-toggle");
var navDrawer=document.getElementById("nav-drawer");
function closeNavDrawer(){
  if(!navToggle||!navDrawer)return;
  navDrawer.hidden=true;
  navToggle.setAttribute("aria-expanded","false");
  navToggle.setAttribute("aria-label","展开导航菜单");
}
if(navToggle&&navDrawer){
  navToggle.addEventListener("click",function(){
    var open=navDrawer.hidden;
    navDrawer.hidden=!open;
    navToggle.setAttribute("aria-expanded",String(open));
    navToggle.setAttribute("aria-label",open?"收起导航菜单":"展开导航菜单");
  });
  navDrawer.addEventListener("click",function(e){
    var t=e.target instanceof Element?e.target:null;
    if(t&&t.closest("a"))closeNavDrawer();
  });
  document.addEventListener("keydown",function(e){
    if(e.key==="Escape"&&!navDrawer.hidden){closeNavDrawer();navToggle.focus();}
  });
}

/* ============ 3. 真实产品界面切换与灯箱放大 ============ */
var shotTabs=Array.prototype.slice.call(document.querySelectorAll(".shot-tab"));
var shotChips=Array.prototype.slice.call(document.querySelectorAll(".shot-chip"));
var shotPanels=Array.prototype.slice.call(document.querySelectorAll(".shot-panel"));

function activateShot(key,focusTab){
  if(!shotPanels.length)return;
  var hasPanel=shotPanels.some(function(p){return p.dataset.shotPanel===key;});
  var resolvedKey=hasPanel?key:(shotPanels.some(function(p){return p.dataset.shotPanel==="home";})?"home":(shotPanels[0].dataset.shotPanel||""));
  var matchedTab=null;
  shotTabs.forEach(function(t){
    var on=(t.dataset.shot===resolvedKey);
    t.setAttribute("aria-selected",String(on));
    t.tabIndex=on?0:-1;
    if(on)matchedTab=t;
  });
  if(!matchedTab&&shotTabs.length){
    shotTabs[0].tabIndex=0;
  }
  shotChips.forEach(function(c){
    c.setAttribute("aria-pressed",String(c.dataset.shotExtra===resolvedKey));
  });
  shotPanels.forEach(function(p){p.hidden=(p.dataset.shotPanel!==resolvedKey);});
  if(focusTab&&matchedTab)matchedTab.focus();
}
shotTabs.forEach(function(t,idx){
  t.addEventListener("click",function(){
    userPickedShot=true;
    activateShot(t.dataset.shot||"home",false);
  });
  t.addEventListener("keydown",function(e){
    var next=-1;
    if(e.key==="ArrowRight"||e.key==="ArrowDown")next=(idx+1)%shotTabs.length;
    else if(e.key==="ArrowLeft"||e.key==="ArrowUp")next=(idx-1+shotTabs.length)%shotTabs.length;
    else if(e.key==="Home")next=0;
    else if(e.key==="End")next=shotTabs.length-1;
    if(next>=0){
      e.preventDefault();
      userPickedShot=true;
      activateShot(shotTabs[next].dataset.shot||"home",true);
    }
  });
});
shotChips.forEach(function(c){
  c.addEventListener("click",function(){
    userPickedShot=true;
    activateShot(c.dataset.shotExtra||"home",false);
  });
});

var storedTheme=null;
try{storedTheme=localStorage.getItem(KEY);}catch(e){}
applyTheme(storedTheme||"light dark");

var lightbox=document.getElementById("shot-lightbox");
var lbImg=document.getElementById("lb-img");
var lbCap=document.getElementById("lb-cap");
var lbClose=document.getElementById("lb-close");
var lbReturnFocus=null;
if(lightbox&&lbImg&&lbCap){
  document.addEventListener("click",function(e){
    var t=e.target instanceof Element?e.target:null;
    var btn=t?t.closest("[data-zoom]"):null;
    if(!btn)return;
    lbReturnFocus=btn;
    lbImg.src=btn.dataset.zoom||"";
    lbImg.alt=btn.dataset.zoomCap||"产品界面放大预览";
    lbCap.textContent=btn.dataset.zoomCap||"";
    if(typeof lightbox.showModal==="function")lightbox.showModal();
    else lightbox.setAttribute("open","");
  });
  if(lbClose){
    lbClose.addEventListener("click",function(){
      if(typeof lightbox.close==="function")lightbox.close();
      else lightbox.removeAttribute("open");
    });
  }
  lightbox.addEventListener("click",function(e){
    if(e.target===lightbox&&typeof lightbox.close==="function")lightbox.close();
  });
  lightbox.addEventListener("close",function(){
    if(lbReturnFocus&&typeof lbReturnFocus.focus==="function")lbReturnFocus.focus();
  });
}

/* ============ 4. 视频播放、字幕菜单、资源菜单与防误报错误守卫 ============ */
var IS_LOCAL_PREVIEW=(location.protocol==="file:"||location.hostname==="127.0.0.1"||location.hostname==="localhost");
var PUBLIC_MEDIA_BASE="https://vault.nghqqa.cn/media/";
var DEMOS=window.__CV_DEMOS_OVERRIDE||{
  brandFilm:{
    enabled:true,
    hosted:true,
    role:"brand-film",
    localMp4:"media/context-vault-brand-film.4a7c5688.mp4",
    localVtt:"media/context-vault-brand-film.6388459c.zh.vtt",
    localSrt:"media/context-vault-brand-film.8474e299.zh.srt",
    localEnVtt:"media/context-vault-brand-film.e7b993ab.en.vtt",
    localEnSrt:"media/context-vault-brand-film.021e39fd.en.srt",
    remoteMp4:"media/context-vault-brand-film.4a7c5688.mp4",
    remoteVtt:"media/context-vault-brand-film.6388459c.zh.vtt",
    remoteSrt:"media/context-vault-brand-film.8474e299.zh.srt",
    remoteEnVtt:"media/context-vault-brand-film.e7b993ab.en.vtt",
    remoteEnSrt:"media/context-vault-brand-film.021e39fd.en.srt",
    poster:"media/poster-brand-film.1e7d5f90.webp",
    posterAlt:"Context Vault 宣传片封面：AI 可以换，进度不用重来",
    fallbackImg:"demo-evidence-expanded.webp",
    fallbackShot:"home",
    duration:"0:52",
    label:"播放完整版视频（52 秒）",
    spec:"1920×1080 · H.264 MP4 · 5.92 MB"
  },
  quickLook:{
    enabled:true,
    hosted:true,
    role:"quick-look",
    localMp4:"media/context-vault-quick-look.7d6703f5.mp4",
    localVtt:"media/context-vault-quick-look.c624b530.zh.vtt",
    localSrt:"media/context-vault-quick-look.0496bdf4.zh.srt",
    localEnVtt:"media/context-vault-quick-look.ba56a0e1.en.vtt",
    localEnSrt:"",
    remoteMp4:"media/context-vault-quick-look.7d6703f5.mp4",
    remoteVtt:"media/context-vault-quick-look.c624b530.zh.vtt",
    remoteSrt:"media/context-vault-quick-look.0496bdf4.zh.srt",
    remoteEnVtt:"media/context-vault-quick-look.ba56a0e1.en.vtt",
    remoteEnSrt:"",
    poster:"media/poster-quick-look.28a0ffd3.webp",
    posterAlt:"Context Vault 15 秒速览封面：换个 AI，不必从头讲",
    fallbackImg:"demo-deep-search-dark.webp",
    fallbackShot:"tasks",
    duration:"0:15",
    label:"播放 15 秒速览",
    spec:"1920×1080 · H.264 MP4 · 2.20 MB"
  },
  demo80:{
    enabled:true,
    hosted:false,
    role:"product-demo",
    localMp4:"media/context-vault-demo-80s.mp4",
    localVtt:"media/context-vault-demo-80s.vtt",
    localSrt:"media/context-vault-demo-80s.srt",
    remoteMp4:"",remoteVtt:"",remoteSrt:"",
    poster:"poster-demo-80s.webp",
    fallbackImg:"demo-evidence-expanded.webp",
    fallbackShot:"home",
    duration:"1:22",
    label:"播放技术演示（1:22）",
    spec:"1920×1080 · H.264 MP4 · 6.37 MB"
  },
  promo30:{
    enabled:true,
    hosted:false,
    role:"developer-quick-overview",
    localMp4:"media/context-vault-promo-30s.mp4",
    localVtt:"media/context-vault-promo-30s.vtt",
    localSrt:"media/context-vault-promo-30s.srt",
    remoteMp4:"",remoteVtt:"",remoteSrt:"",
    poster:"poster-promo-30s.webp",
    fallbackImg:"demo-handoff-preview.webp",
    fallbackShot:"ho",
    duration:"0:31",
    label:"播放开发者速览（0:31）",
    spec:"1920×1080 · H.264 MP4 · 2.27 MB"
  },
  tut3m:{
    enabled:true,
    hosted:false,
    role:"developer-tutorial",
    localMp4:"media/context-vault-tutorial-3m.mp4",
    localVtt:"media/context-vault-tutorial-3m.vtt",
    localSrt:"media/context-vault-tutorial-3m.srt",
    remoteMp4:"",remoteVtt:"",remoteSrt:"",
    poster:"poster-tutorial-3m.webp",
    fallbackImg:"demo-deep-search-dark.webp",
    fallbackShot:"tasks",
    duration:"2:55",
    label:"播放进阶教程（2:55）",
    spec:"1920×1080 · H.264 MP4 · 9.91 MB"
  }
};

var DEMO_ORDER=["brandFilm","quickLook","demo80","promo30","tut3m"];
var demoTabsWrap=document.querySelector(".demo-tabs");
var demoTabs=Array.prototype.slice.call(document.querySelectorAll(".demo-tab"));
var demoPanel=document.getElementById("demo-panel");
var demoVideo=document.getElementById("demo-video");
var demoTrack=document.getElementById("demo-track");
var demoTrackEn=document.getElementById("demo-track-en");
var demoStill=document.getElementById("demo-still");
var demoStillImg=document.getElementById("demo-still-img");
var demoStillTxt=document.getElementById("demo-still-txt");
var demoStillLink=document.getElementById("demo-still-link");
var demoPosterBtn=document.getElementById("demo-poster-btn");
var demoPosterImg=document.getElementById("demo-poster-img");
var demoFallback=document.getElementById("demo-fallback");
var demoSubNote=document.getElementById("demo-sub-note");
var demoSubNoteMsg=document.getElementById("demo-sub-note-msg");
var demoSubNoteDl=document.getElementById("demo-sub-note-dl");
var demoSpec=document.getElementById("demo-spec");
var demoLinks=document.getElementById("demo-links");
var demoMenus=document.getElementById("demo-menus");
var demoSubWrap=document.getElementById("demo-sub-wrap");
var demoMoreWrap=document.getElementById("demo-more-wrap");
var demoSubTrigger=document.getElementById("demo-sub-trigger");
var demoSubTriggerLbl=document.getElementById("demo-sub-trigger-lbl");
var demoSubMenu=document.getElementById("demo-sub-menu");
var demoMoreTrigger=document.getElementById("demo-more-trigger");
var demoMoreMenu=document.getElementById("demo-more-menu");
var demoSubItems=Array.prototype.slice.call(document.querySelectorAll("[data-sub-lang]"));
var demoDlMp4=document.getElementById("demo-dl-mp4");
var demoGrpZh=document.getElementById("demo-grp-zh");
var demoGrpEn=document.getElementById("demo-grp-en");
var demoDlVtt=document.getElementById("demo-dl-vtt");
var demoDlSrt=document.getElementById("demo-dl-srt");
var demoDlEnVtt=document.getElementById("demo-dl-en-vtt");
var demoDlEnSrt=document.getElementById("demo-dl-en-srt");
var demoDiscBtn=document.getElementById("demo-disc-btn");
var demoDisclosure=document.getElementById("demo-disclosure");

var activeSubLang="zh";
var mediaGen=0;          // monotonic token preventing stale error events across switches
var isPlaybackActive=false;
var reqZhUrl="";
var reqEnUrl="";

var SHOW_ALL_DEMOS=(location.search.indexOf("all_demos=1")>=0);
function resolveMediaUrls(d){
  if(!d||!d.enabled)return {mp4:"",vtt:"",srt:"",enVtt:"",enSrt:""};
  if(IS_LOCAL_PREVIEW&&(d.hosted||SHOW_ALL_DEMOS)&&d.localMp4){
    return {mp4:d.localMp4,vtt:d.localVtt||"",srt:d.localSrt||"",enVtt:d.localEnVtt||"",enSrt:d.localEnSrt||""};
  }
  if(d.hosted&&d.remoteMp4){
    var joinUrl=function(u){
      if(!u)return "";
      if(/^https?:\/\//.test(u)||u.indexOf("media/")===0||u.indexOf("./")===0)return u;
      return PUBLIC_MEDIA_BASE+u;
    };
    return {mp4:joinUrl(d.remoteMp4),vtt:joinUrl(d.remoteVtt||""),srt:joinUrl(d.remoteSrt||""),enVtt:joinUrl(d.remoteEnVtt||""),enSrt:joinUrl(d.remoteEnSrt||"")};
  }
  return {mp4:"",vtt:"",srt:"",enVtt:"",enSrt:""};
}

function anyPlayableDemo(){
  return DEMO_ORDER.some(function(k){var d=DEMOS[k];return !!(d&&d.enabled&&resolveMediaUrls(d).mp4);});
}

function pickDefaultDemo(){
  for(var i=0;i<DEMO_ORDER.length;i++){
    var k=DEMO_ORDER[i],d=DEMOS[k];
    if(d&&d.enabled&&resolveMediaUrls(d).mp4)return k;
  }
  for(var j=0;j<DEMO_ORDER.length;j++){
    var k2=DEMO_ORDER[j],d2=DEMOS[k2];
    if(d2&&d2.enabled)return k2;
  }
  return "brandFilm";
}

var activeDemo=pickDefaultDemo();

/* Dropdown menu controller (ARIA + Arrow keys + Escape + outside click + focus return) */
function closeMenu(trigger,menu,returnFocus){
  if(!trigger||!menu||menu.hidden)return;
  menu.hidden=true;
  trigger.setAttribute("aria-expanded","false");
  if(returnFocus)trigger.focus();
}
function closeAllMenus(returnTarget){
  if(demoSubMenu&&!demoSubMenu.hidden)closeMenu(demoSubTrigger,demoSubMenu,returnTarget===demoSubTrigger);
  if(demoMoreMenu&&!demoMoreMenu.hidden)closeMenu(demoMoreTrigger,demoMoreMenu,returnTarget===demoMoreTrigger);
}
function getVisibleMenuItems(menu){
  if(!menu)return [];
  return Array.prototype.slice.call(menu.querySelectorAll('[role="menuitem"],[role="menuitemradio"]')).filter(function(el){
    return !el.hidden&&el.offsetParent!==null;
  });
}
function openMenu(trigger,menu,focusFirst){
  if(!trigger||!menu)return;
  closeAllMenus(null);
  menu.classList.remove("drop-up");
  menu.hidden=false;
  trigger.setAttribute("aria-expanded","true");
  var tr=trigger.getBoundingClientRect();
  var mr=menu.getBoundingClientRect();
  var below=window.innerHeight-tr.bottom;
  if(below<mr.height+16&&tr.top>below){
    menu.classList.add("drop-up");
  }
  if(focusFirst){
    var items=getVisibleMenuItems(menu);
    if(items.length)items[0].focus();
  }
}
function wireMenu(trigger,menu){
  if(!trigger||!menu)return;
  trigger.addEventListener("click",function(e){
    e.stopPropagation();
    if(menu.hidden)openMenu(trigger,menu,false);
    else closeMenu(trigger,menu,false);
  });
  trigger.addEventListener("keydown",function(e){
    if(e.key==="Escape"&&!menu.hidden){
      e.preventDefault();
      closeMenu(trigger,menu,true);
    }else if(e.key==="ArrowDown"||e.key==="ArrowUp"){
      e.preventDefault();
      openMenu(trigger,menu,true);
    }
  });
  menu.addEventListener("keydown",function(e){
    var items=getVisibleMenuItems(menu);
    var cur=items.indexOf(document.activeElement);
    if(e.key==="Escape"){
      e.preventDefault();
      closeMenu(trigger,menu,true);
    }else if(e.key==="ArrowDown"){
      e.preventDefault();
      if(items.length)items[(cur+1)%items.length].focus();
    }else if(e.key==="ArrowUp"){
      e.preventDefault();
      if(items.length)items[(cur-1+items.length)%items.length].focus();
    }else if(e.key==="Home"){
      e.preventDefault();
      if(items.length)items[0].focus();
    }else if(e.key==="End"){
      e.preventDefault();
      if(items.length)items[items.length-1].focus();
    }
  });
}
wireMenu(demoSubTrigger,demoSubMenu);
wireMenu(demoMoreTrigger,demoMoreMenu);
document.addEventListener("click",function(e){
  var t=e.target instanceof Element?e.target:null;
  if(demoSubWrap&&t&&demoSubWrap.contains(t))return;
  if(demoMoreWrap&&t&&demoMoreWrap.contains(t))return;
  closeAllMenus(null);
});
document.addEventListener("keydown",function(e){
  if(e.key!=="Escape")return;
  if(demoSubMenu&&!demoSubMenu.hidden)closeMenu(demoSubTrigger,demoSubMenu,true);
  else if(demoMoreMenu&&!demoMoreMenu.hidden)closeMenu(demoMoreTrigger,demoMoreMenu,true);
});

if(demoDiscBtn&&demoDisclosure){
  demoDiscBtn.addEventListener("click",function(){
    var open=demoDisclosure.hidden;
    demoDisclosure.hidden=!open;
    demoDiscBtn.setAttribute("aria-expanded",String(open));
  });
}

function syncSubMenuUi(lang,urls){
  var safeLang=lang;
  if(safeLang==="en"&&!(urls&&urls.enVtt))safeLang=urls&&urls.vtt?"zh":"off";
  if(safeLang==="zh"&&!(urls&&urls.vtt))safeLang=urls&&urls.enVtt?"en":"off";
  activeSubLang=safeLang;
  demoSubItems.forEach(function(item){
    var itemLang=item.dataset.subLang||"";
    if(itemLang==="zh")item.hidden=!(urls&&urls.vtt);
    else if(itemLang==="en")item.hidden=!(urls&&urls.enVtt);
    else item.hidden=false;
    var checked=(itemLang===safeLang);
    item.setAttribute("aria-checked",String(checked));
    var chk=item.querySelector(".chk");
    if(chk)chk.textContent=checked?"✓":"";
  });
  if(demoSubTriggerLbl){
    demoSubTriggerLbl.textContent=safeLang==="zh"?"字幕 · 中文":(safeLang==="en"?"字幕 · EN":"字幕 · 关");
  }
}

function applySubLang(lang){
  var d=DEMOS[activeDemo];
  var urls=resolveMediaUrls(d);
  syncSubMenuUi(lang,urls);
  if(!demoVideo||!demoVideo.textTracks)return;
  for(var i=0;i<demoVideo.textTracks.length;i++){
    var tr=demoVideo.textTracks[i];
    if(activeSubLang==="off")tr.mode="disabled";
    else if(activeSubLang==="en")tr.mode=(tr.language==="en")?"showing":"disabled";
    else tr.mode=(tr.language==="zh-CN"||tr.language==="zh")?"showing":"disabled";
  }
  /* Clear unrelated warning when switching to a track that hasn't failed */
  if(demoSubNote&&activeSubLang==="off")demoSubNote.hidden=true;
}

/* Sync native player CC selections back into our custom menu label */
if(demoVideo&&demoVideo.textTracks&&typeof demoVideo.textTracks.addEventListener==="function"){
  demoVideo.textTracks.addEventListener("change",function(){
    if(!isPlaybackActive)return;
    var picked="off";
    for(var i=0;i<demoVideo.textTracks.length;i++){
      var tr=demoVideo.textTracks[i];
      if(tr.mode==="showing"){
        picked=(tr.language==="en")?"en":"zh";
        break;
      }
    }
    if(picked!==activeSubLang){
      syncSubMenuUi(picked,resolveMediaUrls(DEMOS[activeDemo]));
    }
  });
}

demoSubItems.forEach(function(item){
  item.addEventListener("click",function(){
    applySubLang(item.dataset.subLang||"zh");
    closeMenu(demoSubTrigger,demoSubMenu,true);
  });
});

function getVisibleDemoTabs(){
  return demoTabs.filter(function(t){return !t.hidden;});
}

function syncDemoTabs(){
  var visCount=0;
  var anyPlayable=anyPlayableDemo();
  demoTabs.forEach(function(t){
    var k=t.dataset.demo||"",d=DEMOS[k];
    var playable=!!(d&&d.enabled&&resolveMediaUrls(d).mp4);
    var show=!!(d&&d.enabled&&(playable||!anyPlayable));
    t.hidden=!show;
    if(show)visCount++;
  });
  if(demoTabsWrap)demoTabsWrap.hidden=(visCount<=1);
}

function clearMediaTracks(){
  reqZhUrl="";
  reqEnUrl="";
  if(demoTrack){
    demoTrack.removeAttribute("default");
    demoTrack.removeAttribute("src");
  }
  if(demoTrackEn){
    demoTrackEn.removeAttribute("default");
    demoTrackEn.removeAttribute("src");
  }
}

function resetVideoElement(posterUrl){
  isPlaybackActive=false;
  clearMediaTracks();
  if(demoVideo){
    demoVideo.pause();
    demoVideo.removeAttribute("src");
    demoVideo.hidden=true;
    if(posterUrl)demoVideo.poster=posterUrl;
    else demoVideo.removeAttribute("poster");
    /* Do NOT call demoVideo.load() when hidden/empty: avoids spurious track error events */
  }
}

function updateDemoResources(urls,show){
  var hasMp4=!!(show&&urls&&urls.mp4);
  if(demoLinks){
    if(hasMp4){
      if(demoDlMp4){demoDlMp4.href=urls.mp4;demoDlMp4.hidden=false;}
      var hasZh=!!(urls.vtt||urls.srt);
      var hasEn=!!(urls.enVtt||urls.enSrt);
      if(demoGrpZh)demoGrpZh.hidden=!hasZh;
      if(demoGrpEn)demoGrpEn.hidden=!hasEn;
      if(demoDlVtt){demoDlVtt.href=urls.vtt||"#";demoDlVtt.hidden=!urls.vtt;}
      if(demoDlSrt){demoDlSrt.href=urls.srt||"#";demoDlSrt.hidden=!urls.srt;}
      if(demoDlEnVtt){demoDlEnVtt.href=urls.enVtt||"#";demoDlEnVtt.hidden=!urls.enVtt;}
      if(demoDlEnSrt){demoDlEnSrt.href=urls.enSrt||"#";demoDlEnSrt.hidden=!urls.enSrt;}
      demoLinks.hidden=false;
    }else{
      demoLinks.hidden=true;
    }
  }
  if(demoSubWrap){
    demoSubWrap.hidden=!(hasMp4&&(urls.vtt||urls.enVtt));
  }
  if(demoMoreWrap){
    demoMoreWrap.hidden=!hasMp4;
  }
  if(demoMenus){
    demoMenus.hidden=!hasMp4;
  }
  if(hasMp4)syncSubMenuUi(activeSubLang,urls);
}

function showStillPreview(d,msg){
  mediaGen++;
  closeAllMenus(null);
  resetVideoElement("");
  if(demoSubNote)demoSubNote.hidden=true;
  if(demoPosterBtn)demoPosterBtn.hidden=true;
  if(demoStillImg)demoStillImg.src=(d&&(d.fallbackImg||d.poster))||"demo-evidence-expanded.webp";
  if(demoStillTxt)demoStillTxt.textContent=msg||"当前演示视频暂未在当前站点上线，以下为产品界面预览。";
  if(demoStillLink){
    var fbKey=(d&&d.fallbackShot)||"home";
    demoStillLink.onclick=function(){userPickedShot=true;activateShot(fbKey,false);};
  }
  if(demoStill)demoStill.hidden=false;
  updateDemoResources({mp4:""},false);
}

function showDemoPoster(key,focusTab){
  var d=DEMOS[key]||DEMOS[pickDefaultDemo()]||DEMOS.brandFilm;
  var resolvedKey=DEMOS[key]?key:pickDefaultDemo();
  var urls=resolveMediaUrls(d);
  mediaGen++;
  activeDemo=resolvedKey;
  closeAllMenus(null);
  syncDemoTabs();
  var activeTabEl=null;
  demoTabs.forEach(function(t){
    var on=(t.dataset.demo===resolvedKey);
    t.setAttribute("aria-selected",String(on));
    t.tabIndex=on?0:-1;
    if(on)activeTabEl=t;
  });
  if(demoPanel&&activeTabEl)demoPanel.setAttribute("aria-labelledby",activeTabEl.id);
  if(focusTab&&activeTabEl)activeTabEl.focus();
  if(demoFallback)demoFallback.hidden=true;
  if(demoSubNote)demoSubNote.hidden=true;
  if(!urls.mp4){
    if(demoSpec)demoSpec.textContent="界面截图预览 · 视频暂未上线";
    showStillPreview(d,"当前演示视频尚未在当前站点托管上线，已直接显示产品界面预览。");
    return;
  }
  if(demoStill)demoStill.hidden=true;
  resetVideoElement(d.poster);
  if(demoPosterImg){
    demoPosterImg.src=d.poster;
    demoPosterImg.alt=d.posterAlt||d.label||"Context Vault 演示封面";
  }
  if(demoPosterBtn){
    demoPosterBtn.hidden=false;
    demoPosterBtn.setAttribute("aria-label",d.label||"播放演示视频");
  }
  if(demoSpec)demoSpec.textContent=d.spec||"";
  updateDemoResources(urls,true);
}

function handleTrackError(lang,gen){
  /* Strict guard: ignore stale events, hidden player, cleared tracks, or unrequested URLs */
  if(gen!==mediaGen||!isPlaybackActive||!demoVideo||demoVideo.hidden)return;
  var trackEl=(lang==="en")?demoTrackEn:demoTrack;
  var expected=(lang==="en")?reqEnUrl:reqZhUrl;
  var actual=trackEl?(trackEl.getAttribute("src")||""):"";
  if(!expected||!actual)return;

  if(lang==="en"){
    if(demoDlEnVtt)demoDlEnVtt.hidden=true;
    if(demoSubNote&&activeSubLang==="en"){
      if(demoSubNoteMsg)demoSubNoteMsg.textContent="英文字幕加载失败，视频画面与声音仍可正常观看。";
      if(demoSubNoteDl)demoSubNoteDl.hidden=true;
      demoSubNote.hidden=false;
    }
  }else{
    if(demoDlVtt)demoDlVtt.hidden=true;
    var srtHref=resolveMediaUrls(DEMOS[activeDemo]).srt||"";
    if(demoSubNote){
      if(demoSubNoteMsg)demoSubNoteMsg.textContent="中文字幕加载失败，视频画面与声音仍可正常观看。";
      if(demoSubNoteDl){
        if(srtHref){demoSubNoteDl.href=srtHref;demoSubNoteDl.textContent="下载 SRT 字幕";demoSubNoteDl.hidden=false;}
        else{demoSubNoteDl.hidden=true;}
      }
      demoSubNote.hidden=false;
    }
  }
}

function playActiveDemo(){
  var d=DEMOS[activeDemo]||DEMOS.brandFilm;
  var urls=resolveMediaUrls(d);
  if(!demoVideo)return;
  if(!urls.mp4){
    showStillPreview(d,"当前演示视频尚未在当前站点托管上线，已直接显示产品界面预览。");
    return;
  }
  var gen=++mediaGen;
  isPlaybackActive=true;
  if(demoFallback)demoFallback.hidden=true;
  if(demoSubNote)demoSubNote.hidden=true;
  if(demoStill)demoStill.hidden=true;
  if(demoPosterBtn)demoPosterBtn.hidden=true;
  demoVideo.hidden=false;
  demoVideo.muted=false;
  demoVideo.poster=d.poster;

  /* Bind only actually existing subtitles for the active video */
  reqZhUrl=urls.vtt||"";
  reqEnUrl=urls.enVtt||"";
  if(demoTrack){
    if(reqZhUrl){
      demoTrack.src=reqZhUrl;
      if(activeSubLang!=="en"&&activeSubLang!=="off")demoTrack.setAttribute("default","");
      else demoTrack.removeAttribute("default");
    }else{
      demoTrack.removeAttribute("default");
      demoTrack.removeAttribute("src");
    }
  }
  if(demoTrackEn){
    if(reqEnUrl){
      demoTrackEn.src=reqEnUrl;
      if(activeSubLang==="en")demoTrackEn.setAttribute("default","");
      else demoTrackEn.removeAttribute("default");
    }else{
      demoTrackEn.removeAttribute("default");
      demoTrackEn.removeAttribute("src");
    }
  }
  demoVideo.src=urls.mp4;
  demoVideo.load();
  updateDemoResources(urls,true);
  applySubLang(activeSubLang);
  demoVideo.dataset.mediaGen=String(gen);
  var p=demoVideo.play();
  if(p&&typeof p.catch==="function"){p.catch(function(){/* user may trigger via native controls */});}
}

if(demoTrack){
  demoTrack.addEventListener("error",function(){
    handleTrackError("zh",Number(demoVideo&&demoVideo.dataset.mediaGen||-1));
  });
}
if(demoTrackEn){
  demoTrackEn.addEventListener("error",function(){
    handleTrackError("en",Number(demoVideo&&demoVideo.dataset.mediaGen||-1));
  });
}
if(demoVideo){
  demoVideo.addEventListener("error",function(){
    if(!isPlaybackActive||demoVideo.hidden||!demoVideo.getAttribute("src"))return;
    var d=DEMOS[activeDemo]||DEMOS.brandFilm;
    showStillPreview(d,"演示视频暂时无法播放，已为你切换为产品界面预览。");
    if(demoFallback)demoFallback.hidden=false;
  });
}
if(demoPosterBtn)demoPosterBtn.addEventListener("click",playActiveDemo);
demoTabs.forEach(function(t){
  t.addEventListener("click",function(){showDemoPoster(t.dataset.demo||"brandFilm",false);});
  t.addEventListener("keydown",function(e){
    var vis=getVisibleDemoTabs();
    var idx=vis.indexOf(t);
    var next=-1;
    if(e.key==="ArrowRight"||e.key==="ArrowDown")next=(idx+1)%vis.length;
    else if(e.key==="ArrowLeft"||e.key==="ArrowUp")next=(idx-1+vis.length)%vis.length;
    else if(e.key==="Home")next=0;
    else if(e.key==="End")next=vis.length-1;
    if(next>=0&&vis[next]){
      e.preventDefault();
      showDemoPoster(vis[next].dataset.demo||"brandFilm",true);
    }
  });
});
Array.prototype.slice.call(document.querySelectorAll("[data-hero-demo]")).forEach(function(a){
  a.addEventListener("click",function(){
    var k=a.dataset.heroDemo||"brandFilm";
    if(DEMOS[k]&&DEMOS[k].enabled&&resolveMediaUrls(DEMOS[k]).mp4)showDemoPoster(k,false);
  });
});
showDemoPoster(activeDemo,false);

/* ============ 5. 开发者区块锚点直达展开 ============ */
function openAncestorDetails(id){
  var el=document.getElementById(id);
  if(!el)return;
  if(el.tagName==="DETAILS")el.open=true;
}
var jumpSha=document.getElementById("jump-sha");
if(jumpSha)jumpSha.addEventListener("click",function(){openAncestorDetails("dev-sha");});
var jumpDevInstall=document.getElementById("jump-dev-install");
if(jumpDevInstall)jumpDevInstall.addEventListener("click",function(){openAncestorDetails("dev-install");});

/* ============ 6. 命令行复制 ============ */
var CLONE_CMD="git clone https://github.com/nghqqa/context-vault && cd context-vault && pip install -e .\ncv setup --mcp\ncv serve --open";
var copyBtn=document.getElementById("copy-clone");
if(copyBtn){
  copyBtn.addEventListener("click",function(){
    var setTxt=function(txt,cls){copyBtn.textContent=txt;copyBtn.classList.remove("ok","bad");if(cls)copyBtn.classList.add(cls);};
    var p;
    try{
      if(!(navigator.clipboard&&navigator.clipboard.writeText))throw new Error("clipboard unavailable");
      p=navigator.clipboard.writeText(CLONE_CMD);
    }catch(e){setTxt("复制失败","bad");setTimeout(function(){setTxt("复制命令");},1800);return;}
    p.then(function(){setTxt("已复制","ok");},function(){setTxt("复制失败","bad");});
    setTimeout(function(){setTxt("复制命令");},1800);
  });
}

/* ============ 7. 更新日志筛选、展开与历史版本深链 ============ */
var clRecent=document.getElementById("cl-recent");
var clList=document.getElementById("cl-list");
var clHistory=document.getElementById("cl-history");
if(clList){
  var recentItems=clRecent?Array.prototype.slice.call(clRecent.querySelectorAll(":scope > details.cl-item")):[];
  var olderItems=Array.prototype.slice.call(clList.querySelectorAll(":scope > details.cl-item"));
  var allItems=recentItems.concat(olderItems);
  var clCats=Array.prototype.slice.call(document.querySelectorAll(".cl-cat"));
  var clQ=document.getElementById("cl-q");
  var clQClr=document.getElementById("cl-q-clr");
  var clEmpty=document.getElementById("cl-empty");
  var clReset=document.getElementById("cl-reset-empty");
  var clCount=document.getElementById("cl-count");
  var clToggleAll=document.getElementById("cl-toggle-all");
  var activeCat="all",lastHadQ=false;

  allItems.forEach(function(d){
    d._defaultOpen=d.hasAttribute("open");
    d._hay=(d.id+" "+(d.textContent||"")).toLowerCase();
  });

  function syncToggleBtn(){
    if(!clToggleAll)return;
    var vis=olderItems.filter(function(d){return !d.hidden;});
    var allOpen=vis.length>0&&vis.every(function(d){return d.open;});
    clToggleAll.setAttribute("aria-expanded",allOpen?"true":"false");
    clToggleAll.textContent=allOpen?"全部收起":"全部展开";
    clToggleAll.disabled=vis.length===0;
  }

  function filterChangelog(){
    var q=(clQ?clQ.value:"").trim().toLowerCase();
    var hasFilter=(activeCat!=="all")||!!q;
    if(clQClr)clQClr.hidden=!q;
    var shownTotal=0;
    allItems.forEach(function(d){
      var cats=(d.dataset.cats||"").split(/\s+/);
      var okCat=(activeCat==="all")||cats.indexOf(activeCat)>=0;
      var okQ=!q||d._hay.indexOf(q)>=0;
      var vis=okCat&&okQ;
      d.hidden=hasFilter?!vis:false;
      if(vis){
        shownTotal++;
        if(q)d.open=true;
        else if(lastHadQ)d.open=!!d._defaultOpen;
      }else if(!q&&lastHadQ){
        d.open=!!d._defaultOpen;
      }
    });
    lastHadQ=!!q;
    if(clCount)clCount.textContent="显示 "+shownTotal+" / "+allItems.length+" 个版本";
    if(clEmpty)clEmpty.hidden=shownTotal>0;
    syncToggleBtn();
  }

  function resetFilters(){
    activeCat="all";
    clCats.forEach(function(b){b.setAttribute("aria-pressed",b.dataset.cat==="all"?"true":"false");});
    if(clQ)clQ.value="";
    filterChangelog();
  }

  clCats.forEach(function(b){
    b.addEventListener("click",function(){
      activeCat=b.dataset.cat||"all";
      clCats.forEach(function(x){x.setAttribute("aria-pressed",x===b?"true":"false");});
      filterChangelog();
    });
  });
  if(clQ)clQ.addEventListener("input",filterChangelog);
  if(clQClr)clQClr.addEventListener("click",function(){
    if(clQ){clQ.value="";clQ.focus();}
    filterChangelog();
  });
  if(clReset)clReset.addEventListener("click",resetFilters);
  if(clToggleAll){
    clToggleAll.addEventListener("click",function(){
      var expand=clToggleAll.getAttribute("aria-expanded")!=="true";
      olderItems.forEach(function(d){if(!d.hidden)d.open=expand;});
      syncToggleBtn();
    });
  }
  clList.addEventListener("toggle",function(e){
    if(e.target&&e.target.matches&&e.target.matches("#cl-list > details.cl-item"))syncToggleBtn();
  },{capture:true});

  function openVersionHash(){
    var h=location.hash||"";
    if(!h)return;
    if(h==="#dev-sha"||h==="#dev-install"){openAncestorDetails(h.slice(1));return;}
    if(h.indexOf("#v")!==0)return;
    var target=document.getElementById(h.slice(1));
    if(!target||!target.matches("details.cl-item"))return;
    if(clHistory&&clHistory.contains(target))clHistory.open=true;
    if(target.hidden)resetFilters();
    target.open=true;
    syncToggleBtn();
    target.scrollIntoView({behavior:"auto"});
  }
  window.addEventListener("hashchange",openVersionHash);

  document.addEventListener("click",function(e){
    var t=e.target instanceof Element?e.target:null;
    var btn=t?t.closest(".cl-copy-link"):null;
    if(!btn)return;
    var h=btn.dataset.hash||"";
    var url=location.origin!=="null"?(location.origin+location.pathname+h):(location.href.split("#")[0]+h);
    var setTxt=function(txt,ok){btn.textContent=txt;btn.classList.toggle("ok",!!ok);};
    var p;
    try{
      if(!(navigator.clipboard&&navigator.clipboard.writeText))throw new Error("clipboard unavailable");
      p=navigator.clipboard.writeText(url);
    }catch(_){setTxt("复制失败",false);return;}
    p.then(function(){setTxt("已复制链接",true);},function(){setTxt("复制失败",false);});
    setTimeout(function(){setTxt("复制版本链接",false);},1800);
  });

  syncToggleBtn();
  openVersionHash();
}
})();
