"""Tushare 可选源与东财/新浪双挂降级演练（全部使用注入响应，零网络）。"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from types import SimpleNamespace

import pandas as pd
import pytest

from backend.data.providers import AkshareProvider, build_provider
from backend.data.providers.base import PRICE_COLUMNS, SPOT_COLUMNS, ProviderUnavailable
from backend.data.providers.offline_provider import OfflineProvider

TOKEN = "ts-secret-token-123"


def api_payload(fields: list[str], rows: list[list], code: int = 0, msg: str = "") -> dict:
    return {"code": code, "msg": msg, "data": {"fields": fields, "items": rows}}


class FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code

    def json(self) -> dict:
        return self._payload


class FakeTransport:
    """单参数 transport：接收 {url, json, timeout}，返回响应或抛注入异常。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests: list[dict] = []

    def __call__(self, request: dict):
        self.requests.append(request)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, FakeResponse):
            return item
        return FakeResponse(item)


class FakeHttpClient:
    def __init__(self, response):
        self.response = response
        self.calls: list[dict] = []

    def post(self, url, *, json, timeout):
        self.calls.append({"url": url, "json": json, "timeout": timeout})
        return self.response


class StubProvider:
    def __init__(self, name: str, frame: pd.DataFrame | None = None, fail: bool = False,
                 available: bool = True):
        self.name = name
        self.last_source = name
        self._frame = frame
        self._fail = fail
        self.available = available
        self.calls: list[str] = []

    def _result(self):
        self.calls.append(self.name)
        if not self.available:
            raise AssertionError("不可用源不应被调用")
        if self._fail:
            raise ProviderUnavailable(f"{self.name} down")
        return self._frame.copy()

    def spot_all(self):
        return self._result()

    def daily_bar(self, symbol, days=120, adjust="hfq"):
        return self._result()


def daily_frame() -> pd.DataFrame:
    return pd.DataFrame({
        "date": ["2026-12-02", "2026-12-03"],
        "open": [10.0, 10.5], "high": [10.8, 11.0],
        "low": [9.9, 10.2], "close": [10.4, 10.8],
        "volume": [1000.0, 1200.0], "amount": [10400.0, 12960.0],
    })


def spot_frame() -> pd.DataFrame:
    row = {c: float("nan") for c in SPOT_COLUMNS}
    row.update({"symbol": "600519", "name": "贵州茅台", "price": 1500.0,
                "pct_chg": 1.2, "volume": 100.0, "amount": 150000.0})
    row["ts"] = "2026-12-04 10:00:00"
    return pd.DataFrame([row])[SPOT_COLUMNS]


def install_akshare_mocks(monkeypatch, events: list[str], *, spot_ok: str | None = None):
    def em_spot():
        events.append("eastmoney")
        if spot_ok == "eastmoney":
            return pd.DataFrame({"代码": ["600519"], "名称": ["贵州茅台"],
                                 "最新价": [1500.0], "涨跌幅": [1.0],
                                 "成交量": [1], "成交额": [1500.0]})
        raise RuntimeError("eastmoney down")

    def sina_spot():
        events.append("sina")
        if spot_ok == "sina":
            return pd.DataFrame({"代码": ["sh600519"], "名称": ["贵州茅台"],
                                 "最新价": [1500.0], "涨跌幅": [1.0],
                                 "成交量": [1], "成交额": [1500.0]})
        raise RuntimeError("sina down")

    def em_daily(**kwargs):
        events.append("eastmoney_daily")
        raise RuntimeError("eastmoney daily down")

    def sina_daily(**kwargs):
        events.append("sina_daily")
        raise RuntimeError("sina daily down")

    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(
        stock_zh_a_spot_em=em_spot,
        stock_zh_a_spot=sina_spot,
        stock_zh_a_hist=em_daily,
        stock_zh_a_daily=sina_daily,
    ))


def write_cassette(tmp_path: pytest.TempPathFactory) -> OfflineProvider:
    (tmp_path / "klines").mkdir(exist_ok=True)
    rows = daily_frame().to_dict(orient="records")
    (tmp_path / "klines" / "600519.json").write_text(
        json.dumps(rows), encoding="utf-8")
    snapshot = [{
        "symbol": "600519", "name": "贵州茅台", "price": 1500.0,
        "pct_chg": 1.2, "volume": 100.0, "amount": 150000.0,
    }]
    (tmp_path / "snapshot.json").write_text(json.dumps(snapshot), encoding="utf-8")
    return OfflineProvider(tmp_path)


