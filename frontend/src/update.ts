/** 应用内更新（v1.1.5）：启动自动检查 + 横幅提醒 + 一键更新。
 *
 *  - 桌面安装版 / 浏览器：后端 /api/update/*（更新源 GitHub Release，见 backend/ops/updater.py）
 *  - Android 原生壳：Capacitor 插件 AppUpdate（APK 自更新，不依赖所连后端）
 *
 * 下载与安装始终由用户点「立即更新」触发；系统要求的管理员授权（Windows UAC）
 * 与安装确认（Android 系统安装器）无法也不应绕过——这是两端"自动更新"的可达上界。
 */
import { reactive } from 'vue'
import { api } from './sse'

export interface UpdateAsset {
  name: string
  url: string
  size: number
  sha256?: string | null
}
export interface UpdateInfo {
  version: string
  title?: string
  notes?: string
  html_url?: string
  published_at?: string
  windows?: UpdateAsset | null
  android?: UpdateAsset | null
}
export type UpdateStage = 'idle' | 'downloading' | 'verifying' | 'installing' | 'restarting' | 'done' | 'failed'

/** Android 自定义更新源（GitHub API 同构镜像），留空 = 官方 api.github.com */
export const UPDATE_SOURCE_KEY = 'update_api_base'
const DISMISS_KEY = 'update_dismissed_version'
const STAGES = new Set(['idle', 'downloading', 'verifying', 'installing', 'restarting', 'done', 'failed'])
const ACTIVE_STAGES = new Set(['downloading', 'verifying', 'installing', 'restarting'])

function capacitor(): any {
  return (window as any).Capacitor
}

/** 是否运行在 Android 原生壳（Capacitor）——此时更新走原生插件而非所连后端。 */
export function isAndroidNative(): boolean {
  const cap = capacitor()
  return !!cap?.isNativePlatform?.() && cap.getPlatform?.() === 'android'
}

function nativePlugin(): any | null {
  return isAndroidNative() ? (capacitor().Plugins?.AppUpdate ?? null) : null
}

export const updateState = reactive({
  platform: (isAndroidNative() ? 'native' : 'installer') as 'native' | 'installer',
  runtime: '' as string,            // packaged（桌面安装版）| source（源码运行 / 浏览器 / Node 演示版）
  currentVersion: '',
  checked: false,                   // 本次会话已完成至少一次检查
  checking: false,
  checkedAt: '',
  info: null as UpdateInfo | null,
  hasUpdate: false,
  canApply: false,
  applyReason: '',
  warning: '',
  error: '',
  source: '',
  busy: false,
  stage: 'idle' as UpdateStage,
  progress: null as number | null,  // 0..1；null = 总量未知
  message: '',
  dismissedVersion: localStorage.getItem(DISMISS_KEY) || '',
})

export function getUpdateSource(): string {
  return (localStorage.getItem(UPDATE_SOURCE_KEY) || '').trim().replace(/\/+$/, '')
}

/** 镜像地址校验与后端同口径：外网必须 https，明文仅放行回环（本地联调）。 */
export function setUpdateSource(url: string): void {
  const clean = String(url || '').trim().replace(/\/+$/, '')
  if (clean) {
    let parsed: URL
    try { parsed = new URL(clean) } catch { throw new Error('更新源地址格式不正确') }
    const loopback = ['127.0.0.1', 'localhost', '[::1]', '10.0.2.2'].includes(parsed.hostname)
    if (parsed.protocol !== 'https:' && !(parsed.protocol === 'http:' && loopback)) {
      throw new Error('更新源必须使用 https://（仅本机地址允许 http）')
    }
  }
  if (clean) localStorage.setItem(UPDATE_SOURCE_KEY, clean)
  else localStorage.removeItem(UPDATE_SOURCE_KEY)
}

