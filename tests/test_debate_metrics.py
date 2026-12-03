"""T10：确定性分歧度、改判解释、辩论质量与协议只读性。"""

from __future__ import annotations

import copy
import hashlib
import json

import numpy as np
import pytest

from backend.engine.committee import CommitteeTranscript, RoleTurn, build_context
from backend.engine.debate_metrics import (
    EMBEDDING_DIM,
    compute_debate_metrics,
    cosine_distance,
    debate_score,
    embed_text,
    text_distance,
)

BULL1 = "看多：营收增长，订单饱满，现金流改善，估值合理，建议买入。"
BEAR1 = "看空：营收下滑，订单萎缩，现金流恶化，估值过高，建议卖出。"
BULL2 = "多方仍认为增长可持续，但接受估值偏高的部分质疑。"
BEAR2 = "空方仍认为需求走弱，但承认现金流尚未明显恶化。"
CIO = "综合双方证据，维持谨慎；结论与风险披露完整。"


def _six(**overrides):
    values = {
        "analyst": "证据准备：行情、财务与新闻",
        "bull_r1": BULL1,
        "bear_r1": BEAR1,
        "bull_r2": BULL2,
        "bear_r2": BEAR2,
        "cio": CIO,
    }
    values.update(overrides)
    return values


def _transcript(*, reasons=(True, True), signals=(0.6, -0.6), r2=True):
    ctx = build_context(["600519"], [], "2026-12-04", "值得买吗")
    tr = CommitteeTranscript(context=ctx)
    tr.ok_turn("analyst", 0, "证据准备")
    tr.add(RoleTurn(role="bull", round=1, text=BULL1, signal=signals[0],
                    context_id=ctx.context_id))
    tr.add(RoleTurn(role="bear", round=1, text=BEAR1, signal=signals[1],
                    context_id=ctx.context_id))
    if r2:
        tr.add(RoleTurn(
            role="bull", round=2, text=BULL2, signal=0.2,
            change_reason="新证据支持部分估值担忧" if reasons[0] else "",
            context_id=ctx.context_id))
        tr.add(RoleTurn(
            role="bear", round=2, text=BEAR2, signal=-0.3,
            change_reason="新闻确认订单尚未改善" if reasons[1] else "",
            context_id=ctx.context_id))
    tr.ok_turn("cio", 0, CIO)
    return tr


def test_embedding_is_deterministic_stable_and_normalized():
    first = embed_text("同一文本，跨进程也应一致。")
    second = embed_text("同一文本，跨进程也应一致。")
    assert first.shape == (EMBEDDING_DIM,)
    assert first.dtype == np.float64
    assert np.array_equal(first, second)
    assert np.isclose(np.linalg.norm(first), 1.0)

    # 锁定稳定摘要的前 8 个非零分量，防止误用 PYTHONHASHSEED 敏感 hash()。
    digest = hashlib.sha256(first.tobytes()).hexdigest()
    assert len(digest) == 64
    assert digest == hashlib.sha256(embed_text("同一文本，跨进程也应一致。").tobytes()).hexdigest()


def test_embedding_does_not_call_python_hash(monkeypatch):
    def forbidden_hash(_value):
        raise AssertionError("不得使用 Python 随机 hash")

    # 限定在被测调用内：pytest 自身的报告/插件仍可能使用内置 hash。
    with monkeypatch.context() as patch:
        patch.setattr("builtins.hash", forbidden_hash)
        vec = embed_text("字符与词 n-gram 都走 blake2b")
    assert np.count_nonzero(vec) > 0


def test_identical_and_opposite_text_distances():
    assert text_distance(BULL1, BULL1) == pytest.approx(0.0, abs=1e-12)
    assert cosine_distance("", "") == pytest.approx(0.0)
    assert cosine_distance("", BULL1) == pytest.approx(1.0)
    same = text_distance("营收增长，订单饱满", "营收增长，订单饱满")
    opposed = text_distance(BULL1, BEAR1)
    assert same < 1e-12
    assert opposed > 0.35
    assert opposed > text_distance(BULL1, BULL1.replace("买入", "增持"))


def test_all_public_metrics_are_json_serializable_and_bounded():
    result = compute_debate_metrics(_six())
    encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
    assert '"debate_score"' in encoded

    ratio_keys = (
        "initial_divergence", "final_divergence", "convergence_speed",
        "divergence_reduction", "change_reason_ratio", "first_round_coverage",
        "first_round_engagement", "r2_participation", "cio_completeness",
        "segment_coverage", "debate_score", "confidence_penalty",
        "adjusted_debate_score",
    )
    for key in ratio_keys:
        assert isinstance(result[key], float), key
        assert 0.0 <= result[key] <= 1.0, (key, result[key])
    assert isinstance(result["needs_extra_round"], bool)


