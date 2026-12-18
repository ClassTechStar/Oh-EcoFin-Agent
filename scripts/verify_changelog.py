"""CHANGELOG「未发布」条目四要素守护（深度优化 §11.1）。

用法：
    .venv/Scripts/python.exe scripts/verify_changelog.py [CHANGELOG.md]

「未发布」段内的每个条目都要写全四要素——默认（标题括注「（默认…）」或正文字段）、迁移、
回滚、平台；字段写成「名称：内容」，以「；」分隔。已归档版本不校验。
`tests/test_changelog_format.py` 用这里的解析与校验守护真实文件；解析函数供发布页
生成器复用（发布页从「未发布」生成，不手抄）。
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
FIELDS = ("默认", "迁移", "回滚", "平台")
#: 「平台」字段须点名的端或运行形态
PLATFORM_WORDS = ("三端", "浏览器", "桌面", "Windows", "Android", "Node", "后端", "MCP")


def unreleased_section(text: str) -> str:
    """取「## 未发布」到下一个二级标题之间的内容；没有这一段返回空串。"""
    lines = text.replace("\r\n", "\n").split("\n")
    start = next((i for i, line in enumerate(lines) if line.startswith("## 未发布")), None)
    if start is None:
        return ""
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start + 1 : end])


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


def field_value(entry: str, label: str) -> str:
    """取条目里「label：内容」的内容（到「；」「。」或换行为止），取第一个非空的；没有则返回空串。"""
    found = re.findall(rf"{label}\s*[：:]\s*([^；;。\n]*)", entry)
    return next((value.strip() for value in found if value.strip()), "")


def entry_title(entry: str) -> str:
    """条目标题：加粗文字；没有加粗时取首行前若干字。"""
    first = entry.split("\n", 1)[0].lstrip("- ").strip()
    bold = re.match(r"\*\*(.+?)\*\*", first)
    return bold.group(1) if bold else first[:24]


def check_entry(entry: str) -> list[str]:
    """校验单个条目的四要素，返回失败说明（空列表 = 通过）。"""
    values = {field: field_value(entry, field) for field in FIELDS}
    failures = []
    if not values["默认"] and not re.search(r"[（(]默认", entry):
        failures.append("缺「默认」：写成标题括注「（默认…）」或正文字段「默认：…」")
    for field in ("迁移", "回滚"):
        if not values[field]:
            failures.append(f"缺「{field}」字段，或内容为空")
    if not any(word in values["平台"] for word in PLATFORM_WORDS):
        failures.append(f"「平台」须写明适用的端（{' / '.join(PLATFORM_WORDS)}），现为「{values['平台']}」")
    return failures


def check_changelog(text: str) -> list[str]:
    """校验「未发布」段的全部条目，返回带条目标题的失败说明（空列表 = 通过）。"""
    failures = []
    for entry in split_entries(unreleased_section(text)):
        failures += [f"「{entry_title(entry)}」{failure}" for failure in check_entry(entry)]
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
