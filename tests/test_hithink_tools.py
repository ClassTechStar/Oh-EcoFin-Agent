"""同花顺工具面测试（fake client，零网络）。

覆盖正常路由、参数校验、业务错误、连接错误、截断与 data_as_of。
"""

from __future__ import annotations

import re

from backend.integrations.hithink.client import FuyaoApiError
from backend.integrations.hithink.tools import HithinkTools


class FakeClient:
    def __init__(self, **overrides):
        self.overrides = overrides
        self.calls: list[tuple[str, tuple, dict]] = []
        self.configured: dict = {}

    def configure(self, **kwargs):
        self.configured.update(kwargs)

    def api_key_configured(self) -> bool:
        return True

    def __getattr__(self, name: str):
        def fn(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            value = self.overrides.get(name, {"item": [], "timestamp": 1704067200000})
            if isinstance(value, Exception):
                raise value
            return value

        return fn


def make_tools(**overrides) -> tuple[HithinkTools, FakeClient]:
    fake = FakeClient(**overrides)
    return HithinkTools(client_module=fake, api_key="test-key"), fake


async def test_market_search_forces_remote_and_reports_source():
    tools, fake = make_tools()
    out = await tools.market(action="search", q="贵州茅台", limit=5)

    assert out["ok"] is True
    assert out["source"] == "hithink"
    assert out["action"] == "search"
    name, args, kwargs = fake.calls[-1]
    assert name == "tickers_search"
    assert args == ("贵州茅台",)
    assert kwargs["limit"] == 5
    assert kwargs["use_cache"] is False
    assert kwargs["remote"] is True


async def test_market_quote_and_kline_route():
    tools, fake = make_tools()
    await tools.market(action="quote", thscodes=["600519.SH"])
    name, args, kwargs = fake.calls[-1]
    assert name == "prices_snapshot"
    assert args == (["600519.SH"],)
    assert kwargs == {"limit": 20, "offset": 0}

    await tools.market(action="kline", thscode="600519.SH", days=30,
                       adjust="forward")
    name, args, kwargs = fake.calls[-1]
    assert name == "prices_historical"
    assert args[0] == "600519.SH"
    assert args[1] < args[2]
    assert kwargs["adjust"] == "forward"


async def test_market_search_requires_q():
    tools, _ = make_tools()
    out = await tools.market(action="search")
    assert out["ok"] is False
    assert "q 不能为空" in out["error"]


async def test_market_invalid_action_is_structured_error():
    tools, _ = make_tools()
    out = await tools.market(action="not-an-action")
    assert out["ok"] is False
    assert "参数错误" in out["error"]


async def test_financials_indicators_and_valuation():
    tools, fake = make_tools()
    await tools.financials(action="indicators", thscode="600519.SH")
    name, args, _ = fake.calls[-1]
    assert name == "financials_indicators"
    assert args[0] == "600519.SH"
    assert re.fullmatch(r"\d{4}-[1-4]", args[1])

    await tools.financials(action="valuation", thscode="600519.SH")
    name, args, _ = fake.calls[-1]
    assert name == "a_share_valuations_snapshot"
    assert args == (["600519.SH"],)


async def test_financials_requires_thscode():
    tools, _ = make_tools()
    out = await tools.financials(action="income")
    assert out["ok"] is False
    assert "thscode 不能为空" in out["error"]


async def test_fund_nav_and_missing_code():
    tools, fake = make_tools()
    await tools.fund(action="nav", thscode="510300.SH")
    name, args, kwargs = fake.calls[-1]
    assert name == "fund_performance_nav"
    assert args == ("510300.SH",)
    assert kwargs == {"range": "year", "nav_type": "unit,adj"}

    out = await tools.fund(action="profile")
    assert out["ok"] is False
    assert "thscode 不能为空" in out["error"]


async def test_derivatives_and_special_routes():
    tools, fake = make_tools()
    await tools.derivatives(action="futures_varieties")
    assert fake.calls[-1][0] == "futures_varieties"

    await tools.special(action="limit_up_pool", page=2, size=20)
    name, args, kwargs = fake.calls[-1]
    assert name == "special_data_limit_up_pool"
    assert kwargs == {"date_ms": None, "page": 2, "size": 20}

    out = await tools.special(action="hot_stock_history")
    assert out["ok"] is False
    assert "date 不能为空" in out["error"]


async def test_news_article_and_required_fields():
    tools, fake = make_tools()
    await tools.news(action="article", encoded_seq="abc")
    name, args, _ = fake.calls[-1]
    assert name == "news_article_detail"
    assert args == ("web", "abc")

    out = await tools.news(action="article")
    assert out["ok"] is False
    assert "encoded_seq 不能为空" in out["error"]


async def test_business_error_is_structured():
    tools, _ = make_tools(
        prices_snapshot=FuyaoApiError(1002, "bad param", "req-1"),
    )
    out = await tools.market(action="quote", thscodes=["600519.SH"])
    assert out["ok"] is False
    assert out["code"] == 1002
    assert out["request_id"] == "req-1"
    assert "核对参数与账号权限" in out["hint"]


async def test_connection_error_is_structured():
    tools, _ = make_tools(prices_snapshot=RuntimeError("network down"))
    out = await tools.market(action="quote", thscodes=["600519.SH"])
    assert out["ok"] is False
    assert "RuntimeError" in out["error"]
    assert "HITHINK_FINANCE_API_KEY" in out["hint"]


async def test_truncation_and_data_as_of():
    tools, _ = make_tools(
        tickers_list=[{"i": i} for i in range(5)],
        prices_snapshot={"timestamp": 1704067200000, "item": [{"x": 1}]},
    )
    tools.max_rows = 2

    listed = await tools.market(action="list")
    assert listed["truncated"] is True
    assert listed["total_rows"] == 5
    assert len(listed["data"]) == 2

    quoted = await tools.market(action="quote", thscodes=["600519.SH"])
    assert quoted["data_as_of"].startswith("2024-01-01T08:00:00+08:00")
