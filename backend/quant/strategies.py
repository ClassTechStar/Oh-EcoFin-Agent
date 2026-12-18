"""T14/T15 内置策略：MACD、RSI、布林均值回归与网格。

信号统一在当根日线收盘后计算，由 Backtrader 在下一根开盘成交。
本模块不在导入时加载 Backtrader，以保持量化工具冷启动纪律。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable


def _integer(name: str, value: Any, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} 必须是整数，收到 {value!r}")
    if value < minimum:
        raise ValueError(f"{name} 必须 >= {minimum}，收到 {value}")
    return value


def _number(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} 必须是数值，收到 {value!r}")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} 必须是有限数值，收到 {value!r}")
    return value


class MACDStrategy:
    """MACD 趋势策略：DIF 在 DEA 上方持有，否则空仓。"""

    NAME = "macd"
    PARAM_GRID = (
        {"fast": 8, "slow": 21, "signal": 5},
        {"fast": 12, "slow": 26, "signal": 9},
    )

    @staticmethod
    def defaults() -> dict:
        return {"fast": 12, "slow": 26, "signal": 9}

    @classmethod
    def validate_params(cls, params: dict) -> dict:
        fast = _integer("fast", params["fast"])
        slow = _integer("slow", params["slow"])
        signal = _integer("signal", params["signal"])
        if fast >= slow:
            raise ValueError(f"MACD fast 必须小于 slow，收到 fast={fast}, slow={slow}")
        return {"fast": fast, "slow": slow, "signal": signal}

    validate = validate_params

    @staticmethod
    def grid() -> list[dict]:
        return [dict(p) for p in MACDStrategy.PARAM_GRID]

    @staticmethod
    def build(symbol: str, fast: int = 12, slow: int = 26, signal: int = 9):
        return build_signal_strategy("macd", symbol, {
            "fast": fast, "slow": slow, "signal": signal,
        })


class RSIStrategy:
    """RSI 均值回归：低于等于 oversold 买入，高于等于 overbought 卖出。"""

    NAME = "rsi"
    PARAM_GRID = (
        {"period": 7, "oversold": 30.0, "overbought": 70.0},
        {"period": 14, "oversold": 30.0, "overbought": 70.0},
    )

    @staticmethod
    def defaults() -> dict:
        return {"period": 14, "oversold": 30.0, "overbought": 70.0}

    @classmethod
    def validate_params(cls, params: dict) -> dict:
        period = _integer("period", params["period"])
        oversold = _number("oversold", params["oversold"])
        overbought = _number("overbought", params["overbought"])
        if not 0 <= oversold <= 100:
            raise ValueError(f"RSI oversold 必须在 [0, 100] 内，收到 {oversold}")
        if not 0 <= overbought <= 100:
            raise ValueError(f"RSI overbought 必须在 [0, 100] 内，收到 {overbought}")
        if oversold >= overbought:
            raise ValueError(
                f"RSI oversold 必须小于 overbought，收到 {oversold} >= {overbought}"
            )
        return {"period": period, "oversold": oversold, "overbought": overbought}

    validate = validate_params

    @staticmethod
    def grid() -> list[dict]:
        return [dict(p) for p in RSIStrategy.PARAM_GRID]

    @staticmethod
    def build(symbol: str, period: int = 14, oversold: float = 30.0,
              overbought: float = 70.0):
        return build_signal_strategy("rsi", symbol, {
            "period": period, "oversold": oversold, "overbought": overbought,
        })


class BollingerStrategy:
    """布林均值回归：收盘触及下轨买入，触及上轨卖出。"""

    NAME = "bollinger"
    PARAM_GRID = (
        {"period": 10, "devfactor": 1.5},
        {"period": 20, "devfactor": 2.0},
    )

    @staticmethod
    def defaults() -> dict:
        return {"period": 20, "devfactor": 2.0}

    @classmethod
    def validate_params(cls, params: dict) -> dict:
        period = _integer("period", params["period"], minimum=2)
        devfactor = _number("devfactor", params["devfactor"])
        if devfactor <= 0:
            raise ValueError(f"布林 devfactor 必须 > 0，收到 {devfactor}")
        return {"period": period, "devfactor": devfactor}

    validate = validate_params

    @staticmethod
    def grid() -> list[dict]:
        return [dict(p) for p in BollingerStrategy.PARAM_GRID]

    @staticmethod
    def build(symbol: str, period: int = 20, devfactor: float = 2.0):
        return build_signal_strategy("bollinger", symbol, {
            "period": period, "devfactor": devfactor,
        })


class GridStrategy:
    """等差价格网格：首根有效收盘为锚，每档独立预算，反弹一个间距止盈。"""

    NAME = "grid"
    PARAM_GRID = (
        {"grid_pct": 0.03, "grid_count": 3},
        {"grid_pct": 0.05, "grid_count": 5},
    )

    @staticmethod
    def defaults() -> dict:
        return {"grid_pct": 0.05, "grid_count": 5}

    @classmethod
    def validate_params(cls, params: dict) -> dict:
        grid_pct = _number("grid_pct", params["grid_pct"])
        grid_count = _integer("grid_count", params["grid_count"])
        if not 0 < grid_pct < 1:
            raise ValueError(f"grid_pct 必须在 (0, 1) 内（小数比例），收到 {grid_pct}")
        if grid_count > 100:
            raise ValueError(f"grid_count 必须 <= 100，收到 {grid_count}")
        return {"grid_pct": grid_pct, "grid_count": grid_count}

    validate = validate_params

    @staticmethod
    def grid() -> list[dict]:
        return [dict(p) for p in GridStrategy.PARAM_GRID]

    @staticmethod
    def build(symbol: str, grid_pct: float = 0.05, grid_count: int = 5):
        return build_signal_strategy("grid", symbol, {
            "grid_pct": grid_pct, "grid_count": grid_count,
        })


# ---------------------------------------------------------------- 规则表驱动的策略工厂

@dataclass(frozen=True)
class SignalRule:
    """一条策略的规则登记：指标初始化 / 入场 / 出场 / 仓位算法 / 风控算法。"""

    setup: Callable | None
    entry: Callable | None
    exit_signal: Callable | None
    sizing: str
    risk: str = "daily_limit"
    mode: str = "directional"


def _setup_macd(strategy, bt, config) -> None:
    strategy.macd = bt.ind.MACD(
        strategy.data.close,
        period_me1=config["fast"], period_me2=config["slow"],
        period_signal=config["signal"],
    )


def _entry_macd(strategy, close: float) -> bool:
    return float(strategy.macd.macd[0]) > float(strategy.macd.signal[0])


def _exit_macd(strategy, close: float) -> bool:
    return float(strategy.macd.macd[0]) < float(strategy.macd.signal[0])


def _setup_rsi(strategy, bt, config) -> None:
    # 零波动时 Backtrader 原生 RSI 会 0/0；safediv 给出中性 50。
    strategy.rsi = bt.ind.RSI(
        strategy.data.close, period=config["period"], safediv=True,
    )


def _entry_rsi(strategy, close: float) -> bool:
    return float(strategy.rsi.rsi[0]) <= strategy._config["oversold"]


def _exit_rsi(strategy, close: float) -> bool:
    return float(strategy.rsi.rsi[0]) >= strategy._config["overbought"]


def _setup_bollinger(strategy, bt, config) -> None:
    strategy.boll = bt.ind.BollingerBands(
        strategy.data.close, period=config["period"],
        devfactor=config["devfactor"],
    )


def _entry_bollinger(strategy, close: float) -> bool:
    top = float(strategy.boll.top[0])
    bot = float(strategy.boll.bot[0])
    # 零波动时上下轨与收盘重合，不构成均值回归信号。
    return top > bot and close <= bot


def _exit_bollinger(strategy, close: float) -> bool:
    top = float(strategy.boll.top[0])
    bot = float(strategy.boll.bot[0])
    return top > bot and close >= top


SIGNAL_RULES: dict[str, SignalRule] = {
    "macd": SignalRule(_setup_macd, _entry_macd, _exit_macd, "all_in"),
    "rsi": SignalRule(_setup_rsi, _entry_rsi, _exit_rsi, "all_in"),
    "bollinger": SignalRule(_setup_bollinger, _entry_bollinger, _exit_bollinger, "all_in"),
    "boll": SignalRule(_setup_bollinger, _entry_bollinger, _exit_bollinger, "all_in"),
    "grid": SignalRule(None, None, None, "grid", "daily_limit", "grid"),
}

def _sizing_all_in(strategy) -> int:
    """全仓买入：按开盘价与现金计算整手数（保留 0.5% 费用缓冲）。"""
    from backend.quant.backtest import LOT_SIZE

    cash = strategy.broker.getcash()
    price = float(strategy.data.open[0])
    size = int(cash * 0.995 / price / LOT_SIZE) * LOT_SIZE
    return max(size, 0)


def _sizing_grid(strategy) -> int:
    """网格单档预算买入：每档独立预算，按开盘价取整手。"""
    price = float(strategy.data.open[0])
    return int(strategy._budget * 0.995 / price / 100) * 100


#: 仓位算法注册表（新增仓位方式在此登记，并在规则里引用其名字）。
SIZING_RULES: dict[str, Callable] = {"all_in": _sizing_all_in, "grid": _sizing_grid}


def _risk_daily_limit(strategy) -> bool:
    """日涨跌停风控：开盘相对昨收偏离达到涨跌停阈值（留 1% 容差）即当日不交易。"""
    if not (strategy.p.pct_limit and len(strategy.data) >= 2):
        return False
    prev_close = strategy.data.close[-1]
    open_today = strategy.data.open[0]
    if not prev_close:
        return False
    change = abs(open_today / prev_close - 1) * 100
    return change >= strategy.p.pct_limit * 0.99


#: 风控算法注册表（返回 True 表示当日应跳过交易）。
RISK_RULES: dict[str, Callable] = {"daily_limit": _risk_daily_limit}


def _init_strategy(strategy, bt, kind: str, config: dict, rule: SignalRule) -> None:
    strategy._kind = kind
    strategy._config = config
    strategy._rule = rule
    strategy._pending = None
    strategy._context = None
    strategy._lots: list[dict] = []
    strategy.executions: list[dict] = []
    strategy.skipped: dict[str, int] = {
        "limit_hit": 0, "insufficient_cash": 0, "out_of_range": 0,
    }
    strategy.equity: list[dict] = []
    strategy._anchor = None
    strategy._upper = None
    strategy._levels: list[dict] = []
    strategy._queue: list[int] = []
    strategy._queued: set[int] = set()
    strategy._budget = 0.0
    if rule.setup is not None:
        rule.setup(strategy, bt, config)


def _next(strategy) -> None:
    risk = RISK_RULES[strategy._rule.risk]
    if risk(strategy):
        strategy.skipped["limit_hit"] += 1
        _record_equity(strategy)
        return
    if strategy._pending is not None:
        _record_equity(strategy)
        return
    if strategy._rule.mode == "grid":
        _next_grid(strategy)
    else:
        _next_directional(strategy)
    _record_equity(strategy)


def _next_directional(strategy) -> None:
    today = strategy.data.datetime.date(0)
    close = float(strategy.data.close[0])
    rule = strategy._rule
    want_buy = rule.entry(strategy, close)
    want_sell = rule.exit_signal(strategy, close)
    if not strategy.position:
        if want_buy:
            size = SIZING_RULES[rule.sizing](strategy)
            if size < 100:
                strategy.skipped["insufficient_cash"] += 1
                return
            _submit(strategy, strategy.buy(size=size), "buy")
    elif want_sell and any(lot["date"] < today for lot in strategy._lots):
        _submit(strategy, strategy.close(), "sell")


def _next_grid(strategy) -> None:
    close = float(strategy.data.close[0])
    config = strategy._config
    if strategy._anchor is None:
        strategy._anchor = close
        count = config["grid_count"]
        step = config["grid_pct"]
        strategy._budget = float(strategy.broker.getcash()) / count
        strategy._levels = [
            {"price": close * (1 - step * (i + 1)), "lot": None}
            for i in range(count)
        ]
        strategy._upper = close * (1 + step * count)
        return

    today = strategy.data.datetime.date(0)
    # 先处理已持仓档位的止盈；每天最多一笔，成交不确定性最小。
    for i, level in enumerate(strategy._levels):
        lot = level["lot"]
        if (lot is not None and lot["date"] < today
                and close >= lot["entry_price"] * (1 + config["grid_pct"])):
            _submit(strategy, strategy.sell(size=lot["size"]), "sell", level_index=i)
            return

    lowest = strategy._levels[-1]["price"]
    if close < lowest or close > strategy._upper:
        # 越界后撤销尚未执行的陈旧挂单意图，不在区间外继续加仓。
        strategy._queue.clear()
        strategy._queued.clear()
        strategy.skipped["out_of_range"] += 1
        return

    _queue_grid_levels(strategy, close)

    while strategy._queue:
        i = strategy._queue.pop(0)
        strategy._queued.discard(i)
        level = strategy._levels[i]
        if level["lot"] is not None:
            continue
        size = SIZING_RULES["grid"](strategy)
        if size < 100:
            strategy.skipped["insufficient_cash"] += 1
            return
        _submit(strategy, strategy.buy(size=size), "buy", level_index=i)
        return


def _queue_grid_levels(strategy, close: float) -> None:
    """把「昨收在上方、今收下穿档位」的价位加入待买入队列（每天最多触发一档）。"""
    prev_close = float(strategy.data.close[-1]) if len(strategy.data) >= 2 else close
    for i, level in enumerate(strategy._levels):
        if (level["lot"] is None and i not in strategy._queued
                and prev_close > level["price"] >= close):
            strategy._queue.append(i)
            strategy._queued.add(i)


def _submit(strategy, order, side: str, level_index: int | None = None) -> None:
    # notify_order 收到的可能是克隆对象；用 ref 跟踪，不能比较对象身份。
    # 账本记录信号日，与双均线一致：T 日信号、T+1 买入，
    # 最早 T+1 日发卖出信号、T+2 卖出成交。
    strategy._pending = order.ref
    strategy._context = {
        "side": side, "level_index": level_index,
        "signal_date": strategy.data.datetime.date(0),
    }


def _notify_order(strategy, order) -> None:
    if order.status in (order.Submitted, order.Accepted):
        return
    context = strategy._context or {}
    if order.status == order.Completed:
        _record_execution(strategy, order, context)
    elif order.status in (order.Canceled, order.Margin, order.Rejected):
        if order.isbuy():
            strategy.skipped["insufficient_cash"] += 1

    if strategy._pending == order.ref:
        strategy._pending = None
        strategy._context = None


def _record_execution(strategy, order, context: dict) -> None:
    side = "buy" if order.isbuy() else "sell"
    date = strategy.data.datetime.date(0).isoformat()
    price = round(float(order.executed.price), 4)
    size = int(abs(order.executed.size))
    strategy.executions.append({
        "date": date,
        "side": side,
        "price": price,
        "size": size,
        "commission": round(float(order.executed.comm), 2),
    })
    if side == "buy":
        lot = {"date": context.get("signal_date"), "size": size,
               "entry_price": price}
        strategy._lots.append(lot)
        i = context.get("level_index")
        if strategy._kind == "grid" and i is not None:
            strategy._levels[i]["lot"] = lot
        return
    i = context.get("level_index")
    if strategy._kind == "grid" and i is not None:
        lot = strategy._levels[i]["lot"]
        if lot is not None:
            _remove_lot(strategy, lot)
            strategy._levels[i]["lot"] = None
    else:
        strategy._lots.clear()


def _remove_lot(strategy, target: dict) -> None:
    for i, lot in enumerate(strategy._lots):
        if lot is target:
            strategy._lots.pop(i)
            return


def _record_equity(strategy) -> None:
    strategy.equity.append({
        "date": strategy.data.datetime.date(0).isoformat(),
        "value": round(float(strategy.broker.getvalue()), 2),
    })


def build_signal_strategy(kind: str, symbol: str, config: dict):
    """延迟导入 Backtrader，按规则表构造共用 A 股执行账本的策略类。"""
    import backtrader as bt

    if kind not in SIGNAL_RULES:
        raise ValueError(f"未登记的信号规则: {kind}")
    rule = SIGNAL_RULES[kind]

    class _NextStrategy(bt.Strategy):
        params = (("symbol", symbol), ("pct_limit", None))

        def __init__(self):
            _init_strategy(self, bt, kind, config, rule)

        def next(self):
            _next(self)

        def notify_order(self, order):
            _notify_order(self, order)

        def _submit(self, order, side: str, level_index: int | None = None) -> None:
            _submit(self, order, side, level_index)

    return _NextStrategy


#: 策略标识 → 策略类。新增策略无需再写 if/elif 分支：在 SIGNAL_RULES 登记一条规则，
#: 同时在本表注册 defaults/validate/grid/build 即可。
STRATEGY_REGISTRY = {
    "macd": MACDStrategy,
    "rsi": RSIStrategy,
    "bollinger": BollingerStrategy,
    "boll": BollingerStrategy,
    "grid": GridStrategy,
}

#: 语义更明确的别名，供调用方发现注册表。
STRATEGIES = STRATEGY_REGISTRY


def get_strategy(name: str):
    if name == "dual_ma":
        from backend.quant.backtest import DualMAStrategy

        return DualMAStrategy
    try:
        return STRATEGY_REGISTRY[name]
    except KeyError:
        supported = ", ".join(sorted({"dual_ma", *STRATEGY_REGISTRY}))
        raise ValueError(f"未知策略 {name!r}；可选: {supported}") from None


def normalize_params(name: str, raw: dict | None) -> dict:
    """补默认值、拒绝未知键并执行各策略自己的可读校验。"""
    spec = get_strategy(name)
    params = dict(raw or {})
    if name == "dual_ma":
        allowed = {"fast", "slow"}
        unknown = set(params) - allowed
        if unknown:
            raise ValueError(f"dual_ma 不支持的参数: {sorted(unknown)}；可选: {sorted(allowed)}")
        fast = _integer("fast", params.get("fast", 5))
        slow = _integer("slow", params.get("slow", 20))
        if fast >= slow:
            raise ValueError(f"双均线 fast 必须小于 slow，收到 fast={fast}, slow={slow}")
        return {"fast": fast, "slow": slow}

    defaults = spec.defaults()
    unknown = set(params) - set(defaults)
    if unknown:
        raise ValueError(
            f"{name} 不支持的参数: {sorted(unknown)}；可选: {sorted(defaults)}"
        )
    merged = {**defaults, **params}
    return spec.validate_params(merged)
