# 第二轮深度优化正式变更说明（ROUND2_CHANGELOG.md）

> 权威基线：`eb2ae77`（源文档 `round2_traceability.json::baseline_commit`）；当前分支 HEAD：`08d88729d7848c40dafb9367662d16c89eea77f1`。
> 外部合并披露：`main` 当前为 `5620b03116c28d41f4de56253575eca389e7c8fc`（外部 PR #6/#7 已先后将本分支阶段性成果合并入 main），`main..HEAD` 另有 1 个提交；本说明覆盖 `git diff eb2ae77..HEAD` 的**全部 288 个变更文件（100%）**。
> 每个原子任务一次合规提交，提交信息符合 `scripts/verify_commit_message.py`；提交范围校验 `--range eb2ae77..HEAD` 通过。

## 1. 任务→提交映射（38 个任务，各恰好 1 个合规提交）

| 任务 ID | 提交 SHA | 提交标题 | 状态 |
|---|---|---|---|
| `R2-S0-T01` | `
810cbfde647` | fix(docs): 恢复治理台账并统一版本与任务守卫口径 | completed |
| `R2-S0-T02` | `
e6f6fb260d0` | chore(ci): 校准许可证与覆盖率门禁并留存 S0 全绿基线 | completed |
| `R2-S1-T01` | `
b5b7194d20a` | feat(backend): 新增风险容量纯函数与独立意愿计分护栏 | completed |
| `R2-S1-T02` | `
d7b5c32f25f` | feat(backend): 实现 Beta 分带校准与 R2–R5 策略模板 | completed |
| `R2-S1-T03` | `
746b23c3b17` | feat(frontend): 接入容量护栏 API、投顾页边填边算与 S1 全量门禁 | completed |
| `R2-S2-T01` | `
8a46a41691d` | feat(backend): 实现 Purged/Embargo 三类时序切分器 | completed |
| `R2-S2-T02` | `
01bd947515a` | feat(backend): 实现 PSR/DSR 统计修正与 CPCV 回测路径重建 | completed |
| `R2-S2-T03` | `
440dec894d8` | feat(backend): walk-forward 接入 purge/embargo 与真实试验 DSR 协议 | completed |
| `R2-S2-T04` | `
2ee39a2f40c` | test(eval): 固化公开十年指数金样与 S2 防泄漏文档和模块门禁 | completed |
| `R2-S3-T01` | `
5cf29981816` | feat(backend): 实现组合优化器族与风险诊断扩展 | completed |
| `R2-S3-T02` | `
06f0db1085d` | feat(backend): 接入优化器选择树、辩论 BL 观点与组合审计报告 | completed |
| `R2-S3-T03` | `
1705f5c1777` | feat(frontend): 投顾页接入优化器族选择树与风险诊断面板 | completed |
| `R2-S4-T01` | `
1479d912c34` | feat(backend): 实现证据账本状态机、降级链与 confirmed 报告门禁 | completed |
| `R2-S4-T02` | `
f762f269309` | feat(backend): 实现检索三模式、权威档案优先与 20 题离线自评 | completed |
| `R2-S4-T03` | `
59707569d72` | feat(backend): 实现流式 sources 事件、来源折叠块与 S4 模块门禁 | completed |
| `R2-S5-T01` | `
75f74de75d9` | feat(backend): 实现 trace_id 贯穿、ACP 消息信封与运行聚合导出 | completed |
| `R2-S5-T02` | `
14a1998aa23` | feat(backend): 实现四维规则基线、AI 复核补充与共识转 BL 观点 | completed |
| `R2-S5-T03` | `
5f51e4e7198` | feat(backend): 实现三层记忆来源标签、Python 函数钩子与权限证据对齐 | completed |
| `R2-S5-T04` | `
505c269fe7b` | feat(backend): 实现 30 金样技能演化对照、diff 审阅哈希门禁与版本回滚 | completed |
| `R2-S5-T05` | `
f8d770106bf` | test(backend): 完成 S5 四路径协作链集成测试与模块门禁 | completed |
| `R2-S6-T01` | `
8387bd41e8c` | feat(backend): 实现三组 158 条 Alpha158 风格因子与 AST 安全引擎 | completed |
| `R2-S6-T02` | `
e3dc34e1c3e` | feat(backend): 实现 IC 衰减半衰期、方差降权、多策略并排与三级风控 | completed |
| `R2-S6-T03` | `
9335e3c537a` | feat(backend): 实现数据健康检查与 qrun YAML 三阶段工作流 | completed |
| `R2-S6-T04` | `
121d2ac2e52` | feat(backend): 补齐 IC 曲线报告图、场景化量化降载与 S6 模块门禁 | completed |
| `R2-S7-T01` | `
dc64f7d20d1` | feat(backend): 构建 100 条去标识公开财经新闻情绪小基准与词典基线 | completed |
| `R2-S7-T02` | `
dde48dd8f26` | feat(backend): 实现周度演示卡、三档数据源降级表与快照每日时效更新 | completed |
| `R2-S7-T03` | `
b78382bf12a` | feat(backend): 实现外部 MCP 启动故障隔离监督器、社区工具目录与 S7 模块门禁 | completed |
| `R2-S8-T01` | `
cf840090374` | feat(backend): 增强收益表述规则、人工复核标志与报告合规审查链联动 | completed |
| `R2-S8-T02` | `
576b15c75c7` | feat(backend): 实现两策略推荐卡、同源区间回测与本地教学模拟信号消息中心 | completed |
| `R2-S8-T03` | `
fe6f2453cf5` | feat(backend): 实现回测四图、PPTX 导出（含 sha 与体积预算）与投顾五步教程 | completed |
| `R2-S8-T04` | `
48dd60dd43c` | test(backend): 完成 S8 前端构建冒烟、合规审查链 e2e 与模块门禁 | completed |
| `R2-S14-T01` | `
b977bad7b1d` | docs(backend): 编写 AGENTS/llms/SECURITY/README.en 与代码生成的模型预设目录 | completed |
| `R2-S14-T02` | `
34e28be7154` | docs(backend): 完成五层设计文档、双决策树、离线架构图与 paper 只读库 | completed |
| `R2-S14-T03` | `
4ae3ed41d8f` | docs(backend): 完善 SKILL、公开 API 三方钉子、文档代码块 e2e 与研究成果包 | completed |
| `R2-S14-T04` | `
e425a23ada2` | docs(ci): 实现 prose_gate、链接锚点门禁与 CI 双工作流并收官 S14 | completed |
| `R2-S15-T01` | `
b7cd370369f` | test(backend): 完成第二轮跨模块全链路联调、五场景适配与五条红线验收 | completed |
| `R2-S15-T02` | `08d88729d784` | perf(backend): 完成统一基准性能校验、兼容性验证与真实构建打包启动 | completed |
| `R2-S15-T03` | `08d88729d784` | test(backend): 生成正式变更说明/全量测试报告并完成最终提交与洁净度核验 | completed |

## 2. 逐文件变更清单（位置 / 变更类型 / 关联任务 / 修改内容与目的）

