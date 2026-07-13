# Phase-2 Congress Read-Side — Implementation-Ready Code

All anchors verified against real source: `trial_change_feed.py` (full), `schemas/feed.py:24-87`, `api/feed.py:22,243-337`, `api/articles.py:96-131`, `api/trial_changes.py` (full), `main.py:12-71,113-170`. Every idiom below is mirrored 1:1.

---

## 1. `pharma_ci/app/schemas/feed.py` — sidecar schemas + FeedNewsItem field

Insert the two classes immediately **after** `TrialChangeSidecar` (after line 46), and the new field in `FeedNewsItem` after `trial_change` (line 87).

### 1a. New classes (insert after line 46, before `class FeedNewsItem`)

```python
class CongressAbstractField(BaseModel):
    """One graded field-level congress-abstract change (endpoint / safety / N /
    session promotion / conclusion / …) carried inline on a feed item so the row
    can show the EXACT delta or disclosed value."""

    field: str
    old_value: str | None = None
    new_value: str | None = None
    magnitude: str | None = None
    direction: str | None = None
    materiality: int = 0
    so_what: str | None = None


class CongressAbstractSidecar(BaseModel):
    """The congress version-to-version readout attached to a congress feed item:
    the meeting/session provenance plus every field that changed (or was
    disclosed) in that version bump. Only embargo-cleared fields are present —
    the read side filters ``embargo_at <= now()`` before this is built."""

    meeting_code: str
    abstract_number: str
    nct_id: str | None = None
    session_type: str | None = None
    presenter: str | None = None
    embargo_at: str | None = None
    version_from: int | None = None
    version_to: int | None = None
    version_from_date: str | None = None
    version_to_date: str | None = None
    changes: list[CongressAbstractField] = []
```

### 1b. FeedNewsItem field (insert after line 87, `trial_change: TrialChangeSidecar | None = None`)

```python
    # For congress items born from a structured abstract capture: the exact
    # field-level readout (primary/secondary endpoints, safety, N, session
    # promotion, conclusion, …) with meeting/session provenance, so the feed row
    # can render "Presented at ESMO 2026 · LBA4 · Oral — Primary endpoint
    # +6.2mo (mPFS 9.1 → 15.3 mo)". Embargo-gated: numeric fields are absent
    # until the per-abstract lift passes. Null for news / trial / filing items.
    congress_change: CongressAbstractSidecar | None = None
```

---

## 2. `pharma_ci/app/congress_feed.py` — NEW FILE (read-side bridge)

Direct clone of `trial_change_feed.py`. Identity is `(meeting_code, abstract_number)` instead of `nct_id`; adds the **embargo gate** (the two `embargo_at` predicates) and `extract_meeting_ref` (replacing the single-token `extract_nct`).

