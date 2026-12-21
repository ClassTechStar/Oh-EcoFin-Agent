<script setup lang="ts">
/** 设置视图（CyreneCompass settings-layout 模式：setting-card 分组 + segmented 控件 + field 行）：
 *  - API 密钥：对话框填入 → AES-256-GCM 加密落库（明文不回显，只显示配置状态）
 *  - 外观：主题模式（浅色/深色/跟随系统 segmented）+ 蓝色系 accent 预设（三档全为蓝）
 *  - 服务健康：快照源/截至时间/缺密钥诚实降级提示
 *  - 版本与更新（v1.1.5）：GitHub Release 检查 / 一键更新（components/UpdatePanel.vue）
 *  - 合规：三层免责声明
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { api, BackendUnreachableError } from '../sse'
import { ACCENT_PRESETS, theme, useTheme, type AccentPreset, type ThemeMode } from '../theme/theme'
import { useLlmConfig } from '../composables/useLlmConfig'
import { useHealthChecks } from '../composables/useHealthChecks'
import MdCard from '../components/MdCard.vue'
import MdSwitch from '../components/MdSwitch.vue'
import MdChip from '../components/MdChip.vue'
import MdIcon from '../components/MdIcon.vue'
import MdButton from '../components/MdButton.vue'
import UpdatePanel from '../components/UpdatePanel.vue'
import ResearchJobPanel from '../components/ResearchJobPanel.vue'
import { isAndroidNative, openReleaseLink } from '../update'
import { useToast } from '../toast'

const { mode, accent, highContrast, simplifyNav, theme } = useTheme()
const livePhrase = ref('')
const liveConfirming = ref(false)

// S5-T08：实盘启用双保险（设置页二次确认 + 配置文件签名由后端校验）
async function requestLiveEnable() {
  if (!window.confirm('确认启用实盘通道？实盘涉及真实资金，需要二次确认。')) return
  if (!window.confirm('再次确认：已了解实盘风险并持有有效签名配置？')) return
  try {
    const res: any = await api.liveEnable({
      confirm_phrase: livePhrase.value.trim(),
      confirm_again: true
    })
    show(res.live_ready ? '二次确认与配置签名均通过' : '实盘双保险未满足，保持关闭', res.live_ready ? 'success' : 'error')
  } catch (e: any) {
    show(`实盘保持关闭：${e?.message || e}`, 'error')
  }
}
const health = ref<any>(null)
const { show } = useToast()
const autoRefresh = ref(true)
// 长辈模式：字号 ×1.4（AppShell 兜底恢复同一 localStorage 键，三端同源）
const elderMode = ref(localStorage.getItem('elder_mode') === '1')

// ---- API 密钥（AES-256 加密存储） ----
interface SecretStatus {
  name: string
  env_var: string
  required: boolean
  encrypted_stored: boolean
  env_overridden: boolean
  source: string
}
const KEY_LABELS: Record<string, string> = {
  glm_key: 'GLM（智谱）主模型',
  deepseek_key: 'DeepSeek 经济模型',
  bocha_key: '博查搜索',
  zhipu_search_key: '智谱 Web Search',
  tushare_token: 'Tushare（可选数据源）',
  hithink_finance_api_key: '同花顺金融数据（可选数据源）',
}
const keyStatuses = ref<SecretStatus[]>([])
const keyDraft = reactive<Record<string, string>>({
  glm_key: '', deepseek_key: '', bocha_key: '', zhipu_search_key: '',
  tushare_token: '', hithink_finance_api_key: '',
})
const keySaving = ref(false)

async function loadKeyStatuses() {
  try {
    const resp: any = await api.secretKeysStatus()
    // 桌面端 keys 已含可选键，Android 端拆在 optional_keys；按 name 去重后统一渲染。
    const byName = new Map<string, SecretStatus>()
    for (const k of [...(resp.keys || []), ...(resp.optional_keys || [])]) {
      byName.set(k.name, k)
    }
    keyStatuses.value = [...byName.values()]
  } catch { /* 后端未启动 */ }
}

