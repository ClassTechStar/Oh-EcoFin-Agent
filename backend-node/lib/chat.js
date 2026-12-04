'use strict';
/* M6 Agent 编排（演示版）：SSE 事件流 + LLM（OpenAI 兼容，GLM/DeepSeek）
 * + 无密钥时确定性降级应答。绑定关系对齐 backend/config.py 的 LLMConfig.bindings()。 */
const { sseFrame, nowCST, randomHex, round } = require('./util');
const debateMetrics = require('./debateMetrics');

const DEBATE_KEYWORDS = ['辩论', '多空', '研判', 'bull', 'bear'];
const ADVISOR_KEYWORDS = ['投顾', '配置', '组合', '资产配置', '理财', '风险测评'];

// ---------- LLM 模型↔密钥绑定（唯一来源；对齐 LLMConfig.bindings()） ----------

const PROVIDERS = {
  primary: {
    tier: 'primary',
    model: process.env.FINAGENT_LLM__PRIMARY_MODEL || 'glm-5.3-flash',
    display_name: 'GLM-5.3-Flash',
    base_url: 'https://open.bigmodel.cn/api/paas/v4',
    envKey: 'FINAGENT_GLM_KEY',
    key_name: 'glm_key',
  },
  economy: {
    tier: 'economy',
    model: process.env.FINAGENT_LLM__ECONOMY_MODEL || 'deepseek-flash',
    display_name: 'DeepSeek-V4.1-Flash',
    base_url: 'https://api.deepseek.com/v1',
    envKey: 'FINAGENT_DEEPSEEK_KEY',
    key_name: 'deepseek_key',
  },
};

function providerKey(ctx, provider) {
  const fromEnv = String(process.env[provider.envKey] || '').trim();
  if (fromEnv) return { key: fromEnv, source: 'environment' };
  const stored = ctx.secrets.getSecret(provider.key_name);
  if (stored) return { key: stored, source: 'encrypted_store' };
  return { key: '', source: 'missing' };
}

// tier → 模型 id / 展示名 / base_url / 密钥名与配置状态（只读，绝不含明文）
function llmBindings(ctx) {
  return Object.values(PROVIDERS).map(p => {
    const { key, source } = providerKey(ctx, p);
    return {
      tier: p.tier,
      model: p.model,
      display_name: p.display_name,
      base_url: p.base_url,
      key_name: p.key_name,
      key_configured: Boolean(key),
      key_source: source,
    };
  });
}

function pickProvider(ctx) {
  for (const p of Object.values(PROVIDERS)) {
    const { key, source } = providerKey(ctx, p);
    if (key) return { ...p, key, source };
  }
  return null;
}

// ---------- 会话事件流 ----------

class SessionStream {
  constructor(store, sid) {
    this.store = store;
    this.sid = sid;
    this.buffer = [];       // [{id, event, payload, frame}]
    this.subs = new Set();  // (frame) => void
  }

  publish(event, payload) {
    const id = this.store.nextEventId(this.sid);
    const frame = sseFrame(id, event, payload);
    const ev = { id, event, payload, frame };
    this.buffer.push(ev);
    while (this.buffer.length > 300) this.buffer.shift();
    this.store.appendEvent(this.sid, id, event, payload);
    for (const fn of [...this.subs]) {
      try { fn(frame); } catch (e) { this.subs.delete(fn); }
    }
    return ev;
  }

  replayFrom(lastEventId, dbRows) {
    const merged = new Map();
    for (const r of dbRows) {
      merged.set(r.id, { id: r.id, event: r.event, payload: r.payload, frame: sseFrame(r.id, r.event, r.payload) });
    }
    for (const ev of this.buffer) {
      if (ev.id > lastEventId) merged.set(ev.id, ev);
    }
    return [...merged.keys()].sort((a, b) => a - b).map(k => merged.get(k));
  }

  subscribe(fn) { this.subs.add(fn); }
  unsubscribe(fn) { this.subs.delete(fn); }
}

class Hub {
  constructor(store) {
    this.store = store;
    this.streams = new Map();
  }

  get(sid) {
    if (!this.streams.has(sid)) this.streams.set(sid, new SessionStream(this.store, sid));
    return this.streams.get(sid);
  }
}

// ---------- LLM 客户端（OpenAI 兼容流式） ----------

