# Oh-EcoFin Agent 深度优化第二轮 · 标准化开发任务清单

> 依据：`Oh-EcoFin-Agent-深度优化方案第二轮.md`（SHA256 `c152c7871c990823c8b2779294785444bb5fa65eba1728a77e61cae174fa5ea2`），基线 `main`@`eb2ae77`。
> 共 **38 个原子任务**，全部预估工时为 **5–8 小时**（标准单人工程工时，含设计/编码/测试/评审，非 AI 墙钟时间），合计 253 人时。
> **执行与提交纪律**：模块串行门禁（前一模块全量测试、覆盖率≥基线且无回归后才进入下一模块）；每个原子任务对应一次 Git 提交（`type(scope): description` + 背景/解决手段/收益 + `任务：<ID>（方案 §x）`）。预计工时是分配与计划口径，实际执行通过测试证据核销。

## 0. 需求覆盖审计摘要

| 来源范围 | 条目数 | 处置口径 |
|---|---:|---|
| §2 参照借鉴表全部行 | 142 | 已实现/适配映射 128 行；方案 C 级明确不学 14 行（逐条给理由）；无静默遗漏 |
| §3 跨项目模式 | 16 | 全部映射到任务 |
| §4 接缝 G1–G14 | 14 | 全部映射到任务（G12 记录现场已部分存在的差异） |
| §5–§17 规范性条目 + 用户 U1–U6 | 76 | 全部映射到任务 |
| 完整逐项矩阵 | — | `round2_traceability.json` / `ROUND2_TRACEABILITY.md`，由测试验证任务 ID 闭环 |

## 1. 风格基线与技术边界（取自 backend/quant/portfolio.py, backend/api/advisor.py, frontend/src/views/AdvisorView.vue）

- Python：4 空格缩进、双引号优先、`from __future__ import annotations`、中文模块/函数说明、类型注解、Pydantic v2 `BaseModel`、FastAPI `APIRouter` 经 `RouteTable` 装配；Ruff `line-length=100`，函数复杂度≤20 / 嵌套≤4 / 跨度≤120。
- 前端：Vue 3 `<script setup lang="ts">`、2 空格缩进、单引号脚本字符串、Composition API、既有 `Md*` 组件与 ECharts 懒加载；不新增 ESLint/Prettier 或图表库依赖，门禁为 `npm run build` + gzip<300KB + `verify_ui_iron_law.py`。
- 存储：SQLite 参数化 SQL，在 `backend/db.py` 的 `DDL` + `_COLUMN_MIGRATIONS` 做幂等迁移；不改动既有目录树，仅新建方案明确要求的 `skills/`、`paper/`、`tools/` 和 `workflow*.yaml`、`marketplace.json` 等文件。
- 版本：`backend/version.py` 的 `APP_VERSION` 为唯一发布版本源；本轮为 v1.1.6 基线上的后续正式代码构建，不伪造新的 GitHub Release 下载链接。

## 2. 依赖与执行流程图

### 2.1 主执行与模块门禁流程

```mermaid
flowchart TD
  A[开始模块 M 当前任务 T] --> B[实现最小切片 + 同步单测]
  B --> C{T 范围测试与 Ruff 通过?}
  C -- 否 --> F[定位根因修复 最多3轮新假设]
  F -->|有新证据| B
  F -->|仍失败| G[记录阻塞或 git 回退 T 未提交改动]
  C -- 是 --> D[核对安全项与任务验收标准]
  D --> E{该模块还有未完成任务?}
  E -- 是 --> H[按任务 ID 校验并独立 Git 提交]
  H --> B
  E -- 否 --> I[模块全量 coverage pytest + 回归门禁 + 前端/bundle 检查]
  I --> J{通过率100% 且 覆盖率>=83.12135665%?}
  J -- 否 --> K[停在当前模块修复 禁止进入下一模块]
  K --> B
  J -- 是 --> L[提交模块测试记录并进入下一模块]
```

### 2.2 模块依赖关系

```mermaid
flowchart LR
  S0[S0 卫生与基线] --> S1[S1 容量护栏]
  S1 --> S2[S2 Purged CPCV DSR]
  S2 --> S3[S3 优化器族]
  S1 --> S3
  S3 --> S4[S4 账本与检索]
  S4 --> S5[S5 Trace/基线/技能]
  S3 --> S5
  S5 --> S6[S6 因子/qrun]
  S6 --> S7[S7 NLP/MCP/降级]
  S7 --> S8[S8 合规/四图/PPTX]
  S8 --> D14[§14 文档/prose_gate/CI]
  D14 --> S15[全链路联调/基准/打包交付]
  S2 --> S15
  S5 --> S15
```

### 2.3 失败回退路径

```mermaid
flowchart TD
  X[测试或门禁失败] --> Y{是否已提交该任务?}
  Y -- 否 --> Z[仅暂存/撤销本任务明确文件 hunk]
  Z --> R[复跑失败用例 + 邻近模块回归]
  Y -- 是 --> W[定位引入回归的任务提交 SHA]
  W --> V[git revert 该任务提交 保留历史]
  V --> R
  R --> Q{复验是否通过?}
  Q -- 是 --> P[从检查点恢复继续 记录偏差]
  Q -- 否 --> O[停在当前模块 输出阻塞证据清单 禁止跨模块带病推进]
```

## 3. 标准化任务清单（逐项可分配/可验收）

| ID | 模块/优先级 | 任务名称 | 负责人角色 | 预估工时 | 依赖任务 | 方案条目 | 状态 |
|---|---|---|---|---:|---|---|---|
| `R2-S0-T01` | S0 / P0 | 恢复治理台账、修复断链与统一版本/提交守卫口径 | 平台/后端工程师 | 6h | 无（首个任务） | §16 S0、§5 | pending |
| `R2-S0-T02` | S0 / P0 | 修复基线门禁、重建复杂度基线并留存覆盖率与性能基准 | 测试/DevOps 工程师 | 6h | R2-S0-T01 | §16 S0、§17 | pending |
| `R2-S1-T01` | S1 / P0 | 实现容量分/封顶纯函数、独立意愿题与金样 | 量化/后端工程师 | 6h | R2-S0-T02 | §6.1 | pending |
| `R2-S1-T02` | S1 / P0 | 实现 Beta 分带校准、risk_bands.json 与 R2–R5 模板 | 量化/数据工程师 | 6h | R2-S1-T01 | §6.2、§6.5 | pending |
| `R2-S1-T03` | S1 / P0 | 接入投顾护栏 API、边填边算前端与 S1 模块门禁 | 全栈工程师 | 8h | R2-S1-T02 | §6.1–§6.5、§17 | pending |
| `R2-S2-T01` | S2 / P0 | 实现 PurgedKFold/PurgedGroupKFold/WalkForwardSplit 与 embargo | 量化算法工程师 | 8h | R2-S1-T03 | §7 | pending |
| `R2-S2-T02` | S2 / P0 | 实现 PSR/DSR 解析公式与 CPCV 路径重建 | 量化算法工程师 | 6h | R2-S2-T01 | §7 | pending |
| `R2-S2-T03` | S2 / P0 | 接入 walk-forward purge/embargo/DSR 与 meta.json executed 协议 | 量化/评测工程师 | 6h | R2-S2-T02 | §7、§5 原则⑤ | pending |
| `R2-S2-T04` | S2 / P0 | 落地公开时序金样、S2 文档/SKILL 初稿与模块门禁 | 量化/测试工程师 | 6h | R2-S2-T03 | §7、§2.2#10-11,#15 | pending |
| `R2-S3-T01` | S3 / P0 | 实现优化器族、风险模型选项、6 类风险口径与组合诊断 | 量化算法工程师 | 8h | R2-S2-T04 | §8、§2.3#6,#9,#10、§2.4#1,#2,#11 | pending |
| `R2-S3-T02` | S3 / P0 | 实现优化器选择树、辩论观点转 BL 与报告诊断块 | 量化/后端工程师 | 6h | R2-S3-T01 | §8、§2.3#3、§2.4#8,#10、§17 BL | pending |
| `R2-S3-T03` | S3 / P0 | 投顾页优化器选择树与漂移/风险贡献可视化及 S3 门禁 | 前端/全栈工程师 | 8h | R2-S3-T02 | §8、§2.3#5,#12 | pending |
| `R2-S4-T01` | S4 / P0 | 实现 extraction_items 状态机、降级链与 confirmed 报告门禁 | 后端/数据工程师 | 8h | R2-S3-T03 | §9.1 | pending |
| `R2-S4-T02` | S4 / P0 | 实现检索三模式、权威档案优先与 20 题检索自评 | 后端/检索工程师 | 6h | R2-S4-T01 | §9.2、§2.1#7,#8,#12 | pending |
| `R2-S4-T03` | S4 / P0 | 实现流式 sources 事件、前端来源折叠块与 S4 门禁 | 全栈工程师 | 6h | R2-S4-T02 | §9.3、§2.1#9 | pending |
| `R2-S5-T01` | S5 / P0 | 实现 trace_id 贯穿、ACP 消息信封与运行记录聚合 | 后端/智能体工程师 | 8h | R2-S4-T03 | §10 trace/ACP、§2.5#2,#3 | pending |
| `R2-S5-T02` | S5 / P0 | 实现四维规则基线→AI 复核与多空共识转观点 | 智能体/量化工程师 | 8h | R2-S5-T01 | §10 规则基线、§2.5#1,#10、§2.6#3,#4 | pending |
| `R2-S5-T03` | S5 / P0 | 实现三层记忆来源标签、可脚本化 hooks 与权限对齐 | 后端/智能体工程师 | 6h | R2-S5-T02 | §10 记忆/hooks、§2.11#1,#3,#4 | pending |
| `R2-S5-T04` | S5 / P0 | 实现 30 金样技能演化、diff 审阅与版本回滚闭环 | 智能体/评测工程师 | 6h | R2-S5-T03 | §10 技能演化、§17 技能治理 | pending |
| `R2-S5-T05` | S5 / P0 | 完成 S5 协作链集成测试与模块门禁 | 测试/全栈工程师 | 5h | R2-S5-T04 | §10、§2.5#8 | pending |
| `R2-S6-T01` | S6 / P0 | 实现三组 158 条 Alpha158 风格因子与安全表达式引擎 | 量化/数据工程师 | 8h | R2-S5-T05 | §11 Alpha158 | pending |
| `R2-S6-T02` | S6 / P0 | 实现 IC 衰减、方差降权、多策略并排与三级风控 | 量化工程师 | 8h | R2-S6-T01 | §11 IC/方差/风控、§2.7#1-5,#10、§2.8#4 | pending |
| `R2-S6-T03` | S6 / P0 | 实现数据健康检查与 qrun workflow YAML 三阶段工作流 | 量化/平台工程师 | 8h | R2-S6-T02 | §11 健康/qrun/train-trade-test、§2.8#1,#3,#9、§2.9#1 | pending |
| `R2-S6-T04` | S6 / P0 | 补齐 IC 曲线图、场景化降载与 S6 模块门禁 | 全栈/量化工程师 | 5h | R2-S6-T03 | §11、§15 low_end/research | pending |
| `R2-S7-T01` | S7 / P0 | 构建 100 条去标识公开新闻情绪小基准 | 金融 NLP/数据工程师 | 6h | R2-S6-T04 | §12 情绪基准、§2.10#4、§17 情绪 | pending |
| `R2-S7-T02` | S7 / P0 | 实现周度演示卡、三档数据源降级表与数据时效更新说明 | 全栈/数据工程师 | 8h | R2-S7-T01 | §12 周度卡/降级表、§2.6#5、§2.10#2,#3,#10、§2.12#5,#6、§2.8#10 | pending |
| `R2-S7-T03` | S7 / P0 | 补齐 MCP 目录/启动故障隔离与 S7 模块门禁 | MCP/后端工程师 | 6h | R2-S7-T02 | §12 MCP、§2.11#5、§2.9#10 | pending |
| `R2-S8-T01` | S8 / P0 | 增强收益表述规则、人工复核标志与合规链联动 | 后端/合规工程师 | 6h | R2-S7-T03 | §13 合规、§2.5#4、§2.6#2 | pending |
| `R2-S8-T02` | S8 / P0 | 实现两策略推荐卡、回测指标与本地信号消息中心 | 全栈工程师 | 6h | R2-S8-T01 | §13 策略卡、§2.12#1–4 | pending |
| `R2-S8-T03` | S8 / P0 | 实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算 | 全栈/报告工程师 | 8h | R2-S8-T02 | §13 四图/PPTX/五步、§2.11#10、§2.4#7,#10、§17 PPTX | pending |
| `R2-S8-T04` | S8 / P0 | 完成 S8 前端冒烟与合规审查链 e2e 及模块门禁 | 测试工程师 | 5h | R2-S8-T03 | §13、§15 合规审查 | pending |
| `R2-S14-T01` | S14 / P1 | 编写 AGENTS/llms/SECURITY/README.en 与模型/工具目录 | 技术文档/DevOps 工程师 | 6h | R2-S8-T04 | §14、§2.2#6,#7、§2.11#2、§2.10#11,#12、§2.1#11 | pending |
| `R2-S14-T02` | S14 / P1 | 完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库 | 架构/技术文档工程师 | 6h | R2-S14-T01 | §14、§2.3#14、§2.5#5,#7、§2.6#10、§2.7#6,#7、§2.9#2,#3,#5、§2.10#8、§2.11#12、§2.2#13,#16 | pending |
| `R2-S14-T03` | S14 / P1 | 完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包 | 平台/质量工程师 | 8h | R2-S14-T02 | §14、§2.2#5,#8,#9,#12、§2.10#9、§2.1#14 | pending |
| `R2-S14-T04` | S14 / P1 | 实现 prose_gate、链接/纸库门禁并接入 CI 双工作流 | DevOps/质量工程师 | 6h | R2-S14-T03 | §14、§2.2#7,#14、§16 §14、§2.6#7 | pending |
| `R2-S15-T01` | S15 / P0 | 执行第二轮全链路联调与五场景适配验收 | 全链路测试工程师 | 6h | R2-S14-T04 | §15、§16、用户要求 5 | pending |
| `R2-S15-T02` | S15 / P0 | 统一基准环境性能校验、兼容性与构建打包启动验证 | 性能/发布工程师 | 8h | R2-S15-T01 | 用户要求 5、§16、§17、CI | pending |
| `R2-S15-T03` | S15 / P0 | 生成正式变更说明/全量测试报告并完成最终提交与洁净度核验 | 发布/质量负责人 | 6h | R2-S15-T02 | 用户要求 4–6、§16–§17 | pending |

