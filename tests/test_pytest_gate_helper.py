"""run_pytest_gate 纯函数单测（不在 pytest 内嵌套调用 pytest）。"""

from __future__ import annotations

import json

import pytest

from scripts import run_pytest_gate as gate
from scripts.run_pytest_gate import prepare_isolated_env, summarize_junit


def test_summarize_junit_separates_skipped_from_failed(tmp_path):
    xml = """<testsuites><testsuite tests="4">
    <testcase classname="m" name="a" time="0.5" />
    <testcase classname="m" name="b" time="0.1"><failure message="bad">trace</failure></testcase>
    <testcase classname="m" name="c" time="0.2"><error message="err">trace</error></testcase>
    <testcase classname="m" name="d" time="0.3"><skipped message="no key">reason</skipped></testcase>
    </testsuite></testsuites>"""
    path = tmp_path / "junit.xml"
    path.write_text(xml, encoding="utf-8")
    out = summarize_junit(path)
    assert out["total_cases"] == 4
    assert out["counts"] == {"passed": 1, "failed": 1, "error": 1, "skipped": 1}
    assert len(out["failures"]) == 2
    assert all(f["kind"] != "skipped" for f in out["failures"])


def test_prepare_isolated_env_uses_fresh_short_system_paths(monkeypatch):
    calls = []
    real_mkdir = __import__("pathlib").Path.mkdir

    def fake_mkdir(self, *args, **kwargs):
        calls.append(self)
        return real_mkdir(self, *args, **kwargs)

    monkeypatch.setattr("pathlib.Path.mkdir", fake_mkdir)
    info = prepare_isolated_env("unit")
    assert info["run_dir"] in info["temp_subdir"]
    assert calls, "目录必须被创建"


def test_shard_files_partition_is_exact_and_disjoint():
    count = 7
    shards = [set(gate.shard_files(i, count)) for i in range(count)]
    for i in range(count):
        for j in range(i + 1, count):
            assert not (shards[i] & shards[j])
    union = set().union(*shards)
    expected = {p.relative_to(gate.ROOT).as_posix() for p in gate.ROOT.glob("tests/test_*.py")}
    assert union == expected and len(union) > 100
    with pytest.raises(ValueError):
        gate.shard_files(7, 7)


def _write_fake_shard(folder, idx: int, failed: int = 0):
    junit = folder / f"junit-shard-{idx:02d}.xml"
    fail_xml = '<testcase classname="m" name="bad"><failure message="x">t</failure></testcase>' if failed else ""
    junit.write_text(
        f'<testsuites><testsuite tests="{2 + failed}" failures="{failed}" errors="0" skipped="0" time="1.0">'
        f'<testcase classname="m" name="ok" time="0.5" />{fail_xml}'
        f'<testcase classname="m" name="skip" time="0"><skipped message="s" /></testcase>'
        f'</testsuite></testsuites>', encoding="utf-8")
    counts = {"passed": 1, "failed": failed, "error": 0, "skipped": 1}
    (folder / f"summary-shard-{idx:02d}.json").write_text(json.dumps({
        "module": "unit", "shard_index": idx, "returncode": 1 if failed else 0,
        "total_cases": 2 + failed, "counts": counts, "failures": [{"nodeid": "m::bad"}] if failed else [],
        "duration_seconds": 1.0, "environment": {}, "coverage": {"coverage_data_files": []},
        "junit_xml": str(junit),
    }), encoding="utf-8")


def test_merge_shards_validates_completeness_and_outcomes(monkeypatch, tmp_path):
    monkeypatch.setattr(gate, "_merge_coverage", lambda reports, out: {"percent_covered": 85.0})
    _write_fake_shard(tmp_path, 0)
    with pytest.raises(ValueError, match="分片不齐"):
        gate.merge_shards(tmp_path, 2, tmp_path / "merged.json")
    _write_fake_shard(tmp_path, 1)
    ok = gate.merge_shards(tmp_path, 2, tmp_path / "merged.json",
                           tmp_path / "cov.json", tmp_path / "merged.xml")
    assert ok["exit_ok"] is True and ok["total_cases"] == 4 and ok["counts"]["passed"] == 2
    import xml.etree.ElementTree as ET
    assert len(list(ET.parse(tmp_path / "merged.xml").getroot().iter("testcase"))) == 4

    (tmp_path / "summary-shard-01.json").unlink()
    _write_fake_shard(tmp_path, 1, failed=1)
    bad = gate.merge_shards(tmp_path, 2, tmp_path / "merged-bad.json")
    assert bad["exit_ok"] is False and bad["counts"]["failed"] == 1
