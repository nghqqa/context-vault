#!/usr/bin/env python3
"""控制台弹窗定位与交互回归探针 (CI / RC 验收用)。

在真实 headless Chromium 中验证:
1. 居中弹窗 (#confirm-dlg / #help-dlg / #ev-handoff-dlg / #cont-ho-dlg) 在多视口、
   浅深主题、页面滚动前后、弹窗打开后调整窗口尺寸、短/超长文本与长英文路径下均保持水平/垂直居中
   (正常高度中心偏差 <= 2 CSS px，接近视口高度时长内容内部滚动且确认/取消按钮可见可达)。
2. 非居中覆盖层 (#drawer 右侧抽屉 / #cmdk 上方居中命令面板) 保留有意设计的定位。
3. #confirm-dlg 的 Esc 与背景点击等价于取消，不会触发确认，并尽量恢复焦点。
4. 区别记录 CSS zoom 模拟、deviceScaleFactor 与 viewport 尺寸。

用法: python tools/check_console_dialogs.py
退出码: 0 = 全部通过; 1 = 存在定位或交互回归; 2 = 环境缺 playwright/chromium
"""
from __future__ import annotations

import gc
import json
import shutil
import sys
import tempfile
import threading
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cv  # noqa: E402

VIEWPORTS = [
    (2560, 1440),
    (1920, 1080),
    (1440, 900),
    (1366, 768),
    (1150, 522),
    (1024, 768),
    (768, 900),
    (390, 844),
    (360, 800),
]

CENTER_TOLERANCE_PX = 2.0


def _make_vault(root: Path) -> Path:
    vault = root / "vault"
    (vault / "snapshots").mkdir(parents=True)
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    for i in range(6):
        env = cv.build_envelope({
            "capture": {
                "agent": "codex",
                "source_format": "codex-rollout",
                "completeness": "full",
                "session_ref": f"dlg_sess_{i}",
                "cwd": f"E:\\dialog-probe\\project-{i}",
            },
            "conversation": [
                {"type": "text", "role": "user", "content": f"弹窗回归样本 {i} " + ("内容块" * 20)},
                {"type": "text", "role": "assistant", "content": "收到，已完成检查。"},
            ],
            "stats": cv.zero_stats(),
        })
        env["created_at"] = f"2026-12-0{i + 1}T10:00:00+08:00"
        sid = cv.snapshot_id(env)
        p = vault / "snapshots" / f"{sid}.json"
        p.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
        cv.register_snapshot(conn, env, sid, p)
    conn.commit()
    conn.close()
    return vault


def _measure_dlg(page, selector: str) -> dict:
    return page.evaluate(
        """(sel) => {
          const d = document.querySelector(sel);
          if (!d || !d.open) return {open: false};
          const r = d.getBoundingClientRect();
          const vw = window.innerWidth, vh = window.innerHeight;
          const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
          const okBtn = d.querySelector('#confirm-ok, button[value="ok"]');
          const cancelBtn = d.querySelector('button[value="cancel"]');
          const okRect = okBtn ? okBtn.getBoundingClientRect() : null;
          const cancelRect = cancelBtn ? cancelBtn.getBoundingClientRect() : null;
          const msg = d.querySelector('#confirm-msg');
          return {
            open: true,
            x: r.left, y: r.top, right: r.right, bottom: r.bottom,
            w: r.width, h: r.height, vw, vh,
            dx: cx - vw / 2, dy: cy - vh / 2,
            fitsX: r.left >= -1 && r.right <= vw + 1,
            fitsY: r.top >= -1 && r.bottom <= vh + 1,
            okVisible: okRect ? (okRect.top >= r.top - 1 && okRect.bottom <= Math.min(r.bottom, vh) + 1) : true,
            cancelVisible: cancelRect ? (cancelRect.top >= r.top - 1 && cancelRect.bottom <= Math.min(r.bottom, vh) + 1) : true,
            msgScrollable: msg ? (msg.scrollHeight > msg.clientHeight + 2) : false,
          };
        }""",
        selector,
    )


