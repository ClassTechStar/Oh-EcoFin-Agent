"""R2-S6-T04 场景化降载、IC 曲线图报告 G1–G5 审计与前端红黄绿健康契约测试。"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path

import pytest

from backend.analysis.service import AnalysisService
from backend.config import Settings
from backend.datasets.service import DatasetService
from backend.extraction.extract import extract_with_chain, ocr_is_allowed
from backend.quant.data_health import check_data_health, synthetic_bad_data
from backend.quant.fixtures import synthetic_ic_decay_panel, synthetic_ohlcv
from backend.quant.research_metrics import (
    downsample_ic_points,
    ic_decay,
    ic_decay_chart_spec,
    three_tier_risk_table,
)
from backend.quant.workflow import resolve_effective_max_folds, run_qrun
from backend.query.engine import QueryAuditStore, QueryEngine
from backend.reports.models import ReportComposeRequest
from backend.reports.portfolio_blocks import build_ic_research_blocks
from backend.reports.service import ReportService
from backend.scenarios import apply_profile

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"


def _isolated_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("FINAGENT_DB_PATH", str(tmp_path / "s6.db"))
    settings = Settings(db_path=str(tmp_path / "s6.db"))
    settings.datasets.dir = str(tmp_path / "datasets")
    settings.datasets.workspace_dir = str(tmp_path / "workspaces")
    settings.reports.dir = str(tmp_path / "reports")
    return settings


def test_low_end_profile_applies_real_settings_and_forces_ocr_off(tmp_path, monkeypatch):
    settings = _isolated_settings(tmp_path, monkeypatch)
    assert settings.quant.max_folds == 4 and settings.quant.chart_animation is True

    apply_profile(settings, "low_end")
    assert settings.quant.max_folds == 2
    assert settings.quant.autoload is False
    assert settings.quant.chart_animation is False
    assert settings.quant.chart_max_points == 120
    assert settings.documents.low_end is True
    assert settings.documents.ocr_enabled is False
    assert settings.execution.live_enabled is False

    # 即便调用方显式传 enable_ocr=True 或 ocr_extractor 注入，low_end 下也绝不调用 OCR
    assert ocr_is_allowed(enable_ocr=True, settings=settings) is False
    called = []

    def _fake_ocr(page_no, current_text):
        called.append(page_no)
        return "营业收入 999 亿元"

    # 文本层有明确数值（纯离线无需 LLM），传入 enable_ocr=True 与 OCR 回调也不触发 OCR
    res = asyncio.run(extract_with_chain(
        None, doc_name="演示年报.pdf", pages=["营业收入 12.5 亿元\n"],
        settings=settings, ocr_enabled=True, ocr_extractor=_fake_ocr))
    assert res["points"] and called == [] and "ocr" not in res.get("methods_used", [])

    # 文本层无数值且无 LLM：low_end 直接报 llm_unavailable 而不是走 OCR 兜底
    with pytest.raises(Exception) as exc_info:
        asyncio.run(extract_with_chain(
            None, doc_name="扫描件.pdf", pages=["扫描件无文本数值"],
            settings=settings, ocr_enabled=True, ocr_extractor=_fake_ocr))
    assert getattr(exc_info.value, "code", "") == "llm_unavailable"
    assert called == []


def test_low_end_qrun_executes_exactly_two_folds_not_metadata_only(tmp_path, monkeypatch):
    settings = _isolated_settings(tmp_path, monkeypatch)
    apply_profile(settings, "low_end")
    out_dir = tmp_path / "qrun_low_end"
    res = run_qrun(ROOT / "workflow.yaml", out_dir, settings=settings)

    assert res["ok"] is True and res["folds_executed"] == 2 and res["max_folds_limit"] == 2
    train_report = json.loads((out_dir / "train" / "report.json").read_text(encoding="utf-8"))
    assert train_report["folds_executed"] == 2
    assert len(train_report["grid_results"]) >= 2
    for row in train_report["grid_results"]:
        assert row["folds_executed"] == 2 and len(row["fold_sharpes"]) == 2

    # 显式传更大 max_folds 也不能突破 low_end 的 settings.quant.max_folds=2 上限
    assert resolve_effective_max_folds(settings=settings, explicit_max_folds=9) == 2
    res_explicit = run_qrun(ROOT / "workflow.yaml", tmp_path / "qrun_explicit",
                            force=True, max_folds=9, settings=settings)
    assert res_explicit["folds_executed"] == 2


def test_research_profile_enables_research_flags_without_enabling_live(tmp_path, monkeypatch):
    settings = _isolated_settings(tmp_path, monkeypatch)
    apply_profile(settings, "research")
    assert settings.quant.cpcv_enabled is True
    assert settings.quant.dsr_metadata is True
    assert settings.quant.ic_decay_enabled is True
    assert settings.quant.turnover_metadata is True
    assert settings.execution.live_enabled is False
    assert settings.app.demo_mode is False


def test_ic_decay_chart_spec_downsamples_and_light_mode():
    points = [{"horizon": h, "ic": round(0.5 / (h ** 0.5), 6)} for h in range(1, 501)]
    ic_in = {"ic_curve": points, "half_life": 4.0, "n_trials": 3}
    spec_light = ic_decay_chart_spec(ic_in, animation=False, max_points=120)
    assert spec_light["count"] <= 120 and spec_light["count"] == 120
    assert spec_light["option"]["animation"] is False
    assert spec_light["option"]["series"][0]["smooth"] is False
    assert spec_light["light_mode"] is True
    assert spec_light["points"][0]["horizon"] == 1 and spec_light["points"][-1]["horizon"] == 500
    assert len(spec_light["option"]["xAxis"]["data"]) == spec_light["count"]
    assert len(spec_light["option"]["series"][0]["data"]) == spec_light["count"]
    assert len(spec_light["table_rows"]) == spec_light["count"]

    spec_normal = ic_decay_chart_spec(ic_in, animation=True, max_points=600)
    assert spec_normal["count"] == 500 and spec_normal["option"]["animation"] is True
    raw = json.dumps(spec_light, ensure_ascii=False)
    assert "<script" not in raw.lower() and "<img" not in raw.lower()
    assert downsample_ic_points(points, 1) == [points[0], points[-1]]  # 折线保底首尾 2 点


def test_ic_blocks_compose_report_passes_g1_to_g5_and_pngs(tmp_path, monkeypatch, tmp_db):
    settings = _isolated_settings(tmp_path, monkeypatch)
    apply_profile(settings, "low_end")
    sig, price, _meta = synthetic_ic_decay_panel(days=420, n_symbols=60, seed=7)
    ic_res = ic_decay(sig, price)
    assert ic_res["ok"] is True and len(ic_res["ic_curve"]) == 10

    # 扩展为 300 个前瞻点的长曲线，验证报告内嵌图表同样遵守 low_end 120 点上限
    long_curve = {"ic_curve": [{"horizon": h, "ic": round(0.4 / (h ** 0.5), 6)}
                               for h in range(1, 301)], "half_life": 4.0}
    risk_table = three_tier_risk_table(
        weights={"600519": 0.42, "510300": 0.58},
        w_prev={"600519": 0.2, "510300": 0.8},
        equity_curve=[1.0, 1.05, 0.95, 0.9, 1.02], max_single_weight=0.30,
        max_turnover=0.30, drawdown_limit=0.05)
    assert risk_table["simulation_only"] is True and risk_table["live_order_sent"] is False

    blocks = build_ic_research_blocks(
        long_curve, risk_table, animation=settings.quant.chart_animation,
        max_points=settings.quant.chart_max_points)
    # 同时把真实 10 期 IC 曲线一并放入，确保实际衰减曲线也进报告
    blocks.extend(build_ic_research_blocks(
        ic_res, None, animation=settings.quant.chart_animation,
        max_points=settings.quant.chart_max_points))
    req = ReportComposeRequest.model_validate({
        "title": "IC 衰减与三级风控量化研究报告",
        "subtitle": "第二轮 S6-T04 教学演示",
        "blocks": blocks,
    })
    datasets = DatasetService(tmp_db, settings)
    analysis = AnalysisService(datasets, settings)
    query = QueryEngine(datasets, QueryAuditStore(tmp_db),
                        settings.datasets.workspace_dir, max_rows=100, timeout_seconds=10)
    service = ReportService(tmp_db, settings, analysis, query)
    spec = service.compose(req)

    assert spec["status"] == "ready" and spec["audit"]["status"] == "passed"
    gates = {g["gate"]: g["status"] for g in spec["audit"]["gates"]}
    for name in ("G1_SOURCE", "G2_EVIDENCE", "G3_NUMBERS", "G4_CHART", "G5_MANIFEST"):
        assert gates.get(name) == "pass", f"{name} 未通过: {spec['audit']}"

    ic_blocks = [b for b in spec["blocks"] if b.get("view") == "ic_decay"]
    assert len(ic_blocks) == 2
    assert ic_blocks[0]["data"]["table"]["rows"] and len(ic_blocks[0]["data"]["table"]["rows"]) <= 120
    assert ic_blocks[0]["data"]["light_mode"] is True
    assert ic_blocks[0]["chart"]["option"]["animation"] is False
    assert len(ic_blocks[1]["data"]["table"]["rows"]) == 10
    report_dir = Path(settings.reports.dir) / spec["report_id"]
    for b in spec["blocks"]:
        png = report_dir / b["chart_image"]
        assert png.is_file() and png.stat().st_size > 500
    for f in spec["files"]:
        p = report_dir / f["filename"]
        assert p.is_file() and p.stat().st_size == f["bytes"]


def test_data_health_clean_green_and_bad_red():
    clean = check_data_health({"600519": synthetic_ohlcv(days=250, seed=7)})
    bad = check_data_health(synthetic_bad_data())
    assert clean["status"] == "green" and clean["label"] == "绿" and clean["ok"] is True
    assert bad["status"] == "red" and bad["label"] == "红" and bad["ok"] is False
    assert bad["summary"]["red"] >= 1 and len(bad["issues"]) >= 3


_NODE_SCRIPT = r"""
import { createServer } from 'vite'
const server = await createServer({
  root: process.cwd(),
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'silent',
})
try {
  const mod = await server.ssrLoadModule('/src/composables/useQuantResearch.ts')
  const icIn = JSON.parse(process.env.IC_JSON || '{}')
  const badIn = JSON.parse(process.env.BAD_JSON || '{}')
  const cleanIn = JSON.parse(process.env.CLEAN_JSON || '{}')
  const light = mod.buildIcChartModel(icIn, { animation: false, maxPoints: 120 })
  const normal = mod.buildIcChartModel(icIn, { animation: true, maxPoints: 600 })
  const coords = mod.pointCoordinates(light.points, 640, 220, 28)
  const badHealth = mod.summarizeHealthReport(badIn)
  const cleanHealth = mod.summarizeHealthReport(cleanIn)
  const unknownHealth = mod.summarizeHealthReport({ status: 'weird_unknown_state' })
  console.log(JSON.stringify({ light, normal, coords, badHealth, cleanHealth, unknownHealth }))
} finally {
  await server.close()
}
"""


def test_frontend_quant_research_pure_functions_in_node_ssr():
    points = [{"horizon": h, "ic": round(0.48 / (h ** 0.5), 6)} for h in range(1, 501)]
    ic_payload = {"ic_curve": points, "half_life": 4.0}
    bad = check_data_health(synthetic_bad_data())
    clean = check_data_health({"600519": synthetic_ohlcv(days=250, seed=7)})
    env = dict(
        os.environ,
        IC_JSON=json.dumps(ic_payload),
        BAD_JSON=json.dumps(bad, ensure_ascii=False),
        CLEAN_JSON=json.dumps(clean, ensure_ascii=False),
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", _NODE_SCRIPT],
        cwd=str(FRONTEND), env=env, capture_output=True, text=True, timeout=60,
        encoding="utf-8", errors="replace")
    assert proc.returncode == 0, proc.stderr + proc.stdout
    out = json.loads(proc.stdout.strip().splitlines()[-1])

    assert out["light"]["count"] <= 120 and out["light"]["inputCount"] == 500
    assert out["light"]["option"]["animation"] is False and out["light"]["lightMode"] is True
    assert out["normal"]["count"] == 500 and out["normal"]["option"]["animation"] is True
    assert len(out["coords"]) == out["light"]["count"]
    for c in out["coords"]:
        assert 28 <= c["x"] <= 612 and 28 <= c["y"] <= 192

    # 红灯绝不被前端静默吞掉：状态红、isRed、明细条数与原报告一致且横幅明示红灯
    bh = out["badHealth"]
    assert bh["status"] == "red" and bh["isRed"] is True and bh["label"] == "红"
    assert len(bh["issues"]) == len(bad["issues"]) and len(bh["issues"]) > 0
    assert "红" in bh["bannerText"] and "红灯" in bh["bannerText"]
    assert out["cleanHealth"]["status"] == "green" and out["cleanHealth"]["isRed"] is False
    assert out["unknownHealth"]["status"] == "yellow"


def test_quant_research_component_mount_and_no_v_html_contract():
    panel = (FRONTEND / "src/components/QuantResearchPanel.vue").read_text(encoding="utf-8")
    view = (FRONTEND / "src/views/DataView.vue").read_text(encoding="utf-8")
    assert "v-html" not in panel
    assert 'data-testid="quant-research-panel"' in panel
    assert ":data-status=\"healthView.status\"" in panel
    assert 'class="health-issues"' in panel and 'data-action="light-mode"' in panel
    assert 'data-action="demo-health-red"' in panel
    assert "QuantResearchPanel" in view and "<QuantResearchPanel />" in view
