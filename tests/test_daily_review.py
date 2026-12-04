"""T20 每日复盘：交易日门槛、幂等、部分失败、持久化与 Webhook（全离线）。"""

from __future__ import annotations

import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from backend.db import Database
from backend.memory.daily_review import (
    DailyReviewService,
    DailyReviewStore,
    review_skip_reason,
    run_daily_review,
)

DAY = "2026-12-04"  # 周五
AFTER_CLOSE = datetime(2026, 12, 4, 15, 30)


class FakeAnalyzer:
    def __init__(self, fail: set[str] | None = None):
        self.fail = fail or set()
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, symbol: str, review_date: str) -> dict:
        self.calls.append((symbol, review_date))
        if symbol in self.fail:
            raise RuntimeError(f"fake failure {symbol}")
        return {
            "ok": True,
            "verdict": "watch",
            "summary": f"{symbol} 当日复盘摘要",
            "dimensions": {"technical": {"rsi14": 50}},
        }


@pytest.fixture(autouse=True)
def clean_review_env(monkeypatch):
    """避免开发机已有 Webhook/自选股配置让单测产生真实出站请求。"""
    for name in (
        "FINAGENT_DAILY_REVIEW_WEBHOOK",
        "FINAGENT_WEBHOOK_URL",
        "FINAGENT_DAILY_REVIEW_WEBHOOK_TYPE",
        "FINAGENT_DAILY_REVIEW_SYMBOLS",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture()
def review_db(tmp_path):
    return Database(tmp_path / "review.db")


@pytest.fixture()
def store(review_db):
    return DailyReviewStore(review_db)


def service(tmp_path, store, analyzer, **kwargs):
    return DailyReviewService(
        analyzer=analyzer,
        store=store,
        calendar={DAY},
        clock=lambda: AFTER_CLOSE,
        output_dir=tmp_path / "reviews",
        **kwargs,
    )


async def test_trade_day_before_1530_skips_and_at_1530_runs(tmp_path, store):
    analyzer = FakeAnalyzer()
    early = datetime(2026, 12, 4, 15, 29)
    assert review_skip_reason(early, {DAY}) == "before_review_time"
    assert review_skip_reason(AFTER_CLOSE, {DAY}) == ""

    svc = service(tmp_path, store, analyzer)
    report = await svc.run_scheduled(symbols=["600519"], now=early)
    assert report["status"] == "skipped"
    assert report["reason"] == "before_review_time"
    assert analyzer.calls == []
    assert store.count(DAY) == 0

    report = await svc.run_scheduled(symbols=["600519"], now=AFTER_CLOSE)
    assert report["status"] == "completed"
    assert len(analyzer.calls) == 1
    assert store.count(DAY) == 1


async def test_non_trading_day_skips_even_manual(tmp_path, store):
    analyzer = FakeAnalyzer()
    svc = service(tmp_path, store, analyzer)
    report = await svc.run(
        "2026-12-05", ["600519"], now=datetime(2026, 12, 5, 20, 0)
    )
    assert report["status"] == "skipped"
    assert report["reason"] == "non_trading_day"
    assert report["delivery_status"] == "skipped"
    assert analyzer.calls == []
    assert store.count() == 0


async def test_empty_watchlist_saves_nothing_and_is_explicit(tmp_path, store):
    sender_calls = []

    async def sender(text, report):
        sender_calls.append(text)

    store.save(DAY, "600519", status="ok", summary="已有记录", result={})
    svc = service(tmp_path, store, FakeAnalyzer(), webhook_sender=sender)
    report = await svc.run(DAY, [])
    assert report["status"] == "empty"
    assert report["summary"]["total"] == 0
    assert report["results"] == []
    assert report["delivery_status"] == "skipped_empty"
    assert sender_calls == []
    assert store.count(DAY) == 1  # 不删除、也不误把其他查询结果放进空报告
    # 空列表也留一份日报，明确“没有标的”，而非静默无输出。
    assert Path(report["outputs"]["markdown"]).exists()


async def test_partial_failure_keeps_success_and_continues(tmp_path, store):
    analyzer = FakeAnalyzer(fail={"000001"})
    svc = service(tmp_path, store, analyzer)
    report = await svc.run(DAY, ["600519", "000001", "300750"])

    assert report["status"] == "partial"
    assert report["ok"] is False
    assert report["summary"] == {
        "total": 3,
        "succeeded": 2,
        "failed": 1,
        "skipped_existing": 0,
        "fresh_attempts": 3,
    }
    assert [call[0] for call in analyzer.calls] == ["600519", "000001", "300750"]
    rows = store.list_for_date(DAY)
    assert {r["symbol"]: r["status"] for r in rows} == {
        "000001": "error",
        "300750": "ok",
        "600519": "ok",
    }
    failed = store.get(DAY, "000001")
    assert "fake failure 000001" in failed["error"]
    assert failed["result_json"]


async def test_same_day_symbol_idempotent_and_failed_retried(tmp_path, store):
    analyzer = FakeAnalyzer(fail={"000001"})
    svc = service(tmp_path, store, analyzer)
    first = await svc.run(DAY, ["600519", "000001"])
    assert first["status"] == "partial"

    analyzer.fail.clear()
    second = await svc.run(DAY, ["600519", "000001"])
    assert second["status"] == "completed"
    assert second["summary"]["skipped_existing"] == 1
    assert second["summary"]["fresh_attempts"] == 1
    assert [call[0] for call in analyzer.calls] == [
        "600519", "000001", "000001",
    ]
    assert store.count(DAY) == 2

    third = await svc.run(DAY, ["600519", "000001"])
    assert third["summary"]["fresh_attempts"] == 0
    assert third["summary"]["skipped_existing"] == 2
    assert len(analyzer.calls) == 3

    await svc.run(DAY, ["600519"], rerun=True)
    assert len(analyzer.calls) == 4
    assert store.count(DAY) == 2


async def test_webhook_not_configured_is_honest_and_local_files_exist(tmp_path, store):
    svc = service(tmp_path, store, FakeAnalyzer())
    report = await svc.run(DAY, ["600519"])
    assert report["delivery_status"] == "not_configured"
    assert report["delivery"] == "not_configured"
    assert report["delivery_error"] == ""
    assert store.get(DAY, "600519")["delivery_status"] == "not_configured"

    md_path = Path(report["outputs"]["markdown"])
    json_path = Path(report["outputs"]["json"])
    assert md_path.exists() and json_path.exists()
    assert "not_configured" in md_path.read_text(encoding="utf-8")
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["delivery_status"] == "not_configured"
    assert payload["results"][0]["summary"] == "600519 当日复盘摘要"


async def test_webhook_success_with_mock_transport(tmp_path, store):
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"errcode": 0, "errmsg": "ok"})

    transport = httpx.MockTransport(handler)
    svc = service(
        tmp_path, store, FakeAnalyzer(),
        webhook_url="https://example.invalid/hook",
        webhook_type="wecom",
        webhook_transport=transport,
    )
    report = await svc.run(DAY, ["600519"])
    assert report["delivery_status"] == "sent"
    assert report["delivery_error"] == ""
    assert store.get(DAY, "600519")["delivery_status"] == "sent"
    assert len(requests) == 1
    body = json.loads(requests[0].content)
    assert body["msgtype"] == "markdown"
    assert "600519" in body["markdown"]["text"]

    # 同日重跑已成功且已送达：不重复推送。
    again = await svc.run(DAY, ["600519"])
    assert again["delivery_status"] == "sent"
    assert again.get("delivery_deduplicated") is True
    assert len(requests) == 1


