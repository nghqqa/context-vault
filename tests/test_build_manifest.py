"""构建清单单一数据源、EXE 模块覆盖校验与 tools/ 模块依赖图验收测试。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DESKTOP_BUILD = ROOT / "desktop" / "build.py"
DESKTOP_RELEASE = ROOT / "desktop" / "release.py"
DESKTOP_SYNC = ROOT / "desktop" / "sync_site.py"
PYPROJECT = ROOT / "pyproject.toml"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _parse_py_modules_stdlib(pyproject_path: Path) -> list[str]:
    """仅用 Python 3.9+ 标准库解析 [tool.setuptools].py-modules。"""
    import re

    text = pyproject_path.read_text(encoding="utf-8")
    try:
        import tomllib  # Python 3.11+ stdlib
    except ImportError:
        in_section = False
        in_array = False
        chunks: list[str] = []
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            if not in_array:
                sec = re.match(r"^\[([^\[\]]+)\]$", line)
                if sec:
                    in_section = sec.group(1).strip() == "tool.setuptools"
                    continue
                if not in_section:
                    continue
                km = re.match(r"^py-modules\s*=\s*\[(.*)$", line)
                if not km:
                    continue
                rest = km.group(1)
                if "]" in rest:
                    chunks.append(rest.split("]", 1)[0])
                    break
                in_array = True
                chunks.append(rest)
            else:
                if "]" in line:
                    chunks.append(line.split("]", 1)[0])
                    in_array = False
                    break
                chunks.append(line)
        assert not in_array and chunks, "pyproject.toml 缺少或未闭合 [tool.setuptools].py-modules"
        mods = re.findall(r'"([^"]+)"|\'([^\']+)\'', " ".join(chunks))
        return list(dict.fromkeys((a or b).strip() for a, b in mods if (a or b).strip()))
    data = tomllib.loads(text)
    mods = data.get("tool", {}).get("setuptools", {}).get("py-modules")
    assert isinstance(mods, list) and mods, "pyproject.toml 缺少有效的 [tool.setuptools].py-modules"
    return list(dict.fromkeys(str(m).strip() for m in mods if str(m).strip()))


def test_pyproject_py_modules_covers_all_cv_modules():
    """独立校验: 确保开源 CI 能拦截漏登记的 tools/cv_*.py 或核心入口模块。"""
    mods = set(_parse_py_modules_stdlib(PYPROJECT))
    disk_cv = sorted(p.stem for p in (ROOT / "tools").glob("cv_*.py"))
    required = [*disk_cv, "cv", "mcp_server", "aml_adapter"]
    missing = [m for m in required if m not in mods]
    assert not missing, f"pyproject.toml [tool.setuptools].py-modules 漏登记: {missing}"


def test_load_py_modules_and_fallback_match():
    build = _load("_test_desktop_build", DESKTOP_BUILD)
    mods = build.load_py_modules(PYPROJECT)
    fb_mods = build._parse_py_modules_fallback(PYPROJECT.read_text(encoding="utf-8"))
    assert mods == fb_mods
    assert "cv_dsh_import" in mods
    assert "cv" in mods and "cv_server" in mods and "cv_migrate" in mods

    # 校验所有 tools/cv_*.py 均已登记在 pyproject.toml py-modules
    disk_cv = sorted(p.stem for p in (ROOT / "tools").glob("cv_*.py"))
    missing = [m for m in disk_cv if m not in set(mods)]
    assert not missing, f"tools/cv_*.py 未登记到 pyproject.toml: {missing}"


def test_fallback_parser_handles_comments_quotes_and_errors():
    build = _load("_test_desktop_build_fb", DESKTOP_BUILD)
    sample = """
[project]
name = "demo"
py-modules = ["should_ignore"]

