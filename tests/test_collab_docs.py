"""R2-S14-T01 协作根文档、llms 同步、云厂商表、英文 README 与安全边界测试。"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from backend.engine.presets import PRESETS
from scripts.sync_llms_docs import CLOUD_END, CLOUD_START

ROOT = Path(__file__).resolve().parent.parent
ROOT_DOCS = ("AGENTS.md", "llms.txt", "llms-full.txt", "SECURITY.md", "README.en.md", "README.md")


def test_root_collaboration_docs_exist_and_interlink():
    for name in ROOT_DOCS:
        assert (ROOT / name).is_file() and (ROOT / name).stat().st_size > 500, f"缺少根文档: {name}"
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    en = (ROOT / "README.en.md").read_text(encoding="utf-8")
    assert "SECURITY.md" in agents and "AGENTS.md" in en and "README.md" in en
    assert ".venv" in agents and "run_pytest_gate.py" in agents and "ruff check" in agents
    assert "npm run build" in agents and "prose_gate" in agents
    assert "改数据必跑" in agents and "公开 API 钉子规则" in agents and "文档代码块可执行规则" in agents


def test_sync_llms_docs_check_byte_identical_and_preset_table_matches_code():
    p = subprocess.run([sys.executable, "scripts/sync_llms_docs.py", "--check"],
                       cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["ok"] is True and out["mismatched"] == [] and out["presets"] == len(PRESETS)

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    block = readme.split(CLOUD_START, 1)[1].split(CLOUD_END, 1)[0]
    rows = [ln for ln in block.strip().splitlines() if ln.startswith("| `")]
    assert len(rows) == len(PRESETS) == 5
    for preset in PRESETS:
        assert any(f"`{preset.id}`" in r and preset.label in r for r in rows)

    llms = (ROOT / "llms.txt").read_text(encoding="utf-8")
    full = (ROOT / "llms-full.txt").read_text(encoding="utf-8")
    assert "## 公开 API 摘要" in llms and "106 条路由" in llms
    assert len(full) > len(llms) and "常见错误与避坑" in full and "技能工作规范" in full
    assert "PROMISE_PHRASES" not in full and "保证收益" in full  # 合规词表来源常量已展开为可读文本


def test_readme_en_exactly_six_main_sections_and_consistent_scope():
    text = (ROOT / "README.en.md").read_text(encoding="utf-8")
    headings = re.findall(r"^## .+$", text, flags=re.MULTILINE)
    assert len(headings) == 6, f"英文 README 主章节须恰为 6 个: {headings}"
    assert any("Quick Start" in h for h in headings)
    assert any("Workflow" in h for h in headings)
    assert any("Configuration" in h for h in headings)
    assert any("Data" in h for h in headings)
    assert any("Red Lines" in h for h in headings)
    assert any("Troubleshooting" in h for h in headings)
    for phrase in ("v1.1.6", "NOT investment advice", "live_enabled=False",
                   "10 built-in read-only tools", "DEMO", "G1–G5"):
        assert phrase in text, f"英文 README 缺少与中文口径一致的关键表述: {phrase}"


def test_readme_five_disclaimers_iron_rule_mermaid_and_base_models():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "### 五项具体免责声明（置顶）" in readme
    for keyword in ("无持牌资质", "适当性边界", "审计留痕", "授权行情", "本地监管"):
        assert f"**{keyword}**" in readme
    assert "LLM 只决定调用哪个确定性工具并解释结果" in readme
    assert "```mermaid" in readme and "flowchart LR" in readme
    assert "Open-Source Base Model 参考表" in readme and "未接入、未评测" in readme


@pytest.mark.parametrize("name", ["AGENTS.md", "SECURITY.md", "README.en.md", "README.md"])
def test_collab_docs_contain_no_real_secrets_or_internal_addresses(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    assert not re.search(r"sk-[A-Za-z0-9]{20,}", text), f"{name} 含疑似真实密钥"
    assert not re.search(r"FINAGENT_[A-Z]+_KEY\s*=\s*[A-Za-z0-9_\-]{16,}", text)
    assert "192.168." not in text and "10.0.0." not in text


def test_security_doc_threat_model_and_private_disclosure():
    text = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    for item in ("提示注入", "SSRF", "文件上传", "SQL", "沙箱", "凭据", "实盘双保险",
                 "MCP", "供应链", "公式注入", "绝对安全", "Security Advisory"):
        assert item in text
    assert "不构成“绝对安全”承诺" in text
    assert "请勿在公开 Issue" in text
