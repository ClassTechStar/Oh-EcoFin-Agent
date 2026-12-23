"""S1 §6.2 分带校准可复现、JSON 契约、R2–R5 模板测试。"""

from __future__ import annotations

import json

import pytest

from backend.quant.capacity import (
    RISK_BANDS_FILE,
    S3_OPTIMIZER_MODES,
    calibrated_willingness_band,
    load_risk_bands,
    recommended_level_for,
    template_for_level,
)
from scripts import calibrate_bands as cal


def test_calibration_is_reproducible_and_check_passes(tmp_path):
    a = cal.serialize(cal.build_payload())
    b = cal.serialize(cal.build_payload())
    assert a == b, "同 seed 同参数必须字节级一致"
    out = tmp_path / "bands.json"
    assert cal.main(["--output", str(out)]) == 0
    first = out.read_text(encoding="utf-8")
    assert cal.main(["--output", str(out), "--check"]) == 0
    assert cal.main(["--output", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == first


def test_real_risk_bands_json_contract_and_distribution():
    data = load_risk_bands(RISK_BANDS_FILE)
    assert data["n_samples"] == 20000 and data["seed"] == 42
    assert data["target_split"] == [0.33, 0.67]
    assert "methodology" in data and "Beta" in data["distribution_notice"]
    t1 = data["cutoffs"]["conservative_upper"]
    t2 = data["cutoffs"]["balanced_upper"]
    assert 5 < t1 < t2 < 25
    import numpy as np

    q1, q2 = np.quantile(cal.simulate_scores(), [1 / 3, 2 / 3], method="linear")
    assert t1 == round(float(q1), 6) and t2 == round(float(q2), 6)
    for share in data["achieved_shares"].values():
        assert 0.20 <= share <= 0.50  # 离散整数同分下仍无单带过半堆积
    conc = data["concentration_summary"]
    assert conc["old_max_share"] > 0.65 and conc["new_max_share"] < conc["old_max_share"]
    assert data["discrete_tie_note"] and conc["peak_share_drop_percentage_points"] > 20
    assert abs(sum(data["achieved_shares"].values()) - 1.0) < 1e-4
    assert len(data["distribution_comparison"]) == 8
    assert set(data["legacy_mapping_shares"]) == {"R1", "R2", "R3", "R4", "R5"}


def test_mapping_reads_json_cutoffs_not_hardcoded(tmp_path):
    custom = load_risk_bands()
    custom["cutoffs"] = {"conservative_upper": 10.0, "balanced_upper": 20.0}
    assert calibrated_willingness_band(9.99, custom)["willingness_band"] == "保守"
    assert calibrated_willingness_band(10.0, custom)["willingness_band"] == "平衡"
    assert calibrated_willingness_band(20.0, custom)["willingness_band"] == "激进"


def test_mapping_and_band_file_reject_invalid_inputs(tmp_path):
    for bad in (4.9, 25.1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            calibrated_willingness_band(bad)
    bad_file = tmp_path / "bad.json"
    bad_file.write_text(json.dumps({"methodology": "x", "n_samples": 1, "seed": 42,
                                    "target_split": [0.33, 0.67],
                                    "cutoffs": {"conservative_upper": 20, "balanced_upper": 10}}),
                        encoding="utf-8")
    with pytest.raises(ValueError, match="切点非法"):
        load_risk_bands(bad_file)
    with pytest.raises(ValueError):
        cal.main(["--n-samples", "0", "--output", str(tmp_path / "never.json")])


@pytest.mark.parametrize("level", ["R1", "R2", "R3", "R4", "R5"])
def test_risk_templates_complete_and_valid_for_s3(level):
    tpl = template_for_level(level)
    assert tpl["level"] == level and tpl["pool_scope"] and tpl["label"]
    assert 0 <= tpl["single_cap"] <= 1 and 0 <= tpl["equity_cap"] <= 1
    for asset in ("equity", "bond", "cash"):
        lo, hi = tpl["asset_ranges"][asset]
        assert 0.0 <= lo <= hi <= 1.0
    assert tpl["asset_ranges"]["equity"][1] == tpl["equity_cap"]
    assert tpl["allowed_optimizers"] and set(tpl["allowed_optimizers"]) <= set(S3_OPTIMIZER_MODES)


def test_templates_are_copied_and_unknown_rejected():
    tpl = template_for_level("R3")
    tpl["allowed_optimizers"].append("hacked")
    assert "hacked" not in template_for_level("R3")["allowed_optimizers"]
    with pytest.raises(ValueError):
        template_for_level("R9")


def test_recommended_level_respects_capacity_unknown():
    assert recommended_level_for("激进", "Strong") == "R5"
    assert recommended_level_for("激进", "unknown") == "R4"  # 未评估容量不给最激进组合
    assert recommended_level_for("平衡", "Resilient") == "R3"
