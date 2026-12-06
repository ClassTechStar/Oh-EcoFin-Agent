"""同花顺 Provider 适配测试（注入 fake client，零网络）。"""

from __future__ import annotations

import re

import pytest

from backend.data.providers.base import PRICE_COLUMNS, ProviderUnavailable
from backend.integrations.hithink.provider import HithinkProvider, to_thscode


class FakeClient:
    def __init__(self, *, bars=None, indicators=None, valuation=None,
                 quote_data=None, error: Exception | None = None):
        self.bars = bars if bars is not None else []
        self.indicators = indicators if indicators is not None else {}
        self.valuation = valuation if valuation is not None else {}
        self.quote_data = quote_data if quote_data is not None else {}
        self.error = error
        self.calls: list[tuple] = []
        self.configured: dict = {}

    def configure(self, **kwargs):
        self.configured.update(kwargs)

    def api_key_configured(self) -> bool:
        return True

    def prices_historical(self, thscode, start_ms, end_ms, **kwargs):
        self.calls.append(("prices_historical", thscode, start_ms, end_ms, kwargs))
        if self.error is not None:
            raise self.error
        return self.bars

    def financials_indicators(self, thscode, report):
        self.calls.append(("financials_indicators", thscode, report))
        if self.error is not None:
            raise self.error
        return self.indicators

    def a_share_valuations_snapshot(self, thscodes):
        self.calls.append(("a_share_valuations_snapshot", list(thscodes)))
        if self.error is not None:
            raise self.error
        return self.valuation

    def prices_snapshot(self, thscodes):
        self.calls.append(("prices_snapshot", list(thscodes)))
        if self.error is not None:
            raise self.error
        return self.quote_data


def bars() -> list[dict]:
    return [
        {
            "date_ms": 1704067200000,
            "open_price": 10.0,
            "high_price": 10.8,
            "low_price": 9.9,
            "close_price": 10.5,
            "volume": 1000,
            "turnover": 10500,
        },
        {
            "date_ms": 1704153600000,
            "open_price": 10.5,
            "high_price": 11.0,
            "low_price": 10.2,
            "close_price": 10.8,
            "volume": 1200,
            "turnover": 12960,
        },
    ]


def test_to_thscode_mapping():
    assert to_thscode("600519") == "600519.SH"
    assert to_thscode("510300") == "510300.SH"
    assert to_thscode("000001") == "000001.SZ"
    assert to_thscode("300750") == "300750.SZ"
    assert to_thscode("830799") == "830799.BJ"
    assert to_thscode("600519.sh") == "600519.SH"
    assert to_thscode("600519.SH") == "600519.SH"


@pytest.mark.parametrize("value", ["", "ABC", "0000000"])
def test_to_thscode_rejects_invalid(value):
    with pytest.raises(ValueError):
        to_thscode(value)


def test_capabilities_exclude_full_market_snapshot():
    assert "daily_bar" in HithinkProvider.CAPABILITIES
    assert "financial" in HithinkProvider.CAPABILITIES
    assert "valuation" in HithinkProvider.CAPABILITIES
    assert "spot_all" not in HithinkProvider.CAPABILITIES


def test_spot_all_is_explicitly_unsupported():
    provider = HithinkProvider(client_module=FakeClient())
    with pytest.raises(ProviderUnavailable, match="不提供全市场快照"):
        provider.spot_all()


def test_daily_bar_normalizes_columns_and_source():
    fake = FakeClient(bars=bars())
    provider = HithinkProvider(client_module=fake)

    df = provider.daily_bar("600519", days=120)

    assert list(df.columns) == PRICE_COLUMNS
    assert df.iloc[0]["date"] == "2024-01-01"
    assert df.iloc[-1]["close"] == pytest.approx(10.8)
    assert df.attrs["source"] == "hithink"
    _, thscode, start_ms, end_ms, kwargs = fake.calls[0]
    assert thscode == "600519.SH"
    assert start_ms < end_ms
    assert kwargs["adjust"] == "backward"


