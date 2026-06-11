"""XLSX renderer for the export content model (P092-S001).

``render_xlsx(document) -> bytes``: one worksheet per ``table`` section (named
from the preceding ``heading``), bold header row, frozen header pane, width-
fitted columns, plus a final **About** sheet carrying the document title, the
"data as of" stamp, per-sheet row counts and any prose notes — the provenance
that travels with the file.
"""
from __future__ import annotations

import io
import re
from datetime import date, datetime
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.export.content import Document, Section

# Excel hard limits: 31-char sheet names, and these characters are forbidden.
_SHEET_BAD = re.compile(r"[\[\]:*?/\\]")
_MIN_WIDTH, _MAX_WIDTH = 10, 60
_BOLD = Font(bold=True)


def _sheet_name(raw: str, used: set[str]) -> str:
    """A legal, unique worksheet name from a heading (sanitized, ≤31 chars)."""
    name = (_SHEET_BAD.sub(" ", raw).strip() or "Sheet")[:31]
    base, n = name, 2
    while name.lower() in used:  # Excel sheet names are case-insensitive
        suffix = f" ({n})"
        name = base[: 31 - len(suffix)] + suffix
        n += 1
    used.add(name.lower())
    return name


def _cell_value(v: Any) -> Any:
    """An openpyxl-writable cell: native scalars pass through, the rest str."""
    if v is None or isinstance(v, (bool, int, float, str, datetime, date)):
        return v
    return str(v)


def _write_table(ws: Worksheet, section: Section) -> int:
    """Write one table section into ``ws``; returns the data-row count."""
    columns = section.columns or []
    rows = section.rows or []
    for j, col in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=j, value=str(col))
        cell.font = _BOLD
    if rows:
        for i, row in enumerate(rows, start=2):
            for j, v in enumerate(row, start=1):
                ws.cell(row=i, column=j, value=_cell_value(v))
    else:
        # Never an empty grid — an explicit note beats a blank-looking sheet.
        ws.cell(row=2, column=1, value="(no rows)")
    ws.freeze_panes = "A2"
    # Width-fit each column to its longest value, clamped so one prose-y cell
    # can't blow the layout out.
    for j, col in enumerate(columns, start=1):
        longest = max(
            [len(str(col))]
            + [len(str(r[j - 1])) for r in rows if j <= len(r) and r[j - 1] is not None]
        )
        ws.column_dimensions[get_column_letter(j)].width = max(
            _MIN_WIDTH, min(_MAX_WIDTH, longest + 2)
        )
    return len(rows)


def render_xlsx(document: Document) -> bytes:
    """Render a content-model Document to .xlsx bytes."""
    wb = Workbook()
    wb.remove(wb.active)  # name every sheet ourselves
    used: set[str] = set()
    counts: list[tuple[str, int]] = []
    pending_heading: str | None = None
    table_idx = 0
    for section in document.sections:
        if section.kind == "heading":
            pending_heading = section.text
        elif section.kind == "table":
            table_idx += 1
            name = _sheet_name(pending_heading or f"Table {table_idx}", used)
            counts.append((name, _write_table(wb.create_sheet(title=name), section)))
            pending_heading = None
        # prose sections carry no tabular shape — they land on the About sheet.

    about = wb.create_sheet(title=_sheet_name("About", used))
    about["A1"] = document.title
    about["A1"].font = Font(bold=True, size=14)
    about["A2"] = "Data as of"
    about["A2"].font = _BOLD
    about["B2"] = document.as_of
    row = 4
    about.cell(row=row, column=1, value="Sheet").font = _BOLD
    about.cell(row=row, column=2, value="Rows").font = _BOLD
    for name, n in counts:
        row += 1
        about.cell(row=row, column=1, value=name)
        about.cell(row=row, column=2, value=n)
    notes = [s.text for s in document.sections if s.kind == "prose" and s.text]
    if notes:
        row += 2
        about.cell(row=row, column=1, value="Notes").font = _BOLD
        for note in notes:
            row += 1
            about.cell(row=row, column=1, value=note)
    about.column_dimensions["A"].width = 40
    about.column_dimensions["B"].width = 28

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
