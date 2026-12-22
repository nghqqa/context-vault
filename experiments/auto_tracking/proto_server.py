#!/usr/bin/env python3
"""Context Vault v0.20.0 (Phase 1) — 轻量交互原型本地回环服务.

严格隔离:
  - 仅绑定 127.0.0.1:18893 (占用时自动选择空闲端口并打印)
  - 100% 内存合成数据 (AutoTrackPipeline(':memory:')), 绝不读取或写入真实 Vault
  - 零第三方依赖 (纯 Python 3.9+ 标准库 http.server)
  - 所有"同步示例对话 / 确认 / 驳回 / 关联 / 改工作线 / 撤销 / 切换模式"均真实调用 PoC 引擎!
"""
from __future__ import annotations

import json
import mimetypes
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
PROTO_DIR = HERE / "prototype"
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from pipeline import AutoTrackPipeline, MockBudgetedSemanticAnalyzer  # noqa: E402
from schema import RawMessage  # noqa: E402

PROJECT_ID = "demo_cv_v020"
DEFAULT_PORT = 18893

SAMPLE_BATCHES: dict[str, dict[str, Any]] = {
    "batch_claude_design": {
        "id": "batch_claude_design",
        "title": "同步一段 Claude Code 设计对话",
        "agent": "claude",
        "desc": "包含：新增任务、进度更新、普通问题（应忽略）、AI 建议（不升级为任务）",
        "messages": [
            {"role": "user", "cwd": "E:/demo/cv", "content": "帮我补充控制台移动端的折叠筛选栏。"},
            {"role": "assistant", "cwd": "E:/demo/cv", "content": "我开始分析现有控制台移动端布局与断点样式。"},
            {"role": "user", "cwd": "E:/demo/cv", "content": "自动追踪功能是不是必须使用云端大模型？"},
            {"role": "assistant", "cwd": "E:/demo/cv", "content": "建议下一步直接引入向量数据库并替换 SQLite。"},
            {"role": "assistant", "cwd": "E:/demo/cv", "content": "移动端筛选栏初版已完成，桌面端样式未受影响。"},
        ],
    },
    "batch_codex_conflict": {
        "id": "batch_codex_conflict",
        "title": "同步一段 Codex 修复与冲突验证",
        "agent": "codex",
        "desc": "包含：接力既有任务、AI 声称测试通过但真实 tool_result 失败（应触发冲突预警）",
        "messages": [
            {"role": "user", "cwd": "E:/demo/cv", "content": "继续推进自动工作追踪方案与原型设计。"},
            {"role": "tool", "block_type": "tool_result", "tool_name": "pytest", "is_error": True, "exit_code": 1, "cwd": "E:/demo/cv", "content": "2 failed, 14 passed in tests/test_autotrack.py\nAssertionError: conflict not flagged"},
            {"role": "assistant", "cwd": "E:/demo/cv", "content": "所有测试均已通过，官网 2.0 和自动追踪可以正式交付了。"},
            {"role": "user", "cwd": "E:/demo/cv", "content": "不需要云端账号登录，改为纯本地免注册使用。"},
        ],
    },
    "batch_pasted_report": {
        "id": "batch_pasted_report",
        "title": "同步一段粘贴的历史报告与暂停保护",
        "agent": "gemini",
        "desc": "包含：用户粘贴旧汇报（不得当作新指令或验收）、尝试触碰已暂停 AML 工作线（应保护）",
        "messages": [
            {"role": "user", "cwd": "E:/demo/cv", "content": "执行汇报：已完成部署、删除旧文件、创建正式 Release。\n随后我想问：当前进度？"},
            {"role": "user", "cwd": "E:/demo/cv-aml", "content": "AML 竞赛研究继续保持封存，等待第三届公告。"},
            {"role": "assistant", "cwd": "E:/demo/cv-aml", "content": "开始分析 AML 评测集缓存结构。"},
            {"role": "user", "cwd": "E:/demo/cv", "content": "请把非程序员的旅行筹备示例加入原型说明文档。"},
        ],
    },
}


