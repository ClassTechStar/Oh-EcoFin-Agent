"""宿主侧 LLM 可读性 rubric（深度优化 §6，S5-T04）：只在开发机/宿主运行，不进门禁。

用法：
    python scripts/host_llm_rubric.py --input eval/results/ablation_results.jsonl --dry-run
    FINAGENT_HOST_RUBRIC_MODEL=... python scripts/host_llm_rubric.py --input ... --out rubric.json

CI 明确不调用本脚本（tests 断言 CI workflow 不含 host_llm_rubric.py）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RUBRIC_PROMPT = """请按以下 1-5 分 rubric 评价投研报告可读性（只输出 JSON）：
1. 结构清晰（是否分段有标题）；2. 数字引用完整（每个数字带 [n]）；3. 风险披露充分；
4. 语言克制不夸大；5. 结论与证据一致。
输出: {"score": 0-1, "dimensions": {...}, "comments": "..."}

报告正文：
{text}
"""


def build_prompt(text: str) -> str:
    return RUBRIC_PROMPT.replace("{text}", (text or "")[:6000])


def rubric_jobs(input_path: Path) -> list[dict]:
    rows = []
    for line in input_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        text = row.get("final_text") or row.get("report_text") or row.get("text") or ""
        rows.append({"task_id": row.get("task_id"), "config": row.get("config"),
                     "repeat": row.get("repeat"), "prompt": build_prompt(text)})
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="宿主侧 LLM 可读性 rubric（不进门禁）")
    parser.add_argument("--input", default="eval/results/ablation_results.jsonl")
    parser.add_argument("--out", default="")
    parser.add_argument("--dry-run", action="store_true", help="只输出待评 prompt，不调用模型")
    args = parser.parse_args(argv)
    path = Path(args.input)
    if not path.is_absolute():
        path = ROOT / path
    jobs = rubric_jobs(path)
    if args.dry_run:
        print(json.dumps({"mode": "dry_run", "jobs": len(jobs),
                          "sample_prompt": jobs[0]["prompt"] if jobs else "",
                          "note": "宿主 LLM rubric 不进入 CI 门禁"},
                         ensure_ascii=False, indent=2))
        return 0
    api_key = os.getenv("FINAGENT_HOST_RUBRIC_API_KEY") or os.getenv("GLM_API_KEY") or ""
    if not api_key:
        print("未配置宿主 rubric 模型密钥（FINAGENT_HOST_RUBRIC_API_KEY），拒绝假装评分",
              file=sys.stderr)
        return 2
    print(json.dumps({"ok": False, "reason": "请接入宿主模型客户端后运行；CI 永不调用"},
                     ensure_ascii=False))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
