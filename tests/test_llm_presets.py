"""厂商预设表 + 测试连接（深度优化方案 §7.1）。

覆盖：预设表形状、默认配置与旧 Key 兼容、显式覆盖优先、换预设、自定义端点、
/api/llm/presets 与 /api/llm/test 的三段式失败与「绝不回显 Key」。
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

import backend.api.llm as llm_module
import backend.app as app_module
from backend.app import create_app
from backend.config import LLMConfig, Settings
from backend.engine.presets import BY_ID, PRESETS, get_preset, preset_payloads
from backend.engine.probe import test_connection as probe_connection
from scripts.verify_capability_matrix import hermetic_settings

# ---------- 预设表 ----------


def test_preset_table_covers_the_five_required_entries():
    ids = [preset.id for preset in PRESETS]
    assert ids == ["zhipu", "deepseek", "qwen", "moonshot", "custom"]
    for preset in PRESETS:
        if preset.custom:
            assert preset.base_url == "" and preset.models == ()
            continue
        assert preset.base_url.startswith("https://")
        assert preset.models
        assert preset.key_help_url.startswith("https://")


def test_preset_payloads_never_carry_secrets():
    forbidden = {"api_key", "key", "secret", "token", "authorization"}
    for payload in preset_payloads():
        assert forbidden.isdisjoint(payload)
        assert forbidden.isdisjoint({k.lower() for k in payload})


def test_unknown_preset_id_returns_none():
    assert get_preset("nope") is None
    assert get_preset("") is None
    assert get_preset("zhipu") is BY_ID["zhipu"]


# ---------- 旧配置兼容（不写 config.yaml 时与改动前逐字段一致） ----------


def test_defaults_are_identical_to_the_pre_preset_behaviour():
    bindings = LLMConfig().bindings()
    assert bindings["primary"]["model"] == "glm-5.3-flash"
    assert bindings["primary"]["base_url"] == "https://open.bigmodel.cn/api/paas/v4"
    assert bindings["primary"]["key_name"] == "glm_key"
    assert bindings["primary"]["display_name"] == "GLM-5.3-Flash"
    assert bindings["economy"]["model"] == "deepseek-flash"
    assert bindings["economy"]["base_url"] == "https://api.deepseek.com/v1"
    assert bindings["economy"]["key_name"] == "deepseek_key"
    assert bindings["economy"]["display_name"] == "DeepSeek-V4.1-Flash"


def test_old_config_yaml_fields_still_win_over_presets():
    """旧 config.yaml 显式写了 model/base_url → 预设不得覆盖。"""
    cfg = LLMConfig(primary_model="glm", economy_model="ds",
                    primary_base_url="u1", economy_base_url="u2")
    assert cfg.bindings()["primary"]["model"] == "glm"
    assert cfg.bindings()["primary"]["base_url"] == "u1"
    assert cfg.bindings()["economy"]["model"] == "ds"
    assert cfg.bindings()["economy"]["base_url"] == "u2"


def test_switching_preset_changes_base_url_and_model_but_keeps_key_name():
    cfg = LLMConfig(primary_preset="qwen")
    binding = cfg.bindings()["primary"]
    assert binding["base_url"] == "https://dashscope.aliyuncs.com/compatible-mode/v1"
    assert binding["model"] == "qwen-turbo"
    assert binding["key_name"] == "glm_key"          # 旧库与旧环境变量继续可用
    assert binding["display_name"] == "qwen-turbo"   # 未显式改展示名 → 不再显示旧厂商名


def test_custom_preset_requires_explicit_endpoint():
    cfg = LLMConfig(primary_preset="custom", primary_base_url="https://gw.example/v1",
                    primary_model="my-model")
    binding = cfg.bindings()["primary"]
    assert binding["preset"] == "custom"
    assert binding["base_url"] == "https://gw.example/v1"
    assert binding["model"] == "my-model"


def test_nested_settings_from_config_yaml_resolve_preset():
    settings = Settings(llm={"primary_preset": "moonshot"})
    binding = settings.llm.bindings()["primary"]
    assert binding["model"] == "moonshot-v1-8k"
    assert binding["base_url"] == "https://api.moonshot.cn/v1"


# ---------- 测试连接（纯函数：非法配置不发网络请求） ----------


@pytest.mark.asyncio
async def test_probe_rejects_missing_key_with_three_part_error():
    result = await probe_connection(base_url="https://example.invalid/v1",
                                    model="m", api_key="")
    assert result["ok"] is False
    assert result["code"] == "missing_key"
    assert result["message"] and result["hint"]


@pytest.mark.asyncio
async def test_probe_rejects_missing_endpoint():
    result = await probe_connection(base_url="", model="", api_key="sk-x")
    assert result["ok"] is False and result["code"] == "invalid_config"


# ---------- 端点 ----------


def test_presets_endpoint_lists_presets_and_current_bindings(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        body = client.get("/api/llm/presets").json()
    assert [item["id"] for item in body["presets"]] == [
        "zhipu", "deepseek", "qwen", "moonshot", "custom"]
    assert {item["tier"] for item in body["bindings"]} == {"primary", "economy"}
    assert body["disclaimer"]


def test_llm_test_endpoint_uses_injected_probe_and_never_echoes_key(tmp_path, monkeypatch):
    captured: dict = {}

    async def fake_probe(*, base_url, model, api_key, timeout_seconds=15.0):
        captured.update({"base_url": base_url, "model": model, "api_key": api_key})
        return {"ok": False, "code": "auth_failed", "message": "密钥被拒绝",
                "hint": "核对 Key", "model": model, "api_model": "",
                "latency_ms": 0, "tokens_out": 0}

    monkeypatch.setattr(llm_module, "test_connection", fake_probe)
    monkeypatch.setattr(app_module, "load_key",
                        lambda name, store=None: "sk-super-secret" if name == "glm_key" else "")
    with TestClient(create_app(hermetic_settings(str(tmp_path)))) as client:
        response = client.post("/api/llm/test", json={"tier": "primary"})
    body = response.json()
    assert response.status_code == 200
    assert body["ok"] is False and body["code"] == "auth_failed" and body["hint"]
    assert captured["api_key"] == "sk-super-secret"
    assert captured["base_url"] == "https://open.bigmodel.cn/api/paas/v4"
    assert "sk-super-secret" not in json.dumps(body, ensure_ascii=False)


def test_llm_test_endpoint_can_probe_a_preset_without_saving(tmp_path, monkeypatch):
    captured: dict = {}

    async def fake_probe(*, base_url, model, api_key, timeout_seconds=15.0):
        captured.update({"base_url": base_url, "model": model, "api_key": api_key})
        return {"ok": True, "code": "ok", "message": "连接成功", "hint": "",
                "model": model, "api_model": model, "latency_ms": 12, "tokens_out": 2}

    monkeypatch.setattr(llm_module, "test_connection", fake_probe)
    with TestClient(create_app(hermetic_settings(str(tmp_path)))) as client:
        body = client.post("/api/llm/test",
                           json={"tier": "economy", "preset_id": "moonshot",
                                 "key": "sk-temp"}).json()
    assert body["ok"] is True and body["latency_ms"] == 12
    assert captured["base_url"] == "https://api.moonshot.cn/v1"
    assert captured["model"] == "moonshot-v1-8k"
    assert captured["api_key"] == "sk-temp"       # 临时 Key 只用于本次探测
    assert "sk-temp" not in json.dumps(body, ensure_ascii=False)


# ---------- 设置页保存厂商/端点覆盖 ----------


def test_normalize_override_validates_preset_and_custom_endpoint():
    from backend.engine.presets import normalize_override, normalize_overrides

    assert normalize_override("primary", {"preset": "qwen"}) == {
        "preset": "qwen", "model": "qwen-turbo",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1"}
    with pytest.raises(ValueError, match="未知的预设 id"):
        normalize_override("primary", {"preset": "nope"})
    with pytest.raises(ValueError, match="自定义端点"):
        normalize_override("primary", {"preset": "custom"})
    with pytest.raises(ValueError, match="http"):
        normalize_override("primary", {"preset": "custom", "base_url": "ftp://x",
                                       "model": "m"})
    with pytest.raises(ValueError, match="未知的 tier"):
        normalize_override("third", {"preset": "zhipu"})
    with pytest.raises(ValueError, match="至少"):
        normalize_overrides({})


def test_saving_llm_config_writes_normalized_overrides(tmp_path, monkeypatch):
    saved: dict = {}
    monkeypatch.setattr(llm_module, "save_llm_overrides",
                        lambda payload: saved.update(payload) or payload)
    monkeypatch.setattr(llm_module, "load_llm_overrides", lambda: saved)
    with TestClient(create_app(hermetic_settings(str(tmp_path)))) as client:
        response = client.put("/api/llm/config", json={
            "primary": {"preset": "custom", "base_url": "https://gw.example/v1",
                        "model": "my-model"}})
    assert response.status_code == 200
    assert saved == {"primary": {"preset": "custom", "model": "my-model",
                                 "base_url": "https://gw.example/v1"}}
    assert response.json()["requires_restart"] is True


def test_saving_invalid_llm_config_returns_three_part_error(tmp_path):
    with TestClient(create_app(hermetic_settings(str(tmp_path)))) as client:
        response = client.put("/api/llm/config", json={"primary": {"preset": "nope"}})
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "invalid_llm_config"
    assert detail["message"] and detail["hint"]


def test_llm_config_endpoint_reports_bindings_and_overrides(tmp_path, monkeypatch):
    monkeypatch.setattr(llm_module, "load_llm_overrides",
                        lambda: {"economy": {"preset": "qwen", "model": "qwen-plus",
                                             "base_url": "https://x/v1"}})
    with TestClient(create_app(hermetic_settings(str(tmp_path)))) as client:
        body = client.get("/api/llm/config").json()
    assert {item["tier"] for item in body["bindings"]} == {"primary", "economy"}
    assert body["overrides"]["economy"]["preset"] == "qwen"
    assert body["requires_restart"] is True


def test_override_file_is_merged_into_loaded_settings(tmp_path):
    """load_settings 合并覆盖：换模型/自建网关不必改代码或 config.yaml。"""
    from backend.config import load_llm_overrides, merge_llm_overrides

    override = tmp_path / "llm.json"
    override.write_text(json.dumps({"primary": {"preset": "moonshot",
                                                "model": "moonshot-v1-8k",
                                                "base_url": "https://api.moonshot.cn/v1"}}),
                        encoding="utf-8")
    data = merge_llm_overrides({"llm": {"primary_model": "glm-5.3-flash"}},
                               load_llm_overrides(override))
    assert data["llm"]["primary_preset"] == "moonshot"
    assert data["llm"]["primary_model"] == "moonshot-v1-8k"
    assert data["llm"]["primary_base_url"] == "https://api.moonshot.cn/v1"
    settings = Settings(**data)
    assert settings.llm.bindings()["primary"]["key_name"] == "glm_key"


def test_missing_or_broken_override_file_is_ignored(tmp_path):
    from backend.config import load_llm_overrides

    assert load_llm_overrides(tmp_path / "absent.json") == {}
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert load_llm_overrides(broken) == {}

