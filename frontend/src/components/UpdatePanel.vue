<script setup lang="ts">
/** 应用内更新面板（v1.1.4）：
 *  - strip：AppShell 顶栏下方的一行提醒（发现新版本 / 下载安装进度 / 失败重试）
 *  - card：设置页「版本与更新」卡片（手动检查、更新说明、打开发布页、Android 自定义更新源）
 *  状态与动作全部来自 src/update.ts（桌面走后端 /api/update/*，Android 原生壳走 AppUpdate 插件）
 */
import { computed, ref } from 'vue'
import MdCard from './MdCard.vue'
import MdButton from './MdButton.vue'
import MdIcon from './MdIcon.vue'
import MdProgress from './MdProgress.vue'
import {
  applyUpdate, checkForUpdate, dismissUpdate, formatSize, getUpdateSource, isAndroidNative,
  openReleaseLink, platformAsset, setUpdateSource, updateState,
} from '../update'
import { useToast } from '../toast'

const props = withDefaults(defineProps<{ variant?: 'strip' | 'card' }>(), { variant: 'card' })

const { show } = useToast()

const asset = computed(() => platformAsset())
const percent = computed(() => (updateState.progress == null ? null : Math.round(updateState.progress * 100)))
const working = computed(() => updateState.busy)
const failed = computed(() => updateState.stage === 'failed' && !!updateState.error)
const settled = computed(() => updateState.stage === 'done')

const STAGE_TEXT: Record<string, string> = {
  downloading: '正在下载更新',
  verifying: '正在校验安装包完整性…',
  installing: '正在启动安装程序（如出现管理员授权提示，请点「是」）…',
  restarting: '正在重新启动应用以完成更新…',
}

const stageText = computed(() => {
  const base = STAGE_TEXT[updateState.stage] || '正在更新…'
  const size = updateState.stage === 'downloading' && asset.value?.size ? formatSize(asset.value.size) : ''
  return size ? `${base}（${size}）…` : base
})

const newVersion = computed(() => (updateState.info?.version ? `v${updateState.info.version}` : '新版本'))
/** 更新说明：有新版本时展示新版本说明；已是最新时展示当前版本的发布说明；
 *  开发版高于发布版时不拿旧版说明充数 */
const showNotes = computed(() => !!updateState.info?.notes
  && (updateState.hasUpdate || updateState.info?.version === updateState.currentVersion))
const currentLabel = computed(() => (updateState.currentVersion ? `v${updateState.currentVersion}` : ''))
/** 后端返回 github:<owner/repo>，展示为「GitHub Release · owner/repo」 */
const sourceLabel = computed(() => {
  const s = updateState.source
  if (s.startsWith('github:')) return `GitHub Release · ${s.slice(7)}`
  return s ? (s === 'github' ? 'GitHub Release' : s) : 'GitHub Release'
})

