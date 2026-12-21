"""抽取域路由表（深度优化方案 §4 / §11 的 wire_extraction）。

内容：抽取（LLM 严格 JSON → 规则校验 → 候选表）、候选预览（编辑/删除/重抽）、
收录到草稿（零条不可收录）。MCP 不暴露本域任何工具（写入类，§11）。
纯函数——只依赖传入的 ctx / settings，返回一张路由表。
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.api.routing import ANALYSIS, RouteTable
from backend.config import Settings
from backend.engine.prompts import DISCLAIMER
from backend.extraction.extract import ExtractionError, extract_points
from backend.extraction.store import CandidateStore, block_points
from backend.extraction.validate import KINDS, MAX_POINTS, validate_points

if TYPE_CHECKING:
    from backend.app import AppContext


class CandidateTextRequest(BaseModel):
    """预览页编辑：只允许改 text（quote/定位是证据，不允许改）。"""

    text: str = Field(..., min_length=1, max_length=500)


class ApproveRequest(BaseModel):
    """收录到草稿：显式给出要收录的候选 id（零条不可收录）。"""

    ids: list[str] = Field(default_factory=list, max_length=MAX_POINTS)


def _error(status: int, code: str, message: str, hint: str = "", **extra) -> HTTPException:
    return HTTPException(status_code=status, detail={
        "code": code, "message": message, "hint": hint, **extra})


def _doc_store(ctx: AppContext) -> CandidateStore:
    return CandidateStore(ctx.db)


def _page_texts(ctx: AppContext, doc_id: str) -> list[str]:
    return [page["text"] for page in ctx.documents.pages(doc_id)]


def _require_doc(ctx: AppContext, doc_id: str) -> dict:
    doc = ctx.documents.get(doc_id)
    if doc is None:
        raise _error(404, "document_not_found", f"文档不存在: {doc_id}",
                     "先在「数据 → 文档」导入")
    return doc


def _require_gateway(ctx: AppContext):
    if ctx.gateway is None:
        raise _error(503, "llm_unavailable", "LLM 网关未就绪",
                     "先在设置页配置并测试连接，再重试抽取")
    return ctx.gateway


def wire_extraction(ctx: AppContext, settings: Settings) -> RouteTable:
    """装配抽取域：不碰全局，只读取传入的依赖并返回路由表。"""
    router = APIRouter()

    # ---------- 候选预览：编辑 / 删除 / 重抽单点 ----------

    @router.patch("/api/extraction/candidates/{point_id}")
    async def edit_candidate(point_id: str, req: CandidateTextRequest):
        row = await asyncio.to_thread(_doc_store(ctx).update_text, point_id, req.text)
        if row is None:
            raise _error(404, "candidate_not_found", f"候选不存在: {point_id}")
        return {"point": row, "disclaimer": DISCLAIMER}

    @router.delete("/api/extraction/candidates/{point_id}")
    async def delete_candidate(point_id: str):
        removed = await asyncio.to_thread(_doc_store(ctx).delete, point_id)
        if not removed:
            raise _error(404, "candidate_not_found", f"候选不存在: {point_id}")
        return {"ok": True, "id": point_id, "disclaimer": DISCLAIMER}

    @router.post("/api/extraction/candidates/{point_id}/reextract")
    async def reextract_candidate(point_id: str):
        """重抽该点：重新抽取后用同类 kind 的新要点替换；没有可用新点则保留原候选。"""
        store = _doc_store(ctx)
        row = await asyncio.to_thread(store.get, point_id)
        if row is None:
            raise _error(404, "candidate_not_found", f"候选不存在: {point_id}")
        doc = _require_doc(ctx, row["doc_id"])
        pages = await asyncio.to_thread(_page_texts, ctx, row["doc_id"])
        try:
            payload = await extract_points(_require_gateway(ctx), doc_name=doc["name"],
                                           pages=pages)
        except ExtractionError as e:
            raise _error(422, e.code, str(e), e.hint) from e
        kept, _dropped = validate_points(payload.get("points"), pages)
        replacement = next((item for item in kept
                           if item["kind"] == row["kind"] and item["quote"] != row["quote"]),
                          None)
        if replacement is None:
            raise _error(409, "reextract_no_candidate",
                         "重抽没有得到可替换的新要点", "原候选保持不变；可稍后重试或手动编辑")
        await asyncio.to_thread(store.delete, point_id)
        created = await asyncio.to_thread(store.add, row["doc_id"], [replacement])
        return {"point": created[0] if created else None, "replaced": point_id,
                "disclaimer": DISCLAIMER}

    # ---------- 抽取 / 候选列表 / 收录 ----------

    @router.get("/api/extraction/limits")
    async def extraction_limits():
        """抽取契约（预览页与 CI 共用）：要点类型与数量上限。"""
        return {"kinds": list(KINDS), "max_points": MAX_POINTS,
                "disclaimer": DISCLAIMER}

    @router.post("/api/extraction/{doc_id}/extract")
    async def extract(doc_id: str):
        """LLM 抽取 → 规则校验 → 候选表（全部重抽会清掉未收录的旧候选）。"""
        doc = _require_doc(ctx, doc_id)
        pages = await asyncio.to_thread(_page_texts, ctx, doc_id)
        try:
            payload = await extract_points(_require_gateway(ctx), doc_name=doc["name"],
                                           pages=pages)
        except ExtractionError as e:
            raise _error(422, e.code, str(e), e.hint) from e
        kept, dropped = validate_points(payload.get("points"), pages)
        if not kept:
            raise _error(422, "extraction_empty",
                         f"抽取结果全部未通过校验（丢弃 {len(dropped)} 条）",
                         "quote 必须逐字出现在原文；可换一份文档或稍后重试",
                         dropped=dropped[:20])
        rows = await asyncio.to_thread(_doc_store(ctx).replace_pending, doc_id, kept)
        return {"doc_id": doc_id, "points": rows, "kept": len(rows),
                "dropped": dropped[:20], "disclaimer": DISCLAIMER}

    @router.get("/api/extraction/{doc_id}/candidates")
    async def list_candidates(doc_id: str, status: str = ""):
        _require_doc(ctx, doc_id)
        rows = await asyncio.to_thread(_doc_store(ctx).list, doc_id, status)
        return {"doc_id": doc_id, "points": rows, "count": len(rows),
                "disclaimer": DISCLAIMER}

    @router.post("/api/extraction/{doc_id}/approve")
    async def approve(doc_id: str, req: ApproveRequest):
        """收录到草稿：返回可直接放进报告草稿的 extraction 块。"""
        doc = _require_doc(ctx, doc_id)
        if not req.ids:
            raise _error(400, "empty_selection", "零条不可收录",
                         "先在预览页至少保留一条通过校验的要点")
        approved = await asyncio.to_thread(_doc_store(ctx).approve, doc_id, req.ids)
        if not approved:
            raise _error(404, "nothing_approved", "没有可收录的候选（可能已被删除）",
                         "刷新预览页后重新选择")
        return {
            "ok": True,
            "count": len(approved),
            "block": {
                "type": "extraction",
                "title": f"文档要点：{doc['name']}",
                "doc_id": doc_id,
                "sha": doc["sha256"],
                "points": block_points(approved),
            },
            "disclaimer": DISCLAIMER,
        }

    return RouteTable("extraction", router, stage=ANALYSIS)
