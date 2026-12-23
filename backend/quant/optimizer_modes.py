"""组合优化器族扩展（方案 §8）：mode 优化、风险模型选项、6 种教学风险口径与风险诊断。

依赖纪律：
- 均值方差/CVaR/CDaR/半方差求解**一律走 PyPortfolioOpt**（`EfficientFrontier`、`EfficientCVaR`、
  `EfficientCDaR`、`EfficientSemivariance`），离散整手走 `DiscreteAllocation`；
- 协方差与风险模型走 `pypfopt.risk_models`（默认 Ledoit-Wolf），不手写协方差矩阵估计；
- HRP 用 pypfopt `HRPOpt`；HERC 按 Riskfolio HERC 思路做本地 B 级形态（相关距离 Ward 树 +
  树节点两子簇等风险贡献 `w_L=1/σ_L/(1/σ_L+1/σ_R)` 递归分配，协方差仍取 pypfopt risk_models）；
- 所有约束通过 `add_ticker_bounds` 按**标的代码**映射索引，不写死 `w[0]` 下标。
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from backend.quant.portfolio import (
    RISK_FREE,
    TRADING_DAYS,
    PortfolioResult,
    _assert_prices,
)

SUPPORTED_MODES = (
    "max_sharpe", "min_volatility", "hrp", "herc", "cvar", "bl", "min_turnover", "max_assets",
)
RISK_MODELS = ("ledoit_wolf", "sample", "shrunk_covariance", "oracle_approximating", "exponential")
BL_RISK_AVERSION = 2.5
BL_VIEWS_DISCLAIMER = "观点来自课堂辩论"
DEFAULT_MAX_TURNOVER = 0.30
MIN_WEIGHT = 1e-4

#: 教学开放的 6 种风险建模口径（全部有真实可执行 pypfopt 路径，不宣称覆盖 Riskfolio 28 种）
TEACHING_RISK_MEASURES: dict[str, dict[str, str]] = {
    "variance": {"label": "方差 / 波动率", "handler": "frontier"},
    "semivariance": {"label": "下行半方差", "handler": "semivariance"},
    "cvar": {"label": "条件在险价值（CVaR 尾部损失）", "handler": "cvar"},
    "cdar": {"label": "条件回撤（CDaR 尾部回撤）", "handler": "cdar"},
    "hierarchical": {"label": "层次风险分散（HRP/HERC）", "handler": "hrp"},
    "posterior_bl": {"label": "观点后验风险分布（BL）", "handler": "bl"},
}

RISK_MODEL_DESCRIPTIONS = {
    "ledoit_wolf": "Ledoit-Wolf 收缩协方差（默认防病态）",
    "sample": "样本协方差（无收缩，适合样本充足对比教学）",
    "shrunk_covariance": "常数相关收缩（shrunk_covariance）",
    "oracle_approximating": "Oracle Approximating 收缩",
    "exponential": "指数加权协方差（exp_cov，近期权重更高）",
}


def risk_covariance(prices: pd.DataFrame, risk_model: str = "ledoit_wolf") -> pd.DataFrame:
    from pypfopt import risk_models

    if risk_model not in RISK_MODELS:
        raise ValueError(f"未知风险模型 {risk_model!r}，可选 {RISK_MODELS}")
    if risk_model == "ledoit_wolf":
        return risk_models.CovarianceShrinkage(prices, returns_data=False).ledoit_wolf()
    if risk_model == "shrunk_covariance":
        return risk_models.CovarianceShrinkage(prices, returns_data=False).shrunk_covariance()
    if risk_model == "oracle_approximating":
        return risk_models.CovarianceShrinkage(prices, returns_data=False).oracle_approximating()
    if risk_model == "exponential":
        return risk_models.exp_cov(prices, frequency=TRADING_DAYS)
    return risk_models.sample_cov(prices, frequency=TRADING_DAYS)


def expected_mu(prices: pd.DataFrame) -> pd.Series:
    from pypfopt import expected_returns

    return expected_returns.mean_historical_return(prices, frequency=TRADING_DAYS)


def bounds_map_for(tickers: list[str], single_cap: float,
                   equity_symbols: list[str] | None = None,
                   ticker_bounds: dict[str, dict] | None = None) -> dict[str, dict[str, float]]:
    """按标的代码构造上下界映射（越界代码在调用 add_ticker_bounds 时报错）。"""
    equity_set = set(equity_symbols) if equity_symbols is not None else set(tickers)
    out = {}
    for t in tickers:
        out[t] = {"lower": 0.0, "upper": float(single_cap if t in equity_set else 1.0)}
    for code, item in (ticker_bounds or {}).items():
        if code not in out:
            raise ValueError(f"ticker_bounds 含不在候选池中的代码: {code}")
        lo = float(item.get("lower", out[code]["lower"]))
        hi = float(item.get("upper", out[code]["upper"]))
        if not (0.0 <= lo <= hi <= 1.0):
            raise ValueError(f"代码 {code} 权重上下界非法: [{lo}, {hi}]")
        out[code] = {"lower": lo, "upper": hi}
    return out


def add_ticker_bounds(ef, tickers: list[str], bounds: dict[str, dict[str, float]]) -> None:
    """按代码字符串查表索引并注册约束（禁在调用方写死 `w[0]`）。"""
    index_of = {code: i for i, code in enumerate(tickers)}
    for code, b in bounds.items():
        if code not in index_of:
            raise ValueError(f"约束标的代码不在组合池内: {code}")
        idx = index_of[code]
        lo, hi = float(b.get("lower", 0.0)), float(b.get("upper", 1.0))
        if lo > 1e-9:
            ef.add_constraint(lambda w, i=idx, v=lo: w[i] >= v)
        if hi < 1.0 - 1e-9:
            ef.add_constraint(lambda w, i=idx, u=hi: w[i] <= u)


def _add_common_constraints(ef, tickers: list[str], bounds: dict, w_prev_vec: np.ndarray | None,
                            max_turnover: float | None, transaction_cost_k: float) -> None:
    import cvxpy as cp
    from pypfopt import objective_functions

    add_ticker_bounds(ef, tickers, bounds)
    if max_turnover is not None:
        mt = float(max_turnover)
        if mt < 0.0 or not math.isfinite(mt):
            raise ValueError(f"max_turnover 非法: {max_turnover}")
        prev = w_prev_vec if w_prev_vec is not None else np.full(len(tickers), 1.0 / len(tickers))
        ef.add_constraint(lambda w, p=prev, limit=mt: cp.norm(w - p, 1) <= limit)
    if transaction_cost_k and transaction_cost_k > 0:
        if w_prev_vec is None:
            raise ValueError("启用 transaction_cost_k 目标必须提供 w_prev 持仓权重")
        ef.add_objective(objective_functions.transaction_cost, w_prev=w_prev_vec, k=float(transaction_cost_k))


def _prev_vector(w_prev: dict[str, float] | None, tickers: list[str]) -> np.ndarray | None:
    if w_prev is None:
        return None
    vals = np.array([float(w_prev.get(t, 0.0)) for t in tickers], dtype=float)
    if not np.all(np.isfinite(vals)) or np.any(vals < -1e-9):
        raise ValueError("w_prev 权重必须为非负有限数值")
    total = float(vals.sum())
    if total <= 0:
        raise ValueError("w_prev 权重之和必须大于 0")
    return vals / total


def _water_filling(weights: dict[str, float], bounds: dict[str, dict[str, float]]) -> dict[str, float]:
    """确定性上限投影（water-filling）：超上限资产固定在上限，余量按权重比例分给未饱和资产。"""
    tickers = list(weights)
    w = {t: max(0.0, float(weights.get(t, 0.0))) for t in tickers}
    fixed: set[str] = set()
    for _ in range(len(tickers) + 2):
        saturated = [t for t in tickers if t not in fixed and w[t] > float(bounds[t]["upper"]) + 1e-12]
        if not saturated:
            break
        for t in saturated:
            w[t] = float(bounds[t]["upper"])
            fixed.add(t)
        free = [t for t in tickers if t not in fixed]
        room = 1.0 - sum(w[t] for t in fixed)
        if not free:
            break
        free_total = sum(w[t] for t in free)
        for t in free:
            w[t] = (room * w[t] / free_total) if free_total > 0 else room / len(free)
    total = sum(w.values()) or 1.0
    return {t: w[t] / total for t in tickers}


def _clean_normalize(weights: dict[str, float], tickers: list[str],
                     bounds: dict[str, dict[str, float]]) -> dict[str, float]:
    filtered = {t: (float(weights.get(t, 0.0)) if float(weights.get(t, 0.0)) >= MIN_WEIGHT else 0.0)
                for t in tickers}
    pos_total = sum(filtered.values())
    if pos_total <= 0:
        raise ValueError("优化结果所有权重均被清零（约束可能过紧）")
    pre = {t: filtered[t] / pos_total for t in tickers}
    capped = _water_filling(pre, bounds) if any(
        pre[t] > float(bounds[t]["upper"]) + 1e-6 for t in tickers) else pre
    rounded = {t: round(max(0.0, w), 6) for t, w in capped.items() if w > 0}
    diff = round(1.0 - sum(rounded.values()), 6)
    if rounded and abs(diff) > 0:
        top = max(rounded, key=lambda k: rounded[k])
        rounded[top] = round(rounded[top] + diff, 6)
    return rounded


def _full_weights(weights: dict[str, float], tickers: list[str]) -> dict[str, float]:
    return {t: float(weights.get(t, 0.0)) for t in tickers}


def _perf(mu: pd.Series, S: pd.DataFrame, weights: dict[str, float],
          tickers: list[str]) -> tuple[float, float, float]:
    from pypfopt.base_optimizer import portfolio_performance

    ret, vol, sharpe = portfolio_performance(_full_weights(weights, tickers), mu, S,
                                             verbose=False, risk_free_rate=RISK_FREE)
    return round(float(ret), 4), round(float(vol), 4), round(float(sharpe), 3)


def _new_ef(mu: pd.Series, S: pd.DataFrame, bounds: dict[str, dict[str, float]]):
    from pypfopt import EfficientFrontier

    max_hi = max(float(v["upper"]) for v in bounds.values())
    sum_upper = sum(min(1.0, float(v["upper"])) for v in bounds.values())
    sum_lower = sum(float(v.get("lower", 0.0)) for v in bounds.values())
    if sum_upper < 1.0 - 1e-6:
        raise ValueError(
            f"各标的权重上限之和仅 {sum_upper:.2%}（<100%），满仓组合不可行；"
            "请放宽单票上限、扩大标的池或补充现金/债券类标的后重试")
    if sum_lower > 1.0 + 1e-6:
        raise ValueError(f"各标的权重下限之和 {sum_lower:.2%} 超过 100%，组合约束不可行")
    return EfficientFrontier(mu, S, weight_bounds=(0.0, min(1.0, max_hi)))


def _select_subset(mu: pd.Series, S: pd.DataFrame, tickers: list[str],
                   max_assets: int) -> tuple[list[str], pd.Series, pd.DataFrame]:
    if max_assets is None:
        raise ValueError("mode=max_assets 必须提供 max_assets（正整数上限）")
    k = int(max_assets)
    if k < 1 or k > len(tickers):
        raise ValueError(f"max_assets={k} 须在 [1, 标的数 {len(tickers)}] 内")
    scores = (mu / np.sqrt(np.diag(S.values))).to_dict()
    chosen = sorted(tickers, key=lambda t: (-float(scores.get(t, 0.0)), t))[:k]
    return chosen, mu.loc[chosen], S.loc[chosen, chosen]


def _turnover_l1(w_a: dict[str, float], w_b: dict[str, float], tickers: list[str] | None = None) -> float:
    """双边 L1：在持仓键集并集上求和（含防御兜底仓 511010，绝不漏掉某向量独有的标的）。"""
    keys = sorted(set(w_a) | set(w_b)) if tickers is None else sorted(set(tickers) | set(w_a) | set(w_b))
    return round(float(sum(abs(float(w_a.get(t, 0.0)) - float(w_b.get(t, 0.0))) for t in keys)), 6)


def _solve_frontier(base_mode: str, mu: pd.Series, S: pd.DataFrame, tickers: list[str],
                    bounds: dict, w_prev_vec: np.ndarray | None, max_turnover: float | None,
                    transaction_cost_k: float) -> dict:
    ef = _new_ef(mu, S, bounds)
    _add_common_constraints(ef, tickers, bounds, w_prev_vec, max_turnover, transaction_cost_k)
    if base_mode == "max_sharpe":
        ef.max_sharpe(risk_free_rate=RISK_FREE)
    else:
        ef.min_volatility()
    return ef.clean_weights(cutoff=0.0)


def _run_max_sharpe(ctx: dict) -> tuple[dict, float, float, float, dict]:
    w = _solve_frontier("max_sharpe", ctx["mu"], ctx["S"], ctx["tickers"], ctx["bounds"],
                        ctx["w_prev_vec"], ctx["max_turnover"], ctx["transaction_cost_k"])
    clean = _clean_normalize(w, ctx["tickers"], ctx["bounds"])
    ret, vol, sharpe = _perf(ctx["mu"], ctx["S"], clean, ctx["tickers"])
    return clean, ret, vol, sharpe, {}


def _run_min_volatility(ctx: dict) -> tuple[dict, float, float, float, dict]:
    w = _solve_frontier("min_volatility", ctx["mu"], ctx["S"], ctx["tickers"], ctx["bounds"],
                        ctx["w_prev_vec"], ctx["max_turnover"], ctx["transaction_cost_k"])
    clean = _clean_normalize(w, ctx["tickers"], ctx["bounds"])
    ret, vol, sharpe = _perf(ctx["mu"], ctx["S"], clean, ctx["tickers"])
    return clean, ret, vol, sharpe, {}


def _min_required_l1(prev: np.ndarray, bounds: dict[str, dict[str, float]], tickers: list[str]) -> float:
    """由上下界决定的最小双边 L1 距离下界：2 × Σ max(0, prev-upper, lower-prev)（满仓等和推论）。"""
    one_side_min = sum(
        max(0.0, float(prev[i]) - float(bounds[t]["upper"]), float(bounds[t].get("lower", 0.0)) - float(prev[i]))
        for i, t in enumerate(tickers)
    )
    return round(2.0 * one_side_min, 6)


def _run_min_turnover(ctx: dict) -> tuple[dict, float, float, float, dict]:
    prev = ctx["w_prev_vec"]
    if prev is None:
        prev = np.full(len(ctx["tickers"]), 1.0 / len(ctx["tickers"]))
        prev_source = "equal_weight_default"
    else:
        prev_source = "user"
    max_to = ctx["max_turnover"] if ctx["max_turnover"] is not None else DEFAULT_MAX_TURNOVER
    min_l1 = _min_required_l1(prev, ctx["bounds"], ctx["tickers"])
    if max_to < min_l1 - 1e-6:
        raise ValueError(
            f"换手预算不足：当前持仓为满足单票/权重上下界至少需要双边 L1 变动 {min_l1:.1%}"
            f"（约单边换手 {min_l1 / 2:.1%}），但设定 max_turnover={float(max_to):.1%}"
            f"（双边 L1 口径，约单边上限 {float(max_to) / 2:.1%}）；请放宽 max_turnover")
    base_mode = ctx.get("base_mode") or ("max_sharpe" if ctx["level"] in ("R4", "R5") else "min_volatility")
    try:
        base_w = _solve_frontier(base_mode, ctx["mu"], ctx["S"], ctx["tickers"],
                                 ctx["bounds"], None, None, 0.0)
    except Exception:
        base_w = {t: float(prev[i]) for i, t in enumerate(ctx["tickers"])}
    prev_dict = {t: float(prev[i]) for i, t in enumerate(ctx["tickers"])}
    l1_before = _turnover_l1(prev_dict, base_w, ctx["tickers"])
    try:
        w = _solve_frontier(base_mode, ctx["mu"], ctx["S"], ctx["tickers"], ctx["bounds"],
                            prev, max_to, ctx["transaction_cost_k"])
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"换手约束不可行（max_turnover={max_to} 与单票/权重约束冲突）: {type(e).__name__}") from e
    clean = _clean_normalize(w, ctx["tickers"], ctx["bounds"])
    ret, vol, sharpe = _perf(ctx["mu"], ctx["S"], clean, ctx["tickers"])
    l1_after = _turnover_l1(prev_dict, clean)
    extra = {
        "w_prev_source": prev_source, "base_mode": base_mode,
        "turnover_before_l1": l1_before, "turnover_after_l1": l1_after,
        "turnover_one_side_before": round(l1_before / 2, 6),
        "turnover_one_side_after": round(l1_after / 2, 6),
        "max_turnover": float(max_to), "turnover_reduced": bool(l1_after <= l1_before + 1e-4),
        "turnover_unit_note": "max_turnover 为双边 L1（Σ|Δw|）上限，单边换手率约为一半",
        "min_required_l1_from_bounds": min_l1,
    }
    return clean, ret, vol, sharpe, extra


def _run_max_assets(ctx: dict) -> tuple[dict, float, float, float, dict]:
    chosen, mu_sub, S_sub = _select_subset(ctx["mu"], ctx["S"], ctx["tickers"], ctx["max_assets"])
    sub_bounds = {t: dict(ctx["bounds"][t]) for t in chosen}
    base_mode = ctx.get("base_mode") or ("max_sharpe" if ctx["level"] in ("R4", "R5") else "min_volatility")
    w_sub = _solve_frontier(base_mode, mu_sub, S_sub, chosen, sub_bounds, None, None, 0.0)
    clean_sub = _clean_normalize(w_sub, chosen, sub_bounds)
    # 返回给调用方的 weights 只含入选且正权重标的；未入选标的权重为 0 不混入键集合
    full_on_pool = {t: float(clean_sub.get(t, 0.0)) for t in ctx["tickers"]}
    ret, vol, sharpe = _perf(ctx["mu"], ctx["S"], full_on_pool, ctx["tickers"])
    integer: dict[str, Any] = {}
    if ctx.get("portfolio_value"):
        from pypfopt.discrete_allocation import DiscreteAllocation

        value = float(ctx["portfolio_value"])
        latest = ctx["prices"].iloc[-1]
        da = DiscreteAllocation(clean_sub, latest.loc[chosen], total_portfolio_value=value)
        if ctx.get("discrete_method", "greedy") == "lp":
            raw_shares, _ = da.lp_portfolio()
        else:
            raw_shares, _ = da.greedy_portfolio(reinvest=False)
        lot = max(1, int(ctx.get("lot_size", 100)))
        shares = {t: int((int(raw_shares.get(t, 0)) // lot) * lot) for t in chosen}
        invested = sum(float(shares[t]) * float(latest[t]) for t in chosen)
        leftover = max(0.0, value - invested)
        integer = {
            "shares": shares, "lot_size": lot, "lot_enforced": True,
            "cash_leftover": round(leftover, 2), "invested_value": round(invested, 2),
            "portfolio_value": value,
            "lot_note": "先经 pypfopt DiscreteAllocation 求股数，再向下取整到 lot_size 整数倍（A股默认100股/手）",
        }
    extra = {
        "max_assets": int(ctx["max_assets"]), "selected_tickers": chosen,
        "selection_rule": "按 mu/sqrt(diag(S)) 风险调整得分选前 max_assets 子集，再用 pypfopt EF 求解",
        "integer_allocation": integer, "lot_size": ctx.get("lot_size", 100),
    }
    return clean_sub, ret, vol, sharpe, extra


def _run_cvar(ctx: dict) -> tuple[dict, float, float, float, dict]:
    from pypfopt.efficient_frontier import EfficientCVaR

    tickers = ctx["tickers"]
    ef = EfficientCVaR(ctx["mu"], ctx["returns_df"][tickers], beta=float(ctx.get("beta") or 0.95),
                       weight_bounds=(0.0, 1.0))
    _add_common_constraints(ef, tickers, ctx["bounds"], ctx["w_prev_vec"], ctx["max_turnover"],
                            ctx["transaction_cost_k"])
    ef.min_cvar()
    clean = _clean_normalize(ef.clean_weights(cutoff=0.0), tickers, ctx["bounds"])
    ret, vol, sharpe = _perf(ctx["mu"], ctx["S"], clean, tickers)
    _, cvar_val = ef.portfolio_performance(verbose=False)
    extra = {"beta": float(ctx.get("beta") or 0.95), "cvar_value": round(float(cvar_val), 6),
             "cvar_scope": "pypfopt EfficientCVaR 年化历史收益分布 CVaR 口径"}
    return clean, ret, vol, sharpe, extra


def _hierarchical_order(S: pd.DataFrame) -> tuple[list[int], Any]:
    from pypfopt import risk_models
    from scipy.cluster.hierarchy import leaves_list, linkage, to_tree
    from scipy.spatial.distance import squareform

    corr = risk_models.cov_to_corr(S).values
    corr = np.clip(np.nan_to_num(corr, nan=0.0), -1.0, 1.0)
    np.fill_diagonal(corr, 1.0)
    dist = np.sqrt(np.clip(0.5 * (1.0 - corr), 0.0, None))
    condensed = squareform(dist, checks=False)
    Z = linkage(condensed, method="ward")
    root = to_tree(Z)
    order = [int(i) for i in leaves_list(Z)]
    return order, root


def _leaf_indices(node) -> list[int]:
    if node.is_leaf():
        return [int(node.id)]
    return _leaf_indices(node.get_left()) + _leaf_indices(node.get_right())


def _herc_node_weights(node, rets: np.ndarray) -> dict[int, float]:
    """递归二叉树分配：每个内部节点在两子簇组合间按等风险贡献（即反波动率）分配预算。"""
    from pypfopt import risk_models

    if node.is_leaf():
        return {int(node.id): 1.0}
    left_node, right_node = node.get_left(), node.get_right()
    lw = _herc_node_weights(left_node, rets)
    rw = _herc_node_weights(right_node, rets)
    left_cols, right_cols = _leaf_indices(left_node), _leaf_indices(right_node)
    r_left = rets[:, left_cols] @ np.array([lw[c] for c in left_cols])
    r_right = rets[:, right_cols] @ np.array([rw[c] for c in right_cols])
    df_pair = pd.DataFrame({"L": r_left, "R": r_right})
    cov_pair = risk_models.sample_cov(df_pair, frequency=1)
    vol_l = max(float(np.sqrt(max(cov_pair.loc["L", "L"], 1e-18))), 1e-9)
    vol_r = max(float(np.sqrt(max(cov_pair.loc["R", "R"], 1e-18))), 1e-9)
    inv_l, inv_r = 1.0 / vol_l, 1.0 / vol_r
    u_left = inv_l / (inv_l + inv_r)
    combined = {c: u_left * w for c, w in lw.items()}
    for c, w in rw.items():
        combined[c] = combined.get(c, 0.0) + (1.0 - u_left) * w
    return combined


def _run_hrp(ctx: dict) -> tuple[dict, float, float, float, dict]:
    from pypfopt.hierarchical_portfolio import HRPOpt

    hpo = HRPOpt(cov_matrix=ctx["S"])
    raw = dict(hpo.optimize(linkage_method=str(ctx.get("linkage") or "single")))
    clean = _clean_normalize(raw, ctx["tickers"], ctx["bounds"])
    ret, vol, sharpe = _perf(ctx["mu"], ctx["S"], clean, ctx["tickers"])
    return clean, ret, vol, sharpe, {"linkage": ctx.get("linkage") or "single", "solver_class": "HRPOpt"}


def _run_herc(ctx: dict) -> tuple[dict, float, float, float, dict]:
    tickers = ctx["tickers"]
    try:
        _, root = _hierarchical_order(ctx["S"])
    except ImportError as e:
        raise ValueError("HERC 需要 scipy 层次聚类，当前运行环境不可用") from e
    rets = ctx["returns_df"][tickers].to_numpy(dtype=float)
    raw_idx = _herc_node_weights(root, rets)
    raw = {t: raw_idx.get(i, 0.0) for i, t in enumerate(tickers)}
    clean = _clean_normalize(raw, tickers, ctx["bounds"])
    ret, vol, sharpe = _perf(ctx["mu"], ctx["S"], clean, tickers)
    return clean, ret, vol, sharpe, {
        "solver_class": "local_herc_hierarchical_erc", "linkage": "ward",
        "method_note": "Riskfolio HERC 思路本地 B 级实现：相关距离 Ward 二叉树 + 节点两子簇等风险贡献分配",
    }


def _run_bl(ctx: dict) -> tuple[dict, float, float, float, dict]:
    from pypfopt.black_litterman import BlackLittermanModel, market_implied_prior_returns

    tickers = ctx["tickers"]
    S = ctx["S"]
    n = len(tickers)
    market_caps = pd.Series(1.0, index=tickers)  # 等市值 -> 等权市场组合
    pi = market_implied_prior_returns(market_caps, BL_RISK_AVERSION, S)
    raw_views = ctx.get("views")
    extra: dict[str, Any] = {"risk_aversion": BL_RISK_AVERSION, "prior_returns": pi.round(6).to_dict()}
    if raw_views:
        if "P" in raw_views and "Q" in raw_views:
            P = np.asarray(raw_views["P"], dtype=float)
            Q = np.asarray(raw_views["Q"], dtype=float)
            conf = raw_views.get("view_confidences")
            view_tickers = list(raw_views.get("view_tickers") or tickers)
        else:
            view_tickers = [t for t in tickers if t in raw_views]
            P = np.zeros((len(view_tickers), n), dtype=float)
            for row, t in enumerate(view_tickers):
                P[row, tickers.index(t)] = 1.0
            Q = np.array([float(raw_views[t]) for t in view_tickers], dtype=float)
            conf = None
        view_labels = [str(x) for x in raw_views.get("view_labels", [])] if isinstance(raw_views, dict) else []
        blm = BlackLittermanModel(S, pi=pi, P=P, Q=Q,
                                  omega=raw_views.get("omega") if isinstance(raw_views, dict) else None,
                                  view_confidences=conf, risk_aversion=BL_RISK_AVERSION)
        mu_use, S_use = blm.bl_returns(), blm.bl_cov()
        extra.update({"posterior_returns": mu_use.round(6).to_dict(), "P": P.round(4).tolist(),
                      "Q": Q.round(6).tolist(), "view_tickers": view_tickers,
                      "view_labels": view_labels, "views_source": raw_views.get("source", "provided_views")
                      if isinstance(raw_views, dict) else "provided_views"})
    else:
        mu_use, S_use = pi, S  # 无观点时退化为先验均衡收益输入 EF（如实标注）
        extra.update({"posterior_returns": pi.round(6).to_dict(), "views_source": "prior_equilibrium_no_views"})
    ef = _new_ef(mu_use, S_use, ctx["bounds"])
    _add_common_constraints(ef, tickers, ctx["bounds"], ctx["w_prev_vec"], ctx["max_turnover"],
                            ctx["transaction_cost_k"])
    ef.max_sharpe(risk_free_rate=RISK_FREE)
    clean = _clean_normalize(ef.clean_weights(cutoff=0.0), tickers, ctx["bounds"])
    ret, vol, sharpe = _perf(mu_use, S_use, clean, tickers)
    extra["views_disclaimer"] = (
        BL_VIEWS_DISCLAIMER if raw_views
        else "未提供课堂辩论观点，BL 使用先验均衡收益（非观点驱动）"
    )
    return clean, ret, vol, sharpe, extra


def _run_tail_measure(ctx: dict) -> tuple[dict, float, float, float, dict]:
    from pypfopt.efficient_frontier import EfficientCDaR, EfficientSemivariance

    measure = ctx["risk_measure"]
    tickers = ctx["tickers"]
    if measure == "semivariance":
        ef = EfficientSemivariance(ctx["mu"], ctx["returns_df"][tickers], frequency=TRADING_DAYS,
                                   weight_bounds=(0.0, 1.0))
        solve = ef.min_semivariance
    else:
        ef = EfficientCDaR(ctx["mu"], ctx["returns_df"][tickers], beta=float(ctx.get("beta") or 0.95),
                           weight_bounds=(0.0, 1.0))
        solve = ef.min_cdar
    _add_common_constraints(ef, tickers, ctx["bounds"], ctx["w_prev_vec"], ctx["max_turnover"],
                            ctx["transaction_cost_k"])
    solve()
    clean = _clean_normalize(ef.clean_weights(cutoff=0.0), tickers, ctx["bounds"])
    ret, vol, sharpe = _perf(ctx["mu"], ctx["S"], clean, tickers)
    return clean, ret, vol, sharpe, {"risk_measure_label": TEACHING_RISK_MEASURES[measure]["label"]}


_DISPATCH = {
    "max_sharpe": _run_max_sharpe, "min_volatility": _run_min_volatility,
    "min_turnover": _run_min_turnover, "max_assets": _run_max_assets,
    "cvar": _run_cvar, "hrp": _run_hrp, "herc": _run_herc, "bl": _run_bl,
}


def _resolve_mode_for_risk_measure(risk_measure: str | None, mode: str) -> str | None:
    """若指定了 6 种教学风险口径，返回其对应执行分支（优先显式 mode 的特殊约束）。"""
    if risk_measure is None:
        return None
    if risk_measure not in TEACHING_RISK_MEASURES:
        raise ValueError(f"未知风险口径 {risk_measure!r}，教学只开放 6 种: {tuple(TEACHING_RISK_MEASURES)}")
    handler = TEACHING_RISK_MEASURES[risk_measure]["handler"]
    if handler in ("semivariance", "cdar"):
        return f"tail:{handler}"
    if handler in ("cvar", "bl", "hrp"):
        return {"cvar": "cvar", "bl": "bl", "hrp": "hrp"}[handler]
    return mode if mode in SUPPORTED_MODES else "min_volatility"


def optimize_portfolio(prices: pd.DataFrame, level: str, equity_cap: float, single_cap: float,
                       *, mode: str = "min_volatility", equity_symbols: list[str] | None = None,
                       risk_model: str = "ledoit_wolf", risk_measure: str | None = None,
                       w_prev: dict[str, float] | None = None, max_turnover: float | None = None,
                       max_assets: int | None = None, portfolio_value: float | None = None,
                       views: dict | None = None, ticker_bounds: dict[str, dict] | None = None,
                       transaction_cost_k: float = 0.0, beta: float = 0.95,
                       linkage: str = "single", base_mode: str | None = None,
                       discrete_method: str = "greedy", lot_size: int = 100) -> PortfolioResult:
    """扩展优化统一入口：返回带完整诊断的 `PortfolioResult`（`.extra` 存风险模型/换手/离散/观点等）。"""
    _assert_prices(prices)
    _resolve_mode_for_risk_measure(risk_measure, mode)  # 先校验 risk_measure 合法性
    prices = prices.sort_index()
    tickers = list(prices.columns)
    mu = expected_mu(prices)
    S = risk_covariance(prices, risk_model)
    bounds = bounds_map_for(tickers, single_cap, equity_symbols, ticker_bounds)
    w_prev_vec = _prev_vector(w_prev, tickers)
    returns_df = prices.pct_change().dropna()
    ctx = {
        "prices": prices, "level": level, "tickers": tickers, "mu": mu, "S": S,
        "returns_df": returns_df, "bounds": bounds, "w_prev_vec": w_prev_vec,
        "max_turnover": max_turnover, "transaction_cost_k": float(transaction_cost_k or 0.0),
        "max_assets": max_assets, "portfolio_value": portfolio_value, "views": views,
        "beta": beta, "linkage": linkage, "base_mode": base_mode,
        "discrete_method": discrete_method, "lot_size": lot_size,
    }
    special = _resolve_mode_for_risk_measure(risk_measure, mode)
    risk_measure_id = risk_measure
    if risk_measure_id is None:
        default_rm = {"cvar": "cvar", "hrp": "hierarchical", "herc": "hierarchical",
                      "bl": "posterior_bl", "min_volatility": "variance", "max_sharpe": "variance"}
        risk_measure_id = default_rm.get(mode, "mode_default")
    if special and special.startswith("tail:"):
        ctx["risk_measure"] = special.split(":", 1)[1]
        raw_w, ret, vol, sharpe, extra = _run_tail_measure(ctx)
        effective_mode = mode if mode in ("min_turnover",) else special.split(":", 1)[1]
    else:
        run_mode = special or mode
        if run_mode not in _DISPATCH:
            raise ValueError(f"未知优化器 mode={mode!r}，支持 {SUPPORTED_MODES}")
        raw_w, ret, vol, sharpe, extra = _DISPATCH[run_mode](ctx)
        effective_mode = run_mode
    extra.update({
        "risk_model": risk_model, "risk_model_label": RISK_MODEL_DESCRIPTIONS[risk_model],
        "risk_measure": risk_measure_id or "mode_default",
        "risk_contributions": risk_contributions(raw_w, S),
        "cap_enforcement_note": "约束统一按代码注册；HRP/HERC 另经确定性上限投影保证单票上限",
    })
    return PortfolioResult(raw_w, ret, vol, sharpe, level, effective_mode, extra=extra)


def portfolio_metrics_for(prices: pd.DataFrame, weights: dict[str, float],
                          risk_model: str = "ledoit_wolf") -> tuple[float, float, float]:
    """给定最终权重（如加防御兜底仓后）重算组合预期收益/波动/夏普（均走 pypfopt）。"""
    _assert_prices(prices)
    tickers = list(prices.columns)
    return _perf(expected_mu(prices), risk_covariance(prices, risk_model), weights, tickers)


def risk_contributions(weights: dict[str, float], cov_matrix: pd.DataFrame) -> dict:
    """资产风险贡献 RC_i = w_i(Σw)_i / σ_p 及风险贡献占比 %（组合层面风险归因，非协方差估计）。"""
    tickers = list(cov_matrix.columns)
    w = np.array([max(0.0, float(weights.get(t, 0.0))) for t in tickers], dtype=float)
    total_w = float(w.sum()) or 1.0
    w = w / total_w
    cov = cov_matrix.to_numpy(dtype=float)
    var = float(w @ cov @ w)
    if var <= 1e-20:
        return {t: {"weight": round(float(w[i]), 6), "risk_share": 0.0, "risk_share_pct": 0.0}
                for i, t in enumerate(tickers)}
    sigma_p = math.sqrt(var)
    mrc = (cov @ w) / sigma_p  # 边际风险贡献
    rc = w * mrc  # 各资产对波动率的贡献（和 = σ_p）
    total_rc = float(rc.sum()) or sigma_p
    return {
        t: {"weight": round(float(w[i]), 6), "risk_contribution_vol": round(float(rc[i]), 8),
            "risk_share": round(float(rc[i] / total_rc), 6),
            "risk_share_pct": round(float(rc[i] / total_rc) * 100.0, 2)}
        for i, t in enumerate(tickers)
    }


def rolling_weight_stability(prices: pd.DataFrame, level: str, equity_cap: float, single_cap: float,
                             *, mode: str = "hrp", lookback_days: int = 244,
                             max_months: int = 12, step_days: int = 21,
                             min_window_days: int = 60, **opt_kwargs) -> dict:
    """滚动 12 个月窗口月度调仓权重漂移矩阵（供 ECharts 热力图直接使用）。

    每个调仓点 t_i 用截至 t_i 的过去 `lookback_days`（默认 244≈12 个月）价格估计权重，
    最多取最近 `max_months=12` 个月末调仓点，输出 heatmap 三元组与相邻调仓 L1 漂移序列。
    """
    _assert_prices(prices)
    clean_prices = prices.sort_index().dropna(axis=0, how="any")
    if len(clean_prices) < min_window_days + step_days * 2:
        raise ValueError(f"漂移矩阵价格序列过短: {len(clean_prices)} 行")
    dates = list(clean_prices.index)
    n = len(dates)
    starts = []
    cursor = n - 1
    while cursor >= min_window_days and len(starts) < max_months:
        starts.append(cursor)
        cursor -= step_days
    starts.reverse()
    syms = list(clean_prices.columns)
    matrix_rows, cells, turnovers = [], [], []
    by_month: dict[str, dict[str, float]] = {}
    prev_w: dict[str, float] = {}
    for r_idx, pos in enumerate(starts):
        start_pos = max(0, pos - lookback_days + 1)
        window_prices = clean_prices.iloc[start_pos:pos + 1]
        result = optimize_portfolio(window_prices, level, equity_cap, single_cap, mode=mode, **opt_kwargs)
        w = {s: float(result.weights.get(s, 0.0)) for s in syms}
        label = str(dates[pos])[:10]
        matrix_rows.append({"date": label, "weights": {s: round(w[s], 6) for s in syms}})
        by_month[label] = w
        for c_idx, s in enumerate(syms):
            cells.append([c_idx, r_idx, round(w[s], 4)])
        drift = _turnover_l1(prev_w, w, syms) if prev_w else 0.0
        turnovers.append({"date": label, "turnover_l1": drift, "turnover_one_side": round(drift / 2, 6)})
        prev_w = w
    _ = mode
    mean_drift = round(float(np.mean([t["turnover_l1"] for t in turnovers[1:]])) if len(turnovers) > 1 else 0.0, 6)
    return {
        "window_months": 12, "lookback_trading_days": lookback_days,
        "dates": [r["date"] for r in matrix_rows], "symbols": syms,
        "rows": matrix_rows, "heatmap": {"dates": [r["date"] for r in matrix_rows],
                                          "symbols": syms, "cells": cells},
        "turnover_series": turnovers, "by_month": by_month, "mean_monthly_turnover_l1": mean_drift,
    }


def cvar_frontier_points(prices: pd.DataFrame, beta: float = 0.95, n_points: int = 15,
                         single_cap: float = 1.0) -> list[dict]:
    """CVaR 前沿采样（pypfopt EfficientCVaR.efficient_return，供报告/前端曲线）。"""
    from pypfopt.efficient_frontier import EfficientCVaR

    _assert_prices(prices)
    mu = expected_mu(prices)
    rets = prices.pct_change().dropna()
    probe = EfficientCVaR(mu, rets, beta=float(beta), weight_bounds=(0.0, float(single_cap)))
    probe.min_cvar()
    min_cvar_w = probe.clean_weights(cutoff=0.0)
    min_ret = float(np.dot([min_cvar_w.get(t, 0.0) for t in mu.index], mu.values))
    max_ret = float(mu.max())
    points = []
    for target in np.linspace(min_ret, max_ret, max(3, int(n_points))):
        try:
            ef = EfficientCVaR(mu, rets, beta=float(beta), weight_bounds=(0.0, float(single_cap)))
            ef.efficient_return(target_return=float(target))
            _, cvar_val = ef.portfolio_performance(verbose=False)
            points.append({"ret": round(float(target), 4), "cvar": round(float(cvar_val), 4)})
        except Exception:
            continue
    return points
