'use strict';
/* Oh EcoFin Agent — Node.js 演示版后端（零第三方依赖，Node.js 20）
 * 静态托管 frontend/dist + 演示级全量 API（口径对齐 Python FastAPI 版 v1.1.5）。
 * 运行时写文件仅使用 ${TMPDIR:-/tmp}；PORT 环境变量决定监听端口（默认 8000）。 */
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');

const U = require('./lib/util');
const { Store } = require('./lib/store');
const { buildSeed } = require('./lib/seed');
const catalogMod = require('./lib/catalog');
const datasetsMod = require('./lib/datasets');
const sqlmini = require('./lib/sqlmini');
const analysisMod = require('./lib/analysis');
const advisorMod = require('./lib/advisor');
const paperMod = require('./lib/paper');
const signalsMod = require('./lib/signals');
const keysMod = require('./lib/keys');
const reportsMod = require('./lib/reports');
const chatMod = require('./lib/chat');
const attributionMod = require('./lib/attribution');
const goalPlanner = require('./lib/goalplanner');
const updater = require('./lib/updater');

// ---------- 运行时目录 ----------
const RUNTIME_DIR = process.env.OHECOFIN_DATA ||
  path.join(os.tmpdir(), 'oh-ecofin-agent-node');
fs.mkdirSync(RUNTIME_DIR, { recursive: true });

const WEB_DIST = process.env.OHECOFIN_WEB_DIST ||
  path.join(__dirname, 'web');

// ---------- 上下文装配 ----------
const store = new Store(RUNTIME_DIR);
store.load();
const seed = buildSeed();

// 目录索引（symbol -> name）供模拟盘展示
store.state.catalog_index = Object.fromEntries(
  seed.instruments.map(it => [it.symbol, it.name]));

const ctx = {
  store,
  runtimeDir: RUNTIME_DIR,
  DISCLAIMER: U.DISCLAIMER,
  VERSION: U.VERSION,
  bars: seed.bars,
  secrets: null,
  datasets: null,
  catalog: null,
  broker: null,
  analysisApi: null,
  sqlExecute: null,
};

ctx.catalog = new catalogMod.Catalog(seed);
ctx.datasets = new datasetsMod.Datasets(store);
ctx.broker = new paperMod.PaperBroker(store, seed.bars);
ctx.secrets = new keysMod.SecretStore(store);
{
  // 演示数据集幂等注册（用户上传不覆盖）
  for (const ds of seed.datasets) {
    if (!store.state.datasets.find(d => d.dataset_id === ds.dataset_id)) {
      store.state.datasets.push(ds);
    }
  }
  // 演示决策记录幂等注册
  for (const dec of seed.decisions) {
    if (!store.state.decisions.find(d => d.id === dec.id)) {
      store.state.decisions.push(dec);
    }
  }
}

const catalogApi = catalogMod.api(ctx);
const datasetsApi = datasetsMod.api(ctx);
const analysisApi = analysisMod.api(ctx);
ctx.analysisApi = Object.assign(analysisApi, { runModule: analysisMod.runModule });
const advisorApi = advisorMod.api(ctx);
const paperApi = paperMod.api(ctx);
const signalsApi = signalsMod.api(ctx);
const keysApi = keysMod.api(ctx);
const reportsApi = reportsMod.api(ctx);
const hub = new chatMod.Hub(store);

ctx.sqlExecute = (sql, maxRows, datasetIds) => {
  const tables = ctx.datasets.tablesMap();
  tables['instruments'] = {
    columns: ['instrument_id', 'symbol', 'exchange', 'asset_class', 'name',
      'currency', 'sector', 'industry', 'country', 'listing_status',
      'is_primary', 'source'],
    rows: ctx.catalog.instruments.map(it => [
      it.instrument_id, it.symbol, it.exchange, it.asset_class, it.name,
      it.currency, it.sector, it.industry, it.country, it.listing_status,
      it.is_primary, it.source]),
  };
  const result = sqlmini.execute(sql, tables, maxRows || 200);
  result.datasets = datasetIds || [];
  store.state.query_audit.unshift({
    dataset_ids: datasetIds || [], sql_text: sql,
    sql_hash: result.sql_hash, result_hash: result.result_hash,
    rows: result.row_count, elapsed_ms: result.elapsed_ms, ok: 1,
    error: '', created_at: U.nowCST(),
  });
  while (store.state.query_audit.length > 200) store.state.query_audit.pop();
  store.saveSoon();
  return result;
};

