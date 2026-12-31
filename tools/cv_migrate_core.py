"""跨端会话转换器与单项导入核心 (Codex / Claude / ZCode / DSH / Markdown)。"""
from __future__ import annotations

from collections import Counter
import datetime as dt
import hashlib
import json
import ntpath
import os
import re
import shutil
import sqlite3
import time
import uuid
from pathlib import Path

from cv_core import cv_mod as _cv, estimate_text_tokens, live_context, writer_lock
from cv_migrate_brief import blocks_to_brief, estimate_tokens


def cmd_diff(args):
    env = _cv().load_snapshot(args, args.snapshot_id)
    c, blocks, s = env["capture"], env["conversation"], env["stats"]
    from collections import Counter
    dist = Counter(b["type"] for b in blocks)
    live, comp_summary = live_context(blocks)
    live_dist = Counter(b["type"] for b in live)
    print(f"快照 {args.snapshot_id}  ({c.get('agent')} ← {c.get('source_format')}, "
          f"completeness={c.get('completeness')})")
    print(f"  历史块分布: {dict(dist)}")
    if comp_summary is not None:
        print(f"  压缩边界: {dist.get('compaction', 0)} 次, 活上下文 = 最后一次压缩后的 "
              f"{len(live)} 块 {dict(live_dist)}")
        print(f"  迁移语义: stateless replay — 摘要注入为首条 user 消息, 压缩前历史仅供审计")
    print(f"  活上下文估算 token: ~{estimate_tokens(live):,}")
    print(f"  历史累计: 入={s['tokens_in']:,} 出={s['tokens_out']:,} cache读={s['cache_read']:,} "
          f"(usage_events={s['usage_events']})")
    imm = []
    if c.get("completeness") == "no_assistant_text":
        imm.append("assistant 文本缺失 (源转录不含) — 目标会话将只有 user/tool 视角")
    if dist.get("thinking"):
        imm.append(f"thinking×{dist['thinking']} — 仅明文摘要可迁移 (加密推理已丢弃)")
    if dist.get("agent_message"):
        imm.append(f"agent_message×{dist['agent_message']} — 降级为带标注的 assistant 文本")
    if dist.get("image"):
        imm.append(f"image×{dist['image']} — v0.1 跳过")
    if s["blocks_dropped"]:
        imm.append(f"源文件被丢弃行: {s['blocks_dropped']} (developer 注入/无移植语义行)")
    print("  不可迁移项 (诚实清单):")
    for x in imm or ["(无)"]:
        print(f"    - {x}")


def _deterministic_session_id(env: dict) -> str:
    """同一源会话 (agent+session_ref) 恒定派生 uuid4 格式 id。
    重复导出/会话演进后重导出 = 目标端同名覆盖 (原位更新), 不再产生并排副本;
    uuid5 摘要改写版本位为 4 — smigrate/_require_uuid4 与各目标格式都强校验 uuid4。"""
    ref = (env.get("capture") or {}).get("session_ref") or env.get("_sid") or _cv().snapshot_id(env)
    agent = (env.get("capture") or {}).get("agent") or "unknown"
    b = bytearray(uuid.uuid5(uuid.NAMESPACE_URL, f"context-vault:export:{agent}:{ref}").bytes)
    b[6] = (b[6] & 0x0F) | 0x40
    b[8] = (b[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(b)))


