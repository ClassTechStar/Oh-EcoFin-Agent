<script setup lang="ts">
/** 决策记忆视图：同标的历史研判 + T+N 结算 + 反思文本；
 *  + 结算日历（方案 §8）：格 = 交易日，标出 T+N 到期决策数，点格看清单；
 *    到期前一日由日历顶部横幅提醒（通知中心同构，不排行、不展示他人数据）。 */
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '../sse'
import MdCard from '../components/MdCard.vue'
import MdChip from '../components/MdChip.vue'
import MdTextField from '../components/MdTextField.vue'
import MdButton from '../components/MdButton.vue'
import MdEmptyState from '../components/MdEmptyState.vue'
import MdIcon from '../components/MdIcon.vue'
import MdSwitch from '../components/MdSwitch.vue'
import AttributionPanel from '../components/AttributionPanel.vue'

const symbol = ref('')
const submitted = ref('')
const decisions = ref<any[]>([])
const loading = ref(false)

// ---------- 结算日历（方案 §8） ----------
const viewMode = ref<'calendar' | 'list'>('calendar')
const cal = ref<any>(null)
const calLoading = ref(false)
const calYear = ref(0)
const calMonth = ref(0)
const selectedDate = ref('')
// 月度「复盘完成率」勋章：可选、默认关、不排行
const badgeEnabled = ref(localStorage.getItem('review_badge') === '1')

const WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日']

async function loadCalendar(year?: number, month?: number): Promise<void> {
  calLoading.value = true
  try {
    const data = await api.decisionsCalendar(year, month)
    cal.value = data
    calYear.value = data.year
    calMonth.value = data.month
    selectedDate.value = ''
  } catch { cal.value = null }
  finally { calLoading.value = false }
}

function shiftMonth(delta: number): void {
  let year = calYear.value
  let month = calMonth.value + delta
  if (month < 1) { month = 12; year -= 1 }
  if (month > 12) { month = 1; year += 1 }
  void loadCalendar(year, month)
}

/** 月历格：首日之前的空白按周一为首列补齐（Python weekday(): 周一=0）。 */
const calCells = computed<Array<{ blank: boolean; day?: any }>>(() => {
  const days: any[] = cal.value?.days || []
  if (!days.length) return []
  const lead = Number(days[0]?.weekday ?? 0)
  const cells: Array<{ blank: boolean; day?: any }> = []
  for (let i = 0; i < lead; i++) cells.push({ blank: true })
  for (const day of days) cells.push({ blank: false, day })
  return cells
})

const selectedCell = computed<any>(() =>
  (cal.value?.days || []).find((d: any) => d.date === selectedDate.value) || null)

function cellClass(day: any): string {
  const classes: string[] = []
  if (day.date === cal.value?.today) classes.push('cal-cell--today')
  if (day.due_count > 0) {
    classes.push('cal-cell--due')
    const pending = day.due.some((d: any) => !d.settled)
    if (pending) classes.push('cal-cell--pending')
    else classes.push(day.due.every((d: any) => (d.settled_return ?? 0) >= 0)
      ? 'cal-cell--up' : 'cal-cell--down')
  }
  if (day.date === selectedDate.value) classes.push('cal-cell--selected')
  return classes.join(' ')
}

function pickDay(day: any): void {
  if (!day.due_count) { selectedDate.value = ''; return }
  selectedDate.value = selectedDate.value === day.date ? '' : day.date
}

function toggleBadge(value: boolean): void {
  badgeEnabled.value = value
  localStorage.setItem('review_badge', value ? '1' : '0')
}

function summaryRate(): string {
  const rate = cal.value?.summary?.on_time_rate
  return typeof rate === 'number' ? `${(rate * 100).toFixed(0)}%` : '—'
}

async function load(sym: string) {
  if (!/^\d{6}$/.test(sym)) return
  loading.value = true
  submitted.value = sym
  try {
    const r = await api.decisions(sym)
    decisions.value = r.decisions || []
  } catch { decisions.value = [] }
  finally { loading.value = false }
}

function verdictChip(v: string) {
  if (v === 'bullish') return { label: '看多', cls: 'pct-up', icon: 'trend-up' }
  if (v === 'bearish') return { label: '看空', cls: 'pct-down', icon: 'trend-down' }
  return { label: v === 'watch' ? '观望' : '中性', cls: '', icon: 'info' }
}

