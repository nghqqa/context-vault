#!/usr/bin/env python3
"""Context Vault 桌面端 EXE 构建脚本 (固化原生 DLL 与模块覆盖校验).

用法: python desktop/build.py [--version x.y.z]
前置: pip install pyinstaller pystray pillow
"""
from __future__ import annotations

import argparse
import ast
import ctypes
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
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


# 底座固定包含的标准库与运行期核心依赖（保证后续纯 Python 业务包热更新零缺模块）
RUNTIME_STDLIB_BASE = (
    "argparse", "array", "ast", "base64", "binascii", "bisect", "bz2", "calendar",
    "codecs", "collections", "collections.abc", "concurrent", "concurrent.futures",
    "configparser", "contextlib", "copy", "csv", "ctypes", "ctypes.wintypes",
    "dataclasses", "datetime", "decimal", "difflib", "email", "email.header",
    "email.message", "email.parser", "email.policy", "email.utils", "enum", "errno",
    "fnmatch", "fractions", "functools", "gc", "getopt", "getpass", "glob", "gzip",
    "hashlib", "heapq", "hmac", "html", "html.entities", "html.parser", "http",
    "http.client", "http.cookies", "http.server", "importlib", "importlib.abc",
    "importlib.machinery", "importlib.metadata", "importlib.resources", "importlib.util",
    "inspect", "io", "ipaddress", "itertools", "json", "keyword", "linecache", "locale",
    "logging", "logging.handlers", "lzma", "math", "mimetypes", "mmap",
    "multiprocessing", "netrc", "ntpath", "numbers", "operator", "os", "pathlib",
    "pickle", "pkgutil", "platform", "plistlib", "posixpath", "pprint", "queue",
    "random", "re", "reprlib", "runpy", "secrets", "select", "selectors", "shlex",
    "shutil", "signal", "socket", "socketserver", "sqlite3", "ssl", "stat", "statistics",
    "string", "struct", "subprocess", "sysconfig", "tarfile", "tempfile", "textwrap",
    "threading", "time", "token", "tokenize", "traceback", "types", "typing",
    "unicodedata", "urllib", "urllib.error", "urllib.parse", "urllib.request",
    "urllib.response", "uuid", "warnings", "weakref", "webbrowser", "winreg",
    "xml", "xml.etree", "xml.etree.ElementTree", "zipfile", "zlib",
)
RUNTIME_THIRD_PARTY = (
    "pystray",
    "PIL", "PIL.Image", "PIL.ImageDraw", "PIL.ImageFilter", "PIL.ImageFont",
    "zstandard",
    "webview", "webview.platforms.winforms", "pythonnet", "clr_loader", "bottle", "proxy_tools",
)
RUNTIME_COLLECT_ALL = ("webview", "pythonnet", "clr_loader")
EXCLUDED_HEAVY_MODULES = (
    "numpy", "scipy", "pandas", "matplotlib", "pytest", "playwright",
    "tkinter", "IPython", "PIL.ImageQt", "PIL.ImageTk",
    "PyInstaller", "setuptools", "pkg_resources", "pip", "wheel",
    "unittest", "doctest", "pydoc", "lib2to3", "test",
)


def _write_sha256_entries(dist_dir: Path, names: list[str]) -> Path:
    lines: list[str] = []
    for exe_name in names:
        fp = dist_dir / exe_name
        if not fp.is_file():
            continue
        h = hashlib.sha256()
        with fp.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        digest = h.hexdigest().lower()
        lines.append(f"{digest}  {fp.name}")
        print(f"SHA256: {digest}  {fp.name} ({fp.stat().st_size:,} bytes)")
    out = dist_dir / "SHA256SUMS.txt"
    out.write_bytes(("\n".join(lines) + ("\n" if lines else "")).encode("utf-8"))
    return out


def _write_sha256(dist_dir: Path, exe_name: str = "ContextVault.exe") -> None:
    _write_sha256_entries(dist_dir, [exe_name])


def _load_runtime_slots():
    if str(DESKTOP) not in sys.path:
        sys.path.insert(0, str(DESKTOP))
    import runtime_slots
    return runtime_slots