def test_missing_token_unavailable_and_never_calls_transport():
    from backend.data.providers.tushare_source import TushareSource

    def forbidden(request):
        raise AssertionError("无 token 不得发请求")

    source = TushareSource(token="", transport=forbidden)
    assert source.available is False
    with pytest.raises(ProviderUnavailable, match="未配置"):
        source.daily_bar("600519")
    with pytest.raises(ProviderUnavailable, match="未配置"):
        source.spot_all()


def test_daily_bar_normalizes_request_and_columns():
    from backend.data.providers.tushare_source import TushareSource

    payload = api_payload(
        ["ts_code", "trade_date", "open", "high", "low", "close", "vol", "amount"],
        [["600519.SH", "20261203", 10.5, 11.0, 10.2, 10.8, 1200.0, 12960.0],
         ["600519.SH", "20261202", 10.0, 10.8, 9.9, 10.4, 1000.0, 10400.0]],
    )
    transport = FakeTransport([payload])
    source = TushareSource(
        TOKEN, transport=transport, clock=lambda: pd.Timestamp("2026-12-04"))
    out = source.daily_bar("600519", days=1, adjust="")

    assert list(out.columns) == PRICE_COLUMNS
    assert len(out) == 1 and out.iloc[0]["date"] == "2026-12-03"
    assert out.iloc[0]["volume"] == 1200.0
    assert out.iloc[0]["amount"] == 12_960_000.0
    assert out.attrs["source"] == "tushare"
    assert source.last_source == "tushare"
    request = transport.requests[0]
    assert request["json"]["api_name"] == "daily"
    assert request["json"]["token"] == TOKEN
    params = request["json"]["params"]
    assert params["ts_code"] == "600519.SH"
    assert params["end_date"] == "20261204"
    assert len(params["start_date"]) == 8
    assert request["timeout"] <= 5


def test_hfq_daily_applies_adj_factor_without_changing_schema():
    from backend.data.providers.tushare_source import TushareSource

    daily = api_payload(
        ["ts_code", "trade_date", "open", "high", "low", "close", "vol", "amount"],
        [["600519.SH", "20261202", 10.0, 10.8, 9.9, 10.4, 1000.0, 10400.0],
         ["600519.SH", "20261203", 10.5, 11.0, 10.2, 10.8, 1200.0, 12960.0]],
    )
    factors = api_payload(
        ["ts_code", "trade_date", "adj_factor"],
        [["600519.SH", "20261202", 2.0], ["600519.SH", "20261203", 3.0]],
    )
    transport = FakeTransport([daily, factors])
    source = TushareSource(TOKEN, transport=transport)
    out = source.daily_bar("600519", days=2, adjust="hfq")

    assert [r["api_name"] for r in (x["json"] for x in transport.requests)] == [
        "daily", "adj_factor"]
    assert out.iloc[0]["close"] == pytest.approx(20.8)
    assert out.iloc[1]["close"] == pytest.approx(32.4)
    assert list(out.columns) == PRICE_COLUMNS


def test_spot_all_normalizes_and_computes_pct_change():
    from backend.data.providers.tushare_source import TushareSource

    payload = api_payload(
        ["ts_code", "name", "pre_close", "open", "high", "low", "close",
         "vol", "amount", "trade_time"],
        [["600519.SH", "贵州茅台", 1500.0, 1490.0, 1520.0, 1480.0,
          1515.0, 12345.0, 1800000000.0, "2026-12-04 10:00:00"]],
    )
    transport = FakeTransport([payload])
    out = TushareSource(TOKEN, transport=transport).spot_all()

    assert list(out.columns) == SPOT_COLUMNS
    row = out.iloc[0]
    assert row["symbol"] == "600519" and row["price"] == 1515.0
    assert row["pct_chg"] == pytest.approx(1.0)
    assert row["volume"] == 12345.0 and row["amount"] == 1800000000.0
    assert row["ts"] == "2026-12-04 10:00:00"
    assert transport.requests[0]["json"]["api_name"] == "rt_k"


