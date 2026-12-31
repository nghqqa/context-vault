#!/usr/bin/env python3
"""AML (Agent Memory Leaderboard) 兼容 Add / Search 契约适配器。

将 Context Vault 的快照存储、SQLite 倒排检索与双时态记忆封装为标准两段式接口:
  - add(messages, ...): 写入标准化 context-snapshot 并增量更新索引与记忆
  - search(query, top_k=100, budget_tokens=None): 联合记忆与快照检索, 支持显式 token 预算裁剪

可作为 Python 库直接调用, 也可通过 `--serve` 启动本地 HTTP 接口 (默认 127.0.0.1:8792)。

HTTP 边界的官方契约 (字段校验 / 响应映射 / 错误体 / 鉴权) 全部在 aml_protocol, 本模块只做
编排: 独立 cv-aml 服务与 `cv serve` 挂载的 /aml/add、/aml/search 都经 add_via_http /
search_via_http, 不维护两份实现。原有 Python API 的签名与返回结构不变 (结果条目增量附加
id / created_at)。
"""
from __future__ import annotations

import argparse
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import replace as dc_replace
import hashlib
import json
import logging
import os
import re
import signal
import sqlite3
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from aml_protocol import (  # noqa: E402
    CONTRACT_VERSION,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_VAULT,
    MAX_ID_LEN,
    RULES_BASELINE,
    SEARCH_STRATEGIES,
    ContractError,
    add_response,
    check_auth,
    error_body,
    flatten_content,
    lingering_close,
    read_json_body,
    request_path,
    search_response,
    send_json,
    timestamp_ms_to_iso,
    to_utc_iso,
    validate_add_request,
    validate_search_request,
)
import cv_evidence  # noqa: E402
import cv_export  # noqa: E402
from cv_retrieval import (  # noqa: E402
    DEFAULT_STRATEGY,
    EVIDENCE_ENV_PREFIX,
    STRATEGY_ENV,
)
from cv_core import (  # noqa: E402
    LocalThreadingHTTPServer,
    SCHEMA,
    atomic_write_text,
    db,
    estimate_text_tokens,
    now_iso,
    parse_budget_tokens as _parse_budget_tokens,
    truncate_to_tokens as _truncate_to_tokens,
)
import cv_memory  # noqa: E402
from cv_index import VaultIndex, block_text, make_block_text  # noqa: E402
from cv_rank import TextCaps  # noqa: E402

MAX_HTTP_BODY_BYTES = 64 * 1024 * 1024  # 请求体上限 64 MiB (超限 413 不重试, 上限须容纳单次长轨迹 Add)
DEFAULT_MAX_TENANTS = 64                # 租户适配器 LRU 上限 (防 SQLite 句柄泄漏)
MAX_TIMESTAMP_MS = 4102444800000        # 2100-01-01T00:00:00Z, 超出视为非法时间戳
HYBRID_K_CONST = 60                    # 与 cv_semantic.HYBRID_K 同值 (模块级常量, 避免为它多一层导入)
# 索引文本 full 档: tool 回显与长消息全文进索引 (默认档只索引 tool 前 500 字符 / 叙述前 180 词,
# 日志尾部的报错与根因无法被词法召回)。上限仍然有界, 只是抬到能覆盖一次官方分块的规模。
FULL_TEXT_TOOL_CHARS = 32768
FULL_TEXT_TOOL_CALL_CHARS = 2048
FULL_TEXT_CAPS = TextCaps(narr_words=2000, narr_cjk=1500, tool_cjk=400)
FULL_TEXT_CONFIG_ID = "aml-full-text"
# 周期性全目录对账的间隔 (秒)。常规 Add 只把新快照追加进索引 / 只抽取它的记忆; 快照目录被外部
# 改动 (创建 / 删除 / 改名) 由目录修改时间即时发现并触发对账, 这里只是兜底: 原地改写文件内容
# 不会改变目录修改时间, 只能靠扫描发现, 所以仍然保留一个低频的全量对账。
RECONCILE_SECONDS = 30.0


def _flatten_content(content) -> str:
    """兼容别名: 实现已移至 aml_protocol.flatten_content。"""
    return flatten_content(content)


def _block_ts(msg: dict) -> str:
    """消息 timestamp (Unix 毫秒) → 块级 ts (UTC ISO); 缺失或非法返回空串 (Python API 保持宽容)。"""
    ts = msg.get("timestamp")
    if ts is None or isinstance(ts, bool):
        return ""
    try:
        ms = int(ts)
    except (TypeError, ValueError):
        return ""
    if not (0 < ms < MAX_TIMESTAMP_MS):
        return ""
    return timestamp_ms_to_iso(ms)


def _to_blocks(messages: list[dict]) -> list[dict]:
    """消息 → 快照块。保持原始顺序与角色 (role 规范化为小写; tool → tool_result 块),
    携带 timestamp 的消息在块上落 ts, 供记忆引擎取真实事件时间与 created_at 回溯。"""
    blocks = []
    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "user").strip().lower() or "user"
        text = flatten_content(msg.get("content"))
        if not text:
            continue
        if role == "tool":
            block = {"type": "tool_result", "role": "tool", "content": text}
        else:
            block = {"type": "text", "role": role, "content": text}
        ts = _block_ts(msg)
        if ts:
            block["ts"] = ts
        blocks.append(block)
    return blocks


