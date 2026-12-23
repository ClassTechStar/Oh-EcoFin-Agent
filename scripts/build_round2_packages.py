#!/usr/bin/env python3
"""第二轮真实构建打包（R2-S15-T02）：拆成独立步骤每次单独工具调用，遵守宿主安全删除预算。

步骤：
  --step pyinstaller : PyInstaller onedir 构建到全新临时目录，校验 PE 头/SHA256 并同步 desktop/dist
  --step installer   : Inno Setup 7 编译 installer/windows/oh-ecofin-agent.iss 生成 Windows 安装包
  --step android     : Android Gradle assembleDebug 尝试构建 debug APK 并跑体积预算校验

每步结果增量写入 docs/reports/round2-packaging.json；工具缺失或失败如实记录，绝不用旧安装包冒充本轮产物。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs/reports/round2-packaging.json"
ISCC = Path(r"C:\Program Files\Inno Setup 7\ISCC.exe")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _load() -> dict:
    if OUT.is_file():
        try:
            return json.loads(OUT.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"task": "R2-S15-T02", "steps": {}}


def _save(data: dict) -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def step_pyinstaller(data: dict) -> dict:
    py = sys.executable
    t0 = time.time()
    tmp = Path(tempfile.mkdtemp(prefix="oe-round2-pyinstaller-"))
    distpath = tmp / "dist"
    workpath = tmp / "build"
    cmd = [py, "-m", "PyInstaller", "desktop/finagent.spec", "--noconfirm",
           "--distpath", str(distpath), "--workpath", str(workpath)]
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                       timeout=900, encoding="utf-8", errors="replace")
    exe = distpath / "finagent" / "finagent.exe"
    res: dict = {"executed": True, "command": " ".join(cmd), "returncode": p.returncode,
                 "seconds": round(time.time() - t0, 2), "fresh_distpath": str(exe),
                 "output_tail": (p.stdout + "\n" + p.stderr)[-1200:]}
    if p.returncode == 0 and exe.is_file():
        blob = exe.read_bytes()
        res.update({"ok": blob[:2] == b"MZ", "bytes": len(blob), "sha256": _sha256(exe),
                    "pe_header": blob[:2].decode("ascii", errors="replace")})
        # 同步到 Inno Setup 预期路径（覆盖写入，不删除既有无关文件）
        target_dir = ROOT / "desktop/dist/finagent"
        if target_dir.is_dir():
            shutil.copytree(exe.parent, target_dir, dirs_exist_ok=True)
            res["synced_to"] = str(target_dir / "finagent.exe")
            res["synced_sha256"] = _sha256(target_dir / "finagent.exe")
        else:
            shutil.copytree(exe.parent, target_dir)
            res["synced_to"] = str(target_dir / "finagent.exe")
            res["synced_sha256"] = _sha256(target_dir / "finagent.exe")
    else:
        res["ok"] = False
        res["reason"] = "PyInstaller 失败或宿主安全删除守卫拦截（见 output_tail）"
    data["steps"]["pyinstaller"] = res
    _save(data)
    return res


def step_installer(data: dict) -> dict:
    t0 = time.time()
    started = time.time()
    setup = ROOT / "installer/windows/out/OhEcoFinAgent-Setup-1.1.6.exe"
    exe = ROOT / "desktop/dist/finagent/finagent.exe"
    if not ISCC.is_file():
        res = {"executed": False, "ok": False, "reason": "未检测到 Inno Setup 7 ISCC.exe",
               "path": str(ISCC)}
    elif not exe.is_file():
        res = {"executed": False, "ok": False, "reason": "缺少 desktop/dist/finagent/finagent.exe（先跑 pyinstaller 步骤）"}
    else:
        cmd = [str(ISCC), "installer\\windows\\oh-ecofin-agent.iss"]
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                           timeout=600, encoding="utf-8", errors="replace")
        fresh = setup.is_file() and setup.stat().st_mtime >= started - 2
        res = {"executed": True, "returncode": p.returncode, "seconds": round(time.time() - t0, 2),
               "freshly_built_this_round": fresh, "output_tail": (p.stdout + "\n" + p.stderr)[-1200:]}
        if p.returncode == 0 and fresh:
            res.update({"ok": True, "path": str(setup), "bytes": setup.stat().st_size,
                        "sha256": _sha256(setup), "pe_header": setup.read_bytes()[:2].decode("ascii")})
        else:
            res["ok"] = False
            res["reason"] = "ISCC 失败或产物非本轮新构建（拒绝把旧安装包冒充本轮产物）"
    data["steps"]["installer"] = res
    _save(data)
    return res


def step_android(data: dict, java_home: str = "") -> dict:
    t0 = time.time()
    gradlew = ROOT / ("mobile/android/gradlew.bat" if os.name == "nt" else "mobile/android/gradlew")
    sdk = Path(os.environ.get("ANDROID_HOME") or os.environ.get("LOCALAPPDATA", "") + r"\Android\Sdk")
    apk = ROOT / "mobile/android/app/build/outputs/apk/debug/app-debug.apk"
    if not gradlew.is_file() or not (sdk / "build-tools").is_dir():
        res = {"executed": False, "ok": False,
               "reason": f"Android SDK/Gradle 不可用（gradlew={gradlew.is_file()}, sdk_build_tools={(sdk / 'build-tools').is_dir()}）"}
    else:
        env = dict(os.environ, ANDROID_HOME=str(sdk), ANDROID_SDK_ROOT=str(sdk))
        if java_home:
            env["JAVA_HOME"] = java_home
        res_java = subprocess.run([str(Path(java_home) / "bin" / "java.exe"), "-version"],
                                  capture_output=True, text=True, timeout=20) if java_home else None
        cmd = (["cmd.exe", "/c", gradlew.name, "assembleDebug", "--no-daemon", "--console=plain"]
               if os.name == "nt" else [str(gradlew), "assembleDebug", "--no-daemon", "--console=plain"])
        try:
            p = subprocess.run(cmd, cwd=ROOT / "mobile/android", env=env,
                               capture_output=True, text=True, timeout=900,
                               encoding="utf-8", errors="replace")
            res = {"executed": True, "returncode": p.returncode,
                   "seconds": round(time.time() - t0, 2),
                   "java_home": java_home,
                   "java_version": (res_java.stderr.splitlines()[0] if res_java and res_java.stderr else ""),
                   "output_tail": (p.stdout + "\n" + p.stderr)[-1800:]}
            if p.returncode == 0 and apk.is_file():
                res.update({"ok": True, "path": str(apk), "bytes": apk.stat().st_size,
                            "sha256": _sha256(apk), "zip_header": apk.read_bytes()[:2].decode("ascii")})
                chk = subprocess.run([sys.executable, "scripts/verify_apk.py", "--apk", str(apk)],
                                     cwd=ROOT, capture_output=True, text=True, timeout=60)
                res["apk_size_budget_check"] = {"returncode": chk.returncode,
                                                "output_tail": (chk.stdout + chk.stderr)[-600:]}
                res["ok"] = res["ok"] and chk.returncode == 0
            else:
                res["ok"] = False
                res["reason"] = "Gradle assembleDebug 失败或未产出 debug APK（见 output_tail）"
        except subprocess.TimeoutExpired:
            res = {"executed": True, "ok": False, "reason": "Gradle 构建超时 >900s"}
    data["steps"]["android"] = res
    _save(data)
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--step", required=True, choices=("pyinstaller", "installer", "android"))
    ap.add_argument("--java-home", default="", help="可选：指定 JDK 目录（Android Gradle 兼容版本）")
    args = ap.parse_args(argv)
    data = _load()
    data["updated_at_epoch"] = int(time.time())
    if args.step == "android":
        res = step_android(data, java_home=args.java_home)
    else:
        res = {"pyinstaller": step_pyinstaller, "installer": step_installer}[args.step](data)
    print(json.dumps({"step": args.step, **{k: v for k, v in res.items() if k != "output_tail"}},
                     ensure_ascii=False)[:1200])
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