def collect_runtime_hidden_imports(pyproject_path: Path | None = None) -> tuple[list[str], list[str]]:
    """收集固定底座所需的 stdlib + 第三方运行库，并返回应从底座排除的业务模块清单。"""
    py_modules = load_py_modules(pyproject_path)
    business_excludes = list(dict.fromkeys([*py_modules, "tray_app", "tray_ui"]))
    biz_set = set(business_excludes)

    discovered: set[str] = set(RUNTIME_STDLIB_BASE)
    for third in RUNTIME_THIRD_PARTY:
        if importlib.util.find_spec(third.split(".", 1)[0]) is not None:
            discovered.add(third)
    discovered.add("runtime_slots")

    import sysconfig
    stdlib_dir = Path(sysconfig.get_paths()["stdlib"]).resolve()
    plat_stdlib_dir = Path(sysconfig.get_paths().get("platstdlib", stdlib_dir)).resolve()

    def _is_stdlib_spec(spec) -> bool:
        if spec is None:
            return False
        origin = getattr(spec, "origin", None)
        if origin in ("built-in", "frozen", None):
            return spec.name in sys.builtin_module_names
        try:
            op = Path(origin).resolve()
        except OSError:
            return False
        if "site-packages" in op.parts or "dist-packages" in op.parts:
            return False
        for root_dir in (stdlib_dir, plat_stdlib_dir):
            try:
                op.relative_to(root_dir)
                return True
            except ValueError:
                continue
        return False

    scan_paths: list[Path] = []
    # 仅扫描正式发布的 py-modules、插件与桌面运行期脚本（不扫 tools/ 下的测试/开发辅助脚本）
    for mod in py_modules:
        fp = ROOT / "tools" / f"{mod}.py"
        if fp.is_file():
            scan_paths.append(fp)
    plug_src = ROOT / "plugins" / "context-vault-agy" / "src"
    if plug_src.is_dir():
        scan_paths.extend(sorted(plug_src.glob("*.py")))
    for name in ("launcher.py", "runtime_slots.py", "tray_app.py", "tray_ui.py"):
        fp = DESKTOP / name
        if fp.is_file():
            scan_paths.append(fp)
    for p in scan_paths:
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        except Exception:
            continue
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names if a.name]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            for nm in names:
                top = nm.split(".", 1)[0]
                if top in biz_set or top.startswith("_") or top in EXCLUDED_HEAVY_MODULES:
                    continue
                try:
                    spec = importlib.util.find_spec(top)
                except (ImportError, ValueError):
                    spec = None
                if _is_stdlib_spec(spec):
                    discovered.add(top)
                    if "." in nm:
                        try:
                            sub_spec = importlib.util.find_spec(nm)
                            if _is_stdlib_spec(sub_spec):
                                discovered.add(nm)
                        except (ImportError, ValueError):
                            pass

    # 只保留当前 Python 解释器实际可解析的模块
    valid_imports: list[str] = []
    for mod in sorted(discovered):
        try:
            if importlib.util.find_spec(mod) is not None:
                valid_imports.append(mod)
        except (ImportError, ValueError):
            continue
    return valid_imports, business_excludes


