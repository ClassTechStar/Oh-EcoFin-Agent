"""逐步确认 + 成本预览（深度优化方案 §6.1 / §6.2）。

逐步确认（默认关）：每轮工具执行结束后发 step_pause 暂停；「继续」进入下一轮，
「停止」输出阶段小结并收口；超时按停止处理；未开启时不产生任何 step_* 事件。
成本预览：按历史均值给出「预计 N 轮 / ≈¥X」，深度模式显著标注，与 CostView 同源。
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field

from backend.app import create_app
from backend.engine.events import SessionStream
from backend.engine.gateway import ToolCall
from backend.engine.react import ChatTask, ReActEngine
from backend.engine.run_state import RunBudget
from backend.tools.registry import ToolRegistry, ToolSpec
from scripts.verify_capability_matrix import hermetic_settings


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(...)


def _engine(gateway, *, max_rounds: int = 4) -> ReActEngine:
    registry = ToolRegistry()

    async def handler(symbol):
        return {"ok": True, "symbol": symbol, "price": 100.0,
                "data_as_of": "2026-12-19 15:00:00"}

    registry.register(ToolSpec("get_quote", "q", _Params, handler, parallel_safe=True))
    return ReActEngine(gateway=gateway, registry=registry, ask_manager=object(),
                       budget=RunBudget(max_rounds=max_rounds),
                       plan_enabled=False, self_critique_enabled=False)


def _script() -> list[dict]:
    return [
        {"tool_calls": [("get_quote", {"symbol": "600519"})]},
        {"text": "贵州茅台 600519 现价 100 元"},
    ]


def _task(step_mode: bool) -> ChatTask:
    return ChatTask(session_id="sid-step", user_message="600519 现价",
                    step_mode=step_mode)


async def _wait_event(stream: SessionStream, name: str, timeout: float = 2.0) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        for ev in list(stream._buffer):
            if ev.event == name:
                return ev.payload
        await asyncio.sleep(0.005)
    raise AssertionError(f"未等到事件 {name}，已收到 {[ev.event for ev in stream._buffer]}")


def _events(stream: SessionStream, name: str) -> list[dict]:
    return [ev.payload for ev in stream._buffer if ev.event == name]


@pytest.mark.asyncio
async def test_step_mode_pauses_after_tool_round_and_continues():
    from tests.conftest import FakeGateway

    gateway = FakeGateway(_script())
    engine = _engine(gateway)
    stream = SessionStream("sid-step")
    task = asyncio.create_task(engine.run(_task(True), stream))

    pause = await _wait_event(stream, "step_pause")
    assert pause["round"] == 1 and pause["actions"] == ["continue", "stop"]
    assert pause["tools"][0]["name"] == "get_quote" and pause["tools"][0]["ok"] is True
    assert "数据截至" in pause["tools"][0]["note"]
    assert pause["cost_cents"] >= 0 and "cost_cny" in pause
    assert stream.has_step() is True
    assert stream.decide_step("continue") is True

    done = await asyncio.wait_for(task, timeout=2)
    assert done["stop_reason"] == "answer" and done["state"] == "done"
    assert _events(stream, "step_resume")[0]["action"] == "continue"


@pytest.mark.asyncio
async def test_step_mode_stop_emits_stage_summary():
    from tests.conftest import FakeGateway

    engine = _engine(FakeGateway(_script()))
    stream = SessionStream("sid-step")
    task = asyncio.create_task(engine.run(_task(True), stream))
    await _wait_event(stream, "step_pause")
    assert stream.decide_step("stop") is True

    done = await asyncio.wait_for(task, timeout=2)
    assert done["stop_reason"] == "step_stopped"
    assert done["state"] == "done"
    assert "阶段小结" in done["final_text"]
    assert "已在第 1 轮后停止" in done["final_text"]


@pytest.mark.asyncio
async def test_step_mode_timeout_stops_with_summary(monkeypatch):
    import backend.engine.react as react_module
    from tests.conftest import FakeGateway

    monkeypatch.setattr(react_module, "STEP_WAIT_TIMEOUT_SECONDS", 0.05)
    engine = _engine(FakeGateway(_script()))
    stream = SessionStream("sid-step")
    done = await asyncio.wait_for(engine.run(_task(True), stream), timeout=2)
    assert done["stop_reason"] == "step_stopped"
    assert _events(stream, "error")[0]["code"] == "STEP_TIMEOUT"


@pytest.mark.asyncio
async def test_step_mode_off_never_pauses():
    from tests.conftest import FakeGateway

    engine = _engine(FakeGateway(_script()))
    stream = SessionStream("sid-step")
    done = await asyncio.wait_for(engine.run(_task(False), stream), timeout=2)
    assert done["stop_reason"] == "answer"
    assert _events(stream, "step_pause") == []


@pytest.mark.asyncio
async def test_round_tool_summary_extracts_digest_and_errors():
    resp = type("R", (), {"tool_calls": [
        ToolCall(id="c1", name="sql_query", arguments="{}"),
        ToolCall(id="c2", name="get_quote", arguments="{}"),
    ]})()
    messages = [
        {"role": "assistant"},
        {"role": "tool", "tool_call_id": "c1",
         "content": '{"ok": true, "result_hash": "abc123"}'},
        {"role": "tool", "tool_call_id": "c2",
         "content": '{"ok": false, "error": "超时"}'},
    ]
    cards = ReActEngine._round_tool_summary(resp, messages)
    assert cards[0] == {"name": "sql_query", "ok": True, "digest": "abc123", "note": ""}
    assert cards[1]["ok"] is False and cards[1]["note"] == "超时"


# ---------- API：/api/chat/step 与 /api/cost/preview ----------


def test_step_endpoint_returns_409_when_nothing_is_pending(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        response = client.post("/api/chat/step",
                               json={"session_id": "sid-none", "action": "continue"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "no_step_pending"


def test_step_endpoint_delivers_the_decision(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    stream = app.state.ctx.hub.get("sid-waiting")
    with TestClient(app) as client:
        future = stream.open_step()
        response = client.post("/api/chat/step",
                               json={"session_id": "sid-waiting", "action": "stop"})
        assert response.status_code == 200
        assert future.done() and future.result() == "stop"
        # 已决断后再投递：不再挂起 → 409
        again = client.post("/api/chat/step",
                            json={"session_id": "sid-waiting", "action": "continue"})
        assert again.status_code == 409


def test_cost_preview_uses_history_Averages_and_marks_deep_mode(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    ctx = app.state.ctx
    for index, (rounds, cents) in enumerate([(2, 4), (4, 6)]):
        ctx.db.execute(
            "INSERT INTO agent_runs(id, session_id, mode, state, rounds, cost_cents,"
            " started_at) VALUES(?,?,?,?,?,?,?)",
            (f"run_{index}", "sid", "chat", "done", rounds, cents,
             f"2026-12-19 10:0{index}:00"))
    with TestClient(app) as client:
        chat = client.get("/api/cost/preview?mode=chat").json()
        debate = client.get("/api/cost/preview?mode=debate").json()
    assert chat["estimated_rounds"] == 3 and chat["estimated_cents"] == 5
    assert chat["deep_mode"] is False and chat["sample_runs"] == 2
    assert chat["today_cents"] == 0 and chat["cap_cents"] == 2000
    assert debate["deep_mode"] is True and debate["estimated_rounds"] == 5
    assert debate["estimated_cents"] > chat["estimated_cents"]
    assert chat["disclaimer"]


def test_cost_preview_defaults_without_history(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        body = client.get("/api/cost/preview").json()
    assert body["estimated_rounds"] == 3 and body["estimated_cents"] == 5
    assert body["sample_runs"] == 0 and body["fuse_open"] is False
