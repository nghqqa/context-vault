"""Context Vault v0.20.0 (Phase 1 PoC) — 分层任务匹配、智能去重与工作线自动归属.

纯 Python 3.9+ 标准库, 零第三方依赖。
严格遵循:
  1. 项目硬隔离: 仅在同一 project_id 内匹配已有任务, 绝不跨项目合并或归属。
  2. 工作线 8 级优先级 (§9):
     用户显式绑定 > 可信 MCP 显式工作线 > 目录/Worktree 映射 > 关联任务工作线 >
     会话延续 > 显式提及工作线名 > 低风险规则 > 留空(项目级候选, 不强建新工作线)。
  3. 用户纠正记忆: 记录 user 纠偏偏好, 后续同类路径/会话优先尊重。
  4. 多 AI 并行支持: 多个 Agent 操作同一目标时关联到同一 task_id 并保留独立来源报告。
  5. 不确定时保守保留候选: 宁可保留待确认关联, 也不把两个独立任务误合并。
"""
from __future__ import annotations

import re
from typing import Any

from schema import WorkEvent

# 仅在 dev 上标定的阈值 (绝不依据 frozen_val 回调)
AUTO_LINK_THRESHOLD = 0.56
CANDIDATE_LINK_THRESHOLD = 0.30

_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_EN_TOK_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{1,}", re.IGNORECASE)
_STOP_EN = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "about", "your", "our",
    "have", "has", "was", "were", "are", "can", "could", "will", "would", "should", "need",
    "please", "let", "lets", "task", "todo", "work", "make", "done", "next", "step", "just",
    "some", "also", "then", "now", "all", "one", "new", "fix", "add", "update", "start",
    "continue", "keep", "going", "current", "status", "progress", "already", "completed",
    "complete", "finished", "ready", "draft", "report", "tests", "test", "passed", "failed",
    "build", "check", "review", "create", "implement", "help", "me", "we", "you", "it", "is",
})
_STOP_ZH_FRAG = frozenset({
    "我们", "你们", "他们", "这个", "那个", "一下", "已经", "开始", "继续", "完成", "进行",
    "当前", "现在", "可以", "需要", "应该", "帮我", "请你", "麻烦", "然后", "因为", "所以",
    "但是", "如果", "虽然", "以及", "关于", "对于", "什么", "怎么", "如何", "是不是", "进度",
    "任务", "待办", "问题", "工作", "处理", "实现", "修改", "更新", "添加", "增加", "删除",
    "做好", "写好", "搞定", "汇报", "建议", "考虑", "一下", "部分", "全部", "目前", "暂时",
    "这里", "那里", "还是", "或者", "没有", "不要", "不用", "不能", "通过", "测试", "验证",
    "重新", "正式", "准备", "打算", "计划", "下一步", "下来", "刚才", "上面", "上次", "区域",
    "一下", "功能", "方案", "情况", "记录", "确认", "上线", "部署", "发布", "设计", "制作",
    "一下", "整理", "检查", "核对", "研究", "排查", "执行", "出来", "起来", "进去",
})
_DOMAIN_ANCHOR_RE = re.compile(
    r"(?:官网|首页|视频|登录|注册|预约|日历|数据库|向量|索引|缓存|备份|托盘|控制台|文档|论文|章节|实验|报告|"
    r"机票|酒店|行程|签证|预算|摄影|作品集|胶片|课程|笔记|食谱|邮件|周报|报表|账本|权限|接口|导出|导入|"
    r"移动端|桌面端|打包|发布|迁移|测试|重构|标题|目录|搜索|检索|菜单|按钮|图表|封面|配图|"
    r"\b(?:homepage|website|video|auth|login|calendar|booking|database|sqlite|vector|index|cache|backup|tray|"
    r"console|docs?|paper|thesis|flight|hotel|itinerary|visa|budget|portfolio|photo|film|course|notes?|"
    r"newsletter|recipe|api|export|import|mobile|desktop|release|migration|search|mcp|cli|readme|dashboard|onboarding)\b)",
    re.IGNORECASE,
)


def _norm_path(p: str) -> str:
    s = str(p or "").strip().replace("\\", "/")
    if len(s) >= 2 and s[1] == ":":
        s = s.casefold()
    return s.rstrip("/")


def normalize_title(text: str) -> str:
    s = re.sub(r"[\s`\"'“”‘’「」『』,，.。!！?？:：;；()（）\[\]]+", "", str(text or "").casefold())
    return s


