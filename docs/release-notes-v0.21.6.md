# Context Vault v0.21.6 — 交接记忆回声室阻断、未建档防串注升级与精准计数修复

> 发布版本：Context Vault v0.21.6（纯 Python 3.9+ 标准库、零第三方依赖）

## 核心修复与改进

- **根治自动续接「记忆回声室」与重复约束输出**：
  - `tools/cv_memory.py` 新增 `_strip_injected_handoff_prefix()`，在 `extract_memories_v2` 解析用户消息前自动剥离 Context Vault 自动续接交接包外壳与系统元数据（仅保留本轮用户真实新诉求），并在 `_memory_line_noise()` 中拦截含 `[来源: 记忆 #...]` / `[来源: 任务 ...]` / `[来源: 快照 ...]` 的引用回声行，彻底阻止历史约束被二次抽取滚雪球；
  - `tools/cv_handoff_project.py` 在渲染项目交接包约束时自动清洗旧库残留的尾部 `[来源: 记忆 #...]` 标签并按规范化文本去重，同时支持按条传入 `constraint_filter`。
- **升级未建档 `auto_*` 项目防串注保护（外部文件借壳屏蔽 + 逐条相关性过滤）**：
  - `tools/cv_server_continuity.py` 新增 `_session_files_outside_workspace()`：当会话操作或提及的业务文件全部位于当前工作区目录树之外（如在某项目窗口中临时处理外部目录文档）时，跳过注入该未建档工作区的历史记忆；
  - 剥离历史续接首轮的自动交接包外壳与文件路径，扩充中文科研/开发通用停用词表并将单条中文匹配门槛提升至 3 个非停用词；由“单条命中全项目放行”改为**逐条过滤**，仅放行与当前会话主题真正相关的单条约束。
- **修复注入记忆计数虚高**：
  - `tools/cv_server_continuity.py` 的 `_count_injected_project_stats()` 改按包含 `[来源: 记忆 #` 的实际有效列表行数统计，每行最多计 1 条，不再因多来源标签重复计数。

## 下载与校验

- Windows 免装 Python 单文件托盘版：`ContextVault.exe`（17.91 MiB / 18,783,841 字节）
  - SHA-256：`4e88ab1c776ec3cb5d5d9bfd917a63b88d2fe361b51f36f763491c94e426758d`
- Python Wheel 离线安装包：`context_vault-0.21.6-py3-none-any.whl`（745.5 KiB / 763,430 字节）
  - SHA-256：`68848683d789409432ee8ba2501e4223d28af1123b82fc077bb6e636d504d1d5`
