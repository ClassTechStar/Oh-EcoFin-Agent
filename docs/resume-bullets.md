# resume-bullets.md — 有实测证据的工程要点

> **只写有当前代码与测试报告支撑的事实**；每条附证据路径，不虚报外部模型/真实交易/未执行实验。

- **三端统一投研教学智能体（FastAPI + Vue 3 + SQLite/DuckDB）**：浏览器 / Windows pywebview / Android Capacitor+Chaquopy 一套前端三端可达；能力矩阵与三端装配对拍由 `scripts/verify_capability_matrix.py` 守护，证据 `tests/test_verify_capability_matrix.py`、`README.md`。
- **证据账本与 G1–G5 审计链**：报告每块带 `dataset_sha256` / `result_hash` / `chart spec_hash`，extraction 块只认 `confirmed` 记录；HTML/Word/Excel/PPTX 四格式导出带流式 SHA256；证据 `tests/test_reports.py`、`tests/test_pptx_and_charts.py`、`docs/reports/round2-s8-tests.json`。
- **时序防前视评测体系**：PurgedKFold / PurgedGroupKFold / WalkForward / CPCV + `embargo=5` + PSR/DSR + bootstrap CI，`n_trials` 为真实参数网格数；证据 `tests/test_purged.py`、`tests/test_cpcv.py`、`tests/test_public_timeseries.py`、`eval/results/public_ts_golden.json`。
- **容量与适当性护栏**：意愿≠容量分档，Beta(2.5,2.5) `n=20000` `seed=42` 校准切点 `14/16`（峰值占比由 70.695% 降至 42.015%，下降 28.68 个百分点）；证据 `backend/quant/risk_bands.json`、`paper/ROUND2_CALIBRATION.md`、`tests/test_capacity.py`。
- **优化器族与合规审查链**：8 种确定性优化器 mode（含 CVaR/BL/HRP/HERC/换手约束）、选择树、R1–R5 两策略卡与本地模拟信号消息中心、收益表述正则与 `needs_human_review`；证据 `tests/test_optimizer_selection.py`、`tests/test_strategy_recommend.py`、`tests/test_compliance_returns.py`。
- **量化研究与可复现工作流**：158 条 Alpha158 风格因果因子（AST 白名单解释器，无内建 `eval/exec`）、IC 衰减半衰期、五项红黄绿数据健康检查、一份 YAML 跑完 dataset→train→trade→test；5 万行 CSV 端到端实测 `509.852 ms`；证据 `tests/test_factors.py`、`tests/test_qrun.py`、`eval/results/qrun_perf_50k.json`、`scripts/scan_future_functions.py`。
- **ACP trace 与分层记忆/hooks**：`trace_id` 贯穿运行、工具调用、加密信封、报告与审计，logmask 脱敏导出；`GET /api/traces/{trace_id}` 只读聚合；证据 `tests/test_trace.py`、`tests/test_memory_layers.py`、`tests/test_hooks.py`。
- **金融 NLP 与数据源降级**：100 条真实公开去标识新闻情绪小基准（词典基线一致率 0.94，`executed=true`；模型打分 `executed=false` 因无 API Key）；在线三源→最近快照→DEMO 逐级降级与可观测状态表；证据 `eval/sentiment_samples.metadata.json`、`eval/results/sentiment_benchmark.json`、`tests/test_weekly_and_fallback.py`。
- **质量门禁与无回归交付**：Ruff 零告警、复杂度棘轮（27 个存量超预算函数只缩不涨）、12 分片无损覆盖合并；S8 全量 1951 用例（1950 passed / 1 skipped），backend 总覆盖率 85.783639%（基线 83.123145%），首屏 gzip 143632 B（预算 307200 B）；真实无头 Edge CDP 浏览器 E2E 通过且 0 JS 异常；证据 `docs/reports/round2-s8-tests.json`、`docs/reports/round2-s8-browser.json`、`scripts/run_pytest_gate.py`。

> 未执行项（不写入简历成就）：真实 LLM 模型评判、真实消融 A–E 组、Tushare/同花顺真实联网、Android 真机与 Windows 10 实机；原因均见 `README.md`「已知边界」与 `eval/results/package/RESULTS.md`。
