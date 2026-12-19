<script setup lang="ts">
/** 应用壳（布局移植自 CyreneCompass：titlebar + dock 侧栏 + 内容区）：
 *  - 桌面 ≥768px：左侧 NavigationRail（dock 模式，188px 带标签 / 64px 收窄）
 *  - 移动 <768px：底部 NavigationBar（MD3，64px）
 *  - 顶栏 56px：品牌 + 快照新鲜度徽章 + 主题切换（MD3 top app bar 交互）
 *  - 更新横幅（v1.1.5）：启动自动检查 GitHub Release，有新版本时一行提醒（src/update.ts）
 *  - 无路由依赖：mode 切换 + Page 档位过渡（CyreneCompass mode-surface 模式）
 */
import { computed, onMounted, onUnmounted, ref, watchEffect } from 'vue'
import { api, getBackendUrl, setBackendUrl } from '../sse'
import { useTheme } from '../theme/theme'
import MdIcon from '../components/MdIcon.vue'
import MdIconButton from '../components/MdIconButton.vue'
import MdButton from '../components/MdButton.vue'
import MdProgress from '../components/MdProgress.vue'
import UpdatePanel from '../components/UpdatePanel.vue'
import { checkForUpdate, isAndroidNative, showUpdateStrip, updateState } from '../update'

const props = defineProps<{ active: string }>()
const emit = defineEmits<{ (e: 'navigate', id: string): void }>()

const { mode, isDark, highContrast, simplifyNav, theme } = useTheme()
const health = ref<any>(null)
const railOpen = ref(false)
// 移动壳配对：启动连不上后端时自动弹出，让用户填局域网地址（桌面同源无需配置）
const pairOpen = ref(false)
const pairUrl = ref(getBackendUrl())
const pairError = ref('')
let timer: number | undefined

function openPair() {
  pairUrl.value = getBackendUrl()
  pairError.value = ''
  pairOpen.value = true
}

function savePair() {
  try {
    setBackendUrl(pairUrl.value)
  } catch (e: any) {
    pairError.value = e?.message || String(e)
    return
  }
  location.reload()
}

function clearPair() {
  setBackendUrl('')
  location.reload()
}

const NAV = [
  { id: 'chat', label: '投研对话', icon: 'chat' },
  { id: 'analysis', label: '数据分析', icon: 'analysis' },
  { id: 'data', label: '数据', icon: 'data' },
  { id: 'reports', label: '报告', icon: 'report' },
  { id: 'trading', label: '交易看板', icon: 'trading' },
  { id: 'advisor', label: '投顾合规', icon: 'shield' },
  { id: 'settings', label: '设置', icon: 'settings' },
]
// 高级分组（审计/成本/决策：工程视角页，默认收起降噪——普通用户首屏更清爽）
const NAV_ADVANCED = [
  { id: 'audit', label: '审计', icon: 'audit' },
  { id: 'cost', label: '成本看板', icon: 'dashboard' },
  { id: 'decisions', label: '决策记忆', icon: 'history' },
]
const advOpen = ref(false)

// 长辈模式：字号 ×1.4（SettingsView 同款开关写 localStorage，此处引导 + 兜底恢复）
const elderMode = ref(localStorage.getItem('elder_mode') === '1')
watchEffect(() => {
  document.documentElement.classList.toggle('elder-mode', elderMode.value)
})
function toggleElder() {
  elderMode.value = !elderMode.value
  localStorage.setItem('elder_mode', elderMode.value ? '1' : '0')
}

const activeLabel = computed(() =>
  [...NAV, ...NAV_ADVANCED].find(n => n.id === props.active)?.label ?? '')

const freshnessMeta = computed(() => {
  const f = health.value?.snapshot?.freshness
  if (f === 'green') return { icon: 'check', cls: 'fresh-green', text: '盘中' }
  if (f === 'yellow') return { icon: 'info', cls: 'fresh-yellow', text: '盘后' }
  return { icon: 'warning', cls: 'fresh-red', text: '离线' }
})

