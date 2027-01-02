#!/usr/bin/env python3
"""Sync all docs/site/ static assets (index.html, robots.txt, sitemap.xml, og-image.png, etc.)
to the self-hosted Nginx server (vault.nghqqa.cn) and verify both live endpoints
(Nginx + GitHub Pages).

Pure Python 3.9+ stdlib. Target SSH host must be provided via --host or CV_SITE_HOST.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import os
import posixpath
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DESKTOP = Path(__file__).resolve().parent
ROOT = DESKTOP.parent
DEFAULT_LOCAL_HTML = ROOT / "docs" / "site" / "index.html"
DEFAULT_HOST = os.environ.get("CV_SITE_HOST", "").strip()
DEFAULT_REMOTE_PATH = os.environ.get("CV_SITE_REMOTE_PATH", "/var/www/vault-website/index.html")
DEFAULT_SITE_URL = os.environ.get("CV_SITE_URL", "https://vault.nghqqa.cn/")
DEFAULT_PAGES_URL = os.environ.get("CV_PAGES_URL", "https://nghqqa.github.io/context-vault/")

TEXT_SUFFIXES = {".html", ".htm", ".txt", ".xml", ".css", ".js", ".json", ".svg", ".vtt", ".srt"}
GZIP_STATIC_SUFFIXES = {".html", ".htm", ".txt", ".xml", ".css", ".js", ".json", ".svg", ".vtt", ".srt"}
ALLOWED_SUBDIRS = ("media", "assets")
MEDIA_ALLOWED_SUFFIXES = {".mp4", ".vtt", ".srt", ".webp", ".png", ".jpg", ".jpeg", ".svg", ".json", ".txt", ".css", ".js"}
EXPECTED_MEDIA_TYPES = {
    ".html": ("text/html",),
    ".htm": ("text/html",),
    ".txt": ("text/plain",),
    ".xml": ("application/xml",),
    ".png": ("image/png",),
    ".jpg": ("image/jpeg",),
    ".jpeg": ("image/jpeg",),
    ".svg": ("image/svg+xml",),
    ".webp": ("image/webp",),
    ".ico": ("image/x-icon", "image/vnd.microsoft.icon"),
    ".css": ("text/css",),
    ".js": ("application/javascript", "text/javascript"),
    ".json": ("application/json",),
    ".mp4": ("video/mp4",),
    ".vtt": ("text/vtt",),
    ".srt": ("text/plain", "application/x-subrip"),
}
PAGES_MEDIA_TYPE_ALIASES = {
    ".xml": ("application/xml", "text/xml"),
}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().lower()


def _check_version_markers(html_text: str, ver: str, label: str) -> None:
    clean = str(ver).lstrip("vV")
    markers = (
        f"v{clean}",
        f'id="v{clean}"',
    )
    missing = [m for m in markers if m not in html_text]
    dl_markers = (
        f"releases/download/v{clean}/ContextVault-Setup-v{clean}.exe",
        f"releases/download/v{clean}/ContextVault.exe",
        f"releases/download/v{clean}/ContextVault-app-v{clean}.zip",
    )
    if not any(m in html_text for m in dl_markers):
        missing.append(f"releases/download/v{clean}/ContextVault-Setup-v{clean}.exe|ContextVault.exe|ContextVault-app-v{clean}.zip")
    if missing:
        raise ValueError(f"{label} 缺少版本标记 {missing}")


def _fetch_url(url: str, timeout: float = 12.0, *, accept_gzip: bool = False) -> tuple[int, dict[str, str], bytes]:
    headers = {
        "User-Agent": "ContextVault-SiteSync/1.0",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    }
    if accept_gzip:
        headers["Accept-Encoding"] = "gzip"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        hdrs = {k.lower(): v for k, v in resp.headers.items()}
        body = resp.read()
        if hdrs.get("content-encoding", "").strip().lower() == "gzip":
            body = gzip.decompress(body)
        return resp.status, hdrs, body


def _discover_site_files(entry_file: Path) -> list[Path]:
    site_dir = entry_file.parent.resolve()
    siblings = [
        p for p in sorted(site_dir.iterdir(), key=lambda x: x.name)
        if p.is_file() and not p.name.startswith(".") and p != entry_file and not p.is_symlink()
    ]
    sub_files: list[Path] = []
    for sub in ALLOWED_SUBDIRS:
        sub_dir = site_dir / sub
        if not sub_dir.is_dir():
            continue
        if sub_dir.is_symlink():
            raise ValueError(f"拒绝同步符号链接目录: {sub_dir}")
        for p in sorted(sub_dir.iterdir(), key=lambda x: x.name):
            if p.name.startswith(".") or not p.is_file():
                continue
            if p.is_symlink():
                raise ValueError(f"拒绝同步符号链接文件: {p}")
            rp = p.resolve()
            if not str(rp).startswith(str(site_dir)):
                raise ValueError(f"拒绝越界路径: {p}")
            if p.suffix.lower() not in MEDIA_ALLOWED_SUFFIXES:
                continue
            sub_files.append(p)
    # Assets & media BEFORE entry HTML so HTML never references un-uploaded assets!
    return [*siblings, *sub_files, entry_file]


def _check_content_type(
    name: str,
    hdrs: dict[str, str],
    url: str,
    *,
    is_pages: bool = False,
) -> str:
    suffix = Path(name).suffix.lower()
    raw_ct = hdrs.get("content-type", "")
    media_type = raw_ct.split(";", 1)[0].strip().lower()
    expected = (
        PAGES_MEDIA_TYPE_ALIASES.get(suffix)
        if is_pages
        else None
    ) or EXPECTED_MEDIA_TYPES.get(suffix)
    if expected and media_type not in expected:
        raise RuntimeError(
            f"Content-Type 异常 ({url}): got {raw_ct!r}, expected {expected}"
        )
    return raw_ct


def _parse_sha256sum_output(output: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for line in output.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, path_part = parts[0].strip().lower(), parts[1].lstrip("*").strip()
        mapping[path_part] = digest
    return mapping


def sync_site(
    *,
    local_html: Path = DEFAULT_LOCAL_HTML,
    host: str = DEFAULT_HOST,
    remote_path: str = DEFAULT_REMOTE_PATH,
    site_url: str = DEFAULT_SITE_URL,
    pages_url: str = DEFAULT_PAGES_URL,
    expect_version: str | None = None,
    wait_pages: int = 0,
    skip_pages: bool = False,
    dry_run: bool = False,
) -> dict:
    src = Path(local_html).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"本地站点文件不存在: {src}")

    site_files = _discover_site_files(src)
    remote_dir = posixpath.dirname(remote_path)
    remote_entry_name = posixpath.basename(remote_path)

    records: list[dict] = []
    for fpath in site_files:
        raw = fpath.read_bytes()
        if not raw:
            raise ValueError(f"本地站点文件为空: {fpath}")
        suffix = fpath.suffix.lower()
        is_text = suffix in TEXT_SUFFIXES
        if fpath == src and expect_version:
            _check_version_markers(raw.decode("utf-8"), expect_version, str(fpath))

        rel_posix = (
            remote_entry_name
            if fpath == src
            else fpath.resolve().relative_to(src.parent.resolve()).as_posix()
        )
        if ".." in rel_posix.split("/") or rel_posix.startswith("/"):
            raise ValueError(f"非法相对发布路径: {rel_posix}")
        target_name = rel_posix
        target_remote = posixpath.join(remote_dir, rel_posix)
        tmp_parent = posixpath.dirname(target_remote)
        tmp_base = posixpath.basename(target_remote)
        tmp_remote = posixpath.join(tmp_parent, f".{tmp_base}.tmp")
        records.append({
            "path": fpath,
            "name": target_name,
            "is_entry": fpath == src,
            "is_text": is_text,
            "bytes": len(raw),
            "raw_sha": _sha256_bytes(raw),
            "lf_sha": _sha256_bytes(raw.replace(b"\r\n", b"\n")) if is_text else _sha256_bytes(raw),
            "remote_path": target_remote,
            "remote_tmp": tmp_remote,
            "remote_parent": tmp_parent,
        })

    host_clean = str(host or "").strip()
    if not dry_run and not host_clean:
        raise ValueError("请通过 --host 或环境变量 CV_SITE_HOST 指定目标 SSH 主机")
    target_host = host_clean or "<CV_SITE_HOST>"

    # 1) Create required remote subdirs first; 2) upload temp files; 3) atomic mv (assets first, entry HTML last!)
    mkdir_dirs = sorted({r["remote_parent"] for r in records if r["remote_parent"] != remote_dir})
    mkdir_cmd = (
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", target_host,
         "mkdir -p " + " ".join(shlex.quote(d) for d in mkdir_dirs)]
        if mkdir_dirs else None
    )
    scp_cmds = [
        ["scp", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", str(r["path"]), f"{target_host}:{r['remote_tmp']}"]
        for r in records
    ]
    move_steps = []
    for r in records:
        q_tmp = shlex.quote(r["remote_tmp"])
        q_dst = shlex.quote(r["remote_path"])
        if r["path"].suffix.lower() in GZIP_STATIC_SUFFIXES:
            q_gz_tmp = shlex.quote(f"{r['remote_path']}.gz.tmp")
            q_gz = shlex.quote(f"{r['remote_path']}.gz")
            step = (
                f"chmod 644 {q_tmp} && "
                f"(gzip -9 -c {q_tmp} > {q_gz_tmp} && chmod 644 {q_gz_tmp} && "
                f"mv -f {q_tmp} {q_dst} && mv -f {q_gz_tmp} {q_gz} || "
                f"{{ rm -f {q_gz_tmp} {q_gz}; false; }})"
            )
        else:
            step = f"chmod 644 {q_tmp} && mv -f {q_tmp} {q_dst}"
        move_steps.append(step)
    sha_targets = " ".join(shlex.quote(r["remote_path"]) for r in records)
    ssh_script = " && ".join([*move_steps, f"sha256sum {sha_targets}"])
    ssh_cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", target_host, ssh_script]

    entry_rec = next(r for r in records if r["is_entry"])
    print(
        f"[site-sync] local={src.parent} files={len(records)} "
        f"({', '.join(r['name'] for r in records)})"
    )
    if dry_run:
        if not host_clean:
            print("[site-sync] DRY-RUN note: 未指定 --host / CV_SITE_HOST，远端同步前需指定目标 SSH 主机")
        if mkdir_cmd:
            print("[site-sync] DRY-RUN mkdir:", " ".join(mkdir_cmd))
        for cmd in scp_cmds:
            print("[site-sync] DRY-RUN scp:", " ".join(cmd))
        print("[site-sync] DRY-RUN ssh:", " ".join(ssh_cmd))
        return {
            "ok": True,
            "dry_run": True,
            "local_bytes": entry_rec["bytes"],
            "local_sha256": entry_rec["raw_sha"],
            "files": {r["name"]: {"bytes": r["bytes"], "sha256": r["raw_sha"]} for r in records},
        }

    if mkdir_cmd:
        subprocess.run(mkdir_cmd, check=True)
    for cmd in scp_cmds:
        subprocess.run(cmd, check=True)
    ssh_out = subprocess.check_output(ssh_cmd, text=True, encoding="utf-8", errors="replace").strip()
    remote_hashes = _parse_sha256sum_output(ssh_out)
    for r in records:
        got = remote_hashes.get(r["remote_path"])
        if got != r["raw_sha"]:
            raise RuntimeError(
                f"远端落盘 SHA-256 不一致 ({r['remote_path']}): {got} != {r['raw_sha']}"
            )
    print(f"[site-sync] remote verified: {host_clean}:{remote_dir} ({len(records)} files SHA-256 OK)")

    def _normalize_live_bytes(rec: dict, data: bytes) -> tuple[bytes, str]:
        sha = _sha256_bytes(data)
        if rec["is_entry"] and sha != rec["raw_sha"]:
            cmp_data = re.sub(
                rb'<script\b[^>]*src="https://tongji\.nghqqa\.cn/pulse\.js"[^>]*></script>',
                b"",
                data,
            )
            cmp_data = re.sub(
                rb'<meta\b[^>]*name=["\']baidu-site-verification["\'][^>]*?/?>',
                b"",
                cmp_data,
            )
            return cmp_data, _sha256_bytes(cmp_data)
        return data, sha

    base_site = site_url.rstrip("/")
    live_files_info: dict[str, dict] = {}
    for r in records:
        url = site_url if r["is_entry"] else f"{base_site}/{r['name']}"
        st, hdrs, live_bytes = _fetch_url(url)
        cmp_bytes, live_sha = _normalize_live_bytes(r, live_bytes)
        if st != 200 or live_sha != r["raw_sha"]:
            raise RuntimeError(
                f"线上 Nginx 校验失败 ({url}): status={st}, sha256={live_sha}, expect={r['raw_sha']}"
            )
        ct = _check_content_type(r["name"], hdrs, url, is_pages=False)
        if r["is_entry"] and expect_version:
            _check_version_markers(cmp_bytes.decode("utf-8", errors="replace"), expect_version, url)
        if r["path"].suffix.lower() in GZIP_STATIC_SUFFIXES:
            gz_st, gz_hdrs, gz_bytes = _fetch_url(url, accept_gzip=True)
            _, gz_sha = _normalize_live_bytes(r, gz_bytes)
            if gz_st != 200 or gz_sha != r["raw_sha"]:
                raise RuntimeError(
                    f"线上 Nginx gzip 校验失败 ({url}): status={gz_st}, "
                    f"encoding={gz_hdrs.get('content-encoding', '-')}, "
                    f"sha256={gz_sha}, expect={r['raw_sha']}"
                )
        live_files_info[r["name"]] = {
            "bytes": len(live_bytes),
            "sha256": live_sha,
            "content_type": ct,
        }
        print(
            f"[site-sync] live nginx OK: {url} (HTTP {st}, Content-Type={ct}, "
            f"sha256={live_sha[:12]}...)"
        )

    pages_sha = None
    if not skip_pages:
        deadline = time.monotonic() + max(0, int(wait_pages))
        last_err = None
        while True:
            try:
                pst, phdrs, pbytes = _fetch_url(pages_url)
                p_lf_sha = _sha256_bytes(pbytes.replace(b"\r\n", b"\n"))
                if pst == 200 and p_lf_sha == entry_rec["lf_sha"]:
                    if expect_version:
                        _check_version_markers(
                            pbytes.decode("utf-8", errors="replace"), expect_version, pages_url
                        )
                    pages_sha = p_lf_sha
                    print(
                        f"[site-sync] live pages OK: {pages_url} (HTTP {pst}, "
                        f"Last-Modified={phdrs.get('last-modified', '-')}, lf_sha256={pages_sha[:12]}...)"
                    )
                    break
                last_err = (
                    f"Pages 尚未同步 (status={pst}, lf_sha={p_lf_sha[:12]}..., "
                    f"expect={entry_rec['lf_sha'][:12]}...)"
                )
            except (urllib.error.URLError, ValueError) as exc:
                last_err = str(exc)
            if time.monotonic() >= deadline:
                raise RuntimeError(f"GitHub Pages 核验超时 ({pages_url}): {last_err}")
            time.sleep(5)

        base_pages = pages_url.rstrip("/")
        for r in records:
            if r["is_entry"]:
                continue
            purl = f"{base_pages}/{r['name']}"
            pst, phdrs, pbytes = _fetch_url(purl)
            got_sha = (
                _sha256_bytes(pbytes.replace(b"\r\n", b"\n"))
                if r["is_text"]
                else _sha256_bytes(pbytes)
            )
            if pst != 200 or got_sha != r["lf_sha"]:
                raise RuntimeError(
                    f"GitHub Pages 静态文件校验失败 ({purl}): status={pst}, sha={got_sha}, expect={r['lf_sha']}"
                )
            pct = _check_content_type(r["name"], phdrs, purl, is_pages=True)
            print(f"[site-sync] live pages asset OK: {purl} (HTTP {pst}, Content-Type={pct})")

    return {
        "ok": True,
        "dry_run": False,
        "local_bytes": entry_rec["bytes"],
        "local_sha256": entry_rec["raw_sha"],
        "remote_sha256": entry_rec["raw_sha"],
        "live_site_sha256": live_files_info[entry_rec["name"]]["sha256"],
        "live_pages_lf_sha256": pages_sha,
        "files": live_files_info,
    }


def build_release_mirror_manifest(
    dist_dir: Path,
    version: str,
    *,
    site_url: str = DEFAULT_SITE_URL,
) -> dict:
    """根据 dist/ 构建产物与 SHA256SUMS.txt 生成官网公开 HTTPS 镜像 latest.json（兼容 GitHub Releases API 结构）。"""
    ver = str(version or "").strip().lstrip("vV")
    if not ver:
        raise ValueError("version 不能为空")
    d = Path(dist_dir).resolve()
    base = site_url.rstrip("/") + f"/releases/v{ver}"
    expected_names = (
        f"ContextVault-Setup-v{ver}.exe",
        f"ContextVault-app-v{ver}.zip",
        f"context_vault_mcp-{ver}-py3-none-any.whl",
        f"context_vault-{ver}-py3-none-any.whl",
        "SHA256SUMS.txt",
    )
    assets: list[dict] = []
    for name in expected_names:
        fp = d / name
        if not fp.is_file():
            continue
        raw = fp.read_bytes()
        item: dict = {
            "name": name,
            "size": len(raw),
            "browser_download_url": f"{base}/{name}",
        }
        if name != "SHA256SUMS.txt":
            item["digest"] = "sha256:" + _sha256_bytes(raw)
        assets.append(item)
    return {
        "tag_name": f"v{ver}",
        "html_url": f"https://github.com/nghqqa/context-vault/releases/tag/v{ver}",
        "mirror_url": base + "/",
        "assets": assets,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sync docs/site/ static assets to vault.nghqqa.cn and verify endpoints")
    ap.add_argument("--source", default=str(DEFAULT_LOCAL_HTML), help="Local index.html path")
    ap.add_argument(
        "--host",
        default=os.environ.get("CV_SITE_HOST", "").strip(),
        help="SSH host for remote sync (required unless --dry-run; or set CV_SITE_HOST)",
    )
    ap.add_argument("--remote-path", default=DEFAULT_REMOTE_PATH, help="Remote nginx entry HTML path")
    ap.add_argument("--site-url", default=DEFAULT_SITE_URL, help="Live self-hosted site URL")
    ap.add_argument("--pages-url", default=DEFAULT_PAGES_URL, help="Live GitHub Pages URL")
    ap.add_argument("--expect-version", default=None, help="Verify vX.Y.Z markers in local & live HTML")
    ap.add_argument("--wait-pages", type=int, default=0, help="Seconds to wait for GitHub Pages LF checksum match")
    ap.add_argument("--skip-pages", action="store_true", help="Skip checking GitHub Pages endpoint")
    ap.add_argument("--dry-run", action="store_true", help="Validate local assets and print scp/ssh commands only")
    args = ap.parse_args(argv)

    try:
        sync_site(
            local_html=Path(args.source),
            host=args.host,
            remote_path=args.remote_path,
            site_url=args.site_url,
            pages_url=args.pages_url,
            expect_version=args.expect_version,
            wait_pages=args.wait_pages,
            skip_pages=args.skip_pages,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        print(f"[site-sync] FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
