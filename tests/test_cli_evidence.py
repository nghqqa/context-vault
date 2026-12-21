"""cv evidence / cv handoff CLI 隔离回归测试 (纯标准库 + tests/_isolation.py)。"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))
sys.path.insert(0, str(REPO_ROOT / "tests"))

import cv  # noqa: E402
from _isolation import isolated_sandbox  # noqa: E402


def _seed_vault(vault: Path) -> dict[str, str]:
    """创建隔离测试 Vault: alpha-app (codex 近期 + claude 近期) 和 beta-api (claude 远期)。"""
    (vault / "snapshots").mkdir(parents=True, exist_ok=True)
    conn = cv.db(vault)
    conn.executescript(cv.SCHEMA)
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    recent_ts = (now - dt.timedelta(days=1)).isoformat().replace("+00:00", "Z")
    old_ts = (now - dt.timedelta(days=45)).isoformat().replace("+00:00", "Z")
    fake_secret = "sk-" + "ProjTestSecretKey9876543210abcd"

    specs = [
        (
            "alpha_codex",
            {
                "capture": {
                    "agent": "codex",
                    "cwd": r"E:\work\alpha-app",
                    "session_ref": "sess-alpha-codex",
                },
                "created_at": recent_ts,
                "conversation": [
                    {
                        "type": "text",
                        "role": "user",
                        "content": "排查 cache_evict_bug 导致 alpha-app 内存持续上涨的根因",
                    },
                    {
                        "type": "text",
                        "role": "assistant",
                        "content": (
                            "根因: LRU 字典未在 TTL 过期时清理条目，已在 cache_evict_bug 修复中增加定期清理并验证单测通过。"
                            f" 测试凭据占位: {fake_secret}"
                        ),
                    },
                ],
                "stats": cv.zero_stats(),
            },
        ),
        (
            "alpha_claude",
            {
                "capture": {
                    "agent": "claude-code",
                    "cwd": r"E:\work\alpha-app",
                    "session_ref": "sess-alpha-claude",
                },
                "created_at": recent_ts,
                "conversation": [
                    {
                        "type": "text",
                        "role": "user",
                        "content": "alpha-app 的 retry_backoff 策略如何配置",
                    },
                    {
                        "type": "text",
                        "role": "assistant",
                        "content": "采用指数退避 retry_backoff 1s/2s/4s，最多 3 次。",
                    },
                ],
                "stats": cv.zero_stats(),
            },
        ),
        (
            "beta_old",
            {
                "capture": {
                    "agent": "claude-code",
                    "cwd": r"E:\work\beta-api",
                    "session_ref": "sess-beta-old",
                },
                "created_at": old_ts,
                "conversation": [
                    {
                        "type": "text",
                        "role": "user",
                        "content": "beta-api 历史记录 cache_evict_bug 临时绕过方案",
                    },
                    {
                        "type": "text",
                        "role": "assistant",
                        "content": "旧版 beta-api 通过重启进程规避 cache_evict_bug 泄漏。",
                    },
                ],
                "stats": cv.zero_stats(),
            },
        ),
    ]

    sids: dict[str, str] = {}
    for key, raw in specs:
        env = cv.build_envelope(raw)
        env["created_at"] = raw["created_at"]
        sid = cv.snapshot_id(env)
        snap_path = vault / "snapshots" / f"{sid}.json"
        cv.atomic_write_text(snap_path, json.dumps(env, ensure_ascii=False))
        cv.register_snapshot(conn, env, sid, snap_path)
        sids[key] = sid
    conn.commit()
    conn.close()
    return sids


def test_cv_evidence_help_and_formats():
    with isolated_sandbox(prefix="cv_cli_ev_") as sb:
        sids = _seed_vault(sb.vault)

        hp = sb.run_cv("evidence", "--help")
        assert hp.returncode == 0, hp.stderr
        for flag in (
            "--project", "--agent", "--since", "--limit", "--budget-tokens",
            "--include-memories", "--include-history", "--redact",
            "--format", "--output", "--force",
        ):
            assert flag in hp.stdout

        # text (default)
        r_txt = sb.run_cv("evidence", "cache_evict_bug", "--project", "alpha-app")
        assert r_txt.returncode == 0, r_txt.stderr
        assert sids["alpha_codex"] in r_txt.stdout
        assert "LRU" in r_txt.stdout

        # json (must be pure JSON, no logs/ANSI)
        r_json = sb.run_cv("evidence", "cache_evict_bug", "--project", "alpha-app", "--format", "json")
        assert r_json.returncode == 0, r_json.stderr
        assert "\x1b[" not in r_json.stdout
        data = json.loads(r_json.stdout)
        assert isinstance(data, dict)
        assert sids["alpha_codex"] in json.dumps(data, ensure_ascii=False)
        assert sids["beta_old"] not in json.dumps(data, ensure_ascii=False)

        # markdown
        r_md = sb.run_cv("evidence", "cache_evict_bug", "--project", "alpha-app", "--format", "markdown")
        assert r_md.returncode == 0, r_md.stderr
        assert "#" in r_md.stdout
        assert sids["alpha_codex"] in r_md.stdout

        # redact secret across text/markdown/json
        secret = "sk-" + "ProjTestSecretKey9876543210abcd"
        for fmt in ("text", "markdown", "json"):
            rr = sb.run_cv("evidence", "cache_evict_bug", "--project", "alpha-app", "--format", fmt, "--redact")
            assert rr.returncode == 0, rr.stderr
            assert secret not in rr.stdout


def test_cv_evidence_filters_zero_match_and_invalid_args():
    with isolated_sandbox(prefix="cv_cli_ev_flt_") as sb:
        sids = _seed_vault(sb.vault)

        # --agent filter
        r_ag = sb.run_cv("evidence", "cache_evict_bug", "--agent", "claude", "--format", "json")
        assert r_ag.returncode == 0, r_ag.stderr
        dump_ag = r_ag.stdout
        assert sids["beta_old"] in dump_ag
        assert sids["alpha_codex"] not in dump_ag

        # --since filter excludes 45d-old beta_old
        r_since = sb.run_cv("evidence", "cache_evict_bug", "--since", "7d", "--format", "json")
        assert r_since.returncode == 0, r_since.stderr
        assert sids["alpha_codex"] in r_since.stdout
        assert sids["beta_old"] not in r_since.stdout

        # zero match
        r_zero = sb.run_cv("evidence", "zzz_nonexistent_token_99999", "--format", "json")
        assert r_zero.returncode == 0, r_zero.stderr
        zdata = json.loads(r_zero.stdout)
        assert isinstance(zdata, dict)
        assert not (zdata.get("evidence") or zdata.get("items") or [])

        # invalid args exit non-zero
        bad_cases = [
            ("evidence", "   "),
            ("evidence", "cache_evict_bug", "--limit", "0"),
            ("evidence", "cache_evict_bug", "--limit", "101"),
            ("evidence", "cache_evict_bug", "--budget-tokens", "64"),
            ("evidence", "cache_evict_bug", "--budget-tokens", "40000"),
        ]
        for args in bad_cases:
            res = sb.run_cv(*args)
            assert res.returncode != 0, f"expected non-zero for {args}, got 0: {res.stdout}"
            assert res.stderr.strip()


def test_cv_evidence_output_refuses_silent_overwrite():
    with isolated_sandbox(prefix="cv_cli_ev_out_") as sb:
        sids = _seed_vault(sb.vault)
        out_file = sb.root / "exports" / "ev.md"

        r1 = sb.run_cv(
            "evidence", "cache_evict_bug", "--project", "alpha-app",
            "--format", "markdown", "--output", str(out_file),
        )
        assert r1.returncode == 0, r1.stderr
        assert out_file.is_file()
        assert sids["alpha_codex"] in out_file.read_text(encoding="utf-8")

        out_file.write_text("KEEP_ME\n", encoding="utf-8")
        r2 = sb.run_cv(
            "evidence", "cache_evict_bug", "--project", "alpha-app",
            "--format", "markdown", "--output", str(out_file),
        )
        assert r2.returncode != 0
        assert "已存在" in r2.stderr or "force" in r2.stderr
        assert out_file.read_text(encoding="utf-8") == "KEEP_ME\n"

        r3 = sb.run_cv(
            "evidence", "cache_evict_bug", "--project", "alpha-app",
            "--format", "markdown", "--output", str(out_file), "--force",
        )
        assert r3.returncode == 0, r3.stderr
        assert sids["alpha_codex"] in out_file.read_text(encoding="utf-8")


def test_cv_handoff_query_id_conflict_and_output():
    with isolated_sandbox(prefix="cv_cli_ho_") as sb:
        sids = _seed_vault(sb.vault)

        # conflict: --id and --query together
        r_cf = sb.run_cv("handoff", "--id", sids["alpha_codex"], "--query", "修复 cache_evict_bug")
        assert r_cf.returncode != 0
        assert "不能同时" in r_cf.stderr

        # --id mode (markdown + json)
        r_id = sb.run_cv("handoff", "--id", sids["alpha_codex"])
        assert r_id.returncode == 0, r_id.stderr
        assert "cache_evict_bug" in r_id.stdout

        r_id_json = sb.run_cv("handoff", "--id", sids["alpha_codex"], "--format", "json")
        assert r_id_json.returncode == 0, r_id_json.stderr
        id_data = json.loads(r_id_json.stdout)
        assert id_data["id"] == sids["alpha_codex"]
        assert isinstance(id_data.get("brief"), str)

        # --query mode (markdown + json + output)
        r_q = sb.run_cv("handoff", "--query", "cache_evict_bug", "--project", "alpha-app")
        assert r_q.returncode == 0, r_q.stderr
        assert sids["alpha_codex"] in r_q.stdout

        r_qj = sb.run_cv(
            "handoff", "--query", "cache_evict_bug", "--project", "alpha-app",
            "--format", "json", "--redact",
        )
        assert r_qj.returncode == 0, r_qj.stderr
        q_data = json.loads(r_qj.stdout)
        assert isinstance(q_data.get("brief"), str)
        secret = "sk-" + "ProjTestSecretKey9876543210abcd"
        assert secret not in r_qj.stdout

        ho_file = sb.root / "handoff.md"
        r_out = sb.run_cv(
            "handoff", "--query", "cache_evict_bug", "--project", "alpha-app",
            "--output", str(ho_file),
        )
        assert r_out.returncode == 0, r_out.stderr
        assert ho_file.is_file() and sids["alpha_codex"] in ho_file.read_text(encoding="utf-8")

        r_no_ow = sb.run_cv(
            "handoff", "--query", "cache_evict_bug", "--project", "alpha-app",
            "--output", str(ho_file),
        )
        assert r_no_ow.returncode != 0
