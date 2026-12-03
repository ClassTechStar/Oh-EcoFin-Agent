<script setup lang="ts">
import SourceGradeBadge from './SourceGradeBadge.vue'

withDefaults(defineProps<{ compact?: boolean }>(), { compact: false })
const grades = ['L1', 'L2', 'L3', 'L4']
</script>

<template>
  <div :class="['grade-legend', { 'grade-legend--compact': compact }]" aria-label="信源等级说明">
    <span class="grade-legend__title">信源等级</span>
    <SourceGradeBadge v-for="grade in grades" :key="grade" :grade="grade" />
    <span v-if="!compact" class="grade-legend__note">L1 优先采信；L4 请交叉核实，等级不代表内容真假</span>
  </div>
</template>

<style scoped>
.grade-legend { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.grade-legend__title { font-size: 11px; color: var(--text-muted); }
.grade-legend__note { flex-basis: 100%; font-size: 11px; color: var(--text-muted); line-height: 1.5; }
.grade-legend--compact { gap: 4px; }
.grade-legend--compact .grade-legend__title { display: none; }
</style>
