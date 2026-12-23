<script setup lang="ts">
/** 数据源三档降级状态表（第二轮 §12 ma_robo 断网降级教学化）：
 *  在线源（AKShare/东财/同花顺）→ 最近不可变快照 → DEMO 演示数据。
 *  展示每档可用性、是否命中、原因与时间戳（as_of 与 checked_at 分开），接口异常也不白屏。 */
import { computed, onMounted, ref } from 'vue'
import { api } from '../sse'
import MdButton from './MdButton.vue'
import MdCard from './MdCard.vue'

const NO_REAL_DB_TEXT = '无真实数据库/快照时仅 DEMO 可跑，真实回测不伪造'

const ticker = ref('600519')
const probeOnline = ref(false)
const loading = ref(false)
const errorMsg = ref('')
const report = ref<Record<string, any> | null>(null)

const FALLBACK_TIERS = [
  { tier_index: 1, tier: 'online', name: '在线行情源（AKShare / 东方财富 / 同花顺）', available: false, hit: false, reason: '状态接口尚未返回，已显示静态降级链说明', as_of: '', checked_at: '', sources: [] },
  { tier_index: 2, tier: 'snapshot', name: '最近不可变快照', available: false, hit: false, reason: '在线源全挂时降级到本地最近快照', as_of: '', checked_at: '', sources: [] },
  { tier_index: 3, tier: 'demo', name: 'DEMO 演示数据', available: true, hit: true, reason: '保底演示档（非真实行情）', as_of: '', checked_at: '', sources: [] },
]

const view = computed(() => {
  const r = report.value
  if (!r) {
    return {
      tiers: FALLBACK_TIERS, currentTierIndex: 3, currentTier: 'demo',
      currentTierName: '待检测（当前静态展示降级规则）', source: '未连接', isDegraded: false, isDemo: true,
      asOf: '—', checkedAt: '—', notice: '尚未获取实时降级探测结果；下方静态展示三档降级规则，不代表当前命中真实数据。',
      sources: [], freshnessText: '等待数据时效返回', noRealDbNotice: NO_REAL_DB_TEXT,
    }
  }
  const onlineTier = (r.tiers || []).find((t: any) => t.tier_index === 1)
  const f = r.daily_freshness || r.freshness || {}
  return {
    tiers: r.tiers || FALLBACK_TIERS,
    currentTierIndex: Number(r.current_tier_index ?? r.tier_index ?? 3),
    currentTier: r.current_tier || r.tier || 'demo',
    currentTierName: r.current_tier_name || r.tier_name || 'DEMO 演示数据',
    source: r.source || 'demo',
    isDegraded: Boolean(r.is_degraded),
    isDemo: Boolean(r.is_demo),
    asOf: r.as_of || '无',
    checkedAt: r.checked_at || '—',
    notice: r.degraded_notice || '',
    sources: onlineTier?.sources || [],
    freshnessText: `${f.freshness_label || '—'} · as_of=${f.as_of || r.as_of || '无'}`
      + `${f.age_days !== null && f.age_days !== undefined ? ` · 距检查日 ${f.age_days} 天` : ''}`
      + ` · 下次建议更新 ${f.next_due_date || '—'}`,
    noRealDbNotice: r.no_real_db_notice || NO_REAL_DB_TEXT,
  }
})

async function refreshStatus(): Promise<void> {
  loading.value = true
  errorMsg.value = ''
  try {
    report.value = await api.dataSourceDegradation(ticker.value.trim() || '600519', probeOnline.value)
  } catch (e: any) {
    errorMsg.value = `降级状态接口暂不可达（不白屏，保留降级规则说明）：${e?.message || e}`
  } finally {
    loading.value = false
  }
}

onMounted(refreshStatus)
</script>

