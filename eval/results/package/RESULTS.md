# RESULTS.md — 第二轮研究成果与执行状态表

> 口径纪律（InvestRight 式）：**数字要么真实跑过并指向 `package/raw/` 原始文件与 SHA256，要么明确标注「已实现未执行」并写出原因**。
> 哈希清单见 [manifest.json](manifest.json)；本包由 `scripts/build_results_package.py` 生成，`--check` 逐行校验。

## 1. 已实现已执行（真实数字，均绑定 raw 原始文件）

| 指标 | 实测值 | 原始文件 | SHA256 |
|---|---|---|---|
| 意愿带保守/平衡/激进切点 | 14.0 / 16.0 | `package/raw/risk_bands.json` | `889e41e1592eef9f5fae4ed4f5123a9ad766d234d71a0ba516c9fbcfe358d32e` |
| Beta(2.5,2.5) 峰值占比下降 | 28.68 个百分点 | `package/raw/risk_bands.json` | `889e41e1592eef9f5fae4ed4f5123a9ad766d234d71a0ba516c9fbcfe358d32e` |
| 情绪词典基线一致率 | 0.94（executed=true） | `package/raw/sentiment_benchmark.json` | `9bf9cae24357d9d4195c1b523753b18203269c9cfb5224fe0f4cbd649d29f44a` |
| 情绪词典基线 macro-F1 | 0.9391 | `package/raw/sentiment_benchmark.json` | `9bf9cae24357d9d4195c1b523753b18203269c9cfb5224fe0f4cbd649d29f44a` |
| 检索 lexical_rag 命中率 / 平均 token | 1.0 / 382.25 token | `package/raw/retrieval_eval.json` | `46324404a370be799bd791cb8ecf9093e4421c903438a4ad83e4aea1fa10f66c` |
| 技能金样 v1 / v2 准确率 | v1=0.4333 / v2=1.0（各 30 题） | `package/raw/skill_eval.json` | `22c3b6b684a953cddf548c175fd73dfda348e015d861d72b46080dbac14f21d7` |
| qrun 5 万行 CSV 耗时 | 509.852 ms | `package/raw/qrun_perf_50k.json` | `f4ec76a02accfa0b80e0049f921b8dc2af4042d0f25a1c0832c26b319a597361` |
| 公开时序金样 n_folds / purge / embargo | 4 / 5 / 5 | `package/raw/public_ts_golden.json` | `7e46701a08db2830dbdf18ef01fac39a5b8e902ca61b9448cbea63b7373ec03c` |
| 离线消融 mock 总运行数 / 配置数 | 100 runs / 5 configs（mode=mock） | `package/raw/ablation_meta.json` | `ee186623b9025b7ed0a016cc9380f6273fba60cf9e64fbd66bda6c21460182ab` |
| S8 全量用例 / 通过率 / 覆盖率 | 1951 用例（1950 passed / 0 failed / 1 skipped），覆盖率 85.783639% | `package/raw/round2_s8_summary.json` | `2b1de5403af19638bc16619354d6aa6850bb0498582ece6822388fcca93cfe0f` |
| S8 首屏 gzip | 143632 B（上限 307200 B） | `package/raw/round2_s8_summary.json` | `2b1de5403af19638bc16619354d6aa6850bb0498582ece6822388fcca93cfe0f` |
| 四项新模块微基准中位耗时(ms) | capacity_score=0.001；purged_kfold_split=1.451；alpha158_subset_10=5.648；retrieval_lexical_rag=1.074 | `package/raw/microbench.json` | `e850979762d42f2a8a5d24823b66dbf23ea5740bef162f89519eb1f2c47cbd15` |

## 2. 已实现未执行（诚实标注，原因明确）

| 项目 | 执行状态 | 原因 |
|---|---|---|
| 情绪模型打分 | 已实现未执行 | needs your API key：未配置模型网关与 API Key；词典基线独立可复现 |
| 消融 A–E 组真实 LLM 效果 | 已实现未执行 | implemented, NOT executed — needs your API key（mock 网关未调用真实模型评判） |
| Tushare / 同花顺真实联网、50 例人工归因、真实 Webhook | 已实现未执行 | 无外部账户/密钥/推送环境，按红线不伪造联网或人工标注结果 |
| 外部参照库运行性能对比 | 已实现未执行 | 桌面研究已执行，未安装运行外部库故无跨项目耗时/内存数字 |
| Android 真机与 Windows 10 实机 | 已实现未执行 | 当前环境仅具备 Windows 11 与 Android 模拟器 |

## 3. 原始实测图（由 package/raw 真实数据离线绘制）

![意愿带分位校准](charts/calibration_shares.png)
![情绪词典混淆矩阵](charts/sentiment_confusion.png)
![覆盖率棘轮](charts/coverage_progression.png)

> 教学演示，不构成投资建议；金样即评测集的教学边界见 `eval/sentiment_samples.metadata.json`。
