/** 量化研究前端纯函数：IC 曲线降采样/SVG 坐标与数据健康红黄绿摘要（第二轮 §11 / §15）。 */

export interface IcPoint { horizon: number; ic: number }

export interface HealthView {
  status: 'green' | 'yellow' | 'red'
  label: string
  isRed: boolean
  issues: string[]
  summary: Record<string, any>
  bannerText: string
  badgeClass: string
}

export function downsamplePoints(points: IcPoint[], maxPoints: number): IcPoint[] {
  const cap = Math.max(2, Math.floor(Number(maxPoints) || 2))
  if (points.length <= cap) return [...points]
  const idxSet = new Set<number>()
  for (let i = 0; i < cap; i++) {
    idxSet.add(Math.round((i * (points.length - 1)) / (cap - 1)))
  }
  const idxs = Array.from(idxSet).sort((a, b) => a - b)
  return idxs.map(i => points[i])
}

function extractRawPoints(ic: any): IcPoint[] {
  if (!ic || typeof ic !== 'object') return []
  const raw: any[] = []
  if (Array.isArray(ic.ic_curve) && ic.ic_curve.length) {
    for (const p of ic.ic_curve) {
      if (p && typeof p === 'object') raw.push({ horizon: Number(p.horizon), ic: Number(p.ic) })
    }
  } else if (Array.isArray(ic.ic_values) && Array.isArray(ic.horizons)) {
    ic.ic_values.forEach((v: any, i: number) => raw.push({ horizon: Number(ic.horizons[i]), ic: Number(v) }))
  } else {
    const m = ic.ics || ic.ic_by_horizon || {}
    for (const [k, v] of Object.entries(m)) raw.push({ horizon: Number(k), ic: Number(v) })
  }
  return raw
    .filter(p => Number.isFinite(p.horizon) && Number.isFinite(p.ic))
    .sort((a, b) => a.horizon - b.horizon)
}

export function buildIcChartModel(ic: any, opts: { animation?: boolean; maxPoints?: number } = {}) {
  const raw = extractRawPoints(ic)
  const maxPoints = Math.max(2, Math.floor(Number(opts.maxPoints ?? 60) || 60))
  const animation = opts.animation !== false
  const points = downsamplePoints(raw, maxPoints)
  const values = points.map(p => p.ic)
  return {
    points, values,
    labels: points.map(p => `T+${p.horizon}`),
    halfLife: ic && (ic.half_life ?? ic.halflife) != null ? Number(ic.half_life ?? ic.halflife) : null,
    count: points.length, inputCount: raw.length, maxPoints,
    lightMode: !animation,
    option: {
      animation,
      series: [{ type: 'line', name: 'Rank IC', data: values, smooth: animation && points.length <= 40 }],
    },
    tableRows: points.map(p => ({ horizon: p.horizon, label: `T+${p.horizon}`, ic: p.ic })),
  }
}

export function pointCoordinates(points: IcPoint[], width = 640, height = 220, pad = 28): { x: number; y: number }[] {
  if (!points.length) return []
  const xs = points.map(p => p.horizon)
  const ys = points.map(p => p.ic)
  const minX = Math.min(...xs), maxX = Math.max(...xs)
  const minY = Math.min(...ys, 0), maxY = Math.max(...ys, 0.05)
  const spanX = maxX - minX || 1, spanY = maxY - minY || 1
  return points.map(p => ({
    x: Number((pad + ((p.horizon - minX) / spanX) * (width - pad * 2)).toFixed(2)),
    y: Number((height - pad - ((p.ic - minY) / spanY) * (height - pad * 2)).toFixed(2)),
  }))
}

function normalizeStatus(rawStatus: any, rawLabel: any): 'green' | 'yellow' | 'red' {
  const s = String(rawStatus || '').toLowerCase()
  if (s === 'red' || s === 'bad') return 'red'
  if (s === 'yellow' || s === 'warn' || s === 'warning') return 'yellow'
  if (s === 'green' || s === 'ok') return 'green'
  const l = String(rawLabel || '')
  if (l.includes('红')) return 'red'
  if (l.includes('黄')) return 'yellow'
  if (l.includes('绿')) return 'green'
  return 'yellow' // 未知/异常状态保守按黄灯提示复核，绝不默认放行绿灯
}

export function summarizeHealthReport(report: any): HealthView {
  const r = report && typeof report === 'object' ? report : {}
  const status = normalizeStatus(r.status ?? r.summary?.status, r.label ?? r.color)
  const label = status === 'red' ? '红' : status === 'yellow' ? '黄' : '绿'
  const rawIssues = Array.isArray(r.issues) ? r.issues : []
  const lines: string[] = []
  for (const it of rawIssues) {
    if (typeof it === 'string' && it.trim()) lines.push(it.trim())
    else if (it && typeof it === 'object') {
      const sym = it.symbol ? `${it.symbol} · ` : ''
      lines.push(`${sym}${it.label ? `${it.label}：` : ''}${it.detail ?? JSON.stringify(it)}`)
    }
  }
  if (!lines.length && Array.isArray(r.symbols)) {
    for (const s of r.symbols) {
      for (const iss of s?.issues || []) {
        const detail = typeof iss === 'string' ? iss : iss?.detail
        if (detail) lines.push(`${s.symbol} · ${detail}`)
      }
    }
  }
  const dedup = Array.from(new Set(lines)).slice(0, 60)
  const bannerText = status === 'red'
    ? `数据健康红灯警告（红）：检测到严重数据质量问题（共 ${dedup.length} 项明细），相关标红问题已列明，请勿静默忽略！`
    : status === 'yellow'
      ? `数据健康黄灯提醒（黄）：存在需复核的数据瑕疵（${dedup.length} 项），建议核对后再用于回测。`
      : '数据健康绿灯（绿）：已检查项未发现异常。'
  return {
    status, label, isRed: status === 'red', issues: dedup,
    summary: r.summary || {}, bannerText,
    badgeClass: `health-badge-${status}`,
  }
}
