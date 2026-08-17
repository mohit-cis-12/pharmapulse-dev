"""ClinicalTrials.gov v2 → competitive landscape + catalyst ingestion.

The existing ``crawler/clinicaltrials.py`` turns a bookmark search into article
candidates. This module instead reads the SAME public v2 API as *structured
pipeline truth*: for each tracked indication it pulls interventional studies and
upserts one ``LandscapeTrial`` row per study (asset, sponsor, phase, status,
dates). Future primary-completion dates also become ``trial_readout`` catalysts.

No key required; the API is JSON and never bot-blocked, so it runs fine from the
api/worker containers (same outbound path the ingestion crawler already uses).
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timezone

import httpx
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.catalyst_windows import derive_window, lifecycle_status, precision_from_ctgov
from app.models.intelligence import (
    Catalyst,
    LandscapeTrial,
    TrialInvestigator,
    TrialStatusHistory,
)
from app.moa import canonical_asset, classify_moa

logger = logging.getLogger(__name__)

_API = "https://clinicaltrials.gov/api/v2/studies"
_TIMEOUT = 30.0

# CT.gov condition query per tracked indication. Boolean OR over synonyms; the
# API expands medical synonyms automatically but we spell the key ones out.
INDICATION_QUERIES: dict[str, str] = {
    "MASH": "MASH OR NASH OR \"metabolic dysfunction-associated steatohepatitis\" OR "
            "\"nonalcoholic steatohepatitis\"",
    "AUD": "\"alcohol use disorder\" OR \"alcohol dependence\" OR \"alcohol abuse\"",
    "ALD": "\"alcoholic hepatitis\" OR \"alcohol-associated liver disease\" OR "
           "\"alcoholic liver disease\"",
}

_PHASE_RANK = {
    "EARLY_PHASE1": 1, "PHASE1": 1, "PHASE2": 2, "PHASE3": 3, "PHASE4": 4, "NA": 0,
}

# Intervention names we never treat as "the asset".
_NOT_AN_ASSET = re.compile(
    r"\b(placebo|control|standard of care|standard therapy|usual care|vehicle|"
    r"diet|exercise|calorie|lifestyle|saline|sham)\b",
    re.IGNORECASE,
)

# Dose / formulation / salt noise stripped so "Semaglutide 2.4 mg injection" and
# "Semaglutide Treatment" collapse to one asset ("semaglutide").
_DOSE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|µg|ug|g|ml|iu|units?|%)\b", re.IGNORECASE)
_FORMULATION = re.compile(
    r"\b(tablets?|capsules?|injection|inj|granules?|patch|oral|subcutaneous|"
    r"sc|iv|infusion|solution|pen injector|injector|treatment|film|sachet|"
    r"suspension|gel|once[- ]weekly|once[- ]daily|daily|weekly|low[- ]dose|"
    r"high[- ]dose|extended[- ]release|er|xr)\b",
    re.IGNORECASE,
)
_SALT = re.compile(
    r"\b(acetate|hydrochloride|hcl|sodium|sulfate|sulphate|mesylate|succinate|"
    r"fumarate|dihydrate|hemifumarate|maleate|citrate|tartrate)\b",
    re.IGNORECASE,
)


def _clean_asset(raw: str) -> tuple[str, str]:
    """Return ``(display, norm)`` for an intervention name.

    Strips dose/formulation/salt noise, then maps known code/brand names to their
    canonical generic so one drug isn't counted as several competitors.
    """
    s = re.sub(r"\([^)]*\)", " ", raw or "")  # drop parentheticals
    s = _DOSE.sub(" ", s)
    s = _FORMULATION.sub(" ", s)
    s = _SALT.sub(" ", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" -+,")
    cleaned = s.strip() or (raw or "").strip()
    display = canonical_asset(cleaned)  # collapse synonyms (MGL-3196 -> Resmetirom)
    return display, display.lower().strip()


def _parse_partial_date(struct: dict | None) -> tuple[date | None, str]:
    """Parse a CT.gov date struct ('2026-03-03' | '2026-03' | '2026') -> (date, precision)."""
    raw = (struct or {}).get("date") or ""
    raw = raw.strip()
    if not raw:
        return None, "month"
    for fmt, prec, pad in (("%Y-%m-%d", "day", raw), ("%Y-%m", "month", raw + "-01"),
                           ("%Y", "year", raw + "-01-01")):
        try:
            return datetime.strptime(pad, "%Y-%m-%d").date(), prec
        except ValueError:
            continue
    return None, "month"


def _lead_asset(interventions: list[dict]) -> str | None:
    """Pick the lead drug/biologic intervention name (skip placebo/control/SoC)."""
    drugs = [
        i.get("name", "").strip()
        for i in interventions
        if (i.get("type") or "").upper() in ("DRUG", "BIOLOGICAL", "GENETIC", "COMBINATION_PRODUCT")
        and i.get("name") and not _NOT_AN_ASSET.search(i.get("name", ""))
    ]
    if drugs:
        return drugs[0]
    # Fall back to any non-placebo intervention name.
    for i in interventions:
        name = (i.get("name") or "").strip()
        if name and not _NOT_AN_ASSET.search(name):
            return name
    return None


def _parse_study(study: dict, indication: str) -> dict | None:
    proto = study.get("protocolSection", {})
    ident = proto.get("identificationModule", {})
    status_mod = proto.get("statusModule", {})
    design = proto.get("designModule", {})
    arms = proto.get("armsInterventionsModule", {})
    sponsor_mod = proto.get("sponsorCollaboratorsModule", {})
    contacts_mod = proto.get("contactsLocationsModule", {}) or {}
    locations = contacts_mod.get("locations") or []
    officials = [
        {
            "name": (o.get("name") or "").strip(),
            "affiliation": (o.get("affiliation") or "").strip() or None,
            "role": (o.get("role") or "").strip() or None,
        }
        for o in (contacts_mod.get("overallOfficials") or [])
        if (o.get("name") or "").strip()
    ]

    nct = ident.get("nctId")
    if not nct:
        return None
    title = ident.get("briefTitle") or ident.get("officialTitle") or nct
    phases = design.get("phases") or []
    phase_rank = max((_PHASE_RANK.get(p, 0) for p in phases), default=0)
    raw_asset = _lead_asset(arms.get("interventions") or [])
    asset, asset_norm = _clean_asset(raw_asset) if raw_asset else (None, None)
    sponsor = (sponsor_mod.get("leadSponsor") or {}).get("name")
    # Keep the raw primary-completion struct: its date string carries the true
    # precision ('2026-03' vs '2026-03-15') and its type flag (ACTUAL/ESTIMATED)
    # drives catalyst confidence (S010 P033).
    pcd_struct = status_mod.get("primaryCompletionDateStruct") or {}
    pcd, _ = _parse_partial_date(pcd_struct)
    cd, _ = _parse_partial_date(status_mod.get("completionDateStruct"))
    sd, _ = _parse_partial_date(status_mod.get("startDateStruct"))
    enroll = (design.get("enrollmentInfo") or {}).get("count")

    return {
        "nct_id": nct,
        "indication": indication,
        "asset": asset,
        "asset_norm": asset_norm or None,
        "moa_class": classify_moa(asset, extra=title),
        "sponsor_raw": sponsor,
        "sponsor_norm": (sponsor or "").lower().strip() or None,
        "phase": "/".join(phases) if phases else None,
        "phase_rank": phase_rank,
        "status": status_mod.get("overallStatus"),
        "title": title,
        "start_date": sd,
        "primary_completion_date": pcd,
        "completion_date": cd,
        "enrollment": int(enroll) if isinstance(enroll, int) else None,
        "locations_count": len(locations) if locations else None,
        "url": f"https://clinicaltrials.gov/study/{nct}",
        "_investigators": officials,  # popped before the LandscapeTrial upsert
        "_pcd_struct": pcd_struct,  # popped before the LandscapeTrial upsert
    }


def fetch_landscape_studies(query: str | None, max_results: int = 200, *,
                            indication: str = "") -> list[dict]:
    """Fetch interventional Phase 1-4 studies for a CT.gov condition query (P1-C6).

    Takes the resolved query string (the caller resolves it via the registry
    accessor), so any enabled indication — not just the 3 built-ins — fetches."""
    query = (query or "").strip()
    if not query:
        return []
    out: list[dict] = []
    page_token: str | None = None
    while len(out) < max_results:
        params = {
            "query.cond": query,
            "filter.advanced": "AREA[StudyType]INTERVENTIONAL",
            "sort": "LastUpdatePostDate:desc",
            "pageSize": str(min(100, max_results - len(out))),
            "countTotal": "false",
        }
        if page_token:
            params["pageToken"] = page_token
        resp = httpx.get(_API, params=params, timeout=_TIMEOUT,
                         headers={"Accept": "application/json"})
        resp.raise_for_status()
        data = resp.json()
        studies = data.get("studies") or []
        for s in studies:
            parsed = _parse_study(s, (indication or "").upper())
            if parsed and parsed["phase_rank"] >= 1:  # keep Phase 1-4 only
                out.append(parsed)
        page_token = data.get("nextPageToken")
        if not page_token or not studies:
            break
    logger.info("ct.gov landscape: %s phased studies for %s", len(out), indication or query)
    return out


#: CT.gov accepts a comma-separated `filter.ids`; batch so a long analyst list stays inside a
#: sane URL length.
_ID_BATCH = 50


def fetch_studies_by_id(nct_ids, *, indication: str = "") -> list[dict]:
    """Fetch SPECIFIC studies by registry ID, bypassing every filter the query path applies.

    `fetch_landscape_studies` is a discovery tool: it asks a CONDITION query, keeps only
    interventional Phase 1-4 studies, and stops at ``max_results`` sorted by last-update. Each of
    those is right for discovery and wrong for a trial an analyst has explicitly named — measured
    on production 2026-08-17, **107 of 142 trials on the KRAS workbook existed in no landscape
    table at all**, and there are four independent ways to lose one:

    * it is OBSERVATIONAL, so ``AREA[StudyType]INTERVENTIONAL`` excludes it;
    * it has no phase — an expanded-access programme scores ``phase_rank`` 0, and the query path
      keeps only ``>= 1``. The Daraxonrasib (RMC-6236) row that reached the KRAS feed on
      2026-08-17 is exactly this: ``[AVAILABLE] Expanded Access Program``;
    * it sits outside the 200 most-recently-updated for that indication;
    * its condition text does not match the indication's ``ctgov_query``.

    **An analyst naming a trial is authoritative.** Whether it appears must not depend on whether
    a search happens to return it, so this path applies none of those filters — no phase floor, no
    study-type filter, no cap. Same parser, so the rows are identical in shape to the query path.
    """
    ids = [str(i).strip().upper() for i in (nct_ids or []) if str(i).strip()]
    if not ids:
        return []
    out: list[dict] = []
    for start in range(0, len(ids), _ID_BATCH):
        batch = ids[start:start + _ID_BATCH]
        resp = httpx.get(
            _API,
            params={"filter.ids": ",".join(batch), "pageSize": str(len(batch)),
                    "countTotal": "false"},
            timeout=_TIMEOUT, headers={"Accept": "application/json"},
        )
        resp.raise_for_status()
        for study in (resp.json().get("studies") or []):
            parsed = _parse_study(study, (indication or "").upper())
            if parsed:                      # deliberately NO phase_rank floor here
                out.append(parsed)
    logger.info("ct.gov by-id: %s of %s requested studies for %s",
                len(out), len(ids), indication or "(no indication)")
    return out


def sync_trial_ids(db: Session, indication: str, nct_ids, *,
                   propagate: bool = True) -> dict:
    """Upsert explicitly-tracked trials into the landscape, then PROPAGATE them.

    Propagation is not optional bookkeeping: ``landscape_trials`` is not what the API, the
    entitlements check or the scope gateway read — ``trial_indications`` is. A populated landscape
    with an empty propagation is a feed that shows zero trials after a sync that reported success,
    which is a failure this repo has already shipped once. `backfill_trial_indications` is reused
    rather than writing the plane directly because that write is plane-guarded
    (``assert_holds_plane`` refuses uncoordinated writers) and is idempotent via ON CONFLICT.

    Returns ``{"requested", "fetched", "missing", "propagated"}``. ``missing`` is reported, never
    swallowed: a registry ID that CT.gov does not return is either a typo in the workbook or a
    withdrawn record, and both are things a human needs to see.
    """
    ind = (indication or "").strip().upper()
    requested = [str(i).strip().upper() for i in (nct_ids or []) if str(i).strip()]
    rows = fetch_studies_by_id(requested, indication=ind)
    got = {r["nct_id"] for r in rows}

    # STRICTLY ADDITIVE. `_upsert_trial` setattr's every key, so re-syncing a trial the landscape
    # already holds would overwrite its `indication` — and `landscape_trials.indication` is a
    # single 1:1 column, so a trial sitting under KRAS_PDAC would be silently moved to KRAS and
    # off the child feed it belongs to. 35 of the KRAS workbook's 142 trials are in exactly that
    # position. Existing rows are therefore left completely alone and reported, not rewritten:
    # this path exists to add what is MISSING, never to relabel what an earlier sync classified.
    existing = {
        r[0] for r in db.execute(
            select(LandscapeTrial.nct_id).where(LandscapeTrial.nct_id.in_(list(got) or [""]))
        ).all()
    } if got else set()

    added = 0
    for row in rows:
        row.pop("_investigators", None)
        row.pop("_pcd_struct", None)
        if row["nct_id"] in existing:
            continue
        _upsert_trial(db, row)
        added += 1
    db.commit()

    propagated = 0
    if propagate and added:
        from app.backfill import backfill_trial_indications
        propagated = (backfill_trial_indications(db) or {}).get("rows", 0)

    return {"requested": len(requested), "fetched": len(rows), "added": added,
            "already_present": sorted(existing), "missing": sorted(set(requested) - got),
            "propagated": propagated}


def _upsert_trial(db: Session, row: dict) -> LandscapeTrial:
    existing = db.execute(
        select(LandscapeTrial).where(LandscapeTrial.nct_id == row["nct_id"])
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    new_status = row.get("status")
    # Record a status-history snapshot on first sight or when status/phase changes
    # (Plan.txt A10 — the snapshot diff that powers true status-change signals).
    changed = (
        existing is None
        or existing.status != new_status
        or existing.phase_rank != row.get("phase_rank")
    )
    if existing is None:
        existing = LandscapeTrial(**row, last_synced_at=now)
        db.add(existing)
    else:
        for k, v in row.items():
            setattr(existing, k, v)
        existing.last_synced_at = now
    if changed:
        db.add(TrialStatusHistory(
            nct_id=row["nct_id"],
            asset=row.get("asset"),
            indication=row.get("indication"),
            status=new_status,
            phase_rank=row.get("phase_rank"),
        ))
    return existing


def _readout_catalyst_from_trial(row: dict, pcd_struct: dict | None = None) -> dict | None:
    """A future primary-completion date becomes a 'trial_readout' catalyst.

    Precision comes from the CT.gov date string ('2026-03' → month), confidence
    from its ACTUAL/ESTIMATED type flag, and the readout window from the
    precision — so a month-precise estimate renders as a band, not a fake day.
    """
    pcd = row.get("primary_completion_date")
    if not pcd or pcd < date.today():
        return None
    precision, confidence = precision_from_ctgov(
        (pcd_struct or {}).get("date") or "", (pcd_struct or {}).get("type")
    )
    window_start, window_end = derive_window(pcd, precision)
    asset = row.get("asset") or "investigational agent"
    sponsor = row.get("sponsor_raw") or "Unknown sponsor"
    phase = row.get("phase") or ""
    return {
        "event_date": pcd,
        "date_precision": precision,
        "catalyst_type": "trial_readout",
        "title": f"{asset} {phase} primary completion — {sponsor}".strip(),
        "company": sponsor,
        "asset": asset,
        "indication": row.get("indication"),
        "nct_id": row.get("nct_id"),
        "url": row.get("url"),
        "source": "ct_gov",
        "confidence": confidence,
        "window_start": window_start,
        "window_end": window_end,
        "dedup_key": f"ctgov:{row['nct_id']}:pcd",
    }


# A primary-completion date pushed at least this many days later counts as a
# slip (S011 P033 lifecycle); smaller wobbles are normal CT.gov record noise.
_SLIP_DAYS = 14


def _upsert_catalyst(db: Session, row: dict) -> None:
    today = date.today()
    existing = db.execute(
        select(Catalyst).where(Catalyst.dedup_key == row["dedup_key"])
    ).scalar_one_or_none()
    if existing is None:
        cat = Catalyst(**row)
        cat.status = lifecycle_status(today, row.get("window_end") or row["event_date"], "scheduled")
        db.add(cat)
        return
    # Slip detection BEFORE the field copy: compare the stored date with the
    # newly synced one. Pushed >= 14 days later → 'slipped' + keep the old date;
    # pulled >= 14 days earlier → record the old date but keep the status.
    old_date, new_date = existing.event_date, row["event_date"]
    if old_date and new_date:
        delta_days = (new_date - old_date).days
        if delta_days >= _SLIP_DAYS:
            existing.status = "slipped"
            existing.prev_event_date = old_date
        elif delta_days <= -_SLIP_DAYS:
            existing.prev_event_date = old_date
    for k, v in row.items():
        if k != "dedup_key":
            setattr(existing, k, v)
    existing.status = lifecycle_status(
        today, existing.window_end or existing.event_date, existing.status or "scheduled"
    )


def _store_investigators(db: Session, nct_id: str, indication: str, officials: list[dict]) -> None:
    """Replace a trial's investigator rows (delete-then-insert; idempotent)."""
    db.execute(
        TrialInvestigator.__table__.delete().where(TrialInvestigator.nct_id == nct_id)
    )
    for o in officials:
        name = o.get("name")
        if not name:
            continue
        db.add(TrialInvestigator(
            nct_id=nct_id,
            name=name[:512],
            name_norm=name.lower().strip()[:512],
            affiliation=(o.get("affiliation") or None),
            role=(o.get("role") or None),
            indication=indication,
        ))


