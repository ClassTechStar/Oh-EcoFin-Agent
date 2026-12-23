#!/usr/bin/env python
"""qrun 一键量化工作流 CLI（第二轮方案 §11）。

用法：
    python scripts/qrun.py --config workflow.yaml --output <临时目录>
    python scripts/qrun.py --config workflow.yaml --output <目录> --max-folds 2   # 低端场景降折

退出码：0 = 成功；2 = 配置/安全/参数错误（非零且不产生半成品冒充成功）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.quant.workflow import run_qrun  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="qrun dataset → train → trade → test 工作流")
    parser.add_argument("--config", default=str(REPO_ROOT / "workflow.yaml"), help="workflow YAML 路径")
    parser.add_argument("--output", required=True, help="输出目录（train/trade/test 子目录）")
    parser.add_argument("--force", action="store_true", help="允许写入非 qrun 创建的非空目录（仍只覆盖固定产物）")
    parser.add_argument("--data-root", default=None, help="dataset.path 相对数据根目录（防路径越界）")
    parser.add_argument("--max-folds", type=int, default=None, help="覆盖 train 阶段交叉验证最大折数")
    args = parser.parse_args(argv)

    try:
        res = run_qrun(args.config, args.output, force=bool(args.force),
                       data_root=Path(args.data_root) if args.data_root else None,
                       max_folds=args.max_folds)
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)[:500], "type": type(e).__name__},
                         ensure_ascii=False), file=sys.stderr)
        return 2

    brief = {
        "ok": True, "output": str(Path(args.output).resolve()),
        "strategy": res["strategy"], "best_params": res["best_params"],
        "dsr": res["dsr"], "psr": res["psr"], "n_trials": res["n_trials"],
        "embargo_bars": res["embargo_bars"], "oos_sharpe_ci": res["oos_sharpe_ci"],
        "folds_executed": res["folds_executed"], "tickers_merged_count": res["tickers_merged_count"],
        "excess_return": res["excess_return"], "annualized_return": res["annualized_return"],
        "performance": res["performance"], "dirs": res["dirs"],
    }
    print(json.dumps(brief, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
