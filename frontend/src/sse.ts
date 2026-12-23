/** SSE v2 客户端：POST /api/chat 主通道 + GET /api/chat/stream 断线重连重放。
 *  事件 id 严格递增；Last-Event-ID 重放由服务端处理（环形缓冲 + SQLite 兜底）。 */

export type SSEHandler = (event: string, payload: any) => void

/** 后端地址：桌面/浏览器同源（空串）；安卓壳通过配对写入 localStorage 指向局域网后端。 */
const BACKEND_URL_KEY = 'backend_url'

export function getBackendUrl(): string {
  return (localStorage.getItem(BACKEND_URL_KEY) || '').trim().replace(/\/+$/, '')
}

export function setBackendUrl(url: string): void {
  const clean = String(url || '').trim().replace(/\/+$/, '')
  if (clean && !/^https?:\/\//i.test(clean)) {
    throw new Error('地址需以 http:// 或 https:// 开头，如 http://192.168.1.5:8765')
  }
  localStorage.setItem(BACKEND_URL_KEY, clean)
}

const BASE = getBackendUrl()  // '' = 同源（dev 走 vite proxy，生产同源 /static 托管）

/** 给任意路径追加局域网令牌（已有 query 时用 &）。 */
function withToken(path: string): string {
  const t = new URLSearchParams(location.search).get('t')
  if (!t) return path
  return `${path}${path.includes('?') ? '&' : '?'}t=${encodeURIComponent(t)}`
}

/** 主对话通道：POST /api/chat → SSE 流（含 done/error 终态）。
 *  stepMode=true 时服务端在每轮工具结束后发 step_pause 暂停（方案 §6.1，默认关）。 */
export async function chatStream(
  message: string,
  sessionId: string,
  mode: string,
  onEvent: SSEHandler,
  signal?: AbortSignal,
  stepMode = false
): Promise<void> {
  const resp = await fetch(withToken(`${BASE}/api/chat`), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, session_id: sessionId, mode, step_mode: stepMode }),
    signal
  })
  if (!resp.ok || !resp.body) {
    let detail = `${resp.status}`
    try { detail = (await resp.json()).detail ?? detail } catch { /* ignore */ }
    onEvent('error', { code: 'HTTP', message: `请求失败: ${detail}`, recoverable: true })
    return
  }
  await consume(resp.body, onEvent)
}

/** 断线重连通道：GET /api/chat/stream?sid=...（Last-Event-ID 重放）。 */
export async function resumeStream(
  sessionId: string,
  lastEventId: number,
  onEvent: SSEHandler,
  maxSeconds = 60
): Promise<void> {
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), maxSeconds * 1000)
  try {
    const path = `/api/chat/stream?sid=${encodeURIComponent(sessionId)}&last_event_id=${lastEventId}`
    const resp = await fetch(withToken(`${BASE}${path}`), {
      headers: { 'Last-Event-ID': String(lastEventId) }, signal: ctrl.signal
    })
    if (!resp.ok || !resp.body) return
    await consume(resp.body, onEvent)
  } catch { /* 超时即退出 */ }
  finally { clearTimeout(timer) }
}

/** 来源清单事件（第二轮 §9.3）：done 前恰一次，前端在回答下方可折叠展示。 */
export const SOURCES_TITLE_TEXT = '来源（本次用到的证据清单）'

export interface SourcesItem {
  id: string
  n: number
  label: string
  tool?: string
}

export interface SourcesPayload {
  type: 'sources'
  title: string
  run_id?: string
  evidence_ids: string[]
  labels: string[]
  citation_numbers: number[]
  sources: SourcesItem[]
  count: number
  empty: boolean
  empty_note: string
}

