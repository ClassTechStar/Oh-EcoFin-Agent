<script setup lang="ts">
/** 全局兜底页（方案 §6.4）：渲染错误白屏 → 显示错误文本 + 重试 + 导出诊断包。 */
import { ref } from 'vue'
import { api } from '../sse'
import { useToast } from '../toast'
import type { AppErrorInfo } from '../composables/useErrorBoundary'
import MdButton from './MdButton.vue'
import MdCard from './MdCard.vue'
import MdIcon from './MdIcon.vue'

const props = defineProps<{ error: AppErrorInfo }>()
const emit = defineEmits<{ (e: 'retry'): void }>()
const { show } = useToast()
const exporting = ref(false)

async function exportDiagnostics(): Promise<void> {
  exporting.value = true
  try {
    const payload: any = await api.diagnostics()
    const bundle = {
      generated_at: new Date().toISOString(),
      error: props.error,
      diagnostics: payload,
    }
    const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `oh-ecofin-error-${Date.now()}.json`
    link.click()
    URL.revokeObjectURL(url)
    show('诊断包已导出（不含密钥与对话正文）', 'success')
  } catch (e: any) {
    show(`诊断包导出失败：${e?.message || e}`, 'error')
  } finally {
    exporting.value = false
  }
}
</script>

<template>
  <div class="fallback" role="alert">
    <MdCard variant="elevated" class="fallback__card">
      <div class="fallback__head">
        <MdIcon name="warning" :size="22" />
        <h2>页面渲染出错</h2>
      </div>
      <p class="fallback__message">{{ error.message }}</p>
      <p class="fallback__meta num">来源 {{ error.source }} · {{ error.at }}</p>
      <pre v-if="error.detail" class="fallback__detail">{{ error.detail }}</pre>
      <div class="fallback__actions">
        <MdButton variant="filled" icon="refresh" @click="emit('retry')">重试</MdButton>
        <MdButton variant="outlined" icon="download" :loading="exporting" @click="exportDiagnostics">
          导出诊断包
        </MdButton>
        <MdButton variant="text" @click="location.reload()">刷新页面</MdButton>
      </div>
      <p class="fallback__hint">
        错误信息只保留在本地；导出诊断包包含版本、能力矩阵与最近失败作业，不含密钥与对话正文。
      </p>
    </MdCard>
  </div>
</template>

<style scoped>
.fallback { flex: 1; min-height: 0; display: grid; place-items: center; padding: var(--space-5); }
.fallback__card { width: min(560px, 100%); display: flex; flex-direction: column; gap: var(--space-3); }
.fallback__head { display: flex; align-items: center; gap: var(--space-2); color: var(--md-error); }
.fallback__head h2 { margin: 0; font-size: 18px; color: var(--text-primary); }
.fallback__message { margin: 0; font-size: 14px; color: var(--text-primary); word-break: break-word; }
.fallback__meta { margin: 0; font-size: 11px; color: var(--text-muted); }
.fallback__detail {
  margin: 0; padding: var(--space-2); max-height: 180px; overflow: auto;
  border-radius: var(--md-radius-s); background: var(--md-surface-container);
  font-family: var(--font-mono); font-size: 11px; color: var(--text-secondary);
  white-space: pre-wrap; word-break: break-word;
}
.fallback__actions { display: flex; flex-wrap: wrap; gap: var(--space-2); }
.fallback__hint { margin: 0; font-size: 12px; color: var(--text-muted); line-height: 1.6; }
</style>
