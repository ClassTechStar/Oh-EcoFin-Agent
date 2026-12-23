"""Alpha158 风格 158 因子与安全表达式引擎（第二轮方案 §11）。"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from backend.quant import factors as legacy_factors
from backend.quant.alpha158 import (
    ALPHA158_NOTE,
    FACTOR_SPECS,
    GROUPS,
    MAX_WINDOW,
    FactorEngine,
    eval_expr,
    validate_expression,
)
from backend.quant.fixtures import synthetic_ohlcv

ROOT = Path(__file__).resolve().parent.parent


def _sample_df(n: int = 60) -> pd.DataFrame:
    i = np.arange(n, dtype=float)
    close = 10.0 + 0.35 * i + 0.4 * np.sin(i)
    vol = 1000.0 + 50.0 * i + 30.0 * np.cos(i * 0.7)
    return pd.DataFrame({
        "date": pd.bdate_range("2026-01-01", periods=n).strftime("%Y-%m-%d"),
        "open": close - 0.15 * np.cos(i), "high": close + 0.8, "low": close - 0.7,
        "close": close, "volume": vol,
    })


# ---------- 目录契约 ----------

def test_catalog_exact_158_unique_groups_and_fields():
    assert len(FACTOR_SPECS) == 158
    names = [s["name"] for s in FACTOR_SPECS]
    assert len(set(names)) == 158
    assert set(GROUPS) == {"rolling_stats", "time_series", "price_volume"}
    counts = {g: sum(1 for s in FACTOR_SPECS if s["group"] == g) for g in GROUPS}
    assert all(c > 0 for c in counts.values()) and sum(counts.values()) == 158
    assert counts == {"rolling_stats": 58, "time_series": 50, "price_volume": 50}
    for s in FACTOR_SPECS:
        assert {"name", "expr", "window", "group"} <= set(s)
        assert isinstance(s["window"], int) and 0 <= s["window"] <= MAX_WINDOW
        assert s["group"] in GROUPS and s["expr"]
    assert ALPHA158_NOTE == "参考 qlib Alpha158 表达式风格，非复现其数据集"


# ---------- 5+ 手算因子逐值对拍（误差 < 1e-10） ----------

def test_five_hand_computed_factors_within_1e_10():
    df = _sample_df(50)
    close, vol = df["close"].to_numpy(), df["volume"].to_numpy()

    # 1) Ref(close, 2)
    ref = eval_expr("Ref(close, 2)", df).to_numpy()
    assert np.isnan(ref[:2]).all()
    for t in range(2, len(close)):
        assert abs(ref[t] - close[t - 2]) < 1e-10

    # 2) Mean(close, 4)
    mean = eval_expr("Mean(close, 4)", df).to_numpy()
    assert np.isnan(mean[:3]).all()
    for t in range(3, len(close)):
        expected = sum(close[t - 3:t + 1]) / 4.0
        assert abs(mean[t] - expected) < 1e-10

    # 3) Std(close, 4)（样本标准差 ddof=1）
    std = eval_expr("Std(close, 4)", df).to_numpy()
    for t in range(3, len(close)):
        expected = float(np.std(close[t - 3:t + 1], ddof=1))
        assert abs(std[t] - expected) < 1e-10

    # 4) Delta / Roc（两个都手算对拍）
    delta = eval_expr("Delta(close, 3)", df).to_numpy()
    roc = eval_expr("Roc(close, 3)", df).to_numpy()
    for t in range(3, len(close)):
        assert abs(delta[t] - (close[t] - close[t - 3])) < 1e-10
        assert abs(roc[t] - (close[t] / close[t - 3] - 1.0)) < 1e-10

    # 5) Corr(close, volume, 5) 与 KBAR/线性回归补充对拍
    corr = eval_expr("Corr(close, volume, 5)", df).to_numpy()
    for t in range(4, len(close)):
        expected = float(np.corrcoef(close[t - 4:t + 1], vol[t - 4:t + 1])[0, 1])
        assert abs(corr[t] - expected) < 1e-10

    kbar = eval_expr("(high - low) / Ref(close, 1)", df).to_numpy()
    for t in range(1, len(close)):
        assert abs(kbar[t] - (df["high"].iloc[t] - df["low"].iloc[t]) / close[t - 1]) < 1e-10


def test_linear_regression_operators_slope_rsquare_resi_exact():
    n = 20
    y = 3.0 * np.arange(n, dtype=float) + 7.0  # 精确线性序列 y = 3x + 7
    df = pd.DataFrame({"close": y})
    slope = eval_expr("Slope(close, 6)", df).to_numpy()
    rsq = eval_expr("Rsquare(close, 6)", df).to_numpy()
    resi = eval_expr("Resi(close, 6)", df).to_numpy()
    for t in range(5, n):
        assert abs(slope[t] - 3.0) < 1e-10
        assert abs(rsq[t] - 1.0) < 1e-10
        assert abs(resi[t]) < 1e-10


# ---------- warmup NaN 位置 ----------

def test_warmup_nan_positions_exact():
    df = _sample_df(30)
    mean = eval_expr("Mean(close, 10)", df).to_numpy()
    assert np.isnan(mean[:9]).all() and np.isfinite(mean[9])

    ref = eval_expr("Ref(close, 5)", df).to_numpy()
    assert np.isnan(ref[:5]).all() and np.isfinite(ref[5])

    delta = eval_expr("Delta(close, 5)", df).to_numpy()
    assert np.isnan(delta[:5]).all() and np.isfinite(delta[5])

    corr = eval_expr("Corr(close, volume, 6)", df).to_numpy()
    assert np.isnan(corr[:5]).all() and np.isfinite(corr[5])


# ---------- 158 全量计算、元数据与截断因果性 ----------

def test_all_158_on_synthetic_kline_with_meta_and_truncation_invariance():
    df = synthetic_ohlcv(days=320, seed=42)
    engine = FactorEngine()
    full = engine.compute(df)
    assert list(full.columns) == [s["name"] for s in FACTOR_SPECS]
    assert full.shape == (320, 158)
    meta = full.attrs["metadata"]
    assert meta["count"] == 158 and meta["groups"] == {"rolling_stats": 58, "time_series": 50, "price_volume": 50}
    assert meta["note"] == ALPHA158_NOTE and meta["causal"] is True
    assert (full.notna().sum() >= 100).all()  # 每列都有充分非 warmup 有效值

    # 截断前 200 行后重算：历史 200 行 158 列因子逐列不变（无未来函数）
    trunc = engine.compute(df.iloc[:200].copy())
    aligned_full = full.loc[trunc.index]
    for col in full.columns:
        a, b = aligned_full[col].to_numpy(), trunc[col].to_numpy()
        assert np.allclose(a, b, rtol=1e-12, atol=1e-12, equal_nan=True), f"因子 {col} 截断后历史值改变"

    # names 子集与 compute_with_meta 元组接口
    subset = engine.compute(df, names=["rs_mean_ret_5", "ts_roc_10", "pv_vol_ratio_5"])
    assert list(subset.columns) == ["rs_mean_ret_5", "ts_roc_10", "pv_vol_ratio_5"]
    out_pair, meta_pair = engine.compute_with_meta(df, names=["rs_mean_ret_5"])
    assert list(out_pair.columns) == ["rs_mean_ret_5"] and meta_pair["count"] == 1

    # 兼容层接入 factors.py，旧 ic_decay 签名不动
    compat = legacy_factors.compute_alpha158_factors(df, names=["rs_mean_ret_5"])
    assert list(compat.columns) == ["rs_mean_ret_5"]
    assert list(legacy_factors.ic_decay({}, {}).keys()) == [1, 5, 10, 20, 60]


def test_bare_ohlcv_without_date_and_multi_symbol_panel():
    df = synthetic_ohlcv(days=80, seed=7).drop(columns=["date"])
    out = FactorEngine().compute(df, names=["rs_mean_ret_5", "pv_vol_ratio_5"])
    assert len(out) == 80 and out.index.equals(df.index)

    a = synthetic_ohlcv(days=70, seed=1).assign(symbol="AAA")
    b = synthetic_ohlcv(days=70, seed=2).assign(symbol="BBB")
    panel = pd.concat([a, b], ignore_index=True)
    out_p = FactorEngine().compute(panel, names=["rs_mean_ret_5", "pv_vol_ratio_5"])
    assert len(out_p) == 140 and list(out_p.columns) == ["rs_mean_ret_5", "pv_vol_ratio_5"]
    single_a = FactorEngine().compute(a.drop(columns=["symbol"]), names=["rs_mean_ret_5"])
    got_a = out_p.loc[panel["symbol"] == "AAA", "rs_mean_ret_5"]
    assert np.allclose(got_a.to_numpy(), single_a["rs_mean_ret_5"].to_numpy(), equal_nan=True)


# ---------- 恶意表达式与边界拒绝 ----------

@pytest.mark.parametrize("bad", [
    "__import__('os').system('whoami')",
    "close.__class__",
    "open('C:/Windows/win.ini')",
    "eval('1+1')",
    "exec('1+1')",
    "getattr(close, 'shift')",
    "Mean(close, 10000)",
    "Mean(close, -5)",
    "Mean(close, 0)",
    "Ref(close, 501)",
    "Mean(close, 2.5)",
    "Mean(close, w)",
    "Mean(close, True)",
    "Sum(close, 5, 2)",
    "Corr(close, volume)",
    "Mean(close, w=5)",
    "close[0]",
    "[x for x in close]",
    "__builtins__",
    "lambda: close",
    "foo(close, 5)",
    "close > 1 and close < 2",
    "1 // 2",
    "unknown_col / close",
    "If(close > 1, close,)",
])
def test_malicious_and_invalid_expressions_rejected(bad):
    df = _sample_df(20)
    with pytest.raises(ValueError):
        validate_expression(bad)
    with pytest.raises(ValueError):
        eval_expr(bad, df)


def test_injection_cannot_touch_filesystem_and_source_has_no_builtin_eval(tmp_path):
    marker = tmp_path / "pwned.txt"
    expr = f"__import__('pathlib').Path('{marker.as_posix()}').touch()"
    with pytest.raises(ValueError):
        eval_expr(expr, _sample_df(10))
    assert not marker.exists(), "恶意表达式执行了文件写入！"

    # 静态扫描 alpha158.py 源码 AST：确保不存在内建 eval/exec/__import__/compile 调用
    src_tree = ast.parse((ROOT / "backend/quant/alpha158.py").read_text(encoding="utf-8"))
    for node in ast.walk(src_tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in ("eval", "exec", "__import__", "compile")


def test_unknown_factor_name_and_empty_df_rejected():
    engine = FactorEngine()
    with pytest.raises(KeyError):
        engine.compute(_sample_df(10), names=["not_exist_factor"])
    with pytest.raises(ValueError):
        engine.compute(pd.DataFrame())


def test_future_function_scanner_zero_warnings():
    proc = subprocess.run([sys.executable, "scripts/scan_future_functions.py"],
                          cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0 and "零报警" in proc.stdout
