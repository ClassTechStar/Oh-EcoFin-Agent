#!/usr/bin/env python3
"""运行情绪小基准：固定词典基线 vs 双规则复核金样（词典 executed=true，模型 executed=false）。

纯离线、零网络、零密钥可复现；不含易变墙钟时间字段，相同输入重跑产出字节级一致 JSON。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.analysis.sentiment import (  # noqa: E402
    LABEL_RULE_VERSION,
    LABELS,
    LEXICON_VERSION,
    score_sentiment,
    score_sentiment_model,
)

DEFAULT_SAMPLES = ROOT / "eval" / "sentiment_samples.json"
DEFAULT_META = ROOT / "eval" / "sentiment_samples.metadata.json"
DEFAULT_OUT = ROOT / "eval" / "results" / "sentiment_benchmark.json"


def _round4(x: float) -> float:
    return round(float(x), 4)


def _prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
    return _round4(prec), _round4(rec), _round4(f1)


def compute_confusion(golds: list[str], preds: list[str]) -> dict[str, Any]:
    idx = {k: i for i, k in enumerate(LABELS)}
    mat = [[0 for _ in LABELS] for _ in LABELS]
    for g, p in zip(golds, preds, strict=True):
        if g not in idx or p not in idx:
            raise ValueError(f"非法情绪标签: gold={g!r} pred={p!r}")
        mat[idx[g]][idx[p]] += 1
    per_class: dict[str, dict[str, Any]] = {}
    f1s = []
    for i, name in enumerate(LABELS):
        tp = mat[i][i]
        fn = sum(mat[i][j] for j in range(len(LABELS)) if j != i)
        fp = sum(mat[j][i] for j in range(len(LABELS)) if j != i)
        prec, rec, f1 = _prf(tp, fp, fn)
        per_class[name] = {"precision": prec, "recall": rec, "f1": f1,
                           "support": tp + fn, "predicted": tp + fp}
        f1s.append(f1)
    n = max(1, len(golds))
    correct = sum(mat[i][i] for i in range(len(LABELS)))
    accuracy = correct / n
    expected = sum(
        (sum(mat[i]) / n) * (sum(mat[j][i] for j in range(len(LABELS))) / n)
        for i in range(len(LABELS)))
    kappa = (accuracy - expected) / (1.0 - expected) if expected < 1.0 else 1.0
    return {
        "labels": list(LABELS),
        "confusion_matrix_rows_are_gold": mat,
        "accuracy": _round4(accuracy),
        "agreement": _round4(accuracy),
        "cohen_kappa": _round4(kappa),
        "macro_f1": _round4(sum(f1s) / len(LABELS)),
        "per_class": per_class,
    }


def run_benchmark(samples_path: Path | str = DEFAULT_SAMPLES,
                  meta_path: Path | str = DEFAULT_META) -> dict[str, Any]:
    samples_file = Path(samples_path)
    items = json.loads(samples_file.read_text(encoding="utf-8"))
    if not isinstance(items, list) or not items:
        raise ValueError(f"情绪样本为空或格式错误: {samples_file}")
    meta_file = Path(meta_path)
    meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.is_file() else {}

    golds = [str(it["label"]) for it in items]
    preds = [score_sentiment(str(it["text"]))["label"] for it in items]
    metrics = compute_confusion(golds, preds)
    model_probe = score_sentiment_model(items[0]["text"] if items else "")

    return {
        "schema_version": "1.0",
        "task": "chinese_financial_news_sentiment_small_benchmark",
        "n_samples": len(items),
        "samples_canonical_sha256": meta.get("samples_canonical_sha256", ""),
        "sample_fetched_at": meta.get("fetched_at", ""),
        "labeling_protocol": {
            "rule_version": LABEL_RULE_VERSION,
            "method": "双独立规则审阅器等价复核（分歧/歧义显式 neutral），非外部真人众包、非被测基线自标",
        },
        "boundary_disclosure": (
            "教学小基准边界：金样即评测集；固定词典基线不根据这 100 条标签调参。"
            "指标仅用于课堂观察词典与标签规则差异，不代表通用金融 NLP 模型排行榜结论。"),
        "lexicon_baseline": {
            "executed": True,
            "execution_status_label": "已实现已执行",
            "reason": "本地固定词典+否定/程度规则在 100 条去标识金样上真实运行完成，零网络零密钥。",
            "method": "transparent_financial_lexicon_with_negation_and_intensifier",
            "lexicon_version": LEXICON_VERSION,
            **metrics,
        },
        "model_scorer": {
            "executed": bool(model_probe["executed"]),
            "execution_status_label": "已实现已执行" if model_probe["executed"] else "已实现未执行",
            "reason": model_probe["reason"],
            "method": "llm_model_sentiment_scorer_reserved",
            "agreement": None,
            "accuracy": None,
            "confusion_matrix": None,
        },
        "summary_table": [
            {"method": "金融情感词典基线 (fin_lex_v1.0.0)", "executed": True,
             "status_label": "已实现已执行", "agreement": metrics["agreement"],
             "macro_f1": metrics["macro_f1"], "reason": "本地规则已真实执行"},
            {"method": "LLM 模型情绪打分（预留接口）", "executed": False,
             "status_label": "已实现未执行", "agreement": None,
             "macro_f1": None, "reason": model_probe["reason"]},
        ],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--samples", default=str(DEFAULT_SAMPLES))
    ap.add_argument("--metadata", default=str(DEFAULT_META))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--offline", action="store_true", help="纯离线模式（本脚本始终离线，不发起网络请求）")
    ap.add_argument("--check", action="store_true", help="只校验现有结果文件与重算结果一致，不写文件")
    args = ap.parse_args()

    result = run_benchmark(args.samples, args.metadata)
    out_path = Path(args.out)
    if args.check:
        if not out_path.is_file():
            print(f"FAIL: 缺少 {out_path}", file=sys.stderr)
            return 1
        existing = json.loads(out_path.read_text(encoding="utf-8"))
        ok = existing == result
        print(json.dumps({"ok": ok, "agreement": result["lexicon_baseline"]["agreement"],
                          "lexicon_executed": True, "model_executed": False}, ensure_ascii=False))
        return 0 if ok else 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": True, "n_samples": result["n_samples"],
        "lexicon_executed": True, "lexicon_agreement": result["lexicon_baseline"]["agreement"],
        "lexicon_macro_f1": result["lexicon_baseline"]["macro_f1"],
        "model_executed": False, "out": str(out_path),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
