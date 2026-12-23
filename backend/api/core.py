"""核心域路由表（深度优化 §10.1 的 wire_core）。

内容：启动生命周期、访问控制中间件、健康与三端能力矩阵、应用内更新、会话基础面、
模型↔密钥绑定、设置页密钥。纯函数——只依赖传入的 ctx / settings / deps，返回一张路由表。
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware

from backend.api.routing import DEMO, RouteTable, middleware
from backend.capabilities import capability_payload, current_runtime
from backend.config import Settings
from backend.engine.prompts import DISCLAIMER
from backend.mcp.connection import connection_payload
from backend.ops.startup import health_stage_payload, memory_payload
from backend.ops.updater import LOOPBACK_HOSTS, UPDATE_REQUEST_HEADER, UpdateError
from backend.platform import is_android
from backend.security.keyring_loader import KEY_ENV_MAP
from backend.security.tokens import generate_token, verify_token

if TYPE_CHECKING:
    from backend.app import AppContext

logger = logging.getLogger(__name__)

UI_SECRET_KEYS = ("glm_key", "deepseek_key", "bocha_key", "zhipu_search_key")
OPTIONAL_SECRET_KEYS = ("tushare_token", "hithink_finance_api_key")
MANAGED_SECRET_KEYS = (*UI_SECRET_KEYS, *OPTIONAL_SECRET_KEYS)


class SecretKeysRequest(BaseModel):
    """设置页 API 密钥保存请求：非空字段加密入库；remove 中的名称会被清除。"""

    glm_key: str = Field("", max_length=300)
    deepseek_key: str = Field("", max_length=300)
    bocha_key: str = Field("", max_length=300)
    zhipu_search_key: str = Field("", max_length=300)
    tushare_token: str = Field("", max_length=300)
    hithink_finance_api_key: str = Field("", max_length=300)
    remove: list[str] = Field(default_factory=list, max_length=8)


class UpdateOpenLinkRequest(BaseModel):
    """应用内更新：请求用系统浏览器打开发布页/下载页（服务端再做主机白名单校验）。"""

    url: str = Field(..., min_length=8, max_length=2048)


def _attach_health_runtime(payload: dict, ctx: AppContext) -> None:
    """S4-T08/T10：健康响应附加冷启动阶段、RSS 采样与 LLM 连接池观测。"""
    payload.update(health_stage_payload(ctx))
    payload["memory"] = memory_payload()
    gateway = getattr(ctx, "gateway", None)
    if gateway is not None and hasattr(gateway, "pool_stats"):
        payload["llm_pool"] = gateway.pool_stats()


def register_connection_routes(router: APIRouter, ctx: AppContext) -> None:
    """注册「连接 AI 客户端 / 脱敏诊断包」两个只读端点（独立于 wire_core 主体）。"""

    @router.get("/api/mcp/connection")
    async def mcp_connection():
        """「连接 AI 客户端」配置：桌面端可复制 stdio 配置（不含密钥），Web/安卓只给下载链接。"""
        sup = getattr(ctx, "external_mcp_supervisor", None)
        ext_status = sup.status() if sup is not None else None
        return connection_payload(supervisor_status=ext_status)

    @router.get("/api/diagnostics")
    async def diagnostics():
        """脱敏诊断包（S3-T06）：版本 / 能力矩阵 / 最近失败作业 / 成本统计，不含密钥与对话。"""
        from backend.ops.diagnostics import build_diagnostics

        return build_diagnostics(
            ctx.settings, ctx.db, update_supported=ctx.updater.install_supported)

    @router.get("/api/mcp/supervisor")
    async def mcp_supervisor_status():
        """只读查询外部 MCP 客户端监督器状态与本服务内置 10 只读工具白名单（默认空配置）。"""
        from backend.mcp.adapter import READONLY_TOOLS

        sup = getattr(ctx, "external_mcp_supervisor", None)
        ext_status = sup.status() if sup is not None else None
        payload = connection_payload(supervisor_status=ext_status)
        return {
            "external_supervisor": payload["external_supervisor"],
            "builtin_readonly_tools": list(READONLY_TOOLS),
            "disclaimer": DISCLAIMER,
        }


@dataclass(frozen=True)
class CoreDeps:
    """由 backend.app 注入的外部入口（wire_core 不直接绑定，测试会替换 backend.app 里的同名对象）。

    loopback_clients 是取值函数：测试会在应用建好之后再替换回环地址集合。
    """

    load_key: Callable[..., str]
    missing_required_keys: Callable[..., list[str]]
    loopback_clients: Callable[[], frozenset[str]]


def wire_core(ctx: AppContext, settings: Settings, deps: CoreDeps) -> RouteTable:
    """装配核心域：不碰全局，只读取传入的依赖并返回路由表。"""
    router = APIRouter()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        ctx.wire()
        missing = deps.missing_required_keys()
        if missing:
            logger.error(
                "缺少必需密钥: %s —— 请设置环境变量 FINAGENT_*，"
                "或配置 Windows 凭据管理器（keyring 服务名 oh-ecofin-agent），"
                "或填写 .env（复制 .env.example）。绝不把无密钥伪装成模型故障。", missing)
        if settings.app.lan_mode:
            ctx.lan_token = deps.load_key("lan_token", ctx.secret_store) or generate_token()
            # 令牌不再明文写日志（日志可能被复制/共享用于排障）；
            # 完整令牌经 /api/health 的 lan 字段仅对本机（127.0.0.1/::1）可见
            logger.warning("局域网模式已开启（URL ?t= 校验；令牌见 /api/health 的 lan 字段，"
                           "本机可见），令牌指纹: %s…", ctx.lan_token[:4])
        if not settings.app.demo_mode:
            # 交易日历补抓（跨年自动补抓）；DEMO_MODE 跳过联网
            asyncio.get_running_loop().create_task(ctx.calendar.refresh())
        try:
            # 启动不阻塞于外部行情源：超时后先提供 /api/health，后台循环继续重试
            await asyncio.wait_for(ctx.snapshot.refresh_once(), timeout=20)
        except TimeoutError:
            logger.warning("启动快照刷新超时（20s），继续启动并在后台重试")
        ctx.snapshot.start()
        # T+N 决策结算定时任务（交易日历感知，30 分钟一次）
        settle_stop = asyncio.Event()

        async def settle_loop():
            from backend.memory.reflections import settle_pending

            while not settle_stop.is_set():
                try:
                    settled = await settle_pending(
                        ctx.decisions, ctx.market.get_close_series, ctx.gateway)
                    if settled:
                        logger.info("T+N 决策结算 %d 笔", len(settled))
                except Exception:
                    logger.exception("结算循环异常")
                try:
                    await asyncio.wait_for(settle_stop.wait(), timeout=1800)
                except TimeoutError:
                    continue

        settle_task = asyncio.get_running_loop().create_task(settle_loop())
        yield
        settle_stop.set()
        settle_task.cancel()
        await ctx.snapshot.stop()

    async def access_control(request: Request, call_next):
        # CORS 预检（OPTIONS）不携带自定义头，也不应被令牌校验拦截
        if request.method != "OPTIONS" and settings.app.lan_mode:
            client = request.client.host if request.client else ""
            if client not in ("127.0.0.1", "::1", "testclient"):
                token = request.query_params.get("t") or request.headers.get("X-Access-Token", "")
                if not verify_token(token, ctx.lan_token):
                    return JSONResponse({"detail": "无效访问令牌（局域网模式需 ?t= 校验）"},
                                        status_code=403)
        return await call_next(request)

    # ---------- 基础端点 ----------

    @router.get("/api/health")
    async def health(request: Request):
        missing = deps.missing_required_keys(ctx.secret_store)
        payload = {
            "status": "ok" if not missing else "degraded",
            "version": request.app.version,
            "platform": "android" if is_android() else "desktop",
            "missing_keys": missing,
            "demo_mode": settings.app.demo_mode,
            "lan_mode": settings.app.lan_mode,
            "snapshot": {"as_of": ctx.snapshot.as_of,
                         "source": ctx.snapshot._source,
                         **ctx.snapshot.freshness()},
            "catalog": {"instruments": ctx.catalog.count(),
                        "snapshots": len(ctx.catalog.snapshots(5))},
            "datasets": {"count": ctx.datasets.store.count()},
            "analysis": {"modules": len(ctx.analysis.modules())},
            "reports": {"count": ctx.reports.store.count()},
            "agent": {"runs": ctx.run_store.count(),
                      "side_effects": ctx.registry.side_effect_map()},
            "sandbox": {"enabled": settings.sandbox.enabled,
                        "runs": ctx.sandbox.count()},
            "data_dirs": {"catalog": settings.catalog.dir,
                          "datasets": settings.datasets.dir,
                          "workspaces": settings.datasets.workspace_dir},
        }
        # LAN 令牌仅对本机可见（供桌面端设置页展示连接 URL/二维码用）；
        # 远端请求到不了这里（LAN 模式下非本机须先过 ?t= 令牌校验）
        if settings.app.lan_mode:
            client = request.client.host if request.client else ""
            if client in ("127.0.0.1", "::1", "testclient"):
                host = request.url.hostname or "127.0.0.1"
                payload["lan"] = {
                    "token": ctx.lan_token,
                    "connect_url": f"http://{host}:{settings.server.port}/?t={ctx.lan_token}",
                }
        _attach_health_runtime(payload, ctx)
        payload["disclaimer"] = DISCLAIMER
        return payload

    # ---------- 三端能力矩阵（深度优化 §9）：声明矩阵 + 各端在本运行时下的实际能力 ----------
    @router.get("/api/capabilities")
    async def capabilities():
        payload = capability_payload(current_runtime(update_supported=ctx.updater.install_supported))
        payload["disclaimer"] = DISCLAIMER
        return payload
    register_connection_routes(router, ctx)

    # ---------- 应用内更新（v1.1.5）：检查 / 安装 / 进度 ----------

    def _loopback_client(request: Request) -> bool:
        return (request.client.host if request.client else "") in deps.loopback_clients()

    def _loopback_host(request: Request) -> bool:
        host = (request.url.hostname or "").lower()
        return host in LOOPBACK_HOSTS

    async def _update_get(func, *args):
        return await asyncio.to_thread(func, *args)

    @router.get("/api/update/check")
    async def update_check(request: Request, force: bool = False):
        """检查 GitHub Release 最新版（结果按 update.check_interval_minutes 缓存）。

        回环客户端强制刷新才绕过缓存；局域网客户端只能读到缓存的公开信息。
        """
        return await _update_get(ctx.updater.check, force and _loopback_client(request))

    @router.post("/api/update/apply")
    async def update_apply(request: Request):
        """下载 → 校验 → 提权启动安装器 → 退出应用（仅桌面安装版本机可用）。

        三重限制：回环客户端 + 回环 Host（防 DNS 重绑定）+ 自定义请求头（强制跨域预检）。
        """
        _guard_update_mutation(request)
        try:
            return ctx.updater.apply()
        except UpdateError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e

    @router.get("/api/update/status")
    async def update_status(request: Request):
        _guard_update_mutation(request, header=False)
        return ctx.updater.status()

    @router.post("/api/update/open")
    async def update_open(request: Request, body: UpdateOpenLinkRequest):
        """用系统浏览器打开发布页 / 下载页（仅白名单地址）。"""
        _guard_update_mutation(request)
        try:
            await _update_get(ctx.updater.open_link, body.url)
        except UpdateError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True}

    def _guard_update_mutation(request: Request, *, header: bool = True) -> None:
        if not (_loopback_client(request) and _loopback_host(request)):
            raise HTTPException(status_code=403, detail="更新操作仅限本机桌面端")
        if header and request.headers.get("X-Requested-With") != UPDATE_REQUEST_HEADER:
            raise HTTPException(status_code=403, detail="更新请求缺少校验头")

    # ---------- 会话基础面 ----------

    @router.post("/api/sessions")
    async def create_session():
        return ctx.sessions.create()

    @router.get("/api/sessions")
    async def list_sessions():
        return {"sessions": ctx.sessions.list_sessions()}

    @router.get("/api/sessions/{sid}/messages")
    async def get_messages(sid: str):
        return {"messages": ctx.sessions.messages(sid),
                "disclaimer": DISCLAIMER}

    # ---------- LLM 模型↔密钥绑定（只读，绝不回传密钥明文） ----------

    @router.get("/api/llm/bindings")
    async def llm_bindings():
        """tier → 模型 id / 展示名 / base_url / 密钥名与配置状态。

        新增或调整模型关联只改 LLMConfig（或 config.yaml llm.*），本接口自动反映。
        """
        items = []
        for tier, binding in settings.llm.bindings().items():
            key = deps.load_key(binding["key_name"], ctx.secret_store)
            items.append({"tier": tier, **binding, "key_configured": bool(key)})
        return {"bindings": items, "disclaimer": DISCLAIMER}

    # ---------- 设置页：API 密钥（AES-256 加密存储） ----------

    def _secret_statuses(names=UI_SECRET_KEYS) -> list[dict]:
        stored = ctx.secret_store.configured(list(names))
        statuses = []
        for name in names:
            # 读取优先级提示：env/keyring/.env 优先于 UI 保存值
            env_name = KEY_ENV_MAP.get(name, f"FINAGENT_{name.upper()}")
            overridden = bool(os.environ.get(env_name, "").strip())
            statuses.append({
                "name": name,
                "env_var": env_name,
                "required": name in ("glm_key", "deepseek_key"),
                "encrypted_stored": stored[name],
                "env_overridden": overridden,
                "source": ("environment" if overridden
                           else ("encrypted_store" if stored[name] else "missing")),
            })
        return statuses

    @router.get("/api/settings/keys")
    async def secret_keys_status():
        """只返回配置状态，绝不回传明文；optional_keys 为可选数据源。"""
        names = UI_SECRET_KEYS if is_android() else MANAGED_SECRET_KEYS
        return {"keys": _secret_statuses(names),
                "optional_keys": _secret_statuses(OPTIONAL_SECRET_KEYS),
                "disclaimer": DISCLAIMER}

    @router.post("/api/settings/keys")
    async def secret_keys_save(req: SecretKeysRequest):
        saved, removed = [], []
        for name in MANAGED_SECRET_KEYS:
            value = getattr(req, name, "").strip()
            if value:
                try:
                    ctx.secret_store.set_secret(name, value)
                except ValueError as e:
                    raise HTTPException(status_code=400, detail=str(e)) from e
                saved.append(name)
        for name in req.remove:
            if name in MANAGED_SECRET_KEYS and ctx.secret_store.delete_secret(name):
                removed.append(name)
        return {"saved": saved, "removed": removed,
                "keys": _secret_statuses(),
                "optional_keys": _secret_statuses(OPTIONAL_SECRET_KEYS),
                "hint": "密钥已 AES-256-GCM 加密落库；重启应用后对 LLM/搜索/数据源链路生效。",
                "disclaimer": DISCLAIMER}

    # 中间件顺序说明（Starlette 语义）：后登记的在栈的最外层，因此 access_control 实际位于
    # CORSMiddleware 之外；预检 OPTIONS 不携带自定义头，access_control 内显式跳过 OPTIONS，
    # 保证 LAN 模式下预检不要求令牌——不依赖前端把 ?t= 拼进预检 URL。
    # 移动壳（Capacitor WebView 源 http://localhost）跨域访问局域网后端。
    middlewares = (
        middleware(
            CORSMiddleware,
            allow_origins=[
                "http://localhost", "https://localhost",
                "capacitor://localhost", "ionic://localhost",
            ],
            allow_methods=["*"], allow_headers=["*"], allow_credentials=False,
        ),
        middleware(BaseHTTPMiddleware, dispatch=access_control),
    )
    return RouteTable("core", router, stage=DEMO, middlewares=middlewares, lifespan=lifespan)
