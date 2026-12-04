"""T16 分位分层收益与 T17 因子相关性去重。"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from backend.quant.factor_layers import deduplicate_factors, quantile_layer_backtest


def test_quintile_layers_and_long_short_return():
    symbols = [f"S{i:02d}" for i in range(25)]
    factor = pd.Series(np.arange(1, 26, dtype=float), index=symbols)
    forward = pd.Series(np.arange(1, 26, dtype=float) / 100.0, index=symbols)

    out = quantile_layer_backtest(factor, forward)

    assert out["ok"] is True
    assert out["n_groups"] == 5
    assert out["period_count"] == 1
    assert out["sample_count"] == 25
    assert [layer["layer"] for layer in out["layers"]] == [1, 2, 3, 4, 5]
    assert [layer["sample_count"] for layer in out["layers"]] == [5] * 5
    assert [layer["mean_return"] for layer in out["layers"]] == pytest.approx(
        [0.03, 0.08, 0.13, 0.18, 0.23]
    )
    assert out["sample_sizes"] == {"Q1": 5, "Q2": 5, "Q3": 5, "Q4": 5, "Q5": 5}
    assert out["long_short"]["long_layer"] == 5
    assert out["long_short"]["short_layer"] == 1
    assert out["long_short"]["mean_return"] == pytest.approx(0.20)
    assert out["long_short"]["sample_count"] == 10
    assert out["long_short"]["long_return"] == pytest.approx(0.23)
    assert out["long_short"]["short_return"] == pytest.approx(0.03)
    assert out["long_short_return"] == pytest.approx(0.20)
    assert out["groups"] == out["layers"]
    json.dumps(out, allow_nan=False)


def test_long_short_endpoints_stay_fixed_when_extreme_layers_empty():
    """I-2：端点层为空时不得用 Q2/Q4 冒充 Q1/Q5，标签必须与收益一致。"""
    symbols = [f"S{i:02d}" for i in range(1, 11)]
    factor_full = pd.Series(np.arange(1, 11, dtype=float), index=symbols)
    forward_full = pd.Series(np.arange(1, 11, dtype=float) / 100.0, index=symbols)
    # 第二期：Q1(S01,S02) 与 Q5(S09,S10) 缺前瞻收益 → 端点层为空
    forward_thin = forward_full.copy()
    forward_thin.loc[["S01", "S02", "S09", "S10"]] = np.nan

    out = quantile_layer_backtest(
        {"2026-01-02": factor_full, "2026-01-09": factor_full},
        {"2026-01-02": forward_full, "2026-01-09": forward_thin},
    )

    assert out["ok"] is True
    thin = next(p for p in out["periods"] if p["date"] == "2026-01-09")
    assert thin["long_short"] is None
    assert thin["layers"][0]["sample_count"] == 0
    assert thin["layers"][-1]["sample_count"] == 0
    # 任何期间都不得出现非 Q1/Q5 的多空端点
    for period in out["periods"]:
        spread = period["long_short"]
        if spread is not None:
            assert (spread["short_layer"], spread["long_layer"]) == (1, 5)
    assert out["long_short"]["short_layer"] == 1
    assert out["long_short"]["long_layer"] == 5
    assert out["long_short"]["period_count"] == 1
    assert out["long_short"]["endpoint_missing_periods"] == 1
    assert out["long_short"]["mean_return"] == pytest.approx(0.08)
    json.dumps(out, allow_nan=False)


def test_endpoint_missing_periods_always_disclosed():
    """I-15：所有期间端点都缺失时，顶层仍披露缺口期数。"""
    symbols = [f"S{i:02d}" for i in range(1, 11)]
    factor = pd.Series(np.arange(1, 11, dtype=float), index=symbols)
    forward = pd.Series(np.arange(1, 11, dtype=float) / 100.0, index=symbols)
    forward.loc[["S01", "S02", "S09", "S10"]] = np.nan

    out = quantile_layer_backtest(factor, forward)

    assert out["long_short"] is None
    assert out["endpoint_missing_periods"] == 1
    json.dumps(out, allow_nan=False)


def test_configurable_group_count():
    factor = pd.Series(np.arange(12, dtype=float))
    forward = pd.Series(np.arange(12, dtype=float))

    out = quantile_layer_backtest(factor, forward, n_groups=3)

    assert out["ok"] is True
    assert len(out["layers"]) == 3
    assert sum(layer["sample_count"] for layer in out["layers"]) == 12
    assert out["long_short"]["mean_return"] == pytest.approx(
        forward.iloc[8:].mean() - forward.iloc[:4].mean()
    )


def test_missing_values_are_dropped_and_indexes_align_by_symbol():
    factor = pd.Series(
        [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, np.nan, 100],
        index=[f"S{i}" for i in range(12)],
    )
    forward = pd.Series(
        [0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07, 0.08, 0.09, 0.10, 0.11, np.nan],
        index=factor.index,
    )
    # 打乱收益顺序，验证不是按位置硬拼接。
    forward = forward.iloc[::-1]

    out = quantile_layer_backtest(factor, forward, n_groups=5)

    assert out["ok"] is True
    assert out["sample_count"] == 10
    assert out["factor_sample_count"] == 11
    assert sum(out["sample_sizes"].values()) == 10
    assert out["layers"][0]["sample_count"] == 3
    assert out["layers"][0]["mean_return"] == pytest.approx(0.02)
    assert out["layers"][-1]["sample_count"] == 1
    assert out["layers"][-1]["mean_return"] == pytest.approx(0.10)
    json.dumps(out, allow_nan=False)


def test_non_finite_values_are_treated_as_missing():
    factor = pd.Series([1.0, 2.0, np.inf, 4.0, 5.0, 6.0])
    forward = pd.Series([0.1, 0.2, 0.3, np.nan, 0.5, 0.6])

    out = quantile_layer_backtest(factor, forward, n_groups=2)

    assert out["ok"] is True
    assert out["sample_count"] == 4


def test_constant_factor_returns_explicit_failure():
    factor = pd.Series([3.0] * 10)
    forward = pd.Series(np.linspace(-0.1, 0.1, 10))

    out = quantile_layer_backtest(factor, forward)

    assert out["ok"] is False
    assert "常数" in out["reason"]
    assert out["sample_count"] == 10
    assert out["long_short"] is None
    assert out["long_short_return"] is None
    json.dumps(out, allow_nan=False)


def test_duplicate_factor_values_are_not_randomly_split_between_layers():
    factor = pd.Series([0.0] * 8 + [1.0] * 2)
    forward = pd.Series(np.arange(10, dtype=float) / 100)

    out = quantile_layer_backtest(factor, forward, n_groups=5)

    assert out["ok"] is True
    assert out["sample_sizes"]["Q1"] == 8
    assert out["sample_sizes"]["Q2"] == 0
    assert out["sample_sizes"]["Q5"] == 2
    assert sum(out["sample_sizes"].values()) == 10
    assert out["long_short"]["short_layer"] == 1
    assert out["long_short"]["long_layer"] == 5


def test_fewer_samples_than_groups_fails_closed():
    out = quantile_layer_backtest(pd.Series([1.0, 2.0, 3.0]), pd.Series([0.1, 0.2, 0.3]))

    assert out["ok"] is False
    assert out["sample_count"] == 3
    assert "少于" in out["reason"]
    assert out["long_short"] is None
    json.dumps(out, allow_nan=False)


def test_fewer_paired_returns_than_groups_fails_closed():
    factor = pd.Series(np.arange(10, dtype=float))
    forward = pd.Series([0.1, 0.2, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan])

    out = quantile_layer_backtest(factor, forward, n_groups=5)

    assert out["ok"] is False
    assert out["factor_sample_count"] == 10
    assert out["sample_count"] == 2
    assert "配对" in out["reason"]


def test_empty_layer_inputs_do_not_raise():
    empty_series = quantile_layer_backtest(pd.Series(dtype=float), pd.Series(dtype=float))
    empty_dict = quantile_layer_backtest({}, {})

    for out in (empty_series, empty_dict):
        assert out["ok"] is False
        assert out["sample_count"] == 0
        assert out["periods"] == []
        assert out["long_short"] is None
        json.dumps(out, allow_nan=False)


def test_multi_period_equal_weight_aggregation_and_skipped_period():
    factor = {
        "t1": pd.Series([1.0, 2.0, 3.0, 4.0]),
        "t2": pd.Series([1.0, 2.0, 3.0, 4.0]),
        "t3": pd.Series([1.0]),
    }
    forward = {
        "t1": pd.Series([0.0, 0.0, 0.1, 0.1]),
        "t2": pd.Series([0.2, 0.2, 0.4, 0.4]),
        "t3": pd.Series([0.1]),
    }

    out = quantile_layer_backtest(factor, forward, n_groups=2)

    assert out["ok"] is True
    assert out["period_count"] == 2
    assert out["sample_count"] == 9
    assert out["used_sample_count"] == 8
    assert len(out["periods"]) == 2
    assert out["skipped_periods"][0]["date"] == "t3"
    assert [layer["sample_count"] for layer in out["layers"]] == [4, 4]
    assert [layer["mean_return"] for layer in out["layers"]] == pytest.approx([0.1, 0.25])
    assert out["long_short"]["mean_return"] == pytest.approx(0.15)
    assert out["long_short"]["win_rate"] == 1.0
    json.dumps(out, allow_nan=False)


def test_forward_returns_cannot_change_group_membership_counts():
    factor = pd.Series(np.arange(10, dtype=float))
    first = quantile_layer_backtest(factor, pd.Series(np.zeros(10)), n_groups=5)
    second = quantile_layer_backtest(factor, pd.Series(np.arange(100, 110)), n_groups=5)

    assert first["sample_sizes"] == second["sample_sizes"]
    assert [p["layers"] for p in first["periods"]][0][0]["sample_count"] == 2


def test_missing_forward_return_does_not_shift_factor_quantile_boundaries():
    factor = pd.Series(np.arange(1, 11, dtype=float), index=list("abcdefghij"))
    forward = pd.Series(np.arange(0.01, 0.11, 0.01), index=factor.index)
    forward.loc["j"] = np.nan

    out = quantile_layer_backtest(factor, forward, n_groups=5)

    assert [layer["factor_sample_count"] for layer in out["layers"]] == [2] * 5
    assert [layer["sample_count"] for layer in out["layers"]] == [2, 2, 2, 2, 1]


def test_duplicate_indexes_are_skipped_without_alignment_error():
    factor = pd.Series([1.0, 2.0, 3.0, 4.0], index=["a", "a", "b", "c"])
    forward = pd.Series([0.1, 0.2, 0.3, 0.4], index=factor.index)

    out = quantile_layer_backtest(factor, forward, n_groups=2)

    assert out["ok"] is False
    assert "重复索引" in out["reason"]
    assert out["periods"] == []
    json.dumps(out, allow_nan=False)


def test_period_mapping_accepts_list_values():
    factors = {"t1": [1.0, 2.0, 3.0, 4.0], "t2": [4.0, 3.0, 2.0, 1.0]}
    forward = {
        "t1": [0.0, 0.0, 0.1, 0.1],
        "t2": [0.1, 0.1, 0.2, 0.2],
    }

    out = quantile_layer_backtest(factors, forward, n_groups=2)

    assert out["ok"] is True
    assert out["period_count"] == 2
    assert out["sample_count"] == 8


def test_date_wide_dataframes_run_as_multiple_periods():
    factors = pd.DataFrame(
        [[1.0, 2.0, 3.0, 4.0], [4.0, 3.0, 2.0, 1.0]],
        index=["t1", "t2"],
        columns=list("abcd"),
    )
    forward = pd.DataFrame(
        [[0.0, 0.0, 0.1, 0.1], [0.2, 0.2, 0.1, 0.1]],
        index=["t1", "t2"],
        columns=list("abcd"),
    )

    out = quantile_layer_backtest(factors, forward, n_groups=2)

    assert out["ok"] is True
    assert out["period_count"] == 2
    assert [layer["mean_return"] for layer in out["layers"]] == pytest.approx([0.05, 0.15])


@pytest.mark.parametrize("n_groups", [0, 1, -2])
def test_invalid_group_count_raises(n_groups):
    with pytest.raises(ValueError):
        quantile_layer_backtest(pd.Series([1.0, 2.0]), pd.Series([0.0, 0.1]), n_groups)


def _correlation_frame() -> pd.DataFrame:
    strong = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    return pd.DataFrame(
        {
            "strong": strong,
            "weak": strong * 2 + 1,
            "independent": pd.Series([6.0, 1.0, 5.0, 2.0, 4.0, 3.0]),
        }
    )


def test_dedup_prefers_ic_strength_and_records_reasons_and_matrix():
    factors = _correlation_frame()
    ic_stats = {
        "strong": {"ic_mean": 0.12, "ic_ir": 0.8},
        "weak": {"ic_mean": 0.04, "ic_ir": 0.2},
        "independent": {"ic_mean": 0.01, "ic_ir": 0.1},
    }

    out = deduplicate_factors(factors, ic_stats, threshold=0.8)

    assert out["ok"] is True
    assert out["kept"] == ["strong", "independent"]
    assert out["removed"] == ["weak"]
    assert out["decisions"][0]["factor"] == "strong"
    assert out["decisions"][0]["action"] == "kept"
    assert out["decisions"][1]["factor"] == "weak"
    assert out["decisions"][1]["correlated_with"] == "strong"
    assert out["decisions"][1]["abs_correlation"] == pytest.approx(1.0)
    assert "strong" in out["reasons"]["weak"]
    assert "保留" in out["reasons"]["strong"]
    assert out["correlation_matrix"]["strong"]["weak"] == pytest.approx(1.0)
    assert set(out["correlation_matrix"]) == {"strong", "weak", "independent"}
    json.dumps(out, allow_nan=False)


def test_dedup_uses_stability_as_tie_breaker():
    factors = pd.DataFrame({"a": np.arange(6.0), "b": np.arange(6.0) + 3})
    ic_stats = {
        "a": {"ic_mean": 0.1, "ic_ir": 0.4},
        "b": {"ic_mean": 0.1, "ic_ir": 0.9},
    }

    out = deduplicate_factors(factors, ic_stats)

    assert out["kept"] == ["b"]
    assert out["removed"] == ["a"]
    assert out["decisions"][0]["priority"]["ic_ir"] == 0.9


def test_dedup_negative_perfect_correlation_is_removed():
    base = np.arange(8.0)
    factors = pd.DataFrame({"a": base, "negative": -base})
    ic_stats = {"a": {"ic_mean": 0.1}, "negative": {"ic_mean": 0.05}}

    out = deduplicate_factors(factors, ic_stats, threshold=0.8)

    assert out["removed"] == ["negative"]
    assert out["decisions"][1]["correlation"] == pytest.approx(-1.0)
    assert out["decisions"][1]["abs_correlation"] == pytest.approx(1.0)


def test_dedup_threshold_is_configurable_and_boundary_is_inclusive():
    corr = pd.DataFrame([[1.0, 0.6], [0.6, 1.0]], index=["a", "b"], columns=["a", "b"])
    ic_stats = {"a": {"ic_mean": 0.1}, "b": {"ic_mean": 0.05}}

    keep = deduplicate_factors(None, ic_stats, threshold=0.7, correlation_matrix=corr)
    remove = deduplicate_factors(None, ic_stats, threshold=0.6, correlation_matrix=corr)

    assert keep["kept"] == ["a", "b"]
    assert remove["kept"] == ["a"]
    assert remove["removed"] == ["b"]


def test_dedup_constant_factor_has_undefined_correlation_but_is_json_safe():
    factors = pd.DataFrame(
        {
            "constant": [2.0, 2.0, 2.0, 2.0],
            "varying": [1.0, 2.0, 3.0, 4.0],
        }
    )

    out = deduplicate_factors(factors, threshold=0.8)

    assert out["ok"] is True
    assert set(out["kept"]) == {"constant", "varying"}
    assert out["correlation_matrix"]["constant"]["varying"] is None
    assert out["correlation_matrix"]["constant"]["constant"] == 1.0
    json.dumps(out, allow_nan=False)


def test_dedup_single_and_empty_input():
    single = deduplicate_factors(pd.DataFrame({"only": [1.0, 2.0, 3.0]}))
    empty = deduplicate_factors(pd.DataFrame())

    assert single["kept"] == ["only"]
    assert single["removed"] == []
    assert single["correlation_matrix"]["only"]["only"] == 1.0
    assert empty["ok"] is False
    assert empty["kept"] == [] and empty["removed"] == []
    assert empty["correlation_matrix"] == {}
    json.dumps(empty, allow_nan=False)


def test_dedup_accepts_existing_factor_ic_table_payload_and_derives_priority():
    payload = {
        "ic_table": {
            "a": {"ic_mean": 0.10, "ic_ir": 0.5},
            "b": {"ic_mean": 0.02, "ic_ir": 0.1},
            "c": {"ic_mean": 0.03, "ic_ir": 0.2},
        },
        "ic_series": {
            "a": [0.10, 0.12, 0.11, 0.13],
            "b": [0.20, 0.24, 0.22, 0.26],
            "c": [0.01, -0.02, 0.03, 0.0],
        },
    }

    out = deduplicate_factors(payload, threshold=0.9)

    assert out["kept"] == ["a", "c"]
    assert out["removed"] == ["b"]
    assert out["correlation_matrix"]["a"]["b"] == pytest.approx(1.0)


@pytest.mark.parametrize("threshold", [-0.1, 1.1])
def test_dedup_invalid_threshold_raises(threshold):
    with pytest.raises(ValueError):
        deduplicate_factors(pd.DataFrame({"a": [1.0, 2.0]}), threshold=threshold)


def test_dedup_uses_matrix_embedded_in_ic_table_payload():
    payload = {
        "ic_table": {"a": {"ic_mean": 0.1}, "b": {"ic_mean": 0.05}},
        "correlation_matrix": {"a": {"a": 1.0, "b": 0.95}, "b": {"a": 0.95, "b": 1.0}},
    }

    out = deduplicate_factors(payload)

    assert out["kept"] == ["a"]
    assert out["removed"] == ["b"]
    assert out["correlation_basis"] == "provided_matrix"


def test_dedup_normalises_numeric_factor_names():
    factors = pd.DataFrame({0: [1.0, 2.0, 3.0, 4.0], 1: [2.0, 4.0, 6.0, 8.0]})
    ic_stats = {0: {"ic_mean": 0.05}, 1: {"ic_mean": 0.1}}

    out = deduplicate_factors(factors, ic_stats, threshold=0.9)

    assert out["kept"] == ["1"]
    assert out["removed"] == ["0"]
    assert out["priority"]["1"]["ic_mean"] == 0.1
    assert out["correlation_matrix"]["0"]["1"] == pytest.approx(1.0)


def test_dedup_rejects_colliding_normalised_ic_names():
    with pytest.raises(ValueError, match="重复"):
        deduplicate_factors(None, {0: {"ic_mean": 0.1}, "0": {"ic_mean": 0.05}})


def test_dedup_sorts_by_unrounded_ic_strength():
    factors = pd.DataFrame({"weak_first": [1.0, 2.0, 3.0], "strong_second": [2.0, 4.0, 6.0]})
    ic_stats = {
        "weak_first": {"ic_mean": 0.1},
        "strong_second": {"ic_mean": 0.1000001},
    }

    out = deduplicate_factors(factors, ic_stats, threshold=0.9)

    assert out["kept"] == ["strong_second"]
    assert out["removed"] == ["weak_first"]


def test_dedup_without_ic_stats_keeps_input_order_as_tie_breaker():
    factors = pd.DataFrame({"first": [1.0, 2.0, 3.0], "second": [2.0, 4.0, 6.0]})

    out = deduplicate_factors(factors, threshold=0.9)

    assert out["kept"] == ["first"]
    assert out["decisions"][0]["priority"]["ic_mean"] is None
