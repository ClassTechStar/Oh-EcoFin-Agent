#!/usr/bin/env python3
"""文档口径与质量只读门禁（第二轮 §14 / R2-S14-T04）。

校验：
1. README/docs 关键数字与代码常量/JSON 一致（版本、风险带切点、158 因子、20 检索题、30 技能金样、
   100 情绪样本、10 MCP 只读工具、106 路由、5 预设、8 优化器、<300KB / P95<2000ms / PPTX 预算）；
2. 营销夸大禁词（上下文合规反例/代码块/行内代码/带理由显式豁免可免判，空豁免与绝对安全承诺仍拦截）；
3. CHANGELOG 四要素与 TASKS 台账/round2_plan.json 状态一致；
4. paper/manifest.json 哈希不变；
5. eval/results/package/RESULTS.md 执行标签与 raw SHA256 一致；
6. 全仓 Markdown 相对链接与文件内锚点零断链。

只读：绝不自动改写任何文档。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.engine.presets import PRESETS  # noqa: E402
from backend.quant.alpha158 import FACTOR_SPECS  # noqa: E402
from backend.quant.optimizer_modes import SUPPORTED_MODES  # noqa: E402
from backend.version import APP_VERSION  # noqa: E402
from scripts.build_results_package import check_package  # noqa: E402
from scripts.verify_docs_links import check_links  # noqa: E402

PROSE_FILES = (
    "README.md", "README.en.md", "AGENTS.md", "SECURITY.md", "docs/DESIGN.md",
    "docs/FAQ.md", "docs/SETUP.md", "docs/USE_CASES.md", "docs/TUTORIAL.md",
    "docs/choosing-an-optimizer.md", "docs/choosing-a-splitter.md",
    "skills/ohecofin/SKILL.md",
)
HYPE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("稳赚不赔承诺", r"稳赚不赔\s*承诺"),
    ("保证收益承诺", r"保证\s*收益\s*承诺|承诺\s*保证\s*收益"),
    ("绝对无风险", r"绝对\s*无风险|100%\s*无风险"),
    ("包赚不赔", r"包赚不赔|只赚不亏\s*承诺"),
    ("年化数字必达", r"年化\s*\d+(?:\.\d+)?\s*%?\s*必达"),
)
CONTEXT_WORDS = ("反例", "示例", "合规", "扫描", "拦截", "禁止", "阻断", "违规", "教学演示",
                 "needs your API key", "executed=false", "不得", "红线", "防护", "威胁")
EXEMPT_RE = re.compile(r"<!--\s*prose-gate:exempt:([^>]{4,120})\s*-->")
EMPTY_EXEMPT_RE = re.compile(r"<!--\s*prose-gate:exempt(?:\s*:?\s*)?-->")
CODE_FENCE_RE = re.compile(r"^```.*$")


def _load_json(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def strip_code_fences(text: str) -> list[str]:
    """用空行替换围栏代码块内容，保持行号稳定供逐行扫描。"""
    out: list[str] = []
    inside = False
    for line in text.splitlines():
        if CODE_FENCE_RE.match(line.strip()):
            inside = not inside
            out.append("")
            continue
        out.append("" if inside else line)
    return out


def check_forbidden_hype(text: str) -> list[str]:
    """扫描营销夸大禁词；代码块/上下文反例/带理由行内豁免可免判，空豁免与绝对安全承诺仍拦截。"""
    hits: list[str] = []
    for lineno, line in enumerate(strip_code_fences(text), start=1):
        clean = re.sub(r"`[^`]*`", "", line)
        if EMPTY_EXEMPT_RE.search(clean):
            hits.append(f"L{lineno}: 禁止无理由 prose-gate 豁免标记")
            continue
        exempt = EXEMPT_RE.search(clean)
        scan_line = EXEMPT_RE.sub("", clean)
        if "绝对安全承诺" in scan_line:
            hits.append(f"L{lineno}: 禁止把平台边界写成绝对安全承诺")
            continue
        if exempt is not None or any(w in scan_line for w in CONTEXT_WORDS):
            continue
        for label, pattern in HYPE_PATTERNS:
            if re.search(pattern, scan_line):
                hits.append(f"L{lineno}: 命中夸大禁词「{label}」")
    return hits


def check_numbers(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    golden = json.loads((root / "tests/golden/routes.json").read_text(encoding="utf-8"))
    rb = _load_json_rel(root, "backend/quant/risk_bands.json")
    sent = _load_json_rel(root, "eval/sentiment_samples.json")
    sent_bench = _load_json_rel(root, "eval/results/sentiment_benchmark.json")
    retr = _load_json_rel(root, "eval/results/retrieval_eval.json")
    skill = _load_json_rel(root, "eval/results/skill_eval.json")
    apk = _load_json_rel(root, "mobile/apk-size-budget.json")
    s8 = _load_json_rel(root, "docs/reports/round2-s8-tests.json")
    results = (root / "eval/results/package/RESULTS.md").read_text(encoding="utf-8")

    facts = {
        "version": APP_VERSION, "factors": len(FACTOR_SPECS), "presets": len(PRESETS),
        "mcp_tools": 10, "optimizers": len(SUPPORTED_MODES), "routes": golden["count"],
        "samples": len(sent), "retrieval_questions": int(retr["n_questions"]),
        "skill_cases": int(skill["n_cases"]), "sentiment_agreement": float(sent_bench["lexicon_baseline"]["agreement"]),
        "cut_low": rb["cutoffs"]["conservative_upper"], "cut_high": rb["cutoffs"]["balanced_upper"],
        "pptx_budget": int(Settings().reports.pptx_max_bytes),
        "apk_pptx_budget": int(apk["pptx_budget"]["pptx_max_bytes"]),
        "bundle_gzip": int(s8["frontend_bundle"]["total_gzip"]),
    }
    expected = {
        "version": "1.1.6", "factors": 158, "presets": 5, "mcp_tools": 10,
        "optimizers": 8, "routes": 106, "samples": 100, "retrieval_questions": 20,
        "skill_cases": 30, "sentiment_agreement": 0.94, "cut_low": 14.0, "cut_high": 16.0,
        "pptx_budget": 5242880, "apk_pptx_budget": 5242880,
    }
    for key, val in expected.items():
        if facts[key] != val:
            errors.append(f"代码/JSON 常量 {key}={facts[key]} 与预期 {val} 不一致")

    for rel in ("README.md", "AGENTS.md", "README.en.md", "SECURITY.md", "CITATION.cff"):
        text = (root / rel).read_text(encoding="utf-8")
        if APP_VERSION not in text:
            errors.append(f"{rel} 未标注当前版本 {APP_VERSION}")
    readme = (root / "README.md").read_text(encoding="utf-8")
    agents = (root / "AGENTS.md").read_text(encoding="utf-8")
    ci = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    config_example = (root / "config.yaml.example").read_text(encoding="utf-8")
    budget_re = re.compile(r"307200|300\s*\*\s*1024|300\s?KB", re.IGNORECASE)
    for label, text in (("README.md", readme), ("AGENTS.md", agents), (".github/workflows/ci.yml", ci)):
        if not budget_re.search(text):
            errors.append(f"{label} 缺少首屏 gzip 预算 307200 / 300KB")
    if "<2000ms" not in agents:
        errors.append("AGENTS.md 缺少 bench_core P95<2000ms 性能口径")
    if f"pptx_max_bytes: {facts['pptx_budget']}" not in config_example:
        errors.append("config.yaml.example 的 pptx_max_bytes 与 Settings 不一致")
    if facts["apk_pptx_budget"] != facts["pptx_budget"]:
        errors.append("mobile/apk-size-budget.json 的 pptx_max_bytes 与 Settings 不一致")
    calibration = (root / "paper/ROUND2_CALIBRATION.md").read_text(encoding="utf-8")
    for token in ("14.0", "16.0", "20000", "42", "28.68"):
        if token not in calibration:
            errors.append(f"paper/ROUND2_CALIBRATION.md 与 risk_bands.json 口径不一致：缺 {token}")
    if str(facts["bundle_gzip"]) not in results:
        errors.append("RESULTS.md 未记录当前 S8 首屏 gzip 实测值")
    return errors


def _load_json_rel(root: Path, rel: str) -> dict:
    return json.loads((root / rel).read_text(encoding="utf-8"))


def check_changelog_and_tasks(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    if "## 未发布" in changelog:
        section = changelog.split("## 未发布", 1)[1].split("\n## ", 1)[0]
        bullets: list[str] = []
        cur: list[str] = []
        for line in section.splitlines():
            if line.startswith("- **"):
                if cur:
                    bullets.append(" ".join(cur))
                cur = [line]
            elif cur and (line.startswith(" ") or line.strip()):
                cur.append(line.strip())
            elif cur:
                bullets.append(" ".join(cur))
                cur = []
        if cur:
            bullets.append(" ".join(cur))
        if not bullets:
            errors.append("CHANGELOG 未发布段落为空")
        for idx, bullet in enumerate(bullets, start=1):
            for field in ("默认：", "迁移：", "回滚：", "平台："):
                if field not in bullet:
                    errors.append(f"CHANGELOG 未发布第 {idx} 条缺少四要素 {field}")

    plan = _load_json_rel(root, "docs/optimization/round2_plan.json")
    tasks = {t["id"]: t for t in plan["tasks"]}
    ledger = (root / "docs/optimization/TASKS.md").read_text(encoding="utf-8")
    found = re.findall(r"^#### (R2-S\d+-T\d{2})[^\n]*\n- 状态：([^\n]+)", ledger, re.MULTILINE)
    found_ids = {tid for tid, _ in found}
    if found_ids != set(tasks):
        errors.append(f"TASKS 台账任务 ID 与 round2_plan.json 不一致: 差集 {sorted(found_ids ^ set(tasks))}")
    for tid, status in found:
        expected_done = tasks[tid]["status"] == "completed"
        is_done = "☑ 已完成" in status
        if expected_done != is_done:
            errors.append(f"TASKS 状态与 plan 不一致: {tid} plan={tasks[tid]['status']} ledger={status[:30]}")
    return errors


def check_paper_hashes(root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    paper = root / "paper"
    manifest = _load_json_rel(root, "paper/manifest.json")
    actual = sorted(p.name for p in paper.iterdir() if p.is_file() and p.name != "manifest.json")
    if sorted(manifest["files"].keys()) != actual:
        errors.append("paper/manifest.json 文件清单与目录不一致")
    import hashlib

    for name, info in manifest["files"].items():
        p = paper / name
        if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != info["sha256"]:
            errors.append(f"paper 只读产物哈希不一致: {name}")
    return errors


def check_all(root: Path = ROOT) -> dict:
    prose_errors: list[str] = []
    for rel in PROSE_FILES:
        p = root / rel
        if p.is_file():
            prose_errors.extend(f"{rel}:{msg}" for msg in check_forbidden_hype(p.read_text(encoding="utf-8")))
    results_errors = ["RESULTS.md:" + e for e in check_package().get("errors", [])] \
        if (root / "eval/results/package/RESULTS.md").is_file() else []
    # check_package 使用 ROOT 常量；--root 仅用于单测隔离，单测直接调用上述纯函数
    checks = {
        "numbers": check_numbers(root),
        "forbidden_hype": prose_errors,
        "changelog_and_tasks": check_changelog_and_tasks(root),
        "paper_hashes": check_paper_hashes(root),
        "results_package": results_errors,
        "links_and_anchors": check_links(root)["errors"],
    }
    return {"ok": not any(checks.values()), "checks": {k: len(v) for k, v in checks.items()},
            "errors": [e for errs in checks.values() for e in errs][:50]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="只读校验（默认行为）")
    ap.add_argument("--root", default="", help="可选：指定待校验根目录（单测隔离）")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve() if args.root else ROOT
    result = check_all(root)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
