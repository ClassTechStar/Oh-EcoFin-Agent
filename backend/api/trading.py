"""交易域路由表（深度优化 §10.1 的 wire_trading）。

内容：信号看板、仿真执行看板（行情 / 账户 / 委托 / 风控事件 / 日切）、实盘通道状态与显式探测。
纯函数——只依赖传入的 ctx / settings，返回一张路由表。
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, Body, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError

from backend.api.routing import ANALYSIS, RouteTable
from backend.config import Settings
from backend.engine.prompts import DISCLAIMER
from backend.execution.brokers import mask_account
from backend.execution.gateway import GatewayError
from backend.execution.service import (
    InvalidRiskLevelError,
    QuoteUnavailableError,
    account_payload,
    positions_prices,
    submit_paper_order,
    symbol_quote,
    validate_risk_level,
)
from backend.signals.service import SignalDataError, preview_signals

if TYPE_CHECKING:
    from backend.app import AppContext


class PaperOrderRequest(BaseModel):
    """仿真下单请求：价格由服务端按最新快照决定（禁止前端伪造成交价）。"""

    symbol: str
    side: Literal["buy", "sell"]
    qty: int = Field(..., ge=1, le=1_000_000)
    risk_level: str = "R3"
    strategy_id: str = "manual"
    order_type: Literal["market", "limit"] = "market"
    limit_price: float | None = Field(None, gt=0)


def _norm_symbol(raw: str) -> str:
    sym = str(raw).strip().zfill(6)
    if not re.fullmatch(r"\d{6}", sym):
        raise HTTPException(status_code=400, detail=f"非法股票代码: {raw}")
    return sym


def register_live_enable(router: APIRouter, settings: Settings) -> None:
    """实盘启用双保险（S5-T08）：设置页二次确认 + 配置文件签名，缺任一保持关闭。"""

    @router.post("/api/live/enable")
    async def live_enable(req: dict = Body(default={})):
        from backend.security.live_guard import LIVE_CONFIRM_PHRASE, verify_live_config

        phrase = str((req or {}).get("confirm_phrase") or "")
        if phrase != LIVE_CONFIRM_PHRASE or not bool((req or {}).get("confirm_again")):
            raise HTTPException(status_code=400, detail={
                "code": "LIVE_CONFIRM_REQUIRED",
                "message": "实盘启用需要设置页二次确认（口令 + 再次确认）",
                "expected_phrase": LIVE_CONFIRM_PHRASE})
        ok, reasons = verify_live_config(settings.execution, confirmation=phrase)
        if not ok:
            raise HTTPException(status_code=400, detail={
                "code": "LIVE_GUARD_BLOCKED",
                "message": "实盘双保险未满足：" + "；".join(reasons),
                "reasons": reasons})
        return {"ok": True, "live_ready": True,
                "note": "二次确认与配置签名均通过；实盘适配器仍需重启装配",
                "disclaimer": DISCLAIMER}


def wire_trading(ctx: AppContext, settings: Settings) -> RouteTable:
    """装配交易域：不碰全局，只读取传入的依赖并返回路由表。"""
    router = APIRouter()
    def _paper_account(risk_level: str) -> dict:
        payload = account_payload(ctx.broker, ctx.snapshot, risk_level,
                                  ctx.paper_open_equity)
        payload["disclaimer"] = DISCLAIMER
        return payload

    def _risk_level(raw: str) -> str:
        try:
            return validate_risk_level(raw)
        except InvalidRiskLevelError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    # ---------- M7 信号与组合看板 ----------

    @router.get("/api/signals/history")
    async def signal_history(symbol: str = "", model: str = "",
                             limit: int = Query(50, ge=1, le=200)):
        sym = _norm_symbol(symbol) if symbol else None
        return {"signals": ctx.signal_store.recent_signals(
                    model_name=model or None, symbol=sym, limit=limit),
                "disclaimer": DISCLAIMER}

    @router.get("/api/signals/{symbol}")
    async def signal_preview(symbol: str,
                             mode: str = Query("long_only", description="组合模式"),
                             gross: float = Query(0.8, gt=0, le=1,
                                                  description="目标总仓位")):
        sym = _norm_symbol(symbol)
        try:
            payload = await preview_signals(ctx.market, ctx.signal_store, sym,
                                            mode=mode, gross=gross)
        except SignalDataError as e:
            status = 503 if str(e).startswith("K线获取失败") else 400
            raise HTTPException(status_code=status, detail=str(e)) from e
        return {**payload, "disclaimer": DISCLAIMER}

    # ---------- M10 仿真执行看板 ----------

    @router.get("/api/paper/quote/{symbol}")
    async def paper_quote(symbol: str):
        try:
            quote = symbol_quote(ctx.snapshot, _norm_symbol(symbol))
        except QuoteUnavailableError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        return {"quote": quote, "disclaimer": DISCLAIMER}

    @router.get("/api/paper/account")
    async def paper_account(risk_level: str = "R3"):
        return _paper_account(_risk_level(risk_level))

    @router.post("/api/paper/orders")
    async def paper_order(req: PaperOrderRequest):
        sym = _norm_symbol(req.symbol)
        _risk_level(req.risk_level)
        try:
            result = await submit_paper_order(
                ctx.router, ctx.broker, ctx.snapshot,
                day_open_equity=ctx.paper_open_equity,
                symbol=sym, side=req.side, qty=req.qty,
                risk_level=req.risk_level, strategy_id=req.strategy_id,
                order_type=req.order_type, limit_price=req.limit_price)
        except QuoteUnavailableError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except (InvalidRiskLevelError, ValidationError, ValueError) as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {**result, "disclaimer": DISCLAIMER}

    @router.get("/api/paper/orders")
    async def paper_orders(strategy_id: str = "",
                           limit: int = Query(20, ge=1, le=100)):
        rows = ctx.exec_store.recent_orders(limit)
        if strategy_id:
            rows = [r for r in rows if r.get("strategy_id") == strategy_id]
        return {"orders": rows, "disclaimer": DISCLAIMER}

    @router.get("/api/paper/risk-events")
    async def paper_risk_events(limit: int = Query(50, ge=1, le=200)):
        return {"events": ctx.exec_store.recent_risk_events(limit),
                "disclaimer": DISCLAIMER}

    @router.post("/api/paper/roll-day")
    async def paper_roll_day(risk_level: str = "R3"):
        """教学演示：模拟交易日切换（T+1 解冻 + 日初权益重置）。"""
        risk = _risk_level(risk_level)
        ctx.broker.roll_day()
        prices = positions_prices(ctx.broker, ctx.snapshot)
        ctx.paper_open_equity = ctx.broker.context(prices).total_equity
        return {"ok": True, "account": _paper_account(risk),
                "disclaimer": DISCLAIMER}

    # ---------- P2 实盘通道（默认关闭，只读状态 + 显式探测） ----------

    @router.get("/api/live/status")
    async def live_status():
        cfg = settings.execution
        if ctx.live_gateway is None:
            return {
                "enabled": False, "configured": False,
                "adapter": cfg.broker_kind, "connected": False, "account": "",
                "detail": "实盘通道未启用（FINAGENT_EXECUTION__LIVE_ENABLED=1 开启，"
                          "并配置券商账户/路径）",
                "disclaimer": DISCLAIMER,
            }
        return {
            "enabled": True, "configured": True,
            "adapter": cfg.broker_kind, "connected": ctx.live_connected,
            "account": mask_account(cfg.account_id),
            "detail": "实盘通道已装配，但未自动连接；交易需显式探测并人工确认",
            "disclaimer": DISCLAIMER,
        }

    register_live_enable(router, settings)
    @router.post("/api/live/probe")
    async def live_probe():
        if ctx.live_gateway is None:
            raise HTTPException(status_code=400,
                                detail="实盘通道未启用：先配置 execution.live_enabled")
        try:
            await ctx.live_gateway.connect()
            ctx.live_connected = await ctx.live_gateway.health()
            return {"ok": ctx.live_connected, "connected": ctx.live_connected,
                    "adapter": settings.execution.broker_kind,
                    "detail": "连接与健康检查通过" if ctx.live_connected
                              else "连接成功但健康检查未通过",
                    "disclaimer": DISCLAIMER}
        except GatewayError as e:
            ctx.live_connected = False
            return {"ok": False, "connected": False,
                    "adapter": settings.execution.broker_kind,
                    "error": str(e), "hint": getattr(e, "hint", ""),
                    "disclaimer": DISCLAIMER}

    return RouteTable("trading", router, stage=ANALYSIS)