// ---------- HTTP 工具 ----------

function sendJson(res, status, obj) {
  const body = JSON.stringify(obj);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
  });
  res.end(body);
}

function sendError(res, err) {
  if (err instanceof U.HttpError) {
    sendJson(res, err.status, { detail: err.detail });
  } else {
    console.error('[500]', err && err.stack || err);
    sendJson(res, 500, { detail: '内部错误: ' + (err && err.message || String(err)) });
  }
}

function readBody(req, limit = 15 * 1024 * 1024) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on('data', c => {
      size += c.length;
      if (size > limit) {
        reject(new U.HttpError(413, '请求体超过限额'));
        req.destroy();
        return;
      }
      chunks.push(c);
    });
    req.on('end', () => resolve(Buffer.concat(chunks)));
    req.on('error', reject);
  });
}

async function readJson(req) {
  const buf = await readBody(req);
  if (!buf.length) return {};
  try {
    return JSON.parse(buf.toString('utf8'));
  } catch (e) {
    throw new U.HttpError(400, '请求体不是合法 JSON');
  }
}

// multipart/form-data 单文件解析
async function readMultipartFile(req) {
  const contentType = req.headers['content-type'] || '';
  const m = /boundary=(?:"([^"]+)"|([^;]+))/i.exec(contentType);
  if (!m) throw new U.HttpError(400, '缺少 multipart boundary');
  const boundary = '--' + (m[1] || m[2]);
  const body = await readBody(req);
  const text = body.toString('latin1'); // 二进制安全切分
  const parts = text.split(boundary).slice(1, -1);
  for (const part of parts) {
    const headerEnd = part.indexOf('\r\n\r\n');
    if (headerEnd === -1) continue;
    const headers = part.slice(0, headerEnd).toString('latin1');
    let content = part.slice(headerEnd + 4);
    if (content.endsWith('\r\n')) content = content.slice(0, -2);
    const fnM = /filename="([^"]*)"/i.exec(headers);
    const nameM = /name="([^"]*)"/i.exec(headers);
    if (fnM && (nameM ? nameM[1] === 'file' : true)) {
      const filename = decodeURIComponent(fnM[1] || 'upload.csv');
      const buf = Buffer.from(content, 'latin1');
      return { filename, buffer: buf };
    }
  }
  throw new U.HttpError(400, '未找到文件字段（name="file"）');
}

function sseHeaders(res) {
  res.writeHead(200, {
    'Content-Type': 'text/event-stream; charset=utf-8',
    'Cache-Control': 'no-store',
    'Connection': 'keep-alive',
    'X-Accel-Buffering': 'no',
  });
}

// ---------- 路由 ----------

const routes = [];
function route(method, pattern, handler) {
  const keys = [];
  const re = new RegExp('^' + pattern.replace(/\{(\w+)\}/g, (_, k) => {
    keys.push(k);
    return '([^/]+)';
  }) + '$');
  routes.push({ method, re, keys, handler });
}

const MIME = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.json': 'application/json; charset=utf-8',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon', '.woff': 'font/woff', '.woff2': 'font/woff2',
  '.ttf': 'font/ttf', '.map': 'application/json', '.txt': 'text/plain; charset=utf-8',
  '.webp': 'image/webp', '.wasm': 'application/wasm',
};

function serveStatic(req, res, pathname) {
  let rel = decodeURIComponent(pathname).replace(/^\/+/, '') || 'index.html';
  let file = path.join(WEB_DIST, rel);
  if (!file.startsWith(WEB_DIST)) {
    res.writeHead(403); res.end(); return;
  }
  if (!fs.existsSync(file) || fs.statSync(file).isDirectory()) {
    // SPA fallback（前端无路由，仅兜底）
    file = path.join(WEB_DIST, 'index.html');
    if (!fs.existsSync(file)) {
      res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
      res.end('前端构建产物缺失：请将 frontend/dist 复制到 backend-node/web');
      return;
    }
  }
  const ext = path.extname(file).toLowerCase();
  const isIndex = file.endsWith('index.html');
  res.writeHead(200, {
    'Content-Type': MIME[ext] || 'application/octet-stream',
    'Cache-Control': isIndex ? 'no-cache' : 'public, max-age=31536000, immutable',
  });
  fs.createReadStream(file).pipe(res);
}