def build_app_bundle(
    version: str,
    distpath: Path,
    *,
    pyproject_path: Path | None = None,
) -> Path:
    """构建轻量业务热更包 ContextVault-app-v<version>.zip (~800 KiB，纯标准库 ~1s 出包)。"""
    rs = _load_runtime_slots()
    ver = rs.validate_version_str(version)
    py_modules = load_py_modules(pyproject_path or (ROOT / "pyproject.toml"))
    distpath = Path(distpath).resolve()
    distpath.mkdir(parents=True, exist_ok=True)
    zip_path = distpath / f"ContextVault-app-v{ver}.zip"

    manifest = {
        "version": ver,
        "min_runtime_version": rs.RUNTIME_VERSION,
        "entry": "desktop/tray_app.py",
        "mcp_module": "mcp_server",
        "py_modules": py_modules,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }

    entries: list[tuple[str, Path]] = []
    for mod in py_modules:
        src = ROOT / "tools" / f"{mod}.py"
        if not src.is_file():
            raise FileNotFoundError(f"缺少 py-module 源文件: {src}")
        entries.append((f"tools/{mod}.py", src))

    ui_root = ROOT / "tools" / "ui"
    if not ui_root.is_dir():
        raise FileNotFoundError(f"缺少 Web 控制台目录: {ui_root}")
    for fp in sorted(ui_root.rglob("*")):
        if fp.is_file() and "__pycache__" not in fp.parts and fp.suffix != ".pyc":
            rel = fp.relative_to(ROOT).as_posix()
            entries.append((rel, fp))

    for rel_str in (
        "desktop/tray_app.py",
        "desktop/tray_ui.py",
        "desktop/runtime_slots.py",
        "desktop/assets/icon.ico",
    ):
        fp = ROOT / rel_str
        if fp.is_file():
            entries.append((rel_str, fp))

    plugin_root = ROOT / "plugins" / "context-vault-agy"
    if plugin_root.is_dir():
        for fp in sorted(plugin_root.rglob("*")):
            if fp.is_file() and "__pycache__" not in fp.parts and fp.suffix != ".pyc":
                rel = fp.relative_to(ROOT).as_posix()
                entries.append((rel, fp))

    tmp_zip = zip_path.with_suffix(".zip.tmp")
    try:
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            zf.writestr(rs.MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
            for arcname, src in entries:
                zf.write(src, arcname=arcname)
        os.replace(tmp_zip, zip_path)
    except Exception:
        if tmp_zip.exists():
            try:
                tmp_zip.unlink()
            except OSError:
                pass
        raise
    print(f"[build] app-bundle OK: {zip_path.name} ({zip_path.stat().st_size:,} bytes, {len(entries)} files)")
    return zip_path


def build_runtime_pyinstaller_cmd(
    *,
    hidden_imports: list[str],
    business_excludes: list[str],
    distpath: Path,
    workpath: Path,
    specpath: Path,
    icon_path: Path | None = None,
) -> list[str]:
    """构建固定底座 PyInstaller --onedir 命令行（零业务代码、全标准库与原生 DLL）。"""
    ico = icon_path if icon_path is not None else (DESKTOP / "assets" / "icon.ico")
    sep = ";" if sys.platform.startswith("win") else ":"
    cmd = [
        "pyinstaller", "--noconfirm", "--onedir", "--noconsole",
        "--name", "ContextVault",
        "--icon", str(ico),
        "--paths", str(DESKTOP),
    ]
    for mod in hidden_imports:
        cmd.extend(["--hidden-import", mod])
    for pkg in RUNTIME_COLLECT_ALL:
        if importlib.util.find_spec(pkg) is not None:
            cmd.extend(["--collect-all", pkg])
    for ex in (*EXCLUDED_HEAVY_MODULES, *business_excludes):
        cmd.extend(["--exclude-module", ex])
    cmd.extend([
        "--distpath", str(distpath),
        "--workpath", str(workpath),
        "--specpath", str(specpath),
        str(DESKTOP / "launcher.py"),
    ])
    seen_dlls = set()
    for dll in DLLS:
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


def find_iscc() -> Path | None:
    """定位本机 Inno Setup 6 编译器 ISCC.exe。"""
    for env_key in ("ISCC_PATH", "INNO_SETUP_ISCC"):
        raw = (os.environ.get(env_key) or "").strip()
        if raw and Path(raw).is_file():
            return Path(raw)
    which = shutil.which("ISCC.exe") or shutil.which("iscc")
    if which:
        return Path(which)
    local_app = os.environ.get("LOCALAPPDATA", "")
    for cand in (
        Path(local_app) / "Programs" / "Inno Setup 6" / "ISCC.exe" if local_app else None,
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ):
        if cand is not None and cand.is_file():
            return cand
    return None


def build_runtime_dir(
    version: str,
    distpath: Path,
    workpath: Path,
    specpath: Path,
    *,
    icon_path: Path | None = None,
    bundle_zip: Path | None = None,
) -> tuple[Path, Path]:
    """构建固定底座目录 dist/ContextVault-runtime/ContextVault/ 并预装初始业务槽位。"""
    rs = _load_runtime_slots()
    ver = rs.validate_version_str(version)
    rt_parent = Path(distpath).resolve() / "ContextVault-runtime"
    rt_dir = rt_parent / "ContextVault"
    rt_work = Path(workpath).resolve() / "runtime"
    rt_spec = Path(specpath).resolve() / "runtime"
    for d in (rt_parent, rt_work, rt_spec):
        d.mkdir(parents=True, exist_ok=True)

    hidden_imports, biz_excludes = collect_runtime_hidden_imports(ROOT / "pyproject.toml")
    cmd = build_runtime_pyinstaller_cmd(
        hidden_imports=hidden_imports,
        business_excludes=biz_excludes,
        distpath=rt_parent,
        workpath=rt_work,
        specpath=rt_spec,
        icon_path=icon_path,
    )
    print(f"[build-runtime] stdlib/runtime imports={len(hidden_imports)}, excluded business={len(biz_excludes)}")
    r = subprocess.run(cmd)
    if r.returncode != 0:
        raise RuntimeError(f"PyInstaller --onedir 底座构建失败 (rc={r.returncode})")

    zp = bundle_zip if (bundle_zip and Path(bundle_zip).is_file()) else build_app_bundle(ver, distpath)
    app_sub = rt_dir / "app"
    if app_sub.exists():
        shutil.rmtree(app_sub)
    rs.install_bundle_zip(rt_dir, zp, runtime_version=rs.RUNTIME_VERSION, expected_version=ver)
    rs.write_current_pointer(rt_dir, ver, pending_verify=False, runtime_version=rs.RUNTIME_VERSION)
    # 写入免 Python 的 cv CLI 垫片，供安装器可选注册至用户 PATH
    bin_dir = rt_dir / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (bin_dir / "cv.cmd").write_bytes(b'@echo off\r\n"%~dp0..\\ContextVault.exe" --cli %*\r\n')
    print(f"[build-runtime] OK: {rt_dir} (initial slot v{ver}, bin/cv.cmd ready)")
    return rt_dir, zp


def build_installer_exe(
    version: str,
    distpath: Path,
    runtime_dir: Path,
    *,
    icon_path: Path | None = None,
) -> Path:
    """调用 Inno Setup 6 (ISCC.exe) 将固定底座与初始槽位编译为单文件安装程序。"""
    iscc = find_iscc()
    if iscc is None:
        raise FileNotFoundError(
            "未找到 Inno Setup 6 (ISCC.exe)，请先运行 `winget install JRSoftware.InnoSetup` 或设置 ISCC_PATH"
        )
    rs = _load_runtime_slots()
    ver = rs.validate_version_str(version)
    iss_file = DESKTOP / "installer.iss"
    ico = icon_path if icon_path is not None else (DESKTOP / "assets" / "icon.ico")
    out_dir = Path(distpath).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(iscc),
        f"/DMyAppVersion={ver}",
        f"/DSourceDir={Path(runtime_dir).resolve()}",
        f"/DOutputDir={out_dir}",
        f"/DIconFile={ico.resolve()}",
        str(iss_file),
    ]
    print("[build-installer]", " ".join(cmd))
    r = subprocess.run(cmd)
    if r.returncode != 0:
        raise RuntimeError(f"ISCC 编译安装程序失败 (rc={r.returncode})")
    setup_exe = out_dir / f"ContextVault-Setup-v{ver}.exe"
    if not setup_exe.is_file():
        raise FileNotFoundError(f"预期安装程序未生成: {setup_exe}")
    print(f"[build-installer] OK: {setup_exe.name} ({setup_exe.stat().st_size:,} bytes)")
    return setup_exe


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
    ap = argparse.ArgumentParser(description="Build standalone ContextVault executable / hot-update bundle / installer")
    ap.add_argument(
        "--mode",
        choices=("onefile", "app-bundle", "runtime", "installer"),
        default="onefile",
        help="Build mode: onefile (legacy portable), app-bundle (~800KB hot zip), runtime (--onedir base), installer (Inno Setup)",
    )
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

    target_ver = (args.version or str(cur_ver)).lstrip("vV")
    if args.mode == "app-bundle":
        zp = build_app_bundle(target_ver, distpath)
        if not args.no_sha256:
            _write_sha256_entries(distpath, [zp.name])
        sys.exit(0)
    if args.mode == "runtime":
        rt_dir, zp = build_runtime_dir(target_ver, distpath, workpath, specpath, icon_path=ico_path)
        if not args.no_sha256:
            _write_sha256_entries(distpath, [zp.name])
        sys.exit(0)
    if args.mode == "installer":
        rt_dir, zp = build_runtime_dir(target_ver, distpath, workpath, specpath, icon_path=ico_path)
        setup_exe = build_installer_exe(target_ver, distpath, rt_dir, icon_path=ico_path)
        if not args.no_sha256:
            _write_sha256_entries(distpath, [setup_exe.name, zp.name])
        sys.exit(0)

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
