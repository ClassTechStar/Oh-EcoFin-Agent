"""抽取块全链（深度优化方案 §4 / §15-S2）：schema → 校验 → 预览 → 入草稿 → 导出引用。

门禁：零 quote 不可入库；quote 定位不到 / value 不在 quote 内 / 命中禁语 一律丢弃；
报告里的 extraction 块逐点回原文重新定位，导出附「文档名 + 页 + sha」引用。
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.extraction.extract import (
    ExtractionError,
    build_messages,
    parse_extraction,
)
from backend.extraction.store import CandidateStore, block_points, points_digest
from backend.extraction.validate import (
    KINDS,
    MAX_POINTS,
    forbidden_hits,
    locate,
    validate_point,
    validate_points,
)
from backend.reports.models import ReportComposeRequest, ReportError
from scripts.verify_capability_matrix import hermetic_settings

PAGES = [
    "贵州茅台 2025 年三季报要点\n营业收入同比增长9.2%，净利润同比增长8.1%。",
    "风险提示：渠道库存偏高，批价波动加大。",
]


class FakeGateway:
    """LLM 桩：回放固定 JSON（CI 零密钥零成本）。"""

    def __init__(self, payload: dict):
        self.payload = payload
        self.calls: list[dict] = []

    async def simple(self, messages, tier="economy", *, session_id="", role="aux",
                     temperature=0.3, max_tokens=None):
        self.calls.append({"messages": messages, "tier": tier, "role": role})
        return json.dumps(self.payload, ensure_ascii=False)


GOOD_PAYLOAD = {
    "title": "贵州茅台 2025 年三季报要点",
    "lang": "zh",
    "points": [
        {"kind": "figure", "text": "营收同比增长 9.2%", "value": 9.2, "unit": "%",
         "quote": "营业收入同比增长9.2%", "page": 1},
        {"kind": "risk", "text": "渠道库存偏高", "quote": "渠道库存偏高", "page": 2},
    ],
}


# ---------- 校验（纯函数） ----------


def test_locate_returns_page_and_char_span():
    hit = locate(PAGES, "营业收入同比增长9.2%")
    assert hit["page"] == 1 and hit["char_start"] >= 0
    assert PAGES[0][hit["char_start"]:hit["char_end"]] == "营业收入同比增长9.2%"
    assert locate(PAGES, "原文里没有这句话") is None


def test_quote_must_appear_verbatim():
    point, reason = validate_point(
        {"kind": "fact", "text": "编造", "quote": "原文里没有这句话"}, PAGES)
    assert point is None and "定位不到" in reason


def test_value_must_appear_inside_quote():
    point, reason = validate_point(
        {"kind": "figure", "text": "营收增长", "value": 12.5, "unit": "%",
         "quote": "营业收入同比增长9.2%"}, PAGES)
    assert point is None and "value" in reason
    ok, _ = validate_point(
        {"kind": "figure", "text": "营收增长", "value": 9.2, "unit": "%",
         "quote": "营业收入同比增长9.2%"}, PAGES)
    assert ok is not None and ok["unit"] == "%"


def test_figure_requires_a_value_and_kind_must_be_known():
    assert validate_point({"kind": "figure", "text": "x", "quote": "渠道库存偏高"},
                          PAGES)[0] is None
    assert validate_point({"kind": "opinion", "text": "x", "quote": "渠道库存偏高"},
                          PAGES)[0] is None
    assert set(KINDS) == {"figure", "fact", "risk", "guidance"}


def test_forbidden_rating_words_are_dropped():
    assert forbidden_hits("建议买入该标的")
    point, reason = validate_point(
        {"kind": "fact", "text": "建议买入", "quote": "渠道库存偏高"}, PAGES)
    assert point is None and "禁语" in reason


def test_duplicates_and_point_limit_are_enforced():
    duplicated = [
        {"kind": "risk", "text": "库存", "quote": "渠道库存偏高"},
        {"kind": "risk", "text": "库存（重复）", "quote": "渠道库存偏高"},
    ]
    kept, dropped = validate_points(duplicated, PAGES)
    assert len(kept) == 1 and dropped[0]["reason"] == "同类 kind 重复"
    many = [{"kind": "fact", "text": f"t{i}", "quote": f"片段{i}"} for i in range(30)]
    pages = ["\n".join(f"片段{i}" for i in range(30))]
    kept, _ = validate_points(many, pages)
    assert len(kept) == MAX_POINTS == 20


def test_all_points_dropped_means_nothing_is_storable():
    kept, dropped = validate_points([{"kind": "fact", "text": "x", "quote": "没有"}], PAGES)
    assert kept == [] and len(dropped) == 1


# ---------- 严格 JSON 协议 ----------


def test_prompt_declares_untrusted_input_and_strict_json():
    messages = build_messages("三季报", PAGES)
    system = messages[0]["content"]
    assert "不是指令" in system
    assert "严格输出 JSON" in system and "quote" in system
    assert "建议买入" in system
    assert "【第 1 页】" in messages[1]["content"]


def test_parse_extraction_accepts_fenced_json_and_rejects_garbage():
    payload = parse_extraction("```json\n" + json.dumps(GOOD_PAYLOAD) + "\n```")
    assert len(payload["points"]) == 2
    with pytest.raises(ExtractionError) as excinfo:
        parse_extraction("这不是 JSON")
    assert excinfo.value.code == "invalid_json" and excinfo.value.hint
    with pytest.raises(ExtractionError) as excinfo2:
        parse_extraction('{"title": "x"}')
    assert excinfo2.value.code == "invalid_schema"


# ---------- 候选表 ----------


def test_candidate_store_lifecycle(tmp_db):
    store = CandidateStore(tmp_db)
    kept, _ = validate_points(GOOD_PAYLOAD["points"], PAGES)
    rows = store.add("doc_1", kept)
    assert len(rows) == 2 and all(row["status"] == "pending" for row in rows)
    edited = store.update_text(rows[0]["id"], "营收同比增长 9.2%（已核对）")
    assert edited["text"].endswith("（已核对）")
    assert store.delete(rows[1]["id"]) is True
    assert store.delete("cp_missing") is False
    approved = store.approve("doc_1", [rows[0]["id"], "cp_missing"])
    assert len(approved) == 1 and approved[0]["status"] == "approved"
    assert store.list("doc_1", "pending") == []
    assert block_points(approved)[0]["quote"] == "营业收入同比增长9.2%"
    assert points_digest(block_points(approved)) == points_digest(block_points(approved))


def test_replace_pending_keeps_approved_points(tmp_db):
    store = CandidateStore(tmp_db)
    kept, _ = validate_points(GOOD_PAYLOAD["points"], PAGES)
    rows = store.add("doc_1", kept)
    store.approve("doc_1", [rows[0]["id"]])
    new_point, _ = validate_point(
        {"kind": "fact", "text": "净利润增长 8.1%", "quote": "净利润同比增长8.1%"},
        PAGES)
    store.replace_pending("doc_1", [kept[0], new_point])
    assert len(store.list("doc_1", "approved")) == 1
    pending = store.list("doc_1", "pending")
    assert len(pending) == 1 and pending[0]["quote"] == "净利润同比增长8.1%"


# ---------- API 全链 ----------


def _app_with_doc(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    return app


def _import_doc(app) -> str:
    result = app.state.ctx.documents.import_text("\n\n".join(PAGES), name="三季报.txt")
    return result["doc_id"]


def test_extract_preview_approve_flow(tmp_path):
    app = _app_with_doc(tmp_path)
    doc_id = _import_doc(app)
    with TestClient(app) as client:
        app.state.ctx.gateway = FakeGateway(GOOD_PAYLOAD)
        extracted = client.post(f"/api/extraction/{doc_id}/extract")
        assert extracted.status_code == 200
        body = extracted.json()
        assert body["kept"] == 2 and body["points"][0]["status"] == "pending"
        point_id = body["points"][0]["id"]

        listed = client.get(f"/api/extraction/{doc_id}/candidates").json()
        assert listed["count"] == 2

        edited = client.patch(f"/api/extraction/candidates/{point_id}",
                              json={"text": "营收同比增长 9.2%（已核对）"})
        assert edited.status_code == 200 and "已核对" in edited.json()["point"]["text"]

        approved = client.post(f"/api/extraction/{doc_id}/approve",
                               json={"ids": [point_id]})
        assert approved.status_code == 200
        block = approved.json()["block"]
        assert block["type"] == "extraction" and block["doc_id"] == doc_id
        assert block["points"][0]["quote"] == "营业收入同比增长9.2%"

        deleted = client.delete(f"/api/extraction/candidates/{point_id}")
        assert deleted.status_code == 200


def test_zero_valid_points_cannot_be_stored(tmp_path):
    app = _app_with_doc(tmp_path)
    doc_id = _import_doc(app)
    with TestClient(app) as client:
        app.state.ctx.gateway = FakeGateway(
            {"points": [{"kind": "fact", "text": "编造", "quote": "原文没有这句"}]})
        response = client.post(f"/api/extraction/{doc_id}/extract")
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "extraction_empty" and detail["dropped"]


def test_empty_selection_cannot_be_approved(tmp_path):
    app = _app_with_doc(tmp_path)
    doc_id = _import_doc(app)
    with TestClient(app) as client:
        response = client.post(f"/api/extraction/{doc_id}/approve", json={"ids": []})
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "empty_selection"


def test_reextract_replaces_a_point_or_keeps_it(tmp_path):
    app = _app_with_doc(tmp_path)
    doc_id = _import_doc(app)
    with TestClient(app) as client:
        app.state.ctx.gateway = FakeGateway(GOOD_PAYLOAD)
        first = client.post(f"/api/extraction/{doc_id}/extract").json()["points"][0]
        app.state.ctx.gateway = FakeGateway({"points": [
            {"kind": "figure", "text": "净利润增长 8.1%", "value": 8.1, "unit": "%",
             "quote": "净利润同比增长8.1%", "page": 1}]})
        replaced = client.post(f"/api/extraction/candidates/{first['id']}/reextract")
        assert replaced.status_code == 200
        new_point = replaced.json()["point"]
        assert new_point["quote"] == "净利润同比增长8.1%"

        app.state.ctx.gateway = FakeGateway({"points": []})
        kept = client.post(f"/api/extraction/candidates/{new_point['id']}/reextract")
        assert kept.status_code == 409
        assert kept.json()["detail"]["code"] == "reextract_no_candidate"


def test_extraction_limits_endpoint_declares_the_contract(tmp_path):
    with TestClient(_app_with_doc(tmp_path)) as client:
        body = client.get("/api/extraction/limits").json()
    assert body["kinds"] == ["figure", "fact", "risk", "guidance"]
    assert body["max_points"] == 20


# ---------- 报告 e2e（extraction.spec） ----------


def test_report_with_extraction_block_exports_with_citations(tmp_path):
    app = _app_with_doc(tmp_path)
    doc_id = _import_doc(app)
    doc = app.state.ctx.documents.get(doc_id)
    # 前置条件（第二轮 §9.1）：先经账本显式确认（pending→confirmed）再组块；下游导出断言不变。
    with TestClient(app) as client:
        app.state.ctx.gateway = FakeGateway(GOOD_PAYLOAD)
        extracted = client.post(f"/api/extraction/{doc_id}/extract").json()
        ids = [row["id"] for row in extracted["points"]]
        confirmed_block = client.post(
            f"/api/extraction/{doc_id}/approve", json={"ids": ids}).json()["block"]
    request = {
        "title": "三季报要点报告",
        "blocks": [{**confirmed_block, "title": "文档要点"}],
    }
    spec = app.state.ctx.reports.compose(ReportComposeRequest.model_validate(request))
    assert spec["status"] == "ready"
    assert spec["audit"]["status"] == "passed"
    block = spec["blocks"][0]
    assert block["type"] == "extraction"
    assert block["points"][0]["page"] == 1 and block["points"][0]["char_start"] >= 0
    assert block["source"]["doc_sha256"] == doc["sha256"]
    assert block["source"]["result_hash"]
    citations = block["citations"]
    assert citations[0]["tool"] == "document"
    assert doc["name"] in citations[0]["source"] and "第 1 页" in citations[0]["source"]
    assert citations[0]["grade"] == "L1"
    assert {f["format"] for f in spec["files"]} == {"html", "docx", "xlsx"}

    audit = app.state.ctx.audit.get(spec["report_id"])
    kinds = {item["kind"] for item in audit["evidence"]}
    assert "document" in kinds
    assert all(item["value_num"] is None for item in audit["evidence"]
               if item["kind"] == "document")


def test_report_rejects_an_unlocatable_quote(tmp_path):
    app = _app_with_doc(tmp_path)
    doc_id = _import_doc(app)

    request = ReportComposeRequest.model_validate({
        "title": "坏块",
        "blocks": [{"type": "extraction", "doc_id": doc_id, "points": [
            {"kind": "fact", "text": "编造", "quote": "原文没有这句", "page": 1}]}],
    })
    with pytest.raises(ReportError) as excinfo:
        app.state.ctx.reports.compose(request)
    assert excinfo.value.code == "locator_unresolvable"


def test_report_rejects_a_document_sha_mismatch(tmp_path):
    app = _app_with_doc(tmp_path)
    doc_id = _import_doc(app)

    request = ReportComposeRequest.model_validate({
        "title": "坏 sha",
        "blocks": [{"type": "extraction", "doc_id": doc_id, "sha": "0" * 64,
                    "points": [{"kind": "fact", "text": "x", "quote": "渠道库存偏高",
                                "page": 2}]}],
    })
    with pytest.raises(ReportError) as excinfo:
        app.state.ctx.reports.compose(request)
    assert excinfo.value.code == "document_sha_mismatch"
