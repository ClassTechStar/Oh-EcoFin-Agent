<script setup lang="ts">
/** 两策略推荐卡 + 金额/区间回测 + 本地教学模拟信号消息中心（第二轮 §13 / §2.12#1–4）。 */
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '../sse'
import { normalizeRiskLevel, normalizeSignalItems } from '../composables/useAdvisorOnboarding'
import MdButton from './MdButton.vue'
import MdCard from './MdCard.vue'

const props = withDefaults(defineProps<{ initialLevel?: string }>(), { initialLevel: 'R3' })

const RISK_LEVELS = ['R1', 'R2', 'R3', 'R4', 'R5']
const level = ref(normalizeRiskLevel(props.initialLevel))
const amount = ref(100000)
const startDate = ref('2025-01-02')
const endDate = ref('2026-12-18')
const loading = ref(false)
const signalLoading = ref(false)
const errorMsg = ref('')
const signalMsg = ref('')
const strategies = ref<any[]>([])
const paramsUsed = ref<Record<string, any> | null>(null)

const page = ref(1)
const pageSize = ref(6)
const unreadOnly = ref(false)
const totalPages = ref(0)
const totalSignals = ref(0)
const unreadCount = ref(0)
const signals = ref<ReturnType<typeof normalizeSignalItems>>([])

const canPrev = computed(() => page.value > 1)
const canNext = computed(() => page.value < totalPages.value)

watch(() => props.initialLevel, v => {
  const nv = normalizeRiskLevel(v)
  if (nv !== level.value) {
    level.value = nv
    loadRecommendations()
  }
})

function pct(v: any): string {
  const n = Number(v)
  return Number.isFinite(n) ? `${(n * 100).toFixed(2)}%` : '—'
}

function money(v: any): string {
  const n = Number(v)
  return Number.isFinite(n) ? n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '—'
}

async function loadRecommendations(): Promise<void> {
  loading.value = true
  errorMsg.value = ''
  try {
    const amt = Number(amount.value)
    if (!Number.isFinite(amt) || amt <= 0) throw new Error('回测金额必须为大于 0 的数字')
    const res = await api.strategyRecommend({
      risk_level: level.value, amount: amt,
      start_date: startDate.value, end_date: endDate.value, run_backtest: true,
    })
    strategies.value = Array.isArray(res.strategies) ? res.strategies : []
    paramsUsed.value = res.params_used || null
  } catch (e: any) {
    errorMsg.value = `策略推荐/回测失败：${e?.message || e}`
  } finally {
    loading.value = false
  }
}

async function loadSignals(): Promise<void> {
  try {
    const res = await api.strategySignals(page.value, pageSize.value, unreadOnly.value)
    signals.value = normalizeSignalItems(res.items || [])
    totalPages.value = Number(res.pages || 0)
    totalSignals.value = Number(res.total || 0)
    unreadCount.value = Number(res.unread_count || 0)
  } catch (e: any) {
    signalMsg.value = `消息中心加载失败：${e?.message || e}`
  }
}

async function generateSignals(): Promise<void> {
  signalLoading.value = true
  signalMsg.value = ''
  try {
    const res = await api.generateStrategySignals({
      risk_level: level.value, amount: Number(amount.value) || 100000,
      start_date: startDate.value, end_date: endDate.value,
    })
    signalMsg.value = `已生成本地教学模拟信号 ${res.count} 条（不发真实券商单）`
    page.value = 1
    await loadSignals()
  } catch (e: any) {
    signalMsg.value = `信号生成失败：${e?.message || e}`
  } finally {
    signalLoading.value = false
  }
}

async function markRead(signalId: string): Promise<void> {
  try {
    await api.markStrategySignalRead(signalId)
    await loadSignals()
  } catch (e: any) {
    signalMsg.value = `标记已读失败：${e?.message || e}`
  }
}

async function toggleUnread(): Promise<void> {
  page.value = 1
  await loadSignals()
}

async function prevPage(): Promise<void> {
  if (!canPrev.value) return
  page.value -= 1
  await loadSignals()
}

async function nextPage(): Promise<void> {
  if (!canNext.value) return
  page.value += 1
  await loadSignals()
}

function selectLevel(lv: string): void {
  level.value = lv
  loadRecommendations()
}

onMounted(() => {
  loadRecommendations()
  loadSignals()
})
</script>

