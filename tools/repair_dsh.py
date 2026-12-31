"""整理已由 Context Vault 写入的 DSH 工作区。默认只读，退出 Harness 后加 --apply。"""
from __future__ import annotations

import argparse
from collections import Counter
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

import cv
import cv_dsh as dsh
from cv_core import atomic_write_text, writer_lock
from cv_dsh_import import require_closed as _require_closed
from cv_migrate import _deterministic_session_id, _dsh_deduplicate, _infer_migration_target


def _owners(ws):
    order = ws["global"]["workspaceIds"]
    table = ws["tables"]["workspaces"]
    if len(order) != len(table) or set(order) != set(table):
        raise ValueError("工作区索引与表不一致")
    owners = {}
    for wid in order:
        for sid in table[wid]["sessionIds"]:
            if sid in owners:
                raise ValueError(f"会话归属冲突: {sid}")
            owners[sid] = wid
    return owners


def _normalized(events):
    # 每次转换都会产生新的消息 UUID，其余字段（包括顺序和时间）必须完全相同。
    for event in events:
        data = event["data"]
        if event["type"] == "user/message":
            data.pop("id", None)
        elif event["type"] in ("assistant/message", "tool/result"):
            data["message"].pop("id", None)
    return events


def _verified_payload(path, env, old, new):
    raw = path.read_bytes()
    compressed = path.suffix == ".zstd"
    if compressed:
        frames, torn = dsh.scan_zstd_frames(raw)
        if torn is not None or len(frames) < 2:
            return None
        first = dsh.decompress_zstd_frames(raw, max_frames=1)
        tail = raw[frames[1][0]:]
        body = dsh.decompress_zstd_frames(tail)
    else:
        first, _, tail = raw.partition(b"\n")
        body = tail
    header, expected, _, _, _ = dsh.blocks_to_dsh(env, session_id=path.parent.name)
    header["cwd"] = old
    actual = [json.loads(s) for s in body.splitlines()]
    if json.loads(first) != header:
        return None
    # 旧版本的自动标题可能与当前来源端名称不同。保留用户改名和续聊保护。
    if any(e["data"].get("source") != {"kind": "fallback"} for e in actual if e["type"] == "session/title"):
        return None
    def without_titles(events):
        return _normalized([e for e in events if e["type"] != "session/title"])
    if without_titles(actual) != without_titles(expected):
        return None
    header["cwd"] = new
    line = (json.dumps(header, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    return hashlib.sha256(raw).digest(), (dsh.compress_zstd_frame(line) if compressed else line) + tail


def repair(vault: Path, apply=False):
    ws_file = dsh.dsh_workspace_json()
    receipts = vault / "migrations.jsonl"
    root = dsh.dsh_sessions_root().resolve()
    before = ws_file.read_bytes()
    log = receipts.read_bytes()
    ws = json.loads(before)
    owners = _owners(ws)
    table = ws["tables"]["workspaces"]
    gl = ws["global"]
    original_count = len(table)
    default = gl["defaultWorkspaceId"]
    protected = set(gl.get("archivedSessionIds", [])) | set(gl.get("pinnedSessionIds", []))
    paths = {
        os.path.normcase(p): wid
        for wid, row in table.items()
        if (p := dsh.workspace_dir_path(ws, row))
    }
    records = {}
    for line in log.splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if _infer_migration_target(rec) == "dsh" and re.fullmatch(r"cv_[a-f0-9]+", rec["source"]):
            records[Path(rec["dest"])] = rec
    items, files = [], {}
    for path, rec in records.items():
        sid = path.parent.name
        if sid not in owners or sid in protected or not path.is_file():
            continue
        if path.resolve().parents[2] != root or path.parent.resolve() != path.parent or path.is_symlink():
            continue
        if path.name not in ("session.v4.jsonl", "session.v4.jsonl.zstd"):
            continue
        source = rec["source"]
        if not (vault / "snapshots" / f"{source}.json").is_file():
            continue
        env = cv.load_snapshot(vault, source)
        if sid != "session-" + _deterministic_session_id(env):
            continue
        old = dsh.workspace_dir_path(ws, table[owners[sid]])
        if not old or path.parent.parent != root / dsh.project_key(old):
            continue
        cap = env["capture"]
        cwd = dsh.project_cwd(cap.get("cwd")) or dsh.workspace_dir_path(ws, table[default])
        items.append(dict(id=source, cwd=cwd, session_ref=cap.get("session_ref"), status="ready"))
        files[source] = (path, old, cwd)
    _dsh_deduplicate(vault, items, [])
    moves, hashes, skipped = {}, {}, []
    archives = []

    def verified(source):
        path, old, cwd = files[source]
        if path in hashes:
            return True
        if list(path.parent.iterdir()) != [path]:
            return False
        result = _verified_payload(path, cv.load_snapshot(vault, source), old, cwd)
        if result is None:
            return False
        hashes[path] = result[0]
        if os.path.normcase(old) != os.path.normcase(cwd):
            dest = root / dsh.project_key(cwd) / path.parent.name / path.name
            if dest.parent.exists() or dest.parent.resolve() != dest.parent or not Path(cwd).is_dir():
                raise ValueError(f"目标路径冲突或项目不存在: {dest}")
            moves[path] = (dest, result[1], cwd)
        return True

    for item in items:
        source = item["id"]
        path, old, cwd = files[source]
        duplicate = item.get("duplicate_of")
        if not duplicate and os.path.normcase(old) == os.path.normcase(cwd):
            continue
        if not verified(source) or (duplicate and not verified(duplicate)):
            skipped.append(path.parent.name)
        elif duplicate:
            archives.append(path.parent.name)
    gl.setdefault("archivedSessionIds", []).extend(archives)
    emptied = set()
    additions = []
    for path, (dest, payload, cwd) in moves.items():
        sid = path.parent.name
        old_id = owners[sid]
        row = table[old_id]
        new_id = paths.get(os.path.normcase(cwd))
        if not new_id:
            new_id = str(uuid.uuid4())
            paths[os.path.normcase(cwd)] = new_id
            table[new_id] = dict(path=cwd, title=Path(cwd).name, sessionIds=[],
                                 createdAt=row["createdAt"], updatedAt=row["updatedAt"])
            gl["workspaceIds"].append(new_id)
        row["sessionIds"].remove(sid)
        table[new_id]["sessionIds"].append(sid)
        old_path = dsh.workspace_dir_path(ws, row)
        if old_id != default and not row["sessionIds"] and old_path and row["title"] == Path(old_path).name:
            emptied.add(old_id)
        additions.append(dict(records[path], dest=cv._norm_path(dest), at=cv.now_iso(),
                              sha256=hashlib.sha256(payload).hexdigest(), target="dsh"))
    for wid in emptied:
        if not table[wid]["sessionIds"]:
            gl["workspaceIds"].remove(wid)
            del table[wid]
    if _owners(ws).keys() != owners.keys():
        raise ValueError("修复后会话集合不一致")
    result = dict(workspaces_before=original_count,
                  workspaces_after=len(table), moved=len(moves), archived=len(archives), skipped=skipped,
                  destinations=dict(Counter(cwd for _, _, cwd in moves.values())))
    if apply and (moves or archives):
        with writer_lock(vault / ".migration-lock.sqlite"):
            result["backup"] = str(_commit(ws_file, receipts, before, log, ws, hashes, moves, additions))
    return result


def _commit(ws_file, receipts, before, log, ws, hashes, moves, additions):
    _require_closed()
    if ws_file.read_bytes() != before or receipts.read_bytes() != log:
        raise RuntimeError("工作区或迁移记录已变化，请重新预演")
    for path, digest in hashes.items():
        if hashlib.sha256(path.read_bytes()).digest() != digest:
            raise RuntimeError(f"会话已变化，取消整理: {path}")
    backup = dsh.dsh_home() / "cv-backups" / dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup.mkdir(parents=True, exist_ok=False)
    (backup / "workspace.json").write_bytes(before)
    (backup / "migrations.jsonl").write_bytes(log)
    manifest = [{"old": str(p), "new": str(dest)} for p, (dest, _, _) in moves.items()]
    atomic_write_text(backup / "moves.json", json.dumps(manifest, indent=2, ensure_ascii=False))
    created, saved = [], {}
    log_changed = False
    try:
        for path, (dest, payload, _) in moves.items():
            dest.parent.mkdir(parents=True, exist_ok=False)
            created.append(dest)
            with dest.open("xb") as fh:
                fh.write(payload)
            if dest.read_bytes() != payload or dsh.first_dsh_jsonl(dest)["id"] != path.parent.name:
                raise RuntimeError(f"新会话校验失败: {dest}")
        for path in moves:
            original = backup / path.parent.name
            path.parent.rename(original)
            saved[path.parent] = original
            if hashlib.sha256((original / path.name).read_bytes()).digest() != hashes[path]:
                raise RuntimeError("原会话发生变化")
        if ws_file.read_bytes() != before or receipts.read_bytes() != log:
            raise RuntimeError("写入期间工作区或迁移记录发生变化")
        if additions:
            rows = [json.dumps(r, ensure_ascii=False) for r in additions]
            atomic_write_text(receipts, "\n".join(log.decode().splitlines() + rows) + "\n", fsync=True)
            log_changed = True
        atomic_write_text(ws_file, json.dumps(ws, ensure_ascii=False, indent=2) + "\n", fsync=True)
    except BaseException:
        if log_changed:
            atomic_write_text(receipts, "\n".join(log.decode().splitlines()) + "\n")
        for folder, original in saved.items():
            original.rename(folder)
        for dest in created:
            dest.unlink(missing_ok=True)
            dest.parent.rmdir()
        raise
    for path in moves:
        dsh.invalidate_dsh_projcache(path.parent.name)
    return backup


def repair_titles(vault: Path, apply=False):
    """只补迁移记录对应的会话。保留原始消息、已生成的原生缓存和用户自定义名称。"""
    from cv_codex import _atomic_bytes

    if apply:
        _require_closed()
    root = dsh.dsh_sessions_root().resolve()
    receipts_path = vault / "migrations.jsonl"
    receipts = receipts_path.read_bytes()
    sources = {}
    for line in receipts.splitlines():
        if line.strip():
            rec = json.loads(line)
            if _infer_migration_target(rec) == "dsh" and re.fullmatch(r"cv_[a-f0-9]+", rec["source"]):
                sources[Path(rec["dest"])] = rec["source"]
    backup = dsh.dsh_home() / "cv-backups" / dt.datetime.now().strftime("titles-%Y%m%d-%H%M%S-%f")
    counts = Counter()
    updated_hashes: dict[str, str] = {}
    for path in dsh.discover_dsh_session_files(root):
        source = sources.get(path)
        sid = path.parent.name
        if not source or path.resolve() != path or not re.fullmatch(r"session-[\da-f-]{36}", sid):
            continue
        cache = dsh.dsh_projcache_dir() / (sid + ".json")
        if cache.exists():
            counts["existing"] += 1
            continue
        raw = path.read_bytes()
        compressed = path.suffix == ".zstd"
        if compressed and dsh.scan_zstd_frames(raw)[1] is not None:
            counts["skipped"] += 1
            continue
        content = dsh.decompress_zstd_frames(raw) if compressed else raw
        rows = [json.loads(line) for line in content.splitlines()]
        header, events = rows[0], rows[1:]
        if (header.get("id") != sid or header.get("version") != 4 or header.get("isSeeded")
                or not events or any(e["seq"] != i for i, e in enumerate(events))):
            counts["skipped"] += 1
            continue
        latest = next((e["data"] for e in reversed(events) if e["type"] == "session/title"), None)
        extra = b""
        if (not latest or latest["source"]["kind"] == "fallback") and (
                vault / "snapshots" / f"{source}.json").is_file():
            env = cv.load_snapshot(vault, source)
            title = dsh.session_title(env)
            if (not latest or latest["title"] != title) and _verified_payload(path, env, header["cwd"], header["cwd"]):
                event = {"type": "session/title", "seq": len(events), "time": events[-1]["time"],
                         "data": {"title": title, "messageSeqs": (latest or {}).get("messageSeqs", []),
                                  "source": {"kind": "fallback"}}}
                events.append(event)
                line = (json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
                extra = dsh.compress_zstd_frame(line) if compressed else line
                counts["improved"] += 1
        if not latest and not extra:
            counts["skipped"] += 1
            continue
        counts["new_cache"] += 1
        if apply:
            if cache.exists() or path.read_bytes() != raw:
                raise RuntimeError(f"会话发生变化，已停止: {sid}")
            if extra:
                new_raw = raw + extra
                _atomic_bytes(backup / sid / path.name, raw)
                _atomic_bytes(path, new_raw)
                updated_hashes[cv._norm_path(path)] = hashlib.sha256(new_raw).hexdigest()
            dsh.write_title_cache(header, events)
    if apply and updated_hashes:
        _atomic_bytes(backup / "migrations.jsonl", receipts)
        new_lines = []
        for raw_line in receipts.decode("utf-8").splitlines():
            if not raw_line.strip():
                continue
            rec = json.loads(raw_line)
            norm_dest = cv._norm_path(rec.get("dest", ""))
            if _infer_migration_target(rec) == "dsh" and norm_dest in updated_hashes:
                rec["sha256"] = updated_hashes[norm_dest]
                new_lines.append(json.dumps(rec, ensure_ascii=False))
            else:
                new_lines.append(raw_line)
        atomic_write_text(receipts_path, "\n".join(new_lines) + "\n", fsync=True)
    return {**counts, "backup": str(backup) if backup.exists() else None}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, default=Path(__file__).resolve().parents[1] / "vault")
    parser.add_argument("--apply", action="store_true", help="备份并写入已核验的修改")
    parser.add_argument("--titles", action="store_true", help="仅修复导入会话的标题和侧栏缓存")
    args = parser.parse_args()
    action = repair_titles if args.titles else repair
    print(json.dumps(action(args.vault, args.apply), ensure_ascii=False, indent=2))