```python
"""Surface graded congress-abstract readouts ONTO the congress feed items the
feed already captures — inline, no separate feed items, no separate page.

The news feed already captures congress coverage as ordinary articles (society
press releases, sponsor PR, the journal-supplement connector). This module is the
read-side bridge that attaches the EXACT structured readout — primary/secondary
endpoints with numbers, safety, patient N, session promotion (title → oral/LBA),
author conclusion — to those SAME articles, matched by the abstract's
``meeting_code`` + ``abstract_number`` (and ``nct_id`` when present, to unify with
the CT.gov trajectory). The feed row and the article page then render the readout
in place.

The readout DATA is produced by the existing detector
(``app/congress_history.record_changes_for_abstract`` → ``app/congress_diff``) and
stored in ``congress_abstracts``; here we only READ the most-recent material,
EMBARGO-CLEARED version bump for an abstract and shape it as a
:class:`~app.schemas.feed.CongressAbstractSidecar`. ``compute_changes_for_abstract``
is the thin, never-raising wrapper the daily detector / backfill use to extract a
captured abstract's structured payload on demand.

The embargo gate lives HERE (read-side only): a row is surfaced only when
``embargo_at IS NOT NULL AND embargo_at <= now()``. The detector writes rows the
moment they are extracted; numbers can never leak through a write race, and an
early lift is a one-row ``embargo_at`` config change with zero re-ingest.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.models.congress import CongressAbstract
from app.schemas.feed import CongressAbstractField, CongressAbstractSidecar

logger = logging.getLogger(__name__)

# Only readouts at/above this score surface in the feed (a positive Phase-3
# primary endpoint grades 84+, a new safety signal 88, a session promotion 78 …
# a presenter swap ~35 is not shown).
DEFAULT_MIN_MATERIALITY = 50

# meeting_code: a society acronym (3-6 letters) glued to a 4-digit year, e.g.
# ASCO2026, SABCS2026, ESMO2026, EASL2026, AASLD2026.
_MEETING_RE = re.compile(r"\b([A-Z]{3,6})[\-\s]?(20\d{2})\b", re.IGNORECASE)
# abstract_number: LBA4, GS1-05, Abstract 1003, #1003, P-1234, OT2-01.
_ABSTRACT_RE = re.compile(
    r"\b(?:abstract[\s#:]*)?((?:LBA|GS|OT|PD|PS|P|CT|SB)?\d{1,4}(?:[\-\.]\d{1,3})?)\b",
    re.IGNORECASE,
)
_NCT_RE = re.compile(r"(NCT\d{8})", re.IGNORECASE)


def extract_meeting_ref(*texts: str | None) -> tuple[str, str] | None:
    """First ``(meeting_code, abstract_number)`` pair found in any of the given
    strings (URL/title), normalized to ``UPPER`` — the identity that matches a
    captured congress article to its ``congress_abstracts`` rows. Mirrors
    ``trial_change_feed.extract_nct`` but returns the 2-tuple congress identity.

    A meeting_code alone is insufficient to attach a structured readout (a feed
    item must resolve to ONE abstract), so both halves are required."""
    meeting = abstract = None
    for t in texts:
        if not t:
            continue
        if meeting is None:
            mm = _MEETING_RE.search(t)
            if mm:
                meeting = f"{mm.group(1).upper()}{mm.group(2)}"
        if abstract is None:
            am = _ABSTRACT_RE.search(t)
            if am:
                abstract = am.group(1).upper()
        if meeting and abstract:
            return meeting, abstract
    return None


def extract_nct(*texts: str | None) -> str | None:
    """First NCT id found in any of the given strings, upper-cased — reused as the
    secondary join key so a congress readout unifies with the CT.gov trajectory."""
    for t in texts:
        if not t:
            continue
        m = _NCT_RE.search(t)
        if m:
            return m.group(1).upper()
    return None


def _sidecar_from_rows(rows: list[CongressAbstract]) -> CongressAbstractSidecar:
    """Shape one version bump's readout rows (most-material first) into a sidecar.
    Clone of ``trial_change_feed._sidecar_from_rows`` with the congress identity /
    session provenance carried on the header."""
    rows = sorted(rows, key=lambda r: (r.materiality or 0), reverse=True)
    top = rows[0]
    vfroms = [r.version_from for r in rows if r.version_from is not None]
    # session_type / presenter / nct_id are abstract-level facts; take them from
    # whichever row carries them (the top material row first).
    session_type = next((r.session_type for r in rows if r.session_type), None)
    presenter = next((r.presenter for r in rows if r.presenter), None)
    nct_id = next((r.nct_id for r in rows if r.nct_id), None)
    return CongressAbstractSidecar(
        meeting_code=top.meeting_code,
        abstract_number=top.abstract_number,
        nct_id=nct_id,
        session_type=session_type,
        presenter=presenter,
        embargo_at=top.embargo_at.isoformat() if top.embargo_at else None,
        version_from=min(vfroms) if vfroms else top.version_from,
        version_to=top.version_to,
        version_from_date=top.version_from_date.isoformat() if top.version_from_date else None,
        version_to_date=top.version_to_date.isoformat() if top.version_to_date else None,
        changes=[
            CongressAbstractField(
                field=r.field,
                old_value=r.old_value,
                new_value=r.new_value,
                magnitude=r.magnitude,
                direction=r.direction,
                materiality=r.materiality or 0,
                so_what=r.so_what,
            )
            for r in rows
        ],
    )


def sidecars_for_refs(
    db: Session, refs, *, min_materiality: int = DEFAULT_MIN_MATERIALITY
) -> dict:
    """``{(meeting_code, abstract_number): CongressAbstractSidecar}`` for the
    MOST-RECENT material, EMBARGO-CLEARED version bump of each abstract (the
    readout the latest feed capture reflects). Abstracts with no material,
    embargo-cleared change are absent. One query for the whole page.

    Clone of ``trial_change_feed.sidecars_for_ncts`` + the two-predicate embargo
    gate. ``embargo_at IS NULL`` is fail-closed (suppressed): a missing seeded
    lift costs only latency, never a leaked number."""
    keys = sorted({(m, a) for (m, a) in (refs or []) if m and a})
    if not keys:
        return {}
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(CongressAbstract).where(
            tuple_(
                CongressAbstract.meeting_code, CongressAbstract.abstract_number
            ).in_(keys),
            CongressAbstract.materiality >= min_materiality,
            CongressAbstract.version_to.isnot(None),
            # ---- THE EMBARGO GATE (the one genuinely new read-side rule) ----
            CongressAbstract.embargo_at.isnot(None),   # NULL = not cleared → suppress
            CongressAbstract.embargo_at <= now,        # release time has passed
        )
    ).scalars().all()
    by_ref: dict = {}
    for r in rows:
        by_ref.setdefault((r.meeting_code, r.abstract_number), {}) \
              .setdefault(r.version_to, []).append(r)
    out: dict = {}
    for ref, bumps in by_ref.items():
        latest_v = max(bumps.keys())  # version_to is the disclosure-tier number
        out[ref] = _sidecar_from_rows(bumps[latest_v])
    return out


def sidecar_for_ref(
    db: Session, meeting_code: str, abstract_number: str,
    *, min_materiality: int = DEFAULT_MIN_MATERIALITY,
) -> CongressAbstractSidecar | None:
    """The most-recent material, embargo-cleared readout sidecar for one abstract,
    or None. Clone of ``trial_change_feed.sidecar_for_nct``."""
    return sidecars_for_refs(
        db, [(meeting_code, abstract_number)], min_materiality=min_materiality
    ).get((meeting_code, abstract_number))


def compute_changes_for_abstract(
    db: Session, meeting_code: str, abstract_number: str,
    *, indication=None, asset=None, company=None, title=None,
) -> int:
    """Best-effort: extract the structured payload for ONE captured congress
    abstract and persist its graded readout, so the feed item can show the exact
    card. Wraps :func:`app.congress_history.record_changes_for_abstract`; never
    raises. Clone of ``trial_change_feed.compute_changes_for_trial``."""
    try:
        from app.congress_history import record_changes_for_abstract

        return record_changes_for_abstract(
            db, meeting_code.upper(), abstract_number.upper(),
            indication=indication, asset=asset, company=company, title=title,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "compute_changes_for_abstract %s/%s failed: %s",
            meeting_code, abstract_number, exc,
        )
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return 0
```