async function saveKeys() {
  const filled = Object.entries(keyDraft).filter(([, v]) => v.trim())
  if (!filled.length) { show('请先填写至少一个密钥', 'info'); return }
  keySaving.value = true
  try {
    const body: Record<string, string> = {}
    for (const [k, v] of filled) body[k] = v.trim()
    // 后端短暂不可达（启动中/瞬时断连）自动重试 2 次；失败保留草稿，无需重输
    let resp: any
    for (let attempt = 0; ; attempt++) {
      try {
        resp = await api.secretKeysSave(body)
        break
      } catch (e) {
        if (e instanceof BackendUnreachableError && attempt < 2) {
          show('后端连接中断，正在重试…', 'info')
          await new Promise(r => setTimeout(r, 800 * (attempt + 1)))
          continue
        }
        throw e
      }
    }
    for (const k of Object.keys(keyDraft)) keyDraft[k] = ''
    await loadKeyStatuses()
    const names = (resp.saved || []).map((n: string) => KEY_LABELS[n] || n).join('、')
    show(`${names} 已 AES-256 加密保存，重启应用后生效`, 'success')
  } catch (e: any) {
    show(`保存失败: ${e?.message || e}`, 'error')
  } finally {
    keySaving.value = false
  }
}

function clearKey(name: string) {
  api.secretKeysSave({ remove: [name] }).then(() => loadKeyStatuses())
    .then(() => show(`${KEY_LABELS[name] || name} 已清除`, 'info'))
    .catch((e: any) => show(`清除失败: ${e?.message || e}`, 'error'))
}

// ---- 连接 AI 客户端（MCP stdio；桌面端可复制配置，Web / 安卓显示本端无 MCP） ----
const mcpInfo = ref<any>(null)

/** 是否运行在 Windows 桌面壳（pywebview）而非浏览器 / 安卓壳。 */
function isDesktopShell(): boolean {
  if (isAndroidNative()) return false
  return !!(window as any).pywebview
    || new URLSearchParams(location.search).get('desktop') === '1'
}

const mcpAvailable = computed(() => !!mcpInfo.value?.available && isDesktopShell())

async function loadMcpConnection() {
  try { mcpInfo.value = await api.mcpConnection() } catch { /* 后端未启动 */ }
}

async function copyMcpConfig() {
  const text = mcpInfo.value?.config_json || ''
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    show('MCP 配置已复制（不含密钥）', 'success')
  } catch {
    show('复制失败，请手动选择配置复制', 'error')
  }
}

function openDesktopDownload() {
  openReleaseLink(mcpInfo.value?.download_url)
}

// ---- 反馈：导出脱敏诊断包（S3-T06：不含密钥与对话正文） ----
async function exportDiagnostics() {
  try {
    const payload = await api.diagnostics()
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `oh-ecofin-diagnostics-${payload.version || 'unknown'}.json`
    link.click()
    URL.revokeObjectURL(url)
    show('脱敏诊断包已导出（不含密钥与对话正文）', 'success')
  } catch (e: any) {
    show(`诊断包导出失败: ${e?.message || e}`, 'error')
  }
}

/** 复制 LAN 连接地址（WebView2 / 浏览器对 127.0.0.1 视为安全上下文，clipboard 可用）。 */
async function copyLanUrl() {
  const url = health.value?.lan?.connect_url
  if (!url) return
  try {
    await navigator.clipboard.writeText(url)
    show('连接地址已复制', 'success')
  } catch {
    show('复制失败，请手动选择地址复制', 'error')
  }
}

function sourceText(k: SecretStatus) {
  if (k.source === 'environment') return '环境变量'
  if (k.source === 'encrypted_store') return '已加密保存'
  return '未配置'
}

function setElder(v: boolean) {
  elderMode.value = v
  localStorage.setItem('elder_mode', v ? '1' : '0')
  document.documentElement.classList.toggle('elder-mode', v)
  show(v ? '长辈模式已开启：字号放大，适合投顾测评' : '长辈模式已关闭', 'info')
}