function res_file(res, buffer, filename, contentType) {
  res.writeHead(200, {
    'Content-Type': contentType,
    'Content-Disposition': 'attachment; filename="' + encodeURIComponent(filename) + '"',
    'Content-Length': buffer.length,
  });
  res.end(buffer);
}

// ---------- 基础 ----------

route('GET', '/api/health', () => {
  const missing = ctx.secrets.missingRequired();
  const lastBar = seed.bars['600519'];
  return {
    status: missing.length ? 'degraded' : 'ok',
    version: U.VERSION,
    platform: 'desktop',
    missing_keys: missing,
    demo_mode: true,
    lan_mode: false,
    snapshot: {
      as_of: lastBar && lastBar.length ? lastBar[lastBar.length - 1].date : '2026-11-27',
      source: 'demo_seed',
      age_hours: 0,
      stale: false,
    },
    catalog: {
      instruments: ctx.catalog.count(),
      snapshots: ctx.catalog.listSnapshots(5).length,
    },
    datasets: { count: ctx.datasets.list().length },
    analysis: { modules: Object.keys(analysisMod.MODULES).length },
    reports: { count: Object.keys(store.state.reports).length },
    agent: {
      runs: store.state.runs.length,
      side_effects: {
        catalog_search: 'none', dataset_list: 'none', dataset_profile: 'none',
        sql_query: 'none', analysis_run: 'session', chart_render: 'session',
        report_compose: 'workspace', submit_paper_order: 'external',
      },
    },
    sandbox: { enabled: false, runs: 0 },
    data_dirs: {
      catalog: '(内存演示目录)',
      datasets: RUNTIME_DIR,
      workspaces: RUNTIME_DIR,
    },
    disclaimer: U.DISCLAIMER,
  };
});

// ---------- LLM 模型↔密钥绑定（只读，绝不回传密钥明文） ----------

route('GET', '/api/llm/bindings', () => ({
  bindings: chatMod.llmBindings(ctx),
  disclaimer: U.DISCLAIMER,
}));

// ---------- 应用内更新（v1.1.5）：检查 / 安装 / 进度 ----------

function isLoopbackClient(req) {
  const ip = (req.socket && req.socket.remoteAddress) || '';
  return ip === '127.0.0.1' || ip === '::1' || ip === '::ffff:127.0.0.1';
}

function isLoopbackHost(req) {
  let host = String(req.headers.host || '').toLowerCase().replace(/:\d+$/, '');
  return host === '127.0.0.1' || host === 'localhost' || host === '[::1]' || host === '::1';
}

function guardUpdateMutation(req, headerRequired = true) {
  if (!(isLoopbackClient(req) && isLoopbackHost(req))) {
    throw new U.HttpError(403, '更新操作仅限本机桌面端');
  }
  if (headerRequired && String(req.headers['x-requested-with'] || '') !== 'oh-ecofin-update') {
    throw new U.HttpError(403, '更新请求缺少校验头');
  }
}

route('GET', '/api/update/check', async (p, req) => {
  const force = String(p.force || '') === 'true';
  // 与 Python 一致：回环客户端才允许强制刷新绕过缓存
  return updater.check(force && isLoopbackClient(req));
});

route('GET', '/api/update/status', (p, req) => {
  guardUpdateMutation(req, false);
  return updater.status();
});

route('POST', '/api/update/apply', (p, req) => {
  guardUpdateMutation(req, true);
  try {
    return updater.apply();
  } catch (e) {
    if (e.isUpdateError) throw new U.HttpError(409, e.message);
    throw e;
  }
});

route('POST', '/api/update/open', async (p, req) => {
  guardUpdateMutation(req, true);
  const body = await readJson(req);
  try {
    return updater.openLink(body.url || '');
  } catch (e) {
    if (e.isUpdateError) throw new U.HttpError(400, e.message);
    throw e;
  }
});

route('GET', '/api/sandbox/status', () => ({
  enabled: false, reason: '演示部署默认关闭自由代码沙箱',
  runs: 0, disclaimer: U.DISCLAIMER,
}));

route('POST', '/api/sandbox/run', () => {
  throw new U.HttpError(403, {
    code: 'sandbox_disabled', message: '沙箱未启用（演示部署）',
    hint: '本地部署可通过 sandbox.enabled: true 开启',
  });
});

