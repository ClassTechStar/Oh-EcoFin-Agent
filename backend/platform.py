"""运行平台判定。

- 桌面/服务器（Windows/Linux/macOS）：完整能力（DuckDB + AKShare + 沙箱）
- Android（Chaquopy 内嵌 CPython）：FINAGENT_PLATFORM=android，
  数据/分析层落到 SQLite 桥（backend/android_duck.py），行情走冻结卡带，
  沙箱强制关闭。
"""

from __future__ import annotations

import os


def is_android() -> bool:
    return os.environ.get("FINAGENT_PLATFORM", "").strip().lower() == "android"
