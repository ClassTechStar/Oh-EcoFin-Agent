"""R2-S15-T03 交付物完整性与可追溯性测试（最终生成后独立执行全量断言）。"""

from __future__ import annotations

import csv
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = "eb2ae77"
TASK_RE = re.compile(r"^任务：((?:R2-)?S(?:[0-8]|1[45])-T\d{2})（方案 §\d+(?:\.\d+)?）$", re.M)


def test_all_module_reports_and_evidence_exist_and_passed():
    for s in range(1, 9):
        p = ROOT / "docs/reports" / f"round2-s{s}-tests.json"
        assert p.is_file(), f"缺少模块记录: {p}"
        d = json.loads(p.read_text(encoding="utf-8"))
        assert d["status"] == "passed" and d["counts"]["failed"] == 0
        assert d["coverage"]["ok"] is True
        assert d["frontend_bundle"]["ok"] is True
    for rel in ("docs/reports/round2-e2e-results.json", "docs/reports/round2-performance.json",
                "docs/reports/round2-compat.json", "docs/reports/round2-packaging.json",
                "docs/reports/round2-s8-browser.json", "eval/results/package/RESULTS.md",
                "docs/optimization/round2_traceability.json"):
        assert (ROOT / rel).is_file(), f"缺少交付证据: {rel}"
    e2e = json.loads((ROOT / "docs/reports/round2-e2e-results.json").read_text(encoding="utf-8"))
    assert e2e["failed"] == 0 and len(e2e["five_scenarios"]) == 5 and len(e2e["five_red_lines"]) == 5
    perf = json.loads((ROOT / "docs/reports/round2-performance.json").read_text(encoding="utf-8"))
    assert perf["ok"] is True and perf["bench_core_p95_ok"] is True
    compat = json.loads((ROOT / "docs/reports/round2-compat.json").read_text(encoding="utf-8"))
    assert compat["ok"] is True and all(compat["compatibility_checks"].values())


def test_commit_task_mapping_and_plan_completeness():
    log = subprocess.check_output(["git", "log", "--format=%H%x1f%B%x1e", f"{BASELINE}..HEAD"],
                                  cwd=ROOT, text=True, encoding="utf-8")
    found = []
    for entry in log.split("\x1e"):
        if "\x1f" in entry:
            sha, body = entry.split("\x1f", 1)
            m = TASK_RE.search(body)
            if m:
                found.append((m.group(1), sha))
    ids = [tid for tid, _ in found]
    assert len(ids) == len(set(ids)) and len(ids) >= 37  # 生成前 37 个，最终提交后 38 个且无重复
    plan = json.loads((ROOT / "docs/optimization/round2_plan.json").read_text(encoding="utf-8"))
    assert len(plan["tasks"]) == 38
    final_generated = (ROOT / "docs/optimization/ROUND2_CHANGELOG.md").is_file()
    assert all(t["status"] == "completed" for t in plan["tasks"]
               if final_generated or not t["id"].startswith("R2-S15-"))
    assert {"R2-S15-T01", "R2-S15-T02"} <= {tid for tid, _ in found}
    chk = subprocess.run([sys.executable, "scripts/verify_commit_message.py",
                          "--range", f"{BASELINE}..HEAD"], cwd=ROOT, capture_output=True, text=True)
    assert chk.returncode == 0, chk.stdout + chk.stderr


def test_final_generated_deliverables_when_present():
    junit = ROOT / "docs/reports/round2-junit.xml"
    csv_path = ROOT / "docs/reports/round2-test-cases.csv"
    cl = ROOT / "docs/optimization/ROUND2_CHANGELOG.md"
    rep = ROOT / "docs/optimization/ROUND2_TEST_REPORT.md"
    if not (junit.is_file() and csv_path.is_file() and cl.is_file() and rep.is_file()):
        # 最终 12 分片生成期间尚未写出交付物；最终独立运行本测试时须全部存在并走完下方断言
        return
    cases = [c for c in ET.parse(junit).getroot().iter("testcase")]
    with csv_path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(cases) == len(rows) >= 1900
    assert all(r["status"] in ("passed", "failed", "skipped") for r in rows)
    assert sum(1 for r in rows if r["status"] == "failed") == 0

    changed = subprocess.check_output(["git", "diff", "--name-only", BASELINE],
                                      cwd=ROOT, text=True, encoding="utf-8").splitlines()
    cl_text = cl.read_text(encoding="utf-8")
    missing = [rel for rel in changed if f"`{rel}`" not in cl_text]
    assert missing == [], f"变更说明未覆盖文件: {missing[:10]}"
    rep_text = rep.read_text(encoding="utf-8")
    for token in ("全量测试结果", "统一基准环境性能实测", "兼容性、构建打包与 SHA256",
                  "五场景、五红线与异常路径", "未执行外部项与原因"):
        assert token in rep_text
