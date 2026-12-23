"""S0 仓库卫生门禁：治理文件在位、Markdown 相对链接零断链、Round2 台账可追溯。"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "build", "dist", "data", ".workbuddy"}
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+[^)]*)?\)")


def _markdown_files() -> list[Path]:
    out = []
    for path in ROOT.rglob("*.md"):
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if rel.parts[:3] == ("mobile", "android", "app"):
            continue
        out.append(path)
    return out


def _relative_targets(text: str) -> list[str]:
    targets = []
    for raw in LINK_RE.findall(text):
        target = raw.strip().strip("<>").split("#", 1)[0]
        if not target or target.startswith(("http://", "https://", "mailto:", "data:")):
            continue
        targets.append(target)
    return targets


def test_governance_and_round2_plan_files_exist() -> None:
    for rel in ("CHANGELOG.md", "docs/optimization/TASKS.md",
                "docs/optimization/round2_plan.json",
                "docs/optimization/round2_traceability.json",
                "docs/optimization/ROUND2_TASKS.md"):
        assert (ROOT / rel).is_file(), f"缺少治理/计划文件: {rel}"


def test_markdown_relative_links_resolve() -> None:
    broken = []
    for md in _markdown_files():
        text = md.read_text(encoding="utf-8", errors="ignore")
        for target in _relative_targets(text):
            candidate = (md.parent / target).resolve()
            try:
                candidate.relative_to(ROOT.resolve())
            except ValueError:
                broken.append(f"{md.relative_to(ROOT)}: 越界链接 {target}")
                continue
            if not candidate.exists():
                broken.append(f"{md.relative_to(ROOT)}: {target}")
    assert broken == [], "Markdown 相对链接断链:\n" + "\n".join(broken[:30])


def test_round2_plan_estimates_dependencies_and_traceability_close() -> None:
    plan = json.loads((ROOT / "docs/optimization/round2_plan.json").read_text(encoding="utf-8"))
    trace = json.loads((ROOT / "docs/optimization/round2_traceability.json").read_text(encoding="utf-8"))
    tasks = {t["id"]: t for t in plan["tasks"]}
    assert len(tasks) == len(plan["tasks"]) == 38
    for task in plan["tasks"]:
        assert 4 <= task["estimate_h"] <= 8
        assert set(task["deps"]) <= set(tasks)
        assert task["acceptance"] and task["security"] and task["rollback"]
    assert len(trace["reference_items"]) == 142
    assert trace["summary"]["unmapped_actionable"] == 0
    for section in ("reference_items", "patterns", "gaps", "normative_items"):
        for row in trace[section]:
            assert row["disposition"]
            assert set(row["tasks"]) <= set(tasks), row["id"]
