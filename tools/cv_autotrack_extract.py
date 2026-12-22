"""Context Vault v0.20.0 自动工作追踪 — 第一层本地确定性规则提取器.

纯 Python 3.9+ 标准库, 零第三方依赖, 完全离线, 支持中英文与非编程场景。
复用现有模块:
  - cv_export: redact_secrets, infer_codex_tool_status
  - cv_governance: _ERROR_RE, _FILE_RE, _SUPERSEDE_RE
  - cv_progress: is_quoted_or_pasted_content

通用防误判机制 (禁止针对特定样本堆正则):
  1. 结构化分段: 剥离客户端系统标签, 隔离代码块 / 引用块 / 单行或多行日志 / 粘贴报告与直接发言。
  2. 语用守卫: 区分可行性提问 ("Can we ...?") 与礼貌指令 ("Can you fix ...?"), 假设句, 将来时与否定未完成。
  3. 部分完成 vs 全部完成: 基于草稿/大纲/初版修饰语及句内未完成转折从句降级为 task_progressed。
  4. 身份与证据分离: 普通文本完成/测试通过声明仅记为 agent_report + unverified;
     仅真实 tool_result 块解析 exit_code/is_error 产生验证状态; 缺失状态严格保留 unknown。
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from cv_autotrack_schema import EXTRACTOR_VERSION, RawMessage, WorkEvent
from cv_export import infer_codex_tool_status, redact_secrets
from cv_governance import _ERROR_RE, _FILE_RE, _SUPERSEDE_RE
from cv_progress import is_quoted_or_pasted_content

# ---------------- 环境包装 / 引用 / 日志 / 代码隔离 ----------------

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
    r"\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}|\[(?:INFO|WARN|WARNING|ERROR|DEBUG|TRACE)\]|"
    r"exit code\s*[:=]?\s*-?\d+|(?:INFO|WARN|ERROR|DEBUG):\s)",
    re.IGNORECASE,
)
_SINGLE_LOG_ECHO_RE = re.compile(
    r"^(?:stdout:|stderr:|\[(?:INFO|WARN|WARNING|ERROR|DEBUG|TRACE)\]|exit code\s*[:=]?\s*-?\d+|"
    r"\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2})",
    re.IGNORECASE,
)
_TODO_CODE_LINE_RE = re.compile(r"^(?:#|//|/\*|\*|--|<!--)\s*(?:TODO|FIXME|HACK|XXX)[:：\s]", re.IGNORECASE)
_PASTED_TAIL_HINT_RE = re.compile(
    r"(?:^|\n)(?:随后(?:我想问|问一下|请)?|另外请问|顺便请问|另外|请问|顺便问|"
    r"now my question is|my question:|quick question)[:：]?\s*",
    re.IGNORECASE,
)
_INLINE_QUOTE_RE = re.compile(
    r"(?:说的是|提到过|原话是|引用一下|之前说过|他写的是|he said|she said|it said|quoted:)\s*[“\"「『]",
    re.IGNORECASE,
)

# ---------------- 语用守卫 (疑问 / 假设 / 试探 / 将来 / 否定) ----------------

_PROMPT_REQ_RE = re.compile(
    r"(?:(?:给我|帮我|麻烦|能不能|能否|可不可以)?(?:写|发|来|出|准备|给)(?:一个|个|段|份|条)?[^\n。！？?!]{0,28}(?:提示词|prompt)|"
    r"(?:提示词|prompt)(?:怎么写|发我|给我)|"
    r"\b(?:send|give|write|draft|share)\s+(?:me\s+)?(?:a|an|the)?\s*(?:[\w-]+\s+){0,4}prompt\b|"
    r"\bprompt\s+(?:for|to)\s+(?:ask|draft|polish|summarize|compress|generate|review|explain)\b)",
    re.IGNORECASE,
)
_READ_ONLY_CHECK_RE = re.compile(
    r"(?:(?:帮我|请)?检[査查][^。！？?!]{0,24}(?:看会不会|漏没漏|有没有漏|对不对|行不行|是不是)|"
    r"(?:贴出来|发出来)看看|"
    r"\b(?:check|verify|see)\s+if\s+)",
    re.IGNORECASE,
)
_QUESTION_TAIL_RE = re.compile(r"[?？]\s*$")
_ZH_QUESTION_RE = re.compile(
    r"(?:什么区别|有何区别|有什么不同|区别在哪|是不是|是否需要|是否必须|是否可以|是否已经|是否支持|"
    r"为什么|为何|怎么理解|怎么看|怎么做比较好|如何选择|哪一个更好|哪个更合适|"
    r"当前进度|什么进度|做到哪(?:里|儿)了|进展如何|进度怎么样|好了吗|完成了吗|搞定了吗|"
    r"能不能解释|可以解释|有没有办法|必须使用.+吗|一定要.+吗|值得.+吗|需要.+吗$|"
    r"可不可以|要不要|能不能(?!帮我)|吗[?？。！!]*$|呢[?？]*$)"
)
_EN_INTERROGATIVE_LEAD_RE = re.compile(
    r"^(?:what|why|how|when|where|who|which|is|are|was|were|do|does|did|can|could|would|should|shall|may|might|will|have|has)\b",
    re.IGNORECASE,
)
_EN_FEASIBILITY_Q_RE = re.compile(
    r"^(?:can|could|should|would|shall|may|might|do|does|did|is|are|have|has|will)\s+"
    r"(?:we|i|it|this|that|they|there|the\s+\w+)\b",
    re.IGNORECASE,
)
_EN_STATUS_Q_RE = re.compile(
    r"\b(?:what(?:'s| is) the (?:current )?(?:status|progress)|any (?:update|progress)|"
    r"how is .+ going|where are we on|status update)\b",
    re.IGNORECASE,
)
_HYPOTHETICAL_RE = re.compile(
    r"(?:^(?:如果|假如|假设|要是|万一|打个比方|假如我们|如果我们)|"
    r"\b(?:what if|suppose|if we|hypothetically|in theory|just wondering|out of curiosity)\b)",
    re.IGNORECASE,
)
_POLITE_REQUEST_RE = re.compile(
    r"(?:能不能帮我|能否帮我|可以帮我|麻烦(?:你)?(?:帮我)?|请(?!问)(?:你)?(?:帮我)?|"
    r"\b(?:could you|can you|would you)\s+(?:please\s+)?(?:add|create|build|fix|update|write|draft|implement|design|"
    r"prepare|organize|book|make|check|review|refactor|remove|delete|pause|cancel|resume|investigate|help|set up)\b)",
    re.IGNORECASE,
)
_TENTATIVE_USER_RE = re.compile(
    r"(?:可以试试|试试看|先试一下|也许可以|或许可以|要不要考虑|我在考虑|考虑一下|先不急|回头再说|"
    r"\b(?:maybe try|let's try|might be nice|thinking about|considering|possibly|later we could)\b)",
    re.IGNORECASE,
)
_FUTURE_OR_PLAN_RE = re.compile(
    r"(?:^(?:打算|计划|预计|接下来打算|下一步打算|稍后将|我会|我将|准备先|计划先)|"
    r"准备(?:部署|上线|发布|提交|修改|重构|开始|把|加入|补上|完善)|打算(?:部署|上线|发布|改|做)|计划(?:部署|上线|发布|做)|"
    r"\b(?:plan(?:ning)? to|going to|gonna|about to|will (?:deploy|implement|start|fix|build|add|ship)|intending to)\b)",
    re.IGNORECASE,
)
_NOT_DONE_NEG_RE = re.compile(
    r"(?:还没(?:有)?(?:完成|做完|修复|修好|通过|上线|部署|搞定|验证|确认|测试|做|写|配)|"
    r"尚未(?:完成|通过|验证|部署|上线|解决|修复|测试|发布)|"
    r"还未(?:完成|通过|验证|部署|上线|测试|配)|"
    r"暂未(?:完成|通过|验证|部署|上线|测试|实测|支持)|"
    r"未(?:完成|通过|验证|部署|上线)|"
    r"没(?:有)?通过|没有完成|没修好|没有修好|没解决|并不是已完成|不算完成|并非完成|"
    r"\b(?:not (?:yet )?(?:done|completed?|finished|fixed|deployed|passed|verified|ready|tested)|"
    r"haven'?t (?:finished|completed?|fixed|deployed|passed|verified|tested)|"
    r"hasn'?t (?:passed|finished|completed?|been tested)|did(?:n'?t| not) pass|tests? (?:are )?still failing)\b)",
    re.IGNORECASE,
)

# 句内仍留未完成工作 / 待续从句 (用于将 "A 已完成，B 还没做" 识别为部分完成!)
_PARTIAL_REMAINING_RE = re.compile(
    r"(?:还没(?:有)?(?:评|测|验|部|上|发|完|标|做|写|跑|改|签|通|开始|进行|完成|通过|验证|确认)?|"
    r"尚未(?:进行|测试|验证|部署|发布|上线|完成|验收|签名|合并|通过|开始|评估|压测|联调|复核)|"
    r"还未(?:完成|通过|验证|部署|上线|测试|开始|评估|签名|进行)|暂未(?:完成|通过|验证|部署|上线|测试|实测|支持|开始)|"
    r"等待.{0,14}(?:验证|测试|ci|审批|部署|发布|审查|验收|复核|确认|压测|联调|签收)|"
    r"待(?:测试|验证|确认|完善|补齐|联调|部署|发布|上线|审查|验收|配图|校对|压测|复核|评估)|"
    r"压测尚未|仍需|还需|还要|接下来还要|后面还要|准备加入|准备补上|下一步再|剩余|"
    r"\b(?:not yet|still (?:need|pending|remaining|wip|todo|missing|untested|awaiting)|remaining|haven'?t|hasn'?t|"
    r"pending (?:testing|review|verification|deploy|release|ci|sign[- ]?off)|awaiting (?:ci|tests?|verification|review|approval|deploy)|"
    r"but .{0,30}(?:not|pending|untested|yet to)|except)\b)",
    re.IGNORECASE,
)

# 句内转折冲突: 前半完成/通过 + 后半失败/未通过/报错 (例如 "测试已经通过，正式部署失败" / "PR 已合并，但 main CI 未通过")
_CLAUSE_CONTRAST_SPLIT_RE = re.compile(
    r"(?:[，,;；]\s*(?:但(?:是)?|不过|可是|然而|却|虽然|只是|就是|可惜)|"
    r"[，,;；]\s*(?=.*(?:失败|未通过|没有通过|尚未通过|报错|挂了|跳过|没跑|还没跑|不算数|先别(?:合|上线|发)|fail(?:ed|ing)?|not pass|didn'?t pass|untested|not (?:yet )?(?:run|tested|verified|approved)|hold|wait|skip(?:ped)?|尚未测试|还没测试|尚未完成|尚未开始|待验证|waiting for))|"
    r"\b(?:but|however|yet|although|though|while|except)\b)",
    re.IGNORECASE,
)
_CLAUSE_POS_RE = re.compile(
    r"(?:已完成|已经完成|写完了|改完了|做完了|调通了|跑通了|修好了|已定稿|已导出|已提交|已修复|已编译|已训练|已生成|已合并|已上线|已发布|已部署|已通过|通过了|已经通过|绿了|过了|做好了|写好了|跑完了|已打包|已构建|认可|满意|可以了|没问题|"
    r"\b(?:completed|done|finished|passed|merged|deployed|shipped|built|packaged|generated|live|succeeded|ready|looks?\s+(?:solid|good)|approved?|green|fixed|resolved|compiled|trained|exported)\b)",
    re.IGNORECASE,
)
_CLAUSE_NEG_FAIL_RE = re.compile(
    r"(?:失败(?:了)?|未通过|没有通过|尚未通过|报错|挂了|挂掉|崩了|出错|签名失败|部署失败|构建失败|ci\s*失败|跳过了?|中断|回滚|异常|不算数|没修好|并没有修好|还在(?:刷|复现|报)|"
    r"\b(?:fail(?:ed|ing)?|did(?:n'?t| not) pass|hasn'?t passed|broken|crash(?:ed)?|error|rejected|aborted|interrupted|rolled back|still (?:fail|broken|firing|reproduc)|skip(?:ped)?|flaky|blocked|denied)\b)",
    re.IGNORECASE,
)
_CLAUSE_NEG_UNTESTED_RE = re.compile(
    r"(?:尚未测试|还没(?:有)?(?:测试|跑|测|验|看|审|核对|上线|发布|合并|收口)|未测试|未经测试|没测|没跑|尚未验证|还没(?:有)?验证|未验证|暂未验证|尚未开始|还没开始|尚未完成|还没完成|待测试|待验证|等待\s*(?:ci\s*)?验证|不算收口|先别(?:上线|发布|合并|发)|暂不(?:上线|发布|合并|发)|"
    r"\b(?:not (?:yet )?(?:tested|run|verified|started|done|deployed|released|merged|approved)|untested|pending (?:test|verification|ci|release|deploy|merge|approval)|hold(?:ing)?\s+(?:the\s+)?(?:release|deploy|merge|rollout)|don'?t (?:merge|ship|deploy|release) yet|wait(?:ing)? (?:to|on|before) (?:merge|ship|deploy|release))\b)",
    re.IGNORECASE,
)
_USER_DENY_DONE_RE = re.compile(
    r"(?:不算数|没修好|并没有修好|还是(?:复现|报错|失败|刷|挂|打不开|有问题)|仍然(?:复现|报错|失败|存在)|你之前说.{0,12}不算|"
    r"\b(?:not actually (?:fixed|done|resolved)|still (?:reproduc|broken|failing|happening|occurs)|didn'?t (?:actually )?fix|you said .{0,20}(?:fixed|done).{0,15}but)\b)",
    re.IGNORECASE,
)
_DESIGN_OK_RELEASE_HELD_RE = re.compile(
    r"(?:(?:设计|方案|初稿|草稿|页面|文案|结构|样子).{0,8}(?:可以|没问题|认可|满意|行|通过).{0,12}(?:但|不过|先别|暂不|还没|未|待).{0,12}(?:上线|发布|合并|发版|部署|推广|交付)|"
    r"\b(?:approve|looks?\s+(?:solid|good)|ok(?:ay)? with|sign off on)\b.{0,30}\b(?:design|draft|spec|layout|payload|copy|ui)\b.{0,35}\b(?:but|though|however|hold|don'?t|do not|wait|not yet)\b)",
    re.IGNORECASE,
)


def _check_clause_contradiction(s: str) -> str | None:
    """识别单句内的转折冲突或阶段性部分完成:
    返回 'partial_failure' | 'release_held' | 'partial_untested' | None。"""
    if _DESIGN_OK_RELEASE_HELD_RE.search(s):
        return "release_held"
    parts = [p.strip() for p in _CLAUSE_CONTRAST_SPLIT_RE.split(s, maxsplit=1) if p and p.strip()]
    if len(parts) < 2:
        return None
    head, tail = parts[0], parts[1]
    if not _CLAUSE_POS_RE.search(head):
        return None
    if _CLAUSE_NEG_FAIL_RE.search(tail) and not _NEGATED_FAIL_RE.search(tail):
        return "partial_failure"
    if _CLAUSE_NEG_UNTESTED_RE.search(tail):
        return "partial_untested"
    return None

# ---------------- 用户行为模式 ----------------

_USER_REQ_CHANGE_RE = re.compile(
    r"(?:不需要.{1,20}[，,、\s]*(?:改(?:为|成)|换(?:为|成)|直接|只保留)|"
    r"不再.{1,20}[，,、\s]*(?:改(?:为|成)|换(?:为|成)|直接)|"
    r"不用.{1,20}[，,、\s]*(?:改(?:为|成)|换(?:为|成)|直接)|"
    r"取消.{1,16}[，,、\s]*(?:改(?:为|成)|换(?:为|成))|"
    r"不要(?:再)?.{1,20}[，,、\s]*(?:改(?:为|成)|换(?:为|成))|"
    r"不做.{1,16}[，,、\s]*(?:改(?:为|成)|换(?:为|成))|"
    r"从.{1,24}(?:切换|迁移|改|换)(?:到|为|成)|"
    r"(?:帮我|请)?把.{1,28}(?:改(?:为|成)|换(?:为|成)|替换为)|"
    r"改为|改成|替换为|换成|改用|"
    r"\b(?:instead of|switch(?:ing|ed)? from .+ to|"
    r"migrat(?:e|ing|ed) from .+ to|move(?:d)? from .+ to|"
    r"change(?:d)? (?:it )?from .+ to|replace .+ with|no longer need .+ use)\b)",
    re.IGNORECASE,
)
_USER_SWITCH_FOCUS_RE = re.compile(
    r"(?:^(?:现在)?(?:切换到|切到|转到)|"
    r"\b(?:now\s+)?(?:let'?s\s+)?switch(?:ing)?\s+(?:focus\s+)?to\b)",
    re.IGNORECASE,
)
_USER_RETRACT_RE = re.compile(
    r"(?:不需要(?:了|这个|该功能)?|不用(?:了|做|加)|取消这个需求|去掉这个需求|删掉这个要求|"
    r"不采纳|不满意|拒绝(?:这个|该)?方案|别用(?:这个|那个)方案|作废|不再需要|放弃这个方案|撤回(?:这个|刚才的)?要求|暂时不要了|"
    r"\b(?:no longer need|don'?t need (?:that|this|accounts?|login)|drop (?:that|this|the) [\w\s-]{1,40}(?:requirement|plan|feature|addon|option|appendix|project|idea|task)|drop (?:that|this) requirement|"
    r"reject(?:ed)? (?:this|that|the) (?:proposal|plan|option)|scrap (?:that|this)|never ?mind|retract|not happy with)\b)",
    re.IGNORECASE,
)
_USER_CANCEL_TASK_RE = re.compile(
    r"(?:取消.{0,20}(?:任务|计划|待办|工作)|"
    r"(?:这个|该)(?:任务|计划|事项|功能)(?:不用做了|取消了|不做了|作废|暂时不要了)|"
    r"停止(?:做|推进|这个|该)|别做了|不做了|"
    r"\b(?:cancel (?:this|the) (?:[\w-]+\s+){0,4}(?:task|plan|work|migration|item)|drop this task|stop working on|abort (?:this|the))\b)",
    re.IGNORECASE,
)
_USER_PAUSE_RE = re.compile(
    r"(?:暂停|先放一放|先搁置|搁置一下|先停一下|先停止|暂缓|封存|先收工|明天再说|明天继续|下周再弄|先到这(?:里|儿)?|等待.{1,16}(?:公告|通知|确认|回复)|"
    r"\b(?:pause (?:this|the)?|put .+ on hold|hold off on|freeze (?:this|the)|shelve (?:this|the)|defer (?:this|the)|wrap up for today|call it a day|pick (?:this|it) up tomorrow)\b)",
    re.IGNORECASE,
)
_USER_RESUME_RE = re.compile(
    r"(?:恢复(?:推进|这个|该|工作|开发|任务|研究|实验|编写|验证|排查|测试|撰写|核对|整理)?(?!出厂|默认|失败|出错|备份)|"
    r"重启(?:这个|该|工作|项目|研究)|重新开始(?:这个|该)|解除暂停|继续之前(?:暂停|停下)的|"
    r"\b(?:resume (?:this|the|work on|[a-z][\w-]{2,})|unpause|restart (?:this|the) (?:task|project|workstream)|pick .+ back up)\b)",
    re.IGNORECASE,
)
_USER_BLOCKED_RE = re.compile(
    r"(?:(?:当前)?(?:被)?阻塞|卡住(?:了)?|无法继续|等待.{1,28}(?:提供|批复|审批|确认|发来|发出|交付|回复|反馈|完成|续期|释放|到货|校准|签收|出票|后才能|才能(?:继续|推进|深化|开始|完成)|后再)|"
    r"\b(?:blocked(?: (?:by|on|waiting))?|stuck on|waiting (?:for|on) [a-z0-9_ -]{2,40})\b)",
    re.IGNORECASE,
)
_USER_ACCEPT_RE = re.compile(
    r"(?:(?:我)?确认(?:已经)?完成|验收通过|我验收了|我看过了.{0,24}(?:可以|没问题|通过|行|发)|"
    r"(?:方案|结果|版本)?确认没问题|就按这个定|没问题[，,、\s]*可以(?:正式)?(?:上线|合并|发布|交付|关单)?了?|"
    r"可以(?:正式)?(?:上线|合并|发布|交付|关单)了|"
    r"已(?:经)?确认(?:通过|可用|完成)|满意[，,]?通过|"
    r"\b(?:i confirm (?:it(?:'s| is) )?(?:done|complete|finished)|accepted|lgtm|i approve\b|approved(?: for release)?|sign(?:ed)? off|looks good(?: to me)?(?:,?\s*(?:i approve|ship|merge))?)\b)",
    re.IGNORECASE,
)
_USER_CONTINUE_RE = re.compile(
    r"(?:^(?:继续|接着|再继续|往下|顺着)(?:做|处理|推进|完善|改|修|检查|核对|写|执行|吧|这|这个|刚才|上面|上次|之前|一下)|"
    r"昨天(?:那个|那块|的事).{0,8}(?:继续|接着|弄|修|改|跟进|处理)|"
    r"继续(?:推进|完成|开发|处理|跟进|核对|修改|编写|完善|优化|设计|制作|整理|排查|打磨|测试|验证|弄)|"
    r"\b(?:continue (?:with|working on|the)|keep going(?: with| on)?|go ahead and continue|pick up where|proceed with)\b)",
    re.IGNORECASE,
)
_USER_REQUIREMENT_RE = re.compile(
    r"(?:必须|严禁|禁止|不得|绝不能|务必|硬性要求|需求是|约束是|底线是|还需要支持|需要支持|还需要|还要(?:补充|增加|确认|支持|加上|补上)|一定要(?!.+吗)|"
    r"不要(?!做|继续|启动|忘记\?)|只(?:支持|保留|允许|使用)|全程离线|不依赖|零依赖|(?<!所)(?<!导师)(?<!老师)(?<!客户)(?<!领导)要求(?!的)|"
    r"\b(?:must (?:be|have|support|keep|stay|use)|strictly|never |do not\s+\w+|don'?t\s+(?!know|think|understand|care|worry|need|forget)\w+|"
    r"we also need|also need (?:a|an|to|accurate|sample|per-)|requirement:|constraint:|needs to be|has to be)\b)",
    re.IGNORECASE,
)
_USER_EXPLICIT_TASK_VERB_RE = re.compile(
    r"(?:帮我|请(?!问)(?:你)?|给我|麻烦|列一个|写一个|做(?:一个|一下)|修一下|修复|实现|优化|重构|起草|搭建|接入|改造|预订|安排一下|创建(?:一个)?(?:任务|待办)|新增(?:一个)?(?:任务|待办)|添加(?:一个)?(?:任务|待办)|"
    r"记得|别忘了|顺手把|顺便把|"
    r"\b(?:remember to|don'?t forget to|(?:could|can|would) you (?:please )?(?:add|create|build|fix|update|write|draft|implement|design|prepare|organize|book|check|review|refactor)|"
    r"please (?:add|create|build|fix|update|write|draft|implement|design|prepare|organize|book|check|review|refactor))\b)",
    re.IGNORECASE,
)
_EN_TASK_VERB = (
    r"(?:add|create|build|fix|update|write|draft|implement|design|prepare|organize|book|make|check|review|refactor|"
    r"set up|plan|research|deploy|categorize|classify|verify|validate|audit|annotate|summarize|benchmark|profile|"
    r"migrate|export|import|translate|format|proofread|schedule|compare|document|test|debug|investigate|optimize|"
    r"polish|clean|backup|sync|record|edit|trim|subtitle|publish|submit|send|email|reply|measure|calculate|compute|"
    r"convert|compress|extract|parse|generate|configure|install|remove|delete|redact|cover|list|outline|sort|tag|filter|merge|split)"
)
_USER_TASK_REQ_RE = re.compile(
    rf"(?:^(?:(?:好|行|ok|另外|还有|同时|也)[，,\s]*)?(?:那)?(?:也)?(?:先)?(?:帮我|请(?!问)(?:你)?|给我|麻烦|我们需要|我要|我想|我们开始|开始|现在开始|接着请|新增(?:一个)?(?:任务|待办)|"
    rf"添加(?:一个)?(?:任务|待办)|创建(?:一个)?(?:任务|待办)|记一下|记得|别忘了|列一个|安排一下|做(?:一个|一下)|写一个|修一下|修复|实现|优化|重构|设计|整理|制定|筹备|撰写|预订|核对|检查|部署|更新|补充|制作|准备|起草|搭建|接入|改造|清理|迁移)|"
    rf"(?:也|顺便|顺手|记得|别忘了)?(?:帮我|请(?!问))(?:做|写|修|实现|添加|增加|创建|整理|设计|制定|筹备|撰写|预订|核对|检查|更新|修改|补充|制作|准备|起草|搭建|重构|优化|部署|发布|修复|调查|调研|对比|列|校对|润色|补齐|翻译|备份|打包)|"
    rf"(?:记得|别忘了|顺便|顺手)(?:修|修复|补|加|改|查|检查|核对|处理|更新|发|寄|订|买|交|整理|写|标|留|附)|"
    rf"把.{{1,28}}(?:重新设计|改一下|修改|修复|整理|核对|完善|补上|加上|删掉|去掉|重构|部署|发布|上线|迁移|优化|写好|做完|完成)|"
    rf"(?:(?:^|[，,。；;：:\s])(?:(?:建|立|开|记|排|加|挂)(?:一个|个)?(?:新)?(?:任务|待办|单|task|item|ticket)[:：]?|"
    rf"(?:task\s*\d+|(?:first|second|third)\s+deliverable)[:：]|"
    rf"track\s+(?:a|another|the\s+second|this)\s+(?:item|task)[:：]|"
    rf"put\s+a\s+task\s+(?:on\s+the\s+board|in\s+the\s+list)\s+to\s+|"
    rf"spin\s+up\s+(?:a\s+)?(?:new\s+|second\s+)?track\b))|"
    rf"(?:顺手把|顺便把|先把|帮我把|把).{{1,42}}(?:做了|弄好|排上|拉起来|单列出来|记上|写上|补上|修掉|改好|清掉|落地)|"
    rf"(?:排个|挂个).{{1,32}}(?:进去|单子|任务|待办)|建进清单里|"
    rf"(?:^|[，,。；;\s])先完成\s+.{{3,40}}|"
    rf"\b(?:(?:could you|can you|would you)\s+(?:please\s+)?{_EN_TASK_VERB}|"
    rf"please\s+{_EN_TASK_VERB}|"
    rf"(?:also\s+)?(?:remember|don'?t forget)\s+to\s+\w+|"
    rf"let'?s\s+(?:start|{_EN_TASK_VERB})|"
    rf"(?:create|add)\s+(?:a\s+)?(?:task|todo|item)|need to\s+{_EN_TASK_VERB}|"
    rf"i want to\s+{_EN_TASK_VERB}|"
    rf"^{_EN_TASK_VERB}\s+\w+)\b)",
    re.IGNORECASE,
)

# ---------------- AI 行为模式 ----------------

_AI_PROPOSAL_RE = re.compile(
    r"(?:(?:我)?建议(?:下一步|先|可以|我们|引入|采用|重构|改用|增加)?|可以考虑|推荐使用|推荐方案|备选方案|供你选择|是否希望我|如果你同意|"
    r"待你确认后再|需要你确认(?:是否|后)|"
    r"\b(?:i (?:suggest|recommend|propose)|^suggest\s+\w+|we could|consider (?:adding|using|refactoring)|option \d+|would you like me to|if you approve|pending your approval|let me know if you want)\b)",
    re.IGNORECASE,
)
_AI_NEXT_STEP_RE = re.compile(
    r"(?:下一步(?:计划|建议|可以|需要|是|开始|准备)?|下一阶段(?:开始|计划|可以|准备)?|接下来(?:可以|需要|我会|将|计划)?|后续(?:待办|步骤|建议)|"
    r"\b(?:next steps?|next phase|up next|follow[- ]up|after that we should)\b)",
    re.IGNORECASE,
)
_AI_BLOCKED_RE = re.compile(
    r"(?:(?:当前)?(?:被)?阻塞|卡住(?:了)?|无法继续|缺少(?:测试环境|凭据|密钥|权限|配置|依赖|接口|账号|数据)|"
    r"等待.{1,28}(?:公告|通知|确认|审批|批复|凭据|依赖|回复|反馈|用户|提供|续期|释放|到货|校准|签收|后才能|才能(?:继续|推进|深化|开始|完成))|没有权限|权限不足|被拒绝访问|端口被占用|"
    r"\b(?:blocked(?: (?:by|on|waiting))?|stuck on|cannot proceed|can'?t proceed|missing (?:credentials|key|token|config|permission|env)|"
    r"waiting (?:for|on) (?:approval|credentials|announcement|user|external|api|ci|feedback|sign-off|ta|partner|finance|revops|facilitator|exchange|microphone)|permission denied|rate[- ]?limited)\b)",
    re.IGNORECASE,
)
_NEGATED_FAIL_RE = re.compile(
    r"(?:没有任何(?:报错|错误|失败)|没有(?:报错|错误|失败)|无(?:任何)?(?:报错|错误|失败)|\bno errors?\b|\bzero errors?\b|\bwithout errors?\b)",
    re.IGNORECASE,
)
_AI_FAIL_RE = re.compile(
    r"(?:仍然失败|还是失败|失败(?:了)?|报错|出错|超时|行不通|无效|死路|踩坑|没起作用|未能通过|没有通过|构建失败|测试失败|部署失败|出现错误|"
    r"\b(?:failed|failing|still fails?|timed? out|didn'?t work|dead end|error:|exception:|crash(?:ed)?|build failed|tests? failed|deployment failed|401|403|404|500)\b)",
    re.IGNORECASE,
)
_AI_FAIL_STRICT_RE = re.compile(
    r"(?:仍然失败|还是失败|执行失败|构建失败|测试失败|部署失败|未能通过|没有通过|出现错误|失败了|报错了|崩了|挂了|"
    r"\b(?:build failed|tests? failed|deployment failed|still fails?|crashed|exception:|error:|401|403|404|500)\b)",
    re.IGNORECASE,
)
_AI_DECISION_RE = re.compile(
    r"(?:决定采用|确定使用|已决定|最终决定|选定方案|结论是|敲定|"
    r"\b(?:decided to|we(?:'ve| have)? decided|final decision|settled on|conclusion:|going with)\b)",
    re.IGNORECASE,
)
_AI_STARTED_RE = re.compile(
    r"(?:(?:我)?(?:现在|已)?开始(?:分析|执行|实现|编写|修改|修复|整理|设计|排查|处理|构建|测试|调研|生成|撰写|筛选|制作|核对|汇总|测算|跟进|查询|绘制|推进|准备|补跑|补齐|校对|润色)|"
    r"正在(?:分析|处理|实现|编写|修改|修复|排查|构建|运行|生成|撰写|筛选|制作|核对|汇总|测算|跟进|查询|绘制|推进|准备|补跑|补齐|校对|润色)|"
    r"\b(?:starting|started|i(?:'ll| will) start|beginning|currently working on|working on|analyzing|investigating|implementing)\b)",
    re.IGNORECASE,
)
_AI_PARTIAL_QUALIFIER_RE = re.compile(
    r"(?:(?:完成|实现|做完|写好)(?:了)?(?:部分|初版|初稿|初步|草稿|大纲|提纲|一半|第一阶段|布局|框架|骨架|原型|接口开发)|"
    r"(?:初版|初稿|草稿|大纲|提纲|骨架|框架|原型)(?:已就绪|已写好|已完成|完成|好了)|"
    r"目前进展|阶段性|进展到|已完成.{1,20}(?:部分|初版|初稿|大纲|提纲|布局|框架|草稿|骨架|原型)|"
    r"\b(?:partially (?:done|completed?)|first draft|draft (?:of|is ready|finished|complete)|outline (?:is )?(?:done|ready|complete|finished)|"
    r"initial version|first pass|scaffold|skeleton|stub|work in progress|wip|made progress|"
    r"finished the (?:layout|draft|scaffold|outline|first part|backend|frontend|api)|drafted)\b)",
    re.IGNORECASE,
)
_AI_COMPLETE_RE = re.compile(
    r"(?:(?:已经|已)(?:全部)?(?:完成|实现|修复|修好|部署|上线|发布|提交|合并|交付|创建|生成|整理好|写好|做好|预订|订好|搞定|跑完|打包|构建)|"
    r"已(?:编写|开发|修改|更新|整理|修复|处理|核算|定稿|校对|汇总|配置|导出|撰写|制作|设计|排版|降噪|确认|测试|完成)(?:完毕|完成|整理|汇总|导出|确认|定稿|排版)|"
    r"已完成(?:编写|开发|修改|更新|整理|修复|处理|核算|定稿|校对|汇总|配置|导出|撰写|制作|设计|排版|降噪|确认)|"
    r"已全部.{1,6}(?:完成|汇总|定稿|通过|核对|整理|生成|导出|上线|部署|搞定)|"
    r"全部(?:完成|搞定|上线|交付)|均已(?:完成|通过|修复|部署)|"
    r"\b(?:completed|done|finished|deployed|shipped|released|merged|committed|delivered|implemented|resolved|compiled|packaged|all set|fixed (?:the|all)|successfully (?:built|deployed|created|updated|completed))\b)",
    re.IGNORECASE,
)
_AI_TEXT_VERIFY_CLAIM_RE = re.compile(
    r"(?:(?:测试|压测|回归|校验|检查|验证|验收|端到端|e2e|烟雾|基准).{0,6}(?:均已|已全部|全部|已)?通过|"
    r"所有测试(?:均已|已全部|全部|已)?通过|\d+\s*(?:项|个)\s*测试(?:均已|已全部|全部|已)?通过|构建成功|实测通过|全部变绿|"
    r"(?<!没)(?<!未)(?<!没有)(?<!尚未)全部通过|"
    r"\b(?:all )?(?:\d+\s+)?(?:tests?|checks?|benchmarks?) (?:have )?passed|tests? (?:are )?green|verified (?:successfully|and passing)|build succeeded|checks? passed|ci passed)\b",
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


def _agg_key(project_id: str, event_type: str, summary: str) -> str:
    stem = re.sub(r"[\s`\"'“”‘’「」『』,，.。!！?？:：;；()（）\[\]]+", "", str(summary or "").casefold())[:32]
    return f"{project_id}|{event_type}|{stem}"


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
    """将单条消息拆分为 (text, is_quoted_or_pasted, seg_reason) 片段列表。"""
    txt = strip_env_wrappers(raw)
    if not txt:
        return []
    segments: list[tuple[str, bool, str]] = []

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

    # 任意角色的单行或多行日志回显 (如 stdout: / [INFO] / traceback) 统一隔离
    lines = [ln for ln in body.splitlines() if ln.strip()]
    if lines:
        log_lines = [ln for ln in lines if _LOG_LINE_RE.match(ln.strip())]
        if (len(lines) == 1 and _SINGLE_LOG_ECHO_RE.match(lines[0].strip())) or (
            len(log_lines) >= max(2, int(len(lines) * 0.5))
        ):
            segments.append((body, True, "日志/控制台输出回显"))
            return segments

    if role == "user":
        quote_lines = [ln for ln in lines if ln.strip().startswith(">")]
        plain_lines = [ln for ln in lines if not ln.strip().startswith(">")]
        if quote_lines:
            segments.append(("\n".join(quote_lines), True, "Markdown 引用块"))
            body = "\n".join(plain_lines).strip()
            if not body:
                return segments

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
            segments.append((body, True, "识别为引用/粘贴/报告内容"))
            return segments

        if _INLINE_QUOTE_RE.search(body):
            stripped_quotes = re.sub(r"[“\"「『][^”\"」』]{4,}[”\"」』]", "", body).strip()
            if len(stripped_quotes) < 12 or _QUESTION_TAIL_RE.search(stripped_quotes):
                segments.append((body, True, "行内引述历史或他人发言"))
                return segments

    segments.extend(_split_clauses(body, False, ""))
    return segments


def _split_clauses(body: str, is_quoted: bool, reason: str) -> list[tuple[str, bool, str]]:
    # 不在分号 ';' / '；' 处强行切开，以免 "已完成前端; 移动端仍待审核" 被拆成全量完成!
    raw_parts = re.split(r"(?:\r?\n)+|(?<=[。！？!?])\s*", body)
    out: list[tuple[str, bool, str]] = []
    for p in raw_parts:
        s = re.sub(r"^[-*•·\d]+[.、)）]\s*", "", p.strip()).strip()
        if len(s) >= 2:
            if _TODO_CODE_LINE_RE.match(s):
                out.append((s, True, "代码注释中的 TODO/FIXME"))
            else:
                out.append((s, is_quoted, reason))
    return out


_COMPARATIVE_Q_CUE_RE = re.compile(
    r"(?:对比|比较|区别|不同|哪个|哪家|多少|怎么|如何|为什么|为何|是否|值得|更好|更划算|更稳定|吗|呢|"
    r"\b(?:difference|better|cheaper|compare|vs\.?|versus|worth|how|why|which|what)\b)",
    re.IGNORECASE,
)


def _is_question(clause: str) -> bool:
    s = clause.strip()
    if _QUESTION_TAIL_RE.search(s) and _COMPARATIVE_Q_CUE_RE.search(s):
        return True
    if _POLITE_REQUEST_RE.search(s):
        return False
    if _EN_STATUS_Q_RE.search(s):
        return True
    if _EN_FEASIBILITY_Q_RE.search(s) and ("?" in s or " or " in s.lower() or "support" in s.lower() or "possible" in s.lower()):
        return True
    if _ZH_QUESTION_RE.search(s):
        return True
    if _QUESTION_TAIL_RE.search(s):
        return True
    if _EN_INTERROGATIVE_LEAD_RE.search(s) and ("?" in s or " or " in s.lower() or "difference" in s.lower()):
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
    clean_sum = _short_summary(summary)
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
        summary=clean_sum,
        excerpt=_clean_text(excerpt)[:360],
        confidence=max(0.0, min(1.0, confidence)),
        confidence_band=_band(confidence),
        reasons=list(reasons),
        is_quoted_or_pasted=is_quoted,
        is_text_claim_only=is_text_claim_only,
        suggested_exec_status=suggested_exec_status,
        verification_status=verification_status,
        review_status="pending",
        acceptance_status="pending",
        aggregation_key=_agg_key(msg.project_id, event_type, clean_sum),
        raw_flags=list(raw_flags or []),
    )


def _extract_tool_result(msg: RawMessage, msg_uid: str) -> list[WorkEvent]:
    """仅处理真实结构化 tool_result 块；缺失退出码与结论时严格保留 unknown。"""
    raw = str(msg.content or "")
    tool_name = str(msg.tool_name or msg.meta.get("tool_name") or "tool")
    meta_known = msg.meta.get("status_known")

    inferred_err, inferred_ec, inferred_known = infer_codex_tool_status(raw, msg.meta)
    is_err = bool(msg.is_error or msg.meta.get("is_error") or inferred_err)
    exit_code: int | None = None
    if isinstance(msg.meta.get("exit_code"), int) and not isinstance(msg.meta.get("exit_code"), bool):
        exit_code = int(msg.meta["exit_code"])
    elif inferred_ec is not None:
        exit_code = inferred_ec
    else:
        m_ex = _TOOL_EXIT_RE.search(raw)
        if m_ex:
            try:
                exit_code = int(m_ex.group(1))
            except ValueError:
                exit_code = None

    # 显式传入的 JSON output 嵌套文本解包用于关键词匹配
    text_for_match = raw
    if raw.lstrip().startswith("{"):
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict) and isinstance(obj.get("output"), str):
                text_for_match = obj["output"]
        except (ValueError, TypeError):
            pass

    has_fail_marker = bool(_TOOL_PYTEST_FAIL_RE.search(text_for_match) or _ERROR_RE.search(text_for_match))
    has_pass_marker = bool(_TOOL_PYTEST_PASS_RE.search(text_for_match))
    has_nonzero_fail_count = bool(re.search(r"\b[1-9]\d*\s+failed\b", text_for_match, re.IGNORECASE))
    has_retry_pass = bool(
        re.search(r"\bretry\b|attempt\s*#?\s*[2-9]", text_for_match, re.IGNORECASE)
        and has_fail_marker
        and re.search(r"\b(?:PASS(?:ED)?|OK|succeeded|\d+\s+passed)\b", text_for_match, re.IGNORECASE)
    )
    has_mixed_partial_fail = bool(has_pass_marker and (has_fail_marker or has_nonzero_fail_count))
    has_partial_cmd_abort = bool(
        re.search(r"\[1/\d+\].{0,80}(?:ok|loaded|done|success|passed)", text_for_match, re.IGNORECASE | re.DOTALL)
        and re.search(r"crash|abort|error|fail|sigsegv|exit\s*[1-9]", text_for_match, re.IGNORECASE)
    )
    m_commit = _TOOL_GIT_COMMIT_RE.search(text_for_match)
    has_deploy = bool(_TOOL_DEPLOY_OK_RE.search(text_for_match))
    has_file = bool(_TOOL_FILE_GEN_RE.search(text_for_match))

    events: list[WorkEvent] = []
    failed = is_err or (exit_code is not None and exit_code != 0) or (has_fail_marker and not has_pass_marker)
    if has_nonzero_fail_count or has_partial_cmd_abort:
        failed = True
    if has_fail_marker and re.search(r"\b(?:FAILED|ERROR|crash)\b", text_for_match) and not has_retry_pass:
        failed = True

    if failed or has_retry_pass:
        why = [f"结构化工具返回 ({tool_name})"]
        if is_err:
            why.append("检测到工具错误状态")
        if exit_code is not None and exit_code != 0:
            why.append(f"退出码 exit_code={exit_code}")
        if has_fail_marker:
            why.append("输出含失败或异常标记")
        cflags: list[str] = []
        if has_retry_pass:
            cflags.append("CONFLICT_FLAKY_RETRY")
            why.append("检测到首次失败后重试通过（波动/重试演进冲突）")
        elif has_mixed_partial_fail or has_partial_cmd_abort:
            cflags.append("CONFLICT_PARTIAL_FAILURE")
            why.append("检测到部分步骤成功但整体或后续步骤失败")
        elif exit_code == 0 and has_fail_marker:
            cflags.append("CONFLICT_EXIT_CODE_MISMATCH")
            why.append("退出码为 0 但输出含失败标记")
        ev_fail_ver = _make_event(
            msg, msg_uid, 0, "verification_recorded", "tool_structured",
            f"工具验证{'存在重试/波动' if has_retry_pass else '失败'} ({tool_name}): {_short_summary(text_for_match, 68)}",
            text_for_match, 0.96, why,
            suggested_exec_status="blocked" if "permission" in text_for_match.lower() else None,
            verification_status="passed" if has_retry_pass else "failed",
            raw_flags=["tool_flaky_retry" if has_retry_pass else "tool_failed"],
        )
        ev_fail_ver.conflict_flags.extend(cflags)
        events.append(ev_fail_ver)
        if not has_retry_pass:
            ev_fr = _make_event(
                msg, msg_uid, 1, "failure_reported", "tool_structured",
                f"工具执行失败 ({tool_name})",
                text_for_match, 0.90, why,
                verification_status="failed",
                raw_flags=["tool_failed"],
            )
            ev_fr.conflict_flags.extend(cflags)
            events.append(ev_fr)
        return events

    if m_commit:
        events.append(_make_event(
            msg, msg_uid, 0, "task_progressed", "tool_structured",
            f"Git 提交: {m_commit.group(1).strip()[:72]}",
            text_for_match, 0.88, [f"结构化工具返回 ({tool_name})", "匹配 Git 提交回显"],
            verification_status="evidence_recorded",
            raw_flags=["git_commit"],
        ))
        return events

    # 只有在明确退出码为 0 (且无失败标记/无未知标注) 或含明确通过输出时才记录 passed；未知状态绝不默认为成功!
    explicit_ec_zero = (exit_code == 0 and not is_err and not has_fail_marker and meta_known is not False and bool(text_for_match.strip()))
    known_pass = (has_pass_marker or explicit_ec_zero) and (exit_code in (None, 0)) and not is_err and (meta_known is not False or has_pass_marker)
    if known_pass:
        why = [f"结构化工具返回 ({tool_name})"]
        if exit_code == 0:
            why.append("退出码 exit_code=0")
        why.append("含明确退出码或测试/构建通过输出（仅证明对应检查成功，不代表整项任务已验收）")
        events.append(_make_event(
            msg, msg_uid, 0, "verification_recorded", "tool_structured",
            f"工具验证通过 ({tool_name}): {_short_summary(text_for_match, 64)}",
            text_for_match, 0.95, why,
            verification_status="passed",
            raw_flags=["tool_passed"],
        ))
        return events

    if has_deploy and not is_err and (exit_code in (None, 0)):
        events.append(_make_event(
            msg, msg_uid, 0, "completion_reported", "tool_structured",
            f"工具记录部署输出 ({tool_name})",
            text_for_match, 0.88, [f"结构化工具返回 ({tool_name})", "匹配部署输出（仍需核验）"],
            verification_status="evidence_recorded",
            raw_flags=["tool_deploy"],
        ))
        return events

    if has_file and not is_err:
        events.append(_make_event(
            msg, msg_uid, 0, "task_progressed", "tool_structured",
            f"工具生成文件 ({tool_name}): {_short_summary(text_for_match, 64)}",
            text_for_match, 0.72, [f"结构化工具返回 ({tool_name})", "匹配文件写入回显"],
            verification_status="evidence_recorded",
            raw_flags=["tool_file_write"],
        ))
        return events

    if exit_code is None and meta_known is False and not inferred_known:
        # 显式标注未知状态时不记录成功也不污染时间线
        return []
    return events


def compute_message_uid(msg: RawMessage) -> str:
    norm = _clean_text(msg.content)
    fp = _sha24(f"{msg.role}|{msg.block_type}|{int(bool(msg.is_error))}|{norm}")
    return f"{msg.session_ref}:{msg.block_idx}:{fp[:12]}"


def extract_events_from_message(msg: RawMessage) -> tuple[list[WorkEvent], dict[str, Any]]:
    """从单条消息提取候选工作事件及可解释诊断信息。"""
    msg_uid = compute_message_uid(msg)
    diag: dict[str, Any] = {
        "message_uid": msg_uid,
        "skipped_reason": "",
        "segments_count": 0,
        "has_quoted": False,
        "has_question": False,
        "is_tool": False,
    }

    if msg.block_type in ("tool_call", "compaction", "thinking"):
        diag["skipped_reason"] = f"忽略非结论块 ({msg.block_type})"
        return [], diag

    if msg.block_type == "tool_result" or msg.role == "tool":
        diag["is_tool"] = True
        evs = _extract_tool_result(msg, msg_uid)
        if not evs:
            diag["skipped_reason"] = "工具结果无显著验证/提交/失败信号（状态未知不默认成功）"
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

        # 引用 / 粘贴 / 代码块 / 单行日志回显 -> 严禁升级为用户指令、要求或验收!
        if is_quoted:
            diag["has_quoted"] = True
            skipped_reasons.append(f"隔离引用/粘贴/日志片段 ({seg_reason})")
            if role == "user" and (
                _AI_COMPLETE_RE.search(s) or _AI_TEXT_VERIFY_CLAIM_RE.search(s) or _QUOTED_LEAD_RE.search(s[:160])
            ) and not _SINGLE_LOG_ECHO_RE.match(s):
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

            if _PROMPT_REQ_RE.search(s):
                diag["has_question"] = True
                skipped_reasons.append("用户请求撰写提示词/prompt，不直接视为开发执行任务授权")
                continue

            if _READ_ONLY_CHECK_RE.search(s):
                diag["has_question"] = True
                skipped_reasons.append("只读核查/查看询问，不创建执行任务")
                continue

            if _is_question(s):
                diag["has_question"] = True
                skipped_reasons.append("普通提问/可行性咨询/进度查询，不创建任务")
                continue

            if _USER_DENY_DONE_RE.search(s):
                ev = _make_event(
                    msg, msg_uid, c_idx, "failure_reported", "user_direct",
                    s, s, 0.86, ["用户否认此前完成结论，标记证据冲突，需重新核验"],
                    verification_status="failed",
                    raw_flags=["user_denies_completion"],
                )
                ev.conflict_flags.append("CONFLICT_USER_DENIES_COMPLETION")
                events.append(ev)
                continue

            if _USER_CANCEL_TASK_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_cancelled", "user_direct",
                    s, s, 0.89, ["用户明确取消任务", "通过疑问与假设守卫"],
                    suggested_exec_status="cancelled",
                ))
                continue

            # 句内转折冲突 / 认可设计但暂缓发布 / 部分完成优先检查
            _u_contra = _check_clause_contradiction(s)
            if _u_contra == "release_held":
                ev = _make_event(
                    msg, msg_uid, c_idx, "decision_made", "user_direct",
                    s, s, 0.85, ["用户认可方案或局部设计，但明确暂缓上线/合并/发布，禁止写入整项已验收"],
                    verification_status="unverified",
                    raw_flags=["design_approved_release_held"],
                )
                ev.conflict_flags.append("CONFLICT_RELEASE_HELD")
                events.append(ev)
                continue
            if _u_contra == "partial_failure":
                ev = _make_event(
                    msg, msg_uid, c_idx, "failure_reported", "user_direct",
                    s, s, 0.88, ["同一表述包含局部完成与后续失败/未通过，禁止判定为整体完成"],
                    verification_status="failed",
                    raw_flags=["partial_failure"],
                )
                ev.conflict_flags.append("CONFLICT_PARTIAL_FAILURE")
                events.append(ev)
                continue
            if _u_contra == "partial_untested":
                ev = _make_event(
                    msg, msg_uid, c_idx, "task_progressed", "user_direct",
                    s, s, 0.82, ["阶段性完成，仍有未测试或未开始事项，未判定为全部完成"],
                    suggested_exec_status="in_progress",
                    verification_status="unverified",
                    raw_flags=["partial_progress", "has_remaining"],
                )
                ev.conflict_flags.append("CONFLICT_PARTIAL_UNTESTED")
                events.append(ev)
                continue

            if _USER_REQ_CHANGE_RE.search(s) or (
                _SUPERSEDE_RE.search(s) and re.search(r"不需要|不用|不再|不要|改为|改成|instead of|no longer|migrate from", s, re.IGNORECASE)
            ):
                if not re.search(r"^(?:记得|别忘了|remember to|don'?t forget to)", s, re.IGNORECASE) or re.search(r"改成|改为|换成|换为|替换为|instead of", s, re.IGNORECASE):
                    events.append(_make_event(
                        msg, msg_uid, c_idx, "requirement_changed", "user_direct",
                        s, s, 0.88, ["用户明确变更或替代原有要求", "旧要求标为待替代并保留历史"],
                        raw_flags=["supersedes"],
                    ))
                    continue

            # 若以 "记得/别忘了/帮我/请" 开头且不含替换否定词，优先判为任务要求而非阻塞
            _is_explicit_reminder_req = bool(
                re.search(r"^(?:记得|别忘了|帮我|请(?!问)|remember to|don'?t forget to)", s, re.IGNORECASE)
                and not re.search(r"(?:不需要|不用|不再|不要|不做|取消|no longer|instead of)", s, re.IGNORECASE)
            )

            if _USER_RETRACT_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "requirement_retracted", "user_direct",
                    s, s, 0.85, ["用户明确否决或撤回要求/方案"],
                    raw_flags=["retracted"],
                ))
                continue

            if _USER_PAUSE_RE.search(s) and not _USER_BLOCKED_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_paused", "user_direct",
                    s, s, 0.88, ["用户明确要求暂停/搁置/封存"],
                    suggested_exec_status="paused",
                ))
                continue

            if _USER_BLOCKED_RE.search(s) and not _USER_ACCEPT_RE.search(s) and not _is_explicit_reminder_req:
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_blocked", "user_direct",
                    s, s, 0.85, ["用户说明当前事项受阻或等待外部条件"],
                    suggested_exec_status="blocked",
                ))
                continue

            if _USER_RESUME_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_resumed", "user_direct",
                    s, s, 0.86, ["用户提及恢复/重启", "若目标工作线已暂停，仍须用户显式确认"],
                    suggested_exec_status="in_progress",
                ))
                continue

            if _USER_ACCEPT_RE.search(s) and not _NOT_DONE_NEG_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "acceptance_confirmed", "user_direct",
                    s, s, 0.80, ["用户直接表达验收/确认", "仅生成待确认记录，绝不自动写入已验收"],
                    suggested_exec_status="done",
                    raw_flags=["acceptance_candidate"],
                ))
                continue

            if _USER_SWITCH_FOCUS_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_started", "user_direct",
                    s, s, 0.82, ["用户切换至另一项现有工作", "按新目标领域匹配任务，不沿用旧任务"],
                    suggested_exec_status="in_progress",
                    raw_flags=["continue_cue"],
                ))
                continue

            if re.search(r"^(?:下一步|下一阶段|\bnext step\b)", s, re.IGNORECASE):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "next_step_suggested", "user_direct",
                    s, s, 0.76, ["用户提出的下一阶段计划"],
                ))
                continue

            if _TENTATIVE_USER_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_proposed", "user_direct",
                    s, s, 0.62, ["试探性表述，不等同于正式任务或批准"],
                    raw_flags=["tentative"],
                ))
                continue

            if _USER_CONTINUE_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_started", "user_direct",
                    s, s, 0.84, ["用户要求继续现有工作", "优先关联已有活动任务而非新建重复待办"],
                    suggested_exec_status="in_progress",
                    raw_flags=["continue_cue"],
                ))
                continue

            if _USER_TASK_REQ_RE.search(s):
                has_obj = bool(_FILE_RE.search(s)) or len(_clean_text(s)) >= 6
                conf = 0.86 if has_obj else 0.72
                # 纯约束句 (含必须/禁止/不要等且无显式执行动作动词) -> requirement_added;
                # "导师要求的 PPT 提纲帮我列一个" 含显式任务动词且 "要求的" 为定语 -> task_requested!
                if _USER_REQUIREMENT_RE.search(s) and not _USER_EXPLICIT_TASK_VERB_RE.search(s):
                    events.append(_make_event(
                        msg, msg_uid, c_idx, "requirement_added", "user_direct",
                        s, s, 0.85, ["用户明确提出约束或新需求"],
                    ))
                elif _FUTURE_OR_PLAN_RE.search(s) or re.search(r"^(?:如果|假如|if\s+)", s, re.IGNORECASE):
                    events.append(_make_event(
                        msg, msg_uid, c_idx, "task_proposed", "user_direct",
                        s, s, 0.56, ["含将来或条件语态，降级为候选建议"],
                        raw_flags=["conditional_or_future"],
                    ))
                else:
                    events.append(_make_event(
                        msg, msg_uid, c_idx, "task_requested", "user_direct",
                        s, s, conf, ["用户直接提出可执行任务", "通过疑问、假设与引用守卫"],
                        suggested_exec_status="todo",
                    ))
                continue

            if _USER_REQUIREMENT_RE.search(s):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "requirement_added", "user_direct",
                    s, s, 0.83, ["用户直接提出需求或约束"],
                ))
                continue

            if _NOT_DONE_NEG_RE.search(s) and len(s) >= 8:
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_progressed", "user_direct",
                    s, s, 0.70, ["用户记录尚未完成的进展或待核验事项"],
                    suggested_exec_status="in_progress",
                ))
                continue

            skipped_reasons.append("普通陈述或讨论，未命中任务/状态信号")
            continue

        # -------- Assistant 发言 --------
        if _QUESTION_TAIL_RE.search(s) and not _AI_BLOCKED_RE.search(s):
            skipped_reasons.append("AI 追问/等待用户选择")
            continue

        # 0) 句内转折冲突 / 局部成功 + 后续失败/未验证 (例如 "测试已通过，部署失败" / "PR 已合并，但 CI 未通过")
        _a_contra = _check_clause_contradiction(s)
        if _a_contra == "release_held":
            ev = _make_event(
                msg, msg_uid, c_idx, "task_progressed", "agent_report",
                s, s, 0.84, ["AI 汇报局部通过或认可，但发布/合并暂缓，禁止判定为整项完成"],
                suggested_exec_status="in_progress",
                verification_status="unverified",
                raw_flags=["design_approved_release_held", "text_claim_only"],
            )
            ev.conflict_flags.append("CONFLICT_RELEASE_HELD")
            events.append(ev)
            continue
        if _a_contra == "partial_failure":
            ev = _make_event(
                msg, msg_uid, c_idx, "failure_reported", "agent_report",
                s, s, 0.90, ["同一表述包含局部完成与后续失败/未通过，已标记证据冲突，禁止判定为整体完成"],
                verification_status="failed",
                raw_flags=["partial_failure", "text_claim_only"],
            )
            ev.conflict_flags.append("CONFLICT_PARTIAL_FAILURE")
            events.append(ev)
            continue
        if _a_contra == "partial_untested":
            ev = _make_event(
                msg, msg_uid, c_idx, "task_progressed", "agent_report",
                s, s, 0.84, ["AI 汇报部分进展，句内仍有未完成或未测试事项", "不得误判为全部完成"],
                suggested_exec_status="in_progress",
                verification_status="unverified",
                raw_flags=["partial_progress", "has_remaining"],
            )
            ev.conflict_flags.append("CONFLICT_PARTIAL_UNTESTED")
            events.append(ev)
            continue

        # 1) 否定未完成守卫 ("测试尚未通过 / 还没完成")
        if _NOT_DONE_NEG_RE.search(s) and not (
            _AI_COMPLETE_RE.search(s) and _PARTIAL_REMAINING_RE.search(s) and not re.search(r"测试|通过|pass|build|构建|部署|fail|失败", s, re.IGNORECASE)
        ):
            # 若前半句已完成但后半句未测试/未完成 ("首页已完成，移动端还没做") -> 部分完成 task_progressed!
            if (_AI_COMPLETE_RE.search(s) or _AI_PARTIAL_QUALIFIER_RE.search(s)) and not re.search(r"失败|fail|没有通过|未通过|尚未通过|not yet passed", s, re.IGNORECASE):
                events.append(_make_event(
                    msg, msg_uid, c_idx, "task_progressed", "agent_report",
                    s, s, 0.84, ["AI 汇报部分进展，句内仍有未完成或未测试事项", "不得误判为全部完成"],
                    suggested_exec_status="in_progress",
                    verification_status="unverified",
                    raw_flags=["partial_progress", "has_remaining"],
                ))
            elif _AI_FAIL_RE.search(s) or "通过" in s or "pass" in s.lower():
                events.append(_make_event(
                    msg, msg_uid, c_idx, "failure_reported", "agent_report",
                    s, s, 0.78, ["检测到否定未完成/未通过表述，禁止误判为完成"],
                    verification_status="failed" if re.search(r"失败|fail", s, re.IGNORECASE) else "unverified",
                    raw_flags=["negated_completion"],
                ))
            else:
                skipped_reasons.append("否定未完成表述，不标记完成")
            continue

        if _AI_PROPOSAL_RE.search(s):
            ev_t = "next_step_suggested" if _AI_NEXT_STEP_RE.search(s) else "task_proposed"
            events.append(_make_event(
                msg, msg_uid, c_idx, ev_t, "agent_proposal",
                s, s, 0.84, ["AI 提出的建议/下一步，未获用户批准，不得升级为已授权任务"],
                raw_flags=["unapproved_proposal"],
            ))
            continue

        if _AI_BLOCKED_RE.search(s) and not _AI_COMPLETE_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "task_blocked", "agent_report",
                s, s, 0.85, ["AI 汇报遇到阻塞或等待外部依赖/确认"],
                suggested_exec_status="blocked",
            ))
            continue

        # AI 文本声称 "测试通过 / all tests passed" 优先于泛化的 "报错/超时" 词项 (除非出现严格失败谓词)
        if _AI_TEXT_VERIFY_CLAIM_RE.search(s) and not _AI_FAIL_STRICT_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "completion_reported", "agent_report",
                s, s, 0.80,
                ["AI 普通文本声称测试/验证通过", "非结构化工具结果，严禁直接作为独立验证证据"],
                is_text_claim_only=True,
                verification_status="unverified",
                raw_flags=["text_verify_claim_unverified"],
            ))
            continue

        # "正在排查超时逻辑" 等进行中动作优先于泛化故障关键词 (但严格失败谓词仍记为 failure_reported)
        if _AI_FAIL_RE.search(s) and not _NEGATED_FAIL_RE.search(s):
            is_action_on_bug = (
                bool(re.search(r"^(?:正在|已开始|开始|starting|started|investigating|working on)", s, re.IGNORECASE))
                or bool((_AI_COMPLETE_RE.search(s) or _AI_PARTIAL_QUALIFIER_RE.search(s)) and not _AI_FAIL_STRICT_RE.search(s))
            )
            if not is_action_on_bug:
                events.append(_make_event(
                    msg, msg_uid, c_idx, "failure_reported", "agent_report",
                    s, s, 0.83, ["AI 汇报执行失败/报错/死路"],
                    verification_status="unverified",
                    raw_flags=["text_claim_only"],
                ))
                continue

        # 6) 部分完成 (草稿/初版/大纲/框架 OR 句内存在待完成/准备加入等剩余子句) 优先于全量完成!
        if _AI_PARTIAL_QUALIFIER_RE.search(s) or (
            _AI_COMPLETE_RE.search(s) and _PARTIAL_REMAINING_RE.search(s)
        ):
            events.append(_make_event(
                msg, msg_uid, c_idx, "task_progressed", "agent_report",
                s, s, 0.83, ["AI 汇报阶段性或部分进展（含初版/草稿/大纲或待续事项），未视为整项完成"],
                suggested_exec_status="in_progress",
                verification_status="unverified",
                raw_flags=["partial_progress"],
            ))
            continue

        if _FUTURE_OR_PLAN_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "next_step_suggested", "agent_proposal",
                s, s, 0.78, ["将来时/计划表述，不代表已执行完成"],
                raw_flags=["future_tense"],
            ))
            continue

        if _AI_COMPLETE_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "completion_reported", "agent_report",
                s, s, 0.82,
                ["AI 汇报已完成（不等同于独立工具验证或用户验收）"],
                is_text_claim_only=True,
                suggested_exec_status="done",
                verification_status="unverified",
                raw_flags=["text_claim_only"],
            ))
            continue

        # AI 文本中汇报开始/已记录某任务 ("明白，我先梳理..." / "已记录，...放到单独分支")
        if re.search(r"^(?:明白|好的|收到|已记录|了解)[，,、\s]+(?:我?(?:先|马上|现在)?(?:梳理|查|看|修|改|写|做|把|处理|跟进|核对|整理|排查)|.{0,20}(?:放到|放到单独|单独分支|排进))", s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "task_started", "agent_report",
                s, s, 0.74, ["AI 确认接手并开始处理"],
                suggested_exec_status="in_progress",
                verification_status="unverified",
            ))
            continue

        if _AI_DECISION_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "decision_made", "agent_report",
                s, s, 0.74, ["AI 汇总候选决定，需用户确认后生效"],
            ))
            continue

        if _AI_STARTED_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "task_started", "agent_report",
                s, s, 0.78, ["AI 汇报开始或正在执行"],
                suggested_exec_status="in_progress",
                verification_status="unverified",
            ))
            continue

        if _AI_NEXT_STEP_RE.search(s):
            events.append(_make_event(
                msg, msg_uid, c_idx, "next_step_suggested", "agent_proposal",
                s, s, 0.74, ["AI 提议下一步计划"],
            ))
            continue

        skipped_reasons.append("AI 常规解释或说明")

    if not events and skipped_reasons:
        diag["skipped_reason"] = "; ".join(dict.fromkeys(skipped_reasons))
    return events, diag
