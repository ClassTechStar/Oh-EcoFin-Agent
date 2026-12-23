"""R2-S7-T02 周度演示卡、三档数据源降级链与快照导入/每日时效测试。"""

from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.data.degradation import (
    LocalSnapshotStore,
    daily_freshness,
    degrade_daily_bars,
)
from backend.data.precompute import compute_indicators_with_freshness
from scripts.update_market_snapshot import main_with_args as snapshot_cli

ROOT = Path(__file__).resolve().parent.parent


def make_bars(n: int = 90, last_date: str = "2026-12-17", base_close: float = 100.0) -> list[dict]:
    from datetime import datetime

    end = datetime.strptime(last_date, "%Y-%m-%d").date()
    days = []
    cur = end
    while len(days) < n:
        if cur.weekday() < 5:
            days.append(cur.isoformat())
        cur -= timedelta(days=1)
    days.reverse()
    return [{"date": d, "close": round(base_close + i * 0.35, 3), "volume": 10000 + i * 10}
            for i, d in enumerate(days)]


def make_app(tmp_path: Path):
    settings = Settings(db_path=str(tmp_path / "api.db"))
    settings.app.demo_mode = True
    settings.catalog.dir = str(tmp_path / "catalog")
    settings.datasets.dir = str(tmp_path / "datasets")
    settings.datasets.workspace_dir = str(tmp_path / "workspaces")
    app = create_app(settings)
    return TestClient(app), settings


@pytest.fixture()
def api(tmp_path, monkeypatch):
    # 默认清空在线覆盖表，避免跨测试泄漏
    from backend.data import degradation as deg

    monkeypatch.setattr(deg, "ONLINE_FETCHER_OVERRIDES", {})
    client, settings = make_app(tmp_path)
    with client:
        yield client, settings


def test_weekly_demo_no_key_no_network_contract_and_banner(api):
    client, _ = api
    body = {"ticker": "600519", "prediction_date": "2026-12-18",
            "lookback_weeks": 12, "include_fundamentals": True}
    r1 = client.post("/api/analysis/weekly-demo", json=body)
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["banner"] == "教学演示，不构成预测" and d1["top_banner_text"] == "教学演示，不构成预测"
    assert d1["banner_color"] == "red" and d1["is_demo"] is True
    assert "非预测" in d1["analysis"]["tendency"] and d1["analysis"]["tendency_label_is_prediction"] is False
    assert d1["fundamentals"]["included"] is True and len(d1["fundamentals"]["items"]) > 0
    assert 1 <= len(d1["weekly_points"]) <= 12 and d1["series_meta"]["returned_weeks"] <= 12
    note = d1["market_difference_note"]
    assert "美股" in note and "T+1" in note and "涨" in note and "FinGPT" in note
    assert d1["as_of"] and d1["as_of"] <= "2026-12-18"
    for k in ("ticker", "prediction_date", "lookback_weeks", "include_fundamentals"):
        assert k in d1

    r2 = client.post("/api/analysis/weekly-demo", json=body)
    assert r2.json()["analysis"] == d1["analysis"] and r2.json()["weekly_points"] == d1["weekly_points"]


@pytest.mark.parametrize("weeks", [1, 2, 52])
def test_weekly_demo_lookback_boundaries(api, weeks):
    client, _ = api
    r = client.post("/api/analysis/weekly-demo", json={
        "ticker": "000001", "prediction_date": "2026-06-30",
        "lookback_weeks": weeks, "include_fundamentals": False,
    })
    assert r.status_code == 200
    d = r.json()
    assert len(d["weekly_points"]) <= weeks and d["fundamentals"]["included"] is False


