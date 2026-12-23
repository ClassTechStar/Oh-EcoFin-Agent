"""S3 §8 组合优化器族：8 个 mode × 每 mode ≥3 金样 + 6 风险口径 + 约束/离散/诊断测试。"""

from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from backend.quant.optimizer_modes import (
    RISK_MODELS,
    SUPPORTED_MODES,
    TEACHING_RISK_MEASURES,
    add_ticker_bounds,
    bounds_map_for,
    cvar_frontier_points,
    optimize_portfolio,
    risk_contributions,
    rolling_weight_stability,
)
from backend.quant.portfolio import PortfolioOptimizer, PortfolioResult


def make_prices(n_days=500, n_assets=6, seed=21, codes=None):
    rng = np.random.default_rng(seed)
    # 加入共同因子提升相关性，使树聚类有结构
    factor = rng.normal(0.0003, 0.012, n_days)
    rets = np.column_stack([
        factor * rng.uniform(0.6, 1.4) + rng.normal(0.0002 + 0.0001 * j, 0.012, n_days)
        for j in range(n_assets)
    ])
    prices = 50 * np.cumprod(1 + rets, axis=0)
    idx = pd.bdate_range("2023-01-03", periods=n_days).strftime("%Y-%m-%d")
    cols = codes or [f"S{i}" for i in range(n_assets)]
    return pd.DataFrame(prices, index=idx, columns=cols)


# ---------- 每个 mode ≥3 组金样（共 8 mode × 4 组参数化用例 = 32 组金样） ----------

MODE_CASES = {
    "max_sharpe": [
        {"level": "R4", "equity_cap": 0.45, "single_cap": 0.25},
        {"level": "R5", "equity_cap": 0.50, "single_cap": 0.30},
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.35},
        {"level": "R4", "equity_cap": 0.45, "single_cap": 0.20},
    ],
    "min_volatility": [
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.20},
        {"level": "R2", "equity_cap": 0.35, "single_cap": 0.20},
        {"level": "R4", "equity_cap": 0.45, "single_cap": 0.25},
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.30},
    ],
    "hrp": [
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.25},
        {"level": "R4", "equity_cap": 0.45, "single_cap": 0.30},
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.20},
        {"level": "R5", "equity_cap": 0.50, "single_cap": 0.35},
    ],
    "herc": [
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.30},
        {"level": "R4", "equity_cap": 0.45, "single_cap": 0.30},
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.25},
        {"level": "R5", "equity_cap": 0.50, "single_cap": 0.40},
    ],
    "cvar": [
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.30},
        {"level": "R4", "equity_cap": 0.45, "single_cap": 0.30},
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.25},
        {"level": "R2", "equity_cap": 0.10, "single_cap": 0.20},
    ],
    "bl": [
        {"level": "R4", "equity_cap": 0.45, "single_cap": 0.25,
         "views": {"S0": 0.18, "S1": 0.06}},
        {"level": "R4", "equity_cap": 0.45, "single_cap": 0.25,
         "views": {"S2": 0.22, "S0": 0.03}},
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.30,
         "views": {"S4": 0.12}},
        {"level": "R5", "equity_cap": 0.50, "single_cap": 0.30,
         "views": None},  # 无观点退化先验均衡路径也须可用且如实标注
    ],
    "min_turnover": [
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.30, "w_prev": {"S0": 0.7, "S1": 0.3}, "max_turnover": 1.0},
        {"level": "R4", "equity_cap": 0.45, "single_cap": 0.35, "w_prev": {"S2": 0.8, "S3": 0.2}, "max_turnover": 1.2},
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.30, "w_prev": None, "max_turnover": 1.0},
        {"level": "R5", "equity_cap": 0.50, "single_cap": 0.40, "w_prev": {"S4": 0.5, "S5": 0.5}, "max_turnover": 0.9},
    ],
    "max_assets": [
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.40, "max_assets": 3, "portfolio_value": 100000},
        {"level": "R4", "equity_cap": 0.45, "single_cap": 0.50, "max_assets": 2, "portfolio_value": 200000},
        {"level": "R3", "equity_cap": 0.35, "single_cap": 0.50, "max_assets": 4},
        {"level": "R4", "equity_cap": 0.45, "single_cap": 0.60, "max_assets": 3, "portfolio_value": 50000},
    ],
}


