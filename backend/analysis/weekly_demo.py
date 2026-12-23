"""周度演示卡（第二轮 §12 Forecaster 输入契约的教学化本地实现）。

四个契约入参：``ticker`` + ``prediction_date`` + ``lookback_weeks``(1–52) + ``include_fundamentals``。
零密钥零网络可运行：不调用 FinGPT 权重，仅基于本地周线动量/波动率/均线做确定性统计并给出
「倾向（非预测）」。顶部固定红字警示「教学演示，不构成预测」，并明说 FinGPT 美股训练与 A 股
T+1、涨跌停与交易制度的差异。
"""

from __future__ import annotations

import math
import zlib
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

from backend.quant.fixtures import synthetic_ohlcv

WEEKLY_BANNER = "教学演示，不构成预测"
FORECASTER_INPUT_FIELDS = ("ticker", "prediction_date", "lookback_weeks", "include_fundamentals")

MARKET_DIFF_NOTE = (
    "市场制度差异说明：FinGPT Forecaster 主要训练与评测于美股数据（美股 T+0、个股无统一涨跌停板、"
    "做空机制与信息披露节奏不同），迁移到 A 股必须换数据并重新校准/微调。A 股实行 T+1 交易制度（当日买入"
    "次一交易日方可卖出），并设涨跌幅限制（主板一般 ±10%、创业板/科创板 ±20%、ST ±5%、北交所 30%，"
    "新股上市初期另有特殊规则），存在涨跌停无法成交、集合竞价撮合与境内投资者结构差异。"
    "本卡不调用 FinGPT 预训练模型，只用本地周线统计规则生成分析，绝不构成收益预测或买卖指令。"
)


def validate_weekly_inputs(ticker: Any, prediction_date: Any,
                           lookback_weeks: Any) -> tuple[str, str, int]:
    """校验 ticker（仅字母数字 ≤12 位防路径注入）、真实日历日期（2000–2100）与回看周数（1–52 整数）。"""
    import re

    t = str(ticker or "").strip()
    if not re.fullmatch(r"[0-9A-Za-z]{1,12}", t):
        raise ValueError(f"ticker 非法（仅允许 1–12 位字母或数字，防路径/命令注入）: {ticker!r}")
    d_str = str(prediction_date or "").strip()
    try:
        d = datetime.strptime(d_str, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"prediction_date 必须是真实存在的 YYYY-MM-DD 日期: {d_str!r}") from exc
    if not (date(2000, 1, 1) <= d <= date(2100, 12, 31)):
        raise ValueError(f"prediction_date 超出支持范围 2000-01-01..2100-12-31: {d_str}")
    if isinstance(lookback_weeks, bool) or not isinstance(lookback_weeks, (int, np.integer)):
        raise ValueError(f"lookback_weeks 必须是 1–52 的整数，收到 {lookback_weeks!r}")
    w = int(lookback_weeks)
    if not (1 <= w <= 52):
        raise ValueError(f"lookback_weeks 必须在 1–52 周内，收到 {w}")
    return t, d.isoformat(), w


def demo_daily_bars(ticker: str, prediction_date: str, days: int = 420) -> pd.DataFrame:
    """确定性演示日线（按 ticker 哈希固定种子，日期截止 prediction_date，零网络零密钥）。"""
    seed = zlib.crc32(str(ticker).encode("utf-8")) % 10000 + 11
    df = synthetic_ohlcv(days=max(days, 320), seed=seed)
    end_dt = pd.Timestamp(prediction_date) - pd.offsets.BDay(1)
    dates = pd.bdate_range(end=end_dt, periods=len(df))
    df = df.copy()
    df["date"] = dates.strftime("%Y-%m-%d")
    df.attrs["source"] = "demo_synthetic"
    return df


