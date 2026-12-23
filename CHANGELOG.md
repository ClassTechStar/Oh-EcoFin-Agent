# 变更日志

记录对用户可见的行为变更。发版时把「未发布」内容归档到对应版本号。

「未发布」的每个条目都要写全四要素——**默认 / 迁移 / 回滚 / 平台**（`tests/test_changelog_format.py` 守护，
已归档版本不校验）。字段写成「名称：内容」、以「；」分隔；「默认」也可以写进标题括注：

```text
- **同花顺兜底**（默认关，设置页开）：`get_quote` 本地缺标的时定向行情，结果标注实际来源。
  迁移：无数据迁移；回滚：关闭开关即可；平台：三端。
- **三端能力矩阵**：`GET /api/capabilities` 返回六项能力 × 三端。
  默认：无新增开关；迁移：无数据迁移；回滚：移除接口即可；平台：三端。
```

## 未发布

- **第二轮正式变更说明、全量测试报告与交付洁净度核验（§15 / S15-T03）**：新增 `scripts/build_delivery_report.py` 从权威基线 `eb2ae77` 合并 12 个确定性互斥分片的 JUnit XML 与逐用例 CSV（2006 条全量用例，2005 passed / 0 failed / 1 skipped）、生成 `docs/optimization/ROUND2_CHANGELOG.md`（逐文件覆盖全部变更文件位置/变更类型/关联任务/修改内容与目的，100% 覆盖）与 `docs/optimization/ROUND2_TEST_REPORT.md`（模块覆盖率轨迹、统一基准性能实测、兼容性/打包 SHA256、五场景/五红线、未执行外部项原因），构建离线移交 `oh-ecofin-round2.bundle`；新增 `tests/test_delivery_artifacts.py` 校验全量用例与变更清单一致性。38 个原子任务对应 `eb2ae77..HEAD` 38 个合规提交且无重复，`verify_commit_message.py --range eb2ae77..HEAD` 通过、prose_gate 与全仓链接锚点门禁全绿、工作树洁净。
  默认：仅新增交付报告与生成脚本，运行行为不变；迁移：无数据库变更与依赖新增；回滚：回退对应提交即可；平台：三端（离线 bundle 与 JSON/CSV/XML 报告不依赖网络）。

- **统一基准环境性能校验、兼容性与真实构建打包启动验证（§15 / S15-T02）**：新增 `scripts/bench_round2.py` 固定环境采集 + warmup 2 轮 + 15 轮串行基准，实测 `bench_core` 五项 P95 全 <2000ms（report_compose 625.57ms ≤800ms 参考目标，基线 646.91ms），`bench_startup` 冷启动 220.23ms（s2≤8s/s4≤30s），四项新模块微基准，`main` 干净临时 git worktree 串行测前/测后逐项对比与方案显式数值标准核验；新增 `scripts/build_round2_packages.py` 与 `scripts/verify_round2_compat.py` 执行三端能力矩阵、UI 铁律、文档门禁、Android pydantic v1 兼容单测、前端生产构建 gzip 143632 B、Node 演示后端与 FastAPI uvicorn 启动冒烟（含新接口与端口释放）、git archive 源码包；本轮真实构建 PyInstaller `finagent.exe`（32730256 B，SHA256 d674b107…）与 Inno Setup Windows 安装包（105440214 B，SHA256 7c6b0734…，明确本轮新构建非旧包）；Docker 守护进程不可用与 Gradle 8.14.3 不兼容本机 JDK 25/27 如实标注未执行原因与 SHA256 留档。
  默认：仅新增基准/兼容/打包脚本与实测 JSON 报告，运行行为不变；迁移：无数据库变更，构建产物按既有 .gitignore 不入库；回滚：回退对应提交即可；平台：Windows 11 + Python 3.12 实测，Android 真机与 Docker 未执行见 compat 报告。

- **第二轮跨模块全链路联调与五场景适配（§15 / S15-T01）**：新增 `tests/test_round2_e2e.py` 五条跨模块链路（容量护栏→合规人工复核→优化器报告→四图/PPTX；qrun→purged/DSR→158 因子/IC 衰减/健康红黄绿；文档 pending→confirmed→G1–G5→SSE sources/trace；无密钥规则基线→ACP 信封→BL 观点→技能金样；情绪/周度卡/三档降级/MCP 隔离），逐项验证 classroom/research/offline/low_end/compliance 五场景真实生效与五条红线，覆盖 7 条异常/边界路径；补充 `Settings` 的 `ui`/`eval`/`mcp`/`debate`/`startup` 配置组与 `reports.immutable`、`llm.disabled`，使场景配置真正作用于 Settings（offline 网关禁 LLM、research 报告不可变重跑拒绝），修复外部 MCP 监督器 `_make_client` 工厂异常未标 failed 的故障隔离缺口。
  默认：所有新增配置字段保持原行为默认值（immutable=False、llm.disabled=False、ui.elder_mode=False 等），仅显式选择场景时生效；迁移：无数据库表变更；回滚：回退对应提交即可；平台：三端（e2e 全链路 hermetic 零密钥零网络验证）。

