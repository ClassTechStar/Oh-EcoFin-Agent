"""抓取公开指数日频金样（方案 §7）：沪深300 近 10 年日线，落 CSV + SHA256 元数据。

数据源与字段口径（实测核验）：
- 主源：腾讯证券公开日 K 接口 `https://web.ifzq.gtimg.cn/appstock/app/fqkline/get`（sh000300）。
  单次请求条数上限约 640，故按 4 个互不重叠的自然时间段分页拉取（每段 <640 个交易日）合并去重；
- 返回每行布局 `[date, open, close, high, low, volume]`（显式按位置解析后校验 OHLC 高低关系，
  防止 open/close 顺序错配）；指数日 K 不提供可靠成交额时不编造 amount 列，保留回测所需 OHLCV；
- 固定白名单主机与 symbol，不接受任意 URL 参数（零 SSRF 面），`httpx trust_env=False` 直连，
  超时与响应大小上限受控；抓取为一次性显式动作，评测与单测只读本地 CSV，从不联网。
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSV = ROOT / "tests" / "fixtures" / "public_index_10y.csv"
DEFAULT_META = ROOT / "tests" / "fixtures" / "public_index_10y.metadata.json"
ENDPOINT = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
SECID = "sh000300"
SYMBOL = "000300"
BEG = "2016-12-23"
END = "2026-12-23"
WINDOWS = (
    ("2016-12-23", "2019-06-30"),
    ("2019-07-01", "2021-12-31"),
    ("2022-01-01", "2024-06-30"),
    ("2024-07-01", "2026-12-23"),
)
MAX_BARS_PER_WINDOW = 640
MAX_RESPONSE_BYTES = 5 * 1024 * 1024


def _fetch_window(client: httpx.Client, start: str, end: str) -> tuple[list[dict], str]:
    params = {"param": f"{SECID},day,{start},{end},{MAX_BARS_PER_WINDOW},qfq"}
    response = client.get(ENDPOINT, params=params)
    response.raise_for_status()
    if len(response.content) > MAX_RESPONSE_BYTES:
        raise ValueError(f"响应超过大小上限 {MAX_RESPONSE_BYTES} 字节")
    payload = response.json()
    if payload.get("code") != 0:
        raise ValueError(f"公开接口业务错误: code={payload.get('code')} msg={payload.get('msg')}")
    node = (payload.get("data") or {}).get(SECID) or {}
    klines = node.get("day") or node.get("qfqday") or []
    if not klines:
        raise ValueError(f"窗口 {start}~{end} 未返回 day K 线")
    rows = []
    for item in klines:
        if len(item) < 6:
            raise ValueError(f"K 线字段不足: {item}")
        rows.append({
            "date": str(item[0])[:10], "open": float(item[1]), "close": float(item[2]),
            "high": float(item[3]), "low": float(item[4]), "volume": float(item[5]),
        })
    return rows, str(response.url)


def fetch_csi300_daily() -> tuple[pd.DataFrame, list[str]]:
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    all_rows: list[dict] = []
    urls: list[str] = []
    with httpx.Client(trust_env=False, timeout=25.0, follow_redirects=False,
                      headers=headers) as client:
        for start, end in WINDOWS:
            rows, url = _fetch_window(client, start, end)
            all_rows.extend(rows)
            urls.append(url)
    df = pd.DataFrame(all_rows)
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    df = df.drop_duplicates("date").sort_values("date").reset_index(drop=True)
    return df, urls


def validate_ohlcv(df: pd.DataFrame) -> None:
    if len(df) < 2000:
        raise ValueError(f"行数 {len(df)} 不足 10 年量级（须 ≥2000 个交易日）")
    if not ((df["high"] >= df[["open", "close", "low"]].max(axis=1) - 1e-6).all()
            and (df["low"] <= df[["open", "close", "high"]].min(axis=1) + 1e-6).all()):
        raise ValueError("OHLC 高低开收关系不成立（疑似字段顺序错配）")
    if (df[["open", "high", "low", "close"]] <= 0).any().any() or (df["volume"] < 0).any():
        raise ValueError("价格必须为正、成交量不得为负")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_fixture(csv_path: Path, meta_path: Path) -> dict:
    df, source_urls = fetch_csi300_daily()
    validate_ohlcv(df)
    csv_text = df.to_csv(index=False, float_format="%.4f", lineterminator="\n") + "\n"
    csv_bytes = csv_text.encode("utf-8")
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path.write_bytes(csv_bytes)
    fetched_at = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    meta = {
        "symbol": SYMBOL, "name": "沪深300", "tencent_code": SECID, "asset_type": "index_daily",
        "adjust": "none（指数点位；接口 qfq 参数对指数不产生影响）",
        "source_provider": "腾讯证券公开行情接口（web.ifzq.gtimg.cn）",
        "endpoint": ENDPOINT, "source_urls": source_urls, "windows": [list(w) for w in WINDOWS],
        "fetched_at": fetched_at, "rows": len(df),
        "first_date": df["date"].iloc[0], "last_date": df["date"].iloc[-1],
        "sha256": sha256_bytes(csv_bytes), "columns": list(df.columns),
        "usage_and_license_note": "公开指数日频行情，仅用于课堂教学研究与离线复现；数据版权归原数据提供方，随仓库固化的快照不实时更新。",
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


def check_fixture(csv_path: Path, meta_path: Path) -> tuple[bool, str]:
    if not csv_path.is_file() or not meta_path.is_file():
        return False, "缺少 CSV 或元数据文件"
    raw = csv_path.read_bytes()
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if sha256_bytes(raw) != meta["sha256"]:
        return False, "CSV SHA256 与元数据不符"
    df = pd.read_csv(csv_path)
    if len(df) != int(meta["rows"]) or list(df.columns) != meta["columns"]:
        return False, "行数或列契约与元数据不符"
    try:
        validate_ohlcv(df)
    except ValueError as e:
        return False, str(e)
    span_days = (pd.Timestamp(df["date"].iloc[-1]) - pd.Timestamp(df["date"].iloc[0])).days
    if span_days < int(365 * 9.5):
        return False, f"日期跨度 {span_days} 天不足 9.5 年"
    return True, f"rows={len(df)} span_days={span_days} sha256={meta['sha256'][:16]}..."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="公开指数十年日频金样抓取/核验")
    parser.add_argument("--csv", default=str(DEFAULT_CSV))
    parser.add_argument("--metadata", default=str(DEFAULT_META))
    parser.add_argument("--check", action="store_true", help="离线校验已固化 CSV 与元数据（不联网）")
    args = parser.parse_args(argv)
    csv_path, meta_path = Path(args.csv), Path(args.metadata)
    if args.check:
        ok, msg = check_fixture(csv_path, meta_path)
        print(("[OK] " if ok else "[FAIL] ") + msg)
        return 0 if ok else 1
    meta = write_fixture(csv_path, meta_path)
    print(json.dumps({"rows": meta["rows"], "first_date": meta["first_date"],
                      "last_date": meta["last_date"], "sha256": meta["sha256"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
