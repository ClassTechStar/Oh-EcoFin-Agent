"""防泄漏时序交叉验证（方案 §7，参考 purgedcv）：purge + embargo + sklearn .split 协议。

区间与单位约定（写进 SKILL 与测试，避免歧义）：
- `split(X, y=None, groups=None)` 返回**原始行位置整数索引**（升序、train/test 不重叠）；
- 默认时间轴为 `X.index`（若是 DataFrame/Series）否则 `0..n-1`；要求非递减有序，拒绝乱序输入；
- 标签区间默认为 `[i, i + purge_bars]`（bar 位置闭区间；`purge` 整数即标签窗口宽度），
  也可通过 `.set_label_end_times(t1)` 显式给定每个样本的标签结束时间（或整数位置），
  或通过 `.set_evaluation_times(times)` 指定 `evaluation_times` 时间轴；
- `embargo` 单位为行/比例时为整数 bar 数或 `(0,1)` 比例；`apply_embargo` 剔除测试样本后
  `(e, e + embargo_rows]` 区间内的行，绝不剔除测试前样本，绝不越界；
- `WalkForwardSplit` 训练严格在测试之前，显式在测试起点前留 `purge + embargo` 行隔离带。
"""

from __future__ import annotations

import math
from collections.abc import Iterator

import numpy as np
import pandas as pd

_UNITS = ("auto", "rows", "fraction", "time")


class _SklearnParamsMixin:
    """最小 sklearn 参数协议（clone/get_params/set_params，无需继承第三方基类）。"""

    _param_names: tuple[str, ...] = ()

    def get_params(self, deep: bool = True) -> dict:
        _ = deep
        return {name: getattr(self, name) for name in self._param_names}

    def set_params(self, **params):
        for key, value in params.items():
            if key not in self._param_names:
                raise ValueError(f"未知参数 {key!r}，可选：{self._param_names}")
            setattr(self, key, value)
        return self


def _as_times(times) -> np.ndarray:
    arr = np.asarray(times)
    if arr.ndim != 1 or len(arr) == 0:
        raise ValueError("times 必须是非空一维序列")
    return arr


def _check_monotonic(times: np.ndarray) -> None:
    if len(times) > 1 and np.any(times[1:] < times[:-1]):
        raise ValueError("evaluation_times/times 必须按时间非递减排序（乱序会造成未来泄漏）")


def _resolve_row_count(value, n: int) -> int:
    """把 int 行数或 (0,1) 比例解析为非负行数；拒绝负数/NaN/inf/≥1 非整数比例误用。"""
    if isinstance(value, bool):
        raise ValueError("行数参数不能是布尔值")
    if isinstance(value, (float, np.floating)):
        if not math.isfinite(float(value)) or value < 0:
            raise ValueError(f"无效行数/比例: {value}")
        if 0 < value < 1:
            return int(math.ceil(value * n))
        if float(value).is_integer():
            return int(value)
        raise ValueError(f"非整数且不在 (0,1) 的比例非法: {value}")
    if isinstance(value, (int, np.integer)):
        if value < 0:
            raise ValueError(f"行数不能为负: {value}")
        return int(value)
    raise ValueError(f"无法解析行数参数: {value!r}")


def _infer_units(embargo, units: str, times: np.ndarray) -> str:
    units = str(units or "auto").strip().lower()
    if units not in _UNITS:
        raise ValueError(f"未知 units={units!r}，可选 {_UNITS}")
    if units != "auto":
        return units
    if isinstance(embargo, (pd.Timedelta,)) or (isinstance(embargo, str) and _looks_like_duration(embargo)):
        return "time"
    if isinstance(embargo, (float, np.floating)) and 0 < float(embargo) < 1:
        return "fraction"
    if np.issubdtype(times.dtype, np.datetime64) and isinstance(embargo, str):
        return "time"
    return "rows"


def _looks_like_duration(text: str) -> bool:
    s = text.strip()
    return bool(s) and any(ch in s.lower() for ch in ("d", "h", "min", "m", "s")) and not s.isdigit()


def _interval_mask(length: int, starts: np.ndarray, ends: np.ndarray) -> np.ndarray:
    """差分数组标记闭开区间 [start, end) 并集：返回布尔数组 True=落在任一区间内。"""
    diff = np.zeros(length + 1, dtype=np.int64)
    valid = (starts >= 0) & (starts < length) & (ends > starts)
    s = np.clip(starts[valid], 0, length)
    e = np.clip(ends[valid], 0, length)
    np.add.at(diff, s, 1)
    np.add.at(diff, e, -1)
    return np.cumsum(diff[:-1]) > 0


