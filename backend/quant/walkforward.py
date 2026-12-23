"""Walk-forward 滚动验证：2 年训练 → purge/embargo 隔离 → 6 个月样本外 → 4 折 + PSR/DSR/CI。

保留契约：
- 2 年训练（TRAIN_DAYS=504）、6 个月样本外（OOS_DAYS=126）、默认 4 折不变；
- 训练窗仍为满 504 根，样本外从训练窗结束后第 `purge + embargo` 根之后开始（训练窗与样本外之间
  留出 `purge + embargo` 根隔离带，分别对应标签窗口 purge 与自相关缓冲），因此训练窗与样本外
  日期严格递增不重叠，且 `purge=标签窗口`、`embargo=5` 默认真实生效；
- 新增每折与汇总 PSR/DSR：DSR 的 `n_trials` 为本折参数选择真实搜索的参数组合数（默认 dual_ma 网格 8 组），
  试验间方差取真实网格 Sharpe 截面方差（周期域），绝不写死 n_trials=1。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd

from backend.quant.backtest import grid_search, run_backtest
from backend.quant.sharpe_stats import (
    annual_to_periodic_sr,
    summarize_sharpe_significance,
)

logger = logging.getLogger(__name__)

TRAIN_DAYS = 504   # 2 年训练
OOS_DAYS = 126     # 6 个月样本外
STEP_DAYS = 126    # 滚动步长
BOOTSTRAP_N = 1000
CI_LEVEL = 0.95
_BOOTSTRAP_SEED = 42  # 确定性 bootstrap（可复现纪律）
#: 方案 §7 默认隔离参数：标签窗口宽度（bars）与测试后缓冲（bars）
LABEL_WINDOW_BARS = 5
DEFAULT_EMBARGO_BARS = 5


@dataclass
class Fold:
    fold_id: int
    train_df: pd.DataFrame
    oos_df: pd.DataFrame


@dataclass
class FoldResult:
    fold_id: int
    best_params: dict
    is_sharpe: float        # 样本内最优夏普
    oos_sharpe: float       # 样本外夏普
    oos_sharpe_ci: tuple[float, float]  # 样本外夏普 bootstrap 95% CI
    decay: float            # oos / is 衰减率
    oos_return: float
    # 第二轮 §7 增量字段（默认向后兼容旧的位置参数构造）
    psr: float = 0.0
    dsr: float = 0.0
    n_trials: int = 0


def sharpe_of(returns: pd.Series | np.ndarray) -> float:
    """年化夏普（244 交易日口径，与 backtest.metrics_from_returns 同源）。"""
    r = np.asarray(returns, dtype=float)
    r = r[~np.isnan(r)]
    if len(r) < 2 or r.std() == 0:
        return 0.0
    return float(r.mean() / r.std() * (244 ** 0.5))


def bootstrap_sharpe_ci(returns: pd.Series | np.ndarray,
                        n_boot: int = BOOTSTRAP_N,
                        level: float = CI_LEVEL,
                        seed: int = _BOOTSTRAP_SEED) -> tuple[float, float]:
    """样本外日收益 bootstrap 重采样 → Sharpe 置信区间（确定性种子，逐折可复现）。"""
    r = np.asarray(returns, dtype=float)
    r = r[~np.isnan(r)]
    if len(r) < 20 or r.std() == 0:
        return (0.0, 0.0)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(r), size=(n_boot, len(r)))
    samples = r[idx]
    means = samples.mean(axis=1)
    stds = samples.std(axis=1)
    sharpes = np.zeros(n_boot)
    ok = stds > 0
    sharpes[ok] = means[ok] / stds[ok] * (244 ** 0.5)
    alpha = (1 - level) / 2
    lo, hi = np.quantile(sharpes, [alpha, 1 - alpha])
    return (round(float(lo), 3), round(float(hi), 3))


def make_folds(df: pd.DataFrame, train: int = TRAIN_DAYS, oos: int = OOS_DAYS,
               step: int = STEP_DAYS, max_folds: int = 4,
               purge: int = LABEL_WINDOW_BARS,
               embargo: int = DEFAULT_EMBARGO_BARS) -> list[Fold]:
    """滚动切折：训练 [start, start+train)，隔离 purge+embargo 根，样本外紧随其后长度 oos。"""
    if min(train, oos, step) < 1 or purge < 0 or embargo < 0:
        raise ValueError("train/oos/step 须为正整数，purge/embargo 不能为负")
    df = df.sort_values("date").reset_index(drop=True)
    folds = []
    fold_id = 0
    start = 0
    gap = int(purge) + int(embargo)
    while start + train + gap + oos <= len(df) and fold_id < max_folds:
        train_df = df.iloc[start:start + train].copy()
        oos_start = start + train + gap
        oos_df = df.iloc[oos_start:oos_start + oos].copy()
        folds.append(Fold(fold_id, train_df, oos_df))
        fold_id += 1
        start += step
    return folds


def _periodic_trials_sharpes(grid_results: list[dict]) -> list[float]:
    return [annual_to_periodic_sr(float(row["sharpe"]), 244) for row in (grid_results or [])]


def _fold_result(fold: Fold, symbol: str) -> tuple[FoldResult, list[float], list[float]]:
    best_params, is_sharpe, grid_results = grid_search(fold.train_df, symbol)
    oos = run_backtest(fold.oos_df, symbol, **best_params)
    daily = oos.get("daily_returns") or []
    trials_periodic = _periodic_trials_sharpes(grid_results)
    n_trials = max(1, len(grid_results))
    stats = summarize_sharpe_significance(daily, n_trials, trial_sharpes=trials_periodic)
    oos_sharpe = oos["metrics"]["sharpe"]
    ci = bootstrap_sharpe_ci(daily)
    decay = oos_sharpe / max(is_sharpe, 1e-9)
    item = FoldResult(
        fold_id=fold.fold_id, best_params=best_params, is_sharpe=is_sharpe,
        oos_sharpe=oos_sharpe, oos_sharpe_ci=ci, decay=round(decay, 3),
        oos_return=oos["metrics"]["total_return"],
        psr=stats["psr"], dsr=stats["dsr"], n_trials=n_trials,
    )
    return item, list(daily), trials_periodic


def walk_forward(df: pd.DataFrame, symbol: str, max_folds: int = 4, *,
                 purge: int = LABEL_WINDOW_BARS,
                 embargo: int = DEFAULT_EMBARGO_BARS) -> dict:
    """全流程：默认 purge=5/embargo=5 隔离 → 逐折寻优 → 样本外 + PSR/DSR + bootstrap CI。"""
    folds = make_folds(df, max_folds=max_folds, purge=purge, embargo=embargo)
    results: list[FoldResult] = []
    all_oos: list[float] = []
    ref_trials: list[float] = []
    for f in folds:
        item, daily, trials_p = _fold_result(f, symbol)
        results.append(item)
        all_oos.extend(daily)
        if not ref_trials:
            ref_trials = trials_p
    if not results:
        return {
            "ok": False, "symbol": symbol, "folds": [], "avg_decay": 0.0, "n_folds": 0,
            "oos_sharpe_ci": [0.0, 0.0], "psr": 0.0, "dsr": 0.0, "n_trials": 0,
            "purge_bars": int(purge), "embargo_bars": int(embargo), "executed": False,
            "reason": "数据不足，未执行任何样本外回测", "interpretation": "数据不足，无法切折",
        }
    n_trials_ref = int(np.median([r.n_trials for r in results]))
    pooled = summarize_sharpe_significance(all_oos, n_trials_ref, trial_sharpes=ref_trials)
    avg_decay = sum(r.decay for r in results) / len(results)
    ci_lo = round(sum(r.oos_sharpe_ci[0] for r in results) / len(results), 3)
    ci_hi = round(sum(r.oos_sharpe_ci[1] for r in results) / len(results), 3)
    return {
        "ok": True, "symbol": symbol,
        "folds": [{**r.__dict__, "oos_sharpe_ci": list(r.oos_sharpe_ci)} for r in results],
        "avg_decay": round(avg_decay, 3), "n_folds": len(results),
        "oos_sharpe_ci": [ci_lo, ci_hi],
        "psr": pooled["psr"], "dsr": pooled["dsr"],
        "psr_fold_avg": round(sum(r.psr for r in results) / len(results), 4),
        "dsr_fold_avg": round(sum(r.dsr for r in results) / len(results), 4),
        "n_trials": n_trials_ref,
        "n_trials_scope": "每折样本外参数选择的真实网格配置数；trial Sharpe 方差取真实网格截面方差",
        "n_trials_total_fold_evaluations": int(sum(r.n_trials for r in results)),
        "purge_bars": int(purge), "embargo_bars": int(embargo),
        "executed": True,
        "reason": "参数网格寻优与样本外回测已真实执行，DSR 采用真实试验次数与截面方差",
        "sharpe_significance": pooled,
        "interpretation": (
            f"样本外夏普相对样本内平均衰减至 {avg_decay:.0%}"
            f"（bootstrap 95% CI [{ci_lo}, {ci_hi}]；Pooled PSR={pooled['psr']:.2f}、"
            f"DSR(n_trials={n_trials_ref})={pooled['dsr']:.2f}）——样本内最优参数不能直接实盘"
        ),
    }
