"""DeepSeek Harness 单条与批量迁移共用的冲突检测、暂存和回滚。"""
from __future__ import annotations

from contextlib import contextmanager
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import cv_dsh as dsh
from cv_codex import MigrationConflict, _atomic_bytes
from cv_core import BadMigrateTarget, cv_mod as _cv, writer_lock
from cv_sync import _norm_path, load_migrations


def require_closed():
    """仅检测实际桌面目录，不干扰隔离的测试库。"""
    if dsh.dsh_home().resolve() != (Path.home() / ".dsh").resolve():
        return
    try:
        if sys.platform == "win32":
            output = subprocess.check_output(
                ["tasklist", "/FI", "IMAGENAME eq DeepSeek Harness.exe", "/NH", "/FO", "CSV"],
                timeout=10, creationflags=dsh._no_window_flags(),
            )
            running = b"deepseek harness.exe" in output.lower()
        else:
            output = subprocess.check_output(["ps", "-A", "-o", "comm="], timeout=10)
            running = any(Path(line.strip()).name.lower() in ("deepseek harness", "deepseek-harness")
                          for line in output.decode(errors="replace").splitlines())
    except (OSError, subprocess.SubprocessError) as exc:
        raise BadMigrateTarget("无法检查 DeepSeek Harness 运行状态，未写入。") from exc
    if running:
        raise BadMigrateTarget("请先从应用菜单退出 DeepSeek Harness，再写入会话。仍可预演到 outbox。")


