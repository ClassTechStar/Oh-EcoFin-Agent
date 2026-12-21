<script setup lang="ts">
/** 抽取预览页（方案 §4.3，DeckPreviewScreen 的迁移）：必经环节。
 *  - 每点显示 kind 徽标、text、quote 高亮、页码定位
 *  - 操作：编辑 text、删除、重抽该点、全部重抽
 *  - 底部：「收录 N 条到草稿」；零条不可收录
 *  抽取块只引原文（quote 逐字可回原文），不生成结论或评级。 */
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '../sse'
import { KIND_LABELS, useExtraction, type ExtractionPoint } from '../composables/useExtraction'
import { useToast } from '../toast'
import MdButton from '../components/MdButton.vue'
import MdCard from '../components/MdCard.vue'
import MdChip from '../components/MdChip.vue'
import MdEmptyState from '../components/MdEmptyState.vue'
import MdIcon from '../components/MdIcon.vue'

const { show } = useToast()
const { docId, points, extracting, busyId, selected, load, extract, edit, remove, reextract,
  approve, toggle, selectedIds } = useExtraction()

const docs = ref<any[]>([])
const editingId = ref('')
const editText = ref('')
const approving = ref(false)

const rows = computed(() => points.state.value.data || [])
const chosen = computed(() => selectedIds().length)
const canApprove = computed(() => chosen.value > 0 && !approving.value)

async function loadDocs(): Promise<void> {
  try {
    const data = await api.documents()
    docs.value = data.documents || []
  } catch { docs.value = [] }
}

async function pick(id: string): Promise<void> {
  await load(id)
}

async function runExtract(): Promise<void> {
  if (!docId.value) { show('先选择一份文档', 'info'); return }
  try {
    await extract(docId.value)
    show(`已抽取并校验 ${rows.value.length} 条候选要点（待预览确认）`)
  } catch (e: any) {
    show(`抽取失败：${e?.message || e}`, 'error')
  }
}

function startEdit(p: ExtractionPoint): void {
  editingId.value = p.id
  editText.value = p.text
}

async function commitEdit(p: ExtractionPoint): Promise<void> {
  const text = editText.value.trim()
  if (!text) { show('要点文本不能为空', 'info'); return }
  const ok = await edit(p.id, text)
  if (!ok) { show('保存失败，请重试', 'error'); return }
  editingId.value = ''
}

async function onDelete(p: ExtractionPoint): Promise<void> {
  if (!(await remove(p.id))) { show('删除失败，请重试', 'error'); return }
  show('已删除该要点')
}

async function onReextract(p: ExtractionPoint): Promise<void> {
  const ok = await reextract(p.id)
  show(ok ? '已重抽该要点' : '重抽没有得到可替换的新要点（原候选保留）', ok ? 'success' : 'info')
}

async function onApprove(): Promise<void> {
  if (!canApprove.value) { show('零条不可收录：先至少保留一条通过校验的要点', 'info'); return }
  approving.value = true
  try {
    const block = await approve(docId.value)
    show(block ? `已收录 ${block.points.length} 条到报告草稿` : '无可收录的要点', 'success')
  } catch (e: any) {
    show(`收录失败：${e?.message || e}`, 'error')
  } finally {
    approving.value = false
  }
}

