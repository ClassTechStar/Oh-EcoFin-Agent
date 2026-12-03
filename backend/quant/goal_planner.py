"""目标导向规划：养老/教育/购房现金流 + 固定种子蒙特卡洛。

仅用于教学模拟。模型采用几何布朗运动与对数财富递推；收益率是年化有效收益，
现金流在每个月/年的期末投入。不接入行情、不推荐具体证券，也不承诺收益。
"""

from __future__ import annotations

import math

import numpy as np

GOAL_LABELS = {
    "retirement": "养老",
    "education": "教育",
    "home_purchase": "购房",
}

#: 教学假设，不是历史收益预测；显式 expected_return/volatility 可覆盖。
RISK_ASSUMPTIONS = {
    "R1": {"label": "保守", "expected_return": 0.02, "volatility": 0.01},
    "R2": {"label": "稳健", "expected_return": 0.04, "volatility": 0.05},
    "R3": {"label": "平衡", "expected_return": 0.06, "volatility": 0.10},
    "R4": {"label": "成长", "expected_return": 0.08, "volatility": 0.15},
    "R5": {"label": "进取", "expected_return": 0.10, "volatility": 0.20},
}

DISCLAIMER = (
    "教学模拟非收益承诺：结果仅基于上述简化假设与随机抽样，未计入税费、通胀、"
    "交易成本及个人突发支出，不构成任何投资建议或收益保证。"
)

MAX_YEARS = 1000
MAX_SIMULATIONS = 100_000
_LOG_FLOAT_MAX = math.log(float(np.finfo(np.float64).max))

_GOAL_ALIASES = {
    "retirement": "retirement",
    "pension": "retirement",
    "养老": "retirement",
    "education": "education",
    "教育": "education",
    "home_purchase": "home_purchase",
    "house_purchase": "home_purchase",
    "housing": "home_purchase",
    "home": "home_purchase",
    "购房": "home_purchase",
}
_FREQUENCIES = {
    "monthly": 12,
    "month": 12,
    "每月": 12,
    "月": 12,
    "annual": 1,
    "yearly": 1,
    "year": 1,
    "每年": 1,
    "年": 1,
}
_RISK_ALIASES = {
    **{code.lower(): code for code in RISK_ASSUMPTIONS},
    "保守": "R1",
    "稳健": "R2",
    "平衡": "R3",
    "成长": "R4",
    "进取": "R5",
    "conservative": "R1",
    "balanced": "R3",
    "aggressive": "R5",
}
_GOAL_NOTES = {
    "retirement": "养老规划还需复核通胀、医疗支出及退休后的持续现金流。",
    "education": "教育金属于较刚性支出，应结合入学时间与学费调整预留流动性。",
    "home_purchase": "购房目标还需预留税费、装修、月供压力与应急资金。",
}


def _finite_number(value, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} 必须是有限数值，不能是布尔值")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{field} 必须是有限数值") from None
    if not math.isfinite(number):
        raise ValueError(f"{field} 必须是有限数值，不能为 NaN/Infinity")
    return number


def _integer(value, field: str, minimum: int, maximum: int) -> int:
    number = _finite_number(value, field)
    if not number.is_integer():
        raise ValueError(f"{field} 必须是整数")
    integer = int(number)
    if not minimum <= integer <= maximum:
        raise ValueError(f"{field} 必须在 [{minimum}, {maximum}] 范围内")
    return integer


def _positive(value, field: str) -> float:
    number = _finite_number(value, field)
    if number <= 0:
        raise ValueError(f"{field} 必须大于 0")
    return number


def _non_negative(value, field: str) -> float:
    number = _finite_number(value, field)
    if number < 0:
        raise ValueError(f"{field} 不能为负数")
    return number


def _normalize_goal(goal_type) -> str:
    key = str(goal_type).strip().lower()
    normalized = _GOAL_ALIASES.get(key)
    if normalized is None:
        raise ValueError(
            f"goal_type（目标类型）非法：{goal_type!r}；"
            "可选 retirement/education/home_purchase（养老/教育/购房）"
        )
    return normalized


def _normalize_frequency(frequency: str | None) -> tuple[str, int]:
    key = str(frequency).strip().lower()
    periods_per_year = _FREQUENCIES.get(key)
    if periods_per_year is None:
        raise ValueError(
            "contribution_frequency（现金流频率）必须明确为 monthly（每月）或 annual（每年）"
        )
    return ("monthly" if periods_per_year == 12 else "annual"), periods_per_year