---

## 3. `pharma_ci/app/api/feed.py` — wiring into `_feed_rows`

### 3a. Import (add beside line 22, `from app import trial_change_feed`)

```python
from app import congress_feed
```

### 3b. New batch function — insert **after** `_trial_change_sidecars_for_page` (after line 263, before `def _feed_rows`)

Mirrors `_trial_change_sidecars_for_page` (lines 243-263) exactly. Note: the v2 appendix (§G) established that Phase-1 sets `content_type='congress'`; the structured items the feed captures carry that type, so the filter is `a.content_type == "congress"`.

```python
def _congress_sidecars_for_page(db: Session, articles: list) -> dict:
    """``{article_id: CongressAbstractSidecar}`` for the congress articles on a
    feed page, matched by the abstract's ``(meeting_code, abstract_number)``
    parsed from the article URL/title.

    The feed already captures congress coverage as articles; this attaches the
    exact structured readout (the most-recent material, embargo-cleared version
    bump) to the SAME item — no separate feed rows. Embargo-gated inside
    ``sidecars_for_refs``. One query for the whole page."""
    ref_by_article: dict = {}
    for a in articles:
        if a.content_type == "congress":
            ref = congress_feed.extract_meeting_ref(a.title, a.canonical_url, a.url)
            if ref:
                ref_by_article[a.id] = ref
    if not ref_by_article:
        return {}
    sidecars = congress_feed.sidecars_for_refs(db, list(ref_by_article.values()))
    return {
        aid: sidecars[ref]
        for aid, ref in ref_by_article.items()
        if ref in sidecars
    }
```

