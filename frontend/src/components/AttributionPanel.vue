<script setup lang="ts">
/** T+N 决策归因：分类计数、归因/未归因状态与可回看的证据、改进教训。 */
import { computed, onMounted, ref } from 'vue'
import { api } from '../sse'
import MdButton from './MdButton.vue'
import MdCard from './MdCard.vue'
import MdChip from './MdChip.vue'
import MdIcon from './MdIcon.vue'

const stats = ref<any>(null)
const loading = ref(false)
const error = ref('')

const CATEGORIES = [
  { key: 'DATA_STALE', label: '数据滞后/缺失', icon: 'data' },
  { key: 'DEBATE_BIAS', label: '辩论立场偏差', icon: 'trend-up' },
  { key: 'FORMULA_MISFIT', label: '口径/模型不适配', icon: 'analysis' },
  { key: 'UNKNOWN', label: '证据不足/未知', icon: 'info' },
]
const CATEGORY_LABELS: Record<string, string> = Object.fromEntries(
  CATEGORIES.map(c => [c.key, c.label]))

const attributed = computed(() => Number(stats.value?.attributed ?? 0))
const unattributed = computed(() => Number(stats.value?.unattributed ?? 0))
const total = computed(() => {
  const explicit = stats.value?.total ?? stats.value?.count
  if (explicit !== null && explicit !== undefined && explicit !== '') return Number(explicit) || 0
  return attributed.value + unattributed.value
})
const accuracy = computed(() => {
  const value = stats.value?.accuracy
  if (value === null || value === undefined || value === '') return null
  const n = Number(value)
  if (!Number.isFinite(n)) return null
  return `${(n <= 1 ? n * 100 : n).toFixed(1)}%`
})
const items = computed<any[]>(() => {
  const candidates = [stats.value?.items, stats.value?.recent, stats.value?.attributions]
  const raw = candidates.find(list => Array.isArray(list) && list.length) || []
  return raw.slice(0, 6)
})
const hasAnyRecord = computed(() => total.value > 0 || items.value.length > 0)

