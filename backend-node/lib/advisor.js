'use strict';
/* M11 智能投顾：测评题库 / 计分 / Markowitz（收缩）+ 合规审查链。 */
const { DISCLAIMER, round, ok400, HttpError, hashCode, mulberry32 } = require('./util');

const RISK_QUESTIONS = [
  { qid: 'q1', dimension: '投资经验', question: '您参与股票/基金投资多久了？', options: [
    { text: '没投资过，第一次接触', score: 1 }, { text: '1 年以内', score: 2 },
    { text: '1-3 年', score: 3 }, { text: '3-5 年', score: 4 }, { text: '5 年以上', score: 5 }] },
  { qid: 'q2', dimension: '收益目标', question: '您更接受哪种一年期结果？', options: [
    { text: '稳稳跑赢存款就行（0-3%）', score: 1 }, { text: '略高于通胀（3-6%）', score: 2 },
    { text: '接近市场平均（6-10%）', score: 3 }, { text: '追求较高收益，能接受波动（10-15%）', score: 4 },
    { text: '追求高收益，接受大幅波动（15%+）', score: 5 }] },
  { qid: 'q3', dimension: '亏损容忍', question: '账户短期回撤 20%，您会？', options: [
    { text: '无法接受，立即清仓不再投资', score: 1 }, { text: '卖出大部分，只留少量观察', score: 2 },
    { text: '先观察一段时间再决定', score: 3 }, { text: '按计划继续持有', score: 4 },
    { text: '反而考虑逢低加仓', score: 5 }] },
  { qid: 'q4', dimension: '投资期限', question: '这笔钱预计多久不用？', options: [
    { text: '1 年以内', score: 1 }, { text: '1-3 年', score: 3 }, { text: '3 年以上', score: 5 }] },
  { qid: 'q5', dimension: '财务状况', question: '应急资金可覆盖几个月支出？', options: [
    { text: '没有应急资金', score: 1 }, { text: '3 个月以内', score: 2 },
    { text: '3-6 个月', score: 3 }, { text: '6-12 个月', score: 4 }, { text: '12 个月以上', score: 5 }] },
];

const PROFILES = {
  R1: { label: '保守', equity_cap: 0.0, single_cap: 0.0, drawdown: '≤5%', horizon: '1 年以内', benchmark: '货币基金/存款' },
  R2: { label: '稳健', equity_cap: 0.10, single_cap: 0.10, drawdown: '≤10%', horizon: '1-3 年', benchmark: '纯债/固收+' },
  R3: { label: '平衡', equity_cap: 0.35, single_cap: 0.20, drawdown: '≤15%', horizon: '3 年左右', benchmark: '股债平衡' },
  R4: { label: '成长', equity_cap: 0.45, single_cap: 0.25, drawdown: '≤25%', horizon: '3-5 年', benchmark: '沪深 300' },
  R5: { label: '进取', equity_cap: 0.50, single_cap: 0.30, drawdown: '>25%', horizon: '5 年以上', benchmark: '偏股指数' },
};

const EQUITY_CAPS = { R1: 0.0, R2: 0.10, R3: 0.35, R4: 0.45, R5: 0.50 };
const SINGLE_CAPS = { R1: 0.0, R2: 0.10, R3: 0.20, R4: 0.25, R5: 0.30 };

function mapScoreToLevel(total) {
  if (total <= 7) return 'R1';
  if (total <= 11) return 'R2';
  if (total <= 16) return 'R3';
  if (total <= 21) return 'R4';
  return 'R5';
}

function profileForLevel(level) {
  const p = PROFILES[level];
  if (!p) throw ok400('invalid_level', '未知风险等级: ' + level, 'R1-R5');
  return { level, ...p };
}

function scoreAnswer(question, choiceText) {
  for (const opt of question.options) {
    if (opt.text === choiceText) return opt.score;
  }
  for (let i = 0; i < question.options.length; i++) {
    const opt = question.options[i];
    if (choiceText.endsWith('（' + (i + 1) + '）') || choiceText.endsWith('(' + (i + 1) + ')')) {
      return opt.score;
    }
  }
  throw ok400('invalid_answer', '答案与题库选项不匹配: ' + choiceText, '使用 /api/risk-questions 返回的选项文本');
}

function scoreAnswers(answers) {
  const byQid = new Map(RISK_QUESTIONS.map(q => [q.qid, q]));
  let total = 0;
  for (const a of answers) {
    const q = byQid.get(String(a.qid));
    if (!q) throw ok400('invalid_answer', '未知题目: ' + a.qid, '');
    total += scoreAnswer(q, String(a.choice));
  }
  return [total, mapScoreToLevel(total)];
}

// ---------- 简化优化器 ----------

