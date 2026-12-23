"""确定性行情 fixture（离线可复现，供测试与 CI 审计门禁共用）。

设计约束：
- 同一 seed → 逐字节一致的 DataFrame（截断检验需要严格可复现）；
- 含趋势切换段（前半上行/后半下行），使双均线策略必然产生成交；
- 不联网、无随机时变，CI 零密钥可跑。
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def synthetic_ohlcv(days: int = 600, seed: int = 7, start: float = 100.0) -> pd.DataFrame:
    """合成日线 OHLCV（几何随机游走 + 趋势切换）。

    返回列：date / open / high / low / close / volume（与 Provider 归一化契约一致）。
    """
    rng = np.random.default_rng(seed)
    drift = np.concatenate([np.full(days // 2, 0.0004), np.full(days - days // 2, -0.0002)])
    ret = rng.normal(drift, 0.02, days)
    close = start * np.cumprod(1 + ret)
    open_ = close * (1 + rng.normal(0, 0.004, days))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.008, days)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.008, days)))
    volume = rng.integers(1_000_000, 8_000_000, days).astype(float)
    dates = pd.bdate_range("2024-01-02", periods=days).strftime("%Y-%m-%d")
    return pd.DataFrame({"date": dates, "open": open_, "high": high,
                         "low": low, "close": close, "volume": volume})


def synthetic_ic_decay_panel(days: int = 600, n_symbols: int = 80,
                             shock_coef: float = 0.02, noise_sigma: float = 0.03,
                             seed: int = 42) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """确定性 iid 冲击面板：r_{t+1}=k*S_t+σ*eps，S 跨期 iid → Corr(S_t, R_h) ∝ 1/√h 严格单调衰减。

    Pearson 理论半衰期 = 4.0（1/√4 = 1/2）；前瞻收益仅用于事后 IC 评估。返回 (signal, price, meta)。
    """
    rng = np.random.default_rng(seed)
    s = rng.normal(0.0, 1.0, (days, n_symbols))
    eps = rng.normal(0.0, 1.0, (days, n_symbols))
    rets = np.zeros((days, n_symbols), dtype=float)
    rets[1:] = shock_coef * s[:-1] + noise_sigma * eps[1:]
    close = 100.0 * np.cumprod(1.0 + rets, axis=0)
    dates = pd.bdate_range("2024-01-02", periods=days)
    syms = [f"S{i:04d}" for i in range(n_symbols)]
    sig_df = pd.DataFrame(s, index=dates, columns=syms)
    close_df = pd.DataFrame(close, index=dates, columns=syms)
    meta = {"shock_coef": shock_coef, "noise_sigma": noise_sigma, "days": days,
            "n_symbols": n_symbols, "seed": seed,
            "theoretical_half_life_pearson": 4.0,
            "note": "合成 iid 冲击单调衰减面板：理论 Pearson IC(h)∝1/√h，半衰期 4.0 交易日"}
    return sig_df, close_df, meta
