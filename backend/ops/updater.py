"""应用内更新（v1.1.5）：检查 → 下载校验 → 静默安装并重启（Windows 桌面安装版）。

更新源默认 GitHub Release：``{api_base}/repos/{repo}/releases/latest``，按资产名约定
定位平台安装包（与发版清单一致，无需额外维护清单文件）：

- Windows：``OhEcoFinAgent-Setup-<版本>.exe``
- Android：``OhEcoFin-Agent-<版本>.apk``（由原生 Capacitor 插件下载并拉起系统安装器，
  本模块在 Android 上只报告 ``mode=native``，不发起网络请求）

安全纪律：
1. 安装类接口仅回环地址 + 回环 Host + 自定义请求头可达（防局域网误触发与 DNS 重绑定）；
2. 下载地址与每一跳重定向都必须命中 https + 主机白名单（GitHub 域 + 配置的镜像域），
   明文 http 仅放行回环地址（本地镜像/测试）；
3. 源提供 digest 时强制 sha256 校验；下载物必须是 PE 可执行（MZ 头）且文件名符合约定；
4. 仅打包态（PyInstaller ``sys.frozen``）可执行安装；源码/容器形态只提示并给出下载页；
5. 防更新死循环：启动安装器前落盘 ``pending_target``，下次启动版本未变即停用一键更新。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_API_BASE = "https://api.github.com"
DEFAULT_REPO = "ClassTechStar/Oh-EcoFin-Agent"
#: GitHub Release 资产下载链路涉及的主机（api → github.com → 跳转到对象存储）
GITHUB_HOSTS = (
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
)
WINDOWS_ASSET_RE = re.compile(r"^OhEcoFinAgent-Setup-[0-9A-Za-z.\-()+]+\.exe$", re.I)
ANDROID_ASSET_RE = re.compile(r"^OhEcoFin-Agent-[0-9A-Za-z.\-()+]+\.apk$", re.I)
#: 安装类接口放行的客户端地址（testclient 供 TestClient 走全链路）
LOOPBACK_CLIENTS = frozenset({"127.0.0.1", "::1", "testclient"})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "testserver"})
#: 安装类 POST 必须携带的请求头值（强制跨域预检，阻断 CSRF）
UPDATE_REQUEST_HEADER = "oh-ecofin-update"
#: /UPDATERESTART=1 由安装脚本 [Code] 读取，装完以原用户身份重启应用；
#: /NORESTARTAPPLICATIONS 关闭 Restart Manager 的自动重启，避免与它重复拉起两个实例
INSTALLER_ARGS = ("/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
                  "/NORESTARTAPPLICATIONS", "/UPDATERESTART=1")
#: 应用退出钩子：桌面壳注册「关闭窗口」，更新器启动安装器后调用；缺失时硬退出兜底
EXIT_HOOK: Any = None
_MAX_MANIFEST_BYTES = 2 * 1024 * 1024
_VERSION_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?(?:\.(\d+))?")
_PRERELEASE_RE = re.compile(r"\s*[-_. ]?(alpha|beta|rc|pre|preview|dev|a|b)(?![a-z])", re.I)


class UpdateError(Exception):
    """更新流程中可向用户展示的错误。"""


# ---------- 版本比较 ----------

def parse_version(text: str) -> tuple[int, ...] | None:
    """从 tag / 版本串解析版本（v1.1.4、1.1.4、1.1.4-node 均可）。

    归一为 5 元组：(major, minor, patch, build, is_release)；预发布（rc/beta…）低于同号正式版。
    """
    m = _VERSION_RE.search(text or "")
    if not m:
        return None
    parts = [int(g or 0) for g in m.groups()]
    is_release = 0 if _PRERELEASE_RE.match(text[m.end():]) else 1
    return (*parts, is_release)


def format_version(v: tuple[int, ...]) -> str:
    nums = [str(x) for x in v[:4]]
    while len(nums) > 1 and nums[-1] == "0":
        nums.pop()
    return ".".join(nums) + ("" if v[4] else "-pre")


def is_newer(candidate: str, current: str) -> bool:
    c, cur = parse_version(candidate), parse_version(current)
    if c is None or cur is None:
        return False
    return c > cur


def extract_version(*texts: str) -> str:
    """依次从若干候选串中提取版本号数字串（如 'v1.1.4' → '1.1.4'）。"""
    for text in texts:
        v = parse_version(text)
        if v is not None:
            return format_version(v)
    return ""


# ---------- 发布信息解析 ----------

@dataclass
class Asset:
    name: str
    url: str
    size: int = 0
    sha256: str = ""

    def to_dict(self) -> dict:
        return {"name": self.name, "url": self.url, "size": self.size,
                "sha256": self.sha256 or None}


@dataclass
class ReleaseInfo:
    version: str
    title: str = ""
    notes: str = ""
    html_url: str = ""
    published_at: str = ""
    tag: str = ""
    windows: Asset | None = None
    android: Asset | None = None

    def to_dict(self) -> dict:
        return {
            "version": self.version, "title": self.title, "notes": self.notes,
            "html_url": self.html_url, "published_at": self.published_at,
            "tag": self.tag,
            "windows": self.windows.to_dict() if self.windows else None,
            "android": self.android.to_dict() if self.android else None,
        }


def _digest(value: Any) -> str:
    """GitHub 资产 digest 形如 'sha256:<hex>'；兼容裸 hex。非 sha256 算法视为未知。"""
    text = str(value or "").strip().lower()
    if text.startswith("sha256:"):
        text = text[7:]
    return text if re.fullmatch(r"[0-9a-f]{64}", text) else ""


def _asset(raw: Any, pattern: re.Pattern) -> Asset | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "")
    # GitHub 的 url 是资产元数据接口（默认返回 JSON）；browser_download_url 才是下载地址
    url = str(raw.get("browser_download_url") or raw.get("url") or "")
    if not pattern.match(name) or not url:
        return None
    return Asset(name=name, url=url, size=int(raw.get("size") or 0),
                 sha256=_digest(raw.get("digest") or raw.get("sha256")))


def pick_asset(assets: list[Any], pattern: re.Pattern, version: str = "") -> Asset | None:
    """按命名约定挑安装包；同名多份时优先文件名内含本次版本号的那份。"""
    found = [a for a in (_asset(x, pattern) for x in assets) if a is not None]
    if not found:
        return None
    preferred = [a for a in found if version and version in a.name]
    return (preferred or found)[0]


def parse_release(data: dict) -> ReleaseInfo:
    if not isinstance(data, dict):
        raise UpdateError("更新源返回格式异常")
    tag = str(data.get("tag_name") or data.get("tag") or "")
    version = extract_version(tag, str(data.get("version") or ""),
                              str(data.get("name") or ""))
    if not version:
        raise UpdateError("更新源未提供可识别的版本号")
    assets = data.get("assets") or []
    return ReleaseInfo(
        version=version,
        title=str(data.get("name") or tag or version),
        notes=str(data.get("body") or data.get("notes") or "")[:8000],
        html_url=str(data.get("html_url") or ""),
        published_at=str(data.get("published_at") or ""),
        tag=tag,
        windows=pick_asset(assets, WINDOWS_ASSET_RE, version),
        android=pick_asset(assets, ANDROID_ASSET_RE, version),
    )


# ---------- 网络：白名单 + 重定向逐跳校验 ----------

def host_allowed(host: str, allowed_hosts: tuple[str, ...] | list[str]) -> bool:
    host = (host or "").lower()
    return any(host == a or host.endswith("." + a) for a in allowed_hosts)


def is_url_allowed(url: str, allowed_hosts: tuple[str, ...] | list[str]) -> bool:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme == "https":
        return host_allowed(host, allowed_hosts)
    # 明文仅放行回环（本地镜像 / 自动化测试）；外网一律要求 TLS
    return parts.scheme == "http" and host in ("127.0.0.1", "localhost", "::1")


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_hosts: tuple[str, ...]):
        super().__init__()
        self.allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_url_allowed(newurl, self.allowed_hosts):
            target = urllib.parse.urlsplit(newurl).hostname
            raise UpdateError(f"重定向目标不在允许的主机白名单内：{target}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def build_opener(allowed_hosts: tuple[str, ...]) -> urllib.request.OpenerDirector:
    handlers: list[Any] = [_SafeRedirectHandler(allowed_hosts)]
    try:
        handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    except Exception:  # 无系统证书库的极端环境：退回默认处理器
        logger.debug("ssl 默认上下文创建失败，使用默认 HTTPS 处理器", exc_info=True)
    return urllib.request.build_opener(*handlers)


def _friendly_http_error(e: Exception, url: str, *, downloading: bool = False) -> UpdateError:
    """把网络异常翻译成可向用户展示的一句话（查询与下载两个阶段措辞不同）。"""
    host = urllib.parse.urlsplit(url).hostname
    if isinstance(e, urllib.error.HTTPError):
        if downloading:
            return UpdateError(f"安装包下载失败（HTTP {e.code}）")
        if e.code == 404:
            return UpdateError("更新源上还没有可用的正式版本（404）")
        if e.code == 403:
            return UpdateError("更新源限流（403），请稍后再试")
        return UpdateError(f"更新源返回 HTTP {e.code}")
    if downloading:
        return UpdateError(f"安装包下载中断（{host}），请检查网络后重试")
    return UpdateError(f"无法连接更新源（{host}）")


def http_get_json(url: str, *, timeout: float, allowed_hosts: tuple[str, ...],
                  user_agent: str) -> dict:
    if not is_url_allowed(url, allowed_hosts):
        raise UpdateError(f"更新源地址不在允许的主机白名单内：{url}")
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json, application/json",
        "User-Agent": user_agent,
    })
    try:
        with build_opener(allowed_hosts).open(req, timeout=timeout) as resp:
            raw = resp.read(_MAX_MANIFEST_BYTES + 1)
    except UpdateError:
        raise
    except Exception as e:
        raise _friendly_http_error(e, url) from e
    if len(raw) > _MAX_MANIFEST_BYTES:
        raise UpdateError("更新源响应过大，已拒绝解析")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise UpdateError("更新源返回的内容不是合法 JSON") from e
    if not isinstance(data, dict):
        raise UpdateError("更新源返回格式异常")
    return data


def download_file(url: str, dest: Path, *, timeout: float, allowed_hosts: tuple[str, ...],
                  user_agent: str, on_progress: Any = None) -> None:
    """流式下载到 dest（先写 .part 再原子替换）；每一跳重定向都过白名单。"""
    if not is_url_allowed(url, allowed_hosts):
        raise UpdateError(f"下载地址不在允许的主机白名单内：{url}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={
        "User-Agent": user_agent,
        # 走 GitHub 资产 API 地址时，必须显式要二进制（否则返回元数据 JSON）
        "Accept": "application/octet-stream",
    })
    received = 0
    try:
        with build_opener(allowed_hosts).open(req, timeout=timeout) as resp, \
                open(tmp, "wb") as fh:
            total = int(resp.headers.get("Content-Length") or 0)
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
                received += len(chunk)
                if on_progress:
                    on_progress(received, total)
        if total and received != total:
            raise UpdateError(f"下载不完整（{received}/{total} 字节）")
        os.replace(tmp, dest)
    except UpdateError:
        tmp.unlink(missing_ok=True)
        raise
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise _friendly_http_error(e, url, downloading=True) from e


def verify_download(path: Path, asset: Asset) -> str:
    """校验下载物：sha256（源提供 digest 时强制）+ 大小 + PE 头。返回完整性口径。"""
    data = path.read_bytes()
    if asset.sha256:
        actual = hashlib.sha256(data).hexdigest()
        if actual != asset.sha256:
            raise UpdateError("安装包 sha256 校验失败，已放弃安装（文件可能损坏或被篡改）")
        integrity = "sha256"
    else:
        integrity = "tls-only"
    if asset.size and len(data) != asset.size:
        raise UpdateError(f"安装包大小不符（{len(data)} 字节，预期 {asset.size}）")
    if not data[:2] == b"MZ":
        raise UpdateError("下载物不是有效的 Windows 可执行文件，已放弃安装")
    return integrity


def open_external(url: str, allowed_hosts: tuple[str, ...]) -> None:
    """用系统浏览器打开发布页/下载页（仅白名单 https 地址；桌面壳内 window.open 行为不可控）。"""
    if not is_url_allowed(url, allowed_hosts):
        raise UpdateError("链接不在允许的主机白名单内")
    import webbrowser

    if not webbrowser.open(url, new=2):
        raise UpdateError("无法调用系统浏览器，请手动访问：" + url)


# ---------- 安装器启动（提权） ----------

def launch_installer(path: Path, args: tuple[str, ...] = INSTALLER_ARGS) -> None:
    """以管理员身份启动安装器（UAC 由系统弹出；用户取消 → UpdateError）。"""
    if os.name != "nt":
        raise UpdateError("应用内安装仅支持 Windows")
    import ctypes
    from ctypes import wintypes

    class _SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG),
            ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE), ("lpIDList", wintypes.LPVOID),
            ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_SHELLEXECUTEINFOW)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    sei = _SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(sei)
    sei.fMask = 0x40  # SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb = "runas"
    sei.lpFile = str(path)
    sei.lpParameters = " ".join(args)
    sei.nShow = 1  # SW_SHOWNORMAL（/SILENT 下安装器显示进度窗）
    if not shell32.ShellExecuteExW(ctypes.byref(sei)):
        code = ctypes.get_last_error()
        if code == 1223:  # ERROR_CANCELLED：用户在 UAC 确认框点了「否」
            raise UpdateError("已取消管理员授权，更新未安装")
        raise UpdateError(f"无法启动安装器（系统错误 {code}）")
    if sei.hProcess:
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle(sei.hProcess)


# ---------- 更新服务 ----------

def _now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class UpdateConfigView:
    """UpdateService 依赖的配置切片（与 config.UpdateConfig 字段同名）。"""

    enabled: bool = True
    repo: str = DEFAULT_REPO
    api_base: str = DEFAULT_API_BASE
    manifest_url: str = ""
    timeout_seconds: float = 8.0
    check_interval_minutes: int = 60
    allowed_hosts: list[str] | None = None


class UpdateService:
    """单实例更新服务：check（线程安全、带缓存）/ apply（后台线程）/ status。"""

    BUSY_STATES = frozenset({"downloading", "verifying", "installing", "restarting"})
    #: 退出钩子发出后，兜底硬退出的等待秒数（窗口未关闭时保证让位给安装器）
    EXIT_FALLBACK_SECONDS = 4.0

    def __init__(self, *, current_version: str, cfg: UpdateConfigView | Any,
                 data_dir: str | Path, install_supported: bool = False,
                 network_supported: bool = True, fetch_json: Any = None,
                 downloader: Any = None, launcher: Any = None):
        self.current_version = current_version
        self.cfg = cfg
        self.data_dir = Path(data_dir)
        self.install_supported = bool(install_supported)
        self.network_supported = bool(network_supported)
        self.user_agent = f"OhEcoFin-Agent/{current_version}"
        self.allowed_hosts: tuple[str, ...] = tuple(
            dict.fromkeys((*GITHUB_HOSTS, *(getattr(cfg, "allowed_hosts", None) or []))))
        # 可注入的协作对象（测试用本地 HTTP 服务替换，不打真实 GitHub）
        self._fetch_json = fetch_json or (
            lambda url: http_get_json(url, timeout=self.cfg.timeout_seconds,
                                      allowed_hosts=self.allowed_hosts,
                                      user_agent=self.user_agent))
        self._open_external = lambda url: open_external(url, self.allowed_hosts)
        self._downloader = downloader or (
            lambda url, dest, cb: download_file(
                url, dest, timeout=max(self.cfg.timeout_seconds, 30.0),
                allowed_hosts=self.allowed_hosts, user_agent=self.user_agent,
                on_progress=cb))
        self._launcher = launcher or launch_installer
        self._lock = threading.Lock()
        self._status: dict[str, Any] = {"state": "idle", "received": 0, "total": 0,
                                        "message": "", "error": "", "target": ""}
        self._cached: dict | None = None
        self._cached_at = 0.0
        self._release: ReleaseInfo | None = None
        self._blocked_target = ""

    # ---------- 状态文件（防死循环） ----------

    @property
    def state_path(self) -> Path:
        return self.data_dir / "update_state.json"

    def _read_state(self) -> dict:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_state(self, state: dict) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            if state:
                self.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                           encoding="utf-8")
            else:
                self.state_path.unlink(missing_ok=True)
        except OSError:
            logger.exception("更新状态落盘失败（不影响使用）")

    def _reconcile_pending(self) -> str:
        """启动检查时核对上次安装结果：目标版本未生效 → 记为失败并停用该版本的一键更新。"""
        if not self.install_supported:
            return ""
        state = self._read_state()
        target = str(state.get("pending_target") or "")
        if target and parse_version(target) == parse_version(self.current_version):
            self._write_state({})  # 更新成功
            return ""
        failed = target or str(state.get("failed_target") or "")
        if not failed:
            self._blocked_target = ""
            return ""
        current, target_v = parse_version(self.current_version), parse_version(failed)
        if target:
            logger.warning("上次自动更新到 %s 未生效（当前 %s）", target, self.current_version)
            self._write_state({"failed_target": target,
                               "failed_at": state.get("started_at", "")})
        if current is not None and target_v is not None and current >= target_v:
            self._write_state({})  # 当前版本已达到/超过曾失败的目标（如手动升级成功）
            self._blocked_target = ""
            return ""
        self._blocked_target = failed
        return (f"上次自动更新到 {failed} 未生效，该版本已停用一键更新，"
                "请手动下载安装包。")

    # ---------- 检查 ----------

    def _base(self) -> dict:
        return {
            "supported": self.install_supported or self.network_supported,
            "mode": "native" if not self.network_supported else "installer",
            "enabled": bool(getattr(self.cfg, "enabled", True)),
            "current_version": self.current_version,
            "runtime": "packaged" if self.install_supported else "source",
            "has_update": False,
            "latest": None,
            "can_apply": False,
            "apply_reason": "",
            "source": ("manifest" if getattr(self.cfg, "manifest_url", "")
                       else f"github:{self.cfg.repo}"),
            "checked_at": _now_iso(),
            "error": "",
            "warning": "",
        }

    def _latest_url(self) -> str:
        manifest = str(getattr(self.cfg, "manifest_url", "") or "")
        if manifest:
            return manifest
        return f"{str(self.cfg.api_base).rstrip('/')}/repos/{self.cfg.repo}/releases/latest"

    def _perform_check(self) -> dict:
        result = self._base()
        if not getattr(self.cfg, "enabled", True):
            result["error"] = "应用内更新已停用（update.enabled=false）"
            return result
        if not self.network_supported:
            return result  # Android：由原生插件负责检查与安装
        result["warning"] = self._reconcile_pending()
        release = parse_release(self._fetch_json(self._latest_url()))
        result["latest"] = release.to_dict()
        if not is_newer(release.version, self.current_version):
            return result  # 已是最新
        result["has_update"] = True
        asset = release.windows
        reason = ""
        if not self.install_supported:
            reason = "当前为源码/容器运行形态，请手动下载安装包"
        elif asset is None:
            reason = "该版本未提供 Windows 安装包"
        elif self._blocked_target == release.version:
            reason = result["warning"]
        result["apply_reason"] = reason
        result["can_apply"] = not reason
        self._release = release
        return result

    def check(self, force: bool = False) -> dict:
        """检查更新（阻塞至多 timeout 秒）。结果按 check_interval_minutes 缓存；force 跳过缓存。"""
        ttl = max(int(getattr(self.cfg, "check_interval_minutes", 60)), 0) * 60
        with self._lock:
            cached = self._cached
            fresh = cached is not None and time.time() - self._cached_at < ttl
        if fresh and not force:
            return dict(cached)
        try:
            result = self._perform_check()
        except UpdateError as e:
            result = self._base()
            result["error"] = str(e)
        except Exception as e:  # 网络/解析的任何意外都不得影响主应用
            logger.exception("检查更新异常")
            result = self._base()
            result["error"] = f"检查更新失败：{type(e).__name__}"
        with self._lock:
            self._cached, self._cached_at = result, time.time()
        return dict(result)

    # ---------- 安装 ----------

    def _set(self, **fields: Any) -> None:
        with self._lock:
            self._status.update(fields)

    def status(self) -> dict:
        with self._lock:
            return dict(self._status)

    def open_link(self, url: str) -> None:
        self._open_external(str(url or ""))

    def apply(self) -> dict:
        """后台执行「下载 → 校验 → 启动安装器 → 退出应用」；立即返回当前状态。"""
        if not self.install_supported:
            raise UpdateError("当前运行形态不支持应用内安装，请手动下载安装包")
        if self._release is None:
            result = self.check(force=True)
            if result.get("error"):
                raise UpdateError(result["error"])
        with self._lock:
            if self._status["state"] in self.BUSY_STATES:
                raise UpdateError("更新正在进行中，请稍候")
        release = self._release
        if release is None or not is_newer(release.version, self.current_version):
            raise UpdateError("当前已是最新版本")
        asset = release.windows
        if asset is None:
            raise UpdateError("该版本未提供 Windows 安装包")
        if self._blocked_target == release.version:
            raise UpdateError("该版本上次自动更新未生效，已停用一键更新，请手动下载安装")
        if not WINDOWS_ASSET_RE.match(asset.name):
            raise UpdateError("安装包文件名不符合约定，已拒绝执行")
        self._set(state="downloading", received=0, total=asset.size, message="正在下载安装包…",
                  error="", target=release.version)
        threading.Thread(target=self._run_apply, name="finagent-update",
                         args=(release, asset), daemon=True).start()
        return self.status()

    def _run_apply(self, release: ReleaseInfo, asset: Asset) -> None:
        """后台线程：下载 → 校验 → 提权启动安装器 → 退出应用。任何一步失败都停在本步。"""
        try:
            dest = self.data_dir / "updates" / asset.name
            self._downloader(asset.url, dest, lambda r, t: self._set(received=r, total=t))

            self._set(state="verifying", message="正在校验安装包…")
            integrity = verify_download(dest, asset)

            self._set(state="installing", message="正在启动安装器（如出现管理员授权提示，请点「是」）")
            self._write_state({"pending_target": release.version,
                               "started_at": _now_iso(), "asset": asset.name})
            self._launcher(dest)
        except UpdateError as e:
            self._fail(str(e))
            return
        except Exception as e:
            logger.exception("应用更新失败")
            self._fail(f"更新失败：{type(e).__name__}: {e}")
            return
        # 仅当安装器已在运行才走到这里：状态文件保留，供下次启动核对安装结果
        self._set(state="restarting", integrity=integrity,
                  message="安装器已启动，应用即将关闭；安装完成后会自动重新打开")
        # 给前端留出读取终态的时间，再关闭窗口；钩子失效则硬退出兜底
        timer = threading.Timer(1.2, self._exit_app)
        timer.daemon = True
        timer.start()

    def _fail(self, error: str) -> None:
        """安装器未启动成功：先清状态文件（不算"安装未生效"），再对外报失败。"""
        self._write_state({})
        self._set(state="failed", error=error, message="更新失败")

    @staticmethod
    def _exit_app() -> None:
        hook = EXIT_HOOK
        if hook is not None:
            try:
                hook()
            except Exception:
                logger.exception("退出钩子执行失败，硬退出")
        fallback = threading.Timer(UpdateService.EXIT_FALLBACK_SECONDS,
                                   lambda: os._exit(0))
        fallback.daemon = True
        fallback.start()
