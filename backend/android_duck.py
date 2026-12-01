"""Android 平台的 DuckDB 语义适配器（SQLite + 自定义聚合/函数）。

目标：让 backend/analysis/modules.py 与 query 层的 SQL 在不依赖 DuckDB 的
平台上原样运行。兼容面（按本项目分析模块的实际 SQL 盘点）：

- 聚合：STDDEV_SAMP / quantile_cont(x, p) / corr(x, y) / MEDIAN / approx_quantile
- 标量：strftime(value, fmt)（DuckDB 参数序） / date_trunc(unit, value) /
  quarter(value) / TRY_CAST(x AS DATE) → try_cast_date(x) 改写
- GROUP BY 序号（`GROUP BY 1[, 2]`）→ 展开为 SELECT 输出别名
- 其余（CTE / JOIN USING / CASE WHEN / COUNT(DISTINCT) / LIMIT ?）SQLite 原生支持

超时：set_progress_handler + deadline 标志模拟 conn.interrupt()；
超时抛 AndroidDuckInterrupt（对齐 duckdb.InterruptException 的捕获语义）。

类型语义：DuckDB 里 NULL 参与 JOIN/聚合的方式与 SQLite 一致（聚合默认
跳过 NULL 在自定义聚合中显式处理）。
"""

from __future__ import annotations

import math
import re
import sqlite3
import time
from datetime import datetime
from typing import Any

_TRY_CAST_RE = re.compile(
    r"TRY_CAST\s*\(\s*([^()]+?)\s+AS\s+(DATE|TIMESTAMP)\s*\)", re.IGNORECASE)
_GROUP_NUM_RE = re.compile(r"\bGROUP\s+BY\s+((?:\d+\s*,\s*)*\d+)", re.IGNORECASE)
_SELECT_COLS_RE = re.compile(
    r"\bSELECT\s+(.+?)\s+FROM\b", re.IGNORECASE | re.DOTALL)


class AndroidDuckError(Exception):
    """对齐 duckdb.Error 的捕获语义。"""


class AndroidDuckInterrupt(AndroidDuckError):  # noqa: N818 (对齐 InterruptException)
    """对齐 duckdb.InterruptException 的捕获语义。"""


def _split_top_commas(text: str) -> list[str]:
    """括号/引号感知的顶层逗号切分（用于 SELECT 输出列）。"""
    parts: list[str] = []
    depth = 0
    quote = ""
    buf: list[str] = []
    for ch in text:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in "'\"":
            quote = ch
            buf.append(ch)
            continue
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
            continue
        buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _column_alias(expr: str, index: int) -> str:
    """取 SELECT 输出列的别名：AS name 优先，否则表达式尾标识符。"""
    m = re.search(r"\bAS\s+[\"\`]?([A-Za-z_][\w]*)[\"\`]?\s*$", expr.strip(),
                  re.IGNORECASE)
    if m:
        return m.group(1)
    stripped = expr.strip()
    m2 = re.search(r"[\"\`]?([A-Za-z_]\w*)[\"\`]?\s*$", stripped)
    if m2:
        return m2.group(1)
    return f"col{index + 1}"


def _rewrite_group_ordinal(sql: str) -> str:
    """`GROUP BY 1, 2` → `GROUP BY <别名1>, <别名2>`（SQLite 不支持序号）。"""
    def repl(match: re.Match) -> str:
        nums = [n.strip() for n in match.group(1).split(",")]
        head = sql[: match.start()]
        sel = _SELECT_COLS_RE.search(head)
        aliases: list[str] = []
        if sel:
            cols = _split_top_commas(sel.group(1))
            for n in nums:
                idx = int(n) - 1
                if 0 <= idx < len(cols):
                    aliases.append(_column_alias(cols[idx], idx))
                else:
                    aliases.append(n)
        if not all(a and not a.isdigit() for a in aliases):
            return match.group(0)
        return "GROUP BY " + ", ".join(aliases)

    return _GROUP_NUM_RE.sub(repl, sql)


