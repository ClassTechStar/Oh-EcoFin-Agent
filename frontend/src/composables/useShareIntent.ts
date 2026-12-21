/** 分享接收（方案 §5，duoduo app.dart 冷/热双路径的迁移）：
 *  - 冷启动：bootstrap() 读 getPending()；
 *  - 热启动：addListener('share') 监听新分享；
 *  - 都落到「数据 → 文档」导入页预填（文本进粘贴框，PDF 转为待上传文件）。
 *  仅 Android 原生壳存在 Capacitor.Plugins.ShareIntent；浏览器/桌面端为空操作。 */
import { ref } from 'vue'
import { useDataHubTab } from './useDataHubTab'
import { useMainNav } from './useMainNav'

export interface SharedPayload {
  kind: 'text' | 'file'
  name: string
  mime: string
  text?: string
  base64?: string
}

const sharedPayload = ref<SharedPayload | null>(null)
const sharedNotice = ref('')
let listening = false

function bridge(): any {
  return (typeof window !== 'undefined' && (window as any).Capacitor?.Plugins?.ShareIntent) || null
}

export function isShareIntentAvailable(): boolean {
  return !!bridge()
}

export function useShareIntent() {
  const { open } = useDataHubTab()
  const { open: openView } = useMainNav()

  function adopt(raw: any): void {
    if (!raw || !raw.pending) return
    if (raw.kind === 'file' && raw.mime === 'application/pdf') {
      sharedPayload.value = {
        kind: 'file', name: raw.name || '分享.pdf', mime: raw.mime, base64: raw.base64 || '',
      }
      sharedNotice.value = `已从分享接收 PDF「${sharedPayload.value.name}」，在下方确认导入`
    } else {
      const text = String(raw.text || '')
      if (!text.trim()) return
      sharedPayload.value = {
        kind: 'text', name: raw.name || '分享.txt', mime: raw.mime || 'text/plain', text,
      }
      sharedNotice.value = `已从分享载入文本（${text.length} 字），确认后点「粘贴入库」`
    }
    openView('data')
    open('documents')
  }

  function consume(): SharedPayload | null {
    const payload = sharedPayload.value
    sharedPayload.value = null
    return payload
  }

  /** 冷/热双路径入口：App 启动时调一次。 */
  async function bootstrap(): Promise<void> {
    const api = bridge()
    if (!api) return
    try {
      const res = await api.getPending?.()
      if (res?.pending && res.payload) adopt(res.payload)
    } catch { /* 壳不支持时静默降级 */ }
    if (listening) return
    listening = true
    try {
      await api.addListener?.('share', (payload: any) => adopt(payload))
    } catch { /* 旧壳无 addListener：仅冷启动路径 */ }
  }

  return { sharedPayload, sharedNotice, consume, bootstrap, adopt }
}