def _test_run_ends(pos: np.ndarray) -> np.ndarray:
    """连续测试位置区段的末位置（区段内测试点本身绝不进入“测试后缓冲”）。"""
    p = np.unique(np.asarray(pos, dtype=np.int64))
    if len(p) == 0:
        return p
    breaks = np.flatnonzero(np.diff(p) > 1)
    return np.concatenate([p[breaks], p[-1:]])


def _embargo_row_positions(n: int, test_pos: np.ndarray, embargo_rows: int) -> np.ndarray:
    """各测试连续区段末尾之后 `(e, e+embargo_rows]` 的剔除位置（自动裁剪到 [0, n)）。"""
    ends_pos = _test_run_ends(test_pos)
    if embargo_rows <= 0 or len(ends_pos) == 0:
        return np.empty(0, dtype=np.int64)
    starts = ends_pos + 1
    ends = starts + int(embargo_rows)
    return np.flatnonzero(_interval_mask(n, starts, ends))


def apply_embargo(times, test_times, embargo=0, units: str = "auto", *,
                  pct_embargo: float | None = None) -> np.ndarray:
    """返回长度等于 `times` 的**保留布尔掩码**（True=不在测试后 embargo 缓冲内）。

    - `units="rows"`：embargo 为整数行数（或浮点整数），按行位置计数；
    - `units="fraction"`：embargo 为 `(0,1)` 比例，行数 = `ceil(比例 × len(times))`；
    - `units="time"`：embargo 为 `pd.Timedelta` / 可解析时长字符串（如 `"5D"`、`"3h"`），
      剔除时间满足 `t_test_end < t_i <= t_test_end + delta` 的行（`t_test_end` 为测试时间本身，
      标签重叠部分由 purge 处理，二者职责分离）；
    - `units="auto"`：Timedelta/时长字符串判 time，(0,1) 浮点判 fraction，其余判 rows。
    """
    arr = _as_times(times)
    _check_monotonic(arr)
    if len(test_times) == 0:
        return np.ones(len(arr), dtype=bool)
    ttest = _coerce_like_times(test_times, arr)
    if len(ttest) == 0:
        return np.ones(len(arr), dtype=bool)
    if pct_embargo is not None:
        embargo, units = pct_embargo, "fraction"
    n = len(arr)
    mode = _infer_units(embargo, units, arr)
    pos = np.clip(np.searchsorted(arr, ttest, side="left"), 0, n - 1)
    if mode in ("rows", "fraction"):
        count = _resolve_row_count(embargo, n)
        removed_pos = _embargo_row_positions(n, pos, count)
        return ~_mask_from_positions(n, removed_pos)
    delta = pd.Timedelta(embargo)
    if delta < pd.Timedelta(0):
        raise ValueError("时间 embargo 不能为负")
    t_arr = pd.to_datetime(pd.Series(arr)).to_numpy(dtype="datetime64[ns]")
    end_times = t_arr[_test_run_ends(pos)] + delta.to_timedelta64()
    lower_times = t_arr[_test_run_ends(pos)]
    dropped = np.zeros(n, dtype=bool)
    for begin in range(0, len(end_times), 128):
        lo_chunk = lower_times[begin:begin + 128]
        hi_chunk = end_times[begin:begin + 128]
        hit = (t_arr[:, None] > lo_chunk[None, :]) & (t_arr[:, None] <= hi_chunk[None, :])
        dropped |= hit.any(axis=1)
    return ~dropped


def _mask_from_positions(n: int, positions: np.ndarray) -> np.ndarray:
    mask = np.zeros(n, dtype=bool)
    mask[positions] = True
    return mask


def embargo_drop_indices(times, test_times, embargo=0, units: str = "auto") -> np.ndarray:
    """`apply_embargo` 的补集：返回被剔除的行位置整数索引。"""
    return np.flatnonzero(~apply_embargo(times, test_times, embargo=embargo, units=units))


def _coerce_like_times(values, times: np.ndarray) -> np.ndarray:
    """保证 t1/test_times 与主时间轴同一单位域；禁止把时间戳静默当大整数搜入整数位置轴。"""
    arr_v = np.asarray(values)
    if np.issubdtype(times.dtype, np.datetime64):
        return pd.to_datetime(pd.Series(arr_v)).to_numpy(dtype="datetime64[ns]")
    if np.issubdtype(arr_v.dtype, np.datetime64):
        raise ValueError("label_end_times/test_times 是时间戳但主时间轴是整数位置；"
                         "请用带 DatetimeIndex 的 X 或先 set_evaluation_times 显式指定时间轴")
    return arr_v


