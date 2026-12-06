"""同花顺集成在应用装配层的开关与工具注册测试。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.integrations.hithink import client as hithink_client

HITHINK_TOOLS = {
    "hithink_market",
    "hithink_financials",
    "hithink_fund",
    "hithink_derivatives",
    "hithink_special",
    "hithink_news",
}


@pytest.fixture(autouse=True)
def _reset_hithink_client():
    hithink_client.reset()
    yield
    hithink_client.reset()


def _settings(tmp_path, *, enabled: bool) -> Settings:
    s = Settings(db_path=str(tmp_path / "hithink_app.db"))
    s.app.demo_mode = True
    s.hithink.enabled = enabled
    s.hithink.api_key = "test-key" if enabled else ""
    return s


def test_hithink_disabled_by_default(tmp_path):
    s = _settings(tmp_path, enabled=False)
    with TestClient(create_app(s)) as client:
        ctx = client.app.state.ctx
        assert ctx.hithink_tools is None
        assert not (HITHINK_TOOLS & set(ctx.registry.names()))


def test_hithink_enabled_registers_six_tools(tmp_path):
    s = _settings(tmp_path, enabled=True)
    with TestClient(create_app(s)) as client:
        ctx = client.app.state.ctx
        assert ctx.hithink_tools is not None
        assert ctx.hithink_provider is not None
        assert ctx.market.hithink is ctx.hithink_provider
        names = set(ctx.registry.names())
        assert names >= HITHINK_TOOLS
        schema_names = {item["function"]["name"] for item in ctx.registry.schemas()}
        assert schema_names >= HITHINK_TOOLS
        # 资讯类保持串行，避免三端/多源同时打上游
        assert "hithink_news" not in ctx.registry.parallel_safe_names()


def test_hithink_settings_env(monkeypatch):
    monkeypatch.setenv("FINAGENT_HITHINK__ENABLED", "true")
    monkeypatch.setenv("FINAGENT_HITHINK__API_KEY", "env-key")
    s = Settings()
    assert s.hithink.enabled is True
    assert s.hithink.api_key == "env-key"
