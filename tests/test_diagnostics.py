"""S3-T06：脱敏诊断包导出 + Issue 模板接住（不含密钥与对话正文）。"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.version import APP_VERSION
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent


def test_diagnostics_bundle_is_redacted(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        ctx = app.state.ctx
        secret_value = "sk-super-secret-value-123456"
        ctx.db.execute(
            "INSERT INTO llm_calls(session_id, model, tier, role, tokens_in, tokens_out,"
            " cached_tokens, cost_cents, latency_ms, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            ("s-secret", "glm", "primary", "react", 10, 5, 0, 12, 300, "2026-12-19 10:00:00"))
        ctx.db.insert_message("s-secret", "user", f"这是私人对话正文 {secret_value} SECRET-DIALOGUE")
        ctx.db.execute(
            "INSERT INTO agent_runs(id, session_id, mode, state, stop_reason,"
            " rounds, tool_calls, tokens_in, tokens_out, cost_cents, started_at,"
            " ended_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            ("run_diag", "s-secret", "chat", "failed", "llm_unavailable",
             2, 1, 10, 5, 3, "2026-12-19 09:00:00", "2026-12-19 09:00:05"))

        response = client.get("/api/diagnostics")
    assert response.status_code == 200
    body = response.json()
    text = json.dumps(body, ensure_ascii=False)
    assert body["kind"] == "oh-ecofin-diagnostics"
    assert body["version"] == APP_VERSION
    assert body["capabilities"]["matrix"]
    assert body["recent_failed_jobs"][0]["run_id"] == "run_diag"
    assert body["recent_failed_jobs"][0]["stop_reason"] == "llm_unavailable"
    assert body["cost"]["calls"] == 1
    assert body["cost"]["total_cents"] == 12
    assert body["redaction"]["secrets"] == "excluded"
    # 不含对话正文；密钥/令牌在诊断包中不出现（错误摘要也只保留元数据）
    assert "SECRET-DIALOGUE" not in text
    assert "sk-super-secret" not in text
    assert "db_path" not in text or "db_path_redacted" in text

    settings_vue = (ROOT / "frontend" / "src" / "views" / "SettingsView.vue").read_text(encoding="utf-8")
    assert "exportDiagnostics" in settings_vue and "导出脱敏诊断包" in settings_vue
    sse_ts = (ROOT / "frontend" / "src" / "sse.ts").read_text(encoding="utf-8")
    assert "diagnostics:" in sse_ts
    issue_template = (ROOT / ".github" / "ISSUE_TEMPLATE" / "bug_report.yml").read_text(encoding="utf-8")
    assert "诊断包" in issue_template and "不含密钥与对话正文" in issue_template
