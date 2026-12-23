<script setup lang="ts">
/** 投顾合规看板：纯意愿 + 容量护栏（边填边算） → 五档画像 → 组合建议 → 合规四项审查。 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { api } from '../sse'
import { useToast } from '../toast'
import MdCard from '../components/MdCard.vue'
import MdChip from '../components/MdChip.vue'
import MdButton from '../components/MdButton.vue'
import MdTextField from '../components/MdTextField.vue'
import MdEmptyState from '../components/MdEmptyState.vue'
import MdIcon from '../components/MdIcon.vue'
import GoalPlanner from '../components/GoalPlanner.vue'
import OptimizerDiagnostics from '../components/OptimizerDiagnostics.vue'
import StrategyRecommendCards from '../components/StrategyRecommendCards.vue'
import BacktestFourCharts from '../components/BacktestFourCharts.vue'
import AdvisorFiveSteps from '../components/AdvisorFiveSteps.vue'
import { ASSESSED_STORAGE_KEY, shouldAutoOpenRiskWizard } from '../composables/useAdvisorOnboarding'

const { show } = useToast()

const questions = ref<any[]>([])
const answers = ref<Record<string, string>>({})
const assessment = ref<any>(null)
const assessing = ref(false)
const wizardOpen = ref(false)
const wizardAutoOpen = ref(false)
const wizardBannerText = ref('')
const liveError = ref('')
const capForm = reactive<Record<string, string>>({
  emergency_months: '6', monthly_income: '', monthly_expense: '', planned_investment: ''
})
const capacityFieldsMeta = ref<any[]>([])
let liveSeq = 0
let liveTimer: ReturnType<typeof setTimeout> | undefined

const symbols = ref('600519,000001,601318,300750,510300')
const level = ref('R3')
const portfolio = ref<any>(null)
const loadingPortfolio = ref(false)
const portfolioReport = ref<any>(null)
const reportLoading = ref(false)

const statement = ref('')
const statementResult = ref<any>(null)
const checkingStatement = ref(false)

const RISK_LEVELS = ['R1', 'R2', 'R3', 'R4', 'R5']
const ALL_ANSWERED = computed(() =>
  questions.value.length > 0 && questions.value.every(q => !!answers.value[q.qid]))

const parsedSymbols = computed(() => {
  const list = symbols.value.split(/[,，\s]+/).map(s => s.trim()).filter(Boolean)
  return [...new Set(list)]
})
const symbolError = computed(() => {
  const list = parsedSymbols.value
  if (list.length < 3 || list.length > 10) return '需 3-10 只标的'
  if (list.some(s => !/^\d{6}$/.test(s))) return '标的须为 6 位代码'
  return ''
})

const frontierPath = computed(() => {
  const pts = portfolio.value?.frontier || []
  if (pts.length < 2) return ''
  const vols = pts.map((p: any) => Number(p.vol))
  const rets = pts.map((p: any) => Number(p.ret))
  const minV = Math.min(...vols), maxV = Math.max(...vols)
  const minR = Math.min(...rets), maxR = Math.max(...rets)
  const spanV = maxV - minV || 1
  const spanR = maxR - minR || 1
  return pts.map((p: any, i: number) => {
    const x = 4 + ((Number(p.vol) - minV) / spanV) * 92
    const y = 44 - ((Number(p.ret) - minR) / spanR) * 40
    return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')
})

function pct(v: any, digits = 2): string {
  const n = Number(v ?? 0)
  return `${n >= 0 ? '+' : ''}${(n * 100).toFixed(digits)}%`
}
function errText(e: any): string {
  return String(e?.message || e || '未知错误')
}
function complianceLabel(status?: string): string {
  return status === 'passed' ? '合规通过' : '需要关注'
}

function rangeText(range: any): string {
  if (!Array.isArray(range) || range.length < 2) return '—'
  return `${Math.round(Number(range[0]) * 100)}%–${Math.round(Number(range[1]) * 100)}%`
}

function capPayload(): Record<string, any> | { error: string } {
  const out: Record<string, number | undefined> = {}
  for (const key of ['emergency_months', 'monthly_income', 'monthly_expense', 'planned_investment']) {
    const raw = String(capForm[key] ?? '').trim()
    if (!raw) { out[key] = undefined; continue }
    if (!/^\d+(\.\d+)?$/.test(raw)) return { error: '容量输入须为非负数字' }
    const num = Number(raw)
    if (!Number.isFinite(num) || num > 1e12) return { error: '容量输入超出合理范围' }
    if (key === 'monthly_income' && num <= 0) return { error: '月收入须大于 0，零收入无法评估容量' }
    out[key] = num
  }
  return out
}

function willingnessPayload() {
  return questions.value.map(q => ({ qid: q.qid, choice: answers.value[q.qid] }))
}

async function runLiveAssess(seq: number) {
  if (!ALL_ANSWERED.value) return
  const cap = capPayload()
  if ('error' in cap) { liveError.value = String(cap.error); return }
  liveError.value = ''
  try {
    const r = await api.advisorAssess({
      willingness_answers: willingnessPayload(), ...cap, persist: false
    })
    if (seq === liveSeq) assessment.value = r
  } catch (e) {
    if (seq === liveSeq) liveError.value = errText(e)
  }
}

function onCapacityInput() {
  liveSeq += 1
  if (liveTimer) clearTimeout(liveTimer)
  const seq = liveSeq
  liveTimer = setTimeout(() => { void runLiveAssess(seq) }, 180)
}

function fillExampleCapacity() {
  capForm.emergency_months = '1'
  capForm.monthly_income = '10000'
  capForm.monthly_expense = '9500'
  capForm.planned_investment = '500'
  if (!ALL_ANSWERED.value) {
    for (const q of questions.value) {
      answers.value[q.qid] = q.options[q.options.length - 1]
    }
  }
  onCapacityInput()
}

function applySuggestedLevel() {
  if (!assessment.value) return
  level.value = assessment.value.recommended_level || assessment.value.level
  show(`已采用建议档位 ${level.value}（仅本地，未落库）`, 'success')
}

async function loadQuestions() {
  try {
    const r = await api.riskQuestions()
    questions.value = r.willingness_questions || r.questions || []
    capacityFieldsMeta.value = r.capacity_fields || []
    const saved = await api.advisorSavedProfile().catch(() => null)
    let localFlag: string | null = null
    try { localFlag = localStorage.getItem(ASSESSED_STORAGE_KEY) } catch { localFlag = null }
    const hasSaved = Boolean(saved?.saved || saved?.record)
    if (shouldAutoOpenRiskWizard(hasSaved, localFlag, Boolean(assessment.value))) {
      wizardOpen.value = true
      wizardAutoOpen.value = true
      wizardBannerText.value = '首次进入投顾页未检测到风险评估记录，已自动展开测评向导（适配“注册即测评”课堂流程）'
    } else {
      wizardOpen.value = true
    }
    const inputs = saved?.record?.assessment?.capacity_inputs
    if (inputs) {
      for (const key of Object.keys(capForm)) {
        if (inputs[key] !== null && inputs[key] !== undefined) capForm[key] = String(inputs[key])
      }
    }
  } catch (e) {
    show(`题库加载失败：${errText(e)}`, 'error')
  }
}

async function submitAssessment() {
  if (!ALL_ANSWERED.value) return
  const cap = capPayload()
  if ('error' in cap) { liveError.value = String(cap.error); return }
  assessing.value = true
  liveError.value = ''
  try {
    const r = await api.advisorAssess({
      willingness_answers: willingnessPayload(), ...cap, persist: true
    })
    assessment.value = r
    level.value = r.recommended_level || r.level
    wizardAutoOpen.value = false
    try { localStorage.setItem(ASSESSED_STORAGE_KEY, '1') } catch { /* 隐私模式下仅保留内存状态 */ }
    show(`已保存测评并采用 ${level.value}（容量 ${r.capacity_band}）`, 'success')
  } catch (e) {
    show(`测评保存失败：${errText(e)}`, 'error')
  } finally { assessing.value = false }
}

