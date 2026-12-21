<script setup lang="ts">
/** 文档入库（方案 §5）：上传 / 拖拽 / 粘贴三种入口，同一套不可变快照口径。
 *  - 上传：文件选择（浏览器/桌面/安卓通用）
 *  - 拖拽：把文件拖进本面板（桌面）
 *  - 粘贴：剪贴板文本直接入库（桌面/浏览器）
 *  PDF 只走文本层：扫描件会被诚实拒绝，不做 OCR。 */
import { onMounted, ref, watch } from 'vue'
import { useDocuments, DOCUMENT_ACCEPT, type DocumentItem } from '../composables/useDocuments'
import { useDataHubTab } from '../composables/useDataHubTab'
import { useShareIntent, type SharedPayload } from '../composables/useShareIntent'
import { useToast } from '../toast'
import MdButton from '../components/MdButton.vue'
import MdCard from '../components/MdCard.vue'
import MdEmptyState from '../components/MdEmptyState.vue'
import MdIcon from '../components/MdIcon.vue'
import MdTextField from '../components/MdTextField.vue'

const { show } = useToast()
const { documents, pages, uploading, refresh, upload, paste, loadPages } = useDocuments()
const { open } = useDataHubTab()
const { sharedPayload, sharedNotice, consume } = useShareIntent()

const fileInput = ref<HTMLInputElement | null>(null)
const dragging = ref(false)
const pasteText = ref('')
const openedDocId = ref('')
const shared = ref<SharedPayload | null>(null)
const sharedFile = ref<File | null>(null)
const list = () => documents.state.value.data || []
const pageList = () => pages.state.value.data || []
const busy = () => uploading.state.value.status === 'loading'

/** 分享接收（方案 §5）：文本预填粘贴框，PDF 转成待上传文件，用户确认后走同一导入通道。 */
function applyShared(payload: SharedPayload): void {
  shared.value = payload
  if (payload.kind === 'file' && payload.base64) {
    const binary = atob(payload.base64)
    const bytes = new Uint8Array(binary.length)
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i)
    sharedFile.value = new File([bytes], payload.name, { type: payload.mime || 'application/pdf' })
  } else if (payload.kind === 'text') {
    pasteText.value = payload.text || ''
  }
}

watch(sharedPayload, (payload) => {
  if (!payload) return
  const taken = consume()
  if (taken) applyShared(taken)
}, { immediate: true })

async function importSharedFile(): Promise<void> {
  if (!sharedFile.value) return
  await importFile(sharedFile.value)
  dismissShared()
}

function dismissShared(): void {
  shared.value = null
  sharedFile.value = null
}

onMounted(refresh)

async function onFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  await importFile(file)
  input.value = ''
}

async function importFile(file: File) {
  const result = await upload(file)
  if (!result) { show(uploading.state.value.error || '导入失败', 'error'); return }
  show(`已入库 ${result.name}（${result.pages} 页 · sha ${String(result.sha256).slice(0, 12)}…）`)
}

async function onDrop(event: DragEvent) {
  dragging.value = false
  const file = event.dataTransfer?.files?.[0]
  if (file) await importFile(file)
}

async function importPasted() {
  const text = pasteText.value.trim()
  if (!text) { show('先粘贴研报/公告正文', 'info'); return }
  const result = await paste(text)
  if (!result) { show(uploading.state.value.error || '粘贴导入失败', 'error'); return }
  pasteText.value = ''
  show(`粘贴内容已入库（${result.pages} 页）`)
}

async function togglePages(item: DocumentItem) {
  if (openedDocId.value === item.doc_id) { openedDocId.value = ''; return }
  openedDocId.value = item.doc_id
  await loadPages(item.doc_id)
}

function toExtraction(item: DocumentItem) {
  openedDocId.value = item.doc_id
  open('extraction')
}
</script>