def daily_to_weekly(daily: pd.DataFrame, prediction_date: str) -> pd.DataFrame:
    """把日线（date/open/high/low/close/volume）聚合为周线（每周最后一个交易日为 week_end）。"""
    df = daily.copy()
    df["dt"] = pd.to_datetime(df["date"].astype(str).str.slice(0, 10), errors="coerce")
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["dt", "close"]).sort_values("dt")
    df = df[df["dt"] <= pd.Timestamp(prediction_date)]
    if df.empty:
        raise ValueError(f"在 prediction_date={prediction_date}（含）之前无可用日线数据")
    iso = df["dt"].dt.isocalendar()
    df["week_key"] = iso["year"].astype(str) + "-" + iso["week"].astype(str).str.zfill(2)
    grp = df.groupby("week_key", sort=True)
    weekly = grp.agg(
        week_end=("date", "last"), open=("open", "first") if "open" in df.columns else ("close", "first"),
        close=("close", "last"), bars=("close", "size"),
    ).reset_index(drop=True)
    return weekly


def _weekly_metrics(wk: pd.DataFrame) -> dict[str, float | None]:
    closes = wk["close"].astype(float).values
    n = len(closes)
    rets = np.diff(closes) / np.maximum(closes[:-1], 1e-12) if n >= 2 else np.array([])
    ret_win = (closes[-1] / closes[0] - 1.0) if closes[0] > 0 else 0.0
    ann_vol = float(np.std(rets, ddof=1) * math.sqrt(52)) if len(rets) >= 2 else 0.0
    peak = np.maximum.accumulate(closes)
    mdd = float(np.min(closes / np.maximum(peak, 1e-12) - 1.0)) if n >= 2 else 0.0
    ma_short_n = min(4, n)
    ma_long_n = min(12, n)
    ma_short = float(np.mean(closes[-ma_short_n:]))
    ma_long = float(np.mean(closes[-ma_long_n:]))
    last = float(closes[-1])
    ma_gap = (last / ma_long - 1.0) if ma_long > 0 else 0.0
    return {
        "close_last": round(last, 3),
        "window_return": round(float(ret_win), 6),
        "ann_volatility": round(ann_vol, 6),
        "max_drawdown": round(mdd, 6),
        "ma_short": round(ma_short, 3),
        "ma_long": round(ma_long, 3),
        "price_vs_ma_long": round(ma_gap, 6),
        "short_ma_window": ma_short_n,
        "long_ma_window": ma_long_n,
    }


def _tendency(metrics: dict, lookback_weeks: int) -> tuple[str, str, float, list[str]]:
    """规则综合动量与均线位置给出倾向标签（明确标注非预测）与可解释依据列表。"""
    ret = float(metrics["window_return"])
    ma_gap = float(metrics["price_vs_ma_long"])
    vol = float(metrics["ann_volatility"])
    ret_part = max(-1.0, min(1.0, ret / max(0.02, 0.004 * math.sqrt(lookback_weeks) * 4)))
    ma_part = max(-1.0, min(1.0, ma_gap / 0.06))
    score = round(0.6 * ret_part + 0.4 * ma_part, 4)
    if score >= 0.25:
        label = "偏多倾向（非预测）"
    elif score <= -0.25:
        label = "偏空倾向（非预测）"
    else:
        label = "震荡/中性倾向（非预测）"
    reasons = [
        f"回看 {lookback_weeks} 周区间收盘涨跌幅 {ret * 100:.2f}%",
        f"最新周收盘相对长均线（{metrics['long_ma_window']} 周）偏离 {ma_gap * 100:.2f}%",
        f"周收益年化波动率 {vol * 100:.2f}%，区间最大回撤 {float(metrics['max_drawdown']) * 100:.2f}%",
        "规则加权合成确定性倾向分数，不预测未来点位或收益率",
    ]
    return label, ("positive" if score >= 0.25 else ("negative" if score <= -0.25 else "neutral")), score, reasons


