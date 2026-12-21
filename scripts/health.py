"""健康度冒烟（深度优化方案 §7.2）：与设置页同一张声明式检查表，本地与 CI 共用。

用法（仓库根目录）：
    python scripts/health.py                       # 打印绿/红清单，全绿返回 0
    python scripts/health.py --json                # 输出 JSON
    python scripts/health.py --hermetic            # 临时数据目录（CI 冒烟，不碰本机数据）
    python scripts/health.py --expect-red key.primary   # 声明环境性预期失败（无密钥的 CI）

退出码：0 = 通过（含「预期内失败」），1 = 存在非预期失败。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.ops.health import HealthState, run_checks, summarize  # noqa: E402


def build_state(hermetic: bool, tmp_dir: str = ""):
    """构造检查表输入：默认读本机配置；--hermetic 用临时数据目录（CI 零副作用）。"""
    if hermetic:
        import tempfile

        from scripts.verify_capability_matrix import hermetic_settings

        target = tmp_dir or tempfile.mkdtemp(prefix="finagent-health-")
        settings = hermetic_settings(target)
    else:
        from backend.config import load_settings

        settings = load_settings()
    from backend.app import AppContext

    return HealthState.from_context(AppContext(settings))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="健康度检查表冒烟（§7.2）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--hermetic", action="store_true", help="临时数据目录（CI 冒烟）")
    parser.add_argument("--expect-red", default="",
                        help="逗号分隔的预期失败检查 id（如无密钥环境的 key.primary）")
    args = parser.parse_args(argv)

    expected = {item.strip() for item in args.expect_red.split(",") if item.strip()}
    rows = run_checks(build_state(args.hermetic))
    summary = summarize(rows)
    unexpected = [row for row in rows if not row["ok"] and row["id"] not in expected]

    if args.json:
        print(json.dumps({**summary, "expected_red": sorted(expected),
                          "unexpected": [row["id"] for row in unexpected]},
                         ensure_ascii=False, indent=2))
    else:
        for row in rows:
            mark = "✓" if row["ok"] else ("✗" if row["id"] not in expected else "–")
            print(f"  {mark} {row['id']:16s} {row['label']}: {row['detail']}")
            if not row["ok"]:
                print(f"      怎么修：{row['fix']}")
        print(f"结论: {'通过' if not unexpected else '存在非预期失败'}"
              f"（绿 {summary['passed']} / 红 {summary['failed']} / 共 {summary['total']}）")
    return 0 if not unexpected else 1


if __name__ == "__main__":
    raise SystemExit(main())
