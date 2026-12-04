# 下一阶段开发 · 变更说明

> 依据：`Oh-EcoFin-Agent下一步开发方案.md`（v1.1.2 基线，2026-12-04）
> 基线：`1ad23b5`；实施日期：2026-12-04
> 范围：9 个优先模块 + 4 个补充缺口 + 局部 UX/文档/验证；24 个任务，4 项外部运行事项单列。

## 一、任务与提交映射

| 任务 | 内容 | 主要提交 |
|---|---|---|
| T01–T02 / 缺口1 | 基线冻结、bench 复测与环境元数据、matplotlib 预热 | `4ebf81d` |
| T03 | `scripts/gen_report.py`：repeat 为统计单位的均值±标准差、Markdown 实验章节、Pandoc PDF | `949e6fb` |
| T04 / 缺口4 | `scripts/validate_eval_results.py`：meta/JSONL/MD 三处 mode 一致性、文件名与警示、`--require-real`、CI 门禁 | `949e6fb`、本批 CI 提交 |
| T05 | `backend/tools/source_grade.py`：L1–L4 域名+关键词分级及理由 | `d4bbe5d` |
| T06 | SearchItem grade/reason、缓存回填、旧记录兼容、`high_grade_source_ratio` | `87cb8d4` |
| T07 | 辩论 prompt 分级加权、报告 Citation 可选 grade 与三格式展示、前端图例 | `87cb8d4`、`aeec0bd` |
| T08 / 缺口2 | `backend/memory/attribution.py`：六段+run 失败+快照+收益证据聚合、四类 JSON 校验、`decision_attributions` 幂等表、旧记录兼容 | `3eaf06d` |
| T09 | 同标的归因注入（DecisionStore 新表+旧反思）、`GET /api/memory/attribution_stats`、决策页面板 | `f8ee4a2`、`aeec0bd` |
| T10 | `backend/engine/debate_metrics.py`：确定性 n-gram 哈希 embedding、首轮/二轮分歧、收敛速度、change_reason 比例、debate_score | `1739310` |
| T11 | 低分 `needs_extra_round`/`confidence_penalty`/复核提示、SSE/run 落库/读取、报告与 UI；不强制收敛 | `b75d051`、`aeec0bd` |
| T12–T13 | `tushare_source.py`、东财→新浪→Tushare→卡带、source 标注、双挂演练、token 密钥链路 | `68458c7`、`b75d051` |
| T14–T15 | `quant/strategies.py`：MACD/RSI/布林/网格；注册、费用/T+1/涨跌停、walk-forward、工具 `strategy/params` | `cbf8932`、`cca5836` |
| T16–T17 | `quant/factor_layers.py`：分位分层、多空收益、样本量、相关性去重与理由 | `63317f5` |
| T18 | `quant/goal_planner.py`：养老/教育/购房、固定种子蒙特卡洛、P10/P50/P90、投入与风险提示 | `4f653d4` |
| T19 | `POST /api/advisor/goal`、投顾页目标规划表单/结果 | `b75d051`、`aeec0bd` |
| T20 | `backend/memory/daily_review.py` + `scripts/daily_review.py`：交易日/15:30、四维分析、幂等落库、webhook/本地状态 | `e7f9931` |
| T21 / 缺口3 | Android 模拟器 Pixel_10_Pro（API 37/x86_64）安装、health、目标规划真实交互与截图 | 本批文档提交 |
| T22–T24 | 全量回归、性能复测、双端构建、交付文档、独立评审 R1–R5 | `4ebf81d`…`70834e3` / `review.md` |

### 评审整改提交（R1–R5）

| 提交 | 内容 |
|---|---|
| `ba3858f` | I-1 归因证据必须可在原始材料中完整定位 |
| `5283ea6` | I-5 每日复盘原子认领与推送去重 |
| `acf5990` | I-7 行情 source 随单次结果返回 |
| `b3a22f6` | I-2 因子多空端点固定并披露缺口期数 |
| `7481210` | I-3 Citation 保留 url/title/grade |
| `eec7978` | I-6 辩论入口注入同标的归因记忆 |
| `7f0859c` | I-4/I-8 生成前不校验待生成产物并动态化模板 |
| `06279a2` | I-9/I-10 证据最小内容、prompt 与核验源对齐、未归因可显式重试 |
| `3d58c64` | I-11 快照按本次 attrs 标注来源、I-12 复盘租约续期 |
| `25cc608` | I-13 结果分析段随配置动态化 |
| `af4df87` | I-14 checkpoint 续跑注入归因 |
| `d499bfc` | I-15 顶层始终披露端点缺失期数 |
| `98b521b` | I-16/I-17 元数据不作证据、prompt 与核验源同源 |
| `f521190` | I-18/I-19 投递须全量续期并加分析期心跳 |
| `1470f8f` | I-20 比较项按实际结果组生成 |
| `abb2ce0` | I-21 剔除已 sent 标的避免投递活锁 |
| `9b303e2` | I-22/I-23 日期判定走归一键、纳入各轮失败枚举 |
| `70834e3` | I-24 投递消息体剔除已 sent 标的、I-25 纯数字不再误判日期 |

## 二、关键文件与修改目的

### 评估与性能

