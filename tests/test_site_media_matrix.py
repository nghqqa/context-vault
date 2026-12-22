"""官网未托管视频交互与 7 种媒体可用性矩阵的真实浏览器回归测试。"""
from __future__ import annotations

import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = ROOT / "docs" / "site"
MEDIA_VID_DIR = ROOT / "dist" / "product-demo-v0.18.0" / "videos"


def _serve_site():
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import preview_site as ps

    srv = ThreadingHTTPServer(("127.0.0.1", 0), ps.SitePreviewHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


def _run_matrix_page(playwright, port: int, *, hostname_override: bool, demos_override: dict | None, route_fn=None) -> tuple[dict, list[str]]:
    browser = playwright.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    media_reqs: list[str] = []

    def _on_req(req):
        url = req.url.lower()
        if any(ext in url for ext in (".mp4", ".vtt", ".srt")):
            media_reqs.append(req.url)

    page.on("request", _on_req)
    if route_fn is not None:
        route_fn(page)

    if demos_override is not None:
        page.add_init_script(f"window.__CV_DEMOS_OVERRIDE = {json.dumps(demos_override, ensure_ascii=False)};")

    url = f"http://127.0.0.1:{port}/"
    if hostname_override:
        html_bytes = (SITE_DIR / "index.html").read_bytes()
        page.route("https://vault.test/", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=html_bytes))
        page.route("https://vault.test/*.webp", lambda r: r.fulfill(status=200, content_type="image/webp", body=(SITE_DIR / Path(r.request.url).name).read_bytes() if (SITE_DIR / Path(r.request.url).name).is_file() else b""))
        url = "https://vault.test/"

    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(250)
    state = page.evaluate("""() => ({
      posterBtnHidden: document.getElementById('demo-poster-btn').hidden,
      videoHidden: document.getElementById('demo-video').hidden,
      stillHidden: document.getElementById('demo-still').hidden,
      fallbackHidden: document.getElementById('demo-fallback').hidden,
      tabsWrapHidden: document.querySelector('.demo-tabs').hidden,
      visibleTabs: [...document.querySelectorAll('.demo-tab')].filter(t => !t.hidden).map(t => t.dataset.demo),
      activeTab: (document.querySelector('.demo-tab[aria-selected="true"]') || {}).dataset?.demo || '',
      subNoteHidden: document.getElementById('demo-sub-note').hidden,
      linksHidden: document.getElementById('demo-links').hidden,
    })""")
    browser.close()
    return state, media_reqs


def _slot(enabled: bool, hosted: bool, mp4: str = "", vtt: str = "", srt: str = "") -> dict:
    return {
        "enabled": enabled,
        "hosted": hosted,
        "role": "test",
        "localMp4": mp4,
        "localVtt": vtt,
        "localSrt": srt,
        "remoteMp4": mp4,
        "remoteVtt": vtt,
        "remoteSrt": srt,
        "poster": "poster-demo-80s.webp",
        "fallbackImg": "demo-evidence-expanded.webp",
        "fallbackShot": "ev-exp",
        "duration": "1:00",
        "label": "▶ 播放",
        "desc": "desc",
        "spec": "spec",
    }


