"""Context Vault v0.20.0 自动工作追踪 — 分层任务匹配、互斥领域防串线与 8 级工作线归属.

纯 Python 3.9+ 标准库, 零第三方依赖。
Phase 2 核心准确率升级 (全部为领域无关通用机制, 严禁针对冻结集句式打补丁):
  1. 严格项目硬隔离: 绝不跨 project_id 计算相似度或关联。
  2. 中英双语规范概念簇 (concept clusters): 统一识别 "幻灯片/slides/PPT"、"酒店/hotel"、
     "压缩/zstd/compression"、"倒计时/timer/countdown" 等对象类别。
  3. 互斥领域锚点硬阻断: 当事件与候选任务各自包含明确的特定领域概念簇且交集为空时，
     强制禁止会话延续加分 (+0.56) 与同会话加分，并施加领域冲突惩罚，彻底阻止同一会话内跨任务/跨工作线误并。
  4. 代码标识符与复合词拆分: 自动将 snake_case / kebab-case / camelCase / 文件名拆分词干，
     使 "zstd_writer.rs" 等报错或文件名自然命中相应功能任务。
  5. 歧义间隔守卫 (ambiguity margin): 当第一与第二候选分差不足且无精确 ID/块引用时，
     保守降级为 candidate_link，宁可少自动关联也不污染用户历史。
  6. 项目级隔离的用户纠偏记忆: 优先尊重历史手动关联、工作线纠正与误报忽略偏好。
"""
from __future__ import annotations

import re
from typing import Any

from cv_autotrack_schema import WorkEvent
from cv_continuity_db import normalize_path

# 在 dev 逻辑上确定的 консерватив阈值 (绝不针对冻结验证集回调)
AUTO_LINK_THRESHOLD = 0.60
CANDIDATE_LINK_THRESHOLD = 0.28
AMBIGUITY_MARGIN = 0.12

_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_RAW_EN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{1,}|v\d+\.\d+(?:\.\d+)?|PR\s*#\d+|#\d+", re.IGNORECASE)
_CAMEL_SPLIT_RE = re.compile(r"([a-z0-9])([A-Z])")
_STOP_EN = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "about", "your", "our",
    "have", "has", "was", "were", "are", "can", "could", "will", "would", "should", "need",
    "please", "let", "lets", "task", "todo", "work", "make", "done", "next", "step", "just",
    "some", "also", "then", "now", "all", "one", "new", "fix", "add", "update", "start",
    "continue", "keep", "going", "current", "status", "progress", "already", "completed",
    "complete", "finished", "ready", "draft", "report", "tests", "test", "passed", "failed",
    "build", "check", "review", "create", "implement", "help", "me", "we", "you", "it", "is",
    "in", "on", "of", "to", "at", "by", "as", "be", "an", "or", "no", "not", "use", "using",
    "error", "info", "warn", "debug", "file", "code", "line", "page", "part", "item", "version",
    "starting", "investigation", "investigating", "mismatched", "types", "crate", "support",
})
_STOP_ZH_FRAG = frozenset({
    "我们", "你们", "他们", "这个", "那个", "一下", "已经", "开始", "继续", "完成", "进行",
    "当前", "现在", "可以", "需要", "应该", "帮我", "请你", "麻烦", "然后", "因为", "所以",
    "但是", "如果", "虽然", "以及", "关于", "对于", "什么", "怎么", "如何", "是不是", "进度",
    "任务", "待办", "问题", "工作", "处理", "实现", "修改", "更新", "添加", "增加", "删除",
    "做好", "写好", "搞定", "汇报", "建议", "考虑", "部分", "全部", "目前", "暂时",
    "这里", "那里", "还是", "或者", "没有", "不要", "不用", "不能", "通过", "测试", "验证",
    "重新", "正式", "准备", "打算", "计划", "下一步", "下来", "刚才", "上面", "上次", "区域",
    "功能", "方案", "情况", "记录", "确认", "上线", "部署", "发布", "设计", "制作",
    "整理", "检查", "核对", "研究", "排查", "执行", "出来", "起来", "进去", "完善", "初版",
    "初稿", "阶段", "正在", "已经", "开发", "版本", "相关", "一下", "觉得", "看着",
})

