'use strict';
/* M7 信号与决策：多模型演示信号合成 + 信号历史 + 决策记录。 */
const { DISCLAIMER, round, ok400 } = require('./util');

const DEFAULT_MAX_WEIGHT = 0.2;

function modelOutputs(bars, symbol) {
  const closes = bars.map(b => b.close);
  if (closes.length < 60) throw ok400('insufficient_bars', symbol + ' K线不足', '演示目录标的不足 60 根');
  const n = closes.length;
  const ma = k => closes.slice(n - k).reduce((a, b) => a + b, 0) / k;
  const ma5 = ma(5), ma20 = ma(20);
  const momentum = (closes[n - 1] / closes[n - 21] - 1);
  const reversal = -(closes[n - 1] / ma5 - 1) * 2;
  const volSeries = [];
  for (let i = n - 40; i < n; i++) volSeries.push(closes[i] / closes[i - 1] - 1);
  const mean = volSeries.reduce((a, b) => a + b, 0) / volSeries.length;
  const vol = Math.sqrt(volSeries.reduce((a, b) => a + (b - mean) ** 2, 0) / (volSeries.length - 1));
  const volSignal = -(vol - 0.02) * 4;
  return [
    { model_name: 'momentum_20', value: Math.max(-1, Math.min(1, momentum * 6)), confidence: 0.62, horizon_days: 5, abstained: Math.abs(momentum * 6) < 0.15 },
    { model_name: 'mean_reversion_5', value: Math.max(-1, Math.min(1, reversal)), confidence: 0.55, horizon_days: 3, abstained: Math.abs(reversal) < 0.15 },
    { model_name: 'low_vol_quality', value: Math.max(-1, Math.min(1, volSignal)), confidence: 0.5, horizon_days: 10, abstained: false },
  ];
}

function compose(signals, mode, gross) {
  const longSignals = signals.filter(s => !s.abstained);
  const weights = {};
  const raw = {};
  const convictions = {};
  let total = 0;
  for (const s of longSignals) {
    const v = mode === 'long_only' ? Math.max(0, s.value) : s.value;
    raw[s.model_name] = round(v, 4);
    convictions[s.model_name] = round(s.confidence, 4);
    total += v * s.confidence;
  }
  if (total > 1e-9) {
    for (const s of longSignals) {
      const v = mode === 'long_only' ? Math.max(0, s.value) : s.value;
      let w = v * s.confidence / total * gross;
      if (mode === 'long_only') w = Math.max(0, w);
      weights[s.model_name] = w;
    }
  }
  const flatReason = total <= 1e-9 ? '信号强度不足，策略空仓观望' : '';
  const capped = {};
  let sum = 0;
  for (const [k, w] of Object.entries(weights)) {
    const wc = Math.min(w, DEFAULT_MAX_WEIGHT);
    capped[k] = round(wc, 4);
    sum += wc;
  }
  if (sum > 1e-9 && sum !== gross) {
    for (const k of Object.keys(capped)) capped[k] = round(capped[k] * gross / Math.max(sum, 1e-9), 4);
  }
  return {
    weights: Object.keys(capped).length ? { [Object.keys(capped)[0]]: round(gross, 4) } : {},
    raw_weights: capped,
    convictions,
    flat_reason: flatReason,
    failures: [],
    constraints: [{ type: 'max_weight', cap: DEFAULT_MAX_WEIGHT }],
  };
}

function api(ctx) {
  return {
    preview(symbol, mode, gross) {
      if (!['long_only', 'long_short', 'dollar_neutral'].includes(mode)) {
        throw ok400('invalid_mode', '未知组合模式: ' + mode, 'long_only / long_short / dollar_neutral');
      }
      if (!(gross > 0 && gross <= 1)) throw ok400('invalid_gross', 'gross_target 必须在 (0, 1] 内', '');
      const bars = ctx.bars[symbol];
      if (!bars) throw ok400('insufficient_bars', '快照无 ' + symbol + '：演示目录仅含部分标的', '');
      const models = modelOutputs(bars, symbol);
      const composed = compose(models, mode, gross);
      const payload = {
        ok: true,
        symbol,
        as_of: bars[bars.length - 1].date,
        mode,
        gross_target: gross,
        models: [
          { name: 'momentum_20', approach: '动量跟随', horizon_days: 5 },
          { name: 'mean_reversion_5', approach: '均值回复', horizon_days: 3 },
          { name: 'low_vol_quality', approach: '低波动质量', horizon_days: 10 },
        ],
        signals: models.map(s => ({ ...s, symbol, as_of: bars[bars.length - 1].date, evidence: '演示合成行情计算' })),
        ...composed,
        saved_signals: models.length,
      };
      ctx.store.state.signals.unshift({ ...payload, created_at: require('./util').nowCST() });
      while (ctx.store.state.signals.length > 100) ctx.store.state.signals.pop();
      ctx.store.saveSoon();
      return payload;
    },
    history(symbol, model, limit) {
      let rows = ctx.store.state.signals.slice(0, limit || 50);
      if (symbol) rows = rows.filter(r => r.symbol === symbol);
      if (model) rows = rows.filter(r => (r.models || []).some(m => m.name === model));
      return { signals: rows, disclaimer: DISCLAIMER };
    },
  };
}

module.exports = { api };
