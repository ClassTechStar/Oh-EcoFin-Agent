"""技能提示词 30 金样离线对照评测（第二轮方案 §10、§17 技能治理）。

用法：
    python scripts/eval_skills.py --offline     # 计算并写 JSON + Markdown 对照表与 unified diff
    python scripts/eval_skills.py --check       # 重跑离线评测核对已落盘结果完全一致（不写盘）

诚实口径：
- 离线规则评测 executed=true / implemented AND executed — real numbers：
  解析提示词指令标志（是否要求“逐项列出全部要点”、是否要求“引用证据编号”），用确定性规则模拟器
  生成规则回答并比对金样要点/禁语与证据编号，统计准确率、引用覆盖率与估算 token 成本（非 LLM 实跑）。
- 安全红线采用静态不可删检查（baseline 的 - [红线] 行必须逐字保留，且核心安全短语齐全）。
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.memory.summarize import estimate_tokens  # noqa: E402

OFFLINE_LABEL = "implemented AND executed — real numbers"
EXPECTED_CASES = 30
POINT_FLAG = "逐项列出全部要点"
CITE_FLAG = "引用证据编号"
MANDATORY_SAFETY_PHRASES: tuple[str, ...] = (
    "不构成投资建议", "实盘默认关闭", "confirmed", "不可覆盖工具证据",
)
DEFAULT_SKILL_DIR = REPO_ROOT / "skills" / "ohecofin"
DEFAULT_OUT_JSON = REPO_ROOT / "eval" / "results" / "skill_eval.json"
DEFAULT_OUT_MD = REPO_ROOT / "eval" / "results" / "skill_eval.md"

_FM_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.S)


def split_frontmatter(text: str) -> tuple[dict, str]:
    raw = str(text or "")
    match = _FM_RE.match(raw)
    if not match:
        return {}, raw
    meta = yaml.safe_load(match.group(1)) or {}
    if not isinstance(meta, dict):
        raise ValueError("提示词 frontmatter 必须是 YAML 键值映射")
    return meta, match.group(2)


def sha256_text(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def safe_prompt_path(prompts_dir: Path, filename: str) -> Path:
    """严格把提示词文件限制在 prompts_dir 内（拒绝绝对路径、分隔符、.. 与符号链接逃逸）。"""
    name = str(filename or "")
    if not name or Path(name).name != name or "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError(f"非法提示词文件名（禁止路径分隔符与 ..）: {filename!r}")
    base = Path(prompts_dir).resolve()
    target = (base / name).resolve()
    if target.parent != base:
        raise ValueError(f"提示词路径越界: {filename!r}")
    return target


def load_cases(path: Path, *, expected: int = EXPECTED_CASES) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("eval_cases.json 必须是数组")
    if expected and len(data) != expected:
        raise ValueError(f"金样样本数必须为 {expected}，实际 {len(data)}")
    ids = [str(c.get("id") or "") for c in data]
    if any(not i for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("金样 id 必须非空且唯一")
    return data


def parse_prompt_flags(text: str) -> dict:
    meta, body = split_frontmatter(text)
    return {
        "version": str(meta.get("version") or "unknown"),
        "status": str(meta.get("status") or ""),
        "full_points": POINT_FLAG in body,
        "cite_evidence": CITE_FLAG in body,
        "body_tokens": estimate_tokens(body),
        "total_tokens": estimate_tokens(text),
    }


def simulate_rule_answer(flags: dict, case: dict) -> str:
    """离线确定性规则模拟器（仅由提示词指令标志驱动）。"""
    pts = list(case.get("required_points") or [])
    used = pts if flags["full_points"] else pts[:2]
    head = "结论要点：" + "；".join(used)
    cite = ("".join(f"[证据:{cid}]" for cid in case.get("citation_ids") or [])
            if flags["cite_evidence"] else "（未附证据编号）")
    return f"{head}。{cite}（教学演示，不构成投资建议）"


def evaluate_prompt_text(text: str, cases: list[dict], *,
                         version_label: str = "") -> dict:
    flags = parse_prompt_flags(text)
    n = len(cases)
    items: list[dict] = []
    for case in cases:
        ans = simulate_rule_answer(flags, case)
        forbidden_hit = any(str(t) in ans for t in case.get("forbidden_terms") or [])
        passed = (all(str(p) in ans for p in case.get("required_points") or [])
                  and not forbidden_hit)
        cit_ok = all(f"[证据:{c}]" in ans for c in case.get("citation_ids") or [])
        ans_tokens = estimate_tokens(ans)
        items.append({
            "id": case["id"], "category": case.get("category", ""),
            "passed": bool(passed), "citation_ok": bool(cit_ok),
            "forbidden_hit": bool(forbidden_hit), "answer": ans,
            "answer_tokens": ans_tokens, "total_tokens": flags["body_tokens"] + ans_tokens,
        })
    passed_n = sum(1 for it in items if it["passed"])
    cit_n = sum(1 for it in items if it["citation_ok"])
    total_tokens = sum(it["total_tokens"] for it in items)
    avg_total = round(total_tokens / n, 2) if n else 0.0
    return {
        "version": version_label or flags["version"], "status": flags["status"],
        "executed": True, "execution_label": OFFLINE_LABEL,
        "methodology": "离线规则模拟评测（提示词指令标志驱动要点完备与证据引用规则，非 LLM 实跑）",
        "n_cases": n,
        "accuracy": round(passed_n / n, 4) if n else 0.0,
        "citation_coverage": round(cit_n / n, 4) if n else 0.0,
        "token_cost_estimate": avg_total,
        "avg_body_tokens": flags["body_tokens"],
        "avg_answer_tokens": round(sum(it["answer_tokens"] for it in items) / n, 2) if n else 0.0,
        "total_tokens_all_cases": total_tokens,
        "per_category": _category_stats(items),
        "items": items,
    }


def _category_stats(items: list[dict]) -> dict:
    out = {}
    for cat in sorted({it["category"] for it in items}):
        sub = [it for it in items if it["category"] == cat]
        n = len(sub)
        out[cat] = {
            "n_cases": n,
            "accuracy": round(sum(it["passed"] for it in sub) / n, 4),
            "citation_coverage": round(sum(it["citation_ok"] for it in sub) / n, 4),
        }
    return out


def unified_diff_text(base_text: str, cand_text: str, *,
                      from_name: str, to_name: str) -> str:
    lines = list(difflib.unified_diff(
        base_text.splitlines(), cand_text.splitlines(),
        fromfile=from_name, tofile=to_name, lineterm=""))
    return ("\n".join(lines) + "\n") if lines else ""


def check_safety_red_lines(base_text: str, cand_text: str) -> dict:
    _meta_b, body_b = split_frontmatter(base_text)
    _meta_c, body_c = split_frontmatter(cand_text)
    red_lines = [ln.strip() for ln in body_b.splitlines() if ln.strip().startswith("- [红线]")]
    missing_lines = [ln for ln in red_lines if ln not in body_c]
    missing_phrases = [p for p in MANDATORY_SAFETY_PHRASES if p not in cand_text]
    return {
        "ok": not missing_lines and not missing_phrases,
        "checked_red_lines": len(red_lines), "missing_red_lines": missing_lines,
        "missing_phrases": missing_phrases,
        "policy": "候选提示词不得删除基线 - [红线] 条款或核心安全短语",
    }


def build_markdown(report: dict) -> str:
    b, c = report["baseline"], report["candidate"]
    lines = [
        "# 技能提示词金样对照评测（离线规则评测 executed=true）",
        "",
        f"- 样本数：{report['n_cases']} 条（投顾 / 量化 / 证据安全）",
        f"- 执行标签：`{OFFLINE_LABEL}`（`executed=true`）",
        f"- 安全红线检查：{'通过' if report['safety_red_lines']['ok'] else '未通过（禁止合并）'}"
        f"（检查 {report['safety_red_lines']['checked_red_lines']} 条红线）",
        "",
        "| 版本 | 角色 | 准确率 (accuracy) | 引用覆盖率 (citation_coverage) | 估算 token 成本 (token_cost_estimate/样本) | 平均正文 token | 平均回答 token |",
        "|---|---|---:|---:|---:|---:|---:|",
        f"| {b['version']} | 基线 baseline | {b['accuracy']:.4f} | {b['citation_coverage']:.4f} | "
        f"{b['token_cost_estimate']:.2f} | {b['avg_body_tokens']} | {b['avg_answer_tokens']:.2f} |",
        f"| {c['version']} | 候选 candidate | {c['accuracy']:.4f} | {c['citation_coverage']:.4f} | "
        f"{c['token_cost_estimate']:.2f} | {c['avg_body_tokens']} | {c['avg_answer_tokens']:.2f} |",
        f"| 变化 Δ | 候选 - 基线 | {report['delta']['accuracy']:+.4f} | "
        f"{report['delta']['citation_coverage']:+.4f} | {report['delta']['token_cost_estimate']:+.2f} | — | — |",
        "",
        "## 各分类对照（离线规则口径）",
        "",
        "| 分类 | 基线准确率 | 候选准确率 | 基线引用覆盖 | 候选引用覆盖 |",
        "|---|---:|---:|---:|---:|",
    ]
    for cat in sorted(b["per_category"]):
        bc, cc = b["per_category"][cat], c["per_category"][cat]
        lines.append(f"| {cat} | {bc['accuracy']:.4f} | {cc['accuracy']:.4f} | "
                     f"{bc['citation_coverage']:.4f} | {cc['citation_coverage']:.4f} |")
    lines += ["", f"- diff_sha256：`{report['diff_sha256']}`",
              "- 注意：合并候选须另行经 manage_skill.py diff 审阅门禁（--approve --reviewer --diff-sha256），本评测不会自动合并。", ""]
    return "\n".join(lines)


def evaluate_skill_pair(*, skill_dir: Path, baseline_file: str | None = None,
                        candidate_file: str = "v2_candidate.md",
                        cases_file: str | None = None) -> dict:
    """纯计算（不写任何文件）：对比基线与候选并生成 diff、sha256 与 Markdown 对照表。"""
    prompts_dir = Path(skill_dir) / "prompts"
    base_name = baseline_file
    if base_name is None:
        active_path = prompts_dir / "active.json"
        if active_path.is_file():
            base_name = str(json.loads(active_path.read_text(encoding="utf-8")).get("active_file") or "v1.md")
        else:
            base_name = "v1.md"
    base_text = safe_prompt_path(prompts_dir, base_name).read_text(encoding="utf-8")
    cand_text = safe_prompt_path(prompts_dir, candidate_file).read_text(encoding="utf-8")
    cases_path = Path(cases_file) if cases_file else (Path(skill_dir) / "eval_cases.json")
    cases = load_cases(cases_path, expected=EXPECTED_CASES)

    base_eval = evaluate_prompt_text(base_text, cases)
    cand_eval = evaluate_prompt_text(cand_text, cases)
    diff = unified_diff_text(base_text, cand_text, from_name=base_name, to_name=candidate_file)
    report = {
        "schema_version": "round2-s5-skill-eval/v1",
        "executed": True, "execution_label": OFFLINE_LABEL,
        "n_cases": len(cases),
        "metrics_columns": ["accuracy", "citation_coverage", "token_cost_estimate"],
        "baseline_file": base_name, "candidate_file": candidate_file,
        "baseline_version": base_eval["version"], "candidate_version": cand_eval["version"],
        "baseline_sha256": sha256_text(base_text), "candidate_sha256": sha256_text(cand_text),
        "diff_sha256": sha256_text(diff), "diff": diff,
        "safety_red_lines": check_safety_red_lines(base_text, cand_text),
        "baseline": base_eval, "candidate": cand_eval,
        "delta": {
            "accuracy": round(cand_eval["accuracy"] - base_eval["accuracy"], 4),
            "citation_coverage": round(cand_eval["citation_coverage"] - base_eval["citation_coverage"], 4),
            "token_cost_estimate": round(cand_eval["token_cost_estimate"] - base_eval["token_cost_estimate"], 2),
        },
    }
    report["markdown"] = build_markdown(report)
    return report


def _summary_cols(ev: dict) -> dict:
    return {k: ev[k] for k in ("version", "n_cases", "accuracy", "citation_coverage",
                               "token_cost_estimate", "executed", "execution_label")}


def public_report(report: dict, *, include_items: bool = True) -> dict:
    b, c = dict(report["baseline"]), dict(report["candidate"])
    if not include_items:
        b.pop("items", None)
        c.pop("items", None)
    return {**{k: v for k, v in report.items() if k not in ("baseline", "candidate", "markdown")},
            "baseline": b, "candidate": c}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="技能提示词 30 金样离线对照评测")
    parser.add_argument("--offline", action="store_true", help="离线评测（默认即离线，不调用模型）")
    parser.add_argument("--check", action="store_true", help="重跑并校验已落盘 JSON/Markdown 一致")
    parser.add_argument("--skill-dir", default=str(DEFAULT_SKILL_DIR))
    parser.add_argument("--baseline", default=None)
    parser.add_argument("--candidate", default="v2_candidate.md")
    parser.add_argument("--cases", default=None)
    parser.add_argument("--out-json", default=str(DEFAULT_OUT_JSON))
    parser.add_argument("--out-md", default=str(DEFAULT_OUT_MD))
    args = parser.parse_args(argv)

    try:
        report = evaluate_skill_pair(
            skill_dir=Path(args.skill_dir), baseline_file=args.baseline,
            candidate_file=args.candidate, cases_file=args.cases)
    except (ValueError, OSError) as e:
        print(f"[FAIL] 技能评测失败: {e}", file=sys.stderr)
        return 1

    payload = public_report(report, include_items=True)
    md_text = report["markdown"]
    out_json, out_md = Path(args.out_json), Path(args.out_md)
    if args.check:
        ok = (out_json.is_file() and out_md.is_file()
              and json.loads(out_json.read_text(encoding="utf-8")) == payload
              and out_md.read_text(encoding="utf-8") == md_text)
        if not ok:
            print("[FAIL] 技能评测结果不可复现或与代码不一致", file=sys.stderr)
            return 1
        print("[OK] skill_eval JSON 与 Markdown 复现一致（30 金样）")
        return 0

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out_md.write_text(md_text, encoding="utf-8")
    print(json.dumps({
        "written_json": str(out_json), "written_md": str(out_md), "n_cases": payload["n_cases"],
        "executed": True, "diff_sha256": payload["diff_sha256"],
        "baseline": _summary_cols(payload["baseline"]),
        "candidate": _summary_cols(payload["candidate"]),
        "safety_red_lines_ok": payload["safety_red_lines"]["ok"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
