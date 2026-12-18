"""代码结构度量脚本（深度优化 §10.2，S1-T14）：复杂度 / 嵌套 / 跨度与两提交对比。"""

from __future__ import annotations

import json

from scripts import code_metrics as cm

SAMPLE = '''
def simple(x):
    return x + 1

class Box:
    def method(self, items):
        total = 0
        for item in items:
            if item > 0:
                if item > 10:
                    total += 1
            elif item < 0:
                total -= 1
        return total

    async def run(self, flag):
        try:
            if flag:
                return [x for x in range(3) if x]
        except ValueError:
            return []
        return None

def with_nested_callable(x):
    def inner(y):
        if y:
            return 1
        return 0
    return inner(x) if x else 0
'''


def test_measure_source_counts_complexity_nesting_and_span():
    metrics = {m["qualname"]: m for m in cm.measure_source(SAMPLE, "demo.py")}
    assert set(metrics) == {"simple", "Box.method", "Box.run", "with_nested_callable", "with_nested_callable.inner"}
    assert metrics["simple"]["complexity"] == 1 and metrics["simple"]["span"] == 2
    method = metrics["Box.method"]
    # for + 4 个 if/elif 判定中的 If 节点：1 + for + if + if + elif = 5
    assert method["complexity"] == 5
    assert method["nesting"] == 3
    assert metrics["Box.run"]["complexity"] == 3  # 1 + ExceptHandler + If（列表推导的 if 不额外计）
    assert metrics["with_nested_callable"]["nesting"] == 0  # 嵌套函数单独计量
    assert metrics["with_nested_callable.inner"]["complexity"] == 2


def test_measure_source_handles_async_and_match():
    source = "async def f(x):\n    async for i in x:\n        if i:\n            return i\n"
    m = cm.measure_source(source, "a.py")[0]
    assert m["complexity"] == 3 and m["nesting"] == 2
    match_src = "def g(x):\n    match x:\n        case 1:\n            return 1\n    return 0\n"
    g = cm.measure_source(match_src, "g.py")[0]
    assert g["complexity"] >= 2 and g["nesting"] == 1


def test_measure_source_raises_on_syntax_error():
    try:
        cm.measure_source("def broken(:\n", "bad.py")
    except SyntaxError:
        return
    raise AssertionError("应抛 SyntaxError")


def test_measure_paths_skips_unreadable_and_sorts_by_complexity(tmp_path):
    (tmp_path / "a.py").write_text("def low():\n    return 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text(
        "def high(x):\n    if x:\n        if x > 1:\n            return 2\n    return 0\n",
        encoding="utf-8")
    results = cm.measure_paths([str(tmp_path)])
    assert [m["qualname"] for m in results] == ["high", "low"]
    assert results[0]["complexity"] > results[1]["complexity"]


def test_diff_metrics_reports_added_removed_worsened_improved():
    old = [
        {"file": "a.py", "qualname": "f", "line": 1, "end_line": 10, "span": 10,
         "complexity": 3, "nesting": 1},
        {"file": "a.py", "qualname": "g", "line": 20, "end_line": 30, "span": 11,
         "complexity": 5, "nesting": 2},
        {"file": "a.py", "qualname": "gone", "line": 40, "end_line": 42, "span": 3,
         "complexity": 1, "nesting": 0},
    ]
    new = [
        {"file": "a.py", "qualname": "f", "line": 1, "end_line": 12, "span": 12,
         "complexity": 4, "nesting": 1},
        {"file": "a.py", "qualname": "g", "line": 20, "end_line": 28, "span": 9,
         "complexity": 4, "nesting": 1},
        {"file": "a.py", "qualname": "fresh", "line": 50, "end_line": 55, "span": 6,
         "complexity": 2, "nesting": 1},
    ]
    diff = cm.diff_metrics(old, new)
    assert [m["qualname"] for m in diff["added"]] == ["fresh"]
    assert [m["qualname"] for m in diff["removed"]] == ["gone"]
    assert [w["key"] for w in diff["worsened"]] == ["a.py::f"]
    assert [w["key"] for w in diff["improved"]] == ["a.py::g"]


def test_resolve_range_defaults_to_head_parent():
    assert cm.resolve_range("main..HEAD") == ("main", "HEAD")
    assert cm.resolve_range("..HEAD") == ("HEAD", "HEAD")
    assert cm.resolve_range("HEAD~2") == ("HEAD~1", "HEAD~2")


def test_cli_json_output_on_real_repo(tmp_path):
    out = tmp_path / "metrics.json"
    assert cm.main(["backend/reports/service.py", "--json", str(out), "--top", "5"]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data and all({"complexity", "nesting", "span", "qualname"} <= set(m) for m in data)
    names = [m["qualname"] for m in data]
    assert "ReportService.compose" in names


def test_cli_compare_against_previous_commit(capsys):
    rc = cm.main(["--compare", "HEAD~1..HEAD", "backend", "--top", "3"])
    assert rc == 0
    assert "新增" in capsys.readouterr().out


def test_repo_hotspots_are_measured_with_plan_scale():
    metrics = {cm.key_of(m): m for m in cm.measure_paths(["backend"])}
    compose = metrics["backend/reports/service.py::ReportService.compose"]
    dedupe = metrics["backend/quant/factor_layers.py::deduplicate_factors"]
    strategy = metrics["backend/quant/strategies.py::build_signal_strategy"]
    assert compose["complexity"] >= 20 and compose["span"] >= 150
    assert dedupe["complexity"] >= 25 and dedupe["nesting"] >= 3
    assert strategy["complexity"] >= 30 and strategy["span"] >= 180