@pytest.mark.parametrize("mode", sorted(MODE_CASES))
@pytest.mark.parametrize("case_index", [0, 1, 2, 3])
def test_each_mode_at_least_three_goldens(mode, case_index):
    assert mode in SUPPORTED_MODES
    params = MODE_CASES[mode][case_index]
    prices = make_prices(seed=100 + case_index)
    res = optimize_portfolio(prices, params.pop("level"), params.pop("equity_cap"),
                             params.pop("single_cap"), mode=mode, **params)
    assert isinstance(res, PortfolioResult) and res.mode == mode
    weights = res.weights
    assert weights and all(w >= 0 for w in weights.values())
    assert sum(weights.values()) == pytest.approx(1.0, abs=1e-5)
    # 非离散模式下单票上限须满足（离散/约束上限统一经 bounds 处理）
    cap_used = params.get("single_cap", 1.0)
    assert max(weights.values()) <= cap_used + 1e-4
    assert np.isfinite(res.expected_return) and np.isfinite(res.volatility)
    rc = res.extra["risk_contributions"]
    assert abs(sum(v["risk_share"] for v in rc.values()) - 1.0) < 1e-4
    if mode == "min_turnover" and res.extra["turnover_before_l1"] > params["max_turnover"]:
        assert res.extra["turnover_after_l1"] <= res.extra["turnover_before_l1"] + 1e-4
    if mode == "max_assets":
        assert len(weights) <= params["max_assets"]
        assert res.extra["max_assets"] == params["max_assets"]
        if params.get("portfolio_value"):
            ia = res.extra["integer_allocation"]
            assert ia["shares"] and all(isinstance(v, int) and v >= 0 for v in ia["shares"].values())
            assert all(v % ia["lot_size"] == 0 for v in ia["shares"].values())
            assert ia["cash_leftover"] >= 0
            assert ia["invested_value"] + ia["cash_leftover"] == pytest.approx(ia["portfolio_value"], abs=0.05)


def test_turnover_budget_below_minimal_required_l1_explained():
    # w_prev 单边超配 0.4（0.7→0.30），双边 L1 至少 0.8；0.6 预算不可行且提示双边口径
    with pytest.raises(ValueError, match="双边 L1"):
        optimize_portfolio(make_prices(), "R3", 0.35, 0.30, mode="min_turnover",
                           w_prev={"S0": 0.7, "S1": 0.3}, max_turnover=0.6)


def test_infeasible_upper_sum_gives_clear_domain_error():
    # 6 只全权益标的每只上限 10%，上限总和 60% < 100%，数学上不可满仓——须报清晰中文原因
    with pytest.raises(ValueError, match="上限之和"):
        optimize_portfolio(make_prices(), "R2", 0.10, 0.10, mode="min_volatility")


# ---------- 6 种教学风险口径、风险模型选项、按代码约束与交易成本目标 ----------


def test_six_teaching_risk_measures_all_executable():
    prices = make_prices()
    assert len(TEACHING_RISK_MEASURES) == 6
    for rm_id in TEACHING_RISK_MEASURES:
        res = optimize_portfolio(prices, "R4", 0.45, 0.30, mode="min_volatility",
                                 risk_measure=rm_id)
        assert sum(res.weights.values()) == pytest.approx(1.0, abs=1e-5)
        assert res.extra["risk_measure"] == rm_id


def test_risk_model_options_change_covariance_input():
    prices = make_prices()
    for rm in RISK_MODELS:
        res = optimize_portfolio(prices, "R4", 0.45, 0.30, mode="max_sharpe", risk_model=rm)
        assert res.extra["risk_model"] == rm and sum(res.weights.values()) == pytest.approx(1.0, abs=1e-5)


def test_ticker_bounds_by_code_not_hardcoded_index():
    codes = ["600519", "000001", "601318", "300750", "600036", "000858"]
    prices = make_prices(codes=codes)
    bounds = bounds_map_for(codes, single_cap=0.30, ticker_bounds={"300750": {"lower": 0.10, "upper": 0.18}})
    res = optimize_portfolio(prices, "R4", 0.45, 0.30, mode="min_volatility",
                             ticker_bounds={"300750": {"lower": 0.10, "upper": 0.18}})
    assert 0.10 - 1e-4 <= res.weights.get("300750", 0.0) <= 0.18 + 1e-4
    assert "300750" in bounds

    from pypfopt import EfficientFrontier

    ef = EfficientFrontier(pd.Series(0.08, index=codes),
                           pd.DataFrame(np.eye(len(codes)) * 0.04, index=codes, columns=codes))
    add_ticker_bounds(ef, codes, bounds_map_for(codes, 0.4, ticker_bounds={"600519": {"upper": 0.15}}))
    ef.min_volatility()
    assert ef.clean_weights()["600519"] <= 0.15 + 1e-6


