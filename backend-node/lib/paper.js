'use strict';
/* M10 仿真执行：价格由服务端演示快照决定，T+1 / 涨跌停 / 单票与日亏风控。 */
const { DISCLAIMER, round, HttpError, ok400, nowCST } = require('./util');
const { EQUITY_CAPS, SINGLE_CAPS } = require('./advisor');

const INITIAL_CASH = 1000000;

function validateRiskLevel(raw) {
  const level = String(raw || 'R3').trim().toUpperCase();
  if (!EQUITY_CAPS[level]) throw new HttpError(400, '未知风险等级: ' + raw);
  return level;
}

function limitPctFor(symbol, name) {
  if (/^(300|301|688|689)/.test(symbol)) return 20;
  if (/^(83|87|88|43|92)/.test(symbol)) return 30;
  if (String(name || '').includes('ST')) return 5;
  return 10;
}

function checkSuspended() { return false; } // 演示数据无停牌

class PaperBroker {
  constructor(store, bars) {
    this.store = store;
    this.bars = bars;
    if (!store.state.broker) {
      store.state.broker = {
        initial_cash: INITIAL_CASH, cash: INITIAL_CASH,
        positions: {},
        fills: [],
        day_open_equity: INITIAL_CASH,
        trade_date: nowCST().slice(0, 10),
      };
    }
  }

  _b() { return this.store.state.broker; }

  quote(symbol) {
    const bars = this.bars[symbol];
    if (!bars || !bars.length) {
      throw new HttpError(404, '快照无 ' + symbol + '：演示目录仅含部分标的，请更换代码');
    }
    const last = bars[bars.length - 1];
    const price = last.close;
    if (!(price > 0)) throw new HttpError(404, symbol + ' 无有效最新价');
    const pct = last.pct_chg || 0;
    const name = this._nameOf(symbol);
    const limit = limitPctFor(symbol, name);
    const prevClose = price / (1 + pct / 100);
    return {
      symbol,
      name,
      price: round(price, 2),
      pct_chg: pct,
      prev_close: round(prevClose, 4),
      limit_up: round(prevClose * (1 + limit / 100), 2),
      limit_down: round(prevClose * (1 - limit / 100), 2),
      suspended: checkSuspended(),
      data_as_of: last.date,
    };
  }

  _nameOf(symbol) {
    const inst = (this.store.state.catalog_index || {})[symbol];
    return inst || '';
  }

  prices() {
    const out = {};
    for (const [sym, pos] of Object.entries(this._b().positions)) {
      if (pos.qty <= 0) continue;
      const bars = this.bars[sym];
      const price = bars && bars.length ? bars[bars.length - 1].close : pos.avg_cost;
      out[sym] = price > 0 ? price : pos.avg_cost;
    }
    return out;
  }

  totalEquity() {
    const b = this._b();
    const mv = Object.entries(b.positions)
      .reduce((a, [sym, pos]) => a + (this.prices()[sym] || pos.avg_cost) * pos.qty, 0);
    return b.cash + mv;
  }

  accountPayload(riskLevel) {
    const b = this._b();
    const prices = this.prices();
    let marketValue = 0;
    const positions = [];
    for (const [sym, pos] of Object.entries(b.positions)) {
      if (pos.qty <= 0) continue;
      const price = prices[sym] || pos.avg_cost;
      marketValue += pos.qty * price;
      positions.push({
        symbol: sym,
        qty: pos.qty,
        available_qty: pos.available_qty,
        avg_cost: round(pos.avg_cost, 4),
        price: round(price, 2),
        market_value: round(pos.qty * price, 2),
        pnl: round((price - pos.avg_cost) * pos.qty, 2),
        pnl_pct: pos.avg_cost ? round(price / pos.avg_cost - 1, 4) : 0.0,
      });
    }
    const equity = b.cash + marketValue;
    return {
      risk_level: riskLevel,
      initial_cash: round(b.initial_cash, 2),
      cash: round(b.cash, 2),
      market_value: round(marketValue, 2),
      equity: round(equity, 2),
      daily_pnl: round(equity - b.day_open_equity, 2),
      position_ratio: equity ? round(1 - b.cash / equity, 4) : 0.0,
      positions,
      reconcile: { ok: true, diff: 0, market_value: round(marketValue, 2) },
      fills: b.fills.length,
      caps: { equity: EQUITY_CAPS, single: SINGLE_CAPS },
    };
  }

