# 每日同步

> 每个工作日结束前更新：当日完成、次日计划、阻塞与需决策事项。
> 任务状态以 [`TASKS.md`](TASKS.md) 为准，测试明细见 [`TEST_RECORDS.md`](TEST_RECORDS.md)。

## 2026-12-19（第 1 个工作日）

### 当日完成

- 现状勘察：方案文档通读；核对 v1.1.6 代码证据、规范工具与提交格式；基线测试（pytest 1013 通过 / 1 跳过，ruff 全绿）。
- 任务拆解：[`TASKS.md`](TASKS.md)——6 个阶段、61 个任务、398h，含「方案条目 → 任务」覆盖对照
  （开工时 60 个 / 390h；当日复核新增 S1-T16）。
- **阶段 S0 全部完成（5 / 5）**：
  - S0-T01 三端能力矩阵单一来源：`backend/capabilities.py` + `GET /api/capabilities`（16 例）；
  - S0-T02 能力矩阵门禁：`scripts/verify_capability_matrix.py`（矩阵 / README / 实现与装配三项对拍）、
    README 能力表、CI 步骤（16 例）；
  - S0-T03 CHANGELOG 四要素规范与守护：规范写入 CHANGELOG 头部、`scripts/verify_changelog.py`、
    README 发布清单同步（21 例，随后随 S0-T04 的解析扩展增至 27 例）；
  - S0-T04 发布页生成器：`scripts/gen_release_notes.py`（固定五节）、README「已知边界」小节、
    发布清单改为调用脚本（38 例）；对本机真实 `release/` 产物生成的 SHA-256 与 `sha256sum` 一致；
  - S0-T05 提交规范守护：`scripts/verify_commit_message.py`（53 例），分支既有提交自检通过。
- **阶段 S1 进行到 T07（7 / 16）**：
  - S1-T01 路由表基础设施（`backend/api/routing.py`）+ 路由清单金样 `tests/golden/routes.json`（65 条）；
  - S1-T02～T06 逐域抽出 `wire_core` / `wire_data` / `wire_agent` / `wire_trading` / `wire_advisor` /
    `wire_reports` / `wire_audit`，每一步都用金样对拍路由集合；
  - S1-T07 `assemble` 收口：装配注册表 `backend/api/registry.py`、启动阶段标注与分段挂载钩子、
    `AppContext` 拆成 13 个按域的构建 / 注册函数、工具注册金样 `tests/golden/tools.json`（5 个设置变体）、
    门禁脚本接入装配注册表。
  - 结果：`create_app` 跨度 1196 → 26 行（验收 ≤ 80 行），`backend/app.py` 1880 → 594 行，
    65 条路由全部来自注册表。
- 复核与修正（不在原任务清单内，S1-T07 复核时发现）：
  - 此前各任务记录的「行覆盖率 100%」是统计口径错误（标准库 `trace` 漏了 `--missing`），已逐条重算更正，
    并新增任务 S1-T16 补齐拆分后各模块的错误分支用例；
  - `tests/test_updater.py` 的更新接口用例会真的调用 `ShellExecuteExW("runas")` 启动假安装包，
    是测试日志里「Windows fatal exception」噪音的来源，已改为注入空操作启动器（独立提交）。

### 提交记录

| 提交 | 类型 | 任务 |
|---|---|---|
| `5a8ae2c` | docs(docs) | 任务清单与开发约定（阶段 S0 前置） |
| `9700a7f` | feat(backend) | S0-T01 |
| `c39ee75` | ci(backend) | S0-T02 |
| `46b9d12` | docs(release) | S0-T03 |
| `ecf0ee4` | feat(release) | S0-T04 |
| `da9a52d` | ci(release) | S0-T05 |
| `92c28e5` | docs(docs) | 阶段 S0 收尾时的同步记录 |
| `6c6a10b` | feat(backend) | S1-T01 |
| `dcccc52` | feat(backend) | S1-T02 |
| `a44fdb6` | feat(backend) | S1-T03 |
| `942a57e` | feat(backend) | S1-T04 |
| `8675ceb` | feat(backend) | S1-T05 |
| `3bdefda` | feat(backend) | S1-T06 |
| `2e1443a` | test(backend) | 更新接口用例不再真的提权启动安装器（测试修正） |
| `git log --grep '任务：S1-T07'` | feat(backend) | S1-T07（本条同步记录随该提交入库） |

