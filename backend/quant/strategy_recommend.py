"""按 R1–R5 风险等级推荐两条教学策略、同源指标回测与本地模拟信号消息存储（第二轮 §13 / §2.12#1–4）。

安全红线：
- 所有信号都是**教学模拟信号**（强制 `is_simulation=1`、`live_order_sent=0`、正文带「教学模拟，非交易指令」），
  绝不导入或调用任何券商下单 / execution router；
- 回测只使用 t-1 及以前数据生成信号（`shift(1)` 因果对齐），指标直接复用
  `backend.quant.backtest.metrics_from_returns`（同源年化 244 交易日口径）；
- SQL 全部参数化，分页大小与页码上限强制夹紧，区间跨度最大 5 年防长回测 DoS。
"""

from __future__ import annotations

import math
import re
import uuid
import zlib
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

from backend.quant.backtest import metrics_from_returns
from backend.quant.compliance import EQUITY_CAPS

MAX_BACKTEST_SPAN_DAYS = 366 * 5
MAX_SIGNAL_PAGE_SIZE = 100
MAX_SIGNAL_PAGE_INDEX = 1_000_000
SIMULATION_TAG = "教学模拟，非交易指令"

RISK_LEVELS = ("R1", "R2", "R3", "R4", "R5")
_ALLOWED_SIGNAL_TYPES = frozenset({"rebalance", "risk_alert", "hold", "info"})


def _s(risk_level: str, sid: str, name: str, weights: dict[str, float], equity_syms: tuple[str, ...],
       params: dict[str, Any], style: str, match_reason: str, risk_notice: str) -> dict[str, Any]:
    total = round(sum(weights.values()), 6)
    eq_ratio = round(sum(weights[s] for s in equity_syms if s in weights), 6)
    return {
        "id": sid, "name": name, "risk_level": risk_level, "style": style,
        "symbols": sorted(weights.keys()), "weights": dict(weights),
        "equity_symbols": list(equity_syms), "equity_like_ratio": eq_ratio,
        "equity_cap_limit": EQUITY_CAPS[risk_level],
        "params": dict(params), "match_reason": match_reason, "risk_notice": risk_notice,
        "is_simulation_template": True,
        "weight_sum": total,
    }


