"""风险容量与意愿分离（方案 §6.1，InvestRight 思路）。

公式常量来源：InvestRight `backend/app/capacity.py:9-43`（方案 §6.1 指定口径）：
    capacity_score = min(应急月数 / 6, 1) * 45
                   + min(盈余率, 0.50) / 0.50 * 35
                   + min(投入比 / 0.25, 1) * 20
    <40 Limited / <70 Resilient / ≥70 Strong。

口径说明（写入文档与 JSON，避免歧义）：
- 盈余率 = max(0, 月收入 - 月支出) / 月收入（月支出为 0 时盈余率 = 1，封顶后贡献满分）；
- 投入比 = 计划月投入 / 月收入（占收入比例）；
- 应急月数支持 `months + days / 30` 换算（如 5 月 29 天 = 5 + 29/30 月）；
- 财务容量输入为可选项：任一有效输入缺失时返回 `unknown`（不封顶、明确标注“未评估”），
  零收入/负支出/非有限数值直接 ValueError，绝不静默猜零。
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from backend.quant.compliance import EQUITY_CAPS, SINGLE_CAPS

RISK_BANDS_FILE = Path(__file__).resolve().parent / "risk_bands.json"
S3_OPTIMIZER_MODES = (
    "max_sharpe", "min_volatility", "hrp", "herc", "cvar", "bl", "min_turnover", "max_assets",
)

EMERGENCY_MONTHS_CAP = 6.0
SURPLUS_RATE_CAP = 0.50
INVEST_RATIO_CAP = 0.25
EMERGENCY_WEIGHT = 45.0
SURPLUS_WEIGHT = 35.0
INVEST_WEIGHT = 20.0
BAND_LIMITED_UPPER = 40.0
BAND_RESILIENT_UPPER = 70.0
DAYS_PER_MONTH = 30.0

CAPACITY_BANDS = ("Limited", "Resilient", "Strong")
BAND_LABELS = {"Limited": "受限", "Resilient": "中等承受", "Strong": "充足", "unknown": "未评估"}
GUIDANCE = {
    "Limited": "应急储备或收支缓冲偏薄，优先补足应急金与必要现金流，再考虑风险资产。",
    "Resilient": "具备一定抗波动缓冲，但仍需控制回撤敞口，避免过度集中或高换手。",
    "Strong": "应急储备与收支盈余较充足，可在自身风险意愿范围内讨论进取配置。",
    "unknown": "财务容量信息未填全，容量未评估且不触发封顶；补全应急、收入、支出与计划投入后再评估。",
}
LEGACY_EMERGENCY_MONTHS = {
    "没有应急资金": 0.0, "3 个月以内": 1.5, "3-6 个月": 4.5,
    "6-12 个月": 6.0, "12 个月以上": 12.0,
}
WILLINGNESS_ALIASES = {
    "保守": "保守", "R1": "保守", "稳健": "稳健", "R2": "稳健",
    "平衡": "平衡", "R3": "平衡", "成长": "成长", "R4": "成长",
    "激进": "激进", "进取": "激进", "R5": "激进",
}

#: 容量输入元数据（前端表单与文档共用，顺序即展示顺序）
CAPACITY_FIELDS = (
    {"key": "emergency_months", "label": "应急金可覆盖月数", "unit": "个月", "min": 0},
    {"key": "monthly_income", "label": "月收入", "unit": "元", "min": 0.01},
    {"key": "monthly_expense", "label": "月支出", "unit": "元", "min": 0},
    {"key": "planned_investment", "label": "计划每月投入", "unit": "元", "min": 0},
)


def _number(name: str, value: float, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} 必须是数值")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} 必须是有限数值（拒绝 NaN/inf）")
    if positive and number <= 0:
        raise ValueError(f"{name} 必须大于 0")
    if not positive and number < 0:
        raise ValueError(f"{name} 不能为负数")
    return number


def emergency_months_from(months: float, days: float = 0.0) -> float:
    """月 + 天换算成月（按常量 DAYS_PER_MONTH=30 天/月教学口径）。"""
    return _number("应急月数", months) + _number("应急天数", days) / DAYS_PER_MONTH


def emergency_months_from_choice(choice_text: str) -> float | None:
    """旧题库应急选项文本 → 代表月数（区间取中值，>6 月代表值 12 交由 6 月公式封顶）。"""
    return LEGACY_EMERGENCY_MONTHS.get(str(choice_text or "").strip())


def capacity_score(emergency_months: float, surplus_rate: float,
                   investment_ratio: float) -> float:
    """纯公式核心：三个直接比率/月数入参 → 0–100 容量分。"""
    m = min(_number("应急月数", emergency_months) / EMERGENCY_MONTHS_CAP, 1.0)
    s = min(max(_number("盈余率", surplus_rate), 0.0), SURPLUS_RATE_CAP) / SURPLUS_RATE_CAP
    i = min(_number("投入比", investment_ratio) / INVEST_RATIO_CAP, 1.0)
    return round(m * EMERGENCY_WEIGHT + s * SURPLUS_WEIGHT + i * INVEST_WEIGHT, 4)


def band_for_score(score: float) -> str:
    value = float(score)
    if value < BAND_LIMITED_UPPER:
        return "Limited"
    if value < BAND_RESILIENT_UPPER:
        return "Resilient"
    return "Strong"


def _resolve_ratios(surplus_rate: float | None, investment_ratio: float | None,
                    monthly_income: float | None, monthly_expense: float | None,
                    planned_investment: float | None) -> tuple[float | None, float | None, list[str]]:
    missing: list[str] = []
    resolved_s = surplus_rate
    resolved_i = investment_ratio
    if resolved_s is None:
        if monthly_income is None:
            missing.append("monthly_income")
        elif monthly_expense is None:
            missing.append("monthly_expense")
        else:
            income = _number("月收入", monthly_income, positive=True)
            expense = _number("月支出", monthly_expense)
            resolved_s = max(0.0, income - expense) / income
    if resolved_i is None:
        if planned_investment is None:
            missing.append("planned_investment")
        elif monthly_income is None:
            missing.append("monthly_income")
        else:
            income = _number("月收入", monthly_income, positive=True)
            invest = _number("计划投入", planned_investment)
            resolved_i = invest / income
    return resolved_s, resolved_i, missing


def assess_capacity(*, emergency_months: float | None = None,
                    surplus_rate: float | None = None,
                    investment_ratio: float | None = None,
                    monthly_income: float | None = None,
                    monthly_expense: float | None = None,
                    planned_investment: float | None = None,
                    emergency_days: float = 0.0) -> dict:
    """计算容量分与容量带；输入不全返回 unknown（不封顶），不静默落库。"""
    missing: list[str] = []
    months: float | None = None
    if emergency_months is None:
        missing.append("emergency_months")
    else:
        months = emergency_months_from(emergency_months, emergency_days)
    resolved_s, resolved_i, ratio_missing = _resolve_ratios(
        surplus_rate, investment_ratio, monthly_income, monthly_expense, planned_investment)
    missing.extend(ratio_missing)
    if missing:
        return {
            "status": "unknown", "score": None, "capacity_band": "unknown",
            "band_label": BAND_LABELS["unknown"], "guidance": GUIDANCE["unknown"],
            "cap_enabled": False, "missing_inputs": missing, "unassessed": True,
        }
    assert months is not None and resolved_s is not None and resolved_i is not None
    score = capacity_score(months, resolved_s, resolved_i)
    band = band_for_score(score)
    return {
        "status": "ok", "score": score, "capacity_band": band,
        "band_label": BAND_LABELS[band], "guidance": GUIDANCE[band],
        "cap_enabled": True, "missing_inputs": [], "unassessed": False,
        "components": {
            "emergency": round(min(months / EMERGENCY_MONTHS_CAP, 1.0) * EMERGENCY_WEIGHT, 4),
            "surplus": round(min(max(resolved_s, 0.0), SURPLUS_RATE_CAP) / SURPLUS_RATE_CAP * SURPLUS_WEIGHT, 4),
            "investment": round(min(resolved_i / INVEST_RATIO_CAP, 1.0) * INVEST_WEIGHT, 4),
        },
        "normalized_inputs": {
            "emergency_months": round(months, 4), "surplus_rate": round(resolved_s, 6),
            "investment_ratio": round(resolved_i, 6),
        },
    }


def adjust_for_capacity(willingness: str, capacity: str | dict) -> dict:
    """容量封顶规则：Limited 非保守→保守；Resilient 激进→平衡；unknown 不封顶但标注未评估。"""
    raw = str(willingness or "").strip()
    normalized = WILLINGNESS_ALIASES.get(raw, raw)
    if normalized not in ("保守", "稳健", "平衡", "成长", "激进"):
        raise ValueError(f"未知意愿档位: {willingness!r}")
    band = str(capacity.get("capacity_band", "unknown")) if isinstance(capacity, dict) else str(capacity)
    target = normalized
    reason = "容量与意愿相匹配，未触发容量改写。"
    rewritten = False
    if band == "Limited" and normalized != "保守":
        target, rewritten = "保守", True
        reason = "财务容量为 Limited（受限），优先保障应急与现金流，将非保守意愿封顶为保守。"
    elif band == "Resilient" and normalized == "激进":
        target, rewritten = "平衡", True
        reason = "财务容量为 Resilient（中等承受），激进意愿超出抗波动缓冲，下调为平衡。"
    elif band == "unknown":
        reason = "容量未评估（unknown），未启用容量封顶；请在补充财务信息前保持审慎。"
    return {
        "willingness": normalized, "capacity_band": band, "adjusted_willingness": target,
        "rewritten": rewritten, "guardrail_applied": rewritten,
        "unassessed": band == "unknown", "reason": reason,
    }


# ---------- R2–R5 策略模板（方案 §6.5，参考 ma_robo 并接入 S3 选择树） ----------

def _ranges(eq: tuple[float, float], bond: tuple[float, float],
            cash: tuple[float, float]) -> dict[str, list[float]]:
    return {"equity": [eq[0], eq[1]], "bond": [bond[0], bond[1]], "cash": [cash[0], cash[1]]}


def _template(level: str, label: str, pool: str, eq, bond, cash, modes: tuple[str, ...],
              note: str) -> dict:
    return {
        "level": level, "label": label, "pool_scope": pool, "universe": pool,
        "equity_cap": EQUITY_CAPS[level], "single_cap": SINGLE_CAPS[level],
        "asset_ranges": _ranges(eq, bond, cash), "stock_bond_cash": _ranges(eq, bond, cash),
        "allowed_optimizers": list(modes), "note": note,
    }


RISK_TEMPLATES: dict[str, dict] = {
    "R1": _template("R1", "保守", "货币工具/现金管理类教学标的（不配置股票）",
                    (0.0, 0.0), (0.0, 0.0), (1.0, 1.0), ("min_volatility",),
                    "权益上限 0%，不进入股票组合优化。"),
    "R2": _template("R2", "稳健", "利率债/国债 ETF 为主、少量宽基低波权益",
                    (0.0, 0.10), (0.50, 1.0), (0.05, 0.50), ("min_volatility", "hrp", "min_turnover"),
                    "优先控制回撤，权益暴露严格不超过 10%。"),
    "R3": _template("R3", "平衡", "宽基指数/红利低波与利率债均衡配置",
                    (0.15, 0.35), (0.35, 0.80), (0.05, 0.30), ("max_sharpe", "min_volatility", "hrp", "cvar", "min_turnover"),
                    "股债均衡，允许尾部风险约束与换手约束。"),
    "R4": _template("R4", "成长", "宽基与行业龙头组合、辅以债券缓冲",
                    (0.30, 0.45), (0.20, 0.60), (0.05, 0.20), ("max_sharpe", "hrp", "cvar", "bl", "min_turnover"),
                    "可纳入课堂辩论观点形成 BL 配置，仍受单票与权益上限约束。"),
    "R5": _template("R5", "进取", "宽基、风格与行业标的多元组合（允许较高波动）",
                    (0.35, 0.50), (0.10, 0.50), (0.0, 0.20), ("max_sharpe", "bl", "hrp", "cvar", "herc", "max_assets", "min_turnover"),
                    "权益上限 50%（项目教学合规上限），支持全部课堂优化器族。"),
}


def template_for_level(level: str) -> dict:
    """读取 R1–R5 模板（深拷贝防调用方改坏常量）。"""
    import copy

    if level not in RISK_TEMPLATES:
        raise ValueError(f"未知风险等级: {level!r}（可选 R1-R5）")
    return copy.deepcopy(RISK_TEMPLATES[level])


def load_risk_bands(path: str | Path | None = None) -> dict:
    """读取并校验校准 JSON（校验失败显式报错，不静默退回手写阈值）。"""
    target = Path(path or RISK_BANDS_FILE)
    data = json.loads(target.read_text(encoding="utf-8"))
    for field in ("methodology", "n_samples", "seed", "target_split", "cutoffs"):
        if field not in data:
            raise ValueError(f"risk_bands.json 缺少字段: {field}")
    cut = data["cutoffs"]
    t1, t2 = float(cut["conservative_upper"]), float(cut["balanced_upper"])
    if not (math.isfinite(t1) and math.isfinite(t2) and 0 < t1 < t2):
        raise ValueError("risk_bands.json 切点非法：须满足有限数且 conservative_upper < balanced_upper")
    return data


def calibrated_willingness_band(score: float, bands: dict | None = None) -> dict:
    """按 risk_bands.json 校准切点把 5–25 意愿分映射到 保守 / 平衡 / 激进 三带。"""
    value = float(score)
    if not math.isfinite(value) or not (5.0 <= value <= 25.0):
        raise ValueError(f"意愿分须在 [5, 25] 有限区间内，收到: {score!r}")
    data = bands or load_risk_bands()
    t1 = float(data["cutoffs"]["conservative_upper"])
    t2 = float(data["cutoffs"]["balanced_upper"])
    band = "保守" if value < t1 else ("平衡" if value < t2 else "激进")
    label = {"保守": "稳健保守意愿带", "平衡": "均衡意愿带", "激进": "进取意愿带"}[band]
    return {
        "score": round(value, 4), "willingness_band": band, "band_label": label,
        "cutoffs": {"conservative_upper": t1, "balanced_upper": t2},
        "methodology": data["methodology"],
    }


#: 意愿带 → 组合建议 R 等级（组合接口 R2–R5 可优化；R1 权益=0 仅返回防御提示）
RECOMMENDED_LEVEL_BY_WILLINGNESS = {
    "保守": "R2", "稳健": "R2", "平衡": "R3", "成长": "R4", "激进": "R5",
}


def recommended_level_for(adjusted_willingness: str, capacity_band: str) -> str:
    """根据护栏后意愿带给出组合建议等级；未评估容量时最高给 R4 保守处理。"""
    level = RECOMMENDED_LEVEL_BY_WILLINGNESS.get(adjusted_willingness, "R3")
    if capacity_band == "unknown" and level == "R5":
        return "R4"
    return level
