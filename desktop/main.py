"""桌面壳入口（pywebview，冷启动 <2s 纪律）。

启动序：uvicorn 线程先起 → 窗口加载 127.0.0.1:8765（前端骨架屏衔接）→ webview.start()。
重型 import（backtrader / pandas_ta / PyPortfolioOpt）全部在各模块函数内延迟导入，
冷启动路径上只有 FastAPI/pywebview 骨架。

运行：python desktop/main.py
打包：PyInstaller desktop/finagent.spec（onedir）
"""

from __future__ import annotations

import os
import sys
import threading
import time
import traceback

# 源码运行（python desktop/main.py）时脚本目录在 sys.path 首位，仓库根需手动加入
if not getattr(sys, "frozen", False):
    _ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _ROOT not in sys.path:
        sys.path.insert(0, _ROOT)


def _log(message: str) -> None:
    """轻量文件日志（窗口化 exe 无控制台；%LOCALAPPDATA%\\OhEcoFinAgent\\logs\\desktop.log）。"""
    try:
        from datetime import datetime

        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        log_dir = os.path.join(base, "OhEcoFinAgent", "logs")
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, "desktop.log"), "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")
    except Exception:
        pass


def _setup_frozen_data_dirs() -> None:
    """打包态（PyInstaller onedir）把可变数据指到 %LOCALAPPDATA%。

    安装目录可能是 Program Files（不可写），且卸载不应带走用户数据：
    db/目录快照/数据集/报告/卡带目录全部改写到 %LOCALAPPDATA%\\OhEcoFinAgent\\data。
    必须在 import backend.config 之前设置（Settings 读环境变量）。
    """
    if not getattr(sys, "frozen", False):
        return
    data_root = os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "OhEcoFinAgent", "data")
    os.makedirs(data_root, exist_ok=True)
    os.environ.setdefault("FINAGENT_DB_PATH", os.path.join(data_root, "finagent.db"))
    os.environ.setdefault("FINAGENT_CATALOG__DIR", os.path.join(data_root, "catalog"))
    os.environ.setdefault("FINAGENT_DATASETS__DIR", os.path.join(data_root, "datasets"))
    os.environ.setdefault("FINAGENT_DATASETS__WORKSPACE_DIR", os.path.join(data_root, "workspaces"))
    os.environ.setdefault("FINAGENT_REPORTS__DIR", os.path.join(data_root, "reports"))
    os.environ.setdefault("FINAGENT_SANDBOX__DIR", os.path.join(data_root, "sandbox"))
    os.environ.setdefault("FINAGENT_CASSETTE_DIR", os.path.join(data_root, "cassettes_frozen"))
    # 同花顺可选数据源的 tickers 缓存：安装目录（Program Files）不可写，统一落到用户数据目录
    os.environ.setdefault("FINAGENT_HITHINK__CACHE_DIR", os.path.join(data_root, "hithink"))


_setup_frozen_data_dirs()


def _detect_webview2() -> bool:
    """WebView2 运行时检测（Win11 自带；Win10 缺失给下载指引，不裸崩）。"""
    import os

    for _sub in ("Microsoft Edge WebView2 Runtime",):
        base = os.path.join(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                            r"Microsoft\EdgeWebView\Application")
        if os.path.isdir(base):
            return True
        base64 = os.path.join(os.environ.get("PROGRAMFILES", r"C:\Program Files"),
                              r"Microsoft\EdgeWebView\Application")
        if os.path.isdir(base64):
            return True
    return False


def _start_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    """后台线程起 uvicorn；端口被占/启动失败时每 3 秒重试，绝不静默放弃。

    典型故障：上一个实例或源码调试后端仍占用 8765 → 本实例绑定失败后静默退出，
    窗口连着别人的后端；对方一退出，界面全部请求报 "Failed to fetch"。
    注意：每次重试必须重建 FastAPI app —— 复用同一 app 会二次执行 lifespan，
    导致 should_exit 直接返回、绑定循环空转。
    """
    import logging

    log_dir = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                           "OhEcoFinAgent", "logs")
    os.makedirs(log_dir, exist_ok=True)
    logging.basicConfig(
        filename=os.path.join(log_dir, "backend.log"), level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s", encoding="utf-8")

    def serve() -> None:
        try:
            import uvicorn

            _log("后端线程启动")
            from backend.app import create_app
            from backend.config import load_settings

            while True:
                try:
                    settings = load_settings()
                    settings.server.host = host
                    settings.server.port = port
                    app = create_app(settings)
                    _log("应用创建完成，尝试绑定端口")
                    server = uvicorn.Server(uvicorn.Config(
                        app, host=host, port=port, reload=False,
                        log_level="warning", log_config=None))
                    server.run()
                    _log(f"uvicorn 退出（started={server.started}）")
                except SystemExit as e:
                    _log(f"uvicorn 启动失败（code={e.code}；端口 {port} 可能被占用）")
                except BaseException:
                    _log("uvicorn 启动/运行异常:\n" + traceback.format_exc())
                time.sleep(3)
        except BaseException:
            _log("后端线程提前退出:\n" + traceback.format_exc())

    threading.Thread(target=serve, name="finagent-uvicorn", daemon=True).start()


def _health_ok(url: str, timeout: float = 1.5) -> bool:
    import urllib.request

    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=timeout):
            return True
    except Exception:
        return False