async function* llmStream(provider, messages, maxTokens) {
  const resp = await fetch(provider.base_url + '/chat/completions', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': 'Bearer ' + provider.key,
    },
    body: JSON.stringify({
      model: provider.model,
      messages,
      stream: true,
      max_tokens: maxTokens || 800,
      temperature: 0.5,
    }),
  });
  if (!resp.ok) {
    const text = await resp.text().catch(() => '');
    throw new Error('LLM HTTP ' + resp.status + ': ' + text.slice(0, 200));
  }
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buf = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const lines = buf.split('\n');
    buf = lines.pop() || '';
    for (const line of lines) {
      const t = line.trim();
      if (!t.startsWith('data:')) continue;
      const data = t.slice(5).trim();
      if (data === '[DONE]') return;
      try {
        const json = JSON.parse(data);
        const delta = (json.choices && json.choices[0] && json.choices[0].delta) || {};
        if (delta.content) yield delta.content;
      } catch (e) { /* 忽略非 JSON 行 */ }
    }
  }
}

function estimateTokens(text) {
  return Math.max(1, Math.round(String(text || '').length / 3));
}

// ---------- 演示降级应答 ----------

function demoAnswer(ctx, message, toolResults) {
  const symMatch = /\b([0-9]{6})\b/.exec(message);
  const lines = [];
  if (toolResults.length) {
    for (const tr of toolResults) {
      if (tr.name === 'symbol_quote') {
        const q = tr.result;
        lines.push('**' + q.name + '（' + q.symbol + '）** 演示快照：最新价 ¥' + q.price +
          '（' + (q.pct_chg >= 0 ? '+' : '') + q.pct_chg + '%），数据截至 ' + q.data_as_of + '。');
      } else if (tr.name === 'catalog_search') {
        lines.push('已检索到 ' + tr.result.total + ' 条匹配标的（演示目录共 ' +
          ctx.catalog.count() + ' 条）。');
      }
    }
  }
  if (symMatch) {
    lines.push('> 教学提示：可继续追问“' + symMatch[1] + ' 多空辩论”，体验结构化研判流程；' +
      '或在「数据分析」页对其数据集运行趋势/相关模块。');
  } else {
    lines.push('这是演示部署（Node.js 演示版后端）：目录、数据集、SQL、分析、报告、审计、模拟盘等确定性链路均可用。');
    lines.push('对话功能支持在「设置」页录入 GLM / DeepSeek 密钥后启用真实 LLM（OpenAI 兼容协议）；未录入时返回本条演示应答。');
  }
  lines.push('');
  lines.push('_所有输出不构成任何投资建议。_');
  return lines.join('\n');
}

// 信源分级（L1 官方/交易所、L2 权威媒体、L3 主流财经、L4 自媒体）
function demoNews(symbol, name) {
  return [
    {
      title: name + '（' + symbol + '）交易所公告：最新披露文件已发布',
      url: 'https://www.sse.com.cn/disclosure/' + symbol,
      grade: 'L1', grade_reason: '交易所官方披露域名',
    },
    {
      title: name + '获机构调研，行业景气度受关注',
      url: 'https://www.cs.com.cn/stock/' + symbol,
      grade: 'L2', grade_reason: '权威财经媒体',
    },
    {
      title: name + '盘中走势与资金流向观察',
      url: 'https://finance.eastmoney.com/a/' + symbol,
      grade: 'L3', grade_reason: '主流财经门户',
    },
    {
      title: '个人博主观点：' + name + '后市推演（仅供讨论）',
      url: 'https://example-blog.local/' + symbol,
      grade: 'L4', grade_reason: '自媒体来源，参考时需交叉验证',
    },
  ];
}

