/** 数据工作台页签（模块级共享）：文档页点「去抽取」时切到抽取预览页签。 */
import { ref } from 'vue'

export type DataHubTab = 'datasets' | 'catalog' | 'documents' | 'extraction'

const tab = ref<DataHubTab>('datasets')

export function useDataHubTab() {
  function open(next: DataHubTab): void {
    tab.value = next
  }
  return { tab, open }
}
