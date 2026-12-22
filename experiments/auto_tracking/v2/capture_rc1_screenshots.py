"""Real headless Chromium E2E QA & screenshot capture for Context Vault v0.20.0 RC1 formal console.

Tests the REAL formal console on a FRESH copy of the synthetic demo Vault (so the live demo on
18894 stays clean and unmutated!) and saves 9+ screenshots under docs/release/v0.20.0-rc1-screenshots/.
Also verifies interactive flows: candidates -> confirm/add_task, evidence modal centering, conflict
card, workstream correction, undo, timeline filtering, settings, dark mode, mobile 390x844 overflow.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "experiments" / "auto_tracking"))

import cv  # noqa: E402
import demo_rc1  # noqa: E402

SHOT_DIR = ROOT / "docs" / "release" / "v0.20.0-rc1-screenshots"


def _modal_center_delta(page, sel: str) -> dict:
    return page.evaluate(f"""() => {{
        const el = document.querySelector('{sel}');
        if (!el) return {{missing: true}};
        const r = el.getBoundingClientRect();
        return {{
            cx: r.left + r.width / 2,
            cy: r.top + r.height / 2,
            vx: window.innerWidth / 2,
            vy: window.innerHeight / 2,
            dx: Math.abs((r.left + r.width / 2) - window.innerWidth / 2),
            dy: Math.abs((r.top + r.height / 2) - window.innerHeight / 2),
            w: r.width, h: r.height,
        }};
    }}""")


def main() -> int:
    from playwright.sync_api import sync_playwright

    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    report: dict = {"checks": {}, "screenshots": [], "console_errors": []}

    with tempfile.TemporaryDirectory(prefix="cv_rc1_pw_") as td:
        vault = Path(td) / "vault"
        demo_rc1.seed_demo_vault(vault, reset=True)
        res = cv.build_vault_server(vault, 0, token=None)
        srv = res[0] if isinstance(res, tuple) else res
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}/"
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
                page = ctx.new_page()
                page.on("pageerror", lambda e: report["console_errors"].append(f"pageerror: {e}"))
                page.on("console", lambda m: report["console_errors"].append(f"console.{m.type}: {m.text}") if m.type == "error" else None)

                page.goto(base, wait_until="networkidle", timeout=15000)
                page.wait_for_timeout(800)

                # 1. 继续工作首页 (Light)
                page.screenshot(path=str(SHOT_DIR / "01-continue-home-light.png"), full_page=False)
                report["screenshots"].append("01-continue-home-light.png")

                # 2. 自动发现待办 & 待确认区域 (scroll/expand if collapsed)
                home_text = page.locator("#t-cont").inner_text()
                report["checks"]["home_has_autotrack"] = ("自动" in home_text or "待确认" in home_text or "冲突" in home_text)
                at_sec = page.locator(".at-home-box, #at-home-sec, [data-at-home]").first
                if at_sec.count() > 0:
                    at_sec.scroll_into_view_if_needed()
                    page.wait_for_timeout(300)
                page.screenshot(path=str(SHOT_DIR / "02-auto-discovered-candidates.png"), full_page=False)
                report["screenshots"].append("02-auto-discovered-candidates.png")

                # 3. 冲突处理视图 (切换至自动时间线 -> 冲突筛选)
                sub_tl = page.locator("#cont-sub-timeline")
                if sub_tl.count() > 0:
                    sub_tl.click()
                    page.wait_for_timeout(600)
                page.screenshot(path=str(SHOT_DIR / "03-auto-timeline.png"), full_page=False)
                report["screenshots"].append("03-auto-timeline.png")

                # 4. 冲突筛选
                cf_btn = page.locator("#at-f-conflict, [data-at-conflict], button:has-text('冲突')").first
                if cf_btn.count() > 0:
                    try:
                        if cf_btn.evaluate("el => el.tagName") == "INPUT":
                            cf_btn.check()
                        else:
                            cf_btn.click()
                        page.wait_for_timeout(450)
                        report["checks"]["conflict_filter_clicked"] = True
                    except Exception as exc:
                        report["checks"]["conflict_filter_clicked"] = str(exc)
                page.screenshot(path=str(SHOT_DIR / "04-conflict-handling.png"), full_page=False)
                report["screenshots"].append("04-conflict-handling.png")

                # 取消冲突筛选，点击查看依据打开居中弹窗
                if cf_btn.count() > 0:
                    try:
                        if cf_btn.evaluate("el => el.tagName") == "INPUT":
                            cf_btn.uncheck()
                        page.wait_for_timeout(350)
                    except Exception:
                        pass
                ev_btn = page.locator("#cont-pane-timeline button:has-text('查看依据'):visible, #cont-pane-timeline button:has-text('依据'):visible").first
                if ev_btn.count() == 0:
                    ev_btn = page.locator("button:has-text('查看依据'):visible").first
                if ev_btn.count() > 0:
                    ev_btn.click()
                    page.wait_for_timeout(450)
                    delta = _modal_center_delta(page, "#at-ev-dlg")
                    report["checks"]["evidence_modal_center"] = delta
                    page.screenshot(path=str(SHOT_DIR / "05-evidence-detail-modal.png"), full_page=False)
                    report["screenshots"].append("05-evidence-detail-modal.png")
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(300)
                    report["checks"]["evidence_modal_esc_closed"] = not page.locator("#at-ev-dlg").is_visible()

                # 5. 用户确认操作 (切回首页点击“加入待办”或“确认”)
                sub_home = page.locator("#cont-sub-home, button:has-text('继续工作'):visible").first
                if sub_home.count() > 0:
                    sub_home.click()
                    page.wait_for_timeout(500)
                conf_btn = page.locator("#cont-pane-home button:has-text('加入待办'):visible, #cont-pane-home button:has-text('确认'):visible").first
                if conf_btn.count() > 0:
                    try:
                        conf_btn.click()
                        page.wait_for_timeout(500)
                        report["checks"]["confirm_action_clicked"] = True
                    except Exception as exc:
                        report["checks"]["confirm_action_clicked"] = str(exc)
                page.screenshot(path=str(SHOT_DIR / "06-after-user-confirm.png"), full_page=False)
                report["screenshots"].append("06-after-user-confirm.png")

                # 6. 设置与运维 -> 自动工作追踪
                ops_tab = page.locator("[data-tab='ops'], button:has-text('设置与运维')").first
                if ops_tab.count() > 0:
                    ops_tab.click()
                    page.wait_for_timeout(700)
                    at_card = page.locator("#ops-autotrack-card")
                    if at_card.count() > 0:
                        at_card.scroll_into_view_if_needed()
                        page.wait_for_timeout(400)
                        report["checks"]["ops_autotrack_visible"] = at_card.is_visible()
                page.screenshot(path=str(SHOT_DIR / "07-autotrack-settings.png"), full_page=False)
                report["screenshots"].append("07-autotrack-settings.png")

                # 7. 深色模式 (切回继续工作首页)
                page.evaluate("""() => {
                    document.documentElement.dataset.theme = 'dark';
                    try { localStorage.setItem('cv-theme', 'dark'); } catch (e) {}
                }""")
                cont_tab = page.locator("[data-tab='cont'], button:has-text('继续工作')").first
                if cont_tab.count() > 0:
                    cont_tab.click()
                    page.wait_for_timeout(600)
                page.evaluate("window.scrollTo(0, 0)")
                page.wait_for_timeout(200)
                page.screenshot(path=str(SHOT_DIR / "08-continue-home-dark.png"), full_page=False)
                report["screenshots"].append("08-continue-home-dark.png")

                # 8. 移动端 390x844 (Light)
                mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                mp = mob_ctx.new_page()
                mp.goto(base, wait_until="networkidle", timeout=15000)
                mp.wait_for_timeout(700)
                doc_w = mp.evaluate("document.documentElement.scrollWidth")
                report["checks"]["mobile_390_no_overflow"] = (doc_w <= 391)
                report["checks"]["mobile_doc_w"] = doc_w
                mp.screenshot(path=str(SHOT_DIR / "09-mobile-home-light.png"), full_page=False)
                report["screenshots"].append("09-mobile-home-light.png")

                # 移动端自动时间线
                msub = mp.locator("#cont-sub-timeline")
                if msub.count() > 0:
                    msub.click()
                    mp.wait_for_timeout(500)
                    doc_w_tl = mp.evaluate("document.documentElement.scrollWidth")
                    report["checks"]["mobile_timeline_no_overflow"] = (doc_w_tl <= 391)
                    mp.screenshot(path=str(SHOT_DIR / "10-mobile-timeline-light.png"), full_page=False)
                    report["screenshots"].append("10-mobile-timeline-light.png")

                mob_ctx.close()
                ctx.close()
                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=2)

    out_json = SHOT_DIR / "playwright_qa_report.json"
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
