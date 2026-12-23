"""智能投顾工具：对话式风险测评题库 / 计分 / Markowitz 优化 + 合规审查链。"""

from __future__ import annotations

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.quant.compliance import Portfolio, compliance_check, is_equity, map_score_to_level

# ---------- 题库（5 题，维度制；每题选项带 1-5 分） ----------

RISK_QUESTIONS = [
    {
        "qid": "q1", "dimension": "投资经验",
        "question": "您参与股票/基金投资多久了？",
        "options": [
            {"text": "没投资过，第一次接触", "score": 1},
            {"text": "1 年以内", "score": 2},
            {"text": "1-3 年", "score": 3},
            {"text": "3-5 年", "score": 4},
            {"text": "5 年以上", "score": 5},
        ],
    },
    {
        "qid": "q2", "dimension": "收益目标",
        "question": "您更接受哪种一年期结果？",
        "options": [
            {"text": "稳稳跑赢存款就行（0-3%）", "score": 1},
            {"text": "略高于通胀（3-6%）", "score": 2},
            {"text": "接近市场平均（6-10%）", "score": 3},
            {"text": "追求较高收益，能接受波动（10-15%）", "score": 4},
            {"text": "追求高收益，接受大幅波动（15%+）", "score": 5},
        ],
    },
    {
        "qid": "q3", "dimension": "亏损容忍",
        "question": "账户短期回撤 20%，您会？",
        "options": [
            {"text": "无法接受，立即清仓不再投资", "score": 1},
            {"text": "卖出大部分，只留少量观察", "score": 2},
            {"text": "先观察一段时间再决定", "score": 3},
            {"text": "按计划继续持有", "score": 4},
            {"text": "反而考虑逢低加仓", "score": 5},
        ],
    },
    {
        "qid": "q4", "dimension": "投资期限",
        "question": "这笔钱预计多久不用？",
        "options": [
            {"text": "1 年以内", "score": 1},
            {"text": "1-3 年", "score": 3},
            {"text": "3 年以上", "score": 5},
        ],
    },
    {
        "qid": "q5", "dimension": "财务状况",
        "question": "应急资金可覆盖几个月支出？",
        "options": [
            {"text": "没有应急资金", "score": 1},
            {"text": "3 个月以内", "score": 2},
            {"text": "3-6 个月", "score": 3},
            {"text": "6-12 个月", "score": 4},
            {"text": "12 个月以上", "score": 5},
        ],
    },
]

DISCLAIMER_TEXT = (
    "本组合由教学演示智能体生成，仅供课程学习使用，不构成任何投资建议；"
    "数据可能存在延迟或误差，请以交易所官方信息为准。"
)

#: 五档风险画像（报告 1.8：保守/稳健/平衡/成长/进取）
PROFILES = {
    "R1": {"label": "保守", "equity_cap": 0.0, "single_cap": 0.0,
           "drawdown": "≤5%", "horizon": "1 年以内", "benchmark": "货币基金/存款"},
    "R2": {"label": "稳健", "equity_cap": 0.10, "single_cap": 0.10,
           "drawdown": "≤10%", "horizon": "1-3 年", "benchmark": "纯债/固收+"},
    "R3": {"label": "平衡", "equity_cap": 0.35, "single_cap": 0.20,
           "drawdown": "≤15%", "horizon": "3 年左右", "benchmark": "股债平衡"},
    "R4": {"label": "成长", "equity_cap": 0.45, "single_cap": 0.25,
           "drawdown": "≤25%", "horizon": "3-5 年", "benchmark": "沪深 300"},
    "R5": {"label": "进取", "equity_cap": 0.50, "single_cap": 0.30,
           "drawdown": ">25%", "horizon": "5 年以上", "benchmark": "偏股指数"},
}


def _apply_defensive_sleeve(raw_point: dict, level: str, caps: dict) -> tuple[dict, set[str]]:
    """权益合计超上限时按比例缩放权益，余量放国债 511010 兜底仓（与原逻辑完全一致）。"""
    point = dict(raw_point)
    equity_sum = sum(w for s, w in point.items() if is_equity(s))
    defensive: set[str] = set()
    if equity_sum > caps[level] + 1e-9:
        scale = caps[level] / equity_sum
        point = {s: round(w * scale, 6) for s, w in point.items() if is_equity(s)}
        bond_w = round(1.0 - sum(point.values()), 6)
        if bond_w > 1e-6:
            point["511010"] = bond_w
            defensive.add("511010")
    return point, defensive


def profile_for_level(level: str) -> dict:
    profile = PROFILES.get(level)
    if profile is None:
        raise ValueError(f"未知风险等级: {level}")
    return {"level": level, **profile}



def score_answer(question: dict, choice_text: str) -> int:
    """按选项文本计分（话术可变、评分口径不可变——按选项序号兜底）。"""
    for opt in question["options"]:
        if opt["text"] == choice_text:
            return opt["score"]
    # 上下文感知改写后的措辞 → 按序号匹配（前端点选返回文本，需带序号映射）
    for i, opt in enumerate(question["options"], 1):
        if choice_text.endswith(f"（{i}）") or choice_text.endswith(f"({i})"):
            return opt["score"]
    raise ValueError(f"答案与题库选项不匹配: {choice_text}")


