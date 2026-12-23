"""提交信息规范守护（深度优化 §10.4）：标题格式、三段式正文、任务标注，以及对分支提交的自检。"""

from __future__ import annotations

import io
import re
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import verify_commit_message as guard

IDS = {"S0-T01"}
VALID = (
    "feat(backend): 新增只读接口\n"
    "\n"
    "背景：此前没有统一来源。\n"
    "解决手段：新增模块并接入路由。\n"
    "收益：三端共用一份事实。\n"
    "\n"
    "任务：S0-T01（方案 §9）\n"
)
UNREGISTERED = "任务编号「S0-T99」未登记在 docs/optimization/TASKS.md"


def bare(kind: str, scope: str, subject: str = "摘要") -> str:
    """只有标题的一行提交信息。"""
    return f"{kind}({scope}): {subject}\n"


# ---------- 合规信息 ----------


def test_valid_behavior_commit_passes():
    assert guard.check_message(VALID, IDS) == []


@pytest.mark.parametrize("kind", guard.BEHAVIOR_TYPES)
def test_every_behavior_type_needs_three_parts_and_task_line(kind):
    failures = guard.check_message(bare(kind, "backend"), IDS)
    assert [f for f in failures if f.startswith("正文缺「")] == [
        f"正文缺「{part}」段：应有一行以「{part}：」开头" for part in guard.BODY_PARTS
    ]
    assert "正文缺任务标注：应有一行「任务：S0-T01（方案 §9）」" in failures


@pytest.mark.parametrize("scope", guard.SCOPES)
def test_every_agreed_scope_is_accepted(scope):
    assert guard.check_message(bare("docs", scope), IDS) == []


def test_breaking_change_marker_is_allowed():
    assert guard.check_message(VALID.replace("feat(backend):", "feat(backend)!:"), IDS) == []


@pytest.mark.parametrize("header", ["Merge branch 'x' into main", 'Revert "feat(backend): 旧提交"'])
def test_merge_and_revert_commits_are_not_checked(header):
    assert guard.check_message(header + "\n\n随便写的正文\n", IDS) == []


def test_non_behavior_commit_may_omit_body_and_task_line():
    assert guard.check_message(bare("chore", "release", "版本号升至 1.2.0"), IDS) == []


def test_crlf_message_is_tolerated():
    assert guard.check_message(VALID.replace("\n", "\r\n"), IDS) == []


# ---------- 标题 ----------


@pytest.mark.parametrize(
    ("scope", "needle"),
    [
        (None, "缺 scope：应写成「feat(<scope>): …」"),
        ("memory", "scope「memory」不在约定范围"),
        ("Backend", "scope「Backend」不在约定范围"),
        ("", "scope「」不在约定范围"),
    ],
)
def test_missing_or_unknown_scope_fails(scope, needle):
    header = "feat: 摘要" if scope is None else f"feat({scope}): 摘要"
    assert needle in "\n".join(guard.check_message(header + "\n", IDS))


def test_scope_hint_lists_every_agreed_scope():
    (failure,) = [f for f in guard.check_message("fix(memory): 摘要\n", IDS) if "scope「memory」" in f]
    assert all(scope in failure for scope in guard.SCOPES)


@pytest.mark.parametrize(
    ("header", "needle"),
    [
        ("Feat(backend): 摘要", "标题不符合「type(scope): 摘要」"),
        ("feature(backend): 摘要", "type「feature」不在约定范围"),
        ("feat(backend) 摘要", "标题不符合"),
        ("feat(backend): 摘要。", "摘要不以句号结尾"),
        ("feat(backend):", "标题不符合"),
    ],
)
def test_malformed_header_fails(header, needle):
    assert needle in "\n".join(guard.check_message(header + "\n", IDS))


def test_blank_line_is_required_between_header_and_body():
    text = "feat(backend): 摘要\n背景：x\n解决手段：y\n收益：z\n\n任务：S0-T01（方案 §9）\n"
    assert guard.check_message(text, IDS) == ["标题与正文之间须空一行"]


# ---------- 三段式正文 ----------


@pytest.mark.parametrize("part", guard.BODY_PARTS)
def test_missing_body_part_fails(part):
    line = next(line for line in VALID.splitlines() if line.startswith(f"{part}："))
    failures = guard.check_message(VALID.replace(line + "\n", ""), IDS)
    assert failures == [f"正文缺「{part}」段：应有一行以「{part}：」开头"]


@pytest.mark.parametrize("part", guard.BODY_PARTS)
def test_empty_body_part_fails(part):
    emptied = re.sub(rf"^{part}：.*$", f"{part}：", VALID, flags=re.M)
    assert guard.check_message(emptied, IDS) == [f"正文「{part}」段内容为空"]


def test_body_parts_in_wrong_order_fail():
    swapped = VALID.replace("解决手段：新增模块并接入路由。", "收益：新增模块并接入路由。")
    swapped = swapped.replace("收益：三端共用一份事实。", "解决手段：三端共用一份事实。")
    assert guard.check_message(swapped, IDS) == ["正文三段顺序应为 背景 → 解决手段 → 收益"]


# ---------- 任务标注 ----------


def test_behavior_commit_requires_task_line():
    without_task = VALID.split("\n\n任务：")[0] + "\n"
    assert guard.check_message(without_task, IDS) == ["正文缺任务标注：应有一行「任务：S0-T01（方案 §9）」"]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("任务：S0-T1（方案 §9）", "任务标注格式不符"),
        ("任务：S0-T01", "任务标注格式不符"),
        ("任务：s0-t01（方案 §9）", "任务标注格式不符"),
        ("任务：S0-T99（方案 §9）", UNREGISTERED),
    ],
)
def test_malformed_or_unregistered_task_line_fails(line, expected):
    (failure,) = guard.check_message(VALID.replace("任务：S0-T01（方案 §9）", line), IDS)
    assert failure.startswith(expected)


