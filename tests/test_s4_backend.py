"""S4 后端：会话检查点 / 取消 / 事件预算 / 草稿 / 作业 / 冷启动字段 / 缓存 / 连接池。"""

from __future__ import annotations

import asyncio
import io
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field

from backend.analysis.service import AnalysisService
from backend.app import create_app
from backend.datasets.service import DatasetService
from backend.db import Database
from backend.engine.events import SessionStream
from backend.engine.gateway import LLMGateway, LLMResult, ToolCall
from backend.engine.react import ChatTask, ReActEngine
from backend.engine.research_jobs import ResearchJobManager
from backend.engine.run_state import RunBudget
from backend.governance.ledger import Ledger
from backend.memory.research_sessions import ResearchSessionStore
from backend.reports.drafts import DraftConflictError, ReportDraftStore
from backend.tools.registry import ToolRegistry, ToolSpec
from scripts.verify_capability_matrix import hermetic_settings

CSV = "date,region,amount\n2026-01-01,North,100.5\n2026-01-02,South,200\n2026-01-03,North,50\n"


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(...)


class _GW:
    def __init__(self, script):
        self.script = list(script)
        self.calls = 0

    async def chat(self, messages, tools=None, tier="primary", **kwargs):
        self.calls += 1
        step = self.script.pop(0) if self.script else {"text": "完成"}
        tcs = [ToolCall(id=f"t{i}", name=n, arguments=json.dumps(a, ensure_ascii=False))
               for i, (n, a) in enumerate(step.get("tool_calls", []))]
        return LLMResult(text=step.get("text", ""), tool_calls=tcs,
                         usage_in=5, usage_out=3, cost_cents=1,
                         model="fake", tier=tier)


class _Mgr:
    async def create(self, *args, **kwargs):
        raise RuntimeError("unused")

    async def wait(self, *args, **kwargs):
        return {}


def _registry(result: dict) -> ToolRegistry:
    reg = ToolRegistry()

    async def handler(symbol):
        return dict(result)

    reg.register(ToolSpec("get_quote", "q", _P, handler, parallel_safe=True))
    return reg


def _engine(gateway, registry=None, **kwargs) -> ReActEngine:
    return ReActEngine(gateway, registry or _registry({"result_hash": "h1"}),
                       _Mgr(), plan_enabled=False, self_critique_enabled=False,
                       **kwargs)


# ---------- S4-T01 ResearchSessionStore ----------

async def test_research_session_store_debounce_flush_and_reload(tmp_path):
    db = Database(tmp_path / "sessions.db")
    store = ResearchSessionStore(db, debounce_seconds=5.0)
    store.create("s1", "600519 值得买吗")
    store.append("s1", {"type": "round", "round": 1})
    store.append("s1", {"type": "tool", "name": "get_quote"})
    store.save_checkpoint("s1", {"next_round": 2, "messages": [{"role": "user"}]})
    # 防抖期内数据库尚未写入步骤
    assert store.get("s1")["steps"] == []
    store.flush()
    loaded = store.load_last_session("600519 值得买吗")
    assert loaded["session_id"] == "s1"
    assert [step["type"] for step in loaded["steps"]] == ["round", "tool"]
    assert loaded["checkpoint"]["next_round"] == 2
    # 另一个 DB 实例（模拟进程重启）按问题哈希读回完整步序列
    reloaded = ResearchSessionStore(Database(tmp_path / "sessions.db"))
    assert reloaded.load_last_session("600519 值得买吗")["steps"] == loaded["steps"]


# ---------- S4-T02 ReAct 检查点续跑 ----------

async def test_react_checkpoint_resume_after_interruption(tmp_path):
    db = Database(tmp_path / "react.db")
    store = ResearchSessionStore(db, debounce_seconds=0.0)
    gw1 = _GW([
        {"tool_calls": [("get_quote", {"symbol": "600519"})]},
        {"text": "不应在中断前完成"},
    ])
    original_chat = gw1.chat

    async def failing_second_call(messages, tools=None, tier="primary", **kwargs):
        if gw1.calls >= 1:
            raise RuntimeError("模拟进程中断")
        return await original_chat(messages, tools, tier, **kwargs)

    gw1.chat = failing_second_call
    engine1 = _engine(gw1, research_store=store)
    stream1 = SessionStream("s1")
    first = await engine1.run(ChatTask("s1", "600519 值得买吗"), stream1)
    assert first["stop_reason"] in ("internal_error", "llm_error")
    assert store.get("s1")["status"] == "interrupted"
    assert store.load_last_session(session_id="s1")["checkpoint"]["next_round"] == 2

    gw2 = _GW([{"text": "续跑最终回答"}])
    engine2 = _engine(gw2, research_store=store)
    second = await engine2.run(ChatTask("s1", "600519 值得买吗"), SessionStream("s1"))
    assert second["stop_reason"] == "answer"
    assert second["final_text"] == "续跑最终回答"
    assert gw2.calls == 1  # 没有重复第 1 轮
    assert store.get("s1")["status"] == "completed"
    # 续跑带回了检查点中的工具观察消息
    checkpoint_msgs = store.load_last_session(session_id="s1")["checkpoint"]["messages"]
    assert any(message.get("role") == "tool" for message in checkpoint_msgs)


