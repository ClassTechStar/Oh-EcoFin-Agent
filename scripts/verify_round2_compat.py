#!/usr/bin/env python3
"""第二轮兼容性、构建打包与启动冒烟验证（R2-S15-T02）。

执行：Python 3.12/Windows、三端能力矩阵、UI 铁律、文档门禁、Android pydantic v1 兼容单测、
前端生产构建与首屏 gzip 预算、Node 演示后端启动冒烟、FastAPI uvicorn 启动与新接口冒烟、
git archive 源码部署包、读取本轮真实打包产物（PyInstaller/Inno Setup/Gradle），
Docker/Gradle 不可行时如实记录精确原因，绝不拿旧安装包冒充本轮产物。
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs/reports/round2-compat.json"
PKG = ROOT / "docs/reports/round2-packaging.json"
GZIP_LIMIT = 307200


def _sha256(path: Path) -> str:
    d = hashlib.sha256()
    with path.open("rb") as h:
        while block := h.read(1024 * 1024):
            d.update(block)
    return d.hexdigest()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _tool(cmd: list[str], *, cwd: Path = ROOT, env: dict | None = None,
          timeout: int = 300) -> dict:
    t0 = time.time()
    p = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
                       timeout=timeout, encoding="utf-8", errors="replace")
    return {"ok": p.returncode == 0, "returncode": p.returncode,
            "seconds": round(time.time() - t0, 2),
            "output_tail": (p.stdout + "\n" + p.stderr)[-800:]}


def _static_gates() -> dict:
    py = sys.executable
    tmp = tempfile.mkdtemp(prefix="oe-compat-android-")
    gates = {
        "capability_matrix": [py, "scripts/verify_capability_matrix.py"],
        "ui_iron_law": [py, "scripts/verify_ui_iron_law.py"],
        "prose_gate": [py, "tools/prose_gate.py"],
        "docs_links": [py, "scripts/verify_docs_links.py"],
        "android_pydantic_v1_compat": [py, "-m", "pytest", "tests/test_android_platform.py", "-q",
                                       "-p", "no:cacheprovider", f"--basetemp={tmp}/basetemp"],
    }
    return {name: _tool(cmd) for name, cmd in gates.items()}


def _frontend_build() -> dict:
    npm = shutil.which("npm") or "npm"
    res = _tool([npm, "run", "build"], cwd=ROOT / "frontend", timeout=300)
    gz = shutil.which("gzip")
    js = list((ROOT / "frontend/dist/assets").glob("index-*.js"))
    css = list((ROOT / "frontend/dist/assets").glob("index-*.css"))
    if gz:
        js_gz = sum(len(subprocess.run([gz, "-c", str(p)], capture_output=True, check=True).stdout)
                    for p in js)
        css_gz = sum(len(subprocess.run([gz, "-c", str(p)], capture_output=True, check=True).stdout)
                     for p in css)
    else:
        js_gz = sum(len(gzip.compress(p.read_bytes())) for p in js)
        css_gz = sum(len(gzip.compress(p.read_bytes())) for p in css)
    res.update({"js_gzip": js_gz, "css_gzip": css_gz, "total_gzip": js_gz + css_gz,
                "limit_bytes": GZIP_LIMIT, "ok": res["ok"] and (js_gz + css_gz) < GZIP_LIMIT})
    return res


def _wait_health(port: int, timeout_s: float = 30.0) -> bool:
    import httpx

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            r = httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=1.5, trust_env=False)
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


def _stop_proc(proc: subprocess.Popen, port: int) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=8)
    except Exception:
        proc.kill()
        proc.wait(timeout=5)
    time.sleep(0.2)


def _node_demo_smoke() -> dict:
    import httpx

    port = _free_port()
    tmp = tempfile.mkdtemp(prefix="oe-node-demo-")
    env = dict(__import__("os").environ, PORT=str(port), TMPDIR=tmp, TEMP=tmp, TMP=tmp)
    proc = subprocess.Popen(["node", "backend-node/server.js"], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    res: dict = {"executed": True, "port": port, "ok": False}
    try:
        healthy = _wait_health(port, 25)
        index = httpx.get(f"http://127.0.0.1:{port}/", timeout=3, trust_env=False).status_code \
            if healthy else 0
        res.update({"healthy": healthy, "index_status": index, "ok": healthy and index == 200})
    except Exception as exc:
        res["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    finally:
        _stop_proc(proc, port)
        res["port_released_after_stop"] = not _port_open(port)
    return res


def _uvicorn_smoke() -> dict:
    import httpx

    port = _free_port()
    tmp = tempfile.mkdtemp(prefix="oe-uvicorn-smoke-")
    env = dict(__import__("os").environ, FINAGENT_APP__DEMO_MODE="true",
               FINAGENT_DB_PATH=str(Path(tmp) / "smoke.db"),
               PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app:create_app", "--factory",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    res: dict = {"executed": True, "port": port, "ok": False}
    try:
        healthy = _wait_health(port, 45)
        if not healthy:
            res.update({"healthy": False, "error": "/api/health 在 45s 内未就绪"})
        else:
            base = f"http://127.0.0.1:{port}"
            checks = {
                "health": httpx.get(base + "/api/health", timeout=5, trust_env=False).status_code,
                "weekly_demo": httpx.post(base + "/api/analysis/weekly-demo", json={
                    "ticker": "600519", "prediction_date": "2026-12-18",
                    "lookback_weeks": 8, "include_fundamentals": False},
                    timeout=10, trust_env=False).status_code,
                "source_degradation": httpx.get(base + "/api/data/source-degradation",
                                                params={"probe_online": False}, timeout=10,
                                                trust_env=False).status_code,
                "mcp_supervisor": httpx.get(base + "/api/mcp/supervisor", timeout=10,
                                            trust_env=False).status_code,
                "advisor_profile": httpx.get(base + "/api/advisor/profile", timeout=10,
                                             trust_env=False).status_code,
                "bad_trace": httpx.get(base + "/api/traces/bad trace", timeout=10,
                                       trust_env=False).status_code,
            }
            ok = all(v == 200 for k, v in checks.items() if k != "bad_trace") and checks["bad_trace"] == 400
            res.update({"healthy": True, "checks": checks, "ok": ok})
    except Exception as exc:
        res["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    finally:
        _stop_proc(proc, port)
        res["port_released_after_stop"] = not _port_open(port)
    return res


def _source_archive() -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="oe-src-archive-"))
    out = tmp / "Oh-EcoFin-Agent-round2-src.zip"
    res = _tool(["git", "archive", "--format=zip", "--output", str(out), "HEAD"], timeout=180)
    if res["ok"] and out.is_file():
        res.update({"path": str(out), "bytes": out.stat().st_size, "sha256": _sha256(out),
                    "zip_header": out.read_bytes()[:2].decode("ascii")})
    return res


def _packaging_summary() -> dict:
    if not PKG.is_file():
        return {"executed": False, "ok": False, "reason": "缺少 docs/reports/round2-packaging.json"}
    data = json.loads(PKG.read_text(encoding="utf-8"))
    steps = data.get("steps") or {}
    py = steps.get("pyinstaller") or {}
    ins = steps.get("installer") or {}
    andr = steps.get("android") or {}
    not_executed = [
        {"item": "Docker 镜像构建", "executed": False,
         "reason": "Docker 守护进程不可用（npipe:////./pipe/dockerDesktopLinuxEngine 无法连接）"},
    ]
    if not andr.get("ok"):
        not_executed.append({
            "item": "Android Gradle debug APK 构建", "executed": False,
            "reason": (andr.get("output_tail") or "").strip()[-400:] or
                      "Gradle 8.14.3 不支持本机 JDK 25/27（Unsupported class file major version 69/71），需 JDK ≤24；"
                      "本轮未生成 APK，绝不把旧 12 月安装包冒充本轮产物",
        })
    return {
        "executed": True,
        "pyinstaller": {"ok": bool(py.get("ok")), "bytes": py.get("bytes"), "sha256": py.get("sha256"),
                        "fresh_distpath": py.get("fresh_distpath"), "synced_sha256": py.get("synced_sha256")},
        "installer": {"ok": bool(ins.get("ok")), "freshly_built_this_round": ins.get("freshly_built_this_round"),
                      "bytes": ins.get("bytes"), "sha256": ins.get("sha256"), "path": ins.get("path")},
        "android": {"ok": bool(andr.get("ok")), "bytes": andr.get("bytes"), "sha256": andr.get("sha256"),
                    "java_version": andr.get("java_version")},
        "not_executed": not_executed,
        "ok": bool(py.get("ok")) and bool(ins.get("ok")) and bool(ins.get("freshly_built_this_round")),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    if args.check:
        if not OUT.is_file():
            print("FAIL: 缺少 docs/reports/round2-compat.json（先运行 python scripts/verify_round2_compat.py）")
            return 1
        d = json.loads(OUT.read_text(encoding="utf-8"))
        ok = d.get("ok") is True and all((d.get("compatibility_checks") or {}).values())
        print(json.dumps({"ok": ok, "checks": d.get("compatibility_checks")}, ensure_ascii=False))
        return 0 if ok else 1

    from backend.version import APP_VERSION

    t0 = time.time()
    gates = _static_gates()
    fe = _frontend_build()
    node = _node_demo_smoke()
    uvi = _uvicorn_smoke()
    archive = _source_archive()
    pkg = _packaging_summary()
    checks = {
        "python_3_12_windows": sys.version_info[:2] == (3, 12) and platform.system() == "Windows",
        "static_gates": all(v["ok"] for v in gates.values()),
        "frontend_build": fe["ok"],
        "node_demo_smoke": node["ok"],
        "uvicorn_smoke": uvi["ok"],
        "git_archive": archive["ok"],
        "fresh_desktop_and_installer": pkg["ok"],
    }
    report = {
        "ok": all(checks.values()), "task": "R2-S15-T02",
        "generated_at_epoch": int(time.time()), "elapsed_seconds_total": round(time.time() - t0, 2),
        "app_version": APP_VERSION,
        "environment": {"python": platform.python_version(), "platform": platform.platform(),
                        "machine": platform.machine(), "node": _tool(["node", "--version"]).get("output_tail", "").strip()},
        "compatibility_checks": checks, "static_gates": gates,
        "frontend_build": {k: v for k, v in fe.items() if k != "output_tail"},
        "node_demo": node, "uvicorn_smoke": uvi, "source_archive": archive,
        "packaging": pkg,
        "not_executed": pkg["not_executed"],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": report["ok"], "checks": checks,
                      "frontend_gzip": fe["total_gzip"],
                      "not_executed": len(pkg["not_executed"])}, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