const sideEffectTools = computed(() => Object.entries(
  health.value?.agent?.side_effects || {}
).filter(([, value]: any) => value.side_effect !== 'none')
  .map(([name, value]: any) => ({ name, ...value })))

const MODE_OPTIONS: { value: ThemeMode; label: string; icon: string }[] = [
  { value: 'light', label: '浅色', icon: 'sun' },
  { value: 'dark', label: '深色', icon: 'moon' },
  { value: 'system', label: '跟随系统', icon: 'monitor' },
]

// ---- 健康度检查表（方案 §7.2）：声明式清单，绿/红 + 一句话「怎么修」 ----
const { checks, refresh: refreshChecks } = useHealthChecks()
const checkRows = computed(() => checks.state.value.data?.checks || [])
const checkSummary = computed(() => checks.state.value.data)

// ---- 模型与连接（方案 §7.1）：厂商预设 + 测试连接 + 保存端点覆盖 ----
const { presets, bindings, probe, saving: llmSaving, load: loadLlm, test: testLlm, save: saveLlm } =
  useLlmConfig()
const TIERS = ['primary', 'economy'] as const
type Tier = typeof TIERS[number]
const TIER_LABELS: Record<Tier, string> = { primary: '主模型', economy: '经济模型' }
const presetList = computed(() => presets.state.value.data || [])
const bindingList = computed(() => bindings.state.value.data || [])
const probeResult = computed(() => probe.state.value.data)
const probedTier = ref<Tier | ''>('')
const tierDraft = reactive<Record<Tier, { preset: string; model: string; base_url: string }>>({
  primary: { preset: 'zhipu', model: '', base_url: '' },
  economy: { preset: 'deepseek', model: '', base_url: '' },
})

function presetOf(id: string) {
  return presetList.value.find(p => p.id === id)
}
function bindingOf(tier: Tier) {
  return bindingList.value.find(b => b.tier === tier)
}
function isCustom(tier: Tier): boolean {
  return !!presetOf(tierDraft[tier].preset)?.custom
}
function applyBindings(): void {
  for (const tier of TIERS) {
    const binding = bindingOf(tier)
    if (!binding) continue
    tierDraft[tier] = { preset: binding.preset || 'custom', model: binding.model, base_url: binding.base_url }
  }
}

async function loadLlmConfig(): Promise<void> {
  await loadLlm()
  applyBindings()
}

async function testTier(tier: Tier): Promise<void> {
  probedTier.value = tier
  const result = await testLlm({
    tier,
    preset_id: tierDraft[tier].preset,
    model: tierDraft[tier].model,
    base_url: isCustom(tier) ? tierDraft[tier].base_url : '',
  })
  if (!result) { show(`测试连接失败：${probe.state.value.error}`, 'error'); return }
  show(result.ok
    ? `${TIER_LABELS[tier]}连接成功：${result.api_model || result.model} · ${result.latency_ms}ms`
    : `${TIER_LABELS[tier]}连接失败：${result.message}（${result.hint}）`,
    result.ok ? 'success' : 'error')
}

async function saveLlmConfig(): Promise<void> {
  try {
    await saveLlm({
      primary: { ...tierDraft.primary },
      economy: { ...tierDraft.economy },
    })
    show('模型与端点已保存，重启应用后生效', 'success')
  } catch (e: any) {
    show(`保存失败: ${e?.message || e}`, 'error')
  }
}

onMounted(async () => {
  try { health.value = await api.health() } catch { /* ignore */ }
  await loadKeyStatuses()
  await loadMcpConnection()
  await loadLlmConfig()
  await refreshChecks()
})

watch(autoRefresh, (v) => { if (!v) show('定时刷新已关闭（仅演示开关）', 'info') })
</script>

