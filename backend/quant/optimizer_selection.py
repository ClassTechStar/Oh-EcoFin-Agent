"""优化器选择树与辩论观点 → Black-Litterman 输入（方案 §8、S1→S3 衔接）。"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from backend.quant.capacity import template_for_level
from backend.quant.optimizer_modes import (
    BL_VIEWS_DISCLAIMER,
    SUPPORTED_MODES,
    risk_covariance,
)

MODE_LABELS = {
    "max_sharpe": "最大夏普（均值方差）",
    "min_volatility": "最小波动率",
    "hrp": "层次风险平价 HRP",
    "herc": "层次等风险贡献 HERC",
    "cvar": "最小 CVaR（尾部风险）",
    "bl": "Black-Litterman（融合观点）",
    "min_turnover": "换手约束优化",
    "max_assets": "标的数上限 + 整手分配",
}

#: 观点映射常数：满仓确信度 signal=1.0 对应年化观点超额预期 12%（教学刻度，非收益承诺）
BL_VIEW_ANNUAL_SCALE = 0.12
CORRELATION_LOW_MAX = 0.3
CORRELATION_HIGH_MIN = 0.6


def _normalize_correlation(correlation: str | float) -> tuple[str, float | None]:
    if isinstance(correlation, str):
        key = correlation.strip().lower()
        alias = {"低": "low", "中": "medium", "高": "high"}.get(key, key)
        if alias not in ("low", "medium", "high"):
            raise ValueError(f"未知相关性档位 {correlation!r}（可选 low/medium/high 或数值）")
        representative = {"low": 0.15, "medium": 0.45, "high": 0.75}[alias]
        return alias, representative
    value = float(correlation)
    if not np.isfinite(value) or value < -1.0 or value > 1.0:
        raise ValueError(f"相关系数须在 [-1,1]: {correlation}")
    regime = "low" if value < CORRELATION_LOW_MAX else ("medium" if value < CORRELATION_HIGH_MIN else "high")
    return regime, round(value, 4)


def correlation_regime_for(prices: pd.DataFrame) -> tuple[str, float]:
    """用 pypfopt 风险模型协方差换算相关系数矩阵，取非对角均值判定 low/medium/high。"""
    from pypfopt import risk_models

    S = risk_covariance(prices, "ledoit_wolf")
    corr = risk_models.cov_to_corr(S).to_numpy(dtype=float)
    n = corr.shape[0]
    if n < 2:
        return "medium", 0.0
    upper = corr[np.triu_indices(n, k=1)]
    mean_corr = float(np.nanmean(upper)) if len(upper) else 0.0
    regime, _ = _normalize_correlation(max(-0.99, min(1.0, mean_corr)))
    return regime, round(mean_corr, 4)


def _default_for_level(level: str, correlation_regime: str, n_assets: int) -> tuple[str, str]:
    if level == "R1":
        return "min_volatility", "R1 权益上限为 0，仅适合现金/债券防御池的最小波动配置（不配置股票）。"
    if n_assets < 4:
        mode = "min_volatility" if level in ("R1", "R2", "R3") else "max_sharpe"
        return mode, f"标的数较少（{n_assets}<4），层次聚类样本结构不稳定，采用单点均值方差类优化更稳健。"
    if level == "R2":
        return "min_volatility", "R2 稳健型以控制回撤为先，最小波动率与 R2 模板（单票≤10%、权益≤10%）匹配。"
    if correlation_regime == "high" and level == "R3":
        return "hrp", "组合相关性偏高，R3 使用 HRP 按聚类分散风险，避免单簇高相关资产主导波动。"
    if correlation_regime == "high" and level in ("R4", "R5"):
        return ("herc" if level == "R5" else "hrp",
                f"{level} 且相关性高、标的数适中，采用 {'HERC' if level == 'R5' else 'HRP'} 做层次风险分散。")
    if level == "R3":
        return "min_volatility", "R3 平衡型在中等相关性下优先控制组合波动，再平衡风险与收益。"
    if level == "R4":
        return "max_sharpe", "R4 成长型在中等分散度下采用最大夏普以提升单位波动收益效率。"
    return "max_sharpe", "R5 进取型允许较高波动预算，采用最大夏普追求风险调整后收益。"


def select_optimizer(level: str, n_assets: int, correlation: str | float = "medium", *,
                     has_views: bool = False, has_turnover_budget: bool = False,
                     risk_measure: str | None = None) -> dict[str, Any]:
    """可视化选择树核心：R 等级 × 标的数 × 相关性 → mode + 一句为什么 + 备选 + 模板裁剪记录。"""
    if level not in ("R1", "R2", "R3", "R4", "R5"):
        raise ValueError(f"未知风险等级: {level!r}")
    if int(n_assets) != n_assets or n_assets < 1:
        raise ValueError(f"n_assets 须为正整数，收到 {n_assets!r}")
    regime, corr_val = _normalize_correlation(correlation)
    template = template_for_level(level)
    allowed = [m for m in template["allowed_optimizers"] if m in SUPPORTED_MODES]

    candidates: list[tuple[str, str]] = []
    if has_turnover_budget and "min_turnover" in allowed:
        candidates.append(("min_turnover", "已提供上期持仓 w_prev 与换手预算，开启换手约束直接压低再平衡成本。"))
    if risk_measure == "cvar" and "cvar" in allowed:
        candidates.append(("cvar", "指定尾部风险口径 CVaR，直接最小化预期尾部损失。"))
    if has_views and level in ("R4", "R5") and "bl" in allowed and n_assets >= 4:
        candidates.append(("bl", "已具备课堂辩论多空观点，R4/R5 模板允许 BL，将观点与先验均衡融合形成配置。"))
    default_choice = _default_for_level(level, regime, n_assets)
    candidates.append(default_choice)
    # 备选补充经典教学对照项
    for m in ("min_volatility", "hrp", "cvar", "max_sharpe"):
        if m in allowed:
            candidates.append((m, f"{MODE_LABELS[m]}作为可解释对照备选。"))

    recommended, reason = candidates[0]
    blocked = []
    for cand, cand_reason in candidates:
        if cand in allowed:
            recommended, reason = cand, cand_reason
            break
        blocked.append(cand)

    ordered_alts: list[str] = []
    for cand, _ in candidates:
        if cand in allowed and cand != recommended and cand not in ordered_alts:
            ordered_alts.append(cand)
    for m in allowed:
        if m != recommended and m not in ordered_alts:
            ordered_alts.append(m)
    reason_map = dict(candidates)
    alternatives = [
        {"mode": m, "label": MODE_LABELS.get(m, m), "why": reason_map.get(m, "同风险等级模板内允许的备选优化器。")}
        for m in ordered_alts[:4]
    ]
    return {
        "level": level, "n_assets": int(n_assets), "correlation_regime": regime,
        "correlation_value": corr_val,
        "recommended_mode": recommended, "mode": recommended,
        "reason": reason, "one_liner": reason,
        "alternatives": alternatives, "allowed_by_template": allowed,
        "template_note": template["note"],
        "pool_scope": template["pool_scope"],
        "inputs": {"has_views": bool(has_views), "has_turnover_budget": bool(has_turnover_budget),
                   "risk_measure": risk_measure},
    }


def _extract_signal_items(consensus: dict | list | None) -> list[dict]:
    if consensus is None:
        return []
    if isinstance(consensus, list):
        return [x for x in consensus if isinstance(x, dict)]
    if not isinstance(consensus, dict):
        raise ValueError("debate_consensus 必须是 dict 或 list")
    for key in ("signals", "items", "sections"):
        if isinstance(consensus.get(key), list):
            return [x for x in consensus[key] if isinstance(x, dict)]
    out = []
    for ticker, value in consensus.items():
        if isinstance(value, dict):
            out.append({"ticker": str(ticker), **value})
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            out.append({"ticker": str(ticker), "signal": float(value)})
    return out


def _signal_strength_conf(item: dict) -> tuple[float, float, float, str]:
    raw_sig = item.get("signal", item.get("score", 0.0))
    sig = float(raw_sig or 0.0)
    if not np.isfinite(sig):
        raise ValueError("辩论信号 signal 必须为有限数值")
    sig = max(-1.0, min(1.0, sig))
    st = item.get("strength", item.get("confidence", 1.0))
    strength = max(0.0, min(1.0, float(st if st is not None else 1.0)))
    conf_raw = item.get("confidence")
    conf = (max(0.05, min(1.0, float(conf_raw))) if conf_raw is not None
            else max(0.05, min(1.0, abs(sig) * (0.5 + 0.5 * strength))))
    direction = "偏多" if sig > 0.05 else ("偏空" if sig < -0.05 else "中性")
    return sig, strength, conf, direction


def views_from_debate(consensus: dict | list | None, tickers: list[str]) -> dict:
    """把多空辩论共识转成 Black-Litterman P/Q/置信度结构，并标注“观点来自课堂辩论”。

    支持输入：
    - `{ticker: signal_float}`；
    - `{ticker: {signal, strength, confidence, summary?}}`；
    - 列表 `[{symbol|ticker|code, signal, strength?, confidence?, text?}]` 或含 `signals/items/sections` 的 dict。
    不在当前标的池内的观点记入 `ignored_tickers`，不静默丢弃记录。
    """
    items = _extract_signal_items(consensus)
    pool = list(tickers)
    view_tickers, q_values, confidences, labels = [], [], [], []
    ignored: list[str] = []
    for item in items:
        symbol = str(item.get("ticker") or item.get("symbol") or item.get("code") or "").strip()
        if not symbol or symbol not in pool:
            if symbol:
                ignored.append(symbol)
            continue
        if symbol in view_tickers:
            continue  # 同一标的多轮发言取第一条聚合共识（调用方应传已聚合共识）
        sig, _strength, conf, direction = _signal_strength_conf(item)
        q = round(sig * BL_VIEW_ANNUAL_SCALE, 6)
        view_tickers.append(symbol)
        q_values.append(q)
        confidences.append(round(conf, 4))
        labels.append(f"课堂辩论 {symbol}：{direction}（信号 {sig:+.2f} → 观点年化 {q:+.2%}）")

    if not view_tickers:
        return {}
    n = len(pool)
    P = np.zeros((len(view_tickers), n), dtype=float)
    for row, ticker in enumerate(view_tickers):
        P[row, pool.index(ticker)] = 1.0
    return {
        "P": P.round(6).tolist(), "Q": q_values, "view_confidences": confidences,
        "view_tickers": view_tickers, "view_labels": labels,
        "ignored_tickers": sorted(set(ignored)),
        "source": "classroom_debate_consensus",
        "views_disclaimer": BL_VIEWS_DISCLAIMER,
        "scale_note": f"观点年化预期 Q = signal × {BL_VIEW_ANNUAL_SCALE:.2f}（教学刻度，不构成收益预测）",
    }


def build_turnover_comparison(prices: pd.DataFrame, level: str, equity_cap: float, single_cap: float,
                              chosen_mode: str, w_prev: dict | None, final_weights: dict,
                              opt_extra: dict, *, risk_model: str = "ledoit_wolf") -> dict:
    """构造换手前后对比结构（min_turnover 直接用约束求解前后相对 w_prev 的换手；其余模式给参考口径）。"""
    from backend.quant.optimizer_modes import optimize_portfolio

    use_prev = bool(w_prev) and float(sum(float(v) for v in (w_prev or {}).values())) > 0
    if "turnover_before_l1" in opt_extra and chosen_mode == "min_turnover":
        before = float(opt_extra["turnover_before_l1"])
        after = float(opt_extra["turnover_after_l1"])
        baseline_label = "上期持仓 w_prev" if opt_extra.get("w_prev_source") == "user" else "等权基线（未提供上期持仓）"
        note = "双边 L1 约束前后相对同一基准的换手率对比（单边换手约为一半）"
    else:
        ref_mode = chosen_mode if chosen_mode in ("max_sharpe", "min_volatility") else "min_volatility"
        try:
            ref = optimize_portfolio(prices, level, equity_cap, single_cap, mode=ref_mode, risk_model=risk_model)
            ref_w = ref.weights
        except Exception:
            ref_w = final_weights
        if use_prev:
            total_prev = sum(float(v) for v in (w_prev or {}).values())
            base_w = {s: float((w_prev or {}).get(s, 0.0)) / total_prev for s in prices.columns}
            baseline_label = "上期持仓 w_prev"
        else:
            base_w = {s: 1.0 / len(prices.columns) for s in prices.columns}
            baseline_label = "等权基线（未提供上期持仓）"
        union_keys = sorted(set(ref_w) | set(final_weights) | set(base_w))
        before = round(sum(abs(float(ref_w.get(s, 0.0)) - float(base_w.get(s, 0.0))) for s in union_keys), 6)
        after = round(sum(abs(float(final_weights.get(s, 0.0)) - float(base_w.get(s, 0.0))) for s in union_keys), 6)
        note = ("非换手约束模式展示目标组合相对基准的换手敞口；L1 在持仓键并集（含 511010 防御仓）上计算，"
                "单边换手约为一半（只有 min_turnover 以压低换手为直接约束目标）")
    return {
        "before_l1": before, "after_l1": after,
        "turnover_before_l1": before, "turnover_after_l1": after,
        "before_one_side": round(before / 2, 6), "after_one_side": round(after / 2, 6),
        "change_l1": round(after - before, 6), "baseline": baseline_label,
        "turnover_reduced": bool(after < before - 1e-6),
        "comparison_note": note,
    }
