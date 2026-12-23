#!/usr/bin/env python3
"""生成 eval/results/package/ 研究成果包：InvestRight 式执行状态表 + raw 原始 JSON + charts PNG。

所有「已实现已执行」数字均从真实原始文件读取，且 RESULTS.md 每行绑定原始文件与 SHA256；
「已实现未执行」行给出 API key / 外部条件原因。`--check` 校验哈希与行绑定，不修改文件。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "eval" / "results" / "package"
RAW = PKG / "raw"
CHARTS = PKG / "charts"

RAW_SOURCES: dict[str, str] = {
    "sentiment_benchmark.json": "eval/results/sentiment_benchmark.json",
    "retrieval_eval.json": "eval/results/retrieval_eval.json",
    "skill_eval.json": "eval/results/skill_eval.json",
    "qrun_perf_50k.json": "eval/results/qrun_perf_50k.json",
    "public_ts_golden.json": "eval/results/public_ts_golden.json",
    "ablation_meta.json": "eval/results/meta.json",
    "capacity_calibration.json": "eval/results/s1_capacity_calibration.json",
    "risk_bands.json": "backend/quant/risk_bands.json",
    "microbench.json": "docs/bench/round2_microbench.json",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _s8_summary() -> dict[str, Any]:
    src = ROOT / "docs/reports/round2-s8-tests.json"
    if not src.is_file():
        return {"status": "missing", "total_cases": 0, "counts": {}, "coverage": {}, "bundle": {}}
    d = _load_json(src)
    return {k: d.get(k) for k in ("status", "total_cases", "counts", "coverage",
                                  "frontend_bundle", "git_head_at_test", "generated_at_epoch")} | {
        "bundle": d.get("frontend_bundle")}


def _choice(raw: dict[str, Any], path: str, default: Any = "—") -> Any:
    cur: Any = raw
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return default
    return cur


def executed_rows(raw: dict[str, dict], manifest_raw: dict[str, dict]) -> list[list[str]]:
    """(指标, 实测值, 原始文件, SHA256) 四列：每个数字直接取自对应 raw 文件。"""
    specs = [
        ("意愿带保守/平衡/激进切点", "risk_bands.json", "cutoffs.conservative_upper",
         lambda d: f"{d['cutoffs']['conservative_upper']} / {d['cutoffs']['balanced_upper']}"),
        ("Beta(2.5,2.5) 峰值占比下降", "risk_bands.json", "concentration_summary.peak_share_drop_percentage_points",
         lambda d: f"{d['concentration_summary']['peak_share_drop_percentage_points']} 个百分点"),
        ("情绪词典基线一致率", "sentiment_benchmark.json", "lexicon_baseline.agreement",
         lambda d: f"{d['lexicon_baseline']['agreement']}（executed=true）"),
        ("情绪词典基线 macro-F1", "sentiment_benchmark.json", "lexicon_baseline.macro_f1",
         lambda d: str(d["lexicon_baseline"]["macro_f1"])),
        ("检索 lexical_rag 命中率 / 平均 token", "retrieval_eval.json", "modes.lexical_rag.retrieval_hit_rate",
         lambda d: f"{d['modes']['lexical_rag']['retrieval_hit_rate']} / "
                   f"{d['modes']['lexical_rag']['avg_context_tokens']} token"),
        ("技能金样 v1 / v2 准确率", "skill_eval.json", "baseline.accuracy",
         lambda d: f"v1={d['baseline']['accuracy']} / v2={d['candidate']['accuracy']}（各 30 题）"),
        ("qrun 5 万行 CSV 耗时", "qrun_perf_50k.json", "elapsed_ms",
         lambda d: f"{d['elapsed_ms']} ms"),
        ("公开时序金样 n_folds / purge / embargo", "public_ts_golden.json", "n_folds",
         lambda d: f"{d['n_folds']} / {d['purge_bars']} / {d['embargo_bars']}"),
        ("离线消融 mock 总运行数 / 配置数", "ablation_meta.json", "total_runs",
         lambda d: f"{d['total_runs']} runs / {len(d['configs'])} configs（mode={d['mode']}）"),
        ("S8 全量用例 / 通过率 / 覆盖率", "round2_s8_summary.json", "total_cases",
         lambda d: f"{d['total_cases']} 用例（{d['counts']['passed']} passed / "
                   f"{d['counts']['failed']} failed / {d['counts']['skipped']} skipped），"
                   f"覆盖率 {d['coverage']['actual_percent']}%"),
        ("S8 首屏 gzip", "round2_s8_summary.json", "bundle.total_gzip",
         lambda d: f"{d['bundle']['total_gzip']} B（上限 307200 B）"),
        ("四项新模块微基准中位耗时(ms)", "microbench.json", "benchmarks.capacity_score.median_ms",
         lambda d: "；".join(f"{k}={v['median_ms']}" for k, v in d["benchmarks"].items())),
    ]
    out = []
    for label, fname, _needle, fmt in specs:
        doc = raw[fname]
        assert _choice(doc, _needle, None) is not None, f"原始文件缺少字段 {fname}:{_needle}"
        out.append([label, str(fmt(doc)), f"package/raw/{fname}", manifest_raw[fname]["sha256"]])
    return out


NOT_EXECUTED_ROWS = [
    ["情绪模型打分", "已实现未执行", "needs your API key：未配置模型网关与 API Key；词典基线独立可复现"],
    ["消融 A–E 组真实 LLM 效果", "已实现未执行", "implemented, NOT executed — needs your API key（mock 网关未调用真实模型评判）"],
    ["Tushare / 同花顺真实联网、50 例人工归因、真实 Webhook", "已实现未执行", "无外部账户/密钥/推送环境，按红线不伪造联网或人工标注结果"],
    ["外部参照库运行性能对比", "已实现未执行", "桌面研究已执行，未安装运行外部库故无跨项目耗时/内存数字"],
    ["Android 真机与 Windows 10 实机", "已实现未执行", "当前环境仅具备 Windows 11 与 Android 模拟器"],
]


def _render_charts(raw_dir: Path, charts_dir: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False
    charts_dir.mkdir(parents=True, exist_ok=True)
    rb = _load_json(raw_dir / "risk_bands.json")
    dist = rb["distribution_comparison"]
    labels = [f"{r['series']}:{r['bucket']}" for r in dist]
    shares = [r["share"] * 100 for r in dist]
    colors = ["#4f7cac" if r["series"] == "legacy_R1_to_R5" else "#d08770" for r in dist]
    fig, ax = plt.subplots(figsize=(9.5, 4.2))
    ax.bar(range(len(labels)), shares, color=colors)
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=35, ha="right", fontsize=7.5)
    ax.set_ylabel("落带占比 (%)")
    ax.set_title("意愿带分位校准：旧 R1–R5 vs 新保守/平衡/激进")
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(charts_dir / "calibration_shares.png", dpi=110, facecolor="white")
    plt.close(fig)

    sb = _load_json(raw_dir / "sentiment_benchmark.json")
    mat = np.array(sb["lexicon_baseline"]["confusion_matrix_rows_are_gold"], dtype=float)
    fig, ax = plt.subplots(figsize=(5.4, 4.4))
    im = ax.imshow(mat, cmap="Blues")
    ax.set_xticks(range(3), sb["lexicon_baseline"]["labels"])
    ax.set_yticks(range(3), sb["lexicon_baseline"]["labels"])
    ax.set_xlabel("词典预测")
    ax.set_ylabel("双规则复核金样")
    ax.set_title("情绪词典基线混淆矩阵（100 条去标识样本）")
    for i in range(3):
        for j in range(3):
            ax.text(j, i, f"{int(mat[i, j])}", ha="center", va="center",
                    color="white" if mat[i, j] >= mat.max() * 0.5 else "#1f2937")
    fig.colorbar(im, ax=ax, shrink=0.82)
    fig.tight_layout()
    fig.savefig(charts_dir / "sentiment_confusion.png", dpi=110, facecolor="white")
    plt.close(fig)

    base = _load_json(ROOT / "docs/optimization/round2_coverage_baseline.json")["percent_covered"]
    xs, ys, labels = [0], [base], ["S0 基线"]
    for idx, mod in enumerate(("s1", "s2", "s3", "s4", "s5", "s6", "s7", "s8"), start=1):
        p = ROOT / "docs/reports" / f"round2-{mod}-tests.json"
        if p.is_file():
            val = _load_json(p).get("coverage", {}).get("actual_percent")
            if isinstance(val, (int, float)):
                xs.append(idx)
                ys.append(float(val))
                labels.append(mod.upper())
    fig, ax = plt.subplots(figsize=(8.6, 4.0))
    ax.plot(xs, ys, marker="o", linewidth=2.0, color="#4f7cac")
    ax.set_xticks(xs, labels)
    ax.set_ylabel("backend 覆盖率 (%)")
    ax.set_title("第二轮模块覆盖率棘轮（不低于 S0 基线）")
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(charts_dir / "coverage_progression.png", dpi=110, facecolor="white")
    plt.close(fig)


def render_results_md(rows: list[list[str]], manifest_raw: dict[str, dict]) -> str:
    lines = [
        "# RESULTS.md — 第二轮研究成果与执行状态表",
        "",
        "> 口径纪律（InvestRight 式）：**数字要么真实跑过并指向 `package/raw/` 原始文件与 SHA256，要么明确标注「已实现未执行」并写出原因**。",
        "> 哈希清单见 [manifest.json](manifest.json)；本包由 `scripts/build_results_package.py` 生成，`--check` 逐行校验。",
        "",
        "## 1. 已实现已执行（真实数字，均绑定 raw 原始文件）",
        "",
        "| 指标 | 实测值 | 原始文件 | SHA256 |",
        "|---|---|---|---|",
    ]
    for label, val, fname, sha in rows:
        lines.append(f"| {label} | {val} | `{fname}` | `{sha}` |")
    lines += [
        "",
        "## 2. 已实现未执行（诚实标注，原因明确）",
        "",
        "| 项目 | 执行状态 | 原因 |",
        "|---|---|---|",
    ]
    for name, status, reason in NOT_EXECUTED_ROWS:
        lines.append(f"| {name} | {status} | {reason} |")
    lines += [
        "",
        "## 3. 原始实测图（由 package/raw 真实数据离线绘制）",
        "",
        "![意愿带分位校准](charts/calibration_shares.png)",
        "![情绪词典混淆矩阵](charts/sentiment_confusion.png)",
        "![覆盖率棘轮](charts/coverage_progression.png)",
        "",
        "> 教学演示，不构成投资建议；金样即评测集的教学边界见 `eval/sentiment_samples.metadata.json`。",
        "",
    ]
    return "\n".join(lines)


def _hash_entries(folder: Path) -> dict[str, dict]:
    return {
        p.name: {"sha256": _sha256(p), "bytes": p.stat().st_size}
        for p in sorted(folder.iterdir()) if p.is_file()
    }


def build_package() -> dict[str, Any]:
    RAW.mkdir(parents=True, exist_ok=True)
    CHARTS.mkdir(parents=True, exist_ok=True)
    for dst_name, src_rel in RAW_SOURCES.items():
        src = ROOT / src_rel
        assert src.is_file(), f"研究原始文件缺失: {src_rel}"
        shutil.copyfile(src, RAW / dst_name)
    (RAW / "round2_s8_summary.json").write_text(
        json.dumps(_s8_summary(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _render_charts(RAW, CHARTS)

    manifest = {
        "schema_version": "1.0", "read_only": True,
        "note": "研究成果包原始文件与图表的 SHA256 固定清单，与 RESULTS.md 逐行绑定。",
        "raw": _hash_entries(RAW), "charts": _hash_entries(CHARTS),
    }
    (PKG / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    raw_objs = {name: _load_json(RAW / name) for name in manifest["raw"]}
    rows = executed_rows(raw_objs, manifest["raw"])
    (PKG / "RESULTS.md").write_text(render_results_md(rows, manifest["raw"]), encoding="utf-8")
    return {"ok": True, "raw_files": len(manifest["raw"]), "charts": len(manifest["charts"]),
            "executed_rows": len(rows), "not_executed_rows": len(NOT_EXECUTED_ROWS)}


def check_package() -> dict[str, Any]:
    errors = []
    manifest_path = PKG / "manifest.json"
    results_path = PKG / "RESULTS.md"
    if not manifest_path.is_file() or not results_path.is_file():
        return {"ok": False, "errors": ["缺少 manifest.json 或 RESULTS.md"]}
    manifest = _load_json(manifest_path)
    for section in ("raw", "charts"):
        folder = RAW if section == "raw" else CHARTS
        for name, info in (manifest.get(section) or {}).items():
            p = folder / name
            if not p.is_file():
                errors.append(f"缺少 {section}/{name}")
            elif _sha256(p) != info["sha256"]:
                errors.append(f"SHA256 不一致: {section}/{name}")

    text = results_path.read_text(encoding="utf-8")
    if "## 1. 已实现已执行" not in text or "## 2. 已实现未执行" not in text:
        errors.append("RESULTS.md 缺少执行状态分区")
    exec_part, rest = text.split("## 1. 已实现已执行", 1)[1].split("## 2. 已实现未执行", 1)
    not_part = rest.split("## 3.", 1)[0]
    exec_rows = [ln for ln in exec_part.splitlines() if ln.startswith("| ") and not ln.startswith("| 指标")]
    not_rows = [ln for ln in not_part.splitlines() if ln.startswith("| ") and not ln.startswith("| 项目")]
    if not exec_rows or not not_rows:
        errors.append("执行/未执行表为空")

    for line in exec_rows:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 4:
            errors.append(f"执行行字段数错误: {line[:60]}")
            continue
        label, val, rel, sha = cells
        if not label or not val or "package/raw/" not in rel:
            errors.append(f"执行行缺指标/数值/原始文件: {line[:60]}")
            continue
        name = rel.split("package/raw/", 1)[1].strip("`")
        info = (manifest.get("raw") or {}).get(name)
        if info is None or info["sha256"] != sha.strip("`"):
            errors.append(f"执行行 SHA 与 manifest 不一致: {name}")
    for line in not_rows:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 3 or cells[1] != "已实现未执行" or not cells[2]:
            errors.append(f"未执行行缺状态或原因: {line[:60]}")
    return {"ok": not errors, "errors": errors, "executed_rows": len(exec_rows),
            "not_executed_rows": len(not_rows),
            "raw_files": len(manifest.get("raw") or {}), "charts": len(manifest.get("charts") or {})}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    result = check_package() if args.check else build_package()
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
