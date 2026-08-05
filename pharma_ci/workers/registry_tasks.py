"""Celery task for multi-registry trial coverage (slice 4.1 — D11 P075-S001 MVP).

``sync_registries`` runs the EU CTIS + WHO ICTRP adapters for every enabled
therapy area, upserts one ``TrialRegistryRef`` per ``(registry, registry_id)``
(idempotent), and does the MVP's **conservative cross-ref linking**: a registry
record whose secondary ids include an ``NCT`` number that matches an existing
``landscape_trials.nct_id`` is linked (``linked=True``, ``nct_id`` set). No
similarity merging, no writes to ``landscape_trials`` — registry-only records can
never inflate a landscape / screener count.

Per the registry resilience contract the adapters degrade to ``[]`` on any
failure, so this task (and ``POST /registries/sync``) never 500s; the per-adapter
``ok`` / ``error`` ride along in the result.

Scheduled weekly (Tue 05:50 UTC) from ``workers.celery_app``; also callable
on-demand via ``POST /registries/sync`` (admin), which reuses ``run_registry_sync``
with the request's session.
"""
from __future__ import annotations

import logging

from workers.celery_app import celery_app

logger = logging.getLogger(__name__)

# Per-area cap per registry — keeps the weekly sweep bounded and polite.
_LIMIT_PER_AREA = 100

# (registry key, adapter module attribute) — extend here as registries land.
_ADAPTERS = ("ctis", "ictrp")


# Explicit registry search term per indication key.
#
# The fallback below returns the KEY when ``ct_gov_query`` is boolean, on the assumption
# that a key is "a great free-text term". That holds for MASH. It does not hold for a key
# that is an internal identifier rather than a disease word: ``BC_HRP`` matches nothing in
# CTIS or ICTRP and has been returning zero EU records in production. ``AUD`` and ``ALD``
# are worse than nothing — they match as accidental substrings and as unrelated diseases
# (ALD is also adrenoleukodystrophy), so the sweep returns noise it then cross-references.
#
# A ``None`` value means SKIP this area entirely: better no sweep than a meaningless one.
# The three KRAS children are skipped deliberately — a tumour-name sweep would return
# thousands of non-KRAS trials, and their KRAS-relevant trials are already reached through
# the parent's ``KRAS`` sweep.
_REGISTRY_SEARCH_TEXT: dict[str, str | None] = {
    "MASH": "steatohepatitis",     # broader than "MASH", still unambiguous
    "AUD": "alcohol use disorder",
    "ALD": "alcoholic hepatitis",
    "BC_HRP": "breast cancer",
    "KRAS": "KRAS",
    "KRAS_PDAC": None,
    "KRAS_NSCLC": None,
    "KRAS_CRC": None,
}


def _registry_search_text(key: str, ct_gov_query: str | None) -> str | None:
    """Free-text search term for the registries, or ``None`` to skip the area.

    Resolution order: the explicit map above, then a plain (non-boolean) ``ct_gov_query``,
    then the key itself. The final fallback is retained for a newly onboarded area that has
    no map entry yet, but an identifier-shaped key is refused rather than sent — an
    underscored key is never a real search term, and sending one costs a request per
    registry per week to guarantee zero results.

    NOTE: CTIS is searched with ``containAll``. Do not switch to another criteria key
    without verifying it exists — an unrecognised key is ignored silently and the API
    returns the ENTIRE corpus (measured: a bogus key returned 12,156 records).
    """
    if key in _REGISTRY_SEARCH_TEXT:
        return _REGISTRY_SEARCH_TEXT[key]
    q = (ct_gov_query or "").strip()
    if q and not any(tok in q for tok in (" OR ", " AND ", '"', "(")):
        return q
    if "_" in key:
        logger.warning(
            "registry sweep: no search text for %s and the key is not a usable free-text "
            "term — skipping. Add an entry to _REGISTRY_SEARCH_TEXT.", key,
        )
        return None
    return key


def _enabled_areas(db) -> list[tuple[str, str]]:
    """Enabled therapy areas as ``(key, search_text)`` via the single cached registry
    accessor (P1-C6) — the per-key query fallback lives inside app.indications, so the
    parallel SELECT + built-in-map fallback this used to carry are gone.

    Areas resolving to no usable search text are omitted, not swept."""
    from app import indications

    out: list[tuple[str, str]] = []
    for k in indications.get_enabled_keys(db):
        text = _registry_search_text(k, indications.ctgov_query_for(db, k))
        if text:
            out.append((k, text))
    return out