| 文件路径 | 类型 | 关联任务 | 修改内容与目的 |
|---|---|---|---|
| `.github/workflows/ci.yml` | M | R2-S14-T04 | 配置/打包/工作流：实现 prose_gate、链接/纸库门禁并接入 CI 双工作流 |
| `.github/workflows/docs.yml` | A | R2-S14-T04 | 配置/打包/工作流：实现 prose_gate、链接/纸库门禁并接入 CI 双工作流 |
| `.dockerignore` | M | R2-S15-T02 | 配置/打包/工作流：随第二轮 Docker 镜像更新构建上下文忽略项 |
| `.gitattributes` | A | R2-S14-T04 | 配置/打包/工作流：锁定哈希冻结产物行尾（paper 只读库与公开金样 CSV），保证检出字节与 manifest SHA256 一致 |
| `.gitignore` | M | R2-S0-T02 | 配置/打包/工作流：修复基线门禁、重建复杂度基线并留存覆盖率与性能基准 |
| `AGENTS.md` | A | R2-S14-T01 | 文档与治理台账：编写 AGENTS/llms/SECURITY/README.en 与模型/工具目录 |
| `CHANGELOG.md` | A | R2-S15-T02, R2-S15-T01, R2-S14-T04, R2-S14-T03, R2-S14-T02, R2-S14-T01, R2-S8-T04, R2-S8-T03, R2-S8-T02, R2-S8-T01, R2-S7-T03, R2-S7-T02, R2-S7-T01, R2-S6-T04, R2-S6-T03, R2-S6-T02, R2-S6-T01, R2-S5-T05, R2-S5-T04, R2-S5-T03, R2-S5-T02, R2-S5-T01, R2-S4-T03, R2-S4-T02, R2-S4-T01, R2-S0-T01, R2-S15-T03 | 文档与治理台账：统一基准环境性能校验、兼容性与构建打包启动验证；执行第二轮全链路联调与五场景适配验收 |
| `Dockerfile` | M | R2-S15-T02 | 配置/打包/工作流：更新第二轮 Docker 镜像并附带冻结卡带 |
| `CITATION.cff` | A | R2-S14-T03 | 配置/打包/工作流：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `README.en.md` | A | R2-S14-T01 | 文档与治理台账：编写 AGENTS/llms/SECURITY/README.en 与模型/工具目录 |
| `README.md` | M | R2-S14-T03, R2-S14-T02, R2-S14-T01, R2-S7-T03, R2-S7-T02, R2-S1-T03, R2-S0-T01 | 文档与治理台账：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包；完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `SECURITY.md` | A | R2-S14-T01 | 文档与治理台账：编写 AGENTS/llms/SECURITY/README.en 与模型/工具目录 |
| `backend/__init__.py` | M | R2-S0-T01 | 后端核心实现：恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `backend/analysis/sentiment.py` | A | R2-S7-T01 | 后端核心实现：构建 100 条去标识公开新闻情绪小基准 |
| `backend/analysis/weekly_demo.py` | A | R2-S7-T02 | 后端核心实现：实现周度演示卡、三档数据源降级表与数据时效更新说明 |
| `backend/api/advisor.py` | M | R2-S8-T03, R2-S8-T02, R2-S8-T01, R2-S5-T02, R2-S3-T03, R2-S3-T02, R2-S1-T03 | 后端核心实现：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算；实现两策略推荐卡、回测指标与本地信号消息中心 |
| `backend/api/agent.py` | M | R2-S5-T01, R2-S4-T03, R2-S4-T02 | 后端核心实现：实现 trace_id 贯穿、ACP 消息信封与运行记录聚合；实现流式 sources 事件、前端来源折叠块与 S4 门禁 |
| `backend/api/core.py` | M | R2-S7-T03 | 后端核心实现：补齐 MCP 目录/启动故障隔离与 S7 模块门禁 |
| `backend/api/data.py` | M | R2-S7-T02 | 后端核心实现：实现周度演示卡、三档数据源降级表与数据时效更新说明 |
| `backend/api/extraction.py` | M | R2-S4-T01 | 后端核心实现：实现 extraction_items 状态机、降级链与 confirmed 报告门禁 |
| `backend/api/reports.py` | M | R2-S8-T03 | 后端核心实现：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `backend/api/routing.py` | M | R2-S1-T03 | 后端核心实现：接入投顾护栏 API、边填边算前端与 S1 模块门禁 |
| `backend/app.py` | M | R2-S1-T03 | 后端核心实现：接入投顾护栏 API、边填边算前端与 S1 模块门禁 |
| `backend/audit/evidence.py` | M | R2-S3-T02 | 后端核心实现：实现优化器选择树、辩论观点转 BL 与报告诊断块 |
| `backend/audit/models.py` | M | R2-S8-T04, R2-S8-T01, R2-S5-T01 | 后端核心实现：完成 S8 前端冒烟与合规审查链 e2e 及模块门禁；增强收益表述规则、人工复核标志与合规链联动 |
| `backend/audit/service.py` | M | R2-S8-T04, R2-S8-T01, R2-S5-T01, R2-S3-T02 | 后端核心实现：完成 S8 前端冒烟与合规审查链 e2e 及模块门禁；增强收益表述规则、人工复核标志与合规链联动 |
| `backend/audit/store.py` | M | R2-S5-T01 | 后端核心实现：实现 trace_id 贯穿、ACP 消息信封与运行记录聚合 |
| `backend/config.py` | M | R2-S15-T01, R2-S8-T04, R2-S8-T03, R2-S6-T04, R2-S4-T02, R2-S4-T01 | 后端核心实现：执行第二轮全链路联调与五场景适配验收；完成 S8 前端冒烟与合规审查链 e2e 及模块门禁 |
| `backend/data/degradation.py` | A | R2-S7-T02 | 后端核心实现：实现周度演示卡、三档数据源降级表与数据时效更新说明 |
| `backend/data/precompute.py` | M | R2-S7-T02 | 后端核心实现：实现周度演示卡、三档数据源降级表与数据时效更新说明 |
| `backend/db.py` | M | R2-S8-T02, R2-S5-T01, R2-S4-T01, R2-S1-T03 | 后端核心实现：实现两策略推荐卡、回测指标与本地信号消息中心；实现 trace_id 贯穿、ACP 消息信封与运行记录聚合 |
| `backend/engine/committee.py` | M | R2-S5-T02 | 后端核心实现：实现四维规则基线→AI 复核与多空共识转观点 |
| `backend/engine/compactor.py` | M | R2-S5-T03 | 后端核心实现：实现三层记忆来源标签、可脚本化 hooks 与权限对齐 |
| `backend/engine/context.py` | M | R2-S5-T03 | 后端核心实现：实现三层记忆来源标签、可脚本化 hooks 与权限对齐 |
| `backend/engine/debate.py` | M | R2-S5-T02 | 后端核心实现：实现四维规则基线→AI 复核与多空共识转观点 |
| `backend/engine/events.py` | M | R2-S4-T03 | 后端核心实现：实现流式 sources 事件、前端来源折叠块与 S4 门禁 |
| `backend/engine/gateway.py` | M | R2-S15-T01 | 后端核心实现：执行第二轮全链路联调与五场景适配验收 |
| `backend/engine/hooks.py` | A | R2-S5-T03 | 后端核心实现：实现三层记忆来源标签、可脚本化 hooks 与权限对齐 |
| `backend/engine/memory_layers.py` | A | R2-S5-T03 | 后端核心实现：实现三层记忆来源标签、可脚本化 hooks 与权限对齐 |
| `backend/engine/react.py` | M | R2-S5-T03, R2-S5-T01, R2-S4-T03 | 后端核心实现：实现三层记忆来源标签、可脚本化 hooks 与权限对齐；实现 trace_id 贯穿、ACP 消息信封与运行记录聚合 |
| `backend/engine/rule_baseline.py` | A | R2-S5-T02 | 后端核心实现：实现四维规则基线→AI 复核与多空共识转观点 |
| `backend/engine/runs.py` | M | R2-S5-T01 | 后端核心实现：实现 trace_id 贯穿、ACP 消息信封与运行记录聚合 |
| `backend/engine/tool_calls.py` | M | R2-S5-T01 | 后端核心实现：实现 trace_id 贯穿、ACP 消息信封与运行记录聚合 |
| `backend/extraction/extract.py` | M | R2-S4-T01 | 后端核心实现：实现 extraction_items 状态机、降级链与 confirmed 报告门禁 |
| `backend/extraction/items.py` | A | R2-S4-T01 | 后端核心实现：实现 extraction_items 状态机、降级链与 confirmed 报告门禁 |
| `backend/mcp/connection.py` | M | R2-S7-T03 | 后端核心实现：补齐 MCP 目录/启动故障隔离与 S7 模块门禁 |
| `backend/mcp/supervisor.py` | A | R2-S15-T01, R2-S7-T03 | 后端核心实现：执行第二轮全链路联调与五场景适配验收；补齐 MCP 目录/启动故障隔离与 S7 模块门禁 |
| `backend/memory/retrieval.py` | A | R2-S4-T02 | 后端核心实现：实现检索三模式、权威档案优先与 20 题检索自评 |
| `backend/quant/alpha158.py` | A | R2-S6-T01 | 后端核心实现：实现三组 158 条 Alpha158 风格因子与安全表达式引擎 |
| `backend/quant/backtest.py` | M | R2-S6-T02, R2-S2-T03 | 后端核心实现：实现 IC 衰减、方差降权、多策略并排与三级风控；接入 walk-forward purge/embargo/DSR 与 meta.json executed 协议 |
| `backend/quant/backtest_charts.py` | A | R2-S8-T03 | 后端核心实现：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `backend/quant/capacity.py` | A | R2-S1-T02, R2-S1-T01 | 后端核心实现：实现 Beta 分带校准、risk_bands.json 与 R2–R5 模板；实现容量分/封顶纯函数、独立意愿题与金样 |
| `backend/quant/compliance.py` | M | R2-S8-T01 | 后端核心实现：增强收益表述规则、人工复核标志与合规链联动 |
| `backend/quant/cpcv.py` | A | R2-S2-T02 | 后端核心实现：实现 PSR/DSR 解析公式与 CPCV 路径重建 |
| `backend/quant/data_health.py` | A | R2-S6-T03 | 后端核心实现：实现数据健康检查与 qrun workflow YAML 三阶段工作流 |
| `backend/quant/factors.py` | M | R2-S6-T01 | 后端核心实现：实现三组 158 条 Alpha158 风格因子与安全表达式引擎 |
| `backend/quant/fixtures.py` | M | R2-S6-T02 | 后端核心实现：实现 IC 衰减、方差降权、多策略并排与三级风控 |
| `backend/quant/optimizer_modes.py` | A | R2-S3-T03, R2-S3-T02, R2-S3-T01 | 后端核心实现：投顾页优化器选择树与漂移/风险贡献可视化及 S3 门禁；实现优化器选择树、辩论观点转 BL 与报告诊断块 |
| `backend/quant/optimizer_selection.py` | A | R2-S3-T03, R2-S3-T02 | 后端核心实现：投顾页优化器选择树与漂移/风险贡献可视化及 S3 门禁；实现优化器选择树、辩论观点转 BL 与报告诊断块 |
| `backend/quant/portfolio.py` | M | R2-S3-T01 | 后端核心实现：实现优化器族、风险模型选项、6 类风险口径与组合诊断 |
| `backend/quant/purged.py` | A | R2-S2-T01 | 后端核心实现：实现 PurgedKFold/PurgedGroupKFold/WalkForwardSplit 与 embargo |
| `backend/quant/research_metrics.py` | A | R2-S6-T04, R2-S6-T03, R2-S6-T02 | 后端核心实现：补齐 IC 曲线图、场景化降载与 S6 模块门禁；实现数据健康检查与 qrun workflow YAML 三阶段工作流 |
| `backend/quant/risk_bands.json` | A | R2-S1-T02 | 后端核心实现：实现 Beta 分带校准、risk_bands.json 与 R2–R5 模板 |
| `backend/quant/sharpe_stats.py` | A | R2-S2-T03, R2-S2-T02 | 后端核心实现：接入 walk-forward purge/embargo/DSR 与 meta.json executed 协议；实现 PSR/DSR 解析公式与 CPCV 路径重建 |
| `backend/quant/strategy_recommend.py` | A | R2-S8-T02 | 后端核心实现：实现两策略推荐卡、回测指标与本地信号消息中心 |
| `backend/quant/walkforward.py` | M | R2-S2-T04, R2-S2-T03 | 后端核心实现：落地公开时序金样、S2 文档/SKILL 初稿与模块门禁；接入 walk-forward purge/embargo/DSR 与 meta.json executed 协议 |
| `backend/quant/workflow.py` | A | R2-S6-T04, R2-S6-T03 | 后端核心实现：补齐 IC 曲线图、场景化降载与 S6 模块门禁；实现数据健康检查与 qrun workflow YAML 三阶段工作流 |
| `backend/reports/charts.py` | M | R2-S8-T03 | 后端核心实现：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `backend/reports/docx_report.py` | M | R2-S3-T02 | 后端核心实现：实现优化器选择树、辩论观点转 BL 与报告诊断块 |
| `backend/reports/models.py` | M | R2-S8-T03, R2-S6-T04, R2-S4-T01, R2-S3-T02 | 后端核心实现：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算；补齐 IC 曲线图、场景化降载与 S6 模块门禁 |
| `backend/reports/portfolio_blocks.py` | A | R2-S8-T03, R2-S6-T04, R2-S3-T02 | 后端核心实现：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算；补齐 IC 曲线图、场景化降载与 S6 模块门禁 |
| `backend/reports/pptx_report.py` | A | R2-S8-T03 | 后端核心实现：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `backend/reports/service.py` | M | R2-S15-T01, R2-S8-T04, R2-S8-T03, R2-S8-T01, R2-S5-T01, R2-S4-T01, R2-S3-T02, R2-S0-T01 | 后端核心实现：执行第二轮全链路联调与五场景适配验收；完成 S8 前端冒烟与合规审查链 e2e 及模块门禁 |
| `backend/reports/store.py` | M | R2-S5-T01 | 后端核心实现：实现 trace_id 贯穿、ACP 消息信封与运行记录聚合 |
| `backend/reports/templates/report.html.j2` | M | R2-S3-T02 | 后端核心实现：实现优化器选择树、辩论观点转 BL 与报告诊断块 |
| `backend/reports/xlsx_report.py` | M | R2-S3-T02 | 后端核心实现：实现优化器选择树、辩论观点转 BL 与报告诊断块 |
| `backend/scenarios.py` | M | R2-S6-T04, R2-S4-T01 | 后端核心实现：补齐 IC 曲线图、场景化降载与 S6 模块门禁；实现 extraction_items 状态机、降级链与 confirmed 报告门禁 |
| `backend/tools/advisor.py` | M | R2-S3-T03, R2-S3-T02, R2-S1-T01, R2-S1-T03 | 后端核心实现：投顾页优化器选择树与漂移/风险贡献可视化及 S3 门禁；实现优化器选择树、辩论观点转 BL 与报告诊断块 |
| `backend/tools/advisor_assessment.py` | A | R2-S1-T03 | 后端核心实现：接入投顾护栏 API、边填边算前端与 S1 模块门禁 |
| `backend/trace.py` | A | R2-S5-T01 | 后端核心实现：实现 trace_id 贯穿、ACP 消息信封与运行记录聚合 |
| `config.yaml.example` | M | R2-S8-T04, R2-S8-T03, R2-S4-T02, R2-S4-T01, R2-S1-T03 | 配置/打包/工作流：完成 S8 前端冒烟与合规审查链 e2e 及模块门禁；实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `desktop/finagent.spec` | M | R2-S8-T03 | 配置/打包/工作流：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `docs/DESIGN.md` | A | R2-S14-T03, R2-S14-T02 | 文档与治理台账：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包；完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `docs/FAQ.md` | A | R2-S14-T02 | 文档与治理台账：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `docs/PROJECTS.md` | A | R2-S14-T02 | 文档与治理台账：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `docs/SETUP.md` | A | R2-S14-T02 | 文档与治理台账：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `docs/TUTORIAL.md` | A | R2-S14-T03, R2-S14-T02 | 文档与治理台账：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包；完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `docs/USE_CASES.md` | A | R2-S14-T02 | 文档与治理台账：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `docs/api.md` | A | R2-S14-T03 | 文档与治理台账：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `docs/architecture.html` | A | R2-S14-T02 | 文档与治理台账：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `docs/architecture.mmd` | A | R2-S14-T02 | 文档与治理台账：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `docs/bench/competitor_comparison.md` | A | R2-S14-T03 | 文档与治理台账：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `docs/bench/round2_baseline_core.json` | A | R2-S0-T02 | 文档与治理台账：修复基线门禁、重建复杂度基线并留存覆盖率与性能基准 |
| `docs/bench/round2_baseline_startup.json` | A | R2-S0-T02 | 文档与治理台账：修复基线门禁、重建复杂度基线并留存覆盖率与性能基准 |
| `docs/bench/round2_final_core.json` | A | R2-S15-T02 | 文档与治理台账：统一基准环境性能校验、兼容性与构建打包启动验证 |
| `docs/bench/round2_final_startup.json` | A | R2-S15-T02 | 文档与治理台账：统一基准环境性能校验、兼容性与构建打包启动验证 |
| `docs/bench/round2_microbench.json` | A | R2-S15-T02, R2-S14-T03 | 文档与治理台账：统一基准环境性能校验、兼容性与构建打包启动验证；完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `docs/bench/startup.md` | A | R2-S0-T01 | 文档与治理台账：恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `docs/choosing-a-splitter.md` | A | R2-S2-T04 | 文档与治理台账：落地公开时序金样、S2 文档/SKILL 初稿与模块门禁 |
| `docs/choosing-an-optimizer.md` | A | R2-S14-T02 | 文档与治理台账：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `docs/common-mistakes.md` | A | R2-S2-T04 | 文档与治理台账：落地公开时序金样、S2 文档/SKILL 初稿与模块门禁 |
| `docs/integration/financial-api-hithink.md` | A | R2-S0-T01 | 文档与治理台账：恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `docs/oh_ecofin_beginner.ipynb` | A | R2-S14-T03 | 文档与治理台账：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `docs/optimization/ROUND2_CHANGELOG.md` | A | R2-S15-T03 | 文档与治理台账：生成正式变更说明/全量测试报告并完成最终提交与洁净度核验 |
| `docs/optimization/ROUND2_TASKS.md` | A | R2-S0-T01 | 文档与治理台账：恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `docs/optimization/ROUND2_TEST_REPORT.md` | A | R2-S15-T03 | 文档与治理台账：生成正式变更说明/全量测试报告并完成最终提交与洁净度核验 |
| `docs/optimization/ROUND2_TRACEABILITY.md` | A | R2-S14-T04, R2-S0-T01 | 文档与治理台账：实现 prose_gate、链接/纸库门禁并接入 CI 双工作流；恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `docs/optimization/TASKS.md` | A | R2-S14-T04, R2-S8-T04, R2-S7-T03, R2-S6-T04, R2-S5-T05, R2-S4-T03, R2-S3-T03, R2-S2-T04, R2-S1-T03, R2-S0-T02, R2-S0-T01, R2-S15-T03 | 文档与治理台账：实现 prose_gate、链接/纸库门禁并接入 CI 双工作流；完成 S8 前端冒烟与合规审查链 e2e 及模块门禁 |
| `docs/optimization/complexity_baseline.json` | A | R2-S0-T01, R2-S0-T02 | 文档与治理台账：恢复治理台账、修复断链与统一版本/提交守卫口径；修复基线门禁、重建复杂度基线并留存覆盖率与性能基准 |
| `docs/optimization/round2_coverage_baseline.json` | A | R2-S0-T02 | 文档与治理台账：修复基线门禁、重建复杂度基线并留存覆盖率与性能基准 |
| `docs/optimization/round2_plan.json` | A | R2-S14-T04, R2-S8-T04, R2-S7-T03, R2-S6-T04, R2-S5-T05, R2-S4-T03, R2-S3-T03, R2-S2-T04, R2-S1-T03, R2-S0-T02, R2-S0-T01, R2-S15-T03 | 文档与治理台账：实现 prose_gate、链接/纸库门禁并接入 CI 双工作流；完成 S8 前端冒烟与合规审查链 e2e 及模块门禁 |
| `docs/optimization/round2_traceability.json` | A | R2-S14-T04, R2-S0-T01 | 文档与治理台账：实现 prose_gate、链接/纸库门禁并接入 CI 双工作流；恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `docs/reports/round2-compat.json` | A | R2-S15-T02 | 文档与治理台账：统一基准环境性能校验、兼容性与构建打包启动验证 |
| `docs/reports/round2-e2e-results.json` | A | R2-S15-T01 | 文档与治理台账：执行第二轮全链路联调与五场景适配验收 |
| `docs/reports/round2-junit.xml` | A | R2-S15-T03 | 文档与治理台账：生成正式变更说明/全量测试报告并完成最终提交与洁净度核验 |
| `docs/reports/round2-packaging.json` | A | R2-S15-T02 | 文档与治理台账：统一基准环境性能校验、兼容性与构建打包启动验证 |
| `docs/reports/round2-performance.json` | A | R2-S15-T02 | 文档与治理台账：统一基准环境性能校验、兼容性与构建打包启动验证 |
| `docs/reports/round2-s0-junit-summary.json` | A | R2-S0-T02 | 文档与治理台账：修复基线门禁、重建复杂度基线并留存覆盖率与性能基准 |
| `docs/reports/round2-s0-tests.json` | A | R2-S0-T02 | 文档与治理台账：修复基线门禁、重建复杂度基线并留存覆盖率与性能基准 |
| `docs/reports/round2-s1-tests.json` | A | R2-S1-T03 | 文档与治理台账：接入投顾护栏 API、边填边算前端与 S1 模块门禁 |
| `docs/reports/round2-s14-tests.json` | A | R2-S14-T04 | 文档与治理台账：实现 prose_gate、链接/纸库门禁并接入 CI 双工作流 |
| `docs/reports/round2-s15-tests.json` | A | R2-S15-T04 | 文档与治理台账：R2-S15-T04 |
| `docs/reports/round2-s2-tests.json` | A | R2-S2-T04 | 文档与治理台账：落地公开时序金样、S2 文档/SKILL 初稿与模块门禁 |
| `docs/reports/round2-s3-tests.json` | A | R2-S3-T03 | 文档与治理台账：投顾页优化器选择树与漂移/风险贡献可视化及 S3 门禁 |
| `docs/reports/round2-s4-tests.json` | A | R2-S4-T03 | 文档与治理台账：实现流式 sources 事件、前端来源折叠块与 S4 门禁 |
| `docs/reports/round2-s5-tests.json` | A | R2-S5-T05 | 文档与治理台账：完成 S5 协作链集成测试与模块门禁 |
| `docs/reports/round2-s6-tests.json` | A | R2-S6-T04 | 文档与治理台账：补齐 IC 曲线图、场景化降载与 S6 模块门禁 |
| `docs/reports/round2-s7-tests.json` | A | R2-S7-T03 | 文档与治理台账：补齐 MCP 目录/启动故障隔离与 S7 模块门禁 |
| `docs/reports/round2-s8-browser.json` | A | R2-S8-T04 | 文档与治理台账：完成 S8 前端冒烟与合规审查链 e2e 及模块门禁 |
| `docs/reports/round2-s8-tests.json` | A | R2-S8-T04 | 文档与治理台账：完成 S8 前端冒烟与合规审查链 e2e 及模块门禁 |
| `docs/reports/round2-test-cases.csv` | A | R2-S15-T03 | 文档与治理台账：生成正式变更说明/全量测试报告并完成最终提交与洁净度核验 |
| `docs/resume-bullets.md` | A | R2-S14-T02 | 文档与治理台账：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `eval/metrics.py` | M | R2-S2-T03 | 评测样本与结果：接入 walk-forward purge/embargo/DSR 与 meta.json executed 协议 |
| `eval/results/meta.json` | M | R2-S2-T03 | 评测样本与结果：接入 walk-forward purge/embargo/DSR 与 meta.json executed 协议 |
| `eval/results/package/RESULTS.md` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/charts/calibration_shares.png` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/charts/coverage_progression.png` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/charts/sentiment_confusion.png` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/manifest.json` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/raw/ablation_meta.json` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/raw/capacity_calibration.json` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/raw/microbench.json` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/raw/public_ts_golden.json` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/raw/qrun_perf_50k.json` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/raw/retrieval_eval.json` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/raw/risk_bands.json` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/raw/round2_s8_summary.json` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/raw/sentiment_benchmark.json` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/package/raw/skill_eval.json` | A | R2-S14-T03 | 评测样本与结果：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `eval/results/public_ts_golden.json` | A | R2-S2-T04 | 评测样本与结果：落地公开时序金样、S2 文档/SKILL 初稿与模块门禁 |
| `eval/results/qrun_perf_50k.json` | A | R2-S6-T03 | 评测样本与结果：实现数据健康检查与 qrun workflow YAML 三阶段工作流 |
| `eval/results/retrieval_eval.json` | A | R2-S4-T02 | 评测样本与结果：实现检索三模式、权威档案优先与 20 题检索自评 |
| `eval/results/s1_capacity_calibration.json` | A | R2-S1-T03 | 评测样本与结果：接入投顾护栏 API、边填边算前端与 S1 模块门禁 |
| `eval/results/sentiment_benchmark.json` | A | R2-S7-T01 | 评测样本与结果：构建 100 条去标识公开新闻情绪小基准 |
| `eval/results/skill_eval.json` | A | R2-S5-T04 | 评测样本与结果：实现 30 金样技能演化、diff 审阅与版本回滚闭环 |
| `eval/results/skill_eval.md` | A | R2-S5-T04 | 评测样本与结果：实现 30 金样技能演化、diff 审阅与版本回滚闭环 |
| `eval/run_ablation.py` | M | R2-S2-T03 | 评测样本与结果：接入 walk-forward purge/embargo/DSR 与 meta.json executed 协议 |
| `eval/sentiment_samples.json` | A | R2-S7-T01 | 评测样本与结果：构建 100 条去标识公开新闻情绪小基准 |
| `eval/sentiment_samples.metadata.json` | A | R2-S7-T01 | 评测样本与结果：构建 100 条去标识公开新闻情绪小基准 |
| `frontend/package-lock.json` | M | R2-S0-T01 | 前端界面与交互：恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `frontend/package.json` | M | R2-S0-T01 | 前端界面与交互：恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `frontend/src/components/AdvisorFiveSteps.vue` | A | R2-S8-T03 | 前端界面与交互：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `frontend/src/components/BacktestFourCharts.vue` | A | R2-S8-T04, R2-S8-T03 | 前端界面与交互：完成 S8 前端冒烟与合规审查链 e2e 及模块门禁；实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `frontend/src/components/DataSourceDegradation.vue` | A | R2-S7-T02 | 前端界面与交互：实现周度演示卡、三档数据源降级表与数据时效更新说明 |
| `frontend/src/components/OptimizerDiagnostics.vue` | A | R2-S3-T03 | 前端界面与交互：投顾页优化器选择树与漂移/风险贡献可视化及 S3 门禁 |
| `frontend/src/components/QuantResearchPanel.vue` | A | R2-S6-T04 | 前端界面与交互：补齐 IC 曲线图、场景化降载与 S6 模块门禁 |
| `frontend/src/components/ReportBlock.vue` | M | R2-S3-T02 | 前端界面与交互：实现优化器选择树、辩论观点转 BL 与报告诊断块 |
| `frontend/src/components/RunsPanel.vue` | M | R2-S5-T05, R2-S5-T01 | 前端界面与交互：完成 S5 协作链集成测试与模块门禁；实现 trace_id 贯穿、ACP 消息信封与运行记录聚合 |
| `frontend/src/components/StrategyRecommendCards.vue` | A | R2-S8-T02 | 前端界面与交互：实现两策略推荐卡、回测指标与本地信号消息中心 |
| `frontend/src/components/WeeklyDemoCard.vue` | A | R2-S7-T02 | 前端界面与交互：实现周度演示卡、三档数据源降级表与数据时效更新说明 |
| `frontend/src/composables/useAdvisorFiveSteps.ts` | A | R2-S8-T04, R2-S8-T03 | 前端界面与交互：完成 S8 前端冒烟与合规审查链 e2e 及模块门禁；实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `frontend/src/composables/useAdvisorOnboarding.ts` | A | R2-S8-T02 | 前端界面与交互：实现两策略推荐卡、回测指标与本地信号消息中心 |
| `frontend/src/composables/useBacktestFourCharts.ts` | A | R2-S8-T04, R2-S8-T03 | 前端界面与交互：完成 S8 前端冒烟与合规审查链 e2e 及模块门禁；实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `frontend/src/composables/useChatState.ts` | M | R2-S4-T03 | 前端界面与交互：实现流式 sources 事件、前端来源折叠块与 S4 门禁 |
| `frontend/src/composables/useExtraction.ts` | M | R2-S4-T01 | 前端界面与交互：实现 extraction_items 状态机、降级链与 confirmed 报告门禁 |
| `frontend/src/composables/useQuantResearch.ts` | A | R2-S6-T04 | 前端界面与交互：补齐 IC 曲线图、场景化降载与 S6 模块门禁 |
| `frontend/src/composables/useTraceGroups.ts` | A | R2-S5-T05 | 前端界面与交互：完成 S5 协作链集成测试与模块门禁 |
| `frontend/src/sse.ts` | M | R2-S8-T03, R2-S8-T02, R2-S7-T02, R2-S5-T01, R2-S4-T03, R2-S4-T01, R2-S3-T03, R2-S1-T03 | 前端界面与交互：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算；实现两策略推荐卡、回测指标与本地信号消息中心 |
| `frontend/src/views/AdvisorView.vue` | M | R2-S8-T03, R2-S8-T02, R2-S3-T03, R2-S1-T03 | 前端界面与交互：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算；实现两策略推荐卡、回测指标与本地信号消息中心 |
| `frontend/src/views/ChatView.vue` | M | R2-S4-T03 | 前端界面与交互：实现流式 sources 事件、前端来源折叠块与 S4 门禁 |
| `frontend/src/views/DataView.vue` | M | R2-S7-T02, R2-S6-T04 | 前端界面与交互：实现周度演示卡、三档数据源降级表与数据时效更新说明；补齐 IC 曲线图、场景化降载与 S6 模块门禁 |
| `frontend/src/views/ExtractionView.vue` | M | R2-S4-T01 | 前端界面与交互：实现 extraction_items 状态机、降级链与 confirmed 报告门禁 |
| `frontend/src/views/ReportsView.vue` | M | R2-S8-T03 | 前端界面与交互：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `llms-full.txt` | A | R2-S14-T03, R2-S14-T01 | 配置/打包/工作流：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包；编写 AGENTS/llms/SECURITY/README.en 与模型/工具目录 |
| `llms.txt` | A | R2-S14-T01 | 配置/打包/工作流：编写 AGENTS/llms/SECURITY/README.en 与模型/工具目录 |
| `marketplace.json` | A | R2-S14-T02 | 配置/打包/工作流：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `mobile/android/app/build.gradle` | M | R2-S8-T03 | 配置/打包/工作流：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `mobile/apk-size-budget.json` | M | R2-S8-T03 | 配置/打包/工作流：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `paper/README.md` | A | R2-S14-T02, R2-S0-T01, R2-S1-T03, R2-S7-T02, R2-S7-T03, R2-S14-T01 | 文档与治理台账：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库；恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `paper/ROUND2_ABLATION.md` | A | R2-S14-T02 | 文档与治理台账：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `paper/ROUND2_CALIBRATION.md` | A | R2-S14-T02 | 文档与治理台账：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `paper/manifest.json` | A | R2-S14-T02 | 配置/打包/工作流：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `pyproject.toml` | M | R2-S0-T01 | 配置/打包/工作流：恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `requirements.lock.txt` | M | R2-S8-T03 | 配置/打包/工作流：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `requirements.txt` | M | R2-S8-T03 | 配置/打包/工作流：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `scripts/bench_round2.py` | A | R2-S15-T02 | 工具脚本/门禁：统一基准环境性能校验、兼容性与构建打包启动验证 |
| `scripts/build_delivery_report.py` | A | R2-S15-T03 | 工具脚本/门禁：生成正式变更说明/全量测试报告并完成最终提交与洁净度核验 |
| `scripts/build_results_package.py` | A | R2-S14-T03 | 工具脚本/门禁：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `scripts/build_round2_packages.py` | A | R2-S15-T02 | 工具脚本/门禁：统一基准环境性能校验、兼容性与构建打包启动验证 |
| `scripts/build_sentiment_sample.py` | A | R2-S7-T01 | 工具脚本/门禁：构建 100 条去标识公开新闻情绪小基准 |
| `scripts/calibrate_bands.py` | A | R2-S1-T02 | 工具脚本/门禁：实现 Beta 分带校准、risk_bands.json 与 R2–R5 模板 |
| `scripts/check_data_health.py` | A | R2-S6-T03 | 工具脚本/门禁：实现数据健康检查与 qrun workflow YAML 三阶段工作流 |
| `scripts/check_licenses.py` | M | R2-S0-T02 | 工具脚本/门禁：修复基线门禁、重建复杂度基线并留存覆盖率与性能基准 |
| `scripts/competitor_benchmark.py` | A | R2-S14-T03 | 工具脚本/门禁：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `scripts/eval_skills.py` | A | R2-S5-T04 | 工具脚本/门禁：实现 30 金样技能演化、diff 审阅与版本回滚闭环 |
| `scripts/fetch_public_timeseries.py` | A | R2-S2-T04 | 工具脚本/门禁：落地公开时序金样、S2 文档/SKILL 初稿与模块门禁 |
| `scripts/manage_skill.py` | A | R2-S5-T04 | 工具脚本/门禁：实现 30 金样技能演化、diff 审阅与版本回滚闭环 |
| `scripts/mcp_server.py` | M | R2-S7-T03, R2-S0-T01 | 工具脚本/门禁：补齐 MCP 目录/启动故障隔离与 S7 模块门禁；恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `scripts/microbench.py` | A | R2-S14-T03 | 工具脚本/门禁：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `scripts/qrun.py` | A | R2-S6-T03 | 工具脚本/门禁：实现数据健康检查与 qrun workflow YAML 三阶段工作流 |
| `scripts/retrieval_eval.py` | A | R2-S4-T02 | 工具脚本/门禁：实现检索三模式、权威档案优先与 20 题检索自评 |
| `scripts/run_public_ts_golden.py` | A | R2-S2-T04 | 工具脚本/门禁：落地公开时序金样、S2 文档/SKILL 初稿与模块门禁 |
| `scripts/run_pytest_gate.py` | A | R2-S0-T02 | 工具脚本/门禁：修复基线门禁、重建复杂度基线并留存覆盖率与性能基准 |
| `scripts/run_sentiment_benchmark.py` | A | R2-S7-T01 | 工具脚本/门禁：构建 100 条去标识公开新闻情绪小基准 |
| `scripts/sync_api_docs.py` | A | R2-S14-T03 | 工具脚本/门禁：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `scripts/sync_citation.py` | A | R2-S14-T03 | 工具脚本/门禁：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `scripts/sync_llms_docs.py` | A | R2-S14-T01 | 工具脚本/门禁：编写 AGENTS/llms/SECURITY/README.en 与模型/工具目录 |
| `scripts/sync_risk_bands_docs.py` | A | R2-S1-T03 | 工具脚本/门禁：接入投顾护栏 API、边填边算前端与 S1 模块门禁 |
| `scripts/update_market_snapshot.py` | A | R2-S7-T02 | 工具脚本/门禁：实现周度演示卡、三档数据源降级表与数据时效更新说明 |
| `scripts/validate_eval_results.py` | M | R2-S2-T03 | 工具脚本/门禁：接入 walk-forward purge/embargo/DSR 与 meta.json executed 协议 |
| `scripts/verify_commit_message.py` | M | R2-S15-T01, R2-S0-T01 | 工具脚本/门禁：执行第二轮全链路联调与五场景适配验收；恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `scripts/verify_doc_examples.py` | A | R2-S14-T03 | 工具脚本/门禁：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `scripts/verify_docs_links.py` | A | R2-S14-T04 | 工具脚本/门禁：实现 prose_gate、链接/纸库门禁并接入 CI 双工作流 |
| `scripts/verify_round2_compat.py` | A | R2-S15-T02 | 工具脚本/门禁：统一基准环境性能校验、兼容性与构建打包启动验证 |
| `scripts/verify_round2_coverage.py` | A | R2-S0-T02 | 工具脚本/门禁：修复基线门禁、重建复杂度基线并留存覆盖率与性能基准 |
| `skills/ohecofin/.claude-plugin/plugin.json` | A | R2-S14-T02 | 配置/打包/工作流：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `skills/ohecofin/SKILL.md` | A | R2-S14-T03, R2-S2-T04 | 文档与治理台账：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包；落地公开时序金样、S2 文档/SKILL 初稿与模块门禁 |
| `skills/ohecofin/eval_cases.json` | A | R2-S5-T04 | 配置/打包/工作流：实现 30 金样技能演化、diff 审阅与版本回滚闭环 |
| `skills/ohecofin/prompts/active.json` | A | R2-S5-T04 | 配置/打包/工作流：实现 30 金样技能演化、diff 审阅与版本回滚闭环 |
| `skills/ohecofin/prompts/archive/v1_55013f14ff3b.md` | A | R2-S5-T04 | 文档与治理台账：实现 30 金样技能演化、diff 审阅与版本回滚闭环 |
| `skills/ohecofin/prompts/v1.md` | A | R2-S5-T04 | 文档与治理台账：实现 30 金样技能演化、diff 审阅与版本回滚闭环 |
| `skills/ohecofin/prompts/v2_candidate.md` | A | R2-S5-T04 | 文档与治理台账：实现 30 金样技能演化、diff 审阅与版本回滚闭环 |
| `skills/ohecofin/reviews/audit.jsonl` | A | R2-S5-T04 | 配置/打包/工作流：实现 30 金样技能演化、diff 审阅与版本回滚闭环 |
| `skills/ohecofin/reviews/review_5006b0ae278e2c19.json` | A | R2-S5-T04 | 配置/打包/工作流：实现 30 金样技能演化、diff 审阅与版本回滚闭环 |
| `tests/fixtures/public_index_10y.csv` | A | R2-S2-T04 | 测试与验收用例：落地公开时序金样、S2 文档/SKILL 初稿与模块门禁 |
| `tests/fixtures/public_index_10y.metadata.json` | A | R2-S2-T04 | 测试与验收用例：落地公开时序金样、S2 文档/SKILL 初稿与模块门禁 |
| `tests/golden/routes.json` | M | R2-S8-T03, R2-S8-T02, R2-S7-T03, R2-S7-T02, R2-S5-T01, R2-S3-T02, R2-S1-T03 | 测试与验收用例：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算；实现两策略推荐卡、回测指标与本地信号消息中心 |
| `tests/test_advisor_capacity_api.py` | A | R2-S1-T03 | 测试与验收用例：接入投顾护栏 API、边填边算前端与 S1 模块门禁 |
| `tests/test_api_wiring.py` | M | R2-S8-T03, R2-S8-T02, R2-S7-T03, R2-S7-T02, R2-S5-T01, R2-S3-T02, R2-S1-T03 | 测试与验收用例：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算；实现两策略推荐卡、回测指标与本地信号消息中心 |
| `tests/test_capacity.py` | A | R2-S1-T01 | 测试与验收用例：实现容量分/封顶纯函数、独立意愿题与金样 |
| `tests/test_check_licenses.py` | A | R2-S0-T02 | 测试与验收用例：修复基线门禁、重建复杂度基线并留存覆盖率与性能基准 |
| `tests/test_collab_docs.py` | A | R2-S14-T01 | 测试与验收用例：编写 AGENTS/llms/SECURITY/README.en 与模型/工具目录 |
| `tests/test_compliance_returns.py` | A | R2-S8-T01 | 测试与验收用例：增强收益表述规则、人工复核标志与合规链联动 |
| `tests/test_cpcv.py` | A | R2-S2-T02 | 测试与验收用例：实现 PSR/DSR 解析公式与 CPCV 路径重建 |
| `tests/test_data_health.py` | A | R2-S6-T03 | 测试与验收用例：实现数据健康检查与 qrun workflow YAML 三阶段工作流 |
| `tests/test_delivery_artifacts.py` | A | R2-S15-T03 | 测试与验收用例：生成正式变更说明/全量测试报告并完成最终提交与洁净度核验 |
| `tests/test_design_docs.py` | A | R2-S14-T02 | 测试与验收用例：完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 |
| `tests/test_doc_examples.py` | A | R2-S14-T03 | 测试与验收用例：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `tests/test_eval_results_protocol.py` | A | R2-S2-T03 | 测试与验收用例：接入 walk-forward purge/embargo/DSR 与 meta.json executed 协议 |
| `tests/test_extraction.py` | M | R2-S4-T01 | 测试与验收用例：实现 extraction_items 状态机、降级链与 confirmed 报告门禁 |
| `tests/test_extraction_state.py` | A | R2-S4-T01 | 测试与验收用例：实现 extraction_items 状态机、降级链与 confirmed 报告门禁 |
| `tests/test_factors.py` | A | R2-S6-T01 | 测试与验收用例：实现三组 158 条 Alpha158 风格因子与安全表达式引擎 |
| `tests/test_frontend.py` | A | R2-S8-T04, R2-S5-T05 | 测试与验收用例：完成 S8 前端冒烟与合规审查链 e2e 及模块门禁；完成 S5 协作链集成测试与模块门禁 |
| `tests/test_hooks.py` | A | R2-S5-T03 | 测试与验收用例：实现三层记忆来源标签、可脚本化 hooks 与权限对齐 |
| `tests/test_ic_and_risk.py` | A | R2-S6-T02 | 测试与验收用例：实现 IC 衰减、方差降权、多策略并排与三级风控 |
| `tests/test_mcp_fault_isolation.py` | A | R2-S7-T03 | 测试与验收用例：补齐 MCP 目录/启动故障隔离与 S7 模块门禁 |
| `tests/test_memory_layers.py` | A | R2-S5-T03 | 测试与验收用例：实现三层记忆来源标签、可脚本化 hooks 与权限对齐 |
| `tests/test_optimizer_modes.py` | A | R2-S3-T01 | 测试与验收用例：实现优化器族、风险模型选项、6 类风险口径与组合诊断 |
| `tests/test_optimizer_selection.py` | A | R2-S3-T03, R2-S3-T02 | 测试与验收用例：投顾页优化器选择树与漂移/风险贡献可视化及 S3 门禁；实现优化器选择树、辩论观点转 BL 与报告诊断块 |
| `tests/test_portfolio_compliance.py` | M | R2-S8-T01 | 测试与验收用例：增强收益表述规则、人工复核标志与合规链联动 |
| `tests/test_pptx_and_charts.py` | A | R2-S8-T03 | 测试与验收用例：实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 |
| `tests/test_prose_gate.py` | A | R2-S14-T04 | 测试与验收用例：实现 prose_gate、链接/纸库门禁并接入 CI 双工作流 |
| `tests/test_public_api.py` | A | R2-S14-T03 | 测试与验收用例：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `tests/test_public_timeseries.py` | A | R2-S2-T04 | 测试与验收用例：落地公开时序金样、S2 文档/SKILL 初稿与模块门禁 |
| `tests/test_purged.py` | A | R2-S2-T01 | 测试与验收用例：实现 PurgedKFold/PurgedGroupKFold/WalkForwardSplit 与 embargo |
| `tests/test_pytest_gate_helper.py` | A | R2-S0-T02 | 测试与验收用例：修复基线门禁、重建复杂度基线并留存覆盖率与性能基准 |
| `tests/test_qrun.py` | A | R2-S6-T03 | 测试与验收用例：实现数据健康检查与 qrun workflow YAML 三阶段工作流 |
| `tests/test_release_version.py` | M | R2-S0-T01 | 测试与验收用例：恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `tests/test_repo_hygiene.py` | A | R2-S0-T01 | 测试与验收用例：恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `tests/test_results_package.py` | A | R2-S14-T03 | 测试与验收用例：完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 |
| `tests/test_retrieval_modes.py` | A | R2-S4-T02 | 测试与验收用例：实现检索三模式、权威档案优先与 20 题检索自评 |
| `tests/test_risk_bands.py` | A | R2-S1-T02 | 测试与验收用例：实现 Beta 分带校准、risk_bands.json 与 R2–R5 模板 |
| `tests/test_round2_e2e.py` | A | R2-S15-T01 | 测试与验收用例：执行第二轮全链路联调与五场景适配验收 |
| `tests/test_rule_baseline.py` | A | R2-S5-T02 | 测试与验收用例：实现四维规则基线→AI 复核与多空共识转观点 |
| `tests/test_s3_frontend_contract.py` | A | R2-S3-T03 | 测试与验收用例：投顾页优化器选择树与漂移/风险贡献可视化及 S3 门禁 |
| `tests/test_s5_collaboration.py` | A | R2-S5-T05 | 测试与验收用例：完成 S5 协作链集成测试与模块门禁 |
| `tests/test_s6_scenarios.py` | A | R2-S6-T04 | 测试与验收用例：补齐 IC 曲线图、场景化降载与 S6 模块门禁 |
| `tests/test_s8_e2e.py` | A | R2-S8-T04 | 测试与验收用例：完成 S8 前端冒烟与合规审查链 e2e 及模块门禁 |
| `tests/test_sentiment.py` | A | R2-S7-T01 | 测试与验收用例：构建 100 条去标识公开新闻情绪小基准 |
| `tests/test_sharpe_stats.py` | A | R2-S2-T02 | 测试与验收用例：实现 PSR/DSR 解析公式与 CPCV 路径重建 |
| `tests/test_skill_evolution.py` | A | R2-S5-T04 | 测试与验收用例：实现 30 金样技能演化、diff 审阅与版本回滚闭环 |
| `tests/test_sse_sources.py` | A | R2-S4-T03 | 测试与验收用例：实现流式 sources 事件、前端来源折叠块与 S4 门禁 |
| `tests/test_strategy_recommend.py` | A | R2-S8-T02 | 测试与验收用例：实现两策略推荐卡、回测指标与本地信号消息中心 |
| `tests/test_trace.py` | A | R2-S5-T05, R2-S5-T01 | 测试与验收用例：完成 S5 协作链集成测试与模块门禁；实现 trace_id 贯穿、ACP 消息信封与运行记录聚合 |
| `tests/test_traceability_close.py` | A | R2-S14-T04 | 测试与验收用例：实现 prose_gate、链接/纸库门禁并接入 CI 双工作流 |
| `tests/test_verify_commit_message.py` | M | R2-S15-T01, R2-S0-T01 | 测试与验收用例：执行第二轮全链路联调与五场景适配验收；恢复治理台账、修复断链与统一版本/提交守卫口径 |
| `tests/test_walkforward_purged.py` | A | R2-S2-T03 | 测试与验收用例：接入 walk-forward purge/embargo/DSR 与 meta.json executed 协议 |
| `tests/test_weekly_and_fallback.py` | A | R2-S7-T02 | 测试与验收用例：实现周度演示卡、三档数据源降级表与数据时效更新说明 |
| `tools/prose_gate.py` | A | R2-S14-T04 | 工具脚本/门禁：实现 prose_gate、链接/纸库门禁并接入 CI 双工作流 |
| `workflow.tickers.yaml` | A | R2-S6-T03 | 配置/打包/工作流：实现数据健康检查与 qrun workflow YAML 三阶段工作流 |
| `workflow.yaml` | A | R2-S6-T03 | 配置/打包/工作流：实现数据健康检查与 qrun workflow YAML 三阶段工作流 |

> 所有文件均未引入方案外第三方依赖（唯一新增 `python-pptx==1.0.2` 与其传递依赖 `xlsxwriter==3.3.7` 为方案 §13 明确要求）。
