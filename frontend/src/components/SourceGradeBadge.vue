<script setup lang="ts">
/** 信源权威度：L1 官方/交易所强调，L4 自媒体/未识别来源弱化。 */
import { computed } from 'vue'

const props = defineProps<{ grade?: string }>()
const GRADE_LABELS: Record<string, string> = {
  L1: '官方/交易所',
  L2: '权威媒体',
  L3: '主流财经',
  L4: '自媒体/弱来源',
}
const normalized = computed(() => String(props.grade || '').trim().toUpperCase())
const valid = computed(() => !!GRADE_LABELS[normalized.value])
const label = computed(() => GRADE_LABELS[normalized.value] || '')
</script>

<template>
  <span v-if="valid" :class="['grade-badge', `grade-badge--${normalized.toLowerCase()}`]">
    <strong>{{ normalized }}</strong><span>{{ label }}</span>
  </span>
</template>

<style scoped>
.grade-badge {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 1px 8px; border-radius: var(--md-radius-full);
  border: 1px solid var(--border-subtle);
  background: var(--md-surface-container);
  color: var(--text-muted); font-size: 10.5px; line-height: 1.7;
  white-space: nowrap; vertical-align: middle;
}
.grade-badge strong { font-family: var(--font-mono); font-size: 11px; }
.grade-badge--l1 {
  border-color: color-mix(in srgb, var(--md-primary) 45%, transparent);
  background: var(--accent-50); color: var(--md-primary);
}
.grade-badge--l1 strong { font-weight: 800; }
.grade-badge--l2 { color: var(--text-secondary); }
.grade-badge--l4 { opacity: 0.62; filter: grayscale(0.35); }
</style>
