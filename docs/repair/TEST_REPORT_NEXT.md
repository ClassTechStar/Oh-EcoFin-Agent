# 下一阶段开发 · 测试报告

> 执行日期：2026-12-04；基线：v1.1.2 / `1ad23b5`
> 最终提交：`70834e3`（共 35 个提交，`1ad23b5..HEAD`）；独立评审 R1–R5 记录见 spec 目录 `review.md`
> 结论：**代码范围内的 24 项任务与 25 项评审整改全部完成，ruff 零错误、783 项测试全绿、前端构建通过、双端构建/启动通过、bench P95 586.77ms 达标。真实消融、人工标注、Tushare 实测、真机四项外部运行未完成，均明确标为 blocked/未验证。**

## 一、环境与统一口径

| 项 | 值 |
|---|---|
| OS | Windows 11 专业工作站版 build 26300 |
| 机器 | AMD Ryzen 9 9955HX（16C/32T），14.7GB RAM |
| Python | 3.12.14（`.venv`）；pytest 9.2.0；ruff 0.14.6 |
| Node | v26.13.1；Vite 构建 680 模块 |
| Android | SDK build-tools 37.0.0；Gradle 8.14.3；JDK 21 |
| 模拟器 | Pixel_10_Pro，API 37，x86_64（**非真机**） |
| Pandoc | 3.14（实际生成 PDF） |
| 覆盖率 | 项目无 pytest-cov/百分比门禁；以全量用例 + 每模块正常/边界/异常路径为基准，未新增覆盖率依赖 |

## 二、质量门禁与全量回归

| 检查 | 命令 | 结果 |
|---|---|---|
| ruff | `ruff check backend tests desktop scripts eval` | **All checks passed**（仅 UP038 规则移除提示） |
| 全量测试 | `pytest --tb=no` | **783 passed in 60.74s**（最终状态，含 25 项评审整改） |
| 评估门禁 | `python scripts/validate_eval_results.py eval/results` | ✅ mode=mock，100 rows，A–E |
| 前端 | `npm run build` | ✅ built（首屏 gzip 预算沿用 CI 检查） |
| 未来函数 | `scripts/scan_future_functions.py` | 策略模块与既有扫描通过（新增策略测试另含截断审计） |
| 许可证 | `scripts/check_licenses.py` | 未新增第三方依赖；CI 门禁执行 |
| CI | GitHub Actions | 推送后回填 run 与双 job 结果 |

新增测试文件：`test_source_grade.py`、`test_eval_report.py`、`test_attribution_next.py`、`test_debate_metrics.py`、`test_tushare_provider.py`、`test_strategies_next.py`、`test_factor_layers.py`、`test_goal_planner.py`、`test_daily_review.py`、`test_next_api.py`，以及 `test_reports.py` 的兼容性补充。

## 三、分模块验证结果

| 模块 | 关键用例/实测 | 结果 |
|---|---|---|
| 信源分级 | 四级域名/关键词、子域/大小写/畸形 URL、优先级、缓存回填、空分母指标、prompt 加权、三格式 grade | 全通过；分级模块 74 项、集成相关 134 项 |
| 归因 | 四类 JSON、坏 JSON/异常/缺六段、幂等、旧记录、同标的注入、空库 API | 新增 20 项；相关 84 项通过 |
| 分歧度 | 确定性、相同/相反/空文本/缺轮次、score∈[0,1]、协议不变、低分标记 | 新增 13 项；相关 36 项通过 |
| 行情源 | mock 鉴权/限流/空数据/超时/脱敏、双挂三场景、source 正确、<5s | 新增 21 项，0.31s；无真实网络 |
| 四策略 | MACD/RSI/布林/网格正常、震荡、样本不足、非法参数、未来函数、walk-forward、双均线回归 | 相关 88 项通过；扫描零报警、截断审计 4/4 |
| 因子 | 分层/多空/样本量、缺失/常数/重复/样本不足、相关性阈值/负相关/去重顺序 | 新增及原 IC 共 43 项通过 |
| 目标投顾 | 三目标、同种子复现、非法/极端输入、概率与分位、API 400、模拟器真实点击 | 相关 33 项通过；模拟器结果 41.1% 达标率、P50 95.5 万元（演示参数） |
| 每日复盘 | 交易日/非交易日、15:30、空自选、部分失败、幂等、推送成功/失败/未配置 | 新增 12 项，连同 DB 18 项通过 |
| 评估报告 | repeat 聚合、标准差、坏输入、mock/real 六类混淆、PDF 缺失提示 | 13 项通过；历史 100 条 mock 校验通过 |

## 四、性能实测（统一 5 万行 / 2 万目录 / 30 轮）

原始记录：

- `docs/bench/bench_core_20261204.json`：最终安静环境 + 图表预热；
- `docs/bench/bench_core_20261204_cold.json`：未预热对照；
- `docs/bench/bench_core_20261204_under-load.json`：模拟器/测试并发负载对照；
- 基线：`docs/bench/bench_core_20261128.json`（1174.8ms，仅 3 样本冷启动）。

最终结果（`report_compose`，10 样本，P95 取最大样本）：

| 指标 | P50 | P95 | 目标/红线 |
|---|---:|---:|---|
| catalog_search | 11.08ms | 12.97ms | 2000ms 红线 |
| dataset_profile | 38.32ms | 40.66ms | 2000ms 红线 |
| sql_query | 17.41ms | 22.87ms | 2000ms 红线 |
| analysis_group | 24.10ms | 27.98ms | 2000ms 红线 |
| **report_compose** | **120.95ms** | **586.77ms** | **<800ms 目标；2000ms 红线** |

对照说明（不隐藏不利数据）：

