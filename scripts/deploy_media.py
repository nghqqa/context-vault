#!/usr/bin/env python3
"""Deploy versioned/fingerprinted Context Vault demo media assets to vault.nghqqa.cn/media/.

Pure Python 3.9+ stdlib. Safe by default:
  - DRY-RUN unless --apply is explicitly passed.
  - Never touches Nginx config, SSL, DNS, services, or unrelated files in remote dir.
  - Never stores SSH host, user, or credentials in code or logs.
  - Uses content-fingerprinted filenames (<stem>.v<ver>.<sha8>.<ext>) for cache safety.
  - Supports SHA-256 verification, incremental upload, atomic temp->mv replacement,
    backup & rollback, and post-deploy HTTP/Range/CORS/VTT/HTTPS playback checks.

Examples:
  python scripts/deploy_media.py
  python scripts/deploy_media.py --host "$env:CV_SITE_HOST" --remote-dir /var/www/vault-website/media
  python scripts/deploy_media.py --host "$env:CV_SITE_HOST" --apply
  python scripts/deploy_media.py --host "$env:CV_SITE_HOST" --rollback 20261222T090000Z --apply
  python scripts/deploy_media.py --verify-url https://vault.nghqqa.cn/media/
"""
from __future__ import annotations

import argparse
import hashlib
import json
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
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MEDIA_ROOT = ROOT / "dist" / "product-demo-v0.18.0"
DEFAULT_REMOTE_DIR = os.environ.get("CV_MEDIA_REMOTE_DIR", "/var/www/vault-website/media").strip()
DEFAULT_BACKUP_ROOT = os.environ.get("CV_MEDIA_BACKUP_DIR", "/var/backups/context-vault-media").strip()
DEFAULT_PUBLIC_BASE = os.environ.get("CV_MEDIA_PUBLIC_URL", "https://vault.nghqqa.cn/media/").strip()
DEFAULT_VERSION = "0.18.0"
PAGES_ORIGIN = "https://nghqqa.github.io"

