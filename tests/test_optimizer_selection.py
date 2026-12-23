"""S3 §8 选择树、辩论→BL 观点与组合报告 G1–G5 审计集成测试。"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.quant.fixtures import synthetic_ohlcv
from backend.quant.optimizer_modes import SUPPORTED_MODES
from backend.quant.optimizer_selection import select_optimizer, views_from_debate
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent
SYMS = ["600519", "000001", "601318", "300750", "510300", "600036"]


# ---------- 选择树金样（各分支至少 1 组） ----------


def test_selection_tree_risk_levels_and_template_respect():
    # R2 稳健不允许 bl/herc（模板不含），即使提供观点也不选越界模式
    s_r2 = select_optimizer("R2", 6, "high", has_views=True)
    assert s_r2["recommended_mode"] in s_r2["allowed_by_template"]
    assert s_r2["recommended_mode"] not in ("bl", "herc")
    assert s_r2["reason"] and s_r2["alternatives"]

    # R5 小标的数（2 只）即使有观点也不推层次聚类或 BL，改用均值方差类
    s_small = select_optimizer("R5", 2, "high", has_views=True)
    assert s_small["recommended_mode"] in ("max_sharpe", "min_volatility")
    assert "标的数较少" in s_small["reason"]

    # R4 有辩论观点且标的数足够 -> BL
    s_bl = select_optimizer("R4", 6, "medium", has_views=True)
    assert s_bl["recommended_mode"] == "bl"
    assert "课堂辩论" in s_bl["reason"]

    # 有换手预算 -> min_turnover 优先
    s_to = select_optimizer("R3", 6, "medium", has_turnover_budget=True)
    assert s_to["recommended_mode"] == "min_turnover"

    # 高相关 + 大池 R5 -> herc（R5 模板含 herc）
    s_herc = select_optimizer("R5", 8, 0.8)
    assert s_herc["recommended_mode"] == "herc" and s_herc["correlation_regime"] == "high"
    # R3 高相关 -> hrp
    assert select_optimizer("R3", 6, "high")["recommended_mode"] == "hrp"
    # 默认中相关各档均有非空理由与备选
    for lv in ("R2", "R3", "R4", "R5"):
        out = select_optimizer(lv, 5, "medium")
        assert out["recommended_mode"] in out["allowed_by_template"] and out["one_liner"]


def test_selection_tree_invalid_inputs():
    for bad_level in ("R0", "R9"):
        with pytest.raises(ValueError):
            select_optimizer(bad_level, 5)
    with pytest.raises(ValueError):
        select_optimizer("R3", 0)
    with pytest.raises(ValueError):
        select_optimizer("R3", 5, "unknown_corr")


# ---------- 辩论观点 → BL 输入 ----------


def test_views_from_debate_formats_and_scale():
    tickers = ["S0", "S1", "S2"]
    v1 = views_from_debate({"S0": 0.5, "S1": -0.25, "OUTSIDE": 0.9}, tickers)
    assert v1["view_tickers"] == ["S0", "S1"]
    assert v1["Q"] == [0.06, -0.03]  # Q = signal * 0.12
    assert v1["ignored_tickers"] == ["OUTSIDE"]
    assert v1["views_disclaimer"] == "观点来自课堂辩论"
    assert len(v1["P"]) == 2 and len(v1["P"][0]) == 3
    assert v1["P"][0][0] == 1.0 and v1["P"][1][1] == 1.0

    v2 = views_from_debate([{"symbol": "S2", "signal": 0.8, "confidence": 0.9},
                            {"symbol": "S0", "signal": -0.4}], tickers)
    assert v2["view_tickers"] == ["S2", "S0"] and v2["view_confidences"][0] == 0.9
    assert views_from_debate(None, tickers) == {}


def test_bl_mode_reacts_to_bullish_vs_bearish_debate_views():
    """方向金样：同样标的池下，看多 S0 的 BL 权重应高于看空 S0 的 BL 权重。"""
    from backend.quant.optimizer_modes import optimize_portfolio
    from tests.test_optimizer_modes import make_prices

    prices = make_prices(codes=["S0", "S1", "S2", "S3", "S4", "S5"])
    bull = optimize_portfolio(prices, "R4", 0.45, 0.30, mode="bl",
                              views=views_from_debate({"S0": 0.8, "S1": -0.5}, list(prices.columns)))
    bear = optimize_portfolio(prices, "R4", 0.45, 0.30, mode="bl",
                              views=views_from_debate({"S0": -0.8, "S1": 0.5}, list(prices.columns)))
    assert bull.extra["views_disclaimer"] == "观点来自课堂辩论"
    assert bull.weights.get("S0", 0.0) > bear.weights.get("S0", 0.0)


# ---------- 组合 API 与报告导出 e2e ----------


@pytest.fixture()
def api(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        ctx = app.state.ctx

        async def fake_kline(symbol: str, days: int = 500, adjust: str = "hfq"):
            import zlib

            return synthetic_ohlcv(days, seed=zlib.crc32(symbol.encode()) % 1000)

        ctx.market.get_kline_raw = fake_kline  # type: ignore[assignment]
        yield client, ctx


def test_portfolio_api_modes_and_auto_select(api):
    client, _ = api
    legacy = client.post("/api/advisor/portfolio", json={"symbols": SYMS[:5], "level": "R3"}).json()
    assert legacy["ok"] is True and legacy["mode"] in ("min_volatility", "max_sharpe")
    assert legacy["selection_tree"]["recommended_mode"] in SUPPORTED_MODES
    assert legacy["risk_contributions"] and legacy["turnover_comparison"]

    auto = client.post("/api/advisor/portfolio", json={
        "symbols": SYMS[:5], "level": "R3", "auto_select": True, "include_drift": True,
    }).json()
    assert auto["ok"] is True and auto["mode"] == auto["selection_tree"]["recommended_mode"]
    assert auto["rolling_stability"]["dates"] and len(auto["rolling_stability"]["dates"]) <= 12

    # 换手 L1 并集校验：防御仓 511010 不在原股票池 columns 内，也必须计入 L1
    # 用持仓并集独立复算 L1 必须与接口值精确一致（验证没有漏掉防御仓 511010）
    from backend.quant.optimizer_modes import _turnover_l1

    tc = auto["turnover_comparison"]
    direct = _turnover_l1(auto["weights"], dict.fromkeys(auto["tickers"], 0.2))
    assert abs(direct - tc["after_l1"]) < 1e-5

    bl = client.post("/api/advisor/portfolio", json={
        "symbols": SYMS[:5], "level": "R4", "mode": "bl",
        "debate_consensus": {"600519": 0.8, "000001": -0.6}, "include_drift": True,
    }).json()
    assert bl["ok"] is True and bl["mode"] == "bl"
    assert bl["views_disclaimer"] == "观点来自课堂辩论"

    to = client.post("/api/advisor/portfolio", json={
        "symbols": SYMS[:5], "level": "R3", "mode": "min_turnover",
        "w_prev": {"600519": 0.5, "000001": 0.5}, "max_turnover": 1.2, "include_drift": False,
    }).json()
    assert to["ok"] is True and to["mode"] == "min_turnover"
    assert "turnover_comparison" in to and "before_l1" in to["turnover_comparison"]


@pytest.mark.parametrize("mode", ["hrp", "herc", "cvar", "bl"])
def test_portfolio_report_blocks_audit_and_files(api, mode):
    """四种代表模式生成正式报告：HTML/DOCX/XLSX 文件存在且 sha256 一致，G1–G5 全 pass。"""
    client, ctx = api
    body = {
        "symbols": SYMS[:5], "level": "R4" if mode == "bl" else "R3",
        "mode": mode, "include_drift": True,
        "debate_consensus": {"600519": 0.7} if mode == "bl" else None,
        "report_title": f"S3 组合报告 {mode}",
    }
    r = client.post("/api/advisor/portfolio/report", json=body)
    assert r.status_code == 200, r.text
    spec = r.json()
    assert spec["status"] == "ready" and spec["audit"]["status"] == "passed"
    assert spec["portfolio_result"]["weights"] and spec["portfolio_result"]["mode"] == mode
    gate_map = {g["gate"]: g["status"] for g in spec["audit"]["gates"]}
    for gate in ("G1_SOURCE", "G2_EVIDENCE", "G3_NUMBERS", "G4_CHART", "G5_MANIFEST"):
        assert gate_map.get(gate) == "pass", gate_map
    types = [b["type"] for b in spec["blocks"]]
    assert types == ["portfolio", "portfolio", "portfolio"]
    assert {b["view"] for b in spec["blocks"]} == {"weights_pie", "turnover_compare", "drift_heatmap"}
    assert {f["format"] for f in spec["files"]} == {"html", "docx", "xlsx"}
    for f in spec["files"]:
        p = ctx.reports.report_dir / spec["report_id"] / f["filename"]
        assert p.is_file() and p.stat().st_size > 500
        assert hashlib.sha256(p.read_bytes()).hexdigest() == f["sha256"]
    html = (ctx.reports.report_dir / spec["report_id"] / "report.html").read_text(encoding="utf-8")
    assert "组合权重饼图" in html and "滚动 12 个月权重漂移热力图" in html
    if mode == "bl":
        assert "观点来自课堂辩论" in html
    audit_info = ctx.audit.get(spec["report_id"])
    assert any(item["source"].startswith("portfolio:") for item in audit_info["evidence"])


def test_bl_prior_only_does_not_claim_debate_views(api):
    client, _ = api
    r = client.post("/api/advisor/portfolio", json={"symbols": SYMS[:5], "level": "R4", "mode": "bl"})
    assert r.status_code == 200
    data = r.json()
    assert "观点来自课堂辩论" not in data["views_disclaimer"]
    assert "先验" in data["views_disclaimer"]
    assert data["optimizer_extra"]["views_source"] == "prior_equilibrium_no_views"


def test_portfolio_report_r1_rejected_cleanly(api):
    client, _ = api
    r = client.post("/api/advisor/portfolio/report", json={"symbols": SYMS[:3], "level": "R1"})
    assert r.status_code == 400 and "R1" in str(r.json()["detail"])
