"""LLM 厂商预设表（深度优化方案 §7.1）。

配置从「写死 URL」改为「引用预设 id」：预设只提供 base_url、模型清单与取 Key 入口；
密钥名仍沿用 tier 绑定的 ``glm_key`` / ``deepseek_key``，兼容旧库、旧环境变量与旧 config.yaml。

「自定义（OpenAI 兼容）」预设不提供 base_url 与模型，由用户在 config.yaml 或环境变量里显式填写。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderPreset:
    """一家厂商的接入预设：base_url + 模型清单 + 取 Key 入口。"""

    id: str
    label: str
    base_url: str = ""
    models: tuple[str, ...] = ()
    key_help_url: str = ""
    custom: bool = False

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "base_url": self.base_url,
            "models": list(self.models),
            "key_help_url": self.key_help_url,
            "custom": self.custom,
        }


#: 预设清单（顺序即设置页展示顺序）。
PRESETS: tuple[ProviderPreset, ...] = (
    ProviderPreset(
        "zhipu", "智谱 GLM",
        base_url="https://open.bigmodel.cn/api/paas/v4",
        models=("glm-5.3-flash",),
        key_help_url="https://open.bigmodel.cn/usercenter/apikeys",
    ),
    ProviderPreset(
        "deepseek", "DeepSeek",
        base_url="https://api.deepseek.com/v1",
        models=("deepseek-flash",),
        key_help_url="https://platform.deepseek.com/api_keys",
    ),
    ProviderPreset(
        "qwen", "Qwen（百炼兼容模式）",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        models=("qwen-turbo", "qwen-plus"),
        key_help_url="https://bailian.console.aliyun.com/",
    ),
    ProviderPreset(
        "moonshot", "Moonshot",
        base_url="https://api.moonshot.cn/v1",
        models=("moonshot-v1-8k",),
        key_help_url="https://platform.moonshot.cn/console/api-keys",
    ),
    ProviderPreset("custom", "自定义（OpenAI 兼容）", custom=True),
)

BY_ID: dict[str, ProviderPreset] = {preset.id: preset for preset in PRESETS}

CUSTOM_ID = "custom"

#: 可被设置页覆盖的 tier。
OVERRIDE_TIERS: tuple[str, ...] = ("primary", "economy")


def get_preset(preset_id: str) -> ProviderPreset | None:
    """按 id 取预设；未知 id 返回 None（由调用方决定回落或报错）。"""
    return BY_ID.get(str(preset_id or "").strip())


def preset_payloads() -> list[dict]:
    """设置页/接口用的预设清单（不含任何密钥）。"""
    return [preset.to_dict() for preset in PRESETS]


def normalize_override(tier: str, payload: dict) -> dict:
    """校验并归一化一个 tier 的覆盖项，返回 ``{preset, model, base_url}``。

    - 预设 id 必须已知；``custom`` 必须显式给出 base_url 与模型；
    - base_url 必须是 http(s)；模型 id 不得为空；
    - 密钥名不在覆盖范围内（沿用 glm_key / deepseek_key，兼容旧库）。
    """
    if tier not in OVERRIDE_TIERS:
        raise ValueError(f"未知的 tier: {tier}")
    raw = payload if isinstance(payload, dict) else {}
    preset_id = str(raw.get("preset") or "").strip()
    preset = get_preset(preset_id)
    if preset is None:
        raise ValueError(f"未知的预设 id: {preset_id or '(空)'}")
    model = str(raw.get("model") or "").strip()
    base_url = str(raw.get("base_url") or "").strip()
    if preset.custom:
        if not base_url or not model:
            raise ValueError("自定义端点必须填写 base_url 与模型 id")
    else:
        base_url = base_url or preset.base_url
        model = model or (preset.models[0] if preset.models else "")
        if not model:
            raise ValueError(f"预设 {preset.id} 没有可用模型，请显式填写模型 id")
    if not base_url.startswith(("http://", "https://")):
        raise ValueError("base_url 必须以 http:// 或 https:// 开头")
    return {"preset": preset.id, "model": model, "base_url": base_url}


def normalize_overrides(payload: dict) -> dict:
    """校验整份覆盖（``{"primary": {...}, "economy": {...}}``），只保留出现的 tier。"""
    raw = payload if isinstance(payload, dict) else {}
    out: dict[str, dict] = {}
    for tier in OVERRIDE_TIERS:
        if tier in raw:
            out[tier] = normalize_override(tier, raw[tier])
    if not out:
        raise ValueError("至少需要给出一个 tier 的配置")
    return out
