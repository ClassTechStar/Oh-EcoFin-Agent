"""因子分位分层收益与相关性去重。

口径：
- 分层边界只由当期有效因子值计算，前瞻收益仅在分组完成后用于统计；
- 重复因子值使用同一边界归层，不随机拆分，空层保留；
- 相关性按绝对系数判断，因此高正相关与高负相关都视为冗余；
- 所有输出均为 JSON 原生类型，缺失/不可计算值统一为 ``None``。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from backend.quant.factors import ic_ir


def _float_or_none(value: Any) -> float | None:
    """把 numpy/pandas 数值及非有限值转换为 JSON 安全的 float/None。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(number):
        return None
    return number


def _rounded(value: Any, digits: int = 6) -> float | None:
    number = _float_or_none(value)
    return None if number is None else round(number, digits)


def _numeric_series(values: Any) -> pd.Series:
    if isinstance(values, pd.Series):
        series = values.copy()
    elif isinstance(values, Mapping):
        series = pd.Series(dict(values), dtype="object")
    else:
        series = pd.Series(values)
    series = pd.to_numeric(series, errors="coerce")
    return series.replace([np.inf, -np.inf], np.nan)


def _period_returns(
    factor: pd.Series, forward: pd.Series, n_groups: int
) -> tuple[dict, list[dict]]:
    """计算一个截面的分层结果；返回 (期间结果或空, 跳过原因列表)。"""
    factor = _numeric_series(factor)
    forward = _numeric_series(forward)
    factor_count = int(factor.notna().sum())
    paired_count = 0

    def skipped(reason: str) -> tuple[dict, list[dict]]:
        return {}, [
            {
                "reason": reason,
                "factor_sample_count": factor_count,
                "sample_count": paired_count,
            }
        ]

    if not factor.index.is_unique or not forward.index.is_unique:
        return skipped("因子或收益存在重复索引，无法按标的唯一对齐")

    paired_all = pd.concat([factor.rename("factor"), forward.rename("return")], axis=1)
    paired_count = int(paired_all.dropna().shape[0])

    if factor_count < n_groups:
        return skipped(f"有效因子样本 {factor_count} 少于组数 {n_groups}")
    if paired_count < n_groups:
        return skipped(f"因子与前瞻收益的配对样本 {paired_count} 少于组数 {n_groups}")
    valid_factor = factor.dropna()
    if valid_factor.nunique(dropna=True) <= 1:
        return skipped("常数因子无法分位分层")

    # 仅使用因子值求分位边界；不根据前瞻收益筛选或调整边界。
    quantiles = np.linspace(0.0, 1.0, n_groups + 1)[1:-1]
    edges = valid_factor.quantile(quantiles).to_numpy(dtype=float)
    labels = np.searchsorted(edges, valid_factor.to_numpy(dtype=float), side="left") + 1
    groups = pd.Series(labels, index=valid_factor.index, name="layer")

    paired = paired_all.dropna()
    sample_count = int(len(paired))
    if sample_count == 0:
        return {}, [
            {
                "reason": "没有同时具备因子与有效前瞻收益的样本",
                "factor_sample_count": factor_count,
                "sample_count": 0,
            }
        ]

    paired_layers = groups.reindex(paired.index)
    layer_rows = []
    for layer in range(1, n_groups + 1):
        returns = paired.loc[paired_layers == layer, "return"]
        count = int(len(returns))
        layer_rows.append(
            {
                "layer": layer,
                "name": f"Q{layer}",
                "sample_count": count,
                "factor_sample_count": int((groups == layer).sum()),
                "mean_return": _rounded(returns.mean()) if count else None,
                "win_rate": _rounded((returns > 0).mean()) if count else None,
            }
        )

    # 多空端点固定为最低层（Q1）与最高层（Qn）；端点层为空时该期不产生多空收益，
    # 避免"用 Q2/Q4 冒充 Q1/Q5"导致收益与标签不一致。
    short_row, long_row = layer_rows[0], layer_rows[-1]
    long_short = None
    if short_row["sample_count"] > 0 and long_row["sample_count"] > 0:
        long_mean = long_row["mean_return"]
        short_mean = short_row["mean_return"]
        spread = long_mean - short_mean
        long_short = {
            "long_layer": long_row["layer"],
            "short_layer": short_row["layer"],
            "long_return": long_mean,
            "short_return": short_mean,
            "mean_return": _rounded(spread),
            "sample_count": int(long_row["sample_count"] + short_row["sample_count"]),
        }

    result = {
        "factor_sample_count": factor_count,
        "sample_count": sample_count,
        "layers": layer_rows,
        "long_short": long_short,
    }
    return result, []


