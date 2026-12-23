"""路由表基础设施（深度优化 §10.1）：wire_* 产出路由表，assemble 只做挂载。

拆分 `backend/app.py::create_app` 的约定：
- 每个域一个 `wire_*(ctx, …)`：纯函数，只依赖传入的参数，返回一张 `RouteTable`
  （`APIRouter` 收集该域的路由，可附带中间件、lifespan 与启动阶段标注），不碰全局；
- `assemble(app, tables)` 把各张表按顺序挂到应用上，自己不含任何业务逻辑；
- `route_inventory(app)` 导出「方法 + 路径 + 端点名」清单；`tests/golden/routes.json` 是拆分前的金样，
  由契约测试守护拆分前后逐一相等。
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.routing import Match
from starlette.types import ASGIApp

#: 启动阶段（方案 §5.3 冷启动分段）：demo 先可用，其次 analysis，最后 agent
DEMO, ANALYSIS, AGENT = STAGES = ("demo", "analysis", "agent")

#: 一张表的 lifespan：接收应用，产出一个异步上下文；进入即启动，退出即收尾
Lifespan = Callable[[FastAPI], AsyncIterator[None]]


@dataclass(frozen=True)
class Middleware:
    """一条中间件登记：挂载时执行 `app.add_middleware(middleware, *args, **kwargs)`。"""

    middleware: type[ASGIApp]
    args: tuple[Any, ...] = ()
    kwargs: dict[str, Any] = field(default_factory=dict)


def middleware(middleware: type[ASGIApp], *args: Any, **kwargs: Any) -> Middleware:
    """登记一条中间件，写法与 `app.add_middleware` 一致，如 `middleware(CORSMiddleware, allow_origins=[…])`。"""
    return Middleware(middleware, args, kwargs)


@dataclass(frozen=True)
class RouteTable:
    """一条 wire_* 的产物：该域的路由 + 可选的中间件 / lifespan + 启动阶段。"""

    name: str
    router: APIRouter
    stage: str = STAGES[0]
    middlewares: tuple[Middleware, ...] = ()
    lifespan: Lifespan | None = None

    def __post_init__(self) -> None:
        if self.stage not in STAGES:
            raise ValueError(f"未知的启动阶段 {self.stage!r}，可选：{' / '.join(STAGES)}")

    @property
    def routes(self) -> list[APIRoute]:
        return [route for route in self.router.routes if isinstance(route, APIRoute)]


def assemble(app: FastAPI, tables: Sequence[RouteTable]) -> FastAPI:
    """把路由表挂到应用上：先按顺序挂路由，再按登记顺序加中间件（Starlette 语义：后加的在栈的外层）。"""
    for table in tables:
        app.include_router(table.router)
    for table in tables:
        for item in table.middlewares:
            app.add_middleware(item.middleware, *item.args, **item.kwargs)
    return app


def _json_safe_value(value: Any, depth: int = 0) -> Any:
    """把验证错误详情中的 NaN/inf/异常对象转为可 JSON 序列化值（默认 handler 会被 NaN 弄崩）。"""
    if depth > 8:
        return str(value)
    if isinstance(value, bool) or value is None or isinstance(value, (str, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, dict):
        return {str(k): _json_safe_value(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe_value(v, depth + 1) for v in value[:50]]
    return str(value)


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """返回与 FastAPI 默认结构一致的 422 {"detail": [...]}，但对 NaN/inf 不崩为 500。"""
    _ = request
    return JSONResponse(status_code=422, content={"detail": _json_safe_value(exc.errors())})


def compose_lifespan(tables: Sequence[RouteTable]) -> Callable[[FastAPI], AsyncIterator[None]]:
    """把各张表的 lifespan 串成应用的 lifespan：按表的顺序进入，逆序退出；没有 lifespan 的表跳过。"""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            for table in tables:
                if table.lifespan is not None:
                    await stack.enter_async_context(table.lifespan(app))
            yield

    return lifespan


def stage_reached(stage: str, upto: str) -> bool:
    """stage 是否在 upto 之前（含）就绪。"""
    if stage not in STAGES or upto not in STAGES:
        raise ValueError(f"未知的启动阶段 {stage!r} / {upto!r}，可选：{' / '.join(STAGES)}")
    return STAGES.index(stage) <= STAGES.index(upto)


def tables_up_to(tables: Sequence[RouteTable], upto: str) -> list[RouteTable]:
    """冷启动分段挂载的钩子（方案 §5.3）：取出启动阶段不晚于 upto 的路由表，保持原顺序。"""
    return [table for table in tables if stage_reached(table.stage, upto)]


def route_inventory(app: FastAPI) -> list[dict[str, Any]]:
    """应用的 API 路由清单：每条 {path, methods, name}，按 (path, methods) 排序，便于与金样逐条对比。"""
    rows = [
        {"path": route.path, "methods": sorted(route.methods), "name": route.name}
        for route in app.routes
        if isinstance(route, APIRoute)
    ]
    return sorted(rows, key=lambda row: (row["path"], row["methods"]))


def inventory_diff(
    actual: list[dict[str, Any]], expected: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """对比两份路由清单，返回（实际多出的, 实际缺少的）。"""
    added = [row for row in actual if row not in expected]
    removed = [row for row in expected if row not in actual]
    return added, removed


_PATH_PARAM = re.compile(r"\{[a-zA-Z_][a-zA-Z0-9_]*(?::[^}]+)?\}")
_SAMPLE_VALUES = {"int": "1", "float": "1.5", "uuid": "00000000-0000-0000-0000-000000000000"}


def sample_url(route: APIRoute) -> str:
    """把路由的路径参数换成能通过类型校验的样例值，得到一条该路由应当处理的 URL。"""

    def replace(match: re.Match[str]) -> str:
        converter = match.group(0).split(":", 1)[1][:-1] if ":" in match.group(0) else "str"
        return _SAMPLE_VALUES.get(converter, "x1")

    return _PATH_PARAM.sub(replace, route.path)


def resolving_route(app: FastAPI, method: str, url: str) -> Any:
    """按应用的匹配顺序，返回第一个完整匹配 (method, url) 的路由对象（Starlette 的匹配规则）。"""
    scope = {"type": "http", "method": method, "path": url, "root_path": ""}
    for route in app.routes:
        match, _ = route.matches(scope)
        if match == Match.FULL:
            return route
    return None


GOLDEN_NOTE = "拆分 create_app 前的路由清单金样（深度优化 §10.1）；由 tests/test_route_contract.py 守护。"


def write_golden(app: FastAPI, path: Path) -> list[dict[str, Any]]:
    """把当前应用的路由清单写成金样文件，一条路由占一行（diff 里一眼看出是哪条变了）。

    只在路由有意变更时使用，并在提交说明里写明原因。
    """
    rows = route_inventory(app)
    body = "".join(f"    {json.dumps(row, ensure_ascii=False)},\n" for row in rows).rstrip(",\n")
    text = (
        "{\n"
        f'  "note": {json.dumps(GOLDEN_NOTE, ensure_ascii=False)},\n'
        f'  "count": {len(rows)},\n'
        f'  "routes": [\n{body}\n  ]\n'
        "}\n"
    )
    path.write_text(text, encoding="utf-8")
    return rows