<template>
  <div class="settings">
    <div class="settings__col">
      <!-- 健康度检查表（方案 §7.2）：与 scripts/health.py 同一张声明式表 -->
      <MdCard variant="filled" class="setting-card" id="health-checks">
        <h2>健康度检查表</h2>
        <div class="check-list">
          <div v-for="row in checkRows" :key="row.id"
               :class="['check-row', { 'check-row--bad': !row.ok }]">
            <MdIcon :name="row.ok ? 'check' : 'warning'" :size="16" />
            <div class="check-row__body">
              <span class="check-row__label">{{ row.label }}</span>
              <span class="check-row__detail">{{ row.detail }}</span>
              <span v-if="!row.ok" class="check-row__fix">怎么修：{{ row.fix }}</span>
            </div>
          </div>
          <p v-if="!checkRows.length" class="muted">检查表加载中…</p>
        </div>
        <div class="chips-row">
          <MdButton variant="outlined" icon="refresh" small @click="refreshChecks">重新检查</MdButton>
          <MdChip v-if="checkSummary" :icon="checkSummary.all_green ? 'check' : 'warning'">
            {{ checkSummary.passed }}/{{ checkSummary.total }} 项通过
          </MdChip>
        </div>
      </MdCard>

      <!-- 模型与连接（方案 §7.1）：预设表 + 测试连接 + 保存端点覆盖 -->
      <MdCard variant="filled" class="setting-card" id="llm-config">
        <h2>模型与连接</h2>
        <div v-for="tier in TIERS" :key="tier" class="tier-row">
          <div class="tier-row__head">
            <strong>{{ TIER_LABELS[tier] }}</strong>
            <MdChip :icon="bindingOf(tier)?.key_configured ? 'check' : 'warning'">
              密钥 {{ bindingOf(tier)?.key_name || '—' }}
            </MdChip>
          </div>
          <label class="tier-field">
            <span>厂商预设</span>
            <select v-model="tierDraft[tier].preset" class="key-input"
                    :aria-label="`${TIER_LABELS[tier]}厂商预设`">
              <option v-for="p in presetList" :key="p.id" :value="p.id">{{ p.label }}</option>
            </select>
          </label>
          <label class="tier-field">
            <span>模型 id</span>
            <input v-model="tierDraft[tier].model" class="key-input" autocomplete="off"
                   :list="`models-${tier}`" :aria-label="`${TIER_LABELS[tier]}模型 id`" />
            <datalist :id="`models-${tier}`">
              <option v-for="m in presetOf(tierDraft[tier].preset)?.models || []" :key="m" :value="m" />
            </datalist>
          </label>
          <label v-if="isCustom(tier)" class="tier-field">
            <span>base_url</span>
            <input v-model="tierDraft[tier].base_url" class="key-input" autocomplete="off"
                   placeholder="https://your-gateway/v1" :aria-label="`${TIER_LABELS[tier]}端点地址`" />
          </label>
          <p class="hint-line">
            取 Key：
            <a v-if="presetOf(tierDraft[tier].preset)?.key_help_url"
               :href="presetOf(tierDraft[tier].preset)?.key_help_url" target="_blank" rel="noreferrer">
              {{ presetOf(tierDraft[tier].preset)?.label }} 控制台
            </a>
            <span v-else>自定义端点由你自行提供</span>
            · 密钥名保持不变（旧库与环境变量继续可用）
          </p>
          <div class="chips-row">
            <MdButton variant="tonal" hard icon="link" small @click="testTier(tier)">测试连接</MdButton>
            <span v-if="probeResult && probedTier === tier"
                  :class="['probe-result', probeResult.ok ? 'probe-ok' : 'probe-bad']">
              {{ probeResult.ok
                ? `模型 ${probeResult.api_model || probeResult.model} · ${probeResult.latency_ms}ms`
                : `${probeResult.message}（${probeResult.hint}）` }}
            </span>
          </div>
        </div>
        <div class="chips-row">
          <MdButton variant="filled" icon="check" :disabled="llmSaving" @click="saveLlmConfig">
            {{ llmSaving ? '保存中…' : '保存（重启后生效）' }}
          </MdButton>
        </div>
      </MdCard>

      <!-- API 密钥（AES-256 加密存储） -->
      <MdCard variant="filled" class="setting-card">
        <h2>API 密钥</h2>
        <div v-for="k in keyStatuses" :key="k.name" class="key-row">
          <div class="key-row__meta">
            <span class="key-row__label">{{ KEY_LABELS[k.name] || k.name }}
              <em v-if="k.required" class="key-required">必填</em>
            </span>
            <MdChip :icon="k.source === 'missing' ? 'warning' : 'check'"
                    :title="k.source === 'environment' ? `已被 ${k.env_var} 环境变量覆盖` : ''">
              {{ sourceText(k) }}
            </MdChip>
          </div>
          <div class="key-row__input">
            <input v-model="keyDraft[k.name]" class="key-input" type="password"
                   autocomplete="off" placeholder="填入后自动 AES-256 加密保存"
                   :aria-label="`输入 ${KEY_LABELS[k.name] || k.name} 的 API Key`" />
            <MdButton v-if="k.encrypted_stored" variant="text" icon="delete" small
                      @click="clearKey(k.name)">清除</MdButton>
          </div>
        </div>
        <div class="chips-row">
          <MdButton variant="filled" icon="lock" :disabled="keySaving" @click="saveKeys">
            {{ keySaving ? '加密保存中…' : '加密保存' }}
          </MdButton>
        </div>
        <p class="hint-line">
          密钥用 AES-256-GCM 加密后写入本地数据库（主密钥独立存放于数据目录），界面与接口均不回显明文。
          保存后重启应用生效；环境变量 / Windows 凭据管理器中的同名密钥优先级更高。
        </p>
      </MdCard>

      <!-- 外观 -->
      <MdCard variant="filled" class="setting-card">
        <h2>外观</h2>
        <div class="field">
          <span>主题模式</span>
          <div class="segmented" role="radiogroup" aria-label="主题模式">
            <button v-for="m in MODE_OPTIONS" :key="m.value"
                    :class="{ active: mode === m.value }" role="radio"
                    :aria-checked="mode === m.value"
                    @click="theme.setMode(m.value)">
              <MdIcon :name="m.icon" :size="15" /> {{ m.label }}
            </button>
          </div>
        </div>
        <div class="field">
          <span>主题色（蓝色系）</span>
          <div class="accent-row" role="radiogroup" aria-label="主题色预设">
            <button v-for="(preset, key) in ACCENT_PRESETS" :key="key"
                    :class="['accent-swatch', { active: accent === key }]"
                    role="radio" :aria-checked="accent === key" :aria-label="preset.name"
                    :style="{ background: preset.light }"
                    @click="theme.setAccent(key as AccentPreset)">
              <MdIcon v-if="accent === key" name="check" :size="16" />
              <span>{{ preset.name }}</span>
            </button>
          </div>
        </div>
        <div class="field">
          <span>跟随快照自动刷新徽章</span>
          <MdSwitch v-model="autoRefresh" label="自动刷新" />
        </div>
        <div class="field">
          <span>长辈模式（字号放大 ×1.4）</span>
          <MdSwitch :model-value="elderMode" label="长辈模式"
                    @update:model-value="(v: boolean) => setElder(v)" />
        </div>
        <div class="field">
          <span>高对比模式（WCAG AA）</span>
          <MdSwitch :model-value="highContrast" label="高对比模式"
                    @update:model-value="(v: boolean) => theme.setHighContrast(v)" />
        </div>
        <div class="field">
          <span>简化导航（只保留核心入口）</span>
          <MdSwitch :model-value="simplifyNav" label="简化导航"
                    @update:model-value="(v: boolean) => theme.setSimplifyNav(v)" />
        </div>
        <p class="hint-line">设置保存在本地浏览器；三端（桌面/移动/浏览器）同源生效。长辈模式配合「投顾合规」页的语音/点选测评，面向爸妈辈用户。</p>
      </MdCard>

      <!-- 服务健康 -->
      <MdCard variant="filled" class="setting-card">
        <h2>服务健康</h2>
        <div class="field"><span>运行状态</span><strong>{{ health?.status || '—' }}</strong></div>
        <div class="field"><span>快照数据源</span><strong>{{ health?.snapshot?.source || '—' }}</strong></div>
        <div class="field"><span>快照截至</span><strong class="num">{{ health?.snapshot?.as_of || '—' }}</strong></div>
        <div class="field"><span>DEMO_MODE</span>
          <strong>{{ health?.demo_mode ? '开启（冻结卡带离线演示）' : '关闭' }}</strong>
        </div>
        <div v-if="health?.missing_keys?.length" class="field"><span>缺失密钥</span>
          <strong class="pct-up">{{ health.missing_keys.join(', ') }}</strong>
        </div>
        <!-- LAN 模式：连接地址仅本机可见（令牌不在日志/界面明文暴露给远端） -->
        <div v-if="health?.lan" class="field path-field">
          <span>手机连接地址</span>
          <strong class="path">{{ health.lan.connect_url }}</strong>
          <MdButton variant="text" small @click="copyLanUrl">复制</MdButton>
        </div>
        <p class="hint-line">
          密钥三级读取：环境变量 FINAGENT_* → Windows 凭据管理器（keyring 服务名 oh-ecofin-agent）→ 本地 .env。
          绝不把"无密钥"伪装成"模型故障"。
        </p>
      </MdCard>

      <!-- 连接 AI 客户端（MCP stdio：桌面端可复制配置；Web / 安卓明确本端无 MCP） -->
      <MdCard variant="filled" class="setting-card" id="mcp-connection">
        <h2>连接 AI 客户端</h2>
        <template v-if="mcpAvailable">
          <p class="hint-line">
            把下方配置粘贴到支持 MCP（stdio）的客户端（Claude Desktop / Cursor 等）。
            仅暴露只读数据工具，配置只含本机路径，<strong>不含任何 API Key / 密钥</strong>。
          </p>
          <pre class="mcp-config">{{ mcpInfo?.config_json }}</pre>
          <div class="chips-row">
            <MdButton variant="filled" small icon="check" @click="copyMcpConfig">复制配置</MdButton>
            <MdChip icon="shield">只读数据面 · 零密钥</MdChip>
          </div>
        </template>
        <template v-else>
          <p class="compliance-text">
            本端无 MCP：MCP stdio 仅在 Windows 桌面版可用（Web / Android 端不提供本地 stdio 入口）。
            请在 Windows 桌面版「设置 → 连接 AI 客户端」复制配置。
          </p>
          <div class="chips-row">
            <MdButton variant="outlined" small @click="openDesktopDownload">下载桌面版</MdButton>
          </div>
        </template>
      </MdCard>

      <!-- 研究作业（S4-T05/T07）：后台任务进度与取消入口 -->
      <MdCard variant="filled" class="setting-card" id="research-jobs">
        <h2>研究作业</h2>
        <ResearchJobPanel />
        <p class="hint-line">长研究任务在后台执行：实时显示轮次、工具与费用，取消在下一轮生效；事件摘要经脱敏。</p>
      </MdCard>

      <!-- 实盘通道双保险（S5-T08）：二次确认口令 + 配置文件签名 -->
      <MdCard variant="filled" class="setting-card" id="live-guard">
        <h2>实盘通道（双保险）</h2>
        <p class="hint-line">
          实盘出厂关闭。启用必须同时满足：设置页二次确认（输入口令 ENABLE_LIVE_TRADING 并两次确认）
          + 配置文件有效 HMAC 签名；缺任一条件实盘保持关闭，MCP 任何版本不暴露实盘工具。
        </p>
        <div class="key-row__input">
          <input v-model="livePhrase" class="key-input" type="password" autocomplete="off"
                 placeholder="输入 ENABLE_LIVE_TRADING 后点击启用" aria-label="实盘启用二次确认口令" />
          <MdButton variant="outlined" small :disabled="liveConfirming" @click="requestLiveEnable">
            启用实盘（需二次确认）
          </MdButton>
        </div>
      </MdCard>

      <!-- 版本与更新（GitHub Release：启动自动检查 + 用户确认后下载安装） -->
      <UpdatePanel variant="card" />

      <!-- 数据与审计 -->
      <MdCard variant="filled" class="setting-card">
        <h2>数据与审计</h2>
        <div class="field"><span>版本</span><strong class="num">{{ health?.version || '—' }}</strong></div>
        <div class="field"><span>标的目录</span><strong>{{ health?.catalog?.instruments ?? 0 }} 个标的</strong></div>
        <div class="field"><span>数据集</span><strong>{{ health?.datasets?.count ?? 0 }} 个</strong></div>
        <div class="field"><span>报告</span><strong>{{ health?.reports?.count ?? 0 }} 份</strong></div>
        <div class="field"><span>Agent 运行</span><strong>{{ health?.agent?.runs ?? 0 }} 次</strong></div>
        <div class="field path-field">
          <span>目录快照</span><strong class="path">{{ health?.data_dirs?.catalog || '—' }}</strong>
        </div>
        <div class="field path-field">
          <span>数据集快照</span><strong class="path">{{ health?.data_dirs?.datasets || '—' }}</strong>
        </div>
        <div class="field path-field">
          <span>查询工作区</span><strong class="path">{{ health?.data_dirs?.workspaces || '—' }}</strong>
        </div>
        <div class="field">
          <span>需明确授权的副作用工具</span>
          <div class="chips-row">
            <MdChip v-for="tool in sideEffectTools" :key="tool.name" icon="shield">
              {{ tool.name }} · {{ tool.side_effect }}
            </MdChip>
            <span v-if="!sideEffectTools.length" class="muted">无</span>
          </div>
        </div>
        <p class="hint-line">报告导出与 Agent 运行记录分别见「报告」「审计」页；数据目录可用 FINAGENT_* 环境变量覆盖。</p>
      </MdCard>

      <!-- 合规 -->
      <MdCard variant="outlined" class="setting-card">
        <h2>合规声明</h2>
        <p class="compliance-text">
          本系统为教学演示用途，所有输出不构成任何投资建议，不提供任何形式的投资建议服务；
          数据可能存在延迟或误差，请以交易所官方信息为准。
        </p>
        <div class="chips-row">
          <MdChip icon="check">页面 footer 常驻</MdChip>
          <MdChip icon="check">报告 risk_disclosure 字段</MdChip>
          <MdChip icon="check">API 响应体附带</MdChip>
        </div>
        <div class="chips-row">
          <MdButton variant="outlined" icon="refresh" small @click="show('免责声明三层在位（教学演示）', 'info')">
            自检
          </MdButton>
          <MdButton variant="outlined" icon="download" small @click="exportDiagnostics">
            导出脱敏诊断包
          </MdButton>
        </div>
        <p class="hint-line">反馈问题时请附上诊断包：仅含版本、能力矩阵、最近失败作业与成本统计，不含密钥与对话正文。</p>
      </MdCard>
    </div>
  </div>
