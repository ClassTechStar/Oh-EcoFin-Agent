/** 主导航（模块级共享）：App 壳与分享接收等跨视图逻辑共用同一份 active 视图状态。 */
import { ref } from 'vue'

const active = ref('chat')

export function useMainNav() {
  function open(view: string): void {
    active.value = view
  }
  return { active, open }
}