const demoMode = computed(() => !!health.value?.demo_mode)

// 更新横幅：有未忽略的新版本 / 更新进行中 / 本会话更新失败时显示
const updateStrip = computed(() => showUpdateStrip())
let updateTimer: number | undefined

function cycleTheme() {
  theme.setMode(isDark.value ? 'light' : 'dark')
}

// 冷启动分段（S4-T07/T09，与后端 §5.3 阶段同文案）：健康响应前显示阶段进度，
// S2「演示数据就绪」即可进入 DEMO；后端 /health 返回 stage/ready 后据此收敛。
const BOOT_STAGES = [
  { stage: 'S0', progress: 5, text: '启动本地服务…' },
  { stage: 'S1', progress: 10, text: '读取设置' },
  { stage: 'S2', progress: 30, text: '演示数据就绪' },
  { stage: 'S3', progress: 70, text: '分析模块就绪' },
  { stage: 'S4', progress: 100, text: '智能投研就绪' },
]
const bootAttempt = ref(0)
const bootStage = computed(() => {
  if (health.value?.stage) {
    return BOOT_STAGES.find(s => s.stage === health.value.stage) || BOOT_STAGES[0]
  }
  const idx = bootAttempt.value < 2 ? 0 : bootAttempt.value < 5 ? 1 : bootAttempt.value < 10 ? 2 : 3
  return BOOT_STAGES[idx]
})

onMounted(async () => {
  // 启动探测：Android 内嵌后端冷启动需 10~40s（Chaquopy 解压 + pandas 导入），
  // 每 1s 探测一次并显示冷启动分段进度；60s 全部失败才弹配对对话框（优雅降级）
  for (let attempt = 0; attempt < 60; attempt++) {
    bootAttempt.value = attempt
    if (await probeHealth()) break
    await new Promise(r => setTimeout(r, 1000))
  }
  if (!health.value) pairOpen.value = true
  // 持续巡检：后端中途退出/换实例时徽章立即转「未连接」，恢复后自动还原
  timer = window.setInterval(() => { void probeHealth() }, 20000)
  // 应用内更新：后端就绪后静默检查一次（Android 原生壳不依赖后端，启动即查），此后每小时复查
  if (health.value) void checkForUpdate()
  updateTimer = window.setInterval(() => { void checkForUpdate() }, 60 * 60 * 1000)
})

/** 探测一次 health：失败即清空（徽章转「未连接」），避免展示陈旧「盘中」状态。 */
async function probeHealth(): Promise<boolean> {
  try {
    health.value = await api.health()
    return true
  } catch {
    health.value = null
    return false
  }
}

onUnmounted(() => {
  if (timer) window.clearInterval(timer)
  if (updateTimer) window.clearInterval(updateTimer)
})
</script>

