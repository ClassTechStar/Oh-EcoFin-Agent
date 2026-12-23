"""R2-S8-T04 S8 端到端联调：五步教程、两策略回测、信号中心、四图、PPTX sha、人工复核与合规 trace 导出。"""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import zlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation
from pydantic import BaseModel, Field

from backend.app import create_app
from backend.engine.gateway import LLMResult, ToolCall
from backend.mcp.adapter import OPEN_WORLD_TOOLS, READONLY_TOOLS
from backend.quant.fixtures import synthetic_ohlcv
from backend.quant.strategy_recommend import STRATEGY_LIBRARY
from backend.reports.models import ReportAuditError
from backend.scenarios import apply_profile
from backend.tools.registry import ToolSpec
from backend.trace import trace_context
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
SYMS = ["600519", "000001", "601318", "300750", "510300"]


class _S8ProbeParams(BaseModel):
    symbol: str = Field("600519")


async def _s8_probe(symbol: str = "600519") -> dict:
    return {"ok": True, "symbol": symbol, "close": 1512.5, "result_hash": "s8_probe_rh",
            "summary": "历史行情客观快照"}


class _ScriptGateway:
    def __init__(self, items: list):
        self.items = list(items)

    async def chat(self, messages, tools=None, **kwargs):
        return self.items.pop(0)

    async def simple(self, *a, **k):
        return "无"


def _clean_app(tmp_path: Path):
    settings = hermetic_settings(str(tmp_path))
    app = create_app(settings)
    with TestClient(app) as client:
        ctx = app.state.ctx

        async def fake_kline(symbol: str, days: int = 500, adjust: str = "hfq"):
            return synthetic_ohlcv(days, seed=zlib.crc32(symbol.encode()) % 1000)

        ctx.market.get_kline_raw = fake_kline  # type: ignore[assignment]
        yield client, app, settings


@pytest.fixture()
def s8_api(tmp_path):
    yield from _clean_app(tmp_path)


