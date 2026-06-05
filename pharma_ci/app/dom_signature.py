"""DOM structure fingerprinting — early warning for breaking parsers.

A listing page's *structure* (counts of link/list/section tags) is stable while
its content churns. We fingerprint that skeleton each crawl; a large shift in
the link-bearing tags — especially alongside a thin yield — signals the page was
redesigned and the parser is about to silently return nothing (Plan.txt §7
"HTML structure-change detection").

Counts are bucketed to the nearest 10 to absorb normal dynamic-content jitter.
"""
from __future__ import annotations

import logging
from collections import Counter

logger = logging.getLogger(__name__)

# Structural tags worth fingerprinting (skip span/b/i/etc. text-level noise).
_STRUCT_TAGS = (
    "a", "article", "li", "section", "div", "table", "tr", "ul", "ol",
    "main", "nav", "h1", "h2", "h3", "p",
)
# Link-bearing tags whose movement most strongly implies a parser break.
_KEY_TAGS = ("a", "li", "article", "tr")
_BUCKET = 10
_SHIFT_THRESHOLD = 20  # element-count change on a key tag that counts as "changed"


def compute_signature(html: str) -> str:
    """Return a compact bucketed tag-count fingerprint, e.g. ``a:120|li:60|…``."""
    try:
        from bs4 import BeautifulSoup
    except Exception:  # noqa: BLE001
        return ""
    try:
        soup = BeautifulSoup(html or "", "html.parser")
    except Exception:  # noqa: BLE001
        return ""
    counts = Counter(t.name for t in soup.find_all() if t.name in _STRUCT_TAGS)
    return "|".join(f"{tag}:{(counts.get(tag, 0) // _BUCKET) * _BUCKET}" for tag in _STRUCT_TAGS)


def _parse(sig: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for part in (sig or "").split("|"):
        tag, _, val = part.partition(":")
        try:
            out[tag] = int(val)
        except ValueError:
            pass
    return out


def signatures_differ(old: str, new: str) -> bool:
    """True if the link-bearing structure shifted materially since last crawl."""
    if not old or not new:
        return False
    od, nd = _parse(old), _parse(new)
    for tag in _KEY_TAGS:
        if abs(od.get(tag, 0) - nd.get(tag, 0)) >= _SHIFT_THRESHOLD:
            return True
    return False
