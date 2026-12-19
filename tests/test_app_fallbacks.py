"""S1-T16：装配降级与内置工具兜底分支（迷你目录 / 实盘通道 / 搜索 / 沙箱 / 挂起提问）。"""

from __future__ import annotations

import asyncio
import json

from fastapi.testclient import TestClient

import backend.app as app_module
from backend.app import create_app
from backend.sandbox.models import SandboxError
from scripts.verify_capability_matrix import hermetic_settings


def test_mini_catalog_import_failure_does_not_block_startup(tmp_path, monkeypatch):
    def broken_seed():
        raise RuntimeError("目录种子损坏")

    monkeypatch.setattr(app_module, "load_mini_catalog", broken_seed)
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
    assert app.state.ctx.catalog.count() == 0


def test_live_gateway_failure_keeps_live_disabled(tmp_path, monkeypatch):
    def broken_gateway(settings):
        raise RuntimeError("实盘通道不可用")

    monkeypatch.setattr(app_module, "build_live_gateway", broken_gateway)
    app = create_app(hermetic_settings(str(tmp_path)))
    assert app.state.ctx.live_connected is False
    assert app.state.ctx.live_gateway is None


def test_search_news_tool_delegates_to_search_service(tmp_path, monkeypatch):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app):
        ctx = app.state.ctx
        calls: dict = {}

        async def fake_search(query, symbol="", hours=None, count=10):
            calls.update(query=query, symbol=symbol, hours=hours, count=count)
            return {"ok": True, "items": []}

        monkeypatch.setattr(ctx.search, "search_news", fake_search)
        result = asyncio.run(ctx.registry.execute(
            "search_news", json.dumps({"query": "贵州茅台", "symbol": "600519"})))
    assert result["ok"] is True
    assert calls == {"query": "贵州茅台", "symbol": "600519", "hours": None, "count": 10}


def test_ask_risk_stub_refuses_direct_execution(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app):
        ctx = app.state.ctx
        result = asyncio.run(ctx.registry.execute(
            "ask_risk_question",
            json.dumps({"question": "风险偏好？", "options": ["保守", "激进"]})))
    assert result["ok"] is False
    assert "引擎拦截" in result["error"]


def test_sandbox_tool_maps_success_and_failure(tmp_path, monkeypatch):
    settings = hermetic_settings(str(tmp_path))
    settings.sandbox.enabled = True
    app = create_app(settings)
    with TestClient(app):
        ctx = app.state.ctx
        assert ctx.registry.get("run_sandbox_code") is not None

        def ok_run(code, dataset_ids):
            return {"status": "ok", "run_id": "sb-1", "result": {"x": 1},
                    "stdout": "hi", "stderr": "", "error": "",
                    "files": [], "datasets": dataset_ids}

        monkeypatch.setattr(ctx.sandbox, "run", ok_run)
        ok = asyncio.run(ctx.registry.execute(
            "run_sandbox_code", json.dumps({"code": "result = {'x': 1}"})))
        assert ok["ok"] is True and ok["run_id"] == "sb-1"
        assert ok["hint"]

        def bad_run(code, dataset_ids):
            raise SandboxError("禁止网络", code="sandbox_rejected", hint="去掉网络调用")

        monkeypatch.setattr(ctx.sandbox, "run", bad_run)
        bad = asyncio.run(ctx.registry.execute(
            "run_sandbox_code", json.dumps({"code": "import socket"})))
    assert bad["ok"] is False
    assert bad["code"] == "sandbox_rejected"
    assert bad["hint"] == "去掉网络调用"