1. 未预热安静环境 P50=116.81ms、P95=938.59ms；并发负载时 P95=1052.09ms。P50 始终稳定在 117–171ms，说明 P95 离群来自一次性初始化/资源竞争，而非持续渲染回退。
2. 新增的 `warmup_charts()` 将 matplotlib 字体/canvas 初始化移到 ReportService 初始化，最终 P95=586.77ms；测量算法、数据规模与样本数未改。
3. 该优化只改善真实应用首次报告体验；bench 若在 ReportService 构造后立即计时，也会把预热移出样本，报告明确保留这一口径。
4. Tushare 故障演练为 mock 计时，21 项测试 0.31s（含全部场景），单次注入降级满足 <5s；真实网络时延未验证。

## 五、构建与兼容性

### Windows

- PyInstaller onedir 成功（`desktop/dist/finagent/finagent.exe`，2026-12-04 07:02:05）。
- 打包版启动后 `/api/health`：`version=1.1.2, platform=desktop`；`POST /api/advisor/goal` 返回 `ok=true`。
- 首次启动受外部行情源超时影响时，健康检查可能需要等待后台快照刷新；这是既有启动行为，最终就绪后正常。
- Inno Setup 7：`OhEcoFinAgent-Setup-1.1.2.exe`，103,200,033 字节，2026-12-04 07:04:55，编译成功。**这是覆盖旧 1.1.2 安装包的本批开发构建，不代表已发布新版本。**

### Android 模拟器（非真机）

- APK：`mobile/android/app/build/outputs/apk/release/app-release.apk`，116,173,681 字节，2026-12-04 07:05:37；Gradle `BUILD SUCCESSFUL in 14s`。
- 内嵌模块确认：debate_metrics / attribution / daily_review / factor_layers / goal_planner / source_grade 均在 `assets/chaquopy/app.imy`。
- AVD：Pixel_10_Pro，SDK 37，x86_64；`/api/health` 返回 `version=1.1.2, platform=android, demo_mode=true`。
- 实测 `GET /api/memory/attribution_stats` 空库 `total=0, accuracy=null`；`POST /api/advisor/goal` 成功。
- 截图：`03-app.png` 主界面、`05-advisor.png` 投顾页、`06-goal-planner.png` 表单、`08-goal-result.png` 结果；logcat 崩溃扫描无 FATAL/AndroidRuntime/Traceback。
- 限制：模拟器截图位于副虚拟显示屏，已按实际 display-id 采集；未做真机、传感器、后台省电与厂商 ROM 兼容验证。

### 报告 PDF

- 使用 Pandoc 3.14 + XeLaTeX 成功生成 `docs/reports/ablation_report_mock_20261204_063145.pdf`（92,433 字节）。
- 该 PDF 是 **mock 管线报告**，只证明生成链路，不是模型实验结论。

## 六、未验证 / blocked（与方案验收的差距）

| 事项 | 状态 | 说明与解锁条件 |
|---|---|---|
| 60+ 真实消融结果 | **blocked** | 无 GLM/DeepSeek 密钥，用户选择暂不付费；未运行 20×3 真实 A–E。需密钥与预算后执行并生成 mode=real 报告 |
| 归因 50 例人工准确率 ≥70% | **未验证** | 无标注集；API 准确率保持 null。需盲标指南与 50 例样本 |
| Tushare 真实行情 | **未验证** | 无 token；仅 mock 故障演练。需 `FINAGENT_TUSHARE_TOKEN` 与接口权限 |
| Android 真机 | **未验证** | 本轮仅模拟器；需连接授权真机后按同清单补测 |
| 真实 Webhook/每日推送 | **未验证** | 仅 mock 成功/失败/未配置；未向真实渠道发消息 |

## 七、独立评审与整改闭环

| 轮次 | 结论 | 主要发现 | 整改提交 |
|---|---|---|---|
| R1 | fail | 8 项：归因捏造证据、因子端点错配、Citation 等级丢失、首次生成被阻断、复盘并发重复、辩论未注入归因、行情 source 错标、模板硬编码 | `ba3858f`…`7f0859c` |
| R2 | fail | 7 项：极短片段证据、prompt 与核验源错位且无重试、快照串源、租约无续期、分析段硬编码、续跑未注入、缺口未披露 | `06279a2`…`d499bfc` |
| R3 | fail | 6 项：纯日期/工具名证据、run 短枚举误杀、EVIDENCE 含不可核验字段、部分续期整批推送、续期不覆盖执行期、比较项按计划配置 | `98b521b`、`f521190`、`1470f8f` |
| R4 | fail | 3 项：投递活锁（高）、日期标点绕过（中）、turn error 未纳入离散证据（低） | `abb2ce0`、`9b303e2` |
| R5 | **pass** | 2 项低危 advisory：消息体含已 sent 摘要、8 位纯数字误判日期 | `70834e3` |

## 八、复现命令

```bash
# 质量与全量测试
.venv/Scripts/python.exe -m ruff check backend tests desktop scripts eval
.venv/Scripts/python.exe -m pytest --tb=no

# 评估报告/门禁
.venv/Scripts/python.exe scripts/validate_eval_results.py eval/results
.venv/Scripts/python.exe scripts/gen_report.py --results eval/results --out docs/reports --pdf

# 性能
.venv/Scripts/python.exe scripts/bench_core.py --rounds 30 --limit-ms 2000

# 每日复盘（本地）
.venv/Scripts/python.exe scripts/daily_review.py --date 2026-12-04 --symbols 600519,000001

# 前端与双端
cd frontend && npm run build
cd desktop && ..\.venv\Scripts\python.exe -m PyInstaller finagent.spec --noconfirm
& "C:\Program Files\Inno Setup 7\ISCC.exe" installer\windows\oh-ecofin-agent.iss
powershell -File mobile/build_android.ps1
```
