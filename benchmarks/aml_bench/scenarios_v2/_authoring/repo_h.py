"""Repo H — weian-access-hub (zh): 统一身份与权限中台。5 个任务:
same_error_different_module / complementary_multi_evidence / cross_language_query(中文历史, 英文查询) /
fix_buried_in_tool_output / no_verifiable_evidence(none)。对话人工撰写; 长输出由 common.zh_log 生成。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASE, DAY, D, G, S, T, write_repo, zh_log  # noqa: E402

REPO = {
    "repo_id": "weian-access-hub",
    "language": "zh",
    "domain": "企业内部的统一身份与权限中台：登录、令牌、策略判定、组织架构同步与审计",
    "stack": ["Java 17", "Spring Boot", "Redis", "MySQL", "Kafka"],
    "layout": {
        "auth/token.py": "令牌签发与刷新",
        "auth/policy.py": "权限策略判定与策略缓存",
        "api/gateway.py": "网关侧的令牌校验",
        "audit/log.py": "审计日志写入",
        "admin/role.py": "角色与权限的管理",
        "sync/org.py": "组织架构同步",
        "admin/console.py": "管理后台页面",
    },
    "conventions": "权限相关改动必须两个人评审并附带回归用例。策略缓存的改动要在预发环境用两个租户的数据验证。"
                   "排查记录在权限值班频道里，结论通常只有一句话。",
}

# ------------------------------------------------------------------ H1 same_error_different_module
h1 = T(
    "permission-denied-policy-cache", "similar_error_different_root_cause",
    "权限判定报 PermissionDeniedError，本来有权限的人也被拒了。最后是哪里的问题？",
    [S("h1", "有权限却被拒", BASE + 6 * DAY, [
        ("user", "权限判定报 PermissionDeniedError，本来有权限的人也被拒了。最后是哪里的问题？昨天下午开始大量用户进不了系统。"),
        ("tool", "$ 错误分布 最近一天\n策略判定模块 拒绝 18244 次\n网关校验模块 拒绝 311 次\n"
                 "$ 按租户统计 被拒用户\n租户甲 被拒 0 人\n租户乙 被拒 4021 人\n租户丙 被拒 39 人"),
        ("assistant", "根因在策略判定模块 auth/policy.py，也就是 PermissionDeniedError 报出来的地方："
                      "策略缓存只按角色号做键，没有带租户号，"
                      "租户乙的策略被租户丙的角色号覆盖，于是租户乙的人按别的租户的策略被判定。", "E1"),
        ("assistant", "修复：auth/policy.py 的缓存键改成租户号加角色号，并加了一个双租户的回归用例，"
                      "保证两个租户同一个角色号互不串用。", "E2"),
        ("tool", zh_log(55, "策略判定", 1)),
        ("assistant", "验证通过：预发环境用两个租户的数据跑了回归，拒绝次数回到 0。", "E3"),
    ])],
    [G("E1", ["根因在策略判定模块 auth/policy.py", "缓存只按角色号做键，没有带租户号"], "出问题的模块与原因: 策略缓存键缺少租户维度"),
     G("E2", ["缓存键改成租户号加角色号", "双租户的回归用例"], "修复方式: 缓存键带上租户号, 并补上双租户的回归用例"),
     G("E3", ["拒绝次数回到 0"], "确认结果: 预发环境双租户回归之后拒绝次数归零")],
    [D("soft", "unrelated_work", "x1", "管理后台的导出", BASE + 9 * DAY, [
        ("user", "管理后台能不能把角色列表导出来？"),
        ("assistant", "给 admin/console.py 加了导出按钮，导出的内容和页面上的列表一致。"),
        ("tool", zh_log(10, "管理后台", 2)),
    ], "同一仓库的无关改动, 与判定报错没有关系, 只用来充当背景历史"),
     D("hard", "similar_symptom_other_root_cause", "x2", "网关的拒绝错误", BASE + 12 * DAY, [
        ("user", "网关也报 PermissionDeniedError，是策略缓存那个问题吗？"),
        ("assistant", "不是。这里是 api/gateway.py 校验令牌的时候没有带上受众字段，令牌本身是对的，被网关当成越权拒绝。"
                      "修法是网关校验时带上受众字段。"),
        ("tool", zh_log(8, "网关校验", 3)),
    ], "异常名完全相同, 但出在另一个模块 (网关校验), 原因和修法都不一样")],
    "策略判定模块的根因（缓存键没有带租户号）与修复（缓存键改成租户号加角色号），以及拒绝次数回到 0 的确认。",
    "同一个异常在两个模块各出现过一次，而且网关那次还主动问了「是不是缓存那个问题」。",
    "same_error_different_module",
    "为 V2 人工撰写：还原「同一个权限异常在两个地方各查过一次」的情形。",
)

# ------------------------------------------------------------------ H2 complementary_multi_evidence
h2 = T(
    "token-refresh-cause-fix-proof", "bug_fix",
    "Token 刷新失败：根因？解法？",
    [S("h1", "刷新接口报错", BASE + 18 * DAY, [
        ("user", "凌晨开始刷新接口大面积报错，登录态过期的用户都续不上了。"),
        ("assistant", "根因：刷新接口校验签名的时候用的是旧密钥，而密钥轮换在凌晨生效了。", "E1"),
        ("user", "轮换不是每季度一次吗？这次怎么没通知？"),
        ("assistant", "轮换是按计划做的，问题在于刷新接口没有跟上新密钥。"),
        ("tool", zh_log(12, "令牌刷新", 4)),
    ]),
     S("h2", "怎么解决的", BASE + 19 * DAY, [
        ("user", "刷新接口的问题怎么解决？"),
        ("assistant", "解法：密钥轮换时新旧两把密钥同时生效十分钟，刷新接口两把都认。", "E2"),
        ("tool", zh_log(12, "令牌刷新", 5)),
    ]),
     S("h3", "后来有没有再出现", BASE + 20 * DAY, [
        ("user", "密钥再轮换的时候还会出事吗？"),
        ("assistant", "验证：token 刷新接口不再返回失败，连续两次密钥轮换都没有报错。", "E3"),
        ("tool", zh_log(50, "令牌刷新", 6)),
     ])],
    [G("E1", ["校验签名的时候用的是旧密钥", "密钥轮换在凌晨生效"], "只讲根因, 没有讲解法与后续验证"),
     G("E2", ["新旧两把密钥同时生效十分钟"], "只讲解法, 没有讲根因与后续验证"),
     G("E3", ["刷新接口不再返回失败", "连续两次密钥轮换都没有报错"], "只讲后续验证, 没有讲根因与解法")],
    [D("soft", "unrelated_work", "x1", "角色列表导出", BASE + 22 * DAY, [
        ("user", "管理后台能不能把角色列表导出来？"),
        ("assistant", "给 admin/console.py 加了导出按钮，导出的内容和页面上的列表一致。"),
        ("tool", zh_log(25, "管理后台", 7)),
    ], "同一仓库的无关改动, 与令牌刷新无关, 只用来充当背景历史"),
     D("hard", "same_subsystem_other_problem", "x2", "登录态有效期调整", BASE + 25 * DAY, [
        ("user", "登录态的有效期能不能从两小时改成八小时？"),
        ("assistant", "改了 auth/token.py 里的有效期配置，其它逻辑没有动。"),
        ("tool", zh_log(25, "令牌刷新", 8)),
    ], "同样涉及登录态和令牌, 但只是调整有效期, 与刷新报错无关")],
    "三部分各在一条消息里：根因是刷新接口校验签名时用的是旧密钥；解法是密钥轮换时新旧两把同时生效十分钟；"
    "验证是刷新接口不再返回失败。",
    "查询非常短，三个内容词分别对应根因、解法、验证；三条消息各自只覆盖一小部分，谁也不能单独回答完整。",
    "complementary_multi_evidence",
    "为 V2 人工撰写：还原「根因、解法、验证分别记在三段对话里」的情形。",
)

# ------------------------------------------------------------------ H3 cross_language_query (zh history, en query)
h3 = T(
    "org-sync-loses-access-in-english", "bug_fix",
    "After the org structure sync ran last night, users lost access to projects they should still have. "
    "What was the actual cause and how was it fixed?",
    [S("h1", "组织架构同步之后的权限丢失", BASE + 32 * DAY, [
        ("user", "昨天夜里组织架构同步之后，很多人反馈本来能进的项目进不去了。"),
        ("tool", "$ 同步任务日志 摘要\n删除旧关系 18420 条\n写入新关系 17931 条\n耗时 41 秒  中间状态持续 41 秒\n"
                 "期间权限判定请求数 81204 次"),
        ("assistant", "根因：sync/org.py 同步的时候先把旧的关系全部删掉，再把新的写进去，中间有 41 秒的空档；"
                      "这期间的权限判定全部按「没有任何关系」处理，所以用户被拒。", "E1"),
        ("assistant", "修复：同步改成先写新关系、再一次性删掉旧关系，两步放在同一个事务里，空档不复存在；"
                      "另外给判定加了一个只读的降级：同步进行中沿用上一份关系。", "E2"),
        ("tool", zh_log(60, "组织同步", 9)),
        ("assistant", "验证通过：在预发环境重放了一次同步，同步期间权限判定全部正常，没有被拒的请求。", "E3"),
    ])],
    [G("E1", ["先把旧的关系全部删掉，再把新的写进去", "中间有 41 秒的空档"], "根因: 同步时先删后写, 中间出现没有任何关系的空档"),
     G("E2", ["先写新关系、再一次性删掉旧关系", "两步放在同一个事务里"], "修复方式: 同一事务内先写后删, 并在同步期间沿用上一份关系"),
     G("E3", ["同步期间权限判定全部正常"], "确认结果: 预发环境重放同步期间没有被拒的请求")],
    [D("soft", "unrelated_work", "x1", "管理后台的导出", BASE + 35 * DAY, [
        ("user", "管理后台能不能把角色列表导出来？"),
        ("assistant", "给 admin/console.py 加了导出按钮，导出的内容和页面上的列表一致。"),
        ("tool", zh_log(30, "管理后台", 10)),
    ], "同一仓库的无关改动, 与组织同步无关, 只用来充当背景历史"),
     D("hard", "same_subsystem_other_problem", "x2", "同步任务的耗时", BASE + 38 * DAY, [
        ("user", "组织架构同步跑了四十多秒，能不能快点？"),
        ("assistant", "给同步任务加了批量写入，耗时从 41 秒降到 9 秒，逻辑没有变。"),
        ("tool", zh_log(30, "组织同步", 11)),
    ], "同样关于组织同步和那 41 秒, 但只是性能优化, 不涉及权限丢失")],
    "根因（先删后写造成 41 秒空档）与修复（同一个事务里先写后删、同步期间沿用上一份关系）的两条消息。",
    "查询是英文，而这段历史全部是中文。两者之间没有任何字面重合，查询里也没有出现任何代码标识符。",
    "cross_language_query",
    "为 V2 人工撰写：英文同事询问一段完全用中文记录的排查过程，两种语言之间没有任何字面重合，查询里也没有代码标识符。",
)

# ------------------------------------------------------------------ H4 fix_buried_in_tool_output
h4_tool = (
    "$ 发布记录 回放 最近一次策略缓存修复\n" + zh_log(75, "策略判定", 12) + "\n"
    "$ 变更内容 策略判定模块\n"
    "文件 auth/policy.py\n"
    "-    key = f\"policy:{role_id}\"\n"
    "+    key = f\"policy:{tenant_id}:{role_id}\"\n"
    "+    if tenant_id is None:\n"
    "+        raise ValueError(\"tenant_id is required for policy cache\")\n"
    "缓存有效期 300 秒 (未变)\n"
    "回滚方式: 关闭开关 POLICY_CACHE_TENANT_SCOPED 后 1 分钟内生效\n"
)
h4 = T(
    "policy-cache-what-changed", "cache_invalidation",
    "策略缓存串租户那个问题，上次上线到底改了什么？想看一下现在的缓存键长什么样。",
    [S("h1", "策略缓存修复的发布记录", BASE + 44 * DAY, [
        ("user", "策略缓存串租户那个问题，上次上线到底改了什么？想看一下现在的缓存键长什么样。"),
        ("tool", h4_tool, "E1"),
        ("user", "明白。"),
    ])],
    [G("E1", ["auth/policy.py", "key = f\"policy:{tenant_id}:{role_id}\"", "POLICY_CACHE_TENANT_SCOPED",
              "tenant_id is required for policy cache"],
       "修复内容只在工具输出里, 而且位于长回放输出之后 (1200 字符以后)")],
    [D("soft", "unrelated_work", "x1", "角色列表导出", BASE + 47 * DAY, [
        ("user", "管理后台能不能把角色列表导出来？"),
        ("assistant", "给 admin/console.py 加了导出按钮，导出的内容和页面上的列表一致。"),
        ("tool", zh_log(30, "管理后台", 13)),
    ], "同一仓库的无关改动, 与策略缓存无关, 只用来充当背景历史"),
     D("hard", "same_subsystem_other_problem", "x2", "缓存有效期调整", BASE + 50 * DAY, [
        ("user", "策略缓存的有效期能不能从五分钟改成一分钟？改角色之后要等太久。"),
        ("assistant", "把 auth/policy.py 里的缓存有效期从 300 秒改成 60 秒，缓存键没有动。"),
        ("tool", zh_log(30, "策略判定", 14)),
    ], "同样是策略缓存的改动, 但只是有效期, 不涉及缓存键")],
    "工具输出靠后的一段：auth/policy.py 的缓存键改成了租户号加角色号，缺少租户号时直接报错，以及回滚开关。",
    "没有人把修复写成结论，唯一的记录是一段很长的回放输出，真正的变更在 1200 字符之后。",
    "fix_buried_in_tool_output",
    "为 V2 人工撰写：还原「修复只留在发布记录后半段」的情形。",
)

# ------------------------------------------------------------------ H5 no_verifiable_evidence (none)
h5 = T(
    "i18n-ui-research-question", "no_relevant_history",
    "有没有调研过多语言界面的支持？",
    [S("h1", "角色列表导出", BASE + 55 * DAY, [
        ("user", "管理后台能不能把角色列表导出来？"),
        ("assistant", "给 admin/console.py 加了导出按钮，导出的内容和页面上的列表一致，格式是表格。"),
        ("tool", zh_log(45, "管理后台", 15)),
    ]),
     S("h2", "同步任务的耗时", BASE + 58 * DAY, [
        ("user", "组织架构同步跑了四十多秒，能不能快点？"),
        ("assistant", "给同步任务加了批量写入，耗时从 41 秒降到 9 秒，逻辑没有变。"),
        ("tool", zh_log(45, "组织同步", 16)),
    ])],
    [],
    [D("soft", "unrelated_work", "x1", "管理后台的配色", BASE + 61 * DAY, [
        ("user", "管理后台的按钮颜色能不能统一一下？"),
        ("assistant", "把 admin/console.py 里三种按钮颜色统一成一种，只是样式调整。"),
        ("tool", zh_log(30, "管理后台", 17)),
    ], "同一仓库的无关改动, 与多语言无关, 只用来充当背景历史"),
     D("hard", "tool_log_noise", "x2", "角色名的字符集", BASE + 64 * DAY, [
        ("user", "有角色名里带特殊字符，导出之后变成乱码。"),
        ("assistant", "导出时没有按八进制转义写文件头，加上之后中文角色名就正常了。"),
        ("tool", zh_log(30, "管理后台", 18)),
    ], "同样和文字显示有关, 容易被当成和语言相关, 其实只是导出文件的编码问题")],
    "没有可以返回的内容：没有任何会话讨论过多语言、国际化或任何相关方案。",
    "查询在这个仓库里是一个真正的未知。干扰会话只是碰巧提到了中文字符的显示。",
    "no_verifiable_evidence",
    "为 V2 人工撰写：真正的未知查询，仓库历史全部围绕权限、同步与管理后台，从未讨论过多语言。",
    no_answer_type="none",
    misleading_evidence=[{"session_id": "x2", "message_indexes": [0, 1],
                          "why": "提到中文字符显示成乱码, 容易被当成和语言有关, 其实只是文件编码问题"}],
)

REPO_TASKS = [h1, h2, h3, h4, h5]

if __name__ == "__main__":
    write_repo(REPO, REPO_TASKS)
