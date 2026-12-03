<script setup lang="ts">
/** T19 目标规划：目标/期限/现金流/风险假设 → 固定种子蒙特卡洛分位结果。 */
import { computed, reactive, ref } from 'vue'
import { api } from '../sse'
import MdButton from './MdButton.vue'
import MdCard from './MdCard.vue'
import MdChip from './MdChip.vue'
import MdEmptyState from './MdEmptyState.vue'
import MdIcon from './MdIcon.vue'
import MdTextField from './MdTextField.vue'

const form = reactive({
  goal_type: 'retirement',
  target_amount: '1000000',
  years: '10',
  initial_principal: '100000',
  periodic_contribution: '5000',
  contribution_frequency: 'monthly',
  risk_level: 'R3',
  seed: '42',
})
const GOALS = [
  { value: 'retirement', label: '养老' },
  { value: 'education', label: '教育' },
  { value: 'home_purchase', label: '购房' },
]
const FREQUENCIES = [
  { value: 'monthly', label: '每月投入' },
  { value: 'annual', label: '每年投入' },
]
const RISKS = [
  { value: 'R1', label: 'R1 保守' },
  { value: 'R2', label: 'R2 稳健' },
  { value: 'R3', label: 'R3 平衡' },
  { value: 'R4', label: 'R4 成长' },
  { value: 'R5', label: 'R5 进取' },
]

const result = ref<any>(null)
const loading = ref(false)
const error = ref('')
const validation = ref('')

const success = computed(() => {
  const n = Number(result.value?.success_probability)
  if (!Number.isFinite(n)) return null
  return Math.max(0, Math.min(1, n <= 1 ? n : n / 100))
})
const suggestions = computed<string[]>(() => {
  const list = result.value?.suggestions
  if (Array.isArray(list) && list.length) return list.map(String)
  const advice = String(result.value?.advice || '')
  return advice ? advice.split(/[；;]/).map(s => s.trim()).filter(Boolean) : []
})
const assumptions = computed(() => result.value?.assumptions || {})

function numberValue(text: string): number {
  return Number(String(text).trim())
}
function validate(): boolean {
  const target = numberValue(form.target_amount)
  const years = numberValue(form.years)
  const initial = numberValue(form.initial_principal)
  const periodic = numberValue(form.periodic_contribution)
  const seed = numberValue(form.seed)
  if (!Number.isFinite(target) || target <= 0) {
    validation.value = '目标金额须为大于 0 的有限数值'
  } else if (!Number.isInteger(years) || years < 1 || years > 1000) {
    validation.value = '规划年限须为 1-1000 的整数'
  } else if (!Number.isFinite(initial) || initial < 0) {
    validation.value = '初始本金须为不小于 0 的有限数值'
  } else if (!Number.isFinite(periodic) || periodic < 0) {
    validation.value = '每期投入须为不小于 0 的有限数值'
  } else if (!Number.isInteger(seed) || seed < 0 || seed > Number.MAX_SAFE_INTEGER) {
    validation.value = '随机种子须为非负整数'
  } else {
    validation.value = ''
  }
  return !validation.value
}

async function submit() {
  if (loading.value || !validate()) return
  loading.value = true
  error.value = ''
  try {
    result.value = await api.advisorGoal({
      goal_type: form.goal_type,
      target_amount: numberValue(form.target_amount),
      years: numberValue(form.years),
      initial_principal: numberValue(form.initial_principal),
      periodic_contribution: numberValue(form.periodic_contribution),
      contribution_frequency: form.contribution_frequency,
      risk_level: form.risk_level,
      seed: numberValue(form.seed),
    })
  } catch (e: any) {
    error.value = String(e?.message || e || '目标规划请求失败')
  } finally {
    loading.value = false
  }
}

function fullMoney(value: any): string {
  const n = Number(value)
  if (!Number.isFinite(n)) return '—'
  return `¥${n.toLocaleString('zh-CN', { maximumFractionDigits: 0 })}`
}
function compactMoney(value: any): string {
  const n = Number(value)
  if (!Number.isFinite(n)) return '—'
  const abs = Math.abs(n)
  if (abs >= 1e8) return `${(n / 1e8).toFixed(2)} 亿元`
  if (abs >= 1e4) return `${(n / 1e4).toFixed(1)} 万元`
  return fullMoney(n)
}
function percent(value: any, digits = 1): string {
  const n = Number(value)
  if (!Number.isFinite(n)) return '—'
  return `${(n * 100).toFixed(digits)}%`
}
function quantile(key: 'p10' | 'p50' | 'p90'): any {
  return result.value?.[key] ?? result.value?.percentiles?.[key]
}
</script>

