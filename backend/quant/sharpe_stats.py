"""概率夏普 PSR 与去泡沫修正夏普 DSR（方案 §7，Bailey & López de Prado）。

文献依据：
- Bailey, D. H., & López de Prado, M. (2012). *The Sharpe Ratio Efficient Frontier*；
- Bailey, D. H., & López de Prado, M. (2014). *The Deflated Sharpe Ratio: Correcting for
  Selection Bias, Backtest Overfitting, and Non-Normality*（Journal of Portfolio Management）。

口径纪律：
- `sr` 与 `sr_benchmark` 均为**同频率的非年化 Sharpe**（如日频均值/标准差）；若拿到年化 SR，
  先用 `annual_to_periodic_sr(sr_annual, periods_per_year)` 换算（或 `sr_from_returns` 直接计算）。
- `kurt` 为 Pearson（非超额）峰度，正态分布 = 3.0；标准误分母项为
  `sqrt(1 - skew*sr + (kurt - 1)/4 * sr^2)`。
- `deflated_sharpe` 返回**概率值 ∈ [0,1]**（PSR 以期望最大噪声夏普 SR* 为基准）；
  阈值 SR* 由 `expected_max_sharpe` 单独暴露便于审计与解析对拍。
"""

from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np
import pandas as pd

MIN_STATS_OBS = 20

EULER_MASCHERONI = 0.5772156649015329
TRADING_DAYS = 244
_NORM = NormalDist()


def _finite(name: str, value: float) -> float:
    v = float(value)
    if not math.isfinite(v):
        raise ValueError(f"{name} 必须是有限数值，收到 {value!r}")
    return v


def periodic_to_annual_sr(sr_periodic: float, periods_per_year: int = TRADING_DAYS) -> float:
    if periods_per_year <= 0:
        raise ValueError("periods_per_year 须为正整数")
    return _finite("sr_periodic", sr_periodic) * math.sqrt(periods_per_year)


def annual_to_periodic_sr(sr_annual: float, periods_per_year: int = TRADING_DAYS) -> float:
    if periods_per_year <= 0:
        raise ValueError("periods_per_year 须为正整数")
    return _finite("sr_annual", sr_annual) / math.sqrt(periods_per_year)


def sr_from_returns(returns, periods_per_year: int | None = None) -> float:
    """样本 Sharpe（ddof=1 无偏标准差）：默认返回非年化周期值，给 periods_per_year 时年化。"""
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 2 or float(r.std(ddof=1)) == 0.0:
        return 0.0
    periodic = float(r.mean() / r.std(ddof=1))
    return periodic_to_annual_sr(periodic, periods_per_year) if periods_per_year is not None else periodic


def _variance_term(sr: float, skew: float, kurt: float) -> float:
    term = 1.0 - skew * sr + ((kurt - 1.0) / 4.0) * (sr ** 2)
    if not math.isfinite(term) or term <= 0.0:
        raise ValueError(f"偏度/峰度与 SR 组合导致非正标准误项: {term}")
    return term


def probabilistic_sharpe(sr: float, n: int, skew: float = 0.0, kurt: float = 3.0,
                         sr_benchmark: float = 0.0) -> float:
    """PSR(SR*) = Φ( (SR - SR*) / σ̂(SR) )；n 为样本观测期数（须 ≥2）。"""
    sr_v = _finite("sr", sr)
    sr_b = _finite("sr_benchmark", sr_benchmark)
    sk = _finite("skew", skew)
    ku = _finite("kurt", kurt)
    if int(n) != n or int(n) < 2:
        raise ValueError("n 必须为 ≥2 的整数观测期数")
    se = math.sqrt(_variance_term(sr_v, sk, ku) / (int(n) - 1))
    z = (sr_v - sr_b) / se
    return float(min(1.0, max(0.0, _NORM.cdf(z))))


def expected_max_sharpe(n_trials: int, sr_variance: float | None = None, *,
                        sr_ref: float = 0.0, skew: float = 0.0, kurt: float = 3.0,
                        n: int = 252) -> float:
    """Bailey–López de Prado 零技能下 N 次独立试验期望最大 Sharpe 阈值 SR*。

    - `n_trials <= 1`：无多重检验膨胀，返回基准 0（或调用方指定基准）；
    - `sr_variance` 给定时为 N 次试验 Sharpe 估计值的截面方差（真实网格试验方差优先）；
      未给定时退化为当前估计量的抽样方差 `(1 - skew*sr_ref + (kurt-1)/4*sr_ref^2)/(n-1)`，
      此默认假设在 docstring 与输出元数据中明示。
    """
    trials = int(n_trials)
    if trials != n_trials or trials < 1:
        raise ValueError("n_trials 必须为 ≥1 的整数（真实试验次数）")
    if trials == 1:
        return 0.0
    if sr_variance is None:
        if int(n) < 2:
            raise ValueError("估计默认抽样方差时 n 须 ≥2")
        sr_variance = _variance_term(_finite("sr_ref", sr_ref), skew, kurt) / (int(n) - 1)
    var = _finite("sr_variance", sr_variance)
    if var < 0.0:
        raise ValueError("sr_variance 不能为负")
    if var == 0.0:
        return 0.0
    sd = math.sqrt(var)
    z1 = _NORM.inv_cdf(1.0 - 1.0 / trials)
    z2 = _NORM.inv_cdf(1.0 - 1.0 / (trials * math.e))
    return float(sd * ((1.0 - EULER_MASCHERONI) * z1 + EULER_MASCHERONI * z2))


