"""配置域路由表（深度优化方案 §7）：厂商预设表、测试连接、健康度检查表。

独立成域的原因：这三组端点都是「配置可自证」的只读/探测接口，与 core 的启动生命周期解耦，
单独成表可以避免继续撑大 `wire_core`（复杂度预算只缩不涨）。
纯函数——只依赖传入的 ctx / settings / deps，返回一张路由表。
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.api.routing import DEMO, RouteTable
from backend.config import (
    Settings,
    load_llm_overrides,
    save_llm_overrides,
)
from backend.engine.presets import (
    get_preset,
    normalize_overrides,
    preset_payloads,
)
from backend.engine.probe import test_connection
from backend.engine.prompts import DISCLAIMER
from backend.ops.health import HealthState, run_checks, summarize

if TYPE_CHECKING:
    from backend.api.core import CoreDeps
    from backend.app import AppContext


class LlmTestRequest(BaseModel):
    """测试连接（方案 §7.1）：默认测当前 tier 绑定；可临时指定预设/端点/模型/未保存的 Key。"""

    tier: Literal["primary", "economy"] = "primary"
    preset_id: str = Field("", max_length=40)
    base_url: str = Field("", max_length=300)
    model: str = Field("", max_length=120)
    key: str = Field("", max_length=300)


class LlmTierOverride(BaseModel):
    """设置页保存的 tier 覆盖：预设 id 必填，模型/端点留空时取预设默认值。"""

    preset: str = Field(..., min_length=1, max_length=40)
    model: str = Field("", max_length=120)
    base_url: str = Field("", max_length=300)


class LlmConfigRequest(BaseModel):
    """保存厂商/端点覆盖（方案 §7.1）：至少给出一个 tier；重启应用后生效。"""

    primary: LlmTierOverride | None = None
    economy: LlmTierOverride | None = None


def wire_llm(ctx: AppContext, settings: Settings, deps: CoreDeps) -> RouteTable:
    """装配配置域：不碰全局，只读取传入的依赖并返回路由表。"""
    router = APIRouter()

    @router.get("/api/health/checks")
    async def health_checks():
        """绿/红清单：每项一句话现状 + 一句话「怎么修」（不含任何密钥）。"""
        rows = await asyncio.to_thread(
            run_checks, HealthState.from_context(ctx, key_loader=deps.load_key))
        return {**summarize(rows), "disclaimer": DISCLAIMER}

    @router.get("/api/llm/presets")
    async def llm_presets():
        """预设清单：base_url / 模型清单 / 取 Key 入口（不含密钥）+ 当前 tier 绑定。"""
        return {"presets": preset_payloads(),
                "bindings": [{"tier": tier, **binding}
                             for tier, binding in settings.llm.bindings().items()],
                "disclaimer": DISCLAIMER}

    @router.post("/api/llm/test")
    async def llm_test(req: LlmTestRequest):
        """发一次最小补全（≤10 token）：返回模型名与延迟；失败给 code/message/hint。

        响应体永不回显 Key；未保存的 Key 只用于本次探测，不落库。
        """
        binding = settings.llm.bindings()[req.tier]
        preset = get_preset(req.preset_id) if req.preset_id else None
        base_url = req.base_url.strip() or (
            preset.base_url if preset and not preset.custom else binding["base_url"])
        model = req.model.strip() or (
            preset.models[0] if preset and preset.models else binding["model"])
        key = req.key.strip() or deps.load_key(binding["key_name"], ctx.secret_store)
        result = await test_connection(
            base_url=base_url, model=model, api_key=key,
            timeout_seconds=min(int(settings.llm.timeout_seconds), 20))
        return {**result, "tier": req.tier,
                "preset": preset.id if preset else binding.get("preset", ""),
                "disclaimer": DISCLAIMER}

    @router.get("/api/llm/config")
    async def llm_config():
        """当前生效的 tier 绑定 + 设置页已保存的覆盖（不含密钥）。"""
        return {
            "bindings": [{"tier": tier, **binding}
                         for tier, binding in settings.llm.bindings().items()],
            "overrides": load_llm_overrides(),
            "requires_restart": True,
            "disclaimer": DISCLAIMER,
        }

    @router.put("/api/llm/config")
    async def save_llm_config(req: LlmConfigRequest):
        """保存厂商/端点覆盖：换模型或自建网关不必改代码；重启应用后生效。"""
        payload = {tier: item.model_dump()
                   for tier, item in (("primary", req.primary), ("economy", req.economy))
                   if item is not None}
        try:
            normalized = normalize_overrides(payload)
        except ValueError as e:
            raise HTTPException(status_code=400, detail={
                "code": "invalid_llm_config", "message": str(e),
                "hint": "预设 id 取自 /api/llm/presets；自定义端点需同时填写 base_url 与模型 id",
            }) from e
        save_llm_overrides(normalized)
        return {"ok": True, "overrides": normalized, "requires_restart": True,
                "hint": "已保存；重启应用后网关按新端点/模型重建",
                "disclaimer": DISCLAIMER}

    return RouteTable("llm", router, stage=DEMO)
