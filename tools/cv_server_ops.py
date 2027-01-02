"""根页面/仪表盘/健康检查/审计/运维/MCP/备份/裁剪/自启/DSH 健康 HTTP 路由处理器。"""
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

from cv_core import cv_mod as _cv
from cv_server_common import CONSOLE_HTML, _CLIENT_DISCONNECT, _KeyStub, _ServerCtx, _db_stamp, _parse_int_arg
from cv_ui import load_console_html as _load_console_html


def _get_root(h, ctx: _ServerCtx, q: dict):
    h._send(_load_console_html().encode("utf-8"), "text/html; charset=utf-8")


def _get_dashboard(h, ctx: _ServerCtx, q: dict):
    import cv_ops
    h._send(cv_ops.render_dashboard_html(ctx.vault).encode("utf-8"), "text/html; charset=utf-8")


def _get_healthz(h, ctx: _ServerCtx, q: dict):
    ver = str(getattr(_cv(), "VERSION", "")).lstrip("vV")
    if ctx.idx is None:
        phase, done, total = ctx.index_progress
        return h._json({"service": "context-vault", "status": "ok", "version": ver,
                        "vault_id": ctx.vault_id,
                        "index_state": phase, "index_done": done, "index_total": total,
                        "snapshots": None, "terms": None})
    ctx.idx.request_rebuild(60)
    n_snaps = len(ctx.idx.meta)
    h._json({"service": "context-vault", "status": "ok", "version": ver,
             "vault_id": ctx.vault_id,
             "index_state": "ready", "index_done": n_snaps, "index_total": n_snaps,
             "snapshots": n_snaps, "terms": ctx.idx.term_count})


def _get_audit(h, ctx: _ServerCtx, q: dict):
    since = q.get("since", "")
    kind = (q.get("kind") or "all").strip().lower() or "all"
    try:
        limit = max(1, min(int(q.get("limit") or 200), 500))
    except (ValueError, TypeError):
        limit = 200
    sum_only = (q.get("summary_only") == "1")
    akey = ("audit", _db_stamp(ctx.vault / "vault.db"), since, kind, limit, sum_only)
    h._json(ctx.cache.get_or_compute(
        akey,
        lambda: _cv().audit_summary_and_timeline(
            ctx.vault, since, kind, limit=limit, summary_only=sum_only),
    ))


def _get_ops_log(h, ctx: _ServerCtx, q: dict):
    kind = (q.get("kind") or "all").strip().lower() or "all"
    try:
        limit = max(1, min(int(q.get("limit") or 80), 500))
    except (ValueError, TypeError):
        limit = 80
    h._json(_cv().ops_log_summary_and_timeline(ctx.vault, kind=kind, limit=limit))


def _get_ops_backups(h, ctx: _ServerCtx, q: dict):
    h._json(_cv().list_backups_api(ctx.vault))


def _get_ops_backup_verify(h, ctx: _ServerCtx, q: dict):
    name = (q.get("name") or "").strip() or None
    try:
        res = _cv().verify_backup_api(ctx.vault, name)
    except ValueError as e:
        h._json({"error": str(e)}, 400)
        return
    except FileNotFoundError as e:
        h._json({"error": str(e)}, 404)
        return
    h._json(res)


