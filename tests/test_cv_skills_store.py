"""Vault 中央 Skill 资产库 (SSOT)、矩阵/漂移、安全解绑软链、反向回拉、legacy 导入、归档与 API/CLI 测试。"""
from __future__ import annotations

import contextlib
from http.client import HTTPConnection
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import cv  # noqa: E402
import cv_skills  # noqa: E402


def _make_skill(base: Path, rel: str, content: str, extra_files: dict[str, str] | None = None) -> Path:
    d = base / rel
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(content, encoding="utf-8")
    for k, v in (extra_files or {}).items():
        fp = d / k
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(v, encoding="utf-8")
    return d


def _make_dir_link(link_path: Path, target_dir: Path) -> bool:
    """尽量创建真实 Windows Junction (无管理员权限可用) 或 POSIX symlink。"""
    link_path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link_path), str(target_dir)],
            capture_output=True, text=True,
        )
        return proc.returncode == 0
    try:
        os.symlink(target_dir, link_path, target_is_directory=True)
        return True
    except OSError:
        return False


class TestCvSkillsStore(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cv_skills_store_test_"))
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.vault = self.tmp / "vault"
        (self.vault / "snapshots").mkdir(parents=True)
        self._patch_home = mock.patch.object(cv, "HOME", self.home)
        self._patch_home.start()
        cv_skills.clear_cache()

        # 构造原始不规范 SKILL.md (用于验证入库保留原文)
        self.raw_alpha = (
            "---\nname: Alpha Skill\nversion: 1.0.0\n"
            "description: Alpha helper for testing SSOT store.\n---\n\n# Alpha v1\n"
        )
        _make_skill(
            self.home / ".zcode" / "skills",
            "alpha-skill",
            self.raw_alpha,
            extra_files={"scripts/run.py": "print('alpha')\n"},
        )
        _make_skill(
            self.home / ".claude" / "skills",
            "beta-skill",
            "---\nname: beta-skill\ndescription: Beta helper skill.\n---\n\n# Beta v1\n",
        )

    def tearDown(self):
        self._patch_home.stop()
        cv_skills.clear_cache()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_adopt_preserves_raw_and_budget_defaults(self):
        dry = cv_skills.adopt_skills_api(self.vault, source="zcode", apply=False)
        self.assertFalse(dry["applied"])
        self.assertEqual(dry["counts"]["adopted"], 1)
        self.assertFalse((self.vault / "skills" / "store").exists())

        res = cv_skills.adopt_skills_api(self.vault, source="zcode", apply=True)
        self.assertTrue(res["applied"])
        self.assertEqual(res["counts"]["adopted"], 1)

        # 验证 Vault 中央库保留原始未规范化的 SKILL.md 且源端完好
        store_md = (self.vault / "skills" / "store" / "alpha-skill" / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(store_md, self.raw_alpha)
        src_md = (self.home / ".zcode" / "skills" / "alpha-skill" / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(src_md, self.raw_alpha)

        # 验证确认后的默认预算红线阈值
        m = cv_skills.load_skill_manifest(self.vault)
        self.assertEqual(m["budgets"]["claude"]["warn"], 12000)
        self.assertEqual(m["budgets"]["claude"]["limit"], 15000)
        self.assertEqual(m["budgets"]["codex"]["warn"], 6400)
        self.assertEqual(m["budgets"]["codex"]["limit"], 8000)
        self.assertEqual(m["budgets"]["antigravity"]["warn"], 3000)
        self.assertEqual(m["budgets"]["antigravity"]["limit"], 5000)
        self.assertEqual(m["budgets"]["zcode"]["warn"], 3000)
        self.assertEqual(m["budgets"]["zcode"]["limit"], 5000)
        self.assertIn("alpha-skill", m["harnesses"]["zcode"]["enabled"])

    def test_matrix_drift_sync_prune_and_rollback(self):
        cv_skills.adopt_skills_api(self.vault, source="zcode", apply=True)
        # 在 manifest 中启用 claude / antigravity, 并检查矩阵能看见全部 7 端与 unmanaged beta-skill
        cv_skills.toggle_manifest_skill_api(self.vault, slug="alpha-skill", harness="claude", enabled=True)
        cv_skills.toggle_manifest_skill_api(self.vault, slug="alpha-skill", harness="antigravity", enabled=True)

        mx = cv_skills.build_skill_matrix_api(self.vault)
        self.assertEqual(len(mx["harnesses"]), 7)
        by_slug = {r["slug"]: r for r in mx["rows"]}
        self.assertEqual(by_slug["alpha-skill"]["cells"]["zcode"]["state"], "synced")
        self.assertEqual(by_slug["alpha-skill"]["cells"]["claude"]["state"], "missing")
        self.assertEqual(by_slug["beta-skill"]["status"], "unmanaged")
        self.assertEqual(by_slug["beta-skill"]["cells"]["claude"]["state"], "unmanaged")

        # sync dry-run -> apply
        dry = cv_skills.sync_skills_api(self.vault, harness="claude", apply=False)
        self.assertFalse(dry["applied"])
        self.assertEqual(dry["counts"]["synced"], 1)
        self.assertFalse((self.home / ".claude" / "skills" / "alpha-skill").exists())

        sy = cv_skills.sync_skills_api(self.vault, harness="claude", apply=True)
        self.assertEqual(sy["counts"]["synced"], 1)
        claude_md = self.home / ".claude" / "skills" / "alpha-skill" / "SKILL.md"
        self.assertTrue(claude_md.is_file())
        # 二次 sync 哈希一致跳过
        sy2 = cv_skills.sync_skills_api(self.vault, harness="claude", apply=True)
        self.assertEqual(sy2["counts"]["skipped_identical"], 1)
        self.assertEqual(sy2["counts"]["synced"], 0)

        # 制造 claude 实盘 disk_ahead 漂移
        future_ts = time.time() + 10
        claude_md.write_text("---\nname: alpha-skill\ndescription: Alpha updated on disk.\n---\n\n# Alpha v2 disk\n", encoding="utf-8")
        os.utime(claude_md, (future_ts, future_ts))

        mx2 = cv_skills.build_skill_matrix_api(self.vault)
        cell_cl = next(r for r in mx2["rows"] if r["slug"] == "alpha-skill")["cells"]["claude"]
        self.assertEqual(cell_cl["state"], "drift")
        self.assertEqual(cell_cl["drift_dir"], "disk_ahead")

        # 默认 conflict=skip 不覆盖磁盘改动
        sk_res = cv_skills.sync_skills_api(self.vault, harness="claude", conflict="skip", apply=True)
        self.assertEqual(sk_res["counts"]["skipped_conflict"], 1)
        self.assertIn("Alpha v2 disk", claude_md.read_text(encoding="utf-8"))

        # overwrite 先备份再覆盖，并可回滚
        ow_res = cv_skills.sync_skills_api(self.vault, harness="claude", conflict="overwrite", apply=True)
        self.assertEqual(ow_res["counts"]["overwritten"], 1)
        self.assertIn("claude", ow_res["backups"])
        self.assertIn("# Alpha v1", claude_md.read_text(encoding="utf-8"))

        rb = cv_skills.rollback_skill_backup_api(self.vault, ow_res["backups"]["claude"], apply=True)
        self.assertEqual(rb["restored"], 1)
        self.assertIn("Alpha v2 disk", claude_md.read_text(encoding="utf-8"))

        # inspect_vault_skill_api diff
        ins = cv_skills.inspect_vault_skill_api(self.vault, "alpha-skill", target="claude")
        self.assertEqual(ins["target_status"], "drift")
        self.assertTrue(any("Alpha v2 disk" in ln for ln in ins["diff_lines"]))

        # prune 移除 claude 下未纳管的 beta-skill (先备份可回滚)
        pr = cv_skills.sync_skills_api(self.vault, harness="claude", conflict="skip", prune=True, apply=True)
        self.assertEqual(pr["counts"]["pruned"], 1)
        self.assertFalse((self.home / ".claude" / "skills" / "beta-skill").exists())
        cv_skills.rollback_skill_backup_api(self.vault, pr["backups"]["claude"], apply=True)
        self.assertTrue((self.home / ".claude" / "skills" / "beta-skill" / "SKILL.md").is_file())

    def test_symlink_junction_detected_and_replaced_safely(self):
        cv_skills.adopt_skills_api(self.vault, source="zcode", apply=True)
        cv_skills.toggle_manifest_skill_api(self.vault, slug="alpha-skill", harness="codex", enabled=True)

        external_src = self.tmp / "junction_target_alpha"
        _make_skill(external_src.parent, external_src.name, self.raw_alpha)
        link_dst = self.home / ".codex" / "skills" / "alpha-skill"
        if not _make_dir_link(link_dst, external_src):
            self.skipTest("当前环境不支持创建 Junction/symlink")

        self.assertTrue(cv_skills._is_reparse_or_symlink(link_dst))
        mx = cv_skills.build_skill_matrix_api(self.vault)
        cell = next(r for r in mx["rows"] if r["slug"] == "alpha-skill")["cells"]["codex"]
        self.assertTrue(cell["is_link"])
        self.assertEqual(mx["counts"]["symlinks"], 1)

        # sync 自动把 Junction 替换为真实目录，且源目录内容完好无损
        sy = cv_skills.sync_skills_api(self.vault, harness="codex", apply=True)
        self.assertEqual(sy["counts"]["replaced_link"], 1)
        self.assertFalse(cv_skills._is_reparse_or_symlink(link_dst))
        self.assertTrue((link_dst / "SKILL.md").is_file())
        self.assertTrue((external_src / "SKILL.md").is_file())
        self.assertEqual((external_src / "SKILL.md").read_text(encoding="utf-8"), self.raw_alpha)

    def test_pull_from_external_and_disk_ahead_with_store_rollback(self):
        ext_dir = self.tmp / "ext_qiu_resume"
        _make_skill(ext_dir.parent, ext_dir.name, "---\nname: qiu-resume\ndescription: Resume v1.\n---\n\n# V1\n")

        # 准备 legacy manifest 导入 external
        legacy_dir = self.home / ".agents"
        store_dir = legacy_dir / "skills_store"
        _make_skill(store_dir, "legacy-one", "---\nname: legacy-one\ndescription: From legacy store.\n---\n\n# L1\n")
        lmanifest = legacy_dir / "skills_manifest.json"
        lmanifest.write_text(json.dumps({
            "store": str(store_dir),
            "external": {"qiu-resume": str(ext_dir)},
            "harnesses": {
                "agy": {"dir": str(self.home / ".gemini" / "config" / "skills"), "skills": ["qiu-resume", "legacy-one"]},
                "codex": {"dir": str(self.home / ".codex" / "skills"), "skills": ["qiu-resume", "ghost-missing"]},
                "gemini": {"dir": str(self.home / ".gemini" / "skills"), "skills": ["qiu-resume"]},
                "unknown_cli": {"dir": str(self.home / ".unknown" / "skills"), "skills": ["qiu-resume"]},
            },
        }), encoding="utf-8")

        dry = cv_skills.import_legacy_manifest_api(self.vault, apply=False)
        self.assertEqual(dry["counts"]["imported"], 2)
        self.assertEqual([s["name"] for s in dry["skipped_harnesses"]], ["unknown_cli"])
        self.assertEqual(dry["counts"]["missing_enabled"], 1)
        self.assertEqual(dry["mapped_harnesses"]["gemini"], ["qiu-resume"])

        imp = cv_skills.import_legacy_manifest_api(self.vault, apply=True)
        self.assertEqual(imp["counts"]["imported"], 2)
        m = cv_skills.load_skill_manifest(self.vault)
        self.assertEqual(m["skills"]["qiu-resume"]["origin"]["type"], "external")
        self.assertEqual(m["skills"]["qiu-resume"]["origin"]["path"], str(ext_dir))
        self.assertEqual(m["harnesses"]["antigravity"]["enabled"], ["legacy-one", "qiu-resume"])
        self.assertEqual(m["harnesses"]["codex"]["enabled"], ["qiu-resume"])
        self.assertEqual(m["harnesses"]["gemini"]["enabled"], ["qiu-resume"])
        # 原 .agents 目录完好
        self.assertTrue((store_dir / "legacy-one" / "SKILL.md").is_file())

        # 修改 external 目录 -> 矩阵标 origin_ahead -> pull 刷新 Vault 并支持回滚 Vault 副本
        ext_md = ext_dir / "SKILL.md"
        future = time.time() + 10
        ext_md.write_text("---\nname: qiu-resume\ndescription: Resume v2 updated.\n---\n\n# V2\n", encoding="utf-8")
        os.utime(ext_md, (future, future))

        mx = cv_skills.build_skill_matrix_api(self.vault)
        qrow = next(r for r in mx["rows"] if r["slug"] == "qiu-resume")
        self.assertEqual(qrow["external_status"], "origin_ahead")
        self.assertEqual(mx["counts"]["external_ahead"], 1)

        ins_ext = cv_skills.inspect_vault_skill_api(self.vault, "qiu-resume", target="origin")
        self.assertEqual(ins_ext["target_status"], "drift")

        pl = cv_skills.pull_skills_api(self.vault, slugs=["qiu-resume"], from_source="auto", apply=True)
        self.assertEqual(pl["counts"]["pulled"], 1)
        self.assertIsNotNone(pl["backup_id"])
        vault_md = self.vault / "skills" / "store" / "qiu-resume" / "SKILL.md"
        self.assertIn("# V2", vault_md.read_text(encoding="utf-8"))

        # 回滚 vault_store 备份并刷新 manifest 摘要
        rb = cv_skills.rollback_skill_backup_api(self.vault, pl["backup_id"], apply=True)
        self.assertEqual(rb["restored"], 1)
        self.assertIn("# V1", vault_md.read_text(encoding="utf-8"))
        m2 = cv_skills.load_skill_manifest(self.vault)
        dig_v1, _, _ = cv_skills._dir_digest(vault_md.parent)
        self.assertEqual(m2["skills"]["qiu-resume"]["digest"], dig_v1)

        # 测试多端互不一致时 auto pull 报 ambiguous_conflict
        cv_skills.sync_skills_api(self.vault, harness="antigravity", selected=["legacy-one"], apply=True)
        cv_skills.toggle_manifest_skill_api(self.vault, slug="legacy-one", harness="claude", enabled=True)
        cv_skills.sync_skills_api(self.vault, harness="claude", selected=["legacy-one"], apply=True)
        a_md = self.home / ".gemini" / "config" / "skills" / "legacy-one" / "SKILL.md"
        c_md = self.home / ".claude" / "skills" / "legacy-one" / "SKILL.md"
        a_md.write_text("---\nname: legacy-one\ndescription: A mod\n---\n\n# A\n", encoding="utf-8")
        c_md.write_text("---\nname: legacy-one\ndescription: C mod\n---\n\n# C\n", encoding="utf-8")
        os.utime(a_md, (future, future))
        os.utime(c_md, (future, future))
        amb = cv_skills.pull_skills_api(self.vault, slugs=["legacy-one"], from_source="auto", apply=False)
        self.assertEqual(amb["counts"]["skipped_ambiguous"], 1)
        # 显式指定 --from claude 可精确回拉
        pl_cl = cv_skills.pull_skills_api(self.vault, slugs=["legacy-one"], from_source="claude", apply=True)
        self.assertEqual(pl_cl["counts"]["pulled"], 1)
        self.assertIn("# C", (self.vault / "skills" / "store" / "legacy-one" / "SKILL.md").read_text(encoding="utf-8"))

    def test_archive_restore_and_toggle_guard(self):
        cv_skills.adopt_skills_api(self.vault, source="zcode", apply=True)
        cv_skills.toggle_manifest_skill_api(self.vault, slug="alpha-skill", harness="claude", enabled=True)
        cv_skills.sync_skills_api(self.vault, harness="claude", apply=True)

        # archive dry-run
        dry = cv_skills.archive_skills_api(self.vault, slugs=["alpha-skill"], reason="unused", apply=False)
        self.assertEqual(dry["counts"]["removed_copies"], 2)
        self.assertTrue((self.home / ".zcode" / "skills" / "alpha-skill").exists())

        ar = cv_skills.archive_skills_api(self.vault, slugs=["alpha-skill"], reason="unused", apply=True)
        self.assertEqual(ar["counts"]["removed_copies"], 2)
        self.assertEqual(ar["counts"]["kept_in_vault"], 1)
        self.assertFalse((self.home / ".zcode" / "skills" / "alpha-skill").exists())
        self.assertFalse((self.home / ".claude" / "skills" / "alpha-skill").exists())
        # Vault 本体仍保留
        self.assertTrue((self.vault / "skills" / "store" / "alpha-skill" / "SKILL.md").is_file())
        self.assertIn("zcode", ar["backups"])
        self.assertIn("claude", ar["backups"])

        # 归档状态不允许直接 toggle 启用
        with self.assertRaises(ValueError):
            cv_skills.toggle_manifest_skill_api(self.vault, slug="alpha-skill", harness="codex", enabled=True)

        # restore dry-run 不动盘，但显示将恢复到 zcode + claude
        rdry = cv_skills.restore_skills_api(self.vault, slugs=["alpha-skill"], apply=False)
        self.assertEqual(sorted(rdry["items"][0]["harnesses"]), ["claude", "zcode"])
        self.assertFalse((self.home / ".claude" / "skills" / "alpha-skill").exists())

        # restore apply 恢复 manifest 并真实拷贝回归档前各端
        rres = cv_skills.restore_skills_api(self.vault, slugs=["alpha-skill"], apply=True)
        self.assertEqual(rres["items"][0]["action"], "restored")
        self.assertTrue((self.home / ".zcode" / "skills" / "alpha-skill" / "SKILL.md").is_file())
        self.assertTrue((self.home / ".claude" / "skills" / "alpha-skill" / "SKILL.md").is_file())

    def test_http_p0_routes_and_cli(self):
        srv, idx = cv.build_vault_server(self.vault, 0)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            def _req(method: str, path: str, payload: dict | None = None):
                c = HTTPConnection("127.0.0.1", port, timeout=5)
                if payload is not None:
                    c.request(method, path, body=json.dumps(payload).encode("utf-8"),
                              headers={"Content-Type": "application/json"})
                else:
                    c.request(method, path)
                r = c.getresponse()
                txt = r.read().decode("utf-8")
                c.close()
                return r.status, json.loads(txt)

            sc, ad = _req("POST", "/skills/adopt", {"source": "zcode", "apply": True})
            self.assertEqual(sc, 200)
            self.assertEqual(ad["counts"]["adopted"], 1)

            sc, tg = _req("POST", "/skills/manifest/toggle", {"slug": "alpha-skill", "harness": "codex", "enabled": True})
            self.assertEqual(sc, 200)
            self.assertTrue(tg["enabled"])

            sc, lib = _req("GET", "/skills/library")
            self.assertEqual(sc, 200)
            self.assertEqual(len(lib["harnesses"]), 7)
            self.assertTrue(any(r["slug"] == "alpha-skill" for r in lib["rows"]))

            sc, sy = _req("POST", "/skills/sync", {"harness": "codex", "apply": True})
            self.assertEqual(sc, 200)
            self.assertEqual(sy["counts"]["synced"], 1)

            sc, ins = _req("GET", "/skills/vault/inspect?slug=alpha-skill&target=codex")
            self.assertEqual(sc, 200)
            self.assertEqual(ins["target_status"], "identical")

            sc, ar = _req("POST", "/skills/archive", {"slugs": ["alpha-skill"], "reason": "http-test", "apply": True})
            self.assertEqual(sc, 200)
            self.assertEqual(ar["counts"]["archived"], 1)

            sc, rs = _req("POST", "/skills/restore", {"slugs": ["alpha-skill"], "apply": True})
            self.assertEqual(sc, 200)
            self.assertEqual(rs["items"][0]["action"], "restored")
        finally:
            srv.shutdown()
            srv.server_close()
            idx._close()

        # CLI smoke test (matrix --json)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cv.main(["--vault", str(self.vault), "skills", "matrix", "--json"])
        cli_data = json.loads(buf.getvalue())
        self.assertEqual(cli_data["counts"]["active"], 1)

    def test_archive_unmanaged_auto_adopts_and_is_restorable(self):
        # beta-skill 仅存在 ~/.claude/skills/，尚未入库 Vault store/
        claude_beta = self.home / ".claude" / "skills" / "beta-skill" / "SKILL.md"
        orig_beta = claude_beta.read_text(encoding="utf-8")

        dry = cv_skills.archive_skills_api(self.vault, slugs=["beta-skill"], reason="cleanup", apply=False)
        self.assertEqual(dry["counts"]["auto_adopted"], 1)
        self.assertEqual(dry["counts"]["kept_in_vault"], 1)
        self.assertFalse((self.vault / "skills" / "store" / "beta-skill").exists())
        self.assertTrue(claude_beta.is_file())

        ar = cv_skills.archive_skills_api(self.vault, slugs=["beta-skill"], reason="cleanup", apply=True)
        self.assertEqual(ar["counts"]["auto_adopted"], 1)
        self.assertEqual(ar["counts"]["kept_in_vault"], 1)
        self.assertEqual(ar["counts"]["missing_in_vault"], 0)
        self.assertFalse(claude_beta.exists())
        store_beta = self.vault / "skills" / "store" / "beta-skill" / "SKILL.md"
        self.assertTrue(store_beta.is_file())
        self.assertEqual(store_beta.read_text(encoding="utf-8"), orig_beta)

        # 确保必然可 restore 回到原端
        rs = cv_skills.restore_skills_api(self.vault, slugs=["beta-skill"], apply=True)
        self.assertEqual(rs["items"][0]["action"], "restored")
        self.assertTrue(claude_beta.is_file())
        self.assertEqual(claude_beta.read_text(encoding="utf-8"), orig_beta)

        # Vault 与各端都不存在 -> 拒绝归档，避免出现不可恢复的幽灵归档记录
        with self.assertRaises(ValueError):
            cv_skills.archive_skills_api(self.vault, slugs=["ghost-skill"], apply=True)

        # 未入库且多端内容分歧 -> 拒绝归档并提示先 adopt --from
        _make_skill(
            self.home / ".claude" / "skills", "split-skill",
            "---\nname: split-skill\ndescription: Claude version.\n---\n\n# C\n",
        )
        _make_skill(
            self.home / ".codex" / "skills", "split-skill",
            "---\nname: split-skill\ndescription: Codex version.\n---\n\n# X\n",
        )
        with self.assertRaises(ValueError) as ctx:
            cv_skills.archive_skills_api(self.vault, slugs=["split-skill"], apply=True)
        self.assertIn("adopt", str(ctx.exception))
        self.assertTrue((self.home / ".claude" / "skills" / "split-skill" / "SKILL.md").is_file())

    def test_manifest_load_inside_writer_lock(self):
        import cv_skills_store

        # 准备 legacy manifest 供 import_legacy 测试
        legacy_dir = self.home / ".agents"
        lstore = legacy_dir / "skills_store"
        _make_skill(lstore, "lg-lock", "---\nname: lg-lock\ndescription: lock test.\n---\n\n# L\n")
        (legacy_dir / "skills_manifest.json").write_text(
            json.dumps({"store": str(lstore), "harnesses": {"codex": {"skills": ["lg-lock"]}}}),
            encoding="utf-8",
        )

        orig_lock = cv_skills_store._writer_lock
        orig_load = cv_skills_store.load_skill_manifest
        state = {"depth": 0, "loads_in": 0, "loads_out": 0}

        @contextlib.contextmanager
        def _tracked_lock(path):
            state["depth"] += 1
            try:
                with orig_lock(path):
                    yield
            finally:
                state["depth"] -= 1

        def _tracked_load(vault):
            if state["depth"] > 0:
                state["loads_in"] += 1
            else:
                state["loads_out"] += 1
            return orig_load(vault)

        def _assert_inside(label, fn):
            state["loads_in"] = 0
            state["loads_out"] = 0
            fn()
            self.assertGreater(state["loads_in"], 0, f"{label}: 未在 writer_lock 内调用 load_skill_manifest")
            self.assertEqual(state["loads_out"], 0, f"{label}: 在 writer_lock 外调用了 load_skill_manifest")

        with mock.patch.object(cv_skills_store, "_writer_lock", _tracked_lock), \
                mock.patch.object(cv_skills_store, "load_skill_manifest", _tracked_load):
            _assert_inside("adopt", lambda: cv_skills.adopt_skills_api(self.vault, source="zcode", apply=True))
            _assert_inside("import_legacy", lambda: cv_skills.import_legacy_manifest_api(self.vault, apply=True))
            _assert_inside("pull", lambda: cv_skills.pull_skills_api(self.vault, slugs=["alpha-skill"], from_source="zcode", apply=True))
            _assert_inside("sync", lambda: cv_skills.sync_skills_api(self.vault, harness="codex", apply=True))
            _assert_inside("archive", lambda: cv_skills.archive_skills_api(self.vault, slugs=["alpha-skill"], apply=True))
            _assert_inside("restore", lambda: cv_skills.restore_skills_api(self.vault, slugs=["alpha-skill"], apply=True))

    def test_gemini_shared_layer_replace_enabled_and_external_sync_refresh(self):
        """验证 Gemini CLI 纳管/同步、~/.agents/skills 共享层识别、replace_enabled 替换对齐与 external 自动刷新分发。"""
        ext_dir = self.tmp / "ext_private_resume"
        _make_skill(ext_dir.parent, ext_dir.name, "---\nname: qiu-resume\ndescription: Resume v1.\n---\n\n# V1\n")
        shared_dir = self.home / ".agents" / "skills"
        _make_skill(shared_dir, "douyin-interest-card-cli", "---\nname: douyin-interest-card-cli\ndescription: Douyin shared skill.\n---\n\n# Shared\n")

        # 1. legacy 导入（含 gemini 与 external），随后修改 legacy 启用列表并用 replace_enabled=True 精确替换
        legacy_dir = self.home / ".agents"
        store_dir = legacy_dir / "skills_store"
        _make_skill(store_dir, "extra-old", "---\nname: extra-old\ndescription: Old skill.\n---\n\n# Old\n")
        lmanifest = legacy_dir / "skills_manifest.json"
        lmanifest.write_text(json.dumps({
            "store": str(store_dir),
            "external": {"qiu-resume": str(ext_dir)},
            "harnesses": {
                "gemini": {"dir": str(self.home / ".gemini" / "skills"), "skills": ["qiu-resume", "extra-old"]},
                "agy": {"dir": str(self.home / ".gemini" / "config" / "skills"), "skills": ["qiu-resume", "extra-old"]},
            },
        }), encoding="utf-8")
        cv_skills.import_legacy_manifest_api(self.vault, apply=True)
        self.assertEqual(cv_skills.load_skill_manifest(self.vault)["harnesses"]["gemini"]["enabled"], ["extra-old", "qiu-resume"])

        # 收缩 legacy 启用项，replace_enabled=True 应移除 extra-old 而不残留僵尸启用
        lmanifest.write_text(json.dumps({
            "store": str(store_dir),
            "external": {"qiu-resume": str(ext_dir)},
            "harnesses": {
                "gemini": {"dir": str(self.home / ".gemini" / "skills"), "skills": ["qiu-resume"]},
                "agy": {"dir": str(self.home / ".gemini" / "config" / "skills"), "skills": ["qiu-resume"]},
            },
        }), encoding="utf-8")
        cv_skills.import_legacy_manifest_api(self.vault, overwrite=True, replace_enabled=True, apply=True)
        m = cv_skills.load_skill_manifest(self.vault)
        self.assertEqual(m["harnesses"]["gemini"]["enabled"], ["qiu-resume"])
        self.assertEqual(m["harnesses"]["antigravity"]["enabled"], ["qiu-resume"])

        # 2. 同步到 gemini 与 antigravity；随后修改 external 源，验证 sync(refresh_external=True) 自动先刷新 store 再分发
        sy1 = cv_skills.sync_skills_api(self.vault, harness="gemini", apply=True)
        self.assertEqual(sy1["counts"]["synced"], 1)
        gem_md = self.home / ".gemini" / "skills" / "qiu-resume" / "SKILL.md"
        self.assertIn("# V1", gem_md.read_text(encoding="utf-8"))

        future = time.time() + 10
        ext_md = ext_dir / "SKILL.md"
        ext_md.write_text("---\nname: qiu-resume\ndescription: Resume v2 external.\n---\n\n# V2 EXT\n", encoding="utf-8")
        os.utime(ext_md, (future, future))

        sy2 = cv_skills.sync_skills_api(self.vault, harness="gemini", conflict="overwrite", refresh_external=True, apply=True)
        self.assertEqual(sy2["counts"]["refreshed_external"], 1)
        self.assertEqual(sy2["counts"]["overwritten"], 1)
        self.assertIn("# V2 EXT", (self.vault / "skills" / "store" / "qiu-resume" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("# V2 EXT", gem_md.read_text(encoding="utf-8"))

        # 3. 验证 ~/.agents/skills 共享层在 Antigravity 列显示 state=shared 并计入预算，但不污染独立目录
        mx = cv_skills.build_skill_matrix_api(self.vault)
        self.assertEqual(mx["shared_count"], 1)
        by_slug = {r["slug"]: r for r in mx["rows"]}
        dy = by_slug["douyin-interest-card-cli"]
        self.assertTrue(dy["shared_global"])
        self.assertEqual(dy["cells"]["antigravity"]["state"], "shared")
        self.assertTrue(dy["cells"]["antigravity"]["via_shared"])
        self.assertEqual(dy["cells"]["gemini"]["state"], "off")
        agy_h = next(h for h in mx["harnesses"] if h["agent"] == "antigravity")
        self.assertEqual(agy_h["shared_count"], 1)
        self.assertGreater(agy_h["prompt_tokens"], 0)
        self.assertFalse((self.home / ".gemini" / "config" / "skills" / "douyin-interest-card-cli").exists())


if __name__ == "__main__":
    unittest.main()