<template>
  <div class="documents" @dragover.prevent="dragging = true"
       @dragleave.prevent="dragging = false" @drop.prevent="onDrop">
    <div class="intro">
      <div>
        <h2>文档</h2>
        <p class="muted">
          PDF / TXT / MD / HTML → 不可变快照 + sha256；文本按页保存，供抽取块定位原文。
          扫描件（无文本层）暂不支持，不做 OCR。
        </p>
      </div>
      <MdButton icon="plus" small :loading="busy()" @click="fileInput?.click()">导入文档</MdButton>
      <input ref="fileInput" type="file" :accept="DOCUMENT_ACCEPT" hidden @change="onFile" />
    </div>

    <div :class="['dropzone', { 'dropzone--active': dragging }]">
      <MdIcon name="plus" :size="18" />
      <span>把文件拖到这里，或粘贴正文到下方</span>
    </div>

    <!-- 分享接收预填（方案 §5）：Android 分享 / 桌面粘贴后的确认区 -->
    <MdCard v-if="shared" variant="outlined" class="share-card">
      <div class="share-card__row">
        <MdIcon name="link" :size="18" />
        <span>{{ sharedNotice || `已从分享接入：${shared.name}` }}</span>
      </div>
      <div class="chips-row">
        <MdButton v-if="sharedFile" variant="filled" icon="plus" small :loading="busy()"
                  @click="importSharedFile">导入 {{ shared.name }}</MdButton>
        <span v-else class="muted">文本已预填到下方输入框，确认后点「粘贴入库」</span>
        <MdButton variant="text" small @click="dismissShared">忽略</MdButton>
      </div>
    </MdCard>

    <MdCard variant="filled" class="paste-card">
      <MdTextField v-model="pasteText" multiline :rows="3" label="粘贴文本"
                   placeholder="粘贴研报/公告正文（不可信输入，仅作为资料抽取）" />
      <div class="chips-row">
        <MdButton variant="tonal" icon="plus" small :loading="busy()" @click="importPasted">
          粘贴入库
        </MdButton>
      </div>
    </MdCard>

    <div v-if="documents.state.value.status === 'loading' && !list().length" class="skeleton" style="height: 120px" />
    <MdEmptyState v-else-if="!list().length" icon="report" title="还没有文档"
                  description="上传 PDF/TXT/MD/HTML，或粘贴正文；入库后可抽取带定位证据的要点块" />

    <div v-else class="doc-list">
      <MdCard v-for="item in list()" :key="item.doc_id" variant="elevated" class="doc-item">
        <div class="doc-head">
          <div class="doc-title">
            <MdIcon name="report" :size="20" />
            <div>
              <h3>{{ item.name }}</h3>
              <p class="muted num">{{ item.doc_id }} · {{ item.pages }} 页 · {{ item.chars }} 字</p>
            </div>
          </div>
          <div class="doc-meta">
            <span class="chip">来源 {{ item.source }}</span>
            <span class="chip num">sha {{ item.sha256.slice(0, 12) }}…</span>
          </div>
        </div>
        <div class="doc-actions">
          <MdButton variant="outlined" icon="info" small @click="togglePages(item)">
            {{ openedDocId === item.doc_id ? '收起原文' : '查看原文' }}
          </MdButton>
          <MdButton variant="tonal" icon="spark" small @click="toExtraction(item)">去抽取</MdButton>
        </div>
        <div v-if="openedDocId === item.doc_id && pageList().length" class="doc-pages">
          <div v-for="page in pageList()" :key="page.page" class="doc-page">
            <span class="doc-page__no num">P{{ page.page }}</span>
            <pre class="doc-page__text">{{ page.text }}</pre>
          </div>
        </div>
      </MdCard>
    </div>
  </div>
</template>

<style scoped>
.documents {
  flex: 1; min-height: 0; overflow-y: auto;
  padding: var(--space-4) var(--space-5) var(--space-6);
  display: flex; flex-direction: column; gap: var(--space-3);
}
.intro { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-3); }
.intro h2 { margin: 0 0 4px; font-size: 18px; }
.intro p { margin: 0; font-size: 12px; }
.muted { color: var(--text-muted); font-size: 12px; }
.dropzone {
  display: flex; align-items: center; justify-content: center; gap: var(--space-2);
  padding: var(--space-4); border-radius: var(--md-radius-l);
  border: 1px dashed var(--md-outline); color: var(--text-muted); font-size: 13px;
  transition: background-color var(--motion-fade-in), border-color var(--motion-fade-in);
}
.dropzone--active { border-color: var(--md-primary); background: var(--accent-50); color: var(--md-primary); }
.share-card { display: flex; flex-direction: column; gap: var(--space-2); border-left: 3px solid var(--md-primary); }
.share-card__row { display: flex; align-items: center; gap: var(--space-2); font-size: 13px; color: var(--text-primary); }
.paste-card { display: flex; flex-direction: column; gap: var(--space-2); }
.chips-row { display: flex; gap: var(--space-2); }
.doc-list { display: flex; flex-direction: column; gap: var(--space-3); }
.doc-item { display: flex; flex-direction: column; gap: var(--space-3); }
.doc-head { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-3); }
.doc-title { display: flex; align-items: flex-start; gap: var(--space-2); color: var(--md-primary); }
.doc-title h3 { margin: 0 0 2px; font-size: 15px; color: var(--text-primary); }
.doc-title p { margin: 0; }
.doc-meta { display: flex; gap: var(--space-2); flex-wrap: wrap; justify-content: flex-end; }
.chip {
  display: inline-flex; align-items: center; padding: 3px 10px;
  border-radius: var(--md-radius-full); background: var(--md-surface-container);
  color: var(--text-secondary); font-size: 11px;
}
.doc-actions { display: flex; gap: var(--space-2); flex-wrap: wrap; }
.doc-pages { display: flex; flex-direction: column; gap: var(--space-2); border-top: 1px solid var(--border-subtle); padding-top: var(--space-2); }
.doc-page { display: flex; gap: var(--space-2); align-items: flex-start; }
.doc-page__no { flex: 0 0 34px; color: var(--text-muted); font-size: 11px; padding-top: 2px; }
.doc-page__text {
  margin: 0; flex: 1; white-space: pre-wrap; word-break: break-word;
  font-family: var(--font-mono); font-size: 12px; color: var(--text-secondary);
  max-height: 220px; overflow: auto;
}
.skeleton { border-radius: var(--md-radius-l); background: var(--md-surface-container); animation: pulse 1.4s ease-in-out infinite; }
@keyframes pulse { 0%, 100% { opacity: 0.55; } 50% { opacity: 0.9; } }
@media (max-width: 768px) {
  .documents { padding: var(--space-3); }
  .doc-head { flex-direction: column; }
  .doc-meta { justify-content: flex-start; }
}
</style>
