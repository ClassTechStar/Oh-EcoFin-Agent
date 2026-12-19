"""分析服务（M4）：模块分派、参数校验、超时控制与可复现哈希。"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pydantic import ValidationError

from backend.analysis.common import payload_hash
from backend.analysis.models import AnalysisError
from backend.analysis.modules import MODULES, AnalysisContext, module_infos
from backend.backend_duck import DuckError, DuckInterrupt, connect, connect_memory
from backend.config import Settings
from backend.datasets.service import DatasetService
from backend.platform import is_android


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def manifest_schema_from(payload: dict) -> dict[str, str] | None:
    """Android SQLite 桥：schema 取导入 manifest（DuckDB 风格类型名）。"""
    manifest = payload.get("manifest") or {}
    schema = manifest.get("schema_json") or manifest.get("schema")
    return dict(schema) if isinstance(schema, dict) and schema else None


def _resolve_module(module: str):
    spec = MODULES.get(module)
    if spec is None:
        raise AnalysisError(
            f"未知分析模块: {module}", code="module_not_found",
            hint=f"可用模块: {', '.join(MODULES)}")
    return spec


def _run_cache_key(dataset_id: str, payload: dict, module: str, validated) -> tuple:
    import json

    return (dataset_id, payload["version"], payload["sha256"], module,
            json.dumps(validated.model_dump(), ensure_ascii=False, sort_keys=True))


class AnalysisService:
    def __init__(self, datasets: DatasetService, settings: Settings):
        self.datasets = datasets
        self.settings = settings
        self.config = settings.analysis
        # S4-T12：analysis_run 按 (snapshot_sha, module, params) 缓存，复用既有 result_hash
        self._run_cache: dict[tuple, dict] = {}
        self.cache_hits = 0
        self.cache_misses = 0

    def modules(self) -> list[dict]:
        return module_infos()

    def run(self, module: str, dataset_id: str, params: dict | None = None,
            version: int | None = None) -> dict:
        spec = _resolve_module(module)
        payload = self.datasets.store.get_version(dataset_id, version)
        if payload is None:
            raise AnalysisError(
                f"数据集不存在: {dataset_id}", code="dataset_not_found",
                hint="先调用 dataset_list 查看可用数据集")
        path = Path(payload["path"])
        if not path.is_file():
            raise AnalysisError(
                f"数据集快照文件缺失: {path}", code="dataset_not_found")
        try:
            validated = spec.params_model.model_validate(params or {})
        except ValidationError as e:
            raise AnalysisError(
                f"参数校验失败: {e.errors()[:3]}", code="invalid_params",
                hint="对照 /api/analysis/modules 的参数说明修正") from e
        cache_key = _run_cache_key(dataset_id, payload, module, validated)
        cached = self._cache_lookup(cache_key)
        if cached is not None:
            return cached
        started = time.perf_counter()
        if is_android():
            # SQLite 桥：连接数据集 store 文件（表已在导入时物化）
            conn = connect(payload["path"], read_only=True)
        else:
            conn = connect_memory()
        timer: threading.Timer | None = None
        try:
            if is_android():
                # SQLite 桥：relation 是物化在 store 里的表名，schema 用导入 manifest
                relation = f'"{payload["table_name"]}"'
                manifest_schema = manifest_schema_from(payload)
            else:
                from backend.analysis.common import parquet_relation
                relation = parquet_relation(path)
                manifest_schema = None
            if manifest_schema is None:
                schema = {
                    str(row[0]): str(row[1])
                    for row in conn.execute(
                        f"DESCRIBE SELECT * FROM {relation}").fetchall()
                }
            else:
                schema = dict(manifest_schema)
            timer = threading.Timer(self.config.timeout_seconds,
                                    conn.interrupt)
            timer.daemon = True
            timer.start()
            if hasattr(conn, "set_progress_deadline"):
                conn.set_progress_deadline(self.config.timeout_seconds)
            ctx = AnalysisContext(
                conn=conn, relation=relation, schema=schema, params=validated,
                max_describe_columns=self.config.max_describe_columns,
                max_correlation_columns=self.config.max_correlation_columns,
                max_trend_points=self.config.max_trend_points,
                max_groups=self.config.max_groups)
            outcome = spec.run(ctx)
        except DuckInterrupt as e:
            raise AnalysisError(
                f"分析超时（>{self.config.timeout_seconds}s）", code="timeout",
                hint="缩小数据范围或调大 FINAGENT_ANALYSIS__TIMEOUT_SECONDS") from e
        except DuckError as e:
            raise AnalysisError(
                f"分析执行失败: {e}", code="execution_error",
                hint="检查列类型与参数后重试") from e
        finally:
            if timer is not None:
                timer.cancel()
            conn.close()

        data = outcome["data"]
        warnings = outcome.get("warnings") or []
        elapsed = int((time.perf_counter() - started) * 1000)
        manifest = payload.get("manifest") or {}
        result_payload = {
            "module": module,
            "params": validated.model_dump(),
            "dataset_sha256": payload["sha256"],
            "data": data,
        }
        result_hash = payload_hash(result_payload)
        chart_spec = None
        chart = outcome.get("chart")
        if chart:
            chart_payload = {
                "chart_type": chart["chart_type"],
                "title": chart["title"],
                "option": chart["option"],
                "dataset_id": dataset_id,
                "dataset_version": payload["version"],
                "dataset_sha256": payload["sha256"],
                "module": module,
                "result_hash": result_hash,
            }
            chart_spec = {
                **chart_payload,
                "spec_hash": payload_hash(chart_payload),
                "created_at": _now(),
            }
        result = {
            "ok": True,
            "module": module,
            "label": spec.label,
            "dataset": {
                "dataset_id": dataset_id,
                "name": payload["name"],
                "version": payload["version"],
                "sha256": payload["sha256"],
                "table_name": payload["table_name"],
                "rows": manifest.get("rows", 0),
                "columns": manifest.get("columns", 0),
            },
            "params": validated.model_dump(),
            "data": data,
            "warnings": warnings,
            "result_hash": result_hash,
            "elapsed_ms": elapsed,
            "chart": chart_spec,
            "generated_at": _now(),
        }
        self._cache_store(cache_key, result)
        return result

    def _cache_lookup(self, cache_key: tuple) -> dict | None:
        cached = self._run_cache.get(cache_key)
        if cached is None:
            self.cache_misses += 1
            return None
        import copy

        self.cache_hits += 1
        result = copy.deepcopy(cached)
        result["cached"] = True
        return result

    def _cache_store(self, cache_key: tuple, result: dict) -> None:
        import copy

        if len(self._run_cache) >= 64:
            self._run_cache.clear()
        self._run_cache[cache_key] = copy.deepcopy(result)
