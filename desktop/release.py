#!/usr/bin/env python3
"""End-to-end release runner for Context Vault:
1. Validate version alignment across source, pyproject.toml, release notes & docs/site/index.html;
2. Build dist/ContextVault.exe + dist/SHA256SUMS.txt and run --check / --mcp smoke tests;
3. Push main + annotated tag vX.Y.Z;
4. Publish GitHub Release vX.Y.Z with ContextVault.exe and SHA256SUMS.txt;
5. Wait for GitHub Pages deploy (auto-retrying once on transient deploy-pages artifact race);
6. Sync & checksum-verify https://vault.nghqqa.cn/ via desktop/sync_site.py.

Pure Python 3.9+ stdlib.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DESKTOP = Path(__file__).resolve().parent
ROOT = DESKTOP.parent

EXPECTED_MCP_TOOLS = frozenset({
    "vault_search",
    "vault_context",
    "vault_recent",
    "vault_snapshot",
    "vault_remember",
    "vault_memorize",
    "vault_handoff",
    "vault_stats",
    "vault_evidence",
    "vault_project_list",
    "vault_resume",
    "vault_task_list",
    "vault_task_create",
    "vault_task_update",
    "vault_work_report",
})


def _load_py_modules(pyproject_path: Path | None = None) -> list[str]:
    """复用 desktop/build.py 的唯一解析入口 (避免模块名与第三方 build 包冲突)。"""
    build_path = DESKTOP / "build.py"
    spec = importlib.util.spec_from_file_location("_cv_desktop_build", build_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载构建清单脚本: {build_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.load_py_modules(pyproject_path or (ROOT / "pyproject.toml"))


def list_exe_modules(exe_path: Path) -> set[str]:
    """读取 PyInstaller EXE 的 CArchive/PYZ 目录，返回已打包模块名集合。"""
    from PyInstaller.archive.readers import (
        CArchiveReader,
        PKG_ITEM_PYMODULE,
        PKG_ITEM_PYPACKAGE,
        PKG_ITEM_PYSOURCE,
        PKG_ITEM_PYZ,
    )

    archive = CArchiveReader(str(exe_path))
    found: set[str] = set()
    for name, entry in archive.toc.items():
        typecode = entry[-1]
        if typecode == PKG_ITEM_PYZ:
            pyz = archive.open_embedded_archive(name)
            found.update(str(k) for k in pyz.toc.keys())
        elif typecode in (PKG_ITEM_PYMODULE, PKG_ITEM_PYPACKAGE, PKG_ITEM_PYSOURCE):
            stem = re.sub(r"\.(?:py[co]?)$", "", str(name))
            found.add(stem)
    return found


def check_exe_module_coverage(
    exe_path: Path,
    pyproject_path: Path | None = None,
    *,
    module_names: set[str] | None = None,
) -> list[str]:
    """校验 EXE 成品完整包含 pyproject.toml 中的全部 py-modules，缺失即抛 RuntimeError。"""
    expected = _load_py_modules(pyproject_path or (ROOT / "pyproject.toml"))
    present = list_exe_modules(exe_path) if module_names is None else set(module_names)
    missing = [m for m in expected if m not in present]
    if missing:
        raise RuntimeError(
            f"EXE ({exe_path.name}) 缺少 pyproject.toml 中的 py-modules ({len(missing)} 个): "
            f"{', '.join(missing)}"
        )
    return expected


def _read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _extract_version(path: Path, pattern: str) -> str:
    m = re.search(pattern, _read_text(path), re.MULTILINE)
    if not m:
        raise ValueError(f"无法从 {path} 提取版本号 ({pattern})")
    return m.group(1).strip()


def check_version_alignment(ver: str, *, check_site: bool = True) -> Path:
    cv_v = _extract_version(ROOT / "tools" / "cv.py", r'^VERSION\s*=\s*"([^"]+)"')
    mcp_v = _extract_version(ROOT / "tools" / "mcp_server.py", r'^SERVER_VERSION\s*=\s*"([^"]+)"')
    pyp_v = _extract_version(ROOT / "pyproject.toml", r'^version\s*=\s*"([^"]+)"')
    if not (cv_v == mcp_v == pyp_v == ver):
        raise ValueError(
            f"源码版本号未对齐 --version={ver}: cv={cv_v}, mcp_server={mcp_v}, pyproject={pyp_v}"
        )
    notes = ROOT / "docs" / f"release-notes-v{ver}.md"
    if not notes.is_file():
        raise FileNotFoundError(f"缺少发布说明文件: {notes}")
    if check_site:
        site_html = _read_text(ROOT / "docs" / "site" / "index.html")
        for marker in (f"v{ver}", f'id="v{ver}"'):
            if marker not in site_html:
                raise ValueError(f"docs/site/index.html 缺少 {marker!r}")
        dl_markers = (
            f"releases/download/v{ver}/ContextVault-Setup-v{ver}.exe",
            f"releases/download/v{ver}/ContextVault.exe",
            f"releases/download/v{ver}/ContextVault-app-v{ver}.zip",
        )
        if not any(m in site_html for m in dl_markers):
            raise ValueError(f"docs/site/index.html 缺少 v{ver} 下载链接")
    return notes


def _isolated_smoke_env(sandbox: Path) -> dict[str, str]:
    """为 EXE 发布冒烟构造隔离环境 (不读真实 HOME/配置, 不连生产 8791)。"""
    home = sandbox / "home"
    cfg = sandbox / "config"
    cache = sandbox / "cache"
    tmp = sandbox / "tmp"
    for d in (home, cfg, cache, tmp):
        d.mkdir(parents=True, exist_ok=True)
    env = {
        k: v for k, v in os.environ.items()
        if not k.upper().startswith(("CV_",)) and k.upper() != "HEADROOM_DIR"
    }
    env.update({
        "HOME": str(home),
        "USERPROFILE": str(home),
        "APPDATA": str(cfg),
        "LOCALAPPDATA": str(cache),
        "XDG_CONFIG_HOME": str(cfg),
        "XDG_CACHE_HOME": str(cache),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "TMP": str(tmp),
        "TEMP": str(tmp),
        "TMPDIR": str(tmp),
        "CV_VAULT_SVC": "http://127.0.0.1:1",
        "CV_SERVE_NEG_TTL": "0",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    })
    return env


def smoke_test_exe(ver: str, *, dist_dir: Path | None = None) -> None:
    target_dist = Path(dist_dir).resolve() if dist_dir is not None else (ROOT / "dist")
    exe = target_dist / "ContextVault.exe"
    sums = target_dist / "SHA256SUMS.txt"
    if not exe.is_file() or not sums.is_file():
        raise FileNotFoundError(f"{exe} 或 {sums} 不存在，请先构建")

    covered = check_exe_module_coverage(exe, ROOT / "pyproject.toml")

    with tempfile.TemporaryDirectory(prefix="cv_release_smoke_") as td:
        sandbox = Path(td)
        iso_vault = sandbox / "vault"
        iso_vault.mkdir(parents=True, exist_ok=True)
        iso_env = _isolated_smoke_env(sandbox)

        chk = subprocess.run(
            [str(exe), "--check", "--vault", str(iso_vault), "--port", "0"],
            cwd=str(sandbox),
            env=iso_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        if chk.returncode != 0 or "自检结论: OK" not in chk.stdout:
            raise RuntimeError(f"EXE --check 隔离自检失败 (rc={chk.returncode}): {chk.stdout}\n{chk.stderr}")
        if f"version: {ver}" not in chk.stdout:
            raise RuntimeError(f"EXE --check 版本号不匹配 (期望 {ver}): {chk.stdout}")

        mcp_in = "\n".join([
            json.dumps({
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "release", "version": ver}},
            }),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        ]) + "\n"
        mcp_res = subprocess.run(
            [str(exe), "--mcp", "--vault", str(iso_vault)],
            cwd=str(sandbox),
            env=iso_env,
            input=mcp_in,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
        )
        if mcp_res.returncode != 0:
            raise RuntimeError(f"EXE --mcp 失败 (rc={mcp_res.returncode}): {mcp_res.stderr}")
        frames = [json.loads(ln) for ln in mcp_res.stdout.splitlines() if ln.strip()]
        init_ver = frames[0]["result"]["serverInfo"]["version"]
        tools = frames[1]["result"]["tools"]
        tool_name_list = [t["name"] for t in tools]
        tool_names = set(tool_name_list)
        dups = sorted({n for n in tool_name_list if tool_name_list.count(n) > 1})
        if init_ver != ver or dups or tool_names != EXPECTED_MCP_TOOLS:
            missing = sorted(EXPECTED_MCP_TOOLS - tool_names)
            extra = sorted(tool_names - EXPECTED_MCP_TOOLS)
            raise RuntimeError(
                f"EXE --mcp 元数据异常: version={init_ver}, tools={len(tools)}, "
                f"dups={dups}, missing={missing}, extra={extra}"
            )
    print(f"[release] EXE isolated smoke OK: v{ver}, {exe.stat().st_size:,} bytes, {len(covered)} py-modules, {len(EXPECTED_MCP_TOOLS)} MCP tools")


def smoke_test_runtime(
    ver: str,
    runtime_dir: Path,
    *,
    expect_slot: str | None = None,
) -> None:
    """对固定底座 (--onedir ContextVault.exe + app/versions/<ver>) 执行全隔离冒烟验证。"""
    rt_dir = Path(runtime_dir).resolve()
    exe = rt_dir / "ContextVault.exe"
    if not exe.is_file():
        raise FileNotFoundError(f"底座可执行文件不存在: {exe}")

    # 1) 校验底座 PYZ 不包含任何业务模块（防止旧冻结代码遮蔽热更新槽位）
    biz_mods = set(_load_py_modules(ROOT / "pyproject.toml")) | {"tray_app", "tray_ui"}
    rt_mods = list_exe_modules(exe)
    leaked = sorted(biz_mods & rt_mods)
    if leaked:
        raise RuntimeError(f"底座 EXE 意外冻结了业务模块 ({len(leaked)} 个): {', '.join(leaked[:10])}")

    target_slot = (expect_slot or ver).lstrip("vV")
    with tempfile.TemporaryDirectory(prefix="cv_runtime_smoke_") as td:
        sandbox = Path(td)
        iso_vault = sandbox / "vault"
        iso_vault.mkdir(parents=True, exist_ok=True)
        iso_env = _isolated_smoke_env(sandbox)
        iso_env["CV_RUNTIME_ROOT"] = str(rt_dir)

        info_res = subprocess.run(
            [str(exe), "--runtime-info"],
            cwd=str(sandbox),
            env=iso_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        if info_res.returncode != 0:
            raise RuntimeError(f"底座 --runtime-info 失败 (rc={info_res.returncode}): {info_res.stderr}")
        info = json.loads(info_res.stdout)
        if info.get("pointer", {}).get("active") != target_slot:
            raise RuntimeError(f"底座激活槽位不匹配: got={info.get('pointer')}, expect={target_slot}")

        chk = subprocess.run(
            [str(exe), "--slot", target_slot, "--check", "--vault", str(iso_vault), "--port", "0"],
            cwd=str(sandbox),
            env=iso_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=35,
        )
        if chk.returncode != 0 or "自检结论: OK" not in chk.stdout:
            raise RuntimeError(f"底座 --check 隔离自检失败 (rc={chk.returncode}): {chk.stdout}\n{chk.stderr}")
        if f"version: {target_slot}" not in chk.stdout:
            raise RuntimeError(f"底座 --check 版本号不匹配 (期望 {target_slot}): {chk.stdout}")

        mcp_in = "\n".join([
            json.dumps({
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "release", "version": target_slot}},
            }),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        ]) + "\n"
        mcp_res = subprocess.run(
            [str(exe), "--mcp", "--vault", str(iso_vault)],
            cwd=str(sandbox),
            env=iso_env,
            input=mcp_in,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
        )
        if mcp_res.returncode != 0:
            raise RuntimeError(f"底座 --mcp 失败 (rc={mcp_res.returncode}): {mcp_res.stderr}")
        frames = [json.loads(ln) for ln in mcp_res.stdout.splitlines() if ln.strip()]
        init_ver = frames[0]["result"]["serverInfo"]["version"]
        tools = frames[1]["result"]["tools"]
        tool_name_list = [t["name"] for t in tools]
        tool_names = set(tool_name_list)
        dups = sorted({n for n in tool_name_list if tool_name_list.count(n) > 1})
        if init_ver != target_slot or dups or tool_names != EXPECTED_MCP_TOOLS:
            missing = sorted(EXPECTED_MCP_TOOLS - tool_names)
            extra = sorted(tool_names - EXPECTED_MCP_TOOLS)
            raise RuntimeError(
                f"底座 --mcp 元数据异常: version={init_ver}, tools={len(tools)}, "
                f"dups={dups}, missing={missing}, extra={extra}"
            )
    print(f"[release] Runtime base isolated smoke OK: slot=v{target_slot}, runtime=v{info.get('runtime_version')}, 0 leaked biz modules, {len(EXPECTED_MCP_TOOLS)} MCP tools")


def _write_combined_sha256sums(dist_dir: Path, artifact_paths: list[Path]) -> Path:
    import hashlib
    lines: list[str] = []
    for ap_file in artifact_paths:
        if not ap_file.is_file():
            continue
        h = hashlib.sha256()
        with ap_file.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        lines.append(f"{h.hexdigest().lower()}  {ap_file.name}")
    out = dist_dir / "SHA256SUMS.txt"
    out.write_bytes(("\n".join(lines) + ("\n" if lines else "")).encode("utf-8"))
    return out


def _build_wheel(ver: str, dist_dir: Path) -> Path:
    for pat in ("context_vault-*.whl", "context_vault_mcp-*.whl"):
        for old in dist_dir.glob(pat):
            try:
                old.unlink()
            except OSError:
                pass
    subprocess.run(
        [sys.executable, "-m", "pip", "wheel", str(ROOT), "--no-deps", "--no-build-isolation", "-w", str(dist_dir)],
        cwd=str(ROOT),
        check=True,
    )
    for junk in (ROOT / "build", ROOT / "tools" / "context_vault.egg-info", ROOT / "tools" / "context_vault_mcp.egg-info"):
        if junk.exists():
            import shutil
            shutil.rmtree(junk, ignore_errors=True)
    whl = dist_dir / f"context_vault_mcp-{ver}-py3-none-any.whl"
    if not whl.is_file():
        raise FileNotFoundError(f"Wheel 未生成: {whl}")
    return whl


def ensure_pages_deployed(head_sha: str, wait_sec: int = 90) -> None:
    run_id = None
    deadline = time.monotonic() + max(15, wait_sec)
    while time.monotonic() < deadline:
        runs = json.loads(subprocess.check_output(
            ["gh", "run", "list", "--workflow", "pages.yml", "--limit", "5",
             "--json", "databaseId,headSha,status,conclusion"],
            cwd=str(ROOT), text=True, encoding="utf-8",
        ))
        for r in runs:
            if r.get("headSha") == head_sha:
                run_id = r["databaseId"]
                break
        if run_id is not None:
            break
        time.sleep(2)
    if run_id is None:
        print("[release] 提示: 本次推送未触发 pages.yml (docs/site/** 可能无变更)，跳过 workflow watch")
        return

    w = subprocess.run(["gh", "run", "watch", str(run_id), "--exit-status"], cwd=str(ROOT))
    if w.returncode != 0:
        print(f"[release] Pages run {run_id} 首次失败，自动重跑一次以规避 artifact 瞬时竞态…")
        subprocess.run(["gh", "run", "rerun", str(run_id)], cwd=str(ROOT), check=True)
        time.sleep(2)
        subprocess.run(["gh", "run", "watch", str(run_id), "--exit-status"], cwd=str(ROOT), check=True)
    print(f"[release] GitHub Pages workflow OK (run {run_id})")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Automated Context Vault release & site sync pipeline")
    ap.add_argument("--version", required=True, help="Release semver without leading 'v', e.g. 0.18.0")
    ap.add_argument(
        "--release-kind",
        choices=("legacy", "hot", "full", "transition"),
        default="legacy",
        help="legacy=single EXE; hot=800KB app-bundle + wheel (~2s); full=Setup.exe + app-bundle + wheel; transition=Setup.exe + portable EXE + app-bundle + wheel",
    )
    ap.add_argument("--distpath", default=None, help="Directory holding release artifacts (default: dist/)")
    ap.add_argument("--skip-build", action="store_true", help="Skip pyinstaller build (still smoke-tests dist EXE)")
    ap.add_argument("--no-kill", action="store_true", help="Pass --no-kill to desktop/build.py")
    ap.add_argument("--skip-git", action="store_true", help="Skip clean check, tagging, and git push")
    ap.add_argument("--skip-release", action="store_true", help="Skip gh release create")
    ap.add_argument("--skip-site", action="store_true", help="Skip Pages wait and vault.nghqqa.cn sync")
    ap.add_argument("--wait-pages", type=int, default=90, help="Seconds to wait for GitHub Pages propagation")
    ap.add_argument("--dry-run", action="store_true", help="Run alignment checks only without side effects")
    args = ap.parse_args(argv)

    ver = args.version.lstrip("vV")
    tag = f"v{ver}"
    notes = check_version_alignment(ver, check_site=not args.skip_site)
    print(f"[release] version aligned: {tag}, notes={notes.name}")

    if args.dry_run:
        if not args.skip_site:
            subprocess.run([
                sys.executable, str(DESKTOP / "sync_site.py"),
                "--expect-version", ver, "--dry-run",
            ], cwd=str(ROOT), check=True)
        return 0

    if not args.skip_git:
        branch = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=str(ROOT), text=True
        ).strip()
        if branch != "main":
            raise RuntimeError(f"发版必须在 main 分支执行，当前分支为: {branch!r}")
        dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=str(ROOT), text=True).strip()
        if dirty:
            raise RuntimeError(f"工作区存在未提交改动，请先 commit 再执行发版:\n{dirty}")

    dist_dir = Path(args.distpath).resolve() if args.distpath else (ROOT / "dist")
    dist_dir.mkdir(parents=True, exist_ok=True)
    release_files: list[Path] = []

    if args.release_kind == "legacy":
        if not args.skip_build:
            build_cmd = [sys.executable, str(DESKTOP / "build.py"), "--version", ver, "--distpath", str(dist_dir)]
            if (DESKTOP / "assets" / "icon.ico").is_file():
                build_cmd.append("--no-regen-ico")
            if args.no_kill:
                build_cmd.append("--no-kill")
            subprocess.run(build_cmd, cwd=str(ROOT), check=True)
        smoke_test_exe(ver, dist_dir=dist_dir)
        release_files = [dist_dir / "ContextVault.exe", dist_dir / "SHA256SUMS.txt"]
    else:
        bundle_zip = dist_dir / f"ContextVault-app-v{ver}.zip"
        setup_exe = dist_dir / f"ContextVault-Setup-v{ver}.exe"
        portable_exe = dist_dir / "ContextVault.exe"
        whl_file = dist_dir / f"context_vault_mcp-{ver}-py3-none-any.whl"

        if not args.skip_build:
            if args.release_kind == "hot":
                subprocess.run(
                    [sys.executable, str(DESKTOP / "build.py"), "--mode", "app-bundle", "--version", ver, "--distpath", str(dist_dir), "--no-regen-ico", "--no-sha256"],
                    cwd=str(ROOT), check=True,
                )
            else:
                subprocess.run(
                    [sys.executable, str(DESKTOP / "build.py"), "--mode", "installer", "--version", ver, "--distpath", str(dist_dir), "--no-regen-ico", "--no-sha256"],
                    cwd=str(ROOT), check=True,
                )
                smoke_test_runtime(ver, dist_dir / "ContextVault-runtime" / "ContextVault")
            if args.release_kind == "transition":
                build_cmd = [sys.executable, str(DESKTOP / "build.py"), "--mode", "onefile", "--version", ver, "--distpath", str(dist_dir), "--no-regen-ico", "--no-sha256"]
                if args.no_kill:
                    build_cmd.append("--no-kill")
                subprocess.run(build_cmd, cwd=str(ROOT), check=True)
                smoke_test_exe(ver, dist_dir=dist_dir)
            whl_file = _build_wheel(ver, dist_dir)

        artifacts_for_sum: list[Path] = []
        if args.release_kind in ("full", "transition") and setup_exe.is_file():
            artifacts_for_sum.append(setup_exe)
        if args.release_kind == "transition" and portable_exe.is_file():
            artifacts_for_sum.append(portable_exe)
        if bundle_zip.is_file():
            artifacts_for_sum.append(bundle_zip)
        if whl_file.is_file():
            artifacts_for_sum.append(whl_file)
        sums_path = _write_combined_sha256sums(dist_dir, artifacts_for_sum)
        release_files = [*artifacts_for_sum, sums_path]

    head_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True).strip()
    if not args.skip_git:
        dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=str(ROOT), text=True).strip()
        if dirty:
            raise RuntimeError(f"构建后工作区存在未提交改动，请先清理或提交再执行发版:\n{dirty}")
        has_tag = subprocess.check_output(["git", "tag", "-l", tag], cwd=str(ROOT), text=True).strip()
        if not has_tag:
            subprocess.run(["git", "tag", "-a", tag, "-m", f"Context Vault {tag}"], cwd=str(ROOT), check=True)
        subprocess.run(["git", "push", "origin", "main", tag], cwd=str(ROOT), check=True)

    if not args.skip_release:
        exists = subprocess.run(["gh", "release", "view", tag], cwd=str(ROOT), capture_output=True)
        if exists.returncode != 0:
            subprocess.run([
                "gh", "release", "create", tag,
                *[str(p) for p in release_files],
                "--title", f"Context Vault {tag}",
                "--notes-file", str(notes),
            ], cwd=str(ROOT), check=True)
        else:
            print(f"[release] GitHub Release {tag} 已存在，跳过创建")

    if not args.skip_site:
        if not args.skip_git:
            ensure_pages_deployed(head_sha, wait_sec=args.wait_pages)
        subprocess.run([
            sys.executable, str(DESKTOP / "sync_site.py"),
            "--expect-version", ver,
            "--wait-pages", str(args.wait_pages),
        ], cwd=str(ROOT), check=True)

    print(f"[release] COMPLETE: {tag} (commit {head_sha[:7]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
