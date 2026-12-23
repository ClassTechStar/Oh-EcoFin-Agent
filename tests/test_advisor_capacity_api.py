"""S1 投顾容量护栏 API、边填边算不落库与显式保存 e2e 测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent
W_ANSWERS = [
    {"qid": "q1", "choice": "5 年以上"},
    {"qid": "q2", "choice": "追求高收益，接受大幅波动（15%+）"},
    {"qid": "q3", "choice": "反而考虑逢低加仓"},
    {"qid": "q4", "choice": "3 年以上"},
    {"qid": "w5", "choice": "充分理解波动来源后按纪律调整或逆向布局"},
]


@pytest.fixture()
def api(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        yield client, app.state.ctx.db


def test_question_bank_exposes_new_and_legacy_shapes(api):
    client, _ = api
    r = client.get("/api/risk-questions")
    assert r.status_code == 200
    body = r.json()
    assert len(body["questions"]) == 5  # 旧契约保留
    assert len(body["willingness_questions"]) == 5
    assert all("应急" not in q["question"] for q in body["willingness_questions"])
    assert len(body["capacity_fields"]) == 4
    assert set(body["risk_templates"]) == {"R2", "R3", "R4", "R5"}


def test_legacy_request_keeps_legacy_fields_and_adds_capacity(api):
    client, _ = api
    legacy = [
        {"qid": "q1", "choice": "5 年以上"}, {"qid": "q2", "choice": "接近市场平均（6-10%）"},
        {"qid": "q3", "choice": "按计划继续持有"}, {"qid": "q4", "choice": "3 年以上"},
        {"qid": "q5", "choice": "6-12 个月"},
    ]
    r = client.post("/api/advisor/assess", json={"answers": legacy})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["score"] == 21 and data["level"] == "R4" and data["equity_cap"] == 0.45
    assert data["persisted"] is False
    assert data["willingness_score"] == 21.25 and data["willingness_band"] == "激进"
    assert data["capacity_band"] == "unknown"  # 旧请求无收入支出，不猜容量


def test_limited_capacity_caps_aggressive_willingness_and_records_reason(api):
    client, _ = api
    payload = {
        "willingness_answers": W_ANSWERS, "emergency_months": 1,
        "monthly_income": 10000, "monthly_expense": 9500, "planned_investment": 500,
    }
    r = client.post("/api/advisor/assess", json=payload)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["willingness_band"] == "激进"
    assert data["capacity_band"] == "Limited" and data["capacity_score"] == 15.0
    assert data["guardrail_applied"] is True and "Limited" in data["guardrail_reason"]
    assert data["adjustment"]["adjusted_willingness"] == "保守"
    assert data["recommended_level"] == "R2" and data["level"] == "R2"
    assert data["template"]["single_cap"] == 0.10 and data["persisted"] is False


def test_strong_capacity_does_not_cap_and_resilient_caps_aggressive(api):
    client, _ = api
    strong = client.post("/api/advisor/assess", json={
        "willingness_answers": W_ANSWERS, "emergency_months": 12,
        "monthly_income": 20000, "monthly_expense": 8000, "planned_investment": 5000,
    }).json()
    assert strong["capacity_band"] == "Strong" and strong["guardrail_applied"] is False
    assert strong["recommended_level"] == "R5"

    resilient = client.post("/api/advisor/assess", json={
        "willingness_answers": W_ANSWERS, "emergency_months": 5,
        "monthly_income": 10000, "monthly_expense": 9000, "planned_investment": 500,
    }).json()
    assert resilient["capacity_band"] == "Resilient" and resilient["capacity_score"] == 48.5
    assert resilient["guardrail_applied"] is True
    assert resilient["adjustment"]["adjusted_willingness"] == "平衡"
    assert resilient["recommended_level"] == "R3"


def test_preview_does_not_write_db_only_explicit_save_persists(api):
    client, db = api
    before = db.query_one("SELECT COUNT(*) AS n FROM advisor_profiles")["n"]
    base = {
        "willingness_answers": W_ANSWERS, "emergency_months": 4,
        "monthly_income": 15000, "monthly_expense": 9000, "planned_investment": 2000,
        "persist": False,
    }
    for _ in range(5):  # 模拟连续 input 边填边算
        r = client.post("/api/advisor/assess", json=base)
        assert r.status_code == 200 and r.json()["persisted"] is False
    assert db.query_one("SELECT COUNT(*) AS n FROM advisor_profiles")["n"] == before == 0
    assert client.get("/api/advisor/profile").json()["saved"] is False

    saved = client.post("/api/advisor/assess", json={**base, "persist": True})
    assert saved.status_code == 200 and saved.json()["persisted"] is True
    rec = client.get("/api/advisor/profile").json()
    assert rec["saved"] is True
    assert rec["record"]["assessment"]["capacity_inputs"]["monthly_income"] == 15000
    assert rec["record"]["assessment"]["persisted"] is True

    # 保存后继续预览其他输入不覆盖已保存档案
    client.post("/api/advisor/assess", json={**base, "monthly_income": 99000, "persist": False})
    again = client.get("/api/advisor/profile").json()
    assert again["record"]["assessment"]["capacity_inputs"]["monthly_income"] == 15000


@pytest.mark.parametrize(("patch", "expected_status"), [
    ({"monthly_income": 0}, 400),                     # 零收入拒绝
    ({"monthly_income": -10}, 422),                   # Pydantic ge=0 拒绝负数
    ({"monthly_income": float("nan")}, 422),          # 非有限输入拒绝（或 JSON 序列化拦截）
    ({"emergency_months": -1}, 422),
])
def test_invalid_financial_inputs_rejected(api, patch, expected_status):
    client, _ = api
    if patch.get("monthly_income") != patch.get("monthly_income"):
        # httpx json= 不允许 NaN，用原始字节验证服务端非标准 JSON 拒绝/解析拒绝
        body = json.dumps({"willingness_answers": W_ANSWERS, "emergency_months": 6,
                           "monthly_expense": 1000, "planned_investment": 500}).replace(
            '"planned_investment": 500', '"planned_investment": 500, "monthly_income": NaN')
        r = client.post("/api/advisor/assess", content=body,
                        headers={"Content-Type": "application/json"})
        assert r.status_code in (400, 422)
        return
    r = client.post("/api/advisor/assess", json={**{
        "willingness_answers": W_ANSWERS, "emergency_months": 6,
        "monthly_expense": 1000, "planned_investment": 500,
    }, **patch})
    assert r.status_code == expected_status, r.text


def test_invalid_willingness_sets_rejected(api):
    client, _ = api
    assert client.post("/api/advisor/assess", json={"willingness_answers": W_ANSWERS[:3]}).status_code == 422
    bad = W_ANSWERS[:4] + [{"qid": "q5", "choice": "6-12 个月"}]
    r = client.post("/api/advisor/assess", json={"willingness_answers": bad})
    assert r.status_code == 400 and "意愿题" in r.json()["detail"]
    assert client.post("/api/advisor/assess", json={}).status_code == 400


def test_frontend_source_has_input_recalc_and_guardrail_fields():
    text = (ROOT / "frontend/src/views/AdvisorView.vue").read_text(encoding="utf-8")
    assert "@input" in text and "onCapacityInput" in text
    assert "guardrail_applied" in text and "guardrail_reason" in text
    for label in ("你的档位", "容量档", "护栏改写", "改写理由"):
        assert label in text
    assert "persist: false" in text and "persist: true" in text
