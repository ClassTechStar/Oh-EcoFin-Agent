"""投顾合规域路由表（深度优化 §10.1 的 wire_advisor）。

内容：风险测评题目、适当性测评、组合优化与合规审查、目标规划、陈述合规检查。
纯函数——只依赖传入的 ctx / settings，返回一张路由表。
"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.api.routing import ANALYSIS, RouteTable
from backend.config import Settings
from backend.engine.prompts import DISCLAIMER
from backend.quant.compliance import review_advice
from backend.quant.goal_planner import plan_goal
from backend.quant.strategy_recommend import (
    SignalMessageStore,
    build_demo_signal_payloads,
    get_strategies_for_level,
    recommend_strategies_with_backtest,
    simulate_strategy,
)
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
    mode: str | None = Field(default=None, max_length=30)
    auto_select: bool = False
    risk_model: str = Field(default="ledoit_wolf", max_length=30)
    w_prev: dict[str, float] | None = None
    max_turnover: float | None = Field(default=None, ge=0, le=2)
    max_assets: int | None = Field(default=None, ge=1, le=10)
    portfolio_value: float | None = Field(default=None, gt=0, le=1e12, allow_inf_nan=False)
    debate_consensus: dict | list | None = None
    include_drift: bool = True
    #: 四维规则基线指标（第二轮 §10）：传入后先算确定性基线，未显式给 debate_consensus 时自动转 BL 观点
    rule_metrics: dict | None = None
    rule_evidence_ids: dict | list | None = None


class PortfolioReportRequest(AdvisorPortfolioRequest):
    report_title: str = Field("组合优化诊断报告", min_length=1, max_length=120)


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


def _baseline_consensus_for_portfolio(
        req: AdvisorPortfolioRequest) -> tuple[dict | None, dict | list | None]:
    from backend.engine.rule_baseline import baseline_portfolio_consensus

    if not req.rule_metrics:
        return None, req.debate_consensus
    baselines, items = baseline_portfolio_consensus(
        req.rule_metrics, req.symbols, req.rule_evidence_ids)
    consensus = req.debate_consensus if req.debate_consensus is not None else items
    return baselines, consensus


async def _run_advisor_portfolio(ctx: AppContext, req: AdvisorPortfolioRequest) -> dict:
    try:
        params = PortfolioParams(symbols=req.symbols, level=req.level)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if ctx.advisor is None:
        raise HTTPException(status_code=503, detail="投顾服务未装配")
    baselines, consensus = _baseline_consensus_for_portfolio(req)
    try:
        result = await ctx.advisor.portfolio_optimize(
            params.symbols, params.level, mode=req.mode, auto_select=req.auto_select,
            risk_model=req.risk_model, w_prev=req.w_prev, max_turnover=req.max_turnover,
            max_assets=req.max_assets, portfolio_value=req.portfolio_value,
            debate_consensus=consensus, include_drift=req.include_drift)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if result.get("ok"):
        review = review_advice(result["weights"], params.level, industry=req.industry,
                               statement=req.statement)
        result = {**result, "compliance_report": review, "status": review["status"]}
    else:
        result = {**result, "status": "attention",
                  "compliance_report": {
                      "status": "attention", "violations": [],
                      "needs_human_review": True,
                      "human_review_reasons": ["组合优化未生成可行权重解，需人工调整标的池或约束后复核"],
                      "disclaimer": DISCLAIMER}}
    return {**result, "disclaimer": DISCLAIMER,
            **({"rule_baselines": baselines} if baselines else {})}


def register_portfolio_report_routes(router: APIRouter, ctx: AppContext) -> None:
    """组合诊断报告导出路由（挂末尾保持原投顾端点顺序）。"""

    @router.post("/api/advisor/portfolio/report")
    async def advisor_portfolio_report(req: PortfolioReportRequest):
        from backend.reports.models import ReportComposeRequest
        from backend.reports.portfolio_blocks import build_portfolio_blocks

        result = await _run_advisor_portfolio(ctx, req)
        if not result.get("ok"):
            raise HTTPException(status_code=400,
                                detail=result.get("reason") or "组合未通过合规审查，不能生成报告")
        try:
            blocks = build_portfolio_blocks(result)
            compose_req = ReportComposeRequest.model_validate({
                "title": req.report_title, "blocks": blocks,
            })
            spec = await asyncio.to_thread(ctx.reports.compose, compose_req)
        except Exception as e:
            code = getattr(e, "code", "portfolio_report_error")
            raise HTTPException(status_code=400, detail=f"{code}: {e}") from e
        return {**spec, "portfolio_result": result, "disclaimer": DISCLAIMER}


def register_advisor_capacity_routes(router: APIRouter, ctx: AppContext) -> None:
    """独立注册容量预览/保存查询路由，避免增加 wire_advisor 复杂度。"""

    @router.get("/api/advisor/profile")
    async def advisor_saved_profile():
        saved = await asyncio.to_thread(load_saved_profile, ctx.db)
        return {"saved": saved is not None, "record": saved, "disclaimer": DISCLAIMER}


class StrategyRecommendRequest(BaseModel):
    risk_level: str = Field("R3", pattern=r"^[Rr][1-5]$")
    amount: float = Field(100000, gt=0, le=1e12, allow_inf_nan=False)
    start_date: str = Field("2025-01-02", pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field("2026-12-18", pattern=r"^\d{4}-\d{2}-\d{2}$")
    run_backtest: bool = True


class StrategyBacktestRequest(BaseModel):
    risk_level: str = Field("R3", pattern=r"^[Rr][1-5]$")
    strategy_id: str = Field("", max_length=64)
    amount: float = Field(100000, gt=0, le=1e12, allow_inf_nan=False)
    start_date: str = Field("2025-01-02", pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field("2026-12-18", pattern=r"^\d{4}-\d{2}-\d{2}$")


class SignalGenerateRequest(BaseModel):
    risk_level: str = Field("R3", pattern=r"^[Rr][1-5]$")
    strategy_id: str = Field("", max_length=64)
    amount: float = Field(100000, gt=0, le=1e12, allow_inf_nan=False)
    start_date: str = Field("2025-01-02", pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field("2026-12-18", pattern=r"^\d{4}-\d{2}-\d{2}$")


class BacktestFourChartsRequest(BaseModel):
    risk_level: str = Field("R3", pattern=r"^[Rr][1-5]$")
    strategy_id: str = Field("", max_length=64)
    amount: float = Field(100000, gt=0, le=1e12, allow_inf_nan=False)
    start_date: str = Field("2025-01-02", pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field("2026-12-18", pattern=r"^\d{4}-\d{2}-\d{2}$")
    returns: list[float] | None = Field(None, max_length=5000)
    benchmark_returns: list[float] | None = Field(None, max_length=5000)
    dates: list[str] | None = Field(None, max_length=5000)
    max_points: int = Field(500, ge=10, le=2000)
    animation: bool = True


def _pick_strategy_for_request(level: str, strategy_id: str) -> dict:
    candidates = get_strategies_for_level(level)
    sid = str(strategy_id or "").strip()
    if not sid:
        return candidates[0]
    found = next((s for s in candidates if s["id"] == sid), None)
    if found is None:
        raise ValueError(f"风险等级 {level} 下不存在策略 {strategy_id!r}")
    return found


def register_strategy_recommend_routes(router: APIRouter, ctx: AppContext) -> None:
    """注册两策略推荐卡、金额区间回测与本地教学模拟信号消息中心接口。"""

    def _store() -> SignalMessageStore:
        return SignalMessageStore(ctx.db)

    @router.post("/api/advisor/strategy-recommend")
    async def strategy_recommend(req: StrategyRecommendRequest):
        try:
            res = await asyncio.to_thread(
                recommend_strategies_with_backtest, req.risk_level.upper(),
                amount=req.amount, start_date=req.start_date,
                end_date=req.end_date, run_backtest=req.run_backtest)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {**res, "disclaimer": DISCLAIMER}

    @router.post("/api/advisor/strategy-backtest")
    async def strategy_backtest(req: StrategyBacktestRequest):
        try:
            st = _pick_strategy_for_request(req.risk_level.upper(), req.strategy_id)
            res = await asyncio.to_thread(
                simulate_strategy, st, req.amount, req.start_date, req.end_date)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {**res, "disclaimer": DISCLAIMER}

    @router.post("/api/advisor/signals/generate")
    async def signal_generate(req: SignalGenerateRequest):
        try:
            st = _pick_strategy_for_request(req.risk_level.upper(), req.strategy_id)
            bt = await asyncio.to_thread(
                simulate_strategy, st, req.amount, req.start_date, req.end_date)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        payloads = build_demo_signal_payloads(st, bt)
        store = _store()
        created = [store.create_signal(
            strategy_id=st["id"], strategy_name=st["name"], risk_level=st["risk_level"],
            signal_type=p["signal_type"], title=p["title"], content=p["content"],
            action_hint=p["action_hint"], symbol=p["symbol"]) for p in payloads]
        return {
            "ok": True, "created": created, "count": len(created),
            "is_simulation": True, "live_order_sent": False, "execution_router_called": False,
            "notice": "仅写入本地 strategy_signals 教学模拟消息表，不经过 execution router、不发任何券商单。",
            "disclaimer": DISCLAIMER,
        }

    @router.get("/api/advisor/signals")
    async def strategy_signal_history(
            page: int = Query(1, ge=1, le=1000000),
            page_size: int = Query(20, ge=1, le=100),
            unread_only: bool = False):
        res = await asyncio.to_thread(
            _store().list_signals, page=page, page_size=page_size, unread_only=unread_only)
        return {**res, "disclaimer": DISCLAIMER}

    @router.post("/api/advisor/signals/{signal_id}/read")
    async def strategy_signal_mark_read(signal_id: str):
        row = await asyncio.to_thread(_store().mark_read, signal_id)
        if row is None:
            raise HTTPException(status_code=404, detail="模拟信号不存在或 signal_id 格式非法")
        return {"ok": True, "signal": row, "disclaimer": DISCLAIMER}

    @router.post("/api/advisor/backtest-four-charts")
    async def advisor_backtest_four_charts(req: BacktestFourChartsRequest):
        from backend.quant.backtest_charts import backtest_four_series

        try:
            if req.returns is not None:
                four = await asyncio.to_thread(
                    backtest_four_series, req.returns, req.benchmark_returns,
                    dates=req.dates, max_points=req.max_points, animation=req.animation)
                return {**four, "source_mode": "custom_returns", "disclaimer": DISCLAIMER}
            st = _pick_strategy_for_request(req.risk_level.upper(), req.strategy_id)
            bt = await asyncio.to_thread(
                simulate_strategy, st, req.amount, req.start_date, req.end_date)
            four = await asyncio.to_thread(
                backtest_four_series, bt["daily_returns"], None,
                dates=bt["dates"], max_points=req.max_points, animation=req.animation)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {
            **four, "source_mode": "strategy_simulation",
            "strategy": {"id": st["id"], "name": st["name"], "risk_level": st["risk_level"]},
            "backtest_metrics": bt["metrics"], "amount": bt["amount"],
            "disclaimer": DISCLAIMER,
        }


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
        return await _run_advisor_portfolio(ctx, req)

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
    register_portfolio_report_routes(router, ctx)
    register_strategy_recommend_routes(router, ctx)
    return RouteTable("advisor", router, stage=ANALYSIS)