  submitOrder(req) {
    const b = this._b();
    const risk = validateRiskLevel(req.risk_level);
    const symbol = String(req.symbol || '').trim().padStart(6, '0');
    const qty = Number(req.qty);
    const side = String(req.side || '').toLowerCase();
    if (!['buy', 'sell'].includes(side)) throw ok400('invalid_side', 'side 必须是 buy 或 sell', '');
    if (!Number.isInteger(qty) || qty <= 0) throw ok400('invalid_qty', 'qty 必须为正整数', 'A 股以 100 股为一手');
    if (qty % 100 !== 0) throw ok400('invalid_qty', 'qty 必须是 100 的整数倍', 'A 股以 100 股为一手');
    const quote = this.quote(symbol);
    if (quote.suspended) throw ok400('suspended', symbol + ' 已停牌，无法交易', '');
    const orderId = 'ord_' + Math.random().toString(16).slice(2, 10);
    const order = {
      id: orderId, strategy_id: String(req.strategy_id || 'manual'),
      symbol, side, qty, price: quote.price,
      order_type: String(req.order_type || 'market'),
      status: 'pending', risk_decision: null, broker_order_id: null,
      created_at: nowCST(), updated_at: nowCST(),
      fill: null, reason: '',
    };
    const equity = this.totalEquity();
    const dailyPnl = equity - b.day_open_equity;
    const riskEvents = [];
    const pushRisk = (level, gate, rule, detail) => {
      const ev = { level, gate, rule, detail, symbol, order_id: orderId, created_at: nowCST() };
      riskEvents.push(ev);
      this.store.state.risk_events.push(ev);
    };
    if (side === 'buy') {
      if (quote.price >= quote.limit_up) {
        order.status = 'rejected'; order.reason = '涨停价，买入委托无法成交';
        pushRisk('block', 'price_limit', 'limit_up', order.reason);
      } else if (quote.price * qty > b.cash) {
        order.status = 'rejected'; order.reason = '可用资金不足';
        pushRisk('block', 'cash', 'insufficient_cash', order.reason);
      } else if (quote.price * qty > SINGLE_CAPS[risk] * equity) {
        order.status = 'rejected';
        order.reason = '单票市值超过 ' + risk + ' 等级上限（' + (SINGLE_CAPS[risk] * 100).toFixed(0) + '%）';
        pushRisk('block', 'position_limit', 'single_cap', order.reason);
      }
    } else {
      const pos = b.positions[symbol];
      if (!pos || pos.available_qty < qty) {
        order.status = 'rejected'; order.reason = '可用持仓不足（T+1 规则）';
        pushRisk('block', 't_plus_1', 'available_qty', order.reason);
      }
    }
    if (dailyPnl < -0.02 * b.day_open_equity) {
      pushRisk('warn', 'daily_loss', 'daily_loss_limit_2pct',
        '当日亏损已达日亏限制 2%，仅允许减仓');
      if (side === 'buy') {
        order.status = 'rejected';
        order.reason = order.reason || '触发日亏损限制（2%），暂停买入';
      }
    }
    if (order.status !== 'rejected') {
      if (side === 'buy') {
        b.cash -= quote.price * qty;
        const pos = b.positions[symbol] || { qty: 0, available_qty: 0, avg_cost: 0 };
        const totalCost = pos.avg_cost * pos.qty + quote.price * qty;
        pos.qty += qty; // 买入当日不可卖（T+1，available_qty 不变）
        pos.avg_cost = totalCost / pos.qty;
        b.positions[symbol] = pos;
      } else {
        const pos = b.positions[symbol];
        b.cash += quote.price * qty;
        pos.qty -= qty;
        if (pos.qty === 0) delete b.positions[symbol];
      }
      b.fills.push({ symbol, side, qty, price: quote.price, created_at: nowCST() });
      order.status = 'filled';
      order.broker_order_id = 'sim_' + orderId;
      order.fill = { qty, price: quote.price, ts: nowCST() };
      order.reason = '成交（演示撮合：以最新价全量成交）';
    }
    this.store.state.orders.unshift(order);
    while (this.store.state.orders.length > 200) this.store.state.orders.pop();
    this.store.saveSoon();
    order.risk_decision = riskEvents.length
      ? { level: riskEvents[0].level, gates: riskEvents.map(e => e.gate) }
      : { level: 'pass', gates: [] };
    return { ok: order.status === 'filled', order, quote, riskEvents };
  }

  rollDay() {
    const b = this._b();
    for (const pos of Object.values(b.positions)) {
      pos.available_qty = pos.qty; // T+1 解冻
    }
    b.trade_date = nowCST().slice(0, 10);
    b.day_open_equity = this.totalEquity();
    this.store.saveSoon();
  }

  recentOrders(limit, strategyId) {
    let rows = this.store.state.orders.slice(0, limit || 20);
    if (strategyId) rows = rows.filter(r => r.strategy_id === strategyId);
    return rows;
  }

  recentRiskEvents(limit) {
    return this.store.state.risk_events.slice(0, limit || 50);
  }
}

function api(ctx) {
  const broker = ctx.broker;
  return {
    quote(symbol) {
      return { quote: broker.quote(symbol), disclaimer: DISCLAIMER };
    },
    account(riskLevel) {
      return { ...broker.accountPayload(validateRiskLevel(riskLevel)), disclaimer: DISCLAIMER };
    },
    order(req) {
      const result = broker.submitOrder(req);
      return { ...result, account: broker.accountPayload(validateRiskLevel(req.risk_level)), disclaimer: DISCLAIMER };
    },
    orders(limit, strategyId) {
      return { orders: broker.recentOrders(limit, strategyId), disclaimer: DISCLAIMER };
    },
    riskEvents(limit) {
      return { events: broker.recentRiskEvents(limit), disclaimer: DISCLAIMER };
    },
    rollDay(riskLevel) {
      broker.rollDay();
      return { ok: true, account: broker.accountPayload(validateRiskLevel(riskLevel)), disclaimer: DISCLAIMER };
    },
  };
}

module.exports = { PaperBroker, api, validateRiskLevel, limitPctFor };
