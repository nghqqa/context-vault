#!/usr/bin/env python3
"""Local HTTP preview server for docs/site/ with HTTP Range support for demo MP4 videos.

Serves:
  - /                    -> docs/site/
  - /context-vault/      -> docs/site/ (verifies GitHub Pages subpath compatibility)
  - /media/<file>        -> dist/product-demo-v0.18.0/videos/<file>
  - /context-vault/media/<file> -> dist/product-demo-v0.18.0/videos/<file>

Usage:
    python scripts/preview_site.py --port 8799 --open
"""
from __future__ import annotations

import argparse
import mimetypes
import re
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
SITE_DIR = ROOT / "docs" / "site"
MEDIA_DIR = ROOT / "dist" / "product-demo-v0.18.0" / "videos"

mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("text/vtt; charset=utf-8", ".vtt")
mimetypes.add_type("text/plain; charset=utf-8", ".srt")


class SitePreviewHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:
        return

    def _resolve_target(self, raw_path: str) -> Path | None:
        path = unquote(urlparse(raw_path).path)
        if path.startswith("/context-vault/"):
            path = path[len("/context-vault"):]
        elif path == "/context-vault":
            path = "/"
        if path.startswith("/media/"):
            rel = path[len("/media/"):].lstrip("/")
            for candidate_base in (
                (SITE_DIR / "media").resolve(),
                MEDIA_DIR.resolve(),
                (ROOT / "dist" / "product-demo-v0.18.0" / "posters").resolve(),
            ):
                cand = (candidate_base / rel).resolve()
                if cand.is_relative_to(candidate_base) and cand.is_file():
                    return cand
                m_fp = re.match(r"^(.+?)\.v\d+\.\d+\.\d+\.[0-9a-f]{8}(\.[^.]+)$", rel)
                if m_fp:
                    unfp = (candidate_base / (m_fp.group(1) + m_fp.group(2))).resolve()
                    if unfp.is_relative_to(candidate_base) and unfp.is_file():
                        return unfp
            return None
        else:
            rel = path.lstrip("/") or "index.html"
            if rel.endswith("/"):
                rel += "index.html"
            base = SITE_DIR.resolve()
        target = (base / rel).resolve()
        if not target.is_relative_to(base) or not target.is_file():
            return None
        return target

    def _send_file(self, target: Path, head_only: bool = False) -> None:
        size = target.stat().st_size
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") and "charset=" not in ctype:
            ctype += "; charset=utf-8"

        range_hdr = self.headers.get("Range")
        start, end, status = 0, size - 1, 200
        if range_hdr and size > 0:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", range_hdr.strip())
            if m:
                s_str, e_str = m.groups()
                if not s_str and not e_str:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if not s_str:
                    suffix_len = int(e_str)
                    if suffix_len <= 0:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    start = max(0, size - suffix_len)
                    end = size - 1
                else:
                    start = int(s_str)
                    if e_str:
                        end = min(size - 1, int(e_str))
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206

        length = max(0, end - start + 1)
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(length))
        self.end_headers()
        if head_only or length == 0:
            return
        try:
            with target.open("rb") as fh:
                fh.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = fh.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (ConnectionResetError, BrokenPipeError, OSError):
            return

    def do_HEAD(self) -> None:
        target = self._resolve_target(self.path)
        if target is None:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send_file(target, head_only=True)

    def do_GET(self) -> None:
        target = self._resolve_target(self.path)
        if target is None:
            body = b"404 Not Found"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._send_file(target, head_only=False)


def main() -> int:
    ap = argparse.ArgumentParser(description="Preview Context Vault website + local demo MP4s")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8799)
    ap.add_argument("--open", action="store_true")
    args = ap.parse_args()

    srv = ThreadingHTTPServer((args.host, args.port), SitePreviewHandler)
    url = f"http://{args.host}:{args.port}/"
    print(f"Serving docs/site/ -> {url}")
    print(f"GitHub Pages subpath -> {url}context-vault/")
    print(f"Demo videos (/media/) -> {MEDIA_DIR}")
    if args.open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
