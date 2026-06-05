"""Landscape API — the living competitive pipeline model (Tier-2 B1).

Aggregates ``landscape_trials`` (synced from ClinicalTrials.gov) into:

* ``GET  /landscape/assets``  — assets keyed by drug, with developer(s), MoA,
  max phase, status mix, trial count, nearest readout and corpus mentions.
* ``GET  /landscape/matrix``  — a Phase × Mechanism count grid of distinct assets.
* ``POST /landscape/sync``    — refresh from CT.gov (admin only).

Read endpoints are open to any signed-in user; the sync mutates and is admin-gated.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.clinicaltrials_landscape import sync_all
from app.database import get_db
from app.dependencies import get_current_user, require_admin
from app.models.article import ArticleEntity, EntityType
from app.models.intelligence import LandscapeTrial
from app.moa import MOA_OTHER, MOA_ORDER

router = APIRouter(prefix="/landscape", tags=["landscape"])

_PHASE_LABEL = {1: "Phase 1", 2: "Phase 2", 3: "Phase 3", 4: "Phase 4"}

# Sponsors matching these markers are academic / investigator-initiated, not the
# competitive industry pipeline a CI team tracks. Used to focus the landscape.
# Stems matched as prefixes (a trailing \b would break on "Universit-y").
_ACADEMIC = re.compile(
    r"\b(universit|hospital|institut|college|clinic|medical cent|"
    r"foundation|ministry|health network|health system|nhs|nih|va office|"
    r"department of|academy|school of medicine|cancer cent|research cent)",
    re.IGNORECASE,
)


def _is_industry(sponsors: list[str]) -> bool:
    """True when the lead sponsor looks like a company (not academia/government)."""
    if not sponsors:
        return False
    return not _ACADEMIC.search(sponsors[0] or "")


def _corpus_counts(db: Session) -> dict[str, int]:
    """``{normalized_value_lower: distinct_article_count}`` for product+molecule entities."""
    cnt = func.count(func.distinct(ArticleEntity.article_id))
    rows = db.execute(
        select(ArticleEntity.normalized_value, cnt)
        .where(ArticleEntity.entity_type.in_([EntityType.product, EntityType.molecule]))
        .where(ArticleEntity.normalized_value.isnot(None))
        .group_by(ArticleEntity.normalized_value)
    ).all()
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


def _build_assets(db: Session, indication: str | None) -> list[dict]:
    """Aggregate landscape_trials into ranked, CI-scored asset rows."""
    conds = [LandscapeTrial.asset_norm.isnot(None)]
    if indication:
        conds.append(LandscapeTrial.indication == indication.upper())
    trials = db.execute(select(LandscapeTrial).where(*conds)).scalars().all()
    corpus = _corpus_counts(db)
    today = date.today()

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
        indications = sorted({t.indication for t in ts if t.indication})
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
            "is_recruiting": any((t.status or "") == "RECRUITING" for t in ts),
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
    indication: str | None = Query(default=None, description="MASH / AUD / ALD; omit for all"),
    focus: str = Query(default="competitive", pattern="^(competitive|all)$"),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """Assets in the pipeline, grouped by drug, ranked by CI relevance.

    ``focus=competitive`` (default) hides investigator-initiated / repurposing
    noise (no known MoA, academic sponsor, no news coverage). ``focus=all``
    returns every interventional asset.
    """
    all_assets = _build_assets(db, indication)
    shown = [a for a in all_assets if a["competitive"]] if focus == "competitive" else all_assets
    return {
        "indication": indication.upper() if indication else "ALL",
        "focus": focus,
        "asset_count": len(shown),
        "total_asset_count": len(all_assets),
        "assets": shown,
    }


@router.get("/matrix")
def landscape_matrix(
    indication: str | None = Query(default=None),
    focus: str = Query(default="competitive", pattern="^(competitive|all)$"),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """Phase × Mechanism grid — distinct asset counts per cell.

    Built from the same CI-scored asset aggregation as /assets so the matrix
    shows the real competitive pipeline, not academic repurposing noise.
    """
    assets = _build_assets(db, indication)
    if focus == "competitive":
        assets = [a for a in assets if a["competitive"]]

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
    return {
        "indication": indication.upper() if indication else "ALL",
        "focus": focus,
        "phases": phases,
        "rows": rows,
        "asset_total": len(assets),
    }


@router.post("/sync")
def landscape_sync(
    max_results: int = Query(default=200, ge=20, le=500),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Refresh the landscape from ClinicalTrials.gov (admin only)."""
    result = sync_all(db, max_results=max_results)
    return {"ok": True, "synced": result}
