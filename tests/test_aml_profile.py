"""AML 竞赛配置档测试: 合法性与无密钥、独立 Vault 隔离硬规则、可选组件显式开关、真实进程启动。

对应 P1 要求: local / coding 两档零第三方依赖; 配置中不得硬编码密钥; 凭据只经环境变量注入;
禁止自动启用收费 API; 禁止把个人生产 Vault 当作竞赛数据目录。
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import aml_adapter  # noqa: E402
import aml_protocol as proto  # noqa: E402
import aml_profile  # noqa: E402
from aml_profile import load_profile, resolve_runtime, scan_for_secrets, validate_profile  # noqa: E402

PROFILE_DIR = ROOT / "competition" / "aml" / "profiles"
# 子进程 / 解析用的干净环境: 保留系统变量 (PATH / USERPROFILE / TEMP 等), 剥掉所有 CV_* 与 HOST / PORT
CLEAN_ENV = {k: v for k, v in os.environ.items()
             if not k.startswith("CV_") and k.upper() not in ("HOST", "PORT")}


def _args(*cli, profile=None):
    argv = ["--serve", *cli]
    if profile:
        argv += ["--profile", str(profile)]
    return aml_adapter._build_arg_parser().parse_args(argv)


def _profile_copy(tmp_path, name="coding") -> Path:
    data = json.loads((PROFILE_DIR / f"{name}.json").read_text(encoding="utf-8"))
    out = tmp_path / "profiles" / f"{name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)

    def write(mutate=None):
        body = json.loads(json.dumps(data))
        if mutate:
            mutate(body)
        out.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
        return out

    return write


# ================================================================ 配置档本身

@pytest.mark.parametrize("name", ["local", "coding"])
def test_shipped_profiles_are_valid_and_secret_free(name):
    prof = json.loads((PROFILE_DIR / f"{name}.json").read_text(encoding="utf-8"))
    assert validate_profile(prof, name) == []
    assert scan_for_secrets(prof) == []
    assert "Cycle 2" in prof["rules_baseline"] and "第三届" in prof["rules_baseline"]
    assert prof["retrieval"]["dense"]["enabled"] is False
    assert prof["retrieval"]["llm"]["enabled"] is False
    assert prof["retrieval"]["reranker"]["enabled"] is False
    assert prof["retrieval"]["llm"]["rules_required_model"] == "gpt-4o-mini"
    assert prof["retrieval"]["dense"]["rules_required_model"] == "text-embedding-v4"
    assert prof["components"]["implemented"] and prof["components"]["not_implemented"]
    assert prof["isolation"]["reject_default_vault"] is True
    # 配置档里只允许出现环境变量名, 不得出现任何端点 URL (端点同样由环境注入)
    assert "://" not in json.dumps(prof)


def test_local_is_offline_and_coding_requires_auth():
    local = load_profile(PROFILE_DIR / "local.json")
    coding = load_profile(PROFILE_DIR / "coding.json")
    assert local["service"]["auth"]["required"] is False
    assert coding["service"]["auth"]["required"] is True
    assert coding["service"]["port"] != local["service"]["port"]
    assert coding["isolation"]["vault_dir"] != local["isolation"]["vault_dir"]


@pytest.mark.parametrize("mutate, needle", [
    (lambda p: p["retrieval"]["dense"].update(key_env="sk-abcdefghijklmnopqrst"), "密钥"),
    (lambda p: p["retrieval"]["dense"].update(url_env="https://embed.example.invalid/v1"), "环境变量名"),
    (lambda p: p["service"].update(auth={"token_env": "CV_AML_TOKEN", "required": True, "api_key": "ghp_" + "a" * 36}), "密钥"),
    (lambda p: p["retrieval"]["llm"].update(enabled=True), "尚未实现"),
    (lambda p: p["retrieval"]["reranker"].update(enabled=True), "尚未实现"),
    (lambda p: p["service"].update(max_body_mb=0), "max_body_mb"),
    (lambda p: p["isolation"].update(vault_dir=""), "vault_dir"),
    (lambda p: p.update(version=2), "version"),
])
def test_profile_validation_rejects_secrets_bad_env_names_and_unimplemented_components(tmp_path, mutate, needle):
    write = _profile_copy(tmp_path)
    path = write(mutate)
    with pytest.raises(ValueError) as e:
        load_profile(path)
    assert needle in str(e.value)


# ================================================================ 运行时解析: 隔离与开关

def test_coding_profile_resolves_isolated_vault_and_picks_token_from_env(tmp_path):
    workdir = tmp_path / "work"
    env = {**CLEAN_ENV, "CV_AML_TOKEN": "t0ken", "CV_EMBEDDINGS_URL": "http://127.0.0.1:9/v1/embeddings"}
    rt = resolve_runtime(_args("--workdir", str(workdir), profile=PROFILE_DIR / "coding.json"), env)
    assert isinstance(rt, aml_profile.RuntimeSettings)
    assert rt.vault == Path(os.path.abspath(str(workdir / "vault-coding")))
    assert not rt.vault.exists()
    assert rt.token == "t0ken" and rt.port == 8794 and rt.host == "127.0.0.1"
    assert rt.max_body_mb == 64 and rt.max_tenants == 128
    # dense 未显式启用: 即便 shell 里为日常使用设了 CV_EMBEDDINGS_*, 竞赛服务也不接外部 API
    assert rt.env_updates["CV_EMBEDDINGS_URL"] == "" and rt.env_updates["CV_EMBEDDINGS_KEY"] == ""
    assert rt.env_updates["CV_LLM_URL"] == ""
    assert any("关闭" in line and "dense" in line for line in rt.report)


def test_coding_profile_refuses_to_start_without_token(tmp_path):
    with pytest.raises(ValueError) as e:
        resolve_runtime(_args("--workdir", str(tmp_path), profile=PROFILE_DIR / "coding.json"), CLEAN_ENV)
    assert "鉴权" in str(e.value) and "CV_AML_TOKEN" in str(e.value)


def test_local_profile_allows_anonymous_but_stays_isolated(tmp_path):
    rt = resolve_runtime(_args("--workdir", str(tmp_path), profile=PROFILE_DIR / "local.json"), CLEAN_ENV)
    assert rt.token == "" and rt.vault == Path(os.path.abspath(str(tmp_path / "vault-local")))


def test_profile_refuses_personal_default_vault(tmp_path, monkeypatch):
    personal = tmp_path / "personal-vault"
    monkeypatch.setattr(aml_profile, "default_personal_vault", lambda: personal)
    write = _profile_copy(tmp_path)
    path = write(lambda p: p["isolation"].update(vault_dir=str(personal)))
    with pytest.raises(ValueError) as e:
        resolve_runtime(_args("--workdir", str(tmp_path / "work"), profile=path), CLEAN_ENV)
    assert "个人默认 Vault" in str(e.value)


def test_refuses_existing_real_vault_unless_explicitly_allowed(tmp_path):
    real = tmp_path / "daily-vault"
    real.mkdir()
    (real / "vault.db").write_bytes(b"not a real db, only a marker")
    with pytest.raises(ValueError) as e:
        resolve_runtime(_args("--vault", str(real)), CLEAN_ENV)
    assert "真实 Vault" in str(e.value)
    rt = resolve_runtime(_args("--vault", str(real), "--allow-shared-vault"), CLEAN_ENV)
    assert rt.vault == Path(os.path.abspath(str(real)))


def test_default_personal_vault_matches_core_fallback(tmp_path, monkeypatch):
    fake = tmp_path / "repo" / "tools" / "cv.py"
    fake.parent.mkdir(parents=True)
    fake.write_text("", encoding="utf-8")
    monkeypatch.setitem(sys.modules, "cv", argparse.Namespace(__file__=str(fake)))
    assert aml_profile.default_personal_vault() == (tmp_path / "repo" / "vault").resolve()


def test_dense_is_enabled_only_explicitly_and_only_with_credentials(tmp_path):
    write = _profile_copy(tmp_path)
    path = write(lambda p: p["retrieval"]["dense"].update(enabled=True))
    args = _args("--workdir", str(tmp_path / "work"), profile=path)
    base = {**CLEAN_ENV, "CV_AML_TOKEN": "t"}
    with pytest.raises(ValueError) as e:
        resolve_runtime(args, base)
    assert "CV_AML_EMBED_URL" in str(e.value) and "不会静默降级" in str(e.value)
    env = {**base, "CV_AML_EMBED_URL": "https://embed.example.invalid/v1/embeddings",
           "CV_AML_EMBED_MODEL": "text-embedding-v4", "CV_AML_EMBED_KEY": "k-123",
           "CV_LLM_URL": "http://127.0.0.1:9/v1/chat/completions"}
    rt = resolve_runtime(args, env)
    assert rt.env_updates["CV_EMBEDDINGS_URL"] == "https://embed.example.invalid/v1/embeddings"
    assert rt.env_updates["CV_EMBEDDINGS_MODEL"] == "text-embedding-v4"
    assert rt.env_updates["CV_EMBEDDINGS_KEY"] == "k-123"
    assert rt.env_updates["CV_LLM_URL"] == "", "LLM 仍未实现: 即使环境里有端点也必须清空"
    assert any("dense: 启用" in line for line in rt.report)
    assert "k-123" not in "\n".join(rt.report), "启动报告不得回显密钥"


def test_cli_and_env_override_profile(tmp_path, monkeypatch):
    args = _args("--workdir", str(tmp_path / "work"), "--vault", str(tmp_path / "elsewhere"),
                 "--port", "9001", "--max-body-mb", "8", "--max-tenants", "7",
                 profile=PROFILE_DIR / "local.json")
    rt = resolve_runtime(args, CLEAN_ENV)
    assert rt.vault == Path(os.path.abspath(str(tmp_path / "elsewhere")))
    assert rt.port == 9001 and rt.max_body_mb == 8 and rt.max_tenants == 7
    # HOST / PORT 环境变量 (容器场景) 同样优先于配置档: argparse 默认值与 resolve 读同一份环境
    env = {**CLEAN_ENV, "CV_AML_TOKEN": "t", "HOST": "0.0.0.0", "PORT": "8000"}
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    rt2 = resolve_runtime(_args("--workdir", str(tmp_path / "work2"), profile=PROFILE_DIR / "coding.json"), env)
    assert rt2.host == "0.0.0.0" and rt2.port == 8000


def test_without_profile_resolution_is_backward_compatible(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rt = resolve_runtime(_args(), {**CLEAN_ENV, "CV_AML_TOKEN": "legacy"})
    assert rt.vault == Path(os.path.abspath("vault")) and rt.host == "127.0.0.1" and rt.port == 8792
    assert rt.token == "legacy" and rt.env_updates == {} and rt.profile is None
    assert rt.max_body_mb is None and rt.max_tenants is None


# ================================================================ 真实进程: 按配置档启动

def _start_with_profile(profile: Path, workdir: Path, env: dict):
    env = {**env, "PYTHONUNBUFFERED": "1"}
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "tools" / "aml_adapter.py"), "--serve",
         "--profile", str(profile), "--workdir", str(workdir), "--port", "0"],
        cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace",
    )
    lines: list = []
    deadline = threading.Event()

    def pump():
        for line in proc.stdout:
            lines.append(line.rstrip())
            if "listening on" in line:
                deadline.set()
                break

    th = threading.Thread(target=pump, daemon=True)
    th.start()
    if not deadline.wait(40):
        proc.kill()
        raise AssertionError("service did not start:\n" + "\n".join(lines))
    port = int(lines[-1].rsplit(":", 1)[1].split(" ")[0])
    return proc, port, lines


def _call(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        payload = json.dumps(body).encode("utf-8") if body is not None else None
        conn.request(method, path, payload, {"Content-Type": "application/json", **(headers or {})})
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read() or b"null")
    finally:
        conn.close()


def _snapshot_tree(root: Path) -> dict[str, tuple[int, int]]:
    """记录目录内全部文件/子目录的相对路径与 (mtime_ns, size)，用于隔离断言。"""
    if not root.exists():
        return {}
    snap: dict[str, tuple[int, int]] = {}
    for p in root.rglob("*"):
        try:
            st = p.stat()
            snap[str(p.relative_to(root))] = (st.st_mtime_ns, st.st_size)
        except OSError:
            pass
    return snap


@pytest.mark.parametrize("name", ["local", "coding"])
def test_real_process_starts_with_profile_and_serves_the_contract(tmp_path, name):
    # coding 档强制鉴权 (凭据只经环境变量注入); local 档不设 token → 匿名可用
    env = {**CLEAN_ENV, "CV_EMBEDDINGS_URL": "http://127.0.0.1:9/x"}
    if name == "coding":
        env["CV_AML_TOKEN"] = "profile-token"
    repo_vault = ROOT / "vault"
    vault_existed = repo_vault.exists()
    vault_before = _snapshot_tree(repo_vault) if vault_existed else None
    proc, port, lines = _start_with_profile(PROFILE_DIR / f"{name}.json", tmp_path / "work", env)
    try:
        vault = Path(os.path.abspath(str(tmp_path / "work" / f"vault-{name}")))
        assert any(f"Vault: {vault}" in line for line in lines), lines
        if not vault_existed:
            assert not repo_vault.exists(), "不得在仓库检出目录下落任何 Vault 数据"
        else:
            assert _snapshot_tree(repo_vault) == vault_before, "不得向仓库检出目录下既有 Vault 写入新文件或修改"
        assert any("dense: 关闭" in line for line in lines), "shell 里的 CV_EMBEDDINGS_URL 不得被接上"
        assert _call(port, "GET", "/health")[0] == 200
        auth = {"Authorization": "Token profile-token"} if name == "coding" else {}
        body = {"request_id": "eval:profile:0", "user_id": "eval:profile:user", "session_id": "eval:profile:s",
                "messages": [{"role": "assistant", "timestamp": 1704067200000,
                              "content": "Root cause: the config loader treated an empty string as a valid port (profilemarker)."}]}
        status, data = _call(port, "POST", "/add", body, auth)
        assert status == 200 and proto.check_add_response(data, body) == []
        status, found = _call(port, "POST", "/search",
                              {"query": "config loader empty string port", "user_id": "eval:profile:user", "top_k": 5}, auth)
        assert status == 200 and proto.check_search_response(found, top_k=5) == []
        assert "profilemarker" in found["data"][0]["content"]
        if name == "coding":
            assert _call(port, "POST", "/search", {"query": "x", "user_id": "u", "top_k": 1})[0] == 401
        else:
            assert _call(port, "POST", "/search", {"query": "x", "user_id": "u", "top_k": 1})[0] == 200
        if not vault_existed:
            assert not repo_vault.exists(), "不得在仓库检出目录下落任何 Vault 数据"
        else:
            assert _snapshot_tree(repo_vault) == vault_before, "不得向仓库检出目录下既有 Vault 写入新文件或修改"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_real_process_refuses_to_serve_a_personal_vault(tmp_path):
    real = tmp_path / "daily"
    real.mkdir()
    (real / "vault.db").write_bytes(b"marker")
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "aml_adapter.py"), "--serve", "--vault", str(real), "--port", "0"],
        cwd=str(ROOT), env=CLEAN_ENV, capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace",
    )
    assert proc.returncode == 2
    assert "真实 Vault" in proc.stderr
    assert sorted(p.name for p in real.iterdir()) == ["vault.db"], "拒绝启动时不得写入任何文件"


# ================================================================ 第二阶段: 检索策略 / 证据参数 / 索引文本档

def test_profile_carries_retrieval_strategy_and_evidence_settings(tmp_path):
    write = _profile_copy(tmp_path, "local")

    def mutate(body):
        body["retrieval"].update({"strategy": "message", "index_text": "full",
                                  "evidence": {"total_budget": 2048, "merge": False, "memory": "off"}})
    path = write(mutate)
    rt = resolve_runtime(_args("--workdir", str(tmp_path / "work"), profile=path), CLEAN_ENV)
    assert rt.env_updates["CV_AML_STRATEGY"] == "message"
    assert rt.env_updates["CV_AML_EVIDENCE_INDEX_TEXT"] == "full"
    assert rt.env_updates["CV_AML_EVIDENCE_TOTAL_BUDGET"] == "2048"
    assert rt.env_updates["CV_AML_EVIDENCE_MERGE"] == "off" and rt.env_updates["CV_AML_EVIDENCE_MEMORY"] == "off"
    assert any("检索策略: message" in line and "索引文本: full" in line for line in rt.report)
    # 不带这些字段的配置档 (第一阶段的原样): 解析结果里不出现策略相关变量, 适配器用自己的默认值
    def strip(body):
        for key in ("strategy", "index_text", "evidence"):
            body["retrieval"].pop(key, None)
    rt = resolve_runtime(_args("--workdir", str(tmp_path / "work2"), profile=write(strip)), CLEAN_ENV)
    assert rt.env_updates["CV_AML_STRATEGY"] == "evidence" and "CV_AML_EVIDENCE_MEMORY" not in rt.env_updates
    # 随版本发布的配置档 = 第二阶段在 dev 上选定的终版配置 (见 docs/aml/phase2-ablation.md)
    for name in ("local", "coding"):
        env = {**CLEAN_ENV, "CV_AML_TOKEN": "unit-test-token"}     # coding 档强制鉴权
        rt = resolve_runtime(_args("--workdir", str(tmp_path / f"work-{name}"), profile=PROFILE_DIR / f"{name}.json"), env)
        assert rt.env_updates["CV_AML_STRATEGY"] == "evidence"
        assert rt.env_updates["CV_AML_EVIDENCE_TOTAL_BUDGET"] == "2048"
        assert rt.env_updates["CV_AML_EVIDENCE_MEMORY"] == "off", "记忆投票在规模套件上压掉真证据, 竞赛档不用"
        assert rt.env_updates["CV_AML_EVIDENCE_GOVERN"] == "off" and rt.env_updates["CV_AML_EVIDENCE_ABSTAIN"] == "off"


def test_environment_overrides_profile_retrieval_settings(tmp_path):
    write = _profile_copy(tmp_path, "local")
    path = write(lambda body: body["retrieval"].update({"strategy": "message", "evidence": {"total_budget": 2048}}))
    env = {**CLEAN_ENV, "CV_AML_STRATEGY": "legacy", "CV_AML_EVIDENCE_TOTAL_BUDGET": "512"}
    rt = resolve_runtime(_args("--workdir", str(tmp_path / "work"), profile=path), env)
    assert rt.env_updates["CV_AML_STRATEGY"] == "legacy", "运行环境显式给过的值不被配置档覆盖"
    assert "CV_AML_EVIDENCE_TOTAL_BUDGET" not in rt.env_updates
    # 解析结果喂给适配器后确实生效 (环境变量名一律大写, Linux 上区分大小写)
    import cv_evidence
    cfg = cv_evidence.EvidenceConfig.resolve(None, {**CLEAN_ENV, "CV_AML_EVIDENCE_TOTAL_BUDGET": "512"})
    assert cfg.total_budget == 512


@pytest.mark.parametrize("mutate, needle", [
    (lambda body: body["retrieval"].update({"strategy": "turbo"}), "retrieval.strategy"),
    (lambda body: body["retrieval"].update({"index_text": "huge"}), "retrieval.index_text"),
    (lambda body: body["retrieval"].update({"evidence": {"nope": 1}}), "retrieval.evidence"),
    (lambda body: body["retrieval"].update({"evidence": {"memory": "vector"}}), "retrieval.evidence"),
    (lambda body: body["retrieval"].update({"evidence": []}), "retrieval.evidence"),
])
def test_profile_rejects_invalid_retrieval_settings(tmp_path, mutate, needle):
    write = _profile_copy(tmp_path, "coding")
    path = write(mutate)
    with pytest.raises(ValueError) as e:
        load_profile(path)
    assert needle in str(e.value)


# ================================================================ 窄字符集控制台兼容 (英文 Windows CP1252)

def test_force_utf8_stdio_handles_missing_and_non_reconfigurable_streams(monkeypatch):
    import aml_adapter

    class PlainStream:
        pass

    class FailingStream:
        def reconfigure(self, **_kw):
            raise ValueError("I/O operation on closed file")

    monkeypatch.setattr(sys, "stdin", None)
    monkeypatch.setattr(sys, "stdout", PlainStream())
    monkeypatch.setattr(sys, "stderr", FailingStream())
    aml_adapter._force_utf8_stdio()  # 不得抛出任何异常


def test_real_process_handles_cp1252_stdio_without_crash_or_escape(tmp_path):
    cp1252_env = {**CLEAN_ENV, "PYTHONUTF8": "0", "PYTHONIOENCODING": "cp1252"}
    # 1. 拒绝启动时的中文 stderr 必须为真 UTF-8 而非 \uXXXX 转义
    real = tmp_path / "daily"
    real.mkdir()
    (real / "vault.db").write_bytes(b"marker")
    proc_err = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "aml_adapter.py"), "--serve", "--vault", str(real), "--port", "0"],
        cwd=str(ROOT), env=cp1252_env, capture_output=True, text=True, timeout=30,
        encoding="utf-8", errors="replace",
    )
    assert proc_err.returncode == 2
    assert "真实 Vault" in proc_err.stderr
    assert "\\u771f\\u5b9e" not in proc_err.stderr

    # 2. 按配置档启动时打印中文报告不得触发 UnicodeEncodeError
    proc, port, lines = _start_with_profile(PROFILE_DIR / "local.json", tmp_path / "work", cp1252_env)
    try:
        assert any("dense: 关闭" in line for line in lines), lines
        assert _call(port, "GET", "/health")[0] == 200
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
