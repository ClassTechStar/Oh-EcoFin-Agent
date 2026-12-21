/** 分层约定（方案 §10，Riverpod 三层的 Web 版）：
 *  composables/useXxx.ts 只做 service → data → state，状态一律是 AsyncValue（{status,data,error}）；
 *  视图只读状态、只调动作，禁止在视图里直接 fetch。
 *  状态更新一律返回新对象（不可变更新），不原地改引用。 */
import { ref, type Ref } from 'vue'

export type AsyncStatus = 'idle' | 'loading' | 'success' | 'error'

export interface AsyncValue<T> {
  status: AsyncStatus
  data: T | null
  error: string
}

export function useAsync<T>(initial: T | null = null) {
  const state: Ref<AsyncValue<T>> = ref({ status: 'idle', data: initial, error: '' })

  /** 跑一次异步任务：成功写 data，失败写 error（绝不静默吞错）。 */
  async function run(task: () => Promise<T>): Promise<T | null> {
    state.value = { status: 'loading', data: state.value.data, error: '' }
    try {
      const data = await task()
      state.value = { status: 'success', data, error: '' }
      return data
    } catch (e: any) {
      state.value = { status: 'error', data: null, error: String(e?.message || e) }
      return null
    }
  }

  function setData(data: T): void {
    state.value = { status: 'success', data, error: '' }
  }

  function setError(error: string): void {
    state.value = { status: 'error', data: null, error }
  }

  return { state, run, setData, setError }
}
