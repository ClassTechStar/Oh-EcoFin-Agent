"""报告域路由表（深度优化 §10.1 的 wire_reports）。

内容：报告列表 / 组合 / 读取 / 导出（HTML / Word / Excel）/ 重跑。
纯函数——只依赖传入的 ctx，返回一张路由表。
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.api.routing import ANALYSIS, RouteTable
from backend.engine.prompts import DISCLAIMER
from backend.reports.drafts import DraftConflictError, ReportDraftStore
from backend.reports.models import ReportAuditError, ReportComposeRequest, ReportError
from backend.reports.service import MEDIA_TYPES, _sha256_file


class ReportDraftRequest(BaseModel):
    title: str = Field("数据分析报告", max_length=200)
    subtitle: str = Field("", max_length=400)
    blocks: list[dict] = Field(default_factory=list, max_length=100)
    expected_revision: int | None = Field(None, ge=0)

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
                            fmt: Literal["html", "docx", "xlsx", "pptx"]):
        try:
            path, filename = await asyncio.to_thread(
                ctx.reports.export_path, report_id, fmt)
        except ReportError as e:
            status = 404 if e.code in ("report_not_found", "export_not_found") else 400
            raise HTTPException(status_code=status, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        sha256 = await asyncio.to_thread(_sha256_file, path)
        return FileResponse(path, filename=filename,
                            media_type=MEDIA_TYPES[fmt],
                            headers={"X-Report-Sha256": sha256, "X-Report-Format": fmt})

    @router.post("/api/reports/{report_id}/rerun")
    async def rerun_report(report_id: str):
        try:
            result = await asyncio.to_thread(ctx.reports.rerun, report_id)
        except ReportError as e:
            raise HTTPException(status_code=400, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        return {**result, "disclaimer": DISCLAIMER}

    # ---------- 报告草稿（S4-T03）：后端草稿表 + revision 乐观锁 ----------

    @router.get("/api/report-drafts/{draft_id}")
    async def get_report_draft(draft_id: str):
        store = ReportDraftStore(ctx.db)
        draft = await asyncio.to_thread(store.get, draft_id)
        if draft is None:
            return {"draft_id": draft_id, "title": "", "subtitle": "",
                    "blocks": [], "revision": 0, "updated_at": "",
                    "disclaimer": DISCLAIMER}
        return {**draft, "disclaimer": DISCLAIMER}

    @router.put("/api/report-drafts/{draft_id}")
    async def save_report_draft(draft_id: str, req: ReportDraftRequest):
        store = ReportDraftStore(ctx.db)
        try:
            draft = await asyncio.to_thread(
                store.save, draft_id, title=req.title, subtitle=req.subtitle,
                blocks=req.blocks, expected_revision=req.expected_revision)
        except DraftConflictError as e:
            raise HTTPException(status_code=409, detail={
                "code": "revision_conflict", "message": str(e),
                "current_revision": e.current_revision,
                "expected_revision": e.expected_revision}) from e
        return {**draft, "disclaimer": DISCLAIMER}

    return RouteTable("reports", router, stage=ANALYSIS)