/** 把后端 sources（或 done.evidence_ids 兜底）归一化为稳定结构，纯插值展示使用。 */
export function normalizeSourcesPayload(payload: any): SourcesPayload {
  const raw = payload && typeof payload === 'object' ? payload : {}
  const ids: string[] = []
  const seen = new Set<string>()
  const rawIds = Array.isArray(raw.evidence_ids) ? raw.evidence_ids : []
  for (const v of rawIds) {
    const s = String(v ?? '').trim()
    if (s && !seen.has(s)) { seen.add(s); ids.push(s) }
  }
  const listRaw = Array.isArray(raw.sources) ? raw.sources
    : (Array.isArray(raw.items) ? raw.items : [])
  const labels = Array.isArray(raw.labels) ? raw.labels : []
  const items: SourcesItem[] = ids.map((id, i) => {
    const found = listRaw.find((it: any) => it && String(it.id) === id) || listRaw[i] || {}
    const label = String(found.label || labels[i] || `证据 ${id.slice(0, 16)}`)
    return { id, n: i + 1, label, tool: found.tool ? String(found.tool) : '' }
  })
  const citationNumbers = (Array.isArray(raw.citation_numbers) ? raw.citation_numbers : [])
    .filter((n: any) => typeof n === 'number' && Number.isInteger(n))
  return {
    type: 'sources',
    title: String(raw.title || SOURCES_TITLE_TEXT),
    run_id: raw.run_id ? String(raw.run_id) : '',
    evidence_ids: items.map(it => it.id),
    labels: items.map(it => it.label),
    citation_numbers: citationNumbers,
    sources: items,
    count: items.length,
    empty: items.length === 0,
    empty_note: String(raw.empty_note ||
      (items.length ? '' : '本次回答未产生可核验工具证据（纯文本作答、未调用工具或异常提前结束）。')),
  }
}

async function consume(body: ReadableStream<Uint8Array>, onEvent: SSEHandler) {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buf += decoder.decode(value, { stream: true })
    const frames = buf.split('\n\n')
    buf = frames.pop() ?? ''
    for (const frame of frames) parseSseFrame(frame, onEvent)
  }
  if (buf.trim()) parseSseFrame(buf, onEvent)
}

export function parseSseFrame(frame: string, onEvent: SSEHandler) {
  let id = 0, event = 'message', data = ''
  for (const line of frame.split('\n')) {
    if (line.startsWith('id:')) id = parseInt(line.slice(3).trim(), 10)
    else if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) data += line.slice(5).trim()
  }
  if (!data) return
  try { onEvent(event, { id, ...JSON.parse(data) }) } catch { onEvent('error', { message: data }) }
}

/** 网络切换（WiFi↔蜂窝）自动重连：指数退避 + Last-Event-ID 重放。 */
export function autoReconnect(
  sessionId: string,
  state: { lastEventId: number; running: boolean },
  onEvent: SSEHandler
): void {
  let attempt = 0
  const loop = () => {
    if (!state.running) return
    resumeStream(sessionId, state.lastEventId, (ev, payload) => {
      attempt = 0
      onEvent(ev, payload)
      if (ev === 'done' || ev === 'error') state.running = false
    }, 30).finally(() => {
      if (state.running) {
        attempt = Math.min(attempt + 1, 5)
        setTimeout(loop, 500 * Math.pow(2, attempt))
      }
    })
  }
  loop()
}

// ---------- REST ----------

/** 后端不可达（未启动/进程退出/端口被占后释放）——与 HTTP 业务错误区分，供上层重试。 */
export class BackendUnreachableError extends Error {
  constructor(path: string) {
    super(`${path}: 无法连接后端（服务可能未启动或已退出），请稍后重试`)
    this.name = 'BackendUnreachableError'
  }
}

/** fetch 网络层失败统一包装：浏览器原文 "Failed to fetch" 对用户无意义。 */
function guardNetwork<T>(path: string, run: () => Promise<T>): Promise<T> {
  return run().catch((e: unknown) => {
    if (e instanceof BackendUnreachableError) throw e
    if (e instanceof TypeError) throw new BackendUnreachableError(path)
    throw e
  })
}

async function errorMessage(resp: Response, path: string): Promise<string> {
  let detail: any = `${resp.status}`
  try { detail = (await resp.json()).detail ?? detail } catch { /* ignore */ }
  const message = typeof detail === 'string'
    ? detail
    : (detail?.message ?? JSON.stringify(detail))
  const hint = typeof detail === 'object' && detail?.hint ? `（${detail.hint}）` : ''
  return `${path}: ${message}${hint}`
}

async function rest<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await guardNetwork(path, () => fetch(withToken(`${BASE}/api${path}`), init))
  if (!resp.ok) throw new Error(await errorMessage(resp, path))
  return resp.json()
}

