# ROUND2_ABLATION.md — 第二轮消融与执行标签边界（只读研究产物）

- **真源**：`eval/results/meta.json`（`mode=mock`、`protocol_version=1.0.0`、`configs=A..E`、`n_trials=5`、`embargo_bars=5`、`total_runs=100`）、`eval/results/ablation_results.jsonl`。
- **防混淆纪律**：`scripts/validate_eval_results.py` 禁止 mock/real 混表；本档案明确区分「已实现已执行」与「已实现未执行」，绝不把 mock 网关标成真实模型表现。

## 1. 已实现已执行（确定性、真实运行）

| 项目 | 实测口径与证据 |
|---|---|
| 容量与意愿带校准 | Beta(2.5,2.5) n=20000 seed=42 切点 14/16；`backend/quant/risk_bands.json`、`paper/ROUND2_CALIBRATION.md` |
| 离线消融管线（mock 模式确定性指标） | 100 条离线记录确定性指标 `accuracy=1.0`、`cost_cents_total=0`；`eval/results/meta.json::deterministic_metrics.executed=true`（仅验证管线路由/指标/落盘，不代表模型真实表现） |
| 公开时序金样 | `eval/results/public_ts_golden.json`：`n_folds=4`、`purge_bars=5`、`embargo_bars=5`、`n_trials>1`、PSR/DSR 与 bootstrap CI，离线零网络 |
| 情绪词典基线 | 100 条去标识公开新闻，词典一致率 0.94、macro-F1 0.9391；`eval/results/sentiment_benchmark.json` |
| 检索三模式 | 20 题 × 3 模式：none 命中 0/136 token、full_history 命中 1/1852 token、lexical_rag 命中 1/382.25 token；`eval/results/retrieval_eval.json` |
| 技能 30 金样对照 | v1 accuracy 0.4333/cite 0.0/token 214.9 vs v2 accuracy 1.0/cite 1.0/token 285.0；`eval/results/skill_eval.json`（v1 未自动合并候选） |
| qrun 工作流性能 | 5 万行 CSV 端到端 `509.852 ms`（约 98067.7 行/秒）；`eval/results/qrun_perf_50k.json` |
| 全量测试与覆盖率 | S8 1951 用例（1950 passed / 1 skipped），覆盖率 85.783639%，首屏 gzip 143632 B；`docs/reports/round2-s8-tests.json` |

## 2. 已实现未执行（真实模型 / 外部条件）

| 项目 | 状态与原因 |
|---|---|
| 消融 A–E 组真实 LLM 效果（`llm_judge_and_real_model_quality`） | `executed=false`：`implemented, NOT executed — needs your API key`（mock 网关未调用真实模型评判） |
| 情绪模型打分 | `executed=false`：`needs your API key`（词典基线独立可复现） |
| 50 例人工归因标注、Tushare 真实联网、同花顺真实调用、真实 Webhook 推送 | 未执行：无密钥/无外部账户与真实推送环境 |
| Android 真机与 Windows 10 实机 | 未执行：环境仅具备 Windows 11 与 Android 模拟器 |

## 3. 结论边界

所有数字均来自上表所列真实文件，不外推为线上效果或通用金融 NLP 排行榜结论；金样即评测集的教学边界在 `eval/sentiment_samples.metadata.json` 与 `eval/results/sentiment_benchmark.json` 中显式声明。
