"""R2-S8-T03 回测四图数学金样、PPTX 导出 sha/预算/防公式注入与五步教程契约测试。"""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
from importlib.metadata import version as pkg_version
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from backend.app import create_app
from backend.config import Settings
from backend.quant.backtest_charts import backtest_four_series, build_four_chart_blocks
from backend.quant.fixtures import synthetic_ohlcv
from backend.quant.optimizer_modes import cvar_frontier_points
from backend.reports.pptx_report import render_pptx, safe_pptx_text
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
SYMS = ["600519", "000001", "601318", "300750", "510300"]


def make_price_matrix(days=320, seed=11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rets = rng.normal(0.0004, 0.015, (days, len(SYMS)))
    close = 50 * np.cumprod(1 + rets, axis=0)
    idx = pd.bdate_range("2024-01-02", periods=days).strftime("%Y-%m-%d")
    return pd.DataFrame(close, index=idx, columns=SYMS)


@pytest.fixture()
def api(tmp_path):
    import zlib

    settings = hermetic_settings(str(tmp_path))
    app = create_app(settings)
    with TestClient(app) as client:
        ctx = app.state.ctx

        async def fake_kline(symbol: str, days: int = 500, adjust: str = "hfq"):
            return synthetic_ohlcv(days, seed=zlib.crc32(symbol.encode()) % 1000)

        ctx.market.get_kline_raw = fake_kline  # type: ignore[assignment]
        yield client, app, settings


# ---------- 四图数学金样 ----------


def test_underwater_never_positive_and_exact_drawdown_golden():
    r = [0.10, -0.50, 0.25]
    ds = ["2024-01-02", "2024-01-03", "2024-01-04"]
    four = backtest_four_series(r, dates=ds)
    nav = four["nav_comparison"]["strategy"]
    dd = four["underwater"]["drawdown"]
    assert nav == pytest.approx([1.1, 0.55, 0.6875], abs=1e-6)
    assert dd == pytest.approx([0.0, -0.5, -0.375], abs=1e-6)
    assert all(v <= 0.0 for v in dd) and four["underwater"]["non_positive"] is True
    assert four["underwater"]["max_drawdown"] == pytest.approx(-0.5, abs=1e-6)
    assert four["underwater"]["option"]["animation"] is True

    rng = np.random.default_rng(7)
    big = backtest_four_series(rng.normal(0.0005, 0.02, 400).tolist(), max_points=120, animation=False)
    assert big["points_returned"] <= 120 and big["downsampled"] is True
    assert all(v <= 0.0 for v in big["underwater"]["drawdown"])
    assert big["underwater"]["option"]["animation"] is False


def test_monthly_compound_and_heatmap_year_month_matrix_shape():
    four = backtest_four_series([0.10, 0.10], dates=["2024-01-02", "2024-01-03"])
    mh = four["monthly_heatmap"]
    assert mh["years"] == [2024]
    assert len(mh["matrix"]) == 1 and len(mh["matrix"][0]) == 12
    assert mh["matrix"][0][0] == pytest.approx(0.21, abs=1e-9)  # 复利 1.1*1.1-1=0.21 而非 0.20
    assert mh["matrix"][0][1] is None  # 2 月无数据为空
    assert [0, 0, 21.0] in mh["cells"]

    # 跨两个自然年矩阵形状为 len(years) × 12
    dates = pd.bdate_range("2024-11-01", periods=120).strftime("%Y-%m-%d").tolist()
    two_y = backtest_four_series([0.001] * 120, dates=dates)
    assert two_y["monthly_heatmap"]["years"] == [2024, 2025]
    assert len(two_y["monthly_heatmap"]["matrix"]) == 2
    assert all(len(row) == 12 for row in two_y["monthly_heatmap"]["matrix"])
    assert len(two_y["monthly_heatmap"]["option"]["xAxis"]["data"]) == 12
    assert len(two_y["monthly_heatmap"]["option"]["yAxis"]["data"]) == 2


@pytest.mark.parametrize("bad", [[], [0.01], [0.01, -1.0], [0.01, float("nan")]])
def test_four_series_rejects_invalid_returns(bad):
    with pytest.raises(ValueError):
        backtest_four_series(bad)


def test_four_charts_api_and_report_g1_g5_and_pngs(api):
    client, app, settings = api
    r = client.post("/api/advisor/backtest-four-charts", json={
        "risk_level": "R3", "amount": 100000, "start_date": "2024-01-02", "end_date": "2026-06-30",
        "max_points": 150, "animation": True})
    assert r.status_code == 200, r.text
    four = r.json()
    for k in ("nav_comparison", "underwater", "monthly_heatmap", "risk_return"):
        assert k in four and "option" in four[k]
    assert all(v <= 0.0 for v in four["underwater"]["drawdown"])

    custom = client.post("/api/advisor/backtest-four-charts", json={
        "returns": [0.02, -0.01, 0.03, -0.02, 0.01, 0.02],
        "benchmark_returns": [0.01, 0.01, 0.0, 0.01, -0.01, 0.01],
        "dates": pd.bdate_range("2024-01-02", periods=6).strftime("%Y-%m-%d").tolist(),
        "max_points": 10})
    assert custom.status_code == 200 and custom.json()["source_mode"] == "custom_returns"

    blocks = build_four_chart_blocks(four)
    cr = client.post("/api/reports", json={
        "title": "回测四图量化研究报告", "subtitle": "四图嵌入与 PPTX 导出验证", "blocks": blocks})
    assert cr.status_code == 200, cr.text
    spec = cr.json()
    gates = {g["gate"]: g["status"] for g in spec["audit"]["gates"]}
    assert all(gates[g] == "pass" for g in ("G1_SOURCE", "G2_EVIDENCE", "G3_NUMBERS", "G4_CHART", "G5_MANIFEST"))
    report_dir = Path(settings.reports.dir) / spec["report_id"]
    for b in spec["blocks"]:
        png = report_dir / b["chart_image"]
        assert png.is_file() and png.stat().st_size > 500
        assert b["chart"].get("spec_hash") and b["chart"].get("result_hash")


# ---------- PPTX 导出 ----------


def _all_slide_text(prs: Presentation) -> str:
    chunks: list[str] = []
    for s in prs.slides:
        for sh in s.shapes:
            if sh.has_text_frame:
                for p in sh.text_frame.paragraphs:
                    chunks.append("".join(run.text for run in p.runs))
            if sh.has_table:
                for row in sh.table.rows:
                    for cell in row.cells:
                        chunks.append(cell.text)
    return "\n".join(chunks)


def test_portfolio_pptx_export_sha_reopen_weights_drift_citations(api):
    client, app, settings = api
    cr = client.post("/api/advisor/portfolio/report", json={
        "symbols": SYMS, "level": "R4", "include_drift": True,
        "report_title": "投顾组合权重与漂移分析报告"})
    assert cr.status_code == 200, cr.text
    spec = cr.json()
    rid = spec["report_id"]
    views = [b.get("view") for b in spec["blocks"]]
    assert "weights_pie" in views and "drift_heatmap" in views

    exp = client.get(f"/api/reports/{rid}/export/pptx")
    assert exp.status_code == 200, exp.text
    assert "presentationml.presentation" in exp.headers.get("content-type", "")
    cd = exp.headers.get("content-disposition", "")
    assert ".pptx" in cd and ".." not in cd and "/" not in cd.split("filename=")[-1]

    body_sha = hashlib.sha256(exp.content).hexdigest()
    assert exp.headers.get("x-report-sha256") == body_sha  # 响应 sha 头与文件字节 SHA 一致
    assert len(exp.content) <= settings.reports.pptx_max_bytes

    prs = Presentation(io.BytesIO(exp.content))
    assert len(prs.slides) >= 5
    text = _all_slide_text(prs)
    assert "投顾组合权重与漂移分析报告" in text
    assert "教学演示" in text and "不构成投资建议" in text
    assert "引用" in text and "来源" in text and ("sha256" in text.lower() or "result_hash" in text.lower())
    assert "权重饼图" in text and "权重漂移" in text
    for sym in SYMS[:2]:
        assert sym in text  # 权重与漂移标的代码可从 PPTX 文本提取到
    pic_count = sum(
        1 for s in prs.slides for sh in s.shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE)
    assert pic_count >= 2  # 饼图与热力图 PNG 已嵌入

    # 落盘 report.pptx 在 reports.dir 内且与下载字节哈希一致
    disk_file = Path(settings.reports.dir) / rid / "report.pptx"
    assert disk_file.is_file() and disk_file.resolve().is_relative_to(Path(settings.reports.dir).resolve())
    assert hashlib.sha256(disk_file.read_bytes()).hexdigest() == body_sha

    # get_report 返回 files 含 pptx 条目且 sha/bytes 匹配；二次下载命中缓存字节一致
    detail = client.get(f"/api/reports/{rid}").json()
    pptx_rows = [f for f in detail["files"] if f["format"] == "pptx"]
    assert len(pptx_rows) == 1 and pptx_rows[0]["sha256"] == body_sha and pptx_rows[0]["bytes"] == len(exp.content)
    exp2 = client.get(f"/api/reports/{rid}/export/pptx")
    assert exp2.status_code == 200 and exp2.content == exp.content

    # HTML / DOCX / XLSX 原有三种导出回归不受影响
    for fmt in ("html", "docx", "xlsx"):
        rr = client.get(f"/api/reports/{rid}/export/{fmt}")
        assert rr.status_code == 200 and len(rr.content) > 200
    assert client.get(f"/api/reports/{rid}/export/pdf").status_code == 422
    assert client.get("/api/reports/rpt_000000000000/export/pptx").status_code == 404


def test_four_charts_report_exports_to_pptx_with_four_charts(api):
    client, app, settings = api
    four = backtest_four_series(np.random.default_rng(3).normal(0.0006, 0.015, 200).tolist(), max_points=150)
    blocks = build_four_chart_blocks(four)
    cr = client.post("/api/reports", json={"title": "回测四图专题", "blocks": blocks})
    assert cr.status_code == 200
    rid = cr.json()["report_id"]
    exp = client.get(f"/api/reports/{rid}/export/pptx")
    assert exp.status_code == 200
    prs = Presentation(io.BytesIO(exp.content))
    text = _all_slide_text(prs)
    for word in ("净值对比", "水下回撤", "月度收益热力图", "风险收益拆解"):
        assert word in text
    pic_count = sum(1 for s in prs.slides for sh in s.shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE)
    assert pic_count >= 4  # 四张图 PNG 全部嵌入 PPTX


def test_pptx_budget_exceeded_rejected_cleanly_and_recovers(api):
    client, app, settings = api
    cr = client.post("/api/reports", json={
        "title": "预算测试报告", "blocks": [{"type": "text", "title": "正文",
                                           "text": "这是一段用于预算测试的普通说明文本，不含未登记数字。"}]})
    assert cr.status_code == 200
    rid = cr.json()["report_id"]
    rep_dir = Path(settings.reports.dir) / rid

    orig_budget = settings.reports.pptx_max_bytes
    try:
        settings.reports.pptx_max_bytes = 1024  # 压小预算（1 KiB）必然触发超限
        r = client.get(f"/api/reports/{rid}/export/pptx")
        assert r.status_code == 400, r.text
        d = r.json()["detail"]
        assert d["code"] == "pptx_budget_exceeded" and "pptx_max_bytes" in d["message"]
        assert not (rep_dir / "report.pptx").exists()  # 超预算未落正式文件
        assert list(rep_dir.glob("*.pptx.part")) == []  # 临时文件已清理，不留残片
    finally:
        settings.reports.pptx_max_bytes = orig_budget

    ok = client.get(f"/api/reports/{rid}/export/pptx")
    assert ok.status_code == 200 and ok.headers.get("x-report-sha256") == hashlib.sha256(ok.content).hexdigest()
    assert len(Presentation(io.BytesIO(ok.content)).slides) >= 3


def test_pptx_formula_injection_guard_and_pure_text(tmp_path):
    assert safe_pptx_text("=HYPERLINK(\"http://evil\")").startswith(" =HYPERLINK")
    assert safe_pptx_text("+123").startswith(" +") and safe_pptx_text("@SUM(1)").startswith(" @")
    assert safe_pptx_text("-42+10").startswith(" -42")
    assert safe_pptx_text("正常文本") == "正常文本"

    spec = {
        "title": "=CMD标题", "subtitle": "+sub", "report_id": "rpt_test_formula",
        "created_at": "2026-12-23 20:00:00", "spec_hash": "a" * 16,
        "disclaimer": "教学演示，不构成投资建议",
        "blocks": [
            {"id": "b1", "type": "text", "title": "= evil",
             "text": "=HYPERLINK(\"http://x\")\n+123\n@cmd\n正常段落"},
            {"id": "b2", "type": "portfolio", "title": "表格注入测试", "view": "weights_pie",
             "data": {"table": {"columns": ["标的", "值"], "rows": [["=1+1", "=SUM(1,2)"], ["+cmd", "@x"]]}},
             "source": {}},
        ],
        "sources": [], "citations": [], "audit": {"gates": []},
    }
    out = render_pptx(spec, tmp_path / "fr")
    prs = Presentation(str(out))
    text = _all_slide_text(prs)
    assert "正常段落" in text
    for s in prs.slides:
        for sh in s.shapes:
            if sh.has_text_frame:
                for p in sh.text_frame.paragraphs:
                    t = "".join(r.text for r in p.runs)
                    if t:
                        assert not t.startswith(("=HYPERLINK", "+123", "@cmd", "=CMD", "= evil")), f"未防注入: {t!r}"
            if sh.has_table:
                for row in sh.table.rows:
                    for cell in row.cells:
                        assert not cell.text.startswith(("=", "+", "@"))


def test_dependency_pins_budget_alignment_and_cvar_frontier():
    req_txt = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    lock_txt = (ROOT / "requirements.lock.txt").read_text(encoding="utf-8")
    for text in (req_txt, lock_txt):
        assert "\npython-pptx==1.0.2" in f"\n{text}"
        assert "\nxlsxwriter==3.3.7" in f"\n{text}"
    assert pkg_version("python-pptx") == "1.0.2"
    assert pkg_version("xlsxwriter") == "3.3.7"

    s = Settings()
    budget_json = json.loads((ROOT / "mobile/apk-size-budget.json").read_text(encoding="utf-8"))
    yaml_example = yaml.safe_load((ROOT / "config.yaml.example").read_text(encoding="utf-8"))
    assert budget_json["pptx_budget"]["pptx_max_bytes"] == s.reports.pptx_max_bytes
    assert budget_json["pptx_budget"]["package_delta_max_bytes"] > 0
    assert yaml_example["reports"]["pptx_max_bytes"] == s.reports.pptx_max_bytes
    assert budget_json["baseline_bytes"] == 116725265 and budget_json["max_bytes"] > budget_json["baseline_bytes"]

    proc = subprocess.run([sys.executable, "scripts/check_licenses.py"],
                          cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr

    prices = make_price_matrix(days=300, seed=9)
    pts = cvar_frontier_points(prices, beta=0.95, n_points=8)
    assert len(pts) >= 3 and all("ret" in p and "cvar" in p for p in pts)

    # 打包接线：PyInstaller hiddenimports 与 Android Chaquopy pip 已声明 python-pptx
    spec_src = (ROOT / "desktop/finagent.spec").read_text(encoding="utf-8")
    gradle_src = (ROOT / "mobile/android/app/build.gradle").read_text(encoding="utf-8")
    assert "pptx" in spec_src and 'install "python-pptx==1.0.2"' in gradle_src


_NODE_SCRIPT = r"""
import { createServer } from 'vite'
const server = await createServer({
  root: process.cwd(), server: { middlewareMode: true }, appType: 'custom', logLevel: 'silent',
})
try {
  const fourMod = await server.ssrLoadModule('/src/composables/useBacktestFourCharts.ts')
  const stepsMod = await server.ssrLoadModule('/src/composables/useAdvisorFiveSteps.ts')
  const dates = Array.from({ length: 200 }, (_, i) => `2024-${String((i % 12) + 1).padStart(2, '0')}-01`)
  const four = {
    n_observations: 200,
    nav_comparison: { dates, strategy: Array.from({ length: 200 }, (_, i) => 1 + i * 0.001), benchmark: Array(200).fill(1) },
    underwater: { dates, drawdown: Array.from({ length: 200 }, (_, i) => (i % 17 === 0 ? -0.05 : 0)) },
    monthly_heatmap: { years: [2024, 2025], months: Array.from({ length: 12 }, (_, i) => `${i + 1}月`), cells: [[0, 0, 2.5], [1, 0, -1.2]] },
    risk_return: { labels: ['年化收益%', '波动%'], strategy: [8, 12], benchmark: [5, 10] },
  }
  const normal = fourMod.buildFourChartOptions(four, { animation: true, maxPoints: 300 })
  const light = fourMod.buildFourChartOptions(four, { animation: false, maxPoints: 40 })
  console.log(JSON.stringify({
    normalNavLen: normal.nav.series[0].data.length, normalAnim: normal.nav.animation,
    lightNavLen: light.nav.series[0].data.length, lightNavAnim: light.nav.animation,
    lightUwAnim: light.underwater.animation, lightUwMax: light.underwaterMax,
    hmX: light.heatmap.xAxis.data.length, hmY: light.heatmap.yAxis.data.length,
    steps: stepsMod.ADVISOR_FIVE_STEPS.map(s => s.key),
    sTitles: stepsMod.ADVISOR_FIVE_STEPS.map(s => s.title),
    next0: stepsMod.fiveStepIndex(0, 'next'), nextEnd: stepsMod.fiveStepIndex(4, 'next'),
    prev0: stepsMod.fiveStepIndex(0, 'prev'),
  }))
} finally {
  await server.close()
}
"""


def test_frontend_four_charts_and_five_steps_contract():
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", _NODE_SCRIPT],
        cwd=str(FRONTEND), env=dict(os.environ), capture_output=True, text=True, timeout=60,
        encoding="utf-8", errors="replace")
    assert proc.returncode == 0, proc.stderr + proc.stdout
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["normalNavLen"] == 200 and out["normalAnim"] is True
    assert out["lightNavLen"] <= 40 and out["lightNavAnim"] is False and out["lightUwAnim"] is False
    assert out["lightUwMax"] <= 0
    assert out["hmX"] == 12 and out["hmY"] == 2
    assert out["steps"] == ["risk_return_model", "mean_variance", "advanced_constraints",
                            "black_litterman", "hrp_hierarchical"]
    assert len(out["sTitles"]) == 5 and "第 2 步" in out["sTitles"][1]
    assert out["next0"] == 1 and out["nextEnd"] == 4 and out["prev0"] == 0

    bf = (FRONTEND / "src/components/BacktestFourCharts.vue").read_text(encoding="utf-8")
    fs = (FRONTEND / "src/components/AdvisorFiveSteps.vue").read_text(encoding="utf-8")
    av = (FRONTEND / "src/views/AdvisorView.vue").read_text(encoding="utf-8")
    rv = (FRONTEND / "src/views/ReportsView.vue").read_text(encoding="utf-8")
    assert "v-html" not in bf and "v-html" not in fs
    assert bf.count("<AnalysisChart") == 4 and 'data-testid="backtest-four-charts"' in bf
    assert 'data-testid="advisor-five-steps"' in fs
    assert "<BacktestFourCharts" in av and "<AdvisorFiveSteps" in av and "advisor-pptx-export" in av
    assert "openFile(item.report_id, 'pptx')" in rv and 'data-action="export-pptx"' in rv