async def test_batch_with_already_sent_symbol_still_delivers_new_symbol(tmp_path, store):
    """I-21：批次含已 sent 标的时，剩余标的必须能投递（不得永久卡 pending）。"""
    sent_texts: list[str] = []

    async def sender(text, report):
        sent_texts.append(text)
        return True

    svc = service(tmp_path, store, FakeAnalyzer(), webhook_sender=sender)
    first = await svc.run(DAY, ["600519"])
    assert first["delivery_status"] == "sent"
    assert len(sent_texts) == 1

    second = await svc.run(DAY, ["600519", "000001"])
    assert second["delivery_status"] == "sent"
    assert len(sent_texts) == 2
    assert "000001" in sent_texts[1]
    # I-24：已 sent 标的的摘要不得再次出现在消息体
    assert "600519 当日复盘摘要" not in sent_texts[1]
    rows = {row["symbol"]: row for row in store.list_for_date(DAY, ["600519", "000001"])}
    assert rows["600519"]["delivery_status"] == "sent"
    assert rows["000001"]["delivery_status"] == "sent"

    third = await svc.run(DAY, ["600519", "000001"])
    assert third["delivery_status"] == "sent"
    assert third.get("delivery_deduplicated") is True
    assert len(sent_texts) == 2


async def test_webhook_failure_recorded_but_review_and_other_symbols_kept(tmp_path, store):
    async def sender(text, report):
        raise ConnectionError("webhook down")

    analyzer = FakeAnalyzer(fail={"000001"})
    svc = service(tmp_path, store, analyzer, webhook_sender=sender)
    report = await svc.run(DAY, ["600519", "000001", "300750"])

    assert report["status"] == "partial"  # 分析结果不因推送失败变成成功
    assert report["delivery_status"] == "failed"
    assert "webhook down" in report["delivery_error"]
    assert len(report["results"]) == 3
    assert store.get(DAY, "600519")["status"] == "ok"
    assert store.get(DAY, "600519")["delivery_status"] == "failed"
    assert "webhook down" in store.get(DAY, "600519")["delivery_error"]
    assert Path(report["outputs"]["json"]).exists()


