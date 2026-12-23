/** 投顾五步教程顺序与纯函数导航（PyPortfolioOpt cookbook 1–5 顺序，第二轮 §13 / §2.3#8）。 */

export interface AdvisorStep {
  step: number
  key: string
  title: string
  goal: string
  formula: string
  apiHint: string
  pitfall: string
  exercise: string
}

export const ADVISOR_FIVE_STEPS: AdvisorStep[] = [
  {
    step: 1, key: 'risk_return_model', title: '第 1 步：风险收益模型',
    goal: '先估计每只资产的预期收益 μ 与协方差矩阵 Σ（风险来源），风险模型可选样本协方差、Ledoit-Wolf 收缩或指数加权。',
    formula: 'μ_hat = 历史超额收益均值年化；Σ_hat 默认 Ledoit-Wolf 收缩（避免小样本协方差病态放大）。',
    apiHint: 'POST /api/advisor/portfolio → risk_model="ledoit_wolf"（可选样本协方差对照）',
    pitfall: '把收益率矩阵误传给吃价格序列的优化器；本项目在封装层用 _assert_prices 直接抛 TypeError 拦截。',
    exercise: '比较样本协方差与 Ledoit-Wolf 在 60 天短样本下的条件数差异，观察权重是否更分散。',
  },
  {
    step: 2, key: 'mean_variance', title: '第 2 步：均值方差',
    goal: '在预期收益与风险之间求有效前沿：最大化夏普比率或最小化波动率，理解“没有免费午餐”。',
    formula: 'max (w^T · μ) / sqrt(w^T · Σ · w)，s.t. Σ w_i = 1，0 ≤ w_i ≤ single_cap，股票总敞口 ≤ equity_cap。',
    apiHint: 'POST /api/advisor/portfolio → mode="max_sharpe" 或 mode="min_volatility"',
    pitfall: '不加约束的均值方差会给出极端集中或负权重杠杆解，必须叠加 R1–R5 权益/单票上限与合规四项。',
    exercise: '在同一价格序列上切换 max_sharpe 与 min_volatility，对比权重集中度与年化波动。',
  },
  {
    step: 3, key: 'advanced_constraints', title: '第 3 步：进阶约束与风险测度',
    goal: '把“纸面最优”改造成“可执行组合”：换手率、最大标的数、单票上限与 CVaR 尾部风险测度。',
    formula: 'Σ |w_i - w_prev_i| ≤ max_turnover（单边口径折算）；非零持仓数 ≤ max_assets；CVaR 模式最小化尾部损失期望。',
    apiHint: 'POST /api/advisor/portfolio → mode="min_turnover"（传 w_prev/max_turnover）或 mode="cvar" / "min_assets"',
    pitfall: '忽视换手与交易成本会让高频调参后的夏普全部耗在手续费上；CVaR 依赖历史尾部样本长度。',
    exercise: '给定上期权重 w_prev，对比 max_turnover=0.1 与 0.5 时的目标权重差异和预期换手。',
  },
  {
    step: 4, key: 'black_litterman', title: '第 4 步：Black-Litterman 观点融合',
    goal: '用市场均衡先验收益 Π 结合投资者观点矩阵 P、观点收益 Q 与不确定性 Ω，避免裸用历史均值 μ̂。',
    formula: '后验收益 μ_BL = [(τΣ)^(-1) + P^T Ω^(-1) P]^(-1) [(τΣ)^(-1) Π + P^T Ω^(-1) Q]，Ω 为正定对角阵。',
    apiHint: 'POST /api/advisor/portfolio → mode="bl"（或输入四 Agent/辩论共识转 BL P/Q/Ω 观点）',
    pitfall: '观点置信度 Ω 设成 0 会让模型完全无视先验；课堂辩论共识转观点时必须带“观点来自课堂辩论”标识。',
    exercise: '给沪深300设定相对强势观点并调大 view_confidences 置信度，观察 BL 权重向观点资产倾斜。',
  },
  {
    step: 5, key: 'hrp_hierarchical', title: '第 5 步：HRP / 层次风险配置',
    goal: '不依赖预期收益 μ̂，通过相关矩阵距离聚类与层次风险平价分配权重，降低矩阵求逆不稳定性。',
    formula: '距离 d_ij = sqrt(0.5 × (1 - ρ_ij)) → 层次聚类树 → 递归按簇方差倒数二分资金；可选 HERC / 风险测度族。',
    apiHint: 'POST /api/advisor/portfolio → mode="hrp" 或 mode="herc"',
    pitfall: 'HRP 不是“所有资产等权”：相关性强、波动大的簇合计权重会被压缩；聚类结果对距离度量敏感。',
    exercise: '把标的分为高相关行业组与低相关跨资产组，观察 HRP 是否给两组分配了相近总风险。',
  },
]

export function fiveStepIndex(current: number, action: 'next' | 'prev' | 'reset' = 'next'): number {
  if (action === 'reset') return 0
  if (action === 'prev') return Math.max(0, Math.min(ADVISOR_FIVE_STEPS.length - 1, current) - 1)
  return Math.min(ADVISOR_FIVE_STEPS.length - 1, Math.max(0, current) + 1)
}