def _get_ops_backup_download(h, ctx: _ServerCtx, q: dict):
    name = (q.get("name") or "").strip() or None
    try:
        p = _cv().resolve_backup_file(ctx.vault, name)
    except ValueError as e:
        h._json({"error": str(e)}, 400)
        return
    except FileNotFoundError as e:
        h._json({"error": str(e)}, 404)
        return
    safe_name = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in p.name)
    try:
        file_size = p.stat().st_size
    except OSError as e:
        h._json({"error": str(e)}, 404)
        return
    h.send_response(200)
    nc = getattr(h, "_new_cookie", None)
    if nc:
        h.send_header("Set-Cookie", nc)
        h.send_header("Cache-Control", "no-store")
    h.send_header("Content-Type", "application/zip")
    h.send_header("X-Content-Type-Options", "nosniff")
    h.send_header("X-Frame-Options", "DENY")
    h.send_header("Referrer-Policy", "no-referrer")
    h.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
    if getattr(h, "close_connection", False):
        h.send_header("Connection", "close")
    h.send_header("Content-Length", str(file_size))
    h.end_headers()
    try:
        with p.open("rb") as fh:
            while True:
                chunk = fh.read(262144)
                if not chunk:
                    break
                h.wfile.write(chunk)
    except _CLIENT_DISCONNECT:
        pass


def _get_ops_diagnostics(h, ctx: _ServerCtx, q: dict):
    h._json(_cv().diagnostics_summary_api(ctx.vault))


def _get_ops_diagnostics_download(h, ctx: _ServerCtx, q: dict):
    try:
        fname, data = _cv().diagnostics_bundle_zip_bytes(ctx.vault)
    except Exception as e:
        return h._json({"error": str(e)}, 500)
    try:
        h.send_response(200)
        h.send_header("Content-Type", "application/zip")
        h.send_header("Content-Disposition", f'attachment; filename="{fname}"')
        h.send_header("Content-Length", str(len(data)))
        h.send_header("Cache-Control", "no-store")
        h.end_headers()
        h.wfile.write(data)
    except _CLIENT_DISCONNECT:
        pass


def _get_ops_mcp(h, ctx: _ServerCtx, q: dict):
    h._json(_cv().mcp_status_api(ctx.vault))


def _get_ops_agy_plugin(h, ctx: _ServerCtx, q: dict):
    h._json(_cv().agy_plugin_status_api(ctx.vault))


def _post_ops_agy_plugin_install(h, ctx: _ServerCtx, body: dict):
    try:
        py = str(body.get("python") or "").strip() or None
        with ctx._write_lock:
            res = _cv().agy_plugin_install_api(python_path=py)
        _cv().record_ops_event(
            ctx.vault,
            "mcp",
            "agy-plugin-install",
            f"v{res.get('version') or ''} ({res.get('runner_mode') or 'python'})",
        )
        st = _cv().agy_plugin_status_api(ctx.vault)
        h._json({"ok": True, "install": res, "status": st})
    except (FileNotFoundError, RuntimeError, ValueError, OSError) as e:
        h._json({"error": str(e)}, 400)


def _post_ops_agy_plugin_uninstall(h, ctx: _ServerCtx, body: dict):
    try:
        with ctx._write_lock:
            res = _cv().agy_plugin_uninstall_api()
        _cv().record_ops_event(ctx.vault, "mcp", "agy-plugin-uninstall", str(res.get("target") or ""))
        st = _cv().agy_plugin_status_api(ctx.vault)
        h._json({"ok": True, "uninstall": res, "status": st})
    except (ValueError, OSError) as e:
        h._json({"error": str(e)}, 400)


def _ops_autostart(h, enabled=None):
    # 只有 Windows 托盘进程提供此操作，启动目标由托盘决定。
    manage = getattr(h.server, "manage_autostart", None)
    if manage is None:
        return h._json({"available": False, "error": "请从 Windows 托盘版打开控制台。"},
                       200 if enabled is None else 409)
    try:
        current = manage(enabled)
    except OSError as exc:
        return h._json({"available": False, "error": str(exc)}, 409)
    h._json({"available": True, "enabled": current})


def _get_ops_autostart(h, ctx: _ServerCtx, q: dict):
    _ops_autostart(h)


def _get_ops_close_to_tray(h, ctx: _ServerCtx, q: dict):
    h._json(_cv().close_to_tray_api())