- `scripts/gen_report.py`（新增）：读取 meta/JSONL，按 repeat 聚合，避免 20 个任务被误当 20 次独立重复；Pandoc 不可用时明确“PDF 未生成/未验证”。本机已安装 Pandoc 3.14 并实际生成 PDF（mock 管线报告，不作真实结论）。
- `scripts/validate_eval_results.py`（新增）：拒绝缺 mode、非法 mode、mock/real 混行、mock 文件名缺 `_mock`、md 缺警示；保护论文数据不被 mock 污染。
- `eval/run_ablation.py`：mock Markdown 文件名追加 `_mock`；历史文件同步改名，内容不变。
- `scripts/bench_core.py`：保留原测量算法，新增 rounds/generated_at/environment/800ms 目标字段。
- `backend/reports/charts.py`、`service.py`：服务初始化时一次性预热 matplotlib（Android 跳过），消除首份报告的冷启动字体/canvas 成本；失败不阻断服务启动。

### 信源分级

- `backend/tools/source_grade.py`（新增）：L1 官方/交易所、L2 权威媒体、L3 主流财经、L4 自媒体；未知域名默认 L3、无 URL 且无官方关键词默认 L4；L1 域名优先，正文“自媒体”不能反降官方源。
- `backend/tools/search.py`：`SearchItem` 新字段均有默认值；缓存键不变，命中后重新分级；旧 dict 缓存兼容；输出 `grade/grade_reason`。
- `backend/engine/debate.py`：从搜索原始返回汇总各级数量，向多空角色追加“L1 直引/L2 主参考/L3 背景/L4 降权并标注信源较弱”规则；不删除原始编号和事实。
- `backend/reports/models.py` 与 html/docx/xlsx：Citation 增加可选 `grade/grade_reason`，旧 spec 无等级仍可渲染；三格式保留等级信息。

### 归因与辩论度量

- `backend/memory/attribution.py`（新增）：独立 `decision_attributions` 表，`decision_id` 主键保证幂等；旧表只补可空列。模型输出必须属于四类且含 evidence/lesson；坏 JSON、模型异常、缺六段均落 `UNKNOWN + unattributed`，不伪造证据。
- `backend/memory/reflections.py`：T+N 结算后调用归因，失败不阻断结算；`history_block` 合并归因与旧反思。
- `backend/app.py`：归因统计支持 symbol/category/status/日期等过滤；空库 `total=0`、`accuracy=null`（无人工标注时不是 0）。
- `backend/engine/debate_metrics.py`（新增）：256 维稳定哈希 embedding，零新依赖；输出 initial/final divergence、convergence_speed、change_reason_ratio、debate_score、confidence_penalty、needs_extra_round。
- `backend/engine/debate.py`：score<0.5 只产生复核/置信度标记，不自动改判、不强制收敛；指标随 run/SSE/落库返回。

### 行情、量化与投顾

- `backend/data/providers/tushare_source.py`（新增）：token 构造注入、超时/401/限流/空结果处理、日志脱敏、单位归一。
- `backend/data/providers/akshare_provider.py`、`__init__.py`：降级链扩展为东财→新浪→Tushare→冻结卡带；`last_source` 与 DataFrame attrs 标注实际来源；DEMO 不发起真实请求。
- `backend/config.py`、`app.py`：支持 `FINAGENT_TUSHARE_TOKEN`、keyring/加密库 `tushare_token`，不回显明文。
- `backend/quant/strategies.py`（新增）：四策略参数校验、信号与参数网格；复用 Backtrader 既有 A 股规则。
- `backend/quant/backtest.py`：策略注册、通用回测与 `walk_forward_strategy`；`backend/tools/quant.py` 暴露 `strategy/params`。
- `backend/quant/factor_layers.py`（新增）：分层与去重均为纯函数，处理缺失/常数/重复/样本不足，输出可 JSON 序列化。
- `backend/quant/goal_planner.py`（新增）：几何布朗运动 + 财富递推，固定种子可复现；输出教学模拟风险提示。
- `backend/memory/daily_review.py`、`scripts/daily_review.py`（新增）：`daily_reviews` 按日期+标的幂等，失败可重试；无 webhook 时 `delivery=not_configured`，本地 Markdown/JSON 仍保留。

### 前端

- 新增 `SourceGradeBadge/Legend`、`AttributionPanel`、`DebateMetrics`、`GoalPlanner`，修改 Chat/Audit/Decisions/Advisor/Report/ToolTimeline/sse。
- 全部复用现有组件与样式变量，无新增依赖；空态、加载、错误与移动端横向布局由构建和模拟器截图检查。

## 三、数据库与兼容性

- 新增表：`decision_attributions`、`debate_runs.debate_metrics_json`（若既有表无列则幂等补列）、`daily_reviews`。
- 所有新 API 字段/模型字段均可选或有默认值；旧 decisions、旧缓存、旧报告 spec 可读。
- Android 继续走 pydantic v1 兼容层；模拟器实测归因统计与目标规划 API 正常。

## 四、未完成的外部运行事项（不得视为已交付实测）
1. **X1 真实消融**：当前无模型密钥且用户选择暂不付费运行。未产生 60+ 真实结果、真实均值±标准差或 C 组论文样例。运行器、repeat=3、报告和防混淆门禁已就绪。
2. **X2 50 例人工标注**：无标注集；`accuracy=null`，未宣称 ≥70%。
3. **X3 Tushare 真实接口**：无 token；仅 mock 验证降级，真实权限/时延未验证。
4. **X4 真机**：本轮为 Android 模拟器（Pixel_10_Pro / API 37），不是真机；真机留痕仍需连接设备。

## 五、回滚

各模块提交相互独立；数据库新增表/列保留不删，回滚代码不会破坏旧数据。前端提交可单独 revert；报告预热可单独 revert `4ebf81d`。
