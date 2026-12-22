"""空 Vault、自定义隔离 Vault 与宿主机全局 ZCode 统计隔离回归测试（纯合成数据）。"""
from __future__ import annotations

import json
import sqlite3
import sys
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import cv  # noqa: E402
import cv_ledger  # noqa: E402


def _make_fake_zcode_db(path: Path, model_id: str, tin: int, tout: int = 100, cr: int = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE model_usage(model_id TEXT, input_tokens INTEGER, output_tokens INTEGER, cache_read_input_tokens INTEGER)"
    )
    conn.execute("INSERT INTO model_usage VALUES(?,?,?,?)", (model_id, tin, tout, cr))
    conn.commit()
    conn.close()


def _seed_snapshot(vault: Path, agent: str, session_ref: str, tokens_in: int, cache_read: int = 0) -> str:
    (vault / "snapshots").mkdir(parents=True, exist_ok=True)
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    conn.executescript(cv_ledger.USAGE_TABLE)
    env = cv.build_envelope({
        "capture": {"agent": agent, "source_format": f"{agent}-test", "completeness": "full", "session_ref": session_ref},
        "conversation": [{"type": "text", "role": "user", "content": f"hello {session_ref}"}],
        "stats": {**cv.zero_stats(), "tokens_in": tokens_in, "tokens_out": 50, "cache_read": cache_read, "total_tokens": tokens_in + 50},
    })
    sid = cv.snapshot_id(env)
    sp = vault / "snapshots" / f"{sid}.json"
    sp.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
    cv.register_snapshot(conn, env, sid, sp)
    conn.commit()
    conn.close()
    return sid


def _get_json(port: int, path: str) -> dict:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as resp:
        assert resp.status == 200
        return json.loads(resp.read().decode("utf-8"))


def _serve_get(vault: Path, paths: list[str]) -> list[dict]:
    srv, idx = cv.build_vault_server(vault, 0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        port = srv.server_address[1]
        return [_get_json(port, p) for p in paths]
    finally:
        srv.shutdown()
        srv.server_close()
        idx._close()


def test_default_empty_vault_separates_host_zcode_scope(tmp_path, monkeypatch):
    """1) 默认空 Vault: owned 严格为 0，宿主机全局 ZCode 仅在独立字段标注且不混入 owned。"""
    fake_home = tmp_path / "home"
    default_vault = fake_home / ".context-vault" / "vault"
    default_vault.mkdir(parents=True)
    host_zdb = fake_home / ".zcode" / "cli" / "db" / "db.sqlite"
    _make_fake_zcode_db(host_zdb, "glm-synth", 27258)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setattr(cv, "ZCODE_DB", host_zdb)

    ledger, stats = _serve_get(default_vault, ["/ledger", "/stats"])
    assert ledger["owned"]["snapshots"] == 0
    assert ledger["owned"]["tokens_in"] == 0
    assert ledger["owned"]["input_effective"] == 0
    assert stats["owned"]["tokens_in"] == 0
    assert ledger["zcode_included_in_owned"] is False
    assert ledger["zcode_usage_scope"] == "host_global"
    assert ledger["zcode_usage"]["glm-synth"]["tin"] == 27258


def test_custom_empty_vault_does_not_probe_host_zcode_db(tmp_path, monkeypatch):
    """2 & 5) 自定义/隔离空 Vault: 即使宿主机存在全局 ZCode 库，也默认不读取。"""
    fake_home = tmp_path / "home"
    host_zdb = fake_home / ".zcode" / "cli" / "db" / "db.sqlite"
    _make_fake_zcode_db(host_zdb, "glm-host", 27258)
    custom_vault = tmp_path / "custom_empty"
    custom_vault.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setattr(cv, "ZCODE_DB", host_zdb)

    ledger, stats = _serve_get(custom_vault, ["/ledger", "/stats"])
    assert ledger["owned"]["input_effective"] == 0
    assert stats["owned"]["input_effective"] == 0
    assert ledger["zcode_usage"] == {}
    assert ledger["zcode_usage_scope"] == "disabled_isolated"
    assert ledger["zcode_included_in_owned"] is False


def test_vault_with_synthetic_zcode_snapshot_and_two_vault_isolation(tmp_path, monkeypatch):
    """3 & 4) 含合成 ZCode 数据的 Vault 统计准确，且两个独立 Vault 互不串态。"""
    fake_home = tmp_path / "home"
    host_zdb = fake_home / ".zcode" / "cli" / "db" / "db.sqlite"
    _make_fake_zcode_db(host_zdb, "glm-host", 99999)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setattr(cv, "ZCODE_DB", host_zdb)

    v1 = tmp_path / "vault_a"
    v2 = tmp_path / "vault_b"
    _seed_snapshot(v1, "zcode", "s1", 1234)
    _seed_snapshot(v2, "codex", "s2", 5678)

    (l1,) = _serve_get(v1, ["/ledger"])
    (l2,) = _serve_get(v2, ["/ledger"])
    assert l1["owned"]["input_effective"] == 1234
    assert l1["zcode_snapshots"] == 1
    assert l1["zcode_usage"] == {}
    assert l2["owned"]["input_effective"] == 5678
    assert l2["zcode_snapshots"] == 0
    assert l2["zcode_usage"] == {}


def test_missing_or_corrupt_global_zcode_db_degrades_gracefully(tmp_path, monkeypatch):
    """6 & 7) 全局 DB 不存在或损坏不可读时正常降级，不影响 /ledger。"""
    fake_home = tmp_path / "home"
    default_vault = fake_home / ".context-vault" / "vault"
    default_vault.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    absent = fake_home / ".zcode" / "cli" / "db" / "db.sqlite"
    monkeypatch.setattr(cv, "ZCODE_DB", absent)
    (l_abs,) = _serve_get(default_vault, ["/ledger"])
    assert l_abs["zcode_usage"] == {}
    assert l_abs["zcode_usage_scope"] == "unavailable"

    absent.parent.mkdir(parents=True, exist_ok=True)
    absent.write_bytes(b"not a valid sqlite database")
    (l_bad,) = _serve_get(default_vault, ["/ledger"])
    assert l_bad["zcode_usage"] == {}
    assert l_bad["owned"]["input_effective"] == 0


def test_explicit_zcode_db_override_still_works(tmp_path, monkeypatch):
    """8 & 9) 显式重定向 ZCODE_DB 仍可读取外部参考统计且不污染 owned 或生产 Vault。"""
    fake_home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    custom_vault = tmp_path / "custom_v"
    custom_vault.mkdir(parents=True)
    override_zdb = tmp_path / "override_zcode.sqlite"
    _make_fake_zcode_db(override_zdb, "glm-ref", 4321)
    monkeypatch.setattr(cv, "ZCODE_DB", override_zdb)

    (ledger,) = _serve_get(custom_vault, ["/ledger"])
    assert ledger["owned"]["input_effective"] == 0
    assert ledger["zcode_usage_scope"] == "explicit_override"
    assert ledger["zcode_included_in_owned"] is False
    assert ledger["zcode_usage"]["glm-ref"]["tin"] == 4321
