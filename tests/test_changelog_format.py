"""CHANGELOG「未发布」条目四要素守护（深度优化 §11.1）：解析、校验，以及对真实文件的检查。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from scripts import verify_changelog as changelog

ROOT = Path(__file__).resolve().parent.parent
#: 方案 §11.1 的示例：默认值写在标题括注
PLAN_EXAMPLE = (
    "- **同花顺兜底**（默认关，设置页开）：`get_quote` 本地缺标的时定向行情，结果标注实际来源。\n"
    "  迁移：无数据迁移；回滚：关闭开关即可；平台：三端。"
)
#: 四个字段都写在正文的形式
FIELD_FORM = (
    "- **三端能力矩阵**：`GET /api/capabilities` 返回六项能力 × 三端。\n"
    "  默认：接口始终可用；迁移：无数据迁移；回滚：移除接口即可；平台：三端。"
)
BARE_ENTRY = "- **裸条目**：只有描述，没有字段。"


def unreleased(*entries: str) -> str:
    """拼一份「未发布」段含给定条目、其后紧跟一个已归档版本的 CHANGELOG 文本。"""
    body = "\n".join(entries)
    return (
        "# 变更日志\n\n## 未发布\n\n" + body + "\n\n## 1.1.6（2026-12-07）\n\n- **旧条目**：没有四要素。\n"
    )


def drop_field(entry: str, label: str) -> str:
    """从条目里删掉某个字段（连同它的内容与结尾标点）。"""
    return re.sub(rf"{label}：[^；。]*[；。]", "", entry)


# ---------- 真实文件 ----------


def test_real_unreleased_entries_carry_four_elements():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert changelog.check_changelog(text) == []
    assert len(changelog.split_entries(changelog.unreleased_section(text))) >= 1


def test_changelog_header_states_the_rule():
    header = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8").split("\n## ", 1)[0]
    assert "四要素" in header and "test_changelog_format" in header
    for label in changelog.FIELDS:
        assert f"{label}：" in header


def test_readme_release_checklist_points_to_the_rule():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    checklist = readme.split("### 3) 发布清单", 1)[1].split("**答辩离线兜底", 1)[0]
    assert "test_changelog_format" in checklist
    for label in changelog.FIELDS:
        assert label in checklist


# ---------- 单个条目 ----------


@pytest.mark.parametrize("entry", [PLAN_EXAMPLE, FIELD_FORM])
def test_complete_entry_passes(entry):
    assert changelog.check_entry(entry) == []


@pytest.mark.parametrize("label", ["默认", "迁移", "回滚", "平台"])
def test_missing_field_fails(label):
    failures = changelog.check_entry(drop_field(FIELD_FORM, label))
    assert len(failures) == 1 and f"「{label}」" in failures[0]


def test_empty_field_value_fails():
    entry = "- **标题**：描述。\n  默认：无新增开关；迁移：；回滚：移除接口即可；平台：三端。"
    failures = changelog.check_entry(entry)
    assert failures == ["缺「迁移」字段，或内容为空"]


def test_platform_must_name_an_end():
    failures = changelog.check_entry(FIELD_FORM.replace("平台：三端", "平台：无"))
    assert len(failures) == 1 and failures[0].startswith("「平台」须写明适用的端")
    assert "Android" in failures[0] and "现为「无」" in failures[0]


def test_half_width_colon_and_parentheses_accepted():
    entry = "- **同花顺兜底**(默认关):描述。\n  迁移:无;回滚:关闭即可;平台:仅 Android。"
    assert changelog.check_entry(entry) == []


def test_platform_values_in_use_are_accepted():
    for platform in ("三端", "仅 Windows 桌面", "浏览器、桌面", "仅 Android", "仅桌面（Node 演示版）"):
        entry = FIELD_FORM.replace("平台：三端", f"平台：{platform}")
        assert changelog.check_entry(entry) == [], platform


# ---------- 分段与条目切分 ----------


def test_archived_versions_are_not_checked():
    assert changelog.check_changelog(unreleased(PLAN_EXAMPLE)) == []


def test_failure_names_the_entry_title():
    failures = changelog.check_changelog(unreleased(PLAN_EXAMPLE, BARE_ENTRY))
    assert len(failures) == 4
    assert all(failure.startswith("「裸条目」") for failure in failures)


def test_subsections_inside_unreleased_are_still_checked():
    text = (
        "## 未发布\n\n### 安全\n\n" + BARE_ENTRY + "\n\n### 性能\n\n" + PLAN_EXAMPLE + "\n\n## 1.0.0\n"
    )
    assert len(changelog.check_changelog(text)) == 4


def test_empty_or_missing_unreleased_section_passes():
    archived_only = "## 未发布\n\n## 1.0.0（2026-01-01）\n\n- **旧条目**：没有四要素。\n"
    assert changelog.check_changelog(archived_only) == []
    assert changelog.check_changelog("# 变更日志\n\n## 1.0.0\n\n- **旧条目**：没有四要素。\n") == []


def test_split_entries_keeps_continuation_lines_and_skips_headings():
    section = "引言行\n\n" + PLAN_EXAMPLE + "\n\n" + FIELD_FORM + "\n\n### 小节标题\n\n不是条目的段落\n"
    assert changelog.split_entries(section) == [PLAN_EXAMPLE, FIELD_FORM]


def test_crlf_is_tolerated():
    assert changelog.check_changelog(unreleased(FIELD_FORM).replace("\n", "\r\n")) == []


# ---------- 命令行 ----------


def test_main_passes_on_real_changelog(capsys):
    assert changelog.main([]) == 0
    assert "结论: 通过" in capsys.readouterr().out


def test_main_reports_failures_with_nonzero_exit(tmp_path, capsys):
    path = tmp_path / "CHANGELOG.md"
    path.write_text(unreleased(BARE_ENTRY), encoding="utf-8")
    assert changelog.main([str(path)]) == 1
    out = capsys.readouterr().out
    assert out.count("[FAIL]") == 4 and "「裸条目」" in out and "4 处未写全四要素" in out


# ---------- 结构化解析（发布页生成器复用） ----------


def test_parse_entry_splits_title_summary_and_fields():
    parsed = changelog.parse_entry(FIELD_FORM)
    assert parsed.title == "三端能力矩阵"
    assert parsed.summary == "`GET /api/capabilities` 返回六项能力 × 三端。"
    assert parsed.fields == {
        "默认": "接口始终可用", "迁移": "无数据迁移", "回滚": "移除接口即可", "平台": "三端",
    }


def test_parse_entry_takes_default_from_title_parenthetical():
    parsed = changelog.parse_entry(PLAN_EXAMPLE)
    assert parsed.title == "同花顺兜底"
    assert parsed.summary == "`get_quote` 本地缺标的时定向行情，结果标注实际来源。"
    assert parsed.fields == {
        "迁移": "无数据迁移", "回滚": "关闭开关即可", "平台": "三端", "默认": "默认关，设置页开",
    }


def test_parse_entry_keeps_first_sentence_and_joins_wrapped_line():
    raw = (
        "- **长条目**：第一句跨行\n  写完。第二句不进摘要。\n"
        "  默认：开；迁移：无；回滚：关掉即可；平台：仅桌面。"
    )
    parsed = changelog.parse_entry(raw)
    assert parsed.title == "长条目"
    assert parsed.summary == "第一句跨行写完。"


def test_parse_entry_without_bold_title_still_yields_summary_and_fields():
    parsed = changelog.parse_entry("- 纯文本条目：描述文字。\n  默认：无；迁移：无；回滚：无；平台：三端。")
    assert set(parsed.fields) == set(changelog.FIELDS)
    assert parsed.summary == "纯文本条目：描述文字。"


def test_version_section_matches_heading_exactly():
    text = "## 1.1.6（2026-12-07）\n\n- **a**：x\n\n## 1.1.60（2026-12-08）\n\n- **b**：y\n"
    assert changelog.version_section(text, "## 1.1.6") == "\n- **a**：x\n"
    assert changelog.version_section(text, "## 1.1.7") == ""


def test_version_entries_prefers_unreleased_then_archived():
    both = unreleased(PLAN_EXAMPLE, FIELD_FORM)
    assert [e.title for e in changelog.version_entries(both, "1.1.6")] == ["同花顺兜底", "三端能力矩阵"]
    archived = "## 未发布\n\n## 1.1.6（2026-12-07）\n\n" + PLAN_EXAMPLE + "\n"
    assert [e.title for e in changelog.version_entries(archived, "1.1.6")] == ["同花顺兜底"]
    assert changelog.version_entries("## 未发布\n\n## 1.1.5\n\n" + PLAN_EXAMPLE + "\n", "1.1.6") == []
