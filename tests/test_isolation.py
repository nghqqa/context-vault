"""测试环境强制隔离机制的回归测试 (全部使用合成目录替身, 绝不触碰真实生产目录)。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
sys.path.insert(0, str(TESTS_DIR))
sys.path.insert(0, str(ROOT / "tools"))

import _isolation as iso  # noqa: E402


def _make_fake_prod(tmp_path: Path) -> tuple[Path, Path]:
    prod = tmp_path / "FakeProdRepo"
    prod_vault = prod / "vault"
    prod_vault.mkdir(parents=True)
    (prod_vault / "vault.db").write_bytes(b"synthetic-prod-sentinel")
    allowed = tmp_path / "allowed_tests"
    allowed.mkdir(parents=True)
    return prod_vault, allowed


def test_rejects_missing_or_blank_vault(tmp_path):
    prod_vault, allowed = _make_fake_prod(tmp_path)
    for bad in (None, "", "   "):
        with pytest.raises(iso.IsolationError):
            iso.assert_safe_vault_path(bad, allowed_roots=(allowed,), forbidden_roots=(prod_vault,))


def test_rejects_wrong_directory_and_empty_allowed_roots(tmp_path):
    prod_vault, allowed = _make_fake_prod(tmp_path)
    outside = tmp_path / "somewhere_else" / "vault"
    outside.mkdir(parents=True)
    with pytest.raises(iso.IsolationError):
        iso.assert_safe_vault_path(outside, allowed_roots=(allowed,), forbidden_roots=(prod_vault,))
    with pytest.raises(iso.IsolationError):
        iso.assert_safe_vault_path(allowed / "v", allowed_roots=(), forbidden_roots=(prod_vault,))
    # 不能直接等于授权根目录自身
    with pytest.raises(iso.IsolationError):
        iso.assert_safe_vault_path(allowed, allowed_roots=(allowed,), forbidden_roots=(prod_vault,))
    # 直接命中合成生产 Vault 或其父目录必须被拦截
    with pytest.raises(iso.IsolationError):
        iso.assert_safe_vault_path(prod_vault, allowed_roots=(tmp_path,), forbidden_roots=(prod_vault,))
    with pytest.raises(iso.IsolationError):
        iso.assert_safe_vault_path(prod_vault.parent, allowed_roots=(tmp_path,), forbidden_roots=(prod_vault,))


def test_rejects_relative_dotdot_escape(tmp_path):
    prod_vault, allowed = _make_fake_prod(tmp_path)
    escaped = allowed / "nested" / ".." / ".." / "FakeProdRepo" / "vault"
    with pytest.raises(iso.IsolationError):
        iso.assert_safe_vault_path(escaped, allowed_roots=(allowed,), forbidden_roots=(prod_vault,))


def test_windows_case_insensitive_protection(tmp_path):
    prod_vault, allowed = _make_fake_prod(tmp_path)
    if os.name != "nt":
        pytest.skip("case-insensitive path assertion is Windows-specific")
    mixed_prod = Path(str(prod_vault).upper())
    with pytest.raises(iso.IsolationError):
        iso.assert_safe_vault_path(mixed_prod, allowed_roots=(tmp_path,), forbidden_roots=(prod_vault,))
    mixed_ok = Path(str(allowed / "CaseTestVault").lower())
    got = iso.assert_safe_vault_path(mixed_ok, allowed_roots=(Path(str(allowed).upper()),), forbidden_roots=(prod_vault,))
    assert iso.is_within(got, allowed)


def test_rejects_symlink_or_junction_to_fake_prod(tmp_path):
    prod_vault, allowed = _make_fake_prod(tmp_path)
    link = allowed / "escape_link"
    created = False
    try:
        link.symlink_to(prod_vault, target_is_directory=True)
        created = True
    except OSError:
        if os.name == "nt":
            # 无管理员权限时 Windows 支持 NTFS 目录联接 (junction)
            r = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(prod_vault)],
                capture_output=True,
                text=True,
            )
            created = r.returncode == 0 and link.exists()
    if not created:
        pytest.skip("environment disallows symlink and junction creation")
    with pytest.raises(iso.IsolationError):
        iso.assert_safe_vault_path(link, allowed_roots=(allowed,), forbidden_roots=(prod_vault,))
    with pytest.raises(iso.IsolationError):
        iso.assert_safe_vault_path(link / "sub", allowed_roots=(allowed,), forbidden_roots=(prod_vault,))


def test_strips_dangerous_env_vars_and_service_discovery(tmp_path):
    prod_vault, allowed = _make_fake_prod(tmp_path)
    dirty = {
        "PATH": os.environ.get("PATH", ""),
        "CV_VAULT": str(prod_vault),
        "CV_VAULT_DIR": str(prod_vault),
        "CV_VAULT_SVC": "http://127.0.0.1:8791",
        "CV_AML_TOKEN": "fake-token",
        "CV_AML_WORKDIR": str(prod_vault),
        "CV_EMBEDDINGS_URL": "http://127.0.0.1:9999",
        "CV_EMBEDDINGS_KEY": "fake-key",
        "CV_LLM_URL": "http://127.0.0.1:9998",
        "CV_REDACT_SECRETS": "1",
        "KEEP_ME": "ok",
    }
    env = iso.make_isolated_env(
        root=allowed / "box",
        vault=allowed / "box" / "vault",
        allowed_roots=(allowed,),
        forbidden_roots=(prod_vault,),
        base_env=dirty,
    )
    for k in ("CV_VAULT", "CV_VAULT_DIR", "CV_AML_TOKEN", "CV_AML_WORKDIR",
              "CV_EMBEDDINGS_URL", "CV_EMBEDDINGS_KEY", "CV_LLM_URL", "CV_REDACT_SECRETS"):
        assert k not in env, f"{k} 应被净化"
    assert env["CV_VAULT_SVC"] == "http://127.0.0.1:1"
    assert env["CV_SERVE_NEG_TTL"] == "0"
    assert env["KEEP_ME"] == "ok"
    assert iso.is_within(Path(env["HOME"]), allowed / "box")
    assert iso.is_within(Path(env["USERPROFILE"]), allowed / "box")


def test_mcp_ignores_existing_prod_serve_json_when_isolated(tmp_path):
    prod_vault, allowed = _make_fake_prod(tmp_path)
    # 模拟“生产”目录已有 serve.json 指向 8791
    (prod_vault / "serve.json").write_text(
        json.dumps({"url": "http://127.0.0.1:8791", "port": 8791}),
        encoding="utf-8",
    )
    with iso.isolated_sandbox(forbidden_roots=(prod_vault,), base_dir=allowed) as sb:
        import mcp_server
        old_svc = mcp_server.SVC_BASE
        old_vault = mcp_server._VAULT
        try:
            mcp_server.SVC_BASE = sb.env["CV_VAULT_SVC"]
            mcp_server._VAULT = sb.vault
            assert mcp_server._resolve_base() == "http://127.0.0.1:1"
        finally:
            mcp_server.SVC_BASE = old_svc
            mcp_server._VAULT = old_vault


def test_valid_temp_vault_and_subprocess_cli_passing(tmp_path):
    prod_vault, allowed = _make_fake_prod(tmp_path)
    sentinel_before = (prod_vault / "vault.db").read_bytes()
    with iso.isolated_sandbox(forbidden_roots=(prod_vault,), base_dir=allowed) as sb:
        cmd = sb.cv_cmd("init")
        assert "--vault" in cmd
        idx = cmd.index("--vault")
        assert iso.is_within(Path(cmd[idx + 1]), allowed)
        r = sb.run_cv("init", extra_env={"CV_VAULT": str(prod_vault)})
        assert r.returncode == 0, r.stderr or r.stdout
        assert (sb.vault / "vault.db").is_file()
        assert (prod_vault / "vault.db").read_bytes() == sentinel_before
        # 验证子进程即使 cwd 在 tmp 外、环境带垃圾 CV_VAULT, 仍只读写显式 --vault
        r2 = sb.run_cv("list")
        assert r2.returncode == 0, r2.stderr or r2.stdout
