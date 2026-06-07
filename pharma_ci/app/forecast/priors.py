"""Base-rate priors — the transparent, citable reference class (P1).

The forecasting "anchor": given an asset's stage (phase), therapy area, mechanism
and whether it uses a selection biomarker, what is the historical probability it
advances / is ultimately approved? Three grounded ingredients:

1. **Literature ladder** — published phase-transition success rates (BIO/
   Biomedtracker "Clinical Development Success Rates 2011–2020"; corroborated by
   Wong, Siah & Lo, Biostatistics 2019). The product of the remaining transitions
   gives Likelihood-of-Approval (LOA) from the current phase. The overall product
   from Phase 1 reproduces the published ~7.9% all-indication LOA, so the ladder
   is internally consistent.
2. **Therapy-area multiplier** — LOA-from-Phase-1 varies sharply by area
   (oncology ~5.3%, hematology ~23.9% vs the 7.9% benchmark); encoded as
   multipliers for the well-established areas, default 1.0 (with a note) otherwise.
3. **Biomarker uplift** — selection-biomarker programs approve at roughly 2× the
   base rate (BIO).

These are **seeded into ``forecast_priors``** (inspectable, tunable, and updatable
by the P4 calibration loop). On top, an **observed overlay** is computed live from
the platform's own ``landscape_trials`` / ``trial_changes`` so the analyst sees
"what we've actually seen in this space" beside the literature prior — small-n,
honestly flagged. Everything is grounded-or-silent: no number without a citation
or an n.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.forecast import ForecastPrior
from app.models.intelligence import LandscapeTrial
from app.models.trial_change import TrialChange

CITATION = (
    "BIO/Biomedtracker/Informa, Clinical Development Success Rates 2011–2020 (2021); "
    "Wong, Siah & Lo, Biostatistics 20(2):273–286 (2019)."
)

# Phase-transition success probabilities (advance to the next development stage).
# Stage ladder: Phase 1 → Phase 2 → Phase 3 → Filing → Approval.
# Keyed by current phase_rank (1=Phase 1 … 3=Phase 3); rank 4 (Phase 4) is already
# marketed. Index 4 here is the Filing→Approval anchor used to finish the product.
_TRANSITIONS: dict[int, tuple[str, float]] = {
    1: ("Phase 1 → Phase 2", 0.52),
    2: ("Phase 2 → Phase 3", 0.289),
    3: ("Phase 3 → regulatory filing", 0.578),
    4: ("Filing → approval", 0.906),
}

# Therapy-area LOA-from-Phase-1 multipliers vs the 7.9% all-indication benchmark
# (BIO 2011–2020 disease breakdown). Only well-established areas; others → 1.0.
_TA_MULTIPLIER: dict[str, float] = {
    "ONCOLOGY": 0.67,        # ~5.3% LOA
    "HEMATOLOGY": 3.02,      # ~23.9%
    "METABOLIC": 1.49,       # ~11.8%
    "ENDOCRINE": 1.49,
    "INFECTIOUS": 1.66,      # ~13.1%
    "AUTOIMMUNE": 1.58,
    "CARDIOVASCULAR": 1.14,
    "NEUROLOGY": 0.75,       # ~5.9%
    "PSYCHIATRY": 0.78,      # ~6.2%
    "GASTROENTEROLOGY": 1.0,
    "RESPIRATORY": 1.18,
    "OPHTHALMOLOGY": 1.55,
}

_BIOMARKER_MULTIPLIER = 2.0  # selection-biomarker programs ≈ 2× LOA (BIO)

# Map the platform's configurable therapy-area keys/labels → a BIO disease area.
# Keyword-based so a newly-added TA still resolves (or falls back to overall).
_TA_KEYWORDS: list[tuple[tuple[str, ...], str]] = [
    (("onc", "tumor", "tumour", "cancer", "carcinoma", "lymphoma", "myeloma"), "ONCOLOGY"),
    (("hem", "haem", "anemia", "anaemia", "thrombo", "hemophilia"), "HEMATOLOGY"),
    (("mash", "nash", "metabolic", "obesity", "t2d", "diabet", "nafld", "steatohep"), "METABOLIC"),
    (("ald", "liver", "hepat", "gastro", "ibd", "crohn", "colitis"), "GASTROENTEROLOGY"),
    (("aud", "alcohol", "psych", "depress", "schizo", "addiction"), "PSYCHIATRY"),
    (("neuro", "alzheim", "parkins", "ms ", "epilep", "migraine"), "NEUROLOGY"),
    (("infect", "viral", "antibact", "vaccine", "hiv", "hbv", "hcv"), "INFECTIOUS"),
    (("immun", "autoimmune", "inflamm", "rheumat", "lupus", "psoriasis"), "AUTOIMMUNE"),
    (("cardio", "heart", "athero", "hypertens"), "CARDIOVASCULAR"),
    (("respir", "asthma", "copd", "pulmonary"), "RESPIRATORY"),
    (("ophthal", "retina", "macular", "ocular"), "OPHTHALMOLOGY"),
]

_TERMINAL_STATUSES = {"TERMINATED", "WITHDRAWN", "SUSPENDED"}


def map_to_ta_area(indication: str | None) -> str | None:
    """Resolve a platform TA key/label to a BIO disease area (or None = overall)."""
    if not indication:
        return None
    s = indication.lower()
    for kws, area in _TA_KEYWORDS:
        if any(k in s for k in kws):
            return area
    return None


# ── seeding ────────────────────────────────────────────────────────────────────
def seed_priors(db: Session) -> int:
    """Idempotently upsert the literature constants into ``forecast_priors``."""
    rows: list[dict[str, Any]] = []
    for rank, (label, p) in _TRANSITIONS.items():
        rows.append({"prior_key": f"transition:{rank}", "kind": "transition",
                     "label": label, "p": p, "phase_rank": rank})
    for area, mult in _TA_MULTIPLIER.items():
        rows.append({"prior_key": f"ta_mult:{area}", "kind": "ta_multiplier",
                     "label": f"{area.title()} LOA multiplier", "p": mult, "scope": area})
    rows.append({"prior_key": "modifier:biomarker", "kind": "modifier",
                 "label": "Selection-biomarker LOA uplift", "p": _BIOMARKER_MULTIPLIER})

    n = 0
    for r in rows:
        existing = db.execute(
            select(ForecastPrior).where(ForecastPrior.prior_key == r["prior_key"])
        ).scalars().first()
        if existing:
            # only refresh literature rows; never clobber a calibrated value
            if existing.source == "literature":
                existing.p = r["p"]
                existing.label = r["label"]
                existing.citation = CITATION
        else:
            db.add(ForecastPrior(source="literature", citation=CITATION, **r))
            n += 1
    db.commit()
    return n


# ── reads / computation ──────────────────────────────────────────────────────────
def _transitions(db: Session) -> dict[int, ForecastPrior]:
    rows = db.execute(
        select(ForecastPrior).where(ForecastPrior.kind == "transition")
    ).scalars().all()
    return {r.phase_rank: r for r in rows if r.phase_rank}


def _loa_from(transitions: dict[int, ForecastPrior], phase_rank: int) -> float:
    """Product of remaining transition probabilities from the current phase."""
    if phase_rank >= 4:
        return 1.0  # Phase 4 = already approved/marketed
    p = 1.0
    for r in range(phase_rank, 5):
        tr = transitions.get(r)
        if tr:
            p *= tr.p
    return p


def observed_overlay(db: Session, indication: str | None, moa: str | None) -> dict[str, Any]:
    """What we've actually seen in this space — small-n, from our own trials."""
    conds = []
    if indication and indication.upper() != "ALL":
        conds.append(LandscapeTrial.indication == indication.upper())
    if moa:
        conds.append(LandscapeTrial.moa_class == moa)
    trials = db.execute(select(LandscapeTrial).where(*conds)).scalars().all()
    n = len(trials)
    terminated = sum(1 for t in trials if (t.status or "").upper() in _TERMINAL_STATUSES)
    recruiting = sum(1 for t in trials if (t.status or "").upper() == "RECRUITING")

    slip_conds = [TrialChange.field == "primary_completion", TrialChange.direction == "slip"]
    if indication and indication.upper() != "ALL":
        slip_conds.append(TrialChange.indication == indication.upper())
    slips = db.execute(
        select(func.count()).select_from(TrialChange).where(*slip_conds)
    ).scalar() or 0

    note = "small sample — directional only" if n < 20 else None
    return {
        "n_trials": n,
        "terminated": terminated,
        "terminated_rate": round(terminated / n, 3) if n else None,
        "recruiting": recruiting,
        "completion_slips": int(slips),
        "note": note,
    }


