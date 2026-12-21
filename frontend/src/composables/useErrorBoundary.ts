/** 全局错误边界（方案 §6.4）：Vue 渲染错误 + window.onerror + unhandledrejection
 *  统一收敛到 appError，由 ErrorFallback.vue 呈现（错误文本 + 重试 + 导出诊断包），
 *  替代「渲染错误 → 白屏」。错误信息只显示在本地，不上报。 */
import { ref, type Ref } from 'vue'

export interface AppErrorInfo {
  message: string
  detail: string
  source: string
  at: string
}

export const appError: Ref<AppErrorInfo | null> = ref(null)

let installed = false

function describe(err: unknown): { message: string; detail: string } {
  const e: any = err
  const message = e?.message ? String(e.message) : String(err ?? '未知错误')
  const detail = e?.stack ? String(e.stack).slice(0, 1500) : ''
  return { message, detail }
}

function record(source: string, err: unknown): void {
  const { message, detail } = describe(err)
  appError.value = {
    message,
    detail,
    source,
    at: new Date().toISOString(),
  }
  // 保留控制台堆栈，便于开发者定位
  console.error(`[error-boundary:${source}]`, err)
}

/** 安装全局兜底（main.ts 在 mount 前调用一次）。 */
export function installErrorBoundary(app: any): void {
  if (installed) return
  installed = true
  app.config.errorHandler = (err: unknown, _instance: unknown, info: string) => {
    record(`vue:${info}`, err)
  }
  window.addEventListener('error', (event) => {
    record('window.onerror', event.error ?? event.message)
  })
  window.addEventListener('unhandledrejection', (event) => {
    record('unhandledrejection', event.reason)
  })
}

export function useErrorBoundary() {
  return {
    clearError: (): void => { appError.value = null },
    recordError: record,
  }
}