# ---------- S4-T14 / T11 / S4-T05 cancel ----------

async def test_evidence_budget_stops_two_idle_rounds_and_on_round_fires():
    reg = _registry({"value": 1})  # 重复同参数调用只有一次新证据，随后连续空转
    gw = _GW([
        {"tool_calls": [("get_quote", {"symbol": "600519"})]},
        {"tool_calls": [("get_quote", {"symbol": "600519"})]},
        {"tool_calls": [("get_quote", {"symbol": "600519"})]},
        {"text": "不应到达"},
    ])
    rounds: list[int] = []
    engine = _engine(gw, reg, on_round=lambda info: rounds.append(info["round"]))
    done = await engine.run(ChatTask("s", "q"), SessionStream("s"))
    assert done["stop_reason"] == "no_new_evidence"
    assert done["evidence_stats"]["rounds"] == 3
    assert done["evidence_stats"]["empty_rounds"] == 2
    assert done["evidence_stats"]["empty_rate"] == pytest.approx(2 / 3, abs=1e-3)
    assert rounds == [1, 2, 3]

    # 有新增证据的正常剧本不被打断
    gw2 = _GW([
        {"tool_calls": [("get_quote", {"symbol": "600519"})]},
        {"text": "正常回答"},
    ])
    engine2 = _engine(gw2, _registry({"ok": True, "result_hash": "h1"}))
    normal = await engine2.run(ChatTask("s2", "q"), SessionStream("s2"))
    assert normal["stop_reason"] == "answer"
    assert normal["evidence_stats"]["evidence_count"] == 1
    assert normal["evidence_stats"]["empty_rate"] == 0.0


async def test_budget_cancel_token_stops_at_next_round():
    budget = RunBudget(max_rounds=4)
    gw = _GW([
        {"tool_calls": [("get_quote", {"symbol": "600519"})]},
        {"text": "不应到达"},
    ])

    def on_round(info):
        if info["round"] == 1:
            budget.cancel()

    engine = _engine(gw, budget=budget, on_round=on_round)
    done = await engine.run(ChatTask("s", "q"), SessionStream("s"))
    assert done["stop_reason"] == "cancelled"
    assert gw.calls == 1


# ---------- S4-T03 report drafts + expected_revision ----------