def _normalize_risk(risk_level, risk_preference) -> str:
    if risk_preference is not None:
        if risk_level is not None:
            left = _RISK_ALIASES.get(str(risk_level).strip().lower())
            right = _RISK_ALIASES.get(str(risk_preference).strip().lower())
            if left != right:
                raise ValueError("risk_level 与 risk_preference 不能指定不同风险等级")
        risk_level = risk_preference
    if risk_level is None:
        return "R3"
    code = _RISK_ALIASES.get(str(risk_level).strip().lower())
    if code is None:
        raise ValueError(
            f"risk_level（风险偏好）非法：{risk_level!r}；可选 R1-R5 或保守/稳健/平衡/成长/进取"
        )
    return code


def _money_from_log(log_value: float) -> float:
    """将对数资产转回金额；超出 float64 时饱和到最大值，保证结果有限且有序。"""
    if log_value == -math.inf:
        return 0.0
    if log_value >= _LOG_FLOAT_MAX:
        return float(np.finfo(np.float64).max)
    try:
        return max(0.0, math.exp(log_value))
    except OverflowError:
        return float(np.finfo(np.float64).max)


def _advice(success_probability: float, periodic_contribution: float,
            risk_code: str, goal_type: str) -> tuple[str, list[str]]:
    suggestions = []
    if success_probability < 0.5:
        suggestions.append("当前假设下达标概率偏低，可优先考虑增加定期投入、延长期限或下调目标金额")
    elif success_probability < 0.8:
        suggestions.append("当前计划存在一定缺口风险，建议定期复盘并根据收入变化调整投入")
    else:
        suggestions.append("多数模拟情景可达标，但仍应保留应急资金并定期复核计划")
    if periodic_contribution == 0:
        suggestions.append("当前没有追加投入，目标达成主要依赖初始本金和投资收益")
    if risk_code in {"R4", "R5"}:
        suggestions.append("较高风险假设伴随更大波动，期限较近的刚性目标应谨慎评估回撤承受能力")
    suggestions.append(_GOAL_NOTES[goal_type])
    return "；".join(suggestions), suggestions