function demoDebateReport(ctx, symbol) {
  const bars = ctx.bars[symbol];
  const asOf = bars && bars.length ? bars[bars.length - 1].date : '2026-11-27';
  const inst = ctx.catalog.get('CN:' + symbol);
  const name = inst ? inst.name : symbol;
  const industry = inst ? inst.industry : '行业';
  let pct = 0;
  if (bars && bars.length > 21) {
    pct = round((bars[bars.length - 1].close / bars[bars.length - 21].close - 1) * 100, 2);
  }
  const verdict = pct > 2 ? 'bullish' : (pct < -2 ? 'bearish' : 'neutral');

  const analyst = '分析师取数：' + name + ' 近 20 日涨跌 ' + pct + '%，所属 ' + industry +
    '；快照 as_of=' + asOf + '，成交与波动率为合成演示口径。';
  const bullR1 = '多头：' + name + ' 近月动量向上，' + industry + '景气度支撑估值修复，量价配合，回调即买入机会。';
  const bearR1 = '空头：短期涨幅已计入预期，估值分位偏高，波动率抬升，警惕均值回复与情绪退潮。';
  const bullR2 = '多头回应：波动率抬升属正常换手，' + industry + '基本面未变，回撤幅度可控，维持逢低配置。';
  const bearR2 = '空头回应：换手不等于承接，若量能萎缩则回撤放大；建议设置止损并降低仓位。';
  const cio = '主持人综述：多空双方已就动量与波动展开交叉质询，综合确定性指标倾向' +
    (verdict === 'bullish' ? '偏多' : verdict === 'bearish' ? '偏空' : '中性') +
    '结论；供课程讨论，不构成投资建议。';
  const changeReason = '空头二轮将论据由“估值分位”调整为“量能萎缩”，理由：首轮估值论据被多头用行业景气反驳。';

  const metrics = debateMetrics.compute({
    analyst, bull_r1: bullR1, bear_r1: bearR1,
    bull_r2: bullR2, bear_r2: bearR2, cio, change_reason: changeReason,
  });

  return {
    symbol,
    verdict,
    thesis_digest: name + ' 近 20 日涨跌 ' + pct + '%（合成演示数据），' +
      (verdict === 'bullish' ? '动量占优，多头论据领先' :
        verdict === 'bearish' ? '回调压力显现，空头论据领先' : '多空均衡，维持中性'),
    sections: [
      { role: 'analyst', title: '分析师取数', text: analyst },
      { role: 'bull', title: '多头陈述', text: bullR1 },
      { role: 'bear', title: '空头质询', text: bearR1 },
      { role: 'bull', title: '多头二轮', text: bullR2, round: 2 },
      { role: 'bear', title: '空头二轮', text: bearR2, round: 2, change_reason: changeReason },
      { role: 'chair', title: '主持人综述', text: cio },
    ],
    citations: [
      { n: 1, tool: 'search', args: { q: name + ' 公告' }, ts: asOf,
        excerpt: '交易所公告披露文件', grade: 'L1', grade_reason: '交易所官方披露域名' },
      { n: 2, tool: 'search', args: { q: name + ' 机构调研' }, ts: asOf,
        excerpt: '机构调研与行业景气跟踪', grade: 'L2', grade_reason: '权威财经媒体' },
      { n: 3, tool: 'search', args: { q: name + ' 资金流向' }, ts: asOf,
        excerpt: '盘中资金流向观察', grade: 'L3', grade_reason: '主流财经门户' },
      { n: 4, tool: 'search', args: { q: name + ' 后市观点' }, ts: asOf,
        excerpt: '个人博主后市推演', grade: 'L4', grade_reason: '自媒体来源，需交叉验证' },
    ],
    debate_metrics: metrics,
    risk_disclosure: '本报告由教学演示智能体生成，不构成任何投资建议。',
    verification_required: metrics.needs_extra_round,
    verification_note: metrics.needs_extra_round
      ? '辩论指标偏低（' + Math.round(metrics.debate_score * 100) + '/100），建议加轮复核。'
      : '',
    meta: { data_as_of: asOf, symbol, name, engine: 'demo-fallback' },
  };
}

// 读取最近一次辩论（供 GET /api/debate/{run_id}）
function getDebateRun(ctx, runId) {
  return (ctx.store.state.debate_runs || []).find(r => r.run_id === runId) || null;
}

// ---------- Agent 运行 ----------

