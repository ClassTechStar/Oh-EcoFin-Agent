"""消融报告生成与 mock/real 防混淆门禁测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.gen_report import ReportError, aggregate_rows, generate
from scripts.validate_eval_results import ValidationError, validate_results_dir


def _make_results(tmp_path: Path, *, mode: str = "mock", rows=None,
                  meta_mode: str | None = None, md_name: str | None = None,
                  warning: bool = True) -> Path:
    out = tmp_path / "results"
    out.mkdir(parents=True)
    rows = rows if rows is not None else [
        {"task_id": f"t{i}", "config": "A", "repeat": rep, "mode": mode,
         "rubric_score": 0.5 + i * 0.01, "numeric_support_rate": 0.8,
         "tool_recall": 1.0, "rounds": 2, "tokens_in": 100,
         "tokens_out": 50, "cost_cents": 1}
        for rep in range(2) for i in range(3)]
    (out / "ablation_results.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8")
    (out / "meta.json").write_text(json.dumps({
        "mode": meta_mode if meta_mode is not None else mode,
        "protocol_version": "1.0.0",
        "configs": ["A"], "repeat": 2, "tasks": 3}), encoding="utf-8")
    name = md_name or f"ablation_20260101_000000{'_mock' if mode == 'mock' else ''}.md"
    text = "# 消融矩阵结果\n\n"
    if warning and mode == "mock":
        text += "> mock 模式输出：确定性模拟网关，不代表真实表现。\n"
    (out / name).write_text(text, encoding="utf-8")
    return out


def test_aggregate_uses_repeat_as_statistical_unit():
    rows = [
        {"task_id": "t1", "config": "A", "repeat": 0, "rubric_score": 0.2,
         "numeric_support_rate": 0.5, "tool_recall": 1, "rounds": 1,
         "tokens_in": 10, "tokens_out": 5, "cost_cents": 0},
        {"task_id": "t2", "config": "A", "repeat": 0, "rubric_score": 0.4,
         "numeric_support_rate": 0.7, "tool_recall": 1, "rounds": 1,
         "tokens_in": 10, "tokens_out": 5, "cost_cents": 0},
        {"task_id": "t1", "config": "A", "repeat": 1, "rubric_score": 0.8,
         "numeric_support_rate": 0.9, "tool_recall": 1, "rounds": 1,
         "tokens_in": 10, "tokens_out": 5, "cost_cents": 0},
        {"task_id": "t2", "config": "A", "repeat": 1, "rubric_score": 1.0,
         "numeric_support_rate": 1.0, "tool_recall": 1, "rounds": 1,
         "tokens_in": 10, "tokens_out": 5, "cost_cents": 0},
    ]
    table = aggregate_rows(rows)
    score = table["A"]["metrics"]["rubric_score"]
    assert score["mean"] == pytest.approx(0.6)  # repeat 均值 0.3 / 0.9
    assert score["std"] == pytest.approx(0.3 * 2 ** 0.5)
    assert table["A"]["n_tasks"] == 2 and table["A"]["n_repeats"] == 2


def test_aggregate_rejects_missing_config_or_bad_number():
    with pytest.raises(ReportError):
        aggregate_rows([{"config": "", "repeat": 0}])
    with pytest.raises(ReportError):
        aggregate_rows([{"config": "A", "repeat": 0, "rounds": "many"}])


def test_generate_mock_report_and_pdf_status_is_honest(tmp_path):
    """PDF 状态必须与环境一致：装了 Pandoc 就真实生成，否则明确未生成/未验证。"""
    results = _make_results(tmp_path)
    out = tmp_path / "docs"
    summary = generate(results, out, pdf=True)
    text = Path(summary["markdown"]).read_text(encoding="utf-8")
    assert "mock 管线验证报告" in text and "不得作为论文" in text
    assert "0.510±" in text or "0.520±" in text
    if summary["pdf"]:
        assert Path(summary["pdf"]).is_file()
        assert "已生成" in summary["pdf_status"]
    else:
        assert "未" in summary["pdf_status"] and "Pandoc" in summary["pdf_status"]


def test_generate_without_existing_markdown_and_dynamic_template(tmp_path):
    """I-4/I-8：目录尚无 ablation_*.md 时也能生成；模板不得硬编码 20×3。"""
    results = _make_results(tmp_path)
    for md in results.glob("ablation_*.md"):
        md.unlink()
    with pytest.raises(ValidationError):
        validate_results_dir(results)  # 产物门禁仍然严格

    summary = generate(results, tmp_path / "out")
    text = Path(summary["markdown"]).read_text(encoding="utf-8")
    assert "20 个标准任务" not in text
    assert "独立重复 3 次" not in text
    assert "3 个标准任务" in text and "独立重复 2 次" in text
    assert "结果行 6" in text
    # I-13：仅 A 组时不得输出 A/B、A/C 等不存在的比较
    assert "比较 A/B" not in text and "比较 A/C" not in text
    assert "缺少成对对照组" in text


def test_analysis_section_uses_actual_rows_not_planned_configs(tmp_path):
    """I-20：meta 计划 A–E 但结果只有 A/B 时，不得输出 A/C、A/D、A/E 比较。"""
    results = _make_results(tmp_path, mode="real")
    meta = json.loads((results / "meta.json").read_text(encoding="utf-8"))
    meta["configs"] = ["A", "B", "C", "D", "E"]
    (results / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    rows = [json.loads(line) for line in
            (results / "ablation_results.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()]
    rows.append({**rows[0], "config": "B"})
    (results / "ablation_results.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8")

    text = Path(generate(results, tmp_path / "out")["markdown"]).read_text(
        encoding="utf-8")
    assert "比较 A/B" in text
    for pair in ("A/C", "A/D", "A/E"):
        assert f"比较 {pair}" not in text


def test_analysis_section_follows_present_configs(tmp_path):
    """I-13：配置齐备时输出对应比较行。"""
    results = _make_results(tmp_path, mode="real")
    meta = json.loads((results / "meta.json").read_text(encoding="utf-8"))
    meta["configs"] = ["A", "B", "C", "D", "E"]
    (results / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    rows = [json.loads(line) for line in
            (results / "ablation_results.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()]
    for row in rows:
        row["config"] = "A"
    rows.append({**rows[0], "config": "B"})
    rows.append({**rows[0], "config": "C"})
    rows.append({**rows[0], "config": "D"})
    rows.append({**rows[0], "config": "E"})
    (results / "ablation_results.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8")
    summary = generate(results, tmp_path / "out")
    text = Path(summary["markdown"]).read_text(encoding="utf-8")
    for pair in ("A/B", "A/C", "A/D", "A/E"):
        assert f"比较 {pair}" in text
    assert "缺少成对对照组" not in text


def test_generate_real_report(tmp_path):
    results = _make_results(tmp_path, mode="real")
    summary = generate(results, tmp_path / "out", require_real=True)
    text = Path(summary["markdown"]).read_text(encoding="utf-8")
    assert "模式：**real**" in text
    assert "mock 管线验证报告" not in text


def test_validation_accepts_mock_and_real(tmp_path):
    assert validate_results_dir(_make_results(tmp_path))["rows"] == 6
    real_dir = _make_results(tmp_path / "real", mode="real")
    assert validate_results_dir(real_dir, require_real=True)["mode"] == "real"


@pytest.mark.parametrize("mutation", [
    "missing_meta", "bad_mode", "row_mode_mismatch", "mock_filename",
    "mock_warning", "real_contains_mock_row",
])
def test_validation_rejects_confusion(tmp_path, mutation):
    if mutation == "real_contains_mock_row":
        rows = [{"task_id": "t1", "config": "A", "repeat": 0, "mode": "mock"}]
        path = _make_results(tmp_path, mode="real", rows=rows)
    else:
        path = _make_results(tmp_path)
    if mutation == "missing_meta":
        (path / "meta.json").unlink()
    elif mutation == "bad_mode":
        (path / "meta.json").write_text('{"mode": "staging"}', encoding="utf-8")
    elif mutation == "row_mode_mismatch":
        lines = (path / "ablation_results.jsonl").read_text(encoding="utf-8").splitlines()
        row = json.loads(lines[0])
        row["mode"] = "real"
        lines[0] = json.dumps(row)
        (path / "ablation_results.jsonl").write_text("\n".join(lines), encoding="utf-8")
    elif mutation == "mock_filename":
        md = next(path.glob("ablation_*.md"))
        md.rename(path / md.name.replace("_mock", ""))
    elif mutation == "mock_warning":
        md = next(path.glob("ablation_*.md"))
        md.write_text("# 消融矩阵结果\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        validate_results_dir(path)


def test_require_real_rejects_mock(tmp_path):
    with pytest.raises(ValidationError):
        validate_results_dir(_make_results(tmp_path), require_real=True)


def test_legacy_mode_requires_explicit_choice(tmp_path):
    path = _make_results(tmp_path)
    (path / "meta.json").unlink()
    with pytest.raises(ValidationError):
        validate_results_dir(path)
    assert validate_results_dir(path, legacy_mode="mock")["mode"] == "mock"