def sync_indication(db: Session, indication: str, max_results: int = 200) -> dict:
    """Sync one indication's landscape trials + derived readout catalysts.

    Returns ``{"trials": n, "catalysts": m}``. Commits inside.
    """
    from app import indications
    rows = fetch_landscape_studies(indications.ctgov_query_for(db, indication),
                                   max_results=max_results, indication=indication)
    cat_count = 0
    for row in rows:
        officials = row.pop("_investigators", [])
        pcd_struct = row.pop("_pcd_struct", None)
        _upsert_trial(db, row)
        try:
            # Savepoint so a missing investigators table can't poison the txn.
            with db.begin_nested():
                _store_investigators(db, row["nct_id"], row["indication"], officials)
        except Exception:  # noqa: BLE001 - investigators table may not exist yet
            pass
        cat = _readout_catalyst_from_trial(row, pcd_struct)
        if cat:
            _upsert_catalyst(db, cat)
            cat_count += 1
    db.commit()
    # P1-C9: stamp per-indication sync freshness so a stale/failed sync is visible at the registry
    # level (never silent). Sync health lives in last_synced_at (the F8 freshness-SLA reads it) — it is
    # DECOUPLED from onboarding_status, which belongs solely to the P5 onboarding lifecycle machine
    # (draft→…→live). A scheduled sync must never overwrite a live indication's lifecycle state.
    try:
        db.execute(text("UPDATE therapy_areas SET last_synced_at = now() WHERE key = :k"),
                   {"k": indication.upper()})
        db.commit()
    except Exception:  # noqa: BLE001 — freshness stamp must never break the sync
        db.rollback()
    return {"trials": len(rows), "catalysts": cat_count}


