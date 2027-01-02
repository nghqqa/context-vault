"""Context Vault 常驻 HTTP 热索引服务装配与入口 (路由拆分至 cv_server_{assets,migrate,ops})。"""
from __future__ import annotations

import datetime as dt
import gzip
import hmac
import json
import os
import re
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from cv_core import LocalThreadingHTTPServer, cv_mod as _cv, user_agent, vault_identity
from cv_index import VaultIndex, block_text, format_snapshot_messages  # noqa: F401
from cv_ui import load_console_html as _load_console_html  # noqa: F401

from cv_server_common import (  # noqa: F401
    CONSOLE_HTML,
    GZIP_MIN_BYTES,
    MAX_POST_BYTES,
    SERVE_FALLBACK_PORTS,
    _CLIENT_DISCONNECT,
    _RULE_OUT_EXTS,
    _RULE_OUT_NAMES,
    _SID_RE,
    _KeyStub,
    _ServerCache,
    _ServerCtx,
    _db_stamp,
    _ensure_vault_tables_if_missing,
    _file_stamp,
    _make_http_logger,
    _parse_int_arg,
    _sid_ok,
    _validate_rule_out_path,
)
from cv_server_assets import (  # noqa: F401
    GET_ROUTES as _ASSETS_GET_ROUTES,
    POST_ROUTES as _ASSETS_POST_ROUTES,
)
from cv_server_migrate import (  # noqa: F401
    GET_ROUTES as _MIGRATE_GET_ROUTES,
    POST_ROUTES as _MIGRATE_POST_ROUTES,
)
from cv_server_ops import (  # noqa: F401
    GET_ROUTES as _OPS_GET_ROUTES,
    POST_ROUTES as _OPS_POST_ROUTES,
)
from cv_server_continuity import (  # noqa: F401
    GET_ROUTES as _CONT_GET_ROUTES,
    POST_ROUTES as _CONT_POST_ROUTES,
)

GET_ROUTES = {
    **_OPS_GET_ROUTES,
    **_ASSETS_GET_ROUTES,
    **_MIGRATE_GET_ROUTES,
    **_CONT_GET_ROUTES,
}

POST_ROUTES = {
    **_ASSETS_POST_ROUTES,
    **_MIGRATE_POST_ROUTES,
    **_OPS_POST_ROUTES,
    **_CONT_POST_ROUTES,
}


# 索引未发布时在进入处理器前拒绝依赖它的操作，尤其不能先写入再报错。
_INDEX_ROUTES = frozenset({
    "/search", "/context", "/recent", "/handoff",
    "/evidence", "/evidence/search", "/evidence/export", "/handoff/task", "/sync",
    "/fork", "/ops/prune", "/aml/add", "/aml/search",
})


