"""S2 MCP 可信数据面：注解 / 协议文本 / provenance / 新工具 / 并发闸门 / 审计 / 连接配置。"""

from __future__ import annotations

import asyncio
import io
import json
import zipfile

import pytest

import backend.mcp.adapter as adapter_module
from backend.engine.prompts import DISCLAIMER
from backend.mcp.adapter import (
    NOT_AVAILABLE,
    PROTOCOL_TEXT,
    READONLY_TOOLS,
    TIMEOUT,
    McpAdapter,
)
from backend.ops.backup import create_backup
from scripts.mcp_server import assert_no_llm_or_secrets
from scripts.verify_capability_matrix import hermetic_settings

CSV_TEXT = "date,region,amount\n2026-01-01,North,100.5\n2026-01-02,South,200\n2026-01-03,North,50\n"


@pytest.fixture()
def adapter(tmp_path):
    return McpAdapter(hermetic_settings(str(tmp_path)))


def _upload(adapter: McpAdapter, filename: str = "sales.csv") -> str:
    payload = adapter.datasets.import_upload(io.BytesIO(CSV_TEXT.encode("utf-8")), filename)
    return payload["dataset_id"]


def _insert_report(adapter: McpAdapter, report_id: str = "rpt_test") -> str:
    spec_hash = "a" * 64
    result_hash = "b" * 64
    spec = {
        "report_id": report_id,
        "title": "测试报告",
        "subtitle": "",
        "status": "ready",
        "created_at": "2026-01-05 10:00:00",
        "spec_hash": spec_hash,
        "citations": [{"n": 1, "tool": "sql_query", "result_hash": result_hash}],
        "blocks": [{
            "id": "b1", "type": "sql", "title": "销售",
            "source": {"result_hash": result_hash, "chart_spec_hash": "",
                       "sql_hash": "c" * 64, "dataset_sha256": "d" * 64},
        }],
        "audit": {"status": "passed"},
    }
    adapter.reports.store.save(report_id, "测试报告", "", "ready", spec)
    return spec_hash


def test_tools_list_annotations_protocol_text_and_nine_tools(adapter):
    tools = adapter.list_tools()
    names = [item["name"] for item in tools]
    assert names == list(READONLY_TOOLS)
    assert len(tools) == 10
    assert {"report_get", "report_verify", "decisions_get", "documents_list"} <= set(names)
    for item in tools:
        assert item["annotations"] == {"readOnlyHint": True, "openWorldHint": False}
        assert PROTOCOL_TEXT in item["description"]
        assert "not_available" in item["description"]
        assert item["inputSchema"]["type"] == "object"


async def test_readonly_reflection_blocks_write_and_trading_tools(adapter):
    for forbidden in ("report_compose", "submit_paper_order", "get_paper_account",
                      "run_backtest", "submit_research_report", "portfolio_optimize",
                      "run_sandbox_code", "save_key",
                      "extract", "approve", "document_upload"):
        assert forbidden not in READONLY_TOOLS
        with pytest.raises(ValueError, match="MCP 未暴露工具"):
            await adapter.call(forbidden, {})
    assert not hasattr(adapter, "report_compose")
    assert callable(adapter.tools.report_compose)  # 写工具存在于后端但不可经 MCP 调用


async def test_documents_list_exposes_summaries_only(adapter):
    """方案 §11：MCP 只加只读 documents_list，不暴露正文与抽取写入。"""
    adapter.documents.import_text("营收同比增长 9.2%", name="三季报.txt", source="paste")
    result = await adapter.call("documents_list", {})
    assert result["ok"] is True and result["count"] == 1
    doc = result["documents"][0]
    assert doc["doc_id"].startswith("doc_") and doc["pages"] >= 1
    assert "text" not in doc and "pages_text" not in doc
    assert result["provenance"]["provider"] == "document_store"
    assert result["not_investment_advice"] is True


async def test_compliant_outputs_have_disclaimer_as_of_and_provenance(adapter):
    dataset_id = _upload(adapter)
    summary = adapter.datasets.get(dataset_id)
    calls = [
        ("catalog_search", {"query": "600519"}),
        ("dataset_list", {}),
        ("dataset_profile", {"dataset_id": dataset_id}),
        ("analysis_modules", {}),
        ("sql_query", {"sql": "SELECT region, amount FROM sales ORDER BY amount DESC",
                       "limit": 10}),
        ("analysis_run", {"module": "describe", "dataset_id": dataset_id, "params": {}}),
    ]
    results = {}
    for name, args in calls:
        result = await adapter.call(name, args)
        results[name] = result
        assert result["not_investment_advice"] is True
        assert result["as_of"]
        provenance = result["provenance"]
        assert set(provenance) >= {"provider", "dataset_sha", "snapshot_id", "as_of",
                                   "grade", "cached", "status"}
        assert provenance["status"] == "ok"
        assert provenance["grade"] in ("L1", "L2", "L3", "L4")
        assert provenance["cached"] is False
        assert provenance["provider"] != NOT_AVAILABLE
    assert results["dataset_profile"]["provenance"]["dataset_sha"] == summary["sha256"]
    assert results["dataset_profile"]["provenance"]["snapshot_id"] == f"{dataset_id}@v1"
    assert results["analysis_run"]["provenance"]["dataset_sha"] == summary["sha256"]
    assert results["sql_query"]["provenance"]["dataset_sha"] == summary["sha256"]
    assert results["catalog_search"]["provenance"]["dataset_sha"] == NOT_AVAILABLE
    assert results["analysis_modules"]["provenance"]["dataset_sha"] == NOT_AVAILABLE
    assert results["catalog_search"]["provenance"]["as_of"] == results["catalog_search"]["as_of"]


