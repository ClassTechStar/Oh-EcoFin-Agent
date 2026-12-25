# 第二轮深度优化需求追溯矩阵

> 源文档 SHA256：`c152c7871c990823c8b2779294785444bb5fa65eba1728a77e61cae174fa5ea2`；由源文档解析核对，不依赖 CI 机器上的 Downloads 路径。

## 1. §2 参照表全部 142 行逐行处置

| ID | 来源 | 级别 | 借鉴点 | 方案落点 | 处置 | 关联任务 / 依据 |
|---|---|---|---|---|---|---|
| REF-2.1#1 | 2.1#1 | A | **容量分公式**：应急金月数（≤6 月封顶）×45 + 盈余率（≤50% 封顶）×35 + 投入比（≤25% 封顶）×20，三段分档 Limited/Resilient/Strong 各配一句建议 | S1 `capacity.py` 纯函数 + ≥12 金样 | implemented_task | R2-S1-T01 |
| REF-2.1#2 | 2.1#2 | A | **封顶规则**：容量 Limited 且意愿非保守 → 强制保守；容量 Resilient 且意愿激进 → 降到 Moderate，并附理由句 | S1 投顾链第三道闸 | implemented_task | R2-S1-T01、R2-S1-T03 |
| REF-2.1#3 | 2.1#3 | A | **阈值再校准**：旧切点无依据，Beta 随机作答下 82.5% 落「Moderate」；新分带用 Beta(2.5,2.5) 参考人群 n=20000、seed=42、三分位，并写进 `risk_bands.json` | S1 `risk_bands.json` + `calibrate_bands.py` | implemented_task | R2-S1-T02 |
| REF-2.1#4 | 2.1#4 | A | **「已实现已执行 / 已实现未执行」标签**：离线检索指标「implemented AND executed — real numbers」，LLM 相关指标「implemented, NOT executed — needs your API key」 | S2 `meta.json` 加 `executed: true/false` + `reason` | implemented_task | R2-S2-T03 |
| REF-2.1#5 | 2.1#5 | A | **证据账本**：工资单/对账单抽取值带「confirmed / pending」状态，每值记来源与抽取方法 | S4 `extraction_items` 表 | implemented_task | R2-S4-T01 |
| REF-2.1#6 | 2.1#6 | B | **抽取降级链**：PDF 文本层 → 视觉模型 → Tesseract 兜底 | S4 `extraction_method` 字段，OCR 作可选 | implemented_task | R2-S4-T01 |
| REF-2.1#7 | 2.1#7 | A | **检索三模式**：`no_memory` / `full_history` / `lexical_rag`，权威事实（已保存档案）先附并打标签，历史对话只作辅助，默认只取 top-4 | S4 检索模式 + `retrieval_eval.py` | implemented_task | R2-S4-T02 |
| REF-2.1#8 | 2.1#8 | A | **档案是权威**：`build_profile_context` 先放权威事实并显式打标 | S4 | implemented_task | R2-S4-T02 |
| REF-2.1#9 | 2.1#9 | B | **流式事件契约**：`sources` / `tool_start` / `tool_result` / `delta` / `done(final, latency, tokens)`，前端显示正在跑哪个计算、答案背后来源 | S4 每条回答附 `sources` 事件 | implemented_task | R2-S4-T03 |
| REF-2.1#10 | 2.1#10 | B | **实时重算**：Profile 页改收入/支出/储蓄，容量、护栏、建议随键更新，未按保存不落库 | S1 投顾页「边填边算」 | implemented_task | R2-S1-T03 |
| REF-2.1#11 | 2.1#11 | A | **一条设计铁律**：LLM 只决定调用哪个确定性工具并解释结果，计算引擎独立可测 | 写进 README 铁律旁注 | implemented_task | R2-S14-T01 |
| REF-2.1#12 | 2.1#12 | B | **检索模式自评**：`retrieval_eval.py` 对三种模式做离线对比 | S4 | implemented_task | R2-S4-T02 |
| REF-2.1#13 | 2.1#13 | C | **多语言 + 语音输入**（Tamil/Malayalam/Kannada/English） | — | excluded_by_spec | C 级明确不做：方案标 C 且写明三端已中文、多语言非本轮目标。 |
| REF-2.1#14 | 2.1#14 | B | **研究成果包**：`results_package/`（原始终端表、图表、原始数据） | §14 `eval/results/package/` | implemented_task | R2-S14-T03 |
| REF-2.2#1 | 2.2#1 | A | **purge + embargo**：测试集前后按时间/行数/比例剔掉与标签窗口重叠的样本 | S2 `purged.py` | implemented_task | R2-S2-T01 |
| REF-2.2#2 | 2.2#2 | B | **CPCV 回测路径重建**：组合式 purged CV 产出多条回测路径，用路径分布报 Sharpe | S2 `cpcv_paths()` | implemented_task | R2-S2-T02 |
| REF-2.2#3 | 2.2#3 | A | **PSR / DSR**：概率夏普与「多试了几次」修正后的去泡沫夏普 | S2 `deflated_sharpe()` | implemented_task | R2-S2-T02 |
| REF-2.2#4 | 2.2#4 | A | **sklearn splitter 协议**：`PurgedKFold` / `PurgedGroupKFold` / `WalkForwardSplit` 遵循 `.split()` 协议 | S2 暴露 `.split(X, y, groups)` | implemented_task | R2-S2-T01 |
| REF-2.2#5 | 2.2#5 | A | **给 AI 代理用的 skill**：`skills/purgedcv/SKILL.md` 写明「何时需要 / 怎么构造 evaluation_times / 选哪个 splitter」 | §14 `skills/ohecofin/SKILL.md` | implemented_task | R2-S2-T04、R2-S14-T03 |
| REF-2.2#6 | 2.2#6 | A | **`llms.txt` / `llms-full.txt`** | §14 | implemented_task | R2-S14-T01 |
| REF-2.2#7 | 2.2#7 | A | **AGENTS.md 门禁清单**：ruff/black/mypy/pytest/mkdocs --strict/**prose_gate** 全过才 PR | §14 `tools/prose_gate.py` | implemented_task | R2-S14-T01、R2-S14-T04 |
| REF-2.2#8 | 2.2#8 | B | **公开 API 被 `test_public_api.py` 钉住**：加/改名必须同步 `docs/api*.md` 与 README 表 | §14 API 钉子测试 | implemented_task | R2-S14-T03 |
| REF-2.2#9 | 2.2#9 | A | **文档代码块可执行**：quickstart/choosing-a-splitter/common-mistakes/SKILL 的 Python 块由 e2e 在新进程里跑 | §14 docs e2e | implemented_task | R2-S14-T03 |
| REF-2.2#10 | 2.2#10 | A | **`common-mistakes.md` 单独成页** | §14「常见错误」页 | implemented_task | R2-S2-T04 |
| REF-2.2#11 | 2.2#11 | B | **`choosing-a-splitter.md`**：按数据形态选 splitter 的决策树 | S2 文档 | implemented_task | R2-S2-T04 |
| REF-2.2#12 | 2.2#12 | B | **工具链**：`competitor_benchmark.py`、`microbench.py`、`sync_citation.py`、`release.py` | §14 | implemented_task | R2-S14-T03 |
| REF-2.2#13 | 2.2#13 | B | **`paper/` 研究产物目录，声明「不随库改动编辑」** | §14 | implemented_task | R2-S14-T02 |
| REF-2.2#14 | 2.2#14 | B | **CI 双工作流（ci + docs）+ codecov + CodeFactor** | §14 | implemented_task | R2-S14-T04 |
| REF-2.2#15 | 2.2#15 | A | **示例跑真实数据**（ICU 死亡率、涡扇 RUL、降雨、电力），声明「worked end to end」 | S2 加一个公开时序金样 | implemented_task | R2-S2-T04 |
| REF-2.2#16 | 2.2#16 | B | **plugin marketplace 一行安装**：`/plugin install purgedcv --marketplace ...` | §14 `marketplace.json` | implemented_task | R2-S14-T02 |
| REF-2.3#1 | 2.3#1 | — | **你已用其 EF + Ledoit-Wolf**，并把「禁手写协方差」写进注释——这是对的 | 保持 | preserved_existing | R2-S3-T01；保持现有 pypfopt EF + Ledoit-Wolf 与禁手写协方差断言，既有 test_portfolio_compliance.py 与新增 AST/接口测试守护。 |
| REF-2.3#2 | 2.3#2 | A | **HRP**：`HRPOptimizer` 用层次聚类做风险平价，小样本更稳 | S3 `mode="hrp"` | implemented_task | R2-S3-T01 |
| REF-2.3#3 | 2.3#3 | A | **Black-Litterman**：把「观点」转成配置——你的多空辩论天然是观点来源 | S3 BL：多空共识 → Q/P/omega | implemented_task | R2-S3-T01、R2-S3-T02 |
| REF-2.3#4 | 2.3#4 | B | **离散配置**：`DiscreteAllocation` 把连续权重落到整手/整份 | S3 `--integer` 开关 | implemented_task | R2-S3-T01、R2-S3-T02 |
| REF-2.3#5 | 2.3#5 | B | **有效前沿 plotting**：`plot_efficient_frontier`、`plot_weights` | S3 复用其 spec 结构 | implemented_task | R2-S3-T01、R2-S3-T03 |
| REF-2.3#6 | 2.3#6 | B | **objective functions 可组合**（`L2_reg`、`transaction_cost`、`sharpe`、`quadratic_utility`） | S3 交易成本目标 | implemented_task | R2-S3-T01 |
| REF-2.3#7 | 2.3#7 | A | **`efficient_frontier/` 分文件**：`efficient_frontier.py` + `efficient_semivariance.py`（半方差/CVaR）+ `efficient_cdar.py` | S3 `mode="cvar"` | implemented_task | R2-S3-T01 |
| REF-2.3#8 | 2.3#8 | B | **cookbook 五本按序编号**（1 风险收益模型 → 2 均值方差 → 3 进阶 → 4 BL → 5 HRP） | S8 「投顾五步」页 | implemented_task | R2-S8-T03 |
| REF-2.3#9 | 2.3#9 | B | **风险模型族**：样本协方差、Ledoit-Wolf、Oracle Approximating Shrinkage、指数加权、Covariance Shrinkage、`min_determinant`（GO Ledoit-Wolf 2020）、`CVR`（Gerber 等） | S3 选项 | implemented_task | R2-S3-T01 |
| REF-2.3#10 | 2.3#10 | B | **约束写法可读**：`ef.add_constraint(lambda w: w["AAPL"] <= 0.1)` | S3 改为按代码 | implemented_task | R2-S3-T01 |
| REF-2.3#11 | 2.3#11 | C | **`cla.py` CLA**（临界线算法） | — | excluded_by_spec | C 级明确不做：方案写明 CLA 收益有限、现有 EF 已覆盖。 |
| REF-2.3#12 | 2.3#12 | B | **tests/ 覆盖每个优化器** | S3 每 mode ≥3 金样 | implemented_task | R2-S3-T03 |
| REF-2.3#13 | 2.3#13 | B | **readthedocs + RELEASE Notes** | §14 | implemented_task | R2-S14-T01 |
| REF-2.3#14 | 2.3#14 | B | **「scikit-learn 式：extensive yet extensible」** 的库设计取向 | 设计取向写进 ARCHITECTURE | implemented_task | R2-S14-T02 |
| REF-2.4#1 | 2.4#1 | B | **28 种凸风险测度**（含 CVaR、EVaR、CDaR、EDaR、ULD、Kelly 对数均值） | S3 风险测度枚举（教学只开 6 种） | implemented_task | R2-S3-T01 |
| REF-2.4#2 | 2.4#2 | B | **风险平价 24 种测度** + **HERC**（层次等风险贡献）+ **NCO**（嵌套聚类优化） | S3 `mode="herc"` 可选 | implemented_task | R2-S3-T01 |
| REF-2.4#3 | 2.4#3 | A | **换手与跟踪误差约束**：`w ≈ w_prev ± ε`、相对基准偏离上限 | S3 `max_turnover` | implemented_task | R2-S3-T01、R2-S3-T02 |
| REF-2.4#4 | 2.4#4 | A | **最大资产数 / 有效资产数约束** | S3 `max_assets` | implemented_task | R2-S3-T01、R2-S3-T02 |
| REF-2.4#5 | 2.4#5 | C | **整数约束族**：基数（最多 N 只）、互斥、联合投资 | — | excluded_by_spec | C 级且 §5 明确不学：Riskfolio 复杂整数约束族不进课堂；仅保留 §8 要求的 max_assets/整手离散。 |
| REF-2.4#6 | 2.4#6 | B | **风险贡献不等式约束**（按资产类别/风险因子） | S3 风险贡献视图 | implemented_task | R2-S3-T01、R2-S3-T03 |
| REF-2.4#7 | 2.4#7 | B | **24 种测度的有效前沿工具** | S3 CVaR 前沿 | implemented_task | R2-S3-T01、R2-S8-T03 |
| REF-2.4#8 | 2.4#8 | B | **观点（views）构造器**：资产/类别/线性风险测度/尾部风险测度 | S3 BL 观点生成 | implemented_task | R2-S3-T02 |
| REF-2.4#9 | 2.4#9 | C | **基于图的资产约束** | — | excluded_by_spec | C 级明确不做：方案写明基于图的资产约束课堂不必。 |
| REF-2.4#10 | 2.4#10 | B | **Jupyter 与 Excel 报告工具** | S3 报告加权重饼图 | implemented_task | R2-S3-T02、R2-S8-T03 |
| REF-2.4#11 | 2.4#11 | B | **基于协_dependence 的资产聚类** | S3 HRP 前置 | implemented_task | R2-S3-T01 |
| REF-2.4#12 | 2.4#12 | B | **CHANGELOG.rst / AUTHORS.rst 规范** | — | implemented_task | R2-S0-T01；B 级改造借鉴：沿用项目既有 CHANGELOG.md（Markdown 四要素门禁）与 CONTRIBUTING.md 规范，不另建 RST 双轨文件。 |
| REF-2.4#13 | 2.4#13 | B | **`continuous_integration/` 独立目录** | — | implemented_task | R2-S14-T04；B 级改造借鉴：沿用项目已确立的 .github/workflows/ 独立 CI 目录约定，不新增 continuous_integration/ 平行目录；S14 增 docs.yml。 |
| REF-2.4#14 | 2.4#14 | A | **风险测度教学价值**：不同测度下「最优」组合差异巨大，是最佳的反「优化器黑箱」教材 | S8 课堂演示 | implemented_task | R2-S3-T03、R2-S8-T03 |
| REF-2.5#1 | 2.5#1 | A | **每个专业 Agent 先生成可审计规则结果，启用真实模型后再由模型复核和补充** | S5 规则基线→AI 复核 | implemented_task | R2-S5-T02 |
| REF-2.5#2 | 2.5#2 | A | **`trace_id` 串联 request/result 消息**，便于查看协作过程 | S5 统一 `trace_id` | implemented_task | R2-S5-T01 |
| REF-2.5#3 | 2.5#3 | B | **ACP 风格消息**在专业 Agent 间传上下文 | S5 消息信封 | implemented_task | R2-S5-T01 |
| REF-2.5#4 | 2.5#4 | A | **ComplianceAgent 输出**：适当性说明、风险披露、执行护栏、**人工复核触发标志** | S8 `needs_human_review` | implemented_task | R2-S8-T01 |
| REF-2.5#5 | 2.5#5 | B | **Agent 分工表**（风险/配置/行情/收益/合规/总结） | S5 文档 | implemented_task | R2-S5-T02、R2-S14-T02 |
| REF-2.5#6 | 2.5#6 | A | **免责声明置顶且具体**（持牌、适当性、审计留痕、授权行情、本地监管） | — | implemented_task | R2-S14-T01 |
| REF-2.5#7 | 2.5#7 | A | **可编辑架构图 `.mmd`** 入库 | §14 `docs/architecture.mmd` | implemented_task | R2-S14-T02 |
| REF-2.5#8 | 2.5#8 | B | **`tests/test_ai_collaboration.py`** 专测协作链 | S5 协作链测试 | implemented_task | R2-S5-T05 |
| REF-2.5#9 | 2.5#9 | B | **`test_frontend.py`** 前端冒烟 | — | implemented_task | R2-S8-T04 |
| REF-2.5#10 | 2.5#10 | A | **「规则基线」让无密钥也能出完整结果** | S5 | implemented_task | R2-S5-T02 |
| REF-2.6#1 | 2.6#1 | B | **五档 R2–R5 策略模板**：加权综合风险得分映射到档位，每档切换标的池/仓位/因子权重 | S1 档位附模板 | implemented_task | R2-S1-T02、R2-S1-T03 |
| REF-2.6#2 | 2.6#2 | — | **合规四项**：适当性、行业集中度、收益表述、数据免责声明——你 `compliance.py:15` 已注明参考 | S8 补齐收益表述扫描 | implemented_task | R2-S8-T01 |
| REF-2.6#3 | 2.6#3 | B | **四 Agent 共识可解释**：基本面/技术/行业/事件各出信号，协调 Agent 输出共识 | S5 | implemented_task | R2-S5-T02 |
| REF-2.6#4 | 2.6#4 | B | **标的评分追溯到四维因子** | — | implemented_task | R2-S5-T02 |
| REF-2.6#5 | 2.6#5 | A | **行情适配器断网降级**：接口不可用时保留本地演示数据 | S7 数据源降级表 | implemented_task | R2-S7-T02 |
| REF-2.6#6 | 2.6#6 | A | **回测可视化四件**：净值对比、区间回撤、月度收益、风险收益拆解 | S8 | implemented_task | R2-S8-T03 |
| REF-2.6#7 | 2.6#7 | B | **CI 健康检查** | — | implemented_task | R2-S14-T04 |
| REF-2.6#8 | 2.6#8 | C | **零依赖 Node 原生 HTTP** | — | excluded_by_spec | C 级明确不做：方案写明已有 FastAPI，不改零依赖 Node 原生 HTTP。 |
| REF-2.6#9 | 2.6#9 | B | **`resume-bullets.md`** 简历要点随库 | — | implemented_task | R2-S14-T02 |
| REF-2.6#10 | 2.6#10 | B | **Mermaid 架构图入 README** | §14 | implemented_task | R2-S14-T02 |
| REF-2.7#1 | 2.7#1 | A | **IC 衰减分析**：各信号在 T+1 ~ T+10 的 IC 衰减曲线 | S6 `ic_decay()` | implemented_task | R2-S6-T02 |
| REF-2.7#2 | 2.7#2 | B | **不确定性惩罚**：Kronos 多采样方差大的票降权 | S6 多模型方差降权 | implemented_task | R2-S6-T02 |
| REF-2.7#3 | 2.7#3 | B | **T+1 开盘价成交判定** | 核对成交价口径 | implemented_task | R2-S6-T02 |
| REF-2.7#4 | 2.7#4 | B | **三级风控** | S6 风控表 | implemented_task | R2-S6-T02 |
| REF-2.7#5 | 2.7#5 | B | **三管线并存且互补**（Alpha158+LightGBM / Kronos / RD-Agent） | S6 多策略并排 | implemented_task | R2-S6-T02 |
| REF-2.7#6 | 2.7#6 | A | **`DESIGN.md` + `DETAIL_DESIGN.md` + `CLAUDE.md` 三层文档** | §14 `docs/DESIGN.md` | implemented_task | R2-S14-T02 |
| REF-2.7#7 | 2.7#7 | B | **架构图 HTML 预览** | §14 | implemented_task | R2-S14-T02 |
| REF-2.7#8 | 2.7#8 | A | **「Production Model-A Performance」如实标注** | S2 | implemented_task | R2-S2-T03、R2-S14-T03 |
| REF-2.7#9 | 2.7#9 | C | **滚动微调冻结主干只调末两层** | — | excluded_by_spec | C 级明确不做：课堂不训练深度模型主干/末层微调。 |
| REF-2.7#10 | 2.7#10 | B | **交易日历推算 T+1~T+5** | S6 | implemented_task | R2-S6-T02 |
| REF-2.8#1 | 2.8#1 | A | **`qrun`：一份 YAML 跑完 dataset → model → backtest → evaluation** | S6 `workflow.yaml` | implemented_task | R2-S6-T03 |
| REF-2.8#2 | 2.8#2 | A | **Alpha158 因子集 + LightGBM 基准 YAML** | S6 因子表 | implemented_task | R2-S6-T01 |
| REF-2.8#3 | 2.8#3 | A | **`check_data_health.py`**：缺失数、价量跳变阈值可配 | S6 `check_data_health` | implemented_task | R2-S6-T03 |
| REF-2.8#4 | 2.8#4 | B | **模型动物园**（多个模型同数据可比） | S6 | implemented_task | R2-S6-T02 |
| REF-2.8#5 | 2.8#5 | B | **「Adapting to Market Dynamics」动态基准** | S2 | implemented_task | R2-S2-T03 |
| REF-2.8#6 | 2.8#6 | C | **RL for order execution** | — | excluded_by_spec | C 级明确不做：RL 订单执行训练不引入。 |
| REF-2.8#7 | 2.8#7 | C | **RD-Agent 自动化研发** | — | excluded_by_spec | C 级且 §5 明确不学：RD-Agent 自动化研发课堂不引入。 |
| REF-2.8#8 | 2.8#8 | B | **Docker 镜像与数据服务器性能** | — | implemented_task | R2-S15-T02 |
| REF-2.8#9 | 2.8#9 | B | **结果输出为一张指标表**（risk/mean/std/annualized_return/excess_return） | S8 | implemented_task | R2-S6-T03 |
| REF-2.8#10 | 2.8#10 | B | **每日数据自动更新脚本** | S7 | implemented_task | R2-S7-T02 |
| REF-2.8#11 | 2.8#11 | B | **SECURITY.md + CHANGES.rst** | §14 | implemented_task | R2-S14-T01 |
| REF-2.9#1 | 2.9#1 | B | **train / trade / test 三脚本分离** | S6 `workflow` 三阶段 | implemented_task | R2-S6-T03 |
| REF-2.9#2 | 2.9#2 | B | **教程按步编号**（Step 1 克隆 → Step 2 虚拟环境 → …） | §14 | implemented_task | R2-S14-T02 |
| REF-2.9#3 | 2.9#3 | B | **公开教程年份化**（Stock Trading 2026 Tutorial） | — | implemented_task | R2-S14-T02 |
| REF-2.9#4 | 2.9#4 | B | **Papers 列表（Publications）** | §14 | implemented_task | R2-S14-T02 |
| REF-2.9#5 | 2.9#5 | B | **FinRL-X 与 FinRL 差异表** | — | implemented_task | R2-S14-T02 |
| REF-2.9#6 | 2.9#6 | C | **环境抽象**（gym 风格） | — | excluded_by_spec | C 级明确不做：gym 环境抽象服务于 DRL，本轮不做。 |
| REF-2.9#7 | 2.9#7 | C | **DRL 本身** | — | excluded_by_spec | C 级且 §5 明确不学：FinRL DRL 训练不进课堂主线（保留延伸链接说明）。 |
| REF-2.9#8 | 2.9#8 | B | **config / config_tickers 分离** | — | implemented_task | R2-S6-T03 |
| REF-2.9#9 | 2.9#9 | C | **`unit_tests/` 与 `tests/` 并存** | — | excluded_by_spec | C 级明确不做：沿用项目既有 tests/ 目录，不建并存 unit_tests/。 |
| REF-2.9#10 | 2.9#10 | B | **支持多数据源表** | S7 | implemented_task | R2-S7-T03 |
| REF-2.10#1 | 2.10#1 | A | **五层框架图**：数据源 → 数据工程 → LLM → 任务 → 应用 | §14 | implemented_task | R2-S14-T02 |
| REF-2.10#2 | 2.10#2 | B | **Forecaster 输入契约**：ticker + 预测日 + 回看周数 + 是否附最新基本面 | S7「周度演示」卡 | implemented_task | R2-S7-T02 |
| REF-2.10#3 | 2.10#3 | A | **市场差异明说**：Forecaster 训练于美股，A 股需换数据与微调 | README 边界 | implemented_task | R2-S7-T02 |
| REF-2.10#4 | 2.10#4 | B | **情绪基准**（Financial Sentiment SOTA 表） | S7 情绪小基准 | implemented_task | R2-S7-T01 |
| REF-2.10#5 | 2.10#5 | C | **FinGPT-Benchmark：指令微调范式** | — | excluded_by_spec | C 级且 §5 明确不学：FinGPT 指令微调/LoRA 不引入。 |
| REF-2.10#6 | 2.10#6 | C | **RLHF 与个人风险偏好**的论点 | — | excluded_by_spec | C 级明确不做：RLHF 训练不引入，个人风险偏好用问卷+容量护栏处理（S1）。 |
| REF-2.10#7 | 2.10#7 | B | **社区 MCP 数据工具清单** | S7 MCP 目录 | implemented_task | R2-S7-T03 |
| REF-2.10#8 | 2.10#8 | B | **Use_Cases.md / FAQ.md / SETUP.md 独立文档** | §14 | implemented_task | R2-S14-T02 |
| REF-2.10#9 | 2.10#9 | B | **Notebook 教程分 Beginner 版** | — | implemented_task | R2-S14-T03 |
| REF-2.10#10 | 2.10#10 | B | **「数据时效性」论点支持自动数据管线** | S7 | implemented_task | R2-S7-T02 |
| REF-2.10#11 | 2.10#11 | B | **Cloud LLM Providers 表** | — | implemented_task | R2-S14-T01 |
| REF-2.10#12 | 2.10#12 | B | **Open-Source Base Model 表** | — | implemented_task | R2-S14-T01 |
| REF-2.11#1 | 2.11#1 | B | **三层上下文/记忆**：不可变会话史、活跃上下文、跨会话记忆；可组合裁剪 + 自动/手动压缩 | S5 记忆分层 | implemented_task | R2-S5-T03 |
| REF-2.11#2 | 2.11#2 | A | **原生兼容 `AGENTS.md` 工作区指令** | §14 | implemented_task | R2-S14-T01 |
| REF-2.11#3 | 2.11#3 | B | **可脚本化 hooks + cron** | S5 hooks | implemented_task | R2-S5-T03 |
| REF-2.11#4 | 2.11#4 | B | **分层权限审批 + 凭据静态加密** | 对齐 | implemented_task | R2-S5-T03 |
| REF-2.11#5 | 2.11#5 | B | **MCP 启动故障隔离** | S7 | implemented_task | R2-S7-T03 |
| REF-2.11#6 | 2.11#6 | A | **技能治理：更新前 diff 审阅、版本回滚** | §14 skills | implemented_task | R2-S5-T04、R2-S14-T03 |
| REF-2.11#7 | 2.11#7 | B | **Skill Evolution：从执行痕迹/自动评测/反思迭代技能，在验证集上比较候选** | S5 技能演化小闭环 | implemented_task | R2-S5-T04 |
| REF-2.11#8 | 2.11#8 | B | **复用社区插件格式（Claude Code/Codex/OpenClaw）** | §14 | implemented_task | R2-S14-T03 |
| REF-2.11#9 | 2.11#9 | B | **ACP / A2A 协议** | S5 | implemented_task | R2-S5-T01 |
| REF-2.11#10 | 2.11#10 | B | **DocResearch 报告导出 MD → HTML/PDF/PPTX/DOCX** | S8 PPTX | implemented_task | R2-S8-T03 |
| REF-2.11#11 | 2.11#11 | A | **`ms-agent-skills/` 目录** | §14 | implemented_task | R2-S14-T03 |
| REF-2.11#12 | 2.11#12 | B | **projects/ 独立子项目**（DeepResearch、FinResearch） | §14 | implemented_task | R2-S14-T02 |
| REF-2.11#13 | 2.11#13 | B | **DeepResearch Bench 排名如实写** | S2 | implemented_task | R2-S2-T03 |
| REF-2.12#1 | 2.12#1 | B | **注册即测评**：账号后直接进入风险评估 | S8 | implemented_task | R2-S8-T02 |
| REF-2.12#2 | 2.12#2 | B | **按风险偏好推荐两条最优策略 + 可输金额与回测区间** | S8 策略推荐卡 | implemented_task | R2-S8-T02 |
| REF-2.12#3 | 2.12#3 | B | **消息中心推送交易信号**（含历史） | S8 通知 | implemented_task | R2-S8-T02 |
| REF-2.12#4 | 2.12#4 | B | **回测指标汇总**：年化、波动、最大回撤、夏普 | S8 | implemented_task | R2-S8-T02 |
| REF-2.12#5 | 2.12#5 | B | **本地数据库每日更新** | S7 | implemented_task | R2-S7-T02 |
| REF-2.12#6 | 2.12#6 | A | **诚实声明「缺数据库文件无法运行」** | — | implemented_task | R2-S7-T02 |
| REF-2.12#7 | 2.12#7 | C | **PyQt5 桌面 UI** | — | excluded_by_spec | C 级且 §5 明确不学：已有 pywebview/Capacitor/浏览器三端，不引入 PyQt5。 |
| REF-2.12#8 | 2.12#8 | B | **多策略（多因子/风格轮动/CTA）** | S6 | implemented_task | R2-S6-T02 |