def _make_handler(ctx: _ServerCtx):
    from http.server import BaseHTTPRequestHandler
    from urllib.parse import parse_qs, urlparse

    class H(BaseHTTPRequestHandler):
        # HTTP/1.1 + 全端点 Content-Length = 正确 keep-alive
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def log_request(self, code="-", size="-"):
            line = self.requestline
            try:
                line = urllib.parse.unquote(line)
            except Exception:
                pass
            line = re.sub(r"([?&])token=[^& ]*", r"\1token=***", line, flags=re.IGNORECASE)
            try:
                ctx.http_logger.info(
                    f"{dt.datetime.now().isoformat(timespec='seconds')} "
                    f"{self.client_address[0]} \"{line}\" {code} "
                    f"UA={str(self.headers.get('User-Agent', ''))[:48]}"
                )
            except OSError:
                pass

        def _send(self, body: bytes, ctype: str, code: int = 200, extra_headers: dict | None = None):
            use_gzip = (len(body) >= GZIP_MIN_BYTES
                        and ctype != "application/zip"
                        and "gzip" in (self.headers.get("Accept-Encoding") or "").lower())
            out_body = gzip.compress(body, compresslevel=5) if use_gzip else body
            self.send_response(code)
            nc = getattr(self, "_new_cookie", None)
            if nc:
                self.send_header("Set-Cookie", nc)
                self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", ctype)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            if extra_headers:
                for hk, hv in extra_headers.items():
                    self.send_header(str(hk), str(hv).replace("\r", "").replace("\n", ""))
            if getattr(self, "close_connection", False):
                self.send_header("Connection", "close")
            if use_gzip:
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Content-Length", str(len(out_body)))
            self.end_headers()
            try:
                self.wfile.write(out_body)
            except _CLIENT_DISCONNECT:
                pass

        def _json(self, obj, code: int = 200):
            self._send(json.dumps(obj, ensure_ascii=False).encode("utf-8", "replace"),
                       "application/json; charset=utf-8", code)

        def _guard(self, post: bool) -> bool:
            """本地访问防护: Host/Origin 必须回环 + POST 强制 application/json + 可选 token 校验。"""
            def _reject(msg: str, code: int) -> bool:
                if post:
                    self.close_connection = True
                    try:
                        cl = int(self.headers.get("Content-Length") or 0)
                    except ValueError:
                        cl = 0
                    if 0 < cl <= 65536:
                        prev_to = None
                        try:
                            prev_to = self.connection.gettimeout()
                            self.connection.settimeout(0.5)
                            self.rfile.read(cl)
                        except OSError:
                            pass
                        finally:
                            try:
                                self.connection.settimeout(prev_to)
                            except OSError:
                                pass
                self._json({"error": msg}, code)
                return False

            host = (self.headers.get("Host") or "").strip().lower()
            try:
                hn = (urllib.parse.urlsplit("//" + host).hostname or "").lower() if host else ""
            except ValueError:
                hn = ""
            if hn not in ("127.0.0.1", "localhost", "::1"):
                return _reject(f"forbidden: host '{host}' 不在本地白名单", 403)
            org = self.headers.get("Origin")
            if org:
                try:
                    org_hn = (urlparse(org).hostname or "").lower()
                except ValueError:
                    org_hn = ""
                if org_hn not in ("127.0.0.1", "localhost", "::1"):
                    return _reject(f"forbidden: origin '{org}' 非本地", 403)
            if post:
                ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if ctype != "application/json":
                    return _reject("forbidden: POST 需要 Content-Type: application/json", 403)
            expected_vault = self.headers.get("X-Context-Vault-Id")
            if expected_vault and expected_vault != ctx.vault_id:
                return _reject("所选 Vault 与常驻服务不匹配", 409)
            tok = ctx.token
            if tok:
                header = self.headers.get("X-Vault-Token")
                cookie = ""
                for part in (self.headers.get("Cookie") or "").split(";"):
                    if part.strip().startswith("vault_token="):
                        cookie = part.split("=", 1)[1].strip()
                        break
                qtok = "" if post else parse_qs(urlparse(self.path).query).get("token", [""])[0]
                if not any(cand and hmac.compare_digest(str(cand), str(tok)) for cand in (header, qtok, cookie)):
                    return _reject("unauthorized: 需要 token (?token= 首访, 或 X-Vault-Token 头)", 401)
                if "vault_token=" not in (self.headers.get("Cookie") or "") or (cookie and cookie != tok):
                    self._new_cookie = f"vault_token={tok}; Path=/; HttpOnly; SameSite=Strict"
            return True

        def _index_unavailable(self, path):
            if ctx.idx is not None or path not in _INDEX_ROUTES:
                return False
            phase = ctx.index_progress[0]
            msg = ("搜索索引加载失败，请从托盘重启服务" if phase == "failed"
                   else "正在准备搜索索引，请稍后重试。项目和待办仍可使用。")
            self._json({"error": msg, "index_state": phase}, 503)
            return True

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if not self._guard(False):
                return
            if self._index_unavailable(u.path):
                return
            try:
                fn = GET_ROUTES.get(u.path)
                if fn is not None:
                    return fn(self, ctx, q)
                self._json({
                    "error": "unknown route",
                    "routes": [*GET_ROUTES.keys(), *(f"POST {p}" for p in POST_ROUTES)],
                }, 404)
            except _CLIENT_DISCONNECT:
                pass
            except Exception as e:
                try:
                    ctx.http_logger.error("GET %s 500:\n%s", self.path, traceback.format_exc())
                except Exception:
                    pass
                self._json({"error": str(e)}, 500)

        def do_POST(self):
            u = urlparse(self.path)
            if not self._guard(True):
                return
            try:
                n = int(self.headers.get("Content-Length", 0) or 0)
            except ValueError:
                self.close_connection = True
                return self._json({"error": "invalid Content-Length"}, 400)
            if n < 0:
                self.close_connection = True
                return self._json({"error": "invalid Content-Length"}, 400)
            if n > MAX_POST_BYTES:
                self.close_connection = True
                return self._json({"error": f"payload too large: 上限 {MAX_POST_BYTES // 1048576} MB"}, 413)
            try:
                raw = self.rfile.read(n) if n > 0 else b""
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else {}
                except ValueError:
                    return self._json({"error": "invalid JSON body: 需要对象"}, 400)
                if not isinstance(body, dict):
                    return self._json({"error": "invalid JSON body: 需要对象"}, 400)
                if self._index_unavailable(u.path):
                    return
                fn = POST_ROUTES.get(u.path)
                if fn is not None:
                    return fn(self, ctx, body)
                self._json({"error": "unknown route"}, 404)
            except _CLIENT_DISCONNECT:
                pass
            except Exception as e:
                try:
                    ctx.http_logger.error("POST %s 500:\n%s", self.path, traceback.format_exc())
                except Exception:
                    pass
                self._json({"error": str(e)}, 500)

    return H


