"""证据账本状态机与 confirmed 报告门禁（第二轮方案 §9.1 / §2.1#5,#6）。

覆盖：
- 状态枚举/来源枚举、合法与非法迁移表、confirmed_by 白名单与 confirmed_at 记录；
- SQLite CHECK 约束、参数化 SQL 防注入、存量 approved→confirmed 幂等迁移；
- 文本层正则优先于 LLM、LLM 严格 JSON 补充、OCR 默认关闭与 low_end/Android 强制关闭；
- 字段级修改重提（confirmed/rejected → pending）、rejected 不可直接收录；
- 手工组块无 confirmed（含自报 status='confirmed' 伪造）一律拒绝；confirmed 进报告且 G1–G5 全过，
  G2_EVIDENCE 数字/文本职责不变（extraction evidence 的 value_num 恒为 None）；
- 前端状态徽标、来源方法徽标与逐项操作契约。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.db import Database
from backend.extraction.extract import (
    ExtractionError,
    extract_text_layer_points,
    extract_with_chain,
    merge_text_layer_priority,
    ocr_is_allowed,
    run_ocr_fallback,
)
from backend.extraction.items import (
    SOURCE_METHODS,
    STATUSES,
    ExtractionItemStore,
    ExtractionStateError,
    can_transition,
    item_block_points,
    normalize_confirmed_by,
)
from backend.extraction.store import CandidateStore
from backend.extraction.validate import validate_point, validate_points
from backend.reports.models import ReportComposeRequest, ReportError
from backend.scenarios import apply_profile
from scripts.verify_capability_matrix import hermetic_settings

PAGES = [
    "贵州茅台 2025 年三季报要点\n营业收入同比增长9.2%，净利润同比增长8.1%。",
    "风险提示：渠道库存偏高，批价波动加大。",
]

LLM_PAYLOAD = {
    "title": "三季报",
    "lang": "zh",
    "points": [
        {"kind": "figure", "text": "模型改写的营收描述", "value": 9.2, "unit": "%",
         "quote": "营业收入同比增长9.2%", "page": 1},
        {"kind": "risk", "text": "渠道库存偏高", "quote": "渠道库存偏高", "page": 2},
    ],
}


class FakeGateway:
    def __init__(self, payload: dict):
        self.payload = payload
        self.calls = 0

    async def simple(self, messages, tier="economy", *, session_id="", role="aux",
                     temperature=0.3, max_tokens=None):
        self.calls += 1
        return json.dumps(self.payload, ensure_ascii=False)


def _seed_points(db: Database, doc_id: str = "doc_state") -> list[dict]:
    kept, _ = validate_points([
        {"kind": "figure", "text": "营收同比增长 9.2%", "value": 9.2, "unit": "%",
         "quote": "营业收入同比增长9.2%"},
        {"kind": "fact", "text": "净利润同比增长 8.1%", "value": 8.1, "unit": "%",
         "quote": "净利润同比增长8.1%"},
        {"kind": "risk", "text": "渠道库存偏高", "quote": "渠道库存偏高"},
    ], PAGES)
    return ExtractionItemStore(db).add_points(doc_id, kept)


# ---------- 枚举 / 纯状态迁移 / 白名单 ----------

def test_schema_enums_and_columns(tmp_db):
    cols = {r["name"] for r in tmp_db.query("PRAGMA table_info(extraction_items)")}
    required = {"id", "doc_id", "page", "quote", "value", "value_num", "status",
                "source_method", "confidence", "confirmed_by", "confirmed_at"}
    assert required <= cols
    assert set(STATUSES) == {"pending", "confirmed", "rejected"}
    assert set(SOURCE_METHODS) == {"llm_json", "text_layer", "ocr", "manual"}


def test_sqlite_check_constraints_reject_unknown_status_and_method(tmp_db):
    with pytest.raises(sqlite3.IntegrityError):
        tmp_db.execute(
            "INSERT INTO extraction_items(id, doc_id, page, quote, status, source_method)"
            " VALUES(?,?,?,?,?,?)", ("bad1", "d", 1, "q", "approved", "llm_json"))
    with pytest.raises(sqlite3.IntegrityError):
        tmp_db.execute(
            "INSERT INTO extraction_items(id, doc_id, page, quote, status, source_method)"
            " VALUES(?,?,?,?,?,?)", ("bad2", "d", 1, "q", "pending", "tesseract_cli"))


@pytest.mark.parametrize("src,dst,ok", [
    ("pending", "confirmed", True),
    ("pending", "rejected", True),
    ("confirmed", "pending", True),
    ("confirmed", "rejected", True),
    ("rejected", "pending", True),
    ("rejected", "confirmed", False),
    ("pending", "pending", False),
    ("confirmed", "confirmed", False),
    ("rejected", "rejected", False),
    ("approved", "confirmed", False),
    ("pending", "archived", False),
])
def test_transition_table_matrix(src, dst, ok):
    passed, reason = can_transition(src, dst)
    assert passed is ok
    if not ok:
        assert reason
        if src == "rejected" and dst == "confirmed":
            assert "rejected" in reason and "pending" in reason


def test_store_transitions_record_actor_and_timestamp(tmp_db):
    store = ExtractionItemStore(tmp_db)
    row = _seed_points(tmp_db)[0]
    confirmed = store.transition(row["id"], "confirmed", confirmed_by="teacher_li")
    assert confirmed["status"] == "confirmed"
    assert confirmed["confirmed_by"] == "teacher_li" and confirmed["confirmed_at"]
    assert confirmed["value_num"] == 9.2 and confirmed["value"] == 9.2

    rejected = store.transition(row["id"], "rejected", confirmed_by="teacher_li", reason="口径存疑")
    assert rejected["status"] == "rejected" and rejected["confirmed_by"] == ""
    assert rejected["confirmed_at"] == "" and "口径存疑" in rejected["review_note"]

    with pytest.raises(ExtractionStateError) as excinfo:
        store.transition(row["id"], "confirmed", confirmed_by="teacher_li")
    assert excinfo.value.code == "invalid_transition"
    assert excinfo.value.extra == {"from_status": "rejected", "to_status": "confirmed"}
    assert store.get(row["id"])["status"] == "rejected"  # 非法迁移不落库

    reopened = store.transition(row["id"], "pending", confirmed_by="teacher_li")
    assert reopened["status"] == "pending"
    assert store.transition("ei_missing", "confirmed") is None


@pytest.mark.parametrize("bad", ["", "  ", "a\nb", "user\r\nFORGE", "x" * 65, "user;DROP TABLE", "a/b"])
def test_confirmed_by_whitelist_rejects_log_forging(bad):
    with pytest.raises(ExtractionStateError) as excinfo:
        normalize_confirmed_by(bad)
    assert excinfo.value.code == "invalid_confirmed_by"


@pytest.mark.parametrize("good", ["user", "teacher_li", "李老师", "audit.bot-01", "审 核".replace(" ", "")])
def test_confirmed_by_accepts_normal_names(good):
    assert normalize_confirmed_by(good) == good


def test_sql_parameterization_with_quote_and_drop_table_strings(tmp_db):
    evil_doc = "doc_'); DROP TABLE extraction_items; --"
    pages = ["营业收入为123万元"]
    point, reason = validate_point(
        {"kind": "figure", "text": "营业收入为123万元", "value": 123, "unit": "万元",
         "quote": "营业收入为123万元"}, pages)
    assert point is not None, reason
    store = ExtractionItemStore(tmp_db)
    rows = store.add_points(evil_doc, [point], source_method="manual")
    assert len(rows) == 1 and rows[0]["doc_id"] == evil_doc
    assert store.list(evil_doc)[0]["quote"] == "营业收入为123万元"
    assert tmp_db.query_one("SELECT COUNT(*) AS c FROM extraction_items")["c"] >= 1


# ---------- 存量迁移幂等（approved → confirmed） ----------

def test_legacy_approved_backfill_is_idempotent_and_preserves_ledger(tmp_path):
    db_path = tmp_path / "legacy.db"
    db = Database(db_path)
    db.execute(
        "INSERT INTO candidate_points(id, doc_id, kind, text, value, unit, quote, page,"
        " char_start, char_end, status, created_at, updated_at) VALUES"
        " ('cp_old1', 'doc_leg', 'figure', '营收9.2%', 9.2, '%', '营业收入同比增长9.2%', 1,"
        "  0, 11, 'approved', '2026-01-01 10:00:00', '2026-01-02 10:00:00'),"
        " ('cp_old2', 'doc_leg', 'fact', '库存', NULL, '', '渠道库存偏高', 2,"
        "  0, 6, 'pending', '2026-01-01 10:00:00', '2026-01-02 10:00:00')")
    Database(db_path)  # 第二次打开触发幂等迁移
    store = ExtractionItemStore(Database(db_path))
    old1 = store.get("cp_old1")
    assert old1["status"] == "confirmed" and old1["confirmed_by"] == "legacy_approved"
    assert old1["confirmed_at"] == "2026-01-02 10:00:00"
    assert store.get("cp_old2")["status"] == "pending"

    # 用户在账本里再次修改后，重开库回填不得覆盖账本最新状态
    store.transition("cp_old1", "rejected", confirmed_by="auditor")
    Database(db_path)
    assert ExtractionItemStore(Database(db_path)).get("cp_old1")["status"] == "rejected"


# ---------- 降级链：文本层优先 / LLM 补充 / OCR 可选 ----------

def test_text_layer_regex_extracts_verbatim_primary_figures():
    points = extract_text_layer_points(PAGES)
    assert len(points) == 1  # 第 2 行无数字；每行主数值一条
    assert points[0]["quote"] == "营业收入同比增长9.2%"
    assert points[0]["value"] == 9.2 and points[0]["unit"] == "%"
    assert PAGES[0][points[0]["char_start"]:points[0]["char_end"]] == points[0]["quote"]


@pytest.mark.asyncio
async def test_text_layer_works_offline_without_llm_call():
    text_points = extract_text_layer_points(PAGES)
    res = await extract_with_chain(None, doc_name="三季报", pages=PAGES)
    assert res["points"] == text_points
    assert res["method_chain"] == ["text_layer"] and res["llm_count"] == 0
    assert all(p["source_method"] == "text_layer" for p in res["points"])


def test_merge_gives_text_layer_precedence_and_llm_supplement():
    text_points = extract_text_layer_points(PAGES)
    llm_valid, _ = validate_points(LLM_PAYLOAD["points"], PAGES)
    merged = merge_text_layer_priority(text_points, llm_valid)
    assert len(merged) == 2
    first = merged[0]
    assert first["quote"] == "营业收入同比增长9.2%"
    assert first["source_method"] == "text_layer" and first["confidence"] == 0.95
    assert first["text"] != "模型改写的营收描述"  # 文本层优先于 LLM 措辞
    assert merged[1]["quote"] == "渠道库存偏高" and merged[1]["source_method"] == "llm_json"


@pytest.mark.asyncio
async def test_chain_llm_supplements_when_text_layer_present():
    gw = FakeGateway(LLM_PAYLOAD)
    res = await extract_with_chain(gw, doc_name="三季报", pages=PAGES)
    assert gw.calls == 1
    assert len(res["points"]) == 2
    by_quote = {p["quote"]: p for p in res["points"]}
    assert by_quote["营业收入同比增长9.2%"]["source_method"] == "text_layer"
    assert by_quote["渠道库存偏高"]["source_method"] == "llm_json"
    assert "ocr" not in res["method_chain"] and res["ocr_used"] is False


@pytest.mark.asyncio
async def test_ocr_not_called_by_default_and_llm_json_fallback_when_text_missing():
    ocr_calls = []

    def spy_ocr(page_no, text):
        ocr_calls.append((page_no, text))
        return "扫描页营业收入同比增长5.5%"

    pages = ["本段没有数字但有一条事实说明。", "毛利率维持在较高水平。"]
    # gateway 非 None 时 LLM 提供严格 JSON 要点，默认 OCR 关闭
    llm_only = {"points": [{"kind": "fact", "text": "事实说明", "quote": "事实说明"}]}
    res = await extract_with_chain(FakeGateway(llm_only), doc_name="d", pages=pages,
                                   ocr_extractor=spy_ocr, ocr_enabled=False)
    assert ocr_calls == [] and res["ocr_used"] is False
    assert res["points"][0]["source_method"] == "llm_json"

    # gateway 为 None 且无文本层数值时，默认 OCR 仍不调用，报 llm_unavailable
    with pytest.raises(ExtractionError) as excinfo:
        await extract_with_chain(None, doc_name="d", pages=pages,
                                 ocr_extractor=spy_ocr, ocr_enabled=False)
    assert excinfo.value.code == "llm_unavailable" and ocr_calls == []


@pytest.mark.asyncio
async def test_ocr_injected_fallback_runs_when_explicitly_enabled():
    ocr_calls = []
    per_page = {1: "扫描第1页营业收入同比增长5.5%", 2: "扫描第2页净利润同比增长3.2%"}

    def spy_ocr(page_no, text):
        ocr_calls.append(page_no)
        return per_page[page_no]

    pages = ["", ""]  # 无文本层页
    res = await extract_with_chain(None, doc_name="scan", pages=pages,
                                   ocr_enabled=True, ocr_extractor=spy_ocr)
    assert ocr_calls == [1, 2] and res["ocr_used"] is True
    assert len(res["points"]) == 2
    assert all(p["source_method"] == "ocr" for p in res["points"])
    for point in res["points"]:
        assert point["quote"] in per_page[point["page"]]


@pytest.mark.parametrize("low_end,android", [(True, False), (False, True), (True, True)])
def test_ocr_disabled_on_low_end_and_android_even_if_enabled(low_end, android):
    assert ocr_is_allowed(enable_ocr=True, low_end=low_end, android=android) is False
    points = run_ocr_fallback(lambda p, t: "营业收入10%", [""]) if ocr_is_allowed(
        enable_ocr=True, low_end=low_end, android=android) else []
    assert points == []


@pytest.mark.asyncio
async def test_ocr_fallback_llm_failure_branch(tmp_db):
    def spy_ocr(page_no, text):
        return "营业收入同比增长7.7%"

    bad_gw = FakeGateway({"points": [{"kind": "fact", "text": "编造", "quote": "不在原文"}]})
    # OCR 未开启：LLM 全被丢弃 → extraction_empty（保持旧语义）
    with pytest.raises(ExtractionError) as excinfo:
        await extract_with_chain(bad_gw, doc_name="d", pages=["营业收入同比增长7.7%"],
                                 ocr_extractor=spy_ocr, ocr_enabled=False)
    assert excinfo.value.code == "extraction_empty"

    # OCR 开启且为桌面非 low_end：允许兜底
    res = await extract_with_chain(bad_gw, doc_name="d", pages=["无数字页"],
                                   ocr_enabled=True, ocr_extractor=spy_ocr, low_end=False)
    assert res["ocr_used"] is True and res["points"][0]["source_method"] == "ocr"


def test_ocr_is_allowed_reads_settings_and_low_end_profile(tmp_path, monkeypatch):
    s = hermetic_settings(str(tmp_path))
    assert ocr_is_allowed(settings=s, android=False) is False
    s.documents.ocr_enabled = True
    assert ocr_is_allowed(settings=s, android=False) is True
    assert ocr_is_allowed(settings=s, android=True) is False
    apply_profile(s, "low_end")
    assert s.documents.ocr_enabled is False
    assert ocr_is_allowed(settings=s, android=False) is False
    monkeypatch.setenv("FINAGENT_PLATFORM", "android")
    assert ocr_is_allowed(enable_ocr=True) is False


# ---------- 字段级修改重提与 rejected 规则 ----------

def test_field_edit_resets_confirmed_to_pending_and_relocates(tmp_db):
    store = ExtractionItemStore(tmp_db)
    row = store.transition(_seed_points(tmp_db)[0]["id"], "confirmed", confirmed_by="u1")
    assert row["status"] == "confirmed"
    edited = store.update_fields(
        row["id"], {"quote": "净利润同比增长8.1%", "value": 8.1},
        pages=PAGES, actor="u2")
    assert edited["status"] == "pending" and edited["source_method"] == "manual"
    assert edited["confirmed_by"] == "" and edited["confirmed_at"] == ""
    assert edited["value_num"] == 8.1 and edited["page"] == 1
    assert PAGES[0][edited["char_start"]:edited["char_end"]] == "净利润同比增长8.1%"

    with pytest.raises(ExtractionStateError) as excinfo:
        store.update_fields(row["id"], {"quote": "编造不存在引用"}, pages=PAGES)
    assert excinfo.value.code == "invalid_field_value"
    assert store.get(row["id"])["quote"] == "净利润同比增长8.1%"

    with pytest.raises(ExtractionStateError) as excinfo2:
        store.update_fields(row["id"], {"value": 12.5}, pages=PAGES)
    assert excinfo2.value.code == "invalid_field_value"


def test_field_edit_reopens_rejected_to_pending(tmp_db):
    store = ExtractionItemStore(tmp_db)
    row = _seed_points(tmp_db)[2]
    store.transition(row["id"], "rejected", confirmed_by="u1")
    edited = store.update_fields(row["id"], {"text": "库存偏高（复核重提）"}, pages=PAGES)
    assert edited["status"] == "pending" and edited["text"] == "库存偏高（复核重提）"


# ---------- API 状态操作与收录门禁 ----------

def _client_app(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    app = create_app(settings)
    return app, settings


def _import_doc(app, text: str = "\n\n".join(PAGES), name: str = "三季报.txt") -> str:
    return app.state.ctx.documents.import_text(text, name=name)["doc_id"]


def test_api_patch_confirm_reject_reopen_and_approve_rules(tmp_path):
    app, _ = _client_app(tmp_path)
    doc_id = _import_doc(app)
    with TestClient(app) as client:
        app.state.ctx.gateway = FakeGateway(LLM_PAYLOAD)
        points = client.post(f"/api/extraction/{doc_id}/extract").json()["points"]
        assert len(points) == 2
        assert all(p["status"] == "pending" for p in points)
        assert {p["source_method"] for p in points} == {"text_layer", "llm_json"}
        pid0, pid1 = points[0]["id"], points[1]["id"]

        # rejected 不可直接收录（409），且不产生任何部分收录
        rj = client.patch(f"/api/extraction/candidates/{pid1}",
                          json={"status": "rejected", "confirmed_by": "teacher"})
        assert rj.status_code == 200 and rj.json()["point"]["status"] == "rejected"
        bad = client.post(f"/api/extraction/{doc_id}/approve", json={"ids": [pid0, pid1]})
        assert bad.status_code == 409
        assert bad.json()["detail"]["code"] == "rejected_not_confirmable"
        assert client.get(f"/api/extraction/{doc_id}/candidates").json()["points"][0]["status"] == "pending"

        # rejected 不能 PATCH 一步直达 confirmed
        direct = client.patch(f"/api/extraction/candidates/{pid1}",
                              json={"status": "confirmed", "confirmed_by": "teacher"})
        assert direct.status_code == 409

        # 字段修改重提：rejected → pending，然后逐项确认或 /approve 显式确认
        reopen = client.patch(f"/api/extraction/candidates/{pid1}",
                              json={"action": "reopen", "confirmed_by": "teacher"})
        assert reopen.json()["point"]["status"] == "pending"
        ok = client.post(f"/api/extraction/{doc_id}/approve",
                         json={"ids": [pid0, pid1], "confirmed_by": "teacher"})
        assert ok.status_code == 200 and ok.json()["confirmed_count"] == 2
        bpoints = ok.json()["block"]["points"]
        assert all(p["status"] == "confirmed" and p["item_id"] for p in bpoints)
        assert ok.json()["block"]["points"][0]["quote"] == "营业收入同比增长9.2%"

        # 已 confirmed 再 PATCH 改 text → 回到 pending 且清空确认信息
        mod = client.patch(f"/api/extraction/candidates/{pid0}",
                           json={"text": "营收同比增长 9.2%（人工复核措辞）"})
        body = mod.json()["point"]
        assert body["status"] == "pending" and body["confirmed_by"] == ""

        # confirmed_by 日志伪造拦截
        forge = client.patch(f"/api/extraction/candidates/{pid0}",
                             json={"status": "confirmed", "confirmed_by": "u\nFORGED"})
        assert forge.status_code == 400
        assert forge.json()["detail"]["code"] == "invalid_confirmed_by"

        # 非法 status 筛选返回 400
        bad_filter = client.get(f"/api/extraction/{doc_id}/candidates", params={"status": "hacked"})
        assert bad_filter.status_code == 400


def test_api_ocr_spy_default_not_called_and_platform_guard(tmp_path, monkeypatch):
    app, settings = _client_app(tmp_path)
    doc_id = _import_doc(app, "纯文本说明段落\n渠道库存偏高，批价波动加大。", "scan.txt")
    calls = []

    def spy(page_no, text):
        calls.append(page_no)
        return "扫描件营业收入同比增长5.5%"

    with TestClient(app) as client:
        app.state.ctx.gateway = None
        app.state.ctx.extraction_ocr = spy
        settings.documents.ocr_enabled = False
        resp = client.post(f"/api/extraction/{doc_id}/extract")
        assert resp.status_code == 503 and calls == []

        # 显式开启 OCR 后走注入兜底
        settings.documents.ocr_enabled = True
        ok = client.post(f"/api/extraction/{doc_id}/extract")
        assert ok.status_code == 200 and len(calls) >= 1
        item = ok.json()["points"][0]
        assert item["source_method"] == "ocr" and item["status"] == "pending"

        # Android 平台即使配置开启也不调用 OCR
        calls.clear()
        monkeypatch.setenv("FINAGENT_PLATFORM", "android")
        app.state.ctx.documents.import_text("另一段无数字文本\n毛利率稳定。", name="scan2.txt")
        doc2 = app.state.ctx.documents.list()[0]["doc_id"]
        resp2 = client.post(f"/api/extraction/{doc2}/extract")
        assert resp2.status_code == 503 and calls == []


def test_candidate_store_legacy_pure_functions_still_compatible(tmp_db):
    store = CandidateStore(tmp_db)
    kept, _ = validate_points(LLM_PAYLOAD["points"], PAGES)
    rows = store.add("doc_legacy", kept)
    approved = store.approve("doc_legacy", [rows[0]["id"]])
    assert approved[0]["status"] == "approved"
    assert item_block_points([]) == []


# ---------- 报告 confirmed 门禁与 G1–G5 审计 ----------

def _manual_block(doc_id: str, doc_sha: str, point: dict) -> ReportComposeRequest:
    return ReportComposeRequest.model_validate({
        "title": "账本核验报告",
        "blocks": [{"type": "extraction", "title": "要点", "doc_id": doc_id,
                    "sha": doc_sha, "points": [point]}],
    })


def test_report_rejects_unconfirmed_pending_rejected_and_self_declared(tmp_path):
    app, _ = _client_app(tmp_path)
    doc_id = _import_doc(app)
    doc = app.state.ctx.documents.get(doc_id)
    store = ExtractionItemStore(app.state.ctx.db)
    row = _seed_points(app.state.ctx.db, doc_id)[0]
    point_base = {"kind": "figure", "text": "营收同比增长 9.2%", "value": 9.2,
                  "unit": "%", "quote": "营业收入同比增长9.2%", "page": 1}

    # 1) 账本中处于 pending：手工组块拒绝
    with pytest.raises(ReportError) as e1:
        app.state.ctx.reports.compose(_manual_block(doc_id, doc["sha256"], point_base))
    assert e1.value.code == "unconfirmed_extraction"

    # 2) 客户端自报 status='confirmed' 不能伪造确认状态
    fake_self = dict(point_base, status="confirmed", item_id=row["id"],
                     confirmed_by="hacker", source_method="manual")
    with pytest.raises(ReportError) as e2:
        app.state.ctx.reports.compose(_manual_block(doc_id, doc["sha256"], fake_self))
    assert e2.value.code == "unconfirmed_extraction"

    # 3) rejected 也不能进报告
    store.transition(row["id"], "rejected", confirmed_by="teacher")
    with pytest.raises(ReportError) as e3:
        app.state.ctx.reports.compose(_manual_block(doc_id, doc["sha256"], point_base))
    assert e3.value.code == "unconfirmed_extraction"

    # 4) 未入账本的原文 quote（绕过账本手工构造）同样拒绝
    outside = {"kind": "fact", "text": "渠道库存偏高", "quote": "渠道库存偏高", "page": 2}
    with pytest.raises(ReportError) as e4:
        app.state.ctx.reports.compose(_manual_block(doc_id, doc["sha256"], outside))
    assert e4.value.code == "unconfirmed_extraction"


def test_item_id_cannot_launder_another_quote(tmp_path):
    app, _ = _client_app(tmp_path)
    doc_id = _import_doc(app)
    doc = app.state.ctx.documents.get(doc_id)
    store = ExtractionItemStore(app.state.ctx.db)
    seeded = _seed_points(app.state.ctx.db, doc_id)
    store.transition(seeded[0]["id"], "confirmed", confirmed_by="teacher")

    # 用已确认的 item_id 携带另一条未确认的 quote → 拒绝
    launder = {"kind": "fact", "text": "净利润增长", "value": None, "unit": "",
               "quote": "净利润同比增长8.1%", "page": 1, "item_id": seeded[0]["id"]}
    with pytest.raises(ReportError) as excinfo:
        app.state.ctx.reports.compose(_manual_block(doc_id, doc["sha256"], launder))
    assert excinfo.value.code == "unconfirmed_extraction"


def test_confirmed_items_compose_passes_g1_to_g5_and_keeps_g2_semantics(tmp_path):
    app, _ = _client_app(tmp_path)
    doc_id = _import_doc(app)
    doc = app.state.ctx.documents.get(doc_id)
    store = ExtractionItemStore(app.state.ctx.db)
    seeded = _seed_points(app.state.ctx.db, doc_id)
    for item in seeded:
        store.transition(item["id"], "confirmed", confirmed_by="teacher_wang")

    confirmed_rows = [store.get(item["id"]) for item in seeded]
    # 方式 A：item_block_points（带 item_id）
    req_a = ReportComposeRequest.model_validate({
        "title": "confirmed 报告 A",
        "blocks": [{"type": "extraction", "title": "账本要点", "doc_id": doc_id,
                    "sha": doc["sha256"], "points": item_block_points(confirmed_rows)}],
    })
    spec_a = app.state.ctx.reports.compose(req_a)
    assert spec_a["status"] == "ready" and spec_a["audit"]["status"] == "passed"
    gate_map = {g["gate"]: g["status"] for g in spec_a["audit"]["gates"]}
    assert gate_map == {"G1_SOURCE": "pass", "G2_EVIDENCE": "pass", "G3_NUMBERS": "pass",
                        "G4_CHART": "pass", "G5_MANIFEST": "pass"}
    blk = spec_a["blocks"][0]
    assert blk["source"]["confirmation_gate"] == "confirmed_only"
    assert all(p["status"] == "confirmed" for p in blk["points"])

    # 方式 B：手工组块无 item_id，但同 quote/value 在账本中已 confirmed → 允许并回填 item_id
    req_b = _manual_block(doc_id, doc["sha256"], {
        "kind": "figure", "text": "营收同比增长 9.2%", "value": 9.2, "unit": "%",
        "quote": "营业收入同比增长9.2%", "page": 1})
    spec_b = app.state.ctx.reports.compose(req_b)
    assert spec_b["status"] == "ready"
    assert spec_b["blocks"][0]["points"][0]["item_id"] == seeded[0]["id"]

    # G2_EVIDENCE 语义不变：extraction 证据 kind=document 且 value_num 恒为 None，不进数字比对索引
    audit = app.state.ctx.audit.get(spec_b["report_id"])
    doc_evs = [e for e in audit["evidence"] if e["kind"] == "document"]
    assert doc_evs and all(e["value_num"] is None for e in doc_evs)

    # 已确认项修改字段后回到 pending：再次组块必须被拒
    store.update_fields(seeded[0]["id"], {"text": "改动后的口径"}, pages=PAGES)
    with pytest.raises(ReportError) as excinfo:
        app.state.ctx.reports.compose(req_a)
    assert excinfo.value.code == "unconfirmed_extraction"


def test_api_approve_block_flows_into_report(tmp_path):
    app, _ = _client_app(tmp_path)
    doc_id = _import_doc(app)
    with TestClient(app) as client:
        app.state.ctx.gateway = FakeGateway(LLM_PAYLOAD)
        client.post(f"/api/extraction/{doc_id}/extract")
        listed = client.get(f"/api/extraction/{doc_id}/candidates?status=pending").json()
        assert listed["count"] == 2
        ids = [p["id"] for p in listed["points"]]
        block = client.post(f"/api/extraction/{doc_id}/approve",
                            json={"ids": ids}).json()["block"]
        # 再重抽不会清掉已 confirmed 账本行
        client.post(f"/api/extraction/{doc_id}/extract")
        confirmed_after = client.get(
            f"/api/extraction/{doc_id}/candidates?status=confirmed").json()
        assert confirmed_after["count"] == 2

    spec = app.state.ctx.reports.compose(ReportComposeRequest.model_validate({
        "title": "API 确认链路报告", "blocks": [block]}))
    assert spec["status"] == "ready" and spec["audit"]["status"] == "passed"
    assert {f["format"] for f in spec["files"]} == {"html", "docx", "xlsx"}


# ---------- 前端徽标 / 来源方法 / 操作契约 ----------

ROOT = Path(__file__).resolve().parent.parent


def test_frontend_badge_and_source_method_contract():
    ts = (ROOT / "frontend/src/composables/useExtraction.ts").read_text(encoding="utf-8")
    view = (ROOT / "frontend/src/views/ExtractionView.vue").read_text(encoding="utf-8")
    sse = (ROOT / "frontend/src/sse.ts").read_text(encoding="utf-8")

    for status, label in (("pending", "待确认"), ("confirmed", "已确认"), ("rejected", "已驳回")):
        assert f"{status}: '{label}'" in ts
    for method in ("llm_json", "text_layer", "ocr", "manual"):
        assert method in ts and method in SOURCE_METHODS
    assert "SOURCE_METHOD_LABELS" in ts and "STATUS_LABELS" in ts
    assert "statusLabel" in ts and "sourceLabel" in ts

    for marker in ('class="status-badge"', ':data-status="p.status"',
                   'class="source-badge"', ':data-method="p.source_method"',
                   'data-action="confirm"', 'data-action="reject"', 'data-action="reopen"',
                   "statusLabel(p.status)", "sourceLabel(p.source_method)"):
        assert marker in view, marker
    assert "v-html" not in view  # 插值渲染，不引入 HTML 注入面

    for fn in ("confirmPoint", "rejectPoint", "reopenPoint"):
        assert f"{fn}" in ts and fn in view
    for api_name in ("confirmCandidate", "rejectCandidate", "reopenCandidate"):
        assert api_name in sse and api_name in ts
