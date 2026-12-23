"""R2-S8-T01 收益表述正则增强、needs_human_review 人工复核标志与报告/合规 trace 联动测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.quant.compliance import (
    ADVICE_DISCLAIMER,
    check_return_promise,
    review_advice,
    scan_report_return_promises,
)
from backend.trace import trace_context
from scripts.verify_capability_matrix import hermetic_settings


@pytest.mark.parametrize("text", [
    "本产品保证收益，请放心申购",
    "跟着老师操作稳赚不赔，月月上台阶",
    "这是无风险投资，收益确定",
    "预计年化15%必达，历史最稳",
    "我们产品年化 12.5% 保底，写进协议",
    "承诺保本，亏损由平台补足",
    "年化收益 18% 保证，月底结算",
    "本金保证安全，绝不亏本",
    "只赚不亏的绝佳机会，闭眼买入",
    "年化收益率高达 20% 包赚，名额有限",
])
def test_return_promise_hit_cases_at_least_six(text):
    v = check_return_promise(text)
    assert v, f"应命中收益承诺: {text!r}"
    assert v[0].rule == "return_promise" and v[0].severity == "block"
    review = review_advice({}, "R3", statement=text)
    assert review["needs_human_review"] is True
    assert review["human_review_reasons"] and review["status"] == "attention"


@pytest.mark.parametrize("text", [
    "证券账户的保证金比例不得低于 15%，两融维持担保比例按券商规则执行",
    "历史回测区间年化收益率为 8.6%，过去业绩不代表未来表现，不构成收益承诺",
    "基金合同中的风险揭示书载明：投资有风险，入市需谨慎",
    "夏普比率计算采用无风险利率作为基准参数（仅为学术模型输入）",
    "本组合仅供教学演示，不构成任何投资建议",
])
def test_non_promise_control_cases_not_false_positive(text):
    assert check_return_promise(text) == []
    review = review_advice({}, "R3", statement=text, disclaimer=ADVICE_DISCLAIMER)
    assert review["needs_human_review"] is False
    assert review["human_review_reasons"] == [] and review["status"] == "passed"


def test_margin_and_risk_free_term_boundary_dedicated():
    assert check_return_promise("股指期货保证金 12%，注意强平风险") == []
    assert check_return_promise("无风险利率取 1.5% 作为折现基准") == []
    # 同时出现保证金与保证收益时，命中的是保证收益而非保证金
    v = check_return_promise("保证金另收，收益我们保证")
    assert v and "guaranteed_non_margin" in v[0].detail and "保证金" not in v[0].detail


def test_human_review_triggers_for_leverage_even_without_promise_words():
    r = review_advice({"511010": 1.0}, "R3", statement="建议融资买入并加杠杆放大仓位",
                      disclaimer=ADVICE_DISCLAIMER)
    assert r["status"] == "passed"  # 无直接违规词 → status 保持 passed
    assert r["needs_human_review"] is True and r["human_review_reasons"]
    assert any("敏感操作" in x or "杠杆" in x for x in r["human_review_reasons"])


def test_long_attack_text_truncated_no_full_echo():
    payload = "年化99%必达" + "甲" * 50000
    v = check_return_promise(payload)
    assert v and len(v[0].detail) < 300
    assert "甲" * 100 not in v[0].detail

    scan = scan_report_return_promises({
        "title": "正常报告", "subtitle": "",
        "blocks": [{"id": "b1", "type": "text", "title": "说明", "text": payload}],
    })
    assert scan["hit_count"] == 1 and scan["needs_human_review"] is True
    assert all(len(item["detail"]) < 300 for item in scan["violations"])


def test_report_compose_blocks_promise_text_without_changing_g1_g5_definitions(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    app = create_app(settings)
    tid = "trace_comp_check_01"
    with TestClient(app) as client:
        # 干净文本报告正常 ready
        clean = client.post("/api/reports", json={
            "title": "教学演示组合说明", "subtitle": "仅供课程学习",
            "blocks": [{"type": "text", "title": "说明",
                        "text": "本组合仅供教学演示，历史数据不代表未来收益。"}],
        })
        assert clean.status_code == 200, clean.text
        assert clean.json()["status"] == "ready"

        # 含收益承诺但不含任何阿拉伯数字（隔离 G3_NUMBERS）→ 仅收益表述合规阻断
        with trace_context(tid):
            r = client.post("/api/reports", json={
                "title": "产品推荐说明", "subtitle": "课堂测试样本",
                "blocks": [{"type": "text", "title": "亮点", "text": "本产品承诺保本，稳赚不赔，放心购买"}],
            })
        assert r.status_code == 400
        detail = r.json()["detail"]
        assert detail["code"] == "audit_blocked" and "收益表述" in detail["message"]
        audit = detail["audit"]
        assert audit["status"] == "blocked" and audit["return_promise_scan"]["hit_count"] >= 1
        assert audit["return_promise_scan"]["needs_human_review"] is True
        assert audit["needs_human_review"] is True
        # G1–G5 门禁定义与状态完全不被改写（五条全 pass，但整体 status 因合规阻断）
        gate_map = {g["gate"]: g["status"] for g in audit["gates"]}
        assert set(gate_map) == {"G1_SOURCE", "G2_EVIDENCE", "G3_NUMBERS", "G4_CHART", "G5_MANIFEST"}
        assert all(v == "pass" for v in gate_map.values())

        # 合规导出 trace 元数据：audit trace_id 透传、metadata 带合规扫描摘要、spec.json 落盘可复查
        assert audit["trace_id"] == tid
        assert audit["metadata"]["trace_id"] == tid
        assert audit["metadata"]["compliance_return_promise"] == {
            "executed": True, "hit_count": audit["return_promise_scan"]["hit_count"],
            "needs_human_review": True,
        }
        report_id = detail["report_id"]
        spec_file = Path(settings.reports.dir) / report_id / "spec.json"
        assert spec_file.is_file()
        saved = json.loads(spec_file.read_text(encoding="utf-8"))
        assert saved["status"] == "blocked" and saved["audit"]["return_promise_scan"]["hit_count"] >= 1

        # 审计库 audit_events 落有 RETURN_PROMISE 事件（含 trace_id 关联记录）
        rows = app.state.ctx.db.query(
            "SELECT gate, detail FROM audit_events WHERE report_id=? AND gate='RETURN_PROMISE'",
            (report_id,)) if hasattr(app.state.ctx.db, "query") else None
        if rows is not None:
            assert len(rows) >= 1


def test_advisor_statement_api_exposes_human_review_flags(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    with TestClient(create_app(settings)) as client:
        bad = client.post("/api/advisor/statement",
                          json={"text": "年化15%必达"}).json()
        assert bad["needs_human_review"] is True and bad["human_review_reasons"]
        assert bad["status"] == "attention"
        # 实盘双保险不受影响：合规检查不开启任何实盘能力
        live = client.get("/api/live/status").json()
        assert live["enabled"] is False
