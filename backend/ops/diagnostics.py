"""脱敏诊断包（深度优化 §12.3）：版本、能力矩阵、最近失败作业、成本统计。

绝不包含：任何密钥明文/密文、对话正文、工具结果正文、数据集内容。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from backend.capabilities import capability_payload, current_runtime
from backend.config import Settings
from backend.version import APP_VERSION


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def build_diagnostics(settings: Settings, db: Any, *,
                      update_supported: bool = False,
                      include_ledger: bool = True) -> dict:
    """组装诊断包（仅元数据与聚合计数，不含密钥与对话正文）。"""
    failed_jobs: list[dict] = []
    try:
        rows = db.query(
            "SELECT id, mode, state, stop_reason, rounds, tool_calls,"
            " tokens_in, tokens_out, cost_cents, started_at, ended_at"
            " FROM agent_runs WHERE state='failed' OR stop_reason NOT IN ('', 'answer')"
            " ORDER BY rowid DESC LIMIT 10")
        for row in rows:
            failed_jobs.append({
                "run_id": row.get("id"), "mode": row.get("mode"),
                "state": row.get("state"), "stop_reason": row.get("stop_reason"),
                "rounds": row.get("rounds"), "tool_calls": row.get("tool_calls"),
                "tokens_in": row.get("tokens_in"), "tokens_out": row.get("tokens_out"),
                "cost_cents": row.get("cost_cents"),
                "started_at": row.get("started_at"), "ended_at": row.get("ended_at"),
            })
    except Exception:
        failed_jobs = []
    cost: dict[str, Any] = {"today_cents": 0, "total_cents": 0, "calls": 0}
    try:
        row = db.query_one(
            "SELECT COUNT(*) AS calls, COALESCE(SUM(cost_cents), 0) AS total_cents"
            " FROM llm_calls")
        cost["calls"] = int((row or {}).get("calls") or 0)
        cost["total_cents"] = int((row or {}).get("total_cents") or 0)
        row = db.query_one(
            "SELECT COALESCE(SUM(cost_cents), 0) AS today FROM llm_calls"
            " WHERE created_at >= ?", (_now()[:10] + " 00:00:00",))
        cost["today_cents"] = int((row or {}).get("today") or 0)
    except Exception:
        pass
    mcp: dict[str, Any] = {"calls": 0, "errors": 0}
    try:
        row = db.query_one(
            "SELECT COUNT(*) AS calls, COALESCE(SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END), 0)"
            " AS errors FROM mcp_calls")
        mcp["calls"] = int((row or {}).get("calls") or 0)
        mcp["errors"] = int((row or {}).get("errors") or 0)
    except Exception:
        pass
    payload = {
        "kind": "oh-ecofin-diagnostics",
        "created_at": _now(),
        "version": APP_VERSION,
        "platform": {
            "demo_mode": bool(settings.app.demo_mode),
            "database": "sqlite",
            "db_path_redacted": True,
        },
        "capabilities": capability_payload(current_runtime(
            update_supported=update_supported)),
        "recent_failed_jobs": failed_jobs,
        "cost": cost,
        "mcp": mcp,
        "redaction": {
            "secrets": "excluded",
            "conversations": "excluded",
            "note": "诊断包只含版本/能力/计数与失败元数据，不含任何密钥或对话正文。",
        },
    }
    if include_ledger:
        payload["disclaimer"] = "诊断包用于反馈排障；不含密钥与对话内容。"
    return payload
