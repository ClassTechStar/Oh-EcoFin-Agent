"""T14/T15：MACD、RSI、布林、网格策略的边界、确定性与 walk-forward 兼容。"""

from __future__ import annotations

import hashlib
import json

import pandas as pd
import pytest

from backend.quant.backtest import (
    STRATEGY_REGISTRY,
    DualMAStrategy,
    pair_lot_round_trips,
    run_backtest,
    walk_forward_strategy,
)
from backend.quant.fixtures import synthetic_ohlcv

RESULT_KEYS = {
    "ok", "symbol", "params", "policy_version", "metrics", "final_value",
    "executions", "trades", "equity_curve", "daily_returns", "cost_model",
    "skipped", "data_asof", "data_start", "provider", "bars", "warnings",
}


def _df(closes: list[float], *, opens: list[float] | None = None) -> pd.DataFrame:
    """由收盘价构造不触发开盘涨跌停的确定性 OHLCV。"""
    if opens is None:
        opens = [closes[0], *closes[:-1]]
    rows = []
    for i, close in enumerate(closes):
        open_ = opens[i]
        rows.append({
            "date": pd.bdate_range("2024-01-02", periods=len(closes))[i].strftime("%Y-%m-%d"),
            "open": open_,
            "high": max(open_, close) * 1.001,
            "low": min(open_, close) * 0.999,
            "close": close,
            "volume": 1_000_000.0,
        })
    return pd.DataFrame(rows)


def _trend() -> pd.DataFrame:
    up = [100 * 1.006 ** i for i in range(55)]
    down = [up[-1] * 0.994 ** i for i in range(1, 45)]
    return _df(up + down)


def _oscillation() -> pd.DataFrame:
    closes = [100.0]
    for _ in range(12):
        closes.append(closes[-1] * 0.98)
    for _ in range(16):
        closes.append(closes[-1] * 1.02)
    for _ in range(12):
        closes.append(closes[-1] * 0.98)
    return _df(closes)


def _sides(result: dict) -> list[str]:
    return [e["side"] for e in result["executions"]]


def test_registry_contains_all_strategies_and_grids():
    assert {"dual_ma", "macd", "rsi", "bollinger", "grid"} <= set(STRATEGY_REGISTRY)
    for name in ("macd", "rsi", "bollinger", "grid"):
        assert STRATEGY_REGISTRY[name].grid()
        assert callable(STRATEGY_REGISTRY[name].build)


@pytest.mark.parametrize(("name", "params", "message"), [
    ("macd", {"fast": 0}, "fast"),
    ("macd", {"fast": None}, "fast"),
    ("macd", {"slow": -1}, "slow"),
    ("macd", {"signal": 1.5}, "signal"),
    ("macd", {"fast": 26, "slow": 12}, "fast 必须小于 slow"),
    ("rsi", {"period": 0}, "period"),
    ("rsi", {"oversold": 30, "overbought": 30}, "oversold"),
    ("rsi", {"oversold": -1}, "oversold"),
    ("rsi", {"overbought": 101}, "overbought"),
    ("bollinger", {"period": 1}, "period"),
    ("bollinger", {"devfactor": 0}, "devfactor"),
    ("grid", {"grid_pct": 0}, "grid_pct"),
    ("grid", {"grid_pct": 1.2}, "grid_pct"),
    ("grid", {"grid_count": 0}, "grid_count"),
    ("grid", {"grid_count": 2.5}, "grid_count"),
])
def test_invalid_parameters_raise_readable_value_error(name, params, message):
    df = _trend()
    with pytest.raises(ValueError, match=message):
        run_backtest(df, "600519", strategy=name, **params)


def test_unknown_strategy_and_parameter_are_rejected():
    with pytest.raises(ValueError, match="未知策略"):
        run_backtest(_trend(), "600519", strategy="not-a-strategy")
    with pytest.raises(ValueError, match="不支持的参数"):
        run_backtest(_trend(), "600519", strategy="rsi", unknown=1)


