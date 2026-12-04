'use strict';
/* 目标导向规划（演示版）：养老/教育/购房 + 固定种子蒙特卡洛。
 * 口径对齐 backend/quant/goal_planner.py：几何布朗运动 + 对数财富递推，每期期末投入；
 * 输出 success_probability / p10·p50·p90 / assumptions / suggestions，教学模拟非收益承诺。 */
const { mulberry32 } = require('./util');

const GOAL_LABELS = { retirement: '养老', education: '教育', home_purchase: '购房' };

const RISK_ASSUMPTIONS = {
  R1: { label: '保守', expected_return: 0.02, volatility: 0.01 },
  R2: { label: '稳健', expected_return: 0.04, volatility: 0.05 },
  R3: { label: '平衡', expected_return: 0.06, volatility: 0.10 },
  R4: { label: '成长', expected_return: 0.08, volatility: 0.15 },
  R5: { label: '进取', expected_return: 0.10, volatility: 0.20 },
};

const DISCLAIMER = '教学模拟非收益承诺：结果仅基于上述简化假设与随机抽样，未计入税费、通胀、' +
  '交易成本及个人突发支出，不构成任何投资建议或收益保证。';

const GOAL_ALIASES = {
  retirement: 'retirement', pension: 'retirement', '养老': 'retirement',
  education: 'education', '教育': 'education',
  home_purchase: 'home_purchase', house_purchase: 'home_purchase',
  housing: 'home_purchase', home: 'home_purchase', '购房': 'home_purchase',
};
const FREQUENCIES = { monthly: 12, month: 12, '每月': 12, '月': 12, annual: 1, yearly: 1, year: 1, '每年': 1, '年': 1 };
const RISK_ALIASES = {
  r1: 'R1', r2: 'R2', r3: 'R3', r4: 'R4', r5: 'R5',
  '保守': 'R1', '稳健': 'R2', '平衡': 'R3', '成长': 'R4', '进取': 'R5',
  conservative: 'R1', balanced: 'R3', aggressive: 'R5',
};
const GOAL_NOTES = {
  retirement: '养老规划还需复核通胀、医疗支出及退休后的持续现金流。',
  education: '教育金属于较刚性支出，应结合入学时间与学费调整预留流动性。',
  home_purchase: '购房目标还需预留税费、装修、月供压力与应急资金。',
};

function fail(message) {
  const e = new Error(message);
  e.isValueError = true;
  return e;
}

function finiteNumber(value, field) {
  if (typeof value === 'boolean') throw fail(field + ' 必须是有限数值，不能是布尔值');
  const n = Number(value);
  if (!Number.isFinite(n)) throw fail(field + ' 必须是有限数值，不能为 NaN/Infinity');
  return n;
}

function integer(value, field, min, max) {
  const n = finiteNumber(value, field);
  if (!Number.isInteger(n)) throw fail(field + ' 必须是整数');
  if (n < min || n > max) throw fail(field + ' 必须在 [' + min + ', ' + max + '] 范围内');
  return n;
}

function positive(value, field) {
  const n = finiteNumber(value, field);
  if (n <= 0) throw fail(field + ' 必须大于 0');
  return n;
}

function nonNegative(value, field) {
  const n = finiteNumber(value, field);
  if (n < 0) throw fail(field + ' 不能为负数');
  return n;
}

function normalizeGoal(raw) {
  const key = String(raw).trim().toLowerCase();
  const g = GOAL_ALIASES[key];
  if (!g) throw fail('goal_type（目标类型）非法：' + raw + '；可选 retirement/education/home_purchase（养老/教育/购房）');
  return g;
}

function normalizeFrequency(raw) {
  const key = String(raw).trim().toLowerCase();
  const ppy = FREQUENCIES[key];
  if (!ppy) throw fail('contribution_frequency（现金流频率）必须明确为 monthly（每月）或 annual（每年）');
  return ppy === 12 ? ['monthly', 12] : ['annual', 1];
}

function normalizeRisk(raw) {
  if (raw === undefined || raw === null || raw === '') return 'R3';
  const code = RISK_ALIASES[String(raw).trim().toLowerCase()];
  if (!code) throw fail('risk_level（风险偏好）非法：' + raw + '；可选 R1-R5 或保守/稳健/平衡/成长/进取');
  return code;
}

// Box-Muller 标准正态（确定性 mulberry32）
function makeNormal(seed) {
  const rand = mulberry32(seed >>> 0);
  let spare = null;
  return function () {
    if (spare !== null) { const v = spare; spare = null; return v; }
    let u = 0, v = 0;
    while (u === 0) u = rand();
    while (v === 0) v = rand();
    const mag = Math.sqrt(-2 * Math.log(u));
    spare = mag * Math.sin(2 * Math.PI * v);
    return mag * Math.cos(2 * Math.PI * v);
  };
}