def test_timeout_provenance_semantics(adapter):
    payload = adapter._compliant("sql_query", {
        "ok": False, "status": TIMEOUT, "error": "超时"})
    assert payload["provenance"]["status"] == TIMEOUT
    assert payload["provenance"]["dataset_sha"] == NOT_AVAILABLE
    assert payload["not_investment_advice"] is True


async def test_report_tools_and_decisions_tool(adapter):
    spec_hash = _insert_report(adapter)
    got = await adapter.call("report_get", {"report_id": "rpt_test"})
    assert got["ok"] is True
    assert got["disclaimer"] == DISCLAIMER
    assert got["report"]["title"] == "测试报告"
    assert got["citations"][0]["result_hash"] == "b" * 64
    assert got["provenance"]["provider"] == "report_store"

    missing = await adapter.call("report_get", {"report_id": "rpt_missing"})
    assert missing["ok"] is False and missing["status"] == "not_found"

    verified = await adapter.call("report_verify", {"hash": spec_hash})
    assert verified["verified"] is True and verified["status"] == "matched"
    assert verified["matches"][0]["field"] == "spec_hash"
    block_verified = await adapter.call("report_verify", {"hash": "b" * 64})
    assert block_verified["verified"] is True
    bad = await adapter.call("report_verify", {"hash": "f" * 64})
    assert bad["ok"] is True and bad["verified"] is False and bad["status"] == "not_found"

    adapter.db.execute(
        "INSERT INTO decisions(symbol, verdict, thesis_digest, snapshot_path, data_as_of,"
        " horizon_days, settled, settled_at, reflection, created_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?)",
        ("600519", "bullish", "d", "", "2026-01-01", 5, 1.0,
         "2026-01-06 10:00:00", "教训：追高", "2026-01-01 10:00:00"))
    adapter.db.execute(
        "INSERT INTO decisions(symbol, verdict, thesis_digest, snapshot_path, data_as_of,"
        " horizon_days, created_at) VALUES(?,?,?,?,?,?,?)",
        ("600519", "bearish", "pending", "", "2026-01-02", 5, "2026-01-02 10:00:00"))
    decisions = await adapter.call("decisions_get", {"symbol": "600519"})
    assert decisions["ok"] is True and decisions["count"] == 1
    assert decisions["decisions"][0]["reflection"] == "教训：追高"
    assert decisions["disclaimer"] == DISCLAIMER
    invalid = await adapter.call("decisions_get", {"symbol": "abc"})
    assert invalid["ok"] is False and invalid["status"] == "uncertain"


async def test_network_semaphore_times_out_third_concurrent_call(
        tmp_path, monkeypatch):
    monkeypatch.setattr(adapter_module, "OPEN_WORLD_TOOLS", frozenset({"catalog_search"}))
    adapter = McpAdapter(hermetic_settings(str(tmp_path)))
    adapter.network_timeout_seconds = 0.05
    active = 0
    calls = 0

    async def slow_search(**kwargs):
        nonlocal active, calls
        calls += 1
        active += 1
        try:
            await asyncio.sleep(0.2)
            return {"ok": True, "items": []}
        finally:
            active -= 1

    adapter.tools.catalog_search = slow_search
    results = await asyncio.gather(*[
        adapter.call("catalog_search", {"query": "x"}) for _ in range(3)])
    timeouts = [item for item in results if item.get("status") == TIMEOUT]
    oks = [item for item in results if item.get("ok") is True]
    assert len(oks) == 2 and len(timeouts) == 1
    assert calls == 2  # 超时不重试、不打满
    assert active == 0
    assert timeouts[0]["ok"] is False and timeouts[0]["retryable"] is False
    # 并发闸门不作用于本地工具
    assert adapter._is_network_tool("catalog_search") is True
    assert adapter._is_network_tool("dataset_list") is False


async def test_mcp_calls_audit_rows_and_backup_export(adapter, tmp_path):
    await adapter.call("catalog_search", {"query": "x"})
    with pytest.raises(ValueError):
        await adapter.call("report_compose", {})
    rows = adapter.db.query("SELECT tool, elapsed_ms, is_network, ok, status FROM mcp_calls ORDER BY id")
    assert len(rows) == 1
    assert rows[0]["tool"] == "catalog_search" and rows[0]["ok"] == 1
    assert rows[0]["is_network"] == 0 and rows[0]["status"] == "ok"

    backup = create_backup(adapter.settings, tmp_path / "backups")
    with zipfile.ZipFile(backup) as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["counts"]["mcp_calls"] == 1
        db_bytes = zf.read("finagent.db")
    db_path = tmp_path / "restored.db"
    db_path.write_bytes(db_bytes)
    from backend.db import Database

    restored = Database(db_path)
    assert restored.query_one("SELECT COUNT(*) AS c FROM mcp_calls")["c"] == 1


def test_mcp_process_asserts_no_llm_clients_or_secrets():
    assert_no_llm_or_secrets({"json", "pathlib"})
    with pytest.raises(RuntimeError, match="不得加载 LLM 客户端或密钥模块"):
        assert_no_llm_or_secrets({"backend.engine.gateway", "json"})
    with pytest.raises(RuntimeError, match="backend.security.secret_store"):
        assert_no_llm_or_secrets({"backend.security.secret_store"})
    with pytest.raises(RuntimeError, match="openai"):
        assert_no_llm_or_secrets({"openai.types"})
