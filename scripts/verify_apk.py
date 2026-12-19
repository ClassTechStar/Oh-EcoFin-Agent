"""APK 发版校验：签名指纹 / 版本号 / 包名 / 权限 / 最低系统，全部通过才允许分发。

用法（仓库根目录）：
  python scripts/verify_apk.py <apk>            # 人读表格 + SHA-256
  python scripts/verify_apk.py <apk> --json     # 机器可读

依赖 Android SDK build-tools（apksigner / aapt）：依次按 ANDROID_HOME、ANDROID_SDK_ROOT、
%LOCALAPPDATA%\\Android\\Sdk 查找；apksigner 是 Java 程序，需 JAVA_HOME 或 PATH 中有 JDK。

核对口径（与发版清单一致）：
  - 签名证书 SHA-256 == mobile/release-signing.json 固化的指纹，且 APK Signature Scheme v2 生效
  - package == applicationId；versionCode / versionName == mobile/android/app/build.gradle
  - versionName == backend/version.py 的 APP_VERSION；minSdk <= 26（承诺支持 Android 8.0）
  - 权限至少含 INTERNET + REQUEST_INSTALL_PACKAGES（应用内更新）；非 debuggable；含 arm64-v8a
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GRADLE = ROOT / "mobile" / "android" / "app" / "build.gradle"
VARIABLES = ROOT / "mobile" / "android" / "variables.gradle"
PIN = ROOT / "mobile" / "release-signing.json"
SIZE_BUDGET = ROOT / "mobile" / "apk-size-budget.json"
MIN_SUPPORTED_SDK = 26
REQUIRED_PERMISSIONS = {
    "android.permission.INTERNET",
    "android.permission.REQUEST_INSTALL_PACKAGES",
}
_EXE = ".exe" if os.name == "nt" else ""


def find_build_tools() -> Path:
    candidates = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
                  os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk")]
    for base in candidates:
        if not base or not (Path(base) / "build-tools").is_dir():
            continue
        root = Path(base) / "build-tools"
        versions = []
        for child in root.iterdir():
            if child.is_dir() and re.fullmatch(r"\d+(\.\d+)+", child.name) and (child / f"aapt{_EXE}").is_file():
                versions.append((tuple(int(x) for x in child.name.split(".")), child))
        if versions:
            return max(versions)[1]
    raise SystemExit("找不到 Android SDK build-tools：请设置 ANDROID_HOME")


def load_size_budget(path: Path = SIZE_BUDGET) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    baseline = int(data["baseline_bytes"])
    tolerance = float(data.get("tolerance_ratio", 0.02))
    max_bytes = int(data.get("max_bytes") or int(baseline * (1 + tolerance)))
    return {**data, "baseline_bytes": baseline, "max_bytes": max_bytes}


def check_size_budget(size: int, budget: dict | None = None) -> tuple[bool, str]:
    """S5-T11 APK 体积预算：超预算即禁止分发。"""
    budget = budget or load_size_budget()
    max_bytes = int(budget["max_bytes"])
    ok = int(size) <= max_bytes
    detail = (f"{int(size)} / 预算 {max_bytes} 字节"
              f"（基线 {budget['baseline_bytes']}，允许 +{budget.get('tolerance_ratio', 0.02):.0%}）")
    return ok, detail


def run(*cmd: str) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise SystemExit(f"命令失败（exit={proc.returncode}）：{' '.join(cmd)}\n{proc.stderr.strip()}")
    return proc.stdout


def gradle_values() -> dict[str, str]:
    text = GRADLE.read_text(encoding="utf-8")
    vars_text = VARIABLES.read_text(encoding="utf-8")
    out = {}
    for key, pattern in (
        ("applicationId", r'^\s*applicationId\s+"([^"]+)"'),
        ("versionCode", r"^\s*versionCode\s+(\d+)"),
        ("versionName", r'^\s*versionName\s+"([^"]+)"'),
    ):
        m = re.search(pattern, text, re.M)
        if not m:
            raise SystemExit(f"build.gradle 缺少 {key}")
        out[key] = m.group(1)
    m = re.search(r"minSdkVersion\s*=\s*(\d+)", vars_text)
    if not m:
        raise SystemExit("variables.gradle 缺少 minSdkVersion")
    out["minSdk"] = m.group(1)
    return out


def app_version() -> str:
    sys.path.insert(0, str(ROOT))
    from backend.version import APP_VERSION  # noqa: PLC0415 - 单一版本源，延迟导入避免污染 --help
    return APP_VERSION


def parse_badging(apk: Path, bt: Path) -> dict[str, object]:
    out: dict[str, object] = {"permissions": [], "native_code": []}
    for line in run(str(bt / f"aapt{_EXE}"), "dump", "badging", str(apk)).splitlines():
        if line.startswith("package:"):
            for key in ("name", "versionCode", "versionName"):
                m = re.search(rf"{key}='([^']*)'", line)
                out["package" if key == "name" else key] = m.group(1) if m else ""
        elif line.startswith("sdkVersion:"):
            out["minSdk"] = re.search(r"'(\d+)'", line).group(1)
        elif line.startswith("targetSdkVersion:"):
            out["targetSdk"] = re.search(r"'(\d+)'", line).group(1)
        elif line.startswith("uses-permission:"):
            out["permissions"].append(re.search(r"name='([^']+)'", line).group(1))
        elif line.startswith("application-label:"):
            out["label"] = re.search(r"application-label:'(.*)'", line).group(1)
        elif line.startswith("application-debuggable"):
            out["debuggable"] = True
        elif line.startswith("native-code:"):
            out["native_code"] = re.findall(r"'([^']+)'", line)
        elif line.startswith("launchable-activity:"):
            m = re.search(r"label='([^']*)'", line)
            out["launcher_label"] = m.group(1) if m else ""
    return out


def parse_signature(apk: Path, bt: Path) -> dict[str, object]:
    signer = bt / ("apksigner.bat" if os.name == "nt" else "apksigner")
    text = run(str(signer), "verify", "--print-certs", "-v", str(apk))
    out: dict[str, object] = {}
    for line in text.splitlines():
        m = re.match(r"Verified using (v\d(?:\.\d)?) scheme.*: (true|false)", line)
        if m:
            out[m.group(1)] = m.group(2) == "true"
        m = re.search(r"certificate SHA-256 digest: ([0-9a-fA-F]{64})", line)
        if m:
            out["sha256"] = m.group(1).lower()
    return out


def verify(apk: Path) -> tuple[list[tuple[str, bool, str]], dict[str, object]]:
    if not apk.is_file():
        raise SystemExit(f"APK 不存在：{apk}")
    bt = find_build_tools()
    gradle = gradle_values()
    app_ver = app_version()
    pin = json.loads(PIN.read_text(encoding="utf-8"))
    badging = parse_badging(apk, bt)
    sig = parse_signature(apk, bt)
    digest = hashlib.sha256()
    with apk.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)

    checks: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append((name, bool(ok), detail))

    check("签名有效（apksigner verify）", "sha256" in sig, "verify 通过" if "sha256" in sig else "verify 失败")
    check("APK Signature Scheme v2", sig.get("v2") is True,
          ", ".join(f"{k}={'on' if v else 'off'}" for k, v in sig.items() if k != "sha256"))
    check("签名证书指纹 == 固化指纹", sig.get("sha256") == pin["cert_sha256"],
          f"{sig.get('sha256', '?')}（固化 {pin['cert_sha256']}，自 {pin['in_use_since']} 起）")
    check("包名", badging.get("package") == gradle["applicationId"], str(badging.get("package")))
    check("versionCode", badging.get("versionCode") == gradle["versionCode"],
          f"{badging.get('versionCode')}（build.gradle {gradle['versionCode']}）")
    check("versionName == build.gradle == backend/version.py",
          badging.get("versionName") == gradle["versionName"] == app_ver,
          f"{badging.get('versionName')}（build.gradle {gradle['versionName']}，APP_VERSION {app_ver}）")
    min_sdk = int(str(badging.get("minSdk", 0)))
    check("最低系统 <= Android 8.0（API 26）", min_sdk == int(gradle["minSdk"]) <= MIN_SUPPORTED_SDK,
          f"minSdk {min_sdk}，targetSdk {badging.get('targetSdk')}")
    missing = REQUIRED_PERMISSIONS - set(badging["permissions"])
    check("权限含 INTERNET + REQUEST_INSTALL_PACKAGES", not missing,
          ", ".join(badging["permissions"]) if not missing else f"缺少 {sorted(missing)}")
    check("应用名称", badging.get("label") == "哦经金智能体", str(badging.get("label")))
    check("非 debuggable", not badging.get("debuggable"), "release" if not badging.get("debuggable") else "debuggable!")
    check("含 arm64-v8a", "arm64-v8a" in badging["native_code"], " ".join(badging["native_code"]))
    size_ok, size_detail = check_size_budget(apk.stat().st_size)
    check("APK 体积不超预算", size_ok, size_detail)

    summary = {
        "apk": str(apk), "size": apk.stat().st_size, "file_sha256": digest.hexdigest(),
        "size_budget": load_size_budget(),
        "version_code": badging.get("versionCode"), "version_name": badging.get("versionName"),
        "min_sdk": min_sdk, "target_sdk": badging.get("targetSdk"), "cert_sha256": sig.get("sha256"),
        "signature_schemes": {k: v for k, v in sig.items() if k != "sha256"},
        "permissions": badging["permissions"], "native_code": badging["native_code"],
        "label": badging.get("label"), "launcher_label": badging.get("launcher_label"),
        "debuggable": bool(badging.get("debuggable")),
        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
        "passed": all(ok for _, ok, _ in checks),
    }
    return checks, summary


def main() -> int:
    parser = argparse.ArgumentParser(description="APK 发版校验（签名指纹 / 版本号 / 权限 / 最低系统）")
    parser.add_argument("apk", type=Path)
    parser.add_argument("--json", action="store_true", help="输出机器可读的 JSON")
    args = parser.parse_args()
    checks, summary = verify(args.apk)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        for name, ok, detail in checks:
            print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
        print(f"文件: {summary['apk']}")
        print(f"大小: {summary['size']} 字节")
        print(f"SHA-256: {summary['file_sha256']}")
        print("结论: " + ("全部通过，可分发" if summary["passed"] else "存在未通过项，禁止分发"))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
