'use strict';
/* T+N 结构化归因（演示版）：四分类、幂等记录、统计聚合。
 * 口径对齐 backend/memory/attribution.py：证据缺省不伪造，accuracy 无人工标注时为 null。 */
const { DISCLAIMER, nowCST } = require('./util');

const CATEGORIES = ['DATA_STALE', 'DEBATE_BIAS', 'FORMULA_MISFIT', 'UNKNOWN'];

// 演示归因样本（合成，用于展示看板；真实记录由 T+N 结算产生）
const DEMO_ATTRIBUTIONS = [
  {
    decision_id: 1, symbol: '600519', category: 'DATA_STALE', status: 'attributed',
    evidence: '六段原文引用：分析师取数日线截至 2026-11-26，与决策日 11-27 存在一日时滞。',
    lesson: '决策前核对快照 as_of 与交易日，必要时降级为“数据滞后”结论。',
    error: '', actual_return: -0.018, data_as_of: '2026-11-27',
    settled_day: '2026-12-02', horizon_days: 5,
    debate_run_id: 'dbg_demo_600519', agent_run_id: '', prompt_hash: 'demo-v1',
    created_at: '2026-12-02 10:00:00', updated_at: '2026-12-02 10:00:00',
  },
  {
    decision_id: 2, symbol: '000001', category: 'DEBATE_BIAS', status: 'attributed',
    evidence: '空头二轮未回应多头关于息差企稳的量化反驳，交叉质询未完成。',
    lesson: '辩论二轮要求逐条回应对方最强论据，否则下调置信度。',
    error: '', actual_return: 0.012, data_as_of: '2026-11-20',
    settled_day: '2026-11-27', horizon_days: 5,
    debate_run_id: 'dbg_demo_000001', agent_run_id: '', prompt_hash: 'demo-v1',
    created_at: '2026-11-27 09:30:00', updated_at: '2026-11-27 09:30:00',
  },
  {
    decision_id: 3, symbol: '300750', category: 'UNKNOWN', status: 'unattributed',
    evidence: '', lesson: '',
    error: '证据不足：该决策缺失六段辩论原文，未做归因。',
    actual_return: null, data_as_of: '2026-11-25', settled_day: '',
    horizon_days: 5, debate_run_id: '', agent_run_id: '', prompt_hash: '',
    created_at: '2026-11-26 15:00:00', updated_at: '2026-11-26 15:00:00',
  },
];

function records(store) {
  if (!store.state.attributions || !store.state.attributions.length) {
    store.state.attributions = DEMO_ATTRIBUTIONS.map(r => ({ ...r }));
    store.saveSoon();
  }
  return store.state.attributions;
}

function matches(rec, q) {
  const eq = (a, b) => String(a).toLowerCase() === String(b).toLowerCase();
  if (q.symbol && !eq(rec.symbol, q.symbol)) return false;
  if (q.category && !CATEGORIES.includes(String(q.category).toUpperCase())) return false;
  if (q.category && !eq(rec.category, q.category)) return false;
  if (q.status && !eq(rec.status, q.status)) return false;
  if (q.verdict && !eq(rec.decision_verdict || '', q.verdict)) return false;
  if (q.debate_run_id && !eq(rec.debate_run_id, q.debate_run_id)) return false;
  if (q.agent_run_id && !eq(rec.agent_run_id, q.agent_run_id)) return false;
  if (q.decision_id && Number(rec.decision_id) !== Number(q.decision_id)) return false;
  if (q.horizon_days && Number(rec.horizon_days) !== Number(q.horizon_days)) return false;
  // 日期区间（data_as_of 优先，回退 created_at）
  const day = String(rec.data_as_of || rec.created_at || '').slice(0, 10);
  const from = q.from || q.start || q.date_from || q.created_from || '';
  const to = q.to || q.end || q.date_to || q.created_to || '';
  if (from && day && day < String(from).slice(0, 10)) return false;
  if (to && day && day > String(to).slice(0, 10)) return false;
  return true;
}

function stats(store, q) {
  const query = q || {};
  const all = records(store);
  const filtered = all.filter(r => matches(r, query));
  const byCategory = Object.fromEntries(CATEGORIES.map(c => [c, 0]));
  const bySymbol = {};
  const statusCounts = {};
  let attrSum = 0;
  let attrCount = 0;
  for (const r of filtered) {
    const cat = CATEGORIES.includes(r.category) ? r.category : 'UNKNOWN';
    byCategory[cat] += 1;
    bySymbol[r.symbol] = (bySymbol[r.symbol] || 0) + 1;
    statusCounts[r.status] = (statusCounts[r.status] || 0) + 1;
    if (typeof r.actual_return === 'number') { attrSum += r.actual_return; attrCount += 1; }
  }
  const total = filtered.length;
  const attributed = statusCounts.attributed || 0;
  const limit = Math.min(Math.max(Number(query.limit) || 100, 1), 500);
  const offset = Math.max(Number(query.offset) || 0, 0);
  const items = filtered
    .slice()
    .sort((a, b) => Number(b.decision_id) - Number(a.decision_id))
    .slice(offset, offset + limit)
    .map(r => ({
      decision_id: r.decision_id,
      id: r.decision_id,
      symbol: r.symbol,
      category: r.category,
      status: r.status,
      attributed: r.status === 'attributed',
      evidence: r.evidence,
      lesson: r.lesson,
      error: r.error,
      actual_return: r.actual_return,
      data_as_of: r.data_as_of,
      settled_day: r.settled_day,
      horizon_days: r.horizon_days,
      debate_run_id: r.debate_run_id,
      agent_run_id: r.agent_run_id,
      decision_verdict: r.decision_verdict || '',
      created_at: r.created_at,
      updated_at: r.updated_at,
    }));
  return {
    total, count: total,
    attributed,
    unattributed: Math.max(0, total - attributed),
    unknown: byCategory.UNKNOWN,
    by_category: byCategory,
    categories: { ...byCategory },
    by_symbol: bySymbol,
    status_counts: statusCounts,
    avg_actual_return: attrCount ? Math.round(attrSum / attrCount * 1e6) / 1e6 : null,
    breakdown: CATEGORIES
      .filter(c => byCategory[c] > 0)
      .map(c => ({ category: c, count: byCategory[c], avg_actual_return: null })),
    items,
    attributions: items,
    limit, offset,
    // 与 Python 版一致：无人工标注样本时不计算准确率（null 而非 0）
    accuracy: null,
    accuracy_sample_count: 0,
    accuracy_status: 'unavailable_without_human_labels',
    accuracy_note: '尚无人工标注的归因正确性样本，accuracy 为 null（不是 0）。',
    ...byCategory,
    disclaimer: '归因仅用于复盘教学，不代表投资建议；样本量与收益均值不构成未来表现或准确率保证。' + DISCLAIMER,
  };
}

module.exports = { stats, CATEGORIES, DEMO_ATTRIBUTIONS };