- **prose_gate、链接/锚点门禁与 CI 双工作流（§14 收官）**：新增只读 `tools/prose_gate.py` 校验 README/docs 关键数字与代码常量/JSON 一致（版本 1.1.6、风险带切点 14/16、158 因子、20 检索题、30 技能金样、100 情绪样本、10 MCP 只读工具、106 路由、5 预设、8 优化器、<300KB / P95<2000ms / PPTX 预算）、营销夸大禁词（合规反例/代码块/行内代码/带理由行内豁免可免判，空豁免与绝对安全承诺仍拦截）、CHANGELOG 四要素与 TASKS 台账一致、paper manifest 哈希不变、RESULTS.md 执行标签与 raw SHA256 一致、全仓链接零断链；新增 `scripts/verify_docs_links.py` 递归校验 35 份 Markdown 的 63 个相对链接与文件内 GitHub 风格锚点；更新 `round2_traceability.json` 固化源文档 SHA256 与闭环状态并补全可读矩阵；`.github/workflows/ci.yml` 路径过滤纳入根文档/skills/paper/tools 并接入 prose_gate 与链接门禁，新增 `.github/workflows/docs.yml` 形成 ci+docs 双工作流（外部 codecov/CodeFactor 无账号未启用如实说明）。
  默认：门禁均为只读校验，不改文档、不自动修数；迁移：无数据库变更与新增依赖；回滚：回退对应提交即可；平台：三端（CI 工作流仅作用于仓库治理）。

- **完整版 SKILL、公开 API 三方钉子、文档代码块 e2e 与研究成果包（§14）**：`skills/ohecofin/SKILL.md` 扩充至完整工作规范（purged CV/evaluation_times、8 种优化器选择树、证据账本 confirmed 规则、检索三模式与风险红线），同步 `llms-full.txt`；新增 `scripts/sync_api_docs.py` 从 106 条路由金样确定性生成 `docs/api.md` 与 README 公开 API 摘要表（逐格一致），`tests/test_public_api.py` 钉住三方并自检临时新增路由可被检出；新增 `scripts/verify_doc_examples.py` 在隔离临时 DB + 清空密钥 + 禁网新子进程执行 8 份文档 11 个 Python 代码块（单块 ≤30s）；新增 `scripts/microbench.py`（容量/purged/158 因子/检索四项微基准）、`scripts/competitor_benchmark.py`（明确「桌面研究已执行/外部库运行性能未实测」）、`scripts/sync_citation.py` 与 `CITATION.cff`；新增可顺序执行的 `docs/oh_ecofin_beginner.ipynb` 与 `scripts/build_results_package.py` 生成的 `eval/results/package/`（RESULTS.md 12 行已实现已执行均绑定 raw 原始文件与 SHA256、5 行已实现未执行带原因、10 份 raw JSON 与 3 张实测图）。
  默认：公开 API 钉子与文档校验均为只读门禁，运行行为不变；迁移：新增 `docs/api.md`、`CITATION.cff`、`eval/results/package/` 与 `docs/bench/` 产物，无数据库变更；回滚：回退对应提交即可；平台：三端（纯文档、Python 门禁与离线研究成果包）。

- **五层设计文档、双决策树、离线架构预览与 paper 只读库（§14）**：新增 `docs/DESIGN.md`（五层框架与单向依赖、extensive yet extensible 设计取向、六 Agent 分工表、FinRL-X 与 FinRL 差异对照）、可编辑 `docs/architecture.mmd` 与零外部 CDN 的内联 SVG `docs/architecture.html`、优化器决策树 `docs/choosing-an-optimizer.md`（覆盖 8 种 mode 与 R1–R5）、`USE_CASES.md`（含 Papers/Publications 参考文献表）/`FAQ.md`/`SETUP.md`/`TUTORIAL.md`（2026 Tutorial 编号 Step 1–7）/`PROJECTS.md`/`resume-bullets.md`（仅写有实测证据的工程要点）；新增 `paper/` 只读研究产物（意愿带校准与消融执行标签边界）由 `paper/manifest.json` 固定 SHA256 并声明不随库改动编辑；新增本地可校验 `marketplace.json` 与 `skills/ohecofin/.claude-plugin/plugin.json`（明确未上架公共市场、无远程脚本自动执行）；README 内嵌 Mermaid 图并链接架构源文件。
  默认：纯文档与研究产物新增，运行行为不变；迁移：`paper/manifest.json` 固定当前三份只读文档哈希，后续改动须新建版本文件并显式更新清单；回滚：回退对应提交即可；平台：三端（离线 HTML 与 Markdown 不依赖外部 CDN）。

