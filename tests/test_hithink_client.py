"""同花顺 Financial-API 客户端契约测试（零网络、零密钥）。

覆盖：
- 113 个公开业务函数的 HTTP 路由与参数形态；
- 凭证优先级、配置与重置；
- 业务错误、限流重试、批量请求不重试。
"""

from __future__ import annotations

import inspect

import pytest
import requests

from backend.integrations.hithink import client

_EXCLUDED = {"configure", "reset", "api_key_configured"}
PUBLIC_API = sorted(
    name for name, obj in vars(client).items()
    if inspect.isfunction(obj)
    and obj.__module__ == client.__name__
    and not name.startswith("_")
    and name not in _EXCLUDED
)

_VALUE_BY_NAME = {
    "q": "贵州茅台",
    "thscode": "600519.SH",
    "thscodes": ["600519.SH", "000001.SZ"],
    "start_ms": 1704067200000,
    "end_ms": 1735689600000,
    "report": "2025-1",
    "client_type": "web",
    "encoded_seq": "abc",
    "tag_id": 1,
    "seq": "1",
    "create_time_ms": 1704067200000,
    "tab_id": 1,
    "subscribe": "active",
    "range": "year",
    "manager_id": "m1",
    "report_type": "2025-1",
    "end_date": "2026-10-31",
    "date": "2026-10-12",
    "start_date": "2026-01-01",
    "begin_date": "2026-01-01",
    "market": "sh_sz",
    "status": "upcoming",
    "company": "中信期货",
    "company_id": "c1",
    "variety": "RB",
    "varieties": "RB,HC",
    "department_id": "d1",
    "issue_code": "HK2636",
    "buy_conditions": "{}",
    "sell_conditions": "{}",
    "buy_frequency_type": "day",
    "max_buy_times": 10,
    "per_buy_amount": 10000,
    "indexes": '[{"thscodes": ["510300.SH"], "index_info": [{"index_id": "x"}]}]',
    "time_range": '{"time_type": "year"}',
    "tab": '["1"]',
}

_FORCE_KWARGS = {
    # tickers_search 默认可能命中本地缓存；契约测试强制走 HTTP。
    "tickers_search": {"use_cache": False, "remote": True},
    # 这两个函数要求 thscode/thscodes 二选一，二者均无默认值。
    "fund_performance_returns": {"thscode": "510300.SH"},
    "fund_performance_drawdowns": {"thscode": "510300.SH"},
    # 港股 IPO 日历只接受 subscribable / awaiting_listing。
    "hk_share_ipo_calendar_list": {"status": "subscribable"},
}


@pytest.fixture(autouse=True)
def _isolate_client(monkeypatch, tmp_path):
    client.reset()
    for env_name in ("HITHINK_FINANCE_API_KEY", "FUYAO_TOKEN", "API_KEY"):
        monkeypatch.delenv(env_name, raising=False)
    monkeypatch.setattr(client, "_credential_file_path",
                        lambda: tmp_path / "missing-credentials.env")
    yield
    client.reset()


def _kwargs_for(name: str) -> dict:
    fn = getattr(client, name)
    kwargs: dict = {}
    for pname, param in inspect.signature(fn).parameters.items():
        if param.kind in (inspect.Parameter.VAR_POSITIONAL,
                          inspect.Parameter.VAR_KEYWORD):
            continue
        if param.default is not inspect.Parameter.empty:
            continue
        kwargs[pname] = _VALUE_BY_NAME.get(pname, "600519.SH")
    kwargs.update(_FORCE_KWARGS.get(name, {}))
    return kwargs


def test_public_api_surface_is_complete():
    """上游客户端有 113 个公开业务函数；漂移时测试先红。"""
    assert len(PUBLIC_API) == 113, PUBLIC_API