</template>

<style scoped>
.settings { flex: 1; overflow-y: auto; overscroll-behavior: none; }
.settings__col { max-width: 720px; margin: 0 auto; padding: var(--space-5) var(--space-4) var(--space-8); display: flex; flex-direction: column; gap: var(--space-4); }
.setting-card h2 { margin: 0 0 var(--space-4); font-size: var(--type-title); }
.field {
  display: flex; align-items: center; justify-content: space-between; gap: var(--space-4);
  padding: var(--space-2) 0;
  color: var(--text-secondary); font-size: 13px;
}
.hint-line { margin: var(--space-2) 0 0; color: var(--text-muted); font-size: 12px; line-height: 1.6; }
.path-field { align-items: flex-start; }
.path { font-size: 11px; color: var(--text-secondary); word-break: break-all; text-align: right; }
.muted { color: var(--text-muted); font-size: 12px; }

.segmented {
  display: inline-flex; gap: 4px; padding: 4px;
  border-radius: var(--md-radius-full);
  background: var(--md-surface-container);
}
.segmented button {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 7px 14px; border-radius: var(--md-radius-full);
  background: transparent; color: var(--text-secondary); font-size: 13px;
  transition: background-color var(--motion-fade-in), color var(--motion-fade-in);
}
.segmented button:hover { background: var(--bg-hover); color: var(--text-primary); }
.segmented button.active { background: var(--md-primary); color: var(--md-on-primary); }

