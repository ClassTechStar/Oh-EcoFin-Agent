# 每日同步

> 每个工作日结束前更新：当日完成、次日计划、阻塞与需决策事项。
> 任务状态以 [`TASKS.md`](TASKS.md) 为准，测试明细见 [`TEST_RECORDS.md`](TEST_RECORDS.md)。

## 2026-12-19（第 1 个工作日）

### 当日完成

- 现状勘察：方案文档通读；核对 v1.1.6 代码证据、规范工具与提交格式；基线测试（pytest 1013 通过 / 1 跳过，ruff 全绿）。
- 任务拆解：[`TASKS.md`](TASKS.md)——6 个阶段、60 个任务、390h，含「方案条目 → 任务」覆盖对照。
- **阶段 S0 全部完成（5 / 5）**：
  - S0-T01 三端能力矩阵单一来源：`backend/capabilities.py` + `GET /api/capabilities`（16 例）；
  - S0-T02 能力矩阵门禁：`scripts/verify_capability_matrix.py`（矩阵 / README / 实现与装配三项对拍）、
    README 能力表、CI 步骤（16 例）；
  - S0-T03 CHANGELOG 四要素规范与守护：规范写入 CHANGELOG 头部、`scripts/verify_changelog.py`、
    README 发布清单同步（21 例，随后随 S0-T04 的解析扩展增至 27 例）；
  - S0-T04 发布页生成器：`scripts/gen_release_notes.py`（固定五节）、README「已知边界」小节、
    发布清单改为调用脚本（38 例）；对本机真实 `release/` 产物生成的 SHA-256 与 `sha256sum` 一致；
  - S0-T05 提交规范守护：`scripts/verify_commit_message.py`（53 例），分支既有提交自检通过。
- 阶段验收：相关门禁全绿（能力矩阵门禁 3 项 PASS、CHANGELOG 四要素守护通过、提交信息自检通过）；
  发布页可由脚本自动产出。

### 提交记录

| 提交 | 类型 | 任务 |
|---|---|---|
| `5a8ae2c` | docs(docs) | 任务清单与开发约定（阶段 S0 前置） |
| `9700a7f` | feat(backend) | S0-T01 |
| `c39ee75` | ci(backend) | S0-T02 |
| `46b9d12` | docs(release) | S0-T03 |
| `ecf0ee4` | feat(release) | S0-T04 |
| `da9a52d` | ci(release) | S0-T05 |

说明：S0-T05 自检发现任务清单提交与 S0-T02 提交的 scope 不在约定范围，已在本分支（未推送）改写提交信息，
文件树不变；新旧哈希对照见 [`TEST_RECORDS.md`](TEST_RECORDS.md) 的 S0-T05 记录。

### 质量数据

- ruff：`ruff check backend tests desktop scripts eval` → All checks passed。
- pytest：1013 → **1157 通过 / 1 跳过**（+144 例），全量通过率 100%。
- 新增模块行覆盖率（标准库 `trace`）：`backend/capabilities.py`、`scripts/verify_capability_matrix.py`、
  `scripts/verify_changelog.py`、`scripts/gen_release_notes.py`、`scripts/verify_commit_message.py` 均为 100%。

### 次日计划

- 进入阶段 S1（拆 `create_app` + 热点函数 + 复杂度棘轮）：先做 S1-T01 路由表基础设施与路由清单金样
  （`tests/golden/routes.json`），再按 S1-T02…T07 逐段抽出 `wire_*`，每段都用金样对拍路由集合；
  之后 S1-T08…T13 热点函数、S1-T14 `code_metrics.py`、S1-T15 复杂度棘轮。
- 每个任务仍按「开发 → 单测 → ruff 零告警 → 全量回归 100% → 测试记录 → 单任务提交」执行。

### 阻塞与需决策

- 无阻塞。以下三点已按最合理方式处理，如需调整请告知：
  1. **方案 §11.2 模板里的 APK 文件名**（`Oh-EcoFin-Agent-x.y.z.apk`）与仓库实际约定
     （`OhEcoFin-Agent-<版本>.apk`——构建脚本、Android 原生更新规则、README 下载链接三处一致）不符。
     发布页生成器按仓库约定实现，并用用例把文件名与更新器、构建脚本锁在一起；方案文档未改。
  2. **既有 ruff 配置告警**：`pyproject.toml` 的 ignore 含已被 ruff 移除的 `UP038`（每次运行输出一条告警），
     `SIM108` 重复列出。记入 S5-T01（ruff 改硬门禁）一并清理，避免与 S0 任务混提。
  3. **CI 的 ruff 步骤目前是 `--exit-zero`，且范围不含 `tests` / `desktop`**：同样记入 S5-T01 改为硬门禁。
- 待仓库所有者决定（不阻塞开发）：分支 `feat/deep-optimization-panache` 尚未推送；GitHub Actions 无法在
  本地运行，CI 相关改动（S0-T02 的门禁步骤、S5-T01 / S5-T02）目前只有本地验证，首次推送后需确认首跑结果。
  commit-msg 钩子为可选项，未在本克隆启用（启用方式见 TASKS.md §1）。
