"""P0-3：评估器 --mock 网关的产物合法性与管线约定（零密钥、零网络）。"""

from __future__ import annotations

import asyncio
import json

from backend.tools.research import ResearchReport, cross_check_citations
from eval.run_ablation import MOCK_REPORT_ARGS, MockGateway


def test_mock_report_args_pass_schema_and_citation_check():
    report = ResearchReport(**MOCK_REPORT_ARGS)
    assert len(report.sections) >= 3
    assert len(report.citations) >= 4
    assert len(report.risk_disclosure) >= 40
    text = " ".join(section.text for section in report.sections)
    assert cross_check_citations(text, report.citations) == []


def test_mock_gateway_emits_report_tool_call_when_schema_available():
    gateway = MockGateway()
    tools = [{"type": "function", "function": {"name": "submit_research_report"}}]
    result = asyncio.run(
        gateway.chat([{"role": "user", "content": "分析 600519"}], tools=tools))
    assert result.tool_calls and result.tool_calls[0].name == "submit_research_report"
    assert json.loads(result.tool_calls[0].arguments)["meta"]["symbol"] == "600519"


def test_mock_gateway_judge_score_and_tool_bootstrap():
    gateway = MockGateway()
    judge = asyncio.run(gateway.simple([{"role": "user", "content": "评分"}], role="judge"))
    assert json.loads(judge)["score"] == 0.5

    tools = [{"type": "function", "function": {"name": "get_quote"}},
             {"type": "function", "function": {"name": "get_kline"}}]
    first = asyncio.run(
        gateway.chat([{"role": "user", "content": "600519 怎么样"}], tools=tools))
    assert {call.name for call in first.tool_calls} == {"get_quote", "get_kline"}

    # 已有工具结果 → 不再发工具调用，直接给最终文本（带演示标记）
    second = asyncio.run(gateway.chat([
        {"role": "user", "content": "600519 怎么样"},
        {"role": "tool", "content": "{}"},
    ], tools=tools))
    assert not second.tool_calls
    assert "演示" in second.text
