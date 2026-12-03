<script setup lang="ts">
/** 辩论质量指标：仅在后端返回 debate_metrics 时渲染，旧数据不占位。 */
import { computed } from 'vue'
import MdIcon from './MdIcon.vue'

const props = defineProps<{ metrics?: any }>()

function num(v: any): number | null {
  if (v === null || v === undefined || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

const hasData = computed(() => {
  const m = props.metrics
  if (!m || typeof m !== 'object' || Array.isArray(m)) return false
  return ['debate_score', 'initial_divergence', 'convergence_speed',
    'change_reason_ratio', 'confidence_penalty', 'needs_extra_round']
    .some(k => m[k] !== null && m[k] !== undefined)
})

const score = computed(() => num(props.metrics?.debate_score))
const penalty = computed(() => num(props.metrics?.confidence_penalty))
const needsExtra = computed(() => props.metrics?.needs_extra_round === true)
const insufficient = computed(() => needsExtra.value || (penalty.value ?? 0) >= 0.2)

function percent(v: any): string {
  const n = num(v)
  if (n === null) return '—'
  return `${(n * 100).toFixed(1)}%`
}
function scoreText(v: number): string {
  return `${Math.round(v <= 1 ? v * 100 : v)}`
}
</script>

<template>
  <section v-if="hasData" class="debate-metrics" aria-label="辩论质量指标">
    <div class="debate-metrics__head">
      <span class="debate-metrics__title"><MdIcon name="analysis" :size="15" /> 辩论质量</span>
      <strong v-if="score !== null" class="debate-metrics__score num">
        {{ scoreText(score) }}<small>/100</small>
      </strong>
      <span v-if="needsExtra" class="debate-metrics__badge">建议加轮</span>
    </div>

    <div class="debate-metrics__grid">
      <div><span>初始分歧</span><strong class="num">{{ percent(metrics.initial_divergence) }}</strong></div>
      <div><span>收敛速度</span><strong class="num">{{ percent(metrics.convergence_speed) }}</strong></div>
      <div><span>改判理由覆盖</span><strong class="num">{{ percent(metrics.change_reason_ratio) }}</strong></div>
      <div><span>置信度下调</span><strong class="num warn">{{ percent(metrics.confidence_penalty) }}</strong></div>
    </div>

    <p v-if="insufficient" class="debate-metrics__warning">
      <MdIcon name="warning" :size="14" />
      <span>
        <strong>未充分交锋，置信度下调。</strong>
        <template v-if="needsExtra">缺失后续轮次、改判理由或仍有较大分歧，建议增加一轮复核。</template>
        <template v-else>分歧收敛或改判解释不充分，结论需结合更多证据谨慎判断。</template>
      </span>
    </p>
  </section>
</template>

<style scoped>
.debate-metrics {
  min-width: 0; padding: 10px 12px;
  border: 1px solid var(--border-subtle); border-radius: var(--md-radius-m);
  background: var(--md-surface-container-low);
  display: flex; flex-direction: column; gap: 8px;
}
.debate-metrics__head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.debate-metrics__title {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: 12px; font-weight: 600; color: var(--text-secondary);
}
.debate-metrics__score { margin-left: auto; font-size: 18px; color: var(--md-primary); }
.debate-metrics__score small { font-size: 10px; color: var(--text-muted); }
.debate-metrics__badge {
  padding: 1px 8px; border-radius: var(--md-radius-full);
  background: color-mix(in srgb, var(--warn) 12%, transparent);
  color: var(--warn); font-size: 10.5px;
}
.debate-metrics__grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr));
  gap: 6px 12px;
}
.debate-metrics__grid > div {
  display: flex; flex-direction: column; min-width: 0;
  font-size: 10.5px; color: var(--text-muted);
}
.debate-metrics__grid strong { font-size: 12px; color: var(--text-secondary); font-weight: 600; }
.debate-metrics__grid strong.warn { color: var(--warn); }
.debate-metrics__warning {
  display: flex; align-items: flex-start; gap: 6px; margin: 0;
  padding-top: 7px; border-top: 1px dashed var(--border-subtle);
  color: var(--warn); font-size: 11.5px; line-height: 1.55;
}
.debate-metrics__warning svg { flex: 0 0 auto; margin-top: 2px; }
.debate-metrics__warning strong { font-weight: 700; }
</style>
