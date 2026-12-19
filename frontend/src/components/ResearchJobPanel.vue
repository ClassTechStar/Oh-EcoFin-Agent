<script setup lang="ts">
/** 研究作业面板（S4-T05/T07）：提交后台任务、实时事件进度、取消入口。 */
import { onUnmounted, ref } from 'vue'
import { api, researchJobEventsUrl } from '../sse'
import { useToast } from '../toast'
import MdButton from './MdButton.vue'
import MdChip from './MdChip.vue'

const { show } = useToast()
const question = ref('600519 值得买吗')
const jobId = ref('')
const status = ref('')
const events = ref<any[]>([])
const running = ref(false)
let source: EventSource | null = null

function closeSource() {
  if (source) { source.close(); source = null }
}

function appendEvent(item: any) {
  events.value.push(item)
  if (events.value.length > 120) events.value.shift()
  if (item.type === 'done') {
    status.value = item.stop_reason === 'cancelled' ? 'cancelled' : 'completed'
    running.value = false
    closeSource()
  }
}

async function startJob() {
  if (!question.value.trim() || running.value) return
  events.value = []
  status.value = 'queued'
  running.value = true
  try {
    const created = await api.createResearchJob(question.value.trim())
    jobId.value = created.job_id
    status.value = created.status || 'queued'
    closeSource()
    source = new EventSource(researchJobEventsUrl(jobId.value))
    for (const name of ['round', 'thought', 'tool', 'budget', 'done', 'error', 'cancelled']) {
      source.addEventListener(name, (ev: any) => {
        try { appendEvent({ type: name, ...JSON.parse(ev.data) }) } catch { /* ignore */ }
      })
    }
    source.onerror = () => { /* 事件流结束后 EventSource 会自动重连，done 时主动关闭 */ }
  } catch (e: any) {
    running.value = false
    status.value = 'failed'
    show(`作业提交失败: ${e?.message || e}`, 'error')
  }
}

async function cancelJob() {
  if (!jobId.value) return
  try {
    const res = await api.cancelResearchJob(jobId.value)
    status.value = res.status || 'cancelling'
    show('取消请求已发送，将在下一轮生效', 'info')
  } catch (e: any) {
    show(`取消失败: ${e?.message || e}`, 'error')
  }
}

onUnmounted(closeSource)
</script>

<template>
  <div class="job-panel">
    <div class="job-row">
      <input v-model="question" class="job-input" placeholder="输入研究问题，如 600519 值得买吗"
             :disabled="running" @keydown.enter="startJob" />
      <MdButton variant="filled" small :disabled="running || !question.trim()" @click="startJob">
        {{ running ? '作业中…' : '提交作业' }}
      </MdButton>
      <MdButton v-if="running && jobId" variant="outlined" small @click="cancelJob">取消</MdButton>
    </div>
    <div v-if="jobId" class="job-meta">
      <MdChip icon="shield">作业 {{ jobId }}</MdChip>
      <MdChip icon="info">{{ status || 'queued' }}</MdChip>
    </div>
    <ul v-if="events.length" class="job-events">
      <li v-for="(item, index) in events.slice(-12)" :key="index" class="job-event">
        <strong>{{ item.type }}</strong>
        <span v-if="item.type === 'round'">第 {{ item.round }} 轮 · {{ item.state }}</span>
        <span v-else-if="item.type === 'tool'">{{ item.name }} · {{ item.ms || 0 }}ms</span>
        <span v-else-if="item.type === 'thought'">{{ item.text }}</span>
        <span v-else-if="item.type === 'done'">结束（{{ item.stop_reason }}）· 费用 {{ item.cost_cents }} 分</span>
        <span v-else>{{ item.message || item.summary || item.action || '' }}</span>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.job-panel { display: flex; flex-direction: column; gap: var(--space-2); }
.job-row { display: flex; gap: var(--space-2); align-items: center; }
.job-input {
  flex: 1; min-width: 0; height: 36px; padding: 0 12px;
  border-radius: var(--md-radius-m); border: 1px solid var(--md-outline);
  background: var(--md-surface-container-lowest); color: var(--text-primary); font-size: 13px;
}
.job-meta { display: flex; gap: var(--space-2); flex-wrap: wrap; }
.job-events { margin: 0; padding-left: 16px; display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--text-secondary); }
.job-event { display: flex; gap: 6px; flex-wrap: wrap; }
</style>
