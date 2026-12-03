"""Android 平台分支（SQLite 桥）子进程冒烟。

backend_duck 门面在 import 时固化平台分支，因此用独立子进程
（FINAGENT_PLATFORM=android）验证：导入 → SQL → 7 分析模块 → 画像，
并断言与桌面 DuckDB 路径的契约一致性。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PYDANTIC_V1_DIR = PROJECT_ROOT / ".android-test-libs"

# 占位符用 __NAME__ 形式 + replace 注入，避免 str.format 与脚本内花括号冲突
ANDROID_SMOKE = '''
import sys
sys.path.insert(0, r"__ROOT__")                          # backend 包
sys.path.insert(0, r"__PYDANTIC_V1__")                   # pydantic 1.10 优先于 .venv 的 v2
from backend.platform import is_android
assert is_android(), "platform flag failed"

# pydantic v2→v1 兼容补丁必须先于 backend.app（fastapi/pydantic 链）
from backend.android_compat import apply_pydantic_v2_compat
apply_pydantic_v2_compat()
import pydantic
assert pydantic.VERSION == "1.10.19"
from pydantic import BaseModel as V1BaseModel
class _CfgProbe(V1BaseModel):
    model_config = {"extra": "forbid", "populate_by_name": True}
    x: int = 1
import sys as _sys
print("DEBUG pydantic:", pydantic.__file__, "mm_new:", type(pydantic.BaseModel).__new__.__module__)
print("DEBUG Config:", sorted(getattr(_CfgProbe, "Config", type("X", (), {})).__dict__))
print("DEBUG extra-val:", repr(getattr(_CfgProbe.Config, "extra", "MISSING")),
      "pop:", repr(getattr(_CfgProbe.Config, "allow_population_by_field_name", "MISSING")))
_ok1 = _CfgProbe.Config.extra == "forbid"
_ok2 = _CfgProbe.Config.allow_population_by_field_name is True
_ok3 = _CfgProbe(x=1).model_dump() == {"x": 1}
print("DEBUG asserts:", _ok1, _ok2, _ok3)
assert _ok1 and _ok2 and _ok3, f"compat probe failed: {_ok1},{_ok2},{_ok3}"
assert _CfgProbe(x=1).model_dump() == {"x": 1}

from backend.config import Settings
from backend.datasets.service import DatasetService
from backend.db import Database
from backend.analysis.service import AnalysisService
from backend.query.engine import QueryAuditStore, QueryEngine

settings = Settings(db_path=r"__DB__")
settings.app.demo_mode = True
settings.catalog.dir = r"__TMP__\\catalog"
settings.datasets.dir = r"__TMP__\\datasets"
settings.datasets.workspace_dir = r"__TMP__\\workspaces"
settings.reports.dir = r"__TMP__\\reports"
settings.sandbox.dir = r"__TMP__\\sandbox"

db = Database(settings.db_path)
datasets = DatasetService(db, settings)
imported = datasets.import_path(r"__CSV__", "sales")
assert imported["format"] == "sqlite" and imported["rows"] == 5
schema = imported["manifest"]["schema_json"]
assert schema["amount"] == "DOUBLE" and schema["qty"] == "BIGINT"

engine = QueryEngine(datasets, QueryAuditStore(datasets.store.db),
                     settings.datasets.workspace_dir)
q = engine.execute(
    'SELECT region, COUNT(*) AS n, AVG(CAST(amount AS DOUBLE)) AS avg_amt'
    ' FROM "' + imported["table_name"] + '" GROUP BY 1 ORDER BY 1')
assert q["ok"] and q["row_count"] == 3 and q["rows"][0][0] == "East"

service = AnalysisService(datasets, settings)
runs = [
    ("describe", {}),
    ("missing", {}),
    ("correlation", {"columns": ["amount", "qty"]}),
    ("trend", {"date_column": "date", "value_column": "amount",
               "agg": "sum", "bucket": "month"}),
    ("group", {"group_column": "region", "value_column": "amount",
               "agg": "median"}),
    ("funnel", {"stage_column": "region", "value_column": "amount"}),
]
for module, params in runs:
    out = service.run(module, imported["dataset_id"], params)
    assert out["ok"], str(module) + ": " + str(out)
    assert out["result_hash"]

# FastAPI 全栈冒烟（fastapi 0.118 走 pydantic v1 codepath + create_app）
from fastapi.testclient import TestClient
from backend.app import create_app
app = create_app(settings)
with TestClient(app) as client:
    h = client.get("/api/health")
    assert h.status_code == 200, h.text
    assert h.json()["platform"] == "android"
    up = client.post("/api/datasets", files={"file": ("t.csv", b"a,b\\n1,2\\n", "text/csv")})
    assert up.status_code == 200, up.text
    ar = client.post("/api/analysis/run", json={
        "module": "group", "dataset_id": imported["dataset_id"],
        "params": {"group_column": "region", "value_column": "amount",
                   "agg": "sum", "top_n": 5}})
    assert ar.status_code == 200, ar.text
    ks = client.get("/api/settings/keys")
    assert ks.status_code == 200 and len(ks.json()["keys"]) == 4
    assert client.get("/api/sandbox/status").json()["enabled"] is False

print("ANDROID_SMOKE_OK")
'''


def test_android_sqlite_bridge_end_to_end(tmp_path):
    if not (PYDANTIC_V1_DIR / "pydantic").is_dir():
        # 确定性缺失：明确失败并给出修复入口，不能跳过或伪装通过（否则 Android 兼容层
        # 在 CI 上从未被真正验证）。CI 由「预置 Android pydantic v1」步骤安装。
        pytest.fail(
            "缺少 Android 兼容层测试依赖 pydantic v1（.android-test-libs 不入库）。\n"
            "安装命令：python -m pip install --target .android-test-libs pydantic==1.10.19")
    csv_path = tmp_path / "sales.csv"
    csv_path.write_text(
        "date,region,amount,qty\n"
        "2026-01-01,North,100.5,3\n"
        "2026-01-15,North,50,1\n"
        "2026-02-01,South,200,5\n"
        "2026-02-10,South,0.5,2\n"
        "2026-03-01,East,75,4\n",
        encoding="utf-8")
    script = (ANDROID_SMOKE
              .replace("__PYDANTIC_V1__", str(PYDANTIC_V1_DIR))
              .replace("__ROOT__", str(PROJECT_ROOT))
              .replace("__DB__", str(tmp_path / "a.db"))
              .replace("__TMP__", str(tmp_path))
              .replace("__CSV__", str(csv_path)))
    env = {**os.environ, "FINAGENT_PLATFORM": "android",
           "PYTHONIOENCODING": "utf-8"}
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True,
        env=env, timeout=300, cwd=str(PROJECT_ROOT))
    assert result.returncode == 0, (
        f"stderr:\n{result.stderr[-4000:]}\nstdout:\n{result.stdout[-2000:]}")
    assert "ANDROID_SMOKE_OK" in result.stdout


def test_desktop_path_unaffected():
    """门面在桌面平台（无 FINAGENT_PLATFORM）仍走真 DuckDB。"""
    code = (
        "import sys; sys.path.insert(0, r'" + str(PROJECT_ROOT) + "')\n"
        "from backend.backend_duck import connect_memory\n"
        "conn = connect_memory()\n"
        "conn.execute('CREATE TABLE t(x INTEGER)')\n"
        "conn.execute('INSERT INTO t VALUES (1)')\n"
        "assert conn.execute('SELECT SUM(x) FROM t').fetchone()[0] == 1\n"
        "print('DESKTOP_OK')\n")
    env = {k: v for k, v in os.environ.items() if k != "FINAGENT_PLATFORM"}
    result = subprocess.run([sys.executable, "-c", code], capture_output=True,
                            text=True, env=env, timeout=120,
                            cwd=str(PROJECT_ROOT))
    assert result.returncode == 0, result.stderr[-2000:]
    assert "DESKTOP_OK" in result.stdout
