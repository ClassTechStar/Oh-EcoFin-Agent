"""离线运行公开时序金样（方案 §7）：真实沪深300 十年日线的 PSR/DSR/CI。

本脚本**绝不联网**——只读取仓内固化的 `tests/fixtures/public_index_10y.csv` 并先核对 SHA256；
`--check` 用同样输入重跑并比对确定性结果字段，证明公开金样可复现。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
import sys  # noqa: E402

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.quant.cpcv import cpcv_paths  # noqa: E402
from backend.quant.walkforward import walk_forward  # noqa: E402
from scripts.fetch_public_timeseries import (  # noqa: E402
    DEFAULT_CSV,
    DEFAULT_META,
    sha256_bytes,
)

DEFAULT_OUT = ROOT / "eval" / "results" / "public_ts_golden.json"


def load_public_series(csv_path: Path = DEFAULT_CSV, meta_path: Path = DEFAULT_META) -> tuple[pd.DataFrame, dict]:
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    raw = csv_path.read_bytes()
    actual_sha = sha256_bytes(raw)
    if actual_sha != meta["sha256"]:
        raise ValueError(f"公开金样 CSV SHA256 不匹配: {actual_sha} != {meta['sha256']}")
    df = pd.read_csv(csv_path)
    return df, meta


def run_golden(csv_path: Path = DEFAULT_CSV, meta_path: Path = DEFAULT_META) -> dict:
    """执行公开时序金样（纯离线、确定性 bootstrap seed=42）。"""
    df, meta = load_public_series(csv_path, meta_path)
    wf = walk_forward(df, symbol=meta["symbol"], max_folds=4)
    if not wf.get("ok"):
        raise RuntimeError(f"公开时序 walk-forward 未能切折: {wf.get('reason')}")
    daily_close = df["close"].astype(float)
    index_returns = daily_close.pct_change().dropna().to_numpy()
    cpcv = cpcv_paths(index_returns, n_groups=6, n_test_groups=2)
    results_table = [
        {"metric": "样本外 PSR（日收益周期域）", "executed": True, "value": wf["psr"]},
        {"metric": "样本外 DSR（去泡沫概率）", "executed": True, "value": wf["dsr"]},
        {"metric": "DSR 真实 n_trials（参数网格配置数）", "executed": True, "value": wf["n_trials"]},
        {"metric": "OOS Sharpe bootstrap 95% CI 下界", "executed": True, "value": wf["oos_sharpe_ci"][0]},
        {"metric": "OOS Sharpe bootstrap 95% CI 上界", "executed": True, "value": wf["oos_sharpe_ci"][1]},
        {"metric": "IS→OOS 平均衰减率", "executed": True, "value": wf["avg_decay"]},
    ]
    return {
        "executed": True,
        "reason": ("对仓内固化的公开沪深300指数 10 年真实日线（SHA256 已核验）离线执行双均线参数网格 "
                   "walk-forward、PSR/DSR 与 bootstrap 95% CI；非合成数据、未调用任何 LLM"),
        "symbol": meta["symbol"], "name": meta.get("name", "沪深300"), "strategy": "dual_ma",
        "data_source": {
            "source_provider": meta["source_provider"], "rows": meta["rows"],
            "first_date": meta["first_date"], "last_date": meta["last_date"],
            "sha256": meta["sha256"],
        },
        "max_folds": 4, "n_folds": wf["n_folds"],
        "purge_bars": wf["purge_bars"], "embargo_bars": wf["embargo_bars"],
        "n_trials": wf["n_trials"], "n_trials_scope": wf["n_trials_scope"],
        "psr": wf["psr"], "dsr": wf["dsr"], "oos_sharpe_ci": wf["oos_sharpe_ci"],
        "avg_decay": wf["avg_decay"], "sharpe_significance": wf["sharpe_significance"],
        "folds": wf["folds"],
        "cpcv_benchmark_distribution": {
            "mode": cpcv["mode"], "n_groups": cpcv["n_groups"],
            "n_test_groups": cpcv["n_test_groups"], "n_paths": cpcv["n_paths"],
            "sharpe_distribution": cpcv["sharpe_distribution"],
            "p05_sharpe": cpcv["p05_sharpe"],
            "scope_note": "对沪深300指数自身日收益的 CPCV 无模型重采样分布（identity_baseline_no_model），"
                          "不是择时策略绩效，仅展示组合式路径离散度。",
        },
        "results_table": results_table,
    }


_DETERMINISTIC_KEYS = (
    "executed", "symbol", "strategy", "max_folds", "n_folds", "purge_bars", "embargo_bars",
    "n_trials", "psr", "dsr", "oos_sharpe_ci", "avg_decay", "folds",
    "cpcv_benchmark_distribution", "results_table",
)


def deterministic_view(payload: dict) -> dict:
    """提取确定性字段并做 JSON 规范化（消除内存 tuple 与 JSON 读回 list 的类型差）。"""
    raw = {k: payload[k] for k in _DETERMINISTIC_KEYS}
    return json.loads(json.dumps(raw, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="离线公开时序金样运行器（从不联网）")
    parser.add_argument("--output", default=str(DEFAULT_OUT))
    parser.add_argument("--check", action="store_true", help="重跑离线计算并与已有 JSON 比对确定性字段")
    args = parser.parse_args(argv)
    out = Path(args.output)
    result = run_golden()
    if args.check:
        if not out.is_file():
            print(f"[FAIL] 缺少公开金样结果: {out}")
            return 1
        existing = json.loads(out.read_text(encoding="utf-8"))
        ok = deterministic_view(existing) == deterministic_view(result)
        print("[OK] 公开时序金样重跑数值完全一致" if ok else "[FAIL] 公开时序金样重跑数值不一致")
        return 0 if ok else 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"executed": result["executed"], "n_folds": result["n_folds"],
                      "psr": result["psr"], "dsr": result["dsr"],
                      "oos_sharpe_ci": result["oos_sharpe_ci"], "n_trials": result["n_trials"],
                      "rows": result["data_source"]["rows"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
