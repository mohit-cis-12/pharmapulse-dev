"""Sponsor / organisation classification.

Single source of truth for telling a commercial drug developer apart from the
academic, government, hospital and financial organisations that surface as trial
sponsors, article entities or conference hosts but are NOT competitors a CI team
tracks (e.g. NIH institutes, NHS trusts, universities, "H.C. Wainwright").

Previously this regex was duplicated in ``app/api/landscape.py`` and
``app/signals.py``; both now import from here.
"""
from __future__ import annotations

import re

# Academic / government / hospital markers. Stems are matched at a word start
# only (no trailing ``\b``) so "Universit-y", "Institut-e", etc. all match.
_ACADEMIC = (
    r"universit|hospital|institut|college|clinic|medical cent|"
    r"foundation|ministry|health network|health system|healthcare system|"
    r"health authorit|public health|nhs|nih|\bva \b|veterans|"
    r"department of|academy|school of medicine|medical school|school of |"
    r"library of medicine|cancer cent|research cent"
)

# Financial / advisory firms — banks, brokers and the conference hosts that show
# up alongside pharma but never develop a drug. Kept explicit/specific so we
# don't accidentally drop real biotechs (e.g. bare "Capital"/"Partners" are NOT
# listed because legitimate company names use them).
_FINANCIAL = (
    r"\bbank\b|securities|capital management|capital markets|asset management|"
    r"wainwright|leerink|jefferies|stifel|cantor|oppenheimer|guggenheim|"
    r"evercore|piper sandler|piper jaffray|investor relations"
)

# Academic-only matcher (kept separate so landscape/signals can sort/flag purely
# academic trial sponsors without folding in financial firms).
ACADEMIC = re.compile(rf"\b(?:{_ACADEMIC})", re.IGNORECASE)

_NONCOMMERCIAL = re.compile(rf"\b(?:{_ACADEMIC})|(?:{_FINANCIAL})", re.IGNORECASE)


def is_noncommercial(name: str | None) -> bool:
    """True when *name* looks academic / government / hospital / financial."""
    if not name:
        return False
    return bool(_NONCOMMERCIAL.search(name))


def is_industry_sponsor(sponsors: list[str]) -> bool:
    """True when the lead sponsor looks like a company (not academia/government).

    Lead sponsor = first entry. Mirrors the old ``_is_industry`` helper that
    lived in landscape.py / signals.py.
    """
    if not sponsors:
        return False
    return not is_noncommercial(sponsors[0] or "")