async def test_failed_webhook_retried_on_idempotent_rerun(tmp_path, store):
    attempts = []

    async def sender(text, report):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("temporary")

    svc = service(tmp_path, store, FakeAnalyzer(), webhook_sender=sender)
    first = await svc.run(DAY, ["600519"])
    assert first["delivery_status"] == "failed"

    second = await svc.run(DAY, ["600519"])
    assert second["summary"]["fresh_attempts"] == 0
    assert second["delivery_status"] == "sent"
    assert len(attempts) == 2
    assert store.count(DAY) == 1


async def test_run_daily_review_accepts_db_path_and_cli_parser(
    tmp_path, review_db, monkeypatch
):
    monkeypatch.delenv("FINAGENT_DAILY_REVIEW_SYMBOLS", raising=False)
    report = await run_daily_review(
        "600519",
        DAY,
        analyzer=FakeAnalyzer(),
        db=review_db,
        calendar={DAY},
        now=AFTER_CLOSE,
        output_dir=tmp_path / "reviews",
    )
    assert report["status"] == "completed"
    assert DailyReviewStore(review_db).count(DAY) == 1

    watchlist_report = await run_daily_review(
        None,
        DAY,
        analyzer=FakeAnalyzer(),
        db=review_db,
        calendar={DAY},
        now=AFTER_CLOSE,
        output_dir=tmp_path / "reviews",
    )
    assert watchlist_report["summary"]["total"] == 1
    assert watchlist_report["summary"]["skipped_existing"] == 1

    from scripts.daily_review import build_parser

    args = build_parser().parse_args([
        "--date", DAY, "--symbols", "600519,000001", "--scheduled", "--json",
    ])
    assert args.review_date == DAY
    assert args.symbols == "600519,000001"
    assert args.scheduled is True


