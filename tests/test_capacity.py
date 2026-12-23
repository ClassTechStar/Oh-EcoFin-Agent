"""S1 §6.1 容量护栏纯函数与意愿/容量分离金样（≥12 金样，边界与反例齐备）。"""

from __future__ import annotations

import math

import pytest

from backend.quant.capacity import (
    BAND_LABELS,
    CAPACITY_FIELDS,
    GUIDANCE,
    adjust_for_capacity,
    assess_capacity,
    band_for_score,
    capacity_score,
    emergency_months_from,
    emergency_months_from_choice,
)
from backend.tools.advisor import (
    WILLINGNESS_QUESTIONS,
    score_willingness_answers,
)

# ---------- ≥16 组容量分/分带金样 ----------

@pytest.mark.parametrize(("months", "surplus", "invest", "expected_score", "expected_band"), [
    (0, 0, 0, 0.0, "Limited"),                               # 1 全零容量
    (6, 0, 0, 45.0, "Resilient"),                            # 2 6 月应急封顶 45 分恰好非 Limited
    (3, 0, 0, 22.5, "Limited"),                              # 3 3 月应急线性
    (6, 0.5, 0, 80.0, "Strong"),                             # 4 应急+盈余满分 80
    (0, 0.5, 0.25, 55.0, "Resilient"),                       # 5 盈余+投入满分 55
    (6, 0.5, 0.25, 100.0, "Strong"),                         # 6 理论满分 100
    (12, 0.9, 1.0, 100.0, "Strong"),                         # 7 超上限参数全部封顶 100
    (emergency_months_from(5, 29), 0.0, 0.0, 44.75, "Resilient"),  # 8 5 月 29 天=44.75 跨 40 切点
    (5.5, 0.5, 0.0, 76.25, "Strong"),                        # 9 5.5 月+盈余满 41.25+35=76.25
    (0, 0.11428571428571428, 0, 8.0, "Limited"),              # 10 非整数盈余比例
    (5.3, 0, 0.0, 39.75, "Limited"),                         # 11 合计 39.75 在 40 边界前
    (5.4, 0, 0.0, 40.5, "Resilient"),                        # 12 合计 40.5 进 Resilient
    (3, 0.25, 0, 40.0, "Resilient"),                         # 13 22.5+17.5=40 恰好等于切点（<40 才 Limited）
])
def test_capacity_score_golden_examples(months, surplus, invest, expected_score, expected_band):
    score = capacity_score(months, surplus, invest)
    assert score == pytest.approx(expected_score, abs=1e-4)
    assert band_for_score(score) == expected_band


@pytest.mark.parametrize(("score", "band"), [
    (0, "Limited"), (39.999, "Limited"), (40, "Resilient"), (40.001, "Resilient"),
    (69.999, "Resilient"), (70, "Strong"), (100, "Strong"),
])
def test_band_boundaries_exact(score, band):
    assert band_for_score(score) == band
    assert BAND_LABELS[band] and GUIDANCE[band]


# ---------- 金额输入、零支出、零收入拒绝与 unknown ----------


def test_five_months_vs_five_months_29_days_cross_band():
    five_only = assess_capacity(emergency_months=5, surplus_rate=0, investment_ratio=0)
    five_29d = assess_capacity(emergency_months=emergency_months_from(5, 29),
                               surplus_rate=0, investment_ratio=0)
    assert five_only["score"] == 37.5 and five_only["capacity_band"] == "Limited"
    assert five_29d["score"] == 44.75 and five_29d["capacity_band"] == "Resilient"
    # 跨 40 分带后：激进意愿的封顶目标从“保守”放宽为“平衡”；“平衡”意愿则从被改写变为不改写
    assert adjust_for_capacity("激进", five_only)["adjusted_willingness"] == "保守"
    assert adjust_for_capacity("激进", five_29d)["adjusted_willingness"] == "平衡"
    assert adjust_for_capacity("平衡", five_only)["rewritten"] is True
    assert adjust_for_capacity("平衡", five_29d)["rewritten"] is False


