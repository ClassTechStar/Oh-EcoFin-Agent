"""R2-S15-T01 第二轮跨模块全链路联调、五场景适配与五条红线验收。

全程 hermetic 临时目录 + 零密钥 + 零网络；每条异常/边界路径均独立成例，
运行 JUnit 结果可生成 docs/reports/round2-e2e-results.json（含每条用例名称/耗时/状态）。
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import subprocess
import sys
import zlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation
from pydantic import BaseModel, Field

from backend.app import create_app
from backend.data.degradation import LocalSnapshotStore, degrade_daily_bars
from backend.engine.gateway import LLMResult, ToolCall
from backend.engine.rule_baseline import (
    compute_rule_baseline,
    consensus_to_bl_views,
    four_agent_consensus,
    run_rule_baseline_review,
)
from backend.extraction.items import ALLOWED_TRANSITIONS, ExtractionStateError
from backend.mcp.adapter import OPEN_WORLD_TOOLS, READONLY_TOOLS, McpAdapter
from backend.mcp.supervisor import ExternalMcpSupervisor
from backend.quant.alpha158 import FACTOR_SPECS, FactorEngine
from backend.quant.backtest_charts import build_four_chart_blocks
from backend.quant.data_health import check_data_health, synthetic_bad_data
from backend.quant.fixtures import synthetic_ic_decay_panel, synthetic_ohlcv
from backend.quant.research_metrics import ic_decay
from backend.quant.workflow import resolve_effective_max_folds, run_qrun
from backend.scenarios import apply_profile
from backend.tools.advisor import WILLINGNESS_QUESTIONS
from backend.tools.registry import ToolSpec
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent
SYMS = ["600519", "000001", "601318", "300750", "510300", "600036"]


class _ProbeParams(BaseModel):
    symbol: str = Field("600519")


async def _s8_probe(symbol: str = "600519") -> dict:
    return {"ok": True, "symbol": symbol, "price": 1500.0,
            "result_hash": "e2e_probe_rh", "summary": "600519 教学行情快照"}


class _StubGateway:
    def __init__(self, items: list):
        self.items = list(items)

    async def chat(self, messages, tools=None, **kwargs):
        return self.items.pop(0)

    async def simple(self, *a, **k):
        return "无"


def _make_e2e_app(tmp_path: Path, profile: str = ""):
    settings = hermetic_settings(str(tmp_path))
    if profile:
        apply_profile(settings, profile)
    settings.app.demo_mode = True  # 全链路联调强制离线卡带，禁用真实行情后台线程
    app = create_app(settings)
    ctx = app.state.ctx

    async def fake_kline(symbol: str, days: int = 500, adjust: str = "hfq"):
        return synthetic_ohlcv(days, seed=zlib.crc32(symbol.encode()) % 1000)

    ctx.market.get_kline_raw = fake_kline  # type: ignore[assignment]
    return app, ctx, settings


def test_chain_a_capacity_guardrail_optimizer_compliance_four_charts_pptx(tmp_path):
    with TestClient(_make_e2e_app(tmp_path, "research")[0]) as client:
        # 容量 Limited + 意愿激进 → 护栏强制保守
        assess = client.post("/api/advisor/assess", json={
            "willingness_answers": [
                {"qid": q["qid"], "choice": max(q["options"], key=lambda o: o["score"])["text"]}
                for q in WILLINGNESS_QUESTIONS],
            "emergency_months": "0", "monthly_income": "5000",
            "monthly_expense": "5000", "planned_investment": "0", "persist": True,
        })
        assert assess.status_code == 200, assess.text
        a = assess.json()
        assert a["capacity_band"] == "Limited" and a["guardrail_applied"] is True

        # 组合收益承诺违规 → needs_human_review + 明细
        bad = client.post("/api/advisor/portfolio", json={
            "symbols": SYMS, "level": "R4",
            "statement": "按模型测算本组合保证收益，年化 15% 必达"}).json()
        assert bad["compliance_report"]["needs_human_review"] is True
        assert any(v["rule"] == "return_promise" for v in bad["compliance_report"]["violations"])

        # 合规组合报告 → weights_pie + drift_heatmap + G1–G5 + PPTX sha
        rep = client.post("/api/advisor/portfolio/report", json={
            "symbols": SYMS, "level": "R4", "include_drift": True, "statement": "历史波动数据仅供教学演示"}).json()
        assert rep["status"] == "ready" and rep["audit"]["status"] == "passed"
        views = [b.get("view") for b in rep["blocks"]]
        assert "weights_pie" in views and "drift_heatmap" in views
        rid = rep["report_id"]
        pptx = client.get(f"/api/reports/{rid}/export/pptx")
        assert pptx.status_code == 200
        sha = hashlib.sha256(pptx.content).hexdigest()
        assert pptx.headers["x-report-sha256"] == sha
        prs = Presentation(io.BytesIO(pptx.content))
        assert len(prs.slides) >= 5 and "600519" in "\n".join(
            sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)

        # 回测四图接口 → 打包报告块 → G4 审计 → PPTX 嵌四张图
        four = client.post("/api/advisor/backtest-four-charts", json={
            "risk_level": "R4", "amount": 100000, "start_date": "2024-01-02",
            "end_date": "2026-06-30", "max_points": 120}).json()
        assert all(v <= 0.0 for v in four["underwater"]["drawdown"])
        cr = client.post("/api/reports", json={
            "title": "全链路四图报告", "blocks": build_four_chart_blocks(four)}).json()
        assert cr["audit"]["gates"][3]["gate"] == "G4_CHART" and cr["audit"]["gates"][3]["status"] == "pass"
        four_pptx = client.get(f"/api/reports/{cr['report_id']}/export/pptx")
        assert four_pptx.status_code == 200
        assert len(Presentation(io.BytesIO(four_pptx.content)).slides) >= 6


def test_chain_b_qrun_purged_dsr_alpha158_ic_decay_and_data_health(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    out = tmp_path / "qrun_e2e"
    res = run_qrun(ROOT / "workflow.yaml", out, settings=settings)
    assert res["ok"] is True and res["n_trials"] >= 2 and res["folds_executed"] >= 1
    assert res["embargo_bars"] == 5 and 0.0 <= res["dsr"] <= 1.0 and 0.0 <= res["psr"] <= 1.0
    assert (out / "qrun_result.json").is_file() and (out / "test" / "evaluation.json").is_file()

    assert len(FACTOR_SPECS) == 158
    ohlcv = synthetic_ohlcv(days=200, seed=11)
    factors = FactorEngine().compute(ohlcv, names=[s["name"] for s in FACTOR_SPECS[:3]])
    assert len(factors) == len(ohlcv)

    sig, price, _ = synthetic_ic_decay_panel(days=300, n_symbols=40, seed=7)
    ic = ic_decay(sig, price)
    assert ic["ok"] is True and ic["half_life"] is not None and ic["forward_return_used_only_for_eval"] is True
    assert check_data_health({"600519": ohlcv})["status"] == "green"
    bad = check_data_health(synthetic_bad_data())
    assert bad["status"] == "red" and bad["ok"] is False and bad["issues"]


def test_chain_c_document_pending_confirm_report_g1_g5_and_sse_sources(tmp_path):
    from backend.reports.models import ReportComposeRequest

    app, ctx, settings = _make_e2e_app(tmp_path)
    with TestClient(app) as client:
        # 文本层预览 → pending → 字段确认
        from backend.extraction.items import ExtractionItemStore

        doc = ctx.documents.import_text("营业收入 12.5 亿元，较上年增长 8.3%", name="e2e_report.txt")
        store = ExtractionItemStore(ctx.db)
        item = store.add_points(doc["doc_id"], [{
            "page": 1, "quote": "营业收入 12.5 亿元，较上年增长 8.3%",
            "value": "12.5", "unit": "亿元", "text": "营业收入 12.5 亿元",
            "kind": "fact", "source_method": "text_layer", "confidence": 0.9,
        }])
        assert item[0]["status"] == "pending"
        confirmed = store.transition(item[0]["id"], "confirmed", confirmed_by="teacher_e2e")
        assert confirmed["status"] == "confirmed" and confirmed["confirmed_by"] == "teacher_e2e"

        # confirmed 要点可进报告 G1–G5；pending 要点被拒
        good = ctx.reports.compose(ReportComposeRequest.model_validate({
            "title": "文档证据链报告",
            "blocks": [{"type": "extraction", "doc_id": doc["doc_id"], "sha": doc["sha256"],
                        "points": [{"quote": "营业收入 12.5 亿元，较上年增长 8.3%",
                                    "text": "营业收入 12.5 亿元", "value": "12.5", "unit": "亿元",
                                    "kind": "fact", "page": 1, "item_id": item[0]["id"]}]}],
        }))
        assert good["status"] == "ready" and good["audit"]["status"] == "passed"
        assert good["blocks"][0]["source"]["confirmation_gate"] == "confirmed_only"

        # SSE sources 事件与 trace 聚合
        ctx.registry.register(ToolSpec("e2e_probe", "全链路行情快照", _ProbeParams,
                                       _s8_probe, parallel_safe=True))
        tid = "E2EChainCTrace_001"
        ctx.react.gw = _StubGateway([
            LLMResult(text="", tool_calls=[ToolCall(
                id="tc_e2e", name="e2e_probe", arguments='{"symbol":"600519"}')]),
            LLMResult(text="600519 教学快照价格 1500 元 [1]，见来源清单。"),
        ])
        chat = client.post("/api/chat", json={
            "message": "只查询 600519 教学快照价格并附来源", "mode": "chat",
            "session_id": "e2e_chain_c"}, headers={"X-Trace-ID": tid})
        assert chat.status_code == 200 and chat.headers.get("x-trace-id") == tid
        assert "event: sources" in chat.text and "event: done" in chat.text
        assert chat.text.index("event: sources") < chat.text.index("event: done")
        exp = client.get(f"/api/traces/{tid}")
        assert exp.status_code == 200 and exp.json()["envelope_hashes_valid"] is True
        assert exp.json()["counts"]["tool_calls"] >= 1


def test_chain_d_rule_baseline_no_key_trace_views_and_skill_governance(tmp_path):
    from scripts import eval_skills as es

    metrics = {"fundamental": {"roe": 0.15, "revenue_growth": 0.12},
               "technical": {"momentum_20": 0.06, "ma_cross": 1.0},
               "industry": {"industry_momentum": 0.03},
               "event": {"policy_score": 0.2}}
    base = compute_rule_baseline(metrics)
    assert base["composite_score"] is not None and -1 <= base["signal"] <= 1
    cons = four_agent_consensus(base)
    views = consensus_to_bl_views(cons, ["600519", "000001"])
    assert views and "P" in views and "Q" in views and "Omega" in views
    rev = asyncio.run(run_rule_baseline_review(metrics))
    assert rev["baseline"]["composite_score"] == base["composite_score"]
    assert rev["ai_review"]["executed"] is False and "needs your API key" in rev["ai_review"]["reason"]

    assert es.main(["--check"]) == 0

    # 无密钥规则基线对话 + trace 信封
    app, ctx, _ = _make_e2e_app(tmp_path)
    with TestClient(app) as client:
        tid = "E2EChainDTrace_001"
        ctx.react.gw = _StubGateway([LLMResult(text="规则基线已完成，仅供教学演示，不构成投资建议。")])
        r = client.post("/api/chat", json={
            "message": "介绍本月风险提示", "mode": "chat", "session_id": "e2e_chain_d"},
            headers={"X-Trace-ID": tid})
        assert r.status_code == 200 and r.headers.get("x-trace-id") == tid
        exp = client.get(f"/api/traces/{tid}")
        assert exp.status_code == 200 and exp.json()["envelope_hashes_valid"] is True
        assert "sk-" not in json.dumps(exp.json(), ensure_ascii=False)


def test_chain_e_sentiment_weekly_degradation_and_mcp_isolation(tmp_path):

    bench = subprocess.run([sys.executable, "scripts/run_sentiment_benchmark.py", "--offline", "--check"],
                           cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert bench.returncode == 0, bench.stdout + bench.stderr
    assert json.loads((ROOT / "eval/results/sentiment_benchmark.json").read_text(encoding="utf-8")) \
        ["lexicon_baseline"]["executed"] is True

    app, ctx, settings = _make_e2e_app(tmp_path)
    with TestClient(app) as client:
        card = client.post("/api/analysis/weekly-demo", json={
            "ticker": "600519", "prediction_date": "2026-12-18",
            "lookback_weeks": 8, "include_fundamentals": True})
        assert card.status_code == 200 and card.json()["banner"] == "教学演示，不构成预测"

    def _down(_sym):
        raise ConnectionError("三家全断模拟")

    store = LocalSnapshotStore(tmp_path / "empty_market_snaps")
    degraded = degrade_daily_bars("000977", online_fetchers={"akshare": _down, "eastmoney": _down,
                                                              "hithink": _down}, snapshot_store=store)
    assert degraded["tier"] == "demo" and degraded["is_demo"] is True and degraded["as_of"]
    assert "无真实数据库/快照时仅 DEMO 可跑，真实回测不伪造" in degraded["no_real_db_notice"]

    # 外部 MCP 注入 A 失败，B 可调用；内置 10 只读白名单不变
    class _BClient:
        async def start(self):
            return None

        async def request(self, method, params, timeout):
            return {"tools": [{"name": "readonly_echo", "description": "只读示例",
                               "annotations": {"readOnlyHint": True}}]} if method == "tools/list" \
                else {"result": params}

        async def notify(self, method, params):
            return None

        async def close(self):
            return None

    def _factory(spec):
        if spec.name == "srv_a":
            raise RuntimeError("模拟启动失败")
        return _BClient()

    sup = ExternalMcpSupervisor([
        {"name": "srv_a", "command": "python"}, {"name": "srv_b", "command": "python"}],
        client_factory=_factory)
    st = asyncio.run(sup.start_all())
    by = {s["name"]: s for s in st["servers"]}
    assert by["srv_a"]["status"] == "failed" and by["srv_b"]["status"] == "running"
    call = asyncio.run(sup.call_external_tool("srv_b", "readonly_echo", {"x": 1}))
    assert call["ok"] is True and call["qualified_tool"] == "ext:srv_b:readonly_echo"
    assert len(READONLY_TOOLS) == 10 and len(OPEN_WORLD_TOOLS) == 0
    adapter = McpAdapter(settings)
    with pytest.raises(ValueError, match="MCP 未暴露工具"):
        asyncio.run(adapter.call("paper_order", {}))


@pytest.mark.parametrize("profile,expected", [
    ("classroom", {"app.demo_mode": True, "ui.elder_mode": True, "ui.hide_cost": True,
                   "eval.fixed_seed": 42}),
    ("research", {"app.demo_mode": False, "memory.lessons_visible": True, "reports.immutable": True,
                  "quant.cpcv_enabled": True, "quant.dsr_metadata": True,
                  "quant.ic_decay_enabled": True, "quant.turnover_metadata": True}),
    ("offline", {"llm.disabled": True, "mcp.local_only": True,
                 "debate.single_view_with_risk_list": True}),
    ("low_end", {"ui.max_table_rows": 1280, "startup.staged": True, "quant.autoload": False,
                 "quant.max_folds": 2, "quant.chart_animation": False,
                 "quant.chart_max_points": 120, "documents.ocr_enabled": False,
                 "documents.low_end": True}),
    ("compliance", {"compliance.mode": True, "compliance.descriptive_only": True,
                    "reports.forbid_rating_terms": True}),
])
def test_five_scenarios_adaptation_and_live_dual_switch(tmp_path, profile, expected):
    settings = hermetic_settings(str(tmp_path))
    apply_profile(settings, profile)
    for dotted, val in expected.items():
        group, attr = dotted.split(".", 1)
        assert getattr(getattr(settings, group), attr) == val, f"{profile}:{dotted}"
    assert settings.execution.live_enabled is False
    if profile == "low_end":
        from backend.extraction.extract import ocr_is_allowed

        assert ocr_is_allowed(enable_ocr=True, settings=settings) is False
        assert resolve_effective_max_folds(settings=settings) == 2
    settings.app.demo_mode = True  # 场景字段断言完成后强制 hermetic，禁真实行情后台线程
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/live/status").json()["enabled"] is False
        assert client.get("/api/health").status_code == 200
    assert "finrl" not in (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()


def test_exception_paths_and_five_red_lines(tmp_path):
    from backend.audit.evidence import build_evidence
    from backend.extraction.items import ExtractionItemStore
    from backend.reports.models import ReportComposeRequest

    # 红线1：G2_EVIDENCE 语义不变，value_num=None 不登记为数字证据
    assert "confirmed" not in ALLOWED_TRANSITIONS["rejected"]
    ev_none, _ = build_evidence({
        "report_id": "rpt_none_val",
        "blocks": [{"id": "b1", "type": "portfolio",
                    "data": {"table": {"columns": ["日期", "值"], "rows": [["2026-01-01", None]]}}}],
    }, 1000)
    assert all(e.get("value_num") is None for e in ev_none)

    app, ctx, settings = _make_e2e_app(tmp_path)
    with TestClient(app) as client:
        # 边界1：未确认抽取要点进报告被拒
        doc = ctx.documents.import_text("营业收入 9.9 亿元", name="e2e_bad.txt")
        items = ExtractionItemStore(ctx.db)
        it = items.add_points(doc["doc_id"], [{"page": 1, "quote": "营业收入 9.9 亿元",
                                               "value": "9.9", "unit": "亿元", "text": "营业收入 9.9 亿元",
                                               "kind": "fact", "source_method": "text_layer"}])
        with pytest.raises(Exception) as e:
            ctx.reports.compose(ReportComposeRequest.model_validate({
                "title": "未确认拒绝测试",
                "blocks": [{"type": "extraction", "doc_id": doc["doc_id"], "sha": doc["sha256"], "points": [
                    {"quote": "营业收入 9.9 亿元", "text": "营业收入 9.9 亿元",
                     "value": "9.9", "unit": "亿元", "kind": "fact", "page": 1}]}],
            }))
        assert getattr(e.value, "code", "") == "unconfirmed_extraction"
        # 边界2：非法状态迁移 rejected→confirmed
        items.transition(it[0]["id"], "rejected")
        with pytest.raises(ExtractionStateError):
            items.transition(it[0]["id"], "confirmed")

        # 边界3：无密钥模型项 executed=false；边界4：非法 X-Trace-ID 400 无副作用
        sb = json.loads((ROOT / "eval/results/sentiment_benchmark.json").read_text(encoding="utf-8"))
        assert sb["model_scorer"]["executed"] is False and "API key" in sb["model_scorer"]["reason"]
        before = ctx.db.query_one("SELECT COUNT(*) AS c FROM agent_runs")["c"]
        for bad_tid in ("short", "bad trace", "x" * 65):
            r = client.post("/api/chat", json={"message": "你好", "mode": "chat"},
                            headers={"X-Trace-ID": bad_tid})
            assert r.status_code == 400
        assert ctx.db.query_one("SELECT COUNT(*) AS c FROM agent_runs")["c"] == before

        # 边界5：阻断报告禁止导出 PPTX；审计服务 G1–G5 定义完整
        with pytest.raises(Exception) as rp:
            ctx.reports.compose(ReportComposeRequest.model_validate({
                "title": "收益承诺阻断报告",
                "blocks": [{"type": "text", "text": "保证收益，本产品稳赚不赔"}],
            }))
        assert getattr(rp.value, "audit", {}).get("status") == "blocked"
        blocked_exp = client.get(f"/api/reports/{rp.value.report_id}/export/pptx")
        assert blocked_exp.status_code == 400 and blocked_exp.json()["detail"]["code"] == "report_blocked_export"
        assert len(READONLY_TOOLS) == 10 and len(OPEN_WORLD_TOOLS) == 0
        assert settings.execution.live_enabled is False
