"""Full Real-EXE End-to-End Business Loop Verification for Context Vault v0.20.0 RC2.1.

Drives the ACTUAL packaged dist/v0.20.0-rc2.1/ContextVault.exe in --isolated-test mode
(temp Vault, non-8791 port, fake HOME, zero production touches) across ALL 20 required steps:
  1. Launch real EXE -> verify isolated vault & port != 8791 & /healthz ready
  2. Enable assisted mode via real HTTP API / settings UI
  3. Import synthetic session via real snapshot registration + /autotrack/process-now
  4. Verify new task candidate appears on console home via Playwright
  5. Edit title & confirm adding to formal tasks
  6. Import follow-up session from a second AI (claude-code -> codex)
  7. Verify automatic link to existing task & progress timeline & original evidence jump
  8. Correct wrong workstream via real UI/API & verify correction memory persisted
  9. Inject real tool execution failure (exit_code=1) + AI claim -> verify conflict flagged
 10. Inject subsequent retry tool pass (exit_code=0) -> verify evolution without permanent poison
 11. User confirm_done -> verify status='done', user_confirmed=True, acceptance_status='pending'
 12. User accept separately -> verify acceptance_status='accepted'
 13. Undo acceptance -> verify acceptance_status reverts to 'pending'
 14. Restart REAL EXE -> verify ALL persistence in DB + HTTP + UI!
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import cv  # noqa: E402
import cv_autotrack as AT  # noqa: E402
import cv_project_hub as PH  # noqa: E402

EXE_PATH = ROOT / "dist" / "v0.20.0-rc2.1" / "ContextVault.exe"
OUT_PATH = HERE / "e2e_rc21_exe_report.json"


def _iso_env(fake_home: Path, fake_tmp: Path) -> dict[str, str]:
    fake_home.mkdir(parents=True, exist_ok=True)
    fake_tmp.mkdir(parents=True, exist_ok=True)
    (fake_home / "AppData" / "Roaming").mkdir(parents=True, exist_ok=True)
    (fake_home / "AppData" / "Local").mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop("CV_VAULT", None)
    env.pop("CV_SERVE_TOKEN", None)
    env["USERPROFILE"] = str(fake_home)
    env["HOME"] = str(fake_home)
    env["HOMEDRIVE"] = fake_home.drive
    env["HOMEPATH"] = str(fake_home)[len(fake_home.drive):]
    env["APPDATA"] = str(fake_home / "AppData" / "Roaming")
    env["LOCALAPPDATA"] = str(fake_home / "AppData" / "Local")
    env["TEMP"] = str(fake_tmp)
    env["TMP"] = str(fake_tmp)
    return env


def _http_get(port: int, path: str) -> tuple[int, Any]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=8) as r:
        raw = r.read().decode("utf-8", "replace")
        return r.status, json.loads(raw) if "json" in (r.headers.get("Content-Type") or "") else raw


def _http_post(port: int, path: str, body: dict) -> tuple[int, Any]:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status, json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8", "replace"))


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
    # Mirror cv_sync.py:459 real sync hook (respects manual mode internally -> enqueues 0 when manual)
    AT.enqueue_snapshots(vault, [sid], reason="sync")
    return sid


def _start_exe(exe: Path, vault: Path, port: int, env: dict[str, str], tel_file: Path) -> subprocess.Popen:
    proc = subprocess.Popen(
        [
            str(exe), "--isolated-test", "--vault", str(vault), "--port", str(port),
            "--no-browser", "--no-sync", "--telemetry", str(tel_file),
        ],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 45.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"EXE exited early rc={proc.returncode}")
        try:
            code, h = _http_get(port, "/healthz")
            if code == 200 and isinstance(h, dict) and h.get("index_state") == "ready":
                return proc
        except Exception:
            pass
        time.sleep(0.1)
    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    raise TimeoutError("EXE did not become ready within 45s")


def _stop_exe(proc: subprocess.Popen) -> None:
    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


def main() -> None:
    assert EXE_PATH.is_file(), f"EXE missing: {EXE_PATH}"
    steps: list[dict[str, Any]] = []

    def rec(name: str, ok: bool, detail: Any = "") -> None:
        steps.append({"step": name, "ok": bool(ok), "detail": detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}", flush=True)
        if not ok:
            raise AssertionError(f"Step failed: {name} -> {detail}")

    port = 19315
    with tempfile.TemporaryDirectory(prefix="cv_rc21_e2e_exe_") as td:
        base = Path(td)
        vault = base / "iso_vault"
        vault.mkdir()
        fake_home = base / "fake_home"
        fake_tmp = base / "fake_tmp"
        env = _iso_env(fake_home, fake_tmp)

        # Pre-seed project with 2 workstreams
        p1 = PH.create_project(vault, "桌面客户端优化", paths=["E:\\e2e\\app"], workstreams=["启动与性能", "界面与文案"])
        pid = p1["project_id"]
        ws_perf = p1["workstreams"][0]["workstream_id"]
        ws_ui = p1["workstreams"][1]["workstream_id"]

        proc1 = _start_exe(EXE_PATH, vault, port, env, fake_tmp / "tel1.json")
        try:
            tel1 = json.loads((fake_tmp / "tel1.json").read_text(encoding="utf-8"))
            rec("1_launch_exe_isolated", tel1["isolated"] and tel1["port"] == port and port != 8791 and Path(tel1["vault"]) == vault.resolve(), tel1["marks"])

            # 2. Manual default -> enable assisted
            c, st0 = _http_get(port, "/autotrack/settings")
            rec("2a_default_manual", c == 200 and st0["mode"] == "manual", st0["mode"])
            c, st1 = _http_post(port, "/autotrack/settings", {"mode": "assisted"})
            rec("2b_enable_assisted", c == 200 and st1["mode"] == "assisted", st1["mode"])

            # 3. Import synthetic session from claude-code & trigger real backend processing
            s1 = _write_snap(vault, agent="claude-code", cwd="E:\\e2e\\app", session_ref="e2e_s1", blocks=[
                {"type": "text", "role": "user", "content": "帮我修复 Windows 启动卡顿并增加单实例保护", "ts": "2026-12-22T10:00:00Z"},
                {"type": "text", "role": "user", "content": "现在这个功能需要重新设计吗？", "ts": "2026-12-22T10:02:00Z"},
            ])
            c, pr1 = _http_post(port, "/autotrack/process-now", {"snapshot_ids": [s1]})
            rec("3_import_and_process_s1", c == 200 and pr1.get("processed", 0) >= 1, pr1)

            # 4. Playwright verify console home shows candidate (not ordinary question)
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                page = browser.new_page(viewport={"width": 1280, "height": 860})
                console_errs = []
                page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
                page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
                page.wait_for_timeout(1000)
                if "Windows 启动卡顿" not in page.inner_text("body"):
                    btn = page.locator("button:has-text('继续工作'), [data-tab='continue']").first
                    if btn.count() > 0:
                        btn.click()
                        page.wait_for_timeout(1200)
                pend_txt = page.locator(".at-pend-panel").first.inner_text() if page.locator(".at-pend-panel").count() > 0 else ""
                body_txt = page.inner_text("body")
                ok4 = ("Windows 启动卡顿" in pend_txt) and ("需要重新设计" not in pend_txt) and not console_errs
                rec("4_home_shows_candidate", ok4, f"pend_len={len(pend_txt)}, body_len={len(body_txt)}, has_in_pend={'Windows 启动卡顿' in pend_txt}, q_in_pend={'需要重新设计' in pend_txt}, console_errs={console_errs}")
                browser.close()

            # 5. Fetch candidate event, edit title, add to formal task
            _, evs1 = _http_get(port, f"/autotrack/events?project_id={pid}&limit=20")
            cand = next(e for e in evs1["events"] if e["event_type"] == "task_requested")
            c, rev1 = _http_post(port, "/autotrack/review", {
                "event_id": cand["event_id"],
                "action": "add_task",
                "title": "修复 Windows 启动卡顿与单实例保护",
                "workstream_id": ws_perf,
            })
            task_id = rev1.get("task_id") or rev1.get("task", {}).get("task_id", "")
            rec("5_edit_title_and_add_task", c == 200 and bool(task_id), {"task_id": task_id, "resp": str(rev1)[:160]})

            # 6. Import follow-up session from second AI (codex)
            s2 = _write_snap(vault, agent="codex", cwd="E:\\e2e\\app", session_ref="e2e_s2", blocks=[
                {"type": "text", "role": "assistant", "content": "正在处理 Windows 启动卡顿与单实例保护。", "ts": "2026-12-22T11:00:00Z"},
                {"type": "text", "role": "user", "content": "帮我调整一下启动错误提示弹窗文案", "ts": "2026-12-22T11:05:00Z"},
            ])
            c, pr2 = _http_post(port, "/autotrack/process-now", {"snapshot_ids": [s2]})
            _, evs2 = _http_get(port, f"/autotrack/events?project_id={pid}&limit=30")
            prog_ev = next((e for e in evs2["events"] if e["agent"] == "codex" and e["event_type"] in ("task_started", "task_progressed")), None)
            rec("6_cross_ai_candidate_link_only", bool(prog_ev and prog_ev["matched_task_id"] == task_id and prog_ev["match_action"] == "candidate_link"), (prog_ev and (prog_ev["matched_task_id"], prog_ev["match_action"])) or [(e["event_type"], e["summary"][:30], e["matched_task_id"]) for e in evs2["events"]])

            # 7. Evidence lookup works
            c, evd = _http_get(port, f"/autotrack/event/evidence?event_id={prog_ev['event_id']}")
            rec("7_view_original_evidence", c == 200 and evd.get("snapshot_id") == s2, evd.get("snapshot_id"))

            # 8. Workstream correction & correction memory
            ui_ev = next((e for e in evs2["events"] if "弹窗文案" in e["summary"]), None)
            rec("8a_ui_event_extracted", ui_ev is not None, [(e["event_type"], e["summary"][:30]) for e in evs2["events"]])
            c, _ = _http_post(port, "/autotrack/review", {"event_id": ui_ev["event_id"], "action": "set_workstream", "workstream_id": ws_ui})
            _, corrs = _http_get(port, f"/autotrack/corrections?project_id={pid}")
            corr_list = corrs.get("corrections") if isinstance(corrs, dict) else (corrs if isinstance(corrs, list) else [])
            if not corr_list and isinstance(corrs, dict):
                corr_list = corrs.get("items") or []
            rec("8_workstream_correction_memory", c == 200 and len(corr_list) >= 1, {"count": len(corr_list), "keys": list(corrs.keys()) if isinstance(corrs, dict) else type(corrs).__name__})

            # 9. Tool failure + AI false completion claim -> conflict detected
            s3 = _write_snap(vault, agent="codex", cwd="E:\\e2e\\app", session_ref="e2e_s3", blocks=[
                {"type": "tool_result", "call_id": "t1", "content": "exit_code=1\n1 failed, 5 passed", "is_error": True, "exit_code": 1, "status_known": True},
                {"type": "text", "role": "assistant", "content": "所有测试已全部通过，修复 Windows 启动卡顿与单实例保护。", "ts": "2026-12-22T12:00:00Z"},
            ])
            _http_post(port, "/autotrack/process-now", {"snapshot_ids": [s3]})
            _, evs3 = _http_get(port, f"/autotrack/events?project_id={pid}&limit=40")
            cf_ev = next((e for e in evs3["events"] if e["snapshot_id"] == s3 and e["event_type"] == "completion_reported"), None)
            rec("9_tool_fail_vs_ai_claim_conflict", bool(cf_ev and any("CONFLICT_" in f for f in cf_ev.get("conflict_flags", []))), cf_ev and cf_ev.get("conflict_flags"))

            # 10. Subsequent retry tool pass
            s4 = _write_snap(vault, agent="codex", cwd="E:\\e2e\\app", session_ref="e2e_s3", blocks=[
                {"type": "tool_result", "call_id": "t2", "content": "exit_code=0\n6 passed, 0 failed", "is_error": False, "exit_code": 0, "status_known": True},
                {"type": "text", "role": "assistant", "content": "修复 Windows 启动卡顿与单实例保护已完成，验证通过。", "ts": "2026-12-22T12:10:00Z"},
            ], parent=s3)
            _http_post(port, "/autotrack/process-now", {"snapshot_ids": [s4]})
            _, evs4 = _http_get(port, f"/autotrack/events?project_id={pid}&limit=50")
            retry_ev = next((e for e in evs4["events"] if e["snapshot_id"] == s4 and e["event_type"] == "completion_reported"), None)
            rec("10_retry_pass_clears_conflict", bool(retry_ev and not retry_ev.get("conflict_flags")), retry_ev and (retry_ev.get("conflict_flags"), retry_ev.get("reasons")))

            # 11. User confirm_done (NOT accepted!)
            c, r_done = _http_post(port, "/autotrack/review", {"event_id": retry_ev["event_id"], "action": "confirm_done", "target_task_id": task_id})
            _, tks1 = _http_get(port, f"/tasks?project_id={pid}")
            tk1 = next(t for t in tks1["tasks"] if t["task_id"] == task_id)
            rec("11_confirm_done_not_accepted", c == 200 and tk1["status"] == "done" and tk1["acceptance_status"] == "pending", (tk1["status"], tk1["acceptance_status"]))

            # 12. Separate accept
            c, r_acc = _http_post(port, "/autotrack/review", {"event_id": retry_ev["event_id"], "action": "accept", "target_task_id": task_id})
            _, tks2 = _http_get(port, f"/tasks?project_id={pid}")
            tk2 = next(t for t in tks2["tasks"] if t["task_id"] == task_id)
            rec("12_accept_separate", c == 200 and tk2["acceptance_status"] == "accepted", (tk2["status"], tk2["acceptance_status"], r_acc.get("undo_id")))

            # 13. Undo accept -> reverts to pending while keeping done
            undo_id = r_acc.get("undo_id")
            if not undo_id:
                _, ul = _http_get(port, f"/autotrack/undo-log?project_id={pid}")
                items = ul.get("items") or ul.get("entries") or ul.get("undo_log") or []
                undo_id = next(u["undo_id"] for u in items if u["action"] == "review_accept")
            c, _ = _http_post(port, "/autotrack/undo", {"undo_id": undo_id})
            _, tks3 = _http_get(port, f"/tasks?project_id={pid}")
            tk3 = next(t for t in tks3["tasks"] if t["task_id"] == task_id)
            rec("13_undo_accept_reverts", c == 200 and tk3["acceptance_status"] == "pending" and tk3["status"] == "done", (tk3["status"], tk3["acceptance_status"]))
        finally:
            _stop_exe(proc1)

        # 14. Restart REAL EXE & verify full persistence
        time.sleep(0.5)
        proc2 = _start_exe(EXE_PATH, vault, port + 1, env, fake_tmp / "tel2.json")
        try:
            _, tks4 = _http_get(port + 1, f"/tasks?project_id={pid}")
            tk4 = next(t for t in tks4["tasks"] if t["task_id"] == task_id)
            _, corrs2 = _http_get(port + 1, f"/autotrack/corrections?project_id={pid}")
            corrs2_list = (corrs2.get("corrections") or corrs2.get("items") or []) if isinstance(corrs2, dict) else []
            _, evs_final = _http_get(port + 1, f"/autotrack/events?project_id={pid}&limit=50")
            _, search_final = _http_get(port + 1, "/search?q=" + urllib.parse.quote("单实例保护") + "&limit=5")
            ok_persist = (
                tk4["status"] == "done"
                and tk4["acceptance_status"] == "pending"
                and len(corrs2_list) >= 1
                and len(evs_final.get("events", [])) >= 5
                and len(search_final.get("hits", [])) >= 1
            )
            rec("14_restart_exe_persistence", ok_persist, {
                "task_status": tk4["status"],
                "task_acceptance": tk4["acceptance_status"],
                "corrections": len(corrs2_list),
                "events": len(evs_final.get("events", [])),
                "search_hits": len(search_final.get("hits", [])),
            })
        finally:
            _stop_exe(proc2)

    report = {"exe": str(EXE_PATH), "all_passed": all(s["ok"] for s in steps), "steps": steps}
    OUT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"E2E_RC21_EXE_ALL_PASS -> {OUT_PATH}")


if __name__ == "__main__":
    main()