def test_spot_with_minimal_columns_defaults_optional_fields():
    from backend.data.providers.tushare_source import TushareSource

    payload = api_payload(
        ["ts_code", "close"], [["000001.SZ", 10.5]])
    out = TushareSource(TOKEN, transport=FakeTransport([payload])).spot_all()
    assert out.iloc[0]["symbol"] == "000001"
    assert out.iloc[0]["price"] == 10.5
    assert pd.isna(out.iloc[0]["pct_chg"])
    assert out.iloc[0]["name"] == ""


@pytest.mark.parametrize(("code", "message"), [(401, "鉴权"), (40203, "限流")])
def test_numeric_api_error_codes_are_classified(code, message):
    from backend.data.providers.tushare_source import TushareSource

    source = TushareSource(
        TOKEN, transport=FakeTransport([api_payload([], [], code=code)]))
    with pytest.raises(ProviderUnavailable, match=message):
        source.spot_all()


@pytest.mark.parametrize(("status", "message"), [(401, "鉴权"), (429, "限流")])
def test_http_auth_and_rate_limit_errors(status, message, caplog):
    from backend.data.providers.tushare_source import TushareSource

    response = FakeResponse({"msg": f"bad token {TOKEN}"}, status_code=status)
    source = TushareSource(TOKEN, transport=FakeTransport([response]))
    with pytest.raises(ProviderUnavailable, match=message) as exc:
        source.spot_all()
    assert TOKEN not in str(exc.value)
    assert TOKEN not in caplog.text


def test_api_rate_limit_and_empty_data_have_clear_errors():
    from backend.data.providers.tushare_source import TushareSource

    rate_limited = api_payload([], [], code=40203, msg="每分钟访问频率超限")
    source = TushareSource(TOKEN, transport=FakeTransport([rate_limited]))
    with pytest.raises(ProviderUnavailable, match="限流"):
        source.spot_all()

    empty = api_payload([], [])
    source = TushareSource(TOKEN, transport=FakeTransport([empty]))
    with pytest.raises(ProviderUnavailable, match="空"):
        source.daily_bar("600519", adjust="")


def test_timeout_is_wrapped_without_sleeping():
    from backend.data.providers.tushare_source import TushareSource

    source = TushareSource(TOKEN, transport=FakeTransport([TimeoutError("slow")]),
                           timeout=0.01)
    started = time.perf_counter()
    with pytest.raises(ProviderUnavailable, match="超时"):
        source.spot_all()
    assert time.perf_counter() - started < 1.0


def test_injected_http_client_is_supported():
    from backend.data.providers.tushare_source import TushareSource

    response = FakeResponse(api_payload(
        ["ts_code", "trade_date", "open", "high", "low", "close", "vol", "amount"],
        [["000001.SZ", "20261203", 10, 11, 9, 10.5, 100, 1000]]))
    http = FakeHttpClient(response)
    source = TushareSource(TOKEN, http_client=http)
    out = source.daily_bar("000001", days=1, adjust="")
    assert out.iloc[0]["close"] == 10.5
    assert http.calls[0]["json"]["params"]["ts_code"] == "000001.SZ"


@pytest.mark.parametrize(("available_source", "expected_calls"), [
    ("eastmoney", ["eastmoney"]),
    ("sina", ["eastmoney", "sina"]),
])
def test_existing_em_sina_success_path_keeps_actual_source(
        monkeypatch, available_source, expected_calls):
    events: list[str] = []
    install_akshare_mocks(monkeypatch, events, spot_ok=available_source)
    tushare = StubProvider("tushare", spot_frame())
    cassette = StubProvider("cassette", spot_frame())
    provider = AkshareProvider(tushare=tushare, cassette=cassette, tushare_token="")

    out = provider.spot_all()
    assert events == expected_calls
    assert tushare.calls == [] and cassette.calls == []
    assert provider.last_source == available_source
    assert out.attrs["source"] == available_source


