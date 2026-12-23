"""量化研究指标：IC 衰减与半衰期、多模型方差降权、多策略并排与三级风控（第二轮 §11）。

口径常量：
- IC 衰减前瞻收益仅用于事后评估（T 日信号对 T+h 价格收益），Spearman Rank IC 用 rank 后 Pearson 计算
  （纯 pandas，Android 无 scipy 亦可运行）；
- 半衰期规则 ``HALF_LIFE_RULE``：|IC_h| 首次降至 |IC_1| 的一半处做相邻点线性插值（右删失如实返回 None）；
- 方差降权：``w_i ∝ base_w_i / (1 + λ · var_i / mean(var))``（多模型截面方差大者降权）；
- 三级风控表只产生演示状态标志，绝不触发真实下单。
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from backend.engine.prompts import DISCLAIMER
from backend.memory.settlement import add_trading_days
from backend.quant.backtest import simulate_weight_backtest

HALF_LIFE_RULE = "abs_ic_halving_linear_interpolation_v1"
HALF_LIFE_THRESHOLD_RATIO = 0.5
DEFAULT_IC_HORIZONS: tuple[int, ...] = tuple(range(1, 11))
VARIANCE_DOWNWEIGHT_FORMULA = "w_i ∝ base_w_i * 1/(1 + lam*var_i/mean(var))"

COMPARABLE_STRATEGIES: tuple[str, ...] = ("dual_ma", "momentum", "factor_score", "buy_hold")


# ---------- IC 衰减（连续 T+1..T+10） ----------


def _spearman_rank_series(x: pd.Series, y: pd.Series) -> float:
    joined = pd.concat([x, y], axis=1, keys=["a", "b"]).dropna()
    if len(joined) < 3 or joined["a"].std() == 0 or joined["b"].std() == 0:
        return float("nan")
    val = float(joined["a"].rank().corr(joined["b"].rank()))
    return val


def _ic_for_horizon_single(signal: pd.Series, price: pd.Series, h: int,
                           min_points: int) -> tuple[float, int]:
    forward_ret = price.shift(-h) / price - 1.0  # 未来收益仅用于事后评估
    joined = pd.concat([signal.rename("s"), forward_ret.rename("r")], axis=1).dropna()
    if len(joined) < min_points:
        return float("nan"), int(len(joined))
    rho = _spearman_rank_series(joined["s"], joined["r"])
    return rho, int(len(joined))


def _ic_for_horizon_panel(signal: pd.DataFrame, price: pd.DataFrame, h: int,
                          min_cross_section: int) -> tuple[float, int]:
    s_al, p_al = signal.align(price, join="inner", axis=0)
    forward_ret = p_al.shift(-h) / p_al - 1.0  # 未来收益仅用于事后评估
    valid_n = (s_al.notna() & forward_ret.notna()).sum(axis=1)
    valid_dates = valid_n[valid_n >= min_cross_section].index
    if len(valid_dates) == 0:
        return float("nan"), 0
    sr = s_al.loc[valid_dates].rank(axis=1)
    fr = forward_ret.loc[valid_dates].rank(axis=1)
    daily_ic = sr.corrwith(fr, axis=1).dropna()
    return (float(daily_ic.mean()), int(len(daily_ic))) if len(daily_ic) else (float("nan"), 0)


def _estimate_half_life(horizons: list[int], ic_vals: list[float]) -> tuple[float | None, bool, str]:
    pts = [(int(h), abs(float(v))) for h, v in zip(horizons, ic_vals, strict=False)
           if v is not None and math.isfinite(float(v))]
    if not pts or pts[0][1] < 1e-12:
        return None, False, "|IC_1| 为 0 或缺失，无法定义半衰期"
    target = HALF_LIFE_THRESHOLD_RATIO * pts[0][1]
    prev_h, prev_a = pts[0]
    for h, a in pts[1:]:
        if a <= target and prev_a > target:
            span = prev_a - a
            frac = (prev_a - target) / span if span > 1e-12 else 0.0
            hl = prev_h + frac * (h - prev_h)
            return round(float(hl), 4), False, "线性插值首次降至 |IC_1| 一半（左闭右开连续交易日刻度）"
        prev_h, prev_a = h, a
    return None, True, f"在 {int(horizons[-1])} 个交易日内未衰减至 |IC_1| 的一半（右删失，不外推伪造）"


def ic_decay(signal, returns, horizons=DEFAULT_IC_HORIZONS, *,
             returns_is_price: bool = True, min_cross_section: int = 5,
             min_single_points: int = 20) -> dict:
    """计算 T+1..T+h 的 Rank IC 衰减曲线与半衰期。

    - ``returns`` 默认传**收盘价序列/面板**（``returns_is_price=True``，用交易日 shift 计算未来 h 日收益）；
      若为单期日收益率序列可传 ``returns_is_price=False``，先还原价格水平再计算前瞻收益。
    - ``signal`` 支持面板 DataFrame（index=交易日, columns=标的）或单标的 Series；
      面板输出逐日截面 Spearman IC 的均值，单序列输出时序 Spearman IC。
    注意：``factors.py`` 旧版离散 ``ic_decay(dict, dict)`` 保持不变，二者各司其职。
    """
    h_list = [int(h) for h in horizons]
    if not h_list or any(h < 1 or h > 252 for h in h_list) or h_list != sorted(set(h_list)):
        raise ValueError("horizons 必须是 1–252 内严格递增的整数序列")

    price = returns if returns_is_price else (1.0 + returns).cumprod()
    is_panel = isinstance(signal, pd.DataFrame)
    ic_vals: list[float] = []
    n_obs: list[int] = []
    for h in h_list:
        if is_panel:
            ic, n_used = _ic_for_horizon_panel(signal, price, h, int(min_cross_section))
        else:
            ic, n_used = _ic_for_horizon_single(
                pd.Series(signal), pd.Series(price), h, int(min_single_points))
        ic_vals.append(round(float(ic), 6) if math.isfinite(ic) else float("nan"))
        n_obs.append(int(n_used))

    finite_vals = [v for v in ic_vals if math.isfinite(v)]
    hl, censored, note = _estimate_half_life(h_list, ic_vals)
    ic_clean = [None if not math.isfinite(v) else float(v) for v in ic_vals]
    ic1 = ic_clean[0] if ic_clean else None
    return {
        "ok": bool(finite_vals), "executed": True,
        "mode": "cross_sectional_panel" if is_panel else "time_series_single",
        "horizons": h_list,
        "ics": {int(h): v for h, v in zip(h_list, ic_clean, strict=False)},
        "ic_by_horizon": {str(h): v for h, v in zip(h_list, ic_clean, strict=False)},
        "ic_values": ic_clean, "ic1": ic1,
        "ic_curve": [{"horizon": int(h), "ic": v, "abs_ic": abs(v) if v is not None else None}
                     for h, v in zip(h_list, ic_clean, strict=False)],
        "n_periods": n_obs, "half_life": hl, "halflife": hl,
        "half_life_censored": bool(censored), "half_life_rule": HALF_LIFE_RULE,
        "half_life_note": note,
        "forward_return_used_only_for_eval": True,
        "note": "本轮补连续 T+1..T+10 Rank IC 与半衰期；旧 factors.ic_decay 离散 1/5/10/20/60 保持不变",
    }


# ---------- 多模型预测方差降权 ----------


def variance_downweight(predictions: Any, base_weights: Any = None,
                        lam: float = 1.0) -> dict[str, float]:
    """按多模型预测截面方差 ``1/(1+λ·归一方差)`` 降权并归一（返回 {symbol: weight}）。"""
    lam_f = float(lam)
    if not math.isfinite(lam_f) or lam_f < 0:
        raise ValueError("lam 必须为非负有限数值")
    df = pd.DataFrame(predictions)
    if df.empty or df.shape[1] < 2:
        # 只有一个模型时没有分歧方差：退化为 base_weights 或等权
        syms = list(df.index) if not df.empty else []
        return _normalize_weights(pd.Series(1.0, index=syms), base_weights)
    counts = df.notna().sum(axis=1)
    var = df.where(counts >= 2).var(axis=1, ddof=0).dropna()
    return _apply_variance_penalty(var, base_weights, lam_f)


def _normalize_weights(raw: pd.Series, base_weights: Any) -> dict[str, float]:
    if base_weights is not None and len(raw):
        base = pd.Series(base_weights, dtype=float).reindex(raw.index).fillna(0.0).clip(lower=0.0)
        raw = base
    total = float(raw.sum())
    out = raw / total if total > 0 else pd.Series(1.0 / len(raw), index=raw.index) if len(raw) else raw
    return {str(k): float(v) for k, v in out.items()}


def _apply_variance_penalty(var: pd.Series, base_weights: Any, lam: float) -> dict[str, float]:
    mean_var = float(var.mean()) if len(var) else 0.0
    norm_var = var / mean_var if mean_var > 1e-18 else var * 0.0
    factor = 1.0 / (1.0 + lam * norm_var)
    base = pd.Series(1.0, index=factor.index)
    if base_weights is not None:
        base = pd.Series(base_weights, dtype=float).reindex(factor.index).fillna(0.0).clip(lower=0.0)
    raw = base * factor
    return _normalize_weights(raw, None)


# ---------- 因果信号构造与多策略同区间并排 ----------


def _check_win(name: str, val: int, lo: int, hi: int = 500) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or not lo <= val <= hi:
        raise ValueError(f"{name} 必须是 [{lo}, {hi}] 内整数，收到 {val!r}")
    return int(val)


def signal_dual_ma(df: pd.DataFrame, fast: int = 5, slow: int = 20) -> pd.Series:
    f, s = _check_win("fast", int(fast), 1), _check_win("slow", int(slow), 2)
    if f >= s:
        raise ValueError(f"dual_ma fast({f}) 必须小于 slow({s})")
    close = pd.to_numeric(df["close"], errors="coerce")
    ma_f = close.rolling(f, min_periods=f).mean()
    ma_s = close.rolling(s, min_periods=s).mean()
    sig = (ma_f > ma_s).astype(float).where(ma_s.notna(), 0.0)
    return sig.rename("target_weight")


def signal_momentum(df: pd.DataFrame, lookback: int = 20) -> pd.Series:
    lb = _check_win("lookback", int(lookback), 1)
    close = pd.to_numeric(df["close"], errors="coerce")
    mom = close / close.shift(lb) - 1.0
    return (mom > 0).astype(float).where(mom.notna(), 0.0).rename("target_weight")


def _rolling_z(s: pd.Series, window: int = 60) -> pd.Series:
    w = max(20, int(window))
    mean = s.rolling(w, min_periods=max(10, w // 2)).mean()
    std = s.rolling(w, min_periods=max(10, w // 2)).std(ddof=1)
    return ((s - mean) / std.replace(0, np.nan)).fillna(0.0)


def signal_factor_score(df: pd.DataFrame, *, lgbm_model: Any = None,
                        fast: int = 5, slow: int = 20, lookback: int = 20) -> pd.Series:
    """因子评分目标权重（动量 + 均线强弱 - 波动；可选注入 LightGBM 模型 predict，不引依赖）。"""
    _check_win("fast", int(fast), 1)
    _check_win("slow", int(slow), 2)
    if int(fast) >= int(slow):
        raise ValueError(f"factor_score fast({fast}) 必须小于 slow({slow})")
    lb = _check_win("lookback", int(lookback), 2)
    close = pd.to_numeric(df["close"], errors="coerce")
    ret1 = close.pct_change()
    mom = close / close.shift(lb) - 1.0
    ma_spread = (close.rolling(fast, min_periods=fast).mean()
                 - close.rolling(slow, min_periods=slow).mean()) / close
    vol = ret1.rolling(20, min_periods=10).std(ddof=1)
    feats = pd.DataFrame({"mom": mom, "ma_spread": ma_spread, "vol": vol}, index=df.index)

    if lgbm_model is not None:
        x = feats.fillna(0.0).to_numpy(dtype=float)
        raw = lgbm_model.predict(x) if hasattr(lgbm_model, "predict") else lgbm_model(x)
        score = pd.Series(np.asarray(raw, dtype=float).reshape(-1), index=df.index)
    else:
        score = (_rolling_z(feats["mom"]) + _rolling_z(feats["ma_spread"])
                 - 0.5 * _rolling_z(feats["vol"].fillna(0.0))) / 2.5
    weight = (1.0 / (1.0 + np.exp(-score.clip(-6, 6)))).clip(0.0, 1.0)
    valid = close.rolling(slow, min_periods=slow).mean().notna()
    return weight.where(valid, 0.0).rename("target_weight")


def _build_strategy_weights(df: pd.DataFrame, name: str, params: dict, lgbm_model: Any) -> pd.Series:
    if name == "dual_ma":
        return signal_dual_ma(df, fast=params.get("fast", 5), slow=params.get("slow", 20))
    if name == "momentum":
        return signal_momentum(df, lookback=params.get("lookback", 20))
    if name == "factor_score":
        return signal_factor_score(df, lgbm_model=lgbm_model, fast=params.get("fast", 5),
                                   slow=params.get("slow", 20), lookback=params.get("lookback", 20))
    if name == "buy_hold":
        return pd.Series(1.0, index=df.index, name="target_weight")
    if name == "lightgbm":
        if lgbm_model is None:
            raise ValueError("选择 lightgbm 策略时必须显式注入 lgbm_model 实例（本库不强制引入 LightGBM 依赖）")
        return signal_factor_score(df, lgbm_model=lgbm_model)
    raise ValueError(f"不支持的多策略名称: {name!r}（可选 {COMPARABLE_STRATEGIES + ('lightgbm',)}）")


def compare_strategies(df: pd.DataFrame, strategies=COMPARABLE_STRATEGIES, *,
                       params: dict[str, dict] | None = None, lgbm_model: Any = None,
                       execution_price: str = "t1_open", fee_rate: float = 0.0003) -> dict:
    """双均线/动量/因子评分（可选注入 LightGBM）在同一区间、同一执行价口径输出可比指标表。"""
    ordered = df.sort_values("date").reset_index(drop=True) if "date" in df.columns else df.copy()
    params = params or {}
    rows: list[dict] = []
    curves: dict[str, list[dict]] = {}
    detail_metrics: dict[str, dict] = {}
    for name in strategies:
        w = _build_strategy_weights(ordered, str(name), params.get(str(name), {}), lgbm_model)
        res = simulate_weight_backtest(
            ordered, w, execution_price=execution_price, fee_rate=fee_rate)
        m = dict(res["metrics"])
        rows.append({
            "strategy": str(name), "total_return": m["total_return"],
            "annual_return": m["annual_return"], "sharpe": m["sharpe"],
            "max_drawdown": m["max_drawdown"], "turnover": m["turnover"],
            "trade_count": m["trade_count"], "final_equity": res["final_equity"],
            "execution_price": res["execution_price"],
        })
        curves[str(name)] = res["equity_curve"]
        detail_metrics[str(name)] = m
    return {
        "ok": True, "execution_price": "t1_open", "n_bars": int(len(ordered)),
        "start_date": str(ordered["date"].iloc[0])[:10] if "date" in ordered.columns else "",
        "end_date": str(ordered["date"].iloc[-1])[:10] if "date" in ordered.columns else "",
        "rows": rows, "table": rows, "metrics_by_strategy": detail_metrics,
        "equity_curves": curves, "execution_note": "全部策略信号于 t 收盘计算、t+1 开盘价成交，同一成本模型",
        "disclaimer": DISCLAIMER,
    }


# ---------- 三级风控表与 T+N 结算日历映射 ----------


def t_plus_n_schedule(trade_dates: list[Any], signal_date: Any,
                      horizons=range(1, 6)) -> dict[str, str]:
    """按交易日序列推算信号日 T+N 日期（复用结算日历 add_trading_days 语义）。"""
    clean = sorted({str(d)[:10] for d in trade_dates if str(d or "").strip()})
    start_str = str(signal_date or "")[:10]
    if start_str not in clean:
        raise ValueError(f"signal_date {start_str} 不在交易日序列内")
    trade_set = set(clean)
    start_d = date.fromisoformat(start_str)
    out: dict[str, str] = {}
    for n in horizons:
        due = add_trading_days(start_d, int(n), lambda d: d.isoformat() in trade_set or (
            d.isoformat() > clean[-1] and d.weekday() < 5))
        out[f"T+{int(n)}"] = due.isoformat()
    return out


def _pre_trade_rows(weights: dict | None, w_prev: dict | None, max_single: float,
                    max_turnover: float) -> list[dict]:
    w = {str(k): float(v) for k, v in (weights or {}).items()}
    prev = {str(k): float(v) for k, v in (w_prev or {}).items()}
    max_w = max(w.values()) if w else 0.0
    keys = set(w) | set(prev)
    turnover_one_side = sum(abs(w.get(k, 0.0) - prev.get(k, 0.0)) for k in keys) / 2.0
    return [
        {"level": "pre_trade", "stage_label": "事前", "rule": "concentration",
         "name": "单票集中度上限", "threshold": float(max_single), "actual": round(max_w, 6),
         "triggered": bool(max_w > max_single + 1e-12),
         "action": "建议超出部分按标的池上限再分配（仅提示，不自动下单）"},
        {"level": "pre_trade", "stage_label": "事前", "rule": "turnover",
         "name": "单边换手上限", "threshold": float(max_turnover),
         "actual": round(turnover_one_side, 6),
         "triggered": bool(turnover_one_side > max_turnover + 1e-12),
         "action": "建议启用 min_turnover 换手约束或下调调仓幅度"},
    ]


def _in_trade_rows(equity: list[float], dd_limit: float) -> tuple[list[dict], float]:
    arr = np.asarray(equity, dtype=float)
    arr = arr[np.isfinite(arr)]
    if len(arr) == 0 or arr[0] <= 0:
        cur_dd, max_dd = 0.0, 0.0
    else:
        peak = float(np.maximum.accumulate(arr)[-1])
        cur_dd = max(0.0, 1.0 - float(arr[-1]) / peak) if peak > 0 else 0.0
        mdd_series = arr / np.maximum.accumulate(arr) - 1.0
        max_dd = float(-mdd_series.min())
    row = {
        "level": "in_trade", "stage_label": "事中", "rule": "drawdown_circuit_breaker",
        "name": "回撤熔断演示线", "threshold": float(dd_limit), "actual": round(cur_dd, 6),
        "max_drawdown_seen": round(max_dd, 6), "triggered": bool(cur_dd >= dd_limit - 1e-12),
        "simulation_only": True,
        "action": "演示状态：回撤触发熔断提示，暂停新开仓建议并提请人工复核（不触发真实下单）",
    }
    return [row], max_dd


def three_tier_risk_table(weights: dict | None = None, w_prev: dict | None = None, *,
                          equity_curve: list[float] | pd.Series | None = None,
                          max_single_weight: float = 0.30, max_turnover: float = 0.30,
                          drawdown_limit: float = 0.15, post_drawdown_limit: float = 0.20,
                          sharpe: float | None = None,
                          trade_dates: list | None = None,
                          signal_date: str | None = None) -> dict:
    """事前（集中度/换手）· 事中（回撤熔断演示）· 事后（复盘）三级风控表。"""
    for nm, val in (("max_single_weight", max_single_weight), ("max_turnover", max_turnover),
                    ("drawdown_limit", drawdown_limit), ("post_drawdown_limit", post_drawdown_limit)):
        if not (0 < float(val) <= 1.0) or not math.isfinite(float(val)):
            raise ValueError(f"{nm} 必须在 (0, 1] 内，收到 {val!r}")
    eq = ([float(x) for x in equity_curve] if equity_curve is not None else [1.0])
    pre = _pre_trade_rows(weights, w_prev, max_single_weight, max_turnover)
    mid, mdd = _in_trade_rows(eq, float(drawdown_limit))
    sharpe_trigger = sharpe is not None and math.isfinite(float(sharpe)) and float(sharpe) < 0
    post_trigger = (mdd >= float(post_drawdown_limit)) or sharpe_trigger
    post = [{
        "level": "post_trade", "stage_label": "事后", "rule": "review_trigger",
        "name": "事后复盘触发器", "threshold": float(post_drawdown_limit),
        "actual": round(mdd, 6), "sharpe": sharpe, "triggered": bool(post_trigger),
        "action": "进入事后复盘清单：核对 T+N 结算收益与四维归因（仅演示标志，不下单）",
    }]
    table = [*pre, *mid, *post]
    cal_map = (t_plus_n_schedule(trade_dates, signal_date)
               if trade_dates and signal_date else {})
    return {
        "ok": True, "table": table,
        "by_level": {"pre_trade": pre, "in_trade": mid, "post_trade": post},
        "any_triggered": any(r["triggered"] for r in table),
        "simulation_only": True, "live_order_sent": False,
        "t_plus_n_calendar": cal_map, "disclaimer": DISCLAIMER,
    }


# ---------- IC 衰减曲线图规格（ECharts spec + 静态渲染数据 + 低端降采样） ----------


def downsample_ic_points(points: list[dict], max_points: int = 1000) -> list[dict]:
    """确定性等距抽样降采样（保留首尾点，返回条数严格 ≤ max_points，max_points ≥ 2）。"""
    cap = max(2, int(max_points))
    clean = [p for p in points if isinstance(p, dict) and p.get("ic") is not None]
    if len(clean) <= cap:
        return list(clean)
    idxs = sorted({int(round(i * (len(clean) - 1) / (cap - 1))) for i in range(cap)})
    return [clean[i] for i in idxs]


def ic_decay_chart_spec(ic_result: dict, *, animation: bool = True,
                        max_points: int = 1000,
                        title: str = "IC 衰减曲线（Rank IC 随前瞻期变化）") -> dict:
    """把 ic_decay 结果转为合法 ECharts line option + 静态点序列与 data.table 行（无 HTML）。"""
    src_points = ic_result.get("ic_curve") or [
        {"horizon": int(h), "ic": v} for h, v in (ic_result.get("ics") or {}).items()
        if v is not None
    ]
    raw_clean = [{"horizon": int(p["horizon"]), "ic": round(float(p["ic"]), 6)}
                 for p in src_points if p.get("ic") is not None and math.isfinite(float(p["ic"]))]
    raw_clean.sort(key=lambda p: p["horizon"])
    cap = max(2, min(int(max_points), 5000))
    pts = downsample_ic_points(raw_clean, cap)
    labels = [f"T+{p['horizon']}" for p in pts]
    values = [p["ic"] for p in pts]
    option = {
        "animation": bool(animation),
        "title": {"text": title},
        "tooltip": {"trigger": "axis"},
        "xAxis": {"type": "category", "name": "前瞻交易日", "data": labels},
        "yAxis": {"type": "value", "name": "Rank IC"},
        "series": [{
            "type": "line", "name": "Rank IC", "data": values,
            "smooth": bool(animation), "connectNulls": True,
            "showSymbol": len(pts) <= 40,
        }],
    }
    return {
        "option": option, "series": option["series"], "points": pts,
        "table_rows": [[p["horizon"], p["ic"]] for p in pts],
        "count": len(pts), "input_count": len(raw_clean), "max_points": cap,
        "animation": bool(animation), "light_mode": not bool(animation),
        "title": title, "half_life": ic_result.get("half_life"),
        "n_trials": ic_result.get("n_trials"),
        "note": ALPHA158_FREE_NOTE,
    }


ALPHA158_FREE_NOTE = "前瞻收益仅用于事后 IC 评估，不回写信号；教学研究不构成投资建议"
