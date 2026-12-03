<script setup lang="ts">
/** 工具调用时间线：折叠面板（名称/参数/耗时/结果摘要，展开看原始返回）。 */
import { computed } from 'vue'
import SourceGradeBadge from './SourceGradeBadge.vue'
import SourceGradeLegend from './SourceGradeLegend.vue'

const props = defineProps<{ tools: any[] }>()

/** 兼容后端直接下发 news/items 的工具事件；普通摘要事件不虚构新闻列表。 */
const newsItems = computed(() => {
  for (const tool of props.tools || []) {
    if (!/news|search/i.test(String(tool?.name || ''))) continue
    const raw = tool.news || tool.items || tool.result?.news || tool.result?.items
    if (Array.isArray(raw) && raw.length) {
      return raw.filter((it: any) => it && it.grade).slice(0, 8)
    }
  }
  return []
})
const hasGrades = computed(() => newsItems.value.length > 0)

function statusIcon(s: string): string {
  if (s === 'start') return '⏳'
  if (s === 'error') return '❌'
  return '✅'
}

function shortArgs(args: string): string {
  try {
    const o = JSON.parse(args)
    return Object.values(o).map(v => String(v)).join(' · ').slice(0, 60)
  } catch { return (args || '').slice(0, 60) }
}

function pretty(t: any): string {
  let text = `▶ ${t.name}(${t.args || '{}'})`
  if (t.result_digest) text += `\n◀ ${t.result_digest}`
  if (t.error) text += `\n✖ ${t.error}${t.hint ? `（${t.hint}）` : ''}`
  return text
}
</script>

<template>
  <div class="timeline">
    <details v-for="t in tools" :key="t.id + t.name" class="tool-call">
      <summary>
        <span>{{ statusIcon(t.status) }}</span>
        <strong>{{ t.name }}</strong>
        <span class="args num">{{ shortArgs(t.args) }}</span>
        <span v-if="t.requires_confirmation" class="confirm">需确认</span>
        <span v-else-if="t.side_effect && t.side_effect !== 'none'" class="effect">{{ t.side_effect }}</span>
        <span v-if="t.ms != null" class="num">{{ t.ms }}ms</span>
        <span v-if="t.cached" class="cached">缓存</span>
      </summary>
      <div class="raw">{{ pretty(t) }}</div>
    </details>
    <div v-if="hasGrades" class="news-grades">
      <SourceGradeLegend compact />
      <div v-for="(item, i) in newsItems" :key="item.url || item.title || i"
           :class="['news-grade-item', { 'news-grade-item--l4': String(item.grade).toUpperCase() === 'L4' }]">
        <SourceGradeBadge :grade="item.grade" />
        <span class="news-grade-item__title">{{ item.title || item.excerpt || '未命名新闻' }}</span>
        <span v-if="item.grade_reason || item.reason" class="news-grade-item__reason">
          {{ item.grade_reason || item.reason }}
        </span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.timeline { display: flex; flex-direction: column; gap: 2px; }
.args { color: var(--text-3); flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cached { color: var(--ok); font-size: 11px; }
.confirm { color: var(--warn); font-size: 11px; font-weight: 600; }
.effect { color: var(--text-3); font-size: 10px; text-transform: uppercase; }
.news-grades {
  display: flex; flex-direction: column; gap: 5px;
  margin: 4px 0 6px; padding: 8px 10px;
  border-radius: var(--md-radius-m); background: var(--md-surface-container-low);
}
.news-grade-item { display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap; min-width: 0; font-size: 11.5px; }
.news-grade-item__title { min-width: 0; color: var(--text-secondary); overflow-wrap: anywhere; }
.news-grade-item__reason { flex-basis: 100%; padding-left: 2px; color: var(--text-muted); font-size: 10.5px; line-height: 1.5; overflow-wrap: anywhere; }
.news-grade-item--l4 .news-grade-item__title { opacity: 0.65; }
</style>