function categoryCount(key: string): number {
  const value = stats.value?.by_category?.[key] ?? stats.value?.[key] ?? 0
  const n = Number(value)
  return Number.isFinite(n) ? n : 0
}
function categoryLabel(key: string): string {
  return CATEGORY_LABELS[key] || key || '未分类'
}
function isAttributed(item: any): boolean {
  return item?.attributed === true || item?.status === 'attributed'
}
function actualReturn(item: any): string {
  const raw = item?.actual_return ?? item?.decision_return ?? item?.settled
  if (raw === null || raw === undefined || raw === '') return '未结算'
  const n = Number(raw)
  if (!Number.isFinite(n)) return '未结算'
  return `${n >= 0 ? '+' : ''}${(n * 100).toFixed(2)}%`
}
function itemDate(item: any): string {
  return String(item?.data_as_of || item?.decision_data_as_of
    || item?.settled_day || item?.created_at || '').slice(0, 10)
}
function errText(e: any): string {
  return String(e?.message || e || '未知错误')
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    stats.value = await api.attributionStats()
  } catch (e: any) {
    error.value = errText(e)
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <MdCard variant="outlined" class="attribution">
    <div class="attribution__head">
      <div>
        <h3 class="attribution__title"><MdIcon name="history" :size="17" /> T+N 归因记忆</h3>
        <p class="attribution__hint">已结算决策按证据归因；证据不足或辩论记录不完整时保留为未归因，不编造原因。</p>
      </div>
      <MdButton variant="text" icon="refresh" small :loading="loading" @click="load">刷新</MdButton>
    </div>

    <div v-if="loading && !stats" class="attribution__loading">
      <div class="skeleton" style="height: 64px" />
      <div class="skeleton" style="height: 92px" />
    </div>

    <div v-else-if="error" class="attribution__state" role="alert">
      <MdIcon name="warning" :size="20" />
      <div>
        <strong>归因统计加载失败</strong>
        <p>{{ error }}</p>
      </div>
      <MdButton variant="outlined" small @click="load">重试</MdButton>
    </div>

    <template v-else-if="stats">
      <div v-if="!hasAnyRecord" class="attribution__empty">
        <MdIcon name="history" :size="28" />
        <strong>暂无归因记录</strong>
        <p>决策完成 T+N 结算后，这里会显示数据滞后、辩论偏差、公式口径等分类统计与改进教训。</p>
      </div>

      <template v-else>
        <div class="attribution__totals">
          <span>归因记录 <strong class="num">{{ total }}</strong></span>
          <span class="ok">有效归因 <strong class="num">{{ attributed }}</strong></span>
          <span class="warn">未归因 <strong class="num">{{ unattributed }}</strong></span>
          <span>准确率 <strong class="num">{{ accuracy || '暂不可用' }}</strong></span>
        </div>

        <div class="category-grid">
          <div v-for="c in CATEGORIES" :key="c.key" class="category">
            <span class="category__name"><MdIcon :name="c.icon" :size="14" />{{ c.label }}</span>
            <strong class="num">{{ categoryCount(c.key) }}</strong>
          </div>
        </div>

        <div v-if="items.length" class="records">
          <div v-for="(item, index) in items" :key="item.decision_id ?? item.id ?? index" class="record">
            <div class="record__head">
              <span class="record__symbol num">{{ item.symbol || '未知标的' }}</span>
              <MdChip v-if="isAttributed(item)" selected>{{ categoryLabel(item.category) }}</MdChip>
              <MdChip v-else icon="warning">未归因</MdChip>
              <span class="record__date num">{{ itemDate(item) || '日期未知' }}</span>
              <span :class="['record__return num', (Number(item.actual_return ?? item.decision_return ?? item.settled) || 0) >= 0 ? 'pct-up' : 'pct-down']">
                {{ actualReturn(item) }}
              </span>
            </div>

            <template v-if="isAttributed(item)">
              <p v-if="item.evidence || item.attribution_evidence" class="record__text">
                <span>证据</span>{{ item.evidence || item.attribution_evidence }}
              </p>
              <p v-if="item.lesson || item.attribution_lesson" class="record__lesson">
                <MdIcon name="spark" :size="13" />
                <span><b>教训</b> {{ item.lesson || item.attribution_lesson }}</span>
              </p>
            </template>
            <p v-else class="record__unattributed">
              {{ item.error || item.attribution_error || '证据不足或六段辩论记录不完整，尚未形成可靠归因。' }}
            </p>
          </div>
        </div>
        <p v-else class="attribution__empty-line">已有统计，但暂无可展示的证据与教训明细。</p>
      </template>
    </template>
  </MdCard>
</template>

<style scoped>
.attribution { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
.attribution__head { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap; }
.attribution__title { margin: 0; display: flex; align-items: center; gap: 6px; font-size: 15px; }
.attribution__hint { margin: 4px 0 0; font-size: 11.5px; color: var(--text-muted); line-height: 1.55; }
.attribution__loading { display: flex; flex-direction: column; gap: var(--space-2); }
.attribution__state {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  padding: 10px 12px; border-radius: var(--md-radius-m);
  background: color-mix(in srgb, var(--md-error) 8%, transparent);
  color: var(--md-error); font-size: 12px;
}
.attribution__state > div { flex: 1; min-width: 180px; }
.attribution__state p { margin: 2px 0 0; color: var(--text-muted); word-break: break-word; }
.attribution__empty {
  display: flex; flex-direction: column; align-items: center; gap: 5px;
  padding: var(--space-5) var(--space-3); text-align: center;
  color: var(--text-muted);
}
.attribution__empty strong { color: var(--text-secondary); font-size: 13px; }
.attribution__empty p { margin: 0; max-width: 520px; font-size: 11.5px; line-height: 1.6; }
.attribution__totals { display: flex; gap: 8px 16px; flex-wrap: wrap; font-size: 11.5px; color: var(--text-muted); }
.attribution__totals strong { margin-left: 4px; color: var(--text-primary); }
.attribution__totals .ok strong { color: var(--down); }
.attribution__totals .warn strong { color: var(--warn); }
.category-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.category {
  min-width: 0; padding: 8px 10px; border-radius: var(--md-radius-m);
  background: var(--md-surface-container-low);
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
}
.category__name { display: inline-flex; align-items: center; gap: 5px; font-size: 11.5px; color: var(--text-secondary); }
.category strong { font-size: 18px; color: var(--md-primary); }
.records { display: flex; flex-direction: column; gap: 8px; }
.record {
  min-width: 0; padding: 10px 12px;
  border: 1px solid var(--border-subtle); border-radius: var(--md-radius-m);
}
.record__head { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.record__symbol { font-size: 13px; font-weight: 700; }
.record__head :deep(.md-chip) { height: 24px; padding: 0 8px; font-size: 10.5px; }
.record__head :deep(.md-chip__label) { white-space: normal; }
.record__date { color: var(--text-muted); font-size: 10.5px; }
.record__return { margin-left: auto; font-size: 13px; font-weight: 700; }
.record__text { margin: 7px 0 0; font-size: 12px; line-height: 1.6; color: var(--text-secondary); overflow-wrap: anywhere; }
.record__text > span {
  margin-right: 6px; padding: 0 5px; border-radius: 4px;
  background: var(--md-surface-container); color: var(--text-muted); font-size: 10px;
}
.record__lesson {
  display: flex; align-items: flex-start; gap: 5px; margin: 7px 0 0;
  padding: 7px 9px; border-radius: var(--md-radius-s);
  background: var(--accent-50); color: var(--accent-dark);
  font-size: 12px; line-height: 1.55; overflow-wrap: anywhere;
}
:root[data-theme="dark"] .record__lesson { color: var(--accent-light); }
.record__lesson svg { flex: 0 0 auto; margin-top: 2px; }
.record__unattributed { margin: 6px 0 0; font-size: 11.5px; color: var(--text-muted); line-height: 1.55; overflow-wrap: anywhere; }
.attribution__empty-line { margin: 0; font-size: 11.5px; color: var(--text-muted); }

@media (max-width: 760px) {
  .category-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .record__return { margin-left: 0; }
}
@media (max-width: 380px) {
  .category-grid { grid-template-columns: minmax(0, 1fr); }
}
</style>