async function runChat(ctx, stream, sid, message, mode) {
  const runId = 'run_' + randomHex(6);
  const startedAt = nowCST();
  let toolCalls = 0;
  let toolErrors = 0;
  let rounds = 1;
  const toolResults = [];

  stream.publish('run_state', { state: 'planning' });
  const steps = [];
  const symMatch = /\b([0-9]{6})\b/.exec(message);
  if (mode === 'debate') {
    steps.push('识别标的与问题', '调用行情快照', '组织多空陈述与综述');
  } else if (symMatch) {
    steps.push('识别标的 ' + symMatch[1], '检索目录与快照', '整理回答');
  } else {
    steps.push('理解问题', '检查演示能力范围', '整理回答');
  }
  stream.publish('plan', { steps });

  const provider = pickProvider(ctx);
  const useLLM = provider && mode !== 'debate';

  stream.publish('run_state', { state: 'acting' });
  if (symMatch) {
    const symbol = symMatch[1];
    toolCalls++;
    const callId = 'tc_' + randomHex(4);
    stream.publish('tool_call', {
      id: callId, name: 'catalog_search', status: 'start',
      args_digest: JSON.stringify({ symbol }),
    });
    const search = ctx.catalog.search({ query: symbol, limit: 5 });
    const quote = ctx.bars[symbol] ? ctx.broker.quote(symbol) : null;
    toolResults.push({ name: 'catalog_search', result: search });
    if (quote) {
      toolResults.push({ name: 'symbol_quote', result: quote });
      toolCalls++;
      stream.publish('tool_call', {
        id: 'tc_' + randomHex(4), name: 'paper_quote', status: 'start',
        args_digest: JSON.stringify({ symbol }),
      });
    }
    stream.publish('tool_call', {
      id: callId, name: 'catalog_search', status: 'done',
      result_digest: search.total + ' items',
    });
    if (quote) {
      stream.publish('tool_call', {
        id: 'tc_' + randomHex(4), name: 'paper_quote', status: 'done',
        result_digest: '¥' + quote.price,
      });
    }
    // 新闻检索：携带 L1–L4 信源分级（ToolTimeline 消费 grade/grade_reason）
    const news = demoNews(symbol, ctx.catalog.get('CN:' + symbol)
      ? ctx.catalog.get('CN:' + symbol).name : symbol);
    const newsId = 'tc_' + randomHex(4);
    toolCalls++;
    stream.publish('tool_call', {
      id: newsId, name: 'news_search', status: 'start',
      args_digest: JSON.stringify({ q: symbol + ' 新闻' }), side_effect: 'none',
    });
    stream.publish('tool_call', {
      id: newsId, name: 'news_search', status: 'done',
      result_digest: news.length + ' items（L1-L4 已分级）',
      news,
    });
    toolResults.push({ name: 'news_search', result: { news } });

    stream.publish('chart', {
      chart_type: 'kline', title: '合成演示行情',
      symbol,
      option: klineOption(ctx.bars[symbol] || [], 'K 线（近 60 日，合成演示数据）'),
    });
  }

  stream.publish('run_state', { state: 'synthesizing' });

  let fullText = '';
  let usedLLM = false;
  if (useLLM) {
    try {
      stream.publish('thinking_delta', { text: '正在调用 ' + provider.display_name + '（密钥来源: ' + provider.source + '）…\n' });
      const sys = buildSystemPrompt(ctx, mode);
      const hist = (ctx.store.state.messages[sid] || []).slice(-12)
        .map(m => ({ role: m.role === 'assistant' ? 'assistant' : 'user', content: m.content }))
        .filter(m => m.content);
      const messages = [
        { role: 'system', content: sys },
        ...hist.slice(0, -1),
        { role: 'user', content: message + (toolResults.length
          ? '\n\n[工具结果摘要] ' + JSON.stringify(toolResults.map(t => ({
              name: t.name,
              quote: t.name === 'symbol_quote' ? {
                name: t.result.name, price: t.result.price,
                pct_chg: t.result.pct_chg, data_as_of: t.result.data_as_of,
              } : undefined,
            })), null, 0) : '') },
      ];
      let tokensIn = estimateTokens(messages.map(m => m.content).join('\n'));
      let tokensOut = 0;
      for await (const chunk of llmStream(provider, messages, 900)) {
        fullText += chunk;
        tokensOut += estimateTokens(chunk);
        stream.publish('message_delta', { text: chunk });
      }
      ctx.store.state.llm_calls.push({
        model: provider.model, tier: provider.tier, role: 'chat',
        tokens_in: tokensIn, tokens_out: tokensOut,
        cost_cents: Math.max(1, Math.round((tokensIn + tokensOut) / 1000)),
        created_at: nowCST(),
      });
      usedLLM = true;
    } catch (e) {
      stream.publish('error', {
        code: 'LLM_ERROR', message: 'LLM 调用失败: ' + e.message + '（已降级为演示应答）',
        recoverable: false,
      });
    }
  }

  let debateMetricsPayload = null;
  if (mode === 'debate') {
    const symbol = symMatch ? symMatch[1] : '000001';
    const report = demoDebateReport(ctx, symbol);
    report.debate_run_id = 'dbg_' + randomHex(6);
    debateMetricsPayload = report.debate_metrics;
    // 三路送达：独立事件 + report JSON + done
    stream.publish('debate_metrics', {
      metrics: report.debate_metrics,
      debate_metrics: report.debate_metrics,
      needs_extra_round: report.debate_metrics.needs_extra_round,
      confidence_penalty: report.debate_metrics.confidence_penalty,
      verification_note: report.verification_note,
    });
    stream.publish('message_delta', {
      text: JSON.stringify({
        type: 'report', report, debate_metrics: report.debate_metrics,
      }),
    });
    const decisionId = ctx.store.state.decisions.length + 1;
    ctx.store.state.decisions.unshift({
      id: decisionId, symbol,
      verdict: report.verdict, thesis_digest: report.thesis_digest,
      snapshot_path: '', data_as_of: report.meta.data_as_of,
      horizon_days: 5, settled: 0, settled_at: null, reflection: null,
      created_at: nowCST(),
    });
    if (!ctx.store.state.debate_runs) ctx.store.state.debate_runs = [];
    ctx.store.state.debate_runs.unshift({
      run_id: report.debate_run_id, symbol,
      verdict: report.verdict, report,
      debate_metrics: report.debate_metrics,
      status: report.verification_required ? 'review' : 'ok',
      created_at: nowCST(),
    });
    while (ctx.store.state.debate_runs.length > 50) ctx.store.state.debate_runs.pop();
  } else if (!usedLLM) {
    fullText = demoAnswer(ctx, message, toolResults);
    for (const chunk of splitChunks(fullText, 60)) {
      stream.publish('message_delta', { text: chunk });
    }
  }

  stream.publish('run_state', { state: 'done' });
  stream.publish('done', {
    terminal: true,
    run_id: runId,
    state: 'done',
    stop_reason: 'answer',
    rounds,
    tool_stats: { calls: toolCalls, errors: toolErrors, blocked: 0 },
    cost_breakdown: {
      total_cny: round(ctx.store.state.llm_calls.reduce((a, c) => a + c.cost_cents, 0) / 100, 2),
    },
    debate_metrics: debateMetricsPayload || undefined,
    disclaimer: require('./util').DISCLAIMER,
  });

  ctx.store.insertMessage(sid, 'assistant', fullText || JSON.stringify({ report: mode === 'debate' }));
  ctx.store.state.runs.unshift({
    id: runId, session_id: sid, mode,
    state: 'done', stop_reason: 'answer',
    rounds, tool_calls: toolCalls, tool_errors: toolErrors, tool_blocked: 0,
    tokens_in: ctx.store.state.llm_calls.length ? ctx.store.state.llm_calls[0].tokens_in : 0,
    tokens_out: ctx.store.state.llm_calls.length ? ctx.store.state.llm_calls[0].tokens_out : 0,
    cost_cents: ctx.store.state.llm_calls.length ? ctx.store.state.llm_calls[0].cost_cents : 0,
    summary: (fullText || '辩论报告已生成').slice(0, 120),
    started_at: startedAt, ended_at: nowCST(),
  });
  while (ctx.store.state.runs.length > 100) ctx.store.state.runs.pop();
  ctx.store.saveSoon();
}

