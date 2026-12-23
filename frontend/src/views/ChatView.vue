<script setup lang="ts">
/** 投研对话视图（业务逻辑与原 App.vue 完全一致，UI 层迁移到 MD3 组件体系）：
 *  - 模式选择 → MD3 Chip 行（assist chips）
 *  - 输入器 → MD3 48px 胶囊输入框 + 36px 行尾发送按钮（mochi TrailingButtonSize 公式）
 *  - 消息流 / 工具时间线 / 图表 / 报告 / ask_user 挂起 / 成本摘要（done 事件）
 */
import { ref, nextTick, onMounted, watch } from 'vue'
import { api, chatStream, normalizeSourcesPayload, resumeStream } from '../sse'
import MdButton from '../components/MdButton.vue'
import MdChip from '../components/MdChip.vue'
import MdTextField from '../components/MdTextField.vue'
import MdEmptyState from '../components/MdEmptyState.vue'
import MdIcon from '../components/MdIcon.vue'
import MdProgress from '../components/MdProgress.vue'
import MdSwitch from '../components/MdSwitch.vue'
import ToolTimeline from '../components/ToolTimeline.vue'
import ChartRenderer from '../components/ChartRenderer.vue'
import AskUserCard from '../components/AskUserCard.vue'
import ReportView from '../components/ReportView.vue'
import DebateMetrics from '../components/DebateMetrics.vue'
import DisclaimerFooter from '../components/DisclaimerFooter.vue'
import {
  CHAT_SESSION_KEY,
  activeOnEvent,
  applySourcesEvent,
  ensureSourcesOnDone,
  lastEventIdRef,
  messages,
  mode,
  running,
  sessionId,
  streamRef,
  type ChatMessage,
} from '../composables/useChatState'

const STATE_LABEL: Record<string, string> = {
  planning: '规划中',
  acting: '执行工具',
  observing: '读取结果',
  waiting_user: '等待选择',
  synthesizing: '整理答案',
  done: '已完成',
  failed: '已中止'
}

function stateLabel(state?: string): string {
  return state ? (STATE_LABEL[state] || state) : ''
}

const input = ref('')
const listEl = ref<HTMLElement | null>(null)
// 逐步确认（方案 §6.1，默认关）+ 成本预览（§6.2）
const stepMode = ref(false)
const stepSending = ref(false)
const costPreview = ref<any>(null)

async function loadCostPreview(): Promise<void> {
  try { costPreview.value = await api.costPreview(mode.value) } catch { /* 后端未启动时静默 */ }
}

async function answerStep(m: ChatMessage, action: 'continue' | 'stop'): Promise<void> {
  if (stepSending.value) return
  stepSending.value = true
  try {
    await api.chatStep(sessionId.value, action)
    m.stepPause = undefined
  } catch (e: any) {
    m.text += `\n\n⚠️ 逐步确认发送失败：${e?.message || e}`
  } finally {
    stepSending.value = false
  }
}

const MODES = [
  { value: 'auto', label: '自动路由', icon: 'spark' },
  { value: 'chat', label: '问答', icon: 'chat' },
  { value: 'debate', label: '多空辩论', icon: 'trend-up' },
  { value: 'advisor', label: '智能投顾', icon: 'dashboard' },
]

/** SessionStore 兜底（方案 §6.3）：页面刷新后按已存会话恢复历史，而不是直接新开会话。 */
function mapHistory(rows: any[]): ChatMessage[] {
  const out: ChatMessage[] = []
  for (const row of rows) {
    const content = String(row?.content || '')
    if (row?.role === 'user') {
      out.push({ role: 'user', text: content })
      continue
    }
    if (row?.role !== 'assistant') continue
    try {
      const parsed = JSON.parse(content)
      if (parsed && typeof parsed === 'object') {
        out.push({
          role: 'assistant',
          text: String(parsed.final_text ?? parsed.text ?? ''),
          report: parsed.final_report || parsed.report,
          debateMetrics: parsed.debate_metrics,
            meta: parsed.meta,
            sources: Array.isArray(parsed.evidence_ids)
              ? normalizeSourcesPayload(parsed) : undefined,
          })
        continue
      }
    } catch { /* 非 JSON 历史：按纯文本展示 */ }
    out.push({ role: 'assistant', text: content })
  }
  return out
}

