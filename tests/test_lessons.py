"""S3-T01～T03 / T05：Lessons 生命周期（证据必填 / validate / retire / prompt 只注 validated）。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.db import Database
from backend.memory.attribution import history_block as attribution_history_block
from backend.memory.decisions import DecisionStore
from backend.memory.lessons import STATUS_PENDING, STATUS_RETIRED, LessonError, LessonsStore
from backend.memory.reflections import history_block as reflections_history_block
from scripts.verify_capability_matrix import hermetic_settings


def _settled(db: Database, symbol: str, verdict: str, settled: float,
             settled_at: str, created_at: str | None = None) -> int:
    return db.execute(
        "INSERT INTO decisions(symbol, verdict, thesis_digest, snapshot_path, data_as_of,"
        " horizon_days, settled, settled_at, reflection, created_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?)",
        (symbol, verdict, "d", "", "2026-01-01", 5, settled, settled_at, "",
         created_at or settled_at))


def test_record_requires_valid_evidence(tmp_path):
    db = Database(tmp_path / "lessons.db")
    store = LessonsStore(db)
    with pytest.raises(LessonError):
        store.record("教训", [], "规则")
    pending_id = _settled(db, "600519", "bullish", 0.02, "2026-01-10 10:00:00")
    db.execute("INSERT INTO decisions(symbol, verdict, thesis_digest, snapshot_path,"
               " data_as_of, horizon_days, created_at) VALUES(?,?,?,?,?,?,?)",
               ("600519", "bullish", "d", "", "2026-01-01", 5, "2026-01-01 10:00:00"))
    with pytest.raises(LessonError, match="未结算"):
        store.record("教训", [2], "规则")
    with pytest.raises(LessonError):
        store.record("教训", [""], "规则")
    with pytest.raises(LessonError):
        store.record("", [pending_id], "规则")

    row = store.record("高估值追高易回撤", [pending_id, "rpt_abc"], "估值分位>80% 不追高",
                       symbol="600519", scenario="value")
    assert row["status"] == STATUS_PENDING
    assert row["evidence"] == [pending_id, "rpt_abc"]
    assert store.read("600519", "value") == []  # pending 不进 read
    assert store.get(row["id"])["rule_text"] == "估值分位>80% 不追高"


def test_validate_requires_independent_samples_and_consistency(tmp_path):
    db = Database(tmp_path / "lessons.db")
    store = LessonsStore(db)
    ids = [
        _settled(db, "600519", "bullish", 0.03, "2026-01-10 10:00:00"),
        _settled(db, "000001", "bullish", 0.02, "2026-02-10 10:00:00"),
    ]
    row = store.record("低估值买入有超额", ids, "PE<20 分批", symbol="600519",
                       scenario="value")
    result = store.validate(row["id"])
    assert result["status"] == STATUS_PENDING  # 仅 2 个样本 / 不足 3
    assert result["sample_count"] == 2

    ids.append(_settled(db, "600036", "bullish", -0.01, "2026-02-12 10:00:00"))
    row2 = store.record("低估值买入有超额 v2", ids, "PE<20 分批", symbol="600519",
                        scenario="value")
    validated = store.validate(row2["id"], threshold=0.6)
    assert validated["status"] == "validated"
    assert validated["sample_count"] == 3
    assert validated["distinct_symbols"] == 3
    assert validated["distinct_months"] == 2
    assert validated["consistency"] == pytest.approx(2 / 3, abs=1e-3)
    readable = store.read("600519", "value")
    assert [item["id"] for item in readable] == [row2["id"]]

    bad_ids = [
        _settled(db, "600519", "bullish", -0.03, "2026-03-01 10:00:00"),
        _settled(db, "000001", "bullish", -0.02, "2026-04-01 10:00:00"),
        _settled(db, "600036", "bullish", -0.01, "2026-04-02 10:00:00"),
    ]
    bad = store.record("无效教训", bad_ids, "规则", symbol="000001")
    rejected = store.validate(bad["id"])
    assert rejected["status"] == "rejected"
    assert store.read("000001") == []


def test_retire_is_permanent_and_cannot_resurrect(tmp_path):
    db = Database(tmp_path / "lessons.db")
    store = LessonsStore(db)
    ids = [
        _settled(db, "600519", "bearish", -0.02, "2026-01-10 10:00:00"),
        _settled(db, "000001", "bearish", -0.01, "2026-02-10 10:00:00"),
        _settled(db, "600036", "bearish", -0.03, "2026-02-11 10:00:00"),
    ]
    row = store.record("高估值应回避", ids, "PE>60 回避", symbol="600519")
    assert store.validate(row["id"])["status"] == "validated"
    assert store.read("600519")
    retired = store.retire(row["id"], reason="后续结算反驳")
    assert retired["status"] == STATUS_RETIRED
    assert retired["retired_reason"] == "后续结算反驳"
    # 退役后 validate 不可复活，read 不再返回
    assert store.validate(row["id"])["status"] == STATUS_RETIRED
    assert store.retire(row["id"], "再次调用")["status"] == STATUS_RETIRED
    assert store.read("600519") == []
    with pytest.raises(KeyError):
        store.retire(99999)


async def test_single_reflection_is_pending_not_injected_until_validated(tmp_path):
    db = Database(tmp_path / "lessons.db")
    decisions = DecisionStore(db, snapshot_dir=str(tmp_path / "snaps"))
    decision_id = decisions.save_decision(
        "600519", "bullish", "看好", {"datapack": "p"}, "2026-01-01", horizon_days=5)
    decisions.mark_settled(decision_id, 0.02, "下次先看量能")
    store = LessonsStore(db)
    pending = store.read("600519")
    assert pending == []
    # 单样本 reflection 不进 prompt
    assert attribution_history_block(decisions, "600519") == ""
    # 旧列表渲染也不注入单样本 reflection 教训
    block_text = reflections_history_block(decisions.history_for("600519"))
    assert "下次先看量能" not in block_text

    rows = db.query("SELECT * FROM lessons WHERE lesson='下次先看量能'")
    assert len(rows) == 1 and rows[0]["status"] == "pending"
    validated = store.validate(rows[0]["id"], min_samples=1, min_symbols=1,
                               min_months=1, threshold=0.5)
    assert validated["status"] == "validated"
    injected = attribution_history_block(decisions, "600519")
    assert "下次先看量能" in injected


def test_attribution_stats_exposes_null_rate_and_lessons_metrics(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    app = create_app(settings)
    with TestClient(app) as client:
        ctx = app.state.ctx
        d1 = ctx.decisions.save_decision("600519", "bullish", "d", {}, "2026-01-01")
        ctx.db.execute("UPDATE decisions SET settled=0.02, settled_at=? WHERE id=?",
                       ("2026-01-06 10:00:00", d1))
        lesson = LessonsStore(ctx.db).record("教训A", [d1], "规则A", symbol="600519")
        LessonsStore(ctx.db).validate(lesson["id"], min_samples=1, min_symbols=1,
                                      min_months=1, threshold=0.5)
        from backend.memory.attribution import AttributionStore

        AttributionStore(ctx.db).save(
            d1, symbol="600519", category="UNKNOWN", status="unattributed",
            evidence="", lesson="", actual_return=0.02)
        body = client.get("/api/memory/attribution_stats",
                          params={"symbol": "600519"}).json()
    assert body["total"] == 1
    assert body["null_count"] == 1
    assert body["null_rate"] == 1.0
    assert body["null_rate_curve"][0]["scenario"] == "ALL"
    assert body["lessons"]["validated"] == 1
    assert body["lessons"]["hit_rate"] == 1.0
    assert "lessons_consistency" in body["thresholds"]