def _parse_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d",
                "%Y/%m/%d", "%Y-%m-%d %H:%M", "%Y%m%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _py_strftime(value: Any, fmt: str) -> Any:
    dt = _parse_dt(value)
    if dt is None:
        return None
    try:
        return dt.strftime(fmt)
    except (ValueError, TypeError):
        return None


def _py_date_trunc(unit: str, value: Any) -> Any:
    dt = _parse_dt(value)
    if dt is None:
        return None
    if unit == "day":
        return dt.strftime("%Y-%m-%d")
    if unit == "week":
        monday = dt - (dt.weekday() * __import__("datetime").timedelta(days=1))
        return monday.strftime("%Y-%m-%d")
    if unit == "month":
        return dt.strftime("%Y-%m-01")
    if unit == "quarter":
        q_first = ((dt.month - 1) // 3) * 3 + 1
        return f"{dt.year}-{q_first:02d}-01"
    if unit == "year":
        return f"{dt.year}-01-01"
    return None


def _py_quarter(value: Any) -> Any:
    dt = _parse_dt(value)
    return None if dt is None else (dt.month - 1) // 3 + 1


def _py_try_cast_date(value: Any) -> Any:
    dt = _parse_dt(value)
    return None if dt is None else dt.strftime("%Y-%m-%d")


def _py_try_cast_ts(value: Any) -> Any:
    dt = _parse_dt(value)
    return None if dt is None else dt.strftime("%Y-%m-%d %H:%M:%S")


class _QuantileCont:
    """quantile_cont(x, p)：连续分位数（线性插值），与 DuckDB 语义一致。"""

    def __init__(self) -> None:
        self.q: float | None = None
        self.values: list[float] = []

    def step(self, x: Any, q: Any) -> None:
        if x is None or q is None:
            return
        try:
            xv = float(x)
        except (TypeError, ValueError):
            return
        if math.isnan(xv):
            return
        self.q = float(q)
        self.values.append(xv)

    def finalize(self) -> Any:
        if not self.values or self.q is None:
            return None
        data = sorted(self.values)
        pos = self.q * (len(data) - 1)
        lo = int(math.floor(pos))
        hi = min(lo + 1, len(data) - 1)
        frac = pos - lo
        return data[lo] + (data[hi] - data[lo]) * frac


class _Corr:
    def __init__(self) -> None:
        self.n = 0
        self.sx = self.sy = self.sxx = self.syy = self.sxy = 0.0

    def step(self, x: Any, y: Any) -> None:
        try:
            xv, yv = float(x), float(y)
        except (TypeError, ValueError):
            return
        if math.isnan(xv) or math.isnan(yv):
            return
        self.n += 1
        self.sx += xv
        self.sy += yv
        self.sxx += xv * xv
        self.syy += yv * yv
        self.sxy += xv * yv

    def finalize(self) -> Any:
        if self.n < 2:
            return None
        mx = self.sx / self.n
        my = self.sy / self.n
        var_x = self.sxx - self.n * mx * mx
        var_y = self.syy - self.n * my * my
        denom = math.sqrt(max(var_x, 0.0) * max(var_y, 0.0))
        if denom == 0:
            return None
        cov = self.sxy - self.n * mx * my
        return max(-1.0, min(1.0, cov / denom))


class _StddevSamp:
    def __init__(self) -> None:
        self.n = 0
        self.sum = self.sum_sq = 0.0

    def step(self, x: Any) -> None:
        try:
            xv = float(x)
        except (TypeError, ValueError):
            return
        if math.isnan(xv):
            return
        self.n += 1
        self.sum += xv
        self.sum_sq += xv * xv

    def finalize(self) -> Any:
        if self.n < 2:
            return None
        mean = self.sum / self.n
        var = (self.sum_sq - self.n * mean * mean) / (self.n - 1)
        return math.sqrt(max(var, 0.0))


class _Median:
    def __init__(self) -> None:
        self.values: list[float] = []

    def step(self, x: Any) -> None:
        try:
            xv = float(x)
        except (TypeError, ValueError):
            return
        if not math.isnan(xv):
            self.values.append(xv)

    def finalize(self) -> Any:
        if not self.values:
            return None
        data = sorted(self.values)
        pos = 0.5 * (len(data) - 1)
        lo = int(math.floor(pos))
        hi = min(lo + 1, len(data) - 1)
        frac = pos - lo
        return data[lo] + (data[hi] - data[lo]) * frac


class _ApproxQuantile(_QuantileCont):
    """approx_quantile(col, p)：Android 桥直接给出精确分位数（等值语义）。"""

    def step(self, x: Any, q: Any) -> None:  # 与 quantile_cont 相同签名
        super().step(x, q)


class AndroidCursor:
    def __init__(self, description: list[tuple] | None, rows: list[tuple]):
        self.description = description
        self._rows = rows
        self._pos = 0

    def fetchone(self) -> tuple | None:
        if self._pos >= len(self._rows):
            return None
        row = self._rows[self._pos]
        self._pos += 1
        return row

    def fetchmany(self, size: int = 1) -> list[tuple]:
        out = self._rows[self._pos:self._pos + size]
        self._pos += len(out)
        return out

    def fetchall(self) -> list[tuple]:
        out = self._rows[self._pos:]
        self._pos = len(self._rows)
        return out


class AndroidDuckConn:
    """duckdb.DuckDBPyConnection 的 Android 等价子集。"""

    def __init__(self, path: str = ":memory:", read_only: bool = False):
        self._conn = sqlite3.connect(
            f"file:{path}?mode=ro" if read_only and path != ":memory:"
            else path,
            uri=path != ":memory:", check_same_thread=False)
        self._conn.create_function("strftime", 2, _py_strftime)
        self._conn.create_function("date_trunc", 2, _py_date_trunc)
        self._conn.create_function("quarter", 1, _py_quarter)
        self._conn.create_function("try_cast_date", 1, _py_try_cast_date)
        self._conn.create_function("try_cast_timestamp", 1, _py_try_cast_ts)
        self._conn.create_aggregate("quantile_cont", 2, _QuantileCont)
        self._conn.create_aggregate("approx_quantile", 2, _ApproxQuantile)
        self._conn.create_aggregate("corr", 2, _Corr)
        self._conn.create_aggregate("STDDEV_SAMP", 1, _StddevSamp)
        self._conn.create_aggregate("median", 1, _Median)
        self._deadline = 0.0
        self._interrupted = False

    # ---------- duckdb 兼容面 ----------

    def interrupt(self) -> None:
        self._interrupted = True

    def close(self) -> None:
        self._conn.close()

    def set_progress_deadline(self, seconds: float) -> None:
        """超时中断：每 1000 条 VM 指令检查一次 deadline。"""
        self._deadline = time.monotonic() + max(seconds, 0.5)
        self._interrupted = False

        def handler() -> int:
            if self._interrupted or (
                    self._deadline and time.monotonic() > self._deadline):
                return 1
            return 0

        self._conn.set_progress_handler(handler, 1000)

    def execute(self, sql: str, params: list | tuple = ()) -> AndroidCursor:
        if "GROUP BY 1" in sql.upper().replace("  ", " "):
            sql = _rewrite_group_ordinal(sql)
        sql = _TRY_CAST_RE.sub(
            lambda m: (f"try_cast_date({m.group(1).strip()})"
                       if m.group(2).upper() == "DATE"
                       else f"try_cast_timestamp({m.group(1).strip()})"), sql)
        try:
            cursor = self._conn.execute(sql, list(params))
        except sqlite3.OperationalError as e:
            msg = str(e).lower()
            if "interrupt" in msg:
                raise AndroidDuckInterrupt(str(e)) from e
            raise AndroidDuckError(str(e)) from e
        description = [(d[0], None, None, None, None, None, None)
                       for d in (cursor.description or [])]
        rows = cursor.fetchall()
        return AndroidCursor(description or None, rows)
