"""S1-T12：ReAct 状态机 handler 单测（规划 / 调模型 / ask 挂起 / 执行 / 收尾）。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from pydantic import BaseModel, ConfigDict, Field

from backend.engine.gateway import LLMResult, RecoverableLLMError, ToolCall
from backend.engine.react import ChatTask, ReActEngine, _TurnState
from backend.engine.run_state import AgentRun, RunBudget, RunState
from backend.tools.registry import ToolRegistry, ToolSpec


class _Stream:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def publish(self, event: str, payload: dict) -> None:
        self.events.append((event, payload))

    def names(self) -> list[str]:
        return [name for name, _ in self.events]


class _Mgr:
    def __init__(self, answer: dict):
        self.answer = answer
        self.created: list[tuple] = []

    async def create(self, session_id, question, options, context):
        self.created.append((session_id, question, options, context))
        return SimpleNamespace(qid="q1", question=question, options=options,
                               context=context)

    async def wait(self, pa):
        return self.answer


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(...)


def _engine(*, budget: RunBudget | None = None, ask_manager=None) -> ReActEngine:
    registry = ToolRegistry()

    async def handler(symbol):
        return {"ok": True, "symbol": symbol, "price": 100.0}

    registry.register(ToolSpec("get_quote", "q", _Params, handler, parallel_safe=True))
    return ReActEngine(gateway=object(), registry=registry,
                       ask_manager=ask_manager or _Mgr({"choice": "A"}),
                       budget=budget, plan_enabled=False,
                       self_critique_enabled=False)


def _state(engine: ReActEngine, *,
           run: AgentRun | None = None, messages: list[dict] | None = None):
    run = run or AgentRun.create("sid", "chat")
    stream = _Stream()
    task = ChatTask(session_id="sid", user_message="你好")
    return _TurnState(
        task=task, stream=stream, run=run,
        messages=messages if messages is not None else [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "你好"},
        ],
        usage={"tokens_in": 0, "tokens_out": 0, "cost_cents": 0, "calls": 0},
        tool_stats={"calls": 0, "errors": 0, "blocked": 0, "truncated": 0,
                    "cached": 0, "ms_total": 0, "tokens": 0},
        charts_emitted=[],
    )


def _llm(*, text: str = "", tool_calls: list[ToolCall] | None = None) -> LLMResult:
    return LLMResult(text=text, tool_calls=tool_calls or [], usage_in=3,
                     usage_out=2, cost_cents=1, model="fake", tier="primary")


async def test_planning_step_transitions_and_replaces_messages():
    engine = _engine()
    run = AgentRun.create("sid", "chat")
    state = _state(engine, run=run)
    # 从 OBSERVING 回到 PLANNING：发出 run_state 迁移事件
    run.transition(RunState.ACTING)
    run.transition(RunState.OBSERVING)
    terminal = await engine._planning_step(state, 2)
    assert terminal is None
    assert state.run.state == RunState.PLANNING
    assert state.run.rounds == 2
    assert "run_state" in state.stream.names()
    assert state.messages


async def test_planning_step_over_budget_returns_context_budget_terminal():
    engine = _engine(budget=RunBudget(
        max_rounds=3, context_tokens=10, keep_recent_messages=1,
        tool_result_tokens=2, total_tool_tokens=4))
    state = _state(engine, messages=[
        {"role": "system", "content": "s" * 5000},
        {"role": "user", "content": "u" * 5000},
    ])
    terminal = await engine._planning_step(state, 1)
    assert terminal is not None
    assert terminal["stop_reason"] == "context_budget"
    assert terminal["truncated"] is True
    assert "budget" in state.stream.names()
    assert "error" in state.stream.names()
    assert state.stream.names().count("done") == 1


async def test_call_model_wraps_recoverable_and_fatal_errors():
    engine = _engine()

    class RecoverableGW:
        async def chat(self, *args, **kwargs):
            raise RecoverableLLMError("模型暂不可用")

    engine.gw = RecoverableGW()
    state = _state(engine)
    resp, terminal = await engine._call_model(state)
    assert resp is None
    assert terminal["stop_reason"] == "llm_unavailable"
    assert "error" in state.stream.names()

    class FatalGW:
        async def chat(self, *args, **kwargs):
            raise RuntimeError("成本熔断")

    engine.gw = FatalGW()
    state = _state(engine)
    resp, terminal = await engine._call_model(state)
    assert resp is None and terminal["stop_reason"] == "llm_error"
    assert "RuntimeError" in json.dumps(state.stream.events, ensure_ascii=False)

    class OkGW:
        async def chat(self, *args, **kwargs):
            return _llm(text="ok")

    engine.gw = OkGW()
    state = _state(engine)
    resp, terminal = await engine._call_model(state)
    assert terminal is None and resp.text == "ok"


async def test_record_usage_accumulates_and_keeps_last_text():
    state = _state(_engine())
    ReActEngine._record_usage(state, _llm(text=""))
    assert state.last_text == ""
    state.last_text = "之前"
    ReActEngine._record_usage(state, _llm(text="新的"))
    assert state.last_text == "新的"
    assert state.usage == {"tokens_in": 6, "tokens_out": 4, "cost_cents": 2,
                           "calls": 2}


async def test_handle_ask_suspends_and_timeout_terminates():
    timeout_mgr = _Mgr({"timeout": True})
    engine = _engine(ask_manager=timeout_mgr)
    state = _state(engine)
    resp = _llm(tool_calls=[ToolCall(
        id="t1", name="ask_risk_question",
        arguments=json.dumps({"question": "风险偏好？", "options": ["低", "高"]}))])
    handled, terminal = await engine._handle_ask(state, resp)
    assert handled is True
    assert terminal["stop_reason"] == "ask_timeout"
    assert state.run.state == RunState.FAILED
    assert "ask_user" in state.stream.names()
    assert timeout_mgr.created[0][1] == "风险偏好？"

    reply_mgr = _Mgr({"choice": "低"})
    engine = _engine(ask_manager=reply_mgr)
    state = _state(engine)
    handled, terminal = await engine._handle_ask(state, resp)
    assert handled is True and terminal is None
    assert state.run.state == RunState.PLANNING
    assert state.messages[-1] == {"role": "user", "content": "（用户点选）低"}

    handled, terminal = await engine._handle_ask(state, _llm(text="无需挂起"))
    assert handled is False and terminal is None


async def test_act_and_observe_dispatches_tools_and_updates_state():
    engine = _engine()
    state = _state(engine)
    resp = _llm(text="先查行情", tool_calls=[ToolCall(
        id="t1", name="get_quote", arguments=json.dumps({"symbol": "600519"}))])
    await engine._act_and_observe(state, resp)
    transitions = [pair for pair in state.run.transitions]
    assert ("planning", "acting") in transitions
    assert ("acting", "observing") in transitions
    assert state.tool_stats["calls"] == 1
    assert state.messages[-2]["role"] == "assistant"
    tool_msg = state.messages[-1]
    assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "t1"
    assert "price" in tool_msg["content"]
    assert "tool_call" in state.stream.names()


async def test_answer_finishes_with_single_done():
    engine = _engine()
    state = _state(engine)
    payload = engine._answer(state, _llm(text="最终回答"))
    assert payload["stop_reason"] == "answer"
    assert payload["final_text"] == "最终回答"
    assert state.text_answer == "最终回答"
    assert state.stream.names().count("done") == 1
    # 重复收尾不会重复发 done
    payload2 = engine._finish(state.run, state.stream, state.usage,
                              state.tool_stats, stop_reason="answer",
                              final_text="再次")
    assert payload2 is payload
    assert state.stream.names().count("done") == 1