def deflated_sharpe(sr: float, n: int, n_trials: int, skew: float = 0.0, kurt: float = 3.0,
                    *, sr_variance: float | None = None,
                    sr_benchmark: float = 0.0) -> float:
    """DSR 概率 ∈ [0,1]：SR 超过 N 次试验期望最大噪声 Sharpe 的概率。

    `n_trials=1` 时等价于相对 `sr_benchmark` 的 PSR；多试验时基准为
    `expected_max_sharpe(n_trials, sr_variance, sr_ref=sr, ...)`（若显式给 `sr_benchmark`
    非零且未给 sr_variance，仍以期望最大阈值为主，基准相加口径保持简单不叠加）。
    """
    if int(n_trials) != n_trials or int(n_trials) < 1:
        raise ValueError("n_trials 必须为 ≥1 的整数")
    if int(n_trials) == 1:
        return probabilistic_sharpe(sr, n, skew, kurt, sr_benchmark=sr_benchmark)
    benchmark = expected_max_sharpe(int(n_trials), sr_variance, sr_ref=_finite("sr", sr),
                                    skew=skew, kurt=kurt, n=int(n))
    return probabilistic_sharpe(sr, n, skew, kurt, sr_benchmark=benchmark)


def summarize_sharpe_significance(returns, n_trials: int, *,
                                  trial_sharpes=None,
                                  periods_per_year: int = TRADING_DAYS) -> dict:
    """统一供 walk-forward / qrun / 金样调用的 PSR/DSR 汇总（周期域计算）。

    - `trial_sharpes` 必须与 `returns` **同频率**（如日收益时传日频试验 Sharpe）；
      未传时退化为抽样方差近似并在 `variance_source` 明示；
    - 偏度用样本偏度，峰度把 pandas 超额峰度 `.kurt()` +3 还原为 Pearson 峰度；
    - 样本 <20 或标准差为 0 时显式走边界规则返回 0 并写明 reason（不伪造 1.0 显著性）。
    """
    if int(n_trials) != n_trials or int(n_trials) < 1:
        raise ValueError("n_trials 必须为 ≥1 的整数（真实试验次数）")
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    n_obs = len(r)
    s = pd.Series(r, dtype=float)
    skew = float(s.skew()) if n_obs >= 3 and math.isfinite(float(s.skew() or 0)) else 0.0
    kurt = (float(s.kurt()) + 3.0) if n_obs >= 4 and math.isfinite(float(s.kurt() or 0)) else 3.0
    t_arr = np.asarray(list(trial_sharpes), dtype=float) if trial_sharpes is not None else np.array([])
    t_arr = t_arr[np.isfinite(t_arr)]
    var_periodic: float | None = None
    variance_source = "sampling_variance_fallback（未提供试验截面方差）"
    if len(t_arr) >= 2:
        var_periodic = max(0.0, float(np.var(t_arr, ddof=1)))
        variance_source = "empirical_cross_trial_variance（真实网格试验 Sharpe 截面方差）"
    sr_p = sr_from_returns(r)
    std_zero = bool(n_obs and float(np.std(r)) == 0.0)
    if n_obs < MIN_STATS_OBS or std_zero:
        return {
            "executed": True,
            "reason": f"有效观测 {n_obs}（或零波动）低于统计阈值 {MIN_STATS_OBS}，PSR/DSR 按边界规则记 0",
            "n_obs": n_obs, "n_trials": int(n_trials), "sr_periodic": round(sr_p, 6),
            "sr_annual": round(periodic_to_annual_sr(sr_p, periods_per_year), 4),
            "skew": round(skew, 6), "kurt": round(kurt, 6), "psr": 0.0, "dsr": 0.0,
            "sr_variance_periodic": var_periodic, "variance_source": variance_source,
        }
    psr_val = probabilistic_sharpe(sr_p, n_obs, skew, kurt)
    dsr_val = deflated_sharpe(sr_p, n_obs, int(n_trials), skew, kurt, sr_variance=var_periodic)
    return {
        "executed": True,
        "reason": "基于已执行样本外收益序列与真实试验次数计算 PSR/DSR（离线统计，非预测）",
        "n_obs": n_obs, "n_trials": int(n_trials), "sr_periodic": round(sr_p, 6),
        "sr_annual": round(periodic_to_annual_sr(sr_p, periods_per_year), 4),
        "skew": round(skew, 6), "kurt": round(kurt, 6),
        "psr": round(psr_val, 4), "dsr": round(dsr_val, 4),
        "sr_variance_periodic": (round(var_periodic, 10) if var_periodic is not None else None),
        "variance_source": variance_source,
    }