def _label_end_positions(n: int, times: np.ndarray, purge_rows: int,
                         label_end_times) -> np.ndarray:
    if label_end_times is None:
        return np.minimum(np.arange(n, dtype=np.int64) + purge_rows, n - 1)
    raw = _coerce_like_times(label_end_times, times)
    if len(raw) != n:
        raise ValueError(f"label_end_times 长度 {len(raw)} 与样本数 {n} 不一致")
    pos = np.searchsorted(times, raw, side="right") - 1
    pos = np.minimum(pos, n - 1)
    if np.any(pos < np.arange(n)):
        raise ValueError("label_end_times 早于样本自身时间（标签窗口长度不能为负）")
    return pos


def _overlapping_train_mask(train_pos: np.ndarray, test_pos: np.ndarray,
                            lend: np.ndarray) -> np.ndarray:
    """训练候选区间 [i, lend[i]] 与任一测试区间 [j, lend[j]] 相交的布尔掩码。"""
    overlap = np.zeros(len(train_pos), dtype=bool)
    t_lend = lend[test_pos]
    tr_lend = lend[train_pos]
    for begin in range(0, len(test_pos), 128):
        t_start = test_pos[begin:begin + 128][None, :]
        t_end = t_lend[begin:begin + 128][None, :]
        overlap |= ((train_pos[:, None] <= t_end) & (t_start <= tr_lend[:, None])).any(axis=1)
    return overlap


def _purged_train_test(n: int, test_pos: np.ndarray, times: np.ndarray, purge,
                       embargo, label_end_times) -> tuple[np.ndarray, np.ndarray]:
    purge_rows = _resolve_row_count(purge, n)
    embargo_rows = _resolve_row_count(embargo, n)
    lend = _label_end_positions(n, times, purge_rows, label_end_times)
    all_pos = np.arange(n, dtype=np.int64)
    test_pos = np.unique(np.asarray(test_pos, dtype=np.int64))
    train_pos = np.setdiff1d(all_pos, test_pos)
    overlap = _overlapping_train_mask(train_pos, test_pos, lend)
    train_pos = train_pos[~overlap]
    embargo_pos = _embargo_row_positions(n, test_pos, embargo_rows)
    if len(embargo_pos):
        train_pos = np.setdiff1d(train_pos, embargo_pos)
    return np.sort(train_pos), test_pos


class PurgedKFold(_SklearnParamsMixin):
    """sklearn 协议 Purged K-Fold：连续测试折，剔除重叠标签训练样本并加测试后 embargo。"""

    _param_names = ("n_splits", "purge", "embargo")

    def __init__(self, n_splits: int = 5, purge=0, embargo=0):
        self.n_splits = n_splits
        self.purge = purge
        self.embargo = embargo
        self._label_end_times = None
        self._evaluation_times = None

    def set_label_end_times(self, t1):
        self._label_end_times = None if t1 is None else np.asarray(t1)
        return self

    def set_evaluation_times(self, times):
        self._evaluation_times = None if times is None else _as_times(times)
        return self

    def get_n_splits(self, X=None, y=None, groups=None) -> int:
        _ = X, y, groups
        return int(self.n_splits)

    def split(self, X, y=None, groups=None) -> Iterator[tuple[np.ndarray, np.ndarray]]:
        _ = y, groups
        n = len(X)
        n_splits = int(self.n_splits)
        if n_splits < 2 or n_splits > n:
            raise ValueError(f"n_splits={n_splits} 须在 [2, 样本数 {n}] 内")
        times = self._evaluation_times if self._evaluation_times is not None else (
            X.index.to_numpy() if hasattr(X, "index") else np.arange(n))
        _check_monotonic(_as_times(times))
        for block in np.array_split(np.arange(n, dtype=np.int64), n_splits):
            yield _purged_train_test(n, block, times, self.purge, self.embargo, self._label_end_times)