def test_s8_end_to_end_strategy_signal_four_chart_pptx_and_five_steps(s8_api):
    client, app, settings = s8_api

    # 1. 两策略推荐与金额缩放回测
    rec = client.post("/api/advisor/strategy-recommend", json={
        "risk_level": "R4", "amount": 100000,
        "start_date": "2025-01-02", "end_date": "2025-12-31"}).json()
    assert rec["strategies_count"] == 2 and len(rec["strategies"]) == 2
    sid = rec["strategies"][0]["id"]
    bt1 = client.post("/api/advisor/strategy-backtest", json={
        "risk_level": "R4", "strategy_id": sid, "amount": 100000,
        "start_date": "2025-01-02", "end_date": "2025-12-31"}).json()
    bt2 = client.post("/api/advisor/strategy-backtest", json={
        "risk_level": "R4", "strategy_id": sid, "amount": 200000,
        "start_date": "2025-01-02", "end_date": "2025-12-31"}).json()
    assert bt2["equity"][-1] == pytest.approx(2.0 * bt1["equity"][-1], rel=1e-12)

    # 2. 信号消息中心生成 → 历史分页 → 标记已读闭环
    gen = client.post("/api/advisor/signals/generate", json={"risk_level": "R4", "strategy_id": sid}).json()
    assert gen["count"] == 2 and gen["live_order_sent"] is False
    first_sig = gen["created"][0]["signal_id"]
    lst = client.get("/api/advisor/signals", params={"page": 1, "page_size": 10}).json()
    assert lst["total"] >= 2 and any(s["signal_id"] == first_sig for s in lst["items"])
    assert client.post(f"/api/advisor/signals/{first_sig}/read").json()["signal"]["is_read"] is True
    again = client.get("/api/advisor/signals", params={"page": 1, "page_size": 10}).json()
    assert next(s for s in again["items"] if s["signal_id"] == first_sig)["is_read"] is True

    # 3. 四图接口数据 → 打包报告块进报告 G1–G5 审计 → 导出 PPTX 下载 sha 三方一致
    four = client.post("/api/advisor/backtest-four-charts", json={
        "risk_level": "R4", "strategy_id": sid, "amount": 100000,
        "start_date": "2024-01-02", "end_date": "2026-06-30", "max_points": 120}).json()
    assert all(v <= 0.0 for v in four["underwater"]["drawdown"])
    assert all(len(r) == 12 for r in four["monthly_heatmap"]["matrix"])

    from backend.quant.backtest_charts import build_four_chart_blocks

    cr = client.post("/api/reports", json={
        "title": "S8 联调四图报告", "blocks": build_four_chart_blocks(four)}).json()
    assert cr["status"] == "ready" and cr["audit"]["status"] == "passed"
    rid = cr["report_id"]
    exp = client.get(f"/api/reports/{rid}/export/pptx")
    assert exp.status_code == 200
    sha = hashlib.sha256(exp.content).hexdigest()
    assert exp.headers["x-report-sha256"] == sha
    assert len(Presentation(io.BytesIO(exp.content)).slides) >= 6
    files = client.get(f"/api/reports/{rid}").json()["files"]
    assert any(f["format"] == "pptx" and f["sha256"] == sha for f in files)

    # 4. 含权重饼图/漂移数据的组合报告 → 导出 PPTX → 含标的权重文本与嵌图
    pr = client.post("/api/advisor/portfolio/report", json={
        "symbols": SYMS, "level": "R4", "include_drift": True}).json()
    assert pr["status"] == "ready"
    p_exp = client.get(f"/api/reports/{pr['report_id']}/export/pptx")
    assert p_exp.status_code == 200
    p_prs = Presentation(io.BytesIO(p_exp.content))
    texts = [sh.text_frame.text for s in p_prs.slides for sh in s.shapes if sh.has_text_frame]
    joined = "\n".join(texts)
    assert "600519" in joined and "免责声明" in joined and "引用" in joined

    # 5. 五步教程组件挂载与顺序契约（Node SSR 实跑 TS 步骤序列与四图模型）
    node_script = r"""
    import { createServer } from 'vite'
    const server = await createServer({ root: process.cwd(), server: { middlewareMode: true }, appType: 'custom', logLevel: 'silent' })
    try {
      const m = await server.ssrLoadModule('/src/composables/useAdvisorFiveSteps.ts')
      const seq = []
      let idx = 0
      seq.push(m.ADVISOR_FIVE_STEPS[idx].step)
      for (let k = 0; k < 5; k++) { idx = m.fiveStepIndex(idx, 'next'); seq.push(m.ADVISOR_FIVE_STEPS[idx].step) }
      console.log(JSON.stringify({ seq, keys: m.ADVISOR_FIVE_STEPS.map(s => s.key) }))
    } finally { await server.close() }
    """
    proc = subprocess.run(["node", "--input-type=module", "-e", node_script],
                          cwd=str(FRONTEND), capture_output=True, text=True, timeout=60,
                          encoding="utf-8", errors="replace")
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["seq"] == [1, 2, 3, 4, 5, 5]  # 五步依次推进到底后停在第 5 步不越界
    assert out["keys"] == ["risk_return_model", "mean_variance", "advanced_constraints",
                           "black_litterman", "hrp_hierarchical"]
    av_src = (FRONTEND / "src/views/AdvisorView.vue").read_text(encoding="utf-8")
    assert "<AdvisorFiveSteps" in av_src and "<BacktestFourCharts" in av_src and "<StrategyRecommendCards" in av_src