.accent-row { display: flex; gap: var(--space-2); }
.accent-swatch {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 7px 12px; border-radius: var(--md-radius-full);
  color: #fff; font-size: 12px; font-weight: 600;
  border: 2px solid transparent;
  transition: transform var(--motion-press-down), border-color var(--motion-fade-in), box-shadow var(--motion-fade-in);
}
.accent-swatch:hover { transform: translateY(-2px); box-shadow: var(--md-elev-1); }
.accent-swatch.active { border-color: var(--md-outline); }

.compliance-text { margin: 0 0 var(--space-3); font-size: 13px; line-height: 1.7; color: var(--text-secondary); }
.chips-row { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-2); }

/* API 密钥卡片 */
.key-row { padding: var(--space-2) 0; display: flex; flex-direction: column; gap: 6px; }
.key-row + .key-row { border-top: 1px solid var(--border-subtle); }
.key-row__meta { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); }
.key-row__label { color: var(--text-secondary); font-size: 13px; font-weight: 500; }
.key-required { margin-left: 6px; font-style: normal; font-size: 10px; color: var(--md-error);
  border: 1px solid var(--md-error); border-radius: var(--md-radius-full); padding: 0 6px; }
.key-row__input { display: flex; align-items: center; gap: var(--space-2); }
.key-input {
  flex: 1; min-width: 0; height: 38px; padding: 0 12px;
  border-radius: var(--md-radius-m); border: 1px solid var(--md-outline);
  background: var(--md-surface-container-lowest); color: var(--text-primary);
  font-size: 13px; font-family: monospace;
  transition: border-color var(--motion-fade-in);
}
.key-input:focus { outline: none; border-color: var(--md-primary); }
.key-input::placeholder { color: var(--text-muted); font-family: inherit; }

