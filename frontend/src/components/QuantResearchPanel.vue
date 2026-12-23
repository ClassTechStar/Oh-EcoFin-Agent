<script setup lang="ts">
/** 量化研究面板（第二轮 §11 / §15）：IC 衰减曲线 + 数据健康红黄绿。
 *  - 纯 SVG 折线与文本插值表格（不使用 HTML 注入指令、无外部 CDN）；
 *  - 低端轻量开关：关动画、折点降采样到预算以内；
 *  - 数据健康红/黄/绿状态直接展示，红灯问题明细绝不折叠或静默吞掉。 */
import { computed, ref, watch } from 'vue'
import {
  buildIcChartModel, pointCoordinates, summarizeHealthReport,
} from '../composables/useQuantResearch'
import MdButton from './MdButton.vue'
import MdCard from './MdCard.vue'

const props = withDefaults(defineProps<{
  icResult?: Record<string, any> | null
  healthReport?: Record<string, any> | null
  maxPoints?: number
  lightBudget?: number
}>(), { icResult: null, healthReport: null, maxPoints: 60, lightBudget: 8 })

const DEMO_IC = {
  horizon_source: '内置演示曲线（可粘贴后端 ic_decay JSON 替换）',
  half_life: 4.0,
  horizons: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
  ic_values: [0.53, 0.38, 0.31, 0.27, 0.24, 0.22, 0.20, 0.18, 0.17, 0.16],
}

const DEMO_HEALTH_GREEN = {
  status: 'green', label: '绿', demo_source: '面板内置示例',
  summary: { total_symbols: 1, total_rows: 250, green: 1, yellow: 0, red: 0 },
  issues: [],
}

const DEMO_HEALTH_RED = {
  status: 'red', label: '红', demo_source: '面板内置坏数据示例',
  summary: { total_symbols: 1, total_rows: 221, green: 0, yellow: 0, red: 1 },
  issues: [
    { symbol: '600519', check: 'price_jump', label: '价格跳变', detail: '存在 65% 单日价格巨跳，超出 30% 红线阈值' },
    { symbol: '600519', check: 'suspension', label: '停牌疑似段', detail: '连续 15 日零成交量且收盘价不变' },
    { symbol: '600519', check: 'duplicate_date', label: '重复日期', detail: '存在 1 行重复交易日期' },
  ],
}

const localIc = ref<Record<string, any>>(props.icResult || DEMO_IC)
const localHealth = ref<Record<string, any>>(props.healthReport || DEMO_HEALTH_GREEN)
const lightMode = ref(false)
const icText = ref('')
const healthText = ref('')
const parseError = ref('')

watch(() => props.icResult, v => { if (v) localIc.value = v })
watch(() => props.healthReport, v => { if (v) localHealth.value = v })

const activeBudget = computed(() => lightMode.value
  ? Math.max(2, Math.min(props.maxPoints, props.lightBudget))
  : props.maxPoints)
const chartModel = computed(() => buildIcChartModel(localIc.value, {
  animation: !lightMode.value, maxPoints: activeBudget.value,
}))
const coords = computed(() => pointCoordinates(chartModel.value.points, 640, 220, 28))
const polyline = computed(() => coords.value.map(c => `${c.x},${c.y}`).join(' '))
const healthView = computed(() => summarizeHealthReport(localHealth.value))

function applyIcText(): void {
  parseError.value = ''
  try {
    const parsed = JSON.parse(icText.value)
    const model = buildIcChartModel(parsed, { maxPoints: props.maxPoints })
    if (!model.inputCount) throw new Error('JSON 中未找到有效 IC 数值（需 ic_values/horizons 或 ic_curve）')
    localIc.value = parsed
  } catch (e: any) {
    parseError.value = `IC JSON 解析失败：${e?.message || e}`
  }
}

function applyHealthText(): void {
  parseError.value = ''
  try {
    const parsed = JSON.parse(healthText.value)
    if (!parsed || typeof parsed !== 'object') throw new Error('健康报告须为 JSON 对象')
    localHealth.value = parsed
  } catch (e: any) {
    parseError.value = `健康 JSON 解析失败：${e?.message || e}`
  }
}
</script>

