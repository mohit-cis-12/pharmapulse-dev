"""Catalyst calendar API (Tier-2 B2).

Forward-looking dated competitive events — trial readouts (from CT.gov), PDUFA
dates, conference presentations, earnings — aggregated into a single calendar.

  GET  /catalysts            — upcoming catalysts (filterable)
  GET  /catalysts/calendar.ics — same set as a downloadable .ics (Outlook/Google)
  POST /catalysts/refresh    — LLM-extract corpus catalysts (admin)
  POST /catalysts/recompute-impact — re-score catalyst impact (admin, slice 3.3)
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_admin
from app.models.intelligence import Catalyst
from app.security import create_calendar_token, read_calendar_token

router = APIRouter(prefix="/catalysts", tags=["catalysts"])


class CatalystItem(BaseModel):
    id: str
    event_date: date
    date_precision: str
    catalyst_type: str
    title: str
    company: str | None
    asset: str | None
    indication: str | None
    nct_id: str | None
    url: str | None
    source: str
    confidence: float | None
    # Readout window + lifecycle (S010/S011 P033) — a month/quarter-precise
    # catalyst renders as a band, and slips carry the previous date.
    window_start: date | None
    window_end: date | None
    status: str  # scheduled | occurred | cancelled | slipped
    prev_event_date: date | None
    # Impact assessment (slice 3.3 — P037 S001): {magnitude, severity_tier,
    # affected_assets, so_what, computed_at}. Null until the impact pass scores it.
    impact: dict | None = None


def _query(
    db: Session,
    *,
    indication: str | None,
    catalyst_type: str | None,
    upcoming: bool,
    days_ahead: int | None,
    limit: int,
    status: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[Catalyst]:
    conds = []
    if upcoming:
        conds.append(Catalyst.event_date >= date.today())
    if days_ahead:
        conds.append(Catalyst.event_date <= date.today() + timedelta(days=days_ahead))
    if indication and indication.upper() != "ALL":
        conds.append(Catalyst.indication == indication.upper())
    if catalyst_type and catalyst_type != "all":
        conds.append(Catalyst.catalyst_type == catalyst_type)
    if status:
        conds.append(Catalyst.status == status)
    if from_date:
        conds.append(Catalyst.event_date >= from_date)
    if to_date:
        conds.append(Catalyst.event_date <= to_date)
    stmt = (
        select(Catalyst)
        .where(*conds)
        .order_by(Catalyst.event_date.asc(), Catalyst.confidence.desc().nullslast())
        .limit(limit)
    )
    return list(db.execute(stmt).scalars())


@router.get("", response_model=list[CatalystItem])
def list_catalysts(
    indication: str | None = Query(default=None),
    catalyst_type: str | None = Query(default=None),
    upcoming: bool = Query(default=True),
    days_ahead: int | None = Query(default=None, ge=1, le=1095),
    limit: int = Query(default=300, ge=1, le=1000),
    status: str | None = Query(default=None, description="scheduled | occurred | cancelled | slipped"),
    from_: date | None = Query(default=None, alias="from", description="event_date >= this date"),
    to: date | None = Query(default=None, description="event_date <= this date"),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> list[CatalystItem]:
    rows = _query(
        db,
        indication=indication,
        catalyst_type=catalyst_type,
        upcoming=upcoming,
        days_ahead=days_ahead,
        limit=limit,
        status=status,
        from_date=from_,
        to_date=to,
    )
    return [
        CatalystItem(
            id=str(c.id),
            event_date=c.event_date,
            date_precision=c.date_precision,
            catalyst_type=c.catalyst_type,
            title=c.title,
            company=c.company,
            asset=c.asset,
            indication=c.indication,
            nct_id=c.nct_id,
            url=c.url,
            source=c.source,
            confidence=c.confidence,
            window_start=c.window_start,
            window_end=c.window_end,
            status=c.status or "scheduled",
            prev_event_date=c.prev_event_date,
            impact=c.impact,
        )
        for c in rows
    ]


# ── ICS export ────────────────────────────────────────────────────────────────
def _ics_escape(text: str) -> str:
    return (
        (text or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _fold(line: str) -> str:
    """RFC5545 75-octet line folding (continuation lines start with a space)."""
    if len(line) <= 73:
        return line
    out = [line[:73]]
    rest = line[73:]
    while rest:
        out.append(" " + rest[:72])
        rest = rest[72:]
    return "\r\n".join(out)


def _build_ics(rows: list[Catalyst]) -> str:
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//CI Scientists//Catalyst Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:CI Scientists — Catalysts",
    ]
    for c in rows:
        d = c.event_date
        dt = d.strftime("%Y%m%d")
        dtend = (d + timedelta(days=1)).strftime("%Y%m%d")
        bits = [c.catalyst_type.replace("_", " ")]
        if c.company:
            bits.append(c.company)
        if c.asset:
            bits.append(c.asset)
        if c.indication:
            bits.append(c.indication)
        if c.date_precision and c.date_precision != "day":
            bits.append(f"(~{c.date_precision})")
        desc = " · ".join(bits)
        if c.url:
            desc += f"\n{c.url}"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{c.dedup_key}@pharmapulse",
            f"DTSTAMP:{now}",
            f"DTSTART;VALUE=DATE:{dt}",
            f"DTEND;VALUE=DATE:{dtend}",
            _fold(f"SUMMARY:{_ics_escape(c.title)}"),
            _fold(f"DESCRIPTION:{_ics_escape(desc)}"),
        ]
        if c.url:
            lines.append(_fold(f"URL:{c.url}"))
        lines += ["TRANSP:TRANSPARENT", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


@router.get("/calendar.ics")
def calendar_ics(
    indication: str | None = Query(default=None),
    catalyst_type: str | None = Query(default=None),
    days_ahead: int | None = Query(default=None, ge=1, le=1095),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> Response:
    rows = _query(
        db,
        indication=indication,
        catalyst_type=catalyst_type,
        upcoming=True,
        days_ahead=days_ahead,
        limit=1000,
    )
    ics = _build_ics(rows)
    return Response(
        content=ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="pharmapulse-catalysts.ics"'},
    )


@router.get("/subscribe-url")
def subscribe_url(request: Request, user=Depends(get_current_user)) -> dict:
    """Return this user's tokenised, auto-refreshing .ics subscribe URL (A11)."""
    token = create_calendar_token(str(user.id))
    base = str(request.base_url).rstrip("/")
    return {"url": f"{base}/catalysts/subscribe/{token}/calendar.ics", "token": token}


