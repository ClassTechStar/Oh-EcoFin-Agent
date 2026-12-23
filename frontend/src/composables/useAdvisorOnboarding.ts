/** 投顾首次进入测评向导自动展开判定纯函数（第二轮 §13 / §2.12#1「注册即测评」无账号适配）。 */

export const ASSESSED_STORAGE_KEY = 'oh_ecofin_risk_assessed'

export function shouldAutoOpenRiskWizard(
  hasServerSavedProfile: boolean,
  localAssessedFlag: string | null,
  currentAssessmentPresent: boolean,
): boolean {
  if (hasServerSavedProfile || currentAssessmentPresent) return false
  return localAssessedFlag !== '1'
}

export function normalizeRiskLevel(level: any): 'R1' | 'R2' | 'R3' | 'R4' | 'R5' {
  const v = String(level || '').toUpperCase()
  return (['R1', 'R2', 'R3', 'R4', 'R5'] as const).includes(v as any)
    ? (v as 'R1' | 'R2' | 'R3' | 'R4' | 'R5')
    : 'R3'
}

export interface SignalItemView {
  signal_id: string
  title: string
  content: string
  created_at: string
  is_read: boolean
  simulation_tag: string
  badgeText: string
}

export function normalizeSignalItems(items: any[]): SignalItemView[] {
  if (!Array.isArray(items)) return []
  return items.map(it => ({
    signal_id: String(it?.signal_id || ''),
    title: String(it?.title || '教学模拟信号'),
    content: String(it?.content || ''),
    created_at: String(it?.created_at || ''),
    is_read: Boolean(it?.is_read),
    simulation_tag: String(it?.simulation_tag || '教学模拟，非交易指令'),
    badgeText: it?.is_read ? '已读' : '未读',
  }))
}
