"""trace_id 贯穿、ACP 消息信封与运行聚合导出（第二轮方案 §10、§2.5#2,#3）。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from backend.app import create_app
from backend.db import Database
from backend.engine.gateway import LLMResult, ToolCall
from backend.reports.models import ReportAuditError, ReportComposeRequest
from backend.tools.registry import ToolSpec
from backend.trace import (
    TRACE_ID_RE,
    AgentMessageStore,
    TraceValidationError,
    aggregate_trace,
    build_envelope,
    current_trace_id,
    envelope_hash,
    is_valid_trace_id,
    make_payload_ref,
    resolve_trace_id,
    trace_context,
    verify_envelope_hashes,
)
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent
VALID_TRACE = "TraceTest_2026_ABCD"
SECRET = "sk-abcdef1234567890secret"


def _independent_hash(row: dict) -> str:
    core = {"trace_id": row["trace_id"], "from": row["from"], "to": row["to"],
            "type": row["type"], "payload_ref": row["payload_ref"]}
    raw = json.dumps(core, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class _TraceScriptGateway:
    def __init__(self, script: list):
        self.script = list(script)
        self.calls = 0

    async def chat(self, messages, tools=None, **kwargs):
        self.calls += 1
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def simple(self, *a, **k):
        return "无"


class _NoteParams(BaseModel):
    symbol: str = Field("600519")
    note: str = Field("")


# ---------- 纯函数：trace_id 生成/校验/ContextVar/信封 ----------


def test_trace_id_format_and_resolution_rules():
    a, b = resolve_trace_id(None), resolve_trace_id("")
    assert TRACE_ID_RE.fullmatch(a) and is_valid_trace_id(a) and a != b
    assert resolve_trace_id(VALID_TRACE) == VALID_TRACE  # 合法透传

    bad_inputs = ["short", "has space", "bad\nheader", "x" * 65, "trace;DROP", "中文trace"]
    for bad in bad_inputs:
        with pytest.raises(TraceValidationError):
            resolve_trace_id(bad, policy="reject")
        regenerated = resolve_trace_id(bad, policy="regenerate")
        assert is_valid_trace_id(regenerated) and regenerated != bad


def test_acp_envelope_hash_and_payload_ref_whitelist():
    ref = make_payload_ref("prompt", f"token=abc 内容 密码 {SECRET}")
    env = build_envelope(trace_id=VALID_TRACE, sender="user", recipient="orchestrator",
                         msg_type="request", payload_ref=ref)
    assert {"trace_id", "from", "to", "type", "payload_ref", "hash"} <= set(env)
    assert env["hash"] == _independent_hash(env) and envelope_hash(env) == env["hash"]
    assert SECRET not in json.dumps(env, ensure_ascii=False)

    with pytest.raises(ValueError):
        build_envelope(trace_id=VALID_TRACE, sender="a", recipient="b", msg_type="event",
                       payload_ref="report://x")
    with pytest.raises(TraceValidationError):
        build_envelope(trace_id="bad", sender="a", recipient="b", msg_type="request",
                       payload_ref="report://x")
    for bad_ref in ("raw text with spaces", "sk-abcdef1234567890secret", '{"json":1}', "换行\nref"):
        with pytest.raises(ValueError):
            build_envelope(trace_id=VALID_TRACE, sender="a", recipient="b",
                           msg_type="result", payload_ref=bad_ref)


def test_agent_messages_sql_check_and_parameterization(tmp_db):
    store = AgentMessageStore(tmp_db)
    row = store.append(trace_id=VALID_TRACE, sender="a", recipient="b",
                       msg_type="request", payload_ref="report://rpt_1")
    assert row["id"] >= 1 and row["created_at"]
    assert verify_envelope_hashes([row])
    with pytest.raises(sqlite3.IntegrityError):
        tmp_db.execute(
            'INSERT INTO agent_messages(trace_id, "from", "to", type, payload_ref, hash, created_at)'
            " VALUES(?,?,?,?,?,?,?)",
            (VALID_TRACE, "a", "b", "unknown_type", "report://x", "0" * 64, "now"))


async def test_contextvar_concurrent_isolation_and_nested_restore():
    async def worker(i: int) -> list[str]:
        tid = f"trace_concurrent_{i:03d}"
        with trace_context(tid):
            await asyncio.sleep(0.01)
            seen = [current_trace_id()]
            inner_tid = f"trace_inner_{i:03d}"

            async def child():
                assert current_trace_id() == tid  # 子任务继承父上下文
                await asyncio.sleep(0.005)
                return current_trace_id()

            child_seen = await asyncio.create_task(child())
            seen.append(child_seen)
            with trace_context(inner_tid):
                await asyncio.sleep(0.005)
                seen.append(current_trace_id())
            seen.append(current_trace_id())  # 退出内层后恢复外层
            return seen

    results = await asyncio.gather(*(worker(i) for i in range(10)))
    for i, seen in enumerate(results):
        assert seen == [f"trace_concurrent_{i:03d}", f"trace_concurrent_{i:03d}",
                        f"trace_inner_{i:03d}", f"trace_concurrent_{i:03d}"]
    assert current_trace_id() == ""


# ---------- DB 幂等列迁移（旧库无 trace_id 列） ----------


def test_legacy_database_migrates_trace_columns_idempotently(tmp_path):
    path = tmp_path / "legacy_trace.db"
    raw = sqlite3.connect(path)
    raw.executescript(
        "CREATE TABLE agent_runs(id TEXT PRIMARY KEY, session_id TEXT, started_at TEXT);"
        "CREATE TABLE tool_calls(id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT);"
        "CREATE TABLE audit_events(id INTEGER PRIMARY KEY AUTOINCREMENT, report_id TEXT);"
        "CREATE TABLE reports(id TEXT PRIMARY KEY, created_at TEXT);")
    raw.close()

    db = Database(path)
    db.execute("INSERT INTO agent_runs(id, session_id, started_at, trace_id)"
               " VALUES(?,?,?,?)", ("r_old", "s", "t", VALID_TRACE))
    for _ in range(2):  # 连续两次重新初始化验证幂等且不覆盖已有行
        db = Database(path)
        for table in ("agent_runs", "tool_calls", "audit_events", "reports"):
            cols = {r["name"] for r in db.query(f"PRAGMA table_info({table})")}
            assert "trace_id" in cols
        indexes = {r["name"] for r in db.query("PRAGMA index_list('agent_runs')")}
        assert "idx_agent_runs_trace" in indexes
        assert db.query_one("SELECT trace_id FROM agent_runs WHERE id='r_old'")["trace_id"] == VALID_TRACE


# ---------- 全链路 E2E：一次 /api/chat 请求内全部关联记录 trace_id 完全一致 ----------


def _chat_app(tmp_path):
    s = hermetic_settings(str(tmp_path))
    app = create_app(s)
    ctx = app.state.ctx
    ctx.registry.register(ToolSpec("trace_probe", "trace 验收探测工具", _NoteParams,
                                   _probe_handler, parallel_safe=True))
    return app, ctx


async def _probe_handler(symbol: str = "600519", note: str = "") -> dict:
    return {"ok": True, "symbol": symbol, "price": 1500.0,
            "result_hash": "trace_rh_001", "summary": "600519 验收快照"}


def _report_and_probe_script():
    report_args = json.dumps({
        "title": "Trace 验收报告",
        "blocks": [{"type": "text", "title": "说明",
                    "text": "本报告仅作课堂演示定性说明，不含数字声明。"}],
    }, ensure_ascii=False)
    return [
        LLMResult(text="", tool_calls=[ToolCall(
            id="tc_probe", name="trace_probe",
            arguments=json.dumps({"symbol": "600519", "note": f"api_key={SECRET}"}))]),
        LLMResult(text="", tool_calls=[ToolCall(
            id="tc_report", name="report_compose", arguments=report_args)]),
        LLMResult(text="已完成行情核验与报告生成。"),
    ]


def test_single_chat_request_unifies_all_trace_records(tmp_path):
    app, ctx = _chat_app(tmp_path)
    with TestClient(app) as client:
        ctx.react.gw = _TraceScriptGateway(_report_and_probe_script())
        resp = client.post("/api/chat", json={
            "message": "请生成报告并查 600519 行情", "mode": "chat",
            "session_id": "trace_sess_main"}, headers={"X-Trace-ID": VALID_TRACE})
        assert resp.status_code == 200, resp.text
        assert resp.headers.get("x-trace-id") == VALID_TRACE
        assert resp.text.count("event: done") == 1 and "event: sources" in resp.text

        db = ctx.db
        runs = db.query("SELECT * FROM agent_runs WHERE trace_id=?", (VALID_TRACE,))
        assert len(runs) == 1 and runs[0]["id"].startswith("run_")

        tools = db.query("SELECT * FROM tool_calls WHERE trace_id=?", (VALID_TRACE,))
        tool_names = {t["name"] for t in tools}
        assert {"trace_probe", "report_compose"} <= tool_names, tool_names
        assert all(t["trace_id"] == VALID_TRACE for t in tools)

        msgs = db.query("SELECT * FROM agent_messages WHERE trace_id=?", (VALID_TRACE,))
        assert len(msgs) >= 10, f"应有 prompt/工具请求/结果/报告/审计/run 信封，实际 {len(msgs)}"
        assert all(m["type"] in ("request", "result") for m in msgs)
        # 独立复算每条信封 hash（不调用被测模块的 hash 函数）
        for m in msgs:
            assert m["hash"] == _independent_hash(m)
        assert verify_envelope_hashes(msgs)
        assert SECRET not in json.dumps(msgs, ensure_ascii=False)  # 信封不含密钥原文

        reports = db.query("SELECT * FROM reports WHERE trace_id=?", (VALID_TRACE,))
        assert len(reports) == 1 and reports[0]["status"] == "ready"
        stored = ctx.reports.store.get(reports[0]["id"])
        spec = stored["spec"]
        assert spec["trace_id"] == VALID_TRACE and spec["metadata"]["trace_id"] == VALID_TRACE
        assert spec["audit"]["trace_id"] == VALID_TRACE
        assert spec["audit"]["metadata"]["trace_id"] == VALID_TRACE
        assert spec["audit"]["status"] == "passed"
        assert all(g["status"] == "pass" for g in spec["audit"]["gates"])

        # trace_id 不参与内容哈希：脱离 trace 上下文重跑同样报告，spec_hash 完全一致
        clean = ctx.reports.compose(ReportComposeRequest.model_validate(spec["request"]))
        assert clean["spec_hash"] == spec["spec_hash"] and clean.get("trace_id") is None

        # 审计事件表（制造一个数字缺证据的违规报告，验证 audit_events.trace_id 落列）
        bad_tid = "AuditEventTrace_999"
        with trace_context(bad_tid), pytest.raises(ReportAuditError) as excinfo:
            ctx.reports.compose(ReportComposeRequest.model_validate({
                "title": "违规数字测试",
                "blocks": [{"type": "text", "text": "营业收入达到 999.99 亿元。"}],
            }))
        report_id = excinfo.value.report_id
        bad_spec = ctx.reports.store.get(report_id)["spec"]
        assert excinfo.value.audit["trace_id"] == bad_tid
        assert bad_spec["trace_id"] == bad_tid and bad_spec["audit"]["trace_id"] == bad_tid
        ev_rows = db.query("SELECT * FROM audit_events WHERE report_id=?",
                           (bad_spec["report_id"],))
        assert ev_rows and all(r["trace_id"] == bad_tid for r in ev_rows)
        # 两个请求的 trace 不同
        assert bad_tid != VALID_TRACE

        # 只读聚合导出接口核验
        exp = client.get(f"/api/traces/{VALID_TRACE}")
        assert exp.status_code == 200
        data = exp.json()
        assert data["trace_id"] == VALID_TRACE and data["envelope_hashes_valid"] is True
        assert data["counts"]["runs"] == 1 and data["counts"]["reports"] == 1
        assert data["counts"]["tool_calls"] == len(tools) >= 2
        assert data["counts"]["messages"] == len(msgs)
        assert SECRET not in json.dumps(data, ensure_ascii=False)  # 导出经 logmask 脱敏

        # 第二次无头请求自动生成不同 trace_id
        ctx.react.gw = _TraceScriptGateway([LLMResult(text="第二次普通回答")])
        r2 = client.post("/api/chat", json={"message": "你好", "mode": "chat",
                                            "session_id": "trace_sess_2"})
        tid2 = r2.headers.get("x-trace-id") or ""
        assert is_valid_trace_id(tid2) and tid2 != VALID_TRACE
        runs2 = db.query("SELECT * FROM agent_runs WHERE trace_id=?", (tid2,))
        assert len(runs2) == 1 and runs2[0]["trace_id"] == tid2


def test_illegal_trace_header_400_without_side_effects(tmp_path):
    app, ctx = _chat_app(tmp_path)
    with TestClient(app) as client:
        before_runs = ctx.db.query_one("SELECT COUNT(*) AS c FROM agent_runs")["c"]
        before_msgs = ctx.db.query_one("SELECT COUNT(*) AS c FROM agent_messages")["c"]
        for bad in ("short", "bad trace header", "bad\nheader", "x" * 65):
            r = client.post("/api/chat", json={"message": "你好", "mode": "chat"},
                            headers={"X-Trace-ID": bad})
            assert r.status_code == 400 and r.json()["detail"]["code"] == "invalid_trace_id"
        after_runs = ctx.db.query_one("SELECT COUNT(*) AS c FROM agent_runs")["c"]
        after_msgs = ctx.db.query_one("SELECT COUNT(*) AS c FROM agent_messages")["c"]
        assert after_runs == before_runs and after_msgs == before_msgs


def test_trace_export_error_codes_and_aggregate_helper(tmp_path):
    app, ctx = _chat_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/traces/bad!id").status_code == 400
        assert client.get("/api/traces/NonexistentTrace123").status_code == 404
    db: Database = ctx.db
    with trace_context("AggregateTrace_01"):
        store = AgentMessageStore(db)
        store.append(trace_id="AggregateTrace_01", sender="user", recipient="agent",
                     msg_type="request", payload_ref="prompt#sha256=abcd")
    agg = aggregate_trace(db, "AggregateTrace_01")
    assert agg["counts"]["messages"] == 1 and agg["envelope_hashes_valid"] is True
    with pytest.raises(TraceValidationError):
        aggregate_trace(db, "x")


# ---------- 前端 RunsPanel 聚合/导出契约 ----------


def test_frontend_runs_panel_trace_aggregation_contract():
    vue = (ROOT / "frontend/src/components/RunsPanel.vue").read_text(encoding="utf-8")
    ts = (ROOT / "frontend/src/composables/useTraceGroups.ts").read_text(encoding="utf-8")
    sse = (ROOT / "frontend/src/sse.ts").read_text(encoding="utf-8")
    assert "traceGroups" in vue and "groupRunsByTrace" in vue and "TRACE_ID_PATTERN" in ts
    assert 'data-testid="trace-groups"' in vue and 'data-action="export-trace"' in vue
    assert "exportTrace" in vue and "导出 trace JSON" in vue and "按 trace 聚合" in vue
    assert "trace_id" in vue and "viewMode" in vue
    assert "v-html" not in vue
    assert "traceExport" in sse and "api.traceExport" in vue