route('GET', '/api/sandbox/runs', () => ({
  runs: [], count: 0, disclaimer: U.DISCLAIMER,
}));

// ---------- 会话 ----------

route('POST', '/api/sessions', () => store.createSession());
route('GET', '/api/sessions', () => ({
  sessions: store.listSessions(), disclaimer: U.DISCLAIMER,
}));
route('GET', '/api/sessions/{sid}/messages', p => {
  const list = store.state.messages[p.sid] || [];
  return { messages: list, disclaimer: U.DISCLAIMER };
});

// ---------- 反馈 / 成本 ----------

route('POST', '/api/feedback', async (p, req) => {
  const body = await readJson(req);
  const rating = String(body.rating || '');
  if (rating !== 'up' && rating !== 'down') {
    throw new U.HttpError(422, 'rating 必须是 up 或 down');
  }
  store.state.feedback.push({
    id: store.state.feedback.length + 1,
    session_id: String(body.session_id || ''),
    run_id: String(body.run_id || ''),
    rating,
    comment: String(body.comment || '').slice(0, 500),
    prompt_version: 'node-demo-v1',
    created_at: U.nowCST(),
  });
  store.saveSoon();
  return { ok: true };
});

route('GET', '/api/feedback/summary', () => {
  const buckets = new Map();
  for (const f of store.state.feedback) {
    const k = f.prompt_version + '|' + f.rating;
    buckets.set(k, (buckets.get(k) || 0) + 1);
  }
  return {
    buckets: [...buckets.entries()].map(([k, c]) => {
      const [prompt_version, rating] = k.split('|');
      return { prompt_version, rating, c };
    }),
    recent: store.state.feedback.slice(-20).reverse(),
    disclaimer: U.DISCLAIMER,
  };
});

route('GET', '/api/cost/summary', () => {
  const today = U.todayCST();
  const todayCalls = store.state.llm_calls.filter(c => (c.created_at || '').startsWith(today));
  const todayCents = todayCalls.reduce((a, c) => a + (c.cost_cents || 0), 0);
  const cap = Number(process.env.FINAGENT_LLM_DAILY_CAP_CNY || 20) * 100;
  const byModel = new Map();
  for (const c of store.state.llm_calls) {
    const k = c.model + '|' + c.tier;
    if (!byModel.has(k)) {
      byModel.set(k, { model: c.model, tier: c.tier, calls: 0, tokens_in: 0, tokens_out: 0, cached_tokens: 0, cost_cents: 0 });
    }
    const row = byModel.get(k);
    row.calls++; row.tokens_in += c.tokens_in || 0; row.tokens_out += c.tokens_out || 0;
    row.cost_cents += c.cost_cents || 0;
  }
  return {
    today_cents: todayCents, cap_cents: cap, fuse_open: todayCents >= cap,
    by_model: [...byModel.values()],
    disclaimer: U.DISCLAIMER,
  };
});

// ---------- 决策 ----------

route('GET', '/api/decisions/{symbol}', p => {
  const symbol = String(p.symbol || '').padStart(6, '0');
  const decisions = store.state.decisions.filter(d => d.symbol === symbol);
  return { decisions, disclaimer: U.DISCLAIMER };
});

// ---------- T+N 归因统计（T08/T09） ----------

route('GET', '/api/memory/attribution_stats', q => {
  return attributionMod.stats(store, q);
});

// ---------- M1 目录 ----------

route('GET', '/api/catalog/search', q => {
  const limit = Math.min(Math.max(Number(q.limit) || 50, 1), 200);
  const offset = Math.max(Number(q.offset) || 0, 0);
  return catalogApi.search({
    query: q.q || '', symbol: q.symbol || '', asset_class: q.asset_class || '',
    exchange: q.exchange || '', industry: q.industry || '',
    country: q.country || '', listing_status: q.listing_status || 'active',
    limit, offset,
  });
});

route('GET', '/api/catalog/stats', () => catalogApi.stats());

route('GET', '/api/catalog/instruments/{instrument_id}', p => catalogApi.instrument(p.instrument_id));

route('POST', '/api/catalog/import', async (p, req) => {
  const body = await readJson(req);
  ctx.catalog.importLocal(body.path || '');
  return { ok: true, disclaimer: U.DISCLAIMER };
});

// ---------- M2 数据集 ----------

route('GET', '/api/datasets', () => datasetsApi.list());

