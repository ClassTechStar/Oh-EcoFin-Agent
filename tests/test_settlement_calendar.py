"""结算日历与到期提醒（深度优化方案 §8）：T+N 到期日、月历格、通知提醒与完成率。"""

from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.memory.decisions import DecisionStore
from backend.memory.settlement import (
    ON_TIME_DAYS,
    add_trading_days,
    build_month,
    due_date,
    due_reminders,
)
from scripts.verify_capability_matrix import hermetic_settings


def weekdays(day: date) -> bool:
    """测试用交易日历：周一至周五（与兜底日历同口径）。"""
    return day.weekday() < 5


def test_add_trading_days_skips_weekends():
    # 2026-12-18 是周五；+1 交易日 = 下周一 12-21；+5 交易日 = 12-25 周五
    assert add_trading_days(date(2026, 12, 18), 1, weekdays) == date(2026, 12, 21)
    assert add_trading_days(date(2026, 12, 18), 5, weekdays) == date(2026, 12, 25)
    assert add_trading_days(date(2026, 12, 21), 0, weekdays) == date(2026, 12, 21)


def test_due_date_uses_data_as_of_plus_horizon():
    decision = {"data_as_of": "2026-12-18 15:00:00", "horizon_days": 5}
    assert due_date(decision, weekdays) == date(2026, 12, 25)
    assert due_date({"data_as_of": "坏日期", "horizon_days": 5}, weekdays) is None
    assert due_date({"data_as_of": "2026-12-18"}, weekdays) == date(2026, 12, 25)  # 默认 T+5


def _decision(index: int, symbol: str, **overrides) -> dict:
    base = {"id": index, "symbol": symbol, "verdict": "bullish",
            "data_as_of": "2026-12-18 15:00:00", "horizon_days": 5,
            "settled": None, "settled_at": ""}
    base.update(overrides)
    return base


def test_build_month_marks_due_cells_and_summary():
    decisions = [
        _decision(1, "600519"),
        _decision(2, "000001", settled=0.032, settled_at="2026-12-26 10:00:00"),
        _decision(3, "600036", settled=-0.01, settled_at="2026-12-26 10:00:00"),
        _decision(4, "000858", data_as_of="2026-11-02 15:00:00"),  # 11 月到期，不计入 12 月
    ]
    payload = build_month(decisions, weekdays, 2026, 12, date(2026, 12, 21))
    assert len(payload["days"]) == 31
    cell = next(d for d in payload["days"] if d["date"] == "2026-12-25")
    assert cell["due_count"] == 3 and cell["is_trade_date"] is True
    assert cell["due"][0]["settled"] is False
    assert payload["summary"]["due"] == 3 and payload["summary"]["settled"] == 2
    assert payload["summary"]["on_time"] == 2          # 到期次日查看 → ≤3 天
    assert payload["summary"]["on_time_rate"] == 1.0
    weekend = next(d for d in payload["days"] if d["date"] == "2026-12-26")
    assert weekend["is_trade_date"] is False and weekend["due_count"] == 0


def test_on_time_rate_only_counts_views_within_three_days():
    late = {"id": 1, "symbol": "600519", "data_as_of": "2026-12-18 15:00:00",
            "horizon_days": 5, "settled": 0.01, "settled_at": "2027-01-05 10:00:00"}
    payload = build_month([late], weekdays, 2026, 12, date(2026, 12, 21))
    assert payload["summary"]["settled"] == 1 and payload["summary"]["on_time"] == 0
    assert ON_TIME_DAYS == 3


def test_due_reminders_returns_tomorrows_unsettled_decisions():
    tomorrow_due = _decision(1, "600519", data_as_of="2026-12-18 15:00:00", horizon_days=1)
    # 2026-12-21（周一）到期；今天 2026-12-18（周五）→ 下一交易日即 12-21
    already = _decision(2, "000001", data_as_of="2026-12-18 15:00:00",
                        horizon_days=1, settled=0.02, settled_at="2026-12-21 10:00:00")
    later = _decision(3, "600036", data_as_of="2026-12-18 15:00:00", horizon_days=5)
    rows = due_reminders([tomorrow_due, already, later], weekdays, date(2026, 12, 18))
    assert [row["symbol"] for row in rows] == ["600519"]
    assert rows[0]["due_date"] == "2026-12-21" and rows[0]["horizon_days"] == 1


def test_calendar_endpoint_places_due_decisions_in_month(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    ctx = app.state.ctx
    store = DecisionStore(ctx.db)
    store.save_decision("600519", "bullish", "毛利改善", {"datapack": "x"},
                        "2026-12-18 15:00:00", horizon_days=5)
    year, month = 2026, 12
    with TestClient(app) as client:
        body = client.get(f"/api/decisions/calendar?year={year}&month={month}").json()
    assert body["year"] == 2026 and body["month"] == 12 and len(body["days"]) == 31
    due_cells = [d for d in body["days"] if d["due_count"] > 0]
    assert len(due_cells) == 1
    assert due_cells[0]["due"][0]["symbol"] == "600519"
    assert due_cells[0]["due"][0]["settled"] is False
    assert "reminders" in body and isinstance(body["reminders"], list)
    assert body["disclaimer"]


def test_calendar_endpoint_rejects_invalid_month(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        response = client.get("/api/decisions/calendar?year=2026&month=13")
        assert response.status_code == 422          # 超出 month 上限
        bad = client.get("/api/decisions/calendar?year=1999&month=12")
        assert bad.status_code == 400
        assert bad.json()["detail"]["code"] == "invalid_month"


def test_calendar_defaults_to_the_current_month(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        body = client.get("/api/decisions/calendar").json()
    assert 2000 <= body["year"] <= 2100 and 1 <= body["month"] <= 12
    assert len(body["days"]) in (28, 29, 30, 31)
