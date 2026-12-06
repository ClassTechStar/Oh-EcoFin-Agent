"""同花顺数据源的 MarketDataProvider 适配。

设计边界：
- 不替换现有 AKShare 全市场快照主链路（Hithink 全市场分页成本高）；
- 只提供定向日线、财务指标与估值能力，供工具层或按需装配使用；
- 所有字段在本层归一，上层继续只认 ``PRICE_COLUMNS`` / ``SPOT_COLUMNS``。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import pandas as pd

from backend.data.providers.base import (
    PRICE_COLUMNS,
    MarketDataProvider,
    ProviderUnavailable,
)
from backend.integrations.hithink import client as hithink_client

logger = logging.getLogger(__name__)

CST = timezone(timedelta(hours=8))


def to_thscode(symbol: str) -> str:
    """6 位 A 股代码 → 带交易所后缀的 thscode；已带后缀则原样返回。"""
    raw = str(symbol or "").strip().upper()
    if not raw:
        raise ValueError("symbol 不能为空")
    if "." in raw:
        return raw
    code = raw.zfill(6)
    if not code.isdigit() or len(code) != 6:
        raise ValueError(f"非法 A 股代码: {symbol!r}")
    if code.startswith(("5", "6", "9")):
        suffix = "SH"
    elif code.startswith(("0", "1", "2", "3")):
        suffix = "SZ"
    elif code.startswith(("4", "8")):
        suffix = "BJ"
    else:
        raise ValueError(f"无法判断交易所后缀: {symbol!r}")
    return f"{code}.{suffix}"


def _ms_to_date(ms: int) -> str:
    return datetime.fromtimestamp(int(ms) / 1000, tz=CST).strftime("%Y-%m-%d")


def _ms_to_iso(ms: int | None) -> str:
    if not ms:
        return ""
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=CST).isoformat()
    except (OverflowError, OSError, ValueError):
        return ""


def _latest_report() -> str:
    """当前日期下最可能已披露的报告期（YYYY-Q）。"""
    now = datetime.now(tz=CST)
    quarter = (now.month - 1) // 3 + 1
    return f"{now.year}-{quarter}"


class HithinkProvider(MarketDataProvider):
    """同花顺定向行情/财务数据源。

    ``spot_all`` 明确不支持：全市场快照请继续使用 AKShare/东财链路；
    本 Provider 面向单标的日线、财务指标和估值查询。
    """

    name = "hithink"
    CAPABILITIES = frozenset({"daily_bar", "financial", "valuation"})

    def __init__(self, client_module=hithink_client, *,
                 timeout_seconds: int | None = None,
                 api_key: str | None = None):
        self.client = client_module
        if timeout_seconds is not None or api_key is not None:
            self.client.configure(timeout=timeout_seconds, api_key=api_key)
        self.last_source = "hithink"

    @property
    def available(self) -> bool:
        try:
            return bool(self.client.api_key_configured())
        except Exception:  # 凭证读取异常不应拖垮健康检查
            return False

    def _set_source(self, df: pd.DataFrame) -> pd.DataFrame:
        df.attrs["source"] = "hithink"
        self.last_source = "hithink"
        return df

    def spot_all(self) -> pd.DataFrame:
        raise ProviderUnavailable(
            "同花顺数据源不提供全市场快照",
            hint="全市场快照继续使用 AKShare/东财链路；单标的行情请调用 hithink_market",
        )

    def daily_bar(self, symbol: str, days: int = 120, adjust: str = "hfq") -> pd.DataFrame:
        thscode = to_thscode(symbol)
        adjust_map = {"hfq": "backward", "qfq": "forward", "": "none", "none": "none"}
        api_adjust = adjust_map.get(str(adjust).lower(), "backward")
        end = datetime.now(tz=CST)
        start = end - timedelta(days=max(int(days) * 2, 365))
        try:
            bars = self.client.prices_historical(
                thscode,
                int(start.timestamp() * 1000),
                int(end.timestamp() * 1000),
                adjust=api_adjust,
            )
        except Exception as exc:
            raise ProviderUnavailable(
                f"同花顺日线获取失败({thscode}): {type(exc).__name__}: {exc}",
                hint="检查 HITHINK_FINANCE_API_KEY、网络与接口权限",
            ) from exc
        if not bars:
            raise ProviderUnavailable(
                f"同花顺日线返回空数据({thscode})",
                hint="确认标的存在且时间窗口内有交易日",
            )
        rows = [
            {
                "date": _ms_to_date(bar.get("date_ms")),
                "open": bar.get("open_price"),
                "high": bar.get("high_price"),
                "low": bar.get("low_price"),
                "close": bar.get("close_price"),
                "volume": bar.get("volume"),
                "amount": bar.get("turnover"),
            }
            for bar in bars
            if bar.get("date_ms") is not None
        ]
        df = pd.DataFrame(rows)
        for col in ("open", "high", "low", "close", "volume", "amount"):
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df = df.dropna(subset=["close"]).sort_values("date").tail(int(days)).reset_index(drop=True)
        if df.empty:
            raise ProviderUnavailable(f"同花顺日线归一化后为空({thscode})")
        return self._set_source(df[PRICE_COLUMNS])

    def financial_indicators(self, symbol: str) -> list[dict]:
        thscode = to_thscode(symbol)
        try:
            data = self.client.financials_indicators(thscode, _latest_report())
        except Exception as exc:
            raise ProviderUnavailable(
                f"同花顺财务指标获取失败({thscode}): {type(exc).__name__}: {exc}",
                hint="检查报告期是否已披露、账号是否具备财务数据权限",
            ) from exc
        rows: list[dict] = []
        for ability in data.get("abilities", []) if isinstance(data, dict) else []:
            for indicator in ability.get("indicators", []):
                rows.append({
                    "report": data.get("report", ""),
                    "ability": ability.get("ability", ""),
                    "index_id": indicator.get("index_id", ""),
                    "value": indicator.get("value"),
                })
        return rows

    def valuation(self, symbol: str) -> dict:
        """当前 PE/PB/PS/PCF 估值快照（Hithink 扩展能力，不属于基类契约）。"""
        thscode = to_thscode(symbol)
        try:
            data = self.client.a_share_valuations_snapshot([thscode])
        except Exception as exc:
            raise ProviderUnavailable(
                f"同花顺估值获取失败({thscode}): {type(exc).__name__}: {exc}",
                hint="检查 API Key 与估值数据权限",
            ) from exc
        items = data.get("item", []) if isinstance(data, dict) else []
        return items[0] if items else {}

    def quotes(self, symbols: list[str]) -> dict[str, dict]:
        """批量定向行情快照（供 get_quote 在本地快照缺失时兜底）。

        返回 ``{6位代码: 归一化字段}``；Hithink 快照不含中文名、换手率与量比，
        缺失字段保持 None，由调用方决定是否补充。
        """
        thscodes = [to_thscode(symbol) for symbol in symbols]
        if not thscodes:
            return {}
        try:
            data = self.client.prices_snapshot(thscodes)
        except Exception as exc:
            raise ProviderUnavailable(
                f"同花顺行情快照获取失败: {type(exc).__name__}: {exc}",
                hint="检查 HITHINK_FINANCE_API_KEY、网络与接口权限",
            ) from exc
        items = data.get("item", []) if isinstance(data, dict) else data
        timestamp = data.get("timestamp") if isinstance(data, dict) else None
        out: dict[str, dict] = {}
        for item in items or []:
            if not isinstance(item, dict):
                continue
            ticker = str(item.get("ticker") or item.get("thscode", "")).split(".")[0]
            if not ticker:
                continue
            out[ticker] = {
                "symbol": ticker,
                "thscode": item.get("thscode"),
                "price": item.get("last_price"),
                "pct_chg": item.get("price_change_ratio_pct"),
                "volume": item.get("volume"),
                "amount": item.get("turnover"),
                "open": item.get("open_price"),
                "high": item.get("high_price"),
                "low": item.get("low_price"),
                "prev_close": item.get("prev_price"),
                "data_as_of": _ms_to_iso(timestamp),
                "source": "hithink",
            }
        return out
