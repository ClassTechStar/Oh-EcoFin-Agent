<script setup lang="ts">
/** Agent 运行记录（M8 + 第二轮 §10）：run_id / trace_id 聚合、状态、工具错误、成本与单 trace 合规导出。 */
import { computed, onMounted, ref } from 'vue'
import { api } from '../sse'
import { useToast } from '../toast'
import MdButton from '../components/MdButton.vue'
import MdCard from '../components/MdCard.vue'
import MdEmptyState from '../components/MdEmptyState.vue'

interface TraceGroup {
  traceId: string
  label: string
  runs: any[]
  doneCount: number
  failedCount: number
  toolCalls: number
  costCents: number
  startedAt: string
  exportable: boolean
}

const { show } = useToast()
const runs = ref<any[]>([])
const loading = ref(true)
const traceQuery = ref('')
const exportingTrace = ref('')
const viewMode = ref<'trace' | 'flat'>('trace')

const TRACE_ID_PATTERN = /^[A-Za-z0-9_-]{8,64}$/

const traceGroups = computed<TraceGroup[]>(() => {
  const map = new Map<string, any[]>()
  for (const r of runs.value) {
    const tid = String(r.trace_id || '')
    const key = tid || `legacy:${r.id}`
    const arr = map.get(key) || []
    arr.push(r)
    map.set(key, arr)
  }
  const groups: TraceGroup[] = []
  for (const [key, list] of map.entries()) {
    const tid = String(list[0].trace_id || '')
    groups.push({
      traceId: tid || key,
      label: tid || '（历史记录无 trace_id）',
      runs: list,
      doneCount: list.filter(r => r.state === 'done').length,
      failedCount: list.filter(r => r.state === 'failed').length,
      toolCalls: list.reduce((s, r) => s + (Number(r.tool_calls) || 0), 0),
      costCents: list.reduce((s, r) => s + (Number(r.cost_cents) || 0), 0),
      startedAt: String(list[0].started_at || ''),
      exportable: TRACE_ID_PATTERN.test(tid),
    })
  }
  return groups
})

const filteredGroups = computed<TraceGroup[]>(() => {
  const q = traceQuery.value.trim().toLowerCase()
  if (!q) return traceGroups.value
  return traceGroups.value.filter(g =>
    g.label.toLowerCase().includes(q) || g.runs.some(r => String(r.id).toLowerCase().includes(q)))
})

const visibleRuns = computed(() => filteredGroups.value.flatMap(g => g.runs))

async function refresh() {
  loading.value = true
  try {
    const data = await api.runs(100)
    runs.value = data.runs || []
  } catch (e: any) {
    show(e.message || '运行记录加载失败', 'error')
  } finally {
    loading.value = false
  }
}

async function exportTrace(g: TraceGroup): Promise<void> {
  if (!g.exportable || exportingTrace.value) return
  exportingTrace.value = g.traceId
  try {
    const data = await api.traceExport(g.traceId)
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `trace-${g.traceId}.json`
    document.body.appendChild(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 2000)
    show(`已导出 trace ${g.traceId}（运行 ${data.counts?.runs ?? 0}、信封 ${data.counts?.messages ?? 0}）`)
  } catch (e: any) {
    show(`导出失败：${e?.message || e}`, 'error')
  } finally {
    exportingTrace.value = ''
  }
}

function stateLabel(state: string): string {
  const map: Record<string, string> = {
    planning: '规划中', acting: '执行中', observing: '观察中',
    waiting_user: '等待选择', synthesizing: '整理中',
    done: '完成', failed: '失败'
  }
  return map[state] || state
}

onMounted(refresh)
</script>