def test_two_task_lines_fail():
    assert guard.check_message(VALID + "任务：S0-T01（方案 §9）\n", IDS) == ["任务标注只能有一行，现有 2 行"]


def test_other_types_validate_task_line_when_present():
    assert guard.check_message("docs(docs): 改文档\n\n任务：S0-T99（方案 §9）\n", IDS) == [UNREGISTERED]


@pytest.mark.parametrize(("task_id", "section"), [
    ("R2-S1-T03", "6.2"), ("R2-S6-T02", "11"), ("R2-S8-T03", "13"), ("R2-S14-T04", "14"),
    ("R2-S15-T01", "15"),
])
def test_round2_task_namespace_is_accepted_when_registered(task_id, section):
    body = VALID.replace("S0-T01（方案 §9）", f"{task_id}（方案 §{section}）")
    assert guard.check_message(body, {"S0-T01", task_id}) == []


@pytest.mark.parametrize("task_id", ["R2-S9-T01", "S6-T1", "R2-S14-T1"])
def test_round2_task_namespace_still_rejects_unknown_or_malformed_ids(task_id):
    body = VALID.replace("S0-T01（方案 §9）", f"{task_id}（方案 §9）")
    assert guard.check_message(body, IDS)


def test_known_task_ids_reads_ledger_headings():
    text = "#### S1-T02 标题\n- 状态 ☐ 未开始\n#### 别的标题\n### 不是任务\n"
    assert guard.known_task_ids(text) == {"S1-T02"}


def test_real_ledger_is_used_by_default():
    assert "S0-T05" in guard.known_task_ids()
    assert guard.check_message(VALID) == []
    assert guard.check_message(VALID.replace("S0-T01", "S0-T99")) == [UNREGISTERED]


# ---------- 命令行 ----------


def test_main_reads_a_message_file(tmp_path, capsys):
    path = tmp_path / "COMMIT_EDITMSG"
    path.write_text("feat(memory): 摘要\n", encoding="utf-8")
    assert guard.main([str(path)]) == 1
    out = capsys.readouterr().out
    assert "[FAIL] 提交信息" in out and "- scope「memory」不在约定范围" in out
    assert "1 份提交信息未通过" in out


def test_main_reads_stdin(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(VALID))
    assert guard.main([]) == 0
    assert capsys.readouterr().out == "结论: 通过\n"


def test_last_and_range_are_exclusive(capsys):
    with pytest.raises(SystemExit) as excinfo:
        guard.main(["--last", "3", "--range", "main..HEAD"])
    assert excinfo.value.code == 2


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=repo, check=True, capture_output=True,
    )


def make_repo(tmp_path: Path) -> Path:
    """临时仓库：旧提交不合规，新提交合规。"""
    git(tmp_path, "init", "-q")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "docs(memory): 坏提交\n")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", VALID)
    return tmp_path


def test_commit_messages_returns_newest_first(tmp_path):
    messages = guard.commit_messages(["-2"], repo=make_repo(tmp_path))
    assert [body.splitlines()[0] for _, body in messages] == [
        "feat(backend): 新增只读接口", "docs(memory): 坏提交",
    ]
    assert all(len(sha) >= 7 for sha, _ in messages)


def test_main_exit_code_reflects_the_checked_range(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(guard, "ROOT", make_repo(tmp_path))
    assert guard.main(["--range", "HEAD~1..HEAD"]) == 0
    assert capsys.readouterr().out == "结论: 通过\n"
    assert guard.main(["--last", "2"]) == 1
    out = capsys.readouterr().out
    assert "[FAIL]" in out and "docs(memory): 坏提交" in out and "scope「memory」不在约定范围" in out
    assert "1 份提交信息未通过" in out


def test_hook_rejects_bad_commits_and_admits_good_ones(tmp_path):
    """按 TASKS.md 写的钩子装进临时仓库：不合规的提交被拒绝，合规的通过。"""
    repo = tmp_path
    git(repo, "init", "-q")
    hook = repo / ".git" / "hooks" / "commit-msg"
    hook.write_text(
        f'#!/bin/sh\n"{sys.executable}" "{Path(guard.__file__).resolve()}" "$1"\n',
        encoding="utf-8", newline="\n",
    )
    hook.chmod(0o755)
    with pytest.raises(subprocess.CalledProcessError):
        git(repo, "commit", "-q", "--allow-empty", "-m", "docs(memory): 坏提交\n")
    git(repo, "commit", "-q", "--allow-empty", "-m", VALID)


def test_task_commits_on_this_branch_pass_self_check():
    """本分支上带任务标注的提交（即本次优化工作的提交）都必须合规；没有本地 main（如 CI 浅克隆）时跳过。"""
    resolvable = subprocess.run(
        ["git", "rev-parse", "--verify", "-q", "main"], capture_output=True
    ).returncode == 0
    if not resolvable:
        pytest.skip("本地没有 main 分支，无法界定本分支独有的提交")
    tagged = [
        (sha, body)
        for sha, body in guard.commit_messages(["main..HEAD"])
        if any(line.startswith("任务：") for line in body.splitlines())
    ]
    if not tagged:
        pytest.skip("当前分支没有相对 main 的新提交")
    failures = {sha: guard.check_message(body) for sha, body in tagged}
    assert {sha: items for sha, items in failures.items() if items} == {}