def test_zero_expense_gives_full_surplus_component():
    out = assess_capacity(emergency_months=3, monthly_income=10000, monthly_expense=0,
                          planned_investment=1000)
    # 应急 22.5 + 盈余满 35 + 投入比 10% (10/25*20=8) = 65.5 Resilient
    assert out["status"] == "ok" and out["score"] == 65.5
    assert out["components"]["surplus"] == 35.0
    assert out["capacity_band"] == "Resilient"


def test_zero_income_and_negative_inputs_rejected():
    with pytest.raises(ValueError, match="大于 0"):
        assess_capacity(emergency_months=6, monthly_income=0, monthly_expense=1000,
                        planned_investment=0)
    with pytest.raises(ValueError):
        assess_capacity(emergency_months=-1, monthly_income=10000, monthly_expense=1000,
                        planned_investment=0)
    with pytest.raises(ValueError):
        capacity_score(6, -math.inf, 0.1)
    with pytest.raises(ValueError):
        capacity_score(6, math.nan, 0.1)


def test_missing_financial_inputs_return_unknown_without_capping():
    out = assess_capacity(emergency_months=6, monthly_income=10000)  # 缺支出与计划投入
    assert out["status"] == "unknown" and out["score"] is None
    assert out["capacity_band"] == "unknown" and out["cap_enabled"] is False
    assert set(out["missing_inputs"]) == {"monthly_expense", "planned_investment"}
    adj = adjust_for_capacity("激进", out)
    assert adj["rewritten"] is False and adj["unassessed"] is True
    assert adj["adjusted_willingness"] == "激进" and "未评估" in adj["reason"]


# ---------- 意愿-容量封顶前后对比金样 ----------


@pytest.mark.parametrize(("willingness", "band", "target", "rewritten"), [
    ("激进", "Limited", "保守", True),
    ("平衡", "Limited", "保守", True),
    ("稳健", "Limited", "保守", True),
    ("保守", "Limited", "保守", False),       # Limited 且本身保守不改写
    ("激进", "Resilient", "平衡", True),      # Resilient + 激进 → 平衡
    ("R5", "Resilient", "平衡", True),
    ("进取", "Resilient", "平衡", True),
    ("平衡", "Resilient", "平衡", False),
    ("激进", "Strong", "激进", False),        # Strong 不封顶激进
    ("保守", "Strong", "保守", False),
])
def test_adjust_for_capacity_before_after(willingness, band, target, rewritten):
    before_score = {"Limited": 20, "Resilient": 55, "Strong": 85}[band]
    result = adjust_for_capacity(willingness, {"capacity_band": band, "score": before_score})
    assert result["adjusted_willingness"] == target
    assert result["rewritten"] is rewritten and result["guardrail_applied"] is rewritten
    assert result["reason"] and result["capacity_band"] == band


def test_capacity_unknown_is_never_treated_as_strong():
    for willingness in ("保守", "平衡", "激进"):
        out = adjust_for_capacity(willingness, "unknown")
        assert out["rewritten"] is False and out["unassessed"] is True
        assert out["adjusted_willingness"] == willingness


def test_emergency_removed_from_new_willingness_but_legacy_kept():
    assert len(WILLINGNESS_QUESTIONS) == 5
    for q in WILLINGNESS_QUESTIONS:
        assert "应急" not in q["question"] and "应急" not in q["dimension"]
    low = [{"qid": q["qid"], "choice": q["options"][0]["text"]} for q in WILLINGNESS_QUESTIONS]
    high = [{"qid": q["qid"], "choice": q["options"][-1]["text"]} for q in WILLINGNESS_QUESTIONS]
    assert score_willingness_answers(low) == 5
    assert score_willingness_answers(high) == 25
    # 把旧应急题 q5 混进新意愿答案必须拒绝（应急不再计入意愿分）
    bad = [dict(a) for a in high[:-1]] + [{"qid": "q5", "choice": "6-12 个月"}]
    with pytest.raises(ValueError, match="意愿题"):
        score_willingness_answers(bad)
    with pytest.raises(ValueError, match="重复"):
        score_willingness_answers(high[:-1] + [high[0]])
    assert emergency_months_from_choice("6-12 个月") == 6.0
    assert len(CAPACITY_FIELDS) == 4
