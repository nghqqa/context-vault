"""Context Vault v0.20.0 RC1 — 完全隔离的正式控制台本地体验启动器.

说明:
  - 严格位于 experiments/ 下，不会被 pyproject.toml / EXE / Wheel 打包。
  - 绝不读取或修改个人真实 Vault、生产仓库 E:\\context-vault 或端口 8791。
  - 使用 100% 合成多项目、多工作线、多 AI 会话数据写入独立临时 Vault，
    然后启动真正的正式 cv.build_vault_server(demo_vault, port)。
  - 支持 `--simulate-sync` 参数向体验库追加一批新的合成对话并触发真实增量消费。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import cv  # noqa: E402
import cv_autotrack as AT  # noqa: E402
import cv_project_hub as PH  # noqa: E402
import cv_tasks as T  # noqa: E402

DEFAULT_VAULT = Path(tempfile.gettempdir()) / "cv_v0200_rc1_demo_vault"


def _write_snap(vault: Path, *, agent: str, cwd: str, session_ref: str, blocks: list[dict], parent: str = "", created_at: str = "") -> str:
    (vault / "snapshots").mkdir(parents=True, exist_ok=True)
    env = cv.build_envelope({
        "capture": {"agent": agent, "cwd": cwd, "session_ref": session_ref, "completeness": "full"},
        "conversation": blocks,
        "stats": cv.zero_stats(),
    })
    if created_at:
        env["created_at"] = created_at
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


def seed_demo_vault(vault: Path, *, reset: bool = False) -> dict:
    if reset and vault.exists():
        shutil.rmtree(vault, ignore_errors=True)
    vault.mkdir(parents=True, exist_ok=True)

    # 项目 1: Context Vault 产品示例 (全合成，含暂停工作线 AML、冲突、部分完成、需求变更、粘贴报告)
    p_cv = PH.create_project(
        vault, "Context Vault（体验合成示例）",
        paths=["E:\\demo\\cv-product", "E:\\demo\\cv-website", "E:\\demo\\cv-video", "E:\\demo\\cv-aml"],
        workstreams=["产品研发", "官网设计", "创意视频", "AML技术线"],
    )
    ws_map = {w["name"]: w["workstream_id"] for w in p_cv["workstreams"]}
    PH.update_workstream(vault, ws_map["AML技术线"], status="paused")

    T.create_task(
        vault, p_cv["project_id"], "修复桌面托盘启动阻塞问题",
        workstream_ref=ws_map["产品研发"], status="done",
        user_confirmed=True, actor="user",
    )
    T.create_task(
        vault, p_cv["project_id"], "优化官网产品介绍与移动端视频播放",
        workstream_ref=ws_map["官网设计"], status="in_progress",
        user_confirmed=True, actor="user",
    )
    T.create_task(
        vault, p_cv["project_id"], "AML Phase 3.7 封存等待第三届公告",
        workstream_ref=ws_map["AML技术线"], status="paused",
        user_confirmed=True, actor="user",
    )

    # 项目 2: 非编程场景示例 (论文与旅行)
    p_life = PH.create_project(
        vault, "研究论文与京都自由行（非编程示例）",
        paths=["E:\\demo\\life-thesis"],
        workstreams=["论文撰写", "京都行程"],
    )
    ws_life = {w["name"]: w["workstream_id"] for w in p_life["workstreams"]}
    T.create_task(
        vault, p_life["project_id"], "预订京都站附近含早酒店",
        workstream_ref=ws_life["京都行程"], status="in_progress",
        user_confirmed=True, actor="user",
    )

    AT.update_autotrack_settings(vault, mode="assisted")

    sids = []
    # 会话 1: 产品研发 (Codex) — 新任务候选 + 部分完成 + 真实失败与 AI 声称通过冲突
    sids.append(_write_snap(
        vault, agent="codex", cwd="E:\\demo\\cv-product", session_ref="demo_s_prod_1",
        created_at="2026-12-22T09:10:00Z",
        blocks=[
            {"type": "text", "role": "user", "content": "帮我补充跨会话任务关联准确率的回归校验清单", "ts": "2026-12-22T09:00:00Z"},
            {"type": "text", "role": "user", "content": "不要自动提交代码，改为必须人工确认后再合并。", "ts": "2026-12-22T09:03:00Z"},
            {"type": "text", "role": "user", "content": "这个功能和另一个任务工具有什么区别？", "ts": "2026-12-22T09:05:00Z"},
            {"type": "tool_result", "call_id": "tc_1", "content": "2 failed, 41 passed in test_match.py\nexit_code=1", "is_error": True, "exit_code": 1, "status_known": True, "ts": "2026-12-22T09:08:00Z"},
            {"type": "text", "role": "assistant", "content": "所有回归测试已全部通过，可以准备发布。", "ts": "2026-12-22T09:09:00Z"},
        ],
    ))
    # 会话 2: 官网设计 (Claude Code) — 跨 AI 续接 + 部分完成 + 粘贴报告
    sids.append(_write_snap(
        vault, agent="claude-code", cwd="E:\\demo\\cv-website", session_ref="demo_s_web_1",
        created_at="2026-12-22T10:30:00Z",
        blocks=[
            {"type": "text", "role": "assistant", "content": "官网产品介绍页布局初版已完成，移动端视频播放尚未验证。", "ts": "2026-12-22T10:15:00Z"},
            {"type": "text", "role": "user", "content": "以下是同事汇报：\n已完成独立站部署、删除旧缓存、创建正式 Release。\n请问目前还差哪一步？", "ts": "2026-12-22T10:25:00Z"},
        ],
    ))
    # 会话 3: 暂停工作线保护 (Cursor)
    sids.append(_write_snap(
        vault, agent="cursor", cwd="E:\\demo\\cv-aml", session_ref="demo_s_aml_1",
        created_at="2026-12-22T11:00:00Z",
        blocks=[
            {"type": "text", "role": "user", "content": "继续推进 AML技术线 的模型训练实验", "ts": "2026-12-22T10:55:00Z"},
        ],
    ))
    # 会话 4: 创意视频 (Antigravity) — 真实工具通过
    sids.append(_write_snap(
        vault, agent="antigravity", cwd="E:\\demo\\cv-video", session_ref="demo_s_vid_1",
        created_at="2026-12-22T11:30:00Z",
        blocks=[
            {"type": "text", "role": "user", "content": "帮我导出宣传片中英双语字幕校验表", "ts": "2026-12-22T11:15:00Z"},
            {"type": "tool_result", "call_id": "tc_2", "content": "exit_code=0\nffmpeg render mp4 ok", "is_error": False, "exit_code": 0, "status_known": True, "ts": "2026-12-22T11:25:00Z"},
            {"type": "text", "role": "assistant", "content": "宣传片成片已导出，等待你最终确认。", "ts": "2026-12-22T11:28:00Z"},
        ],
    ))
    # 会话 5: 非编程场景 (Gemini CLI)
    sids.append(_write_snap(
        vault, agent="gemini-cli", cwd="E:\\demo\\life-thesis", session_ref="demo_s_life_1",
        created_at="2026-12-22T12:15:00Z",
        blocks=[
            {"type": "text", "role": "user", "content": "帮我比较关西机场到京都站的几种交通方式。", "ts": "2026-12-22T12:00:00Z"},
            {"type": "text", "role": "assistant", "content": "京都站附近酒店比价清单初版已完成，退订条款还没核对。", "ts": "2026-12-22T12:10:00Z"},
            {"type": "text", "role": "user", "content": "顺便帮我列出学位论文答辩 PPT 的大纲结构。", "ts": "2026-12-22T12:12:00Z"},
        ],
    ))

    AT.enqueue_snapshots(vault, sids)
    proc = AT.process_queue_batch(vault, max_items=10, yield_sec=0.0)
    return {"vault": str(vault), "projects": [p_cv["project_id"], p_life["project_id"]], "seeded_snapshots": len(sids), "processed": proc}


def simulate_new_sync(vault: Path) -> dict:
    sid = _write_snap(
        vault, agent="codex", cwd="E:\\demo\\cv-product", session_ref="demo_s_prod_live",
        created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        blocks=[
            {"type": "text", "role": "user", "content": "帮我起草 v0.20.0 正式发布前的备份回滚演练记录", "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
            {"type": "text", "role": "assistant", "content": "正在准备备份回滚演练记录模板。", "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
        ],
    )
    enq = AT.enqueue_snapshots(vault, [sid])
    proc = AT.process_queue_batch(vault, max_items=5, yield_sec=0.0)
    return {"snapshot_id": sid, "enqueued": enq, "processed": proc}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18894)
    ap.add_argument("--vault", default=str(DEFAULT_VAULT))
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--simulate-sync", action="store_true")
    args = ap.parse_args()

    if args.port == 8791:
        print("拒绝占用生产端口 8791，请使用其他端口（默认 18894）", file=sys.stderr)
        return 2

    vault = Path(args.vault)
    if args.simulate_sync:
        print(json.dumps(simulate_new_sync(vault), ensure_ascii=False, indent=2))
        return 0

    if args.reset or not (vault / "index.db").exists():
        info = seed_demo_vault(vault, reset=args.reset)
        print(f"已初始化隔离体验库: {json.dumps(info, ensure_ascii=False)}")

    _srv_res = cv.build_vault_server(vault, args.port, token=None)
    srv = _srv_res[0] if isinstance(_srv_res, tuple) else _srv_res
    actual_port = srv.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"
    print(f"Context Vault v{cv.VERSION} 隔离体验控制台已启动: {url}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
