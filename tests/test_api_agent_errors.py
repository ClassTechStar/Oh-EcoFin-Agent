"""S1-T16：智能体域错误分支与降级路径用例（SSE / 摘要 / 辩论续跑 / 事件落库）。"""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from backend.api.agent import ChatRequest, _load_debate_run
from backend.app import create_app
from scripts.verify_capability_matrix import hermetic_settings


def _make(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    app = create_app(settings)
    return app, settings


def _endpoint(app, path: str, method: str = "POST"):
    for route in app.routes:
        if getattr(route, "path", None) == path and method in getattr(route, "methods", set()):
            return route.endpoint
    raise AssertionError(f"未找到路由 {method} {path}")


def _failing_run(captured: list, *, raise_after_done: bool = False):
    async def run(task, stream):
        captured.append(task)
        stream.publish("message_delta", {"text": "ok"})
        stream.publish("done", {"terminal": True, "stop_reason": "ok"})
        if raise_after_done:
            raise RuntimeError("runner 失败")
        return {"ok": True}

    return run


def _ok_debate_result() -> dict:
    return {
        "report": {"verdict": "bullish", "thesis_digest": "d",
                   "meta": {"data_as_of": "2026-01-01"}},
        "debate": {"rounds": 1},
        "datapack": "data-pack",
        "raw_tool_results": [{"tool": "get_quote"}],
        "transcript": {"turns": []},
        "debate_metrics": {"rounds": 1},
    }


def test_load_debate_run_handles_missing_and_corrupt_metrics():
    assert _load_debate_run(None) is None
    run = _load_debate_run({"id": "r1", "debate_metrics_json": "{bad"})
    assert run["debate_metrics"] is None and run["id"] == "r1"
    run = _load_debate_run({"id": "r2", "debate_metrics_json": "[1, 2]"})
    assert run["debate_metrics"] is None
    run = _load_debate_run({"id": "r3", "debate_metrics_json": '{"rounds": 2}'})
    assert run["debate_metrics"] == {"rounds": 2}


def test_decision_history_returns_empty_for_unknown_symbol(tmp_path):
    app, _ = _make(tmp_path)
    with TestClient(app) as client:
        body = client.get("/api/decisions/600519").json()
        assert body["decisions"] == []
        assert body["disclaimer"]


def test_auto_mode_splits_advisor_and_chat_and_survives_critique_failure(
        tmp_path, monkeypatch):
    app, _ = _make(tmp_path)
    with TestClient(app) as client:
        ctx = app.state.ctx
        captured: list = []
        monkeypatch.setattr(ctx.react, "run", _failing_run(captured))

        def broken_critique(*args, **kwargs):
            raise RuntimeError("critique 损坏")

        monkeypatch.setattr(ctx.run_store, "latest_self_critique", broken_critique)
        r1 = client.post("/api/chat", json={"message": "帮我做风险等级测评", "mode": "auto"})
        r2 = client.post("/api/chat", json={"message": "今天天气", "mode": "auto"})
    assert r1.status_code == 200 and "event: done" in r1.text
    assert r2.status_code == 200 and "event: done" in r2.text
    assert [t.mode for t in captured] == ["advisor", "chat"]


def test_event_persist_failure_is_logged_not_fatal(tmp_path, monkeypatch):
    app, _ = _make(tmp_path)
    with TestClient(app) as client:
        ctx = app.state.ctx
        captured: list = []
        monkeypatch.setattr(ctx.react, "run", _failing_run(captured))

        def broken_append(*args, **kwargs):
            raise RuntimeError("db 坏了")

        monkeypatch.setattr(ctx.db, "append_event", broken_append)
        response = client.post("/api/chat", json={"message": "你好", "mode": "chat"})
        assert response.status_code == 200
        assert "event: done" in response.text


def test_runner_exception_after_done_is_logged(tmp_path, monkeypatch):
    app, _ = _make(tmp_path)
    with TestClient(app) as client:
        ctx = app.state.ctx
        captured: list = []
        monkeypatch.setattr(ctx.react, "run", _failing_run(captured, raise_after_done=True))
        response = client.post("/api/chat", json={"message": "你好", "mode": "chat"})
    assert response.status_code == 200
    assert "event: done" in response.text


def test_chat_ping_heartbeat_is_emitted_while_waiting(tmp_path, monkeypatch):
    app, settings = _make(tmp_path)
    settings.server.sse_heartbeat_seconds = 0.01
    with TestClient(app) as client:
        ctx = app.state.ctx

        async def slow_run(task, stream):
            await asyncio.sleep(0.05)
            stream.publish("done", {"terminal": True, "stop_reason": "ok"})
            return {"ok": True}

        monkeypatch.setattr(ctx.react, "run", slow_run)
        response = client.post("/api/chat", json={"message": "你好", "mode": "chat"})
    assert "event: ping" in response.text and "event: done" in response.text


def test_chat_stream_replay_only_tolerates_bad_last_event_id(tmp_path):
    app, _ = _make(tmp_path)
    with TestClient(app) as client:
        response = client.get(
            "/api/chat/stream?sid=bad-header&replay_only=true",
            headers={"Last-Event-ID": "not-a-number"})
    assert response.status_code == 200
    assert "event: ping" in response.text


async def test_chat_stream_tail_heartbeat_and_disconnect(tmp_path):
    app, settings = _make(tmp_path)
    settings.server.sse_heartbeat_seconds = 0
    endpoint = _endpoint(app, "/api/chat/stream", "GET")

    class IdleRequest:
        headers = {}

        async def is_disconnected(self):
            return False

    with TestClient(app):
        response = await endpoint(IdleRequest(), sid="tail-idle",
                                   last_event_id=0, replay_only=False)
        frames = [frame async for frame in response.body_iterator]
        # 心跳 21 次后主动结束（idle > 20）
        assert sum("event: ping" in frame for frame in frames) == 21

        class GoneRequest(IdleRequest):
            async def is_disconnected(self):
                return True

        response = await endpoint(GoneRequest(), sid="tail-gone",
                                   last_event_id=0, replay_only=False)
        assert [frame async for frame in response.body_iterator] == []


async def test_chat_generator_cancel_cancels_running_engine(tmp_path, monkeypatch):
    app, _ = _make(tmp_path)
    with TestClient(app):
        ctx = app.state.ctx

        async def hang(task, stream):
            await asyncio.sleep(30)

        monkeypatch.setattr(ctx.react, "run", hang)
        endpoint = _endpoint(app, "/api/chat", "POST")
        response = await endpoint(ChatRequest(
            message="你好", session_id="cancel-sid", mode="chat"))
        iterator = response.body_iterator
        pending = asyncio.create_task(iterator.__anext__())
        await asyncio.sleep(0.05)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        await iterator.aclose()


def test_summarize_success_short_history_and_failure_fallback(tmp_path, monkeypatch):
    app, settings = _make(tmp_path)
    settings.memory.summarize_trigger_tokens = 0
    settings.memory.keep_recent_rounds = 1
    with TestClient(app) as client:
        ctx = app.state.ctx
        captured: list = []
        monkeypatch.setattr(ctx.react, "run", _failing_run(captured))

        async def fake_simple(messages, *args, **kwargs):
            return json.dumps({"facts": ["600519 上涨"], "conclusions": ["持有"]},
                              ensure_ascii=False)

        monkeypatch.setattr(ctx.gateway, "simple", fake_simple)
        sid = ctx.sessions.create("长会话")["id"]
        for i in range(4):
            ctx.sessions.insert_message(sid, "user" if i % 2 == 0 else "assistant",
                                        f"消息{i} 600519")

        short_sid = ctx.sessions.create("短会话")["id"]
        ctx.sessions.insert_message(short_sid, "user", "只有一条")
        ctx.sessions.insert_message(short_sid, "assistant", "回复")

        r1 = client.post("/api/chat", json={
            "message": "继续", "session_id": sid, "mode": "chat"})
        r2 = client.post("/api/chat", json={
            "message": "继续", "session_id": short_sid, "mode": "chat"})
        assert r1.status_code == 200 and r2.status_code == 200

        assert captured[0].history[0]["role"] == "system"
        assert "会话摘要" in captured[0].history[0]["content"]
        assert len(captured[1].history) == 2

        async def broken_simple(*args, **kwargs):
            raise RuntimeError("摘要模型不可用")

        monkeypatch.setattr(ctx.gateway, "simple", broken_simple)
        captured.clear()
        r3 = client.post("/api/chat", json={
            "message": "继续", "session_id": sid, "mode": "chat"})
        assert r3.status_code == 200 and "event: done" in r3.text
        assert len(captured[0].history) == 6  # 含上一轮的 user/assistant 落库
        assert all(m["role"] != "system" for m in captured[0].history)


def test_debate_guarded_failure_emits_terminal_error(tmp_path, monkeypatch):
    app, _ = _make(tmp_path)
    with TestClient(app) as client:
        ctx = app.state.ctx

        async def broken_debate(*args, **kwargs):
            raise RuntimeError("辩论崩了")

        monkeypatch.setattr(ctx.debate, "run", broken_debate)
        response = client.post("/api/chat", json={
            "message": "600519 值得买吗", "mode": "debate"})
    assert response.status_code == 200
    assert "event: error" in response.text
    assert "DEBATE_ERROR" in response.text
    assert "debate_error" in response.text


def test_debate_persist_and_decision_failure_are_contained(tmp_path, monkeypatch):
    app, _ = _make(tmp_path)
    import backend.engine.committee as committee

    with TestClient(app) as client:
        ctx = app.state.ctx

        async def fake_debate(*args, **kwargs):
            return _ok_debate_result()

        def broken_persist(*args, **kwargs):
            raise RuntimeError("审计落库失败")

        def broken_save(*args, **kwargs):
            raise RuntimeError("决策落库失败")

        monkeypatch.setattr(ctx.debate, "run", fake_debate)
        monkeypatch.setattr(committee, "persist_audit", broken_persist)
        monkeypatch.setattr(ctx.decisions, "save_decision", broken_save)
        response = client.post("/api/chat", json={
            "message": "600519 值得买吗", "mode": "debate"})
    assert response.status_code == 200
    assert "event: done" in response.text
    assert "debate_answer" in response.text


def test_debate_detail_with_corrupt_metrics_and_missing_run(tmp_path):
    app, _ = _make(tmp_path)
    with TestClient(app) as client:
        ctx = app.state.ctx
        assert client.get("/api/debate/absent").status_code == 404
        ctx.db.execute(
            "INSERT INTO debate_runs(id, symbol, as_of, context_id, status, verdict,"
            " datapack, created_at) VALUES(?,?,?,?,?,?,?,?)",
            ("run-bad-metrics", "600519", "", "ctx", "ok", "bullish", "", "2026-01-01"))
        ctx.db.execute(
            "UPDATE debate_runs SET debate_metrics_json=? WHERE id=?",
            ("{broken", "run-bad-metrics"))
        body = client.get("/api/debate/run-bad-metrics").json()
    assert body["run"]["debate_metrics"] is None
    assert body["debate_metrics"] is None


def test_debate_resume_requires_checkpoint_and_runs(tmp_path, monkeypatch):
    app, _ = _make(tmp_path)
    with TestClient(app) as client:
        ctx = app.state.ctx
        ctx.db.execute(
            "INSERT INTO debate_runs(id, symbol, as_of, context_id, status, verdict,"
            " datapack, created_at) VALUES(?,?,?,?,?,?,?,?)",
            ("run-no-pack", "600519", "", "ctx", "ok", "bullish", "", "2026-01-01"))
        empty = client.post("/api/debate/run-no-pack/resume", json={})
        assert empty.status_code == 409
        assert "DataPack" in empty.json()["detail"]

        ctx.db.execute(
            "INSERT INTO debate_runs(id, symbol, as_of, context_id, status, verdict,"
            " datapack, created_at) VALUES(?,?,?,?,?,?,?,?)",
            ("run-ckpt", "600519", "", "ctx", "ok", "bullish", "checkpoint-pack",
             "2026-01-01"))
        seen: dict = {}

        async def fake_debate(sid, symbols, question, stream, **kwargs):
            seen.update({"sid": sid, "symbols": symbols, "question": question,
                         **kwargs})
            result = _ok_debate_result()
            result["transcript"] = None
            result["report"] = {}
            return result

        monkeypatch.setattr(ctx.debate, "run", fake_debate)
        response = client.post("/api/debate/run-ckpt/resume",
                               json={"session_id": "resume-sid"})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True and body["resumed"] is True
    assert seen["sid"] == "resume-sid"
    assert seen["symbols"] == ["600519"]
    assert seen["resume_datapack"] == "checkpoint-pack"