def reference_class(
    db: Session,
    phase_rank: int,
    indication: str | None = None,
    moa: str | None = None,
    biomarker: bool = False,
) -> dict[str, Any]:
    """The full grounded reference class for an asset's stage + context."""
    phase_rank = max(1, min(int(phase_rank or 1), 4))
    transitions = _transitions(db)
    if not transitions:  # not seeded yet
        seed_priors(db)
        transitions = _transitions(db)

    nxt = transitions.get(phase_rank)
    loa_overall = _loa_from(transitions, phase_rank)
    loa_ph1_overall = _loa_from(transitions, 1)

    area = map_to_ta_area(indication)
    ta_row = (
        db.execute(select(ForecastPrior).where(ForecastPrior.prior_key == f"ta_mult:{area}"))
        .scalars().first()
        if area else None
    )
    ta_mult = ta_row.p if ta_row else 1.0
    bio_row = db.execute(
        select(ForecastPrior).where(ForecastPrior.prior_key == "modifier:biomarker")
    ).scalars().first()
    bio_mult = (bio_row.p if bio_row else _BIOMARKER_MULTIPLIER) if biomarker else 1.0

    # Synthesized point estimate for THIS asset (a clearly-labelled heuristic anchor;
    # P2's LLM reasons from it and P4's calibration tunes it).
    # TA + biomarker multipliers are published as LOA-*from-Phase-1* effects, so we
    # attenuate them as a program advances — by Phase 3 most of that selection effect
    # is already realised by simply having reached Phase 3 (phase-decayed exponent).
    decay = {1: 1.0, 2: 0.6, 3: 0.3, 4: 0.0}[phase_rank]
    eff_ta = ta_mult ** decay
    eff_bio = bio_mult ** decay
    adjusted = max(0.01, min(0.97, loa_overall * eff_ta * eff_bio))
    basis_bits = [f"overall LOA from {_phase_label(phase_rank)} {loa_overall:.1%}"]
    if area and abs(eff_ta - 1.0) > 0.01:
        basis_bits.append(f"{area.title()} factor ×{eff_ta:.2f} (phase-decayed from ×{ta_mult:g})")
    if biomarker:
        basis_bits.append(f"biomarker ×{eff_bio:.2f} (phase-decayed from ×{bio_mult:g})")

    return {
        "reference_class": {
            "phase_rank": phase_rank,
            "phase_label": _phase_label(phase_rank),
            "indication": (indication or "ALL").upper(),
            "ta_area": area or "Overall (no published TA-specific rate)",
            "moa_class": moa,
            "biomarker": biomarker,
        },
        "next_transition": {
            "label": nxt.label if nxt else None,
            "p": round(nxt.p, 4) if nxt else None,
            "citation": CITATION,
        } if phase_rank < 4 else {"label": "Already approved (Phase 4)", "p": None, "citation": CITATION},
        "loa_from_phase": {"p": round(loa_overall, 4), "citation": CITATION},
        "ta_benchmark": {
            "area": area or "Overall",
            "loa_phase1_overall": round(loa_ph1_overall, 4),
            "ta_multiplier": ta_mult,
            "loa_phase1_ta": round(max(0.0, min(0.99, loa_ph1_overall * ta_mult)), 4),
            "note": None if area else "No published TA-specific multiplier; using all-indication benchmark.",
            "citation": CITATION,
        },
        "biomarker_uplift": {
            "applied": biomarker,
            "multiplier": bio_mult if biomarker else (bio_row.p if bio_row else _BIOMARKER_MULTIPLIER),
            "citation": CITATION,
        },
        "adjusted_estimate": {
            "p": round(adjusted, 4),
            "basis": " × ".join(basis_bits) + " (heuristic anchor, clamped)",
        },
        "observed_in_coverage": observed_overlay(db, indication, moa),
    }


def _phase_label(rank: int) -> str:
    return {1: "Phase 1", 2: "Phase 2", 3: "Phase 3", 4: "Phase 4"}.get(rank, "—")
