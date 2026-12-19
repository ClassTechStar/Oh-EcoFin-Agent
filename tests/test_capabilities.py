"""三端能力矩阵（深度优化 §9）：声明矩阵逐格锁定 + 运行时解析 + 接口契约。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.capabilities import (
    ANDROID,
    APP_UPDATE,
    BROWSER,
    CAPABILITIES,
    DEMO_CASSETTE,
    DESKTOP,
    ENDS,
    HITHINK_FALLBACK,
    LLM_AGENT,
    MCP_STDIO,
    MODE_INSTALLER,
    MODE_RELEASE_PAGE,
    MODE_STDIO,
    MODE_SYSTEM_INSTALLER,
    NEEDS_KEY,
    NO,
    OPTIONAL_KEY,
    SUPPORT_LABELS,
    WIN_CREDMAN,
    YES,
    RuntimeFacts,
    capability_payload,
    current_runtime,
    matrix,
    resolve,
)
from backend.config import Settings

#: 方案 §9 的表（逐格手抄，独立于实现，作为验收基准）
PLAN_MATRIX: dict[str, dict[str, str]] = {
    "DEMO 卡带": {"浏览器": "✓", "Windows 桌面": "✓", "Android": "✓"},
    "LLM 智能体": {"浏览器": "需 Key", "Windows 桌面": "需 Key", "Android": "需 Key（冷启动后）"},
    "同花顺兜底": {"浏览器": "可选 Key", "Windows 桌面": "可选 Key", "Android": "可选 Key"},
    "MCP stdio": {"浏览器": "✗", "Windows 桌面": "✓", "Android": "✗"},
    "应用内更新": {
        "浏览器": "跳转 Release",
        "Windows 桌面": "下载+校验+覆盖安装",
        "Android": "下载+校验+系统安装器",
    },
    "Windows 凭据管理器": {"浏览器": "✗", "Windows 桌面": "✓", "Android": "✗"},
}
END_CN = {BROWSER: "浏览器", DESKTOP: "Windows 桌面", ANDROID: "Android"}

#: 各端的「产品形态」运行时事实：桌面端按安装包形态（方案表描述的是对外发布形态）
REFERENCE = {
    BROWSER: RuntimeFacts(platform=DESKTOP, packaged=True, os_name="nt", update_supported=True),
    DESKTOP: RuntimeFacts(platform=DESKTOP, packaged=True, os_name="nt", update_supported=True),
    ANDROID: RuntimeFacts(platform=ANDROID, packaged=True, os_name="posix", update_supported=False),
}


# ---------- 声明矩阵 ----------

def test_matrix_matches_plan_table_cell_by_cell():
    rows = matrix()
    assert [row["label"] for row in rows] == list(PLAN_MATRIX)  # 六项能力，顺序同方案
    for row in rows:
        for end in ENDS:
            assert row["cells"][end]["text"] == PLAN_MATRIX[row["label"]][END_CN[end]], (
                row["label"], end)


def test_matrix_has_six_capabilities_times_three_ends():
    assert len(CAPABILITIES) == 6 and len(ENDS) == 3
    for cap in CAPABILITIES:
        assert set(cap.cells) == set(ENDS), cap.id


def test_support_and_mode_labels():
    assert SUPPORT_LABELS == {YES: "✓", NEEDS_KEY: "需 Key", OPTIONAL_KEY: "可选 Key", NO: "✗"}
    by_id = {cap.id: cap for cap in CAPABILITIES}
    assert by_id[APP_UPDATE].cell(BROWSER).mode == MODE_RELEASE_PAGE
    assert by_id[APP_UPDATE].cell(DESKTOP).mode == MODE_INSTALLER
    assert by_id[APP_UPDATE].cell(ANDROID).mode == MODE_SYSTEM_INSTALLER
    assert by_id[MCP_STDIO].cell(DESKTOP).mode == MODE_STDIO


def test_capability_cell_helpers():
    by_id = {cap.id: cap for cap in CAPABILITIES}
    assert by_id[DEMO_CASSETTE].cell(BROWSER).available is True
    assert by_id[MCP_STDIO].cell(BROWSER).available is False
    assert by_id[LLM_AGENT].cell(ANDROID).available is True  # 需 Key 仍属可用
    assert by_id[LLM_AGENT].cell(ANDROID).to_dict() == {
        "support": NEEDS_KEY, "mode": "", "note": "冷启动后",
        "available": True, "text": "需 Key（冷启动后）"}


def test_unknown_end_rejected():
    by_id = {cap.id: cap for cap in CAPABILITIES}
    with pytest.raises(ValueError, match="未知的端"):
        by_id[MCP_STDIO].cell("ios")
    with pytest.raises(ValueError, match="未知的端"):
        resolve("ios", REFERENCE[DESKTOP])


# ---------- 运行时解析 ----------

def test_resolve_matches_declaration_for_product_form_runtimes():
    """产品形态下，解析结果与声明矩阵逐格一致（方案表是承诺，解析不能凭空缩水）。"""
    for end in ENDS:
        resolved = resolve(end, REFERENCE[end])
        for cap in CAPABILITIES:
            assert resolved[cap.id] == cap.cell(end), (end, cap.id)


def test_source_run_desktop_honestly_downgrades_update_to_release_page():
    runtime = RuntimeFacts(platform=DESKTOP, packaged=False, os_name="nt", update_supported=False)
    cell = resolve(DESKTOP, runtime)[APP_UPDATE]
    assert cell.support == YES and cell.mode == MODE_RELEASE_PAGE
    assert "源码运行" in cell.note
    # 其余能力不受影响
    assert resolve(DESKTOP, runtime)[MCP_STDIO].mode == MODE_STDIO
    assert resolve(DESKTOP, runtime)[DEMO_CASSETTE].support == YES


def test_packaged_but_install_unsupported_is_not_reported_as_one_click():
    runtime = RuntimeFacts(platform=DESKTOP, packaged=True, os_name="nt", update_supported=False)
    assert resolve(DESKTOP, runtime)[APP_UPDATE].mode == MODE_RELEASE_PAGE


def test_windows_credential_manager_requires_windows():
    linux = RuntimeFacts(platform=DESKTOP, packaged=False, os_name="posix", update_supported=False)
    assert resolve(DESKTOP, linux)[WIN_CREDMAN].support == NO
    assert resolve(DESKTOP, linux)[WIN_CREDMAN].note == "仅 Windows"
    assert resolve(DESKTOP, REFERENCE[DESKTOP])[WIN_CREDMAN].support == YES


def test_mcp_stdio_only_on_desktop_end():
    for end in (BROWSER, ANDROID):
        assert resolve(end, REFERENCE[end])[MCP_STDIO].support == NO
    assert resolve(DESKTOP, REFERENCE[DESKTOP])[MCP_STDIO].support == YES


def test_android_backend_cannot_serve_desktop_only_capabilities():
    runtime = REFERENCE[ANDROID]
    desktop = resolve(DESKTOP, runtime)
    assert desktop[MCP_STDIO].support == NO and "桌面环境" in desktop[MCP_STDIO].note
    assert desktop[APP_UPDATE].support == NO
    # Android 端自身的更新仍由原生壳的系统安装器承担
    assert resolve(ANDROID, runtime)[APP_UPDATE].mode == MODE_SYSTEM_INSTALLER


def test_android_update_requires_android_backend():
    android_seen_from_desktop = resolve(ANDROID, REFERENCE[DESKTOP])[APP_UPDATE]
    assert android_seen_from_desktop.support == NO
    assert android_seen_from_desktop.note == "需 Android 原生壳"


def test_current_runtime_reflects_platform_env(monkeypatch):
    monkeypatch.setenv("FINAGENT_PLATFORM", "android")
    assert current_runtime(update_supported=False).platform == ANDROID
    monkeypatch.setenv("FINAGENT_PLATFORM", "")
    runtime = current_runtime(update_supported=True)
    assert runtime.platform == DESKTOP and runtime.update_supported is True
    assert runtime.packaged is False  # 测试进程非打包态


def test_capability_payload_shape():
    payload = capability_payload(REFERENCE[DESKTOP])
    assert set(payload) == {"ends", "end_labels", "matrix", "runtime"}
    assert set(payload["ends"]) == set(ENDS)
    assert set(payload["ends"][DESKTOP]) == {cap.id for cap in CAPABILITIES}
    assert payload["runtime"] == {
        "platform": DESKTOP, "packaged": True, "os_name": "nt", "update_supported": True}
    assert payload["end_labels"][ANDROID] == "Android"
    assert [row["id"] for row in payload["matrix"]] == [cap.id for cap in CAPABILITIES]


# ---------- 接口契约 ----------

@pytest.fixture()
def client(tmp_path):
    s = Settings(db_path=str(tmp_path / "caps.db"))
    s.app.demo_mode = True
    with TestClient(create_app(s)) as c:
        yield c


def test_capabilities_endpoint(client):
    r = client.get("/api/capabilities")
    assert r.status_code == 200
    body = r.json()
    assert "disclaimer" in body
    assert body["runtime"]["platform"] == DESKTOP
    assert body["runtime"]["packaged"] is False
    # 源码运行的桌面端：更新能力诚实降级为「跳转 Release」
    desktop = body["ends"][DESKTOP]
    assert desktop[APP_UPDATE]["mode"] == MODE_RELEASE_PAGE
    assert desktop[MCP_STDIO]["support"] == YES
    assert desktop[HITHINK_FALLBACK]["support"] == OPTIONAL_KEY
    # 声明矩阵仍完整给出（方案 §9 表）
    update_row = next(row for row in body["matrix"] if row["id"] == APP_UPDATE)
    assert update_row["cells"][DESKTOP]["text"] == "下载+校验+覆盖安装"


def test_capabilities_endpoint_is_read_only(client):
    assert client.post("/api/capabilities").status_code == 405
