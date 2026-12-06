"""Hithink 定向行情/财务接入 get_quote / get_financial 的兜底测试。"""

from __future__ import annotations

from backend.data.precompute import PrecomputeService
from backend.tools.market import MarketTools
from backend.tools.research import ResearchTools


class FakeSnapshot:
    as_of = "2026-12-07 10:00:00"
    _source = "snapshot"

    def __init__(self, rows: dict | None = None):
        self.rows = rows or {}

    def row(self, symbol: str):
        return self.rows.get(symbol)

    def freshness(self) -> dict:
        return {"is_stale": False}


class FakeHithink:
    available = True

    def __init__(self, *, quotes: dict | None = None,
                 financial: list | None = None,
                 error: Exception | None = None):
        self.quote_data = quotes or {}
        self.financial_data = financial or []
        self.error = error
        self.quote_calls: list[list[str]] = []
        self.financial_calls: list[str] = []

    def quotes(self, symbols):
        self.quote_calls.append(list(symbols))
        if self.error is not None:
            raise self.error
        return self.quote_data

    def financial_indicators(self, symbol):
        self.financial_calls.append(symbol)
        if self.error is not None:
            raise self.error
        return self.financial_data


class FakeProvider:
    def __init__(self, *, rows: list | None = None, error: Exception | None = None):
        self.rows = rows or []
        self.error = error
        self.calls: list[str] = []

    def financial_indicators(self, symbol):
        self.calls.append(symbol)
        if self.error is not None:
            raise self.error
        return self.rows


def snapshot_row() -> dict:
    return {
        "名称": "贵州茅台", "最新价": 1500.0, "涨跌幅": 1.2,
        "成交量": 1_000_000, "量比": 1.1, "换手率": 1.2, "总市值": 2e12,
        "市盈率-动态": 30.0, "市净率": 8.0,
    }


def hithink_quote() -> dict:
    return {
        "600519": {
            "symbol": "600519", "price": 1510.0, "pct_chg": 1.5,
            "data_as_of": "2026-12-07T10:00:00+08:00", "source": "hithink",
        },
    }


async def test_get_quote_uses_snapshot_without_calling_hithink():
    hithink = FakeHithink()
    market = MarketTools(snapshot=FakeSnapshot({"600519": snapshot_row()}),
                         demo_mode=True, hithink=hithink)

    out = await market.get_quote(["600519"])

    assert out["ok"] is True
    assert out["source"] == "snapshot"
    assert out["quotes"][0]["source"] == "snapshot"
    assert hithink.quote_calls == []


async def test_get_quote_falls_back_to_hithink_for_missing_symbol():
    hithink = FakeHithink(quotes=hithink_quote())
    market = MarketTools(snapshot=FakeSnapshot(), demo_mode=True, hithink=hithink)

    out = await market.get_quote(["600519"])

    assert out["ok"] is True
    assert out["source"] == "hithink"
    q = out["quotes"][0]
    assert q["price"] == 1510.0
    assert q["source"] == "hithink"
    assert q["data_as_of"].startswith("2026-12-07")
    assert hithink.quote_calls == [["600519"]]


async def test_get_quote_reports_mixed_sources():
    hithink = FakeHithink(quotes={"000001": {
        "symbol": "000001", "price": 12.0, "pct_chg": 0.8,
        "data_as_of": "2026-12-07T10:00:00+08:00", "source": "hithink",
    }})
    market = MarketTools(snapshot=FakeSnapshot({"600519": snapshot_row()}),
                         demo_mode=True, hithink=hithink)

    out = await market.get_quote(["600519", "000001"])

    assert out["source"] == "snapshot+hithink"
    assert [q["symbol"] for q in out["quotes"]] == ["600519", "000001"]
    assert hithink.quote_calls == [["000001"]]


async def test_get_quote_hithink_error_degrades_gracefully():
    hithink = FakeHithink(error=RuntimeError("down"))
    market = MarketTools(snapshot=FakeSnapshot(), demo_mode=True, hithink=hithink)

    out = await market.get_quote(["600519"])

    assert out["ok"] is False
    assert "同花顺兜底也未返回" in out["quotes"][0]["reason"]


async def test_get_quote_zero_price_is_not_ok():
    hithink = FakeHithink(quotes={"600519": {
        "symbol": "600519", "price": 0, "pct_chg": 0,
        "data_as_of": "", "source": "hithink",
    }})
    market = MarketTools(snapshot=FakeSnapshot(), demo_mode=True, hithink=hithink)

    out = await market.get_quote(["600519"])

    assert out["ok"] is False
    assert out["quotes"][0]["reason"] == "无成交或停牌"


async def test_get_financial_primary_success_does_not_call_hithink():
    hithink = FakeHithink(financial=[{"index_id": "x"}])
    market = MarketTools(snapshot=FakeSnapshot(), demo_mode=True)
    market.provider = FakeProvider(rows=[{"营业收入": 100}])
    research = ResearchTools(market, None, PrecomputeService(), hithink=hithink)

    out = await research.get_financial("600519")

    assert out["ok"] is True
    assert out["source"] == "primary"
    assert out["indicators"][0]["营业收入"] == 100
    assert hithink.financial_calls == []


async def test_get_financial_falls_back_to_hithink():
    hithink = FakeHithink(financial=[{"index_id": "x", "value": "1"}])
    market = MarketTools(snapshot=FakeSnapshot(), demo_mode=True)
    market.provider = FakeProvider(error=RuntimeError("primary down"))
    research = ResearchTools(market, None, PrecomputeService(), hithink=hithink)

    out = await research.get_financial("600519")

    assert out["ok"] is True
    assert out["source"] == "hithink"
    assert out["indicators"] == [{"index_id": "x", "value": "1"}]
    assert hithink.financial_calls == ["600519"]


async def test_get_financial_both_sources_fail():
    hithink = FakeHithink(error=RuntimeError("hithink down"))
    market = MarketTools(snapshot=FakeSnapshot(), demo_mode=True)
    market.provider = FakeProvider(error=RuntimeError("primary down"))
    research = ResearchTools(market, None, PrecomputeService(), hithink=hithink)

    out = await research.get_financial("600519")

    assert out["ok"] is False
    assert "主源" in out["reason"]
    assert "同花顺" in out["reason"]


async def test_get_financial_empty_primary_falls_back():
    hithink = FakeHithink(financial=[{"index_id": "y"}])
    market = MarketTools(snapshot=FakeSnapshot(), demo_mode=True)
    market.provider = FakeProvider(rows=[])
    research = ResearchTools(market, None, PrecomputeService(), hithink=hithink)

    out = await research.get_financial("600519")

    assert out["ok"] is True
    assert out["source"] == "hithink"
    assert hithink.financial_calls == ["600519"]
