"""数据健康检查（第二轮方案 §11，参考 qlib check_data_health 红黄绿分级）。

五项指标（阈值均可配置）：
1. 缺失数与缺失比例（OHLCV 单元格 NaN）；
2. 价格跳变（相邻交易日收盘涨跌幅绝对值）；
3. 成交量跳变（当日量 / 近 20 日中位量，避免随机量正态外孤立相邻比噪声）；
4. 停牌疑似段（连续零成交量或收盘价不变 >= suspension_min_days）；
5. 重复日期（硬数据完整性问题，>0 直接红）。

分级：green（绿）/ yellow（黄）/ red（红）；总体取各标的与各检查项最差等级。
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from backend.quant.fixtures import synthetic_ohlcv

SEVERITY_RANK = {"green": 0, "yellow": 1, "red": 2}
COLOR_CN = {"green": "绿", "yellow": "黄", "red": "红"}

DEFAULT_THRESHOLDS: dict[str, float | int] = {
    "missing_warn_ratio": 0.0,       # 缺失比例 > 0 → 黄
    "missing_red_ratio": 0.02,       # 缺失比例 > 2% → 红
    "price_jump_warn": 0.20,         # 单日收盘跳变 > 20% → 黄
    "price_jump_red": 0.30,          # 单日收盘跳变 > 30% → 红
    "price_jump_red_count": 3,       # 跳变次数 ≥3 且全部 > warn → 红
    "volume_jump_warn": 5.0,         # 当日量/20日中位量 > 5 倍 → 黄
    "volume_jump_red": 10.0,         # 倍数 > 10 倍 → 红
    "suspension_min_days": 3,        # 连续停牌疑似段 ≥3 日 → 黄
    "suspension_red_days": 10,       # 单段 ≥10 日 → 红
    "max_duplicate_ratio": 0.0,      # 重复日期占比 > 0 → 红
}


def merge_thresholds(overrides: dict | None = None) -> dict[str, float | int]:
    merged = dict(DEFAULT_THRESHOLDS)
    for k, v in (overrides or {}).items():
        if k not in merged:
            raise ValueError(f"未知数据健康阈值参数: {k!r}（可选 {sorted(merged)}）")
        fv = float(v)
        if not math.isfinite(fv) or fv < 0:
            raise ValueError(f"阈值 {k} 必须为非负有限数值: {v!r}")
        merged[k] = int(fv) if isinstance(DEFAULT_THRESHOLDS[k], int) else fv
    if merged["missing_warn_ratio"] > merged["missing_red_ratio"]:
        raise ValueError("missing_warn_ratio 不能大于 missing_red_ratio")
    if merged["price_jump_warn"] > merged["price_jump_red"]:
        raise ValueError("price_jump_warn 不能大于 price_jump_red")
    if merged["volume_jump_warn"] > merged["volume_jump_red"]:
        raise ValueError("volume_jump_warn 不能大于 volume_jump_red")
    if int(merged["suspension_min_days"]) < 2 or merged["suspension_min_days"] > merged["suspension_red_days"]:
        raise ValueError("suspension_min_days 须 ≥2 且不超过 suspension_red_days")
    return merged


def _worst(statuses: list[str]) -> str:
    return max(statuses, key=lambda s: SEVERITY_RANK[s]) if statuses else "green"


def _label(status: str) -> str:
    return COLOR_CN[status]


def _run_lengths(mask: list[bool], dates: list[str]) -> list[dict]:
    segs: list[dict] = []
    start_i: int | None = None
    for i, flag in enumerate(mask):
        if flag and start_i is None:
            start_i = i
        elif not flag and start_i is not None:
            segs.append({"start": dates[start_i], "end": dates[i - 1], "days": i - start_i})
            start_i = None
    if start_i is not None:
        segs.append({"start": dates[start_i], "end": dates[len(mask) - 1], "days": len(mask) - start_i})
    return segs


def _check_missing(df: pd.DataFrame, th: dict) -> dict:
    cols = [c for c in ("open", "high", "low", "close", "volume") if c in df.columns]
    nan_cells = int(df[cols].isna().sum().sum()) if cols else 0
    total = len(df) * max(1, len(cols))
    ratio = nan_cells / total if total else 0.0
    if ratio > float(th["missing_red_ratio"]):
        st = "red"
    elif ratio > float(th["missing_warn_ratio"]):
        st = "yellow"
    else:
        st = "green"
    return {
        "name": "missing", "label": "缺失数/比例", "status": st, "color": _label(st),
        "missing_count": nan_cells, "missing_ratio": round(ratio, 6),
        "issues": ([f"{nan_cells} 个缺失单元格（{ratio:.2%}）"] if st != "green" else []),
    }


def _check_price_jump(work: pd.DataFrame, dates: list[str], th: dict) -> dict:
    close = pd.to_numeric(work["close"], errors="coerce")
    ret = close.pct_change(fill_method=None).abs()
    mask = (ret > float(th["price_jump_warn"])).fillna(False)
    jumps = [{"date": dates[i], "abs_return": round(float(ret.iloc[i]), 4)}
             for i in np.flatnonzero(mask.to_numpy())[:20]]
    max_jump = float(ret.max()) if ret.notna().any() else 0.0
    if max_jump > float(th["price_jump_red"]) or len(jumps) >= int(th["price_jump_red_count"]):
        st = "red"
    elif len(jumps) > 0:
        st = "yellow"
    else:
        st = "green"
    return {
        "name": "price_jump", "label": "价格跳变", "status": st, "color": _label(st),
        "max_price_jump": round(max_jump, 6), "jump_count": int(mask.sum()),
        "issues": [f"{j['date']} 日跳变 {j['abs_return']:.2%}" for j in jumps[:10]] if st != "green" else [],
    }


def _check_volume_jump(work: pd.DataFrame, dates: list[str], th: dict) -> dict:
    if "volume" not in work.columns:
        return {"name": "volume_jump", "label": "成交量跳变", "status": "yellow", "color": "黄",
                "max_volume_ratio": None, "jump_count": 0, "issues": ["缺少 volume 列无法检查量能"]}
    vol = pd.to_numeric(work["volume"], errors="coerce")
    med = vol.rolling(20, min_periods=5).median()
    ratio = (vol / med.where(med > 0)).replace([np.inf, -np.inf], np.nan)
    mask = (ratio > float(th["volume_jump_warn"])).fillna(False)
    idxs = [int(i) for i in np.flatnonzero(mask.to_numpy())]
    max_ratio = float(ratio.max()) if ratio.notna().any() else 1.0
    if max_ratio > float(th["volume_jump_red"]):
        st = "red"
    elif len(idxs) > 0:
        st = "yellow"
    else:
        st = "green"
    samples = [f"{dates[i]} 量为中位量 {float(ratio.iloc[i]):.2f} 倍" for i in idxs[:10]]
    return {
        "name": "volume_jump", "label": "成交量跳变", "status": st, "color": _label(st),
        "max_volume_ratio": round(max_ratio, 4), "jump_count": len(idxs), "issues": samples if st != "green" else [],
    }


def _check_suspension(work: pd.DataFrame, dates: list[str], th: dict) -> dict:
    close = pd.to_numeric(work["close"], errors="coerce")
    vol = pd.to_numeric(work["volume"], errors="coerce") if "volume" in work.columns else pd.Series(np.nan, index=work.index)
    unchanged = close.diff().abs() <= 1e-12
    zero_vol = vol == 0
    mask_series = (zero_vol | unchanged).fillna(False)
    segs = _run_lengths([bool(x) for x in mask_series.to_numpy()], dates)
    long_segs = [s for s in segs if s["days"] >= int(th["suspension_min_days"])]
    max_days = max((s["days"] for s in long_segs), default=0)
    if max_days >= int(th["suspension_red_days"]) or (long_segs and max_days / max(1, len(work)) >= 0.2):
        st = "red"
    elif long_segs:
        st = "yellow"
    else:
        st = "green"
    issues = [f"停牌疑似段 {s['start']}~{s['end']} 连续 {s['days']} 日零量或价格不变" for s in long_segs[:10]]
    return {
        "name": "suspension", "label": "停牌疑似段", "status": st, "color": _label(st),
        "suspension_segments": long_segs, "max_suspension_days": max_days,
        "suspension_days_total": sum(s["days"] for s in long_segs), "issues": issues,
    }


def _check_duplicates(df: pd.DataFrame, th: dict) -> dict:
    dup_count = int(df.duplicated(subset=["date"]).sum()) if "date" in df.columns else int(df.index.duplicated().sum())
    ratio = dup_count / len(df) if len(df) else 0.0
    st = "red" if ratio > float(th["max_duplicate_ratio"]) else "green"
    issues = [f"存在 {dup_count} 行重复日期"] if st != "green" else []
    return {"name": "duplicate_date", "label": "重复日期", "status": st, "color": _label(st),
            "duplicate_count": dup_count, "duplicate_ratio": round(ratio, 6), "issues": issues}


def check_single_health(df: pd.DataFrame, thresholds: dict | None = None,
                        symbol: str = "") -> dict:
    """对单标的 OHLCV DataFrame 做五项健康检查，返回红黄绿分级与明细。"""
    if not isinstance(df, pd.DataFrame) or df.empty or "close" not in df.columns:
        raise ValueError("数据健康检查需要非空 DataFrame 且包含 close 列")
    th = merge_thresholds(thresholds)
    work = df.sort_values("date") if "date" in df.columns else df.copy()
    dates = [str(d)[:10] for d in (work["date"] if "date" in work.columns else work.index)]
    checks = [
        _check_missing(work, th), _check_price_jump(work, dates, th),
        _check_volume_jump(work, dates, th), _check_suspension(work, dates, th),
        _check_duplicates(work, th),
    ]
    status = _worst([c["status"] for c in checks])
    sym = str(symbol or (df["symbol"].iloc[0] if "symbol" in df.columns else "default"))
    return {
        "symbol": sym, "rows": int(len(work)), "status": status, "label": _label(status),
        "ok": status != "red", "checks": checks,
        "issues": [{"check": c["name"], "label": c["label"], "status": c["status"], "detail": msg}
                   for c in checks for msg in c["issues"]],
    }


def check_data_health(data, thresholds: dict | None = None) -> dict:
    """支持 DataFrame（可含 symbol 列）、{symbol: DataFrame} 字典；输出总体红黄绿。"""
    th = merge_thresholds(thresholds)
    items: list[dict] = []
    if isinstance(data, dict):
        for sym, sub in data.items():
            items.append(check_single_health(sub, th, symbol=str(sym)))
    elif isinstance(data, pd.DataFrame) and "symbol" in data.columns:
        for sym, sub in data.groupby("symbol", sort=True):
            items.append(check_single_health(sub, th, symbol=str(sym)))
    elif isinstance(data, pd.DataFrame):
        items.append(check_single_health(data, th))
    else:
        raise ValueError("data 须为 DataFrame 或 {symbol: DataFrame} 字典")

    overall = _worst([it["status"] for it in items])
    counts = {c: sum(1 for it in items if it["status"] == c) for c in ("green", "yellow", "red")}
    issues = [{"symbol": it["symbol"], **iss} for it in items for iss in it["issues"]]
    return {
        "ok": overall != "red", "status": overall, "label": _label(overall),
        "thresholds": th,
        "summary": {"total_symbols": len(items), "total_rows": sum(it["rows"] for it in items),
                    "green": counts["green"], "yellow": counts["yellow"], "red": counts["red"],
                    "status": overall, "label": _label(overall)},
        "symbols": items, "issues": issues,
    }


def synthetic_bad_data() -> dict[str, pd.DataFrame]:
    """构造已知坏数据（缺失超标 + 巨价跳 + 长停牌 + 重复日期 + 量能暴增）供测试/演示。"""
    df = synthetic_ohlcv(days=220, seed=5).copy()
    df.loc[5, "close"] = df.loc[4, "close"] * 1.65  # +65% 价格巨跳（>30% 红）
    df.loc[20:23, "close"] = np.nan  # 缺失
    df.loc[40:39 + 15, "volume"] = 0  # 连续 15 日零量且价格不变 → 停牌段红
    df.loc[40:39 + 15, "close"] = df.loc[39, "close"]
    df.loc[60, "volume"] = df.loc[59, "volume"] * 300  # 量能暴增红
    dup_row = df.iloc[[15]].copy()  # 重复日期行
    return {"600519": pd.concat([df, dup_row], ignore_index=True)}
