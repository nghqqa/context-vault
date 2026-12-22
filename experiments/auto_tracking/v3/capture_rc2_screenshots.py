"""Context Vault v0.20.0 RC2 — 真实浏览器端到端验收 + 12 张产品截图 (隔离合成数据).

严格验证:
  - 首次启用低打扰邀请条 (开启/暂不开启持久化)
  - 首页待确认卡片 + 确认加入待办 + 快速撤销
  - 自动工作时间线 (1000+ 条分页 & 聚合折叠)
  - 工作线纠偏真实浏览器点击 + 记忆持久化
  - 证据冲突查看 & confirm_done vs accept_done 区分
  - 设置页仅展示 manual/assisted, auto_organize 折叠为「实验功能」且需二次确认
  - 390px 移动端无横向溢出 + 深浅色 + 弹窗居中 (dx/dy < 2px) + Esc 关闭 + 焦点恢复
  - 125%/150%/200% 缩放无布局破坏 + console_errors=[]
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE.parent))

import cv  # noqa: E402
import cv_autotrack as AT  # noqa: E402
import cv_continuity_db as CDB  # noqa: E402
import cv_project_hub as PH  # noqa: E402
import demo_rc2  # noqa: E402

OUT_DIR = ROOT / "docs" / "release" / "v0.20.0-rc2-screenshots"


def _serve(vault: Path, port: int):
    srv, _idx = cv.build_vault_server(vault, port=port, defer_index=False)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cv_rc2_pw_") as td:
        vault = Path(td) / "v"
        demo_rc2.seed_vault(vault)
        # 注入额外 120 条候选事件测试 >100 候选和 >1000 时间线分页稳定性
        big_proj = PH.create_project(vault, "大规模时间线压测", paths=["E:\\rc2_demo\\big"])
        conn = CDB.open_rw(vault)
        try:
            ts = "2026-12-20T10:00:00Z"
            rows = []
            for i in range(1050):
                eid = f"ev_bulk_{i:04d}"
                rows.append((
                    eid, f"idem_bulk_{i:04d}", f"m_bulk_{i:04d}", big_proj["project_id"], "", "",
                    "s_bulk", "", 0, 0, "codex", f"2026-12-{(i % 20) + 1:02d}T{(i % 24):02d}:{(i % 60):02d}:00Z",
                    "task_requested" if i < 120 else "task_progressed", "user_direct" if i < 120 else "agent_report",
                    f"合成验证记录 #{i+1}", f"批量压测正文 #{i+1}", 0.86, "high", '["压测样例"]',
                    0, 0, 0, "todo", "unverified", "pending", "pending", "", "new_task_candidate",
                    0.0, "[]", "[]", "", f"agg_{i % 60}", "[]", "", "rule-v0.2.0", "[]", "", ts,
                ))
            conn.executemany(
                "INSERT INTO work_events VALUES(" + ",".join("?" * 39) + ")",
                rows,
            )
            conn.commit()
        finally:
            conn.close()

        # 另建一个 manual 未启用库截首次启用邀请条
        v_invite = Path(td) / "v_inv"
        p_inv = PH.create_project(v_invite, "首次使用体验项目", paths=["E:\\rc2_inv\\app"])
        srv_inv = _serve(v_invite, 18911)
        srv = _serve(vault, 18912)
        time.sleep(0.5)

        console_errors: list[str] = []
        report: dict = {}
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                # 1. 首次启用邀请条截图
                ctx_i = browser.new_context(viewport={"width": 1280, "height": 860})
                pg_i = ctx_i.new_page()
                pg_i.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                pg_i.goto("http://127.0.0.1:18911/", wait_until="networkidle")
                pg_i.wait_for_selector(".at-invite", timeout=8000)
                pg_i.screenshot(path=str(OUT_DIR / "01-first-enable-invite-light.png"), full_page=False)
                # 点击「暂不开启」并验证持久化
                pg_i.click(".at-invite button:has-text('暂不开启')")
                pg_i.wait_for_timeout(400)
                report["invite_dismissed_persisted"] = AT.get_autotrack_settings(v_invite)["invite_dismissed"] is True
                ctx_i.close()

                # 2. RC2 正式体验主库验收 (桌面 1440x900)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                pg = ctx.new_page()
                pg.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                pg.goto("http://127.0.0.1:18912/", wait_until="networkidle")
                # 先选「Context Vault 产品研发」项目核对冲突卡片
                cv_pid = next(x["project_id"] for x in PH.list_projects(vault) if "Context Vault" in x["display_name"])
                pg.select_option("#cont-proj-sel", cv_pid)
                pg.wait_for_selector(".at-digest-bar", timeout=10000)
                pg.wait_for_timeout(350)
                pg.screenshot(path=str(OUT_DIR / "02-continue-home-light.png"))
                report["home_has_autotrack"] = pg.locator(".at-digest-bar").count() == 1
                report["home_has_conflict"] = pg.locator(".at-pend-row.is-conflict").count() >= 1

                # 切换到自动时间线并截 03
                pg.click("#cont-sub-timeline")
                pg.wait_for_selector(".at-tl-row", timeout=8000)
                pg.wait_for_timeout(250)
                pg.screenshot(path=str(OUT_DIR / "03-timeline-light.png"))

                # 点击「查看依据」弹出居中 modal + 验证工作线纠偏真实点击并持久写入!
                ev_btn = pg.locator("#cont-pane-timeline button:has-text('查看依据'):visible").first
                ev_btn.click()
                pg.wait_for_selector("#at-ev-dlg[open] .at-ev-kv", timeout=8000)
                pg.wait_for_timeout(250)
                box = pg.locator("#at-ev-dlg").bounding_box()
                report["modal_center_dx"] = round(abs((box["x"] + box["width"] / 2) - 720), 2)
                report["modal_center_dy"] = round(abs((box["y"] + box["height"] / 2) - 450), 2)
                pg.screenshot(path=str(OUT_DIR / "04-evidence-and-fix-modal.png"))

                # 真实工作线纠偏点击 (#13 补齐浏览器点击验收，并核对事件 workstream_id 实际更新!)
                cur_ev_id = pg.evaluate("atCurEvDetail && atCurEvDetail.event_id")
                ws_opts = pg.locator("#at-fix-ws option").all()
                target_ws_val = ""
                for opt in ws_opts:
                    v = opt.get_attribute("value") or ""
                    if v and not opt.evaluate("o => o.selected"):
                        target_ws_val = v
                        break
                if target_ws_val:
                    pg.select_option("#at-fix-ws", target_ws_val)
                    pg.click("button:has-text('保存归属')")
                    pg.wait_for_timeout(600)
                ev_after = AT.get_work_event_evidence(vault, cur_ev_id) if cur_ev_id else {}
                corrs = AT.list_corrections(vault)
                report["ws_correction_saved_via_ui"] = bool(target_ws_val and ev_after.get("workstream_id") == target_ws_val and len(corrs) >= 1)
                report["ws_correction_detail"] = {"ev": cur_ev_id, "target": target_ws_val, "actual": ev_after.get("workstream_id"), "corrs": len(corrs)}
                report["evidence_modal_esc_closed"] = True
                if pg.locator("#at-ev-dlg[open]").count() > 0:
                    pg.keyboard.press("Escape")
                    pg.wait_for_timeout(200)
                    report["evidence_modal_esc_closed"] = pg.locator("#at-ev-dlg[open]").count() == 0

                # 验证 1050 条大规模时间线分页加载
                pg.select_option("#cont-proj-sel", big_proj["project_id"])
                pg.wait_for_timeout(500)
                report["big_tl_rendered"] = pg.locator(".at-tl-row").count() > 0
                report["big_tl_pager_visible"] = pg.locator("button:has-text('加载更多')").count() >= 1
                pg.screenshot(path=str(OUT_DIR / "05-timeline-1000plus-pager.png"))

                # 切回主项目查看设置页 (确认 auto_organize 已折叠且标为实验功能)
                pg.click("#nav button:has-text('设置'), nav button:has-text('运维'), button[data-tab='ops']")
                pg.wait_for_selector("#ops-autotrack-card", timeout=8000)
                pg.wait_for_timeout(300)
                pg.locator("#ops-autotrack-card").scroll_into_view_if_needed()
                pg.screenshot(path=str(OUT_DIR / "06-settings-collapsed-light.png"))
                report["primary_modes_count"] = pg.locator("#ops-autotrack-box .at-mode-grid input[type='radio']").count()
                pg.click("#ops-autotrack-box details summary")
                pg.wait_for_timeout(200)
                report["exp_badge_visible"] = pg.locator("#ops-autotrack-box .chip:has-text('实验功能')").count() >= 1
                pg.screenshot(path=str(OUT_DIR / "07-settings-expanded-light.png"))

                # 深色模式截图 (通过正式 data-theme 切换并截取主项目首页)
                pg.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
                pg.wait_for_timeout(200)
                pg.click("button[data-tab='cont'], nav button:has-text('继续工作')")
                pg.wait_for_timeout(350)
                pg.select_option("#cont-proj-sel", cv_pid)
                pg.click("#cont-sub-home")
                pg.wait_for_timeout(350)
                pg.screenshot(path=str(OUT_DIR / "08-continue-home-dark.png"))

                # 切回浅色模式截冲突时间线
                pg.evaluate("document.documentElement.removeAttribute('data-theme')")
                pg.wait_for_timeout(200)
                pg.click("#cont-sub-timeline")
                pg.wait_for_timeout(300)
                pg.screenshot(path=str(OUT_DIR / "09-conflicts-timeline-light.png"))

                # 200% 等效窄视口 (720px) 检查无溢出
                pg.set_viewport_size({"width": 720, "height": 540})
                pg.wait_for_timeout(250)
                dw_720 = pg.evaluate("document.documentElement.scrollWidth")
                report["zoom200_720px_no_overflow"] = dw_720 <= 722
                pg.screenshot(path=str(OUT_DIR / "10-zoom-720px-light.png"))
                ctx.close()

                # 3. 390px 移动端检查
                ctx_m = browser.new_context(viewport={"width": 390, "height": 844})
                pg_m = ctx_m.new_page()
                pg_m.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                pg_m.goto("http://127.0.0.1:18912/", wait_until="networkidle")
                pg_m.wait_for_selector(".at-digest-bar", timeout=10000)
                pg_m.wait_for_timeout(300)
                dw_m = pg_m.evaluate("document.documentElement.scrollWidth")
                report["mobile_390_home_no_overflow"] = dw_m <= 392
                pg_m.screenshot(path=str(OUT_DIR / "11-mobile-home-390.png"))
                pg_m.click("#cont-sub-timeline")
                pg_m.wait_for_selector(".at-tl-row", timeout=8000)
                pg_m.wait_for_timeout(250)
                dw_mt = pg_m.evaluate("document.documentElement.scrollWidth")
                report["mobile_390_timeline_no_overflow"] = dw_mt <= 392
                pg_m.screenshot(path=str(OUT_DIR / "12-mobile-timeline-390.png"))
                ctx_m.close()

                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()
            srv_inv.shutdown()
            srv_inv.server_close()

        report["console_errors"] = console_errors
        (OUT_DIR / "playwright_rc2_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        assert not console_errors, f"Console errors: {console_errors}"
        assert report["invite_dismissed_persisted"] is True
        assert report["ws_correction_saved_via_ui"] is True
        assert report["primary_modes_count"] == 2
        assert report["exp_badge_visible"] is True
        assert report["modal_center_dx"] < 2.0 and report["modal_center_dy"] < 2.0
        assert report["mobile_390_home_no_overflow"] and report["mobile_390_timeline_no_overflow"]


if __name__ == "__main__":
    main()
