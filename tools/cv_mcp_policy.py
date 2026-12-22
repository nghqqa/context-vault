"""本地 MCP 权限策略 (默认禁用新增写入, 可按项目 ID 限制可访问范围)。"""
from __future__ import annotations

from pathlib import Path

from cv_continuity_db import (
    ContinuityError,
    PolicyDeniedError,
    has_continuity_tables,
    json_dumps,
    json_loads,
    open_ro,
    open_rw,
    utc_now_iso,
)

MCP_WRITE_MODES = ("disabled", "tasks_only")
_KEY_MODE = "mcp_write_mode"
_KEY_ALLOWED = "mcp_allowed_projects"


def get_mcp_policy(vault: Path) -> dict:
    """读取本地 MCP 权限策略 (默认只读: write_mode='disabled', allowed_projects=[])。"""
    conn = open_ro(vault)
    if conn is None:
        return {"write_mode": "disabled", "allowed_projects": [], "persisted": False}
    try:
        if not has_continuity_tables(conn):
            return {"write_mode": "disabled", "allowed_projects": [], "persisted": False}
        rows = {
            r["key"]: r["value"]
            for r in conn.execute(
                "SELECT key, value FROM continuity_settings WHERE key IN (?, ?)",
                (_KEY_MODE, _KEY_ALLOWED),
            ).fetchall()
        }
    finally:
        conn.close()
    mode = str(rows.get(_KEY_MODE) or "disabled").strip().lower()
    if mode not in MCP_WRITE_MODES:
        mode = "disabled"
    raw_allowed = json_loads(rows.get(_KEY_ALLOWED), [])
    allowed = [str(x).strip() for x in raw_allowed if isinstance(x, str) and str(x).strip()] if isinstance(raw_allowed, list) else []
    return {
        "write_mode": mode,
        "allowed_projects": sorted(set(allowed)),
        "persisted": bool(rows),
    }


def set_mcp_policy(
    vault: Path,
    *,
    write_mode: str | None = None,
    allowed_projects: list[str] | None = None,
) -> dict:
    """显式更新本地 MCP 权限策略 (仅用户本地 CLI/Console 调用，不对 MCP 工具开放)。"""
    cur = get_mcp_policy(vault)
    mode = cur["write_mode"] if write_mode is None else str(write_mode).strip().lower()
    if mode not in MCP_WRITE_MODES:
        raise ContinuityError(f"无效 MCP 写入策略: {write_mode} (可选: {', '.join(MCP_WRITE_MODES)})")
    allowed = cur["allowed_projects"]
    if allowed_projects is not None:
        if not isinstance(allowed_projects, list):
            raise ContinuityError("allowed_projects 必须为项目 ID 数组")
        allowed = sorted({str(x).strip() for x in allowed_projects if str(x).strip()})
    ts = utc_now_iso()
    conn = open_rw(vault)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO continuity_settings(key, value, updated_at) VALUES(?,?,?)",
            (_KEY_MODE, mode, ts),
        )
        conn.execute(
            "INSERT OR REPLACE INTO continuity_settings(key, value, updated_at) VALUES(?,?,?)",
            (_KEY_ALLOWED, json_dumps(allowed), ts),
        )
        conn.commit()
    finally:
        conn.close()
    return {"write_mode": mode, "allowed_projects": allowed, "persisted": True, "updated_at": ts}


def assert_mcp_project_allowed(vault: Path, project_id: str) -> None:
    policy = get_mcp_policy(vault)
    allowed = policy["allowed_projects"]
    if allowed and project_id not in allowed:
        raise PolicyDeniedError(
            f"当前本地 MCP 权限策略限制了可访问项目范围，未授权访问项目 {project_id}"
        )


def assert_mcp_task_write_allowed(vault: Path, project_id: str | None = None) -> None:
    policy = get_mcp_policy(vault)
    if policy["write_mode"] != "tasks_only":
        raise PolicyDeniedError(
            "MCP 新增任务写入默认已禁用。如需允许 AI 创建或更新待办，请运行 "
            "`cv mcp-policy set --mode tasks_only` 或在控制台「设置与运维」中显式开启。"
        )
    if project_id:
        assert_mcp_project_allowed(vault, project_id)
