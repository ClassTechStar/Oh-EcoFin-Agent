/** 会话状态（方案 §6.3 + §10）：模块级 store，ChatView 不缓存（keep-alive 白名单外），
 *  切视图/重挂载不丢消息与在途流；页面刷新后由后端 SessionStore（/api/sessions/{sid}/messages）恢复。 */
import { ref } from 'vue'

export interface ToolCallItem {
  id: string; name: string; status: string; args: string
  result_digest?: string; ms?: number; cached?: boolean
  error?: string; hint?: string
  requires_confirmation?: boolean; side_effect?: string
}

export interface ChartItem { id: string; kind: string; title: string; data: any }

/** 逐步确认暂停卡（方案 §6.1）：本轮工具调用 + 来源摘要 + 成本累计。 */
export interface StepPausePayload {
  run_id: string
  round: number
  max_rounds: number
  tools: { name: string; ok: boolean; digest: string; note: string }[]
  tool_calls: number
  cost_cents: number
  cost_cny: number
  tokens_in: number
  tokens_out: number
  actions: string[]
}

export interface ChatMessage {
  role: 'user' | 'assistant' | 'system'
  text: string
  thinking?: string
  tools?: ToolCallItem[]
  charts?: ChartItem[]
  ask?: { qid: string; question: string; options: string[] }
  report?: any
  debateMetrics?: any
  meta?: string
  state?: string
  budget?: any
  plan?: string[]
  selfCritique?: string
  runId?: string
  feedback?: 'up' | 'down'
  stepPause?: StepPausePayload
}

export const CHAT_SESSION_KEY = 'finagent_chat_session'

export const messages = ref<ChatMessage[]>([])
export const running = ref(false)
export const sessionId = ref('')
export const mode = ref('auto')
export const streamRef = ref<ChatMessage | null>(null)
export const lastEventIdRef = ref(0)
/** 在途流的 onEvent 回调：切视图后仍在后台把事件写进模块级 messages。 */
export const activeOnEvent = ref<((event: string, payload: any) => void) | null>(null)
