"""路由清单金样（深度优化 §10.1）：拆分 create_app 前后「方法 + 路径 + 端点名」集合逐一相等。"""

from __future__ import annotations

import json
import re
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from backend.api.routing import (
    STAGES,
    RouteTable,
    assemble,
    compose_lifespan,
    inventory_diff,
    middleware,
    resolving_route,
    route_inventory,
    sample_url,
    write_golden,
)
from backend.app import create_app
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests" / "golden" / "routes.json"
SETTINGS_VARIANTS = {
    "局域网模式": {"app.lan_mode": True},
    "关闭演示模式": {"app.demo_mode": False},
    "关闭沙箱": {"sandbox.enabled": False},
    "开启同花顺": {"hithink.enabled": True},
}


def api_routes(app: FastAPI) -> list[APIRoute]:
    return [route for route in app.routes if isinstance(route, APIRoute)]


def apply_overrides(settings, overrides: dict[str, object]) -> None:
    for dotted, value in overrides.items():
        owner, attr = dotted.rsplit(".", 1)
        setattr(getattr(settings, owner), attr, value)


@pytest.fixture(scope="module")
def golden() -> dict:
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> FastAPI:
    """真实应用（临时 DB + 临时数据目录，不读写仓库数据）。"""
    return create_app(hermetic_settings(str(tmp_path_factory.mktemp("route-contract"))))


# ---------- 金样契约 ----------


def test_route_inventory_matches_golden(app, golden):
    added, removed = inventory_diff(route_inventory(app), golden["routes"])
    assert not added and not removed, (
        f"路由清单与金样不一致——新增：{added}；缺失：{removed}。"
        "拆分 create_app 不得改变路由集合；路由是有意变更时，"
        "用 backend.api.routing.write_golden 重新生成金样，并在提交说明里写明原因。"
    )
    assert route_inventory(app) == golden["routes"]


def test_contract_detects_an_added_route(tmp_path, golden):
    app = create_app(hermetic_settings(str(tmp_path)))
    app.get("/api/extra")(lambda: {})
    added, removed = inventory_diff(route_inventory(app), golden["routes"])
    assert added == [{"path": "/api/extra", "methods": ["GET"], "name": "<lambda>"}]
    assert removed == []


def test_contract_detects_a_removed_route(tmp_path, golden):
    app = create_app(hermetic_settings(str(tmp_path)))
    app.router.routes[:] = [r for r in app.routes if getattr(r, "name", "") != "health"]
    added, removed = inventory_diff(route_inventory(app), golden["routes"])
    assert added == [] and removed == [{"path": "/api/health", "methods": ["GET"], "name": "health"}]


def test_golden_count_equals_api_routes_in_app(app, golden):
    assert golden["count"] == len(golden["routes"]) == len(api_routes(app))
    assert golden["count"] > 0


def test_golden_is_sorted_and_has_no_duplicates(golden):
    keys = [(row["path"], tuple(row["methods"])) for row in golden["routes"]]
    assert keys == sorted(keys)
    assert len(set(keys)) == len(keys)


def test_every_route_resolves_to_itself(app):
    """每条路由对「自己的」请求都是应用里的第一个完整匹配：不存在被遮蔽的路由，
    所以拆分后按域分表挂载（域间顺序会变）不会改变任何请求的实际处理方。"""
    shadowed = []
    for route in api_routes(app):
        for method in sorted(route.methods):
            if method != "HEAD" and resolving_route(app, method, sample_url(route)) is not route:
                shadowed.append((method, route.path))
    assert shadowed == []


def test_write_golden_reproduces_the_committed_file(app, tmp_path):
    out = tmp_path / "routes.json"
    write_golden(app, out)
    assert out.read_text(encoding="utf-8") == GOLDEN.read_text(encoding="utf-8")


@pytest.mark.parametrize("overrides", SETTINGS_VARIANTS.values(), ids=SETTINGS_VARIANTS)
def test_route_inventory_is_independent_of_settings(tmp_path, golden, overrides):
    settings = hermetic_settings(str(tmp_path))
    apply_overrides(settings, overrides)
    assert route_inventory(create_app(settings)) == golden["routes"]


def test_route_inventory_is_the_same_on_android(tmp_path, monkeypatch, golden):
    monkeypatch.setenv("FINAGENT_PLATFORM", "android")
    assert route_inventory(create_app(hermetic_settings(str(tmp_path)))) == golden["routes"]


# ---------- RouteTable / assemble ----------


def table(name: str, paths: list[str], **options) -> RouteTable:
    """一张测试用的路由表：每个路径一条 GET，端点名由路径得出。"""
    router = APIRouter()
    for path in paths:
        async def endpoint() -> dict:
            return {"table": name}

        endpoint.__name__ = "get_" + re.sub(r"[^a-zA-Z0-9_]", "_", path.strip("/"))
        router.get(path)(endpoint)
    return RouteTable(name, router, **options)