<template>
  <MdCard variant="outlined" class="sr-card" data-testid="strategy-recommend-section">
    <div class="sr-head">
      <div>
        <strong>按风险等级推荐两条教学策略</strong>
        <p class="muted">每个等级固定两条对照策略，支持输入金额与起止区间做本地模拟回测</p>
      </div>
      <div class="level-tabs" role="group" aria-label="风险等级选择">
        <button v-for="lv in RISK_LEVELS" :key="lv" type="button" class="lv-btn"
                :class="{ active: level === lv }" :data-level="lv" @click="selectLevel(lv)">
          {{ lv }}
        </button>
      </div>
    </div>

    <div class="bt-form">
      <label>投入金额(元) <input v-model.number="amount" type="number" min="1" class="input num" /></label>
      <label>开始日期 <input v-model="startDate" type="date" class="input" /></label>
      <label>结束日期 <input v-model="endDate" type="date" class="input" /></label>
      <MdButton variant="tonal" small :disabled="loading" data-action="load-strategy-cards" @click="loadRecommendations">
        {{ loading ? '回测中…' : '按金额与区间回测两策略' }}
      </MdButton>
    </div>

    <p v-if="errorMsg" class="error-line" role="alert">{{ errorMsg }}</p>

    <div class="strategy-grid" data-testid="strategy-recommend-cards">
      <article v-for="card in strategies" :key="card.id" class="strategy-card">
        <div class="sc-top">
          <strong>{{ card.name }}</strong>
          <span class="sc-tag">{{ card.risk_level }} · {{ card.style }}</span>
        </div>
        <p class="sc-line"><b>匹配理由：</b>{{ card.match_reason }}</p>
        <p class="sc-line muted"><b>标的池：</b>{{ (card.symbols || []).join('、') }}
          （权益类参考占比 {{ pct(card.equity_like_ratio) }} / 上限 {{ pct(card.equity_cap_limit) }}）</p>
        <p class="sc-line muted"><b>参数：</b>{{ JSON.stringify(card.params) }}</p>

        <div v-if="card.backtest" class="metrics-grid num">
          <div><span>年化收益率</span><b>{{ pct(card.backtest.metrics.annual_return) }}</b></div>
          <div><span>年化波动率</span><b>{{ pct(card.backtest.metrics.volatility) }}</b></div>
          <div><span>最大回撤</span><b>{{ pct(card.backtest.metrics.max_drawdown) }}</b></div>
          <div><span>夏普比率</span><b>{{ Number(card.backtest.metrics.sharpe).toFixed(3) }}</b></div>
        </div>
        <p v-if="card.backtest" class="sc-line num">
          模拟期末金额 ¥{{ money(card.backtest.final_equity) }}（盈亏 ¥{{ money(card.backtest.pnl) }}）
          · {{ card.backtest.trading_days }} 个交易日 · 教学模拟回测
        </p>
        <p class="risk-notice">风险提示：{{ card.risk_notice }}</p>
      </article>
    </div>

    <section class="signal-center" data-testid="signal-center">
      <div class="sc-head-bar">
        <div>
          <strong>本地教学模拟信号消息中心</strong>
          <span class="muted">（共 {{ totalSignals }} 条 · 未读 {{ unreadCount }} 条 · 时间倒序）</span>
        </div>
        <div class="sc-actions">
          <label class="unread-label">
            <input v-model="unreadOnly" type="checkbox" @change="toggleUnread" /> 只看未读
          </label>
          <MdButton variant="outlined" small :disabled="signalLoading"
                    data-action="generate-signals" @click="generateSignals">
            生成教学模拟信号
          </MdButton>
        </div>
      </div>

      <p class="sim-banner">全部信号均为本地「教学模拟，非交易指令」，不经过 execution router、不发任何真实券商委托。</p>
      <p v-if="signalMsg" class="muted">{{ signalMsg }}</p>

      <ul class="signal-list" aria-label="历史信号列表">
        <li v-for="s in signals" :key="s.signal_id" class="signal-item" :class="{ unread: !s.is_read }">
          <div class="sig-line-1">
            <strong>{{ s.title }}</strong>
            <span class="read-chip" :data-read="String(s.is_read)">{{ s.badgeText }}</span>
          </div>
          <p class="sig-content">{{ s.content }}</p>
          <div class="sig-foot">
            <span class="muted">{{ s.created_at }} · {{ s.simulation_tag }}</span>
            <MdButton v-if="!s.is_read" variant="outlined" small data-action="mark-signal-read"
                      @click="markRead(s.signal_id)">标记已读</MdButton>
          </div>
        </li>
      </ul>

      <div class="pager">
        <MdButton variant="outlined" small :disabled="!canPrev" data-action="signals-prev" @click="prevPage">上一页</MdButton>
        <span class="num">第 {{ page }} / {{ Math.max(1, totalPages) }} 页</span>
        <MdButton variant="outlined" small :disabled="!canNext" data-action="signals-next" @click="nextPage">下一页</MdButton>
      </div>
    </section>
  </MdCard>