说明：S0-T05 自检发现任务清单提交与 S0-T02 提交的 scope 不在约定范围，已在本分支（未推送）改写提交信息，
文件树不变；新旧哈希对照见 [`TEST_RECORDS.md`](TEST_RECORDS.md) 的 S0-T05 记录。

### 质量数据

- ruff：`ruff check backend tests desktop scripts eval` → All checks passed。
- pytest：1013 → **1236 通过 / 1 跳过**（+223 例），全量通过率 100%。
- 行覆盖率（更正后口径；全量 = 全部 1236 例，分母为可执行行）：`backend/capabilities.py` 与
  `backend/api/routing.py` 100%；拆分出的其余 `backend/api/*.py` 为 75.6%（`agent.py`）– 93.5%
  （`registry.py`），`backend/app.py` 92.4%；S0 新增的 4 个守护脚本 96.4%–99.3%。未执行行均为
  拆分前就缺用例的错误分支，逐文件数字见 [`TEST_RECORDS.md`](TEST_RECORDS.md) 文首更正说明与 S1-T07 记录。

### 次日计划

- 先做 S1-T16（拆分后各模块错误分支用例补齐，8h）：把拆分出的 `backend/api/*.py` 与 `backend/app.py`
  的行覆盖率补到逐文件 ≥ 95%，锁定拆分后的行为，再做热点函数重构。
- 之后 S1-T08（`reports/service.py compose`）、S1-T09～T13 热点函数、S1-T14 `code_metrics.py`、
  S1-T15 复杂度棘轮。
- 每个任务仍按「开发 → 单测 → ruff 零告警 → 全量回归 100% → 测试记录 → 单任务提交」执行。

### 阻塞与需决策

- 无阻塞。以下三点已按最合理方式处理，如需调整请告知：
  1. **方案 §11.2 模板里的 APK 文件名**（`Oh-EcoFin-Agent-x.y.z.apk`）与仓库实际约定
     （`OhEcoFin-Agent-<版本>.apk`——构建脚本、Android 原生更新规则、README 下载链接三处一致）不符。
     发布页生成器按仓库约定实现，并用用例把文件名与更新器、构建脚本锁在一起；方案文档未改。
  2. **既有 ruff 配置告警**：`pyproject.toml` 的 ignore 含已被 ruff 移除的 `UP038`（每次运行输出一条告警），
     `SIM108` 重复列出。记入 S5-T01（ruff 改硬门禁）一并清理，避免与 S0 任务混提。
  3. **CI 的 ruff 步骤目前是 `--exit-zero`，且范围不含 `tests` / `desktop`**：同样记入 S5-T01 改为硬门禁。
- 执行顺序说明：S1-T16（P1）排在 S1-T08（P0）之前——拆分刚移动了 1200 多行装配与路由代码，
  先把错误分支的用例补上再叠加热点重构，安全网更完整；S1-T08 不依赖 S1-T16，如需先做 P0 可直接调整。
- 复核中发现、未改动的一处隐患（记入 S4 处理）：`POST /api/chat` 的事件循环只在收到 `done` 时退出，
  「引擎未发送终态事件」的兜底分支（`NO_TERMINAL`）实际不可达——引擎若异常结束而不发 `done`，
  连接会靠心跳一直挂着。S4 作业模型（S4-T05 / S4-T07）改造该段时一并处理。
