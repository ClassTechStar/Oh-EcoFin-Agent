"""可选 Tushare Pro 行情源。

仅使用标准库 HTTP + pandas，不强制安装 ``tushare`` SDK。token 只放在 POST
JSON 中，不写入日志；所有上游错误都转换成不含响应正文的可读异常。

注入协议：
- ``http_client``：实现 ``post(url, json=..., timeout=...)``；
- ``transport``：接收 ``{"url", "json", "timeout"}`` 并返回响应/dict，
  也兼容 ``(url, json=..., timeout=...)`` 形式的可调用对象及 httpx transport。
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Callable
from typing import Any

import pandas as pd

from backend.data.providers.base import (
    PRICE_COLUMNS,
    SPOT_COLUMNS,
    MarketDataProvider,
    ProviderUnavailable,
    normalize_daily,
)

logger = logging.getLogger(__name__)

_ENDPOINT = "https://api.tushare.pro"
_DAILY_FIELDS = "ts_code,trade_date,open,high,low,close,vol,amount"
_RT_FIELDS = ("ts_code,name,pre_close,open,high,low,close,vol,amount,trade_time")


def _ts_code(symbol: str) -> str:
    value = str(symbol or "").strip().upper()
    if "." in value:
        return value
    code = value.zfill(6)
    if code.startswith(("4", "8", "9")):
        exchange = "BJ"
    elif code.startswith(("5", "6", "9")):
        exchange = "SH"
    else:
        exchange = "SZ"
    return f"{code}.{exchange}"


def _iso_dates(values: pd.Series) -> pd.Series:
    return pd.to_datetime(values.astype(str), errors="coerce").dt.strftime("%Y-%m-%d")


class TushareSource(MarketDataProvider):
    """Tushare 日线与 A 股实时日线快照；无 token 时 ``available=False``。"""

    name = "tushare"
    CAPABILITIES = frozenset({"spot_all", "daily_bar"})

    def __init__(self, token: str | None = None, *,
                 http_client: Any | None = None,
                 transport: Callable[[dict[str, Any]], Any] | Any | None = None,
                 timeout: float = 3.0,
                 clock: Callable[[], Any] | None = None):
        self._token = str(token or "").strip()
        self._http_client = http_client
        self._transport = transport
        self.timeout = float(timeout)
        self._clock = clock or (lambda: pd.Timestamp.now())
        self.last_source = "none"

    @property
    def available(self) -> bool:
        return bool(self._token)

    def _require_token(self) -> None:
        if not self.available:
            raise ProviderUnavailable(
                "Tushare 未配置 token，数据源不可用",
                hint="配置 FINAGENT_TUSHARE_TOKEN（或设置页 tushare_token），"
                     "或继续使用东财/新浪/冻结卡带",
            )

    # ---------- HTTP / 协议 ----------

    def _post(self, payload: dict[str, Any]) -> Any:
        self._require_token()
        if self._http_client is not None:
            return self._http_client.post(_ENDPOINT, json=payload, timeout=self.timeout)

        transport = self._transport
        if transport is None:
            import requests

            return requests.post(_ENDPOINT, json=payload, timeout=self.timeout)

        if hasattr(transport, "post"):
            return transport.post(_ENDPOINT, json=payload, timeout=self.timeout)

        if hasattr(transport, "handle_request"):
            import httpx

            if self._http_client is None:
                self._http_client = httpx.Client(transport=transport, timeout=self.timeout)
            return self._http_client.post(_ENDPOINT, json=payload)

        request = {"url": _ENDPOINT, "json": payload, "timeout": self.timeout}
        if self._accepts_url_kwargs(transport):
            return transport(_ENDPOINT, json=payload, timeout=self.timeout)
        return transport(request)

    @staticmethod
    def _accepts_url_kwargs(transport: Callable[..., Any]) -> bool:
        try:
            signature = inspect.signature(transport)
        except (TypeError, ValueError):
            return False
        parameters = list(signature.parameters.values())
        if not parameters:
            return False
        first = parameters[0]
        return first.name in {"url", "endpoint"} or any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters)

    def _call(self, api_name: str, params: dict[str, Any], fields: str) -> pd.DataFrame:
        self._require_token()
        try:
            response = self._post({
                "api_name": api_name,
                "token": self._token,
                "params": params,
                "fields": fields,
            })
        except Exception as exc:
            if isinstance(exc, (TimeoutError,)) or "timeout" in type(exc).__name__.lower():
                raise ProviderUnavailable(
                    f"Tushare {api_name} 请求超时",
                    hint="检查网络/代理，或等待自动降级到下一数据源",
                ) from None
            raise ProviderUnavailable(
                f"Tushare {api_name} 网络请求失败（{type(exc).__name__}）",
                hint="检查网络/代理，或等待自动降级到下一数据源",
            ) from None

        status = int(getattr(response, "status_code", 200) or 200)
        if status in (401, 403):
            raise ProviderUnavailable(
                f"Tushare 鉴权失败（HTTP {status}）",
                hint="检查 tushare_token 是否有效；不会在日志中输出 token",
            )
        if status == 429:
            raise ProviderUnavailable(
                "Tushare 触发限流（HTTP 429）",
                hint="降低请求频率，或等待自动降级到下一数据源",
            )
        if status >= 400:
            raise ProviderUnavailable(f"Tushare HTTP {status}，接口暂不可用")

        try:
            body = response if isinstance(response, dict) else response.json()
        except Exception:
            raise ProviderUnavailable("Tushare 响应不是合法 JSON") from None
        if not isinstance(body, dict):
            raise ProviderUnavailable("Tushare 响应结构异常")

        if body.get("code") not in (0, None):
            message = str(body.get("msg") or "")
            try:
                error_code = int(body.get("code"))
            except (TypeError, ValueError):
                error_code = 0
            if error_code == 429 or error_code == 40203 or any(
                    word in message for word in ("频率", "限流", "频次", "每分钟", "次数")):
                raise ProviderUnavailable(
                    f"Tushare {api_name} 接口限流",
                    hint="降低请求频率或确认账户积分/权限后重试",
                )
            if error_code in (401, 403) or any(
                    word in message for word in ("token", "TOKEN", "权限", "认证", "鉴权")):
                raise ProviderUnavailable(
                    f"Tushare {api_name} 鉴权或权限不足",
                    hint="检查 token、接口权限与积分；原始响应不会写入日志",
                )
            raise ProviderUnavailable(
                f"Tushare {api_name} 接口返回错误",
                hint="检查参数、账户积分/权限，或稍后重试",
            )

        data = body.get("data") or {}
        columns = data.get("fields") or []
        items = data.get("items") or []
        if not items:
            raise ProviderUnavailable(
                f"Tushare {api_name} 返回空数据",
                hint="可能是停牌、非交易日、代码错误或权限不足；可降级到其他行情源",
            )
        try:
            if isinstance(items[0], dict):
                frame = pd.DataFrame(items)
            else:
                frame = pd.DataFrame(items, columns=columns)
        except (TypeError, ValueError, KeyError):
            raise ProviderUnavailable(f"Tushare {api_name} 数据结构异常") from None
        if frame.empty:
            raise ProviderUnavailable(f"Tushare {api_name} 返回空数据")
        return frame

    # ---------- 日线 ----------

    def daily_bar(self, symbol: str, days: int = 120, adjust: str = "hfq") -> pd.DataFrame:
        code = _ts_code(symbol)
        end = pd.Timestamp(self._clock())
        start = end - pd.Timedelta(days=max(days * 2, 365))
        start_date = start.strftime("%Y%m%d")
        end_date = end.strftime("%Y%m%d")
        params = {"ts_code": code, "start_date": start_date, "end_date": end_date}
        raw = self._call("daily", params, _DAILY_FIELDS)
        if "trade_date" in raw.columns:
            raw["trade_date"] = _iso_dates(raw["trade_date"])
        rename = {"trade_date": "date", "vol": "volume"}
        if "amount" in raw.columns:
            # Tushare daily.amount 单位为千元；东财/卡带规范为元。
            raw["amount"] = pd.to_numeric(raw["amount"], errors="coerce") * 1000.0
        out = normalize_daily(raw, rename)

        if adjust in ("hfq", "qfq"):
            factors = self._call(
                "adj_factor", params, "ts_code,trade_date,adj_factor")
            out = self._apply_adjustment(out, factors, adjust)

        out = out.tail(days).reset_index(drop=True)[PRICE_COLUMNS].copy()
        out.attrs["source"] = "tushare"
        self.last_source = "tushare"
        return out

    @staticmethod
    def _apply_adjustment(out: pd.DataFrame, factors: pd.DataFrame,
                          adjust: str) -> pd.DataFrame:
        if "trade_date" not in factors.columns or "adj_factor" not in factors.columns:
            raise ProviderUnavailable("Tushare 复权因子缺 trade_date/adj_factor 列")
        factor_frame = pd.DataFrame({
            "date": _iso_dates(factors["trade_date"]),
            "factor": pd.to_numeric(factors["adj_factor"], errors="coerce"),
        }).dropna().sort_values("date").drop_duplicates("date", keep="last")
        if factor_frame.empty or (factor_frame["factor"] <= 0).any():
            raise ProviderUnavailable("Tushare 复权因子为空或非法")

        indexed = out.sort_values("date").copy()
        values = indexed["date"].map(factor_frame.set_index("date")["factor"])
        values = values.ffill().bfill()
        if values.isna().any():
            raise ProviderUnavailable("Tushare 日线缺少对应复权因子")
        if adjust == "qfq":
            values = values / factor_frame["factor"].iloc[-1]
        for column in ("open", "high", "low", "close"):
            indexed[column] = pd.to_numeric(indexed[column], errors="coerce") * values
        return indexed.sort_values("date").reset_index(drop=True)

    # ---------- 快照 ----------

    def spot_all(self) -> pd.DataFrame:
        raw = self._call(
            "rt_k", {"ts_code": "6*.SH,0*.SZ,3*.SZ,4*.BJ,8*.BJ"}, _RT_FIELDS)
        if "ts_code" not in raw.columns:
            raise ProviderUnavailable("Tushare 快照缺 ts_code 列")

        out = raw.copy()
        out["symbol"] = out["ts_code"].astype(str).str.split(".").str[0].str.zfill(6)
        out["name"] = out["name"] if "name" in out.columns else ""
        if "close" in out.columns:
            out["price"] = pd.to_numeric(out["close"], errors="coerce")
        else:
            out["price"] = float("nan")
        if "pct_chg" not in out.columns:
            pre_close = pd.to_numeric(out["pre_close"], errors="coerce") \
                if "pre_close" in out.columns else float("nan")
            out["pct_chg"] = (out["price"] / pre_close - 1.0) * 100.0
        if "vol" in out.columns and "volume" not in out.columns:
            out["volume"] = out["vol"]
        if "trade_time" in out.columns:
            out["ts"] = out["trade_time"]
        elif "trade_date" in out.columns:
            out["ts"] = out["trade_date"]
        else:
            out["ts"] = ""

        for column in ("price", "pct_chg", "volume", "amount", "turnover",
                       "volume_ratio", "market_cap", "pe", "pb"):
            if column in out.columns:
                out[column] = pd.to_numeric(out[column], errors="coerce")
            else:
                out[column] = float("nan")
        out["name"] = out["name"].fillna("").astype(str)
        out["ts"] = out["ts"].fillna("").astype(str)
        out = out.dropna(subset=["price"]).reset_index(drop=True)
        if out.empty:
            raise ProviderUnavailable("Tushare 快照无有效价格数据")

        self.last_source = "tushare"
        result = out[SPOT_COLUMNS].copy()
        result.attrs["source"] = "tushare"
        return result


__all__ = ["TushareSource"]
