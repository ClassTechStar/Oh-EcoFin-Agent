"""冷启动与内存基准（深度优化 §7，S4-T15）：输出 JSON 供 docs/bench 与 bench.yml 留档。

用法：python scripts/bench_startup.py [--rounds 1] [--out docs/bench/startup_local.json]
指标：create_app 冷启动耗时（ms）、/api/health 首次响应、进程 RSS（MB）、阶段字段。
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app import create_app  # noqa: E402
from backend.ops.startup import memory_payload, process_rss_mb  # noqa: E402
from scripts.verify_capability_matrix import hermetic_settings  # noqa: E402


def measure(rounds: int = 1) -> dict:
    timings: list[float] = []
    stage_payload: dict = {}
    for _ in range(max(1, int(rounds))):
        with tempfile.TemporaryDirectory(prefix="oh-ecofin-bench-",
                                         ignore_cleanup_errors=True) as temp:
            settings = hermetic_settings(temp)
            started = time.perf_counter()
            app = create_app(settings)
            elapsed_ms = (time.perf_counter() - started) * 1000
            timings.append(elapsed_ms)
            health = app.state.ctx
            from backend.ops.startup import health_stage_payload

            stage_payload = health_stage_payload(health)
    rss = process_rss_mb()
    return {
        "ok": True,
        "bench": "startup",
        "rounds": len(timings),
        "cold_start_ms": round(sum(timings) / len(timings), 2),
        "cold_start_min_ms": round(min(timings), 2),
        "cold_start_max_ms": round(max(timings), 2),
        "rss_mb": rss,
        "memory": memory_payload(),
        "stage": stage_payload.get("stage"),
        "ready": stage_payload.get("ready"),
        "targets": {"s2_seconds": 8, "s4_seconds": 30, "android_peak_rss_mb": 300},
        "honesty": {
            "android_emulator": "not_measured_without_emulator",
            "note": "本文件为当前主机后端冷启动/RSS 实测；Android 模拟器指标须在安卓构建环境补测，不得编造。",
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="冷启动与内存基准（S4-T15）")
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    payload = measure(args.rounds)
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out)
        if not out.is_absolute():
            out = ROOT / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