def resolve_indication_queries(db: Session) -> dict[str, str]:
    """Merge the configurable therapy-area registry (B14) over the built-in map.

    Enabled ``TherapyArea`` rows with a CT.gov query drive the sync; the hardcoded
    ``INDICATION_QUERIES`` remain the fallback for the seeded defaults. Falls back
    entirely to the hardcoded map if the registry table doesn't exist yet.
    """
    # P1-C6: delegate to the single cached registry accessor. The per-key fallback
    # to INDICATION_QUERIES now lives inside app.indications (one fallback home), so
    # this is just the cached read; the literal here is seed/fallback only.
    from app import indications
    return indications.ctgov_queries(db)


def _resolution_pass(db: Session) -> dict:
    """Slice 2.1 (D10 P068/P069): resolve the landscape's strings to canonical IDs.

    * every distinct ``sponsor_norm`` → resolve as a 'company' entity,
    * every distinct ``asset_norm``   → resolve as an 'asset' entity,
    * every trial → get-or-create a 'trial' entity named by its NCT id plus an
      ``NCT`` symbology row (the cross-source fast path).

    Everything is idempotent (exact name_norm fast path / get-or-create), so
    re-running on every sync is cheap. Commits inside; the caller guards with
    try/except + rollback so resolution can never break the trial sync.
    """
    from app.resolution import ensure_symbology, get_or_create_entity
    from app.resolution import resolve as resolve_entity

    stats = {"companies": 0, "assets": 0, "trials": 0, "queued": 0}

    for column, entity_type, key in (
        (LandscapeTrial.sponsor_norm, "company", "companies"),
        (LandscapeTrial.asset_norm, "asset", "assets"),
    ):
        values = db.execute(
            select(column).where(column.isnot(None)).distinct()
        ).scalars().all()
        for value in values:
            if not (value or "").strip():
                continue
            result = resolve_entity(db, value, entity_type)
            stats[key] += 1
            if result["method"] == "provisional":
                stats["queued"] += 1

    nct_ids = db.execute(
        select(LandscapeTrial.nct_id).where(LandscapeTrial.nct_id.isnot(None)).distinct()
    ).scalars().all()
    for nct in nct_ids:
        ent = get_or_create_entity(db, nct, "trial")
        ensure_symbology(
            db, ent.id, "NCT", nct.upper(), confidence=1.0, source="ct_gov"
        )
        stats["trials"] += 1

    db.commit()
    return stats