<template>
  <MdCard variant="outlined" class="quant-research-panel" data-testid="quant-research-panel">
    <div class="qr-head">
      <div>
        <strong>量化研究：IC 衰减曲线与数据健康</strong>
        <p class="muted">前瞻收益仅用于事后 IC 评估；坏数据红灯与问题明细如实展示，教学研究不构成投资建议。</p>
      </div>
      <div class="qr-actions">
        <MdButton :variant="lightMode ? 'outlined' : 'tonal'" small data-action="standard-mode"
                  @click="lightMode = false">标准显示</MdButton>
        <MdButton :variant="lightMode ? 'tonal' : 'outlined'" small data-action="light-mode"
                  @click="lightMode = true">低端轻量（关动画/降采样）</MdButton>
      </div>
    </div>

    <div class="qr-grid">
      <section class="ic-section">
        <div class="meta-line num">
          半衰期：{{ chartModel.halfLife !== null ? chartModel.halfLife.toFixed(2) : '未达半衰期/无数据' }}
          · 点数 {{ chartModel.count }} / 预算 {{ chartModel.maxPoints }}
          · 动画 {{ chartModel.option.animation ? '开' : '关' }}
        </div>
        <svg class="ic-svg" viewBox="0 0 640 220" role="img" aria-label="IC 衰减折线图">
          <line x1="28" y1="192" x2="612" y2="192" stroke="var(--md-outline)" stroke-width="1" />
          <line x1="28" y1="28" x2="28" y2="192" stroke="var(--md-outline)" stroke-width="1" />
          <polyline :points="polyline" fill="none" stroke="var(--md-primary)" stroke-width="2.5" />
          <circle v-for="(c, i) in coords" :key="i" :cx="c.x" :cy="c.y" r="3.5" fill="var(--md-primary)" />
        </svg>
        <div class="table-wrap">
          <table>
            <thead><tr><th>前瞻期</th><th>Rank IC</th></tr></thead>
            <tbody>
              <tr v-for="r in chartModel.tableRows" :key="r.horizon">
                <td class="num">{{ r.label }}</td><td class="num">{{ r.ic.toFixed(4) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="paste-box">
          <textarea v-model="icText" rows="2" placeholder='粘贴后端 ic_decay 结果 JSON（含 ic_values/horizons 或 ic_curve）' aria-label="IC 衰减 JSON 输入" />
          <MdButton variant="outlined" small @click="applyIcText">应用 IC 衰减 JSON</MdButton>
        </div>
      </section>

      <section class="health-section">
        <div class="health-badge" :class="healthView.badgeClass" :data-status="healthView.status">
          状态：{{ healthView.label }}（{{ healthView.status }}）
        </div>
        <div class="health-banner" :class="healthView.badgeClass" role="status">{{ healthView.bannerText }}</div>
        <div v-if="healthView.summary.total_symbols" class="meta-line num">
          标的 {{ healthView.summary.total_symbols }} 个 · 行数 {{ healthView.summary.total_rows ?? 0 }}
          · 绿 {{ healthView.summary.green ?? 0 }} / 黄 {{ healthView.summary.yellow ?? 0 }} / 红 {{ healthView.summary.red ?? 0 }}
        </div>
        <ul class="health-issues" aria-label="数据健康问题明细">
          <li v-for="(iss, i) in healthView.issues" :key="i">{{ iss }}</li>
        </ul>
        <div class="qr-actions">
          <MdButton variant="outlined" small data-action="demo-health-green"
                    @click="localHealth = DEMO_HEALTH_GREEN">干净示例（绿）</MdButton>
          <MdButton variant="outlined" small data-action="demo-health-red"
                    @click="localHealth = DEMO_HEALTH_RED">坏数据示例（红）</MdButton>
        </div>
        <div class="paste-box">
          <textarea v-model="healthText" rows="2" placeholder="粘贴 check_data_health 输出的 JSON 报告" aria-label="数据健康 JSON 输入" />
          <MdButton variant="outlined" small @click="applyHealthText">应用健康报告 JSON</MdButton>
        </div>
      </section>
    </div>
    <p v-if="parseError" class="parse-error" role="alert">{{ parseError }}</p>
  </MdCard>
</template>

<style scoped>
.quant-research-panel { display: flex; flex-direction: column; gap: var(--space-3); }
.qr-head { display: flex; justify-content: space-between; align-items: flex-start; gap: var(--space-3); flex-wrap: wrap; }
.qr-head p { margin: 4px 0 0; font-size: 12px; }
.qr-actions { display: flex; gap: var(--space-2); flex-wrap: wrap; }
.qr-grid { display: grid; grid-template-columns: 1.2fr 1fr; gap: var(--space-4); }
.ic-section, .health-section { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
.muted { color: var(--text-muted); font-size: 12px; }
.meta-line { font-size: 12px; color: var(--text-secondary); }
.ic-svg { width: 100%; max-width: 640px; height: 200px; background: var(--md-surface-container-low); border-radius: var(--md-radius-m); }
.table-wrap { max-height: 180px; overflow: auto; }
table { width: 100%; border-collapse: collapse; font-size: 12px; }
th, td { text-align: left; padding: 4px 8px; border-bottom: 1px solid var(--border-subtle); }
.health-badge {
  align-self: flex-start; padding: 3px 12px; border-radius: var(--md-radius-full);
  font-size: 13px; font-weight: 700;
}
.health-banner { padding: 8px 10px; border-radius: var(--md-radius-m); font-size: 12px; font-weight: 600; line-height: 1.5; }
.health-badge-green { background: var(--md-secondary-container); color: var(--md-on-secondary-container); }
.health-badge-green.health-banner, .health-banner.health-badge-green { background: color-mix(in srgb, var(--md-secondary-container) 55%, transparent); color: var(--md-on-secondary-container); }
.health-badge-yellow { background: color-mix(in srgb, var(--md-primary) 18%, transparent); color: var(--accent-dark); }
.health-badge-red { background: color-mix(in srgb, var(--md-error) 18%, transparent); color: var(--md-error); }
.health-banner.health-badge-red { border: 1px solid var(--md-error); }
.health-issues { margin: 0; padding-left: 18px; max-height: 170px; overflow: auto; font-size: 12px; color: var(--md-error); display: flex; flex-direction: column; gap: 4px; }
.paste-box { display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }
.paste-box textarea {
  width: 100%; box-sizing: border-box; padding: 6px 8px; font-size: 12px;
  border-radius: var(--md-radius-s); border: 1px solid var(--md-outline);
  background: var(--md-surface-container-lowest); color: var(--text-primary); resize: vertical;
}
.parse-error { margin: 0; font-size: 12px; color: var(--md-error); }
@media (max-width: 960px) { .qr-grid { grid-template-columns: 1fr; } }
</style>
