"""交易日复盘：自选股分析、幂等落库、本地报告与可选 Webhook 投递。

调度约定：``run_scheduled`` 在交易日 15:30（Asia/Shanghai，含 15:30）前跳过；
手动 ``run`` 只校验目标日期是否为交易日，不受当前时刻限制。显式传入历史
 ``review_date`` 的定时补跑也不被当前时刻阻塞。

存储：``daily_reviews`` 以 (review_date, symbol) 为唯一键。分析与 Webhook 投递
均通过 owner token + 过期租约原子认领；默认重跑跳过已成功记录，失败记录会重试，
``rerun=True`` 可强制重新分析。Webhook 未配置时状态为 ``not_configured``，报告
仍保存到数据库及本地 Markdown/JSON。
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from backend.security.logmask import mask_result_for_storage, mask_text

logger = logging.getLogger(__name__)

CST = timezone(timedelta(hours=8))
REVIEW_TIME = time(15, 30)
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

_DDL = """
CREATE TABLE IF NOT EXISTS daily_reviews(
  review_date TEXT NOT NULL,
  symbol TEXT NOT NULL,
  status TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  result_json TEXT NOT NULL DEFAULT '{}',
  error TEXT NOT NULL DEFAULT '',
  delivery_status TEXT NOT NULL DEFAULT 'pending',
  delivery_error TEXT NOT NULL DEFAULT '',
  claim_owner TEXT NOT NULL DEFAULT '',
  claim_expires_at TEXT NOT NULL DEFAULT '',
  delivery_owner TEXT NOT NULL DEFAULT '',
  delivery_expires_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY(review_date, symbol)
)
"""

# 旧库增量迁移；只使用 ADD COLUMN，兼容 Android 内置 SQLite。
_MIGRATION_COLUMNS = {
    "claim_owner": "TEXT NOT NULL DEFAULT ''",
    "claim_expires_at": "TEXT NOT NULL DEFAULT ''",
    "delivery_owner": "TEXT NOT NULL DEFAULT ''",
    "delivery_expires_at": "TEXT NOT NULL DEFAULT ''",
}

# 先以唯一键插入 error 占位，避免两个调用都看到“无记录”。
_ENSURE_ROW = """
INSERT OR IGNORE INTO daily_reviews(
  review_date, symbol, status, created_at, updated_at
) VALUES(?, ?, 'error', ?, ?)
"""

# 成功记录默认不可被其他执行者抢占；error/pending/running 过期后可重试。
_CLAIM = """
UPDATE daily_reviews SET
  status='running', claim_owner=?, claim_expires_at=?, error='', updated_at=?
WHERE review_date=? AND symbol=?
  AND (? = 1 OR status NOT IN ('ok', 'degraded'))
  AND (
    status != 'running'
    OR claim_owner = ?
    OR claim_expires_at = ''
    OR claim_expires_at <= ?
  )
  AND (
    delivery_status != 'sending'
    OR delivery_owner = ?
    OR delivery_expires_at = ''
    OR delivery_expires_at <= ?
  )
"""

_FINISH_CLAIM = """
UPDATE daily_reviews SET
  status=?, summary=?, result_json=?, error=?,
  delivery_status='pending', delivery_error='',
  delivery_owner='', delivery_expires_at='',
  claim_owner='', claim_expires_at='', updated_at=?
WHERE review_date=? AND symbol=? AND claim_owner=?
"""

_RELEASE_CLAIM = """
UPDATE daily_reviews SET
  status='error', error=?, claim_owner='', claim_expires_at='', updated_at=?
WHERE review_date=? AND symbol=? AND claim_owner=?
"""

# 续期：只有仍持有租约（owner 匹配、状态未变）且租约尚未过期时才延长；
# 条件更新保证不会复活已被他人接管的租约，旧表/Android SQLite 均可执行。
_RENEW_CLAIM = """
UPDATE daily_reviews SET claim_expires_at=?, updated_at=?
WHERE review_date=? AND symbol=? AND claim_owner=? AND status='running'
  AND claim_expires_at != '' AND claim_expires_at > ?
"""

_RENEW_DELIVERY = """
UPDATE daily_reviews SET delivery_expires_at=?, updated_at=?
WHERE review_date=? AND symbol IN ({placeholders})
  AND delivery_owner=? AND delivery_status='sending'
  AND delivery_expires_at != '' AND delivery_expires_at > ?
"""

# 一次 UPDATE 认领整份报告的全部待投递行；NOT EXISTS 防止两个执行者各领到一部分。
_CLAIM_DELIVERY = """
UPDATE daily_reviews SET
  delivery_status='sending', delivery_owner=?, delivery_expires_at=?,
  delivery_error='', updated_at=?
WHERE review_date=? AND symbol IN ({placeholders})
  AND status != 'running'
  AND delivery_status != 'sent'
  AND (
    delivery_status != 'sending'
    OR delivery_owner = ?
    OR delivery_expires_at = ''
    OR delivery_expires_at <= ?
  )
  AND NOT EXISTS (
    SELECT 1 FROM daily_reviews AS other
    WHERE other.review_date=? AND other.symbol IN ({placeholders})
      AND other.status='running'
  )
  AND NOT EXISTS (
    SELECT 1 FROM daily_reviews AS other
    WHERE other.review_date=? AND other.symbol IN ({placeholders})
      AND other.delivery_status='sending'
      AND other.delivery_owner != ?
      AND other.delivery_expires_at > ?
  )
"""

_FINISH_DELIVERY = """
UPDATE daily_reviews SET
  delivery_status=?, delivery_error=?, delivery_owner='', delivery_expires_at='',
  updated_at=?
WHERE review_date=? AND symbol IN ({placeholders}) AND delivery_owner=?
"""

_SAVE = """
UPDATE daily_reviews SET
  status=?, summary=?, result_json=?, error=?,
  delivery_status='pending', delivery_error='',
  claim_owner='', claim_expires_at='', updated_at=?
