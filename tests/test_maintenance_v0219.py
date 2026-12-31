"""v0.21.9 轻量瘦身、提速与存量清理回归测试。"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "desktop"))

import build as desktop_build
import cv
import cv_core
import cv_dsh_import
import cv_memory
import cv_ops
import cv_server_ops
import cv_sync


def test_build_dlls_include_zstd():
    """冻结 EXE 必须打包 conda Library/bin/zstd.dll，避免 zstandard.backend_c 运行时加载失败回退 node。"""
    assert "zstd.dll" in desktop_build.DLLS
    assert "libzstd.dll" in desktop_build.DLLS


def test_sync_site_strips_baidu_meta_and_pulse():
    """sync_site 线上 Nginx 校验应同时剥离 pulse.js 与 baidu-site-verification meta。"""
    src = (ROOT / "desktop" / "sync_site.py").read_text(encoding="utf-8")
    assert "baidu-site-verification" in src
    raw = b'<!doctype html><head><meta name="baidu-site-verification" content="codeva-WRbWp8o4PY" /><title>CV</title><script defer src="https://tongji.nghqqa.cn/pulse.js"></script></head>'
    cleaned = re.sub(
        rb'<script\b[^>]*src="https://tongji\.nghqqa\.cn/pulse\.js"[^>]*></script>',
        b"",
        raw,
    )
    cleaned = re.sub(
        rb'<meta\b[^>]*name=["\']baidu-site-verification["\'][^>]*?/?>',
        b"",
        cleaned,
    )
    assert cleaned == b"<!doctype html><head><title>CV</title></head>"


def test_get_dsh_health_does_not_hold_write_lock(tmp_path, monkeypatch):
    """_get_dsh_health 为纯只读接口，即使 _write_lock 被持有也应立即返回。"""
    vault = tmp_path / "vault"
    vault.mkdir()
    lock = threading.Lock()
    lock.acquire()
    called = {}
    monkeypatch.setattr(cv_dsh_import, "audit_imports", lambda v: {"checked": 3, "verified": 3})

    class FakeHandler:
        def _json(self, payload, code=200):
            called["payload"] = payload
            called["code"] = code

    ctx = SimpleNamespace(vault=vault, _write_lock=lock)
    try:
        t = threading.Thread(target=cv_server_ops._get_dsh_health, args=(FakeHandler(), ctx, {}))
        t.start()
        t.join(timeout=2.0)
        assert not t.is_alive(), "_get_dsh_health 不应被 _write_lock 阻塞"
        assert called["payload"] == {"checked": 3, "verified": 3}
    finally:
        lock.release()


def test_vault_dir_falls_back_to_user_config_json(tmp_path, monkeypatch):
    """当 cwd 和仓库同级均无 vault.db 时，vault_dir 应回退读取 ~/.context-vault/config.json。"""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    saved_vault = tmp_path / "real_vault"
    saved_vault.mkdir()
    (saved_vault / "vault.db").write_bytes(b"SQLite format 3\x00")
    cfg_dir = fake_home / ".context-vault"
    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text(json.dumps({"vault": str(saved_vault)}), encoding="utf-8")

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    fake_cv = tmp_path / "empty_repo" / "tools" / "cv.py"
    fake_cv.parent.mkdir(parents=True)
    monkeypatch.chdir(elsewhere)
    monkeypatch.setattr(cv, "__file__", str(fake_cv))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    assert cv_core.vault_dir(SimpleNamespace(vault="vault", cmd="status")) == saved_vault
    assert cv_core.vault_dir(SimpleNamespace(vault="vault", cmd="init")) == Path("vault")


def test_cleanup_vault_storage_api_dry_run_and_apply(tmp_path):
    """cleanup_vault_storage_api 按龄清理 outbox 与白名单辅助目录、保留最新 zip 且不误删未知目录。"""
    vault = tmp_path / "vault"
    (vault / "outbox").mkdir(parents=True)
    (vault / "backups").mkdir(parents=True)

    old_out = vault / "outbox" / "claude-old.jsonl"
    new_out = vault / "outbox" / "claude-new.jsonl"
    old_out.write_bytes(b"x" * 2048)
    new_out.write_bytes(b"y" * 1024)
    old_ts = time.time() - 30 * 86400
    os.utime(old_out, (old_ts, old_ts))

    old_aux = vault / "backups" / "skills-sync-claude-20261201"
    old_aux.mkdir()
    (old_aux / "a.txt").write_bytes(b"z" * 4096)
    os.utime(old_aux, (old_ts, old_ts))

    unknown_dir = vault / "backups" / "user-custom-dir"
    unknown_dir.mkdir()
    (unknown_dir / "keep.txt").write_bytes(b"keep")
    os.utime(unknown_dir, (old_ts, old_ts))

    for i in range(4):
        zp = vault / "backups" / f"cv-backup-2026120{i+1}-000000-f000.zip"
        zp.write_bytes(b"PK" + b"0" * 1000)

    dry = cv_ops.cleanup_vault_storage_api(vault, apply=False, outbox_days=14, aux_backup_days=14, keep_backups=2)
    assert dry["applied"] is False
    assert dry["outbox_count"] == 1
    assert dry["aux_dirs_count"] == 1
    assert dry["old_backups_count"] == 2
    assert old_out.exists() and old_aux.exists()

    applied = cv_ops.cleanup_vault_storage_api(vault, apply=True, outbox_days=14, aux_backup_days=14, keep_backups=2)
    assert applied["applied"] is True
    assert applied["removed_count"] == 4
    assert not old_out.exists()
    assert new_out.exists()
    assert not old_aux.exists()
    assert unknown_dir.exists()
    assert len(list((vault / "backups").glob("cv-backup-*.zip"))) == 2


def test_backfill_antigravity_usage_leaf_only_and_idempotent(tmp_path, monkeypatch):
    """backfill_antigravity_usage 仅回填 Antigravity 最新叶子快照且严格幂等。"""
    vault = tmp_path / "vault"
    vault.mkdir()
    agy_root = tmp_path / ".gemini" / "antigravity"
    conv_dir = agy_root / "conversations"
    conv_dir.mkdir(parents=True)
    cid = "11111111-2222-3333-4444-555555555555"
    tr = agy_root / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl"
    tr.parent.mkdir(parents=True)
    tr.write_text(
        json.dumps({
            "type": "PLANNER_RESPONSE",
            "input_tokens": 1000,
            "cache_read_tokens": 4000,
            "cache_write_tokens": 500,
            "output_tokens": 250,
            "thinking_tokens": 100,
        }) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(cv, "ANTIGRAVITY_CONV_DIR", conv_dir)

    conn = cv.db(vault)
    try:
        conn.executescript(cv.SCHEMA)
        conn.execute(
            "INSERT INTO snapshots(id, created_at, agent, source_format, session_ref, parent_snapshot, tokens_in, tokens_out, path)"
            " VALUES('cv_old', '2026-12-30T10:00:00+08:00', 'antigravity', 'antigravity-db', ?, NULL, 0, 0, 'a.json')",
            (cid,),
        )
        conn.execute(
            "INSERT INTO snapshots(id, created_at, agent, source_format, session_ref, parent_snapshot, tokens_in, tokens_out, path)"
            " VALUES('cv_leaf', '2026-12-30T11:00:00+08:00', 'antigravity', 'antigravity-db', ?, 'cv_old', 0, 0, 'b.json')",
            (cid,),
        )
        conn.commit()

        n1 = cv_sync.backfill_antigravity_usage(conn, force=True)
        assert n1 == 1
        old_r = conn.execute("SELECT tokens_in, tokens_out FROM snapshots WHERE id='cv_old'").fetchone()
        leaf_r = conn.execute("SELECT tokens_in, tokens_out, cache_read, cache_write, total_tokens FROM snapshots WHERE id='cv_leaf'").fetchone()
        assert old_r["tokens_in"] == 0
        assert leaf_r["tokens_in"] == 5500
        assert leaf_r["tokens_out"] == 250
        assert leaf_r["cache_read"] == 4000
        assert leaf_r["cache_write"] == 500
        assert leaf_r["total_tokens"] == 5750

        # 二次调用幂等
        assert cv_sync.backfill_antigravity_usage(conn, force=False) == 0
        assert cv_sync.backfill_antigravity_usage(conn, force=True) == 0
    finally:
        conn.close()


def test_cleanup_legacy_memories_prunes_noise_keeps_pinned_and_survives_recompute(tmp_path):
    """cleanup_legacy_memories 归整浮点、清洗 file:///、软淘汰非置顶旧噪音/表格行且不被 recompute_supersession 复活。"""
    vault = tmp_path / "vault"
    vault.mkdir()
    conn = cv.db(vault)
    try:
        conn.executescript(cv.SCHEMA)
        cv_memory.ensure_memory_schema(conn)
        rows = [
            ("decision", "这是列表引出导语：", "proj", 4.200000000000002, 0),
            ("pitfall", "| 方向 | 结果 | 根因 |", "proj", 1.0, 0),
            ("constraint", "严禁修改 [FROZEN.md](file:///d:/repo/FROZEN.md#L1-L9) 核心规则", "proj", 2.300000000000001, 0),
            ("preference", "用户手动置顶的导语：", "proj", 3.100000000000001, 1),
        ]
        for idx, (kind, content, proj, conf, pinned) in enumerate(rows, 1):
            conn.execute(
                "INSERT INTO memory_items(created_at, snapshot_id, kind, content, project, confidence, pinned, status, topic_key)"
                " VALUES('2026-12-30T10:00:00+08:00', ?, ?, ?, ?, ?, ?, 'active', ?)",
                (f"cv_{idx}", kind, content, proj, conf, pinned, f"proj|k{idx}"),
            )
        conn.commit()

        res = cv_memory.cleanup_legacy_memories(conn, apply=True)
        assert res["pruned_noise"] == 2
        assert res["cleaned_links"] == 1
        assert res["rounded_confidence"] == 3
        assert res["active_after"] == 2

        # recompute_supersession 不复活已 pruned 的行
        cv_memory.recompute_supersession(conn)
        statuses = {
            r["content"]: (r["status"], r["confidence"])
            for r in conn.execute("SELECT content, status, confidence FROM memory_items").fetchall()
        }
        assert statuses["这是列表引出导语："] == ("pruned", 4.2)
        assert statuses["| 方向 | 结果 | 根因 |"] == ("pruned", 1.0)
        assert statuses["严禁修改 `FROZEN.md` 核心规则"] == ("active", 2.3)
        assert statuses["用户手动置顶的导语："] == ("active", 3.1)
        assert cv_memory._memory_line_noise("| A | B | C |") is True
    finally:
        conn.close()
