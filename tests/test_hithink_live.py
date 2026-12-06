"""同花顺真实接口冒烟（默认跳过）。

只有显式配置 ``HITHINK_FINANCE_API_KEY`` 时才运行；CI/本地无密钥不会发请求。
"""

from __future__ import annotations

import pytest

from backend.integrations.hithink import client


def _key_available() -> bool:
    try:
        return client.api_key_configured()
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _key_available(),
    reason="需要 HITHINK_FINANCE_API_KEY / keyring / 凭据文件才能执行真实接口冒烟",
)


def test_live_core_endpoints():
    client.reset()
    hits = client.tickers_search("贵州茅台", limit=1, use_cache=False, remote=True)
    assert hits, "标的检索返回空"
    thscode = hits[0].get("thscode")
    assert thscode and "." in thscode

    snapshot = client.prices_snapshot([thscode])
    assert snapshot, "行情快照返回空"
    assert snapshot[0].get("last_price") is not None

    valuation = client.a_share_valuations_snapshot([thscode])
    assert isinstance(valuation.get("item"), list)
