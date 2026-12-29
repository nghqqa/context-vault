# Context Vault v0.21.2 — Antigravity Hook Windows 编码修复与冷缓存策略调优

> 发布版本：Context Vault v0.21.2（纯 Python 3.9+ 标准库、零第三方依赖）

## 核心修复与改进

- **修复 Windows GBK 编码导致 Antigravity Hook 失效与双窗并行（P0）**：
  - Antigravity 宿主拉起插件 Python 进程时未设置 `PYTHONUTF8=1`，Windows 下 `stdin`/`stdout` 默认走 CP936/GBK，导致含中文卡片的 Hook 输出被 Go `protojson` 拒绝并 Fail-Open，进而丢失 `terminationBehavior: "terminate"`（旧窗未被拦住、与新窗双窗并行）及全部提示卡片；
  - `plugins/context-vault-agy/src/paths.py`、`hook_pre.py`、`hook_post.py`、`hook_stop.py` 统一改用 raw UTF-8 字节读 `stdin`（清理孤立代理字符）并以 `ensure_ascii=True` 纯 ASCII/UTF-8 字节写 `stdout`，彻底免疫系统代码页差异；`sidecars/bridge/run.py` 启动时同步将 stdout/stderr 重置为 UTF-8；
  - 对齐 `hooks.json`（`PreInvocation` 超时 `15s → 35s`）、Hook Bridge 请求（`28s`）与 Sidecar 调 Vault 同步超时（`10s`），消除同步偏慢引发的超时竞态。
- **冷缓存阈值调优与真实缓存重置检测（P1）**：
  - 根据实机实测（闲置 49 分钟仍维持 `>98%` 服务端缓存命中），将默认放凉阈值 `coldIdleMinutes` 由 `45` 分钟调优至 **`90` 分钟**，避免误杀仍在命中的热缓存会话；
  - `policy.py` 新增基于真实 `cache_read_tokens` 骤降（`latestCacheReset`）的非打断确认卡片提醒，达到 `coldMinContextK` 时即给出准确换窗建议。
- **控制台快照状态与服务端健壮性**：
  - `tools/ui/console_snapshots.js` 将 `no_assistant_text` 区分展示为中性标签 `无回复`（同步时尚无助手文本回复，可能仍在调用工具），不再与真实异常混标为 `! 缺损`；
  - `tools/cv_server.py` 在拒绝小体量异常 POST 请求前先排空请求体，修复 Windows CI 偶发 `WinError 10053` TCP RST 抖动。

## 下载与校验

- Windows 免装 Python 单文件托盘版：`ContextVault.exe`（17.90 MiB / 18,773,839 字节）
  - SHA-256：`2e1a88d523a5908e3286d0538aa222bf65eb7688a6847b9e9fabaf879533ea27`
- Python Wheel 离线安装包：`context_vault-0.21.2-py3-none-any.whl`（738.0 KiB / 755,713 字节）
  - SHA-256：`f884b3c2b5babc8d3dba0595563defa191ca01b929e4febedd692f5c778f08b4`
