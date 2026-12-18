"""CHANGELOG「未发布」条目四要素守护（深度优化 §11.1）。

用法：
    .venv/Scripts/python.exe scripts/verify_changelog.py [CHANGELOG.md]

「未发布」段内的每个条目都要写全四要素——默认（标题括注「（默认…）」或正文字段）、迁移、
回滚、平台；字段写成「名称：内容」，以「；」分隔。已归档版本不校验。
`tests/test_changelog_format.py` 用这里的解析与校验守护真实文件；`scripts/gen_release_notes.py`
用这里的解析函数从 CHANGELOG 生成发布页（不手抄）。
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
FIELDS = ("默认", "迁移", "回滚", "平台")
#: 「平台」字段须点名的端或运行形态
PLATFORM_WORDS = ("三端", "浏览器", "桌面", "Windows", "Android", "Node", "后端", "MCP")
UNRELEASED_HEADING = "## 未发布"
#: 一条要素语句：以「；」分隔的「名称：内容」，内容到下一个分隔符或句号为止
FIELD_STATEMENT = re.compile(r"[；;]?\s*(默认|迁移|回滚|平台)\s*[：:]\s*([^；;。\n]*)[；;。]?")


@dataclass(frozen=True)
class Entry:
    """一条 CHANGELOG 条目：标题、摘要（去掉四要素后的第一句）与已写的要素。"""

    title: str
    summary: str
    fields: dict[str, str] = field(default_factory=dict)


def version_section(text: str, heading: str) -> str:
    """取某个二级标题（可带「（日期）」）到下一个二级标题之间的内容；没有返回空串。"""
    lines = text.replace("\r\n", "\n").split("\n")
    start = next(
        (i for i, line in enumerate(lines) if line == heading or line.startswith(f"{heading}（")), None
    )
    if start is None:
        return ""
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start + 1 : end])


def unreleased_section(text: str) -> str:
    return version_section(text, UNRELEASED_HEADING)


def split_entries(section: str) -> list[str]:
    """把一段 CHANGELOG 切成顶层条目：行首「- 」起一条，其后的缩进行归入该条目，标题行结束上一条。"""
    entries: list[str] = []
    current: list[str] = []

    def flush() -> None:
        if current:
            entries.append("\n".join(current))
            current.clear()

    for line in section.split("\n"):
        if line.startswith("#"):
            flush()
        elif line.startswith("- "):
            flush()
            current.append(line)
        elif current and line.strip():
            current.append(line)
    flush()
    return entries


def entry_fields(raw: str) -> dict[str, str]:
    """取条目里已写的要素：名称 → 第一个非空内容；没写的要素不在结果里。"""
    fields: dict[str, str] = {}
    for match in FIELD_STATEMENT.finditer(raw):
        if match.group(2).strip():
            fields.setdefault(match.group(1), match.group(2).strip())
    return fields


def entry_title(raw: str) -> str:
    """条目标题：加粗文字；没有加粗时取首行前若干字。"""
    first = raw.split("\n", 1)[0].lstrip("- ").strip()
    bold = re.match(r"\*\*(.+?)\*\*", first)
    return bold.group(1) if bold else first[:24]


def first_sentence(text: str) -> str:
    head, sep, _ = text.strip().partition("。")
    return head + sep if head else ""


def parse_entry(raw: str) -> Entry:
    """把原始条目拆成标题、摘要与要素；摘要 = 去掉四要素后的第一句，标题括注里的默认值计入要素。"""
    fields = entry_fields(raw)
    first, _, wrapped = FIELD_STATEMENT.sub("", raw).strip().partition("\n")
    bold = re.match(r"-\s*\*\*(.+?)\*\*", first)
    if not bold:
        plain = first.lstrip("- ").strip()
        return Entry(entry_title(raw), first_sentence(plain + wrapped), fields)
    rest = first[bold.end() :]
    paren = re.match(r"\s*[（(]([^）)]*)[）)]", rest)
    if paren:
        if paren.group(1).startswith("默认"):
            fields.setdefault("默认", paren.group(1))
        rest = rest[paren.end() :]
    return Entry(bold.group(1).strip(), first_sentence(rest.lstrip("：: ") + wrapped.strip()), fields)


def version_entries(text: str, version: str) -> list[Entry]:
    """某个版本的条目：优先读「未发布」；「未发布」为空（已归档）时读该版本的标题段。"""
    section = unreleased_section(text) or version_section(text, f"## {version}")
    return [parse_entry(raw) for raw in split_entries(section)]


def check_entry(raw: str) -> list[str]:
    """校验单个条目的四要素，返回失败说明（空列表 = 通过）。"""
    values = entry_fields(raw)
    failures = []
    if "默认" not in values and not re.search(r"[（(]默认", raw):
        failures.append("缺「默认」：写成标题括注「（默认…）」或正文字段「默认：…」")
    for name in ("迁移", "回滚"):
        if name not in values:
            failures.append(f"缺「{name}」字段，或内容为空")
    platform = values.get("平台", "")
    if not any(word in platform for word in PLATFORM_WORDS):
        failures.append(f"「平台」须写明适用的端（{' / '.join(PLATFORM_WORDS)}），现为「{platform}」")
    return failures


def check_changelog(text: str) -> list[str]:
    """校验「未发布」段的全部条目，返回带条目标题的失败说明（空列表 = 通过）。"""
    failures = []
    for raw in split_entries(unreleased_section(text)):
        failures += [f"「{entry_title(raw)}」{failure}" for failure in check_entry(raw)]
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CHANGELOG「未发布」条目四要素守护")
    parser.add_argument("path", nargs="?", default=str(CHANGELOG), help="CHANGELOG 路径（默认取仓库根目录）")
    args = parser.parse_args(argv)
    failures = check_changelog(Path(args.path).read_text(encoding="utf-8"))
    for failure in failures:
        print(f"[FAIL] {failure}")
    print("结论: " + ("通过" if not failures else f"{len(failures)} 处未写全四要素"))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
