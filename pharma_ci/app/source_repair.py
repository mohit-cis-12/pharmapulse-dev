"""Automated source-URL repair — find a replacement URL for a failed/degraded
source (mostly companies restructuring their site: HTTP 404), verify it, and
either auto-apply (high confidence) or flag for human review via the same
email/Slack channel `app.monitoring` already uses for health-transition alerts.

Runs weekly (`workers.source_repair_tasks.repair_unhealthy_sources`) rather than
on every crawl tick — a source's public URL doesn't change often enough to
justify burning Brave Search API budget more frequently, and re-attempting a
source that's still broken for the same reason as last week wastes both the
API budget and the crawler's own retry backoff. `last_repair_attempted_at`
throttles how often any one source is re-searched.

A 401/403/429/5xx failure is a bot-block, not a stale URL — the page most
likely still exists at the exact same address, so searching for a "replacement"
would just find the same site again. Those are skipped here (they're the same
underlying scrapy-extraction/anti-bot problem tracked separately), not treated
as a source-registration gap.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.email_sender import send_email, wrap_html
from app.llm import PROFILE_COLLATION, classify_json
from app.models.source import Source, SourceCrawlRun, SourceStatus
from app.slack_sender import send_slack
from crawler.stealth_fetcher import stealth_fetch

logger = logging.getLogger(__name__)

_BRAVE_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _root_domain(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    parts = host.split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def _is_access_blocked(db: Session, source: Source) -> bool:
    """A 401/403/429/5xx last time: the page most likely still exists at this
    exact URL — a different URL for the same site won't fix an IP/bot block.

    Reads the most recent `source_crawl_runs.error` (populated by
    `crawl_source`'s except-block, e.g. "...status=403...blocked=True...") —
    `Source.notes` is never written with these markers by any code path, so
    checking it here always returned False and let bot-blocked sources through
    to a wasted (and potentially wrong) URL search."""
    row = db.execute(
        select(SourceCrawlRun.error)
        .where(SourceCrawlRun.source_id == source.id, SourceCrawlRun.error.isnot(None))
        .order_by(SourceCrawlRun.started_at.desc())
        .limit(1)
    ).scalar()
    note = (row or "").lower()
    return "blocked=true" in note or any(
        f"status={code}" in note for code in (401, 403, 429, 500, 502, 503)
    )


def _candidate_pool(db: Session, retry_days: int) -> list[Source]:
    """Failed/degraded sources not searched within the last `retry_days`."""
    cutoff = _now() - timedelta(days=retry_days)
    return [
        s
        for s in db.query(Source)
        .filter(Source.status.in_([SourceStatus.failed, SourceStatus.degraded]))
        .all()
        if s.last_repair_attempted_at is None or s.last_repair_attempted_at < cutoff
    ]


def brave_search(query: str, count: int = 5) -> list[dict]:
    """Top organic results: [{title, url, description}, ...]. [] on any failure
    (missing key, network error, rate limit) — callers treat [] as "no candidate"."""
    if not settings.brave_search_api_key:
        return []
    try:
        resp = httpx.get(
            _BRAVE_ENDPOINT,
            params={"q": query, "count": count},
            headers={
                "Accept": "application/json",
                "X-Subscription-Token": settings.brave_search_api_key,
            },
            timeout=15,
        )
        resp.raise_for_status()
        results = resp.json().get("web", {}).get("results", [])
        return [
            {
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "description": r.get("description", ""),
            }
            for r in results
            if r.get("url")
        ]
    except Exception as exc:  # noqa: BLE001
        logger.warning("brave_search failed for %r: %s", query, exc)
        return []


def find_candidate(source: Source) -> dict | None:
    """Search for a live replacement page for `source`. Returns
    {"url", "evidence", "same_domain"} for the first result that actually
    resolves, or None."""
    results = brave_search(f"{source.name} official {source.source_type}")
    root = _root_domain(source.url)
    for r in results:
        cand = r["url"]
        if not cand or cand == source.url:
            continue
        try:
            fetched = stealth_fetch(cand)
        except Exception as exc:  # noqa: BLE001
            logger.warning("find_candidate: fetch failed for %s: %s", cand, exc)
            continue
        if not fetched.ok:
            continue
        return {
            "url": cand,
            "evidence": r.get("description", "")[:300],
            "same_domain": _root_domain(cand) == root,
        }
    return None


def verify_candidate(source: Source, candidate: dict) -> dict:
    """Cheap local-LLM sanity check (PROFILE_COLLATION — same profile as the
    relevance gate) — returns {"valid": bool, "confidence": 0..1, "reason": str}.
    Empty/unusable profile -> valid=False (never auto-apply on a fallback)."""
    system = (
        "You are a URL-validation expert for a pharma competitive-intelligence "
        "source registry. Reply with a single JSON object and nothing else."
    )
    user = (
        f"A monitored source is broken:\nName: {source.name}\nOld URL: {source.url}\n"
        f"Source type: {source.source_type}\n\n"
        f"Proposed replacement: {candidate['url']}\n"
        f"Same root domain as old URL: {candidate['same_domain']}\n"
        f"Search snippet: {candidate['evidence']}\n\n"
        'Reply with JSON exactly: {"valid": true|false, "confidence": 0.0-1.0, '
        '"reason": "<one sentence>"}\n'
        "valid=true only if this is genuinely the same company/organization's own "
        "page serving the same purpose (not a news aggregator, generic wire-service "
        "listing, search-results page, or an unrelated company)."
    )
    result = classify_json(system, user, profile=PROFILE_COLLATION, max_tokens=200)
    return {
        "valid": bool(result.get("valid")),
        "confidence": float(result.get("confidence") or 0.0),
        "reason": result.get("reason", ""),
    }


def attempt_repair(db: Session, source: Source) -> dict:
    """One source: search, verify, auto-apply or flag. Always stamps
    `last_repair_attempted_at` so the weekly sweep doesn't retry it too soon,
    regardless of outcome."""
    source.last_repair_attempted_at = _now()

    if _is_access_blocked(db, source):
        db.commit()
        return {
            "source_id": str(source.id),
            "name": source.name,
            "action": "skipped_access_blocked",
        }

    candidate = find_candidate(source)
    if not candidate:
        db.commit()
        return {"source_id": str(source.id), "name": source.name, "action": "no_candidate"}

    verdict = verify_candidate(source, candidate)
    if verdict["valid"] and verdict["confidence"] >= settings.source_repair_min_confidence:
        old_url = source.url
        # The candidate may already be tracked under a different row (a source
        # can independently already cover the same page) — Source.url is UNIQUE,
        # so redirect onto it would violate the constraint. Pause the dead
        # duplicate instead of erroring.
        existing = db.query(Source).filter(Source.url == candidate["url"]).first()
        if existing is not None and existing.id != source.id:
            source.status = SourceStatus.paused
            source.notes = (
                f"Superseded by already-tracked source {candidate['url']} "
                f"(auto-repair, {_now().date()})"
            )
            db.commit()
            return {
                "source_id": str(source.id),
                "name": source.name,
                "action": "paused_duplicate",
                "candidate": candidate["url"],
            }
        source.url = candidate["url"]
        source.status = SourceStatus.active
        source.consecutive_failures = 0
        source.notes = (
            f"URL auto-repaired {candidate['url']} <- {old_url} "
            f"(auto-repair, confidence={verdict['confidence']:.2f}, {_now().date()})"
        )
        db.commit()
        return {
            "source_id": str(source.id),
            "name": source.name,
            "action": "applied",
            "old_url": old_url,
            "new_url": candidate["url"],
        }

    db.commit()
    return {
        "source_id": str(source.id),
        "name": source.name,
        "old_url": source.url,
        "action": "flagged",
        "candidate": candidate["url"],
        "confidence": verdict["confidence"],
        "reason": verdict["reason"],
    }


def _send_report(applied: list[dict], flagged: list[dict]) -> str:
    """Email + Slack the weekly repair summary — reuses the same channel as
    the hourly health-check alert (see app.monitoring._send_alert)."""
    subject = f"CI Scientists — source auto-repair: {len(applied)} fixed, {len(flagged)} need review"

    def _row(d: dict) -> str:
        target = d.get("new_url") or d.get("candidate", "")
        return (
            f'<li style="margin:0 0 8px;"><b>{d.get("name", d["source_id"])}</b><br>'
            f'{d.get("old_url", "")} → <a href="{target}">{target}</a></li>'
        )

    parts = []
    if applied:
        parts.append(
            f'<h2 style="font-size:14px;color:#0f766e;">Auto-applied ({len(applied)})</h2>'
            f'<ul style="padding-left:18px;">{"".join(_row(d) for d in applied)}</ul>'
        )
    if flagged:
        parts.append(
            f'<h2 style="font-size:14px;color:#b45309;">Needs review ({len(flagged)})</h2>'
            f'<ul style="padding-left:18px;">{"".join(_row(d) for d in flagged)}</ul>'
        )
    html = wrap_html("Weekly source auto-repair", "".join(parts))
    text = "\n".join(
        [f"Auto-applied: {len(applied)}"]
        + [f"  - {d.get('name')}: {d.get('old_url')} -> {d.get('new_url')}" for d in applied]
        + [f"Needs review: {len(flagged)}"]
        + [f"  - {d.get('name')}: candidate {d.get('candidate')} ({d.get('reason')})" for d in flagged]
    )

    recips = [r.strip() for r in settings.health_alert_recipients.split(",") if r.strip()] or (
        [settings.smtp_from.strip()] if settings.smtp_from else []
    )
    bits = []
    if recips:
        ok, err = send_email(subject, html, text, recips)
        bits.append("email:ok" if ok else f"email:{err}")
    else:
        bits.append("email:no-recipients")
    ok, err = send_slack(subject, text[:2900])
    bits.append("slack:ok" if ok else f"slack:{err}")
    return "; ".join(bits)


def run_source_repair(db: Session, *, notify: bool = True) -> dict:
    """Weekly entry point: attempt repair on every eligible failed/degraded
    source, then alert on what changed (mirrors app.monitoring.run_health_check).
    No-ops cleanly (feature flag, missing search key) rather than raising, so a
    misconfigured deployment just skips instead of failing the beat tick."""
    if not settings.source_repair_enabled:
        return {"skipped": "disabled"}
    if not settings.brave_search_api_key:
        logger.info("run_source_repair: brave_search_api_key not set — skipping")
        return {"skipped": "no_search_api_key"}

    pool = _candidate_pool(db, settings.source_repair_retry_days)
    results = [attempt_repair(db, s) for s in pool]

    applied = [r for r in results if r["action"] == "applied"]
    flagged = [r for r in results if r["action"] == "flagged"]
    summary = {
        "considered": len(pool),
        "applied": len(applied),
        "flagged": len(flagged),
        "paused_duplicate": len([r for r in results if r["action"] == "paused_duplicate"]),
        "skipped_access_blocked": len([r for r in results if r["action"] == "skipped_access_blocked"]),
        "no_candidate": len([r for r in results if r["action"] == "no_candidate"]),
    }
    if notify and (applied or flagged):
        summary["delivery"] = _send_report(applied, flagged)
    logger.info("run_source_repair: %s", summary)
    return summary
