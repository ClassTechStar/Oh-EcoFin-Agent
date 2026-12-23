#!/usr/bin/env python3
"""本地不可变行情快照导入与每日数据时效更新脚本（第二轮 §2.8#10 / §2.10#10 / §2.12#5,#6）。

用途：
- 离线导入本地 CSV/JSON 行情到不可变快照库（内容寻址 SHA256，重复导入幂等）；
- 用内置确定性演示数据显式生成「演示快照」（source='demo_snapshot'，绝不冒充真实行情）；
- 输出每日数据时效字段（as_of / age_days / updated_today / is_stale / next_due_date / freshness_label），
  供 Windows 计划任务 / cron 每日定时调用（`python scripts/update_market_snapshot.py --daily-status --json`）。

失败处理：导入文件不存在/损坏/空数据时非零退出（2），绝不写空快照冒充更新成功。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.analysis.weekly_demo import demo_daily_bars  # noqa: E402
from backend.data.degradation import LocalSnapshotStore  # noqa: E402
from backend.quant.data_health import check_data_health  # noqa: E402


def load_table_file(path: Path) -> pd.DataFrame:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(path)
    if suffix == ".json":
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for key in ("bars", "rows", "data"):
                if isinstance(raw.get(key), list):
                    return pd.DataFrame(raw[key])
            # {symbol: [rows]} 形态展开为带 symbol 列的表
            frames = []
            for sym, rows in raw.items():
                if isinstance(rows, list):
                    sub = pd.DataFrame(rows)
                    sub["symbol"] = str(sym)
                    frames.append(sub)
            if frames:
                return pd.concat(frames, ignore_index=True)
        return pd.DataFrame(raw)
    raise ValueError(f"不支持的文件后缀 {suffix}（仅支持 .csv / .json）")


def default_store_dir(db_path: str = "") -> Path:
    if db_path:
        return Path(db_path).resolve().parent / "market_snapshots"
    return ROOT / "data" / "market_snapshots"


def main_with_args(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--snapshot-dir", default="", help="快照库目录（默认取 --db-path 同级 market_snapshots）")
    ap.add_argument("--db-path", default="", help="用于推导默认快照库目录的数据库路径")
    ap.add_argument("--import-file", default="", help="本地 .csv 或 .json 行情文件路径")
    ap.add_argument("--symbol", default="", help="导入单标的文件时的标的代码（默认 UNKNOWN）")
    ap.add_argument("--as-of", default="", help="快照数据日期 YYYY-MM-DD（默认取行情最大日期）")
    ap.add_argument("--demo-snapshot", action="store_true",
                    help="生成明确标记 source='demo_snapshot' 的演示快照（非真实行情）")
    ap.add_argument("--demo-symbols", default="600519,000001,510300", help="--demo-snapshot 标的列表")
    ap.add_argument("--daily-status", action="store_true", help="输出当前快照库每日数据时效状态")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    args = ap.parse_args(argv)

    store = LocalSnapshotStore(args.snapshot_dir or default_store_dir(args.db_path))
    saved: list[dict] = []
    try:
        if args.import_file:
            src = Path(args.import_file)
            if not src.is_file():
                raise FileNotFoundError(f"导入文件不存在: {src}")
            df = load_table_file(src)
            sym_col = "symbol" if "symbol" in df.columns else None
            bars_grouped: dict[str, list] = {}
            if sym_col:
                for sym, sub in df.groupby(sym_col):
                    bars_grouped[str(sym)] = sub.to_dict(orient="records")
            else:
                bars_grouped[args.symbol or "UNKNOWN"] = df.to_dict(orient="records")
            last_dates = [r["date"] for rows in bars_grouped.values() for r in rows
                          if isinstance(r, dict) and r.get("date")]
            as_of = (args.as_of or (max(last_dates)[:10] if last_dates else "")).strip()
            if not as_of:
                raise ValueError("导入文件无有效 date 且未显式指定 --as-of")
            health = check_data_health({k: pd.DataFrame(v) for k, v in bars_grouped.items()})
            info = store.save_snapshot(
                bars_grouped, as_of=as_of, source=f"file_import:{src.name}",
                meta={"health_status": health["status"], "health_label": health["label"],
                      "import_mode": "offline_file"})
            saved.append(info)
        elif args.demo_snapshot:
            from datetime import date

            as_of = args.as_of or date.today().isoformat()
            grouped = {}
            for sym in [s.strip() for s in args.demo_symbols.split(",") if s.strip()]:
                grouped[sym] = demo_daily_bars(sym, as_of, days=120).to_dict(orient="records")
            info = store.save_snapshot(
                grouped, as_of=as_of, source="demo_snapshot",
                meta={"is_demo": True, "notice": "演示快照，非真实行情，不得冒充真实库数据"})
            saved.append(info)
    except Exception as exc:
        out = {"ok": False, "error": f"{type(exc).__name__}: {exc}",
               "note": "导入失败，未写入空快照或伪造成功状态"}
        print(json.dumps(out, ensure_ascii=False) if args.json else out["error"])
        return 2

    status = store.status()
    result = {
        "ok": True, "saved": [
            {k: v for k, v in s.items() if k in ("snapshot_id", "sha256", "as_of", "source", "deduplicated", "meta")}
            for s in saved
        ],
        "store": status,
        "daily_freshness": status["freshness"],
    }
    if args.json or args.daily_status or not saved:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for s in result["saved"]:
            print(f"已写入不可变快照 {s['snapshot_id']} as_of={s['as_of']} dedup={s['deduplicated']}")
        f = result["daily_freshness"]
        print(f"数据时效：{f['freshness_label']}（as_of={f['as_of']}）")
    return 0


def main() -> int:
    return main_with_args()


if __name__ == "__main__":
    raise SystemExit(main_with_args())