def build_weekly_demo(ticker: Any, prediction_date: Any, lookback_weeks: Any = 12,
                      include_fundamentals: Any = False, *,
                      daily_bars: pd.DataFrame | None = None,
                      source: str = "demo_synthetic", is_demo: bool | None = None,
                      data_as_of: str = "", fundamentals: list[dict] | None = None) -> dict[str, Any]:
    """生成周度演示卡完整 JSON（字段齐全、可复现、零网络零密钥）。"""
    t, pdate, weeks = validate_weekly_inputs(ticker, prediction_date, lookback_weeks)
    demo_flag = (source == "demo_synthetic") if is_demo is None else bool(is_demo)
    src_bars = daily_bars if daily_bars is not None and not daily_bars.empty else demo_daily_bars(t, pdate)
    wk_all = daily_to_weekly(src_bars, pdate)
    wk = wk_all.tail(weeks).reset_index(drop=True)
    metrics = _weekly_metrics(wk)
    label, tone, score, reasons = _tendency(metrics, weeks)

    last_date = str(wk["week_end"].iloc[-1])[:10]
    as_of = str(data_as_of or last_date)[:10]
    stale_days = (date.fromisoformat(pdate) - date.fromisoformat(last_date)).days if last_date else 0
    weekly_points = [
        {
            "week_end": str(r["week_end"])[:10], "close": round(float(r["close"]), 3),
            "weekly_return": round(float(r["close"] / wk["close"].iloc[i - 1] - 1.0), 6) if i > 0 else None,
        }
        for i, r in wk.iterrows()
    ]

    fund_block: dict[str, Any]
    if include_fundamentals:
        items = list(fundamentals) if fundamentals is not None else [
            {"name": "示例营收规模（演示口径）", "value": "模拟样本，非真实财报", "is_demo": True},
            {"name": "示例估值分位（演示口径）", "value": "仅供字段契约演示", "is_demo": True},
        ]
        fund_block = {
            "included": True, "is_demo": bool(demo_flag), "items": items[:12],
            "note": "基本面附项为接口契约演示字段，未配置真实财务库时明确标记示例口径，不伪造真实财报数字。",
        }
    else:
        fund_block = {"included": False, "is_demo": False, "items": [], "note": "include_fundamentals=false，未附基本面。"}

    return {
        "ok": True, "executed": True,
        "banner": WEEKLY_BANNER, "top_warning": WEEKLY_BANNER, "banner_color": "red",
        "ticker": t, "prediction_date": pdate, "lookback_weeks": weeks,
        "include_fundamentals": bool(include_fundamentals),
        "analysis": {
            "summary": (
                f"{t} 在 {pdate}（不含未来数据）回看 {weeks} 个交易周的周线统计："
                f"区间涨跌 {metrics['window_return'] * 100:.2f}%，年化波动率 {metrics['ann_volatility'] * 100:.2f}%，"
                f"短均线（{metrics['short_ma_window']} 周）{metrics['ma_short']:.2f} / "
                f"长均线（{metrics['long_ma_window']} 周）{metrics['ma_long']:.2f}。"),
            "tendency": label, "tendency_tone": tone, "tendency_score": score,
            "tendency_label_is_prediction": False, "reasons": reasons, "metrics": metrics,
        },
        "fundamentals": fund_block,
        "weekly_points": weekly_points,
        "series_meta": {"input_weekly_total": int(len(wk_all)), "returned_weeks": len(weekly_points),
                        "requested_lookback_weeks": weeks},
        "source": source, "is_demo": demo_flag, "as_of": as_of,
        "data_freshness": {
            "as_of": as_of, "last_bar_date": last_date, "prediction_date": pdate,
            "calendar_days_before_prediction": max(0, int(stale_days)),
            "freshness_label": ("演示数据（非实时）" if demo_flag else
                                ("最新交易周数据" if stale_days <= 7 else f"历史截面数据（距目标日 {max(0, stale_days)} 天）")),
        },
        "market_difference_note": MARKET_DIFF_NOTE,
        "fin_gpt_relation": "借鉴 FinGPT Forecaster 的四输入契约；本卡不使用 FinGPT 模型权重或美股微调权重。",
        "disclaimer": WEEKLY_BANNER + "；仅供金融教学演示，不构成任何证券买卖建议或收益承诺。",
    }