def test_site_media_availability_matrix():
    pw_mod = pytest.importorskip("playwright.sync_api")
    srv = _serve_site()
    port = srv.server_address[1]
    try:
        with pw_mod.sync_playwright() as p:
            # 1) 生产默认: 无视频可用 -> 0 播放按钮, 静态截图可见, 0 媒体网络请求
            s1, r1 = _run_matrix_page(p, port, hostname_override=True, demos_override=None)
            assert s1["posterBtnHidden"] is True
            assert s1["videoHidden"] is True
            assert s1["stillHidden"] is False
            assert s1["linksHidden"] is True
            assert r1 == []

            # 2) 仅品牌片可用
            d2 = {k: _slot(False, False) for k in ("brandFilm", "quickLook", "demo80", "promo30", "tut3m")}
            d2["brandFilm"] = _slot(True, True, "https://media.test/brand.mp4", "https://media.test/brand.vtt")
            s2, r2 = _run_matrix_page(p, port, hostname_override=True, demos_override=d2)
            assert s2["posterBtnHidden"] is False
            assert s2["stillHidden"] is True
            assert s2["visibleTabs"] == ["brandFilm"]
            assert s2["tabsWrapHidden"] is True
            assert r2 == []

            # 3) 仅技术演示可用
            d3 = {k: _slot(False, False) for k in ("brandFilm", "quickLook", "demo80", "promo30", "tut3m")}
            d3["demo80"] = _slot(True, True, "https://media.test/demo80.mp4")
            s3, r3 = _run_matrix_page(p, port, hostname_override=True, demos_override=d3)
            assert s3["posterBtnHidden"] is False
            assert s3["visibleTabs"] == ["demo80"]
            assert r3 == []

            # 4) 部分视频未托管 -> 仅展示已托管 tab，无无效播放按钮
            d4 = {k: _slot(True, False) for k in ("brandFilm", "quickLook", "demo80", "promo30", "tut3m")}
            d4["demo80"] = _slot(True, True, "https://media.test/demo80.mp4")
            d4["promo30"] = _slot(True, True, "https://media.test/promo30.mp4")
            s4, r4 = _run_matrix_page(p, port, hostname_override=True, demos_override=d4)
            assert s4["visibleTabs"] == ["demo80", "promo30"]
            assert s4["posterBtnHidden"] is False
            assert r4 == []

            # 5) 全部 5 角色可用
            d5 = {k: _slot(True, True, f"https://media.test/{k}.mp4") for k in ("brandFilm", "quickLook", "demo80", "promo30", "tut3m")}
            s5, r5 = _run_matrix_page(p, port, hostname_override=True, demos_override=d5)
            assert len(s5["visibleTabs"]) == 5
            assert s5["tabsWrapHidden"] is False
            assert s5["activeTab"] == "brandFilm"
            assert r5 == []

            # 6) 视频 404 -> 平滑降级回截图预览与提示
            browser = p.chromium.launch()
            pg6 = browser.new_page(viewport={"width": 1440, "height": 900})
            pg6.route("**/media/*.mp4", lambda rt: rt.fulfill(status=404, body=""))
            pg6.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
            pg6.click("#demo-poster-btn")
            pg6.wait_for_timeout(500)
            st6 = pg6.evaluate("""() => ({
              fallbackHidden: document.getElementById('demo-fallback').hidden,
              stillHidden: document.getElementById('demo-still').hidden,
              posterBtnHidden: document.getElementById('demo-poster-btn').hidden,
              videoHidden: document.getElementById('demo-video').hidden,
            })""")
            assert st6 == {"fallbackHidden": False, "stillHidden": False, "posterBtnHidden": True, "videoHidden": True}

            # 7) 字幕 VTT 404 -> 视频仍可加载，显示非阻塞字幕提示
            if (MEDIA_VID_DIR / "context-vault-demo-80s.mp4").is_file():
                pg7 = browser.new_page(viewport={"width": 1440, "height": 900})
                pg7.route("**/media/*.vtt", lambda rt: rt.fulfill(status=404, body=""))
                pg7.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
                pg7.click("#demo-poster-btn")
                pg7.wait_for_timeout(900)
                st7 = pg7.evaluate("""() => ({
                  videoHidden: document.getElementById('demo-video').hidden,
                  readyState: document.getElementById('demo-video').readyState,
                  subNoteHidden: document.getElementById('demo-sub-note').hidden,
                  dlVttHidden: document.getElementById('demo-dl-vtt').hidden,
                })""")
                assert st7["videoHidden"] is False
                assert st7["readyState"] >= 2
                assert st7["subNoteHidden"] is False
                assert st7["dlVttHidden"] is True
            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()
