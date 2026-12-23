"""R2-S14-T04 需求追溯 100% 闭环与 CI 双工作流配置测试。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
TRACE = json.loads((ROOT / "docs/optimization/round2_traceability.json").read_text(encoding="utf-8"))
PLAN = json.loads((ROOT / "docs/optimization/round2_plan.json").read_text(encoding="utf-8"))
TASKS = {t["id"]: t for t in PLAN["tasks"]}


def _task_ids(text: str) -> list[str]:
    return re.findall(r"R2-S\d+-T\d{2}", str(text or ""))


def test_traceability_source_sha256_and_counts_closed():
    assert TRACE["source_sha256"] == "c152c7871c990823c8b2779294785444bb5fa65eba1728a77e61cae174fa5ea2"
    assert TRACE["source_sha256_verified"] is True
    assert TRACE["final_status"] == "all_actionable_items_closed"
    assert TRACE["summary"]["unmapped_actionable"] == 0
    assert len(TRACE["reference_items"]) == 142
    assert len(TRACE["patterns"]) == 16
    assert len(TRACE["gaps"]) == 14
    assert len(TRACE["normative_items"]) == 76
    assert len(TASKS) == 38


def test_every_section_row_disposed_and_all_task_ids_valid():
    totals = {"reference_items": 142, "patterns": 16, "gaps": 14, "normative_items": 76}
    for section, expected in totals.items():
        rows = TRACE[section]
        assert len(rows) == expected
        for row in rows:
            assert row["disposition"], f"{section}:{row['id']} 缺处置"
            assert set(row["tasks"]) <= set(TASKS), f"{section}:{row['id']} 含未登记任务"
            if row["disposition"] == "implemented_task":
                assert row["tasks"], f"{section}:{row['id']} implemented 但无任务映射"


def test_c_level_exclusions_have_spec_or_level_basis():
    excluded = [r for r in TRACE["reference_items"] if r["disposition"] == "excluded_by_spec"]
    assert len(excluded) == 14
    for row in excluded:
        basis = str(row.get("note") or "")
        assert row.get("grade") == "C" and ("C 级" in basis or "§5" in basis or "不做" in basis), \
            f"{row['id']} 缺 C 级排除依据"
    assert TRACE["summary"]["reference_dispositions"]["excluded_by_spec"] == 14


def test_ci_and_docs_workflows_safe_load_and_dual_workflow():
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    docs = yaml.safe_load((ROOT / ".github/workflows/docs.yml").read_text(encoding="utf-8"))
    assert ci and docs
    assert "docs-lint" in ci["jobs"] and "backend-tests" in ci["jobs"]
    assert "docs-gates" in docs["jobs"]
    ci_text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    docs_text = (ROOT / ".github/workflows/docs.yml").read_text(encoding="utf-8")
    for script in ("tools/prose_gate.py", "scripts/verify_docs_links.py",
                   "scripts/sync_llms_docs.py --check", "scripts/sync_api_docs.py --check"):
        assert script in ci_text and script in docs_text
    assert "codecov / CodeFactor" in docs_text and "未启用" in docs_text