## §3 跨项目模式

| ID | 条目 | 处置 | 任务 |
|---|---|---|---|
| P01 | 意愿 ≠ 容量 | implemented_task | R2-S1-T01、R2-S1-T03 |
| P02 | 阈值要有方法论 | implemented_task | R2-S1-T02 |
| P03 | 「已执行」标签 | implemented_task | R2-S2-T03 |
| P04 | 时序 CV 要 purge | implemented_task | R2-S2-T01、R2-S2-T02 |
| P05 | 优化器是一族 | implemented_task | R2-S3-T01 |
| P06 | 换手约束 | implemented_task | R2-S3-T01、R2-S3-T02 |
| P07 | 规则基线 → AI 复核 | implemented_task | R2-S5-T02 |
| P08 | trace 贯穿 | implemented_task | R2-S5-T01 |
| P09 | 断网降级 | implemented_task | R2-S7-T02 |
| P10 | IC 衰减 | implemented_task | R2-S6-T02 |
| P11 | 方差降权 | implemented_task | R2-S6-T02 |
| P12 | 一份 YAML 跑全流程 | implemented_task | R2-S6-T03 |
| P13 | 数据健康检查 | implemented_task | R2-S6-T03 |
| P14 | 分层框架图 | implemented_task | R2-S14-T02 |
| P15 | 技能可 diff 可回滚 | implemented_task | R2-S5-T04、R2-S14-T03 |
| P16 | skill + llms.txt | implemented_task | R2-S14-T01、R2-S14-T03 |

