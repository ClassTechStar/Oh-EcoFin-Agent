#!/usr/bin/env python3
"""第二轮新模块微基准：容量公式 / purged CV / Alpha158 因子 / 检索上下文（离线确定性）。

输出 docs/bench/round2_microbench.json，--check 仅校验产物存在且 executed=true（耗时数值不逐字节比对）。
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.memory.retrieval import build_retrieval_context  # noqa: E402
from backend.quant.alpha158 import FactorEngine  # noqa: E402
from backend.quant.capacity import capacity_score  # noqa: E402
from backend.quant.fixtures import synthetic_ohlcv  # noqa: E402
from backend.quant.purged import PurgedKFold  # noqa: E402
from backend.version import APP_VERSION  # noqa: E402

OUT = ROOT / "docs" / "bench" / "round2_microbench.json"


def _timed(fn, rounds: int) -> dict:
    samples = []
    for _ in range(rounds):
        t0 = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t0) * 1000.0)
    return {
        "rounds": rounds,
        "median_ms": round(statistics.median(samples), 3),
        "mean_ms": round(statistics.mean(samples), 3),
        "max_ms": round(max(samples), 3),
    }


def run_all() -> dict:
    import numpy as np
    import pandas as pd

    # 1) 容量公式：2000 次纯函数评分
    cap = _timed(lambda: capacity_score(6.0, 0.35, 0.20), 2000)

    # 2) purged CV：500 行 × 50 次切分（purge=5, embargo=5）
    times = pd.bdate_range("2024-01-02", periods=500).to_numpy()
    t1 = times[np.minimum(np.arange(500) + 5, 499)]
    X = pd.DataFrame({"x": np.arange(500, dtype=float)}, index=times)
    cv = PurgedKFold(n_splits=4, purge=5, embargo=5)
    cv.set_evaluation_times(times).set_label_end_times(t1)
    purged = _timed(lambda: list(cv.split(X)), 50)

    # 3) Alpha158 子集：120 天 × 10 条因果因子 × 5 轮
    ohlcv = synthetic_ohlcv(days=120, seed=42)
    engine = FactorEngine()
    names = [s["name"] for s in engine.specs[:10]]
    factors = _timed(lambda: engine.compute(ohlcv, names=names), 5)

    # 4) 检索上下文：200 条历史 × 50 轮 lexical_rag
    history = [{"role": "user", "text": f"第 {i} 条教学对话记录，讨论风险等级与分散化"} for i in range(200)]
    retrieval = _timed(
        lambda: build_retrieval_context("风险等级与分散化", mode="lexical_rag", top_k=4,
                                        cross_history=history, settings=None), 50)

    return {
        "executed": True, "schema_version": "1.0", "task": "round2_new_modules_microbench",
        "environment": {"python": platform.python_version(), "platform": platform.platform(),
                        "app_version": APP_VERSION, "offline": True},
        "benchmarks": {
            "capacity_score": cap, "purged_kfold_split": purged,
            "alpha158_subset_10": factors, "retrieval_lexical_rag": retrieval,
        },
        "note": "固定种子、隔离环境的确定性微基准；仅用于回归观察，不作为产品 SLA 承诺。",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    out = Path(args.out)
    if args.check:
        if not out.is_file():
            print("FAIL: 缺少 round2_microbench.json（先运行 python scripts/microbench.py）")
            return 1
        data = json.loads(out.read_text(encoding="utf-8"))
        ok = data.get("executed") is True and len(data.get("benchmarks") or {}) == 4
        print(json.dumps({"ok": ok, "executed": data.get("executed"),
                          "benchmarks": list((data.get("benchmarks") or {}).keys())}, ensure_ascii=False))
        return 0 if ok else 1
    data = run_all()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "out": str(out), "benchmarks": data["benchmarks"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
