/** 配置域（方案 §7.1）：厂商预设表、测试连接、保存端点覆盖。
 *  视图只读 state 与动作；请求全部收敛在这里（service → data → state）。 */
import { ref } from 'vue'
import { api } from '../sse'
import { useAsync } from './useAsync'

export interface ProviderPreset {
  id: string
  label: string
  base_url: string
  models: string[]
  key_help_url: string
  custom: boolean
}

export interface TierBinding {
  tier: 'primary' | 'economy'
  model: string
  display_name: string
  base_url: string
  key_name: string
  preset: string
  preset_label: string
  key_help_url: string
  key_configured?: boolean
}

export interface ProbeResult {
  ok: boolean
  code: string
  message: string
  hint: string
  model: string
  api_model: string
  latency_ms: number
  tokens_out: number
}

export function useLlmConfig() {
  const presets = useAsync<ProviderPreset[]>([])
  const bindings = useAsync<TierBinding[]>([])
  const probe = useAsync<ProbeResult | null>(null)
  const saving = ref(false)

  async function load(): Promise<void> {
    const [presetRes, configRes] = await Promise.all([
      presets.run(() => api.llmPresets()),
      bindings.run(() => api.llmConfig()),
    ])
    if (presetRes) presets.setData(presetRes.presets || [])
    if (configRes) bindings.setData(configRes.bindings || [])
  }

  /** 测试连接：默认测当前绑定；可临时指定预设/端点/模型/未保存的 Key。 */
  async function test(payload: {
    tier: 'primary' | 'economy'
    preset_id?: string
    base_url?: string
    model?: string
    key?: string
  }): Promise<ProbeResult | null> {
    return probe.run(() => api.llmTest(payload))
  }

  async function save(payload: Record<string, { preset: string; model?: string; base_url?: string }>):
    Promise<boolean> {
    saving.value = true
    try {
      await api.saveLlmConfig(payload)
      await load()
      return true
    } finally {
      saving.value = false
    }
  }

  return { presets, bindings, probe, saving, load, test, save }
}