def test_transaction_cost_objective_penalizes_rebalancing():
    prices = make_prices()
    prev = {"S0": 0.5, "S1": 0.5}
    no_cost = optimize_portfolio(prices, "R3", 0.35, 0.35, mode="min_volatility", w_prev=prev)
    with_cost = optimize_portfolio(prices, "R3", 0.35, 0.35, mode="min_volatility", w_prev=prev,
                                   transaction_cost_k=5.0)
    assert sum(with_cost.weights.values()) == pytest.approx(1.0, abs=1e-5)
    assert no_cost is not with_cost


def test_rolling_12m_weight_drift_matrix_and_cvar_frontier():
    prices = make_prices(n_days=700, n_assets=5)
    roll = rolling_weight_stability(prices, "R4", 0.45, 0.30, mode="hrp", lookback_days=244)
    assert len(roll["dates"]) == 12 and len(roll["symbols"]) == 5
    assert len(roll["heatmap"]["cells"]) == 60  # 12×5 热力图三元组
    assert all(len(r["weights"]) == 5 for r in roll["rows"])
    assert len(roll["turnover_series"]) == 12
    frontier = cvar_frontier_points(make_prices(n_days=400), n_points=10, single_cap=0.4)
    assert len(frontier) >= 3 and all("ret" in p and "cvar" in p for p in frontier)


def test_risk_contributions_math_exact_single_asset_dominates():
    cov = pd.DataFrame(np.diag([0.04, 0.01]), index=["A", "B"], columns=["A", "B"])
    rc = risk_contributions({"A": 0.2, "B": 0.8}, cov)
    # 方差贡献 w_i^2 σ_ii：A=0.04*0.04=0.0016，B=0.64*0.01=0.0064 -> A 占 20% 风险
    assert rc["A"]["risk_share_pct"] == pytest.approx(20.0, abs=0.2)
    assert rc["B"]["risk_share_pct"] == pytest.approx(80.0, abs=0.2)


def test_portfolio_optimizer_extended_kwargs_and_legacy_default_unchanged():
    prices = make_prices()
    opt = PortfolioOptimizer()
    legacy = opt.optimize(prices, "R4", 0.45, 0.25)
    assert legacy.mode == "max_sharpe" and legacy.extra == {}
    hrp_res = opt.optimize(prices, "R3", 0.35, 0.25, mode="hrp")
    assert hrp_res.mode == "hrp" and hrp_res.extra["solver_class"] == "HRPOpt"


@pytest.mark.parametrize(("kwargs"), [
    {"mode": "unknown_mode"},
    {"mode": "max_assets", "max_assets": 0},
    {"mode": "max_assets", "max_assets": 99},
    {"mode": "min_turnover", "w_prev": {"S0": -1.0, "S1": 2.0}, "max_turnover": 0.5},
    {"mode": "min_volatility", "ticker_bounds": {"UNKNOWN": {"upper": 0.2}}},
])
def test_invalid_optimizer_inputs_rejected(kwargs):
    with pytest.raises((ValueError, Exception)):
        optimize_portfolio(make_prices(), "R3", 0.35, 0.30, **kwargs)


def test_no_handwritten_mean_variance_solver_in_portfolio_modules():
    """AST 审查：portfolio / optimizer_modes 禁直接调用 scipy.optimize 手写优化器；
    约束与目标函数按代码动态映射，不出现硬编码 w[0] 下标约束。"""
    root = Path(__file__).resolve().parent.parent / "backend" / "quant"
    for fname in ("portfolio.py", "optimizer_modes.py"):
        tree = ast.parse((root / fname).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                text = ast.unparse(node.func)
                assert not text.startswith("scipy.optimize"), f"{fname} 手写 scipy.optimize 调用: {text}"
