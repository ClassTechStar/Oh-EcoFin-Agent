# USE_CASES.md — 教学使用场景（第二轮 §14）

> 所有场景均为**课程演示**，不构成任何投资建议；无密钥即可运行确定性规则基线与 DEMO 卡带。
> 五档场景配置由 `backend/scenarios.py::PROFILES` 与 `scripts/verify_scenarios.py` 金样守护。

## 1. 课堂投影（classroom）

- **目标**：大字号、隐藏成本、固定种子样本，便于板书对照。
- **入口**：选择 `classroom` 场景 → 设置 `app.demo_mode=True`、`ui.elder_mode=True`、`ui.hide_cost=True`、`eval.fixed_seed=42`。
- **演示路径**：5 题风险测评 → 容量护栏 → 两策略推荐卡 → 回测四图 → PPTX 导出。

## 2. 个人研究（research）

- **目标**：真实 Key + 成本守护，证据预算、Lessons 可见、报告不可变；开启 CPCV/DSR/IC 衰减/换手元数据。
- **入口**：选择 `research` 场景，配置云厂商预设密钥；`execution.live_enabled` 仍为 False。
- **演示路径**：`python scripts/qrun.py --config workflow.yaml --out <临时目录>` → 检查 `train/trade/test` 产物与 `qrun_result.json` 中的 `psr`/`dsr`/`n_trials`/`oos_sharpe_ci`。

## 3. 离线断网（offline）

- **目标**：禁 LLM、MCP 只读本地、辩论降级为单视角 + 风险清单。
- **演示路径**：情绪词典基准 `python scripts/run_sentiment_benchmark.py --offline`；周度演示卡 `POST /api/analysis/weekly-demo`；三档降级链全部在线源不可用时自动落到最近快照或明确标识的 DEMO。

## 4. 低端 Android（low_end）

- **目标**：`ui.max_table_rows=1280`、分阶段冷启动、关闭量化自动加载、OCR 强制关闭、回测真实折数封顶 `max_folds=2`、图表关动画与 120 点降采样。
- **证据**：`tests/test_s6_scenarios.py` 实测 `run_qrun` 每组 `fold_sharpes` 恰为 2 条且 `ocr_is_allowed(enable_ocr=True)` 返回 False。

## 5. 合规审查（compliance）

- **目标**：禁止买入评级词汇、输出仅描述；报告额外执行禁用评级词扫描并落 `RATING_TERMS` 审计事件，合规导出 trace 可核对。
- **证据**：`scripts/verify_scenarios.py` 词汇门禁；`tests/test_s8_e2e.py` 经 `GET /api/traces/{trace_id}` 导出 `RETURN_PROMISE` 与 `RATING_TERMS` 事件。

## 6. 典型端到端用例

| 用例 | 输入 | 确定性产出 | 可追溯证据 |
|---|---|---|---|
| 容量与适当性 | 5 题意愿 + 应急金/收支/投入 | 意愿带、容量带、护栏改写与 R1–R5 | `backend/quant/risk_bands.json`、`tests/test_capacity.py` |
| 文档证据账本 | PDF/TXT/MD 文本层 → pending → 字段确认 | 报告 extraction 块仅认 `confirmed`；G2/G3 审计 | `tests/test_extraction.py`、`docs/reports/round2-s4-tests.json` |
| 组合优化对照 | 标的池 + 风险等级 + 换手/观点约束 | 8 种优化器 mode 权重差异与有效前沿 | [优化器选择树](choosing-an-optimizer.md)、`tests/test_optimizer_selection.py` |
| 量化研究工作流 | `workflow.yaml` + `workflow.tickers.yaml` | 158 因子、IC 衰减、数据健康、DSR/PSR | `tests/test_qrun.py`、`eval/results/qrun_perf_50k.json` |
| 投顾两策略与信号中心 | R1–R5 + 金额 + 起止区间 | 恰好两条策略、四项同源指标、本地教学模拟信号 | `tests/test_strategy_recommend.py`、`tests/test_s8_e2e.py` |
| 报告导出与审计 | 分析/组合/四图块 | HTML/Word/Excel/PPTX + 流式 sha256 + G1–G5 | `tests/test_pptx_and_charts.py`、`docs/reports/round2-s8-tests.json` |

## Papers / Publications 参考文献表

本表仅列已核对的参照对象与其在本仓库的落点，**不宣称复现其商业产品或排行成绩**；详细证据索引见方案《深度优化方案（第二轮）》附录 A/B 与 `docs/optimization/round2_traceability.json`。

| 参照项目 / 论文方向 | 借鉴思想 | 本项目落点 |
|---|---|---|
| AI4Finance-Foundation/FinGPT | 五层框架、Forecaster 四输入契约、金融情绪基准与社区 MCP 清单 | `docs/DESIGN.md` 五层框架、`backend/analysis/weekly_demo.py`、`eval/sentiment_samples.json`、README 社区 MCP 目录 |
| AI4Finance-Foundation/FinRL（FinRL-X） | config/config_tickers 分离、train/trade/test 三阶段 | `workflow.yaml` / `workflow.tickers.yaml`、`backend/quant/workflow.py`；**不把 DRL 训练纳入课堂主线** |
| microsoft/qlib | qrun 工作流、Alpha158 表达式风格、数据健康检查 | `backend/quant/workflow.py`、`backend/quant/alpha158.py`（注明「参考表达式风格，非复现数据集」）、`backend/quant/data_health.py` |
| eslazarev/purged-cross-validation | purged K-fold、embargo、CPCV、PSR/DSR | `backend/quant/purged.py`、`backend/quant/cpcv.py`、`backend/quant/sharpe_stats.py`、[切分器决策树](choosing-a-splitter.md) |
| PyPortfolio/PyPortfolioOpt | 均值方差、CVaR、BL、HRP、cookbook 五步顺序 | `backend/quant/optimizer_modes.py`、[优化器选择树](choosing-an-optimizer.md)、[五步教程](TUTORIAL.md) |
| dcajasn/Riskfolio-Lib | 多风险测度、换手与跟踪误差约束 | `backend/quant/optimizer_modes.py` 教学开放测度与换手约束；**不引入整数约束族** |
| ghjcfrt/AlphaEngine | 规则基线→AI 复核、ACP 消息链、人工复核标志 | `backend/engine/rule_baseline.py`、`backend/trace.py`、`backend/quant/compliance.py::needs_human_review` |
| 0xzhang-888/multi-agent-robo-advisor | 五档策略模板、合规四项、断网降级 | `backend/scenarios.py`、`backend/quant/compliance.py`、`backend/data/degradation.py` |
| harishv27/investright | 意愿≠容量、证据账本、检索三模式、阈值再校准 | `backend/quant/capacity.py`、`backend/extraction/items.py`、`backend/memory/retrieval.py`、`backend/quant/risk_bands.json` |
| modelscope/ms-agent | 分层记忆/上下文、hooks、技能演化、DocResearch 导出 | `backend/engine/memory_layers.py`、`backend/engine/hooks.py`、`skills/ohecofin/`、`backend/reports/pptx_report.py` |
