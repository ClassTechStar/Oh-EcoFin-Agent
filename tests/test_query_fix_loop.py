"""SQL 修正回路（深度优化方案 §1 #16 / §11）：规则先、AI 后、确认 diff 才执行。

覆盖：规则校验（表白名单 / DDL 拒绝 / 行数上限）、AI 修正一次、unified diff、接口只出候选不执行。
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.query.fixer import (
    build_fix_messages,
    parse_sql_json,
    referenced_tables,
    rule_check,
    suggest_sql,
    unified_diff,
)
from scripts.verify_capability_matrix import hermetic_settings

TABLES = {"orders": {"manifest": {"rows": 100, "schema_json": {"amount": "DOUBLE"}}},
          "users": {"manifest": {"rows": 10, "schema_json": {"id": "BIGINT"}}}}


def test_referenced_tables_extracts_from_and_join():
    sql = 'SELECT * FROM "orders" o JOIN users u ON o.uid = u.id'
    assert referenced_tables(sql) == ["orders", "users"]


def test_rule_check_passes_a_clean_read_only_query():
    assert rule_check("SELECT * FROM orders LIMIT 10", TABLES, max_rows=1000) == []
    assert rule_check("WITH t AS (SELECT * FROM orders) SELECT * FROM t", TABLES) == []


def test_rule_check_blocks_ddl_and_unknown_tables():
    assert any("blocked" in p or "只允许" in p for p in
               rule_check("DROP TABLE orders", TABLES))
    problems = rule_check("SELECT * FROM secret_table", TABLES)
    assert any("白名单" in p for p in problems)


def test_rule_check_rejects_limit_over_the_cap():
    problems = rule_check("SELECT * FROM orders LIMIT 50000", TABLES, max_rows=1000)
    assert any("行数上限" in p for p in problems)


def test_prompt_carries_tables_previous_sql_and_error():
    messages = build_fix_messages("看看最大金额", TABLES, previous_sql="SELECT bad FROM orders",
                                  error="Binder Error", max_rows=200)
    content = messages[0]["content"]
    assert "orders" in content and "amount:DOUBLE" in content
    assert "上一次 SQL：SELECT bad FROM orders" in content
    assert "Binder Error" in content and "LIMIT 200" in content


def test_parse_sql_json_accepts_fences_and_rejects_garbage():
    parsed = parse_sql_json("```json\n" + json.dumps(
        {"sql": "SELECT 1", "explanation": "ok"}) + "\n```")
    assert parsed["sql"] == "SELECT 1"
    with pytest.raises(ValueError):
        parse_sql_json("not json")
    with pytest.raises(ValueError, match="sql"):
        parse_sql_json('{"explanation": "no sql"}')


def test_unified_diff_shows_old_and_new_sql():
    diff = unified_diff("SELECT bad FROM orders", "SELECT amount FROM orders LIMIT 10")
    assert "--- previous.sql" in diff and "+++ suggested.sql" in diff
    assert "-SELECT bad FROM orders" in diff and "+SELECT amount FROM orders LIMIT 10" in diff


@pytest.mark.asyncio
async def test_suggest_sql_validates_candidate_and_never_executes():
    class Gateway:
        def __init__(self, raw: str):
            self.raw = raw
            self.calls = 0

        async def simple(self, messages, tier="economy", **kwargs):
            self.calls += 1
            return self.raw

    good = Gateway(json.dumps({"sql": "SELECT amount FROM orders LIMIT 10",
                               "explanation": "取订单金额"}))
    result = await suggest_sql(good, "订单金额", TABLES,
                               previous_sql="SELECT bad FROM orders")
    assert result["valid"] is True and result["problems"] == []
    assert result["executed"] is False and good.calls == 1
    assert "SELECT amount FROM orders LIMIT 10" in result["diff"]

    bad = Gateway(json.dumps({"sql": "DROP TABLE orders", "explanation": "x"}))
    result = await suggest_sql(bad, "删除订单表", TABLES)
    assert result["valid"] is False and result["problems"]


@pytest.mark.asyncio
async def test_suggest_sql_reports_unparseable_model_output():
    class Gateway:
        async def simple(self, *args, **kwargs):
            return "这不是 JSON"

    result = await suggest_sql(Gateway(), "x", TABLES)
    assert result["valid"] is False and result["problems"][0].startswith("模型返回不可解析")
    assert result["executed"] is False


def test_query_assist_endpoint_short_circuits_valid_previous_sql(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        response = client.post("/api/query/assist", json={
            "question": "查订单", "previous_sql": "SELECT 1 LIMIT 1"})
    body = response.json()
    assert response.status_code == 200
    assert body["rule_only"] is True and body["valid"] is True
    assert body["executed"] is False and body["diff"] == ""


def test_query_assist_endpoint_uses_gateway_and_never_executes(tmp_path, monkeypatch):
    app = create_app(hermetic_settings(str(tmp_path)))
    captured: dict = {}

    class Gateway:
        async def simple(self, messages, tier="economy", **kwargs):
            captured["prompt"] = messages[0]["content"]
            return json.dumps({"sql": "SELECT * FROM orders LIMIT 5", "explanation": "固定示例"})

    with TestClient(app) as client:
        # 进 lifespan 后 wire() 会重建网关：必须在启动后再注入桩
        app.state.ctx.gateway = Gateway()
        import io
        app.state.ctx.datasets.import_upload(
            io.BytesIO(b"amount,uid\n10.5,1\n20,2\n"), "orders.csv")
        body = client.post("/api/query/assist", json={
            "question": "订单", "previous_sql": "SELECT * FROM secret_table",
            "error": "Binder Error"}).json()
    assert body["valid"] is True and body["executed"] is False
    assert body["rule_only"] is False and "Binder Error" in captured["prompt"]
    assert body["diff"]
    assert app.state.ctx.query_audit.recent(5) == []     # 只出候选：不产生 query_audit


def test_query_assist_returns_503_without_gateway(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        app.state.ctx.gateway = None
        response = client.post("/api/query/assist", json={
            "question": "订单", "previous_sql": "SELECT * FROM nope"})
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "llm_unavailable"