def _check_center(m: dict, label: str, errors: list[str], require_scroll: bool = False) -> None:
    if not m.get("open"):
        errors.append(f"{label}: dialog not open")
        return
    if not m["fitsX"] or not m["fitsY"]:
        errors.append(f"{label}: overflows viewport ({m['x']:.1f},{m['y']:.1f}..{m['right']:.1f},{m['bottom']:.1f} in {m['vw']}x{m['vh']})")
    if abs(m["dx"]) > CENTER_TOLERANCE_PX or abs(m["dy"]) > CENTER_TOLERANCE_PX:
        errors.append(f"{label}: off-center dx={m['dx']:.2f}px dy={m['dy']:.2f}px (tol={CENTER_TOLERANCE_PX}px)")
    if not m["okVisible"] or not m["cancelVisible"]:
        errors.append(f"{label}: action buttons clipped (okVis={m['okVisible']} cancelVis={m['cancelVisible']})")
    if require_scroll and not m["msgScrollable"]:
        errors.append(f"{label}: expected #confirm-msg to scroll for ultra-long text")


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("缺 playwright: pip install playwright && python -m playwright install chromium")
        return 2

    errors: list[str] = []
    root = Path(tempfile.mkdtemp(prefix="cv_dlg_probe_"))
    try:
        vault = _make_vault(root)
        srv, _ = cv.build_vault_server(vault, 0)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as p:
                try:
                    browser = p.chromium.launch()
                except Exception as exc:
                    print(f"chromium 不可用 ({str(exc)[:120]})")
                    return 2
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
                page = ctx.new_page()
                page.goto(f"http://127.0.0.1:{port}/")
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(300)

                # 1. 多视口居中检测 (#confirm-dlg 短文本 + 超长中文 + 长英文路径)
                long_txt = (
                    "请确认是否继续执行隔离测试操作。\n\n"
                    + "这是一段用于验证超长中文说明文本折行与内部滚动区域的合成内容。" * 25
                    + "\n路径：E:\\very-long-workspace-name\\"
                    + "nested-directory-segment-" * 18
                    + "SKILL.md"
                )
                for w, h in VIEWPORTS:
                    page.set_viewport_size({"width": w, "height": h})
                    page.wait_for_timeout(80)
                    page.evaluate("() => { window.__p = askConfirm('确认同步测试技能？', '确认同步技能？', '确认同步', {tone:'primary'}); }")
                    page.wait_for_timeout(60)
                    _check_center(_measure_dlg(page, "#confirm-dlg"), f"confirm-short@{w}x{h}", errors)
                    page.keyboard.press("Escape")
                    res = page.evaluate("() => window.__p")
                    if res is not False:
                        errors.append(f"confirm-esc@{w}x{h}: expected false, got {res}")

                    page.evaluate("(t) => { window.__p = askConfirm(t, '超长说明与路径验证', '确认', {tone:'danger'}); }", long_txt)
                    page.wait_for_timeout(60)
                    _check_center(_measure_dlg(page, "#confirm-dlg"), f"confirm-long@{w}x{h}", errors, require_scroll=(h <= 900))
                    page.keyboard.press("Escape")
                    page.evaluate("() => window.__p")

                # 2. 浅色 / 深色 + 页面滚动到底部 + 弹窗打开后调整窗口尺寸
                page.set_viewport_size({"width": 1440, "height": 900})
                for theme in ("light", "dark"):
                    page.evaluate("(th) => setTheme(th)", theme)
                    page.evaluate("() => { const c = document.querySelector('.content'); if (c) c.scrollTop = c.scrollHeight; window.scrollTo(0, document.body.scrollHeight); }")
                    page.evaluate("() => { window.__p = askConfirm('滚动与主题检查', '确认操作', '确认', {tone:'primary'}); }")
                    page.wait_for_timeout(80)
                    _check_center(_measure_dlg(page, "#confirm-dlg"), f"confirm-{theme}-scrolled@1440x900", errors)
                    # 打开状态改变视口尺寸，仍应居中
                    page.set_viewport_size({"width": 1024, "height": 640})
                    page.wait_for_timeout(80)
                    _check_center(_measure_dlg(page, "#confirm-dlg"), f"confirm-{theme}-resized@1024x640", errors)
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.keyboard.press("Escape")
                    page.evaluate("() => window.__p")

                # 3. 焦点默认落在取消按钮，点击背景关闭不触发确认，取消后恢复焦点
                page.evaluate("() => setTheme('light')")
                focus_ok = page.evaluate("""async () => {
                  const trig = document.querySelector('#top-sync-btn');
                  trig.focus();
                  const p = askConfirm('点击背景取消检查', '确认测试', '确认执行', {tone:'danger'});
                  const initCancel = document.activeElement && document.activeElement.getAttribute('value') === 'cancel';
                  const dlg = document.querySelector('#confirm-dlg');
                  dlg.dispatchEvent(new MouseEvent('click', {bubbles: true, clientX: 5, clientY: 5}));
                  const ret = await p;
                  const backToTrig = document.activeElement === trig;
                  return {initCancel, ret, backToTrig};
                }""")
                if not focus_ok["initCancel"]:
                    errors.append("confirm-focus: default focus was not on cancel button")
                if focus_ok["ret"] is not False:
                    errors.append(f"confirm-backdrop: expected false, got {focus_ok['ret']}")
                if not focus_ok["backToTrig"]:
                    errors.append("confirm-focus-return: focus did not return to trigger button")

                # 4. 其它居中弹窗 (#help-dlg / #cont-ho-dlg / #ev-handoff-dlg) 与非居中组件 (#cmdk / #drawer)
                for sel, open_js, close_js in [
                    ("#help-dlg", "openHelp()", "closeHelp()"),
                    ("#ev-handoff-dlg", "openEvidenceHandoff()", "closeEvidenceHandoff()"),
                    ("#cont-ho-dlg", "openContHandoff()", "closeContHandoff()"),
                ]:
                    page.evaluate(open_js)
                    page.wait_for_timeout(80)
                    _check_center(_measure_dlg(page, sel), f"{sel}@1440x900", errors)
                    page.evaluate(close_js)

                page.evaluate("openCmdk()")
                page.wait_for_timeout(80)
                cmdk_m = _measure_dlg(page, "#cmdk")
                if not cmdk_m.get("open") or abs(cmdk_m["dx"]) > CENTER_TOLERANCE_PX or cmdk_m["y"] < 40 or cmdk_m["y"] > 180:
                    errors.append(f"cmdk-top-center: unexpected geometry {cmdk_m}")
                page.evaluate("closeCmdk()")

                page.evaluate("openDrawer()")
                page.evaluate("""async () => {
                    const el = document.querySelector('#drawer');
                    if (!el) return;
                    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                    const anims = typeof el.getAnimations === 'function' ? el.getAnimations() : [];
                    await Promise.all(anims.map(a => a.finished.catch(() => {})));
                    await new Promise(r => requestAnimationFrame(r));
                }""")
                page.wait_for_function(
                    "() => { const el = document.querySelector('#drawer'); return el && el.open && Math.abs(el.getBoundingClientRect().right - window.innerWidth) <= 2; }",
                    timeout=3000,
                )
                dr_m = _measure_dlg(page, "#drawer")
                if not dr_m.get("open") or abs(dr_m["right"] - dr_m["vw"]) > 2:
                    errors.append(f"drawer-right-dock: expected right edge == vw, got {dr_m}")
                page.evaluate("closeDrawer()")

                # 5. 高 DPI (deviceScaleFactor=2) 独立上下文验证
                hidpi = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                hp = hidpi.new_page()
                hp.goto(f"http://127.0.0.1:{port}/")
                hp.wait_for_load_state("networkidle")
                hp.evaluate("() => { window.__p = askConfirm('高 DPI 验证', '确认', '确定', {tone:'primary'}); }")
                hp.wait_for_timeout(60)
                _check_center(_measure_dlg(hp, "#confirm-dlg"), "confirm-hidpi-dpr2@1440x900", errors)
                hidpi.close()

                # 6. CSS 模拟等效缩放视口 (125% -> 1152x720, 150% -> 960x600, 200% -> 720x450)
                # 注: 区别于 deviceScaleFactor 与原生浏览器 Ctrl+滚轮缩放
                for pct, vw, vh in [(125, 1152, 720), (150, 960, 600), (200, 720, 450)]:
                    page.set_viewport_size({"width": vw, "height": vh})
                    page.evaluate("() => { window.__p = askConfirm('缩放等效视口验证', '确认', '确定', {tone:'primary'}); }")
                    page.wait_for_timeout(60)
                    _check_center(_measure_dlg(page, "#confirm-dlg"), f"confirm-zoom{pct}-equiv@{vw}x{vh}", errors)
                    page.keyboard.press("Escape")
                    page.evaluate("() => window.__p")

                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()
            gc.collect()
            shutil.rmtree(root, ignore_errors=True)
    except Exception as exc:
        print(f"弹窗探针异常: {str(exc)[:200]}")
        return 2

    if errors:
        print(f"DIALOG_PROBE_FAIL ({len(errors)}):")
        for e in errors:
            print("  -", e)
        return 1
    print(f"DIALOG_PROBE_OK: {len(VIEWPORTS)} viewports x short/long + light/dark/scrolled/resized + focus/backdrop + #help-dlg/#ev-handoff-dlg/#cont-ho-dlg/#cmdk/#drawer + DPR=2 + 125/150/200% equiv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
