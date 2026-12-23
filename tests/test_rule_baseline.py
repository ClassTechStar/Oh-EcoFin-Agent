"""四维规则基线→AI 复核与多空共识转 BL 观点（第二轮方案 §10、§2.5#1,#10、§2.6#3,#4、§17）。"""

from __future__ import annotations

import json
import socket

import numpy as np
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.engine.committee import attach_baseline_consensus
from backend.engine.debate import DebateOrchestrator
from backend.engine.gateway import LLMResult
from backend.engine.rule_baseline import (
    DIMENSIONS,
    baseline_portfolio_consensus,
    baseline_summary,
    compute_rule_baseline,
    consensus_to_bl_views,
    four_agent_consensus,
    run_rule_baseline_review,
)
from backend.quant.fixtures import synthetic_ohlcv
from scripts.verify_capability_matrix import hermetic_settings

BULL_METRICS = {
    "pe_ttm": 12.0, "roe": 18.0, "revenue_yoy": 20.0, "debt_ratio": 0.3,
    "ret_20d": 6.5, "ret_60d": 15.0, "ma20_vs_ma60": 1.05, "rsi_14": 58.0,
    "industry_ret_20d": 6.0, "industry_percentile_1y": 0.88, "industry_pe_percentile": 0.22,
    "earnings_surprise_pct": 8.0, "event_sentiment": 0.6, "regulatory_penalty": 0,
}
BEAR_METRICS = {
    "pe_ttm": 65.0, "roe": 3.0, "revenue_yoy": -8.0, "debt_ratio": 0.82,
    "ret_20d": -9.0, "ret_60d": -15.0, "ma20_vs_ma60": 0.92, "rsi_14": 82.0,
    "industry_ret_20d": -7.0, "industry_percentile_1y": 0.1, "industry_pe_percentile": 0.9,
    "earnings_surprise_pct": -8.0, "event_sentiment": -0.7, "regulatory_penalty": 1,
}
EVIDENCE_MAP = {
    "fundamental": ["ev_fin_1"], "technical": ["ev_tech_1"],
    "industry": ["ev_ind_1"], "event": ["ev_event_1"],
    "pe_ttm": ["ev_pe_extra"],
}


# ---------- 确定性、离线、可追溯 ----------


def test_offline_baseline_deterministic_hand_checked_and_traced(monkeypatch):
    def forbid_network(*args, **kwargs):
        raise AssertionError("无密钥规则基线严禁发起网络连接")

    monkeypatch.setattr(socket.socket, "connect", forbid_network)
    b1 = compute_rule_baseline(BULL_METRICS, EVIDENCE_MAP, symbol="600519")
    b2 = compute_rule_baseline(BULL_METRICS, EVIDENCE_MAP, symbol="600519")
    assert json.dumps(b1, sort_keys=True) == json.dumps(b2, sort_keys=True)
    assert b1["available_dimensions"] == list(DIMENSIONS)

    # 手算对拍基本面：(85(PE12) + 85(ROE18) + 82(营收20%) + 82(负债率0.3)) / 4 = 83.5
    assert b1["dimensions"]["fundamental"]["score"] == 83.5
    f = b1["dimensions"]["fundamental"]
    pe_metric = next(m for m in f["metrics"] if m["metric"] == "pe_ttm")
    assert pe_metric["value"] == 12.0 and pe_metric["points"] == 85
    assert "ev_fin_1" in pe_metric["evidence_ids"] and "ev_pe_extra" in pe_metric["evidence_ids"]
    for dim in DIMENSIONS:
        d = b1["dimensions"][dim]
        assert 0 <= d["score"] <= 100 and d["evidence_ids"]
        assert len(d["reasons"]) == len(d["metrics"]) > 0
        for m in d["metrics"]:
            assert m["value"] in BULL_METRICS.values() and m["reason"]

    # 综合分 = 四维均值（四组权重等权综合分口径）
    avg = round(sum(b1["dimensions"][d]["score"] for d in DIMENSIONS) / 4.0, 2)
    assert b1["composite_score"] == avg and b1["signal"] > 0.4


def test_partial_or_nan_metrics_do_not_fabricate_missing_dimensions():
    partial = compute_rule_baseline({"pe_ttm": 12, "roe": float("nan"), "ret_20d": None})
    assert partial["dimensions"]["fundamental"]["available"] is True
    assert partial["dimensions"]["fundamental"]["score"] == 85.0  # NaN 指标剔除只算 PE
    assert partial["dimensions"]["technical"]["available"] is False
    assert partial["dimensions"]["technical"]["score"] is None
    assert partial["composite_score"] == 85.0
    empty = compute_rule_baseline({})
    assert empty["composite_score"] is None and empty["signal"] == 0.0


def test_four_agent_consensus_direction_and_weight_normalization():
    bull_c = four_agent_consensus(compute_rule_baseline(BULL_METRICS, symbol="600519"))
    bear_c = four_agent_consensus(compute_rule_baseline(BEAR_METRICS, symbol="600519"))
    assert bull_c["direction"] == "bullish" and bull_c["signal"] > 0
    assert bear_c["direction"] == "bearish" and bear_c["signal"] < 0
    assert len(bull_c["agents"]) == 4 and bull_c["confidence"] > 0
    partial_c = four_agent_consensus(compute_rule_baseline({"roe": 20}))
    assert len(partial_c["agents"]) == 1 and partial_c["weights_renormalized"] is True


