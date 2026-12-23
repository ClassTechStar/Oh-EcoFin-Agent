"""报告契约（M5）。
报告由有序 block 组成：分析块、SQL 块、叙述文本块。分析/SQL 块在服务端
重新执行并记录数据版本与哈希，确保报告数字可回溯到数据集快照与工具结果。
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Union
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field


class ReportError(ValueError):
    def __init__(self, message: str, *, code: str = "report_error",
                 hint: str = ""):
        super().__init__(message)
        self.code = code
        self.hint = hint


class ReportAuditError(ReportError):
    """报告数字/证据未通过质量闸门（报告已保存为 blocked，供审计页查看）。"""

    def __init__(self, message: str, report_id: str, audit: dict):
        super().__init__(message, code="audit_blocked",
                         hint="查看审计页/GET /api/audit/reports/{report_id}")
        self.report_id = report_id
        self.audit = audit


class Citation(BaseModel):
    """报告引用；新增字段全部可选，旧 citations 可直接反序列化。"""

    model_config = ConfigDict(extra="allow")

    n: int | None = None
    tool: str = ""
    args: str = ""
    ts: str = ""
    excerpt: str = ""
    title: str = ""
    url: str = ""
    source: str = ""
    grade: str = ""
    grade_reason: str = ""


def _citation_value(citation: Any, key: str, default: Any = "") -> Any:
    if isinstance(citation, dict):
        return citation.get(key, default)
    return getattr(citation, key, default)


def report_citations(spec: dict) -> list[dict[str, Any]]:
    """从新/旧 report spec 提取引用，补齐展示字段且不修改原数据。

    兼容顶层 ``citations``、块级 citations、嵌套 research/final report，
    以及旧 request manifest。没有 grade 的旧引用保留为空，由渲染器显示“—”。
    """
    groups: list[Any] = [spec.get("citations")]
    request = spec.get("request")
    if isinstance(request, dict):
        groups.append(request.get("citations"))
    for container in ("research_report", "final_report", "report"):
        nested = spec.get(container)
        if isinstance(nested, dict):
            groups.append(nested.get("citations"))
    for block in spec.get("blocks") or []:
        if isinstance(block, dict):
            groups.append(block.get("citations"))
    for source in spec.get("sources") or []:
        if not isinstance(source, dict):
            continue
        if isinstance(source.get("citations"), (list, tuple)):
            groups.append(source["citations"])
        elif any(key in source for key in ("n", "url", "excerpt", "grade")):
            groups.append([source])

    rows: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    for group in groups:
        if not isinstance(group, (list, tuple)):
            continue
        for citation in group:
            if citation is None:
                continue
            grade = str(_citation_value(citation, "grade", "") or "").strip().upper()
            reason = str(
                _citation_value(citation, "grade_reason", "")
                or _citation_value(citation, "reason", "")
                or ""
            ).strip()
            row = {
                "n": _citation_value(citation, "n", ""),
                "tool": str(_citation_value(citation, "tool", "") or ""),
                "args": str(_citation_value(citation, "args", "") or ""),
                "ts": str(_citation_value(citation, "ts", "") or ""),
                "excerpt": str(_citation_value(citation, "excerpt", "") or ""),
                "title": str(_citation_value(citation, "title", "") or ""),
                "url": str(_citation_value(citation, "url", "") or ""),
                "source": str(_citation_value(citation, "source", "") or ""),
                "grade": grade,
                "grade_reason": reason,
            }
            identity = tuple(row[key] for key in (
                "n", "tool", "url", "title", "excerpt", "grade", "grade_reason"))
            if identity in seen:
                continue
            seen.add(identity)
            headline = row["title"] or row["excerpt"] or row["source"] or row["tool"] or row["url"]
            details = [headline]
            if row["title"] and row["excerpt"] and row["excerpt"] != row["title"]:
                details.append(row["excerpt"])
            meta = " · ".join(part for part in (
                row["source"] if row["source"] != headline else "",
                row["tool"] if row["tool"] != headline else "",
                row["ts"], row["url"],
            ) if part)
            if meta:
                details.append(meta)
            row["display_text"] = "\n".join(part for part in details if part)
            try:
                scheme = urlsplit(row["url"]).scheme.casefold() if row["url"] else ""
            except ValueError:
                scheme = ""
            row["safe_url"] = row["url"] if scheme in {"http", "https"} else ""
            rows.append(row)
    return rows


class ReportCitationBlock(BaseModel):
    citations: list[Citation] = Field(default_factory=list)


class ReportAnalysisBlock(ReportCitationBlock):
    model_config = ConfigDict(extra="forbid")

    type: Literal["analysis"] = "analysis"
    title: str = Field("", max_length=120)
    dataset_id: str = Field(..., min_length=1, max_length=64)
    module: str = Field(..., min_length=1, max_length=32)
    params: dict[str, Any] = Field(default_factory=dict)
    version: int | None = Field(None, ge=1)


class ReportSqlBlock(ReportCitationBlock):
    model_config = ConfigDict(extra="forbid")

    type: Literal["sql"] = "sql"
    title: str = Field("", max_length=120)
    dataset_id: str = Field("", max_length=64)
    sql: str = Field(..., min_length=1, max_length=20000)
    limit: int = Field(200, ge=1, le=2000)


class ReportTextBlock(ReportCitationBlock):
    model_config = ConfigDict(extra="forbid")

    type: Literal["text"] = "text"
    title: str = Field("", max_length=120)
    text: str = Field(..., min_length=1, max_length=20000)


class ExtractionPoint(BaseModel):
    """抽取块里的一个要点：原文逐字 quote + 页码定位（方案 §4.2）+ 账本溯源可选字段。

    注意：status / item_id 等仅作提示，服务端仍强制回查 extraction_items 的 confirmed 记录，
    客户端自报 ``status='confirmed'`` 不能绕过门禁。
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["figure", "fact", "risk", "guidance"]
    text: str = Field(..., min_length=1, max_length=500)
    value: float | None = None
    unit: str = Field("", max_length=16)
    quote: str = Field(..., min_length=1, max_length=500)
    page: int = Field(..., ge=1)
    item_id: str = Field("", max_length=64)
    source_method: str = Field("", max_length=16)
    status: str = Field("", max_length=16)
    confirmed_by: str = Field("", max_length=64)
    confirmed_at: str = Field("", max_length=32)


