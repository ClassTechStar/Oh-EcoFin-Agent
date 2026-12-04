'use strict';
/* 辩论质量度量（演示版）：确定性文本相似度 → 分歧/收敛/理由覆盖率 → debate_score。
 * 口径参考 backend/engine/debate_metrics.py：不强制收敛，低分只产生复核与置信度标记。 */

function unit(v) {
  if (!Number.isFinite(v)) return 0;
  return Math.max(0, Math.min(1, v));
}

function rounded(v) {
  return Math.round(unit(v) * 1e4) / 1e4;
}

// 中文二元 + 英文词 的轻量 token 化（零依赖）
function tokens(text) {
  const s = String(text || '').toLowerCase();
  const out = new Set();
  const ascii = s.match(/[a-z][a-z0-9_]{1,}/g) || [];
  for (const w of ascii) out.add(w);
  const han = s.replace(/[^\u4e00-\u9fa5]/g, '');
  for (let i = 0; i < han.length - 1; i++) out.add(han.slice(i, i + 2));
  return out;
}

function jaccard(a, b) {
  const A = tokens(a), B = tokens(b);
  if (!A.size || !B.size) return 0;
  let inter = 0;
  for (const t of A) if (B.has(t)) inter++;
  return inter / (A.size + B.size - inter);
}

/**
 * @param {object} seg  {analyst, bull_r1, bear_r1, bull_r2, bear_r2, cio, change_reason}
 * @returns {object} debate_metrics（字段对齐后端）
 */
function compute(seg) {
  const s = seg || {};
  const analystAvailable = Boolean(String(s.analyst || '').trim());
  const bull1 = String(s.bull_r1 || '');
  const bear1 = String(s.bear_r1 || '');
  const bull2 = String(s.bull_r2 || '');
  const bear2 = String(s.bear_r2 || '');
  const cio = String(s.cio || '');
  const changeReason = String(s.change_reason || '');

  const initialPair = Boolean(bull1.trim() && bear1.trim());
  const finalPair = Boolean(bull2.trim() && bear2.trim());

  const initial = initialPair ? unit(1 - jaccard(bull1, bear1)) : 0;
  const final = finalPair ? unit(1 - jaccard(bull2, bear2)) : initial;
  const reduction = Math.max(0, initial - final);
  const convergence = initial > 1e-9 ? unit(reduction / initial) : 0;
  const reasonRatio = changeReason.trim() ? 1 : 0;

  const firstCoverage = unit([bull1, bear1].filter(t => t.trim()).length / 2);
  const r2Participation = finalPair ? 1 : 0;
  const cioQuality = cio.trim() ? 1 : 0;
  const segmentCoverage = (Number(analystAvailable) + firstCoverage * 2 +
    r2Participation * 2 + Number(cioQuality)) / 6;

  const engagement = firstCoverage * (0.5 + 0.5 * initial);
  const score = unit(0.25 * engagement + 0.20 * r2Participation +
    0.20 * reasonRatio + 0.25 * cioQuality + 0.10 * convergence);
  const penalty = unit(0.25 * (1 - firstCoverage) + 0.20 * (1 - r2Participation) +
    0.20 * (1 - reasonRatio) + 0.15 * (1 - cioQuality) +
    0.10 * (analystAvailable ? 0 : 1) + 0.10 * final);

  const reasons = [];
  if (initialPair) {
    if (r2Participation < 1) reasons.push('missing_r2');
    if (changeReason.trim() === '' && bull2.trim() !== bull1.trim()) reasons.push('missing_change_reason');
    if (finalPair && final >= 0.6 && convergence < 0.15) reasons.push('unresolved_divergence');
  }

  return {
    initial_divergence: rounded(initial),
    final_divergence: rounded(final),
    convergence_speed: rounded(convergence),
    divergence_reduction: rounded(reduction),
    change_reason_ratio: rounded(reasonRatio),
    first_round_coverage: rounded(firstCoverage),
    first_round_engagement: rounded(engagement),
    r2_participation: rounded(r2Participation),
    cio_completeness: rounded(cioQuality),
    segment_coverage: rounded(segmentCoverage),
    debate_score: rounded(score),
    confidence_penalty: rounded(penalty),
    adjusted_debate_score: rounded(score * (1 - penalty)),
    needs_extra_round: reasons.length > 0,
    extra_round_reasons: reasons,
    initial_pair_available: initialPair,
    final_pair_observed: finalPair,
    revision_required: Boolean(bull2.trim() && bull2.trim() !== bull1.trim()),
    cio_complete: cioQuality >= 1 - 1e-9,
    analyst_available: analystAvailable,
  };
}

module.exports = { compute };
