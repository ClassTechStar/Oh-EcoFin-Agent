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
