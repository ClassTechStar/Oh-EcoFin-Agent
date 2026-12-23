"""R2-S14-T03 研究成果包：执行状态表、raw 原始文件 SHA256 与图表门禁测试。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from scripts import build_results_package as brp

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "eval" / "results" / "package"


def test_results_package_build_check_and_hashes():
    assert brp.main(["--check"]) == 0
    manifest = json.loads((PKG / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["read_only"] is True
    assert len(manifest["raw"]) >= 9 and len(manifest["charts"]) == 3
    for name, info in manifest["raw"].items():
        p = PKG / "raw" / name
        assert p.is_file() and brp._sha256(p) == info["sha256"]
    for name, info in manifest["charts"].items():
        p = PKG / "charts" / name
        assert p.is_file() and p.stat().st_size > 1000 and brp._sha256(p) == info["sha256"]


def test_results_md_every_row_labeled_and_executed_numbers_traced():
    text = (PKG / "RESULTS.md").read_text(encoding="utf-8")
    assert "## 1. 已实现已执行" in text and "## 2. 已实现未执行" in text
    exec_part, rest = text.split("## 1. 已实现已执行", 1)[1].split("## 2. 已实现未执行", 1)
    not_part = rest.split("## 3.", 1)[0]
    exec_rows = [ln for ln in exec_part.splitlines() if ln.startswith("| ") and not ln.startswith("| 指标")]
    not_rows = [ln for ln in not_part.splitlines() if ln.startswith("| ") and not ln.startswith("| 项目")]
    assert len(exec_rows) >= 10 and len(not_rows) >= 5
    manifest = json.loads((PKG / "manifest.json").read_text(encoding="utf-8"))
    for line in exec_rows:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        assert len(cells) == 4
        fname = cells[2].strip("`").split("package/raw/", 1)[1]
        assert manifest["raw"][fname]["sha256"] == cells[3].strip("`")
    assert "needs your API key" in not_part
    for line in not_rows:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        assert cells[1] == "已实现未执行" and cells[2]


def test_results_package_cli_check():
    p = subprocess.run([sys.executable, "scripts/build_results_package.py", "--check"],
                       cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
    assert json.loads(p.stdout.strip().splitlines()[-1])["ok"] is True


def test_beginner_notebook_json_and_sequential_execution():
    nb = json.loads((ROOT / "docs/oh_ecofin_beginner.ipynb").read_text(encoding="utf-8"))
    assert nb["nbformat"] == 4 and len(nb["cells"]) >= 6
    ns: dict = {}
    code_cells = 0
    for i, cell in enumerate(nb["cells"]):
        src = "".join(cell["source"])
        if cell["cell_type"] == "code":
            assert not src.lstrip().startswith(("!", "%")), f"notebook 禁止 shell magic: cell {i}"
            exec(compile(src, f"beginner-cell-{i}", "exec"), ns)
            code_cells += 1
    assert code_cells >= 5


def test_microbench_competitor_and_citation_sync_checks():
    for script in ("scripts/microbench.py", "scripts/competitor_benchmark.py", "scripts/sync_citation.py"):
        p = subprocess.run([sys.executable, script, "--check"],
                           cwd=ROOT, capture_output=True, text=True, timeout=90)
        assert p.returncode == 0, f"{script}: {p.stdout + p.stderr}"
    comp = (ROOT / "docs/bench/competitor_comparison.md").read_text(encoding="utf-8")
    assert "桌面研究已执行" in comp and "外部库运行性能未实测" in comp