## S0 仓库卫生与基线（S0）

### R2-S0-T01 恢复治理台账、修复断链与统一版本/提交守卫口径

- **优先级 / 工时 / 负责人**：P0 / 6h / 平台/后端工程师（Wave：Wave-01（S0））
- **依赖**：无（模块起点）
- **涉及文件**：`CHANGELOG.md`、`docs/optimization/TASKS.md`、`docs/optimization/ROUND2_TASKS.md`、`docs/optimization/round2_plan.json`、`docs/integration/financial-api-hithink.md`、`scripts/verify_commit_message.py`、`tests/test_verify_commit_message.py`、`tests/test_release_version.py`、`pyproject.toml`、`backend/__init__.py`、`backend/reports/service.py`、`scripts/mcp_server.py`、`frontend/package.json`、`frontend/package-lock.json`、`README.md`
- **动作**：从删除前提交恢复 CHANGELOG 与 TASKS（保留历史 ID），恢复 README 指向的同花顺接入指南；扩展任务 ID 正则兼容 R2-Sx-Tyy 并保留 S0-T05 旧契约；写入 38 个 Round2 任务标题与详细任务清单；以 backend/version.py APP_VERSION 为唯一版本源统一包元数据、报告与 MCP 版本标识，README 明示 v1.1.6 已发布基线与本轮未发布开发分支关系。
- **验收标准**：CHANGELOG/TASKS 存在且 test_changelog_format、test_verify_commit_message 真实文件用例全过；历史任务 ID 与 R2-* ID 均登记且 S0-T99 仍未登记；Markdown 相对链接零断链；APP_VERSION/pyproject/backend.__version__/报告/MCP/前端 package 版本口径一致；不创建不存在的 Release 下载链接。
- **验证命令**：`pytest tests/test_changelog_format.py tests/test_verify_commit_message.py tests/test_release_version.py -q` / `python scripts/verify_changelog.py` / `npm run build（frontend）`
- **安全验证**：提交守卫仅放宽明确登记的新任务命名空间，不放松 scope/type/三段正文/空行/未登记 ID 校验；恢复历史文件不含密钥或凭据（逐文件 diff 检查）；前端 package-lock 仅同步根版本不改依赖树。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S0-T02 修复基线门禁、重建复杂度基线并留存覆盖率与性能基准

- **优先级 / 工时 / 负责人**：P0 / 6h / 测试/DevOps 工程师（Wave：Wave-01（S0））
- **依赖**：R2-S0-T01
- **涉及文件**：`scripts/check_licenses.py`、`tests/test_check_licenses.py（若不存在则新增）`、`.gitignore`、`docs/optimization/complexity_baseline.json`、`docs/bench/round2_baseline_core.json`、`docs/bench/round2_baseline_startup.json`、`docs/reports/round2-s0-baseline.json`
- **动作**：许可证默认扫描范围对齐 requirements.lock.txt 声明依赖闭包（--all-installed 保留全环境审计），消除本机额外 qrcode 导致的假冲突；在当前未开发特性代码上 --init 重建复杂度棘轮；.gitignore 补 coverage/htmlcov 本地产物规则；在隔离 basetemp/TMP 环境跑全量 pytest+coverage、CI 门禁、bench_core 与 bench_startup 并落 JSON。
- **验收标准**：许可证扫描与复杂度门禁退出码 0；pytest 零失败零错误（基线删除文件问题已修）；全量 backend 覆盖率精确值（初始实测基准 83.12135665%）写入棘轮基线；Ruff、能力矩阵、健康检查、未来函数、前视审计、消融校验、五场景、UI 铁律、提交信息检查全绿；bench_core 各指标 P95<2000ms 且记录 report_compose 800ms 参考目标；bench_startup 记录冷启动与内存；后续每模块覆盖率不得低于基线。
- **验证命令**：`python scripts/check_licenses.py` / `python scripts/verify_complexity_budget.py` / `coverage run --source=backend -m pytest tests/ -q（隔离 TMP/basetemp）` / `python scripts/bench_core.py --rounds 15` / `python scripts/bench_startup.py --rounds 5`
- **安全验证**：许可证扫描不放宽 LICENSE 分类规则或给未知包加白名单，仅限定到声明依赖闭包；基线生成前核对 git diff 不含新增超预算函数；基准使用临时目录数据库与 hermetic settings，不读写生产数据或密钥。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

## S1 适当性与容量护栏（S1）

### R2-S1-T01 实现容量分/封顶纯函数、独立意愿题与金样

- **优先级 / 工时 / 负责人**：P0 / 6h / 量化/后端工程师（Wave：Wave-02（S1））
- **依赖**：R2-S0-T02
- **涉及文件**：`backend/quant/capacity.py`、`backend/tools/advisor.py`、`tests/test_capacity.py`
- **动作**：新增 backend/quant/capacity.py 纯函数：应急月数≤6×45 + 盈余率≤50%×35 + 投入比≤25%×20，<40 Limited/<70 Resilient/≥70 Strong 各带 guidance；收入/支出/计划投入计算盈余率与投入比，缺可选财务输入返回 unknown/未评估不封顶，零收入/负值/非有限数拒绝；adjust_for_capacity 实现 Limited 非保守→保守、Resilient 激进→平衡并给理由。保留旧 RISK_QUESTIONS 与 score_answers 兼容，另增 5 题 WILLINGNESS_QUESTIONS（q1–q4 + 非财务意愿题，总分 5–25）和容量输入说明。
- **验收标准**：容量公式常数集中注明 InvestRight 来源；≥12 金样覆盖 40/70 切点、6 月封顶、5 月 29 天换算、零支出、零收入拒绝、负值/NaN/inf 拒绝、缺参 unknown 不封顶、封顶前后对比、两条改写规则及不触发分支；旧 test_advisor.py 原断言不改全过。
- **验证命令**：`pytest tests/test_capacity.py tests/test_advisor.py -q` / `ruff check backend/quant/capacity.py backend/tools/advisor.py tests/test_capacity.py`
- **安全验证**：纯函数不联网、不落库、不接受任意表达式；输入做类型/有限性/非负校验防除零和极端值绕过；unknown 状态不能被误标为 High 容量。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S1-T02 实现 Beta 分带校准、risk_bands.json 与 R2–R5 模板

- **优先级 / 工时 / 负责人**：P0 / 6h / 量化/数据工程师（Wave：Wave-02（S1））
- **依赖**：R2-S1-T01
- **涉及文件**：`scripts/calibrate_bands.py`、`backend/quant/risk_bands.json`、`backend/quant/capacity.py`、`tests/test_risk_bands.py`
- **动作**：编写可复现校准脚本：numpy default_rng(42) 抽 Beta(2.5,2.5) n=20000 份参考人群并映射 5 道意愿题作答得分，按 33%/67% 分位生成保守/平衡/激进三意愿带切点，输出 methodology/n_samples/seed/target_split/cutoffs/旧切点分布对比；同时落旧切点与新切点分布表与 R2–R5 模板（标的池范围、单票上限、股/债/现金区间、允许优化器集合）。加载函数只读已校验 JSON（不在导入时重跑校准）。
- **验收标准**：同 seed 同参数重复运行输出 JSON 内容字节一致（--check 模式通过）；JSON 必含 methodology/n_samples=20000/seed=42/target_split=[0.33,0.67]；新切点驱动 calibrated_willingness_band，分布对比显示旧规则集中问题；R1–R5/R2–R5 模板字段完整且优化器集合在 S3 合法集合内；旧 map_score_to_level 单测原样通过。
- **验证命令**：`python scripts/calibrate_bands.py --check` / `pytest tests/test_risk_bands.py tests/test_portfolio_compliance.py -q`
- **安全验证**：参考人群是合成 Beta 校准工具而非真实投资者分布（JSON/README 明示）；禁止从用户答案反推存储敏感财务数据；校准脚本拒绝负样本数/越界分位。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S1-T03 接入投顾护栏 API、边填边算前端与 S1 模块门禁