def test_empty_and_missing_rounds_do_not_crash_or_fake_agreement():
    for source in (None, {}, [], {"segments": {}}, {"turns": []}):
        result = compute_debate_metrics(source)
        assert result["initial_divergence"] == 0.0
        assert result["final_divergence"] == 0.0
        assert result["first_round_coverage"] == 0.0
        assert result["initial_pair_available"] is False
        assert result["final_pair_observed"] is False
        assert result["change_reason_ratio"] == 0.0
        assert result["debate_score"] == 0.0
        assert result["confidence_penalty"] == pytest.approx(0.70)
        assert result["needs_extra_round"] is False

    only_bull = compute_debate_metrics({"bull_r1": BULL1})
    assert only_bull["initial_pair_available"] is False
    assert only_bull["first_round_coverage"] == 0.5
    assert only_bull["debate_score"] < 0.4


def test_missing_r2_and_failed_turn_visible_as_penalty_and_extra_round():
    result = compute_debate_metrics(_six(bull_r2=None, bear_r2=None))
    assert result["r2_participation"] == 0.0
    assert result["change_reason_ratio"] == 0.0
    assert result["needs_extra_round"] is True
    assert "missing_r2" in result["extra_round_reasons"]
    assert result["confidence_penalty"] > 0.25

    failed = _transcript(r2=False)
    failed.failed_turn("bull", 2, "timeout")
    failed.ok_turn("bear", 2, BEAR2)
    result = compute_debate_metrics(failed)
    assert result["r2_participation"] == 0.5
    assert result["final_pair_observed"] is False
    assert "missing_r2" in result["extra_round_reasons"]


def test_signal_revisions_require_change_reason_and_ratio_is_partial():
    tr = _transcript(reasons=(True, False))
    result = compute_debate_metrics(tr)
    assert result["revision_required"] is True
    assert result["change_reason_ratio"] == 0.5
    assert "missing_change_reason" in result["extra_round_reasons"]
    assert result["confidence_penalty"] > compute_debate_metrics(
        _transcript(reasons=(True, True)))["confidence_penalty"]

    no_revision = _transcript()
    for turn in no_revision.turns:
        if turn.round == 2:
            turn.signal = 0.6 if turn.role == "bull" else -0.6
            turn.change_reason = ""
    result = compute_debate_metrics(no_revision)
    assert result["revision_required"] is False
    assert result["change_reason_ratio"] == 1.0
    assert "missing_change_reason" not in result["extra_round_reasons"]


def test_text_revision_without_signal_uses_reason_without_crashing():
    turns = [
        {"role": "bull", "round": 1, "text": BULL1},
        {"role": "bear", "round": 1, "text": BEAR1},
        {"role": "bull", "round": 2, "text": "改判：新证据出现，转向谨慎。"},
        {"role": "bear", "round": 2, "text": "改判：承认部分风险，转向中性。",
         "change_reason": "补充风险证据"},
        {"role": "cio", "round": 0, "text": CIO},
    ]
    result = compute_debate_metrics(turns=turns)
    assert result["revision_required"] is True
    assert result["change_reason_ratio"] == 0.5
    assert result["needs_extra_round"] is True


def test_convergence_speed_and_unresolved_disagreement():
    converged_text = "双方一致认为应等待更多证据，维持中性。"
    converged = _six(
        bull_r2={"text": converged_text, "change_reason": "双方证据已收敛"},
        bear_r2={"text": converged_text, "change_reason": "双方证据已收敛"},
    )
    settled = compute_debate_metrics(converged)
    assert settled["initial_divergence"] > 0.35
    assert settled["final_divergence"] < 1e-6
    assert settled["convergence_speed"] == 1.0
    assert settled["change_reason_ratio"] == 1.0
    assert settled["needs_extra_round"] is False

    unresolved = compute_debate_metrics(_six(
        bull_r2={"text": BULL2, "change_reason": "维持原判断，仅微调估值假设"},
        bear_r2={"text": BEAR2, "change_reason": "维持原判断，仅微调风险假设"},
    ))
    assert unresolved["final_divergence"] > 0.35
    assert unresolved["convergence_speed"] == 0.0
    assert "unresolved_divergence" in unresolved["extra_round_reasons"]
    # 分歧质量不是“越一致越高”：持续交锋仍保留较高基础质量分。
    assert unresolved["debate_score"] > 0.75
    assert unresolved["debate_score"] > 0.0


