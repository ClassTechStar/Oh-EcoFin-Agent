"""同花顺金融数据工具面（只读）。

把 Financial-API 的 8 个业务域收敛为 6 个分组工具，避免一次性向模型暴露
上百个函数；完整客户端仍保留在 ``client.py``，供程序化调用与契约测试使用。

工具语义：
- 全部只读，不涉及交易、文件或任意 URL；
- 结果统一带 ``source=hithink`` 与可用的 ``data_as_of``；
- 大列表按 ``max_rows`` 截断并显式标注 ``truncated``；
- 未配置 API Key 时返回可执行的错误提示，不伪造数据。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.integrations.hithink import client as hithink_client
from backend.integrations.hithink.client import FuyaoApiError

logger = logging.getLogger(__name__)

CST = timezone(timedelta(hours=8))


def _ms_to_iso(ms: int | float | None) -> str:
    if not ms:
        return ""
    try:
        return datetime.fromtimestamp(float(ms) / 1000, tz=CST).isoformat()
    except (OverflowError, OSError, ValueError):
        return ""


def _date_to_ms(value: str) -> int | None:
    if not value:
        return None
    try:
        dt = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=CST)
    except ValueError:
        return None
    return int(dt.timestamp() * 1000)


def _latest_report() -> str:
    now = datetime.now(tz=CST)
    return f"{now.year}-{(now.month - 1) // 3 + 1}"


def _range_ms(days: int) -> tuple[int, int]:
    end = datetime.now(tz=CST)
    start = end - timedelta(days=max(int(days) * 2, 365))
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


class HithinkMarketParams(BaseModel):
    """行情/标的/指数工具参数。"""

    model_config = ConfigDict(extra="forbid")

    action: Literal[
        "search", "list", "quote", "kline", "calendar",
        "index_catalog", "index_constituents", "index_snapshot", "index_history",
    ] = Field(..., description="查询动作")
    q: str = Field("", max_length=80, description="标的名称/代码片段（search 必填）")
    thscodes: list[str] = Field(default_factory=list, max_length=100,
                                description="完整 thscode 列表，如 600519.SH")
    thscode: str = Field("", max_length=32, description="单个完整 thscode")
    days: int = Field(120, ge=1, le=5000, description="K 线自然日窗口")
    adjust: Literal["none", "forward", "backward"] = Field(
        "forward", description="复权口径")
    tag: Literal["cn_concept", "region", "tszs", "industry"] = Field(
        "cn_concept", description="指数目录标签")
    limit: int = Field(20, ge=1, le=1000, description="返回条数上限")
    offset: int = Field(0, ge=0, description="分页偏移")


class HithinkFinancialsParams(BaseModel):
    """财务/估值/公司行动参数。"""

    model_config = ConfigDict(extra="forbid")

    action: Literal[
        "income", "balance", "cashflow", "indicators", "valuation",
        "auction", "auction_benchmark", "corp_actions",
    ] = Field(..., description="查询动作")
    thscode: str = Field("", max_length=32, description="单个完整 thscode")
    period: Literal["annual", "quarterly"] = Field(
        "annual", description="财报周期")
    limit: Optional[int] = Field(4, ge=1, le=20, description="最近报告期数")
    report: str = Field("", max_length=8, description="报告期，如 2025-1")
    stage: Literal["live", "final"] = Field("final", description="竞价阶段")
    date: str = Field("", max_length=10, description="交易日 YYYY-MM-DD")
    from_date: str = Field("", max_length=10, description="公司行动起始日")
    to_date: str = Field("", max_length=10, description="公司行动结束日")


class HithinkFundParams(BaseModel):
    """公募基金参数。"""

    model_config = ConfigDict(extra="forbid")

    action: Literal[
        "profile", "nav", "nav_snapshot", "returns", "holdings", "holders",
        "managers", "market_snapshot", "market_history", "drawdowns",
        "financials", "news", "offerings", "asset_allocation",
        "portfolio_history", "backtest_indicators",
    ] = Field(..., description="查询动作")
    thscode: str = Field("", max_length=32, description="单个基金 thscode")
    thscodes: list[str] = Field(default_factory=list, max_length=100,
                                description="基金 thscode 列表")
    nav_range: Literal[
        "week", "month", "tmonth", "hyear", "year", "twoyear", "tyear", "fyear",
    ] = Field("year", description="净值区间")
    nav_type: Literal["unit", "adj", "unit,adj"] = Field(
        "unit,adj", description="净值类型")
    merge_scope: Literal["all", "merged", "separate"] = Field(
        "all", description="持有人合并口径")
    manager_id: str = Field("", max_length=64, description="基金经理 ID")
    report_type: str = Field("2025-1", max_length=16, description="持仓报告期")
    end_date: str = Field("2025-12-31", max_length=10, description="持仓截止日")
    subscribe: Literal["active", "upcoming"] = Field(
        "active", description="募集状态")
    limit: int = Field(20, ge=1, le=200, description="返回条数上限")
    offset: str = Field("", max_length=64, description="资讯分页游标")


class HithinkDerivativesParams(BaseModel):
    """期货/期权参数。"""

    model_config = ConfigDict(extra="forbid")

    action: Literal[
        "futures_varieties", "futures_contracts", "futures_contract",
        "futures_daily", "futures_intraday", "futures_positions",
        "futures_warehouse", "futures_basis",
        "options_varieties", "options_contracts", "options_daily", "options_intraday",
    ] = Field(..., description="查询动作")
    thscode: str = Field("", max_length=64, description="合约/品种代码")
    variety: str = Field("", max_length=32, description="品种代码")
    company: str = Field("", max_length=64, description="会员/公司名称")
    date: str = Field("", max_length=10, description="交易日 YYYY-MM-DD")
    start_date: str = Field("", max_length=10, description="起始日")
    end_date: str = Field("", max_length=10, description="结束日")
    spot_indicator_id: str = Field("", max_length=64, description="现货指标 ID")
    session: str = Field("intraday", max_length=16, description="分时时段")
    limit: int = Field(100, ge=1, le=1000, description="返回条数上限")
    offset: int = Field(0, ge=0, description="分页偏移")


class HithinkSpecialParams(BaseModel):
    """A 股特色数据与新股日历参数。"""

    model_config = ConfigDict(extra="forbid")

    action: Literal[
        "limit_up_pool", "limit_down_pool", "limit_break_pool", "limit_up_ladder",
        "hot_stock", "hot_stock_history", "dragon_tiger",
        "dragon_tiger_institution", "anomaly_list", "anomaly_stock",
        "limit_up_statistics", "auction_opportunities",
        "ipo_calendar", "hk_ipo_applications", "hk_ipo_calendar", "hk_ipo_detail",
    ] = Field(..., description="查询动作")
    date: str = Field("", max_length=10, description="交易日 YYYY-MM-DD")
    date_ms: Optional[int] = Field(None, ge=0, description="交易日毫秒时间戳")
    thscode: str = Field("", max_length=32, description="单个完整 thscode")
    thscodes: list[str] = Field(default_factory=list, max_length=100,
                                description="thscode 列表")
    tag_codes: list[str] = Field(default_factory=list, max_length=50,
                                 description="异动类型标签")
    board_type: Literal["all", "org", "hot_money"] = Field(
        "all", description="龙虎榜类型")
    range_days: Optional[Literal[1, 3]] = Field(None, description="龙虎榜统计区间")
    market: Literal["sh_sz", "bj"] = Field("sh_sz", description="IPO 市场")
    status: Literal["upcoming", "subscribable", "awaiting_listing"] = Field(
        "upcoming", description="IPO 状态")
    issue_code: str = Field("", max_length=32, description="港股发行代码")
    warn_types: str = Field("", max_length=64, description="竞价机会预警类型")
    exclude_st: bool = Field(False, description="是否排除 ST")
    page: int = Field(1, ge=1, le=1000, description="页码")
    size: int = Field(30, ge=1, le=100, description="每页条数")


class HithinkNewsParams(BaseModel):
    """资讯与公告参数。"""

    model_config = ConfigDict(extra="forbid")

    action: Literal[
        "article", "flash_list", "flash_refresh", "notice",
        "topic_hot", "anomaly", "stock_timeline",
    ] = Field(..., description="查询动作")
    client_type: str = Field("web", max_length=16, description="客户端类型")
    encoded_seq: str = Field("", max_length=512, description="文章编码序列")
    tag_id: int = Field(1, ge=1, description="快讯标签")
    seq: str = Field("0", max_length=64, description="快讯/公告序列")
    create_time_ms: Optional[int] = Field(None, ge=0, description="快讯时间毫秒戳")
    tab_id: int = Field(1, ge=1, description="专题标签")
    cursor: str = Field("", max_length=512, description="专题游标")
    limit: int = Field(10, ge=1, le=100, description="返回条数上限")
    important_only: bool = Field(False, description="仅重要")
    begin_date: str = Field("", max_length=10, description="异动起始日")
    end_date: str = Field("", max_length=10, description="异动结束日")
    thscode: str = Field("", max_length=32, description="个股 thscode")
    offset: str = Field("first", max_length=64, description="分时游标")
    size: Optional[int] = Field(None, ge=1, le=100, description="分时条数")


def _guard(fn):
    """把参数校验/模型校验错误收敛为结构化工具错误，而不是抛给编排层。"""

    async def wrapper(self, **kwargs: Any) -> dict:
        action = str(kwargs.get("action", ""))
        try:
            return await fn(self, **kwargs)
        except ValueError as exc:
            return {
                "ok": False, "source": "hithink", "action": action,
                "error": f"参数错误: {exc}",
                "hint": "按工具说明修正参数后重试。",
            }

    wrapper.__name__ = fn.__name__
    return wrapper


class HithinkTools:
    """同花顺只读工具集；客户端可按需注入（测试用 fake/monkeypatch）。"""

    def __init__(self, client_module=hithink_client, *, max_rows: int = 200,
                 base_url: str | None = None, timeout_seconds: int | None = None,
                 api_key: str | None = None, cache_path: str | None = None):
        self.client = client_module
        self.max_rows = max_rows
        self.client.configure(
            base_url=base_url, timeout=timeout_seconds, api_key=api_key,
            cache_path=cache_path,
        )

    # ---------- 公共 ----------

    def _ok(self, action: str, data: Any) -> dict:
        payload: dict[str, Any] = {
            "ok": True, "source": "hithink", "action": action, "data": data,
        }
        if isinstance(data, dict):
            if data.get("timestamp"):
                payload["data_as_of"] = _ms_to_iso(data.get("timestamp"))
            if isinstance(data.get("item"), list):
                items = data["item"]
                if len(items) > self.max_rows:
                    payload["data"] = {**data, "item": items[: self.max_rows]}
                    payload["truncated"] = True
                    payload["total_rows"] = len(items)
        elif isinstance(data, list) and len(data) > self.max_rows:
            payload["data"] = data[: self.max_rows]
            payload["truncated"] = True
            payload["total_rows"] = len(data)
        return payload

    async def _call(self, action: str, fn, *args, **kwargs) -> dict:
        try:
            data = await asyncio.to_thread(fn, *args, **kwargs)
        except FuyaoApiError as exc:
            return {
                "ok": False, "source": "hithink", "action": action,
                "error": str(exc), "code": exc.code,
                "request_id": exc.request_id,
                "hint": "核对参数与账号权限；限流可退避重试，不要伪造数据。",
            }
        except ValueError as exc:
            return {
                "ok": False, "source": "hithink", "action": action,
                "error": f"参数错误: {exc}",
                "hint": "按工具说明修正参数后重试。",
            }
        except Exception as exc:
            logger.warning("Hithink 工具 %s 失败: %s", action, exc, exc_info=True)
            return {
                "ok": False, "source": "hithink", "action": action,
                "error": f"{type(exc).__name__}: {exc}",
                "hint": ("检查 HITHINK_FINANCE_API_KEY、网络与接口权限；"
                         "不可用时降级到 AKShare/冻结卡带，并在结论中注明来源。"),
            }
        return self._ok(action, data)

    @staticmethod
    def _need(value: Any, name: str) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()) \
                or (isinstance(value, (list, tuple)) and not value):
            raise ValueError(f"{name} 不能为空")
        return value

    # ---------- 行情/标的/指数 ----------

    @_guard
    async def market(self, **kwargs: Any) -> dict:
        p = HithinkMarketParams(**kwargs)
        c = self.client
        if p.action == "search":
            return await self._call(
                p.action, c.tickers_search, self._need(p.q, "q"),
                limit=min(p.limit, 50), use_cache=False, remote=True)
        if p.action == "list":
            return await self._call(
                p.action, c.tickers_list, limit=p.limit, offset=p.offset)
        if p.action == "quote":
            return await self._call(
                p.action, c.prices_snapshot,
                p.thscodes or None, limit=p.limit, offset=p.offset)
        if p.action == "kline":
            start_ms, end_ms = _range_ms(p.days)
            return await self._call(
                p.action, c.prices_historical, self._need(p.thscode, "thscode"),
                start_ms, end_ms, adjust=p.adjust)
        if p.action == "calendar":
            return await self._call(p.action, c.calendar_trading_days)
        if p.action == "index_catalog":
            return await self._call(p.action, c.index_catalog_ths_index_list, tag=p.tag)
        if p.action == "index_constituents":
            return await self._call(
                p.action, c.index_constituents_ths_stock_list,
                self._need(p.thscode, "thscode"))
        if p.action == "index_snapshot":
            return await self._call(
                p.action, c.index_prices_snapshot,
                self._need(p.thscodes, "thscodes"))
        start_ms, end_ms = _range_ms(p.days)
        return await self._call(
            p.action, c.index_prices_historical, self._need(p.thscode, "thscode"),
            start_ms, end_ms)

    # ---------- 财务/估值 ----------

    @_guard
    async def financials(self, **kwargs: Any) -> dict:
        p = HithinkFinancialsParams(**kwargs)
        c = self.client
        thscode = self._need(p.thscode, "thscode")
        if p.action == "income":
            return await self._call(
                p.action, c.financials_income_statements, thscode,
                period=p.period, limit=p.limit)
        if p.action == "balance":
            return await self._call(
                p.action, c.financials_balance_sheets, thscode,
                period=p.period, limit=p.limit)
        if p.action == "cashflow":
            return await self._call(
                p.action, c.financials_cash_flow_statements, thscode,
                period=p.period, limit=p.limit)
        if p.action == "indicators":
            return await self._call(
                p.action, c.financials_indicators, thscode,
                p.report or _latest_report())
        if p.action == "valuation":
            return await self._call(
                p.action, c.a_share_valuations_snapshot, [thscode])
        if p.action == "auction":
            return await self._call(
                p.action, c.a_share_auction_snapshot, [thscode], stage=p.stage)
        if p.action == "auction_benchmark":
            return await self._call(
                p.action, c.a_share_auction_short_term_benchmark,
                date=p.date or None)
        return await self._call(
            p.action, c.corp_actions_adjustment_factors, thscode,
            from_date=p.from_date or None, to_date=p.to_date or None)

    # ---------- 基金 ----------

    @_guard
    async def fund(self, **kwargs: Any) -> dict:
        p = HithinkFundParams(**kwargs)
        c = self.client
        thscode = p.thscode
        if p.action != "managers" and p.action != "offerings" \
                and p.action != "backtest_indicators" \
                and p.action not in {"nav_snapshot", "returns", "drawdowns"}:
            thscode = self._need(p.thscode, "thscode")
        if p.action == "profile":
            return await self._call(p.action, c.fund_profile_detail, thscode)
        if p.action == "nav":
            return await self._call(
                p.action, c.fund_performance_nav, thscode,
                range=p.nav_range, nav_type=p.nav_type)
        if p.action == "nav_snapshot":
            return await self._call(
                p.action, c.fund_performance_nav_snapshot,
                self._need(p.thscodes or p.thscode, "thscodes/thscode"))
        if p.action == "returns":
            return await self._call(
                p.action, c.fund_performance_returns,
                p.thscode or None, thscodes=p.thscodes or None)
        if p.action == "holdings":
            return await self._call(p.action, c.fund_portfolio_holdings, thscode)
        if p.action == "holders":
            return await self._call(
                p.action, c.fund_holders_detail, thscode, merge_scope=p.merge_scope)
        if p.action == "managers":
            return await self._call(
                p.action, c.fund_managers_detail,
                self._need(p.manager_id, "manager_id"))
        if p.action == "market_snapshot":
            return await self._call(p.action, c.fund_market_snapshot, thscode)
        if p.action == "market_history":
            start_ms, end_ms = _range_ms(365)
            return await self._call(
                p.action, c.fund_market_historical, thscode, start_ms, end_ms)
        if p.action == "drawdowns":
            return await self._call(
                p.action, c.fund_performance_drawdowns,
                p.thscode or None, thscodes=p.thscodes or None)
        if p.action == "financials":
            return await self._call(
                p.action, c.fund_financials_indicators, thscode)
        if p.action == "news":
            return await self._call(
                p.action, c.fund_news_article_list, thscode,
                limit=p.limit, offset=p.offset or None)
        if p.action == "offerings":
            return await self._call(
                p.action, c.fund_offerings_list, subscribe=p.subscribe)
        if p.action == "asset_allocation":
            return await self._call(
                p.action, c.fund_portfolio_asset_allocation, thscode)
        if p.action == "portfolio_history":
            return await self._call(
                p.action, c.fund_portfolio_stock_history, thscode,
                p.report_type, p.end_date)
        return await self._call(p.action, c.fund_backtest_indicators)

    # ---------- 期货/期权 ----------

    @_guard
    async def derivatives(self, **kwargs: Any) -> dict:
        p = HithinkDerivativesParams(**kwargs)
        c = self.client
        if p.action == "futures_varieties":
            return await self._call(p.action, c.futures_varieties)
        if p.action == "futures_contracts":
            return await self._call(
                p.action, c.futures_contracts, limit=p.limit, offset=p.offset)
        if p.action == "futures_contract":
            return await self._call(
                p.action, c.futures_contract_detail, self._need(p.thscode, "thscode"))
        if p.action == "futures_daily":
            return await self._call(
                p.action, c.futures_daily, self._need(p.thscode, "thscode"))
        if p.action == "futures_intraday":
            return await self._call(
                p.action, c.futures_intraday, self._need(p.thscode, "thscode"),
                session=p.session)
        if p.action == "futures_positions":
            return await self._call(
                p.action, c.futures_variety_positions,
                self._need(p.date, "date"))
        if p.action == "futures_warehouse":
            return await self._call(
                p.action, c.futures_warehouse_receipts,
                self._need(p.thscode, "thscode"),
                self._need(p.start_date, "start_date"),
                self._need(p.end_date, "end_date"))
        if p.action == "futures_basis":
            return await self._call(
                p.action, c.futures_basis_history, self._need(p.thscode, "thscode"),
                spot_indicator_id=p.spot_indicator_id or None)
        if p.action == "options_varieties":
            return await self._call(p.action, c.options_varieties)
        if p.action == "options_contracts":
            return await self._call(
                p.action, c.options_contracts, limit=p.limit, offset=p.offset)
        if p.action == "options_daily":
            return await self._call(
                p.action, c.options_daily, self._need(p.thscode, "thscode"))
        return await self._call(
            p.action, c.options_intraday, self._need(p.thscode, "thscode"),
            session=p.session)

    # ---------- 特色数据 ----------

    @_guard
    async def special(self, **kwargs: Any) -> dict:
        p = HithinkSpecialParams(**kwargs)
        c = self.client
        if p.action == "limit_up_pool":
            return await self._call(
                p.action, c.special_data_limit_up_pool,
                date_ms=p.date_ms, page=p.page, size=p.size)
        if p.action == "limit_down_pool":
            return await self._call(
                p.action, c.special_data_limit_down_pool,
                date_ms=p.date_ms, page=p.page, size=p.size)
        if p.action == "limit_break_pool":
            return await self._call(
                p.action, c.special_data_limit_break_pool,
                date_ms=p.date_ms, page=p.page, size=p.size)
        if p.action == "limit_up_ladder":
            return await self._call(p.action, c.special_data_limit_up_ladder)
        if p.action == "hot_stock":
            return await self._call(
                p.action, c.special_data_hot_stock_list,
                limit=min(p.size, 100))
        if p.action == "hot_stock_history":
            return await self._call(
                p.action, c.special_data_hot_stock_list_history,
                self._need(p.date, "date"))
        if p.action == "dragon_tiger":
            return await self._call(
                p.action, c.special_data_dragon_tiger_list,
                board_type=p.board_type, date=p.date or None)
        if p.action == "dragon_tiger_institution":
            return await self._call(
                p.action, c.special_data_dragon_tiger_stock_institution,
                self._need(p.thscode, "thscode"), date=p.date or None,
                range_days=p.range_days)
        if p.action == "anomaly_list":
            return await self._call(
                p.action, c.special_data_anomaly_analysis_list,
                tag_codes=p.tag_codes or None)
        if p.action == "anomaly_stock":
            return await self._call(
                p.action, c.special_data_anomaly_analysis_stock,
                self._need(p.thscodes, "thscodes"))
        if p.action == "limit_up_statistics":
            return await self._call(
                p.action, c.special_data_limit_up_statistics, date=p.date or None)
        if p.action == "auction_opportunities":
            return await self._call(
                p.action, c.special_data_auction_stock_opportunities,
                date=p.date or None, warn_types=p.warn_types or None,
                exclude_st=p.exclude_st, thscodes=p.thscodes or None,
                sort_by="warn_time", sort_order="desc",
                page=p.page, size=min(p.size, 20))
        if p.action == "ipo_calendar":
            return await self._call(
                p.action, c.a_share_ipo_calendar_list,
                market=p.market, status=p.status)
        if p.action == "hk_ipo_applications":
            return await self._call(
                p.action, c.hk_share_ipo_application_list, page=p.page)
        if p.action == "hk_ipo_calendar":
            return await self._call(
                p.action, c.hk_share_ipo_calendar_list, status=p.status)
        return await self._call(
            p.action, c.hk_share_ipo_issue_detail,
            self._need(p.issue_code, "issue_code"))

    # ---------- 资讯 ----------

    @_guard
    async def news(self, **kwargs: Any) -> dict:
        p = HithinkNewsParams(**kwargs)
        c = self.client
        if p.action == "article":
            return await self._call(
                p.action, c.news_article_detail, p.client_type,
                self._need(p.encoded_seq, "encoded_seq"))
        if p.action == "flash_list":
            return await self._call(
                p.action, c.news_flash_list, p.tag_id, p.seq)
        if p.action == "flash_refresh":
            return await self._call(
                p.action, c.news_flash_refresh, p.tag_id, p.seq,
                p.create_time_ms or int(datetime.now(tz=CST).timestamp() * 1000))
        if p.action == "notice":
            return await self._call(
                p.action, c.news_notice_detail, self._need(p.seq, "seq"))
        if p.action == "topic_hot":
            return await self._call(
                p.action, c.news_topic_hot_list, p.tab_id,
                cursor=p.cursor or None, limit=p.limit,
                important_only=p.important_only)
        if p.action == "anomaly":
            end = p.end_date or datetime.now(tz=CST).strftime("%Y-%m-%d")
            begin = p.begin_date or (
                datetime.now(tz=CST) - timedelta(days=30)).strftime("%Y-%m-%d")
            return await self._call(
                p.action, c.news_anomaly_analysis, begin, end,
                p.thscode or None)
        return await self._call(
            p.action, c.news_stock_timeline_list,
            self._need(p.thscode, "thscode"), p.offset or "first", p.size)


__all__ = [
    "HithinkMarketParams", "HithinkFinancialsParams", "HithinkFundParams",
    "HithinkDerivativesParams", "HithinkSpecialParams", "HithinkNewsParams",
    "HithinkTools",
]