- **优先级 / 工时 / 负责人**：P0 / 8h / 全栈工程师（Wave：Wave-02（S1））
- **依赖**：R2-S1-T02
- **涉及文件**：`backend/api/advisor.py`、`backend/tools/advisor.py`、`config.yaml.example`、`frontend/src/views/AdvisorView.vue`、`tests/test_advisor_capacity_api.py`、`README.md`、`docs/reports/round2-s1-tests.json`
- **动作**：扩展 /api/advisor/assess 可选 capacity 字段与 willingness_answers，同时保留旧请求 score=21/level=R4 兼容字段；返回 willingness_band、capacity_score/band/guidance、guardrail_applied/reason、recommended_level、template 与未评估说明。投顾页接入独立意愿题与应急/收入/支出/计划投入输入，input 事件防抖触发无状态 assess（序列号防乱序），展示档位/容量档/是否改写/理由/模板；显式保存按钮才写既有持久化路径，未保存断言 DB 不变。补 README 分带表、Beta 非真实分布声明与 RESULTS 式已执行记录。
- **验收标准**：前端 input 触发重算且未保存不落库（DB 行数/哈希前后一致）；投顾页四项护栏信息可见且 XSS 输入按文本渲染；旧 API 用例全过；模块新增代码覆盖率≥基线且整体覆盖率≥83.12135665%；S1 全量 pytest 通过率 100% 并留存命令/耗时/用例数/覆盖率 JSON。
- **验证命令**：`pytest tests/test_capacity.py tests/test_risk_bands.py tests/test_advisor_capacity_api.py tests/test_api_advisor.py tests/test_advisor.py -q` / `全量 coverage pytest` / `npm run build` / `python scripts/verify_ui_iron_law.py`
- **安全验证**：API 对收入/支出/投入做范围与有限数校验防 NaN/inf/超大数；Pydantic extra forbid 仅用于新模型不破坏旧请求；Vue 用插值不用 v-html 防 XSS；预览接口只读。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

## S2 时序评测升级（S2）

### R2-S2-T01 实现 PurgedKFold/PurgedGroupKFold/WalkForwardSplit 与 embargo

- **优先级 / 工时 / 负责人**：P0 / 8h / 量化算法工程师（Wave：Wave-03（S2））
- **依赖**：R2-S1-T03
- **涉及文件**：`backend/quant/purged.py`、`tests/test_purged.py`
- **动作**：实现 sklearn 协议 .split(X, y=None, groups=None) 与 get_n_splits；支持标签起止时间/标签窗口，purge 剔除与测试标签区间重叠的训练样本，embargo 仅剔除测试区间之后缓冲（绝不删测试前样本、绝不越界）；apply_embargo(times, test_times, units='auto') 支持 time/rows/fraction 及数值字符串/比例自动推断；支持 t1/evaluation_times 元数据参数和整数索引位置稳定返回。
- **验收标准**：test_purged.py ≥10 金样（目标≥16）覆盖重叠标签剔除、embargo 后缓冲不越界、不前向误删、time/rows/fraction 单位、多标的组不交叉泄漏、滚动窗训练只在测试前、train/test 索引无交集且为原始行位置、非法参数报错；sklearn.clone/get_params 兼容。
- **验证命令**：`pytest tests/test_purged.py -q` / `ruff check backend/quant/purged.py tests/test_purged.py`
- **安全验证**：禁止未来数据进入训练索引（截断检验断言 max(train_end) < min(test_start) 对时序前向切分成立）；纯本地计算不执行外部代码。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S2-T02 实现 PSR/DSR 解析公式与 CPCV 路径重建

- **优先级 / 工时 / 负责人**：P0 / 6h / 量化算法工程师（Wave：Wave-03（S2））
- **依赖**：R2-S2-T01
- **涉及文件**：`backend/quant/sharpe_stats.py`、`backend/quant/cpcv.py`、`tests/test_sharpe_stats.py`、`tests/test_cpcv.py`
- **动作**：按 Bailey & López de Prado 实现 probabilistic_sharpe(sr, n, skew, kurt, ...) 与 deflated_sharpe(sr, n, n_trials, skew, kurt, ...)，在 docstring 注明非年化/年化口径换算、峰度非超额定义、相关试验方差假设与文献出处；实现 cpcv.py N 组 K 测试折组合、Purged 切分与确定性路径分配，将每路径各组 OOS 段按时间拼接去重覆盖全样本，输出路径 OOS 收益、Sharpe 分布均值/中位数/标准差/5% 分位。
- **验收标准**：test_sharpe_stats.py 用解析公式独立复算/特殊值（n_trials=1 等价基准0、sr 越大概率越高、kurt 增大 PSR 下降、概率∈[0,1]）对拍；CPCV 测试验证组合数 C(N,K)、重建路径数 K/N*C(N,K)=C(N-1,K-1)、每路径每时间组恰好一次且时间有序、所有 (组合,组) 段恰用一次、p5 分位正确。
- **验证命令**：`pytest tests/test_sharpe_stats.py tests/test_cpcv.py -q`
- **安全验证**：对 n<2、n_trials<1、方差非正/非有限输入显式校验或定义安全边界返回并测试，不产生 NaN 静默传播；不使用随机种子漂移。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S2-T03 接入 walk-forward purge/embargo/DSR 与 meta.json executed 协议

- **优先级 / 工时 / 负责人**：P0 / 6h / 量化/评测工程师（Wave：Wave-03（S2））
- **依赖**：R2-S2-T02
- **涉及文件**：`backend/quant/walkforward.py`、`backend/quant/backtest.py`、`eval/run_ablation.py`、`eval/results/meta.json`、`scripts/validate_eval_results.py`、`tests/test_walkforward_purged.py`、`tests/test_eval_results_protocol.py`
- **动作**：walkforward 保留 2 年训练/6 月样本外/4 折，新增默认 purge=标签窗口（常量 LABEL_WINDOW，单位交易日）与 embargo=5 bars，训练段按标签重叠剔除并在测试前留 embargo 间隔，OOS 仍用最佳参数回测；FoldResult 向后兼容扩展 psr/dsr 字段，walk_forward 顶层输出 psr/dsr/n_trials（真实参数网格试验数，绝不写假 1）/purge_bars/embargo_bars/executed/reason。meta.json 增加 executed/reason/n_trials/embargo_bars（mock 管线明确‘已执行的确定性模拟，非 LLM 模型效果’，LLM 指标另标 executed=false），校验脚本与 run_ablation 同步生成。
- **验收标准**：qrun/回测评估与 walk_forward 输出含 DSR、PSR 与真实 n_trials；默认 purge=标签窗口、embargo=5 生效且首尾折无越界；meta.json 通过防混淆校验且每条/每配置离线结果 executed=true 并附 reason，未调模型的指标显式 executed=false；原 walkforward 既有断言全部通过。
- **验证命令**：`pytest tests/test_walkforward.py tests/test_walkforward_purged.py tests/test_eval_report.py tests/test_eval_results_protocol.py -q` / `python scripts/validate_eval_results.py eval/results`
- **安全验证**：严格执行真实 n_trials 统计与 executed 标签防自欺；不得把 mock 数据结果描述为真实投资表现；meta.json 手写更新必须有生成代码同源支持。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S2-T04 落地公开时序金样、S2 文档/SKILL 初稿与模块门禁

- **优先级 / 工时 / 负责人**：P0 / 6h / 量化/测试工程师（Wave：Wave-03（S2））
- **依赖**：R2-S2-T03
- **涉及文件**：`scripts/fetch_public_timeseries.py`、`tests/fixtures/public_index_10y.csv`、`tests/fixtures/public_index_10y.metadata.json`、`scripts/run_public_ts_golden.py`、`eval/results/public_ts_golden.json`、`docs/common-mistakes.md`、`docs/choosing-a-splitter.md`、`skills/ohecofin/SKILL.md`、`tests/test_public_timeseries.py`、`docs/reports/round2-s2-tests.json`
- **动作**：用 httpx trust_env=False 直连东方财富公开接口拉取沪深300近10年日频行情（离线执行不联网，落 CSV+来源 URL/抓取时间/行数/SHA256 元数据），脚本运行 walk-forward PSR/DSR/bootstrap CI 写 eval/results/public_ts_golden.json（executed=true）。写 common-mistakes 8 条指定错误、choosing-a-splitter 决策树、SKILL 中何时用 purged CV 与 evaluation_times 构造方法；跑 S2 模块覆盖率/全量回归并留存记录。
- **验收标准**：公开金样 CSV 与 SHA256/行数/日期跨度≥9.5年校验通过，金样结果 JSON 含 executed=true、reason、PSR、DSR、CI、n_trials、embargo_bars 且重跑数值一致；common-mistakes 恰好覆盖指定 8 条；SKILL 含 evaluation_times 与 splitter 选择；S2 全量 pytest 100% 通过、覆盖率≥基线。
- **验证命令**：`python scripts/run_public_ts_golden.py --offline` / `pytest tests/test_purged.py tests/test_sharpe_stats.py tests/test_cpcv.py tests/test_public_timeseries.py -q` / `全量 coverage pytest` / `python scripts/scan_future_functions.py`
- **安全验证**：抓取脚本仅离线/显式运行并限制响应大小、禁用环境代理防 SSRF 环境干扰、校验 Content-Type/JSON 结构；文档与金样注明数据版权/来源与教学用途，不构成投资建议。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

## S3 组合优化器族（S3）

### R2-S3-T01 实现优化器族、风险模型选项、6 类风险口径与组合诊断

- **优先级 / 工时 / 负责人**：P0 / 8h / 量化算法工程师（Wave：Wave-04（S3））
- **依赖**：R2-S2-T04
- **涉及文件**：`backend/quant/portfolio.py`、`backend/quant/optimizer_modes.py`、`tests/test_optimizer_modes.py`
- **动作**：保持既有 optimize 默认行为不变并扩展 mode：max_sharpe/min_volatility/hrp(pypfopt.hierarchical_portfolio.HRPOpt，1.5.6 实机类名，兼容别名 HRPOptimizer=HRPOpt)/herc（按 Riskfolio HERC 思路的分层聚类+等风险贡献，B级本地形态不引重型依赖）/cvar(pypfopt EfficientCVaR)/bl(BlackLittermanModel，P/Q/Ω)/min_turnover（cp.sum_abs(w-w_prev)<=max_turnover）/max_assets（按流动性/评分选前N子集后用 pypfopt EF 求解+DiscreteAllocation 整手离散）。支持 objective 交易成本/L2 正则、risk_model 选项（ledoit_wolf/sample/shrunk/exponential 等 pypfopt 实有方法）、按 ticker 代码映射约束、6 种可执行教学风险口径枚举、风险贡献百分比、滚动12个月权重漂移矩阵。所有均值方差/CVaR/CDaR 约束调用均走 pypfopt，禁手写协方差与手写均值方差优化。
- **验收标准**：每个 mode ≥3 金样（共≥24 金样，参数化覆盖非法输入与退化边界另计）；约束前后 max_turnover 满足、权重非负和≈1（离散模式给 shares 与 cash_weight 并说明整手尾差）、single_cap/equity_cap 不回归、max_assets 生效、BL 观点方向改变配置、风险贡献和≈100%、滚动12月漂移矩阵维度正确；pypfopt 各接口签名在实机版本 1.5.6 核验通过。
- **验证命令**：`pytest tests/test_optimizer_modes.py tests/test_portfolio_compliance.py -q` / `python scripts/verify_complexity_budget.py`
- **安全验证**：价格矩阵仍过 _assert_prices；mode/risk_model 白名单校验拒绝任意类名反射；w_prev 权重长度/非负/和校验防 NaN 注入优化器；禁止引入未声明重型依赖。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S3-T02 实现优化器选择树、辩论观点转 BL 与报告诊断块

