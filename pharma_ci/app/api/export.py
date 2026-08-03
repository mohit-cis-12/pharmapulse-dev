"""Export engine API (P092-S001) — XLSX + PPTX deliverables.

One normalized content model (``app/export/content.py``) feeds pluggable
renderers, and every artifact carries a "data as of" stamp so provenance
travels with the file.

  POST /export/screen.xlsx        — run any screen → spreadsheet (1000-row cap)
  GET  /export/trial-report.pptx  — one indication's trial report → 16:9 deck
"""
from __future__ import annotations

import io
import re
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import indications
from app.api.catalysts import _query as _catalyst_query
from app.api.landscape import _build_assets, build_matrix
from app.database import get_db
from app.dependencies import get_current_user
from app.entitlements import ALL, get_visible_indications, require_indication_visible
from app.export.content import Document, heading, prose, table
from app.export.pptx import render_pptx
from app.export.xlsx import render_xlsx
from app.models.intelligence import LandscapeTrial
from app.screening.compile import ScreenValidationError
from app.screening.model import ROW_FIELDS, FilterGroup, ScreenRequest, SortSpec
from app.screening.run import run_screen

router = APIRouter(prefix="/export", tags=["export"])

_XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_PPTX_MEDIA = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
# Exports get a deeper cut than the interactive grid (whose limit caps at 200):
# the point of a spreadsheet is the whole result set — capped so one click can
# never dump the entire table.
_EXPORT_ROW_LIMIT = 1000
_READOUT_DAYS = 90
_TOP_ASSETS = 15
_PRECISION_LABEL = {
    "day": "Exact date",
    "month": "Month",
    "quarter": "Quarter",
    "half": "Half-year",
    "year": "Year",
}


