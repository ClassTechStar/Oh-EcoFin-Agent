"""各域路由表 wire_*（深度优化 §10.1）的通用装配校验：纯函数、端点归属、可独立挂载、挂载顺序。

每抽出一个域，就在 DOMAINS 里登记一项（装配函数 + 端点名顺序 + 一个无需引擎即可访问的探针路径）。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from backend.api import agent
from backend.api.advisor import wire_advisor
from backend.api.agent import wire_agent
from backend.api.audit import wire_audit
from backend.api.core import CoreDeps, wire_core
from backend.api.data import wire_data
from backend.api.documents import wire_documents
from backend.api.extraction import wire_extraction
from backend.api.llm import wire_llm
from backend.api.reports import wire_reports
from backend.api.routing import assemble
from backend.api.trading import wire_trading
from backend.app import create_app
from backend.config import Settings
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = json.loads((ROOT / "tests" / "golden" / "routes.json").read_text(encoding="utf-8"))

DOMAINS: dict[str, tuple[Callable, list[str], str]] = {
    "core": (
        lambda ctx, settings: wire_core(ctx, settings, CoreDeps(
            load_key=lambda *a, **k: "", missing_required_keys=lambda *a, **k: [],
            loopback_clients=lambda: frozenset({"testclient"}))),
        [
            "health", "capabilities", "mcp_connection", "diagnostics", "mcp_supervisor_status",
            "update_check", "update_apply", "update_status", "update_open",
            "create_session", "list_sessions", "get_messages",
            "llm_bindings", "secret_keys_status", "secret_keys_save",
        ],
        "/api/health",
    ),
    "llm": (
        lambda ctx, settings: wire_llm(ctx, settings, CoreDeps(
            load_key=lambda *a, **k: "", missing_required_keys=lambda *a, **k: [],
            loopback_clients=lambda: frozenset({"testclient"}))),
        ["health_checks", "llm_presets", "llm_test", "llm_config", "save_llm_config"],
        "/api/llm/presets",
    ),
    "data": (
        wire_data,
        [
            "catalog_search", "catalog_stats", "catalog_instrument", "catalog_import",
            "dataset_list", "dataset_upload", "dataset_detail", "dataset_versions",
            "dataset_profile",
            "query_tables", "run_query", "query_audit", "query_assist",
            "sandbox_status", "sandbox_run", "sandbox_runs", "sandbox_run_detail",
            "sandbox_run_file",
            "analysis_modules", "analysis_run",
            "weekly_demo_card", "data_source_degradation",
        ],
        "/api/analysis/modules",
    ),
    "documents": (
        wire_documents,
        ["document_list", "document_upload", "document_paste",
         "document_detail", "document_pages"],
        "/api/documents",
    ),
    "extraction": (
        wire_extraction,
        ["edit_candidate", "delete_candidate", "reextract_candidate",
         "extraction_limits", "extract", "list_candidates", "approve"],
        "/api/extraction/limits",
    ),
    "agent": (
        wire_agent,
        [
            "submit_feedback", "feedback_summary", "cost_summary",
            "memory_attribution_stats", "decisions_calendar", "decision_history",
            "chat_stream", "chat", "resume", "chat_step", "cost_preview",
            "debate_detail", "debate_resume",
            "trace_export",
            "create_research_job", "research_job_events", "cancel_research_job",
        ],
        "/api/feedback/summary",
    ),
    "trading": (
        wire_trading,
        [
            "signal_history", "signal_preview",
            "paper_quote", "paper_account", "paper_order", "paper_orders",
            "paper_risk_events", "paper_roll_day",
            "live_status", "live_enable", "live_probe",
        ],
        "/api/live/status",
    ),
    "advisor": (
        wire_advisor,
        [
            "risk_questions", "advisor_assess", "advisor_portfolio",
            "advisor_goal", "advisor_statement", "advisor_saved_profile",
            "advisor_portfolio_report",
            "strategy_recommend", "strategy_backtest", "signal_generate",
            "strategy_signal_history", "strategy_signal_mark_read",
            "advisor_backtest_four_charts",
        ],
        "/api/risk-questions",
    ),
    "reports": (
        lambda ctx, settings: wire_reports(ctx),
        ["list_reports", "compose_report", "get_report", "export_report", "rerun_report",
         "get_report_draft", "save_report_draft"],
        "/api/reports",
    ),
    "audit": (
        lambda ctx, settings: wire_audit(ctx),
        ["audit_reports", "audit_report_detail", "list_runs", "get_run"],
        "/api/runs",
    ),
}


@pytest.fixture()
def built(tmp_path) -> tuple[Settings, FastAPI]:
    settings = hermetic_settings(str(tmp_path))
    return settings, create_app(settings)


def names(routes) -> list[str]:
    return [route.name for route in routes if isinstance(route, APIRoute)]


@pytest.mark.parametrize("domain", DOMAINS)
def test_domain_table_is_repeatable_and_holds_no_global_state(built, domain):
    settings, app = built
    make, _, _ = DOMAINS[domain]
    first, second = make(app.state.ctx, settings), make(app.state.ctx, settings)
    assert first.name == second.name == domain
    assert first.router is not second.router and first.routes[0] is not second.routes[0]
    assert names(first.routes) == names(second.routes)


@pytest.mark.parametrize("domain", DOMAINS)
def test_domain_owns_exactly_its_routes_in_order(built, domain):
    settings, app = built
    make, expected, _ = DOMAINS[domain]
    rows = [{"path": r.path, "methods": sorted(r.methods), "name": r.name}
            for r in make(app.state.ctx, settings).routes]
    assert [row["name"] for row in rows] == expected
    assert all(row in GOLDEN["routes"] for row in rows), "域内路由须与拆分前的金样逐条相同"


@pytest.mark.parametrize("domain", DOMAINS)
def test_domain_table_mounts_on_its_own(built, domain):
    """只挂这一张表也能启动并响应（其他域的路由不在表内）。"""
    settings, app = built
    make, _, probe = DOMAINS[domain]
    table = make(app.state.ctx, settings)
    mounted = assemble(FastAPI(), [table])
    with TestClient(mounted) as client:
        assert client.get(probe).status_code == 200
        for other, (_, _, other_probe) in DOMAINS.items():
            if other != domain:
                assert client.get(other_probe).status_code == 404, f"{domain} 表里不应有 {other} 域的路由"


def test_create_app_mounts_domain_tables_in_order(built):
    settings, app = built
    mounted = names(app.routes)
    expected: list[str] = []
    for make, endpoints, _ in DOMAINS.values():
        assert names(make(app.state.ctx, settings).routes) == endpoints
        expected += endpoints
    assert mounted[:len(expected)] == expected, "各域路由表按登记顺序排在应用路由之前"
    assert len(set(mounted)) == len(mounted) == GOLDEN["count"], "其余路由随拆分进度逐域迁出，总数不变"


# ---------- 域内随路由迁走的常量与兼容接缝 ----------


def test_extract_symbol_is_re_exported_from_backend_app():
    """eval/run_ablation.py 与既有测试从 backend.app 导入 _extract_symbol；函数本体已随聊天入口迁入 agent。"""
    import backend.app as app_module

    assert app_module._extract_symbol is agent._extract_symbol
    assert agent._extract_symbol("怎么看 600519 和 000001") == "600519"


def test_chat_mode_keywords_unchanged_by_the_move():
    assert agent.DEBATE_KEYWORDS == (
        "值得买", "能不能买", "研判", "分析一下", "怎么看", "多空", "值得投资", "要不要买", "对比")
    assert agent.ADVISOR_KEYWORDS == ("测评", "风险等级", "投顾", "组合", "配置")
