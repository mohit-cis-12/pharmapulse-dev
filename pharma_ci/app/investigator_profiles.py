"""Investigator/KOL projection — slice 3.4 (P020-S001 / P027-S001 / P074-S001).

The screening engine (P017-S001) runs over a single table, but investigators
only exist as per-trial ``trial_investigators`` rows. This module materializes
the per-person aggregate the KOL screener and the investigator page read:
``investigator_profiles`` — one row per distinct ``name_norm`` carrying trial
involvement (count / max phase / indications / sponsors / recency, joined from
``landscape_trials``) plus **degree centrality** (P074-S001 MVP): the share of
all other investigators this person has shared a trial with (distinct
co-investigators via shared NCTs / (N - 1), so it's 0..1 and comparable
across refreshes).

CT.gov-PI-only by product decision: the projection is built purely from
ClinicalTrials.gov overall officials — no publications gate.

``refresh_investigator_profiles`` is a full rebuild: upsert by ``name_norm``,
stale rows deleted — idempotent, so it runs on every landscape sync (guarded)
and behind POST /investigators/refresh. Commits on success; callers guard with
try/except + rollback (same contract as the sync's resolution pass).
"""
from __future__ import annotations

import logging
from collections import Counter

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import membership
from app.models.intelligence import InvestigatorProfile, LandscapeTrial, TrialInvestigator

logger = logging.getLogger(__name__)

_NAME_NORM_MAX = 255  # investigator_profiles.name_norm width
_SPONSOR_CAP = 10


def refresh_investigator_profiles(db: Session) -> int:
    """Rebuild ``investigator_profiles`` from ``trial_investigators``.

    Returns the number of live profile rows after the refresh. Per-person
    facts and the co-investigator sets are accumulated in one pass over the
    investigator rows; overall officials are 1-3 people per trial, so the
    per-trial pairwise fan-out stays linear in practice.
    """
    inv_rows = db.execute(select(TrialInvestigator)).scalars().all()

    groups: dict[str, dict] = {}            # name_norm → raw facts
    members_by_nct: dict[str, set[str]] = {}  # nct → investigator name_norms
    for r in inv_rows:
        key = (r.name_norm or "").strip()[:_NAME_NORM_MAX]
        nct = (r.nct_id or "").strip().upper()
        if not key or not nct:
            continue
        g = groups.setdefault(
            key, {"names": Counter(), "affiliations": Counter(), "ncts": set()}
        )
        if r.name:
            g["names"][r.name.strip()] += 1
        if r.affiliation:
            g["affiliations"][r.affiliation.strip()] += 1
        g["ncts"].add(nct)
        members_by_nct.setdefault(nct, set()).add(key)

    # Trial facts the profile aggregates over: phase / indication / sponsor / start.
    trial_facts = {
        (nct or "").strip().upper(): (phase_rank, indication, sponsor, start)
        for nct, phase_rank, indication, sponsor, start in db.execute(
            select(
                LandscapeTrial.nct_id,
                LandscapeTrial.phase_rank,
                LandscapeTrial.indication,
                LandscapeTrial.sponsor_norm,
                LandscapeTrial.start_date,
            )
        ).all()
        if nct
    }

    # Retire-1:1 (r9-X4): an investigator's indications DERIVE from the AUTHORITATIVE
    # trial_indications plane via the trial→investigator link (their NCTs), not the
    # LandscapeTrial.indication scalar — batched once. Behavior-preserving today (seeded 1:1);
    # once a trial joins >1 indication, the KOL's indication coverage reflects all of them.
    _trial_inds = membership.indications_for_trials_bulk(db, list(trial_facts.keys()))

    # Degree centrality (P074-S001 MVP): distinct co-investigators via shared
    # trials, normalized by (N - 1) so the score is 0..1.
    neighbors: dict[str, set[str]] = {k: set() for k in groups}
    for members in members_by_nct.values():
        if len(members) < 2:
            continue
        for m in members:
            neighbors[m].update(members)
    denom = max(1, len(groups) - 1)

    existing = {
        p.name_norm: p for p in db.execute(select(InvestigatorProfile)).scalars().all()
    }
    for key, g in groups.items():
        facts = [trial_facts[n] for n in g["ncts"] if n in trial_facts]
        phase_ranks = [f[0] for f in facts if f[0]]
        # indications from the trial_indications plane (r9-X4), scalar fallback per trial.
        indications = sorted({
            i for n in g["ncts"]
            for i in (_trial_inds.get(n) or ([trial_facts[n][1]] if n in trial_facts and trial_facts[n][1] else []))
        })
        sponsors = sorted({f[2] for f in facts if f[2]})[:_SPONSOR_CAP]
        starts = [f[3] for f in facts if f[3]]
        row = existing.get(key)
        if row is None:
            row = InvestigatorProfile(name_norm=key)
            db.add(row)
        row.display_name = (g["names"].most_common(1)[0][0] if g["names"] else key)[:512]
        row.affiliation = (
            g["affiliations"].most_common(1)[0][0][:512] if g["affiliations"] else None
        )
        row.trial_count = len(g["ncts"])
        row.max_phase_rank = max(phase_ranks) if phase_ranks else None
        row.indications = indications or None
        row.sponsors = sponsors or None
        row.last_trial_start = max(starts) if starts else None
        row.centrality = round(len(neighbors[key] - {key}) / denom, 6)

    stale = set(existing) - set(groups)
    if stale:
        db.execute(
            delete(InvestigatorProfile).where(InvestigatorProfile.name_norm.in_(stale))
        )

    db.commit()
    if stale:
        logger.info("investigator profiles: %d stale rows removed", len(stale))
    return len(groups)
