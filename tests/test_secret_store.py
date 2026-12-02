"""M-设置：AES-256-GCM 密钥加密库与四级 load_key 读取链。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.db import Database
from backend.security.keyring_loader import load_key, missing_required_keys
from backend.security.secret_store import MAGIC_PREFIX, SecretStore


@pytest.fixture()
def store(tmp_path):
    db = Database(tmp_path / "sec.db")
    return SecretStore(db, tmp_path / "keys" / "master.key")


def test_encrypt_roundtrip_and_prefix(store):
    store.set_secret("glm_key", "sk-test-1234567890")
    blob = store.db.query_one(
        "SELECT value_enc FROM app_secrets WHERE name='glm_key'")["value_enc"]
    # 落库的是密文（带 aes256gcm: 前缀），不含明文
    assert blob.startswith(MAGIC_PREFIX)
    assert "sk-test" not in blob
    assert len(blob) > 40
    assert store.get_secret("glm_key") == "sk-test-1234567890"


def test_ciphertext_differs_for_same_plaintext(store):
    store.set_secret("k1", "same-secret")
    store.set_secret("k2", "same-secret")
    b1 = store.db.query_one("SELECT value_enc FROM app_secrets WHERE name='k1'")["value_enc"]
    b2 = store.db.query_one("SELECT value_enc FROM app_secrets WHERE name='k2'")["value_enc"]
    assert b1 != b2  # 每次加密独立随机 nonce


def test_wrong_master_key_cannot_decrypt(tmp_path):
    db = Database(tmp_path / "w.db")
    store = SecretStore(db, tmp_path / "k" / "master.key")
    store.set_secret("glm_key", "secret-value")

    tampered = SecretStore(db, tmp_path / "k" / "another.key")
    assert tampered.get_secret("glm_key") == ""  # 换主密钥解不开，返回空而非报错


def test_delete_and_empty_value_validation(store):
    with pytest.raises(ValueError):
        store.set_secret("glm_key", "")
    with pytest.raises(ValueError):
        store.set_secret("", "x")
    store.set_secret("glm_key", "abc")
    assert store.delete_secret("glm_key") is True
    assert store.delete_secret("glm_key") is False
    assert store.get_secret("glm_key") == ""
    assert store.configured(["glm_key"]) == {"glm_key": False}


def test_load_key_four_level_chain(store, monkeypatch):
    monkeypatch.delenv("FINAGENT_GLM_KEY", raising=False)
    assert load_key("glm_key", store) == ""  # 全空

    store.set_secret("glm_key", "from-aes-store")
    assert load_key("glm_key", store) == "from-aes-store"  # 第四级

    monkeypatch.setenv("FINAGENT_GLM_KEY", "from-env")
    assert load_key("glm_key", store) == "from-env"  # 环境变量覆盖加密库

    assert missing_required_keys(store) == ["deepseek_key"]


def test_cors_preflight_for_mobile_shell(tmp_path):
    """移动壳（Capacitor http://localhost 源）跨域预检不要求令牌。"""
    settings = Settings(db_path=str(tmp_path / "cors.db"))
    settings.app.demo_mode = True
    settings.catalog.dir = str(tmp_path / "catalog")
    settings.datasets.dir = str(tmp_path / "datasets")
    settings.datasets.workspace_dir = str(tmp_path / "workspaces")
    settings.reports.dir = str(tmp_path / "reports")
    settings.sandbox.dir = str(tmp_path / "sandbox")
    app = create_app(settings)
    with TestClient(app) as client:
        pre = client.options("/api/health", headers={
            "Origin": "http://localhost",
            "Access-Control-Request-Method": "GET",
        })
        assert pre.status_code == 200
        assert pre.headers.get("access-control-allow-origin") == "http://localhost"

        got = client.get("/api/health", headers={"Origin": "http://localhost"})
        assert got.status_code == 200
        assert got.headers.get("access-control-allow-origin") == "http://localhost"
        # 非 WebView 来源不注入 CORS 头
        plain = client.get("/api/health", headers={"Origin": "http://evil.example"})
        assert plain.headers.get("access-control-allow-origin") is None


def test_cors_preflight_with_lan_mode_needs_no_token(tmp_path):
    """LAN 模式开启时，预检 OPTIONS（不携带令牌）仍应通过。"""
    settings = Settings(db_path=str(tmp_path / "cors-lan.db"))
    settings.app.demo_mode = True
    settings.app.lan_mode = True
    settings.catalog.dir = str(tmp_path / "catalog")
    settings.datasets.dir = str(tmp_path / "datasets")
    settings.datasets.workspace_dir = str(tmp_path / "workspaces")
    settings.reports.dir = str(tmp_path / "reports")
    settings.sandbox.dir = str(tmp_path / "sandbox")
    app = create_app(settings)
    with TestClient(app) as client:
        pre = client.options("/api/health", headers={
            "Origin": "http://localhost",
            "Access-Control-Request-Method": "GET",
        })
        assert pre.status_code == 200
        assert pre.headers.get("access-control-allow-origin") == "http://localhost"
        got = client.get("/api/health", headers={"Origin": "http://localhost"})
        assert got.status_code == 200
        # 本机可见 LAN 令牌（供设置页展示连接 URL），且不重复出现在日志
        token = app.state.ctx.lan_token
        assert got.json()["lan"]["token"] == token
        assert got.json()["lan"]["connect_url"].endswith(f"/?t={token}")


