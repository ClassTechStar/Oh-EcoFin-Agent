"""数据源工厂与快照兼容适配。

`spot_to_legacy` 说明：快照在内部（SQLite/工具/测试）仍使用 v1 中文键，
Provider 层输出规范英文列；本适配器是两套 schema 之间的**唯一**转换点。
后续 M2 迁移快照 schema 时只需删除本函数与调用处。
"""

from __future__ import annotations

import pandas as pd

from backend.config import Settings
from backend.data.providers.akshare_provider import AkshareProvider
from backend.data.providers.base import (
    PRICE_COLUMNS,
    SPOT_COLUMNS,
    MarketDataProvider,
    ProviderUnavailable,
    Quote,
)
from backend.data.providers.offline_provider import OfflineProvider
from backend.data.providers.tushare_source import TushareSource
from backend.data.ratelimit import TokenBucket

#: 规范列 → 内部快照 v1 列（迁移期唯一映射点）
_LEGACY_SPOT_MAP = {
    "symbol": "代码", "name": "名称", "price": "最新价", "pct_chg": "涨跌幅",
    "volume": "成交量", "amount": "成交额", "turnover": "换手率",
    "volume_ratio": "量比", "market_cap": "总市值", "pe": "市盈率-动态", "pb": "市净率",
}


def build_provider(settings: Settings, *, tushare_token: str | None = None,
                   secret_store=None) -> MarketDataProvider:
    """构建数据源：DEMO 直接读卡带；否则东财→新浪→Tushare→卡带。

    未显式传 token 时沿用既有密钥读取链（FINAGENT_TUSHARE_TOKEN / keyring /
    .env / 可选 secret_store）。无 token 的 Tushare 会被自动跳过。
    """
    if settings.app.demo_mode:
        return OfflineProvider(settings.cassette_dir)
    return AkshareProvider(
        TokenBucket(settings.data.rate_limit_rps, settings.data.rate_limit_burst),
        tushare_token=tushare_token,
        secret_store=secret_store,
        cassette_dir=settings.cassette_dir,
    )


def spot_to_legacy(df: pd.DataFrame) -> pd.DataFrame:
    """规范快照列 → 内部 v1 中文列（保留停牌/涨跌停质检的既有字段语义）。"""
    out = df.rename(columns=_LEGACY_SPOT_MAP).copy()
    out["代码"] = out["代码"].astype(str).str.zfill(6)
    return out


__all__ = [
    "MarketDataProvider", "ProviderUnavailable", "Quote",
    "SPOT_COLUMNS", "PRICE_COLUMNS",
    "AkshareProvider", "TushareSource", "OfflineProvider",
    "build_provider", "spot_to_legacy",
]
