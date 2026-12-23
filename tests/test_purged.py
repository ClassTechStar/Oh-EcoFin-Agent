"""S2 §7 PurgedKFold / PurgedGroupKFold / WalkForwardSplit / apply_embargo 金样（≥10 组）。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from sklearn.base import clone

from backend.quant.purged import (
    PurgedGroupKFold,
    PurgedKFold,
    WalkForwardSplit,
    apply_embargo,
    embargo_drop_indices,
)


def test_basic_purged_kfold_partitions_all_rows():
    X = pd.DataFrame({"x": range(20)}, index=pd.date_range("2026-01-01", periods=20))
    folds = list(PurgedKFold(n_splits=4).split(X))
    assert len(folds) == 4
    test_all = np.concatenate([te for _, te in folds])
    assert sorted(test_all.tolist()) == list(range(20))
    for tr, te in folds:
        assert not set(tr) & set(te)
        assert np.all(np.diff(tr) >= 0) and np.all(np.diff(te) > 0)


def test_purge_integer_removes_label_window_rows_before_test():
    X = np.arange(40).reshape(-1, 1)
    # purge=3：测试起点前 3 个训练行标签窗口延伸至测试起点，必须被剔除
    for tr, te in PurgedKFold(n_splits=4, purge=3, embargo=0).split(X):
        assert te.min() - 1 not in tr and te.min() - 3 not in tr
        before = tr[tr < te.min()]
        if len(before):
            assert te.min() - before.max() - 1 == 3


def test_explicit_overlapping_label_interval_removed_deep_into_train():
    times = pd.date_range("2026-01-01", periods=30, freq="D")
    # 第 5 行样本标签跨度到第 18 天（深跨测试折 20..24），即使位置离测试很远也必须剔除
    t1 = (times + pd.Timedelta(days=1)).to_numpy()
    t1[5] = times[25].to_datetime64()  # 第 5 行标签跨到第 25 天，伸进 fold 4 测试窗 [24..29]
    cv = PurgedKFold(n_splits=5, purge=0).set_label_end_times(t1).set_evaluation_times(times)
    folds = list(cv.split(np.zeros((30, 1))))
    tr, te = folds[4]
    assert te.min() == 24 and 20 not in te
    assert 5 not in tr and 4 in tr  # 深跨标签的第 5 行被剔除，未重叠的第 4 行保留
    tr2, te2 = folds[3]
    assert 20 in te2 and 20 not in tr2 and 5 not in tr2


def test_embargo_removes_only_post_test_buffer_with_exact_boundary():
    X = np.arange(50)
    cv = PurgedKFold(n_splits=5, purge=0, embargo=4)
    for tr, te in cv.split(X):
        e_max = te.max()
        removed = [p for p in range(e_max + 1, min(50, e_max + 5))]
        assert all(p not in tr for p in removed)
        if e_max + 5 < 50:
            assert e_max + 5 in tr  # e+embargo+1 恰好保留
        assert all(p < e_max or p not in range(e_max + 1, e_max + 5) for p in tr)


def test_apply_embargo_rows_fraction_time_and_auto():
    times = np.arange(100)
    test_times = np.array([20, 21])
    mask_rows = apply_embargo(times, test_times, embargo=5, units="rows")
    assert mask_rows.dtype == bool and mask_rows.shape == (100,)
    assert np.array_equal(np.flatnonzero(~mask_rows), np.array([22, 23, 24, 25, 26]))
    assert mask_rows[:22].all()  # 0..21（含测试点本身）不被测试后缓冲标记

    mask_frac = apply_embargo(times, test_times, embargo=0.1, units="fraction")
    assert len(np.flatnonzero(~mask_frac)) == 10
    mask_auto_frac = apply_embargo(times, test_times, embargo=0.1, units="auto")
    assert np.array_equal(mask_frac, mask_auto_frac)

    dt = pd.date_range("2026-01-01", periods=30, freq="D").to_numpy()
    tdt = dt[[5, 6]]
    mask_t = apply_embargo(dt, tdt, embargo=pd.Timedelta(days=3), units="time")
    kept_pos = set(np.flatnonzero(mask_t).tolist())
    assert {7, 8, 9} .isdisjoint(kept_pos)  # 3 月? 日单位下 7,8,9 三日落入 (t6, t6+3D]
    assert 10 in kept_pos and 0 in kept_pos and 5 in kept_pos
    mask_auto_t = apply_embargo(dt, tdt, embargo="3D", units="auto")
    assert np.array_equal(mask_t, mask_auto_t)
    assert np.array_equal(embargo_drop_indices(times, test_times, 5, "rows"),
                          np.array([22, 23, 24, 25, 26]))


def test_embargo_never_out_of_bounds_or_before_test():
    times = np.arange(10)
    mask = apply_embargo(times, np.array([8, 9]), embargo=20, units="rows")
    assert mask[:10].all()  # e+1.. 全越界 -> 不剔除任何现有行
    mask2 = apply_embargo(times, np.array([9]), embargo=3, units="rows")
    assert mask2.all()


def test_sklearn_clone_and_param_protocol():
    for est in (PurgedKFold(n_splits=3, purge=2, embargo=1),
                PurgedGroupKFold(n_splits=3, purge=1, embargo=2),
                WalkForwardSplit(n_splits=3, train_size=20, test_size=5, purge=2, embargo=3)):
        c = clone(est)
        assert c.get_params() == est.get_params() and c is not est
        c.set_params(n_splits=4)
        assert c.get_params()["n_splits"] == 4 and est.get_params()["n_splits"] == 3
        with pytest.raises(ValueError):
            est.set_params(unknown_param=1)


def test_group_kfold_never_splits_same_time_group_and_purges():
    dates = np.repeat(pd.date_range("2026-01-01", periods=12, freq="D").to_numpy(), 3)  # 每天 3 只标的
    groups = np.repeat(np.arange(12), 3)
    cv = PurgedGroupKFold(n_splits=3, purge=2, embargo=1).set_evaluation_times(dates)
    seen_test_groups = []
    for tr, te in cv.split(np.zeros((36, 1)), groups=groups):
        g_tr, g_te = set(groups[tr].tolist()), set(groups[te].tolist())
        assert g_tr.isdisjoint(g_te), "同一时间组不得同时出现在训练与测试"
        assert all(g not in g_tr for g in g_te)
        seen_test_groups.extend(sorted(g_te))
    assert sorted(seen_test_groups) == list(range(12))


def test_walk_forward_strictly_past_train_and_separation_gap():
    X = np.arange(120).reshape(-1, 1)
    cv = WalkForwardSplit(n_splits=4, train_size=30, test_size=10, purge=5, embargo=3)
    folds = list(cv.split(X))
    assert len(folds) == 4 and cv.get_n_splits(X) == 4
    prev_te = -1
    for tr, te in folds:
        assert tr.max() < te.min()
        assert te.min() - tr.max() - 1 == 8  # purge 5 + embargo 3 隔离行
        assert len(tr) <= 30 and len(te) == 10
        assert te.min() > prev_te
        prev_te = te.min()


def test_walk_forward_expanding_and_max_train_cap():
    X = np.arange(100).reshape(-1, 1)
    exp_folds = list(WalkForwardSplit(n_splits=3, test_size=10, purge=0, embargo=0).split(X))
    assert exp_folds[0][0][0] == 0
    assert len(exp_folds[1][0]) > len(exp_folds[0][0])
    capped = list(WalkForwardSplit(n_splits=3, test_size=10, max_train_size=25).split(X))
    assert all(len(tr) <= 25 for tr, _ in capped)


def test_unsorted_times_and_invalid_params_rejected():
    with pytest.raises(ValueError, match="非递减"):
        list(PurgedKFold(n_splits=2).split(pd.DataFrame({"x": [1, 2, 3]}, index=[3, 1, 2])))
    with pytest.raises(ValueError):
        list(PurgedKFold(n_splits=10).split(np.arange(5)))
    with pytest.raises(ValueError):
        apply_embargo(np.arange(10), np.array([2]), embargo=-1)
    with pytest.raises(ValueError):
        apply_embargo(np.arange(10), np.array([2]), embargo=3, units="bogus")
    with pytest.raises(ValueError):
        list(PurgedGroupKFold().split(np.arange(10)))
    with pytest.raises(ValueError):
        PurgedKFold(n_splits=2).set_label_end_times([1, 0, 1, 1]).split(np.arange(4)).__next__()
    # 反例防护：整数位置时间轴 + 时间戳 t1 必须拒绝（不能把时间戳静默当大整数搜入位置轴）
    dt_t1 = pd.date_range("2026-01-02", periods=4).to_numpy()
    with pytest.raises(ValueError, match="整数位置"):
        PurgedKFold(n_splits=2).set_label_end_times(dt_t1).split(np.arange(4)).__next__()


def test_skill_style_evaluation_times_workflow():
    """模拟 SKILL 指引：用 evaluation_times 显式构造并逐折核对标签区间不重叠。"""
    evaluation_times = pd.date_range("2025-01-01", periods=60, freq="B")
    label_horizon_bars = 5
    cv = PurgedKFold(n_splits=5, purge=label_horizon_bars, embargo=2)
    cv.set_evaluation_times(evaluation_times)
    for tr, te in cv.split(np.zeros((60, 1))):
        # 对所有测试样本 j 和保留训练样本 i，区间 [i, i+h] 与 [j, j+h] 不得重叠
        for j in te:
            for i in tr:
                assert not (i <= j + label_horizon_bars and j <= i + label_horizon_bars)
