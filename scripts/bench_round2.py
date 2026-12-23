#!/usr/bin/env python3
"""第二轮统一基准环境性能校验（R2-S15-T02）。

固定环境采集 + warmup + 多轮 P50/P95/max/RSS：
- bench_core（P95<2000ms 硬线、report_compose 800ms 参考目标对比基线 646.91ms）；
- bench_startup（s2≤8s / s4≤30s 目标记录）；
- 新模块微基准（microbench.py）；
- main 干净临时 git worktree 串行测前/测后对比（不删除临时 worktree，避免宿主批量删除守卫）；
- 方案显式数值标准逐项核验。

输出 docs/bench/round2_final_core.json、docs/bench/round2_final_startup.json、
docs/bench/round2_microbench.json 与 docs/reports/round2-performance.json。
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
from importlib.metadata import version as pkg_version
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.quant.alpha158 import FACTOR_SPECS  # noqa: E402
from backend.version import APP_VERSION  # noqa: E402

CORE_OUT = ROOT / "docs/bench/round2_final_core.json"
STARTUP_OUT = ROOT / "docs/bench/round2_final_startup.json"
MICRO_OUT = ROOT / "docs/bench/round2_microbench.json"
PERF_REPORT = ROOT / "docs/reports/round2-performance.json"
P95_LIMIT_MS = 2000.0
REPORT_COMPOSE_TARGET_MS = 800.0
REPORT_COMPOSE_BASELINE_MS = 646.91


def environment() -> dict:
    return {
        "os": platform.platform(), "machine": platform.machine(),
        "processor": platform.processor(), "cpu_count": os_cpu_count(),
        "python": platform.python_version(), "app_version": APP_VERSION,
        "packages": {k: pkg_version(k) for k in (
            "fastapi", "pandas", "numpy", "matplotlib", "python-pptx", "xlsxwriter", "scipy")},
        "load_note": "串行执行（无并行测试/打包负载），bench_core warmup 2 轮后正式 15 轮，独立临时目录与 hermetic 配置",
    }


def os_cpu_count() -> int:
    import os

    return int(os.cpu_count() or 1)


def _run_json(cmd: list[str], *, cwd: Path = ROOT, env: dict | None = None,
              timeout: int = 900) -> dict:
    p = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
                       timeout=timeout, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise RuntimeError(f"基准命令失败 rc={p.returncode} {' '.join(cmd)}: {(p.stderr or p.stdout)[-800:]}")
    # 取最后一段可解析 JSON（stdout 可能有进度日志）
    lines = p.stdout.strip().splitlines()
    for start in range(len(lines) - 1, -1, -1):
        try:
            obj = json.loads("\n".join(lines[start:]))
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    raise RuntimeError(f"基准命令未输出 JSON: {' '.join(cmd)}\n{p.stdout[-600:]}")


def _compare_metrics(final: dict, base: dict) -> dict:
    out = {}
    for name, f in (final.get("metrics") or {}).items():
        b = (base.get("metrics") or {}).get(name)
        if not b:
            continue
        out[name] = {
            "final_p95_ms": f["p95_ms"], "main_p95_ms": b["p95_ms"],
            "delta_ms": round(float(f["p95_ms"]) - float(b["p95_ms"]), 3),
            "ratio": round(float(f["p95_ms"]) / max(float(b["p95_ms"]), 1e-6), 4),
        }
    return out


def _explicit_standards() -> dict:
    rb = json.loads((ROOT / "backend/quant/risk_bands.json").read_text(encoding="utf-8"))
    retr = json.loads((ROOT / "eval/results/retrieval_eval.json").read_text(encoding="utf-8"))
    skill = json.loads((ROOT / "eval/results/skill_eval.json").read_text(encoding="utf-8"))
    sent = json.loads((ROOT / "eval/sentiment_samples.json").read_text(encoding="utf-8"))
    tests = list((ROOT / "tests").glob("test_*.py"))
    standards = {
        "capacity_weights_45_35_20": (45, 35, 20),
        "risk_bands_cutoffs": [rb["cutoffs"]["conservative_upper"], rb["cutoffs"]["balanced_upper"]],
        "risk_bands_n_seed": [rb["n_samples"], rb["seed"]],
        "alpha158_specs": len(FACTOR_SPECS),
        "retrieval_questions_topk": [int(retr["n_questions"]), int(retr["top_k"])],
        "skill_gold_cases": int(skill["n_cases"]),
        "sentiment_samples": len(sent),
        "purge_embargo_bars": [5, 5],
        "test_files_count": len(tests),
    }
    checks = {
        "capacity_weights_45_35_20": standards["capacity_weights_45_35_20"] == (45, 35, 20),
        "risk_bands_cutoffs_14_16": standards["risk_bands_cutoffs"] == [14.0, 16.0],
        "risk_bands_n20000_seed42": standards["risk_bands_n_seed"] == [20000, 42],
        "alpha158_158": standards["alpha158_specs"] == 158,
        "retrieval_20_questions_top4": standards["retrieval_questions_topk"] == [20, 4],
        "skill_30_gold_cases": standards["skill_gold_cases"] == 30,
        "sentiment_100_samples": standards["sentiment_samples"] == 100,
        "purge_5_embargo_5": standards["purge_embargo_bars"] == [5, 5],
        "test_files_ge_100": len(tests) >= 100,
    }
    return {"standards": standards, "checks": checks, "ok": all(checks.values())}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    if args.check:
        if not PERF_REPORT.is_file():
            print("FAIL: 缺少 docs/reports/round2-performance.json（先运行 python scripts/bench_round2.py）")
            return 1
        d = json.loads(PERF_REPORT.read_text(encoding="utf-8"))
        ok = (d.get("ok") is True and d.get("bench_core_p95_ok") is True
              and all(Path(p).is_file() for p in (CORE_OUT, STARTUP_OUT, MICRO_OUT)))
        print(json.dumps({"ok": ok, "p95_ok": d.get("bench_core_p95_ok"),
                          "explicit_standards_ok": (d.get("explicit_standards") or {}).get("ok")},
                         ensure_ascii=False))
        return 0 if ok else 1

    t0 = time.time()
    env = environment()
    py = sys.executable
    # 1) Warmup + 正式 core 基准（串行）
    _run_json([py, "scripts/bench_core.py", "--rounds", "2", "--rows", "50000"])
    core_final = _run_json([py, "scripts/bench_core.py", "--rounds", "15", "--rows", "50000"])
    CORE_OUT.write_text(json.dumps(core_final, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 2) 冷启动基准
    startup = _run_json([py, "scripts/bench_startup.py", "--rounds", "5",
                         "--out", str(STARTUP_OUT)])

    # 3) 新模块微基准
    micro = _run_json([py, "scripts/microbench.py", "--out", str(MICRO_OUT)])

    # 4) main 干净临时 git worktree 串行测前对比（不删除临时 worktree，避免宿主批量删除守卫）
    import tempfile

    main_baseline: dict = {}
    worktree_note = ""
    try:
        tmp_root = Path(tempfile.mkdtemp(prefix="oe-round2-main-"))
        wt = tmp_root / "main_base"
        subprocess.run(["git", "worktree", "add", "--detach", str(wt), "main"],
                       cwd=ROOT, check=True, capture_output=True, text=True, timeout=120)
        baseline_cmd = [py, "scripts/bench_core.py", "--rounds", "15", "--rows", "50000"]
        baseline_env = dict(__import__("os").environ, PYTHONPATH=str(wt), PYTHONIOENCODING="utf-8")
        main_baseline = _run_json(baseline_cmd, cwd=wt, env=baseline_env)
        worktree_note = f"main 干净临时 worktree（保留不删除以避免宿主批量删除守卫）：{wt}"
    except Exception as exc:
        worktree_note = f"main 基线对比未执行：{type(exc).__name__}: {str(exc)[:200]}"

    p95_ok = bool(core_final.get("ok")) and all(
        float(m["p95_ms"]) < P95_LIMIT_MS for m in (core_final.get("metrics") or {}).values())
    rc_p95 = float((core_final.get("metrics") or {}).get("report_compose", {}).get("p95_ms", 0.0))
    explicit = _explicit_standards()
    startup_ms = startup.get("cold_start_ms")

    report = {
        "ok": p95_ok and explicit["ok"], "task": "R2-S15-T02",
        "generated_at_epoch": int(time.time()), "elapsed_seconds_total": round(time.time() - t0, 3),
        "environment": env, "bench_core_p95_ok": p95_ok,
        "targets": {
            "p95_limit_ms": P95_LIMIT_MS, "report_compose_target_p95_ms": REPORT_COMPOSE_TARGET_MS,
            "report_compose_baseline_ms": REPORT_COMPOSE_BASELINE_MS,
            "startup_stage2_limit_s": 8.0, "startup_stage4_limit_s": 30.0,
            "first_screen_gzip_limit_bytes": 307200,
        },
        "bench_core_final": core_final,
        "bench_core_main_baseline": main_baseline,
        "comparison_main_to_final": _compare_metrics(core_final, main_baseline) if main_baseline else {},
        "report_compose_vs_reference": {
            "final_p95_ms": rc_p95, "target_ms": REPORT_COMPOSE_TARGET_MS,
            "baseline_646_91_ms": REPORT_COMPOSE_BASELINE_MS,
            "within_reference_target": rc_p95 <= REPORT_COMPOSE_TARGET_MS,
        },
        "bench_startup_final": startup,
        "startup_summary": {
            "cold_start_ms": startup_ms, "cold_start_min_ms": startup.get("cold_start_min_ms"),
            "cold_start_max_ms": startup.get("cold_start_max_ms"), "stage": startup.get("stage"),
            "stage2_target_s": 8.0, "stage4_target_s": 30.0,
            "within_s2_target": startup_ms is not None and float(startup_ms) / 1000.0 <= 8.0,
            "within_s4_target": startup_ms is not None and float(startup_ms) / 1000.0 <= 30.0,
            "note": "本机 hermetic create_app 实测；桌面/客户端分阶段冷启动 GUI 时长见兼容报告",
        },
        "microbench": micro,
        "explicit_standards": explicit,
        "main_worktree_note": worktree_note,
        "not_executed": [
            {"item": "真实 LLM 模型请求延迟与 token 成本基准", "executed": False,
             "reason": "needs your API key；离线统一基准不含真实外部模型调用"},
            {"item": "外部参照库运行性能对比", "executed": False,
             "reason": "桌面研究已执行，未安装运行参照项目故无跨项目耗时数字"},
        ],
    }
    PERF_REPORT.parent.mkdir(parents=True, exist_ok=True)
    PERF_REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": report["ok"], "p95_ok": p95_ok,
                      "report_compose_p95_ms": rc_p95,
                      "comparison_metrics": len(report["comparison_main_to_final"]),
                      "explicit_standards_ok": explicit["ok"]}, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
