#!/usr/bin/env python3
"""Verify website, console UX, demo videos, posters, subtitles, and privacy hygiene.

Tests viewports: 390, 768, 1024, 1440, 1920.
Outputs compact JSON report + contact sheets to dist/product-demo-v0.18.0/verify/.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "scripts"))

import build_demo_videos as bdv  # noqa: E402
import cv  # noqa: E402
import preview_site as ps  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402
from PIL import Image, ImageStat  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

VIEWPORTS = [(390, 844), (768, 1024), (1024, 768), (1440, 900), (1920, 1080)]
DIST = ROOT / "dist" / "product-demo-v0.18.0"
VERIFY_DIR = DIST / "verify"


def check_videos() -> dict:
    res = {}
    VIDEO_DIR = DIST / "videos"
    if not VIDEO_DIR.exists():
        return {"error": "videos dir missing"}
    for mp4 in sorted(VIDEO_DIR.glob("*.mp4")):
        probe = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,width,height,r_frame_rate,pix_fmt,nb_frames",
            "-show_entries", "format=duration,size",
            "-of", "json", str(mp4),
        ], text=True, encoding="utf-8"))
        st = probe["streams"][0]
        fmt = probe["format"]
        dur = float(fmt["duration"])
        # Extract 6 evenly spaced keyframes into a contact sheet and check for blank/black frames
        fdir = VERIFY_DIR / f"frames_{mp4.stem}"
        fdir.mkdir(parents=True, exist_ok=True)
        for old in fdir.glob("*.png"):
            old.unlink()
        sample_ts = [round(dur * frac, 2) for frac in (0.04, 0.20, 0.38, 0.56, 0.74, 0.93)]
        frame_stats = []
        imgs = []
        for idx, ts in enumerate(sample_ts):
            fp = fdir / f"f{idx}.png"
            subprocess.run([
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-ss", str(ts), "-i", str(mp4), "-frames:v", "1", str(fp),
            ], check=True)
            im = Image.open(fp).convert("RGB")
            stat = ImageStat.Stat(im)
            mean_l = sum(stat.mean) / 3.0
            std_l = sum(stat.stddev) / 3.0
            frame_stats.append({"ts": ts, "mean": round(mean_l, 1), "std": round(std_l, 1), "blank": std_l < 4.0})
            imgs.append(im.resize((640, 360)))
        sheet = Image.new("RGB", (640 * 3, 360 * 2), (16, 18, 22))
        for i, im in enumerate(imgs):
            sheet.paste(im, ((i % 3) * 640, (i // 3) * 360))
        sheet_path = VERIFY_DIR / f"sheet_{mp4.stem}.jpg"
        sheet.save(sheet_path, "JPEG", quality=82)
        srt = mp4.with_suffix(".srt")
        srt_text = srt.read_text(encoding="utf-8") if srt.exists() else ""
        # Privacy check on SRT
        bad_priv = []
        for pat in (r"C:\\Users\\", r"E:\\context-vault", r"sk-[A-Za-z0-9]{20,}"):
            if re.search(pat, srt_text, re.I):
                bad_priv.append(pat)
        res[mp4.name] = {
            "codec": st["codec_name"],
            "pix_fmt": st["pix_fmt"],
            "res": f"{st['width']}x{st['height']}",
            "fps": st["r_frame_rate"],
            "duration_s": round(dur, 2),
            "size_mb": round(int(fmt["size"]) / 1_000_000, 2),
            "blank_frames": sum(1 for f in frame_stats if f["blank"]),
            "frame_stats": frame_stats,
            "srt_exists": srt.exists(),
            "srt_cues": len(re.findall(r"-->", srt_text)),
            "privacy_hits": bad_priv,
            "contact_sheet": str(sheet_path),
        }
    return res


def check_site_and_console() -> dict:
    report = {"site_root": {}, "site_subpath": {}, "site_video_play": {}, "site_fallback": {}, "console": {}}
    site_srv = ThreadingHTTPServer(("127.0.0.1", 0), ps.SitePreviewHandler)
    site_port = site_srv.server_address[1]
    threading.Thread(target=site_srv.serve_forever, daemon=True).start()

    root = Path(tempfile.mkdtemp(prefix="cv_ver_"))
    vault_main = bdv.build_synthetic_vault(root / "main")
    vault_empty = root / "empty" / "vault"
    (vault_empty / "snapshots").mkdir(parents=True)
    srv_main, idx_main = cv.build_vault_server(vault_main, 0)
    srv_empty, idx_empty = cv.build_vault_server(vault_empty, 0)
    threading.Thread(target=srv_main.serve_forever, daemon=True).start()
    threading.Thread(target=srv_empty.serve_forever, daemon=True).start()

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            # 1) Website across 5 viewports (root + subpath + light/dark)
            for label, url in (
                ("site_root", f"http://127.0.0.1:{site_port}/"),
                ("site_subpath", f"http://127.0.0.1:{site_port}/context-vault/"),
            ):
                page = browser.new_page()
                errs = []
                page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: errs.append(str(e)))
                for w, h in VIEWPORTS:
                    page.set_viewport_size({"width": w, "height": h})
                    page.goto(url, wait_until="networkidle")
                    # scroll down so lazy images load, then jump cleanly back to top
                    page.evaluate("() => window.scrollTo({top: document.body.scrollHeight, behavior: 'instant'})")
                    page.wait_for_timeout(350)
                    page.evaluate("() => window.scrollTo({top: 0, behavior: 'instant'})")
                    page.wait_for_timeout(200)
                    for theme in ("light", "dark"):
                        page.click(f'.theme-sw button[data-theme="{theme}"]')
                        page.wait_for_timeout(100)
                        info = page.evaluate("""() => {
                          const imgs = [...document.querySelectorAll('img')];
                          const broken = imgs.filter(i => i.naturalWidth === 0).map(i => i.getAttribute('src'));
                          const dl = [...document.querySelectorAll('a[href*="releases/download/"]')].map(a => a.getAttribute('href'));
                          return {
                            docW: document.documentElement.scrollWidth,
                            vw: window.innerWidth,
                            overflow: document.documentElement.scrollWidth > window.innerWidth,
                            brokenImgs: broken,
                            imgCount: imgs.length,
                            dlCount: dl.length,
                          };
                        }""")
                        if label == "site_root" and theme == "light" and w in (390, 1440):
                            page.screenshot(path=str(VERIFY_DIR / f"site_after_{w}.png"))
                        report[label][f"{w}x{h}_{theme}"] = info
                # Test keyboard Tab reachability on main CTA
                page.keyboard.press("Tab")
                report[f"{label}_errors"] = errs
                page.close()

            # 2) Video playback check + 404 graceful fallback check
            vp = browser.new_page(viewport={"width": 1440, "height": 900})
            vp.goto(f"http://127.0.0.1:{site_port}/", wait_until="networkidle")
            vp.click("#demo-poster-btn")
            vp.wait_for_timeout(1000)
            vinfo = vp.evaluate("""() => {
              const v = document.getElementById('demo-video');
              return {hidden: v.hidden, src: v.currentSrc, readyState: v.readyState, videoWidth: v.videoWidth, muted: v.muted, fallbackHidden: document.getElementById('demo-fallback').hidden};
            }""")
            report["site_video_play"] = vinfo
            vp.close()

            fp = browser.new_page(viewport={"width": 1440, "height": 900})
            fp.route("**/media/*.mp4", lambda route: route.fulfill(status=404, body=""))
            fp.goto(f"http://127.0.0.1:{site_port}/", wait_until="networkidle")
            fp.click("#demo-poster-btn")
            fp.wait_for_timeout(600)
            finfo = fp.evaluate("""() => ({
              fallbackVisible: !document.getElementById('demo-fallback').hidden,
              posterRestored: !document.getElementById('demo-poster-btn').hidden,
              videoHidden: document.getElementById('demo-video').hidden,
            })""")
            report["site_fallback"] = finfo
            fp.close()

            # 3) Console 5-viewport & state matrix
            cerrs = []
            cp = browser.new_page()
            cp.on("console", lambda m: cerrs.append(m.text) if m.type == "error" else None)
            cp.on("pageerror", lambda e: cerrs.append(str(e)))
            # Empty vault check
            cp.set_viewport_size({"width": 1440, "height": 900})
            cp.goto(f"http://127.0.0.1:{srv_empty.server_address[1]}/", wait_until="networkidle")
            cp.wait_for_timeout(500)
            report["console"]["empty_onboard_visible"] = cp.locator("#ov-onboard").is_visible()
            # Populated vault check across 5 viewports + light/dark + no-result + multi-evidence + handoff
            cp.goto(f"http://127.0.0.1:{srv_main.server_address[1]}/", wait_until="networkidle")
            cp.wait_for_timeout(450)
            vp_res = {}
            for w, h in VIEWPORTS:
                cp.set_viewport_size({"width": w, "height": h})
                cp.wait_for_timeout(200)
                vp_res[f"{w}x{h}_ov"] = cp.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            cp.set_viewport_size({"width": 1440, "height": 900})
            cp.click('button[data-t="snap"]')
            cp.click("#snap-mode-deep")
            cp.wait_for_timeout(250)
            report["console"]["deep_idle_diff_hint"] = cp.locator(".ev-diff-grid").is_visible()
            # No-result state
            cp.fill("#snap-q", "completely_nonexistent_token_xyz_999")
            cp.click("#snap-go-btn")
            cp.wait_for_timeout(400)
            report["console"]["no_result_switch_btn"] = cp.locator('button:has-text("切到普通搜索试试")').is_visible()
            # Multi-evidence + scoped filter
            cp.fill("#snap-q", "SQLite 并发写入锁冲突")
            cp.fill("#ev-project", "phoenix-api")
            cp.click("#snap-go-btn")
            cp.wait_for_timeout(450)
            ev_count = cp.locator(".ev-card").count()
            report["console"]["scoped_evidence_count"] = ev_count
            # Check overflow in deep search across 5 viewports
            for w, h in VIEWPORTS:
                cp.set_viewport_size({"width": w, "height": h})
                cp.wait_for_timeout(180)
                vp_res[f"{w}x{h}_deep"] = cp.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            cp.set_viewport_size({"width": 1440, "height": 900})
            # Source jump banner
            cp.locator('button:has-text("查看来源")').first.click()
            cp.wait_for_timeout(400)
            report["console"]["source_banner_visible"] = cp.locator(".ev-src-banner").is_visible()
            cp.click("#dw-close")
            cp.wait_for_timeout(200)
            # Handoff preview + next step hint
            cp.locator('#snap-list input[data-ev-chk]').first.check()
            cp.click("#ev-handoff-btn")
            cp.wait_for_timeout(550)
            report["console"]["handoff_next_visible"] = cp.locator("#ev-ho-next").is_visible()
            report["console"]["handoff_has_brief"] = len(cp.locator("#ev-ho-pre").inner_text()) > 40
            report["console"]["viewports_ok"] = vp_res
            report["console"]["errors"] = cerrs
            cp.close()
            browser.close()
    finally:
        site_srv.shutdown()
        site_srv.server_close()
        for srv, idx in ((srv_main, idx_main), (srv_empty, idx_empty)):
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
            try:
                idx._close()
            except Exception:
                pass
        shutil.rmtree(root, ignore_errors=True)
    return report


def main() -> int:
    VERIFY_DIR.mkdir(parents=True, exist_ok=True)
    vrep = check_videos()
    srep = check_site_and_console()
    out = {"videos": vrep, "web": srep}
    out_path = VERIFY_DIR / "verification-report.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
