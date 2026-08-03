"""Catalyst calendar API (Tier-2 B2).

Forward-looking dated competitive events — trial readouts (from CT.gov), PDUFA
dates, conference presentations, earnings — aggregated into a single calendar.

  GET  /catalysts            — upcoming catalysts (filterable; hides superseded)
  GET  /catalysts/calendar.ics — same set as a downloadable .ics (Outlook/Google)
  POST /catalysts/refresh    — LLM-extract corpus catalysts (admin)
  POST /catalysts/recompute-impact — re-score catalyst impact (admin, slice 3.3)
  POST /catalysts/sync-adcomm — scrape the FDA AdComm calendar now (admin, 4.2)
  POST /catalysts/authoritative — analyst-curated confirmed FDA date (admin, 4.2)
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_admin, require_section
from app.entitlements import get_visible_indications, visible_indications
from app.models.intelligence import Catalyst
from app.models.user import User
from app.scope_gateway import scope_clause
from app.security import create_calendar_token, read_calendar_token

# The catalyst calendar is an Intelligence surface, but the News feed's upcoming-catalysts
# strip reads the same list, so the gate is ANY-of (a News-only member must not 403 on it).
router = APIRouter(
    prefix="/catalysts",
    tags=["catalysts"],
    dependencies=[Depends(require_section("intelligence", "news"))],
)

# Deliberately UNGATED, and deliberately a separate router.
#
# `/subscribe/{token}/calendar.ics` is authenticated by the signed token in its path, not by
# a session — Google / Outlook / Apple Calendar poll it with NO Authorization header. A
# router-level dependency would pull in get_current_user (auto_error=True), which 401s
# before the handler runs, so the token would never be read and every existing subscription
# would silently stop refreshing. FastAPI router dependencies accumulate and cannot be
# removed per-route, so the only way to exempt this path is to register it separately.
public_router = APIRouter(prefix="/catalysts", tags=["catalysts"])


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, AttributeError, TypeError):
        return False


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
    # Authoritative precedence (slice 4.2 — P076-S006): id of the confirmed
    # fda-source catalyst that overrode this row, null for live rows. Hidden
    # from lists by default — pass include_superseded=true to see them.
    superseded_by: str | None = None


def _query(
    db: Session,
    *,
    visible,
    indication: str | None,
    catalyst_type: str | None,
    upcoming: bool,
    days_ahead: int | None,
    limit: int,
    status: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    include_superseded: bool = False,
) -> list[Catalyst]:
    # `visible` is REQUIRED (keyword-only, no default) so a future caller cannot get an
    # unscoped calendar by forgetting it -- scope_clause itself raises on a None token.
    conds = []
    clause = scope_clause("Catalyst", visible)
    if clause is not None:
        conds.append(clause)
    if not include_superseded:
        # Precedence (4.2): rows overridden by an authoritative FDA date stay
        # stored for provenance but drop out of every default calendar view.
        conds.append(Catalyst.superseded_by.is_(None))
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
    include_superseded: bool = Query(
        default=False,
        description="Also return rows overridden by an authoritative FDA date (4.2)",
    ),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> list[CatalystItem]:
    rows = _query(
        db,
        visible=visible,
        indication=indication,
        catalyst_type=catalyst_type,
        upcoming=upcoming,
        days_ahead=days_ahead,
        limit=limit,
        status=status,
        from_date=from_,
        to_date=to,
        include_superseded=include_superseded,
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
            superseded_by=str(c.superseded_by) if c.superseded_by else None,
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
        # UID must be space-free: fda-source dedup_keys carry normalized names
        # ("fda:adcomm:oncologic drugs advisory committee:"), so sanitize —
        # a no-op for the historic ctgov:/corpus: keys, keeping their UIDs stable.
        uid = re.sub(r"[^A-Za-z0-9:._-]", "-", c.dedup_key or str(c.id))
        lines += [
            "BEGIN:VEVENT",
            _fold(f"UID:{uid}@pharmapulse"),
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
    visible=Depends(get_visible_indications),
) -> Response:
    rows = _query(
        db,
        visible=visible,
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


@public_router.get("/subscribe/{token}/calendar.ics")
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

    The token carries the subscriber's user id, and the calendar is scoped to THAT user's
    feed entitlement. It previously resolved the id and discarded it, so any bearer of any
    subscribe URL got every indication's catalysts -- and the token does not expire.
    """
    subject = read_calendar_token(token)
    if not subject:
        raise HTTPException(status_code=403, detail="Invalid calendar token.")
    subscriber = db.get(User, uuid.UUID(str(subject))) if _is_uuid(subject) else None
    if subscriber is None or not subscriber.is_active:
        # Deactivated account or a token minted before user ids were carried: fail closed
        # rather than serve an unscoped calendar.
        raise HTTPException(status_code=403, detail="Invalid calendar token.")
    rows = _query(
        db,
        visible=visible_indications(db, subscriber),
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


# ── Authoritative regulatory catalysts (slice 4.2 — P076-S006/P035-S001) ─────
@router.post("/sync-adcomm")
def sync_adcomm(
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Scrape the FDA Advisory Committee calendar now (admin).

    Same code path as the weekly beat task: each upcoming meeting becomes a
    confirmed ``fda``-source ``adcomm`` catalyst and the precedence pass
    supersedes lower-rank duplicates. Fetch/parse failures come back as
    ``{"ok": false, "error": ...}`` rather than a 500 — the FDA site being
    down is a degraded sync, not a server error.
    """
    from workers.regulatory_tasks import run_adcomm_sync  # late: avoid celery import at startup

    return run_adcomm_sync(db)


_AUTHORITATIVE_TYPES = {"pdufa", "adcomm", "approval_decision"}


class AuthoritativeCatalystIn(BaseModel):
    """Analyst-curated confirmed regulatory date (no free PDUFA feed exists,
    so disclosed dates are keyed in — the curated path P076-S006 allows)."""

    catalyst_type: str = Field(description="pdufa | adcomm | approval_decision")
    company: str = Field(min_length=1, max_length=512)
    asset: str | None = Field(default=None, max_length=512)
    event_date: date
    title: str = Field(min_length=1, max_length=2000)
    url: str | None = Field(default=None, max_length=1024)
    indication: str | None = Field(default=None, max_length=32)


@router.post("/authoritative")
def create_authoritative(
    payload: AuthoritativeCatalystIn,
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Record a confirmed FDA date (admin) and run the precedence pass.

    Upserts by ``fda:{type}:{company}:{asset}`` identity (re-posting the same
    subject updates the date with slip tracking) and marks same-subject
    ct_gov/corpus_llm catalysts within ±120 days superseded. Dates must be
    real ISO dates, future or at most 30 days past (a just-passed PDUFA is
    still worth recording; older history is not an entry path).
    """
    ctype = (payload.catalyst_type or "").strip().lower()
    if ctype not in _AUTHORITATIVE_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"catalyst_type must be one of {sorted(_AUTHORITATIVE_TYPES)}.",
        )
    if not payload.company.strip():
        raise HTTPException(status_code=422, detail="company must be non-empty.")
    if payload.event_date < date.today() - timedelta(days=30):
        raise HTTPException(
            status_code=422,
            detail="event_date must be in the future or at most 30 days past.",
        )

    from app.catalyst_precedence import apply_authoritative

    cat = apply_authoritative(
        db,
        catalyst_type=ctype,
        company=payload.company,
        asset=payload.asset,
        event_date=payload.event_date,
        title=payload.title,
        url=payload.url,
        indication=payload.indication,
    )
    superseded = db.execute(
        select(func.count()).select_from(Catalyst).where(Catalyst.superseded_by == cat.id)
    ).scalar_one()
    item = CatalystItem(
        id=str(cat.id),
        event_date=cat.event_date,
        date_precision=cat.date_precision,
        catalyst_type=cat.catalyst_type,
        title=cat.title,
        company=cat.company,
        asset=cat.asset,
        indication=cat.indication,
        nct_id=cat.nct_id,
        url=cat.url,
        source=cat.source,
        confidence=cat.confidence,
        window_start=cat.window_start,
        window_end=cat.window_end,
        status=cat.status or "scheduled",
        prev_event_date=cat.prev_event_date,
        impact=cat.impact,
        superseded_by=None,
    )
    return {"ok": True, "catalyst": item, "superseded": superseded}
