"""投顾合规域路由表（深度优化 §10.1 的 wire_advisor）。

内容：风险测评题目、适当性测评、组合优化与合规审查、目标规划、陈述合规检查。
纯函数——只依赖传入的 ctx / settings，返回一张路由表。
"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.api.routing import ANALYSIS, RouteTable
from backend.config import Settings
from backend.engine.prompts import DISCLAIMER
from backend.quant.compliance import review_advice
from backend.quant.goal_planner import plan_goal
from backend.tools.advisor import PortfolioParams
from backend.tools.advisor_assessment import (
    evaluate_advisor_request,
    load_saved_profile,
    question_bank_payload,
)

if TYPE_CHECKING:
    from backend.app import AppContext

class AdvisorAssessRequest(BaseModel):
    """新旧双兼容：旧 answers（q1–q5）或新 willingness_answers + 容量字段。"""

    answers: list[dict] | None = Field(default=None, min_length=5, max_length=5)
    willingness_answers: list[dict] | None = Field(default=None, min_length=5, max_length=5)
    emergency_months: float | None = Field(default=None, ge=0, le=1200, allow_inf_nan=False)
    monthly_income: float | None = Field(default=None, ge=0, le=1e12, allow_inf_nan=False)
    monthly_expense: float | None = Field(default=None, ge=0, le=1e12, allow_inf_nan=False)
    planned_investment: float | None = Field(default=None, ge=0, le=1e12, allow_inf_nan=False)
    emergency_days: float = Field(default=0.0, ge=0, le=31, allow_inf_nan=False)
    persist: bool = False


class AdvisorPortfolioRequest(BaseModel):
    symbols: list[str] = Field(..., min_length=3, max_length=10)
    level: str = "R3"
    industry: dict[str, str] = Field(default_factory=dict)
    statement: str = Field("", max_length=2000)


class StatementCheckRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)


class GoalPlanRequest(BaseModel):
    """目标规划入参；额外字段直接拒绝，避免静默忽略错误假设。"""

    model_config = ConfigDict(extra="forbid")

    goal_type: str
    target_amount: float
    years: int
    initial_principal: float = 0.0
    periodic_contribution: float = 0.0
    contribution_frequency: str | None = None
    risk_level: str | None = None
    expected_return: float | None = None
    volatility: float | None = None
    seed: int = 42
    n_simulations: int = 1000
    risk_preference: str | None = None


async def _advisor_assess(ctx: AppContext, req: AdvisorAssessRequest) -> dict:
    try:
        return await evaluate_advisor_request(ctx, req, DISCLAIMER)
    except (ValueError, KeyError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


def register_advisor_capacity_routes(router: APIRouter, ctx: AppContext) -> None:
    """独立注册容量预览/保存查询路由，避免增加 wire_advisor 复杂度。"""

    @router.get("/api/advisor/profile")
    async def advisor_saved_profile():
        saved = await asyncio.to_thread(load_saved_profile, ctx.db)
        return {"saved": saved is not None, "record": saved, "disclaimer": DISCLAIMER}


def wire_advisor(ctx: AppContext, settings: Settings) -> RouteTable:
    """装配投顾合规域：不碰全局，只读取传入的依赖并返回路由表。"""
    router = APIRouter()

    @router.get("/api/risk-questions")
    async def risk_questions():
        return {**question_bank_payload(), "disclaimer": DISCLAIMER}

    @router.post("/api/advisor/assess")
    async def advisor_assess(req: AdvisorAssessRequest):
        return await _advisor_assess(ctx, req)

    # register_advisor_capacity_routes 在原有 5 条路由之后调用（见 return 前），保持历史端点顺序不变

    @router.post("/api/advisor/portfolio")
    async def advisor_portfolio(req: AdvisorPortfolioRequest):
        try:
            params = PortfolioParams(symbols=req.symbols, level=req.level)
        except ValidationError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if ctx.advisor is None:
            raise HTTPException(status_code=503, detail="投顾服务未装配")
        try:
            result = await ctx.advisor.portfolio_optimize(params.symbols, params.level)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if result.get("ok"):
            review = review_advice(
                result["weights"], params.level, industry=req.industry,
                statement=req.statement)
            result = {**result, "compliance_report": review,
                      "status": review["status"]}
        else:
            result = {**result, "status": "attention",
                      "compliance_report": {"status": "attention",
                                            "violations": [],
                                            "disclaimer": DISCLAIMER}}
        return {**result, "disclaimer": DISCLAIMER}

    @router.post("/api/advisor/goal")
    async def advisor_goal(request: Request):
        """目标规划：请求体先经 Pydantic 校验，再由 plan_goal 做领域校验。"""
        try:
            req = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise HTTPException(status_code=400, detail={
                "code": "INVALID_GOAL_JSON",
                "message": f"请求体不是合法 JSON: {e}",
                "hint": "请发送 Content-Type: application/json 的合法 JSON 对象。",
            }) from e
        try:
            params = GoalPlanRequest.model_validate(req)
            payload = params.model_dump()
            # 数值范围/整数性以 plan_goal 为唯一口径；保留原始值，避免 v1 强制取整。
            payload = {
                key: req.get(key, default)
                for key, default in payload.items()
            }
            result = await asyncio.to_thread(plan_goal, **payload)
        except ValidationError as e:
            raise HTTPException(status_code=400, detail={
                "code": "INVALID_GOAL_REQUEST",
                "message": f"目标规划参数校验失败: {e}",
                "hint": "请检查必填 goal_type/target_amount/years 及字段类型；"
                        "不支持额外字段。",
            }) from e
        except ValueError as e:
            raise HTTPException(status_code=400, detail={
                "code": "INVALID_GOAL_PARAMETERS",
                "message": str(e),
                "hint": "target_amount 必须为正数，years 为 1-1000 的整数；"
                        "初始本金/每期投入不能为负，定期投入须明确 monthly 或 annual，"
                        "risk_level 使用 R1-R5。",
            }) from e
        # plan 为稳定嵌套视图；顶层同时展开常用字段，兼容现有看板消费方式。
        return {"ok": True, "plan": result, **result}

    @router.post("/api/advisor/statement")
    async def advisor_statement(req: StatementCheckRequest):
        review = review_advice({}, "R3", statement=req.text)
        return {"ok": True, **review}

    register_advisor_capacity_routes(router, ctx)
    return RouteTable("advisor", router, stage=ANALYSIS)