def _post_ops_close_to_tray(h, ctx: _ServerCtx, body: dict):
    val = body.get("enabled")
    if not isinstance(val, bool):
        return h._json({"error": "enabled 必须为布尔值"}, 400)
    try:
        res = _cv().close_to_tray_api(val)
        _cv().record_ops_event(ctx.vault, "ops", "close-to-tray", "tray" if val else "exit")
        h._json(res)
    except OSError as e:
        h._json({"error": str(e)}, 500)


def _post_ops_autostart(h, ctx: _ServerCtx, body: dict):
    if set(body) != {"enabled"} or not isinstance(body["enabled"], bool):
        return h._json({"error": "仅接受布尔值 enabled"}, 400)
    _ops_autostart(h, body["enabled"])


def _get_dsh_health(h, ctx: _ServerCtx, q: dict):
    from cv_dsh_import import audit_imports
    # 纯只读核对，不持 _write_lock 以免阻塞同步/写入
    h._json(audit_imports(ctx.vault))


def _get_ops_status(h, ctx: _ServerCtx, q: dict):
    import cv_semantic as _sem
    vdb = ctx.vault / "vault.db"
    idb = ctx.vault / "search_index.db"
    bdir = ctx.vault / "backups"
    bfiles = sorted(bdir.glob("cv-backup-*.zip")) if bdir.is_dir() else []
    latest_b = bfiles[-1] if bfiles else None
    tok = ctx.cv_ledger.load_plan_token(ctx.vault) or ""
    tok_hint = (tok[:4] + "…" + tok[-4:]) if len(tok) >= 10 else ("***" if tok else "")
    accts = ctx.cv_ledger.load_accounts(ctx.vault)
    rt_ver_raw = (os.environ.get("CV_RUNTIME_VERSION") or "").strip()
    rt_ver = int(rt_ver_raw) if rt_ver_raw.isdigit() else 0
    h._json({
        "version": _cv().VERSION,
        "vault": str(ctx.vault.resolve()),
        "frozen": bool(getattr(sys, "frozen", False)),
        "runtime_mode": rt_ver > 0,
        "runtime_version": rt_ver,
        "desktop_window": (os.environ.get("CV_DESKTOP_WINDOW") or "").strip() == "1",
        "snapshots": len(ctx.idx.meta) if ctx.idx is not None else None,
        "terms": ctx.idx.term_count if ctx.idx is not None else None,
        "index_state": "ready" if ctx.idx is not None else ctx.index_progress[0],
        "index_done": len(ctx.idx.meta) if ctx.idx is not None else ctx.index_progress[1],
        "index_total": len(ctx.idx.meta) if ctx.idx is not None else ctx.index_progress[2],
        "db_mb": round(vdb.stat().st_size / 1048576, 2) if vdb.is_file() else 0.0,
        "index_mb": round(idb.stat().st_size / 1048576, 2) if idb.is_file() else 0.0,
        "backups_count": len(bfiles),
        "latest_backup": {
            "name": latest_b.name,
            "size_mb": round(latest_b.stat().st_size / 1048576, 2),
        } if latest_b and latest_b.is_file() else None,
        "plan_token_set": bool(tok),
        "plan_token_hint": tok_hint,
        "accounts_configured": bool(accts.get("profiles")),
        "semantic": _sem.semantic_status(ctx.vault, probe=(q.get("probe") == "1")),
    })


def _get_probe_events(h, ctx: _ServerCtx, q: dict):
    conn = _cv().db(ctx.vault)
    try:
        try:
            plim = _parse_int_arg(q.get("limit", 100), "limit", lo=1, hi=5000)
        except ValueError:
            return h._json({"error": "invalid limit: 需要整数"}, 400)
        try:
            rows = conn.execute("SELECT ts,profile,status,http_code,latency_ms,models,missing_models"
                                " FROM probe_events ORDER BY id DESC LIMIT ?", (plim,)).fetchall()
        except sqlite3.OperationalError:
            rows = []
    finally:
        conn.close()
    h._json([dict(r) for r in rows])


