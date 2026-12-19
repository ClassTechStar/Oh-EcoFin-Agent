"""S2-T06：连接 AI 客户端配置与前端渲染分支（桌面可复制 / Web 与安卓明说无 MCP）。"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.mcp.connection import RELEASES_URL, connection_payload, stdio_client_config
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent


def test_connection_config_matches_server_entry_and_has_no_secrets():
    config = stdio_client_config()
    server = config["mcpServers"]["oh-ecofin-agent"]
    assert Path(server["args"][0]).resolve() == (ROOT / "scripts" / "mcp_server.py").resolve()
    assert server["env"] == {}
    text = json.dumps(config, ensure_ascii=False)
    assert "key" not in text.lower() and "secret" not in text.lower() and "sk-" not in text

    desktop = connection_payload("desktop")
    assert desktop["available"] is True
    assert desktop["contains_secrets"] is False
    assert desktop["config_json"] == json.dumps(desktop["config"], ensure_ascii=False, indent=2)
    assert desktop["download_url"] == RELEASES_URL
    android_payload = connection_payload("android")
    assert android_payload["available"] is False
    assert android_payload["download_url"] == RELEASES_URL


def test_connection_endpoint_and_frontend_branches(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        body = client.get("/api/mcp/connection").json()
    assert body["available"] is True
    assert body["config"]["mcpServers"]["oh-ecofin-agent"]["args"][0].endswith("mcp_server.py")
    assert "sk-" not in body["config_json"]

    settings_vue = (ROOT / "frontend" / "src" / "views" / "SettingsView.vue").read_text(encoding="utf-8")
    assert "连接 AI 客户端" in settings_vue
    assert "本端无 MCP" in settings_vue
    assert "copyMcpConfig" in settings_vue and "mcp-config" in settings_vue
    assert "window as any).pywebview" in settings_vue
    sse_ts = (ROOT / "frontend" / "src" / "sse.ts").read_text(encoding="utf-8")
    assert "mcpConnection" in sse_ts
    desktop_main = (ROOT / "desktop" / "main.py").read_text(encoding="utf-8")
    assert "desktop=1" in desktop_main