def _watch_backend(window, url: str, stop: threading.Event) -> None:
    """后端恢复后自动刷新页面（换实例/端口释放/崩溃重启场景的自愈）。"""
    down = False
    while not stop.is_set():
        ok = _health_ok(url)
        if down and ok:
            _log("后端已恢复，刷新页面")
            try:
                window.evaluate_js("location.reload()")
            except Exception:
                _log("刷新页面失败:\n" + traceback.format_exc())
        down = not ok
        time.sleep(5)


_BOOTSTRAP = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>哦经金智能体 · 启动中</title><style>
html,body{height:100%;margin:0;background:#12151c;color:#e6e9f0;
font-family:"Segoe UI","Microsoft YaHei",sans-serif}
.box{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px}
.spin{width:34px;height:34px;border:3px solid #2c3342;border-top-color:#9cf0f2;border-radius:50%;
animation:r 900ms linear infinite}@keyframes r{to{transform:rotate(360deg)}}
h1{font-size:17px;font-weight:600;margin:0}p{margin:0;color:#8b93a7;font-size:13px}
</style></head><body><div class="box"><div class="spin"></div>
<h1>正在启动本地服务…</h1><p>首次启动需初始化行情快照，通常 10–40 秒</p><p id="hint"></p></div>
<script>
const target = '__TARGET__';
async function poll() {
  try {
    await fetch(target + '/api/health', { mode: 'no-cors', cache: 'no-store' });
    location.href = target;
  } catch (e) {
    document.getElementById('hint').textContent = '仍在等待后端就绪…';
    setTimeout(poll, 1200);
  }
}
poll();
</script></body></html>"""


def _wait_ready(url: str, timeout: float = 15.0) -> bool:
    """轮询健康端点就绪后再开窗（骨架屏衔接）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _health_ok(url):
            return True
        time.sleep(0.2)
    return False


def main() -> None:
    if not _detect_webview2():
        print("未检测到 WebView2 运行时：请安装 "
              "https://developer.microsoft.com/microsoft-edge/webview2/ 后重试。")
        # 不裸崩：降级为浏览器打开
        host, port = "127.0.0.1", 8765
        _start_server(host, port)
        url = f"http://{host}:{port}"
        if _wait_ready(url):
            import webbrowser

            webbrowser.open(url)
            print(f"服务已启动: {url}（浏览器模式降级）")
            try:
                while True:
                    time.sleep(3600)
            except KeyboardInterrupt:
                return
        return

    import webview

    host, port = "127.0.0.1", 8765
    url = f"http://{host}:{port}"
    shell_url = f"{url}/?desktop=1"  # 桌面壳标记：设置页据此展示「连接 AI 客户端」MCP 配置
    _start_server(host, port)
    ready = _wait_ready(url, timeout=20)
    _log(f"窗口启动：ready={ready} url={url}")
    if ready:
        window = webview.create_window(
            "哦经金智能体 · Oh EcoFin Agent",
            shell_url,
            width=1280, height=860, min_size=(420, 640),
        )
    else:
        # 后端未就绪（启动慢/端口被占）：先显示引导页，健康后自动跳转，避免错误页
        window = webview.create_window(
            "哦经金智能体 · Oh EcoFin Agent",
            html=_BOOTSTRAP.replace("__TARGET__", shell_url),
            width=1280, height=860, min_size=(420, 640),
        )
    stop = threading.Event()
    threading.Thread(target=_watch_backend, args=(window, url, stop),
                     name="finagent-watchdog", daemon=True).start()

    # 应用内更新（v1.1.5）：后端下载并校验完安装包、拉起安装器后，经 EXIT_HOOK 关窗退出；
    # 随后由安装器（/UPDATERESTART=1）完成覆盖安装并重新拉起应用。钩子失效时更新器有硬退出兜底。
    import backend.ops.updater as updater

    def _close_for_update() -> None:
        _log("应用内更新：关闭窗口以完成安装")
        stop.set()
        try:
            window.destroy()
        except Exception:
            _log("更新关窗失败:\n" + traceback.format_exc())

    updater.EXIT_HOOK = _close_for_update
    try:
        webview.start()
    finally:
        stop.set()
        _log("窗口关闭，退出")


if __name__ == "__main__":
    sys.exit(main())
