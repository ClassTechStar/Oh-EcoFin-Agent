"""T14/T15 内置策略：MACD、RSI、布林均值回归与网格。

信号统一在当根日线收盘后计算，由 Backtrader 在下一根开盘成交。
本模块不在导入时加载 Backtrader，以保持量化工具冷启动纪律。
"""

from __future__ import annotations

import math
from typing import Any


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


def build_signal_strategy(kind: str, symbol: str, config: dict):
    """延迟导入 Backtrader，构造共用 A 股执行账本的策略类。"""
    import backtrader as bt

    class _NextStrategy(bt.Strategy):
        params = (("symbol", symbol), ("pct_limit", None))

        def __init__(self):
            self._config = config
            self._pending = None
            self._context = None
            self._lots: list[dict] = []
            self.executions: list[dict] = []
            self.skipped: dict[str, int] = {
                "limit_hit": 0, "insufficient_cash": 0, "out_of_range": 0,
            }
            self.equity: list[dict] = []
            self._anchor = None
            self._upper = None
            self._levels: list[dict] = []
            self._queue: list[int] = []
            self._queued: set[int] = set()
            self._budget = 0.0

            if kind == "macd":
                self.macd = bt.ind.MACD(
                    self.data.close,
                    period_me1=config["fast"], period_me2=config["slow"],
                    period_signal=config["signal"],
                )
            elif kind == "rsi":
                # 零波动时 Backtrader 原生 RSI 会 0/0；safediv 给出中性 50。
                self.rsi = bt.ind.RSI(
                    self.data.close, period=config["period"], safediv=True,
                )
            elif kind == "bollinger":
                self.boll = bt.ind.BollingerBands(
                    self.data.close, period=config["period"],
                    devfactor=config["devfactor"],
                )

        def next(self):
            if self.p.pct_limit and len(self.data) >= 2:
                prev_close = self.data.close[-1]
                open_today = self.data.open[0]
                if prev_close:
                    change = abs(open_today / prev_close - 1) * 100
                    if change >= self.p.pct_limit * 0.99:
                        self.skipped["limit_hit"] += 1
                        self._record_equity()
                        return

            if self._pending is not None:
                self._record_equity()
                return

            if kind == "grid":
                self._next_grid()
            else:
                self._next_directional()
            self._record_equity()

        def _next_directional(self) -> None:
            today = self.data.datetime.date(0)
            close = float(self.data.close[0])
            if kind == "macd":
                want_buy = float(self.macd.macd[0]) > float(self.macd.signal[0])
                want_sell = float(self.macd.macd[0]) < float(self.macd.signal[0])
            elif kind == "rsi":
                want_buy = float(self.rsi.rsi[0]) <= self._config["oversold"]
                want_sell = float(self.rsi.rsi[0]) >= self._config["overbought"]
            else:
                top = float(self.boll.top[0])
                bot = float(self.boll.bot[0])
                # 零波动时上下轨与收盘重合，不构成均值回归信号。
                has_bandwidth = top > bot
                want_buy = has_bandwidth and close <= bot
                want_sell = has_bandwidth and close >= top

            if not self.position:
                if want_buy:
                    size = self._allin_size()
                    if size < 100:
                        self.skipped["insufficient_cash"] += 1
                        return
                    self._submit(self.buy(size=size), "buy")
            elif want_sell and any(lot["date"] < today for lot in self._lots):
                self._submit(self.close(), "sell")

        def _next_grid(self) -> None:
            close = float(self.data.close[0])
            if self._anchor is None:
                self._anchor = close
                count = self._config["grid_count"]
                step = self._config["grid_pct"]
                self._budget = float(self.broker.getcash()) / count
                self._levels = [
                    {"price": close * (1 - step * (i + 1)), "lot": None}
                    for i in range(count)
                ]
                self._upper = close * (1 + step * count)
                return

            today = self.data.datetime.date(0)
            # 先处理已持仓档位的止盈；每天最多一笔，成交不确定性最小。
            for i, level in enumerate(self._levels):
                lot = level["lot"]
                if (lot is not None and lot["date"] < today
                        and close >= lot["entry_price"] * (1 + self._config["grid_pct"])):
                    order = self.sell(size=lot["size"])
                    self._submit(order, "sell", level_index=i)
                    return

            lowest = self._levels[-1]["price"]
            if close < lowest or close > self._upper:
                # 越界后撤销尚未执行的陈旧挂单意图，不在区间外继续加仓。
                self._queue.clear()
                self._queued.clear()
                self.skipped["out_of_range"] += 1
                return

            prev_close = float(self.data.close[-1]) if len(self.data) >= 2 else close
            for i, level in enumerate(self._levels):
                if (level["lot"] is None and i not in self._queued
                        and prev_close > level["price"] >= close):
                    self._queue.append(i)
                    self._queued.add(i)

            while self._queue:
                i = self._queue.pop(0)
                self._queued.discard(i)
                level = self._levels[i]
                if level["lot"] is not None:
                    continue
                price = float(self.data.open[0])
                size = int(self._budget * 0.995 / price / 100) * 100
                if size < 100:
                    self.skipped["insufficient_cash"] += 1
                    return
                order = self.buy(size=size)
                self._submit(order, "buy", level_index=i)
                return

        def _submit(self, order, side: str, level_index: int | None = None) -> None:
            # notify_order 收到的可能是克隆对象；用 ref 跟踪，不能比较对象身份。
            # 账本记录信号日，与双均线一致：T 日信号、T+1 买入，
            # 最早 T+1 日发卖出信号、T+2 卖出成交。
            self._pending = order.ref
            self._context = {
                "side": side, "level_index": level_index,
                "signal_date": self.data.datetime.date(0),
            }

        def notify_order(self, order):
            if order.status in (order.Submitted, order.Accepted):
                return
            context = self._context or {}
            if order.status == order.Completed:
                side = "buy" if order.isbuy() else "sell"
                date = self.data.datetime.date(0).isoformat()
                price = round(float(order.executed.price), 4)
                size = int(abs(order.executed.size))
                self.executions.append({
                    "date": date,
                    "side": side,
                    "price": price,
                    "size": size,
                    "commission": round(float(order.executed.comm), 2),
                })
                if side == "buy":
                    lot = {"date": context.get("signal_date"), "size": size,
                           "entry_price": price}
                    self._lots.append(lot)
                    i = context.get("level_index")
                    if kind == "grid" and i is not None:
                        self._levels[i]["lot"] = lot
                else:
                    i = context.get("level_index")
                    if kind == "grid" and i is not None:
                        lot = self._levels[i]["lot"]
                        if lot is not None:
                            self._remove_lot(lot)
                            self._levels[i]["lot"] = None
                    else:
                        self._lots.clear()
            elif order.status in (order.Canceled, order.Margin, order.Rejected):
                if order.isbuy():
                    self.skipped["insufficient_cash"] += 1

            if self._pending == order.ref:
                self._pending = None
                self._context = None

        def _remove_lot(self, target: dict) -> None:
            for i, lot in enumerate(self._lots):
                if lot is target:
                    self._lots.pop(i)
                    return

        def _allin_size(self) -> int:
            from backend.quant.backtest import LOT_SIZE

            cash = self.broker.getcash()
            price = float(self.data.open[0])
            size = int(cash * 0.995 / price / LOT_SIZE) * LOT_SIZE
            return max(size, 0)

        def _record_equity(self) -> None:
            self.equity.append({
                "date": self.data.datetime.date(0).isoformat(),
                "value": round(float(self.broker.getvalue()), 2),
            })

    return _NextStrategy


#: 策略标识 → 策略类。新增策略只需在此注册并实现 defaults/validate/grid/build。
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
