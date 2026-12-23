"""R2-S8-T02 两策略推荐卡、同源回测指标与本地教学模拟信号消息中心测试。"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.db import Database
from backend.quant.backtest import metrics_from_returns
from backend.quant.compliance import EQUITY_CAPS
from backend.quant.strategy_recommend import (
    STRATEGY_LIBRARY,
    SignalMessageStore,
    get_strategies_for_level,
    simulate_strategy,
    validate_backtest_params,
)

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"


def make_client(tmp_path: Path):
    settings = Settings(db_path=str(tmp_path / "api.db"))
    settings.app.demo_mode = True
    settings.catalog.dir = str(tmp_path / "catalog")
    settings.datasets.dir = str(tmp_path / "datasets")
    settings.datasets.workspace_dir = str(tmp_path / "workspaces")
    app = create_app(settings)
    return TestClient(app), app, settings


@pytest.fixture()
def api(tmp_path):
    client, app, settings = make_client(tmp_path)
    with client:
        yield client, app, settings


@pytest.mark.parametrize("level", ["R1", "R2", "R3", "R4", "R5"])
def test_each_r_level_has_exactly_two_legal_strategies(level):
    lst = get_strategies_for_level(level)
    assert len(lst) == 2 and len(STRATEGY_LIBRARY[level]) == 2
    ids = [s["id"] for s in lst]
    assert len(set(ids)) == 2
    for s in lst:
        assert s["risk_level"] == level
        assert s["name"] and s["match_reason"] and s["risk_notice"]
        assert s["symbols"] and len(s["symbols"]) == len(s["weights"])
        assert all(w >= 0 for w in s["weights"].values())
        assert sum(s["weights"].values()) == pytest.approx(1.0, abs=1e-6)
        assert s["equity_like_ratio"] <= EQUITY_CAPS[level] + 1e-9
        assert s["equity_cap_limit"] == EQUITY_CAPS[level]
        assert s["params"]["rule_type"] in ("fixed", "dual_ma", "momentum")


def test_strategy_recommend_endpoint_two_cards_all_levels(api):
    client, _, _ = api
    for lv in ("R1", "R2", "R3", "R4", "R5"):
        r = client.post("/api/advisor/strategy-recommend", json={
            "risk_level": lv, "amount": 80000, "start_date": "2025-01-02", "end_date": "2025-12-31"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["strategies_count"] == 2 and len(d["strategies"]) == 2
        for c in d["strategies"]:
            bt = c["backtest"]
            assert bt["is_simulation"] is True and bt["live_order_sent"] is False
            for k in ("annual_return", "volatility", "max_drawdown", "sharpe"):
                assert k in bt["metrics"]
            assert bt["metrics"]["max_drawdown"] <= 0


def test_amount_scaling_and_metrics_from_same_source():
    st = get_strategies_for_level("R4")[0]
    a = simulate_strategy(st, 50000, "2025-01-02", "2025-12-31")
    b = simulate_strategy(st, 150000, "2025-01-02", "2025-12-31")
    assert a["dates"] == b["dates"] and len(a["equity"]) == a["trading_days"]
    assert a["equity"][0] == pytest.approx(50000.0)
    assert b["equity"][0] == pytest.approx(150000.0)
    for ea, eb in zip(a["equity"], b["equity"], strict=True):
        assert eb == pytest.approx(3.0 * ea, rel=1e-12, abs=1e-6)
    assert a["metrics"] == b["metrics"]  # 纯金额缩放不改变收益率指标

    m = metrics_from_returns(pd.Series(a["daily_returns"]), [])
    assert a["metrics"]["annual_return"] == m.annual_return
    assert a["metrics"]["sharpe"] == m.sharpe
    assert a["metrics"]["max_drawdown"] == m.max_drawdown
    assert a["metrics"]["max_drawdown"] <= 0
    vol_expected = round(float(pd.Series(a["daily_returns"]).std() * (244 ** 0.5)), 4)
    assert a["metrics"]["volatility"] == vol_expected
    assert a["metrics_source"] == "backend.quant.backtest.metrics_from_returns"


def test_amount_date_span_validation_and_api_errors(api):
    client, _, _ = api
    for bad_amt in (0, -100, float("nan"), float("inf"), True):
        with pytest.raises(ValueError):
            validate_backtest_params(bad_amt, "2025-01-01", "2025-06-01")

    for bad_start, bad_end in (
            ("2025-06-01", "2025-06-01"), ("2025-06-02", "2025-06-01"),
            ("2020-01-01", "2030-01-01"), ("2025-02-30", "2025-03-01"),
            ("2025-01-06", "2025-01-08")):
        with pytest.raises(ValueError):
            simulate_strategy(STRATEGY_LIBRARY["R3"][0], 10000, bad_start, bad_end)

    base = {"risk_level": "R3", "strategy_id": STRATEGY_LIBRARY["R3"][0]["id"]}
    for override in ({"amount": 0}, {"amount": -5}, {"start_date": "2025-06-02", "end_date": "2025-06-01"},
                     {"start_date": "2020-01-01", "end_date": "2030-01-01"},
                     {"start_date": "2025-01-06", "end_date": "2025-01-08"}):
        payload = {**base, "amount": 10000, "start_date": "2025-01-02", "end_date": "2025-12-31"}
        payload.update(override)
        r = client.post("/api/advisor/strategy-backtest", json=payload)
        assert r.status_code in (400, 422), f"{override} 未拒绝: {r.status_code}"

    bad_sid = client.post("/api/advisor/strategy-backtest", json={
        **base, "strategy_id": "nonexistent", "amount": 10000,
        "start_date": "2025-01-02", "end_date": "2025-12-31"})
    assert bad_sid.status_code == 400


def test_signal_center_generation_pagination_read_persistence_and_sql_safety(api):
    client, app, settings = api
    db: Database = app.state.ctx.db

    r0 = client.get("/api/advisor/signals")
    assert r0.status_code == 200 and r0.json()["total"] == 0 and r0.json()["items"] == []

    created_ids = []
    for lv in ("R3", "R4", "R5"):
        rg = client.post("/api/advisor/signals/generate",
                         json={"risk_level": lv, "amount": 50000,
                               "start_date": "2025-01-02", "end_date": "2025-12-31"})
        assert rg.status_code == 200, rg.text
        gd = rg.json()
        assert gd["is_simulation"] is True and gd["live_order_sent"] is False
        assert gd["execution_router_called"] is False and gd["count"] == 2
        for item in gd["created"]:
            assert item["is_simulation"] is True and item["live_order_sent"] is False
            assert item["is_read"] is False
            assert "教学模拟，非交易指令" in item["content"]
            assert item["signal_id"].startswith("sig_")
            created_ids.append(item["signal_id"])

    p1 = client.get("/api/advisor/signals", params={"page": 1, "page_size": 2}).json()
    p2 = client.get("/api/advisor/signals", params={"page": 2, "page_size": 2}).json()
    p3 = client.get("/api/advisor/signals", params={"page": 3, "page_size": 2}).json()
    assert p1["total"] == 6 and p1["pages"] == 3 and p1["unread_count"] == 6
    assert len(p1["items"]) == len(p2["items"]) == len(p3["items"]) == 2
    ids_1 = {x["signal_id"] for x in p1["items"]}
    ids_2 = {x["signal_id"] for x in p2["items"]}
    ids_3 = {x["signal_id"] for x in p3["items"]}
    assert not (ids_1 & ids_2) and not (ids_1 & ids_3) and (ids_1 | ids_2 | ids_3) == set(created_ids)
    # 时间倒序校验（后生成的排在最前）
    all_sorted = sorted(p1["items"] + p2["items"] + p3["items"],
                        key=lambda x: (x["created_at"], x["id"]), reverse=True)
    assert p1["items"] + p2["items"] + p3["items"] == all_sorted

    # 分页上限与参数校验防无限拉取
    assert client.get("/api/advisor/signals", params={"page_size": 101}).status_code == 422
    assert client.get("/api/advisor/signals", params={"page_size": -1}).status_code == 422
    assert client.get("/api/advisor/signals", params={"page": 0}).status_code == 422
    assert client.get("/api/advisor/signals", params={"page": "1; DROP TABLE strategy_signals"}).status_code == 422

    target_sid = created_ids[0]
    mark = client.post(f"/api/advisor/signals/{target_sid}/read")
    assert mark.status_code == 200 and mark.json()["signal"]["is_read"] is True
    # 再次标记幂等
    client.post(f"/api/advisor/signals/{target_sid}/read")
    after = client.get("/api/advisor/signals", params={"page_size": 20}).json()
    assert after["unread_count"] == 5
    unread_page = client.get("/api/advisor/signals",
                             params={"unread_only": True, "page_size": 20}).json()
    assert unread_page["total"] == 5 and all(not x["is_read"] for x in unread_page["items"])

    # 非法/注入 signal_id 一律 404，不执行拼接 SQL
    assert client.post("/api/advisor/signals/sig_000000000000/read").status_code == 404
    assert client.post("/api/advisor/signals/bad_id/read").status_code == 404
    assert client.post("/api/advisor/signals/%27%20OR%201%3D1%20--/read").status_code == 404

    # 跨新连接读取同一 SQLite 文件 → is_read 持久化生效
    db2 = Database(settings.db_path)
    st2 = SignalMessageStore(db2)
    listed = st2.list_signals(page=1, page_size=20)
    assert next(x for x in listed["items"] if x["signal_id"] == target_sid)["is_read"] is True

    # 数据库 CHECK 约束物理阻止非模拟或已发真实单记录写入
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO strategy_signals(signal_id, strategy_id, strategy_name, risk_level,"
            " signal_type, title, content, is_simulation, live_order_sent, created_at)"
            " VALUES('sig_aaaaaaaaaaaa','s','s','R3','info','t','c',0,0,'2026-01-01')")
    assert client.get("/api/live/status").json()["enabled"] is False


_NODE_SCRIPT = r"""
import { createServer } from 'vite'
const server = await createServer({
  root: process.cwd(), server: { middlewareMode: true }, appType: 'custom', logLevel: 'silent',
})
try {
  const mod = await server.ssrLoadModule('/src/composables/useAdvisorOnboarding.ts')
  console.log(JSON.stringify({
    fresh: mod.shouldAutoOpenRiskWizard(false, null, false),
    serverSaved: mod.shouldAutoOpenRiskWizard(true, null, false),
    localFlag: mod.shouldAutoOpenRiskWizard(false, '1', false),
    inMem: mod.shouldAutoOpenRiskWizard(false, null, true),
    lvOk: mod.normalizeRiskLevel('r5'), lvBad: mod.normalizeRiskLevel('R9'),
    sig: mod.normalizeSignalItems([{ signal_id: 'sig_1', title: 't', is_read: false }]),
    badSig: mod.normalizeSignalItems(null),
  }))
} finally {
  await server.close()
}
"""


def test_frontend_onboarding_pure_functions_and_component_contract():
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", _NODE_SCRIPT],
        cwd=str(FRONTEND), env=dict(os.environ), capture_output=True, text=True, timeout=60,
        encoding="utf-8", errors="replace")
    assert proc.returncode == 0, proc.stderr + proc.stdout
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["fresh"] is True
    assert out["serverSaved"] is False and out["localFlag"] is False and out["inMem"] is False
    assert out["lvOk"] == "R5" and out["lvBad"] == "R3"
    assert out["sig"][0]["badgeText"] == "未读" and out["sig"][0]["simulation_tag"] == "教学模拟，非交易指令"
    assert out["badSig"] == []

    cards = (FRONTEND / "src/components/StrategyRecommendCards.vue").read_text(encoding="utf-8")
    view = (FRONTEND / "src/views/AdvisorView.vue").read_text(encoding="utf-8")
    assert "v-html" not in cards
    assert 'data-testid="strategy-recommend-cards"' in cards and 'data-testid="signal-center"' in cards
    assert "匹配理由" in cards and "风险提示" in cards and "教学模拟，非交易指令" in cards
    assert "<StrategyRecommendCards" in view and "shouldAutoOpenRiskWizard" in view
    assert 'data-testid="risk-wizard-auto-banner"' in view
