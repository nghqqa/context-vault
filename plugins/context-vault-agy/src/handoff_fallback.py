"""Offline structured handoff fallback and `.user_uploaded/` attachment rescue."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from paths import is_valid_conv_id, plugin_data_dir, safe_child_path


def rescue_attachments(
    conv_id: str,
    attached_files: list[str],
    *,
    data_dir: Path | None = None,
) -> list[str]:
    """Copy `.user_uploaded/` attachments into `PLUGIN_DATA/assets/<convId>/` so they survive handoff."""
    if not attached_files:
        return []
    dd = data_dir or plugin_data_dir()
    safe_cid = conv_id if is_valid_conv_id(conv_id) else "unknown"
    dest_dir = safe_child_path(dd, "assets", safe_cid)
    rescued: list[str] = []
    for raw in attached_files:
        s = str(raw or "").strip()
        if not s:
            continue
        src = Path(s)
        if ".user_uploaded" in s and src.is_file():
            try:
                dest_dir.mkdir(parents=True, exist_ok=True)
                target = safe_child_path(dest_dir, src.name)
                if target.resolve() != src.resolve():
                    shutil.copy2(src, target)
                rescued.append(str(target))
                continue
            except Exception:
                pass
        rescued.append(s)
    return rescued


def build_offline_handoff(
    *,
    conversation_id: str,
    workspace_paths: list[str],
    tx_summary: dict[str, Any],
    trigger_type: str,
    context_tokens: int,
    idle_minutes: float,
    current_user_input: str,
    attached_files: list[str],
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Generate a concise local handoff package when Context Vault HTTP service is offline."""
    rescued = rescue_attachments(conversation_id, attached_files, data_dir=data_dir)
    lines = [
        "# 会话续接摘要（Context Vault 离线降级模式）",
        "",
        f"> 提示：本地 Context Vault 服务当前不可达，本次交接由本地 `transcript.jsonl` 生成；为避免未入库丢失，旧会话将保持 `keep`（不归档）。",
        f"> 触发方式：`{trigger_type}` · 原上下文：`{context_tokens:,}` tokens · 闲置：`{idle_minutes:.1f}` 分钟 · 原会话：`{conversation_id or '未知'}`",
    ]
    if workspace_paths:
        lines.append(f"> 工作目录：`{workspace_paths[0]}`")
    recent_files = tx_summary.get("recentFiles") or []
    if recent_files:
        lines.append("\n## 近期关键文件")
        for fp in recent_files[-12:]:
            lines.append(f"- `{fp}`")
    recent_turns = tx_summary.get("recentTurns") or []
    if recent_turns:
        lines.append("\n## 近期进展摘录")
        for tr in recent_turns[-6:]:
            role = "用户" if tr.get("role") == "user" else "助手"
            snippet = str(tr.get("text") or "").replace("\n", " ")[:280]
            lines.append(f"- **{role}**：{snippet}")
    if current_user_input:
        lines.append("\n## 当轮用户新诉求")
        lines.append(current_user_input)
    if rescued:
        lines.append("\n## 附件路径（已本地保护）")
        for af in rescued:
            lines.append(f"- `{af}`")

    handoff_md = "\n".join(lines)
    prompt_parts = [
        "以下是基于本地会话记录生成的续接摘要（Context Vault 离线降级模式，请直接继续推进任务）：",
        "",
        handoff_md,
    ]
    if current_user_input:
        prompt_parts.extend(["", "---", "请直接回应用户本轮最新请求：", current_user_input])
    if rescued:
        prompt_parts.extend(["", "（请先读取上述附件路径以获取完整上下文。）"])

    return {
        "ok": True,
        "mode": "offline_fallback",
        "project_id": None,
        "project_name": None,
        "ingested": False,
        "handoff_markdown": handoff_md,
        "continuation_prompt": "\n".join(prompt_parts),
        "summary_stats": {"memories": 0, "open_tasks": 0, "blockers": 0},
        "rescued_files": rescued,
    }
