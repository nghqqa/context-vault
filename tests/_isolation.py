"""测试环境强制隔离辅助模块 (纯 Python 3.9+ 标准库, 零第三方依赖)。

确保测试与冒烟脚本绝不会误触真实生产 Vault、个人 Agent 数据或正在运行的常驻服务:
1. 路径安全预检: 解析绝对路径、Windows 大小写归一化、处理 ``..``、解析符号链接与目录联接 (junction),
   拒绝指向 ``forbidden_roots`` 或超出 ``allowed_roots`` 的任何写入目标 (fail-closed)。
2. 环境变量净化: 移除 ``CV_VAULT`` / ``CV_VAULT_SVC`` / ``CV_AML_*`` / 外部语义端点等变量,
   并将 ``HOME`` / ``USERPROFILE`` / ``APPDATA`` / ``LOCALAPPDATA`` / ``XDG_*`` / ``TMP`` 全部定向至临时沙盒。
3. 显式 CLI 参数: 统一通过 ``--vault <abs_path>`` 调用 ``cv.py``, 不依赖 ``CV_VAULT``。
"""
from __future__ import annotations

import contextlib
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
from typing import Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
CV_SCRIPT = REPO_ROOT / "tools" / "cv.py"
MCP_SCRIPT = REPO_ROOT / "tools" / "mcp_server.py"

BLOCKED_ENV_VARS = frozenset({
    "CV_VAULT",
    "CV_VAULT_DIR",
    "CV_VAULT_SVC",
    "CV_AML_WORKDIR",
    "CV_AML_PROFILE",
    "CV_AML_TOKEN",
    "CV_EMBEDDINGS_URL",
    "CV_EMBEDDINGS_MODEL",
    "CV_EMBEDDINGS_KEY",
    "CV_LLM_URL",
    "CV_LLM_MODEL",
    "CV_LLM_KEY",
    "CV_RERANK_URL",
    "CV_RERANK_MODEL",
    "CV_RERANK_KEY",
    "CV_MEMORY_ENGINE",
    "CV_DECAY_HALF_LIFE_DAYS",
    "CV_DECAY_FLOOR",
    "CV_REDACT_SECRETS",
    "CV_SERVE_NEG_TTL",
    "CV_TOKEN",
    "HEADROOM_DIR",
})

BLOCKED_ENV_PREFIXES = (
    "CV_AML_",
    "CV_EMBEDDINGS_",
    "CV_LLM_",
    "CV_RERANK_",
)


class IsolationError(RuntimeError):
    """测试路径或环境未通过安全隔离预检时抛出 (在任何写入前中止)。"""


def resolve_real_path(raw: str | os.PathLike) -> Path:
    """解析最终真实绝对路径 (展开 ~、消解 ..、解析符号链接与 Windows junction)。"""
    if raw is None:
        raise IsolationError("Vault 路径不能为空 (None)")
    text = str(raw).strip()
    if not text:
        raise IsolationError("Vault 路径不能为空白字符串")
    try:
        expanded = os.path.expanduser(text)
        # os.path.realpath on Python 3.8+ Windows resolves symlinks AND directory junctions
        real = os.path.realpath(os.path.abspath(expanded))
    except (OSError, ValueError, TypeError) as exc:
        raise IsolationError(f"无法安全解析路径 {raw!r}: {exc}") from exc
    if not real:
        raise IsolationError(f"路径解析结果为空: {raw!r}")
    return Path(real)


def _norm(p: Path) -> str:
    return os.path.normcase(os.path.normpath(str(p)))


def is_within(child: Path, parent: Path) -> bool:
    """Windows 大小写不敏感、跨盘符安全的包含判断 (child == parent 或位于 parent 子树内)。"""
    c_str, p_str = _norm(child), _norm(parent)
    try:
        return os.path.commonpath([c_str, p_str]) == p_str
    except ValueError:
        # 不同盘符 (如 C: vs E:)
        return False


