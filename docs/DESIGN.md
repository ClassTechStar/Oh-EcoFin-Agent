# DESIGN.md — 五层框架与工程设计（第二轮 §14）

> 本文件描述**已落地**的架构与依赖方向，所有数字与代码常量/实测报告对齐；不写未实现功能。
> 可编辑架构图见 [architecture.mmd](architecture.mmd)，离线 HTML 预览见 [architecture.html](architecture.html)，README 内嵌同源 Mermaid 图。

## 1. 五层框架（数据 → 工程 → 模型/LLM → 任务 → 应用）

借鉴 FinGPT 五层框架（数据源 → 数据工程 → LLM → 任务 → 应用），结合本项目确定性证据优先的教学定位：

| 层 | 职责 | 已落地模块 | 依赖方向 |
|---|---|---|---|
| ① 数据源 | A 股行情、公开财经新闻、本地文档、不可变快照、DEMO 卡带 | `backend/data/providers/`、`backend/data/degradation.py`、`backend/datasets/`、`backend/catalog/`、`tests/cassettes_frozen/` | 仅向下层提供不可变数据引用与 SHA256 |
| ② 数据工程 | 标的目录导入、质检、三档降级链、文本层抽取与证据账本、purged/embargo/CPCV 切分、158 因子与 IC 评估 | `backend/data/`、`backend/extraction/`、`backend/quant/purged.py`、`backend/quant/cpcv.py`、`backend/quant/alpha158.py`、`backend/quant/data_health.py`、`backend/quant/workflow.py` | 只依赖 ①，不调用 LLM |
| ③ 模型 / LLM | 规定性规则基线先行、云厂商 5 预设、ReAct 状态机、工具注册表、ACP 消息信封 | `backend/engine/rule_baseline.py`、`backend/engine/presets.py`、`backend/engine/gateway.py`、`backend/engine/react.py`、`backend/tools/registry.py`、`backend/trace.py` | 依赖 ② 的确定性工具，**不直接持有业务数字** |
| ④ 任务 | 投研对话/多空辩论、投顾测评与优化器族、报告 compose 与 G1–G5 审计、情绪基准/周度卡、量化研究四图 | `backend/engine/debate.py`、`backend/tools/advisor.py`、`backend/quant/optimizer_modes.py`、`backend/reports/`、`backend/audit/`、`backend/analysis/`、`backend/quant/backtest_charts.py` | 依赖 ②③，所有数字经工具计算并登记证据 |
| ⑤ 应用 | Vue 3 三端工作台、pywebview 桌面壳、Android Capacitor+Chaquopy、MCP 只读服务、CLI 与门禁 | `frontend/`、`desktop/`、`mobile/`、`scripts/mcp_server.py`、`scripts/`、`tools/` | 仅调用 ④ 的公开 API，不绕过审计与实盘双保险 |

**依赖方向铁律**：`⑤ → ④ → ③ → ② → ①` 单向调用；③ 不写业务数据、② 不调用 ③；跨层通信只经确定性工具结果与带哈希的 JSON 契约。

## 2. 设计取向：extensive yet extensible

- **可组合而非单体**：优化器（8 种 mode）、风险模型（5 种）、切分器（PurgedKFold/PurgedGroupKFold/WalkForward/CPCV）、报告块（text/analysis/sql/extraction/portfolio 9 视图）均为独立注册表/枚举，新增分支不改主流程。
- **规程化而非提示词化**：适当性、行业集中度、收益表述、数据免责声明与 G1–G5 证据闸门由确定性代码执行；LLM 只决定调用哪个工具并用自然语言解释确定性结果。
- **诚实执行标签**：真实跑过写「已实现已执行」，需要 API Key/外部条件的写「已实现未执行」并附原因；DEMO 数据与快照均带 `as_of` 与降级标识。

## 3. Agent 分工表（课堂多角色，确定性规则基线先行）

| 角色 | 输入来源 | 确定性产出 | 何时引入 LLM |
|---|---|---|---|
| 风险 Agent | 问卷意愿 + 容量账单 + `risk_bands.json` | R1–R5 档位、容量封顶理由 | 仅用自然语言解释护栏结果 |
| 配置 Agent | 风险等级 + 标的池 + 优化器选择树 | 权重、有效前沿、换手与估值摘要 | 仅解释不同测度下最优解差异 |
| 行情 Agent | 三档降级链 + 快照/DEMO | 带 `as_of` 与 `source` 的行情/指标 | 仅概括走势，不编造点位 |
| 收益 Agent | 回测与四图纯函数 | 年化/波动/最大回撤/夏普、净值/回撤/月度热力/风险收益拆解 | 仅解释风险收益含义 |
| 合规 Agent | 持仓 + 行业映射 + 表述文本 + 场景配置 | 违规清单、`needs_human_review`、`human_review_reasons` | 不得覆盖合规结论 |
| 总结 Agent | 上述确定性结果 + trace_id | 带 `[n]` 引用与证据清单的最终答复 | 负责组织语言，不新增数字 |

## 4. FinRL-X 与 FinRL 差异对照（方案 §2.9#5）

| 维度 | 上游 FinRL | 本项目（课堂版） |
|---|---|---|
| 训练主线 | DRL 训练/交易/测试三脚本分离 | **不把 DRL 训练纳入课堂主线**；采用规则基线 + 确定性优化器族 + purged/CPCV 评测 |
| 数据切分 | 训练/交易/测试阶段分离 | `backend/quant/workflow.py` 一份 YAML 跑完 dataset→train→trade→test 并留 `embargo` 隔离带，DSR/PSR 取真实 `n_trials` |
| 标的池配置 | `config.py` / `config_tickers.py` 分离 | `workflow.yaml` / `workflow.tickers.yaml` 分离，路径限制在 `data_root` 内且拒绝 `..` 穿越 |
| 依赖与安全 | Gym 环境抽象 | 不引入 Gym/DRL 依赖；AST 白名单解释器与 `yaml.safe_load` 保证离线教学安全 |

## 5. 公开 API 与可复现产物

- 路由清单真源：`tests/golden/routes.json`（当前 106 条）；公开 API 摘要由 `scripts/sync_api_docs.py` 生成，测试 `tests/test_public_api.py` 钉住三方一致。
- 报告产物：`report spec` + `manifest` + `HTML/DOCX/XLSX/PPTX` + `charts/*.png`，每文件带流式 SHA256；G1–G5 独立审计。
- 执行标签与性能实测汇总见 [eval/results/package/RESULTS.md](../eval/results/package/RESULTS.md)、`eval/results/meta.json`、[eval/results/sentiment_benchmark.json](../eval/results/sentiment_benchmark.json) 与 `docs/reports/round2-s8-tests.json`。

## 6. 相关文档

- [切分器决策树](choosing-a-splitter.md) · [优化器选择树](choosing-an-optimizer.md)
- [使用场景](USE_CASES.md) · [FAQ](FAQ.md) · [安装与运行](SETUP.md) · [编号教程](TUTORIAL.md)
- [子项目映射](PROJECTS.md) · [工程要点（含实测证据）](resume-bullets.md)
- [只读研究产物说明](../paper/README.md)
