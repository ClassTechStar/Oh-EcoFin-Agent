"""提交信息规范守护（深度优化 §10.4）：Conventional Commits + scope，行为变化正文三段。

用法（仓库根目录）：
    .venv/Scripts/python.exe scripts/verify_commit_message.py <信息文件>   # 校验一份提交信息（缺省或 - 读标准输入）
    .venv/Scripts/python.exe scripts/verify_commit_message.py --last 5    # 校验最近 5 个提交
    .venv/Scripts/python.exe scripts/verify_commit_message.py --range main..HEAD

规则（docs/optimization/TASKS.md §1「提交规范」）：
1. 标题 `type(scope): 摘要`——type 取 feat / fix / perf / refactor / docs / test / ci / chore / style / build，
   scope 取 backend / frontend / mobile / eval / mcp / docs / ci / release / test；摘要素一行、不以句号结尾；
2. 行为变化类提交（feat / fix / perf / refactor）的正文必须依次写「背景 / 解决手段 / 收益」三段，
   并带一行 `任务：<ID>（方案 §x）`，任务编号须已登记在 TASKS.md；
3. 其他类型可以不写正文；写了任务行则同样校验格式与编号；
4. 合并提交（Merge …）与回滚提交（Revert …）不校验；
5. 已推送、且早于本门禁启用的历史清理提交逐条登记在 GRANDFATHERED 内豁免并打印说明
   （已推送不可 rebase 改写）；豁免只能按具体哈希逐条登记，不得按作者/路径/时间整段放宽。

作 commit-msg 钩子使用时，Git 把信息文件的路径作为第一个参数传入，与上面的用法一致。
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASKS = ROOT / "docs" / "optimization" / "TASKS.md"
TYPES = ("feat", "fix", "perf", "refactor", "docs", "test", "ci", "chore", "style", "build")
#: 行为变化类：正文必须写三段并标注任务
BEHAVIOR_TYPES = ("feat", "fix", "perf", "refactor")
SCOPES = ("backend", "frontend", "mobile", "eval", "mcp", "docs", "ci", "release", "test")
BODY_PARTS = ("背景", "解决手段", "收益")
HEADER = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^()]*)\))?(?P<breaking>!)?: (?P<subject>.+)$")
TASK_LINE = re.compile(r"^任务：((?:R2-)?S(?:[0-8]|1[45])-T\d{2})（方案 §\d+(?:\.\d+)?）$")
SKIPPED_PREFIXES = ("Merge ", "Revert ")
#: 已推送、早于门禁启用的历史清理提交（哈希前缀 → 登记说明）。逐条登记，禁止整段免检。
GRANDFATHERED: dict[str, str] = {
    "4610ba1": "仓库所有者批量删除已归档产物，标题未按约定书写，历史已推送不可改写",
    "587bab9": "仓库所有者清理运行产物，同上",
}
TASK_EXAMPLE = "任务：S0-T01（方案 §9）"


def known_task_ids(text: str | None = None) -> set[str]:
    """TASKS.md 里登记过的任务编号（取 `#### <ID> …` 标题）。"""
    if text is None:
        try:
            text = TASKS.read_text(encoding="utf-8")
        except OSError:
            return set()
    return set(re.findall(r"^#### ((?:R2-)?S(?:[0-8]|1[45])-T\d{2}) ", text, re.M))


def check_body_parts(body: list[str]) -> list[str]:
    """正文三段：各有一行以「名称：」开头且内容非空，顺序为 背景 → 解决手段 → 收益。"""
    failures, positions = [], []
    for part in BODY_PARTS:
        index = next((i for i, line in enumerate(body) if line.startswith(f"{part}：")), None)
        if index is None:
            failures.append(f"正文缺「{part}」段：应有一行以「{part}：」开头")
        elif not body[index][len(part) + 1 :].strip():
            failures.append(f"正文「{part}」段内容为空")
        else:
            positions.append(index)
    if len(positions) == len(BODY_PARTS) and positions != sorted(positions):
        failures.append("正文三段顺序应为 背景 → 解决手段 → 收益")
    return failures


def check_task_line(body: list[str], task_ids: set[str] | None, *, required: bool) -> list[str]:
    """任务标注：至多一行 `任务：<ID>（方案 §x）`，编号须已登记；required 时缺行即失败。"""
    found = [line for line in body if line.startswith("任务：")]
    if not found:
        return [f"正文缺任务标注：应有一行「{TASK_EXAMPLE}」"] if required else []
    if len(found) > 1:
        return [f"任务标注只能有一行，现有 {len(found)} 行"]
    match = TASK_LINE.match(found[0])
    if not match:
        return [f"任务标注格式不符（应为「{TASK_EXAMPLE}」）：{found[0]}"]
    if match.group(1) not in (task_ids if task_ids is not None else known_task_ids()):
        return [f"任务编号「{match.group(1)}」未登记在 docs/optimization/TASKS.md"]
    return []


def check_message(text: str, task_ids: set[str] | None = None) -> list[str]:
    """校验一份提交信息，返回失败说明（空列表 = 通过）；task_ids 留空时读取 TASKS.md。"""
    lines = text.replace("\r\n", "\n").strip("\n").split("\n")
    header = lines[0].strip()
    if header.startswith(SKIPPED_PREFIXES):
        return []
    match = HEADER.match(header)
    if not match:
        return [f"标题不符合「type(scope): 摘要」：{header}"]
    kind, scope, subject = match["type"], match["scope"], match["subject"].strip()
    failures = []
    if kind not in TYPES:
        failures.append(f"type「{kind}」不在约定范围（{' / '.join(TYPES)}）")
    if scope is None:
        failures.append(f"缺 scope：应写成「{kind}(<scope>): …」，scope 取 {' / '.join(SCOPES)}")
    elif scope not in SCOPES:
        failures.append(f"scope「{scope}」不在约定范围（{' / '.join(SCOPES)}）")
    if not subject:
        failures.append("摘要为空")
    elif subject.endswith("。"):
        failures.append("摘要不以句号结尾")
    if len(lines) > 1 and lines[1].strip():
        failures.append("标题与正文之间须空一行")
    body = lines[1:]
    if kind in BEHAVIOR_TYPES:
        failures += check_body_parts(body)
        failures += check_task_line(body, task_ids, required=True)
    else:
        failures += check_task_line(body, task_ids, required=False)
    return failures


def commit_messages(revisions: list[str], repo: Path | None = None) -> list[tuple[str, str]]:
    """取一段提交的 (短哈希, 提交信息)，按新到旧；revisions 为 git log 的版本参数。"""
    result = subprocess.run(
        ["git", "log", "-z", "--format=%h%x00%B", *revisions],
        cwd=str(ROOT if repo is None else repo),
        capture_output=True,
        check=True,
        encoding="utf-8",
    )
    fields = result.stdout.split("\0")
    return list(zip(fields[0::2], fields[1::2], strict=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="提交信息规范守护（Conventional Commits + scope + 三段式正文）")
    parser.add_argument("path", nargs="?", help="提交信息文件；缺省或 - 表示标准输入")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--last", type=int, metavar="N", help="校验最近 N 个提交")
    group.add_argument("--range", dest="rev_range", metavar="A..B", help="校验一段提交（git log 的版本范围）")
    args = parser.parse_args(argv)
    if args.last is not None:
        revisions: list[str] | None = [f"-{args.last}"]
    elif args.rev_range:
        revisions = [args.rev_range]
    else:
        revisions = None
    if revisions is None:
        text = sys.stdin.read() if args.path in (None, "-") else Path(args.path).read_text("utf-8")
        checked = [("提交信息", check_message(text))]
    else:
        checked = []
        for sha, body in commit_messages(revisions):
            name = f"{sha} {body.splitlines()[0] if body.strip() else ''}"
            matched = next((p for p in GRANDFATHERED if sha.startswith(p)), None)
            if matched is not None:
                print(f"[SKIP] {name} —— 已登记历史豁免：{GRANDFATHERED[matched]}")
                continue
            checked.append((name, check_message(body)))
    failed = [(name, failures) for name, failures in checked if failures]
    for name, failures in failed:
        print(f"[FAIL] {name}")
        print("\n".join(f"       - {failure}" for failure in failures))
    print("结论: " + ("通过" if not failed else f"{len(failed)} 份提交信息未通过"))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