route('POST', '/api/datasets', async (p, req) => {
  const file = await readMultipartFile(req);
  const csvText = file.buffer.toString('utf8');
  return datasetsApi.upload(file.filename, csvText);
});

route('GET', '/api/datasets/{dataset_id}', p => datasetsApi.detail(p.dataset_id));
route('GET', '/api/datasets/{dataset_id}/versions', p => datasetsApi.versions(p.dataset_id));
route('GET', '/api/datasets/{dataset_id}/profile', p => datasetsApi.profile(p.dataset_id));

// ---------- M3 SQL ----------

route('GET', '/api/query/tables', () => ({
  tables: [...ctx.datasets.tableNames(), 'instruments'],
  disclaimer: U.DISCLAIMER,
}));

route('POST', '/api/query', async (p, req) => {
  const body = await readJson(req);
  const result = ctx.sqlExecute(String(body.sql || ''),
    Math.min(Number(body.limit) || 200, 10000),
    body.dataset_id ? [body.dataset_id] : null);
  return { ...result, disclaimer: U.DISCLAIMER };
});

route('GET', '/api/query/audit', q => ({
  audit: store.state.query_audit.slice(0, Math.min(Number(q.limit) || 50, 500)),
  disclaimer: U.DISCLAIMER,
}));

// ---------- M4 分析 ----------

route('GET', '/api/analysis/modules', () => analysisApi.modules());
route('POST', '/api/analysis/run', async (p, req) => {
  const body = await readJson(req);
  return analysisApi.run(body);
});

// ---------- M5 报告 ----------

route('GET', '/api/reports', q => reportsApi.list(Math.min(Number(q.limit) || 50, 200)));

route('POST', '/api/reports', async (p, req) => {
  const body = await readJson(req);
  return reportsApi.compose(body);
});

route('GET', '/api/reports/{report_id}', p => reportsApi.get(p.report_id));

const EXPORT_TYPES = {
  html: 'text/html; charset=utf-8',
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
};

route('GET', '/api/reports/{report_id}/export/{fmt}', (p, req, res) => {
  if (!EXPORT_TYPES[p.fmt]) throw new U.HttpError(404, '未知导出格式: ' + p.fmt);
  const file = reportsApi.export(p.report_id, p.fmt);
  res_file(res, file.buffer, file.filename, EXPORT_TYPES[p.fmt]);
  return undefined; // 已直接写响应
});

route('POST', '/api/reports/{report_id}/rerun', (p) => reportsApi.rerun(p.report_id));

// ---------- M7 审计 ----------

route('GET', '/api/audit/reports', q => reportsApi.auditList(Math.min(Number(q.limit) || 50, 200)));

route('GET', '/api/audit/reports/{report_id}', p => {
  const detail = reportsApi.auditDetail(p.report_id);
  const report = reportsApi.get(p.report_id);
  return { ...detail, report, audit: report.audit || {}, disclaimer: U.DISCLAIMER };
});

// ---------- M6 运行记录 ----------

route('GET', '/api/runs', q => ({
  runs: store.state.runs.slice(0, Math.min(Number(q.limit) || 50, 200)),
  count: store.state.runs.length,
  disclaimer: U.DISCLAIMER,
}));

route('GET', '/api/runs/{run_id}', p => {
  const run = store.state.runs.find(r => r.id === p.run_id);
  if (!run) throw new U.HttpError(404, '运行记录不存在: ' + p.run_id);
  return { run, disclaimer: U.DISCLAIMER };
});

// ---------- 设置：密钥 ----------

route('GET', '/api/settings/keys', () => keysApi.status());

route('POST', '/api/settings/keys', async (p, req) => {
  const body = await readJson(req);
  return keysApi.save(body);
});

// ---------- M7 信号 ----------

route('GET', '/api/signals/history', q => {
  return signalsApi.history(q.symbol || '', q.model || '',
    Math.min(Number(q.limit) || 50, 200));
});

route('GET', '/api/signals/{symbol}', q => {
  const symbol = String(q.symbol || '').padStart(6, '0');
  const mode = q.mode || 'long_only';
  const gross = Number(q.gross) || 0.8;
  return { ...signalsApi.preview(symbol, mode, gross), disclaimer: U.DISCLAIMER };
});

// ---------- M10 仿真执行 ----------

