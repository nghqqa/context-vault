"""官网 2.0 正式视频接入、媒体可用性矩阵、字幕/资源菜单、无误报防卫与 sync_site media/ 安全的真实浏览器回归测试。"""
from __future__ import annotations

import importlib.util
import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = ROOT / "docs" / "site"
MEDIA_DIR = SITE_DIR / "media"


def _serve_site():
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import preview_site as ps

    srv = ThreadingHTTPServer(("127.0.0.1", 0), ps.SitePreviewHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


def _run_matrix_page(playwright, port: int, *, hostname_override: bool, demos_override: dict | None, subpath: str = "/") -> tuple[dict, list[str]]:
    browser = playwright.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    media_reqs: list[str] = []

    def _on_req(req):
        url = req.url.lower()
        if any(ext in url for ext in (".mp4", ".vtt", ".srt")):
            media_reqs.append(req.url)

    page.on("request", _on_req)
    if demos_override is not None:
        page.add_init_script(f"window.__CV_DEMOS_OVERRIDE = {json.dumps(demos_override, ensure_ascii=False)};")

    url = f"http://127.0.0.1:{port}{subpath}"
    if hostname_override:
        html_bytes = (SITE_DIR / "index.html").read_bytes()
        page.route("https://vault.test/", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=html_bytes))
        page.route("https://vault.test/*.webp", lambda r: r.fulfill(status=200, content_type="image/webp", body=(SITE_DIR / Path(r.request.url).name).read_bytes() if (SITE_DIR / Path(r.request.url).name).is_file() else b""))
        page.route("https://vault.test/media/*.webp", lambda r: r.fulfill(status=200, content_type="image/webp", body=(MEDIA_DIR / Path(r.request.url).name).read_bytes() if (MEDIA_DIR / Path(r.request.url).name).is_file() else b""))
        page.route(
            "https://vault.test/assets/*",
            lambda r: r.fulfill(
                status=200,
                content_type="text/css; charset=utf-8" if r.request.url.endswith(".css") else "application/javascript; charset=utf-8",
                body=(SITE_DIR / "assets" / Path(r.request.url).name).read_bytes() if (SITE_DIR / "assets" / Path(r.request.url).name).is_file() else b"",
            ),
        )
        url = "https://vault.test/"

    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(300)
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
      menusHidden: document.getElementById('demo-menus').hidden,
      posterSrc: document.getElementById('demo-poster-img').getAttribute('src') || '',
      moreMenuHidden: document.getElementById('demo-more-menu').hidden,
      subMenuHidden: document.getElementById('demo-sub-menu').hidden,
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
        "label": "播放",
        "spec": "spec",
    }


