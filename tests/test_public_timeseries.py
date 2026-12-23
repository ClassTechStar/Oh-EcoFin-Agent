"""S2 §7 公开时序金样真实性、离线无网络、可复现与 S2 文档契约测试。"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pandas as pd
import pytest

from scripts import run_public_ts_golden as golden
from scripts.fetch_public_timeseries import DEFAULT_CSV, DEFAULT_META, check_fixture

ROOT = Path(__file__).resolve().parent.parent


def test_public_csv_metadata_hash_span_and_ohlc():
    ok, msg = check_fixture(DEFAULT_CSV, DEFAULT_META)
    assert ok, msg
    meta = json.loads(DEFAULT_META.read_text(encoding="utf-8"))
    assert meta["symbol"] == "000300" and meta["rows"] >= 2400
    assert meta["source_provider"] and len(meta["source_urls"]) == 4
    df = pd.read_csv(DEFAULT_CSV)
    assert df["date"].is_unique
    assert (df["high"] >= df["close"]).all() and (df["low"] <= df["close"]).all()


def test_public_golden_json_executed_true_and_required_metrics():
    data = json.loads((ROOT / "eval/results/public_ts_golden.json").read_text(encoding="utf-8"))
    assert data["executed"] is True and data["reason"]
    assert data["n_folds"] == 4 and data["n_trials"] > 1
    assert data["purge_bars"] == 5 and data["embargo_bars"] == 5
    assert 0.0 <= data["psr"] <= 1.0 and 0.0 <= data["dsr"] <= 1.0
    lo, hi = data["oos_sharpe_ci"]
    assert lo <= hi
    assert all(row["executed"] is True for row in data["results_table"])
    assert "identity_baseline_no_model" in data["cpcv_benchmark_distribution"]["mode"]


def test_offline_golden_never_touches_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("离线金样禁止发起任何网络请求")

    monkeypatch.setattr(httpx.Client, "request", forbidden)
    monkeypatch.setattr("socket.socket", forbidden)
    result = golden.run_golden()
    assert result["executed"] is True and result["n_folds"] == 4


def test_public_golden_check_cli_reproduces():
    assert golden.main(["--check"]) == 0


@pytest.mark.parametrize("rel", [
    "docs/common-mistakes.md", "docs/choosing-a-splitter.md", "skills/ohecofin/SKILL.md",
])
def test_markdown_python_blocks_execute_in_fresh_process(rel):
    import subprocess
    import sys

    text = (ROOT / rel).read_text(encoding="utf-8")
    blocks = []
    inside = False
    buf: list[str] = []
    for line in text.splitlines():
        if line.strip().startswith("```"):
            if inside and line.strip() == "```":
                blocks.append("\n".join(buf))
                buf = []
                inside = False
            elif not inside and line.strip() == "```python":
                inside = True
            else:
                inside = False
            continue
        if inside:
            buf.append(line)
    assert blocks, f"{rel} 应包含可执行 Python 代码块"
    for index, code in enumerate(blocks):
        proc = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                              capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, f"{rel} block #{index} 失败:\n{proc.stderr}"


def test_docs_cover_exact_8_mistakes_and_4_splitter_mappings():
    mistakes = (ROOT / "docs/common-mistakes.md").read_text(encoding="utf-8")
    for phrase in ("泄漏 join", "未来函数", "标签重叠", "多重检验", "过拟合折数",
                   "忽略交易成本", "样本内选参", "种子不固定"):
        assert phrase in mistakes, phrase
    choosing = (ROOT / "docs/choosing-a-splitter.md").read_text(encoding="utf-8")
    for phrase in ("单标的", "多标的按时间分组", "滚动上线", "要分布",
                   "PurgedKFold", "PurgedGroupKFold", "WalkForward", "CPCV"):
        assert phrase in choosing
    skill = (ROOT / "skills/ohecofin/SKILL.md").read_text(encoding="utf-8")
    assert "purged" in skill.lower() and "evaluation_times" in skill
