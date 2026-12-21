"""Skill 上下文预算红线排行、Top 重型项、同领域重叠检测、API/CLI 与零快照扫描测试。"""
from __future__ import annotations

import builtins
import contextlib
from http.client import HTTPConnection
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import cv  # noqa: E402
import cv_skills  # noqa: E402


def _make_skill(base: Path, slug: str, desc: str) -> Path:
    d = base / slug
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {slug}\ndescription: {desc}\n---\n\n# {slug}\n",
        encoding="utf-8",
    )
    return d


class TestCvSkillsAudit(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cv_skills_audit_test_"))
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.vault = self.tmp / "vault"
        (self.vault / "snapshots").mkdir(parents=True)
        # 放一个快照哨兵，确保 P1 budget/library 绝不扫描 vault/snapshots/
        (self.vault / "snapshots" / "cv_sentinel_never_read.json").write_text("{bad json", encoding="utf-8")
        self._patch_home = mock.patch.object(cv, "HOME", self.home)
        self._patch_home.start()
        cv_skills.clear_cache()

    def tearDown(self):
        self._patch_home.stop()
        cv_skills.clear_cache()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_budget_thresholds_all_harnesses(self):
        # Claude: warn 12000 / limit 15000 chars -> 构造 >12000 且 <15000 为 warn
        _make_skill(self.home / ".claude" / "skills", "cl-heavy", "alpha " * 2100)
        # Codex: warn 6400 / limit 8000 chars -> 构造 >=8000 为 over
        _make_skill(self.home / ".codex" / "skills", "cx-huge", "beta " * 1700)
        # Antigravity: warn 3000 / limit 5000 tokens -> 构造 ~3200 tokens 为 warn
        _make_skill(self.home / ".gemini" / "config" / "skills", "ag-mid", "gamma " * 2200)
        # ZCode: 正常小技能 -> ok
        _make_skill(self.home / ".zcode" / "skills", "zc-lite", "tiny helper for linting python code")

        # 断言 budget_report_api 不读取 snapshots 目录下的文件
        real_open = builtins.open

        def _guarded_open(file, *args, **kwargs):
            if "cv_sentinel_never_read" in str(file):
                raise AssertionError(f"P1 审计不应扫描快照文件: {file}")
            return real_open(file, *args, **kwargs)

        with mock.patch("builtins.open", _guarded_open):
            rep = cv_skills.budget_report_api(self.vault, top_n=5, overlap_threshold=0.45)

        by_ag = {h["agent"]: h for h in rep["harnesses"]}
        self.assertEqual(by_ag["claude"]["budget"]["level"], "warn")
        self.assertIn("claude-code#13099", by_ag["claude"]["budget"]["warning_msg"])
        self.assertEqual(by_ag["codex"]["budget"]["level"], "over")
        self.assertIn("默认元数据预算上限", by_ag["codex"]["budget"]["warning_msg"])
        self.assertGreater(by_ag["codex"]["budget"]["over_by"], 0)
        self.assertEqual(by_ag["antigravity"]["budget"]["level"], "warn")
        self.assertEqual(by_ag["zcode"]["budget"]["level"], "ok")
        self.assertEqual(by_ag["zcode"]["budget"]["unit"], "tokens")
        self.assertEqual(by_ag["zcode"]["budget"]["limit"], 5000)

        # 按红线占比降序排行: codex(over) 应排在第一位
        self.assertEqual(rep["harnesses"][0]["agent"], "codex")
        self.assertEqual(rep["summary"]["over_count"], 1)
        self.assertEqual(rep["summary"]["warn_count"], 2)

    def test_top_heavy_and_overlap_detection(self):
        base = self.home / ".zcode" / "skills"
        _make_skill(base, "diagram-maker", "generate architecture flowchart mermaid diagram visualization")
        _make_skill(base, "diagram-builder", "generate architecture flowchart mermaid diagram export")
        _make_skill(base, "sql-backup", "backup sqlite database snapshots incrementally verify checksums " * 6)

        rep = cv_skills.budget_report_api(self.vault, top_n=2, overlap_threshold=0.45)
        zc = next(h for h in rep["harnesses"] if h["agent"] == "zcode")
        self.assertEqual(len(zc["top_heavy"]), 2)
        self.assertEqual(zc["top_heavy"][0]["slug"], "sql-backup")
        self.assertGreater(zc["top_heavy"][0]["share_pct"], zc["top_heavy"][1]["share_pct"])

        self.assertTrue(rep["overlaps"])
        top_ov = rep["overlaps"][0]
        self.assertEqual({top_ov["a"], top_ov["b"]}, {"diagram-maker", "diagram-builder"})
        self.assertIn("mermaid", top_ov["shared_terms"])
        self.assertGreaterEqual(top_ov["score"], 0.45)

    def test_http_budget_route_and_cli(self):
        _make_skill(self.home / ".zcode" / "skills", "audit-one", "kubernetes pod deployment rollout diagnostics")
        _make_skill(self.home / ".zcode" / "skills", "audit-two", "kubernetes pod deployment rollout logs")

        srv, idx = cv.build_vault_server(self.vault, 0)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("GET", "/skills/budget?top=3&overlap=0.4")
            r = c.getresponse()
            data = json.loads(r.read().decode("utf-8"))
            c.close()
            self.assertEqual(r.status, 200)
            self.assertEqual(data["top_n"], 3)
            self.assertEqual(data["summary"]["overlap_pairs"], 1)

            c2 = HTTPConnection("127.0.0.1", port, timeout=5)
            c2.request("GET", "/skills/budget?top=0")
            r2 = c2.getresponse()
            clamped = json.loads(r2.read().decode("utf-8"))
            c2.close()
            self.assertEqual(r2.status, 200)
            self.assertEqual(clamped["top_n"], 1)

            c2b = HTTPConnection("127.0.0.1", port, timeout=5)
            c2b.request("GET", "/skills/budget?top=abc")
            r2b = c2b.getresponse()
            r2b.read()
            c2b.close()
            self.assertEqual(r2b.status, 400)

            c3 = HTTPConnection("127.0.0.1", port, timeout=5)
            c3.request("GET", "/skills/library")
            r3 = c3.getresponse()
            lib = json.loads(r3.read().decode("utf-8"))
            r3.close() if hasattr(r3, "close") else None
            c3.close()
            self.assertEqual(r3.status, 200)
            self.assertEqual(len(lib["harnesses"]), 6)
        finally:
            srv.shutdown()
            srv.server_close()
            idx._close()

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cv.main(["--vault", str(self.vault), "skills", "audit", "--top", "5", "--json"])
        cli_json = json.loads(buf.getvalue())
        self.assertEqual(cli_json["summary"]["total_skills"], 2)
        self.assertIn("usage", cli_json)
        self.assertEqual(cli_json["usage"]["scope_note"], "统计口径：基于 Vault 已入库快照")

    def _init_usage_vault(self):
        conn = cv.db(self.vault)
        conn.executescript(cv.SCHEMA)
        conn.commit()
        conn.close()

    def _write_snap(self, sid: str, agent: str, created_at: str, conversation: list, *,
                    cwd: str = "D:\\work\\app", title: str = "", parent: str = "", migrated_from: str = "") -> Path:
        env = {
            "format_version": "0.1",
            "created_at": created_at,
            "capture": {"agent": agent, "cwd": cwd, "completeness": "full"},
            "conversation": conversation,
            "stats": {},
        }
        fp = self.vault / "snapshots" / f"{sid}.json"
        fp.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
        conn = cv.db(self.vault)
        conn.execute(
            "INSERT OR REPLACE INTO snapshots(id, created_at, agent, cwd, summary_title, path, parent_snapshot, migrated_from) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (sid, created_at, agent, cwd, title, str(fp), parent or None, migrated_from or None),
        )
        conn.commit()
        conn.close()
        return fp

    def test_p2_multiharness_signals_noise_lineage_prefilter_and_watermark(self):
        import datetime as dt
        import os

        self._init_usage_vault()
        now = dt.datetime.now(dt.timezone.utc)
        recent = (now - dt.timedelta(days=2)).isoformat()
        old = (now - dt.timedelta(days=45)).isoformat()

        # 准备已安装 skills: 覆盖 tool_skill, skill_md_read, exec_read, slash_cmd, stale, never_used
        for slug in ("sk-claude", "sk-codex", "sk-agy", "sk-slash", "sk-stale", "sk-dead"):
            _make_skill(self.home / ".zcode" / "skills", slug, f"helper for {slug}")
        for i in range(9):
            _make_skill(self.home / ".zcode" / "skills", f"sk-fan-{i}", f"fanout skill {i}")

        # 1) Claude tool_skill 信号
        self._write_snap("cv_cl_1", "claude-code", recent, [
            {"type": "tool_call", "name": "skill", "arguments": {"name": "sk-claude"}},
        ])
        # 2) Claude -> 迁移副本 (migrated_from=cv_cl_1) 应折叠为 1 次真实触发
        self._write_snap("cv_cl_1_mig", "dsh", recent, [
            {"type": "tool_call", "name": "skill", "arguments": {"name": "sk-claude"}},
        ], migrated_from="cv_cl_1")
        # 3) Codex exec 字符串参数读取 SKILL.md (有效) + 排噪 (git ls-remote / Copy-Item)
        self._write_snap("cv_cx_1", "codex", recent, [
            {"type": "tool_call", "name": "exec", "arguments": r"Get-Content C:\u\.codex\skills\sk-codex\SKILL.md"},
            {"type": "tool_call", "name": "exec", "arguments": r"git ls-remote https://example.com C:\u\.codex\skills\sk-dead\SKILL.md"},
            {"type": "tool_call", "name": "exec", "arguments": r"Copy-Item C:\u\.codex\skills\sk-dead\SKILL.md D:\bak\SKILL.md"},
        ])
        # 4) Antigravity read_file 读取 SKILL.md
        self._write_snap("cv_ag_1", "antigravity", recent, [
            {"type": "tool_call", "name": "read_file", "arguments": {"Path": r"C:\u\.gemini\config\skills\sk-agy\SKILL.md"}},
        ])
        # 5) slash_cmd (默认不计入, include_slash=True 计入)
        self._write_snap("cv_sl_1", "zcode", recent, [
            {"type": "text", "role": "user", "content": "/sk-slash run checks now"},
        ])
        # 6) 45 天前调用 -> 30 天窗口下为 stale, 90 天窗口下为 active_used
        self._write_snap("cv_old_1", "claude-code", old, [
            {"type": "tool_call", "name": "skill", "arguments": {"name": "sk-stale"}},
        ])
        # 7) 噪声会话 A: fan_out > 8
        self._write_snap("cv_noise_fan", "dsh", recent, [
            {"type": "tool_call", "name": "read_file", "arguments": {"Path": rf"C:\u\.zcode\skills\sk-fan-{i}\SKILL.md"}}
            for i in range(9)
        ])
        # 8) 噪声会话 B: maintenance 标题命中 skillctl
        self._write_snap("cv_noise_meta", "zcode", recent, [
            {"type": "tool_call", "name": "skill", "arguments": {"name": "sk-dead"}},
        ], title="调试 skillctl 清单迁移脚本")
        # 9) 无关键标记快照 -> prefilter 必须跳过 json.loads!
        plain_fp = self._write_snap("cv_plain_skip", "zcode", recent, [
            {"type": "text", "role": "user", "content": "hello world write fizzbuzz in python"},
        ])

        real_loads = json.loads
        loads_calls = []

        def _spy_loads(s, *args, **kwargs):
            loads_calls.append(str(s)[:80])
            return real_loads(s, *args, **kwargs)

        with mock.patch("cv_skills_audit.json.loads", _spy_loads):
            st1 = cv_skills.scan_skill_usage(self.vault, rescan=True, batch_limit=4, lookback_days=90)

        self.assertEqual(st1["status"], "ready")
        # cv_plain_skip 与不含 "skill" 标记的 cv_sl_1 均被默认预筛跳过 json.loads
        self.assertEqual(st1["skipped_prefilter"], 2)
        self.assertFalse(any("fizzbuzz" in x for x in loads_calls), "未含标记的快照不应触发 json.loads")
        self.assertEqual(st1["noise_filtered"], 2)

        # 二次增量扫描: 水位未变 -> pending=0
        st2 = cv_skills.scan_skill_usage(self.vault, rescan=False, batch_limit=4, lookback_days=90)
        self.assertEqual(st2["total"], 0)
        self.assertEqual(st2["scanned"], 0)

        # 修改 plain_fp mtime 并加入 skill 调用 -> 增量扫描精准重扫 1 个文件
        future_ts = plain_fp.stat().st_mtime + 10
        plain_fp.write_text(json.dumps({
            "format_version": "0.1", "created_at": recent,
            "capture": {"agent": "zcode", "cwd": "D:\\app"},
            "conversation": [{"type": "tool_call", "name": "skill", "arguments": {"name": "sk-claude"}}],
        }), encoding="utf-8")
        os.utime(plain_fp, (future_ts, future_ts))
        st3 = cv_skills.scan_skill_usage(self.vault, rescan=False, batch_limit=4, lookback_days=90)
        self.assertEqual(st3["total"], 1)
        self.assertEqual(st3["parsed"], 1)

        # 30 天窗口校验
        rep30 = cv_skills.usage_audit_api(self.vault, days=30, include_slash=False)
        self.assertEqual(rep30["scope_note"], "统计口径：基于 Vault 已入库快照")
        self.assertEqual(rep30["noise_filtered"], 2)
        by_s = {x["slug"]: x for x in rep30["skills"]}
        # sk-claude: cv_cl_1 与 cv_cl_1_mig 折叠为 1, 再加修改后的 cv_plain_skip => 2
        self.assertEqual(by_s["sk-claude"]["hits"], 2)
        self.assertEqual(by_s["sk-codex"]["hits"], 1)
        self.assertEqual(by_s["sk-agy"]["hits"], 1)
        self.assertEqual(by_s["sk-dead"]["hits"], 0)
        self.assertEqual(by_s["sk-dead"]["usage_status"], "never_used")
        self.assertTrue(by_s["sk-dead"]["is_zombie"])
        self.assertEqual(by_s["sk-stale"]["usage_status"], "stale")
        self.assertEqual(by_s["sk-slash"]["hits"], 0)
        self.assertEqual(by_s["sk-fan-0"]["hits"], 0)

        # include_slash=True + rescan 触发斜杠命令预筛并计入 /sk-slash (仅 cv_plain_skip 被跳过)
        st_sl = cv_skills.scan_skill_usage(self.vault, rescan=True, batch_limit=4, lookback_days=90, include_slash=True)
        self.assertEqual(st_sl["skipped_prefilter"], 0)  # plain_fp 已被改写含 skill 调用
        rep30_nosl = cv_skills.usage_audit_api(self.vault, days=30, include_slash=False)
        self.assertEqual({x["slug"]: x for x in rep30_nosl["skills"]}["sk-slash"]["hits"], 0)
        rep30_sl = cv_skills.usage_audit_api(self.vault, days=30, include_slash=True)
        by_sl = {x["slug"]: x for x in rep30_sl["skills"]}
        self.assertEqual(by_sl["sk-slash"]["hits"], 1)

        # 90 天窗口下 sk-stale 变为 active_used
        rep90 = cv_skills.usage_audit_api(self.vault, days=90, include_slash=False)
        self.assertEqual({x["slug"]: x for x in rep90["skills"]}["sk-stale"]["usage_status"], "active_used")

        # 僵尸一键归档 + 自动入库 + 可恢复闭环
        ar = cv_skills.archive_skills_api(self.vault, slugs=["sk-dead"], reason="zombie", apply=True)
        self.assertEqual(ar["counts"]["auto_adopted"], 1)
        self.assertFalse((self.home / ".zcode" / "skills" / "sk-dead").exists())
        rs = cv_skills.restore_skills_api(self.vault, slugs=["sk-dead"], apply=True)
        self.assertEqual(rs["items"][0]["action"], "restored")
        self.assertTrue((self.home / ".zcode" / "skills" / "sk-dead" / "SKILL.md").is_file())

        # CLI text 输出包含统计口径与噪声过滤数
        tbuf = io.StringIO()
        with contextlib.redirect_stdout(tbuf):
            cv.main(["--vault", str(self.vault), "skills", "audit", "--days", "30"])
        out_txt = tbuf.getvalue()
        self.assertIn("统计口径：基于 Vault 已入库快照", out_txt)
        self.assertIn("已过滤噪声会话 2 条", out_txt)

    def test_p2_oversized_streaming_and_single_flight_http(self):
        import cv_skills_audit as audit_mod
        import time

        self._init_usage_vault()
        _make_skill(self.home / ".claude" / "skills", "huge-skill", "big file streaming test")
        fp = self._write_snap("cv_big_1", "claude-code", "2026-12-20T00:00:00+00:00", [
            {"type": "tool_call", "name": "skill", "arguments": {"name": "huge-skill"}},
        ])
        # 调低阈值测试超大快照流式正则提取 (不调用 json.loads)
        real_loads = json.loads

        def _forbid_loads(*args, **kwargs):
            raise AssertionError("超大快照不应调用 json.loads")

        with mock.patch.object(audit_mod, "_MAX_FULL_JSON_BYTES", 10), \
                mock.patch("cv_skills_audit.json.loads", _forbid_loads):
            st = cv_skills.scan_skill_usage(self.vault, rescan=True, lookback_days=3650)
        self.assertEqual(st["oversized_streamed"], 1)
        rep = cv_skills.usage_audit_api(self.vault, days=3650)
        self.assertEqual({x["slug"]: x for x in rep["skills"]}["huge-skill"]["hits"], 1)
        self.assertTrue(fp.is_file())

        # HTTP 单飞防重入 + /skills/audit 不阻塞 /skills/library
        entered = threading.Event()
        release = threading.Event()
        orig_scan = audit_mod.scan_skill_usage

        def _slow_scan(*args, **kwargs):
            entered.set()
            release.wait(timeout=3)
            return orig_scan(*args, **kwargs)

        srv, idx = cv.build_vault_server(self.vault, 0)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with mock.patch.object(audit_mod, "scan_skill_usage", _slow_scan):
                c1 = HTTPConnection("127.0.0.1", port, timeout=5)
                c1.request("POST", "/skills/audit/scan", body=b'{"rescan":false}', headers={"Content-Type": "application/json"})
                r1 = c1.getresponse()
                d1 = json.loads(r1.read().decode("utf-8"))
                c1.close()
                self.assertEqual(r1.status, 200)
                self.assertTrue(d1["started"])
                self.assertTrue(entered.wait(timeout=2))

                # 并发第二次触发 -> 单飞拦截 started=False
                c2 = HTTPConnection("127.0.0.1", port, timeout=5)
                c2.request("POST", "/skills/audit/scan", body=b'{"rescan":false}', headers={"Content-Type": "application/json"})
                r2 = c2.getresponse()
                d2 = json.loads(r2.read().decode("utf-8"))
                c2.close()
                self.assertEqual(r2.status, 200)
                self.assertFalse(d2["started"])

                # 扫描期间 /skills/library 与 /skills/audit 仍毫秒级响应
                c3 = HTTPConnection("127.0.0.1", port, timeout=5)
                c3.request("GET", "/skills/library")
                r3 = c3.getresponse()
                r3.read()
                c3.close()
                self.assertEqual(r3.status, 200)

                release.set()
                for _ in range(40):
                    if not audit_mod.get_usage_scan_status(self.vault).get("thread_active"):
                        break
                    time.sleep(0.05)

            c4 = HTTPConnection("127.0.0.1", port, timeout=5)
            c4.request("GET", "/skills/audit?days=3650")
            r4 = c4.getresponse()
            d4 = json.loads(r4.read().decode("utf-8"))
            c4.close()
            self.assertEqual(r4.status, 200)
            self.assertEqual(d4["scope_note"], "统计口径：基于 Vault 已入库快照")
            self.assertEqual(d4["scan"]["status"], "ready")

            # 模拟全新 CLI 进程 (清空内存 _SCAN_STATES): DB 已扫齐时仍应返回 ready 而非 idle
            audit_mod._SCAN_STATES.clear()
            st_fresh = audit_mod.get_usage_scan_status(self.vault)
            self.assertEqual(st_fresh["status"], "ready")
            self.assertFalse(st_fresh["stale"])
        finally:
            release.set()
            srv.shutdown()
            srv.server_close()
            idx._close()
        self.assertIsNotNone(real_loads)


if __name__ == "__main__":
    unittest.main()
