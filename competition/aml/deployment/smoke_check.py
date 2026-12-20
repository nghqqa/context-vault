#!/usr/bin/env python3
"""AML 端点官方口径预检 — 对"已在运行"的 Add / Search 服务做提交前的本地 smoke。

只做三件事, 全部按官方验收口径 (tools/aml_protocol.check_*) 复核:
  1. GET /health 免鉴权且返回 2xx
  2. 鉴权: 端点启用了鉴权时, 无凭据必须 401
  3. Add → 即时 Search → 空检索 → 幂等重放 → 冲突 409, 响应逐项过官方检查

不调用官方平台、不上传任何本地数据: 探针消息由脚本即时生成 (合成内容), user_id 带随机后缀。
退出码: 0 = 全部通过, 1 = 有失败项。输出不回显 token。

用法:
  python competition/aml/deployment/smoke_check.py --url http://127.0.0.1:8794
  python competition/aml/deployment/smoke_check.py --url https://<host> --token-env CV_AML_TOKEN --scheme bearer
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))

from aml_protocol import check_add_response, check_search_response  # noqa: E402

PROBE = ("Root cause: the smoke probe found that the config loader treated an empty string as a "
         "valid port number. Fix: reject blank values before integer conversion.")


def _post(url: str, body: dict, headers: dict, timeout: float) -> tuple[int, object]:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw or "null")
        except ValueError:
            return e.code, raw


def _get(url: str, timeout: float) -> int:
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=timeout) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code


def run(url: str, token: str, scheme: str, timeout: float) -> int:
    base = url.rstrip("/")
    add_url, search_url = base + "/add", base + "/search"
    auth = {}
    if token:
        if scheme == "bearer":
            auth = {"Authorization": f"Bearer {token}"}
        elif scheme == "api-key":
            auth = {"X-Api-Key": token}
        else:
            auth = {"Authorization": f"Token {token}"}
    run_id = uuid.uuid4().hex[:10]
    user = f"eval:smoke:{run_id}:user1"
    failures = 0

    def check(name: str, ok: bool, detail: str = ""):
        nonlocal failures
        if not ok:
            failures += 1
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail and not ok else ""))

    print(f"AML smoke check → {base} (auth: {'on, scheme=' + scheme if token else 'off'})")

    # 1. Health: 免鉴权 GET, 任意 2xx 即健康
    status = _get(base + "/health", timeout)
    check("GET /health 无鉴权返回 2xx", 200 <= status < 300, f"got HTTP {status}")

    # 2. 鉴权: 启用时无凭据必须 401
    if token:
        code, _ = _post(add_url, {"request_id": "x", "user_id": user, "session_id": "s", "messages": []}, {}, timeout)
        check("无凭据 Add 返回 401", code == 401, f"got HTTP {code}")

    # 3. Add → 即时 Search
    body = {"request_id": f"eval:smoke:{run_id}:chunk-0", "user_id": user, "session_id": f"eval:smoke:{run_id}:session-1",
            "messages": [{"role": "assistant", "timestamp": int(time.time() * 1000) - 3600_000, "content": PROBE}]}
    t0 = time.perf_counter()
    code, data = _post(add_url, body, auth, timeout)
    add_ms = (time.perf_counter() - t0) * 1000
    check("Add 返回 200 且 success=true、三个 ID 原样回显",
          code == 200 and isinstance(data, dict) and check_add_response(data, body) == [],
          f"got HTTP {code}: {str(data)[:160]}")

    q = {"query": "How was the empty string port problem in the config loader fixed?", "user_id": user, "top_k": 100}
    code, found = _post(search_url, q, auth, timeout)
    check("Search 返回 200、data 为数组、条目含 id / content",
          code == 200 and isinstance(found, dict) and check_search_response(found, top_k=100) == [],
          f"got HTTP {code}: {str(found)[:160]}")
    text = "\n".join(i.get("content", "") for i in (found.get("data") or [])) if isinstance(found, dict) else ""
    check("Add 后立即可检索到刚写入的证据", "empty string" in text or "blank values" in text,
          "probe evidence not returned")

    code, empty = _post(search_url, {**q, "user_id": f"eval:smoke:{run_id}:nobody"}, auth, timeout)
    check("无记忆用户返回 {\"data\": []}",
          code == 200 and isinstance(empty, dict) and empty.get("data") == [], f"got HTTP {code}")

    # 4. 幂等重放与冲突
    code, replay = _post(add_url, body, auth, timeout)
    check("相同 request_id + 相同 payload 重放返回 200 (幂等)",
          code == 200 and isinstance(replay, dict) and check_add_response(replay, body) == [],
          f"got HTTP {code}")
    conflict = {**body, "messages": [{"role": "user", "content": "different payload, same request id"}]}
    code, _ = _post(add_url, conflict, auth, timeout)
    check("相同 request_id + 不同 payload 返回 409", code == 409, f"got HTTP {code}")

    print(f"结果: {'全部通过' if failures == 0 else str(failures) + ' 项失败'} (Add 往返 {add_ms:.0f} ms)")
    return 1 if failures else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="AML Add/Search 端点官方口径预检")
    ap.add_argument("--url", required=True, help="服务根地址, 如 http://127.0.0.1:8794")
    ap.add_argument("--token-env", default="CV_AML_TOKEN", help="存放 Memory System Key 的环境变量名")
    ap.add_argument("--scheme", choices=("token", "bearer", "api-key"), default="token",
                    help="鉴权方式 (官方三种之一)")
    ap.add_argument("--timeout", type=float, default=60.0)
    args = ap.parse_args(argv)
    if "://" not in args.url or "@" in args.url:
        print("aml smoke: --url 必须是不含凭据的 http(s) 地址", file=sys.stderr)
        return 2
    return run(args.url, (os.environ.get(args.token_env) or "").strip(), args.scheme, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
