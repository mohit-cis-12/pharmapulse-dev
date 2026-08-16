"""The event vocabulary — declared once, by PRODUCER, so the UI cannot offer what nothing emits.

Four vocabularies had drifted apart, and the drift was not cosmetic. `materiality.EVENT_WEIGHT`
holds 29 keys and is the sole source of the Coverage console's event-type picker
(`api/feed_views.criteria_options`). Article enrichment can emit exactly 9 of them. Measured on
staging 2026-08-17 across **7,611 enriched articles**: the 9 account for 7,602, and **18 of the 29
types the console offers have never appeared once**.

So an analyst who builds a view on `safety_alert`, `trial_results`, `partnership`, `label_change`
or `pricing` gets a saved view that matches nothing — silently, forever. That is the platform's
signature failure: a thing that looks configured and returns nothing.

The drift runs the other way too. The live-events lane can emit `rd_day`, which is absent from
`EVENT_WEIGHT`, so the console never offers it and no view can select those events at all.

**The rule this module exists to enforce: a type is offerable only if some producer can emit it,
and every type a producer emits is offerable.** Both directions, or the picker lies again.

Each set is declared here rather than scraped from its producer, because the producers state their
vocabularies in forms that cannot be imported — a prose line inside the enrichment PROMPT, and a
comment above a DB column. `tests/test_event_taxonomy.py` asserts each declaration still matches
its producer, so a change at either end fails the suite instead of silently re-opening the gap.

Deliberately NOT changed here: the enrichment prompt. Its byte-for-byte stability is what earns
the DeepSeek context-cache discount (`app/llm.py` — the schema block sits in the cached prefix of
every call), and widening the enum would also blur genuinely confusable pairs (`trial_results` vs
`clinical_readout`, `trial_start` vs `trial_initiation`). Making the enricher emit more types is a
real decision with a real cost, and it belongs to the owner — not to a tidy-up.
"""
from __future__ import annotations

#: What ARTICLE ENRICHMENT can emit. Stated as prose inside the prompt in `app/llm.py`
#: ("event_type": one of ...), which is why it is restated — and test-pinned — here.
ARTICLE_EVENT_TYPES: frozenset[str] = frozenset({
    "regulatory_approval",
    "regulatory_action",
    "clinical_readout",
    "trial_update",
    "pipeline_update",
    "ma_licensing",
    "commercial_launch",
    "safety_signal",
    "other",
})

#: What the LIVE-EVENTS lane can emit (`app/models/live_event.py`, the comment above
#: `LiveEvent.event_type`). `rd_day` is here and absent from EVENT_WEIGHT — the drift that made it
#: unofferable in the console.
LIVE_EVENT_TYPES: frozenset[str] = frozenset({
    "earnings_call",
    "investor_conference",
    "medical_congress",
    "kol_webinar",
    "rd_day",
    "other",
})

#: Types produced by neither lane but present on live rows, so the picker must still offer them or
#: existing articles become unselectable. `administrative` is on 7 staging rows; it predates the
#: current prompt. Kept for that reason ALONE — this set is not a place to park aspirations.
LEGACY_EVENT_TYPES: frozenset[str] = frozenset({"administrative"})

#: Everything a saved view may legitimately select on.
EVENT_TYPES: frozenset[str] = ARTICLE_EVENT_TYPES | LIVE_EVENT_TYPES | LEGACY_EVENT_TYPES


def offerable_event_types() -> list[str]:
    """The event-type options the Coverage console should show, sorted.

    Every entry is emittable by a real producer. Previously this came from `EVENT_WEIGHT.keys()`,
    which is a weight table, not a producer contract — and a weight for an event nobody emits is
    just a number.
    """
    return sorted(EVENT_TYPES)


def unproducible(candidates) -> list[str]:
    """Which of ``candidates`` no producer can emit — i.e. which would select nothing.

    Used by the verifier and by the view-save path so an analyst finds out at write time, rather
    than by staring at an empty feed and concluding the platform is broken.
    """
    return sorted({str(c) for c in (candidates or [])} - EVENT_TYPES)
