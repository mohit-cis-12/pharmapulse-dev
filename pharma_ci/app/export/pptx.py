"""PPTX renderer for the export content model (P092-S001).

``render_pptx(document) -> bytes``: a 16:9 deck. A title slide carries the
document title + the "data as of" stamp; then one slide per content section —
a ``heading`` titles the table/prose slide that follows it, a ``table`` becomes
a native pptx table (capped at 12 data rows per slide, overflow continuing on
"… (cont.)" slides with the header row repeated), ``prose`` becomes a bullet
text box. Built on blank layouts with explicit geometry so the default 4:3
template placeholders never fight the 16:9 canvas.
"""
from __future__ import annotations

from io import BytesIO
from typing import Any

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

from app.export.content import Document, Section

_SLIDE_W = Inches(13.333)  # 16:9
_SLIDE_H = Inches(7.5)
_MARGIN = Inches(0.5)
_ROWS_PER_SLIDE = 12  # data rows per table slide (header row excluded)
_GRAY = RGBColor(0x66, 0x66, 0x66)
_BLANK_LAYOUT = 6  # the stock template's blank layout


def _blank_slide(prs: Presentation):
    return prs.slides.add_slide(prs.slide_layouts[_BLANK_LAYOUT])


def _add_text(slide, text: str, *, left, top, width, height,
              size: int, bold: bool = False, gray: bool = False):
    box = slide.shapes.add_textbox(left, top, width, height)
    tf = box.text_frame
    tf.word_wrap = True
    tf.text = text
    para = tf.paragraphs[0]
    para.font.size = Pt(size)
    para.font.bold = bold
    if gray:
        para.font.color.rgb = _GRAY
    return box


def _content_slide(prs: Presentation, header: str):
    """A blank slide with the section header drawn across the top."""
    slide = _blank_slide(prs)
    if header:
        _add_text(slide, header, left=_MARGIN, top=Inches(0.35),
                  width=prs.slide_width - 2 * _MARGIN, height=Inches(0.8),
                  size=26, bold=True)
    return slide


def _title_slide(prs: Presentation, document: Document) -> None:
    slide = _blank_slide(prs)
    _add_text(slide, document.title, left=Inches(0.8), top=Inches(2.7),
              width=prs.slide_width - Inches(1.6), height=Inches(1.5),
              size=40, bold=True)
    _add_text(slide, f"Data as of {document.as_of}", left=Inches(0.8),
              top=Inches(4.3), width=prs.slide_width - Inches(1.6),
              height=Inches(0.6), size=16, gray=True)


def _divider_slide(prs: Presentation, text: str) -> None:
    """A heading with no content of its own still gets a section-divider slide."""
    slide = _blank_slide(prs)
    _add_text(slide, text, left=Inches(0.8), top=Inches(3.1),
              width=prs.slide_width - Inches(1.6), height=Inches(1.2),
              size=32, bold=True)


def _set_cell(table, row: int, col: int, value: Any, *, size: int, bold: bool = False) -> None:
    cell = table.cell(row, col)
    cell.text = "—" if value is None else str(value)
    for para in cell.text_frame.paragraphs:
        para.font.size = Pt(size)
        para.font.bold = bold


def _table_slides(prs: Presentation, header: str, section: Section) -> None:
    """One or more slides for a table section, 12 data rows per slide."""
    columns = [str(c) for c in (section.columns or [])] or ["—"]
    rows = section.rows or []
    chunks = [rows[i:i + _ROWS_PER_SLIDE] for i in range(0, len(rows), _ROWS_PER_SLIDE)] or [[]]
    for i, chunk in enumerate(chunks):
        title = header if i == 0 else f"{header} … (cont.)".strip()
        slide = _content_slide(prs, title)
        n_data = max(1, len(chunk))  # keep one body row for the empty note
        shape = slide.shapes.add_table(
            n_data + 1, len(columns),
            _MARGIN, Inches(1.3),
            prs.slide_width - 2 * _MARGIN,
            Inches(0.34) * (n_data + 1),
        )
        tbl = shape.table
        for j, col in enumerate(columns):
            _set_cell(tbl, 0, j, col, size=12, bold=True)
        if not chunk:
            # Never crash (or ship a header-only ghost) on an empty table.
            _set_cell(tbl, 1, 0, "(no rows)", size=11)
            for j in range(1, len(columns)):
                _set_cell(tbl, 1, j, "", size=11)
        for r, row in enumerate(chunk, start=1):
            for j in range(len(columns)):
                _set_cell(tbl, r, j, row[j] if j < len(row) else None, size=11)


def _prose_slide(prs: Presentation, header: str, text: str) -> None:
    slide = _content_slide(prs, header)
    box = slide.shapes.add_textbox(
        Inches(0.7), Inches(1.4), prs.slide_width - Inches(1.4), Inches(5.4)
    )
    tf = box.text_frame
    tf.word_wrap = True
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()] or ["—"]
    for i, line in enumerate(lines):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.text = f"• {line}"
        para.font.size = Pt(16)


def render_pptx(document: Document) -> bytes:
    """Render a content-model Document to .pptx bytes (16:9)."""
    prs = Presentation()
    prs.slide_width = _SLIDE_W
    prs.slide_height = _SLIDE_H
    _title_slide(prs, document)
    pending: str | None = None
    for section in document.sections:
        if section.kind == "heading":
            if pending:  # back-to-back headings: don't silently drop the first
                _divider_slide(prs, pending)
            pending = section.text or ""
        elif section.kind == "table":
            _table_slides(prs, pending or "", section)
            pending = None
        elif section.kind == "prose":
            _prose_slide(prs, pending or "", section.text or "")
            pending = None
    if pending:  # a trailing heading still shows up
        _divider_slide(prs, pending)
    buf = BytesIO()
    prs.save(buf)
    return buf.getvalue()