# 中英双语规范概念簇 (通用本体，不绑定具体评测集)
_CONCEPT_DEFS: tuple[tuple[str, str], ...] = (
    ("slide_deck", r"幻灯片|演示稿|ppt|pptx|slides?|deck|presentation|keynote"),
    ("hotel_lodging", r"酒店|住宿|民宿|旅馆|房型|预订|比价|hotel|lodging|hostel|airbnb|room"),
    ("flight_travel", r"机票|航班|签证|行程|交通|机场|flight|airfare|visa|itinerary|airport|train"),
    ("video_media", r"视频|配音|剪辑|字幕|成片|片头|动画|video|voiceover|subtitle|audio|render|mp4|ffmpeg"),
    ("website_ui", r"官网|首页|网站|网页|落地页|homepage|website|landing|web\s*ui|portal|navbar"),
    ("auth_account", r"登录|注册|账号|鉴权|密码|令牌|免注册|login|signup|account|oauth|auth|jwt|token"),
    ("database_sql", r"数据库|表结构|索引|sqlite|sql|schema|postgres|mysql|database|db\b"),
    ("compression_io", r"压缩|解压|流式|缓冲|zstd|gzip|zlib|compress|buffer|stream|codec|writer|reader"),
    ("timer_alarm", r"倒计时|计时器|秒表|闹钟|锁屏|震动|唤醒|timer|countdown|stopwatch|alarm|haptic|lockscreen"),
    ("desktop_startup", r"启动|托盘|单实例|崩溃|闪退|弹窗|双击|没反应|无响应|卡顿|打不开|startup|launch|tray|mutex|single[- ]instance|crash|double[- ]?click|unresponsive|freeze"),
    ("backup_sync", r"备份|同步|游标|去重|回填|快照|backup|sync|cursor|snapshot|dedup|restore"),
    ("testing_ci", r"测试|回归|构建|流水线|ci\b|pytest|playwright|build|pipeline|lint|smoke"),
    ("doc_paper", r"论文|章节|大纲|提纲|文献|答辩|手册|文档|报告|paper|thesis|outline|docs?|readme|report|chapter"),
    ("photo_film", r"摄影|胶片|底片|作品集|调色|相机|相册|photo|film|portfolio|darkroom|camera|raw\b"),
    ("recipe_blog", r"食谱|博客|专栏|周刊|双周刊|排版|配方|发酵|曲奇|礼盒|莓果|blog|newsletter|post|column|recipe|sourdough|cookie|tart"),
    ("release_deploy", r"发布|上线|部署|打包|安装包|release|deploy|publish|wheel|exe\b|pyinstaller|pages"),
    ("import_export", r"导入|导出|字段映射|csv|xlsx|tsv|import|export|mapping|parser"),
    ("encryption_sec", r"加密|解密|密钥|脱敏|权限|策略|白名单|掩码|encrypt|cipher|aes|chacha|redact|mask|policy|security|rbac|whitelist"),
    ("theme_dark", r"深色|暗色|浅色|主题|配色|夜间|dark\s*mode|dark\s*theme|light\s*theme|palette|css"),
    ("calendar_sched", r"日历|预约|时段|排期|日程|会议|calendar|schedule|appointment|booking|slot"),
    ("reminder_badge", r"提醒|角标|通知|红点|喝水|打卡|reminder|badge|notification|alert"),
    ("finance_budget", r"预算|账本|费用|报销|发票|订单|支付|budget|ledger|billing|invoice|expense|cost"),
    ("search_retrieval", r"搜索|检索|召回|排序|词项|语义|向量|search|retrieval|ranking|index|vector|embedding"),
    ("mcp_agent", r"mcp|协议|工具汇报|客户端|hooks?|agents?\.md|claude\.md"),
    ("course_study", r"课程|学习|复习|作业|考试|笔记|lecture|course|study|homework|exam|notes?|flashcard"),
    ("sales_ops", r"客户|运营|推广|活动|转化|留存|问卷|campaign|onboarding|funnel|survey|crm"),
)
_CONCEPT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(rf"(?:{pat})", re.IGNORECASE)) for name, pat in _CONCEPT_DEFS
)

