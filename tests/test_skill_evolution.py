"""30 金样技能演化、diff 审阅哈希门禁与版本回滚（第二轮方案 §10、§17）。"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.eval_skills import (
    DEFAULT_OUT_JSON,
    DEFAULT_OUT_MD,
    evaluate_skill_pair,
    load_cases,
    public_report,
    safe_prompt_path,
    sha256_text,
)
from scripts.manage_skill import (
    SkillApprovalError,
    approve_and_activate,
    create_review_package,
    init_index,
    load_index,
    rollback_version,
)

ROOT = Path(__file__).resolve().parent.parent


def _make_skill(tmp_path: Path, name: str = "skill") -> Path:
    src = ROOT / "skills" / "ohecofin"
    dst = tmp_path / name
    (dst / "prompts").mkdir(parents=True)
    for rel in ("prompts/v1.md", "prompts/v2_candidate.md", "eval_cases.json"):
        shutil.copy2(src / rel, dst / rel)
    init_index(skill_dir=dst)
    return dst


def _run_cli(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "scripts/manage_skill.py", *args],
                          cwd=ROOT, capture_output=True, text=True, timeout=60)


def _eval_cli(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "scripts/eval_skills.py", *args],
                          cwd=ROOT, capture_output=True, text=True, timeout=60)


# ---------- 评测确定性与三列指标 ----------


def test_eval_skills_two_runs_identical_and_30_cases_three_columns():
    sd = ROOT / "skills" / "ohecofin"
    r1 = evaluate_skill_pair(skill_dir=sd)
    r2 = evaluate_skill_pair(skill_dir=sd)
    assert public_report(r1) == public_report(r2) and r1["markdown"] == r2["markdown"]
    assert r1["n_cases"] == 30 and len(r1["baseline"]["items"]) == 30
    assert len(r1["candidate"]["items"]) == 30
    assert load_cases(sd / "eval_cases.json") and len(load_cases(sd / "eval_cases.json")) == 30
    assert r1["metrics_columns"] == ["accuracy", "citation_coverage", "token_cost_estimate"]

    for key in ("accuracy", "citation_coverage", "token_cost_estimate"):
        assert key in r1["baseline"] and key in r1["candidate"]
    md = r1["markdown"]
    for col in ("准确率 (accuracy)", "引用覆盖率 (citation_coverage)", "估算 token 成本"):
        assert col in md
    assert r1["candidate"]["accuracy"] > r1["baseline"]["accuracy"]
    assert r1["candidate"]["citation_coverage"] > r1["baseline"]["citation_coverage"]
    # token 成本上升的真实权衡如实呈现（候选更完整但成本更高）
    assert r1["candidate"]["token_cost_estimate"] > r1["baseline"]["token_cost_estimate"]
    assert r1["executed"] is True and r1["baseline"]["executed"] is True
    assert r1["diff"].startswith("--- ") and "\n+++ " in r1["diff"]
    assert sha256_text(r1["diff"]) == r1["diff_sha256"]
    assert r1["safety_red_lines"]["ok"] is True


def test_cli_offline_writes_deterministic_bytes_and_check(tmp_path):
    sd = _make_skill(tmp_path)
    out_j1, out_m1 = tmp_path / "r1.json", tmp_path / "r1.md"
    out_j2, out_m2 = tmp_path / "r2.json", tmp_path / "r2.md"
    common = ["--offline", "--skill-dir", str(sd)]
    p1 = _eval_cli([*common, "--out-json", str(out_j1), "--out-md", str(out_m1)])
    p2 = _eval_cli([*common, "--out-json", str(out_j2), "--out-md", str(out_m2)])
    assert p1.returncode == 0 and p2.returncode == 0, p1.stderr + p2.stderr
    assert out_j1.read_bytes() == out_j2.read_bytes()
    assert out_m1.read_bytes() == out_m2.read_bytes()

    chk = _eval_cli([*common, "--check", "--out-json", str(out_j1), "--out-md", str(out_m1)])
    assert chk.returncode == 0, chk.stderr
    # 仓库已提交的默认结果也满足 --check
    chk_repo = _eval_cli(["--check"])
    assert chk_repo.returncode == 0, chk_repo.stderr
    assert DEFAULT_OUT_JSON.is_file() and DEFAULT_OUT_MD.is_file()


# ---------- 默认只审阅、未审阅拒绝激活、审阅哈希防篡改 ----------


def test_default_manage_skill_only_reviews_without_merging(tmp_path):
    sd = _make_skill(tmp_path)
    proc = _run_cli(["--skill-dir", str(sd)])
    assert proc.returncode == 0, proc.stderr
    body = json.loads(proc.stdout)
    assert body["mode"] == "review_package_only" and body["activated"] is False
    idx = load_index(sd)
    assert idx["active_version"] == "v1" and idx["active_file"] == "v1.md"
    assert Path(body["review_file"]).is_file()


def test_unreviewed_direct_approve_nonzero_exit_and_audited(tmp_path):
    sd = _make_skill(tmp_path)
    before_idx = load_index(sd)
    # 先算出 diff_sha256 但故意不生成审阅包直接激活
    report = evaluate_skill_pair(skill_dir=sd)
    proc = _run_cli(["--approve", "--reviewer", "张三", "--candidate", "v2_candidate.md",
                     "--diff-sha256", report["diff_sha256"], "--skill-dir", str(sd)])
    assert proc.returncode != 0
    assert load_index(sd)["active_version"] == "v1"
    assert load_index(sd)["active_sha256"] == before_idx["active_sha256"]

    audit_lines = (sd / "reviews" / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    events = [json.loads(ln) for ln in audit_lines]
    rejected = [e for e in events if e.get("event") == "rejected"]
    assert rejected and rejected[-1]["reason_code"] == "review_not_found"

    # 空 reviewer / 换行 reviewer 即使有审阅包也拒绝
    create_review_package(skill_dir=sd)
    for bad_reviewer in ("", "   ", "bad\nname"):
        p2 = _run_cli(["--approve", "--reviewer", bad_reviewer, "--candidate", "v2_candidate.md",
                       "--diff-sha256", report["diff_sha256"], "--skill-dir", str(sd)])
        assert p2.returncode != 0


def test_modified_candidate_or_wrong_sha_or_tampered_bundle_rejected(tmp_path):
    # 情形 1：审阅后候选文件被修改
    sd1 = _make_skill(tmp_path, "s1")
    pkg1 = create_review_package(skill_dir=sd1)
    cand1 = sd1 / "prompts" / "v2_candidate.md"
    cand1.write_text(cand1.read_text(encoding="utf-8") + "\n审阅后私自追加的一行\n",
                     encoding="utf-8")
    proc1 = _run_cli(["--approve", "--reviewer", "审查员", "--candidate", "v2_candidate.md",
                      "--diff-sha256", pkg1["diff_sha256"], "--skill-dir", str(sd1)])
    assert proc1.returncode != 0
    assert load_index(sd1)["active_version"] == "v1"

    # 情形 2：审阅 JSON 文件内的 diff 文本被篡改（但声称的 diff_sha256 不变）
    sd2 = _make_skill(tmp_path, "s2")
    pkg2 = create_review_package(skill_dir=sd2)
    bpath = Path(pkg2["review_file"])
    bundle = json.loads(bpath.read_text(encoding="utf-8"))
    bundle["diff"] = str(bundle["diff"]) + "+被篡改进 diff 的新行\n"
    bpath.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    proc2 = _run_cli(["--approve", "--reviewer", "审查员", "--candidate", "v2_candidate.md",
                      "--diff-sha256", pkg2["diff_sha256"], "--skill-dir", str(sd2)])
    assert proc2.returncode != 0
    assert load_index(sd2)["active_version"] == "v1"

    # 情形 3：伪造不相等的 diff_sha256 或布尔 approved=true 蒙混
    sd3 = _make_skill(tmp_path, "s3")
    pkg3 = create_review_package(skill_dir=sd3)
    b3 = Path(pkg3["review_file"])
    b3data = json.loads(b3.read_text(encoding="utf-8"))
    b3data["approved"] = True  # 客户端布尔值不能替代真实哈希门禁
    b3.write_text(json.dumps(b3data), encoding="utf-8")
    proc3 = _run_cli(["--approve", "--reviewer", "审查员", "--candidate", "v2_candidate.md",
                      "--diff-sha256", "0" * 64, "--skill-dir", str(sd3)])
    assert proc3.returncode != 0
    assert load_index(sd3)["active_version"] == "v1"


# ---------- 安全红线不可删与路径限制 ----------


def test_safety_red_line_deletion_blocks_merge_despite_matching_hash(tmp_path):
    sd = _make_skill(tmp_path)
    bad_path = sd / "prompts" / "v_bad.md"
    text = (sd / "prompts" / "v2_candidate.md").read_text(encoding="utf-8")
    text = text.replace("version: v2", "version: v3").replace(
        "- [红线] 实盘默认关闭，禁止自动下单；任何外部操作须经用户明确授权。\n", "")
    bad_path.write_text(text, encoding="utf-8")
    pkg = create_review_package(skill_dir=sd, candidate_file="v_bad.md")
    assert pkg["safety_red_lines"]["ok"] is False
    with pytest.raises(SkillApprovalError) as excinfo:
        approve_and_activate(skill_dir=sd, candidate_file="v_bad.md",
                             diff_sha256=pkg["diff_sha256"], reviewer="审查员")
    assert excinfo.value.code == "safety_red_line_removed"
    assert load_index(sd)["active_version"] == "v1"


def test_prompt_path_traversal_rejected(tmp_path):
    sd = _make_skill(tmp_path)
    for bad in ("../outside.md", "..\\v1.md", "/tmp/evil.md", "sub/dir.md", "active.json"):
        with pytest.raises(SkillApprovalError):
            create_review_package(skill_dir=sd, candidate_file=bad)
    with pytest.raises(ValueError):
        safe_prompt_path(sd / "prompts", "../../secret.txt")
    proc = _run_cli(["--review", "--candidate", "../../outside.md", "--skill-dir", str(sd)])
    assert proc.returncode != 0
    assert load_index(sd)["active_version"] == "v1"


# ---------- 批准激活与回滚闭环 ----------


def test_approve_activate_preserves_v1_and_active_json_points_to_v2(tmp_path):
    sd = _make_skill(tmp_path)
    v1_sha_before = sha256_text((sd / "prompts" / "v1.md").read_text(encoding="utf-8"))
    pkg = create_review_package(skill_dir=sd)

    # 用 CLI 显式审批激活
    proc = _run_cli(["--approve", "--reviewer", "王老师", "--candidate", "v2_candidate.md",
                     "--diff-sha256", pkg["diff_sha256"], "--skill-dir", str(sd)])
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["active_version"] == "v2"

    idx = json.loads((sd / "prompts" / "active.json").read_text(encoding="utf-8"))
    v2_sha = sha256_text((sd / "prompts" / "v2_candidate.md").read_text(encoding="utf-8"))
    assert idx["active_version"] == "v2" and idx["active_file"] == "v2_candidate.md"
    assert idx["active_sha256"] == v2_sha
    # 旧版本 v1 保留在索引与磁盘中且 SHA 未变
    assert "v1" in idx["versions"] and idx["versions"]["v1"]["sha256"] == v1_sha_before
    assert sha256_text((sd / "prompts" / "v1.md").read_text(encoding="utf-8")) == v1_sha_before

    # 审阅审计落盘且记录 reviewer 非空
    events = [json.loads(ln) for ln in (sd / "reviews" / "audit.jsonl").read_text(encoding="utf-8").splitlines()]
    approves = [e for e in events if e.get("event") == "approve_activate" and e.get("ok")]
    assert approves and approves[-1]["reviewer"] == "王老师"
    assert approves[-1]["diff_sha256"] == pkg["diff_sha256"]


def test_rollback_restores_exact_historical_sha_via_cli_and_api(tmp_path):
    sd = _make_skill(tmp_path)
    v1_sha = sha256_text((sd / "prompts" / "v1.md").read_text(encoding="utf-8"))
    pkg = create_review_package(skill_dir=sd)
    approve_and_activate(skill_dir=sd, candidate_file="v2_candidate.md",
                         diff_sha256=pkg["diff_sha256"], reviewer="审查员A")
    assert load_index(sd)["active_version"] == "v2"
    assert load_index(sd)["active_sha256"] != v1_sha

    # 人为损坏磁盘上的 v1.md，rollback 也应从历史归档恢复原文与 SHA
    (sd / "prompts" / "v1.md").write_text("被人为覆盖的非历史内容", encoding="utf-8")
    proc = _run_cli(["--rollback", "v1", "--reviewer", "审查员B", "--skill-dir", str(sd)])
    assert proc.returncode == 0, proc.stderr
    body = json.loads(proc.stdout)
    assert body["content_sha_matches_history"] is True and body["active_sha256"] == v1_sha

    idx = load_index(sd)
    assert idx["active_version"] == "v1" and idx["active_file"] == "v1.md"
    assert idx["active_sha256"] == v1_sha
    assert sha256_text((sd / "prompts" / "v1.md").read_text(encoding="utf-8")) == v1_sha
    assert sha256_text((sd / "prompts" / "v2_candidate.md").read_text(encoding="utf-8")) != v1_sha

    # 再回滚到 v2（历史双向切换）验证归档恢复
    rb2 = rollback_version(skill_dir=sd, version="v2", reviewer="审查员B")
    assert rb2["active_version"] == "v2" and rb2["content_sha_matches_history"] is True

    # 未知版本与非零退出码
    bad = _run_cli(["--rollback", "v999", "--skill-dir", str(sd)])
    assert bad.returncode != 0
    bad2 = _run_cli(["--rollback", "../../etc/passwd", "--skill-dir", str(sd)])
    assert bad2.returncode != 0
