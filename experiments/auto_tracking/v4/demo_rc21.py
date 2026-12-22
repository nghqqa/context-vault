"""Context Vault v0.20.0 RC2.1 — 隔离正式体验环境 (100% 合成数据，不触碰生产 Vault).

修复 RC2 demo_rc2.py 的搜索 503 缺陷：正确复用正式异步索引生命周期 (load_index + warm_async + 退出清理)。
额外提供仅存在于本演示脚本中的无命令行体验控制面板 (/__demo__), 绝不写入 tools/ 或打包产物。

默认端口: 18896 (严格拒绝占用生产端口 8791)。
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(PARENT))

import cv  # noqa: E402
import cv_autotrack as AT  # noqa: E402
import demo_rc2  # noqa: E402  复用 6 个真实感合成项目场景定义

DEFAULT_VAULT = Path(tempfile.gettempdir()) / "cv_v0200_rc21_demo_vault"

_DEMO_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Context Vault v0.20.0 RC2.1 体验控制台向导</title>
<style>
  body{font-family:system-ui,-apple-system,sans-serif;max-width:720px;margin:32px auto;padding:0 16px;background:#f7f7f8;color:#111}
  .card{background:#fff;border:1px solid #e2e4e8;border-radius:10px;padding:18px 20px;margin-bottom:14px}
  button{background:#111;color:#fff;border:none;border-radius:6px;padding:9px 14px;cursor:pointer;margin-right:8px;margin-top:6px}
  button.sec{background:#e9ebef;color:#111}
  a.btn{display:inline-block;background:#e1251b;color:#fff;text-decoration:none;border-radius:6px;padding:9px 14px;font-weight:600}
  pre{background:#181a1f;color:#e5e7eb;padding:10px 12px;border-radius:6px;overflow:auto;font-size:12px}
  .muted{color:#555;font-size:13px}
</style></head><body>
<h2>Context Vault v0.20.0 RC2.1 隔离体验向导</h2>
<p class="muted">全部数据均为 100% 合成数据，运行在独立临时 Vault，与生产端口 8791 完全隔离。本向导页面仅存在于 <code>experiments/auto_tracking/v4/demo_rc21.py</code>，未进入正式安装包。</p>
<div class="card">
  <h3>1. 打开正式控制台</h3>
  <a class="btn" href="/" target="_blank">打开 Context Vault 控制台</a>
  <p class="muted">可体验：继续工作首页、普通搜索、深度检索、待确认任务、工作时间线、原始依据跳转、纠偏记忆与设置。</p>
</div>
<div class="card">
  <h3>2. 无需命令行的合成操作</h3>
  <button onclick="act('/__demo__/simulate-sync')">模拟新增 AI 聊天同步</button>
  <button class="sec" onclick="act('/__demo__/reset')">重置演示库</button>
  <button class="sec" onclick="act('/healthz', 'GET')">检查索引状态</button>
  <pre id="out">点击上方按钮执行体验操作…</pre>
</div>
<div class="card">
  <h3>3. 建议体验步骤</h3>
  <ol class="muted">
    <li>在控制台搜索框搜索「单实例保护」或「签名校验失败」，确认搜索与深度检索均可真实命中。</li>
    <li>切到「继续工作」，查看自动整理发现的待确认任务与证据冲突。</li>
    <li>点击上方「模拟新增 AI 聊天同步」，刷新控制台即可看到新增验证通过记录及新候选。</li>
  </ol>
</div>
<script>
async function act(url, method='POST'){
  const el=document.getElementById('out');
  el.textContent='执行中…';
  try{
    const opts=method==='POST'?{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}:{};
    const r=await fetch(url, opts);
    el.textContent='HTTP '+r.status+'\\n'+await r.text();
  }catch(e){el.textContent='ERR: '+e}
}
</script></body></html>
"""