route('GET', '/api/paper/quote/{symbol}', p => paperApi.quote(p.symbol));
route('GET', '/api/paper/account', q => paperApi.account(q.risk_level || 'R3'));

route('POST', '/api/paper/orders', async (p, req) => {
  const body = await readJson(req);
  return paperApi.order(body);
});

route('GET', '/api/paper/orders', q => {
  return paperApi.orders(Math.min(Number(q.limit) || 20, 100), q.strategy_id || '');
});

route('GET', '/api/paper/risk-events', q => {
  return paperApi.riskEvents(Math.min(Number(q.limit) || 50, 200));
});

route('POST', '/api/paper/roll-day', q => paperApi.rollDay(q.risk_level || 'R3'));

// ---------- P2 实盘（默认关闭） ----------

route('GET', '/api/live/status', () => ({
  enabled: false, configured: false, adapter: 'http_gateway',
  connected: false, account: '',
  detail: '实盘通道未启用（演示部署恒为关闭；本地可配置 FINAGENT_EXECUTION__LIVE_ENABLED=1）',
  disclaimer: U.DISCLAIMER,
}));

route('POST', '/api/live/probe', () => {
  throw new U.HttpError(400, '实盘通道未启用：演示部署不提供实盘连接');
});

// ---------- M11 投顾 ----------

route('GET', '/api/risk-questions', () => advisorApi.riskQuestions());
route('POST', '/api/advisor/assess', async (p, req) => {
  return advisorApi.assess(await readJson(req));
});
route('POST', '/api/advisor/portfolio', async (p, req) => {
  return advisorApi.portfolio(await readJson(req));
});
route('POST', '/api/advisor/statement', async (p, req) => {
  return advisorApi.statement(await readJson(req));
});

// 目标规划（T18/T19）：in 参数校验失败 → 400 三段式；成功顶层平铺 + plan 嵌套
route('POST', '/api/advisor/goal', async (p, req) => {
  let body;
  try {
    body = await readJson(req);
  } catch (e) {
    throw new U.HttpError(400, {
      code: 'INVALID_GOAL_JSON',
      message: '请求体不是合法 JSON',
      hint: '请发送 Content-Type: application/json 的合法 JSON 对象。',
    });
  }
  try {
    const result = goalPlanner.planGoal(body);
    return { ok: true, plan: result, ...result };
  } catch (e) {
    if (e.isValueError) {
      throw new U.HttpError(400, {
        code: 'INVALID_GOAL_PARAMETERS',
        message: e.message,
        hint: 'target_amount 必须为正数，years 为 1-1000 的整数；初始本金/每期投入不能为负；'
          + '定期投入须明确 monthly 或 annual；risk_level 使用 R1-R5。',
      });
    }
    throw e;
  }
});

// ---------- 聊天 SSE ----------

route('POST', '/api/chat', async (p, req, res) => {
  const body = await readJson(req);
  const message = String(body.message || '').slice(0, 2000);
  if (!message) throw new U.HttpError(400, 'message 不能为空');
  let sid = String(body.session_id || '');
  if (!sid || !store.getSession(sid)) {
    sid = store.createSession().id;
  }
  let mode = String(body.mode || 'auto');
  if (mode === 'auto') {
    if (chatMod.DEBATE_KEYWORDS.some(k => message.includes(k))) mode = 'debate';
    else if (chatMod.ADVISOR_KEYWORDS.some(k => message.includes(k))) mode = 'advisor';
    else mode = 'chat';
  }
  store.renameSession(sid, message.slice(0, 12));
  store.insertMessage(sid, 'user', message);

  sseHeaders(res);
  const stream = hub.get(sid);
  const write = frame => { try { res.write(frame); } catch (e) { /* 断开 */ } };
  stream.subscribe(write);
  const heartbeat = setInterval(() => {
    try { res.write(U.sseFrame(0, 'ping', {})); } catch (e) { /* 断开 */ }
  }, 15000);
  heartbeat.unref();
  try {
    await chatMod.runChat(ctx, stream, sid, message, mode);
  } catch (e) {
    stream.publish('error', { code: 'ENGINE_ERROR', message: String(e.message || e), recoverable: false });
    stream.publish('done', {
      terminal: true, stop_reason: 'engine_error', rounds: 0,
      tool_stats: { calls: 0 }, error: String(e.message || e),
      state: 'failed', disclaimer: U.DISCLAIMER,
    });
  } finally {
    clearInterval(heartbeat);
    stream.unsubscribe(write);
    res.end();
  }
});