## §4 接缝 G1–G14

| ID | 条目 | 处置 | 任务 |
|---|---|---|---|
| G1 | 意愿与容量揉成一个分数，无封顶 | implemented_task | R2-S1-T01、R2-S1-T03 |
| G2 | 分档阈值无方法论、无校准记录 | implemented_task | R2-S1-T02 |
| G3 | walk-forward 无 purge/embargo，无 PSR/DSR | implemented_task | R2-S2-T01、R2-S2-T02、R2-S2-T03 |
| G4 | 优化器仅 max_sharpe / min_volatility，无换手/数量约束 | implemented_task | R2-S3-T01、R2-S3-T02 |
| G5 | 抽取块无 pending/confirmed、无来源方法 | implemented_task | R2-S4-T01 |
| G6 | 记忆注入无模式开关与排序上限 | implemented_task | R2-S4-T02 |
| G7 | 无 `trace_id`（有 `run_id`） | implemented_task | R2-S5-T01 |
| G8 | 投研链无「规则基线先行」 | implemented_task | R2-S5-T02 |
| G9 | 单期 IC，无衰减曲线与方差降权 | implemented_task | R2-S6-T02 |
| G10 | 无 `check_data_health`、无 workflow YAML | implemented_task | R2-S6-T03 |
| G11 | 回测图缺水下曲线/月度热力图 | implemented_task | R2-S8-T03 |
| G12 | 合规缺收益表述扫描与人工复核标志 | implemented_task | R2-S8-T01 |
| G13 | 无 AGENTS.md / llms.txt / skills / paper / 架构图 | implemented_task | R2-S14-T01、R2-S14-T02 |
| G14 | 报告导出无 PPTX | implemented_task | R2-S8-T03 |

