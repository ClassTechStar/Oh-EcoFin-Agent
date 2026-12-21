"""结算日历与到期提醒（深度优化方案 §8）：纯函数，交易日历注入便于单测。

- 决策到期日 = data_as_of 起顺延 horizon_days 个交易日（与 settle_return 的 T+N 口径一致）；
- 月历：每天给出 is_trade_date / due_count / due 明细；到期未结算 = 待办，已结算按盈亏色；
- 到期提醒：下一交易日将到期的未结算决策（通知中心/日历横幅共用）；
- 月度复盘完成率：只统计「到期后 3 日内查看结算」的行为（可选勋章，不排行、默认关）。
"""

from __future__ import annotations

import calendar as pycalendar
from collections.abc import Callable
from datetime import date, timedelta

ON_TIME_DAYS = 3


def add_trading_days(start: date, days: int,
                     is_trade_date: Callable[[date], bool]) -> date:
    """从 start 起顺延 days 个交易日（不含 start 本身）。"""
    current = start
    remaining = max(0, int(days))
    while remaining > 0:
        current += timedelta(days=1)
        if is_trade_date(current):
            remaining -= 1
    return current


def due_date(decision: dict, is_trade_date: Callable[[date], bool]) -> date | None:
    """决策的 T+N 到期日；data_as_of 缺失或非法返回 None。"""
    raw = str(decision.get("data_as_of") or decision.get("created_at") or "")[:10]
    try:
        start = date.fromisoformat(raw)
    except ValueError:
        return None
    return add_trading_days(start, int(decision.get("horizon_days") or 5), is_trade_date)


def _entry(decision: dict, due: date) -> dict:
    return {
        "id": decision.get("id"),
        "symbol": decision.get("symbol"),
        "verdict": decision.get("verdict"),
        "horizon_days": int(decision.get("horizon_days") or 5),
        "due_date": due.isoformat(),
        "settled": decision.get("settled") is not None,
        "settled_return": decision.get("settled"),
        "settled_at": decision.get("settled_at") or "",
    }


def _on_time(decision: dict, due: date) -> bool:
    """到期后 ON_TIME_DAYS 内查看结算才算「按时复盘」。"""
    settled_day = str(decision.get("settled_at") or "")[:10]
    try:
        lag = (date.fromisoformat(settled_day) - due).days
    except ValueError:
        return False
    return 0 <= lag <= ON_TIME_DAYS


def build_month(decisions: list[dict], is_trade_date: Callable[[date], bool],
                year: int, month: int, today: date) -> dict:
    """生成一个月的结算日历；每月含到期决策的计数、明细与月度完成率摘要。"""
    due_map: dict[str, list[dict]] = {}
    due_total = settled_count = on_time_count = 0
    for decision in decisions or []:
        due = due_date(decision, is_trade_date)
        if due is None or due.year != year or due.month != month:
            continue
        entry = _entry(decision, due)
        due_map.setdefault(due.isoformat(), []).append(entry)
        due_total += 1
        if entry["settled"]:
            settled_count += 1
            on_time_count += int(_on_time(decision, due))
    days = []
    for day_no in range(1, pycalendar.monthrange(year, month)[1] + 1):
        day = date(year, month, day_no)
        rows = due_map.get(day.isoformat(), [])
        days.append({
            "date": day.isoformat(), "weekday": day.weekday(),
            "is_trade_date": bool(is_trade_date(day)),
            "due_count": len(rows), "due": rows,
        })
    return {
        "year": year, "month": month, "today": today.isoformat(),
        "days": days,
        "summary": {
            "due": due_total, "settled": settled_count, "on_time": on_time_count,
            "on_time_rate": round(on_time_count / settled_count, 4)
            if settled_count else None,
        },
    }


def due_reminders(decisions: list[dict], is_trade_date: Callable[[date], bool],
                  today: date) -> list[dict]:
    """到期前一日提醒：下一交易日到期且尚未结算的决策。"""
    next_trade = add_trading_days(today, 1, is_trade_date)
    rows: list[dict] = []
    for decision in decisions or []:
        if decision.get("settled") is not None:
            continue
        due = due_date(decision, is_trade_date)
        if due == next_trade:
            rows.append({
                "id": decision.get("id"), "symbol": decision.get("symbol"),
                "verdict": decision.get("verdict"),
                "horizon_days": int(decision.get("horizon_days") or 5),
                "due_date": due.isoformat(),
            })
    return rows
