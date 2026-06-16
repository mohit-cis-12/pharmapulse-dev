"""Secondary clinical-trial registry adapters (slice 4.1 — D11 P075-S001 MVP).

Each module exposes ``fetch(query: str, limit: int = 100) -> list[dict]`` and
returns a list of *normalized* records::

    {
        "registry_id":  str,          # the registry's own trial id
        "title":        str | None,
        "status":       str | None,
        "sponsor":      str | None,
        "secondary_ids": list[str],   # incl. any NCT numbers cross-refs link on
        "raw":          dict,         # trimmed source record (provenance)
    }

Every adapter follows the same resilience contract as
``workers.regulatory_tasks``: it NEVER raises. A network outage, an HTTP error,
a changed payload shape, or a parse failure degrades to ``[]`` with a logged
warning — the sync task and ``POST /registries/sync`` must never 500.
"""
from __future__ import annotations

import re

# Cross-registry identity hinges on NCT numbers appearing among a record's
# secondary ids; many registries (esp. WHO ICTRP) cite the CT.gov number.
_NCT_RE = re.compile(r"NCT\d{8}", re.IGNORECASE)


def extract_ncts(*texts: object) -> list[str]:
    """Pull distinct upper-cased ``NCT########`` ids from any id-ish fields.

    Accepts strings, lists, dicts or anything else — non-strings are coerced via
    ``str`` so a regex sweep also catches NCTs buried in titles / id blobs.
    Order-preserving and de-duplicated.
    """
    out: list[str] = []
    seen: set[str] = set()
    for t in texts:
        if t is None:
            continue
        hay = t if isinstance(t, str) else str(t)
        for m in _NCT_RE.findall(hay):
            nct = m.upper()
            if nct not in seen:
                seen.add(nct)
                out.append(nct)
    return out
