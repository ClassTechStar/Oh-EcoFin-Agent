/** 回测四图前端 ECharts option 纯函数构建器（第二轮 §13）：支持低端关动画与点数降采样预算。 */

export interface FourBuildOpts {
  animation?: boolean
  maxPoints?: number
}

function indicesFor(n: number, maxPoints: number): number[] {
  const cap = Math.max(2, Math.floor(Number(maxPoints) || 2))
  if (n <= cap) return Array.from({ length: n }, (_, i) => i)
  const set = new Set<number>()
  for (let i = 0; i < cap; i++) set.add(Math.round((i * (n - 1)) / (cap - 1)))
  return Array.from(set).sort((a, b) => a - b)
}

export function buildFourChartOptions(raw: any, opts: FourBuildOpts = {}) {
  const f = raw && raw.nav_comparison ? raw : (raw && raw.four ? raw.four : {})
  const animation = opts.animation !== false
  const maxPoints = Math.max(2, Math.floor(Number(opts.maxPoints ?? f.max_points ?? 500) || 500))

  const navIn = f.nav_comparison || {}
  const navDates: string[] = Array.isArray(navIn.dates) ? navIn.dates : []
  const navS: number[] = Array.isArray(navIn.strategy) ? navIn.strategy.map(Number) : []
  const navB: number[] = Array.isArray(navIn.benchmark) ? navIn.benchmark.map(Number) : []
  const navIdx = indicesFor(navDates.length, maxPoints)
  const pick = (arr: number[]) => navIdx.map(i => (i < arr.length && Number.isFinite(arr[i]) ? arr[i] : null))

  const uwIn = f.underwater || {}
  const uwDates: string[] = Array.isArray(uwIn.dates) ? uwIn.dates : []
  const uwVals: number[] = Array.isArray(uwIn.drawdown) ? uwIn.drawdown.map(Number) : []
  const uwIdx = indicesFor(uwDates.length, maxPoints)
  const uwPick = uwIdx.map(i => (i < uwVals.length && Number.isFinite(uwVals[i]) ? Math.min(0, uwVals[i]) : null))

  const mh = f.monthly_heatmap || {}
  const months = Array.isArray(mh.months) && mh.months.length ? mh.months : Array.from({ length: 12 }, (_, i) => `${i + 1}月`)
  const years = Array.isArray(mh.years) ? mh.years.map(String) : []
  const cells = Array.isArray(mh.cells) ? mh.cells : []
  const cellVals = cells.map((c: any) => Number(c[2])).filter((v: number) => Number.isFinite(v))
  const lim = cellVals.length ? Math.max(1, ...cellVals.map((v: number) => Math.abs(v))) : 10

  const rr = f.risk_return || {}
  const labels = Array.isArray(rr.labels) ? rr.labels : []

  return {
    animation,
    maxPoints,
    navPoints: navIdx.length,
    underwaterPoints: uwIdx.length,
    underwaterMax: uwPick.length ? Math.max(...uwPick.map(v => (v === null ? 0 : v))) : 0,
    nav: {
      animation,
      title: { text: '① 净值对比（策略 vs 基准）' },
      tooltip: { trigger: 'axis' },
      legend: { data: ['策略净值', '基准净值'] },
      xAxis: { type: 'category', data: navIdx.map(i => navDates[i]) },
      yAxis: { type: 'value', name: '净值' },
      series: [
        { type: 'line', name: '策略净值', data: pick(navS), showSymbol: navIdx.length <= 40 },
        { type: 'line', name: '基准净值', data: pick(navB), showSymbol: navIdx.length <= 40 },
      ],
    },
    underwater: {
      animation,
      title: { text: '② 水下回撤曲线（≤0）' },
      tooltip: { trigger: 'axis' },
      xAxis: { type: 'category', data: uwIdx.map(i => uwDates[i]) },
      yAxis: { type: 'value', name: '回撤' },
      series: [{ type: 'line', name: '水下回撤', data: uwPick, areaStyle: { opacity: 0.25 }, showSymbol: false }],
    },
    heatmap: {
      animation: false,
      title: { text: '③ 月度收益热力图（复利 %）' },
      tooltip: {},
      xAxis: { type: 'category', data: months },
      yAxis: { type: 'category', data: years },
      visualMap: {
        min: -Number(lim.toFixed(2)), max: Number(lim.toFixed(2)), calculable: true, orient: 'horizontal',
        inRange: { color: ['#3c9b7b', '#8d94a3', '#d95f5f'] },
      },
      series: [{ type: 'heatmap', name: '月收益率%', data: cells }],
    },
    riskReturn: {
      animation,
      title: { text: '④ 风险收益拆解' },
      tooltip: {},
      legend: { data: ['策略', '基准'] },
      xAxis: { type: 'category', data: labels },
      yAxis: { type: 'value' },
      series: [
        { type: 'bar', name: '策略', data: Array.isArray(rr.strategy) ? rr.strategy : [] },
        { type: 'bar', name: '基准', data: Array.isArray(rr.benchmark) ? rr.benchmark : [] },
      ],
    },
  }
}