def _post_sync(h, ctx: _ServerCtx, body: dict):
    with ctx._write_lock:
        res = _cv().sync_vault(ctx.vault, debounce=bool(body.get("debounce")), quiet=True)
        ctx.idx.rebuild()
        ctx.cache.clear()
        if body.get("extract_memory", True):
            try:
                mres = _cv().extract_memories_incremental(ctx.vault)
                res["memories_added"] = mres["added"]
                res["memories_total"] = mres["total"]
            except Exception:
                res["memories_added"] = 0
    _cv().record_ops_event(
        ctx.vault,
        "sync",
        "vault-sync",
        f"新增 {res.get('new', 0)} · 更新 {res.get('updated', 0)} · 共 {res.get('total', 0)} 快照",
    )
    if res.get("autotrack_enqueued"):
        import threading
        def _run_at():
            try:
                import cv_autotrack as _at
                _at.process_queue_batch(ctx.vault, max_items=10, yield_sec=0.01)
                ctx.cache.clear()
            except Exception:
                pass
        threading.Thread(target=_run_at, name="cv-autotrack-sync", daemon=True).start()
    h._json(res)


def _post_probe(h, ctx: _ServerCtx, body: dict):
    baseline_p = ctx.vault / "probe_baseline.json"
    with ctx._write_lock:
        baseline = {}
        if baseline_p.exists():
            try:
                loaded = json.loads(baseline_p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    baseline = loaded
            except (ValueError, OSError):
                baseline = {}
        alerts = _cv().probe_once(ctx.vault, _cv().load_profiles(), _cv().resolve_key(_KeyStub()), baseline, verbose=False)
        _cv().atomic_write_text(baseline_p, json.dumps(baseline, ensure_ascii=False, indent=1))
        ctx.cache.clear()
    h._json({"alerts": alerts})


def _dispatch_ops_mcp_action(h, ctx: _ServerCtx, body: dict, api_fn, default_client: str | None = None):
    try:
        with ctx._write_lock:
            if "clients" in body:
                clients = body.get("clients")
                if not isinstance(clients, list):
                    raise ValueError("clients 必须为数组")
                res = api_fn(ctx.vault, client=None, clients=clients)
            else:
                cid = str(body.get("client") or default_client or "").strip()
                res = api_fn(ctx.vault, client=cid)
        act_name = "mcp-install" if api_fn is _cv().mcp_install_api else "mcp-uninstall"
        cls_txt = ", ".join(str(x.get("client") or "") for x in (res.get("results") or []) if x.get("client"))
        _cv().record_ops_event(ctx.vault, "mcp", act_name, cls_txt or "none")
        h._json(res)
    except ValueError as e:
        h._json({"error": str(e)}, 400)


def _post_ops_mcp_install(h, ctx: _ServerCtx, body: dict):
    _dispatch_ops_mcp_action(h, ctx, body, _cv().mcp_install_api, default_client="all")


def _post_ops_mcp_uninstall(h, ctx: _ServerCtx, body: dict):
    _dispatch_ops_mcp_action(h, ctx, body, _cv().mcp_uninstall_api, default_client=None)


def _post_ops_backup(h, ctx: _ServerCtx, body: dict):
    try:
        keep_n = _parse_int_arg(body.get("keep") or 5, "keep")
    except ValueError:
        return h._json({"error": "invalid keep"}, 400)
    try:
        with ctx._backup_lock:
            res = _cv().backup_vault_api(ctx.vault, keep=keep_n, snapshot_lock=ctx._write_lock)
        h._json(res)
    except (SystemExit, ValueError, FileNotFoundError) as e:
        h._json({"error": str(e)}, 400)


def _post_ops_prune(h, ctx: _ServerCtx, body: dict):
    apply_flag = bool(body.get("apply"))
    if not apply_flag:
        res = _cv().prune_snapshots_api(ctx.vault, apply=False)
        h._json(res)
        return
    # 先探测是否存在可裁剪版本，若有则仅在 SQLite 快照阶段持写锁完成安全前置备份，避免数分钟 zip 压缩卡死写锁
    preview = _cv().prune_snapshots_api(ctx.vault, apply=False)
    backup_logs: list[str] = []
    if preview.get("drop_count", 0) > 0:
        with ctx._backup_lock:
            bres = _cv().backup_vault_api(ctx.vault, keep=5, snapshot_lock=ctx._write_lock)
            backup_logs = list(bres.get("logs") or [])
    with ctx._write_lock:
        res = _cv().prune_snapshots_api(ctx.vault, apply=True, skip_backup=True)
        if backup_logs:
            res["logs"] = [*backup_logs, *(res.get("logs") or [])]
            res["message"] = "\n".join(res["logs"])
        ctx.idx.rebuild(force=True)
        ctx.cache.clear()
    h._json(res)


def _post_ops_cleanup(h, ctx: _ServerCtx, body: dict):
    apply_flag = bool(body.get("apply"))
    try:
        outbox_days = _parse_int_arg(body.get("outbox_days", 14), "outbox_days")
        aux_days = _parse_int_arg(body.get("aux_backup_days", 14), "aux_backup_days")
        keep_raw = body.get("keep_backups")
        keep_backups = None if keep_raw in (None, "") else _parse_int_arg(keep_raw, "keep_backups")
    except ValueError as e:
        return h._json({"error": str(e)}, 400)
    try:
        if apply_flag:
            with ctx._backup_lock:
                res = _cv().cleanup_vault_storage_api(
                    ctx.vault,
                    apply=True,
                    outbox_days=outbox_days,
                    aux_backup_days=aux_days,
                    keep_backups=keep_backups,
                )
        else:
            res = _cv().cleanup_vault_storage_api(
                ctx.vault,
                apply=False,
                outbox_days=outbox_days,
                aux_backup_days=aux_days,
                keep_backups=keep_backups,
            )
    except ValueError as e:
        return h._json({"error": str(e)}, 400)
    h._json(res)


def _post_ops_plan_token(h, ctx: _ServerCtx, body: dict):
    p = ctx.vault / "plan_token.json"
    if body.get("clear"):
        with ctx._write_lock:
            if p.exists():
                p.unlink()
            ctx.cv_ledger.invalidate_remote_quota(ctx.vault)
            ctx.cache.clear()
        return h._json({"ok": True, "plan_token_set": False, "message": "已清除智谱 Coding Plan Token"})
    tok = str(body.get("token") or "").strip()
    if not tok:
        return h._json({"error": "token 不能为空 (如需清除请传 clear=true)"}, 400)
    with ctx._write_lock:
        _cv().atomic_write_text(p, json.dumps({"token": tok, "set_at": _cv().now_iso()}, ensure_ascii=False))
        ctx.cv_ledger.invalidate_remote_quota(ctx.vault)
        ctx.cache.clear()
    probe = ctx.cv_ledger.remote_quota_cached(ctx.vault, ttl=0.0) if body.get("verify", True) else None
    h._json({"ok": True, "plan_token_set": True,
             "plan_token_hint": (tok[:4] + "…" + tok[-4:]) if len(tok) >= 10 else "***",
             "probe": probe})


def _post_ops_ledger_sync(h, ctx: _ServerCtx, body: dict):
    try:
        with ctx._write_lock:
            res = ctx.cv_ledger.sync_usage_events(ctx.vault)
            ctx.cache.clear()
        _cv().record_ops_event(ctx.vault, "sync", "ledger-sync", str(res.get("message") or "")[:160])
        h._json({"ok": True, "added": res["added"], "skipped": res["skipped"],
                 "files_scanned": res["files_scanned"], "message": res["message"]})
    except (FileNotFoundError, ValueError) as e:
        h._json({"error": str(e)}, 400)


def _get_ops_update_status(h, ctx: _ServerCtx, q: dict):
    fn = getattr(h.server, "get_update_status", None)
    if fn is None:
        ver = str(getattr(_cv(), "VERSION", "0.0.0")).lstrip("vV")
        rt_ver_raw = (os.environ.get("CV_RUNTIME_VERSION") or "").strip()
        rt_ver = int(rt_ver_raw) if rt_ver_raw.isdigit() else 0
        return h._json({
            "current_version": ver,
            "runtime_mode": rt_ver > 0,
            "runtime_version": rt_ver,
            "desktop_window": (os.environ.get("CV_DESKTOP_WINDOW") or "").strip() == "1",
            "checking": False,
            "applying": False,
            "busy_op": "",
            "ready_update": None,
            "last_checked_at": "",
            "last_error": "",
        })
    try:
        h._json(fn())
    except Exception as e:
        h._json({"error": str(e)}, 500)


def _post_ops_update_check(h, ctx: _ServerCtx, body: dict):
    fn = getattr(h.server, "check_update_now", None)
    if fn is None:
        ver = str(getattr(_cv(), "VERSION", "0.0.0")).lstrip("vV")
        return h._json({
            "current_version": ver,
            "runtime_mode": False,
            "up_to_date": None,
            "ready_update": None,
            "message": "请从 Windows 安装版打开控制台以使用应用内热更新。",
        })
    try:
        res = fn()
        if isinstance(res, dict) and res.get("error"):
            return h._json(res, 502)
        h._json(res)
    except Exception as e:
        h._json({"error": str(e)}, 500)


def _post_ops_update_apply(h, ctx: _ServerCtx, body: dict):
    fn = getattr(h.server, "apply_hot_update", None)
    if fn is None:
        return h._json({"error": "当前模式不支持应用内热更新，请使用 Windows 安装版。"}, 409)
    try:
        h._json(fn())
    except ValueError as e:
        h._json({"error": str(e)}, 400)
    except Exception as e:
        h._json({"error": str(e)}, 500)


GET_ROUTES = {
    "/": _get_root,
    "/dashboard": _get_dashboard,
    "/healthz": _get_healthz,
    "/audit": _get_audit,
    "/ops/log": _get_ops_log,
    "/ops/backups": _get_ops_backups,
    "/ops/backup/verify": _get_ops_backup_verify,
    "/ops/backup/download": _get_ops_backup_download,
    "/ops/mcp": _get_ops_mcp,
    "/ops/agy-plugin": _get_ops_agy_plugin,
    "/ops/diagnostics": _get_ops_diagnostics,
    "/ops/diagnostics/download": _get_ops_diagnostics_download,
    "/ops/autostart": _get_ops_autostart,
    "/ops/close-to-tray": _get_ops_close_to_tray,
    "/ops/dsh-health": _get_dsh_health,
    "/ops/status": _get_ops_status,
    "/ops/update/status": _get_ops_update_status,
    "/probe_events": _get_probe_events,
}


POST_ROUTES = {
    "/ops/autostart": _post_ops_autostart,
    "/ops/close-to-tray": _post_ops_close_to_tray,
    "/sync": _post_sync,
    "/probe": _post_probe,
    "/ops/mcp/install": _post_ops_mcp_install,
    "/ops/mcp/uninstall": _post_ops_mcp_uninstall,
    "/ops/agy-plugin/install": _post_ops_agy_plugin_install,
    "/ops/agy-plugin/uninstall": _post_ops_agy_plugin_uninstall,
    "/ops/backup": _post_ops_backup,
    "/ops/prune": _post_ops_prune,
    "/ops/cleanup": _post_ops_cleanup,
    "/ops/plan_token": _post_ops_plan_token,
    "/ops/ledger_sync": _post_ops_ledger_sync,
    "/ops/update/check": _post_ops_update_check,
    "/ops/update/apply": _post_ops_update_apply,
}