def test_assemble_mounts_routes_in_table_order():
    app = assemble(FastAPI(), [table("a", ["/a/1", "/a/2"]), table("b", ["/b"])])
    assert [(route.path, route.name) for route in api_routes(app)] == [
        ("/a/1", "get_a_1"), ("/a/2", "get_a_2"), ("/b", "get_b"),
    ]


def test_assemble_preserves_methods_and_endpoint_names():
    router = APIRouter()

    @router.post("/items/{item_id}")
    async def create_item(item_id: str) -> dict:
        return {"id": item_id}

    @router.get("/items/{item_id}", response_model=dict)
    async def read_item(item_id: str) -> dict:
        return {"id": item_id}

    app = assemble(FastAPI(), [RouteTable("items", router)])
    assert route_inventory(app) == [
        {"path": "/items/{item_id}", "methods": ["GET"], "name": "read_item"},
        {"path": "/items/{item_id}", "methods": ["POST"], "name": "create_item"},
    ]
    assert app.url_path_for("create_item", item_id="x") == "/items/x"


def test_assembled_routes_are_served_and_tables_can_be_empty():
    app = assemble(FastAPI(), [RouteTable("empty", APIRouter()), table("a", ["/a"])])
    with TestClient(app) as client:
        assert client.get("/a").json() == {"table": "a"}
        assert client.get("/missing").status_code == 404


def test_route_table_routes_lists_only_api_routes():
    router = APIRouter()
    router.get("/x")(lambda: {})
    router.add_api_websocket_route("/ws", lambda websocket: None)
    assert [route.path for route in RouteTable("t", router).routes] == ["/x"]


@pytest.mark.parametrize("stage", STAGES)
def test_route_table_accepts_known_stages(stage):
    assert RouteTable("t", APIRouter(), stage=stage).stage == stage


def test_route_table_rejects_unknown_stage():
    with pytest.raises(ValueError, match="未知的启动阶段 'later'"):
        RouteTable("t", APIRouter(), stage="later")


# ---------- 中间件 ----------


def test_middlewares_are_added_in_registration_order_and_outer_last():
    events = []

    def make(label: str):
        async def dispatch(request, call_next):
            events.append(f"{label}:before")
            response = await call_next(request)
            events.append(f"{label}:after")
            return response

        return dispatch

    middlewares = (middleware(BaseHTTPMiddleware, dispatch=make("first")),
                   middleware(BaseHTTPMiddleware, dispatch=make("second")))
    app = assemble(FastAPI(), [table("a", ["/a"]), RouteTable("mw", APIRouter(), middlewares=middlewares)])
    assert len(app.user_middleware) == 2
    with TestClient(app) as client:
        assert client.get("/a").status_code == 200
    # 登记顺序即 add_middleware 顺序；Starlette 后加的在栈的外层，所以 second 先于 first 执行
    assert events == ["second:before", "first:before", "first:after", "second:after"]


# ---------- lifespan ----------


def lifespan_table(name: str, events: list[str]) -> RouteTable:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        events.append(f"enter {name}")
        try:
            yield
        finally:
            events.append(f"exit {name}")

    return RouteTable(name, APIRouter(), lifespan=lifespan)


def test_compose_lifespan_enters_in_order_and_exits_in_reverse():
    events: list[str] = []
    tables = [
        lifespan_table("a", events),
        table("none", []),
        lifespan_table("c", events),
    ]
    app = FastAPI(lifespan=compose_lifespan(tables))
    with TestClient(app):
        assert events == ["enter a", "enter c"]
    assert events == ["enter a", "enter c", "exit c", "exit a"]


def test_compose_lifespan_works_without_any_lifespan():
    tables = [table("a", ["/a"])]
    app = assemble(FastAPI(lifespan=compose_lifespan(tables)), tables)
    with TestClient(app) as client:
        assert client.get("/a").json() == {"table": "a"}


# ---------- 样例 URL 与匹配 ----------


def test_sample_url_respects_path_converters():
    router = APIRouter()
    for path in ("/f/{name:path}", "/i/{n:int}", "/u/{id:uuid}", "/x/{id}"):
        router.get(path)(lambda: {})
    assert [sample_url(route) for route in router.routes] == [
        "/f/x1", "/i/1", "/u/00000000-0000-0000-0000-000000000000", "/x/x1",
    ]


def test_resolving_route_follows_first_full_match():
    app = assemble(FastAPI(), [table("a", ["/items/last", "/items/{item_id}"])])
    assert resolving_route(app, "GET", "/items/last").name == "get_items_last"
    assert resolving_route(app, "GET", "/items/other").name == "get_items__item_id_"
    assert resolving_route(app, "POST", "/items/last") is None
    assert resolving_route(app, "GET", "/nope") is None
