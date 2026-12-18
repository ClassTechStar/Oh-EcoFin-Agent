"""S1-T10：deduplicate_factors 拆分后的金样对比（结果与拆分前逐字段一致）。"""

from __future__ import annotations

import pandas as pd

from backend.quant.factor_layers import deduplicate_factors


def _fixture() -> tuple[pd.DataFrame, dict]:
    index = [f"s{i}" for i in range(8)]
    base = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
    factors = pd.DataFrame({
        "value": base,
        "quality": [value * 2 for value in base],
        "momentum": [1 - value for value in base],
        "lowvol": [0.8, 0.1, 0.6, 0.3, 0.9, 0.2, 0.7, 0.4],
        "size": [0.3, 0.9, 0.1, 0.8, 0.2, 0.7, 0.4, 0.6],
    }, index=index)
    ic_stats = {
        "value": {"ic_mean": 0.08, "ic_ir": 1.2},
        "quality": {"ic_mean": 0.06, "ic_ir": 0.9, "t_stat": 3.1},
        "momentum": {"ic_mean": -0.07, "ic_ir": 1.0},
        "lowvol": {"ic_mean": 0.04, "ic_ir": 0.5},
        "size": {"ic_mean": 0.03, "ic_ir": 0.4},
    }
    return factors, ic_stats


def test_dedupe_golden_matches_pre_split_result():
    factors, ic_stats = _fixture()
    out = deduplicate_factors(factors, ic_stats, threshold=0.8, method="pearson")
    assert out["kept"] == ["value", "lowvol"]
    assert out["removed"] == ["momentum", "quality", "size"]
    assert out["correlation_basis"] == "factor_values"
    assert out["reasons"] == {
        "value": "保留：IC 优先级最高或同优先级中最先出现",
        "quality": "剔除：与已保留因子 value 的相关系数 1.000000，"
                   "|corr|=1.000000 >= 0.80；按 |IC 均值|、|IC IR| 优先保留更强/更稳定者",
        "momentum": "剔除：与已保留因子 value 的相关系数 -1.000000，"
                    "|corr|=1.000000 >= 0.80；按 |IC 均值|、|IC IR| 优先保留更强/更稳定者",
        "lowvol": "保留：与已保留因子 value 的最高 |corr|=0.039841 < 0.80",
        "size": "剔除：与已保留因子 lowvol 的相关系数 -0.883333，"
                "|corr|=0.883333 >= 0.80；按 |IC 均值|、|IC IR| 优先保留更强/更稳定者",
    }
    assert out["correlation_matrix"]["size"]["lowvol"] == -0.883333
    assert out["correlation_matrix"]["quality"]["momentum"] == -1.0
    assert [d["factor"] for d in out["decisions"]] == [
        "value", "momentum", "quality", "lowvol", "size"]
    assert [d["action"] for d in out["decisions"]] == [
        "kept", "removed", "removed", "kept", "removed"]
    assert out["priority"]["value"] == {
        "ic_mean": 0.08, "ic_ir": 1.2, "t_stat": None,
        "strength": 0.08, "stability": 1.2,
    }
