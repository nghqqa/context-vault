"""AML 服务配置档 (competition/aml/profiles/*.json) 的加载与运行时解析 — 零第三方依赖。

配置档把"竞赛怎么跑"从命令行里拿出来, 成为可审阅、可提交复现的声明式文件:
  - isolation.vault_dir : 独立竞赛 Vault (绝不允许落到个人日常 Vault)
  - service.*           : 监听 / 鉴权 / 容量
  - retrieval.*         : 可选语义组件 (dense / llm / reranker) 的显式开关与凭据环境变量名

两条硬规则:
  1. 配置档里禁止出现真实密钥 — 只写环境变量名, 值由运行环境注入;
  2. 未显式 enabled 的可选组件, 启动时清空进程内对应环境变量 — 即使 shell 里为了日常使用
     设了 CV_EMBEDDINGS_URL, 竞赛服务也不会"顺手"接上外部 (可能收费的) API。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import cv_evidence  # noqa: E402
import cv_retrieval  # noqa: E402
from aml_protocol import DEFAULT_HOST, DEFAULT_PORT, DEFAULT_VAULT, SEARCH_STRATEGIES  # noqa: E402

PROFILE_VERSION = 1
DEFAULT_MAX_BODY_MB = 64
DEFAULT_MAX_TENANTS = 64

_REQUIRED_KEYS = ("profile", "version", "description", "rules_baseline",
                  "isolation", "service", "retrieval", "components")
_COMPONENTS = ("dense", "llm", "reranker")
# 组件实现状态: 声明 enabled 之前代码必须真的会执行; 未实现组件被启用 → 直接拒绝启动
IMPLEMENTED = {
    "dense": "BM25 候选池上的稠密 RRF 重排 (覆盖 evidence / message / legacy 策略); 无独立稠密召回",
    "llm": "",
    "reranker": "",
}
# 各组件在进程内实际消费的环境变量 (enabled 时由 *_env 映射写入, 否则清空)
_COMPONENT_ENV = {
    "dense": ("CV_EMBEDDINGS_URL", "CV_EMBEDDINGS_MODEL", "CV_EMBEDDINGS_KEY"),
    "llm": ("CV_LLM_URL", "CV_LLM_MODEL", "CV_LLM_KEY"),
    "reranker": ("CV_RERANK_URL", "CV_RERANK_MODEL", "CV_RERANK_KEY"),
}
_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
_SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{30,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{10,}"),  # JWT
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}"),
)


def scan_for_secrets(obj, path: str = "$") -> list[str]:
    """递归扫描配置档里的疑似真实密钥 (返回违规描述; 空列表 = 干净)。"""
    found: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str) and k.endswith("_env") and not _ENV_NAME_RE.match(v):
                found.append(f"{path}.{k} 必须是环境变量名 (如 CV_AML_EMBED_URL), 不能直接写值")
            found.extend(scan_for_secrets(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            found.extend(scan_for_secrets(v, f"{path}[{i}]"))
    elif isinstance(obj, str):
        for pat in _SECRET_PATTERNS:
            if pat.search(obj):
                found.append(f"{path} 疑似包含真实密钥 — 配置档只允许写环境变量名")
                break
    return found


def validate_profile(prof: dict, source: str = "profile") -> list[str]:
    """结构与语义校验, 返回问题列表 (空列表 = 合法)。"""
    bad: list[str] = []
    if not isinstance(prof, dict):
        return [f"{source}: 顶层必须是 JSON 对象"]
    for key in _REQUIRED_KEYS:
        if key not in prof:
            bad.append(f"{source}: 缺少字段 {key}")
    if bad:
        return bad
    bad.extend(scan_for_secrets(prof))
    if prof["version"] != PROFILE_VERSION:
        bad.append(f"{source}: version 必须为 {PROFILE_VERSION}")
    if not isinstance(prof["profile"], str) or not prof["profile"].strip():
        bad.append(f"{source}: profile 名称不能为空")
    iso, svc, ret = prof["isolation"], prof["service"], prof["retrieval"]
    for name, part in (("isolation", iso), ("service", svc), ("retrieval", ret)):
        if not isinstance(part, dict):
            bad.append(f"{source}: {name} 必须是对象")
    if bad:
        return bad
    if not isinstance(iso.get("vault_dir"), str) or not iso["vault_dir"].strip():
        bad.append(f"{source}: isolation.vault_dir 必须是非空字符串 (相对工作目录或绝对路径)")
    if not isinstance(iso.get("reject_default_vault", True), bool):
        bad.append(f"{source}: isolation.reject_default_vault 必须是布尔值")
    if not isinstance(svc.get("host"), str) or not svc["host"].strip():
        bad.append(f"{source}: service.host 必须是非空字符串")
    port = svc.get("port")
    if isinstance(port, bool) or not isinstance(port, int) or not (0 <= port <= 65535):
        bad.append(f"{source}: service.port 必须是 0~65535 的整数")
    auth = svc.get("auth") or {}
    if not isinstance(auth, dict) or not _ENV_NAME_RE.match(str(auth.get("token_env") or "")):
        bad.append(f"{source}: service.auth.token_env 必须是环境变量名")
    if not isinstance(auth.get("required", True), bool):
        bad.append(f"{source}: service.auth.required 必须是布尔值")
    mb = svc.get("max_body_mb", DEFAULT_MAX_BODY_MB)
    if isinstance(mb, bool) or not isinstance(mb, int) or not (1 <= mb <= 1024):
        bad.append(f"{source}: service.max_body_mb 必须是 1~1024 的整数")
    tn = svc.get("max_tenants", DEFAULT_MAX_TENANTS)
    if isinstance(tn, bool) or not isinstance(tn, int) or tn < 1:
        bad.append(f"{source}: service.max_tenants 必须是正整数")
    for comp in _COMPONENTS:
        cfg = ret.get(comp)
        if not isinstance(cfg, dict) or not isinstance(cfg.get("enabled"), bool):
            bad.append(f"{source}: retrieval.{comp}.enabled 必须是布尔值")
            continue
        for key in ("url_env", "model_env", "key_env"):
            val = cfg.get(key)
            if val is not None and (not isinstance(val, str) or not _ENV_NAME_RE.match(val)):
                bad.append(f"{source}: retrieval.{comp}.{key} 必须是环境变量名")
        if cfg["enabled"]:
            if not IMPLEMENTED[comp]:
                bad.append(f"{source}: retrieval.{comp} 尚未实现, 不能声明 enabled "
                           f"(见 components.not_implemented)")
            if comp == "dense" and not (cfg.get("url_env") and cfg.get("model_env")):
                bad.append(f"{source}: retrieval.dense 启用时必须声明 url_env 与 model_env")
    comps = prof["components"]
    if not isinstance(comps, dict) or not isinstance(comps.get("implemented"), list) \
            or not isinstance(comps.get("not_implemented"), list):
        bad.append(f"{source}: components.implemented / not_implemented 必须是数组")
    bad.extend(_validate_retrieval(ret, source))
    return bad


def _validate_retrieval(ret: dict, source: str) -> list:
    """第二阶段检索配置 (全部可选, 缺省 = 适配器默认): strategy / index_text / evidence 组装参数。"""
    bad: list = []
    strategy = ret.get("strategy")
    if strategy is not None and strategy not in SEARCH_STRATEGIES:
        bad.append(f"{source}: retrieval.strategy 必须是 {' / '.join(SEARCH_STRATEGIES)}, 得到 {strategy!r}")
    index_text = ret.get("index_text")
    if index_text is not None and index_text not in ("default", "full"):
        bad.append(f"{source}: retrieval.index_text 必须是 default / full, 得到 {index_text!r}")
    ev = ret.get("evidence")
    if ev is not None:
        if not isinstance(ev, dict):
            bad.append(f"{source}: retrieval.evidence 必须是对象")
        else:
            merged = {"index_text": index_text} if index_text else {}
            merged.update(ev)
            try:
                cv_evidence.EvidenceConfig.resolve(merged, environ={})
            except ValueError as e:
                bad.append(f"{source}: retrieval.evidence 不合法 — {e}")
    return bad


def _env_text(value) -> str:
    import json
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def load_profile(path) -> dict:
    """读取并校验配置档; 任何问题都抛 ValueError (不允许带病启动)。"""
    p = Path(path).expanduser()
    try:
        prof = json.loads(p.read_text(encoding="utf-8"))
    except OSError as e:
        raise ValueError(f"无法读取配置档 {p}: {e}") from e
    except ValueError as e:
        raise ValueError(f"配置档 {p} 不是合法 JSON: {e}") from e
    bad = validate_profile(prof, str(p))
    if bad:
        raise ValueError("配置档不合法:\n  - " + "\n  - ".join(bad))
    return prof


def default_personal_vault() -> Path:
    """个人默认 Vault 的解析结果 (与 cv_core.vault_dir 的回退同源): 仓库检出目录下的 vault/。"""
    import sys
    ref_mod = sys.modules.get("cv")
    ref_file = getattr(ref_mod, "__file__", None)
    if not ref_file:
        cv_core = sys.modules.get("cv_core")
        ref_file = getattr(cv_core, "__file__", None) or __file__
    return Path(ref_file).resolve().parent.parent / "vault"


class RuntimeSettings:
    """aml_adapter --serve 的最终生效配置 (配置档 + 命令行 + 环境变量解析后的结果)。"""

    __slots__ = ("vault", "host", "port", "token", "max_body_mb", "max_tenants",
                 "env_updates", "report", "profile")

    def __init__(self, vault, host, port, token, max_body_mb, max_tenants,
                 env_updates, report, profile=None):
        self.vault = vault
        self.host = host
        self.port = port
        self.token = token
        self.max_body_mb = max_body_mb
        self.max_tenants = max_tenants
        self.env_updates = env_updates
        self.report = report
        self.profile = profile


def _same_path(a: Path, b: Path) -> bool:
    try:
        return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))
    except (TypeError, ValueError):
        return False


def _looks_like_vault(vault: Path) -> bool:
    return (vault / "vault.db").exists()


def resolve_runtime(args, env: dict) -> RuntimeSettings:
    """把 命令行 > 环境变量 > 配置档 > 内置默认 解析为运行配置。

    带配置档时执行隔离硬规则: 独立 Vault 目录、禁止落到个人默认 Vault / 已存在的真实 Vault、
    鉴权按配置强制、未启用的可选组件清空其环境变量。
    """
    profile_path = getattr(args, "profile", None)
    prof = load_profile(profile_path) if profile_path else None
    report: list[str] = []
    updates: dict = {}

    # ---- Vault 目录 ----
    if prof is not None:
        prof_path = Path(profile_path).expanduser().resolve()
        workdir = Path(getattr(args, "workdir", None) or env.get("CV_AML_WORKDIR")
                       or prof_path.parent.parent / "work").expanduser()
        explicit_vault = getattr(args, "vault", None)
        if explicit_vault and explicit_vault not in (DEFAULT_VAULT, env.get("CV_VAULT_DIR")):
            vault = Path(explicit_vault).expanduser()
        else:
            vault = Path(prof["isolation"]["vault_dir"]).expanduser()
            if not vault.is_absolute():
                vault = workdir / vault
        report.append(f"配置档: {prof['profile']} ({prof_path}) — 规则基准: {prof['rules_baseline']}")
    else:
        vault = Path(getattr(args, "vault", None) or DEFAULT_VAULT).expanduser()

    vault = Path(os.path.abspath(str(vault)))
    allow_shared = bool(getattr(args, "allow_shared_vault", False))
    if prof is not None and prof["isolation"].get("reject_default_vault", True) \
            and _same_path(vault, default_personal_vault()):
        raise ValueError(f"拒绝启动: 竞赛 Vault 指向个人默认 Vault ({vault})。"
                         f"请在配置档 isolation.vault_dir 或 --vault 指定独立目录。")
    if not allow_shared and _looks_like_vault(vault):
        raise ValueError(f"拒绝启动: {vault} 已是一个真实 Vault (存在 vault.db)。"
                         f"AML 评测数据只能写入独立目录; 确属有意共享请加 --allow-shared-vault。")
    report.append(f"Vault: {vault} ({'新建独立目录' if not vault.exists() else '已存在的独立目录'})")

    # ---- 监听地址 (显式 CLI > HOST/PORT 环境 > 配置档 > 默认) ----
    # argparse 的默认值本身取自 HOST / PORT, 故"参数值 ≠ 内置默认"即说明 CLI 或环境显式指定过
    if prof is None:
        host, port = args.host, args.port
    else:
        host = args.host if (args.host != DEFAULT_HOST or env.get("HOST")) else prof["service"]["host"]
        port = args.port if (args.port != DEFAULT_PORT or env.get("PORT")) else prof["service"]["port"]
    report.append(f"监听: http://{host}:{port}")

    # ---- 鉴权 ----
    if prof is None:
        token = getattr(args, "token", None) or env.get("CV_AML_TOKEN") or ""
    else:
        auth = prof["service"].get("auth") or {}
        token = getattr(args, "token", None) or env.get(auth.get("token_env") or "CV_AML_TOKEN") or ""
        if auth.get("required", True) and not token:
            raise ValueError(f"拒绝启动: 配置档 {prof['profile']} 要求鉴权, 但环境变量 "
                             f"{auth.get('token_env')} 未设置。")
    report.append("鉴权: " + ("已启用 (Token / Bearer / X-Api-Key)" if token else "关闭 — 仅限本地 smoke"))

    # ---- 容量 ----
    mb = getattr(args, "max_body_mb", None)
    if mb is None and prof is not None and "max_body_mb" in prof["service"]:
        mb = prof["service"]["max_body_mb"]
    max_body_mb = int(mb) if mb not in (None, "") else None
    tn = getattr(args, "max_tenants", None)
    if tn is None and prof is not None and "max_tenants" in prof["service"]:
        tn = prof["service"]["max_tenants"]
    max_tenants = int(tn) if tn not in (None, "") else None
    report.append(f"容量: 请求体 ≤ {max_body_mb or DEFAULT_MAX_BODY_MB} MiB, "
                  f"租户 LRU {max_tenants or DEFAULT_MAX_TENANTS}")

    # ---- 可选组件 (仅配置档模式强制显式开关) ----
    if prof is not None:
        for comp in _COMPONENTS:
            cfg = prof["retrieval"].get(comp) or {}
            targets = _COMPONENT_ENV[comp]
            if cfg.get("enabled"):
                src = (cfg.get("url_env"), cfg.get("model_env"), cfg.get("key_env"))
                missing = [n for n in src[:2] if n and not (env.get(n) or "").strip()]
                if missing:
                    raise ValueError(f"拒绝启动: 配置档启用了 retrieval.{comp}, 但环境变量 "
                                     f"{', '.join(missing)} 未设置 (不会静默降级为纯词法检索)。")
                for target, name in zip(targets, src):
                    if name:
                        updates[target] = (env.get(name) or "").strip()
                state = "启用 — " + IMPLEMENTED[comp]
            else:
                for target in targets:
                    updates[target] = ""
                state = "关闭 (环境变量已清空, 不接外部 API)"
            report.append(f"组件 {comp}: {state}")
        for item in prof["components"].get("not_implemented", []):
            report.append(f"未实现: {item}")

        # ---- 检索策略 / 证据组装参数 / 索引文本档 (环境里已显式设置的值优先于配置档) ----
        ret = prof["retrieval"]
        strategy = (env.get(cv_retrieval.STRATEGY_ENV) or "").strip() or ret.get("strategy") or cv_retrieval.DEFAULT_STRATEGY
        updates[cv_retrieval.STRATEGY_ENV] = strategy
        ev_cfg = {}
        if ret.get("index_text"):
            ev_cfg["index_text"] = ret["index_text"]
        ev_cfg.update(ret.get("evidence") or {})
        applied = {}
        for key, value in ev_cfg.items():
            name = cv_retrieval.EVIDENCE_ENV_PREFIX + key.upper()
            if (env.get(name) or "").strip():
                applied[key] = env[name]          # 运行环境显式给过: 不被配置档覆盖
                continue
            updates[name] = _env_text(value)
            applied[key] = updates[name]
        report.append(f"检索策略: {strategy}; 索引文本: {applied.get('index_text', 'default')}"
                      + (f"; 证据参数: " + ", ".join(f"{k}={v}" for k, v in applied.items() if k != "index_text")
                         if len(applied) > (1 if "index_text" in applied else 0) else ""))
    return RuntimeSettings(vault, host, port, token, max_body_mb, max_tenants,
                           updates, report, prof)