def test_unconfigured_tushare_is_skipped_without_transport(monkeypatch):
    from backend.data.providers.tushare_source import TushareSource

    events: list[str] = []
    install_akshare_mocks(monkeypatch, events)

    def forbidden(request):
        raise AssertionError("无 token 不得发请求")

    tushare = TushareSource("", transport=forbidden)
    cassette = StubProvider("cassette", spot_frame())
    provider = AkshareProvider(tushare=tushare, cassette=cassette)
    out = provider.spot_all()
    assert provider.last_source == "cassette"
    assert out.attrs["source"] == "cassette"
    assert cassette.calls == ["cassette"]


def test_spot_double_failure_falls_back_to_tushare_under_5s(monkeypatch):
    events: list[str] = []
    install_akshare_mocks(monkeypatch, events)
    tushare = StubProvider("tushare", spot_frame())
    cassette = StubProvider("cassette", spot_frame())
    provider = AkshareProvider(tushare=tushare, cassette=cassette, tushare_token="")

    started = time.perf_counter()
    out = provider.spot_all()
    elapsed = time.perf_counter() - started

    assert events == ["eastmoney", "sina"]
    assert tushare.calls == ["tushare"] and cassette.calls == []
    assert provider.last_source == "tushare"
    assert out.attrs["source"] == "tushare"
    assert elapsed < 5.0


def test_double_failure_and_tushare_failure_use_real_cassette(monkeypatch, tmp_path):
    events: list[str] = []
    install_akshare_mocks(monkeypatch, events)
    tushare = StubProvider("tushare", fail=True)
    cassette = write_cassette(tmp_path)
    provider = AkshareProvider(tushare=tushare, cassette=cassette, tushare_token="")

    started = time.perf_counter()
    out = provider.spot_all()
    elapsed = time.perf_counter() - started

    assert events == ["eastmoney", "sina"]
    assert provider.last_source == "cassette"
    assert out.attrs["source"] == "cassette"
    assert len(out) == 1 and out.iloc[0]["symbol"] == "600519"
    assert elapsed < 5.0


def test_all_spot_sources_unavailable_raises_and_reports_order(monkeypatch):
    events: list[str] = []
    install_akshare_mocks(monkeypatch, events)
    tushare = StubProvider("tushare", fail=True)
    cassette = StubProvider("cassette", fail=True)
    provider = AkshareProvider(tushare=tushare, cassette=cassette, tushare_token="")

    with pytest.raises(ProviderUnavailable, match="东财.*新浪.*Tushare.*卡带"):
        provider.spot_all()
    assert events == ["eastmoney", "sina"]
    assert tushare.calls == ["tushare"] and cassette.calls == ["cassette"]


def test_daily_chain_and_cassette_source(monkeypatch, tmp_path):
    events: list[str] = []
    install_akshare_mocks(monkeypatch, events)
    tushare = StubProvider("tushare", daily_frame())
    provider = AkshareProvider(
        tushare=tushare, cassette=write_cassette(tmp_path), tushare_token="")
    out = provider.daily_bar("600519", days=2)
    assert events == ["eastmoney_daily", "sina_daily"]
    assert provider.last_source == "tushare"
    assert out.attrs["source"] == "tushare"

    events.clear()
    tushare = StubProvider("tushare", fail=True)
    provider = AkshareProvider(
        tushare=tushare, cassette=write_cassette(tmp_path), tushare_token="")
    out = provider.daily_bar("600519", days=1)
    assert provider.last_source == "cassette"
    assert out.attrs["source"] == "cassette"
    assert len(out) == 1


def test_snapshot_refresh_persists_actual_tushare_source(monkeypatch, tmp_path):
    from backend.data.snapshot import SnapshotService

    events: list[str] = []
    install_akshare_mocks(monkeypatch, events)
    provider = AkshareProvider(
        tushare=StubProvider("tushare", spot_frame()),
        cassette=write_cassette(tmp_path), tushare_token="")
    settings = SimpleNamespace(
        app=SimpleNamespace(demo_mode=False),
        data=SimpleNamespace(rate_limit_rps=1000.0, rate_limit_burst=10),
    )
    snapshot = SnapshotService(settings, calendar=SimpleNamespace(), provider=provider)
    assert asyncio.run(snapshot.refresh_once()) is True
    assert snapshot._source == "tushare"