- **优先级 / 工时 / 负责人**：P0 / 6h / 量化/后端工程师（Wave：Wave-04（S3））
- **依赖**：R2-S3-T01
- **涉及文件**：`backend/quant/optimizer_modes.py`、`backend/tools/advisor.py`、`backend/api/advisor.py`、`backend/reports/portfolio_blocks.py`、`tests/test_optimizer_selection.py`
- **动作**：实现选择树 R等级×标的数×相关性条件（高/中/低）→推荐 mode+一句为什么+备选；views_from_debate 将多空共识方向与置信度转 P/Q/Ω 与标的观点并标‘观点来自课堂辩论’；扩展 /api/advisor/portfolio 可选 mode/risk_model/max_turnover/w_prev/max_assets/portfolio_value/debate_consensus，返回选择树、换手前后对比、风险贡献、滚动漂移、离散持仓、BL 免责声明；报告辅助构造权重饼图、换手对比表与权重漂移热力图数据（接 S8 图表/导出）。
- **验收标准**：选择树各分支金样覆盖并附非空理由；辩论多/空信号变化正确改变 Q 和观点方向且置信度驱动 Ω；API 传新参数返回完整诊断字段且旧默认调用响应键/合规状态不变；报告数据包含换手率前后数值、漂移矩阵与饼图占比。
- **验证命令**：`pytest tests/test_optimizer_selection.py tests/test_api_advisor.py tests/test_advisor.py -q`
- **安全验证**：辩论文本不直接作为代码执行，先经数值化信号映射并做置信度 [0,1] 截断；报告标签显式注明‘观点来自课堂辩论，非真实投研观点’，实盘开关不变。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S3-T03 投顾页优化器选择树与漂移/风险贡献可视化及 S3 门禁

- **优先级 / 工时 / 负责人**：P0 / 8h / 前端/全栈工程师（Wave：Wave-04（S3））
- **依赖**：R2-S3-T02
- **涉及文件**：`frontend/src/views/AdvisorView.vue`、`frontend/src/components/OptimizerDiagnostics.vue（沿用 components 目录）`、`tests/test_s3_frontend_contract.py`、`docs/reports/round2-s3-tests.json`
- **动作**：新增 OptimizerDiagnostics.vue 组件并在投顾页接入：mode/风险模型选择、选择树可视化（推荐路径+理由）、权重饼图/条形图（沿用既有 ECharts 懒加载与 ChartRenderer 模式）、风险贡献百分比视图、滚动权重漂移热力图与换手对比徽标；保持图标按钮可访问名称、高对比 WCAG AA、低端模式精简点数/关动画。补契约测试、跑 S3 模块测试/覆盖率/全量回归与前端 bundle 预算并记录。
- **验收标准**：前端构建通过、首屏 JS+CSS gzip<300KB（实测留档）、UI 铁律门禁过；组件包含所有图表空态/加载态/错误态；每 mode≥3 金样与 S3 新增测试全过；整体覆盖率≥基线且新增模块覆盖率达标，S3 全量 pytest 100% 通过后进入 S4。
- **验证命令**：`npm run build（frontend）` / `python scripts/verify_ui_iron_law.py` / `pytest tests/test_optimizer_modes.py tests/test_optimizer_selection.py tests/test_s3_frontend_contract.py -q` / `全量 coverage pytest`
- **安全验证**：图表标签与 tooltip 纯文本转义防 XSS；不为图表新增加 npm 依赖；大矩阵限制最大渲染单元防止低端设备卡死。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

## S4 证据账本与检索（S4）

### R2-S4-T01 实现 extraction_items 状态机、降级链与 confirmed 报告门禁

- **优先级 / 工时 / 负责人**：P0 / 8h / 后端/数据工程师（Wave：Wave-05（S4））
- **依赖**：R2-S3-T03
- **涉及文件**：`backend/db.py`、`backend/extraction/items.py`、`backend/extraction/extract.py`、`backend/api/extraction.py`、`backend/reports/service.py`、`backend/extraction/store.py`、`frontend/src/composables/useExtraction.ts`、`frontend/src/views/ExtractionView.vue`、`tests/test_extraction_state.py`、`tests/test_extraction.py`
- **动作**：新增 extraction_items(id, doc_id, page, quote, value, value_num, status, source_method, confidence, confirmed_by, confirmed_at) 及必要审计列/索引和幂等迁移；状态枚举 pending|confirmed|rejected、来源 llm_json|text_layer|ocr|manual，明确合法迁移表（非法迁移拒绝并记原因）。实现文本层正则/表格解析优先、LLM JSON 补充、OCR 可注入可选兜底（默认关闭、low_end/Android 关闭，不引 OCR 新依赖）。API 支持逐项确认/驳回/字段级修改重提与来源徽标展示。报告 extraction 块与组块只认 confirmed（核验 item_id 或同 quote/value 已确认记录）；旧 API /approve 作为用户显式确认动作合法执行 pending→confirmed 后再产出块，存量 approved 迁移为 confirmed 保留历史，已 rejected 不可直接收录；G2_EVIDENCE 代码语义与数字/文本职责不变。
- **验收标准**：test_extraction_state.py 覆盖合法/非法状态迁移、confirmed_by/at 记录、未确认项不进报告（手工构造块无 confirmed 也拒绝）、confirmed 进报告且 G1–G5 审计通过、文本层优先于 LLM、OCR 默认不调用与注入兜底调用、字段级确认、前端徽标/来源文本；test_extraction.py 下游导出断言保留并通过（仅按新前置条件显式确认 fixture）。
- **验证命令**：`pytest tests/test_extraction.py tests/test_extraction_state.py tests/test_reports.py tests/test_audit_service.py -q` / `npm run build`
- **安全验证**：所有 SQL 参数化；confirmed_by 白名单长度与字符校验防日志伪造；quote 逐字回原文定位校验不放宽；禁止未确认文本借 extraction 块绕过证据来源；报告导出文件名防路径穿越沿用既有逻辑。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S4-T02 实现检索三模式、权威档案优先与 20 题检索自评

- **优先级 / 工时 / 负责人**：P0 / 6h / 后端/检索工程师（Wave：Wave-05（S4））
- **依赖**：R2-S4-T01
- **涉及文件**：`backend/config.py`、`config.yaml.example`、`backend/memory/retrieval.py`、`scripts/retrieval_eval.py`、`eval/results/retrieval_eval.json`、`tests/test_retrieval_modes.py`
- **动作**：MemoryConfig 增 retrieval_mode（默认 lexical_rag，接受 lexical 别名归一）与 retrieval_top_k（默认4）；实现 none/full_history/lexical_rag 三种检索上下文构造：用户档案/风险档位作为‘权威事实’先附并打标，历史对话只作辅助，lexical 用中文二元组+英文词项重叠排序取 top-k，none 不注入历史决策记忆但工具调用完全不受影响。retrieval_eval.py 在 20 条固定问题金样上离线比较三模式：检索命中/引用命中率、token 估算用量、规则答案一致性标 executed=true，真实模型答案一致性标 implemented, NOT executed — needs your API key 且 executed=false，落 JSON。
- **验收标准**：三种模式输出形状稳定（mode/authoritative/retrieved/history_items/token_estimate）；top-4 上限生效；权威事实永远排最前且带权威标签；none 下 ReAct 工具仍可调用；retrieval_eval 恰好20题、离线指标 executed=true、模型相关项 executed=false+reason。
- **验证命令**：`python scripts/retrieval_eval.py --offline` / `pytest tests/test_retrieval_modes.py tests/test_memory.py -q`
- **安全验证**：检索内容来自本地库只读查询（参数化 LIMIT）；用户历史中的提示注入文本标 untrusted/history 不当作系统指令；设置非法模式/越界 top_k 拒绝。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S4-T03 实现流式 sources 事件、前端来源折叠块与 S4 门禁

- **优先级 / 工时 / 负责人**：P0 / 6h / 全栈工程师（Wave：Wave-05（S4））
- **依赖**：R2-S4-T02
- **涉及文件**：`backend/api/agent.py`、`backend/engine/events.py`、`backend/engine/react.py`、`frontend/src/sse.ts`、`frontend/src/composables/useChatState.ts`、`frontend/src/views/ChatView.vue`、`tests/test_sse_sources.py`、`docs/reports/round2-s4-tests.json`
- **动作**：核查 /api/chat SSE 生成路径，在每条回答 done 事件前发一次 type='sources' 事件（含 evidence_ids 与可展示标签/引用编号列表，与本轮实际证据账本一致），阻断/异常路径也在 done/error 终止前给出已产生证据列表或明确空列表；前端 sse.ts 与聊天状态支持 sources 事件，在回答下方渲染可折叠‘来源（本次用到的证据清单）’，与已有 [n] 可点击核验并存。补 SSE e2e、三种检索模式集成测试、模块全量覆盖率和全量回归记录。
- **验收标准**：每条完成回答事件序列中 sources 在 done 前且恰一次、evidence_ids 与本轮证据一致；前端构建通过、UI 铁律过；S4 测试全过且 G2_EVIDENCE 语义未变、MCP 仍只读 10 工具；全量 pytest 100% 通过、总覆盖率≥基线。
- **验证命令**：`pytest tests/test_sse_sources.py tests/test_extraction_state.py tests/test_retrieval_modes.py -q` / `全量 coverage pytest` / `npm run build` / `python scripts/verify_ui_iron_law.py`
- **安全验证**：SSE JSON 序列化由框架处理防事件流注入（event/data 中换行编码）；证据 id 仅来自已登记证据集合不接受客户端伪造；折叠块内容插值渲染。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

## S5 智能体工程（S5）

### R2-S5-T01 实现 trace_id 贯穿、ACP 消息信封与运行记录聚合

- **优先级 / 工时 / 负责人**：P0 / 8h / 后端/智能体工程师（Wave：Wave-06（S5））
- **依赖**：R2-S4-T03
- **涉及文件**：`backend/db.py`、`backend/trace.py`、`backend/api/agent.py`、`backend/engine/react.py`、`backend/engine/runs.py`、`backend/audit/models.py`、`backend/reports/service.py`、`frontend/src/components/RunsPanel.vue`、`tests/test_trace.py`
- **动作**：一次 /api/chat 请求生成 trace_id（uuid4 hex；允许合法 X-Trace-ID 透传格式校验）并放 ContextVar，贯穿 agent_runs.trace_id（幂等加列迁移）、tool_calls/audit 记录、report spec/audit metadata；新增 agent_messages 表存 ACP 风格信封 {trace_id, from, to, type[request|result], payload_ref, hash}（另 id/created_at），工具请求/结果与子代理消息落信封，hash=sha256(canonical envelope core)。前端 RunsPanel 按 trace_id 聚合运行记录并支持导出单 trace JSON（合规审查场景）。
- **验收标准**：test_trace.py 验证一次请求产生的所有 agent_messages、agent_runs、工具调用关联记录、报告与审计 trace_id 完全一致；不同请求 trace 不同；并发异步任务 ContextVar 不串号；非法 trace header 拒绝或重新生成有规则；信封 hash 可独立复算且不含密钥原文；前端构建通过。
- **验证命令**：`pytest tests/test_trace.py tests/test_api_agent_errors.py tests/test_audit_store.py -q` / `npm run build`
- **安全验证**：trace_id 正则限制 ^[A-Za-z0-9_-]{8,64}$ 防日志注入；payload_ref 只存内部引用/哈希摘要，敏感参数先脱敏再落信封；聚合导出接口只读且限制返回条数。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S5-T02 实现四维规则基线→AI 复核与多空共识转观点