def _safe_filename_part(raw: str) -> str:
    """A header-safe filename fragment (user input never reaches the header raw)."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip("-") or "export"


def _attachment(data: bytes, media_type: str, filename: str) -> StreamingResponse:
    return StreamingResponse(
        io.BytesIO(data),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Screen → XLSX ─────────────────────────────────────────────────────────────
class ExportScreenRequest(BaseModel):
    """The screen to export — same filter/sort contract as ``POST /screen``."""

    entity_type: str
    filter: FilterGroup | None = None
    sort: list[SortSpec] = Field(default_factory=list)
    # Optional subset/ordering of row fields to include; default = all of them.
    columns: list[str] | None = None


@router.post("/screen.xlsx")
def export_screen_xlsx(
    req: ExportScreenRequest,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> StreamingResponse:
    """Run a screen and stream the result as a provenance-stamped .xlsx.

    Tenant-scoped (mechanism #1): the screen runs through run_screen with the caller's
    entitlement, so a 'trial' export carries only entitled-indication rows. No-op for ALL."""
    # ScreenRequest validates limit ≤ 200 (the grid's page cap); the export cap
    # is deliberately deeper, so it's applied after validation via model_copy.
    screen_req = ScreenRequest(
        entity_type=req.entity_type, filter=req.filter, sort=req.sort
    ).model_copy(update={"limit": _EXPORT_ROW_LIMIT})
    try:
        result = run_screen(db, screen_req, visible)
    except ScreenValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.detail)

    all_columns = [name for name, _ in ROW_FIELDS[req.entity_type]]
    columns = all_columns
    if req.columns:
        unknown = [c for c in req.columns if c not in all_columns]
        if unknown:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown columns for {req.entity_type!r}: {', '.join(unknown)}",
            )
        columns = list(req.columns)
    rows = [[r.get(c) for c in columns] for r in result["rows"]]

    now = datetime.now(timezone.utc)
    doc = Document(
        title=f"PharmaPulse screen — {req.entity_type}",
        as_of=now.isoformat(timespec="seconds"),
        sections=[
            heading(f"{req.entity_type.capitalize()} screen"),
            table(columns, rows),
            prose(
                f"{result['total']} total match(es); {len(rows)} exported "
                f"(export cap {_EXPORT_ROW_LIMIT})."
            ),
        ],
    )
    filename = f"screen-{_safe_filename_part(req.entity_type)}-{now.date().isoformat()}.xlsx"
    return _attachment(render_xlsx(doc), _XLSX_MEDIA, filename)


# ── Trial report → PPTX ───────────────────────────────────────────────────────
@router.get("/trial-report.pptx")
def export_trial_report_pptx(
    indication: str | None = Query(default=None, description="Indication key; defaults to the registry default"),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> StreamingResponse:
    """One indication's competitive trial report as a 16:9 deck.

    Three sections, each reusing the live API's own building blocks (never a
    parallel re-implementation): the Phase × MoA matrix (``/landscape/matrix``),
    the next 90 days of scheduled catalysts (``/catalysts`` list logic) and the
    top assets by CI score (``/landscape/assets`` aggregation).

    Tenant-scoped (mechanism #1): a tenant may only export a deck for an indication it
    is entitled to (require_indication_visible), and the asset/landscape data is built
    through the entitlement (_build_assets visible). No-op for ALL.
    """
    # P1-C8: default to the registry's default indication (not a hardcoded 'MASH'),
    # and validate the supplied key against the registry (clean 404, not an empty deck).
    ind = (indication or "").strip().upper()
    if not ind:
        ind = indications.default_key(db) or ""
        if not ind:
            raise HTTPException(status_code=422, detail="No indication specified and the registry has no default.")
    if not indications.is_valid_feed(db, ind):
        raise HTTPException(status_code=404, detail=f"Unknown indication: {indication}")
    require_indication_visible(visible, ind, f"Unknown indication: {indication}")   # a non-entitled indication 404s (no cross-indication deck)
    assets = [a for a in _build_assets(db, ind, visible=visible) if a["competitive"]]

    # 1. Phase × MoA landscape — the same grid /landscape/matrix serves.
    phases, matrix_rows = build_matrix(assets)
    matrix_table = [
        [r["moa_class"], *[r["cells"][p] for p in phases], r["total"]]
        for r in matrix_rows
    ]

    # 2. Next readouts — upcoming scheduled catalysts inside the window.
    catalysts = _catalyst_query(
        db,
        indication=ind,
        catalyst_type=None,
        upcoming=True,
        days_ahead=_READOUT_DAYS,
        limit=200,
        status="scheduled",
    )
    catalyst_table = [
        [
            c.event_date.isoformat(),
            _PRECISION_LABEL.get(c.date_precision, c.date_precision),
            (c.catalyst_type or "").replace("_", " "),
            c.asset,
            c.company,
            c.title,
        ]
        for c in catalysts
    ]

    # 3. Top assets — _build_assets already ranks by ci_score descending.
    asset_table = [
        [
            a["asset"],
            a["moa_class"],
            a["max_phase"],
            a["status_summary"],
            a["trial_count"],
            a["nearest_readout"],
        ]
        for a in assets[:_TOP_ASSETS]
    ]

    # "Data as of" = the landscape's last CT.gov sync for this scope (falling
    # back to row update time, then to now) — same freshness rule as /assets.
    scope = [LandscapeTrial.indication == ind]
    last_synced = db.execute(
        select(func.max(LandscapeTrial.last_synced_at)).where(*scope)
    ).scalar() or db.execute(
        select(func.max(LandscapeTrial.updated_at)).where(*scope)
    ).scalar()
    as_of = (last_synced or datetime.now(timezone.utc)).isoformat(timespec="seconds")

    doc = Document(
        title=f"{ind} — competitive trial report",
        as_of=as_of,
        sections=[
            heading("Phase × MoA landscape"),
            table(["MoA class", *phases, "Total"], matrix_table),
            heading(f"Next readouts ({_READOUT_DAYS}d)"),
            table(["Date", "Precision", "Type", "Asset", "Company", "Title"], catalyst_table),
            heading("Top assets"),
            table(
                ["Asset", "MoA", "Phase", "Status", "Trials", "Nearest readout"],
                asset_table,
            ),
        ],
    )
    filename = (
        f"trial-report-{_safe_filename_part(ind)}-{date.today().isoformat()}.pptx"
    )
    return _attachment(render_pptx(doc), _PPTX_MEDIA, filename)