def _period_pairs(factors: Any, forward_returns: Any) -> list[tuple[str, Any, Any]]:
    """将单截面、日期字典或日期宽表统一为 (日期, 因子, 收益) 序列。"""
    if factors is None or not len(factors):
        return []

    if isinstance(factors, pd.DataFrame) and isinstance(forward_returns, pd.DataFrame):
        pairs = []
        for date in factors.index:
            if date in forward_returns.index:
                returns = forward_returns.loc[date]
            elif str(date) in forward_returns.index:
                returns = forward_returns.loc[str(date)]
            else:
                returns = None
            pairs.append((str(date), factors.loc[date], returns))
        return pairs

    if isinstance(factors, Mapping) and not isinstance(factors, pd.Series):
        vector_types = (pd.Series, Mapping, list, tuple, np.ndarray)
        # 标量字典是单个标的截面；值为向量时才是多期字典。
        if all(isinstance(value, vector_types) for value in factors.values()):
            pairs = []
            return_map = forward_returns if isinstance(forward_returns, Mapping) else {}
            for date, values in factors.items():
                returns = return_map.get(date)
                if returns is None and str(date) in return_map:
                    returns = return_map[str(date)]
                pairs.append((str(date), values, returns))
            return pairs

    return [("cross_section", factors, forward_returns)]


def quantile_layer_backtest(
    factors: pd.Series | Mapping[str, pd.Series] | pd.DataFrame,
    forward_returns: pd.Series | Mapping[str, pd.Series] | pd.DataFrame,
    n_groups: int = 5,
) -> dict:
    """因子分位分层回测。

    参数：
        factors: 单截面 Series（index=标的），或 ``{日期: Series}``，或日期为行的宽表。
        forward_returns: 与因子同结构的未来收益；按索引/日期对齐，不按位置拼接。
        n_groups: 分层数，默认 5（五分组），必须 >=2。

    返回：
        ``ok``、总样本量、各层样本量/平均收益、多空收益、逐期结果和跳过期间。
        多期 ``mean_return`` 按有效期等权平均；多空端点固定为 Q1 与 Qn，
        端点层为空的期间不计入多空，并在 ``endpoint_missing_periods`` 披露。
    """
    if isinstance(n_groups, bool) or not isinstance(n_groups, (int, np.integer)):
        raise ValueError("n_groups 必须是 >=2 的整数")
    n_groups = int(n_groups)
    if n_groups < 2:
        raise ValueError("n_groups 必须是 >=2 的整数")

    pairs = _period_pairs(factors, forward_returns)
    periods: list[dict] = []
    skipped: list[dict] = []
    total_samples = 0
    total_factor_samples = 0

    for date, factor_values, return_values in pairs:
        if return_values is None:
            skipped.append(
                {
                    "date": date,
                    "reason": "缺少对应的前瞻收益期间",
                    "factor_sample_count": 0,
                    "sample_count": 0,
                }
            )
            continue
        if isinstance(factor_values, Mapping) and not isinstance(factor_values, pd.Series):
            if factor_values and all(
                isinstance(value, (pd.Series, Mapping)) for value in factor_values.values()
            ):
                # 防御嵌套期间结构被误当作标量截面。
                skipped.append(
                    {
                        "date": date,
                        "reason": "不支持的嵌套因子结构",
                        "factor_sample_count": 0,
                        "sample_count": 0,
                    }
                )
                continue

        period, period_skipped = _period_returns(factor_values, return_values, n_groups)
        if period_skipped:
            info = dict(period_skipped[0])
            info["date"] = date
            skipped.append(info)
            total_factor_samples += info["factor_sample_count"]
            continue

        period["date"] = date
        periods.append(period)
        total_samples += period["sample_count"]
        total_factor_samples += period["factor_sample_count"]

    # 跳过期间的 paired 样本也计入总观测数；成功期间已在上面累加。
    for info in skipped:
        total_samples += int(info.get("sample_count", 0))

    aggregate_layers = []
    for layer in range(1, n_groups + 1):
        rows = [p["layers"][layer - 1] for p in periods]
        means = [row["mean_return"] for row in rows if row["mean_return"] is not None]
        wins = [row["win_rate"] for row in rows if row["win_rate"] is not None]
        aggregate_layers.append(
            {
                "layer": layer,
                "name": f"Q{layer}",
                "sample_count": int(sum(row["sample_count"] for row in rows)),
                "factor_sample_count": int(sum(row["factor_sample_count"] for row in rows)),
                "periods_with_samples": int(sum(row["sample_count"] > 0 for row in rows)),
                "mean_return": _rounded(np.mean(means)) if means else None,
                "win_rate": _rounded(np.mean(wins)) if wins else None,
            }
        )

    spreads = [p["long_short"]["mean_return"] for p in periods if p["long_short"]]
    available = [p["long_short"] for p in periods if p["long_short"]]
    long_short = None
    if available:
        # 标签始终取固定端点层；只统计端点齐备的期间，缺口数量显式披露。
        long_row, short_row = aggregate_layers[-1], aggregate_layers[0]
        long_returns = [p["long_return"] for p in available]
        short_returns = [p["short_return"] for p in available]
        long_short = {
            "long_layer": long_row["layer"],
            "short_layer": short_row["layer"],
            "long_return": _rounded(np.mean(long_returns)),
            "short_return": _rounded(np.mean(short_returns)),
            "mean_return": _rounded(np.mean(spreads)),
            "win_rate": _rounded(np.mean([value > 0 for value in spreads])),
            "sample_count": int(sum(p["sample_count"] for p in available)),
            "period_count": len(spreads),
            "endpoint_missing_periods": len(periods) - len(available),
        }

    ok = bool(periods)
    reason = None
    if not pairs:
        reason = "输入为空"
    elif not ok and skipped:
        reason = "没有可回测期间：" + "；".join(item["reason"] for item in skipped[:3])

    return {
        "ok": ok,
        "reason": reason,
        "n_groups": n_groups,
        "period_count": len(periods),
        "sample_count": total_samples,
        "factor_sample_count": total_factor_samples,
        "used_sample_count": int(sum(p["sample_count"] for p in periods)),
        # 端点层缺失的期间数始终披露，即使所有期间都缺（此时 long_short 为 None）。
        "endpoint_missing_periods": len(periods) - len(available),
        "layers": aggregate_layers,
        "groups": aggregate_layers,
        "sample_sizes": {row["name"]: row["sample_count"] for row in aggregate_layers},
        "long_short": long_short,
        "long_short_return": long_short["mean_return"] if long_short else None,
        "periods": periods,
        "skipped_periods": skipped,
    }