@router.get("/subscribe/{token}/calendar.ics")
def subscribe_ics(
    token: str,
    indication: str | None = Query(default=None),
    catalyst_type: str | None = Query(default=None),
    days_ahead: int | None = Query(default=None, ge=1, le=1095),
    db: Session = Depends(get_db),
) -> Response:
    """Auth-header-free .ics feed a calendar app can subscribe to (A11).

    Access is gated by the signed token in the path (not a session), so Google /
    Outlook / Apple Calendar can poll it directly and stay up to date.
    """
    if not read_calendar_token(token):
        raise HTTPException(status_code=403, detail="Invalid calendar token.")
    rows = _query(
        db,
        indication=indication,
        catalyst_type=catalyst_type,
        upcoming=True,
        days_ahead=days_ahead,
        limit=1000,
    )
    return Response(
        content=_build_ics(rows),
        media_type="text/calendar; charset=utf-8",
        headers={"Cache-Control": "no-cache"},
    )


@router.post("/refresh")
def refresh_catalysts(
    days: int = Query(default=30, ge=1, le=120),
    limit: int = Query(default=40, ge=1, le=200),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """LLM-extract dated catalysts from recent corpus articles (admin)."""
    from app.catalyst_extract import extract_corpus_catalysts

    result = extract_corpus_catalysts(db, days=days, limit=limit)
    return {"ok": True, **result}


@router.post("/recompute-impact")
def recompute_impact(
    days_ahead: int = Query(default=365, ge=1, le=1095),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Re-score impact for upcoming scheduled catalysts (admin, slice 3.3).

    The landscape sync tail runs this automatically; the endpoint exists for
    on-demand refreshes after graph/landscape changes.
    """
    from app.catalyst_impact import recompute_all

    return {"ok": True, "recomputed": recompute_all(db, days_ahead=days_ahead)}
