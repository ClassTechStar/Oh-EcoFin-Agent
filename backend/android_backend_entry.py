"""Android 内嵌后端入口（Chaquopy）。

Java 侧（MainActivity）通过 System property `finagent.data` 传入应用数据目录；
本模块在独立线程运行 uvicorn（127.0.0.1:8765）。Android 形态裁剪：
DEMO 行情卡带、无沙箱、无 catalog 导入、pydantic 走 v1 兼容层。
"""

from __future__ import annotations

import os


def _setup_env() -> str:
    from java.lang import System  # Chaquopy Java 桥（与 Android 同 JVM）

    data_root = System.getProperty("finagent.data") or ""
    if not data_root:
        raise RuntimeError("finagent.data 系统属性未设置（Java 侧未传数据目录）")
    os.makedirs(data_root, exist_ok=True)
    env = {
        "FINAGENT_PLATFORM": "android",
        "FINAGENT_DB_PATH": os.path.join(data_root, "finagent.db"),
        "FINAGENT_CATALOG__DIR": os.path.join(data_root, "catalog"),
        "FINAGENT_DATASETS__DIR": os.path.join(data_root, "datasets"),
        "FINAGENT_DATASETS__WORKSPACE_DIR": os.path.join(data_root, "workspaces"),
        "FINAGENT_REPORTS__DIR": os.path.join(data_root, "reports"),
        "FINAGENT_SANDBOX__DIR": os.path.join(data_root, "sandbox"),
        "FINAGENT_SANDBOX__ENABLED": "0",
        "FINAGENT_APP__DEMO_MODE": "1",
        "FINAGENT_APP__LAN_MODE": "0",
        "FINAGENT_SERVER__HOST": "127.0.0.1",
        "FINAGENT_SERVER__PORT": "8765",
        "FINAGENT_CASSETTE_DIR": os.path.join(
            os.path.dirname(__file__), "android_data", "cassettes_frozen"),
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
    }
    for key, value in env.items():
        os.environ[key] = value
    return data_root


def run_server() -> None:
    data_root = _setup_env()
    # pydantic v2→v1 兼容补丁必须先于任何 backend 模块 import
    from backend.android_compat import apply_pydantic_v2_compat

    apply_pydantic_v2_compat()
    import uvicorn

    from backend.app import create_app
    from backend.config import load_settings

    settings = load_settings()
    settings.server.host = "127.0.0.1"
    settings.server.port = 8765
    settings.app.demo_mode = True
    settings.app.lan_mode = False
    settings.sandbox.enabled = False
    # pydantic v1 无 env_nested_delimiter（FINAGENT_X__Y 为 v2 机制），
    # 嵌套目录配置在 Android 全部失效回默认值——而默认值指向
    # PROJECT_ROOT/data（Chaquopy 资产目录，只读）→ 统一显式重定向到
    # 应用私有数据目录。
    settings.db_path = os.path.join(data_root, "finagent.db")
    settings.cassette_dir = os.path.join(
        os.path.dirname(__file__), "android_data", "cassettes_frozen")
    settings.catalog.dir = os.path.join(data_root, "catalog")
    settings.datasets.dir = os.path.join(data_root, "datasets")
    settings.datasets.workspace_dir = os.path.join(data_root, "workspaces")
    settings.reports.dir = os.path.join(data_root, "reports")
    settings.sandbox.dir = os.path.join(data_root, "sandbox")
    app = create_app(settings)
    config = uvicorn.Config(app, host="127.0.0.1", port=8765, reload=False,
                            log_level="warning", workers=1)
    uvicorn.Server(config).run()
