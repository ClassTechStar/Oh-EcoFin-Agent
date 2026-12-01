"""模型↔密钥绑定验证（真实调用，需已配置 GLM / DeepSeek 密钥）。

用法：
    .venv/Scripts/python.exe scripts/verify_model_bindings.py

校验三件事：
1. 路由：primary/economy 分别发一次真实请求，确认打到对应模型实例；
2. 标识：服务端返回的 model 与配置的 model id 一致；
3. 错误处理：模型不可用时抛 RecoverableLLMError，且提示包含 tier/model/base_url。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import load_settings  # noqa: E402
from backend.db import Database  # noqa: E402
from backend.engine.gateway import (  # noqa: E402
    CostLedger,
    LLMGateway,
    RecoverableLLMError,
)
from backend.security.keyring_loader import load_key  # noqa: E402
from backend.security.secret_store import SecretStore  # noqa: E402

OK, FAIL = "PASS", "FAIL"
results: list[tuple[str, str, str]] = []


class FakeCostADB:
    """不落库的成本桩：验证脚本不污染 llm_calls。"""

    async def cost_today_cents(self) -> int:
        return 0

    async def insert_llm_call(self, **kwargs) -> None:
        return None


def build_gateway(settings, keys: dict[str, str]) -> LLMGateway:
    ledger = CostLedger(FakeCostADB(), settings.llm.daily_cost_cap_cny)
    return LLMGateway(settings, ledger, keys["primary"], keys["economy"])


async def check_call(gw: LLMGateway, tier: str, binding: dict) -> None:
    name = f"路由+标识[{tier}]"
    prompt = [{"role": "user", "content": "只回复两个字：收到"}]
    try:
        res = await gw.chat(prompt, tier=tier, temperature=0.0)
    except Exception as e:  # noqa: BLE001 - 验证脚本需要展示任意失败
        results.append((name, FAIL, f"{type(e).__name__}: {e}"))
        return
    detail = (f"配置={binding['model']} 返回={res.api_model or '(空)'} "
              f"tier={res.tier} tokens={res.usage_in}/{res.usage_out} "
              f"{res.latency_ms}ms")
    if res.tier != tier:
        results.append((name, FAIL, f"tier 不符：{res.tier} != {tier}"))
    elif not res.api_model:
        results.append((name, FAIL, f"服务端未返回 model 标识；{detail}"))
    elif res.api_model != binding["model"]:
        results.append((name, FAIL, f"模型标识不一致：{res.api_model} != {binding['model']}"))
    elif not (res.text or res.reasoning):
        results.append((name, FAIL, f"空响应；{detail}"))
    else:
        results.append((name, OK, detail))


async def check_error(settings, keys: dict[str, str], binding: dict) -> None:
    name = "错误处理[模型不可用]"
    bad = settings.model_copy(deep=True)
    bad.llm.economy_model = "deepseek-v4.1-flash"  # 故意使用提供商不存在的 id
    gw = build_gateway(bad, keys)
    try:
        await gw.chat([{"role": "user", "content": "ping"}], tier="economy")
    except RecoverableLLMError as e:
        msg = str(e)
        need = ["economy", "deepseek-v4.1-flash", "http"]
        missing = [n for n in need if n not in msg]
        results.append((name, FAIL, f"提示缺少要素 {missing}: {msg}") if missing
                       else (name, OK, msg[:160]))
    except Exception as e:  # noqa: BLE001
        results.append((name, FAIL, f"异常类型不符：{type(e).__name__}: {e}"))
    else:
        results.append((name, FAIL, "模型不可用却调用成功（未抛错）"))
    finally:
        for client in gw.clients.values():
            await client.close()


async def main() -> int:
    settings = load_settings()
    db = Database(settings.db_path)
    store = SecretStore(db, Path(settings.db_path).parent / "keys" / "master.key")
    bindings = settings.llm.bindings()
    keys = {tier: load_key(b["key_name"], store) for tier, b in bindings.items()}

    print("== 绑定配置 ==")
    for tier, b in bindings.items():
        configured = "已配置" if keys[tier] else "缺失"
        print(f"  {tier:8s} {b['display_name']:22s} model={b['model']:20s} "
              f"key={b['key_name']}（{configured}）")
        print(f"           base_url={b['base_url']}")
    missing = [t for t, k in keys.items() if not k]
    if missing:
        print(f"\n缺少密钥：{missing}（设置页或 .env / keyring 配置后重试）")
        return 2

    gw = build_gateway(settings, keys)
    try:
        for tier, b in bindings.items():
            await check_call(gw, tier, b)
    finally:
        for client in gw.clients.values():
            await client.close()

    await check_error(settings, keys, bindings["economy"])

    print("\n== 验证结果 ==")
    failed = 0
    for name, status, detail in results:
        mark = "✓" if status == OK else "✗"
        print(f"  {mark} {name}: {status} — {detail}")
        failed += status != OK
    print(f"\n{'全部通过' if not failed else f'{failed} 项失败'}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
