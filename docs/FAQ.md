# FAQ.md — 常见问题（第二轮 §14）

> 回答以当前代码与实测记录为准；不构成投资建议或合规认定。

## 环境与使用

**Q1：没有 API Key 能用吗？**
能。`DEMO_MODE` 下冻结卡带 + 确定性合成数据覆盖主要界面；规则基线、容量护栏、情绪词典基准、周度演示卡、qrun 工作流与报告审计均可离线运行。模型相关指标如实标注 `executed=false` 与 `needs your API key`。

**Q2：为什么安装 APK 后首次启动较慢？**
Android Chaquopy 内嵌 Python 后端首次解压与初始化约 10–40 秒，前端会自动等待；低端场景 `low_end` 启用分阶段冷启动、关闭量化自动加载与 OCR。

**Q3：DEMO 数据能用于真实回测吗？**
不能。DEMO 与本地快照均强制显示 `as_of` 与降级标识；缺真实数据库/快照时仅 DEMO 可跑，**真实回测不伪造**。

## 数据与评测

**Q4：为什么策略回测用 244 而有些文献用 252？**
`backend/quant/backtest.py::metrics_from_returns` 与 `backend/quant/strategy_recommend.py`、`backend/quant/backtest_charts.py` 统一使用 **244 交易日/年**口径，保证策略卡、回测四图与报告指标同源；换口径需同步修改并复跑全量测试。

**Q5：PurgedKFold、WalkForward 与 CPCV 怎么选？**
见 [切分器决策树](choosing-a-splitter.md)：单标的用 `PurgedKFold`，多标的按时间组用 `PurgedGroupKFold`，滚动上线用 `WalkForward`，要绩效路径分布用 `CPCV`。所有多试验评估须报真实 `n_trials`、PSR/DSR 与 bootstrap CI。

**Q6：Alpha158 是复现 qlib 的数据集吗？**
不是。`backend/quant/alpha158.py` 明确标注「参考 qlib Alpha158 表达式风格，非复现其数据集」，三组共 158 条纯 pandas 因果因子，AST 白名单解释器禁止内建 `eval/exec` 与属性访问。

**Q7：情绪基准 100 条样本是模型打标的吗？**
不是。样本来自真实公开财经新闻接口并去标识，标签由双独立规则审阅器等价复核生成（分歧与歧义显式 `neutral`），如实声明非外部真人众包；词典基线一致率实测 0.94（`executed=true`），模型打分默认 `executed=false`。

## 报告与合规

**Q8：为什么报告被阻断无法导出？**
可能原因：① G1–G5 数字缺证据；② 收益表述命中承诺词（保证/稳赚/年化 XX% 必达等，独立于 G1–G5）；③ 合规场景命中买入评级词；④ extraction 块含 `pending`/`rejected` 抽取值。阻断报告以 `blocked` 保存供审计页复查，禁止导出正式文件（含 PPTX）。

**Q9：PPTX 文件有体积上限吗？**
有。`ReportsConfig.pptx_max_bytes` 默认 5242880 B（5 MiB），`mobile/apk-size-budget.json::pptx_budget.pptx_max_bytes` 与之对齐；超限返回 `pptx_budget_exceeded` 并清理临时 `.part` 文件。

**Q10：外部 MCP 工具能直接下单吗？**
不能。本服务 `READONLY_TOOLS` 恒为 10 个只读工具、`OPEN_WORLD_TOOLS` 为空；外部 MCP 客户端监督器默认空配置、stdio 数组参数禁 shell、拒绝 `readOnlyHint=false` 的工具，且其描述按不可信输入处理，不混入系统提示。

## 开发

**Q11：全量 pytest 为什么必须分片？**
宿主安全删除守卫按单次工具调用累计删除数（阈值 50）拦截批量删除。项目用 `scripts/run_pytest_gate.py` 12 个确定性互斥分片，每分片独立工具调用 + 独立临时目录，`Coverage.combine(keep=True)` 无损合并。详见 [AGENTS](../AGENTS.md)。

**Q12：新增 HTTP 路由需要改哪些文件？**
先经 `backend.api.routing.write_golden` 更新 `tests/golden/routes.json`，再同步 `tests/test_api_wiring.py::DOMAINS`、运行 `scripts/sync_api_docs.py --check` 更新 `docs/api.md` 与 README 摘要表，并在提交说明写 `路由说明：`。