def _extract_ic_inputs(
    factors: Any,
    ic_stats: dict | None,
    correlation_matrix: Any,
) -> tuple[Any, dict, dict, Any]:
    """识别 factor_ic_table 返回体，并拆出 IC 表、IC 序列及相关矩阵。"""
    ic_series: dict = {}
    if isinstance(factors, Mapping) and "ic_table" in factors:
        payload = factors
        ic_stats = payload.get("ic_table") or ic_stats
        ic_series = payload.get("ic_series") or {}
        embedded_matrix = payload.get("correlation_matrix")
        if embedded_matrix is not None and correlation_matrix is None:
            correlation_matrix = embedded_matrix
        factors = None
    elif isinstance(ic_stats, Mapping) and "ic_table" in ic_stats:
        payload = ic_stats
        ic_stats = payload.get("ic_table") or {}
        ic_series = payload.get("ic_series") or {}

    normalised_stats: dict[str, Any] = {}
    for name, stats in (ic_stats or {}).items():
        key = str(name)
        if key in normalised_stats:
            raise ValueError(f"IC 表存在字符串化后重复的因子名: {key}")
        normalised_stats[key] = stats

    return factors, normalised_stats, ic_series, correlation_matrix


def _observations_frame(factors: Any) -> pd.DataFrame:
    if factors is None:
        return pd.DataFrame()
    if isinstance(factors, pd.DataFrame):
        frame = factors.copy()
    elif isinstance(factors, Mapping):
        try:
            frame = pd.DataFrame(factors)
        except ValueError:
            frame = pd.DataFrame([pd.Series(dict(factors))])
    else:
        frame = pd.DataFrame(factors)
    frame = frame.apply(pd.to_numeric, errors="coerce")
    frame.columns = frame.columns.map(str)
    return frame.replace([np.inf, -np.inf], np.nan)


def _normalise_matrix(matrix: Any, names: list[str]) -> pd.DataFrame:
    if matrix is None:
        return pd.DataFrame(index=names, columns=names, dtype=float)
    if isinstance(matrix, pd.DataFrame):
        frame = matrix.copy()
    else:
        frame = pd.DataFrame(matrix)
    frame = frame.apply(pd.to_numeric, errors="coerce")
    frame.index = frame.index.map(str)
    frame.columns = frame.columns.map(str)
    frame = frame.reindex(index=names, columns=names)
    return frame.replace([np.inf, -np.inf], np.nan)