async def test_research_analyzer_truncates_history_and_marks_unavailable_dimensions():
    import pandas as pd

    from backend.memory.daily_review import ResearchDailyAnalyzer

    bars = pd.DataFrame({
        "date": ["2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07"],
        "open": [10, 11, 12, 13],
        "high": [11, 12, 13, 14],
        "low": [9, 10, 11, 12],
        "close": [10, 11, 12, 13],
        "volume": [1000, 1100, 1200, 1300],
    })

    class Market:
        async def get_kline_raw(self, symbol, days):
            assert symbol == "600519"
            return bars

    class Research:
        async def get_financial(self, symbol):
            raise AssertionError("历史复盘不应读取当前财务快照")

    class Search:
        async def search_news(self, *args, **kwargs):
            raise AssertionError("历史复盘不应读取实时新闻")

    later = datetime(2026, 12, 8, 15, 30)
    analyzer = ResearchDailyAnalyzer(Market(), Research(), Search(), now=later)
    result = await analyzer("600519", DAY)
    assert result["degraded"] is True
    assert result["dimensions"]["market"]["date"] == DAY
    assert result["dimensions"]["market"]["close"] == 12
    assert result["dimensions"]["market"]["bars"] == 3
    assert "fundamental" not in result["dimensions"]
    assert "news" not in result["dimensions"]
    assert "前视偏差" in result["errors"]["fundamental"]
    assert "前视偏差" in result["errors"]["news"]


def test_symbol_and_date_normalization():
    from backend.memory.daily_review import normalize_review_date, normalize_symbols

    assert normalize_symbols("519, 000001；600519") == ["000519", "000001", "600519"]
    assert normalize_symbols(["600519", "600519"]) == ["600519"]
    assert normalize_review_date("20261204") == DAY
    with pytest.raises(ValueError, match="非法股票代码"):
        normalize_symbols(["ABC"])


def _run_in_two_threads(svc):
    def run_one():
        return asyncio.run(svc.run(DAY, ["600519"]))

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run_one) for _ in range(2)]
        return [future.result(timeout=15) for future in futures]


class RendezvousAnalyzer(FakeAnalyzer):
    """让两个旧实现的调用都先通过 get，再同时继续。"""

    def __init__(self, barrier: threading.Barrier):
        super().__init__()
        self.barrier = barrier

    async def __call__(self, symbol: str, review_date: str) -> dict:
        self.calls.append((symbol, review_date))
        try:
            self.barrier.wait(timeout=2)
        except threading.BrokenBarrierError:
            pass
        return {
            "ok": True,
            "summary": f"{symbol} 并发复盘",
            "result": {"symbol": symbol},
        }


async def test_two_threads_analyze_once_and_send_once(tmp_path, store):
    analyzer = RendezvousAnalyzer(threading.Barrier(2))
    sends: list[int] = []

    async def sender(text, report):
        sends.append(1)

    svc = service(tmp_path, store, analyzer, webhook_sender=sender)
    _run_in_two_threads(svc)

    assert len(analyzer.calls) == 1
    assert len(sends) == 1
    row = store.get(DAY, "600519")
    assert row["status"] == "ok"
    assert row["delivery_status"] == "sent"

    # 并发完成后的普通重跑仍只读跳过，不再次分析或推送。
    again = await svc.run(DAY, ["600519"])
    assert again["summary"]["fresh_attempts"] == 0
    assert again["summary"]["skipped_existing"] == 1
    assert again["delivery_deduplicated"] is True
    assert len(analyzer.calls) == 1
    assert len(sends) == 1


async def test_two_threads_retry_failed_delivery_without_duplicate_send(tmp_path, store):
    store.save(DAY, "600519", status="ok", summary="已有成功分析", result={})
    store.mark_delivery(DAY, ["600519"], "failed", "previous failure")
    analyzer = FakeAnalyzer()
    barrier = threading.Barrier(2)
    sends: list[int] = []

    async def sender(text, report):
        sends.append(1)
        try:
            barrier.wait(timeout=2)
        except threading.BrokenBarrierError:
            pass

    svc = service(tmp_path, store, analyzer, webhook_sender=sender)
    _run_in_two_threads(svc)

    assert analyzer.calls == []
    assert len(sends) == 1
    assert store.get(DAY, "600519")["delivery_status"] == "sent"


