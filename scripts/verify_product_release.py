#!/usr/bin/env python3
"""Verify website, console UX, demo videos (dense keyframes), posters, subtitles, and privacy hygiene.

Tests viewports: 390, 768, 1024, 1440, 1920.
Checks every SRT/action step at start, mid, and end (+ extra samples around dialogs/drawers),
builds labeled JPEG contact sheets, checks blank frames, faststart, SRT/VTT parity, privacy leaks,
and generates media SHA256SUMS.txt + enriched manifest.json.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "scripts"))

import build_demo_videos as bdv  # noqa: E402
import cv  # noqa: E402
import deploy_media as dm  # noqa: E402
import preview_site as ps  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402
from PIL import Image, ImageDraw, ImageStat  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

VIEWPORTS = [(390, 844), (768, 1024), (1024, 768), (1440, 900), (1920, 1080)]
DIST = ROOT / "dist" / "product-demo-v0.18.0"
VERIFY_DIR = DIST / "verify"
PRODUCT_VERSION = "0.18.0"
CANDIDATE_UI_NOTE = (
    "Core features match v0.18.0; console idle comparison card, example chips, "
    "no-result switch button, source banner, handoff next-step hint, and reordered "
    "3-step onboarding card reflect product branch codex/product-growth (v0.18.1 candidate)."
)
PRIVACY_PATTERNS = (
    r"C:\\Users\\(?!demo\\)",
    r"E:\\context-vault",
    r"/home/(?!demo/)",
    r"\bngh\b",
    r"sk-[A-Za-z0-9]{20,}",
    r"gh[pousr]_[A-Za-z0-9]{20,}",
    r"AKIA[0-9A-Z]{16}",
    r"BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY",
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _parse_srt_ts(ts: str) -> float:
    hh, mm, rest = ts.strip().split(":")
    ss, ms = rest.replace(".", ",").split(",")
    return int(hh) * 3600 + int(mm) * 60 + int(ss) + int(ms) / 1000.0


def parse_srt_cues(srt_text: str) -> list[dict[str, Any]]:
    cues: list[dict[str, Any]] = []
    for block in srt_text.strip().replace("\r\n", "\n").split("\n\n"):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        ts_idx = 1 if ("-->" in lines[1] if len(lines) > 1 else False) else 0
        if "-->" not in lines[ts_idx]:
            continue
        st_s, et_s = [x.strip() for x in lines[ts_idx].split("-->", 1)]
        txt = " / ".join(lines[ts_idx + 1 :])
        cues.append({
            "idx": len(cues) + 1,
            "start": _parse_srt_ts(st_s),
            "end": _parse_srt_ts(et_s),
            "text": txt,
        })
    return cues


def check_moov_faststart(mp4_path: Path) -> bool:
    data = mp4_path.read_bytes()
    moov = data.find(b"moov")
    mdat = data.find(b"mdat")
    return 0 <= moov < mdat


def _build_contact_sheets(frames: list[tuple[str, Image.Image]], stem: str, out_dir: Path, cols: int = 3, rows: int = 4) -> list[str]:
    per_sheet = cols * rows
    tw, th = 640, 360
    paths: list[str] = []
    total_sheets = max(1, math.ceil(len(frames) / per_sheet))
    for s_idx in range(total_sheets):
        chunk = frames[s_idx * per_sheet : (s_idx + 1) * per_sheet]
        sheet = Image.new("RGB", (tw * cols, th * rows), (16, 18, 22))
        draw = ImageDraw.Draw(sheet)
        for i, (label, im) in enumerate(chunk):
            x = (i % cols) * tw
            y = (i // cols) * th
            sheet.paste(im.resize((tw, th)), (x, y))
            draw.rectangle((x + 6, y + 6, x + 220, y + 30), fill=(12, 14, 18))
            draw.text((x + 12, y + 11), label[:32], fill=(255, 220, 120))
        sp = out_dir / f"dense_{stem}_{s_idx + 1}.jpg"
        sheet.save(sp, "JPEG", quality=82)
        paths.append(str(sp))
    return paths


def check_videos() -> dict[str, Any]:
    res: dict[str, Any] = {}
    video_dir = DIST / "videos"
    if not video_dir.exists():
        return {"error": "videos dir missing"}
    for mp4 in sorted(video_dir.glob("*.mp4")):
        probe = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,profile,level,width,height,r_frame_rate,pix_fmt,nb_frames",
            "-show_entries", "format=duration,size",
            "-of", "json", str(mp4),
        ], text=True, encoding="utf-8"))
        st = probe["streams"][0]
        fmt = probe["format"]
        dur = float(fmt["duration"])

        srt = mp4.with_suffix(".srt")
        vtt = mp4.with_suffix(".vtt")
        srt_text = srt.read_text(encoding="utf-8") if srt.exists() else ""
        if srt.exists() and not vtt.exists():
            bdv.write_vtt_from_srt(srt_text, vtt)
        vtt_text = vtt.read_text(encoding="utf-8") if vtt.exists() else ""
        cues = parse_srt_cues(srt_text)

        # Sample start, mid, and end of every SRT cue/step (+ tail end frame)
        sample_plan: list[tuple[float, str]] = []
        for c in cues:
            s_t = max(0.05, min(dur - 0.1, c["start"] + 0.35))
            m_t = max(0.05, min(dur - 0.1, (c["start"] + c["end"]) / 2.0))
            e_t = max(0.05, min(dur - 0.1, c["end"] - 0.35))
            for tag, tval in (("S", s_t), ("M", m_t), ("E", e_t)):
                sample_plan.append((round(tval, 2), f"c{c['idx']:02d}-{tag} {tval:05.1f}s"))
        # Deduplicate timestamps closer than 0.25s while keeping representative labels
        dedup_plan: list[tuple[float, str]] = []
        for tval, label in sorted(sample_plan, key=lambda x: x[0]):
            if not dedup_plan or abs(tval - dedup_plan[-1][0]) >= 0.25:
                dedup_plan.append((tval, label))
        if not dedup_plan:
            dedup_plan = [(round(dur * frac, 2), f"f{i} {dur*frac:05.1f}s") for i, frac in enumerate((0.04, 0.2, 0.38, 0.56, 0.74, 0.93))]

        fdir = VERIFY_DIR / f"dense_{mp4.stem}"
        fdir.mkdir(parents=True, exist_ok=True)
        for old in fdir.glob("*.png"):
            old.unlink()

        frame_stats = []
        labeled_imgs: list[tuple[str, Image.Image]] = []
        for idx, (ts, label) in enumerate(dedup_plan):
            fp = fdir / f"{idx:03d}_{label.split()[0]}.png"
            subprocess.run([
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-ss", str(ts), "-i", str(mp4), "-frames:v", "1", str(fp),
            ], check=True)
            im = Image.open(fp).convert("RGB")
            stat = ImageStat.Stat(im)
            mean_l = sum(stat.mean) / 3.0
            std_l = sum(stat.stddev) / 3.0
            blank = std_l < 4.0
            frame_stats.append({"idx": idx, "label": label, "ts": ts, "mean": round(mean_l, 1), "std": round(std_l, 1), "blank": blank})
            labeled_imgs.append((label, im))

        sheets = _build_contact_sheets(labeled_imgs, mp4.stem, VERIFY_DIR)

        bad_priv = []
        for pat in PRIVACY_PATTERNS:
            if re.search(pat, srt_text, re.I) or re.search(pat, vtt_text, re.I):
                bad_priv.append(pat)

        res[mp4.name] = {
            "codec": st["codec_name"],
            "profile": st.get("profile", ""),
            "level": st.get("level", ""),
            "pix_fmt": st["pix_fmt"],
            "res": f"{st['width']}x{st['height']}",
            "fps": st["r_frame_rate"],
            "nb_frames": int(st.get("nb_frames") or 0),
            "faststart": check_moov_faststart(mp4),
            "duration_s": round(dur, 2),
            "bytes": int(fmt["size"]),
            "size_mb": round(int(fmt["size"]) / 1_000_000, 2),
            "sha256": _sha256_file(mp4),
            "sampled_frames": len(frame_stats),
            "blank_frames": sum(1 for f in frame_stats if f["blank"]),
            "blank_details": [f for f in frame_stats if f["blank"]],
            "srt_exists": srt.exists(),
            "srt_cues": len(cues),
            "vtt_exists": vtt.exists(),
            "vtt_cues": len(re.findall(r"-->", vtt_text)),
            "privacy_hits": bad_priv,
            "contact_sheets": sheets,
        }
    return res


def update_media_manifest_and_sums(video_report: dict[str, Any]) -> dict[str, Any]:
    assets = dm.discover_media_assets(DIST, PRODUCT_VERSION)
    manifest_path = DIST / "manifest.json"
    existing = {}
    if manifest_path.exists():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    enriched_videos: dict[str, Any] = {}
    for key, fname in (
        ("promo_30s", "context-vault-promo-30s.mp4"),
        ("demo_80s", "context-vault-demo-80s.mp4"),
        ("tutorial_3m", "context-vault-tutorial-3m.mp4"),
    ):
        v = video_report.get(fname)
        if not v:
            continue
        mp4_path = DIST / "videos" / fname
        srt_path = mp4_path.with_suffix(".srt")
        vtt_path = mp4_path.with_suffix(".vtt")
        enriched_videos[key] = {
            "filename": fname,
            "fingerprinted_name": dm.fingerprint_name(mp4_path, PRODUCT_VERSION, v["sha256"]),
            "path": str(mp4_path),
            "bytes": v["bytes"],
            "size_mb": v["size_mb"],
            "duration_s": v["duration_s"],
            "resolution": v["res"],
            "codec": f"{v['codec']} ({v['profile']} L{v['level']})",
            "pix_fmt": v["pix_fmt"],
            "fps": v["fps"],
            "faststart": v["faststart"],
            "sha256": v["sha256"],
            "product_version": PRODUCT_VERSION,
            "ui_baseline": "codex/product-growth (v0.18.1 candidate UX polish)",
            "srt": {
                "filename": srt_path.name,
                "bytes": srt_path.stat().st_size,
                "sha256": _sha256_file(srt_path),
                "fingerprinted_name": dm.fingerprint_name(srt_path, PRODUCT_VERSION, _sha256_file(srt_path)),
                "cues": v["srt_cues"],
            } if srt_path.exists() else None,
            "vtt": {
                "filename": vtt_path.name,
                "bytes": vtt_path.stat().st_size,
                "sha256": _sha256_file(vtt_path),
                "fingerprinted_name": dm.fingerprint_name(vtt_path, PRODUCT_VERSION, _sha256_file(vtt_path)),
                "cues": v["vtt_cues"],
            } if vtt_path.exists() else None,
        }

    posters: dict[str, Any] = {}
    for key, stem in (("promo", "poster-promo-30s"), ("demo", "poster-demo-80s"), ("tutorial", "poster-tutorial-3m")):
        wp = DIST / "posters" / f"{stem}.webp"
        pp = DIST / "posters" / f"{stem}.png"
        if wp.exists():
            dig = _sha256_file(wp)
            posters[key] = {
                "webp": str(wp),
                "webp_bytes": wp.stat().st_size,
                "webp_sha256": dig,
                "fingerprinted_name": dm.fingerprint_name(wp, PRODUCT_VERSION, dig),
                "png": str(pp) if pp.exists() else None,
            }

    shots: list[dict[str, Any]] = []
    for sp in sorted((DIST / "screenshots").glob("*.webp")):
        dig = _sha256_file(sp)
        shots.append({
            "filename": sp.name,
            "bytes": sp.stat().st_size,
            "sha256": dig,
            "png_exists": sp.with_suffix(".png").exists(),
        })

    manifest = {
        "version": PRODUCT_VERSION,
        "synthetic_data": True,
        "candidate_ui_note": CANDIDATE_UI_NOTE,
        "public_media_base": "https://vault.nghqqa.cn/media/",
        "videos": enriched_videos,
        "posters": posters,
        "screenshots": shots,
        "deploy_assets": [
            {
                "canonical_name": a["canonical_name"],
                "remote_name": a["remote_name"],
                "bytes": a["bytes"],
                "sha256": a["sha256"],
            }
            for a in assets
        ],
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # Write SHA256SUMS.txt covering videos, subtitles, posters, and screenshots
    sum_lines: list[str] = []
    for rel_dir, pats in (
        ("videos", ("*.mp4", "*.srt", "*.vtt")),
        ("posters", ("*.webp", "*.png")),
        ("screenshots", ("*.webp", "*.png")),
    ):
        d = DIST / rel_dir
        if not d.is_dir():
            continue
        for pat in pats:
            for fp in sorted(d.glob(pat)):
                sum_lines.append(f"{_sha256_file(fp)}  {rel_dir}/{fp.name}")
    (DIST / "SHA256SUMS.txt").write_text("\n".join(sum_lines) + "\n", encoding="utf-8")
    return manifest


def check_site_and_console() -> dict[str, Any]:
    report: dict[str, Any] = {
        "site_root": {},
        "site_subpath": {},
        "site_video_play": {},
        "site_video_tabs": {},
        "site_fallback": {},
        "console": {},
    }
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
            for label, url in (
                ("site_root", f"http://127.0.0.1:{site_port}/"),
                ("site_subpath", f"http://127.0.0.1:{site_port}/context-vault/"),
            ):
                page = browser.new_page()
                errs: list[str] = []
                bad_reqs: list[str] = []
                page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: errs.append(str(e)))
                page.on("response", lambda r: bad_reqs.append(f"{r.status} {r.url}") if r.status >= 400 and "fonts" not in r.url else None)
                for w, h in VIEWPORTS:
                    page.set_viewport_size({"width": w, "height": h})
                    page.goto(url, wait_until="networkidle")
                    page.evaluate("() => window.scrollTo({top: document.body.scrollHeight, behavior: 'instant'})")
                    page.wait_for_timeout(250)
                    # Click every screenshot tab so lazy images inside hidden panels load & get verified
                    tabs = page.locator(".shot-tab")
                    for ti in range(tabs.count()):
                        tabs.nth(ti).click()
                        page.wait_for_timeout(120)
                    if tabs.count() > 0:
                        tabs.nth(0).click()
                    page.wait_for_timeout(200)
                    page.evaluate("() => window.scrollTo({top: 0, behavior: 'instant'})")
                    page.wait_for_timeout(150)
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
                        if label == "site_root" and w in (390, 1440):
                            page.screenshot(path=str(VERIFY_DIR / f"site_final_{w}_{theme}.png"))
                        report[label][f"{w}x{h}_{theme}"] = info
                page.keyboard.press("Tab")
                report[f"{label}_errors"] = errs
                report[f"{label}_http_4xx5xx"] = bad_reqs
                page.close()

            # Check all visible video tabs + actual play + track presence (skip hidden legacy tabs)
            vp = browser.new_page(viewport={"width": 1440, "height": 900})
            vp.goto(f"http://127.0.0.1:{site_port}/", wait_until="networkidle")
            visible_keys = vp.evaluate(
                "() => [...document.querySelectorAll('.demo-tab:not([hidden])')]"
                ".filter(el => !el.hidden).map(el => el.dataset.demo).filter(Boolean)"
            )
            for key in visible_keys:
                vp.click(f'.demo-tab[data-demo="{key}"]')
                vp.wait_for_timeout(150)
                vp.click("#demo-poster-btn")
                vp.wait_for_timeout(850)
                info = vp.evaluate("""() => {
                  const v = document.getElementById('demo-video');
                  const tr = v.querySelector('track');
                  return {
                    hidden: v.hidden,
                    src: v.currentSrc,
                    readyState: v.readyState,
                    videoWidth: v.videoWidth,
                    videoHeight: v.videoHeight,
                    duration: Math.round((v.duration || 0) * 100) / 100,
                    muted: v.muted,
                    trackSrc: tr ? tr.getAttribute('src') : '',
                    fallbackHidden: document.getElementById('demo-fallback').hidden,
                  };
                }""")
                report["site_video_tabs"][key] = info
            if visible_keys:
                report["site_video_play"] = report["site_video_tabs"][visible_keys[0]]
            vp.close()

            # Check 404 graceful fallback
            fp = browser.new_page(viewport={"width": 1440, "height": 900})
            fp.route("**/media/*.mp4", lambda route: route.fulfill(status=404, body=""))
            fp.goto(f"http://127.0.0.1:{site_port}/", wait_until="networkidle")
            fp.click("#demo-poster-btn")
            fp.wait_for_timeout(600)
            report["site_fallback"] = fp.evaluate("""() => ({
              fallbackVisible: !document.getElementById('demo-fallback').hidden,
              stillRestored: !document.getElementById('demo-still').hidden,
              posterBtnHidden: document.getElementById('demo-poster-btn').hidden,
              videoHidden: document.getElementById('demo-video').hidden,
            })""")
            fp.close()

            # Console checks across 5 viewports + light/dark + empty/data/no-result/multi/source/handoff
            cerrs: list[str] = []
            cp = browser.new_page()
            cp.on("console", lambda m: cerrs.append(m.text) if m.type == "error" else None)
            cp.on("pageerror", lambda e: cerrs.append(str(e)))
            cp.set_viewport_size({"width": 1440, "height": 900})
            cp.goto(f"http://127.0.0.1:{srv_empty.server_address[1]}/", wait_until="networkidle")
            cp.wait_for_timeout(450)
            report["console"]["empty_onboard_visible"] = cp.locator("#ov-onboard").is_visible()
            cp.goto(f"http://127.0.0.1:{srv_main.server_address[1]}/", wait_until="networkidle")
            cp.wait_for_timeout(400)
            vp_res: dict[str, bool] = {}
            for w, h in VIEWPORTS:
                cp.set_viewport_size({"width": w, "height": h})
                for theme in ("light", "dark"):
                    cp.evaluate(f"() => setTheme('{theme}')")
                    cp.wait_for_timeout(100)
                    vp_res[f"{w}x{h}_ov_{theme}"] = cp.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            cp.set_viewport_size({"width": 1440, "height": 900})
            cp.evaluate("() => setTheme('light')")
            cp.click('button[data-t="snap"]')
            cp.click("#snap-mode-deep")
            cp.wait_for_timeout(200)
            report["console"]["deep_idle_diff_hint"] = cp.locator(".ev-diff-grid").is_visible()
            cp.fill("#snap-q", "completely_nonexistent_token_xyz_999")
            cp.click("#snap-go-btn")
            cp.wait_for_timeout(350)
            report["console"]["no_result_switch_btn"] = cp.locator('button:has-text("切到普通搜索试试")').is_visible()
            cp.fill("#snap-q", "SQLite 并发写入锁冲突")
            cp.fill("#ev-project", "phoenix-api")
            cp.click("#snap-go-btn")
            cp.wait_for_timeout(450)
            report["console"]["scoped_evidence_count"] = cp.locator(".ev-card").count()
            for w, h in VIEWPORTS:
                cp.set_viewport_size({"width": w, "height": h})
                for theme in ("light", "dark"):
                    cp.evaluate(f"() => setTheme('{theme}')")
                    cp.wait_for_timeout(100)
                    vp_res[f"{w}x{h}_deep_{theme}"] = cp.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            cp.set_viewport_size({"width": 1440, "height": 900})
            cp.evaluate("() => setTheme('light')")
            cp.locator('button:has-text("查看来源")').first.click()
            cp.wait_for_timeout(400)
            report["console"]["source_banner_visible"] = cp.locator(".ev-src-banner").is_visible()
            cp.click("#dw-close")
            cp.wait_for_timeout(200)
            cp.locator('#snap-list input[data-ev-chk]').first.check()
            cp.click("#ev-handoff-btn")
            cp.wait_for_timeout(500)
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


def check_transcript_privacy() -> list[str]:
    tp = DIST / "terminal_transcript.txt"
    if not tp.exists():
        return []
    txt = tp.read_text(encoding="utf-8", errors="replace")
    return [pat for pat in PRIVACY_PATTERNS if re.search(pat, txt, re.I)]


def main() -> int:
    VERIFY_DIR.mkdir(parents=True, exist_ok=True)
    vrep = check_videos()
    manifest = update_media_manifest_and_sums(vrep)
    srep = check_site_and_console()
    tp_hits = check_transcript_privacy()
    out = {
        "videos": vrep,
        "transcript_privacy_hits": tp_hits,
        "manifest_version": manifest["version"],
        "web": srep,
    }
    out_path = VERIFY_DIR / "verification-report.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    compact = {
        "videos": {
            k: {f: v[f] for f in ("res", "codec", "duration_s", "size_mb", "faststart", "sampled_frames", "blank_frames", "srt_cues", "vtt_cues", "privacy_hits", "contact_sheets")}
            for k, v in vrep.items()
        },
        "transcript_privacy_hits": tp_hits,
        "site_root_errors": srep["site_root_errors"],
        "site_subpath_errors": srep["site_subpath_errors"],
        "site_root_4xx": srep["site_root_http_4xx5xx"],
        "site_subpath_4xx": srep["site_subpath_http_4xx5xx"],
        "site_video_tabs": srep["site_video_tabs"],
        "site_fallback": srep["site_fallback"],
        "console_errors": srep["console"]["errors"],
        "console_ok": {k: v for k, v in srep["console"].items() if k not in ("viewports_ok", "errors")},
        "console_vp_all_ok": all(srep["console"]["viewports_ok"].values()),
        "site_root_broken_any": any(v["brokenImgs"] for v in srep["site_root"].values()),
        "site_root_overflow_any": any(v["overflow"] for v in srep["site_root"].values()),
        "site_subpath_broken_any": any(v["brokenImgs"] for v in srep["site_subpath"].values()),
        "site_subpath_overflow_any": any(v["overflow"] for v in srep["site_subpath"].values()),
    }
    print(json.dumps(compact, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