### 3c. Attach in `_feed_rows` — after line 331 (`tc_map = …`) and inside the loop after line 335

Replace the existing block at lines 329-337:

```python
    # Attach the CT.gov version-to-version diff to the trial-update items the feed
    # already captured (matched by NCT) — inline, no separate rows.
    tc_map = _trial_change_sidecars_for_page(db, page_articles)
    # Attach the structured congress readout to the congress items the feed already
    # captured (matched by meeting_code+abstract_number, embargo-gated) — inline.
    ca_map = _congress_sidecars_for_page(db, page_articles)
    items = []
    for a, an, src, al in rows:
        item = _row_to_item(a, an, src, bool(al), dup_map.get(a.id, []))
        item.trial_change = tc_map.get(a.id)
        item.congress_change = ca_map.get(a.id)
        items.append(item)
    return total, items
```

---

## 4. `pharma_ci/app/api/articles.py` — article-detail attach

Insert immediately **after** the trial-change block (after line 131, before the dedup-cluster block at line 133). Mirrors lines 125-131 exactly.

```python
    # For a congress article, attach the exact structured readout (matched by the
    # abstract's meeting_code+abstract_number, embargo-gated) so the article page
    # shows the disclosed endpoints / safety / session promotion in place.
    if article.content_type == "congress":
        from app import congress_feed
        ref = congress_feed.extract_meeting_ref(
            article.title, article.canonical_url, article.url
        )
        if ref:
            detail.congress_change = congress_feed.sidecar_for_ref(db, *ref)
```

> **Note for the implementer:** `ArticleDetail` (in `app/schemas/article.py`) must carry the `congress_change: CongressAbstractSidecar | None = None` field beside its existing `trial_change` field — same one-line addition as the FeedNewsItem change in §1b. (`detail.trial_change` is already set on line 131, so the field exists there to mirror.)

---

## 5. `pharma_ci/app/api/congress.py` — NEW FILE (dedicated read router)

Clone of `api/trial_changes.py`. `ChangeOut`/`_out` mirror that file; the three required endpoints are `GET /congress`, `GET /congress/{meeting_code}/abstracts`, `GET /feed/{indication}/congress-abstracts`. The detect endpoint mirrors `POST /trials/{nct}/detect-changes`.