def test_legacy_daily_review_schema_is_migrated_in_place(review_db):
    review_db.execute(
        """
        CREATE TABLE daily_reviews(
          review_date TEXT NOT NULL,
          symbol TEXT NOT NULL,
          status TEXT NOT NULL,
          summary TEXT NOT NULL DEFAULT '',
          result_json TEXT NOT NULL DEFAULT '{}',
          error TEXT NOT NULL DEFAULT '',
          delivery_status TEXT NOT NULL DEFAULT 'pending',
          delivery_error TEXT NOT NULL DEFAULT '',
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          PRIMARY KEY(review_date, symbol)
        )
        """
    )
    review_db.execute(
        "INSERT INTO daily_reviews(review_date, symbol, status, created_at, updated_at) "
        "VALUES(?, ?, 'ok', ?, ?)",
        (DAY, "600519", AFTER_CLOSE.isoformat(), AFTER_CLOSE.isoformat()),
    )

    migrated = DailyReviewStore(review_db)
    row = migrated.get(DAY, "600519")
    assert row is not None
    assert row["status"] == "ok"
    assert row["claim_owner"] == ""
    assert row["claim_expires_at"] == ""
    assert row["delivery_owner"] == ""
    assert row["delivery_expires_at"] == ""


CST = timezone(timedelta(hours=8))


