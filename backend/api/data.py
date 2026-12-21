"""数据域路由表（深度优化 §10.1 的 wire_data）。

内容：标的目录、数据集导入与画像、只读 SQL、自由代码沙箱、内置分析模块。
纯函数——只依赖传入的 ctx / settings，返回一张路由表。
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.analysis.models import AnalysisError, AnalysisRunRequest
from backend.api.routing import ANALYSIS, RouteTable
from backend.catalog.importer import import_financedatabase
from backend.catalog.models import CatalogError, CatalogQuery
from backend.config import Settings
from backend.datasets.models import DatasetError, DatasetLimitError, DatasetNotFoundError
from backend.engine.prompts import DISCLAIMER
from backend.platform import is_android
from backend.query.engine import QueryExecutionError, QueryTimeoutError
from backend.query.guard import SqlGuardError
from backend.sandbox.models import (
    SandboxDisabledError,
    SandboxError,
    SandboxNotFoundError,
    SandboxValidationError,
)

if TYPE_CHECKING:
    from backend.app import AppContext


class CatalogImportRequest(BaseModel):
    """本地 FinanceDatabase 目录导入（仅回环/本机模式开放）。"""

    path: str = Field(..., min_length=1, max_length=500)
    as_of: str = Field("", max_length=10, pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    source_version: str = Field("", max_length=80)
    force: bool = False


class SqlQueryRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=20000)
    dataset_id: str = Field("", max_length=64)
    limit: int = Field(200, ge=1, le=50000)


class SandboxRunRequest(BaseModel):
    """自由代码沙箱请求：默认关闭，开启后仍受 AST/进程/资源三重限制。"""

    code: str = Field(..., min_length=1, max_length=20000)
    dataset_ids: list[str] = Field(default_factory=list, max_length=5)


class SqlAssistRequest(BaseModel):
    """SQL 修正回路（方案 §11）：自然语言 → 规则校验 → 可选 AI 修正一次，只出候选不执行。"""

    question: str = Field(..., min_length=1, max_length=2000)
    dataset_id: str = Field("", max_length=64)
    previous_sql: str = Field("", max_length=20000)
    error: str = Field("", max_length=1000)


def register_query_assist_route(router: APIRouter, ctx: AppContext,
                                settings: Settings) -> None:
    """SQL 修正回路（方案 §11）：规则校验先、AI 修正后（最多一次）、展示 diff。

    只返回候选 SQL，绝不执行；用户确认 diff 后显式调用 POST /api/query。
    """

    @router.post("/api/query/assist")
    async def query_assist(req: SqlAssistRequest):
        from backend.query.fixer import rule_check, suggest_sql

        table_map = ctx.datasets.table_map()
        if req.dataset_id:
            table_map = {name: info for name, info in table_map.items()
                         if info["dataset_id"] == req.dataset_id}
        max_rows = int(settings.datasets.query_max_rows)
        if req.previous_sql:
            problems = rule_check(req.previous_sql, list(table_map), max_rows)
            if not problems:
                return {"sql": req.previous_sql, "explanation": "上一次 SQL 已通过规则校验，无需修正",
                        "valid": True, "problems": [], "diff": "", "rule_only": True,
                        "executed": False, "disclaimer": DISCLAIMER}
        if ctx.gateway is None:
            raise HTTPException(status_code=503, detail={
                "code": "llm_unavailable", "message": "LLM 网关未就绪",
                "hint": "先在设置页配置模型并经 /api/llm/test 测试连接"})
        result = await suggest_sql(
            ctx.gateway, req.question, table_map, previous_sql=req.previous_sql,
            error=req.error, max_rows=max_rows)
        return {**result, "rule_only": False, "executed": False,
                "note": "候选 SQL 尚未执行；确认 diff 后请显式调用 POST /api/query",
                "disclaimer": DISCLAIMER}


def wire_data(ctx: AppContext, settings: Settings) -> RouteTable:
    """装配数据域：不碰全局，只读取传入的依赖并返回路由表。"""
    router = APIRouter()

    # ---------- M1 标的目录 ----------

    @router.get("/api/catalog/search")
    async def catalog_search(
            q: str = Query("", max_length=100),
            symbol: str = Query("", max_length=32),
            asset_class: str = Query("", max_length=20),
            exchange: str = Query("", max_length=16),
            industry: str = Query("", max_length=80),
            country: str = Query("", max_length=80),
            listing_status: str = Query("active", max_length=16),
            limit: int = Query(50, ge=1, le=200),
            offset: int = Query(0, ge=0)):
        params = CatalogQuery(
            query=q, symbol=symbol, asset_class=asset_class, exchange=exchange,
            industry=industry, country=country, listing_status=listing_status,
            limit=limit, offset=offset)
        return {**ctx.catalog.search(params), "disclaimer": DISCLAIMER}

    @router.get("/api/catalog/stats")
    async def catalog_stats():
        return {**ctx.catalog.stats(), "snapshots": ctx.catalog.snapshots(20),
                "disclaimer": DISCLAIMER}

    @router.get("/api/catalog/instruments/{instrument_id}")
    async def catalog_instrument(instrument_id: str):
        item = ctx.catalog.get(instrument_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"标的不存在: {instrument_id}")
        return {"instrument": item, "aliases": ctx.catalog.aliases(instrument_id),
                "disclaimer": DISCLAIMER}

    @router.post("/api/catalog/import")
    async def catalog_import(req: CatalogImportRequest):
        """导入本地 FinanceDatabase 快照；局域网/Android 禁用（避免远程读本机路径）。"""
        if settings.app.lan_mode or is_android():
            raise HTTPException(status_code=403,
                                detail="局域网/Android 模式禁用本地路径导入，请在服务端执行脚本")
        try:
            result = await asyncio.to_thread(
                import_financedatabase, req.path, ctx.catalog,
                settings.catalog.dir, as_of=req.as_of,
                source_version=req.source_version, force=req.force)
        except CatalogError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {**result, "disclaimer": DISCLAIMER}

    # ---------- M2 数据集导入 ----------

    @router.get("/api/datasets")
    async def dataset_list():
        items = await asyncio.to_thread(ctx.datasets.list)
        return {"datasets": items, "count": len(items),
                "disclaimer": DISCLAIMER}

    @router.post("/api/datasets")
    async def dataset_upload(file: UploadFile = File(...)):
        try:
            result = await asyncio.to_thread(
                ctx.datasets.import_upload, file.file, file.filename or "upload.csv")
        except DatasetLimitError as e:
            # 与 /api/query 一致：code/message/hint 三段式，hint 不丢弃
            raise HTTPException(status_code=413, detail={
                "code": getattr(e, "code", "dataset_limit"),
                "message": str(e),
                "hint": getattr(e, "hint", None)}) from e
        except DatasetError as e:
            raise HTTPException(status_code=400, detail={
                "code": getattr(e, "code", "dataset_error"),
                "message": str(e),
                "hint": getattr(e, "hint", None)}) from e
        finally:
            await file.close()
        return {**result, "disclaimer": DISCLAIMER}

    @router.get("/api/datasets/{dataset_id}")
    async def dataset_detail(dataset_id: str):
        item = await asyncio.to_thread(ctx.datasets.get, dataset_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"数据集不存在: {dataset_id}")
        return {"dataset": item, "disclaimer": DISCLAIMER}

    @router.get("/api/datasets/{dataset_id}/versions")
    async def dataset_versions(dataset_id: str):
        rows = await asyncio.to_thread(ctx.datasets.store.versions, dataset_id)
        if not rows:
            raise HTTPException(status_code=404, detail=f"数据集不存在: {dataset_id}")
        return {"versions": [{
            "version": r["version"], "sha256": r["sha256"],
            "created_at": r["created_at"],
            "rows": (r.get("manifest") or {}).get("rows", 0),
            "columns": (r.get("manifest") or {}).get("columns", 0),
        } for r in rows], "disclaimer": DISCLAIMER}

    @router.get("/api/datasets/{dataset_id}/profile")
    async def dataset_profile(dataset_id: str):
        try:
            result = await asyncio.to_thread(ctx.datasets.profile, dataset_id)
        except DatasetNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except DatasetError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {**result, "disclaimer": DISCLAIMER}

    # ---------- M3 只读 SQL ----------

    @router.get("/api/query/tables")
    async def query_tables():
        return {"tables": ctx.query.tables(), "disclaimer": DISCLAIMER}

    @router.post("/api/query")
    async def run_query(req: SqlQueryRequest):
        dataset_ids = [req.dataset_id] if req.dataset_id else None
        try:
            result = await asyncio.to_thread(
                ctx.query.execute, req.sql, max_rows=req.limit,
                dataset_ids=dataset_ids)
        except SqlGuardError as e:
            raise HTTPException(status_code=400, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        except QueryTimeoutError as e:
            raise HTTPException(status_code=504, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        except QueryExecutionError as e:
            raise HTTPException(status_code=400, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        return {**result, "disclaimer": DISCLAIMER}

    @router.get("/api/query/audit")
    async def query_audit(limit: int = Query(50, ge=1, le=500)):
        rows = await asyncio.to_thread(ctx.query_audit.recent, limit)
        return {"audit": rows, "disclaimer": DISCLAIMER}

    register_query_assist_route(router, ctx, settings)

    # ---------- P3 自由代码隔离沙箱 ----------

    @router.get("/api/sandbox/status")
    async def sandbox_status():
        return {**ctx.sandbox.status(), "disclaimer": DISCLAIMER}

    @router.post("/api/sandbox/run")
    async def sandbox_run(req: SandboxRunRequest):
        try:
            result = await asyncio.to_thread(
                ctx.sandbox.run, req.code, req.dataset_ids)
        except SandboxDisabledError as e:
            raise HTTPException(status_code=403, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        except SandboxValidationError as e:
            raise HTTPException(status_code=400, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        except SandboxError as e:
            raise HTTPException(status_code=400, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        return {**result, "disclaimer": DISCLAIMER}

    @router.get("/api/sandbox/runs")
    async def sandbox_runs(limit: int = Query(50, ge=1, le=200)):
        rows = await asyncio.to_thread(ctx.sandbox.recent, limit)
        return {"runs": rows, "count": ctx.sandbox.count(),
                "disclaimer": DISCLAIMER}

    @router.get("/api/sandbox/runs/{run_id}")
    async def sandbox_run_detail(run_id: str):
        try:
            row = await asyncio.to_thread(ctx.sandbox.get, run_id)
        except SandboxNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        return {"run": row, "disclaimer": DISCLAIMER}

    @router.get("/api/sandbox/runs/{run_id}/files/{name}")
    async def sandbox_run_file(run_id: str, name: str):
        try:
            path = await asyncio.to_thread(ctx.sandbox.output_path, run_id, name)
        except SandboxNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        return FileResponse(path, filename=name)

    # ---------- M4 分析模块与图表 ----------

    @router.get("/api/analysis/modules")
    async def analysis_modules():
        modules = ctx.analysis.modules()
        return {"modules": modules, "count": len(modules),
                "disclaimer": DISCLAIMER}

    @router.post("/api/analysis/run")
    async def analysis_run(req: AnalysisRunRequest):
        try:
            result = await asyncio.to_thread(
                ctx.analysis.run, req.module, req.dataset_id, req.params,
                req.version)
        except AnalysisError as e:
            status = 504 if e.code == "timeout" else 400
            raise HTTPException(status_code=status, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        return {**result, "disclaimer": DISCLAIMER}

    return RouteTable("data", router, stage=ANALYSIS)
