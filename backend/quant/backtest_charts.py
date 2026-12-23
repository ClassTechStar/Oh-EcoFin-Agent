"""回测四图纯函数与 ECharts 规格（第二轮 §13 / §2.6#6 ma_robo 回测可视化四件）。

四张图：
1. ``nav_comparison``   净值对比（策略 vs 基准）；
2. ``underwater``       水下回撤曲线（严格 ≤0，取 ``nav / running_max(nav) - 1``）；
3. ``monthly_heatmap``  月度收益热力图（按自然月**复利** ``prod(1+r)-1``，矩阵形状 ``len(years) × 12``）；
4. ``risk_return``      风险收益拆解（年化收益/年化波动/夏普/索提诺/最大回撤幅度/卡玛/月度胜率 对比）。

全部纯计算、无随机、零网络零密钥；ECharts option 不含 JS 函数字符串，低端模式支持
``animation=False`` 与折线/散点降采样预算 ``max_points``。
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

ANNUALIZATION_DAYS = 244
MONTH_LABELS = [f"{m}月" for m in range(1, 13)]


def _clean_returns(values: Any, name: str = "returns") -> list[float]:
    if values is None:
        raise ValueError(f"{name} 不能为空")
    if isinstance(values, pd.Series):
        values = values.tolist()
    elif isinstance(values, pd.DataFrame):
        values = values.iloc[:, 0].tolist()
    if not isinstance(values, (list, tuple, np.ndarray)):
        raise ValueError(f"{name} 必须是数值序列")
    out = []
    for i, v in enumerate(values):
        if isinstance(v, bool):
            raise ValueError(f"{name}[{i}] 不能为布尔值")
        try:
            f = float(v)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name}[{i}] 非法数值: {v!r}") from exc
        if not math.isfinite(f) or f <= -1.0:
            raise ValueError(f"{name}[{i}] 必须为有限数且大于 -100% 亏损下限，收到 {f}")
        out.append(f)
    if len(out) < 2:
        raise ValueError(f"{name} 至少需要 2 期数据，收到 {len(out)} 期")
    return out


def _resolve_dates(n: int, dates: Any) -> tuple[list[str], bool]:
    if dates is None:
        idx = pd.bdate_range("2024-01-02", periods=n)
        return [d.strftime("%Y-%m-%d") for d in idx], True
    ds = [str(d)[:10] for d in dates]
    if len(ds) < n:
        raise ValueError(f"dates 长度 {len(ds)} 小于收益序列长度 {n}")
    ds = ds[:n]
    for d in ds:
        date.fromisoformat(d)
    if any(ds[i] >= ds[i + 1] for i in range(n - 1)):
        raise ValueError("dates 必须严格按时间升序排列")
    return ds, False


def _max_drawdown_series(nav: np.ndarray) -> np.ndarray:
    peak = np.maximum.accumulate(nav)
    return nav / np.maximum(peak, 1e-12) - 1.0


def _annual_stats(returns: list[float], rf_annual: float) -> dict[str, float | None]:
    r = np.asarray(returns, dtype=float)
    n = len(r)
    nav = np.cumprod(1.0 + r)
    ann_ret = float(nav[-1] ** (ANNUALIZATION_DAYS / n) - 1.0)
    vol = float(r.std(ddof=1) * math.sqrt(ANNUALIZATION_DAYS))
    rf_daily = float(rf_annual) / ANNUALIZATION_DAYS
    excess = r - rf_daily
    sharpe = float(excess.mean() / r.std(ddof=1) * math.sqrt(ANNUALIZATION_DAYS)) if r.std(ddof=1) > 1e-12 else 0.0
    downside = np.minimum(r - rf_daily, 0.0)
    down_dev = float(np.sqrt(np.mean(downside ** 2)) * math.sqrt(ANNUALIZATION_DAYS))
    sortino = float((ann_ret - rf_annual) / down_dev) if down_dev > 1e-12 else 0.0
    mdd = float(_max_drawdown_series(nav).min())
    calmar = float(ann_ret / abs(mdd)) if mdd < -1e-12 else None
    return {
        "annual_return": round(ann_ret, 6), "volatility": round(vol, 6),
        "sharpe": round(sharpe, 4), "sortino": round(sortino, 4),
        "max_drawdown": round(mdd, 6), "calmar": round(calmar, 4) if calmar is not None else None,
        "total_return": round(float(nav[-1] - 1.0), 6),
    }


def _monthly_compound(returns: list[float], dates: list[str]) -> dict[str, Any]:
    buckets: dict[tuple[int, int], list[float]] = {}
    for r, d in zip(returns, dates, strict=True):
        dt = date.fromisoformat(d)
        buckets.setdefault((dt.year, dt.month), []).append(r)
    years = sorted({y for y, _ in buckets})
    m_rows: list[list[float | None]] = []
    cells: list[list[float | int]] = []
    win_months = 0
    total_months = 0
    for y_idx, y in enumerate(years):
        row: list[float | None] = []
        for m in range(1, 13):
            rs = buckets.get((y, m))
            if not rs:
                row.append(None)
                continue
            val = float(np.prod([1.0 + x for x in rs]) - 1.0)  # 复利口径
            val_r = round(val, 6)
            row.append(val_r)
            cells.append([m - 1, y_idx, round(val * 100.0, 4)])  # ECharts 热力图使用百分数数值
            win_months += 1 if val > 0 else 0
            total_months += 1
        m_rows.append(row)
    return {
        "years": years, "months": MONTH_LABELS,
        "matrix": m_rows, "cells": cells, "unit": "%",
        "value_semantics": "每月日收益按复利 prod(1+r_d)-1 计算；matrix 存小数比率，ECharts series 存百分数数值",
        "monthly_win_rate": round(win_months / total_months, 4) if total_months else 0.0,
    }


def _line_option(title: str, dates: list[str], series: list[tuple[str, list[float]]],
                 animation: bool, y_name: str = "") -> dict:
    return {
        "animation": bool(animation),
        "title": {"text": title},
        "tooltip": {"trigger": "axis"},
        "legend": {"data": [s[0] for s in series]},
        "xAxis": {"type": "category", "data": dates},
        "yAxis": {"type": "value", "name": y_name},
        "series": [{
            "type": "line", "name": name, "data": vals, "smooth": False,
            "showSymbol": len(dates) <= 40, "connectNulls": True,
            **({"areaStyle": {"opacity": 0.25}} if "回撤" in title else {}),
        } for name, vals in series],
    }


def _downsample_indices(n: int, max_points: int) -> list[int]:
    cap = max(2, int(max_points))
    if n <= cap:
        return list(range(n))
    return sorted({int(round(i * (n - 1) / (cap - 1))) for i in range(cap)})


def backtest_four_series(strategy_returns: Any, benchmark_returns: Any = None, *,
                         dates: Any = None, rf_annual: float = 0.02,
                         max_points: int = 1000, animation: bool = True) -> dict[str, Any]:
    """计算回测四图全部序列与四份 ECharts option（数学纯函数，可直接单测金样）。"""
    sr = _clean_returns(strategy_returns, "strategy_returns")
    n = len(sr)
    bench_provided = benchmark_returns is not None
    if bench_provided:
        br = _clean_returns(benchmark_returns, "benchmark_returns")
        m = min(n, len(br))
        sr, br = sr[:m], br[:m]
    else:
        m = n
        br = [0.0] * m
    ds, dates_generated = _resolve_dates(m, dates)
    if dates is not None and len(dates) != n:
        raise ValueError("显式 dates 长度必须与 strategy_returns 完全一致")

    s_nav = np.cumprod([1.0 + r for r in sr])
    b_nav = np.cumprod([1.0 + r for r in br])
    s_dd = _max_drawdown_series(s_nav)
    b_dd = _max_drawdown_series(b_nav)

    idxs = _downsample_indices(m, max_points)
    ds_d = [ds[i] for i in idxs]
    s_nav_d = [round(float(s_nav[i]), 6) for i in idxs]
    b_nav_d = [round(float(b_nav[i]), 6) for i in idxs]
    s_dd_d = [round(float(s_dd[i]), 6) for i in idxs]  # ≤0

    monthly = _monthly_compound(sr, ds)
    s_stats = _annual_stats(sr, rf_annual)
    b_stats = _annual_stats(br, rf_annual)
    monthly_win = monthly["monthly_win_rate"]

    risk_labels = ["年化收益%", "年化波动%", "夏普比率", "索提诺比率", "最大回撤%", "卡玛比率", "月度胜率%"]
    b_monthly_win = _monthly_compound(br, ds)["monthly_win_rate"] if bench_provided else 0.0

    def _risk_vals(st: dict, mwin: float) -> list[float]:
        calmar = st["calmar"] if st["calmar"] is not None else 0.0
        return [round(float(st["annual_return"]) * 100, 4), round(float(st["volatility"]) * 100, 4),
                round(float(st["sharpe"]), 4), round(float(st["sortino"]), 4),
                round(float(st["max_drawdown"]) * 100, 4), round(float(calmar), 4),
                round(mwin * 100, 4)]

    s_rv, b_rv = _risk_vals(s_stats, monthly_win), _risk_vals(b_stats, b_monthly_win)
    nav_opt = _line_option("净值对比（起点=1.0）", ds_d, [("策略净值", s_nav_d), ("基准净值", b_nav_d)], animation, "净值")
    dd_opt = _line_option("水下回撤曲线（≤0）", ds_d, [("策略水下回撤", s_dd_d)], animation, "回撤")
    heat_opt = {
        "animation": False,
        "title": {"text": "月度收益热力图（复利 %）"},
        "tooltip": {},
        "xAxis": {"type": "category", "data": MONTH_LABELS},
        "yAxis": {"type": "category", "data": [str(y) for y in monthly["years"]]},
        "visualMap": {"min": -10, "max": 10, "calculable": True, "orient": "horizontal"},
        "series": [{"type": "heatmap", "name": "月收益率%", "data": monthly["cells"]}],
    }
    risk_opt = {
        "animation": bool(animation),
        "title": {"text": "风险收益拆解（策略 vs 基准）"},
        "tooltip": {},
        "legend": {"data": ["策略", "基准"]},
        "xAxis": {"type": "category", "data": risk_labels},
        "yAxis": {"type": "value"},
        "series": [{"type": "bar", "name": "策略", "data": s_rv},
                   {"type": "bar", "name": "基准", "data": b_rv}],
    }

    return {
        "ok": True, "n_observations": m, "dates_generated": dates_generated,
        "max_points": max(2, int(max_points)), "points_returned": len(ds_d),
        "downsampled": len(idxs) < m, "animation": bool(animation),
        "benchmark_provided": bench_provided,
        "nav_comparison": {
            "dates": ds_d, "strategy": s_nav_d, "benchmark": b_nav_d,
            "full_count": m, "count": len(ds_d), "option": nav_opt,
        },
        "underwater": {
            "dates": ds_d, "drawdown": s_dd_d, "benchmark_drawdown": [round(float(b_dd[i]), 6) for i in idxs],
            "max_drawdown": round(float(s_dd.min()), 6), "non_positive": all(v <= 0.0 for v in s_dd),
            "option": dd_opt,
        },
        "monthly_heatmap": {**monthly, "option": heat_opt},
        "risk_return": {
            "labels": risk_labels, "strategy": s_rv, "benchmark": b_rv,
            "strategy_stats": s_stats, "benchmark_stats": b_stats, "option": risk_opt,
        },
        "summary": {**s_stats, "monthly_win_rate": monthly_win},
        "disclaimer": "教学演示回测四图，历史与模拟序列不代表未来收益，不构成投资建议。",
    }


def build_four_chart_blocks(four: dict[str, Any]) -> list[dict[str, Any]]:
    """把四图结果包装为四个 portfolio 类型报告块（走 _finalize 带 spec_hash/result_hash 过 G4 审计）。"""
    max_points = int(four.get("max_points") or 1000)
    return [
        {
            "type": "portfolio", "view": "nav_comparison",
            "title": "回测四图①：策略与基准净值对比",
            "payload": {"four": four, "view": "nav_comparison", "max_points": max_points},
        },
        {
            "type": "portfolio", "view": "underwater",
            "title": "回测四图②：水下回撤曲线（≤0）",
            "payload": {"four": four, "view": "underwater", "max_points": max_points},
        },
        {
            "type": "portfolio", "view": "monthly_heatmap",
            "title": "回测四图③：月度收益热力图（复利口径）",
            "payload": {"four": four, "view": "monthly_heatmap", "max_points": max_points},
        },
        {
            "type": "portfolio", "view": "risk_return",
            "title": "回测四图④：风险收益拆解",
            "payload": {"four": four, "view": "risk_return", "max_points": max_points},
        },
    ]
