"""IC 衰减、方差降权、多策略并排、T+1 开盘价成交与三级风控（第二轮方案 §11）。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from backend.quant.backtest import run_backtest, simulate_weight_backtest
from backend.quant.fixtures import synthetic_ic_decay_panel, synthetic_ohlcv
from backend.quant.research_metrics import (
    HALF_LIFE_RULE,
    _estimate_half_life,
    compare_strategies,
    ic_decay,
    signal_factor_score,
    t_plus_n_schedule,
    three_tier_risk_table,
    variance_downweight,
)

ROOT = Path(__file__).resolve().parent.parent


# ---------- IC 衰减与半衰期 ----------

def test_ic_decay_monotonic_and_halflife_within_theory_tolerance():
    sig, price, meta = synthetic_ic_decay_panel()
    sig_snapshot = sig.copy(deep=True)
    res = ic_decay(sig, price)  # 默认 horizons=1..10

    assert res["ok"] is True and res["executed"] is True
    assert res["horizons"] == list(range(1, 11)) and len(res["ic_values"]) == 10
    vals = res["ic_values"]
    assert all(v is not None for v in vals)
    # 单调下降（严格单调，每步递减且整体显著衰减）
    for i in range(len(vals) - 1):
        assert vals[i + 1] < vals[i], f"IC 曲线非单调: {vals}"
    assert vals[0] > 0.45 and vals[-1] < 0.22

    hl = res["half_life"]
    assert hl is not None and res["halflife"] == hl and res["half_life_censored"] is False
    # 理论 Pearson 半衰期 = 4.0 交易日（允许 Spearman 秩变换与样本统计容差 ±0.5 天）
    assert abs(hl - meta["theoretical_half_life_pearson"]) < 0.5, f"半衰期 {hl} 偏离理论 4.0"
    assert res["half_life_rule"] == HALF_LIFE_RULE and res["half_life_note"]

    # 信号不被前瞻收益写回篡改
    pd.testing.assert_frame_equal(sig, sig_snapshot)
    assert res["forward_return_used_only_for_eval"] is True


def test_ic_decay_single_series_supported_and_legacy_factors_ic_decay_untouched():
    sig, price, _ = synthetic_ic_decay_panel(days=500, n_symbols=20)
    r = ic_decay(sig.iloc[:, 0], price.iloc[:, 0], horizons=range(1, 11))
    assert r["mode"] == "time_series_single" and len(r["ic_values"]) == 10
    assert r["ic_values"][0] > r["ic_values"][-1]

    # 保留 factors.py 旧双 dict 签名与离散 1/5/10/20/60 口径
    from backend.quant.factors import ic_decay as legacy_ic_decay

    out = legacy_ic_decay({"2026-01-01": pd.Series(range(30))},
                          {"2026-01-01": {h: pd.Series(range(30, 60)) for h in (1, 5, 10, 20, 60)}})
    assert set(out.keys()) == {1, 5, 10, 20, 60}


def test_half_life_linear_interpolation_hand_calculated_and_censoring():
    # |IC| 从 h=2 的 0.28 降至 h=3 的 0.16，阈值 0.2：hl = 2 + (0.28-0.2)/(0.28-0.16) = 2 + 2/3
    hl, censored, note = _estimate_half_life([1, 2, 3, 4], [0.4, 0.28, 0.16, 0.1])
    assert censored is False and abs(hl - (2.0 + 2.0 / 3.0)) < 1e-4 and note

    hl_c, cens_c, note_c = _estimate_half_life([1, 2, 3], [0.4, 0.38, 0.36])
    assert hl_c is None and cens_c is True and "右删失" in note_c

    hl_z, _, _ = _estimate_half_life([1, 2, 3], [0.0, 0.0, 0.0])
    assert hl_z is None


def test_ic_decay_invalid_horizons_rejected_and_future_scan_clean():
    with pytest.raises(ValueError):
        ic_decay([1, 2], [1, 2], horizons=[3, 2])  # 非递增
    with pytest.raises(ValueError):
        ic_decay([1, 2], [1, 2], horizons=[0, 1])  # 0 非前瞻期
    proc = subprocess.run([sys.executable, "scripts/scan_future_functions.py"],
                          cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0


# ---------- 多模型方差降权（手算精确值） ----------

def test_variance_downweight_exact_hand_formula_and_normalization():
    # A 跨模型零方差 var=0；B 预测 [-0.1, 0.1, 0.0] 总体方差 ddof=0 = 0.02/3 = 0.0066667
    # mean_var = v/2 → 归一方差 A=0, B=2 → f_A=1, f_B=1/(1+1*2)=1/3 → w_A=0.75, w_B=0.25
    preds = {
        "m1": {"A": 0.01, "B": -0.1},
        "m2": {"A": 0.01, "B": 0.1},
        "m3": {"A": 0.01, "B": 0.0},
    }
    w = variance_downweight(preds)
    assert abs(w["A"] - 0.75) < 1e-12 and abs(w["B"] - 0.25) < 1e-12
    assert abs(sum(w.values()) - 1.0) < 1e-12

    # 带 base_weights：原始 [0.2*1, 0.8*(1/3)] = [0.2, 4/15] → 归一 A=3/7, B=4/7
    wb = variance_downweight(preds, base_weights={"A": 0.2, "B": 0.8})
    assert abs(wb["A"] - 3 / 7) < 1e-12 and abs(wb["B"] - 4 / 7) < 1e-12

    # 高方差标的权重严格低于低方差标的（多标的一般情形）
    multi = {
        "m1": {"low": 0.10, "mid": 0.10, "high": 0.10},
        "m2": {"low": 0.101, "mid": 0.06, "high": -0.15},
        "m3": {"low": 0.099, "mid": 0.14, "high": 0.35},
    }
    wm = variance_downweight(multi)
    assert wm["low"] > wm["mid"] > wm["high"] and abs(sum(wm.values()) - 1.0) < 1e-12

    # lam=0 不惩罚 → 等权
    w0 = variance_downweight(multi, lam=0.0)
    assert all(abs(v - 1 / 3) < 1e-12 for v in w0.values())


# ---------- 多策略同区间可比指标表 ----------


def test_compare_strategies_comparable_metrics_and_optional_lgbm_injection():
    df = synthetic_ohlcv(days=600, seed=11)
    res = compare_strategies(df, ["dual_ma", "momentum", "factor_score"])
    assert res["ok"] is True and res["execution_price"] == "t1_open"
    assert [r["strategy"] for r in res["rows"]] == ["dual_ma", "momentum", "factor_score"]
    for row in res["rows"]:
        for k in ("total_return", "annual_return", "sharpe", "max_drawdown", "trade_count", "turnover"):
            assert isinstance(row[k], (int, float)) and np.isfinite(row[k])
        assert row["execution_price"] == "t1_open"

    class FakeLGBM:
        def predict(self, X):
            return np.tanh(X[:, 0] * 0.01)

    res2 = compare_strategies(df, ["factor_score", "lightgbm"], lgbm_model=FakeLGBM())
    assert len(res2["rows"]) == 2
    with pytest.raises(ValueError):
        compare_strategies(df, ["lightgbm"])  # 未注入模型不自动装依赖
    with pytest.raises(ValueError):
        compare_strategies(df, ["unknown_strategy"])


def test_strategy_signal_params_bounded():
    df = synthetic_ohlcv(days=80, seed=1)
    with pytest.raises(ValueError):
        from backend.quant.research_metrics import signal_dual_ma
        signal_dual_ma(df, fast=20, slow=5)
    with pytest.raises(ValueError):
        signal_factor_score(df, lookback=9999)


# ---------- T+1 开盘价成交显式证明 ----------


def test_t1_open_execution_exact_fill_price_and_next_day():
    # 信号在 index 1 变为 1（t 收盘），必须在 index 2 开盘（120）买入，而非 index 1 收盘（100）
    dates = pd.bdate_range("2026-03-02", periods=8).strftime("%Y-%m-%d").tolist()
    opens = [100.0, 101.0, 120.0, 121.0, 119.0, 110.0, 111.0, 112.0]
    closes = [100.0, 100.0, 122.0, 120.0, 118.0, 110.5, 112.0, 113.0]
    df = pd.DataFrame({"date": dates, "open": opens, "high": [o + 2 for o in opens],
                       "low": [o - 2 for o in opens], "close": closes, "volume": [1e6] * 8})
    target = pd.Series([0.0, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0], index=df.index)

    sim = simulate_weight_backtest(df, target, execution_price="t1_open")
    trades = sim["trades"]
    assert len(trades) >= 2
    buy = trades[0]
    assert buy["signal_date"] == dates[1] and buy["exec_date"] == dates[2]
    assert buy["side"] == "buy" and buy["price"] == opens[2] == 120.0
    assert buy["price"] != closes[1]  # 绝不在信号日 t 收盘成交

    sell = next(t for t in trades if t["side"] == "sell")
    assert sell["signal_date"] == dates[4] and sell["date"] == dates[5]
    assert sell["price"] == opens[5] == 110.0

    for bad in ("t_close", "same_close"):
        with pytest.raises(ValueError):
            simulate_weight_backtest(df, target, execution_price=bad)


def test_backtrader_run_backtest_t1_open_param_and_next_open_fills():
    df = synthetic_ohlcv(days=300, seed=23)
    out = run_backtest(df, "600519", fast=5, slow=20, strategy="dual_ma", execution_price="t1_open")
    assert out["ok"] is True and len(out["executions"]) > 0
    open_by_date = dict(zip(df["date"].astype(str), df["open"].astype(float), strict=False))
    close_by_date = dict(zip(df["date"].astype(str), df["close"].astype(float), strict=False))
    for e in out["executions"]:
        d = e["date"]
        # 成交价格基于当日开盘（含小滑点）而非当日收盘或信号日收盘
        assert d in open_by_date and d in close_by_date
        assert abs(e["price"] / open_by_date[d] - 1) < 0.015
    with pytest.raises(ValueError):
        run_backtest(df, "600519", fast=5, slow=20, execution_price="t_close")


# ---------- 三级风控表逐规则触发与未触发 ----------


def test_three_tier_risk_all_untriggered_case():
    res = three_tier_risk_table(
        weights={"A": 0.2, "B": 0.2}, w_prev={"A": 0.18, "B": 0.22},
        equity_curve=[1.0, 1.05, 1.06], max_single_weight=0.3, max_turnover=0.3,
        drawdown_limit=0.15, post_drawdown_limit=0.2, sharpe=1.2)
    assert res["any_triggered"] is False and res["simulation_only"] is True
    assert res["live_order_sent"] is False
    assert all(r["triggered"] is False for r in res["table"])
    assert len(res["by_level"]["pre_trade"]) == 2
    assert len(res["by_level"]["in_trade"]) == 1
    assert len(res["by_level"]["post_trade"]) == 1


def test_three_tier_risk_each_rule_independent_trigger():
    # 仅集中度触发
    r_conc = three_tier_risk_table(weights={"A": 0.5, "B": 0.2}, w_prev={"A": 0.48, "B": 0.22},
                                   equity_curve=[1.0, 1.1, 1.2])
    tmap = {r["rule"]: r["triggered"] for r in r_conc["table"]}
    assert tmap["concentration"] is True and tmap["turnover"] is False
    assert tmap["drawdown_circuit_breaker"] is False and tmap["review_trigger"] is False

    # 仅换手触发
    r_to = three_tier_risk_table(weights={"A": 0.2, "B": 0.1}, w_prev={"A": 0.0, "B": 0.6},
                                 equity_curve=[1.0, 1.1, 1.2])
    tmap2 = {r["rule"]: r["triggered"] for r in r_to["table"]}
    assert tmap2["turnover"] is True and tmap2["concentration"] is False

    # 仅事中回撤熔断触发（总回撤未达事后阈值时事后不触发）
    r_dd = three_tier_risk_table(weights={"A": 0.2}, equity_curve=[1.0, 1.1, 0.92],
                                 drawdown_limit=0.15, post_drawdown_limit=0.20, sharpe=1.0)
    tmap3 = {r["rule"]: r["triggered"] for r in r_dd["table"]}
    assert tmap3["drawdown_circuit_breaker"] is True
    assert abs(1.0 - 0.92 / 1.1 - 0.1636) < 1e-3  # 当前回撤约 16.36% > 15%

    # 事后复盘由负 Sharpe 单独触发
    r_post = three_tier_risk_table(weights={"A": 0.2}, equity_curve=[1.0, 1.05, 1.06],
                                   sharpe=-0.3, post_drawdown_limit=0.2)
    tmap4 = {r["rule"]: r["triggered"] for r in r_post["table"]}
    assert tmap4["review_trigger"] is True and tmap4["drawdown_circuit_breaker"] is False


def test_t_plus_n_schedule_skips_weekends_and_validation():
    days = pd.bdate_range("2026-03-02", periods=10).strftime("%Y-%m-%d").tolist()  # 周一 2026-03-02 起
    m = t_plus_n_schedule(days, days[0], horizons=range(1, 6))
    assert m["T+1"] == "2026-03-03" and m["T+4"] == "2026-03-06" and m["T+5"] == "2026-03-09"
    assert m["T+5"] != "2026-03-08"  # 跳过周末 3/7–3/8
    with pytest.raises(ValueError):
        t_plus_n_schedule(days, "2025-01-01")
    with pytest.raises(ValueError):
        three_tier_risk_table(max_turnover=0)
