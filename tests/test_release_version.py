"""发版版本一致性：backend/version.py 是唯一版本来源，其余触点必须与之一致（见 README「发布清单」）。

覆盖的触点：FastAPI version、Windows 安装脚本 MyAppVersion、Android versionName（versionCode 只升不降）、
Node 演示版、README 下载链接，以及安装包命名约定与 Android 签名指纹固化文件。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from backend.ops.updater import ANDROID_ASSET_RE, WINDOWS_ASSET_RE, format_version, parse_version
from backend.version import APP_VERSION

ROOT = Path(__file__).resolve().parent.parent
RELEASE_BASE = "https://github.com/ClassTechStar/Oh-EcoFin-Agent/releases"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_release_version_is_well_formed() -> None:
    parsed = parse_version(APP_VERSION)
    assert parsed is not None and parsed[4] == 1, "正式版本号应为 X.Y.Z"
    assert format_version(parsed) == APP_VERSION


def test_backend_fastapi_uses_single_source() -> None:
    assert "version=APP_VERSION" in _read("backend/app.py")


def test_windows_installer_matches() -> None:
    assert f'#define MyAppVersion "{APP_VERSION}"' in _read("installer/windows/oh-ecofin-agent.iss")


def test_android_version_matches() -> None:
    gradle = _read("mobile/android/app/build.gradle")
    assert f'versionName "{APP_VERSION}"' in gradle
    code = int(re.search(r"^\s*versionCode\s+(\d+)", gradle, re.M).group(1))  # type: ignore[union-attr]
    # 每个发布版本 +1（1.1.5 = 10006 → 1.1.6 = 10007）；只升不降，否则覆盖安装会被系统拒绝
    assert code >= 10005


def test_package_metadata_and_runtime_version_sources_match() -> None:
    import tomllib

    from backend import __version__ as package_version

    pyproject = tomllib.loads(_read("pyproject.toml"))
    frontend_pkg = json.loads(_read("frontend/package.json"))
    frontend_lock = json.loads(_read("frontend/package-lock.json"))
    assert pyproject["project"]["version"] == APP_VERSION
    assert package_version == APP_VERSION
    assert frontend_pkg["version"] == APP_VERSION
    assert frontend_lock["version"] == APP_VERSION
    assert frontend_lock["packages"][""]["version"] == APP_VERSION
    assert "f\"oh-ecofin-agent/{APP_VERSION}\"" in _read("backend/reports/service.py")
    assert 'from backend.version import APP_VERSION' in _read("scripts/mcp_server.py")


def test_node_demo_matches() -> None:
    assert json.loads(_read("backend-node/package.json"))["version"] == APP_VERSION
    assert f"VERSION = '{APP_VERSION}-node'" in _read("backend-node/lib/util.js")


def test_readme_points_at_release() -> None:
    readme = _read("README.md")
    assert f"**v{APP_VERSION}**" in readme
    assert f"{RELEASE_BASE}/tag/{APP_VERSION}" in readme
    assert f"{RELEASE_BASE}/download/{APP_VERSION}/OhEcoFinAgent-Setup-{APP_VERSION}.exe" in readme
    assert f"{RELEASE_BASE}/download/{APP_VERSION}/OhEcoFin-Agent-{APP_VERSION}.apk" in readme


def test_asset_names_match_updater_conventions() -> None:
    assert WINDOWS_ASSET_RE.fullmatch(f"OhEcoFinAgent-Setup-{APP_VERSION}.exe")
    assert ANDROID_ASSET_RE.fullmatch(f"OhEcoFin-Agent-{APP_VERSION}.apk")


def test_release_signing_pin_is_well_formed() -> None:
    pin = json.loads(_read("mobile/release-signing.json"))
    assert re.fullmatch(r"[0-9a-f]{64}", pin["cert_sha256"])
    assert pin["package"] == "club.oh.ecofin.agent"
    assert pin["key_alias"]
