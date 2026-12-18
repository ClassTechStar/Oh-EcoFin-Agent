"""冷启动分段与资源观测（深度优化 §5.3，S4-T08/T10）。

阶段与文案与方案 §5.3 表一致：
S0 壳启动 → S1 读取设置 → S2 演示数据就绪（可进入 DEMO）→ S3 分析模块就绪 → S4 智能投研就绪。
"""

from __future__ import annotations

import os
import sys
from typing import Any

STARTUP_STAGES: tuple[dict[str, Any], ...] = (
    {"stage": "S0", "progress": 5, "text": "启动本地服务…"},
    {"stage": "S1", "progress": 10, "text": "读取设置"},
    {"stage": "S2", "progress": 30, "text": "演示数据就绪"},
    {"stage": "S3", "progress": 70, "text": "分析模块就绪"},
    {"stage": "S4", "progress": 100, "text": "智能投研就绪"},
)


def compute_ready(ctx: Any) -> dict[str, bool]:
    """按运行时装配事实计算各阶段就绪状态（不伪造）。"""
    has_analysis = getattr(ctx, "reports", None) is not None and getattr(
        ctx, "analysis", None) is not None
    has_agent = getattr(ctx, "react", None) is not None and getattr(
        ctx, "gateway", None) is not None
    demo_ready = getattr(ctx, "snapshot", None) is not None and getattr(
        ctx, "catalog", None) is not None
    return {"demo": bool(demo_ready), "analysis": bool(has_analysis),
            "agent": bool(has_agent)}


def current_stage(ready: dict[str, bool]) -> str:
    if ready.get("agent"):
        return "S4"
    if ready.get("analysis"):
        return "S3"
    if ready.get("demo"):
        return "S2"
    return "S1"


def health_stage_payload(ctx: Any) -> dict[str, Any]:
    ready = compute_ready(ctx)
    stage = current_stage(ready)
    return {
        "stage": stage,
        "ready": ready,
        "startup_stages": [dict(item) for item in STARTUP_STAGES],
    }


def process_rss_mb() -> float | str:
    """进程 RSS（MB）；无法采集时诚实返回 not_available 而不是 0。"""
    try:
        if sys.platform.startswith("win"):
            import ctypes
            from ctypes import wintypes

            class ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(ProcessMemoryCounters)
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(
                    handle, ctypes.byref(counters), counters.cb):
                return round(counters.WorkingSetSize / (1024 * 1024), 2)
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF)
        divisor = 1024 * 1024 if sys.platform == "darwin" else 1024
        return round(usage.ru_maxrss / divisor, 2)
    except Exception:
        return "not_available"


def memory_payload() -> dict[str, Any]:
    rss = process_rss_mb()
    return {"rss_mb": rss, "android_peak_target_mb": 300,
            "source": "psapi" if sys.platform.startswith("win") else "getrusage",
            "pid": os.getpid()}