EXPECTED_MEDIA_TYPES = {
    ".mp4": ("video/mp4",),
    ".vtt": ("text/vtt",),
    ".srt": ("text/plain", "application/x-subrip"),
    ".webp": ("image/webp",),
    ".json": ("application/json",),
    ".txt": ("text/plain",),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def fingerprint_name(path: Path, version: str, digest: str) -> str:
    clean_ver = str(version).lstrip("vV")
    return f"{path.stem}.v{clean_ver}.{digest[:8]}{path.suffix.lower()}"


def discover_media_assets(media_root: Path, version: str) -> list[dict[str, Any]]:
    vid_dir = media_root / "videos"
    poster_dir = media_root / "posters"
    if not vid_dir.is_dir():
        raise FileNotFoundError(f"媒体视频目录不存在: {vid_dir}")

    files: list[Path] = []
    for pat in ("*.mp4", "*.vtt", "*.srt"):
        files.extend(sorted(vid_dir.glob(pat)))
    if poster_dir.is_dir():
        files.extend(sorted(poster_dir.glob("*.webp")))

    assets: list[dict[str, Any]] = []
    for fpath in files:
        size = fpath.stat().st_size
        if size <= 0:
            raise ValueError(f"媒体文件为空: {fpath}")
        digest = sha256_file(fpath)
        fp_name = fingerprint_name(fpath, version, digest)
        assets.append({
            "local_path": str(fpath),
            "canonical_name": fpath.name,
            "remote_name": fp_name,
            "bytes": size,
            "sha256": digest,
            "suffix": fpath.suffix.lower(),
            "public_url": f"{DEFAULT_PUBLIC_BASE.rstrip('/')}/{fp_name}",
        })
    if not any(a["suffix"] == ".mp4" for a in assets):
        raise ValueError(f"未在 {vid_dir} 找到任何 MP4 文件")
    return assets


def _parse_sha256_lines(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, name = parts[0].strip().lower(), parts[1].lstrip("*").strip()
        out[posixpath.basename(name)] = digest
    return out


def _ssh_args(host: str, script: str) -> list[str]:
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, script]


def _scp_args(host: str, local_path: str, remote_path: str) -> list[str]:
    return ["scp", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", local_path, f"{host}:{remote_path}"]


def _sanitize_remote_dir(remote_dir: str) -> str:
    clean = posixpath.normpath(remote_dir.strip())
    if not clean.startswith("/") or clean in ("/", "/var", "/var/www", "/etc", "/usr", "/home"):
        raise ValueError(f"拒绝操作危险或非绝对路径的远端目录: {remote_dir!r}")
    return clean


def _probe_remote_hashes(host: str, remote_dir: str, names: list[str]) -> dict[str, str]:
    quoted = " ".join(shlex.quote(posixpath.join(remote_dir, n)) for n in names)
    script = f"mkdir -p {shlex.quote(remote_dir)} && sha256sum {quoted} 2>/dev/null || true"
    out = subprocess.check_output(_ssh_args(host, script), text=True, encoding="utf-8", errors="replace")
    return _parse_sha256_lines(out)


def verify_public_media(base_url: str, assets: list[dict[str, Any]], *, timeout: float = 15.0) -> dict[str, Any]:
    """Verify HTTP 200, Content-Type, Range 206, HTTPS, CORS, VTT, and Cache-Control."""
    base = base_url.rstrip("/") + "/"
    results: dict[str, Any] = {}
    all_ok = True
    for a in assets:
        url = base + a["remote_name"]
        entry: dict[str, Any] = {"url": url, "ok": False}
        try:
            req = urllib.request.Request(
                url,
                method="HEAD",
                headers={
                    "User-Agent": "ContextVault-MediaCheck/1.0",
                    "Origin": PAGES_ORIGIN,
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                ct = hdrs.get("content-type", "")
                mt = ct.split(";", 1)[0].strip().lower()
                expected = EXPECTED_MEDIA_TYPES.get(a["suffix"], ())
                entry.update({
                    "https": url.startswith("https://"),
                    "status": resp.status,
                    "content_type": ct,
                    "content_type_ok": (not expected) or (mt in expected),
                    "accept_ranges": hdrs.get("accept-ranges", ""),
                    "cors_acao": hdrs.get("access-control-allow-origin", ""),
                    "cache_control": hdrs.get("cache-control", ""),
                    "content_length": hdrs.get("content-length", ""),
                })

            if a["suffix"] == ".mp4":
                rreq = urllib.request.Request(
                    url,
                    headers={
                        "User-Agent": "ContextVault-MediaCheck/1.0",
                        "Origin": PAGES_ORIGIN,
                        "Range": "bytes=0-1023",
                    },
                )
                with urllib.request.urlopen(rreq, timeout=timeout) as rresp:
                    rhdrs = {k.lower(): v for k, v in rresp.headers.items()}
                    chunk = rresp.read(1024)
                    entry["range_status"] = rresp.status
                    entry["content_range"] = rhdrs.get("content-range", "")
                    entry["range_bytes"] = len(chunk)
                    entry["range_ok"] = rresp.status == 206 and len(chunk) == 1024

            cors_val = entry.get("cors_acao", "")
            cors_ok = cors_val in ("*", PAGES_ORIGIN)
            entry["cors_ok"] = cors_ok
            entry["ok"] = (
                entry.get("status") == 200
                and entry.get("content_type_ok", False)
                and cors_ok
                and (entry.get("range_ok", True) if a["suffix"] == ".mp4" else True)
            )
        except urllib.error.HTTPError as exc:
            entry["error"] = f"HTTP {exc.code} {exc.reason}"
        except Exception as exc:
            entry["error"] = str(exc)
        if not entry["ok"]:
            all_ok = False
        results[a["remote_name"]] = entry
    return {"base_url": base, "all_ok": all_ok, "files": results}


def deploy_media(
    *,
    media_root: Path = DEFAULT_MEDIA_ROOT,
    version: str = DEFAULT_VERSION,
    host: str = "",
    remote_dir: str = DEFAULT_REMOTE_DIR,
    backup_root: str = DEFAULT_BACKUP_ROOT,
    public_base: str = DEFAULT_PUBLIC_BASE,
    apply: bool = False,
    rollback_id: str | None = None,
    verify_after: bool = False,
) -> dict[str, Any]:
    remote_dir = _sanitize_remote_dir(remote_dir)
    backup_root = _sanitize_remote_dir(backup_root)
    host_clean = str(host or "").strip()
    target_host = host_clean or "<CV_MEDIA_HOST>"

    if rollback_id:
        if (
            rollback_id in (".", "..")
            or "/" in rollback_id
            or "\\" in rollback_id
            or not re.match(r"^[A-Za-z0-9_.-]+$", rollback_id)
        ):
            raise ValueError(f"非法的 rollback_id: {rollback_id!r}")
        bak_dir = posixpath.normpath(posixpath.join(backup_root, rollback_id))
        backup_prefix = backup_root.rstrip("/") + "/"
        if not bak_dir.startswith(backup_prefix) or bak_dir == backup_root.rstrip("/"):
            raise ValueError(f"非法的 rollback_id 路径穿越: {rollback_id!r}")
        rb_script = (
            f"test -d {shlex.quote(bak_dir)} && "
            f"cp -af {shlex.quote(bak_dir)}/. {shlex.quote(remote_dir)}/ && "
            f"echo ROLLBACK_OK:{shlex.quote(rollback_id)}"
        )
        print(f"[media-deploy] rollback backup={bak_dir} -> {remote_dir}")
        if not apply:
            print("[media-deploy] DRY-RUN ssh:", " ".join(_ssh_args(target_host, rb_script)))
            return {"ok": True, "dry_run": True, "mode": "rollback", "rollback_id": rollback_id}
        if not host_clean:
            raise ValueError("执行回滚必须通过 --host 或环境变量 CV_MEDIA_HOST / CV_SITE_HOST 指定目标主机")
        out = subprocess.check_output(_ssh_args(host_clean, rb_script), text=True, encoding="utf-8", errors="replace").strip()
        return {"ok": "ROLLBACK_OK" in out, "dry_run": False, "mode": "rollback", "output": out}

    assets = discover_media_assets(media_root, version)
    for a in assets:
        a["public_url"] = f"{public_base.rstrip('/')}/{a['remote_name']}"

    total_bytes = sum(a["bytes"] for a in assets)
    backup_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    bak_dir = posixpath.join(backup_root, backup_id)

    if not apply:
        print(
            f"[media-deploy] DRY-RUN assets={len(assets)} total={total_bytes:,} bytes "
            f"({total_bytes / 1_000_000:.2f} MB) target={target_host}:{remote_dir}"
        )
        print(f"[media-deploy] DRY-RUN backup_dir={bak_dir} (only files overwritten are backed up; unrelated files preserved)")
        print("[media-deploy] DRY-RUN note: 不修改 Nginx / SSL / DNS，不重启服务，不删除其他媒体或站点文件")
        for a in assets:
            tmp_remote = posixpath.join(remote_dir, f".{a['remote_name']}.tmp")
            dst_remote = posixpath.join(remote_dir, a["remote_name"])
            print(f"  - {a['canonical_name']} -> {a['remote_name']} ({a['bytes']:,} B, sha256={a['sha256'][:12]}...)")
            print(f"    scp: {' '.join(_scp_args(target_host, a['local_path'], tmp_remote))}")
            print(
                f"    mv : test ! -f {shlex.quote(dst_remote)} || cp -a {shlex.quote(dst_remote)} {shlex.quote(bak_dir)}/ ; "
                f"chmod 644 {shlex.quote(tmp_remote)} && mv -f {shlex.quote(tmp_remote)} {shlex.quote(dst_remote)}"
            )
        return {
            "ok": True,
            "dry_run": True,
            "target": f"{target_host}:{remote_dir}",
            "public_base": public_base.rstrip("/") + "/",
            "backup_id": backup_id,
            "total_bytes": total_bytes,
            "file_count": len(assets),
            "assets": [
                {
                    "canonical_name": a["canonical_name"],
                    "remote_name": a["remote_name"],
                    "bytes": a["bytes"],
                    "sha256": a["sha256"],
                    "public_url": a["public_url"],
                }
                for a in assets
            ],
        }

    if not host_clean:
        raise ValueError("执行远端上传必须通过 --host 或环境变量 CV_MEDIA_HOST / CV_SITE_HOST 指定目标主机")

    remote_hashes = _probe_remote_hashes(host_clean, remote_dir, [a["remote_name"] for a in assets])
    to_upload = [a for a in assets if remote_hashes.get(a["remote_name"]) != a["sha256"]]
    skipped = [a["remote_name"] for a in assets if remote_hashes.get(a["remote_name"]) == a["sha256"]]
    print(f"[media-deploy] incremental plan: upload={len(to_upload)}, skip_unchanged={len(skipped)}")

    if to_upload:
        subprocess.run(
            _ssh_args(host_clean, f"mkdir -p {shlex.quote(remote_dir)} {shlex.quote(bak_dir)}"),
            check=True,
        )
        uploaded_tmps: list[str] = []
        move_cmds: list[str] = []
        try:
            for a in to_upload:
                tmp_remote = posixpath.join(remote_dir, f".{a['remote_name']}.{backup_id}.tmp")
                dst_remote = posixpath.join(remote_dir, a["remote_name"])
                subprocess.run(_scp_args(host_clean, a["local_path"], tmp_remote), check=True)
                uploaded_tmps.append(tmp_remote)
                move_cmds.append(
                    f"if [ -f {shlex.quote(dst_remote)} ]; then cp -a {shlex.quote(dst_remote)} {shlex.quote(bak_dir)}/; fi && "
                    f"chmod 644 {shlex.quote(tmp_remote)} && mv -f {shlex.quote(tmp_remote)} {shlex.quote(dst_remote)}"
                )
            verify_targets = " ".join(shlex.quote(posixpath.join(remote_dir, a["remote_name"])) for a in assets)
            commit_script = " && ".join([*move_cmds, f"sha256sum {verify_targets}"])
            out = subprocess.check_output(_ssh_args(host_clean, commit_script), text=True, encoding="utf-8", errors="replace")
        except Exception:
            if uploaded_tmps:
                rm_targets = " ".join(shlex.quote(t) for t in uploaded_tmps)
                subprocess.run(_ssh_args(host_clean, f"rm -f {rm_targets}"), check=False)
            raise
        final_hashes = _parse_sha256_lines(out)
        for a in assets:
            got = final_hashes.get(a["remote_name"])
            if got != a["sha256"]:
                raise RuntimeError(f"远端 SHA-256 校验失败 ({a['remote_name']}): {got} != {a['sha256']}")

    result: dict[str, Any] = {
        "ok": True,
        "dry_run": False,
        "target": f"{host_clean}:{remote_dir}",
        "backup_id": backup_id,
        "uploaded": [a["remote_name"] for a in to_upload],
        "skipped": skipped,
        "total_bytes": total_bytes,
    }
    if verify_after:
        result["public_verify"] = verify_public_media(public_base, assets)
        result["ok"] = bool(result["public_verify"]["all_ok"])
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Safe incremental media deployer for Context Vault demo videos")
    ap.add_argument("--media-root", default=str(DEFAULT_MEDIA_ROOT), help="Local media root containing videos/ and posters/")
    ap.add_argument("--version", default=DEFAULT_VERSION, help="Version tag embedded in fingerprinted filenames")
    ap.add_argument(
        "--host",
        default=(os.environ.get("CV_MEDIA_HOST") or os.environ.get("CV_SITE_HOST") or "").strip(),
        help="SSH host (never stored in Git; omit during dry-run)",
    )
    ap.add_argument("--remote-dir", default=DEFAULT_REMOTE_DIR, help="Remote media dir (default: /var/www/vault-website/media)")
    ap.add_argument("--backup-dir", default=DEFAULT_BACKUP_ROOT, help="Remote backup dir outside webroot (default: /var/backups/context-vault-media)")
    ap.add_argument("--public-url", default=DEFAULT_PUBLIC_BASE, help="Public media base URL")
    ap.add_argument("--apply", action="store_true", help="Actually execute remote SSH/SCP writes (default is dry-run)")
    ap.add_argument("--rollback", default=None, help="Rollback from backup id created by a previous --apply")
    ap.add_argument("--verify-url", default=None, help="Read-only HTTP/Range/CORS/VTT verification against public media URL")
    ap.add_argument("--json", action="store_true", help="Print structured JSON summary")
    args = ap.parse_args(argv)

    try:
        if args.verify_url:
            assets = discover_media_assets(Path(args.media_root), args.version)
            rep = verify_public_media(args.verify_url, assets)
            print(json.dumps(rep, ensure_ascii=False, indent=2))
            return 0 if rep["all_ok"] else 1

        rep = deploy_media(
            media_root=Path(args.media_root),
            version=args.version,
            host=args.host,
            remote_dir=args.remote_dir,
            backup_root=args.backup_dir,
            public_base=args.public_url,
            apply=args.apply,
            rollback_id=args.rollback,
            verify_after=args.apply,
        )
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep.get("ok") else 1
    except Exception as exc:
        print(f"[media-deploy] FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