def test_health_lan_token_hidden_from_remote_client(tmp_path, caplog):
    """LAN 令牌只对本机可见：远端带令牌可访问，但响应不含 lan 字段；日志不含明文。"""
    import logging

    settings = Settings(db_path=str(tmp_path / "lan-remote.db"))
    settings.app.demo_mode = True
    settings.app.lan_mode = True
    settings.catalog.dir = str(tmp_path / "catalog")
    settings.datasets.dir = str(tmp_path / "datasets")
    settings.datasets.workspace_dir = str(tmp_path / "workspaces")
    settings.reports.dir = str(tmp_path / "reports")
    settings.sandbox.dir = str(tmp_path / "sandbox")
    app = create_app(settings)
    with caplog.at_level(logging.WARNING, logger="backend.app"):
        with TestClient(app, client=("192.168.1.50", 50123)) as client:
            token = app.state.ctx.lan_token
            assert client.get("/api/health").status_code == 403
            ok = client.get(f"/api/health?t={token}")
            assert ok.status_code == 200
            assert "lan" not in ok.json()
    logs = "\n".join(record.getMessage() for record in caplog.records)
    assert "令牌指纹" in logs
    assert token not in logs


def test_lan_mode_preflight_bypasses_token_for_remote_client(tmp_path):
    """真实远端语义（非 127.0.0.1/testclient）：预检不带令牌也放行，普通请求须带令牌。"""
    settings = Settings(db_path=str(tmp_path / "cors-lan-remote.db"))
    settings.app.demo_mode = True
    settings.app.lan_mode = True
    settings.catalog.dir = str(tmp_path / "catalog")
    settings.datasets.dir = str(tmp_path / "datasets")
    settings.datasets.workspace_dir = str(tmp_path / "workspaces")
    settings.reports.dir = str(tmp_path / "reports")
    settings.sandbox.dir = str(tmp_path / "sandbox")
    app = create_app(settings)
    remote = ("192.168.1.50", 50123)
    with TestClient(app, client=remote) as client:
        token = app.state.ctx.lan_token
        assert token

        # 预检：不带令牌、不带自定义头 → 200 + CORS 应答（修复前此处会被 403 拦截）
        pre = client.options("/api/health", headers={
            "Origin": "http://localhost",
            "Access-Control-Request-Method": "GET",
        })
        assert pre.status_code == 200
        assert pre.headers.get("access-control-allow-origin") == "http://localhost"

        # 普通 GET 不带令牌 → 403；?t= / X-Access-Token 两种携带方式均可
        assert client.get("/api/health").status_code == 403
        assert client.get(f"/api/health?t={token}").status_code == 200
        assert client.get("/api/health",
                          headers={"X-Access-Token": token}).status_code == 200


def test_settings_keys_api(tmp_path):
    settings = Settings(db_path=str(tmp_path / "api.db"))
    settings.app.demo_mode = True
    settings.catalog.dir = str(tmp_path / "catalog")
    settings.datasets.dir = str(tmp_path / "datasets")
    settings.datasets.workspace_dir = str(tmp_path / "workspaces")
    settings.reports.dir = str(tmp_path / "reports")
    settings.sandbox.dir = str(tmp_path / "sandbox")
    app = create_app(settings)
    with TestClient(app) as client:
        status = client.get("/api/settings/keys").json()
        assert all(k["source"] == "missing" for k in status["keys"])

        saved = client.post("/api/settings/keys", json={
            "glm_key": "fake-glm-key-abc", "deepseek_key": "fake-ds-key-xyz"}).json()
        assert sorted(saved["saved"]) == ["deepseek_key", "glm_key"]
        by_name = {k["name"]: k for k in saved["keys"]}
        assert by_name["glm_key"]["encrypted_stored"] is True
        assert by_name["glm_key"]["source"] == "encrypted_store"
        assert by_name["bocha_key"]["source"] == "missing"

        # 密文落库，API 响应不含明文
        assert "fake-glm-key" not in saved.__repr__()
        row = app.state.ctx.db.query_one(
            "SELECT value_enc FROM app_secrets WHERE name='glm_key'")
        assert row["value_enc"].startswith(MAGIC_PREFIX)
        assert "fake-glm" not in row["value_enc"]

        removed = client.post("/api/settings/keys",
                              json={"remove": ["glm_key"]}).json()
        by_name = {k["name"]: k for k in removed["keys"]}
        assert by_name["glm_key"]["source"] == "missing"
        assert removed["removed"] == ["glm_key"]

        # 健康检查走加密库：deepseek 已配，glm 被删 → 仅缺 glm
        health = client.get("/api/health").json()
        assert health["missing_keys"] == ["glm_key"]