function fmtReturn(v: any): string {
  if (typeof v !== 'number') return '未结算'
  return `${v >= 0 ? '+' : ''}${(v * 100).toFixed(2)}%`
}

watch(symbol, (v) => { if (/^\d{6}$/.test(v)) load(v) })

onMounted(() => { void loadCalendar() })
</script>

<template>
  <div class="decisions">
    <div class="view-switch" role="tablist" aria-label="决策视图">
      <button :class="{ active: viewMode === 'calendar' }" role="tab"
              :aria-selected="viewMode === 'calendar'" @click="viewMode = 'calendar'">结算日历</button>
      <button :class="{ active: viewMode === 'list' }" role="tab"
              :aria-selected="viewMode === 'list'" @click="viewMode = 'list'">按标的查询</button>
    </div>

    <!-- 结算日历（方案 §8） -->
    <template v-if="viewMode === 'calendar'">
      <!-- 到期前一日提醒（通知中心同构） -->
      <div v-if="cal?.reminders?.length" class="reminder" role="status">
        <MdIcon name="warning" :size="16" />
        <span>
          明日到期提醒：<strong>{{ cal.reminders.length }}</strong> 笔决策将于
          <span class="num">{{ cal.reminders[0].due_date }}</span> 到期结算：
          <span v-for="r in cal.reminders" :key="r.id" class="reminder__chip num">
            {{ r.symbol }}（T+{{ r.horizon_days }}）
          </span>
        </span>
      </div>

      <MdCard variant="filled" class="calendar-card">
        <div class="cal-head">
          <MdButton variant="text" small aria-label="上一月" @click="shiftMonth(-1)">‹ 上一月</MdButton>
          <strong class="cal-title num">{{ calYear }} 年 {{ calMonth }} 月</strong>
          <MdButton variant="text" small aria-label="下一月" @click="shiftMonth(1)">下一月 ›</MdButton>
          <span v-if="badgeEnabled && cal" class="badge-rate num">
            月度复盘完成率 {{ summaryRate() }}（到期后 3 日内查看）
          </span>
          <label class="badge-toggle">
            <MdSwitch :model-value="badgeEnabled" label="显示月度复盘完成率勋章"
                      @update:model-value="toggleBadge" />
            <span>完成率勋章</span>
          </label>
        </div>

        <div v-if="calLoading && !cal" class="skeleton" style="height: 260px" />
        <template v-else-if="cal">
          <div class="cal-grid cal-grid--head">
            <span v-for="w in WEEKDAYS" :key="w" class="cal-weekday">{{ w }}</span>
          </div>
          <div class="cal-grid">
            <template v-for="(cell, index) in calCells" :key="index">
              <span v-if="cell.blank" class="cal-cell cal-cell--blank" />
              <button v-else :class="['cal-cell', cellClass(cell.day)]"
                      :aria-label="`${cell.day.date}，到期 ${cell.day.due_count} 笔`"
                      @click="pickDay(cell.day)">
                <span class="cal-day num">{{ Number(cell.day.date.slice(8)) }}</span>
                <span v-if="!cell.day.is_trade_date" class="cal-rest">休</span>
                <span v-if="cell.day.due_count" class="cal-count num">{{ cell.day.due_count }}</span>
              </button>
            </template>
          </div>
          <div class="cal-legend">
            <span><i class="dot dot--pending" /> 到期未结算</span>
            <span><i class="dot dot--up" /> 已结算盈利</span>
            <span><i class="dot dot--down" /> 已结算亏损</span>
          </div>
        </template>
      </MdCard>

      <MdCard v-if="selectedCell" variant="outlined" class="due-list">
        <h3 class="due-list__title num">{{ selectedCell.date }} 到期（{{ selectedCell.due_count }} 笔）</h3>
        <div v-for="d in selectedCell.due" :key="d.id" class="due-row">
          <span class="due-symbol num">{{ d.symbol }}</span>
          <span :class="['due-verdict', verdictChip(d.verdict).cls]">
            <MdIcon :name="verdictChip(d.verdict).icon" :size="14" /> {{ verdictChip(d.verdict).label }}
          </span>
          <MdChip icon="dashboard">T+{{ d.horizon_days }}</MdChip>
          <span :class="['due-return num', d.settled ? ((d.settled_return ?? 0) >= 0 ? 'pct-up' : 'pct-down') : 'muted']">
            {{ d.settled ? fmtReturn(d.settled_return) : '待结算' }}
          </span>
          <span v-if="d.settled_at" class="muted num">结算 {{ d.settled_at.slice(0, 10) }}</span>
        </div>
      </MdCard>
      <MdEmptyState v-else-if="cal" icon="history" title="点有标记的日期查看到期清单"
                    description="日历格标出 T+N 到期决策数：到期未结算为「待办」，已结算按盈亏着色；到期前一日会在顶部提醒" />
    </template>

    <!-- 按标的查询（原有入口） -->
    <template v-else>
      <MdCard variant="filled" class="query">
        <div class="query__row">
          <div class="query__field">
            <MdTextField v-model="symbol" icon="history" label="标的代码"
                         placeholder="输入 6 位代码，如 600519"
                         supporting="查询该标的历史研判、T+N 结算结果与反思教训" @enter="load(symbol)" />
          </div>
          <MdButton icon="refresh" :disabled="!/^\d{6}$/.test(symbol)" @click="load(symbol)">查询</MdButton>
        </div>
      </MdCard>

      <AttributionPanel class="decisions__attribution" />

      <div v-if="loading" class="decisions__list">
        <div class="skeleton" style="height: 110px" />
        <div class="skeleton" style="height: 110px" />
      </div>

      <MdEmptyState v-else-if="!submitted" icon="history"
        title="查询一个标的开始复盘" description="每次多空研判都会落库：标的 / 结论 / 当时数据快照；T+N 个交易日后自动结算盈亏并生成 ≤80 字教训，注入后续分析" />

      <MdEmptyState v-else-if="!decisions.length" icon="info"
        :title="`${submitted} 暂无已结算的决策记录`" description="对该标的发起一次多空研判（辩论模式），5 个交易日后回来看结算与反思" />

      <div v-else class="decisions__list">
        <MdCard v-for="d in decisions" :key="d.id" variant="outlined" class="decision">
          <div class="decision__head">
            <span class="decision__symbol num">{{ d.symbol }}</span>
            <span :class="['decision__verdict', verdictChip(d.verdict).cls]">
              <MdIcon :name="verdictChip(d.verdict).icon" :size="15" /> {{ verdictChip(d.verdict).label }}
            </span>
            <span class="decision__date num">{{ (d.data_as_of || '').slice(0, 10) }}</span>
            <span :class="['decision__return num', (d.settled ?? 0) >= 0 ? 'pct-up' : 'pct-down']">
              {{ fmtReturn(d.settled) }}
            </span>
          </div>
          <p class="decision__thesis">{{ d.thesis_digest }}</p>
          <div v-if="d.reflection" class="decision__reflection">
            <MdIcon name="spark" :size="14" />
            <span>{{ d.reflection }}</span>
          </div>
          <div class="decision__foot num">
            <MdChip icon="dashboard">T+{{ d.horizon_days ?? 5 }} 交易日</MdChip>
            <span v-if="d.settled_at" class="decision__settled">结算日 {{ (d.settled_at || '').slice(0, 10) }}</span>
          </div>
        </MdCard>
      </div>
    </template>
  </div>
