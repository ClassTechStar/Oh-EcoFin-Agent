"""S1-T13：daily_review 拆分后的辅助步骤单测（状态判定 / 跳过报告 / 摘要拼接）。"""

from __future__ import annotations

from backend.memory.daily_review import DailyReviewService, ResearchDailyAnalyzer


def test_report_status_boundaries():
    assert DailyReviewService._report_status(0, 0) == "empty"
    assert DailyReviewService._report_status(2, 2) == "failed"
    assert DailyReviewService._report_status(2, 1) == "partial"
    assert DailyReviewService._report_status(2, 0) == "completed"


def test_skipped_report_shape():
    report = DailyReviewService._skipped_report("2026-01-05", "non_trading_day")
    assert report["ok"] is True and report["status"] == "skipped"
    assert report["reason"] == "non_trading_day"
    assert report["delivery"] == "skipped"
    assert report["summary"]["total"] == 0


def test_summary_parts_include_market_technical_news_and_errors():
    dimensions = {
        "market": {"close": 12.34, "pct_chg": 1.5},
        "technical": {"rsi14": 55.2, "ma20": 12.0},
        "news": {"ok": True, "aggregate_sentiment": 0.3},
    }
    parts = ResearchDailyAnalyzer._summary_parts(
        "600519", "2026-01-05", "2026-01-05", dimensions,
        {"fundamental": "无财务快照"})
    assert parts[0] == "600519 截至 2026-01-05"
    assert parts[1] == "收盘 12.34，日涨跌 +1.50%"
    assert "RSI14=55.2" in parts and "MA20=12.0" in parts
    assert "新闻情绪=0.3" in parts
    assert parts[-1] == "降级维度：fundamental"
    assert ResearchDailyAnalyzer._summary_parts(
        "600519", "2026-01-05", "", {}, {}) == ["600519 截至 2026-01-05"]