- **协作根文档与 llms 同步门禁（§14）**：新增 `AGENTS.md`（环境命令表、隔离 pytest 分片铁律、门禁清单、公开 API 钉子、文档代码块可执行规则、「改数据必跑」矩阵）、`SECURITY.md`（提示注入/SSRF/上传/SQL/沙箱/凭据/实盘双保险/MCP/供应链/导出公式注入威胁模型与私有漏洞报告渠道，明确非绝对安全承诺）、`README.en.md`（恰六主章节与中文口径一致）；新增 `scripts/sync_llms_docs.py` 由 `presets.py`、`tests/golden/routes.json`（106 条）与既有文档确定性生成 `llms.txt`/`llms-full.txt` 及 README 云厂商预设表，`--check` 逐字节比对；README 置顶五项具体免责声明（无持牌/适当性/审计留痕/授权行情/本地监管）、InvestRight 架构铁律旁注、五层框架 Mermaid 图、代码生成的 5 行 Cloud LLM Providers 表与诚实标注未接入未评测的 Open-Source Base Model 参考表。
  默认：仅新增/更新文档与确定性同步脚本（只读 `--check` 不改文件），运行行为不变；迁移：无数据库变更与新增依赖；回滚：回退对应提交即可；平台：三端（纯文档与 Python 脚本）。

- **S8 前端构建冒烟与合规审查链 e2e、合规场景真实生效**：`Settings` 新增 `ComplianceConfig`（`compliance.mode` / `descriptive_only`）与 `reports.forbid_rating_terms` 字段，使 `apply_profile(settings, "compliance")` 在 Settings 上真实生效；合规场景下报告除独立收益承诺扫描外另执行禁用买入评级词汇扫描（G1–G5 gates 定义保持不变），命中记 `RATING_TERMS` 审计事件并阻断导出，状态非 `ready` 的报告禁止导出 PPTX（`report_blocked_export`）。下载文件名 `_safe_filename` 加固剥离控制字符/换行并折叠连续点。`tests/test_frontend.py` 增补 `npm run build` 产物冒烟（index.html 资源引用存在、chunk 非空、无外部 CDN/`..` 引用、无 sourcemap 与密钥样式串、gzip <300KB）；新增 `tests/test_s8_e2e.py` 全链路验收（五步教程、两策略金额回测、信号已读持久化、四图 G1–G5 与 PPTX 下载 sha、人工复核标志、合规场景 trace 导出含 RETURN_PROMISE/RATING_TERMS 事件、路径穿越与导出安全）。
  默认：不启用 `compliance` 场景时 `compliance.mode=False`、`forbid_rating_terms=False`，常规报告与对话行为完全不变；迁移：`Settings` 仅新增带默认 False 的配置字段，无数据库表结构变更；回滚：回退对应提交即可；平台：三端。

- **回测四图、PPTX 导出与投顾五步教程**：安装并锁定 `python-pptx==1.0.2` 与新增传递依赖 `xlsxwriter==3.3.7`（`requirements.txt`、`requirements.lock.txt`、PyInstaller `hiddenimports` 与 Android Chaquopy pip 同步声明，许可证扫描通过）。新增 `backtest_charts.py` 四图纯函数（净值对比、恒 ≤0 水下回撤、按自然月复利 `prod(1+r)-1` 的 12 列月度收益热力矩阵、风险收益拆解），新增 `POST /api/advisor/backtest-four-charts` 接口与报告 `nav_comparison`/`underwater`/`monthly_heatmap`/`risk_return` 四种组合视图块（走 `_finalize` 保留 spec_hash/result_hash 过 G1–G5 审计）。新增 `pptx_report.py` 与 `GET /api/reports/{report_id}/export/{fmt}` 的 `pptx` 格式（按需生成不改动默认 html/docx/xlsx 三文件契约，响应带 `X-Report-Sha256` 流式哈希头，文本防公式注入，`ReportsConfig.pptx_max_bytes` 默认 5 MiB 超预算返回 `pptx_budget_exceeded`），`mobile/apk-size-budget.json` 增 `pptx_budget` 预算条目。投顾页新增五步教程组件（风险收益模型→均值方差→进阶约束→BL→HRP）、回测四图 ECharts 组件（低端关动画/降采样）与组合报告 PPTX 下载按钮，报告中心增 PPTX 导出入口。
  默认：`POST /api/reports` 与 `POST /api/advisor/portfolio/report` 默认仍只生成 html/docx/xlsx 三个文件（旧测试契约不变），PPTX 在用户点击导出或请求 `/export/pptx` 时才生成并缓存到该报告目录的 `report.pptx`；迁移：`ReportsConfig` 新增带默认值的 `pptx_max_bytes=5242880`，无数据库表结构变更；回滚：回退对应提交并从依赖清单移除 `python-pptx` 即可；平台：三端（桌面/服务端完整支持，Android Chaquopy 已声明纯 Python `python-pptx`+`xlsxwriter` 依赖并纳入 APK 体积预算约束，缺包环境明确报 `pptx_unavailable`）。