function isEquity(symbol) {
  return !symbol.startsWith('511') && !symbol.startsWith('51');
}

function synReturns(symbol, n) {
  const rand = mulberry32(hashCode('ret-' + symbol));
  const out = [];
  for (let i = 0; i < n; i++) out.push((rand() - 0.5) * 0.04 + 0.0004);
  return out;
}

function efficientFrontier(symbols, level, equityCap, singleCap) {
  const n = 260;
  const rets = symbols.map(s => synReturns(s, n));
  const mus = rets.map(r => r.reduce((a, b) => a + b, 0) / r.length * 252);
  const vars = rets.map(r => {
    const m = r.reduce((a, b) => a + b, 0) / r.length;
    return r.reduce((a, b) => a + (b - m) ** 2, 0) / (r.length - 1) * 252;
  });
  const shrink = 0.3;
  const weights0 = symbols.map(() => 1 / symbols.length);
  let w = symbols.map((_, i) => 1 / Math.max(vars[i], 1e-6));
  const sum = w.reduce((a, b) => a + b, 0);
  w = w.map(v => v / sum);
  w = w.map((v, i) => v * (1 - shrink) + weights0[i] * shrink);
  w = w.map(v => Math.min(v, singleCap));
  const s2 = w.reduce((a, b) => a + b, 0);
  w = w.map(v => v / s2);
  const weights = {};
  symbols.forEach((s, i) => { weights[s] = round(w[i], 6); });
  const equitySum = symbols.reduce((a, s) => a + (isEquity(s) ? weights[s] : 0), 0);
  let pointWeights = { ...weights };
  if (equitySum > equityCap + 1e-9) {
    const scale = equityCap / equitySum;
    pointWeights = {};
    symbols.forEach(s => { if (isEquity(s)) pointWeights[s] = round(weights[s] * scale, 6); });
    const bondW = round(1 - Object.values(pointWeights).reduce((a, b) => a + b, 0), 6);
    if (bondW > 1e-6) pointWeights['511010'] = bondW;
  }
  const frontier = [];
  const steps = 12;
  for (let i = 0; i < steps; i++) {
    const t = i / (steps - 1);
    const riskAversion = 0.2 + t * 2.8;
    let fw = symbols.map((_, j) => mus[j] / riskAversion / Math.max(vars[j], 1e-6) + 1 / Math.max(vars[j], 1e-6));
    const fs = fw.reduce((a, b) => a + b, 0);
    fw = fw.map(v => v / fs);
    fw = fw.map((v, j) => v * (1 - shrink) + weights0[j] * shrink);
    const fw2 = fw.map(v => Math.min(v, singleCap * (0.5 + 0.5 * t)));
    const fs2 = fw2.reduce((a, b) => a + b, 0);
    const fwNorm = fw2.map(v => v / fs2);
    const ret = symbols.reduce((a, s, j) => a + fwNorm[j] * mus[j], 0);
    const vol = Math.sqrt(symbols.reduce((a, _s, j) => a + fwNorm[j] ** 2 * vars[j], 0));
    frontier.push({
      ret: round(ret, 4), vol: round(vol, 4),
      sharpe: round(ret / Math.max(vol, 1e-9), 4),
      mode: 'target_risk', level,
      weights: Object.fromEntries(symbols.map((s, j) => [s, round(fwNorm[j], 4)])),
    });
  }
  const pwSum = Object.values(pointWeights);
  const retP = symbols.reduce((a, s, j) => a + (pointWeights[s] || 0) * mus[j], 0);
  const volP = Math.sqrt(symbols.reduce((a, s, j) => {
    const wj = pwSum[j] ?? pointWeights[s] ?? 0;
    return a + wj * wj * vars[j];
  }, 0));
  const point = {
    weights: pointWeights, ret: round(retP, 4), vol: round(volP, 4),
    sharpe: round(retP / Math.max(volP, 1e-9), 4), mode: 'max_sharpe', level,
  };
  return { point, frontier, tickers: symbols };
}

// ---------- 合规审查 ----------

function complianceCheck(weights, level) {
  const violations = [];
  const equityCap = EQUITY_CAPS[level];
  const singleCap = SINGLE_CAPS[level];
  const equitySum = Object.entries(weights)
    .reduce((a, [s, w]) => a + (isEquity(s) ? w : 0), 0);
  if (equitySum > equityCap + 1e-6) {
    violations.push({ rule: 'equity_cap', detail: `权益权重 ${(equitySum * 100).toFixed(1)}% 超过 R 级上限 ${(equityCap * 100).toFixed(0)}%` });
  }
  for (const [s, w] of Object.entries(weights)) {
    // 单票上限仅约束权益类（防御性债券仓不占用单票额度）
    if (isEquity(s) && w > singleCap + 1e-6) {
      violations.push({ rule: 'single_cap', detail: `${s} 权重 ${(w * 100).toFixed(1)}% 超过单票上限 ${(singleCap * 100).toFixed(0)}%` });
    }
  }
  return violations;
}

