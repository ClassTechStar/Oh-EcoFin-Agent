"""S1-T11：辩论状态机分阶段 handler 的单测（证据 / 多空 / 风控 / 综合）。"""

from __future__ import annotations

import json

from backend.engine.committee import CommitteeTranscript, build_context
from backend.engine.debate import DebateOrchestrator, DebateState
from backend.engine.gateway import LLMResult


def _orchestrator(rounds: int = 1) -> DebateOrchestrator:
    return DebateOrchestrator(gateway=object(), registry=object(), debate_rounds=rounds)


def _transcript() -> CommitteeTranscript:
    return CommitteeTranscript(context=build_context(
        ["600519"], [], "2026-01-01 10:00", "q"))


def _llm(text: str) -> LLMResult:
    return LLMResult(text=text, usage_in=5, usage_out=5, cost_cents=1,
                     model="fake", tier="primary")


class _Stream:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def publish(self, event: str, payload: dict) -> None:
        self.events.append((event, payload))


def test_parse_merged_json_and_fallback():
    assert DebateOrchestrator._parse_merged(
        '前言 {"bull": ["a"], "bear": ["b"]} 后记') == ('["a"]', '["b"]')
    raw = "{not json" + "x" * 700 + "END"
    bull, bear = DebateOrchestrator._parse_merged(raw)
    assert bull == raw[:600]
    assert bear == raw[600:1200]
    long_text = "a" * 600 + "b" * 500
    assert DebateOrchestrator._parse_merged(long_text) == ("a" * 600, "b" * 500)


async def test_evidence_stage_skips_analyst_on_checkpoint_and_publishes_tools():
    orch = _orchestrator()
    state = DebateState(
        session_id="s", symbols=["600519"], user_question="值得买吗",
        resume_datapack="checkpoint-pack", history_block="", resumed=True)
    await orch._stage_evidence(state)
    assert state.dp_text == "checkpoint-pack"
    assert state.raw_results == []
    assert state.transcript is not None
    turns = state.transcript.turns
    assert any(t.role == "analyst" and "checkpoint" in t.note for t in turns)

    stream = _Stream()

    async def fake_analyst(session_id, symbols, stream_arg, history_block):
        return "datapack", [{"tool": "get_quote", "args": "600519",
                             "result": {"price": 1}}], {"rounds": 1,
                                                        "tool_tokens": 5,
                                                        "tool_budget_hit": False}

    orch._analyst = fake_analyst
    fresh = DebateState(session_id="s", symbols=["600519"],
                        user_question="值得买吗", stream=stream)
    await orch._stage_evidence(fresh)
    assert fresh.dp_text == "datapack"
    assert any(name == "tool_call" for name, _ in stream.events)
    assert fresh.transcript.turns[0].note == ""


async def test_risk_stage_failure_marks_verification_required():
    orch = _orchestrator()

    async def broken_review(*args, **kwargs):
        raise RuntimeError("风控超时")

    orch._risk_review = broken_review
    transcript = _transcript()
    state = DebateState(session_id="s", symbols=["600519"], user_question="q",
                        transcript=transcript, dp_text="dp")
    await orch._stage_risk(state)
    assert "风控角色失败" in state.risk["concerns"][0]
    assert transcript.failed_turns()
    orch._apply_verification_flags(transcript, state.risk)
    assert transcript.verification_required is True
    assert any("风控" in note for note in transcript.verification_notes)


async def test_synthesis_stage_failure_falls_back_to_report():
    orch = _orchestrator()

    async def broken_synth(*args, **kwargs):
        raise RuntimeError("综合失败")

    orch._synthesize = broken_synth
    transcript = _transcript()
    state = DebateState(session_id="s", symbols=["600519"], user_question="q",
                        transcript=transcript, dp_text="dp")
    await orch._stage_synthesis(state)
    assert state.report["verdict"] == "neutral"
    assert transcript.failed_turns()


async def test_full_resumed_run_with_one_round_and_fallback():
    orch = DebateOrchestrator(gateway=None, registry=None, debate_rounds=1)

    class FakeGateway:
        async def simple(self, messages, tier="economy", **kwargs):
            return json.dumps({"bull": ["看多 [1]"], "bear": ["看空 [1]"]},
                              ensure_ascii=False)

        async def chat(self, messages, tools=None, **kwargs):
            if kwargs.get("role") == "debate:risk":
                return _llm('{"supported": [1], "unsupported": [], "concerns": []}')
            return _llm("综合研判兜底文本")

    class FakeRegistry:
        def schemas(self, names=None):
            return []

    orch.gw = FakeGateway()
    orch.registry = FakeRegistry()
    stream = _Stream()
    result = await orch.run(
        "sid", ["600519"], "值得买吗", stream,
        resume_datapack="fixed-datapack", history_block="历史教训")
    assert result["ok"] is True
    assert result["resumed"] is True
    assert result["datapack"] == "fixed-datapack"
    assert result["analyst_budget"]["rounds"] == 0
    assert result["debate"]["rounds"] == 1
    assert json.loads(result["debate"]["bull"]) == ["看多 [1]"]
    assert json.loads(result["debate"]["bear"]) == ["看空 [1]"]
    assert result["report"]["verdict"] == "neutral"
    published = [name for name, _ in stream.events]
    assert published[-2:] == ["debate_metrics", "chart"]
    assert "verification_required" in result


async def test_two_round_debate_rebukes_opponent_and_records_turns():
    orch = DebateOrchestrator(gateway=None, registry=None, debate_rounds=2)
    calls: list[str] = []

    class FakeGateway:
        async def simple(self, messages, tier="economy", **kwargs):
            role = kwargs.get("role", "")
            calls.append(role)
            return f"{role} 论据 [1]"

        async def chat(self, messages, tools=None, **kwargs):
            if kwargs.get("role") == "debate:risk":
                return _llm('{"supported": [1], "unsupported": [2], "concerns": []}')
            return _llm("综合文本")

    class FakeRegistry:
        def schemas(self, names=None):
            return []

    orch.gw = FakeGateway()
    orch.registry = FakeRegistry()
    result = await orch.run("sid", ["600519"], "q", None,
                            resume_datapack="dp")
    assert result["debate"]["rounds"] == 2
    assert calls == ["debate:bull", "debate:bear", "debate:bull", "debate:bear"]
    assert result["verification_required"] is True  # 风控 unsupported 抬升复核
    assert any("无数据支撑" in note for note in (
        result["transcript"].get("verification_notes") or [])) or \
        result["debate"]["risk_review"]["unsupported"] == [2]