- **R1–R5 两策略推荐卡、金额区间回测与本地信号消息中心**：新增 `strategy_recommend.py`（每个风险等级固定两条教学策略，权益类权重不超对应上限，支持输入金额与起止区间本地回测并直接以 `metrics_from_returns` 同源口径给出年化、波动、最大回撤、夏普四项指标，金额纯线性缩放净值，t-1 信号 shift(1) 因果对齐）；新增 SQLite `strategy_signals` 表（CHECK 约束强制 `is_simulation=1` 且 `live_order_sent=0`）与推荐、回测、信号生成、分页查询历史、标记已读五个接口；投顾页首次进入未测评时自动展开测评向导（无账号下 localStorage + 服务端已存档案双判断），新增 `StrategyRecommendCards.vue` 展示两策略卡、金额/区间表单与分页消息中心（全部标记「教学模拟，非交易指令」）。
  默认：不改变原 `/api/advisor/portfolio` 与测评接口响应语义，信号只写本地 `strategy_signals` 表、绝不调用 execution router 或券商网关；迁移：`Database` 启动时幂等 `CREATE TABLE IF NOT EXISTS strategy_signals` 与索引，旧库自动建表无需手工迁移；回滚：回退对应提交即可（`strategy_signals` 表保留不影响旧版）；平台：三端（Android 本地 SQLite 同样支持）。

- **收益表述正则增强与人工复核标志**：`compliance.py` 在保留原词表基础上补年化数字必达/保底、百分比保底、承诺保本、排除「保证金」的保证句式与只赚不亏等正则（有界量词防 ReDoS，单段截断 20000 字防回显攻击，`无风险利率` 学术参数不误伤）；`review_advice` 新增 `needs_human_review` 与 `human_review_reasons`（违规或杠杆/代客等敏感触发场景均附可解释原因）。报告生成接入独立收益表述扫描：命中时报告 `status` 与 `audit.status` 置 `blocked` 并抛 `audit_blocked`（G1–G5 门禁定义与五条结果保持不变），trace 元数据写入 `metadata.compliance_return_promise` 并落 `audit_events` 的 `RETURN_PROMISE` 事件。
  默认：正常非承诺文本与组合生成行为不变；迁移：无数据库 schema 变更（复用 `audit_events` 表）；回滚：回退对应提交即可；平台：三端（本地确定性扫描，不调用外部模型）。

- **社区 MCP 目录与外部 MCP 启动故障隔离**：README 新增社区 MCP 数据工具目录（逐项标明用途、只读或写入、是否需密钥、外部非内置属性）与多数据源支持表；新增 `backend/mcp/supervisor.py` 默认空配置的外部只读 MCP 客户端启动监督器（stdio 参数数组禁 shell、逐 server 超时与故障隔离、退避与重连次数封顶、全局并发上限、`readOnlyHint=false` 拦截、描述按不可信元数据截断且不拼系统提示，外部工具不混入本服务固定 10 个只读 MCP 工具）；`scripts/mcp_server.py` 启动自检只读白名单不变；新增只读状态接口 `GET /api/mcp/supervisor` 并在 `GET /api/mcp/connection` 响应附 `external_supervisor` 字段。
  默认：外部监督器默认空配置不启动任何外部子进程，本服务 MCP 服务端 10 个只读工具与拒绝写工具行为完全不变；迁移：无数据库变更与环境变量必填变更；回滚：回退对应提交即可；平台：三端（外部子进程客户端演示面向桌面/服务端 Python 环境）。