async function buildPortfolio(opts: Record<string, any> = {}) {
  if (symbolError.value) { show(symbolError.value, 'error'); return }
  loadingPortfolio.value = true
  try {
    portfolio.value = await api.advisorPortfolio({
      symbols: parsedSymbols.value, level: level.value, include_drift: true, ...opts
    })
    if (!portfolio.value.ok) {
      show(`组合建议：${portfolio.value.reason || '未通过前置条件'}`, 'error', 5000)
    }
  } catch (e) {
    show(`组合生成失败：${errText(e)}`, 'error')
  } finally { loadingPortfolio.value = false }
}

async function runOptimizer(opts: Record<string, any>) {
  await buildPortfolio(opts)
}

async function exportPortfolioReport(opts: Record<string, any>) {
  if (symbolError.value) { show(symbolError.value, 'error'); return }
  reportLoading.value = true
  try {
    portfolioReport.value = await api.advisorPortfolioReport({
      symbols: parsedSymbols.value, level: level.value, include_drift: true, ...opts,
    })
    if (portfolioReport.value?.portfolio_result) {
      portfolio.value = portfolioReport.value.portfolio_result  // 保证面板与所导出报告同源
    }
    show(`组合报告已生成（审计 ${portfolioReport.value.audit?.status}）`, 'success')
  } catch (e) {
    show(`组合报告生成失败：${errText(e)}`, 'error', 5000)
  } finally { reportLoading.value = false }
}