## §5–§17 与用户要求

| ID | 条目 | 处置 | 任务 |
|---|---|---|---|
| N001 | 工具取数、[n] 证据、缺证据阻断、实盘双保险、国产模型/数据源、ReAct、证据闸、DEMO 零密钥不变 | implemented_task | R2-S15-T01、R2-S15-T03 |
| N002 | DRL/LoRA/Riskfolio复杂整数约束族/RD-Agent/PyQt 不进课堂主线并在文档写明 | implemented_task | R2-S14-T02、R2-S14-T04 |
| N003 | 新公式进常量区并注明来源 | implemented_task | R2-S1-T01、R2-S2-T02、R2-S6-T02 |
| N004 | 新模块先有 pytest 可跑金样 | implemented_task | R2-S0-T02、R2-S15-T03 |
| N005 | DEMO 模式不新增联网依赖 | implemented_task | R2-S5-T02、R2-S7-T01、R2-S15-T01 |
| N006 | 教学可见优先于模型更强 | implemented_task | R2-S3-T03、R2-S8-T03、R2-S14-T02 |
| N007 | 所有评测数字标 executed 真假 | implemented_task | R2-S2-T03、R2-S14-T03 |
| N008 | capacity.py 纯函数公式与 <40/<70/≥70 分带 guidance | implemented_task | R2-S1-T01 |
| N009 | 应急资金移出意愿分并补收入/支出/计划投入，可选不填 unknown 不封顶标注未评估 | implemented_task | R2-S1-T01、R2-S1-T03 |
| N010 | test_capacity.py ≥12 金样覆盖指定边界与拒绝用例 | implemented_task | R2-S1-T01 |
| N011 | calibrate_bands.py Beta(2.5,2.5) n=20000 seed=42 三分位，risk_bands.json 字段与旧切点对比 | implemented_task | R2-S1-T02 |
| N012 | 投顾页显示档位/容量档/护栏改写/理由且 input 边填边算未保存不落库 | implemented_task | R2-S1-T03 |
| N013 | R2–R5 模板标的池/单票/股债现区间/优化器集合作为 S3 输入 | implemented_task | R2-S1-T02、R2-S3-T02 |
| N014 | purged.py 三 splitter sklearn .split 协议与 apply_embargo 多单位 | implemented_task | R2-S2-T01 |
| N015 | sharpe_stats.py PSR/DSR Bailey & López de Prado 并注依据 | implemented_task | R2-S2-T02 |
| N016 | cpcv.py N组K折组合路径 OOS Sharpe 分布与 5% 分位 | implemented_task | R2-S2-T02 |
| N017 | walkforward 2y/6m/4折保留，默认 purge=标签窗口 embargo=5 | implemented_task | R2-S2-T03 |
| N018 | meta.json 增 executed/reason/n_trials/embargo_bars，验收 executed 为真 | implemented_task | R2-S2-T03 |
| N019 | common-mistakes 8 条与 choosing-a-splitter 四类决策树 | implemented_task | R2-S2-T04 |
| N020 | 公开时序金样（真实公开指数10年）报 PSR/DSR/CI 并标已执行 | implemented_task | R2-S2-T04 |
| N021 | SKILL 写明 purged CV 时机与 evaluation_times 构造 | implemented_task | R2-S2-T04、R2-S14-T03 |
| N022 | test_purged≥10、test_sharpe_stats 解析对拍、qrun 含 DSR | implemented_task | R2-S2-T01、R2-S2-T02、R2-S6-T03 |
| N023 | 优化器族 hrp/herc(可选落地)/cvar/bl/min_turnover/max_assets | implemented_task | R2-S3-T01、R2-S3-T02 |
| N024 | 可视化选择树 R×标的数×相关性→模式+为什么 | implemented_task | R2-S3-T02、R2-S3-T03 |
| N025 | 滚动12月权重漂移矩阵热力图与风险贡献百分比 | implemented_task | R2-S3-T01、R2-S3-T03 |
| N026 | cookbook 投顾五步页 | implemented_task | R2-S8-T03 |
| N027 | 每 mode≥3 金样、换手前后对比与漂移图入报告、ef 走 pypfopt | implemented_task | R2-S3-T01、R2-S3-T02、R2-S3-T03 |
| N028 | extraction_items 精确字段/枚举与文本层→LLM→可选 OCR 链 | implemented_task | R2-S4-T01 |
| N029 | 前端状态徽标/来源方法、报告只认 confirmed、G2 不变 | implemented_task | R2-S4-T01 |
| N030 | memory.retrieval_mode none/full_history/lexical_rag 默认 lexical top-4，none 可用工具 | implemented_task | R2-S4-T02 |
| N031 | retrieval_eval.py 20 题命中率/token/一致性，离线已执行模型未执行 | implemented_task | R2-S4-T02 |
| N032 | 权威事实先附打标、历史仅辅助 | implemented_task | R2-S4-T02 |
| N033 | done 前 sources 事件与前端来源折叠块 e2e | implemented_task | R2-S4-T03 |
| N034 | trace_id 贯穿 run/tool/report/audit 落 agent_runs 加列与前端按 trace 聚合 | implemented_task | R2-S5-T01 |
| N035 | 规则基线先行 AI 复核、无密钥仅基线、共识作 BL 观点 | implemented_task | R2-S5-T02 |
| N036 | 记忆分层与 session/memory/tool 来源标签 | implemented_task | R2-S5-T03 |
| N037 | on_tool_before/on_tool_after/on_run_end Python 函数钩子 | implemented_task | R2-S5-T03 |
| N038 | prompts/*.md 版本化、30 金样 eval_skills 对照与合并前 diff 审阅 | implemented_task | R2-S5-T04 |
| N039 | ACP 信封字段与 agent_messages 表 | implemented_task | R2-S5-T01 |
| N040 | 158 表达式三组 name/expr/window FactorEngine 并注明风格非复现数据集 | implemented_task | R2-S6-T01 |
| N041 | ic_decay 1..10 曲线+半衰期与多模型方差降权（LightGBM 可选） | implemented_task | R2-S6-T02 |
| N042 | check_data_health 缺失/跳变/停牌/重复日期红黄绿可配阈值 | implemented_task | R2-S6-T03 |
| N043 | workflow.yaml+scripts/qrun.py 全流程与指标表 | implemented_task | R2-S6-T03 |
| N044 | train/trade/test 三产物目录与三级风控表 | implemented_task | R2-S6-T03、R2-S6-T02 |
| N045 | 5 手算因子对拍、合成 IC 单调衰减、qrun DSR、坏数据报红 | implemented_task | R2-S6-T01、R2-S6-T02、R2-S6-T03 |
| N046 | 100 条公开去标识情绪样本词典/模型/人工一致率与执行状态标签 | implemented_task | R2-S7-T01 |
| N047 | 周度卡四输入契约+无密钥可跑+红色演示警示+美股/A股差异 | implemented_task | R2-S7-T02 |
| N048 | README 社区 MCP 工具只读/密钥目录，本服务继续只读 | implemented_task | R2-S7-T03 |
| N049 | AKShare/东财/同花顺→快照→演示三档降级表前端可见 e2e | implemented_task | R2-S7-T02 |
| N050 | 收益表述扫描（保证/稳赚/无风险/年化XX%必达）≥6用例与 needs_human_review | implemented_task | R2-S8-T01 |
| N051 | R 等级两策略卡+金额/区间回测 | implemented_task | R2-S8-T02 |
| N052 | 净值对比/水下回撤/月度热力/风险收益四图 e2e | implemented_task | R2-S8-T03、R2-S8-T04 |
| N053 | python-pptx 导出带 sha 与体积预算条目 | implemented_task | R2-S8-T03 |
| N054 | 投顾五步页 | implemented_task | R2-S8-T03 |
| N055 | AGENTS.md / llms.txt / llms-full.txt / SKILL / DESIGN / architecture.mmd | implemented_task | R2-S14-T01、R2-S14-T02、R2-S14-T03 |
| N056 | common-mistakes / choosing-a-splitter / choosing-an-optimizer / paper 只读 | implemented_task | R2-S2-T04、R2-S14-T02 |
| N057 | tools/prose_gate.py 口径/禁词并入 CI、eval/results/package RESULTS+raw | implemented_task | R2-S14-T03、R2-S14-T04 |
| N058 | SECURITY.md 威胁模型摘要与 README.en.md 六段英译 | implemented_task | R2-S14-T01 |
| N059 | 课堂演示：容量边填边算+四图+选择树、DRL 不开 | implemented_task | R2-S15-T01 |
| N060 | 个人研究：CPCV+DSR+IC衰减+换手约束 | implemented_task | R2-S15-T01 |
| N061 | 离线无网：全部金样/演示数据、MCP 只读、词典情绪 | implemented_task | R2-S15-T01 |
| N062 | 低端 Android：OCR 关、回测折数降 2、图表轻量 | implemented_task | R2-S6-T04、R2-S15-T01 |
| N063 | 合规审查：合规四项+needs_human_review+trace 导出 | implemented_task | R2-S5-T01、R2-S8-T01、R2-S15-T01 |
| N064 | 教学不构成建议与实盘默认关闭双保险不变 | implemented_task | R2-S15-T01 |
| N065 | BL 观点来自课堂辩论须报告明示 | implemented_task | R2-S3-T02 |
| N066 | DSR n_trials 必须真实记录试验次数 | implemented_task | R2-S2-T03、R2-S6-T03 |
| N067 | Beta 参考人群非真实投资者分布写 README | implemented_task | R2-S1-T02、R2-S1-T03 |
| N068 | 情绪样本去标识不含个人信息 | implemented_task | R2-S7-T01 |
| N069 | PPTX 导出增加体积预算条目 | implemented_task | R2-S8-T03 |
| N070 | 技能合并前必须 diff 审阅 | implemented_task | R2-S5-T04 |
| N071 | 100% 无遗漏梳理任务清单：优先级/可分配/依赖/验收/4–8h/最小单元 | implemented_task | R2-S0-T01、R2-S14-T04、R2-S15-T03 |
| N072 | 遵循现有栈/规范/目录、不随意加依赖、Ruff 与前端现有门禁零警告零错误 | implemented_task | R2-S0-T01、R2-S15-T03 |
| N073 | 逐模块测试/边界/覆盖率不低于基线/无回归/100%通过才下一模块并留存记录 | implemented_task | R2-S15-T03、R2-S0-T02、R2-S1-T03、R2-S2-T04、R2-S3-T03、R2-S4-T03、R2-S5-T05、R2-S6-T04、R2-S7-T03、R2-S8-T04、R2-S14-T04 |
| N074 | Git 工作流及时按任务粒度提交 type(scope): description 与项目正文规范 | implemented_task | R2-S0-T01、R2-S15-T03 |
| N075 | 全链路联调、兼容/性能统一基准实测达方案数值、构建打包启动无报错 | implemented_task | R2-S15-T01、R2-S15-T02 |
| N076 | 可部署正式版+变更说明（位置/内容/目的）+测试报告（全用例/性能/兼容）可追溯 | implemented_task | R2-S15-T03 |

## 6. 第二轮追溯闭环（S14-T04）

- **源文档 SHA256 核验**：`c152c7871c990823c8b2779294785444bb5fa65eba1728a77e61cae174fa5ea2` 与方案原件一致（`round2_traceability.json::source_sha256_verified=true`）。
- **处置闭环**：§2 参照表 142 行（127 `implemented_task` + 1 `preserved_existing` + 14 `excluded_by_spec`，C 级排除均有 §5/级别依据）、16 条跨项目模式、14 个接缝、76 条规范条目全部 100% 有处置；38 个原子任务均登记在 `round2_plan.json` 与 `TASKS.md`，每任务 4–8h 且依赖关系闭合，`unmapped_actionable=0`。
- **门禁闭环**：`tools/prose_gate.py`、`scripts/verify_docs_links.py`、`scripts/sync_llms_docs.py --check`、`scripts/sync_api_docs.py --check`、`scripts/verify_doc_examples.py`、`scripts/build_results_package.py --check` 全绿；`.github/workflows/ci.yml` + `.github/workflows/docs.yml` 双工作流接入上述门禁（外部 codecov/CodeFactor 无账号未启用，如实说明）。
- **诚实边界**：真实 LLM 模型打分、真实消融 A–E 组与 Tushare/同花顺真实联网均标注 `executed=false`（needs your API key 或外部条件），详见 `eval/results/package/RESULTS.md`。