def blocks_to_codex(env: dict, strip_thinking: bool, session_id: str | None = None) -> tuple:
    """生成 Codex rollout 行 (结构对齐本机实测 codex-cli 0.153.4, 见 snapshot-format.md 附录 A)。
    返回 (lines, dropped, session_id, filename)。两个硬约束 (实测逆向):
    ① 文件名必须含 session UUID — resume 按文件名 rollout-*-<uuid>.jsonl 定位;
    ② 生命周期事件链 (task_started/…/task_complete) 缺失时 thread-store 判 rollout 为空。
    兼容性枚举字段 (source/originator/cli_version) 用合法值; 迁移来源在首条 user 消息声明。
    session_id 缺省随机; 传入确定性 id 时文件名时间戳也从源会话首块取, 路径级幂等。"""
    sid = session_id or str(uuid.uuid4())
    turn_id = str(uuid.uuid4())
    cwd = env["capture"].get("cwd") or str(Path.cwd())
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    dropped = 0
    fname_ts = dt.datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
    if session_id:  # 确定性导出: 文件名也要确定, 否则同 id 不同名 = resume 歧义
        first_ts = next((b.get("ts") for b in env["conversation"] if b.get("ts")), env.get("created_at"))
        try:
            fname_ts = dt.datetime.fromisoformat(
                str(first_ts).replace("Z", "+00:00")).strftime("%Y-%m-%dT%H-%M-%S")
        except (ValueError, AttributeError):
            fname_ts = "1970-01-01T00-00-00"
    # ordinal 必须是数字: codex-rs RolloutLine.ordinal 是 Option<u64>, JSON 字符串会被
    # serde 拒绝 → 整行解析失败被静默跳过 → thread-store 报 "rollout is empty"
    # (实测 0.153.4 CLI 写数字 ordinal; 0.158 桌面端写字符串——两代互不兼容)
    lines = [{"timestamp": now, "ordinal": 0, "type": "session_meta",
              "payload": {
                  "session_id": sid, "id": sid, "timestamp": now, "cwd": cwd,
                  "originator": "codex_exec", "cli_version": "0.153.4",
                  "source": "exec", "thread_source": "user",
                  "model_provider": "custom",
                  # 以下三项为 0.153.4 thread-store 反序列化所需的结构占位
                  "base_instructions": {"text": "You are Codex, an agent based on GPT-6. [context-vault migrated session]",
                                        "provenance": {"type": "model", "model": env["capture"].get("model") or "gpt-6.1-sol"}},
                  "history_mode": "paginated",
                  "context_window": {"window_id": str(uuid.uuid4())}}}]
    ord_ = 1
    live, comp_summary = live_context(env["conversation"])
    last_assistant = ""

    def emit(obj):
        nonlocal ord_
        obj.update({"timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                    "ordinal": ord_})
        ord_ += 1
        lines.append(obj)

    started_at = int(time.time())

    def item_done(item):
        ms = int(time.time() * 1000)
        emit({"type": "event_msg", "payload": {"type": "item_completed", "thread_id": sid,
              "turn_id": turn_id, "item": item, "started_at_ms": ms, "completed_at_ms": ms}})

    emit({"type": "event_msg", "payload": {"type": "task_started", "turn_id": turn_id,
          "started_at": started_at, "model_context_window": 258400,
          "collaboration_mode_kind": "default"}})
    # turn_context 是 thread 重建的 turn 边界锚点 (缺失 → list_turns 空 → reconcile 出空 thread)
    emit({"type": "turn_context", "payload": {"turn_id": turn_id, "root_turn_id": turn_id,
          "cwd": cwd, "workspace_roots": [cwd], "current_date": dt.date.today().isoformat(),
          "approval_policy": "never", "sandbox_policy": {"type": "danger-full-access"}}})
    if comp_summary:
        summary_text = f"[context-vault 迁移摘要] 此前会话经过压缩, 摘要如下:\n\n{comp_summary}"
        emit({"type": "response_item", "payload": {"type": "message", "id": f"msg_{uuid.uuid4()}",
              "role": "user", "content": [{"type": "input_text", "text": summary_text}]}})
        item_done({"type": "UserMessage", "id": str(uuid.uuid4()),
                   "content": [{"type": "text", "text": summary_text, "text_elements": []}]})
    for b in live:
        bt = b["type"]
        if bt == "text":
            if b["role"] == "developer":
                dropped += 1  # spec §3.1 裁决: developer 注入不迁移 (源 agent 环境提示, 对目标无意义)
                continue
            ct = "input_text" if b["role"] in ("user", "developer") else "output_text"
            if b["role"] == "assistant":
                last_assistant = b["content"]
            emit({"type": "response_item", "payload": {"type": "message", "id": f"msg_{uuid.uuid4()}",
                  "role": b["role"], "content": [{"type": ct, "text": b["content"]}]}})
            if b["role"] == "user":
                item_done({"type": "UserMessage", "id": str(uuid.uuid4()),
                           "content": [{"type": "text", "text": b["content"], "text_elements": []}]})
            elif b["role"] == "assistant":
                item_done({"type": "AgentMessage", "id": f"msg_{uuid.uuid4().hex[:24]}",
                           "content": [{"type": "Text", "text": b["content"]}], "phase": "final_answer"})
        elif bt == "thinking" and not strip_thinking:
            rid = f"rs_{uuid.uuid4().hex[:24]}"
            emit({"type": "response_item", "payload": {"type": "reasoning", "id": rid,
                  "summary": [{"type": "summary_text", "text": b["summary"]}]}})
            item_done({"type": "Reasoning", "id": rid,
                       "summary_text": [b["summary"]], "raw_content": []})
        elif bt == "tool_call":
            name = b["name"]
            if b.get("namespace"):
                name = f"{b['namespace']}.{name}"
            args = b.get("arguments", {})
            emit({"type": "response_item", "payload": {"type": "function_call", "id": f"fc_{uuid.uuid4().hex[:24]}",
                  "name": name, "arguments": json.dumps(args, ensure_ascii=False), "call_id": b["call_id"]}})
        elif bt == "tool_result":
            if not b.get("call_id"):
                dropped += 1
                continue
            emit({"type": "response_item", "payload": {"type": "function_call_output",
                  "id": f"fco_{uuid.uuid4()}", "call_id": b["call_id"], "output": b["content"]}})
        elif bt == "agent_message":
            last_assistant = b["content"]  # task_complete.last_agent_message 与 text 分支同权 (B05 同源)
            emit({"type": "response_item", "payload": {"type": "message", "id": f"msg_{uuid.uuid4()}",
                  "role": "assistant", "content": [{"type": "output_text",
                  "text": f"[{b.get('author')} → {b.get('recipient')}] {b['content']}"}]}})
    s = env["stats"]
    if s.get("usage_events"):
        usage = {"input_tokens": s["tokens_in"], "cached_input_tokens": s["cache_read"],
                 "cache_write_input_tokens": s["cache_write"],
                 "output_tokens": s["tokens_out"],
                 "reasoning_output_tokens": s["reasoning_tokens"],
                 "total_tokens": s["total_tokens"]}
        emit({"type": "token_usage_record", "payload": {"thread_id": sid, "turn_id": turn_id,
              "session_id": sid, "usage": usage, "turn_token_usage": usage}})
        emit({"type": "event_msg", "payload": {"type": "token_count", "info": {
              "total_token_usage": usage, "last_token_usage": usage,
              "model_context_window": 258400}}})
    done_at = int(time.time())
    emit({"type": "event_msg", "payload": {"type": "task_complete", "turn_id": turn_id,
          "last_agent_message": last_assistant[:2000], "started_at": started_at,
          "completed_at": done_at, "duration_ms": (done_at - started_at) * 1000}})
    return lines, dropped, sid, f"rollout-{fname_ts}-{sid}.jsonl"


def utc_z() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def blocks_to_claude(env: dict, strip_thinking: bool, session_id: str | None = None) -> tuple:
    """生成 Claude Code 2.x 会话文件 (~/.claude/projects/<encoded-cwd>/<uuid>.jsonl)。
    行结构按本机实测 claude 2.1.181 转录对齐 (2026-10-27 逆向验证)。
    返回 (lines, dropped)。session_id 缺省随机, 传入确定性 id 供原位更新。"""
    session = session_id or str(uuid.uuid4())
    cwd = env["capture"].get("cwd") or str(Path.cwd())
    model = env["capture"].get("model") or "unknown"
    live, comp_summary = live_context(env["conversation"])
    lines, parent, dropped = [], None, 0

    def emit(typ, message):
        nonlocal parent
        u = str(uuid.uuid4())
        row = {"parentUuid": parent, "isSidechain": False, "type": typ, "message": message,
               "uuid": u, "timestamp": utc_z(), "userType": "external",
               "entrypoint": "cv-migrate", "cwd": cwd, "sessionId": session, "version": "2.1.181"}
        lines.append(row)
        parent = u

    if comp_summary:
        emit("user", {"role": "user", "content":
              f"[context-vault 迁移摘要] 此前会话经过压缩, 摘要如下:\n\n{comp_summary}"})
    for b in live:
        bt = b["type"]
        if bt == "text":
            if b["role"] == "developer":
                dropped += 1  # spec §3.1 裁决: developer 注入不迁移
                continue
            if b["role"] == "user":
                emit("user", {"role": "user", "content": b["content"]})
            else:
                mid = "msg_" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M%S") + uuid.uuid4().hex[:12]
                emit("assistant", {"id": mid, "type": "message", "role": "assistant", "model": model,
                     "content": [{"type": "text", "text": b["content"]}], "stop_reason": "end_turn"})
        elif bt == "thinking" and not strip_thinking:
            # thinking 摘要并入 assistant 文本 (避免空 signature 被 API 校验拒绝)
            mid = "msg_" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M%S") + uuid.uuid4().hex[:12]
            emit("assistant", {"id": mid, "type": "message", "role": "assistant", "model": model,
                 "content": [{"type": "text", "text": f"[reasoning summary] {b['summary']}"}],
                 "stop_reason": "end_turn"})
        elif bt == "tool_call":
            mid = "msg_" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M%S") + uuid.uuid4().hex[:12]
            emit("assistant", {"id": mid, "type": "message", "role": "assistant", "model": model,
                 "content": [{"type": "tool_use", "id": b["call_id"], "name": b["name"],
                              "input": b.get("arguments", {})}], "stop_reason": "tool_use"})
        elif bt == "tool_result":
            if not b.get("call_id"):
                dropped += 1
                continue
            emit("user", {"role": "user", "content": [{"type": "tool_result",
                 "tool_use_id": b["call_id"], "content": b["content"],
                 "is_error": bool(b.get("is_error"))}]})
        elif bt == "agent_message":
            mid = "msg_" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M%S") + uuid.uuid4().hex[:12]
            emit("assistant", {"id": mid, "type": "message", "role": "assistant", "model": model,
                 "content": [{"type": "text",
                              "text": f"[{b.get('author')} → {b.get('recipient')}] {b['content']}"}],
                 "stop_reason": "end_turn"})
    return lines, dropped


def claude_project_dir(cwd: str) -> Path:
    # 实测 claude 2.1.181: C:\Users\x → C--Users-x (':' 与 '\' 均替换为 '-')
    return _cv().CLAUDE_PROJECTS / re.sub(r"[^A-Za-z0-9-]", "-", cwd.replace("\\", "/"))


def _zcode_project_id(cwd: str) -> str:
    """实测规律: C:\\Users\\ngh\\.zcode\\workspace\\default → proj_c-users-ngh-.zcode-workspace-default
    (小写; ':' 与 '\\' → '-'; '.' 保留)。"""
    slug = (cwd or "").lower().replace("/", "\\").replace(":", "-").replace("\\", "-").strip("-")
    return "proj_" + re.sub(r"-+", "-", slug)


def blocks_to_zcode(env: dict, strip_thinking: bool, session_id: str | None = None) -> dict:
    """生成 ZCode 主库 (db.sqlite session/message/part) 行组 — export_zcode_session 的逆变换。
    结构按真库样本 (2026-11-16): message.data{role,time,modelId} + part.data{type} =
    text/reasoning/tool{callID,tool,state{status,input,output[,error]}}。
    返回 {session: {...}, messages: [...], parts: [...]}; id 由确定性 session_id 派生 → 重导幂等。"""
    sess_id = session_id or str(uuid.uuid4())
    cwd = env["capture"].get("cwd") or ""
    model = env.get("capture", {}).get("model") or None
    rng = _cv()._session_epoch_range(env)
    t0 = int(rng[0] * 1000) if rng else int(time.time() * 1000)
    t1 = int(rng[1] * 1000) if rng else t0
    messages, parts = [], []

    def msg(role, ms):
        data = {"role": role, "time": {"created": ms}}
        if role == "assistant":
            data["time"]["completed"] = ms
            if model:
                data["modelId"] = model
        mid = f"msg_cvimp_{uuid.uuid4().hex[:8]}_{len(messages):04d}"
        if messages:
            data["parentID"] = messages[-1]["id"]
        messages.append({"id": mid, "session_id": sess_id, "sequence": len(messages),
                         "time_created": ms, "time_updated": ms, "data": data})
        return messages[-1]

    def part(m, data):
        parts.append({"id": f"prt_cvimp_{uuid.uuid4().hex[:8]}_{len(parts):04d}",
                      "message_id": m["id"], "session_id": sess_id,
                      "time_created": m["time_created"], "time_updated": m["time_created"],
                      "sequence": len([p for p in parts if p["message_id"] == m["id"]]),
                      "data": data})
        return parts[-1]

    live, comp_summary = live_context(env["conversation"])
    mspan = max(1, (t1 - t0) // (len(live) + 1))
    cur_ms = t0
    tool_parts_by_call_id: dict[str, dict] = {}
    if comp_summary:  # 与 codex/claude 导出同语义: 压缩边界前内容以摘要垫底
        m = msg("user", cur_ms)
        part(m, {"type": "text", "text":
                 f"[context-vault 迁移摘要] 此前会话经过压缩, 摘要如下:\n\n{comp_summary}"})
    for b in live:
        cur_ms = min(cur_ms + mspan, t1)
        bt = b["type"]
        if bt == "text":
            role = b.get("role") or "assistant"
            if role == "developer":
                continue  # spec §3.1 裁决: developer 注入不迁移
            m = msg("user" if role == "user" else "assistant", cur_ms)
            part(m, {"type": "text", "text": b["content"]})
        elif bt == "thinking" and not strip_thinking:
            if messages and messages[-1]["data"]["role"] == "assistant":
                part(messages[-1], {"type": "reasoning", "text": b["summary"]})
            else:
                m = msg("assistant", cur_ms)
                part(m, {"type": "reasoning", "text": b["summary"]})
        elif bt == "tool_call":
            m = msg("assistant", cur_ms)
            p_entry = part(m, {"type": "tool", "callID": b.get("call_id"), "tool": b.get("name"),
                               "state": {"status": "completed", "input": b.get("arguments", {})}})
            cid = b.get("call_id")
            if cid:
                tool_parts_by_call_id[cid] = p_entry
        elif bt == "tool_result":
            cid = b.get("call_id")
            target_part = tool_parts_by_call_id.get(cid) if cid else None
            if target_part is None and parts and parts[-1]["data"].get("type") == "tool" \
                    and parts[-1]["data"].get("callID") == cid:
                target_part = parts[-1]
            if target_part is None:
                continue  # 无调用可挂 (与 claude/codex 导出同丢弃口径)
            st = {"status": "error" if b.get("is_error") else "completed",
                  "output": b["content"]}
            if b.get("is_error"):
                st["error"] = str(b["content"])[:300]
            target_part["data"]["state"].update(st)
        elif bt == "agent_message":
            m = msg("assistant", cur_ms)
            part(m, {"type": "text", "text":
                     f"[{b.get('author')} → {b.get('recipient')}] {b['content']}"})
    title = (env.get("capture") or {}).get("originator") \
        or _cv()._antigravity_first_user_text(env) or "(导入会话)"
    return {"session": {"id": sess_id, "project_id": _zcode_project_id(cwd) if cwd else None,
                        "slug": sess_id, "directory": cwd, "path": cwd, "title": title[:120],
                        "time_created": t0, "time_updated": t1},
            "messages": messages, "parts": parts}


def _backup_sqlite_online(src_path: Path, dst_path: Path) -> None:
    """使用 SQLite Online Backup API 备份数据库（WAL 安全），失败时回退 shutil.copy2。"""
    src_conn = None
    dst_conn = None
    try:
        src_conn = sqlite3.connect(str(src_path), timeout=15)
        dst_conn = sqlite3.connect(str(dst_path))
        src_conn.backup(dst_conn)
    except sqlite3.Error:
        if dst_conn is not None:
            try:
                dst_conn.close()
            except sqlite3.Error:
                pass
            dst_conn = None
        if dst_path.exists():
            try:
                dst_path.unlink()
            except OSError:
                pass
        shutil.copy2(src_path, dst_path)
    finally:
        if dst_conn is not None:
            try:
                dst_conn.close()
            except sqlite3.Error:
                pass
        if src_conn is not None:
            try:
                src_conn.close()
            except sqlite3.Error:
                pass


def do_import_zcode(vault: Path, env: dict, sid: str, apply: bool,
                    session_id: str | None = None, db_path: Path | None = None,
                    skip_backup: bool = False) -> dict:
    """写回 ZCode 主库 (实验性): 默认 dry-run 出行数预览; --apply 先备份再事务写入。
    会话 id 确定性派生 → 重导 = 同会话原位更新 (messages/parts 重写)。
    ZCode 运行中内存有缓存, 写入后需重启 ZCode 才能在会话列表看到。"""
    sess = blocks_to_zcode(env, False, session_id=session_id)
    sess_id = sess["session"]["id"]
    dest = str(db_path or _cv().ZCODE_DB)
    if not apply:
        preview = vault / "outbox" / f"zcode-import-{sid[:14]}.json"
        _cv().atomic_write_text(preview, json.dumps(
            {"session_id": sess_id, "dest": dest, "title": sess["session"]["title"],
             "messages": len(sess["messages"]), "parts": len(sess["parts"]),
             "cwd": sess["session"]["directory"]}, ensure_ascii=False, indent=1))
        return {"lines": len(sess["messages"]), "dropped": 0, "dest": str(preview),
                "new_sid": sess_id, "applied": False}
    zdb = Path(dest)
    if not zdb.exists():
        raise _cv().BadMigrateTarget(f"ZCode 主库不存在: {zdb}")
    backup = None
    backup_note = ""
    if not skip_backup:
        backup_dir = vault / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / f"zcode-import-backup-{dt.datetime.now():%Y%m%d-%H%M%S}.sqlite"
        _backup_sqlite_online(zdb, backup)
        backup_note = f"备份 {backup.name}; "
    conn = sqlite3.connect(zdb, timeout=15)
    try:
        conn.execute("PRAGMA busy_timeout=15000")
        ver = conn.execute("SELECT version FROM session ORDER BY time_created LIMIT 1").fetchone()
        srow = dict(sess["session"])
        srow["version"] = ver[0] if ver and ver[0] else "0.17.1"
        srow["task_type"] = "interactive"
        srow["title_source"] = "first_input"  # NOT NULL (真库 schema), 默认值即此
        srow["permission"] = json.dumps({"mode": "yolo"})
        # 目标库可能是更老的 schema: 只写双方都有的列, NOT NULL 缺口填默认
        cols = [r[1] for r in conn.execute("PRAGMA table_info(session)")]
        notnull = {r[1] for r in conn.execute("PRAGMA table_info(session)") if r[3]}
        for c in notnull - set(srow) - set(("project_id", "slug", "directory", "title",
                                            "version", "time_created", "time_updated")):
            dflt = next((r[4] for r in conn.execute("PRAGMA table_info(session)") if r[1] == c), None)
            srow[c] = dflt
        cur = conn.execute("SELECT 1 FROM session WHERE id=?", (sess_id,)).fetchone()
        if cur:  # 原位更新: 清旧内容再写新版
            conn.execute("DELETE FROM part WHERE session_id=?", (sess_id,))
            conn.execute("DELETE FROM message WHERE session_id=?", (sess_id,))
            set_clause = ",".join(f"{c}=?" for c in cols)
            conn.execute(f"UPDATE session SET {set_clause} WHERE id=?",
                         (*[srow.get(c) for c in cols], sess_id))
        else:
            ins = ",".join(c for c in cols)
            qs = ",".join("?" for _ in cols)
            conn.execute(f"INSERT INTO session ({ins}) VALUES ({qs})",
                         (*[srow.get(c) for c in cols],))
        mcols = [r[1] for r in conn.execute("PRAGMA table_info(message)")]
        pcols = [r[1] for r in conn.execute("PRAGMA table_info(part)")]
        for m in sess["messages"]:
            mrow = dict(m)
            mrow["data"] = json.dumps(m["data"], ensure_ascii=False)
            conn.execute(f"INSERT INTO message ({','.join(mcols)}) VALUES ({','.join('?' * len(mcols))})",
                         (*[mrow.get(c) for c in mcols],))
        for p in sess["parts"]:
            prow = dict(p)
            prow["data"] = json.dumps(p["data"], ensure_ascii=False)
            conn.execute(f"INSERT INTO part ({','.join(pcols)}) VALUES ({','.join('?' * len(pcols))})",
                         (*[prow.get(c) for c in pcols],))
        ok = conn.execute("PRAGMA quick_check(1)").fetchone()[0]
        if ok != "ok":
            bak_hint = f" (备份: {backup.name})" if backup is not None else ""
            raise _cv().BadMigrateTarget(f"写入后完整性检查失败: {ok}{bak_hint}")
        conn.commit()
    except Exception:
        conn.rollback()
        conn.close()
        raise
    conn.close()
    _record_migration(vault, zdb, sid, baseline=None, target="zcode")
    return {"lines": len(sess["messages"]), "dropped": 0,
            "dest": f"{dest} ({backup_note}重启 ZCode 后生效)",
            "new_sid": sess_id, "applied": True}


def blocks_to_dsh(env: dict, strip_thinking: bool = False, session_id: str | None = None) -> tuple:
    """生成 DeepSeek Harness V4 会话 (header, events, dropped, dsh_sid, cwd), 实现位于 cv_dsh。"""
    import cv_dsh
    return cv_dsh.blocks_to_dsh(env, strip_thinking=strip_thinking, session_id=session_id)


def _record_migration(vault: Path, dest: Path, sid: str, baseline=None, target: str | None = None,
                      sha256: str | None = None):
    rec = {"dest": _cv()._norm_path(dest), "source": sid, "baseline": baseline,
           "at": _cv().now_iso()}
    if target:
        rec["target"] = target
    if sha256:
        rec["sha256"] = sha256
    with writer_lock(vault / ".migration-lock.sqlite"):
        with (vault / "migrations.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _safe_export_slug(text: str, max_len: int = 48, fallback: str = "session") -> str:
    """将项目名或标题规范化为跨平台安全的文件/文件夹名。"""
    cleaned = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", str(text or "").strip())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-_")
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip("-_")
    return cleaned or fallback


def _md_project_folder_name(cwd: str | None) -> str:
    import cv_codex

    norm = cv_codex.norm_cwd(cwd)
    if not norm or _cv()._is_ungrouped_cwd(norm):
        return "_ungrouped"
    windows_path = bool(ntpath.splitdrive(cwd)[0] or "\\" in cwd)
    key = ntpath.normcase(ntpath.normpath(cwd)) if windows_path else os.path.normpath(cwd)
    leaf = ntpath.basename(key) if windows_path else Path(key).name
    slug = _safe_export_slug(leaf, max_len=48, fallback="project")
    return f"{slug}-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:12]}"


def _write_grouped_markdown(
    vault: Path,
    env: dict,
    sid: str,
    *,
    budget_tokens: int | None = None,
) -> tuple[Path, int, str]:
    """按项目文件夹导出 Markdown 交接简报（适合直接上传至 ChatGPT/Claude 网页版 Projects）。"""
    import cv_codex

    cap = env.get("capture") or {}
    cwd = cap.get("cwd") or ""
    folder_name = _md_project_folder_name(cwd)

    created_raw = str(env.get("created_at") or "")
    day = created_raw[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", created_raw) else dt.datetime.now().strftime("%Y-%m-%d")

    summary_title = ""
    vdb = vault / "vault.db"
    if vdb.is_file():
        conn = None
        try:
            conn = sqlite3.connect(vdb, timeout=10)
            row = conn.execute("SELECT summary_title FROM snapshots WHERE id=?", (sid,)).fetchone()
            if row and row[0]:
                summary_title = str(row[0])
        except sqlite3.Error:
            summary_title = ""
        finally:
            if conn is not None:
                conn.close()

    first_user = ""
    for b in (env.get("conversation") or []):
        if isinstance(b, dict) and b.get("type") == "text" and b.get("role") == "user":
            txt = str(b.get("content") or "").strip()
            if txt:
                first_user = txt
                break
    disp_title = cv_codex.clean_display_title(summary_title, [], first_user, fallback=sid)
    slug = _safe_export_slug(disp_title, max_len=36, fallback=sid[:11])
    dest = vault / "outbox" / "projects" / folder_name / f"{day}-{slug}--{sid}.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    lines_text = blocks_to_brief(env, budget_tokens=budget_tokens)
    _cv().atomic_write_text(dest, lines_text)
    return dest, len(lines_text.splitlines()), folder_name


def _write_project_index_mds(vault: Path, grouped_items: list[dict]) -> None:
    """为按项目分组导出的 Markdown 目录生成 _INDEX.md 导航页。"""
    by_folder: dict[Path, list[dict]] = {}
    for rec in grouped_items:
        d = rec.get("dest")
        if not d:
            continue
        p = Path(d)
        by_folder.setdefault(p.parent, []).append(rec)

    for folder, recs in by_folder.items():
        if not folder.is_dir():
            continue
        conn = _cv().db(vault)
        try:
            conn.execute("BEGIN IMMEDIATE")
            _rebuild_markdown_index(folder, recs, conn)
        finally:
            conn.close()


def _rebuild_markdown_index(folder: Path, recs: list[dict], conn) -> None:
    known = {Path(r["dest"]).name: r for r in recs}
    recs = []
    for path in sorted(folder.glob("*.md")):
        if path.name == "_INDEX.md":
            continue
        rec = known.get(path.name)
        if rec is None:
            sid = path.stem.rpartition("--")[2]
            row = conn.execute("SELECT id, cwd, created_at, agent, summary_title AS title "
                               "FROM snapshots WHERE id=?", (sid,)).fetchone()
            rec = {**(dict(row) if row else {"title": path.stem}), "dest": str(path)}
        recs.append(rec)
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cwds = sorted({str(r.get("cwd") or "").strip() for r in recs if r.get("cwd")})
    proj_label = folder.name if folder.name != "_ungrouped" else "未关联工作区"
    lines = [
        f"# {proj_label} — Context Vault 交接档案索引",
        "",
        f"- 导出时间: `{now_str}`",
        f"- 涵盖会话数: {len(recs)}",
        f"- 项目目录: {', '.join(f'`{c}`' for c in cwds) if cwds else '(未关联工作区)'}",
        "",
        "| 日期 | 会话标题 | 来源 | 快照 ID | 简报文件 |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in recs:
        day = str(r.get("created_at") or "")[:10] or "-"
        title = str(r.get("title") or r.get("id") or "").replace("|", "/").replace("\n", " ")[:60]
        agent = str(r.get("agent") or "?")
        sid = str(r.get("id") or "")
        fname = Path(str(r["dest"])).name
        lines.append(f"| {day} | {title} | {agent} | `{sid}` | [{fname}](./{fname}) |")
    _cv().atomic_write_text(folder / "_INDEX.md", "\n".join(lines) + "\n")


def do_import(vault: Path, sid: str, target: str, apply: bool, strip_thinking=False,
              session_id: str | None = None, budget_tokens: int | None = None,
              skip_backup: bool = False, group_by_project: bool = False,
              codex_ctx=None, defer_index: bool = False, dsh_ctx=None) -> dict:
    """迁移执行核心 (CLI 与控制台 HTTP 共用)。返回 {lines, dropped, dest, new_sid, applied}。
    session_id 缺省按源会话 (agent+session_ref) 确定性派生: 同一会话重复导出/演进后重导出
    在目标端同名覆盖 (原位更新), 不再产生并排副本。antigravity apply 同时登记
    conversation_summaries 索引行 (只落 .db 不建索引 = 永不可见)。"""
    if target not in ("markdown", "codex", "claude", "antigravity", "zcode", "dsh") \
            and target not in _cv().SMIGRATE_TARGETS:
        raise _cv().BadMigrateTarget(f"未知迁移目标: {target!r} (可选 {'|'.join(_cv().SMIGRATE_TARGETS)}|markdown|zcode|dsh)")
    env = _cv().load_snapshot(vault, sid)
    if session_id is None:
        session_id = _deterministic_session_id(env)
    if target == "antigravity":
        exe = _cv().find_smigrate()
        if not exe:
            raise _cv().BadMigrateTarget("未找到 smigrate: uv tool install session-migrate")
        res = _cv()._export_one_harness(vault, exe, sid, "antigravity", quiet=True, create_project=apply,
                                  session_id=session_id)
        out_db = Path(res["dest"])
        agy_sid = _cv()._antigravity_read_cascade_id(out_db)
        dest_str = str(out_db)
        if apply:
            if not agy_sid:
                raise _cv().BadMigrateTarget("Antigravity 导出文件缺少 cascade_id，无法写入会话目录")
            conv_dir = _cv().HOME / ".gemini" / "antigravity" / "conversations"
            conv_dir.mkdir(parents=True, exist_ok=True)
            target_db = conv_dir / f"{agy_sid}.db"
            tmp_db = conv_dir / f".{agy_sid}.tmp-{os.getpid()}"
            shutil.copy2(out_db, tmp_db)
            os.replace(tmp_db, target_db)
            dest_str = str(target_db)
            _cv()._antigravity_register_summaries(target_db, env, agy_sid)
            _record_migration(vault, target_db, sid, baseline=None, target="antigravity")
        return {"lines": res["lines"], "dropped": res["dropped"], "dest": dest_str,
                "new_sid": agy_sid, "applied": apply}
    if target == "zcode":
        return do_import_zcode(vault, env, sid, apply, session_id=session_id, skip_backup=skip_backup)
    if target == "dsh":
        import cv_dsh
        header, events, dropped, dsh_sid, canonical_cwd = cv_dsh.blocks_to_dsh(
            env, strip_thinking, session_id=session_id,
        )
        if not apply:
            (vault / "outbox").mkdir(parents=True, exist_ok=True)
            dest = vault / "outbox" / f"dsh-{sid}-{dsh_sid}.v4.jsonl"
            cv_dsh.write_dsh_session(dest, header, events, compression="none")
            return {"lines": 1 + len(events), "dropped": dropped, "dest": str(dest),
                    "new_sid": dsh_sid, "applied": False}
        from cv_dsh_import import import_batch
        if dsh_ctx is None:
            with import_batch(vault) as batch:
                dest = batch.stage_session(sid, header, events)
        else:
            batch = dsh_ctx
            dest = batch.stage_session(sid, header, events)
        ws_reg = batch.ws is not None
        return {"lines": 1 + len(events), "dropped": dropped, "dest": str(dest),
                "new_sid": dsh_sid, "applied": True, "workspace_registered": ws_reg}
    if target not in ("markdown", "codex", "claude"):
        # 其余 15 个 harness 目标: outbox 档 (写入各家私有目录属平台安装器职责, 不自动落盘)
        exe = _cv().find_smigrate()
        if not exe:
            raise _cv().BadMigrateTarget("未找到 smigrate: uv tool install session-migrate")
        res = _cv()._export_one_harness(vault, exe, sid, target, quiet=True, session_id=session_id)
        return {"lines": res["lines"], "dropped": res["dropped"], "dest": res["dest"],
                "new_sid": None, "applied": False}
    (vault / "outbox").mkdir(parents=True, exist_ok=True)
    if target == "markdown":  # 交接简报: 可携降级档, 不写真实会话目录, 无 apply 语义
        if group_by_project:
            dest, line_cnt, _folder = _write_grouped_markdown(vault, env, sid, budget_tokens=budget_tokens)
            if not defer_index:
                _write_project_index_mds(vault, [{"dest": str(dest), "id": sid, "cwd": env["capture"].get("cwd"),
                                                  "agent": env["capture"].get("agent"), "created_at": env.get("created_at"),
                                                  "title": _cv()._derive_summary_title(env)}])
            return {"lines": line_cnt, "dropped": 0, "dest": str(dest),
                    "new_sid": None, "applied": False}
        dest = vault / "outbox" / f"brief-{sid}.md"
        lines_text = blocks_to_brief(env, budget_tokens=budget_tokens)
        _cv().atomic_write_text(dest, lines_text)
        return {"lines": len(lines_text.splitlines()), "dropped": 0, "dest": str(dest),
                "new_sid": None, "applied": False}
    if target == "codex":
        import cv_codex
        if codex_ctx is not None or cv_codex.has_codex_desktop():
            if apply:
                return cv_codex.import_to_codex_desktop(
                    vault, env, sid, session_id,
                    batch=codex_ctx,
                )
            return cv_codex.desktop_preview(vault, env, session_id)
        lines, dropped, new_sid, name = blocks_to_codex(env, strip_thinking, session_id=session_id)
        dest = vault / "outbox" / name
        if apply:
            cv_codex.codex_home().mkdir(parents=True, exist_ok=True)
            with writer_lock(cv_codex.codex_home() / ".context-vault-import-lock.sqlite"):
                existing = sorted(_cv().CODEX_SESSIONS.glob(f"*/*/*/rollout-*-{session_id}.jsonl"))
                day = dt.datetime.now()
                dest = existing[-1] if existing else _cv().CODEX_SESSIONS / f"{day:%Y}" / f"{day:%m}" / f"{day:%d}" / name
                previous = dest.read_bytes() if existing else None
                if previous is not None:
                    entry = _cv().load_migrations(vault).get(_cv()._norm_path(dest), {})
                    if hashlib.sha256(previous).hexdigest() != entry.get("sha256"):
                        raise cv_codex.MigrationConflict(f"迁移冲突，目标会话已续写或旧记录缺少校验值，已保留: {dest}")
                    backup = vault / "backups" / f"codex-rollout-{uuid.uuid4().hex}" / dest.name
                    cv_codex._atomic_bytes(backup, previous)
                raw = ("\n".join(json.dumps(line, ensure_ascii=False) for line in lines) + "\n").encode("utf-8")
                cv_codex._atomic_bytes(dest, raw)
                try:
                    stats = env["stats"]
                    base = {k: stats.get(k, 0) for k in ("tokens_in", "tokens_out", "cache_read",
                                                          "cache_write", "total_tokens")} if stats.get("usage_events") else None
                    _record_migration(vault, dest, sid, base, target, hashlib.sha256(raw).hexdigest())
                except Exception:
                    if previous is None:
                        dest.unlink()
                    else:
                        cv_codex._atomic_bytes(dest, previous)
                    raise
                return {"lines": len(lines), "dropped": dropped, "dest": str(dest),
                        "new_sid": new_sid, "applied": True}
    else:
        lines, dropped = blocks_to_claude(env, strip_thinking, session_id=session_id)
        name = f"{session_id}.jsonl"
        cwd = env["capture"].get("cwd") or str(Path.cwd())
        dest = vault / "outbox" / f"claude-{sid}-{name}"
        if apply:
            dest = claude_project_dir(cwd) / name
            dest.parent.mkdir(parents=True, exist_ok=True)
    _cv().atomic_write_text(dest, "\n".join(json.dumps(l, ensure_ascii=False) for l in lines) + "\n")
    if apply:
        _record_migration(vault, dest, sid, target=target)
    return {"lines": len(lines), "dropped": dropped, "dest": str(dest),
            "new_sid": new_sid if target == "codex" else session_id if target == "claude" else None,
            "applied": apply}
