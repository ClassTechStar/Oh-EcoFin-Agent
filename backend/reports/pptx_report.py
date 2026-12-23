"""PPTX 报告导出（第二轮 §13 / §2.11#10 DocResearch 导出链扩展）。

沿用 docx/xlsx 报告的同一份 ``spec``、同一份图表 PNG 与引用辅助 ``report_citations``：
- 纯文本框/纯文本表格单元格写入，首字符为 ``=`` / ``+`` / ``@`` / 负号数字时前置空格防公式注入；
- 权重饼图、漂移热力图、回测四图等 portfolio 块既嵌 PNG 图，也写关键数据文本与摘要表，确保
  ``python-pptx`` 重新打开后页数、标题、免责声明、引用与组合权重/漂移数据均可检索；
- ``pptx`` 库在函数内延迟导入（冷启动零开销；未安装环境返回明确 ``pptx_unavailable`` 错误码）。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from backend.reports.models import ReportError, report_citations

_FONT_NAME = "Microsoft YaHei"
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
MAX_TEXT_PER_SLIDE = 700
MAX_SLIDES_PER_BLOCK = 4
MAX_TABLE_COLS = 5
MAX_TABLE_ROWS_ON_SLIDE = 6


def safe_pptx_text(value: Any, max_chars: int = 800) -> str:
    """转为纯文本并做防公式注入处理（= + @ 或 -数字 开头前置空格）。"""
    if value is None:
        return "—"
    s = _CTRL_RE.sub("", str(value)).replace("\r", "\n").strip("\n")
    s = s[:max_chars]
    if not s:
        return "—"
    if s[0] in ("=", "+", "@") or (s[0] == "-" and len(s) > 1 and (s[1].isdigit() or s[1] == "(")):
        return " " + s
    return s


def _chunk_paragraphs(text: str, limit: int = MAX_TEXT_PER_SLIDE) -> list[str]:
    paras = [p.strip() for p in str(text or "").split("\n") if p.strip()] or ["（无正文内容）"]
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for p in paras:
        while len(p) > limit:
            head, p = p[:limit], p[limit:]
            cur.append(head)
            chunks.append("\n".join(cur))
            cur, cur_len = [], 0
        if cur_len + len(p) > limit and cur:
            chunks.append("\n".join(cur))
            cur, cur_len = [], 0
        cur.append(p)
        cur_len += len(p) + 1
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def _block_table(block: dict) -> tuple[list[str], list[list]]:
    btype = block.get("type")
    if btype == "sql":
        cols = list(block.get("columns") or [])
        rows = list(block.get("rows") or [])
    elif btype == "extraction":
        cols = ["要点摘要", "数值", "单位", "页码"]
        rows = [[p.get("text") or str(p.get("quote") or "")[:40], p.get("value"), p.get("unit"), p.get("page")]
                for p in (block.get("points") or [])]
    else:
        t = (block.get("data") or {}).get("table") or {}
        cols = list(t.get("columns") or block.get("columns") or [])
        rows = list(t.get("rows") or block.get("rows") or [])
    return [str(c) for c in cols], [list(r) for r in rows if isinstance(r, (list, tuple))]


def _block_data_lines(block: dict, cols: list[str], rows: list[list]) -> list[str]:
    lines: list[str] = []
    if cols:
        lines.append("字段：" + " | ".join(cols[:MAX_TABLE_COLS]))
    for idx, r in enumerate(rows[:4], start=1):
        lines.append(f"第{idx}行：" + " | ".join(str(v if v is not None else "—") for v in r[:MAX_TABLE_COLS]))
    view = block.get("view") or ""
    if view == "weights_pie" and rows:
        detail = "；".join(
            "=".join(str(v if v is not None else "—") for v in r[:2]) for r in rows[:15])
        lines.append(f"权重饼图完整明细：{detail}")
    elif view == "drift_heatmap" and rows:
        lines.append(f"权重漂移矩阵规模：{len(rows)} 个日期截面 × {max(0, len(cols) - 1)} 只标的（详见热力图）")
        sample = "；".join(
            "=".join(str(v if v is not None else "—") for v in r[:3]) for r in rows[:6])
        lines.append(f"漂移截面抽样：{sample}")
    return lines


def _add_textbox(slide, left, top, width, height, lines: list[str], *,
                 font_size: float = 14.0, bold: bool = False, color=None):
    from pptx.dml.color import RGBColor
    from pptx.util import Pt

    tb = slide.shapes.add_textbox(left, top, width, height)
    tf = tb.text_frame
    tf.word_wrap = True
    clean_lines = lines or ["—"]
    for i, line in enumerate(clean_lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        run = p.add_run()
        run.text = safe_pptx_text(line, 1500)
        run.font.name = _FONT_NAME
        run.font.size = Pt(font_size)
        run.font.bold = bold if (i == 0 or bold) else False
        if color is not None:
            run.font.color.rgb = RGBColor(*color)
    return tb


def _add_native_table(slide, cols: list[str], rows: list[list], left, top, width, height) -> None:
    from pptx.util import Pt

    ncols = min(len(cols), MAX_TABLE_COLS)
    if ncols <= 0:
        return
    nrows = min(len(rows), MAX_TABLE_ROWS_ON_SLIDE) + 1
    shape = slide.shapes.add_table(nrows, ncols, left, top, width, height)
    tbl = shape.table
    for c in range(ncols):
        cell = tbl.cell(0, c)
        cell.text = safe_pptx_text(cols[c], 24)
        for p in cell.text_frame.paragraphs:
            for run in p.runs:
                run.font.name = _FONT_NAME
                run.font.size = Pt(9.5)
    for r_idx in range(1, nrows):
        row = rows[r_idx - 1]
        for c in range(ncols):
            val = row[c] if c < len(row) else "—"
            cell = tbl.cell(r_idx, c)
            cell.text = safe_pptx_text(val, 24)
            for p in cell.text_frame.paragraphs:
                for run in p.runs:
                    run.font.name = _FONT_NAME
                    run.font.size = Pt(8.5)


def _safe_chart_path(report_dir: Path, rel: str) -> Path | None:
    if not rel:
        return None
    candidate = (report_dir / str(rel)).resolve()
    root = report_dir.resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None
    return candidate


def _render_block_slides(prs, block: dict, report_dir: Path, Inches) -> int:
    made = 0
    title_base = safe_pptx_text(block.get("title") or block.get("type") or "内容块", 80)
    btype = block.get("type")

    if btype == "text":
        chunks = _chunk_paragraphs(str(block.get("text") or ""))
        shown = chunks[:MAX_SLIDES_PER_BLOCK]
        for i, chunk in enumerate(shown):
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            suffix = f"（{i + 1}/{len(shown)}）" if len(shown) > 1 else ""
            _add_textbox(slide, Inches(0.5), Inches(0.3), Inches(12.3), Inches(0.7),
                         [title_base + suffix], font_size=22, bold=True)
            _add_textbox(slide, Inches(0.6), Inches(1.2), Inches(12.1), Inches(5.4),
                         chunk.split("\n"), font_size=14)
            made += 1
        return made

    cols, rows = _block_table(block)
    data_lines = _block_data_lines(block, cols, rows)
    for w in (block.get("warnings") or [])[:3]:
        data_lines.append(f"提示：{w}")

    img_path = _safe_chart_path(report_dir, block.get("chart_image") or "")
    has_table = bool(cols)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    _add_textbox(slide, Inches(0.5), Inches(0.3), Inches(12.3), Inches(0.7),
                 [f"{title_base} [{block.get('view') or btype}]"], font_size=21, bold=True)

    if img_path is not None and has_table:
        _add_native_table(slide, cols, rows, Inches(0.4), Inches(1.2), Inches(5.0), Inches(2.2))
        _add_textbox(slide, Inches(0.4), Inches(3.5), Inches(5.1), Inches(2.3),
                     data_lines, font_size=10.5)
        slide.shapes.add_picture(str(img_path), Inches(5.65), Inches(1.2), width=Inches(7.2))
    elif img_path is not None:
        _add_textbox(slide, Inches(0.5), Inches(1.1), Inches(12.3), Inches(1.1),
                     data_lines, font_size=11)
        slide.shapes.add_picture(str(img_path), Inches(2.3), Inches(2.2), width=Inches(8.6))
    else:
        _add_textbox(slide, Inches(0.5), Inches(1.2), Inches(12.3), Inches(5.2),
                     data_lines, font_size=12)
    made += 1

    src = block.get("source") or {}
    if src.get("result_hash") or src.get("chart_spec_hash") or src.get("dataset_sha256"):
        s2 = prs.slides.add_slide(prs.slide_layouts[6])
        _add_textbox(s2, Inches(0.5), Inches(0.3), Inches(12.3), Inches(0.7),
                     [f"{title_base} — 来源与哈希追溯"], font_size=20, bold=True)
        lines = [
            f"块 ID：{block.get('id', '—')} · 类型：{btype}",
            f"数据集：{src.get('dataset_name') or '—'}（版本 {src.get('dataset_version') or '—'}）",
            f"dataset_sha256：{src.get('dataset_sha256') or '—'}",
            f"result_hash：{src.get('result_hash') or '—'}",
            f"chart_spec_hash：{src.get('chart_spec_hash') or '—'}",
            f"sql_hash：{src.get('sql_hash') or '—'}",
            "完整证据数字与引用编号以报告审计页为准。",
        ]
        _add_textbox(s2, Inches(0.6), Inches(1.3), Inches(12.0), Inches(5.2), lines, font_size=14)
        made += 1
    return made


def render_pptx(spec: dict, report_dir: Path, output_path: Path | None = None) -> Path:
    """按 docx 同口径生成 report.pptx（纯文本框防公式注入、图表 PNG、权重/漂移数据与引用页脚齐全）。"""
    try:
        from pptx import Presentation
        from pptx.util import Inches
    except ImportError as exc:
        raise ReportError(
            "当前运行环境未安装 python-pptx，无法导出 PPTX",
            code="pptx_unavailable", hint="请在桌面/服务端环境执行 pip install python-pptx==1.0.2") from exc

    report_dir = Path(report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    # 1. 封面：标题、副标题、哈希与红字免责声明
    cover = prs.slides.add_slide(prs.slide_layouts[6])
    _add_textbox(cover, Inches(0.8), Inches(1.2), Inches(11.7), Inches(1.4),
                 [spec.get("title") or "分析报告"], font_size=32, bold=True, color=(0x1F, 0x3A, 0x5F))
    _add_textbox(cover, Inches(0.8), Inches(2.7), Inches(11.7), Inches(0.8),
                 [spec.get("subtitle") or "Oh-EcoFin-Agent 投研教学报告"], font_size=18)
    _add_textbox(cover, Inches(0.8), Inches(3.7), Inches(11.7), Inches(1.2), [
        f"报告 ID：{spec.get('report_id') or '—'}　生成时间：{spec.get('created_at') or '—'}",
        f"spec_hash：{spec.get('spec_hash') or '—'}",
    ], font_size=12, color=(0x55, 0x62, 0x70))
    _add_textbox(cover, Inches(0.8), Inches(5.2), Inches(11.7), Inches(1.2),
                 [f"教学演示，不构成投资建议。免责声明全文：{spec.get('disclaimer') or '教学演示，不构成投资建议'}"],
                 font_size=13, bold=True, color=(0xC0, 0x39, 0x2B))

    # 2. 各内容块
    for block in (spec.get("blocks") or [])[:60]:
        if isinstance(block, dict):
            _render_block_slides(prs, block, report_dir, Inches)

    # 3. 外部引用页（citations 齐全）与证据来源页
    citations = report_citations(spec)
    cite_lines = []
    for i, c in enumerate(citations[:60], start=1):
        num = c.get("n") if c.get("n") not in (None, "") else i
        cite_lines.append(f"[{num}] (信源 {c.get('grade') or '—'}) {c.get('display_text') or c.get('title') or '—'}")
    if not cite_lines:
        cite_lines = ["本报告未包含外部网页引用；数据均来自本地数据集快照或教学模拟计算（详见证据与来源页）。"]
    c_slide = prs.slides.add_slide(prs.slide_layouts[6])
    _add_textbox(c_slide, Inches(0.5), Inches(0.3), Inches(12.3), Inches(0.7),
                 [f"引用与信源清单（共 {len(citations)} 条）"], font_size=22, bold=True)
    _add_textbox(c_slide, Inches(0.6), Inches(1.2), Inches(12.1), Inches(5.5),
                 cite_lines[:18], font_size=11)

    # 4. 审计门禁与完整免责声明页
    a_slide = prs.slides.add_slide(prs.slide_layouts[6])
    audit = spec.get("audit") or {}
    gate_lines = [f"{g.get('gate')}: {g.get('status')}" for g in (audit.get("gates") or [])]
    _add_textbox(a_slide, Inches(0.5), Inches(0.3), Inches(12.3), Inches(0.7),
                 ["证据与来源、审计门禁与免责声明"], font_size=22, bold=True)
    _add_textbox(a_slide, Inches(0.6), Inches(1.2), Inches(12.1), Inches(2.4), [
        f"报告状态：{spec.get('status') or 'ready'} · 审计状态：{audit.get('status') or '—'}",
        "G1–G5：" + ("；".join(gate_lines) if gate_lines else "未记录"),
        f"证据条数：{audit.get('evidence_count', '—')} · 数字声明通过：{audit.get('claims_passed', '—')}/{audit.get('claims_total', '—')}",
        f"来源块数：{len(spec.get('sources') or [])} · 数据集快照数：{len(spec.get('datasets') or [])}",
    ], font_size=12)
    _add_textbox(a_slide, Inches(0.6), Inches(3.8), Inches(12.1), Inches(2.8), [
        f"免责声明全文：{spec.get('disclaimer') or '教学演示，不构成投资建议'}",
        "组合观点若来自课堂多空辩论，仅作教学演示而非真实投研观点；历史与模拟回测不预示未来收益。",
    ], font_size=12, color=(0x7A, 0x2E, 0x2E))

    # 5. 每页底部引用/免责页脚
    short_disc = safe_pptx_text(spec.get("disclaimer") or "教学演示，不构成投资建议", 60)
    for idx, slide in enumerate(prs.slides, start=1):
        _add_textbox(slide, Inches(0.4), Inches(7.02), Inches(12.5), Inches(0.38),
                     [f"{short_disc} · 引用见引用页 · report_id={spec.get('report_id') or '—'} · 第 {idx} 页"],
                     font_size=8.5, color=(0x6B, 0x74, 0x80))

    out = Path(output_path) if output_path is not None else report_dir / "report.pptx"
    prs.save(str(out))
    return out