async function restoreSession(): Promise<void> {
  const saved = sessionStorage.getItem(CHAT_SESSION_KEY) || ''
  if (saved) {
    try {
      const res = await api.messages(saved)
      const restored = mapHistory(res.messages || [])
      if (restored.length) {
        sessionId.value = saved
        messages.value = restored
        return
      }
    } catch { /* 会话已失效：走新建 */ }
  }
  try {
    const s = await api.createSession()
    sessionId.value = s.id
    sessionStorage.setItem(CHAT_SESSION_KEY, s.id)
  } catch { /* ignore */ }
}

onMounted(async () => {
  void loadCostPreview()
  if (sessionId.value) return       // 模块级 store 已有会话：切视图回来直接继续
  await restoreSession()
})

watch(mode, () => { void loadCostPreview() })

watch(messages, () => {
  nextTick(() => { listEl.value?.scrollTo({ top: listEl.value.scrollHeight, behavior: 'smooth' }) })
}, { deep: true })

function ensureStream(): ChatMessage {
  if (!streamRef.value) {
    streamRef.value = { role: 'assistant', text: '', thinking: '', tools: [], charts: [] }
    messages.value.push(streamRef.value)
  }
  return streamRef.value
}

function handleEvent(stream: ChatMessage, event: string, payload: any) {
  switch (event) {
    case 'thinking_delta':
      stream.thinking = (stream.thinking || '') + payload.text
      break
    case 'message_delta': {
      try {
        const parsed = JSON.parse(payload.text)
        if (parsed && parsed.type === 'report') {
          stream.report = parsed.report
          if (parsed.debate_metrics) stream.debateMetrics = parsed.debate_metrics
          break
        }
      } catch { /* 普通增量文本 */ }
      stream.text += payload.text
      break
    }
    case 'tool_call':
      if (payload.status === 'start') {
        stream.tools = [...(stream.tools || []), { ...payload, result_digest: '' }]
      } else {
        const arr = stream.tools || []
        const hit = arr.find(t => t.id === payload.id)
        if (hit) Object.assign(hit, payload)
        else stream.tools = [...arr, payload]
      }
      break
    case 'chart':
      stream.charts = [...(stream.charts || []), payload]
      if (payload.debate_metrics) stream.debateMetrics = payload.debate_metrics
      break
    case 'debate_metrics':
      stream.debateMetrics = payload.metrics || payload.debate_metrics || payload
      break
    case 'ask_user':
      stream.ask = { qid: payload.qid, question: payload.question, options: payload.options }
      break
    case 'run_state':
      stream.state = payload.state
      break
    case 'step_pause':
      stream.stepPause = payload
      stream.state = 'waiting_user'
      break
    case 'step_resume':
      stream.stepPause = undefined
      break
    case 'plan':
      // planning 阶段的 1-3 步计划：时间线顶部展示"智能体打算做什么"
      stream.plan = (payload.steps || []).map((s: any) => String(s))
      break
    case 'note':
      // 过程注记（如终局 self_critique）
      if (payload.kind === 'self_critique') stream.selfCritique = payload.text
      break
    case 'budget':
      stream.budget = payload
      break
    case 'sources':
      applySourcesEvent(stream, payload)
      break
    case 'done': {
      ensureSourcesOnDone(stream, payload)
      stream.state = payload.state
      stream.runId = payload.run_id
      const stop = payload.stop_reason && payload.stop_reason !== 'answer'
        ? ` · 停止 ${payload.stop_reason}` : ''
      const citations = payload.final_report?.citations?.length
        ?? payload.citations?.length ?? 0
      stream.meta = `本轮 ${payload.rounds} 轮 · 工具 ${payload.tool_stats?.calls ?? 0} 次 · 花费 ¥${payload.cost_breakdown?.total_cny ?? 0} · 引用 ${citations} 条${stop}`
      if (payload.stop_reason === 'context_budget') {
        stream.text += '\n\n（上下文预算已用尽，已按已有信息收尾。）'
      }
      const metrics = payload.debate_metrics || payload.report?.debate_metrics
        || payload.result?.debate_metrics
      if (metrics) stream.debateMetrics = metrics
      running.value = false
      streamRef.value = null
      break
    }
    case 'error':
      // M6：error 是过程告警，终态由 done 收口
      stream.text += `\n\n⚠️ ${payload.message}`
      break
    case 'ping':
      break
  }
}

