"""Landscape API — the living competitive pipeline model (Tier-2 B1).

Aggregates ``landscape_trials`` (synced from ClinicalTrials.gov) into:

* ``GET  /landscape/assets``  — assets keyed by drug, with developer(s), MoA,
  max phase, status mix, trial count, nearest readout and corpus mentions.
* ``GET  /landscape/matrix``  — a Phase × Mechanism count grid of distinct assets.
* ``POST /landscape/sync``    — refresh from CT.gov (admin only).

Read endpoints are open to any signed-in user; the sync mutates and is admin-gated.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import any_, func, or_, select
from sqlalchemy.orm import Session

from app import membership
from app.clinicaltrials_landscape import sync_all
from app.database import get_db
from app.dependencies import get_current_user, require_admin, require_section
from app.entitlements import ALL, get_visible_indications, scope_trials
from app.models.article import ArticleEntity, EntityType
from app.models.enrichment import ArticleAIAnalysis
from app.models.intelligence import LandscapeTrial, TrialInvestigator, TrialStatusHistory
from app.moa import MOA_OTHER, MOA_ORDER
from app.ontology import descendants, normalize
from app.sponsor_class import ACADEMIC, is_industry_sponsor

router = APIRouter(prefix="/landscape", tags=["landscape"], dependencies=[Depends(require_section("intelligence"))])

_PHASE_LABEL = {1: "Phase 1", 2: "Phase 2", 3: "Phase 3", 4: "Phase 4"}
# A program in one of these states is a high-value CI signal — a competitor has
# stalled. Surfaced explicitly so it isn't buried in the raw status list.
_TERMINAL = {"TERMINATED", "WITHDRAWN", "SUSPENDED"}

# Sponsor classification now lives in app.sponsor_class (was duplicated here and
# in app/signals.py). `_ACADEMIC` and `_is_industry` are kept as local aliases so
# existing call sites are unchanged.
_ACADEMIC = ACADEMIC
_is_industry = is_industry_sponsor


def _corpus_counts(db: Session, keys: set[str] | None = None) -> dict[str, int]:
    """``{normalized_value_lower: distinct_article_count}`` for product+molecule entities.

    When ``keys`` (a set of indication keys) is given, only articles whose
    CONTENT-resolved indication matches are counted — the S012 correctness gate:
    prefer ``content_indications`` when classified (incl. ``[]`` = off-topic →
    counts for nothing), falling back to the feed-stamped ``indications`` only when
    NULL. This stops a T2D/obesity item that merely arrived on the MASH feed from
    inflating an asset's MASH buzz. ``keys is None`` keeps the original global,
    cross-indication count (the ALL scope).
    """
    if keys is not None and not keys:
        return {}   # explicitly-empty scope → no corpus (never fall through to global)
    cnt = func.count(func.distinct(ArticleEntity.article_id))
    stmt = (
        select(ArticleEntity.normalized_value, cnt)
        .where(ArticleEntity.entity_type.in_([EntityType.product, EntityType.molecule]))
        .where(ArticleEntity.normalized_value.isnot(None))
    )
    if keys:
        # About-ness (S012): count an article toward a key only if the CONTENT scan classified it
        # for that key (article_feeds.is_content), NOT merely because it SURFACED in that feed.
        # Pre-expansion this equals the old coalesce(content_indications, indications) overlap
        # (entity-bearing articles are all enriched -> classified, so the feed-stamped fallback was
        # dead), so it is BEHAVIOR-NEUTRAL today; post-expansion it EXCLUDES surfacing-only mentions
        # so an off-topic item that merely arrived on the MASH feed can't inflate an asset's MASH buzz.
        stmt = stmt.where(
            ArticleEntity.article_id.in_(membership.content_member_subquery(sorted(keys)))
        )
    rows = db.execute(stmt.group_by(ArticleEntity.normalized_value)).all()
    return {(r[0] or "").lower().strip(): r[1] for r in rows}


def _match_corpus(asset: str, corpus: dict[str, int]) -> int:
    """Best-effort corpus mention count for an asset (exact then substring)."""
    a = (asset or "").lower().strip()
    if not a:
        return 0
    if a in corpus:
        return corpus[a]
    # substring either direction — "resmetirom" vs "resmetirom (rezdiffra)".
    total = 0
    for name, c in corpus.items():
        if name and (name in a or a in name):
            total = max(total, c)
    return total


def _build_assets(
    db: Session, indication: str | None, *, indication_keys: set[str] | None = None,
    visible=ALL,
) -> list[dict]:
    """Aggregate landscape_trials into ranked, CI-scored asset rows.

    ``indication_keys`` (set) is the ontology roll-up scope: when given, trials in
    any of those indications are unioned (the single ``indication`` arg is ignored
    for trial selection). When ``None`` the original single-indication path runs.
    Corpus mentions are scoped to the same indication(s) via the content-resolved
    gate (``_corpus_counts``); the unscoped (ALL) path stays global.

    Tenant scope (mechanism #1): ``visible`` (set | ALL) further restricts trials AND
    the corpus-mention scope to the caller's entitled indications, so every endpoint
    routed through this helper (assets, matrix, cell, whitespace, compare) inherits
    scoping. No-op for ALL. Because trials are row-filtered to entitled indications,
    each asset's ``indications`` field is already entitled-only.
    """
    # P2 "retire the 1:1": select trials by the AUTHORITATIVE trial_indications membership
    # plane, not the LandscapeTrial.indication scalar (behavior-preserving today — seeded 1:1,
    # gate-proven; a trial can be a member of >1 indication once routing populates the plane).
    conds = [LandscapeTrial.asset_norm.isnot(None)]
    if indication_keys is not None:
        conds.append(LandscapeTrial.nct_id.in_(membership.trial_nct_subquery_for(sorted(indication_keys))))
    elif indication:
        conds.append(LandscapeTrial.nct_id.in_(membership.trial_nct_subquery_for([indication.upper()])))
    trials = db.execute(
        scope_trials(select(LandscapeTrial).where(*conds), visible)
    ).scalars().all()
    corpus_keys = (
        indication_keys if indication_keys is not None
        else ({indication.upper()} if indication else None)
    )
    if visible is not ALL:
        # Intersect the corpus scope with the entitlement (empty → no corpus, handled
        # by _corpus_counts; never falls through to the global count).
        corpus_keys = (set(corpus_keys) & set(visible)) if corpus_keys else set(visible)
    corpus = _corpus_counts(db, corpus_keys)
    today = date.today()
    # Retire-1:1 DISPLAY (r9-X3): the asset's indications come from the AUTHORITATIVE
    # trial_indications plane (batched), not the LandscapeTrial.indication scalar — behavior-
    # preserving today (seeded 1:1), multi-indication-correct once a trial joins >1 indication.
    _trial_inds = membership.indications_for_trials_bulk(db, [t.nct_id for t in trials])

    grouped: dict[str, list[LandscapeTrial]] = defaultdict(list)
    for t in trials:
        grouped[t.asset_norm].append(t)

    assets = []
    for _norm, ts in grouped.items():
        names = [t.asset for t in ts if t.asset]
        display = max(set(names), key=names.count) if names else _norm
        # Industry sponsors first so the lead_sponsor isn't an academic site.
        sponsors = sorted({t.sponsor_raw for t in ts if t.sponsor_raw},
                          key=lambda s: (_ACADEMIC.search(s or "") is not None, s))
        moa = next((t.moa_class for t in ts if t.moa_class and t.moa_class != MOA_OTHER),
                   MOA_OTHER)
        max_rank = max((t.phase_rank or 0) for t in ts)
        statuses = sorted({t.status for t in ts if t.status})
        # A single, director-readable status for the asset. "Halted" (a terminated/
        # withdrawn/suspended trial) is the signal that matters most, so it wins.
        status_set = {(t.status or "").upper() for t in ts}
        recruiting = "RECRUITING" in status_set
        has_terminated = bool(status_set & _TERMINAL)
        if has_terminated:
            status_summary = "Halted"
        elif recruiting:
            status_summary = "Recruiting"
        elif {"ACTIVE_NOT_RECRUITING", "ENROLLING_BY_INVITATION"} & status_set:
            status_summary = "Active"
        elif "COMPLETED" in status_set:
            status_summary = "Completed"
        elif "NOT_YET_RECRUITING" in status_set:
            status_summary = "Planned"
        else:
            status_summary = statuses[0].replace("_", " ").title() if statuses else "—"
        indications = sorted({
            i for t in ts
            for i in (_trial_inds.get(t.nct_id) or ([t.indication] if t.indication else []))
        })
        future = [t.primary_completion_date for t in ts
                  if t.primary_completion_date and t.primary_completion_date >= today]
        nearest = min(future).isoformat() if future else None
        mentions = _match_corpus(display, corpus)
        industry = _is_industry(sponsors)
        known_moa = moa != MOA_OTHER
        # CI relevance: a known mechanism, an industry sponsor, news buzz and late
        # phase all push an asset up. This floats the real competitive set
        # (Resmetirom, Efruxifermin, Lanifibranor…) above academic repurposing.
        ci_score = round(
            (2.5 if known_moa else 0) + (2.0 if industry else 0)
            + min(mentions, 20) * 0.3 + max_rank * 0.6, 2)
        assets.append({
            "asset": display,
            "moa_class": moa,
            "sponsors": sponsors,
            "lead_sponsor": sponsors[0] if sponsors else None,
            "is_industry": industry,
            "max_phase": _PHASE_LABEL.get(max_rank, "—"),
            "max_phase_rank": max_rank,
            "statuses": statuses,
            "is_recruiting": recruiting,
            "has_terminated": has_terminated,
            "status_summary": status_summary,
            "trial_count": len(ts),
            "indications": indications,
            "nearest_readout": nearest,
            "nct_ids": [t.nct_id for t in ts][:12],
            "corpus_mentions": mentions,
            "ci_score": ci_score,
            "competitive": known_moa or industry or mentions > 0,
        })
    assets.sort(key=lambda a: (a["ci_score"], a["max_phase_rank"], a["trial_count"]),
                reverse=True)
    return assets


@router.get("/assets")
def landscape_assets(
    indication: str | None = Query(default=None, description="Indication key; omit for all"),
    focus: str = Query(default="competitive", pattern="^(competitive|all)$"),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Assets in the pipeline, grouped by drug, ranked by CI relevance.

    ``focus=competitive`` (default) hides investigator-initiated / repurposing
    noise (no known MoA, academic sponsor, no news coverage). ``focus=all``
    returns every interventional asset. Tenant-scoped via _build_assets (no-op for ALL).
    """
    all_assets = _build_assets(db, indication, visible=visible)
    shown = [a for a in all_assets if a["competitive"]] if focus == "competitive" else all_assets
    # Data-freshness: a landscape you can't date, you can't trust. Surface the most
    # recent CT.gov sync for this scope (falling back to row update time).
    # Freshness over the same scope — also via the authoritative plane (retire-the-1:1).
    fconds = (
        [LandscapeTrial.nct_id.in_(membership.trial_nct_subquery_for([indication.upper()]))]
        if indication else []
    )
    if visible is not ALL:
        fconds.append(LandscapeTrial.nct_id.in_(membership.trial_nct_subquery_for(visible)))
    last_synced = db.execute(
        select(func.max(LandscapeTrial.last_synced_at)).where(*fconds)
    ).scalar() or db.execute(
        select(func.max(LandscapeTrial.updated_at)).where(*fconds)
    ).scalar()
    return {
        "indication": indication.upper() if indication else "ALL",
        "focus": focus,
        "asset_count": len(shown),
        "total_asset_count": len(all_assets),
        "last_synced": last_synced.isoformat() if last_synced else None,
        "assets": shown,
    }


def _resolve_scope(
    db: Session, indication: str | None, rollup: str | None
) -> tuple[str, set[str] | None]:
    """Resolve the matrix/cell scope → ``(echo_label, indication_keys)``.

    Single-indication (``rollup`` falsy): returns ``(<IND> or "ALL", None)`` and the
    caller takes the existing ``LandscapeTrial.indication == X`` path unchanged.

    Roll-up: resolve ``rollup`` to an ontology term in the 'indication' dimension and
    expand it to the upper-cased canonical labels of its descendant indications (the
    DAG roll-up, e.g. Cardiometabolic → {MASH, MASLD, …}). Defensive: an unknown term
    is a 404; a term with no descendant indications is a 400.
    """
    if not rollup:
        return (indication.upper() if indication else "ALL"), None
    term = normalize(db, rollup, "indication")
    if term is None:
        raise HTTPException(status_code=404, detail=f"Unknown ontology term: {rollup!r}")
    keys = {
        d.canonical_label.upper()
        for d in descendants(db, term.id)
        if d.canonical_label
    }
    if not keys:
        raise HTTPException(
            status_code=400,
            detail=f"Ontology term {rollup!r} has no descendant indications to roll up",
        )
    return term.canonical_label, keys


def build_matrix(assets: list[dict]) -> tuple[list[str], list[dict]]:
    """Phase × Mechanism grid from CI-scored asset rows → ``(phases, rows)``.

    Shared by ``GET /landscape/matrix`` and the export engine (P092-S001) so a
    rendered deck can never drift from what the API shows.
    """
    grid: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    moa_present: set[str] = set()
    for a in assets:
        rank = a["max_phase_rank"]
        if rank < 1:
            continue
        grid[a["moa_class"]][_PHASE_LABEL[rank]] += 1
        moa_present.add(a["moa_class"])

    phases = ["Phase 1", "Phase 2", "Phase 3", "Phase 4"]
    rows = []
    for moa in MOA_ORDER:
        if moa not in moa_present:
            continue
        cells = {p: grid[moa].get(p, 0) for p in phases}
        rows.append({"moa_class": moa, "cells": cells, "total": sum(cells.values())})
    return phases, rows


@router.get("/matrix")
def landscape_matrix(
    indication: str | None = Query(default=None),
    rollup: str | None = Query(
        default=None,
        description="Ontology term to roll up (e.g. Cardiometabolic) — unions its "
        "descendant indications; takes precedence over `indication`",
    ),
    focus: str = Query(default="competitive", pattern="^(competitive|all)$"),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Phase × Mechanism grid — distinct asset counts per cell.

    Built from the same CI-scored asset aggregation as /assets so the matrix
    shows the real competitive pipeline, not academic repurposing noise. With
    ``rollup`` the grid spans every descendant indication of the ontology term.
    Tenant-scoped via _build_assets (a rollup is intersected with the entitlement).
    """
    label, keys = _resolve_scope(db, indication, rollup)
    assets = _build_assets(db, indication, indication_keys=keys, visible=visible)
    if focus == "competitive":
        assets = [a for a in assets if a["competitive"]]
    phases, rows = build_matrix(assets)
    result = {
        "indication": label,
        "focus": focus,
        "phases": phases,
        "rows": rows,
        "asset_total": len(assets),
    }
    if keys is not None:
        result["rollup"] = label
        result["rollup_indications"] = sorted(keys)
    return result


@router.get("/matrix/cell")
def landscape_matrix_cell(
    moa_class: str = Query(..., description="MoA class label (a matrix row)"),
    phase_rank: int = Query(..., ge=1, le=4, description="Phase rank (matrix column), 1-4"),
    indication: str | None = Query(default=None),
    rollup: str | None = Query(
        default=None, description="Roll-up ontology term (mirrors /landscape/matrix)"
    ),
    focus: str = Query(default="competitive", pattern="^(competitive|all)$"),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Matrix drill-down — the assets that make up one Phase × MoA cell.

    Cell membership mirrors /landscape/matrix exactly: same ``_build_assets``
    aggregation, same ``focus`` filter, same ``(moa_class, max_phase_rank)``
    grouping. Where the matrix shows a count, this returns each asset's detail.
    Tenant-scoped via _build_assets.
    """
    label, keys = _resolve_scope(db, indication, rollup)
    assets = _build_assets(db, indication, indication_keys=keys, visible=visible)
    if focus == "competitive":
        assets = [a for a in assets if a["competitive"]]
    members = [
        a for a in assets
        if a["moa_class"] == moa_class and a["max_phase_rank"] == phase_rank
    ]
    result = {
        "indication": label,
        "moa_class": moa_class,
        "phase_rank": phase_rank,
        "assets": [
            {
                "asset": a["asset"],
                "sponsor": a["lead_sponsor"],
                "trial_count": a["trial_count"],
                "statuses": a["statuses"],
                "nct_ids": a["nct_ids"],
                "nearest_readout": a["nearest_readout"],
            }
            for a in members
        ],
        "trial_count_total": sum(a["trial_count"] for a in members),
    }
    if keys is not None:
        result["rollup"] = label
        result["rollup_indications"] = sorted(keys)
    return result


@router.get("/whitespace")
def whitespace(
    indication: str | None = Query(default=None),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Pipeline-gap / whitespace vs My Assets (Plan.txt F86).

    Groups the competitive landscape by mechanism and overlays the caller's
    "My Assets": which mechanisms they're already in (crowded for them) and which
    are sparse and unoccupied by them (whitespace to consider). Tenant-scoped via
    _build_assets.
    """
    from app.api.watchlist import get_user_assets

    assets = [a for a in _build_assets(db, indication, visible=visible) if a.get("competitive")]
    my = [a.lower() for a in get_user_assets(db, user.id)]

    def _is_mine(name: str) -> bool:
        n = (name or "").lower()
        return any(m and (m in n or n in m) for m in my)

    by_moa: dict[str, dict] = {}
    for a in assets:
        moa = a.get("moa_class") or "Unclassified"
        g = by_moa.setdefault(moa, {"moa_class": moa, "asset_count": 0, "my_present": False,
                                    "max_phase_rank": 0, "assets": []})
        g["asset_count"] += 1
        g["max_phase_rank"] = max(g["max_phase_rank"], a.get("max_phase_rank") or 0)
        g["assets"].append(a["asset"])
        if _is_mine(a["asset"]):
            g["my_present"] = True

    rows = list(by_moa.values())
    for g in rows:
        g["assets"] = g["assets"][:12]
        if g["my_present"]:
            g["bucket"] = "you_compete"
        elif g["asset_count"] <= 1:
            g["bucket"] = "whitespace"
        elif g["asset_count"] <= 3:
            g["bucket"] = "moderate"
        else:
            g["bucket"] = "crowded"
    rows.sort(key=lambda g: (g["my_present"], g["asset_count"]), reverse=True)
    return {
        "indication": (indication or "ALL").upper(),
        "my_assets": get_user_assets(db, user.id),
        "rows": rows,
        "whitespace_count": sum(1 for g in rows if g["bucket"] == "whitespace"),
    }


@router.get("/investigators")
def investigators(
    indication: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """KOL / investigator intelligence (Plan.txt F87) — PIs ranked by trial count.

    Tenant-scoped (mechanism #1): restricted to the caller's entitled indications via
    the trial-investigator indication column. No-op for ALL."""
    conds = []
    if indication and indication.upper() != "ALL":
        conds.append(TrialInvestigator.indication == indication.upper())
    if visible is not ALL:
        conds.append(TrialInvestigator.indication.in_(list(visible)))
    rows = db.execute(select(TrialInvestigator).where(*conds)).scalars().all()

    by_name: dict[str, dict] = {}
    for r in rows:
        g = by_name.setdefault(r.name_norm, {
            "name": r.name, "ncts": set(), "affiliations": set(),
            "indications": set(), "roles": set(),
        })
        g["ncts"].add(r.nct_id)
        if r.affiliation:
            g["affiliations"].add(r.affiliation)
        if r.indication:
            g["indications"].add(r.indication)
        if r.role:
            g["roles"].add(r.role)

    out = [{
        "name": g["name"],
        "trial_count": len(g["ncts"]),
        "affiliations": sorted(g["affiliations"])[:3],
        "indications": sorted(g["indications"]),
        "roles": sorted(g["roles"]),
    } for g in by_name.values()]
    out.sort(key=lambda x: x["trial_count"], reverse=True)
    return {"indication": (indication or "ALL").upper(), "investigators": out[:limit]}


@router.get("/trending")
def trending_mechanisms(
    indication: str | None = Query(default=None),
    months: int = Query(default=24, ge=3, le=120),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Trending mechanisms / emerging-target detection (Plan.txt F91).

    Ranks MoA classes by recent trial activity (studies started in the window),
    and flags 'emerging' mechanisms — recent momentum on a still-small asset base.
    Tenant-scoped to the caller's entitled indications (no-op for ALL).
    """
    from datetime import timedelta

    conds = [LandscapeTrial.moa_class.isnot(None), LandscapeTrial.moa_class != MOA_OTHER]
    if indication:
        conds.append(LandscapeTrial.indication == indication.upper())
    trials = db.execute(
        scope_trials(select(LandscapeTrial).where(*conds), visible)
    ).scalars().all()
    cutoff = date.today() - timedelta(days=months * 30)

    by_moa: dict[str, dict] = {}
    for t in trials:
        g = by_moa.setdefault(t.moa_class, {"moa_class": t.moa_class, "assets": set(),
                                            "total_trials": 0, "recent_trials": 0})
        g["total_trials"] += 1
        if t.asset_norm:
            g["assets"].add(t.asset_norm)
        if t.start_date and t.start_date >= cutoff:
            g["recent_trials"] += 1

    rows = []
    for g in by_moa.values():
        asset_count = len(g["assets"])
        recent = g["recent_trials"]
        total = g["total_trials"]
        recent_share = round(recent / total, 2) if total else 0.0
        emerging = recent >= 2 and asset_count <= 3
        rows.append({
            "moa_class": g["moa_class"],
            "asset_count": asset_count,
            "total_trials": total,
            "recent_trials": recent,
            "recent_share": recent_share,
            "emerging": emerging,
        })
    rows.sort(key=lambda r: (r["recent_trials"], r["recent_share"]), reverse=True)
    return {
        "indication": (indication or "ALL").upper(),
        "window_months": months,
        "rows": rows,
        "emerging_count": sum(1 for r in rows if r["emerging"]),
    }


@router.get("/compare")
def compare_assets(
    assets: str = Query(..., description="Comma-separated asset names to compare"),
    indication: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Cross-asset comparison table on demand (Plan.txt F89). Tenant-scoped via _build_assets."""
    wanted = [a.strip() for a in (assets or "").split(",") if a.strip()][:6]
    built = _build_assets(db, indication, visible=visible)
    keys = ("asset", "moa_class", "lead_sponsor", "max_phase", "max_phase_rank",
            "trial_count", "nearest_readout", "corpus_mentions", "indications", "is_recruiting")
    out: list[dict] = []
    for w in wanted:
        wl = w.lower()
        match = next(
            (a for a in built if a["asset"] and (wl in a["asset"].lower() or a["asset"].lower() in wl)),
            None,
        )
        if match:
            row = {k: match.get(k) for k in keys}
            row["found"] = True
        else:
            row = {"asset": w, "found": False, "moa_class": None, "max_phase": "—",
                   "trial_count": 0, "indications": [], "nearest_readout": None,
                   "lead_sponsor": None, "corpus_mentions": 0}
        out.append(row)
    return {"assets": out}


@router.get("/trial-history/{nct_id}")
def trial_history(
    nct_id: str,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Status timeline for one trial (Plan.txt A10) — oldest→newest snapshots.

    Tenant-scoped: snapshots are filtered to the caller's entitled indications, so a
    trial outside the entitlement yields an empty history (no cross-indication leak)."""
    conds = [TrialStatusHistory.nct_id == nct_id]
    if visible is not ALL:
        conds.append(TrialStatusHistory.indication.in_(list(visible)))
    rows = list(
        db.execute(
            select(TrialStatusHistory)
            .where(*conds)
            .order_by(TrialStatusHistory.recorded_at.asc())
        ).scalars()
    )
    return {
        "nct_id": nct_id,
        "history": [
            {
                "status": r.status,
                "phase_rank": r.phase_rank,
                "recorded_at": r.recorded_at.isoformat() if r.recorded_at else None,
            }
            for r in rows
        ],
    }


@router.get("/status-changes")
def status_changes(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> list[dict]:
    """Trials whose status actually changed (≥2 distinct snapshots), newest first.

    Tenant-scoped: only trials in the caller's entitled indications (no-op for ALL)."""
    counts_stmt = select(TrialStatusHistory.nct_id, func.count().label("n"))
    if visible is not ALL:
        counts_stmt = counts_stmt.where(TrialStatusHistory.indication.in_(list(visible)))
    counts = (
        counts_stmt
        .group_by(TrialStatusHistory.nct_id)
        .having(func.count() >= 2)
        .subquery()
    )
    nct_ids = [r[0] for r in db.execute(select(counts.c.nct_id)).all()]
    out: list[dict] = []
    for nct in nct_ids:
        hist_conds = [TrialStatusHistory.nct_id == nct]
        if visible is not ALL:
            hist_conds.append(TrialStatusHistory.indication.in_(list(visible)))
        hist = list(
            db.execute(
                select(TrialStatusHistory)
                .where(*hist_conds)
                .order_by(TrialStatusHistory.recorded_at.desc())
                .limit(2)
            ).scalars()
        )
        if len(hist) == 2 and hist[0].status != hist[1].status:
            out.append({
                "nct_id": nct,
                "asset": hist[0].asset,
                "indication": hist[0].indication,
                "from_status": hist[1].status,
                "to_status": hist[0].status,
                "changed_at": hist[0].recorded_at.isoformat() if hist[0].recorded_at else None,
            })
    out.sort(key=lambda x: x["changed_at"] or "", reverse=True)
    return out[:limit]


@router.post("/sync")
def landscape_sync(
    max_results: int = Query(default=200, ge=20, le=500),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Refresh the landscape from ClinicalTrials.gov (admin only)."""
    result = sync_all(db, max_results=max_results)
    return {"ok": True, "synced": result}
