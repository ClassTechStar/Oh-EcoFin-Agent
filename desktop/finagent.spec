# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec：Windows onedir 打包（单文件自解压拖慢冷启动，弃用 onefile）。

构建：pyinstaller desktop/finagent.spec --noconfirm
产物：dist/finagent/finagent.exe（含 backend + frontend 静态资源）
"""

import os

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(ROOT, "desktop", "main.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[
        # 前端构建产物（先在 frontend/ 执行 npm run build）
        (os.path.join(ROOT, "frontend", "dist"), "frontend/dist"),
        (os.path.join(ROOT, "config.yaml.example"), "."),
        # 冻结卡带随包分发（安装后的 DEMO_MODE=1 断网演示开箱可用）
        (os.path.join(ROOT, "tests", "cassettes_frozen"), "tests/cassettes_frozen"),
        # 开箱迷你目录 seed（包内数据文件不被自动收集，显式带上）
        (os.path.join(ROOT, "backend", "seed", "mini_catalog.json"), "backend/seed"),
        # 沙箱 worker 必须以真实文件落盘（PYZ 归档里的 module 无法被子进程执行）
        (os.path.join(ROOT, "backend", "sandbox", "worker.py"), "backend/sandbox"),
    ]
    + collect_data_files("akshare")          # akshare 内置数据（file_fold/calendar.json 等）
    + collect_data_files("py_mini_racer")     # icudtl.dat 等包内数据
    + collect_dynamic_libs("py_mini_racer"), # mini_racer.dll（交易日历解析依赖）

    hiddenimports=[
        "uvicorn.logging", "uvicorn.loops", "uvicorn.loops.auto",
        "uvicorn.protocols", "uvicorn.protocols.http", "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets", "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan", "uvicorn.lifespan.on",
        "backend.app", "backend.config",
        "backend.reports.pptx_report", "pptx",
        "pywebview.edgechromium",
    ],
    excludes=["tkinter", "matplotlib", "jupyter", "notebook", "torch"],
    noarchive=False,
)

pyz = PYZ(a.pure)

# finagent.exe 的图标与版本资源（「详细信息」页）。版本资源由 desktop/build.ps1 调
# desktop/gen_version_info.py 从 backend/version.py 生成，缺失时不嵌入（不影响打包）。
_ICON = os.path.join(ROOT, "installer", "windows", "assets", "finagent.ico")
_VERSION_INFO = os.path.join(SPECPATH, "version_info.txt")

exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="finagent",
    debug=False,
    strip=False,
    upx=False,          # UPX 触发杀软误报，答辩机风险，禁用
    console=False,
    icon=_ICON,
    version=_VERSION_INFO if os.path.exists(_VERSION_INFO) else None,
)

coll = COLLECT(
    exe, a.binaries, a.datas,
    strip=False, upx=False,
    name="finagent",
)
