# AGENTS.md — Oh EcoFin Agent 工作区协作规范

> 适用范围：本仓库（仅教学演示，非持牌投顾服务）。所有事实以**当前代码与实测记录**为准，不写未落地能力。
> 版本基线：`backend/version.py::APP_VERSION` 是唯一版本源；第二轮优化在 `v1.1.6` 基线上开发，未发布新 Release 前安装包链接仍指向已发布版本。
> 安全边界与私有漏洞报告渠道见 [SECURITY.md](SECURITY.md)；英文导航见 [README.en.md](README.en.md)。

## 1. 环境与命令表

| 场景 | 命令（仓库根目录执行） | 说明 |
|---|---|---|
| 创建/激活虚拟环境 | `python -m venv .venv` → `.venv\Scripts\activate`（Windows） | Python 3.12，依赖版本锁死在 `requirements.txt` / `requirements.lock.txt` |
| 安装依赖 | `.venv\Scripts\python.exe -m pip install -r requirements.txt` | 第二轮新增 `python-pptx==1.0.2` 与 `xlsxwriter==3.3.7`（来源方案明确要求） |
| 前端构建 | `cd frontend && npm run build` | 首屏 `index-*.js` + `index-*.css` gzip 必须 `< 307200 B`（300KB 预算） |
| 运行单测 | `.venv\Scripts\python.exe -m pytest tests/ -q` | **隔离临时目录铁律**：宿主 safe-delete 守卫按单次工具调用累计删除数（阈值 50）；全量回归使用 `scripts/run_pytest_gate.py --shard-index N --shard-count 12`，每个分片在独立工具调用中执行，以 `Coverage.combine(keep=True)` 无损合并；手工单进程调试用全新唯一 `--basetemp` 与 `-p no:cacheprovider` |
| 静态检查 | `.venv\Scripts\python.exe -m ruff check backend scripts eval tests desktop` | 零告警零错误 |
| 复杂度棘轮 | `.venv\Scripts\python.exe scripts/verify_complexity_budget.py` | 复杂度 ≤20 / 嵌套 ≤4 / 跨度 ≤120；基线内 27 个存量超预算函数**只缩不涨**（新增超预算或存量上升即失败） |
| 全量门禁 | `scripts/verify_capability_matrix.py`、`scripts/health.py --hermetic --expect-red key.primary`、`scripts/check_licenses.py`、`scripts/scan_future_functions.py`、`scripts/audit_strategies.py`、`scripts/validate_eval_results.py eval/results`、`scripts/verify_scenarios.py`、`scripts/verify_ui_iron_law.py`、`scripts/verify_share_intent.py`、`scripts/verify_changelog.py`、`scripts/verify_commit_message.py --range main..HEAD` | 均须退出码 0；无密钥环境 `key.primary` 预期红 |
| 文档与门禁脚本 | `python scripts/sync_llms_docs.py --check`、`python scripts/sync_api_docs.py --check`、`python scripts/verify_docs_links.py`、`python tools/prose_gate.py` | 文档与代码口径一致；详见 `docs/SETUP.md` |
| 文档代码块 | `python scripts/verify_doc_examples.py` | 抽取标记 Python 代码块在新子进程 + 隔离临时 DB + 清空密钥环境变量 + 禁网环境执行，单块超时 ≤30s |
| 端到端/浏览器 | `tests/test_s8_e2e.py`、`tests/test_frontend.py`、`tests/test_round2_e2e.py`；无头 Edge CDP 证据见 `docs/reports/round2-s8-browser.json` | 全程 hermetic 配置，不读写生产数据 |

## 2. 目录约定

| 路径 | 职责 |
|---|---|
| `backend/` | FastAPI 应用、数据基座、投研/投顾/量化、报告与审计、Agent 编排、MCP 适配 |
| `frontend/` | Vue 3 + Vite 前端；`dist/` 构建产物由 `npm run build` 生成，不提交源码地图 |
| `backend-node/` | Node 原生 HTTP 演示后端（零依赖） |
| `desktop/` | pywebview 桌面壳与 PyInstaller `finagent.spec`；`installer/` Windows 安装脚本 |
| `mobile/` | Android Capacitor + Chaquopy 配置与 APK 体积预算 `mobile/apk-size-budget.json` |
| `scripts/` | CLI 工具、基准、门禁与同步脚本；`tools/` 仓库级质量门禁（prose_gate） |
| `docs/` | 设计文档、决策树、集成说明、性能基准、模块测试记录与优化台账 |
| `eval/` | 评测样本（公开新闻情绪 100 条、检索 20 题、技能 30 金样）与结果产物 |
| `skills/ohecofin/` | 技能提示词版本、30 金样、审阅与回滚审计、完整版 `SKILL.md` |
| `paper/` | 只读研究产物目录，由 `paper/manifest.json` 固定 SHA256，不随代码改动编辑 |
| `tests/` | 全部 pytest 用例；`tests/golden/routes.json` 为路由清单金样 |

## 3. 门禁清单（改动前必读）

