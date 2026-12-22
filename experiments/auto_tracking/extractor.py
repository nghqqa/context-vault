"""Context Vault v0.20.0 (Phase 1 PoC) — 第一层本地确定性规则引擎.

纯 Python 3.9+ 标准库, 零第三方依赖, 完全离线, 支持中英文与非编程场景。
直接复用 v0.19.0 已有模块:
  - tools/cv_progress.py: is_quoted_or_pasted_content
  - tools/cv_export.py: redact_secrets
  - tools/cv_governance.py: _SUPERSEDE_RE, _FILE_RE, _ERROR_RE

关键防误判机制 (非简单关键词匹配):
  1. 结构化分段: 剥离客户端环境标签, 隔离代码块 / 引用块 / 粘贴报告 / 日志与直接发言。
  2. 语用守卫: 区分疑问句 / 假设句 / 将来时 / 建议 / 否定未完成 / 否定需求反转。
  3. 身份与证据分离: 普通文本中的 "测试通过 / all tests passed" 仅记为 agent_report + unverified;
     只有客户端提供的 block_type='tool_result' (origin='tool_structured') 才能产生验证通过/失败。
  4. 非程序员友好: 不依赖 Git/代码/文件名，支持旅行、论文、摄影、学习计划等日常任务。
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path
from typing import Any

# 复用仓库 tools/ 中的既有函数 (只读导入, 不修改任何正式文件)
_TOOLS_DIR = Path(__file__).resolve().parents[2] / "tools"
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from cv_export import redact_secrets  # noqa: E402
from cv_governance import _ERROR_RE, _FILE_RE, _SUPERSEDE_RE  # noqa: E402
from cv_progress import is_quoted_or_pasted_content  # noqa: E402

from schema import EXTRACTOR_VERSION, RawMessage, WorkEvent  # noqa: E402

# ---------------- 客户端元数据包装与引用/粘贴隔离 ----------------

_ENV_BLOCK_RE = re.compile(
    r"<(environment_context|external_browser_tabs|permissions instructions|system_instruction|SYSTEM_MESSAGE)>"
    r"[\s\S]*?</\1>",
    re.IGNORECASE,
)
_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```")
_QUOTED_LEAD_RE = re.compile(
    r"^(?:以下是\s*(?:ai|助手|上一段|之前|别人|同事)?[^\n]{0,20}(?:汇报|总结|回复|报告|输出|内容)[:：]?"
    r"|执行汇报[:：]?|工作汇报[:：]?|任务总结[:：]?|完成情况[:：]?|\[粘贴\]|\[引用\]"
    r"|转发(?:一下)?[:：]?|粘贴自[^\n]{0,30}[:：]?|below is (?:the )?(?:ai|assistant|agent|previous)[^\n]{0,30}[:：]?"
    r"|pasted (?:report|output|log)[:：]?|quoted from[^\n]{0,30}[:：]?|##\s*(?:汇报|总结|完成情况|summary|execution report))",
    re.IGNORECASE,
)
_LOG_LINE_RE = re.compile(
    r"^(?:stdout:|stderr:|traceback \(most recent call last\)|at [\w.$]+\([\w.:]+\)|"
    r"\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}|\[(?:INFO|WARN|ERROR|DEBUG)\]|exit code\s*[:=]?\s*\d+)",
    re.IGNORECASE,
)
_PASTED_TAIL_HINT_RE = re.compile(
    r"(?:^|\n)(?:随后(?:我想问|问一下|请)?|另外请问|顺便请问|另外|请问|顺便问|now my question is|my question:|quick question)[:：]?\s*",
    re.IGNORECASE,
)
_INLINE_QUOTE_RE = re.compile(r"(?:说的是|提到过|原话是|引用一下|之前说过|他写的是|he said|she said|it said|quoted:)\s*[“\"「『]", re.IGNORECASE)

# ---------------- 疑问 / 假设 / 将来 / 否定守卫 ----------------

_QUESTION_TAIL_RE = re.compile(r"[?？]\s*$")
_ZH_QUESTION_RE = re.compile(
    r"(?:什么区别|有何区别|有什么不同|区别在哪|是不是|是否需要|是否必须|是否可以|是否已经|"
    r"为什么|为何|怎么理解|怎么看|怎么做比较好|如何选择|哪一个更好|哪个更合适|"
    r"当前进度|什么进度|做到哪(?:里|儿)了|进展如何|进度怎么样|好了吗|完成了吗|搞定了吗|"
    r"能不能解释|可以解释|有没有办法|必须使用.+吗|一定要.+吗|值得.+吗|需要.+吗$|"
    r"吗[?？。！!]*$|呢[?？]*$)"
)
_EN_QUESTION_RE = re.compile(
    r"^(?:what|why|how|when|where|who|which|is|are|do|does|did|can|could|would|should|will|have|has)\b",
    re.IGNORECASE,
)
_EN_STATUS_Q_RE = re.compile(
    r"\b(?:what(?:'s| is) the (?:current )?(?:status|progress)|any (?:update|progress)|how is .+ going|where are we on|status update)\b",
    re.IGNORECASE,
)
_HYPOTHETICAL_RE = re.compile(
    r"(?:^(?:如果|假如|假设|要是|万一|打个比方|假如我们|如果我们)|"
    r"\b(?:what if|suppose|if we|hypothetically|in theory|just wondering|out of curiosity)\b)",
    re.IGNORECASE,
)
_POLITE_REQUEST_RE = re.compile(
    r"(?:能不能帮我|能否帮我|可以帮我|麻烦(?:你)?(?:帮我)?|请(?!问)(?:你)?(?:帮我)?|"
    r"\b(?:could you|can you|would you)\s+(?:please\s+)?(?:add|create|build|fix|update|write|draft|implement|design|prepare|organize|book|make|check|review|refactor|remove|delete|pause|cancel|resume)\b)",
    re.IGNORECASE,
)
_TENTATIVE_USER_RE = re.compile(
    r"(?:可以试试|试试看|先试一下|也许可以|或许可以|要不要考虑|我在考虑|考虑一下|先不急|回头再说|"
    r"\b(?:maybe try|let's try|might be nice|thinking about|considering|possibly|later we could)\b)",
    re.IGNORECASE,
)
_FUTURE_OR_PLAN_RE = re.compile(
    r"(?:^(?:打算|计划|预计|接下来打算|下一步打算|稍后将|我会|我将|准备先|计划先)|"
    r"准备(?:部署|上线|发布|提交|修改|重构|开始|把)|打算(?:部署|上线|发布|改)|计划(?:部署|上线|发布|做)|"
    r"\b(?:plan(?:ning)? to|going to|gonna|about to|will (?:deploy|implement|start|fix|build|add|ship)|intending to)\b)",
    re.IGNORECASE,
)
_NOT_DONE_NEG_RE = re.compile(
    r"(?:还没(?:有)?(?:完成|做完|修复|修好|通过|上线|部署|搞定|验证|确认)|"
    r"尚未(?:完成|通过|验证|部署|上线|解决|修复)|"
    r"还未(?:完成|通过|验证|部署|上线)|"
    r"未(?:完成|通过|验证|部署|上线)|"
    r"没(?:有)?通过|没有完成|没修好|没有修好|没解决|并不是已完成|不算完成|并非完成|"
    r"\b(?:not (?:yet )?(?:done|completed?|finished|fixed|deployed|passed|verified|ready)|"
    r"haven'?t (?:finished|completed?|fixed|deployed|passed|verified)|"
    r"hasn'?t (?:passed|finished|completed?)|did(?:n'?t| not) pass|tests? (?:are )?still failing)\b)",
    re.IGNORECASE,
)

# ---------------- 用户行为模式 ----------------

_USER_REQ_CHANGE_RE = re.compile(
    r"(?:不需要.{1,20}[，,、\s]*(?:改(?:为|成)|换(?:为|成)|直接|只保留)|"
    r"不用.{1,20}[，,、\s]*(?:改(?:为|成)|换(?:为|成)|直接)|"
    r"取消.{1,16}[，,、\s]*(?:改(?:为|成)|换(?:为|成))|"
    r"不要再.{1,20}[，,、\s]*(?:改(?:为|成)|换(?:为|成))|"
    r"改为|改成|替换为|换成|改用|"
    r"\b(?:instead of|switch(?:ed)? (?:it )?to|change(?:d)? (?:it )?(?:from .+ )?to|replace .+ with|no longer need .+ use)\b)",
    re.IGNORECASE,
)
_USER_RETRACT_RE = re.compile(
    r"(?:不需要(?:了|这个|该功能)?|不用(?:了|做|加)|取消这个需求|去掉这个需求|删掉这个要求|"
    r"不采纳|拒绝(?:这个|该)?方案|别用(?:这个|那个)方案|作废|不再需要|放弃这个方案|撤回(?:这个|刚才的)?要求|"
    r"\b(?:no longer need|don'?t need (?:that|this|accounts?|login)|drop (?:that|this) requirement|"
    r"reject(?:ed)? (?:this|that|the) (?:proposal|plan|option)|scrap (?:that|this)|never ?mind|retract)\b)",
    re.IGNORECASE,
)
_USER_CANCEL_TASK_RE = re.compile(
    r"(?:取消.{0,20}(?:任务|计划|待办|工作)|"
    r"(?:这个|该)(?:任务|计划|事项)(?:不用做了|取消了|不做了|作废)|"
    r"停止(?:做|推进|这个|该)|别做了|不做了|"
    r"\b(?:cancel (?:this|the) (?:[\w-]+\s+){0,4}(?:task|plan|work|migration|item)|drop this task|stop working on|abort (?:this|the))\b)",
    re.IGNORECASE,
)
_USER_PAUSE_RE = re.compile(
    r"(?:暂停|先放一放|先搁置|搁置一下|先停一下|暂缓|封存|等待.{1,16}(?:公告|通知|确认|回复)|"
    r"\b(?:pause (?:this|the)?|put .+ on hold|hold off on|freeze (?:this|the)|shelve (?:this|the)|defer (?:this|the))\b)",
    re.IGNORECASE,
)
_USER_RESUME_RE = re.compile(
    r"(?:恢复(?:推进|这个|该|工作|开发|任务)|重启(?:这个|该|工作|项目|研究)|重新开始(?:这个|该)|解除暂停|继续之前暂停的|"
    r"\b(?:resume (?:this|the|work on)|unpause|restart (?:this|the) (?:task|project|workstream)|pick .+ back up)\b)",
    re.IGNORECASE,
)
_USER_ACCEPT_RE = re.compile(
    r"(?:(?:我)?确认(?:已经)?完成|验收通过|我验收了|确认没问题|(?:没问题[，,]?)?可以(?:正式)?(?:上线|合并|发布|交付|关单)了|"
    r"已(?:经)?确认(?:通过|可用|完成)|就这么定了.*完成|满意[，,]?通过|"
    r"\b(?:i confirm (?:it(?:'s| is) )?(?:done|complete|finished)|accepted|lgtm|approved for release|sign(?:ed)? off|looks good,? ship it)\b)",
    re.IGNORECASE,
)
_USER_CONTINUE_RE = re.compile(
    r"(?:^(?:继续|接着|再继续|往下|顺着)(?:做|处理|推进|完善|改|修|检查|核对|写|执行|吧|这|这个|刚才|上面|上次|一下)|"
    r"继续(?:推进|完成|开发|处理|跟进|核对|修改|编写)|"
    r"\b(?:continue (?:with|working on|the)|keep going(?: with| on)?|go ahead and continue|pick up where|proceed with)\b)",
    re.IGNORECASE,
)
_USER_REQUIREMENT_RE = re.compile(
    r"(?:必须|严禁|禁止|不得|绝不能|务必|硬性要求|需求是|要求|约束是|底线是|一定要(?!.+吗)|不要(?!做|继续|启动|忘记\?)|"
    r"只(?:支持|保留|允许|使用)|全程离线|不依赖|零依赖|"
    r"\b(?:must (?:be|have|support|keep|stay|use)|strictly|never |do not\s+\w+|don'?t\s+(?!know|think|understand|care|worry|need)\w+|"
    r"requirement:|constraint:|needs to be|has to be)\b)",
    re.IGNORECASE,
)
_USER_TASK_REQ_RE = re.compile(
    r"(?:^(?:(?:好|行|ok)[，,]\s*)?(?:那)?(?:也)?(?:先)?(?:帮我|请(?!问)(?:你)?|给我|麻烦|我们需要|我要|我想|我们开始|开始|现在开始|接着请|新增(?:一个)?(?:任务|待办)|"
    r"添加(?:一个)?(?:任务|待办)|创建(?:一个)?(?:任务|待办)|记一下|列一个|安排一下|做(?:一个|一下)|写一个|修一下|修复|实现|优化|重构|设计|整理|制定|筹备|撰写|预订|核对|检查|部署|更新|补充|制作|准备|起草|搭建|接入|改造|清理|迁移)|"
    r"(?:也)?(?:帮我|请(?!问))(?:做|写|修|实现|添加|增加|创建|整理|设计|制定|筹备|撰写|预订|核对|检查|更新|修改|补充|制作|准备|起草|搭建|重构|优化|部署|发布|修复|调查|调研|对比|列)|"
    r"把.{1,28}(?:重新设计|改一下|修改|修复|整理|核对|完善|补上|加上|删掉|去掉|重构|部署|发布|上线|迁移|优化|写好|做完|完成)|"
    r"\b(?:(?:could you|can you|would you)\s+(?:please\s+)?(?:add|create|build|fix|update|write|draft|implement|design|prepare|organize|book|make|check|review|refactor|set up|plan|research|deploy)|"
    r"please\s+(?:add|create|build|fix|update|write|draft|implement|design|prepare|organize|book|make|check|review|refactor|set up|plan|research|deploy)|"
    r"let'?s\s+(?:start|build|create|write|draft|design|implement|fix|refactor|plan|prepare|organize|add|update|research|review)|"
    r"(?:create|add)\s+(?:a\s+)?(?:task|todo|item)|need to (?:build|fix|add|write|draft|book|prepare|organize|design|update|implement|check|review)|"
    r"i want to (?:build|write|plan|prepare|organize|learn|design|create|start|fix|book)|"
    r"^(?:implement|fix|build|add|create|draft|write|plan|organize|book|design|refactor|update|prepare|review|research)\s+\w+)\b)",
    re.IGNORECASE,
)

# ---------------- AI 行为模式 ----------------

_AI_PROPOSAL_RE = re.compile(
    r"(?:(?:我)?建议(?:下一步|先|可以|我们|引入|采用|重构|改用|增加)?|可以考虑|推荐使用|推荐方案|备选方案|供你选择|是否希望我|如果你同意|"
    r"待你确认后再|需要你确认(?:是否|后)|"
    r"\b(?:i (?:suggest|recommend|propose)|we could|consider (?:adding|using|refactoring)|option \d+|would you like me to|if you approve|pending your approval|let me know if you want)\b)",
    re.IGNORECASE,
)
_AI_NEXT_STEP_RE = re.compile(
    r"(?:下一步(?:计划|建议|可以|需要|是)?|接下来(?:可以|需要|我会|将|计划)?|后续(?:待办|步骤|建议)|"
    r"\b(?:next steps?|up next|follow[- ]up|after that we should)\b)",
    re.IGNORECASE,
)
_AI_BLOCKED_RE = re.compile(
    r"(?:(?:当前)?(?:被)?阻塞|卡住(?:了)?|无法继续|缺少(?:测试环境|凭据|密钥|权限|配置|依赖|接口|账号|数据)|"
    r"等待(?:外部|公告|确认|审批|凭据|依赖|回复|用户)|没有权限|权限不足|被拒绝访问|端口被占用|"
    r"\b(?:blocked(?: by| on)?|stuck on|cannot proceed|can'?t proceed|missing (?:credentials|key|token|config|permission|env)|"
    r"waiting (?:for|on) (?:approval|credentials|announcement|user|external|api)|permission denied|rate[- ]?limited)\b)",
    re.IGNORECASE,
)
_AI_FAIL_RE = re.compile(
    r"(?:仍然失败|还是失败|失败(?:了)?|报错|出错|超时|行不通|无效|死路|踩坑|没起作用|未能通过|没有通过|构建失败|测试失败|部署失败|"
    r"\b(?:failed|failing|still fails?|timed? out|didn'?t work|dead end|error:|exception:|crash(?:ed)?|build failed|tests? failed|deployment failed|401|403|404|500)\b)",
    re.IGNORECASE,
)
_AI_DECISION_RE = re.compile(
    r"(?:决定采用|确定使用|已决定|最终决定|选定方案|结论是|敲定|"
    r"\b(?:decided to|we(?:'ve| have)? decided|final decision|settled on|conclusion:|going with)\b)",
    re.IGNORECASE,
)
_AI_STARTED_RE = re.compile(
    r"(?:(?:我)?(?:现在|已)?开始(?:分析|执行|实现|编写|修改|修复|整理|设计|排查|处理|构建|测试|调研)|正在(?:分析|处理|实现|编写|修改|修复|排查|构建|运行)|"
    r"\b(?:starting|i(?:'ll| will) start|beginning|currently working on|working on|analyzing|investigating|implementing)\b)",
    re.IGNORECASE,
)
_AI_COMPLETE_RE = re.compile(
    r"(?:(?:已经|已)(?:全部)?(?:完成|实现|修复|修好|部署|上线|发布|提交|合并|交付|创建|生成|整理好|写好|做好|预订|订好|搞定)|"
    r"已(?:修改|更新|整理|编写|修复|处理)完毕|"
    r"全部(?:完成|搞定|上线|交付)|均已(?:完成|通过|修复|部署)|"
    r"\b(?:completed|done|finished|deployed|shipped|released|merged|committed|delivered|implemented|resolved|all set|fixed (?:the|all)|successfully (?:built|deployed|created|updated|completed))\b)",
    re.IGNORECASE,
)
_AI_PARTIAL_RE = re.compile(
    r"(?:(?:完成|实现|做完|写好)(?:了)?(?:部分|初版|初稿|初步|草稿|一半|第一阶段|布局|框架|骨架|原型)|"
    r"(?:初版|初稿)(?:已就绪|已写好|完成|好了)|草稿已完成|目前进展|已完成.{1,20}(?:部分|初版|初稿|布局|框架|草稿)|进展到|阶段性|"
    r"\b(?:partially (?:done|completed?)|first draft(?: of [\w\s-]+)?(?: is ready)?|draft of|initial version|work in progress|wip|made progress|finished the (?:layout|draft|scaffold|outline|first part)|drafted)\b)",
    re.IGNORECASE,
)
_AI_TEXT_VERIFY_CLAIM_RE = re.compile(
    r"(?:测试(?:均已|全部|已)?通过|所有测试通过|验证(?:均已|已)?通过|构建成功|回归通过|实测通过|全部变绿|"
    r"\b(?:all )?tests? (?:have )?passed|tests? (?:are )?green|verified (?:successfully|and passing)|build succeeded|checks? passed|ci passed)\b",
    re.IGNORECASE,
)

# ---------------- 结构化工具输出解析 (仅 block_type=='tool_result') ----------------

_TOOL_EXIT_RE = re.compile(r"(?:exit[_\s-]?code|returncode|exit status)\s*[:=]?\s*(-?\d+)", re.IGNORECASE)
_TOOL_PYTEST_FAIL_RE = re.compile(r"\b(\d+)\s+failed\b|\bFAIL(?:ED|URE)?\b|AssertionError|ERR_[A-Z_]+|error\[E\d+\]", re.IGNORECASE)
_TOOL_PYTEST_PASS_RE = re.compile(r"\b(\d+)\s+passed\b|\bOK\s*\(\d+|\b0\s+failed\b|build succeeded|compiled successfully|successfully built", re.IGNORECASE)
_TOOL_GIT_COMMIT_RE = re.compile(r"\[[\w./-]+\s+[0-9a-f]{7,40}\]\s+(.+)", re.IGNORECASE)
_TOOL_DEPLOY_OK_RE = re.compile(r"(?:deployed|deployment succeeded|published to|live at)\s+", re.IGNORECASE)
_TOOL_FILE_GEN_RE = re.compile(r"(?:created|wrote|written|generated)\s+(?:file\s+)?[\w./\\-]+\.(?:py|js|ts|md|html|json|pdf|mp4|csv|pptx)", re.IGNORECASE)


def _sha24(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8", errors="replace")).hexdigest()[:24]


def _clean_text(s: str) -> str:
    cleaned, _ = redact_secrets(str(s or ""))
    return " ".join(cleaned.split())


def _short_summary(text: str, limit: int = 96) -> str:
    s = _clean_text(text)
    return (s[: limit - 1] + "…") if len(s) > limit else s


def _band(conf: float) -> str:
    if conf >= 0.82:
        return "high"
    if conf >= 0.58:
        return "medium"
    return "low"


def strip_env_wrappers(raw: str) -> str:
    """剥离客户端自动注入的系统/环境包装块。"""
    s = str(raw or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = _ENV_BLOCK_RE.sub("", s).strip()
    if s.startswith(("# AGENTS.md instructions", "<permissions instructions")):
        return ""
    return s


def segment_message(raw: str, role: str) -> list[tuple[str, bool, str]]:
    """将单条消息拆分为 (text, is_quoted_or_pasted, seg_reason) 片段列表。

    保护: 即使在同一条 user 消息中混有粘贴报告和尾随提问 ("当前进度？"),
    也会分别隔离评估，防止粘贴内容污染直接指令。
    """
    txt = strip_env_wrappers(raw)
    if not txt:
        return []
    # 如果整段被判定为引用/粘贴且不含尾随明确提问
    segments: list[tuple[str, bool, str]] = []

    # 1) 先切分围栏代码块
    pos = 0
    non_code_parts: list[str] = []
    for m in _FENCED_CODE_RE.finditer(txt):
        before = txt[pos:m.start()].strip()
        if before:
            non_code_parts.append(before)
        code = m.group(0).strip()
        if code:
            segments.append((code, True, "围栏代码块"))
        pos = m.end()
    tail = txt[pos:].strip()
    if tail:
        non_code_parts.append(tail)

    if not non_code_parts:
        return segments

    body = "\n".join(non_code_parts).strip()

    # 2) user 角色下检测明确报告抬头或粘贴块 + 尾随用户提问
    if role == "user":
        lines = [ln for ln in body.splitlines() if ln.strip()]
        quote_lines = [ln for ln in lines if ln.strip().startswith(">")]
        plain_lines = [ln for ln in lines if not ln.strip().startswith(">")]
        if quote_lines:
            segments.append(("\n".join(quote_lines), True, "Markdown 引用块"))
            body = "\n".join(plain_lines).strip()
            if not body:
                return segments

        # 检测纯日志行
        log_lines = [ln for ln in body.splitlines() if _LOG_LINE_RE.match(ln.strip())]
        if lines and len(log_lines) >= max(2, int(len(body.splitlines()) * 0.5)):
            segments.append((body, True, "执行日志/工具输出"))
            return segments

        # 检测明确粘贴报告抬头
        if _QUOTED_LEAD_RE.search(body[:160]) or is_quoted_or_pasted_content(body):
            m_tail = _PASTED_TAIL_HINT_RE.search(body)
            if m_tail and m_tail.start() > 10:
                head = body[:m_tail.start()].strip()
                user_tail = body[m_tail.end():].strip()
                if head:
                    segments.append((head, True, "粘贴的历史报告/引用内容"))
                if user_tail:
                    segments.extend(_split_clauses(user_tail, False, ""))
                return segments
            segments.append((body, True, "复用 cv_progress 识别为引用/粘贴/报告"))
            return segments

        # 检测行内引述他人话语 "他说的是“...”"
        if _INLINE_QUOTE_RE.search(body):
            # 若仅有引述无新命令
            stripped_quotes = re.sub(r"[“\"「『][^”\"」』]{4,}[”\"」』]", "", body).strip()
            if len(stripped_quotes) < 12 or _QUESTION_TAIL_RE.search(stripped_quotes):
                segments.append((body, True, "行内引述历史或他人发言"))
                return segments

    # 3) 按句切分直接发言 (保留语义完整性)
    segments.extend(_split_clauses(body, False, ""))
    return segments


def _split_clauses(body: str, is_quoted: bool, reason: str) -> list[tuple[str, bool, str]]:
    # 先按换行与中文/英文句末标点切分，保留较短有意义句子
    raw_parts = re.split(r"(?:\r?\n)+|(?<=[。！？!?；;])\s*", body)
    out: list[tuple[str, bool, str]] = []
    for p in raw_parts:
        s = re.sub(r"^[-*•·\d]+[.、)）]\s*", "", p.strip()).strip()
        if len(s) >= 2:
            out.append((s, is_quoted, reason))
    return out


def _is_question(clause: str) -> bool:
    s = clause.strip()
    if _POLITE_REQUEST_RE.search(s):
        return False
    if _EN_STATUS_Q_RE.search(s):
        return True
    if _ZH_QUESTION_RE.search(s):
        return True
    if _QUESTION_TAIL_RE.search(s):
        return True
    if _EN_QUESTION_RE.search(s) and ("?" in s or " or " in s.lower() or "difference" in s.lower()):
        return True
    return False


def _make_event(
    msg: RawMessage,
    msg_uid: str,
    clause_idx: int,
    event_type: str,
    origin: str,
    summary: str,
    excerpt: str,
    confidence: float,
    reasons: list[str],
    *,
    is_quoted: bool = False,
    is_text_claim_only: bool = False,
    suggested_exec_status: str | None = None,
    verification_status: str = "unverified",
    raw_flags: list[str] | None = None,
) -> WorkEvent:
    idem = _sha24(f"{EXTRACTOR_VERSION}|{msg.project_id}|{msg_uid}|{clause_idx}|{event_type}")
    ev_id = "ev_" + idem[:16]
    # 永远不得由规则引擎直接确认用户审阅或验收!
    return WorkEvent(
        event_id=ev_id,
        idempotency_key=idem,
        message_uid=msg_uid,
        project_id=msg.project_id,
        session_ref=msg.session_ref,
        snapshot_id=msg.snapshot_id,
        block_idx=msg.block_idx,
        clause_idx=clause_idx,
        agent=msg.agent,
        ts=msg.ts,
        event_type=event_type,
        origin=origin,
        summary=_short_summary(summary),
        excerpt=_clean_text(excerpt)[:360],
        confidence=max(0.0, min(1.0, confidence)),
        confidence_band=_band(confidence),
        reasons=reasons,
        is_quoted_or_pasted=is_quoted,
        is_text_claim_only=is_text_claim_only,
        suggested_exec_status=suggested_exec_status,
        verification_status=verification_status,
        review_status="pending",
        acceptance_status="pending",
        raw_flags=raw_flags or [],
    )


def _extract_tool_result(msg: RawMessage, msg_uid: str) -> list[WorkEvent]:
    """仅处理客户端提供的真实结构化 tool_result 块 (origin='tool_structured')."""
    raw = str(msg.content or "")
    tool_name = str(msg.tool_name or msg.meta.get("tool_name") or "tool")
    is_err = bool(msg.is_error or msg.meta.get("is_error"))
    exit_code: int | None = None
    if "exit_code" in msg.meta and isinstance(msg.meta["exit_code"], int):
        exit_code = msg.meta["exit_code"]
    else:
        m_ex = _TOOL_EXIT_RE.search(raw)
        if m_ex:
            try:
                exit_code = int(m_ex.group(1))
            except ValueError:
                exit_code = None

    has_fail_marker = bool(_TOOL_PYTEST_FAIL_RE.search(raw) or _ERROR_RE.search(raw))
    has_pass_marker = bool(_TOOL_PYTEST_PASS_RE.search(raw))
    m_commit = _TOOL_GIT_COMMIT_RE.search(raw)
    has_deploy = bool(_TOOL_DEPLOY_OK_RE.search(raw))
    has_file = bool(_TOOL_FILE_GEN_RE.search(raw))

    events: list[WorkEvent] = []
    failed = is_err or (exit_code is not None and exit_code != 0) or (has_fail_marker and not has_pass_marker)
    # 若同时出现 "1 failed, 12 passed" 则仍是失败!
    if re.search(r"\b[1-9]\d*\s+failed\b", raw, re.IGNORECASE):
        failed = True

    if failed:
        why = [f"结构化工具返回 ({tool_name})"]
        if is_err:
            why.append("is_error=true")
        if exit_code is not None and exit_code != 0:
            why.append(f"exit_code={exit_code}")
        if has_fail_marker:
            why.append("输出含失败/异常标记")
        events.append(_make_event(
            msg, msg_uid, 0, "verification_recorded", "tool_structured",
            f"工具验证失败 ({tool_name}): {_short_summary(raw, 68)}",
            raw, 0.96, why,
            suggested_exec_status="blocked" if "permission" in raw.lower() else None,
            verification_status="failed",
            raw_flags=["tool_failed"],
        ))
        events.append(_make_event(
            msg, msg_uid, 1, "failure_reported", "tool_structured",
            f"工具执行失败 ({tool_name})",
            raw, 0.90, why,
            verification_status="failed",
            raw_flags=["tool_failed"],
        ))
        return events

    if m_commit:
        events.append(_make_event(
            msg, msg_uid, 0, "task_progressed", "tool_structured",
            f"Git 提交: {m_commit.group(1).strip()[:72]}",
            raw, 0.88, [f"结构化工具返回 ({tool_name})", "匹配 Git 提交回显"],
            verification_status="evidence_recorded",
            raw_flags=["git_commit"],
        ))
        return events

    if has_pass_marker and (exit_code in (None, 0)) and not is_err:
        events.append(_make_event(
            msg, msg_uid, 0, "verification_recorded", "tool_structured",
            f"工具验证通过 ({tool_name}): {_short_summary(raw, 64)}",
            raw, 0.95, [f"结构化工具返回 ({tool_name})", "is_error=false / exit=0", "含测试或构建通过输出"],
            verification_status="passed",
            raw_flags=["tool_passed"],
        ))
        return events

    if has_deploy and not is_err and (exit_code in (None, 0)):
        events.append(_make_event(
            msg, msg_uid, 0, "completion_reported", "tool_structured",
            f"工具记录部署成功 ({tool_name})",
            raw, 0.88, [f"结构化工具返回 ({tool_name})", "匹配部署输出"],
            verification_status="evidence_recorded",
            raw_flags=["tool_deploy"],
        ))
        return events

    if has_file and not is_err:
        events.append(_make_event(
            msg, msg_uid, 0, "task_progressed", "tool_structured",
            f"工具生成文件 ({tool_name}): {_short_summary(raw, 64)}",
            raw, 0.72, [f"结构化工具返回 ({tool_name})", "匹配文件写入回显"],
            verification_status="evidence_recorded",
            raw_flags=["tool_file_write"],
        ))
    return events


def compute_message_uid(msg: RawMessage) -> str:
    norm = _clean_text(msg.content)
    fp = _sha24(f"{msg.role}|{msg.block_type}|{int(bool(msg.is_error))}|{norm}")
    return f"{msg.session_ref}:{msg.block_idx}:{fp[:12]}"


def extract_events_from_message(msg: RawMessage) -> tuple[list[WorkEvent], dict[str, Any]]:
    """从单条消息提取候选工作事件 + 可解释诊断信息 (供评测与 UI '为什么识别成这项工作')."""
    msg_uid = compute_message_uid(msg)
    diag: dict[str, Any] = {
        "message_uid": msg_uid,
        "skipped_reason": "",
        "segments_count": 0,
        "has_quoted": False,
        "has_question": False,
        "is_tool": False,
    }

    if msg.block_type == "tool_call" or msg.block_type == "compaction" or msg.block_type == "thinking":
        diag["skipped_reason"] = f"忽略非结论块 ({msg.block_type})"
        return [], diag

    if msg.block_type == "tool_result" or msg.role == "tool":
        diag["is_tool"] = True
        evs = _extract_tool_result(msg, msg_uid)
        if not evs:
            diag["skipped_reason"] = "工具结果无显著验证/提交/失败信号"
        return evs, diag

    role = "assistant" if msg.block_type == "agent_message" else str(msg.role or "").lower()
    if role not in ("user", "assistant"):
        diag["skipped_reason"] = f"忽略角色 ({role})"
        return [], diag

    segs = segment_message(msg.content, role)
    diag["segments_count"] = len(segs)
    if not segs:
        diag["skipped_reason"] = "空白或客户端系统包装消息"
        return [], diag

    events: list[WorkEvent] = []
    skipped_reasons: list[str] = []

    for c_idx, (seg_txt, is_quoted, seg_reason) in enumerate(segs):
        s = seg_txt.strip()
        if not s:
            continue

        # 粘贴 / 引用 / 代码块 -> 严禁升级为用户任务或验收!
        if is_quoted:
            diag["has_quoted"] = True
            if role == "user":
                skipped_reasons.append(f"隔离引用/粘贴片段 ({seg_reason})")
                # 如果粘贴的内容像 AI 汇报/完成声明，仅作为低置信 user_pasted 历史摘录，不升级为指令/要求/验收
                if _AI_COMPLETE_RE.search(s) or _AI_TEXT_VERIFY_CLAIM_RE.search(s) or _QUOTED_LEAD_RE.search(s[:160]):
                    events.append(_make_event(
                        msg, msg_uid, c_idx, "completion_reported", "user_pasted",
                        f"历史粘贴报告（非新指令）: {_short_summary(s, 64)}",
                        s, 0.35, [seg_reason, "不视为用户新指令、需求或验收"],
                        is_quoted=True, is_text_claim_only=True,
                        verification_status="unverified",
                        raw_flags=["quoted_or_pasted"],
                    ))
            continue

        # -------- User 直接发言 --------
        if role == "user":
            if _HYPOTHETICAL_RE.search(s):
                diag["has_question"] = True
                skipped_reasons.append("假设性讨论，不创建任务")
                continue

            if _is_question(s):
                diag["has_question"] = True
                skipped_reasons.append("普通提问/进度查询，不创建任务")
                continue

            # 1) 明确取消任务 (优先于普通否定)
            if _USER_CANCEL_TASK_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_cancelled", "user_direct",
                    s, s, 0.89, ["用户明确取消任务", "不含疑问/假设守卫"],
                    suggested_exec_status="cancelled",
                ))
                continue

            # 2) 需求反转 / 变更 (例如 "不需要账号登录，改为免注册")
            if _USER_REQ_CHANGE_RE.search(s) or (
                _SUPERSEDE_RE.search(s) and re.search(r"不需要|不用|不再|不要|改为|改成|instead of|no longer|switch to", s, re.IGNORECASE)
            ):
                # 同一句若明确包含旧要求否定 + 新要求，保留为 requirement_changed (高置信候选)
                events.append(_make_event(
                    msg, msg_uid, c_idx, "requirement_changed", "user_direct",
                    s, s, 0.88, ["用户明确变更/替代原有要求", "将关联历史要求标为待替代并保留记录"],
                    raw_flags=["supersedes"],
                ))
                continue

            # 3) 明确撤回 / 否定要求或拒绝方案
            if _USER_RETRACT_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "requirement_retracted", "user_direct",
                    s, s, 0.85, ["用户明确否定或撤回要求/方案"],
                    raw_flags=["retracted"],
                ))
                continue

            # 4) 明确暂停
            if _USER_PAUSE_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_paused", "user_direct",
                    s, s, 0.88, ["用户明确要求暂停/搁置/封存"],
                    suggested_exec_status="paused",
                ))
                continue

            # 5) 明确恢复 (注意: assisted/auto 模式仍需保护已暂停项目不静默重启!)
            if _USER_RESUME_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_resumed", "user_direct",
                    s, s, 0.86, ["用户明确提及恢复/重启", "若目标工作线已暂停，仍需二次确认"],
                    suggested_exec_status="in_progress",
                ))
                continue

            # 6) 疑似用户验收确认 (仍需 UI 按钮确认, review_status 恒为 pending!)
            if _USER_ACCEPT_RE.search(s) and not _NOT_DONE_NEG_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "acceptance_confirmed", "user_direct",
                    s, s, 0.80, ["用户直接表达验收/确认通过", "规则引擎仅生成待确认候选，永不伪造最终验收"],
                    suggested_exec_status="done",
                    raw_flags=["acceptance_candidate"],
                ))
                continue

            # 7) 试探性/不确定表述 -> 仅 proposal，不当作已批准任务
            if _TENTATIVE_USER_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_proposed", "user_direct",
                    s, s, 0.62, ["试探性表述，不等同于正式任务或批准"],
                    raw_flags=["tentative"],
                ))
                continue

            # 8) 继续既有任务 (不得创建重复待办!)
            if _USER_CONTINUE_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_started", "user_direct",
                    s, s, 0.84, ["用户要求继续现有工作", "应关联已有活动任务而非新建重复待办"],
                    suggested_exec_status="in_progress",
                    raw_flags=["continue_cue"],
                ))
                continue

            # 9) 明确提出新任务
            if _USER_TASK_REQ_RE.search(s):
                has_obj = bool(_FILE_RE.search(s)) or len(_clean_text(s)) >= 6
                conf = 0.86 if has_obj else 0.72
                # 纯约束句如 "请不要使用第三方库" 或 "增加X，要求Y" 优先归入 requirement_added
                if _USER_REQUIREMENT_RE.search(s) and re.search(r"不要|禁止|严禁|必须|不得|零依赖|全程离线|要求|don'?t|never|must", s, re.IGNORECASE):
                    events.append(_make_event(
                        msg, msg_uid, c_idx, "requirement_added", "user_direct",
                        s, s, 0.85, ["用户明确提出约束/要求"],
                    ))
                else:
                    # 将来条件句降置信
                    if _FUTURE_OR_PLAN_RE.search(s) or "如果" in s or "if " in s.lower():
                        conf = 0.56
                        events.append(_make_event(
                            msg, msg_uid, c_idx, "task_proposed", "user_direct",
                            s, s, conf, ["含将来/条件语态，降级为候选建议"],
                            raw_flags=["conditional_or_future"],
                        ))
                    else:
                        events.append(_make_event(
                            msg, msg_uid, c_idx, "task_requested", "user_direct",
                            s, s, conf, ["用户直接提出可执行任务", "通过疑问/假设/引用守卫"],
                            suggested_exec_status="todo",
                        ))
                continue

            # 10) 用户明确要求/约束
            if _USER_REQUIREMENT_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "requirement_added", "user_direct",
                    s, s, 0.83, ["用户直接提出需求/约束"],
                ))
                continue

            skipped_reasons.append("普通陈述或讨论，未命中任务/状态信号")
            continue

        # -------- Assistant 发言 --------
        # 疑问结尾 (如 AI 反问 "需要我继续吗？") 不算执行事件
        if _QUESTION_TAIL_RE.search(s) and not _AI_BLOCKED_RE.search(s):
            skipped_reasons.append("AI 追问/等待用户选择")
            continue

        # 1) 否定未完成守卫: "测试尚未通过 / 还没完成" -> failure 或跳过，绝不记完成!
        if _NOT_DONE_NEG_RE.search(s):
            if _AI_FAIL_RE.search(s) or "通过" in s or "pass" in s.lower():
                events.append(_make_event(
                    msg, msg_uid, c_idx, "failure_reported", "agent_report",
                    s, s, 0.78, ["检测到否定未完成/未通过表述，禁止误判为完成"],
                    verification_status="failed" if re.search(r"失败|fail", s, re.IGNORECASE) else "unverified",
                    raw_flags=["negated_completion"],
                ))
            else:
                skipped_reasons.append("否定未完成表述，不标记完成")
            continue

        # 2) AI 建议/提议 (绝不升级为 task_requested!)
        if _AI_PROPOSAL_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "task_proposed", "agent_proposal",
                s, s, 0.84, ["AI 提出的建议，未获用户批准，不得升级为已授权任务"],
                raw_flags=["unapproved_proposal"],
            ))
            continue

        # 3) AI 阻塞
        if _AI_BLOCKED_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "task_blocked", "agent_report",
                s, s, 0.85, ["AI 汇报遇到阻塞或缺少外部依赖/凭据"],
                suggested_exec_status="blocked",
            ))
            continue

        # 4) AI 报告失败
        if _AI_FAIL_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "failure_reported", "agent_report",
                s, s, 0.83, ["AI 汇报执行失败/报错/死路"],
                verification_status="unverified",
                raw_flags=["text_claim_only"],
            ))
            continue

        # 5) 将来时/计划 ("准备部署 / plan to deploy") != 已完成!
        if _FUTURE_OR_PLAN_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "next_step_suggested", "agent_proposal",
                s, s, 0.78, ["将来时/计划表述，不代表已执行完成"],
                raw_flags=["future_tense"],
            ))
            continue

        # 6) AI 文本声称 "测试通过 / all tests passed" -> 标记 is_text_claim_only=True, unverified!
        if _AI_TEXT_VERIFY_CLAIM_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "completion_reported", "agent_report",
                s, s, 0.80,
                ["AI 普通文本声称测试/验证通过", "非结构化工具结果，严禁直接作为独立验证证据"],
                is_text_claim_only=True,
                verification_status="unverified",
                raw_flags=["text_verify_claim_unverified"],
            ))
            continue

        # 7) AI 部分进展 (优先于全量完成)
        if _AI_PARTIAL_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "task_progressed", "agent_report",
                s, s, 0.82, ["AI 汇报部分或阶段性进展"],
                suggested_exec_status="in_progress",
                verification_status="unverified",
                raw_flags=["partial_progress"],
            ))
            continue

        # 8) AI 汇报完成
        if _AI_COMPLETE_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "completion_reported", "agent_report",
                s, s, 0.82,
                ["AI 汇报已完成（尚未附独立工具验证或用户验收）"],
                is_text_claim_only=True,
                suggested_exec_status="done",
                verification_status="unverified",
                raw_flags=["ai_completion_claim"],
            ))
            continue

        # 9) AI 下一步建议
        if _AI_NEXT_STEP_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "next_step_suggested", "agent_proposal",
                s, s, 0.80, ["AI 提议的下一步计划"],
            ))
            continue

        # 10) AI 候选决定
        if _AI_DECISION_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "decision_made", "agent_report",
                s, s, 0.72, ["AI 归纳的候选决定，需用户确认"],
            ))
            continue

        # 11) AI 开始执行
        if _AI_STARTED_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "task_started", "agent_report",
                s, s, 0.78, ["AI 宣称开始处理任务"],
                suggested_exec_status="in_progress",
            ))
            continue

        skipped_reasons.append("普通 AI 说明文字")

    if not events and skipped_reasons:
        diag["skipped_reason"] = "; ".join(dict.fromkeys(skipped_reasons))
    return events, diag