/** 研究作业事件流 URL（带局域网令牌）；供 EventSource 订阅。 */
export function researchJobEventsUrl(jobId: string): string {
  return withToken(`${BASE}/api/researchjobs/${encodeURIComponent(jobId)}/events`)
}

export async function uploadDataset(file: File): Promise<any> {
  const form = new FormData()
  form.append('file', file)
  const resp = await guardNetwork('/datasets',
    () => fetch(withToken(`${BASE}/api/datasets`), { method: 'POST', body: form }))
  if (!resp.ok) throw new Error(await errorMessage(resp, '/datasets'))
  return resp.json()
}

/** 文档入库（方案 §5）：与数据集上传同口径，只是端点不同。 */
export async function uploadDocument(file: File): Promise<any> {
  const form = new FormData()
  form.append('file', file)
  const resp = await guardNetwork('/documents',
    () => fetch(withToken(`${BASE}/api/documents`), { method: 'POST', body: form }))
  if (!resp.ok) throw new Error(await errorMessage(resp, '/documents'))
  return resp.json()
}

/** 应用内更新：安装类接口必须带此请求头（服务端据此强制跨域预检，阻断 CSRF）。 */
const UPDATE_HEADERS = { 'X-Requested-With': 'oh-ecofin-update' }

export const api = {
  health: () => rest<any>('/health'),
  strategyRecommend: (body: Record<string, any>) =>
    rest<any>('/advisor/strategy-recommend', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  strategyBacktest: (body: Record<string, any>) =>
    rest<any>('/advisor/strategy-backtest', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  generateStrategySignals: (body: Record<string, any>) =>
    rest<any>('/advisor/signals/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  strategySignals: (page = 1, pageSize = 6, unreadOnly = false) =>
    rest<any>(`/advisor/signals?page=${page}&page_size=${pageSize}&unread_only=${unreadOnly}`),
  markStrategySignalRead: (signalId: string) =>
    rest<any>(`/advisor/signals/${encodeURIComponent(signalId)}/read`, { method: 'POST' }),
  backtestFourCharts: (body: Record<string, any>) =>
    rest<any>('/advisor/backtest-four-charts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  weeklyDemo: (body: Record<string, any>) =>
    rest<any>('/analysis/weekly-demo', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  dataSourceDegradation: (ticker = '600519', probeOnline = false) =>
    rest<any>(`/data/source-degradation?ticker=${encodeURIComponent(ticker)}&probe_online=${probeOnline}`),
  mcpConnection: () => rest<any>('/mcp/connection'),
  diagnostics: () => rest<any>('/diagnostics'),
  reportDraft: (draftId = 'data') =>
    rest<any>(`/report-drafts/${encodeURIComponent(draftId)}`),
  saveReportDraft: (draftId: string, body: any) =>
    rest<any>(`/report-drafts/${encodeURIComponent(draftId)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  createResearchJob: (question: string, mode = 'chat') =>
    rest<any>('/researchjobs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, mode })
    }),
  cancelResearchJob: (jobId: string) =>
    rest<any>(`/researchjobs/${encodeURIComponent(jobId)}`, { method: 'DELETE' }),
  liveEnable: (body: { confirm_phrase: string; confirm_again: boolean }) =>
    rest<any>('/live/enable', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  // 应用内更新（v1.1.5）：更新源为 GitHub Release，详见 src/update.ts
  updateCheck: (force = false) => rest<any>(`/update/check${force ? '?force=true' : ''}`),
  updateApply: () => rest<any>('/update/apply', { method: 'POST', headers: UPDATE_HEADERS }),
  updateStatus: () => rest<any>('/update/status', { headers: UPDATE_HEADERS }),
  updateOpen: (url: string) => rest<any>('/update/open', {
    method: 'POST',
    headers: { ...UPDATE_HEADERS, 'Content-Type': 'application/json' },
    body: JSON.stringify({ url })
  }),
  secretKeysStatus: () => rest<any>('/settings/keys'),
  secretKeysSave: (body: Record<string, string | string[]>) =>
    rest<any>('/settings/keys', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  // 配置域（方案 §7）：厂商预设 / 测试连接 / 健康度检查表
  healthChecks: () => rest<any>('/health/checks'),
  llmPresets: () => rest<any>('/llm/presets'),
  llmConfig: () => rest<any>('/llm/config'),
  saveLlmConfig: (body: any) =>
    rest<any>('/llm/config', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  llmTest: (body: {
    tier: 'primary' | 'economy'
    preset_id?: string
    base_url?: string
    model?: string
    key?: string
  }) =>
    rest<any>('/llm/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  createSession: () => rest<any>('/sessions', { method: 'POST' }),
  listSessions: () => rest<any>('/sessions'),
  messages: (sid: string) => rest<any>(`/sessions/${sid}/messages`),
  costSummary: () => rest<any>('/cost/summary'),
  sendFeedback: (body: { session_id: string; run_id?: string; rating: 'up' | 'down'; comment?: string }) =>
    rest<any>('/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  riskQuestions: () => rest<any>('/risk-questions'),
  decisions: (symbol: string) => rest<any>(`/decisions/${symbol}`),
  // 结算日历（方案 §8）：按月 T+N 到期决策 + 到期前一日提醒
  decisionsCalendar: (year?: number, month?: number) => {
    const qs = year && month ? `?year=${year}&month=${month}` : ''
    return rest<any>(`/decisions/calendar${qs}`)
  },
  signals: (symbol: string, mode = 'long_only', gross = 0.8) =>
    rest<any>(`/signals/${symbol}?mode=${encodeURIComponent(mode)}&gross=${gross}`),
  signalHistory: (symbol = '', limit = 50) =>
    rest<any>(`/signals/history?symbol=${encodeURIComponent(symbol)}&limit=${limit}`),
  paperQuote: (symbol: string) => rest<any>(`/paper/quote/${symbol}`),
  paperAccount: (riskLevel = 'R3') =>
    rest<any>(`/paper/account?risk_level=${encodeURIComponent(riskLevel)}`),
  paperOrder: (body: any) =>
    rest<any>('/paper/orders', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  paperOrders: (limit = 20) => rest<any>(`/paper/orders?limit=${limit}`),
  paperRiskEvents: (limit = 50) => rest<any>(`/paper/risk-events?limit=${limit}`),
  paperRollDay: (riskLevel = 'R3') =>
    rest<any>(`/paper/roll-day?risk_level=${encodeURIComponent(riskLevel)}`, { method: 'POST' }),
  advisorAssess: (body: any[] | Record<string, any>) =>
    rest<any>('/advisor/assess', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(Array.isArray(body) ? { answers: body } : body)
    }),
  advisorSavedProfile: () => rest<any>('/advisor/profile'),
  advisorPortfolio: (body: any) =>
    rest<any>('/advisor/portfolio', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  advisorPortfolioReport: (body: any) =>
    rest<any>('/advisor/portfolio/report', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  advisorStatement: (text: string) =>
    rest<any>('/advisor/statement', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text })
    }),
  advisorGoal: (body: {
    goal_type: string
    target_amount: number
    years: number
    initial_principal: number
    periodic_contribution: number
    contribution_frequency: string
    risk_level: string
    seed: number
  }) =>
    rest<any>('/advisor/goal', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  attributionStats: () => rest<any>('/memory/attribution_stats'),
  liveStatus: () => rest<any>('/live/status'),
  liveProbe: () => rest<any>('/live/probe', { method: 'POST' }),
  datasets: () => rest<any>('/datasets'),
  datasetProfile: (datasetId: string) =>
    rest<any>(`/datasets/${encodeURIComponent(datasetId)}/profile`),
  datasetVersions: (datasetId: string) =>
    rest<any>(`/datasets/${encodeURIComponent(datasetId)}/versions`),
  // 文档入库（方案 §5）：列表 / 详情 / 按页读取 / 粘贴与分享文本
  documents: () => rest<any>('/documents'),
  document: (docId: string) => rest<any>(`/documents/${encodeURIComponent(docId)}`),
  documentPages: (docId: string) =>
    rest<any>(`/documents/${encodeURIComponent(docId)}/pages`),
  pasteDocument: (body: { text: string; name?: string; source?: 'paste' | 'share' }) =>
    rest<any>('/documents/text', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  // 抽取块（方案 §4）：抽取 → 预览（编辑/删除/重抽）→ 收录到草稿
  extractionLimits: () => rest<any>('/extraction/limits'),
  extractDocument: (docId: string) =>
    rest<any>(`/extraction/${encodeURIComponent(docId)}/extract`, { method: 'POST' }),
  extractionCandidates: (docId: string) =>
    rest<any>(`/extraction/${encodeURIComponent(docId)}/candidates`),
  editCandidate: (pointId: string, body: string | Record<string, unknown>) =>
    rest<any>(`/extraction/candidates/${encodeURIComponent(pointId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(typeof body === 'string' ? { text: body } : body)
    }),
  confirmCandidate: (pointId: string, confirmedBy = 'user') =>
    rest<any>(`/extraction/candidates/${encodeURIComponent(pointId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status: 'confirmed', confirmed_by: confirmedBy })
    }),
  rejectCandidate: (pointId: string, confirmedBy = 'user') =>
    rest<any>(`/extraction/candidates/${encodeURIComponent(pointId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status: 'rejected', confirmed_by: confirmedBy })
    }),
  reopenCandidate: (pointId: string, confirmedBy = 'user') =>
    rest<any>(`/extraction/candidates/${encodeURIComponent(pointId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'reopen', confirmed_by: confirmedBy })
    }),
  deleteCandidate: (pointId: string) =>
    rest<any>(`/extraction/candidates/${encodeURIComponent(pointId)}`, { method: 'DELETE' }),
  reextractCandidate: (pointId: string) =>
    rest<any>(`/extraction/candidates/${encodeURIComponent(pointId)}/reextract`, { method: 'POST' }),
  approveExtraction: (docId: string, ids: string[], confirmedBy = 'user') =>
    rest<any>(`/extraction/${encodeURIComponent(docId)}/approve`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ids, confirmed_by: confirmedBy })
    }),
  catalogStats: () => rest<any>('/catalog/stats'),
  catalogSearch: (params: Record<string, string | number>) => {
    const qs = new URLSearchParams(
      Object.entries(params).map(([key, value]) => [key, String(value)])).toString()
    return rest<any>(`/catalog/search?${qs}`)
  },
  catalogImport: (body: any) =>
    rest<any>('/catalog/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  runs: (limit = 50) => rest<any>(`/runs?limit=${limit}`),
  runDetail: (runId: string) => rest<any>(`/runs/${encodeURIComponent(runId)}`),
  traceExport: (traceId: string) => rest<any>(`/traces/${encodeURIComponent(traceId)}`),
  analysisModules: () => rest<any>('/analysis/modules'),
  analysisRun: (body: any) =>
    rest<any>('/analysis/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  reports: (limit = 50) => rest<any>(`/reports?limit=${limit}`),
  report: (reportId: string) => rest<any>(`/reports/${encodeURIComponent(reportId)}`),
  composeReport: (body: any) =>
    rest<any>('/reports', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }),
  reportFileUrl: (reportId: string, format: string) =>
    withToken(`${BASE}/api/reports/${encodeURIComponent(reportId)}/export/${format}`),
  rerunReport: (reportId: string) =>
    rest<any>(`/reports/${encodeURIComponent(reportId)}/rerun`, { method: 'POST' }),
  auditReports: (limit = 50) => rest<any>(`/audit/reports?limit=${limit}`),
  auditReport: (reportId: string) =>
    rest<any>(`/audit/reports/${encodeURIComponent(reportId)}`),
  uploadDataset,
  resume: (sessionId: string, qid: string, choice: string) =>
    rest<any>('/chat/resume', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, qid, choice })
    }),
  // 逐步确认（方案 §6.1）：continue 继续下一轮 / stop 停止并出阶段小结
  chatStep: (sessionId: string, action: 'continue' | 'stop') =>
    rest<any>('/chat/step', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, action })
    }),
  // 成本预览（方案 §6.2）：发送前「预计 N 轮 / ≈¥X」，与 CostView 熔断进度同源
  costPreview: (mode = 'chat') =>
    rest<any>(`/cost/preview?mode=${encodeURIComponent(mode)}`)
}
