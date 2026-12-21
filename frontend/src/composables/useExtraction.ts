/** 抽取块（方案 §4）：文档 → 抽取 → 预览（编辑/删除/重抽）→ 收录到报告草稿。
 *  预览是必经环节：零条不可收录；所有请求收敛在这里（service → data → state）。 */
import { ref } from 'vue'
import { api } from '../sse'
import { useAsync } from './useAsync'

export interface ExtractionPoint {
  id: string
  doc_id: string
  kind: 'figure' | 'fact' | 'risk' | 'guidance'
  text: string
  value: number | null
  unit: string
  quote: string
  page: number
  char_start: number
  char_end: number
  status: 'pending' | 'approved'
}

export interface ExtractionBlock {
  type: 'extraction'
  title: string
  doc_id: string
  sha: string
  points: { kind: string; text: string; value: number | null; unit: string; quote: string; page: number }[]
}

export const KIND_LABELS: Record<string, string> = {
  figure: '数据',
  fact: '事实',
  risk: '风险',
  guidance: '指引',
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
      const rows: ExtractionPoint[] = data.points || []
      points.setData(rows)
      selected.value = Object.fromEntries(rows.map(row => [row.id, row.status !== 'approved']))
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

  async function edit(pointId: string, text: string): Promise<boolean> {
    busyId.value = pointId
    try {
      await api.editCandidate(pointId, text)
      await load(docId.value)
      return true
    } catch {
      return false
    } finally {
      busyId.value = ''
    }
  }

  async function remove(pointId: string): Promise<boolean> {
    busyId.value = pointId
    try {
      await api.deleteCandidate(pointId)
      await load(docId.value)
      return true
    } catch {
      return false
    } finally {
      busyId.value = ''
    }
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

  /** 收录到草稿：追加为报告草稿的 extraction 块（零条在调用方拦截）。 */
  async function approve(target: string): Promise<ExtractionBlock | null> {
    const ids = (points.state.value.data || []).filter(p => selected.value[p.id]).map(p => p.id)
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
    selected.value = { ...selected.value, [pointId]: value }
  }

  function selectedIds(): string[] {
    return (points.state.value.data || []).filter(p => selected.value[p.id]).map(p => p.id)
  }

  return { docId, points, extracting, busyId, selected, load, extract, edit, remove, reextract,
    approve, toggle, selectedIds }
}