def score_answers(answers: list[dict]) -> tuple[int, str]:
    """旧版 5 题（含 q5 财务状况）计分兼容入口：answers → (总分, level)。"""
    by_qid = {q["qid"]: q for q in RISK_QUESTIONS}
    total = 0
    for a in answers:
        q = by_qid.get(a["qid"])
        if q is None:
            raise ValueError(f"未知题目: {a['qid']}")
        total += score_answer(q, str(a["choice"]))
    return total, map_score_to_level(total)


#: 第二轮 §6.1：应急资金从意愿分移出。保留旧 RISK_QUESTIONS 供历史调用兼容，
#: 新链路使用 5 道纯意愿题（q1–q4 沿用原维度，新增第 5 道非财务波动适应题），总分仍为 5–25。
WILLINGNESS_QUESTIONS = [
    *[{**q, "options": [dict(o) for o in q["options"]]} for q in RISK_QUESTIONS[:4]],
    {
        "qid": "w5", "dimension": "波动适应",
        "question": "若持仓连续一个月浮亏且短期看不到回本，您最可能的做法是？",
        "options": [
            {"text": "寝食难安，立即全部退出风险资产", "score": 1},
            {"text": "大幅减仓，只想尽快降低波动", "score": 2},
            {"text": "减少部分仓位并观察基本面变化", "score": 3},
            {"text": "按既定纪律持有并检查配置逻辑", "score": 4},
            {"text": "充分理解波动来源后按纪律调整或逆向布局", "score": 5},
        ],
    },
]
WILLINGNESS_QIDS = frozenset(q["qid"] for q in WILLINGNESS_QUESTIONS)


def score_willingness_answers(answers: list[dict]) -> int:
    """新意愿链路：必须恰好作答 q1–q4、w5 五道意愿题，返回 5–25 分（不含应急题）。"""
    by_qid = {q["qid"]: q for q in WILLINGNESS_QUESTIONS}
    qids = [str(a.get("qid", "")) for a in answers]
    if len(qids) != len(set(qids)):
        raise ValueError("意愿答案存在重复题目")
    if set(qids) != WILLINGNESS_QIDS:
        missing = sorted(WILLINGNESS_QIDS - set(qids))
        unknown = sorted(set(qids) - WILLINGNESS_QIDS)
        raise ValueError(f"意愿题作答不完整或含非意愿题（缺 {missing}，多/未知 {unknown}；应急题不计意愿分）")
    return sum(score_answer(by_qid[str(a["qid"])], str(a["choice"])) for a in answers)


# ---------- 工具参数模型 ----------

class PortfolioParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbols: list[str] = Field(..., min_length=3, max_length=10,
                               description="候选标的池（6位代码），3-10 只")
    level: str = Field(..., description="风险等级 R1-R5（由测评得出）")
    mode: str | None = None
    auto_select: bool = False
    risk_model: str = "ledoit_wolf"
    max_turnover: float | None = None
    max_assets: int | None = None

    @field_validator("symbols")
    @classmethod
    def _v(cls, v):
        out = [str(s).strip().zfill(6) for s in v]
        if any(not s.isdigit() for s in out):
            raise ValueError("非法股票代码")
        return out

    @field_validator("level")
    @classmethod
    def _lv(cls, v):
        if v not in {"R1", "R2", "R3", "R4", "R5"}:
            raise ValueError("level 必须是 R1-R5")
        return v


class AskRiskParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(..., description="向用户提出的问题（上下文感知措辞）")
    options: list[str] = Field(..., min_length=2, max_length=6,
                               description="2-6 个点选项")
    context: dict = Field(default_factory=dict, description="补充上下文")