def _has_symlink_or_junction_target(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        if os.name == "nt" and hasattr(os.path, "isjunction"):
            return bool(os.path.isjunction(path))
    except OSError:
        return True
    return False


def assert_safe_vault_path(
    vault: str | os.PathLike | None,
    *,
    allowed_roots: Sequence[str | os.PathLike],
    forbidden_roots: Sequence[str | os.PathLike] = (),
) -> Path:
    """校验测试 Vault 路径安全 (fail-closed), 通过后返回规范化真实绝对 Path。

    规则:
    - ``vault`` 必须非空;
    - ``allowed_roots`` 必须非空, 且目标解析后必须严格位于某个允许根目录下 (不能等于根目录本身);
    - 目标解析后不得位于 ``forbidden_roots`` 内, 也不得是某个禁止目录的祖先目录。
    """
    if not allowed_roots:
        raise IsolationError("未配置 allowed_roots, 拒绝在无授权范围时写入 Vault")
    target = resolve_real_path(vault)

    # 先检查原始未解析路径是否位于禁止目录 (防 symlink 逃出/逃入歧义)
    raw_abs = Path(os.path.abspath(os.path.expanduser(str(vault).strip())))
    for forb in forbidden_roots:
        forb_real = resolve_real_path(forb)
        forb_abs = Path(os.path.abspath(os.path.expanduser(str(forb).strip())))
        for cand in (target, raw_abs):
            for f_cand in (forb_real, forb_abs):
                if is_within(cand, f_cand):
                    raise IsolationError(
                        f"拒绝访问受保护目录: 目标 {cand} 落入禁止范围 {f_cand}"
                    )
                if is_within(f_cand, cand) and _norm(cand) != _norm(f_cand):
                    raise IsolationError(
                        f"拒绝使用受保护目录的祖先路径作为测试 Vault: {cand} 包含 {f_cand}"
                    )

    ok_root = False
    for allow in allowed_roots:
        allow_real = resolve_real_path(allow)
        if is_within(target, allow_real) and _norm(target) != _norm(allow_real):
            ok_root = True
            break
    if not ok_root:
        allowed_desc = ", ".join(str(resolve_real_path(a)) for a in allowed_roots)
        raise IsolationError(
            f"测试 Vault {target} 不在授权测试根目录内 (allowed: {allowed_desc})"
        )

    # 对路径上已存在的 raw_abs 若本身是 symlink/junction, 确保其最终目标仍已在上面通过检查
    if _has_symlink_or_junction_target(raw_abs):
        # target 已经过 realpath 解析并校验通过, 此处保留显式检查以备后续审计扩展
        _ = target

    return target


def find_free_port(host: str = "127.0.0.1") -> int:
    """申请一个本机空闲临时端口 (避免撞上默认 8791 生产服务)。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def sanitize_env(
    base_env: dict[str, str] | None = None,
    *,
    extra_strip: Iterable[str] = (),
) -> dict[str, str]:
    """剔除所有可能将测试引向生产 Vault / 常驻服务 / 外部 API 的环境变量。"""
    src = os.environ if base_env is None else base_env
    extra = {k.upper() for k in extra_strip}
    out: dict[str, str] = {}
    for k, v in src.items():
        ku = k.upper()
        if ku in BLOCKED_ENV_VARS or ku in extra:
            continue
        if any(ku.startswith(pref) for pref in BLOCKED_ENV_PREFIXES):
            continue
        out[k] = v
    return out


def make_isolated_env(
    *,
    root: Path,
    vault: Path,
    allowed_roots: Sequence[str | os.PathLike],
    forbidden_roots: Sequence[str | os.PathLike] = (),
    base_env: dict[str, str] | None = None,
    svc_url: str = "http://127.0.0.1:1",
    include_cv_vault_env: bool = False,
) -> dict[str, str]:
    """构建完全隔离的子进程环境变量 (隔离 HOME/CONFIG/CACHE/TMP 并断开常驻服务发现)。"""
    safe_root = assert_safe_vault_path(
        root / "_check" if _norm(resolve_real_path(root)) in {_norm(resolve_real_path(a)) for a in allowed_roots} else root,
        allowed_roots=allowed_roots,
        forbidden_roots=forbidden_roots,
    )
    _ = safe_root
    safe_vault = assert_safe_vault_path(vault, allowed_roots=allowed_roots, forbidden_roots=forbidden_roots)
    home = root / "home"
    cfg = root / "config"
    cache = root / "cache"
    tmp = root / "tmp"
    cwd = root / "cwd"
    for d in (home, cfg, cache, tmp, cwd, safe_vault):
        d.mkdir(parents=True, exist_ok=True)
    env = sanitize_env(base_env)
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
        "CV_VAULT_SVC": svc_url,
        "CV_SERVE_NEG_TTL": "0",
        "NO_PROXY": "127.0.0.1,localhost",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    })
    if include_cv_vault_env:
        env["CV_VAULT"] = str(safe_vault)
    return env


def build_cv_cmd(
    vault: str | os.PathLike,
    *subargs: str,
    allowed_roots: Sequence[str | os.PathLike],
    forbidden_roots: Sequence[str | os.PathLike] = (),
    python: str = sys.executable,
    cv_script: Path = CV_SCRIPT,
) -> list[str]:
    """构造显式携带 ``--vault <abs_path>`` 的 cv CLI 命令 (先做路径安全预检)。"""
    safe_vault = assert_safe_vault_path(vault, allowed_roots=allowed_roots, forbidden_roots=forbidden_roots)
    return [python, str(cv_script), "--vault", str(safe_vault), *subargs]


class IsolatedSandbox:
    """一次性的隔离测试沙盒 (只清理本对象创建的目录)。"""

    def __init__(
        self,
        *,
        root: Path,
        allowed_roots: Sequence[str | os.PathLike],
        forbidden_roots: Sequence[str | os.PathLike] = (),
    ) -> None:
        self.root = resolve_real_path(root)
        self.allowed_roots = tuple(resolve_real_path(p) for p in allowed_roots)
        self.forbidden_roots = tuple(resolve_real_path(p) for p in forbidden_roots)
        self.vault = assert_safe_vault_path(
            self.root / "vault",
            allowed_roots=self.allowed_roots,
            forbidden_roots=self.forbidden_roots,
        )
        self.home = self.root / "home"
        self.cwd = self.root / "cwd"
        self.env = make_isolated_env(
            root=self.root,
            vault=self.vault,
            allowed_roots=self.allowed_roots,
            forbidden_roots=self.forbidden_roots,
        )

    def assert_safe(self, path: str | os.PathLike | None) -> Path:
        return assert_safe_vault_path(
            path,
            allowed_roots=self.allowed_roots,
            forbidden_roots=self.forbidden_roots,
        )

    def cv_cmd(self, *subargs: str, vault: str | os.PathLike | None = None) -> list[str]:
        return build_cv_cmd(
            self.vault if vault is None else vault,
            *subargs,
            allowed_roots=self.allowed_roots,
            forbidden_roots=self.forbidden_roots,
        )

    def run_cv(
        self,
        *subargs: str,
        vault: str | os.PathLike | None = None,
        timeout: float = 30.0,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess:
        cmd = self.cv_cmd(*subargs, vault=vault)
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            cmd,
            cwd=str(self.cwd),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )


@contextlib.contextmanager
def isolated_sandbox(
    *,
    forbidden_roots: Sequence[str | os.PathLike] = (),
    base_dir: str | os.PathLike | None = None,
    prefix: str = "cv_isolated_",
    keep: bool = False,
):
    """创建并自动清理一个完全隔离的临时测试沙盒。"""
    parent = resolve_real_path(base_dir) if base_dir is not None else resolve_real_path(tempfile.gettempdir())
    parent.mkdir(parents=True, exist_ok=True)
    created = Path(tempfile.mkdtemp(prefix=prefix, dir=str(parent)))
    try:
        sb = IsolatedSandbox(
            root=created,
            allowed_roots=(parent,),
            forbidden_roots=forbidden_roots,
        )
        yield sb
    finally:
        if not keep:
            shutil.rmtree(created, ignore_errors=True)
