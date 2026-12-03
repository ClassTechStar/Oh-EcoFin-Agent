#!/usr/bin/env python3
"""每日复盘 CLI。

手动补跑（不做 15:30 时刻拦截）：
    python scripts/daily_review.py --date 2026-12-04 --symbols 600519,000001

定时任务（交易日 15:30 前或非交易日明确跳过）：
    python scripts/daily_review.py --scheduled

不配 Webhook 时仅写 SQLite 与 data/reviews/*.md|json，delivery=not_configured。
Webhook 可用 FINAGENT_DAILY_REVIEW_WEBHOOK / --webhook-url 配置，类型支持
generic（默认）、dingtalk、wecom、slack。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.memory.daily_review import DailyReviewService  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="A 股自选股每日复盘")
    parser.add_argument("--date", dest="review_date", default="",
                        help="复盘日期 YYYY-MM-DD 或 YYYYMMDD，默认今天")
    parser.add_argument("--symbols", default="",
                        help="6 位代码，逗号/空格分隔；省略则读环境变量/最近复盘/决策标的")
    parser.add_argument("--scheduled", action="store_true",
                        help="启用交易日 15:30 门槛；历史日期补跑不受当前时刻限制")
    parser.add_argument("--force", "--rerun", dest="rerun", action="store_true",
                        help="强制重新分析并覆盖同日同标的记录")
    parser.add_argument("--db", default="", help="SQLite 路径，默认 data/finagent.db")
    parser.add_argument("--out", default="", help="Markdown/JSON 输出目录")
    parser.add_argument("--webhook-url", default="", help="Webhook URL（也可用环境变量）")
    parser.add_argument("--webhook-type", default="",
                        choices=("", "generic", "dingtalk", "wecom", "slack"),
                        help="Webhook 报文类型")
    parser.add_argument("--no-news", action="store_true", help="跳过新闻维度")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON 报告")
    return parser


async def _run(args: argparse.Namespace) -> dict:
    from backend.config import load_settings
    from backend.db import Database

    settings = load_settings()
    db_path = args.db or settings.db_path
    db = Database(db_path)
    service = DailyReviewService(
        db=db,
        settings=settings,
        include_news=not args.no_news,
        output_dir=args.out or None,
        webhook_url=args.webhook_url or None,
        webhook_type=args.webhook_type or None,
    )
    symbols = args.symbols or None
    review_date = args.review_date or None
    return await service.run(
        review_date,
        symbols,
        scheduled=args.scheduled,
        rerun=args.rerun,
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = asyncio.run(_run(args))
    except Exception as exc:
        print(f"每日复盘启动失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    else:
        summary = report.get("summary", {})
        print(
            f"date={report.get('review_date')} status={report.get('status')} "
            f"total={summary.get('total', 0)} succeeded={summary.get('succeeded', 0)} "
            f"failed={summary.get('failed', 0)} delivery={report.get('delivery_status')}"
        )
        if report.get("reason"):
            print(f"skip_reason={report['reason']}")
        if report.get("delivery_error"):
            print(f"delivery_error={report['delivery_error']}", file=sys.stderr)
        for symbol, path in (report.get("outputs") or {}).items():
            print(f"{symbol}={path}")
        for item in report.get("results", []):
            if item.get("status") == "error":
                print(f"{item['symbol']}: {item.get('error', '')}", file=sys.stderr)

    if report.get("status") == "failed":
        return 1
    if report.get("status") == "partial":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
