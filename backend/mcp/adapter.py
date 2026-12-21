"""MCP 工具适配（M9）。

只暴露只读工具：catalog_search / dataset_list / dataset_profile /
analysis_modules / analysis_run / sql_query。报告写入与交易类副作用工具
不通过 MCP 暴露，避免绕过 Agent 的显式授权策略。
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import time

from pydantic import BaseModel, ConfigDict, Field

from backend.analysis.service import AnalysisService
from backend.audit.service import AuditService
from backend.catalog.store import CatalogStore
from backend.config import Settings
from backend.datasets.documents import DocumentService, document_summary
from backend.datasets.service import DatasetService
from backend.db import Database
from backend.engine.prompts import DISCLAIMER
from backend.memory.decisions import DecisionStore
from backend.query.engine import QueryAuditStore, QueryEngine
from backend.reports.models import ReportError
from backend.reports.service import ReportService
from backend.security.untrusted import mark_payload
from backend.tools.data import (
    AnalysisRunParams,
    CatalogSearchParams,
    DatasetProfileParams,
    DataTools,
    SqlQueryParams,
)

READONLY_TOOLS = (
    "catalog_search", "dataset_list", "dataset_profile",
    "analysis_modules", "analysis_run", "sql_query",
    "report_get", "report_verify", "decisions_get", "documents_list",
)


class ReportGetParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_id: str = Field(..., min_length=1, max_length=64,
                           description="报告 ID，形如 rpt_xxx")


class ReportVerifyParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hash: str = Field(..., min_length=1, max_length=128,
                      description="待校验的哈希（spec_hash / result_hash / 文件 sha256）")


class DecisionsGetParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(..., min_length=1, max_length=32,
                        description="6 位股票代码，如 600519")

#: 协议文本：写死进每个工具描述，约束调用方只能引用本工具返回的数字。
PROTOCOL_TEXT = (
    "数字只能来自本工具返回；缺失返回 not_available，不得估算补齐；"
    "任何字段不确定须停并告知调用方。"
)

#: 触网工具集合（当前只读数据面均为本地确定性读取；接入同花顺兜底时在此登记）。
OPEN_WORLD_TOOLS: frozenset[str] = frozenset()

#: 工具返回体统一附带的合规字段。
NOT_INVESTMENT_ADVICE = True

#: 缺失/不确定语义（不估算补齐）。
NOT_AVAILABLE = "not_available"
UNCERTAIN = "uncertain"
TIMEOUT = "timeout"

#: 工具 → 数据提供方（provenance.provider）。
PROVIDERS = {
    "catalog_search": "catalog_store",
    "dataset_list": "dataset_store",
    "dataset_profile": "dataset_store",
    "analysis_modules": "builtin_analysis",
    "analysis_run": "builtin_analysis",
    "sql_query": "local_duckdb",
    "report_get": "report_store",
    "report_verify": "report_store",
    "decisions_get": "decision_store",
    "documents_list": "document_store",
}
VALID_GRADES = ("L1", "L2", "L3", "L4")

#: 触网并发闸门：同花顺等联网工具最多 2 个并发，等待超时直接返回 timeout，不重试。
MAX_NETWORK_CONCURRENCY = 2
NETWORK_GATE_TIMEOUT_SECONDS = 30.0

logger = logging.getLogger(__name__)


def _now_text() -> str:
    from datetime import datetime, timedelta, timezone

    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


class McpAdapter:
    def __init__(self, settings: Settings):
        self.settings = settings
        db = Database(settings.db_path)
        catalog = CatalogStore(db)
        datasets = DatasetService(db, settings)
        query = QueryEngine(
            datasets, QueryAuditStore(db), settings.datasets.workspace_dir,
            max_rows=settings.datasets.query_max_rows,
            timeout_seconds=settings.datasets.query_timeout_seconds)
        analysis = AnalysisService(datasets, settings)
        audit = AuditService(db, settings)
        reports = ReportService(db, settings, analysis, query, audit=audit)
        self.tools = DataTools(catalog, datasets, query, analysis, reports)
        self.datasets = datasets
        self.reports = reports
        # 方案 §11：MCP 只加只读 documents_list；抽取（写入类）与任何密钥均不暴露
        self.documents = DocumentService(db, settings)
        self.db = db
        snapshot_dir = str(db.path.parent / "decisions") if getattr(db, "path", None) else "data/cache/decisions"
        self.decisions = DecisionStore(db, snapshot_dir)
        self.network_timeout_seconds = NETWORK_GATE_TIMEOUT_SECONDS
        self._network_semaphore = asyncio.Semaphore(MAX_NETWORK_CONCURRENCY)

    def list_tools(self) -> list[dict]:
        handlers = {
            "catalog_search": self.tools.catalog_search,
            "dataset_list": self.tools.dataset_list,
            "dataset_profile": self.tools.dataset_profile,
            "analysis_modules": self.tools.analysis_modules,
            "analysis_run": self.tools.analysis_run,
            "sql_query": self.tools.sql_query,
            "report_get": self.report_get,
            "report_verify": self.report_verify,
            "decisions_get": self.decisions_get,
            "documents_list": self.documents_list,
        }
        descriptions = {
            "catalog_search": "检索标的目录（代码/名称/行业/交易所），不返回行情。",
            "dataset_list": "列出已导入数据集与 SQL 表名。",
            "dataset_profile": "查看数据集列类型、缺失、唯一值与分位。",
            "analysis_modules": "列出内置分析模块与参数说明。",
            "analysis_run": "运行确定性分析模块，返回表格、result_hash 与 chart spec。",
            "sql_query": "对已登记数据集执行单条只读 SELECT/WITH。",
            "report_get": "按 report_id 读取已生成报告与引用（只读，不写报告）。"
                          f"免责声明：{DISCLAIMER}",
            "report_verify": "按哈希校验报告/块/产物文件是否存在且一致（只读）。",
            "decisions_get": "按股票代码读取已结算的历史决策与反思（只读，仅已结算）。"
                             "不构成投资建议。",
            "documents_list": "列出已入库文档（doc_id/名称/页数/sha256，只读，不含正文与抽取写入）。",
        }
        schemas = {
            "catalog_search": self._schema(CatalogSearchParams),
            "dataset_list": {"type": "object", "properties": {}},
            "dataset_profile": self._schema(DatasetProfileParams),
            "analysis_modules": {"type": "object", "properties": {}},
            "analysis_run": self._schema(AnalysisRunParams),
            "sql_query": self._schema(SqlQueryParams),
            "report_get": self._schema(ReportGetParams),
            "report_verify": self._schema(ReportVerifyParams),
            "decisions_get": self._schema(DecisionsGetParams),
            "documents_list": {"type": "object", "properties": {}},
        }
        assert all(name in handlers for name in READONLY_TOOLS)
        return [{
            "name": name,
            "description": f"{descriptions[name]}{PROTOCOL_TEXT}",
            "inputSchema": schemas[name],
            "annotations": {
                "readOnlyHint": True,
                "openWorldHint": name in OPEN_WORLD_TOOLS,
            },
        } for name in READONLY_TOOLS]

    @staticmethod
    def _schema(model) -> dict:
        schema = model.model_json_schema()
        schema.pop("title", None)
        return schema

    def _as_of(self, result: dict) -> str:
        """数据时点：优先取结果自带字段，其次取数据集创建时间，最后落到当前时间。"""
        for key in ("as_of", "data_as_of", "generated_at", "created_at"):
            if result.get(key):
                return str(result[key])
        dataset_ids: list[str] = []
        dataset = result.get("dataset")
        if isinstance(dataset, dict) and dataset.get("dataset_id"):
            dataset_ids.append(str(dataset["dataset_id"]))
        if result.get("dataset_id"):
            dataset_ids.append(str(result["dataset_id"]))
        datasets = result.get("datasets")
        if isinstance(datasets, list):
            dataset_ids.extend(str(item) for item in datasets if isinstance(item, str))
        stamps = []
        for dataset_id in dataset_ids:
            try:
                summary = self.datasets.get(dataset_id)
            except Exception:
                summary = None
            if summary and summary.get("created_at"):
                stamps.append(str(summary["created_at"]))
        return max(stamps) if stamps else _now_text()

    def _provenance(self, name: str, payload: dict, as_of: str) -> dict:
        """统一来源字段：缺数据时填 not_available，不编造数据集哈希/快照号。"""
        dataset = payload.get("dataset") if isinstance(payload.get("dataset"), dict) else {}
        dataset_ids: list[str] = []
        if dataset.get("dataset_id"):
            dataset_ids.append(str(dataset["dataset_id"]))
        if payload.get("dataset_id"):
            dataset_ids.append(str(payload["dataset_id"]))
        if isinstance(payload.get("datasets"), list):
            dataset_ids.extend(
                str(item) for item in payload["datasets"] if isinstance(item, str))
        dataset_ids = list(dict.fromkeys(dataset_ids))

        shas: list[str] = []
        snapshots: list[str] = []
        direct_sha = payload.get("dataset_sha256") or payload.get("sha256") or dataset.get("sha256")
        if direct_sha:
            shas.append(str(direct_sha))
        if dataset.get("dataset_id") and dataset.get("version") is not None:
            snapshots.append(f"{dataset['dataset_id']}@v{dataset['version']}")
        for dataset_id in dataset_ids:
            try:
                summary = self.datasets.get(dataset_id)
            except Exception:
                summary = None
            if not summary:
                continue
            if summary.get("sha256"):
                shas.append(str(summary["sha256"]))
            if summary.get("version") is not None:
                snapshots.append(f"{dataset_id}@v{summary['version']}")
        # 清单类工具（目录/数据集列表/模块列表）不绑定单一快照，显式标 not_available。
        if name in ("catalog_search", "dataset_list", "analysis_modules"):
            shas, snapshots = [], []
        dataset_sha = "|".join(dict.fromkeys(shas)) if shas else NOT_AVAILABLE
        snapshot_id = "|".join(dict.fromkeys(snapshots)) if snapshots else NOT_AVAILABLE
        grade = str(payload.get("grade") or "").upper()
        if grade not in VALID_GRADES:
            grade = "L1"  # 仓内确定性读取/注册数据集视为 L1；外部新闻源才会降级
        status = payload.get("status")
        if not status:
            status = "ok" if payload.get("ok", True) else "error"
        return {
            "provider": PROVIDERS.get(name, NOT_AVAILABLE),
            "dataset_sha": dataset_sha,
            "snapshot_id": snapshot_id,
            "as_of": as_of,
            "grade": grade,
            "cached": bool(payload.get("cached", False)),
            "status": str(status),
        }

    def _compliant(self, name: str, result: dict) -> dict:
        """统一附加合规字段（不投资建议 + 数据时点 + 来源 provenance）。"""
        payload = dict(result) if isinstance(result, dict) else {"result": result}
        payload.setdefault("not_investment_advice", NOT_INVESTMENT_ADVICE)
        payload["as_of"] = self._as_of(payload)
        payload["provenance"] = self._provenance(name, payload, payload["as_of"])
        # S5-T07：MCP 返回同样标记 untrusted_ingest 并声明分隔符（引用不等于指令）
        payload = mark_payload(payload)
        return payload

    async def report_get(self, report_id: str) -> dict:
        """只读读取报告全文、引用与免责声明；报告不存在返回 not_found。"""
        try:
            report = self.reports.get(report_id)
        except ReportError as e:
            return {"ok": False, "status": "not_found" if e.code == "report_not_found" else "error",
                    "error": str(e), "code": e.code, "hint": e.hint,
                    "disclaimer": DISCLAIMER}
        citations = list(report.get("citations") or [])
        for block in report.get("blocks") or []:
            citations.extend(block.get("citations") or [])
        return {
            "ok": True,
            "report_id": report_id,
            "status": report.get("status", ""),
            "report": report,
            "reports": report,  # 兼容别名：调用方既可读 report 也可读 reports
            "citations": citations,
            "spec_hash": report.get("spec_hash", ""),
            "disclaimer": DISCLAIMER,
        }

    def _match_report_hash(self, needle: str, matches: list[dict]) -> None:
        """扫描已存报告：spec_hash / 块源哈希 / 产物文件 sha256 命中即记录。"""
        rows = self.db.query("SELECT id, spec_json FROM reports ORDER BY created_at DESC")
        for row in rows:
            try:
                spec = json.loads(row.get("spec_json") or "{}")
            except (TypeError, json.JSONDecodeError):
                spec = {}
            if str(spec.get("spec_hash") or "").lower() == needle:
                matches.append({"report_id": row["id"], "field": "spec_hash",
                                "value": spec.get("spec_hash", "")})
            self._match_report_blocks(row["id"], spec, needle, matches)
            payload = self.reports.store.get(row["id"])
            self._match_report_files(row["id"], (payload or {}).get("files") or [],
                                     needle, matches)

    @staticmethod
    def _match_report_blocks(report_id: str, spec: dict, needle: str,
                             matches: list[dict]) -> None:
        for block in spec.get("blocks") or []:
            source = block.get("source") or {}
            for field in ("result_hash", "chart_spec_hash", "sql_hash"):
                value = str(source.get(field) or "")
                if value and value.lower() == needle:
                    matches.append({"report_id": report_id, "field": field,
                                    "value": value, "block_id": block.get("id", "")})

    @staticmethod
    def _match_report_files(report_id: str, files: list[dict], needle: str,
                            matches: list[dict]) -> None:
        for item in files:
            value = str(item.get("sha256") or "")
            if value and value.lower() == needle:
                matches.append({"report_id": report_id, "field": "file_sha256",
                                "value": value, "format": item.get("format", "")})

    def report_verify(self, hash: str) -> dict:  # noqa: A002 - MCP 字段名固定为 hash
        """校验哈希是否命中任一已存报告的 spec_hash / 块源哈希 / 产物文件 sha256。"""
        needle = str(hash or "").strip().lower()
        matches: list[dict] = []
        if needle:
            self._match_report_hash(needle, matches)
        verified = bool(matches)
        return {
            "ok": True,
            "hash": hash,
            "verified": verified,
            "status": "matched" if verified else "not_found",
            "matches": matches,
            "disclaimer": DISCLAIMER,
        }

    def decisions_get(self, symbol: str) -> dict:
        """只读返回同标的已结算决策与反思；未结算决策不展示。"""
        code = str(symbol or "").strip().zfill(6)
        if not code.isdigit() or len(code) != 6:
            return {"ok": False, "status": "uncertain", "error": f"非法股票代码: {symbol}"}
        decisions = self.decisions.history_for(code)
        return {
            "ok": True,
            "symbol": code,
            "decisions": decisions,
            "count": len(decisions),
            "disclaimer": DISCLAIMER,
        }

    def documents_list(self) -> dict:
        """只读列出已入库文档摘要（方案 §11：MCP 只加只读 documents_list，不暴露抽取写入）。"""
        rows = [document_summary(item) for item in self.documents.list()]
        return {
            "ok": True,
            "documents": rows,
            "count": len(rows),
            "disclaimer": DISCLAIMER,
        }

    @staticmethod
    def _is_network_tool(name: str) -> bool:
        return name in OPEN_WORLD_TOOLS

    async def _invoke_handler(self, handler, arguments: dict) -> dict:
        result = handler(**arguments)
        if inspect.isawaitable(result):
            result = await result
        return result

    async def _call_gated(self, name: str, handler, arguments: dict) -> dict:
        """触网工具经 Semaphore(2) 闸门；等待超时返回 timeout，不重试不排队打满。"""
        if not self._is_network_tool(name):
            return await self._invoke_handler(handler, arguments)
        try:
            await asyncio.wait_for(self._network_semaphore.acquire(),
                                   timeout=self.network_timeout_seconds)
        except TimeoutError:
            return {
                "ok": False,
                "status": TIMEOUT,
                "error": f"触网并发闸门等待超时（>{self.network_timeout_seconds}s）",
                "retryable": False,
            }
        try:
            return await self._invoke_handler(handler, arguments)
        finally:
            self._network_semaphore.release()

    def _record_call(self, name: str, elapsed_ms: int, is_network: bool,
                     ok: bool, status: str, error: str = "") -> None:
        """写 mcp_calls 审计行；审计失败不影响工具返回。"""
        try:
            self.db.execute(
                "INSERT INTO mcp_calls(tool, elapsed_ms, is_network, ok, status,"
                " error, created_at) VALUES(?,?,?,?,?,?,?)",
                (name, int(elapsed_ms), int(is_network), int(ok), status,
                 str(error)[:500], _now_text()))
        except Exception:
            logger.warning("mcp_calls 审计写入失败: %s", name, exc_info=True)

    async def call(self, name: str, arguments: dict | None = None) -> dict:
        if name not in READONLY_TOOLS:
            raise ValueError(f"MCP 未暴露工具: {name}")
        extra = {"report_get": self.report_get, "report_verify": self.report_verify,
                 "decisions_get": self.decisions_get,
                 "documents_list": self.documents_list}
        handler = extra.get(name) or getattr(self.tools, name)
        args = arguments or {}
        is_network = self._is_network_tool(name)
        started = time.perf_counter()
        error = ""
        try:
            result = await self._call_gated(name, handler, args)
            result = self._compliant(name, result)
            status = str((result.get("provenance") or {}).get("status", "ok"))
            ok = bool(result.get("ok", True)) and status not in (TIMEOUT, "error")
            error = str(result.get("error") or "")
            return result
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            ok_flag = locals().get("ok", False)
            status_flag = locals().get("status", "error")
            self._record_call(name, elapsed_ms, is_network, bool(ok_flag),
                              str(status_flag), error)

    @staticmethod
    def text_result(result: dict) -> dict:
        return {
            "content": [{"type": "text",
                         "text": json.dumps(result, ensure_ascii=False, default=str)}],
            "isError": not result.get("ok", True),
        }
