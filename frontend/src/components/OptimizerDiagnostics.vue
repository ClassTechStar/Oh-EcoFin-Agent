<script setup lang="ts">
/** S3 优化器族诊断面板：选择树、mode/风险模型控制、饼图/风险贡献、换手对比与滚动12月漂移热力图。
 *  纯 SVG + CSS 网格渲染（不新增依赖、不新增首屏图表 chunk）；所有文本插值防 XSS。 */
import { computed, ref } from 'vue'
import { api } from '../sse'
import MdCard from './MdCard.vue'
import MdChip from './MdChip.vue'
import MdButton from './MdButton.vue'
import MdTextField from './MdTextField.vue'
import MdEmptyState from './MdEmptyState.vue'

const props = withDefaults(defineProps<{
  result: any
  loading?: boolean
  report?: any
  reportLoading?: boolean
}>(), { loading: false, report: null, reportLoading: false })

const emit = defineEmits<{
  (e: 'run', options: Record<string, any>): void
  (e: 'export-report', options: Record<string, any>): void
}>()

const MODE_LIST = [
  { id: 'max_sharpe', label: '最大夏普 max_sharpe' },
  { id: 'min_volatility', label: '最小波动 min_volatility' },
  { id: 'hrp', label: '层次平价 hrp' },
  { id: 'herc', label: '层次等风险贡献 herc' },
  { id: 'cvar', label: '尾部风险 cvar' },
  { id: 'bl', label: '融合观点 bl' },
  { id: 'min_turnover', label: '控换手 min_turnover' },
  { id: 'max_assets', label: '限标的数 max_assets' },
]
const MODE_LABELS: Record<string, string> = Object.fromEntries(
  MODE_LIST.map(m => [m.id, m.label])
)
const RISK_MODELS = [
  { id: 'ledoit_wolf', label: 'Ledoit-Wolf 收缩（默认）' },
  { id: 'sample', label: '样本协方差' },
  { id: 'shrunk_covariance', label: '常数相关收缩' },
  { id: 'oracle_approximating', label: 'Oracle Approximating 收缩' },
  { id: 'exponential', label: '指数加权协方差' },
]
const PALETTE = ['#4f7cac', '#d08770', '#7fb069', '#b48ead', '#e0a458', '#5aa9a3', '#c45a5a', '#8ca6c0']

const selectedMode = ref('auto')
const riskModel = ref('ledoit_wolf')
const wPrev = ref<Record<string, number> | null>(null)
const maxTurnover = ref('1.2')
const maxAssets = ref('4')
const portfolioValue = ref('100000')
const blSignals = ref('')
const optError = ref('')

function currentOptions(): Record<string, any> | { error: string } {
  const opts: Record<string, any> = {
    mode: selectedMode.value === 'auto' ? null : selectedMode.value,
    auto_select: selectedMode.value === 'auto',
    risk_model: riskModel.value,
    include_drift: true,
  }
  if (wPrev.value) opts.w_prev = wPrev.value
  if (selectedMode.value === 'min_turnover') {
    const mt = Number(maxTurnover.value)
    if (!Number.isFinite(mt) || mt < 0 || mt > 2) return { error: '换手 L1 预算须在 0–2 之间' }
    opts.max_turnover = mt
  }
  if (selectedMode.value === 'max_assets') {
    const ma = Number(maxAssets.value), pv = Number(portfolioValue.value)
    if (!Number.isInteger(ma) || ma < 1 || ma > 10) return { error: '标的数上限须为 1–10 整数' }
    if (!Number.isFinite(pv) || pv <= 0) return { error: '组合金额须为正数' }
    opts.max_assets = ma
    opts.portfolio_value = pv
  }
  if (selectedMode.value === 'bl' && blSignals.value.trim()) {
    const parsed: Record<string, number> = {}
    for (const rawItem of blSignals.value.split(/[,，;；\n]+/).map(s => s.trim()).filter(Boolean)) {
      const m = /^(\d{6})\s*[:：]\s*(-?\d+(?:\.\d+)?)$/.exec(rawItem)
      if (!m) return { error: 'BL 观点格式应为 6位代码:信号（如 600519:0.8, 000001:-0.5）' }
      const sig = Number(m[2])
      if (!Number.isFinite(sig) || sig < -1 || sig > 1) return { error: 'BL 观点信号须在 [-1, 1] 区间内' }
      parsed[m[1]] = sig
    }
    if (Object.keys(parsed).length) opts.debate_consensus = parsed
  }
  return opts
}

function emitRun(): boolean {
  const opts = currentOptions()
  if ('error' in opts) { optError.value = String(opts.error); return false }
  optError.value = ''
  emit('run', opts)
  return true
}

