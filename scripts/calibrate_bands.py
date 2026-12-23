"""分带阈值校准（方案 §6.2）：Beta(2.5, 2.5) 参考人群三分位生成 risk_bands.json。

口径：
- 使用 numpy.random.default_rng(42) 生成 n=20000 份参考作答；每份 5 道意愿题各抽一个
  Beta(2.5,2.5) 潜在倾向 u ∈ [0,1]，按等宽五档映射为 1–5 分（floor(u*5)+1），求总分（5–25）。
- 取总分经验分布的精确 1/3 与 2/3 分位数作为保守/平衡/激进切点（target_split 标 [0.33, 0.67]）。
- 同时真实调用现有 `map_score_to_level` 统计旧五档映射占比，做新旧分布对比表。
- 输出不含墙钟时间戳，因此同 seed 同参数重复运行字节完全一致；--check 不写文件只核对一致性。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.quant.capacity import RISK_BANDS_FILE  # noqa: E402
from backend.quant.compliance import map_score_to_level

SEED = 42
N_SAMPLES = 20000
BETA_ALPHA = 2.5
BETA_BETA = 2.5
QUANTILE_PROBS = (1.0 / 3.0, 2.0 / 3.0)
TARGET_SPLIT = [0.33, 0.67]
ITEM_COUNT = 5

METHODOLOGY = (
    "Beta(2.5,2.5) 模拟 5 道纯意愿题潜在倾向并按等宽五档映射为 1–5 分（总分 5–25），"
    "按 20000 份模拟总分的精确 1/3、2/3 经验分位数切分保守/平衡/激进三带"
)


def simulate_scores(n_samples: int = N_SAMPLES, seed: int = SEED) -> np.ndarray:
    """生成参考人群意愿总分；拒绝非正样本数或非法 seed。"""
    if n_samples <= 0:
        raise ValueError("n_samples 必须为正整数")
    rng = np.random.default_rng(seed)
    latent = rng.beta(BETA_ALPHA, BETA_BETA, size=(int(n_samples), ITEM_COUNT))
    items = np.minimum(np.floor(latent * 5.0).astype(np.int64) + 1, 5)
    return items.sum(axis=1)


def _band_of(score: int, t1: float, t2: float) -> str:
    return "保守" if score < t1 else ("平衡" if score < t2 else "激进")


def build_payload(n_samples: int = N_SAMPLES, seed: int = SEED) -> dict:
    scores = simulate_scores(n_samples, seed)
    t1, t2 = (float(x) for x in np.quantile(scores, QUANTILE_PROBS, method="linear"))
    new_counts = {"保守": 0, "平衡": 0, "激进": 0}
    old_counts = {"R1": 0, "R2": 0, "R3": 0, "R4": 0, "R5": 0}
    for raw in scores:
        value = int(raw)
        new_counts[_band_of(value, t1, t2)] += 1
        old_counts[map_score_to_level(value)] += 1
    new_shares = {k: round(v / n_samples, 6) for k, v in new_counts.items()}
    old_shares = {k: round(v / n_samples, 6) for k, v in old_counts.items()}
    comparison = [
        {"bucket": k, "series": "legacy_R1_to_R5", "share": old_shares[k], "count": old_counts[k]}
        for k in ("R1", "R2", "R3", "R4", "R5")
    ] + [
        {"bucket": k, "series": "calibrated_willingness_band", "share": new_shares[k], "count": new_counts[k]}
        for k in ("保守", "平衡", "激进")
    ]
    old_top = max(old_counts, key=lambda k: old_counts[k])
    new_top = max(new_counts, key=lambda k: new_counts[k])
    old_max = old_counts[old_top] / n_samples
    new_max = new_counts[new_top] / n_samples
    return {
        "methodology": METHODOLOGY,
        "source": "方案 §6.2；InvestRight RESULTS.md:10-42 / risk_bands.json 思路",
        "distribution_notice": "Beta 参考人群是分位校准工具，不是真实投资者分布，不得外推为人口统计事实。",
        "n_samples": int(n_samples),
        "seed": int(seed),
        "distribution": {"family": "Beta", "alpha": BETA_ALPHA, "beta": BETA_BETA},
        "item_mapping": "u∈[0,1) → floor(5u)+1 ∈ {1,2,3,4,5}，5 题求和范围 [5,25]",
        "target_split": list(TARGET_SPLIT),
        "quantile_probabilities": list(QUANTILE_PROBS),
        "quantile_method": "numpy.quantile(method='linear')",
        "cutoffs": {"conservative_upper": round(t1, 6), "balanced_upper": round(t2, 6)},
        "band_rules": {
            "保守": "score < cutoffs.conservative_upper",
            "平衡": "cutoffs.conservative_upper <= score < cutoffs.balanced_upper",
            "激进": "score >= cutoffs.balanced_upper",
        },
        "discrete_tie_note": (
            "5 道 1–5 分题的总分为离散整数，在精确分位数恰为整数（如 14.0/16.0）时存在同分点质量，"
            "无法被整数阈值等分成三个精确 33.33%；本文件保留真实分位切点并如实记录离散落带占比。"
        ),
        "achieved_shares": new_shares,
        "legacy_mapping_shares": old_shares,
        "concentration_summary": {
            "old_peak_band": old_top, "old_max_share": round(old_max, 6),
            "new_peak_band": new_top, "new_max_share": round(new_max, 6),
            "peak_share_drop_percentage_points": round((old_max - new_max) * 100, 4),
        },
        "distribution_comparison": comparison,
    }


def serialize(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Beta 参考人群分带校准（可复现）")
    parser.add_argument("--output", default=str(RISK_BANDS_FILE))
    parser.add_argument("--n-samples", type=int, default=N_SAMPLES)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--check", action="store_true", help="不写文件，核对现有 JSON 与重算结果字节一致")
    args = parser.parse_args(argv)
    text = serialize(build_payload(args.n_samples, args.seed))
    target = Path(args.output)
    if args.check:
        if not target.is_file() or target.read_text(encoding="utf-8") != text:
            print(f"[FAIL] 校准文件与 seed={args.seed} 重算结果不一致: {target}")
            return 1
        print(f"[OK] 校准文件可复现（seed={args.seed}, n={args.n_samples}）：{target}")
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    data = json.loads(text)
    print(json.dumps({"output": str(target), "cutoffs": data["cutoffs"],
                      "achieved_shares": data["achieved_shares"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