def build_vault_server(vault: Path, port: int, token: str | None = None, *, defer_index=False, strict_port: bool = False):
    """先绑定端口。默认同步返回索引；托盘在图标可见后调用 srv.load_index。
    strict_port=True 时仅绑定指定端口，不探测/回退其他端口（用于隔离测试）。"""
    sys.path.insert(0, str(Path(__file__).parent))
    from mcp_server import ledger_summary
    import cv_ledger

    ctx = _ServerCtx(vault, None, token, cv_ledger, ledger_summary)
    handler = _make_handler(ctx)

    fallback = getattr(_cv(), "SERVE_FALLBACK_PORTS", SERVE_FALLBACK_PORTS)
    srv, last_err = None, None
    cands = [port] if (port == 0 or strict_port) else [port, *fallback, 0]
    for cand in cands:
        try:
            srv = LocalThreadingHTTPServer(("127.0.0.1", cand), handler)
            break
        except OSError as e:
            if not strict_port and cand and _cv_service_alive(cand, vault):
                ctx.close()
                raise
            last_err = e
            if strict_port:
                ctx.close()
                raise
    if srv is None:
        ctx.close()
        raise last_err
    actual = srv.server_address[1]
    load_lock = threading.Lock()

    def _load_index(progress=None):
        with load_lock:
            if ctx.idx is not None:
                return ctx.idx

            def report(phase, done, total):
                ctx.index_progress = (phase, done, total)
                if progress:
                    progress(phase, done, total)

            try:
                report("loading", 0, 0)
                if defer_index:
                    idx = VaultIndex(vault, block_text, startup_progress=report)
                else:
                    idx = VaultIndex(vault, block_text)
            except InterruptedError:
                raise
            except Exception:
                ctx.index_progress = ("failed", 0, 0)
                raise
            n_snaps = len(idx.meta)
            ctx.index_progress = ("ready", n_snaps, n_snaps)
            ctx.idx = idx  # 就绪态先落位再发布索引对象，读者不会看到半成品或陈旧 phase
            return idx

    srv.load_index = _load_index
    if not defer_index:
        try:
            _load_index()
        except Exception:
            srv.server_close()
            ctx.close()
            raise
    if port and actual != port:
        print(f"  ⚠ 端口 {port} 不可用 ({last_err}) — 改用 {actual}, 实际地址见 vault/serve.json",
              file=sys.stderr)
    try:
        _cv().atomic_write_text(vault / "serve.json", json.dumps(
            {"url": f"http://127.0.0.1:{actual}", "port": actual, "pid": os.getpid(),
             "started": _cv().now_iso()}))
    except OSError:
        pass
    orig_close = srv.server_close
    serve_file = vault / "serve.json"
    my_pid = os.getpid()

    def _cleanup_serve_json():
        try:
            if not serve_file.is_file():
                return
            info = json.loads(serve_file.read_text(encoding="utf-8"))
            if isinstance(info, dict) and info.get("pid") == my_pid and info.get("port") == actual:
                serve_file.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass

    def _close_with_resources():
        try:
            _cleanup_serve_json()
        finally:
            try:
                ctx.close()
            finally:
                orig_close()

    def _warm_async():
        """常驻服务/托盘启动后后台预热首屏高频缓存、实时额度与 Skill 指纹缓存。"""
        def _run():
            for job in (
                ctx.get_ledger_cached,
                ctx.get_stats_cached,
                lambda: ctx.get_usage_base_cached("5h", None),
                lambda: cv_ledger.remote_quota_cached(vault, swr=True),
                lambda: cv_ledger.agv_quota_cached(swr=True),
            ):
                try:
                    job()
                except Exception:
                    pass
            try:
                import cv_skills as _sk
                _sk.list_skills_api(source="zcode", target="antigravity")
                _sk.start_usage_scan_async(vault, rescan=False, batch_limit=40, lookback_days=90)
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True).start()

    srv.server_close = _close_with_resources
    srv.warm_async = _warm_async
    srv.clear_cache = ctx.cache.clear
    srv.write_lock = ctx._write_lock
    return srv, ctx.idx