- **优先级 / 工时 / 负责人**：P0 / 8h / 智能体/量化工程师（Wave：Wave-06（S5））
- **依赖**：R2-S5-T01
- **涉及文件**：`backend/engine/rule_baseline.py`、`backend/engine/debate.py`、`backend/engine/committee.py`、`backend/api/advisor.py`、`tests/test_rule_baseline.py`
- **动作**：实现确定性四维基线（基本面/技术/行业/事件）输入结构化指标与证据 id，输出每维分数/信号/依据/证据追溯与综合基线评分；投研链先产规则基线再进入 AI 复核：无密钥时完整返回基线并标 ai_review.executed=false+reason，有 Mock/真实网关时 AI 仅复核补充且不覆盖工具证据数字。实现基本面/技术/行业/事件四 Agent 信号协调共识输出，并把多空辩论共识转成 S3 BL 观点结构供组合接口调用。
- **验收标准**：无密钥完全离线出四维基线+共识（结果确定可复现）；每维分数可追溯到具体输入指标与证据 id；有 Mock LLM 时调用顺序为基线先行且 prompt 含基线摘要，AI 失败降级保留基线并标原因；基线信号可生成合法 BL P/Q/Ω；旧辩论测试全过。
- **验证命令**：`pytest tests/test_rule_baseline.py tests/test_debate.py tests/test_committee.py tests/test_api_advisor.py -q`
- **安全验证**：规则基线只读工具/快照输入不联网；LLM 复核输出视为不可信文本，不直接触发下单或改权重；无密钥路径不发起外部网络请求。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S5-T03 实现三层记忆来源标签、可脚本化 hooks 与权限对齐

- **优先级 / 工时 / 负责人**：P0 / 6h / 后端/智能体工程师（Wave：Wave-06（S5））
- **依赖**：R2-S5-T02
- **涉及文件**：`backend/engine/context.py`、`backend/engine/compactor.py`、`backend/engine/memory_layers.py`、`backend/engine/hooks.py`、`backend/engine/react.py`、`tests/test_memory_layers.py`、`tests/test_hooks.py`
- **动作**：最小落地三层记忆：不可变 session 历史（只追加不改写）、active 活跃上下文（按预算裁剪且带来源标签）、跨会话 memory 决策记忆（只读注入）及 tool 工具来源标签，所有注入块标 session/memory/tool 来源；实现 on_tool_before/on_tool_after/on_run_end 三钩子 Python callable 注册表（无 DSL），支持注册/注销/清理与执行审计，钩子异常隔离记录不中断主流程也不绕过授权与证据闸；对齐既有副作用分层审批与凭据加密并加验证测试。
- **验收标准**：压缩前后不可变 session 原文哈希不变；active 裁剪符合预算；跨会话 memory 注入对象不可被引擎写回；上下文块均带 session/memory/tool 标签；三钩子按正确时机执行并收到只读上下文字典，钩子抛错被隔离且工具权限拒绝与 G2 证据阻断仍生效。
- **验证命令**：`pytest tests/test_memory_layers.py tests/test_hooks.py tests/test_memory.py tests/test_compactor.py -q`
- **安全验证**：钩子函数只从代码注册表解析（禁止 YAML/配置指定任意 import 路径执行）；传给钩子的 payload 深拷贝/只读映射防篡改工具参数；凭据不在钩子上下文中传递。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S5-T04 实现 30 金样技能演化、diff 审阅与版本回滚闭环

- **优先级 / 工时 / 负责人**：P0 / 6h / 智能体/评测工程师（Wave：Wave-06（S5））
- **依赖**：R2-S5-T03
- **涉及文件**：`skills/ohecofin/prompts/v1.md`、`skills/ohecofin/prompts/v2_candidate.md`、`skills/ohecofin/prompts/active.json`、`skills/ohecofin/eval_cases.json`、`scripts/eval_skills.py`、`scripts/manage_skill.py`、`tests/test_skill_evolution.py`
- **动作**：提示词文件带 YAML frontmatter version/status；构造 30 条离线可判定的投顾/量化/证据安全金样，eval_skills.py 在验证集比较 baseline 与 candidate 的准确率/引用覆盖率/估算 token 成本并输出 JSON+Markdown 对照表（离线规则评测 executed=true），同时输出 unified diff；manage_skill.py 默认只生成审阅包，激活候选必须显式 --approve --reviewer 且 diff_sha256 与已审阅文件一致，保存历史版本索引支持 --rollback VERSION，全程不自动合并。
- **验收标准**：eval_skills.py 两次运行数值结果一致、样本数恰 30、含准确率/引用覆盖/成本三列；未审阅直接激活退出码非 0；diff 被改动后审阅哈希不匹配拒绝合并；批准合并后 active.json 指向新版本且旧版本保留；rollback 恢复指定旧版本且内容 SHA 与历史一致。
- **验证命令**：`python scripts/eval_skills.py --offline` / `pytest tests/test_skill_evolution.py -q`
- **安全验证**：审阅门禁基于真实 SHA256 而非客户端布尔值；reviewer 非空且审计落盘；提示词文件路径限制在 skills/ohecofin/prompts 内防目录穿越；候选提示词不能覆盖系统安全红线（安全条款不可删检查）。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S5-T05 完成 S5 协作链集成测试与模块门禁

- **优先级 / 工时 / 负责人**：P0 / 5h / 测试/全栈工程师（Wave：Wave-06（S5））
- **依赖**：R2-S5-T04
- **涉及文件**：`tests/test_s5_collaboration.py`、`tests/test_frontend.py（初版运行聚合契约）`、`docs/reports/round2-s5-tests.json`
- **动作**：编写端到端协作链测试（Mock LLM/无密钥双路径）：规则基线→AI 复核→BL 观点，消息信封/trace 串联工具与报告，hooks 记录审计扩展，技能评估/审阅/回滚串行；跑 S5 模块覆盖率、全量 pytest 回归、Ruff、复杂度、未来函数扫描与前端构建，留存完整 JSON 记录。
- **验收标准**：协作链测试覆盖正常、无密钥降级、AI 异常降级、越权钩子不能绕过权限四条路径；S5 全量 pytest 100% 通过、覆盖率不低于基线；trace 测试与技能可复现门禁通过。
- **验证命令**：`全量 coverage pytest` / `ruff check backend scripts eval tests desktop` / `python scripts/verify_complexity_budget.py` / `npm run build`
- **安全验证**：确认 trace/信封/钩子日志经 logmask 脱敏扫描不含 API Key 字样或密钥值；实盘默认关闭断言。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

## S6 量化研究工作流（S6）

### R2-S6-T01 实现三组 158 条 Alpha158 风格因子与安全表达式引擎

- **优先级 / 工时 / 负责人**：P0 / 8h / 量化/数据工程师（Wave：Wave-07（S6））
- **依赖**：R2-S5-T05
- **涉及文件**：`backend/quant/alpha158.py`、`backend/quant/factors.py`、`tests/test_factors.py`
- **动作**：核查现有 factors.py/factor_layers.py 后新增 alpha158.py：纯 pandas 构建 158 条表达式分为滚动统计/时序/量价三组，每条含 name/expr/window/group 并注明‘参考 qlib Alpha158 表达式风格，非复现其数据集’；用 AST 白名单解释器（禁 eval/exec）支持 Ref/Mean/Std/Var/Sum/Max/Min/Delta/Roc/Corr/Cov/Slope/Rsquare/Resi/Abs/Log/Power/If 等因果算子，FactorEngine.compute(df, names=None) 返回因子 DataFrame 与元数据；接入现有因子接口兼容层。
- **验收标准**：因子总数精确 158、name 唯一、三组非空且字段齐全；5 个手算因子（Ref、Mean、STD、Delta/Roc、Corr 或 KBAR）逐值对拍误差<1e-10；窗口 warmup NaN 位置正确、无未来函数（截断后历史因子值逐列不变）；恶意表达式（__import__/属性访问/函数未白名单）拒绝；在现有 kline 列结构上计算无异常。
- **验证命令**：`pytest tests/test_factors.py -q` / `python scripts/scan_future_functions.py` / `ruff check backend/quant/alpha158.py tests/test_factors.py`
- **安全验证**：AST 节点/标识符/函数名严格白名单且禁止 dunder 属性与任意内置调用，杜绝配置型表达式代码执行；复杂度上限防超长窗口内存放大（window≤500）。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S6-T02 实现 IC 衰减、方差降权、多策略并排与三级风控

- **优先级 / 工时 / 负责人**：P0 / 8h / 量化工程师（Wave：Wave-07（S6））
- **依赖**：R2-S6-T01
- **涉及文件**：`backend/quant/research_metrics.py`、`backend/quant/strategies.py`、`backend/quant/backtest.py`、`backend/quant/fixtures.py`、`tests/test_ic_and_risk.py`
- **动作**：在 research_metrics.py 实现 ic_decay(signal, returns, horizons=range(1,11))（保留 factors.py 既有双 dict 参数 ic_decay 不动以兼容旧测试，文档说明现场已有 1/5/10/20/60 离散衰减，本轮补连续 T+1..T+10+半衰期）：支持面板/单序列，用交易日序列 shift 计算未来收益与 Rank IC（Spearman），输出每期 IC、曲线点与半衰期（线性插值首次降至 |IC_1| 一半，口径写常量）；实现 variance_downweight(predictions, base_weights=None) 按多模型预测截面方差 1/(1+λ·归一方差) 降权并归一；多策略并排支持双均线/动量/因子评分（LightGBM 可选注入，不引依赖）在同一区间输出对比指标表；核对回测 T+1 开盘价成交口径并补显式断言/修正说明；实现事前（集中度/换手）/事中（回撤熔断演示）/事后（复盘）三级风控表与结算日历 T+N 日期映射。
- **验收标准**：合成衰减信号上 IC 曲线单调/近单调下降且半衰期在理论值容差内；高方差标的权重低于低方差标的且权重和≈1；三策略同数据输出可比指标；T+1 成交测试证明信号日 t 不在 t 收盘价成交而在下一交易日开盘价成交（如原引擎口径不同则新增显式 execution_price='t1_open' 模式并保留默认兼容）；三级风控阈值触发/未触发用例全过。
- **验证命令**：`pytest tests/test_ic_and_risk.py tests/test_backtest.py tests/test_strategies.py -q` / `python scripts/audit_strategies.py`
- **安全验证**：未来收益只用于事后评估绝不回写信号；回撤熔断为演示状态标志不触发真实下单；因子/策略参数有界校验。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S6-T03 实现数据健康检查与 qrun workflow YAML 三阶段工作流