function splitChunks(text, size) {
  const out = [];
  for (let i = 0; i < text.length; i += size) out.push(text.slice(i, i + size));
  return out;
}

function buildSystemPrompt(ctx, mode) {
  const ds = ctx.datasets.list().map(d => d.name + '(' + d.table_name + ')').join('、');
  return '你是「哦经金智能体」教学演示助手（Node.js 演示部署）。' +
    '可用演示数据集：' + ds + '。内置标的目录 ' + ctx.catalog.count() + ' 条（合成行情）。' +
    '所有输出仅供课程学习，不构成投资建议；涉及具体标的时提示数据为演示数据。' +
    (mode === 'advisor' ? '当前为智能投顾模式：引导用户先完成风险测评，再讨论配置思路。' : '');
}

function klineOption(bars, title) {
  const recent = bars.slice(-60);
  return {
    title: { text: title, left: 'center', textStyle: { fontSize: 14 } },
    tooltip: { trigger: 'axis' },
    grid: { left: 70, right: 30, top: 40, bottom: 50 },
    xAxis: { type: 'category', data: recent.map(b => b.date) },
    yAxis: { scale: true },
    series: [{
      type: 'candlestick',
      data: recent.map(b => [b.open, b.close, b.low, b.high]),
      itemStyle: { color: '#c0392b', color0: '#27ae60', borderColor: '#c0392b', borderColor0: '#27ae60' },
    }],
  };
}

module.exports = {
  Hub, runChat, llmBindings, getDebateRun,
  DEBATE_KEYWORDS, ADVISOR_KEYWORDS, pickProvider,
};