def extract_features(text: str) -> dict[str, set[str]]:
    """提取中英文归一化词元 + CJK 二元组 + 领域对象锚点 (纯标准库)."""
    s = str(text or "").casefold()
    tokens: set[str] = set()
    bigrams: set[str] = set()
    anchors: set[str] = set()

    for m in _EN_TOK_RE.finditer(s):
        tok = m.group(0).strip("._-")
        if len(tok) < 2 or tok in _STOP_EN:
            continue
        # 极简词干归一
        if len(tok) > 5 and tok.endswith("ing"):
            tok = tok[:-3]
        elif len(tok) > 4 and tok.endswith("ed"):
            tok = tok[:-2]
        elif len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss"):
            tok = tok[:-1]
        tokens.add(tok)

    for m in _CJK_RE.finditer(s):
        run = m.group(0)
        if len(run) == 1:
            continue
        for i in range(len(run) - 1):
            bg = run[i:i + 2]
            if bg not in _STOP_ZH_FRAG:
                bigrams.add(bg)

    for m in _DOMAIN_ANCHOR_RE.finditer(s):
        anchors.add(m.group(0).casefold())

    return {"tokens": tokens, "bigrams": bigrams, "anchors": anchors}


def _overlap_score(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    # Dice 与 Containment 的调和组合: 对短标题匹配长句更友好
    dice = 2.0 * inter / (len(a) + len(b))
    contain = inter / min(len(a), len(b))
    return 0.45 * dice + 0.55 * contain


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
    """按 8 级优先级归属工作线; 绝不跨项目猜测, 无把握时留空 (项目级候选)."""
    valid_ids = {w["workstream_id"] for w in project_workstreams}
    pid = event.project_id

    # 1. 用户明确绑定 (或用户历史纠正记忆)
    corr_key_sess = f"{pid}|sess:{event.session_ref}"
    corr_key_cwd = f"{pid}|cwd:{_norm_path(cwd)}"
    if corr_key_sess in user_corrections and user_corrections[corr_key_sess] in valid_ids:
        return user_corrections[corr_key_sess], "用户历史纠正（会话级）"
    if explicit_ws and not is_trusted_mcp and explicit_ws in valid_ids:
        return explicit_ws, "用户显式绑定工作线"

    # 2. 可信 MCP 请求中的显式工作线
    if is_trusted_mcp and explicit_ws and explicit_ws in valid_ids:
        return explicit_ws, "可信 MCP 显式工作线"

    # 3. 已绑定目录 / Git Worktree (含用户目录级纠正)
    if corr_key_cwd in user_corrections and user_corrections[corr_key_cwd] in valid_ids:
        return user_corrections[corr_key_cwd], "用户历史纠正（目录级）"
    nc = _norm_path(cwd)
    if nc and nc in cwd_to_ws and cwd_to_ws[nc] in valid_ids:
        return cwd_to_ws[nc], "已绑定目录 / Worktree 映射"

    # 4. 已明确关联的任务的工作线
    if linked_task_ws and linked_task_ws in valid_ids:
        return linked_task_ws, "继承已关联任务的工作线"

    # 5. 会话延续关系
    if event.session_ref in session_to_ws and session_to_ws[event.session_ref] in valid_ids:
        return session_to_ws[event.session_ref], "延续当前会话工作线"

    # 6. 用户直接提及项目内唯一工作线名/别名 (排除引用粘贴)
    if event.origin == "user_direct" and not event.is_quoted_or_pasted:
        txt_low = (event.excerpt or event.summary).casefold()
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
            return hits[0], "用户文本显式提及工作线"

    # 7. 低风险关键词提示 (仅当工作线自带关键词且唯一命中时)
    txt_low = (event.excerpt or event.summary).casefold()
    kw_hits = []
    for w in project_workstreams:
        for kw in w.get("keywords") or []:
            k = str(kw or "").strip().casefold()
            if len(k) >= 2 and k in txt_low:
                kw_hits.append(w["workstream_id"])
                break
    kw_hits = list(dict.fromkeys(kw_hits))
    if len(kw_hits) == 1 and not event.is_quoted_or_pasted:
        return kw_hits[0], "工作线低风险词项唯一匹配"

    # 8. 无把握留空 -> 项目级候选, 绝不强行创建新工作线
    return "", "无明确工作线归属（保留为项目级候选）"


def match_event_to_task(
    event: WorkEvent,
    existing_tasks: list[dict[str, Any]],
    *,
    last_active_task_by_session: dict[str, str],
) -> tuple[str, str, float, list[str]]:
    """在严格限定同一 project_id 的前提下执行分层任务匹配。

    返回: (matched_task_id, match_action, score, reasons)
      match_action ∈ {"auto_link", "candidate_link", "new_task_candidate", "none"}
    """
    # 硬隔离: 绝不跨项目匹配!
    proj_tasks = [t for t in existing_tasks if t["project_id"] == event.project_id and not t.get("archived")]
    if not proj_tasks:
        act = "new_task_candidate" if event.event_type == "task_requested" else "none"
        return "", act, 0.0, ["项目下尚无已有任务"]

    ev_norm = normalize_title(event.excerpt or event.summary)
    ev_feat = extract_features(f"{event.summary} {event.excerpt}")
    is_cont = "continue_cue" in event.raw_flags
    is_status_evt = event.event_type in (
        "task_started", "task_progressed", "task_blocked", "task_paused",
        "task_resumed", "task_cancelled", "completion_reported",
        "verification_recorded", "acceptance_confirmed", "failure_reported",
    )

    best_score = 0.0
    best_task: dict[str, Any] | None = None
    best_reasons: list[str] = []

    sess_active_tid = last_active_task_by_session.get(event.session_ref, "")

    for t in proj_tasks:
        score = 0.0
        reasons: list[str] = []

        # Layer 1: 精确 task_id 提及 / 同一来源快照块
        if t["task_id"] in (event.excerpt or ""):
            return t["task_id"], "auto_link", 1.0, ["文本精确引用任务 ID"]
        if t.get("source_snapshot") == event.snapshot_id and t.get("source_block") == event.block_idx and event.snapshot_id:
            return t["task_id"], "auto_link", 0.99, ["同一来源快照消息块"]

        t_norm = normalize_title(t["title"])
        # Layer 2: 归一化标题精确包含 / 相等
        if t_norm and ev_norm and (t_norm == ev_norm or (len(t_norm) >= 4 and t_norm in ev_norm)):
            score += 0.62
            reasons.append("归一化标题精确命中")

        # Layer 3: 词汇 / 二元组 / 领域对象锚点
        t_feat = extract_features(f"{t['title']} {t.get('description', '')}")
        bg_s = _overlap_score(ev_feat["bigrams"], t_feat["bigrams"])
        tok_s = _overlap_score(ev_feat["tokens"], t_feat["tokens"])
        anc_inter = ev_feat["anchors"] & t_feat["anchors"]

        if bg_s > 0:
            score += 0.42 * bg_s
            reasons.append(f"中文二元组重合 ({bg_s:.2f})")
        if tok_s > 0:
            score += 0.40 * tok_s
            reasons.append(f"英文词元重合 ({tok_s:.2f})")
        if anc_inter:
            anc_bonus = min(0.36, 0.22 * len(anc_inter))
            score += anc_bonus
            reasons.append(f"核心对象锚点一致 ({', '.join(sorted(anc_inter)[:3])})")

        # Layer 4: 工作线一致加成 / 跨工作线轻度惩罚 (暂停/归档明确提及时不惩罚)
        if event.workstream_id and t.get("workstream_id"):
            if event.workstream_id == t["workstream_id"]:
                score += 0.12
                reasons.append("同一工作线")
            elif not (event.event_type in ("task_paused", "task_resumed") and (bg_s >= 0.35 or anc_inter)):
                score -= 0.14

        # Layer 5: 会话延续关系 (对 "继续做 / 测试通过 / 部署完成" 等代词/省主语极关键!)
        same_sess = (t["task_id"] == sess_active_tid) or (event.session_ref in (t.get("session_refs") or ()))
        if same_sess:
            if is_cont or (is_status_evt and len(ev_feat["anchors"]) == 0):
                score += 0.56
                reasons.append("延续当前会话最近活动任务")
            elif is_status_evt:
                score += 0.18
                reasons.append("同一会话")

        # Layer 6: 状态偏好 (活跃任务略优于已完成/取消任务, 但汇报完成仍可关联刚完成任务)
        if t.get("status") in ("in_progress", "todo", "blocked"):
            score += 0.05
        elif t.get("status") == "paused" and not (event.event_type in ("task_paused", "task_resumed") or anc_inter or bg_s >= 0.4):
            score -= 0.15

        # Layer 7: 明确提出新任务时，如果是完全不同交付对象 (例如 "重构官网" vs "首页视频区域")，提高误并门槛
        if event.event_type == "task_requested" and anc_inter and (bg_s + tok_s) < 0.35 and not (t_norm in ev_norm):
            score *= 0.72

        if score > best_score:
            best_score = score
            best_task = t
            best_reasons = reasons

    best_score = max(0.0, min(1.0, best_score))
    if best_task is not None:
        if best_score >= AUTO_LINK_THRESHOLD:
            return best_task["task_id"], "auto_link", best_score, best_reasons
        if best_score >= CANDIDATE_LINK_THRESHOLD:
            return best_task["task_id"], "candidate_link", best_score, best_reasons

    # 无把握匹配 -> 只有用户明确提出的新任务才标记 new_task_candidate; 其他保留为项目/时间线事件
    if event.event_type == "task_requested":
        return "", "new_task_candidate", best_score, ["未匹配到高相似已有任务，建议作为新任务候选"]
    return "", "none", best_score, ["未匹配到明确任务，仅保留在自动追踪时间线"]