#: 每个风险等级**恰好两条**教学策略；权益类权重严格不超过对应 R 等级权益上限
STRATEGY_LIBRARY: dict[str, list[dict[str, Any]]] = {
    "R1": [
        _s("R1", "r1_treasury_cash", "国债货币防守组合",
           {"511010": 0.50, "511260": 0.20, "511880": 0.30}, (),
           {"rule_type": "fixed"}, "保守固收",
           "R1 保守型以本金波动控制为首要目标，本策略权益类敞口 0%，全部配置国债 ETF 与货币类工具。",
           "债券基金仍有利率与净值波动风险，极端情况下可能出现短期浮亏；不构成保本承诺。"),
        _s("R1", "r1_pure_bond_ladder", "短久期纯债阶梯组合",
           {"511010": 0.40, "511260": 0.40, "511880": 0.20}, (),
           {"rule_type": "fixed"}, "纯债阶梯",
           "R1 等级权益上限为 0%，该组合不配置股票类资产，通过短久期债券与货币分散单一券种风险。",
           "利率上行阶段债券价格会下跌，历史收益不代表未来兑付能力。"),
    ],
    "R2": [
        _s("R2", "r2_bond_plus", "稳健固收+低波宽基",
           {"510300": 0.10, "511010": 0.50, "511260": 0.25, "511880": 0.15}, ("510300",),
           {"rule_type": "fixed"}, "固收增强",
           "R2 权益类参考上限 10%，本组合权益类仅 10%，其余 90% 由债券与货币类资产提供缓冲。",
           "权益增强部分仍会带来净值回撤，固收增强不等于保本。"),
        _s("R2", "r2_dividend_guard", "红利低波趋势防御",
           {"510880": 0.08, "511010": 0.52, "511880": 0.40}, ("510880",),
           {"rule_type": "dual_ma", "fast": 5, "slow": 20}, "趋势防御",
           "R2 偏稳健：红利类权益敞口仅 8%（≤10% 上限），叠加双均线趋势过滤降低单边下跌暴露。",
           "均线策略在震荡市可能频繁触发换手并产生交易成本，历史信号不保证未来有效。"),
    ],
    "R3": [
        _s("R3", "r3_core_satellite", "沪深300核心卫星均衡",
           {"510300": 0.20, "510500": 0.12, "511010": 0.43, "511880": 0.25}, ("510300", "510500"),
           {"rule_type": "dual_ma", "fast": 5, "slow": 20}, "核心卫星",
           "R3 平衡型权益类配置 32%（≤35% 上限），以宽基为核心、国债与货币为卫星稳定器。",
           "权益市场系统性下跌时组合净值仍会回撤，趋势过滤存在滞后。"),
        _s("R3", "r3_dividend_balanced", "红利宽基多资产均衡",
           {"510880": 0.18, "510300": 0.15, "511010": 0.47, "511880": 0.20}, ("510880", "510300"),
           {"rule_type": "fixed"}, "多资产均衡",
           "R3 等级下权益类占比 33%（≤35% 上限），红利与宽基风格互补，固定比例定期再平衡便于课堂对照。",
           "风格轮动可能导致阶段性跑输单一指数，再平衡交易存在滑点成本。"),
    ],
    "R4": [
        _s("R4", "r4_growth_trend", "宽基成长趋势增强",
           {"510300": 0.25, "510500": 0.18, "511010": 0.37, "511880": 0.20}, ("510300", "510500"),
           {"rule_type": "dual_ma", "fast": 10, "slow": 30}, "趋势成长",
           "R4 积极型权益类权重 43%（≤45% 上限），配合中期均线过滤保留上行弹性并控制回撤区间。",
           "中等级别以上风险资产占比接近四成，短期回撤可能达到两位数百分比。"),
        _s("R4", "r4_momentum_rotation", "红利宽基动量轮动",
           {"510880": 0.24, "510300": 0.20, "511010": 0.36, "511880": 0.20}, ("510880", "510300"),
           {"rule_type": "momentum", "lookback": 20}, "动量轮动",
           "R4 权益类权重 44%（≤45% 上限），以 20 日动量强弱决定权益仓位暴露，适合演示追涨杀跌边界。",
           "动量因子在市场急转弯时可能出现较大回撤与连续止损信号。"),
    ],
    "R5": [
        _s("R5", "r5_aggressive_ma", "积极双均线进攻组合",
           {"510300": 0.30, "510500": 0.20, "511010": 0.30, "511880": 0.20}, ("510300", "510500"),
           {"rule_type": "dual_ma", "fast": 5, "slow": 20}, "积极均线",
           "R5 积极型权益类权重 50%（等于 R5 上限、不超过适当性红线），短周期均线追求趋势弹性。",
           "高权益敞口伴随高波动与深回撤可能，双均线参数敏感、样本外可能失效。"),
        _s("R5", "r5_momentum_boost", "高弹性动量卫星组合",
           {"510500": 0.28, "510880": 0.20, "511010": 0.32, "511880": 0.20}, ("510500", "510880"),
           {"rule_type": "momentum", "lookback": 15}, "高弹动量",
           "R5 权益类权重 48%（≤50% 上限），提高中证 500 等弹性标的比重并用动量做仓位择时。",
           "本策略为五档中波动最高梯队之一，仅适合风险承受能力强且充分理解回测局限的演示对象。"),
    ],
}


def get_strategies_for_level(level: Any) -> list[dict[str, Any]]:
    lv = str(level or "").strip().upper()
    if lv not in STRATEGY_LIBRARY:
        raise ValueError(f"未知风险等级 {level!r}（仅支持 R1–R5）")
    return [dict(s, weights=dict(s["weights"]), params=dict(s["params"])) for s in STRATEGY_LIBRARY[lv]]