async function recoverStream(stream: ChatMessage, getLastId: () => number,
                             onEvent: (event: string, payload: any) => void) {
  // 方案 §6.4：SSE 断流给出显式提示「连接中断，重连中」，而不是静默
  stream.text += '\n\n⚠️ 连接中断，重连中…'
  let attempts = 0
  while (running.value && sessionId.value && attempts < 3) {
    attempts++
    await resumeStream(sessionId.value, getLastId(), onEvent, 45)
    if (running.value) {
      await new Promise(resolve => setTimeout(resolve, 700 * attempts))
    }
  }
  if (running.value) {
    stream.text += '\n\n⚠️ 多次重连仍未收到终态事件，请刷新后重试。'
  }
}

async function send() {
  const text = input.value.trim()
  if (!text || running.value) return
  input.value = ''
  running.value = true
  streamRef.value = null
  lastEventIdRef.value = 0
  messages.value.push({ role: 'user', text })
  const stream = ensureStream()
  const onEvent = (event: string, payload: any) => {
    if (typeof payload?.id === 'number' && payload.id > lastEventIdRef.value) {
      lastEventIdRef.value = payload.id
    }
    handleEvent(stream, event, payload)
  }
  activeOnEvent.value = onEvent

  try {
    await chatStream(text, sessionId.value, mode.value, onEvent, undefined, stepMode.value)
    // POST 流结束但没有终态：尝试用 Last-Event-ID 重放/续传
    if (running.value) await recoverStream(stream, () => lastEventIdRef.value, onEvent)
  } catch (e: any) {
    stream.text += `\n\n⚠️ 连接中断: ${e?.message || e}`
    await recoverStream(stream, () => lastEventIdRef.value, onEvent)
  } finally {
    running.value = false
    streamRef.value = null
    activeOnEvent.value = null
  }
}

async function answerAsk(qid: string, choice: string) {
  const m = messages.value[messages.value.length - 1]
  if (m?.ask) m.ask = undefined
  try { await api.resume(sessionId.value, qid, choice) } catch (e) {
    console.warn('resume failed', e)
  }
}

// ---------- L1 反馈回流（done 后一枚 👍/👎，可选文字） ----------
const feedbackMsg = ref<ChatMessage | null>(null)
const feedbackComment = ref('')

async function submitFeedback(m: ChatMessage, rating: 'up' | 'down') {
  m.feedback = rating
  if (rating === 'up') {
    feedbackMsg.value = null
    try { await api.sendFeedback({ session_id: sessionId.value, run_id: m.runId, rating }) } catch { /* 静默 */ }
    return
  }
  // 👎 时展开文字反馈框（可跳过）
  feedbackMsg.value = m
}

async function sendFeedbackComment() {
  const m = feedbackMsg.value
  if (!m) return
  try {
    await api.sendFeedback({
      session_id: sessionId.value, run_id: m.runId, rating: 'down',
      comment: feedbackComment.value.trim() || undefined,
    })
  } catch { /* 静默 */ }
  feedbackMsg.value = null
  feedbackComment.value = ''
}

function skipFeedbackComment() {
  feedbackMsg.value = null
  feedbackComment.value = ''
}

// ---------- 语音输入（Web Speech API；不支持时按钮隐藏） ----------
const voiceSupported = typeof window !== 'undefined' &&
  !!((window as any).SpeechRecognition || (window as any).webkitSpeechRecognition)
const listening = ref(false)
let recognition: any = null

function toggleVoice() {
  if (listening.value) { recognition?.stop(); return }
  const Ctor = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
  if (!Ctor) return
  recognition = new Ctor()
  recognition.lang = 'zh-CN'
  recognition.interimResults = false
  recognition.continuous = false
  recognition.onresult = (ev: any) => {
    const said = Array.from(ev.results).map((r: any) => r[0].transcript).join(' ')
    input.value = (input.value ? input.value + ' ' : '') + said.trim()
  }
  recognition.onend = () => { listening.value = false }
  recognition.onerror = () => { listening.value = false }
  listening.value = true
  recognition.start()
}
</script>

