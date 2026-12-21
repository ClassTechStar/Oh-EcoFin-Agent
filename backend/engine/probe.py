"""测试连接（深度优化方案 §7.1）。

发一次最小补全（≤10 token），返回模型名与延迟；失败给出三段式 code/message/hint。
任何返回体都不含 API Key（只回显「是否已配置」由调用方决定）。
"""

from __future__ import annotations

import time

MAX_TOKENS = 10
DEFAULT_TIMEOUT_SECONDS = 15.0
PROBE_PROMPT = "回复 OK"


def _failure(code: str, message: str, hint: str) -> dict:
    return {"ok": False, "code": code, "message": message, "hint": hint,
            "model": "", "api_model": "", "latency_ms": 0, "tokens_out": 0}


def _classify(error: Exception) -> tuple[str, str, str]:
    """异常 → (code, message, hint)。"""
    name = type(error).__name__
    status = getattr(error, "status_code", None) or getattr(error, "status", None)
    text = str(error)
    if status in (401, 403) or "api key" in text.lower() or "unauthorized" in text.lower():
        return ("auth_failed", f"密钥被拒绝（{name}）",
                "核对 Key 是否属于该厂商、是否已过期；自定义端点请确认 base_url 与 Key 同源")
    if status == 404 or "model_not_found" in text.lower() or "not found" in text.lower():
        return ("model_not_found", f"模型或端点不存在（{name}）",
                "核对模型 id 与 base_url；预设表里的模型清单随厂商更新")
    if status == 429:
        return ("rate_limited", f"触发限流（{name}）", "稍后重试，或降低并发")
    if isinstance(error, TimeoutError) or status == 408:
        return ("timeout", f"请求超时（{name}）", "检查网络与端点可达性；必要时调大超时")
    return ("network_error", f"连接失败（{name}）",
            "检查网络、代理与 base_url 是否为 OpenAI 兼容端点")


async def test_connection(*, base_url: str, model: str, api_key: str,
                          timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS) -> dict:
    """对 OpenAI 兼容端点发一次最小补全，返回 {ok, model, api_model, latency_ms, ...}。"""
    base = str(base_url or "").strip()
    model_id = str(model or "").strip()
    key = str(api_key or "").strip()
    if not base or not model_id:
        return _failure("invalid_config", "缺少 base_url 或模型 id",
                        "在设置页选择预设，或为自定义端点填写 base_url 与模型 id")
    if not key:
        return _failure("missing_key", "该 tier 的密钥未配置",
                        "先在设置页「API 密钥」保存对应 Key，再点测试连接")
    try:
        from openai import AsyncOpenAI
    except ImportError:  # pragma: no cover - 桌面/安卓均随 requirements 提供
        return _failure("client_unavailable", "openai 客户端不可用", "检查依赖安装")
    client = AsyncOpenAI(base_url=base, api_key=key, timeout=timeout_seconds,
                         max_retries=0)
    started = time.perf_counter()
    try:
        response = await client.chat.completions.create(
            model=model_id,
            messages=[{"role": "user", "content": PROBE_PROMPT}],
            max_tokens=MAX_TOKENS,
            temperature=0.0,
            stream=False,
        )
    except Exception as e:  # noqa: BLE001 - 探测需要把任意失败翻译成三段式
        code, message, hint = _classify(e)
        return _failure(code, message, hint)
    finally:
        close = getattr(client, "close", None)
        if close is not None:
            try:
                await close()
            except Exception:  # noqa: BLE001 - 关闭失败不影响探测结论
                pass
    latency_ms = int((time.perf_counter() - started) * 1000)
    usage = getattr(response, "usage", None)
    return {
        "ok": True,
        "code": "ok",
        "message": "连接成功",
        "hint": "",
        "model": model_id,
        "api_model": str(getattr(response, "model", "") or ""),
        "latency_ms": latency_ms,
        "tokens_out": int(getattr(usage, "completion_tokens", 0) or 0),
    }