route('GET', '/api/chat/stream', (q, req, res) => {
  const sid = String(q.sid || '');
  if (!sid) throw new U.HttpError(400, '缺少 sid 参数');
  let lastEventId = Number(q.last_event_id) || 0;
  if (!lastEventId) {
    lastEventId = Number(req.headers['last-event-id']) || 0;
  }
  const replayOnly = q.replay_only === 'true' || q.replay_only === '1';
  sseHeaders(res);
  const stream = hub.get(sid);
  const dbRows = store.loadEventsAfter(sid, lastEventId);
  for (const ev of stream.replayFrom(lastEventId, dbRows)) {
    res.write(ev.frame);
  }
  if (replayOnly) {
    res.write(U.sseFrame(0, 'ping', {}));
    res.end();
    return;
  }
  const write = frame => { try { res.write(frame); } catch (e) { /* 断开 */ } };
  stream.subscribe(write);
  let idle = 0;
  const heartbeat = setInterval(() => {
    idle++;
    try {
      res.write(U.sseFrame(0, 'ping', {}));
      if (idle > 20) {
        clearInterval(heartbeat);
        stream.unsubscribe(write);
        res.end();
      }
    } catch (e) {
      clearInterval(heartbeat);
      stream.unsubscribe(write);
    }
  }, 15000);
  heartbeat.unref();
  req.on('close', () => {
    clearInterval(heartbeat);
    stream.unsubscribe(write);
  });
});

route('POST', '/api/chat/resume', async (p, req) => {
  await readJson(req);
  throw new U.HttpError(404, '无匹配的挂起提问（可能已超时）');
});

route('GET', '/api/debate/{run_id}', p => {
  const row = chatMod.getDebateRun(ctx, p.run_id);
  if (!row) throw new U.HttpError(404, 'debate_run 不存在: ' + p.run_id);
  return {
    ok: true,
    run_id: row.run_id,
    symbol: row.symbol,
    verdict: row.verdict,
    status: row.status,
    report: row.report,
    debate_metrics: row.debate_metrics,
    created_at: row.created_at,
    disclaimer: U.DISCLAIMER,
  };
});

route('POST', '/api/debate/{run_id}/resume', () => {
  throw new U.HttpError(404, 'debate_run 不存在（演示部署不保留辩论 checkpoint）');
});

// ---------- 服务器 ----------

const PORT = Number(process.env.PORT) || 8000;
const HOST = process.env.HOST || '0.0.0.0';

const server = http.createServer(async (req, res) => {
  const u = new URL(req.url, 'http://localhost');
  const pathname = u.pathname;
  try {
    if (!pathname.startsWith('/api/')) {
      if (req.method !== 'GET' && req.method !== 'HEAD') {
        res.writeHead(405); res.end(); return;
      }
      serveStatic(req, res, pathname);
      return;
    }
    for (const r of routes) {
      if (r.method !== req.method) continue;
      const m = r.re.exec(pathname);
      if (!m) continue;
      const params = {};
      r.keys.forEach((k, i) => { params[k] = m[i + 1]; });
      // 合并查询参数（路径参数优先）
      for (const [k, v] of u.searchParams) {
        if (!(k in params)) params[k] = v;
      }
      const result = await r.handler(params, req, res, u.searchParams);
      if (result !== undefined) sendJson(res, 200, result);
      return;
    }
    sendJson(res, 404, { detail: '接口不存在: ' + req.method + ' ' + pathname });
  } catch (err) {
    if (res.headersSent) {
      try { res.end(); } catch (e) { /* 断开 */ }
      return;
    }
    sendError(res, err);
  }
});

server.listen(PORT, HOST, () => {
  console.log('[oh-ecofin-agent-node] listening on http://' + HOST + ':' + PORT);
  console.log('[oh-ecofin-agent-node] version: ' + U.VERSION);
  console.log('[oh-ecofin-agent-node] runtime dir: ' + RUNTIME_DIR);
  console.log('[oh-ecofin-agent-node] web dist: ' + WEB_DIST +
    ' (exists: ' + fs.existsSync(path.join(WEB_DIST, 'index.html')) + ')');
});

process.on('SIGTERM', () => { store.save(); process.exit(0); });
process.on('SIGINT', () => { store.save(); process.exit(0); });