<template>
  <div class="chat">
    <div ref="listEl" class="chat__list">
      <MdEmptyState v-if="!messages.length" icon="spark" title="开始你的第一次投研对话"
        description="试试：600519 值得买吗（触发多空辩论）· 帮我做风险测评（ask_user 挂起）· 000001 双均线回测">
        <MdChip v-for="hint in ['600519 值得买吗', '帮我做风险测评', '000001 双均线回测']" :key="hint"
                icon="trend-up" @click="input = hint; send()">{{ hint }}</MdChip>
      </MdEmptyState>

      <template v-for="(m, i) in messages" :key="i">
        <!-- 用户消息（MD3：primaryContainer 气泡） -->
        <div v-if="m.role === 'user'" class="msg msg--user">
          <div class="bubble-user">{{ m.text }}</div>
        </div>

        <div v-else class="msg msg--assistant">
          <div v-if="m.state" class="run-state">
            <MdIcon name="spark" :size="13" />
            <span>{{ stateLabel(m.state) }}</span>
            <span v-if="m.budget?.action === 'compressed'" class="muted">· 上下文已压缩</span>
            <span v-else-if="m.budget?.action === 'tool_budget'" class="muted">· 工具结果预算</span>
          </div>
          <!-- plan 事件：智能体的 1-3 步执行计划（自主性可视化） -->
          <div v-if="m.plan?.length" class="plan-card md-card--outlined">
            <div class="plan-card__head"><MdIcon name="trend-up" :size="14" /> 执行计划</div>
            <ol class="plan-card__steps">
              <li v-for="(step, si) in m.plan" :key="si">{{ step }}</li>
            </ol>
          </div>
          <details v-if="m.thinking" class="thinking md-card--outlined" :open="true">
            <summary><MdIcon name="spark" :size="14" /> 思考过程（{{ m.thinking.length }} 字）</summary>
            <div class="raw">{{ m.thinking }}</div>
          </details>

          <ToolTimeline v-if="m.tools?.length" :tools="m.tools" />
          <!-- 逐步确认暂停卡（方案 §6.1）：本轮工具调用 + 来源摘要 + 成本累计 -->
          <div v-if="m.stepPause" class="step-card md-card--outlined">
            <div class="step-card__head">
              <MdIcon name="info" :size="14" />
              <strong>第 {{ m.stepPause.round }} / {{ m.stepPause.max_rounds }} 轮完成</strong>
              <span class="muted num">
                工具 {{ m.stepPause.tool_calls }} 次 · 累计 ¥{{ Number(m.stepPause.cost_cny).toFixed(2) }}
              </span>
            </div>
            <div class="step-card__tools">
              <span v-for="(t, ti) in m.stepPause.tools" :key="ti"
                    :class="['step-tool', { 'step-tool--bad': !t.ok }]">
                {{ t.name }}<em v-if="t.digest" class="num"> · {{ t.digest }}</em><em v-if="t.note"> · {{ t.note }}</em>
              </span>
            </div>
            <div class="step-card__actions">
              <MdButton variant="filled" hard small :disabled="stepSending"
                        @click="answerStep(m, 'continue')">继续</MdButton>
              <MdButton variant="outlined" small :disabled="stepSending"
                        @click="answerStep(m, 'stop')">停止并出阶段小结</MdButton>
            </div>
          </div>
          <AskUserCard v-if="m.ask" :ask="m.ask" @choose="answerAsk" />
          <ChartRenderer v-for="c in m.charts" :key="c.id" :chart="c" />
          <ReportView v-if="m.report" :report="m.report" :debate-metrics="m.debateMetrics" />
          <DebateMetrics v-else :metrics="m.debateMetrics" />
          <div v-if="m.text" class="bubble-assistant md-card--outlined">{{ m.text }}</div>
          <!-- 来源清单（第二轮 §9.3）：sources 事件在 done 前到达，折叠展示，与报告 [n] 点验并存 -->
          <details v-if="m.sources" class="chat-sources md-card--outlined" data-testid="chat-sources">
            <summary class="chat-sources__summary">
              <MdIcon name="info" :size="13" />
              <span class="chat-sources__title">{{ m.sources.title || '来源（本次用到的证据清单）' }}</span>
              <span class="muted num">（{{ m.sources.count }}）</span>
            </summary>
            <ul v-if="m.sources.sources.length" class="chat-sources__list">
              <li v-for="s in m.sources.sources" :key="s.id" class="chat-sources__item">
                <span class="chat-sources__n num">[{{ s.n }}]</span>
                <span class="chat-sources__label">{{ s.label }}</span>
                <span v-if="s.tool" class="chat-sources__tool muted">{{ s.tool }}</span>
                <span class="chat-sources__id muted num">{{ s.id }}</span>
              </li>
            </ul>
            <p v-else class="chat-sources__empty muted">{{ m.sources.empty_note }}</p>
            <div v-if="m.sources.citation_numbers.length" class="chat-sources__cites muted num">
              报告引用编号：
              <span v-for="n in m.sources.citation_numbers" :key="n" class="chat-sources__cite">[{{ n }}]</span>
              （点击上方报告内 [n] 可核验）
            </div>
          </details>
          <details v-if="m.selfCritique" class="critique md-card--outlined">
            <summary><MdIcon name="spark" :size="13" /> 过程反思（self_critique）</summary>
            <div class="raw">{{ m.selfCritique }}</div>
          </details>
          <div v-if="m.meta" class="msg-meta num">{{ m.meta }}</div>
          <!-- L1 反馈回流：done 后一枚 👍/👎 -->
          <div v-if="m.meta && !running" class="feedback-row">
            <template v-if="!m.feedback">
              <button class="feedback-btn" aria-label="有帮助" @click="submitFeedback(m, 'up')">👍</button>
              <button class="feedback-btn" aria-label="没帮助" @click="submitFeedback(m, 'down')">👎</button>
            </template>
            <span v-else class="feedback-done muted">{{ m.feedback === 'up' ? '已反馈：有帮助' : '已反馈：没帮助' }}</span>
          </div>
          <div v-if="feedbackMsg === m" class="feedback-comment md-card--outlined">
            <MdTextField v-model="feedbackComment" multiline :rows="2"
                         placeholder="哪里没帮到？（可选，直接跳过也可以）" />
            <div class="feedback-comment__actions">
              <MdButton variant="tonal" small @click="sendFeedbackComment">提交反馈</MdButton>
              <MdButton variant="text" small @click="skipFeedbackComment">跳过</MdButton>
            </div>
          </div>
        </div>
      </template>

      <div v-if="running && !streamRef?.text" class="msg skeleton" style="height: 64px; width: 70%" />
    </div>

    <footer class="composer-zone">
      <div class="mode-row" role="tablist" aria-label="对话模式">
        <MdChip v-for="m in MODES" :key="m.value" :icon="m.icon" :selected="mode === m.value"
                @click="mode = m.value">{{ m.label }}</MdChip>
        <!-- 逐步确认开关（默认关）+ 成本预览（方案 §6.1 / §6.2） -->
        <div class="mode-row__extra">
          <label class="step-mode">
            <MdSwitch v-model="stepMode" label="逐步确认模式" :disabled="running" />
            <span>逐步确认</span>
          </label>
          <span v-if="costPreview"
                :class="['cost-preview', { 'cost-preview--deep': costPreview.deep_mode }]">
            预计 {{ costPreview.estimated_rounds }} 轮 · ≈¥{{ Number(costPreview.estimated_cny).toFixed(2) }}
            <em v-if="costPreview.deep_mode">深度模式</em>
            <span class="num">
              · 今日 ¥{{ (costPreview.today_cents / 100).toFixed(2) }}/¥{{ (costPreview.cap_cents / 100).toFixed(2) }}
            </span>
          </span>
        </div>
      </div>

      <div class="composer md-card--elevated">
        <div class="composer__field">
          <MdTextField v-model="input" multiline :rows="2" :disabled="running"
                       placeholder="输入问题，如：600519 值得买吗？/ 帮我做风险测评 / 000001 双均线回测"
                       @enter="send" />
        </div>
        <!-- 语音输入（Web Speech API，Chromium 三端可用；不支持时隐藏） -->
        <button v-if="voiceSupported" class="voice-btn" :class="{ 'voice-btn--listening': listening }"
                :disabled="running" :aria-label="listening ? '停止语音' : '语音输入'"
                @click="toggleVoice">
          <MdIcon name="mic" :size="20" />
        </button>
        <button class="send-btn" :class="{ 'send-btn--running': running }"
                :disabled="running || !input.trim()" aria-label="发送" @click="send">
          <MdProgress v-if="running" type="ring" :size="20" />
          <MdIcon v-else name="send" :size="22" />
        </button>
      </div>
      <DisclaimerFooter />
    </footer>
  </div>