<template>
  <div class="runs-panel">
    <div class="panel-head">
      <div>
        <h2>运行记录</h2>
        <p class="muted">按 trace_id 聚合一次请求的全部运行、工具与消息留痕；支持合规审查单 trace JSON 导出。</p>
      </div>
      <div class="panel-actions">
        <input v-model="traceQuery" class="trace-filter" type="search"
               placeholder="按 trace_id / run_id 筛选" aria-label="按 trace_id 筛选" />
        <MdButton :variant="viewMode === 'trace' ? 'tonal' : 'outlined'" small @click="viewMode = 'trace'">按 trace 聚合</MdButton>
        <MdButton :variant="viewMode === 'flat' ? 'tonal' : 'outlined'" small @click="viewMode = 'flat'">平铺</MdButton>
        <MdButton variant="text" icon="refresh" small :loading="loading" @click="refresh">刷新</MdButton>
      </div>
    </div>

    <div v-if="loading && !runs.length" class="skeleton" style="height: 150px" />
    <MdEmptyState v-else-if="!runs.length" icon="history" title="还没有 Agent 运行记录"
                  description="在投研对话中发起一次问答后，这里会出现 run 状态与工具统计" />

    <template v-else>
      <div v-if="viewMode === 'trace'" class="trace-groups" data-testid="trace-groups">
        <MdCard v-for="g in filteredGroups" :key="g.traceId" variant="outlined" class="trace-card">
          <div class="trace-card__head">
            <span class="trace-card__id num">{{ g.label }}</span>
            <span class="muted num">运行 {{ g.runs.length }} 次 · 完成 {{ g.doneCount }} · 失败 {{ g.failedCount }} · 工具 {{ g.toolCalls }} 次 · ¥{{ (g.costCents / 100).toFixed(3) }}</span>
            <MdButton v-if="g.exportable" variant="outlined" small icon="report"
                      :loading="exportingTrace === g.traceId" :data-trace-id="g.traceId"
                      data-action="export-trace" @click="exportTrace(g)">导出 trace JSON</MdButton>
          </div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr><th>run_id</th><th>模式</th><th>状态</th><th>停止原因</th><th>工具</th><th>开始时间</th></tr>
              </thead>
              <tbody>
                <tr v-for="run in g.runs" :key="run.id">
                  <td class="num">{{ run.id }}</td>
                  <td>{{ run.mode }}</td>
                  <td><span :class="['state', run.state]">{{ stateLabel(run.state) }}</span></td>
                  <td>{{ run.stop_reason || '—' }}</td>
                  <td class="num">{{ run.tool_calls }} 次</td>
                  <td class="num">{{ run.started_at }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </MdCard>
      </div>

      <MdCard v-else variant="outlined" class="table-card">
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>trace_id</th><th>run_id</th><th>会话</th><th>模式</th><th>状态</th><th>停止原因</th>
                  <th>轮次</th><th>工具</th><th>token in/out</th><th>成本</th><th>开始时间</th></tr>
            </thead>
            <tbody>
              <tr v-for="run in visibleRuns" :key="run.id">
                <td class="num">{{ run.trace_id || '—' }}</td>
                <td class="num">{{ run.id }}</td>
                <td class="num">{{ run.session_id }}</td>
                <td>{{ run.mode }}</td>
                <td><span :class="['state', run.state]">{{ stateLabel(run.state) }}</span></td>
                <td>{{ run.stop_reason || '—' }}</td>
                <td class="num">{{ run.rounds }}</td>
                <td class="num">{{ run.tool_calls }} 次</td>
                <td class="num">{{ run.tokens_in }} / {{ run.tokens_out }}</td>
                <td class="num">¥{{ ((run.cost_cents || 0) / 100).toFixed(3) }}</td>
                <td class="num">{{ run.started_at }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </MdCard>
    </template>
  </div>
</template>

<style scoped>
.runs-panel { display: flex; flex-direction: column; gap: var(--space-3); }
.panel-head { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap; }
.panel-head h2 { margin: 0 0 4px; font-size: 18px; }
.panel-actions { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
.trace-filter {
  height: 34px; min-width: 210px; padding: 0 10px; font-size: 12px;
  border-radius: var(--md-radius-m); border: 1px solid var(--md-outline);
  background: var(--md-surface-container-lowest); color: var(--text-primary);
}
.muted { color: var(--text-muted); font-size: 12px; }
.table-card, .trace-card { min-width: 0; }
.trace-groups { display: flex; flex-direction: column; gap: var(--space-3); }
.trace-card { display: flex; flex-direction: column; gap: var(--space-2); }
.trace-card__head { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; }
.trace-card__id { font-weight: 700; font-size: 13px; color: var(--accent-dark); }
.trace-card__head > .muted { margin-right: auto; }
.table-wrap { overflow: auto; max-height: 620px; }
table { border-collapse: collapse; width: 100%; font-size: 11.5px; }
th, td { border-bottom: 1px solid var(--border-subtle); padding: 7px 9px; text-align: left; white-space: nowrap; }
th { color: var(--text-muted); font-weight: 600; position: sticky; top: 0; background: var(--md-surface); }
.state { font-size: 10.5px; padding: 2px 8px; border-radius: var(--md-radius-full); background: var(--md-surface-container); }
.state.done { color: var(--down); }
.state.failed { color: var(--md-error); }
.state.acting, .state.planning { color: var(--md-primary); }
.skeleton { border-radius: var(--md-radius-l); background: var(--md-surface-container); animation: pulse 1.4s ease-in-out infinite; }
@keyframes pulse { 0%, 100% { opacity: 0.55; } 50% { opacity: 0.9; } }
</style>
