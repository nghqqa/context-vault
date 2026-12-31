#!/usr/bin/env python3
"""Context Vault 固定底座槽位管理、业务包校验安装与崩溃自动回滚模块。

纯 Python 3.9+ 标准库，不依赖任何业务模块（tools/*），供 desktop/launcher.py
与 desktop/tray_app.py 共同使用。

目录布局（位于安装根目录 base_dir 下）:
    <base_dir>/
      ContextVault.exe              # 固定运行时底座（极少更新）
      _internal/                    # PyInstaller --onedir 运行时与原生 DLL
      app/
        current.json                # 原子指针 {"active", "previous", "pending_verify", ...}
        rollback_state.json         # 快速崩溃计数（触发自动回滚）
        versions/
          0.21.11/                  # 上一稳定槽位
          0.21.12/                  # 当前激活槽位
            app_manifest.json
            tools/
            desktop/
            plugins/context-vault-agy/
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

RUNTIME_VERSION = 2
EXIT_HOT_RELOAD = 42
MANIFEST_NAME = "app_manifest.json"
CURRENT_FILE = "current.json"
ROLLBACK_FILE = "rollback_state.json"
CRASH_WINDOW_SEC = 15.0
CRASH_THRESHOLD = 2

_SAFE_VER_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._-]{0,63}$")


def validate_version_str(ver: str) -> str:
    """校验版本槽位目录名，拒绝路径穿越、分隔符与非法字符。"""
    clean = str(ver or "").strip().lstrip("vV")
    if not clean or ".." in clean or "/" in clean or "\\" in clean:
        raise ValueError(f"非法版本号: {ver!r}")
    if not _SAFE_VER_RE.fullmatch(clean):
        raise ValueError(f"版本号包含不支持的字符: {ver!r}")
    return clean


def parse_semver(ver: str) -> tuple[int, ...]:
    """将 semver 主段解析为可比较整型元组（忽略 -rc/-dev 后缀）。"""
    clean = str(ver or "").strip().lstrip("vV").split("-", 1)[0]
    parts = [int(x) for x in clean.split(".") if x.isdigit()]
    return tuple(parts)


def is_newer_version(candidate: str, current: str) -> bool:
    c_tup = parse_semver(candidate)
    cur_tup = parse_semver(current)
    if not c_tup:
        return False
    if not cur_tup:
        return True
    return c_tup > cur_tup


def app_dir(base_dir: Path) -> Path:
    return Path(base_dir).resolve() / "app"


def versions_dir(base_dir: Path) -> Path:
    return app_dir(base_dir) / "versions"


def current_pointer_path(base_dir: Path) -> Path:
    return app_dir(base_dir) / CURRENT_FILE


def rollback_state_path(base_dir: Path) -> Path:
    return app_dir(base_dir) / ROLLBACK_FILE


def _is_within(root: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _has_symlink_component(root: Path, target: Path) -> bool:
    """检查 target 及至 root 路径间是否存在符号链接（防止逃逸）。"""
    root_res = root.resolve()
    cur = target
    seen: set[str] = set()
    while True:
        key = str(cur)
        if key in seen:
            return True
        seen.add(key)
        try:
            if cur.is_symlink():
                return True
        except OSError:
            return True
        try:
            if cur.resolve() == root_res:
                return False
        except OSError:
            return True
        parent = cur.parent
        if parent == cur:
            return True
        cur = parent


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def resolve_install_root(exe_path: Path | None = None) -> Path | None:
    """定位固定底座安装根目录；非底座运行态（如纯源码或旧 --onefile）返回 None。"""
    env_root = (os.environ.get("CV_RUNTIME_ROOT") or "").strip()
    if env_root:
        p = Path(env_root).expanduser().resolve()
        if is_runtime_install(p):
            return p
    if exe_path is not None:
        cand = Path(exe_path).resolve().parent
        if is_runtime_install(cand):
            return cand
    if getattr(sys, "frozen", False):
        cand = Path(sys.executable).resolve().parent
        if is_runtime_install(cand):
            return cand
    return None


def is_runtime_install(base_dir: Path) -> bool:
    base = Path(base_dir)
    return (base / "app" / CURRENT_FILE).is_file() or (base / "app" / "versions").is_dir()


def read_slot_manifest(slot_dir: Path) -> dict[str, Any]:
    slot = Path(slot_dir)
    mf = slot / MANIFEST_NAME
    if not mf.is_file():
        raise FileNotFoundError(f"槽位缺少清单文件: {mf}")
    data = json.loads(mf.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"槽位清单格式非法: {mf}")
    ver = validate_version_str(str(data.get("version") or ""))
    min_rt = int(data.get("min_runtime_version", 1) or 1)
    if min_rt < 1:
        raise ValueError(f"无效的 min_runtime_version: {min_rt}")
    data["version"] = ver
    data["min_runtime_version"] = min_rt
    return data


def validate_slot(
    base_dir: Path,
    version: str,
    *,
    runtime_version: int = RUNTIME_VERSION,
) -> tuple[Path, dict[str, Any]]:
    """校验指定版本槽位的完整性、路径安全与底座兼容性，返回 (slot_dir, manifest)。"""
    ver = validate_version_str(version)
    vdir = versions_dir(base_dir)
    slot = vdir / ver
    if not slot.is_dir():
        raise FileNotFoundError(f"版本槽位不存在: {slot}")
    if _has_symlink_component(vdir, slot) or not _is_within(vdir, slot):
        raise ValueError(f"槽位路径越界或含符号链接: {slot}")
    manifest = read_slot_manifest(slot)
    if manifest["version"] != ver:
        raise ValueError(f"槽位目录名 ({ver}) 与清单版本 ({manifest['version']}) 不一致")
    if int(manifest["min_runtime_version"]) > int(runtime_version):
        raise RuntimeError(
            f"版本 v{ver} 需要底座 Runtime v{manifest['min_runtime_version']}，"
            f"当前底座为 v{runtime_version}，请下载新版安装程序升级底座。"
        )
    req_files = (
        slot / "tools" / "cv.py",
        slot / "tools" / "mcp_server.py",
        slot / "desktop" / "tray_app.py",
    )
    for rf in req_files:
        if not rf.is_file() or _has_symlink_component(slot, rf):
            raise FileNotFoundError(f"槽位缺少核心入口文件: {rf}")
    return slot.resolve(), manifest


def read_current_pointer(base_dir: Path) -> dict[str, Any]:
    p = current_pointer_path(base_dir)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_current_pointer(
    base_dir: Path,
    active: str,
    *,
    previous: str | None = None,
    pending_verify: bool = False,
    rolled_back_from: str | None = None,
    runtime_version: int = RUNTIME_VERSION,
) -> dict[str, Any]:
    act = validate_version_str(active)
    prev = validate_version_str(previous) if previous else ""
    if prev == act:
        prev = ""
    payload: dict[str, Any] = {
        "active": act,
        "previous": prev,
        "pending_verify": bool(pending_verify),
        "runtime_version": int(runtime_version),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    if rolled_back_from:
        payload["rolled_back_from"] = validate_version_str(rolled_back_from)
    atomic_write_json(current_pointer_path(base_dir), payload)
    return payload


def list_valid_slots(
    base_dir: Path,
    *,
    runtime_version: int = RUNTIME_VERSION,
) -> list[str]:
    vdir = versions_dir(base_dir)
    if not vdir.is_dir():
        return []
    found: list[str] = []
    for child in sorted(vdir.iterdir(), key=lambda p: p.name):
        if not child.is_dir() or child.name.startswith("."):
            continue
        try:
            validate_slot(base_dir, child.name, runtime_version=runtime_version)
            found.append(child.name)
        except Exception:
            continue
    found.sort(key=lambda v: (parse_semver(v), v), reverse=True)
    return found


def resolve_active_slot(
    base_dir: Path,
    *,
    explicit_slot: str | None = None,
    runtime_version: int = RUNTIME_VERSION,
) -> tuple[str, Path, dict[str, Any]]:
    """解析并验证待启动槽位；若 current.json 受损则自动回退到 previous 或最新可用槽位。"""
    if explicit_slot:
        ver = validate_version_str(explicit_slot)
        slot_dir, mf = validate_slot(base_dir, ver, runtime_version=runtime_version)
        return ver, slot_dir, mf

    ptr = read_current_pointer(base_dir)
    candidates: list[str] = []
    for key in ("active", "previous"):
        val = str(ptr.get(key) or "").strip()
        if val and val not in candidates:
            candidates.append(val)
    for avail in list_valid_slots(base_dir, runtime_version=runtime_version):
        if avail not in candidates:
            candidates.append(avail)

    last_err: Exception | None = None
    for cand in candidates:
        try:
            slot_dir, mf = validate_slot(base_dir, cand, runtime_version=runtime_version)
            return cand, slot_dir, mf
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"未找到可用业务槽位 ({versions_dir(base_dir)}): {last_err}")


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0o170000
    return mode == stat.S_IFLNK


def install_bundle_zip(
    base_dir: Path,
    zip_path: Path,
    *,
    runtime_version: int = RUNTIME_VERSION,
    expected_version: str | None = None,
) -> dict[str, Any]:
    """安全解压业务热更包到 app/versions/<ver>/（防 ZipSlip、禁符号链接、原子落盘）。"""
    zp = Path(zip_path)
    if not zp.is_file():
        raise FileNotFoundError(f"业务包不存在: {zp}")

    vdir = versions_dir(base_dir)
    vdir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zp, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"业务包 CRC 校验失败: {bad}")
        infos = zf.infolist()
        if not infos:
            raise ValueError("业务包为空")
        if MANIFEST_NAME not in {info.filename.lstrip("./") for info in infos}:
            raise ValueError(f"业务包缺少根级 {MANIFEST_NAME}")

        for info in infos:
            if _is_zip_symlink(info):
                raise ValueError(f"拒绝包含符号链接的业务包成员: {info.filename}")
            raw_name = info.filename.replace("\\", "/")
            if raw_name.startswith("/") or re.match(r"^[A-Za-z]:", raw_name):
                raise ValueError(f"拒绝绝对路径成员: {info.filename}")
            parts = [p for p in raw_name.split("/") if p and p != "."]
            if any(p == ".." for p in parts):
                raise ValueError(f"拒绝路径穿越成员: {info.filename}")

        manifest_raw = json.loads(zf.read(MANIFEST_NAME).decode("utf-8"))
        if not isinstance(manifest_raw, dict):
            raise ValueError("业务包 app_manifest.json 格式无效")
        ver = validate_version_str(str(manifest_raw.get("version") or ""))
        if expected_version and validate_version_str(expected_version) != ver:
            raise ValueError(
                f"业务包版本不匹配: 期望 v{expected_version}，实际 v{ver}"
            )
        min_rt = int(manifest_raw.get("min_runtime_version", 1) or 1)
        if min_rt > int(runtime_version):
            raise RuntimeError(
                f"版本 v{ver} 需要底座 Runtime v{min_rt}（当前 v{runtime_version}），请更新安装器"
            )

        staging = Path(tempfile.mkdtemp(prefix=f".staging-{ver}-", dir=str(vdir)))
        try:
            for info in infos:
                raw_name = info.filename.replace("\\", "/")
                parts = [p for p in raw_name.split("/") if p and p != "."]
                if not parts:
                    continue
                target = staging.joinpath(*parts)
                if not _is_within(staging, target):
                    raise ValueError(f"解压路径越界: {info.filename}")
                if info.is_dir() or raw_name.endswith("/"):
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst, length=128 * 1024)

            # 在 staging 目录先做结构校验
            mf_staged = read_slot_manifest(staging)
            for req in (
                staging / "tools" / "cv.py",
                staging / "tools" / "mcp_server.py",
                staging / "desktop" / "tray_app.py",
            ):
                if not req.is_file():
                    raise ValueError(f"业务包缺少核心文件: {req.relative_to(staging)}")

            dest = vdir / ver
            backup_old: Path | None = None
            if dest.exists():
                backup_old = vdir / f".replacing-{ver}-{os.getpid()}-{int(time.time() * 1000)}"
                os.replace(dest, backup_old)
            try:
                os.replace(staging, dest)
            except Exception:
                if backup_old is not None and backup_old.exists() and not dest.exists():
                    try:
                        os.replace(backup_old, dest)
                    except OSError:
                        pass
                raise
            if backup_old is not None and backup_old.exists():
                shutil.rmtree(backup_old, ignore_errors=True)
        except Exception:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            raise

    slot_dir, verified_mf = validate_slot(base_dir, ver, runtime_version=runtime_version)
    return {
        "ok": True,
        "version": ver,
        "slot_dir": str(slot_dir),
        "manifest": verified_mf,
    }


def activate_slot(
    base_dir: Path,
    version: str,
    *,
    runtime_version: int = RUNTIME_VERSION,
    prune: bool = True,
) -> dict[str, Any]:
    """原子切换 current.json 指向已验证的新槽位，保留上一版作为回滚目标。"""
    ver = validate_version_str(version)
    validate_slot(base_dir, ver, runtime_version=runtime_version)
    cur = read_current_pointer(base_dir)
    old_active = str(cur.get("active") or "").strip()
    old_prev = str(cur.get("previous") or "").strip()
    new_prev = old_active if (old_active and old_active != ver) else old_prev
    ptr = write_current_pointer(
        base_dir,
        ver,
        previous=new_prev or None,
        pending_verify=(old_active != ver and bool(new_prev)),
        runtime_version=runtime_version,
    )
    # 切到新槽位时清空旧版本的崩溃记录
    _write_rollback_state(base_dir, {"version": ver, "crashes": 0})
    removed = prune_old_slots(base_dir, keep_versions=(ver, new_prev)) if prune else []
    return {"pointer": ptr, "pruned": removed}


def prune_old_slots(
    base_dir: Path,
    *,
    keep_versions: tuple[str, ...] = (),
    max_extra: int = 0,
) -> list[str]:
    """清理过旧槽位与遗留 staging 目录，永远保留 active / previous / keep_versions。"""
    vdir = versions_dir(base_dir)
    if not vdir.is_dir():
        return []
    ptr = read_current_pointer(base_dir)
    protected = {
        str(v).strip()
        for v in (ptr.get("active"), ptr.get("previous"), *keep_versions)
        if str(v or "").strip()
    }
    removed: list[str] = []
    extra_candidates: list[Path] = []
    for child in sorted(vdir.iterdir(), key=lambda p: p.name):
        if not child.is_dir():
            continue
        if child.name.startswith((".staging-", ".replacing-")):
            try:
                shutil.rmtree(child, ignore_errors=True)
                removed.append(child.name)
            except OSError:
                pass
            continue
        if child.name in protected:
            continue
        extra_candidates.append(child)

    extra_candidates.sort(key=lambda p: (parse_semver(p.name), p.name), reverse=True)
    for victim in extra_candidates[max(0, int(max_extra)):]:
        try:
            shutil.rmtree(victim)
            removed.append(victim.name)
        except OSError:
            pass
    return removed


def _read_rollback_state(base_dir: Path) -> dict[str, Any]:
    p = rollback_state_path(base_dir)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_rollback_state(base_dir: Path, state: dict[str, Any]) -> None:
    try:
        atomic_write_json(rollback_state_path(base_dir), state)
    except OSError:
        pass


def mark_slot_healthy(base_dir: Path, version: str) -> None:
    """槽位稳定运行后清除 pending_verify 标志与崩溃计数。"""
    ver = validate_version_str(version)
    ptr = read_current_pointer(base_dir)
    if ptr.get("active") == ver and ptr.get("pending_verify"):
        write_current_pointer(
            base_dir,
            ver,
            previous=ptr.get("previous") or None,
            pending_verify=False,
            runtime_version=int(ptr.get("runtime_version") or RUNTIME_VERSION),
        )
    _write_rollback_state(base_dir, {"version": ver, "crashes": 0})


def record_worker_exit(
    base_dir: Path,
    active_version: str,
    exit_code: int,
    uptime_sec: float,
    *,
    crash_window_sec: float = CRASH_WINDOW_SEC,
    crash_threshold: int = CRASH_THRESHOLD,
    runtime_version: int = RUNTIME_VERSION,
) -> dict[str, Any]:
    """根据子进程退出码与存活时长决定守护底座的下一步动作:
    - exit_code == 0 -> {"action": "exit", "code": 0}
    - exit_code == EXIT_HOT_RELOAD (42) -> {"action": "reload"}
    - 快速崩溃累计达阈值且存在有效 previous -> 原子回滚并返回 {"action": "rollback", ...}
    - 快速崩溃首次 -> {"action": "retry", ...}
    - 长时间运行后非零退出 -> {"action": "exit", "code": exit_code}
    """
    ver = validate_version_str(active_version)
    code = int(exit_code)
    if code == EXIT_HOT_RELOAD:
        _write_rollback_state(base_dir, {"version": ver, "crashes": 0})
        return {"action": "reload", "code": code}
    if code == 0:
        mark_slot_healthy(base_dir, ver)
        return {"action": "exit", "code": 0}

    if float(uptime_sec) >= float(crash_window_sec):
        mark_slot_healthy(base_dir, ver)
        return {"action": "exit", "code": code}

    # 快速启动崩溃路径
    st = _read_rollback_state(base_dir)
    crashes = int(st.get("crashes") or 0) + 1 if st.get("version") == ver else 1
    _write_rollback_state(
        base_dir,
        {
            "version": ver,
            "crashes": crashes,
            "last_exit_code": code,
            "last_uptime_sec": round(float(uptime_sec), 3),
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        },
    )

    if crashes >= int(crash_threshold):
        ptr = read_current_pointer(base_dir)
        prev = str(ptr.get("previous") or "").strip()
        if prev and prev != ver:
            try:
                validate_slot(base_dir, prev, runtime_version=runtime_version)
                write_current_pointer(
                    base_dir,
                    prev,
                    previous=None,
                    pending_verify=False,
                    rolled_back_from=ver,
                    runtime_version=runtime_version,
                )
                _write_rollback_state(
                    base_dir,
                    {"version": prev, "crashes": 0, "rolled_back_from": ver},
                )
                return {
                    "action": "rollback",
                    "target": prev,
                    "failed": ver,
                    "crashes": crashes,
                    "code": code,
                }
            except Exception:
                pass
        return {"action": "exit", "code": code, "crashes": crashes}

    return {"action": "retry", "version": ver, "crashes": crashes, "code": code}
