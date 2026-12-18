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