</template>

<style scoped>
.chat { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.chat__list {
  flex: 1; overflow-y: auto; overscroll-behavior: none;
  max-width: 920px; width: 100%; margin: 0 auto;
  padding: var(--space-4);
  display: flex; flex-direction: column; gap: var(--space-3);
}
.msg { max-width: 92%; }
.msg--user { align-self: flex-end; }
.bubble-user {
  padding: 10px 16px;
  background: var(--md-primary-container); color: var(--md-on-primary-container);
  border-radius: var(--md-radius-l) var(--md-radius-l) var(--md-radius-s) var(--md-radius-l);
  white-space: pre-wrap; word-break: break-word; line-height: 1.6;
}
.msg--assistant { align-self: stretch; display: flex; flex-direction: column; gap: var(--space-2); }
.bubble-assistant { padding: 12px 16px; white-space: pre-wrap; word-break: break-word; line-height: 1.7; }
.msg-meta { font-size: var(--type-label); color: var(--text-muted); }
.run-state {
  display: flex; align-items: center; gap: 5px;
  font-size: 11px; color: var(--text-muted);
}
.run-state .muted { color: var(--text-muted); }

.thinking { border-radius: var(--md-radius-m); overflow: hidden; }
.thinking summary {
  cursor: pointer; padding: 8px 12px; font-size: 13px; color: var(--text-secondary);
  display: flex; align-items: center; gap: 6px; list-style: none;
}
.thinking summary::-webkit-details-marker { display: none; }
.thinking summary:hover { background: var(--bg-hover); }
.thinking .raw {
  padding: 8px 12px; font-size: 12px; color: var(--text-muted);
  white-space: pre-wrap; max-height: 200px; overflow: auto;
  border-top: 1px dashed var(--border-subtle);
  font-family: var(--font-mono);
}

/* plan 事件：执行计划卡（时间线顶部，1-3 步） */
.plan-card { border-radius: var(--md-radius-m); padding: 8px 12px; }
.plan-card__head {
  display: flex; align-items: center; gap: 6px;
  font-size: 13px; color: var(--text-secondary); margin-bottom: 4px;
}
.plan-card__steps {
  margin: 0; padding-left: 20px; font-size: 13px; color: var(--text-muted);
  display: flex; flex-direction: column; gap: 2px;
}
.critique { border-radius: var(--md-radius-m); overflow: hidden; }
.critique summary {
  cursor: pointer; padding: 6px 12px; font-size: 12px; color: var(--text-muted);
  display: flex; align-items: center; gap: 6px; list-style: none;
}
.critique summary::-webkit-details-marker { display: none; }
.critique .raw {
  padding: 6px 12px; font-size: 12px; color: var(--text-muted);
  white-space: pre-wrap; border-top: 1px dashed var(--border-subtle);
}

/* L1 反馈回流 + 语音输入 */
.feedback-row { display: flex; gap: 6px; align-items: center; margin-top: 2px; }
.feedback-btn {
  width: 30px; height: 30px; border-radius: var(--md-radius-full);
  display: grid; place-items: center; font-size: 14px;
  color: var(--text-muted); transition: background-color var(--motion-fade-in);
}
.feedback-btn:hover { background: var(--bg-hover); }
.feedback-done { font-size: 12px; }
.feedback-comment { margin-top: 6px; padding: 10px 12px; border-radius: var(--md-radius-m); }
.feedback-comment__actions { display: flex; gap: 8px; margin-top: 6px; }
.voice-btn {
  width: 44px; height: 44px; flex: 0 0 44px;
  display: grid; place-items: center;
  border-radius: var(--md-radius-full);
  background: var(--md-surface-variant, var(--bg-hover));
  color: var(--text-secondary);
  transition: background-color var(--motion-fade-in), color var(--motion-fade-in);
}
.voice-btn:hover:not(:disabled) { background: var(--bg-hover); }
.voice-btn--listening {
  color: var(--md-primary);
  animation: voice-pulse 1.2s ease-in-out infinite;
}
@keyframes voice-pulse {
  0%, 100% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--md-primary) 35%, transparent); }
  50% { box-shadow: 0 0 0 8px transparent; }
}
@media (prefers-reduced-motion: reduce) {
  .voice-btn--listening { animation: none; }
}