def test_macd_trend_generates_crosses_and_reuses_schema():
    out = run_backtest(_trend(), "600519", strategy="macd", fast=5, slow=12, signal=3)
    assert out["ok"] is True
    assert set(out) == RESULT_KEYS
    assert out["params"] == {"fast": 5, "slow": 12, "signal": 3}
    assert "buy" in _sides(out)
    assert "sell" in _sides(out)
    assert out["trades"]
    assert out["cost_model"]["stamp_duty"] == 0.0005


def test_rsi_oscillation_generates_trades_and_is_deterministic():
    df = _oscillation()
    kwargs = {"strategy": "rsi", "period": 3, "oversold": 30, "overbought": 70}
    first = run_backtest(df, "600519", **kwargs)
    second = run_backtest(df, "600519", **kwargs)
    assert first["ok"] is True
    assert "buy" in _sides(first)
    assert "sell" in _sides(first)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_bollinger_band_touch_generates_mean_reversion_trades():
    out = run_backtest(_oscillation(), "600519", strategy="bollinger",
                       period=5, devfactor=1.0)
    assert out["ok"] is True
    assert "buy" in _sides(out)
    assert "sell" in _sides(out)
    assert out["params"] == {"period": 5, "devfactor": 1.0}


def test_grid_crossings_allocate_tranches_and_take_profit():
    closes = [100.0, 100.0, 94.0, 90.0, 94.0, 100.0, 106.0, 100.0, 94.0, 90.0]
    out = run_backtest(_df(closes), "600519", strategy="grid",
                       grid_pct=0.04, grid_count=4)
    assert out["ok"] is True
    assert "buy" in _sides(out)
    assert out["final_value"] > 0
    assert out["params"] == {"grid_pct": 0.04, "grid_count": 4}


def test_grid_insufficient_cash_is_explicit_and_does_not_buy():
    df = _df([10.0] + [10.0 * (0.94 ** i) for i in range(1, 6)])
    out = run_backtest(df, "600519", strategy="grid", grid_pct=0.03,
                       grid_count=5, cash=500.0, slippage=0.0)
    assert out["ok"] is True
    assert out["executions"] == []
    assert out["skipped"]["insufficient_cash"] > 0


def test_grid_price_beyond_lower_boundary_stops_adding_levels():
    # 首根 100 为锚，网格价 95/90；连续跳空越过两档后 80 已在区间外。
    closes = [100.0, 80.0, 70.0, 60.0, 50.0]
    out = run_backtest(_df(closes), "600519", strategy="grid",
                       grid_pct=0.05, grid_count=2)
    buys = [e for e in out["executions"] if e["side"] == "buy"]
    assert len(buys) <= 2
    assert out["skipped"].get("out_of_range", 0) >= 1


@pytest.mark.parametrize("name", ["macd", "rsi", "bollinger", "grid"])
def test_short_and_zero_volatility_data_never_divide_by_zero(name):
    short = _df([100.0] * 8)
    out = run_backtest(short, "600519", strategy=name)
    assert out["ok"] is True
    assert any("样本偏少" in w for w in out["warnings"])
    assert out["executions"] == []

    flat = _df([100.0] * 80)
    out = run_backtest(flat, "600519", strategy=name)
    assert out["ok"] is True
    assert out["executions"] == []
    assert out["final_value"] == pytest.approx(1_000_000.0)

    # 周期远大于样本时也应只是无信号，而不是指标库内部异常。
    long_period = {"macd": {"slow": 500}, "rsi": {"period": 500},
                   "bollinger": {"period": 500}, "grid": {}}[name]
    out = run_backtest(short, "600519", strategy=name, **long_period)
    assert out["ok"] is True
    assert out["executions"] == []


