"""S4-T04/T07/T09/T15：前端草稿/冷启动/作业面板静态契约与基准脚本产物。"""

from __future__ import annotations

import json
from pathlib import Path

from scripts.bench_startup import measure

ROOT = Path(__file__).resolve().parent.parent


def test_frontend_report_draft_backend_and_cold_start_stage():
    data_view = (ROOT / "frontend" / "src" / "views" / "DataView.vue").read_text(encoding="utf-8")
    assert "api.reportDraft" in data_view and "api.saveReportDraft" in data_view
    assert "expected_revision" in data_view and "draftRevision" in data_view
    assert "草稿版本冲突" in data_view
    assert "400" in data_view  # 400ms 防抖
    sse = (ROOT / "frontend" / "src" / "sse.ts").read_text(encoding="utf-8")
    assert "reportDraft:" in sse and "saveReportDraft:" in sse
    shell = (ROOT / "frontend" / "src" / "layouts" / "AppShell.vue").read_text(encoding="utf-8")
    for text in ("启动本地服务…", "读取设置", "演示数据就绪", "分析模块就绪", "智能投研就绪"):
        assert text in shell
    assert "boot-screen" in shell and "bootStage" in shell
    panel = (ROOT / "frontend" / "src" / "components" / "ResearchJobPanel.vue").read_text(encoding="utf-8")
    assert "createResearchJob" in panel and "cancelResearchJob" in panel
    assert "researchJobEventsUrl" in panel
    settings = (ROOT / "frontend" / "src" / "views" / "SettingsView.vue").read_text(encoding="utf-8")
    assert "ResearchJobPanel" in settings and "研究作业" in settings


def test_bench_startup_outputs_cold_start_and_memory_with_honest_android_gap():
    payload = measure(1)
    assert payload["ok"] is True and payload["bench"] == "startup"
    assert payload["cold_start_ms"] > 0
    assert payload["rss_mb"] == "not_available" or payload["rss_mb"] > 0
    assert payload["memory"]["android_peak_target_mb"] == 300
    assert payload["targets"] == {"s2_seconds": 8, "s4_seconds": 30,
                                  "android_peak_rss_mb": 300}
    assert payload["honesty"]["android_emulator"] == "not_measured_without_emulator"
    workflow = (ROOT / ".github" / "workflows" / "bench.yml").read_text(encoding="utf-8")
    assert "bench_startup.py" in workflow and "cold_start_ms" in workflow
    local = ROOT / "docs" / "bench" / "startup_local.json"
    if local.exists():
        recorded = json.loads(local.read_text(encoding="utf-8"))
        assert recorded["bench"] == "startup"
    doc = (ROOT / "docs" / "bench" / "startup.md").read_text(encoding="utf-8")
    assert "未实测" in doc and "S2 ≤ 8" in doc and "300 MB" in doc
