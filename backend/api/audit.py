"""审计域路由表（深度优化 §10.1 的 wire_audit）。

内容：可信审计视图（报告审计列表 / 详情）与 Agent 运行记录。
纯函数——只依赖传入的 ctx，返回一张路由表。
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException, Query

from backend.api.routing import ANALYSIS, RouteTable
from backend.engine.prompts import DISCLAIMER
from backend.reports.models import ReportError

if TYPE_CHECKING:
    from backend.app import AppContext


def wire_audit(ctx: AppContext) -> RouteTable:
    """装配审计域：不碰全局，只读取传入的依赖并返回路由表。"""
    router = APIRouter()

    @router.get("/api/audit/reports")
    async def audit_reports(limit: int = Query(50, ge=1, le=200)):
        rows = await asyncio.to_thread(ctx.reports.list, limit)
        return {"reports": rows, "count": len(rows),
                "disclaimer": DISCLAIMER}

    @router.get("/api/audit/reports/{report_id}")
    async def audit_report_detail(report_id: str):
        try:
            report = await asyncio.to_thread(ctx.reports.get, report_id)
        except ReportError as e:
            raise HTTPException(status_code=404, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        audit_data = await asyncio.to_thread(ctx.audit.get, report_id)
        return {**audit_data, "report": report,
                "audit": report.get("audit") or {},
                "disclaimer": DISCLAIMER}

    # ---------- M6 Agent 运行记录 ----------

    @router.get("/api/runs")
    async def list_runs(limit: int = Query(50, ge=1, le=200)):
        return {"runs": ctx.run_store.recent(limit),
                "count": ctx.run_store.count(),
                "disclaimer": DISCLAIMER}

    @router.get("/api/runs/{run_id}")
    async def get_run(run_id: str):
        row = ctx.run_store.get(run_id)
        if row is None:
            raise HTTPException(status_code=404, detail=f"运行记录不存在: {run_id}")
        return {"run": row, "disclaimer": DISCLAIMER}

    return RouteTable("audit", router, stage=ANALYSIS)