- **周度演示卡与三档数据源降级表**：新增 `POST /api/analysis/weekly-demo`（入参 `ticker`/`prediction_date`/`lookback_weeks`/`include_fundamentals`，本地快照或确定性演示数据零密钥无网可跑，顶部红字「教学演示，不构成预测」并附 FinGPT 美股训练与 A 股 T+1/涨跌停制度差异说明）与 `GET /api/data/source-degradation`（AKShare/东财/同花顺并发探测任一可用即命中第 1 档 → 最近不可变快照第 2 档 → DEMO 第 3 档，逐档给出可用/命中/原因/`as_of`/检查时间，绝不 500 白屏）。新增 `LocalSnapshotStore` 内容寻址不可变快照库与 `scripts/update_market_snapshot.py` 本地导入/每日时效脚本；数据页新增 `WeeklyDemoCard.vue` 与 `DataSourceDegradation.vue` 组件展示状态表、当前生效档与「无真实数据库/快照时仅 DEMO 可跑，真实回测不伪造」声明。
  默认：周度卡默认 `allow_online=false` 不联网；降级状态接口在线源探测超时上限 2s（并发总等待有界），DEMO 恒标 `is_demo=true`；迁移：无既有数据库表变更，仅在数据库同级目录按需新增 `market_snapshots/` 不可变快照文件夹；回滚：回退对应提交即可，新增目录保留不影响旧代码；平台：三端（组件纯前端插值渲染，无 HTML 注入）。

- **100 条去标识公开财经新闻情绪小基准**：`backend/analysis/sentiment.py` 固定版本金融情绪词典基线（`fin_lex_v1.0.0`，含否定窗口与程度副词修饰、空文本安全处理）与预留模型打分接口（默认 `executed=false` 并注明 `needs your API key`）；`scripts/build_sentiment_sample.py` 真实抓取公开财经新闻接口（httpx `trust_env=False`、超时与字节硬上限、失败非零退出不伪造样本），去标识 URL/邮箱/电话/作者与编辑署名并剔除个人隐私风险话题后，用双独立规则审阅器等价复核生成 `eval/sentiment_samples.json`（34 positive / 33 negative / 33 neutral，分歧与歧义显式 neutral）与 SHA256 来源元数据；`scripts/run_sentiment_benchmark.py` 离线计算一致率与混淆矩阵，明确区分词典「已实现已执行」（实测一致率 0.94）与模型「已实现未执行」。
  默认：仅新增离线评测模块、样本与脚本，不接入线上投研主链路或自动改判工具结果；迁移：无数据库变更，新增 `eval/sentiment_samples*.json` 与 `eval/results/sentiment_benchmark.json`；回滚：删除新增模块与样本文件或回退对应提交；平台：三端（基准脚本在桌面/服务端 Python 环境离线运行）。

- **IC 曲线报告图与场景化量化降载**：`QuantConfig` 新增量化上限参数，场景 `low_end` 实际生效回测折数上限 `max_folds=2`（`run_qrun` 真实执行折数下降）、强制关闭 OCR（显式开启也不触发）与图表轻量关动画/120 点降采样；`research` 开启 CPCV/DSR/IC 衰减/换手元数据标志（实盘仍默认关）。新增 `ic_decay`/`risk_control` 两类报告组合块（进正式报告并过 G1–G5 审计）；数据页新增量化研究面板展示 IC 衰减纯 SVG 曲线与数据健康红黄绿徽章及红灯问题明细。
  默认：不选场景时 `quant.max_folds=4` 与图表动画保持原行为，前端面板默认展示内置演示 IC 与绿灯示例并支持一键切换坏数据红灯示例；迁移：无数据库变更，仅 `Settings` 新增带默认值的 `quant` 配置组与 `documents.low_end=False`；回滚：回退对应提交即可；平台：三端（low_end 折数与 OCR 约束在服务端执行，Android 原本亦强关 OCR）。

- **数据健康与 qrun 三阶段工作流**：新增 `data_health.py` 与 `scripts/check_data_health.py` 五项红黄绿检查（缺失、价格跳变、量能相对中位数跳变、停牌疑似段、重复日期，阈值可调，已知坏数据总体红且非零退出）；根目录 `workflow.yaml` + `workflow.tickers.yaml`（标的池分离）与 `backend/quant/workflow.py` + `scripts/qrun.py` 一键跑完 dataset→train→trade→test，输出 `train/trade/test` 三目录产物、qlib 风格指标表与含 DSR/PSR/`n_trials`/`embargo_bars`/CI 的评估 JSON。
  默认：qrun 默认用离线确定性行情，严格 YAML safe_load 与策略白名单，非 qrun 创建的非空输出目录拒绝覆盖（须显式 --force）；迁移：仅新增根目录两个 YAML 配置与脚本模块，无数据库变更；回滚：回退对应提交即可；平台：Windows/Linux/macOS 服务端与浏览器（Android 不注册 qrun 任务）。

- **IC 衰减、方差降权、多策略并排与三级风控**：新增 `research_metrics.py` 连续 T+1..T+10 Rank IC 与线性插值半衰期（保留旧 `factors.ic_decay` 离散口径不动）、多模型预测截面方差 `1/(1+λ·归一方差)` 降权、双均线/动量/因子评分（可选注入 LightGBM）同区间可比指标表与事前/事中/事后三级风控表（含 T+N 交易日映射）；`backtest.py` 显式标注并校验 `execution_price='t1_open'` 并新增纯向量化权重回测。
  默认：三级风控与信号函数只输出演示指标与状态标志，绝不触发真实下单；迁移：无数据迁移；回滚：回退对应提交即可；平台：三端。