function openPortfolioPptx() {
  if (!portfolioReport.value?.report_id) return
  window.open(api.reportFileUrl(portfolioReport.value.report_id, 'pptx'), '_blank')
}

async function checkStatement() {
  if (!statement.value.trim()) return
  checkingStatement.value = true
  try {
    statementResult.value = await api.advisorStatement(statement.value)
    show(statementResult.value.status === 'passed' ? '表述审查通过' : '表述需要修改',
         statementResult.value.status === 'passed' ? 'success' : 'error', 4000)
  } catch (e) {
    show(`表述审查失败：${errText(e)}`, 'error')
  } finally { checkingStatement.value = false }
}

onMounted(loadQuestions)
onBeforeUnmount(() => { if (liveTimer) clearTimeout(liveTimer) })
</script>

<template>
  <div class="advisor">
    <div class="wizard-toolbar" data-testid="risk-wizard-toolbar">
      <MdButton variant="tonal" small icon="shield" data-action="toggle-risk-wizard" @click="wizardOpen = !wizardOpen">
        {{ wizardOpen ? '收起测评向导' : '展开测评向导（5 题风险评估）' }}
      </MdButton>
      <span v-if="wizardAutoOpen" class="wizard-auto-text" data-testid="risk-wizard-auto-banner">{{ wizardBannerText }}</span>
    </div>
    <div class="grid">
      <!-- 风险测评 -->
      <MdCard v-show="wizardOpen" variant="outlined" class="panel panel--wide" data-testid="risk-wizard-panel">
        <div class="panel__head">
          <div>
            <h3 class="panel__title">适当性测评与容量护栏</h3>
            <p class="panel__hint">5 道纯意愿题（不含应急资金）→ Beta 校准意愿带；容量 input 边填边算，未保存不落库</p>
          </div>
          <div class="controls">
            <MdButton variant="tonal" icon="info" @click="fillExampleCapacity">填入课堂示例</MdButton>
            <MdButton icon="shield" :loading="assessing" :disabled="!ALL_ANSWERED"
                      @click="submitAssessment">保存并采用档位</MdButton>
          </div>
        </div>

        <MdEmptyState v-if="!questions.length" icon="shield" title="题库加载中"
          description="若长时间无响应，请确认后端 /api/risk-questions 可用" />
        <div v-else class="quiz">
          <div v-for="(q, qi) in questions" :key="q.qid" class="quiz__item">
            <div class="quiz__q">
              <span class="quiz__index num">{{ qi + 1 }}</span>
              <span class="quiz__dim">{{ q.dimension }}</span>
              <span class="quiz__text">{{ q.question }}</span>
            </div>
            <div class="quiz__options">
              <MdChip v-for="opt in q.options" :key="opt"
                      :selected="answers[q.qid] === opt"
                      @click="answers[q.qid] = opt; onCapacityInput()">{{ opt }}</MdChip>
            </div>
          </div>
        </div>

        <div class="cap-section">
          <strong class="cap-title">财务容量输入（只算容量，不计意愿分）</strong>
          <p class="panel__hint">任一容量项未填则容量为 unknown（未评估、不封顶）；收入为 0 明确拒绝</p>
          <div class="cap-grid" @input="onCapacityInput">
            <MdTextField v-for="f in capacityFieldsMeta" :key="f.key" v-model="capForm[f.key]"
                         type="number" :label="f.label" :placeholder="`单位：${f.unit}`" />
          </div>
          <p v-if="liveError" class="live-error" role="alert">{{ liveError }}</p>
          <div class="controls">
            <MdButton variant="tonal" icon="check" :disabled="!assessment" @click="applySuggestedLevel">采用建议档位（不落库）</MdButton>
            <span class="live-note">当前组合采用等级：{{ level }} · 实时预览不覆盖已保存档案</span>
          </div>
        </div>
      </MdCard>

      <!-- 五档画像与容量护栏 -->
      <MdCard variant="filled" class="panel">
        <div class="panel__head">
          <h3 class="panel__title">风险画像与容量护栏</h3>
          <MdChip v-if="assessment" icon="check">{{ assessment.recommended_level || assessment.level }}</MdChip>
        </div>
        <MdEmptyState v-if="!assessment" icon="info" title="尚未测评"
          description="完成 5 道意愿题后，输入或修改右侧财务项即可实时重算（未保存不落库）" />
        <template v-else>
          <div class="profile">
            <div class="profile__level">
              <span class="profile__label">{{ assessment.recommended_profile?.label || assessment.profile.label }}</span>
              <span class="profile__score num">意愿 {{ assessment.willingness_score }} 分</span>
            </div>
            <div class="profile__rows">
              <div><span>你的档位</span><strong>{{ assessment.recommended_level || assessment.level }} · {{ assessment.recommended_profile?.label || assessment.profile.label }}</strong></div>
              <div><span>意愿带（校准）</span><strong>{{ assessment.willingness_band }}（切点 {{ assessment.calibration?.cutoffs?.conservative_upper }} / {{ assessment.calibration?.cutoffs?.balanced_upper }}）</strong></div>
              <div><span>容量档</span><strong>{{ assessment.capacity_band === 'unknown' ? '未评估（不封顶）' : `${assessment.capacity_band} · ${assessment.capacity_score} 分` }}</strong></div>
              <div><span>护栏改写</span><strong>{{ assessment.guardrail_applied ? '是，已被容量护栏改写' : '否，未触发改写' }}</strong></div>
              <div><span>改写理由</span><strong class="reason-text">{{ assessment.guardrail_reason }}</strong></div>
              <div><span>持久化状态</span><strong>{{ assessment.persisted ? '已显式保存' : '实时预览 · 未落库' }}</strong></div>
            </div>
            <div v-if="assessment.template" class="tpl-box">
              <p><strong>标的池</strong>：{{ assessment.template.pool_scope }}</p>
              <p><strong>单票上限</strong>：{{ Math.round(assessment.template.single_cap * 100) }}% ·
                <strong>股/债/现区间</strong>：{{ rangeText(assessment.template.asset_ranges?.equity) }} /
                {{ rangeText(assessment.template.asset_ranges?.bond) }} /
                {{ rangeText(assessment.template.asset_ranges?.cash) }}</p>
              <p><strong>允许优化器</strong>：{{ (assessment.template.allowed_optimizers || []).join(' / ') }}</p>
            </div>
            <p class="profile__note">{{ assessment.capacity_guidance }}</p>
          </div>
          <p class="profile__note">
            Beta 参考人群仅作分位校准工具，不代表真实投资者分布；R1 不配置股票；等级不是收益承诺。
          </p>
        </template>
      </MdCard>
    </div>

    <div class="grid grid--advice">
      <!-- 组合建议 -->
      <MdCard variant="outlined" class="panel">
        <div class="panel__head">
          <div>
            <h3 class="panel__title">组合建议</h3>
            <p class="panel__hint">Markowitz + Ledoit-Wolf；超权益上限自动配置国债兜底仓</p>
          </div>
          <MdButton icon="dashboard" :loading="loadingPortfolio" :disabled="!!symbolError"
                    @click="buildPortfolio">生成组合</MdButton>
        </div>

        <MdTextField v-model="symbols" icon="trading" label="候选标的池"
                     :error="symbolError"
                     supporting="3-10 只 6 位代码，逗号分隔；默认含国债 ETF 510300" />

        <div class="controls">
          <span class="controls__label">风险等级</span>
          <MdChip v-for="lvl in RISK_LEVELS" :key="lvl" :selected="level === lvl"
                  @click="level = lvl">{{ lvl }}</MdChip>
        </div>

        <MdEmptyState v-if="!portfolio" icon="dashboard" title="尚未生成组合"
          description="输入标的池与风险等级后生成建议；权重、有效前沿与合规审查结果会一并返回" />
        <template v-else>
          <div class="advice-head">
            <span :class="['status', portfolio.status === 'passed' ? 'status--ok' : 'status--warn']">
              {{ complianceLabel(portfolio.status) }}
            </span>
            <span v-if="portfolio.point" class="num advice-head__stat">
              预期收益 {{ pct(portfolio.point.ret) }} · 波动 {{ pct(portfolio.point.vol) }} ·
              夏普 {{ Number(portfolio.point.sharpe).toFixed(2) }}
            </span>
          </div>

          <svg v-if="frontierPath" class="frontier" viewBox="0 0 100 48" preserveAspectRatio="none"
               role="img" aria-label="有效前沿">
            <path :d="frontierPath" fill="none" stroke="var(--md-primary)" stroke-width="1.6" />
          </svg>

          <table class="data-table num">
            <thead><tr><th>标的</th><th>权重</th><th>配置</th></tr></thead>
            <tbody>
              <tr v-for="(w, sym) in portfolio.weights" :key="sym">
                <td>{{ sym }}</td>
                <td>{{ pct(w) }}</td>
                <td class="bar-cell">
                  <span class="bar"><span class="bar__fill" :style="{ width: `${Math.min(Number(w) * 100, 100)}%` }" /></span>
                </td>
              </tr>
            </tbody>
          </table>
          <p v-if="portfolio.defensive_sleeve?.length" class="foot-note">
            防御性仓位：{{ portfolio.defensive_sleeve.join('、') }}
          </p>
        </template>
      </MdCard>

      <!-- 合规审查 -->
      <MdCard variant="outlined" class="panel">
        <div class="panel__head">
          <div>
            <h3 class="panel__title">合规审查</h3>
            <p class="panel__hint">适当性 / 行业集中度 / 收益表述 / 免责声明</p>
          </div>
          <MdChip v-if="portfolio?.compliance_report"
                  :icon="portfolio.compliance_report.status === 'passed' ? 'check' : 'warning'"
                  :selected="portfolio.compliance_report.status === 'passed'">
            {{ complianceLabel(portfolio.compliance_report.status) }}
          </MdChip>
        </div>

        <div v-if="portfolio?.compliance_report" class="violations">
          <div v-if="!portfolio.compliance_report.violations.length" class="violations__empty">
            <MdIcon name="check" :size="15" /> 未发现合规问题
          </div>
          <div v-for="(v, i) in portfolio.compliance_report.violations" :key="i" class="violation">
            <span :class="['violation__level', v.severity === 'block' ? 'pct-up' : 'warn']">
              {{ v.severity }}
            </span>
            <span class="violation__rule num">{{ v.rule }}</span>
            <span class="violation__detail">{{ v.detail }}</span>
          </div>
        </div>
        <MdEmptyState v-else icon="info" title="先生成组合"
          description="生成组合后这里展示逐项合规检查；问题会标明规则、等级与原因" />

        <div class="statement">
          <MdTextField v-model="statement" multiline :rows="2" label="收益表述自查"
                       placeholder="粘贴宣传语/建议文案，如「本产品保证收益」"
                       supporting="确定性词表扫描：承诺收益/保本/无风险等表述直接拦截" />
          <MdButton variant="tonal" icon="shield" :loading="checkingStatement"
                    :disabled="!statement.trim()" @click="checkStatement">审查表述</MdButton>
          <div v-if="statementResult" class="statement__result">
            <span :class="['status', statementResult.status === 'passed' ? 'status--ok' : 'status--warn']">
              {{ complianceLabel(statementResult.status) }}
            </span>
            <span v-for="(v, i) in statementResult.violations" :key="i" class="statement__item">
              {{ v.detail }}
            </span>
          </div>
        </div>

        <p class="disclaimer">
          本页为教学演示：测评/组合/合规结果不构成投资建议；数据可能延迟或有误，请以交易所官方信息为准。
        </p>
      </MdCard>
    </div>

    <OptimizerDiagnostics :result="portfolio" :loading="loadingPortfolio"
                          :report="portfolioReport" :report-loading="reportLoading"
                          @run="runOptimizer" @export-report="exportPortfolioReport" />

    <GoalPlanner />

    <StrategyRecommendCards :initial-level="level" />

    <div v-if="portfolioReport?.report_id" class="pptx-export-bar" data-testid="advisor-pptx-export">
      <span>组合报告已生成（审计 {{ portfolioReport.audit?.status }}，含权重饼图与权重漂移数据）：</span>
      <MdButton variant="tonal" small icon="report" data-action="advisor-download-pptx"
                @click="openPortfolioPptx">下载 PPTX（带 SHA256 响应头）</MdButton>
    </div>

    <AdvisorFiveSteps />
    <BacktestFourCharts />
  </div>
