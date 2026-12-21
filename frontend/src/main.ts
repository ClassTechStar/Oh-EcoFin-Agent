import { createApp } from 'vue'
import App from './App.vue'
import { installErrorBoundary } from './composables/useErrorBoundary'
import './theme/tokens.css'
import './styles/base.css'

const app = createApp(App)
// 全局错误边界（方案 §6.4）：渲染错误 / window.onerror / unhandledrejection → 兜底页
installErrorBoundary(app)
app.mount('#app')
