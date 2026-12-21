/** 文档入库（方案 §5）：上传 / 拖拽 / 粘贴 / 分享都走同一套不可变快照口径。
 *  service → data → state；视图只读状态与动作。 */
import { api, uploadDocument } from '../sse'
import { useAsync } from './useAsync'

export interface DocumentItem {
  doc_id: string
  name: string
  sha256: string
  pages: number
  chars: number
  text_layer: boolean
  source: string
  created_at: string
}

export interface DocumentPage {
  page: number
  text: string
}

export const DOCUMENT_ACCEPT = '.pdf,.txt,.md,.html,.htm'

export function useDocuments() {
  const documents = useAsync<DocumentItem[]>([])
  const pages = useAsync<DocumentPage[]>([])
  const uploading = useAsync<DocumentItem | null>(null)

  async function refresh(): Promise<void> {
    const data = await documents.run(() => api.documents())
    if (data) documents.setData(data.documents || [])
  }

  async function upload(file: File): Promise<DocumentItem | null> {
    const result = await uploading.run(() => uploadDocument(file))
    if (result) await refresh()
    return result
  }

  async function paste(text: string, name = '粘贴.txt', source: 'paste' | 'share' = 'paste'):
    Promise<DocumentItem | null> {
    const result = await uploading.run(() => api.pasteDocument({ text, name, source }))
    if (result) await refresh()
    return result
  }

  async function loadPages(docId: string): Promise<void> {
    const data = await pages.run(() => api.documentPages(docId))
    if (data) pages.setData(data.pages || [])
  }

  return { documents, pages, uploading, refresh, upload, paste, loadPages }
}
