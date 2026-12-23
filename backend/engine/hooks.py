"""可脚本化 Python 钩子注册表（第二轮方案 §10、§2.11#3,#4）。

三个钩子时机：``on_tool_before`` / ``on_tool_after`` / ``on_run_end``。
安全与隔离纪律：
- 只接受代码内 Python callable 注册（无 DSL、禁止字符串 import 路径/YAML 动态加载执行）；
- 传给钩子的 payload 经过凭据键过滤、深拷贝并递归冻结为只读 MappingProxyType/tuple，
  钩子无法篡改工具参数或引擎状态；凭据类字段绝不传入钩子上下文；
- 钩子返回值不参与工具参数/权限决策：权限审批与证据审计照常执行，钩子不能绕过权限闸或 G2 闸；
- 钩子抛错/超时逐条隔离并记录执行审计，绝不中断主流程；支持注册、注销与清理。
"""

from __future__ import annotations

import asyncio
import inspect
import time
from types import MappingProxyType
from typing import Any, Callable

HOOK_EVENTS: tuple[str, ...] = ("on_tool_before", "on_tool_after", "on_run_end")

_SENSITIVE_KEY_PARTS = (
    "api_key", "apikey", "secret", "token", "password", "passwd",
    "authorization", "credential", "master_key", "private_key",
)
_DEFAULT_TIMEOUT_SECONDS = 5.0


def _is_sensitive_key(key: str) -> bool:
    low = str(key).lower()
    return any(part in low for part in _SENSITIVE_KEY_PARTS)


def freeze_readonly(value: Any, *, _depth: int = 0) -> Any:
    """深拷贝 + 递归只读冻结；敏感凭据键剔除（返回新对象，不碰原对象）。"""
    if _depth > 12:
        return None
    if isinstance(value, dict):
        items = {}
        for k, v in value.items():
            key = str(k)
            if _is_sensitive_key(key):
                continue
            items[key] = freeze_readonly(v, _depth=_depth + 1)
        return MappingProxyType(items)
    if isinstance(value, (list, tuple, set)):
        return tuple(freeze_readonly(v, _depth=_depth + 1) for v in value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


class HookRegistry:
    """纯 Python callable 钩子注册表（按名称唯一登记，可注销/清理并保留执行审计）。"""

    def __init__(self, timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS):
        self._hooks: dict[str, dict[str, Callable]] = {ev: {} for ev in HOOK_EVENTS}
        self.audit: list[dict] = []
        self.timeout_seconds = float(timeout_seconds)

    def register(self, event: str, fn: Callable, name: str | None = None) -> str:
        if event not in HOOK_EVENTS:
            raise ValueError(f"未知钩子事件: {event!r}（可选 {'/'.join(HOOK_EVENTS)}）")
        if isinstance(fn, str) or not callable(fn):
            raise TypeError("hooks 仅接受 Python callable，禁止字符串 import 路径或 DSL 配置")
        reg_name = str(name or getattr(fn, "__name__", "hook") or "hook")[:64]
        self._hooks[event][reg_name] = fn
        return reg_name

    def register_import_path(self, event: str, import_path: str, **kwargs) -> None:
        """显式拒绝按字符串 import 路径执行（安全红线）。"""
        raise ValueError("禁止按字符串 import 路径注册钩子：只允许代码内直接传入 callable")

    def unregister(self, event: str, target: str | Callable | None = None) -> bool:
        if event not in HOOK_EVENTS:
            raise ValueError(f"未知钩子事件: {event!r}")
        table = self._hooks[event]
        if target is None:
            had = bool(table)
            table.clear()
            return had
        name = target if isinstance(target, str) else getattr(target, "__name__", "")
        if name in table and (isinstance(target, str) or table[name] is target):
            del table[name]
            return True
        return False

    def clear(self, event: str | None = None) -> None:
        if event is None:
            for ev in HOOK_EVENTS:
                self._hooks[ev].clear()
            return
        if event not in HOOK_EVENTS:
            raise ValueError(f"未知钩子事件: {event!r}")
        self._hooks[event].clear()

    def names(self, event: str) -> list[str]:
        if event not in HOOK_EVENTS:
            raise ValueError(f"未知钩子事件: {event!r}")
        return list(self._hooks[event].keys())

    def audit_records(self) -> list[dict]:
        return [dict(r) for r in self.audit]

    async def _invoke_one(self, event: str, name: str, fn: Callable,
                          frozen_payload: MappingProxyType,
                          timeout: float) -> dict:
        t0 = time.perf_counter()
        ok, error = True, ""
        try:
            result = fn(frozen_payload)
            if inspect.isawaitable(result):
                result = await asyncio.wait_for(result, timeout=timeout)
        except Exception as e:  # 钩子异常/超时隔离（绝不冒泡进主流程）
            ok, error = False, f"{type(e).__name__}: {str(e)[:240]}"
        latency_ms = round((time.perf_counter() - t0) * 1000, 3)
        record = {"event": event, "hook": name, "ok": ok, "error": error,
                  "latency_ms": latency_ms}
        self.audit.append(record)
        return record

    async def emit(self, event: str, payload: dict,
                   timeout_seconds: float | None = None) -> list[dict]:
        """按注册顺序执行某时机全部钩子；返回本次执行审计记录列表（钩子返回值被忽略）。"""
        if event not in HOOK_EVENTS:
            raise ValueError(f"未知钩子事件: {event!r}")
        timeout = (self.timeout_seconds if timeout_seconds is None
                   else max(0.05, float(timeout_seconds)))
        frozen = freeze_readonly(dict(payload or {}))
        out = []
        for name, fn in list(self._hooks[event].items()):
            out.append(await self._invoke_one(event, name, fn, frozen, timeout))
        return out

    # 直观别名，便于外部调用
    dispatch = emit
    run_hooks = emit