def _known_nct_ids(db) -> set[str]:
    """Every tracked ``landscape_trials.nct_id`` (upper-cased) — the cross-ref set."""
    from sqlalchemy import select

    from app.models.intelligence import LandscapeTrial

    rows = db.execute(
        select(LandscapeTrial.nct_id).where(LandscapeTrial.nct_id.isnot(None))
    ).scalars().all()
    return {n.upper() for n in rows if n}


def _upsert_ref(db, registry: str, indication: str, rec: dict, known_ncts: set[str]) -> str:
    """Idempotent upsert of one normalized record. Returns 'linked' | 'unlinked'.

    Cross-ref link: if any secondary id matches a tracked NCT, set linked +
    nct_id. Conservative: only an explicit NCT match links — never similarity.
    """
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.models.registry_refs import TrialRegistryRef

    registry_id = (rec.get("registry_id") or "").strip()[:64]
    if not registry_id:
        return "unlinked"

    matched_nct = next(
        (s.upper() for s in (rec.get("secondary_ids") or []) if s.upper() in known_ncts),
        None,
    )
    now = datetime.now(timezone.utc)
    existing = db.execute(
        select(TrialRegistryRef).where(
            TrialRegistryRef.registry == registry,
            TrialRegistryRef.registry_id == registry_id,
        )
    ).scalar_one_or_none()

    values = {
        "title": (rec.get("title") or None),
        "status": (rec.get("status") or None),
        "sponsor": ((rec.get("sponsor") or "")[:512] or None),
        "indication": indication,
        "raw": rec.get("raw") or None,
        "fetched_at": now,
    }
    if existing is None:
        existing = TrialRegistryRef(
            registry=registry, registry_id=registry_id, **values
        )
        db.add(existing)
    else:
        for k, v in values.items():
            setattr(existing, k, v)
    # Linking is sticky: once linked, keep it; a new NCT match (re)links.
    if matched_nct:
        existing.nct_id = matched_nct
        existing.linked = True
    return "linked" if existing.linked else "unlinked"


def run_registry_sync(db) -> dict:
    """Sync all enabled areas across both registries. Never raises.

    Returns ``{ok, areas, by_registry: {ctis: {fetched, upserted, linked, ok,
    error?}, ictrp: {...}}}``. Commits inside.
    """
    from importlib import import_module

    areas = _enabled_areas(db)
    known_ncts = _known_nct_ids(db)

    by_registry: dict[str, dict] = {
        r: {"fetched": 0, "upserted": 0, "linked": 0, "ok": True} for r in _ADAPTERS
    }

    for registry in _ADAPTERS:
        adapter = import_module(f"workers.registries.{registry}")
        agg = by_registry[registry]
        for key, search_text in areas:
            try:
                records = adapter.fetch(search_text, limit=_LIMIT_PER_AREA)
            except Exception as exc:  # noqa: BLE001 — adapters shouldn't raise, but guard
                logger.warning("registry sync: %s.fetch(%r) raised: %s", registry, key, exc)
                agg["ok"] = False
                agg["error"] = str(exc)[:300]
                db.rollback()
                continue
            agg["fetched"] += len(records)
            for rec in records:
                try:
                    with db.begin_nested():
                        outcome = _upsert_ref(db, registry, key, rec, known_ncts)
                    agg["upserted"] += 1
                    if outcome == "linked":
                        agg["linked"] += 1
                except Exception as exc:  # noqa: BLE001 — one bad row mustn't kill the sweep
                    logger.warning(
                        "registry sync: upsert failed (%s %s): %s",
                        registry, rec.get("registry_id"), exc,
                    )
    db.commit()
    result = {
        "ok": True,
        "areas": [k for k, _ in areas],
        "by_registry": by_registry,
    }
    logger.info("sync_registries done: %s", result)
    return result


@celery_app.task(name="workers.registry_tasks.sync_registries")
def sync_registries() -> dict:
    """Weekly multi-registry coverage sync (P075-S001 MVP)."""
    try:
        from app.database import SessionLocal

        with SessionLocal() as db:
            return run_registry_sync(db)
    except Exception as exc:  # noqa: BLE001 — the beat must survive anything
        logger.warning("sync_registries: task failed: %s", exc)
        return {"ok": False, "error": str(exc)[:500]}
