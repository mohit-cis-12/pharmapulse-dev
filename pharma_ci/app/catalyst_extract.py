"""LLM extraction of dated, forward-looking catalysts from the news corpus.

The landscape sync already turns CT.gov primary-completion dates into
``trial_readout`` catalysts. This module covers the catalysts that only appear in
news: PDUFA/regulatory action dates, conference presentations, guided data drops
and earnings dates. It reads recent high-signal articles, asks the alert LLM for
any FUTURE dated events, and upserts them (idempotent via ``dedup_key``).

Called by ``workers.intelligence_tasks.refresh_catalysts`` (daily beat) and the
``POST /catalysts/refresh`` admin endpoint.
"""
from __future__ import annotations

from app import feature_flags

import logging
import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalyst_windows import derive_window
from app.entities import load_alias_map, normalize
from app.llm import classify_json
from app.models.article import Article
from app.models.enrichment import ArticleAIAnalysis, Priority
from app.models.intelligence import Catalyst
from app.models.user import AliasEntityType

logger = logging.getLogger(__name__)

_VALID_TYPES = {
    "pdufa",
    "conference",
    "data_presentation",
    "trial_readout",
    "earnings",
    "other",
}

_SYSTEM = (
    "You are a pharmaceutical competitive-intelligence analyst building a catalyst "
    "calendar. You read one news item and extract only FORWARD-LOOKING, DATED "
    "competitive events — things scheduled to happen on or after today. Examples: "
    "an FDA PDUFA/decision date, a data presentation at a named congress, guided "
    "topline readouts ('data expected Q3 2026'), an AdComm, an earnings date. "
    "Ignore events that already happened and undated speculation. Reply with one "
    "JSON object."
)


def _prompt(text: str, today: date) -> str:
    return (
        f"Today is {today.isoformat()}. From the news item below, extract future "
        "dated catalysts.\n\n"
        'Return JSON: {"events":[{"date":"YYYY-MM-DD | YYYY-MM | YYYY-Q1..Q4 | '
        'YYYY","type":"pdufa|conference|data_presentation|trial_readout|earnings|'
        'other","title":"<short event title>","company":"<company or null>",'
        '"asset":"<drug/asset or null>"}]}\n'
        "Only include events dated today or later. If there are none, return "
        '{"events":[]}.\n\n'
        f"NEWS ITEM:\n{text[:4000]}"
    )


def _parse_event_date(raw: str) -> tuple[date, str] | None:
    """Parse 'YYYY-MM-DD' / 'YYYY-MM' / 'YYYY-Qn' / 'YYYY' → (date, precision)."""
    s = (raw or "").strip().upper().replace("–", "-")
    if not s:
        return None
    try:
        # quarter — handle "YYYY-Qn", "YYYYQn" and "Qn YYYY" orderings
        if "Q" in s:
            qm = re.search(r"Q\s*([1-4])", s)
            ym = re.search(r"(20\d{2})", s)
            if not (qm and ym):
                return None
            q = int(qm.group(1))
            end = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}[q]
            return date(int(ym.group(1)), end[0], end[1]), "quarter"
        parts = s.split("-")
        if len(parts) == 3:
            return date(int(parts[0]), int(parts[1]), int(parts[2])), "day"
        if len(parts) == 2:
            return date(int(parts[0]), int(parts[1]), 1), "month"
        if len(parts) == 1 and len(parts[0]) == 4:
            return date(int(parts[0]), 12, 31), "year"
    except (ValueError, IndexError):
        return None
    return None


def _extract_one(text: str, today: date) -> list[dict]:
    data = classify_json(_SYSTEM, _prompt(text, today))
    events = data.get("events") if isinstance(data, dict) else None
    return events if isinstance(events, list) else []


def _indication_of(an: ArticleAIAnalysis | None) -> str | None:
    if an and an.indications:
        first = (an.indications[0] or "").strip().upper()
        return first or None
    return None


_TIER_RANK = {"hot": 0, "standard": 1, "longtail": 2, "paused": 3}


def _article_tier(an, tier_map: dict) -> str:
    """The (fastest) tier of an article's indications; unscoped → standard (middle of the budget)."""
    inds = (an.indications or []) if an is not None else []
    if not inds:
        return "standard"
    return min((tier_map.get(str(i).upper(), "standard") for i in inds),
               key=lambda t: _TIER_RANK.get(t, 1))