[tool.setuptools]
# 注释 # 不影响解析
py-modules = [
  "alpha", # 双引号模块
  'beta_mod', # 单引号模块
  "gamma",
]
packages = ["ui"]
"""
    assert build._parse_py_modules_fallback(sample) == ["alpha", "beta_mod", "gamma"]
    assert build._parse_py_modules_fallback('[tool.setuptools]\npy-modules = ["a", "b"]\n') == ["a", "b"]
    with pytest.raises(ValueError):
        build._parse_py_modules_fallback('[tool.setuptools]\npackages = ["ui"]\n')
    with pytest.raises(ValueError):
        build._parse_py_modules_fallback('[tool.setuptools]\npy-modules = [\n  "unclosed"\n')


def test_collect_hidden_imports_sync_and_verify():
    build = _load("_test_desktop_build_sync", DESKTOP_BUILD)
    py_mods = build.load_py_modules(PYPROJECT)
    hidden = build.collect_hidden_imports(PYPROJECT, include_optional=False)
    assert set(py_mods) <= set(hidden)
    assert "tray_ui" in hidden
    assert "cv_dsh_import" in hidden
    build.verify_hidden_imports_cover(hidden, py_mods)
    with pytest.raises(RuntimeError, match="cv_dsh_import"):
        build.verify_hidden_imports_cover([m for m in hidden if m != "cv_dsh_import"], py_mods)


def test_release_exe_module_coverage_check(tmp_path):
    build = _load("_test_desktop_build_rel", DESKTOP_BUILD)
    rel = _load("_test_desktop_release", DESKTOP_RELEASE)
    py_mods = build.load_py_modules(PYPROJECT)
    fake_exe = tmp_path / "ContextVault.exe"
    covered = rel.check_exe_module_coverage(fake_exe, PYPROJECT, module_names=set(py_mods) | {"tray_ui"})
    assert covered == py_mods
    incomplete = set(py_mods) - {"cv_dsh_import", "cv_core"}
    with pytest.raises(RuntimeError) as ei:
        rel.check_exe_module_coverage(fake_exe, PYPROJECT, module_names=incomplete)
    msg = str(ei.value)
    assert "cv_dsh_import" in msg and "cv_core" in msg


def test_tools_import_dag_zero_cycles():
    """扫描 tools/*.py (含函数/类体内延迟导入), 断言直接环 = 0 且非平凡强连通分量 = 0。"""
    import ast
    from collections import defaultdict

    tools_dir = ROOT / "tools"
    tool_files = sorted(tools_dir.glob("*.py"))
    mod_names = {f.stem for f in tool_files}
    edges: dict[str, set[str]] = defaultdict(set)
    for f in tool_files:
        src = f.stem
        tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    name = alias.name.split(".")[0]
                    if name in mod_names and name != src:
                        edges[src].add(name)
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    name = node.module.split(".")[0]
                    if name in mod_names and name != src:
                        edges[src].add(name)
                elif node.level == 1:
                    if node.module:
                        name = node.module.split(".")[0]
                        if name in mod_names and name != src:
                            edges[src].add(name)
                    else:
                        for alias in node.names:
                            if alias.name in mod_names and alias.name != src:
                                edges[src].add(alias.name)

    direct = sorted({tuple(sorted((a, b))) for a, bs in edges.items() for b in bs if a in edges.get(b, set())})
    assert not direct, f"发现直接循环依赖: {direct}"

    idx_c = [0]
    stack: list[str] = []
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    sccs: list[list[str]] = []

    def strongconnect(v: str) -> None:
        index[v] = low[v] = idx_c[0]
        idx_c[0] += 1
        stack.append(v)
        on_stack.add(v)
        for w in sorted(edges.get(v, set())):
            if w not in index:
                strongconnect(w)
                low[v] = min(low[v], low[w])
            elif w in on_stack:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                sccs.append(sorted(comp))

    for v in sorted(mod_names):
        if v not in index:
            strongconnect(v)
    assert not sccs, f"发现非平凡强连通分量 (循环依赖): {sccs}"


def test_sync_site_sanitized_no_ipv4_default(monkeypatch):
    """脱敏校验: desktop/sync_site.py 不得硬编码非回环 IPv4 主机或 root@ 默认值。"""
    import re

    src = DESKTOP_SYNC.read_text(encoding="utf-8")
    ipv4_hits = [ip for ip in re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", src) if ip != "127.0.0.1"]
    assert not ipv4_hits, f"desktop/sync_site.py 残留硬编码 IPv4 地址: {ipv4_hits}"
    assert "root@" not in src, "desktop/sync_site.py 残留硬编码 root@ SSH 主机"

    monkeypatch.delenv("CV_SITE_HOST", raising=False)
    sync_mod = _load("_test_desktop_sync_sanitized", DESKTOP_SYNC)
    assert sync_mod.DEFAULT_HOST == ""


def test_sync_site_requires_host_without_env(tmp_path, monkeypatch, capsys):
    """未传 --host 且无 CV_SITE_HOST 时必须报错，且 --dry-run 可安全预览命令模板。"""
    import subprocess

    html = tmp_path / "index.html"
    html.write_text("<html><body>ok</body></html>", encoding="utf-8")

    monkeypatch.delenv("CV_SITE_HOST", raising=False)
    sync_mod = _load("_test_desktop_sync_env", DESKTOP_SYNC)

    def _forbid(*args, **kwargs):
        pytest.fail(f"缺少 SSH 主机时不应触发子进程调用: {args}")

    monkeypatch.setattr(subprocess, "run", _forbid)
    monkeypatch.setattr(subprocess, "check_output", _forbid)

    with pytest.raises(ValueError, match="请通过 --host 或环境变量 CV_SITE_HOST 指定目标 SSH 主机"):
        sync_mod.sync_site(local_html=html, host="", skip_pages=True)

    with pytest.raises(ValueError, match="请通过 --host 或环境变量 CV_SITE_HOST 指定目标 SSH 主机"):
        sync_mod.sync_site(local_html=html, host="   ", skip_pages=True)

    rc = sync_mod.main(["--source", str(html), "--skip-pages"])
    err = capsys.readouterr().err
    assert rc == 1
    assert "请通过 --host 或环境变量 CV_SITE_HOST 指定目标 SSH 主机" in err

    rc_dry = sync_mod.main(["--source", str(html), "--dry-run", "--skip-pages"])
    out_dry = capsys.readouterr().out
    assert rc_dry == 0
    assert "<CV_SITE_HOST>" in out_dry