def _ic_value(stats: Any, key: str) -> float | None:
    if isinstance(stats, Mapping):
        return _float_or_none(stats.get(key))
    if key == "ic_mean":
        return _float_or_none(stats)
    return None


def _validate_dedupe_args(threshold: Any, method: str) -> float:
    threshold_value = _float_or_none(threshold)
    if threshold_value is None or not 0.0 <= threshold_value <= 1.0:
        raise ValueError("threshold 必须是 [0, 1] 区间内的数值")
    if method not in {"pearson", "spearman", "kendall"}:
        raise ValueError("method 必须是 pearson、spearman 或 kendall")
    return threshold_value


def _matrix_names(correlation_matrix: Any) -> list[str]:
    if isinstance(correlation_matrix, pd.DataFrame):
        return [str(name) for name in correlation_matrix.index]
    if isinstance(correlation_matrix, Mapping):
        return [str(name) for name in correlation_matrix]
    return []


def _empty_dedupe_result(threshold_value: float, method: str) -> dict:
    return {
        "ok": False,
        "reason": "没有可去重的因子",
        "threshold": threshold_value,
        "method": method,
        "kept": [],
        "removed": [],
        "decisions": [],
        "reasons": {},
        "correlation_matrix": {},
    }


def _fill_ic_stats_from_series(names: list[str], ic_stats: dict,
                               ic_series: Any) -> pd.DataFrame:
    """IC 序列可补充 ic_mean/ic_ir；若没有原始因子值，也可作为相关性观测。"""
    series_frame = _observations_frame(ic_series)
    if series_frame.columns.has_duplicates:
        raise ValueError("ic_series 不能包含重复因子列名")
    for name in names:
        stats = ic_stats.get(name, {})
        if not isinstance(stats, Mapping):
            stats = {"ic_mean": stats}
        needs_mean = _ic_value(stats, "ic_mean") is None
        needs_ir = _ic_value(stats, "ic_ir") is None
        if (needs_mean or needs_ir) and name in series_frame:
            values = series_frame[name].dropna()
            if len(values):
                stats = dict(stats)
                if needs_mean:
                    stats["ic_mean"] = float(values.mean())
                if needs_ir:
                    stats["ic_ir"] = ic_ir(values)
                ic_stats[name] = stats
    return series_frame


def _rank_factors(names: list[str], ic_stats: dict
                  ) -> tuple[dict[str, dict], list[str]]:
    priorities: dict[str, dict] = {}
    rank_values: dict[str, tuple[float, float, float]] = {}
    order = {name: index for index, name in enumerate(names)}
    for name in names:
        stats = ic_stats.get(name, {})
        mean = _ic_value(stats, "ic_mean")
        ir = _ic_value(stats, "ic_ir")
        t_stat = _ic_value(stats, "t_stat")
        strength = abs(mean) if mean is not None else 0.0
        stability = abs(ir) if ir is not None else 0.0
        priorities[name] = {
            "ic_mean": mean,
            "ic_ir": ir,
            "t_stat": t_stat,
            "strength": _rounded(strength),
            "stability": _rounded(stability),
        }
        rank_values[name] = (strength, stability, abs(t_stat) if t_stat is not None else 0.0)

    ranked = sorted(
        names,
        key=lambda name: (
            -rank_values[name][0],
            -rank_values[name][1],
            -rank_values[name][2],
            order[name],
        ),
    )
    return priorities, ranked


def _build_correlation(names: list[str], observations: pd.DataFrame,
                       series_frame: pd.DataFrame, correlation_matrix: Any,
                       method: str) -> tuple[pd.DataFrame, str]:
    if correlation_matrix is not None:
        corr = _normalise_matrix(correlation_matrix, names)
        correlation_basis = "provided_matrix"
    elif not observations.empty and len(observations.columns):
        numeric_observations = observations.reindex(columns=names)
        corr = numeric_observations.corr(method=method)
        correlation_basis = "factor_values"
    elif not series_frame.empty:
        corr = series_frame.reindex(columns=names).corr(method=method)
        correlation_basis = "ic_series"
    else:
        corr = pd.DataFrame(np.nan, index=names, columns=names)
        correlation_basis = "unavailable"

    corr = corr.reindex(index=names, columns=names)
    for name in names:
        corr.loc[name, name] = 1.0
    return corr, correlation_basis


