"""Backtrader A 股规则回测（完整建模四规则 + 后复权 + 防未来函数）。

规则建模：
| 规则 | 实现 |
|---|---|
| 佣金 万2.5 最低5元 | AShareCommission._getcommission max(fee, 5) |
| 印花税 0.05% 仅卖出 | size<0 分支加 0.0005×成交额 |
| T+1 | 策略层持仓账本：仅允许卖出"昨日及更早"买入的持仓 |
| 涨跌停 | 开盘较昨收触及档位阈值 → 跳过当日下单 |

防未来函数铁律：信号 t 收盘计算、t+1 开盘成交（cheat_on_open=False）。
AKShare 中文列名重映射在 tools/market.get_kline_raw 已归一，此处校验英文列。
backtrader 全部函数内延迟导入（冷启动 <2s 纪律）。
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from backend.quant.policy import policy_version_for
from backend.quant.strategies import (
    STRATEGIES,
    BollingerStrategy,
    GridStrategy,
    MACDStrategy,
    RSIStrategy,
    normalize_params,
)

logger = logging.getLogger(__name__)

COMMISSION_RATE = 0.00025
MIN_COMMISSION = 5.0
STAMP_DUTY = 0.0005
#: 固定单边滑点（快照价成交假设的诚实化：可配置归零，回测口径随报告声明）
SLIPPAGE_RATE = 0.002
INIT_CASH = 1_000_000
LOT_SIZE = 100
#: 权益曲线返回上限（曲线会进模型上下文，避免 token 爆炸）
CURVE_LIMIT = 1200
_UNSET = object()


def validate_columns(df: pd.DataFrame) -> None:
    """AKShare→Backtrader 适配前置校验（最常见的翻车点）。"""
    required = {"open", "high", "low", "close", "volume"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"K线缺列（AKShare 列名漂移？）: {missing}；"
                         "请检查 tools/market.get_kline_raw 的重映射层")


def limit_pct_for(symbol: str, name: str = "") -> float:
    """涨跌停档位（与 data.quality 同口径）。"""
    if "ST" in name.upper():
        return 5.0
    if str(symbol).startswith(("30", "68")):
        return 20.0
    return 10.0


def build_cerebro(df: pd.DataFrame, symbol: str, strategy_cls, strategy_params: dict,
                  cash: float = INIT_CASH, slippage: float = SLIPPAGE_RATE):
    """装配 Cerebro：数据适配 + A股佣金 scheme + 固定比例滑点 + 策略。"""
    import backtrader as bt

    validate_columns(df)
    data = df.set_index("date")
    data.index = pd.to_datetime(data.index)

    class AKShareData(bt.feeds.PandasData):
        params = (
            ("datetime", None), ("open", "open"), ("high", "high"),
            ("low", "low"), ("close", "close"), ("volume", "volume"),
            ("openinterest", -1),
        )

    class AShareCommission(bt.CommInfoBase):
        params = (
            ("commission", COMMISSION_RATE), ("stocklike", True),
            ("commtype", bt.CommInfoBase.COMM_PERC),
            ("stamp_duty", STAMP_DUTY), ("min_commission", MIN_COMMISSION),
        )

        def _getcommission(self, size, price, pseudoexec):
            turnover = abs(size) * price
            fee = max(turnover * self.p.commission, self.p.min_commission)
            if size < 0:  # 印花税只在卖侧
                fee += turnover * self.p.stamp_duty
            return fee

    cerebro = bt.Cerebro(cheat_on_open=False)  # 防未来函数铁律
    cerebro.adddata(AKShareData(dataname=data), name=str(symbol))
    cerebro.broker.setcash(cash)
    cerebro.broker.addcommissioninfo(AShareCommission())
    if slippage > 0:
        # 固定比例滑点（单边）：买卖均按不利方向偏移成交价
        cerebro.broker.set_slippage_perc(perc=slippage, slip_limit=True,
                                         slip_match=True, slip_out=False)
    cerebro.addstrategy(strategy_cls, **strategy_params)
    return cerebro


class DualMAStrategy:
    """双均线策略（全进全出）：T+1 账本 + 涨跌停跳过。工厂方法延迟导入 Backtrader。"""

    PARAM_GRID_FAST = (5, 10, 20)
    PARAM_GRID_SLOW = (20, 60, 120)

    @staticmethod
    def build(symbol: str, fast: int = 5, slow: int = 20):
        import backtrader as bt

        class _DualMA(bt.Strategy):
            params = (("fast", fast), ("slow", slow), ("symbol", symbol),
                      ("pct_limit", None))

            def __init__(self):
                ema_fast = bt.ind.EMA(self.data.close, period=self.p.fast)
                ema_slow = bt.ind.EMA(self.data.close, period=self.p.slow)
                self.crossover = ema_fast - ema_slow  # 信号 t 收盘计算
                self._buy_dates: list = []   # T+1 持仓账本
                self._entry_price = 0.0
                # 可审计输出（截断检验依赖：成交明细 / 拒绝计数 / 权益曲线）
                self.executions: list[dict] = []
                self.skipped: dict[str, int] = {"limit_hit": 0}
                self.equity: list[dict] = []

            def next(self):
                # 涨跌停：开盘较昨收触及档位 → 跳过当日下单（成交假设不成立）
                if self.p.pct_limit and len(self.data) >= 2:
                    prev_close = self.data.close[-1]
                    open_today = self.data.open[0]
                    if prev_close:
                        chg = abs(open_today / prev_close - 1) * 100
                        if chg >= self.p.pct_limit * 0.99:
                            self.skipped["limit_hit"] += 1
                            self._record_equity()
                            return
                today = self.data.datetime.date(0)
                pos = self.position
                if not pos:
                    if self.crossover[0] > 0:
                        self.buy(size=self._allin_size())
                        self._entry_price = float(self.data.open[0])
                        self._buy_dates.append(today)
                else:
                    # T+1：仅允许卖出"昨日及更早"买入的持仓
                    can_sell = any(d < today for d in self._buy_dates)
                    if can_sell and self.crossover[0] < 0:
                        self.close()
                        self._buy_dates = []
                self._record_equity()

            def _record_equity(self) -> None:
                self.equity.append({
                    "date": self.data.datetime.date(0).isoformat(),
                    "value": round(float(self.broker.getvalue()), 2),
                })

            def notify_order(self, order):
                """记录每一笔已成交委托（截断检验的比对基准）。"""
                if order.status != order.Completed:
                    return
                self.executions.append({
                    "date": self.data.datetime.date(0).isoformat(),
                    "side": "buy" if order.isbuy() else "sell",
                    "price": round(float(order.executed.price), 4),
                    "size": int(abs(order.executed.size)),
                    "commission": round(float(order.executed.comm), 2),
                })

            def _allin_size(self) -> int:
                cash = self.broker.getcash()
                price = float(self.data.open[0])
                size = int(cash * 0.995 / price / LOT_SIZE) * LOT_SIZE  # A股一手 100 股
                return max(size, LOT_SIZE)

        return _DualMA

    @staticmethod
    def grid() -> list[dict]:
        """fast ∈ {5,10,20} × slow ∈ {20,60,120}，fast < slow 约束。"""
        out = []
        for f in DualMAStrategy.PARAM_GRID_FAST:
            for s in DualMAStrategy.PARAM_GRID_SLOW:
                if f < s:
                    out.append({"fast": f, "slow": s})
        return out


#: 统一策略注册表（dual_ma 由本文件实现，其余见 strategies.py）。
STRATEGY_REGISTRY = {
    "dual_ma": DualMAStrategy,
    "macd": MACDStrategy,
    "rsi": RSIStrategy,
    "bollinger": BollingerStrategy,
    "grid": GridStrategy,
    **STRATEGIES,
}


@dataclass
class BacktestMetrics:
    total_return: float
    annual_return: float
    sharpe: float
    max_drawdown: float
    win_rate: float
    profit_loss_ratio: float
    trade_count: int


def metrics_from_returns(returns: pd.Series, trade_pnls: list[float]) -> BacktestMetrics:
    """从日收益率序列与交易盈亏提取指标表（纯函数，好单测）。"""
    r = pd.Series(returns).dropna().astype(float)
    total_return = float((1 + r).prod() - 1) if len(r) else 0.0
    annual = float(r.mean() * 244) if len(r) else 0.0
    sharpe = float(r.mean() / r.std() * (244 ** 0.5)) if len(r) > 1 and r.std() else 0.0
    equity = (1 + r).cumprod()
    mdd = float((equity / equity.cummax() - 1).min()) if len(equity) else 0.0
    wins = [p for p in trade_pnls if p > 0]
    losses = [p for p in trade_pnls if p < 0]
    win_rate = len(wins) / len(trade_pnls) if trade_pnls else 0.0
    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = abs(sum(losses) / len(losses)) if losses else 0.0
    plr = avg_win / avg_loss if avg_loss else 0.0
    return BacktestMetrics(
        total_return=round(total_return, 4), annual_return=round(annual, 4),
        sharpe=round(sharpe, 3), max_drawdown=round(mdd, 4),
        win_rate=round(win_rate, 4), profit_loss_ratio=round(plr, 3),
        trade_count=len(trade_pnls),
    )


def pair_round_trips(executions: list[dict]) -> list[dict]:
    """把成交明细配对为完整回合（单仓位全进全出 → 买卖交替）。

    pnl 口径 = 价差 × 股数 − 双边佣金；未平仓的买入不产出回合（诚实反映持仓）。
    """
    trips: list[dict] = []
    open_buy: dict | None = None
    for e in executions:
        if e["side"] == "buy":
            open_buy = e
        elif open_buy is not None:
            size = min(e["size"], open_buy["size"])
            pnl = (e["price"] - open_buy["price"]) * size - e["commission"] - open_buy["commission"]
            trips.append({
                "entry_date": open_buy["date"], "exit_date": e["date"],
                "entry_price": open_buy["price"], "exit_price": e["price"],
                "size": size, "pnl": round(pnl, 2),
            })
            open_buy = None
    return trips


def pair_lot_round_trips(executions: list[dict]) -> list[dict]:
    """网格多仓位回合：FIFO 配对，允许同日多笔买入和逐档卖出。"""
    open_buys: list[dict] = []
    trips: list[dict] = []
    for execution in executions:
        if execution["side"] == "buy":
            entry = dict(execution)
            entry["original_size"] = int(execution["size"])
            open_buys.append(entry)
            continue
        remaining = int(execution["size"])
        while remaining > 0 and open_buys:
            entry = open_buys[0]
            size = min(remaining, int(entry["size"]))
            original_size = int(entry.get("original_size", entry["size"]))
            buy_fee = entry["commission"] * size / original_size
            sell_fee = execution["commission"] * size / execution["size"]
            pnl = ((execution["price"] - entry["price"]) * size
                   - buy_fee - sell_fee)
            trips.append({
                "entry_date": entry["date"], "exit_date": execution["date"],
                "entry_price": entry["price"], "exit_price": execution["price"],
                "size": size, "pnl": round(pnl, 2),
            })
            entry["size"] -= size
            remaining -= size
            if entry["size"] == 0:
                open_buys.pop(0)
    return trips


def _cost_model(slippage: float = SLIPPAGE_RATE) -> dict:
    """成本模型显式回传（让「扣了多少」可复核，而非埋在实现里）。"""
    return {
        "commission_rate": COMMISSION_RATE,
        "min_commission": MIN_COMMISSION,
        "stamp_duty": STAMP_DUTY,
        "slippage": slippage,  # 固定单边滑点（0 = 未建模，口径随报告声明）
        "lot_size": LOT_SIZE,
    }


def run_backtest(df: pd.DataFrame, symbol: str, fast: int | None | object = _UNSET,
                 slow: int | None | object = _UNSET, cash: float = INIT_CASH,
                 slippage: float = SLIPPAGE_RATE, strategy: str = "dual_ma",
                 params: dict | None = None, execution_price: str = "t1_open",
                 **strategy_params) -> dict:
    """策略回测主入口（同步函数，调用方在线程池执行）。

    ``fast/slow`` 的位置参数与旧双均线调用兼容；其他策略参数可直接以关键字
    传入，也可通过 ``params`` 字典传入。返回结构保持既有「可信回测」契约：
    metrics / cost_model / skipped / executions / trades / equity_curve /
    data_asof / provider / warnings。
    """
    if execution_price != "t1_open":
        raise ValueError(
            f"不支持的 execution_price={execution_price!r}：回测固定 execution_price='t1_open'"
            "（信号 t 收盘计算、t+1 开盘成交，禁止同日收盘成交防未来函数）")

    import backtrader as bt

    raw_params = dict(params or {})
    # _UNSET 区分"未传 fast/slow"与"显式传 None"，后者必须被校验拒绝。
    if fast is not _UNSET:
        raw_params["fast"] = fast
    if slow is not _UNSET:
        raw_params["slow"] = slow
    raw_params.update(strategy_params)
    clean_params = normalize_params(strategy, raw_params)

    warnings: list[str] = []
    if df is None or df.empty:
        return {"ok": False, "reason": "K线数据为空", "symbol": symbol,
                "warnings": ["empty dataframe"]}
    df = df.sort_values("date").reset_index(drop=True)
    if len(df) < 60:
        warnings.append(f"样本偏少: {len(df)} 根（指标预热可能不足）")

    # Backtrader 的 EMA/SMMA 在数据短于自身预热期时，runonce 可能越界。
    # 新指标策略统一用事件模式，也保证完整/截断区间走同一执行路径；
    # 双均线保持原 runonce 行为与逐字节结果。
    runonce = strategy == "dual_ma"

    strategy_cls = STRATEGY_REGISTRY[strategy].build(symbol, **clean_params)
    cerebro = build_cerebro(df, symbol, strategy_cls,
                            {"pct_limit": limit_pct_for(symbol)}, cash,
                            slippage=slippage)
    trade_pnls: list[float] = []

    class _TradeRecorder(bt.Analyzer):
        def notify_trade(self, trade):
            if trade.isclosed:
                trade_pnls.append(trade.pnlcomm)

    cerebro.addanalyzer(_TradeRecorder, _name="recorder")
    cerebro.addanalyzer(bt.analyzers.TimeReturn, _name="timereturn",
                        timeframe=bt.TimeFrame.Days)
    result = cerebro.run(runonce=runonce)[0]
    analysis = result.analyzers.timereturn.get_analysis()
    returns = pd.Series(analysis).astype(float)
    executions = list(getattr(result, "executions", []))
    equity = list(getattr(result, "equity", []))
    skipped = dict(getattr(result, "skipped", {}))
    trades = (pair_lot_round_trips(executions) if strategy == "grid"
              else pair_round_trips(executions))
    if strategy == "grid":
        trade_pnls = [t["pnl"] for t in trades]
    m = metrics_from_returns(returns, trade_pnls)

    return {
        "ok": True,
        "symbol": symbol,
        "params": clean_params,
        "policy_version": policy_version_for(strategy),
        "metrics": m.__dict__,
        "final_value": round(float(cerebro.broker.getvalue()), 2),
        # —— 审计字段 ——
        "executions": executions,
        "trades": trades,
        "equity_curve": equity[-CURVE_LIMIT:],
        # 日收益率序列（与 metrics 同源；walk-forward bootstrap CI / 前端误差棒复用）
        "daily_returns": [round(float(x), 6) for x in returns.values],
        "cost_model": _cost_model(slippage),
        "skipped": skipped,
        "data_asof": str(df["date"].iloc[-1])[:10],
        "data_start": str(df["date"].iloc[0])[:10],
        "provider": "dataframe",
        "bars": len(df),
        "warnings": warnings,
    }


def simulate_weight_backtest(df: pd.DataFrame, target_weight: pd.Series, *,
                             execution_price: str = "t1_open",
                             fee_rate: float = 0.0003, stamp_duty: float = STAMP_DUTY,
                             slippage: float = 0.0) -> dict:
    """纯向量化单标的权重回测：显式 ``execution_price='t1_open'``。

    信号权重在 t 收盘计算，推迟到下一交易日（t+1）**开盘价**调仓执行；
    同日收盘成交模式一律拒绝（防前视偏差）。资金按现金+股数自融资记账，买卖扣费用与印花税。
    """
    if execution_price not in ("t1_open", "next_open"):
        raise ValueError(
            f"execution_price 仅支持 't1_open'（收到 {execution_price!r}），禁止信号日收盘成交")
    validate_columns(df)
    ordered_idx = df.sort_values("date").index if "date" in df.columns else df.index
    work = df.loc[ordered_idx]
    w_signal = pd.Series(target_weight).reindex(ordered_idx).to_numpy(dtype=float)
    w_signal = np.nan_to_num(w_signal, nan=0.0)
    w_signal = np.clip(w_signal, 0.0, 1.0)
    # t 收盘信号 → t+1 开盘生效：执行权重序列 = 信号序列右移一根
    w_exec = np.concatenate([[0.0], w_signal[:-1]])
    opens = pd.to_numeric(work["open"], errors="coerce").to_numpy(dtype=float)
    closes = pd.to_numeric(work["close"], errors="coerce").to_numpy(dtype=float)
    dates = [str(d)[:10] for d in (work["date"] if "date" in work.columns else work.index)]

    cash, shares, prev_equity = 1.0, 0.0, 1.0
    daily_rets: list[float] = []
    equity_curve: list[dict] = []
    trades: list[dict] = []
    turnover_sum = 0.0
    for i in range(len(work)):
        op, cp = float(opens[i]), float(closes[i])
        if not np.isfinite(op) or not np.isfinite(cp) or op <= 0:
            daily_rets.append(0.0)
            continue
        equity_open = cash + shares * op
        target_val = float(w_exec[i]) * equity_open
        cur_val = shares * op
        delta_val = target_val - cur_val
        cost = 0.0
        if abs(delta_val) > 1e-12:
            is_buy = delta_val > 0
            exec_value = abs(delta_val)
            fee = exec_value * (fee_rate + slippage) + (exec_value * stamp_duty if not is_buy else 0.0)
            d_shares = (exec_value if is_buy else -exec_value) / op
            if is_buy:
                # 买入现金约束：总花费（成交额+费用）不超过可用现金
                max_spend = max(0.0, cash / (1.0 + fee_rate + slippage))
                if exec_value > max_spend and exec_value > 0:
                    scale = max_spend / exec_value
                    exec_value *= scale
                    d_shares *= scale
                    fee *= scale
            cash = cash - (exec_value if is_buy else -exec_value) - fee
            shares = max(0.0, shares + d_shares)
            cost = fee
            turnover_sum += exec_value
            trades.append({
                "signal_date": dates[i - 1] if i >= 1 else dates[0],
                "date": dates[i], "exec_date": dates[i],
                "side": "buy" if is_buy else "sell",
                "price": round(op, 6), "exec_price": round(op, 6),
                "day_close": round(cp, 6), "cost": round(cost, 6),
            })
        equity_close = cash + shares * cp
        daily_rets.append(equity_close / prev_equity - 1.0 if prev_equity else 0.0)
        prev_equity = equity_close
        equity_curve.append({"date": dates[i], "value": round(equity_close, 6)})

    r = pd.Series(daily_rets)
    m = asdict(metrics_from_returns(r, []))
    m["turnover"] = round(turnover_sum / 2.0, 4)  # 双边成交额/2 相对初始资金近似换手
    m["trade_count"] = len(trades)
    return {
        "ok": True, "execution_price": "t1_open", "metrics": m,
        "final_equity": round(prev_equity, 6), "trades": trades,
        "equity_curve": equity_curve, "daily_returns": [round(x, 6) for x in daily_rets],
        "cost_model": {"fee_rate": fee_rate, "stamp_duty": stamp_duty, "slippage": slippage,
                       "rule": "t_close_signal_t1_open_execution"},
    }


def grid_search(df: pd.DataFrame, symbol: str,
                grid: list[dict] | None = None, strategy: str = "dual_ma",
                cash: float = INIT_CASH,
                slippage: float = SLIPPAGE_RATE,
                raise_invalid: bool = False) -> tuple[dict, float, list[dict]]:
    """样本内参数寻优（全参数网格）。返回 (best_params, best_sharpe, 全部结果)。

    默认保持双均线旧行为：单个组合失败后记录并跳过。显式 ``raise_invalid``
    可让调用方在参数网格全部非法时得到可读 ValueError。
    """
    if strategy == "dual_ma" and grid is None:
        grid = DualMAStrategy.grid()
    else:
        grid = grid or STRATEGY_REGISTRY[strategy].grid()
    results = []
    errors = []
    for params in grid:
        try:
            r = run_backtest(df, symbol, strategy=strategy, params=params,
                             cash=cash, slippage=slippage)
            if not r.get("ok"):
                raise ValueError(r.get("reason", "回测失败"))
            results.append({**r["params"], "sharpe": r["metrics"]["sharpe"],
                            "total_return": r["metrics"]["total_return"]})
        except Exception as e:
            errors.append(str(e))
            logger.warning("策略 %s 网格参数 %s 回测失败: %s", strategy, params, e)
    if not results:
        detail = f": {errors[0]}" if raise_invalid and errors else ""
        raise RuntimeError(f"全网格回测失败{detail}")
    best = max(results, key=lambda x: x["sharpe"])
    best_params = normalize_params(
        strategy,
        {k: v for k, v in best.items() if k not in {"sharpe", "total_return"}},
    )
    return best_params, best["sharpe"], results


def walk_forward_strategy(df: pd.DataFrame, symbol: str, *, strategy: str,
                          param_grid: list[dict] | None = None,
                          max_folds: int = 4, train: int = 504, oos: int = 126,
                          step: int = 126, cash: float = INIT_CASH,
                          slippage: float = SLIPPAGE_RATE,
                          purge: int = 0, embargo: int = 0) -> dict:
    """策略无关的 walk-forward；折分、CI 复用 walkforward.py，并附 PSR/DSR 增量字段。

    默认 purge=0/embargo=0 保留历史小窗口调用兼容；传 purge/embargo 时在训练与样本外间留隔离带。
    """
    from backend.quant.sharpe_stats import summarize_sharpe_significance
    from backend.quant.walkforward import bootstrap_sharpe_ci, make_folds

    normalize_params(strategy, {})  # 提前拒绝未知策略；参数错误由网格逐项报告。
    folds = make_folds(df, train=train, oos=oos, step=step, max_folds=max_folds,
                       purge=purge, embargo=embargo)
    results = []
    pooled_returns: list[float] = []
    for fold in folds:
        best_params, is_sharpe, all_trials = grid_search(
            fold.train_df, symbol, grid=param_grid, strategy=strategy,
            cash=cash, slippage=slippage, raise_invalid=True,
        )
        oos_result = run_backtest(
            fold.oos_df, symbol, strategy=strategy, params=best_params,
            cash=cash, slippage=slippage,
        )
        if not oos_result.get("ok"):
            raise ValueError(f"{symbol} 样本外回测失败: {oos_result.get('reason', '')}")
        oos_sharpe = oos_result["metrics"]["sharpe"]
        daily = oos_result.get("daily_returns") or []
        ci = bootstrap_sharpe_ci(daily)
        decay = oos_sharpe / max(is_sharpe, 1e-9)
        n_trials = max(1, len(all_trials))
        stats = summarize_sharpe_significance(daily, n_trials)
        pooled_returns.extend(daily)
        results.append({
            "fold_id": fold.fold_id, "best_params": best_params,
            "is_sharpe": is_sharpe, "oos_sharpe": oos_sharpe,
            "oos_sharpe_ci": ci, "decay": round(decay, 3),
            "oos_return": oos_result["metrics"]["total_return"],
            "psr": stats["psr"], "dsr": stats["dsr"], "n_trials": n_trials,
        })

    avg_decay = sum(r["decay"] for r in results) / len(results) if results else 0.0
    ci_lo = (round(sum(r["oos_sharpe_ci"][0] for r in results) / len(results), 3)
             if results else 0.0)
    ci_hi = (round(sum(r["oos_sharpe_ci"][1] for r in results) / len(results), 3)
             if results else 0.0)
    n_trials = int(np.median([r["n_trials"] for r in results])) if results else 0
    pooled = (summarize_sharpe_significance(pooled_returns, max(1, n_trials))
              if results else {"psr": 0.0, "dsr": 0.0})
    return {
        "ok": bool(results), "symbol": symbol, "strategy": strategy,
        "folds": results, "avg_decay": round(avg_decay, 3),
        "n_folds": len(results), "oos_sharpe_ci": [ci_lo, ci_hi],
        "psr": pooled["psr"], "dsr": pooled["dsr"], "n_trials": n_trials,
        "purge_bars": int(purge), "embargo_bars": int(embargo),
        "executed": bool(results),
        "interpretation": (
            f"样本外夏普相对样本内平均衰减至 {avg_decay:.0%}"
            f"（bootstrap 95% CI [{ci_lo}, {ci_hi}]）——样本内最优参数不能直接实盘"
            if results else "数据不足，无法切折"
        ),
    }