```python
"""Congress Intelligence API (Phase 2).

  * GET  /congress                                   — the congress calendar/registry
  * GET  /congress/{meeting_code}/abstracts          — graded abstracts for a meeting
  * GET  /feed/{indication}/congress-abstracts       — material congress readouts for a feed
  * POST /abstracts/{meeting_code}/{abstract_number}/detect
                                                     — on-demand: extract this abstract now

All read endpoints are EMBARGO-GATED identically to the feed sidecar
(``embargo_at IS NOT NULL AND embargo_at <= now()``) — the dedicated page can
never surface a number the inline feed item would hide.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.congress import Congress, CongressAbstract
from app.models.user import User

router = APIRouter(tags=["congress"])


# ---------------------------------------------------------------- output shapes
class CongressOut(BaseModel):
    id: str
    meeting_code: str
    name: str
    host: str | None = None
    location: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    program_live_date: str | None = None
    status: str
    indication_feeds: list[str] | None = None


class AbstractOut(BaseModel):
    id: str
    meeting_code: str
    abstract_number: str
    indication: str | None = None
    asset: str | None = None
    company: str | None = None
    nct_id: str | None = None
    title: str | None = None
    session_type: str | None = None
    track: str | None = None
    presenter: str | None = None
    affiliation: str | None = None
    field: str
    old_value: str | None = None
    new_value: str | None = None
    magnitude: str | None = None
    direction: str | None = None
    materiality: int
    so_what: str | None = None
    version_from: int | None = None
    version_to: int | None = None
    version_from_date: str | None = None
    version_to_date: str | None = None


def _congress_out(c: Congress) -> CongressOut:
    return CongressOut(
        id=str(c.id), meeting_code=c.meeting_code, name=c.name, host=c.host,
        location=c.location,
        start_date=c.start_date.isoformat() if c.start_date else None,
        end_date=c.end_date.isoformat() if c.end_date else None,
        program_live_date=c.program_live_date.isoformat() if c.program_live_date else None,
        status=c.status, indication_feeds=c.indication_feeds,
    )


def _out(a: CongressAbstract) -> AbstractOut:
    return AbstractOut(
        id=str(a.id), meeting_code=a.meeting_code, abstract_number=a.abstract_number,
        indication=a.indication, asset=a.asset, company=a.company, nct_id=a.nct_id,
        title=a.title, session_type=a.session_type, track=a.track,
        presenter=a.presenter, affiliation=a.affiliation, field=a.field,
        old_value=a.old_value, new_value=a.new_value, magnitude=a.magnitude,
        direction=a.direction, materiality=a.materiality, so_what=a.so_what,
        version_from=a.version_from, version_to=a.version_to,
        version_from_date=a.version_from_date.isoformat() if a.version_from_date else None,
        version_to_date=a.version_to_date.isoformat() if a.version_to_date else None,
    )


def _embargo_cleared():
    """The two read-side predicates that gate every endpoint here — identical to
    ``congress_feed.sidecars_for_refs``. Fail-closed on NULL."""
    now = datetime.now(timezone.utc)
    return (
        CongressAbstract.embargo_at.isnot(None),
        CongressAbstract.embargo_at <= now,
    )


# --------------------------------------------------------------------- calendar
@router.get("/congress", response_model=list[CongressOut])
def list_congresses(
    db: Session = Depends(get_db),
    status: str | None = Query(default=None),
    indication: str | None = Query(default=None),
) -> list[CongressOut]:
    """The congress calendar/registry spine (the temporal control plane), newest
    first. Optional ``status`` (scheduled|live|completed) and ``indication``
    (matches the ``indication_feeds`` array) filters."""
    conds = []
    if status:
        conds.append(Congress.status == status)
    if indication:
        conds.append(Congress.indication_feeds.any(indication.upper()))
    rows = db.execute(
        select(Congress).where(*conds)
        .order_by(Congress.start_date.desc().nullslast())
    ).scalars().all()
    return [_congress_out(c) for c in rows]


# ----------------------------------------------------- abstracts for one meeting
@router.get("/congress/{meeting_code}/abstracts", response_model=list[AbstractOut])
def congress_abstracts(
    meeting_code: str,
    db: Session = Depends(get_db),
    min_materiality: int = Query(default=0, ge=0, le=100),
    session_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[AbstractOut]:
    """Embargo-cleared graded readouts for one meeting (most-material first), the
    dedicated Congress page's per-meeting view."""
    conds = [
        CongressAbstract.meeting_code == meeting_code.upper(),
        CongressAbstract.materiality >= min_materiality,
        *_embargo_cleared(),
    ]
    if session_type:
        conds.append(CongressAbstract.session_type == session_type)
    rows = db.execute(
        select(CongressAbstract).where(*conds)
        .order_by(CongressAbstract.materiality.desc(),
                  CongressAbstract.version_to_date.desc().nullslast())
        .limit(limit)
    ).scalars().all()
    return [_out(a) for a in rows]


# -------------------------------------------------------- abstracts for one feed
@router.get("/feed/{indication}/congress-abstracts", response_model=list[AbstractOut])
def feed_congress_abstracts(
    indication: str,
    db: Session = Depends(get_db),
    min_materiality: int = Query(default=0, ge=0, le=100),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[AbstractOut]:
    """Material, embargo-cleared congress readouts for one indication feed — the
    dedicated Congress page's per-feed view. Clone of ``feed_trial_changes``."""
    rows = db.execute(
        select(CongressAbstract)
        .where(
            CongressAbstract.indication == indication.upper(),
            CongressAbstract.materiality >= min_materiality,
            *_embargo_cleared(),
        )
        .order_by(CongressAbstract.version_to_date.desc().nullslast(),
                  CongressAbstract.materiality.desc())
        .limit(limit)
    ).scalars().all()
    return [_out(a) for a in rows]


# ------------------------------------------------------------ on-demand detect
@router.post("/abstracts/{meeting_code}/{abstract_number}/detect")
def detect_abstract_now(
    meeting_code: str,
    abstract_number: str,
    db: Session = Depends(get_db),
    indication: str | None = Query(default=None),
    asset: str | None = Query(default=None),
    company: str | None = Query(default=None),
    _user: User = Depends(get_current_user),
) -> dict:
    """On-demand: extract this abstract's structured payload and persist any graded
    readouts. Clone of ``detect_changes_now``. Writes are embargo-agnostic; the
    read side gates surfacing."""
    from app.congress_history import record_changes_for_abstract
    try:
        n = record_changes_for_abstract(
            db, meeting_code.upper(), abstract_number.upper(),
            indication=indication, asset=asset, company=company,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=502, detail=f"congress abstract extraction failed: {exc}"
        )
    return {
        "meeting_code": meeting_code.upper(),
        "abstract_number": abstract_number.upper(),
        "new_changes": n,
    }
```