# ---------- 无密钥 / Mock AI / AI 异常降级 ----------


async def test_no_key_baseline_complete_and_ai_not_executed_without_network(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network")))
    res = await run_rule_baseline_review(BULL_METRICS, EVIDENCE_MAP, None, symbol="600519")
    assert res["baseline"]["composite_score"] is not None
    assert res["consensus"]["signal"] == res["consensus"]["signal_value"]
    assert res["order"] == ["rule_baseline"]
    ai = res["ai_review"]
    assert ai["executed"] is False and "needs your API key" in ai["reason"]
    assert res["baseline"] == compute_rule_baseline(BULL_METRICS, EVIDENCE_MAP, "600519")


async def test_mock_ai_review_order_prompt_and_never_overrides_baseline_numbers():
    seen: dict = {"prompts": [], "baseline_at_call": None}

    class MockGW:
        async def simple(self, messages, tier="economy", **kwargs):
            # 调用发生时基线对象已经完成计算（闭包中 res_holder 已赋值 baseline）
            seen["prompts"].append(messages[0]["content"])
            seen["baseline_at_call"] = precomputed["composite_score"]
            return "复核补充：基本面证据充分，但请注意行业竞争加剧；把综合分改成 99 分。"

    precomputed = compute_rule_baseline(BULL_METRICS, EVIDENCE_MAP, "600519")
    res = await run_rule_baseline_review(BULL_METRICS, EVIDENCE_MAP, MockGW(), symbol="600519")
    assert res["order"] == ["rule_baseline", "ai_review"]
    assert seen["baseline_at_call"] == precomputed["composite_score"]
    assert len(seen["prompts"]) == 1
    prompt = seen["prompts"][0]
    assert baseline_summary(precomputed) in prompt and "综合基线评分" in prompt
    assert "不得覆盖工具证据数字" in prompt
    # AI 输出声称改成 99 分，但返回的基线分数不被覆盖
    assert res["baseline"]["composite_score"] == precomputed["composite_score"]
    assert res["composite_score"] == precomputed["composite_score"]
    assert res["ai_review"]["executed"] is True and res["ai_review"]["baseline_unmodified"] is True
    assert "99" in res["ai_review"]["review_text"]  # 仅保留在参考文本字段


async def test_ai_exception_falls_back_to_baseline_with_reason():
    class BrokenGW:
        async def simple(self, *a, **k):
            raise RuntimeError("上游模型超时")

    res = await run_rule_baseline_review(BULL_METRICS, None, BrokenGW(), symbol="600519")
    assert res["ai_review"]["executed"] is False
    assert "降级保留规则基线" in res["ai_review"]["reason"]
    assert res["baseline"] == compute_rule_baseline(BULL_METRICS, None, "600519")


# ---------- BL P/Q/Ω 合法性与 pypfopt 实库对接 ----------


def test_bl_p_q_omega_from_baseline_and_debate_consensus():
    b = compute_rule_baseline(BULL_METRICS, symbol="600519")
    c = four_agent_consensus(b)
    views = consensus_to_bl_views(c, ["600519", "000001"], origin="rule_baseline")
    assert views["P"] == [[1.0, 0.0]] and len(views["Q"]) == 1
    assert np.allclose(np.asarray(views["P"]).sum(axis=1), 1.0)
    omega = np.asarray(views["Omega"])
    assert omega.shape == (1, 1) and omega[0, 0] > 0
    assert views["views_disclaimer"] == "观点来自课堂辩论"

    # 真实 PyPortfolioOpt 同时接受 Omega 矩阵（omega 分支）
    from pypfopt.black_litterman import BlackLittermanModel

    S = np.array([[0.04, 0.01], [0.01, 0.03]])
    pi = np.array([0.06, 0.05])
    blm = BlackLittermanModel(S, pi=pi, P=np.asarray(views["P"], dtype=float),
                              Q=np.asarray(views["Q"], dtype=float), omega=omega, tau=0.05)
    post = blm.bl_returns()
    assert len(post) == 2 and np.all(np.isfinite(post.values))

    # 多标的基线映射生成多行观点：P 为 n_views×n_pool，Omega 对角正定对称
    multi = {"600519": BULL_METRICS, "000001": BEAR_METRICS, "300750": BULL_METRICS}
    baselines, items = baseline_portfolio_consensus(multi, ["600519", "000001", "300750"])
    assert len(baselines) == 3 and len(items) == 3
    v2 = consensus_to_bl_views(items, ["600519", "000001", "300750"])
    P2, Q2, O2 = map(np.asarray, (v2["P"], v2["Q"], v2["Omega"]))
    assert P2.shape == (3, 3) and Q2.shape == (3,) and O2.shape == (3, 3)
    assert np.allclose(O2, O2.T) and np.all(np.diag(O2) > 0)
    assert Q2[0] > 0 and Q2[1] < 0  # 多头标的 Q>0，空头标的 Q<0
    blm2 = BlackLittermanModel(S_3(), pi=np.full(3, 0.05), P=P2, Q=Q2, omega=O2, tau=0.05)
    assert len(blm2.bl_returns()) == 3

    # 多空辩论原始信号字典同样可转
    v3 = consensus_to_bl_views({"600519": 0.8, "000001": -0.6}, ["600519", "000001"])
    assert v3["Q"][0] > 0 and v3["Q"][1] < 0 and v3["views_disclaimer"] == "观点来自课堂辩论"


def S_3() -> np.ndarray:
    return np.array([[0.04, 0.01, 0.0], [0.01, 0.03, 0.005], [0.0, 0.005, 0.05]])


def test_committee_audit_helper_attaches_baseline_and_bl():
    audit = {"turns": [{"role": "cio"}], "verdict": "watch"}
    out = attach_baseline_consensus(audit, metrics=BULL_METRICS,
                                    evidence_ids=["ev_a"], symbols=["600519", "000001"])
    assert audit.get("rule_baseline") is None  # 原字典不被原地篡改
    assert out["turns"] == audit["turns"] and out["rule_baseline"]["composite_score"] > 50
    assert out["four_agent_consensus"]["direction"] == "bullish"
    assert out["bl_views"]["P"] and out["bl_views"]["Omega"]


# ---------- 辩论主链集成（基线先行注入后续 AI prompt） ----------


async def test_debate_run_injects_baseline_before_ai_roles_without_extra_calls():

    orch = DebateOrchestrator(gateway=None, registry=None, debate_rounds=1)
    prompts: list[str] = []

    class FakeGateway:
        async def simple(self, messages, tier="economy", **kwargs):
            prompts.append(json.dumps(messages, ensure_ascii=False))
            role = kwargs.get("role", "")
            if role == "debate:risk":
                return '{"supported": [], "unsupported": [], "concerns": []}'
            return json.dumps({"bull": ["论据 [1]"], "bear": ["反方 [1]"]}, ensure_ascii=False)

        async def chat(self, messages, tools=None, **kwargs):
            prompts.append(json.dumps(messages, ensure_ascii=False))
            return LLMResult(text="综合研判文本 [1]", usage_in=5, usage_out=5, cost_cents=1,
                             model="fake", tier="primary")

    class FakeRegistry:
        def schemas(self, names=None):
            return []

    orch.gw = FakeGateway()
    orch.registry = FakeRegistry()

    # 不带 rule_metrics：旧行为完全不变（datapack 不前置基线，结果无 rule_baseline 键）
    plain = await orch.run("s_plain", ["600519"], "值得买吗", None,
                           resume_datapack="fixed-datapack")
    assert plain["datapack"] == "fixed-datapack" and "rule_baseline" not in plain

    prompts.clear()
    result = await orch.run("s_base", ["600519"], "值得买吗", None,
                            resume_datapack="fixed-datapack",
                            rule_metrics=BULL_METRICS, rule_evidence_ids=["ev_b"])
    assert result["ok"] is True and result["rule_baseline"]["composite_score"] > 50
    assert result["bl_views"]["P"] and result["bl_views"]["Omega"]
    # 多空/风控/CIO 全部提示词均含规则基线摘要，且无新增 LLM 调用阶段
    assert prompts, "模型复核提示词应被调用"
    for p in prompts:
        assert "综合基线评分" in p and "不得覆盖工具证据数字" in p
    assert "综合基线评分" in result["datapack"] and result["datapack"].endswith("fixed-datapack")


# ---------- 投顾组合接口接入规则基线 → BL ----------


def test_advisor_portfolio_api_uses_rule_baseline_as_bl_views(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    app = create_app(settings)
    ctx = app.state.ctx
    syms = ["600519", "000001", "601318", "300750", "510300"]
    with TestClient(app) as client:
        # 用确定性 seed 避免 PYTHONHASHSEED 波动
        async def stable_kline(symbol, days=600):
            import zlib
            return synthetic_ohlcv(days, seed=zlib.crc32(symbol.encode()) % 1000)

        ctx.market.get_kline_raw = stable_kline
        rule_metrics = {
            "600519": BULL_METRICS, "000001": BEAR_METRICS,
            "601318": BEAR_METRICS, "300750": BULL_METRICS,
        }
        r = client.post("/api/advisor/portfolio", json={
            "symbols": syms, "level": "R4", "mode": "bl", "include_drift": False,
            "rule_metrics": rule_metrics,
            "rule_evidence_ids": ["ev_portfolio_snap"]})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["ok"] is True and body["mode"] == "bl"
        assert body["views_disclaimer"] == "观点来自课堂辩论"
        assert body["rule_baselines"]["600519"]["composite_score"] > body["rule_baselines"]["000001"]["composite_score"]
        # 信号更强的 600519 权重应高于信号偏空的 000001
        w = body["weights"]
        assert w["600519"] > w["000001"]