- **158 条 Alpha158 风格因子与安全表达式引擎**：新增 `backend/quant/alpha158.py` 三组（滚动统计 58、时序 50、量价 50）共 158 条纯 pandas 因果因子表达式，注明「参考 qlib Alpha158 表达式风格，非复现其数据集」；AST 白名单解释器禁止属性访问/dunder/非白名单函数与非常量或超 500 窗口，`FactorEngine.compute` 接入现有 kline 并在 `factors.py` 提供兼容包装（旧函数不动）。
  默认：仅新增因子库与兼容函数，不改变旧因子与信号路径；迁移：无数据迁移；回滚：移除新增模块或回退对应提交；平台：三端。

- **S5 协作链集成验证**：新增四路径端到端协作链测试（正常 Mock LLM、无密钥降级、AI 异常降级、越权钩子不能绕过权限）与前端运行聚合契约测试（Node SSR 实跑 trace 分组/过滤纯函数），校验单 trace 串联工具/信封/报告/审计/hooks 且经 logmask 脱敏，实盘默认关闭红线不变。
  默认：仅新增测试与提取纯函数模块，无运行时默认变更；迁移：无数据迁移；回滚：删除测试或回退对应提交；平台：三端。

- **技能提示词演化与 diff 审阅治理**：`skills/ohecofin/prompts/v1.md`（baseline）与 `v2_candidate.md`（candidate）带 YAML frontmatter 与不可删安全红线，`eval_cases.json` 30 条离线金样；`scripts/eval_skills.py` 输出准确率/引用覆盖率/估算 token 成本 JSON+Markdown 对照表与 unified diff（`--check` 可复现）；`scripts/manage_skill.py` 默认只生成审阅包，激活须 `--approve --reviewer --diff-sha256` 三重一致并过安全红线门禁，支持 `--rollback VERSION` 历史回滚。
  默认：active.json 初始指向 v1，评测与审阅均不自动合并候选，拒绝行为与通过均写审计；迁移：仅新增技能提示词、索引与评测产物文件，无数据库变更；回滚：`python scripts/manage_skill.py --rollback v1` 或回退对应提交；平台：三端。

- **三层记忆来源标签与 Python hooks**：新增 `LayeredMemory`（session 只追加且摘要前后不变、active 按 token 预算裁剪并标 `session/memory/tool` 来源、跨会话 memory 只读注入带只读视图）、`pack_with_source` 与 `HookRegistry`（`on_tool_before/on_tool_after/on_run_end` 三个 callable 钩子时机，只读深冻结参数并过滤凭据键，禁止字符串 import 路径，钩子异常/超时隔离并记审计）。
  默认：钩子默认空注册表不改变行为，发给模型的消息剥离内部标签保持 OpenAI 兼容；迁移：无数据迁移与新增接口；回滚：不传 hooks 或回退对应提交；平台：三端。

- **四维规则基线→AI 复核与共识转 BL 观点**：新增 `rule_baseline.py` 确定性基本面/技术/行业/事件规则基线（每维分数可追溯到指标值、分档依据与证据 ID），基线先行再交模型复核补充；无密钥完整返回基线并标 `ai_review.executed=false`（needs your API key），AI 失败降级保留基线且不覆盖数字；四 Agent 协调共识与辩论共识可转 BL `P/Q/Ω` 供 `/api/advisor/portfolio`（新增可选 `rule_metrics`）与辩论/委员会链路使用。
  默认：不传 rule_metrics 时辩论与组合行为不变，AI 仅文本复核不改权重或下单；迁移：无数据迁移与接口路由新增；回滚：不传新参数或回退对应提交；平台：三端。

- **trace_id 贯穿与 ACP 消息信封**：一次 `/api/chat` 生成（或合法透传 `X-Trace-ID`）统一 `trace_id`，贯穿 `agent_runs`、`tool_calls`、ACP 消息 `agent_messages`（`hash=sha256(canonical core)`，`payload_ref` 仅存脱敏哈希/内部引用）、报告 spec 与审计 metadata；新增只读 `GET /api/traces/{trace_id}` 聚合导出（限条数、logmask 脱敏），运行记录面板默认按 trace 分组并支持导出单 trace JSON。
  默认：无头自动生成 trace_id，非法 X-Trace-ID 拒绝 400，路由新增只读导出接口；迁移：幂等为 agent_runs/tool_calls/reports/audit_events 增加 trace_id 列与新表 agent_messages，无手工数据迁移；回滚：回退对应提交即可，新增列保留不影响旧代码；平台：三端。

