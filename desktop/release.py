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
import re
import subprocess
import sys
import time
from pathlib import Path

DESKTOP = Path(__file__).resolve().parent
ROOT = DESKTOP.parent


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


def check_version_alignment(ver: str) -> Path:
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
    site_html = _read_text(ROOT / "docs" / "site" / "index.html")
    for marker in (f"v{ver}", f"releases/download/v{ver}/ContextVault.exe", f'id="v{ver}"'):
        if marker not in site_html:
            raise ValueError(f"docs/site/index.html 缺少 {marker!r}")
    return notes


def smoke_test_exe(ver: str) -> None:
    exe = ROOT / "dist" / "ContextVault.exe"
    sums = ROOT / "dist" / "SHA256SUMS.txt"
    if not exe.is_file() or not sums.is_file():
        raise FileNotFoundError("dist/ContextVault.exe 或 dist/SHA256SUMS.txt 不存在，请先构建")

    covered = check_exe_module_coverage(exe, ROOT / "pyproject.toml")

    chk = subprocess.run([str(exe), "--check"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if chk.returncode != 0 or "自检结论: OK" not in chk.stdout:
        raise RuntimeError(f"EXE --check 自检失败 (rc={chk.returncode}): {chk.stdout}\n{chk.stderr}")

    mcp_in = "\n".join([
        json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "release", "version": ver}},
        }),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
    ]) + "\n"
    mcp_res = subprocess.run(
        [str(exe), "--mcp"], input=mcp_in, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25
    )
    if mcp_res.returncode != 0:
        raise RuntimeError(f"EXE --mcp 失败 (rc={mcp_res.returncode}): {mcp_res.stderr}")
    frames = [json.loads(ln) for ln in mcp_res.stdout.splitlines() if ln.strip()]
    init_ver = frames[0]["result"]["serverInfo"]["version"]
    tools = frames[1]["result"]["tools"]
    if init_ver != ver or len(tools) != 8:
        raise RuntimeError(f"EXE --mcp 元数据异常: version={init_ver}, tools={len(tools)}")
    print(f"[release] EXE smoke OK: v{ver}, {exe.stat().st_size:,} bytes, {len(covered)} py-modules, 8 MCP tools")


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
    ap.add_argument("--version", required=True, help="Release semver without leading 'v', e.g. 0.15.1")
    ap.add_argument("--skip-build", action="store_true", help="Skip pyinstaller build (still smoke-tests dist EXE)")
    ap.add_argument("--skip-git", action="store_true", help="Skip clean check, tagging, and git push")
    ap.add_argument("--skip-release", action="store_true", help="Skip gh release create")
    ap.add_argument("--skip-site", action="store_true", help="Skip Pages wait and vault.nghqqa.cn sync")
    ap.add_argument("--wait-pages", type=int, default=90, help="Seconds to wait for GitHub Pages propagation")
    ap.add_argument("--dry-run", action="store_true", help="Run alignment checks only without side effects")
    args = ap.parse_args(argv)

    ver = args.version.lstrip("vV")
    tag = f"v{ver}"
    notes = check_version_alignment(ver)
    print(f"[release] version aligned: {tag}, notes={notes.name}")

    if args.dry_run:
        if not args.skip_site:
            subprocess.run([
                sys.executable, str(DESKTOP / "sync_site.py"),
                "--expect-version", ver, "--dry-run",
            ], cwd=str(ROOT), check=True)
        return 0

    if not args.skip_build:
        subprocess.run([sys.executable, str(DESKTOP / "build.py"), "--version", ver], cwd=str(ROOT), check=True)
    smoke_test_exe(ver)

    head_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True).strip()
    if not args.skip_git:
        dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=str(ROOT), text=True).strip()
        if dirty:
            raise RuntimeError(f"工作区存在未提交改动，请先 commit 再执行发版:\n{dirty}")
        has_tag = subprocess.check_output(["git", "tag", "-l", tag], cwd=str(ROOT), text=True).strip()
        if not has_tag:
            subprocess.run(["git", "tag", "-a", tag, "-m", f"Context Vault {tag}"], cwd=str(ROOT), check=True)
        subprocess.run(["git", "push", "origin", "main", tag], cwd=str(ROOT), check=True)

    if not args.skip_release:
        exists = subprocess.run(["gh", "release", "view", tag], cwd=str(ROOT), capture_output=True)
        if exists.returncode != 0:
            subprocess.run([
                "gh", "release", "create", tag,
                str(ROOT / "dist" / "ContextVault.exe"),
                str(ROOT / "dist" / "SHA256SUMS.txt"),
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