function emitExport(): void {
  const opts = currentOptions()
  if ('error' in opts) { optError.value = String(opts.error); return }
  optError.value = ''
  emit('export-report', opts)
}

function setPrevFromCurrent() {
  if (!props.result?.weights) return
  wPrev.value = { ...props.result.weights }
}

const selection = computed(() => props.result?.selection_tree || null)
const isDebateBl = computed(() =>
  props.result?.mode === 'bl' && props.result?.views_disclaimer === '观点来自课堂辩论'
)
const effectiveModeLabel = computed(() => {
  const m = props.result?.mode
  return MODE_LABELS[m] || m || '尚未生成'
})

function fmtLevel(v: any): string {
  const n = Number(v ?? 0)
  if (!Number.isFinite(n)) return '—'
  return `${(n * 100).toFixed(2)}%`
}

function fmtSigned(v: any): string {
  const n = Number(v ?? 0)
  return `${n >= 0 ? '+' : ''}${(n * 100).toFixed(2)}%`
}

function polar(cx: number, cy: number, r: number, angleDeg: number): [number, number] {
  const rad = (angleDeg * Math.PI) / 180
  return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)]
}

function arcPath(startFrac: number, endFrac: number): string {
  const span = Math.min(Math.max(endFrac - startFrac, 0.0005), 0.9998)
  const a0 = startFrac * 360, a1 = (startFrac + span) * 360
  const [x0o, y0o] = polar(50, 50, 46, a0)
  const [x1o, y1o] = polar(50, 50, 46, a1)
  const [x1i, y1i] = polar(50, 50, 27, a1)
  const [x0i, y0i] = polar(50, 50, 27, a0)
  const large = span > 0.5 ? 1 : 0
  return `M${x0o.toFixed(2)},${y0o.toFixed(2)} A46,46 0 ${large} 1 ${x1o.toFixed(2)},${y1o.toFixed(2)} L${x1i.toFixed(2)},${y1i.toFixed(2)} A27,27 0 ${large} 0 ${x0i.toFixed(2)},${y0i.toFixed(2)} Z`
}

const pieSlices = computed(() => {
  const weights: Record<string, number> = props.result?.weights || {}
  const entries = Object.entries(weights).filter(([, w]) => Number(w) > 0)
  const total = entries.reduce((acc, [, w]) => acc + Number(w), 0) || 1
  let cursor = 0
  return entries.map(([sym, w], i) => {
    const frac = Number(w) / total
    const d = arcPath(cursor, cursor + frac)
    cursor += frac
    return { symbol: sym, weight: Number(w), frac, d, color: PALETTE[i % PALETTE.length] }
  })
})

const riskRows = computed(() => {
  const weights: Record<string, number> = props.result?.weights || {}
  const rc = props.result?.risk_contributions || {}
  return Object.keys(weights)
    .sort((a, b) => Number(weights[b]) - Number(weights[a]))
    .map(sym => ({
      symbol: sym, weight: Number(weights[sym] || 0),
      riskShare: Number(rc[sym]?.risk_share_pct ?? Number(weights[sym] || 0) * 100),
      riskWeightRatio: Number(weights[sym] || 0) > 0
        ? Number(rc[sym]?.risk_share_pct ?? 0) / (Number(weights[sym]) * 100) : 1,
    }))
})

const turnoverRows = computed(() => {
  const t = props.result?.turnover_comparison
  if (!t) return []
  return [
    { label: '双边 L1 换手（Σ|Δw|）', before: t.before_l1, after: t.after_l1, diff: t.change_l1 },
    { label: '单边换手（约一半）', before: t.before_one_side, after: t.after_one_side,
      diff: Number(t.after_one_side ?? 0) - Number(t.before_one_side ?? 0) },
  ]
})

const drift = computed(() => props.result?.rolling_stability || null)

function cellWeight(ri: number, ci: number): number {
  const rows = drift.value?.rows || []
  const syms = drift.value?.symbols || []
  const w = rows[ri]?.weights?.[syms[ci]]
  return Number.isFinite(Number(w)) ? Number(w) : 0
}

function heatStyle(value: number): Record<string, string> {
  const intensity = Math.min(1, Math.max(0, value / 0.5))
  return {
    backgroundColor: `rgba(79, 124, 172, ${(0.07 + intensity * 0.72).toFixed(3)})`,
    color: intensity > 0.62 ? '#ffffff' : 'var(--text-primary)',
  }
}

const integerAlloc = computed(() => props.result?.optimizer_extra?.integer_allocation || null)
const cvarValue = computed(() => props.result?.optimizer_extra?.cvar_value)