- **流式 sources 事件与来源折叠块**：`/api/chat` 每条回答在 `done` 前发且只发一次 `sources`（含本轮 `evidence_ids`、可展示标签与报告 `[n]` 引用编号，异常/辩论阻断路径给出已产生证据或明确空列表）；前端回答下方新增可折叠「来源（本次用到的证据清单）」，与报告 `[n]` 点击核验并存。
  默认：所有完成与异常终止回答均发 sources，纯文本回答为空列表；迁移：仅新增 SSE 事件类型与前端消息可选字段，旧客户端忽略该事件不受影响；回滚：前端忽略 sources 即可回退展示，服务端回滚对应提交；平台：三端。

- **检索三模式与权威档案优先**：`memory.retrieval_mode`（`none | full_history | lexical_rag`，默认 `lexical_rag`、兼容 `lexical`）与 `retrieval_top_k`（默认 4）生效于聊天与辩论记忆注入；已保存用户档案/风险档位作为权威事实先附并打标，历史决策与跨会话对话标辅助/不可信且过滤换行与【】防伪造；提供 `scripts/retrieval_eval.py` 20 题离线自评。
  默认：lexical_rag + top-4，none 模式不注入历史决策记忆但工具与权威档案仍可用；迁移：仅新增配置默认值与已有表只读检索，无数据迁移；回滚：设 `retrieval_mode: full_history` 或回退对应提交；平台：三端。

- **证据账本状态机与降级链**：新增 `extraction_items`（pending/confirmed/rejected 与 text_layer/llm_json/ocr/manual 来源方法、置信度、确认人/时间），报告 extraction 块只认账本 confirmed（手工自报 status 不采信）；抽取支持文本层正则优先、LLM JSON 补充与可注入 OCR 可选兜底，预览页新增逐项确认/驳回/重开与字段修改重提。
  默认：新抽取项一律 pending，报告只引用 confirmed，OCR 默认关闭（low_end/Android 强制关闭）；迁移：自动幂等建表并把存量 candidate_points 的 approved 迁移为 confirmed（保留原表不覆盖已有账本状态）；回滚：执行对应提交 git revert，历史账本表保留不影响旧代码；平台：三端。

- **三端能力矩阵**（新增只读接口）：`GET /api/capabilities` 返回「浏览器 / Windows 桌面 / Android」六项能力的声明矩阵，以及各端在当前运行时下的实际能力（源码运行的桌面端会如实显示更新方式为「跳转 Release」）。
  默认：接口始终可用；迁移：无数据迁移；回滚：移除接口即可，暂无其他模块依赖；平台：三端。

- **第二轮深度优化启动与仓库卫生恢复**：按《深度优化方案（第二轮）》推进容量护栏、时序评测、优化器族、证据账本、智能体工程、量化研究、金融情绪/MCP、合规四图与 PPTX 导出，并恢复治理台账与版本单一来源。
  默认：实盘默认关闭且 DEMO 零密钥可用，新增预览不落库；迁移：SQLite 新表与新增列采用幂等迁移，无手工数据迁移；回滚：按任务提交执行 git revert 回滚并在数据库变更前备份临时库；平台：三端。

## 1.1.6（2026-12-07）

- **同花顺金融数据接入（Financial-API）**：新增 `backend/integrations/hithink/`，保留上游 113 个远端函数，新增 `HithinkProvider` 与 6 个只读工具（`hithink_market` / `hithink_financials` / `hithink_fund` / `hithink_derivatives` / `hithink_special` / `hithink_news`）；`FINAGENT_HITHINK__ENABLED` 默认关闭，Key 复用 `HITHINK_FINANCE_API_KEY` / keyring / 用户级凭据文件；不替换 AKShare 全市场快照主链路。
- **现有工具链兜底**：`get_quote` 对本地快照缺失标的调用同花顺定向行情；`get_financial` 在主 Provider 失败或为空时调用同花顺财务指标；结果均标注实际来源。
- **设置页**：API 密钥新增「同花顺金融数据（可选数据源）」入口，支持加密保存与清除。
- **测试**：新增客户端路由契约、Provider 归一化、工具参数/错误/截断、装配开关与 `get_quote`/`get_financial` 兜底测试；真实接口冒烟在无 Key 时自动跳过。
- **Node 演示版**：新增 `lib/updater.js` 与 `/api/update/{check,status,apply,open}`（GitHub Release 检查 + 60 分钟缓存，写操作仅限回环客户端/Host/校验头）；设置页支持可选数据源密钥 `tushare_token` / `hithink_finance_api_key`。
- **Android 打包兼容**：内嵌 Python 依赖补齐 `requests`，修复同花顺模块导入导致的启动失败；双端应用内更新沿用 v1.1.5 机制，版本号升至 1.1.6（versionCode 10007）。