class ReportExtractionBlock(ReportCitationBlock):
    """文本证据块（方案 §4）：doc_id + sha + points，导出时按引用编号附「文档名 + 页 + sha」。"""

    model_config = ConfigDict(extra="forbid")

    type: Literal["extraction"] = "extraction"
    title: str = Field("", max_length=120)
    doc_id: str = Field(..., min_length=1, max_length=64)
    sha: str = Field("", max_length=64)
    points: list[ExtractionPoint] = Field(..., min_length=1, max_length=20)


class ReportPortfolioBlock(ReportCitationBlock):
    """组合优化诊断块（第二轮 §8）：服务端按权重/换手/漂移渲染图表与表格并入证据账本。"""

    model_config = ConfigDict(extra="forbid")

    type: Literal["portfolio"] = "portfolio"
    title: str = Field("", max_length=120)
    view: Literal[
        "weights_pie", "drift_heatmap", "turnover_compare", "ic_decay", "risk_control",
        "nav_comparison", "underwater", "monthly_heatmap", "risk_return",
    ]
    payload: dict[str, Any] = Field(default_factory=dict)


ReportBlock = Annotated[
    Union[ReportAnalysisBlock, ReportSqlBlock, ReportTextBlock, ReportExtractionBlock, ReportPortfolioBlock],
    Field(discriminator="type"),
]


class ReportComposeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field("数据分析报告", min_length=1, max_length=120)
    subtitle: str = Field("", max_length=200)
    blocks: list[ReportBlock] = Field(..., min_length=1, max_length=30)
    citations: list[Citation] = Field(default_factory=list, max_length=200)


class ReportFileInfo(BaseModel):
    format: Literal["html", "docx", "xlsx", "pptx"]
    filename: str
    sha256: str
    bytes: int
