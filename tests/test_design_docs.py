"""R2-S14-T02 五层设计文档、双决策树、离线架构图、paper 只读哈希与本地插件清单测试。"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

REQUIRED = (
    "docs/DESIGN.md", "docs/architecture.mmd", "docs/architecture.html",
    "docs/choosing-a-splitter.md", "docs/choosing-an-optimizer.md",
    "docs/USE_CASES.md", "docs/FAQ.md", "docs/SETUP.md", "docs/TUTORIAL.md",
    "docs/PROJECTS.md", "docs/resume-bullets.md",
    "paper/README.md", "paper/manifest.json",
    "paper/ROUND2_CALIBRATION.md", "paper/ROUND2_ABLATION.md",
    "marketplace.json", "skills/ohecofin/.claude-plugin/plugin.json",
)


def test_design_docs_and_plugin_manifests_exist():
    for rel in REQUIRED:
        p = ROOT / rel
        assert p.is_file() and p.stat().st_size > 100, f"缺少设计/治理文件: {rel}"


def test_design_five_layers_agent_roles_and_finrl_diff():
    text = (ROOT / "docs/DESIGN.md").read_text(encoding="utf-8")
    for layer in ("① 数据源", "② 数据工程", "③ 模型 / LLM", "④ 任务", "⑤ 应用"):
        assert layer in text
    assert "依赖方向铁律" in text and "extensive yet extensible" in text
    for role in ("风险 Agent", "配置 Agent", "行情 Agent", "收益 Agent", "合规 Agent", "总结 Agent"):
        assert role in text
    assert "FinRL-X 与 FinRL 差异对照" in text and "不把 DRL 训练纳入课堂主线" in text
    assert "[architecture.mmd](architecture.mmd)" in text and "[architecture.html](architecture.html)" in text
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "](docs/architecture.mmd)" in readme and "](docs/architecture.html)" in readme


def test_two_decision_trees_have_complete_mermaid_branches():
    splitter = (ROOT / "docs/choosing-a-splitter.md").read_text(encoding="utf-8")
    optimizer = (ROOT / "docs/choosing-an-optimizer.md").read_text(encoding="utf-8")
    for name, text in (("splitter", splitter), ("optimizer", optimizer)):
        blocks = re.findall(r"```mermaid\n(.*?)```", text, re.S)
        assert blocks, f"{name} 缺少 Mermaid 决策树"
        assert "flowchart" in blocks[0] and "-->" in blocks[0]
    for kw in ("PurgedGroupKFold", "PurgedKFold", "WalkForward", "CPCV", "purge", "embargo"):
        assert kw in splitter
    for kw in ("max_sharpe", "min_volatility", "min_turnover", "max_assets",
               "cvar", "bl", "hrp", "herc", "R1", "R5"):
        assert kw in optimizer


def test_architecture_html_is_fully_offline_no_external_cdn():
    html = (ROOT / "docs/architecture.html").read_text(encoding="utf-8")
    assert "<svg" in html and "viewBox" in html
    assert "<script" not in html and "<link" not in html
    assert "http://" not in html and "https://" not in html
    for layer in ("① 数据源", "② 数据工程", "③ 模型 / LLM", "④ 任务", "⑤ 应用"):
        assert layer in html
    mmd = (ROOT / "docs/architecture.mmd").read_text(encoding="utf-8")
    assert "flowchart LR" in mmd and "L1 --> L2 --> L3 --> L4 --> L5" in mmd


def test_paper_manifest_hashes_freeze_all_readonly_products():
    manifest = json.loads((ROOT / "paper/manifest.json").read_text(encoding="utf-8"))
    paper = ROOT / "paper"
    actual_files = sorted(p.name for p in paper.iterdir() if p.is_file() and p.name != "manifest.json")
    assert manifest["read_only"] is True and "不随库改动编辑" in manifest["note"]
    assert sorted(manifest["files"].keys()) == actual_files
    for name, info in manifest["files"].items():
        blob = (paper / name).read_bytes()
        assert hashlib.sha256(blob).hexdigest() == info["sha256"], f"paper 文件被篡改: {name}"
        assert len(blob) == info["bytes"]
    # 篡改模拟必须在内存中检出哈希不一致（不修改磁盘只读产物）
    tampered = (paper / "ROUND2_CALIBRATION.md").read_bytes() + b"tampered"
    assert hashlib.sha256(tampered).hexdigest() != manifest["files"]["ROUND2_CALIBRATION.md"]["sha256"]
    assert "不随库改动编辑" in (paper / "README.md").read_text(encoding="utf-8")


def test_local_marketplace_json_valid_without_remote_execution():
    market = json.loads((ROOT / "marketplace.json").read_text(encoding="utf-8"))
    plugin = json.loads((ROOT / "skills/ohecofin/.claude-plugin/plugin.json").read_text(encoding="utf-8"))
    assert market["metadata"]["listed"] is False and plugin["marketplace"]["listed"] is False
    assert "未上架公共市场" in market["metadata"]["description"]
    assert "未上架公共市场" in plugin["description"]
    assert market["plugins"] and market["plugins"][0]["name"] == plugin["name"]
    assert (ROOT / market["plugins"][0]["source"]).is_dir()
    for skill in plugin["skills"]:
        assert (ROOT / "skills/ohecofin" / skill).is_file()
    # 不含远程脚本自动执行或外部命令下载字段
    dump = json.dumps([market, plugin], ensure_ascii=False).lower()
    for forbidden in ("curl ", "wget ", "powershell -", "bash -c", "https://", "http://"):
        assert forbidden not in dump
    assert plugin["commands"] == [] and plugin["agents"] == [] and plugin["hooks"] == {}


def test_supporting_docs_evidence_and_numbered_tutorial():
    cases = (ROOT / "docs/USE_CASES.md").read_text(encoding="utf-8")
    faq = (ROOT / "docs/FAQ.md").read_text(encoding="utf-8")
    setup = (ROOT / "docs/SETUP.md").read_text(encoding="utf-8")
    tut = (ROOT / "docs/TUTORIAL.md").read_text(encoding="utf-8")
    projects = (ROOT / "docs/PROJECTS.md").read_text(encoding="utf-8")
    bullets = (ROOT / "docs/resume-bullets.md").read_text(encoding="utf-8")

    assert "Papers / Publications 参考文献表" in cases and "FinGPT" in cases and "qlib" in cases
    assert "classroom" in cases and "research" in cases and "offline" in cases and "low_end" in cases and "compliance" in cases
    assert "Q1：" in faq and "Q12：" in faq and "needs your API key" in faq
    assert "python -m venv .venv" in setup and "tools/prose_gate.py" in setup
    assert "2026 Tutorial" in tut
    steps = re.findall(r"^## Step (\d+)：", tut, flags=re.MULTILINE)
    assert [int(x) for x in steps] == list(range(1, 8))
    assert "子项目映射" in projects and "未上架公共市场" in (ROOT / "README.md").read_text(encoding="utf-8")
    for evidence in ("docs/reports/round2-s8-tests.json", "backend/quant/risk_bands.json",
                     "eval/results/public_ts_golden.json", "eval/results/qrun_perf_50k.json"):
        assert evidence in bullets and (ROOT / evidence).is_file()
