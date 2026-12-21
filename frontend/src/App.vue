<script setup lang="ts">
/** 应用根：AppShell + 十视图（mode 切换 + Page 档位过渡，无路由依赖）。
 *  聊天业务逻辑全部在 ChatView（SSE 协议不变），本文件只负责壳与导航。
 *  视图状态保活（方案 §6.3，IndexedStack 的 Web 版）：
 *  - 每个视图的 keepAlive 标记即白名单 meta（Chat 不缓存——会话状态在 useChatState 模块级 store，
 *    切视图/重挂载不丢在途流；其余视图由 <KeepAlive> 缓存，切走不丢状态）；
 *  - 只缓存「访问过」的视图，冷启动不预加载。 */
import { onMounted, ref, watch } from 'vue'
import AppShell from './layouts/AppShell.vue'
import ChatView from './views/ChatView.vue'
import DataView from './views/DataView.vue'
import DataHubView from './views/DataHubView.vue'
import ReportsView from './views/ReportsView.vue'
import AuditView from './views/AuditView.vue'
import TradingView from './views/TradingView.vue'
import AdvisorView from './views/AdvisorView.vue'
import CostView from './views/CostView.vue'
import DecisionsView from './views/DecisionsView.vue'
import SettingsView from './views/SettingsView.vue'
import MdSnackbar from './components/MdSnackbar.vue'
import ErrorFallback from './components/ErrorFallback.vue'
import { useMainNav } from './composables/useMainNav'
import { useShareIntent } from './composables/useShareIntent'
import { appError, useErrorBoundary } from './composables/useErrorBoundary'

const { active } = useMainNav()
const { bootstrap: bootstrapShare } = useShareIntent()
const { clearError } = useErrorBoundary()

interface ViewSpec {
  component: any
  keepAlive: boolean
}

/** 视图清单 + keep-alive 白名单（meta 语义；Chat 不缓存，由模块级会话 store 兜底）。 */
const VIEWS: Record<string, ViewSpec> = {
  chat: { component: ChatView, keepAlive: false },
  analysis: { component: DataView, keepAlive: true },
  data: { component: DataHubView, keepAlive: true },
  reports: { component: ReportsView, keepAlive: true },
  audit: { component: AuditView, keepAlive: true },
  trading: { component: TradingView, keepAlive: true },
  advisor: { component: AdvisorView, keepAlive: true },
  cost: { component: CostView, keepAlive: true },
  decisions: { component: DecisionsView, keepAlive: true },
  settings: { component: SettingsView, keepAlive: true },
}

/** 只有访问过的视图才进入 KeepAlive。 */
const visited = ref<string[]>(['chat'])
watch(active, (id) => {
  if (!visited.value.includes(id)) visited.value = [...visited.value, id]
})

function currentView(): ViewSpec {
  return VIEWS[active.value] || VIEWS.chat
}

function includeInCache(): string[] {
  return visited.value
    .filter(id => VIEWS[id]?.keepAlive)
    .map(id => {
      const comp: any = VIEWS[id].component
      return comp?.name || comp?.__name || ''
    })
    .filter(Boolean)
}

onMounted(() => {
  void bootstrapShare()
})
</script>

<template>
  <AppShell :active="active" @navigate="active = $event">
    <ErrorFallback v-if="appError" :error="appError" @retry="clearError" />
    <template v-else>
      <KeepAlive :include="includeInCache()">
        <component :is="currentView().component" :key="active" />
      </KeepAlive>
    </template>
  </AppShell>
  <MdSnackbar />
</template>

<style scoped>
/* 壳层样式在 AppShell 内管理 */
</style>