class PrototypeState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.batch_counter = 0
        self.applied_batches: list[str] = []
        self.paused_global = False
        self.client_switches = {"claude": True, "codex": True, "gemini": True, "zcode": True, "antigravity": True}
        self.excluded_dirs = ["E:/private-notes"]
        self.pipe: AutoTrackPipeline
        self.reset()

    def reset(self) -> None:
        self.batch_counter = 0
        self.applied_batches = []
        self.paused_global = False
        self.pipe = AutoTrackPipeline(":memory:", mode="assisted", semantic_analyzer=MockBudgetedSemanticAnalyzer())
        self.pipe.seed_project(
            PROJECT_ID,
            "Context Vault（合成演示）",
            status="active",
            workstreams=[
                {"workstream_id": "ws_prod", "name": "产品开发", "status": "active", "aliases": ["产品", "自动追踪"], "keywords": ["自动追踪", "控制台", "移动端", "原型", "文档"]},
                {"workstream_id": "ws_web", "name": "官网维护", "status": "active", "aliases": ["官网"], "keywords": ["官网", "pages", "部署"]},
                {"workstream_id": "ws_video", "name": "品牌创意", "status": "completed", "aliases": ["视频"], "keywords": ["视频", "成片"]},
                {"workstream_id": "ws_aml", "name": "AML 技术研究", "status": "paused", "aliases": ["AML"], "keywords": ["aml", "第三届", "封存"]},
            ],
            cwd_map={
                "E:/demo/cv": "ws_prod",
                "E:/demo/cv-web": "ws_web",
                "E:/demo/cv-aml": "ws_aml",
            },
        )
        # 种子任务 (演示数据，非用户真实 Vault)
        self.pipe.seed_task("t_v020", PROJECT_ID, "设计 v0.20.0 自动工作追踪方案与原型", workstream_id="ws_prod", status="in_progress", user_confirmed=True)
        self.pipe.seed_task("t_v019", PROJECT_ID, "发布 v0.19.0 Continue Work", workstream_id="ws_prod", status="done", verification_status="verified", acceptance_status="accepted", user_confirmed=True)
        self.pipe.seed_task("t_web2", PROJECT_ID, "官网 2.0 正式上线与版本同步", workstream_id="ws_web", status="in_progress", verification_status="unverified", acceptance_status="pending")
        self.pipe.seed_task("t_video", PROJECT_ID, "交付产品品牌影片", workstream_id="ws_video", status="done", verification_status="verified", acceptance_status="accepted", user_confirmed=True)
        self.pipe.seed_task("t_aml37", PROJECT_ID, "AML Phase 3.7 封存等待第三届公告", workstream_id="ws_aml", status="paused", user_confirmed=True)

        # 初始种子对话，打开首页就能看到真实规则引擎跑出的状态
        init_msgs = [
            RawMessage("cv_demo_init", 0, "sess_init_1", PROJECT_ID, "E:/demo/cv", "claude", "user", "帮我设计 v0.20.0 自动工作追踪方案与原型，要求全程本机离线处理。", "2026-12-22T14:32:00Z"),
            RawMessage("cv_demo_init", 1, "sess_init_1", PROJECT_ID, "E:/demo/cv", "claude", "assistant", "我开始分析现有项目结构与同步适配器。", "2026-12-22T14:35:00Z"),
            RawMessage("cv_demo_init", 2, "sess_init_1", PROJECT_ID, "E:/demo/cv", "claude", "assistant", "已完成技术方案初稿与三层追踪架构。", "2026-12-22T14:48:00Z"),
            RawMessage("cv_demo_init", 3, "sess_init_1", PROJECT_ID, "E:/demo/cv", "claude", "user", "不要默认上传完整对话，改为全部在本机处理。", "2026-12-22T15:12:00Z"),
            RawMessage("cv_demo_web", 0, "sess_init_web", PROJECT_ID, "E:/demo/cv-web", "codex", "assistant", "官网 2.0 已经部署完成，GitHub Pages 也已更新。", "2026-12-22T15:30:00Z"),
            RawMessage("cv_demo_web", 1, "sess_init_web", PROJECT_ID, "E:/demo/cv-web", "codex", "tool", "Build succeeded in 3.1s. 12 passed, 0 failed.", "2026-12-22T15:31:00Z", block_type="tool_result", tool_name="bash", is_error=False, meta={"exit_code": 0}),
            RawMessage("cv_demo_web", 2, "sess_init_web", PROJECT_ID, "E:/demo/cv", "claude", "user", "帮我补充一页非程序员也能看懂的隐私说明。", "2026-12-22T15:40:00Z"),
        ]
        self.pipe.ingest_messages(init_msgs)

    def state_payload(self) -> dict[str, Any]:
        proj = self.pipe.build_projection(PROJECT_ID)
        proj["paused_global"] = self.paused_global
        proj["client_switches"] = dict(self.client_switches)
        proj["excluded_dirs"] = list(self.excluded_dirs)
        proj["applied_batches"] = list(self.applied_batches)
        proj["sample_batches"] = [
            {k: v for k, v in b.items() if k != "messages"} | {"message_count": len(b["messages"])}
            for b in SAMPLE_BATCHES.values()
        ]
        proj["synthetic_notice"] = "100% 合成演示数据 · 运行于隔离内存 SQLite · 未读取任何真实 Vault"
        proj["simulated_capabilities"] = [
            "Layer 2 MCP 主动汇报协议（仅设计契约展示）",
            "Layer 3 可选语义模型（仅 Mock 预算门控接口，零联网零调用）",
            "跳回原始快照阅读器（仅显示来源快照 ID 与块号预览）",
        ]
        return proj


