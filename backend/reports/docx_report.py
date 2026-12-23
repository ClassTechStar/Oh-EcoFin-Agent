"""Word 报告（M5）：python-docx 生成，图表以 PNG 嵌入。"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from backend.reports.models import report_citations

FONT = "Microsoft YaHei"
MUTED_RGB = RGBColor(0x8A, 0x93, 0x9C)


def _east_asia(run) -> None:
    run.font.name = FONT
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), FONT)


def _style_font(style, size: float | None = None) -> None:
    style.font.name = FONT
    if size is not None:
        style.font.size = Pt(size)
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), FONT)


def _shade(cell, color: str) -> None:
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), color)
    cell._tc.get_or_add_tcPr().append(shd)


def _cell_text(cell, value, *, bold: bool = False, size: float = 8.5) -> None:
    cell.text = ""
    paragraph = cell.paragraphs[0]
    run = paragraph.add_run("—" if value is None else str(value))
    run.bold = bold
    run.font.size = Pt(size)
    _east_asia(run)


def _add_table(doc, columns: list[str], rows: list[list], limit: int) -> None:
    table = doc.add_table(rows=1, cols=len(columns))
    table.style = "Table Grid"
    table.autofit = True
    for idx, name in enumerate(columns):
        cell = table.rows[0].cells[idx]
        _cell_text(cell, name, bold=True)
        _shade(cell, "F4F6F8")
    for row in rows[:limit]:
        cells = table.add_row().cells
        for idx, value in enumerate(row):
            _cell_text(cells[idx], value)
    if len(rows) > limit:
        paragraph = doc.add_paragraph()
        run = paragraph.add_run(
            f"仅展示前 {limit} 行，共 {len(rows)} 行；完整数据见 Excel 导出。")
        run.font.size = Pt(8)
        run.font.color.rgb = RGBColor(0x7A, 0x85, 0x90)
        _east_asia(run)


def _add_citations(doc, citations: list[dict]) -> None:
    """引用附录：等级文本始终保留，L1 加粗，L4 灰色弱化。"""
    if not citations:
        return
    heading = doc.add_heading("外部引用与信源等级", level=1)
    for run in heading.runs:
        _east_asia(run)
    for index, citation in enumerate(citations, start=1):
        number = citation.get("n") if citation.get("n") not in (None, "") else index
        paragraph = doc.add_paragraph()
        prefix = paragraph.add_run(f"[{number}] ")
        prefix.bold = citation.get("grade") == "L1"
        _east_asia(prefix)

        text = citation.get("display_text") or "—"
        run = paragraph.add_run(text)
        run.bold = citation.get("grade") == "L1"
        run.font.size = Pt(8.5)
        _east_asia(run)
        if citation.get("grade") == "L4":
            run.font.color.rgb = MUTED_RGB
            prefix.font.color.rgb = MUTED_RGB

        grade = citation.get("grade") or "—"
        reason = citation.get("grade_reason") or "无分级信息"
        grade_run = paragraph.add_run(f"\n信源等级：{grade} · {reason}")
        grade_run.bold = grade == "L1"
        grade_run.font.size = Pt(8)
        _east_asia(grade_run)
        if grade == "L4":
            grade_run.font.color.rgb = MUTED_RGB


def _add_extraction(doc, block: dict) -> None:
    """抽取块：引用卡 = 类型徽标 + 要点 + 原文引用 + 页码（方案 §9）。"""
    for point in block.get("points") or []:
        head = doc.add_paragraph()
        run = head.add_run(
            f"[{point.get('kind')}] {point.get('text')}（第 {point.get('page')} 页）")
        run.bold = True
        run.font.size = Pt(10)
        _east_asia(run)
        quote = doc.add_paragraph()
        quote_run = quote.add_run(str(point.get("quote") or ""))
        quote_run.font.size = Pt(9)
        quote_run.font.color.rgb = RGBColor(0x44, 0x51, 0x5D)
        _east_asia(quote_run)


def _source_text_for_kind(kind, source: dict) -> str:
    """并列分支生成来源说明（避免 elif 嵌套抬高 AST 嵌套深度）。"""
    if kind == "analysis":
        text = (
            f"数据来源：{source.get('dataset_name')} v{source.get('dataset_version')}"
            f" · sha256 {str(source.get('dataset_sha256'))[:16]}…"
            f" · 模块 {source.get('module')}"
            f" · result_hash {source.get('result_hash')}"
        )
        return text + (f" · chart_spec {source.get('chart_spec_hash')}" if source.get("chart_spec_hash") else "")
    if kind == "sql":
        return f"SQL 只读查询 · sql_hash {source.get('sql_hash')} · result_hash {source.get('result_hash')}"
    if kind == "extraction":
        return (f"文本证据 · 文档 {source.get('doc_name')}"
                f" · sha256 {str(source.get('doc_sha256'))[:16]}…"
                f" · result_hash {source.get('result_hash')}")
    if kind == "portfolio":
        base = (f"组合优化确定性计算 · 输入快照 sha256 {str(source.get('dataset_sha256'))[:16]}…"
                f" · result_hash {source.get('result_hash')} · chart_spec {source.get('chart_spec_hash')}")
        return base + (f" · {source['notice']}" if source.get("notice") else "")
    return "叙述文本（非统计证据，数字审计见 M7）"


def _source_line(doc, block: dict) -> None:
    source = block.get("source") or {}
    kind = source.get("type")
    text = _source_text_for_kind(kind, source)
    paragraph = doc.add_paragraph()
    run = paragraph.add_run(text)
    run.font.size = Pt(7.5)
    run.font.color.rgb = RGBColor(0x7A, 0x85, 0x90)
    _east_asia(run)


def render_docx(spec: dict, report_dir: Path) -> Path:
    doc = Document()
    for style_name in ("Normal", "Title", "Subtitle", "Heading 1", "Heading 2"):
        try:
            _style_font(doc.styles[style_name])
        except KeyError:
            continue

    title = doc.add_heading(spec["title"], level=0)
    for run in title.runs:
        _east_asia(run)
    if spec.get("subtitle"):
        subtitle = doc.add_paragraph(spec["subtitle"])
        subtitle.runs[0].italic = True
        subtitle.runs[0].font.size = Pt(11)
        _east_asia(subtitle.runs[0])
    meta = doc.add_paragraph()
    run = meta.add_run(
        f"报告 ID：{spec['report_id']}　生成时间：{spec['created_at']}"
        f"　spec_hash：{spec['spec_hash']}")
    run.font.size = Pt(8.5)
    run.font.color.rgb = RGBColor(0x7A, 0x85, 0x90)
    _east_asia(run)
    if spec.get("datasets"):
        chips = "　".join(
            f"{d['name']} v{d['version']} · {str(d['sha256'])[:12]}…"
            for d in spec["datasets"])
        paragraph = doc.add_paragraph()
        run = paragraph.add_run(chips)
        run.font.size = Pt(8)
        run.font.color.rgb = RGBColor(0x44, 0x51, 0x5D)
        _east_asia(run)

    limit = int(spec.get("max_table_rows") or 200)
    for block in spec.get("blocks") or []:
        heading = doc.add_heading(block.get("title") or "分析", level=1)
        for run in heading.runs:
            _east_asia(run)
        if block["type"] == "text":
            for paragraph_text in str(block.get("text") or "").split("\n\n"):
                paragraph = doc.add_paragraph(paragraph_text)
                for run in paragraph.runs:
                    _east_asia(run)
        elif block["type"] == "sql":
            _add_table(doc, block.get("columns") or [], block.get("rows") or [], limit)
        elif block["type"] == "extraction":
            _add_extraction(doc, block)
        else:
            table = (block.get("data") or {}).get("table") or {}
            _add_table(doc, table.get("columns") or [], table.get("rows") or [], limit)

        relative = block.get("chart_image") or ""
        if relative:
            image_path = report_dir / relative
            if image_path.is_file():
                doc.add_picture(str(image_path), width=Inches(6.2))
                doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER

        for warning in block.get("warnings") or []:
            paragraph = doc.add_paragraph()
            run = paragraph.add_run(f"提示：{warning}")
            run.font.size = Pt(8.5)
            run.font.color.rgb = RGBColor(0x9A, 0x5B, 0x00)
            _east_asia(run)
        _source_line(doc, block)

    _add_citations(doc, report_citations(spec))

    appendix = doc.add_heading("证据与来源", level=1)
    for run in appendix.runs:
        _east_asia(run)
    _add_table(
        doc,
        ["块", "类型", "数据集", "版本", "sha256", "result_hash", "chart/sql hash"],
        [[f"{s.get('block_id')} · {s.get('block_title')}", s.get("type"),
          s.get("dataset_name") or "—", s.get("dataset_version") or "—",
          str(s.get("dataset_sha256") or "—")[:20], s.get("result_hash") or "—",
          s.get("chart_spec_hash") or s.get("sql_hash") or "—"]
         for s in spec.get("sources") or []],
        100,
    )
    paragraph = doc.add_paragraph()
    run = paragraph.add_run(spec.get("disclaimer") or "")
    run.font.size = Pt(8)
    run.font.color.rgb = RGBColor(0x5F, 0x6B, 0x76)
    _east_asia(run)

    output = report_dir / "report.docx"
    doc.save(str(output))
    return output