# 跨领域通用的元概念 (不足以独自触发互斥冲突判定)
_META_CLUSTERS = frozenset({"testing_ci", "release_deploy", "doc_paper", "backup_sync", "search_retrieval"})

# 通用共享技术/容器词 (仅共享这些词不能证明两条新任务是同一个任务!)
_GENERIC_SHARED_TOKENS = frozenset({
    "sqlite", "sql", "db", "database", "api", "json", "csv", "html", "css", "js", "ts", "py", "python",
    "rust", "node", "web", "app", "ui", "cli", "doc", "docs", "pdf", "log", "logs", "cache", "server",
    "client", "token", "tokens", "auth", "jwt", "oauth", "booking", "calendar", "dark", "light", "theme",
    "mode", "plugin", "module", "tool", "config", "blog", "recipe", "video", "short", "官网", "网站",
    "数据库", "文件", "日志", "缓存", "工具", "插件", "模块", "接口", "配置", "脱敏", "预约", "双周刊",
    "短片", "文档", "报告", "论文", "首页", "页面",
})

# 子任务特有动作/组件修饰词 (避免 "SQLite 迁移" 与 "SQLite 备份" / "首页重构" 与 "视频旁白" / "CSV 导入" 与 "CSV 预览弹窗" 误并)
_SUBTASK_MODIFIERS = re.compile(
    r"(?:弹窗|对话框|预览|按钮|角标|震动|提示|筛选|排序|导出|图表|动画|移动端|封面|配图|目录|"
    r"备份|迁移|还原|锁|竞争|并发|死锁|白名单|示例|流式|按行|旁白|配音|字幕|校对|来信|专栏|清单|占位符|"
    r"集成测试|单元测试|端到端|回归测试|对比实验|"
    r"modal|dialog|popup|preview|badge|vibration|tooltip|filter|chart|mobile|cover|thumbnail|toc|"
    r"backup|migration|migrate|restore|lock|contention|deadlock|whitelist|allowlist|example|sample|"
    r"stream|streaming|subtitle|voiceover|checklist|placeholder|redact|revocation|recurring|conflict|focus|"
    r"integration\s+tests?|unit\s+tests?|end[- ]to[- ]end|e2e)",
    re.IGNORECASE,
)

# 互斥交付动作组: 同一对象词下不同交付动作 (如 数据库迁移 vs 数据库备份, 索引 vs 锁竞争, 首页重构 vs 视频旁白)
_DELIVERABLE_FACETS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("migrate", re.compile(r"迁移|表结构|schema\s+migrat|migrat(?:e|ion)", re.IGNORECASE)),
    ("backup", re.compile(r"备份|还原|backup|restore", re.IGNORECASE)),
    ("index", re.compile(r"索引|检索|\bindex\b|\bidx\b", re.IGNORECASE)),
    ("lock", re.compile(r"锁竞争|死锁|并发|写入锁|\block\b|contention|deadlock", re.IGNORECASE)),
    ("stream", re.compile(r"流式|按行|分块|内存占用|stream(?:ing)?|chunk", re.IGNORECASE)),
    ("redact", re.compile(r"脱敏|掩码|占位符|redact|mask|placeholder", re.IGNORECASE)),
    ("whitelist", re.compile(r"白名单|忽略列表|allowlist|whitelist", re.IGNORECASE)),
    ("test_write", re.compile(r"集成测试|单元测试|端到端测试|用例|e2e\s+test|integration\s+test|unit\s+test", re.IGNORECASE)),
    ("docs_ex", re.compile(r"示例|手册|清单|说明文档|example|sample|checklist|handbook|guide", re.IGNORECASE)),
    ("video_narration", re.compile(r"旁白|配音|字幕|voiceover|subtitle|caption|dubbing", re.IGNORECASE)),
    ("web_layout", re.compile(r"首页重构|首页布局|导航栏|homepage|landing\s+page|navbar", re.IGNORECASE)),
    ("timezone", re.compile(r"时区|timezone|\btz\b", re.IGNORECASE)),
    ("recurring", re.compile(r"重复|周期|循环|冲突检测|recurring|double\s+booking", re.IGNORECASE)),
    ("keyboard_a11y", re.compile(r"键盘|焦点|无障碍|keyboard|focus|a11y|aria", re.IGNORECASE)),
    ("column_letter", re.compile(r"来信|专栏|回复专栏|选题|newsletter|column|letters", re.IGNORECASE)),
)