WHERE review_date=? AND symbol=?
"""

_MARK_DELIVERY = """
UPDATE daily_reviews SET delivery_status=?, delivery_error=?, updated_at=?
WHERE review_date=? AND symbol IN ({placeholders})
"""


def normalize_review_date(value: str | date | datetime | None = None) -> str:
    """统一为 YYYY-MM-DD；支持 datetime、date、YYYYMMDD。"""
    if value is None:
        return datetime.now(CST).date().isoformat()
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        try:
            return datetime.strptime(text, "%Y%m%d").date().isoformat()
        except ValueError as exc:
            raise ValueError(f"非法日期: {value!r}，请使用 YYYY-MM-DD") from exc


def normalize_symbols(symbols: str | list[str] | tuple[str, ...] | None) -> list[str]:
    """拆分逗号/空白分隔代码，左侧补零、校验 6 位数字并去重（保序）。"""
    if symbols is None:
        return []
    if isinstance(symbols, str):
        raw_items = re.split(r"[\s,，;；]+", symbols)
    else:
        raw_items = list(symbols)
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        for part in re.split(r"[\s,，;；]+", str(item).strip()):
            if not part:
                continue
            symbol = part.zfill(6)
            if not re.fullmatch(r"\d{6}", symbol):
                raise ValueError(f"非法股票代码: {part!r}")
            if symbol not in seen:
                seen.add(symbol)
                out.append(symbol)
    return out


def _resolve_now(now: Any = None, clock: Any = None) -> datetime:
    value = now if now is not None else clock
    if value is None:
        value = datetime.now(CST)
    elif callable(value):
        value = value()
    if not isinstance(value, (datetime, date)) and hasattr(value, "now"):
        now_value = value.now
        value = now_value() if callable(now_value) else now_value
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime.combine(value, REVIEW_TIME)
    else:
        raise TypeError("clock/now 必须返回 datetime 或 date")
    if dt.tzinfo is None:
        return dt.replace(tzinfo=CST)
    return dt.astimezone(CST)


def calendar_allows(calendar: Any, day: date) -> bool:
    """接受 TradeCalendar、is_trade_date 可调用对象或日期集合。"""
    if calendar is None:
        from backend.data.calendar import TradeCalendar

        return bool(TradeCalendar().is_trade_date(day))
    if isinstance(calendar, dict):
        for key in (day, day.isoformat(), day.strftime("%Y%m%d")):
            if key in calendar:
                return bool(calendar[key])
        dates = calendar.get("trade_dates")
        if dates is not None:
            return calendar_allows(dates, day)
        raise TypeError("calendar 字典需以日期为键，或包含 trade_dates 集合")
    if isinstance(calendar, (set, frozenset, tuple, list)):
        return any(
            item == day
            or (isinstance(item, str) and item in {day.isoformat(), day.strftime("%Y%m%d")})
            for item in calendar
        )
    method = getattr(calendar, "is_trade_date", None)
    if method is None:
        method = getattr(calendar, "is_trading_day", None)
    if method is not None:
        return bool(method(day))
    if callable(calendar):
        return bool(calendar(day))
    raise TypeError("calendar 需提供 is_trade_date(day) 或为可调用对象/日期集合")


def review_skip_reason(
    now: Any = None,
    calendar: Any = None,
    *,
    review_date: str | date | datetime | None = None,
    scheduled: bool = True,
    run_at: time = REVIEW_TIME,
) -> str:
    """返回跳过原因；空字符串表示应执行。

    原因值：``non_trading_day`` / ``before_review_time``。手动执行
    （scheduled=False）只检查交易日；历史日期的定时补跑不受当前时刻限制。
    """
    current = _resolve_now(now)
    day_text = normalize_review_date(review_date) if review_date is not None else current.date().isoformat()
    target = date.fromisoformat(day_text)
    if not calendar_allows(calendar, target):
        return "non_trading_day"
    if scheduled and target == current.date() and current.timetz().replace(tzinfo=None) < run_at:
        return "before_review_time"
    return ""


def should_run(now: Any = None, calendar: Any = None, **kwargs: Any) -> bool:
    """``review_skip_reason`` 的布尔快捷入口，15:30 整视为可执行。"""
    return review_skip_reason(now, calendar, **kwargs) == ""


def load_watchlist(db: Any) -> list[str]:
    """默认自选股：环境变量 > 最近一次复盘标的 > 历史决策标的。"""
    env_symbols = os.getenv("FINAGENT_DAILY_REVIEW_SYMBOLS", "")
    if env_symbols.strip():
        return normalize_symbols(env_symbols)
    try:
        rows = db.query(
            "SELECT symbol FROM daily_reviews WHERE review_date = "
            "(SELECT MAX(review_date) FROM daily_reviews) ORDER BY symbol"
        )
        if rows:
            return normalize_symbols([r["symbol"] for r in rows])
        rows = db.query("SELECT DISTINCT symbol FROM decisions ORDER BY id")
        return normalize_symbols([r["symbol"] for r in rows])
    except Exception:
        logger.warning("读取默认自选股失败，按空列表处理", exc_info=True)
        return []


def _json_dumps(payload: Any) -> str:
    safe_payload = mask_result_for_storage(payload)
    return json.dumps(safe_payload, ensure_ascii=False, sort_keys=True, default=str)


def _json_loads(text: str) -> Any:
    try:
        return json.loads(text or "{}")
    except (TypeError, json.JSONDecodeError):
        return {"raw": text}


def _call_args(fn: Callable[..., Any], first: Any, second: Any) -> tuple[Any, ...]:
    """按可调用对象签名传参，兼容 analyzer(symbol) 与 analyzer(symbol, date)。"""
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return first, second
    if any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params):
        return first, second
    positional = [
        p for p in params
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    if len(positional) >= 2:
        return first, second
    return (first,)


async def _invoke(fn: Callable[..., Any], *args: Any) -> Any:
    value = fn(*args)
    if inspect.isawaitable(value):
        value = await value
    return value


def _error_text(exc: BaseException) -> str:
    return mask_text(f"{type(exc).__name__}: {exc}")[:2000]


class DailyReviewStore:
    """SQLite 复盘存储；可传 Database 实例或数据库路径。"""

    def __init__(self, db: Any):
        if isinstance(db, (str, Path)):
            from backend.db import Database

            db = Database(db)
        if db is None:
            raise ValueError("DailyReviewStore 需要 Database 或数据库路径")
        self.db = db
        self.db.execute(_DDL)
        self._migrate()
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_daily_reviews_date ON daily_reviews(review_date, symbol)"
        )

    def _migrate(self) -> None:
        """补齐旧库认领列；逐列检查，不能假设数据库支持 DROP/ADD COLUMN。"""
        try:
            columns = {
                row["name"] for row in self.db.query("PRAGMA table_info(daily_reviews)")
            }
        except Exception:
            logger.exception("读取 daily_reviews 表结构失败")
            raise
        for name, declaration in _MIGRATION_COLUMNS.items():
            if name in columns:
                continue
            try:
                self.db.execute(
                    f"ALTER TABLE daily_reviews ADD COLUMN {name} {declaration}"
                )
            except Exception:
                # 多进程同时初始化时，另一进程可能刚完成同一列迁移。
                latest = {
                    row["name"] for row in self.db.query("PRAGMA table_info(daily_reviews)")
                }
                if name not in latest:
                    raise

    def _update_rowcount(self, sql: str, params: tuple) -> int:
        """条件 UPDATE 的命中行数；不能使用 Database.execute 的 lastrowid 返回值。"""
        tx = getattr(self.db, "tx", None)
        if callable(tx):
            with tx() as conn:
                return int(conn.execute(sql, params).rowcount)
        return int(self.db.execute(sql, params))

    @staticmethod
    def _timestamp(now_text: str = "") -> str:
        return now_text or datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _lease_expires(timestamp: str, seconds: int) -> str:
        try:
            value = datetime.strptime(timestamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=CST)
        except ValueError:
            value = datetime.now(CST)
        return (value + timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M:%S")

    def get(self, review_date: str, symbol: str) -> dict | None:
        return self.db.query_one(
            "SELECT * FROM daily_reviews WHERE review_date=? AND symbol=?",
            (review_date, symbol),
        )

    def claim(
        self,
        review_date: str,
        symbol: str,
        owner: str,
        *,
        rerun: bool = False,
        now_text: str = "",
        lease_now_text: str = "",
        lease_seconds: int = 900,
    ) -> tuple[bool, dict | None]:
        """原子认领一个标的；返回 (是否获得执行权, 当前记录)。

        新行先 INSERT OR IGNORE，再由条件 UPDATE 竞争。成功者状态为 running；
        ok/degraded 默认不让后来者重跑，error 与过期 running 可重新认领。
        """
        timestamp = self._timestamp(now_text)
        lease_time = lease_now_text or self._timestamp()
        expires = self._lease_expires(lease_time, lease_seconds)
        self.db.execute(_ENSURE_ROW, (review_date, symbol, timestamp, timestamp))
        changed = self._update_rowcount(
            _CLAIM,
            (
                owner, expires, timestamp, review_date, symbol, int(rerun),
                owner, lease_time, owner, lease_time,
            ),
        )
        row = self.get(review_date, symbol)
        return changed == 1, row

    def finish_claim(
        self,
        review_date: str,
        symbol: str,
        owner: str,
        *,
        status: str,
        summary: str = "",
        result: Any = None,
        error: str = "",
        now_text: str = "",
    ) -> bool:
        """仅持有者可落分析结果，避免过期执行者覆盖新认领。"""
        timestamp = self._timestamp(now_text)
        changed = self._update_rowcount(
            _FINISH_CLAIM,
            (
                status, mask_text(summary)[:10000],
                _json_dumps(result if result is not None else {}),
                mask_text(error)[:4000], timestamp,
                review_date, symbol, owner,
            ),
        )
        return changed == 1

    def release_claim(
        self,
        review_date: str,
        symbol: str,
        owner: str,
        error: str,
        *,
        now_text: str = "",
    ) -> bool:
        timestamp = self._timestamp(now_text)
        changed = self._update_rowcount(
            _RELEASE_CLAIM,
            (mask_text(error)[:4000], timestamp, review_date, symbol, owner),
        )
        return changed == 1

    def renew_claim(
        self,
        review_date: str,
        symbol: str,
        owner: str,
        *,
        now_text: str = "",
        lease_now_text: str = "",
        lease_seconds: int = 900,
    ) -> bool:
        """长任务续期：仅当仍持有该行（owner 匹配、running 且租约未过期）时延长租约。

        条件更新保证不会复活已被他人接管的租约；返回 False 说明租约已过期或已被
        接管，调用方不应再写入结果（``finish_claim`` 的 owner 条件同样会拒绝）。
        仍存在的至多一次窗口：续期只发生在调用点，若执行者在两次续期之间崩溃、
        或续期/落库失败，租约过期后其他执行者仍可能重跑同一标的（分析至多重复一次）。
        """
        timestamp = self._timestamp(now_text)
        lease_time = lease_now_text or self._timestamp()
        expires = self._lease_expires(lease_time, lease_seconds)
        changed = self._update_rowcount(
            _RENEW_CLAIM,
            (expires, timestamp, review_date, symbol, owner, lease_time),
        )
        return changed == 1

    def claim_delivery(
        self,
        review_date: str,
        symbols: list[str],
        owner: str,
        *,
        now_text: str = "",
        lease_now_text: str = "",
        lease_seconds: int = 300,
    ) -> int:
        if not symbols:
            return 0
        timestamp = self._timestamp(now_text)
        lease_time = lease_now_text or self._timestamp()
        expires = self._lease_expires(lease_time, lease_seconds)
        placeholders = ",".join("?" for _ in symbols)
        sql = _CLAIM_DELIVERY.format(placeholders=placeholders)
        changed = self._update_rowcount(
            sql,
            (
                owner, expires, timestamp, review_date, *symbols,
                owner, lease_time, review_date, *symbols,
                review_date, *symbols, owner, lease_time,
            ),
        )
        return int(changed)

    def renew_delivery(
        self,
        review_date: str,
        symbols: list[str],
        owner: str,
        *,
        now_text: str = "",
        lease_now_text: str = "",
        lease_seconds: int = 300,
    ) -> int:
        """投递租约续期；返回续期成功的行数（0 表示租约已过期或已被接管）。

        仅 owner 匹配、状态仍为 sending 且租约未过期的行会被延长；已 ``sent`` 的行
        不参与，续期失败时调用方应放弃发送以免重复推送。
        仍存在的至多一次窗口：Webhook 远端已成功但状态落库失败/进程崩溃时，租约
        过期后其他执行者仍可能重发一次；已 ``sent`` 的记录不会重复推送。
        """
        if not symbols:
            return 0
        timestamp = self._timestamp(now_text)
        lease_time = lease_now_text or self._timestamp()
        expires = self._lease_expires(lease_time, lease_seconds)
        placeholders = ",".join("?" for _ in symbols)
        sql = _RENEW_DELIVERY.format(placeholders=placeholders)
        changed = self._update_rowcount(
            sql,
            (expires, timestamp, review_date, *symbols, owner, lease_time),
        )
        return int(changed)

    def finish_delivery(
        self,
        review_date: str,
        symbols: list[str],
        owner: str,
        status: str,
        error: str = "",
        *,
        now_text: str = "",
    ) -> int:
        if not symbols:
            return 0
        timestamp = self._timestamp(now_text)
        placeholders = ",".join("?" for _ in symbols)
        sql = _FINISH_DELIVERY.format(placeholders=placeholders)
        changed = self._update_rowcount(
            sql,
            (
                status, mask_text(error)[:4000], timestamp,
                review_date, *symbols, owner,
            ),
        )
        return int(changed)

    def list_for_date(self, review_date: str, symbols: list[str] | None = None) -> list[dict]:
        if symbols is not None and not symbols:
            return []
        if symbols:
            placeholders = ",".join("?" for _ in symbols)
            rows = self.db.query(
                f"SELECT * FROM daily_reviews WHERE review_date=? AND symbol IN ({placeholders})",
                (review_date, *symbols),
            )
            by_symbol = {row["symbol"]: row for row in rows}
            return [by_symbol[s] for s in symbols if s in by_symbol]
        return self.db.query(
            "SELECT * FROM daily_reviews WHERE review_date=? ORDER BY symbol",
            (review_date,),
        )

    def save(
        self,
        review_date: str,
        symbol: str,
        *,
        status: str,
        summary: str = "",
        result: Any = None,
        error: str = "",
        now_text: str = "",
    ) -> None:
        timestamp = self._timestamp(now_text)
        self.db.execute(_ENSURE_ROW, (review_date, symbol, timestamp, timestamp))
        self.db.execute(
            _SAVE,
            (
                status, mask_text(summary)[:10000],
                _json_dumps(result if result is not None else {}),
                mask_text(error)[:4000], timestamp, review_date, symbol,
            ),
        )

    def mark_delivery(
        self,
        review_date: str,
        symbols: list[str],
        status: str,
        error: str = "",
    ) -> None:
        if not symbols:
            return
        placeholders = ",".join("?" for _ in symbols)
        self.db.execute(
            f"UPDATE daily_reviews SET delivery_status=?, delivery_error=?, updated_at=? "
            f"WHERE review_date=? AND symbol IN ({placeholders})",
            (
                status, mask_text(error)[:4000],
                datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S"),
                review_date, *symbols,
            ),
        )

    def count(self, review_date: str | None = None) -> int:
        if review_date:
            row = self.db.query_one(
                "SELECT COUNT(*) AS n FROM daily_reviews WHERE review_date=?",
                (review_date,),
            )
        else:
            row = self.db.query_one("SELECT COUNT(*) AS n FROM daily_reviews")
        return int(row["n"]) if row else 0

    def latest_symbols(self) -> list[str]:
        rows = self.db.query(
            "SELECT symbol FROM daily_reviews WHERE review_date = "
            "(SELECT MAX(review_date) FROM daily_reviews) ORDER BY symbol"
        )
        return [row["symbol"] for row in rows]


class WebhookNotifier:
    """通用 JSON / 钉钉或企业微信 Markdown / Slack Webhook。"""

    def __init__(
        self,
        url: str,
        *,
        kind: str = "generic",
        timeout_seconds: float = 10.0,
        transport: Any = None,
    ):
        self.url = url
        self.kind = (kind or "generic").lower()
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    def payload(self, text: str, report: dict) -> dict:
        title = f"每日复盘 {report.get('review_date', '')}"
        if self.kind in {"dingtalk", "wecom", "wechat"}:
            return {
                "msgtype": "markdown",
                "markdown": {"title": title, "text": text},
            }
        if self.kind == "slack":
            return {"text": text}
        return {
            "text": text,
            "title": title,
            "date": report.get("review_date"),
            "status": report.get("status"),
            "summary": report.get("summary"),
            "results": report.get("results", []),
        }

    async def send(self, text: str, report: dict) -> dict:
        import httpx

        async with httpx.AsyncClient(
            timeout=self.timeout_seconds, transport=self.transport
        ) as client:
            response = await client.post(self.url, json=self.payload(text, report))
            if not 200 <= response.status_code < 300:
                raise RuntimeError(f"Webhook HTTP {response.status_code}")
            try:
                body = response.json()
            except ValueError:
                body = {}
        if isinstance(body, dict):
            if body.get("success") is False:
                raise RuntimeError(str(body.get("error") or body.get("message") or "Webhook 返回失败"))
            if "errcode" in body and str(body.get("errcode")) not in {"0", "None"}:
                raise RuntimeError(f"Webhook errcode={body.get('errcode')}: {body.get('errmsg', '')}")
            if body.get("code") not in (None, 0, 200, "0", "200") and body.get("success") is not True:
                raise RuntimeError(f"Webhook code={body.get('code')}: {body.get('message', '')}")
            if body.get("StatusCode") not in (None, 0, 200, "0", "200"):
                raise RuntimeError(
                    f"Webhook StatusCode={body.get('StatusCode')}: {body.get('StatusMessage', '')}"
                )
        return {"status_code": response.status_code, "response": body}


def _row_to_result(row: dict, skipped_existing: bool = False) -> dict:
    result = _json_loads(row.get("result_json", "{}"))
    return {
        "symbol": row["symbol"],
        "status": row["status"],
        "summary": row.get("summary", ""),
        "error": row.get("error", ""),
        "result": result,
        "delivery": row.get("delivery_status", "pending"),
        "delivery_status": row.get("delivery_status", "pending"),
        "delivery_error": row.get("delivery_error", ""),
        "skipped_existing": skipped_existing,
        "updated_at": row.get("updated_at", ""),
    }


def _normalize_analysis(raw: Any) -> dict:
    """把字符串或 dict 分析结果归一为 status/summary/result/error。"""
    if isinstance(raw, str):
        return {"status": "ok", "summary": raw.strip(), "result": {"text": raw}, "error": ""}
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raw = {"text": str(raw)}
    status = str(raw.get("status") or "").lower()
    ok = raw.get("ok")
    failed = ok is False or status in {"error", "failed", "failure"}
    error = str(raw.get("error") or raw.get("reason") or raw.get("message") or "")
    if failed:
        return {
            "status": "error",
            "summary": str(raw.get("summary") or ""),
            "result": raw,
            "error": error or "分析器返回失败",
        }
    summary = ""
    for key in ("summary", "thesis_digest", "conclusion", "review", "text"):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            summary = value.strip()
            break
    if not summary and raw.get("verdict"):
        summary = f"结论：{raw['verdict']}"
    degraded = bool(raw.get("degraded")) or status == "degraded"
    if raw.get("errors"):
        degraded = True
    return {
        "status": "degraded" if degraded else "ok",
        "summary": summary,
        "result": raw,
        "error": "",
    }


def render_markdown(report: dict, *, include_delivery: bool = True) -> str:
    day = report.get("review_date", "")
    lines = [f"# 每日复盘 {day}", ""]
    counts = report.get("summary") or {}
    if report.get("reason"):
        lines += [f"已跳过：`{report['reason']}`", ""]
        return "\n".join(lines)
    lines.append(
        f"共 {counts.get('total', 0)} 只；成功/降级 {counts.get('succeeded', 0)}；"
        f"失败 {counts.get('failed', 0)}；跳过已有 {counts.get('skipped_existing', 0)}。"
    )
    lines.append("")
    if not report.get("results"):
        lines += ["本次没有待复盘标的。", ""]
    for item in report.get("results", []):
        symbol = item.get("symbol", "")
        status = item.get("status", "")
        lines.append(f"## {symbol}（{status}）")
        lines.append("")
        if item.get("error"):
            lines += [f"- 错误：{item['error']}", ""]
        summary = item.get("summary") or "（分析器未提供摘要）"
        lines += [summary, ""]
        if item.get("skipped_existing"):
            lines += ["_该标的当日已有成功结果，本次未重复分析。_", ""]
    if include_delivery:
        delivery = report.get("delivery") or report.get("delivery_status")
        lines += [f"投递状态：`{delivery}`"]
        if report.get("delivery_error"):
            lines.append(f"投递错误：{report['delivery_error']}")
        lines.append("")
    lines += ["---", "仅为数据复盘记录，不构成投资建议。", ""]
    return "\n".join(lines)


@dataclass
class _ReviewRunState:
    """单次每日复盘的运行状态：标的、租约与累计统计。"""

    day: str
    current: datetime
    now_text: str
    owner: str
    rerun: bool
    scheduled: bool
    requested: list[str]
    skipped_existing: set[str] = field(default_factory=set)
    fresh_attempts: int = 0
    persistence_errors: dict[str, str] = field(default_factory=dict)


class DailyReviewService:
    def __init__(
        self,
        analyzer: Callable[..., Any] | None = None,
        store: DailyReviewStore | Any | None = None,
        *,
        db: Any = None,
        calendar: Any = None,
        clock: Any = None,
        output_dir: str | Path | None = None,
        webhook_url: str | None = None,
        webhook_sender: Any = None,
        webhook_type: str = "generic",
        webhook_transport: Any = None,
        analyzer_factory: Callable[[], Callable[..., Any]] | None = None,
        settings: Any = None,
        include_news: bool = True,
    ):
        if store is None:
            store = DailyReviewStore(db if db is not None else PROJECT_ROOT / "data" / "finagent.db")
        elif not isinstance(store, DailyReviewStore) and not hasattr(store, "get"):
            store = DailyReviewStore(store)
        self.store = store
        self.analyzer = analyzer
        self.analyzer_factory = analyzer_factory
        self.settings = settings
        self.include_news = include_news
        self.calendar = calendar
        self.clock = clock
        if output_dir is None:
            db_path = getattr(getattr(store, "db", None), "path", None)
            output_dir = Path(db_path).parent / "reviews" if db_path else PROJECT_ROOT / "data" / "reviews"
        self.output_dir = Path(output_dir)
        if webhook_url is None and webhook_sender is None:
            for env_name in (
                "FINAGENT_DAILY_REVIEW_WEBHOOK",
                "FINAGENT_DAILY_REVIEW_WEBHOOK_URL",
                "FINAGENT_WEBHOOK_URL",
            ):
                webhook_url = os.getenv(env_name, "")
                if webhook_url:
                    break
        self.webhook_url = (webhook_url or "").strip()
        self.webhook_sender = webhook_sender
        self.webhook_type = webhook_type or os.getenv(
            "FINAGENT_DAILY_REVIEW_WEBHOOK_TYPE", "generic"
        )
        self.webhook_transport = webhook_transport

    async def run_scheduled(self, review_date: str | date | None = None,
                            symbols: list[str] | None = None, **kwargs: Any) -> dict:
        return await self.run(review_date, symbols, scheduled=True, **kwargs)

    async def _claim_heartbeat(self, review_date: str, symbol: str, owner: str,
                               interval: float = 60.0) -> None:
        """分析执行期间周期性续期，覆盖长耗时窗口。

        续期失败（租约过期或已被接管）即停止心跳，由 ``finish_claim`` 的 owner
        条件兜底；仍存在至多一次窗口：执行者崩溃时租约过期后他人可能重跑一次。
        """
        while True:
            await asyncio.sleep(interval)
            try:
                if not self.store.renew_claim(review_date, symbol, owner):
                    logger.warning("复盘租约心跳续期失败，停止心跳: %s %s",
                                   review_date, symbol)
                    return
            except Exception:
                logger.warning("复盘租约心跳异常: %s %s", review_date, symbol,
                               exc_info=True)
                return

    @staticmethod
    def _skipped_report(day: str, reason: str) -> dict:
        return {
            "ok": True,
            "status": "skipped",
            "reason": reason,
            "review_date": day,
            "summary": {"total": 0, "succeeded": 0, "failed": 0, "skipped_existing": 0},
            "results": [],
            "delivery": "skipped",
            "delivery_status": "skipped",
            "delivery_error": "",
            "outputs": {},
        }

    def _resolve_analyzer(self, current: datetime) -> Callable[..., Any]:
        if self.analyzer is None:
            factory = self.analyzer_factory or (
                lambda: build_research_analyzer(
                    self.settings, include_news=self.include_news
                )
            )
            self.analyzer = factory()
        if isinstance(self.analyzer, ResearchDailyAnalyzer) and self.analyzer.now is None:
            self.analyzer.now = current
        return self.analyzer

    async def _analyze_symbol(self, day: str, symbol: str, owner: str,
                              current: datetime) -> dict:
        """单票分析（含心跳续期与异常归一）；绝不向外抛分析异常。"""
        try:
            analyzer = self._resolve_analyzer(current)
            args = _call_args(analyzer, symbol, day)
            heartbeat = asyncio.create_task(
                self._claim_heartbeat(day, symbol, owner))
            try:
                raw = await _invoke(analyzer, *args)
            finally:
                heartbeat.cancel()
            return _normalize_analysis(raw)
        except Exception as exc:
            logger.exception("每日复盘分析失败: %s %s", day, symbol)
            return {
                "status": "error",
                "summary": "",
                "result": {"ok": False},
                "error": _error_text(exc),
            }

    def _persist_symbol_result(self, state: _ReviewRunState, symbol: str,
                               normalized: dict) -> None:
        """分析完成后续期租约并落库；单票落库失败不中断其余标的。"""
        day, owner, now_text = state.day, state.owner, state.now_text
        try:
            # 分析已完成、结果尚未落库：先续期，避免长任务跨过租约后被他人接管。
            if not self.store.renew_claim(day, symbol, owner, now_text=now_text):
                logger.warning("复盘租约续期失败，可能已被其他执行者接管: %s %s",
                               day, symbol)
        except Exception:
            logger.warning("复盘租约续期异常: %s %s", day, symbol, exc_info=True)
        try:
            saved = self.store.finish_claim(
                day,
                symbol,
                owner,
                status=normalized["status"],
                summary=normalized["summary"],
                result=normalized["result"],
                error=normalized["error"],
                now_text=now_text,
            )
            if not saved:
                logger.warning("复盘结果已被其他租约接管: %s %s", day, symbol)
        except Exception as exc:
            # 单票落库失败不能中断其余标的；错误仍进入本次返回与本地报告。
            logger.exception("每日复盘落库失败: %s %s", day, symbol)
            state.persistence_errors[symbol] = f"存储失败: {_error_text(exc)}"
            try:
                self.store.release_claim(
                    day, symbol, owner, state.persistence_errors[symbol],
                    now_text=now_text
                )
            except Exception:
                logger.exception("释放复盘认领失败: %s %s", day, symbol)

    async def _process_symbol(self, state: _ReviewRunState, symbol: str) -> None:
        """认领 → 分析 → 续期落库；认领失败记入持久化错误，已成功记录跳过。"""
        try:
            claimed, existing = self.store.claim(
                state.day, symbol, state.owner, rerun=state.rerun,
                now_text=state.now_text
            )
        except Exception as exc:
            logger.exception("每日复盘认领失败: %s %s", state.day, symbol)
            state.persistence_errors[symbol] = f"存储失败: {_error_text(exc)}"
            return
        if not claimed:
            if existing and existing.get("status") in {"ok", "degraded"}:
                state.skipped_existing.add(symbol)
            return
        state.fresh_attempts += 1
        normalized = await self._analyze_symbol(
            state.day, symbol, state.owner, state.current)
        self._persist_symbol_result(state, symbol, normalized)

    def _collect_results(self, state: _ReviewRunState) -> list[dict]:
        """读取当日结果，并把落库失败、未进入 rows 的标的补回内存结果。"""
        rows = self.store.list_for_date(state.day, state.requested)
        results = [
            _row_to_result(row, row["symbol"] in state.skipped_existing)
            for row in rows
        ]
        stored_symbols = {item["symbol"] for item in results}
        for symbol in state.requested:
            if symbol not in stored_symbols:
                results.append({
                    "symbol": symbol,
                    "status": "error",
                    "summary": "",
                    "error": state.persistence_errors.get(symbol, "结果未能写入数据库"),
                    "result": {},
                    "delivery": "pending",
                    "delivery_status": "pending",
                    "delivery_error": "",
                    "skipped_existing": False,
                })
        return results

    @staticmethod
    def _report_status(total: int, failed: int) -> str:
        if total == 0:
            return "empty"
        if failed == total:
            return "failed"
        if failed:
            return "partial"
        return "completed"

    def _build_report(self, state: _ReviewRunState, results: list[dict]) -> dict:
        failed = sum(1 for item in results if item["status"] == "error")
        total = len(state.requested)
        return {
            "ok": failed == 0,
            "status": self._report_status(total, failed),
            "review_date": state.day,
            "scheduled": state.scheduled,
            "summary": {
                "total": total,
                "succeeded": total - failed,
                "failed": failed,
                "skipped_existing": len(state.skipped_existing),
                "fresh_attempts": state.fresh_attempts,
            },
            "results": results,
            "delivery": "pending",
            "delivery_status": "pending",
            "delivery_error": "",
            "outputs": {},
            "output_error": "",
        }

    async def _finalize_report(self, state: _ReviewRunState, report: dict) -> dict:
        """投递 → 回写状态与逐票投递字段 → 写本地 Markdown/JSON。"""
        requested = state.requested
        results = report["results"]
        await self._deliver(state.day, requested, report)
        report["delivery"] = report["delivery_status"]
        if report["delivery_status"] == "failed":
            report["ok"] = False
            if report["status"] == "completed":
                report["status"] = "partial"
        for item in results:
            if item["symbol"] in requested:
                item["delivery"] = report["delivery_status"]
                item["delivery_status"] = report["delivery_status"]
                item["delivery_error"] = report["delivery_error"]
        report["outputs"] = self._write_local(state.day, report)
        return report

    async def run(
        self,
        review_date: str | date | datetime | None = None,
        symbols: str | list[str] | tuple[str, ...] | None = None,
        *,
        now: Any = None,
        scheduled: bool = False,
        rerun: bool = False,
        force: bool | None = None,
    ) -> dict:
        if force is not None:
            rerun = force
        current = _resolve_now(now, self.clock)
        day = normalize_review_date(review_date or current.date())
        reason = review_skip_reason(
            current, self.calendar, review_date=day, scheduled=scheduled
        )
        if reason:
            return self._skipped_report(day, reason)

        watchlist_db = getattr(self.store, "db", None)
        requested = (
            normalize_symbols(symbols) if symbols is not None
            else load_watchlist(watchlist_db) if watchlist_db is not None else []
        )
        state = _ReviewRunState(
            day=day, current=current,
            now_text=current.strftime("%Y-%m-%d %H:%M:%S"),
            owner=uuid.uuid4().hex, rerun=rerun, scheduled=scheduled,
            requested=requested,
        )
        for symbol in requested:
            await self._process_symbol(state, symbol)
        results = self._collect_results(state)
        report = self._build_report(state, results)
        return await self._finalize_report(state, report)

    async def _deliver(
        self,
        day: str,
        symbols: list[str],
        report: dict,
    ) -> None:
        configured = bool(self.webhook_sender is not None or self.webhook_url)
        if not symbols:
            delivery = "skipped_empty" if configured else "not_configured"
            report["delivery_status"] = delivery
            return
        if not configured:
            report["delivery_status"] = "not_configured"
            self.store.mark_delivery(day, symbols, "not_configured")
            return

        owner = uuid.uuid4().hex
        now_text = datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S")
        # 已 sent 的标的永不重复推送：先剔除，再只对剩余标的认领/续期/发送，
        # 否则"批次含已 sent 标的"会让续期数恒小于批大小，剩余标的永久卡在 pending。
        try:
            current = self.store.list_for_date(day, symbols)
        except Exception as exc:
            report["delivery_status"] = "failed"
            report["delivery_error"] = _error_text(exc)
            logger.warning("每日复盘投递状态读取失败: %s", report["delivery_error"])
            return
        sent_symbols = {str(row.get("symbol")) for row in current
                        if row.get("delivery_status") == "sent"}
        targets = [s for s in symbols if s not in sent_symbols]
        if not targets:
            report["delivery_status"] = "sent"
            report["delivery_deduplicated"] = True
            return
        try:
            claimed = self.store.claim_delivery(day, targets, owner, now_text=now_text)
        except Exception as exc:
            report["delivery_status"] = "failed"
            report["delivery_error"] = _error_text(exc)
            logger.warning("每日复盘投递认领失败: %s", report["delivery_error"])
            return
        if claimed == 0:
            report["delivery_status"] = "pending"
            report["delivery_deduplicated"] = True
            return

        # 消息体只包含本次真正投递的标的，避免已 sent 标的摘要被重复推送。
        target_set = set(targets)
        payload = dict(report)
        payload["results"] = [
            item for item in (report.get("results") or [])
            if str((item or {}).get("symbol")) in target_set
        ]
        text = render_markdown(payload, include_delivery=False)
        sender = self.webhook_sender
        try:
            # 发送前续期：租约已过期或被他人接管时放弃发送，避免重复推送。
            renewed = self.store.renew_delivery(day, targets, owner, now_text=now_text)
        except Exception as exc:
            report["delivery_status"] = "failed"
            report["delivery_error"] = _error_text(exc)
            logger.warning("每日复盘投递续期失败: %s", report["delivery_error"])
            return
        if renewed != len(targets):
            # 只有本次认领到的全部标的租约都在手时才允许发送；缺一说明有标的被
            # 他人接管，整批推送会造成重复投递。
            report["delivery_status"] = "pending"
            report["delivery_deduplicated"] = True
            logger.warning("投递租约未全量续期（%s/%s），放弃本次发送以避免重复推送: %s",
                           renewed, len(targets), day)
            return
        try:
            if sender is None:
                sender = WebhookNotifier(
                    self.webhook_url,
                    kind=self.webhook_type,
                    transport=self.webhook_transport,
                )
            send_fn = getattr(sender, "send", sender)
            args = _webhook_args(send_fn, text, payload)
            response = await _invoke(send_fn, *args)
            if response is False:
                raise RuntimeError("Webhook 发送方返回 False")
            if isinstance(response, dict) and response.get("ok") is False:
                raise RuntimeError(str(response.get("error") or "Webhook 发送失败"))
            report["delivery_status"] = "sent"
            try:
                self.store.finish_delivery(day, targets, owner, "sent", now_text=now_text)
            except Exception:
                # 远端已成功；保留 sending 租约，过期后重试属于无法避免的至少一次语义。
                logger.exception("投递成功状态落库失败: %s", day)
        except Exception as exc:
            error = _error_text(exc)
            logger.warning("每日复盘 Webhook 投递失败: %s", error)
            report["delivery_status"] = "failed"
            report["delivery_error"] = error
            try:
                self.store.finish_delivery(
                    day, targets, owner, "failed", error, now_text=now_text
                )
            except Exception:
                logger.exception("投递失败状态落库失败: %s", day)

    def _write_local(self, day: str, report: dict) -> dict[str, str]:
        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            report["output_error"] = _error_text(exc)
            logger.warning("每日复盘输出目录创建失败: %s", _error_text(exc))
            return {}
        stem = f"daily_review_{day}"
        md_path = self.output_dir / f"{stem}.md"
        json_path = self.output_dir / f"{stem}.json"
        outputs = {"markdown": str(md_path), "json": str(json_path)}
        report["outputs"] = outputs
        try:
            md_path.write_text(render_markdown(report), encoding="utf-8")
        except OSError as exc:
            outputs.pop("markdown", None)
            report["output_error"] = _error_text(exc)
            logger.warning("每日复盘 Markdown 写入失败: %s", _error_text(exc))
        try:
            # outputs 已确定，JSON 与调用方最终看到的路径保持一致。
            json_path.write_text(_json_dumps(report), encoding="utf-8")
        except OSError as exc:
            outputs.pop("json", None)
            report["output_error"] = _error_text(exc)
            logger.warning("每日复盘 JSON 写入失败: %s", _error_text(exc))
        return outputs


def _webhook_args(sender: Callable[..., Any], text: str, report: dict) -> tuple[Any, ...]:
    try:
        params = list(inspect.signature(sender).parameters.values())
    except (TypeError, ValueError):
        return text, report
    positional = [
        p for p in params
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    if any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params) or len(positional) >= 2:
        return text, report
    if not positional:
        return (report,)
    name = positional[0].name.lower()
    if name in {"payload", "report", "data", "body"}:
        return (report,)
    return (text,)


async def run_daily_review(
    symbols: str | list[str] | None = None,
    review_date: str | date | datetime | None = None,
    *,
    analyzer: Callable[..., Any] | None = None,
    db: Any = None,
    store: DailyReviewStore | None = None,
    calendar: Any = None,
    now: Any = None,
    clock: Any = None,
    output_dir: str | Path | None = None,
    webhook_url: str | None = None,
    webhook_sender: Any = None,
    scheduled: bool = False,
    rerun: bool = False,
    force: bool | None = None,
    **kwargs: Any,
) -> dict:
    """一次性服务入口；参数顺序便于 ``run_daily_review(symbols, date)``。"""
    if force is not None:
        rerun = force
    if clock is None and now is not None:
        clock = now
    service = DailyReviewService(
        analyzer=analyzer,
        store=store,
        db=db,
        calendar=calendar,
        clock=clock,
        output_dir=output_dir,
        webhook_url=webhook_url,
        webhook_sender=webhook_sender,
        **kwargs,
    )
    return await service.run(
        review_date, symbols, now=now, scheduled=scheduled, rerun=rerun
    )


async def daily_review_loop(
    service: DailyReviewService,
    *,
    stop_event: Any = None,
    poll_seconds: float = 60.0,
) -> None:
    """轻量调度循环；由主应用生命周期创建/取消，不负责修改 app.py。"""
    import asyncio

    while stop_event is None or not stop_event.is_set():
        try:
            await service.run_scheduled()
        except Exception:
            logger.exception("每日复盘调度循环异常")
        if stop_event is None:
            await asyncio.sleep(poll_seconds)
            continue
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=poll_seconds)
        except TimeoutError:
            continue


class ResearchDailyAnalyzer:
    """复用行情、财务与新闻服务的确定性四维分析器（不调用 LLM）。"""

    def __init__(self, market: Any, research: Any, search: Any = None, *,
                 include_news: bool = True, now: Any = None):
        self.market = market
        self.research = research
        self.search = search
        self.include_news = include_news
        self.now = now

    async def _market_dimension(self, symbol: str, review_date: str,
                                dimensions: dict[str, Any],
                                errors: dict[str, str]) -> str:
        """行情 + 技术指标维度；返回最新K线日期（失败返回空串）。"""
        try:
            df = await self.market.get_kline_raw(symbol, 250)
            if df is None or df.empty or "close" not in df.columns:
                raise ValueError("K线数据为空")
            work = df.copy()
            work["_review_date"] = work["date"].astype(str).str[:10]
            hist = work[work["_review_date"] <= review_date].sort_values("_review_date")
            if hist.empty:
                raise ValueError(f"没有 {review_date} 及之前的K线")
            close = hist["close"].astype(float).dropna()
            if close.empty:
                raise ValueError("K线收盘价为空")
            last_close = float(close.iloc[-1])
            prev_close = float(close.iloc[-2]) if len(close) >= 2 else None
            latest_date = str(hist["_review_date"].iloc[-1])
            change = (last_close / prev_close - 1) if prev_close else None
            dimensions["market"] = {
                "date": latest_date,
                "close": round(last_close, 4),
                "pct_chg": round(change * 100, 3) if change is not None else None,
                "bars": len(hist),
            }
            from backend.data.precompute import compute_indicators

            dimensions["technical"] = compute_indicators(hist.drop(columns=["_review_date"]))
            return latest_date
        except Exception as exc:
            errors["market_technical"] = _error_text(exc)
            return ""

    async def _fundamental_dimension(self, symbol: str, is_historical: bool,
                                     dimensions: dict[str, Any],
                                     errors: dict[str, str]) -> None:
        if is_historical:
            # Provider 的财务指标是当前最新快照，没有目标历史时点版本。
            errors["fundamental"] = "历史日期复盘不注入当前财务快照，避免前视偏差"
            return
        try:
            financial = await self.research.get_financial(symbol)
            dimensions["fundamental"] = financial
            if isinstance(financial, dict) and financial.get("ok") is False:
                errors["fundamental"] = str(financial.get("reason") or "财务数据不可用")
        except Exception as exc:
            errors["fundamental"] = _error_text(exc)

    async def _news_dimension(self, symbol: str, is_historical: bool,
                              dimensions: dict[str, Any],
                              errors: dict[str, str]) -> None:
        if not (self.include_news and self.search is not None):
            return
        if is_historical:
            # 搜索服务只有近 24/72 小时窗口，无法证明历史复盘当日的信息集。
            errors["news"] = "历史日期复盘不注入实时新闻，避免前视偏差"
            return
        try:
            news = await self.search.search_news(
                f"{symbol} 股票 新闻", symbol=symbol, hours=72, count=8
            )
            dimensions["news"] = news
            if isinstance(news, dict) and news.get("reason"):
                errors["news"] = str(news["reason"])
        except Exception as exc:
            errors["news"] = _error_text(exc)

    @staticmethod
    def _summary_parts(symbol: str, review_date: str, latest_date: str,
                       dimensions: dict[str, Any], errors: dict[str, str]) -> list[str]:
        parts = [f"{symbol} 截至 {latest_date or review_date}"]
        market_row = dimensions.get("market") or {}
        if market_row.get("close") is not None:
            line = f"收盘 {market_row['close']}"
            if market_row.get("pct_chg") is not None:
                line += f"，日涨跌 {market_row['pct_chg']:+.2f}%"
            parts.append(line)
        technical = dimensions.get("technical") or {}
        if technical.get("rsi14") is not None:
            parts.append(f"RSI14={technical['rsi14']}")
        if technical.get("ma20") is not None:
            parts.append(f"MA20={technical['ma20']}")
        news = dimensions.get("news") or {}
        if news.get("ok") and news.get("aggregate_sentiment") is not None:
            parts.append(f"新闻情绪={news['aggregate_sentiment']}")
        if errors:
            parts.append("降级维度：" + "、".join(sorted(errors)))
        return parts

    async def __call__(self, symbol: str, review_date: str) -> dict:
        errors: dict[str, str] = {}
        dimensions: dict[str, Any] = {}
        latest_date = await self._market_dimension(
            symbol, review_date, dimensions, errors)
        is_historical = review_date != _resolve_now(self.now).date().isoformat()
        await self._fundamental_dimension(symbol, is_historical, dimensions, errors)
        await self._news_dimension(symbol, is_historical, dimensions, errors)
        if not dimensions:
            detail = "; ".join(f"{k}: {v}" for k, v in errors.items())
            raise RuntimeError(f"所有分析维度均失败：{detail}")
        parts = self._summary_parts(symbol, review_date, latest_date, dimensions, errors)
        return {
            "ok": True,
            "degraded": bool(errors),
            "summary": "；".join(parts),
            "review_date": review_date,
            "data_as_of": latest_date or review_date,
            "dimensions": dimensions,
            "errors": errors,
        }


def build_research_analyzer(settings: Any = None, *, include_news: bool = True) -> ResearchDailyAnalyzer:
    """从现有 Provider/ResearchTools/SearchService 组装真实分析器。"""
    from backend.config import load_settings
    from backend.data.precompute import PrecomputeService
    from backend.data.providers import build_provider
    from backend.data.ratelimit import TokenBucket
    from backend.data.snapshot import SnapshotService
    from backend.tools.market import MarketTools
    from backend.tools.research import ResearchTools
    from backend.tools.search import SearchService

    if settings is None:
        settings = load_settings()
    provider = build_provider(settings)
    bucket = TokenBucket(settings.data.rate_limit_rps, settings.data.rate_limit_burst)
    snapshot = SnapshotService(settings, provider=provider)
    market = MarketTools(
        snapshot=snapshot,
        bucket=bucket,
        kline_cache_ttl=settings.data.kline_cache_ttl,
        cassette_dir=settings.cassette_dir,
        demo_mode=settings.app.demo_mode,
        provider=provider,
    )
    from backend.security.keyring_loader import load_key

    search = SearchService(settings, {
        "bocha_key": load_key("bocha_key"),
        "zhipu_search_key": load_key("zhipu_search_key"),
    }, snapshot)
    research = ResearchTools(market, search, PrecomputeService(), bucket=bucket)
    return ResearchDailyAnalyzer(market, research, search, include_news=include_news)