- 待仓库所有者决定（不阻塞开发）：分支 `feat/deep-optimization-panache` 尚未推送；GitHub Actions 无法在
  本地运行，CI 相关改动（S0-T02 的门禁步骤、S5-T01 / S5-T02）目前只有本地验证，首次推送后需确认首跑结果。
  commit-msg 钩子为可选项，未在本克隆启用（启用方式见 TASKS.md §1）。

## 2026-12-19（第二日）：S1 余项 + S2 + S3 + S4 + S5 全部完成

### 今日完成

- S1-T09（策略规则表）、S1-T10（因子去重流水）、S1-T11/T12/T13（辩论/ReAct/每日复盘状态机拆分）、
  S1-T14/T15（度量 + 复杂度预算棘轮，基线 29 个存量函数只缩不涨）、S1-T16（agent.py 72%→98%、
  app.py 94%→98% 行覆盖率，余下仅 main 入口与防御分支）。
- S2-T01～T07：MCP 可信数据面（9 只读工具注解/协议文本/provenance/新工具/并发闸门/mcp_calls 审计/
  零密钥启动断言/连接页/e2e 查数据→读报告→验哈希）。
- S3-T01～T06：LessonsStore（证据必填、pending→validated/rejected、retired 永久、只读 validated）、
  结算反思改登记 pending lesson 且不再直注 prompt、策略不可变版本 policy_version、归因 null 率与
  Lessons 指标、脱敏诊断包 + Issue 模板。
- S4-T01～T15：ResearchSessionStore 防抖落盘与 ReAct 检查点续跑、取消令牌、证据预算空转终止、
  on_round 回调、报告草稿后端化 + expected_revision、研究作业 API/SSE/取消/哈希链账本/事件脱敏、
  冷启动阶段 ready 字段 + 前端分段启动页 + 作业面板、RSS 与连接池观测、dataset_profile/analysis_run 缓存、
  bench_startup 与 bench.yml 冷启动/内存项、Android 模拟器指标如实标注未实测。
- S5-T01～T12：CI 路径过滤 + ruff 硬门禁 + 去重/清理失效 ignore、run-ci 标签门控 + CONTRIBUTING、
  eval 确定性指标 + meta 协议版本化 + 宿主 rubric 脚本 + 信源权重敏感性、五场景 ScenarioProfile +
  verify_scenarios + 合规词汇门禁、untrusted_ingest 提示注入防线与红队用例、实盘双保险（二次确认 +
  HMAC 配置签名）、成本/证据可视化与已阻断常驻条、UI 铁律门禁 + 高对比/简化导航、APK 体积预算、
  北极星七项指标汇总脚本（未采集显式标注）。
- 质量数据：`ruff check backend scripts eval tests desktop` 全绿；全量 pytest 全部通过（含新增 S4/S5 用例）；
  `verify_complexity_budget.py`、`verify_capabilities`、`verify_scenarios.py`、`verify_ui_iron_law.py`、
  `npm run build` 均通过；路由金样更新至 73 条（有意新增：mcp/connection、diagnostics、report-drafts×2、
  researchjobs×3、live/enable）。

### 次日计划

- 分支 `feat/deep-optimization-panache` 推送后观察 GitHub Actions 首跑（路径过滤 / `run-ci` 标签门控 /
  bench 工作流），按实跑结果微调 CI 表达式。
- Android 模拟器环境补测 S4-T09 指标并回填 `docs/bench/startup.md`（当前如实标注未实测）。
- PR 描述附 `scripts/code_metrics.py --compare main..HEAD` 摘要；如需合并由仓库所有者执行。

### 阻塞与需决策

- 无代码阻塞。CI 工作流仅本地 YAML/脚本验证，无法在本机实际触发 GitHub Actions；分支尚未推送（沿用
  「合并与推送由仓库所有者决定」约定，可按用户要求推送）。
- Android 模拟器实测受本机环境限制未执行，已按「不编造」原则在 docs/bench 标注未采集。