<template>
  <MdCard variant="outlined" class="degradation-card" data-testid="data-source-degradation">
    <div class="dg-head">
      <div>
        <strong>数据源三档降级状态表</strong>
        <p class="muted">严格逐级：在线行情源（AKShare/东财/同花顺）→ 最近不可变快照 → DEMO 演示数据</p>
      </div>
      <div class="dg-controls">
        <label>标的 <input v-model="ticker" class="input" maxlength="12" /></label>
        <label class="checkbox-line">
          <input v-model="probeOnline" type="checkbox" /> 探测在线源（可能耗时数秒）
        </label>
        <MdButton variant="tonal" small :disabled="loading" data-action="refresh-degradation" @click="refreshStatus">
          {{ loading ? '检测中…' : '刷新降级状态' }}
        </MdButton>
      </div>
    </div>

    <p v-if="errorMsg" class="error-line" role="status">{{ errorMsg }}</p>

    <div class="tier-status-box" :class="{ 'is-degraded': view.isDegraded }" data-testid="degradation-current-tier">
      <div class="tier-title-line">
        <span class="tier-badge" :data-tier="view.currentTier">
          当前生效档：第 {{ view.currentTierIndex }} 档 · {{ view.currentTierName }}
        </span>
        <span class="tag">{{ view.isDegraded ? '降级运行（非在线实时）' : '在线源/未降级' }}</span>
        <span v-if="view.isDemo" class="tag tag-demo">DEMO 演示标识</span>
      </div>
      <div class="meta-line num">
        来源标识 source={{ view.source }} · 数据时点 as_of={{ view.asOf }}（数据自身时间戳，非检查墙钟时间）
      </div>
      <div class="notice-text">{{ view.notice }}</div>
    </div>

    <div class="table-wrap">
      <table>
        <thead>
          <tr><th>档位</th><th>数据源层级</th><th>当前可用</th><th>本次命中</th><th>数据 as_of</th><th>原因</th><th>检查时间</th></tr>
        </thead>
        <tbody>
          <tr v-for="t in view.tiers" :key="t.tier_index" :class="{ 'row-hit': t.hit }">
            <td class="num">第 {{ t.tier_index }} 档</td>
            <td>{{ t.name }}</td>
            <td>{{ t.available ? '可用' : '不可用' }}</td>
            <td><strong v-if="t.hit" class="hit-mark">命中</strong><span v-else>—</span></td>
            <td class="num">{{ t.as_of || '—' }}</td>
            <td class="reason-cell">{{ t.reason }}</td>
            <td class="num">{{ t.checked_at ? String(t.checked_at).slice(11, 19) : '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="view.sources.length" class="online-sub-box">
      <div class="sub-title">第 1 档内部三家在线源逐项状态（部分源可用时不越级降级）</div>
      <ul class="sub-list">
        <li v-for="s in view.sources" :key="s.id">
          <span class="sub-name">{{ s.name }}</span>
          <span :class="s.available ? 'ok-text' : 'bad-text'">{{ s.available ? '可用' : '不可用' }}</span>
          <span class="muted">· {{ s.reason }} · as_of={{ s.as_of || '—' }}</span>
        </li>
      </ul>
    </div>

    <div class="freshness-box">
      <strong>每日数据时效</strong>
      <div class="meta-line">{{ view.freshnessText }}</div>
    </div>

    <p class="no-db-declare">{{ NO_REAL_DB_TEXT }}。{{ view.noRealDbNotice }}</p>
  </MdCard>
</template>

<style scoped>
.degradation-card { display: flex; flex-direction: column; gap: var(--space-3); font-size: 12px; }
.dg-head { display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: var(--space-3); }
.dg-controls { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; }
.dg-controls label { display: flex; align-items: center; gap: 4px; }
.dg-controls .checkbox-line { font-size: 12px; }
.input {
  padding: 4px 8px; width: 92px; border-radius: var(--md-radius-s);
  border: 1px solid var(--md-outline); background: var(--md-surface-container-lowest); color: var(--text-primary);
}
.tier-status-box { padding: 10px 12px; border-radius: var(--md-radius-m); background: var(--md-surface-container-low); display: flex; flex-direction: column; gap: 6px; }
.tier-status-box.is-degraded { background: color-mix(in srgb, var(--md-primary) 10%, transparent); }
.tier-title-line { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
.tier-badge { font-weight: 700; font-size: 13px; }
.tag { padding: 2px 8px; border-radius: var(--md-radius-full); background: var(--md-surface-container-high); font-size: 11px; }
.tag-demo { background: color-mix(in srgb, var(--md-error) 15%, transparent); color: var(--md-error); font-weight: 600; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 12px; }
th, td { text-align: left; padding: 5px 8px; border-bottom: 1px solid var(--border-subtle); vertical-align: top; }
.row-hit { background: color-mix(in srgb, var(--md-secondary-container) 35%, transparent); }
.hit-mark { color: var(--md-primary); }
.reason-cell { max-width: 360px; line-height: 1.45; }
.online-sub-box { padding: 8px 10px; background: var(--md-surface-container-low); border-radius: var(--md-radius-s); }
.sub-title { font-weight: 600; margin-bottom: 4px; }
.sub-list { margin: 0; padding-left: 18px; line-height: 1.7; }
.sub-name { display: inline-block; min-width: 64px; font-weight: 600; }
.ok-text { color: var(--md-primary); font-weight: 600; margin-right: 4px; }
.bad-text { color: var(--md-error); font-weight: 600; margin-right: 4px; }
.freshness-box { display: flex; flex-direction: column; gap: 2px; }
.no-db-declare {
  margin: 0; padding: 8px 10px; border-radius: var(--md-radius-s); line-height: 1.6; font-weight: 600;
  background: color-mix(in srgb, var(--md-error) 10%, transparent); color: var(--md-error);
}
.meta-line { font-size: 12px; color: var(--text-secondary); }
.muted { color: var(--text-muted); font-size: 12px; margin: 4px 0 0; }
.error-line { margin: 0; color: var(--md-error); font-size: 12px; }
</style>
