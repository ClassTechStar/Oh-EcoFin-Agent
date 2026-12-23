"""S2 §7 walk-forward 默认 purge/embargo、真实 n_trials 与 PSR/DSR 输出测试。"""

from __future__ import annotations

import pytest

from backend.quant.backtest import DualMAStrategy, walk_forward_strategy
from backend.quant.fixtures import synthetic_ohlcv
from backend.quant.walkforward import (
    DEFAULT_EMBARGO_BARS,
    LABEL_WINDOW_BARS,
    make_folds,
    walk_forward,
)


def test_defaults_declared_as_label_window_and_five():
    assert LABEL_WINDOW_BARS == 5 and DEFAULT_EMBARGO_BARS == 5
    sorted_df = synthetic_ohlcv(1300, seed=11).sort_values("date").reset_index(drop=True)
    pos_map = {d: i for i, d in enumerate(sorted_df["date"])}
    folds = make_folds(sorted_df, max_folds=4)
    assert len(folds) == 4
    for f in folds:
        assert len(f.train_df) == 504 and len(f.oos_df) == 126
        last_train_pos = pos_map[f.train_df["date"].iloc[-1]]
        first_oos_pos = pos_map[f.oos_df["date"].iloc[0]]
        assert first_oos_pos - last_train_pos - 1 == LABEL_WINDOW_BARS + DEFAULT_EMBARGO_BARS == 10


def test_custom_purge_embargo_controls_gap_width():
    df = synthetic_ohlcv(1300, seed=12).sort_values("date").reset_index(drop=True)
    folds = make_folds(df, purge=8, embargo=2, max_folds=1)
    f = folds[0]
    pos_map = {d: i for i, d in enumerate(df["date"])}
    gap = pos_map[f.oos_df["date"].iloc[0]] - pos_map[f.train_df["date"].iloc[-1]] - 1
    assert gap == 10
    assert len(f.train_df) == 504 and len(f.oos_df) == 126


def test_walk_forward_returns_psr_dsr_and_real_n_trials():
    df = synthetic_ohlcv(1100, seed=13)
    out = walk_forward(df, "600519", max_folds=2)
    expected_grid = len(DualMAStrategy.grid())
    assert out["ok"] is True and out["n_folds"] == 2
    assert out["n_trials"] == expected_grid and out["n_trials"] > 1  # 真实网格试验数非假 1
    assert out["purge_bars"] == 5 and out["embargo_bars"] == 5
    assert out["executed"] is True and out["reason"]
    for key in ("psr", "dsr"):
        assert 0.0 <= out[key] <= 1.0
    assert 0.0 <= out["dsr"] <= out["psr"] <= 1.0  # n_trials>1 时阈值 SR*>0，故 DSR 必 ≤ PSR
    for fold in out["folds"]:
        assert fold["n_trials"] == expected_grid
        assert 0.0 <= fold["psr"] <= 1.0 and 0.0 <= fold["dsr"] <= 1.0


def test_walk_forward_insufficient_data_marks_not_executed():
    df = synthetic_ohlcv(100, seed=14)
    out = walk_forward(df, "600519")
    assert out["ok"] is False and out["executed"] is False
    assert out["dsr"] == 0.0 and out["reason"]


def test_walk_forward_strategy_accepts_explicit_gap_and_dsr():
    df = synthetic_ohlcv(120, seed=15)
    grid = [{"fast": 3, "slow": 8, "signal": 2}, {"fast": 5, "slow": 12, "signal": 3}]
    out = walk_forward_strategy(df, "600519", strategy="macd", param_grid=grid,
                                train=40, oos=15, step=15, max_folds=2, purge=4, embargo=2)
    assert out["ok"] is True and out["n_folds"] >= 1
    assert out["purge_bars"] == 4 and out["embargo_bars"] == 2
    assert out["n_trials"] == 2 and 0.0 <= out["dsr"] <= out["psr"] <= 1.0


def test_make_folds_rejects_negative_gap():
    df = synthetic_ohlcv(1000, seed=16)
    with pytest.raises(ValueError):
        make_folds(df, purge=-1)
