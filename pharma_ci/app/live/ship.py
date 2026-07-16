"""CI Scientists Live — SHIP: publish a captured event into the production feed (DOCS 09).

Creates an ``articles`` row that behaves exactly like a native feed item
(``content_type='event_capture'``, ``event_date=starts_at`` so the feed sort + From/To
filter window on it), attaches it to feeds on the authoritative plane, logs the ship,
links the event, and enqueues ``enrich_article(manual_ship=True, analysis_overrides=…)``
— the manual-ship bypass keeps our own curated artifact from being relevance-dropped
(the OncLive lesson). Idempotent per event (URL identity); re-ship updates in place.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.sql import func

from app.membership import attach_article_to_feeds
from app.models.article import Article, ArticleStatus
from app.models.live_event import LiveArtifact, LiveShipLog

logger = logging.getLogger(__name__)


def _content_hash(text: str) -> str:
    return hashlib.sha256((text or "")[:2000].encode("utf-8")).hexdigest()


def _assets_from_artifact(art: LiveArtifact) -> list[str]:
    assets: set[str] = set()
    for q in (art.qa_pairs or []):
        for a in q.get("assets", []) or []:
            if a:
                assets.add(a)
    for h in (art.highlights or []):
        if h.get("asset"):
            assets.add(h["asset"])
    return sorted(assets)


def _event_url(event) -> str:
    # Stable + unique per event ⇒ dedup-L1 safe and re-ship idempotent (09 §2).
    return f"https://live.ci-scientists/e/{event.id}"


def _latest_artifact(db, event_id) -> LiveArtifact | None:
    return db.execute(
        select(LiveArtifact).where(LiveArtifact.event_id == event_id)
        .order_by(LiveArtifact.version.desc()).limit(1)
    ).scalar_one_or_none()


def _artifact_by_version(db, event_id, version: int | None) -> LiveArtifact | None:
    """The specific artifact version if given (so ship/reship publish exactly the
    reviewed version), else the latest."""
    if version is None:
        return _latest_artifact(db, event_id)
    return db.execute(
        select(LiveArtifact).where(
            LiveArtifact.event_id == event_id, LiveArtifact.version == version)
    ).scalar_one_or_none()


def finalize_artifact(db, event, artifact_version: int | None = None) -> dict:
    """Mark an artifact final (ship requires a final artifact, 05 §4). Defaults to
    the latest; a specific version can be finalized explicitly."""
    art = _artifact_by_version(db, event.id, artifact_version)
    if art is None:
        raise HTTPException(status_code=409, detail="No artifact to finalize.")
    art.status = "final"
    db.commit()
    return {"version": art.version, "status": "final"}


def ship_event(
    db, event, *, feed_keys: list[str], headline: str,
    event_type: str | None = None, materiality_override: int | None = None,
    artifact_version: int | None = None, user=None, enqueue: bool = True,
) -> dict:
    """Steps A+B of 09. Returns ``{article_id, feed_keys, url}``. Raises HTTPException
    on a non-final artifact (412) or a missing one (409). Ships the requested
    ``artifact_version`` (the reviewed one) if given, else the latest."""
    art = _artifact_by_version(db, event.id, artifact_version)
    if art is None:
        raise HTTPException(status_code=409, detail="Nothing to ship — process the event first.")
    if art.status != "final":
        raise HTTPException(status_code=412, detail="artifact_not_final")

    full_md = art.full_md or ""
    url = _event_url(event)
    end = event.starts_at + timedelta(minutes=event.duration_min or 60)
    reship = event.article_id is not None

    if reship:
        article = db.get(Article, event.article_id)
        if article is None:                       # article was purged — treat as fresh ship
            reship = False
    if reship:
        article.title = headline
        article.cleaned_text = full_md
        article.word_count = len(full_md.split())
        article.content_hash = _content_hash(full_md)
        action = "reship"
    else:
        article = Article(
            url=url, canonical_url=url, title=headline, cleaned_text=full_md,
            word_count=len(full_md.split()), language="en",
            published_at=end, event_date=event.starts_at,
            status=ArticleStatus.processing, feed_key=feed_keys[0],
            content_type="event_capture", source_tier=1, publisher="CI Scientists Live",
            content_hash=_content_hash(full_md), scraped_at=func.now(),
        )
        db.add(article)
        db.flush()
        action = "ship"

    attach_article_to_feeds(
        db, article.id,
        [{"feed_key": k, "routing_basis": "manual", "matched_by": "live_ship"} for k in feed_keys],
    )
    db.add(LiveShipLog(
        event_id=event.id, artifact_id=art.id, article_id=article.id,
        feed_keys=feed_keys, action=action, shipped_by=(user.id if user else None),
    ))
    event.article_id = article.id
    event.status = "shipped"
    db.commit()
    article_id = str(article.id)

    summ = (art.llm_meta or {}).get("summary", {}) if art.llm_meta else {}
    overrides = {
        "headline": headline,
        "summary": art.exec_summary,
        "event_type": event_type or event.event_type,
        "competitive_implications": summ.get("so_what"),
        "companies": [event.company] if event.company else None,
        "affected_assets": _assets_from_artifact(art) or None,
        "materiality_override": materiality_override,
    }
    overrides = {k: v for k, v in overrides.items() if v is not None}

    if enqueue:
        try:
            from workers.enrich_tasks import enrich_article
            enrich_article.delay(article_id, manual_ship=True, analysis_overrides=overrides)
        except Exception as exc:  # noqa: BLE001 — broker down leaves the article in `processing`
            logger.warning("ship_event(%s): enrich enqueue failed: %s", event.id, exc)

    return {"article_id": article_id, "feed_keys": feed_keys, "url": f"/news?article={article_id}"}


def unship_event(db, event) -> dict:
    """Admin: hide the shipped article (never delete — hypertable + audit)."""
    if event.article_id is None:
        raise HTTPException(status_code=409, detail="Event is not shipped.")
    article = db.get(Article, event.article_id)
    if article is not None:
        article.status = ArticleStatus.filtered_out
    art = _latest_artifact(db, event.id)
    db.add(LiveShipLog(
        event_id=event.id, artifact_id=(art.id if art else event.id),
        article_id=event.article_id, feed_keys=list(event.feed_keys or []), action="unship",
    ))
    event.status = "ready"
    db.commit()
    return {"unshipped": True, "article_id": str(event.article_id)}