- **优先级 / 工时 / 负责人**：P0 / 8h / 量化/平台工程师（Wave：Wave-07（S6））
- **依赖**：R2-S6-T02
- **涉及文件**：`backend/quant/data_health.py`、`scripts/check_data_health.py`、`workflow.yaml`、`workflow.tickers.yaml`、`backend/quant/workflow.py`、`scripts/qrun.py`、`tests/test_data_health.py`、`tests/test_qrun.py`
- **动作**：实现数据健康模块+CLI check_data_health.py：缺失数/比例、价格跳变阈值、成交量跳变、停牌段（连续零量或价格不变）、重复日期，阈值 CLI/配置可调，每标的与总体输出红黄绿与问题明细，已知坏数据总体红且退出码非零。实现 workflow.yaml（引用独立 workflow.tickers.yaml，支持 qrun 加载合并）+ backend/quant/workflow.py + scripts/qrun.py：yaml.safe_load+Pydantic 严格 schema，白名单策略（dual_ma/momentum/factor_score/buy_hold），按 dataset→strategy(train)→backtest(trade)→evaluation(test) 跑完；输出根目录分 train/（参数选择与训练报告）、trade/（信号、净值、成交）、test/（指标、evaluation.json 含 PSR/DSR/n_trials/embargo_bars/CI），并输出 qlib 风格指标汇总表（risk/mean/std/annualized_return/excess_return）与顶层 JSON 含 DSR。
- **验收标准**：workflow YAML 一份配置跑通且 train/trade/test 三目录及约定产物全部存在；输出 JSON 含 dsr 且 n_trials 与 train 阶段真实参数组合数一致；配置中 tickers_file 合并正确；路径穿越 ../、未知策略、yaml 标签对象、非法窗口被拒绝；5 万行内性能实测留档。
- **验证命令**：`python scripts/qrun.py --config workflow.yaml --output <临时目录>` / `pytest tests/test_data_health.py tests/test_qrun.py -q`
- **安全验证**：禁止 yaml.load 与动态 import 策略名；输入数据文件路径限制在项目/显式数据根目录内并校验后缀 .csv/.parquet/.json，输出目录防覆盖非本工具创建的非空目录（--force 显式）。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S6-T04 补齐 IC 曲线图、场景化降载与 S6 模块门禁

- **优先级 / 工时 / 负责人**：P0 / 5h / 全栈/量化工程师（Wave：Wave-07（S6））
- **依赖**：R2-S6-T03
- **涉及文件**：`backend/scenarios.py`、`backend/quant/research_metrics.py`、`backend/reports/portfolio_blocks.py`、`frontend/src/components/QuantResearchPanel.vue`、`tests/test_s6_scenarios.py`、`docs/reports/round2-s6-tests.json`
- **动作**：将 IC 衰减曲线图规格（ECharts spec+静态渲染数据）与三级风控表接入量化输出/报告；场景配置落地 low_end（OCR 关、回测折数在默认上限基础上降 2 即 max_folds=2、图表轻量关动画/降采样）与 research（CPCV/DSR/IC 衰减/换手约束元数据开启）；Q/前端量化研究面板（或嵌入现有 Data/Decisions 视图）展示 IC 衰减曲线与数据健康红黄绿；跑 S6 全量测试/覆盖率/前视/复杂度门禁并记录。
- **验收标准**：low_end 场景回测实际生效 max_folds=2（不是只写元数据）、OCR 不启用、图表点数≤预算；ic_decay 曲线图数据结构合法且报告审计 G4 通过；S6 测试全过、全量 pytest 100% 通过、覆盖率≥基线。
- **验证命令**：`全量 coverage pytest` / `pytest tests/test_factors.py tests/test_ic_and_risk.py tests/test_qrun.py tests/test_s6_scenarios.py -q` / `python scripts/verify_scenarios.py` / `npm run build`
- **安全验证**：图表数据不含可执行 HTML；场景降载不能关闭证据闸或开启实盘；坏数据标红不能被前端静默吞掉。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

## S7 金融 NLP 与 MCP（S7）

### R2-S7-T01 构建 100 条去标识公开新闻情绪小基准

- **优先级 / 工时 / 负责人**：P0 / 6h / 金融 NLP/数据工程师（Wave：Wave-08（S7））
- **依赖**：R2-S6-T04
- **涉及文件**：`scripts/build_sentiment_sample.py`、`eval/sentiment_samples.json`、`eval/sentiment_samples.metadata.json`、`backend/analysis/sentiment.py`、`scripts/run_sentiment_benchmark.py`、`eval/results/sentiment_benchmark.json`、`tests/test_sentiment.py`
- **动作**：通过公开可访问财经新闻接口（httpx trust_env=False、限大小、超时、失败时如实报告绝不伪造为已抓取）采集 100 条公开中文财经新闻标题/摘要，去除 URL/邮箱/电话/作者署名/编辑署名等个人与追踪标识，人工规则双人复核等价校验（标注规则版本+歧义样本显式 neutral）生成 positive/negative/neutral 标签与来源哈希元数据。实现透明金融情感词典+否定词/程度副词规则基线，benchmark 脚本计算词典 vs 人工一致率、混淆矩阵（executed=true），模型打分接口预留并默认 executed=false（reason 无 API Key）。
- **验收标准**：样本恰好 100 条、id 唯一、文本非空、标签仅三值、无手机号/邮箱/URL/作者字段，元数据含公开来源/抓取时间/去标识规则/SHA256；重跑词典基线指标完全一致；结果区分词典‘已实现已执行’与模型‘已实现未执行’；测试覆盖否定句/程度副词/空文本。
- **验证命令**：`python scripts/run_sentiment_benchmark.py --offline` / `pytest tests/test_sentiment.py -q`
- **安全验证**：样本不含个人隐私信息；词典与规则固定版本不根据测试标签过拟合调参（说明金样即评测集的教学边界）；采集失败不得生成假数据冒充公开样本。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S7-T02 实现周度演示卡、三档数据源降级表与数据时效更新说明

- **优先级 / 工时 / 负责人**：P0 / 8h / 全栈/数据工程师（Wave：Wave-08（S7））
- **依赖**：R2-S7-T01
- **涉及文件**：`backend/analysis/weekly_demo.py`、`backend/data/degradation.py`、`backend/api/data.py`、`backend/data/precompute.py`、`frontend/src/components/WeeklyDemoCard.vue`、`frontend/src/components/DataSourceDegradation.vue`、`frontend/src/views/DataView.vue`、`tests/test_weekly_and_fallback.py`、`README.md`
- **动作**：周度演示卡 API 入参 ticker+prediction_date+lookback_weeks(1–52)+include_fundamentals：优先演示/快照数据零密钥生成基于周线动量/波动/均线的确定性分析与‘倾向（非预测）’，顶部固定红字‘教学演示，不构成预测’，附 FinGPT Forecaster 美股训练与 A 股 T+1/涨跌停/交易制度差异说明。实现三档降级链：AKShare/东财/同花顺不可用→最近不可变快照→DEMO 演示数据，返回每档可用性/是否命中/原因与时间戳，前端 DataView 渲染数据源降级状态表、当前生效档与‘无真实数据库/快照时仅 DEMO 可跑，真实回测不伪造’声明；补快照导入/定时更新脚本接线与每日数据时效字段。
- **验收标准**：无密钥无网周度卡返回 200 且字段齐全、警示语存在；模拟三家在线源全部异常时自动降级到上一快照，快照也无数据时降级 DEMO 且标明 source，绝不 500 白屏；部分源可用时不越级降级；degradation e2e 在 TestClient 全路径通过；README 明示市场差异与缺真实库文件边界。
- **验证命令**：`pytest tests/test_weekly_and_fallback.py tests/test_api_data.py -q` / `npm run build` / `python scripts/verify_ui_iron_law.py`
- **安全验证**：降级不伪造实时性（快照/DEMO 强制显示 as_of 与降级标识）；外部 ticker/日期输入校验防路径注入；公开数据请求禁用代理且设置超时与最大响应字节。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S7-T03 补齐 MCP 目录/启动故障隔离与 S7 模块门禁

- **优先级 / 工时 / 负责人**：P0 / 6h / MCP/后端工程师（Wave：Wave-08（S7））
- **依赖**：R2-S7-T02
- **涉及文件**：`backend/mcp/supervisor.py`、`backend/mcp/connection.py`、`backend/api/core.py`、`scripts/mcp_server.py`、`README.md`、`tests/test_mcp_fault_isolation.py`、`docs/reports/round2-s7-tests.json`
- **动作**：README 增社区 MCP 数据工具目录（FinGPT 清单风格，逐项标明工具名/用途/只读或写入/是否需密钥/与本项目关系，社区外部服务明确非内置能力）与多数据源支持表；保持 mcp_server.py 自身 10 个只读工具白名单不变。项目本身是 MCP 服务端，故在 backend/mcp/supervisor.py 新增默认空配置的外部只读 MCP 客户端启动监督器（stdio 子进程数组参数、无 shell、逐服务器超时与启动状态隔离），供课堂连接外部只读 MCP 演示：单个外部 server 启动失败/超时只记录错误状态并跳过，其余 server 与应用正常启动，重连退避有上限且其工具不混入本服务 READONLY_TOOLS；提供只读状态查询并在 connection 状态负载中可见。补故障注入测试与 S7 全量回归记录。
- **验收标准**：READONLY_TOOLS 仍为原 10 个只读工具且 MCP 写操作测试继续拒绝；注入 server A 启动异常/超时后 server B 工具可正常列出与调用、应用启动成功；超时参数有上限不可无限挂起；README MCP 表明确只读/需密钥属性；S7 全量 pytest 100% 通过、覆盖率≥基线。
- **验证命令**：`pytest tests/test_mcp_fault_isolation.py tests/test_mcp.py tests/test_sentiment.py tests/test_weekly_and_fallback.py -q` / `全量 coverage pytest`
- **安全验证**：MCP 外部工具描述按不可信输入处理，不拼进系统提示当指令；stdio 子进程参数数组传参禁 shell=True；连接超时与最大并发限制防资源耗尽。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

## S8 合规与前端可视化（S8）

### R2-S8-T01 增强收益表述规则、人工复核标志与合规链联动

- **优先级 / 工时 / 负责人**：P0 / 6h / 后端/合规工程师（Wave：Wave-09（S8））
- **依赖**：R2-S7-T03
- **涉及文件**：`backend/quant/compliance.py`、`backend/reports/service.py`、`backend/audit/service.py`、`tests/test_compliance_returns.py`、`tests/test_portfolio_compliance.py`
- **动作**：在保留已有适当性/行业集中度/免责声明与 check_return_promise 接口基础上，补正则覆盖‘年化 XX% 必达/保底/保证’等数字变体并核对‘保证’误伤（如保证金）边界且保持既有测试全过；review_advice 增加 needs_human_review 布尔标志与 human_review_reasons（存在违规或人工复核触发条件即为 true，给出可解释原因）；将收益表述扫描接入报告文本/组合说明审查（违规触发 status/audit 明确提示或阻断，不改变 G1–G5 定义）与合规导出 trace 元数据。
- **验收标准**：test_compliance_returns.py 新增≥6 个收益承诺命中用例（保证收益/稳赚/无风险收益/年化15%必达/年化 12.5% 保底/承诺保本等）及非承诺对照用例；needs_human_review 在有/无违规时准确切换并附原因；既有 test_portfolio_compliance.py/test_api_advisor.py 原断言不改通过。
- **验证命令**：`pytest tests/test_compliance_returns.py tests/test_portfolio_compliance.py tests/test_api_advisor.py tests/test_reports.py -q`
- **安全验证**：合规扫描在本地确定性执行；提示信息不回显超长攻击文本（截断）；不得因人工复核标志改变实盘双保险默认值。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S8-T02 实现两策略推荐卡、回测指标与本地信号消息中心