@pytest.mark.parametrize("name", PUBLIC_API)
def test_public_function_routes_to_api(monkeypatch, name):
    calls: list[tuple[str, dict, bool]] = []

    def fake_get(path: str, params: dict, *, batch: bool = False):
        calls.append((path, params, batch))
        return {}

    monkeypatch.setattr(client, "_get", fake_get)
    result = getattr(client, name)(**_kwargs_for(name))

    assert calls, f"{name} 未发起 HTTP 契约调用"
    for path, params, _ in calls:
        assert path.startswith("/api/"), f"{name} 路由异常: {path}"
        assert isinstance(params, dict)
    assert result is not None


def test_configure_and_reset(tmp_path):
    cache = tmp_path / "tickers.json"
    client.configure(base_url="https://example.test/", timeout=5,
                     api_key="cfg-key", cache_path=cache)
    assert client._default_config.base_url == "https://example.test"
    assert client._default_config.timeout == 5
    assert client._default_config.api_key == "cfg-key"
    assert client._default_config.cache_path == cache

    client.reset()
    assert client._default_config.base_url == client.BASE_URL
    assert client._default_config.api_key == ""
    assert client._default_config.cache_path == client.TICKERS_CACHE_PATH


def test_configured_key_takes_precedence(monkeypatch):
    monkeypatch.setenv("HITHINK_FINANCE_API_KEY", "env-key")
    client.configure(api_key="cfg-key")
    assert client._token() == "cfg-key"


def test_env_key_used(monkeypatch):
    monkeypatch.setenv("HITHINK_FINANCE_API_KEY", "env-key")
    assert client._token() == "env-key"
    assert client.api_key_configured() is True


def test_credential_file_used(monkeypatch, tmp_path):
    path = tmp_path / "credentials.env"
    path.write_text("HITHINK_FINANCE_API_KEY=file-key\n", encoding="utf-8")
    monkeypatch.setattr(client, "_credential_file_path", lambda: path)
    assert client._token() == "file-key"


def test_missing_key_raises_and_reports_not_configured():
    with pytest.raises(RuntimeError, match="HITHINK_FINANCE_API_KEY"):
        client._token()
    assert client.api_key_configured() is False


class _FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        return self.payload


class _FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def get(self, url, params, headers, timeout):
        self.calls.append({"url": url, "params": params,
                           "headers": headers, "timeout": timeout})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_get_success_envelope_and_header():
    session = _FakeSession([_FakeResponse({"code": 0, "data": {"item": [1]}})])
    client.configure(api_key="k", session=session)
    out = client._get("/api/test", {"a": 1, "b": None})
    assert out == {"item": [1]}
    assert session.calls[0]["url"].endswith("/api/test")
    assert session.calls[0]["params"] == {"a": 1}
    assert session.calls[0]["headers"] == {"X-api-key": "k"}


def test_get_business_error_raises():
    session = _FakeSession([_FakeResponse(
        {"code": 1002, "message": "bad param", "request_id": "r1"})])
    client.configure(api_key="k", session=session)
    with pytest.raises(client.FuyaoApiError) as exc:
        client._get("/api/test", {})
    assert exc.value.code == 1002
    assert exc.value.request_id == "r1"


def test_get_retries_rate_limit(monkeypatch):
    monkeypatch.setattr(client.time, "sleep", lambda *_: None)
    session = _FakeSession([
        _FakeResponse({"code": 4001, "message": "rate"}),
        _FakeResponse({"code": 0, "data": {"ok": True}}),
    ])
    client.configure(api_key="k", session=session)
    assert client._get("/api/test", {}) == {"ok": True}
    assert len(session.calls) == 2


def test_batch_request_does_not_retry(monkeypatch):
    monkeypatch.setattr(client.time, "sleep", lambda *_: None)
    session = _FakeSession([_FakeResponse({"code": 4001, "message": "rate"})])
    client.configure(api_key="k", session=session)
    with pytest.raises(client.FuyaoApiError):
        client._get("/api/test", {}, batch=True)
    assert len(session.calls) == 1