@pytest.mark.parametrize("bad_body,allowed_codes", [
    ({"ticker": "../../etc/passwd"}, {400, 422}),
    ({"ticker": "600519;ls"}, {400, 422}),
    ({"ticker": "..\\windows"}, {400, 422}),
    ({"prediction_date": "2026-02-30"}, {400, 422}),
    ({"prediction_date": "abc"}, {400, 422}),
    ({"lookback_weeks": 0}, {400, 422}),
    ({"lookback_weeks": 53}, {400, 422}),
])
def test_weekly_demo_rejects_path_date_and_range_attacks(api, bad_body, allowed_codes):
    client, _ = api
    payload = {"ticker": "600519", "prediction_date": "2026-12-18", "lookback_weeks": 8}
    payload.update(bad_body)
    r = client.post("/api/analysis/weekly-demo", json=payload)
    assert r.status_code in allowed_codes


def _save_snap_for(settings: Settings, sym: str = "600519", as_of: str = "2026-12-17"):
    store = LocalSnapshotStore(Path(settings.db_path).resolve().parent / "market_snapshots")
    return store.save_snapshot({sym: make_bars(80, last_date=as_of, base_close=55.0)},
                               as_of=as_of, source="file_import:daily.csv"), store


def test_degradation_all_three_online_down_falls_to_snapshot_not_demo(api, monkeypatch):
    from backend.data import degradation as deg

    client, settings = api
    _, store = _save_snap_for(settings, as_of="2026-12-15")

    def _down(_sym):
        raise ConnectionError("模拟断网 Connection refused")

    monkeypatch.setattr(deg, "ONLINE_FETCHER_OVERRIDES",
                        {"akshare": _down, "eastmoney": _down, "hithink": _down})
    r = client.get("/api/data/source-degradation",
                   params={"ticker": "600519", "probe_online": True})
    assert r.status_code == 200
    d = r.json()
    assert d["current_tier"] == "snapshot" and d["current_tier_index"] == 2
    assert d["source"] == "snapshot" and d["is_degraded"] is True and d["is_demo"] is False
    assert d["as_of"] == "2026-12-15"  # as_of 是快照自身日期，绝不写今天墙钟
    assert "快照" in d["degraded_notice"] and "2026-12-15" in d["degraded_notice"]
    tiers = {t["tier_index"]: t for t in d["tiers"]}
    assert tiers[1]["available"] is False and tiers[1]["hit"] is False
    assert tiers[2]["available"] is True and tiers[2]["hit"] is True
    assert tiers[3]["available"] is True and tiers[3]["hit"] is False
    assert len(tiers[1]["sources"]) == 3
    assert all(s["available"] is False and s["reason"] for s in tiers[1]["sources"])
    assert store.status()["snapshots_count"] == 1


def test_degradation_snapshot_also_missing_falls_to_demo_without_500(api, monkeypatch):
    from backend.data import degradation as deg

    client, settings = api
    _save_snap_for(settings, sym="600519")

    def _down(_sym):
        raise RuntimeError("三家全挂模拟")

    monkeypatch.setattr(deg, "ONLINE_FETCHER_OVERRIDES",
                        {"akshare": _down, "eastmoney": _down, "hithink": _down})
    # 查快照库里不存在的标的 → 第 1 档与第 2 档都无数据 → 第 3 档 DEMO
    r = client.get("/api/data/source-degradation",
                   params={"ticker": "000977", "probe_online": True})
    assert r.status_code == 200  # 绝不 500 白屏
    d = r.json()
    assert d["current_tier"] == "demo" and d["source"] == "demo"
    assert d["is_demo"] is True and d["is_degraded"] is True and d["as_of"]
    assert "无真实数据库/快照时仅 DEMO 可跑，真实回测不伪造" in d["no_real_db_notice"]
    hits = [t["tier_index"] for t in d["tiers"] if t["hit"]]
    assert hits == [3]


