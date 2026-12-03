"""T18：养老/教育/购房目标规划与固定种子蒙特卡洛测试。"""

from __future__ import annotations

import json
import math
import warnings

import numpy as np
import pytest

from backend.quant.goal_planner import GOAL_LABELS, plan_goal


def _plan(**overrides):
    params = {
        "goal_type": "retirement",
        "target_amount": 500_000,
        "years": 10,
        "initial_principal": 10_000,
        "periodic_contribution": 2_000,
        "contribution_frequency": "monthly",
        "risk_level": "R3",
        "n_simulations": 300,
        "seed": 7,
    }
    params.update(overrides)
    return plan_goal(**params)


@pytest.mark.parametrize("goal_type", ["retirement", "education", "home_purchase"])
def test_three_goal_types_return_complete_contract(goal_type):
    result = _plan(goal_type=goal_type)

    assert result["goal_type"] == goal_type
    assert result["goal_label"] == GOAL_LABELS[goal_type]
    assert 0.0 <= result["success_probability"] <= 1.0
    assert result["cumulative_contributions"] == pytest.approx(250_000)
    assert result["total_contributions"] == result["cumulative_contributions"]
    assert result["contributions"]["total"] == result["cumulative_contributions"]
    assert result["contribution_count"] == 120
    assert result["percentiles"]["p10"] <= result["percentiles"]["p50"]
    assert result["percentiles"]["p50"] <= result["percentiles"]["p90"]
    assert result["p10"] == result["percentiles"]["p10"]
    assert result["p50"] == result["percentiles"]["p50"]
    assert result["p90"] == result["percentiles"]["p90"]
    assert result["assumptions"]["seed"] == 7
    assert result["assumptions"]["contribution_frequency"] == "monthly"
    assert "教学模拟非收益承诺" in result["disclaimer"]


def test_monthly_and_annual_contributions_are_explicit():
    monthly = _plan(
        years=2,
        initial_principal=1_000,
        periodic_contribution=100,
        contribution_frequency="monthly",
        target_amount=3_000,
        expected_return=0.0,
        volatility=0.0,
    )
    annual = _plan(
        years=2,
        initial_principal=1_000,
        periodic_contribution=1_200,
        contribution_frequency="annual",
        target_amount=3_000,
        expected_return=0.0,
        volatility=0.0,
    )

    assert monthly["contribution_count"] == 24
    assert annual["contribution_count"] == 2
    assert monthly["cumulative_contributions"] == pytest.approx(3_400)
    assert annual["cumulative_contributions"] == pytest.approx(3_400)
    assert monthly["p50"] == pytest.approx(3_400)
    assert annual["p50"] == pytest.approx(3_400)
    assert monthly["success_probability"] == 1.0
    assert annual["success_probability"] == 1.0
    assert monthly["advice"] and monthly["suggestions"]


def test_zero_volatility_compounds_initial_principal():
    result = _plan(
        years=2,
        initial_principal=1_000,
        periodic_contribution=0,
        expected_return=0.10,
        volatility=0.0,
    )
    assert result["p50"] == pytest.approx(1_210, rel=1e-10)
    assert result["success_probability"] in {0.0, 1.0}


def test_same_seed_exactly_reproduces_and_does_not_use_global_rng():
    np.random.seed(99)
    expected_global = np.random.random(3)
    np.random.seed(99)

    first = _plan(seed=123)
    other_seed = _plan(seed=124)
    repeated = _plan(seed=123)

    assert first == repeated
    assert first["p50"] != other_seed["p50"]
    np.testing.assert_array_equal(np.random.random(3), expected_global)


def test_risk_preference_alias_and_conflict():
    assert _plan(risk_preference="平衡")["assumptions"]["risk_level"] == "R3"
    with pytest.raises(ValueError, match="不能指定不同风险等级"):
        _plan(risk_level="R2", risk_preference="R5")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("goal_type", "travel"),
        ("target_amount", 0),
        ("target_amount", float("nan")),
        ("years", 0),
        ("years", -3),
        ("years", 1.5),
        ("initial_principal", -1),
        ("periodic_contribution", -100),
        ("contribution_frequency", "weekly"),
        ("expected_return", -1.0),
        ("expected_return", float("inf")),
        ("volatility", -0.1),
        ("volatility", 1e308),
        ("n_simulations", 0),
        ("seed", -1),
    ],
)
def test_invalid_inputs_raise_readable_value_error(field, value):
    with pytest.raises(ValueError) as exc_info:
        _plan(**{field: value})
    assert str(exc_info.value).strip()
    assert field in str(exc_info.value) or "年限" in str(exc_info.value)


def test_all_zero_assets_are_finite_and_json_serializable_without_warning():
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        result = _plan(
            initial_principal=0,
            periodic_contribution=0,
            expected_return=0.05,
            n_simulations=20,
        )

    assert result["p10"] == result["p50"] == result["p90"] == 0.0
    assert result["success_probability"] == 0.0
    payload = json.dumps(result, ensure_ascii=False, allow_nan=False)
    assert '"教学模拟非收益承诺' in payload


def test_zero_cash_flow_and_extreme_horizon_returns_do_not_crash():
    for expected_return in (-0.999, 10.0):
        result = _plan(
            years=100,
            initial_principal=1_000,
            periodic_contribution=0,
            expected_return=expected_return,
            volatility=0.4,
            n_simulations=64,
            seed=11,
        )
        values = [result["p10"], result["p50"], result["p90"]]
        assert all(math.isfinite(v) and v >= 0 for v in values)
        assert values == sorted(values)
        assert math.isfinite(result["success_probability"])
        assert result["cumulative_contributions"] == 1_000
