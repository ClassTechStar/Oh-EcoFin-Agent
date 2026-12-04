"""行情 Provider（东财 → 新浪 → Tushare → 冻结卡带）。

列名重映射的唯一收口点：AKShare 列名随版本漂移，必须锁版本 + 在此归一，
上层只认 `PRICE_COLUMNS` / `SPOT_COLUMNS`。Tushare 为可选第三源；未配置
token 时直接跳过，不发起匿名请求。
"""

from __future__ import annotations

import logging
import os

import pandas as pd

from backend.data.providers.base import (
    SPOT_COLUMNS,
    MarketDataProvider,
    ProviderUnavailable,
    normalize_daily,
)
from backend.data.providers.offline_provider import OfflineProvider
from backend.data.providers.tushare_source import TushareSource
from backend.data.ratelimit import TokenBucket
from backend.security.keyring_loader import load_key

logger = logging.getLogger(__name__)

# 东财全市场快照列 → 规范列
_EM_SPOT_MAP = {
    "代码": "symbol", "名称": "name", "最新价": "price", "涨跌幅": "pct_chg",
    "成交量": "volume", "成交额": "amount", "换手率": "turnover",
    "量比": "volume_ratio", "总市值": "market_cap",
    "市盈率-动态": "pe", "市净率": "pb",
}

# 新浪快照列 → 规范列（新浪代码带 sh/sz 前缀，需去前缀）
_SINA_SPOT_MAP = {
    "代码": "symbol", "名称": "name", "最新价": "price", "涨跌幅": "pct_chg",
    "成交量": "volume", "成交额": "amount", "换手率": "turnover",
    "量比": "volume_ratio", "总市值": "market_cap",
    "市盈率": "pe", "市净率": "pb",
}

# 日线列 → 规范列
_DAILY_MAP = {
    "日期": "date", "开盘": "open", "最高": "high", "最低": "low",
    "收盘": "close", "成交量": "volume", "成交额": "amount",
}