<template>
  <MdCard variant="outlined" class="goal">
    <div class="goal__head">
      <div>
        <h3 class="goal__title"><MdIcon name="dashboard" :size="17" /> 目标规划</h3>
        <p class="goal__hint">养老 / 教育 / 购房现金流模拟；固定种子可复现，结果为教学假设下的期末资产分位。</p>
      </div>
      <MdChip icon="info">蒙特卡洛</MdChip>
    </div>

    <div class="goal__form">
      <div class="goal-field goal-field--wide">
        <span class="goal-field__label">目标类型</span>
        <div class="goal-field__chips">
          <MdChip v-for="g in GOALS" :key="g.value" :selected="form.goal_type === g.value"
                  @click="form.goal_type = g.value">{{ g.label }}</MdChip>
        </div>
      </div>

      <div class="goal-field">
        <span class="goal-field__label">目标金额（元）</span>
        <MdTextField v-model="form.target_amount" type="number" placeholder="如 1000000" />
      </div>
      <div class="goal-field">
        <span class="goal-field__label">规划年限（1-1000 年）</span>
        <MdTextField v-model="form.years" type="number" placeholder="如 10" />
      </div>
      <div class="goal-field">
        <span class="goal-field__label">初始本金（元）</span>
        <MdTextField v-model="form.initial_principal" type="number" placeholder="如 100000" />
      </div>
      <div class="goal-field">
        <span class="goal-field__label">每期投入（元）</span>
        <MdTextField v-model="form.periodic_contribution" type="number" placeholder="如 5000" />
      </div>

      <div class="goal-field">
        <span class="goal-field__label">投入频率</span>
        <div class="goal-field__chips">
          <MdChip v-for="f in FREQUENCIES" :key="f.value"
                  :selected="form.contribution_frequency === f.value"
                  @click="form.contribution_frequency = f.value">{{ f.label }}</MdChip>
        </div>
      </div>
      <div class="goal-field">
        <span class="goal-field__label">随机种子</span>
        <MdTextField v-model="form.seed" type="number" placeholder="42" />
      </div>

      <div class="goal-field goal-field--wide">
        <span class="goal-field__label">风险假设（收益与波动率档位，不是适当性结论）</span>
        <div class="goal-field__chips">
          <MdChip v-for="r in RISKS" :key="r.value" :selected="form.risk_level === r.value"
                  @click="form.risk_level = r.value">{{ r.label }}</MdChip>
        </div>
      </div>
    </div>

    <p v-if="validation" class="goal__error" role="alert"><MdIcon name="warning" :size="14" />{{ validation }}</p>
    <div class="goal__actions">
      <MdButton icon="analysis" :loading="loading" @click="submit">
        {{ loading ? '模拟计算中…' : '开始规划' }}
      </MdButton>
      <span class="goal__form-note">默认 1000 条路径；每月/每年期末投入</span>
    </div>

    <div v-if="error" class="goal__error goal__error--api" role="alert">
      <MdIcon name="warning" :size="16" />
      <span>规划失败：{{ error }}</span>
      <MdButton variant="text" small @click="submit">重试</MdButton>
    </div>

    <div v-if="loading && !result" class="goal__loading">
      <div class="skeleton" style="height: 92px" />
      <div class="skeleton" style="height: 120px" />
    </div>

    <MdEmptyState v-else-if="!result && !error" icon="dashboard" title="尚未运行目标模拟"
      description="填写目标金额、期限与定期投入后点击“开始规划”，这里展示达标概率、P10/P50/P90 期末资产与建议" />

    <div v-else-if="result" class="goal-result">
      <div class="goal-result__hero">
        <div>
          <span class="goal-result__eyebrow">{{ result.goal_label || '目标规划' }} · 达标概率</span>
          <strong class="goal-result__prob num">{{ success === null ? '—' : percent(success) }}</strong>
        </div>
        <p>{{ success === null ? '未返回达标概率，请查看下方分位资产与假设'
          : success < 0.5 ? '当前假设下达标概率偏低'
          : success < 0.8 ? '存在一定缺口风险，建议定期复盘'
          : '多数模拟情景可达标，仍需保留应急资金' }}</p>
      </div>

      <div class="goal-result__quantiles">
        <div v-for="q in (['p10', 'p50', 'p90'] as const)" :key="q" class="quantile">
          <span>{{ q.toUpperCase() }} 期末资产</span>
          <strong class="num" :title="fullMoney(quantile(q))">{{ compactMoney(quantile(q)) }}</strong>
          <small>{{ q === 'p10' ? '较悲观' : q === 'p50' ? '中位数' : '较乐观' }}</small>
        </div>
        <div class="quantile">
          <span>累计投入</span>
          <strong class="num" :title="fullMoney(result.total_contributed ?? result.total_contributions)">
            {{ compactMoney(result.total_contributed ?? result.total_contributions) }}
          </strong>
          <small>本金 + 每期现金流</small>
        </div>
      </div>

      <div class="goal-result__meta">
        <span>风险档 {{ assumptions.risk_level || form.risk_level }} · {{ assumptions.risk_label || '' }}</span>
        <span>年化收益假设 {{ percent(assumptions.expected_return) }}</span>
        <span>年化波动 {{ percent(assumptions.volatility) }}</span>
        <span>{{ assumptions.n_simulations || 1000 }} 次模拟</span>
        <span>种子 {{ assumptions.seed ?? form.seed }}</span>
      </div>

      <div v-if="suggestions.length" class="goal-result__advice">
        <strong>规划建议</strong>
        <ul>
          <li v-for="(s, i) in suggestions" :key="i">{{ s }}</li>
        </ul>
      </div>
      <p class="goal-result__disclaimer">
        {{ result.disclaimer || '教学模拟非收益承诺：结果基于简化假设与随机抽样，未计入税费、通胀、交易成本及突发支出，不构成投资建议或收益保证。' }}
      </p>
    </div>
  </MdCard>
