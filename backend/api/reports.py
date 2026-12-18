"""报告域路由表（深度优化 §10.1 的 wire_reports）。

内容：报告列表 / 组合 / 读取 / 导出（HTML / Word / Excel）/ 重跑。
纯函数——只依赖传入的 ctx，返回一张路由表。
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from backend.api.routing import ANALYSIS, RouteTable
from backend.engine.prompts import DISCLAIMER
from backend.reports.models import ReportAuditError, ReportComposeRequest, ReportError
from backend.reports.service import MEDIA_TYPES

if TYPE_CHECKING:
    from backend.app import AppContext


def wire_reports(ctx: AppContext) -> RouteTable:
    """装配报告域：不碰全局，只读取传入的依赖并返回路由表。"""
    router = APIRouter()

    @router.get("/api/reports")
    async def list_reports(limit: int = Query(50, ge=1, le=200)):
        rows = await asyncio.to_thread(ctx.reports.list, limit)
        return {"reports": rows, "count": len(rows), "disclaimer": DISCLAIMER}

    @router.post("/api/reports")
    async def compose_report(req: ReportComposeRequest):
        try:
            result = await asyncio.to_thread(ctx.reports.compose, req)
        except ReportAuditError as e:
            raise HTTPException(status_code=400, detail={
                "code": e.code, "message": str(e), "hint": e.hint,
                "report_id": e.report_id, "audit": e.audit}) from e
        except ReportError as e:
            status = 500 if e.code == "render_error" else 400
            raise HTTPException(status_code=status, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        return {**result, "disclaimer": DISCLAIMER}

    @router.get("/api/reports/{report_id}")
    async def get_report(report_id: str):
        try:
            result = await asyncio.to_thread(ctx.reports.get, report_id)
        except ReportError as e:
            raise HTTPException(status_code=404, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        return {**result, "disclaimer": DISCLAIMER}

    @router.get("/api/reports/{report_id}/export/{fmt}")
    async def export_report(report_id: str,
                            fmt: Literal["html", "docx", "xlsx"]):
        try:
            path, filename = await asyncio.to_thread(
                ctx.reports.export_path, report_id, fmt)
        except ReportError as e:
            raise HTTPException(status_code=404, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        return FileResponse(path, filename=filename,
                            media_type=MEDIA_TYPES[fmt])

    @router.post("/api/reports/{report_id}/rerun")
    async def rerun_report(report_id: str):
        try:
            result = await asyncio.to_thread(ctx.reports.rerun, report_id)
        except ReportError as e:
            raise HTTPException(status_code=400, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        return {**result, "disclaimer": DISCLAIMER}

    return RouteTable("reports", router, stage=ANALYSIS)