const reportLinks = computed(() => {
  const r = props.report
  if (!r?.report_id) return []
  return [
    { label: '下载 HTML', href: api.reportFileUrl(r.report_id, 'html') },
    { label: '下载 Word', href: api.reportFileUrl(r.report_id, 'docx') },
    { label: '下载 Excel', href: api.reportFileUrl(r.report_id, 'xlsx') },
  ]
})
</script>

<template>
  <MdCard variant="outlined" class="opt-card">
    <div class="opt-head">
      <div>
        <h3 class="opt-title">组合优化器族与选择树</h3>
        <p class="opt-hint">支持 HRP / HERC / CVaR / Black-Litterman / 换手约束 / 标的数上限；选择树按 S1 风险模板裁剪可选模式</p>
      </div>
      <div class="opt-actions">
        <MdButton icon="dashboard" :loading="loading" @click="emitRun">按选项重算组合</MdButton>
        <MdButton variant="tonal" icon="shield" :loading="reportLoading"
                  @click="emitExport">导出组合审计报告</MdButton>
      </div>
    </div>

    <div class="controls">
      <span class="ctl-label">优化器模式</span>
      <MdChip :selected="selectedMode === 'auto'" @click="selectedMode = 'auto'">自动（跟随选择树）</MdChip>
      <MdChip v-for="m in MODE_LIST" :key="m.id" :selected="selectedMode === m.id"
              @click="selectedMode = m.id">{{ m.label }}</MdChip>
    </div>

    <div class="param-row">
      <label class="select-label">风险模型
        <select v-model="riskModel" class="opt-select" aria-label="风险模型">
          <option v-for="rm in RISK_MODELS" :key="rm.id" :value="rm.id">{{ rm.label }}</option>
        </select>
      </label>
      <template v-if="selectedMode === 'min_turnover'">
        <MdTextField v-model="maxTurnover" type="number" label="L1 双边换手预算" class="param-field"
                     supporting="Σ|Δw| 上限；单边换手约为其一半，且须满足单票上限最小需求" />
      </template>
      <template v-if="selectedMode === 'max_assets'">
        <MdTextField v-model="maxAssets" type="number" label="最多标的数 max_assets" class="param-field" />
        <MdTextField v-model="portfolioValue" type="number" label="组合金额（元，用于整手分配）" class="param-field" />
      </template>
      <MdButton variant="text" icon="trading" :disabled="!result?.weights" @click="setPrevFromCurrent">
        将当前组合设为上期持仓 w_prev
      </MdButton>
      <MdChip v-if="wPrev" icon="check">已设上期持仓（{{ Object.keys(wPrev).length }} 只）</MdChip>
    </div>
    <MdTextField v-if="selectedMode === 'bl'" v-model="blSignals" class="bl-input"
                 label="BL 辩论观点（6位代码:信号[-1,1]，逗号分隔）"
                 placeholder="如 600519:0.8, 000001:-0.5（留空则如实标注为先验均衡，不冒充辩论观点）" />

    <p v-if="optError" class="err-text" role="alert">{{ optError }}</p>

    <div v-if="selection" class="tree-box">
      <div class="tree-flow" aria-label="优化器选择树路径">
        <div class="tree-node"><span class="tn-k">① 风险等级</span><strong>{{ selection.level }}</strong></div>
        <span class="tree-arrow" aria-hidden="true">→</span>
        <div class="tree-node"><span class="tn-k">② 相关性</span>
          <strong>{{ selection.correlation_regime }}（实测 {{ selection.correlation_value_measured }}）</strong>
        </div>
        <span class="tree-arrow" aria-hidden="true">→</span>
        <div class="tree-node"><span class="tn-k">③ 标的数</span><strong>{{ selection.n_assets }} 只</strong></div>
        <span class="tree-arrow" aria-hidden="true">→</span>
        <div class="tree-node tree-node--active"><span class="tn-k">④ 选择树推荐</span>
          <strong>{{ selection.recommended_mode }}</strong>
        </div>
      </div>
      <p class="tree-reason"><strong>一句为什么</strong>：{{ selection.reason }}</p>
      <div class="controls">
        <span class="ctl-label">备选（点击切换）</span>
        <MdChip v-for="alt in (selection.alternatives || [])" :key="alt.mode" :selected="selectedMode === alt.mode"
                @click="selectedMode = alt.mode">{{ alt.label }}</MdChip>
      </div>
      <p class="opt-hint">模板允许优化器：{{ (selection.allowed_by_template || []).join(' / ') }} · 当前实际执行：<strong>{{ effectiveModeLabel }}</strong></p>
    </div>

    <div v-if="report" class="report-out">
      <MdChip :icon="report.audit?.status === 'passed' ? 'check' : 'warning'">
        报告 {{ report.report_id }} · 审计 {{ report.audit?.status }} · G1–G5 已核验
      </MdChip>
      <a v-for="link in reportLinks" :key="link.label" :href="link.href" target="_blank" rel="noopener"
         class="dl-link">{{ link.label }}</a>
    </div>

    <MdEmptyState v-if="!result?.weights" icon="dashboard" title="尚未生成优化器诊断"
                  description="选择上方优化器模式后点击「按选项重算组合」，或先用默认组合再比较模式差异" />

    <template v-else>
      <div v-if="result.views_disclaimer" class="bl-notice" role="note">
        {{ result.views_disclaimer }}<template v-if="isDebateBl">：Black-Litterman 的 P/Q 观点来自课堂辩论共识刻度（signal×12%），非真实投研观点，不构成收益预测。</template>
      </div>

      <div class="diag-grid">
        <section class="diag-block">
          <h4 class="sub-title">权重饼图与风险贡献</h4>
          <div class="pie-wrap">
            <svg class="donut" viewBox="0 0 100 100" role="img" aria-label="组合权重饼图">
              <path v-for="s in pieSlices" :key="s.symbol" :d="s.d" :fill="s.color">
                <title>{{ s.symbol }}：{{ fmtLevel(s.weight) }}</title>
              </path>
            </svg>
            <div class="risk-legend">
              <div v-for="r in riskRows" :key="r.symbol" class="risk-row">
                <div class="risk-row__head">
                  <span class="num">{{ r.symbol }}</span>
                  <span class="num">权重 {{ fmtLevel(r.weight) }} · 风险贡献 {{ r.riskShare.toFixed(1) }}%</span>
                </div>
                <div class="dual-bar" aria-hidden="true">
                  <span class="dual-bar__w" :style="{ width: `${Math.min(100, r.weight * 100)}%` }" />
                  <span class="dual-bar__r" :style="{ width: `${Math.min(100, r.riskShare)}%` }" />
                </div>
              </div>
            </div>
          </div>
          <div class="bar-legend"><span>蓝条：权重占比</span><span>橙条：风险贡献占比</span></div>
          <div class="chips-line">
            <MdChip v-if="cvarValue !== undefined" icon="shield">CVaR（尾部口径）：{{ cvarValue }}</MdChip>
            <MdChip v-if="result.point" icon="info">波动 {{ fmtLevel(result.point.vol) }} · 预期 {{ fmtLevel(result.point.ret) }} · 夏普 {{ result.point.sharpe }}</MdChip>
          </div>
        </section>

        <section class="diag-block">
          <h4 class="sub-title">换手约束前后对比</h4>
          <p class="opt-hint">对比基准：{{ result.turnover_comparison?.baseline }}</p>
          <table class="data-table num">
            <thead><tr><th>指标</th><th>调整前</th><th>调整后</th><th>变化</th></tr></thead>
            <tbody>
              <tr v-for="row in turnoverRows" :key="row.label">
                <td>{{ row.label }}</td><td>{{ fmtLevel(row.before) }}</td>
                <td>{{ fmtLevel(row.after) }}</td><td>{{ fmtSigned(row.diff) }}</td>
              </tr>
            </tbody>
          </table>
          <p class="opt-hint">{{ result.turnover_comparison?.comparison_note }}</p>

          <template v-if="integerAlloc && integerAlloc.shares && Object.keys(integerAlloc.shares).length">
            <h4 class="sub-title">DiscreteAllocation 整手分配（{{ integerAlloc.lot_size }} 股/手）</h4>
            <table class="data-table num">
              <thead><tr><th>标的</th><th>股数</th></tr></thead>
              <tbody>
                <tr v-for="(sh, sym) in integerAlloc.shares" :key="sym"><td>{{ sym }}</td><td>{{ sh }}</td></tr>
              </tbody>
            </table>
            <p class="opt-hint">已投入 {{ integerAlloc.invested_value }} 元 · 剩余现金 {{ integerAlloc.cash_leftover }} 元 / 本金 {{ integerAlloc.portfolio_value }} 元</p>
          </template>
        </section>
      </div>

      <section v-if="drift && drift.dates?.length" class="diag-block">
        <h4 class="sub-title">滚动 12 个月权重漂移热力图（单元格为权重 %）</h4>
        <p class="opt-hint">每个调仓点用过去 244 个交易日窗口估计（参考模式 {{ drift.rolling_mode }}），月均 L1 漂移 {{ fmtLevel(drift.mean_monthly_turnover_l1) }}</p>
        <div class="drift-scroll">
          <table class="drift-table num">
            <thead><tr><th>调仓日期</th><th v-for="s in drift.symbols" :key="s">{{ s }}</th></tr></thead>
            <tbody>
              <tr v-for="(d, ri) in drift.dates" :key="d">
                <th>{{ d }}</th>
                <td v-for="(s, ci) in drift.symbols" :key="s"
                    :style="heatStyle(cellWeight(ri, ci))"
                    :aria-label="`${d} ${s} 权重 ${fmtLevel(cellWeight(ri, ci))}`">
                  {{ fmtLevel(cellWeight(ri, ci)) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
  </MdCard>
</template>

<style scoped>
.opt-card { display: flex; flex-direction: column; gap: var(--space-3); }
.opt-head { display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: var(--space-3); }
.opt-title { margin: 0; font-size: 16px; }
.opt-hint { margin: 4px 0 0; font-size: 12px; color: var(--text-muted); line-height: 1.5; }
.opt-actions, .controls, .param-row, .chips-line, .report-out { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ctl-label, .select-label { font-size: 12px; color: var(--text-muted); display: inline-flex; align-items: center; gap: 6px; }
.opt-select { height: 34px; border-radius: var(--md-radius-full); border: 1px solid var(--border-default); background: var(--md-surface-container); color: var(--text-primary); padding: 0 10px; font-size: 12px; }
.param-field { min-width: 190px; flex: 0 1 240px; }
.bl-input { max-width: 560px; }
.err-text { margin: 0; color: var(--md-error); font-size: 12px; }
.tree-box { display: flex; flex-direction: column; gap: 8px; padding: 12px; border-radius: var(--md-radius-m); background: var(--md-surface-container-lowest); border: 1px solid var(--border-subtle); }
.tree-flow { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.tree-node { display: flex; flex-direction: column; padding: 8px 12px; border-radius: var(--md-radius-s); border: 1px solid var(--border-default); background: var(--md-surface-container); min-width: 110px; }
.tree-node--active { border-color: var(--md-primary); background: var(--md-secondary-container); color: var(--md-on-secondary-container); }
.tn-k { font-size: 11px; color: var(--text-muted); }
.tree-node--active .tn-k { color: inherit; opacity: 0.8; }
.tree-arrow { color: var(--text-muted); font-weight: 700; }
.tree-reason { margin: 0; font-size: 12px; line-height: 1.6; }
.report-out { padding: 8px 12px; border-radius: var(--md-radius-s); background: var(--down-bg); }
.dl-link { font-size: 12px; color: var(--md-primary); text-decoration: underline; font-weight: 600; }
.bl-notice { padding: 10px 12px; border-radius: var(--md-radius-s); background: color-mix(in srgb, var(--md-error) 10%, transparent); color: var(--md-error); font-size: 12px; font-weight: 600; line-height: 1.6; }
.diag-grid { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 0.95fr); gap: var(--space-4); }
.diag-block { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.sub-title { margin: 0; font-size: 14px; }
.pie-wrap { display: grid; grid-template-columns: 160px minmax(0, 1fr); align-items: center; gap: 14px; }
.donut { width: 160px; height: 160px; }
.risk-legend { display: flex; flex-direction: column; gap: 6px; }
.risk-row { display: flex; flex-direction: column; gap: 2px; font-size: 11px; }
.risk-row__head { display: flex; justify-content: space-between; gap: 8px; }
.dual-bar { position: relative; height: 10px; border-radius: 6px; background: var(--md-surface-container-high); overflow: hidden; }
.dual-bar__w { display: block; height: 5px; background: #4f7cac; }
.dual-bar__r { position: absolute; left: 0; top: 5px; height: 5px; background: #d08770; }
.bar-legend { display: flex; gap: 14px; font-size: 11px; color: var(--text-muted); }
.data-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.data-table th { text-align: left; font-weight: 600; color: var(--text-muted); padding: 6px 8px; border-bottom: 1px solid var(--border-default); }
.data-table td { padding: 6px 8px; border-bottom: 1px solid var(--border-subtle); }
.drift-scroll { overflow-x: auto; max-width: 100%; }
.drift-table { border-collapse: collapse; font-size: 11px; width: 100%; min-width: 640px; }
.drift-table th, .drift-table td { padding: 5px 6px; text-align: center; border: 1px solid var(--border-subtle); }
.drift-table th { background: var(--md-surface-container); color: var(--text-secondary); }
@media (max-width: 1080px) { .diag-grid { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 640px) { .pie-wrap { grid-template-columns: 1fr; } .donut { margin: 0 auto; } }
</style>
