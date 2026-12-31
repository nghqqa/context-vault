"""Safe path resolution, atomic JSON/text IO, and bounded logging (stdlib only)."""
from __future__ import annotations

from contextlib import contextmanager
import datetime as dt
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Iterator

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_LOG_LOCK = threading.Lock()
MAX_LOG_BYTES = 2 * 1024 * 1024


def plugin_root() -> Path:
    return Path(__file__).resolve().parent.parent


def plugin_data_dir() -> Path:
    raw = os.environ.get("PLUGIN_DATA") or os.environ.get("CONTEXT_VAULT_AGY_DATA") or ""
    if raw.strip():
        p = Path(raw.strip()).expanduser()
    else:
        ag_dir = Path.home() / ".gemini" / "antigravity" / "plugin_data" / "context-vault-agy"
        legacy_dir = Path.home() / ".gemini" / "plugin-data" / "context-vault-agy"
        p = ag_dir if (ag_dir.exists() or not legacy_dir.exists()) else legacy_dir
    p.mkdir(parents=True, exist_ok=True)
    return p


def is_valid_conv_id(conv_id: str) -> bool:
    s = str(conv_id or "").strip()
    if not s or ".." in s or "/" in s or "\\" in s:
        return False
    return bool(_SAFE_ID_RE.fullmatch(s))


def safe_child_path(base: Path, *parts: str) -> Path:
    base_resolved = base.resolve()
    target = base_resolved.joinpath(*parts).resolve()
    try:
        target.relative_to(base_resolved)
    except ValueError as exc:
        raise ValueError(f"path escapes base directory: {target}") from exc
    return target


@contextmanager
def file_lock(lock_path: Path, timeout: float = 5.0) -> Iterator[None]:
    """Cross-process advisory file lock using Python stdlib (msvcrt on Windows, fcntl on POSIX)."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_path, "a+b")
    acquired = False
    deadline = time.monotonic() + max(0.2, float(timeout))
    try:
        if os.name == "nt":
            import msvcrt
            while True:
                try:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    acquired = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"timed out waiting for lock: {lock_path}")
                    time.sleep(0.015)
        else:
            import fcntl
            while True:
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = True
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"timed out waiting for lock: {lock_path}")
                    time.sleep(0.015)
        yield
    finally:
        if acquired:
            try:
                if os.name == "nt":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        try:
            fh.close()
        except OSError:
            pass


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
        last_err: OSError | None = None
        for attempt in range(8):
            try:
                os.replace(tmp_name, path)
                last_err = None
                break
            except PermissionError as exc:
                last_err = exc
                time.sleep(0.01 * (attempt + 1))
            except OSError as exc:
                if getattr(exc, "winerror", None) in (5, 32):
                    last_err = exc
                    time.sleep(0.01 * (attempt + 1))
                else:
                    raise
        if last_err is not None:
            raise last_err
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(sanitize_utf8(data), ensure_ascii=False, indent=2) + "\n")


def read_json(path: Path, default: Any = None) -> Any:
    for attempt in range(4):
        try:
            if not path.is_file():
                return default
            return json.loads(path.read_text(encoding="utf-8"))
        except PermissionError:
            if attempt < 3:
                time.sleep(0.01 * (attempt + 1))
                continue
            return default
        except (OSError, ValueError):
            return default
    return default


def append_log(log_name: str, message: str, data_dir: Path | None = None) -> None:
    try:
        dd = data_dir or plugin_data_dir()
        dd.mkdir(parents=True, exist_ok=True)
        log_path = safe_child_path(dd, log_name)
        ts = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        line = f"[{ts}] {str(message).rstrip()}\n"
        with _LOG_LOCK:
            if log_path.is_file() and log_path.stat().st_size >= MAX_LOG_BYTES:
                bak = log_path.with_name(log_path.name + ".1")
                if bak.exists():
                    bak.unlink()
                log_path.replace(bak)
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(line)
    except Exception:
        pass


def antigravity_data_roots() -> list[Path]:
    """Candidate Antigravity data directories holding `brain/<convId>/.system_generated/logs/transcript.jsonl`."""
    roots: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        key = str(p).casefold()
        if key not in seen:
            seen.add(key)
            roots.append(p)

    env_dir = (os.environ.get("ANTIGRAVITY_DATA_DIR") or "").strip()
    if env_dir:
        _add(Path(env_dir).expanduser())
    gemini_dir = Path.home() / ".gemini"
    for name in ("antigravity", "antigravity-ide", "antigravity-cli"):
        _add(gemini_dir / name)
    return roots


def sanitize_utf8(obj: Any) -> Any:
    """Recursively strip lone UTF-16 surrogates so UTF-8 encoding never fails."""
    if isinstance(obj, str):
        return obj.encode("utf-8", errors="replace").decode("utf-8")
    if isinstance(obj, dict):
        return {sanitize_utf8(k): sanitize_utf8(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_utf8(v) for v in obj]
    if isinstance(obj, tuple):
        return [sanitize_utf8(v) for v in obj]
    return obj


def read_stdin_json() -> dict[str, Any]:
    """Read UTF-8 JSON object from stdin safely regardless of Windows CP936/GBK locale."""
    buf = getattr(sys.stdin, "buffer", None)
    if buf is not None:
        raw = buf.read().decode("utf-8", errors="replace")
    else:
        raw = sanitize_utf8(sys.stdin.read())
    if not raw.strip():
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("stdin JSON is not an object")
    return sanitize_utf8(parsed)


def write_stdout_json(obj: Any) -> None:
    """Write strict ASCII-escaped UTF-8 JSON to stdout so Go protojson never fails on GBK."""
    payload = (json.dumps(sanitize_utf8(obj), ensure_ascii=True) + "\n").encode("utf-8")
    buf = getattr(sys.stdout, "buffer", None)
    if buf is not None:
        buf.write(payload)
        buf.flush()
    else:
        sys.stdout.write(payload.decode("ascii"))
        sys.stdout.flush()


def loopback_urlopen(req: Any, *, timeout: float | None = 10.0, context: Any = None) -> Any:
    """Open a loopback HTTP/HTTPS request bypassing OS and environment proxy settings."""
    import urllib.request

    handlers: list[Any] = [urllib.request.ProxyHandler({})]
    if context is not None:
        handlers.append(urllib.request.HTTPSHandler(context=context))
    opener = urllib.request.build_opener(*handlers)
    if timeout is None:
        return opener.open(req)
    return opener.open(req, timeout=timeout)


def resolve_transcript_path(conv_id: str, explicit_path: str | Path | None = "") -> str:
    """Resolve transcript.jsonl from explicit path or local Antigravity brain directory."""
    exp = str(explicit_path or "").strip()
    if exp:
        p = Path(exp).expanduser()
        if p.is_file():
            return str(p)
        # Keep explicit path only if conv_id fallback doesn't exist
        if not conv_id:
            return exp

    cid = str(conv_id or "").strip()
    if not is_valid_conv_id(cid):
        return exp

    for root in antigravity_data_roots():
        try:
            cand = safe_child_path(root, "brain", cid, ".system_generated", "logs", "transcript.jsonl")
        except ValueError:
            continue
        if cand.is_file():
            return str(cand)
    return exp