def validate_backtest_params(amount: Any, start_date: Any,
                             end_date: Any) -> tuple[float, str, str]:
    """校验金额 >0 有限、真实起止日期且 start<end、跨度 ≤5 年防 DoS。"""
    if isinstance(amount, bool) or amount is None:
        raise ValueError(f"金额必须为正数（收到 {amount!r}）")
    try:
        amt = float(amount)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"金额必须是数值（收到 {amount!r}）") from exc
    if not math.isfinite(amt) or amt <= 0 or amt > 1e12:
        raise ValueError(f"金额必须在 (0, 1e12] 之间，当前 {amt}")
    try:
        s_d = datetime.strptime(str(start_date)[:10], "%Y-%m-%d").date()
        e_d = datetime.strptime(str(end_date)[:10], "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError("start_date / end_date 必须是真实存在的 YYYY-MM-DD 日期") from exc
    if s_d >= e_d:
        raise ValueError(f"起始日期必须早于结束日期（{s_d} >= {e_d}）")
    if not (date(2000, 1, 1) <= s_d and e_d <= date(2100, 12, 31)):
        raise ValueError("回测日期必须在 2000-01-01 至 2100-12-31 之间")
    if (e_d - s_d).days > MAX_BACKTEST_SPAN_DAYS:
        raise ValueError(f"回测区间跨度超过上限 {MAX_BACKTEST_SPAN_DAYS} 天（防长回测资源耗尽）")
    return amt, s_d.isoformat(), e_d.isoformat()


def synthetic_strategy_prices(symbols: list[str], start_iso: str,
                              end_iso: str) -> pd.DataFrame:
    """为给定标的池生成确定性多标的日线收盘价（零网络零密钥；收益率裁剪在 ±10% 内）。"""
    dates = pd.bdate_range(start=start_iso, end=end_iso)
    if len(dates) < 10:
        raise ValueError(f"区间内工作日仅 {len(dates)} 天（不足 10 个交易日），请拉长回测区间")
    cols: dict[str, np.ndarray] = {}
    for sym in symbols:
        seed = zlib.crc32(str(sym).encode("utf-8")) % 100000 + 23
        rng = np.random.default_rng(seed)
        bond_like = str(sym).startswith(("511", "5118"))
        mu = 0.00012 if bond_like else 0.00045 + (seed % 5) * 0.00006
        sigma = 0.003 if bond_like else 0.012
        rets = np.clip(rng.normal(mu, sigma, size=len(dates)), -0.098, 0.098)
        rets[0] = 0.0
        cols[str(sym)] = 100.0 * np.cumprod(1.0 + rets)
    return pd.DataFrame(cols, index=dates.strftime("%Y-%m-%d"))


def _dual_ma_matrix(base_w: np.ndarray, syms: list[str], eq_syms: set,
                    prices: pd.DataFrame, params: dict) -> np.ndarray:
    fast = max(2, int(params.get("fast", 5)))
    slow = max(fast + 1, int(params.get("slow", 20)))
    close_df = prices.astype(float)
    ma_fast = close_df.rolling(fast, min_periods=1).mean().shift(1)
    ma_slow = close_df.rolling(slow, min_periods=1).mean().shift(1)
    target = np.tile(base_w, (len(prices), 1))
    bond_idx = syms.index("511010") if "511010" in syms else None
    for i, s in enumerate(syms):
        if s not in eq_syms:
            continue
        active = (ma_fast[s] > ma_slow[s]).to_numpy()
        freed = np.where(active, 0.0, base_w[i])
        target[:, i] = np.where(active, base_w[i], 0.0)
        if bond_idx is not None and bond_idx != i:
            target[:, bond_idx] += freed
    return target


def _momentum_matrix(base_w: np.ndarray, syms: list[str], eq_syms: set,
                     prices: pd.DataFrame, params: dict) -> np.ndarray:
    lookback = max(2, int(params.get("lookback", 20)))
    eq_idx = [i for i, s in enumerate(syms) if s in eq_syms]
    if not eq_idx:
        return np.tile(base_w, (len(prices), 1))
    eq_close = close_df_mean(prices, eq_idx)
    mom = (eq_close / eq_close.shift(lookback) - 1.0).shift(1).to_numpy()
    target = np.tile(base_w, (len(prices), 1))
    bond_idx = syms.index("511010") if "511010" in syms else None
    for i in eq_idx:
        active = np.isnan(mom) | (mom > 0)
        freed = np.where(active, 0.0, base_w[i] * 0.5)
        target[:, i] = np.where(active, base_w[i], base_w[i] * 0.5)
        if bond_idx is not None and bond_idx not in eq_idx:
            target[:, bond_idx] += freed
    return target


def _target_weight_matrix(strategy: dict, prices: pd.DataFrame) -> np.ndarray:
    """按策略规则生成因果目标权重矩阵（信号 shift(1)，只用 t-1 及以前收盘数据）。"""
    syms = list(prices.columns)
    base_w = np.array([float(strategy["weights"].get(s, 0.0)) for s in syms], dtype=float)
    eq_syms = set(strategy.get("equity_symbols") or [])
    params = strategy.get("params") or {}
    rule = str(params.get("rule_type") or "fixed")
    t_len = len(prices)
    target = np.tile(base_w, (t_len, 1))
    if t_len > 1 and rule == "dual_ma":
        target = _dual_ma_matrix(base_w, syms, eq_syms, prices, params)
    elif t_len > 1 and rule == "momentum":
        target = _momentum_matrix(base_w, syms, eq_syms, prices, params)
    target = np.maximum(target, 0.0)
    row_sum = np.where(target.sum(axis=1) > 0, target.sum(axis=1), 1.0)
    return target / row_sum[:, None]


def close_df_mean(prices: pd.DataFrame, eq_idx: list[int]) -> pd.Series:
    sub = prices.iloc[:, eq_idx].astype(float)
    return sub.mean(axis=1)


def simulate_strategy(strategy: dict, amount: Any, start_date: Any,
                      end_date: Any, *, prices: pd.DataFrame | None = None) -> dict[str, Any]:
    """执行确定性教学模拟回测，四项指标直接源自 metrics_from_returns 同一日收益序列。"""
    amt, s_iso, e_iso = validate_backtest_params(amount, start_date, end_date)
    symbols = sorted(strategy["weights"].keys())
    px = prices.copy() if prices is not None else synthetic_strategy_prices(symbols, s_iso, e_iso)
    px = px[symbols].dropna(subset=symbols)
    px = px.loc[(px.index.astype(str) >= s_iso) & (px.index.astype(str) <= e_iso)]
    if len(px) < 10:
        raise ValueError(f"起止区间内有效行情交易日不足 10 天（当前 {len(px)} 天）")

    target = _target_weight_matrix(strategy, px)
    close_vals = px[symbols].to_numpy(dtype=float)
    asset_rets = np.zeros_like(close_vals)
    asset_rets[1:] = close_vals[1:] / np.maximum(close_vals[:-1], 1e-12) - 1.0

    fee_rate = float(strategy.get("fee_rate", 0.0003))
    n = len(px)
    daily_rets = np.zeros(n, dtype=float)
    held = target[0].copy()
    turnovers = np.zeros(n, dtype=float)
    for t in range(1, n):
        gross = float(np.dot(held, asset_rets[t]))
        end_val = held * (1.0 + asset_rets[t])
        denom = float(end_val.sum())
        drifted = end_val / denom if denom > 1e-12 else held
        turnover = float(np.abs(target[t] - drifted).sum())
        turnovers[t] = turnover
        daily_rets[t] = gross - turnover * fee_rate
        held = target[t].copy()

    # 净值初始基准 1.0（t=0 建仓净值起点），金额仅做纯线性缩放
    nav = np.cumprod(1.0 + daily_rets)
    equity = [amt * float(v) for v in nav]
    m = metrics_from_returns(pd.Series(daily_rets), [])
    vol = round(float(pd.Series(daily_rets).std() * (244 ** 0.5)), 4) if n > 1 else 0.0

    dates = [str(d)[:10] for d in px.index]
    return {
        "ok": True, "strategy_id": strategy["id"], "strategy_name": strategy["name"],
        "risk_level": strategy["risk_level"], "amount": amt,
        "start_date": s_iso, "end_date": e_iso, "trading_days": int(n),
        "metrics": {
            "annual_return": m.annual_return, "volatility": vol,
            "max_drawdown": m.max_drawdown, "sharpe": m.sharpe,
            "total_return": m.total_return,
        },
        "metrics_source": "backend.quant.backtest.metrics_from_returns",
        "metrics_annualization_days": 244,
        "fee_rate": fee_rate, "total_turnover": round(float(turnovers.sum()), 4),
        "dates": dates, "equity": equity,
        "daily_returns": [float(x) for x in daily_rets],
        "final_equity": equity[-1], "pnl": equity[-1] - amt,
        "execution_note": "信号使用 t-1 收盘数据 shift(1) 因果对齐，t 日生效并按单边换手费率扣减成本。",
        "is_simulation": True, "live_order_sent": False, "execution_router_used": False,
        "disclaimer": f"{SIMULATION_TAG}；历史与模拟回测不构成收益承诺或投资建议。",
    }


def recommend_strategies_with_backtest(level: str, *, amount: Any = 100000,
                                       start_date: Any = "2025-01-02",
                                       end_date: Any = "2026-12-18",
                                       run_backtest: bool = True) -> dict[str, Any]:
    """按风险等级返回恰好两条策略卡及（可选）各自金额区间回测汇总。"""
    strategies = get_strategies_for_level(level)
    cards = []
    for st in strategies:
        card = {**st, "backtest": None}
        if run_backtest:
            card["backtest"] = simulate_strategy(st, amount, start_date, end_date)
        cards.append(card)
    return {
        "ok": True, "risk_level": str(level).upper(), "strategies_count": len(cards),
        "strategies": cards,
        "params_used": {"amount": float(amount), "start_date": str(start_date)[:10],
                        "end_date": str(end_date)[:10], "run_backtest": bool(run_backtest)},
        "advice_disclaimer": "按风险等级匹配的两条教学策略仅供学习比较，不构成个性化投资建议。",
    }


# ---------- 本地模拟信号消息中心 ----------


def build_demo_signal_payloads(strategy: dict, backtest: dict | None = None) -> list[dict]:
    """基于策略权重与（可选）回测结果构造 2 条确定性模拟信号内容（纯函数，不写库）。"""
    top_sym = max(strategy["weights"].items(), key=lambda kv: kv[1])[0]
    mdd = float((backtest or {}).get("metrics", {}).get("max_drawdown", 0.0) or 0.0)
    return [
        {
            "signal_type": "rebalance", "symbol": top_sym,
            "title": f"{strategy['name']} 定期调仓观察信号（{top_sym} 等）",
            "content": (f"按教学规则检查 {strategy['name']} 目标权重：权益类参考占比 "
                        f"{strategy['equity_like_ratio']:.0%}（上限 {strategy['equity_cap_limit']:.0%}），"
                        f"参数 {strategy['params']}。仅作调仓逻辑演示。"),
            "action_hint": "课堂演示：查看权重偏离表，不生成任何真实委托单",
        },
        {
            "signal_type": "risk_alert" if mdd < -0.1 else "risk_alert",
            "symbol": top_sym,
            "title": f"{strategy['name']} 风控复核提醒",
            "content": (f"本策略对应风险等级 {strategy['risk_level']} 的回测最大回撤演示参考为 {mdd:.2%}，"
                        f"{strategy['risk_notice']}"),
            "action_hint": "课堂演示：触发人工复盘提示，实盘开关保持关闭",
        },
    ]


class SignalMessageStore:
    """本地 strategy_signals 表存取：参数化分页、时间倒序、已读持久化，强制模拟标识。"""

    def __init__(self, db):
        self.db = db

    @staticmethod
    def _row_out(row: dict) -> dict:
        return {
            "id": row["id"], "signal_id": row["signal_id"],
            "strategy_id": row["strategy_id"], "strategy_name": row["strategy_name"],
            "risk_level": row["risk_level"], "signal_type": row["signal_type"],
            "symbol": row["symbol"] or "", "title": row["title"], "content": row["content"],
            "action_hint": row["action_hint"],
            "is_read": bool(row["is_read"]), "is_simulation": bool(row["is_simulation"]),
            "live_order_sent": bool(row["live_order_sent"]), "created_at": row["created_at"],
            "simulation_tag": SIMULATION_TAG,
        }

    def create_signal(self, *, strategy_id: str, strategy_name: str, risk_level: str,
                      signal_type: str, title: str, content: str,
                      action_hint: str = "", symbol: str = "") -> dict:
        st = str(signal_type or "info")
        if st not in _ALLOWED_SIGNAL_TYPES:
            raise ValueError(f"非法信号类型: {st!r}")
        sid = f"sig_{uuid.uuid4().hex[:12]}"
        body = str(content or "")[:1800]
        if SIMULATION_TAG not in body:
            body = f"{body}【{SIMULATION_TAG}】"
        created = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
        self.db.execute(
            "INSERT INTO strategy_signals("
            " signal_id, strategy_id, strategy_name, risk_level, signal_type, symbol,"
            " title, content, action_hint, is_read, is_simulation, live_order_sent, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,0,1,0,?)",
            (sid, str(strategy_id)[:64], str(strategy_name)[:120], str(risk_level)[:8], st,
             str(symbol)[:20], str(title)[:200] or "教学模拟信号", body,
             str(action_hint)[:200], created))
        return self.get_signal(sid)

    def get_signal(self, signal_id: str) -> dict | None:
        sid = str(signal_id or "")
        if not re.fullmatch(r"sig_[0-9a-f]{12}", sid):
            return None
        row = self.db.query_one("SELECT * FROM strategy_signals WHERE signal_id=?", (sid,))
        return self._row_out(row) if row else None

    def list_signals(self, *, page: Any = 1, page_size: Any = 20,
                     unread_only: bool = False) -> dict[str, Any]:
        p = min(max(1, int(page)), MAX_SIGNAL_PAGE_INDEX)
        ps = min(max(1, int(page_size)), MAX_SIGNAL_PAGE_SIZE)
        offset = (p - 1) * ps
        where_sql = "WHERE is_read=0" if unread_only else ""
        params: tuple = (ps, offset)
        total_row = self.db.query_one(f"SELECT COUNT(*) AS c FROM strategy_signals {where_sql}")  # noqa: S608 - 常量 SQL 分支
        rows = self.db.query(
            f"SELECT * FROM strategy_signals {where_sql} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",  # noqa: S608
            params)
        unread = self.db.query_one("SELECT COUNT(*) AS c FROM strategy_signals WHERE is_read=0")
        total = int(total_row["c"] if total_row else 0)
        return {
            "items": [self._row_out(r) for r in rows],
            "total": total, "page": p, "page_size": ps,
            "pages": math.ceil(total / ps) if total else 0,
            "unread_count": int(unread["c"] if unread else 0),
            "unread_only": bool(unread_only), "is_simulation_only": True,
            "max_page_size": MAX_SIGNAL_PAGE_SIZE,
        }

    def mark_read(self, signal_id: str) -> dict | None:
        existing = self.get_signal(signal_id)
        if existing is None:
            return None
        self.db.execute("UPDATE strategy_signals SET is_read=1 WHERE signal_id=?", (str(signal_id),))
        return self.get_signal(signal_id)

    def mark_all_read(self) -> dict[str, int]:
        self.db.execute("UPDATE strategy_signals SET is_read=1 WHERE is_read=0")
        return {"unread_count": 0}
