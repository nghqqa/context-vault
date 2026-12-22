"""Context Vault v0.20.0 RC2 — 隔离正式体验环境 (100% 合成数据，不触碰生产 Vault).

覆盖 6 个普通用户易懂的真实感场景项目:
  1. Context Vault 产品研发 (含已完成、进行中、待确认、证据冲突、跨 AI 交接、暂停工作线)
  2. 毕业论文与答辩 (章节草稿、文献综述阻塞、多 AI 衔接)
  3. 个人旅行计划 (酒店/交通/预算、要求变更)
  4. 短视频制作 (脚本/剪辑/字幕、部分完成、冲突)
  5. 网站设计与发布 (首页/移动端、验收待确认)
  6. 日常工作安排 (周报/采购审批、普通咨询过滤验证)

所有工作事件均通过正式 cv_autotrack 增量引擎从合成快照解析生成，绝无前端硬编码假数据。
用法:
  python experiments/auto_tracking/demo_rc2.py --port 18895 --reset
  python experiments/auto_tracking/demo_rc2.py --simulate-sync
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import cv  # noqa: E402
import cv_autotrack as AT  # noqa: E402
import cv_project_hub as PH  # noqa: E402
import cv_tasks as T  # noqa: E402

DEFAULT_VAULT = Path(tempfile.gettempdir()) / "cv_v0200_rc2_demo_vault"


def _write_snap(vault: Path, *, agent: str, cwd: str, session_ref: str, blocks: list[dict], parent: str = "") -> str:
    (vault / "snapshots").mkdir(parents=True, exist_ok=True)
    env = cv.build_envelope({
        "capture": {"agent": agent, "cwd": cwd, "session_ref": session_ref, "completeness": "full"},
        "conversation": blocks,
        "stats": cv.zero_stats(),
    })
    if parent:
        env["lineage"]["parent_snapshot"] = parent
    sid = cv.snapshot_id(env)
    p = vault / "snapshots" / f"{sid}.json"
    cv.atomic_write_text(p, json.dumps(env, ensure_ascii=False))
    conn = cv.db(vault)
    try:
        conn.executescript(cv.SCHEMA)
        cv.register_snapshot(conn, env, sid, p)
        conn.commit()
    finally:
        conn.close()
    return sid


def seed_vault(vault: Path) -> None:
    if vault.exists():
        shutil.rmtree(vault)
    vault.mkdir(parents=True, exist_ok=True)
    AT.update_autotrack_settings(vault, mode="assisted")

    # 1. Context Vault 产品研发
    p1 = PH.create_project(vault, "Context Vault 产品研发", paths=["E:\\rc2_demo\\cv_app", "E:\\rc2_demo\\cv_web"], workstreams=["核心产品", "官网与文档", "AML 技术线"])
    ws_aml = next(w["workstream_id"] for w in p1["workstreams"] if "AML" in w["name"])
    ws_core = next(w["workstream_id"] for w in p1["workstreams"] if "核心" in w["name"])
    PH.update_workstream(vault, ws_aml, status="paused")
    t_start = T.create_task(vault, p1["project_id"], "优化桌面启动速度与单实例保护", workstream_ref=ws_core, status="in_progress", user_confirmed=True, actor="user")
    T.create_task(vault, p1["project_id"], "v0.19.1 稳定性发布", workstream_ref=ws_core, status="done", verification_status="verified", acceptance_status="accepted", user_confirmed=True, actor="user")
    s1 = _write_snap(vault, agent="claude-code", cwd="E:\\rc2_demo\\cv_app", session_ref="cv_s1", blocks=[
        {"type": "text", "role": "user", "content": "帮我增加自动工作追踪时间线分页加载功能", "ts": "2026-12-22T09:10:00Z"},
        {"type": "text", "role": "assistant", "content": "正在优化桌面启动速度与单实例保护。", "ts": "2026-12-22T09:20:00Z"},
        {"type": "text", "role": "assistant", "content": "已完成桌面启动速度与单实例保护初版，冷启动尚未实测。", "ts": "2026-12-22T09:45:00Z"},
    ])
    s2 = _write_snap(vault, agent="codex", cwd="E:\\rc2_demo\\cv_app", session_ref="cv_s2", blocks=[
        {"type": "tool_result", "call_id": "c1", "content": "exit_code=1\n2 failed, 18 passed", "is_error": True, "exit_code": 1, "status_known": True},
        {"type": "text", "role": "assistant", "content": "所有测试已全部通过，可以正式发布了。", "ts": "2026-12-22T10:15:00Z"},
        {"type": "text", "role": "assistant", "content": "Windows 安装包已生成，但签名校验失败。", "ts": "2026-12-22T10:18:00Z"},
        {"type": "text", "role": "user", "content": "继续推进之前那个双击后没有反应的问题。", "ts": "2026-12-22T10:30:00Z"},
        {"type": "text", "role": "user", "content": "记得补充工作线纠偏记忆的浏览器验收脚本。", "ts": "2026-12-22T10:40:00Z"},
        {"type": "text", "role": "user", "content": "帮我修复 SQLite 数据库备份导出超时问题", "ts": "2026-12-22T10:42:00Z"},
        {"type": "text", "role": "user", "content": "帮我整理 RC2 版本用户操作说明", "ts": "2026-12-22T10:45:00Z"},
        {"type": "text", "role": "user", "content": "帮我核对 15 个 MCP 工具的写入权限边界", "ts": "2026-12-22T10:48:00Z"},
        {"type": "text", "role": "user", "content": "请补齐移动端 390px 布局回归截图", "ts": "2026-12-22T10:50:00Z"},
        {"type": "text", "role": "user", "content": "暂停 AML 技术线，等待下一届公告。", "ts": "2026-12-22T11:00:00Z"},
    ])
    AT.ingest_snapshot(vault, s1)
    AT.ingest_snapshot(vault, s2)
    # 预先示范 1 条用户纠偏记录（通过正式接口产生）
    ev_ws = [e for e in AT.list_work_events(vault, project_id=p1["project_id"])["events"] if "用户操作说明" in e["summary"]]
    if ev_ws:
        ws_doc = next(w["workstream_id"] for w in p1["workstreams"] if "官网" in w["name"])
        AT.review_work_event(vault, ev_ws[0]["event_id"], "set_workstream", workstream_id=ws_doc)

    # 2. 毕业论文与答辩
    p2 = PH.create_project(vault, "毕业论文与答辩", paths=["E:\\rc2_demo\\thesis"], workstreams=["实验章节", "答辩准备"])
    T.create_task(vault, p2["project_id"], "完成第三章实验误差分析", workstream_ref=p2["workstreams"][0]["workstream_id"], status="in_progress", user_confirmed=True, actor="user")
    s_th = _write_snap(vault, agent="antigravity", cwd="E:\\rc2_demo\\thesis", session_ref="th_s1", blocks=[
        {"type": "text", "role": "user", "content": "当前被阻塞，等待导师审批实验图表口径后才能继续。", "ts": "2026-12-22T08:30:00Z"},
        {"type": "text", "role": "user", "content": "帮我起草答辩五分钟开场逐字稿", "ts": "2026-12-22T08:45:00Z"},
        {"type": "text", "role": "assistant", "content": "第三章实验误差分析草稿已完成，参考文献尚未校对。", "ts": "2026-12-22T09:05:00Z"},
    ])
    AT.ingest_snapshot(vault, s_th)

    # 3. 个人旅行计划
    p3 = PH.create_project(vault, "个人旅行计划", paths=["E:\\rc2_demo\\trip"], workstreams=["住宿交通", "预算清单"])
    T.create_task(vault, p3["project_id"], "预订京都站附近酒店", workstream_ref=p3["workstreams"][0]["workstream_id"], status="todo", user_confirmed=True, actor="user")
    s_tr = _write_snap(vault, agent="gemini-cli", cwd="E:\\rc2_demo\\trip", session_ref="tr_s1", blocks=[
        {"type": "text", "role": "user", "content": "不要订胶囊旅馆，改成含早餐的商务酒店。", "ts": "2026-12-21T20:10:00Z"},
        {"type": "text", "role": "user", "content": "帮我整理五天四夜的每日预算表格", "ts": "2026-12-21T20:20:00Z"},
        {"type": "text", "role": "user", "content": "ICOCA 和纸质一日券有什么区别？", "ts": "2026-12-21T20:25:00Z"},
    ])
    AT.ingest_snapshot(vault, s_tr)

    # 4. 短视频制作
    p4 = PH.create_project(vault, "短视频制作", paths=["E:\\rc2_demo\\video"], workstreams=["脚本分镜", "字幕剪辑"])
    T.create_task(vault, p4["project_id"], "完成城市晨景短片粗剪", workstream_ref=p4["workstreams"][1]["workstream_id"], status="in_progress", user_confirmed=True, actor="user")
    s_vd = _write_snap(vault, agent="cursor", cwd="E:\\rc2_demo\\video", session_ref="vd_s1", blocks=[
        {"type": "text", "role": "assistant", "content": "视频成片已导出，但是字幕轨道渲染失败。", "ts": "2026-12-22T07:50:00Z"},
        {"type": "text", "role": "user", "content": "帮我校对双语字幕错别字与换行宽度", "ts": "2026-12-22T08:05:00Z"},
    ])
    AT.ingest_snapshot(vault, s_vd)

    # 5. 网站设计与发布
    p5 = PH.create_project(vault, "网站设计与发布", paths=["E:\\rc2_demo\\site"], workstreams=["首页视觉", "部署上线"])
    T.create_task(vault, p5["project_id"], "官网 2.0 正式上线", workstream_ref=p5["workstreams"][1]["workstream_id"], status="in_progress", user_confirmed=True, actor="user")
    s_st = _write_snap(vault, agent="codex", cwd="E:\\rc2_demo\\site", session_ref="st_s1", blocks=[
        {"type": "text", "role": "assistant", "content": "官网 2.0 已上线，但本机安装包尚未更新。", "ts": "2026-12-22T09:50:00Z"},
        {"type": "text", "role": "assistant", "content": "官网首页布局已完成，等待最终内容确认。", "ts": "2026-12-22T10:05:00Z"},
    ])
    AT.ingest_snapshot(vault, s_st)

    # 6. 日常工作安排
    p6 = PH.create_project(vault, "日常工作安排", paths=["E:\\rc2_demo\\office"], workstreams=["周报汇总", "采购审批"])
    T.create_task(vault, p6["project_id"], "整理季度办公耗材报销表", workstream_ref=p6["workstreams"][1]["workstream_id"], status="todo", user_confirmed=True, actor="user")
    s_of = _write_snap(vault, agent="claude-code", cwd="E:\\rc2_demo\\office", session_ref="of_s1", blocks=[
        {"type": "text", "role": "user", "content": "记得核对下周部门周会的会议室预约时间", "ts": "2026-12-22T08:00:00Z"},
        {"type": "text", "role": "user", "content": "电子小票和纸质发票哪个更方便报销？", "ts": "2026-12-22T08:10:00Z"},
    ])
    AT.ingest_snapshot(vault, s_of)

    # 确保 t_start 仍为进行中且未验收
    assert T.get_task(vault, t_start["task_id"])["acceptance_status"] == "pending"


def simulate_sync(vault: Path) -> None:
    s_live = _write_snap(vault, agent="claude-code", cwd="E:\\rc2_demo\\cv_app", session_ref="cv_live", blocks=[
        {"type": "tool_result", "call_id": "live1", "content": "exit_code=0\n627 passed in 18s", "is_error": False, "exit_code": 0, "status_known": True},
        {"type": "text", "role": "assistant", "content": "桌面启动速度与单实例保护优化验证已通过，等待用户验收。", "ts": "2026-12-22T14:00:00Z"},
        {"type": "text", "role": "user", "content": "帮我补充离线导出异常时的友好提示文案", "ts": "2026-12-22T14:05:00Z"},
    ])
    res = AT.ingest_snapshot(vault, s_live)
    print(f"Simulated live sync: snapshot={s_live} added={res['events_added']}")


def _start_index_lifecycle(srv, state: dict) -> threading.Thread:
    """复用正式产品异步索引生命周期: 后台调用 srv.load_index + 完成后 warm_async."""
    stop_ev: threading.Event = state["stop"]

    def _run() -> None:
        started = time.monotonic()

        def _progress(phase: str, done: int, total: int) -> None:
            if stop_ev.is_set():
                raise InterruptedError("demo server stopping")
            state["index_progress"] = (phase, done, total)

        try:
            idx = srv.load_index(_progress)
        except InterruptedError:
            return
        except Exception as exc:
            state["index_progress"] = ("failed", 0, 0)
            state["index_error"] = str(exc)
            print(f"索引加载失败: {exc}\n{traceback.format_exc()}", file=sys.stderr, flush=True)
            return
        if stop_ev.is_set():
            try:
                idx._close()
            except Exception:
                pass
            return
        state["idx"] = idx
        n_snaps = len(idx.meta)
        state["index_progress"] = ("ready", n_snaps, n_snaps)
        print(
            f"搜索索引就绪: {n_snaps} 快照 / {getattr(idx, 'term_count', 0)} 词项 ({time.monotonic() - started:.2f}s)",
            flush=True,
        )
        if not stop_ev.is_set() and hasattr(srv, "warm_async"):
            srv.warm_async()

    th = threading.Thread(target=_run, name="demo-index-init", daemon=True)
    th.start()
    return th


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18895)
    ap.add_argument("--vault", type=Path, default=DEFAULT_VAULT)
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--simulate-sync", action="store_true")
    ap.add_argument("--sync-index", action="store_true", help="Wait for index build before serving")
    args = ap.parse_args()

    if args.port == 8791:
        print("拒绝占用生产端口 8791，请使用独立体验端口（默认 18895）", file=sys.stderr)
        raise SystemExit(2)

    if args.reset or not (args.vault / "vault.db").is_file():
        seed_vault(args.vault)
    if args.simulate_sync:
        simulate_sync(args.vault)
        return
    srv, idx0 = cv.build_vault_server(args.vault, port=args.port, defer_index=not args.sync_index)
    state: dict = {"stop": threading.Event(), "idx": idx0, "index_progress": ("ready" if idx0 else "loading", 0, 0)}
    idx_thread: threading.Thread | None = None
    if not args.sync_index:
        idx_thread = _start_index_lifecycle(srv, state)
    elif hasattr(srv, "warm_async"):
        srv.warm_async()
    host, port = srv.server_address[:2]
    print(f"RC2 isolated demo ready at http://{host}:{port}/ (vault={args.vault})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        state["stop"].set()
        try:
            srv.shutdown()
        except Exception:
            pass
        idx_alive = False
        if idx_thread is not None:
            idx_thread.join(timeout=30)
            idx_alive = idx_thread.is_alive()
        if not idx_alive:
            try:
                srv.server_close()
            except Exception:
                pass
            idx = state.get("idx")
            state["idx"] = None
            if idx is not None:
                try:
                    idx._close()
                except Exception:
                    pass


if __name__ == "__main__":
    main()