.composer-zone { flex: 0 0 auto; padding: var(--space-2) var(--space-4) var(--space-1); }
.mode-row {
  display: flex; gap: var(--space-2); max-width: 920px; margin: 0 auto var(--space-2);
  flex-wrap: wrap; align-items: center;
}
.mode-row__extra {
  display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap;
  margin-left: auto;
}
.step-mode { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text-secondary); }
.step-mode :deep(.md-switch) { transform: scale(0.7); transform-origin: right center; }
.cost-preview { font-size: 12px; color: var(--text-muted); }
.cost-preview em {
  font-style: normal; font-weight: 700; color: var(--md-error);
  margin-left: 4px; padding: 0 6px; border-radius: var(--md-radius-full);
  background: color-mix(in srgb, var(--md-error) 12%, transparent);
}
.cost-preview--deep { color: var(--text-secondary); }

/* 逐步确认暂停卡 */
.step-card {
  display: flex; flex-direction: column; gap: var(--space-2);
  padding: var(--space-2) var(--space-3); border-radius: var(--md-radius-m);
  border-left: 3px solid var(--md-primary);
}
.step-card__head { display: flex; align-items: center; gap: 6px; font-size: 13px; }
.step-card__head .muted { color: var(--text-muted); font-size: 12px; margin-left: auto; }
.step-card__tools { display: flex; flex-wrap: wrap; gap: 6px; }
.step-tool {
  padding: 2px 8px; border-radius: var(--md-radius-full);
  background: var(--md-surface-container); color: var(--text-secondary); font-size: 11px;
}
.step-tool--bad { color: var(--md-error); }
.step-tool em { font-style: normal; color: var(--text-muted); }
.step-card__actions { display: flex; gap: var(--space-2); flex-wrap: wrap; }
.chat-sources {
  padding: var(--space-2) var(--space-3); border-radius: var(--md-radius-m);
  font-size: 12px; color: var(--text-primary);
}
.chat-sources__summary {
  display: flex; align-items: center; gap: 6px; cursor: pointer;
  color: var(--text-secondary); font-weight: 600; user-select: none;
}
.chat-sources__list {
  margin: 6px 0 2px; padding: 0; list-style: none;
  display: flex; flex-direction: column; gap: 4px;
}
.chat-sources__item {
  display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap;
  padding: 4px 6px; border-radius: var(--md-radius-s);
  background: var(--md-surface-container);
}
.chat-sources__n { color: var(--accent-dark); font-weight: 700; }
.chat-sources__label { color: var(--text-primary); font-weight: 500; }
.chat-sources__tool { font-size: 11px; }
.chat-sources__id { font-family: var(--font-mono); font-size: 11px; word-break: break-all; }
.chat-sources__empty { margin: 6px 0 0; font-size: 12px; }
.chat-sources__cites { margin-top: 6px; display: flex; flex-wrap: wrap; gap: 4px; align-items: center; }
.chat-sources__cite {
  padding: 0 5px; border-radius: var(--md-radius-full);
  background: var(--accent-50); color: var(--accent-dark); font-weight: 600;
}
.composer {
  max-width: 920px; margin: 0 auto;
  display: flex; align-items: flex-end; gap: var(--space-2);
  padding: var(--space-2); border-radius: var(--md-radius-xl);
}
.composer__field { flex: 1; min-width: 0; }
.composer__field :deep(.md-field__box--area) { background: transparent; }
.composer__field :deep(.md-field__area) { padding-right: 0; }
.send-btn {
  width: 48px; height: 48px; flex: 0 0 auto;
  display: grid; place-items: center;
  border-radius: var(--md-radius-full);
  background: var(--md-primary); color: var(--md-on-primary);
  transition: transform var(--motion-press-down), opacity var(--motion-fade-in),
              background-color var(--motion-fade-in);
}
.send-btn:hover:not(:disabled) { box-shadow: var(--md-elev-1); }
.send-btn:active:not(:disabled) { transform: scale(1.03); }
.send-btn:disabled { background: var(--md-disabled-container); color: var(--md-disabled-content); }

@media (max-width: 768px) {
  .chat__list { padding: var(--space-3); }
  .msg { max-width: 100%; }
  .composer-zone { padding: var(--space-2) var(--space-3) 0; }
}
</style>
