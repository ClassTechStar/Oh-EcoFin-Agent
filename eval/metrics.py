"""指标定义（14.3）：任务完成率 / 数字准确率 / 工具调用准确率 / 平均轮次与 token 成本。

数字准确率（幻觉率度量核心）：报告数字与工具原始返回比对
（精确值匹配 + 派生值容差 ±5%）→ 溯源命中率 = 被支持数字 / 全部数字。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

NUM_RE = re.compile(r"(?<![\w.\-])-?\d+(?:\.\d+)?(?:%|元|亿|万)?(?![\w.\-])")
CITE_RE = re.compile(r"\[(\d+)\]")


@dataclass
class TaskResult:
    task_id: str
    group: str
    config: str              # A/B/C/D/E
    repeat: int
    ok: bool = False
    rubric_score: float = 0.0        # LLM-judge 打分 0-1
    rubric_pass: bool = False        # ≥ 阈值
    numeric_support_rate: float = 0.0  # 数字溯源命中率
    tool_recall: float = 0.0         # 期望工具召回率
    tool_missing: list = field(default_factory=list)
    tool_extra: list = field(default_factory=list)
    rounds: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_cents: int = 0
    fabricated_sample: str = ""      # C 组"编造数据"定性样例


def extract_numbers(text: str) -> list[float]:
    """从报告正文提取全部数字（去引用编号）。"""
    cleaned = CITE_RE.sub("", text)
    out = []
    for m in NUM_RE.finditer(cleaned):
        s = m.group(0).rstrip("%元亿万")
        try:
            out.append(float(s))
        except ValueError:
            continue
    return out


def collect_tool_returns(raw_tool_results: list[dict]) -> list[float]:
    """从工具原始返回递归收集全部数值（比对语料）。"""
    vals: list[float] = []
    for r in raw_tool_results or []:
        _walk_numbers(r.get("result", r), vals)
    return vals


def _walk_numbers(obj, out: list) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        out.append(float(obj))
    elif isinstance(obj, str):
        for m in NUM_RE.finditer(obj):
            try:
                out.append(float(m.group(0).rstrip("%元亿万")))
            except ValueError:
                continue
    elif isinstance(obj, dict):
        for v in obj.values():
            _walk_numbers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_numbers(v, out)


def numeric_support_rate(report_text: str, raw_tool_results: list[dict],
                         tolerance: float = 0.05) -> tuple[float, int, int]:
    """溯源命中率 = 被支持数字 / 全部数字（精确匹配 + 派生容差 ±5%）。"""
    nums = extract_numbers(report_text)
    if not nums:
        return 1.0, 0, 0
    corpus = collect_tool_returns(raw_tool_results)
    corpus_set = set(corpus)
    supported = 0
    for n in nums:
        if n in corpus_set:
            supported += 1
            continue
        for c in corpus:
            if c != 0 and abs(abs(n) - abs(c)) / max(abs(c), 1e-9) <= tolerance:
                supported += 1
                break
    return supported / len(nums), supported, len(nums)


def tool_recall(called: list[str], expected: list[str]) -> tuple[float, list, list]:
    """期望工具集合的召回率（缺调/错调分别计）。"""
    called_set = set(called)
    expected_set = set(expected)
    if not expected_set:
        return 1.0, [], sorted(called_set)
    missing = sorted(expected_set - called_set)
    extra = sorted(called_set - expected_set)
    recall = len(expected_set & called_set) / len(expected_set)
    return recall, missing, extra


def _source_field(source, key: str, default=""):
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _as_source_list(payload) -> list:
    """接受搜索响应、报告/citations 容器、对象或直接的来源列表。"""
    if payload is None:
        return []
    source_keys = ("n", "grade", "url", "title", "excerpt", "source", "tool")
    if not isinstance(payload, (dict, list, tuple)):
        if any(hasattr(payload, key) for key in ("news", "citations", "results")):
            for key in ("citations", "news", "results"):
                value = getattr(payload, key, None)
                if isinstance(value, (list, tuple)):
                    return list(value)
        if any(hasattr(payload, key) for key in source_keys):
            return [payload]
    if isinstance(payload, dict):
        for key in ("citations", "news", "results", "items", "raw_tool_results"):
            value = payload.get(key)
            if isinstance(value, (list, tuple)):
                return list(value)
        # 兼容原始工具返回外层：{"tool": ..., "result": {"news": [...]}}。
        if "result" in payload and "n" not in payload:
            return _as_source_list(payload["result"])
        if any(key in payload for key in source_keys):
            return [payload]
        return []
    if isinstance(payload, (list, tuple)):
        records = []
        for item in payload:
            records.extend(_as_source_list(item))
        return records
    try:
        return list(payload)
    except TypeError:
        return [payload]


def high_grade_source_ratio(sources=None, citations=None, *,
                            search_results=None) -> float | None:
    """高权威信源占比 = L1+L2 数量 / 全部来源数量。

    ``sources`` 可直接传入搜索结果列表、citations 列表，或包含 ``news`` /
    ``citations`` / ``results`` 的字典；``search_results`` 是等价别名，也可用
    ``citations`` 单独传入引用。搜索结果与 citations 同时提供时合并计算。
    无 grade 但含 URL/文本的旧记录会尝试现场分级；其余有效记录仍计入分母但
    不会进入分子。空来源列表（空分母）返回 ``None``，表示“不适用”而非 0，
    避免与“没有高等级来源”混淆。
    """
    if sources is None:
        sources = search_results
    elif search_results is not None:
        sources = _as_source_list(sources) + _as_source_list(search_results)
    records = _as_source_list(sources) + _as_source_list(citations)
    if not records:
        return None

    from backend.tools.source_grade import classify_source

    total = 0
    high = 0
    for source in records:
        if not isinstance(source, dict) and not hasattr(source, "grade"):
            continue
        total += 1
        grade = str(_source_field(source, "grade", "") or "").strip().upper()
        if grade not in {"L1", "L2", "L3", "L4"}:
            text_keys = ("title", "source", "snippet", "excerpt", "tool")
            text = " ".join(str(_source_field(source, key, "") or "")
                            for key in text_keys)
            grade = classify_source(_source_field(source, "url", ""), text)["grade"]
        if grade in {"L1", "L2"}:
            high += 1
    return high / total if total else None


def aggregate(results: list[TaskResult]) -> dict:
    """按 config 聚合：均值 ± 标准差（重复 3 次 seed 固定）。"""
    import statistics

    by_config: dict[str, list[TaskResult]] = {}
    for r in results:
        by_config.setdefault(r.config, []).append(r)
    table = {}
    for cfg, rs in by_config.items():
        def mean_std(vals):
            if not vals:
                return (0.0, 0.0)
            m = statistics.mean(vals)
            s = statistics.stdev(vals) if len(vals) > 1 else 0.0
            return (round(m, 4), round(s, 4))
        completion = [1.0 if r.rubric_pass else 0.0 for r in rs]
        table[cfg] = {
            "n": len(rs),
            "completion_rate": mean_std(completion),
            "numeric_support_rate": mean_std([r.numeric_support_rate for r in rs]),
            "tool_recall": mean_std([r.tool_recall for r in rs]),
            "avg_rounds": mean_std([float(r.rounds) for r in rs]),
            "avg_tokens_in": mean_std([float(r.tokens_in) for r in rs]),
            "avg_tokens_out": mean_std([float(r.tokens_out) for r in rs]),
            "total_cost_cents": sum(r.cost_cents for r in rs),
        }
    return table


def render_markdown(table: dict) -> str:
    """消融结果 Markdown 表（报告用）。"""
    cols = ["config", "完成率", "数字溯源命中率", "工具召回率", "平均轮次",
            "平均输入tokens", "平均输出tokens", "成本(分)"]
    lines = ["| " + " | ".join(cols) + " |",
             "|" + "---|" * len(cols)]
    for cfg, row in table.items():
        def fmt(v):
            if isinstance(v, tuple):
                return f"{v[0]:.3f}±{v[1]:.3f}"
            return str(v)
        lines.append("| " + " | ".join([
            cfg, fmt(row["completion_rate"]), fmt(row["numeric_support_rate"]),
            fmt(row["tool_recall"]), fmt(row["avg_rounds"]),
            fmt(row["avg_tokens_in"]), fmt(row["avg_tokens_out"]),
            fmt(row["total_cost_cents"])]) + " |")
    return "\n".join(lines)


def load_jsonl(path) -> list[dict]:
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


# ---------- S5-T03 / T04：确定性指标协议 + 信源权重敏感性（LLM 评判不进门禁） ----------

PROTOCOL_VERSION = "1.0.0"
SOURCE_WEIGHTS = {"L1": 1.0, "L2": 0.75, "L3": 0.45, "L4": 0.15}


def citation_coverage(text: str, citations: list | None = None) -> float:
    """引用覆盖率：正文 [n] 标记中能对应到 citations 编号的比例（无标记返回 1.0）。"""
    markers = [int(m) for m in CITE_RE.findall(text or "")]
    if not markers:
        return 1.0
    available = set()
    for item in citations or []:
        if isinstance(item, dict) and item.get("n") is not None:
            available.add(int(item["n"]))
        elif isinstance(item, (int, str)) and str(item).isdigit():
            available.add(int(item))
    if not available:
        return 0.0
    return sum(1 for n in markers if n in available) / len(markers)


def null_rate(rows: list[dict]) -> float | None:
    """归因/指标 null 率：null/UNKNOWN/unattributed 占比；空样本返回 None（不是 0）。"""
    if not rows:
        return None
    null_count = 0
    for row in rows:
        category = str(row.get("category") or "").upper()
        status = str(row.get("status") or "").lower()
        if (row.get("null") is True
                or ("value" in row and row.get("value") is None)
                or category in ("UNKNOWN", "NONE", "NULL")
                or status == "unattributed"):
            null_count += 1
    return round(null_count / len(rows), 6)


def deterministic_metrics(rows: list[dict]) -> dict:
    """确定性指标（在仓内、零 LLM）：准确率/引用覆盖率/成本/轮数/null 率/来源完整率。"""
    rows = list(rows or [])
    n = len(rows)

    def mean(values):
        values = [float(v) for v in values if v is not None]
        return round(sum(values) / len(values), 6) if values else None

    accuracy_values = [
        row.get("accuracy", row.get("numeric_support_rate")) for row in rows]
    citation_values = []
    for row in rows:
        if "citation_coverage" in row:
            citation_values.append(row["citation_coverage"])
        elif "text" in row:
            citation_values.append(citation_coverage(row.get("text", ""), row.get("citations")))
    return {
        "protocol_version": PROTOCOL_VERSION,
        "tasks": n,
        "accuracy": mean(accuracy_values),
        "citation_coverage": mean(citation_values),
        "cost_cents_total": sum(int(row.get("cost_cents") or 0) for row in rows),
        "avg_cost_cents": mean([row.get("cost_cents", 0) for row in rows]),
        "avg_rounds": mean([row.get("rounds", 0) for row in rows]),
        "null_rate": null_rate([row for row in rows if "category" in row or "null" in row]),
        "high_grade_source_ratio": mean([
            row.get("high_grade_source_ratio") for row in rows
            if row.get("high_grade_source_ratio") is not None]) if any(
            row.get("high_grade_source_ratio") is not None for row in rows) else None,
        "llm_judge": "host_only_not_in_ci",
    }


def build_eval_execution_metadata(*, mode: str, configs: list[str], rows: list[dict],
                                  embargo_bars: int | None = None) -> dict:
    """生成 meta.json 的 §7 执行状态与协议字段（与 run_ablation 及存量产物同一份逻辑）。

    - `executed` / `items` 只标**已经真实执行完毕的离线管线与确定性指标**（每条 executed=True）；
    - 模型质量或 LLM 评判未真实跑过的部分单独放 `not_executed_items`（executed=False + reason），
      绝不混进 `items` 冒充已执行；
    - `n_trials` = 消融比较的策略配置数（len(configs)），`total_runs` = 全部重复运行样本数。
    """
    if mode not in ("mock", "real"):
        raise ValueError(f"非法评测模式: {mode!r}")
    if embargo_bars is None:
        from backend.quant.walkforward import DEFAULT_EMBARGO_BARS

        embargo_bars = int(DEFAULT_EMBARGO_BARS)
    det = deterministic_metrics(rows)
    reason = ("已落盘运行记录已离线计算 deterministic_metrics（确定性指标已执行）"
              if mode == "mock" else "真实模型消融运行记录已离线计算 deterministic_metrics")
    offline_reason = ("确定性管线与离线确定性指标已真实执行；mock 数值不代表模型真实表现"
                      if mode == "mock" else "真实模型运行记录已执行并落盘，离线确定性指标已计算")
    not_executed = []
    if mode == "mock":
        not_executed.append({
            "name": "llm_judge_and_real_model_quality", "executed": False,
            "reason": "implemented, NOT executed — needs your API key（mock 网关未调用真实模型评判）",
        })
    return {
        "protocol_version": PROTOCOL_VERSION,
        "deterministic_metrics": {**det, "executed": True, "reason": reason},
        "executed": True, "reason": offline_reason,
        "n_trials": len(list(configs)), "embargo_bars": int(embargo_bars),
        "n_trials_meaning": "消融比较的策略配置数（len(configs)）；总重复运行次数见 total_runs/results",
        "total_runs": len(rows),
        "items": [{"config": str(c), "executed": True,
                   "reason": "该配置对应离线记录已读取并完成确定性指标计算（非宣称重放模型）"}
                  for c in configs],
        "not_executed_items": not_executed,
    }


def _weighted_score(row: dict, weights: dict[str, float]) -> float:
    counts = row.get("grade_counts") or {}
    if isinstance(counts, dict) and counts:
        total = sum(int(v) for v in counts.values()) or 1
        return sum(int(counts.get(grade, 0)) * float(weight)
                   for grade, weight in weights.items()) / total
    return float(row.get("score") or 0.0)


def _rank(values: list[float]) -> list[int]:
    order = sorted(range(len(values)), key=lambda i: (-values[i], i))
    ranks = [0] * len(values)
    for position, index in enumerate(order, 1):
        ranks[index] = position
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    rx, ry = _rank(xs), _rank(ys)
    n = len(rx)
    d2 = sum((a - b) ** 2 for a, b in zip(rx, ry, strict=False))
    return round(1 - 6 * d2 / (n * (n * n - 1)), 6)


def source_weight_sensitivity(rows: list[dict],
                              perturbations: list[dict[str, float]] | None = None) -> dict:
    """信源权重扰动下的排序稳定性（S5-T04）；返回 base/扰动分数、排序与 Spearman 入口。"""
    rows = list(rows or [])
    base = dict(SOURCE_WEIGHTS)
    variants = perturbations or [
        base,
        {**base, "L1": 1.1, "L4": 0.05},
        {**base, "L2": 0.5, "L3": 0.6},
        {**base, "L4": 0.3},
    ]
    base_scores = [_weighted_score(row, variants[0]) for row in rows]
    outputs = [{"name": "base" if i == 0 else f"perturb_{i}",
                "weights": weights,
                "scores": [round(_weighted_score(row, weights), 6) for row in rows],
                "ranking": _rank([_weighted_score(row, weights) for row in rows])}
               for i, weights in enumerate(variants)]
    correlations = []
    for item in outputs[1:]:
        rho = spearman(base_scores, item["scores"])
        correlations.append({"name": item["name"], "spearman": rho})
    min_rho = min((c["spearman"] for c in correlations
                   if c["spearman"] is not None), default=None)
    return {
        "base_weights": base,
        "variants": outputs,
        "correlations": correlations,
        "min_spearman": min_rho,
        "stable": bool(min_rho is None or min_rho >= 0.0),
        "note": "敏感性仅衡量权重扰动下排序稳定性；专家盲评 Spearman 需宿主提供人工评分。",
    }