function reviewAdvice(weights, level, statement) {
  const violations = [];
  if (statement) {
    const banned = ['保证收益', '稳赚', '保本高收益', '翻倍', '内幕'];
    for (const b of banned) {
      if (statement.includes(b)) {
        violations.push({ rule: 'statement', detail: '表述包含违规承诺词: ' + b });
      }
    }
    if (!/风险|risk|波动|回撤/i.test(statement)) {
      violations.push({ rule: 'risk_disclosure', detail: '未提示风险，请补充风险揭示' });
    }
  }
  if (weights && Object.keys(weights).length) {
    violations.push(...complianceCheck(weights, level || 'R3'));
  }
  return {
    status: violations.length ? 'attention' : 'passed',
    violations,
    disclaimer: DISCLAIMER,
  };
}

function api(ctx) {
  return {
    riskQuestions() {
      return {
        questions: RISK_QUESTIONS.map(q => ({
          qid: q.qid, dimension: q.dimension, question: q.question,
          options: q.options.map(o => o.text),
        })),
        equity_caps: EQUITY_CAPS,
        disclaimer: DISCLAIMER,
      };
    },
    assess(req) {
      const answers = Array.isArray(req.answers) ? req.answers : [];
      const qids = answers.map(a => String(a.qid || ''));
      if (new Set(qids).size !== qids.length) {
        throw new HttpError(400, '答案存在重复题目');
      }
      const missing = RISK_QUESTIONS.filter(q => !qids.includes(q.qid)).map(q => q.qid);
      if (missing.length) throw new HttpError(400, '缺少题目答案: [' + missing.join(', ') + ']');
      const [total, level] = scoreAnswers(answers);
      const profile = profileForLevel(level);
      return {
        ok: true, score: total, level, profile,
        equity_cap: EQUITY_CAPS[level], single_cap: profile.single_cap,
        disclaimer: DISCLAIMER,
      };
    },
    portfolio(req) {
      const symbols = (req.symbols || []).map(s => String(s).trim().padStart(6, '0'));
      const level = String(req.level || 'R3').toUpperCase();
      if (!PROFILES[level]) throw new HttpError(400, 'level 必须是 R1-R5');
      if (symbols.length < 3 || symbols.length > 10) {
        throw new HttpError(400, '候选标的池需 3-10 只');
      }
      for (const s of symbols) {
        if (!/^\d{6}$/.test(s)) throw new HttpError(400, '非法股票代码: ' + s);
      }
      const caps = EQUITY_CAPS[level], singles = SINGLE_CAPS[level];
      if (level === 'R1') {
        return {
          ok: false, reason: 'R1 等级不配置股票（权益上限 0%）',
          hint: '建议货币基金/存款类资产（演示不涉及）',
          status: 'attention',
          compliance_report: { status: 'attention', violations: [], disclaimer: DISCLAIMER },
          disclaimer: DISCLAIMER,
        };
      }
      const frontier = efficientFrontier(symbols, level, caps, singles);
      const defensive = [];
      const point = { ...frontier.point.weights };
      const equitySum = Object.entries(point).reduce((a, [s, w]) => a + (isEquity(s) ? w : 0), 0);
      if (equitySum > caps + 1e-9) {
        const scale = caps / equitySum;
        for (const s of Object.keys(point)) {
          if (isEquity(s)) point[s] = round(point[s] * scale, 6);
          else delete point[s];
        }
        const bondW = round(1 - Object.values(point).reduce((a, b) => a + b, 0), 6);
        if (bondW > 1e-6) { point['511010'] = bondW; defensive.push('511010'); }
      }
      const violations = complianceCheck(point, level);
      const review = reviewAdvice(point, level, req.statement);
      return {
        ok: violations.length === 0,
        level,
        weights: point,
        point: { ...frontier.point, weights: point },
        frontier: frontier.frontier,
        tickers: frontier.tickers,
        defensive_sleeve: defensive,
        compliance: violations.map(v => v.rule + ': ' + v.detail),
        compliance_report: review,
        status: review.status,
        disclaimer: DISCLAIMER,
      };
    },
    statement(req) {
      const review = reviewAdvice({}, 'R3', String(req.text || ''));
      return { ok: true, ...review };
    },
  };
}

module.exports = { api, RISK_QUESTIONS, EQUITY_CAPS, SINGLE_CAPS, PROFILES, profileForLevel };