<template>
  <div :class="['shell', { 'shell--high-contrast': highContrast, 'shell--simple-nav': simplifyNav }]">
    <!-- 顶栏（CyreneCompass titlebar 模式 → MD3 top app bar） -->
    <header class="topbar">
      <div class="brand">
        <div class="brand__logo"><MdIcon name="spark" :size="18" /></div>
        <strong>哦经金智能体</strong>
        <span class="brand__sub desktop-only">Oh EcoFin Agent · 教学演示</span>
      </div>

      <div class="topbar__badges">
        <span v-if="demoMode" class="badge-demo">DEMO_MODE</span>
        <span v-if="health" :class="['badge-fresh', freshnessMeta.cls]" :title="`快照截至 ${health.snapshot?.as_of || '—'}`">
          <MdIcon :name="freshnessMeta.icon" :size="13" />
          {{ freshnessMeta.text }}<span class="desktop-only num"> · {{ (health.snapshot?.as_of || '').slice(11, 16) }}</span>
        </span>
        <span v-else class="badge-fresh fresh-red badge-click" role="button" tabindex="0"
              aria-label="连接后端" @click="openPair" @keydown.enter="openPair">
          <MdIcon name="warning" :size="13" /> 未连接
        </span>
        <MdIconButton class="desktop-only" :icon="isDark ? 'sun' : 'moon'" label="切换主题" variant="standard"
                      :size="20" @click="cycleTheme" />
      </div>
    </header>

    <!-- 冷启动分段进度（S4-T07）：不再 55 秒空转，展示 §5.3 阶段与进度 -->
    <div v-if="!health" class="boot-screen" role="status" aria-live="polite">
      <div class="boot-screen__card">
        <strong>哦经金智能体 · 启动中</strong>
        <p class="boot-screen__stage">{{ bootStage.stage }} · {{ bootStage.text }}</p>
        <div class="boot-screen__bar"><span :style="{ width: bootStage.progress + '%' }"></span></div>
        <ul class="boot-screen__steps">
          <li v-for="item in BOOT_STAGES" :key="item.stage"
              :class="{ active: item.stage === bootStage.stage, done: item.progress < bootStage.progress }">
            {{ item.stage }} {{ item.text }}
          </li>
        </ul>
      </div>
    </div>

    <!-- 应用内更新横幅（仅在需要时渲染） -->
    <UpdatePanel v-if="updateStrip" variant="strip" />

    <div class="shell__body">
      <!-- 桌面侧栏（dock 模式）：主功能 + 高级分组（默认收起） -->
      <nav :class="['rail', { 'rail--expanded': railOpen }]" aria-label="主导航">
        <button v-for="item in NAV" :key="item.id"
                :class="['rail__item', { 'rail__item--active': active === item.id }]"
                :aria-current="active === item.id ? 'page' : undefined"
                @click="emit('navigate', item.id)">
          <span class="rail__indicator">
            <MdIcon :name="item.icon" :size="22" />
          </span>
          <span v-if="railOpen" class="rail__label">{{ item.label }}</span>
          <span v-else class="rail__fallback">{{ item.label }}</span>
        </button>
        <button class="rail__adv-toggle" :aria-expanded="advOpen" aria-label="高级功能分组"
                @click="advOpen = !advOpen">
          <span class="rail__indicator"><MdIcon :name="advOpen ? 'minus' : 'plus'" :size="18" /></span>
          <span v-if="railOpen" class="rail__label rail__label--muted">{{ advOpen ? '收起高级' : '高级功能' }}</span>
          <span v-else class="rail__fallback rail__fallback--muted">高级</span>
        </button>
        <template v-if="advOpen">
          <button v-for="item in NAV_ADVANCED" :key="item.id"
                  :class="['rail__item', 'rail__item--adv', { 'rail__item--active': active === item.id }]"
                  :aria-current="active === item.id ? 'page' : undefined"
                  @click="emit('navigate', item.id)">
            <span class="rail__indicator">
              <MdIcon :name="item.icon" :size="22" />
            </span>
            <span v-if="railOpen" class="rail__label rail__label--muted">{{ item.label }}</span>
            <span v-else class="rail__fallback rail__fallback--muted">{{ item.label }}</span>
          </button>
        </template>
        <button class="rail__expand desktop-only" :aria-label="railOpen ? '收起导航' : '展开导航'"
                @click="railOpen = !railOpen">
          <MdIcon :name="railOpen ? 'close' : 'plus'" :size="18" />
        </button>
      </nav>

      <!-- 内容区（Page 档位过渡） -->
      <main class="content">
        <div class="content__header mobile-only">
          <h1 class="content__title">{{ activeLabel }}</h1>
          <MdIconButton :icon="isDark ? 'sun' : 'moon'" label="切换主题" :size="20" @click="cycleTheme" />
        </div>
        <Transition name="page" mode="out-in">
          <div :key="active" class="content__page">
            <slot />
          </div>
        </Transition>
      </main>
    </div>

    <!-- 移动端底部导航（MD3 NavigationBar）：主功能 + 高级折叠 -->
    <nav class="navbar" aria-label="底部导航">
      <button v-for="item in NAV" :key="item.id"
              :class="['navbar__item', { 'navbar__item--active': active === item.id }]"
              :aria-current="active === item.id ? 'page' : undefined"
              @click="emit('navigate', item.id)">
        <span class="navbar__indicator"><MdIcon :name="item.icon" :size="22" /></span>
        <span class="navbar__label">{{ item.label }}</span>
      </button>
      <template v-if="advOpen">
        <button v-for="item in NAV_ADVANCED" :key="item.id"
                :class="['navbar__item', 'navbar__item--adv', { 'navbar__item--active': active === item.id }]"
                :aria-current="active === item.id ? 'page' : undefined"
                @click="emit('navigate', item.id)">
          <span class="navbar__indicator"><MdIcon :name="item.icon" :size="22" /></span>
          <span class="navbar__label">{{ item.label }}</span>
        </button>
      </template>
      <button :class="['navbar__item', 'navbar__item--adv', { 'navbar__item--active': advOpen }]"
              :aria-expanded="advOpen" aria-label="高级功能"
              @click="advOpen = !advOpen">
        <span class="navbar__indicator"><MdIcon :name="advOpen ? 'minus' : 'plus'" :size="22" /></span>
        <span class="navbar__label">{{ advOpen ? '收起' : '高级' }}</span>
      </button>
    </nav>

    <!-- 全局加载指示（快照刷新） -->
    <div v-if="health && health.snapshot?.is_stale" class="stale-strip">
      <MdProgress type="ring" :size="14" />
      <span>快照为历史缓存（诚实降级）</span>
    </div>

    <!-- 移动壳配对对话框：填局域网后端地址（桌面同源留空即可） -->
    <div v-if="pairOpen" class="pair-mask" role="dialog" aria-modal="true" aria-label="连接后端">
      <div class="pair-card">
        <h2>连接后端</h2>
        <p class="pair-hint">
          安卓端填写电脑的局域网地址（电脑端需以局域网模式启动：
          FINAGENT_APP__LAN_MODE=true 且监听 0.0.0.0），桌面端/浏览器留空同源即可。
        </p>
        <input v-model="pairUrl" class="pair-input" type="url" inputmode="url"
               autocomplete="off" spellcheck="false"
               placeholder="http://192.168.1.5:8765" aria-label="后端地址" />
        <p v-if="pairError" class="pair-error">{{ pairError }}</p>
        <div class="pair-actions">
          <MdButton variant="text" @click="pairOpen = false">取消</MdButton>
          <MdButton v-if="getBackendUrl()" variant="outlined" @click="clearPair">恢复同源</MdButton>
          <MdButton variant="filled" icon="link" @click="savePair">连接</MdButton>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 安全区：顶栏底色延伸到状态栏之后并留出其高度（Android 15+ edge-to-edge / 刘海屏；桌面为 0） */
