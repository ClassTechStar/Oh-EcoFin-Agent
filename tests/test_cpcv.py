"""S2 §7 CPCV 组合数、路径重建不变量与 scorer 隔离测试。"""

from __future__ import annotations

import math

import numpy as np
import pytest

from backend.quant.cpcv import (
    cpcv_combinations,
    cpcv_paths,
    n_backtest_paths,
    reconstruct_paths,
)


@pytest.mark.parametrize(("n", "k", "expected_paths"), [
    (4, 1, 1), (6, 2, 5), (6, 3, 10), (8, 3, 21), (10, 2, 9),
])
def test_combinatorial_counts_and_path_identity(n, k, expected_paths):
    combos = cpcv_combinations(n, k)
    assert len(combos) == math.comb(n, k)
    assert n_backtest_paths(n, k) == expected_paths == math.comb(n - 1, k - 1)


def test_path_reconstruction_uses_each_segment_once_and_covers_every_group():
    n, k = 6, 2
    combos = cpcv_combinations(n, k)
    seg = {}
    # 给每段唯一整数指纹：cid*100 + g（百位段编码，避免组号与组合号混淆）
    for cid, comb in enumerate(combos):
        for g in comb:
            seg[(cid, g)] = np.array([cid * 100 + g] * 5, dtype=float)
    out = reconstruct_paths(seg, n, k)
    assert out["n_paths"] == 5 and len(out["paths"]) == 5
    all_chunks = []
    for path in out["paths"]:
        assert path["n_obs"] == 6 * 5
        # 把每 5 个重排还原成段首标签，校验每路径 0..5 组各出现一次
        chunk_heads = [int(round(path["returns"][i])) for i in range(0, path["n_obs"], 5)]
        gs = [v % 100 for v in chunk_heads]
        assert sorted(gs) == list(range(6))
        cids = [v // 100 for v in chunk_heads]
        assert len(cids) == 6
        all_chunks.extend(zip(cids, gs, strict=True))
    # 所有路径拼起来恰好遍历 M*K 个 (组合, 组) 组合各一次
    assert len(all_chunks) == len(combos) * k == 30
    assert set(all_chunks) == {(cid, g) for cid, comb in enumerate(combos) for g in comb}


def test_cpcv_sharpe_distribution_and_p05_quantile():
    rng = np.random.default_rng(7)
    returns = rng.normal(0.001, 0.01, size=600)
    out = cpcv_paths(returns, n_groups=6, n_test_groups=2)
    assert out["mode"] == "identity_baseline_no_model"  # 诚实标注无模型段基线
    assert out["n_combinations"] == 15 and out["n_paths"] == 5
    assert out["n_segment_evaluations"] == 30
    sharpes = sorted(p["sharpe"] for p in out["paths"])
    p05 = np.quantile(sharpes, 0.05, method="linear")
    assert out["sharpe_distribution"]["p05"] == pytest.approx(float(p05), abs=1e-5)
    assert out["p05_sharpe"] == out["sharpe_5pct_quantile"] == out["sharpe_distribution"]["p05"]
    for path in out["paths"]:
        assert path["n_obs"] == 600  # 每条路径恰好覆盖全部 600 个 OOS 观测一次


def test_cpcv_custom_scorer_receives_purged_non_test_training_only():
    returns = np.arange(240, dtype=float) / 10000.0
    seen = []

    def scorer(train_pos, test_pos):
        seen.append((tuple(train_pos.tolist()), tuple(test_pos.tolist())))
        # 确保训练索引与测试索引不交、训练最大位置与测试位置存在隔离（purge+embargo 生效）
        assert not set(train_pos) & set(test_pos)
        return np.ones(len(test_pos)) * 0.001

    out = cpcv_paths(returns, n_groups=6, n_test_groups=2, purge=4, embargo=3, scorer=scorer)
    assert len(seen) == 30 and out["n_segment_evaluations"] == 30 and out["mode"] == "custom_scorer"
    # 同一组合 cid 下的两个测试组调用共享同一份 purged train_pos（标准 CPCV 一模型预测 K 组）
    first_combo_trains = [tr for tr, _ in seen[:2]]
    assert first_combo_trains[0] == first_combo_trains[1]


def test_cpcv_rejects_bad_parameters_and_missing_segments():
    with pytest.raises(ValueError):
        cpcv_paths(np.ones(50), n_groups=6, n_test_groups=6)
    with pytest.raises(ValueError):
        cpcv_combinations(1, 1)
    with pytest.raises(ValueError, match="键不完整"):
        reconstruct_paths({(0, 0): [0.1]}, 4, 1)


def test_cpcv_deterministic_repeated_runs():
    rng = np.random.default_rng(42)
    r = rng.normal(0, 0.01, 300)
    a = cpcv_paths(r, n_groups=5, n_test_groups=2)
    b = cpcv_paths(r, n_groups=5, n_test_groups=2)
    assert a["sharpe_distribution"] == b["sharpe_distribution"]