/* 连接 AI 客户端：stdio 配置只读展示 */
.mcp-config {
  margin: var(--space-2) 0; padding: var(--space-3);
  border-radius: var(--md-radius-m); border: 1px solid var(--border-subtle);
  background: var(--md-surface-container-lowest); color: var(--text-primary);
  font-family: monospace; font-size: 12px; line-height: 1.6;
  white-space: pre-wrap; word-break: break-all; overflow-x: auto;
}

/* 健康度检查表 */
.check-list { display: flex; flex-direction: column; gap: var(--space-2); }
.check-row {
  display: flex; align-items: flex-start; gap: var(--space-2);
  padding: var(--space-2); border-radius: var(--md-radius-m);
  background: var(--md-surface-container); color: var(--down);
}
.check-row--bad { color: var(--md-error); }
.check-row__body { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.check-row__label { color: var(--text-primary); font-size: 13px; font-weight: 600; }
.check-row__detail { color: var(--text-secondary); font-size: 12px; }
.check-row__fix { color: var(--text-muted); font-size: 12px; line-height: 1.5; }

/* 模型与连接 */
.tier-row { padding: var(--space-2) 0; display: flex; flex-direction: column; gap: 6px; }
.tier-row + .tier-row { border-top: 1px solid var(--border-subtle); }
.tier-row__head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); }
.tier-field { display: flex; align-items: center; gap: var(--space-3); color: var(--text-secondary); font-size: 13px; }
.tier-field > span { flex: 0 0 72px; }
.probe-result { font-size: 12px; }
.probe-ok { color: var(--down); }
.probe-bad { color: var(--md-error); }

@media (max-width: 768px) {
  .settings__col { padding: var(--space-3) var(--space-3) var(--space-6); }
  .field { flex-wrap: wrap; }
}
</style>