def lease_text(seconds: int, base: datetime | None = None) -> str:
    """相对 base（默认当前时刻）的租约时间戳，用于模拟长任务跨过租约。"""
    start = base or datetime.now(CST)
    return (start + timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M:%S")


def test_renew_claim_extends_lease_and_blocks_other_owner(store):
    base = datetime.now(CST)
    assert store.claim(
        DAY, "600519", "owner-a", lease_now_text=lease_text(0, base), lease_seconds=900
    )[0] is True

    # 长任务在租约内续期成功，租约被延长到原过期点之后。
    assert store.renew_claim(
        DAY, "600519", "owner-a", lease_now_text=lease_text(800, base), lease_seconds=900
    ) is True
    assert store.get(DAY, "600519")["claim_expires_at"] == lease_text(800 + 900, base)

    # 续期后其他执行者在原过期点之后无法抢占，持有者仍可落库。
    claimed, row = store.claim(
        DAY, "600519", "owner-b", lease_now_text=lease_text(960, base))
    assert claimed is False
    assert row["claim_owner"] == "owner-a"
    assert store.finish_claim(DAY, "600519", "owner-a", status="ok", summary="s") is True


def test_expired_claim_cannot_be_renewed_but_can_be_retried(store):
    base = datetime.now(CST)
    assert store.claim(
        DAY, "600519", "owner-a", lease_now_text=lease_text(0, base), lease_seconds=60
    )[0] is True

    # 租约已过期：旧 owner 不能续期，也不会覆盖新认领者。
    assert store.renew_claim(
        DAY, "600519", "owner-a", lease_now_text=lease_text(120, base)) is False
    claimed, row = store.claim(
        DAY, "600519", "owner-b", lease_now_text=lease_text(120, base))
    assert claimed is True
    assert row["claim_owner"] == "owner-b"
    assert store.finish_claim(DAY, "600519", "owner-a", status="ok") is False
    assert store.renew_claim(
        DAY, "600519", "owner-b", lease_now_text=lease_text(120, base)) is True


def test_renew_delivery_extends_lease_and_blocks_second_sender(store):
    base = datetime.now(CST)
    store.save(DAY, "600519", status="ok", summary="已有成功分析", result={})
    assert store.claim_delivery(
        DAY, ["600519"], "owner-a", lease_now_text=lease_text(0, base)) == 1

    assert store.renew_delivery(
        DAY, ["600519"], "owner-a", lease_now_text=lease_text(250, base)) == 1
    # 续期后他人在原过期点之后无法抢占；非持有者续期无效。
    assert store.claim_delivery(
        DAY, ["600519"], "owner-b", lease_now_text=lease_text(360, base)) == 0
    assert store.renew_delivery(
        DAY, ["600519"], "owner-b", lease_now_text=lease_text(360, base)) == 0
    assert store.finish_delivery(DAY, ["600519"], "owner-a", "sent") == 1


def test_sent_delivery_is_not_renewed_or_reclaimed(store):
    store.save(DAY, "600519", status="ok", summary="已有成功分析", result={})
    assert store.claim_delivery(DAY, ["600519"], "owner-a") == 1
    assert store.finish_delivery(DAY, ["600519"], "owner-a", "sent") == 1

    assert store.renew_delivery(DAY, ["600519"], "owner-a") == 0
    assert store.claim_delivery(DAY, ["600519"], "owner-b") == 0
    assert store.get(DAY, "600519")["delivery_status"] == "sent"


def test_expired_delivery_lease_can_be_retried(store):
    base = datetime.now(CST)
    store.save(DAY, "600519", status="ok", summary="已有成功分析", result={})
    assert store.claim_delivery(
        DAY, ["600519"], "owner-a", lease_now_text=lease_text(0, base),
        lease_seconds=60) == 1
    assert store.renew_delivery(
        DAY, ["600519"], "owner-a", lease_now_text=lease_text(120, base)) == 0
    assert store.claim_delivery(
        DAY, ["600519"], "owner-b", lease_now_text=lease_text(120, base)) == 1


class CompetingStore(DailyReviewStore):
    """续期后立刻让另一执行者尝试抢占，验证长任务不会被接管。"""

    def __init__(self, db):
        super().__init__(db)
        self.steal_attempts: list[tuple[str, bool]] = []

    def renew_claim(self, review_date, symbol, owner, **kwargs):
        base = datetime.now(CST)
        # 在原 900s 租约内续期，随后模拟他人在原过期点之后尝试抢占。
        renewed = super().renew_claim(
            review_date, symbol, owner, lease_now_text=lease_text(800, base))
        stolen, _ = self.claim(
            review_date, symbol, "other-owner", lease_now_text=lease_text(960, base))
        self.steal_attempts.append(("claim", stolen))
        return renewed

    def renew_delivery(self, review_date, symbols, owner, **kwargs):
        base = datetime.now(CST)
        # 在原 300s 租约内续期，随后模拟他人在原过期点之后尝试抢占。
        renewed = super().renew_delivery(
            review_date, symbols, owner, lease_now_text=lease_text(250, base))
        stolen = self.claim_delivery(
            review_date, symbols, "other-owner", lease_now_text=lease_text(360, base))
        self.steal_attempts.append(("delivery", bool(stolen)))
        return renewed


async def test_service_renews_before_persist_and_before_send(tmp_path, review_db):
    store = CompetingStore(review_db)
    sends: list[int] = []

    async def sender(text, report):
        sends.append(1)

    svc = DailyReviewService(
        analyzer=FakeAnalyzer(),
        store=store,
        calendar={DAY},
        clock=lambda: AFTER_CLOSE,
        output_dir=tmp_path / "reviews",
        webhook_sender=sender,
    )
    report = await svc.run(DAY, ["600519"])

    # 分析落库前与 Webhook 发送前各续期一次，且续期后均未被抢占。
    assert store.steal_attempts == [("claim", False), ("delivery", False)]
    assert report["status"] == "completed"
    assert report["delivery_status"] == "sent"
    assert len(sends) == 1
    row = store.get(DAY, "600519")
    assert row["status"] == "ok"
    assert row["delivery_status"] == "sent"

    # 已 sent 的记录重跑仍不重复推送。
    again = await svc.run(DAY, ["600519"])
    assert again["delivery_deduplicated"] is True
    assert len(sends) == 1