def _cv_service_alive(port: int, vault: Path) -> bool:
    """Only an instance serving this vault owns its listener."""
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/healthz",
                                     headers={"User-Agent": user_agent(), "X-Context-Vault-Id": vault_identity(vault)})
        with urllib.request.urlopen(req, timeout=2) as r:
            health = json.loads(r.read().decode("utf-8"))
            if health.get("service") != "context-vault":
                return False
            if health.get("vault_id"):
                return health["vault_id"] == vault_identity(vault)
    except urllib.error.HTTPError as e:
        if e.code != 401:
            return False
    except Exception:
        return False
    # Older or authenticated listeners can still be identified by this vault's discovery record.
    try:
        return json.loads((vault / "serve.json").read_text(encoding="utf-8")).get("port") == port
    except (OSError, ValueError, AttributeError):
        return False


def cmd_serve(args):
    token = args.token or os.environ.get("CV_SERVE_TOKEN")
    srv, idx = build_vault_server(_cv().vault_dir(args), args.port, token=token)
    port = srv.server_address[1]
    base_url = f"http://127.0.0.1:{port}/"
    print(f"vault 热索引就绪: {len(idx.meta)} 快照, {idx.term_count} 词项 (引擎 v2, SQLite 倒排)")
    print(f"Context Vault 服务已启动: {base_url} (Ctrl+C 退出)")
    if token:
        print("  鉴权已启用: 首访 http://127.0.0.1:{}/?token=*** 自动登录; "
              "MCP/脚本侧设 CV_SERVE_TOKEN 同值".format(port))
    print("  MCP server 自动发现本服务走热索引 (vault/serve.json; CV_VAULT_SVC 可显式覆盖)")
    print("  本地访问防护已启用: Host/Origin 回环校验 + POST 强制 application/json"
          " (浏览器跨站与 DNS rebinding 会被 403 拦截, 本地进程不受影响)")
    if hasattr(srv, "warm_async"):
        srv.warm_async()
    if getattr(args, "open", False):
        import webbrowser
        open_url = f"{base_url}?token={urllib.parse.quote(str(token))}" if token else base_url

        def _open_browser():
            time.sleep(0.35)
            try:
                webbrowser.open(open_url)
            except Exception:
                pass

        threading.Thread(target=_open_browser, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")
    finally:
        srv.server_close()
        idx._close()
