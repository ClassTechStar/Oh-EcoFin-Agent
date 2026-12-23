<script setup lang="ts">
/** 回测四图前端面板（第二轮 §13）：净值对比、水下回撤（≤0）、月度收益热力、风险收益拆解。
 *  复用 AnalysisChart（按需异步注册 ECharts），低端模式关动画并降采样。 */
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '../sse'
import { buildFourChartOptions } from '../composables/useBacktestFourCharts'
import MdButton from './MdButton.vue'
import MdCard from './MdCard.vue'
import AnalysisChart from './AnalysisChart.vue'

const props = withDefaults(defineProps<{
  fourData?: Record<string, any> | null
  maxPoints?: number
  lightMode?: boolean
}>(), { fourData: null, maxPoints: 240, lightMode: false })

const localFour = ref<Record<string, any> | null>(props.fourData)
const light = ref(Boolean(props.lightMode))
const loading = ref(false)
const errorMsg = ref('')

watch(() => props.fourData, v => { if (v) localFour.value = v })
watch(() => props.lightMode, v => { light.value = Boolean(v) })

const built = computed(() => localFour.value
  ? buildFourChartOptions(localFour.value, {
      animation: !light.value, maxPoints: light.value ? Math.min(60, props.maxPoints) : props.maxPoints,
    })
  : null)

function withThemeColors(opt: any, fg: string): any {
  const copy = JSON.parse(JSON.stringify(opt || {}))
  copy.textStyle = { color: fg }
  copy.title = { ...(copy.title || {}), textStyle: { color: fg, fontSize: 13 } }
  copy.legend = { ...(copy.legend || {}), textStyle: { color: fg } }
  copy.xAxis = { ...(copy.xAxis || {}), axisLabel: { color: fg } }
  copy.yAxis = { ...(copy.yAxis || {}), axisLabel: { color: fg }, nameTextStyle: { color: fg } }
  if (copy.visualMap) copy.visualMap.textStyle = { color: fg }
  return copy
}

const themed = computed(() => {
  if (!built.value) return null
  const fg = typeof document !== 'undefined' && document.body
    ? (getComputedStyle(document.body).color || 'rgb(40, 40, 40)')
    : 'rgb(40, 40, 40)'
  return {
    nav: withThemeColors(built.value.nav, fg),
    underwater: withThemeColors(built.value.underwater, fg),
    heatmap: withThemeColors(built.value.heatmap, fg),
    riskReturn: withThemeColors(built.value.riskReturn, fg),
  }
})

async function loadDemoFour(): Promise<void> {
  loading.value = true
  errorMsg.value = ''
  try {
    localFour.value = await api.backtestFourCharts({
      risk_level: 'R3', amount: 100000,
      start_date: '2024-01-02', end_date: '2026-12-18',
      max_points: props.maxPoints, animation: !light.value,
    })
  } catch (e: any) {
    errorMsg.value = `回测四图加载失败：${e?.message || e}`
  } finally {
    loading.value = false
  }
}

function toggleLight(): void {
  light.value = !light.value
}

onMounted(() => {
  if (!localFour.value) loadDemoFour()
})
</script>

<template>
  <MdCard variant="outlined" class="bf-panel" data-testid="backtest-four-charts">
    <div class="bf-head">
      <div>
        <strong>回测可视化四图</strong>
        <p class="muted">水下回撤恒 ≤0；月度收益按复利 prod(1+r)-1 计算；低端轻量模式关闭动画并降采样折线</p>
      </div>
      <div class="bf-actions">
        <MdButton :variant="light ? 'tonal' : 'outlined'" small data-action="toggle-four-light-mode" @click="toggleLight">
          {{ light ? '当前：低端轻量（关动画）' : '切换低端轻量' }}
        </MdButton>
        <MdButton variant="tonal" small :loading="loading" data-action="load-four-charts" @click="loadDemoFour">
          刷新演示回测四图
        </MdButton>
      </div>
    </div>

    <p v-if="errorMsg" class="error-line" role="alert">{{ errorMsg }}</p>
    <p v-if="built" class="meta-line num">
      折线点数 {{ built.navPoints }} / 预算 {{ built.maxPoints }}（输入 {{ localFour?.n_observations ?? '—' }} 期）
      · 最深回撤 {{ ((localFour?.underwater?.max_drawdown ?? 0) * 100).toFixed(2) }}%
      · 动画 {{ built.animation ? '开' : '关' }}
    </p>

    <div v-if="built && themed" class="bf-grid">
      <div class="bf-cell" data-testid="four-nav">
        <AnalysisChart :option="themed.nav" :height="260" />
      </div>
      <div class="bf-cell" data-testid="four-underwater">
        <AnalysisChart :option="themed.underwater" :height="260" />
      </div>
      <div class="bf-cell" data-testid="four-monthly">
        <AnalysisChart :option="themed.heatmap" :height="290" />
      </div>
      <div class="bf-cell" data-testid="four-risk-return">
        <AnalysisChart :option="themed.riskReturn" :height="290" />
      </div>
    </div>
  </MdCard>
</template>

<style scoped>
.bf-panel { display: flex; flex-direction: column; gap: var(--space-3); margin-top: var(--space-4); }
.bf-head { display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: var(--space-3); }
.bf-actions { display: flex; gap: var(--space-2); flex-wrap: wrap; }
.bf-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3); }
.bf-cell { border: 1px solid var(--border-subtle); border-radius: var(--md-radius-m); padding: 6px; min-width: 0; overflow: hidden; }
.meta-line { font-size: 12px; color: var(--text-secondary); }
.muted { color: var(--text-muted); font-size: 12px; margin: 4px 0 0; }
.error-line { margin: 0; color: var(--md-error); font-size: 12px; }
@media (max-width: 1080px) { .bf-grid { grid-template-columns: minmax(0, 1fr); } }
</style>