export function formatSize(bytes: number): string {
  if (!bytes || bytes < 0) return ''
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.round(bytes / 1024)} KB`
}

/** 当前平台的安装包资产（Windows 取 Setup.exe，Android 原生壳取 APK）。 */
export function platformAsset(): UpdateAsset | null {
  const info = updateState.info
  if (!info) return null
  return updateState.platform === 'native' ? (info.android ?? null) : (info.windows ?? null)
}

/** 打开发布页 / 下载页：桌面安装版经后端调系统浏览器，其余直接 window.open。 */
export async function openReleaseLink(url?: string): Promise<void> {
  const target = (url || updateState.info?.html_url || '').trim()
  if (!target) return
  const plugin = nativePlugin()
  if (plugin) {
    await plugin.openUrl({ url: target })  // 系统浏览器负责下载 APK
    return
  }
  if (updateState.runtime === 'packaged') {
    await api.updateOpen(target)
    return
  }
  window.open(target, '_blank', 'noopener')
}

function setFailed(message: string): void {
  updateState.busy = false
  updateState.stage = 'failed'
  updateState.error = message
}

export async function checkForUpdate(force = false): Promise<void> {
  if (updateState.busy || updateState.checking) return
  const plugin = nativePlugin()
  updateState.checking = true
  updateState.error = ''
  try {
    if (plugin) {
      const custom = getUpdateSource()
      const res = await plugin.check(custom ? { apiBase: custom } : {})
      if (!res?.ok) throw new Error(res?.message || '检查更新失败')
      const latest = (res.latest ?? null) as UpdateInfo | null
      Object.assign(updateState, {
        currentVersion: res.current_version || updateState.currentVersion,
        checkedAt: new Date().toISOString(),
        info: latest,
        hasUpdate: !!res.has_update,
        canApply: !!res.has_update && !!latest?.android,
        applyReason: res.has_update && !latest?.android ? '该版本未提供 Android 安装包' : '',
        warning: '',
        source: res.source || 'github',
        runtime: 'packaged',
      })
    } else {
      const res = await api.updateCheck(force)
      Object.assign(updateState, {
        currentVersion: res.current_version || updateState.currentVersion,
        checkedAt: res.checked_at || '',
        runtime: res.runtime || '',
        info: res.latest ?? null,
        hasUpdate: !!res.has_update,
        canApply: !!res.can_apply,
        applyReason: res.apply_reason || '',
        warning: res.warning || '',
        source: res.source || '',
      })
      if (res.error) updateState.error = res.error
    }
  } catch (e: any) {
    updateState.error = `检查更新失败：${e?.message || e || '未知错误'}`
    updateState.hasUpdate = false
    updateState.canApply = false
  } finally {
    updateState.checking = false
    updateState.checked = true
  }
}

const sleep = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))

/** 轮询后端安装进度，直到失败 / 进入重启（窗口随后由桌面壳关闭）。
 *  返回 'failed' | 'restarting' | 'lost'（后端中断，结果未知）| 'timeout'。 */
async function pollInstallStatus(): Promise<string> {
  let unreachable = 0
  for (let tick = 0; tick < 3600; tick++) {  // 最长约 36 分钟（慢网下载 100MB+ 安装包）
    let st: any
    try {
      st = await api.updateStatus()
      unreachable = 0
    } catch {
      // 后端可能在退出流程中；持续不可达则视为连接中断
      if (++unreachable > 20) return 'lost'
      await sleep(1000)
      continue
    }
    updateState.stage = (STAGES.has(st.state) ? st.state : 'downloading') as UpdateStage
    updateState.progress = st.total > 0 ? Math.min(st.received / st.total, 1) : null
    if (st.state === 'failed') {
      updateState.error = st.error || '更新失败'
      return 'failed'
    }
    if (st.state === 'restarting') return 'restarting'
    await sleep(600)
  }
  return 'timeout'
}

export async function applyUpdate(): Promise<void> {
  if (updateState.busy || !updateState.hasUpdate) return
  const plugin = nativePlugin()
  const asset = platformAsset()
  if (!asset) { setFailed('该版本未提供当前平台的安装包'); return }
  updateState.busy = true
  updateState.error = ''
  updateState.stage = 'downloading'
  updateState.progress = null
  updateState.message = ''
  try {
    if (plugin) {
      const listener = await plugin.addListener?.('downloadProgress', (e: any) => {
        updateState.progress = e?.total > 0 ? Math.min(e.received / e.total, 1) : null
      })
      try {
        await plugin.downloadAndInstall({
          url: asset.url, name: asset.name, sha256: asset.sha256 || undefined, size: asset.size || undefined,
        })
      } finally {
        await listener?.remove?.()
      }
      updateState.busy = false
      updateState.stage = 'done'
      updateState.progress = 1
      updateState.message = '已打开系统安装器：请确认安装，完成后重新打开应用'
    } else {
      await api.updateApply()
      const result = await pollInstallStatus()
      if (result === 'lost') setFailed('后端连接中断，更新结果未知；请重新打开应用后到设置页确认版本')
      else if (result === 'timeout') setFailed('更新耗时过长，已停止等待；安装可能仍在后台进行，请稍后重新打开应用')
      else if (result === 'failed') {
        updateState.busy = false  // error 已由轮询写入
      }
      // restarting：保持忙碌态直到窗口关闭
    }
  } catch (e: any) {
    setFailed(e?.message ? String(e.message) : '更新失败')
  }
}

/** 「稍后」：本次版本不再以横幅提醒（设置页仍可手动更新）；失败态下即关闭提示条。 */
export function dismissUpdate(): void {
  const version = updateState.info?.version || ''
  updateState.dismissedVersion = version
  updateState.stage = 'idle'
  updateState.busy = false
  if (version) localStorage.setItem(DISMISS_KEY, version)
  else localStorage.removeItem(DISMISS_KEY)
}

/** 横幅是否应显示：更新进行中、本会话更新失败，或存在未忽略的新版本。 */
export function showUpdateStrip(): boolean {
  if (updateState.busy || updateState.stage === 'failed') return true
  return updateState.hasUpdate && updateState.dismissedVersion !== updateState.info?.version
}
