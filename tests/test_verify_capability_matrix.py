"""三端能力矩阵门禁脚本（深度优化 §9）：纯函数对拍 + 真实 README / 应用上的集成校验。"""

from __future__ import annotations

from backend import capabilities as caps
from scripts import verify_capability_matrix as gate

NAMES = ["矩阵 vs 运行时解析", "README 能力表", "实现与装配"]


# ---------- 渲染 ----------

def test_render_table_matches_declared_matrix():
    lines = gate.render_table().splitlines()
    assert lines[0] == gate.HEADER and lines[1] == gate.SEPARATOR
    assert len(lines) == 2 + len(caps.CAPABILITIES)
    assert "| 应用内更新 | 跳转 Release | 下载+校验+覆盖安装 | 下载+校验+系统安装器 |" in lines
    assert "| LLM 智能体 | 需 Key | 需 Key | 需 Key（冷启动后） |" in lines


# ---------- 1. 矩阵 vs 解析 ----------

def test_compare_resolution_passes_for_product_form_runtimes():
    assert gate.compare_resolution() == []


def test_compare_resolution_detects_drift_in_every_end(monkeypatch):
    real = caps.resolve

    def drifting(end, runtime):
        resolved = real(end, runtime)
        resolved[caps.DEMO_CASSETTE] = caps.CapabilityCell(caps.NO)
        return resolved

    monkeypatch.setattr(caps, "resolve", drifting)
    failures = gate.compare_resolution()
    assert len(failures) == len(caps.ENDS)
    assert all("DEMO 卡带" in f and "声明 ✓" in f and "解析 ✗" in f for f in failures)


# ---------- 2. README ----------

def test_compare_readme_passes_on_real_readme():
    assert gate.compare_readme(gate.README.read_text(encoding="utf-8")) == []


def test_compare_readme_detects_tampered_cell():
    text = gate.README.read_text(encoding="utf-8").replace(
        "| MCP stdio | ✗ | ✓ | ✗ |", "| MCP stdio | ✗ | ✗ | ✗ |")
    failures = gate.compare_readme(text)
    assert len(failures) == 1 and "MCP stdio" in failures[0]


def test_compare_readme_requires_markers():
    failures = gate.compare_readme("# 没有能力表的 README\n")
    assert len(failures) == 1 and "缺少能力表标记" in failures[0]


def test_compare_readme_detects_missing_row():
    text = gate.README.read_text(encoding="utf-8").replace(
        "| Windows 凭据管理器 | ✗ | ✓ | ✗ |\n", "")
    failures = gate.compare_readme(text)
    assert failures and "行数" in failures[-1]


def test_write_readme_block_replaces_in_place_and_is_idempotent():
    text = ("# 标题\n\n## 三端能力矩阵\n\n前言\n\n"
            f"{gate.BEGIN}\n旧表\n{gate.END}\n\n后记\n")
    written = gate.write_readme_block(text)
    assert gate.compare_readme(written) == []
    assert written.startswith("# 标题") and "前言" in written and written.endswith("后记\n")
    assert gate.write_readme_block(written) == written


def test_write_readme_block_appends_when_markers_missing():
    appended = gate.write_readme_block("# 只有标题\n")
    assert appended.startswith("# 只有标题\n")
    assert gate.compare_readme(appended) == []


# ---------- 3. 装配对拍 ----------

def test_compare_assembly_passes_with_real_routes(tmp_path):
    routes = gate.app_routes(gate.hermetic_settings(str(tmp_path)))
    assert {("GET", "/api/capabilities"), ("GET", "/api/health")} <= routes
    assert gate.compare_assembly(routes) == []


def test_hermetic_settings_keep_data_out_of_repo(tmp_path):
    s = gate.hermetic_settings(str(tmp_path))
    assert str(tmp_path) in s.db_path
    assert str(tmp_path) in s.cassette_dir and str(tmp_path) in s.catalog.dir
    assert str(tmp_path) in s.datasets.dir and str(tmp_path) in s.reports.dir
    assert s.app.demo_mode is True


def test_compare_assembly_reports_missing_routes():
    failures = gate.compare_assembly(set())
    assert len(failures) == 1 and "应用内更新" in failures[0]
    assert "('POST', '/api/update/apply')" in failures[0]


def test_compare_assembly_reports_missing_implementation(monkeypatch):
    def boom():
        raise ImportError("模块不存在")

    monkeypatch.setitem(gate.IMPLEMENTATION_EVIDENCE, "ghost", ("幽灵能力", boom))
    failures = gate.compare_assembly(set())
    assert any("幽灵能力" in f and "ImportError" in f for f in failures)


# ---------- 集成 ----------

def test_run_passes_on_current_tree():
    results, passed = gate.run()
    assert passed is True
    assert [name for name, _, _ in results] == NAMES


def test_run_reports_unreadable_readme_as_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "README", tmp_path / "missing.md")
    results, passed = gate.run()
    assert passed is False
    readme_row = next(row for row in results if row[0] == "README 能力表")
    assert readme_row[1] == gate.FAIL and "无法读取" in readme_row[2]


def test_main_write_generates_table_then_passes(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(gate, "README", tmp_path / "README.md")
    gate.README.write_text("# README\n", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["verify_capability_matrix", "--write"])
    assert gate.main() == 0
    assert gate.compare_readme(gate.README.read_text(encoding="utf-8")) == []
    out = capsys.readouterr().out
    assert out.count("[PASS]") == 3 and "结论: 通过" in out