.shell {
  height: 100vh; display: flex; flex-direction: column; overflow: hidden;
  padding-left: var(--safe-area-inset-left); padding-right: var(--safe-area-inset-right);
}

/* 顶栏 */
.topbar {
  height: calc(56px + var(--safe-area-inset-top)); flex: 0 0 auto;
  display: flex; align-items: center; justify-content: space-between;
  padding: var(--safe-area-inset-top) var(--space-4) 0;
  background: var(--md-surface-container-lowest);
  border-bottom: 1px solid var(--border-subtle);
}
.brand { display: flex; align-items: center; gap: 9px; min-width: 0; }
.brand__logo {
  width: 30px; height: 30px; border-radius: var(--md-radius-s);
  display: grid; place-items: center;
  background: var(--md-primary); color: var(--md-on-primary);
  flex: 0 0 auto;
}
.brand strong { font-size: 15px; letter-spacing: 0.2px; white-space: nowrap; }
.brand__sub { color: var(--text-muted); font-size: var(--type-label); white-space: nowrap; }
.topbar__badges { display: flex; align-items: center; gap: var(--space-2); }
.badge-demo {
  background: var(--md-tertiary); color: var(--md-on-tertiary);
  border-radius: var(--md-radius-full); padding: 2px 8px; font-size: 11px; font-weight: 600;
}
.badge-fresh {
  display: inline-flex; align-items: center; gap: 4px;
  border-radius: var(--md-radius-full); padding: 3px 10px;
  font-size: 12px; font-weight: 500;
  background: var(--md-surface-container); color: var(--text-secondary);
}
.fresh-green { color: var(--down); }
.fresh-yellow { color: var(--warn); }
.fresh-red { color: var(--md-error); }
.badge-click { cursor: pointer; }

