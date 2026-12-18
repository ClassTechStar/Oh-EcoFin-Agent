"""S1-T15：复杂度预算棘轮脚本单测（新增超预算/基线上升失败，缩小通过）。"""

from __future__ import annotations

import json

import pytest

from scripts.code_metrics import measure_paths
from scripts.verify_complexity_budget import (
    BASELINE_PATH,
    LIMITS,
    build_baseline,
    check_metrics,
    load_baseline,
    main,
    update_baseline,
)


def _metric(name: str, complexity: int = 5, nesting: int = 1,
            span: int = 20) -> dict:
    return {"file": "backend/sample.py", "qualname": name, "line": 1,
            "end_line": span, "span": span, "complexity": complexity,
            "nesting": nesting}


def test_limits_match_plan():
    assert LIMITS == {"complexity": 20, "nesting": 4, "span": 120}


def test_within_budget_passes_without_baseline():
    metrics = [_metric("ok", complexity=20, nesting=4, span=120)]
    assert check_metrics(metrics, {}) == []


@pytest.mark.parametrize(("complexity", "nesting", "span"), [
    (21, 1, 20), (5, 5, 20), (5, 1, 121),
])
def test_any_dimension_over_budget_requires_baseline(complexity, nesting, span):
    metrics = [_metric("hot", complexity=complexity, nesting=nesting, span=span)]
    failures = check_metrics(metrics, {})
    assert len(failures) == 1 and "新增超预算函数" in failures[0]


def test_baseline_rise_fails_and_shrink_passes():
    baseline = {"backend/sample.py::hot": {"complexity": 25, "nesting": 6, "span": 150}}
    same = [_metric("hot", complexity=25, nesting=6, span=150)]
    assert check_metrics(same, baseline) == []

    worse = [_metric("hot", complexity=26, nesting=6, span=150)]
    failures = check_metrics(worse, baseline)
    assert failures and "复杂度 25 → 26" in failures[0]

    worse_span = [_metric("hot", complexity=25, nesting=6, span=151)]
    assert any("跨度 150 → 151" in item for item in check_metrics(worse_span, baseline))

    smaller = [_metric("hot", complexity=22, nesting=5, span=130)]
    assert check_metrics(smaller, baseline) == []


def test_update_baseline_only_shrinks_and_refuses_violations():
    baseline = {"backend/sample.py::hot": {"complexity": 25, "nesting": 6, "span": 150}}
    smaller = [_metric("hot", complexity=22, nesting=5, span=130)]
    updated = update_baseline(smaller, baseline)
    assert updated == {"backend/sample.py::hot": {
        "complexity": 22, "nesting": 5, "span": 130}}

    fixed = [_metric("hot", complexity=10, nesting=2, span=50)]
    assert update_baseline(fixed, baseline) == {}  # 回到预算内 → 从基线移除

    worse = [_metric("hot", complexity=26, nesting=6, span=150)]
    with pytest.raises(ValueError, match="拒绝更新基线"):
        update_baseline(worse, baseline)


def test_cli_init_and_check_roundtrip(tmp_path):
    baseline = tmp_path / "baseline.json"
    assert main(["--baseline", str(baseline)]) == 1  # 缺基线失败
    assert main(["--baseline", str(baseline), "--init"]) == 0
    assert baseline.exists()
    payload = json.loads(baseline.read_text(encoding="utf-8"))
    assert payload["limits"] == LIMITS
    assert main(["--baseline", str(baseline)]) == 0
    assert main(["--baseline", str(baseline), "--init"]) == 1  # 已存在拒绝覆盖
    assert main(["--baseline", str(baseline), "--update"]) == 0


def test_repo_metrics_satisfy_committed_baseline():
    baseline = load_baseline(BASELINE_PATH)
    assert baseline == build_baseline(measure_paths()) or check_metrics(
        measure_paths(), baseline) == []
    assert check_metrics(measure_paths(), baseline) == []
