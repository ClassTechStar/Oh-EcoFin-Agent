#!/usr/bin/env python
"""消融实验报告生成：JSONL → 均值±标准差 Markdown →（可选）PDF。

用法::

    python scripts/gen_report.py --results eval/results --out docs/reports
    python scripts/gen_report.py --results eval/results --require-real --pdf

数据口径与 ``eval.metrics.aggregate`` 一致；按 config 汇总全部 repeat/task，
报告显式标注 mode。mock 数据只能生成“管线验证报告”，不得作为论文结论。
PDF 需要外部 Pandoc（https://pandoc.org/installing.html）；未安装时返回码 0，
但报告头部与命令输出会明确“PDF 未生成/未验证”，绝不伪造 PDF。
"""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.validate_eval_results import ValidationError, validate_results_dir  # noqa: E402

METRICS = [
    ("rubric_score", "评审得分", "float"),
    ("numeric_support_rate", "数字溯源命中率", "rate"),
    ("tool_recall", "工具召回率", "rate"),
    ("rounds", "平均轮次", "float"),
    ("tokens_in", "输入 tokens", "int"),
    ("tokens_out", "输出 tokens", "int"),
    ("cost_cents", "成本(分)", "int"),
]


class ReportError(ValueError):
    """报告输入不满足生成条件。"""


def _mean_std(values: list[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    mean = statistics.mean(values)
    std = statistics.stdev(values) if len(values) > 1 else 0.0
    return mean, std


def _fmt(mean: float, std: float, kind: str) -> str:
    if kind == "rate":
        return f"{mean:.3f}±{std:.3f}"
    if kind == "int":
        return f"{mean:.1f}±{std:.1f}"
    return f"{mean:.3f}±{std:.3f}"


def aggregate_rows(rows: list[dict]) -> dict:
    """按 config + repeat 聚合：先在 repeat 内对任务求均值，再跨 repeat 求均值±标准差。

    这样每个 repeat 是一个独立观测，避免 20 个任务被误当 20 次独立重复。
    同时给出 n_tasks/n_rows 便于审计。
    """
    by_config_repeat: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for row in rows:
        cfg = str(row.get("config") or "").strip()
        if not cfg:
            raise ReportError("存在缺少 config 的结果行")
        try:
            rep = int(row.get("repeat", 0))
        except (TypeError, ValueError) as exc:
            raise ReportError(f"repeat 非法: {row.get('repeat')!r}") from exc
        by_config_repeat[(cfg, rep)].append(row)

    repeat_metrics: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: defaultdict(list))
    counts: dict[str, dict] = defaultdict(lambda: {"rows": 0, "repeats": set(), "tasks": set()})
    for (cfg, rep), items in by_config_repeat.items():
        counts[cfg]["rows"] += len(items)
        counts[cfg]["repeats"].add(rep)
        counts[cfg]["tasks"].update(str(i.get("task_id")) for i in items)
        for key, _, _ in METRICS:
            vals = []
            for item in items:
                if key not in item or item[key] is None:
                    continue
                try:
                    vals.append(float(item[key]))
                except (TypeError, ValueError) as exc:
                    raise ReportError(f"{cfg}#{rep} 的 {key} 非数值: {item[key]!r}") from exc
            if vals:
                repeat_metrics[cfg][key].append(statistics.mean(vals))

    table = {}
    for cfg, metrics in repeat_metrics.items():
        table[cfg] = {"n_rows": counts[cfg]["rows"],
                      "n_repeats": len(counts[cfg]["repeats"]),
                      "n_tasks": len(counts[cfg]["tasks"]),
                      "metrics": {}}
        for key, _, kind in METRICS:
            mean, std = _mean_std(metrics.get(key, []))
            table[cfg]["metrics"][key] = {
                "mean": round(mean, 6), "std": round(std, 6),
                "formatted": _fmt(mean, std, kind), "observations": len(metrics.get(key, []))}
    return table


def render_report(meta: dict, table: dict, source_dir: Path) -> str:
    mode = str(meta.get("mode"))
    generated = time.strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# 消融实验报告（自动生成）",
        "",
        f"- 生成时间：{generated}",
        f"- 数据目录：`{source_dir}`",
        f"- 模式：**{mode}**",
        f"- 配置组：{', '.join(meta.get('configs', [])) or '见下表'}",
        f"- 计划任务数：{meta.get('tasks', '未知')}；计划重复：{meta.get('repeat', '未知')}",
        "",
    ]
    if mode == "mock":
        lines += ["> ⚠️ **mock 管线验证报告**：数据来自确定性模拟网关，仅证明评估/报告链路连通，"
                  "不代表任何模型真实表现，不得作为论文或答辩的消融结论。", ""]
    else:
        lines += ["> real 模式：由真实模型调用产生；引用前仍需核对任务完整性、成本与异常行。", ""]

    lines += ["## 实验设置", "",
              "均值±标准差的观测单位是 **repeat**：每个 repeat 先对组内任务求均值，"
              "再跨 repeat 计算样本标准差（n=1 时 std=0）。", "",
              "## 主要指标", "",
              "| 组 | 任务数 | 重复数 | 结果行 | " +
              " | ".join(label for _, label, _ in METRICS) + " |",
              "|---|---:|---:|---:|" + "---|" * len(METRICS)]
    for cfg in sorted(table):
        row = table[cfg]
        cells = [row["metrics"].get(key, {}).get("formatted", "—")
                 for key, _, _ in METRICS]
        lines.append(f"| {cfg} | {row['n_tasks']} | {row['n_repeats']} | "
                     f"{row['n_rows']} | " + " | ".join(cells) + " |")

    rows = sum(int(row["n_rows"]) for row in table.values()) or 0
    tasks = meta.get("tasks") or max(
        (int(row["n_tasks"]) for row in table.values()), default=0)
    repeats = meta.get("repeat") or max(
        (int(row["n_repeats"]) for row in table.values()), default=0)
    configs = ", ".join(sorted(table)) or ", ".join(meta.get("configs", [])) or "未知"
    # 只按实际存在的结果组生成比较项，避免计划配置与实际结果不一致。
    present = {str(c).strip().upper() for c in table}
    analysis_lines = []
    for pair, topic in (
        (("A", "B"), "不同模型对完成率、溯源与成本的影响"),
        (("A", "C"), "无工具直出组的数字溯源命中率与编造样例"),
        (("A", "D"), "单轮与多轮辩论对结论质量的影响"),
        (("A", "E"), "上下文压缩对工具召回、成本与轮次的影响"),
    ):
        if set(pair) <= present:
            analysis_lines.append(f"{len(analysis_lines) + 1}. 比较 {pair[0]}/{pair[1]}：{topic}；")
    if not analysis_lines:
        analysis_lines.append(
            f"1. 本次仅包含 {configs} 配置，缺少成对对照组；请补齐对照后再写结论。")
    lines += ["", "## 论文实验章节模板", "",
              "### 实验设置",
              f"本实验在 {tasks} 个标准任务上比较 {configs} 配置，"
              f"每个配置独立重复 {repeats} 次（结果行 {rows}）。"
              "报告完成率、数字溯源命中率、工具召回率、轮次、token 与成本；"
              "以 repeat 为统计单位报告均值±标准差。", "",
              "### 结果分析", *analysis_lines, "",
              "> 只有 mode=real 且任务完整的运行才能填入论文结论；mock 报告仅用于管线自检。",
              ""]
    return "\n".join(lines)


