# TUTORIAL.md — 2026 Tutorial（按步骤编号）

> 本教程是 **2026 课堂编号教程**，全程零密钥、零网络、使用临时目录与 hermetic 配置，不读写生产数据或用户密钥。
> 顺序参照 PyPortfolioOpt cookbook 五步，与投顾页五步教程组件同源；可顺序执行的入门练习见 [Beginner Notebook](oh_ecofin_beginner.ipynb)。

## Step 1：风险收益模型（估计 μ 与 Σ）

- 目标：理解样本协方差与 Ledoit-Wolf 收缩的差异；标的池至少 5 只。
- 操作：在投顾页选择 R3，输入 5–6 只标的代码；或运行 `pytest tests/test_portfolio_compliance.py -q`。
- 观察：风险模型族 `ledoit_wolf` / `sample` / `shrunk_covariance` / `oracle_approximating` / `exponential` 的权重分散度差异。

## Step 2：均值方差与有效前沿

- 目标：掌握 `max_sharpe` 与 `min_volatility` 的取舍。
- 操作：参考 [优化器选择树](choosing-an-optimizer.md)，在投顾页分别选择两种 mode 并对照有效前沿点。
- 观察：没有约束的均值方差容易给出极端集中解，需叠加 R1–R5 权益/单票上限。

## Step 3：进阶约束与风险测度

- 目标：把纸面最优改造成可执行组合。
- 操作：输入 `w_prev` 与 `max_turnover`（默认 0.30）、`max_assets`；对比 `cvar` 尾部风险模式。
- 观察：换手约束会改变目标权重；`cvar` 关注极端损失而非方差，权重分布明显不同。

## Step 4：Black-Litterman 观点融合

- 目标：把多空辩论/规则基线共识转为可解释的 P / Q / Ω 输入。
- 操作：在投顾页附辩论观点或调用 `POST /api/advisor/portfolio` 传 `debate_consensus`，查看报告的「观点来自课堂辩论」标识。
- 观察：观点置信度越高，后验权重越向观点倾斜；报告必须显式声明观点来源非真实投研观点。

## Step 5：HRP / 层次风险配置

- 目标：不依赖预期收益 μ̂，用相关距离层次聚类与风险平价分配权重。
- 操作：选择 `mode="hrp"` 与 `mode="herc"` 对照；运行 `pytest tests/test_optimizer_selection.py -q`。
- 观察：HRP 并非所有资产等权，高相关簇合计权重会被压缩。

## Step 6：评测与报告（第二轮新增）

- 目标：用 purged CV / CPCV / DSR 验证过拟合风险，并产出可审计的四图报告。
- 操作：`python scripts/qrun.py --config workflow.yaml --out <临时目录>`；在投顾页生成两策略卡、消息中心与四图，导出 PPTX 并校验响应头 `X-Report-Sha256`。
- 观察：`n_trials` 必须等于真实参数网格组合数；G1–G5 与收益表述扫描任一阻断即不得导出正式文件。

## Step 7：审计与合规复盘（第二轮新增）

- 目标：理解证据账本 confirmed 规则与合规人工复核标志。
- 操作：运行 `pytest tests/test_compliance_returns.py tests/test_s8_e2e.py -q`；查看 `docs/reports/round2-s8-tests.json`。
- 观察：`needs_human_review=True` 时给出可解释原因；`execution.live_enabled=False` 始终不变。
