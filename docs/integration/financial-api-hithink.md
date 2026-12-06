# 同花顺金融数据（Financial-API）接入

## 1. 定位

本模块把 [Hithink-Tech-Org/Financial-API](https://github.com/Hithink-Tech-Org/Financial-API) 的远端取数能力接入 Oh-EcoFin-Agent。数据源为同花顺官方 REST 服务 `https://fuyao.aicubes.cn`，认证头 `X-api-key`，成功判定为 HTTP 200 且响应 `code == 0`。

接入遵循两条边界：

- 只做只读数据，不涉及交易、文件写入或任意 URL；
- 不替换现有 AKShare/东财全市场快照主链路，只作为定向行情、财务、估值与特色数据的补充源。

## 2. 集成范围

| 内容 | 状态 | 说明 |
|---|---|---|
| 远端 REST 客户端 | 已集成 | `client.py`，保留上游 113 个公开业务函数 |
| MarketDataProvider 适配 | 已集成 | `provider.py`，支持定向日线、财务指标、估值 |
| Agent 工具面 | 已集成 | `tools.py`，收敛为 6 个只读分组工具 |
| Node.js CLI | 未集成 | 要求 Node `^22.13 || >=24`，与本项目前端 Node 20 构建链不一致，建议独立安装 |
| `marketdb` 本地 DuckDB | 未集成 | 与现有 DatasetService/QueryEngine 的 DuckDB 能力重叠，避免双套本地库 |
| Skills / DSH 插件 | 未集成 | 属于其他宿主的接入形态，不影响本项目运行 |

## 3. 目录与文件

```text
backend/integrations/
├── __init__.py
└── hithink/
    ├── __init__.py
    ├── client.py       # 远端 REST 客户端（自适应自 Financial-API，MIT）
    ├── provider.py     # MarketDataProvider 适配
    └── tools.py        # 6 个 Agent 只读工具
tests/
├── test_hithink_client.py      # 113 个函数的路由契约 + 凭证/错误/重试
├── test_hithink_provider.py    # Provider 归一化与异常
├── test_hithink_tools.py       # 工具路由、参数校验、截断、错误
├── test_hithink_app_wiring.py  # 开关与注册
└── test_hithink_live.py        # 真实接口冒烟（无 Key 自动跳过）
docs/integration/financial-api-hithink.md
```

## 4. 依赖与版本兼容

| 依赖 | Financial-API 约束 | 本项目现状 | 结论 |
|---|---|---|---|
| Python | `>=3.11` | `>=3.12,<3.13` | 兼容 |
| requests | `>=2.31,<3` | `2.32.5` | 兼容 |
| duckdb | `>=1.1,<2` | `1.4.3` | 兼容（本模块未使用） |
| pandas | `>=2.2,<4` | `2.3.3` | 兼容 |
| pyarrow / typer / rich | 仅 `marketdb` 需要 | 未引入 | 本模块不依赖 |

本模块没有新增运行时第三方依赖：客户端只使用标准库与项目已有的 `requests`；Provider 复用 `pandas` 与现有 `MarketDataProvider` 契约。

## 5. 配置

### 5.1 环境变量 / `.env`

```dotenv
FINAGENT_HITHINK__ENABLED=1
FINAGENT_HITHINK__BASE_URL=https://fuyao.aicubes.cn
FINAGENT_HITHINK__TIMEOUT_SECONDS=30
FINAGENT_HITHINK__MAX_ROWS=200
HITHINK_FINANCE_API_KEY=<your-api-key>
```

### 5.2 `config.yaml`

```yaml
hithink:
  enabled: true
  base_url: https://fuyao.aicubes.cn
  timeout_seconds: 30
  api_key: ""              # 留空则走统一密钥链
  cache_dir: data/hithink
  max_rows: 200
```

### 5.3 Key 读取顺序

1. `config.yaml` / `FINAGENT_HITHINK__API_KEY`；
2. `HITHINK_FINANCE_API_KEY`；
3. keyring（服务名 `oh-ecofin-agent`，字段 `hithink_finance_api_key`）；
4. 项目根 `.env` 的 `HITHINK_FINANCE_API_KEY`；
5. 用户级凭据文件 `%APPDATA%\hithink-finance\credentials.env`；
6. 兼容旧变量 `FUYAO_TOKEN` / `API_KEY`。

Key 不写入代码、日志、报告或 Git；接口错误只保留上游 `request_id` 便于排查。

## 6. 工具清单

开启 `hithink.enabled` 后，Agent 工具注册表新增 6 个只读工具：

| 工具 | 覆盖能力 | 典型 action |
|---|---|---|
| `hithink_market` | 标的检索、列表、行情快照、日 K、交易日历、指数目录/成分/行情 | `search` / `quote` / `kline` / `calendar` / `index_catalog` / `index_constituents` / `index_snapshot` / `index_history` |
| `hithink_financials` | 利润表、资产负债表、现金流量表、财务指标、估值、竞价、公司行动 | `income` / `balance` / `cashflow` / `indicators` / `valuation` / `auction` / `auction_benchmark` / `corp_actions` |
| `hithink_fund` | 基金档案、净值、收益、持仓、持有人、经理、场内行情、回撤、资讯、募集 | `profile` / `nav` / `nav_snapshot` / `returns` / `holdings` / `holders` / `managers` / `market_history` / `drawdowns` / `offerings` 等 |
| `hithink_derivatives` | 期货/期权品种、合约、日线、分时、持仓、仓单、基差 | `futures_varieties` / `futures_contracts` / `futures_daily` / `futures_positions` / `options_varieties` / `options_daily` 等 |
| `hithink_special` | 涨跌停池、连板天梯、热榜、龙虎榜、异动、竞价机会、A/港股新股日历 | `limit_up_pool` / `hot_stock` / `dragon_tiger` / `anomaly_list` / `auction_opportunities` / `ipo_calendar` 等 |
| `hithink_news` | 资讯详情、快讯、公告、专题热榜、异动解读、个股分时新闻 | `article` / `flash_list` / `notice` / `topic_hot` / `anomaly` / `stock_timeline` |

完整函数面仍在 `client.py`，包括批量历史、基金深度指标、期货期权细节等未全部收敛到工具 action 的能力。

### 与现有工具链的关系

- `get_quote`：本地快照命中的标的仍走零网络路径；仅对快照缺失的标的批量调用一次同花顺 `prices_snapshot` 兜底，结果标注 `source=hithink` 与 `data_as_of`；混合来源时返回 `snapshot+hithink`。
- `get_financial`：主 Provider（AKShare/卡带）失败或返回空时，若同花顺可用则调用 `financials_indicators` 兜底，结果标注 `source=hithink`；两者均失败时返回明确错误，不伪造数据。
- 前端「设置 → API 密钥」新增「同花顺金融数据（可选数据源）」；保存后经 AES-256-GCM 落库，重启应用生效。

## 7. 调用示例

### 7.1 直接使用客户端

```python
from backend.integrations.hithink import client

client.configure(api_key="<key>", timeout=30)
rows = client.prices_snapshot(["600519.SH"])
bars = client.prices_historical(
    "600519.SH", 1704067200000, 1735689600000, adjust="backward")
income = client.financials_income_statements(
    "600519.SH", period="annual", limit=4)
```

### 7.2 使用 Provider

```python
from backend.integrations.hithink import HithinkProvider

provider = HithinkProvider()
if provider.available:
    df = provider.daily_bar("600519", days=120, adjust="hfq")
    indicators = provider.financial_indicators("600519")
    valuation = provider.valuation("600519")
```

`HithinkProvider` 的 `spot_all()` 明确抛 `ProviderUnavailable`：全市场快照继续使用 AKShare/东财链路。

### 7.3 使用工具

```python
from backend.integrations.hithink import HithinkTools

tools = HithinkTools(max_rows=200)
out = await tools.market(action="quote", thscodes=["600519.SH"])
out = await tools.financials(action="indicators", thscode="600519.SH",
                              report="2025-1")
```

工具结果统一包含 `source=hithink`；可用时带 `data_as_of`；超过 `max_rows` 时带 `truncated` 与 `total_rows`。

## 8. 测试与验证

```bash
# 仅新增集成测试（零网络、零密钥）
.\.venv\Scripts\python.exe -m pytest tests/test_hithink_client.py \
  tests/test_hithink_provider.py tests/test_hithink_tools.py \
  tests/test_hithink_app_wiring.py -q

# 全量测试
.\.venv\Scripts\python.exe -m pytest -q

# 代码规范
.\.venv\Scripts\python.exe -m ruff check backend tests
```

测试覆盖：

- 113 个公开客户端函数全部走 `/api/` 路由；
- 凭证优先级、缺失 Key、业务错误、限流重试、批量不重试；
- Provider 的代码后缀、复权映射、列归一化、空数据与异常；
- 6 个工具的正常路由、参数缺失、Pydantic 非法输入、上游错误、截断与 `data_as_of`；
- 应用开关：默认不注册；开启后注册 6 个工具且资讯工具串行。

真实接口冒烟：

```powershell
$env:HITHINK_FINANCE_API_KEY="<key>"
.\.venv\Scripts\python.exe -m pytest tests/test_hithink_live.py -q
```

`tests/test_hithink_live.py` 在环境变量、keyring 或用户级凭据文件均无 Key 时自动跳过；跳过不等于通过，不能把 mock 契约测试当作线上可用性证明。

## 9. 边界与风险

- **不含全市场快照**：`spot_all` 不支持，避免每 60 秒分页拉取全市场造成限流与延迟；定向查询使用 `hithink_market`。
- **限额与重试**：客户端对 `4001/5xxx` 最多重试 3 次；批量接口只尝试一次，失败需调用方拆分或退避。
- **数据口径**：快照不含中文名与换手率/量比；PE/PB 走估值接口；财务指标保留原始字符串精度，不自动补零。
- **密钥安全**：Key 只在后端进程内使用，不进入日志、报告或前端；错误信息只保留 `request_id`。
- **Android**：工具注册受 `hithink.enabled` 控制；未配置 Key 时保持关闭，不影响 APK 离线与 DEMO 卡带路径。

## 10. 许可与来源

`client.py` 自适应自 `Hithink-Tech-Org/Financial-API` 的 `python/toolkit/fuyao/scripts/fuyao_client.py`，上游仓库采用 MIT License。本仓库仅替换凭证解析与缓存路径，业务函数与参数校验保持上游契约。