def test_degradation_partial_online_available_does_not_over_degrade(api, monkeypatch):
    from backend.data import degradation as deg

    client, settings = api
    _save_snap_for(settings)

    def _down(_sym):
        raise ConnectionError("akshare 与 hithink 异常")

    online_bars = make_bars(40, last_date="2026-12-18", base_close=300.0)

    def _em_ok(_sym):
        return online_bars

    monkeypatch.setattr(deg, "ONLINE_FETCHER_OVERRIDES",
                        {"akshare": _down, "eastmoney": _em_ok, "hithink": _down})
    r = client.get("/api/data/source-degradation",
                   params={"ticker": "600519", "probe_online": True})
    assert r.status_code == 200
    d = r.json()
    assert d["current_tier"] == "online" and d["current_tier_index"] == 1
    assert d["source"] == "eastmoney" and d["is_degraded"] is False and d["is_demo"] is False
    assert d["as_of"] == "2026-12-18"
    assert [t["tier_index"] for t in d["tiers"] if t["hit"]] == [1]
    sources = {s["id"]: s for s in d["tiers"][0]["sources"]}
    assert sources["akshare"]["available"] is False
    assert sources["eastmoney"]["available"] is True
    assert sources["hithink"]["available"] is False

    # 两家同时可用时按 ONLINE_PRIORITY（akshare 优先）命中第一家，且两家都标 available
    monkeypatch.setattr(deg, "ONLINE_FETCHER_OVERRIDES", {
        "akshare": lambda s: make_bars(30, last_date="2026-12-18", base_close=180.0),
        "eastmoney": _em_ok,
        "hithink": _down,
    })
    d2 = client.get("/api/data/source-degradation",
                    params={"ticker": "600519", "probe_online": True}).json()
    assert d2["source"] == "akshare" and d2["current_tier"] == "online"
    assert d2["tiers"][0]["sources"][0]["available"] is True
    assert d2["tiers"][0]["sources"][1]["available"] is True


def test_degradation_online_timeout_is_bounded_and_never_hangs(tmp_path):
    def _slow(_sym):
        time.sleep(0.8)
        return make_bars(10, last_date="2026-12-18")

    def _fail(_sym):
        raise ConnectionError("offline")

    store = LocalSnapshotStore(tmp_path / "empty_snaps")
    t0 = time.perf_counter()
    res = degrade_daily_bars(
        "600519", snapshot_store=store, online_timeout=0.25,
        online_fetchers={"akshare": _slow, "eastmoney": _fail, "hithink": _fail})
    elapsed = time.perf_counter() - t0
    assert elapsed < 1.6, f"超时降级耗时过长 {elapsed:.3f}s（疑似线程池 shutdown 阻塞）"
    assert res["tier"] == "demo" and res["tier_index"] == 3
    ak_row = next(s for s in res["tiers"][0]["sources"] if s["id"] == "akshare")
    assert ak_row["available"] is False and "超时" in ak_row["reason"]


def test_snapshot_store_immutable_idempotent_and_point_in_time(tmp_path):
    store = LocalSnapshotStore(tmp_path / "snaps")
    rows_v1 = make_bars(30, last_date="2026-12-10", base_close=50.0)
    s1 = store.save_snapshot({"600519": rows_v1}, as_of="2026-12-10", source="import_v1")
    s1_dup = store.save_snapshot({"600519": rows_v1}, as_of="2026-12-10", source="import_v1")
    assert s1["snapshot_id"] == s1_dup["snapshot_id"] and s1_dup["deduplicated"] is True
    assert store.status()["snapshots_count"] == 1

    blob_file = Path(store.root) / s1["file"]
    blob_bytes_before = blob_file.read_bytes()
    s2 = store.save_snapshot({"600519": make_bars(30, last_date="2026-12-16", base_close=66.0)},
                             as_of="2026-12-16", source="import_v2")
    assert s2["snapshot_id"] != s1["snapshot_id"]
    assert store.status()["snapshots_count"] == 2
    assert blob_file.read_bytes() == blob_bytes_before  # 旧快照 blob 字节不可变

    latest = store.load_latest(symbol="600519")
    assert latest["as_of"] == "2026-12-16"
    pit = store.load_latest(symbol="600519", max_date="2026-12-10")
    assert pit["snapshot_id"] == s1["snapshot_id"]
    assert all(b["date"] <= "2026-12-10" for b in pit["bars"])
    assert pit["last_bar_date"] <= "2026-12-10"


