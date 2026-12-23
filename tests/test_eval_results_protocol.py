"""S2 §7 meta.json 执行状态协议与 validate_eval_results 严格校验测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval.metrics import build_eval_execution_metadata
from scripts.validate_eval_results import ValidationError, _validate_meta, validate_results_dir

ROOT = Path(__file__).resolve().parent.parent


def test_real_repo_meta_json_has_executed_fields_and_items_all_true():
    meta = json.loads((ROOT / "eval/results/meta.json").read_text(encoding="utf-8"))
    assert meta["executed"] is True and meta["reason"]
    assert isinstance(meta["n_trials"], int) and meta["n_trials"] >= 1
    assert isinstance(meta["embargo_bars"], int) and meta["embargo_bars"] == 5
    assert len(meta["items"]) == len(meta["configs"])
    assert all(item["executed"] is True and item["reason"] for item in meta["items"])
    assert meta["deterministic_metrics"]["executed"] is True
    assert validate_results_dir(ROOT / "eval/results")["mode"] == "mock"


def test_execution_metadata_distinguishes_offline_executed_from_llm_not_executed():
    rows = [{"numeric_support_rate": 0.9, "cost_cents": 3, "rounds": 2}]
    mock = build_eval_execution_metadata(mode="mock", configs=["A", "B"], rows=rows)
    assert mock["executed"] is True and mock["n_trials"] == 2 and mock["embargo_bars"] == 5
    assert all(x["executed"] is True for x in mock["items"])
    assert len(mock["not_executed_items"]) == 1
    assert mock["not_executed_items"][0]["executed"] is False
    assert "API key" in mock["not_executed_items"][0]["reason"]
    real = build_eval_execution_metadata(mode="real", configs=["A"], rows=rows)
    assert real["not_executed_items"] == []


def test_validator_catches_bad_execution_fields():
    base = {"mode": "mock", "protocol_version": "1.0.0", "executed": True,
            "reason": "已执行", "n_trials": 5, "embargo_bars": 5,
            "items": [{"config": "A", "executed": True, "reason": "ok"}]}
    assert _validate_meta(dict(base)) == "mock"
    for mutation in (
        {**base, "executed": "true"},
        {**base, "reason": ""},
        {**base, "n_trials": 0},
        {**base, "n_trials": True},
        {**base, "embargo_bars": -1},
        {**base, "items": [{"config": "A", "executed": False, "reason": "未跑"}]},
        {**base, "not_executed_items": [{"name": "llm", "executed": True, "reason": "bad"}]},
    ):
        with pytest.raises(ValidationError):
            _validate_meta(mutation)