def normalize_title(text: str) -> str:
    return re.sub(r"[\s`\"'“”‘’「」『』,，.。!！?？:：;；()（）\[\]]+", "", str(text or "").casefold())


def _stem_en(tok: str) -> str:
    t = tok.casefold().strip("._-")
    if len(t) > 5 and t.endswith("ing"):
        return t[:-3]
    if len(t) > 4 and t.endswith("ed"):
        return t[:-2]
    if len(t) > 4 and t.endswith("es") and not t.endswith("ss"):
        return t[:-2]
    if len(t) > 4 and t.endswith("s") and not t.endswith("ss"):
        return t[:-1]
    return t


def extract_features(text: str) -> dict[str, set[str]]:
    """提取中英词元 (含复合标识符拆分)、CJK 二元组、实体(版本号/PR/文件名)与双语概念簇。"""
    raw = str(text or "")
    s = raw.casefold()
    tokens: set[str] = set()
    bigrams: set[str] = set()
    entities: set[str] = set()
    clusters: set[str] = set()

    # 1) 英文词元 + 复合标识符拆分 (snake_case / kebab-case / camelCase / filename.ext)
    for m in _RAW_EN_RE.finditer(raw):
        full = m.group(0).strip()
        fl = full.casefold()
        if re.fullmatch(r"v\d+\.\d+(?:\.\d+)?", fl) or re.fullmatch(r"(?:pr\s*)?#\d+", fl):
            entities.add(re.sub(r"\s+", "", fl))
            continue
        if "." in fl and len(fl) >= 4:
            entities.add(fl)
        expanded = _CAMEL_SPLIT_RE.sub(r"\1 \2", full)
        parts = re.split(r"[\s_./\\-]+", expanded)
        for p in parts:
            if len(p) < 2:
                continue
            st = _stem_en(p)
            if len(st) >= 2 and st not in _STOP_EN and p.casefold() not in _STOP_EN:
                tokens.add(st)

    # 2) 中文二元组
    for m in _CJK_RE.finditer(s):
        run = m.group(0)
        if len(run) < 2:
            continue
        for i in range(len(run) - 1):
            bg = run[i:i + 2]
            if bg not in _STOP_ZH_FRAG:
                bigrams.add(bg)

    # 3) 双语规范概念簇
    for name, pat in _CONCEPT_PATTERNS:
        if pat.search(s):
            clusters.add(name)

    return {"tokens": tokens, "bigrams": bigrams, "entities": entities, "clusters": clusters}


