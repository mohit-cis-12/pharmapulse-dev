"""Data-driven competition-group suggestion (P5-B1) — turn an indication's real sponsors into 4 draft
competitor groups, no hand-authored DEFAULTS dict, no LLM.

The seed ``scripts/setup_competition_groups.py`` hardcodes the 4 groups per incumbent — that scales to
nothing. After a new indication's first landscape sync, this ranks its CT.gov sponsors by trial count
and max phase and buckets them — large-pharma (a global lookup, not per-indication) vs indication-
focused, split by phase maturity — into the same 4-group shape the Wizard reviews + approves. Read-only
+ deterministic (no persistence, no side effects); the caller/Wizard decides what to persist as drafts.

The hardcoded DEFAULTS survive only as the seed/fallback for the 3 incumbents (the P1 literals-in-seed
pattern); #3,001's groups come from its own sponsor data.
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.intelligence import LandscapeTrial

# Global big-pharma lookup (lowercased substrings) — NOT per-indication. A sponsor matching any of
# these lands in the "Large pharma" group regardless of indication.
LARGE_PHARMA: tuple[str, ...] = (
    "novo nordisk", "eli lilly", "boehringer", "gsk", "glaxosmithkline", "astrazeneca",
    "roche", "genentech", "merck", "pfizer", "sanofi", "novartis", "bayer",
    "bristol myers squibb", "bristol-myers", "abbvie", "amgen", "gilead",
    "johnson & johnson", "janssen", "takeda", "boehringer ingelheim",
)
_KEY_PHASE_FLOOR = 2  # focused sponsors with a trial at phase ≥ 2 are "key", else "emerging/early"


def _is_large_pharma(sponsor: str) -> bool:
    s = sponsor.lower()
    return any(big in s for big in LARGE_PHARMA)


def suggest_competition_groups(db: Session, indication: str) -> list[dict]:
    """Propose 4 competition groups for ``indication`` from its landscape sponsors. Returns
    ``[{group_no, name, members[]}]`` (groups 1-4), ranked by (trial_count, max phase) — read-only."""
    rows = db.execute(
        select(LandscapeTrial.sponsor_norm,
               func.count().label("trials"),
               func.max(LandscapeTrial.phase_rank).label("max_phase"))
        .where(LandscapeTrial.indication == indication,
               LandscapeTrial.sponsor_norm.isnot(None))
        .group_by(LandscapeTrial.sponsor_norm)
    ).all()
    # Most-active, most-advanced sponsors first; name as a stable tiebreaker.
    ranked = sorted(rows, key=lambda r: (-(r.trials or 0), -(r.max_phase or 0), (r.sponsor_norm or "")))

    large: list[str] = []
    key: list[str] = []
    emerging: list[str] = []
    for r in ranked:
        s = (r.sponsor_norm or "").strip()
        if not s:
            continue
        if _is_large_pharma(s):
            large.append(s)
        elif (r.max_phase or 0) >= _KEY_PHASE_FLOOR:
            key.append(s)
        else:
            emerging.append(s)

    return [
        {"group_no": 1, "name": f"Key {indication} competitors", "members": key},
        {"group_no": 2, "name": "Large pharma", "members": large},
        {"group_no": 3, "name": "Emerging / early-stage", "members": emerging},
        {"group_no": 4, "name": "Adjacent / other", "members": []},
    ]
