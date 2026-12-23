"""技能提示词版本治理：diff 审阅包、审阅哈希门禁激活与版本回滚（第二轮 §10、§17）。

用法：
    # 初始化 active.json 与 v1 归档（仓库首次一次性建账）
    python scripts/manage_skill.py --init
    # 默认（无模式参数或 --review）：只生成审阅包，绝不自动合并
    python scripts/manage_skill.py
    python scripts/manage_skill.py --review --candidate v2_candidate.md
    # 审阅后显式激活（reviewer 与 diff_sha256 必须与已审阅包及当前磁盘内容重算一致）
    python scripts/manage_skill.py --approve --reviewer 李老师 --candidate v2_candidate.md --diff-sha256 <64hex>
    # 回滚到指定历史版本
    python scripts/manage_skill.py --rollback v1

安全：全部提示词路径限制在 skills/ohecofin/prompts 内（归档在 prompts/archive 内）；审批基于真实
SHA256 重算（不信任布尔标记）；激活前重查不可删安全红线与版本冲突；全程写审计（成功与拒绝均落审计）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.eval_skills import (  # noqa: E402
    DEFAULT_SKILL_DIR,
    check_safety_red_lines,
    evaluate_prompt_text,
    evaluate_skill_pair,
    load_cases,
    safe_prompt_path,
    sha256_text,
    split_frontmatter,
    unified_diff_text,
)

DEFAULT_SKILL = REPO_ROOT / "skills" / "ohecofin"
_REVIEWER_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff]{1,64}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_VERSION_RE = re.compile(r"^v[A-Za-z0-9_.\-]{1,32}$")


class SkillApprovalError(ValueError):
    def __init__(self, message: str, *, code: str = "skill_approval_error"):
        super().__init__(message)
        self.code = code


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def _paths(skill_dir: Path, reviews_dir: Path | None = None) -> tuple[Path, Path, Path, Path]:
    sd = Path(skill_dir).resolve()
    prompts = (sd / "prompts").resolve()
    reviews = Path(reviews_dir).resolve() if reviews_dir else (sd / "reviews").resolve()
    return prompts, prompts / "archive", reviews, prompts / "active.json"


def _safe_md(prompts: Path, filename: str) -> Path:
    if not str(filename or "").endswith(".md"):
        raise SkillApprovalError(f"提示词文件必须为 .md: {filename!r}", code="unsafe_path")
    try:
        return safe_prompt_path(prompts, filename)
    except ValueError as e:
        raise SkillApprovalError(str(e), code="unsafe_path") from e


def _safe_archive(archive_dir: Path, filename: str) -> Path:
    name = str(filename or "")
    if not name.endswith(".md") or Path(name).name != name or "/" in name or "\\" in name:
        raise SkillApprovalError(f"非法归档文件名: {filename!r}", code="unsafe_path")
    target = (archive_dir / name).resolve()
    if target.parent != archive_dir.resolve():
        raise SkillApprovalError(f"归档路径越界: {filename!r}", code="unsafe_path")
    return target


def load_index(skill_dir: Path) -> dict:
    _prompts, _arch, _rev, index_path = _paths(skill_dir)
    if not index_path.is_file():
        raise SkillApprovalError("active.json 不存在，请先 --init 初始化", code="index_missing")
    return json.loads(index_path.read_text(encoding="utf-8"))


def _save_index(index_path: Path, index: dict) -> None:
    tmp = index_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(index_path)


def _audit_file(reviews: Path) -> Path:
    reviews.mkdir(parents=True, exist_ok=True)
    return reviews / "audit.jsonl"


def _append_audit(skill_dir: Path, entry: dict, *, reviews_dir: Path | None = None,
                  index: dict | None = None) -> None:
    rec = {"created_at": _now(), **entry}
    reviews = Path(reviews_dir).resolve() if reviews_dir else _paths(skill_dir)[2]
    audit_path = _audit_file(reviews)
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if index is not None:
        index.setdefault("audit_log", []).append(rec)


def _reject(skill_dir: Path, exc: Exception, context: dict | None = None,
            *, reviews_dir: Path | None = None) -> SkillApprovalError:
    err = exc if isinstance(exc, SkillApprovalError) else SkillApprovalError(str(exc))
    try:
        _append_audit(skill_dir, {
            "event": "rejected", "ok": False, "reason_code": getattr(err, "code", "error"),
            "message": str(err)[:300], **(context or {}),
        }, reviews_dir=reviews_dir)
    except OSError:
        pass
    return err


def _archive_write(archive_dir: Path, version: str, content: str, sha: str) -> str:
    if not _VERSION_RE.fullmatch(str(version or "")):
        raise SkillApprovalError(f"非法版本号: {version!r}", code="invalid_version")
    archive_dir.mkdir(parents=True, exist_ok=True)
    fname = f"{version}_{sha[:12]}.md"
    target = _safe_archive(archive_dir, fname)
    if target.exists() and sha256_text(target.read_text(encoding="utf-8")) != sha:
        raise SkillApprovalError(f"归档文件已存在但内容不一致: {fname}", code="archive_conflict")
    if not target.exists():
        target.write_text(content, encoding="utf-8")
    return fname


def init_index(*, skill_dir: Path, reviewer: str = "system") -> dict:
    prompts, archive_dir, _reviews, index_path = _paths(skill_dir)
    v1_text = _safe_md(prompts, "v1.md").read_text(encoding="utf-8")
    meta, _body = split_frontmatter(v1_text)
    version = str(meta.get("version") or "v1")
    sha = sha256_text(v1_text)
    archive_name = _archive_write(archive_dir, version, v1_text, sha)
    index = {
        "schema_version": "round2-s5-active-skill/v1",
        "active_version": version, "active_file": "v1.md", "active_sha256": sha,
        "versions": {
            version: {"version": version, "file": "v1.md", "sha256": sha,
                      "archive_file": archive_name, "status": "baseline",
                      "approved_by": str(reviewer)},
        },
        "history": [{"version": version, "sha256": sha, "event": "init", "actor": str(reviewer)}],
        "audit_log": [],
    }
    _append_audit(skill_dir, {"event": "init", "ok": True, "version": version,
                              "actor": str(reviewer), "sha256": sha}, index=index)
    _save_index(index_path, index)
    return index


def _eval_summary(ev: dict) -> dict:
    return {k: ev[k] for k in ("version", "n_cases", "accuracy", "citation_coverage",
                               "token_cost_estimate", "executed", "execution_label")}


def create_review_package(*, skill_dir: Path, candidate_file: str = "v2_candidate.md",
                          reviews_dir: Path | None = None) -> dict:
    """只生成审阅包，绝不修改 active.json 的激活指针。"""
    try:
        prompts, _arch, reviews, _idx_path = _paths(skill_dir, reviews_dir)
        candidate_file = str(candidate_file or "v2_candidate.md")
        _safe_md(prompts, candidate_file)
        report = evaluate_skill_pair(skill_dir=Path(skill_dir), candidate_file=candidate_file)
        diff_sha = report["diff_sha256"]
        reviews.mkdir(parents=True, exist_ok=True)
        bundle_path = reviews / f"review_{diff_sha[:16]}.json"
        bundle = {
            "schema_version": "round2-s5-skill-review/v1",
            "baseline_version": report["baseline_version"],
            "candidate_version": report["candidate_version"],
            "baseline_file": report["baseline_file"], "candidate_file": candidate_file,
            "baseline_sha256": report["baseline_sha256"],
            "candidate_sha256": report["candidate_sha256"],
            "diff_sha256": diff_sha, "diff": report["diff"],
            "safety_red_lines": report["safety_red_lines"],
            "eval_summary": {"baseline": _eval_summary(report["baseline"]),
                             "candidate": _eval_summary(report["candidate"]), "n_cases": report["n_cases"]},
            "reviewer": "", "approved": False,
        }
        bundle_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
        out = {**bundle, "review_file": str(bundle_path)}
        _append_audit(Path(skill_dir), {
            "event": "review_package", "ok": True, "diff_sha256": diff_sha,
            "candidate_file": candidate_file, "safety_red_lines_ok": bundle["safety_red_lines"]["ok"],
        }, reviews_dir=reviews_dir)
        return out
    except (ValueError, OSError) as exc:
        raise _reject(Path(skill_dir), exc, {"candidate_file": candidate_file,
                                             "event_action": "review"},
                      reviews_dir=reviews_dir) from exc


def _validate_reviewer_and_sha(reviewer: str, diff_sha256: str) -> tuple[str, str]:
    rv = str(reviewer or "").strip()
    if not _REVIEWER_RE.fullmatch(rv):
        raise SkillApprovalError("reviewer 必须非空且为 1–64 位字母数字/中文/下划线/短横线（禁换行）",
                                 code="invalid_reviewer")
    sha = str(diff_sha256 or "").strip().lower()
    if not _SHA_RE.fullmatch(sha):
        raise SkillApprovalError("diff_sha256 必须为 64 位十六进制字符串", code="invalid_diff_sha256")
    return rv, sha


def _load_review_bundle(reviews: Path, diff_sha: str) -> tuple[dict, Path]:
    bundle_path = reviews / f"review_{diff_sha[:16]}.json"
    if not bundle_path.is_file():
        raise SkillApprovalError("未找到该 diff_sha256 对应的已审阅审阅包，禁止未审阅直接激活",
                                 code="review_not_found")
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    if not isinstance(bundle, dict) or bundle.get("diff_sha256") != diff_sha:
        raise SkillApprovalError("审阅包内记录的 diff_sha256 与请求不匹配", code="review_bundle_mismatch")
    return bundle, bundle_path


def _verify_against_current(skill_dir: Path, prompts: Path, bundle: dict, *,
                            candidate_file: str, diff_sha: str) -> tuple[str, str, str]:
    cand_text = _safe_md(prompts, candidate_file).read_text(encoding="utf-8")
    meta, _body = split_frontmatter(cand_text)
    version = str(meta.get("version") or "").strip()
    if not _VERSION_RE.fullmatch(version):
        raise SkillApprovalError(f"候选 frontmatter version 不合法: {version!r}",
                                 code="invalid_version")
    cand_sha = sha256_text(cand_text)
    if (bundle.get("candidate_file") != candidate_file
            or bundle.get("candidate_version") != version
            or bundle.get("candidate_sha256") != cand_sha):
        raise SkillApprovalError("候选文件在审阅后已被改动或版本与审阅包不一致，拒绝激活",
                                 code="candidate_changed_after_review")
    # 重新生成当前 unified diff 与内嵌 diff 文本双重校验
    diff_baseline = bundle.get("baseline_file") or "v1.md"
    base_now = _safe_md(prompts, str(diff_baseline)).read_text(encoding="utf-8")
    diff_now = unified_diff_text(base_now, cand_text, from_name=str(diff_baseline),
                                 to_name=candidate_file)
    recomputed_sha = sha256_text(diff_now)
    embedded_sha = sha256_text(str(bundle.get("diff") or ""))
    if diff_sha != recomputed_sha or diff_sha != embedded_sha:
        raise SkillApprovalError("diff 内容在审阅后已变动，diff_sha256 与当前重算或审阅文件不符",
                                 code="diff_sha_mismatch")
    safety = check_safety_red_lines(base_now, cand_text)
    if not safety["ok"]:
        raise SkillApprovalError(f"候选删除了不可改安全红线: {safety['missing_red_lines']}",
                                 code="safety_red_line_removed")
    return cand_text, version, cand_sha


def approve_and_activate(*, skill_dir: Path, candidate_file: str = "v2_candidate.md",
                         diff_sha256: str, reviewer: str,
                         reviews_dir: Path | None = None) -> dict:
    try:
        prompts, archive_dir, reviews, index_path = _paths(skill_dir, reviews_dir)
        rv, diff_sha = _validate_reviewer_and_sha(reviewer, diff_sha256)
        bundle, bundle_path = _load_review_bundle(reviews, diff_sha)
        cand_text, version, cand_sha = _verify_against_current(
            skill_dir, prompts, bundle, candidate_file=candidate_file, diff_sha=diff_sha)
        index = load_index(Path(skill_dir))
        old_active = str(index.get("active_version") or "")
        existing = index.setdefault("versions", {}).get(version)
        if existing and existing.get("sha256") != cand_sha:
            raise SkillApprovalError(f"版本 {version} 已存在且内容 SHA 不同，禁止覆盖历史版本",
                                     code="version_conflict")

        archive_name = _archive_write(archive_dir, version, cand_text, cand_sha)
        cases = load_cases(Path(skill_dir) / "eval_cases.json")
        eval_res = evaluate_prompt_text(cand_text, cases)
        index["versions"][version] = {
            "version": version, "file": candidate_file, "sha256": cand_sha,
            "archive_file": archive_name, "status": "active", "approved_by": rv,
            "reviewed_diff_sha256": diff_sha, "eval_summary": _eval_summary(eval_res),
        }
        if old_active in index["versions"] and old_active != version:
            index["versions"][old_active]["status"] = "archived"
        index["active_version"] = version
        index["active_file"] = candidate_file
        index["active_sha256"] = cand_sha
        index["previous_active_version"] = old_active
        index.setdefault("history", []).append({
            "version": version, "previous_version": old_active, "sha256": cand_sha,
            "event": "approve_activate", "actor": rv, "diff_sha256": diff_sha,
        })
        _append_audit(Path(skill_dir), {
            "event": "approve_activate", "ok": True, "actor": rv, "reviewer": rv,
            "from_version": old_active, "to_version": version, "diff_sha256": diff_sha,
            "candidate_sha256": cand_sha,
        }, reviews_dir=reviews_dir, index=index)
        _save_index(index_path, index)

        bundle["approved"] = True
        bundle["reviewer"] = rv
        bundle_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
        return {"ok": True, "active_version": version, "active_file": candidate_file,
                "active_sha256": cand_sha, "previous_active_version": old_active,
                "reviewer": rv, "diff_sha256": diff_sha, "archived_previous": old_active}
    except (ValueError, OSError) as exc:
        raise _reject(Path(skill_dir), exc, {"event_action": "approve",
                                             "candidate_file": candidate_file},
                      reviews_dir=reviews_dir) from exc


def rollback_version(*, skill_dir: Path, version: str, reviewer: str = "user",
                     reviews_dir: Path | None = None) -> dict:
    try:
        prompts, archive_dir, _reviews, index_path = _paths(skill_dir, reviews_dir)
        index = load_index(Path(skill_dir))
        ver = str(version or "").strip()
        info = (index.get("versions") or {}).get(ver)
        if not info:
            raise SkillApprovalError(f"历史版本不存在: {ver!r}", code="unknown_version")
        expected_sha = str(info["sha256"])
        archive_text = _safe_archive(archive_dir, info["archive_file"]).read_text(encoding="utf-8")
        if sha256_text(archive_text) != expected_sha:
            raise SkillApprovalError("归档版本内容 SHA 与历史索引不一致，拒绝恢复", code="archive_tampered")

        target = _safe_md(prompts, str(info["file"]))
        # 将激活文件恢复为历史归档原文，保证磁盘内容与历史 SHA 完全一致
        target.write_text(archive_text, encoding="utf-8")
        prev = str(index.get("active_version") or "")
        index["active_version"] = ver
        index["active_file"] = str(info["file"])
        index["active_sha256"] = expected_sha
        if ver in index["versions"]:
            index["versions"][ver]["status"] = "active"
        if prev in index["versions"] and prev != ver:
            index["versions"][prev]["status"] = "archived"
        index.setdefault("history", []).append({
            "version": ver, "previous_version": prev, "sha256": expected_sha,
            "event": "rollback", "actor": str(reviewer or "user"),
        })
        _append_audit(Path(skill_dir), {
            "event": "rollback", "ok": True, "actor": str(reviewer or "user"),
            "from_version": prev, "to_version": ver, "restored_sha256": expected_sha,
        }, reviews_dir=reviews_dir, index=index)
        _save_index(index_path, index)
        live_sha = sha256_text(target.read_text(encoding="utf-8"))
        return {"ok": True, "rolled_back_to": ver, "active_version": ver,
                "active_file": str(info["file"]), "active_sha256": expected_sha,
                "live_file_sha256": live_sha, "content_sha_matches_history": live_sha == expected_sha}
    except (ValueError, OSError) as exc:
        raise _reject(Path(skill_dir), exc, {"event_action": "rollback", "version": version},
                      reviews_dir=reviews_dir) from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="技能提示词 diff 审阅、审批激活与回滚")
    parser.add_argument("--init", action="store_true", help="初始化 active.json 与 v1 归档")
    parser.add_argument("--review", action="store_true", help="只生成审阅包（默认行为，绝不激活）")
    parser.add_argument("--approve", action="store_true", help="批准并激活（须 --reviewer 与 --diff-sha256）")
    parser.add_argument("--rollback", default="", metavar="VERSION", help="回滚到指定历史版本")
    parser.add_argument("--candidate", default="v2_candidate.md")
    parser.add_argument("--reviewer", default="")
    parser.add_argument("--diff-sha256", default="")
    parser.add_argument("--skill-dir", default=str(DEFAULT_SKILL_DIR))
    parser.add_argument("--reviews-dir", default=None)
    args = parser.parse_args(argv)

    modes = int(args.init) + int(args.review) + int(args.approve) + int(bool(args.rollback))
    if modes > 1:
        print("[FAIL] --init/--review/--approve/--rollback 一次只能选一种", file=sys.stderr)
        return 2
    skill_dir = Path(args.skill_dir)
    rdir = Path(args.reviews_dir) if args.reviews_dir else None
    try:
        if args.init:
            idx = init_index(skill_dir=skill_dir)
            out = {"ok": True, "active_version": idx["active_version"], "active_file": idx["active_file"]}
        elif args.approve:
            out = approve_and_activate(
                skill_dir=skill_dir, candidate_file=args.candidate,
                diff_sha256=args.diff_sha256, reviewer=args.reviewer, reviews_dir=rdir)
        elif args.rollback:
            out = rollback_version(skill_dir=skill_dir, version=args.rollback,
                                   reviewer=args.reviewer or "user", reviews_dir=rdir)
        else:
            # 默认只生成审阅包，不自动合并
            pkg = create_review_package(skill_dir=skill_dir, candidate_file=args.candidate,
                                        reviews_dir=rdir)
            out = {"ok": True, "mode": "review_package_only", "activated": False,
                   "diff_sha256": pkg["diff_sha256"], "candidate_version": pkg["candidate_version"],
                   "safety_red_lines": pkg["safety_red_lines"], "review_file": pkg["review_file"],
                   "eval_summary": pkg["eval_summary"]}
    except (SkillApprovalError, ValueError, OSError) as e:
        print(f"[FAIL] 技能治理操作被拒绝: {e}", file=sys.stderr)
        return 2
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
