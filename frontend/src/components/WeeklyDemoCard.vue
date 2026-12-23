<script setup lang="ts">
/** 周度演示卡（第二轮 §12 FinGPT Forecaster 四输入契约本地化）：
 *  ticker + prediction_date + lookback_weeks(1–52) + include_fundamentals。
 *  顶部固定红字「教学演示，不构成预测」，输出倾向（非预测）与美股/A股制度差异说明。 */
import { onMounted, ref } from 'vue'
import { api } from '../sse'
import MdButton from './MdButton.vue'
import MdCard from './MdCard.vue'

const ticker = ref('600519')
const predictionDate = ref(new Date().toISOString().slice(0, 10))
const lookbackWeeks = ref(12)
const includeFundamentals = ref(false)
const loading = ref(false)
const errorMsg = ref('')
const result = ref<Record<string, any> | null>(null)

async function loadDemo(): Promise<void> {
  loading.value = true
  errorMsg.value = ''
  try {
    const w = Number(lookbackWeeks.value)
    if (!Number.isInteger(w) || w < 1 || w > 52) {
      throw new Error('回看周数必须为 1–52 的整数')
    }
    result.value = await api.weeklyDemo({
      ticker: ticker.value.trim(),
      prediction_date: predictionDate.value,
      lookback_weeks: w,
      include_fundamentals: Boolean(includeFundamentals.value),
      allow_online: false,
    })
  } catch (e: any) {
    errorMsg.value = `周度演示卡生成失败：${e?.message || e}`
  } finally {
    loading.value = false
  }
}

function pct(v: any): string {
  const n = Number(v)
  return Number.isFinite(n) ? `${(n * 100).toFixed(2)}%` : '—'
}

onMounted(loadDemo)
</script>

<template>
  <MdCard variant="outlined" class="weekly-demo-card" data-testid="weekly-demo-card">
    <div class="weekly-banner" role="alert" data-testid="weekly-demo-banner">教学演示，不构成预测</div>
    <div class="wd-head">
      <strong>周度演示卡（Forecaster 输入契约本地教学版）</strong>
      <span class="muted">零密钥本地规则计算 · 不使用 FinGPT 美股模型权重</span>
    </div>

    <div class="wd-form">
      <label>标的代码 <input v-model="ticker" class="input" maxlength="12" placeholder="600519" /></label>
      <label>预测参考日 <input v-model="predictionDate" type="date" class="input" /></label>
      <label>回看周数(1–52) <input v-model.number="lookbackWeeks" type="number" min="1" max="52" class="input num" /></label>
      <label class="checkbox-line">
        <input v-model="includeFundamentals" type="checkbox" /> 附基本面字段（演示口径）
      </label>
      <MdButton variant="tonal" small :disabled="loading" data-action="run-weekly-demo" @click="loadDemo">
        {{ loading ? '生成中…' : '生成周度演示卡' }}
      </MdButton>
    </div>

    <p v-if="errorMsg" class="error-line" role="alert">{{ errorMsg }}</p>

    <div v-if="result" class="wd-body">
      <div class="tendency-row">
        <span class="tendency-badge" :class="`tone-${result.analysis?.tendency_tone}`" data-testid="weekly-tendency">
          {{ result.analysis?.tendency }}
        </span>
        <span class="muted">倾向分数 {{ result.analysis?.tendency_score }} · 非未来收益预测</span>
      </div>
      <p class="summary-text">{{ result.analysis?.summary }}</p>
      <ul class="reason-list">
        <li v-for="(r, i) in result.analysis?.reasons || []" :key="i">{{ r }}</li>
      </ul>

      <div class="meta-strip num">
        来源：{{ result.source }}（{{ result.is_demo ? 'DEMO 演示数据' : '本地快照/缓存' }}）
        · 数据时点 as_of={{ result.as_of }}
        · {{ result.data_freshness?.freshness_label }}
      </div>

      <div class="table-wrap">
        <table>
          <thead><tr><th>周末交易日</th><th>周收盘</th><th>周涨跌幅</th></tr></thead>
          <tbody>
            <tr v-for="p in result.weekly_points || []" :key="p.week_end">
              <td>{{ p.week_end }}</td>
              <td class="num">{{ Number(p.close).toFixed(3) }}</td>
              <td class="num">{{ p.weekly_return === null ? '首周' : pct(p.weekly_return) }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="result.fundamentals?.included" class="fund-box">
        <strong>基本面附项（契约演示）</strong>
        <ul>
          <li v-for="(f, i) in result.fundamentals.items" :key="i">{{ f.name }}：{{ f.value }}</li>
        </ul>
        <p class="muted">{{ result.fundamentals.note }}</p>
      </div>

      <p class="diff-note">{{ result.market_difference_note }}</p>
    </div>
  </MdCard>
</template>

<style scoped>
.weekly-demo-card { display: flex; flex-direction: column; gap: var(--space-3); }
.weekly-banner {
  padding: 8px 12px; border-radius: var(--md-radius-m); text-align: center;
  font-weight: 700; font-size: 14px; letter-spacing: 1px;
  background: color-mix(in srgb, var(--md-error) 16%, transparent);
  color: var(--md-error); border: 1px solid var(--md-error);
}
.wd-head { display: flex; justify-content: space-between; flex-wrap: wrap; gap: var(--space-2); }
.wd-form { display: flex; flex-wrap: wrap; gap: var(--space-3); align-items: flex-end; font-size: 12px; }
.wd-form label { display: flex; flex-direction: column; gap: 4px; }
.wd-form .checkbox-line { flex-direction: row; align-items: center; gap: 6px; }
.input {
  padding: 5px 8px; border-radius: var(--md-radius-s); border: 1px solid var(--md-outline);
  background: var(--md-surface-container-lowest); color: var(--text-primary); min-width: 110px;
}
.wd-body { display: flex; flex-direction: column; gap: var(--space-2); font-size: 12px; }
.tendency-row { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; }
.tendency-badge { padding: 4px 12px; border-radius: var(--md-radius-full); font-weight: 700; }
.tone-positive { background: var(--md-secondary-container); color: var(--md-on-secondary-container); }
.tone-negative { background: color-mix(in srgb, var(--md-error) 15%, transparent); color: var(--md-error); }
.tone-neutral { background: var(--md-surface-container-high); color: var(--text-secondary); }
.summary-text { margin: 0; line-height: 1.6; }
.reason-list { margin: 0; padding-left: 18px; color: var(--text-secondary); line-height: 1.6; }
.meta-strip { font-size: 12px; color: var(--text-secondary); padding: 4px 0; }
.table-wrap { max-height: 200px; overflow: auto; border: 1px solid var(--border-subtle); border-radius: var(--md-radius-s); }
table { width: 100%; border-collapse: collapse; font-size: 12px; }
th, td { text-align: left; padding: 4px 8px; border-bottom: 1px solid var(--border-subtle); }
.diff-note {
  margin: 4px 0 0; padding: 8px 10px; border-radius: var(--md-radius-s); line-height: 1.6;
  background: var(--md-surface-container-low); color: var(--text-secondary);
}
.muted { color: var(--text-muted); font-size: 12px; margin: 2px 0 0; }
.error-line { margin: 0; color: var(--md-error); font-size: 12px; }
.fund-box { padding: 6px 10px; border-radius: var(--md-radius-s); background: var(--md-surface-container-low); }
</style>