---

## 6. `pharma_ci/app/main.py` — router registration

### 6a. Import — add `congress` to the `from app.api import (...)` block, alphabetically beside `config_templates`/`comments` (line 25-27):

```python
    comments,
    config_templates,
    congress,
    dashboard,
```

### 6b. Registration — add **immediately after** line 124 (`app.include_router(trial_changes.router)`), to sit beside the trial-change router exactly as the plan specifies:

```python
app.include_router(trial_changes.router)
app.include_router(congress.router)
```

---

## Wiring summary (real anchors)

| Layer | File | Anchor |
|---|---|---|
| Sidecar schemas | `pharma_ci/app/schemas/feed.py` | after `TrialChangeSidecar` (l.46); `FeedNewsItem.congress_change` after l.87 |
| Read bridge + embargo gate | `pharma_ci/app/congress_feed.py` | NEW — clone of `trial_change_feed.py` |
| Page batch attach | `pharma_ci/app/api/feed.py` | import beside l.22; `_congress_sidecars_for_page` after l.263; `ca_map`/`item.congress_change` at l.331/335 |
| Article-detail attach | `pharma_ci/app/api/articles.py` | after l.131 (mirrors the l.125-131 trial block) |
| Dedicated router | `pharma_ci/app/api/congress.py` | NEW — clone of `api/trial_changes.py` |
| Registration | `pharma_ci/app/main.py` | import in l.12-71 block; `include_router` after l.124 |

**Three things the implementer must also land for this read-side to compile/run** (out of scope of "read-side" but it depends on them, all specified in v2 appendix §C/§D/§E): (1) `pharma_ci/app/models/congress.py` providing `Congress`/`CongressAbstract` (§C.1) + registration in `models/__init__.py`; (2) `pharma_ci/app/congress_history.py` providing `record_changes_for_abstract` (§E, referenced by `compute_changes_for_abstract` and the detect endpoint); (3) the `congress_change` field added to `ArticleDetail` in `pharma_ci/app/schemas/article.py` (mirroring its existing `trial_change` field, used at articles.py §4).

**Two idiom deviations from the template prompt, made deliberately to match real code (not the prompt's draft):** the prompt's draft used `extract_bill_id` / `sidecars_for_bills` / `content_type == "congress_update"` — but the real congress identity is the 2-tuple `(meeting_code, abstract_number)` (no single "bill id"), so I used `extract_meeting_ref` / `sidecars_for_refs` with `tuple_(...).in_(keys)`, and the content_type is `"congress"` (per v2 appendix §G correction: the keyword tab/type token is `congress`, not `*_update`, since `derive_content_type` is the sole writer and Phase-1 sets `content_type='congress'`).