class AdvisorTools:
    def __init__(self, market, optimizer):
        self.market = market
        self.optimizer = optimizer

    async def build_price_matrix(self, symbols: list[str], days: int = 500) -> pd.DataFrame:
        """标的池收盘价宽表（PyPortfolioOpt 吃价格 DataFrame）。"""
        frames = {}
        for sym in symbols:
            df = await self.market.get_kline_raw(sym, days)
            s = df.set_index("date")["close"].astype(float)
            frames[sym] = s
        prices = pd.DataFrame(frames).dropna()
        if prices.shape[0] < 60:
            raise ValueError(f"价格矩阵过短: {prices.shape[0]} 行")
        return prices

    async def portfolio_optimize(self, symbols: list[str], level: str, *,
                                 mode: str | None = None, auto_select: bool = False,
                                 risk_model: str = "ledoit_wolf",
                                 w_prev: dict | None = None,
                                 max_turnover: float | None = None,
                                 max_assets: int | None = None,
                                 portfolio_value: float | None = None,
                                 debate_consensus=None, include_drift: bool = False) -> dict:
        """优化器族 + 选择树 + 合规审查链 + 风险/换手/漂移诊断。

        默认（不传 mode 且 auto_select=False）严格保留旧 Markowitz 点位权重与前沿，
        仅附加诊断字段；传 mode 或 auto_select=True 时按选择树/指定 mode 生成点位。
        """
        from backend.quant.optimizer_modes import (
            BL_VIEWS_DISCLAIMER,
            SUPPORTED_MODES,
            optimize_portfolio,
            portfolio_metrics_for,
            risk_contributions,
            risk_covariance,
            rolling_weight_stability,
        )
        from backend.quant.optimizer_selection import (
            build_turnover_comparison,
            correlation_regime_for,
            select_optimizer,
            views_from_debate,
        )

        caps = {"R1": 0.0, "R2": 0.10, "R3": 0.35, "R4": 0.45, "R5": 0.50}
        singles = {"R1": 0.0, "R2": 0.10, "R3": 0.20, "R4": 0.25, "R5": 0.30}
        if level not in caps:
            raise ValueError(f"未知风险等级: {level}")
        corr_regime, corr_val = ("medium", 0.0)
        if level == "R1":
            sel_r1 = select_optimizer(level, max(1, len(symbols)), correlation="low")
            return {"ok": False, "reason": "R1 等级不配置股票（权益上限 0%）",
                    "hint": "建议货币基金/存款类资产（演示不涉及）",
                    "level": level, "selection_tree": sel_r1, "disclaimer": DISCLAIMER_TEXT}
        prices = await self.build_price_matrix(symbols)
        corr_regime, corr_val = correlation_regime_for(prices)
        views = views_from_debate(debate_consensus, list(prices.columns))
        selection = select_optimizer(
            level, len(prices.columns), corr_regime, has_views=bool(views),
            has_turnover_budget=(w_prev is not None and max_turnover is not None))

        frontier = self.optimizer.efficient_frontier(prices, level, caps[level], singles[level])
        explicit_mode = str(mode or "").strip()
        chosen: str | None = None
        if explicit_mode and explicit_mode != "auto":
            if explicit_mode not in SUPPORTED_MODES:
                raise ValueError(f"未知优化器模式 {explicit_mode!r}，可选 {SUPPORTED_MODES}")
            chosen = explicit_mode
        elif auto_select:
            chosen = str(selection["recommended_mode"])

        if chosen is None:
            raw_point = dict(frontier["point"]["weights"])
            opt_extra: dict = {}
            point_mode = str(frontier["point"].get("mode", "max_sharpe"))
        else:
            opt_res = optimize_portfolio(
                prices, level, caps[level], singles[level], mode=chosen,
                risk_model=risk_model, w_prev=w_prev, max_turnover=max_turnover,
                max_assets=max_assets, portfolio_value=portfolio_value,
                views=views or None)
            raw_point, opt_extra, point_mode = opt_res.weights, opt_res.extra, opt_res.mode

        point, defensive = _apply_defensive_sleeve(raw_point, level, caps)
        if chosen is None:
            ret, vol, sharpe = (frontier["point"]["ret"], frontier["point"]["vol"],
                                frontier["point"]["sharpe"])
        else:
            ret, vol, sharpe = portfolio_metrics_for(prices, point, risk_model)
        point_info = {"weights": point, "ret": ret, "vol": vol, "sharpe": sharpe,
                      "mode": point_mode, "level": level}
        portfolio = Portfolio(weights=point, disclaimer=DISCLAIMER_TEXT, defensive=defensive)
        violations = compliance_check(portfolio, level)
        tc = build_turnover_comparison(prices, level, caps[level], singles[level], point_mode,
                                       w_prev, point, opt_extra, risk_model=risk_model)
        rc = risk_contributions(point, risk_covariance(prices, risk_model))
        drift: dict = {}
        if include_drift:
            roll_mode = point_mode if point_mode in ("max_sharpe", "min_volatility", "hrp", "herc", "cvar") else "hrp"
            drift = rolling_weight_stability(prices, level, caps[level], singles[level],
                                             mode=roll_mode, risk_model=risk_model,
                                             views=(views or None) if roll_mode == "bl" else None)
            drift["rolling_mode"] = roll_mode
        return {
            "ok": not violations, "level": level, "mode": point_mode,
            "weights": point, "point": point_info,
            "frontier": frontier["frontier"], "tickers": frontier["tickers"],
            "defensive_sleeve": sorted(defensive),
            "compliance": [f"{v.rule}: {v.detail}" for v in violations],
            "selection_tree": {**selection, "correlation_value_measured": corr_val},
            "risk_model": risk_model, "turnover_comparison": tc, "turnover_comparison_note": tc["comparison_note"],
            "risk_contributions": rc, "rolling_stability": drift,
            "optimizer_extra": opt_extra,
            "views_disclaimer": (opt_extra.get("views_disclaimer", BL_VIEWS_DISCLAIMER)
                                 if point_mode == "bl" else ""),
            "disclaimer": DISCLAIMER_TEXT,
        }