AML_REQUEST_TABLE = """
CREATE TABLE IF NOT EXISTS aml_requests (
    request_id TEXT PRIMARY KEY,
    payload_hash TEXT NOT NULL,
    response_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


class RequestConflictError(ValueError):
    """同 request_id 携带不同 payload 时抛出 (映射 HTTP 409 Conflict)。"""


def _normalize_request_id(val) -> str | None:
    """校验可选的 request_id: 拒绝非字符串、纯空白与超长值; 返回原值 (不 strip — 回显须逐字节一致)。"""
    if val is None:
        return None
    if not isinstance(val, str):
        raise ValueError("request_id 必须为字符串")
    if not val.strip():
        raise ValueError("request_id 不能为空白字符串")
    if len(val) > MAX_ID_LEN:
        raise ValueError(f"request_id 长度不能超过 {MAX_ID_LEN} 字符")
    return val


def _safe_tenant_id(user_id: str) -> str:
    """将 user_id 规范化为安全的单层目录名, 防止路径穿越。"""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (user_id or "").strip()).strip("._")
    if not cleaned:
        raise ValueError("非法的 user_id")
    digest = hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:8]
    return f"{cleaned[:40]}_{digest}"


def _atomic_write_text(path: Path, text: str) -> None:
    """同目录临时文件 + os.replace 原子写入, 避免并发读到半写 JSON。"""
    atomic_write_text(path, text, fsync=True)


def _memory_evidence_id(kind, content) -> str:
    """记忆条目的稳定证据 ID: 内容寻址 (派生表重建 / 服务重启后不变)。"""
    return "mem_" + hashlib.sha1(f"{kind}|{content}".encode("utf-8")).hexdigest()[:16]


def _tenant_label(user_id) -> str:
    """访问日志里的租户标签: 只记哈希前 8 位, 不落原始 user_id (评测数据)。"""
    return hashlib.sha256(str(user_id or "").encode("utf-8")).hexdigest()[:8] if user_id else "-"


def _logger() -> logging.Logger:
    lg = logging.getLogger("cv.aml")
    if not lg.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        lg.addHandler(handler)
    lg.setLevel(_log_level())
    lg.propagate = False
    return lg


def _log_level() -> int:
    name = (os.environ.get("CV_AML_LOG_LEVEL") or "INFO").strip().upper()
    return getattr(logging, name, logging.INFO)


def _max_body_bytes(max_body_mb=None) -> int:
    """请求体上限: 默认 64 MiB; 参数 / CV_AML_MAX_BODY_MB 可调 (1 MiB ~ 1 GiB, 不允许无上限)。"""
    src = max_body_mb if max_body_mb not in (None, "") else os.environ.get("CV_AML_MAX_BODY_MB")
    try:
        mb = int(float(src if src not in (None, "") else MAX_HTTP_BODY_BYTES // 1048576))
    except (TypeError, ValueError):
        mb = MAX_HTTP_BODY_BYTES // 1048576
    return max(1, min(mb, 1024)) * 1048576


def _max_tenants(raw=None) -> int:
    src = raw if raw is not None else os.environ.get("CV_AML_MAX_TENANTS")
    try:
        n = int(float(src if src not in (None, "") else DEFAULT_MAX_TENANTS))
    except (TypeError, ValueError):
        n = DEFAULT_MAX_TENANTS
    return max(1, n)


def resolve_strategy(raw=None, environ=None) -> str:
    """检索策略: 显式参数 > 环境变量 CV_AML_STRATEGY > 默认 evidence。非法值抛 ValueError。"""
    env = os.environ if environ is None else environ
    val = raw if raw not in (None, "") else env.get(STRATEGY_ENV)
    val = DEFAULT_STRATEGY if val in (None, "") else str(val).strip().lower()
    if val not in SEARCH_STRATEGIES:
        raise ValueError(f"strategy 必须是 {' / '.join(SEARCH_STRATEGIES)}, 得到 {raw!r}")
    return val


def build_vault_index(vault: Path, cfg: cv_evidence.EvidenceConfig) -> VaultIndex:
    """按证据配置建租户索引。index_text=full 时用全文块文本与放宽的索引词上限 —
    两者都进 VaultIndex 的配置指纹, 与默认索引不会被互相复用。"""
    if cfg.index_text == "full":
        return VaultIndex(vault, make_block_text(FULL_TEXT_TOOL_CHARS, FULL_TEXT_TOOL_CALL_CHARS),
                          text_caps=FULL_TEXT_CAPS, config_id=FULL_TEXT_CONFIG_ID)
    return VaultIndex(vault, block_text)


class TenantRouter:
    """按 user_id 隔离的多租户适配器路由器 (带 LRU 上限, 防止 SQLite 句柄泄漏)。"""

    def __init__(self, base_vault: Path | str, max_adapters: int = DEFAULT_MAX_TENANTS, default_idx: VaultIndex | None = None,
                 strategy: str | None = None, config=None):
        self.base_vault = Path(base_vault)
        self.max_adapters = max(1, int(max_adapters))
        self._default_idx = default_idx
        self.strategy = resolve_strategy(strategy)                 # 非法值在构造时就报错
        self.evidence_config = cv_evidence.EvidenceConfig.resolve(config)
        self._lock = threading.Lock()
        self._adapters: OrderedDict[str, AMLMemoryAdapter] = OrderedDict()
        self._in_use: dict[str, int] = {}

    def _evict_idle_locked(self) -> list[AMLMemoryAdapter]:
        evicted: list[AMLMemoryAdapter] = []
        if len(self._adapters) <= self.max_adapters:
            return evicted
        for k in list(self._adapters.keys()):
            if len(self._adapters) <= self.max_adapters:
                break
            if self._in_use.get(k, 0) > 0:
                continue
            evicted.append(self._adapters.pop(k))
        return evicted

    def _get_or_create_locked(self, key: str) -> AMLMemoryAdapter:
        ad = self._adapters.get(key)
        if ad is not None:
            self._adapters.move_to_end(key)
            return ad
        target = self.base_vault if not key else (self.base_vault / "tenants" / key)
        shared_idx = self._default_idx if not key else None
        ad = AMLMemoryAdapter(target, idx=shared_idx, strategy=self.strategy, config=self.evidence_config)
        self._adapters[key] = ad
        return ad

    def for_user(self, user_id: str | None = None) -> AMLMemoryAdapter:
        key = "" if not user_id else _safe_tenant_id(str(user_id))
        with self._lock:
            ad = self._get_or_create_locked(key)
            evicted = self._evict_idle_locked()
        for old in evicted:
            old.close()
        return ad

    @contextmanager
    def borrow(self, user_id: str | None = None):
        """借用租户适配器并在整个请求周期持有引用计数，防止 LRU 淘汰正在使用的租户。"""
        key = "" if not user_id else _safe_tenant_id(str(user_id))
        with self._lock:
            ad = self._get_or_create_locked(key)
            self._in_use[key] = self._in_use.get(key, 0) + 1
            evicted = self._evict_idle_locked()
        for old in evicted:
            old.close()
        try:
            yield ad
        finally:
            evicted_after: list[AMLMemoryAdapter] = []
            with self._lock:
                cnt = self._in_use.get(key, 0)
                if cnt <= 1:
                    self._in_use.pop(key, None)
                else:
                    self._in_use[key] = cnt - 1
                evicted_after = self._evict_idle_locked()
            for old in evicted_after:
                old.close()

    def close_all(self):
        with self._lock:
            adapters = list(self._adapters.values())
            self._adapters.clear()
            self._in_use.clear()
        for ad in adapters:
            ad.close()


class AMLMemoryAdapter:
    """AML Add / Search 协议适配器 (零第三方依赖, 线程安全)。"""

    def __init__(self, vault: Path | str, idx: VaultIndex | None = None, strategy: str | None = None, config=None):
        self.vault = Path(vault)
        self._lock = threading.RLock()
        self.strategy = resolve_strategy(strategy)
        # 证据配置: 显式 dict / EvidenceConfig > 环境变量 (CV_AML_EVIDENCE_*) > 默认
        self.evidence_config = (config if isinstance(config, cv_evidence.EvidenceConfig)
                                else cv_evidence.EvidenceConfig.resolve(config))
        self._mem_reconciled = 0.0         # 上次全量记忆对账的时刻 (monotonic)
        (self.vault / "snapshots").mkdir(parents=True, exist_ok=True)
        conn = db(self.vault)
        try:
            conn.executescript(SCHEMA + AML_REQUEST_TABLE)
            cv_memory.ensure_memory_schema(conn)
            conn.commit()
        finally:
            conn.close()
        self._owns_idx = idx is None
        self._idx = idx if idx is not None else build_vault_index(self.vault, self.evidence_config)

    def close(self):
        with self._lock:
            if getattr(self, "_owns_idx", True) and getattr(self, "_idx", None) is not None:
                self._idx._close()

    def add(
        self,
        messages: list[dict],
        *,
        session_id: str | None = None,
        request_id: str | None = None,
        project: str = "aml",
        cwd: str = "",
        agent: str = "aml",
        parent_snapshot: str | None = None,
        extract_memory: bool = True,
        redact: bool | None = None,
    ) -> dict:
        blocks = _to_blocks(messages)
        if not blocks:
            raise ValueError("messages 为空, 无法创建快照")
        do_redact = (os.environ.get("CV_REDACT_SECRETS") == "1") if redact is None else bool(redact)
        redacted_n = 0
        if do_redact:
            for b in blocks:
                if isinstance(b.get("content"), str):
                    b["content"], n = cv_export.redact_secrets(b["content"])
                    redacted_n += n
        req_id = _normalize_request_id(request_id)
        eff_cwd = cwd or f"/aml/{project}"
        # 哈希纳入命名空间与完整元数据 (含块级 ts), 生成纯 hex ID (匹配全链路 ^cv_[0-9a-f]{8,64}$ 守卫)
        hash_payload = {
            "ns": "aml",
            "blocks": blocks,
            "session_id": session_id or "",
            "project": project,
            "cwd": eff_cwd,
            "agent": agent,
            "parent_snapshot": parent_snapshot,
        }
        payload_hash = hashlib.sha256(
            json.dumps(hash_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:16]
        # 请求级幂等指纹额外包含 extract_memory, 避免同 request_id 切换行为参数时误重放
        req_hash = hashlib.sha256(
            json.dumps(
                {"payload": hash_payload, "extract_memory": bool(extract_memory)},
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        sid = f"cv_{payload_hash}"
        snap_path = self.vault / "snapshots" / f"{sid}.json"

        with self._lock:
            conn = db(self.vault)
            try:
                return self._add_locked(conn, blocks=blocks, session_id=session_id, req_id=req_id,
                                        req_hash=req_hash, sid=sid, snap_path=snap_path, project=project,
                                        eff_cwd=eff_cwd, agent=agent, parent_snapshot=parent_snapshot,
                                        extract_memory=extract_memory)
            finally:
                conn.close()

    def _add_locked(self, conn, *, blocks, session_id, req_id, req_hash, sid, snap_path, project,
                    eff_cwd, agent, parent_snapshot, extract_memory) -> dict:
        """一次 Add 的写入主体 (调用方持 self._lock 并提供 vault.db 连接)。

        持久化次序: 快照文件独立 fsync 落盘 → 目录登记 + 记忆 + 幂等账本在**同一个事务**里一次提交,
        倒排索引在另一个库里同步更新。此前每次 Add 有 3 个各自 fsync 的事务和 4 个短连接, 其中只有
        幂等账本是不可重建的数据; 合并之后「返回 200 即已持久化且可检索」的保证不变而更强
        (不会出现账本已落、记忆没落之类的中间态)。任何一步失败 → 关闭连接即回滚, 平台重试。"""
        reserved_req = False
        if req_id is not None:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            cached = self._lookup_request(req_id, req_hash, conn=conn)
            if cached is not None:
                conn.rollback()
                return cached
            try:
                conn.execute(
                    "INSERT INTO aml_requests(request_id, payload_hash, response_json, created_at) "
                    "VALUES(?,?,?,?)",
                    (req_id, req_hash, "", now_iso()),
                )
                reserved_req = True
            except sqlite3.IntegrityError:
                conn.rollback()
                row = conn.execute(
                    "SELECT payload_hash, response_json FROM aml_requests WHERE request_id=?",
                    (req_id,),
                ).fetchone()
                replayed = self._replay_or_conflict(row, req_id, req_hash)
                if replayed is not None:
                    return replayed
                raise

        created_snap = False
        indexed_new = False
        try:
            if snap_path.exists():
                env = json.loads(snap_path.read_text(encoding="utf-8"))
                src_sid = (env.get("capture") or {}).get("source_session_id") or session_id or f"aml_{uuid.uuid4().hex[:12]}"
            else:
                now = now_iso()
                src_sid = session_id or f"aml_{uuid.uuid4().hex[:12]}"
                env = {
                    "spec": "context-snapshot/0.1",
                    "id": sid,
                    "created_at": now,
                    "capture": {
                        "agent": agent,
                        "source_format": "aml-api",
                        "session_ref": src_sid,
                        "source_session_id": src_sid,
                        "cwd": eff_cwd,
                        "project": project,
                        "completeness": "full",
                    },
                    "stats": {
                        "tokens_in": 0,
                        "tokens_out": 0,
                        "reasoning_tokens": 0,
                        "cache_read": 0,
                        "cache_write": 0,
                        "total_tokens": 0,
                        "cost_usd": 0.0,
                        "usage_events": 0,
                        "blocks_total": len(blocks),
                        "blocks_dropped": 0,
                    },
                    "conversation": blocks,
                    "lineage": {
                        "parent_snapshot": parent_snapshot,
                        "fork_of": None,
                    },
                }
                _atomic_write_text(snap_path, json.dumps(env, ensure_ascii=False, indent=1))
                created_snap = True

            cv_export.register_snapshot(conn, env, sid, snap_path)      # 未提交: 与后面的一切一起提交
            # 同步语义: 索引与记忆更新完成后才返回 (HTTP 200 = 立即可检索)。
            # 增量快路径: 已知刚写下的这一个文件, 直接追加索引 / 只抽取它的记忆, 不扫描目录、
            # 不重算全部覆盖关系 (第一阶段实测 1000 快照时这两项占 Add 的 80%)。
            fast = self._idx.index_path(snap_path)
            indexed_new = True
            # 对账: 快路径没走通 → 立即全目录扫描; 走通了 → 目录被外部改动时立即扫描, 否则至多每
            # RECONCILE_SECONDS 扫描一次 (兜住原地改写)
            self._idx.rebuild(stale_after=RECONCILE_SECONDS if fast else 0.0)
            if sid not in self._idx.meta:
                # 索引没有真正更新 (例如派生库被他进程锁住): 不能报 200 — 返回 503 让平台重试,
                # 幂等账本尚未落账, 重试会重新走完写入
                raise sqlite3.OperationalError("search index was not updated")
            mem_res = {}
            if extract_memory:
                whole = (not fast or self._idx.dir_changed()
                         or time.monotonic() - self._mem_reconciled >= RECONCILE_SECONDS)
                if whole:
                    self._mem_reconciled = time.monotonic()
                mem_res = cv_memory.extract_memories_incremental(
                    self.vault, snapshot_id=None if whole else sid,
                    conn=conn, commit=False, with_counts=False, ensure_schema=False)
            res = {
                "snapshot_id": sid,
                "source_session_id": src_sid,
                "blocks": len(blocks),
                "memories_extracted": mem_res.get("added", 0) if isinstance(mem_res, dict) else 0,
                "idempotent_replay": False,
            }
            if req_id is not None:
                if reserved_req:
                    conn.execute(
                        "UPDATE aml_requests SET response_json=? WHERE request_id=?",
                        (json.dumps(res, ensure_ascii=False), req_id),
                    )
                else:
                    res = self._record_request(req_id, req_hash, res, conn=conn)
            conn.commit()                                                  # 本次 Add 唯一的持久化提交
            return res
        except BaseException:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            if created_snap:
                try:
                    snap_path.unlink(missing_ok=True)
                except OSError:
                    pass
                if indexed_new:
                    try:
                        self._idx.rebuild(stale_after=0.0)
                    except Exception:
                        pass
            raise

    def _lookup_request(self, req_id: str, req_hash: str, conn=None) -> dict | None:
        """按 request_id 查幂等账本: 同 payload → 重放缓存响应; 不同 payload → 409 冲突。"""
        owns = conn is None
        conn = conn if conn is not None else db(self.vault)
        try:
            row = conn.execute(
                "SELECT payload_hash, response_json FROM aml_requests WHERE request_id=?",
                (req_id,),
            ).fetchone()
        finally:
            if owns:
                conn.close()
        return self._replay_or_conflict(row, req_id, req_hash)

    @staticmethod
    def _replay_or_conflict(row, req_id: str, req_hash: str) -> dict | None:
        if row is None:
            return None
        if row[0] != req_hash:
            raise RequestConflictError(f"request_id 冲突: {req_id}")
        cached = json.loads(row[1])
        cached["idempotent_replay"] = True
        return cached

    def _record_request(self, req_id: str, req_hash: str, res: dict, conn=None) -> dict:
        """落幂等账本 (并入调用方的事务; 自带连接时自己提交)。并发同 request_id 撞主键时按既有行裁决
        (同 payload 重放 / 异 payload 冲突), 并放弃本次事务里尚未提交的全部写入。"""
        owns = conn is None
        conn = conn if conn is not None else db(self.vault)
        try:
            try:
                conn.execute(
                    "INSERT INTO aml_requests(request_id, payload_hash, response_json, created_at) "
                    "VALUES(?,?,?,?)",
                    (req_id, req_hash, json.dumps(res, ensure_ascii=False), now_iso()),
                )
                if owns:
                    conn.commit()
            except sqlite3.IntegrityError:
                conn.rollback()
                row = conn.execute(
                    "SELECT payload_hash, response_json FROM aml_requests WHERE request_id=?",
                    (req_id,),
                ).fetchone()
                return self._replay_or_conflict(row, req_id, req_hash) or res
        finally:
            if owns:
                conn.close()
        return res

    def search(
        self,
        query: str,
        *,
        top_k: int = 100,
        budget_tokens: int | None = None,
        include_memories: bool = True,
        include_history: bool = False,
        strategy: str | None = None,
    ) -> dict:
        """AML Search。返回结构对三种策略一致: {query, total, trimmed, results}, 条目含
        id / content / score / created_at (+ source / sid / metadata 供调试与内部调用方)。

        strategy (默认取适配器配置, 再默认 evidence):
          legacy   第一阶段路径: 每演进链一条 400 字符摘录 + 记忆条目融合 (对照用, 原样保留)
          message  消息级召回: 一条消息一条 (稳定 ID = 快照:块序号), 不扩展相邻
          evidence 消息级召回 + 相邻组装 / 合并去重 / Token 预算 (cv_evidence)
        """
        if isinstance(top_k, bool):
            raise ValueError("top_k 必须为整数")
        parsed_budget = _parse_budget_tokens(budget_tokens)
        strat = self.strategy if strategy in (None, "") else resolve_strategy(strategy)
        if strat == "legacy":
            return self._search_legacy(query, top_k=top_k, budget_tokens=budget_tokens,
                                       include_memories=include_memories, include_history=include_history)
        top_k_int = max(1, min(int(top_k), 1000))
        dense_active = False
        try:
            from cv_semantic import DenseProvider
            dense_active = DenseProvider(vault=self.vault).available
        except Exception:
            dense_active = False

        if dense_active:
            # 扩大词法候选池并暂缓总预算截断, 避免高语义相关证据在 RRF 重排前被提前截掉
            pool_k = min(1000, max(top_k_int * 3, 60))
            pool_cfg = self.evidence_config
            if strat == "evidence" and (self.evidence_config.total_budget or self.evidence_config.max_items):
                pool_cfg = dc_replace(
                    self.evidence_config,
                    total_budget=0,
                    max_items=max(pool_k, self.evidence_config.max_items or 0),
                )
            res = cv_evidence.search_evidence(self, query, top_k=pool_k, budget_tokens=None,
                                              include_memories=include_memories, include_history=include_history,
                                              cfg=pool_cfg, strategy=strat)
            try:
                default_budget = self.evidence_config.total_budget if strat == "evidence" else None
                limit_k = (
                    min(self.evidence_config.max_items, top_k_int)
                    if (strat == "evidence" and self.evidence_config.max_items)
                    else top_k_int
                )
                reranked, trimmed, did_rerank = self._dense_rerank_results(
                    query, res["results"], top_k=limit_k,
                    budget_tokens=parsed_budget, default_budget=default_budget,
                )
                if did_rerank:
                    res["results"] = reranked
                    res["total"] = len(reranked)
                    res["trimmed"] = bool(trimmed)
                    if isinstance(res.get("evidence"), dict):
                        res["evidence"]["dense_reranked"] = True
            except Exception as exc:
                _logger().warning("aml search (%s): dense rerank failed, falling back to lexical: %s", strat, exc)
                res = cv_evidence.search_evidence(self, query, top_k=top_k, budget_tokens=budget_tokens,
                                                  include_memories=include_memories, include_history=include_history,
                                                  cfg=self.evidence_config, strategy=strat)
        else:
            res = cv_evidence.search_evidence(self, query, top_k=top_k, budget_tokens=budget_tokens,
                                              include_memories=include_memories, include_history=include_history,
                                              cfg=self.evidence_config, strategy=strat)
        for item in res["results"]:      # 块级 ts 已是 UTC ISO; 非标准写法统一成官方 created_at 形态
            if item.get("created_at"):
                item["created_at"] = to_utc_iso(item["created_at"])
        return res

    def _dense_rerank_results(
        self,
        query: str,
        items: list[dict],
        *,
        top_k: int,
        budget_tokens: int | None = None,
        default_budget: int | None = None,
    ) -> tuple[list[dict], bool, bool]:
        """当 DenseProvider 可用时，对 evidence/message 候选池做稠密向量余弦相似度 × 词法位次 RRF 重排。"""
        if not items:
            return items, False, False
        from cv_semantic import HYBRID_K, DenseProvider, EmbeddingCache, rrf_fuse
        prov = DenseProvider(vault=self.vault)
        if not prov.available:
            return items, False, False
        cache = EmbeddingCache(self.vault)
        try:
            texts = [str(it.get("content") or "")[:2000] for it in items]
            cached, missing = cache.get_many(prov.model, texts)
            if missing:
                uniq_missing = list(dict.fromkeys(missing))
                fresh = prov.embed(uniq_missing)
                by_text = dict(zip(uniq_missing, fresh))
                cached = [v if v is not None else by_text[t] for v, t in zip(cached, texts)]
                cache.put_many(prov.model, uniq_missing, [by_text[t] for t in uniq_missing])
            qvec = prov.embed([query])[0]
        finally:
            cache.close()

        def _dot(a, b):
            return sum(x * y for x, y in zip(a, b))

        def _norm(a):
            return max(sum(x * x for x in a) ** 0.5, 1e-9)

        qn = _norm(qvec)
        lexical_ids = list(range(len(items)))
        dense_ranked = sorted(
            ((_dot(qvec, v) / (qn * _norm(v)), i) for i, v in enumerate(cached)),
            key=lambda kv: (-kv[0], kv[1]),
        )
        dense_ids = [i for _, i in dense_ranked]
        fused = rrf_fuse([lexical_ids, dense_ids], k=HYBRID_K)

        reordered: list[dict] = []
        for rank, (idx_i, _rrf_score) in enumerate(fused[:top_k]):
            item = dict(items[idx_i])
            item["score"] = round((HYBRID_K + 1.0) / (HYBRID_K + 1.0 + rank), 4)
            reordered.append(item)

        eff_budget = (
            budget_tokens if (budget_tokens is not None and budget_tokens > 0)
            else (default_budget if (default_budget is not None and default_budget > 0) else None)
        )
        trimmed = False
        if eff_budget is not None:
            budget = max(64, eff_budget)
            kept: list[dict] = []
            used = 0
            for item in reordered:
                cost = estimate_text_tokens(item["content"])
                if kept and used + cost > budget:
                    trimmed = True
                    break
                if not kept and used + cost > budget:
                    clipped = dict(item)
                    clipped["content"] = _truncate_to_tokens(item["content"], budget)
                    kept.append(clipped)
                    trimmed = True
                    break
                kept.append(item)
                used += cost
            reordered = kept
        return reordered, trimmed, True

    def _search_legacy(
        self,
        query: str,
        *,
        top_k: int = 100,
        budget_tokens: int | None = None,
        include_memories: bool = True,
        include_history: bool = False,
    ) -> dict:
        top_k = max(1, min(int(top_k), 1000))
        parsed_budget = _parse_budget_tokens(budget_tokens)

        mem_candidates: list[dict] = []
        snap_candidates: list[dict] = []
        with self._lock:
            if include_memories:
                mems = cv_memory.memory_search_api(
                    self.vault, query, limit=min(top_k, 50), include_history=include_history, track_hits=False
                )
                for m in mems:
                    rel = float(m.get("score") or 0.0)
                    conf = float(m.get("confidence") or 1.0)
                    # 用查询相关度做主分, confidence 仅作轻量加权
                    raw_score = rel * (1.0 + 0.05 * min(conf, 5.0)) if rel > 0 else 0.0
                    content = m.get("content", "")
                    snap_meta = self._idx.meta.get(m.get("snapshot")) or {}
                    mem_candidates.append({
                        "id": _memory_evidence_id(m.get("kind"), content),
                        "created_at": to_utc_iso(m.get("event_ts")) or to_utc_iso(snap_meta.get("created_at")),
                        "source": "memory",
                        "sid": m.get("snapshot", ""),
                        "_raw_score": raw_score,
                        "content": content,
                        "metadata": {
                            "kind": m.get("kind"),
                            "status": m.get("status", "active"),
                            "project": m.get("project"),
                            "block_idx": m.get("block_idx"),
                            "confidence": round(conf, 4),
                            "raw_score": round(rel, 4),
                        },
                    })
            ctx = self._idx.context(query, limit=top_k)
            ctx_results = list(ctx.get("results", []))
            # 若显式配置了 CV_EMBEDDINGS_URL, 用稠密向量 RRF 重排快照候选 (零配置零开销)。
            # 融合后的位次必须被下面的最终排序采用: 此前这里只把 ctx_results 排了一遍, 随后合并阶段又按
            # 归一化的原始 BM25 分重排, RRF 的顺序被整个覆盖 (第二阶段实测最终顺序与原始 BM25 的
            # Kendall tau = 1.000)。所以把融合位次换成 (0, 1] 的排序键一路带到合并阶段。
            hybrid_rank: dict = {}
            try:
                from cv_semantic import HYBRID_K, DenseProvider, hybrid_search
                prov = DenseProvider(vault=self.vault)
                if prov.available and ctx_results:
                    hyb = hybrid_search(self._idx, self.vault, query, top_k, provider=prov)
                    hybrid_rank = {h["sid"]: i for i, h in enumerate(hyb.get("hits", [])) if h.get("hybrid_rank") is not None}
                    if hybrid_rank:
                        ctx_results.sort(key=lambda r: hybrid_rank.get(r.get("sid", ""), len(hybrid_rank)))
            except Exception:
                hybrid_rank = {}
            for r in ctx_results:
                sid = r.get("sid", "")
                raw_score = float(r.get("score") or 0.0)
                snap_candidates.append({
                    # 证据 ID = 快照 ID + 块序号: 快照不可变 → 同一证据重复查询 ID 稳定
                    "id": f"{sid}:b{r.get('block')}",
                    "created_at": to_utc_iso(r.get("ts")) or to_utc_iso((self._idx.meta.get(sid) or {}).get("created_at")),
                    "source": "snapshot",
                    "sid": sid,
                    "_raw_score": raw_score,
                    "content": r.get("excerpt", ""),
                    "metadata": {
                        "block": r.get("block"),
                        "role": r.get("role"),
                        "cwd": r.get("cwd"),
                        "versions": r.get("versions", 1),
                        "raw_score": round(raw_score, 4),
                    },
                })

        # 两路分数各自归一到 (0, 1] 后融合排序, 避免低相关 memory 挤掉高相关 snapshot
        max_mem = max((c["_raw_score"] for c in mem_candidates), default=0.0)
        max_snap = max((c["_raw_score"] for c in snap_candidates), default=0.0)
        merged: list[dict] = []
        for idx_i, c in enumerate(mem_candidates):
            norm = (c["_raw_score"] / max_mem) if max_mem > 0 else (0.5 / (idx_i + 1))
            c["score"] = round(norm, 4)
            c["_rank_key"] = (norm, 1 if c["_raw_score"] > 0 else 0, -idx_i)
            merged.append(c)
        for idx_i, c in enumerate(snap_candidates):
            norm = (c["_raw_score"] / max_snap) if max_snap > 0 else 0.0
            if hybrid_rank:
                # 稠密重排生效: 快照路的排序分 = 融合位次的倒数 (位次 0 → 1.0, 单调递减),
                # 与记忆路的归一化分同在 (0, 1]; 原始 BM25 分留在 metadata.raw_score
                rank = hybrid_rank.get(c["sid"])
                norm = round((HYBRID_K_CONST + 1.0) / (HYBRID_K_CONST + 1.0 + (rank if rank is not None else len(hybrid_rank))), 6)
            c["score"] = round(norm, 4)
            c["_rank_key"] = (norm, 0, -(hybrid_rank.get(c["sid"], len(hybrid_rank)) if hybrid_rank else idx_i), -idx_i)
            merged.append(c)

        merged.sort(key=lambda x: x["_rank_key"], reverse=True)

        # 先去重, 再按 top_k 切片 (避免前 top_k 内重复项导致返回数无故不足)
        seen_norm: set[str] = set()
        results: list[dict] = []
        for item in merged:
            item.pop("_raw_score", None)
            item.pop("_rank_key", None)
            norm = " ".join(item["content"].split())[:160]
            if norm and norm in seen_norm:
                continue
            if norm:
                seen_norm.add(norm)
            results.append(item)
            if len(results) >= top_k:
                break

        trimmed = False
        if parsed_budget is not None and parsed_budget > 0:
            budget = max(64, parsed_budget)
            kept: list[dict] = []
            used = 0
            for item in results:
                cost = estimate_text_tokens(item["content"])
                if kept and used + cost > budget:
                    trimmed = True
                    break
                if not kept and used + cost > budget:
                    clipped = dict(item)
                    clipped["content"] = _truncate_to_tokens(item["content"], budget)
                    kept.append(clipped)
                    trimmed = True
                    break
                kept.append(item)
                used += cost
            results = kept

        return {
            "query": query,
            "total": len(results),
            "trimmed": trimmed,
            "results": results,
        }


# ================================================================ HTTP 入口共用编排 (cv-aml 与 cv serve /aml/*)

def add_via_http(router: TenantRouter, body: dict, headers=None) -> tuple[int, dict]:
    """校验 → 路由租户 → add → 官方响应。返回 (HTTP 状态码, 响应体)。

    422 字段校验 / 409 request_id 冲突 / 503 存储暂不可用 (平台可重试) / 500 内部错误。
    校验失败不会创建租户目录。
    """
    try:
        req = validate_add_request(body, headers)
        with router.borrow(req["user_id"]) as adapter:
            res = adapter.add(
                req["messages"],
                session_id=req["session_id"],
                request_id=req["request_id"],
                project=req["project"],
                cwd=req["cwd"],
                agent=req["agent"],
                parent_snapshot=req["parent_snapshot"],
                extract_memory=req["extract_memory"],
                redact=req["redact"],
            )
        return 200, add_response(res, req)
    except ContractError as e:
        return e.status, e.body()
    except RequestConflictError as e:
        return 409, error_body(str(e))
    except ValueError as e:
        return 422, error_body(str(e), errors=[{"loc": ["messages"], "msg": str(e)}])
    except sqlite3.OperationalError:
        _logger().exception("aml add: storage temporarily unavailable")
        return 503, error_body("storage temporarily unavailable")
    except Exception:
        _logger().exception("aml add: internal error")
        return 500, error_body("internal error")


def search_via_http(router: TenantRouter, body: dict) -> tuple[int, dict]:
    """校验 → 路由租户 → search → 官方 {"data": [...]} 响应。返回 (HTTP 状态码, 响应体)。"""
    try:
        req = validate_search_request(body)
        with router.borrow(req["user_id"]) as adapter:
            res = adapter.search(
                req["query"],
                top_k=req["top_k"],
                budget_tokens=req["budget_tokens"],
                include_memories=req["include_memories"],
                include_history=req["include_history"],
                strategy=req.get("strategy"),
            )
        return 200, search_response(res)
    except ContractError as e:
        return e.status, e.body()
    except ValueError as e:
        _logger().info("aml search: rejected (%s)", type(e).__name__)
        msg = str(e)
        loc = (
            ["budget_tokens"] if "budget" in msg.lower()
            else ["strategy"] if "strategy" in msg.lower()
            else ["top_k"]
        )
        return 422, error_body(msg, errors=[{"loc": loc, "msg": msg}])
    except sqlite3.OperationalError:
        _logger().exception("aml search: storage temporarily unavailable")
        return 503, error_body("storage temporarily unavailable")
    except Exception:
        _logger().exception("aml search: internal error")
        return 500, error_body("internal error")


# ================================================================ 独立 HTTP 服务

class _AMLService:
    """独立 AML 服务的共享状态 (路由器 / 鉴权 / 容量 / 日志), 供 Handler 闭包持有。"""

    def __init__(self, vault: Path, token: str | None, max_body_mb=None, max_tenants=None,
                 strategy: str | None = None, config=None):
        self.router = TenantRouter(vault, max_adapters=_max_tenants(max_tenants), strategy=strategy, config=config)
        self.token = token or ""
        self.max_body_bytes = _max_body_bytes(max_body_mb)
        self.started_at = now_iso()
        self.logger = _logger()


class _AMLHTTPServer(LocalThreadingHTTPServer):
    """AML HTTP 服务器 (继承 LocalThreadingHTTPServer: 按 OS 设 reuse 并跳过反向 DNS)。"""


def _make_handler(svc: _AMLService):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 300                   # 慢速 / 挂死连接的读超时 (秒): 空闲 keep-alive 线程不会无限堆积
        disable_nagle_algorithm = True  # 小响应分两次 write 时避免 Nagle × 延迟 ACK 的 40ms 停顿

        def log_message(self, *a):
            pass

        def _send(self, code: int, obj: dict, close: bool = False):
            send_json(self, code, obj, close=close)

        def _not_found(self):
            self._send(404, {"error": "not found", "detail": {"reason": "not found"}})

        def do_GET(self):
            if request_path(self.path) == "/health":
                # 官方: Health 为免鉴权 GET, 任意 2xx 即健康
                self._send(200, {
                    "ok": True, "service": "context-vault-aml", "adapter": "aml-v1",
                    "contract": CONTRACT_VERSION, "rules_baseline": RULES_BASELINE,
                    "tenant_isolation": True, "auth_required": bool(svc.token),
                    "strategy": svc.router.strategy,
                    "index_text": svc.router.evidence_config.index_text,
                    "started_at": svc.started_at,
                })
                return
            self._not_found()

        def do_HEAD(self):
            if request_path(self.path) == "/health":
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            t0 = time.perf_counter()
            status, path, tenant, nbytes = 500, request_path(self.path), "-", 0
            try:
                if not check_auth(self.headers, svc.token):
                    status = 401
                    self._send(401, error_body("unauthorized"))
                    return
                # 先判路由再读体: 未知路径不得创建租户目录, 也不为它读大包
                if path not in ("/add", "/search"):
                    status = 404
                    self._not_found()
                    return
                body, status, reason = read_json_body(self, svc.max_body_bytes)
                if body is None:
                    undrained = getattr(self, "_aml_undrained", False)
                    self._send(status, error_body(reason), close=(status in (400, 408, 413)))
                    if status == 413 and undrained:
                        lingering_close(self)
                    return
                nbytes = getattr(self, "_aml_bytes_read", None)
                if nbytes is None:
                    try:
                        nbytes = int(self.headers.get("Content-Length") or 0)
                    except ValueError:
                        nbytes = 0
                tenant = _tenant_label(body.get("user_id")) if isinstance(body, dict) else "-"
                if path == "/add":
                    status, payload = add_via_http(svc.router, body, self.headers)
                else:
                    status, payload = search_via_http(svc.router, body)
                self._send(status, payload)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True
                return
            except (TimeoutError, OSError) as e:
                # 客户端在读体阶段断开或超时: 记录后关闭连接, 不回写 (对端已不可达)
                svc.logger.info("POST %s aborted: %s", path, type(e).__name__)
                self.close_connection = True
                return
            except Exception:
                svc.logger.exception("POST %s: unhandled error", path)
                status = 500
                try:
                    self._send(500, error_body("internal error"), close=True)
                except OSError:
                    self.close_connection = True
            finally:
                svc.logger.info(
                    "%s %s %s %.1fms in=%s tenant=%s", self.command, path, status,
                    (time.perf_counter() - t0) * 1000.0, nbytes, tenant,
                )

    return Handler


def build_aml_server(vault: Path, host: str = "127.0.0.1", port: int = 8792, token: str | None = None,
                     *, max_body_mb=None, max_tenants=None, strategy: str | None = None, config=None):
    """构建独立 AML HTTP 服务 (不阻塞)。返回 (server, service); server.server_close() 会释放租户路由器。

    strategy / config: 检索策略与证据配置; 缺省时按环境变量 (CV_AML_STRATEGY / CV_AML_EVIDENCE_*)
    解析, 再退回默认 (evidence)。"""
    svc = _AMLService(Path(vault), token or os.environ.get("CV_AML_TOKEN") or "",
                      max_body_mb, max_tenants, strategy=strategy, config=config)
    srv = _AMLHTTPServer((host, port), _make_handler(svc))
    srv.aml_service = svc
    orig_close = srv.server_close

    def _close_with_resources():
        try:
            svc.router.close_all()
        finally:
            orig_close()

    srv.server_close = _close_with_resources
    return srv, svc


def serve_aml(vault: Path, host: str = "127.0.0.1", port: int = 8792, token: str | None = None,
              *, max_body_mb=None, max_tenants=None, strategy: str | None = None, config=None):
    srv, svc = build_aml_server(vault, host, port, token, max_body_mb=max_body_mb,
                                max_tenants=max_tenants, strategy=strategy, config=config)
    prev_sigterm = None
    install_sigterm = (
        hasattr(signal, "SIGTERM")
        and threading.current_thread() is threading.main_thread()
    )
    if install_sigterm:
        def _handle_sigterm(_signum, _frame):
            # 在独立线程调用 shutdown, 避免主线程信号回调内自锁
            threading.Thread(target=srv.shutdown, daemon=True).start()
        prev_sigterm = signal.signal(signal.SIGTERM, _handle_sigterm)
    print(f"AML adapter listening on http://{host}:{srv.server_address[1]} "
          f"(POST /add, POST /search, GET /health) contract={CONTRACT_VERSION} "
          f"auth={'on' if svc.token else 'OFF (smoke only)'} max_body={svc.max_body_bytes // 1048576}MiB "
          f"tenants={svc.router.max_adapters} strategy={svc.router.strategy} "
          f"index_text={svc.router.evidence_config.index_text}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if install_sigterm and prev_sigterm is not None:
            signal.signal(signal.SIGTERM, prev_sigterm)
        srv.server_close()


def _build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Context Vault AML Add/Search 适配器")
    ap.add_argument("--vault", default=os.environ.get("CV_VAULT_DIR") or DEFAULT_VAULT)
    ap.add_argument("--serve", action="store_true", help="启动 HTTP Add/Search 服务")
    ap.add_argument("--host", default=os.environ.get("HOST") or DEFAULT_HOST)
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT") or DEFAULT_PORT))
    ap.add_argument("--token", default=None, help="可选鉴权令牌 (或设 CV_AML_TOKEN)")
    ap.add_argument("--profile", default=None,
                    help="服务配置档 JSON (如 competition/aml/profiles/coding.json): 独立 Vault / 容量 / 模型开关")
    ap.add_argument("--workdir", default=None,
                    help="配置档工作目录 (存放独立 Vault; 默认 <配置档目录>/../work, 或 CV_AML_WORKDIR)")
    ap.add_argument("--max-body-mb", default=None, help="请求体上限 MiB (默认 64; 或 CV_AML_MAX_BODY_MB)")
    ap.add_argument("--max-tenants", default=None, help="租户适配器 LRU 上限 (默认 64; 或 CV_AML_MAX_TENANTS)")
    ap.add_argument("--allow-shared-vault", action="store_true",
                    help="允许 Vault 目录是一个已存在的真实 Vault (默认拒绝, 防止评测数据污染日常 Vault)")
    return ap


def _force_utf8_stdio():
    """在英文 Windows (CP1252) / 中文 Windows (GBK) 等窄字符集控制台下, 避免中文日志与报错崩溃或转义。"""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if stream is None:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass  # 流已被接管 / 已关闭 / 不支持重配置: 保底原样


def main(argv=None):
    _force_utf8_stdio()
    ap = _build_arg_parser()
    args = ap.parse_args(argv)
    if not args.serve:
        ap.print_help()
        return 0
    from aml_profile import resolve_runtime
    try:
        rt = resolve_runtime(args, dict(os.environ))
    except ValueError as e:
        print(f"aml: {e}", file=sys.stderr)
        return 2
    os.environ.update(rt.env_updates)
    for line in rt.report:
        print(f"  {line}", flush=True)
    serve_aml(rt.vault, host=rt.host, port=rt.port, token=rt.token,
              max_body_mb=rt.max_body_mb, max_tenants=rt.max_tenants)
    return 0


if __name__ == "__main__":
    sys.exit(main())