class AkshareProvider(MarketDataProvider):
    """生产数据源：东财优先，失败自动切新浪。"""

    name = "akshare"
    CAPABILITIES = frozenset({"spot_all", "daily_bar", "financial"})

    def __init__(self, bucket: TokenBucket | None = None, *,
                 tushare: TushareSource | MarketDataProvider | None = None,
                 cassette: OfflineProvider | MarketDataProvider | None = None,
                 tushare_token: str | None = None,
                 cassette_dir: str | None = None,
                 secret_store=None):
        self.bucket = bucket or TokenBucket(1.0, 3)
        if tushare is None:
            if tushare_token is None:
                token = load_key("tushare_token", secret_store)
                if not token:
                    token = os.environ.get("TUSHARE_TOKEN", "")
            else:
                token = tushare_token
            tushare = TushareSource(token)
        self.tushare = tushare
        if cassette is None:
            if cassette_dir is None:
                # 兼容 app.py 既有直接构造：仍读取同一配置/环境变量，无需改装配。
                from backend.config import load_settings

                cassette_dir = load_settings().cassette_dir
            cassette = OfflineProvider(cassette_dir)
        self.cassette = cassette
        self.last_source = "akshare"

    @staticmethod
    def _available(provider: MarketDataProvider) -> bool:
        return bool(getattr(provider, "available", True))

    def _set_source(self, df: pd.DataFrame, source: str) -> pd.DataFrame:
        # last_source 仅为快照旧调用方保留；单次结果只认 df.attrs，避免并发串源。
        self.last_source = source
        df.attrs["source"] = source
        return df

    def _fallback_error(self, capability: str, errors: list[str]) -> ProviderUnavailable:
        detail = "; ".join(errors)
        return ProviderUnavailable(
            f"东财、新浪、Tushare、卡带{capability}均不可用（{detail}）",
            hint="检查网络/代理、Tushare token/积分与卡带目录，或启用 DEMO_MODE",
        )

    # ---------- 快照 ----------

    def spot_all(self) -> pd.DataFrame:
        errors: list[str] = []
        try:
            import akshare as ak

            df = ak.stock_zh_a_spot_em()
            if df is None or df.empty:
                raise ProviderUnavailable("东财返回空快照")
            out = self._normalize_spot(df, _EM_SPOT_MAP)
            if out.empty:
                raise ProviderUnavailable("东财归一化后为空快照")
            return self._set_source(out, "eastmoney")
        except Exception as e:
            errors.append(f"东财:{type(e).__name__}")
            logger.warning("东财快照失败，降级新浪: %s", e)

        try:
            import akshare as ak

            df = ak.stock_zh_a_spot()
            if df is None or df.empty:
                raise ProviderUnavailable("新浪返回空快照")
            out = self._normalize_spot(df, _SINA_SPOT_MAP)
            if out.empty:
                raise ProviderUnavailable("新浪归一化后为空快照")
            return self._set_source(out, "sina")
        except Exception as e:
            errors.append(f"新浪:{type(e).__name__}")
            logger.warning("新浪快照失败，降级 Tushare: %s", e)

        if self._available(self.tushare):
            try:
                out = self.tushare.spot_all()
                if out is None or out.empty:
                    raise ProviderUnavailable("Tushare 返回空快照")
                return self._set_source(out, "tushare")
            except Exception as e:
                errors.append(f"Tushare:{type(e).__name__}")
                logger.warning("Tushare 快照失败，降级冻结卡带: %s", type(e).__name__)
        else:
            errors.append("Tushare:未配置token")

        try:
            out = self.cassette.spot_all()
            if out is None or out.empty:
                raise ProviderUnavailable("卡带返回空快照")
            source = (out.attrs.get("source")
                      or getattr(self.cassette, "name", "") or "cassette")
            return self._set_source(out, source)
        except Exception as e:
            errors.append(f"卡带:{type(e).__name__}")
            logger.warning("冻结卡带快照失败: %s", type(e).__name__)

        raise self._fallback_error("快照", errors)

    def _normalize_spot(self, df: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
        out = df.rename(columns={k: v for k, v in mapping.items() if k in df.columns}).copy()
        if "symbol" not in out.columns:
            raise ProviderUnavailable("快照缺 symbol 列", hint="AKShare 接口变更，请更新映射表")
        out["symbol"] = (
            out["symbol"].astype(str)
            .str.replace(r"^(sh|sz|bj)", "", regex=True)
            .str.zfill(6)
        )
        for col in ("price", "pct_chg", "volume", "amount", "turnover",
                    "volume_ratio", "market_cap", "pe", "pb"):
            if col in out.columns:
                out[col] = pd.to_numeric(out[col], errors="coerce")
            else:
                out[col] = float("nan")
        for col in ("name", "ts"):
            if col not in out.columns:
                out[col] = ""
        return out[SPOT_COLUMNS]

    # ---------- 日线 ----------

    def daily_bar(self, symbol: str, days: int = 120, adjust: str = "hfq") -> pd.DataFrame:
        code = str(symbol).zfill(6)
        end = pd.Timestamp.now()
        start = end - pd.Timedelta(days=max(days * 2, 365))  # 预留非交易日
        start_date = start.strftime("%Y%m%d")
        end_date = end.strftime("%Y%m%d")
        errors: list[str] = []

        try:
            import akshare as ak

            df = ak.stock_zh_a_hist(
                symbol=code, period="daily", start_date=start_date,
                end_date=end_date, adjust=adjust,
            )
            if df is None or df.empty:
                raise ProviderUnavailable("东财日线返回空数据")
            out = normalize_daily(df, _DAILY_MAP).tail(days).reset_index(drop=True)
            if out.empty:
                raise ProviderUnavailable("东财日线归一化后为空")
            return self._set_source(out, "eastmoney")
        except Exception as e:
            errors.append(f"东财:{type(e).__name__}")
            logger.warning("东财日线失败(%s)，降级新浪: %s", code, type(e).__name__)

        try:
            import akshare as ak

            prefix = "sh" if code.startswith(("5", "6", "9")) else \
                "bj" if code.startswith(("4", "8")) else "sz"
            df = ak.stock_zh_a_daily(
                symbol=f"{prefix}{code}", start_date=start_date,
                end_date=end_date, adjust=adjust,
            )
            if df is None or df.empty:
                raise ProviderUnavailable("新浪日线返回空数据")
            out = normalize_daily(df, {}).tail(days).reset_index(drop=True)
            if out.empty:
                raise ProviderUnavailable("新浪日线归一化后为空")
            return self._set_source(out, "sina")
        except Exception as e:
            errors.append(f"新浪:{type(e).__name__}")
            logger.warning("新浪日线失败(%s)，降级 Tushare: %s", code, type(e).__name__)

        if self._available(self.tushare):
            try:
                out = self.tushare.daily_bar(code, days=days, adjust=adjust)
                if out is None or out.empty:
                    raise ProviderUnavailable("Tushare 日线返回空数据")
                return self._set_source(out, "tushare")
            except Exception as e:
                errors.append(f"Tushare:{type(e).__name__}")
                logger.warning("Tushare 日线失败(%s)，降级冻结卡带: %s",
                               code, type(e).__name__)
        else:
            errors.append("Tushare:未配置token")

        try:
            out = self.cassette.daily_bar(code, days=days, adjust=adjust)
            if out is None or out.empty:
                raise ProviderUnavailable("卡带日线返回空数据")
            source = (out.attrs.get("source")
                      or getattr(self.cassette, "name", "") or "cassette")
            return self._set_source(out, source)
        except Exception as e:
            errors.append(f"卡带:{type(e).__name__}")
            logger.warning("冻结卡带日线失败(%s): %s", code, type(e).__name__)

        raise self._fallback_error(f"日线({code})", errors)

    # ---------- 财务 ----------

    def financial_indicators(self, symbol: str) -> list[dict]:
        try:
            import akshare as ak

            df = ak.stock_financial_abstract_ths(symbol=str(symbol).zfill(6),
                                                indicator="按报告期")
        except Exception as e:
            raise ProviderUnavailable(
                f"财务指标获取失败({symbol}): {type(e).__name__}",
                hint="该标的可能无财务数据或接口限流",
            ) from e
        if df is None or df.empty:
            return []
        keep = [c for c in df.columns
                if any(k in str(c) for k in ("报告期", "营业总收入", "营业收入", "净利润",
                                             "毛利率", "经营现金", "同比增长"))][:10]
        rows = df.head(4)[keep].to_dict(orient="records")
        return [{str(k): v for k, v in row.items()} for row in rows]