/* 配对对话框 */
.pair-mask {
  position: fixed; inset: 0; z-index: 60;
  display: grid; place-items: center;
  background: color-mix(in srgb, #000 45%, transparent);
  padding: var(--space-4);
}
.pair-card {
  width: min(440px, 100%);
  background: var(--md-surface-container-lowest);
  border-radius: var(--md-radius-l);
  padding: var(--space-5);
  box-shadow: var(--md-elev-3, 0 8px 28px rgba(0,0,0,.28));
}
.pair-card h2 { margin: 0 0 var(--space-2); font-size: 18px; }
.pair-hint { margin: 0 0 var(--space-3); font-size: 12px; line-height: 1.7; color: var(--text-muted); }
.pair-input {
  width: 100%; height: 40px; padding: 0 12px; margin-bottom: var(--space-2);
  border-radius: var(--md-radius-m); border: 1px solid var(--md-outline);
  background: var(--md-surface-container); color: var(--text-primary);
  font-size: 13px; font-family: monospace;
}
.pair-input:focus { outline: none; border-color: var(--md-primary); }
.pair-error { margin: 0 0 var(--space-2); font-size: 12px; color: var(--md-error); }
.pair-actions { display: flex; justify-content: flex-end; gap: var(--space-2); }

/* 主体 */
.shell__body { flex: 1; display: flex; min-height: 0; }

/* 桌面 NavigationRail（dock 模式） */
.rail {
  width: 64px; flex: 0 0 auto;
  display: flex; flex-direction: column; align-items: center; gap: var(--space-1);
  padding: var(--space-3) var(--space-2);
  background: var(--md-surface-container-lowest);
  border-right: 1px solid var(--border-subtle);
  transition: width var(--motion-settle);
  overflow-x: hidden; overflow-y: auto;
}
.rail--expanded { width: 188px; align-items: stretch; }
.rail__item {
  display: flex; align-items: center; gap: var(--space-3);
  width: 100%; min-height: 44px;
  border-radius: var(--md-radius-m);
  color: var(--text-secondary);
  overflow: hidden;
  transition: background-color var(--motion-fade-in), color var(--motion-fade-in);
}
.rail__item:hover { background: var(--bg-hover); color: var(--text-primary); }
.rail__item--active { color: var(--md-on-secondary-container); }
.rail__item--active .rail__indicator { background: var(--md-secondary-container); }
.rail__indicator {
  width: 44px; height: 32px; margin-inline: 0 auto;
  display: grid; place-items: center; flex: 0 0 auto;
  border-radius: var(--md-radius-full);
  transition: background-color var(--motion-fade-in), width var(--motion-settle);
}
.rail__label { font-size: 13px; font-weight: 600; white-space: nowrap; }
.rail__label--muted { color: var(--text-muted); font-weight: 500; }
.rail__fallback { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
.rail__fallback--muted { color: var(--text-muted); }
.rail--expanded .rail__fallback--muted {
  position: static; width: auto; height: auto; clip: none; font-size: 13px;
}
.rail__item { position: relative; }
.rail__adv-toggle {
  display: flex; align-items: center; gap: 4px; margin-top: 2px;
  width: 44px; height: 44px; padding: 0;
  border-radius: var(--md-radius-full); color: var(--text-muted);
  transition: background-color var(--motion-fade-in);
}
.rail__adv-toggle:hover { background: var(--bg-hover); }
.rail--expanded .rail__adv-toggle { width: 100%; padding: 0 12px; }
.rail__expand {
  margin-top: auto; width: 44px; height: 44px;
  display: grid; place-items: center;
  border-radius: var(--md-radius-full); color: var(--text-muted);
  transition: background-color var(--motion-fade-in), color var(--motion-fade-in);
}
.rail__expand:hover { background: var(--bg-hover); color: var(--text-primary); }
.rail--expanded .rail__expand { width: 100%; justify-content: flex-start; display: flex; padding-left: 12px; }

/* 内容区 */
.content { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.content__header {
  display: flex; align-items: center; justify-content: space-between;
  padding: var(--space-3) var(--space-4) 0;
}
.content__title { margin: 0; font-size: 18px; }
.content__page { flex: 1; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }

/* 移动端 NavigationBar */
.navbar {
  display: none;
  height: 64px; flex: 0 0 auto;
  box-sizing: content-box;   /* 高度只算内容：底部的安全区内边距另计 */
  background: var(--md-surface-container);
  border-top: 1px solid var(--border-subtle);
  overflow-x: auto; scrollbar-width: none;
}
.navbar::-webkit-scrollbar { display: none; }
/* 底部安全区（手势条 / 三键导航栏）：由位于最底部的底栏或降级提示条承接 */
.navbar:last-child, .stale-strip:last-child { padding-bottom: var(--safe-area-inset-bottom); }
.navbar__item {
  flex: 0 0 58px; display: flex; flex-direction: column; align-items: center;
  gap: 2px; padding-top: 8px;
  color: var(--text-secondary);
  font-size: 10px; font-weight: 500;
}
.navbar__label { white-space: nowrap; }
.navbar__indicator {
  width: 56px; height: 30px;
  display: grid; place-items: center;
  border-radius: var(--md-radius-full);
  transition: background-color var(--motion-fade-in);
}
.navbar__item--active { color: var(--md-on-secondary-container); }
.navbar__item--active .navbar__indicator { background: var(--md-secondary-container); }

/* 降级提示条 */
.stale-strip {
  display: flex; align-items: center; gap: var(--space-2);
  padding: 4px var(--space-4);
  font-size: 11px; color: var(--warn);
  background: color-mix(in srgb, var(--warn) 8%, var(--md-surface-container-lowest));
}

/* 冷启动分段进度（S4-T07） */
.boot-screen {
  position: fixed; inset: 0; z-index: 60;
  display: grid; place-items: center;
  background: var(--md-surface, #f8fafc);
}
.boot-screen__card {
  width: min(420px, calc(100vw - 32px));
  padding: var(--space-5);
  border-radius: var(--md-radius-l, 16px);
  background: var(--md-surface-container-lowest, #fff);
  box-shadow: var(--md-elev-2, 0 8px 28px rgba(0,0,0,.12));
  display: flex; flex-direction: column; gap: var(--space-3);
}
.boot-screen__stage { margin: 0; color: var(--text-secondary); font-size: 13px; }
.boot-screen__bar { height: 8px; border-radius: 999px; background: var(--md-surface-container); overflow: hidden; }
.boot-screen__bar span { display: block; height: 100%; background: var(--md-primary); transition: width .4s ease; }
.boot-screen__steps { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--text-muted); }
.boot-screen__steps li.active { color: var(--md-primary); font-weight: 600; }
.boot-screen__steps li.done { color: var(--text-secondary); }

/* 简化导航：隐藏高级分组，只保留核心入口 */
.shell--simple-nav .rail__adv-toggle,
.shell--simple-nav .rail__item--adv { display: none; }

@media (max-width: 768px) {
  .rail { display: none; }
  .navbar { display: flex; }
  .topbar { padding: var(--safe-area-inset-top) var(--space-3) 0; }
}
@media (min-width: 769px) {
  .mobile-only { display: none !important; }
}
</style>