def plan_goal(
    goal_type: str,
    target_amount: float,
    years: int,
    initial_principal: float = 0.0,
    periodic_contribution: float = 0.0,
    contribution_frequency: str | None = None,
    risk_level: str | None = None,
    expected_return: float | None = None,
    volatility: float | None = None,
    seed: int = 42,
    n_simulations: int = 1000,
    *,
    risk_preference: str | None = None,
) -> dict:
    """运行目标规划蒙特卡洛。

    Args:
        goal_type: retirement/education/home_purchase，亦接受养老/教育/购房。
        target_amount: 期末目标金额（元），必须为有限正数。
        years: 规划年限，整数，范围 1-1000。
        initial_principal: 初始本金（元），有限非负数。
        periodic_contribution: 每期投入（元），有限非负数；频率必须明确。
        contribution_frequency: monthly（每月）或 annual（每年）。
        risk_level: R1-R5；缺省 R3。显式收益/波动可分别覆盖档内假设。
        expected_return: 年化有效收益（小数，如 0.06），必须 > -1 且有限。
        volatility: 年化波动率（小数），有限非负数。
        seed: 非负随机种子；使用独立 Generator，不改变 NumPy 全局随机状态。
        n_simulations: 模拟路径数，范围 1-100000。
        risk_preference: risk_level 的别名，二者不能冲突。

    Returns:
        可 JSON 序列化的 dict：success_probability、p10/p50/p90、累计投入、
        投入明细、assumptions、advice/suggestions 与 disclaimer。
    """
    goal = _normalize_goal(goal_type)
    target = _positive(target_amount, "target_amount（目标金额）")
    horizon = _integer(years, "years（年限）", 1, MAX_YEARS)
    initial = _non_negative(initial_principal, "initial_principal（初始本金）")
    contribution = _non_negative(
        periodic_contribution, "periodic_contribution（定期现金流）"
    )
    frequency, periods_per_year = _normalize_frequency(contribution_frequency)
    risk_code = _normalize_risk(risk_level, risk_preference)
    simulation_count = _integer(
        n_simulations, "n_simulations（模拟次数）", 1, MAX_SIMULATIONS
    )
    seed_value = _integer(seed, "seed（随机种子）", 0, 2**63 - 1)

    profile = RISK_ASSUMPTIONS[risk_code]
    annual_return = (
        profile["expected_return"] if expected_return is None
        else _finite_number(expected_return, "expected_return（年化收益假设）")
    )
    if annual_return <= -1:
        raise ValueError("expected_return（年化收益假设）必须大于 -1（即每年最多亏损 100%）")
    annual_volatility = (
        profile["volatility"] if volatility is None
        else _non_negative(volatility, "volatility（年化波动率）")
    )

    try:
        variance_is_finite = math.isfinite(annual_volatility**2)
    except OverflowError:
        variance_is_finite = False
    if not variance_is_finite:
        raise ValueError("volatility（年化波动率）过大，平方后超出可计算范围")

    period_count = horizon * periods_per_year
    try:
        periodic_total = contribution * period_count
        cumulative = math.fsum((initial, periodic_total))
    except OverflowError:
        raise ValueError("累计投入过大，超出可计算范围") from None
    if not math.isfinite(cumulative):
        raise ValueError("initial_principal 与定期现金流的累计投入必须为有限金额")

    # 对数财富避免连乘溢出；现金流通过 logaddexp 在每期期末加入。
    log_wealth = np.full(
        simulation_count,
        math.log(initial) if initial > 0 else -np.inf,
        dtype=np.float64,
    )
    log_cash = math.log(contribution) if contribution > 0 else -np.inf
    period_variance = annual_volatility**2 / periods_per_year
    period_volatility = annual_volatility / math.sqrt(periods_per_year)
    period_drift = (
        math.log1p(annual_return) / periods_per_year - 0.5 * period_variance
    )

    rng = np.random.default_rng(seed_value)
    for _ in range(period_count):
        if period_volatility == 0:
            growth = period_drift
        else:
            growth = period_drift + period_volatility * rng.standard_normal(
                simulation_count
            )
        log_wealth = np.logaddexp(log_wealth + growth, log_cash)

    log_target = math.log(target)
    success_probability = float(np.count_nonzero(log_wealth >= log_target))
    success_probability = round(success_probability / simulation_count, 6)
    if np.all(np.isneginf(log_wealth)):
        p10 = p50 = p90 = 0.0
        log_quantiles = np.full(3, -np.inf)
    else:
        log_quantiles = np.quantile(log_wealth, [0.10, 0.50, 0.90], method="linear")
        p10, p50, p90 = (_money_from_log(float(value)) for value in log_quantiles)
    advice, suggestions = _advice(success_probability, contribution, risk_code, goal)

    assumptions = {
        "model": "几何布朗运动 + 对数财富递推",
        "goal_type": goal,
        "years": horizon,
        "periods": period_count,
        "contribution_frequency": frequency,
        "periods_per_year": periods_per_year,
        "contribution_timing": "每期期末",
        "initial_principal": initial,
        "periodic_contribution": contribution,
        "target_amount": target,
        "expected_return": annual_return,
        "expected_return_convention": "年化有效收益",
        "volatility": annual_volatility,
        "risk_level": risk_code,
        "risk_label": profile["label"],
        "seed": seed_value,
        "n_simulations": simulation_count,
        "success_definition": "期末资产 >= 目标金额",
        "inflation_adjusted": False,
        "includes_taxes_fees": False,
        "overflow_saturated": bool(np.any(log_quantiles > _LOG_FLOAT_MAX)),
    }
    return {
        "goal_type": goal,
        "goal_label": GOAL_LABELS[goal],
        "target_amount": target,
        "success_probability": success_probability,
        "percentiles": {"p10": p10, "p50": p50, "p90": p90},
        "p10": p10,
        "p50": p50,
        "p90": p90,
        "initial_principal": initial,
        "periodic_contribution": contribution,
        "contribution_frequency": frequency,
        "contribution_count": period_count,
        "periodic_contributions_total": periodic_total,
        "cumulative_contributions": cumulative,
        "total_contributions": cumulative,
        "contributions": {
            "initial_principal": initial,
            "periodic_amount": contribution,
            "frequency": frequency,
            "count": period_count,
            "periodic_total": periodic_total,
            "total": cumulative,
        },
        "assumptions": assumptions,
        "advice": advice,
        "suggestions": suggestions,
        "disclaimer": DISCLAIMER,
    }


__all__ = ["GOAL_LABELS", "RISK_ASSUMPTIONS", "plan_goal"]
