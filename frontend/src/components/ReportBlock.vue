<script setup lang="ts">
/** 报告块渲染分发（方案 §10）：按 block.type 分发 analysis / sql / text / extraction。
 *  新增块类型不改其它块；抽取块显示为「引用卡」：quote 等宽字体 + 页码徽标 + 「查看原文」。 */
import { ref } from 'vue'
import { api } from '../sse'
import MdChip from './MdChip.vue'
import MdButton from './MdButton.vue'

interface ExtractionPointItem {
  kind: string
  text: string
  value: number | null
  unit: string
  quote: string
  page: number
}

const props = defineProps<{ block: any }>()

const KIND_LABELS: Record<string, string> = {
  figure: '数据', fact: '事实', risk: '风险', guidance: '指引',
}

const expandedId = ref('')
const pageTexts = ref<Record<string, Record<number, string>>>({})
const loadingDoc = ref('')

async function toggleSource(docId: string, page: number): Promise<void> {
  const key = `${docId}#${page}`
  if (expandedId.value === key) { expandedId.value = ''; return }
  expandedId.value = key
  if (pageTexts.value[key]) return
  loadingDoc.value = docId
  try {
    const data = await api.documentPages(docId)
    const pages: Record<number, string> = {}
    for (const item of data.pages || []) pages[item.page] = item.text
    pageTexts.value = { ...pageTexts.value, [key]: pages }
  } catch {
    pageTexts.value = { ...pageTexts.value, [key]: {} }
  } finally {
    loadingDoc.value = ''
  }
}

function pageText(docId: string, page: number): string {
  return pageTexts.value[`${docId}#${page}`]?.[page] || ''
}

function cell(v: any): string {
  if (v === null || v === undefined || v === '') return '—'
  return typeof v === 'number' ? String(v) : String(v)
}

function points(): ExtractionPointItem[] {
  return props.block?.points || []
}
</script>

<template>
  <!-- text -->
  <p v-if="block.type === 'text'" class="block-text">{{ block.text }}</p>

  <!-- sql -->
  <div v-else-if="block.type === 'sql'" class="block-table-wrap">
    <table class="block-table">
      <thead><tr><th v-for="c in block.columns" :key="c">{{ c }}</th></tr></thead>
      <tbody>
        <tr v-for="(row, ri) in block.rows" :key="ri">
          <td v-for="(v, ci) in row" :key="ci">{{ cell(v) }}</td>
        </tr>
      </tbody>
    </table>
  </div>

  <!-- extraction：引用卡 -->
  <div v-else-if="block.type === 'extraction'" class="quotes">
    <div v-for="(p, i) in points()" :key="i" class="quote-card">
      <div class="quote-head">
        <MdChip :icon="p.kind === 'risk' ? 'warning' : 'check'">{{ KIND_LABELS[p.kind] || p.kind }}</MdChip>
        <strong class="quote-text">{{ p.text }}</strong>
        <span v-if="p.value !== null && p.value !== undefined" class="quote-value num">
          {{ p.value }}{{ p.unit }}
        </span>
        <span class="page-badge num">第 {{ p.page }} 页</span>
      </div>
      <blockquote class="quote-raw">{{ p.quote }}</blockquote>
      <div class="quote-foot">
        <MdButton variant="text" small :loading="loadingDoc === block.doc_id"
                  @click="toggleSource(block.doc_id, p.page)">
          {{ expandedId === `${block.doc_id}#${p.page}` ? '收起原文' : '查看原文' }}
        </MdButton>
        <span v-if="block.sha" class="muted num">sha {{ String(block.sha).slice(0, 12) }}…</span>
      </div>
      <pre v-if="expandedId === `${block.doc_id}#${p.page}`" class="source-text">{{
        pageText(block.doc_id, p.page) || '（原文加载中或文档已移除）'
      }}</pre>
    </div>
  </div>

  <!-- analysis / portfolio（含表格与观点提示） -->
  <div v-else-if="block.data?.table" class="block-table-wrap">
    <table class="block-table">
      <thead><tr><th v-for="c in block.data.table.columns" :key="c">{{ c }}</th></tr></thead>
      <tbody>
        <tr v-for="(row, ri) in block.data.table.rows" :key="ri">
          <td v-for="(v, ci) in row" :key="ci">{{ cell(v) }}</td>
        </tr>
      </tbody>
    </table>
    <p v-if="block.type === 'portfolio' && block.views_disclaimer" class="views-note">{{ block.views_disclaimer }}</p>
  </div>
</template>

<style scoped>
.block-text { margin: 0; white-space: pre-wrap; line-height: 1.7; font-size: 13px; color: var(--text-primary); }
.views-note { margin: 8px 0 0; font-size: 12px; color: var(--md-error); font-weight: 600; }
.block-table-wrap { overflow: auto; max-height: 420px; }
.block-table { border-collapse: collapse; width: 100%; font-size: 12px; }
.block-table th, .block-table td { border-bottom: 1px solid var(--border-subtle); padding: 6px 8px; text-align: left; white-space: nowrap; }
.block-table th { color: var(--text-muted); font-weight: 600; }
.quotes { display: flex; flex-direction: column; gap: var(--space-2); }
.quote-card {
  display: flex; flex-direction: column; gap: 6px;
  padding: var(--space-2) var(--space-3); border-radius: var(--md-radius-m);
  border: 1px solid var(--border-subtle); background: var(--md-surface-container-lowest);
}
.quote-head { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
.quote-text { font-size: 13px; color: var(--text-primary); }
.quote-value { color: var(--accent-dark); font-weight: 700; }
.page-badge {
  margin-left: auto; padding: 1px 8px; border-radius: var(--md-radius-full);
  background: var(--md-tertiary); color: var(--md-on-tertiary); font-size: 11px; font-weight: 600;
}
.quote-raw {
  margin: 0; padding: 6px 10px; border-left: 3px solid var(--md-primary);
  background: var(--md-surface-container); border-radius: var(--md-radius-s);
  font-family: var(--font-mono); font-size: 12px; white-space: pre-wrap; word-break: break-word;
  color: var(--text-secondary);
}
.quote-foot { display: flex; align-items: center; gap: var(--space-2); }
.muted { color: var(--text-muted); font-size: 11px; }
.source-text {
  margin: 0; padding: 8px 10px; max-height: 240px; overflow: auto;
  background: var(--md-surface-container); border-radius: var(--md-radius-s);
  font-family: var(--font-mono); font-size: 12px; white-space: pre-wrap; word-break: break-word;
  color: var(--text-secondary);
}
</style>
