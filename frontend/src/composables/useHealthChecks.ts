/** 健康度检查表（方案 §7.2）：与 scripts/health.py 同一张声明式表。
 *  视图只读 state；「怎么修」由后端给出，前端不猜。 */
import { api } from '../sse'
import { useAsync } from './useAsync'

export interface HealthCheckRow {
  id: string
  label: string
  ok: boolean
  detail: string
  fix: string
}

export interface HealthChecksPayload {
  checks: HealthCheckRow[]
  passed: number
  failed: number
  total: number
  all_green: boolean
}

export function useHealthChecks() {
  const checks = useAsync<HealthChecksPayload | null>(null)

  async function refresh(): Promise<void> {
    await checks.run(() => api.healthChecks())
  }

  return { checks, refresh }
}
