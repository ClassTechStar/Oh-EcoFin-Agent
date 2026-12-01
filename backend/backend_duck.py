"""DuckDB 门面：桌面用真 DuckDB；Android（FINAGENT_PLATFORM=android）
自动切换 SQLite 语义桥（backend/android_duck.py）。

使用点只 import 本模块，不直接 import duckdb，保证两个平台共用同一份
分析模块/查询层 SQL 代码。
"""

from __future__ import annotations

from backend.platform import is_android

if is_android():
    from backend.android_duck import (
        AndroidDuckConn as DuckConn,
    )
    from backend.android_duck import (
        AndroidDuckError as DuckError,
    )
    from backend.android_duck import (
        AndroidDuckInterrupt as DuckInterrupt,
    )

    def connect(path: str, read_only: bool = False) -> DuckConn:
        return DuckConn(path, read_only=read_only)

    def connect_memory() -> DuckConn:
        return DuckConn()

else:
    import duckdb

    DuckConn = duckdb.DuckDBPyConnection
    DuckInterrupt = duckdb.InterruptException
    DuckError = duckdb.Error

    def connect(path: str, read_only: bool = False) -> DuckConn:
        return duckdb.connect(str(path), read_only=read_only)

    def connect_memory() -> DuckConn:
        return duckdb.connect()

__all__ = ["DuckConn", "DuckError", "DuckInterrupt", "connect", "connect_memory"]