def _attach_demo_routes(srv, vault: Path, state: dict) -> None:
    """Wrap RequestHandlerClass strictly inside this demo script to serve /__demo__ without touching tools/."""
    orig_cls = srv.RequestHandlerClass

    class _DemoHandler(orig_cls):
        def do_GET(self):
            if self.path.split("?", 1)[0] == "/__demo__":
                if not self._guard(False):
                    return
                body = _DEMO_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            return super().do_GET()

        def do_POST(self):
            p = self.path.split("?", 1)[0]
            if p in ("/__demo__/simulate-sync", "/__demo__/reset"):
                if not self._guard(True):
                    return
                n = int(self.headers.get("Content-Length", 0) or 0)
                if n > 0:
                    self.rfile.read(n)
            if p == "/__demo__/simulate-sync":
                try:
                    demo_rc2.simulate_sync(vault)
                    idx = state.get("idx")
                    if idx is not None:
                        idx.request_rebuild(0)
                    if hasattr(srv, "clear_cache"):
                        srv.clear_cache()
                    self._json({"ok": True, "action": "simulate-sync", "events": len(AT.list_work_events(vault)["events"])})
                except Exception as exc:
                    self._json({"ok": False, "error": str(exc)}, 500)
                return
            if p == "/__demo__/reset":
                try:
                    demo_rc2.seed_vault(vault)
                    idx = state.get("idx")
                    if idx is not None:
                        idx.request_rebuild(0)
                    if hasattr(srv, "clear_cache"):
                        srv.clear_cache()
                    self._json({"ok": True, "action": "reset", "events": len(AT.list_work_events(vault)["events"])})
                except Exception as exc:
                    self._json({"ok": False, "error": str(exc)}, 500)
                return
            return super().do_POST()

    srv.RequestHandlerClass = _DemoHandler


def _start_index_lifecycle(srv, state: dict) -> threading.Thread:
    stop_ev: threading.Event = state["stop"]

    def _run() -> None:
        started = time.monotonic()

        def _progress(phase: str, done: int, total: int) -> None:
            if stop_ev.is_set():
                raise InterruptedError("demo server stopping")
            state["index_progress"] = (phase, done, total)

        try:
            idx = srv.load_index(_progress)
        except InterruptedError:
            return
        except Exception as exc:
            state["index_progress"] = ("failed", 0, 0)
            state["index_error"] = str(exc)
            print(f"索引加载失败: {exc}\n{traceback.format_exc()}", file=sys.stderr, flush=True)
            return
        if stop_ev.is_set():
            try:
                idx._close()
            except Exception:
                pass
            return
        state["idx"] = idx
        n_snaps = len(idx.meta)
        state["index_progress"] = ("ready", n_snaps, n_snaps)
        print(f"RC2.1 搜索索引就绪: {n_snaps} 快照 / {getattr(idx, 'term_count', 0)} 词项 ({time.monotonic() - started:.2f}s)", flush=True)
        if not stop_ev.is_set() and hasattr(srv, "warm_async"):
            srv.warm_async()

    th = threading.Thread(target=_run, name="rc21-demo-index-init", daemon=True)
    th.start()
    return th


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18896)
    ap.add_argument("--vault", type=Path, default=DEFAULT_VAULT)
    ap.add_argument("--reset", action="store_true")
    args = ap.parse_args()

    if args.port == 8791:
        print("拒绝占用生产端口 8791，请使用独立体验端口（默认 18896）", file=sys.stderr)
        raise SystemExit(2)

    if args.reset or not (args.vault / "vault.db").is_file():
        demo_rc2.seed_vault(args.vault)

    srv, idx0 = cv.build_vault_server(args.vault, port=args.port, defer_index=True, strict_port=True)
    state: dict = {"stop": threading.Event(), "idx": idx0, "index_progress": ("loading", 0, 0)}
    _attach_demo_routes(srv, args.vault, state)
    idx_thread = _start_index_lifecycle(srv, state)
    host, port = srv.server_address[:2]
    print(f"RC2.1 isolated demo ready at http://{host}:{port}/ (guide: http://{host}:{port}/__demo__ , vault={args.vault})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        state["stop"].set()
        try:
            srv.shutdown()
        except Exception:
            pass
        idx_thread.join(timeout=30)
        if not idx_thread.is_alive():
            try:
                srv.server_close()
            except Exception:
                pass
            idx = state.get("idx")
            state["idx"] = None
            if idx is not None:
                try:
                    idx._close()
                except Exception:
                    pass


if __name__ == "__main__":
    main()
