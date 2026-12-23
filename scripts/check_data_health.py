#!/usr/bin/env python
"""数据健康检查 CLI（第二轮方案 §11）。

用法：
    python scripts/check_data_health.py --input bars.csv
    python scripts/check_data_health.py --synthetic-bad        # 已知坏数据：总体红、退出码非 0
    python scripts/check_data_health.py --synthetic-clean      # 干净数据：绿、退出码 0

输入后缀仅允许 .csv / .parquet / .json；含 symbol 列时按标的分组检查。
退出码：0 = 绿或黄（--strict 时黄也非零）；2 = 总体红或输入非法。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.quant.data_health import (  # noqa: E402
    check_data_health,
    synthetic_bad_data,
)

ALLOWED_SUFFIXES = {".csv", ".parquet", ".json"}


def load_input_file(path: Path):
    p = Path(path)
    if p.suffix.lower() not in ALLOWED_SUFFIXES:
        raise ValueError(f"不支持的输入后缀 {p.suffix!r}（仅支持 .csv/.parquet/.json）")
    if not p.is_file():
        raise ValueError(f"输入文件不存在: {p}")
    if p.suffix.lower() == ".csv":
        return pd.read_csv(p)
    if p.suffix.lower() == ".parquet":
        return pd.read_parquet(p)

    data = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(data, dict) and all(isinstance(v, list) for v in data.values()):
        return pd.DataFrame(data)
    return pd.DataFrame(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="数据健康红黄绿检查")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--input", help="输入行情文件（.csv/.parquet/.json）")
    src.add_argument("--synthetic-clean", action="store_true", help="内置干净合成数据")
    src.add_argument("--synthetic-bad", action="store_true", help="内置已知坏数据")
    parser.add_argument("--max-missing-ratio", type=float, default=None, help="缺失比例红线阈值")
    parser.add_argument("--price-jump-threshold", type=float, default=None, help="价格跳变黄线阈值")
    parser.add_argument("--volume-jump-factor", type=float, default=None, help="量能跳变黄线倍数")
    parser.add_argument("--suspension-min-days", type=int, default=None, help="停牌疑似最少连续天数")
    parser.add_argument("--strict", action="store_true", help="黄灯也返回非零退出码")
    parser.add_argument("--json-out", default=None, help="可选：把完整 JSON 报告写入文件")
    args = parser.parse_args(argv)

    overrides: dict = {}
    if args.max_missing_ratio is not None:
        overrides["missing_red_ratio"] = args.max_missing_ratio
        overrides["missing_warn_ratio"] = 0.0
    if args.price_jump_threshold is not None:
        overrides["price_jump_warn"] = args.price_jump_threshold
    if args.volume_jump_factor is not None:
        overrides["volume_jump_warn"] = args.volume_jump_factor
    if args.suspension_min_days is not None:
        overrides["suspension_min_days"] = args.suspension_min_days

    try:
        if args.synthetic_clean:
            from backend.quant.fixtures import synthetic_ohlcv

            data = synthetic_ohlcv(days=250, seed=42)
        elif args.synthetic_bad:
            data = synthetic_bad_data()
        else:
            data = load_input_file(Path(args.input))
        report = check_data_health(data, overrides or None)
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e), "type": type(e).__name__}, ensure_ascii=False),
              file=sys.stderr)
        return 2

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                       encoding="utf-8")
    brief = {
        "status": report["status"], "label": report["label"], "ok": report["ok"],
        "summary": report["summary"],
        "issues": report["issues"][:20],
    }
    print(json.dumps(brief, ensure_ascii=False, indent=2))
    if report["status"] == "red":
        return 2
    if args.strict and report["status"] == "yellow":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
