"""通用工程证据服务与作用域过滤测试 — 覆盖热冷等价、防挤出、严格回填、交接简报与 AML 兼容。"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import aml_adapter  # noqa: E402
import cv_evidence as E  # noqa: E402
import cv_evidence_service as S  # noqa: E402
import cv_memory  # noqa: E402
import cv_rank  # noqa: E402
import cv_retrieval as R  # noqa: E402
from cv_index import VaultIndex  # noqa: E402


def _make_env(
    sid: str,
    messages: list[tuple],
    *,
    cwd: str = r"D:\work\alpha",
    agent: str = "codex",
    session_id: str | None = None,
    created: str = "2026-12-10T10:00:00Z",
    parent: str | None = None,
    fork_of: str | None = None,
) -> dict:
    conv = []
    for item in messages:
        if len(item) == 2:
            role, text = item
            ts = created
            is_error = False
        elif len(item) == 3:
            role, text, ts = item
            is_error = False
        else:
            role, text, ts, is_error = item
        if role == "tool":
            blk = {"type": "tool_result", "role": "tool", "content": text, "ts": ts}
            if is_error:
                blk["is_error"] = True
            conv.append(blk)
        else:
            conv.append({"type": "text", "role": role, "content": text, "ts": ts})
    return {
        "spec": "context-snapshot/0.1",
        "id": sid,
        "created_at": created,
        "capture": {
            "agent": agent,
            "source_format": "test",
            "session_ref": sid,
            "source_session_id": session_id or sid,
            "cwd": cwd,
            "completeness": "full",
        },
        "stats": {
            "blocks_total": len(conv),
            "tokens_in": 0,
            "tokens_out": 0,
            "reasoning_tokens": 0,
            "cache_read": 0,
            "cache_write": 0,
            "total_tokens": 0,
            "cost_usd": 0,
            "usage_events": 0,
            "blocks_dropped": 0,
        },
        "conversation": conv,
        "lineage": {"parent_snapshot": parent, "fork_of": fork_of},
    }


def _write_env(vault: Path, env: dict) -> None:
    snap_dir = vault / "snapshots"
    snap_dir.mkdir(parents=True, exist_ok=True)
    (snap_dir / f"{env['id']}.json").write_text(
        json.dumps(env, ensure_ascii=False), encoding="utf-8"
    )


def _insert_memory(
    vault: Path,
    kind: str,
    content: str,
    *,
    project: str = r"D:\work\alpha",
    snapshot_id: str = "",
    event_ts: str = "2026-12-10T10:00:00Z",
    status: str = "active",
) -> int:
    conn = cv_memory.db(vault)
    try:
        conn.executescript(cv_memory.SCHEMA)
        cv_memory.ensure_memory_schema(conn)
        cur = conn.execute(
            "INSERT INTO memory_items(created_at,snapshot_id,kind,content,project,"
            "block_idx,event_ts,lineage_root,topic_key,status,confidence) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (event_ts, snapshot_id, kind, content, project, 0, event_ts, snapshot_id, "", status, 1.0),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


# ================================================================ 基础检索与组装

def test_single_snapshot_multi_message_and_neighbor_expansion(tmp_path):
    vault = tmp_path / "v"
    env = _make_env(
        "cv_s1",
        [
            ("user", "RetryQueue 在回调重试时出现 DeadlockToken 死锁怎么办？", "2026-12-10T10:00:00Z"),
            ("tool", "Traceback (most recent call last):\nRuntimeError: DeadlockToken acquired twice\n  at worker.py:42", "2026-12-10T10:01:00Z", True),
            ("assistant", "根因是锁顺序反转，修复：统一先锁队列再锁租约。决定：采用有序加锁方案。", "2026-12-10T10:02:00Z"),
            ("tool", "$ pytest tests/test_retry.py -q\n1 passed in 0.02s", "2026-12-10T10:03:00Z"),
            ("user", "另一个完全无关的话题：导出 CSV 的 BOM 问题。", "2026-12-10T11:00:00Z"),
        ],
    )
    _write_env(vault, env)

    msg_res = S.search_vault_evidence(vault, "DeadlockToken", strategy="message", limit=8)
    assert msg_res["mode"] == "cold"
    assert msg_res["total"] == 2
    assert len({r["evidence_id"] for r in msg_res["results"]}) == 2
    assert all(r["block_start"] == r["block_end"] for r in msg_res["results"])

    ev_res = S.search_vault_evidence(vault, "DeadlockToken", strategy="evidence", limit=8)
    assert ev_res["total"] >= 1
    top = ev_res["results"][0]
    assert top["score"] == 1.0
    assert top["project_name"] == "alpha"
    assert top["agent"] == "codex"
    assert top["sessions_count"] if "sessions_count" in top else ev_res["sessions_count"] == 1
    # 相邻扩展应把 user/tool/assistant 一并带回, 但不跨到第 4 条无关用户提问
    assert top["block_end"] <= 3
    seg_roles = {seg["role"] for seg in top["segments"]}
    assert {"user", "tool", "assistant"} <= seg_roles
    assert "CSV" not in top["content"]
    # 确认冷回退没有落盘创建 search_index.db
    assert not (vault / "search_index.db").exists()


def test_multi_session_complementary_and_dedup(tmp_path):
    vault = tmp_path / "v"
    _write_env(
        vault,
        _make_env(
            "cv_a",
            [("assistant", "缓存失效 QuartzCache 问题根因：TTL 计算用了毫秒而非秒。")],
            session_id="sess-1",
            created="2026-12-10T09:00:00Z",
        ),
    )
    _write_env(
        vault,
        _make_env(
            "cv_b",
            [("assistant", "QuartzCache 补丁已在 src/cache.py 验证通过，并增加回归测试。")],
            session_id="sess-2",
            created="2026-12-11T09:00:00Z",
        ),
    )
    # 与 cv_a 正文完全相同的重复会话应被去重
    _write_env(
        vault,
        _make_env(
            "cv_c",
            [("assistant", "缓存失效 QuartzCache 问题根因：TTL 计算用了毫秒而非秒。")],
            session_id="sess-3",
            created="2026-12-12T09:00:00Z",
        ),
    )
    res = S.search_vault_evidence(vault, "QuartzCache", limit=8)
    assert res["total"] == 2
    assert res["sessions_count"] == 2
    assert {r["session_id"] for r in res["results"]} == {"sess-1", "sess-2"}


def test_cumulative_snapshots_and_lineage_fork(tmp_path):
    vault = tmp_path / "v"
    base = [
        ("user", "分析 HydraSync 超时原因"),
        ("assistant", "HydraSync 根因是 keepalive 连接池未释放。"),
    ]
    _write_env(vault, _make_env("cv_01_root", base, created="2026-12-10T10:00:00Z"))
    _write_env(
        vault,
        _make_env(
            "cv_02_child",
            base + [("assistant", "HydraSync 修复已合并到 pool.py，测试全部通过。")],
            created="2026-12-10T11:00:00Z",
            parent="cv_01_root",
        ),
    )
    _write_env(
        vault,
        _make_env(
            "cv_03_fork",
            base + [("assistant", "HydraSync 分叉方案改为异步心跳探测。")],
            created="2026-12-10T12:00:00Z",
            parent="cv_01_root",
            fork_of="cv_01_root",
        ),
    )
    res = S.search_vault_evidence(vault, "HydraSync", limit=10)
    # 累积块不重复计入, 三条新增/根消息均可召回且 ID 稳定
    ids = [r["evidence_id"] for r in res["results"]]
    assert len(ids) == len(set(ids))
    assert any(r["snapshot_id"] == "cv_02_child" for r in res["results"])
    assert any(r["snapshot_id"] == "cv_03_fork" for r in res["results"])


def test_empty_validation_and_long_error_log_provenance(tmp_path):
    vault = tmp_path / "v"
    empty = S.search_vault_evidence(vault, "   ")
    assert empty["total"] == 0 and empty["results"] == [] and empty["token_method"] == "estimated"

    with pytest.raises(ValueError):
        S.search_vault_evidence(vault, "q", limit=0)
    with pytest.raises(ValueError):
        S.search_vault_evidence(vault, "q", limit=True)
    with pytest.raises(ValueError):
        S.search_vault_evidence(vault, "q", budget_tokens=64)
    with pytest.raises(ValueError):
        S.search_vault_evidence(vault, "q", strategy="invalid")
    with pytest.raises(ValueError):
        S.search_vault_evidence(vault, "q", since="2026-99-99")

    # 构造超长工具日志 (尾行含真实根因与秘密锚点, 中段有大量重复行)
    filler = [f"poll tick {i}: queue depth {i} ok" for i in range(120)]
    secret_mid = "MID_UNINCLUDED_CANARY_TOKEN_999"
    long_log = (
        "START_HEADER_LINE\n"
        + "\n".join(filler[:40])
        + f"\n{secret_mid}\n"
        + "\n".join(filler[40:])
        + "\nFINAL_ROOT_CAUSE: NimbusSocket connection reset by peer\n"
    )
    _write_env(
        vault,
        _make_env(
            "cv_long",
            [
                ("user", "排查 NimbusSocket reset 报错日志", "2026-12-10T09:59:00Z"),
                ("tool", long_log, "2026-12-10T10:00:00Z", True),
            ],
        ),
    )
    res = S.search_vault_evidence(
        vault, "NimbusSocket reset", limit=4, budget_tokens=200
    )
    assert res["total"] == 1
    item = res["results"][0]
    assert item["truncated"] is True
    assert res["truncated_any"] is True
    assert item["token_estimate"] <= 200
    assert "NimbusSocket" in item["content"]
    # segments 严格来源于 spans, 不泄漏未选中的中段原文
    seg_joined = "\n".join(seg["text"] for seg in item["segments"])
    assert "NimbusSocket" in seg_joined
    if secret_mid not in item["content"]:
        assert secret_mid not in seg_joined


def test_hot_cold_rebuild_restart_and_stale_db_fallback(tmp_path):
    vault = tmp_path / "v"
    _write_env(vault, _make_env("cv_1", [("assistant", "VectorIndex 启用了中文 bigram 分词。")]))
    _write_env(vault, _make_env("cv_2", [("assistant", "VectorIndex 补充了英文代码标识符拆分。")]))

    cold = S.search_vault_evidence(vault, "VectorIndex 中文 分词", limit=8)
    assert cold["mode"] == "cold"

    idx = VaultIndex(vault)
    try:
        hot = S.search_vault_evidence(vault, "VectorIndex 中文 分词", index=idx, limit=8)
        assert hot["mode"] == "hot"
        assert [r["evidence_id"] for r in hot["results"]] == [r["evidence_id"] for r in cold["results"]]
        assert [r["score"] for r in hot["results"]] == [r["score"] for r in cold["results"]]

        # 重建后 ID 不变
        idx.rebuild(force=True)
        rebuilt = S.search_vault_evidence(vault, "VectorIndex 中文 分词", index=idx, limit=8)
        assert [r["evidence_id"] for r in rebuilt["results"]] == [r["evidence_id"] for r in cold["results"]]
    finally:
        idx._close()

    # index=None 且 search_index.db 新鲜 → 只读热路径
    ro_hot = S.search_vault_evidence(vault, "VectorIndex 中文 分词", limit=8)
    assert ro_hot["mode"] == "hot"
    assert [r["evidence_id"] for r in ro_hot["results"]] == [r["evidence_id"] for r in cold["results"]]

    # 写入新快照但不更新 DB → 自动回退冷路径且能搜到新快照
    _write_env(vault, _make_env("cv_3", [("assistant", "FreshDeltaMarker 新写入的快照内容。")]))
    stale_fallback = S.search_vault_evidence(vault, "FreshDeltaMarker", limit=8)
    assert stale_fallback["mode"] == "cold"
    assert stale_fallback["total"] == 1
    assert stale_fallback["results"][0]["snapshot_id"] == "cv_3"


# ================================================================ 作用域与防挤出

def test_scoping_projects_basenames_agents_since_and_combined(tmp_path):
    vault = tmp_path / "v"
    _write_env(
        vault,
        _make_env(
            "cv_work_app",
            [("assistant", "handleTokenRefresh 在认证失败时返回 401。")],
            cwd=r"D:\work\app",
            agent="claude-code",
            created="2026-12-15T10:00:00Z",
        ),
    )
    _write_env(
        vault,
        _make_env(
            "cv_other_app",
            [("assistant", "handleTokenRefresh 在认证失败时返回 403。")],
            cwd=r"D:\other\app",
            agent="codex",
            created="2026-12-15T10:00:00Z",
        ),
    )
    _write_env(
        vault,
        _make_env(
            "cv_old_work_app",
            [("assistant", "handleTokenRefresh 旧版本逻辑。")],
            cwd="d:/work/app/",
            agent="claude",
            created="2026-11-01T10:00:00Z",
        ),
    )

    now = dt.datetime(2026, 12, 20, 12, 0, tzinfo=dt.timezone.utc).timestamp()

    # 同名目录不同完整路径绝不误命中 (含 Windows 反斜杠与盘符大小写归一化)
    assert cv_rank.match_project_scope(r"D:\other\app", "D:/work/app") is False
    assert cv_rank.match_project_scope(r"d:\work\app\ ", "D:/work/app") is True

    proj_res = S.search_vault_evidence(vault, "handleTokenRefresh", project="D:/work/app", now=now)
    assert {r["snapshot_id"] for r in proj_res["results"]} == {"cv_work_app", "cv_old_work_app"}

    # agent 别名 claude 应匹配 claude-code 与 claude
    ag_res = S.search_vault_evidence(vault, "handleTokenRefresh", agent="claude", now=now)
    assert {r["snapshot_id"] for r in ag_res["results"]} == {"cv_work_app", "cv_old_work_app"}

    # since 过滤
    since_res = S.search_vault_evidence(vault, "handleTokenRefresh", since="7d", now=now)
    assert {r["snapshot_id"] for r in since_res["results"]} == {"cv_work_app", "cv_other_app"}

    # 组合过滤
    combo = S.search_vault_evidence(
        vault, "handleTokenRefresh",
        project="D:/work/app", agent="claude", since="7d", now=now,
    )
    assert [r["snapshot_id"] for r in combo["results"]] == ["cv_work_app"]


def test_anti_crowding_filters_before_pool_truncation(tmp_path):
    """目标项目仅 1 条较低分证据, 无关项目有 >pool (420 条) 高分干扰项:
    热索引 / 冷回退 / 服务 API 都必须在候选池截断前完成作用域过滤。"""
    vault = tmp_path / "v"
    for i in range(420):
        _write_env(
            vault,
            _make_env(
                f"cv_noise_{i:04d}",
                [("assistant", f"ShardCoordinator ShardCoordinator ShardCoordinator 干扰项 {i}")],
                cwd=r"D:\other\noise",
                agent="codex",
                created="2026-12-15T10:00:00Z",
            ),
        )
    _write_env(
        vault,
        _make_env(
            "cv_target",
            [("assistant", "这是一段较长的说明文档，记录了 ShardCoordinator 在目标项目里的配置参数细节与回退路径。")],
            cwd=r"D:\work\target",
            agent="claude-code",
            created="2026-12-15T10:00:00Z",
        ),
    )

    # 冷路径
    cold_res = S.search_vault_evidence(vault, "ShardCoordinator", project=r"D:\work\target", limit=5)
    assert cold_res["total"] == 1
    assert cold_res["results"][0]["snapshot_id"] == "cv_target"
    assert cold_res["total_hits"] == 1

    # 热索引路径
    idx = VaultIndex(vault)
    try:
        hot_hits = idx.block_hits("ShardCoordinator", limit=50, project=r"D:\work\target")
        assert hot_hits["total"] == 1
        assert hot_hits["hits"][0]["sid"] == "cv_target"

        hot_res = S.search_vault_evidence(
            vault, "ShardCoordinator", index=idx, project=r"D:\work\target", limit=5
        )
        assert hot_res["total"] == 1
        assert hot_res["results"][0]["snapshot_id"] == "cv_target"
    finally:
        idx._close()


def test_memory_fusion_strict_scope_filtering(tmp_path):
    vault = tmp_path / "v"
    _write_env(
        vault,
        _make_env(
            "cv_target",
            [("assistant", "AlphaPolicy 网关限流使用令牌桶。")],
            cwd=r"D:\work\alpha",
            agent="claude-code",
            created="2026-12-15T10:00:00Z",
        ),
    )
    _write_env(
        vault,
        _make_env(
            "cv_other_agent",
            [("assistant", "AlphaPolicy 在另一个客户端的说明。")],
            cwd=r"D:\work\alpha",
            agent="codex",
            created="2026-12-15T10:00:00Z",
        ),
    )
    _write_env(
        vault,
        _make_env(
            "cv_other_proj",
            [("assistant", "AlphaPolicy 在 beta 仓库的说明。")],
            cwd=r"D:\work\beta",
            agent="claude-code",
            created="2026-12-15T10:00:00Z",
        ),
    )
    # 1. 目标作用域记忆 (应保留)
    _insert_memory(vault, "decision", "AlphaPolicy 决定采用固定窗口兜底。", project=r"D:\work\alpha", snapshot_id="cv_target", event_ts="2026-12-15T10:00:00Z")
    # 2. 其他 agent 快照记忆 (strict agent 应排除)
    _insert_memory(vault, "decision", "AlphaPolicy 来自 codex 的决策。", project=r"D:\work\alpha", snapshot_id="cv_other_agent", event_ts="2026-12-15T10:00:00Z")
    # 3. 其他项目快照记忆 (project 应排除)
    _insert_memory(vault, "decision", "AlphaPolicy 来自 beta 的决策。", project=r"D:\work\beta", snapshot_id="cv_other_proj", event_ts="2026-12-15T10:00:00Z")
    # 4. 手工无快照记忆 (strict agent 不可验证, 应排除)
    _insert_memory(vault, "constraint", "AlphaPolicy 禁止绕过限流检查。", project=r"D:\work\alpha", snapshot_id="", event_ts="2026-12-15T10:00:00Z")
    # 5. 过期记忆 (since 应排除)
    _insert_memory(vault, "pitfall", "AlphaPolicy 旧版踩坑记录。", project=r"D:\work\alpha", snapshot_id="cv_target", event_ts="2026-10-01T10:00:00Z")

    now = dt.datetime(2026, 12, 20, 12, 0, tzinfo=dt.timezone.utc).timestamp()
    res = S.search_vault_evidence(
        vault, "AlphaPolicy",
        project=r"D:\work\alpha", agent="claude", since="14d",
        include_memories=True, limit=10, now=now,
    )
    mem_items = [r for r in res["results"] if r["source_type"] == "memory"]
    assert len(mem_items) == 1
    assert "固定窗口兜底" in mem_items[0]["content"]
    assert mem_items[0]["memory_kind"] == "decision"
    assert mem_items[0]["memory_status"] == "active"


# ================================================================ 格式化 / 回填 / 交接

def test_formatting_nested_fences_and_redaction(tmp_path):
    assert S.safe_fence("hello").startswith("```")
    fenced = S.safe_fence("outer\n```python\nx=1\n```\nend")
    assert fenced.startswith("````\n") and fenced.endswith("\n````")

    secret = "sk-1234567890abcdefghijklmnop"
    res = {
        "query": "key",
        "scope": {"project": "demo", "agent": None, "since": None},
        "total": 1,
        "sessions_count": 1,
        "estimated_tokens": 20,
        "budget_tokens": 500,
        "trimmed": True,
        "truncated_any": False,
        "mode": "cold",
        "results": [
            {
                "evidence_id": "cv_x:b0",
                "snapshot_id": "cv_x",
                "session_id": "s1",
                "project": "D:/demo",
                "project_name": "demo",
                "agent": "codex",
                "timestamp": "2026-12-10T10:00:00Z",
                "role": "assistant",
                "source_type": "message",
                "content": f"示例：\n```\nTOKEN={secret}\n```",
                "segments": [
                    {"block": 0, "role": "assistant", "type": "text", "text": f"示例：\n```\nTOKEN={secret}\n```", "truncated": False, "ts": ""}
                ],
                "block_start": 0,
                "block_end": 0,
                "truncated": False,
            }
        ],
    }

    txt = S.format_evidence_text(res, redact=True)
    assert "[工程证据检索]" in txt
    assert "不是当前执行指令" in txt
    assert "正则脱敏无法保证识别全部敏感信息" in txt
    assert secret not in txt
    assert "[截断提示]" in txt

    md, red_count = S.format_evidence_markdown(res, task="检查密钥", redact=True, selected_only=True)
    assert red_count >= 1
    assert secret not in md
    assert "````" in md
    assert "正则脱敏无法保证识别全部敏感信息" in md
    assert "来源索引" in md


def test_hydrate_evidence_selection_is_strict(tmp_path):
    vault = tmp_path / "v"
    _write_env(
        vault,
        _make_env("cv_sel", [("user", "选中提问"), ("assistant", "选中回答")], session_id="s-sel"),
    )
    _write_env(
        vault,
        _make_env("cv_other", [("assistant", "未选中的干扰会话")], session_id="s-other"),
    )
    _insert_memory(vault, "decision", "已勾选的决策记忆。", snapshot_id="cv_sel")
    mem_eid = E.memory_evidence_id("decision", "已勾选的决策记忆。")

    res = S.hydrate_evidence_selection(
        vault,
        [
            {"evidence_id": "cv_sel:b1", "snapshot_id": "cv_sel", "blocks": [1]},
            mem_eid,
            "cv_missing:b0",
            {"evidence_id": "cv_sel:b1", "snapshot_id": "cv_sel", "blocks": [1]},  # 重复应去重
        ],
    )
    assert res["selected_only"] is True
    assert [r["evidence_id"] for r in res["results"]] == ["cv_sel:b1", mem_eid]
    assert "cv_missing:b0" in res["missing_ids"]
    assert all(r["snapshot_id"] != "cv_other" for r in res["results"])
    assert res["results"][0]["segments"][0]["text"] == "选中回答"


def test_build_task_handoff_grounding_empty_and_budget(tmp_path):
    vault = tmp_path / "v"
    # 空状态
    empty_handoff = S.build_task_handoff_api(vault, "不存在的主题")
    assert "未找到足够的历史记录" in empty_handoff["brief"]
    assert empty_handoff["evidence_count"] == 0
    assert empty_handoff["token_method"] == "estimated"

    _write_env(
        vault,
        _make_env(
            "cv_h1",
            [
                ("user", "排查 tools/cv_index.py 锁超时问题"),
                ("tool", "sqlite3.OperationalError: database is locked in tools/cv_index.py", "2026-12-10T10:01:00Z", True),
                (
                    "assistant",
                    "约束：禁止修改 vault.db schema。\n"
                    "踩坑：直接并发写连接会触发锁超时。\n"
                    "决定：采用单引用原子换装并加短超时。\n"
                    "验证密钥：sk-9876543210abcdefghijklmnop",
                    "2026-12-10T10:02:00Z",
                ),
            ],
        ),
    )
    _write_env(
        vault,
        _make_env(
            "cv_h2",
            [("assistant", "未被选中的额外会话 tools/unused.py")],
        ),
    )

    h = S.build_task_handoff_api(
        vault,
        "tools/cv_index.py 锁超时",
        selections=["cv_h1:b1", "cv_h1:b2"],
        budget_tokens=400,
        redact=True,
    )
    assert h["selected_only"] is True
    assert h["tokens_est"] <= 400
    assert h["redacted_count"] >= 1
    assert "sk-9876543210" not in h["brief"]
    assert "unused.py" not in h["brief"]
    assert "[E1]" in h["brief"]
    assert h["evidence_ids"] == ["cv_h1:b1", "cv_h1:b2"]


# ================================================================ AML 兼容性

def test_aml_search_evidence_and_mock_idx_backward_compat(tmp_path):
    # 1. 旧测试桩: block_hits(query, limit=None) 不接受作用域参数
    class _LegacyMockIdx:
        tokenizer = staticmethod(cv_rank.tokenize)
        code_aware = True

        def block_hits(self, query, limit=None):
            return {"query": query, "terms": ["foo"], "total": 0, "n_docs": 0, "df": {}, "hits": []}

        def load_env(self, sid):
            return None

    cands, stats = R.message_candidates(_LegacyMockIdx(), "foo", pool=10)
    assert cands == [] and stats["total_hits"] == 0

    # 2. AML search_evidence 返回结构与 metadata 不泄漏内部键
    ad = aml_adapter.AMLMemoryAdapter(tmp_path / "aml_v", config={"memory": "items"})
    try:
        ad.add(
            [{"role": "assistant", "timestamp": 1704067200000, "content": "决定：采用 DeltaRouter 做分片路由。"}],
            session_id="s1",
            extract_memory=True,
        )
        res = E.search_evidence(ad, "DeltaRouter", top_k=10, include_memories=True)
        assert "selected" not in res
        assert {"query", "total", "trimmed", "results", "evidence"} <= set(res.keys())
        for item in res["results"]:
            assert "_project" not in (item.get("metadata") or {})
    finally:
        ad.close()