def test_s8_compliance_scenario_human_review_trace_export_and_download_safety(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    apply_profile(settings, "compliance")
    # 验证 compliance 场景在 Settings 上真实生效（不是只返回元数据）
    assert settings.compliance.mode is True and settings.compliance.descriptive_only is True
    assert settings.reports.forbid_rating_terms is True
    assert settings.execution.live_enabled is False

    tid = "ComplianceS8Trace_001"
    app = create_app(settings)
    ctx = app.state.ctx
    ctx.registry.register(ToolSpec("s8_compliance_probe", "S8 合规链路只读行情快照探测", _S8ProbeParams,
                                   _s8_probe, parallel_safe=True))

    with TestClient(app) as client:
        clean_report_args = json.dumps({
            "title": "合规课堂历史行情描述",
            "blocks": [{"type": "text", "title": "客观描述",
                        "text": "本节仅陈述历史行情截面与估值分位事实，不构成任何买卖建议。"}],
        }, ensure_ascii=False)
        ctx.react.gw = _ScriptGateway([
            LLMResult(text="", tool_calls=[ToolCall(
                id="s8_tc_probe", name="s8_compliance_probe",
                arguments=json.dumps({"symbol": "600519"}))]),
            LLMResult(text="", tool_calls=[ToolCall(
                id="s8_tc_rep", name="report_compose", arguments=clean_report_args)]),
            LLMResult(text="已完成客观数据整理，相关数值仅作历史描述，不构成投资建议。"),
        ])
        chat = client.post("/api/chat", json={
            "message": "只查询 600519 历史行情快照并整理客观描述报告",
            "mode": "chat", "session_id": "s8_comp_sess"}, headers={"X-Trace-ID": tid})
        assert chat.status_code == 200, chat.text
        assert chat.headers.get("x-trace-id") == tid

        # 同一 trace 下注入两类合规阻断：收益承诺 + 合规场景禁用买入评级词汇
        with pytest.raises(ReportAuditError):
            with trace_context(tid):
                ctx.reports.compose(__import__("backend.reports.models", fromlist=["ReportComposeRequest"])
                                    .ReportComposeRequest.model_validate({
                                        "title": "违规收益承诺测试",
                                        "blocks": [{"type": "text", "text": "本产品年化收益必达，稳赚不赔"}],
                                    }))
        rating_exc = None
        with pytest.raises(ReportAuditError) as exc_info:
            with trace_context(tid):
                from backend.reports.models import ReportComposeRequest

                ctx.reports.compose(ReportComposeRequest.model_validate({
                    "title": "合规模式评级词测试",
                    "blocks": [{"type": "text", "text": "给予买入评级，强烈推荐并建议买入"}],
                }))
        rating_exc = exc_info.value
        assert rating_exc.audit["rating_terms_scan"]["hit_count"] >= 1
        assert rating_exc.audit["return_promise_scan"]["hit_count"] == 0
        assert all(g["status"] == "pass" for g in rating_exc.audit["gates"] if g["gate"] != "G3_NUMBERS")
        blocked_rid = rating_exc.report_id

        # 合规导出 trace：关联 runs / tool_calls / 报告 / RETURN_PROMISE 与 RATING_TERMS 审计事件
        exp = client.get(f"/api/traces/{tid}")
        assert exp.status_code == 200
        data = exp.json()
        assert data["trace_id"] == tid and data["envelope_hashes_valid"] is True
        assert data["counts"]["runs"] == 1 and data["counts"]["reports"] >= 1
        assert data["counts"]["tool_calls"] >= 2
        gates_seen = {ev["gate"] for ev in data["audit_events"]}
        assert "RETURN_PROMISE" in gates_seen and "RATING_TERMS" in gates_seen
        assert all(ev["trace_id"] == tid for ev in data["audit_events"])

        # 被合规阻断的报告禁止导出 PPTX（返回明确 report_blocked_export，不写文件）
        bp = client.get(f"/api/reports/{blocked_rid}/export/pptx")
        assert bp.status_code == 400 and bp.json()["detail"]["code"] == "report_blocked_export"
        assert not (Path(settings.reports.dir) / blocked_rid / "report.pptx").exists()

        # 人工复核标志在 advisor 合规接口准确切换
        rev_bad = client.post("/api/advisor/statement", json={"text": "承诺保本，年化20%必达"}).json()
        assert rev_bad["needs_human_review"] is True and rev_bad["human_review_reasons"]
        rev_ok = client.post("/api/advisor/statement", json={"text": "历史表现仅供参考，市场有风险"}).json()
        assert rev_ok["needs_human_review"] is False

        # 红线保持：实盘关闭、MCP 10 只读工具与 OPEN_WORLD 空集合不变
        assert client.get("/api/live/status").json()["enabled"] is False
        assert len(READONLY_TOOLS) == 10 and len(OPEN_WORLD_TOOLS) == 0

    # report_id 路径穿越与非白字符标题下载安全
    with TestClient(create_app(hermetic_settings(str(tmp_path / "safety")))) as c2:
        for bad_id in ("..%2F..%2Fconfig", "....//....//data", "rpt_..%2F..%2Fetc"):
            r = c2.get(f"/api/reports/{bad_id}/export/pptx")
            assert r.status_code in (400, 404, 405, 422) and "def " not in r.text[:100]

        # 构造标题含路径分隔符/引号/换行的合成 spec 直接落盘目录测试文件名白字符
        from backend.reports.service import _safe_filename

        evil_title = '正常标题/../../evil\\"name\r\n.pptx'
        fn = f"{_safe_filename(evil_title)}.pptx"
        assert "/" not in fn and "\\" not in fn and "\r" not in fn and "\n" not in fn and '"' not in fn
        assert ".." not in fn and fn.endswith(".pptx")

    # 流式 sha 实现检查：分块读取而非一次性 read_bytes 入内存
    import inspect

    from backend.reports import service as svc

    src = inspect.getsource(svc._sha256_file)
    assert "read(" in src and ".read_bytes()" not in src
    assert STRATEGY_LIBRARY and len(STRATEGY_LIBRARY) == 5