def run_global_passes(db: Session, results: dict | None = None) -> dict:
    """P4-B3 — the 4 GLOBAL-ONCE passes that run exactly ONCE per sync cycle, AFTER the per-indication
    fan-in: canonical-entity resolution (2.1) + trial→entity graph & competes_with (2.2), catalyst-
    impact scoring (3.3), and the investigator/KOL projection refresh (3.4). These scan the WHOLE
    landscape (not one indication), so running them per-indication would be 3,000× redundant — this is
    the sync cost guardrail. Each is best-effort (a missing table/column must never break the cycle).
    Called by ``sync_all`` today and by the chord's ``finalize_sync`` (B1) when the chord is on.
    ``results`` (the per-indication group results) is accepted for signature parity; the passes are
    corpus-wide and don't consume it."""
    out: dict = {}
    try:
        out["entity_resolution"] = _resolution_pass(db)
        from app.trial_graph import build_trial_graph, infer_competes_with

        graph_summary = build_trial_graph(db)
        graph_summary["competes_with"] = infer_competes_with(db)
        out["trial_graph"] = graph_summary
    except Exception as exc:  # noqa: BLE001 — resolution/graph may not be provisioned yet
        logger.warning("resolution/graph pass failed (sync unaffected): %s", exc)
        db.rollback()
    try:
        from app.catalyst_impact import recompute_all

        out["catalyst_impact"] = {"recomputed": recompute_all(db)}
    except Exception as exc:  # noqa: BLE001 — impact column may not be provisioned yet
        logger.warning("catalyst impact pass failed (sync unaffected): %s", exc)
        db.rollback()
    try:
        from app.investigator_profiles import refresh_investigator_profiles

        out["investigator_profiles"] = {"refreshed": refresh_investigator_profiles(db)}
    except Exception as exc:  # noqa: BLE001 — projection table may not be provisioned yet
        logger.warning("investigator profile refresh failed (sync unaffected): %s", exc)
        db.rollback()
    return out


def sync_all(db: Session, max_results: int = 200) -> dict:
    """Sync every configured therapy area serially, then run the global-once passes. Returns
    per-indication counts. (The parallel chord path — P4-B1 — calls ``sync_indication`` per task and
    ``run_global_passes`` once in finalize; this serial path stays as the flag-off default + fallback.)"""
    out: dict[str, dict] = {}
    for ind in resolve_indication_queries(db):
        try:
            out[ind] = sync_indication(db, ind, max_results=max_results)
        except Exception as exc:  # noqa: BLE001
            logger.warning("landscape sync failed for %s: %s", ind, exc)
            out[ind] = {"error": str(exc)}
            # A failure is visible without silence — last_synced_at goes stale (the F8 freshness-SLA
            # flags it), plus this return + the warning log. We do NOT stamp onboarding_status: that is
            # the lifecycle machine's column, and a transient sync error must never knock a live
            # indication out of 'live'. One indication's failure never breaks the batch of the other 2,999.
            db.rollback()
    out.update(run_global_passes(db))
    return out
