"""复杂度预算棘轮（深度优化 §10.2）：复杂度 ≤20 / 嵌套 ≤4 / 跨度 ≤120。

存量超预算函数记录在 docs/optimization/complexity_baseline.json，只允许缩小：
- 出现基线之外的新增超预算函数 → 失败；
- 已登记函数的任一度量超过基线记录 → 失败；
- 拆分后函数回到预算内或数值下降 → 通过，可用 ``--update`` 收缩基线。

用法（仓库根目录）：
    python scripts/verify_complexity_budget.py              # CI 门禁
    python scripts/verify_complexity_budget.py --update     # 验证通过后收缩基线
    python scripts/verify_complexity_budget.py --init       # 首次写入基线（已存在则拒绝）
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.code_metrics import DEFAULT_PATHS, key_of, measure_paths  # noqa: E402

BASELINE_PATH = ROOT / "docs" / "optimization" / "complexity_baseline.json"
LIMITS = {"complexity": 20, "nesting": 4, "span": 120}
FIELDS = ("complexity", "nesting", "span")
LABELS = {"complexity": "复杂度", "nesting": "嵌套", "span": "跨度"}


def over_budget(metric: dict) -> bool:
    return any(int(metric[field]) > LIMITS[field] for field in FIELDS)


def build_baseline(metrics: list[dict]) -> dict[str, dict]:
    """把当前所有超预算函数收进基线（首次建立用）。"""
    entries = {
        key_of(metric): {field: int(metric[field]) for field in FIELDS}
        for metric in metrics if over_budget(metric)
    }
    return dict(sorted(entries.items()))


def load_baseline(path: Path = BASELINE_PATH) -> dict[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    functions = data.get("functions", data) if isinstance(data, dict) else {}
    return {
        str(key): {field: int(value[field]) for field in FIELDS}
        for key, value in functions.items()
    }


def write_baseline(baseline: dict[str, dict], path: Path = BASELINE_PATH) -> None:
    payload = {"limits": LIMITS, "functions": dict(sorted(baseline.items()))}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def check_metrics(metrics: list[dict], baseline: dict[str, dict]) -> list[str]:
    """返回失败说明（空列表 = 通过）：新增超预算函数或基线数值上升均失败。"""
    failures: list[str] = []
    for metric in metrics:
        if not over_budget(metric):
            continue
        key = key_of(metric)
        entry = baseline.get(key)
        if entry is None:
            failures.append(
                f"新增超预算函数：{key}（复杂度 {metric['complexity']} / "
                f"嵌套 {metric['nesting']} / 跨度 {metric['span']}）")
            continue
        for field in FIELDS:
            if int(metric[field]) > entry[field]:
                failures.append(
                    f"基线数值上升：{key} 的{LABELS[field]} "
                    f"{entry[field]} → {metric[field]}")
    return failures


def update_baseline(metrics: list[dict], baseline: dict[str, dict]) -> dict[str, dict]:
    """收缩基线：仅保留仍超预算的函数并写入当前值；存在违规时拒绝更新。"""
    failures = check_metrics(metrics, baseline)
    if failures:
        raise ValueError("存在新增超预算函数或基线上升，拒绝更新基线：\n"
                         + "\n".join(failures))
    updated: dict[str, dict] = {}
    by_key = {key_of(item): item for item in metrics}
    for key in baseline:
        metric = by_key.get(key)
        if metric is None or not over_budget(metric):
            continue  # 已拆分/回到预算内 → 从基线移除（缩小）
        updated[key] = {field: int(metric[field]) for field in FIELDS}
    return dict(sorted(updated.items()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="复杂度预算棘轮（§10.2）")
    parser.add_argument("paths", nargs="*", default=list(DEFAULT_PATHS))
    parser.add_argument("--baseline", default=str(BASELINE_PATH))
    parser.add_argument("--init", action="store_true", help="首次写入基线（已存在则拒绝）")
    parser.add_argument("--update", action="store_true", help="验证通过后收缩基线")
    args = parser.parse_args(argv)
    baseline_path = Path(args.baseline)
    if not baseline_path.is_absolute():
        baseline_path = ROOT / baseline_path
    metrics = measure_paths(args.paths or list(DEFAULT_PATHS))

    if args.init:
        if baseline_path.exists():
            print(f"[FAIL] 基线已存在，拒绝覆盖：{baseline_path}（只能通过 --update 缩小）")
            return 1
        baseline = build_baseline(metrics)
        write_baseline(baseline, baseline_path)
        print(f"已写入复杂度基线：{len(baseline)} 个存量超预算函数 → {baseline_path}")
        return 0

    if not baseline_path.exists():
        print(f"[FAIL] 缺少复杂度基线文件：{baseline_path}（首次请运行 --init）")
        return 1
    baseline = load_baseline(baseline_path)
    failures = check_metrics(metrics, baseline)
    if failures:
        print(f"[FAIL] 复杂度预算检查未通过（{len(failures)} 项）：")
        for failure in failures:
            print(f"       - {failure}")
        print("结论: 未通过（拆分函数或收缩基线后重试）")
        return 1
    if args.update:
        updated = update_baseline(metrics, baseline)
        write_baseline(updated, baseline_path)
        print(f"已收缩基线：{len(baseline)} → {len(updated)} 个函数 → {baseline_path}")
    print(f"结论: 通过（预算 复杂度≤{LIMITS['complexity']} / 嵌套≤{LIMITS['nesting']} / "
          f"跨度≤{LIMITS['span']}；存量超预算函数 {len(baseline)} 个，只缩不涨）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
