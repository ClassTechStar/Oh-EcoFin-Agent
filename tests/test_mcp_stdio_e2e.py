"""S2-T07 外部客户端端到端走查：子进程拉起 MCP stdio server，完成 查数据 → 读报告 → 验哈希。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from backend.db import Database
from backend.engine.prompts import DISCLAIMER
from backend.mcp.adapter import PROTOCOL_TEXT, READONLY_TOOLS

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "scripts" / "mcp_server.py"
SPEC_HASH = "e" * 64
RESULT_HASH = "f" * 64


def _seed_report(db_path: Path) -> None:
    db = Database(db_path)
    spec = {
        "report_id": "rpt_e2e",
        "title": "端到端报告",
        "subtitle": "",
        "status": "ready",
        "created_at": "2026-01-05 10:00:00",
        "spec_hash": SPEC_HASH,
        "citations": [{"n": 1, "tool": "sql_query", "result_hash": RESULT_HASH}],
        "blocks": [{
            "id": "b1", "type": "sql", "title": "块1",
            "source": {"result_hash": RESULT_HASH, "chart_spec_hash": "",
                       "sql_hash": "1" * 64, "dataset_sha256": "2" * 64},
        }],
        "audit": {"status": "passed"},
    }
    db.execute(
        "INSERT INTO reports(id, title, subtitle, status, spec_json, created_at)"
        " VALUES(?,?,?,?,?,?)",
        ("rpt_e2e", "端到端报告", "", "ready",
         json.dumps(spec, ensure_ascii=False), "2026-01-05 10:00:00"))


def _env(tmp_path: Path, db_path: Path) -> dict:
    env = dict(os.environ)
    env.update({
        "PYTHONIOENCODING": "utf-8",
        "FINAGENT_DB_PATH": str(db_path),
        "FINAGENT_APP__DEMO_MODE": "true",
        "FINAGENT_CATALOG__DIR": str(tmp_path / "catalog"),
        "FINAGENT_DATASETS__DIR": str(tmp_path / "datasets"),
        "FINAGENT_DATASETS__WORKSPACE_DIR": str(tmp_path / "workspaces"),
        "FINAGENT_REPORTS__DIR": str(tmp_path / "reports"),
        "FINAGENT_SANDBOX__DIR": str(tmp_path / "sandbox"),
        "FINAGENT_CASSETTE_DIR": str(tmp_path / "cassettes"),
    })
    return env


def test_stdio_client_can_query_read_report_and_verify_hash(tmp_path):
    db_path = tmp_path / "mcp-e2e.db"
    _seed_report(db_path)
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "catalog_search", "arguments": {"query": "600519"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "report_get", "arguments": {"report_id": "rpt_e2e"}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
         "params": {"name": "report_verify", "arguments": {"hash": SPEC_HASH}}},
        {"jsonrpc": "2.0", "id": 6, "method": "shutdown"},
    ]
    payload = "\n".join(json.dumps(item, ensure_ascii=False) for item in requests) + "\n"
    proc = subprocess.run(
        [sys.executable, str(SERVER), "--db", str(db_path)],
        input=payload, capture_output=True, text=True, encoding="utf-8",
        env=_env(tmp_path, db_path), timeout=90, cwd=str(ROOT),
    )
    assert proc.returncode == 0, proc.stderr
    responses = {}
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        message = json.loads(line)
        if "id" in message:
            responses[message["id"]] = message
    assert set(responses) == {1, 2, 3, 4, 5, 6}
    assert responses[1]["result"]["serverInfo"]["name"] == "oh-ecofin-agent"

    tools = responses[2]["result"]["tools"]
    assert [item["name"] for item in tools] == list(READONLY_TOOLS)
    for item in tools:
        assert item["annotations"]["readOnlyHint"] is True
        assert "openWorldHint" in item["annotations"]
        assert PROTOCOL_TEXT in item["description"]

    def _tool_result(message_id: int) -> dict:
        text = responses[message_id]["result"]["content"][0]["text"]
        return json.loads(text)

    queried = _tool_result(3)
    assert "items" in queried and "total" in queried
    assert queried["not_investment_advice"] is True
    assert queried["as_of"]
    assert queried["provenance"]["provider"] == "catalog_store"
    assert queried["provenance"]["status"] == "ok"

    report = _tool_result(4)
    assert report["ok"] is True
    assert report["disclaimer"] == DISCLAIMER
    assert report["report"]["report_id"] == "rpt_e2e"
    assert report["citations"][0]["result_hash"] == RESULT_HASH

    verified = _tool_result(5)
    assert verified["ok"] is True and verified["verified"] is True
    assert verified["status"] == "matched"
    assert verified["matches"][0]["report_id"] == "rpt_e2e"
    assert verified["not_investment_advice"] is True
    assert verified["disclaimer"] == DISCLAIMER

    # 审计落库：子进程内每次 tools/call 都写入 mcp_calls
    db = Database(db_path)
    rows = db.query("SELECT tool, ok FROM mcp_calls ORDER BY id")
    assert [row["tool"] for row in rows] == ["catalog_search", "report_get", "report_verify"]
    assert all(row["ok"] == 1 for row in rows)
