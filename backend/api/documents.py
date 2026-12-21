"""文档域路由表（深度优化方案 §5 / §11 的 wire_documents）。

内容：文档入库（上传 / 粘贴 / 分享三种来源，同一套不可变快照口径）、列表、详情与按页读取。
纯函数——只依赖传入的 ctx / settings，返回一张路由表。
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from backend.api.routing import ANALYSIS, RouteTable
from backend.config import Settings
from backend.datasets.documents import document_summary
from backend.datasets.models import (
    DatasetError,
    DatasetLimitError,
    DatasetNotFoundError,
)
from backend.engine.prompts import DISCLAIMER

if TYPE_CHECKING:
    from backend.app import AppContext


class DocumentTextRequest(BaseModel):
    """粘贴 / 分享进来的文本：name 只用于展示与分页单位判定。"""

    text: str = Field(..., min_length=1, max_length=2_000_000)
    name: str = Field("paste", max_length=200)
    source: Literal["paste", "share"] = "paste"


def _http_error(e: Exception, status: int) -> HTTPException:
    """统一三段式 code/message/hint（hint 不丢弃）。"""
    return HTTPException(status_code=status, detail={
        "code": getattr(e, "code", "document_error"),
        "message": str(e),
        "hint": getattr(e, "hint", None)})


def wire_documents(ctx: AppContext, settings: Settings) -> RouteTable:
    """装配文档域：不碰全局，只读取传入的依赖并返回路由表。"""
    router = APIRouter()

    @router.get("/api/documents")
    async def document_list(limit: int = Query(50, ge=1, le=200)):
        rows = await asyncio.to_thread(ctx.documents.list, limit)
        return {"documents": [document_summary(row) for row in rows],
                "count": len(rows), "disclaimer": DISCLAIMER}

    @router.post("/api/documents")
    async def document_upload(file: UploadFile = File(...)):
        """上传 PDF/TXT/MD/HTML；无文本层的扫描件直接拒绝（不做 OCR）。"""
        try:
            result = await asyncio.to_thread(
                ctx.documents.import_upload, file.file,
                file.filename or "document.txt", "upload")
        except DatasetLimitError as e:
            raise _http_error(e, 413) from e
        except DatasetError as e:
            raise _http_error(e, 400) from e
        finally:
            await file.close()
        return {**document_summary(result), "created": result.get("created", False),
                "idempotent": result.get("idempotent", False), "disclaimer": DISCLAIMER}

    @router.post("/api/documents/text")
    async def document_paste(req: DocumentTextRequest):
        """粘贴 / 分享文本入库：与上传走同一套不可变快照 + manifest + sha。"""
        try:
            result = await asyncio.to_thread(
                ctx.documents.import_text, req.text, req.name, req.source)
        except DatasetLimitError as e:
            raise _http_error(e, 413) from e
        except DatasetError as e:
            raise _http_error(e, 400) from e
        return {**document_summary(result), "created": result.get("created", False),
                "idempotent": result.get("idempotent", False), "disclaimer": DISCLAIMER}

    @router.get("/api/documents/{doc_id}")
    async def document_detail(doc_id: str):
        payload = await asyncio.to_thread(ctx.documents.get, doc_id)
        if payload is None:
            raise HTTPException(status_code=404, detail={
                "code": "document_not_found", "message": f"文档不存在: {doc_id}",
                "hint": "先在「数据 → 文档」导入，或用 /api/documents 查看已有文档"})
        return {"document": document_summary(payload),
                "manifest": payload.get("manifest") or {},
                "disclaimer": DISCLAIMER}

    @router.get("/api/documents/{doc_id}/pages")
    async def document_pages(doc_id: str):
        """按页返回原文：抽取块的 quote 定位与「查看原文」都读这里。"""
        try:
            pages = await asyncio.to_thread(ctx.documents.pages, doc_id)
        except DatasetNotFoundError as e:
            raise _http_error(e, 404) from e
        except DatasetError as e:
            raise _http_error(e, 400) from e
        return {"doc_id": doc_id, "pages": pages, "count": len(pages),
                "disclaimer": DISCLAIMER}

    return RouteTable("documents", router, stage=ANALYSIS)