def test_site_media_availability_matrix():
    pw_mod = pytest.importorskip("playwright.sync_api")
    srv = _serve_site()
    port = srv.server_address[1]
    try:
        with pw_mod.sync_playwright() as p:
            # 1) 生产默认: 已正式托管 brandFilm 与 quickLook，首屏零视频/字幕请求、无字幕报错、下载菜单默认收起
            s1, r1 = _run_matrix_page(p, port, hostname_override=True, demos_override=None)
            assert s1["posterBtnHidden"] is False
            assert s1["videoHidden"] is True
            assert s1["stillHidden"] is True
            assert s1["visibleTabs"] == ["brandFilm", "quickLook"]
            assert s1["activeTab"] == "brandFilm"
            assert s1["posterSrc"].startswith("media/poster-brand-film.")
            assert s1["linksHidden"] is False
            assert s1["menusHidden"] is False
            assert s1["moreMenuHidden"] is True
            assert s1["subMenuHidden"] is True
            assert s1["subNoteHidden"] is True
            assert r1 == []

            # 2) 模拟全未托管场景 -> 保留原有零播放按钮、静态截图降级能力、隐藏菜单
            d_none = {k: _slot(k in ("demo80", "promo30", "tut3m"), False) for k in ("brandFilm", "quickLook", "demo80", "promo30", "tut3m")}
            s_none, r_none = _run_matrix_page(p, port, hostname_override=True, demos_override=d_none)
            assert s_none["posterBtnHidden"] is True
            assert s_none["videoHidden"] is True
            assert s_none["stillHidden"] is False
            assert s_none["linksHidden"] is True
            assert s_none["menusHidden"] is True
            assert r_none == []

            # 3) 仅品牌片可用
            d2 = {k: _slot(False, False) for k in ("brandFilm", "quickLook", "demo80", "promo30", "tut3m")}
            d2["brandFilm"] = _slot(True, True, "media/brand.mp4", "media/brand.vtt")
            s2, r2 = _run_matrix_page(p, port, hostname_override=True, demos_override=d2)
            assert s2["posterBtnHidden"] is False
            assert s2["stillHidden"] is True
            assert s2["visibleTabs"] == ["brandFilm"]
            assert s2["tabsWrapHidden"] is True
            assert r2 == []

            # 4) 部分视频未托管 -> 仅展示已托管 tab，无无效播放按钮
            d4 = {k: _slot(True, False) for k in ("brandFilm", "quickLook", "demo80", "promo30", "tut3m")}
            d4["demo80"] = _slot(True, True, "media/demo80.mp4")
            d4["promo30"] = _slot(True, True, "media/promo30.mp4")
            s4, r4 = _run_matrix_page(p, port, hostname_override=True, demos_override=d4)
            assert s4["visibleTabs"] == ["demo80", "promo30"]
            assert r4 == []

            # 5) 全部 5 角色可用
            d5 = {k: _slot(True, True, f"media/{k}.mp4") for k in ("brandFilm", "quickLook", "demo80", "promo30", "tut3m")}
            s5, r5 = _run_matrix_page(p, port, hostname_override=True, demos_override=d5)
            assert len(s5["visibleTabs"]) == 5
            assert s5["activeTab"] == "brandFilm"
            assert r5 == []

            # 6) 真实播放 + 子路径 /context-vault/ + 字幕下拉菜单 + 切至 15s 不误报字幕失败 + 404/VTT 降级
            browser = p.chromium.launch()
            pg = browser.new_page(viewport={"width": 1440, "height": 900})
            errs: list[str] = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/context-vault/", wait_until="domcontentloaded")
            pg.wait_for_timeout(200)
            assert pg.evaluate("() => document.getElementById('demo-sub-note').hidden") is True

            # 点击播放 52s 主片
            pg.click("#demo-poster-btn")
            pg.wait_for_function("() => document.getElementById('demo-video').readyState >= 2", timeout=8000)
            info = pg.evaluate("""async () => {
              const v = document.getElementById('demo-video');
              const t0 = v.currentTime;
              await new Promise(r => setTimeout(r, 450));
              const t1 = v.currentTime;
              v.currentTime = 12.0;
              await new Promise(r => setTimeout(r, 250));
              const tSeek = v.currentTime;
              v.pause();
              const tracks = [...v.textTracks].map(t => ({lang: t.language, mode: t.mode, cues: t.cues ? t.cues.length : 0}));
              return {w: v.videoWidth, h: v.videoHeight, dur: v.duration, t0, t1, tSeek, paused: v.paused, muted: v.muted, tracks};
            }""")
            assert info["w"] == 1920 and info["h"] == 1080
            assert 51.0 <= info["dur"] <= 53.0
            assert info["t1"] > info["t0"]
            assert info["tSeek"] >= 11.0
            assert info["paused"] is True
            assert info["muted"] is False
            assert any(t["lang"] == "zh-CN" and t["cues"] >= 8 for t in info["tracks"])

            # 使用字幕下拉菜单切换 EN / 关闭 / 中文
            pg.click("#demo-sub-trigger")
            assert pg.is_visible("#demo-sub-menu")
            pg.click('#demo-sub-menu [data-sub-lang="en"]')
            pg.wait_for_timeout(350)
            sub_en = pg.evaluate("() => [...document.getElementById('demo-video').textTracks].map(t => ({lang: t.language, mode: t.mode}))")
            assert any(t["lang"] == "en" and t["mode"] == "showing" for t in sub_en)
            assert pg.is_hidden("#demo-sub-menu")

            pg.click("#demo-sub-trigger")
            pg.click('#demo-sub-menu [data-sub-lang="off"]')
            sub_off = pg.evaluate("() => [...document.getElementById('demo-video').textTracks].every(t => t.mode === 'disabled')")
            assert sub_off is True

            # Escape 关闭菜单并返回焦点
            pg.click("#demo-more-trigger")
            assert pg.is_visible("#demo-more-menu")
            pg.keyboard.press("Escape")
            assert pg.is_hidden("#demo-more-menu")
            assert pg.evaluate("() => document.activeElement && document.activeElement.id") == "demo-more-trigger"

            # 切换至 15 秒速览（播放前）-> 绝对不能误报“字幕加载失败”！且隐藏不存在的 EN SRT
            pg.click('.demo-tab[data-demo="quickLook"]')
            pg.wait_for_timeout(350)
            ql_pre = pg.evaluate("""() => ({
              subNoteHidden: document.getElementById('demo-sub-note').hidden,
              dlVttHidden: document.getElementById('demo-dl-vtt').hidden,
              dlEnSrtHidden: document.getElementById('demo-dl-en-srt').hidden,
              posterSrc: document.getElementById('demo-poster-img').getAttribute('src') || '',
            })""")
            assert ql_pre["subNoteHidden"] is True
            assert ql_pre["dlVttHidden"] is False
            assert ql_pre["dlEnSrtHidden"] is True
            assert ql_pre["posterSrc"].startswith("media/poster-quick-look.")

            # 播放 15 秒速览
            pg.click("#demo-poster-btn")
            pg.wait_for_function("() => document.getElementById('demo-video').readyState >= 2 && document.getElementById('demo-video').duration < 20", timeout=8000)
            ql_dur = pg.evaluate("() => document.getElementById('demo-video').duration")
            assert 14.0 <= ql_dur <= 16.0
            assert errs == []
            pg.close()

            # 视频 404 -> 平滑降级回截图预览与提示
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
            pg6.close()

            # 字幕 VTT 404（仅在真实点击播放请求当前字幕时触发）-> 视频仍可播放，显示非阻塞字幕提示
            pg7 = browser.new_page(viewport={"width": 1440, "height": 900})
            pg7.route("**/media/*.vtt", lambda rt: rt.fulfill(status=404, body=""))
            pg7.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
            pg7.wait_for_timeout(200)
            # 未播放前不得报错
            assert pg7.evaluate("() => document.getElementById('demo-sub-note').hidden") is True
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


def test_sync_site_discovers_media_and_orders_entry_last(tmp_path):
    spec = importlib.util.spec_from_file_location("_sync_media_test", ROOT / "desktop" / "sync_site.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)

    site = tmp_path / "site"
    media = site / "media"
    media.mkdir(parents=True)
    entry = site / "index.html"
    entry.write_text("<html>ok</html>", encoding="utf-8")
    (site / "robots.txt").write_text("User-agent: *", encoding="utf-8")
    (media / "brand.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
    (media / "brand.zh.vtt").write_text("WEBVTT\n\n", encoding="utf-8")
    (media / "ignore.exe").write_bytes(b"nope")

    files = mod._discover_site_files(entry)
    rels = [f.relative_to(site).as_posix() for f in files]
    assert rels[-1] == "index.html"
    assert "media/brand.mp4" in rels
    assert "media/brand.zh.vtt" in rels
    assert "media/ignore.exe" not in rels
