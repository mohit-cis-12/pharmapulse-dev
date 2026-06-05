"""Change-detection engine for the 'what changed' feed (Tier-2 B3).

Turns the raw corpus + landscape into a ranked stream of *changes* — the things
a CI analyst should look at first:

* ``new_entrant``         — a company/asset appearing for the first time.
* ``volume_spike``        — an entity's coverage jumping vs the prior window.
* ``high_impact_event``   — a high-priority article (regulatory/clinical/deal).
* ``trial_status_change`` — an industry trial halted (terminated/suspended).

Each detection is upserted as a :class:`Signal` (idempotent via ``dedup_key``),
so re-running within a window updates rather than duplicates. Called by
``workers.intelligence_tasks.detect_signals`` and ``POST /signals/detect``.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.article import Article, ArticleEntity, EntityType
from app.models.enrichment import ArticleAIAnalysis, Priority
from app.models.intelligence import LandscapeTrial, Signal

logger = logging.getLogger(__name__)

_ENTITY_TYPES = [EntityType.company, EntityType.product, EntityType.molecule]
_HALTED = ("TERMINATED", "SUSPENDED", "WITHDRAWN")

# Academic / investigator-initiated sponsors aren't the competitive industry
# pipeline a CI team tracks (mirrors the landscape module's filter).
# Stems are matched as prefixes (word-start boundary only — a trailing \b would
# break on "Universit-y"), so "University", "Institute", etc. all match.
_ACADEMIC = re.compile(
    r"\b(universit|hospital|institut|college|clinic|medical cent|"
    r"foundation|ministry|health network|health system|nhs|nih|va office|"
    r"department of|academy|school of medicine|cancer cent|research cent)",
    re.IGNORECASE,
)

# Use the real publication date for change windows, falling back to ingestion
# time. (``created_at`` alone makes everything look "new" right after a backfill.)
_DATE = func.coalesce(Article.published_at, Article.created_at)


def _upsert_signal(db: Session, row: dict) -> None:
    existing = db.execute(
        select(Signal).where(Signal.dedup_key == row["dedup_key"])
    ).scalar_one_or_none()
    if existing is None:
        db.add(Signal(**row))
    else:
        for k, v in row.items():
            if k != "dedup_key":
                setattr(existing, k, v)
    # Flush so the row is visible to the next upsert's SELECT and the unique
    # constraint — prevents within-run duplicate-key collisions at commit.
    db.flush()


def _entity_counts(db: Session, start, end) -> dict[tuple[str, str], int]:
    """``{(entity_type_value, normalized_value): distinct_article_count}`` in [start, end)."""
    cnt = func.count(func.distinct(ArticleEntity.article_id))
    rows = db.execute(
        select(ArticleEntity.entity_type, ArticleEntity.normalized_value, cnt)
        .join(Article, Article.id == ArticleEntity.article_id)
        .where(ArticleEntity.entity_type.in_(_ENTITY_TYPES))
        .where(ArticleEntity.normalized_value.isnot(None))
        .where(_DATE >= start, _DATE < end)
        .group_by(ArticleEntity.entity_type, ArticleEntity.normalized_value)
    ).all()
    out: dict[tuple[str, str], int] = {}
    for et, nv, c in rows:
        out[(et.value if hasattr(et, "value") else str(et), nv)] = c
    return out


def _detect_new_entrants(db: Session, recent_start, now, max_signals=40) -> int:
    recent = _entity_counts(db, recent_start, now)
    # everything seen strictly before the recent window
    before = _entity_counts(db, datetime(2000, 1, 1, tzinfo=timezone.utc), recent_start)
    # Without a real history we can't tell "new" from "just started ingesting" —
    # a near-empty before-window means everything would look new, so skip.
    if len(before) < 15:
        logger.info("new_entrant skipped: thin history (%d prior entities)", len(before))
        return 0
    cands = [
        (key, c)
        for key, c in recent.items()
        if c >= 2 and key not in before
    ]
    cands.sort(key=lambda x: x[1], reverse=True)
    n = 0
    for (etype, value), c in cands[:max_signals]:
        _upsert_signal(
            db,
            {
                "signal_type": "new_entrant",
                "entity_type": etype,
                "entity_value": value,
                "asset": value if etype != "company" else None,
                "indication": None,
                "score": round(2.0 + min(c, 20) * 0.4, 2),
                "title": f"New entrant: {value}",
                "why": f"First appearance in coverage — {c} articles in the window.",
                "window_days": (now - recent_start).days,
                "meta": {"recent_count": c},
                "dedup_key": f"new:{etype}:{value.lower()}",
            },
        )
        n += 1
    return n


def _detect_volume_spikes(db: Session, recent_start, now, max_signals=40) -> int:
    span = now - recent_start
    prior = _entity_counts(db, recent_start - span, recent_start)
    recent = _entity_counts(db, recent_start, now)
    cands = []
    for key, c in recent.items():
        p = prior.get(key, 0)
        # A genuine spike is acceleration against a real baseline. Requiring
        # p >= 1 avoids flagging "vs 0 prior" (which is just presence, not a
        # spike) when the corpus history is shallow.
        if p >= 1 and c >= 4 and c >= 2 * p + 2:
            cands.append((key, c, p))
    cands.sort(key=lambda x: (x[1] / (x[2] + 1)), reverse=True)
    n = 0
    for (etype, value), c, p in cands[:max_signals]:
        ratio = round(c / (p + 1), 1)
        _upsert_signal(
            db,
            {
                "signal_type": "volume_spike",
                "entity_type": etype,
                "entity_value": value,
                "asset": value if etype != "company" else None,
                "indication": None,
                "score": round(3.0 + min(ratio, 10) * 0.5, 2),
                "title": f"Coverage spike: {value}",
                "why": f"{c} articles this window vs {p} prior (~{ratio}× ).",
                "window_days": span.days,
                "meta": {"recent_count": c, "prior_count": p, "ratio": ratio},
                "dedup_key": f"spike:{etype}:{value.lower()}:{now.strftime('%G-W%V')}",
            },
        )
        n += 1
    return n


def _top_company_for_article(db: Session, article_id) -> str | None:
    return db.execute(
        select(ArticleEntity.normalized_value)
        .where(ArticleEntity.article_id == article_id)
        .where(ArticleEntity.entity_type == EntityType.company)
        .where(ArticleEntity.normalized_value.isnot(None))
        .limit(1)
    ).scalar_one_or_none()


def _detect_high_impact(db: Session, recent_start, now, max_signals=40) -> int:
    rows = db.execute(
        select(Article, ArticleAIAnalysis)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(Article.created_at >= recent_start)
        .where(ArticleAIAnalysis.priority == Priority.high)
        .order_by(Article.created_at.desc())
        .limit(max_signals)
    ).all()
    n = 0
    for art, an in rows:
        company = _top_company_for_article(db, art.id)
        ind = (an.indications[0].upper() if an and an.indications else None)
        ev = (an.event_type if an else None) or "event"
        _upsert_signal(
            db,
            {
                "signal_type": "high_impact_event",
                "entity_type": "company" if company else None,
                "entity_value": company,
                "asset": None,
                "indication": ind,
                "score": round(3.5 + (0.5 if company else 0), 2),
                "title": (art.title or "High-priority event")[:480],
                "why": f"High-priority {ev.replace('_', ' ')}" + (f" — {company}" if company else ""),
                "article_id": art.id,
                "url": art.url,
                "window_days": (now - recent_start).days,
                "meta": {"event_type": ev},
                "dedup_key": f"impact:{art.id}",
            },
        )
        n += 1
    return n


def _detect_trial_status(db: Session, recent_start, now, max_signals=30) -> int:
    rows = db.execute(
        select(LandscapeTrial)
        .where(LandscapeTrial.status.in_(_HALTED))
        .where((LandscapeTrial.phase_rank.isnot(None)) & (LandscapeTrial.phase_rank >= 2))
        .order_by(LandscapeTrial.phase_rank.desc(), LandscapeTrial.updated_at.desc().nullslast())
        .limit(max_signals * 4)  # over-fetch; academic rows are filtered below
    ).scalars().all()
    n = 0
    for t in rows:
        if n >= max_signals:
            break
        if _ACADEMIC.search(t.sponsor_raw or ""):
            continue  # skip investigator-initiated / academic studies
        _upsert_signal(
            db,
            {
                "signal_type": "trial_status_change",
                "entity_type": "molecule",
                "entity_value": t.asset_norm or t.asset,
                "asset": t.asset,
                "indication": t.indication,
                "score": round(3.0 + (t.phase_rank or 0) * 0.4, 2),
                "title": f"Trial {t.status.lower()}: {t.asset or t.nct_id}",
                "why": f"{(t.sponsor_raw or 'Sponsor')} — {t.phase or ''} {t.indication or ''} study {t.nct_id} is {t.status.lower()}.".strip(),
                "url": t.url,
                "window_days": (now - recent_start).days,
                "meta": {"nct_id": t.nct_id, "status": t.status, "phase": t.phase},
                "dedup_key": f"tstatus:{t.nct_id}:{t.status}",
            },
        )
        n += 1
    return n


def run_detectors(db: Session, *, days: int = 7) -> dict:
    """Run every change detector over the recent window. Commits inside."""
    now = datetime.now(timezone.utc)
    recent_start = now - timedelta(days=days)
    result = {
        "new_entrant": _detect_new_entrants(db, recent_start, now),
        "volume_spike": _detect_volume_spikes(db, recent_start, now),
        "high_impact_event": _detect_high_impact(db, recent_start, now),
        "trial_status_change": _detect_trial_status(db, recent_start, now),
    }
    db.commit()
    result["total"] = sum(result.values())
    return result