@pytest.mark.parametrize("name", ["macd", "rsi", "bollinger", "grid"])
def test_signals_are_invariant_when_future_bars_are_appended(name):
    df = synthetic_ohlcv(180, seed=19)
    cut = 130
    params = {
        "macd": {"fast": 8, "slow": 21, "signal": 5},
        "rsi": {"period": 7},
        "bollinger": {"period": 15, "devfactor": 1.5},
        "grid": {"grid_pct": 0.04, "grid_count": 4},
    }[name]
    full = run_backtest(df, "600519", strategy=name, **params)
    prefix = run_backtest(df.iloc[:cut].copy(), "600519", strategy=name, **params)
    cutoff = str(df["date"].iloc[cut - 1])[:10]
    full_fills = [e for e in full["executions"] if e["date"] <= cutoff]
    assert full_fills == prefix["executions"]
    full_equity = [p for p in full["equity_curve"] if p["date"] <= cutoff]
    assert full_equity == prefix["equity_curve"]


@pytest.mark.parametrize(("name", "params"), [
    ("macd", {"fast": 5, "slow": 12, "signal": 3}),
    ("rsi", {"period": 3}),
    ("bollinger", {"period": 5}),
    ("grid", {"grid_pct": 0.04, "grid_count": 3}),
])
def test_strategy_walk_forward_uses_existing_fold_schema(name, params):
    df = _df([100.0 + i * 0.1 for i in range(60)])
    out = walk_forward_strategy(
        df, "600519", strategy=name, param_grid=[params],
        train=40, oos=15, step=15, max_folds=1,
    )
    assert out["ok"] is True
    assert out["n_folds"] == 1
    fold = out["folds"][0]
    assert {key: fold["best_params"][key] for key in params} == params
    assert set(fold["best_params"]) == set(run_backtest(
        df.head(40), "600519", strategy=name, params=params,
    )["params"])
    assert {"fold_id", "best_params", "is_sharpe", "oos_sharpe",
            "oos_sharpe_ci", "decay", "oos_return"} <= set(fold)
    assert len(fold["oos_sharpe_ci"]) == 2


@pytest.mark.parametrize("name", ["macd", "rsi", "bollinger", "grid"])
def test_full_result_hash_is_stable(name):
    df = synthetic_ohlcv(180, seed=23)
    kwargs = {"strategy": name, "slippage": 0.001}
    first = run_backtest(df, "600519", **kwargs)
    second = run_backtest(df.sample(frac=1, random_state=1), "600519", **kwargs)
    digest = lambda result: hashlib.sha256(
        json.dumps(result, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    assert digest(first) == digest(second)


def test_grid_partial_sell_allocates_entry_commission_once():
    executions = [
        {"date": "2024-01-02", "side": "buy", "price": 10.0,
         "size": 200, "commission": 10.0},
        {"date": "2024-01-03", "side": "sell", "price": 11.0,
         "size": 100, "commission": 6.0},
        {"date": "2024-01-04", "side": "sell", "price": 12.0,
         "size": 100, "commission": 7.0},
    ]
    trips = pair_lot_round_trips(executions)
    assert [t["size"] for t in trips] == [100, 100]
    assert trips[0]["pnl"] == pytest.approx(89.0)  # 100 - 5 - 6
    assert trips[1]["pnl"] == pytest.approx(188.0)  # 200 - 5 - 7


def test_dual_ma_behavior_and_params_are_unchanged(ohlcv):
    out = run_backtest(ohlcv, "600519", 5, 20)
    assert out["params"] == {"fast": 5, "slow": 20}
    assert out["metrics"]["trade_count"] == 14
    assert out["final_value"] == 816960.64
    assert len(out["executions"]) == 29
    assert DualMAStrategy.grid() == [
        {"fast": 5, "slow": 20}, {"fast": 5, "slow": 60},
        {"fast": 5, "slow": 120}, {"fast": 10, "slow": 20},
        {"fast": 10, "slow": 60}, {"fast": 10, "slow": 120},
        {"fast": 20, "slow": 60}, {"fast": 20, "slow": 120},
    ]