- **优先级 / 工时 / 负责人**：P0 / 6h / 全栈工程师（Wave：Wave-09（S8））
- **依赖**：R2-S8-T01
- **涉及文件**：`backend/quant/strategy_recommend.py`、`backend/api/advisor.py`、`backend/db.py`、`frontend/src/components/StrategyRecommendCards.vue`、`frontend/src/views/AdvisorView.vue`、`tests/test_strategy_recommend.py`
- **动作**：按 R1–R5 等级给出恰好两条教学策略（名称/标的池/参数/匹配理由/风险提示），支持用户输入金额与起止区间执行回测并返回年化、波动、最大回撤、夏普汇总；首次进入投顾页未测评时自动展开测评向导（无账号体系下适配‘注册即测评’）。新增本地 strategy_signals 表与消息中心 API（生成策略调仓/风控演示信号、按时间倒序分页查历史、标记已读），前端展示推荐两卡、金额/区间表单与消息中心历史列表。
- **验收标准**：每个 R 等级返回两条合法策略且理由非空；金额>0、日期区间合法校验与金额缩放净值正确；四项指标与回测同源；生成信号后历史查询可见、分页上限生效、已读状态持久化；全链路仅模拟信号不发真实券商订单。
- **验证命令**：`pytest tests/test_strategy_recommend.py tests/test_api_advisor.py -q` / `npm run build`
- **安全验证**：SQL 参数化分页防注入与无限拉取；区间最大跨度限制防长回测 DoS；任何信号标记‘教学模拟，非交易指令’且不经 execution router。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S8-T03 实现回测四图、报告图表嵌入与 PPTX 导出含 sha/预算

- **优先级 / 工时 / 负责人**：P0 / 8h / 全栈/报告工程师（Wave：Wave-09（S8））
- **依赖**：R2-S8-T02
- **涉及文件**：`requirements.txt`、`requirements.lock.txt`、`backend/reports/pptx_report.py`、`backend/reports/models.py`、`backend/reports/service.py`、`backend/api/reports.py`、`backend/reports/charts.py`、`backend/quant/backtest_charts.py`、`backend/config.py`、`config.yaml.example`、`mobile/apk-size-budget.json`、`frontend/src/views/ReportsView.vue`、`frontend/src/views/AdvisorView.vue`、`frontend/src/components/BacktestFourCharts.vue`、`tests/test_pptx_and_charts.py`
- **动作**：先用虚拟环境 pip 安装 python-pptx==1.0.2（清华镜像优先，精确核对传递依赖版本）并把 python-pptx 及新增传递依赖精确补入 requirements.txt/requirements.lock.txt（许可证扫描过）；实现纯函数 backtest_four_series 计算净值对比、水下回撤曲线（≤0）、月度收益热力图矩阵与风险收益拆解，四图在前端 ECharts 渲染（低端模式关动画/降采样），后端 matplotlib 输出四图与权重饼图/漂移图 PNG 供报告嵌入（保留 G4 spec_hash/result_hash 契约，避免破坏审计）。新增 pptx_report.py 按既有 docx/xlsx 风格导出带标题/免责声明/块内容/图表/引用页脚 PPTX，加入 MEDIA_TYPES、API/ReportsView 导出按钮，返回 sha256 并验证；ReportsConfig 增 pptx_max_bytes 且在 mobile/apk-size-budget.json 增加 PPTX 相关体积预算条目。投顾页实现五步教程页（风险收益模型→均值方差→进阶约束→BL→HRP）。
- **验收标准**：四图数学金样精确（回撤非正、月度收益复利口径、热力图年×月形状正确），四图 e2e 前端契约与后端接口通过；PPTX 可被 python-pptx 重新打开、页数/标题/免责声明/引用齐全、导出响应 sha256 与文件实际 SHA 一致、含权重饼图/漂移图数据；超 pptx_max_bytes 拒绝并返回明确错误码；HTML/DOCX/XLSX 导出回归全过；CVaR 前沿数据可生成；requirements lock 与许可证扫描全过。
- **验证命令**：`pytest tests/test_pptx_and_charts.py tests/test_reports.py tests/test_api_reports.py tests/test_audit_service.py -q` / `python scripts/check_licenses.py` / `npm run build`
- **安全验证**：python-pptx 是方案明确要求的依赖；导出文本写入 PPTX 纯文本框防公式注入，XLSX 原有公式注入防护不回归；报告文件路径仍在 reports.dir 内；matplotlib 临时文件安全清理（小批次避免宿主限制）。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S8-T04 完成 S8 前端冒烟与合规审查链 e2e 及模块门禁

- **优先级 / 工时 / 负责人**：P0 / 5h / 测试工程师（Wave：Wave-09（S8））
- **依赖**：R2-S8-T03
- **涉及文件**：`tests/test_frontend.py`、`tests/test_s8_e2e.py`、`docs/reports/round2-s8-tests.json`
- **动作**：完善 tests/test_frontend.py 前端构建产物冒烟（index.html 资源引用存在、关键 chunk 非空、静态资源路径安全、dist 大小预算）及 S8 e2e（五步教程、推荐两策略回测、信号历史、四图数据、PPTX 导出下载 sha 与人工复核标志、合规模式 trace 导出）。跑 S8 全量 coverage pytest、Ruff、复杂度、UI 铁律、bundle 预算并落测试记录。
- **验收标准**：S8 全量 pytest 100% 通过、总覆盖率≥基线、新增报告/合规模块覆盖率达模块阈值；PPTX 大小预算与 APK 预算配置合法；前端 bundle<300KB gzip、UI 铁律零违规；S8 记录文件完整可追溯。
- **验证命令**：`全量 coverage pytest` / `python scripts/verify_ui_iron_law.py` / `npm run build（并核算 gzip）` / `python scripts/check_licenses.py`
- **安全验证**：下载接口校验 report_id 格式防路径穿越；Content-Disposition 文件名白字符；导出 sha 计算以流式读取防大文件内存峰值。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

## §14 文档与协作治理（S14）

### R2-S14-T01 编写 AGENTS/llms/SECURITY/README.en 与模型/工具目录

- **优先级 / 工时 / 负责人**：P1 / 6h / 技术文档/DevOps 工程师（Wave：Wave-10（S14））
- **依赖**：R2-S8-T04
- **涉及文件**：`AGENTS.md`、`llms.txt`、`llms-full.txt`、`SECURITY.md`、`README.en.md`、`README.md`、`scripts/sync_llms_docs.py`、`tests/test_collab_docs.py`
- **动作**：AGENTS.md 写环境/命令表（venv、pytest 隔离临时目录注意事项、ruff、npm build、e2e、prose_gate）、门禁清单、目录约定、公开 API 钉子规则、文档代码块可执行规则、‘改数据必跑’矩阵；llms.txt（仓库地图+模块一句话+API 摘要）与 llms-full.txt（详版含常见错误）由脚本生成并加 --check 一致性测试；SECURITY.md 写威胁模型（提示注入 untrusted_ingest/SSRF/文件上传/SQL/沙箱/凭据/实盘双保险/MCP 只读/供应链许可证/导出公式注入）与报告渠道；README.en.md 按六段式导航英译；README 补 InvestRight‘LLM 只决定调用哪个确定性工具并解释结果’铁律旁注、置顶具体五项免责声明（持牌/适当性/审计留痕/授权行情/本地监管）、由代码生成的 Cloud LLM Providers 表与诚实的 Open-Source Base Model 参考表、Mermaid 架构图。
- **验收标准**：四份根文档+英文 README 存在且互相链接可达；llms.txt/llms-full.txt 经 sync_llms_docs.py --check 字节一致；Cloud LLM 表行数与 presets.py 预设数一致；README.en 恰六个主章节且内容与中文版口径一致；安全文档不把平台边界写成绝对安全承诺。
- **验证命令**：`python scripts/sync_llms_docs.py --check` / `pytest tests/test_collab_docs.py -q`
- **安全验证**：英文/中文文档均不写入真实密钥或内网地址；SECURITY 漏洞报告说明引导私下渠道而非公开贴 exploit 生产细节。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S14-T02 完成 DESIGN/架构图/教程决策树/FAQ/SECURITY 周边与 paper 只读库

- **优先级 / 工时 / 负责人**：P1 / 6h / 架构/技术文档工程师（Wave：Wave-10（S14））
- **依赖**：R2-S14-T01
- **涉及文件**：`docs/DESIGN.md`、`docs/architecture.mmd`、`docs/architecture.html`、`docs/choosing-an-optimizer.md`、`docs/USE_CASES.md`、`docs/FAQ.md`、`docs/SETUP.md`、`docs/TUTORIAL.md`、`docs/PROJECTS.md`、`docs/resume-bullets.md`、`paper/README.md`、`paper/manifest.json`、`paper/ROUND2_CALIBRATION.md`、`paper/ROUND2_ABLATION.md`、`marketplace.json`、`skills/ohecofin/.claude-plugin/plugin.json`、`tests/test_design_docs.py`
- **动作**：DESIGN.md 画五层框架（数据→工程→模型/LLM→任务→应用）与依赖方向、设计取向（extensive yet extensible）、Agent 分工表、FinRL-X 与 FinRL 差异对照；architecture.mmd 可编辑入库，architecture.html 用内联 SVG/CSS 提供离线 HTML 预览（不依赖外网 CDN），README 内嵌 Mermaid 图；完善 choosing-a-splitter 与新增 choosing-an-optimizer 两棵决策树；USE_CASES/FAQ/SETUP 独立成页并附 Papers/Publications 参考文献表；TUTORIAL 按编号 Step 编写并标 2026 Tutorial；PROJECTS.md 说明研究/投顾子项目映射；resume-bullets.md 只写有实测证据的工程要点；paper/ 放分带校准与消融只读研究产物并由 manifest.json 固定 SHA256，README 声明‘不随库改动编辑’，测试校验哈希与禁止无意改动；根 marketplace.json 与 skills/ohecofin/.claude-plugin/plugin.json 按 Claude Code 插件市场格式提供本地可校验清单，文档诚实注明未上架公共市场。
- **验收标准**：两棵决策树 Mermaid 语法块完整且覆盖所有分支；architecture.html 无外部 script/link 依赖可离线打开；paper/manifest.json 中每个产物 SHA256 与实际文件一致且测试拒绝篡改；marketplace JSON 格式字段齐全且 source/plugin 路径实际存在；所有新增文档互链零断链。
- **验证命令**：`pytest tests/test_design_docs.py -q`
- **安全验证**：marketplace 配置不含远程脚本自动执行或外部命令下载；paper 只读由哈希门禁与仓库说明双重约束；架构图 HTML 不使用外部 CDN 防隐私外泄与离线失败。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S14-T03 完善 SKILL、公开 API 钉子、文档代码块 e2e 与研究成果包