</template>

<style scoped>
.sr-card { display: flex; flex-direction: column; gap: var(--space-3); margin-top: var(--space-4); font-size: 12px; }
.sr-head { display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: var(--space-3); }
.level-tabs { display: flex; gap: 6px; }
.lv-btn {
  padding: 4px 12px; border-radius: var(--md-radius-full); border: 1px solid var(--md-outline);
  background: var(--md-surface-container-lowest); color: var(--text-primary); cursor: pointer; font-weight: 600;
}
.lv-btn.active { background: var(--md-primary); color: var(--md-on-primary, #fff); border-color: var(--md-primary); }
.bt-form { display: flex; flex-wrap: wrap; align-items: flex-end; gap: var(--space-3); }
.bt-form label { display: flex; flex-direction: column; gap: 4px; }
.input {
  padding: 5px 8px; border-radius: var(--md-radius-s); border: 1px solid var(--md-outline);
  background: var(--md-surface-container-lowest); color: var(--text-primary);
}
.strategy-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3); }
.strategy-card { border: 1px solid var(--border-subtle); border-radius: var(--md-radius-m); padding: 10px 12px; display: flex; flex-direction: column; gap: 6px; background: var(--md-surface-container-low); }
.sc-top { display: flex; justify-content: space-between; align-items: center; gap: var(--space-2); flex-wrap: wrap; font-size: 13px; }
.sc-tag { padding: 2px 8px; border-radius: var(--md-radius-full); background: var(--md-secondary-container); color: var(--md-on-secondary-container); font-size: 11px; font-weight: 600; }
.sc-line { margin: 0; line-height: 1.55; }
.metrics-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; margin: 4px 0; }
.metrics-grid div { display: flex; flex-direction: column; background: var(--md-surface-container-lowest); padding: 6px; border-radius: var(--md-radius-s); }
.metrics-grid span { color: var(--text-muted); font-size: 11px; }
.metrics-grid b { font-size: 13px; margin-top: 2px; }
.risk-notice { margin: 0; color: var(--md-error); line-height: 1.5; }
.signal-center { border-top: 1px solid var(--border-subtle); padding-top: var(--space-3); display: flex; flex-direction: column; gap: var(--space-2); }
.sc-head-bar { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: var(--space-2); }
.sc-actions { display: flex; align-items: center; gap: var(--space-3); }
.unread-label { display: flex; align-items: center; gap: 4px; font-size: 12px; }
.sim-banner { margin: 0; padding: 5px 10px; border-radius: var(--md-radius-s); background: color-mix(in srgb, var(--md-primary) 10%, transparent); font-weight: 600; }
.signal-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; max-height: 320px; overflow-y: auto; }
.signal-item { border: 1px solid var(--border-subtle); border-radius: var(--md-radius-s); padding: 8px 10px; display: flex; flex-direction: column; gap: 4px; }
.signal-item.unread { border-left: 3px solid var(--md-primary); }
.sig-line-1 { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.read-chip { font-size: 11px; padding: 1px 8px; border-radius: var(--md-radius-full); background: var(--md-surface-container-high); }
.signal-item.unread .read-chip { background: var(--md-primary); color: var(--md-on-primary, #fff); }
.sig-content { margin: 0; line-height: 1.55; color: var(--text-secondary); }
.sig-foot { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; }
.pager { display: flex; align-items: center; justify-content: center; gap: var(--space-3); }
.muted { color: var(--text-muted); font-size: 12px; margin: 2px 0 0; }
.error-line { margin: 0; color: var(--md-error); font-size: 12px; }
@media (max-width: 960px) { .strategy-grid { grid-template-columns: minmax(0, 1fr); } }
</style>
