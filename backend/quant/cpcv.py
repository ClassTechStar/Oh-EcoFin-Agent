"""组合式 Purged CV（CPCV）与回测路径重建（方案 §7，purgedcv 思路）。

核心性质（有单测严格钉住）：
- 从 N 个连续时间组里取 K 个作测试折，组合数 `M = C(N, K)`；
- 每个组合用**其余所有非测试组**训练（经 purge + embargo 过滤），分别预测其中每个测试组 g，
  形成 `(combo_id, g)` 测试段，共 `K*C(N,K)` 段；
- 不同回测路径数 `P = K/N * C(N,K) = C(N-1, K-1)`（注意是路径数 P 而非组合数 M；
  例如 K=1 时 P=C(N-1,0)=1，M=N 个单组组合恰好顺序拼成唯一一条全样本路径）；
  ① 每条路径恰好拥有 0..N-1 每组各一段；② 全部 `(combo_id, g)` 段在全部路径中**恰好各用一次**；
  ③ 每条路径的段按组序（时间顺序）拼接成完整 OOS 收益序列。
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Sequence

import numpy as np
import pandas as pd

from backend.quant.purged import _purged_train_test

TRADING_DAYS = 244


def cpcv_combinations(n_groups: int, n_test_groups: int) -> list[tuple[int, ...]]:
    if int(n_groups) != n_groups or int(n_test_groups) != n_test_groups:
        raise ValueError("n_groups 与 n_test_groups 必须为整数")
    if n_groups < 2 or not (1 <= n_test_groups < n_groups):
        raise ValueError("须满足 2 <= n_groups 且 1 <= n_test_groups < n_groups")
    return list(itertools.combinations(range(int(n_groups)), int(n_test_groups)))


def n_backtest_paths(n_groups: int, n_test_groups: int) -> int:
    m = math.comb(int(n_groups), int(n_test_groups))
    if (m * n_test_groups) % n_groups != 0:
        raise ValueError("N、K 组合不满足整数路径数")
    return (m * n_test_groups) // n_groups


def _sharpe_periodic(returns: np.ndarray, periods_per_year: int) -> float:
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 2:
        return 0.0
    sd = float(r.std(ddof=0))  # 与 walkforward.sharpe_of 的 ddof=0 口径一致
    return float(r.mean() / sd * math.sqrt(periods_per_year)) if sd > 0 else 0.0


def _coerce_series_array(values, n_groups: int) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    if arr.ndim != 1 or len(arr) != n_groups:
        raise ValueError(f"每个段收益须为一维且长度等于测试组长度 {n_groups}，实得 {arr.shape}")
    return arr


def reconstruct_paths(segment_returns: dict[tuple[int, int], Sequence[float] | np.ndarray],
                      n_groups: int, n_test_groups: int,
                      group_lengths: Sequence[int] | None = None,
                      periods_per_year: int = TRADING_DAYS) -> dict:
    """把 `(combo_id, group_id)` 的 OOS 收益段确定性重建成 P 条完整路径并统计 Sharpe 分布。

    `group_lengths` 缺省时各组长度取首段长度（要求各组等长；面板分组切分请传各组实际长度）。
    """
    combos = cpcv_combinations(n_groups, n_test_groups)
    path_count = n_backtest_paths(n_groups, n_test_groups)
    expected_keys = {(cid, g) for cid, comb in enumerate(combos) for g in comb}
    missing = expected_keys - set(segment_returns)
    extra = set(segment_returns) - expected_keys
    if missing or extra:
        raise ValueError(f"segment_returns 键不完整（缺 {len(missing)} 组、多 {len(extra)} 组）")
    lengths = list(group_lengths) if group_lengths is not None else None
    if lengths is not None and (len(lengths) != n_groups or any(int(x) <= 0 for x in lengths)):
        raise ValueError("group_lengths 须为 n_groups 个正整数")

    per_path_segments: list[list[np.ndarray]] = [[] for _ in range(path_count)]
    segment_usage: dict[tuple[int, int], int] = dict.fromkeys(expected_keys, 0)
    for g in range(n_groups):
        combos_with_g = [cid for cid, comb in enumerate(combos) if g in comb]
        assert len(combos_with_g) == path_count
        expected_len = int(lengths[g]) if lengths is not None else len(segment_returns[(combos_with_g[0], g)])
        for offset, cid in enumerate(combos_with_g):
            arr = np.asarray(segment_returns[(cid, g)], dtype=float)
            if arr.ndim != 1 or len(arr) != expected_len:
                raise ValueError(f"段 {(cid, g)} 长度 {len(arr)} 与组 {g} 长度 {expected_len} 不一致")
            p_idx = (offset + g) % path_count  # 每个 g 都是对 P 个路径槽的置换
            per_path_segments[p_idx].append(arr)
            segment_usage[(cid, g)] += 1
    assert all(v == 1 for v in segment_usage.values()), "每个 (组合,组) 段必须恰好使用一次"

    paths = []
    sharpes = []
    for p_idx, segs in enumerate(per_path_segments):
        assert len(segs) == n_groups
        joined = np.concatenate(segs)
        sr = round(_sharpe_periodic(joined, periods_per_year), 6)
        sharpes.append(sr)
        paths.append({"path_id": p_idx, "n_obs": int(len(joined)),
                      "sharpe": sr, "returns": [round(float(x), 8) for x in joined]})
    arr_s = np.asarray(sharpes, dtype=float)
    distribution = {
        "mean": round(float(arr_s.mean()), 6),
        "median": round(float(np.median(arr_s)), 6),
        "std": round(float(arr_s.std(ddof=0)), 6),
        "min": round(float(arr_s.min()), 6),
        "p05": round(float(np.quantile(arr_s, 0.05, method="linear")), 6),
        "p95": round(float(np.quantile(arr_s, 0.95, method="linear")), 6),
        "max": round(float(arr_s.max()), 6),
    }
    return {
        "n_groups": int(n_groups), "n_test_groups": int(n_test_groups),
        "n_combinations": len(combos), "n_paths": path_count,
        "n_segments_per_group": path_count,
        "paths": paths, "sharpe_distribution": distribution,
        "p05_sharpe": distribution["p05"], "sharpe_5pct_quantile": distribution["p05"],
    }


def cpcv_paths(returns: Sequence[float] | np.ndarray | pd.Series,
               n_groups: int = 6, n_test_groups: int = 2,
               purge=0, embargo=0,
               scorer: Callable[[np.ndarray, np.ndarray], Sequence[float]] | None = None,
               periods_per_year: int = TRADING_DAYS) -> dict:
    """CPCV 主入口：N 组 K 测试折组合 + purge/embargo + 路径重建。

    `scorer(train_pos, test_group_pos) -> 该测试组的 OOS 收益序列`：
    - `train_pos` 已排除该组合全部 K 个测试组的样本并做标签窗口 purge 与测试后 embargo；
    - 为 None 时执行无训练的“原序列段”教学基线（直接把该测试组输入序列作为该段收益），
      并在返回 `mode` 字段如实标为 `identity_baseline_no_model`（绝不冒充训练后模型表现）。
    """
    r = np.asarray(returns, dtype=float)
    if r.ndim != 1 or len(r) < n_groups * 2:
        raise ValueError(f"returns 须为一维且样本数足够（≥2×N 组），实得 {r.shape}")
    combos = cpcv_combinations(n_groups, n_test_groups)
    blocks = np.array_split(np.arange(len(r)), int(n_groups))
    groups_of_row = np.empty(len(r), dtype=np.int64)
    for g, pos in enumerate(blocks):
        groups_of_row[pos] = g
    times = np.arange(len(r))
    segment_returns: dict[tuple[int, int], np.ndarray] = {}
    call_log: list[dict] = []
    for cid, comb in enumerate(combos):
        test_rows_all = np.flatnonzero(np.isin(groups_of_row, list(comb)))
        purged_train, _ = _purged_train_test(len(r), test_rows_all, times, purge, embargo, None)
        for g in comb:
            test_group_pos = blocks[g]
            seg = (scorer(purged_train, test_group_pos) if scorer is not None
                   else r[test_group_pos])
            arr = np.asarray(seg, dtype=float)
            if arr.ndim != 1 or len(arr) != len(test_group_pos):
                raise ValueError(f"scorer 返回段 {(cid, g)} 长度须等于测试组大小 {len(test_group_pos)}")
            segment_returns[(cid, g)] = arr
            call_log.append({"combo_id": cid, "group": g, "train_count": len(purged_train)})
    out = reconstruct_paths(segment_returns, int(n_groups), int(n_test_groups),
                            group_lengths=[len(b) for b in blocks], periods_per_year=periods_per_year)
    out["mode"] = "custom_scorer" if scorer is not None else "identity_baseline_no_model"
    out["purge"] = purge
    out["embargo"] = embargo
    out["n_segment_evaluations"] = len(call_log)
    return out
