"""报告服务（M5）：组合分析/SQL/文本块 → report spec → HTML/Word/Excel。"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.analysis.common import payload_hash
from backend.analysis.models import AnalysisError
from backend.analysis.service import AnalysisService
from backend.audit.service import AuditService
from backend.config import Settings
from backend.datasets.documents import DocumentService
from backend.engine.prompts import DISCLAIMER
from backend.extraction.items import ExtractionItemStore
from backend.extraction.store import points_digest
from backend.extraction.validate import locate
from backend.query.engine import QueryEngine, QueryExecutionError
from backend.query.guard import SqlGuardError
from backend.reports.models import (
    ReportAuditError,
    ReportComposeRequest,
    ReportError,
)
from backend.reports.portfolio_blocks import render_portfolio_block
from backend.reports.store import ReportStore
from backend.trace import AgentMessageStore, current_trace_id, make_payload_ref
from backend.version import APP_VERSION

MEDIA_TYPES = {
    "html": "text/html; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _safe_filename(text: str) -> str:
    """导出文件名白字符净化：剥离控制字符/换行/路径分隔符/引号，折叠连续点并去首尾点空格。"""
    clean = re.sub(r"[\x00-\x1f\x7f\\/:*?\"<>|]+", "_", str(text or ""))
    clean = re.sub(r"\.{2,}", ".", clean).strip(" .")
    return clean[:80].rstrip(" .") or "report"


def _audit_blocked_message(spec: dict) -> str:
    audit = spec.get("audit") or {}
    base = f"报告数字未通过证据审计：{audit.get('claims_failed', 0)} 个数字缺证据"
    parts = []
    rp = audit.get("return_promise_scan") or {}
    if int(rp.get("hit_count") or 0) > 0:
        parts.append(f"报告收益表述合规审查阻断：命中 {rp['hit_count']} 处收益承诺类表述（需人工复核）")
    rt = audit.get("rating_terms_scan") or {}
    if int(rt.get("hit_count") or 0) > 0:
        parts.append(f"合规场景评级词汇阻断：命中 {rt['hit_count']} 处禁用荐股评级词（需人工复核）")
    if parts:
        extra = "；".join(parts)
        return f"{extra}；另 {base}" if int(audit.get("claims_failed") or 0) > 0 else extra
    return base


class ReportService:
    def __init__(self, db, settings: Settings, analysis: AnalysisService,
                 query: QueryEngine, audit: AuditService | None = None,
                 documents: DocumentService | None = None):
        self.settings = settings
        self.db = db
        self.analysis = analysis
        self.query = query
        self.store = ReportStore(db)
        self.audit = audit or AuditService(db, settings)
        self.documents = documents or DocumentService(db, settings)
        self.extraction_items = ExtractionItemStore(db)
        self.report_dir = Path(settings.reports.dir)
        self._warmup_charts()

    @staticmethod
    def _warmup_charts() -> None:
        """桌面端预热图表后端；Android 裁剪环境无 matplotlib 时安全跳过。"""
        try:
            from backend.platform import is_android

            if is_android():
                return
            from backend.reports.charts import warmup_charts

            warmup_charts()
        except ImportError:
            pass
        except Exception:
            # 预热失败不能阻止报告服务启动；真正渲染时仍会暴露具体错误。
            import logging

            logging.getLogger(__name__).warning(
                "图表后端预热失败（忽略，首次渲染时重试）", exc_info=True)

    # ---------- 组合 ----------

    def compose(self, request: ReportComposeRequest) -> dict:
        max_blocks = int(self.settings.reports.max_blocks)
        if len(request.blocks) > max_blocks:
            raise ReportError(
                f"报告块数超过上限: {len(request.blocks)} > {max_blocks}",
                code="too_many_blocks")
        report_id = f"rpt_{uuid.uuid4().hex[:12]}"
        created_at = _now()
        blocks: list[dict] = []
        sources: list[dict] = []
        datasets: dict[str, dict] = {}
        citation_start = len(request.citations)
        for index, block in enumerate(request.blocks, start=1):
            rendered, source = self._render_block(
                block, f"b{index}", datasets, citation_start)
            citation_start += len(rendered.get("citations") or [])
            blocks.append(rendered)
            sources.append(source)
        spec = self._build_spec(request, report_id, created_at, blocks, sources, datasets)
        audit = self._audit_spec(spec)
        spec["audit"] = audit
        status = "ready" if audit["status"] == "passed" else "blocked"
        spec["status"] = status
        self._record_report_trace(report_id, str(spec.get("trace_id") or ""))
        return self._export_spec(spec, report_id, blocks, status)

    def _record_report_trace(self, report_id: str, trace_id: str) -> None:
        """trace 上下文内登记报告生成与审计结果的 ACP 信封（失败不阻断报告主流程）。"""
        if not trace_id:
            return
        try:
            store = AgentMessageStore(self.db)
            store.append(trace_id=trace_id, sender="orchestrator", recipient="report_service",
                         msg_type="request",
                         payload_ref=make_payload_ref("report_request", {"report_id": report_id}))
            store.append(trace_id=trace_id, sender="report_service", recipient="orchestrator",
                         msg_type="result", payload_ref=f"report://{report_id}")
            store.append(trace_id=trace_id, sender="audit_service", recipient="orchestrator",
                         msg_type="result", payload_ref=f"audit://{report_id}")
        except Exception:
            import logging

            logging.getLogger(__name__).warning("报告 trace 信封落库失败（忽略）", exc_info=True)

    # ---------- 块渲染（text / analysis / sql / extraction） ----------

    def _render_block(self, block, block_id: str, datasets: dict[str, dict],
                      citation_start: int = 0) -> tuple[dict, dict]:
        """渲染单个块并收集其引用；datasets 为跨块的产物登记表（原地更新）。"""
        if block.type == "text":
            rendered, source = self._render_text_block(block, block_id)
        elif block.type == "analysis":
            rendered, source = self._render_analysis_block(block, block_id, datasets)
        elif block.type == "extraction":
            rendered, source = self._render_extraction_block(block, block_id, citation_start)
        elif block.type == "portfolio":
            rendered, source = render_portfolio_block(block, block_id)
        else:
            rendered, source = self._render_sql_block(block, block_id, datasets)
        if block.citations:
            extra = [c.model_dump(mode="json") for c in block.citations]
            rendered["citations"] = list(rendered.get("citations") or []) + extra
        return rendered, source

    @staticmethod
    def _render_text_block(block, block_id: str) -> tuple[dict, dict]:
        title = block.title or "说明"
        source = {
            "type": "narrative", "result_hash": "", "chart_spec_hash": "",
            "sql_hash": "", "dataset_name": "", "dataset_version": None,
            "dataset_sha256": "", "dataset_id": "",
            "block_id": block_id, "block_title": title,
        }
        rendered = {
            "id": block_id, "type": "text", "title": title,
            "text": block.text, "source": source,
            "warnings": [], "chart": None, "chart_image": "",
        }
        return rendered, source

    def _render_analysis_block(self, block, block_id: str,
                               datasets: dict[str, dict]) -> tuple[dict, dict]:
        try:
            result = self.analysis.run(
                block.module, block.dataset_id, block.params, block.version)
        except AnalysisError as e:
            raise ReportError(
                f"分析块 {block_id} 失败: {e}", code=e.code,
                hint=e.hint) from e
        title = block.title or result["label"]
        chart = result.get("chart")
        if chart:
            # 图表规格的 created_at 不参与报告复现哈希
            chart = {key: value for key, value in chart.items()
                     if key != "created_at"}
        source = {
            "type": "analysis",
            "dataset_id": result["dataset"]["dataset_id"],
            "dataset_name": result["dataset"]["name"],
            "dataset_version": result["dataset"]["version"],
            "dataset_sha256": result["dataset"]["sha256"],
            "module": result["module"],
            "params": result["params"],
            "result_hash": result["result_hash"],
            "chart_spec_hash": (chart or {}).get("spec_hash", ""),
            "sql_hash": "",
            "block_id": block_id, "block_title": title,
        }
        datasets[result["dataset"]["dataset_id"]] = {
            key: result["dataset"].get(key)
            for key in ("dataset_id", "name", "version", "sha256",
                        "table_name", "rows", "columns")
        }
        rendered = {
            "id": block_id, "type": "analysis", "title": title,
            "module": result["module"], "label": result["label"],
            "params": result["params"], "data": result["data"],
            "chart": chart,
            "chart_image": f"charts/{block_id}.png" if chart else "",
            "warnings": result.get("warnings") or [],
            "source": source,
        }
        return rendered, source

    def _render_sql_block(self, block, block_id: str,
                          datasets: dict[str, dict]) -> tuple[dict, dict]:
        try:
            result = self.query.execute(
                block.sql, max_rows=block.limit,
                dataset_ids=[block.dataset_id] if block.dataset_id else None)
        except (SqlGuardError, QueryExecutionError) as e:
            raise ReportError(
                f"SQL 块 {block_id} 失败: {e}",
                code=getattr(e, "code", "execution_error"),
                hint=getattr(e, "hint", "")) from e
        title = block.title or "SQL 查询"
        first = self._dataset_meta(result["datasets"][0]) if result["datasets"] else {}
        if first:
            datasets[first["dataset_id"]] = first
        source = {
            "type": "sql", "sql": block.sql,
            "sql_hash": result["sql_hash"],
            "result_hash": result["result_hash"],
            "dataset_id": first.get("dataset_id", ""),
            "dataset_name": first.get("name", ""),
            "dataset_version": first.get("version"),
            "dataset_sha256": first.get("sha256", ""),
            "chart_spec_hash": "",
            "datasets": result["datasets"],
            "block_id": block_id, "block_title": title,
        }
        rendered = {
            "id": block_id, "type": "sql", "title": title,
            "sql": block.sql, "columns": result["columns"],
            "rows": result["rows"], "row_count": result["row_count"],
            "truncated": result["truncated"], "warnings": [],
            "chart": None, "chart_image": "", "source": source,
        }
        return rendered, source

    def _render_extraction_block(self, block, block_id: str,
                                 citation_start: int = 0) -> tuple[dict, dict]:
        """抽取块（方案 §4 + 第二轮 §9.1）：逐点回原文定位且必须有 confirmed 账本记录。"""
        doc = self.documents.get(block.doc_id)
        if doc is None:
            raise ReportError(
                f"抽取块 {block_id} 的文档不存在: {block.doc_id}",
                code="document_not_found",
                hint="先在「数据 → 文档」导入，再重新抽取")
        if block.sha and block.sha != doc["sha256"]:
            raise ReportError(
                f"抽取块 {block_id} 的 sha 与文档快照不一致",
                code="document_sha_mismatch", hint="文档已更新，请重新抽取后再收录")
        pages = [page["text"] for page in self.documents.pages(block.doc_id)]
        points = self._locate_confirmed_points(block, block_id, pages)
        title = block.title or f"文档要点：{doc['name']}"
        result_hash = points_digest(points)
        source = {
            "type": "extraction", "doc_id": doc["doc_id"], "doc_name": doc["name"],
            "doc_sha256": doc["sha256"], "page_count": int(doc["pages"]),
            "result_hash": result_hash, "chart_spec_hash": "", "sql_hash": "",
            "dataset_name": "", "dataset_version": None, "dataset_sha256": "",
            "dataset_id": "", "block_id": block_id, "block_title": title,
            "confirmation_gate": "confirmed_only",
        }
        rendered = {
            "id": block_id, "type": "extraction", "title": title,
            "doc_id": doc["doc_id"], "doc_name": doc["name"], "sha": doc["sha256"],
            "points": points, "source": source, "warnings": [],
            "chart": None, "chart_image": "",
            "citations": self._extraction_citations(doc, points, citation_start),
        }
        return rendered, source

    def _locate_confirmed_points(self, block, block_id: str,
                                 pages: list[str]) -> list[dict]:
        points: list[dict] = []
        for point in block.points:
            if locate(pages, point.quote) is None:
                raise ReportError(
                    f"抽取块 {block_id} 的 quote 在原文中定位不到: {point.quote[:24]}",
                    code="locator_unresolvable",
                    hint="quote 必须逐字出现在原文；请重新抽取该点")
            confirmed = self.extraction_items.find_confirmed(
                block.doc_id, quote=point.quote, value=point.value, unit=point.unit,
                item_id=point.item_id)
            if confirmed is None:
                raise ReportError(
                    f"抽取块 {block_id} 含未确认（非 confirmed）要点: {point.quote[:24]}",
                    code="unconfirmed_extraction",
                    hint="报告 extraction 块只认 extraction_items 中 status='confirmed' 的记录；"
                         "请先在抽取预览逐项确认或点击收录")
            page_text = pages[int(confirmed["page"]) - 1] \
                if 1 <= int(confirmed["page"]) <= len(pages) else ""
            start = page_text.find(point.quote)
            locator = ({"page": int(confirmed["page"]), "char_start": start,
                        "char_end": start + len(point.quote)} if start >= 0
                       else locate(pages, point.quote))
            points.append({
                "kind": point.kind, "text": point.text, "value": point.value,
                "unit": point.unit, "quote": point.quote, **locator,
                "item_id": confirmed["id"], "source_method": confirmed["source_method"],
                "status": "confirmed", "confirmed_by": confirmed["confirmed_by"],
                "confirmed_at": confirmed["confirmed_at"],
            })
        return points

    @staticmethod
    def _extraction_citations(doc: dict, points: list[dict],
                              citation_start: int) -> list[dict]:
        """按既有引用编号规则附「文档名 + 页/段 + sha」（方案 §4.1）。"""
        citations = []
        for index, point in enumerate(points, start=1):
            citations.append({
                "n": citation_start + index,
                "tool": "document",
                "args": f"{doc['name']} 第 {point['page']} 页",
                "ts": doc.get("created_at", ""),
                "excerpt": point["quote"],
                "title": doc["name"],
                "url": "",
                "source": f"{doc['name']} · 第 {point['page']} 页",
                "grade": "L1",
                "grade_reason": "文档原文逐字定位（sha256 可回溯）",
            })
        return citations

    # ---------- 规格与审计 ----------

    def _build_spec(self, request: ReportComposeRequest, report_id: str,
                    created_at: str, blocks: list[dict], sources: list[dict],
                    datasets: dict[str, dict]) -> dict:
        spec = {
            "report_id": report_id,
            "title": request.title,
            "subtitle": request.subtitle,
            "status": "auditing",
            "created_at": created_at,
            "request": request.model_dump(mode="json"),
            "citations": [c.model_dump(mode="json") for c in request.citations],
            "blocks": blocks,
            "sources": sources,
            "datasets": sorted(datasets.values(), key=lambda d: str(d.get("name"))),
            "max_table_rows": int(self.settings.reports.max_table_rows),
            "disclaimer": DISCLAIMER,
        }
        if bool(getattr(self.settings.reports, "forbid_rating_terms", False)):
            # 合规场景标志不进 spec_hash 载荷，仅驱动独立合规扫描与 trace 元数据
            spec["compliance_scenario"] = {"forbid_rating_terms": True}
        hash_payload = {
            "title": spec["title"],
            "subtitle": spec["subtitle"],
            "blocks": spec["blocks"],
            "sources": spec["sources"],
            "datasets": spec["datasets"],
            "max_table_rows": spec["max_table_rows"],
            "disclaimer": spec["disclaimer"],
        }
        if spec["citations"]:
            # 空引用不改变旧报告的哈希口径；新引用参与复现校验。
            hash_payload["citations"] = spec["citations"]
        spec["spec_hash"] = payload_hash(hash_payload)
        spec["manifest"] = self._build_manifest(spec)
        # trace_id 属于单次请求元数据，不参与内容 spec_hash/manifest 计算
        trace_id = current_trace_id()
        if trace_id:
            spec["trace_id"] = trace_id
            spec["metadata"] = {"trace_id": trace_id}
        return spec

    def _audit_spec(self, spec: dict) -> dict:
        try:
            return self.audit.audit_report(spec)
        except Exception as e:
            raise ReportError(
                f"报告审计失败: {type(e).__name__}: {e}", code="audit_error",
                hint="检查证据构建与数字解析") from e

    # ---------- 导出 ----------

    def _render_formats(self, report_dir: Path, blocks: list[dict],
                        spec: dict):
        """渲染图表与三格式成品（html/docx/xlsx 并行）；单块失败由调用方统一回滚。"""
        # 渲染依赖（matplotlib/python-docx）按需加载，避免拖慢服务冷启动
        from concurrent.futures import ThreadPoolExecutor

        from backend.reports.charts import render_chart_png
        from backend.reports.docx_report import render_docx
        from backend.reports.html_report import render_html
        from backend.reports.xlsx_report import render_xlsx

        # 性能：三种格式（html/docx/xlsx）只读 spec、无共享可变状态，线程池并行；
        # 图表 PNG 依赖 matplotlib（官方声明非线程安全），保持串行渲染。
        # 前提约束：三个 render_* 渲染器今后不得引入模块级可变状态（如全局样式缓存），
        # 否则线程安全前提被破坏——code review 需把关。
        for block in blocks:
            if block.get("chart") and block.get("chart_image"):
                render_chart_png(
                    block["chart"], report_dir / block["chart_image"],
                    dpi=int(self.settings.reports.chart_dpi))
        with ThreadPoolExecutor(max_workers=3,
                                thread_name_prefix="report-render") as pool:
            html_fut = pool.submit(render_html, spec, report_dir)
            docx_fut = pool.submit(render_docx, spec, report_dir)
            xlsx_fut = pool.submit(render_xlsx, spec, report_dir)
            return html_fut.result(), docx_fut.result(), xlsx_fut.result()

    def _export_spec(self, spec: dict, report_id: str, blocks: list[dict],
                     status: str) -> dict:
        report_dir = self.report_dir / report_id
        report_dir.mkdir(parents=True, exist_ok=True)
        if status == "blocked":
            (report_dir / "spec.json").write_text(
                json.dumps(spec, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8")
            self.store.save(report_id, spec["title"], spec["subtitle"],
                            "blocked", spec)
            raise ReportAuditError(
                _audit_blocked_message(spec), report_id, spec["audit"])
        try:
            html_path, docx_path, xlsx_path = self._render_formats(
                report_dir, blocks, spec)
        except Exception as e:
            shutil.rmtree(report_dir, ignore_errors=True)
            raise ReportError(
                f"报告渲染失败: {type(e).__name__}: {e}", code="render_error",
                hint="检查图表 spec 与数据表后重试") from e
        files = []
        for fmt, path in (("html", html_path), ("docx", docx_path),
                          ("xlsx", xlsx_path)):
            digest = _sha256_file(path)
            files.append({
                "format": fmt, "filename": path.name,
                "sha256": digest, "bytes": path.stat().st_size,
            })
            self.store.add_file(report_id, fmt, path.name, str(path), digest,
                                path.stat().st_size)
        spec["files"] = files
        (report_dir / "spec.json").write_text(
            json.dumps(spec, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8")
        self.store.save(report_id, spec["title"], spec["subtitle"], status, spec)
        return spec

    @staticmethod
    def _build_manifest(spec: dict) -> dict:
        return {
            "report_id": spec["report_id"],
            "spec_hash": spec["spec_hash"],
            "generated_at": spec["created_at"],
            "software": f"oh-ecofin-agent/{APP_VERSION}",
            "datasets": [{
                "dataset_id": dataset.get("dataset_id"),
                "name": dataset.get("name"),
                "version": dataset.get("version"),
                "sha256": dataset.get("sha256"),
            } for dataset in spec.get("datasets") or []],
            "blocks": [{
                "id": block.get("id"),
                "type": block.get("type"),
                "title": block.get("title"),
                "result_hash": (block.get("source") or {}).get("result_hash", ""),
                "chart_spec_hash": (block.get("source") or {}).get("chart_spec_hash", ""),
                "sql_hash": (block.get("source") or {}).get("sql_hash", ""),
                "dataset_sha256": (block.get("source") or {}).get("dataset_sha256", ""),
            } for block in spec.get("blocks") or []],
        }

    def rerun(self, report_id: str) -> dict:
        if bool(getattr(self.settings.reports, "immutable", False)):
            raise ReportError(
                "research 场景已开启报告不可变（reports.immutable=True），禁止重跑覆盖",
                code="report_immutable", hint="如需对照请新建会话生成新报告，而非覆盖既有审计快照")
        payload = self.store.get(report_id)
        if payload is None:
            raise ReportError(f"报告不存在: {report_id}", code="report_not_found")
        old_spec = payload.get("spec") or {}
        request_data = old_spec.get("request")
        if not request_data:
            raise ReportError(
                "报告缺少原始请求，无法重跑", code="no_request",
                hint="M5 之前生成的报告不包含 request manifest")
        request = ReportComposeRequest.model_validate(request_data)
        try:
            new_spec = self.compose(request)
        except ReportAuditError as e:
            return {
                "same": False, "blocked": True,
                "old_report_id": report_id, "report_id": e.report_id,
                "audit": e.audit,
                "differences": ["重跑报告仍被审计阻断"],
            }
        differences = self._compare_specs(old_spec, new_spec)
        return {
            "same": not differences,
            "blocked": False,
            "old_report_id": report_id,
            "report_id": new_spec["report_id"],
            "old_spec_hash": old_spec.get("spec_hash", ""),
            "new_spec_hash": new_spec.get("spec_hash", ""),
            "differences": differences,
        }

    @staticmethod
    def _compare_specs(old: dict, new: dict) -> list[str]:
        differences: list[str] = []
        if old.get("spec_hash") != new.get("spec_hash"):
            differences.append("spec_hash 不一致")
        old_datasets = {d.get("dataset_id"): d for d in old.get("datasets") or []}
        new_datasets = {d.get("dataset_id"): d for d in new.get("datasets") or []}
        for dataset_id in sorted(set(old_datasets) | set(new_datasets)):
            old_dataset = old_datasets.get(dataset_id) or {}
            new_dataset = new_datasets.get(dataset_id) or {}
            if old_dataset.get("version") != new_dataset.get("version"):
                differences.append(f"数据集 {dataset_id} 版本不一致")
            if old_dataset.get("sha256") != new_dataset.get("sha256"):
                differences.append(f"数据集 {dataset_id} sha256 不一致")
        old_blocks = {b.get("id"): b for b in old.get("blocks") or []}
        new_blocks = {b.get("id"): b for b in new.get("blocks") or []}
        for block_id in sorted(set(old_blocks) | set(new_blocks)):
            old_source = (old_blocks.get(block_id) or {}).get("source") or {}
            new_source = (new_blocks.get(block_id) or {}).get("source") or {}
            for key in ("result_hash", "chart_spec_hash", "sql_hash"):
                if old_source.get(key, "") != new_source.get(key, ""):
                    differences.append(f"块 {block_id} {key} 不一致")
        return differences

    def _dataset_meta(self, dataset_id: str) -> dict:
        payload = self.analysis.datasets.store.get_version(dataset_id)
        if not payload:
            return {"dataset_id": dataset_id}
        manifest = payload.get("manifest") or {}
        return {
            "dataset_id": dataset_id,
            "name": payload["name"],
            "version": payload["version"],
            "sha256": payload["sha256"],
            "table_name": payload["table_name"],
            "rows": manifest.get("rows", 0),
            "columns": manifest.get("columns", 0),
        }

    # ---------- 查询/导出 ----------

    def get(self, report_id: str) -> dict:
        payload = self.store.get(report_id)
        if payload is None:
            raise ReportError(f"报告不存在: {report_id}", code="report_not_found")
        spec = payload.get("spec") or {}
        spec = {**spec, "files": [
            {key: f[key] for key in ("format", "filename", "sha256", "bytes")}
            for f in payload.get("files") or []
        ]}
        return spec

    def list(self, limit: int = 50) -> list[dict]:
        rows = self.store.list(limit)
        for row in rows:
            row["files"] = [
                {key: f[key] for key in ("format", "filename", "sha256", "bytes")}
                for f in row.get("files") or []
            ]
        return rows

    def export_path(self, report_id: str, fmt: str) -> tuple[Path, str]:
        payload = self.store.get(report_id)
        if payload is None:
            raise ReportError(f"报告不存在: {report_id}", code="report_not_found")
        if fmt == "pptx":
            return self._pptx_export_path(report_id, payload)
        row = next((f for f in payload["files"] if f["format"] == fmt), None)
        if row is None:
            raise ReportError(f"报告没有 {fmt} 导出", code="export_not_found")
        path = Path(row["path"])
        if not path.is_file():
            raise ReportError(f"报告文件缺失: {path}", code="export_not_found")
        if not path.resolve().is_relative_to(self.report_dir.resolve()):
            raise ReportError("报告文件路径非法", code="export_not_found")
        filename = f"{_safe_filename(payload['title'])}.{fmt}"
        return path, filename

    def _pptx_export_path(self, report_id: str, payload: dict) -> tuple[Path, str]:
        """按需懒生成 PPTX（不影响 compose 的 html/docx/xlsx 三格式契约），严格校验体积预算与目录边界。"""
        import os

        if payload.get("status") != "ready":
            raise ReportError(
                f"报告当前状态为 {payload.get('status') or 'unknown'}（审计未通过/非 ready），禁止导出 PPTX",
                code="report_blocked_export", hint="请修正审计/合规问题并重新生成通过审计的报告")

        budget = max(1, int(getattr(self.settings.reports, "pptx_max_bytes", 5242880)))
        report_dir = (self.report_dir / report_id).resolve()
        if not report_dir.is_relative_to(self.report_dir.resolve()):
            raise ReportError("报告目录路径非法", code="export_path_invalid")

        cached_row = next((f for f in payload.get("files", []) if f["format"] == "pptx"), None)
        if cached_row is not None:
            cached_path = Path(cached_row["path"])
            if cached_path.is_file() and cached_path.resolve().is_relative_to(self.report_dir.resolve()):
                if cached_path.stat().st_size <= budget:
                    return cached_path, f"{_safe_filename(payload['title'])}.pptx"

        from backend.reports.pptx_report import render_pptx

        report_dir.mkdir(parents=True, exist_ok=True)
        tmp_out = report_dir / f".{report_id}.pptx.part"
        render_pptx({**(payload.get("spec") or {}), "title": payload["title"],
                     "subtitle": payload.get("subtitle") or ""}, report_dir, tmp_out)
        size = tmp_out.stat().st_size if tmp_out.is_file() else 0
        if size <= 0 or size > budget:
            tmp_out.unlink(missing_ok=True)
            raise ReportError(
                f"PPTX 文件体积 {size} 字节超出 pptx_max_bytes 预算 {budget} 字节",
                code="pptx_budget_exceeded",
                hint="减少报告块数/图表数量，或在 reports.pptx_max_bytes 调高预算后重试")

        final_path = (report_dir / "report.pptx").resolve()
        if not final_path.is_relative_to(self.report_dir.resolve()):
            tmp_out.unlink(missing_ok=True)
            raise ReportError("PPTX 目标路径越界", code="export_path_invalid")
        os.replace(tmp_out, final_path)
        digest = _sha256_file(final_path)
        self.store.add_file(report_id, "pptx", "report.pptx", str(final_path), digest, size)
        return final_path, f"{_safe_filename(payload['title'])}.pptx"
