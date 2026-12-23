# paper/ — 只读研究产物（第二轮 §14）

> **本目录为只读研究产物档案**：由 `paper/manifest.json` 固定每个文件的 SHA256，测试 `tests/test_design_docs.py` 校验哈希一致并拒绝无意篡改。
> **不随库改动编辑**：代码实现调整、文档更新或版本迭代均不得回改本目录内既有文件；如需补充研究结论，请新建带版本号的独立文件并显式更新 `manifest.json`。

| 文件 | 内容 | 执行状态 |
|---|---|---|
| [ROUND2_CALIBRATION.md](ROUND2_CALIBRATION.md) | 意愿带 Beta(2.5,2.5) n=20000 seed=42 分位校准与真实落带占比 | 已实现已执行（离线确定性计算） |
| [ROUND2_ABLATION.md](ROUND2_ABLATION.md) | 断言边界、真实已执行基线与未执行项清单（mock/real 不混表） | 已实现已执行（确定性部分）；真实 LLM A–E 组 `executed=false` |

数据与代码真源：`backend/quant/risk_bands.json`、`eval/results/meta.json`、`eval/results/sentiment_benchmark.json`、`docs/reports/round2-s8-tests.json`。
