"""快照来源标注：refresh_once 只认本次 spot_all 返回帧的 attrs（全离线）。

回归 I-11：并发/交错的 daily_bar 会改写共享 ``provider.last_source``，
快照不得用该共享值标注本次来源。
"""

from __future__ import annotations

import asyncio
import json
import threading
from types import SimpleNamespace

import pandas as pd

from backend.data.providers.base import SPOT_COLUMNS
from backend.data.providers.offline_provider import OfflineProvider
from backend.data.snapshot import SnapshotService


def spot_frame() -> pd.DataFrame:
    row = {c: float("nan") for c in SPOT_COLUMNS}
    row.update({"symbol": "600519", "name": "贵州茅台", "price": 1500.0,
                "pct_chg": 1.2, "volume": 100.0, "amount": 150000.0})
    row["ts"] = "2026-12-04 10:00:00"
    return pd.DataFrame([row])[SPOT_COLUMNS]


def settings(demo_mode: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        app=SimpleNamespace(demo_mode=demo_mode),
        data=SimpleNamespace(rate_limit_rps=1000.0, rate_limit_burst=10),
    )


class RacingProvider:
    """spot_all 已写好 attrs，返回前被并发 daily_bar 覆盖共享 last_source。"""

    name = "racing"
    last_source = "stale-shared-value"

    def __init__(self):
        self.started = threading.Event()
        self.released = threading.Event()
        self.daily_calls = 0

    def spot_all(self) -> pd.DataFrame:
        frame = spot_frame()
        frame.attrs["source"] = "tushare"
        self.last_source = "tushare"
        self.started.set()
        self.released.wait(timeout=5)
        return frame

    def daily_bar(self, symbol: str, days: int = 120, adjust: str = "hfq") -> pd.DataFrame:
        self.daily_calls += 1
        self.last_source = "sina"  # 并发日线改写共享状态
        self.released.set()
        return pd.DataFrame()


def test_interleaved_daily_bar_does_not_mislabel_snapshot_source():
    provider = RacingProvider()
    snapshot = SnapshotService(settings(), calendar=SimpleNamespace(), provider=provider)

    async def scenario() -> bool:
        task = asyncio.create_task(snapshot.refresh_once())
        await asyncio.to_thread(provider.started.wait, 5)
        await asyncio.to_thread(provider.daily_bar, "000001")
        return await task

    assert asyncio.run(scenario()) is True
    assert provider.daily_calls == 1
    assert provider.last_source == "sina"
    assert snapshot._source == "tushare"


def test_concurrent_daily_bar_threads_keep_snapshot_on_own_attrs():
    class ConcurrentProvider:
        name = "concurrent"
        last_source = "stale-shared-value"

        def __init__(self):
            self.barrier = threading.Barrier(2)

        def spot_all(self) -> pd.DataFrame:
            frame = spot_frame()
            frame.attrs["source"] = "eastmoney"
            self.last_source = "eastmoney"
            self.barrier.wait(timeout=5)
            return frame

        def daily_bar(self, symbol: str, days: int = 120, adjust: str = "hfq") -> pd.DataFrame:
            frame = pd.DataFrame({"date": ["2026-12-03"], "close": [10.0]})
            frame.attrs["source"] = "sina"
            self.last_source = "sina"
            self.barrier.wait(timeout=5)
            return frame

    provider = ConcurrentProvider()
    snapshot = SnapshotService(settings(), calendar=SimpleNamespace(), provider=provider)

    async def scenario():
        refresh = asyncio.create_task(snapshot.refresh_once())
        bars = asyncio.create_task(
            asyncio.to_thread(provider.daily_bar, "000001"))
        return await refresh, await bars

    ok, _ = asyncio.run(scenario())
    assert ok is True
    assert snapshot._source == "eastmoney"


def test_missing_attrs_falls_back_to_last_source():
    class LegacyProvider:
        name = "legacy"
        last_source = "legacy-fixed-name"

        def spot_all(self) -> pd.DataFrame:
            return spot_frame()  # 不写 attrs

    snapshot = SnapshotService(
        settings(), calendar=SimpleNamespace(), provider=LegacyProvider())
    assert asyncio.run(snapshot.refresh_once()) is True
    assert snapshot._source == "legacy-fixed-name"


def test_demo_offline_cassette_source_and_stale_flag_preserved(tmp_path):
    snapshot_rows = [{
        "symbol": "600519", "name": "贵州茅台", "price": 1500.0,
        "pct_chg": 1.2, "volume": 100.0, "amount": 150000.0,
    }]
    (tmp_path / "snapshot.json").write_text(
        json.dumps(snapshot_rows), encoding="utf-8")

    snapshot = SnapshotService(
        settings(demo_mode=True), calendar=SimpleNamespace(),
        provider=OfflineProvider(tmp_path))
    assert asyncio.run(snapshot.refresh_once()) is True
    assert snapshot._source == "cassette"
    assert snapshot._stale is True
    assert snapshot.row("600519") is not None


def test_swap_still_accepts_explicit_source():
    from backend.data.providers import spot_to_legacy

    snapshot = SnapshotService(
        settings(), calendar=SimpleNamespace(),
        provider=SimpleNamespace(last_source="ignored"))
    frame = spot_to_legacy(spot_frame())
    frame.attrs["source"] = "attrs-source"
    snapshot._swap(frame, "explicit-source")
    assert snapshot._source == "explicit-source"

    snapshot._swap(frame)
    assert snapshot._source == "attrs-source"