## 1.1.5（2026-12-05）

- **应用内更新（双端）**：启动自动检查 GitHub Release（默认 `ClassTechStar/Oh-EcoFin-Agent`），顶栏横幅 + 设置页「版本与更新」；Windows 安装版一键下载 → SHA-256 校验 → 静默覆盖安装 → 自动重启（UAC 授权由系统弹出）；Android 下载 APK 并校验后拉起系统安装器（首次需授予「安装未知应用」，系统安装确认不可跳过）。
- **版本单一来源**：新增 `backend/version.py`，desktop exe 版本资源、安装器、APK、Node 演示版与 README 由 `tests/test_release_version.py` 守护一致。
- **构建与发版门禁**：`desktop/build.ps1` 一条命令完成前端 → PyInstaller → Inno Setup；`mobile/build_android.ps1` 强制 release 签名（缺失即失败，不回退 debug）并运行 `AppUpdateRulesTest` + `scripts/verify_apk.py`（签名指纹/版本/权限/minSdk）。
- **Android 签名**：启用并固化新 release 证书（SHA-256 `0e2cde58…8b76f`）；旧签名（≤1.1.3）**必须卸载后安装**。
- **移动端适配**：应用名统一「哦经金智能体」，自适应图标品牌蓝底 + Android 13 主题图标；启动页与系统栏安全区适配 Android 15+ 强制 edge-to-edge。
- **修复**：更新面板「上次检查时间」多余字符；空状态操作按钮窄屏不换行。

## 1.1.3（2026-12-04）

- **信源可追溯**：新闻与引用新增 L1–L4 权威度及分级理由；辩论按等级加权，报告与前端展示图例，评估新增 `high_grade_source_ratio`。
- **决策归因**：T+N 结算消费 committee 六段原文、run 失败原因与实际收益，输出 `{category,evidence,lesson}`；同标的教训注入后续研判，新增 `/api/memory/attribution_stats`。无人工标注时准确率为 `null`。
- **辩论可度量**：新增初始/最终分歧、收敛速度、改判解释比例与 `debate_score`；低分仅提示加轮/置信度下调，不强制收敛。
- **行情降级**：新增可选 Tushare 第三源，链路为东财→新浪→Tushare→冻结卡带，实际来源可见；token 走现有密钥链路。
- **量化扩展**：新增 MACD/RSI/布林/网格策略与 walk-forward；因子新增 5 分位分层、多空收益与相关性去重。
- **目标投顾**：养老/教育/购房目标 + 固定种子蒙特卡洛，展示达标概率与 P10/P50/P90（教学模拟，非收益承诺）。
- **每日复盘**：交易日 15:30 自选股四维分析，同日幂等落盘；无推送渠道时明确“未推送”，不伪造送达。
- **评估资产**：新增 `scripts/gen_report.py`（Markdown/PDF）与 mock/real 防混淆门禁；bench 新增 2026-12-04 留档，报告组合 P95 586.77ms（预热后）。
- **验证边界**：Android 已在模拟器验证（非真机）；真实消融、50 例人工归因标注、Tushare 真实联网与真实 Webhook 尚未执行。

## 1.1.2（2026-12-03）

### 安全

- **P0-1**：CORS 预检（OPTIONS）不再被局域网访问令牌拦截——预检请求本就不携带自定义头；同时更正中间件顺序注释（Starlette 中后注册的 `@app.middleware` 位于 `CORSMiddleware` 之外）。
- **P0-2**：局域网令牌不再明文写入启动日志，仅保留前 4 位指纹。

### 性能

- **P1-4**：报告 HTML / Word / Excel 三种格式改为线程池并行渲染；图表 PNG 仍串行（matplotlib 非线程安全）。

### 可靠性 / 一致性

- **P1-5**：数据集上传错误（400/413）统一为 `code / message / hint` 三段式，`hint` 不再丢失。
- **P0-3**：评估器新增 `--mock` 确定性模拟网关，可在零密钥、零联网下跑通 A–E 全组；产物强制标注 `mode=mock`。

### 文档

- **P2-6**：README 中 `eval/` 与 `docs/`（`cost_report/`）的描述与仓库实际产物对齐。

### 升级提示（行为变更）

局域网模式下，**访问令牌不再打印在启动日志中**。需要手机连接地址时，请改用：

1. 本机打开「设置 → 服务健康」，复制「手机连接地址」；或
2. 本机访问 `http://127.0.0.1:8765/api/health`，读取 `lan.connect_url` / `lan.token`（仅本机可见，其他设备访问不返回该字段）。

令牌本身不变（仍由本地密钥存储持久化），无需重新配对。