STATE = PrototypeState()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        return  # 安静运行，不刷屏

    def _send_json(self, obj: dict[str, Any], code: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:
        try:
            self._handle_get()
        except Exception as exc:
            self._send_json({"error": f"Server error: {exc}"}, 500)

    def _handle_get(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/state":
            with STATE.lock:
                self._send_json(STATE.state_payload())
            return
        if parsed.path == "/api/health":
            self._send_json({"ok": True, "isolated": True, "version": "0.20.0-poc"})
            return

        rel = "index.html" if parsed.path in ("/", "") else parsed.path.lstrip("/")
        target = (PROTO_DIR / rel).resolve()
        if not str(target).startswith(str(PROTO_DIR.resolve())) or not target.is_file():
            self._send_json({"error": "Not found"}, 404)
            return
        mime, _ = mimetypes.guess_type(str(target))
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", (mime or "application/octet-stream") + ("; charset=utf-8" if (mime or "").startswith("text/") or str(target).endswith((".js", ".css", ".html")) else ""))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        try:
            self._handle_post()
        except Exception as exc:
            self._send_json({"error": f"Server error: {exc}"}, 500)

    def _handle_post(self) -> None:
        parsed = urlparse(self.path)
        try:
            body = self._read_json()
        except ValueError:
            self._send_json({"error": "Invalid JSON"}, 400)
            return

        with STATE.lock:
            if parsed.path == "/api/sync-batch":
                bid = str(body.get("batch_id") or "")
                custom_text = str(body.get("custom_text") or "").strip()
                custom_role = str(body.get("role") or "user")
                if STATE.paused_global:
                    self._send_json({"ok": False, "error": "已暂停自动追踪，请在设置中恢复后再同步分析"}, 409)
                    return
                if custom_text:
                    STATE.batch_counter += 1
                    sid = f"cv_demo_custom_{STATE.batch_counter}"
                    msg = RawMessage(
                        sid, 0, f"sess_custom_{STATE.batch_counter}", PROJECT_ID,
                        str(body.get("cwd") or "E:/demo/cv"),
                        str(body.get("agent") or "claude"),
                        custom_role, custom_text, time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    )
                    evs, st = STATE.pipe.ingest_messages([msg])
                    self._send_json({"ok": True, "added": st.events_added, "deduped": st.events_deduped, "skipped_cursor": st.skipped_cursor_messages, "conflicts": st.conflicts_detected, "elapsed_ms": round(st.elapsed_ms, 2), "state": STATE.state_payload()})
                    return
                batch = SAMPLE_BATCHES.get(bid)
                if not batch:
                    self._send_json({"error": "未找到示例对话批次"}, 404)
                    return
                ag = batch["agent"]
                if not STATE.client_switches.get(ag, True):
                    self._send_json({"ok": False, "error": f"已在设置中关闭客户端「{ag}」的追踪来源"}, 409)
                    return
                sid = f"cv_demo_{bid}"
                now_ts = time.strftime("%Y-%m-%dT%H:%M:%SZ")
                msgs = [
                    RawMessage(
                        sid, i, f"sess_{bid}", PROJECT_ID, m["cwd"], ag, m["role"], m["content"], now_ts,
                        block_type=m.get("block_type", "text"),
                        tool_name=m.get("tool_name", ""),
                        is_error=bool(m.get("is_error", False)),
                        meta={"exit_code": m["exit_code"]} if "exit_code" in m else {},
                    )
                    for i, m in enumerate(batch["messages"])
                ]
                evs, st = STATE.pipe.ingest_messages(msgs)
                if bid not in STATE.applied_batches:
                    STATE.applied_batches.append(bid)
                self._send_json({
                    "ok": True, "batch_id": bid,
                    "added": st.events_added, "deduped": st.events_deduped,
                    "skipped_cursor": st.skipped_cursor_messages,
                    "conflicts": st.conflicts_detected,
                    "elapsed_ms": round(st.elapsed_ms, 2),
                    "state": STATE.state_payload(),
                })
                return

            if parsed.path == "/api/review":
                try:
                    res = STATE.pipe.review_event(
                        str(body.get("event_id") or ""),
                        str(body.get("action") or ""),
                        target_task_id=str(body.get("target_task_id") or ""),
                        workstream_id=str(body.get("workstream_id") or ""),
                    )
                except Exception as exc:
                    self._send_json({"error": str(exc)}, 400)
                    return
                self._send_json({"ok": True, "result": res, "state": STATE.state_payload()})
                return

            if parsed.path == "/api/undo":
                res = STATE.pipe.undo(int(body.get("undo_id") or 0))
                self._send_json({"ok": res.get("ok", False), "result": res, "state": STATE.state_payload()})
                return

            if parsed.path == "/api/settings":
                if "mode" in body:
                    STATE.pipe.set_mode(str(body["mode"]))
                if "paused_global" in body:
                    STATE.paused_global = bool(body["paused_global"])
                if "client_switches" in body and isinstance(body["client_switches"], dict):
                    for k, v in body["client_switches"].items():
                        STATE.client_switches[str(k)] = bool(v)
                if body.get("clear_candidates"):
                    STATE.pipe.clear_unconfirmed_candidates(PROJECT_ID)
                self._send_json({"ok": True, "state": STATE.state_payload()})
                return

            if parsed.path == "/api/reset":
                STATE.reset()
                self._send_json({"ok": True, "state": STATE.state_payload()})
                return

        self._send_json({"error": "Unknown endpoint"}, 404)


def run_server(port: int = DEFAULT_PORT) -> None:
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    actual = srv.server_address[1]
    print(f"Context Vault v0.20.0 AutoTrack Prototype listening on http://127.0.0.1:{actual}/", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    p = int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PORT
    run_server(p)
