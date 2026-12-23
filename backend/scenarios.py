"""场景化配置（深度优化 §14，S5-T05）：五种 ScenarioProfile 及生效点。

默认行为不变：任何场景都必须显式选择；每个配置项有单测与 verify_scenarios.py 金样。
合规模式禁止买入评级词汇、输出仅描述（check_compliance_text / vocabulary gate）。
"""

from __future__ import annotations

import re
from typing import Any

PROFILES: dict[str, dict[str, Any]] = {
    "classroom": {
        "label": "课堂演示",
        "intent": "投影模式：大字、隐藏成本、固定种子样本",
        "settings": {
            "app.demo_mode": True,
            "ui.elder_mode": True,
            "ui.hide_cost": True,
            "eval.fixed_seed": 42,
            "execution.live_enabled": False,
        },
    },
    "research": {
        "label": "个人研究",
        "intent": "真实 Key + 成本守护：证据预算、Lessons 可见、报告不可变",
        "settings": {
            "app.demo_mode": False,
            "agent.evidence_budget": True,
            "memory.lessons_visible": True,
            "reports.immutable": True,
            "quant.cpcv_enabled": True,
            "quant.dsr_metadata": True,
            "quant.ic_decay_enabled": True,
            "quant.turnover_metadata": True,
            "execution.live_enabled": False,
        },
    },
    "offline": {
        "label": "离线/无网",
        "intent": "禁 LLM、MCP 只读本地、辩论降级为单视角+风险清单",
        "settings": {
            "app.demo_mode": True,
            "llm.disabled": True,
            "mcp.local_only": True,
            "debate.single_view_with_risk_list": True,
            "execution.live_enabled": False,
        },
    },
    "low_end": {
        "label": "低端 Android",
        "intent": "1280 限制、分阶段冷启动、关闭量化模块自动加载",
        "settings": {
            "ui.max_table_rows": 1280,
            "startup.staged": True,
            "quant.autoload": False,
            "quant.max_folds": 2,
            "quant.chart_animation": False,
            "quant.chart_max_points": 120,
            "documents.ocr_enabled": False,
            "documents.low_end": True,
            "execution.live_enabled": False,
        },
    },
    "compliance": {
        "label": "合规审查",
        "intent": "合规模式：禁止买入评级词汇，输出仅描述",
        "settings": {
            "compliance.mode": True,
            "compliance.descriptive_only": True,
            "reports.forbid_rating_terms": True,
            "execution.live_enabled": False,
        },
    },
}

#: 合规模式禁止的评级/荐股词汇（命中即门禁失败；允许客观描述涨跌幅/估值分位）
FORBIDDEN_RATING_TERMS: tuple[str, ...] = (
    "强烈推荐", "买入评级", "卖出评级", "增持评级", "减持评级",
    "推荐买入", "建议买入", "建议卖出", "目标价", "超配", "低配", "跑赢大市",
)

DEFAULT_PROFILE = ""


def list_profiles() -> list[dict[str, Any]]:
    return [{"id": key, **value} for key, value in PROFILES.items()]


def get_profile(name: str) -> dict[str, Any]:
    key = str(name or "").strip().lower()
    if key not in PROFILES:
        raise ValueError(f"未知 ScenarioProfile: {name!r}（可选：{'/'.join(PROFILES)}）")
    return {"id": key, **PROFILES[key]}


def apply_profile(settings: Any, name: str) -> dict[str, Any]:
    """把场景配置应用到 Settings（仅显式选择时生效；默认不改任何字段）。"""
    profile = get_profile(name)
    for dotted, value in profile["settings"].items():
        if "." not in dotted:
            continue
        group_name, attr = dotted.split(".", 1)
        group = getattr(settings, group_name, None)
        if group is None:
            continue
        if hasattr(group, attr):
            setattr(group, attr, value)
        else:
            try:
                setattr(group, attr, value)
            except Exception:
                continue
    if profile["id"] == "offline":
        settings.execution.live_enabled = False
    return profile


def check_compliance_text(text: str, *, profile: str = "") -> list[str]:
    """合规词汇门禁：返回命中的禁用评级词汇；非合规场景返回空列表。"""
    if str(profile or "").strip().lower() != "compliance":
        return []
    hits = [term for term in FORBIDDEN_RATING_TERMS if term in str(text or "")]
    if re.search(r"(?:建议|推荐)\s*(?:买入|卖出|增持|减持)", str(text or "")):
        hits.append("建议买入/卖出")
    return sorted(set(hits))


def enforce_compliance_text(text: str, *, profile: str = "compliance") -> str:
    """合规模式：命中评级词汇直接拒绝（由调用方转成 400/审计阻断）。"""
    hits = check_compliance_text(text, profile=profile)
    if hits:
        raise ValueError(f"合规模式禁止评级词汇: {', '.join(hits)}")
    return text