def test_factory_keeps_demo_offline_and_allows_empty_tushare_token(tmp_path):
    settings = SimpleNamespace(
        app=SimpleNamespace(demo_mode=False),
        data=SimpleNamespace(rate_limit_rps=10.0, rate_limit_burst=2),
        cassette_dir=str(tmp_path),
    )
    provider = build_provider(settings, tushare_token="")
    assert isinstance(provider, AkshareProvider)
    assert provider.tushare.available is False

    settings.app.demo_mode = True
    assert isinstance(build_provider(settings), OfflineProvider)


async def test_market_kline_response_carries_frame_source(tmp_path):
    from backend.tools.market import MarketTools

    provider = write_cassette(tmp_path)
    market = MarketTools(
        snapshot=SimpleNamespace(as_of=""), provider=provider, demo_mode=True)

    raw = await market.get_kline_raw("600519", days=2)
    assert raw.attrs["source"] == "cassette"

    out = await market.get_kline("600519", days=2)
    assert out["ok"] is True
    assert out["source"] == "cassette"


async def test_concurrent_kline_frames_keep_independent_sources():
    from backend.tools.market import MarketTools

    class ConcurrentProvider:
        name = "shared-provider"
        last_source = "stale-shared-value"

        def __init__(self):
            self.barrier = threading.Barrier(2)

        def daily_bar(self, symbol, days=120, adjust="hfq"):
            source = {"600519": "eastmoney", "000001": "sina"}[symbol]
            self.barrier.wait(timeout=2)
            frame = daily_frame()
            frame.attrs["source"] = source
            # 模拟旧实现的共享状态竞争；单次结果不得读取该值。
            self.last_source = source
            return frame

    provider = ConcurrentProvider()
    market = MarketTools(
        snapshot=SimpleNamespace(as_of=""), provider=provider, demo_mode=True)
    symbols = ["600519", "000001"]

    raws = await asyncio.gather(*(market.get_kline_raw(s, days=2) for s in symbols))
    assert [df.attrs["source"] for df in raws] == ["eastmoney", "sina"]
    assert raws[0].attrs is not raws[1].attrs

    market._kline_df_cache.clear()
    outs = await asyncio.gather(*(market.get_kline(s, days=2) for s in symbols))
    assert [out["source"] for out in outs] == ["eastmoney", "sina"]


async def test_akshare_provider_concurrent_daily_sources_stay_on_own_frames(
        monkeypatch):
    from backend.tools.market import MarketTools

    barrier = threading.Barrier(2)

    def em_daily(**kwargs):
        if kwargs["symbol"] == "600519":
            barrier.wait(timeout=2)
            frame = daily_frame().rename(columns={
                "date": "日期", "open": "开盘", "high": "最高", "low": "最低",
                "close": "收盘", "volume": "成交量", "amount": "成交额",
            })
            return frame
        raise RuntimeError("unexpected eastmoney symbol")

    def sina_daily(**kwargs):
        if kwargs["symbol"] == "sz000001":
            barrier.wait(timeout=2)
            return daily_frame()
        raise RuntimeError("unexpected sina symbol")

    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(
        stock_zh_a_hist=em_daily, stock_zh_a_daily=sina_daily))
    provider = AkshareProvider(
        tushare=StubProvider("tushare", fail=True),
        cassette=StubProvider("cassette", fail=True), tushare_token="")
    market = MarketTools(
        snapshot=SimpleNamespace(as_of=""), provider=provider, demo_mode=True)

    async def fetch(symbol):
        raw = await market.get_kline_raw(symbol, days=2)
        out = await market.get_kline(symbol, days=2)
        return raw.attrs["source"], out["source"]

    results = await asyncio.gather(fetch("600519"), fetch("000001"))
    assert results == [("eastmoney", "eastmoney"), ("sina", "sina")]


async def test_market_kline_source_does_not_fall_back_to_last_source():
    from backend.tools.market import MarketTools

    class LegacyProvider:
        name = "legacy-fixed-name"
        last_source = "must-not-be-used"

        def daily_bar(self, symbol, days=120, adjust="hfq"):
            return daily_frame()

    market = MarketTools(
        snapshot=SimpleNamespace(as_of=""), provider=LegacyProvider(), demo_mode=True)
    out = await market.get_kline("600519", days=2)
    assert out["source"] == "legacy-fixed-name"
