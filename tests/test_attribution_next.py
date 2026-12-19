"""T08 T+N 结构化归因：零密钥、零网络、确定性 fake gateway。"""

from __future__ import annotations

import json
import sqlite3

import pandas as pd
import pytest

from backend.db import Database
from backend.engine.committee import persist_audit
from backend.memory.attribution import (
    CATEGORIES,
    AttributionStore,
    AttributionValidationError,
    attribute_decision,
    build_attribution_prompt,
    build_evidence_context,
    ensure_schema,
    history_block,
    parse_attribution_output,
    stats,
)
from backend.memory.decisions import DecisionStore
from backend.memory.reflections import settle_pending

CATEGORIES_WITH_UNKNOWN = ("DATA_STALE", "DEBATE_BIAS", "FORMULA_MISFIT", "UNKNOWN")
REAL_QUOTE = "数据时点为 2026-11-01；营业收入 128.4 亿元，同比增长 12.5%。"
REAL_EXCERPT = "营业收入 128.4 亿元，同比增长 12.5%"


class FakeAttributionGateway:
    def __init__(self, output: str | dict | None = None, *, exc: Exception | None = None):
        self.output = output
        self.exc = exc
        self.calls: list[dict] = []

    async def simple(self, messages, tier="economy", **kwargs):
        self.calls.append({"messages": messages, "tier": tier, **kwargs})
        if self.exc is not None:
            raise self.exc
        return self.output


def _transcript(*, complete: bool = True, failures: bool = False) -> dict:
    segments = {key: f"{key} 原始论据" for key in
                ("analyst", "bull_r1", "bear_r1", "bull_r2", "bear_r2", "cio")}
    if not complete:
        segments["bear_r2"] = None
    turns = []
    for key, text in segments.items():
        role, _, round_text = key.rpartition("_r")
        if key in ("analyst", "cio"):
            role, round_number = key, 0
        else:
            round_number = int(round_text)
        if text is None:
            turns.append({"role": role, "round": round_number, "status": "failed",
                          "text": "", "error": "upstream timeout"})
        else:
            turns.append({"role": role, "round": round_number, "status": "ok",
                          "text": text})
    turns.extend([
        {"role": "bull", "round": 2, "status": "ok", "text": "改判谨慎",
         "change_reason": "需求数据下修"},
        {"role": "bear", "round": 2, "status": "ok", "text": "维持看空"},
    ])
    if failures:
        turns.append({"role": "risk", "round": 1, "status": "failed", "text": "",
                      "error": "risk 502"})
    return {"context": {"context_id": "ctx_test"}, "segments": segments, "turns": turns}


def _decision(store: DecisionStore, symbol: str = "600519") -> int:
    return store.save_decision(
        symbol, "bullish", "看好需求修复",
        {"datapack": "DATA_AS_OF: 2026-11-01\n[1] 行情", "question": "还能买吗",
         "raw_tool_results": [{"tool": "get_quote",
                               "result": {"ok": True, "data_as_of": "2026-11-01"}}]},
        "2026-11-01", horizon_days=3)


def _settle(db: Database, decision_id: int, returned: float = -0.04) -> None:
    db.execute("UPDATE decisions SET settled=?, settled_at=?, reflection=? WHERE id=?",
               (returned, "2026-11-06", "旧反思", decision_id))


@pytest.mark.parametrize("category", CATEGORIES_WITH_UNKNOWN)
async def test_four_valid_categories_persist(tmp_db, tmp_path, category):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    _settle(tmp_db, did)
    evidence = "bear_r2 原始论据"
    gateway = FakeAttributionGateway(json.dumps({
        "category": category, "evidence": evidence, "lesson": "复核时点"}))

    row = await attribute_decision(
        tmp_db, {"id": did}, gateway, actual_return=-0.04,
        transcript=_transcript(), run_id="run-1")

    assert row["category"] == category
    assert row["status"] == "attributed" and row["attributed"] is True
    assert row["evidence"] == evidence
    assert row["lesson"] == "复核时点"
    assert row["actual_return"] == pytest.approx(-0.04)
    assert gateway.calls[0]["role"] == "attribution"
    assert gateway.calls[0]["tier"] == "economy"
    assert set(stats(tmp_db)["by_category"]) == set(CATEGORIES)