const checkedLabel = computed(() => {
  if (!updateState.checkedAt) return ''
  const d = new Date(updateState.checkedAt)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`
})

const statusLine = computed(() => {
  if (updateState.checking) return '正在检查更新…'
  if (failed.value) return '更新失败'
  if (working.value) return stageText.value
  if (updateState.error) return updateState.error
  if (!updateState.checked) return '尚未检查'
  if (updateState.hasUpdate) {
    const cur = currentLabel.value ? `（当前 ${currentLabel.value}）` : ''
    return updateState.canApply ? `发现新版本 ${newVersion.value}${cur}` : `发现新版本 ${newVersion.value}${cur}，需手动安装`
  }
  return updateState.currentVersion ? '已是最新版本' : '已是最新版本（或更新源不可用）'
})

async function onCheck() {
  await checkForUpdate(true)
  if (updateState.error) show(updateState.error, 'error')
  else if (updateState.hasUpdate) show(`发现新版本 ${newVersion.value}`, 'info')
  else show('已是最新版本', 'success')
}

async function onApply() {
  await applyUpdate()
}

async function onOpen() {
  try { await openReleaseLink() } catch (e: any) { show(e?.message || '无法打开发布页', 'error') }
}

// Android 自定义更新源（留空 = 官方 GitHub）
const sourceDraft = ref(getUpdateSource())

function saveSource() {
  try {
    setUpdateSource(sourceDraft.value)
    show('更新源已保存，点击「检查更新」生效', 'success')
  } catch (e: any) {
    show(e?.message || '更新源无效', 'error')
  }
}
</script>

<template>
  <!-- 横幅：仅在需要时由 AppShell 挂载（有新版本 / 更新中 / 失败） -->
  <div v-if="variant === 'strip'" class="update-strip" :class="{ 'update-strip--failed': failed }"
       role="status" aria-live="polite">
    <!-- 进行中 -->
    <template v-if="working">
      <span class="update-strip__text"><MdIcon name="refresh" :size="15" class="spin" />{{ stageText }}</span>
      <span v-if="percent != null" class="num">{{ percent }}%</span>
      <div class="update-strip__progress">
        <MdProgress type="linear" :value="updateState.progress ?? undefined" />
      </div>
    </template>

    <!-- 失败 -->
    <template v-else-if="failed">
      <span class="update-strip__text"><MdIcon name="warning" :size="15" /></span>
      <span class="update-strip__grow update-strip__error">{{ updateState.error }}</span>
      <span class="update-strip__actions">
        <MdButton v-if="updateState.hasUpdate" variant="text" small icon="refresh" @click="onApply">重试</MdButton>
        <MdButton variant="text" small @click="dismissUpdate">关闭</MdButton>
      </span>
    </template>

    <!-- Android：系统安装器已拉起 -->
    <template v-else-if="settled">
      <span class="update-strip__text"><MdIcon name="check" :size="15" />{{ updateState.message }}</span>
      <span class="update-strip__actions">
        <MdButton variant="text" small @click="dismissUpdate">知道了</MdButton>
      </span>
    </template>

    <!-- 发现新版本 -->
    <template v-else-if="updateState.hasUpdate">
      <span class="update-strip__text"><MdIcon name="spark" :size="15" />发现新版本 {{ newVersion }}</span>
      <details v-if="updateState.info?.notes" class="update-strip__notes">
        <summary>更新说明</summary>
        <pre class="release-notes">{{ updateState.info.notes }}</pre>
      </details>
      <span class="update-strip__actions">
        <MdButton v-if="updateState.canApply" variant="filled" small icon="download" @click="onApply">立即更新</MdButton>
        <MdButton v-else variant="tonal" small icon="open-in-new" @click="onOpen">前往下载</MdButton>
        <MdButton variant="text" small @click="dismissUpdate">稍后</MdButton>
      </span>
      <p v-if="!updateState.canApply && (updateState.applyReason || updateState.warning)"
         class="update-strip__reason">{{ updateState.warning || updateState.applyReason }}</p>
    </template>
  </div>

  <!-- 设置页卡片 -->
  <MdCard v-else variant="filled" class="update-card">
    <h2>版本与更新</h2>
    <div class="field"><span>当前版本</span><strong class="num">{{ updateState.currentVersion || '—' }}</strong></div>
    <div class="field"><span>更新状态</span><strong :class="{ 'pct-up': failed }">{{ statusLine }}</strong></div>
    <div class="field"><span>更新源</span><strong>{{ sourceLabel }}</strong></div>

    <div v-if="working" class="progress-row">
      <div class="progress-row__label">
        <span>{{ stageText }}</span>
        <span v-if="percent != null" class="num">{{ percent }}%</span>
      </div>
      <MdProgress type="linear" :value="updateState.progress ?? undefined" />
    </div>

    <div class="actions">
      <MdButton variant="outlined" icon="refresh" :loading="updateState.checking"
                :disabled="working" @click="onCheck">检查更新</MdButton>
      <MdButton v-if="updateState.hasUpdate && updateState.canApply" variant="filled" icon="download"
                :disabled="working || updateState.checking" @click="onApply">立即更新</MdButton>
      <MdButton variant="text" trailing-icon="open-in-new" :disabled="working" @click="onOpen">打开发布页</MdButton>
    </div>

    <p v-if="updateState.warning" class="notice notice--warn">
      <MdIcon name="warning" :size="14" />{{ updateState.warning }}
    </p>
    <p v-else-if="updateState.hasUpdate && !updateState.canApply && updateState.applyReason" class="notice">
      <MdIcon name="info" :size="14" />{{ updateState.applyReason }}
    </p>

    <details v-if="showNotes" class="card-notes">
      <summary>{{ updateState.info?.title || newVersion }} · 更新说明</summary>
      <pre class="release-notes">{{ updateState.info?.notes }}</pre>
    </details>

    <!-- Android 原生壳：APK 自更新不依赖所连后端，更新源可换成 GitHub API 同构镜像 -->
    <template v-if="isAndroidNative()">
      <div class="field source-field"><span>自定义更新源</span></div>
      <div class="source-row">
        <input v-model="sourceDraft" class="source-input" type="url" inputmode="url"
               autocomplete="off" spellcheck="false" placeholder="留空 = https://api.github.com"
               aria-label="自定义更新源地址" />
        <MdButton variant="outlined" small @click="saveSource">保存</MdButton>
      </div>
    </template>

    <p class="hint-line">
      <template v-if="checkedLabel">上次检查 {{ checkedLabel }}。 </template>
      启动时自动检查 GitHub Release；下载并校验安装包（SHA-256）后由您确认安装。
      <template v-if="isAndroidNative()">安装包必须与本应用签名一致，系统安装器会再次请求确认。</template>
      <template v-else>Windows 安装需管理员授权（UAC），更新完成后应用自动重启。</template>
    </p>
  </MdCard>
</template>

<style scoped>
/* ---- 横幅 ---- */
.update-strip {
  flex: 0 0 auto;
  display: flex; align-items: center; flex-wrap: wrap;
  gap: 4px var(--space-3);
  padding: 6px var(--space-4);
  font-size: 12px;
  color: var(--md-on-secondary-container);
  background: var(--md-secondary-container);
  border-bottom: 1px solid var(--border-subtle);
}
.update-strip--failed { background: var(--md-error-container); color: var(--md-on-error-container); }
.update-strip__text { display: inline-flex; align-items: center; gap: 6px; min-width: 0; font-weight: 500; }
.update-strip__grow { flex: 1 1 240px; min-width: 0; font-weight: 400; }
.update-strip__error { word-break: break-word; }
.update-strip__actions {
  display: inline-flex; align-items: center; gap: var(--space-1);
  margin-left: auto; flex: 0 0 auto;
}
.update-strip__progress { flex-basis: 100%; }
.update-strip__reason { flex-basis: 100%; margin: 0; font-size: 11px; opacity: .85; }
.update-strip__notes { position: relative; font-size: 12px; }
.update-strip__notes summary { cursor: pointer; user-select: none; font-weight: 500; }
.update-strip__notes .release-notes {
  position: absolute; left: 0; top: calc(100% + 6px); z-index: 50;
  width: min(440px, 80vw); margin: 0; padding: var(--space-3);
  border-radius: var(--md-radius-m);
  background: var(--md-surface-container-lowest); color: var(--text-primary);
  box-shadow: var(--md-elev-2, 0 6px 20px rgba(0,0,0,.28));
}
.update-strip :deep(.md-btn--text) { color: inherit; }

.spin { animation: spin .9s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

/* ---- 设置页卡片（与 SettingsView 的 setting-card 同节奏） ---- */
.update-card h2 { margin: 0 0 var(--space-4); font-size: var(--type-title); }
.field {
  display: flex; align-items: center; justify-content: space-between; gap: var(--space-4);
  padding: var(--space-2) 0;
  color: var(--text-secondary); font-size: 13px;
}
.field strong { font-weight: 600; color: var(--text-primary); text-align: right; }
.field .pct-up { color: var(--md-error); }
.source-field { padding-bottom: 0; }
.hint-line { margin: var(--space-3) 0 0; color: var(--text-muted); font-size: 12px; line-height: 1.6; }
.actions { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-2); }
.progress-row { margin-top: var(--space-3); }
.progress-row__label {
  display: flex; justify-content: space-between; gap: var(--space-3);
  margin-bottom: 6px; font-size: 12px; color: var(--text-secondary);
}
.notice {
  display: flex; align-items: flex-start; gap: 6px;
  margin: var(--space-3) 0 0; padding: var(--space-2) var(--space-3);
  border-radius: var(--md-radius-m);
  font-size: 12px; line-height: 1.6;
  background: var(--md-surface-container); color: var(--text-secondary);
}
.notice--warn { background: color-mix(in srgb, var(--warn) 12%, transparent); color: var(--warn); }
.card-notes { margin-top: var(--space-3); font-size: 13px; }
.card-notes summary { cursor: pointer; user-select: none; color: var(--md-primary); font-weight: 500; }
.release-notes {
  margin: var(--space-2) 0 0; padding: var(--space-3);
  max-height: 220px; overflow: auto;
  border-radius: var(--md-radius-m);
  background: var(--md-surface-container);
  font-size: 12px; line-height: 1.6; color: var(--text-secondary);
  white-space: pre-wrap; word-break: break-word;
  font-family: inherit;
}
.source-row { display: flex; align-items: center; gap: var(--space-2); margin-top: var(--space-2); }
.source-input {
  flex: 1; min-width: 0; height: 38px; padding: 0 12px;
  border-radius: var(--md-radius-m); border: 1px solid var(--md-outline);
  background: var(--md-surface-container-lowest); color: var(--text-primary);
  font-size: 13px; font-family: monospace;
}
.source-input:focus { outline: none; border-color: var(--md-primary); }
.source-input::placeholder { color: var(--text-muted); }
</style>
