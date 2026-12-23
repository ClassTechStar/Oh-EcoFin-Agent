"""抽取域路由表（方案 §4 / §11 与第二轮 §9.1 证据账本状态机）。

内容：抽取降级链（文本层正则优先 → LLM 严格 JSON → 可选 OCR）、账本预览（字段重提/
确认/驳回/编辑/删除/重抽）、用户显式确认收录到草稿（零条不可收录，rejected 不可直接收录）。
报告引用只认 ``extraction_items.status='confirmed'``。MCP 不暴露本域任何工具（写入类）。
纯函数——只依赖传入的 ctx / settings，返回一张路由表。
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.api.routing import ANALYSIS, RouteTable
from backend.config import Settings
from backend.engine.prompts import DISCLAIMER
from backend.extraction.extract import ExtractionError, extract_points, extract_with_chain
from backend.extraction.items import (
    SOURCE_METHODS,
    STATUSES,
    ExtractionItemStore,
    ExtractionStateError,
    can_transition,
    item_block_points,
    normalize_confirmed_by,
    normalize_status,
)
from backend.extraction.validate import KINDS, MAX_POINTS, validate_points

if TYPE_CHECKING:
    from backend.app import AppContext


class CandidateTextRequest(BaseModel):
    """预览编辑/状态操作：字段修改重提或显式状态迁移；quote 修改仍须逐字在原文定位。"""

    model_config = ConfigDict(extra="forbid")

    text: str | None = Field(None, min_length=1, max_length=500)
    value: float | None = None
    unit: str | None = Field(None, max_length=16)
    quote: str | None = Field(None, min_length=1, max_length=500)
    status: str | None = Field(None, max_length=16)
    action: Literal["confirm", "reject", "reopen", "edit"] | None = None
    confirmed_by: str = Field("user", max_length=64)


class ApproveRequest(BaseModel):
    """收录到草稿：用户显式确认动作（pending→confirmed），零条不可收录。"""

    ids: list[str] = Field(default_factory=list, max_length=MAX_POINTS)
    confirmed_by: str = Field("user", max_length=64)


def _error(status: int, code: str, message: str, hint: str = "", **extra) -> HTTPException:
    return HTTPException(status_code=status, detail={
        "code": code, "message": message, "hint": hint, **extra})


def _item_store(ctx: AppContext) -> ExtractionItemStore:
    return ExtractionItemStore(ctx.db)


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


def _is_low_end(settings: Settings) -> bool:
    return bool(getattr(settings.documents, "low_end", False)) or bool(
        getattr(settings.app, "low_end", False))


def _chain_gateway(ctx: AppContext, settings: Settings):
    if getattr(settings.llm, "disabled", False):
        return None
    return ctx.gateway


def _state_http_error(exc: ExtractionStateError, *, conflict_status: int = 409) -> HTTPException:
    bad_request_codes = {"invalid_status", "invalid_confirmed_by"}
    status = 400 if exc.code in bad_request_codes else conflict_status
    return _error(status, exc.code, str(exc), **exc.extra)


def _target_from_request(status_value: str | None, action: str | None) -> str | None:
    if status_value is not None:
        return normalize_status(status_value)
    return {"confirm": "confirmed", "reject": "rejected",
            "reopen": "pending"}.get(str(action or ""))


async def _apply_edit(ctx: AppContext, point_id: str, req: CandidateTextRequest) -> dict:
    store = _item_store(ctx)
    existing = await asyncio.to_thread(store.get, point_id)
    if existing is None:
        raise _error(404, "candidate_not_found", f"候选不存在: {point_id}")
    try:
        actor = normalize_confirmed_by(req.confirmed_by or "user")
        target = _target_from_request(req.status, req.action)
    except ExtractionStateError as e:
        raise _state_http_error(e) from e

    fields = {k: v for k, v in (("text", req.text), ("value", req.value),
                                ("unit", req.unit), ("quote", req.quote))
              if v is not None}
    # 先按原始状态校验目标迁移合法性：rejected 不能借“改字段+确认”一步直达 confirmed。
    if target is not None and target != existing["status"]:
        ok, why = can_transition(existing["status"], target)
        if not ok:
            raise _error(409, "invalid_transition", why, **{
                "from_status": existing["status"], "to_status": target})

    current = existing
    if fields:
        pages = await asyncio.to_thread(_page_texts, ctx, existing["doc_id"])
        try:
            updated = await asyncio.to_thread(
                store.update_fields, point_id, fields, pages=pages, actor=actor)
        except ExtractionStateError as e:
            raise _error(422, e.code, str(e), **e.extra) from e
        current = updated or existing
    if target is not None and current["status"] != target:
        try:
            current = await asyncio.to_thread(
                store.transition, point_id, target, confirmed_by=actor) or current
        except ExtractionStateError as e:
            raise _state_http_error(e) from e
    return current


def wire_extraction(ctx: AppContext, settings: Settings) -> RouteTable:
    """装配抽取域：不碰全局，只读取传入的依赖并返回路由表。"""
    router = APIRouter()

    # ---------- 候选预览：编辑 / 删除 / 重抽单点 ----------

    @router.patch("/api/extraction/candidates/{point_id}")
    async def edit_candidate(point_id: str, req: CandidateTextRequest):
        row = await _apply_edit(ctx, point_id, req)
        return {"point": row, "disclaimer": DISCLAIMER}

    @router.delete("/api/extraction/candidates/{point_id}")
    async def delete_candidate(point_id: str):
        removed = await asyncio.to_thread(_item_store(ctx).delete, point_id)
        if not removed:
            raise _error(404, "candidate_not_found", f"候选不存在: {point_id}")
        return {"ok": True, "id": point_id, "disclaimer": DISCLAIMER}

    @router.post("/api/extraction/candidates/{point_id}/reextract")
    async def reextract_candidate(point_id: str):
        """重抽该点：用 LLM 严格 JSON 新要点替换；没有可用新点则保留原候选。"""
        store = _item_store(ctx)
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
        new_row = await asyncio.to_thread(
            store.replace_one, point_id, replacement, source_method="llm_json", confidence=0.8)
        return {"point": new_row, "replaced": point_id,
                "disclaimer": DISCLAIMER}

    # ---------- 抽取 / 候选列表 / 收录 ----------

    @router.get("/api/extraction/limits")
    async def extraction_limits():
        """抽取契约（预览页与 CI 共用）：要点类型、账本状态、来源方法与数量上限。"""
        return {"kinds": list(KINDS), "max_points": MAX_POINTS,
                "statuses": list(STATUSES), "source_methods": list(SOURCE_METHODS),
                "disclaimer": DISCLAIMER}

    @router.post("/api/extraction/{doc_id}/extract")
    async def extract(doc_id: str):
        """降级链抽取：文本层正则优先 → LLM JSON 补充 → 可选 OCR；结果落 pending 账本。"""
        doc = _require_doc(ctx, doc_id)
        pages = await asyncio.to_thread(_page_texts, ctx, doc_id)
        try:
            result = await extract_with_chain(
                _chain_gateway(ctx, settings), doc_name=doc["name"], pages=pages,
                settings=settings, ocr_extractor=getattr(ctx, "extraction_ocr", None),
                low_end=_is_low_end(settings))
        except ExtractionError as e:
            status = 503 if e.code == "llm_unavailable" else 422
            extra = {"dropped": e.dropped[:20]} if e.code == "extraction_empty" else {}
            raise _error(status, e.code, str(e), e.hint, **extra) from e
        rows = await asyncio.to_thread(
            _item_store(ctx).replace_pending, doc_id, result["points"])
        return {"doc_id": doc_id, "points": rows, "kept": len(rows),
                "dropped": result["dropped"][:20],
                "method_chain": result["method_chain"], "disclaimer": DISCLAIMER}

    @router.get("/api/extraction/{doc_id}/candidates")
    async def list_candidates(doc_id: str, status: str = ""):
        _require_doc(ctx, doc_id)
        try:
            rows = await asyncio.to_thread(_item_store(ctx).list, doc_id, status)
        except ExtractionStateError as e:
            raise _state_http_error(e) from e
        return {"doc_id": doc_id, "points": rows, "count": len(rows),
                "statuses": list(STATUSES), "source_methods": list(SOURCE_METHODS),
                "disclaimer": DISCLAIMER}

    @router.post("/api/extraction/{doc_id}/approve")
    async def approve(doc_id: str, req: ApproveRequest):
        """用户显式确认并收录：pending→confirmed 后产出 extraction 块（rejected 拒绝）。"""
        doc = _require_doc(ctx, doc_id)
        if not req.ids:
            raise _error(400, "empty_selection", "零条不可收录",
                         "先在预览页至少保留一条通过校验的要点")
        try:
            confirmed = await asyncio.to_thread(
                _item_store(ctx).approve_for_doc, doc_id, req.ids,
                confirmed_by=req.confirmed_by)
        except ExtractionStateError as e:
            raise _state_http_error(e) from e
        if not confirmed:
            raise _error(404, "nothing_approved", "没有可收录的候选（可能已被删除）",
                         "刷新预览页后重新选择")
        return {
            "ok": True,
            "count": len(confirmed),
            "confirmed_count": len(confirmed),
            "block": {
                "type": "extraction",
                "title": f"文档要点：{doc['name']}",
                "doc_id": doc_id,
                "sha": doc["sha256"],
                "points": item_block_points(confirmed),
            },
            "disclaimer": DISCLAIMER,
        }

    return RouteTable("extraction", router, stage=ANALYSIS)