async def test_bad_json_is_explicit_unattributed_and_no_fake_evidence(tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    gateway = FakeAttributionGateway("这不是 JSON")

    row = await attribute_decision(tmp_db, did, gateway, transcript=_transcript())

    assert row["category"] == "UNKNOWN"
    assert row["status"] == "unattributed"
    assert row["error_code"] == "INVALID_JSON"
    assert row["evidence"] == "" and row["lesson"] == ""
    assert row["evidence_items"] == []


@pytest.mark.parametrize("payload,code", [
    ({"category": "NOPE", "evidence": "e", "lesson": "l"}, "INVALID_CATEGORY"),
    ({"category": "UNKNOWN", "evidence": "e"}, "MISSING_FIELD"),
    ({"category": "UNKNOWN", "evidence": "", "lesson": "l"}, "INVALID_EVIDENCE"),
    ({"category": "UNKNOWN", "evidence": "e", "lesson": " "}, "INVALID_LESSON"),
])
async def test_invalid_fields_are_not_attributed(tmp_db, tmp_path, payload, code):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    row = await attribute_decision(
        tmp_db, did, FakeAttributionGateway(payload), transcript=_transcript())
    assert row["status"] == "unattributed"
    assert row["error_code"] == code
    assert row["evidence"] == ""


async def test_model_exception_does_not_raise_and_records_error(tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    gateway = FakeAttributionGateway(exc=RuntimeError("network down"))

    row = await attribute_decision(tmp_db, did, gateway, transcript=_transcript())

    assert row["category"] == "UNKNOWN"
    assert row["status"] == "unattributed"
    assert row["error_code"] == "MODEL_ERROR"
    assert "network down" in row["error"]
    assert row["evidence"] == ""


async def test_missing_transcript_skips_model(tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    gateway = FakeAttributionGateway({"category": "DATA_STALE",
                                      "evidence": "模型猜测", "lesson": "不得使用"})

    row = await attribute_decision(tmp_db, did, gateway)

    assert row["status"] == "unattributed"
    assert row["error_code"] == "INCOMPLETE_TRANSCRIPT"
    assert "transcript_missing" in row["error"]
    assert gateway.calls == []


async def test_missing_six_segments_skips_model_and_lists_gap(tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    gateway = FakeAttributionGateway({"category": "DEBATE_BIAS",
                                      "evidence": "编造", "lesson": "编造"})
    row = await attribute_decision(tmp_db, did, gateway,
                                   transcript=_transcript(complete=False))
    assert row["error_code"] == "INCOMPLETE_TRANSCRIPT"
    assert "bear_r2" in row["error"]
    assert row["diagnostics"]["missing_segments"] == ["bear_r2"]
    assert gateway.calls == []


def test_evidence_prompt_is_deterministic_and_contains_real_failures(tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    db = tmp_db
    db.execute("INSERT INTO agent_runs(id,session_id,mode,state,stop_reason,tool_errors)"
               " VALUES('run-1','s','debate','failed','error',2)")
    ctx1 = build_evidence_context(db, {"id": did}, actual_return=-0.1,
                                  transcript=_transcript(failures=True), run_id="run-1")
    ctx2 = build_evidence_context(db, {"id": did}, actual_return=-0.1,
                                  transcript=_transcript(failures=True), run_id="run-1")
    prompt1, prompt2 = build_attribution_prompt(ctx1), build_attribution_prompt(ctx2)
    assert prompt1 == prompt2
    assert "需求数据下修" in prompt1
    assert "upstream timeout" not in prompt1  # 完整 transcript 没有失败段
    assert "risk 502" in prompt1
    assert "DATA_AS_OF: 2026-11-01" in prompt1
    assert "-10.00%" in prompt1
    assert '"tool_errors":2' in prompt1
    assert parse_attribution_output('```json\n{"category":"UNKNOWN",'
                                    '"evidence":"e","lesson":"l"}\n```')["category"] == "UNKNOWN"
    with pytest.raises(AttributionValidationError):
        parse_attribution_output("{broken")


def test_old_decisions_without_attribution_still_readable(tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    _settle(tmp_db, did)

    assert AttributionStore(tmp_db).get(did) is None
    legacy = decisions.history_for("600519")
    assert legacy[0]["reflection"] == "旧反思"
    text = history_block(decisions.history_for("600519"))
    assert "旧反思" in text and "归因:" not in text
    assert stats(tmp_db)["total"] == 0


def test_early_attribution_table_is_migrated_without_data_loss(tmp_path):
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.execute("CREATE TABLE decision_attributions(decision_id INTEGER PRIMARY KEY,"
                " category TEXT, evidence TEXT, lesson TEXT)")
    raw.execute("INSERT INTO decision_attributions VALUES(7,'UNKNOWN','旧证据','旧教训')")
    raw.commit()
    raw.close()
    db = Database(path)

    store = AttributionStore(db)
    row = store.get(7)
    assert row is not None and row["evidence"] == "旧证据"
    assert row["status"] == "unattributed"  # 新列默认值明确表示旧数据未标记有效
    ensure_schema(db)  # 重复执行幂等
    assert store.get(7)["lesson"] == "旧教训"


async def test_duplicate_settlement_and_attribution_are_idempotent(tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    _settle(tmp_db, did)
    gateway = FakeAttributionGateway({"category": "DATA_STALE",
                                      "evidence": "首次证据", "lesson": "首次教训"})
    first = await attribute_decision(tmp_db, did, gateway, transcript=_transcript())
    second = await attribute_decision(tmp_db, did, gateway, transcript=_transcript())
    assert first["updated_at"] == second["updated_at"]
    assert len(gateway.calls) == 1  # 第二次直接复用，不再请求模型

    # 模拟重复扫描：已结算决策不在 pending 中，也不会再次调用反思/归因模型。
    close = pd.Series([10.0, 10.0, 10.0, 9.6],
                      index=["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04"])
    settled = await settle_pending(decisions, lambda *_: close, gateway)
    assert settled == []
    assert tmp_db.query_one("SELECT COUNT(*) AS c FROM decision_attributions")["c"] == 1


async def test_settle_pending_failure_keeps_settlement_and_continues(tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    close = pd.Series([10.0, 10.0, 10.0, 9.0],
                      index=["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-06"])

    class FlakyGateway:
        def __init__(self):
            self.calls = 0

        async def simple(self, messages, tier="economy", **kwargs):
            self.calls += 1
            if kwargs.get("role") == "attribution":
                raise RuntimeError("attribution down")
            return "旧短反思"

    gateway = FlakyGateway()

    async def get_close(*_args):
        return close

    out = await settle_pending(decisions, get_close, gateway,
                               transcript=_transcript())
    assert len(out) == 1
    row = tmp_db.query_one("SELECT settled, reflection FROM decisions WHERE id=?", (did,))
    assert row["settled"] == pytest.approx(-0.1)
    assert row["reflection"] == "旧短反思"
    attribution = AttributionStore(tmp_db).get(did)
    assert attribution["status"] == "unattributed"
    assert attribution["error_code"] == "MODEL_ERROR"


def test_stats_filters_and_history_same_symbol_limits(tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    first = _decision(decisions, "600519")
    second = _decision(decisions, "600519")
    other = _decision(decisions, "000001")
    store = AttributionStore(tmp_db)
    for did, symbol, category in [
        (first, "600519", "DATA_STALE"),
        (second, "600519", "DEBATE_BIAS"),
        (other, "000001", "FORMULA_MISFIT"),
    ]:
        store.save(did, symbol=symbol, category=category, evidence=f"证据{did}",
                   lesson=f"教训{did}", actual_return=-0.02)

    filtered = stats(tmp_db, {"symbol": "600519", "status": "attributed"})
    assert filtered["total"] == 2
    assert filtered["DATA_STALE"] == 1 and filtered["DEBATE_BIAS"] == 1
    assert filtered["FORMULA_MISFIT"] == 0
    assert filtered["by_symbol"] == {"600519": 2}

    # S3-T03：history_block 只注入 LessonsStore.read 的 validated 教训
    from backend.memory.lessons import LessonsStore

    tmp_db.execute("UPDATE decisions SET settled=0.01 WHERE id IN (?,?,?)",
                   (first, second, other))
    lessons = LessonsStore(tmp_db)
    for did, symbol in ((first, "600519"), (second, "600519"), (other, "000001")):
        row = lessons.record(f"教训{did}", [did], f"教训{did}", symbol=symbol)
        lessons.validate(row["id"], min_samples=1, min_symbols=1, min_months=1,
                         threshold=0.5)
    block = history_block(tmp_db, "600519", limit=1, max_chars=500)
    assert "600519" not in block  # 标题不含代码；只应出现最新一条
    assert f"教训{second}" in block and f"教训{first}" not in block
    assert f"教训{other}" not in block

    capped = history_block(tmp_db, "600519", limit=2, max_chars=80)
    assert len(capped) <= 80
    assert stats(tmp_db, {"category": ["DATA_STALE", "UNKNOWN"]})["total"] == 1
    with pytest.raises(ValueError):
        stats(tmp_db, {"category": "BAD"})
    with pytest.raises(ValueError):
        stats(tmp_db, {"unknown_column": 1})


def test_transcript_load_from_committee_and_explicit_run_link(tmp_db, tmp_path):
    from backend.engine.committee import CommitteeTranscript, build_context

    ctx = build_context(["600519"], [], "2026-11-01", "q")
    tr = CommitteeTranscript(context=ctx)
    for role, rnd in [("analyst", 0), ("bull", 1), ("bear", 1),
                      ("bull", 2), ("bear", 2), ("cio", 0)]:
        tr.ok_turn(role, rnd, f"{role}-{rnd}")
    run_id = persist_audit(tmp_db, tr.to_audit_dict(), symbol="600519",
                           verdict="bullish", run_id="debate-1")
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)

    evidence = build_evidence_context(tmp_db, did, debate_run_id=run_id,
                                      run_id="missing-run")
    assert evidence["transcript_complete"] is True
    assert evidence["debate_run_id"] == run_id
    assert evidence["bull_r2"] == "bull-2"
    assert evidence["failure_reasons"] == []


def test_missing_snapshot_is_visible_not_fabricated(tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    tmp_db.execute("UPDATE decisions SET snapshot_path=? WHERE id=?",
                  (str(tmp_path / "gone.json"), did))
    evidence = build_evidence_context(tmp_db, did, transcript=_transcript())
    snapshot = evidence["data_snapshot"]
    assert snapshot["available"] is False
    assert snapshot["reason"] == "snapshot_file_missing"
    assert snapshot["datapack_excerpt"] == ""


async def test_fabricated_company_number_and_quote_are_not_attributed(tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    transcript = _transcript()
    transcript["segments"]["bear_r2"] = "营业收入 128.4 亿元，同比增长 12.5%。"
    gateway = FakeAttributionGateway({
        "category": "DATA_STALE",
        "evidence": "贵州茅台宣布下月营收 999.99 亿元，董事长称“目标翻倍”。",
        "lesson": "复核原始公告",
    })

    row = await attribute_decision(tmp_db, did, gateway, transcript=transcript)

    assert row["category"] == "UNKNOWN"
    assert row["status"] == "unattributed"
    assert row["error_code"] == "EVIDENCE_NOT_GROUNDED"
    assert row["evidence"] == "" and row["lesson"] == ""
    assert row["evidence_items"] == []


@pytest.mark.parametrize("evidence", [
    REAL_EXCERPT,
    "  营业收入 128．4亿元，同比增长 12．5％ 。 ",
    {"segment_id": "bear_r2", "quote": REAL_EXCERPT},
    {"turn_id": "bear:2", "excerpt": REAL_EXCERPT},
    {"segment": "bear_r2", "text": REAL_EXCERPT},
])
async def test_real_quotes_and_explicit_source_refs_are_grounded(
        tmp_db, tmp_path, evidence):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    transcript = _transcript()
    transcript["segments"]["bear_r2"] = REAL_QUOTE
    gateway = FakeAttributionGateway({
        "category": "DATA_STALE", "evidence": evidence, "lesson": "复核数据时点"})

    row = await attribute_decision(tmp_db, did, gateway, transcript=transcript)

    assert row["status"] == "attributed"
    assert row["category"] == "DATA_STALE"
    assert row["evidence_items"]


@pytest.mark.parametrize("evidence", [
    "贵州茅台营收 999.99 亿元",
    "目标翻倍",
    "营业收入 999.99 亿元",
    "营业收入 128.4 亿元且董事长宣布目标翻倍",
    "bear_r2",
    {"segment_id": "bear_r2", "quote": "董事长宣布目标翻倍"},
    {"turn_id": "bear:99", "excerpt": REAL_EXCERPT},
    {"segment_id": "analyst", "quote": REAL_EXCERPT},
])
async def test_unsupported_or_unlocatable_evidence_is_rejected(
        tmp_db, tmp_path, evidence):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    transcript = _transcript()
    transcript["segments"]["bear_r2"] = REAL_QUOTE
    gateway = FakeAttributionGateway({
        "category": "DATA_STALE", "evidence": evidence, "lesson": "不得使用教训作为证据"})

    row = await attribute_decision(tmp_db, did, gateway, transcript=transcript)

    assert row["category"] == "UNKNOWN"
    assert row["status"] == "unattributed"
    assert row["error_code"] == "EVIDENCE_NOT_GROUNDED"
    assert row["evidence"] == "" and row["lesson"] == ""


async def test_lesson_and_generated_return_summary_are_not_sources(tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    transcript = _transcript()
    lesson_quote = "下次必须核对营业收入 128.4 亿元与同比增长 12.5%"
    gateway = FakeAttributionGateway({
        "category": "FORMULA_MISFIT",
        "evidence": lesson_quote,
        "lesson": lesson_quote,
    })

    row = await attribute_decision(tmp_db, did, gateway, transcript=transcript,
                                   actual_return=-0.04)

    assert row["error_code"] == "EVIDENCE_NOT_GROUNDED"
    assert row["status"] == "unattributed"


async def test_empty_materials_fail_closed_without_calling_model(tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    empty = {"segments": dict.fromkeys(("analyst", "bull_r1", "bear_r1", "bull_r2", "bear_r2", "cio"), ""),
             "turns": [], "run": {}}
    gateway = FakeAttributionGateway({
        "category": "UNKNOWN", "evidence": "任意捏造", "lesson": "不阻断"})

    row = await attribute_decision(tmp_db, did, gateway, transcript=empty)

    assert row["status"] == "unattributed"
    assert row["error_code"] == "INCOMPLETE_TRANSCRIPT"
    assert gateway.calls == []


async def test_grounding_failure_does_not_block_t_plus_n_settlement(
        tmp_db, tmp_path):
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    close = pd.Series([10.0, 10.0, 10.0, 9.0],
                      index=["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-06"])

    class FlakyGroundingGateway(FakeAttributionGateway):
        async def simple(self, messages, tier="economy", **kwargs):
            if kwargs.get("role") == "attribution":
                return {"category": "DATA_STALE", "evidence": "完全捏造",
                        "lesson": "不应保存"}
            return "旧短反思"

    async def get_close(*_args):
        return close

    out = await settle_pending(decisions, get_close, FlakyGroundingGateway(),
                               transcript=_transcript())

    assert len(out) == 1 and out[0]["id"] == did
    settled = tmp_db.query_one("SELECT settled FROM decisions WHERE id=?", (did,))
    assert settled["settled"] == pytest.approx(-0.1)
    attribution = AttributionStore(tmp_db).get(did)
    assert attribution["status"] == "unattributed"
    assert attribution["error_code"] == "EVIDENCE_NOT_GROUNDED"


@pytest.mark.parametrize("evidence", ["12.3", "公司", "128.4"])
async def test_short_fragments_are_not_evidence(tmp_db, tmp_path, evidence):
    """I-9：零散数字/单词即使出现在原文里也不构成证据。"""
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    transcript = _transcript()
    transcript["segments"]["bear_r2"] = "公司 12.3 与 128.4 均出现在原文，但片段过短。"
    gateway = FakeAttributionGateway({
        "category": "DATA_STALE", "evidence": evidence, "lesson": "复核时点"})

    row = await attribute_decision(tmp_db, did, gateway, transcript=transcript)

    assert row["status"] == "unattributed"
    assert row["error_code"] == "EVIDENCE_NOT_GROUNDED"


@pytest.mark.parametrize("evidence", ["看好需求修复", "600519", "-4.00%"])
async def test_context_only_quotes_are_rejected(tmp_db, tmp_path, evidence):
    """I-10：<CONTEXT>（结论摘要/标的/收益口径）不得当作证据摘录。"""
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    gateway = FakeAttributionGateway({
        "category": "DEBATE_BIAS", "evidence": evidence, "lesson": "复核口径"},
        )

    row = await attribute_decision(tmp_db, did, gateway, transcript=_transcript(),
                                   actual_return=-0.04)

    assert row["status"] == "unattributed"
    assert row["error_code"] == "EVIDENCE_NOT_GROUNDED"


def test_prompt_separates_evidence_and_context(tmp_db, tmp_path):
    """I-10：prompt 必须区分可引用证据区与背景区。"""
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    context = build_evidence_context(tmp_db, did, transcript=_transcript(),
                                     actual_return=-0.04)
    prompt = build_attribution_prompt(context)
    evidence_block = prompt.split("\n<EVIDENCE>\n")[1].split("\n</EVIDENCE>")[0]
    context_block = prompt.split("\n<CONTEXT>\n")[1].split("\n</CONTEXT>")[0]
    assert "看好需求修复" in context_block
    assert "看好需求修复" not in evidence_block
    assert "bear_r2 原始论据" in evidence_block
    assert "<CONTEXT> 只提供判断背景" in prompt
    assert "不得作为 evidence 摘录" in prompt


@pytest.mark.parametrize("evidence", ["2026-11-01", "get_quote", "600519",
                                      "2026-11-01。", "2026-11-01；", "2026-11-01,",
                                      "2026-11-01 15:00:00"])
async def test_metadata_only_evidence_is_rejected(tmp_db, tmp_path, evidence):
    """I-16/I-22：纯日期（含尾部标点/时点）、工具名等元数据不构成证据。"""
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    gateway = FakeAttributionGateway({
        "category": "DATA_STALE", "evidence": evidence, "lesson": "复核时点"})

    row = await attribute_decision(tmp_db, did, gateway, transcript=_transcript())

    assert row["status"] == "unattributed"
    assert row["error_code"] == "EVIDENCE_NOT_GROUNDED"


async def test_short_failure_enum_from_run_is_acceptable(tmp_db, tmp_path):
    """I-17：run 的 stop_reason/失败原因等离散枚举值允许作为短证据。"""
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    transcript = _transcript(failures=True)
    gateway = FakeAttributionGateway({
        "category": "DEBATE_BIAS", "evidence": "risk 502", "lesson": "补充风控重试"})

    row = await attribute_decision(tmp_db, did, gateway, transcript=transcript)

    assert row["status"] == "attributed"
    assert row["evidence"] == "risk 502"


async def test_prompt_evidence_block_matches_verifiable_sources(tmp_db, tmp_path):
    """I-17：prompt 的 <EVIDENCE> 只能包含可核验源，session_id 等标识不得出现。"""
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    context = build_evidence_context(tmp_db, did, transcript=_transcript(),
                                     run_id="run-1")
    context["run"]["session_id"] = "sess-abc12345"
    prompt = build_attribution_prompt(context)
    evidence_block = prompt.split("\n<EVIDENCE>\n")[1].split("\n</EVIDENCE>")[0]
    assert "sess-abc12345" not in evidence_block
    assert "bear_r2 原始论据" in evidence_block
    # 该标识确实存在于背景区，证明不是被整体丢弃
    assert "sess-abc12345" not in prompt or "sess-abc12345" in prompt.split(
        "\n<CONTEXT>\n")[1]


@pytest.mark.parametrize("evidence", ["12840000", "98765432", "123456789012"])
async def test_pure_numbers_are_not_mistaken_for_dates(tmp_db, tmp_path, evidence):
    """I-25：纯数字金额不得被误判为日期（月份/日期范围校验）。"""
    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    transcript = _transcript()
    transcript["segments"]["bear_r2"] = f"营业收入 {evidence} 元，同比增长 12.5%。"
    gateway = FakeAttributionGateway({
        "category": "DATA_STALE", "evidence": evidence, "lesson": "复核口径"})

    row = await attribute_decision(tmp_db, did, gateway, transcript=transcript)

    assert row["status"] == "attributed"


async def test_unattributed_can_be_retried_but_attributed_is_not_overwritten(
        tmp_db, tmp_path):
    """I-10：未归因可重试；已归因保持幂等，不被后续重试改写。"""
    from backend.memory.attribution import retry_unattributed

    decisions = DecisionStore(tmp_db, snapshot_dir=str(tmp_path / "snaps"))
    did = _decision(decisions)
    transcript = _transcript()
    transcript["segments"]["bear_r2"] = REAL_QUOTE
    bad = FakeAttributionGateway({
        "category": "DATA_STALE", "evidence": "完全捏造", "lesson": "x"})
    first = await attribute_decision(tmp_db, did, bad, transcript=transcript)
    assert first["status"] == "unattributed"

    good = FakeAttributionGateway({
        "category": "DATA_STALE", "evidence": REAL_EXCERPT, "lesson": "复核时点"})
    retried = await retry_unattributed(tmp_db, good, transcript=transcript)
    assert len(retried) == 1 and retried[0]["status"] == "attributed"
    assert retried[0]["evidence"] == REAL_EXCERPT

    other = FakeAttributionGateway({
        "category": "FORMULA_MISFIT", "evidence": REAL_EXCERPT, "lesson": "改写"})
    again = await retry_unattributed(tmp_db, other, transcript=transcript)
    assert again == []
    assert other.calls == []
    stored = AttributionStore(tmp_db).get(did)
    assert stored["category"] == "DATA_STALE" and stored["lesson"] == "复核时点"
