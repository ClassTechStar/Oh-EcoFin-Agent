"""三档数据源降级链与本地不可变行情快照库（第二轮 §12 / §2.6#5 / §2.10#10 / §2.12#5,#6）。

三档降级顺序（严格逐级，不越级）：
1. ``online`` 在线源组：AKShare → 东方财富 → 同花顺（三家并发探测、按优先级取首个可用者；
   部分源可用即命中第 1 档，绝不越级降级到快照）；
2. ``snapshot`` 本地最近不可变快照：按 ``as_of`` 取最近一份覆盖该标的且 ≤ 目标日期的快照；
3. ``demo`` DEMO 演示数据：确定性合成演示序列，强制 ``is_demo=True``、``is_degraded=True`` 并如实显示
   ``as_of`` 与降级声明；缺真实数据库/快照时仅 DEMO 可跑，真实回测绝不伪造。

诚实性约束：``as_of`` 永远是**数据自身的时间戳**，``checked_at`` 才是本次检查墙钟时间，绝不混写。
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import re
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from backend.analysis.weekly_demo import demo_daily_bars

ONLINE_PRIORITY = ("akshare", "eastmoney", "hithink")
ONLINE_NAMES = {"akshare": "AKShare", "eastmoney": "东方财富", "hithink": "同花顺"}
TIER_NAMES = {1: "在线行情源", 2: "最近不可变快照", 3: "DEMO 演示数据"}
TIER_KEYS = {1: "online", 2: "snapshot", 3: "demo"}

_TICKER_RE = re.compile(r"^[0-9A-Za-z]{1,12}$")

#: 测试/课堂外部注入接缝（非 HTTP 入参，外部请求无法伪造在线源状态）
ONLINE_FETCHER_OVERRIDES: dict[str, Callable[[str], Any]] = {}

SNAPSHOT_NO_DB_NOTE = (
    "无真实数据库/快照时仅 DEMO 可跑，真实回测不伪造：当在线源与本地不可变快照均不可用时，"
    "仅返回明确标记 DEMO 的演示序列用于教学界面与契约联调，不得当作真实历史行情做回测或收益宣称。")


def validate_ticker(ticker: Any) -> str:
    t = str(ticker or "").strip()
    if not _TICKER_RE.fullmatch(t):
        raise ValueError(f"ticker 非法（仅允许 1–12 位字母或数字，防路径注入）: {ticker!r}")
    return t


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _opt_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        val = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(val) else round(val, 6)


def _norm_bar_row(r: Any) -> dict[str, Any] | None:
    if not isinstance(r, dict) or r.get("close") is None or r.get("date") is None:
        return None
    close = _opt_float(r["close"])
    if close is None or close <= 0:
        return None
    item: dict[str, Any] = {"date": str(r["date"])[:10], "close": close}
    for col in ("open", "high", "low", "volume", "amount"):
        val = _opt_float(r.get(col))
        if val is not None:
            item[col] = val
    return item


def _norm_bars(rows: Any) -> list[dict[str, Any]]:
    """把 DataFrame / dict 列表规整为按 date 升序、含 date 与数值 close 的字典列表。"""
    if isinstance(rows, pd.DataFrame):
        rows = rows.to_dict(orient="records")
    if not isinstance(rows, list):
        raise ValueError("行情 bars 必须是 DataFrame 或字典列表")
    out = [item for item in (_norm_bar_row(r) for r in rows) if item is not None]
    out.sort(key=lambda x: x["date"])
    return out


def _filter_until(rows: list[dict], trade_date: str | None) -> list[dict]:
    if not trade_date:
        return list(rows)
    return [r for r in rows if str(r["date"]) <= trade_date]


# ---------- 每日数据时效字段 ----------


def daily_freshness(as_of: str | None, *, today: date | None = None,
                    max_age_days: int = 1, is_demo: bool = False) -> dict[str, Any]:
    """每日数据时效结构：as_of / age_days / updated_today / is_stale / next_due_date / label。"""
    ref_today = today or datetime.now(UTC).date()
    raw = str(as_of or "").strip()
    d: date | None = None
    if len(raw) >= 10:
        try:
            d = date.fromisoformat(raw[:10])
        except ValueError:
            d = None
    max_age = max(0, int(max_age_days))
    if d is None:
        return {
            "as_of": "", "age_days": None, "updated_today": False, "is_stale": True,
            "freshness_level": "missing", "max_age_days": max_age,
            "next_due_date": ref_today.isoformat(), "checked_on": ref_today.isoformat(),
            "freshness_label": "无 as_of 时间戳（时效未知）",
        }
    age = (ref_today - d).days
    stale = bool(is_demo) or age > max_age
    level = "demo" if is_demo else ("fresh" if not stale else "stale")
    label = ("DEMO 演示数据（非真实时效行情）" if is_demo
             else ("今日数据已更新" if age == 0 else (f"数据在 {max_age} 天有效期内" if not stale
                                                    else f"数据已滞后 {age} 天，建议运行每日快照更新")))
    next_due = date.fromordinal(ref_today.toordinal() + 1)
    return {
        "as_of": d.isoformat(), "age_days": int(age), "updated_today": bool(age == 0),
        "is_stale": stale, "freshness_level": level, "max_age_days": max_age,
        "next_due_date": next_due.isoformat(), "checked_on": ref_today.isoformat(),
        "freshness_label": label,
    }


# ---------- 本地不可变内容寻址快照库 ----------


class LocalSnapshotStore:
    """只增不改的行情快照库：blobs/<sha2>/<sha>.json 写入一次永不覆盖，index.json 原子替换。"""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.blobs_dir = self.root / "blobs"
        self.index_path = self.root / "index.json"

    def _read_index(self) -> list[dict[str, Any]]:
        if not self.index_path.is_file():
            return []
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []
        entries = data.get("snapshots") if isinstance(data, dict) else None
        return list(entries) if isinstance(entries, list) else []

    def _write_index(self, entries: list[dict[str, Any]]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        payload = {"schema_version": "1.0", "immutable_blobs": True,
                   "updated_at": _now_iso(), "snapshots": entries}
        tmp = self.index_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.index_path)

    def save_snapshot(self, data: Any, *, as_of: str, source: str = "manual_import",
                      meta: dict[str, Any] | None = None, symbol: str | None = None) -> dict[str, Any]:
        """导入一个不可变快照；内容哈希相同则幂等复用原快照不重复写索引。"""
        as_of_d = date.fromisoformat(str(as_of)[:10]).isoformat()
        symbols: dict[str, list[dict]] = {}
        if isinstance(data, pd.DataFrame) and "symbol" in data.columns:
            for sym, sub in data.groupby("symbol"):
                symbols[str(sym)] = _norm_bars(sub)
        elif isinstance(data, dict) and not ("date" in data and "close" in data):
            for sym, rows in data.items():
                symbols[str(sym)] = _norm_bars(rows)
        else:
            sym = str(symbol or "UNKNOWN")
            symbols[sym] = _norm_bars(data)
        symbols = {k: v for k, v in symbols.items() if v}
        if not symbols:
            raise ValueError("快照内容为空或无有效 close/date 行情行，拒绝保存")

        core = {"as_of": as_of_d, "source": str(source or "manual_import")[:80], "symbols": symbols}
        digest = hashlib.sha256(
            json.dumps(core, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        blob_rel = f"blobs/{digest[:2]}/{digest}.json"
        blob_path = self.root / blob_rel
        if not blob_path.is_file():
            blob_path.parent.mkdir(parents=True, exist_ok=True)
            blob_path.write_text(json.dumps(core, ensure_ascii=False, sort_keys=True) + "\n",
                                 encoding="utf-8")

        entries = self._read_index()
        existing = next((e for e in entries if e.get("sha256") == digest), None)
        created_at = _now_iso()
        if existing is None:
            entry = {
                "snapshot_id": f"snap_{digest[:12]}", "sha256": digest, "file": blob_rel,
                "as_of": as_of_d, "source": core["source"], "created_at": created_at,
                "symbols": sorted(symbols.keys()),
                "row_counts": {k: len(v) for k, v in sorted(symbols.items())},
                "meta": dict(meta or {}),
            }
            entries.append(entry)
            self._write_index(entries)
            return {**entry, "deduplicated": False}
        return {**existing, "deduplicated": True}

    def _ordered_candidates(self, max_date: str | None) -> list[tuple[int, dict[str, Any]]]:
        """优先取 as_of <= max_date 的快照（防把事后新快照截断后冒充当时已有快照）。"""
        entries = self._read_index()
        paired = list(enumerate(entries))
        if max_date:
            prior = [p for p in paired if str(p[1].get("as_of") or "") <= max_date]
            if prior:
                paired = prior
        return sorted(paired, key=lambda p: (str(p[1].get("as_of") or ""), p[0]), reverse=True)

    def load_latest(self, *, symbol: str | None = None,
                    max_date: str | None = None) -> dict[str, Any] | None:
        """按 (as_of 日期, 写入顺序) 取目标日前最近一份可用快照；严格截断到 <= max_date 防未来数据泄露。"""
        ordered = self._ordered_candidates(max_date)
        for _, entry in ordered:
            blob_path = self.root / str(entry.get("file") or "")
            if not blob_path.is_file():
                continue
            try:
                payload = json.loads(blob_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            all_symbols = payload.get("symbols") or {}
            if symbol is not None:
                raw_bars = all_symbols.get(str(symbol))
                if raw_bars is None:
                    raw_bars = all_symbols.get(str(symbol).zfill(6))
                if raw_bars is None:
                    continue
                bars = _filter_until(raw_bars, max_date)
            else:
                bars = []
                for sym_rows in all_symbols.values():
                    bars.extend(_filter_until(sym_rows, max_date))
                bars.sort(key=lambda x: x["date"])
            if bars:
                return {
                    "snapshot_id": entry.get("snapshot_id"), "sha256": entry.get("sha256"),
                    "as_of": str(payload.get("as_of") or entry.get("as_of") or "")[:10],
                    "source": str(payload.get("source") or entry.get("source") or "snapshot"),
                    "symbol": symbol, "bars": bars,
                    "last_bar_date": bars[-1]["date"], "row_count": len(bars),
                    "snapshot_as_of": str(entry.get("as_of") or "")[:10],
                }
        return None

    def status(self) -> dict[str, Any]:
        entries = self._read_index()
        latest_as_of = max((str(e.get("as_of") or "") for e in entries), default="")
        return {
            "dir": str(self.root), "exists": self.root.is_dir(), "snapshots_count": len(entries),
            "latest_as_of": latest_as_of,
            "freshness": daily_freshness(latest_as_of, max_age_days=1) if latest_as_of else daily_freshness(""),
        }


# ---------- 默认在线源取数器（公开请求禁代理 + 超时 + 最大字节） ----------

_MAX_ONLINE_BYTES = 2 * 1024 * 1024


def _fetch_eastmoney_public(symbol: str, timeout: float = 2.5) -> list[dict]:
    import httpx

    secid = ("1." if symbol.startswith(("6", "5", "9")) else "0.") + symbol
    url = ("https://push2his.eastmoney.com/api/qt/stock/kline/get"
           f"?secid={secid}&fields1=f1,f2&fields2=f51,f53&klt=101&fqt=1&end=20500101&lmt=160")
    with httpx.Client(trust_env=False, timeout=timeout,
                      headers={"User-Agent": "Mozilla/5.0 Oh-EcoFin-Edu/1.0"}) as client:
        resp = client.get(url)
        if resp.status_code != 200:
            raise ValueError(f"东方财富接口 HTTP {resp.status_code}")
        if len(resp.content) > _MAX_ONLINE_BYTES:
            raise ValueError("东方财富响应超过最大字节上限")
        payload = resp.json()
    klines = (payload.get("data") or {}).get("klines") or []
    if not klines:
        raise ValueError("东方财富返回空 K 线（该标的非 A 股代码或接口未返回数据）")
    rows = []
    for line in klines:
        parts = str(line).split(",")
        if len(parts) >= 3:
            rows.append({"date": parts[0], "close": float(parts[2])})
    return rows


def _fetch_akshare_public(symbol: str) -> list[dict]:
    try:
        import akshare as ak  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ValueError("未安装 akshare 包（环境依赖未启用）") from exc
    df = ak.stock_zh_a_hist(symbol=symbol, period="daily", adjust="hfq")
    return _norm_bars(df.rename(columns={"日期": "date", "收盘": "close"}))


def build_default_online_fetchers(hithink_caller: Callable[[str], Any] | None = None) -> dict[str, Callable]:
    def _ak(s: str):
        return _fetch_akshare_public(s)

    def _em(s: str):
        return _fetch_eastmoney_public(s)

    def _hithink(s: str):
        if hithink_caller is None:
            raise ValueError("同花顺接口未启用或未提供只读调用器（需开启配置并配置 API Key）")
        return hithink_caller(s)

    return {"akshare": _ak, "eastmoney": _em, "hithink": _hithink}


# ---------- 三档降级主逻辑 ----------


def _probe_fail_entry(base: dict, t0: float, reason: str) -> dict[str, Any]:
    return {
        **base, "available": False, "reason": reason,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 2), "as_of": "", "bars": [],
    }


def _probe_one_online(source_id: str, fetcher: Callable, ticker: str,
                      trade_date: str | None, timeout_s: float) -> dict[str, Any]:
    t0 = time.perf_counter()
    base = {"id": source_id, "name": ONLINE_NAMES[source_id]}
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        fut = pool.submit(fetcher, ticker)
        raw = fut.result(timeout=timeout_s)
        bars = _filter_until(_norm_bars(raw), trade_date)
        if not bars:
            raise ValueError("在线源返回空行情或目标日前无有效收盘数据")
        return {
            **base, "available": True, "reason": "在线源返回有效行情",
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            "as_of": str(bars[-1]["date"]), "bars": bars,
        }
    except concurrent.futures.TimeoutError:
        return _probe_fail_entry(base, t0, f"请求超时（>{timeout_s:.1f}s）")
    except Exception as exc:
        return _probe_fail_entry(base, t0, f"{type(exc).__name__}: {str(exc)[:160]}")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _probe_online_sources(ticker: str, trade_date: str | None, online_fetchers: dict[str, Callable],
                          timeout_s: float) -> list[dict[str, Any]]:
    """并发探测三家在线源并等齐结果（每源独立超时上限；总等待不随源数线性累加）。"""
    timeout_s = min(max(float(timeout_s), 0.2), 10.0)
    t0 = time.perf_counter()
    results: dict[str, dict] = {}
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=len(ONLINE_PRIORITY))
    try:
        futures = {pool.submit(_probe_one_online, sid, online_fetchers[sid], ticker, trade_date, timeout_s): sid
                   for sid in ONLINE_PRIORITY if sid in online_fetchers}
        for fut in concurrent.futures.as_completed(futures, timeout=timeout_s + 1.0):
            res = fut.result()
            results[res["id"]] = res
    except concurrent.futures.TimeoutError:
        pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    out = []
    for sid in ONLINE_PRIORITY:
        if sid in results:
            out.append(results[sid])
        elif sid in online_fetchers:
            out.append({
                "id": sid, "name": ONLINE_NAMES[sid], "available": False,
                "reason": "在线源并发探测超时未完成", "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                "as_of": "", "bars": [],
            })
    return out


def _build_tiers_summary(online_rows: list[dict], online_skipped_reason: str,
                         snap_probe: dict | None, snap_reason: str,
                         winner_tier: int, snapshot_as_of: str) -> list[dict]:
    checked_at = _now_iso()
    online_ok = [r for r in online_rows if r["available"]]
    online_avail = bool(online_ok)
    tier1 = {
        "tier_index": 1, "tier": "online", "name": TIER_NAMES[1],
        "available": online_avail, "hit": winner_tier == 1,
        "reason": (f"命中在线源：{ONLINE_NAMES[online_ok[0]['id']]}" if winner_tier == 1
                   else (online_skipped_reason or (f"{len(online_ok)} 家在线源可用，但本档未作为降级终点"
                        if online_avail else "AKShare/东财/同花顺三家在线源均不可用"))),
        "as_of": online_ok[0]["as_of"] if online_ok else "",
        "checked_at": checked_at,
        "sources": [{k: v for k, v in r.items() if k != "bars"} for r in online_rows],
    }
    snap_avail = snap_probe is not None
    tier2 = {
        "tier_index": 2, "tier": "snapshot", "name": TIER_NAMES[2],
        "available": snap_avail, "hit": winner_tier == 2,
        "reason": (f"在线源全部不可用，降级命中本地快照（as_of={snap_probe['as_of']}）" if winner_tier == 2
                   else ("可用但未命中（更高优先级档位已生效）" if snap_avail
                         else (snap_reason or "本地无可用不可变快照"))),
        "as_of": snapshot_as_of if snap_avail else "",
        "checked_at": checked_at,
    }
    tier3 = {
        "tier_index": 3, "tier": "demo", "name": TIER_NAMES[3],
        "available": True, "hit": winner_tier == 3,
        "reason": ("在线源与本地快照均不可用，降级到 DEMO 演示数据保底" if winner_tier == 3
                   else "可用但未命中（更高优先级档位已生效）"),
        "as_of": "",  # 由主函数补 DEMO 序列实际末日日期，绝不写墙钟冒充行情日期
        "checked_at": checked_at,
    }
    return [tier1, tier2, tier3]


def _lookup_snapshot(snapshot_store: LocalSnapshotStore | None, ticker: str,
                     trade_date: str | None) -> tuple[dict | None, str]:
    if snapshot_store is None:
        return None, "未配置本地不可变快照库目录"
    try:
        hit = snapshot_store.load_latest(symbol=ticker, max_date=trade_date)
    except Exception as exc:
        return None, f"读取本地快照失败: {type(exc).__name__}: {str(exc)[:120]}"
    if hit is None:
        return None, f"本地不可变快照库中无 {ticker} 在 {trade_date or '当前'} 之前的有效快照"
    return hit, ""


def degrade_daily_bars(ticker: Any, *, trade_date: str | None = None,
                       online_fetchers: dict[str, Callable] | None = None,
                       snapshot_store: LocalSnapshotStore | None = None,
                       demo_bars: Callable[[str], pd.DataFrame] | None = None,
                       online_timeout: float = 2.0, allow_online: bool = True) -> dict[str, Any]:
    """执行三档降级链：在线源（三家取一）→ 本地最近不可变快照 → DEMO 演示数据，绝不抛 500。"""
    sym = validate_ticker(ticker)
    pdate = None
    if trade_date:
        pdate = date.fromisoformat(str(trade_date)[:10]).isoformat()

    online_skipped_reason = ""
    online_rows: list[dict] = []
    if allow_online:
        fmap = dict(online_fetchers or {})
        if ONLINE_FETCHER_OVERRIDES:
            for k, fn in ONLINE_FETCHER_OVERRIDES.items():
                if k in ONLINE_NAMES:
                    fmap[k] = fn
        if not fmap:
            online_skipped_reason = "未配置在线源 fetcher，按离线策略跳过第 1 档"
        else:
            online_rows = _probe_online_sources(sym, pdate, fmap, online_timeout)
    else:
        online_skipped_reason = "本次请求采用本地优先零网络策略（快照/演示数据优先）"

    # 无论是否命中第 1 档都探测快照可用性，保证降级表三档 available 字段真实完整
    snap_probe, snap_reason = _lookup_snapshot(snapshot_store, sym, pdate)
    snap_as_of = str(snap_probe.get("last_bar_date") or snap_probe.get("as_of") or "") if snap_probe else ""

    online_ok = [r for r in online_rows if r["available"]]
    if online_ok:
        win = online_ok[0]
        winner_tier = 1
        bars = win["bars"]
        source = win["id"]
        is_demo = False
        degraded_notice = "当前命中在线行情源（第 1 档），仍请以 as_of 判断数据时点。"
    elif snap_probe is not None:
        winner_tier = 2
        bars = snap_probe["bars"]
        source = "snapshot"
        is_demo = False
        degraded_notice = (f"已降级到第 2 档本地不可变快照（snapshot_id={snap_probe['snapshot_id']}，"
                           f"as_of={snap_as_of}）：非实时行情，请核对数据时点。")
    else:
        winner_tier = 3
        dframe = (demo_bars(sym) if demo_bars else demo_daily_bars(sym, pdate or "2099-12-31"))
        bars = _filter_until(_norm_bars(dframe), pdate)
        if not bars:
            bars = _norm_bars(demo_daily_bars(sym, "2099-12-31"))
        source = "demo"
        is_demo = True
        degraded_notice = ("已降级到第 3 档 DEMO 演示数据（确定性合成序列，非真实行情）："
                           "无真实数据库/快照时仅 DEMO 可跑，真实回测不伪造。")

    as_of = str(bars[-1]["date"]) if bars else ""
    tiers = _build_tiers_summary(online_rows, online_skipped_reason, snap_probe, snap_reason,
                                 winner_tier, as_of)
    tiers[2]["as_of"] = as_of if winner_tier == 3 else ""

    freshness = daily_freshness(as_of, max_age_days=1, is_demo=is_demo)
    return {
        "ok": True, "ticker": sym, "trade_date": pdate,
        "tier_index": winner_tier, "tier": TIER_KEYS[winner_tier], "tier_name": TIER_NAMES[winner_tier],
        "source": source, "is_degraded": winner_tier != 1, "is_demo": is_demo,
        "as_of": as_of, "as_of_semantics": "数据自身时间戳（非本次检查墙钟时间）",
        "checked_at": _now_iso(), "bars": bars, "bars_count": len(bars),
        "quote": bars[-1] if bars else None,
        "degraded_notice": degraded_notice,
        "tiers": tiers, "freshness": freshness,
        "no_real_db_notice": SNAPSHOT_NO_DB_NOTE,
    }
