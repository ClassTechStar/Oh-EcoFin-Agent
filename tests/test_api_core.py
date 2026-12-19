"""核心域路由表 wire_core（深度优化 §10.1）：依赖注入的接缝、生命周期、中间件顺序。

通用装配校验（纯函数、端点归属、可独立挂载、挂载顺序）见 tests/test_api_wiring.py。
"""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

import backend.app as app_module
from backend.api.core import CoreDeps, wire_core
from backend.api.routing import assemble, compose_lifespan
from backend.app import create_app
from backend.version import APP_VERSION
from scripts.verify_capability_matrix import hermetic_settings


def deps(clients: set[str] | None = None) -> CoreDeps:
    """与测试里替换 backend.app 同名对象等价的依赖：无密钥、可控的回环集合。"""
    scope = {"testclient"} if clients is None else clients
    return CoreDeps(
        load_key=lambda *args, **kwargs: "",
        missing_required_keys=lambda *args, **kwargs: [],
        loopback_clients=lambda: frozenset(scope),
    )


def test_loopback_clients_is_read_at_request_time(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    ctx = create_app(settings).state.ctx
    clients = {"testclient"}
    table = wire_core(ctx, settings, deps(clients))
    mounted = assemble(FastAPI(lifespan=compose_lifespan([table])), [table])
    with TestClient(mounted) as client:
        assert client.get("/api/update/status").status_code == 200
        clients.clear()  # 应用建好之后再改回环集合，路由按请求时的取值判定
        assert client.get("/api/update/status").status_code == 403


def test_create_app_keeps_the_backend_app_seam_for_loopback_clients(tmp_path, monkeypatch):
    """既有用例通过替换 backend.app.LOOPBACK_CLIENTS 来演练非回环客户端；拆分后这条接缝必须仍在。"""
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        assert client.get("/api/update/status").status_code == 200
        monkeypatch.setattr(app_module, "LOOPBACK_CLIENTS", frozenset({"127.0.0.1", "::1"}))
        assert client.get("/api/update/status").status_code == 403


def test_health_reports_missing_keys_through_injected_dep(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "missing_required_keys",
                        lambda *args, **kwargs: ["glm_key", "deepseek_key"])
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        body = client.get("/api/health").json()
    assert body["status"] == "degraded"
    assert body["missing_keys"] == ["glm_key", "deepseek_key"]
    assert body["version"] == APP_VERSION == app.version


def test_core_lifespan_starts_and_stops_the_snapshot(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    events: list[str] = []

    async def stop() -> None:
        events.append("stop")

    app.state.ctx.snapshot.start = lambda: events.append("start")
    app.state.ctx.snapshot.stop = stop
    with TestClient(app):
        assert events == ["start"]
    assert events == ["start", "stop"]


def test_access_control_sits_outside_cors(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    assert [item.cls for item in app.user_middleware] == [BaseHTTPMiddleware, CORSMiddleware]


def test_llm_bindings_list_tiers_without_leaking_keys(tmp_path, monkeypatch):
    settings = hermetic_settings(str(tmp_path))
    configured = {settings.llm.bindings()["primary"]["key_name"]}
    monkeypatch.setattr(app_module, "load_key",
                        lambda name, store=None: "sk-test-secret" if name in configured else "")
    with TestClient(create_app(settings)) as client:
        body = client.get("/api/llm/bindings").json()
    assert body["disclaimer"]
    assert {item["tier"] for item in body["bindings"]} == {"primary", "economy"}
    assert {item["tier"] for item in body["bindings"] if item["key_configured"]} == {"primary"}
    assert "sk-test-secret" not in json.dumps(body)  # 只报「是否已配置」，绝不回传密钥明文


def test_saving_a_key_the_store_rejects_is_400(tmp_path, monkeypatch):
    app = create_app(hermetic_settings(str(tmp_path)))

    def refuse(name, value):
        raise ValueError("加密不可用：主密钥缺失")

    monkeypatch.setattr(app.state.ctx.secret_store, "set_secret", refuse)
    with TestClient(app) as client:
        response = client.post("/api/settings/keys", json={"glm_key": "sk-abc"})
    assert response.status_code == 400 and response.json()["detail"] == "加密不可用：主密钥缺失"


def test_startup_survives_slow_data_and_a_failing_settlement_loop(tmp_path, monkeypatch):
    """非演示模式的启动：日历补抓排到后台，行情刷新超时照样放行，决策结算循环出错不中断。"""
    import backend.api.core as core
    import backend.memory.reflections as reflections

    monkeypatch.setattr(app_module, "load_key", lambda *args, **kwargs: "")
    monkeypatch.setattr(app_module, "missing_required_keys", lambda *args, **kwargs: [])
    settings = hermetic_settings(str(tmp_path))
    settings.app.demo_mode = False
    app = create_app(settings)
    ctx = app.state.ctx

    async def done(*args, **kwargs):
        return None

    async def hang(*args, **kwargs):
        await asyncio.sleep(30)

    calls: list[object] = []
    outcomes = iter((["d1"], RuntimeError("结算失败")))

    async def settle(*args, **kwargs):
        outcome = next(outcomes, [])
        calls.append(outcome)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(ctx.calendar, "refresh", done)
    monkeypatch.setattr(ctx.snapshot, "refresh_once", hang)
    monkeypatch.setattr(ctx.snapshot, "start", lambda: None)
    monkeypatch.setattr(reflections, "settle_pending", settle)
    # 行情刷新（20 s）与结算循环（30 min）两个等待都压到几十毫秒；只换 core 模块看到的名字
    fast = SimpleNamespace(**{name: value for name, value in vars(asyncio).items()
                              if not name.startswith("__")})
    fast.wait_for = lambda awaitable, timeout: asyncio.wait_for(awaitable, timeout=0.05)
    monkeypatch.setattr(core, "asyncio", fast)

    with TestClient(app) as client:
        body = client.get("/api/health").json()
        assert body["status"] == "ok" and body["demo_mode"] is False
        deadline = time.time() + 5
        while len(calls) < 3 and time.time() < deadline:  # 结算 → 报错 → 继续下一轮
            time.sleep(0.02)
        assert len(calls) >= 3
        assert client.get("/api/health").status_code == 200
