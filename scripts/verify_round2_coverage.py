"""第二轮覆盖率棘轮门禁：当前 coverage JSON 总覆盖率不得低于 S0 全绿基线。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "docs" / "optimization" / "round2_coverage_baseline.json"


def check_coverage(coverage_json: Path, baseline_path: Path = BASELINE) -> dict:
    coverage = json.loads(Path(coverage_json).read_text(encoding="utf-8"))
    baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    actual = float(coverage["totals"]["percent_covered"])
    minimum = float(baseline["percent_covered"])
    return {
        "ok": actual + 1e-9 >= minimum,
        "actual_percent": round(actual, 6),
        "baseline_percent": round(minimum, 6),
        "num_statements": int(coverage["totals"]["num_statements"]),
        "missing_lines": int(coverage["totals"]["missing_lines"]),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="第二轮总覆盖率不低于 S0 基线")
    parser.add_argument("coverage_json", help="coverage json 输出文件路径")
    parser.add_argument("--baseline", default=str(BASELINE))
    args = parser.parse_args(argv)
    result = check_coverage(Path(args.coverage_json), Path(args.baseline))
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
