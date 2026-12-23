/** 证据账本抽取预览（第二轮 §9.1）：状态机 pending|confirmed|rejected + 来源方法徽标。
 *  - 逐项确认 / 驳回 / 重新提交 / 字段级修改重提（修改后回到 pending 待确认）
 *  - 报告引用只认 confirmed；rejected 不可勾选收录，须先重开或修改字段为 pending。
 *  所有请求收敛在这里（service → data → state）。 */
import { ref } from 'vue'
import { api } from '../sse'
import { useAsync } from './useAsync'

export type ExtractionStatus = 'pending' | 'confirmed' | 'rejected'
export type ExtractionSourceMethod = 'llm_json' | 'text_layer' | 'ocr' | 'manual'

export interface ExtractionPoint {
  id: string
  doc_id: string
  kind: 'figure' | 'fact' | 'risk' | 'guidance'
  text: string
  value: number | null
  value_num?: number | null
  unit: string
  quote: string
  page: number
  char_start: number
  char_end: number
  status: ExtractionStatus
  source_method: ExtractionSourceMethod | string
  confidence: number
  confirmed_by: string
  confirmed_at: string
}

export interface ExtractionBlock {
  type: 'extraction'
  title: string
  doc_id: string
  sha: string
  points: {
    kind: string
    text: string
    value: number | null
    unit: string
    quote: string
    page: number
    item_id?: string
    source_method?: string
    status?: string
  }[]
}

export const KIND_LABELS: Record<string, string> = {
  figure: '数据',
  fact: '事实',
  risk: '风险',
  guidance: '指引',
}

export const STATUS_LABELS: Record<string, string> = {
  pending: '待确认',
  confirmed: '已确认',
  rejected: '已驳回',
}

export const SOURCE_METHOD_LABELS: Record<string, string> = {
  llm_json: 'LLM 严格 JSON',
  text_layer: '文本层正则',
  ocr: 'OCR 兜底（可选）',
  manual: '人工修改录入',
}

export function normalizePointStatus(status: string): ExtractionStatus {
  if (status === 'approved') return 'confirmed' // 旧版已收录状态归一
  return status === 'confirmed' || status === 'rejected' ? status : 'pending'
}

export function statusLabel(status: string): string {
  return STATUS_LABELS[normalizePointStatus(status)] || status
}

export function sourceLabel(method: string): string {
  return SOURCE_METHOD_LABELS[method] || method || '未知来源'
}

export function useExtraction() {
  const docId = ref('')
  const points = useAsync<ExtractionPoint[]>([])
  const extracting = ref(false)
  const busyId = ref('')
  const selected = ref<Record<string, boolean>>({})

  async function load(target: string): Promise<void> {
    docId.value = target
    if (!target) { points.setData([]); return }
    const data = await points.run(() => api.extractionCandidates(target))
    if (data) {
      const rows: ExtractionPoint[] = (data.points || []).map((row: any) => ({
        ...row,
        status: normalizePointStatus(String(row.status || 'pending')),
        confidence: typeof row.confidence === 'number' ? row.confidence : 0,
        source_method: row.source_method || 'llm_json',
      }))
      points.setData(rows)
      selected.value = Object.fromEntries(rows.map(row => [row.id, row.status !== 'rejected']))
    }
  }

  async function extract(target: string): Promise<void> {
    if (!target || extracting.value) return
    extracting.value = true
    try {
      await api.extractDocument(target)
      await load(target)
    } finally {
      extracting.value = false
    }
  }

  async function runBusy(pointId: string, action: () => Promise<any>): Promise<boolean> {
    busyId.value = pointId
    try {
      await action()
      await load(docId.value)
      return true
    } catch {
      return false
    } finally {
      busyId.value = ''
    }
  }

  async function edit(
    pointId: string,
    input: string | { text?: string; value?: number; unit?: string; quote?: string },
  ): Promise<boolean> {
    const body = typeof input === 'string' ? input : { ...input }
    return runBusy(pointId, () => api.editCandidate(pointId, body))
  }

  async function confirmPoint(pointId: string, actor = 'user'): Promise<boolean> {
    return runBusy(pointId, () => api.confirmCandidate(pointId, actor))
  }

  async function rejectPoint(pointId: string, actor = 'user'): Promise<boolean> {
    return runBusy(pointId, () => api.rejectCandidate(pointId, actor))
  }

  async function reopenPoint(pointId: string, actor = 'user'): Promise<boolean> {
    return runBusy(pointId, () => api.reopenCandidate(pointId, actor))
  }

  async function remove(pointId: string): Promise<boolean> {
    return runBusy(pointId, () => api.deleteCandidate(pointId))
  }

  async function reextract(pointId: string): Promise<boolean> {
    busyId.value = pointId
    try {
      await api.reextractCandidate(pointId)
      await load(docId.value)
      return true
    } catch {
      return false
    } finally {
      busyId.value = ''
    }
  }

  /** 收录到草稿：后端把所选 pending 显式确认（pending→confirmed）后产出仅含 confirmed 的块。 */
  async function approve(target: string): Promise<ExtractionBlock | null> {
    const ids = selectedIds()
    if (!ids.length) return null
    const result = await api.approveExtraction(target, ids)
    const block: ExtractionBlock = result.block
    const draftId = 'data'
    const draft = await api.reportDraft(draftId)
    const blocks = [...(draft.blocks || []), block]
    await api.saveReportDraft(draftId, {
      title: draft.title || '数据分析报告',
      subtitle: draft.subtitle || '',
      blocks,
      expected_revision: draft.revision,
    })
    await load(target)
    return block
  }

  function toggle(pointId: string, value: boolean): void {
    const row = (points.state.value.data || []).find(p => p.id === pointId)
    if (row?.status === 'rejected') {
      selected.value = { ...selected.value, [pointId]: false }
      return
    }
    selected.value = { ...selected.value, [pointId]: value }
  }

  function selectedIds(): string[] {
    return (points.state.value.data || [])
      .filter(p => selected.value[p.id] && p.status !== 'rejected')
      .map(p => p.id)
  }

  return {
    docId, points, extracting, busyId, selected, load, extract, edit,
    confirmPoint, rejectPoint, reopenPoint, remove, reextract,
    approve, toggle, selectedIds, statusLabel, sourceLabel,
  }
}
