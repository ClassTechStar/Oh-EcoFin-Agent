"""核心域路由表 wire_core（深度优化 §10.1）：依赖注入的接缝、生命周期、中间件顺序。

通用装配校验（纯函数、端点归属、可独立挂载、挂载顺序）见 tests/test_api_wiring.py。
"""

from __future__ import annotations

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