function quantile(sorted, p) {
  if (!sorted.length) return 0;
  const pos = (sorted.length - 1) * p;
  const lo = Math.floor(pos), hi = Math.ceil(pos);
  if (lo === hi) return sorted[lo];
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

function advice(successProbability, contribution, riskCode, goalType) {
  const suggestions = [];
  if (successProbability < 0.5) {
    suggestions.push('当前假设下达标概率偏低，可优先考虑增加定期投入、延长期限或下调目标金额');
  } else if (successProbability < 0.8) {
    suggestions.push('当前计划存在一定缺口风险，建议定期复盘并根据收入变化调整投入');
  } else {
    suggestions.push('多数模拟情景可达标，但仍应保留应急资金并定期复核计划');
  }
  if (contribution === 0) suggestions.push('当前没有追加投入，目标达成主要依赖初始本金和投资收益');
  if (riskCode === 'R4' || riskCode === 'R5') {
    suggestions.push('较高风险假设伴随更大波动，期限较近的刚性目标应谨慎评估回撤承受能力');
  }
  suggestions.push(GOAL_NOTES[goalType]);
  return suggestions;
}

function planGoal(input) {
  const req = input || {};
  const goal = normalizeGoal(req.goal_type);
  const target = positive(req.target_amount, 'target_amount（目标金额）');
  const years = integer(req.years, 'years（年限）', 1, 1000);
  const initial = nonNegative(req.initial_principal === undefined ? 0 : req.initial_principal, 'initial_principal（初始本金）');
  const contribution = nonNegative(req.periodic_contribution === undefined ? 0 : req.periodic_contribution, 'periodic_contribution（定期现金流）');
  const [frequency, periodsPerYear] = normalizeFrequency(req.contribution_frequency);
  const riskCode = normalizeRisk(req.risk_level);
  let simCount = integer(req.n_simulations === undefined ? 1000 : req.n_simulations, 'n_simulations（模拟次数）', 1, 100000);
  const seed = integer(req.seed === undefined ? 42 : req.seed, 'seed（随机种子）', 0, Number.MAX_SAFE_INTEGER);

  const profile = RISK_ASSUMPTIONS[riskCode];
  const annualReturn = req.expected_return === undefined || req.expected_return === null
    ? profile.expected_return : finiteNumber(req.expected_return, 'expected_return（年化收益假设）');
  if (annualReturn <= -1) throw fail('expected_return（年化收益假设）必须大于 -1（即每年最多亏损 100%）');
  const annualVol = req.volatility === undefined || req.volatility === null
    ? profile.volatility : nonNegative(req.volatility, 'volatility（年化波动率）');

  const periodCount = years * periodsPerYear;
  const periodicTotal = contribution * periodCount;
  const cumulative = initial + periodicTotal;
  if (!Number.isFinite(cumulative)) throw fail('initial_principal 与定期现金流的累计投入必须为有限金额');

  // 计算预算：限制总迭代（1e8 级会拖死单进程），超出时按比例下调模拟次数并如实上报
  const MAX_WORK = 6e6;
  if (simCount * periodCount > MAX_WORK) {
    simCount = Math.max(50, Math.floor(MAX_WORK / Math.max(periodCount, 1)));
  }

  const periodVariance = annualVol * annualVol / periodsPerYear;
  const periodVol = annualVol / Math.sqrt(periodsPerYear);
  const periodDrift = Math.log1p(annualReturn) / periodsPerYear - 0.5 * periodVariance;
  const logCash = contribution > 0 ? Math.log(contribution) : -Infinity;
  const normal = makeNormal(seed);
  const logWealth = new Array(simCount);
  for (let i = 0; i < simCount; i++) logWealth[i] = initial > 0 ? Math.log(initial) : -Infinity;

  function logAddExp(a, b) {
    if (a === -Infinity) return b;
    if (b === -Infinity) return a;
    const m = Math.max(a, b);
    return m + Math.log(Math.exp(a - m) + Math.exp(b - m));
  }

  for (let t = 0; t < periodCount; t++) {
    for (let i = 0; i < simCount; i++) {
      const growth = periodVol === 0 ? periodDrift : periodDrift + periodVol * normal();
      logWealth[i] = logAddExp(logWealth[i] + growth, logCash);
    }
  }

  const logTarget = Math.log(target);
  let hits = 0;
  for (let i = 0; i < simCount; i++) if (logWealth[i] >= logTarget) hits++;
  const successProbability = Math.round((hits / simCount) * 1e6) / 1e6;

  const finite = logWealth.filter(v => Number.isFinite(v)).map(v => Math.exp(v)).sort((a, b) => a - b);
  const p10 = Math.round(quantile(finite, 0.10) * 100) / 100;
  const p50 = Math.round(quantile(finite, 0.50) * 100) / 100;
  const p90 = Math.round(quantile(finite, 0.90) * 100) / 100;

  const suggestions = advice(successProbability, contribution, riskCode, goal);
  const assumptions = {
    model: '几何布朗运动 + 对数财富递推',
    goal_type: goal,
    years,
    periods: periodCount,
    contribution_frequency: frequency,
    periods_per_year: periodsPerYear,
    contribution_timing: '每期期末',
    initial_principal: initial,
    periodic_contribution: contribution,
    target_amount: target,
    expected_return: annualReturn,
    expected_return_convention: '年化有效收益',
    volatility: annualVol,
    risk_level: riskCode,
    risk_label: profile.label,
    seed,
    n_simulations: simCount,
    success_definition: '期末资产 >= 目标金额',
    inflation_adjusted: false,
    includes_taxes_fees: false,
    engine: 'node-demo',
  };
  return {
    goal_type: goal,
    goal_label: GOAL_LABELS[goal],
    target_amount: target,
    success_probability: successProbability,
    percentiles: { p10, p50, p90 },
    p10, p50, p90,
    initial_principal: initial,
    periodic_contribution: contribution,
    contribution_frequency: frequency,
    contribution_count: periodCount,
    periodic_contributions_total: periodicTotal,
    cumulative_contributions: cumulative,
    total_contributions: cumulative,
    contributions: {
      initial_principal: initial,
      periodic_amount: contribution,
      frequency,
      count: periodCount,
      periodic_total: periodicTotal,
      total: cumulative,
    },
    assumptions,
    advice: suggestions.join('；'),
    suggestions,
    disclaimer: DISCLAIMER,
  };
}

module.exports = { planGoal, GOAL_LABELS, RISK_ASSUMPTIONS };
