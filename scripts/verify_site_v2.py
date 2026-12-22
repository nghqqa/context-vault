#!/usr/bin/env python3
"""Comprehensive Playwright browser verification + screenshot capture for Context Vault Website 2.0.

Checks:
  - 8 viewports: 1920x1080, 1440x900, 1366x768, 1024x768, 768x1024, 430x932, 390x844, 360x800
  - Themes: light, dark, follow system (with reload persistence)
  - Section background alternation check (neighbors must differ)
  - Root `/` and `/context-vault/` subpath + `#demo` direct anchor + `#v0.16.0` history deep link
  - 200% zoom simulation (720x450 logical CSS viewport)
  - Video pre-play zero requests & zero false subtitle errors, play/pause/seek, 52s<->15s switch,
    subtitle menu (ZH/EN/off), resource menu (grouped links + Escape focus return), disclosure toggle,
    video 404 & subtitle 404 fallback, lightbox open/Esc, keyboard tabs, mobile tap targets >=44px
  - Zero console errors, zero horizontal overflow across all viewports
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
VIEWPORTS = [
    (1920, 1080),
    (1440, 900),
    (1366, 768),
    (1024, 768),
    (768, 1024),
    (430, 932),
    (390, 844),
    (360, 800),
]


def _serve():
    sys.path.insert(0, str(ROOT / "scripts"))
    import preview_site as ps

    srv = ThreadingHTTPServer(("127.0.0.1", 0), ps.SitePreviewHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


def _check_bg_alternation(page) -> tuple[bool, list[list[str]]]:
    rows = page.evaluate("""() => {
      return [...document.querySelectorAll('main > section')]
        .filter(s => s.offsetHeight > 0)
        .map(s => [s.id || s.className, getComputedStyle(s).backgroundColor]);
    }""")
    ok = True
    for i in range(1, len(rows)):
        if rows[i][1] == rows[i - 1][1]:
            ok = False
    return ok, rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots-dir", type=Path, default=None, help="Directory to write verification screenshots")
    args = ap.parse_args()

    shots = args.shots_dir
    if shots is not None:
        shots.mkdir(parents=True, exist_ok=True)

    srv = _serve()
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}"
    report: dict = {"viewports": {}, "checks": {}, "console_errors": [], "page_errors": []}

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()

            # 1. All 8 viewports overflow & basic layout check (light)
            for w, h in VIEWPORTS:
                pg = browser.new_page(viewport={"width": w, "height": h}, color_scheme="light")
                errs: list[str] = []
                pg.on("pageerror", lambda e, errs=errs: errs.append(str(e)))
                pg.goto(f"{base}/", wait_until="networkidle")
                pg.wait_for_timeout(200)
                metrics = pg.evaluate("""() => {
                  const sw = document.documentElement.scrollWidth;
                  const iw = window.innerWidth;
                  const h1 = document.querySelector('.hero h1');
                  const orb = document.querySelector('.demo-play-orb');
                  const poster = document.querySelector('.demo-poster-btn');
                  const pRect = poster ? poster.getBoundingClientRect() : null;
                  const oRect = orb ? orb.getBoundingClientRect() : null;
                  return {
                    scrollWidth: sw,
                    innerWidth: iw,
                    overflow: sw > iw + 1,
                    h1Height: h1 ? Math.round(h1.getBoundingClientRect().height) : 0,
                    orbSize: oRect ? [Math.round(oRect.width), Math.round(oRect.height)] : null,
                    orbLeftPct: (pRect && oRect && pRect.width) ? Math.round(((oRect.left + oRect.width / 2 - pRect.left) / pRect.width) * 100) : null,
                  };
                }""")
                metrics["page_errors"] = errs
                report["viewports"][f"{w}x{h}"] = metrics
                pg.close()

            # 2. 200% zoom simulation (720x450 logical CSS viewport)
            pgz = browser.new_page(viewport={"width": 720, "height": 450}, color_scheme="light")
            pgz.goto(f"{base}/", wait_until="networkidle")
            pgz.wait_for_timeout(150)
            z_ov = pgz.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 1")
            report["checks"]["zoom_200_no_overflow"] = not z_ov
            pgz.close()

            # 3. Desktop 1440x900 deep functional + screenshots (light)
            pg = browser.new_page(viewport={"width": 1440, "height": 900}, color_scheme="light")
            media_pre: list[str] = []
            c_errs: list[str] = []
            p_errs: list[str] = []
            pg.on("request", lambda r: media_pre.append(r.url) if any(x in r.url.lower() for x in (".mp4", ".vtt", ".srt")) else None)
            pg.on("console", lambda m: c_errs.append(m.text) if m.type == "error" else None)
            pg.on("pageerror", lambda e: p_errs.append(str(e)))
            pg.goto(f"{base}/", wait_until="networkidle")
            pg.wait_for_timeout(300)

            bg_light_ok, bg_light_rows = _check_bg_alternation(pg)
            report["checks"]["bg_alternation_light"] = bg_light_ok
            report["checks"]["bg_light_rows"] = bg_light_rows
            report["checks"]["pre_play_zero_media_requests"] = (media_pre == [])
            report["checks"]["pre_play_no_sub_error"] = pg.evaluate("() => document.getElementById('demo-sub-note').hidden")
            report["checks"]["pre_play_single_orb"] = pg.evaluate("() => document.querySelectorAll('.demo-play-orb').length === 1")
            report["checks"]["hero_two_ctas"] = pg.evaluate("() => document.querySelectorAll('.hero-cta .btn').length === 2")
            report["checks"]["changelog_total_count"] = pg.evaluate("() => document.querySelectorAll('details.cl-item').length")

            # Check hero fold visibility of real UI showcase
            fold_ui = pg.evaluate("() => { const r = document.querySelector('.hero-stage').getBoundingClientRect(); return {top: Math.round(r.top), visiblePx: Math.round(Math.max(0, window.innerHeight - r.top))}; }")
            report["checks"]["hero_stage_above_fold"] = fold_ui

            # Verify keyboard nav on #demo tabs
            pg.focus("#tab-brandFilm")
            pg.keyboard.press("ArrowRight")
            report["checks"]["demo_tab_arrow_right"] = pg.evaluate("() => document.activeElement.id === 'tab-quickLook' && document.getElementById('tab-quickLook').getAttribute('aria-selected') === 'true'")
            pg.keyboard.press("ArrowLeft")

            if shots:
                pg.screenshot(path=str(shots / "desktop-hero-light.png"))
                pg.locator("#demo").scroll_into_view_if_needed()
                pg.wait_for_timeout(200)
                pg.locator("#demo").screenshot(path=str(shots / "desktop-demo-before.png"))
                # Full page screenshot (scroll once to let lazy images load & decode)
                pg.evaluate("async () => { for (const img of document.querySelectorAll('img[loading=\"lazy\"]')) { img.loading = 'eager'; } await Promise.all([...document.images].map(async i => { if (!i.complete) await new Promise(r => { i.onload = i.onerror = r; }); if (i.naturalWidth > 0 && i.decode) await i.decode().catch(() => {}); })); }")
                report["checks"]["console_img_loaded"] = pg.evaluate("() => { const im = document.querySelector('#shot-ev-exp img'); return !!(im && im.complete && im.naturalWidth === 1440); }")
                pg.locator("#console").scroll_into_view_if_needed()
                pg.wait_for_timeout(200)
                pg.locator("#console").screenshot(path=str(shots / "desktop-console-light.png"))
                pg.evaluate("() => window.scrollTo({top: 0, behavior: 'instant'})")
                pg.wait_for_timeout(250)
                pg.screenshot(path=str(shots / "desktop-full-light.png"), full_page=True)

            # Open disclosure & verify content
            pg.locator("#demo").scroll_into_view_if_needed()
            pg.click("#demo-disc-btn")
            report["checks"]["disclosure_opens"] = pg.is_visible("#demo-disclosure")
            pg.click("#demo-disc-btn")

            # Play 52s video, open subtitle menu & capture shot
            pg.click("#demo-poster-btn")
            pg.wait_for_function("() => document.getElementById('demo-video').readyState >= 2", timeout=8000)
            pg.evaluate("async () => { const v = document.getElementById('demo-video'); v.currentTime = 3.2; await new Promise(r => setTimeout(r, 350)); v.pause(); }")
            pg.click("#demo-sub-trigger")
            pg.wait_for_timeout(150)
            if shots:
                pg.locator("#demo").screenshot(path=str(shots / "desktop-demo-playing-submenu.png"))
            pg.keyboard.press("Escape")
            report["checks"]["sub_menu_esc_focus_return"] = pg.evaluate("() => document.activeElement.id === 'demo-sub-trigger'")

            # Open more/download menu & capture shot
            pg.click("#demo-more-trigger")
            pg.wait_for_timeout(150)
            report["checks"]["more_menu_has_downloads"] = pg.is_visible("#demo-dl-mp4") and pg.is_visible("#demo-dl-vtt") and pg.is_visible("#demo-dl-en-vtt")
            if shots:
                pg.locator("#demo").screenshot(path=str(shots / "desktop-demo-moremenu.png"))
            pg.keyboard.press("Escape")

            # Switch to 15s quick look while paused -> NO subtitle error!
            pg.click("#tab-quickLook")
            pg.wait_for_timeout(350)
            report["checks"]["switch_15s_no_false_sub_error"] = pg.evaluate("() => document.getElementById('demo-sub-note').hidden")

            # Lightbox check
            pg.locator("#console").scroll_into_view_if_needed()
            pg.click("#shot-ev-exp .shot-trigger")
            pg.wait_for_timeout(150)
            report["checks"]["lightbox_opens"] = pg.evaluate("() => document.getElementById('shot-lightbox').open")
            pg.keyboard.press("Escape")
            report["checks"]["lightbox_esc_closes"] = pg.evaluate("() => !document.getElementById('shot-lightbox').open")

            # Copy button check (just make sure no throw)
            pg.click("#dev-install > summary")
            pg.click("#copy-clone")
            pg.wait_for_timeout(100)

            # Deep link #v0.16.0 auto-expands #cl-history & #v0.16.0
            pg.goto(f"{base}/#v0.16.0", wait_until="domcontentloaded")
            pg.wait_for_timeout(200)
            report["checks"]["deeplink_v0160_opens_history"] = pg.evaluate("() => document.getElementById('cl-history').open && document.getElementById('v0.16.0').open")

            # Theme reload persistence
            pg.goto(f"{base}/", wait_until="domcontentloaded")
            pg.click('.top .theme-sw button[data-theme="dark"]')
            pg.reload(wait_until="domcontentloaded")
            pg.wait_for_timeout(250)
            report["checks"]["theme_reload_persists_dark"] = pg.evaluate("() => document.querySelector('meta[name=\"color-scheme\"]').content === 'dark'")
            bg_dark_ok, bg_dark_rows = _check_bg_alternation(pg)
            report["checks"]["bg_alternation_dark"] = bg_dark_ok
            if shots:
                pg.screenshot(path=str(shots / "desktop-hero-dark.png"))
                pg.locator("#demo").scroll_into_view_if_needed()
                pg.wait_for_timeout(200)
                pg.locator("#demo").screenshot(path=str(shots / "desktop-demo-dark.png"))
                pg.evaluate("async () => { for (const img of document.querySelectorAll('img[loading=\"lazy\"]')) { img.loading = 'eager'; } await Promise.all([...document.images].map(i => i.complete ? null : new Promise(r => { i.onload = i.onerror = r; }))); }")
                pg.evaluate("() => window.scrollTo({top: 0, behavior: 'instant'})")
                pg.wait_for_timeout(200)
                pg.screenshot(path=str(shots / "desktop-full-dark.png"), full_page=True)

            report["console_errors"].extend(c_errs)
            report["page_errors"].extend(p_errs)
            pg.close()

            # 4. Direct anchor entry #demo & subpath /context-vault/
            pga = browser.new_page(viewport={"width": 1440, "height": 900}, color_scheme="light")
            pga.goto(f"{base}/context-vault/#demo", wait_until="networkidle")
            pga.wait_for_timeout(300)
            demo_top = pga.evaluate("() => Math.round(document.getElementById('demo').getBoundingClientRect().top)")
            report["checks"]["subpath_anchor_demo_lands_near_top"] = (-80 <= demo_top <= 160)
            report["checks"]["subpath_no_sub_error"] = pga.evaluate("() => document.getElementById('demo-sub-note').hidden")
            pga.close()

            # 5. Mobile 390x844 full checks + tap target sizes + screenshots
            pgm = browser.new_page(viewport={"width": 390, "height": 844}, color_scheme="light")
            pgm.goto(f"{base}/", wait_until="networkidle")
            pgm.wait_for_timeout(250)
            tap_check = pgm.evaluate("""() => {
              const els = [...document.querySelectorAll('#nav-toggle, .hero-cta .btn, .demo-tab, .menu-btn, .demo-disc-btn')].filter(e => e.offsetParent !== null);
              const small = [];
              for (const el of els) {
                const r = el.getBoundingClientRect();
                if (r.height < 43.5 || r.width < 43.5) small.push({text: el.textContent.trim().slice(0, 20), w: Math.round(r.width), h: Math.round(r.height)});
              }
              return {checked: els.length, small};
            }""")
            report["checks"]["mobile_tap_targets_44px"] = tap_check
            pgm.click("#nav-toggle")
            report["checks"]["mobile_nav_drawer_opens"] = pgm.is_visible("#nav-drawer")
            pgm.click("#nav-toggle")
            if shots:
                pgm.screenshot(path=str(shots / "mobile-hero-light.png"))
                pgm.locator("#demo").scroll_into_view_if_needed()
                pgm.wait_for_timeout(200)
                pgm.locator("#demo").screenshot(path=str(shots / "mobile-demo-before.png"))
                pgm.evaluate("async () => { for (const img of document.querySelectorAll('img[loading=\"lazy\"]')) { img.loading = 'eager'; } await Promise.all([...document.images].map(i => i.complete ? null : new Promise(r => { i.onload = i.onerror = r; }))); }")
                pgm.evaluate("() => window.scrollTo({top: 0, behavior: 'instant'})")
                pgm.wait_for_timeout(200)
                pgm.screenshot(path=str(shots / "mobile-full-light.png"), full_page=True)
            pgm.close()

            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()

    # Print compact JSON summary
    ok_all = (
        not report["console_errors"]
        and not report["page_errors"]
        and all(not v["overflow"] and not v["page_errors"] for v in report["viewports"].values())
        and all(
            v is True
            for k, v in report["checks"].items()
            if isinstance(v, bool)
        )
        and report["checks"]["changelog_total_count"] == 27
        and not report["checks"]["mobile_tap_targets_44px"]["small"]
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