class PurgedGroupKFold(_SklearnParamsMixin):
    """按时间分组（如多标的同一交易日为同组）切分：同组绝不跨 train/test，并做 purge/embargo。"""

    _param_names = ("n_splits", "purge", "embargo")

    def __init__(self, n_splits: int = 5, purge=0, embargo=0):
        self.n_splits = n_splits
        self.purge = purge
        self.embargo = embargo
        self._label_end_times = None
        self._evaluation_times = None

    def set_label_end_times(self, t1):
        self._label_end_times = None if t1 is None else np.asarray(t1)
        return self

    def set_evaluation_times(self, times):
        self._evaluation_times = None if times is None else _as_times(times)
        return self

    def get_n_splits(self, X=None, y=None, groups=None) -> int:
        _ = X, y, groups
        return int(self.n_splits)

    def _ordered_groups(self, groups: np.ndarray, times: np.ndarray) -> np.ndarray:
        uniq = np.unique(groups)
        first_pos = {g: int(np.flatnonzero(groups == g)[0]) for g in uniq}
        _ = times
        return np.array(sorted(uniq, key=lambda g: first_pos[g]))

    def split(self, X, y=None, groups=None) -> Iterator[tuple[np.ndarray, np.ndarray]]:
        _ = y
        if groups is None:
            raise ValueError("PurgedGroupKFold 必须提供 groups（如交易日期/时间组）")
        groups_arr = np.asarray(groups)
        n = len(groups_arr)
        n_splits = int(self.n_splits)
        if n != len(X) or n_splits < 2 or n_splits > len(np.unique(groups_arr)):
            raise ValueError("groups 长度或 n_splits 不合法（须满足 n_splits <= 组数且 <= 样本数）")
        times = self._evaluation_times if self._evaluation_times is not None else (
            X.index.to_numpy() if hasattr(X, "index") else np.arange(n))
        times = _as_times(times)
        _check_monotonic(times)
        ordered = self._ordered_groups(groups_arr, times)
        for chunk in np.array_split(ordered, n_splits):
            test_pos = np.flatnonzero(np.isin(groups_arr, chunk))
            yield _purged_train_test(n, test_pos, times, self.purge, self.embargo, self._label_end_times)


class WalkForwardSplit(_SklearnParamsMixin):
    """前向滚动切分：训练严格早于测试，测试前显式隔离 `purge + embargo` 行。

    - `test_size` 默认 `max(1, n // (n_splits + 1))`；`step_size` 默认 `test_size`；
    - `train_size` 给定时为滚动定长训练窗，未给定时扩展窗口（从 0 起），
      `max_train_size` 可额外限制最大训练跨度；
    - 最后一折测试区间右端对齐样本末尾，向前递推得到各折区间，数据不足即停止产出。
    """

    _param_names = ("n_splits", "train_size", "test_size", "step_size", "max_train_size", "purge", "embargo")

    def __init__(self, n_splits: int = 5, train_size: int | None = None,
                 test_size: int | None = None, step_size: int | None = None,
                 max_train_size: int | None = None, purge=0, embargo=0):
        self.n_splits = n_splits
        self.train_size = train_size
        self.test_size = test_size
        self.step_size = step_size
        self.max_train_size = max_train_size
        self.purge = purge
        self.embargo = embargo

    def _bounds(self, n: int) -> list[tuple[int, int, int, int]]:
        n_splits = int(self.n_splits)
        if n_splits < 1:
            raise ValueError("n_splits 须 ≥1")
        t_size = int(self.test_size) if self.test_size is not None else max(1, n // (n_splits + 1))
        step = int(self.step_size) if self.step_size is not None else t_size
        if t_size < 1 or step < 1:
            raise ValueError("test_size/step_size 须为正整数")
        purge_rows = _resolve_row_count(self.purge, n)
        embargo_rows = _resolve_row_count(self.embargo, n)
        gap = purge_rows + embargo_rows
        total_back = (n_splits - 1) * step + t_size
        latest_test_start = n - total_back
        out = []
        for k in range(n_splits):
            test_start = latest_test_start + k * step
            test_stop = test_start + t_size
            train_stop = test_start - gap
            if train_stop <= 0 or test_stop > n or test_start < 0:
                break
            train_start = 0
            if self.train_size is not None:
                train_start = max(0, train_stop - int(self.train_size))
            if self.max_train_size is not None:
                train_start = max(train_start, train_stop - int(self.max_train_size))
            if train_stop - train_start >= 1:
                out.append((train_start, train_stop, test_start, test_stop))
        return out

    def get_n_splits(self, X=None, y=None, groups=None) -> int:
        _ = y, groups
        return len(self._bounds(len(X))) if X is not None else int(self.n_splits)

    def split(self, X, y=None, groups=None) -> Iterator[tuple[np.ndarray, np.ndarray]]:
        _ = y, groups
        n = len(X)
        times = X.index.to_numpy() if hasattr(X, "index") else np.arange(n)
        _check_monotonic(_as_times(times))
        for tr0, tr1, te0, te1 in self._bounds(n):
            yield np.arange(tr0, tr1, dtype=np.int64), np.arange(te0, te1, dtype=np.int64)
