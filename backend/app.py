"""FastAPI 应用总装：SSE v2 富组件协议 + 三种部署形态 + 安全纪律。

关键约束：智能体推理与全部金融计算都在后端进程完成，API Key 永不出后端进程；
前端只消费 SSE 事件流。默认绑定 127.0.0.1；局域网模式需显式开启 + 随机 token。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.analysis.service import AnalysisService
from backend.api.agent import (  # noqa: F401 (eval 与测试从 backend.app 导入 _extract_symbol)
    _extract_symbol,
    wire_agent,
)
from backend.api.core import CoreDeps, wire_core
from backend.api.data import wire_data
from backend.api.routing import RouteTable, assemble, compose_lifespan
from backend.audit.service import AuditService
from backend.catalog.store import CatalogStore
from backend.config import Settings, load_settings
from backend.data.calendar import TradeCalendar
from backend.data.precompute import PrecomputeService
from backend.data.providers import build_provider
from backend.data.ratelimit import TokenBucket
from backend.data.snapshot import SnapshotService
from backend.datasets.service import DatasetService
from backend.db import AsyncDatabase, Database
from backend.engine.askuser import AskUserManager
from backend.engine.debate import DebateOrchestrator
from backend.engine.events import StreamHub
from backend.engine.gateway import CostLedger, LLMGateway
from backend.engine.prompts import DISCLAIMER
from backend.engine.react import ReActEngine
from backend.engine.run_state import RunBudget
from backend.engine.runs import RunStore
from backend.engine.tool_calls import ToolCallStore
from backend.execution import (
    CapitalGate,
    ExecutionStore,
    GateChain,
    OrderRouter,
    PaperBroker,
    SuitabilityGate,
)
from backend.execution.brokers import build_live_gateway, mask_account
from backend.execution.gateway import GatewayError
from backend.execution.service import (
    InvalidRiskLevelError,
    QuoteUnavailableError,
    account_payload,
    positions_prices,
    submit_paper_order,
    symbol_quote,
    validate_risk_level,
)
from backend.integrations.hithink import HithinkProvider, HithinkTools
from backend.integrations.hithink.tools import (
    HithinkDerivativesParams,
    HithinkFinancialsParams,
    HithinkFundParams,
    HithinkMarketParams,
    HithinkNewsParams,
    HithinkSpecialParams,
)
from backend.memory.decisions import DecisionStore
from backend.memory.store import SessionStore
from backend.ops.backup import create_backup  # noqa: F401 (ops CLI 复用)
from backend.ops.updater import (
    LOOPBACK_CLIENTS,
    UpdateService,
)
from backend.platform import is_android
from backend.quant.audit_store import AuditStore
from backend.quant.compliance import EQUITY_CAPS, review_advice
from backend.quant.goal_planner import plan_goal
from backend.quant.portfolio import PortfolioOptimizer
from backend.query.engine import (
    QueryAuditStore,
    QueryEngine,
)
from backend.reports.models import (
    ReportAuditError,
    ReportComposeRequest,
    ReportError,
)
from backend.reports.service import MEDIA_TYPES, ReportService
from backend.sandbox.models import (
    SandboxError,
)
from backend.sandbox.service import SandboxService
from backend.security.keyring_loader import load_key, missing_required_keys
from backend.security.logmask import SensitiveFilter
from backend.security.secret_store import SecretStore
from backend.seed import load_mini_catalog
from backend.signals import SignalStore
from backend.signals.service import SignalDataError, preview_signals
from backend.tools.advisor import (
    RISK_QUESTIONS,
    AdvisorTools,
    AskRiskParams,
    PortfolioParams,
    profile_for_level,
    score_answers,
)
from backend.tools.data import (
    AnalysisModulesParams,
    AnalysisRunParams,
    CatalogSearchParams,
    DatasetListParams,
    DatasetProfileParams,
    DataTools,
    ReportComposeParams,
    SandboxRunParams,
    SqlQueryParams,
)
from backend.tools.market import KlineParams, MarketTools, QuoteParams
from backend.tools.quant import BacktestParams, FactorParams, QuantTools, WalkForwardParams
from backend.tools.registry import ToolRegistry, ToolSpec
from backend.tools.research import (
    CorrelationParams,
    ResearchReport,
    ResearchTools,
    RiskReview,
    SymbolParams,
)
from backend.tools.search import NewsParams, SearchService
from backend.tools.trading import (
    AccountToolParams,
    PaperOrderToolParams,
    SignalToolParams,
    TradingTools,
)
from backend.version import APP_VERSION

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(name)s %(levelname)s %(message)s")
for _h in logging.root.handlers:
    _h.addFilter(SensitiveFilter())
logger = logging.getLogger(__name__)

class PaperOrderRequest(BaseModel):
    """仿真下单请求：价格由服务端按最新快照决定（禁止前端伪造成交价）。"""

    symbol: str
    side: Literal["buy", "sell"]
    qty: int = Field(..., ge=1, le=1_000_000)
    risk_level: str = "R3"
    strategy_id: str = "manual"
    order_type: Literal["market", "limit"] = "market"
    limit_price: float | None = Field(None, gt=0)


def _norm_symbol(raw: str) -> str:
    sym = str(raw).strip().zfill(6)
    if not re.fullmatch(r"\d{6}", sym):
        raise HTTPException(status_code=400, detail=f"非法股票代码: {raw}")
    return sym


class AdvisorAssessRequest(BaseModel):
    answers: list[dict] = Field(..., min_length=5, max_length=5)


class AdvisorPortfolioRequest(BaseModel):
    symbols: list[str] = Field(..., min_length=3, max_length=10)
    level: str = "R3"
    industry: dict[str, str] = Field(default_factory=dict)
    statement: str = Field("", max_length=2000)


class StatementCheckRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)


class GoalPlanRequest(BaseModel):
    """目标规划入参；额外字段直接拒绝，避免静默忽略错误假设。"""

    model_config = ConfigDict(extra="forbid")

    goal_type: str
    target_amount: float
    years: int
    initial_principal: float = 0.0
    periodic_contribution: float = 0.0
    contribution_frequency: str | None = None
    risk_level: str | None = None
    expected_return: float | None = None
    volatility: float | None = None
    seed: int = 42
    n_simulations: int = 1000
    risk_preference: str | None = None


class AppContext:
    """全局单例容器（app.state.ctx）。"""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.db = Database(settings.db_path)
        self.adb = AsyncDatabase(self.db)
        # T09/T11 质量指标独立列保存；旧库原地补列，不修改辩论原文。
        run_columns = {
            str(row["name"]) for row in self.db.query("PRAGMA table_info(debate_runs)")}
        if "debate_metrics_json" not in run_columns:
            self.db.execute("ALTER TABLE debate_runs ADD COLUMN debate_metrics_json TEXT")
        self.calendar = TradeCalendar()
        self.hub = StreamHub(settings.server.replay_buffer_size)
        # 设置页密钥加密库（AES-256-GCM，主密钥在数据目录 keys/master.key）
        self.secret_store = SecretStore(
            self.db, Path(settings.db_path).parent / "keys" / "master.key")
        # 应用内更新：仅打包态桌面 exe 可执行安装；Android 由原生插件负责（后端不联网）
        self.updater = UpdateService(
            current_version=APP_VERSION, cfg=settings.update,
            data_dir=Path(settings.db_path).parent,
            install_supported=(bool(getattr(sys, "frozen", False)) and os.name == "nt"
                               and not is_android()),
            network_supported=not is_android())
        # 只读取并向数据源传递 token；任何状态/日志都不回传明文。
        tushare_token = str(settings.data.tushare_token or "").strip()
        if not tushare_token:
            tushare_token = str(getattr(settings, "tushare_token", "") or "").strip()
        if not tushare_token:
            tushare_token = load_key("tushare_token", self.secret_store)
        if not tushare_token:
            # 兼容既有 TUSHARE_TOKEN 环境变量（FINAGENT_TUSHARE_TOKEN 优先）。
            tushare_token = os.environ.get("TUSHARE_TOKEN", "").strip()
        provider_kwargs = {
            "tushare_token": tushare_token,
            "secret_store": self.secret_store,
        }
        self.data_provider = build_provider(settings, **provider_kwargs)
        self.snapshot = SnapshotService(
            settings, self.calendar, provider=self.data_provider)
        self.precompute = PrecomputeService()
        self.snapshot.set_precompute(self.precompute.precompute)
        # 同花顺金融数据（Financial-API）：默认关闭；开启后提供定向
        # 行情/财务兜底与 6 个只读工具，不替换 AKShare 全市场快照主链路。
        self.hithink_provider = None
        self.hithink_tools = None
        if settings.hithink.enabled:
            hithink_key = str(settings.hithink.api_key or "").strip()
            if not hithink_key:
                hithink_key = load_key("hithink_finance_api_key", self.secret_store)
            self.hithink_provider = HithinkProvider(
                timeout_seconds=settings.hithink.timeout_seconds,
                api_key=hithink_key or None,
            )
            self.hithink_tools = HithinkTools(
                max_rows=settings.hithink.max_rows,
                base_url=settings.hithink.base_url,
                timeout_seconds=settings.hithink.timeout_seconds,
                api_key=hithink_key or None,
                cache_path=str(Path(settings.hithink.cache_dir) / "tickers-cache.json"),
            )
        self.market = MarketTools(
            snapshot=self.snapshot,
            bucket=TokenBucket(settings.data.rate_limit_rps, settings.data.rate_limit_burst),
            kline_cache_ttl=settings.data.kline_cache_ttl,
            cassette_dir=settings.cassette_dir,
            demo_mode=settings.app.demo_mode,
            provider=self.data_provider,
            hithink=self.hithink_provider,
        )
        self.sessions = SessionStore(self.db)
        self.decisions = DecisionStore(self.db)
        self.optimizer = PortfolioOptimizer()
        # M1-M3 数据基座：版本化标的目录 + 不可变数据集 + 只读 SQL
        self.catalog = CatalogStore(self.db)
        # 开箱首价值：空目录自动导入内置迷你标的（与冻结卡带白名单同源）
        if self.catalog.count() == 0:
            try:
                seed = load_mini_catalog()
                self.catalog.import_records(
                    seed["instruments"], source=seed["source"],
                    source_version=seed["source_version"])
                logger.info("内置迷你目录已导入（%d 只标的）", len(seed["instruments"]))
            except Exception:
                logger.exception("迷你目录导入失败（不影响启动）")
        self.datasets = DatasetService(self.db, settings)
        self.query_audit = QueryAuditStore(self.db)
        self.query = QueryEngine(
            self.datasets, self.query_audit, settings.datasets.workspace_dir,
            max_rows=settings.datasets.query_max_rows,
            timeout_seconds=settings.datasets.query_timeout_seconds)
        self.analysis = AnalysisService(self.datasets, settings)
        self.audit = AuditService(self.db, settings)
        self.reports = ReportService(self.db, settings, self.analysis,
                                     self.query, audit=self.audit)
        if is_android():
            # Android 内嵌形态：无独立 CPython，自由代码沙箱强制关闭（诚实降级）
            settings.sandbox.enabled = False
        self.sandbox = SandboxService(self.db, settings, self.datasets)
        self.data_tools = DataTools(self.catalog, self.datasets, self.query,
                                    self.analysis, self.reports)
        # M7 信号 / M10 仿真执行（进程内单账户，重启即重置——教学演示语义）
        self.signal_store = SignalStore(self.db)
        self.broker = PaperBroker()
        self.exec_store = ExecutionStore(self.db)
        self.router = OrderRouter(
            GateChain([SuitabilityGate(), CapitalGate()]),
            self.broker, self.exec_store)
        self.paper_open_equity = float(self.broker.initial_cash)
        self.live_connected = False
        self.live_gateway = None
        try:
            self.live_gateway = build_live_gateway(settings)
        except Exception:
            logger.exception("实盘通道装配失败（保持关闭）")
        self.registry = ToolRegistry()
        self.run_store = RunStore(self.db)
        self.tool_store = ToolCallStore(self.db)
        self.advisor = None
        self.search = None
        self.gateway: LLMGateway | None = None
        self.react: ReActEngine | None = None
        self.debate: DebateOrchestrator | None = None
        self.ask_manager: AskUserManager | None = None
        self.lan_token: str = ""

    def wire(self) -> None:
        """装配工具注册表 + 引擎（启动时调用）。"""
        s = self.settings
        # 密钥→模型绑定统一从 llm.bindings() 派生（新增模型只改配置）
        bindings = s.llm.bindings()
        primary_key = load_key(bindings["primary"]["key_name"], self.secret_store)
        economy_key = load_key(bindings["economy"]["key_name"], self.secret_store)
        self.search = SearchService(s, {
            "bocha_key": load_key("bocha_key", self.secret_store),
            "zhipu_search_key": load_key("zhipu_search_key", self.secret_store),
        }, self.snapshot)

        research = ResearchTools(self.market, self.search, self.precompute,
                                 hithink=self.hithink_provider)
        advisor = AdvisorTools(self.market, self.optimizer)
        self.advisor = advisor
        quant = QuantTools(self.market, store=AuditStore(self.db))
        trading = TradingTools(
            self.market, self.signal_store, self.router, self.broker,
            self.snapshot, lambda: self.paper_open_equity)
        reg = self.registry

        async def search_news_tool(query: str, symbol: str = "",
                                   hours: int | None = None, count: int = 10):
            return await self.search.search_news(query, symbol=symbol,
                                                 hours=hours, count=count)

        async def ask_risk_stub(question: str, options: list[str], context: dict | None = None):
            return {"ok": False,
                    "error": "ask_risk_question 由引擎拦截处理，不应执行到此"}

        async def run_sandbox_code(code: str, dataset_ids: list[str] | None = None):
            try:
                result = await asyncio.to_thread(
                    self.sandbox.run, code, dataset_ids or [])
            except SandboxError as e:
                return {"ok": False, "error": str(e), "code": e.code,
                        "hint": e.hint}
            return {
                "ok": result["status"] == "ok",
                "run_id": result["run_id"],
                "status": result["status"],
                "result": result["result"],
                "stdout": result["stdout"],
                "stderr": result["stderr"],
                "error": result["error"],
                "files": result["files"],
                "datasets": result["datasets"],
                "hint": "自由代码结果需与确定性工具/SQL 结果交叉核对后再进入报告。",
            }

        reg.register(ToolSpec(
            "get_quote", "查询 A 股实时快照（现价/涨跌幅/量比/换手/市值/PE/PB）。"
            "数据来自工具，引用须标注 data_as_of。",
            QuoteParams, self.market.get_quote, compressor="snapshot", parallel_safe=True))
        reg.register(ToolSpec(
            "get_kline", "获取 A 股日线 K 线（默认后复权 hfq）。",
            KlineParams, self.market.get_kline, compressor="kline", parallel_safe=True))
        reg.register(ToolSpec(
            "get_financial", "获取主要财务指标（营收/净利/毛利/经营现金流 + 同比）。",
            SymbolParams, research.get_financial, compressor="financial", parallel_safe=True))
        reg.register(ToolSpec(
            "get_valuation", "获取估值（PE/PB + 近3年价格分位）。",
            SymbolParams, research.get_valuation, compressor="raw", parallel_safe=True))
        reg.register(ToolSpec(
            "get_indicator", "获取预计算技术指标（MA/RSI/MACD/量比）。",
            SymbolParams, research.get_indicator, compressor="snapshot", parallel_safe=True))
        reg.register(ToolSpec(
            "search_news", "三源搜索个股新闻（默认限24小时，带情绪预聚合）。",
            NewsParams, search_news_tool, compressor="news", parallel_safe=False))
        reg.register(ToolSpec(
            "get_correlation", "多股对比：近120日收盘价 Pearson 相关性矩阵。",
            CorrelationParams, research.get_correlation, compressor="raw", parallel_safe=True))
        if not is_android():
            # 回测/优化/多因子依赖 native 库（backtrader/优化器），
            # Android 内嵌形态裁剪注册（模块延迟 import，不注册不触发）
            reg.register(ToolSpec(
                "run_backtest", "Backtrader 双均线回测（A股规则完整建模：佣金/印花税/T+1/涨跌停）。",
                BacktestParams, quant.run_backtest_tool, compressor="backtest",
                parallel_safe=False))
            reg.register(ToolSpec(
                "walk_forward", "Walk-forward 滚动验证（2年训练→6月样本外→4折衰减曲线）。",
                WalkForwardParams, quant.walk_forward_tool, compressor="backtest",
                parallel_safe=False))
            reg.register(ToolSpec(
                "factor_analysis", "多因子选股 IC 验证（价值/质量/动量/低波动四因子）。",
                FactorParams, quant.factor_analysis_tool, compressor="raw", parallel_safe=False))
            reg.register(ToolSpec(
                "portfolio_optimize", "Markowitz 组合优化（Ledoit-Wolf 收缩协方差 + 合规审查链）。",
                PortfolioParams, advisor.portfolio_optimize, compressor="raw", parallel_safe=False))
        reg.register(ToolSpec(
            "ask_risk_question", "向用户挂起式提问（投顾测评等需要用户输入的场景）。"
            "调用后暂停等待用户点选。",
            AskRiskParams, ask_risk_stub, compressor="raw", parallel_safe=False))
        reg.register(ToolSpec(
            "submit_research_report", "提交最终投研报告（结构化 JSON，"
            "正文数字必须 [n] 引用 citations，≥4 条）。",
            ResearchReport, research.submit_research_report, compressor="raw",
            parallel_safe=False))
        reg.register(ToolSpec(
            "submit_risk_review", "提交风控复核结论（结构化 JSON：supported/"
            "unsupported 为 DataPack 编号，concerns 为具体风险点）。",
            RiskReview, research.submit_risk_review, compressor="raw",
            parallel_safe=False))
        if not is_android():
            reg.register(ToolSpec(
                "get_alpha_signals", "运行内置 Alpha 模型并合成目标权重（只读，不生成委托）。"
                "弃权模型会显式标注原因；权重已过约束层。",
                SignalToolParams, trading.get_alpha_signals, compressor="raw",
                parallel_safe=True))
        reg.register(ToolSpec(
            "get_paper_account", "查询仿真账户（现金/权益/持仓/当日盈亏/对账状态），只读。",
            AccountToolParams, trading.get_paper_account, compressor="raw",
            parallel_safe=True))
        reg.register(ToolSpec(
            "submit_paper_order", "提交仿真委托（不涉及真实资金）。必须经 G1 适当性 / "
            "G2 资金仓位闸；仅在用户明确要求交易时调用，成交价由服务端快照决定。",
            PaperOrderToolParams, trading.submit_paper_order, compressor="raw",
            parallel_safe=False, side_effect="external",
            confirmation="explicit_request"))
        reg.register(ToolSpec(
            "catalog_search", "检索标的目录（代码/名称/行业/交易所），返回 instrument_id、"
            "资产类别与上市状态。目录只回答“存在哪些标的”，不含行情；"
            "行情/财务请继续调用 get_quote/get_kline/get_financial。",
            CatalogSearchParams, self.data_tools.catalog_search,
            compressor="raw", parallel_safe=True))
        reg.register(ToolSpec(
            "dataset_list", "列出已导入数据集：dataset_id、SQL 表名 table_name、行列数。"
            "查询前先用本工具确认表名。",
            DatasetListParams, self.data_tools.dataset_list,
            compressor="raw", parallel_safe=True))
        reg.register(ToolSpec(
            "dataset_profile", "查看数据集画像：列类型、缺失数/缺失率、唯一值数、"
            "数值分位与样本行。写分析/报告前先用本工具核对列语义。",
            DatasetProfileParams, self.data_tools.dataset_profile,
            compressor="raw", parallel_safe=True))
        reg.register(ToolSpec(
            "sql_query", "对已导入数据集执行单条只读 SELECT/WITH 查询。表名使用 "
            "dataset_list 返回的 table_name；禁止 DDL/DML/ATTACH/文件函数；"
            "默认最多返回 100 行。报告引用数字须保留 result_hash 以便证据回放。",
            SqlQueryParams, self.data_tools.sql_query,
            compressor="raw", parallel_safe=True))
        reg.register(ToolSpec(
            "analysis_modules", "列出内置分析模块及参数说明：描述统计/缺失/相关/"
            "趋势/分组/漏斗/A-B。调用 analysis_run 前先用本工具确认模块名与参数。",
            AnalysisModulesParams, self.data_tools.analysis_modules,
            compressor="raw", parallel_safe=True))
        reg.register(ToolSpec(
            "analysis_run", "运行内置确定性分析模块，返回统计结果、可复现 result_hash "
            "与 ECharts chart spec。列名来自 dataset_profile；不要用自由代码计算。",
            AnalysisRunParams, self.data_tools.analysis_run,
            compressor="raw", parallel_safe=True))
        reg.register(ToolSpec(
            "report_compose", "把分析/SQL/文本块组合为报告，生成 HTML/Word/Excel 到"
            " data/reports，并返回每块的数据集 sha 与 result_hash。"
            "仅在用户明确要求“生成/导出报告”时调用；分析块会重新执行以保证可复现。",
            ReportComposeParams, self.data_tools.report_compose,
            compressor="raw", parallel_safe=False,
            side_effect="workspace", confirmation="explicit_request"))

        if self.hithink_tools is not None:
            h = self.hithink_tools
            reg.register(ToolSpec(
                "hithink_market",
                "同花顺官方行情/标的/指数（只读）。action=search/list/quote/kline/"
                "calendar/index_catalog/index_constituents/index_snapshot/index_history；"
                "thscode 用完整代码如 600519.SH。返回 source=hithink 与 data_as_of。",
                HithinkMarketParams, h.market, compressor="snapshot", parallel_safe=True))
            reg.register(ToolSpec(
                "hithink_financials",
                "同花顺财务/估值/竞价/公司行动（只读）。action=income/balance/cashflow/"
                "indicators/valuation/auction/auction_benchmark/corp_actions；"
                "indicators 的 report 形如 2025-1。",
                HithinkFinancialsParams, h.financials,
                compressor="financial", parallel_safe=True))
            reg.register(ToolSpec(
                "hithink_fund",
                "同花顺公募基金（只读）。action=profile/nav/nav_snapshot/returns/"
                "holdings/holders/managers/market_snapshot/market_history/drawdowns/"
                "financials/news/offerings/asset_allocation/portfolio_history/"
                "backtest_indicators。",
                HithinkFundParams, h.fund, compressor="raw", parallel_safe=True))
            reg.register(ToolSpec(
                "hithink_derivatives",
                "同花顺期货/期权（只读）。action=futures_varieties/futures_contracts/"
                "futures_contract/futures_daily/futures_intraday/futures_positions/"
                "futures_warehouse/futures_basis/options_varieties/options_contracts/"
                "options_daily/options_intraday。",
                HithinkDerivativesParams, h.derivatives,
                compressor="raw", parallel_safe=True))
            reg.register(ToolSpec(
                "hithink_special",
                "同花顺 A 股特色数据/新股日历（只读）。action=limit_up_pool/"
                "limit_down_pool/limit_break_pool/limit_up_ladder/hot_stock/"
                "hot_stock_history/dragon_tiger/dragon_tiger_institution/"
                "anomaly_list/anomaly_stock/limit_up_statistics/auction_opportunities/"
                "ipo_calendar/hk_ipo_applications/hk_ipo_calendar/hk_ipo_detail。",
                HithinkSpecialParams, h.special, compressor="raw", parallel_safe=True))
            reg.register(ToolSpec(
                "hithink_news",
                "同花顺资讯/公告（只读）。action=article/flash_list/flash_refresh/"
                "notice/topic_hot/anomaly/stock_timeline；序列号与游标原样回传。",
                HithinkNewsParams, h.news, compressor="news", parallel_safe=False))

        if s.sandbox.enabled:
            reg.register(ToolSpec(
                "run_sandbox_code", "在独立隔离 worker 中运行自由 Python 代码，"
                "用于内置分析模块与 SQL 无法覆盖的定制计算。代码通过 datasets 字典"
                "（键为数据集名/表名）获取 DataFrame，可用 pd/np，用 "
                "save_output(filename, content) 输出 csv/json/txt/md，把最终结论赋给 "
                "result。禁止文件、网络、系统调用与外部进程；默认超时/内存/输出均有限额。"
                "仅在用户明确要求“运行代码/写代码计算”时调用。",
                SandboxRunParams, run_sandbox_code, compressor="raw",
                parallel_safe=False, side_effect="workspace",
                confirmation="explicit_request",
                timeout_seconds=int(s.sandbox.timeout_seconds) + 15))

        ledger = CostLedger(self.adb, s.llm.daily_cost_cap_cny)
        self.gateway = LLMGateway(s, ledger, primary_key, economy_key)
        self.ask_manager = AskUserManager(self.db, s.server.ask_user_timeout_seconds)
        self.react = ReActEngine(
            self.gateway, reg, self.ask_manager,
            budget=RunBudget.from_config(s.agent, max_rounds=s.llm.max_rounds),
            run_store=self.run_store, tool_store=self.tool_store,
            plan_enabled=bool(s.agent.plan_enabled),
            self_critique_enabled=bool(s.agent.self_critique_enabled))
        self.debate = DebateOrchestrator(
            self.gateway, reg, s.llm.debate_rounds,
            score_threshold=s.llm.debate_score_threshold)

        # 快照预计算 fetcher 接到 market 工具
        self.precompute.set_fetcher(self.market.get_kline_raw)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    ctx = AppContext(settings)

    # 各域路由表（方案 §10.1）：core 先行，其余域随拆分进度逐个加入
    tables: list[RouteTable] = [
        wire_core(ctx, settings, CoreDeps(
            # 测试会替换 backend.app 里的这些名字来隔离密钥与回环判定，所以在这里注入而不是在
            # wire_core 里直接 import；loopback_clients 按调用时取值（test_updater 在建好应用后才替换）
            load_key=load_key, missing_required_keys=missing_required_keys,
            loopback_clients=lambda: LOOPBACK_CLIENTS)),
        wire_data(ctx, settings),
        wire_agent(ctx, settings),
    ]
    app = FastAPI(title="Oh EcoFin Agent", version=APP_VERSION,
                  description="教学演示用 A 股投研智能体；所有输出不构成投资建议。",
                  lifespan=compose_lifespan(tables))
    app.state.ctx = ctx
    assemble(app, tables)

    # ---------- M7/M10 看板辅助 ----------

    def _paper_account(risk_level: str) -> dict:
        payload = account_payload(ctx.broker, ctx.snapshot, risk_level,
                                  ctx.paper_open_equity)
        payload["disclaimer"] = DISCLAIMER
        return payload

    def _risk_level(raw: str) -> str:
        try:
            return validate_risk_level(raw)
        except InvalidRiskLevelError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    # ---------- M5 报告与导出 ----------

    @app.get("/api/reports")
    async def list_reports(limit: int = Query(50, ge=1, le=200)):
        rows = await asyncio.to_thread(ctx.reports.list, limit)
        return {"reports": rows, "count": len(rows), "disclaimer": DISCLAIMER}

    @app.post("/api/reports")
    async def compose_report(req: ReportComposeRequest):
        try:
            result = await asyncio.to_thread(ctx.reports.compose, req)
        except ReportAuditError as e:
            raise HTTPException(status_code=400, detail={
                "code": e.code, "message": str(e), "hint": e.hint,
                "report_id": e.report_id, "audit": e.audit}) from e
        except ReportError as e:
            status = 500 if e.code == "render_error" else 400
            raise HTTPException(status_code=status, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        return {**result, "disclaimer": DISCLAIMER}

    @app.get("/api/reports/{report_id}")
    async def get_report(report_id: str):
        try:
            result = await asyncio.to_thread(ctx.reports.get, report_id)
        except ReportError as e:
            raise HTTPException(status_code=404, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        return {**result, "disclaimer": DISCLAIMER}

    @app.get("/api/reports/{report_id}/export/{fmt}")
    async def export_report(report_id: str,
                            fmt: Literal["html", "docx", "xlsx"]):
        try:
            path, filename = await asyncio.to_thread(
                ctx.reports.export_path, report_id, fmt)
        except ReportError as e:
            raise HTTPException(status_code=404, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        return FileResponse(path, filename=filename,
                            media_type=MEDIA_TYPES[fmt])

    @app.post("/api/reports/{report_id}/rerun")
    async def rerun_report(report_id: str):
        try:
            result = await asyncio.to_thread(ctx.reports.rerun, report_id)
        except ReportError as e:
            raise HTTPException(status_code=400, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        return {**result, "disclaimer": DISCLAIMER}

    # ---------- M7 可信审计 ----------

    @app.get("/api/audit/reports")
    async def audit_reports(limit: int = Query(50, ge=1, le=200)):
        rows = await asyncio.to_thread(ctx.reports.list, limit)
        return {"reports": rows, "count": len(rows),
                "disclaimer": DISCLAIMER}

    @app.get("/api/audit/reports/{report_id}")
    async def audit_report_detail(report_id: str):
        try:
            report = await asyncio.to_thread(ctx.reports.get, report_id)
        except ReportError as e:
            raise HTTPException(status_code=404, detail={
                "code": e.code, "message": str(e), "hint": e.hint}) from e
        audit_data = await asyncio.to_thread(ctx.audit.get, report_id)
        return {**audit_data, "report": report,
                "audit": report.get("audit") or {},
                "disclaimer": DISCLAIMER}

    # ---------- M6 Agent 运行记录 ----------

    @app.get("/api/runs")
    async def list_runs(limit: int = Query(50, ge=1, le=200)):
        return {"runs": ctx.run_store.recent(limit),
                "count": ctx.run_store.count(),
                "disclaimer": DISCLAIMER}

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str):
        row = ctx.run_store.get(run_id)
        if row is None:
            raise HTTPException(status_code=404, detail=f"运行记录不存在: {run_id}")
        return {"run": row, "disclaimer": DISCLAIMER}

    # ---------- M7 信号与组合看板 ----------

    @app.get("/api/signals/history")
    async def signal_history(symbol: str = "", model: str = "",
                             limit: int = Query(50, ge=1, le=200)):
        sym = _norm_symbol(symbol) if symbol else None
        return {"signals": ctx.signal_store.recent_signals(
                    model_name=model or None, symbol=sym, limit=limit),
                "disclaimer": DISCLAIMER}

    @app.get("/api/signals/{symbol}")
    async def signal_preview(symbol: str,
                             mode: str = Query("long_only", description="组合模式"),
                             gross: float = Query(0.8, gt=0, le=1,
                                                  description="目标总仓位")):
        sym = _norm_symbol(symbol)
        try:
            payload = await preview_signals(ctx.market, ctx.signal_store, sym,
                                            mode=mode, gross=gross)
        except SignalDataError as e:
            status = 503 if str(e).startswith("K线获取失败") else 400
            raise HTTPException(status_code=status, detail=str(e)) from e
        return {**payload, "disclaimer": DISCLAIMER}

    # ---------- M10 仿真执行看板 ----------

    @app.get("/api/paper/quote/{symbol}")
    async def paper_quote(symbol: str):
        try:
            quote = symbol_quote(ctx.snapshot, _norm_symbol(symbol))
        except QuoteUnavailableError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        return {"quote": quote, "disclaimer": DISCLAIMER}

    @app.get("/api/paper/account")
    async def paper_account(risk_level: str = "R3"):
        return _paper_account(_risk_level(risk_level))

    @app.post("/api/paper/orders")
    async def paper_order(req: PaperOrderRequest):
        sym = _norm_symbol(req.symbol)
        _risk_level(req.risk_level)
        try:
            result = await submit_paper_order(
                ctx.router, ctx.broker, ctx.snapshot,
                day_open_equity=ctx.paper_open_equity,
                symbol=sym, side=req.side, qty=req.qty,
                risk_level=req.risk_level, strategy_id=req.strategy_id,
                order_type=req.order_type, limit_price=req.limit_price)
        except QuoteUnavailableError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        except (InvalidRiskLevelError, ValidationError, ValueError) as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {**result, "disclaimer": DISCLAIMER}

    @app.get("/api/paper/orders")
    async def paper_orders(strategy_id: str = "",
                           limit: int = Query(20, ge=1, le=100)):
        rows = ctx.exec_store.recent_orders(limit)
        if strategy_id:
            rows = [r for r in rows if r.get("strategy_id") == strategy_id]
        return {"orders": rows, "disclaimer": DISCLAIMER}

    @app.get("/api/paper/risk-events")
    async def paper_risk_events(limit: int = Query(50, ge=1, le=200)):
        return {"events": ctx.exec_store.recent_risk_events(limit),
                "disclaimer": DISCLAIMER}

    @app.post("/api/paper/roll-day")
    async def paper_roll_day(risk_level: str = "R3"):
        """教学演示：模拟交易日切换（T+1 解冻 + 日初权益重置）。"""
        risk = _risk_level(risk_level)
        ctx.broker.roll_day()
        prices = positions_prices(ctx.broker, ctx.snapshot)
        ctx.paper_open_equity = ctx.broker.context(prices).total_equity
        return {"ok": True, "account": _paper_account(risk),
                "disclaimer": DISCLAIMER}

    # ---------- P2 实盘通道（默认关闭，只读状态 + 显式探测） ----------

    @app.get("/api/live/status")
    async def live_status():
        cfg = settings.execution
        if ctx.live_gateway is None:
            return {
                "enabled": False, "configured": False,
                "adapter": cfg.broker_kind, "connected": False, "account": "",
                "detail": "实盘通道未启用（FINAGENT_EXECUTION__LIVE_ENABLED=1 开启，"
                          "并配置券商账户/路径）",
                "disclaimer": DISCLAIMER,
            }
        return {
            "enabled": True, "configured": True,
            "adapter": cfg.broker_kind, "connected": ctx.live_connected,
            "account": mask_account(cfg.account_id),
            "detail": "实盘通道已装配，但未自动连接；交易需显式探测并人工确认",
            "disclaimer": DISCLAIMER,
        }

    @app.post("/api/live/probe")
    async def live_probe():
        if ctx.live_gateway is None:
            raise HTTPException(status_code=400,
                                detail="实盘通道未启用：先配置 execution.live_enabled")
        try:
            await ctx.live_gateway.connect()
            ctx.live_connected = await ctx.live_gateway.health()
            return {"ok": ctx.live_connected, "connected": ctx.live_connected,
                    "adapter": settings.execution.broker_kind,
                    "detail": "连接与健康检查通过" if ctx.live_connected
                              else "连接成功但健康检查未通过",
                    "disclaimer": DISCLAIMER}
        except GatewayError as e:
            ctx.live_connected = False
            return {"ok": False, "connected": False,
                    "adapter": settings.execution.broker_kind,
                    "error": str(e), "hint": getattr(e, "hint", ""),
                    "disclaimer": DISCLAIMER}

    @app.get("/api/risk-questions")
    async def risk_questions():
        return {"questions": [
            {"qid": q["qid"], "dimension": q["dimension"], "question": q["question"],
             "options": [o["text"] for o in q["options"]]} for q in RISK_QUESTIONS],
            "equity_caps": EQUITY_CAPS, "disclaimer": DISCLAIMER}

    # ---------- M11 投顾与合规看板 ----------

    @app.post("/api/advisor/assess")
    async def advisor_assess(req: AdvisorAssessRequest):
        qids = [str(a.get("qid", "")) for a in req.answers]
        if len(set(qids)) != len(qids):
            raise HTTPException(status_code=400, detail="答案存在重复题目")
        missing = {q["qid"] for q in RISK_QUESTIONS} - set(qids)
        if missing:
            raise HTTPException(status_code=400,
                                detail=f"缺少题目答案: {sorted(missing)}")
        try:
            total, level = score_answers(req.answers)
            profile = profile_for_level(level)
        except (ValueError, KeyError) as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True, "score": total, "level": level, "profile": profile,
                "equity_cap": EQUITY_CAPS[level],
                "single_cap": profile["single_cap"],
                "disclaimer": DISCLAIMER}

    @app.post("/api/advisor/portfolio")
    async def advisor_portfolio(req: AdvisorPortfolioRequest):
        try:
            params = PortfolioParams(symbols=req.symbols, level=req.level)
        except ValidationError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if ctx.advisor is None:
            raise HTTPException(status_code=503, detail="投顾服务未装配")
        try:
            result = await ctx.advisor.portfolio_optimize(params.symbols, params.level)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if result.get("ok"):
            review = review_advice(
                result["weights"], params.level, industry=req.industry,
                statement=req.statement)
            result = {**result, "compliance_report": review,
                      "status": review["status"]}
        else:
            result = {**result, "status": "attention",
                      "compliance_report": {"status": "attention",
                                            "violations": [],
                                            "disclaimer": DISCLAIMER}}
        return {**result, "disclaimer": DISCLAIMER}

    @app.post("/api/advisor/goal")
    async def advisor_goal(request: Request):
        """目标规划：请求体先经 Pydantic 校验，再由 plan_goal 做领域校验。"""
        try:
            req = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise HTTPException(status_code=400, detail={
                "code": "INVALID_GOAL_JSON",
                "message": f"请求体不是合法 JSON: {e}",
                "hint": "请发送 Content-Type: application/json 的合法 JSON 对象。",
            }) from e
        try:
            params = GoalPlanRequest.model_validate(req)
            payload = params.model_dump()
            # 数值范围/整数性以 plan_goal 为唯一口径；保留原始值，避免 v1 强制取整。
            payload = {
                key: req.get(key, default)
                for key, default in payload.items()
            }
            result = await asyncio.to_thread(plan_goal, **payload)
        except ValidationError as e:
            raise HTTPException(status_code=400, detail={
                "code": "INVALID_GOAL_REQUEST",
                "message": f"目标规划参数校验失败: {e}",
                "hint": "请检查必填 goal_type/target_amount/years 及字段类型；"
                        "不支持额外字段。",
            }) from e
        except ValueError as e:
            raise HTTPException(status_code=400, detail={
                "code": "INVALID_GOAL_PARAMETERS",
                "message": str(e),
                "hint": "target_amount 必须为正数，years 为 1-1000 的整数；"
                        "初始本金/每期投入不能为负，定期投入须明确 monthly 或 annual，"
                        "risk_level 使用 R1-R5。",
            }) from e
        # plan 为稳定嵌套视图；顶层同时展开常用字段，兼容现有看板消费方式。
        return {"ok": True, "plan": result, **result}

    @app.post("/api/advisor/statement")
    async def advisor_statement(req: StatementCheckRequest):
        review = review_advice({}, "R3", statement=req.text)
        return {"ok": True, **review}

    # ---------- 静态托管（前端构建产物；相对路径三端同源） ----------

    static_dir = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    if static_dir.exists():
        app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")

    return app


def main() -> None:
    import uvicorn

    settings = load_settings()
    app = create_app(settings)
    uvicorn.run(app, host=settings.server.host, port=settings.server.port,
                reload=False, log_level=settings.log_level.lower())


if __name__ == "__main__":
    main()