def _raw(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _digest(raw):
    return hashlib.sha256(raw).hexdigest() if raw is not None else None


def _json(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def audit_imports(vault):
    """只读核对当前 DSH 目录中的迁入文件。结果不包含会话内容。"""
    root = dsh.dsh_sessions_root().resolve()
    records = load_migrations(vault)
    counts = dict(checked=0, verified=0, changed=0, legacy=0, missing_cache=0, invalid_cache=0,
                  unreadable=0, unregistered=0)
    ws_data = _raw(dsh.dsh_workspace_json())
    owners = {}
    archived = set()
    if ws_data is not None:
        ws = json.loads(ws_data)
        if isinstance(ws, dict):
            gl = ws.get("global")
            if isinstance(gl, dict):
                archived.update(gl.get("archivedSessionIds") or [])
            workspaces = (ws.get("tables") or {}).get("workspaces")
            if isinstance(workspaces, dict):
                for row in workspaces.values():
                    if not isinstance(row, dict):
                        continue
                    wpath = dsh.workspace_dir_path(ws, row)
                    norm_wpath = os.path.normcase(os.path.normpath(wpath)) if wpath else ""
                    for sid in (row.get("sessionIds") or []):
                        if sid and norm_wpath:
                            owners[sid] = norm_wpath
    for path in dsh.discover_dsh_session_files(root):
        record = records.get(_norm_path(path))
        if not record or path.resolve() != path:
            continue
        counts["checked"] += 1
        try:
            raw = path.read_bytes()
            if not record.get("sha256"):
                counts["legacy"] += 1
            elif record["sha256"] != _digest(raw):
                counts["changed"] += 1
            else:
                counts["verified"] += 1
            if path.suffix == ".zstd":
                if dsh.scan_zstd_frames(raw)[1] is not None:
                    raise ValueError("incomplete frame")
                raw = dsh.decompress_zstd_frames(raw)
            lines = iter(raw.splitlines())
            header = json.loads(next(lines))
            if dsh.encode_segment(header["id"]) != path.parent.name or header["version"] != 4:
                raise ValueError("unexpected session header")
            hdr_cwd = os.path.normcase(os.path.normpath(header["cwd"])) if header.get("cwd") else ""
            if ws_data and header["id"] not in archived and owners.get(header["id"]) != hdr_cwd:
                counts["unregistered"] += 1
            # 字节级预过滤: 仅反序列化 session/title 与最后一条非空事件, 避免对大工具输出全量 json.loads。
            title = last = None
            last_raw = None
            for line in lines:
                if not line.strip():
                    continue
                last_raw = line
                if b"session/title" in line or b"session\\/title" in line or b"session\\u002ftitle" in line:
                    ev = json.loads(line)
                    if ev.get("type") == "session/title":
                        title = ev
            if last_raw is not None:
                last = json.loads(last_raw)
                if last.get("type") == "session/title":
                    title = last
            if not title or not title["data"]["title"].strip():
                counts["invalid_cache"] += 1
                continue
            expected = dsh.title_cache(header, [title, last])["record"]
        except Exception:
            # 各个可选 Zstd 实现抛出不同的解码异常。坏文件不影响其他会话的检查。
            counts["unreadable"] += 1
            continue
        cache = dsh.dsh_projcache_dir() / (path.parent.name + ".json")
        try:
            stored = json.loads(cache.read_bytes())
            if (stored["version"] != 7 or stored["record"]["identity"] != expected["identity"]
                    or stored["record"]["rows"]["title"] != expected["rows"]["title"]):
                counts["invalid_cache"] += 1
        except FileNotFoundError:
            counts["missing_cache"] += 1
        except (OSError, ValueError, KeyError, TypeError):
            counts["invalid_cache"] += 1
    return counts


class _Batch:
    def __init__(self, vault, stage):
        self.vault = vault
        self.stage = stage
        self.root = dsh.dsh_sessions_root()
        self.marker = dsh.dsh_home() / ".cv-import-pending.json"
        if self.marker.exists():
            raise BadMigrateTarget(f"上次迁移异常中断，请先核对备份和恢复清单：{self.marker}")
        self.comp = dsh.detect_root_compression(self.root)
        if self.comp == "zstd" and dsh.zstd_backend() is None:
            raise BadMigrateTarget("DeepSeek Harness 使用 zstd 编码，本机无可用 zstd 编码器。可先预演到 outbox。")
        self.log = vault / "migrations.jsonl"
        self.before_log = _raw(self.log)
        self.previous = load_migrations(vault)
        self.ws_path = dsh.dsh_workspace_json()
        self.before_ws = _raw(self.ws_path)
        self.ws = None
        if self.before_ws is not None:
            try:
                self.ws = json.loads(self.before_ws)
                if not isinstance(self.ws["tables"]["workspaces"], dict) or not isinstance(
                        self.ws["global"]["workspaceIds"], list):
                    raise ValueError
            except (ValueError, TypeError, KeyError) as exc:
                raise BadMigrateTarget("无法识别 Harness 工作区配置，已停止写入。") from exc
        self.locations = {}
        if self.root.is_dir():
            for project in self.root.iterdir():
                if project.is_dir() and not project.name.startswith("."):
                    for folder in project.iterdir():
                        self.locations.setdefault(folder.name, set()).add(folder)
        self.changes = {}
        self.receipts = []
        self.backup = vault / "backups" / dt.datetime.now().strftime("dsh-import-%Y%m%d-%H%M%S-%f")

    def stage_session(self, source, header, events):
        sid, cwd = header["id"], header["cwd"]
        segment = dsh.encode_segment(sid)
        folder = self.root / dsh.project_key(cwd) / segment
        dest = folder / ("session.v4.jsonl.zstd" if self.comp == "zstd" else "session.v4.jsonl")
        if self.locations.get(segment, set()) - {folder} or dest in self.changes:
            raise MigrationConflict("同一会话已在其他工作区或批次中，已保留原文件。")
        if folder.exists() and any(child != dest for child in folder.iterdir()):
            raise MigrationConflict("目标会话包含其他版本或附加文件，已保留。")
        old = _digest(_raw(dest))
        if old is not None:
            prior = self.previous.get(_cv()._norm_path(dest), {})
            if not prior.get("sha256"):
                raise MigrationConflict("目标已有会话，旧记录缺少校验值，已保留原文件。")
            if prior["sha256"] != old:
                raise MigrationConflict("目标会话已续写或修改，已保留原文件。")
            if self.ws and sid in self.ws["global"].get("archivedSessionIds", []):
                raise MigrationConflict("目标会话已归档，已保留归档状态。")
        pending = self.stage / segment / dest.name
        dsh.write_dsh_session(pending, header, events, compression=self.comp)
        cache = dsh.dsh_projcache_dir() / (segment + ".json")
        cache_file = pending.with_name("title.json")
        cache_file.write_bytes(_json(dsh.title_cache(header, events)))
        cache_hash = _digest(_raw(cache))
        digest = _digest(pending.read_bytes())
        if self.ws is not None:
            dsh.attach_workspace(self.ws, sid, cwd)
        self.locations[segment] = {folder}
        self.changes[dest] = (pending, old)
        self.changes[cache] = (cache_file, cache_hash)
        self.receipts.append(dict(dest=_cv()._norm_path(dest), source=source, target="dsh",
                                  baseline=None, sha256=digest, at=_cv().now_iso()))
        return dest

    def commit(self):
        if not self.receipts:
            return
        require_closed()
        if self.ws is not None:
            staged = self.stage / "workspace.json"
            staged.write_bytes(_json(self.ws))
            self.changes[self.ws_path] = (staged, _digest(self.before_ws))
        elif self.ws_path.exists():
            raise BadMigrateTarget("Harness 工作区在预备期间发生变化，未写入。")
        staged = self.stage / "migrations.jsonl"
        base = self.before_log or b""
        if base and not base.endswith(b"\n"):
            base += b"\n"
        staged.write_bytes(base + b"".join((json.dumps(r, ensure_ascii=False) + "\n").encode()
                                           for r in self.receipts))
        self.changes[self.log] = (staged, _digest(self.before_log))
        originals = {}
        for path, (_, expected) in self.changes.items():
            raw = _raw(path)
            if _digest(raw) != expected:
                raise BadMigrateTarget(f"目标在迁移期间发生变化，未写入：{path}")
            if raw is not None:
                saved = self.backup / ("migrations.jsonl" if path == self.log else path.relative_to(dsh.dsh_home()))
                _atomic_bytes(saved, raw)
                originals[path] = saved
        if self.ws is not None:
            bak = self.ws_path.with_suffix(".json.bak-cv")
            if not bak.exists():
                _atomic_bytes(bak, self.before_ws)
        manifest = [{"path": str(path), "before": old,
                     "after": _digest(pending.read_bytes()),
                     "backup": str(originals[path].resolve()) if path in originals else None}
                    for path, (pending, old) in self.changes.items()]
        _atomic_bytes(self.marker, _json(manifest))
        published = {}
        try:
            for path, (pending, expected) in self.changes.items():
                data = pending.read_bytes()
                if _digest(_raw(path)) != expected:
                    raise OSError(f"目标文件发生变化：{path}")
                _atomic_bytes(path, data)
                published[path] = _digest(data)
            self.marker.unlink()
        except BaseException as exc:
            failed = []
            for path, digest in reversed(list(published.items())):
                try:
                    if _digest(_raw(path)) != digest:
                        failed.append(str(path))
                    elif path in originals:
                        _atomic_bytes(path, originals[path].read_bytes())
                    else:
                        path.unlink(missing_ok=True)
                except OSError:
                    failed.append(str(path))
            if failed:
                raise BadMigrateTarget(f"部分文件无法回滚，请核对 {failed}，备份目录 {self.backup}") from exc
            self.marker.unlink(missing_ok=True)
            raise BadMigrateTarget(f"Harness 写入失败，本批次已回滚：{exc}") from exc


@contextmanager
def import_batch(vault):
    require_closed()
    home = dsh.dsh_home()
    home.mkdir(parents=True, exist_ok=True)
    try:
        with writer_lock(home / ".cv-import.sqlite"), writer_lock(vault / ".migration-lock.sqlite"):
            with tempfile.TemporaryDirectory(dir=vault, prefix=".dsh-stage-") as stage:
                batch = _Batch(vault, Path(stage))
                yield batch
                batch.commit()
    except OSError as exc:
        raise BadMigrateTarget(f"Harness 迁移未完成：{exc}") from exc
