"""装配注册表与分步构建的 AppContext（深度优化 §10.1、§5.3）：域的顺序、启动阶段标注、分段挂载钩子。"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute

import backend.app as app_module
from backend.api.core import CoreDeps
from backend.api.registry import build_tables, mounted_domains
from backend.api.routing import ANALYSIS, DEMO, STAGES, assemble, tables_up_to
from backend.app import AppContext, create_app
from scripts.verify_capability_matrix import hermetic_settings

DOMAIN_ORDER = [
    ("core", DEMO), ("llm", DEMO), ("data", ANALYSIS), ("documents", ANALYSIS),
    ("extraction", ANALYSIS), ("agent", "agent"), ("trading", ANALYSIS),
    ("advisor", ANALYSIS), ("reports", ANALYSIS), ("audit", ANALYSIS),
]
NO_KEY_DEPS = CoreDeps(
    load_key=lambda *args, **kwargs: "",
    missing_required_keys=lambda *args, **kwargs: [],
    loopback_clients=lambda: frozenset({"testclient"}),
)


def route_paths(app: FastAPI) -> list[str]:
    return [route.path for route in app.routes if isinstance(route, APIRoute)]


@pytest.fixture()
def tables(tmp_path) -> list:
    return create_app(hermetic_settings(str(tmp_path))).state.tables


def test_registry_order_and_stages(tables):
    assert [(table.name, table.stage) for table in tables] == DOMAIN_ORDER
    assert mounted_domains(tables) == dict(DOMAIN_ORDER)


def test_registry_builds_the_same_tables_create_app_mounts(tmp_path, tables):
    app = create_app(hermetic_settings(str(tmp_path)))
    rebuilt = build_tables(app.state.ctx, app.state.ctx.settings, NO_KEY_DEPS)
    assert [(t.name, t.stage, [r.name for r in t.routes]) for t in rebuilt] == [
        (t.name, t.stage, [r.name for r in t.routes]) for t in tables]
    assert route_paths(app) == [route.path for t in tables for route in t.routes], "应用路由即注册表按序展开"


def test_mounted_domains_rejects_duplicate_names(tables):
    with pytest.raises(ValueError, match="域名重复：core"):
        mounted_domains([*tables, tables[0]])


@pytest.mark.parametrize(("upto", "expected"), [
    (DEMO, ["core", "llm"]),
    (ANALYSIS, ["core", "llm", "data", "documents", "extraction",
                "trading", "advisor", "reports", "audit"]),
    ("agent", ["core", "llm", "data", "documents", "extraction", "agent",
               "trading", "advisor", "reports", "audit"]),
])
def test_tables_up_to_filters_by_stage_and_keeps_order(tables, upto, expected):
    assert [table.name for table in tables_up_to(tables, upto)] == expected


def test_stage_reached_validates_stage_names():
    from backend.api.routing import stage_reached

    assert stage_reached(DEMO, "agent") and not stage_reached("agent", DEMO)
    with pytest.raises(ValueError, match="未知的启动阶段"):
        stage_reached("later", DEMO)
    assert STAGES == (DEMO, ANALYSIS, "agent")


@pytest.mark.parametrize("upto", STAGES)
def test_assembling_up_to_a_stage_mounts_exactly_its_tables(tables, upto):
    """分段挂载：只挂启动阶段不晚于 upto 的表，得到的路由正好是这些表的展开。"""
    selected = tables_up_to(tables, upto)
    mounted = assemble(FastAPI(), selected)
    assert route_paths(mounted) == [route.path for table in selected for route in table.routes]


# ---------- AppContext 分步构建 ----------

SLOTS = {
    "core": ["db", "adb", "calendar", "hub", "secret_store", "updater"],
    "data": ["data_provider", "snapshot", "precompute", "hithink_provider", "market", "sessions",
             "decisions", "optimizer", "catalog", "datasets", "documents", "query", "analysis",
             "audit", "reports", "sandbox", "data_tools"],
    "execution": ["signal_store", "broker", "exec_store", "router", "paper_open_equity",
                  "live_gateway", "registry", "run_store", "tool_store"],
}
AGENT_SLOTS = ["advisor", "search", "gateway", "react", "debate", "ask_manager"]


def test_context_builds_every_domain_and_leaves_agent_slots_for_wire(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "load_key", lambda *args, **kwargs: "")
    ctx = AppContext(hermetic_settings(str(tmp_path)))
    for names in SLOTS.values():
        assert all(hasattr(ctx, name) for name in names), names
    assert ctx.lan_token == "" and ctx.live_connected is False
    assert all(getattr(ctx, name) is None for name in AGENT_SLOTS), "智能体域在 wire() 之前保持为空"
    assert ctx.registry.names() == []

    ctx.wire()
    assert all(getattr(ctx, name) is not None for name in AGENT_SLOTS)
    assert ctx.registry.names(), "wire() 之后工具注册表非空"
    assert ctx.precompute._kline_fetcher == ctx.market.get_kline_raw, "快照预计算的取数接到行情工具"


def test_android_build_forces_the_sandbox_off(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "load_key", lambda *args, **kwargs: "")
    monkeypatch.setenv("FINAGENT_PLATFORM", "android")
    settings = hermetic_settings(str(tmp_path))
    settings.sandbox.enabled = True
    AppContext(settings)
    assert settings.sandbox.enabled is False


def test_tushare_token_resolution_order(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "load_key", lambda name, store=None: f"keyring:{name}")
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
    settings = hermetic_settings(str(tmp_path))
    ctx = AppContext(settings)
    assert ctx._tushare_token() == "keyring:tushare_token"

    monkeypatch.setenv("TUSHARE_TOKEN", "env-token")
    assert ctx._tushare_token() == "keyring:tushare_token", "密钥库优先于兼容环境变量"
    monkeypatch.setattr(app_module, "load_key", lambda name, store=None: "")
    assert ctx._tushare_token() == "env-token"

    settings.data.tushare_token = " from-config "
    assert ctx._tushare_token() == "from-config", "配置里的值优先于一切"