def test_report_draft_store_and_api_conflict(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    app = create_app(settings)
    with TestClient(app) as client:
        initial = client.get("/api/report-drafts/data").json()
        assert initial["revision"] == 0 and initial["blocks"] == []
        created = client.put("/api/report-drafts/data", json={
            "title": "草稿1", "blocks": [{"type": "text", "text": "x"}],
            "expected_revision": 0}).json()
        assert created["revision"] == 1 and created["title"] == "草稿1"
        conflict = client.put("/api/report-drafts/data", json={
            "title": "并发覆盖", "blocks": [], "expected_revision": 0})
        assert conflict.status_code == 409
        assert conflict.json()["detail"]["code"] == "revision_conflict"
        assert conflict.json()["detail"]["current_revision"] == 1
        still = client.get("/api/report-drafts/data").json()
        assert still["title"] == "草稿1" and still["revision"] == 1
        updated = client.put("/api/report-drafts/data", json={
            "title": "草稿2", "blocks": [], "expected_revision": 1}).json()
        assert updated["revision"] == 2
    store = ReportDraftStore(settings.db_path)
    with pytest.raises(DraftConflictError):
        store.save("data", title="x", blocks=[], expected_revision=99)


# ---------- S4-T05/T06 Research jobs ----------

async def test_research_job_events_masked_and_ledger_verified(tmp_path):
    db = Database(tmp_path / "jobs.db")
    manager = ResearchJobManager(db)

    class FakeEngine:
        async def run(self, task, stream):
            stream.publish("run_state", {"run_id": "r", "state": "planning", "rounds": 1})
            stream.publish("thinking_delta", {"text": "调用密钥 sk-abcdef1234567890"})
            stream.publish("tool_call", {"id": "t1", "name": "get_quote",
                                         "status": "success", "ms": 12})
            stream.publish("done", {"rounds": 1, "stop_reason": "answer",
                                    "usage": {"tokens_in": 10, "tokens_out": 5},
                                    "cost_breakdown": {"total_cents": 7}})
            return {"stop_reason": "answer", "rounds": 1,
                    "usage": {"tokens_in": 10, "tokens_out": 5},
                    "cost_breakdown": {"total_cents": 7}}

    job = manager.create_job(FakeEngine(), "测试问题")
    await job.task
    assert job.status == "completed"
    types = [event["type"] for event in job.events]
    assert types[:2] == ["round", "round"]
    assert "thought" in types and "tool" in types and types[-1] == "done"
    thought = next(e for e in job.events if e["type"] == "thought")
    assert "sk-abcdef" not in thought["text"]
    tool = next(e for e in job.events if e["type"] == "tool")
    assert tool["name"] == "get_quote" and tool["ms"] == 12
    done = job.events[-1]
    assert done["cost_cents"] == 7 and done["stop_reason"] == "answer"
    ledger = Ledger(db)
    assert ledger.verify()["ok"] is True
    entries = [row for row in ledger.entries() if row["ref_id"] == job.job_id]
    assert len(entries) == 2


def test_research_job_api_create_events_and_cancel(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    app = create_app(settings)
    with TestClient(app) as client:
        ctx = app.state.ctx

        async def fake_run(task, stream):
            stream.publish("done", {"rounds": 1, "stop_reason": "answer",
                                    "usage": {"tokens_in": 1, "tokens_out": 1},
                                    "cost_breakdown": {"total_cents": 1}})
            return {"stop_reason": "answer", "rounds": 1}

        ctx.react.run = fake_run
        created = client.post("/api/researchjobs", json={"question": "查一下 600519"})
        assert created.status_code == 200
        job_id = created.json()["job_id"]
        events = client.get(f"/api/researchjobs/{job_id}/events")
        assert events.status_code == 200
        assert "event: done" in events.text
        cancelled = client.delete(f"/api/researchjobs/{job_id}")
        assert cancelled.status_code == 200 and cancelled.json()["ok"] is True
        assert client.delete("/api/researchjobs/job_missing").status_code == 404
        assert client.post("/api/researchjobs", json={"question": ""}).status_code == 422


# ---------- S4-T08 / T10 / T13 health ----------

def test_health_exposes_stage_ready_memory_and_pool(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    app = create_app(settings)
    with TestClient(app) as client:
        body = client.get("/api/health").json()
    assert body["stage"] == "S4"
    assert body["ready"] == {"demo": True, "analysis": True, "agent": True}
    assert [item["stage"] for item in body["startup_stages"]] == ["S0", "S1", "S2", "S3", "S4"]
    assert body["startup_stages"][2]["text"] == "演示数据就绪"
    assert body["memory"]["android_peak_target_mb"] == 300
    assert body["memory"]["rss_mb"] == "not_available" or body["memory"]["rss_mb"] > 0
    assert body["llm_pool"]["max_concurrency"] == 2


async def test_llm_gateway_pool_limits_concurrency_to_two():
    settings = hermetic_settings(".")
    gateway = LLMGateway(settings, object(), "", "")
    active = 0
    peak = 0

    async def fake_chat_impl(messages, tools=None, tier="primary", **kwargs):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.05)
        active -= 1
        return LLMResult(text="ok", model="fake", tier=tier)

    gateway._chat_impl = fake_chat_impl
    results = await asyncio.gather(*[
        gateway.chat([{"role": "user", "content": str(i)}]) for i in range(5)])
    assert all(item.text == "ok" for item in results)
    assert peak == 2
    stats = gateway.pool_stats()
    assert stats["max_concurrency"] == 2 and stats["peak"] == 2 and stats["calls"] == 5


# ---------- S4-T12 cache ----------

async def test_dataset_profile_and_analysis_run_cache_by_snapshot(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    datasets = DatasetService(Database(settings.db_path), settings)
    payload = datasets.import_upload(io.BytesIO(CSV.encode("utf-8")), "sales.csv")
    dataset_id = payload["dataset_id"]
    first = datasets.profile(dataset_id)
    second = datasets.profile(dataset_id)
    assert first["sha256"] == second["sha256"]
    assert "cached" not in first and second.get("cached") is True
    assert datasets.profile_cache_hits == 1

    analysis = AnalysisService(datasets, settings)
    run1 = analysis.run("describe", dataset_id, {})
    run2 = analysis.run("describe", dataset_id, {})
    assert run1["result_hash"] == run2["result_hash"]
    assert run2.get("cached") is True
    assert analysis.cache_hits == 1 and analysis.cache_misses == 1

    # 数据集新版本 → sha 变化 → 缓存失效
    datasets.import_upload(
        io.BytesIO((CSV + "2026-01-04,West,9\n").encode("utf-8")), "sales.csv")
    run3 = analysis.run("describe", dataset_id, {})
    assert run3["dataset"]["version"] == 2
    assert not run3.get("cached")
    assert analysis.cache_hits == 1
    assert datasets.profile(dataset_id)["version"] == 2