</template>

<style scoped>
.goal { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
.goal__head { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap; }
.goal__title { margin: 0; display: flex; align-items: center; gap: 6px; font-size: 16px; }
.goal__hint { margin: 4px 0 0; font-size: 12px; color: var(--text-muted); line-height: 1.55; }
.goal__form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3); }
.goal-field { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.goal-field--wide { grid-column: 1 / -1; }
.goal-field__label { font-size: 11.5px; color: var(--text-secondary); }
.goal-field__chips { display: flex; gap: 6px; flex-wrap: wrap; }
.goal__actions { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; }
.goal__form-note { font-size: 11px; color: var(--text-muted); }
.goal__error {
  display: flex; align-items: flex-start; gap: 6px; margin: 0;
  color: var(--md-error); font-size: 12px; line-height: 1.5;
}
.goal__error svg { flex: 0 0 auto; margin-top: 2px; }
.goal__error--api {
  align-items: center; flex-wrap: wrap; padding: 8px 10px;
  border-radius: var(--md-radius-s); background: color-mix(in srgb, var(--md-error) 8%, transparent);
}
.goal__error--api span { flex: 1; min-width: 180px; overflow-wrap: anywhere; }
.goal__loading { display: flex; flex-direction: column; gap: var(--space-2); }
.goal-result { display: flex; flex-direction: column; gap: var(--space-3); padding-top: var(--space-3); border-top: 1px solid var(--border-subtle); }
.goal-result__hero {
  display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap;
  padding: 12px 14px; border-radius: var(--md-radius-m); background: var(--accent-50);
}
.goal-result__eyebrow { display: block; font-size: 11px; color: var(--text-muted); }
.goal-result__prob { font-size: 30px; font-weight: 800; color: var(--md-primary); line-height: 1.2; }
.goal-result__hero p { flex: 1; min-width: 180px; max-width: 420px; margin: 0; font-size: 12px; color: var(--text-secondary); line-height: 1.55; }
.goal-result__quantiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.quantile { min-width: 0; padding: 9px 10px; border-radius: var(--md-radius-m); background: var(--md-surface-container-low); display: flex; flex-direction: column; gap: 2px; }
.quantile span { font-size: 10.5px; color: var(--text-muted); }
.quantile strong { font-size: 16px; color: var(--text-primary); overflow-wrap: anywhere; }
.quantile small { font-size: 10px; color: var(--text-muted); }
.goal-result__meta { display: flex; gap: 5px 14px; flex-wrap: wrap; font-size: 10.5px; color: var(--text-muted); }
.goal-result__advice { padding: 10px 12px; border-radius: var(--md-radius-m); background: var(--md-surface-container-low); font-size: 12px; line-height: 1.6; }
.goal-result__advice > strong { color: var(--text-secondary); }
.goal-result__advice ul { margin: 5px 0 0; padding-left: 18px; color: var(--text-secondary); }
.goal-result__disclaimer { margin: 0; font-size: 11px; color: var(--text-muted); line-height: 1.6; }

@media (max-width: 860px) {
  .goal-result__quantiles { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 620px) {
  .goal__form { grid-template-columns: minmax(0, 1fr); }
  .goal-field--wide { grid-column: auto; }
}
@media (max-width: 380px) {
  .goal-result__quantiles { grid-template-columns: minmax(0, 1fr); }
}
</style>