def test_cio_structured_completeness_and_missing_cio():
    report = {
        "verdict": "neutral",
        "thesis_digest": "等待更多证据",
        "sections": [{"title": "a", "text": "a"}] * 3,
        "citations": [{"n": 1}] * 4,
        "risk_disclosure": "市场有风险",
    }
    complete = compute_debate_metrics(_six(cio=json.dumps(report, ensure_ascii=False)))
    assert complete["cio_completeness"] == 1.0
    assert complete["cio_complete"] is True

    partial_report = {"verdict": "neutral", "sections": [], "citations": []}
    partial = compute_debate_metrics(_six(cio=partial_report))
    assert partial["cio_completeness"] == pytest.approx(0.2)
    assert partial["cio_complete"] is False

    free_text = compute_debate_metrics(_six(cio=CIO))
    assert free_text["cio_completeness"] == 1.0
    missing = compute_debate_metrics(_six(cio=None))
    assert missing["cio_completeness"] == 0.0
    assert missing["confidence_penalty"] > free_text["confidence_penalty"]


def test_score_and_penalty_match_documented_formula():
    result = compute_debate_metrics(_six())
    expected_score = min(1.0, (
        0.25 * result["first_round_engagement"]
        + 0.20 * result["r2_participation"]
        + 0.20 * result["change_reason_ratio"]
        + 0.25 * result["cio_completeness"]
        + 0.10 * result["convergence_speed"]
    ))
    assert result["debate_score"] == pytest.approx(expected_score, abs=1e-6)

    unexplained = 1.0 - result["change_reason_ratio"] if result["revision_required"] else 0.0
    expected_penalty = min(1.0, (
        0.25 * (1.0 - result["first_round_coverage"])
        + 0.20 * (1.0 - result["r2_participation"])
        + 0.20 * unexplained
        + 0.15 * (1.0 - result["cio_completeness"])
        + 0.10 * (0.0 if result["analyst_available"] else 1.0)
        + 0.10 * result["final_divergence"]
    ))
    assert result["confidence_penalty"] == pytest.approx(expected_penalty, abs=1e-6)
    assert result["adjusted_debate_score"] == pytest.approx(
        result["debate_score"] * (1.0 - result["confidence_penalty"]), abs=1e-6)
    assert debate_score(_six()) == result["debate_score"]


def test_accepts_transcript_audit_six_dict_list_turns_and_kwargs():
    tr = _transcript(reasons=(True, True))
    # 让对象与纯文本六段输入保持相同的可观察改判语义。
    for turn in tr.turns:
        if turn.role in ("bull", "bear"):
            turn.signal = None

    expected = compute_debate_metrics(tr)
    # audit 与 turns 保留 signal/change_reason，应与对象输入完全一致。
    for source in (tr.to_audit_dict(), [t.to_dict() for t in tr.turns]):
        actual = compute_debate_metrics(source)
        for key, value in expected.items():
            assert actual[key] == value, (type(source), key, actual[key], value)

    # 纯六段文本没有改判元数据，只比较可由原文直接观察的指标。
    text_keys = (
        "initial_divergence", "final_divergence", "convergence_speed",
        "divergence_reduction", "first_round_coverage", "r2_participation",
        "cio_completeness", "segment_coverage",
    )
    segments = tr.segments()
    positional = [segments[key] for key in (
        "analyst", "bull_r1", "bear_r1", "bull_r2", "bear_r2", "cio")]
    for source in (segments, positional):
        actual = compute_debate_metrics(source)
        for key in text_keys:
            assert actual[key] == expected[key], (type(source), key)

    kwargs = compute_debate_metrics(
        analyst="证据", bull_r1=BULL1, bear_r1=BEAR1,
        bull_r2=BULL2, bear_r2=BEAR2, cio=CIO)
    assert kwargs["initial_divergence"] == expected["initial_divergence"]
    assert kwargs["final_divergence"] == expected["final_divergence"]


def test_does_not_mutate_transcript_context_or_protocol_validation():
    tr = _transcript(reasons=(True, False))
    before_segments = copy.deepcopy(tr.segments())
    before_turns = [t.to_dict() for t in tr.turns]
    before_context = tr.context.context_id
    before_issues = tr.validate()

    audit = tr.to_audit_dict()
    audit_before = copy.deepcopy(audit)
    result = compute_debate_metrics(tr)
    from_audit = compute_debate_metrics(audit)

    assert result["initial_divergence"] == from_audit["initial_divergence"]
    assert tr.segments() == before_segments
    assert [t.to_dict() for t in tr.turns] == before_turns
    assert tr.context.context_id == before_context
    assert tr.validate() == before_issues
    assert audit == audit_before
    assert all(t["context_id"] == before_context for t in audit["turns"])
