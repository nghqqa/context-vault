#!/usr/bin/env python3
"""Context Vault 桌面端 EXE 构建脚本 (固化原生 DLL 与模块覆盖校验).

用法: python desktop/build.py [--version x.y.z]
前置: pip install pyinstaller pystray pillow
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

DESKTOP = Path(__file__).resolve().parent
ROOT = DESKTOP.parent

# conda 布局的原生 DLL (PyInstaller 自动收集漏掉的坑):
# sqlite3.dll / ffi*.dll / zstd.dll / libssl*.dll / libcrypto*.dll 在 <prefix>/Library/bin 而非 DLLs/
# 注: zstandard.backend_c.pyd 在 conda Windows 下动态链接 zstd.dll，漏打会导致冻结 EXE 静默回退到 node 子进程
CONDA_BIN = Path(sys.executable).parent / "Library" / "bin"
DLLS = ["sqlite3.dll", "ffi-8.dll", "ffi-7.dll", "ffi.dll", "zstd.dll", "libzstd.dll"]
DLL_GLOBS = ["libssl*.dll", "libcrypto*.dll"]


def _strip_toml_comment(line: str) -> str:
    """移除 TOML 行内注释 (#)，保留引号内的 #。"""
    quote = None
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if quote == '"' and ch == "\\":
            escaped = True
            continue
        if ch in ('"', "'"):
            if quote is None:
                quote = ch
            elif quote == ch:
                quote = None
            continue
        if ch == "#" and quote is None:
            return line[:idx]
    return line


def _parse_py_modules_fallback(text: str) -> list[str]:
    """Python 3.9/3.10 纯标准库兜底解析 [tool.setuptools].py-modules (零第三方依赖)。"""
    in_section = False
    in_array = False
    array_chunks: list[str] = []
    for raw_line in text.splitlines():
        line = _strip_toml_comment(raw_line).strip()
        if not line:
            continue
        if not in_array:
            sec_m = re.match(r"^\[([^\[\]]+)\]$", line)
            if sec_m:
                in_section = sec_m.group(1).strip() == "tool.setuptools"
                continue
            if not in_section:
                continue
            key_m = re.match(r"^py-modules\s*=\s*\[(.*)$", line)
            if not key_m:
                continue
            rest = key_m.group(1)
            in_array = True
            if "]" in rest:
                body, tail = rest.split("]", 1)
                if tail.strip():
                    raise ValueError(f"py-modules 数组末尾存在无效内容: {tail!r}")
                array_chunks.append(body)
                in_array = False
                break
            array_chunks.append(rest)
        else:
            if "]" in line:
                body, tail = line.split("]", 1)
                if tail.strip():
                    raise ValueError(f"py-modules 数组末尾存在无效内容: {tail!r}")
                array_chunks.append(body)
                in_array = False
                break
            array_chunks.append(line)

    if in_array:
        raise ValueError("pyproject.toml 中 [tool.setuptools].py-modules 数组未闭合")
    if not array_chunks:
        raise ValueError("pyproject.toml 缺少 [tool.setuptools].py-modules")

    raw_body = " ".join(array_chunks)
    token_re = re.compile(r'"([^"\\]*(?:\\.[^"\\]*)*)"|\'([^\']*)\'|,|(\S+)')
    modules: list[str] = []
    for m in token_re.finditer(raw_body):
        if m.group(3) is not None:
            raise ValueError(f"py-modules 中存在无效项: {m.group(3)!r}")
        val = m.group(1) if m.group(1) is not None else m.group(2)
        if val is not None:
            val = val.strip()
            if not val:
                raise ValueError("py-modules 中不允许空模块名")
            modules.append(val)
    if not modules:
        raise ValueError("[tool.setuptools].py-modules 不能为空")
    return list(dict.fromkeys(modules))


def load_py_modules(pyproject_path: Path | None = None) -> list[str]:
    """从 pyproject.toml 读取 [tool.setuptools].py-modules (构建清单唯一数据源)。"""
    path = Path(pyproject_path) if pyproject_path is not None else (ROOT / "pyproject.toml")
    text = path.read_text(encoding="utf-8")
    try:
        import tomllib  # Python 3.11+ stdlib
    except ImportError:
        return _parse_py_modules_fallback(text)
    data = tomllib.loads(text)
    mods = data.get("tool", {}).get("setuptools", {}).get("py-modules")
    if not isinstance(mods, list) or not mods or not all(isinstance(m, str) and m.strip() for m in mods):
        raise ValueError(f"{path} 缺少有效的 [tool.setuptools].py-modules")
    return list(dict.fromkeys(m.strip() for m in mods))


def verify_hidden_imports_cover(hidden_imports: list[str] | set[str], py_modules: list[str]) -> None:
    """校验打包 hidden_imports 完整覆盖 pyproject.toml 全部 py-modules。"""
    present = set(hidden_imports)
    missing = [m for m in py_modules if m not in present]
    if missing:
        raise RuntimeError(
            f"hidden_imports 未覆盖 pyproject.toml 中的 py-modules ({len(missing)} 个): {', '.join(missing)}"
        )


def collect_hidden_imports(
    pyproject_path: Path | None = None,
    *,
    extra_modules: tuple[str, ...] = ("tray_ui",),
    include_optional: bool = True,
) -> list[str]:
    """以 pyproject.toml py-modules 为唯一数据源合并桌面端专属与可选依赖模块。"""
    py_modules = load_py_modules(pyproject_path)
    merged = list(dict.fromkeys([*py_modules, *extra_modules]))
    if include_optional and importlib.util.find_spec("zstandard") is not None and "zstandard" not in merged:
        merged.append("zstandard")
    verify_hidden_imports_cover(merged, py_modules)
    return merged


def _write_sha256(dist_dir: Path, exe_name: str = "ContextVault.exe") -> None:
    exe = dist_dir / exe_name
    if not exe.is_file():
        return
    h = hashlib.sha256()
    with exe.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    digest = h.hexdigest().lower()
    out = dist_dir / "SHA256SUMS.txt"
    out.write_text(f"{digest}  {exe_name}\n", encoding="utf-8")
    print(f"SHA256SUMS.txt: {digest}  {exe_name}")


def _regenerate_ico() -> None:
    """使用 tray_ui 生成标准 Win32 多尺寸 DIB+PNG 图标, 确保资源管理器图标一致."""
    if str(DESKTOP) not in sys.path:
        sys.path.insert(0, str(DESKTOP))
    import tray_ui
    ico = DESKTOP / "assets" / "icon.ico"
    tray_ui.save_brand_ico(ico)
    print(f"Icon regenerated: {ico} ({ico.stat().st_size} bytes)")


def _refresh_icon_cache(exe_path: Path) -> None:
    """通知 Windows Shell 刷新 EXE 与目录图标缓存 (best-effort)."""
    if sys.platform != "win32":
        return
    try:
        shell32 = ctypes.windll.shell32
        shell32.SHChangeNotify(0x00002000, 0x0005, str(exe_path), None)
        shell32.SHChangeNotify(0x00001000, 0x0005, str(exe_path.parent), None)
        shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass
    try:
        subprocess.run(["ie4uinit.exe", "-show"], capture_output=True, timeout=5)
    except Exception:
        pass


def _is_same_path(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return str(a).lower() == str(b).lower()


def build_pyinstaller_cmd(
    *,
    hidden_imports: list[str],
    distpath: Path,
    workpath: Path,
    specpath: Path,
    icon_path: Path | None = None,
) -> list[str]:
    """构建 PyInstaller 命令行 (纯函数, 便于单元测试与隔离构建校验)。"""
    ico = icon_path if icon_path is not None else (DESKTOP / "assets" / "icon.ico")
    cmd = ["pyinstaller", "--noconfirm", "--onefile", "--noconsole",
           "--name", "ContextVault",
           "--icon", str(ico),
           "--paths", str(DESKTOP),
           "--paths", str(ROOT / "tools")]
    for mod in hidden_imports:
        cmd.extend(["--hidden-import", mod])
    sep = ";" if sys.platform.startswith("win") else ":"
    cmd.extend([
           # 排除 Pillow/环境误带入的重型科学计算与测试库, 体积减半并加快冷启解压
           "--exclude-module", "numpy",
           "--exclude-module", "scipy",
           "--exclude-module", "pandas",
           "--exclude-module", "matplotlib",
           "--exclude-module", "pytest",
           "--exclude-module", "tkinter",
           "--exclude-module", "IPython",
           "--exclude-module", "PIL.ImageQt",
           "--exclude-module", "PIL.ImageTk",
           f"--add-data={ROOT / 'tools' / 'ui'}{sep}ui",
           "--distpath", str(distpath),
           "--workpath", str(workpath),
           "--specpath", str(specpath),
           str(DESKTOP / "tray_app.py")])
    seen_dlls = set()
    for dll in DLLS:  # 存在才加 (python.org 官方 Python 无需)
        for cand in (CONDA_BIN / dll, Path(sys.executable).parent / "DLLs" / dll):
            if cand.exists() and cand.name.lower() not in seen_dlls:
                seen_dlls.add(cand.name.lower())
                cmd.insert(-1, f"--add-binary={cand}{sep}.")
                break
    for pat in DLL_GLOBS:
        for base in (CONDA_BIN, Path(sys.executable).parent / "DLLs"):
            if base.is_dir():
                for cand in sorted(base.glob(pat)):
                    if cand.name.lower() not in seen_dlls:
                        seen_dlls.add(cand.name.lower())
                        cmd.insert(-1, f"--add-binary={cand}{sep}.")
    return cmd


def main(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description="Build standalone ContextVault executable")
    ap.add_argument("--version", default=None, help="Expected cv.VERSION string to verify before build")
    ap.add_argument("--distpath", default=None, help="Output directory for ContextVault.exe (default: dist/)")
    ap.add_argument("--workpath", default=None, help="PyInstaller work directory (default: desktop/build/)")
    ap.add_argument("--specpath", default=None, help="PyInstaller spec directory (default: desktop/build/)")
    ap.add_argument("--no-kill", action="store_true", help="Do not terminate running ContextVault.exe instances")
    ap.add_argument("--no-regen-ico", action="store_true", help="Reuse existing desktop/assets/icon.ico without regenerating")
    ap.add_argument("--no-icon-cache", action="store_true", help="Skip refreshing Windows Shell icon cache")
    ap.add_argument("--no-sha256", action="store_true", help="Skip generating SHA256SUMS.txt in distpath")
    ap.add_argument("--sync-site", action="store_true", help="Sync docs/site/index.html to nginx site after build")
    args = ap.parse_args(argv)

    sys.path.insert(0, str(ROOT / "tools"))
    import cv_core as _cc  # noqa: F401
    import cv as _cv
    cur_ver = getattr(_cv, "VERSION", "")
    if args.version and args.version.lstrip("vV") != str(cur_ver).lstrip("vV"):
        raise SystemExit(f"--version={args.version!r} 与源码 cv.VERSION={cur_ver!r} 不一致，请先对齐源码版本号")

    default_dist = ROOT / "dist"
    default_work = DESKTOP / "build"
    distpath = Path(args.distpath).resolve() if args.distpath else default_dist
    workpath = Path(args.workpath).resolve() if args.workpath else default_work
    specpath = Path(args.specpath).resolve() if args.specpath else workpath
    isolated_out = not _is_same_path(distpath, default_dist)
    distpath.mkdir(parents=True, exist_ok=True)
    workpath.mkdir(parents=True, exist_ok=True)
    specpath.mkdir(parents=True, exist_ok=True)

    # 1) 重新生成标准 Win32 多尺寸 DIB+PNG 图标 (除非显式 --no-regen-ico)
    ico_path = DESKTOP / "assets" / "icon.ico"
    if not args.no_regen_ico or not ico_path.is_file():
        _regenerate_ico()
    else:
        print(f"[build] reusing existing icon: {ico_path}")

    # 2) 仅在默认输出目录且未指定 --no-kill 时才清理占用的同名实例; 隔离构建绝不终止生产进程
    skip_kill = bool(args.no_kill or isolated_out)
    if skip_kill:
        print(f"[build] skipping taskkill (no_kill={args.no_kill}, isolated_out={isolated_out})")
    else:
        subprocess.run(["taskkill", "/IM", "ContextVault.exe", "/F"], capture_output=True)

    pyproject_path = ROOT / "pyproject.toml"
    py_modules = load_py_modules(pyproject_path)
    hidden_imports = collect_hidden_imports(pyproject_path)
    verify_hidden_imports_cover(hidden_imports, py_modules)
    print(f"[build] py-modules={len(py_modules)}, hidden_imports={len(hidden_imports)}: {', '.join(hidden_imports)}")
    print(f"[build] distpath={distpath}, workpath={workpath}, specpath={specpath}")

    cmd = build_pyinstaller_cmd(
        hidden_imports=hidden_imports,
        distpath=distpath,
        workpath=workpath,
        specpath=specpath,
        icon_path=ico_path,
    )
    print(" ".join(cmd))
    r = subprocess.run(cmd)
    if r.returncode != 0:
        if skip_kill and (distpath / "ContextVault.exe").exists():
            print(f"[build] hint: 产物 {distpath / 'ContextVault.exe'} 若被进程占用，请关闭对应实例或改用独立 --distpath", file=sys.stderr)
        sys.exit(r.returncode)
    if not args.no_icon_cache and not isolated_out:
        _refresh_icon_cache(distpath / "ContextVault.exe")
    if not args.no_sha256:
        _write_sha256(distpath)
    if args.sync_site:
        sync_cmd = [sys.executable, str(DESKTOP / "sync_site.py"), "--skip-pages"]
        if cur_ver:
            sync_cmd.extend(["--expect-version", str(cur_ver).lstrip("vV")])
        sr = subprocess.run(sync_cmd)
        if sr.returncode != 0:
            sys.exit(sr.returncode)
    sys.exit(0)


if __name__ == "__main__":
    main()
