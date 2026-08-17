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
    _tracked_cache: dict[str, set[str]] = {}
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
            company_raw = str(ev.get("company") or "").strip() or None
            company = (
                normalize(company_raw, AliasEntityType.company, alias_map)
                if company_raw else None
            )
            asset = str(ev.get("asset") or "").strip() or None
            window_start, window_end = derive_window(event_date, precision)
            # Precision guard (D): an EARNINGS event with no asset is pure corporate news — it is
            # only relevant to a feed whose tracked-competitor set actually names its company.
            # This is what tagged "Qualcomm / JPMorgan Q3 earnings" onto BC_HRP. Asset-driven
            # events (trial_readout / pdufa / conference / data_presentation / a licensing "other")
            # legitimately inherit the surfacing article's indication — a "CHMP opinion for
            # Datroway in TNBC" is BC news even though its company isn't in the competitor list —
            # so they are NEVER stripped.
            indication = _indication_of(an)
            if indication and company and ctype == "earnings" and not asset:
                tracked = _tracked_cache.get(indication)
                if tracked is None:
                    tracked = tracked_companies_for_feed(db, indication)
                    _tracked_cache[indication] = tracked
                if not company_matches_tracked([company, company_raw], tracked):
                    indication = None
            # Feed-SCOPE guard: an asset-driven catalyst inherits the surfacing
            # article's indication, but the EVENT itself may be about another
            # subtype / cancer (a BioNTech PR tagged BC_HRP whose catalyst is
            # "trastuzumab pamirtecan in HER2+ endometrial cancer", or a
            # capivasertib alert whose catalyst is a prostate-cancer readout). Drop
            # the BC_HRP tag when the catalyst's own title+asset is out of scope, so
            # the BC calendar shows only HR+/HER2- events.
            # Generic gate dispatch: any feed with a registered scope predicate is
            # applied here, so onboarding a gated indication needs no edit to this file.
            # A feed with no gate (KRAS and its children today) is a no-op.
            from app.feed_scope import _SCOPE_GATES
            gate = _SCOPE_GATES.get(indication)
            if gate:
                is_out, _r = gate(title, [asset] if asset else None)
                if is_out:
                    indication = None
            cat = {
                "event_date": event_date,
                "date_precision": precision,
                "window_start": window_start,
                "window_end": window_end,
                "catalyst_type": ctype,
                "title": title,
                "company": (company or "")[:512] or None,
                "asset": (asset or "")[:512] or None,
                "indication": indication,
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


# ── Corporate / investor catalysts from tracked-company PRs (D: the Merck-earnings gap) ────────
#
# A competitor's earnings-call, investor-day or R&D-day announcement is a pure corporate PR: it
# names no disease and no drug, so the news relevance gate (correctly) filters it out of the
# disease feed — and ``extract_corpus_catalysts`` above never sees it, because that pass
# INNER-JOINs ``article_ai_analysis`` and a ``filtered_out`` article has no analysis row. The
# competitor's earnings date is still a real calendar event, so this path mines the PR *before*
# it is discarded and records the event on the catalyst calendar, tied to the company + the
# indication(s) it is tracked in — WITHOUT letting the PR into the news stream.
_CORP_EVENT_RX = re.compile(
    r"\b("
    r"earnings|sales and earnings|quarterly results|quarter results|"
    r"(?:first|second|third|fourth|q[1-4])[\s-]*quarter|full[\s-]*year results|"
    r"conference call|earnings call|results call|webcast|"
    r"investor day|investor event|analyst day|r\s*&\s*d day|research and development day|"
    r"capital markets day|business update|annual general meeting|"
    r"to (?:present|participate|host)|will (?:present|host)|to report (?:its )?(?:first|second|third|fourth|q[1-4])"
    r")\b",
    re.IGNORECASE,
)


def tracked_companies_for_feed(db: Session, feed_key: str) -> set[str]:
    """Lowercased set of companies tracked in ``feed_key`` — the union of every keyword rule's
    ``terms['company']``. The precision guard for corporate-catalyst capture: a competitor's
    earnings/investor event is only recorded for a feed whose competitor set actually names it,
    so a Qualcomm/JPMorgan earnings date can never be mis-tagged onto an oncology feed."""
    from app.models.feed_config import KeywordRule

    out: set[str] = set()
    rows = db.execute(
        select(KeywordRule.terms).where(KeywordRule.feed_key == feed_key,
                                        KeywordRule.active.is_(True))
    ).scalars().all()
    for terms in rows:
        for c in (terms or {}).get("company", []) or []:
            name = str(c).strip().lower()
            if name:
                out.add(name)
    return out


def company_matches_tracked(names, tracked: set[str]) -> bool:
    """True if any company form in ``names`` matches a tracked competitor. Word-bounded so the
    alias-normalized ``"Merck & Co"`` still matches the tracked keyword term ``"merck"`` (and
    ``"AstraZeneca & Daiichi Sankyo"`` matches ``"astrazeneca"``), while ``"Qualcomm"`` /
    ``"JPMorgan Chase"`` match nothing. Both the raw LLM name and the canonical form are passed."""
    for n in names:
        nl = (n or "").strip().lower()
        if not nl:
            continue
        if nl in tracked:
            return True
        for t in tracked:
            if t and re.search(r"\b" + re.escape(t) + r"\b", nl):
                return True
    return False


def capture_corporate_catalyst(db: Session, article, *, alias_map: dict | None = None) -> int:
    """Mine a tracked-company corporate PR for forward-looking dated catalysts and upsert them.

    Called from ``enrich_article`` at the point the disease-relevance gate is about to drop the
    article (and from the backfill script). Cheap regex pre-gate → the alert LLM extracts future
    dated events → each is kept only when its company is a tracked competitor in the article's
    feed (kills the mis-attributed-earnings class). Adds rows to the session but does NOT commit —
    the caller's commit flushes the catalyst rows alongside the article-status write. Returns the
    number of catalysts upserted. Never raises for LLM/parse issues — returns 0."""
    feed_key = (article.feed_key or "").strip()
    if not feed_key:
        return 0
    title = article.title or ""
    text = article.cleaned_text or ""
    if not _CORP_EVENT_RX.search(f"{title}\n{text[:2000]}"):
        return 0
    tracked = tracked_companies_for_feed(db, feed_key)
    if not tracked:
        return 0
    if alias_map is None:
        alias_map = load_alias_map(db)
    today = date.today()
    try:
        events = _extract_one(f"{title}\n{text}"[:4000], today)
    except Exception as exc:  # noqa: BLE001
        logger.warning("corporate catalyst extract failed for %s: %s", article.id, exc)
        return 0

    added = 0
    seen: set[str] = set()
    for ev in events:
        if not isinstance(ev, dict):
            continue
        # EARNINGS ONLY. A competitor's earnings/results date is a landscape-wide catalyst for
        # every feed it competes in (this is the Merck-earnings gap this path exists to close).
        # Everything else a tracked multi-indication competitor (Roche, AstraZeneca, Gilead) puts
        # out is disease- or asset-SPECIFIC — an Alzheimer's AAIC conference, an HIV PDUFA, a
        # named readout — and must NOT be stamped onto this feed from a corporate PR; those are
        # captured, when they concern a tracked asset, by the asset-aware corpus pass instead.
        ctype = str(ev.get("type") or "other").strip().lower()
        if ctype != "earnings" or str(ev.get("asset") or "").strip():
            continue
        company_raw = str(ev.get("company") or "").strip()
        if not company_raw:
            continue
        company = normalize(company_raw, AliasEntityType.company, alias_map)
        # Precision guard: only capture when the event's company is a tracked competitor in THIS
        # feed — word-bounded on both the canonical and the raw name so an alias variant still
        # resolves ("Merck & Co" -> tracked "merck") while a non-competitor is dropped.
        if not company_matches_tracked([company, company_raw], tracked):
            continue
        parsed = _parse_event_date(str(ev.get("date") or ""))
        if not parsed:
            continue
        event_date, precision = parsed
        if event_date < today:
            continue
        # Semantic dedup: collapse the near-duplicate copies of the same PR (and re-runs) into one
        # calendar row per (feed, company, type, date). ``seen`` also guards against two events in
        # ONE batch sharing a key (the _upsert SELECT can't see a not-yet-flushed sibling).
        dedup_key = f"corp:{feed_key}:{company.lower()}:{ctype}:{event_date.isoformat()}"
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        title_ev = str(ev.get("title") or "").strip()[:500] or f"{company} {ctype}"
        window_start, window_end = derive_window(event_date, precision)
        _upsert(db, {
            "event_date": event_date,
            "date_precision": precision,
            "window_start": window_start,
            "window_end": window_end,
            "catalyst_type": ctype,
            "title": title_ev,
            "company": (company or company_raw)[:512],
            "asset": None,
            "indication": feed_key,
            "nct_id": None,
            "url": article.url,
            "source": "corporate_pr",
            "confidence": 0.55,
            "article_id": article.id,
            "dedup_key": dedup_key,
        })
        added += 1
    # Flush so a subsequent call's _upsert SELECT sees these rows (the backfill accumulates many
    # captures in one transaction before committing) — prevents a duplicate-key INSERT at commit.
    if added:
        db.flush()
    return added