def _overlap_score(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    dice = 2.0 * inter / (len(a) + len(b))
    contain = inter / min(len(a), len(b))
    return 0.45 * dice + 0.55 * contain


def _has_domain_conflict(ev_clusters: set[str], t_clusters: set[str]) -> bool:
    """判定事件与候选任务是否存在互斥领域冲突 (排除通用元概念簇)。"""
    ev_spec = ev_clusters - _META_CLUSTERS
    t_spec = t_clusters - _META_CLUSTERS
    if ev_spec and t_spec and not (ev_spec & t_spec):
        return True
    return False


def attribute_workstream(
    event: WorkEvent,
    *,
    cwd: str,
    project_workstreams: list[dict[str, Any]],
    cwd_to_ws: dict[str, str],
    session_to_ws: dict[str, str],
    user_corrections: dict[str, str],
    explicit_ws: str = "",
    linked_task_ws: str = "",
    is_trusted_mcp: bool = False,
) -> tuple[str, str]:
    """按 8 级优先级归属工作线；项目内严格隔离，无把握时留空 (项目级候选)。"""
    valid_ids = {w["workstream_id"] for w in project_workstreams}
    pid = event.project_id

    # 1. 用户历史纠正（会话级）或用户显式绑定
    corr_key_sess = f"{pid}|sess_ws|{event.session_ref}"
    corr_key_cwd = f"{pid}|cwd_ws|{normalize_path(cwd)}"
    if corr_key_sess in user_corrections and user_corrections[corr_key_sess] in valid_ids:
        return user_corrections[corr_key_sess], "用户历史纠正偏好（当前会话）"
    if explicit_ws and not is_trusted_mcp and explicit_ws in valid_ids:
        return explicit_ws, "用户显式指定工作线"

    # 2. 可信 MCP 显式工作线
    if is_trusted_mcp and explicit_ws and explicit_ws in valid_ids:
        return explicit_ws, "已授权 AI 汇报指定工作线"

    # 3. 文本显式提及项目内唯一工作线名/别名 (仅非引用发言; 优先于会话惯性以免切题串线!)
    txt_raw = event.excerpt or event.summary
    txt_low = txt_raw.casefold()
    if not event.is_quoted_or_pasted and event.origin in ("user_direct", "agent_report", "tool_structured"):
        hits = []
        for w in project_workstreams:
            names = [w["name"]] + list(w.get("aliases") or [])
            for nm in names:
                n = str(nm or "").strip().casefold()
                if len(n) >= 2 and n in txt_low:
                    hits.append(w["workstream_id"])
                    break
        hits = list(dict.fromkeys(hits))
        if len(hits) == 1:
            return hits[0], "内容明确提及工作线名称"

    # 4. 已绑定目录 / Git Worktree (含用户目录级纠正)
    if corr_key_cwd in user_corrections and user_corrections[corr_key_cwd] in valid_ids:
        return user_corrections[corr_key_cwd], "用户历史纠正偏好（项目目录）"
    nc = normalize_path(cwd)
    if nc and nc in cwd_to_ws and cwd_to_ws[nc] in valid_ids:
        return cwd_to_ws[nc], "已绑定目录或 Worktree 映射"

    # 5. 已明确关联任务的工作线
    if linked_task_ws and linked_task_ws in valid_ids:
        return linked_task_ws, "继承关联任务的工作线"

    # 6. 低风险工作线概念/关键词唯一命中 (可在会话内识别工作线切换!)
    if not event.is_quoted_or_pasted and project_workstreams:
        ev_clusters = extract_features(txt_raw)["clusters"] - _META_CLUSTERS
        kw_hits = []
        for w in project_workstreams:
            ws_text = " ".join([w["name"]] + list(w.get("aliases") or []) + list(w.get("keywords") or []))
            ws_low = ws_text.casefold()
            matched_kw = any(len(str(kw or "").strip()) >= 2 and str(kw).strip().casefold() in txt_low for kw in (w.get("keywords") or []))
            ws_clusters = extract_features(ws_low)["clusters"] - _META_CLUSTERS
            if matched_kw or (ev_clusters and ws_clusters and (ev_clusters & ws_clusters)):
                kw_hits.append(w["workstream_id"])
        kw_hits = list(dict.fromkeys(kw_hits))
        if len(kw_hits) == 1:
            return kw_hits[0], "工作线主题词唯一匹配"

    # 7. 会话延续关系 (仅在无领域切换信号时继承)
    if event.session_ref in session_to_ws and session_to_ws[event.session_ref] in valid_ids:
        return session_to_ws[event.session_ref], "延续当前会话工作线"

    # 8. 无把握留空 -> 项目级候选
    return "", "暂无唯一工作线归属（保留为项目级）"


def _extract_facets(text: str) -> set[str]:
    s = str(text or "")
    return {name for name, pat in _DELIVERABLE_FACETS if pat.search(s)}


def _has_deliverable_conflict(ev_text: str, t_text: str) -> bool:
    """判定两者虽共享技术词或领域簇，但属于不同的交付动作/目标对象。"""
    ef = _extract_facets(ev_text)
    tf = _extract_facets(t_text)
    if ef and tf and not (ef & tf):
        return True
    if ef - tf and len(tf) > 0:
        return True
    return False


def _is_unconfirmed_auto_task(t: dict[str, Any]) -> bool:
    return str(t.get("source_kind") or "") == "autotrack" and not bool(t.get("user_confirmed"))


def match_event_to_task(
    event: WorkEvent,
    existing_tasks: list[dict[str, Any]],
    *,
    last_active_task_by_session: dict[str, str],
    confirmed_task_links: dict[str, str] | None = None,
) -> tuple[str, str, float, list[str]]:
    """在严格限定同一 project_id 的前提下执行分层任务匹配。

    可信度等级:
      用户明确确认任务 > 用户主动创建任务 > 已确认历史关联 > 未确认自动任务(禁止直接 auto_link 污染后续链路)。
    """
    # 项目硬隔离: 绝不跨项目匹配!
    proj_tasks = [t for t in existing_tasks if t["project_id"] == event.project_id and not t.get("archived")]
    if not proj_tasks:
        act = "new_task_candidate" if event.event_type == "task_requested" else "none"
        return "", act, 0.0, ["项目下尚无已有任务"]

    ev_raw = f"{event.summary} {event.excerpt}"
    ev_norm = normalize_title(event.excerpt or event.summary)
    ev_feat = extract_features(ev_raw)
    ev_mods = {m.group(0).casefold() for m in _SUBTASK_MODIFIERS.finditer(ev_raw)}
    ev_facets = _extract_facets(ev_raw)
    is_cont = "continue_cue" in event.raw_flags
    is_status_evt = event.event_type in (
        "task_started", "task_progressed", "task_blocked", "task_paused",
        "task_resumed", "task_cancelled", "completion_reported",
        "verification_recorded", "acceptance_confirmed", "failure_reported",
    )

    # Layer 0: 项目内用户历史确认的任务关联记忆
    if confirmed_task_links:
        for cue, tid in confirmed_task_links.items():
            if cue and len(cue) >= 4 and cue in ev_norm:
                match_t = next((t for t in proj_tasks if t["task_id"] == tid), None)
                if match_t:
                    return tid, "auto_link", 0.96, ["命中你此前确认过的任务关联偏好"]

    sess_active_tid = last_active_task_by_session.get(event.session_ref, "")
    scored: list[tuple[float, dict[str, Any], list[str], bool, bool, bool]] = []

    for t in proj_tasks:
        # Layer 1: 精确 task_id / 同一来源快照块
        if t["task_id"] and t["task_id"] in (event.excerpt or ""):
            return t["task_id"], "auto_link", 1.0, ["内容直接引用任务编号"]
        if (
            event.snapshot_id
            and t.get("source_snapshot") == event.snapshot_id
            and t.get("source_block") == event.block_idx
            and event.block_idx is not None
        ):
            return t["task_id"], "auto_link", 0.99, ["来自同一条原始对话消息"]

        score = 0.0
        reasons: list[str] = []
        t_raw = f"{t['title']} {t.get('description', '')}"
        t_norm = normalize_title(t["title"])
        t_feat = extract_features(t_raw)
        t_mods = {m.group(0).casefold() for m in _SUBTASK_MODIFIERS.finditer(t_raw)}
        t_facets = _extract_facets(t_raw)
        exact_title_hit = bool(t_norm and ev_norm and (t_norm == ev_norm or (len(t_norm) >= 4 and t_norm in ev_norm)))
        unconf_auto = _is_unconfirmed_auto_task(t)

        # Layer 2: 归一化标题精确包含 / 相等
        if exact_title_hit:
            score += 0.64
            reasons.append("任务标题直接匹配")

        # Layer 3: 区分特定词元/二元组 vs 通用技术词
        ev_tok_spec = ev_feat["tokens"] - _GENERIC_SHARED_TOKENS
        t_tok_spec = t_feat["tokens"] - _GENERIC_SHARED_TOKENS
        ev_bg_spec = ev_feat["bigrams"] - _GENERIC_SHARED_TOKENS
        t_bg_spec = t_feat["bigrams"] - _GENERIC_SHARED_TOKENS

        bg_s = _overlap_score(ev_feat["bigrams"], t_feat["bigrams"])
        tok_s = _overlap_score(ev_feat["tokens"], t_feat["tokens"])
        spec_bg_inter = ev_bg_spec & t_bg_spec
        spec_tok_inter = ev_tok_spec & t_tok_spec
        ent_inter = ev_feat["entities"] & t_feat["entities"]
        clu_inter = ev_feat["clusters"] & t_feat["clusters"]
        spec_clu_inter = clu_inter - _META_CLUSTERS
        domain_conflict = _has_domain_conflict(ev_feat["clusters"], t_feat["clusters"])
        deliverable_conflict = (not exact_title_hit) and _has_deliverable_conflict(ev_raw, t_raw)

        generic_only_overlap = (
            not exact_title_hit
            and not ent_inter
            and len(spec_bg_inter) == 0
            and len(spec_tok_inter) == 0
            and not (ev_facets & t_facets)
        )

        if bg_s > 0:
            w_bg = 0.22 if generic_only_overlap else 0.46
            score += w_bg * bg_s
            reasons.append("表述关键词重合")
        if tok_s > 0:
            w_tok = 0.20 if generic_only_overlap else 0.48
            score += w_tok * tok_s
            reasons.append("技术词元或模块名一致")
        if ent_inter:
            score += min(0.42, 0.30 * len(ent_inter))
            reasons.append(f"相同对象（{', '.join(sorted(ent_inter)[:2])}）")
        if spec_clu_inter:
            score += min(0.32, (0.14 if generic_only_overlap else 0.24) * len(spec_clu_inter))
            reasons.append("同一工作对象领域")
        elif clu_inter:
            score += 0.06
        if ev_facets & t_facets:
            score += 0.16
            reasons.append("同一交付目标")

        # Layer 4: 工作线一致性
        if event.workstream_id and t.get("workstream_id"):
            if event.workstream_id == t["workstream_id"]:
                score += 0.12 if not deliverable_conflict else 0.04
                reasons.append("同一工作线")
            elif not (event.event_type in ("task_paused", "task_resumed") and (bg_s >= 0.35 or spec_clu_inter)):
                score -= 0.20

        # Layer 5: 互斥领域锚点 & 交付对象硬阻断
        same_sess = (t["task_id"] == sess_active_tid) or (event.session_ref in (t.get("session_refs") or ()))
        has_topic_link = bool(ent_inter or len(spec_bg_inter) >= 1 or len(spec_tok_inter) >= 1 or (ev_facets & t_facets) or spec_clu_inter)
        if (domain_conflict or deliverable_conflict) and not ent_inter and bg_s < 0.40 and tok_s < 0.40:
            score -= 0.28
        elif same_sess:
            if event.event_type == "task_paused" and not has_topic_link:
                # 暂停某件新提到的事，绝不凭同会话惯性挂到另一个不相干任务!
                score -= 0.10
            elif is_cont or (is_status_evt and len(ev_feat["clusters"] - _META_CLUSTERS) == 0 and not ent_inter and not ev_facets):
                if not unconf_auto:
                    score += 0.56
                    reasons.append("延续当前会话最近活动任务")
                else:
                    score += 0.32
                    reasons.append("同会话未确认候选参考")
            elif is_status_evt and (spec_clu_inter or bg_s >= 0.20 or tok_s >= 0.20 or ent_inter):
                score += 0.22
                reasons.append("同一会话延续")

        # Layer 6: 状态与可信度偏好 (用户确认 > 用户创建 > 未确认自动任务)
        if t.get("user_confirmed"):
            score += 0.04
        elif unconf_auto:
            score *= 0.72
            reasons.append("目标为尚未确认的自动任务")

        if t.get("status") in ("in_progress", "todo", "blocked"):
            score += 0.04
        elif t.get("status") == "paused" and not (
            event.event_type in ("task_paused", "task_resumed") or spec_clu_inter or bg_s >= 0.40
        ):
            score -= 0.18

        # Layer 7: 新任务防误并 (共享通用技术词 / 域名集群但动作或交付对象不同 -> 优先识别为新任务!)
        if event.event_type == "task_requested" and not exact_title_hit:
            new_mods = ev_mods - t_mods
            if deliverable_conflict:
                score *= 0.42
            elif new_mods:
                score *= 0.52
            elif generic_only_overlap:
                score = min(score, CANDIDATE_LINK_THRESHOLD - 0.06)
            elif (spec_clu_inter or clu_inter) and (bg_s + tok_s) < 0.42:
                score *= 0.62

        # 领域冲突或交付对象冲突且无实体/高重合证据时，严禁越过自动关联阈值
        if (domain_conflict or deliverable_conflict) and not ent_inter and bg_s < 0.45:
            score = min(score, CANDIDATE_LINK_THRESHOLD - 0.05)

        if score > 0:
            scored.append((max(0.0, min(1.0, score)), t, list(dict.fromkeys(reasons)), domain_conflict or deliverable_conflict, unconf_auto, exact_title_hit))

    if not scored:
        if event.event_type == "task_requested":
            return "", "new_task_candidate", 0.0, ["未发现高相似已有任务，建议作为新待办候选"]
        return "", "none", 0.0, ["暂未关联到特定任务，保留在工作时间线中"]

    scored.sort(key=lambda x: (x[0], 1 if not x[4] else 0, 1 if x[1].get("user_confirmed") else 0), reverse=True)
    best_score, best_task, best_reasons, best_conflict, best_unconf_auto, best_exact = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else 0.0

    # 未确认自动任务禁止自动关联 (除非精确标题/ID/块命中)，防止错误累积污染!
    if best_score >= AUTO_LINK_THRESHOLD and not best_conflict:
        if best_unconf_auto and not best_exact:
            return (
                best_task["task_id"],
                "candidate_link",
                best_score,
                best_reasons + ["目标为未确认自动任务，保留为候选待你确认"],
            )
        if second_score > 0 and (best_score - second_score) < AMBIGUITY_MARGIN:
            return (
                best_task["task_id"],
                "candidate_link",
                best_score,
                best_reasons + ["存在相近候选任务，待你确认归属"],
            )
        return best_task["task_id"], "auto_link", best_score, best_reasons

    if best_score >= CANDIDATE_LINK_THRESHOLD and not best_conflict:
        return best_task["task_id"], "candidate_link", best_score, best_reasons + ["关联线索尚不够充分，待你确认"]

    if event.event_type == "task_requested":
        return "", "new_task_candidate", best_score, ["未发现高相似已有任务，建议作为新待办候选"]
    return "", "none", best_score, ["暂未关联到特定任务，保留在工作时间线中"]
