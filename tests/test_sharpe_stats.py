"""S2 §7 PSR / DSR 与解析公式独立对拍测试。"""

from __future__ import annotations

import math
from statistics import NormalDist

import pytest

from backend.quant.sharpe_stats import (
    EULER_MASCHERONI,
    annual_to_periodic_sr,
    deflated_sharpe,
    expected_max_sharpe,
    periodic_to_annual_sr,
    probabilistic_sharpe,
    sr_from_returns,
)

_N = NormalDist()


def _analytic_psr(sr, n, skew, kurt, bench):
    se = math.sqrt((1 - skew * sr + (kurt - 1) / 4 * sr ** 2) / (n - 1))
    return _N.cdf((sr - bench) / se)


def test_psr_matches_independent_analytic_formula():
    for sr, n, sk, ku, b in [
        (0.05, 252, 0.0, 3.0, 0.0), (0.12, 504, -0.4, 4.5, 0.03),
        (-0.03, 126, 0.2, 2.8, 0.0), (0.2, 1000, -1.0, 6.0, 0.05),
    ]:
        got = probabilistic_sharpe(sr, n, sk, ku, sr_benchmark=b)
        want = _analytic_psr(sr, n, sk, ku, b)
        assert got == pytest.approx(want, rel=1e-12, abs=1e-12)
        assert 0.0 <= got <= 1.0


def test_psr_monotonic_in_sr_and_negative_skew_fat_tails_penalty():
    assert probabilistic_sharpe(0.0, 252, 0, 3) == pytest.approx(0.5)
    assert probabilistic_sharpe(0.1, 252) > probabilistic_sharpe(0.05, 252)
    # 负偏度降低同样的正 SR 的显著性（标准误更大）
    assert probabilistic_sharpe(0.1, 252, skew=-0.8, kurt=5.0) < probabilistic_sharpe(0.1, 252, 0.0, 3.0)


def test_expected_max_sharpe_matches_bailey_formula_and_n_trials_one():
    for trials in (2, 5, 20, 100):
        v = 0.01
        sd = math.sqrt(v)
        want = sd * ((1 - EULER_MASCHERONI) * _N.inv_cdf(1 - 1 / trials)
                     + EULER_MASCHERONI * _N.inv_cdf(1 - 1 / (trials * math.e)))
        assert expected_max_sharpe(trials, sr_variance=v) == pytest.approx(want, rel=1e-12)
    assert expected_max_sharpe(1, sr_variance=0.05) == 0.0


def test_dsr_equals_psr_at_deflated_benchmark_and_penalizes_more_trials():
    sr, n, sk, ku = 0.06, 252, -0.2, 3.5
    v = 0.0025
    for trials in (2, 10, 50):
        sr_star = expected_max_sharpe(trials, sr_variance=v)
        want_dsr = probabilistic_sharpe(sr, n, sk, ku, sr_benchmark=sr_star)
        got = deflated_sharpe(sr, n, trials, sk, ku, sr_variance=v)
        assert got == pytest.approx(want_dsr, rel=1e-12)
    # 试的次数越多，期望最大噪声越高，DSR 单调下降（多重试验去泡沫）
    dsrs = [deflated_sharpe(sr, n, t, sk, ku, sr_variance=v) for t in (1, 5, 20, 100)]
    assert dsrs[0] == pytest.approx(probabilistic_sharpe(sr, n, sk, ku))
    assert dsrs[0] > dsrs[1] > dsrs[2] > dsrs[3]


def test_dsr_default_sampling_variance_reproducible():
    a = deflated_sharpe(0.05, 252, 10, 0.0, 3.0)
    b = deflated_sharpe(0.05, 252, 10, 0.0, 3.0)
    assert a == b and 0.0 <= a <= 1.0


@pytest.mark.parametrize(("kwargs"), [
    {"n": 1}, {"n": 1.5},
])
def test_invalid_n_rejected(kwargs):
    with pytest.raises(ValueError):
        probabilistic_sharpe(0.05, kwargs["n"])


def test_invalid_trials_and_nonfinite_rejected():
    for bad in (0, -1, 2.5):
        with pytest.raises(ValueError):
            deflated_sharpe(0.05, 100, bad)
    with pytest.raises(ValueError):
        probabilistic_sharpe(float("nan"), 100)
    with pytest.raises(ValueError):
        expected_max_sharpe(5, sr_variance=-0.01)


def test_sr_annualization_and_return_convention():
    sr_p = annual_to_periodic_sr(0.5, 244)
    assert sr_p == pytest.approx(0.5 / math.sqrt(244))
    assert periodic_to_annual_sr(sr_p, 244) == pytest.approx(0.5, rel=1e-12)
    rets = [0.01] * 50 + [-0.005] * 50
    assert sr_from_returns(rets) > 0
    assert sr_from_returns(rets, 244) == pytest.approx(sr_from_returns(rets) * math.sqrt(244))
