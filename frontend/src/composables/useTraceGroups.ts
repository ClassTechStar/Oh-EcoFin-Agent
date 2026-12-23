/** 运行记录按 trace_id 聚合纯函数（第二轮 §10）：供 RunsPanel 与前端契约测试共用。 */

export interface TraceGroup {
  traceId: string
  label: string
  runs: any[]
  doneCount: number
  failedCount: number
  toolCalls: number
  costCents: number
  startedAt: string
  exportable: boolean
}

export const TRACE_ID_PATTERN = /^[A-Za-z0-9_-]{8,64}$/

export function groupRunsByTrace(runs: any[]): TraceGroup[] {
  const map = new Map<string, any[]>()
  for (const r of runs || []) {
    const tid = String(r?.trace_id || '')
    const key = tid || `legacy:${r?.id ?? ''}`
    const arr = map.get(key) || []
    arr.push(r)
    map.set(key, arr)
  }
  const groups: TraceGroup[] = []
  for (const [key, list] of map.entries()) {
    const tid = String(list[0]?.trace_id || '')
    groups.push({
      traceId: tid || key,
      label: tid || '（历史记录无 trace_id）',
      runs: list,
      doneCount: list.filter(r => r?.state === 'done').length,
      failedCount: list.filter(r => r?.state === 'failed').length,
      toolCalls: list.reduce((s, r) => s + (Number(r?.tool_calls) || 0), 0),
      costCents: list.reduce((s, r) => s + (Number(r?.cost_cents) || 0), 0),
      startedAt: String(list[0]?.started_at || ''),
      exportable: TRACE_ID_PATTERN.test(tid),
    })
  }
  return groups
}

export function filterTraceGroups(groups: TraceGroup[], query: string): TraceGroup[] {
  const q = String(query || '').trim().toLowerCase()
  if (!q) return groups
  return groups.filter(g =>
    g.label.toLowerCase().includes(q)
    || g.runs.some(r => String(r?.id ?? '').toLowerCase().includes(q)))
}