</template>

<style scoped>
.decisions { flex: 1; overflow-y: auto; overscroll-behavior: none; padding: var(--space-4); display: flex; flex-direction: column; gap: var(--space-4); }
.view-switch { display: inline-flex; gap: 4px; padding: 4px; border-radius: var(--md-radius-full); background: var(--md-surface-container); align-self: flex-start; }
.view-switch button {
  padding: 6px 14px; border-radius: var(--md-radius-full); background: transparent;
  color: var(--text-secondary); font-size: 13px; font-weight: 600;
  transition: background-color var(--motion-fade-in), color var(--motion-fade-in);
}
.view-switch button.active { background: var(--md-primary); color: var(--md-on-primary); }
.reminder {
  display: flex; align-items: flex-start; gap: 8px;
  padding: 10px 12px; border-radius: var(--md-radius-m);
  background: color-mix(in srgb, var(--md-tertiary) 16%, transparent);
  color: var(--text-primary); font-size: 13px; line-height: 1.6;
}
.reminder__chip {
  display: inline-block; margin-left: 6px; padding: 1px 8px;
  border-radius: var(--md-radius-full); background: var(--md-surface-container-lowest); font-size: 12px;
}
.calendar-card { display: flex; flex-direction: column; gap: var(--space-3); }
.cal-head { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
.cal-title { font-size: 16px; min-width: 110px; text-align: center; }
.badge-rate {
  margin-left: auto; padding: 2px 10px; border-radius: var(--md-radius-full);
  background: var(--accent-50); color: var(--accent-dark); font-size: 12px;
}
.badge-toggle { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text-muted); margin-left: auto; }
.badge-toggle :deep(.md-switch) { transform: scale(0.7); transform-origin: right center; }
.cal-grid { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 6px; }
.cal-weekday { text-align: center; font-size: 11px; color: var(--text-muted); font-weight: 600; padding: 2px 0; }
.cal-cell {
  position: relative; min-height: 54px; border-radius: var(--md-radius-m);
  border: 1px solid var(--border-subtle); background: var(--md-surface-container-lowest);
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px;
  color: var(--text-primary); font-size: 13px;
}
.cal-cell--blank { border: none; background: transparent; }
.cal-cell--today { border-color: var(--md-primary); border-width: 2px; }
.cal-cell--selected { box-shadow: 0 0 0 2px var(--md-primary); }
.cal-cell--pending { background: color-mix(in srgb, var(--md-tertiary) 22%, var(--md-surface-container-lowest)); }
.cal-cell--up { background: color-mix(in srgb, var(--down) 14%, var(--md-surface-container-lowest)); }
.cal-cell--down { background: color-mix(in srgb, var(--md-error) 12%, var(--md-surface-container-lowest)); }
.cal-day { font-weight: 600; }
.cal-rest { position: absolute; top: 3px; right: 5px; font-size: 9px; color: var(--text-muted); }
.cal-count {
  min-width: 18px; height: 18px; padding: 0 5px; border-radius: var(--md-radius-full);
  background: var(--md-primary); color: var(--md-on-primary); font-size: 11px; font-weight: 700;
  display: inline-grid; place-items: center;
}
.cal-legend { display: flex; gap: var(--space-4); font-size: 11px; color: var(--text-muted); flex-wrap: wrap; }
.dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 4px; vertical-align: -1px; }
.dot--pending { background: var(--md-tertiary); }
.dot--up { background: var(--down); }
.dot--down { background: var(--md-error); }
.due-list { display: flex; flex-direction: column; gap: var(--space-2); max-width: 720px; width: 100%; margin: 0 auto; }
.due-list__title { margin: 0 0 4px; font-size: 14px; }
.due-row { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; font-size: 13px; }
.due-symbol { font-weight: 700; }
.due-verdict { display: inline-flex; align-items: center; gap: 4px; font-weight: 600; }
.due-return { margin-left: auto; font-weight: 700; }
.query__row { display: flex; align-items: flex-end; gap: var(--space-3); }
.query__field { flex: 1; min-width: 0; }
.decisions__attribution { width: 100%; max-width: 900px; margin: 0 auto; }
.decisions__list {
  max-width: 720px; width: 100%; margin: 0 auto;
  display: flex; flex-direction: column; gap: var(--space-3);
}
.decision { display: flex; flex-direction: column; gap: var(--space-2); }
.decision__head { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; }
.decision__symbol { font-weight: 700; font-size: 16px; }
.decision__verdict { display: inline-flex; align-items: center; gap: 4px; font-weight: 600; font-size: 13px; }
.decision__date { color: var(--text-muted); font-size: 12px; }
.decision__return { margin-left: auto; font-weight: 700; font-size: 18px; }
.decision__thesis { margin: 0; font-size: 13px; color: var(--text-secondary); line-height: 1.6; }
.decision__reflection {
  display: flex; gap: 6px; align-items: flex-start;
  padding: 10px 12px;
  border-radius: var(--md-radius-m);
  background: var(--accent-50); color: var(--accent-dark);
  font-size: 13px; line-height: 1.6;
}
:root[data-theme="dark"] .decision__reflection { color: var(--accent-light); }
.decision__foot { display: flex; align-items: center; gap: var(--space-3); }
.decision__settled { color: var(--text-muted); font-size: 12px; }
.muted { color: var(--text-muted); font-size: 12px; }
.skeleton { border-radius: var(--md-radius-l); background: var(--md-surface-container); animation: pulse 1.4s ease-in-out infinite; }
@keyframes pulse { 0%, 100% { opacity: 0.55; } 50% { opacity: 0.9; } }
@media (max-width: 768px) {
  .decisions { padding: var(--space-3); }
  .query__row { flex-direction: column; align-items: stretch; }
  .cal-cell { min-height: 44px; }
}
</style>