@pytest.mark.parametrize("adjust,expected", [
    ("hfq", "backward"), ("qfq", "forward"), ("none", "none"), ("", "none"),
])
def test_daily_bar_adjust_mapping(adjust, expected):
    fake = FakeClient(bars=bars())
    provider = HithinkProvider(client_module=fake)
    provider.daily_bar("600519", days=10, adjust=adjust)
    assert fake.calls[0][-1]["adjust"] == expected


def test_daily_bar_empty_and_error_raise_provider_unavailable():
    provider = HithinkProvider(client_module=FakeClient(bars=[]))
    with pytest.raises(ProviderUnavailable, match="返回空数据"):
        provider.daily_bar("600519")

    provider = HithinkProvider(client_module=FakeClient(error=RuntimeError("down")))
    with pytest.raises(ProviderUnavailable, match="同花顺日线获取失败"):
        provider.daily_bar("600519")


def test_financial_indicators_flattens_abilities():
    fake = FakeClient(indicators={
        "thscode": "600519.SH",
        "report": "2025-1",
        "abilities": [
            {"ability": "growth", "indicators": [
                {"index_id": "total_assets_growth_ratio", "value": "1.2"},
            ]},
            {"ability": "profitability", "indicators": [
                {"index_id": "sale_gross_margin", "value": None},
            ]},
        ],
    })
    provider = HithinkProvider(client_module=fake)

    rows = provider.financial_indicators("600519")

    assert rows == [
        {"report": "2025-1", "ability": "growth",
         "index_id": "total_assets_growth_ratio", "value": "1.2"},
        {"report": "2025-1", "ability": "profitability",
         "index_id": "sale_gross_margin", "value": None},
    ]
    assert re.fullmatch(r"\d{4}-[1-4]", fake.calls[0][2])


def test_financial_indicators_error_raises_provider_unavailable():
    provider = HithinkProvider(client_module=FakeClient(error=RuntimeError("down")))
    with pytest.raises(ProviderUnavailable, match="同花顺财务指标获取失败"):
        provider.financial_indicators("600519")


def test_valuation_returns_first_item():
    fake = FakeClient(valuation={"item": [
        {"thscode": "600519.SH", "pe_ttm": 20.1, "pb_mrq": 7.2},
    ]})
    provider = HithinkProvider(client_module=fake)

    assert provider.valuation("600519") == {
        "thscode": "600519.SH", "pe_ttm": 20.1, "pb_mrq": 7.2,
    }
    assert fake.calls[0] == ("a_share_valuations_snapshot", ["600519.SH"])


def test_valuation_empty_and_error():
    provider = HithinkProvider(client_module=FakeClient(valuation={"item": []}))
    assert provider.valuation("600519") == {}

    provider = HithinkProvider(client_module=FakeClient(error=RuntimeError("down")))
    with pytest.raises(ProviderUnavailable, match="同花顺估值获取失败"):
        provider.valuation("600519")


def test_quotes_normalizes_and_maps_symbols():
    fake = FakeClient(quote_data={
        "timestamp": 1704067200000,
        "item": [{
            "thscode": "600519.SH", "ticker": "600519",
            "last_price": 10.5, "price_change_ratio_pct": 1.2,
            "volume": 100, "turnover": 1050,
            "open_price": 10.0, "high_price": 10.8,
            "low_price": 9.9, "prev_price": 10.3,
        }],
    })
    provider = HithinkProvider(client_module=fake)

    out = provider.quotes(["600519"])

    assert out["600519"]["price"] == 10.5
    assert out["600519"]["pct_chg"] == 1.2
    assert out["600519"]["source"] == "hithink"
    assert out["600519"]["data_as_of"].startswith("2024-01-01T08:00:00+08:00")
    assert fake.calls[0] == ("prices_snapshot", ["600519.SH"])


def test_quotes_empty_and_error():
    provider = HithinkProvider(client_module=FakeClient())
    assert provider.quotes([]) == {}

    provider = HithinkProvider(client_module=FakeClient(error=RuntimeError("down")))
    with pytest.raises(ProviderUnavailable, match="同花顺行情快照获取失败"):
        provider.quotes(["600519"])