def build_pdf(md_path: Path, pdf_path: Path) -> tuple[bool, str]:
    pandoc = shutil.which("pandoc")
    if not pandoc:
        return False, "未找到 Pandoc：PDF 未生成/未验证；安装 https://pandoc.org/installing.html 后重试"
    try:
        proc = subprocess.run(
            [pandoc, str(md_path), "-o", str(pdf_path),
             "--pdf-engine=xelatex", "-V", "CJKmainfont=Microsoft YaHei"],
            capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"Pandoc 执行失败，PDF 未验证: {exc}"
    if proc.returncode != 0 or not pdf_path.exists():
        detail = (proc.stderr or proc.stdout or "")[-800:]
        return False, f"Pandoc 返回 {proc.returncode}，PDF 未生成: {detail}"
    return True, f"PDF 已生成: {pdf_path}"


def generate(results_dir: Path, out_dir: Path, *, require_real: bool = False,
             pdf: bool = False) -> dict:
    # 报告生成前目录可能还没有 ablation_*.md（待归档产物），只校验 meta 与 JSONL；
    # 产物门禁仍由 validate_eval_results.py 默认 require_markdown=True 把关。
    summary = validate_results_dir(results_dir, require_real=require_real,
                                   require_markdown=False)
    meta = json.loads((results_dir / "meta.json").read_text(encoding="utf-8")) \
        if (results_dir / "meta.json").exists() else {"mode": summary["mode"]}
    rows = [json.loads(line) for line in
            (results_dir / "ablation_results.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()]
    table = aggregate_rows(rows)
    md = render_report(meta, table, results_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    mode = summary["mode"]
    md_path = out_dir / f"ablation_report_{mode}_{stamp}.md"
    md_path.write_text(md, encoding="utf-8")
    result = {"ok": True, "mode": mode, "markdown": str(md_path),
              "pdf": "", "pdf_status": "未请求生成"}
    if pdf:
        ok, message = build_pdf(md_path, md_path.with_suffix(".pdf"))
        result["pdf_status"] = message
        if ok:
            result["pdf"] = str(md_path.with_suffix(".pdf"))
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成消融实验 Markdown/PDF 报告")
    parser.add_argument("--results", default="eval/results")
    parser.add_argument("--out", default="docs/reports")
    parser.add_argument("--require-real", action="store_true",
                        help="只接受 real 结果（论文报告）")
    parser.add_argument("--pdf", action="store_true", help="尝试用 Pandoc 生成 PDF")
    args = parser.parse_args(argv)
    try:
        result = generate(Path(args.results), Path(args.out),
                          require_real=args.require_real, pdf=args.pdf)
    except (ValidationError, ReportError, OSError, json.JSONDecodeError) as exc:
        print(f"❌ 生成失败: {exc}", file=sys.stderr)
        return 1
    print(f"✅ Markdown 已生成: {result['markdown']}")
    print(f"ℹ️ {result['pdf_status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
