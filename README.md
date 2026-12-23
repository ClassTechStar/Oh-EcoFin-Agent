# 哦经金智能体 · Oh EcoFin Agent

> **教学演示用途：所有输出不构成任何投资建议，不提供任何形式的投资建议服务。**
> **实盘能力默认关闭**：实盘券商通道（QMT / HTTP 网关）出厂即 `LIVE_ENABLED=0`，本仓库定位为课程教学演示，请勿用于真实资金交易。
> 全栈国产化 A 股投研智能体：国产模型（GLM-5.3-Flash / DeepSeek）+ 国产数据源（AKShare/东财）+ A 股 + 国产新闻源。
> 平台：Windows 桌面端（pywebview）+ Android（Capacitor + Chaquopy 内嵌 Python 后端，**APK 独立运行无需电脑**）+ 浏览器，**一套前端三端可达**。
> 当前版本：**v1.1.6**（[GitHub Release 下载双端安装包](https://github.com/ClassTechStar/Oh-EcoFin-Agent/releases/tag/1.1.6)）。
> 版本口径：`backend/version.py` 的 `APP_VERSION` 是唯一发布版本源，Python 包元数据、`backend.__version__`、报告 manifest 的 `software`、MCP `serverInfo` 与前端 `package.json` 均与其一致；第二轮优化在该基线上开发，未发布新 Release 前安装包链接仍指向已发布的 v1.1.6。

### 五项具体免责声明（置顶）

1. **无持牌资质**：本项目为高校课程教学演示软件，**不是持牌证券投资咨询机构**，不提供任何证券买卖建议、目标价或代客理财服务。
2. **适当性边界**：R1–R5 风险测评与意愿/容量护栏仅用于课堂讨论，不构成对任何真实投资者风险承受能力或产品适配性的认定。
3. **审计留痕**：报告数字须经 G1–G5 证据闸门与 trace 留痕核验；未通过审计的报告禁止导出正式文件，演示结果不得作为真实投研底稿。
4. **授权行情**：公开接口、本地快照与 DEMO 数据可能延迟或缺失；仅使用您有权访问的数据源，DEMO 与快照不冒充实时行情，真实回测不伪造。
5. **本地监管**：不同国家/地区对证券咨询、数据出境、算法推荐与软件分发的监管要求不同，部署与对外使用前的合规责任由使用者按其所在地法律自行确认。

> **架构铁律（InvestRight 口径）**：**LLM 只决定调用哪个确定性工具并解释结果**；业务数字全部由确定性代码计算，附数据集 `sha256` / `result_hash` / `chart spec_hash` 并接受 G1–G5 审计，模型输出绝不直接成为交易指令。

**六段式导航**（新用户按这六段读，30 秒找到要看的章节）：
[快速开始](#快速开始双端安装包推荐) ·
[工作流](#完整使用工作流) ·
[配置](#模型与密钥绑定) ·
[数据](#数据基座m1m3) ·
[红线](#关键红线验收口径) ·
[排障](#故障排查与诊断日志)

| 段落 | 读什么 |
|---|---|
| **快速开始** | 下载双端安装包、填 API Key、三端启动方式 |
| **工作流** | 配置 → 数据 → 对话 → 分析 → 报告 → 审计 的端到端旅程 |
| **配置** | 模型与密钥绑定、厂商预设表（智谱/DeepSeek/Qwen/Moonshot/自定义）、测试连接与健康度检查表 |
| **数据** | 标的目录、数据集快照、只读 SQL、文档入库（PDF/TXT/MD/HTML）与文本抽取块 |
| **红线** | 四条铁律、合规边界、实盘双保险、证据账本与 G1–G5 |
| **排障** | 启动失败、端口占用、缺密钥、诊断包导出与日志定位 |

## 快速开始：双端安装包（推荐）

无需配置 Python/Node 环境，下载即用：

| 文件 | 平台 | 获取方式 |
|---|---|---|
| `OhEcoFinAgent-Setup-1.1.6.exe` | Windows 10/11 (x64) | [Release 下载](https://github.com/ClassTechStar/Oh-EcoFin-Agent/releases/download/1.1.6/OhEcoFinAgent-Setup-1.1.6.exe) |
| `OhEcoFin-Agent-1.1.6.apk` | Android 8.0+ | [Release 下载](https://github.com/ClassTechStar/Oh-EcoFin-Agent/releases/download/1.1.6/OhEcoFin-Agent-1.1.6.apk) |

**Windows 端**：双击安装器（自动装 WebView2 运行时）→ 启动「哦经金智能体」→ 首次进入「设置」页填 API 密钥 → 开始使用。
若启动时后端尚未就绪（如端口被上一个实例占用），窗口先显示「正在启动本地服务…」引导页，就绪后自动进入；后端中途恢复也会自动刷新页面——无需手动重启。

**Android 端**：安装 APK（允许安装未知来源）→ 打开即自动启动内嵌 Python 后端（首次冷启动约 10~40 秒，前端会自动等待）→ 「设置」页填 API 密钥 → 开始使用。**全程无需电脑**；
未填密钥时以 DEMO_MODE（冻结卡带）运行，核心功能（数据分析/图表/演示对话）开箱即用。

**应用内更新（双端）**：启动后自动检查 GitHub Release（`ClassTechStar/Oh-EcoFin-Agent`），有新版本时顶栏出现提醒；
Windows 安装版可一键下载 → SHA-256 校验 → 静默覆盖安装 → 自动重启（需管理员授权）；Android 下载 APK 并校验后拉起系统安装器
（首次需授予「安装未知应用」，系统安装确认不可跳过）。也可在「设置 → 版本与更新」手动检查或打开发布页。

## 完整使用工作流

从零到产出可审计报告的端到端旅程（三端一致，入口为各页面底部导航）：

```text
① 首次配置          ② 数据准备            ③ 投研对话              ④ 数据分析
设置页填 API Key  →  三选一：           →  自然语言提问         →  选数据集 + 分析模块
(AES-256 加密落库)   · DEMO 卡带(免密钥)    (自动路由/问答/         (描述/缺失/相关/趋势/
  ↓                  · 上传 CSV/Excel       多空辩论/智能投顾)       分组/漏斗/A-B 共 7 模块)
  密钥校验通过        · 导入标的目录          ↓ ReAct 状态机执行      ↓
  退出 DEMO_MODE       (FinanceDatabase)     工具取数→辩论→研判      可复现 ECharts 图表
                                              ↓                        ↓
                                              ⑤ 报告导出 ←──────── 加入报告草稿
                                              HTML / Word / Excel
                                              (每块带数据集 sha + 结果哈希)
                                                        ↓
                                              ⑥ 可信审计
                                              证据账本 → G1-G5 闸门 → 缺证据数字阻断
                                              → 一键重跑比对
```

各环节要点：

| 环节 | 操作 | 页面/入口 |
|---|---|---|
| ① 配置密钥 | 「设置」页填 GLM/DeepSeek Key（自动 AES-256-GCM 加密存本地数据库，界面不回显明文）；也可用环境变量 / Windows 凭据管理器（优先级更高）。保存请求失败自动重试 2 次且保留已填草稿；后端断开时顶栏徽章立即转「未连接」，恢复后自动还原。配置后可跑 `scripts/verify_model_bindings.py` 校验路由与模型标识（映射见「模型与密钥绑定」） | 设置 |
| ② 数据准备 | 免密钥演示直接用内置冻结卡带；真实数据上传 CSV/XLSX（生成不可变快照 + manifest，超限/格式错误返回 `code/message/hint` 三段式）；全市场标的目录用 `scripts/import_catalog.py` 导入 | 数据 |
| ③ 投研对话 | 输入如「600519 值得买吗」；系统自动路由到单股分析/对比/辩论； ask_user 风险测评会挂起等待作答；研判结果自动落决策记忆 | 投研对话 |
| ④ 数据分析 | 选数据集 → 选模块 → 填参数（表单自动生成）→ 出图；同一数据集与参数重跑 `result_hash` 一致 | 数据分析 |
| ⑤ 报告导出 | 多次分析加入报告草稿 → 一次生成 HTML/Word/Excel（自包含、可离线打开）；Agent 场景说「帮我生成报告」触发 `report_compose` | 报告 |
| ⑥ 可信审计 | 每个数字强制 `[n]` 编号引用可点验；G1–G5 闸门任一失败报告 `blocked`；「重跑」比对哈希验证可复现性 | 审计 |
| ⑦ 成本守护 | LLM 调用全部落库，日成本超 ¥20（可配）自动熔断；看板实时展示 token/费用 | 成本 |

## 核心功能

| 功能 | 内容 |
|---|---|
| **智能投研** | 单股四维分析 / 2–5 股对比（相关性矩阵）/ 新闻情绪汇总 / **多空辩论式综合研判** / 决策记忆与复盘 |
| **智能投顾** | 对话式风险测评（5 题 ask_user 挂起）→ Markowitz 优化（Ledoit-Wolf）→ 确定性合规审查链 → 有效前沿图 |
| **量化分析** | Backtrader 双均线回测（A 股四规则完整建模）+ Walk-forward 滚动验证 + 多因子 IC 验证 |
| **数据分析** | 数据集导入 → 描述/缺失/相关/趋势/分组/漏斗/A-B 七个确定性模块 → 可复现 ECharts 图表 → PNG/HTML 导出 |
| **报告导出** | 分析/SQL/文本/组合块 → 可复现 report spec → HTML/Word/Excel/PPTX（sha256 一致、PPTX 体积预算），图表与数字均带数据集 sha 和结果哈希 |
| **可信审计** | 证据账本 + 数字抽取/比对 + G1–G5 闸门 + 重跑对比；缺证据报告与收益承诺违规均阻断 |

### 五层框架（数据源 → 数据工程 → 模型/LLM → 任务 → 应用）

```mermaid
flowchart LR
  subgraph L1["① 数据源"]
    S1["公开行情 / 财经新闻<br/>AKShare·东财·同花顺·Tushare"]
    S2["本地文档 / 不可变快照<br/>Parquet·JSON·SQLite"]
    S3["DEMO 冻结卡带<br/>零密钥课堂演示"]
  end
  subgraph L2["② 数据工程"]
    E1["标的目录 / 质检 / 降级链<br/>在线→快照→DEMO"]
    E2["文本层抽取 / 证据账本 confirmed<br/>purged CV / 场景切分"]
  end
  subgraph L3["③ 模型 / LLM"]
    M1["云厂商预设 5 家<br/>确定性规则基线先行"]
    M2["规则→AI 复核 / ReAct 工具选择<br/>LLM 只选工具并解释"]
  end
  subgraph L4["④ 任务"]
    T1["投研对话 · 多空辩论 · 情绪基准"]
    T2["投顾测评 · 优化器族 · 合规四项"]
    T3["Alpha158 · IC 衰减 · qrun 工作流"]
  end
  subgraph L5["⑤ 应用"]
    A1["Vue 3 三端工作台<br/>浏览器 / pywebview / Android"]
    A2["报告 HTML/Word/Excel/PPTX<br/>G1–G5 · trace 审计导出"]
  end
  L1 --> L2 --> L3 --> L4 --> L5
```

> 可编辑架构图：[docs/architecture.mmd](docs/architecture.mmd) · 离线 HTML 预览：[docs/architecture.html](docs/architecture.html) · 设计说明：[docs/DESIGN.md](docs/DESIGN.md)

## 深度优化新增能力（v1.1.6+）

| 能力 | 入口 | 要点 |
|---|---|---|
| **厂商预设 + 测试连接** | 设置页「模型与连接」；`GET /api/llm/presets` · `POST /api/llm/test` · `PUT /api/llm/config` | 智谱 / DeepSeek / Qwen / Moonshot / 自定义 OpenAI 兼容；换预设不改密钥名（`glm_key`/`deepseek_key` 兼容旧库）；测试连接返回模型名与延迟，失败给 `code/message/hint` |
| **健康度检查表** | 设置页顶部；`GET /api/health/checks`；`python scripts/health.py` | 声明式 5 项（key.primary / snapshot.fresh / evidence.ledger / cost.headroom / mcp.available），每项一句话现状 + 一句话「怎么修」；CI 同表冒烟 |
| **文档入库** | 「数据 → 文档」；`POST /api/documents` · `POST /api/documents/text`；Android 分享（`ACTION_SEND`/`SEND_MULTIPLE`）、桌面拖拽/粘贴 | PDF/TXT/MD/HTML → 不可变快照 + manifest + sha256；PDF 只走文本层，扫描件明确拒绝（不做 OCR） |
| **文本抽取块** | 「数据 → 抽取预览」；`POST /api/extraction/{doc_id}/extract` · `POST /api/extraction/{doc_id}/approve` | LLM 严格 JSON → 规则校验（quote 逐字可定位、value 在 quote 内、去重、≤20、禁语）→ 预览（编辑/删除/重抽）→ 收录到报告草稿；零条不可收录 |
| **报告 extraction 块** | 草稿生成报告；`POST /api/reports` | 新块类型 `extraction`；导出 HTML/Word/Excel 附「文档名 + 页 + sha」引用；审计区分「数字来自工具 / 文本来自文档」 |
| **逐步确认 + 成本预览** | 对话页底部「逐步确认」开关；`POST /api/chat/step` · `GET /api/cost/preview` | 每轮工具结束后暂停，展示工具调用/来源摘要/成本累计；「继续」或「停止并出阶段小结」 |
| **视图保活 + 错误边界** | 前端 `App.vue` / `main.ts` | 访问过的视图进 `<KeepAlive>`（Chat 由模块级会话 store 兜底）；渲染错误 / `window.onerror` / `unhandledrejection` → 兜底页（错误文本 + 重试 + 导出诊断包） |
| **结算日历** | 「决策记忆 → 结算日历」；`GET /api/decisions/calendar` | 格 = 交易日，标 T+N 到期数；到期未结算 / 已结算盈亏着色；到期前一日顶部提醒；月度复盘完成率勋章默认关、不排行 |
| **SQL 修正回路** | `POST /api/query/assist` | 规则先（只读单句 / 表白名单 / 行数上限）→ 可选 AI 修正一次 → 展示 unified diff；接口只出候选不执行，确认后走 `POST /api/query` |
| **MCP 只读数据面** | `scripts/mcp_server.py` | 暴露 10 个只读工具（新增 `documents_list`）；抽取写入与任何密钥不暴露 |

<!-- round2-s1-bands:start -->
### 第二轮 S1：适当性与容量护栏（意愿 ≠ 容量）

- **公式**：`容量分 = min(应急月数/6, 1)×45 + min(盈余率, 0.5)/0.5×35 + min(投入比/0.25, 1)×20`；`<40 Limited` / `<70 Resilient` / `≥70 Strong`；投入比 = 计划月投入 / 月收入，盈余率 = `max(0, 收入-支出)/收入`。
- **封顶规则**：容量 `Limited` 且意愿非保守 → 保守；容量 `Resilient` 且意愿激进 → 平衡；容量输入不全返回 `unknown`（标注“未评估”、不封顶）。
- **意愿题口径**：应急资金移出意愿分；新链路使用 5 道纯意愿题（5–25 分），旧 `/api/advisor/assess` `answers`（q1–q5）请求保留旧 `score/level` 兼容字段，同时返回新校准意愿带与护栏结果。
- **边填边算**：投顾页表单 `input` 事件防抖触发只读评估（`persist: false` 默认不落库）；只有点击「保存并采用档位」（`persist: true`）才写入 `advisor_profiles`。

**分带校准参数**（来源 `backend/quant/risk_bands.json`）：方法 `Beta(2.5,2.5) 模拟 5 道纯意愿题潜在倾向并按等宽五档映射为 1–5 分（总分 5–25），按 20000 份模拟总分的精确 1/3、2/3 经验分位数切分保守/平衡/激进三带`；`n_samples=20000`，`seed=42`，`target_split=[0.33, 0.67]`；切点 `conservative_upper=14.0`、`balanced_upper=16.0`（`score < t1` 保守、`score < t2` 平衡、其余激进）。

| 档位 / 意愿带 | 映射系列 | 参考人群占比 |
|---|---|---:|
| R1 | 旧手写五档映射 | 0.245% |
| R2 | 旧手写五档映射 | 14.340% |
| R3 | 旧手写五档映射 | 70.695% |
| R4 | 旧手写五档映射 | 14.540% |
| R5 | 旧手写五档映射 | 0.180% |
| 保守 | Beta 校准三带 | 26.645% |
| 平衡 | Beta 校准三带 | 31.340% |
| 激进 | Beta 校准三带 | 42.015% |

**分布对比结论**：旧映射峰值 `R3` 占比 70.695%，校准后峰值 `激进` 占比 42.015%，峰值集中度下降 **28.68 个百分点**。

> 校准边界：Beta 参考人群是分位校准工具，不是真实投资者分布，不得外推为人口统计事实。
> 离散同分说明：5 道 1–5 分题的总分为离散整数，在精确分位数恰为整数（如 14.0/16.0）时存在同分点质量，无法被整数阈值等分成三个精确 33.33%；本文件保留真实分位切点并如实记录离散落带占比。

**RESULTS 式执行状态**（InvestRight 风格；S1 均为确定性离线计算，无 LLM 依赖指标）：

| 验证项 | 执行状态 | 实测口径 / 证据位置 |
|---|---|---|
| 容量公式、40/70 边界、5月29天跨带、零支出/零收入与 unknown 金样 | 已实现已执行 | `tests/test_capacity.py`（离线 pytest 实测） |
| Beta(2.5,2.5) n=20000 seed=42 校准与 JSON 字节级复现 | 已实现已执行 | `python scripts/calibrate_bands.py --check` |
| 边填边算不落库、显式保存落库、旧 API 兼容与 NaN 422 净化 | 已实现已执行 | `tests/test_advisor_capacity_api.py`（FastAPI TestClient） |
<!-- round2-s1-bands:end -->

### 第二轮 S7：金融 NLP 与数据源降级（情绪小基准 / 周度演示卡 / 三档降级）

- **情绪小基准（词典基线 → 模型）**：`eval/sentiment_samples.json` 为 100 条真实公开中文财经新闻经过去标识（去 URL/邮箱/电话/作者与编辑署名、剔除个人隐私话题）的小样本，标签由双独立规则审阅器等价复核生成（分歧与转折歧义显式 `neutral`；为确定性规则协议标注，非外部真人众包）。`python scripts/run_sentiment_benchmark.py --offline` 输出固定词典基线（`executed=true`，实测一致率 0.94）与预留模型打分（`executed=false`，原因 `needs your API key`）。**边界**：金样即评测集，词典与标签规则固定版本、不根据这 100 条调参；重新抓取样本用 `python scripts/build_sentiment_sample.py`（httpx `trust_env=False`、超时与字节上限，抓取失败非零退出绝不伪造公开样本）。
- **周度演示卡（FinGPT Forecaster 四输入契约）**：`POST /api/analysis/weekly-demo` 入参 `ticker`（1–12 位字母数字，拒绝路径/命令注入字符）、`prediction_date`（真实 `YYYY-MM-DD`）、`lookback_weeks`（整数 1–52）、`include_fundamentals`（布尔）。默认走本地快照或确定性演示数据，零密钥无网返回 200，顶部固定红字 **「教学演示，不构成预测」**，输出基于周线动量/波动率/均线的「倾向（非预测）」与数据 `as_of`。
- **FinGPT 市场差异明说**：FinGPT Forecaster 主要训练与评测于**美股**数据（T+0、无个股统一涨跌停、做空与财报披露制度不同），迁移 A 股必须换数据并重新校准/微调。A 股实行 **T+1**（当日买入次日方可卖出）与**涨跌幅限制**（主板一般 ±10%、创业板/科创板 ±20%、ST ±5%、北交所 30%，新股初期另有规则），还存在涨跌停无法成交与集合竞价差异。本项目周度演示卡**不调用 FinGPT 预训练权重**，仅用本地周线统计规则，绝不输出买卖指令。
- **三档数据源降级表（前端「数据」页可见）**：`GET /api/data/source-degradation?ticker=600519` 按 **第 1 档在线行情源（AKShare / 东方财富 / 同花顺，三家任一可用即命中第 1 档、不越级降级）→ 第 2 档最近不可变快照 → 第 3 档 DEMO 演示数据** 逐级降级。响应给出每档 `available`/`hit`/`reason`/`as_of`/`checked_at` 与当前 `source`，前端渲染状态表与当前生效档。`as_of` 恒为数据自身时间戳，不拿墙钟时间冒充实时。
- **诚实边界（缺数据库声明）**：**无真实数据库/快照时仅 DEMO 可跑，真实回测不伪造。** DEMO 序列为确定性合成数据并强制 `is_demo=true`、降级标识与 `as_of` 展示，不能当作真实行情回测或收益证明。
- **快照导入与每日数据时效更新**：
  - 导入本地 CSV/JSON：`python scripts/update_market_snapshot.py --import-file your_bars.csv --symbol 600519`（写入内容寻址不可变 JSON 快照，SHA256 相同幂等，附带数据健康红黄绿元数据）；
  - 查询每日时效（可挂 Windows 计划任务 / cron 每日定时执行）：`python scripts/update_market_snapshot.py --daily-status --json`，输出 `as_of`、`age_days`、`updated_today`、`is_stale`、`next_due_date`、`freshness_label`；`--demo-snapshot` 会明确写入 `source="demo_snapshot"`，绝不冒充真实库更新。

#### 社区 MCP 数据工具目录（FinGPT 清单风格；除第一项外均为外部服务、非内置能力）

本项目自身（`scripts/mcp_server.py`）是 **MCP 服务端**，固定只暴露 **10 个只读工具**（`catalog_search`、`dataset_list`、`dataset_profile`、`analysis_modules`、`analysis_run`、`sql_query`、`report_get`、`report_verify`、`decisions_get`、`documents_list`），`OPEN_WORLD_TOOLS` 恒为空，不暴露交易/写库/密钥读取。下方社区目录供课堂选型参考，**列出某社区工具不代表本项目内置或背书它**；接入前务必自行核验其只读声明、许可证与密钥保管。

| 工具 / 服务器名称 | 用途 | 只读或写入 | 是否需要密钥 | 与本项目关系 |
|---|---|---|---|---|
| `oh-ecofin-agent`（本仓库 `scripts/mcp_server.py`） | 查询本地标的目录、数据集画像、只读 SQL/分析、报告核验、决策与文档列表 | **只读（内置白名单 10 个工具）** | **否**（本地只读运行） | **本项目内置 MCP 服务端**；配置入口 `GET /api/mcp/connection` |
| 社区 `akshare-mcp` 类财经数据服务 | A 股行情、指数与宏观指标查询（封装 AKShare 公共接口） | 只读（取决于第三方实现，需自行核验） | 通常**否**（公共接口有频率限制） | 社区外部服务，**非内置**；可作为外部只读 MCP 课堂演示对象（需自行安装并配置启动命令） |
| Yahoo Finance 社区 MCP（如 `yfinance` 封装类） | 美股/港股报价、历史 K 线与财务摘要 | 通常只读（以具体仓库声明为准） | 通常**否**（非官方公开接口可能限流） | 社区外部服务，**非内置**；偏美股数据，A 股需换源（见上方 FinGPT 市场差异说明） |
| Tushare 数据 MCP / 社区封装 | A 股日线、财务报表、交易日历 | 只读 | **需要 Tushare Token（密钥）** | 社区外部服务，**非内置**；本项目另有可选 `tushare_token` 配置项与 `TushareSource`（见数据基座），Token 不得写入 README 或提交库 |
| 同花顺 Financial-API MCP / 客户端接入 | A 股实时/财务只读接口调用 | 只读分组工具 | **需要 API Key（密钥）** | **非独立内置 MCP 服务**；本项目以 `hithink` Provider 与可选工具接入（默认关闭，见「同花顺金融数据接入」） |
| `@modelcontextprotocol/server-postgres`（官方参考实现） | 连接 PostgreSQL 查询库表结构与行数据 | **只读模式（需以只读连接串/权限启动）** | **需要数据库连接串凭据** | 官方社区参考外部服务，**非内置**；课堂演示建议仅连只读副本库 |
| `@modelcontextprotocol/server-filesystem`（官方参考实现） | 本地目录文件读取与写入 | **含写入工具（非纯只读！）** | 否（需本机路径权限） | 社区参考外部服务，**非内置、不推荐课堂只读接入**；本项目监督器会拦截 `readOnlyHint=false` 的工具 |
| `@modelcontextprotocol/server-brave-search`（官方参考实现） | 网页检索补充新闻/公开资料 | 只读 | **需要 Brave Search API Key** | 社区参考外部服务，**非内置**；搜索文本同样属于不可信外部输入，需防提示注入 |

> 提示：任何外部 MCP 工具的描述与返回内容都可能包含提示注入文本，必须按**不可信输入**处理，不能直接拼进系统提示充当指令。
> 本地技能清单 [marketplace.json](marketplace.json) 与 [skills/ohecofin/.claude-plugin/plugin.json](skills/ohecofin/.claude-plugin/plugin.json) 仅用于本地格式校验，**未上架公共市场**，不含远程脚本自动执行或外部命令下载。

#### 多数据源支持表（对照 FinRL 数据源表形式）

| 数据源 | 市场 / 数据类型 | 是否需密钥 | 获取方式 / 代理与超时约束 | 在降级链中的位置 | 当前状态 |
|---|---|---|---|---|---|
| 东方财富公开行情接口 | A 股日 K / 行情 K 线 | 否（公开接口） | httpx `trust_env=False`（禁代理）、超时 ≤2.5s、响应 ≤2MB | **第 1 档在线源**（三家并发探测之一） | 已实现（`backend/data/degradation.py`）；另在 `AkshareProvider` 支持东财→新浪快照源切换 |
| AKShare（包内封装东财/新浪等） | A 股日线与快照 | 否（公共接口） | 环境安装了 `akshare` 时调用，未安装如实报不可用原因 | **第 1 档在线源**（优先探测位） | 适配器已实现（`backend/data/providers/akshare_provider.py`）；未安装时明确标不可用，不静默假装成功 |
| 同花顺 Financial-API | A 股行情 / 财务分组只读接口 | **是（API Key）** | 默认关闭；开启后走既有客户端超时与缓存 | **第 1 档在线源**（第三顺位，未配置 Key 如实报不可用） | Provider 已实现（`backend/integrations/hithink/`）；无 Key 环境未执行真实调用 |
| 新浪财经公开行情接口 | A 股全市场快照（东财快照备用源） | 否 | `AkshareProvider` 内东财快照失败 3 次降级切换 | 快照层备用在线源（含在 `AkshareProvider` 快照内） | 已实现（`backend/data/providers/akshare_provider.py`） |
| Tushare | A 股日线/基本面补充 | **是（Tushare Token）** | 未配置 Token 直接跳过，不发匿名请求 | 可选补充源（不单独突破三档顺序） | 可选已实现（`backend/data/providers/tushare_source.py`） |
| 本地不可变快照库（Parquet / JSON） | 已落盘的标的日线 / 数据集快照 | 否 | 内容寻址 SHA256 只增不改，`as_of` 记录数据时点 | **第 2 档本地不可变快照**（在线源全挂时命中） | 已实现（`DatasetService` Parquet 与 `LocalSnapshotStore` JSON） |
| DEMO 冻结卡带 / 确定性合成数据 | 课堂演示标的 K 线与快照 | 否 | 零网络零密钥本地生成，强制 `is_demo` / 降级标识 | **第 3 档 DEMO 演示数据**（保底） | 已实现（`OfflineProvider` 与 `demo_daily_bars`）；**不用于伪造真实回测** |

#### 外部 MCP 客户端启动监督器（故障隔离与只读安全）

- `backend/mcp/supervisor.py` 的 `ExternalMcpSupervisor` 是**外部只读 MCP 客户端监督器**（不是本服务的 MCP 服务端）：默认配置为空，不自动拉起任何子进程。可用配置项 `name/command/args/startup_timeout/call_timeout/allowed_tools/enabled` 显式声明外部 server（也可用环境变量 `FINAGENT_EXTERNAL_MCP_JSON` 提供 JSON 数组）。
- **安全红线**：stdio 子进程只使用参数数组（`args` 必须是字符串数组，字符串命令拼接会被直接拒绝）且绝不使用 shell；超时范围限制在 0.2–30 秒；外部 server 数量上限 8、全局并发调用上限 8；重连退避封顶且最大尝试次数 ≤5，绝不无限重连。
- **故障隔离**：单个外部 server 启动抛错或握手超时只记录 `failed` / `timeout` 状态并跳过，其他 server 正常握手，主应用正常启动。`readOnlyHint=false` 的外部工具禁止通过监督器调用；外部工具描述经去控制字符与 200 字截断并标记 `untrusted=true`，只作展示元数据，绝不拼入系统提示。
- **状态只读查询**：`GET /api/mcp/supervisor` 返回监督器状态与内置 10 只读工具清单，`GET /api/mcp/connection` 响应的 `external_supervisor` 字段同步展示该状态。外部工具始终以 `ext:<server>:<tool>` 命名空间隔离，**不会混入**本服务 `READONLY_TOOLS`。

## 数据基座（M1–M3）

| 层 | 能力 | 入口 |
|---|---|---|
| 标的目录 | FinanceDatabase 30 万+ 标的版本化快照，按代码/名称/行业/交易所检索 | `python scripts/import_catalog.py --source <FinanceDatabase 根目录>`；`GET /api/catalog/search` |
| 数据集 | CSV/Excel/Parquet → 不可变 Parquet 快照 + manifest（sha256/行/列/schema） | `python scripts/import_dataset.py --path <文件>`；`POST /api/datasets`；`GET /api/datasets/{id}/profile` |
| 查询 | DuckDB 只读 + SQL Guard（仅 SELECT/WITH）+ 行数/超时限制 + 查询审计 | `POST /api/query`；`GET /api/query/audit` |

Agent 工具面同步新增：`catalog_search` / `dataset_list` / `dataset_profile` / `sql_query`。

## 同花顺金融数据（Financial-API）接入

可选接入同花顺官方金融数据（`https://fuyao.aicubes.cn`），补足定向行情、财务、估值、基金、期货期权与特色数据。默认关闭；开启后注册 6 个只读工具，**不替换** AKShare 全市场快照主链路。

```dotenv
FINAGENT_HITHINK__ENABLED=1
HITHINK_FINANCE_API_KEY=<your-api-key>
```

- 工具：`hithink_market` / `hithink_financials` / `hithink_fund` / `hithink_derivatives` / `hithink_special` / `hithink_news`；
- `get_quote` 仅对本地快照缺失的标的做定向兜底；`get_financial` 在主 Provider 失败/为空时兜底，结果标注来源；
- 客户端保留上游 113 个业务函数，Provider 提供定向日线/财务/估值；
- 全市场快照明确不支持，继续走 AKShare/东财；
- Key 支持环境变量、keyring、`.env`、`%APPDATA%\hithink-finance\credentials.env`，也可在「设置 → API 密钥」中加密保存。

模块说明、工具 action、调用示例与测试命令见 [Financial-API 接入文档](docs/integration/financial-api-hithink.md)。

## 分析工作台（M4）

- 七个内置模块：描述统计 / 缺失分析 / 相关性 / 趋势 / 分组聚合 / 漏斗 / A-B 测试；
- 图表是**纯 JSON 的 ECharts option**，与 `result_hash`、`chart.spec_hash` 一起返回，同一数据集与参数重跑哈希一致；
- 前端「数据分析」页支持数据集选择、参数表单、结果表、图表与 **PNG/HTML 导出自包含**（HTML 内嵌 PNG，无外部 CDN）；
- API：`GET /api/analysis/modules`、`POST /api/analysis/run`；Agent 工具：`analysis_modules`、`analysis_run`。

## 报告与导出（M5）

- 报告由分析/SQL/文本块组成；服务端**重新执行**分析/SQL 并记录每块的数据集版本、sha256、`result_hash`、图表 `spec_hash`；
- `POST /api/reports` 一次生成 report spec + HTML + Word + Excel；`GET /api/reports`、`GET /api/reports/{id}`、`GET /api/reports/{id}/export/{html|docx|xlsx}`；
- 三种格式（HTML/Word/Excel）并行渲染（图表 PNG 仍串行，matplotlib 非线程安全），同一 spec 的产出与串行一致（html 逐字节、docx/xlsx 成员内容哈希）；
- HTML 为单文件（内嵌 PNG 图表，无外部 CDN）；Word 嵌入 PNG；Excel 使用原生图表与条件格式，均可离线打开；
- 前端「数据分析」页可将多次分析加入报告草稿并生成；「报告」页集中下载三种格式；
- Agent 工具：`report_compose`（仅在用户明确要求生成/导出报告时调用）。

## Agent 编排（M6）

- 显式状态机：`planning → acting → observing → planning … → synthesizing → done`，ask_user 挂起为 `waiting_user`，异常/预算耗尽为 `failed`；
- **一次 run 恰一个 `done` 终态事件**；`error`/`budget` 只是过程告警，前端以 `done` 收口；
- ToolRegistry 增加副作用元数据（`none/session/workspace/external`）与显式授权要求：`submit_paper_order`、`report_compose` 只有在用户消息含明确交易/报告意图时才执行，被拦截的调用不执行、不自动重试；
- 上下文预算两级压缩：先压缩工具结果（表格/列表截断、只留哈希与摘要），再丢弃最老对话单元；仍超预算则确定性收尾（`stop_reason=context_budget`）；
- 原始工具参数/结果落 `tool_calls` 表（上下文压缩只影响模型输入）；`/api/runs` 与 `agent_runs` 表记录 run_id、状态、停止原因、轮次、工具错误、token/成本，为 M7 证据与重跑提供基础；
- 工具失败通过 `tool_call.error`、`tool_stats.errors` 与 `done` 三处可见；Mock LLM 可完整回归。

## 可信审计（M7）

- **证据账本**：分析/SQL 表格的每个数值单元格、分析结果数值标量、图表 spec 都登记为 evidence（来源/定位/摘录/value_hash/value_num）；
- **数字抽取**：支持百分比、千分位、万/亿/千；屏蔽日期、时间、股票代码、年份、列表序号与 HTML 脚本；
- **质量闸门**：G1_SOURCE / G2_EVIDENCE / G3_NUMBERS / G4_CHART / G5_MANIFEST，任一失败即 `blocked`；
- **缺证据阻断**：报告数字（如 99999）找不到证据时，报告保存为 `blocked`，不生成 HTML/Word/Excel；
- **run manifest 与重跑**：报告内置 manifest（数据集 sha、块 result_hash/chart_spec_hash/sql_hash）；`POST /api/reports/{id}/rerun` 重跑并比较 spec_hash/哈希；
- API：`GET /api/audit/reports`、`GET /api/audit/reports/{id}`；前端「审计」页可查看闸门、缺证据数字、证据样例并触发重跑。

## 前端工作台（M8）

- 页面：投研对话 / 数据分析 / 数据（数据集 + 标的目录）/ 报告 / 审计（报告审计 + 运行记录）/ 交易 / 投顾 / 成本 / 决策 / 设置；
- 全链路：上传数据集 → 运行分析 → 图表 → 加入报告草稿 → HTML/Word/Excel → 审计与重跑；
- SSE：`Last-Event-ID` 断线重连，ChatView 在流中断后自动 `resume`（最多 3 次）并续接事件；
- 响应式：桌面左侧 dock 导航；移动端底部导航横向滚动，窄屏卡片/表格自动换行或横向滚动；
- 构建预算：首屏 JS/CSS gzip < 300KB（ECharts/lightweight-charts 按需异步 chunk）。

## 扩展与交付（M9）

- **容器化**：`Dockerfile` 多阶段构建（Node 20 构建前端 → Python 3.12 运行时），`docker compose up -d --build` 后访问 `http://127.0.0.1:8765`；数据卷 `./data:/app/data`，健康检查打 `/api/health`；
- **备份/恢复**：`python scripts/backup.py` 生成含 SQLite 一致性快照、catalog/datasets/reports 与 sha256 manifest 的 zip；`python scripts/restore.py <zip> <目标目录>` 默认写入新目录，校验路径穿越/哈希，`--force` 才覆盖；`--verify-only` 只验包；
- **许可证扫描**：`python scripts/check_licenses.py` 输出 allowed/review/exception/conflict；GPL 依赖（backtrader/ecos）进入显式例外清单，CI 以 conflict 为失败门禁；
- **性能基准**：`python scripts/bench_core.py --rounds 30 --limit-ms 2000` 用 5 万行数据集与 2 万目录记录测核心接口 P50/P95，结果落 JSON 便于答辩留档；报告组合（三格式并行渲染）目标 P95 <800ms；
- **代码结构与复杂度预算**：`python scripts/code_metrics.py --compare main..HEAD` 列出两提交间新增/删除/恶化/改善的函数，PR 描述请附上该摘要并说明是否触碰基线；`python scripts/verify_complexity_budget.py` 守护复杂度 ≤20 / 嵌套 ≤4 / 跨度 ≤120，存量超预算函数登记在 `docs/optimization/complexity_baseline.json` 且只允许缩小（拆分后运行 `--update` 收缩），CI 以同一脚本为失败门禁；
- **CI 路径过滤与标签门控**：`ci.yml` 先按路径分流（backend/frontend/mobile/desktop/docs-only），`ruff` 为硬门禁；Android 构建、Windows 安装包与 `bench.yml` 需 PR 带 `run-ci` 标签才批准，**新提交需重打标签**（详见 `CONTRIBUTING.md`）；
- **场景化配置**：`backend/scenarios.py` 提供课堂演示 / 个人研究 / 离线无网 / 低端 Android / 合规审查五种 `ScenarioProfile`，`python scripts/verify_scenarios.py` 跑五场景金样与合规词汇门禁；
- **评测协议**：确定性指标（准确率/引用覆盖率/成本/轮数/null 率）在 `eval/metrics.py` 仓内计算，`eval/results/meta.json` 带 `protocol_version`；LLM 可读性 rubric 只在宿主 `scripts/host_llm_rubric.py` 运行，不进 CI；
- **提示注入与实盘双保险**：外部/入库文本标 `untrusted_ingest`（引用不等于指令）；实盘启用需设置页二次确认 + 配置文件 HMAC 签名，缺任一条件保持关闭，MCP 永不暴露实盘；
- **UI 与体积门禁**：`python scripts/verify_ui_iron_law.py` 检查图标操作有名称/用途与高对比 WCAG AA；`scripts/verify_apk.py` 带 APK 体积预算（`mobile/apk-size-budget.json`）；`python scripts/north_star_report.py` 汇总北极星七项指标（未采集项显式标注，不填 0）；
- **MCP 适配**：`python scripts/mcp_server.py` 以 stdio JSON-RPC 暴露只读工具（目录检索/数据集列表与画像/分析模块/SQL），不启动 LLM、不暴露密钥。

## 自由代码隔离沙箱（P3）

自由 Python 默认关闭（`sandbox.enabled: false`）。开启后：

- 每次运行由独立 `python -I backend/sandbox/worker.py` 子进程执行，不与 API 进程共享内存与密钥；
- 环境变量按白名单重建（不继承 `FINAGENT_*`）；Windows 用 Job Object 限制进程内存/进程数，POSIX 用 `resource.setrlimit` 限制内存/CPU/文件大小；
- 用户代码只能拿到 `datasets`（只读 DataFrame 字典）、`pd`/`np` 与 `save_output(filename, content)`，最终结论赋给 `result`；
- AST 仅作防御层：拒绝 `os/socket/subprocess/open/read_csv/to_csv/__class__` 与路径字符串；worker 内再用安全 builtins 与导入白名单兜底；
- 超时终止 worker，stdout/stderr/输出文件数/总量均有限额；每次运行的启停、退出码、耗时、峰值内存、代码哈希与输出清单落 `sandbox_runs` 表；
- API：`GET /api/sandbox/status`、`POST /api/sandbox/run`、`GET /api/sandbox/runs`、`GET /api/sandbox/runs/{id}`、`GET /api/sandbox/runs/{id}/files/{name}`；Agent 工具 `run_sandbox_code` 仅在用户消息含明确代码意图时放行；
- **残余风险**：Windows 进程级无法真正断网；如需强隔离，请把 worker 放入独立容器/虚拟机，或在部署层关闭该功能。

## 四条铁律

1. **数据必须来自工具**——模型凭记忆报数即幻觉（消融 C 组量化验证）；
2. **每个数字可溯源**——报告数字强制 `[n]` 编号引用，前端可点验，幻觉率自动度量；
3. **重大决策需辩论**——分析师 → 多/空研究员 → 风控经理 → 综合（TradingAgents 课程级复现）；
4. **决策有记忆有反思**——研判落库，T+N 自动结算生成 ≤80 字教训，注入后续分析。

## 模型与密钥绑定

两个 tier 各自绑定「模型 id + base_url + 密钥名」，唯一来源是 `LLMConfig.bindings()`
（`backend/config.py`，可被 `config.yaml` 的 `llm.*` 或环境变量覆盖）：

| tier | 展示名 | API 模型 id | base_url | 绑定密钥名 |
|---|---|---|---|---|
| `primary` | GLM-5.3-Flash | `glm-5.3-flash` | `https://open.bigmodel.cn/api/paas/v4` | `glm_key` |
| `economy` | DeepSeek-V4.1-Flash | `deepseek-flash` | `https://api.deepseek.com/v1` | `deepseek_key` |

### Cloud LLM Providers（由 `backend/engine/presets.py` 自动生成，行数与预设数一致）

<!-- cloud-llm-providers:start -->
| 预设 id | 展示名 | base_url | 模型清单 | 密钥获取入口 |
|---|---|---|---|---|
| `zhipu` | 智谱 GLM | https://open.bigmodel.cn/api/paas/v4 | `glm-5.3-flash` | https://open.bigmodel.cn/usercenter/apikeys |
| `deepseek` | DeepSeek | https://api.deepseek.com/v1 | `deepseek-flash` | https://platform.deepseek.com/api_keys |
| `qwen` | Qwen（百炼兼容模式） | https://dashscope.aliyuncs.com/compatible-mode/v1 | `qwen-turbo`, `qwen-plus` | https://bailian.console.aliyun.com/ |
| `moonshot` | Moonshot | https://api.moonshot.cn/v1 | `moonshot-v1-8k` | https://platform.moonshot.cn/console/api-keys |
| `custom` | 自定义（OpenAI 兼容） | —（自定义填写） | —（自定义填写） | —（自定义填写） |
<!-- cloud-llm-providers:end -->

### Open-Source Base Model 参考表（仅选型参考，未接入、未执行本地推理）

| 模型家族 | 参考规格 | 许可/部署提示 | 本项目状态 |
|---|---|---|---|
| Qwen2.5 / Qwen3 系列 | 7B–32B Instruct | 需自行核对模型许可与显存 | 仅参考，**未接入、未评测** |
| GLM-4 / GLM-4.5 系列开源权重 | 9B–32B Chat | 需自行核对商用条款 | 仅参考，**未接入、未评测** |
| DeepSeek-R1-Distill 系列 | 7B–14B | 蒸馏权重，推理资源要求高 | 仅参考，**未接入、未评测** |
| Llama 3.1 Instruct | 8B | 许可含使用限制条款 | 仅参考，**未接入、未评测** |

> 上表不构成本项目已支持本地模型推理的承诺；当前仅通过 OpenAI 兼容云 API 接入上方可用的 5 家预设，无密钥环境走确定性规则基线与 DEMO。

> DeepSeek 侧 `DeepSeek-V4.1-Flash` 的 API 模型 id 是 `deepseek-flash`
> （`GET https://api.deepseek.com/models` 可查）；请求必须用 id，展示名仅用于界面与说明。

**密钥读取优先级**：`FINAGENT_GLM_KEY` / `FINAGENT_DEEPSEEK_KEY` 环境变量 → keyring
（服务名 `oh-ecofin-agent`）→ 项目根 `.env` → 设置页 AES-256-GCM 加密库。

**三种运行形态各有独立加密库（互不自动同步）**：

| 形态 | 数据目录 | 配置方式 |
|---|---|---|
| 源码运行 / 浏览器 | `<仓库>/data/`（gitignore） | 设置页填写，或环境变量 / `.env` |
| Windows 安装版 | `%LOCALAPPDATA%\OhEcoFinAgent\data\` | 设置页填写；或从仓库加密库同步（各自 `keys/master.key` 独立，需解密后重新加密写入） |
| Android APK（内嵌后端） | 应用私有目录 | 设置页填写 |

**调整或新增模型关联**（只改配置，网关/密钥加载/接口自动派生）：

1. 修改 `backend/config.py` 的 `LLMConfig`（或在 `config.yaml` 覆盖 `llm.primary_*` /
   `llm.economy_*`）：`model`、`base_url`、`key_name`；
2. 按 `key_name` 配置密钥：环境变量 `FINAGENT_<KEY_NAME 大写>`、keyring、`.env` 或设置页；
3. 自检 + 查看生效映射：

```bash
.\.venv\Scripts\python.exe scripts\verify_model_bindings.py   # 真实调用校验（需密钥）
curl http://127.0.0.1:8765/api/llm/bindings                    # 只读映射（不含明文）
```

`verify` 分别校验：① 两个 tier 的请求路由到对应模型实例；② 服务端回显 `model`
与配置 id 一致；③ 模型不可用时抛 `RecoverableLLMError`，提示含 `tier=model @ base_url`
与提供商原始错误（把 `llm.economy_model` 改成不存在的 id 即可复现）。

## 开发者工作流：从源码到发布

### 1) 源码运行（五分钟复现）

```bash
# 0) 前置：Python 3.12（>=3.12,<3.13）+ Node 20+
cd Oh-EcoFin-Agent

# 1) 后端依赖（版本锁死）
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

# 2) 前端构建
cd frontend
npm ci --no-audit --no-fund
npm run build
cd ..

# 3) 密钥（三级任一：环境变量 > Windows 凭据管理器 > .env）
copy .env.example .env
# 在 .env 填入 FINAGENT_GLM_KEY / FINAGENT_DEEPSEEK_KEY（或用 keyring：
# 服务名 oh-ecofin-agent，字段 glm_key / deepseek_key / bocha_key）

# 4) 启动
.\.venv\Scripts\python.exe -m backend.app
# → 浏览器打开 http://127.0.0.1:8765
#   桌面壳：.\.venv\Scripts\python.exe desktop\main.py
#   模型绑定自检（可选，需已配密钥）：python scripts\verify_model_bindings.py

# 5) 测试（CI 同款：零密钥零成本卡带回放）
#    Android 兼容层子进程测试需独立的 pydantic v1（目录不入库；缺失会明确报错）
.\.venv\Scripts\python.exe -m pip install --target .android-test-libs pydantic==1.10.19
.\.venv\Scripts\python.exe -m pytest --tb=no
.\.venv\Scripts\python.exe -m ruff check backend tests desktop scripts eval

# 5.1) 评估器管线自检（零密钥、零联网；产物带 mode=mock 标注）
.\.venv\Scripts\python.exe eval\run_ablation.py --mock --repeat 1 --out eval\results

# 6) 端到端联调验证（真实启动服务：静态托管/会话/SSE 协议/成本看板）
.\.venv\Scripts\python.exe scripts\smoke_e2e.py
```

### 2) 打双端安装包

```bash
# Windows：前端 → PyInstaller onedir → Inno Setup（一条命令，产物 release\OhEcoFinAgent-Setup-<版本>.exe）
#   前置：.venv（requirements.txt + pyinstaller）+ Inno Setup 7（默认 ISCC 路径可 -Iscc 覆盖）
powershell -File desktop\build.ps1

# Android：前端构建 → dist 同步 www → stage 后端进 Chaquopy → cap sync → Gradle → 发版校验
#   debug 包：mobile\android\app\build\outputs\apk\debug\app-debug.apk
#   release 签名取自仓库外（FINAGENT_SIGNING_PROPERTIES 或 ~/.oh-ecofin-signing/signing.properties），缺失即失败
powershell -File mobile\build_android.ps1 -Debug     # debug
powershell -File mobile\build_android.ps1            # release（含规则层单测 + verify_apk.py）
```

Android 构建前置：JDK 21（`~/.jdks/jdk-21`）+ Android SDK + `.venv` 的 Python 3.12
（Chaquopy `buildPython`，可用 `FINAGENT_BUILD_PYTHON` 覆盖）；依赖以 Chaquopy prebuilt
仓库为准（pydantic 1.10.19 / openai 1.35.10 / httpx 0.27.2 / pandas 2.1.3 / pyyaml 6.0.3），
详见 `mobile/android/app/build.gradle` 的 pip 清单注释。

### 3) 发布清单（tag + GitHub Release）

1. **版本号统一（单一来源）**：改 `backend/version.py` 的 `APP_VERSION`，并同步
   `installer/windows/oh-ecofin-agent.iss` `MyAppVersion`、`mobile/android/app/build.gradle`
   `versionCode`（每个发布版 +1）/ `versionName`、Node 演示版 `backend-node/package.json` 与
   `lib/util.js` 的 `VERSION`、`mobile/release-signing.json` 的 `in_use_since`；
   `tests/test_release_version.py` 会逐项守护；
2. **文档同步**：README 顶部版本徽标与双端下载链接；`CHANGELOG.md` 将「未发布」归档为本次版本
   （含行为变更的升级提示）；如为修补批次，另更新 `docs/repair/`（变更说明 + 测试报告）；
   「未发布」条目在开发时就写全「默认 / 迁移 / 回滚 / 平台」四要素
   （`tests/test_changelog_format.py` 守护，格式见 CHANGELOG 头部），归档时原样保留；
3. 全量回归：`ruff check backend tests desktop scripts eval` + `pytest --tb=no` + 前端 `npm run build`；
4. 双端构建（上节）→ 冒烟：
   - Windows：启动 exe 后 `curl http://127.0.0.1:8765/api/health` 断言 `version=<新版本>`、`platform=desktop`，并在设置页真实保存一次密钥；
   - Android：`apksigner verify --print-certs <apk>` 确认签名与上版同一证书；
     `output-metadata.json` 的 `versionName/versionCode` 与预期一致；可选 `adb forward tcp:18765 tcp:8765`
     → `curl http://127.0.0.1:18765/api/health` 断言 `platform=android`；
5. 产物复制到 `release/`（gitignore，不入库，命名 `OhEcoFinAgent-Setup-<版本>.exe` /
   `OhEcoFin-Agent-<版本>.apk`；核对下文「已知边界」后运行 `python scripts/gen_release_notes.py --write`
   生成 `release/RELEASE_NOTES.md`（固定五节：下载哪个安装包 / 本版要点 / 兼容与迁移 / 校验 / 已知边界；
   内容取自 CHANGELOG、`release/` 产物与 `mobile/release-signing.json`——不要手改生成结果，改来源后重新生成）；
6. `git tag -a <版本> -m "<摘要>"` 推送 →
   `gh release create <版本> --title "v<版本> — <摘要>" --notes-file release/RELEASE_NOTES.md <exe> <apk>`；
7. 发布后核对：Release 资产名与大小、`/api/health` 的 version 与 tag 一致、README 下载链接可点。

**答辩离线兜底（DEMO_MODE）**：仓库已内置 `tests/cassettes_frozen/` 冻结卡带（10 只演示标的的快照/K线/财务），
`DEMO_MODE=1` 启动即断网可跑；如需全市场快照演示，提前一天 `python scripts/freeze_demo.py --full-snapshot` 重新冻结。

## Android 端：独立运行与可选配对

**默认形态（v1.1.0 起）：APK 完全独立运行。**

- APK 内嵌 CPython 3.12（Chaquopy）+ FastAPI 后端，启动即在本机 `127.0.0.1:8765` 提供服务；
- Android 形态数据层走 SQLite 语义桥（DuckDB 功能子集），数据集/目录/报告全部落在应用私有目录；
- 平台裁剪：强制 DEMO 卡带、沙箱关闭、`backtest`/`walk_forward`/`factor_analysis`/`portfolio_optimize`/`get_alpha_signals` 五个重型量化工具下架、scipy 缺失时 A-B 测试自动降级（其余功能与桌面一致）；
- 冷启动等待由前端完成（health 轮询约 55 秒），后端启动失败不崩 App，自动退回配对模式。

**可选：配对桌面端（降级/演示备选）。**

1. 桌面启动时 `FINAGENT_APP__LAN_MODE=true`（或 config.yaml `app.lan_mode: true`）；
2. 在本机「设置 → 服务健康」复制「手机连接地址」（含 `?t=` 访问令牌），或本机访问
   `http://127.0.0.1:8765/api/health` 读取 `lan.connect_url`——**令牌不再写入启动日志**（日志仅保留前 4 位指纹），
   该字段仅本机可见；
3. APK「连接后端」对话框粘贴上述地址；顶栏「未连接」徽章可随时重新配对；清除应用数据恢复内嵌后端。

## 三端能力矩阵

同一份后端服务三端，但并非每项能力在三端都可用。下表由 `python scripts/verify_capability_matrix.py --write`
生成，CI 逐格对拍；界面与诊断包读取的运行时结果见 `GET /api/capabilities`。

<!-- capability-matrix:start -->
| 能力 | 浏览器 | Windows 桌面 | Android |
|---|---|---|---|
| DEMO 卡带 | ✓ | ✓ | ✓ |
| LLM 智能体 | 需 Key | 需 Key | 需 Key（冷启动后） |
| 同花顺兜底 | 可选 Key | 可选 Key | 可选 Key |
| MCP stdio | ✗ | ✓ | ✗ |
| 应用内更新 | 跳转 Release | 下载+校验+覆盖安装 | 下载+校验+系统安装器 |
| Windows 凭据管理器 | ✗ | ✓ | ✗ |
<!-- capability-matrix:end -->

源码方式运行的桌面端无法一键更新，界面会如实显示「跳转 Release」；MCP stdio 是后端所在机器上的本地进程，
所以浏览器与 Android 不提供。

## 故障排查与诊断日志

| 现象 | 说明与处理 |
|---|---|
| 保存 API Key 提示「无法连接后端」 | 后端不可达（未启动/瞬时断连）。前端已自动重试并保留草稿；持续失败请重启应用。顶栏徽章实时反映后端状态 |
| 启动只看到「正在启动本地服务…」 | 后端尚未就绪（首次启动 10~40 秒属正常；或端口被占用，壳每 3 秒自动重试绑定）。就绪后自动进入应用 |
| 端口 8765 被其他程序占用 | 桌面壳会持续重试接管；确认无残留实例后也可重启应用释放 |
| 局域网配对找不到访问令牌 | 令牌不再写入启动日志（仅前 4 位指纹）；在桌面「设置 → 服务健康」复制「手机连接地址」，或本机访问 `http://127.0.0.1:8765/api/health` 读取 `lan.connect_url`（仅本机可见） |
| 需要排查 | 桌面壳日志：`%LOCALAPPDATA%\OhEcoFinAgent\logs\desktop.log`（启动/重试/自愈）；后端日志：同目录 `backend.log`（uvicorn 错误） |

## 成本看板与熔断

- 每次调用落库 `llm_calls` 表；`GET /api/cost/summary` 汇总；
- 日成本超 `llm.daily_cost_cap_cny`（默认 ¥20）自动熔断拒绝新调用；
- 全周期导出：`python scripts/export_cost.py` → `docs/cost_report/`。

## 仓库结构

```
backend/    FastAPI + 引擎(gateway/react/debate/askuser/compactor) + 工具 + 数据 + 量化 + 记忆 + 安全
            catalog/(标的目录) + datasets/(不可变快照) + query/(DuckDB 只读 SQL Guard)
            analysis/(7 个确定性分析模块 + 可序列化 ECharts chart spec)
            reports/(report spec + HTML/Word/Excel 导出 + 图表 PNG)
            engine/(ReAct + run_state 状态机 + context 预算 + runs/tool_calls 记录)
            audit/(证据账本 + 数字比对 + G1-G5 质量闸门 + 重跑对比)
            sandbox/(P3 独立 worker + AST 校验 + Job Object/rlimit 限额)
            platform.py + backend_duck.py + android_compat.py + android_duck.py
            + android_backend_entry.py（Android 平台判定 / DuckDB-SQLite 桥 / pydantic v2→v1 兼容层 / Chaquopy 入口）
            ops/(备份/恢复) + mcp/(只读 MCP 适配)
            api/(路由表基础设施 + 装配注册表 + 各域 wire_* 路由表：core / data / agent / trading / advisor /
            reports / audit；app.py 的 create_app 只做建上下文、建表、挂载)
            integrations/hithink/(同花顺 Financial-API 客户端 + Provider + 6 个只读工具)
frontend/   Vite + Vue3 + lightweight-charts + ECharts（按需注册，首屏 <300KB gzip）
desktop/    pywebview 壳 + PyInstaller onedir spec + build.ps1
mobile/     Capacitor 8.6 + Chaquopy 内嵌后端工程
            stage_android.py（stage 后端/卡带进 APK）+ build_android.ps1（一键双形态打包）
eval/       tasks.json(20 标准任务) + run_ablation.py(A–E 消融, --mock 无密钥管线验证)
            + metrics.py + results/(--mock 验证表随仓库；真实结果须真实密钥运行后生成)
tests/      单测 + 卡带回放集成（CI 零密钥）+ test_android_platform.py（APK 依赖面子进程全栈）
            + cassettes_frozen/（冻结卡带，随仓库分发）
scripts/    freeze_demo / bench_cold / bench_e2e / export_cost / 未来函数扫描
installer/  windows/(Inno Setup iss + WebView2 离线补装)
release/    双端安装包分发目录（gitignore，不入库）
docs/       bench/(性能基准留档)；cost_report/ 由 export_cost.py 运行后生成（当前未入库）
            repair/(修补批次变更说明与测试报告)
CHANGELOG.md  版本变更记录（含行为变更的升级提示；「未发布」条目带默认/迁移/回滚/平台四要素，发版前归档）
```

## 关键红线（验收口径）

| 红线 | 目标 | 测量 |
|---|---|---|
| 桌面冷启动 | <2s | `scripts/bench_cold.py` ×10 中位 |
| 快照命中工具响应 | <50ms | 埋点 ×100 中位 |
| K 线 500 根渲染 | <100ms | 前端 performance.mark |
| 移动 bundle | <300KB gzip | CI 构建断言 |
| 3 股对比端到端 | <4s | `scripts/bench_e2e.py` ×10 中位 |
| 报告组合（三格式渲染） | P95 <800ms | `scripts/bench_core.py --rounds 30` |
| 沙箱违例参数 | 100% 拒绝 | 50 用例单测 |
| 未来函数扫描 | 零报警 | CI 强制 |

## 已知边界

以下是**尚未验证或尚未执行**的事项。对外说明与发布页的「已知边界」一节都以这里为准
（`scripts/gen_release_notes.py` 原样取用标记之间的内容；某项验证通过后，从清单移除并在 CHANGELOG 写明）。

<!-- known-limits:start -->
- **Android 仅在模拟器验证**（Pixel_10_Pro / API 37 / x86_64），未在真机运行。
- **真实消融实验未执行**：`eval/` 的消融产物为 `--mock` 管线验证，真实模型 + 真实数据的 A–E 组结果尚未产生；50 例人工归因标注、Tushare 真实联网与真实 Webhook 推送同样未执行。
- **同花顺真实接口**未在无 Key 环境调用（相关联网冒烟测试自动跳过），客户端、Provider 与兜底路径由本地 mock / 契约测试覆盖。
- **Windows**：实测环境为 Windows 11 build 26300，未在 Windows 10 实机复测；正式管理员安装包的覆盖安装未在非交互会话实测（安装 / 运行 / 卸载全流程以相同脚本逻辑的 per-user 构建验证）。
- **情绪 LLM 模型打分未执行**：S7 情绪小基准只真实执行了本地词典基线（`executed=true`），模型打分接口默认 `executed=false`（需自行配置 API Key）；100 条标签为双规则复核协议生成而非外部真人众包，金样即评测集。
- **缺真实行情库/在线源与本地快照时仅 DEMO 可跑**：周度演示卡与降级兜底使用的 DEMO 数据是确定性合成演示序列，不代表真实行情，真实回测不伪造；FinGPT Forecaster 美股训练权重未接入 A 股。
<!-- known-limits:end -->

## 免责声明（三层）

页面 footer 常驻 + 每份报告 `risk_disclosure` 字段 + API 响应体附带：
本报告由教学演示智能体生成，仅供课程学习使用，不构成任何投资建议；数据可能存在延迟或误差，请以交易所官方信息为准。

## License

见 [LICENSE](LICENSE)。

<!-- public-api-summary:start -->
### 公开 API 摘要（由 `scripts/sync_api_docs.py` 从 `tests/golden/routes.json` 生成，共 106 条）

| 方法 | 路径 | Handler | 域 |
|---|---|---|---|
| POST | `/api/advisor/assess` | `advisor_assess` | advisor |
| POST | `/api/advisor/backtest-four-charts` | `advisor_backtest_four_charts` | advisor |
| POST | `/api/advisor/goal` | `advisor_goal` | advisor |
| POST | `/api/advisor/portfolio` | `advisor_portfolio` | advisor |
| POST | `/api/advisor/portfolio/report` | `advisor_portfolio_report` | advisor |
| GET | `/api/advisor/profile` | `advisor_saved_profile` | advisor |
| GET | `/api/advisor/signals` | `strategy_signal_history` | advisor |
| POST | `/api/advisor/signals/generate` | `signal_generate` | advisor |
| POST | `/api/advisor/signals/{signal_id}/read` | `strategy_signal_mark_read` | advisor |
| POST | `/api/advisor/statement` | `advisor_statement` | advisor |
| POST | `/api/advisor/strategy-backtest` | `strategy_backtest` | advisor |
| POST | `/api/advisor/strategy-recommend` | `strategy_recommend` | advisor |
| GET | `/api/analysis/modules` | `analysis_modules` | analysis |
| POST | `/api/analysis/run` | `analysis_run` | analysis |
| POST | `/api/analysis/weekly-demo` | `weekly_demo_card` | analysis |
| GET | `/api/audit/reports` | `audit_reports` | audit |
| GET | `/api/audit/reports/{report_id}` | `audit_report_detail` | audit |
| GET | `/api/capabilities` | `capabilities` | capabilities |
| POST | `/api/catalog/import` | `catalog_import` | catalog |
| GET | `/api/catalog/instruments/{instrument_id}` | `catalog_instrument` | catalog |
| GET | `/api/catalog/search` | `catalog_search` | catalog |
| GET | `/api/catalog/stats` | `catalog_stats` | catalog |
| POST | `/api/chat` | `chat` | chat |
| POST | `/api/chat/resume` | `resume` | chat |
| POST | `/api/chat/step` | `chat_step` | chat |
| GET | `/api/chat/stream` | `chat_stream` | chat |
| GET | `/api/cost/preview` | `cost_preview` | cost |
| GET | `/api/cost/summary` | `cost_summary` | cost |
| GET | `/api/data/source-degradation` | `data_source_degradation` | data |
| GET | `/api/datasets` | `dataset_list` | datasets |
| POST | `/api/datasets` | `dataset_upload` | datasets |
| GET | `/api/datasets/{dataset_id}` | `dataset_detail` | datasets |
| GET | `/api/datasets/{dataset_id}/profile` | `dataset_profile` | datasets |
| GET | `/api/datasets/{dataset_id}/versions` | `dataset_versions` | datasets |
| GET | `/api/debate/{run_id}` | `debate_detail` | debate |
| POST | `/api/debate/{run_id}/resume` | `debate_resume` | debate |
| GET | `/api/decisions/calendar` | `decisions_calendar` | decisions |
| GET | `/api/decisions/{symbol}` | `decision_history` | decisions |
| GET | `/api/diagnostics` | `diagnostics` | diagnostics |
| GET | `/api/documents` | `document_list` | documents |
| POST | `/api/documents` | `document_upload` | documents |
| POST | `/api/documents/text` | `document_paste` | documents |
| GET | `/api/documents/{doc_id}` | `document_detail` | documents |
| GET | `/api/documents/{doc_id}/pages` | `document_pages` | documents |
| DELETE | `/api/extraction/candidates/{point_id}` | `delete_candidate` | extraction |
| PATCH | `/api/extraction/candidates/{point_id}` | `edit_candidate` | extraction |
| POST | `/api/extraction/candidates/{point_id}/reextract` | `reextract_candidate` | extraction |
| GET | `/api/extraction/limits` | `extraction_limits` | extraction |
| POST | `/api/extraction/{doc_id}/approve` | `approve` | extraction |
| GET | `/api/extraction/{doc_id}/candidates` | `list_candidates` | extraction |
| POST | `/api/extraction/{doc_id}/extract` | `extract` | extraction |
| POST | `/api/feedback` | `submit_feedback` | feedback |
| GET | `/api/feedback/summary` | `feedback_summary` | feedback |
| GET | `/api/health` | `health` | health |
| GET | `/api/health/checks` | `health_checks` | health |
| POST | `/api/live/enable` | `live_enable` | live |
| POST | `/api/live/probe` | `live_probe` | live |
| GET | `/api/live/status` | `live_status` | live |
| GET | `/api/llm/bindings` | `llm_bindings` | llm |
| GET | `/api/llm/config` | `llm_config` | llm |
| PUT | `/api/llm/config` | `save_llm_config` | llm |
| GET | `/api/llm/presets` | `llm_presets` | llm |
| POST | `/api/llm/test` | `llm_test` | llm |
| GET | `/api/mcp/connection` | `mcp_connection` | mcp |
| GET | `/api/mcp/supervisor` | `mcp_supervisor_status` | mcp |
| GET | `/api/memory/attribution_stats` | `memory_attribution_stats` | memory |
| GET | `/api/paper/account` | `paper_account` | paper |
| GET | `/api/paper/orders` | `paper_orders` | paper |
| POST | `/api/paper/orders` | `paper_order` | paper |
| GET | `/api/paper/quote/{symbol}` | `paper_quote` | paper |
| GET | `/api/paper/risk-events` | `paper_risk_events` | paper |
| POST | `/api/paper/roll-day` | `paper_roll_day` | paper |
| POST | `/api/query` | `run_query` | query |
| POST | `/api/query/assist` | `query_assist` | query |
| GET | `/api/query/audit` | `query_audit` | query |
| GET | `/api/query/tables` | `query_tables` | query |
| GET | `/api/report-drafts/{draft_id}` | `get_report_draft` | report-drafts |
| PUT | `/api/report-drafts/{draft_id}` | `save_report_draft` | report-drafts |
| GET | `/api/reports` | `list_reports` | reports |
| POST | `/api/reports` | `compose_report` | reports |
| GET | `/api/reports/{report_id}` | `get_report` | reports |
| GET | `/api/reports/{report_id}/export/{fmt}` | `export_report` | reports |
| POST | `/api/reports/{report_id}/rerun` | `rerun_report` | reports |
| POST | `/api/researchjobs` | `create_research_job` | researchjobs |
| DELETE | `/api/researchjobs/{job_id}` | `cancel_research_job` | researchjobs |
| GET | `/api/researchjobs/{job_id}/events` | `research_job_events` | researchjobs |
| GET | `/api/risk-questions` | `risk_questions` | risk-questions |
| GET | `/api/runs` | `list_runs` | runs |
| GET | `/api/runs/{run_id}` | `get_run` | runs |
| POST | `/api/sandbox/run` | `sandbox_run` | sandbox |
| GET | `/api/sandbox/runs` | `sandbox_runs` | sandbox |
| GET | `/api/sandbox/runs/{run_id}` | `sandbox_run_detail` | sandbox |
| GET | `/api/sandbox/runs/{run_id}/files/{name}` | `sandbox_run_file` | sandbox |
| GET | `/api/sandbox/status` | `sandbox_status` | sandbox |
| GET | `/api/sessions` | `list_sessions` | sessions |
| POST | `/api/sessions` | `create_session` | sessions |
| GET | `/api/sessions/{sid}/messages` | `get_messages` | sessions |
| GET | `/api/settings/keys` | `secret_keys_status` | settings |
| POST | `/api/settings/keys` | `secret_keys_save` | settings |
| GET | `/api/signals/history` | `signal_history` | signals |
| GET | `/api/signals/{symbol}` | `signal_preview` | signals |
| GET | `/api/traces/{trace_id}` | `trace_export` | traces |
| POST | `/api/update/apply` | `update_apply` | update |
| GET | `/api/update/check` | `update_check` | update |
| POST | `/api/update/open` | `update_open` | update |
| GET | `/api/update/status` | `update_status` | update |
<!-- public-api-summary:end -->