- **优先级 / 工时 / 负责人**：P1 / 8h / 平台/质量工程师（Wave：Wave-10（S14））
- **依赖**：R2-S14-T02
- **涉及文件**：`skills/ohecofin/SKILL.md`、`scripts/sync_api_docs.py`、`docs/api.md`、`tests/test_public_api.py`、`scripts/verify_doc_examples.py`、`tests/test_doc_examples.py`、`scripts/microbench.py`、`scripts/competitor_benchmark.py`、`scripts/sync_citation.py`、`CITATION.cff`、`docs/oh_ecofin_beginner.ipynb`、`scripts/build_results_package.py`、`eval/results/package/RESULTS.md`、`eval/results/package/raw/`、`eval/results/package/charts/`、`tests/test_results_package.py`
- **动作**：SKILL.md 完整覆盖 purged CV 与 evaluation_times、优化器选择树、证据账本 confirmed 规则、检索模式与风险边界；sync_api_docs.py 从 FastAPI 实装路由生成 docs/api.md 并在 README 同步公开 API 摘要表，test_public_api.py 钉住增/改名必须先同步 docs/api*.md 与 README；verify_doc_examples.py 抽取 README 快速开始、choosing 文档、DESIGN 与 SKILL 标记的 Python 代码块在新子进程+隔离临时 DB/禁网环境执行，失败即非零，并纳入 pytest；补 microbench.py（容量/purged/因子/检索微基准）与 competitor_benchmark.py（生成静态特性对照表并标‘桌面研究已执行/运行性能未测外部库’）及 sync_citation.py 同步 CITATION.cff 版本；Beginner notebook 放 docs/ 且 cells 可顺序执行；build_results_package.py 生成 eval/results/package/（RESULTS.md InvestRight 式‘已实现已执行/已实现未执行’表 + raw 原始 JSON/终端表 + charts 图 PNG）。
- **验收标准**：公开 API 路由表与 docs/api.md 和 README 摘要逐格一致，新增一条临时路由在测试中能被钉子检出；所有标记可执行的 Python 块在新进程内 0 退出码且无网络调用；notebook JSON 合法且按顺序 exec 全部代码单元成功；RESULTS.md 每行明确‘已实现已执行’或‘已实现未执行’，已执行数字均指向 package/raw 中真实文件且 SHA 匹配，未执行项写 API key/外部条件原因。
- **验证命令**：`python scripts/sync_api_docs.py --check` / `python scripts/verify_doc_examples.py` / `python scripts/build_results_package.py --check` / `pytest tests/test_public_api.py tests/test_doc_examples.py tests/test_results_package.py -q`
- **安全验证**：文档代码块在隔离临时目录运行、限制单块超时（≤30s）、默认清空 API Key 环境变量且断网演示；notebook 不执行 shell magic/外部命令；公开 API 测试不暴露内部管理敏感接口给未鉴权外部。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S14-T04 实现 prose_gate、链接/纸库门禁并接入 CI 双工作流

- **优先级 / 工时 / 负责人**：P1 / 6h / DevOps/质量工程师（Wave：Wave-10（S14））
- **依赖**：R2-S14-T03
- **涉及文件**：`tools/prose_gate.py`、`tests/test_prose_gate.py`、`.github/workflows/ci.yml`、`.github/workflows/docs.yml`、`scripts/verify_docs_links.py`、`docs/optimization/round2_traceability.json`、`docs/optimization/ROUND2_TRACEABILITY.md`、`docs/reports/round2-s14-tests.json`
- **动作**：实现 tools/prose_gate.py：校验 README/docs 关键数字与代码常量/JSON 一致（版本号、风险带切点、158 因子、20 检索题、30 技能金样、100 情绪样本、预算阈值 <300KB / P95<2000ms / 冷启动目标）、营销夸大禁词（‘稳赚不赔承诺’等未加规则说明语境、RESULTS 未标已执行/未执行）、CHANGELOG 四要素与 TASKS 台账一致性、paper manifest 哈希不变；链接检查脚本递归校验全仓 Markdown（排除 .venv/node_modules/build 目录）相对链接与文件内锚点。更新 round2_traceability.json（固化源文档 SHA256 与全部映射）和可读矩阵，测试验证 142 参照行+16 模式+14 接缝+规范条目 100% 有处置且任务 ID 合法；CI 路径过滤纳入根文档/skills/paper/tools，docs-lint 与 backend-tests 接入 prose_gate 与链接检查，新增 .github/workflows/docs.yml 形成 ci+docs 双工作流（外部 codecov/CodeFactor 无账号未启用如实说明），CI 健康检查保留。跑 S14 全量回归并留存记录。
- **验收标准**：prose_gate 对真实仓库 0 退出码，篡改测试（改错一个数字、放入夸大禁词、改 paper 文件、改断链接）均能检出；traceability 测试断言 142 条参照行无遗漏、C 级排除有 §5/级别依据、所有 implemented 映射任务 ID 在 round2_plan.json 存在；CI YAML safe_load 通过且 docs workflow 独立触发；S14 全量 pytest 100% 通过、覆盖率≥基线。
- **验证命令**：`python tools/prose_gate.py` / `python scripts/verify_docs_links.py` / `pytest tests/test_prose_gate.py -q` / `全量 coverage pytest`
- **安全验证**：禁词规则需避免把合规教学反例（如收益承诺扫描示例）误判，采用行内明确标记的引用/代码块豁免并写测试防滥用豁免；prose_gate 只读文件不自动改文档。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

## 全链路联调与正式交付（S15）

### R2-S15-T01 执行第二轮全链路联调与五场景适配验收

- **优先级 / 工时 / 负责人**：P0 / 6h / 全链路测试工程师（Wave：Wave-11（S15））
- **依赖**：R2-S14-T04
- **涉及文件**：`tests/test_round2_e2e.py`、`docs/reports/round2-e2e-results.json`
- **动作**：编写并运行跨模块全链路 e2e：容量预览→护栏改写→S3 优化器与合规人工复核→S8 四图/PPTX 导出；qrun YAML→purged/walkforward/CPCV/DSR→S6 因子/IC 衰减/健康检查；文档文本层→pending→字段确认→报告 G1–G5→SSE sources；无密钥规则基线→trace/信封→辩论观点→技能 diff 审阅回滚；情绪基准/周度卡/降级链/MCP 隔离；逐一验证 classroom/research/offline/low_end/compliance 五场景裁剪（DRL 全关、OCR 低端关、低端折数降 2、轻量图、合规 trace 导出）与核心红线（G2 证据语义、实盘双保险、MCP 只读 10 工具、DEMO 零密钥）。
- **验收标准**：所有跨模块 e2e 用例 100% 通过且包含至少 5 条异常/边界路径（未确认进报告、坏数据健康报红、无 key 模型项 executed=false、三家源全断降级、非法迁移拒绝）；五条红线断言全过；结果 JSON 记录每条用例名称/耗时/状态。
- **验证命令**：`pytest tests/test_round2_e2e.py -q --junitxml=<临时文件>`
- **安全验证**：测试全程使用临时目录与 hermetic 配置；显式断言 execution.live_enabled=False、沙箱/授权闸不被新链路绕过。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S15-T02 统一基准环境性能校验、兼容性与构建打包启动验证

- **优先级 / 工时 / 负责人**：P0 / 8h / 性能/发布工程师（Wave：Wave-11（S15））
- **依赖**：R2-S15-T01
- **涉及文件**：`scripts/bench_round2.py`、`scripts/verify_round2_compat.py`、`docs/bench/round2_final_core.json`、`docs/bench/round2_final_startup.json`、`docs/bench/round2_microbench.json`、`docs/reports/round2-performance.json`、`docs/reports/round2-compat.json`
- **动作**：编写 bench_round2.py 固定机器/电源/进程环境采集 CPU/内存/OS/Python/依赖版本/负载说明，统一 warmup+多轮样本报 P50/P95/max/RSS；bench_core（P95<2000ms 硬线、report_compose 800ms 参考目标对比基线 646.91ms）与 bench_startup（s4<30s/s2<8s 目标记录）及新模块微基准与 main 干净临时 git worktree 串行测前/测后对比；核验方案所有显式数值（容量权重/切点、n=20000 seed42、purge/embargo、CPCV 5%、top4、20/30/100/158 样本数、≥12/≥10/每mode≥3/≥6 测试数）。verify_round2_compat.py 跑 Python 3.12 Windows、三端能力矩阵、Node 演示后端启动与接口冒烟、Android pydantic v1 兼容测试、前端生产构建+首屏 gzip<300KB、UI 铁律；实际执行 PyInstaller 桌面包构建（desktop/build.ps1/spec）、前端打包、git archive 源码部署包与 sha256，尝试 Inno Setup/Docker/Android Gradle（若 SDK/签名/守护进程可用则真实构建+verify_apk，否则记录精确缺失工具与未执行原因，绝不把旧 12 月安装包冒充本轮产物）；启动本轮后端 uvicorn 冒烟 /api/health 与新接口、启动打包桌面后端自检。
- **验收标准**：bench_core 所有指标 P95<2000ms；本轮方案显式数值标准全部满足；性能前后对比同环境无未解释严重回退；新模块性能数据完整记录；Python 服务、前端 dist、Node demo、桌面 PyInstaller 产物（若构建成功）与源码 zip 均可启动/加载且 SHA256 记录；Windows 浏览器/桌面、Android 单测兼容层、Node 测试结果如实区分通过/环境未测；所有命令/日志摘要落 compatibility/performance JSON。
- **验证命令**：`python scripts/bench_round2.py` / `python scripts/verify_round2_compat.py` / `python scripts/bench_core.py --rounds 15` / `python scripts/bench_startup.py --rounds 5` / `npm run build（frontend）`
- **安全验证**：打包脚本不读取/打包 .env、keyring 或用户数据库；PyInstaller 前临时配置路径检查；Docker 如构建只本地镜像不推送；启动冒烟进程在测试后用 PID 精确终止并验证端口释放。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

### R2-S15-T03 生成正式变更说明/全量测试报告并完成最终提交与洁净度核验

- **优先级 / 工时 / 负责人**：P0 / 6h / 发布/质量负责人（Wave：Wave-11（S15））
- **依赖**：R2-S15-T02
- **涉及文件**：`docs/optimization/ROUND2_CHANGELOG.md`、`docs/optimization/ROUND2_TEST_REPORT.md`、`docs/optimization/round2_plan.json`、`docs/optimization/TASKS.md`、`docs/reports/round2-junit.xml`、`docs/reports/round2-test-cases.csv`、`CHANGELOG.md`、`scripts/build_delivery_report.py`、`tests/test_delivery_artifacts.py`
- **动作**：编写 build_delivery_report.py 汇总：①全量 pytest（隔离 basetemp/TMP）+ JUnit XML（测试用例级全量结果）与 CSV 清单、coverage JSON（总覆盖率≥83.12135665% 与各新模块覆盖率）；②每个模块测试记录与 git log main..HEAD 每任务提交 SHA/标题/任务 ID 对应；③从 git diff --numstat/name-status 和任务 files 生成变更说明，逐文件列出位置/修改内容/目的/关联任务；④性能实测、兼容性、构建打包启动产物路径+SHA+大小、五场景与红线结果、未执行外部项原因；⑤CHANGELOG 四要素、TASKS 状态全部 completed、traceability 最终状态闭环；运行 test_delivery_artifacts.py、prose_gate、链接门禁、提交信息 main..HEAD 自检后提交最后一个 docs/test 任务提交，确认 git status 干净并制作本地 git bundle 便于离线部署/移交。
- **验收标准**：变更说明覆盖 git diff main..HEAD 的每一个变更文件 100%；测试报告含所有测试用例结果（CSV/XML 全量无抽样）、性能实测数据、兼容性与打包哈希；所有 38 个任务各恰好对应 1 个合规提交（提交守卫 --range main..HEAD 通过）；无混入临时垃圾文件、git status 干净；交付物测试与 prose_gate 全过。
- **验证命令**：`python scripts/build_delivery_report.py` / `pytest tests/test_delivery_artifacts.py -q` / `python tools/prose_gate.py` / `python scripts/verify_commit_message.py --range main..HEAD` / `git status --porcelain`
- **安全验证**：最终报告不泄露用户目录中的敏感信息/密钥（路径仅写项目相对路径或脱敏环境信息）；不用 --no-verify 或修改测试阈值通关；不执行 git push 或删除用户既有分支。
- **回退方案**：未提交前按文件反向撤销本次补丁；已提交则用 git revert <本任务提交> 生成反向提交，数据库变更先备份临时库验证回滚脚本，禁止 git reset --hard 或触碰他人改动。
- **出口检查点**：`docs/reports/` 留存模块测试记录；任务完成后写入提交 SHA 与测试证据路径。

