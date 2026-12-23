"""R2-S14-T04 prose_gate 真实仓库通过 + 篡改检出 + 链接/锚点门禁测试。"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from scripts import verify_docs_links as vdl
from tools import prose_gate as pg

ROOT = Path(__file__).resolve().parent.parent


def test_prose_gate_and_link_checker_pass_on_real_repo():
    assert pg.main([]) == 0
    assert vdl.main(["--check"]) == 0


def test_forbidden_hype_detection_and_exemption_anti_abuse():
    assert pg.check_forbidden_hype("本产品稳赚不赔承诺高收益")
    assert pg.check_forbidden_hype("年化15%必达，覆盖全部持仓")
    assert pg.check_forbidden_hype("绝对无风险套利机会")
    # 合规教学反例、代码块、行内代码、带理由豁免均不误伤
    assert pg.check_forbidden_hype("合规扫描拦截「保证收益」等收益承诺表述") == []
    assert pg.check_forbidden_hype("```text\n稳赚不赔承诺\n```") == []
    assert pg.check_forbidden_hype("rule = `保证收益承诺`") == []
    assert pg.check_forbidden_hype("<!-- prose-gate:exempt:合规教学反例文本 --> 保证收益承诺") == []
    # 空豁免与绝对路径承诺仍拒绝（防止滥用豁免）
    assert pg.check_forbidden_hype("<!-- prose-gate:exempt --> 保证收益承诺")
    assert pg.check_forbidden_hype("<!-- prose-gate:exempt:合规教学反例文本 --> 本平台绝对安全承诺")


def _copy_number_inputs(dst: Path) -> None:
    files = [
        "backend/quant/risk_bands.json", "eval/sentiment_samples.json",
        "eval/results/sentiment_benchmark.json", "eval/results/retrieval_eval.json",
        "eval/results/skill_eval.json", "mobile/apk-size-budget.json",
        "docs/reports/round2-s8-tests.json", "eval/results/package/RESULTS.md",
        "README.md", "AGENTS.md", "README.en.md", "SECURITY.md", "CITATION.cff",
        ".github/workflows/ci.yml", "config.yaml.example", "paper/ROUND2_CALIBRATION.md",
        "tests/golden/routes.json",
    ]
    for rel in files:
        p = dst / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, p)


def test_check_numbers_detects_tampered_code_constants(tmp_path):
    _copy_number_inputs(tmp_path)
    assert pg.check_numbers(tmp_path) == []
    rb = tmp_path / "backend/quant/risk_bands.json"
    data = json.loads(rb.read_text(encoding="utf-8"))
    data["cutoffs"]["conservative_upper"] = 99.0
    rb.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    gp = tmp_path / "tests/golden/routes.json"
    g = json.loads(gp.read_text(encoding="utf-8"))
    g["count"] = 107
    gp.write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
    errs = pg.check_numbers(tmp_path)
    assert any("cut_low" in e for e in errs) and any("routes" in e for e in errs)


def test_paper_manifest_hash_gate_rejects_tampering(tmp_path):
    shutil.copytree(ROOT / "paper", tmp_path / "paper")
    assert pg.check_paper_hashes(tmp_path) == []
    (tmp_path / "paper" / "ROUND2_CALIBRATION.md").write_text("被篡改\n", encoding="utf-8")
    errs = pg.check_paper_hashes(tmp_path)
    assert errs and any("ROUND2_CALIBRATION.md" in e for e in errs)


def test_link_checker_detects_broken_relative_and_anchor_and_skips_excluded(tmp_path):
    (tmp_path / "a.md").write_text(
        "# Title\n\n[坏相对](missing.md) · [坏锚点](#no-such) · [好锚点](#title)\n", encoding="utf-8")
    excluded = tmp_path / ".venv"
    excluded.mkdir()
    (excluded / "b.md").write_text("[忽略](nope.md)", encoding="utf-8")
    res = vdl.check_links(tmp_path)
    assert res["ok"] is False and len(res["errors"]) == 2
    assert any("missing.md" in e for e in res["errors"])
    assert any("#no-such" in e for e in res["errors"])


def test_changelog_and_tasks_consistency_gate_detects_mismatch(tmp_path):
    (tmp_path / "CHANGELOG.md").write_text("## 未发布\n\n- **新功能**：仅描述，缺四要素\n", encoding="utf-8")
    (tmp_path / "docs/optimization").mkdir(parents=True)
    (tmp_path / "docs/optimization/TASKS.md").write_text(
        "#### R2-S1-T01 标题\n- 状态：☐ 未开始\n", encoding="utf-8")
    (tmp_path / "docs/optimization/round2_plan.json").write_text(
        json.dumps({"tasks": [{"id": "R2-S1-T01", "status": "completed"}]}, ensure_ascii=False),
        encoding="utf-8")
    errs = pg.check_changelog_and_tasks(tmp_path)
    assert any("四要素" in e or "默认：" in e for e in errs)
    assert any("状态与 plan 不一致" in e for e in errs)


def test_prose_gate_cli_check_exit_zero():
    p = subprocess.run([sys.executable, "tools/prose_gate.py", "--check"],
                       cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
    assert json.loads(p.stdout.strip().splitlines()[-1])["ok"] is True
