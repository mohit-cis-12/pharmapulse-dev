"""Open Targets biology layer (P5) — a genetic-evidence backdrop for forecasts.

Open Targets (https://platform.opentargets.org) is a free, open platform scoring
target↔disease associations from genetics, genomics and the literature. For a
given indication we resolve the disease, then pull its top genetically-associated
targets + scores. This adds a *biological* prior to the competitive picture:
mechanisms with strong human-genetic support for the disease are, all else equal,
better bets.

Best-effort and FREE (public GraphQL, no key). Any failure (offline, timeout,
schema drift) degrades to ``None`` — the forecast still stands on the base rate +
trained model + evidence; biology is additive context, never a hard dependency.
"""
from __future__ import annotations

import logging

import httpx

logger = logging.getLogger(__name__)

_ENDPOINT = "https://api.platform.opentargets.org/api/v4/graphql"
_TIMEOUT = 5.0
# In-process cache keyed by indication — biology associations barely change, so we
# hit Open Targets once per indication rather than on every forecast (keeps the
# /predict path fast and resilient to the external call). Stores None too.
_CACHE: dict[str, dict | None] = {}

_SEARCH = """
query($q: String!) {
  search(queryString: $q, entityNames: ["disease"], page: {index: 0, size: 1}) {
    hits { id name entity }
  }
}
"""
_ASSOC = """
query($efo: String!, $n: Int!) {
  disease(efoId: $efo) {
    id
    name
    associatedTargets(page: {index: 0, size: $n}) {
      count
      rows { target { approvedSymbol } score }
    }
  }
}
"""


def _post(query: str, variables: dict) -> dict | None:
    try:
        r = httpx.post(_ENDPOINT, json={"query": query, "variables": variables}, timeout=_TIMEOUT)
        r.raise_for_status()
        return r.json().get("data")
    except Exception as exc:  # noqa: BLE001
        logger.info("Open Targets call failed (%s) — biology context skipped", exc)
        return None


def disease_biology(indication_name: str, limit: int = 6) -> dict | None:
    """Top genetically-associated targets for an indication (or None if unavailable)."""
    if not indication_name:
        return None
    ck = indication_name.upper()
    if ck in _CACHE:
        return _CACHE[ck]
    # MASH/AUD/ALD keys → searchable disease phrases Open Targets recognises
    alias = {
        "MASH": "metabolic dysfunction-associated steatohepatitis",
        "NASH": "nonalcoholic steatohepatitis",
        "ALD": "alcoholic liver disease",
        "AUD": "alcohol use disorder",
    }
    q = alias.get(indication_name.upper(), indication_name)
    result: dict | None = None
    data = _post(_SEARCH, {"q": q})
    hits = ((data or {}).get("search") or {}).get("hits") or []
    if hits:
        efo, name = hits[0]["id"], hits[0]["name"]
        data2 = _post(_ASSOC, {"efo": efo, "n": limit})
        disease = (data2 or {}).get("disease") or {}
        assoc = disease.get("associatedTargets") or {}
        targets = [
            {"symbol": r["target"]["approvedSymbol"], "score": round(r.get("score") or 0.0, 3)}
            for r in (assoc.get("rows") or []) if r.get("target")
        ]
        if targets:
            result = {
                "source": "Open Targets",
                "disease": name,
                "efo_id": efo,
                "association_count": assoc.get("count"),
                "top_targets": targets,
                "url": f"https://platform.opentargets.org/disease/{efo}/associations",
            }
    # cache success AND failure (None) so we don't re-hit Open Targets every predict
    if result is not None or data is not None:
        _CACHE[ck] = result
    return result
