"""北极星指标汇总（深度优化 §15，S5-T12）：七项指标统一来源；无法采集显式「未采集」不填 0。

用法：python scripts/north_star_report.py [--db data/finagent.db] [--out docs/bench/north_star.json]
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

NOT_COLLECTED = "未采集"
BASELINE = ROOT / "docs" / "optimization" / "complexity_baseline.json"
STARTUP = ROOT / "docs" / "bench" / "startup_local.json"


def _item(value, source: str, status: str = "ok", note: str = "") -> dict:
    return {"value": value, "source": source, "status": status, "note": note}


def _query(db_path: Path, sql: str, params: tuple = ()) -> list[dict]:
    if not db_path.is_file():
        return []
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def collect(db_path: Path) -> dict:
    metrics: dict[str, dict] = {}

    # 1. 冷启动 S2/S4
    if STARTUP.is_file():
        data = json.loads(STARTUP.read_text(encoding="utf-8"))
        metrics["cold_start"] = _item(
            {"stage": data.get("stage"), "cold_start_ms": data.get("cold_start_ms"),
             "rss_mb": data.get("rss_mb")},
            "docs/bench/startup_local.json（scripts/bench_startup.py）",
            note="Android 模拟器指标见 docs/bench/startup.md（未实测时显式标注）")
    else:
        metrics["cold_start"] = _item(NOT_COLLECTED, "docs/bench/startup_local.json",
                                      "not_collected")

    # 2. 研究会话恢复率
    rows = _query(db_path, "SELECT status, COUNT(*) AS c FROM research_sessions GROUP BY status")
    total = sum(int(row["c"]) for row in rows)
    completed = sum(int(row["c"]) for row in rows if row["status"] == "completed")
    if total:
        metrics["research_session_recovery_rate"] = _item(
            round(completed / total, 4), "research_sessions.status",
            note=f"completed {completed}/{total}（含 interrupted 可续跑标记）")
    else:
        metrics["research_session_recovery_rate"] = _item(
            NOT_COLLECTED, "research_sessions", "not_collected")

    # 3. G1–G5 阻断后的修复率（audit_events 记录修复动作；无记录则未采集）
    blocked = _query(db_path, "SELECT COUNT(*) AS c FROM reports WHERE status='blocked'")
    repaired = _query(db_path, "SELECT COUNT(*) AS c FROM audit_events WHERE event='repair'")
    blocked_count = int(blocked[0]["c"]) if blocked else 0
    repaired_count = int(repaired[0]["c"]) if repaired else 0
    if blocked_count:
        metrics["gate_block_repair_rate"] = _item(
            round(min(repaired_count, blocked_count) / blocked_count, 4),
            "reports(status=blocked) + audit_events(event=repair)",
            note=f"blocked={blocked_count}, repair_events={repaired_count}")
    else:
        metrics["gate_block_repair_rate"] = _item(NOT_COLLECTED, "reports/audit_events",
                                                  "not_collected")

    # 4. MCP 调用成功率与来源字段完整率
    rows = _query(db_path, "SELECT ok, status FROM mcp_calls")
    if rows:
        ok_rows = [row for row in rows if int(row.get("ok") or 0) == 1]
        metrics["mcp_success_rate"] = _item(
            round(len(ok_rows) / len(rows), 4), "mcp_calls", note=f"calls={len(rows)}")
        metrics["mcp_provenance_completeness"] = _item(
            1.0 if all(str(row.get("status") or "ok") != "missing_provenance" for row in rows)
            else 0.0, "mcp_calls + adapter._compliant",
            note="每次调用统一由 adapter._compliant 附加 provenance（契约测试守护）")
    else:
        metrics["mcp_success_rate"] = _item(NOT_COLLECTED, "mcp_calls", "not_collected")
        metrics["mcp_provenance_completeness"] = _item(
            NOT_COLLECTED, "mcp_calls", "not_collected")

    # 5. Lessons 验证命中率
    rows = _query(db_path, "SELECT status, COUNT(*) AS c FROM lessons GROUP BY status")
    total = sum(int(row["c"]) for row in rows)
    validated = sum(int(row["c"]) for row in rows if row["status"] == "validated")
    if total:
        metrics["lessons_hit_rate"] = _item(
            round(validated / total, 4), "lessons.status", note=f"validated {validated}/{total}")
    else:
        metrics["lessons_hit_rate"] = _item(NOT_COLLECTED, "lessons", "not_collected")

    # 6. CI 分钟 / PR（仅 CI 平台可得；本地无法采集显式标注）
    ci_minutes = os.getenv("FINAGENT_NS_CI_MINUTES_PER_PR", "")
    metrics["ci_minutes_per_pr"] = (
        _item(float(ci_minutes), "CI 平台统计（FINAGENT_NS_CI_MINUTES_PER_PR）")
        if ci_minutes else _item(NOT_COLLECTED, "GitHub Actions（本地不可采集）",
                                 "not_collected"))

    # 7. 复杂度基线条目数（只缩不涨）
    if BASELINE.is_file():
        data = json.loads(BASELINE.read_text(encoding="utf-8"))
        functions = data.get("functions", data)
        metrics["complexity_baseline_entries"] = _item(
            len(functions), "docs/optimization/complexity_baseline.json",
            note="只缩不涨；scripts/verify_complexity_budget.py 门禁")
    else:
        metrics["complexity_baseline_entries"] = _item(NOT_COLLECTED,
                                                       "complexity_baseline.json",
                                                       "not_collected")
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="北极星指标汇总（S5-T12）")
    parser.add_argument("--db", default=str(ROOT / "data" / "finagent.db"))
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    payload = {"kind": "north-star", "metrics": collect(Path(args.db))}
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out)
        if not out.is_absolute():
            out = ROOT / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
