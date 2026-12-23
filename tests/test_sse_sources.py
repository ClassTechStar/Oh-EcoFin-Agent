"""流式 sources 事件与前端来源折叠块（第二轮方案 §9.3、§2.1#9）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from backend.app import create_app
from backend.engine.events import (
    SOURCES_TITLE,
    SessionStream,
    SourcesTracker,
    SSEEvent,
    TurnSourcesGuard,
    build_sources_payload,
    extract_evidence_ids,
)
from backend.engine.gateway import LLMResult, RecoverableLLMError, ToolCall
from backend.engine.react import ChatTask, ReActEngine
from backend.engine.run_state import RunBudget
from backend.mcp.adapter import OPEN_WORLD_TOOLS, READONLY_TOOLS
from backend.tools.registry import ToolRegistry, ToolSpec
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent


class _EchoParams(BaseModel):
    symbol: str = "600519"


def _tool_engine(gw, evidence_marker: str = "rh_probe_001") -> ReActEngine:
    registry = ToolRegistry()

    async def handler(symbol: str = "600519"):
        return {"ok": True, "symbol": symbol, "price": 1500.0,
                "result_hash": evidence_marker, "summary": f"{symbol} 行情快照"}

    registry.register(ToolSpec("probe_quote", "行情探测", _EchoParams, handler,
                               parallel_safe=True))
    return ReActEngine(gateway=gw, registry=registry, ask_manager=object(),
                       budget=RunBudget(max_rounds=5), plan_enabled=False,
                       self_critique_enabled=False)


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    out: list[tuple[str, dict]] = []
    for frame in text.replace("\r\n", "\n").split("\n\n"):
        if not frame.strip():
            continue
        name = "message"
        data_lines = []
        for line in frame.split("\n"):
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if data_lines:
            out.append((name, json.loads("\n".join(data_lines))))
    return out


def _assert_sources_before_done_once(events: list[tuple[str, dict]], *,
                                     expect_non_empty: bool | None = None) -> dict:
    names = [e for e, _ in events]
    assert names.count("done") == 1, f"终态 done 必须恰一次: {names}"
    assert names.count("sources") == 1, f"sources 必须恰一次: {names}"
    done_idx = names.index("done")
    src_idx = names.index("sources")
    assert src_idx == done_idx - 1, f"sources 必须紧邻且在 done 前: {names}"
    src = events[src_idx][1]
    done = events[done_idx][1]
    assert src["type"] == "sources" and src["title"] == SOURCES_TITLE
    assert isinstance(src["evidence_ids"], list)
    assert src["evidence_ids"] == done.get("evidence_ids", src["evidence_ids"])
    assert src["labels"] == [it["label"] for it in src["sources"]]
    assert len(src["labels"]) == len(src["evidence_ids"])
    assert [it["n"] for it in src["sources"]] == list(range(1, len(src["sources"]) + 1))
    assert src["count"] == len(src["evidence_ids"])
    if expect_non_empty is True:
        assert len(src["evidence_ids"]) >= 1
    elif expect_non_empty is False:
        assert src["evidence_ids"] == [] and src["empty"] is True and src["empty_note"]
    return src


class _ScriptedGW:
    def __init__(self, script: list):
        self.script = list(script)
        self.calls = 0
        self.prompts: list[list[dict]] = []

    async def chat(self, messages, tools=None, **kwargs):
        self.calls += 1
        self.prompts.append([dict(m) for m in messages])
        item = self.script.pop(0) if self.script else LLMResult(text="默认回答")
        if isinstance(item, Exception):
            raise item
        return item


# ---------- 协议与纯函数 ----------

def test_build_sources_payload_shape_and_citation_numbers():
    src = build_sources_payload(
        ["rh_b", "rh_a", "rh_b", ""], run_id="run_1",
        evidence_items=[{"id": "rh_b", "label": "行情工具 B", "tool": "get_quote"}],
        citations=[{"n": 2, "source": "x"}, {"n": 5, "source": "y"}, {"n": "bad"}])
    assert src["evidence_ids"] == ["rh_b", "rh_a"]
    assert src["citation_numbers"] == [2, 5]
    assert src["labels"][0] == "行情工具 B" and src["sources"][1]["label"]
    assert src["count"] == 2 and src["empty"] is False

    empty = build_sources_payload([])
    assert empty["evidence_ids"] == [] and empty["empty"] is True and empty["labels"] == []


def test_sse_format_escapes_newlines_safely():
    raw_label = "正常标签\n伪造数据行\ndata: forged"
    ev = SSEEvent(id=9, event="sources",
                  payload={"type": "sources", "label": raw_label})
    frame = ev.sse_format()
    assert sum(1 for ln in frame.splitlines() if ln.startswith("data:")) == 1
    assert frame.count("\n\n") == 1
    parsed = _parse_sse(frame)
    assert len(parsed) == 1 and parsed[0][0] == "sources"
    assert parsed[0][1]["label"] == raw_label  # JSON 往返逐字还原，且未破坏 SSE 帧边界

    # build_sources_payload 同样把标签内换行折叠为单空格（双保险）
    built = build_sources_payload(["rh1"], evidence_items=[{"id": "rh1", "label": raw_label}])
    assert "\n" not in built["labels"][0]


def test_extract_evidence_ids_from_nested_tool_results():
    ids = extract_evidence_ids([
        {"result_hash": "h1", "inner": {"sha256": "s1", "evidence_id": "e1"}},
        [{"sql_hash": "sql1", "dataset_sha256": "d1"}, {"result_hash": "h1"}],
    ])
    assert ids == ["h1", "s1", "e1", "sql1", "d1"]


def test_turn_sources_guard_dedup_and_fallback():
    stream = SessionStream("sg")
    guard = TurnSourcesGuard(stream)
    src = SSEEvent(id=1, event="sources", payload=build_sources_payload(["h1"]))
    dup = SSEEvent(id=2, event="sources", payload=build_sources_payload(["h2"]))
    done = SSEEvent(id=3, event="done", payload={"evidence_ids": ["h1"], "run_id": "r"})
    assert guard.before_event(src) == [src] and guard.sources_sent is True
    assert guard.before_event(dup) == []
    assert guard.before_event(done) == [done]  # 已有 sources，不重复发

    guard2 = TurnSourcesGuard(stream)
    done_only = SSEEvent(id=10, event="done", payload={"evidence_ids": ["dh"]})
    out = guard2.before_event(done_only)
    assert [ev.event for ev in out] == ["sources", "done"]
    assert out[0].payload["evidence_ids"] == ["dh"]

    guard3 = TurnSourcesGuard(stream)
    out3 = guard3.before_event(SSEEvent(id=11, event="done", payload={}))
    assert out3[0].payload["evidence_ids"] == [] and out3[0].payload["empty"] is True


# ---------- ReAct 引擎级 sources 事件 ----------

async def test_react_sources_matches_run_evidence_ledger():
    gw = _ScriptedGW([
        LLMResult(text="", tool_calls=[ToolCall(id="t1", name="probe_quote",
                                               arguments='{"symbol":"600519"}')]),
        LLMResult(text="600519 现价 1500 元"),
    ])
    engine = _tool_engine(gw)
    stream = SessionStream("s1")
    done = await engine.run(ChatTask(session_id="s1", user_message="查 600519"), stream)
    events = [(ev.event, ev.payload) for ev in stream._buffer]
    src = _assert_sources_before_done_once(events, expect_non_empty=True)
    assert done["evidence_ids"] == src["evidence_ids"]
    assert len(src["evidence_ids"]) == done["evidence_stats"]["evidence_count"]


async def test_react_pure_text_answer_emits_explicit_empty_sources():
    gw = _ScriptedGW([LLMResult(text="纯文本教学说明，未调用工具")])
    engine = _tool_engine(gw)
    stream = SessionStream("s2")
    await engine.run(ChatTask(session_id="s2", user_message="什么是复利"), stream)
    _assert_sources_before_done_once([(ev.event, ev.payload) for ev in stream._buffer],
                                     expect_non_empty=False)


async def test_react_llm_failure_before_tool_has_empty_sources_and_single_done():
    gw = _ScriptedGW([RecoverableLLMError("模型暂不可用")])
    engine = _tool_engine(gw)
    stream = SessionStream("s3")
    await engine.run(ChatTask(session_id="s3", user_message="查 600519"), stream)
    events = [(ev.event, ev.payload) for ev in stream._buffer]
    src = _assert_sources_before_done_once(events, expect_non_empty=False)
    names = [e for e, _ in events]
    assert "error" in names and names.index("error") < names.index("sources")
    assert events[names.index("done")][1]["stop_reason"] == "llm_unavailable"
    assert src["run_id"]


async def test_react_error_after_prior_tool_surfaces_partial_evidence():
    gw = _ScriptedGW([
        LLMResult(text="", tool_calls=[ToolCall(id="t1", name="probe_quote",
                                               arguments='{"symbol":"600519"}')]),
        ValueError("第二轮模型网关异常"),
    ])
    engine = _tool_engine(gw)
    stream = SessionStream("s4")
    await engine.run(ChatTask(session_id="s4", user_message="连续查两次"), stream)
    events = [(ev.event, ev.payload) for ev in stream._buffer]
    src = _assert_sources_before_done_once(events, expect_non_empty=True)
    done = events[[e for e, _ in events].index("done")][1]
    assert done["stop_reason"] == "llm_error"
    assert src["evidence_ids"]  # 异常终止前已产生的证据如实列出


def test_sources_tracker_labels_do_not_expand_ids():
    tracker = SourcesTracker(run_id="r")
    tracker.annotate_tool_result("get_quote", {"result_hash": "h_not_registered"})
    assert tracker.ids() == []  # 仅打标签不引入未进账本的 id
    tracker.register_ids(["h_not_registered"])
    assert tracker.payload()["sources"][0]["label"].startswith("get_quote")


# ---------- HTTP /api/chat SSE E2E ----------


def _http_app(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    settings.app.demo_mode = True
    app = create_app(settings)
    ctx = app.state.ctx

    async def handler(symbol: str = "600519"):
        return {"ok": True, "symbol": symbol, "price": 1500.0,
                "result_hash": "http_rh_600519", "summary": "HTTP 行情工具快照"}

    ctx.registry.register(ToolSpec("http_probe_quote", "HTTP 行情", _EchoParams, handler,
                                   parallel_safe=True))
    return app, ctx


def test_http_chat_sse_sources_e2e_and_client_cannot_forge(tmp_path):
    app, ctx = _http_app(tmp_path)
    with TestClient(app) as client:
        gw = _ScriptedGW([
            LLMResult(text="", tool_calls=[ToolCall(
                id="t1", name="http_probe_quote", arguments='{"symbol":"600519"}')]),
            LLMResult(text="600519 现价 1500 元 [1]"),
        ])
        ctx.react.gw = gw
        resp = client.post("/api/chat", json={
            "message": "查一下 600519", "mode": "chat", "session_id": "sse_http_ok",
            "evidence_ids": ["client_forged_id"], "sources": ["client_fake"]})
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        src = _assert_sources_before_done_once(events, expect_non_empty=True)
        assert "client_forged_id" not in src["evidence_ids"]
        assert "client_fake" not in src["evidence_ids"]
        assert resp.text.count("event: sources") == 1

        # 断线重放 /api/chat/stream 重放序列同样包含 sources 在 done 前
        replay = client.get("/api/chat/stream", params={
            "sid": "sse_http_ok", "last_event_id": 0, "replay_only": True})
        replay_events = [(e, p) for e, p in _parse_sse(replay.text)
                         if e in ("sources", "done")]
        assert len(replay_events) == 2 and replay_events[0][0] == "sources"
        assert replay_events[0][1]["evidence_ids"] == src["evidence_ids"]


def test_http_chat_llm_failure_still_sources_before_done(tmp_path):
    app, ctx = _http_app(tmp_path)
    with TestClient(app) as client:
        class FailGW:
            async def chat(self, *a, **k):
                raise RecoverableLLMError("上游模型超时")

        ctx.react.gw = FailGW()
        resp = client.post("/api/chat", json={"message": "你好", "mode": "chat",
                                             "session_id": "sse_http_fail"})
        events = _parse_sse(resp.text)
        _assert_sources_before_done_once(events, expect_non_empty=False)
        assert resp.text.count("event: done") == 1 and "event: error" in resp.text


class _FakeDebate:
    def __init__(self, fail: bool = False):
        self.fail = fail

    async def run(self, sid, symbols, question, stream, **kwargs):
        if self.fail:
            raise RuntimeError("辩论器异常崩溃")
        report = {
            "verdict": "watch", "thesis_digest": "中性观察", "citations": [],
            "meta": {"data_as_of": "2026-12-01"},
        }
        return {
            "report": report,
            "debate": {"rounds": 1, "needs_extra_round": False},
            "datapack": "DATA: synthetic", "transcript": None,
            "raw_tool_results": [{"tool": "get_quote", "result_hash": "debate_rh_01"}],
            "debate_metrics": {"debate_score": 0.7}, "verification_required": False,
            "verification_note": "",
        }


def test_http_debate_sse_sources_success_and_guarded_crash(tmp_path):
    app, ctx = _http_app(tmp_path)
    with TestClient(app) as client:
        ctx.debate = _FakeDebate(fail=False)
        ok = client.post("/api/chat", json={"message": "600519 多空辩论", "mode": "debate",
                                            "session_id": "sse_debate_ok"})
        assert ok.status_code == 200
        src_ok = _assert_sources_before_done_once(_parse_sse(ok.text), expect_non_empty=True)
        assert src_ok["evidence_ids"] == ["debate_rh_01"]
        assert src_ok["citation_numbers"] == []

        ctx.debate = _FakeDebate(fail=True)
        bad = client.post("/api/chat", json={"message": "600519 多空辩论", "mode": "debate",
                                             "session_id": "sse_debate_bad"})
        assert bad.status_code == 200
        events = _parse_sse(bad.text)
        _assert_sources_before_done_once(events, expect_non_empty=False)
        assert [e for e, _ in events].count("done") == 1
        assert events[[e for e, _ in events].index("done")][1]["stop_reason"] == "debate_error"


@pytest.mark.parametrize("retrieval_mode", ["none", "full_history", "lexical_rag"])
def test_three_retrieval_modes_sse_integration_with_tools(tmp_path, retrieval_mode):
    app, ctx = _http_app(tmp_path)
    ctx.db.execute(
        "INSERT INTO decisions(symbol, verdict, thesis_digest, data_as_of, settled)"
        " VALUES(?,?,?,?,?)", ("600519", "watch", "白酒渠道库存历史研判", "2026-01-01", 0.01))
    with TestClient(app) as client:
        gw = _ScriptedGW([
            LLMResult(text="", tool_calls=[ToolCall(
                id="t1", name="http_probe_quote", arguments='{"symbol":"600519"}')]),
            LLMResult(text="工具核验完成"),
        ])
        ctx.react.gw = gw
        resp = client.post("/api/chat", json={
            "message": "白酒渠道库存结合行情看", "mode": "chat",
            "session_id": f"sse_retr_{retrieval_mode}", "retrieval_mode": retrieval_mode})
        assert resp.status_code == 200
        src = _assert_sources_before_done_once(_parse_sse(resp.text), expect_non_empty=True)
        assert src["evidence_ids"]
        # none 模式下工具仍然真实执行（tool_call 成功事件存在）
        names = [e for e, _ in _parse_sse(resp.text)]
        assert "tool_call" in names
        prompt_text = "\n".join(str(m.get("content") or "") for b in gw.prompts for m in b)
        if retrieval_mode == "none":
            assert "白酒渠道库存历史研判" not in prompt_text
        else:
            assert "白酒渠道库存历史研判" in prompt_text


# ---------- 前端契约与 S4 红线 ----------


def test_frontend_sources_foldable_block_contract():
    sse = (ROOT / "frontend/src/sse.ts").read_text(encoding="utf-8")
    state = (ROOT / "frontend/src/composables/useChatState.ts").read_text(encoding="utf-8")
    view = (ROOT / "frontend/src/views/ChatView.vue").read_text(encoding="utf-8")

    assert "SOURCES_TITLE_TEXT = '来源（本次用到的证据清单）'" in sse
    assert "export function normalizeSourcesPayload" in sse and "export function parseSseFrame" in sse
    assert "sources?: SourcesPayload" in state
    assert "export function applySourcesEvent" in state and "export function ensureSourcesOnDone" in state

    assert "case 'sources':" in view and "applySourcesEvent(stream, payload)" in view
    assert "ensureSourcesOnDone(stream, payload)" in view
    assert 'data-testid="chat-sources"' in view
    assert "<details v-if=\"m.sources\"" in view and "<summary" in view
    assert "来源（本次用到的证据清单）" in view
    assert 'v-html' not in view.split("chat-sources")[1].split("</details>")[0]
    # 已有报告 [n] 点验组件保持并存
    assert "<ReportView" in view


def test_s4_module_red_lines_g2_and_mcp_unchanged():
    assert len(READONLY_TOOLS) == 10 and len(OPEN_WORLD_TOOLS) == 0
    evidence_src = (ROOT / "backend/audit/evidence.py").read_text(encoding="utf-8")
    audit_src = (ROOT / "backend/audit/service.py").read_text(encoding="utf-8")
    assert "G2_EVIDENCE" in audit_src and "G1_SOURCE" in audit_src
    # extraction 块仍 value_num=None（不参与数字比对），G2 语义不变
    start = evidence_src.index("def _add_extraction_evidence")
    end = evidence_src.index("def _add_portfolio_evidence")
    assert "_make_evidence(report_id, block_id, source, locator, quote, None, quote)" in \
        evidence_src[start:end]