def _strongest_correlation(name: str, kept: list[str],
                           corr: pd.DataFrame) -> tuple[float, float, str] | None:
    comparisons = []
    for retained in kept:
        value = _float_or_none(corr.loc[name, retained])
        if value is not None:
            comparisons.append((abs(value), value, retained))
    return max(comparisons, default=None)


def _decision_payload(name: str, action: str, reason: str,
                      correlated_with: str | None,
                      strongest: tuple[float, float, str] | None,
                      threshold_value: float, priorities: dict[str, dict]) -> dict:
    return {
        "factor": name,
        "action": action,
        "reason": reason,
        "correlated_with": correlated_with,
        "correlation": _rounded(strongest[1]) if strongest else None,
        "abs_correlation": _rounded(strongest[0]) if strongest else None,
        "threshold": threshold_value,
        "priority": dict(priorities[name]),
    }


def _greedy_dedupe(ranked: list[str], corr: pd.DataFrame, threshold_value: float,
                   priorities: dict[str, dict]
                   ) -> tuple[list[str], list[str], list[dict], dict[str, str]]:
    kept: list[str] = []
    removed: list[str] = []
    decisions: list[dict] = []
    reasons: dict[str, str] = {}
    for name in ranked:
        strongest = _strongest_correlation(name, kept, corr)
        if strongest and strongest[0] >= threshold_value:
            abs_corr, signed_corr, other = strongest
            reason = (
                f"剔除：与已保留因子 {other} 的相关系数 {signed_corr:.6f}，"
                f"|corr|={abs_corr:.6f} >= {threshold_value:.2f}；"
                "按 |IC 均值|、|IC IR| 优先保留更强/更稳定者"
            )
            removed.append(name)
            action, correlated_with = "removed", other
        else:
            kept.append(name)
            correlated_with = None
            if not kept[:-1]:
                reason = "保留：IC 优先级最高或同优先级中最先出现"
            elif strongest:
                abs_corr, _, other = strongest
                reason = (
                    f"保留：与已保留因子 {other} 的最高 |corr|={abs_corr:.6f} "
                    f"< {threshold_value:.2f}"
                )
            else:
                reason = "保留：与已保留因子的相关性不可计算（常数或共同样本不足）"
            action = "kept"
        reasons[name] = reason
        decisions.append(_decision_payload(
            name, action, reason, correlated_with, strongest, threshold_value, priorities))
    return kept, removed, decisions, reasons


def deduplicate_factors(
    factors: pd.DataFrame | Mapping[str, Any] | None,
    ic_stats: dict | None = None,
    threshold: float = 0.85,
    *,
    correlation_matrix: pd.DataFrame | Mapping | None = None,
    method: str = "spearman",
) -> dict:
    """按 IC 强度、IC 稳定性优先的贪心相关性去重。

    排序主键为 ``|ic_mean|``，次键为 ``|ic_ir|``（缺失时参考 ``|t_stat|``）。
    候选因子与任一已保留因子的 ``|corr| >= threshold`` 时剔除；负相关同样处理。
    常数或共同样本不足导致的不可计算相关性不参与剔除。
    """
    threshold_value = _validate_dedupe_args(threshold, method)
    factors, ic_stats, ic_series, correlation_matrix = _extract_ic_inputs(
        factors, ic_stats, correlation_matrix
    )
    observations = _observations_frame(factors)
    if observations.columns.has_duplicates:
        raise ValueError("factors 不能包含重复列名")

    names = list(dict.fromkeys(
        [str(name) for name in observations.columns]
        + _matrix_names(correlation_matrix)
        + [str(name) for name in ic_stats]
    ))
    if not names:
        return _empty_dedupe_result(threshold_value, method)

    series_frame = _fill_ic_stats_from_series(names, ic_stats, ic_series)
    priorities, ranked = _rank_factors(names, ic_stats)
    corr, correlation_basis = _build_correlation(
        names, observations, series_frame, correlation_matrix, method)
    kept, removed, decisions, reasons = _greedy_dedupe(
        ranked, corr, threshold_value, priorities)
    matrix = {row: {col: _rounded(corr.loc[row, col]) for col in names} for row in names}

    return {
        "ok": True,
        "reason": None,
        "threshold": threshold_value,
        "method": method,
        "correlation_basis": correlation_basis,
        "kept": kept,
        "removed": removed,
        "decisions": decisions,
        "reasons": reasons,
        "priority": priorities,
        "correlation_matrix": matrix,
    }
