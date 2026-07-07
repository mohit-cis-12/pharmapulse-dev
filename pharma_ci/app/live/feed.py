"""CI Scientists Live — feed/article read-model sidecar (DOCS 09 §6, 04 §4).

Builds the ``EventCaptureSidecar`` for shipped ``content_type='event_capture'``
articles at feed-read time — hero slide + top Q&A + key metrics from the captured
call — the same inline pattern as the CT.gov trial-change sidecar. No new table:
derived from ``live_events`` (keyed by ``article_id``) + the final ``live_artifacts``
+ visible ``live_slides``.
"""
from __future__ import annotations

from sqlalchemy import select

from app.models.live_event import LiveArtifact, LiveEvent, LiveSession, LiveSlide
from app.schemas.feed import EventCaptureSidecar


def sidecars_for_articles(db, article_ids) -> dict:
    """``{article_id: EventCaptureSidecar}`` for the shipped event-capture articles
    on a feed page. One pass over the events linked to those articles."""
    if not article_ids:
        return {}
    events = db.execute(
        select(LiveEvent).where(LiveEvent.article_id.in_(list(article_ids)))
    ).scalars().all()
    out: dict = {}
    for ev in events:
        art = db.execute(
            select(LiveArtifact).where(LiveArtifact.event_id == ev.id)
            .order_by(LiveArtifact.version.desc()).limit(1)
        ).scalar_one_or_none()
        qa = (art.qa_pairs or []) if art else []
        metrics = (art.metrics or []) if art else []

        sess_ids = db.execute(
            select(LiveSession.id).where(LiveSession.event_id == ev.id)
        ).scalars().all()
        slides = []
        if sess_ids:
            slides = db.execute(
                select(LiveSlide).where(
                    LiveSlide.session_id.in_(sess_ids), LiveSlide.hidden.is_(False))
                .order_by(LiveSlide.starred.desc(), LiveSlide.idx.asc())
            ).scalars().all()
        hero = f"/live/media/{slides[0].image_key}" if slides else None

        out[ev.article_id] = EventCaptureSidecar(
            event_id=str(ev.id),
            event_type=ev.event_type,
            company=ev.company,
            occurred_at=ev.starts_at.isoformat() if ev.starts_at else None,
            slide_count=len(slides),
            hero_slide_url=hero,
            qa_count=len(qa),
            top_qa=qa[:3],
            metrics=metrics[:5],
            artifact_version=art.version if art else 1,
        )
    return out
