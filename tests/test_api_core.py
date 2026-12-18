"""核心域路由表 wire_core（深度优化 §10.1）：纯函数装配、依赖注入的接缝、可独立挂载。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

import backend.app as app_module
from backend.api.core import CoreDeps, wire_core
from backend.api.routing import assemble, compose_lifespan
from backend.app import create_app
from backend.config import Settings
from backend.version import APP_VERSION
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent
CORE_ENDPOINTS = [
    "health", "capabilities",
    "update_check", "update_apply", "update_status", "update_open",
    "create_session", "list_sessions", "get_messages",
    "llm_bindings", "secret_keys_status", "secret_keys_save",
]


def deps(clients: set[str] | None = None) -> CoreDeps:
    """与测试里替换 backend.app 同名对象等价的依赖：无密钥、可控的回环集合。"""
    scope = {"testclient"} if clients is None else clients
    return CoreDeps(
        load_key=lambda *args, **kwargs: "",
        missing_required_keys=lambda *args, **kwargs: [],
        loopback_clients=lambda: frozenset(scope),
    )


@pytest.fixture()
def built(tmp_path) -> tuple[Settings, FastAPI]:
    settings = hermetic_settings(str(tmp_path))
    return settings, create_app(settings)


def test_wire_core_is_repeatable_and_holds_no_global_state(built):
    settings, app = built
    first = wire_core(app.state.ctx, settings, deps())
    second = wire_core(app.state.ctx, settings, deps())
    assert first.name == "core" and first.stage == "demo"
    assert len(first.middlewares) == 2 and first.lifespan is not None
    assert first is not second and first.router is not second.router
    assert first.routes[0] is not second.routes[0]
    assert [route.name for route in first.routes] == [route.name for route in second.routes]


def test_wire_core_owns_exactly_the_core_routes_in_order(built, golden):
    settings, app = built
    rows = [{"path": r.path, "methods": sorted(r.methods), "name": r.name}
            for r in wire_core(app.state.ctx, settings, deps()).routes]
    assert [row["name"] for row in rows] == CORE_ENDPOINTS
    assert all(row in golden["routes"] for row in rows), "迁入的路由须与拆分前的金样逐条相同"


def test_core_table_mounts_on_its_own(built):
    settings, app = built
    table = wire_core(app.state.ctx, settings, deps())
    mounted = assemble(FastAPI(lifespan=compose_lifespan([table])), [table])
    with TestClient(mounted) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/capabilities").status_code == 200
        assert client.get("/api/feedback").status_code == 404, "其他域的路由不在核心表里"


def test_loopback_clients_is_read_at_request_time(built):
    settings, app = built
    clients = {"testclient"}
    table = wire_core(app.state.ctx, settings, deps(clients))
    mounted = assemble(FastAPI(lifespan=compose_lifespan([table])), [table])
    with TestClient(mounted) as client:
        assert client.get("/api/update/status").status_code == 200
        clients.clear()  # 应用建好之后再改回环集合，路由按请求时的取值判定
        assert client.get("/api/update/status").status_code == 403


def test_create_app_keeps_the_backend_app_seam_for_loopback_clients(built, monkeypatch):
    """既有用例通过替换 backend.app.LOOPBACK_CLIENTS 来演练非回环客户端；拆分后这条接缝必须仍在。"""
    _, app = built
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


def test_core_lifespan_starts_and_stops_the_snapshot(built):
    _, app = built
    events: list[str] = []

    async def stop() -> None:
        events.append("stop")

    app.state.ctx.snapshot.start = lambda: events.append("start")
    app.state.ctx.snapshot.stop = stop
    with TestClient(app):
        assert events == ["start"]
    assert events == ["start", "stop"]


def test_access_control_sits_outside_cors(built):
    _, app = built
    assert [item.cls for item in app.user_middleware] == [BaseHTTPMiddleware, CORSMiddleware]


@pytest.fixture(scope="module")
def golden() -> dict:
    import json

    return json.loads((ROOT / "tests" / "golden" / "routes.json").read_text(encoding="utf-8"))