def test_daily_freshness_fields_and_precompute_and_cli(tmp_path):
    today = date(2026, 12, 23)
    fresh = daily_freshness("2026-12-23", today=today)
    old = daily_freshness("2026-12-17", today=today)
    missing = daily_freshness("")
    assert fresh["updated_today"] is True and fresh["is_stale"] is False and fresh["age_days"] == 0
    assert old["is_stale"] is True and old["age_days"] == 6 and old["next_due_date"] == "2026-12-24"
    assert missing["freshness_level"] == "missing" and missing["is_stale"] is True

    import pandas as pd

    ind = compute_indicators_with_freshness(pd.DataFrame(make_bars(80, last_date="2026-12-17")))
    assert ind["data_as_of"] == "2026-12-17" and "is_stale" in ind and "freshness_label" in ind

    csv_path = tmp_path / "bars.csv"
    df = pd.DataFrame(make_bars(60, last_date="2026-12-20", base_close=12.5))
    df.to_csv(csv_path, index=False)
    sdir = tmp_path / "cli_snaps"
    rc = snapshot_cli(["--snapshot-dir", str(sdir), "--import-file", str(csv_path),
                       "--symbol", "600519", "--json"])
    assert rc == 0
    assert LocalSnapshotStore(sdir).status()["snapshots_count"] == 1

    # 缺文件导入非零退出且不写空快照
    rc_bad = snapshot_cli(["--snapshot-dir", str(sdir), "--import-file",
                           str(tmp_path / "missing.csv"), "--json"])
    assert rc_bad == 2 and LocalSnapshotStore(sdir).status()["snapshots_count"] == 1

    # demo 导入显式打 demo_snapshot 来源标签
    rc_demo = snapshot_cli(["--snapshot-dir", str(sdir), "--demo-snapshot", "--as-of", "2026-12-22"])
    assert rc_demo == 0
    st = LocalSnapshotStore(sdir).status()
    latest_snap = LocalSnapshotStore(sdir).load_latest(symbol="600519")
    assert st["snapshots_count"] == 2 and latest_snap["source"] == "demo_snapshot"


def test_degradation_rejects_bad_ticker_on_endpoint(api):
    client, _ = api
    assert client.get("/api/data/source-degradation",
                      params={"ticker": "../../evil", "probe_online": False}).status_code in (400, 422)


def test_frontend_weekly_and_degradation_components_contract():
    root = ROOT / "frontend" / "src"
    wcard = (root / "components/WeeklyDemoCard.vue").read_text(encoding="utf-8")
    dcomp = (root / "components/DataSourceDegradation.vue").read_text(encoding="utf-8")
    view = (root / "views/DataView.vue").read_text(encoding="utf-8")

    assert "v-html" not in wcard and "v-html" not in dcomp
    assert "教学演示，不构成预测" in wcard and 'data-testid="weekly-demo-banner"' in wcard
    assert "market_difference_note" in wcard and "include_fundamentals" in wcard
    assert "lookback_weeks" in wcard and "prediction_date" in wcard

    assert "无真实数据库/快照时仅 DEMO 可跑，真实回测不伪造" in dcomp
    assert "AKShare" in dcomp and "不可变快照" in dcomp and "DEMO" in dcomp
    assert "data-testid=\"degradation-current-tier\"" in dcomp
    assert "as_of" in dcomp and "reason" in dcomp and "available" in dcomp
    assert "<WeeklyDemoCard />" in view and "<DataSourceDegradation />" in view


def test_cli_status_json_is_parseable(capsys, tmp_path):
    rc = snapshot_cli(["--snapshot-dir", str(tmp_path / "snaps"), "--daily-status", "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and "daily_freshness" in out