/** quote 高亮：把命中的原文片段标成 <mark>；先转义再拼接，无 XSS 面。 */
function highlight(text: string): string {
  const escaped = String(text || '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  return escaped.replace(/([^\n]+)/g, '<mark>$1</mark>')
}

watch(docs, (list) => {
  if (!docId.value && list.length) void load(list[0].doc_id)
})

onMounted(async () => {
  await loadDocs()
  if (!docs.value.length) return
  if (!docId.value) await load(docs.value[0].doc_id)
})
</script>

<template>
  <div class="extraction">
    <div class="intro">
      <div>
        <h2>抽取预览</h2>
        <p class="muted">
          研报/公告 → 带原文定位的要点块。每个要点必须能在原文逐字定位；预览确认后才可收录到草稿。
        </p>
      </div>
      <div class="intro__actions">
        <select v-model="docId" class="doc-select" aria-label="选择文档"
                @change="pick(docId)">
          <option v-if="!docs.length" value="">（还没有文档）</option>
          <option v-for="d in docs" :key="d.doc_id" :value="d.doc_id">
            {{ d.name }} · {{ d.pages }} 页
          </option>
        </select>
        <MdButton variant="filled" icon="spark" small :loading="extracting"
                  :disabled="!docId" @click="runExtract">
          {{ rows.length ? '全部重抽' : '抽取要点' }}
        </MdButton>
      </div>
    </div>

    <div v-if="points.state.value.status === 'loading' && !rows.length" class="skeleton" style="height: 140px" />
    <MdEmptyState v-else-if="!docId" icon="report" title="先导入一份文档"
                  description="到「数据 → 文档」上传 PDF/TXT/MD/HTML，或直接粘贴研报正文" />
    <MdEmptyState v-else-if="!rows.length" icon="spark" title="还没有抽取结果"
                  description="点「抽取要点」：模型按严格 JSON 返回要点，规则校验丢弃定位不到 / 数值不符 / 命中禁语的点" />

    <div v-else class="point-list">
      <MdCard v-for="p in rows" :key="p.id" variant="outlined" class="point-card">
        <div class="point-head">
          <label class="point-check">
            <input type="checkbox" :checked="!!selected[p.id]"
                   :aria-label="`选择要点：${p.text}`"
                   @change="toggle(p.id, ($event.target as HTMLInputElement).checked)" />
          </label>
          <span :class="['kind', `kind-${p.kind}`]">{{ KIND_LABELS[p.kind] || p.kind }}</span>
          <template v-if="editingId === p.id">
            <input v-model="editText" class="point-input" aria-label="编辑要点文本"
                   @keyup.enter="commitEdit(p)" />
          </template>
          <span v-else class="point-text">{{ p.text }}</span>
          <span v-if="p.value !== null && p.value !== undefined" class="point-value num">
            {{ p.value }}{{ p.unit }}
          </span>
          <span class="point-loc num">
            <MdIcon name="info" :size="13" /> 第 {{ p.page }} 页 · 字符 {{ p.char_start }}–{{ p.char_end }}
          </span>
        </div>
        <blockquote class="point-quote" v-html="highlight(p.quote)" />
        <div class="point-actions">
          <template v-if="editingId === p.id">
            <MdButton variant="filled" small :disabled="busyId === p.id" @click="commitEdit(p)">保存</MdButton>
            <MdButton variant="text" small @click="editingId = ''">取消</MdButton>
          </template>
          <template v-else>
            <MdButton variant="outlined" small :disabled="busyId === p.id" @click="startEdit(p)">编辑</MdButton>
            <MdButton variant="outlined" small :disabled="busyId === p.id" @click="onReextract(p)">重抽该点</MdButton>
            <MdButton variant="text" small :disabled="busyId === p.id" @click="onDelete(p)">删除</MdButton>
          </template>
          <MdChip v-if="p.status === 'approved'" icon="check">已收录</MdChip>
        </div>
      </MdCard>
    </div>

    <footer v-if="rows.length" class="approve-bar">
      <span class="approve-bar__count num">已选 {{ chosen }} / {{ rows.length }} 条</span>
      <MdButton variant="filled" hard icon="check" :disabled="!canApprove" :loading="approving"
                @click="onApprove">
        收录 {{ chosen }} 条到草稿
      </MdButton>
    </footer>
  </div>
</template>

<style scoped>
.extraction {
  flex: 1; min-height: 0; overflow-y: auto;
  padding: var(--space-4) var(--space-5) var(--space-6);
  display: flex; flex-direction: column; gap: var(--space-3);
}
.intro { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap; }
.intro h2 { margin: 0 0 4px; font-size: 18px; }
.intro p { margin: 0; font-size: 12px; }
.intro__actions { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
.muted { color: var(--text-muted); font-size: 12px; }
.doc-select {
  height: 36px; padding: 0 10px; border-radius: var(--md-radius-m);
  border: 1px solid var(--md-outline); background: var(--md-surface-container-lowest);
  color: var(--text-primary); font-size: 13px; max-width: 260px;
}
.point-list { display: flex; flex-direction: column; gap: var(--space-3); }
.point-card { display: flex; flex-direction: column; gap: var(--space-2); }
.point-head { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
.point-check { display: inline-flex; align-items: center; }
.kind {
  padding: 1px 8px; border-radius: var(--md-radius-full);
  font-size: 11px; font-weight: 700;
  background: var(--md-surface-container); color: var(--text-secondary);
}
.kind-figure { background: var(--accent-50); color: var(--accent-dark); }
.kind-risk { background: color-mix(in srgb, var(--md-error) 14%, transparent); color: var(--md-error); }
.point-text { font-weight: 600; font-size: 14px; color: var(--text-primary); }
.point-value { color: var(--accent-dark); font-weight: 700; }
.point-loc { margin-left: auto; display: inline-flex; align-items: center; gap: 4px; font-size: 11px; color: var(--text-muted); }
.point-quote {
  margin: 0; padding: 8px 10px; border-left: 3px solid var(--md-primary);
  background: var(--md-surface-container); border-radius: var(--md-radius-s);
  font-family: var(--font-mono); font-size: 12px; white-space: pre-wrap; word-break: break-word;
  color: var(--text-secondary);
}
.point-quote :deep(mark) { background: color-mix(in srgb, var(--md-primary) 22%, transparent); color: var(--text-primary); }
.point-input {
  flex: 1; min-width: 160px; height: 34px; padding: 0 10px;
  border-radius: var(--md-radius-m); border: 1px solid var(--md-primary);
  background: var(--md-surface-container-lowest); color: var(--text-primary); font-size: 13px;
}
.point-actions { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
.approve-bar {
  position: sticky; bottom: 0; display: flex; align-items: center; justify-content: space-between;
  gap: var(--space-3); padding: var(--space-2) var(--space-3);
  background: var(--md-surface-container-lowest); border-top: 1px solid var(--border-subtle);
  border-radius: var(--md-radius-m);
}
.approve-bar__count { font-size: 12px; color: var(--text-secondary); }
.skeleton { border-radius: var(--md-radius-l); background: var(--md-surface-container); animation: pulse 1.4s ease-in-out infinite; }
@keyframes pulse { 0%, 100% { opacity: 0.55; } 50% { opacity: 0.9; } }
@media (max-width: 768px) {
  .extraction { padding: var(--space-3); }
  .point-loc { margin-left: 0; }
}
</style>