1. **格式/安全**：Ruff 零告警；复杂度棘轮不涨；`check_licenses.py` 放行；`scan_future_functions.py` 零报警；`audit_strategies.py` 前视审计通过；`validate_eval_results.py` 防 mock/real 混表；`verify_changelog.py` CHANGELOG 四要素（默认/迁移/回滚/平台）；`verify_commit_message.py` 提交格式。
2. **覆盖率**：`scripts/verify_round2_coverage.py` 要求 backend 总覆盖率不低于 `docs/optimization/round2_coverage_baseline.json`（`83.123145%`）；S8 实测 `85.783639%`，只升不降。
3. **提交粒度**：一个原子任务一次合规提交，`type(scope): description`；scope 限 `backend/frontend/mobile/eval/mcp/docs/ci/release/test`；`feat/fix/perf/refactor` 正文含 `背景：`/`解决手段：`/`收益：` 三段与单行单节号 `任务：R2-Sx-T0y（方案 §z）`，ID 登记在 `docs/optimization/TASKS.md`；新增/改名 HTTP 路由须先更新 `tests/golden/routes.json`、`tests/test_api_wiring.py::DOMAINS` 并在提交说明写 `路由说明：`；**禁止 `git push`**。
4. **性能预算**：首屏 gzip `<307200 B`；`bench_core` P95 `<2000ms`；`bench_startup` s2 `≤8s` / s4 `≤30s`；PPTX 单文件 `pptx_max_bytes=5242880`；APK 体积预算见 `mobile/apk-size-budget.json`。

## 4. 公开 API 钉子规则

- `tests/golden/routes.json` 是应用实际路由清单（路径 + 方法 + handler 名）的金样；`tests/test_api_wiring.py` 钉住各域路由顺序。
- 新增或改名 API 必须先经 `backend.api.routing.write_golden` 重新生成金样、同步 `DOMAINS`、同步 `docs/api.md` 与 `README.md` 公开 API 摘要表（由 `scripts/sync_api_docs.py --check` 与 `tests/test_public_api.py` 校验），否则 CI 失败。
- 内部管理/诊断接口（如 `/api/diagnostics`、报告草稿）不得在公开 API 摘要中误标为鉴权开放接口。

## 5. 文档代码块可执行规则

- 文档中的 Python 代码块要么标注为不可执行示例（如 ```text），要么保证在**新子进程 + 隔离临时 DB + 清空密钥环境变量 + 禁网**下退出码 0（`tests/test_public_timeseries.py` 与 `scripts/verify_doc_examples.py` 会抽取执行）。
- 不得在示例代码块中调用真实交易、联网抓取或读取用户密钥。

## 6. 「改数据必跑」矩阵

| 改动类型 | 必须重跑的验证 |
|---|---|
| 数据库表/列/迁移（`backend/db.py`） | 全量 pytest + `test_legacy_database_migrates*` + 模块 12 分片回归 |
| 路由/API 契约（`backend/api/`） | `write_golden` + `test_api_wiring.py` + `test_route_contract.py` + `scripts/verify_capability_matrix.py` |
| 报告/审计/证据（`backend/reports/`、`backend/audit/`） | `test_reports.py`、`test_api_reports.py`、`test_trust_audit.py`、`test_compliance_returns.py`、`test_pptx_and_charts.py`、PPTX 导出 sha |
| 合规/场景/场景开关（`backend/quant/compliance.py`、`backend/scenarios.py`） | `scripts/verify_scenarios.py`、`test_portfolio_compliance.py`、`test_api_advisor.py`、`test_compliance_returns.py` |
| 量化/评测/切分（`backend/quant/`、`scripts/qrun.py`） | `test_factors.py`、`test_ic_and_risk.py`、`test_qrun.py`、`test_data_health.py`、`scripts/scan_future_functions.py`、`scripts/audit_strategies.py` |
| 前端（`frontend/src/`） | `npm run build` + 首屏 gzip 预算 + `test_frontend.py` + `verify_ui_iron_law.py` |
| 依赖/版本（`requirements*.txt`、`backend/version.py`） | `check_licenses.py`、`test_release_version.py`、`test_check_licenses.py`、全量回归 |
| 文档/技能/paper（`README*`、`docs/`、`skills/`、`paper/`） | `sync_llms_docs.py --check`、`sync_api_docs.py --check`、`verify_docs_links.py`、`tools/prose_gate.py`、文档代码块 e2e |

## 7. 铁律与红线

1. **LLM 只决定调用哪个确定性工具并解释结果**：业务数字由确定性代码计算，附数据集 sha256 / result_hash / chart spec_hash，经 G1–G5 审计；无密钥必须能本地出结果并如实标注 `executed=false`。
2. **实盘双保险**：`execution.live_enabled=False` 出厂默认，场景降载、钩子、外部 MCP 均不得绕过；本地模拟信号强制 `is_simulation=1`、`live_order_sent=0`。
3. **证据闸**：报告 extraction 块只认 `extraction_items` 中 `confirmed` 记录；`G2_EVIDENCE` 语义与 `value_num=None` 口径不变。
4. **MCP 只读**：本服务 `READONLY_TOOLS` 恒为 10 个只读工具，`OPEN_WORLD_TOOLS` 为空；外部 MCP 客户端监督器默认空配置、工具描述按不可信输入处理且绝不混入内置白名单。
5. **诚实标注**：真实执行写「已实现已执行」，需要 API Key / 外部环境的项写「已实现未执行」并给原因；DEMO 数据绝不冒充实时行情或真实回测。
