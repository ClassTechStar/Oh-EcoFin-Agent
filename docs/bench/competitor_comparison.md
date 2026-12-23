# 静态特性对照表（第二轮 §14）

> **执行状态**：桌面研究已执行（对照当前代码与文档，2026-12-23）；**外部库运行性能未实测**（不安装、不运行参照项目，故不编造耗时/准确率对比数字）。
> 详细映射与来源证据见 `docs/optimization/round2_traceability.json` 与方案附录 A/B。

| 参照项目 | 关键理念 | 与本项目关系 | 本项目已落地范围（有代码证据） |
|---|---|---|---|
| FinGPT | 五层框架 / Forecaster 四输入 / 情绪基准 | 已借鉴 | DESIGN.md 五层框架；weekly_demo.py 四输入；100 条情绪小基准；Forecaster 美股训练权重未接入 |
| FinRL（FinRL-X） | train/trade/test 三分离、config/config_tickers | 已借鉴（不含 DRL） | workflow.yaml + workflow.tickers.yaml；qrun 三目录产物；DRL 训练不进课堂主线 |
| microsoft/qlib | qrun、Alpha158、数据健康 | 已借鉴（非复现数据集） | quant/workflow.py；158 条 Alpha158 风格表达式与 AST 白名单；data_health.py 五项红黄绿 |
| purgedcv | purged K-fold / embargo / CPCV / PSR / DSR | 已借鉴 | quant/purged.py、cpcv.py、sharpe_stats.py；真实 n_trials 与公开时序金样 |
| PyPortfolioOpt | 均值方差 / CVaR / BL / HRP / cookbook 五步 | 已借鉴 | 8 种优化器 mode；选择树；投顾五步教程页 |
| Riskfolio-Lib | 多风险测度 / 换手与跟踪误差约束 | 已借鉴部分 | 教学开放 6 种风险测度、min_turnover / max_assets；整数约束族不引入 |
| ms-agent | 分层记忆 / hooks / 技能演化 / DocResearch 导出 | 已借鉴 | memory_layers.py、hooks.py、skills/ohecofin/、PPTX 导出 |
| InvestRight | 意愿≠容量 / 证据账本 / 检索三模式 / 阈值再校准 | 已借鉴 | capacity.py、extraction/items.py、retrieval.py、risk_bands.json |
| AlphaEngine | 规则基线→AI 复核 / ACP 消息链 / 人工复核标志 | 已借鉴 | rule_baseline.py、trace.py、needs_human_review |
| multi-agent-robo-advisor | 五档模板 / 合规四项 / 断网降级 | 已借鉴 | scenarios.py、compliance.py、data/degradation.py 三档降级链 |

## 未执行项说明

- `runtime_perf_executed=false`：参照项目未在统一基准环境安装运行，故不存在跨项目 P95/内存对比数字；本项目自身性能实测见 `docs/bench/round2_final_core.json` 与 `docs/bench/round2_microbench.json`。
- 真实 LLM 评测与真实消融 A–E 组 `executed=false`（`needs your API key`），见 `eval/results/meta.json`。
