"""应用内更新（v1.1.5）：版本比较 / GitHub Release 解析 / 白名单下载 / 安装状态机 / 接口守卫。

全程走本地回环 HTTP 服务（GitHub 同构 JSON + 资产文件），零外网、零密钥。
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

import backend.ops.updater as updater_module
from backend.app import create_app
from backend.config import Settings
from backend.ops.updater import (
    GITHUB_HOSTS,
    LOOPBACK_HOSTS,
    UPDATE_REQUEST_HEADER,
    Asset,
    UpdateConfigView,
    UpdateError,
    UpdateService,
    download_file,
    is_newer,
    is_url_allowed,
    parse_release,
    parse_version,
    pick_asset,
    verify_download,
)
from backend.version import APP_VERSION

OWNER_REPO = "ClassTechStar/Oh-EcoFin-Agent"
#: 用例中的「更新源新版本」随发版号自动前移，避免每次升版都要改测试数据
NEXT_VERSION = ".".join([*APP_VERSION.split(".")[:2], str(int(APP_VERSION.split(".")[2]) + 1)])
NEXT_SETUP = f"OhEcoFinAgent-Setup-{NEXT_VERSION}.exe"
PE_STUB = b"MZ" + b"\x00" * 254  # 伪 PE：verify_download 只认 MZ 头
PE_STUB_SHA = hashlib.sha256(PE_STUB).hexdigest()


# ---------- 版本比较 ----------

@pytest.mark.parametrize(("candidate", "current", "expected"), [
    ("1.1.4", "1.1.3", True), ("1.1.4", "1.1.4", False), ("v1.1.10", "1.1.9", True),
    ("1.2.0", "1.1.99", True), ("1.1.4-beta", "1.1.4", False), ("1.1.4", "1.1.4-rc1", True),
    ("1.1.4-node", "1.1.4", False), ("abc", "1.1.4", False), ("1.0", "0.9.9", True),
    ("1.1.3", "1.1.4", False), ("1.1.4.1", "1.1.4", True), ("1.1.4-android", "1.1.3", True),
])
def test_is_newer(candidate, current, expected):
    assert is_newer(candidate, current) is expected


def test_parse_version_normalizes_shape():
    assert parse_version("v1.1.4") == (1, 1, 4, 0, 1)
    assert parse_version("1.1") == (1, 1, 0, 0, 1)       # 补零到统一长度
    assert parse_version("1.1.4-preview.2") == (1, 1, 4, 0, 0)  # 预发布 < 正式版
    assert parse_version("release") is None


# ---------- 发布信息解析 ----------

def _asset(name: str, url: str, size: int = 300, digest: str = "") -> dict:
    """与 GitHub API 资产对象同构：url=元数据接口，browser_download_url=下载地址。"""
    return {"name": name, "size": size, "digest": digest, "url": url + "/api-asset",
            "browser_download_url": url}


def test_parse_release_github_shape_picks_platform_assets():
    data = {
        "tag_name": "1.1.4",
        "name": "v1.1.4 — 测试版本",
        "body": "- 更新说明",
        "html_url": f"https://github.com/{OWNER_REPO}/releases/tag/1.1.4",
        "published_at": "2026-12-05T00:00:00Z",
        "assets": [
            _asset("OhEcoFin-Agent-1.1.3.apk", "https://github.com/x/old.apk"),  # 旧版本残留
            _asset("OhEcoFin-Agent-1.1.4.apk", "https://github.com/x/new.apk",
                   digest=f"sha256:{PE_STUB_SHA}"),
            _asset("OhEcoFinAgent-Setup-1.1.4.exe", "https://github.com/x/setup.exe", 1024),
            _asset("latest.json", "https://github.com/x/latest.json"),  # 非安装包资产被忽略
        ],
    }
    rel = parse_release(data)
    assert rel.version == "1.1.4"
    assert rel.windows and rel.windows.name == "OhEcoFinAgent-Setup-1.1.4.exe"
    assert rel.windows.size == 1024 and rel.windows.sha256 == ""
    assert rel.android and rel.android.name == "OhEcoFin-Agent-1.1.4.apk"
    assert rel.android.sha256 == PE_STUB_SHA
    assert rel.title == "v1.1.4 — 测试版本"
    payload = rel.to_dict()
    assert payload["windows"]["url"].startswith("https://")
    assert json.dumps(payload, ensure_ascii=False)  # 可 JSON 序列化（接口直接回传）


@pytest.mark.parametrize("bad", [{}, {"tag_name": "nope"}, {"tag_name": "nightly"}])
def test_parse_release_without_version_is_error(bad):
    with pytest.raises(UpdateError):
        parse_release(bad)


def test_asset_uses_browser_download_url_not_api_metadata_url():
    """回归：GitHub 的 url 字段是元数据接口（返回 JSON），误用会下载到非安装包。"""
    from backend.ops.updater import WINDOWS_ASSET_RE

    asset = pick_asset([_asset("OhEcoFinAgent-Setup-1.1.4.exe", "https://github.com/x/s.exe")],
                       WINDOWS_ASSET_RE)
    assert asset.url == "https://github.com/x/s.exe"


def test_pick_asset_prefers_file_matching_release_version():
    assets = [_asset("OhEcoFinAgent-Setup-1.1.3.exe", "u-old"),
              _asset("OhEcoFinAgent-Setup-1.1.4.exe", "u-new")]
    from backend.ops.updater import WINDOWS_ASSET_RE

    assert pick_asset(assets, WINDOWS_ASSET_RE, "1.1.4").url == "u-new"
    assert pick_asset(assets, WINDOWS_ASSET_RE).name.endswith("1.1.3.exe")


def test_asset_name_must_follow_convention():
    from backend.ops.updater import WINDOWS_ASSET_RE

    assert WINDOWS_ASSET_RE.match("OhEcoFinAgent-Setup-1.1.4.exe")
    for hostile in ("evil.exe", "OhEcoFinAgent-Setup-x.exe ", "../OhEcoFinAgent-Setup-1.exe",
                    "OhEcoFinAgent-Setup-1.1.4.exe\u202e.txt"):
        assert not WINDOWS_ASSET_RE.match(hostile), hostile


# ---------- URL 白名单 ----------

@pytest.mark.parametrize(("url", "expected"), [
    ("https://api.github.com/repos/o/r/releases/latest", True),
    ("https://github.com/o/r/releases/download/1.1.4/a.exe", True),
    ("https://release-assets.githubusercontent.com/a", True),
    ("https://evil.example/a.exe", False),
    ("https://github.com.evil.example/a.exe", False),      # 后缀伪装
    ("https://evilgithub.com/a.exe", False),
    ("http://127.0.0.1:8000/a.exe", True),                 # 回环明文：本地镜像/测试
    ("http://192.168.1.5:8765/a.exe", False),              # 非回环明文拒绝
    ("ftp://github.com/a.exe", False),
])
def test_is_url_allowed(url, expected):
    assert is_url_allowed(url, GITHUB_HOSTS) is expected


def test_custom_mirror_host_is_allowed_only_when_configured():
    assert not is_url_allowed("https://mirror.example.cn/a.exe", GITHUB_HOSTS)
    assert is_url_allowed("https://mirror.example.cn/a.exe",
                          (*GITHUB_HOSTS, "mirror.example.cn"))


# ---------- 本地 GitHub 同构服务 ----------

class _Server:
    """可编程的本地 HTTP 服务：/repos/.../releases/latest + /asset/<name> + 重定向端点。"""

    def __init__(self, release: dict | None = None):
        self.release = release or {}
        self.files: dict[str, bytes] = {}
        self.hits: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code: int, body: bytes, content_type: str = "application/json",
                      extra: dict | None = None) -> None:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                for key, value in (extra or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                outer.hits.append(self.path)
                path = self.path.split("?")[0]
                # 任意 owner/repo 的 latest 端点（与 GitHub API 路径同构）
                if path.endswith("/releases/latest") or path == "/latest.json":
                    if outer.release is None:
                        self._send(404, b'{"message": "Not Found"}')
                    else:
                        self._send(200, json.dumps(outer.release).encode("utf-8"))
                elif path.startswith("/asset/"):
                    name = path[len("/asset/"):]
                    if name in outer.files:
                        self._send(200, outer.files[name], "application/octet-stream")
                    else:
                        self._send(404, b"missing", "text/plain")
                elif path.startswith("/redirect-evil/"):
                    self._send(302, b"", extra={"Location": "http://evil.example/asset/x.exe"})
                elif path.startswith("/redirect-ok/"):
                    self._send(302, b"", extra={"Location": "/asset/" + path.rsplit("/", 1)[1]})
                elif path == "/truncated":
                    # 声明 1000 字节却只发 10 字节后断开 → 客户端必须判失败
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", "1000")
                    self.end_headers()
                    self.wfile.write(b"MZ" + b"0" * 8)
                    self.wfile.flush()
                    self.close_connection = True
                else:
                    self._send(404, b"not found", "text/plain")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def release_for(self, tag: str, asset_name: str = NEXT_SETUP,
                    *, digest: str | None = None, size: int | None = None,
                    asset_path: str = "/asset/") -> dict:
        self.files.setdefault(asset_name, PE_STUB)  # 资产可在本服务下载到
        body = self.files[asset_name]
        return {
            "tag_name": tag, "name": f"v{tag} — test", "body": "release notes",
            "html_url": f"https://github.com/{OWNER_REPO}/releases/tag/{tag}",
            "published_at": "2026-12-05T00:00:00Z",
            "assets": [_asset(asset_name, f"{self.base}{asset_path}{asset_name}",
                              size if size is not None else len(body),
                              digest if digest is not None else f"sha256:{hashlib.sha256(body).hexdigest()}")],
        }

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture()
def server():
    srv = _Server()
    yield srv
    srv.close()


def _service(server, tmp_path, **kw) -> UpdateService:
    cfg = UpdateConfigView(api_base=server.base)
    defaults = dict(current_version=APP_VERSION, cfg=cfg, data_dir=tmp_path / "data",
                    install_supported=True)
    defaults.update(kw)
    return UpdateService(**defaults)


@pytest.fixture()
def no_exit(monkeypatch):
    """拦截退出：_exit_app 仅记录；兜底硬退出定时器推到 1 小时后，绝不真的 os._exit。"""
    calls: list[str] = []
    monkeypatch.setattr(UpdateService, "_exit_app", staticmethod(lambda: calls.append("exit")))
    monkeypatch.setattr(UpdateService, "EXIT_FALLBACK_SECONDS", 3600.0)
    return calls


# ---------- 下载与校验 ----------

def test_download_follows_allowed_loopback_redirect(server, tmp_path):
    server.files["x.exe"] = PE_STUB
    dest = tmp_path / "x.exe"
    progress = []
    download_file(f"{server.base}/redirect-ok/x.exe", dest, timeout=5,
                  allowed_hosts=GITHUB_HOSTS, user_agent="t", on_progress=lambda r, t: progress.append((r, t)))
    assert dest.read_bytes() == PE_STUB
    assert progress[-1] == (len(PE_STUB), len(PE_STUB))
    assert not dest.with_suffix(".exe.part").exists()


def test_download_rejects_redirect_off_allowlist(server, tmp_path):
    dest = tmp_path / "x.exe"
    with pytest.raises(UpdateError, match="白名单"):
        download_file(f"{server.base}/redirect-evil/x.exe", dest, timeout=5,
                      allowed_hosts=GITHUB_HOSTS, user_agent="t")
    assert not dest.exists()
    assert not list(tmp_path.glob("*.part"))


def test_download_rejects_non_allowlisted_url_upfront(tmp_path):
    with pytest.raises(UpdateError):
        download_file("http://evil.example/a.exe", tmp_path / "a.exe", timeout=5,
                      allowed_hosts=GITHUB_HOSTS, user_agent="t")


def test_download_truncated_body_fails(server, tmp_path):
    with pytest.raises(UpdateError):
        download_file(f"{server.base}/truncated", tmp_path / "t.exe", timeout=5,
                      allowed_hosts=GITHUB_HOSTS, user_agent="t")
    assert not (tmp_path / "t.exe").exists()


def test_verify_download_sha256_size_and_pe_header(tmp_path):
    path = tmp_path / "a.exe"
    path.write_bytes(PE_STUB)
    assert verify_download(path, Asset("a.exe", "u", len(PE_STUB), PE_STUB_SHA)) == "sha256"
    assert verify_download(path, Asset("a.exe", "u", 0, "")) == "tls-only"  # 源无 digest
    with pytest.raises(UpdateError, match="sha256"):
        verify_download(path, Asset("a.exe", "u", 0, "0" * 64))
    with pytest.raises(UpdateError, match="大小"):
        verify_download(path, Asset("a.exe", "u", 999, PE_STUB_SHA))


def test_verify_download_rejects_non_pe_payload(tmp_path):
    path = tmp_path / "a.exe"
    path.write_bytes(b"#!/bin/sh")
    with pytest.raises(UpdateError, match="可执行"):
        verify_download(path, Asset("a.exe", "u", 0, hashlib.sha256(b"#!/bin/sh").hexdigest()))


# ---------- 服务状态机 ----------

def _wait_state(svc: UpdateService, states: set[str], timeout: float = 5.0) -> str:
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = svc.status()["state"]
        if state in states:
            return state
        time.sleep(0.02)
    return svc.status()["state"]


def test_check_reports_latest_and_can_apply(server, tmp_path):
    server.release = server.release_for(NEXT_VERSION)
    svc = _service(server, tmp_path)
    result = svc.check()
    assert result["has_update"] is True and result["can_apply"] is True
    assert result["latest"]["version"] == NEXT_VERSION
    assert result["latest"]["windows"]["url"].startswith(server.base)
    assert result["source"] == f"github:{OWNER_REPO}" and result["error"] == ""
    # 缓存：窗口期内不再打更新源
    assert server.hits, "首次检查应访问更新源"
    hits = len(server.hits)
    svc.check()
    assert len(server.hits) == hits
    svc.check(force=True)
    assert len(server.hits) == hits + 1


def test_download_requests_binary_accept_header(server, tmp_path):
    """资产走 API 地址时必须声明 octet-stream（否则 GitHub 返回元数据 JSON）。"""
    server.files["x.exe"] = PE_STUB
    accept: list[str] = []
    orig = server.httpd.RequestHandlerClass.do_GET

    def spy(self):
        accept.append(self.headers.get("Accept", ""))
        orig(self)

    server.httpd.RequestHandlerClass.do_GET = spy
    try:
        download_file(f"{server.base}/asset/x.exe", tmp_path / "x.exe", timeout=5,
                      allowed_hosts=GITHUB_HOSTS, user_agent="t")
    finally:
        server.httpd.RequestHandlerClass.do_GET = orig
    assert accept and accept[0] == "application/octet-stream"


def test_check_when_already_latest(server, tmp_path):
    server.release = server.release_for("1.1.4")
    svc = _service(server, tmp_path)
    result = svc.check()
    assert result["has_update"] is False and result["can_apply"] is False
    assert result["latest"]["version"] == "1.1.4" and result["error"] == ""


def test_check_survives_source_errors(server, tmp_path):
    server.release = None  # 404
    svc = _service(server, tmp_path)
    result = svc.check()
    assert result["has_update"] is False and "404" in result["error"]
    svc.cfg.api_base = "http://127.0.0.1:1"  # 连接被拒
    result = svc.check(force=True)
    assert result["has_update"] is False and result["error"]
    with pytest.raises(UpdateError):
        svc.apply()


def test_check_disabled_by_config(server, tmp_path):
    server.release = server.release_for(NEXT_VERSION)
    svc = _service(server, tmp_path)
    svc.cfg.enabled = False
    assert "停用" in svc.check()["error"]
    assert server.hits == []


def test_source_mode_only_reports_without_apply(server, tmp_path):
    server.release = server.release_for(NEXT_VERSION)
    svc = _service(server, tmp_path, install_supported=False)
    result = svc.check()
    assert result["has_update"] is True and result["can_apply"] is False
    assert "手动下载" in result["apply_reason"]
    with pytest.raises(UpdateError, match="手动下载"):
        svc.apply()


def test_android_mode_defers_to_native_plugin(tmp_path):
    svc = UpdateService(current_version="1.1.4", cfg=UpdateConfigView(api_base="http://127.0.0.1:1"),
                        data_dir=tmp_path, install_supported=False, network_supported=False)
    result = svc.check()
    assert result["mode"] == "native" and result["supported"] is False
    assert result["error"] == ""  # 未发起网络请求


def test_apply_full_pipeline_and_loop_guard(server, tmp_path, no_exit):
    server.release = server.release_for(NEXT_VERSION)
    launched: list[str] = []
    svc = _service(server, tmp_path, launcher=lambda p: launched.append(p.name))
    svc.check()
    status = svc.apply()
    assert status["state"] in ("downloading", "verifying")
    assert _wait_state(svc, {"restarting", "failed"}) == "restarting", svc.status()

    assert launched == [NEXT_SETUP]
    assert (tmp_path / "data" / "updates" / launched[0]).read_bytes() == PE_STUB
    assert svc.status()["integrity"] == "sha256"
    state = json.loads((tmp_path / "data" / "update_state.json").read_text(encoding="utf-8"))
    assert state["pending_target"] == NEXT_VERSION
    time.sleep(1.5)  # 退出钩子延后 1.2s 触发（给前端留出读取终态的时间）
    assert no_exit == ["exit"]
    with pytest.raises(UpdateError, match="进行中"):
        svc.apply()  # 安装器已在运行，不允许重复触发

    # 重启后仍是旧版本（安装未生效）→ 停用该版本的一键更新，防死循环
    again = _service(server, tmp_path)
    result = again.check()
    assert result["has_update"] is True and result["can_apply"] is False
    assert "未生效" in result["apply_reason"] and NEXT_VERSION in result["warning"]
    with pytest.raises(UpdateError, match="未生效"):
        again.apply()

    # 重启后版本已到目标 → 状态清空
    upgraded = _service(server, tmp_path, current_version=NEXT_VERSION)
    assert upgraded.check()["warning"] == ""
    assert not (tmp_path / "data" / "update_state.json").exists()


def test_apply_fails_closed_on_hash_mismatch(server, tmp_path, no_exit):
    server.release = server.release_for(NEXT_VERSION, digest="sha256:" + "0" * 64)
    launched: list[str] = []
    svc = _service(server, tmp_path, launcher=lambda p: launched.append(p.name))
    svc.check()
    svc.apply()
    assert _wait_state(svc, {"failed", "restarting"}) == "failed"
    assert "sha256" in svc.status()["error"]
    assert launched == []  # 校验失败绝不启动安装器
    assert not (tmp_path / "data" / "update_state.json").exists()


def test_apply_reports_launcher_cancel(server, tmp_path, no_exit):
    server.release = server.release_for(NEXT_VERSION)

    def cancelled(_path):
        raise UpdateError("已取消管理员授权，更新未安装")

    svc = _service(server, tmp_path, launcher=cancelled)
    svc.check()
    svc.apply()
    assert _wait_state(svc, {"failed"}) == "failed"
    assert "取消" in svc.status()["error"]
    # 启动失败：不写 pending（不算"安装未生效"），退出钩子不触发
    assert no_exit == []
    assert not (tmp_path / "data" / "update_state.json").exists()


def test_apply_rejects_unconventional_asset_name(server, tmp_path, no_exit):
    server.release = server.release_for(NEXT_VERSION, asset_name="evil-setup.exe")
    svc = _service(server, tmp_path)
    result = svc.check()
    assert result["latest"]["windows"] is None  # 不符合命名约定的资产不会被选用
    with pytest.raises(UpdateError, match="未提供"):
        svc.apply()


def test_manifest_url_takes_precedence(server, tmp_path):
    server.release = server.release_for("9.9.9")
    svc = _service(server, tmp_path)
    svc.cfg.manifest_url = f"{server.base}/latest.json"
    assert svc.check()["latest"]["version"] == "9.9.9"
    assert svc.check()["source"] == "manifest"


def test_exit_app_invokes_registered_hook(monkeypatch):
    """真实 _exit_app：先调桌面壳注册的退出钩子（兜底硬退出定时器推到 1 小时后）。"""
    events: list[str] = []
    monkeypatch.setattr(UpdateService, "EXIT_FALLBACK_SECONDS", 3600.0)
    monkeypatch.setattr(updater_module, "EXIT_HOOK", lambda: events.append("hook"))
    UpdateService._exit_app()
    assert events == ["hook"]


def test_exit_app_tolerates_failing_hook(monkeypatch):
    monkeypatch.setattr(UpdateService, "EXIT_FALLBACK_SECONDS", 3600.0)
    monkeypatch.setattr(updater_module, "EXIT_HOOK",
                        lambda: (_ for _ in ()).throw(RuntimeError("window gone")))
    UpdateService._exit_app()  # 钩子抛错不外泄；硬退出兜底仍已排程


# ---------- HTTP 接口与守卫 ----------

def _settings(tmp_path, api_base: str) -> Settings:
    settings = Settings(db_path=str(tmp_path / "u.db"))
    settings.app.demo_mode = True
    settings.update.api_base = api_base
    settings.update.check_interval_minutes = 0
    return settings


@pytest.fixture()
def api(tmp_path, server, monkeypatch, no_exit):
    assert no_exit == []  # 任何 apply 路径都不得真的退出测试进程，也不得真的提权启动安装器
    import backend.app as app_module

    monkeypatch.setattr(app_module, "load_key", lambda *a, **k: "")
    monkeypatch.setattr(app_module, "missing_required_keys", lambda *a, **k: [])
    # 启动器换成空操作：真的 ShellExecute("runas") 会弹系统对话框，后台线程会卡在 shell32 里
    # 直到进程结束（退出时偶发 access violation）
    monkeypatch.setattr(updater_module, "launch_installer", lambda path, args=(): None)
    server.release = server.release_for(NEXT_VERSION)
    app = create_app(_settings(tmp_path, server.base))
    with TestClient(app) as client:
        yield client, app.state.ctx


HDRS = {"X-Requested-With": UPDATE_REQUEST_HEADER}


def test_update_check_endpoint(api):
    client, _ = api
    body = client.get("/api/update/check").json()
    assert body["has_update"] is True and body["latest"]["version"] == NEXT_VERSION
    assert body["current_version"] == APP_VERSION
    assert body["runtime"] == "source"  # 测试进程非打包态：只提示
    assert body["can_apply"] is False
    assert "手动下载" in body["apply_reason"]


def test_update_apply_requires_guard_header(api):
    client, ctx = api
    ctx.updater.install_supported = True
    assert client.post("/api/update/apply").status_code == 403
    assert client.post("/api/update/apply", headers={"X-Requested-With": "x"}).status_code == 403
    # 带对请求头后进入业务校验（当前尚未检查 → 触发检查后进入下载）
    resp = client.post("/api/update/apply", headers=HDRS)
    assert resp.status_code == 200 and resp.json()["state"] in ("downloading", "verifying")
    # 等后台线程走完下载与校验、停在启动安装器这一步（fixture 里是空操作），不与 fixture 清理抢跑
    assert _wait_state(ctx.updater, {"restarting", "failed"}) == "restarting", ctx.updater.status()


def test_update_apply_conflict_is_reported_as_409(api):
    """安装器已在运行时再次触发 → 业务冲突（409），而不是 500。"""
    client, ctx = api
    ctx.updater.install_supported = True
    assert client.post("/api/update/apply", headers=HDRS).status_code == 200
    assert _wait_state(ctx.updater, {"restarting", "failed"}) == "restarting", ctx.updater.status()
    again = client.post("/api/update/apply", headers=HDRS)
    assert again.status_code == 409 and "进行中" in again.json()["detail"]


def test_update_endpoints_reject_non_loopback_host(api):
    """DNS 重绑定：客户端地址看似回环，但 Host 指向外部域名 → 拒绝。"""
    client, ctx = api
    ctx.updater.install_supported = True
    assert client.post("/api/update/apply", headers={**HDRS, "host": "evil.example"}).status_code == 403
    assert client.get("/api/update/status", headers={"host": "evil.example"}).status_code == 403
    assert client.post("/api/update/apply", headers={**HDRS, "host": "192.168.1.5:8765"}).status_code == 403


def test_update_endpoints_reject_non_loopback_client(api, monkeypatch):
    import backend.app as app_module

    client, ctx = api
    ctx.updater.install_supported = True
    monkeypatch.setattr(app_module, "LOOPBACK_CLIENTS", frozenset({"127.0.0.1", "::1"}))
    assert client.post("/api/update/apply", headers=HDRS).status_code == 403
    # 检查接口对任意客户端可读（只含公开的发布信息），但非回环客户端不能强制刷新
    assert client.get("/api/update/check", params={"force": "true"}).status_code == 200


def test_update_status_idle_shape(api):
    client, _ = api
    body = client.get("/api/update/status", headers=HDRS).json()
    assert body == {"state": "idle", "received": 0, "total": 0, "message": "", "error": "", "target": ""}


def test_open_link_endpoint_allows_release_page_only(api, monkeypatch):
    client, ctx = api
    opened: list[str] = []
    monkeypatch.setattr(updater_module.webbrowser if hasattr(updater_module, "webbrowser")
                        else __import__("webbrowser"), "open",
                        lambda url, new=0: opened.append(url) or True)
    ok = client.post("/api/update/open", headers=HDRS,
                     json={"url": "https://github.com/ClassTechStar/Oh-EcoFin-Agent/releases/tag/1.1.5"})
    assert ok.status_code == 200 and ok.json() == {"ok": True}
    for bad in ("https://evil.example/apk", "http://192.168.1.5/x", "file:///C:/Windows/system32/calc.exe",
                "javascript:alert(1)"):
        assert client.post("/api/update/open", headers=HDRS, json={"url": bad}).status_code == 400, bad
    assert client.post("/api/update/open", json={"url": "https://github.com/x"}).status_code == 403
    assert opened == ["https://github.com/ClassTechStar/Oh-EcoFin-Agent/releases/tag/1.1.5"]


def test_loopback_sets_are_explicit():
    assert {"127.0.0.1", "::1"} <= set(LOOPBACK_HOSTS)
    assert "0.0.0.0" not in LOOPBACK_HOSTS and "localhost.evil.example" not in LOOPBACK_HOSTS