def _tier_weighted_select(rows: list, tier_map: dict, limit: int) -> list:
    """P4-D3 — keep the top ``limit`` of a recency-ordered candidate pool, hot-indication articles
    first. Stable sort by tier preserves recency within each tier; cost stays = ``limit`` LLM calls."""
    ranked = sorted(rows, key=lambda r: _TIER_RANK.get(_article_tier(r[1], tier_map), 1))
    return ranked[:limit]


def extract_corpus_catalysts(db: Session, *, days: int = 21, limit: int = 120) -> dict:
    """Scan recent high-signal articles → upsert future dated catalysts.

    Returns ``{"scanned": n, "catalysts_added": m}``.

    P4-D1 COST CONTRACT: this is a GLOBAL corpus pass — it scans at most ``limit`` (default 120)
    high/medium-priority articles per day across the WHOLE corpus, NEVER per indication. Its LLM cost
    is a function of ``limit`` (a fixed global daily cap), not ``len(therapy_areas)`` — so it stays
    flat as indications scale 1000×. Do not make this per-indication (the P4-D2 gate would fail).
    """
    from app.config import settings

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    # P4-D3: when tier-weighting, fetch a wider recency pool (capped) and re-rank so hot-indication
    # articles fill the SAME `limit` budget first — the LLM loop below still processes ≤ `limit` rows.
    fetch_limit = limit * 4 if feature_flags.flag('tier_weighted_catalysts') else limit
    rows = db.execute(
        select(Article, ArticleAIAnalysis)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(Article.created_at >= cutoff)
        .where(ArticleAIAnalysis.priority.in_([Priority.high, Priority.medium]))
        .order_by(Article.created_at.desc())
        .limit(fetch_limit)
    ).all()
    if feature_flags.flag('tier_weighted_catalysts'):
        from app.scheduling import tier_map
        rows = _tier_weighted_select(rows, tier_map(db), limit)

    alias_map = load_alias_map(db)
    today = date.today()
    scanned = 0
    added = 0
    for art, an in rows:
        scanned += 1
        text = f"{art.title or ''}\n{(an.summary if an else '') or ''}".strip()
        if len(text) < 20:
            continue
        try:
            events = _extract_one(text, today)
        except Exception as exc:  # noqa: BLE001
            logger.warning("catalyst extract failed for %s: %s", art.id, exc)
            continue

        for i, ev in enumerate(events):
            if not isinstance(ev, dict):
                continue
            parsed = _parse_event_date(str(ev.get("date") or ""))
            if not parsed:
                continue
            event_date, precision = parsed
            if event_date < today:
                continue
            ctype = str(ev.get("type") or "other").strip().lower()
            if ctype not in _VALID_TYPES:
                ctype = "other"
            title = str(ev.get("title") or "").strip()[:500]
            if not title:
                continue
            company = str(ev.get("company") or "").strip() or None
            if company:
                company = normalize(company, AliasEntityType.company, alias_map)
            asset = str(ev.get("asset") or "").strip() or None
            window_start, window_end = derive_window(event_date, precision)
            cat = {
                "event_date": event_date,
                "date_precision": precision,
                "window_start": window_start,
                "window_end": window_end,
                "catalyst_type": ctype,
                "title": title,
                "company": (company or "")[:512] or None,
                "asset": (asset or "")[:512] or None,
                "indication": _indication_of(an),
                "nct_id": None,
                "url": art.url,
                "source": "corpus_llm",
                "confidence": 0.6,
                "article_id": art.id,
                "dedup_key": f"corpus:{art.id}:{i}",
            }
            _upsert(db, cat)
            added += 1

    db.commit()
    return {"scanned": scanned, "catalysts_added": added}


def _upsert(db: Session, row: dict) -> None:
    existing = db.execute(
        select(Catalyst).where(Catalyst.dedup_key == row["dedup_key"])
    ).scalar_one_or_none()
    if existing is None:
        db.add(Catalyst(**row))
    else:
        for k, v in row.items():
            if k != "dedup_key":
                setattr(existing, k, v)
