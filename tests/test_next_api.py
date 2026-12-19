"""T09/T11/T19/T12 集成：归因 API、目标规划、辩论质量标记与 Tushare 密钥。"""

from __future__ import annotations

import copy
import json

import pytest
from fastapi.testclient import TestClient

import backend.app as app_module
from backend.app import create_app
from backend.config import Settings
from backend.engine.debate import DebateOrchestrator
from backend.engine.gateway import LLMResult
from backend.tools.registry import ToolRegistry

TOKEN = "tushare-secret-for-test"


def _settings(tmp_path) -> Settings:
    settings = Settings(db_path=str(tmp_path / "next.db"))
    settings.app.demo_mode = True
    settings.catalog.dir = str(tmp_path / "catalog")
    settings.datasets.dir = str(tmp_path / "datasets")
    settings.datasets.workspace_dir = str(tmp_path / "workspaces")
    settings.reports.dir = str(tmp_path / "reports")
    settings.sandbox.dir = str(tmp_path / "sandbox")
    return settings


@pytest.fixture()
def api(tmp_path, monkeypatch):
    """启动真实 app，但确保模型密钥为空且不会发起模型请求。"""
    monkeypatch.setattr(app_module, "load_key", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(app_module, "missing_required_keys", lambda *_args, **_kwargs: [])
    settings = _settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, app.state.ctx


def _save_attribution(ctx, symbol: str, category: str, returned: float,
                      verdict: str = "bullish") -> int:
    decision_id = ctx.decisions.save_decision(
        symbol, verdict, "测试论点", {"datapack": "DATA_AS_OF: 2026-12-01"},
        "2026-12-01", horizon_days=5)
    ctx.db.execute(
        "UPDATE decisions SET settled=?, settled_at='2026-12-08' WHERE id=?",
        (returned, decision_id))
    from backend.memory.attribution import AttributionStore

    AttributionStore(ctx.db).save(
        decision_id, symbol=symbol, category=category,
        evidence=f"{category} 的可核验证据", lesson="下次复核数据时点",
        status="attributed", actual_return=returned,
        data_as_of="2026-12-01", horizon_days=5)
    return decision_id


def test_attribution_stats_empty_and_populated(api):
    client, ctx = api
    empty = client.get("/api/memory/attribution_stats")
    assert empty.status_code == 200, empty.text
    data = empty.json()
    assert data["total"] == data["count"] == 0
    assert data["items"] == []
    assert data["by_category"] == {
        "DATA_STALE": 0, "DEBATE_BIAS": 0, "FORMULA_MISFIT": 0, "UNKNOWN": 0}
    assert data["accuracy"] is None
    assert data["accuracy_sample_count"] == 0
    assert data["accuracy_status"] == "unavailable_without_human_labels"
    assert data["disclaimer"]

    first = _save_attribution(ctx, "600519", "DATA_STALE", -0.04)
    _save_attribution(ctx, "000001", "DEBATE_BIAS", 0.02, verdict="bearish")
    response = client.get("/api/memory/attribution_stats", params={
        "symbol": "600519", "status": "attributed", "limit": 1, "offset": 0,
        "decision_id": first, "from": "2026-12-01", "to": "2026-12-31"})
    assert response.status_code == 200, response.text
    filtered = response.json()
    assert filtered["total"] == 1 and len(filtered["items"]) == 1
    assert filtered["items"][0]["decision_id"] == first
    assert filtered["DATA_STALE"] == 1
    assert filtered["by_symbol"] == {"600519": 1}
    assert filtered["accuracy"] is None

    bad = client.get("/api/memory/attribution_stats", params={"category": "BAD"})
    assert bad.status_code == 400
    detail = bad.json()["detail"]
    assert detail["code"] == "INVALID_ATTRIBUTION_FILTER"
    assert detail["message"] and detail["hint"]


def test_goal_plan_success_and_400_contract(api):
    client, _ = api
    payload = {
        "goal_type": "home_purchase", "target_amount": 3000, "years": 2,
        "initial_principal": 1000, "periodic_contribution": 100,
        "contribution_frequency": "monthly", "risk_level": "R2",
        "expected_return": 0, "volatility": 0, "seed": 7, "n_simulations": 64,
    }
    response = client.post("/api/advisor/goal", json=payload)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["ok"] is True and data["plan"]["goal_type"] == "home_purchase"
    assert data["goal_type"] == "home_purchase"
    assert data["success_probability"] == 1.0
    assert data["p50"] == pytest.approx(3400)
    assert data["assumptions"]["seed"] == 7
    assert data["disclaimer"]

    domain = client.post("/api/advisor/goal", json={**payload, "target_amount": 0})
    assert domain.status_code == 400
    detail = domain.json()["detail"]
    assert detail["code"] == "INVALID_GOAL_PARAMETERS"
    assert "target_amount" in detail["message"] and detail["hint"]

    for bad_payload in (
        {**payload, "years": "two"},
        {**payload, "years": 2.5},
        {**payload, "target_amount": "not-a-number"},
        {key: value for key, value in payload.items() if key != "goal_type"},
        {**payload, "unknown": 1},
        ["not", "an", "object"],
    ):
        invalid = client.post("/api/advisor/goal", json=bad_payload)
        assert invalid.status_code == 400, invalid.text
        detail = invalid.json()["detail"]
        assert detail["code"] == "INVALID_GOAL_REQUEST"
        assert detail["message"] and detail["hint"]


class _DebateGateway:
    """无密钥剧本：分析师/风控/CIO 走 chat，多空合并走 simple。"""

    def __init__(self):
        self.simple_calls = 0

    async def chat(self, messages, tools=None, tier="primary", *, session_id="",
                   role="chat", **kwargs):
        if role == "debate:analyst":
            text = "DATA_AS_OF: 2026-12-01\n[1] 行情证据"
        elif role == "debate:risk":
            text = json.dumps({"supported": [1], "unsupported": [], "concerns": []})
        else:
            text = "综合现有证据，维持谨慎。"
        return LLMResult(text=text, model="fake", tier=tier)

    async def simple(self, messages, tier="economy", **kwargs):
        self.simple_calls += 1
        return json.dumps({"bull": ["看多论据"], "bear": ["看空论据"]},
                          ensure_ascii=False)


def _done_event(response_text: str) -> dict:
    for block in response_text.split("\n\n"):
        if "event: done" not in block:
            continue
        data_lines = [line[6:] for line in block.splitlines()
                      if line.startswith("data: ")]
        assert data_lines
        return json.loads("\n".join(data_lines))
    raise AssertionError(f"缺少 done 事件: {response_text[-1000:]}")


async def test_low_score_debate_is_flagged_not_forced_or_extended(api):
    client, ctx = api
    gateway = _DebateGateway()
    ctx.debate = DebateOrchestrator(
        gateway, ToolRegistry(), debate_rounds=1, score_threshold=0.5)

    response = client.post("/api/chat", json={
        "message": "600519 值得买吗", "session_id": "debate-next-api",
        "mode": "debate"})
    assert response.status_code == 200, response.text
    done = _done_event(response.text)
    metrics = done["debate_metrics"]
    assert metrics["debate_score"] < 0.5
    assert metrics["low_score"] is True
    assert metrics["needs_extra_round"] is True
    assert metrics["extra_round_applied"] is False
    assert metrics["extra_round_policy"] == "flag_only"
    assert metrics["confidence_penalty"] > 0
    assert done["needs_extra_round"] is True
    assert done["verification_note"] == "未充分交锋，置信度下调"
    assert gateway.simple_calls == 1  # 没有自动追加一轮

    run_id = done["debate_run_id"]
    row = ctx.db.query_one(
        "SELECT status, debate_metrics_json FROM debate_runs WHERE id=?", (run_id,))
    assert row["status"] == "review"
    stored = json.loads(row["debate_metrics_json"])
    assert stored["debate_score"] == metrics["debate_score"]
    assert stored["verification_note"] == "未充分交锋，置信度下调"
    sections = ctx.db.query(
        "SELECT role, round, raw_text, change_reason FROM debate_sections"
        " WHERE run_id=? ORDER BY role, round", (run_id,)) \
        if "change_reason" in {
            col["name"] for col in ctx.db.query("PRAGMA table_info(debate_sections)")
        } else ctx.db.query(
        "SELECT role, round, raw_text FROM debate_sections WHERE run_id=?", (run_id,))
    assert not any(s["role"] in ("bull", "bear") and s["round"] >= 2
                   for s in sections)
    assert all(not s.get("change_reason") for s in sections)

    detail = client.get(f"/api/debate/{run_id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["debate_metrics"]["debate_score"] == metrics["debate_score"]
    assert detail.json()["run"]["debate_metrics"]["verification_note"] == \
        "未充分交锋，置信度下调"
    assert client.get("/api/debate/missing-run").status_code == 404


def test_debate_threshold_is_strictly_below_half():
    orch = DebateOrchestrator(_DebateGateway(), ToolRegistry(), score_threshold=0.5)
    assert orch.score_threshold == 0.5
    assert not (orch.score_threshold > 0.5)
    assert orch.score_threshold > 0.499999


async def test_low_score_does_not_mutate_source_transcript():
    from backend.engine.committee import CommitteeTranscript

    orch = DebateOrchestrator(_DebateGateway(), ToolRegistry(), debate_rounds=1)
    original_to_audit = CommitteeTranscript.to_audit_dict
    captured = {}

    def capture(self):
        audit = original_to_audit(self)
        captured["object"] = self
        captured["audit"] = copy.deepcopy(audit)
        return audit

    CommitteeTranscript.to_audit_dict = capture
    try:
        result = await orch.run("direct", ["600519"], "q")
    finally:
        CommitteeTranscript.to_audit_dict = original_to_audit
    source = captured["audit"]
    assert result["debate_metrics"]["low_score"] is True
    assert result["debate"]["verification_note"] == "未充分交锋，置信度下调"
    assert result["transcript"] == source
    assert result["verification_required"] is True


def test_tushare_env_token_reaches_provider_without_api_echo(tmp_path, monkeypatch):
    monkeypatch.setenv("FINAGENT_TUSHARE_TOKEN", TOKEN)
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
    settings = _settings(tmp_path)
    settings.app.demo_mode = False
    app = create_app(settings)
    ctx = app.state.ctx
    assert ctx.data_provider.tushare.available is True
    assert ctx.data_provider.tushare._token == TOKEN

    # 不进入 lifespan，避免任何网络刷新；密钥状态接口仍可直接 TestClient 请求。
    client = TestClient(app)
    response = client.get("/api/settings/keys")
    assert response.status_code == 200
    assert TOKEN not in response.text
    statuses = {item["name"]: item for item in response.json()["keys"]}
    assert statuses["tushare_token"]["source"] == "environment"
    assert response.json()["optional_keys"][0]["name"] == "tushare_token"


def test_tushare_settings_and_encrypted_store_are_supported(tmp_path, monkeypatch):
    monkeypatch.delenv("FINAGENT_TUSHARE_TOKEN", raising=False)
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
    settings = _settings(tmp_path)
    settings.app.demo_mode = False
    settings.data.tushare_token = TOKEN
    ctx = create_app(settings).state.ctx
    assert ctx.data_provider.tushare._token == TOKEN
    client = TestClient(create_app(settings))
    saved = client.post("/api/settings/keys", json={"tushare_token": TOKEN})
    assert saved.status_code == 200, saved.text
    assert saved.json()["saved"] == ["tushare_token"]
    assert saved.json()["optional_keys"][0]["encrypted_stored"] is True
    assert TOKEN not in saved.text

    other = "encrypted-tushare-token"
    ctx.secret_store.set_secret("tushare_token", other)
    monkeypatch.setattr("backend.security.keyring_loader._read_dotenv", lambda _key: "")
    monkeypatch.setattr("keyring.get_password", lambda *_args, **_kwargs: "")
    reloaded_settings = _settings(tmp_path)
    reloaded_settings.app.demo_mode = False
    reloaded = create_app(reloaded_settings).state.ctx
    assert reloaded.data_provider.tushare._token == other

def test_source_grade_guide_injected_into_debate_prompt():
    from backend.engine.debate import DebateOrchestrator

    raw = [{"tool": "search_news", "result": {"news": [
        {"title": "证监会公告", "grade": "L1"},
        {"title": "自媒体传闻", "grade": "L4"},
    ]}}]
    guide = DebateOrchestrator._source_grade_guide(raw)
    assert "L1 官方公告" in guide and "L4 自媒体" in guide
    assert "信源较弱" in guide and "'L1': 1" in guide

    async def fake_simple(messages, tier, **kwargs):
        captured.append(messages[-1]["content"])
        return "多方论据"

    captured = []
    orch = object.__new__(DebateOrchestrator)
    orch.gw = type("GW", (), {"simple": staticmethod(fake_simple)})()
    import asyncio
    text = asyncio.run(orch._debate_text("s", "datapack", "", "bull", guide))
    assert text == "多方论据"
    assert "信源权威度使用规则" in captured[0] and "L4" in captured[0]


# ---------- I-6：同标的归因记忆注入辩论角色 prompt ----------

HISTORY_TEXT = ("【同标的 T+N 归因记忆（仅引用已发生决策）】\n"
                "- 2026-12-01 判断 bullish，T+N -4.00%，归因 DATA_STALE，"
                "改进: 下次复核数据时点")


class _RecordingDebateGateway:
    """无密钥剧本网关：按角色记录收到的全部 prompt 文本。"""

    def __init__(self):
        self.prompts: dict[str, list[str]] = {}

    def _record(self, role: str, messages) -> None:
        text = "\n".join(str(m.get("content") or "") for m in messages)
        self.prompts.setdefault(role, []).append(text)

    async def chat(self, messages, tools=None, tier="primary", *, session_id="",
                   role="chat", **kwargs):
        self._record(role, messages)
        if role == "debate:analyst":
            text = "DATA_AS_OF: 2026-12-01\n[1] 行情证据"
        elif role == "debate:risk":
            text = json.dumps({"supported": [1], "unsupported": [], "concerns": []})
        else:
            text = "综合现有证据，维持谨慎。"
        return LLMResult(text=text, model="fake", tier=tier)

    async def simple(self, messages, tier="economy", **kwargs):
        self._record(str(kwargs.get("role") or "simple"), messages)
        return json.dumps([{"claim": "论据", "cites": [1], "strength": "medium"}],
                          ensure_ascii=False)


async def test_history_block_enters_every_debate_role_prompt():
    gateway = _RecordingDebateGateway()
    orch = DebateOrchestrator(gateway, ToolRegistry(), debate_rounds=2)
    out = await orch.run("hist", ["600519"], "600519 值得买吗",
                         history_block=HISTORY_TEXT)
    assert out["ok"] is True
    for role in ("debate:analyst", "debate:bull", "debate:bear",
                 "debate:risk", "debate:synthesis"):
        prompts = gateway.prompts.get(role) or []
        assert prompts, role
        assert any("同标的历史归因记忆" in p for p in prompts), role
        assert any(HISTORY_TEXT in p for p in prompts), role


async def test_no_history_block_keeps_role_prompts_without_section():
    gateway = _RecordingDebateGateway()
    orch = DebateOrchestrator(gateway, ToolRegistry(), debate_rounds=2)
    await orch.run("nohist", ["600519"], "600519 值得买吗")
    assert gateway.prompts
    for role, prompts in gateway.prompts.items():
        assert all("同标的历史归因记忆" not in p for p in prompts), role


async def test_debate_api_injects_same_symbol_attribution_history(api):
    client, ctx = api
    # S3-T03：只有经 LessonsStore 验证的教训才进入 prompt（单样本归因不直注）
    from backend.memory.lessons import LessonsStore

    decision_id = ctx.decisions.save_decision(
        "600519", "bullish", "看好", {"datapack": "p"}, "2026-12-01", horizon_days=5)
    ctx.db.execute("UPDATE decisions SET settled=0.02, settled_at=?, reflection=? WHERE id=?",
                   ("2026-12-06 10:00:00", "复核数据时点", decision_id))
    lessons = LessonsStore(ctx.db)
    lesson = lessons.record("DATA_STALE 下次复核数据时点", [decision_id],
                            "下次复核数据时点", symbol="600519")
    lessons.validate(lesson["id"], min_samples=1, min_symbols=1, min_months=1,
                     threshold=0.5)
    gateway = _RecordingDebateGateway()
    ctx.debate = DebateOrchestrator(gateway, ToolRegistry(), debate_rounds=1)

    response = client.post("/api/chat", json={
        "message": "600519 值得买吗", "session_id": "debate-history",
        "mode": "debate"})
    assert response.status_code == 200, response.text
    assert _done_event(response.text)["stop_reason"] == "debate_answer"

    merged = gateway.prompts.get("debate:merged") or []
    assert merged
    assert any("同标的历史归因记忆" in p for p in merged)
    assert any("DATA_STALE" in p and "下次复核数据时点" in p for p in merged)


async def test_debate_api_without_same_symbol_history_has_no_section(api):
    client, ctx = api
    _save_attribution(ctx, "600519", "DATA_STALE", -0.04)
    gateway = _RecordingDebateGateway()
    ctx.debate = DebateOrchestrator(gateway, ToolRegistry(), debate_rounds=1)

    response = client.post("/api/chat", json={
        "message": "000001 值得买吗", "session_id": "debate-no-history",
        "mode": "debate"})
    assert response.status_code == 200, response.text
    assert _done_event(response.text)["stop_reason"] == "debate_answer"

    assert gateway.prompts
    for role, prompts in gateway.prompts.items():
        assert all("同标的历史归因记忆" not in p for p in prompts), role