</template>

<style scoped>
.pptx-export-bar {
  display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; margin-top: var(--space-4);
  padding: 10px 14px; border-radius: var(--md-radius-m); font-size: 12px;
  background: var(--md-surface-container-low); border: 1px solid var(--border-subtle);
}
.wizard-toolbar { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; margin-bottom: var(--space-3); }
.wizard-auto-text { font-size: 12px; color: var(--md-primary); font-weight: 600; }

.advisor {
  flex: 1; overflow-y: auto; overscroll-behavior: none;
  padding: var(--space-4);
  display: flex; flex-direction: column; gap: var(--space-4);
}
.grid { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 0.85fr); gap: var(--space-4); align-items: start; }
.grid--advice { grid-template-columns: minmax(0, 1.05fr) minmax(0, 0.95fr); }

.panel { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
.panel__head { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap; }
.panel__title { margin: 0; font-size: 16px; }
.panel__hint { margin: 4px 0 0; font-size: 12px; color: var(--text-muted); line-height: 1.5; }

.quiz { display: flex; flex-direction: column; gap: var(--space-3); }
.quiz__item { display: flex; flex-direction: column; gap: 6px; padding-bottom: var(--space-3); border-bottom: 1px solid var(--border-subtle); }
.quiz__item:last-child { border-bottom: 0; padding-bottom: 0; }
.quiz__q { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
.quiz__index { width: 20px; height: 20px; display: inline-grid; place-items: center; border-radius: 50%; background: var(--md-secondary-container); color: var(--md-on-secondary-container); font-size: 11px; font-weight: 700; }
.quiz__dim { font-size: 11px; color: var(--text-muted); }
.quiz__text { font-size: 13px; font-weight: 600; }
.quiz__options { display: flex; flex-wrap: wrap; gap: 6px; }
.cap-section { display: flex; flex-direction: column; gap: 8px; padding-top: var(--space-3); border-top: 1px solid var(--border-default); }
.cap-title { font-size: 13px; }
.cap-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.live-error { margin: 0; font-size: 12px; color: var(--md-error); }
.live-note { font-size: 11px; color: var(--text-muted); }
.reason-text { text-align: right; font-weight: 500 !important; line-height: 1.5; max-width: 68%; white-space: normal; }
.tpl-box { display: flex; flex-direction: column; gap: 4px; padding: 10px; border-radius: var(--md-radius-m); background: var(--md-surface-container); font-size: 11px; }
.tpl-box p { margin: 0; line-height: 1.55; color: var(--text-secondary); }

.profile { display: flex; flex-direction: column; gap: var(--space-3); }
.profile__level { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3); }
.profile__label { font-size: 24px; font-weight: 700; }
.profile__score { font-size: 14px; color: var(--text-secondary); }
.profile__rows { display: flex; flex-direction: column; gap: 6px; }
.profile__rows > div { display: flex; justify-content: space-between; gap: var(--space-3); font-size: 12px; padding: 5px 0; border-bottom: 1px solid var(--border-subtle); }
.profile__rows > div:last-child { border-bottom: 0; }
.profile__rows span { color: var(--text-muted); }
.profile__note { margin: 0; font-size: 11px; color: var(--text-muted); line-height: 1.6; }

.controls { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.controls__label { font-size: 12px; color: var(--text-muted); }

.advice-head { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; }
.advice-head__stat { font-size: 11px; color: var(--text-muted); }
.frontier { width: 100%; height: 64px; background: var(--md-surface-container); border-radius: var(--md-radius-m); padding: 4px; }

.data-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.data-table th { text-align: left; font-weight: 600; color: var(--text-muted); padding: 6px 8px; border-bottom: 1px solid var(--border-default); }
.data-table td { padding: 6px 8px; border-bottom: 1px solid var(--border-subtle); white-space: nowrap; }
.data-table tr:last-child td { border-bottom: 0; }
.bar-cell { width: 45%; }
.bar { display: block; height: 6px; border-radius: 999px; background: var(--md-surface-container-high); overflow: hidden; }
.bar__fill { display: block; height: 100%; background: var(--md-primary); border-radius: inherit; }

.status { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 11px; font-weight: 600; }
.status--ok { background: var(--down-bg); color: var(--down); }
.status--warn { background: color-mix(in srgb, var(--warn) 12%, transparent); color: var(--warn); }

.violations { display: flex; flex-direction: column; gap: 6px; }
.violations__empty { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--down); }
.violation { display: flex; align-items: baseline; gap: 8px; font-size: 12px; line-height: 1.5; }
.violation__level { font-size: 10px; font-weight: 700; text-transform: uppercase; }
.violation__level.warn { color: var(--warn); }
.violation__rule { font-size: 11px; color: var(--text-muted); min-width: 108px; }
.violation__detail { flex: 1; color: var(--text-secondary); }

.statement { display: flex; flex-direction: column; gap: var(--space-2); padding-top: var(--space-3); border-top: 1px solid var(--border-default); }
.statement__result { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 11px; color: var(--text-secondary); }
.statement__item { color: var(--warn); }
.disclaimer { margin: 0; font-size: 11px; color: var(--text-muted); line-height: 1.6; }
.foot-note { margin: 0; font-size: 11px; color: var(--text-muted); }

@media (max-width: 1080px) {
  .grid, .grid--advice { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 768px) {
  .advisor { padding: var(--space-3); }
}
</style>
