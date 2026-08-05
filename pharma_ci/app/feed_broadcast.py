"""Sibling-feed BROADCAST gates — the mirror image of :mod:`app.feed_scope`.

``feed_scope`` DROPS a feed key when an article is out of that feed's scope. This module
ADDS keys when an article belongs to a whole family of sibling feeds but names none of
them individually.

Why it has to exist. ``materiality.content_indications`` scans each enabled feed's own
``keyword_terms`` independently, so a feed can only ever match on words it itself lists.
That handles almost everything for a parent/child family: an article naming PDAC matches
KRAS_PDAC's vocabulary and the KRAS parent's, landing in both; a basket trial naming
"advanced solid tumors" matches all three children because each lists that phrase. But an
article that names NO tumour at all — a financing round, a licensing deal, a pipeline-wide
corporate PR — matches only the parent, and no child's independent scan can distinguish
"no tumour was named anywhere" from "some other tumour was named". That is a cross-key
question, and nothing in the existing pipeline asks it.

The rule, then: if the parent matched, no sibling did, and the text names no OTHER tumour,
the item is family-wide news — give it to every sibling. If it names an unscoped tumour
(gastric, ovarian, appendiceal…), it stays parent-only: still visible, still nothing
missed, but it does not pollute the tumour feeds.

Pure and deterministic — no DB, no network — so it is safe to call inside the enrichment
transaction, exactly like ``feed_scope.apply_scope_gates``. Both run on the in-memory
candidate list before any ``article_feeds`` row is written.
"""
from __future__ import annotations

import re

# Tumours that are NOT in the KRAS programme's scope. Presence of any of these means the
# article is about a specific cancer we do not track, so it must not be broadcast into
# PDAC / NSCLC / CRC — it stays on the parent feed, where it is still visible.
#
# appendiceal and biliary-tract cancer are deliberately here: both carry real KRAS
# mutation rates and will show up in this programme's sources, but scope.png's matrix
# covers only PDAC / NSCLC / CRC. Treating them as out-of-family is a scope decision,
# confirmed with the client — not an oversight. If either is ever brought in scope it
# becomes a fourth child feed, and its entry moves out of this list.
_OTHER_TUMOUR = re.compile(
    "|".join(
        [
            r"gastric", r"stomach cancer", r"gastroesophageal", r"gastro-oesophageal",
            r"ovarian", r"breast cancer", r"prostate", r"melanoma",
            r"glioma", r"glioblastoma", r"bladder cancer", r"urothelial",
            r"renal cell", r"\brcc\b", r"hepatocellular", r"\bhcc\b",
            r"cholangiocarcinoma", r"biliary tract", r"gallbladder", r"appendiceal",
            r"esophageal", r"oesophageal", r"head and neck", r"cervical",
            r"endometrial", r"uterine", r"thyroid cancer", r"mesothelioma",
            r"myeloma", r"leukemia", r"leukaemia", r"lymphoma", r"sarcoma",
            r"neuroblastoma", r"merkel cell", r"testicular", r"thymic",
        ]
    ),
    re.I,
)

# parent feed_key -> the sibling keys that share its asset/source universe.
_FAMILIES: dict[str, tuple[str, ...]] = {
    "KRAS": ("KRAS_PDAC", "KRAS_NSCLC", "KRAS_CRC"),
}


def family_broadcast_verdict(
    keys: list[str], parent: str, title: str | None, body: str | None = None
) -> tuple[bool, str]:
    """(should_broadcast, reason) for one parent family. Pure predicate, no mutation."""
    siblings = _FAMILIES.get(parent, ())
    if not siblings:
        return False, "no-such-family"
    if parent not in keys:
        return False, "parent-not-matched"
    if any(s in keys for s in siblings):
        return False, "sibling-already-matched"
    m = _OTHER_TUMOUR.search(f"{title or ''} {body or ''}")
    if m:
        return False, f"other-tumour:{m.group(0)}"
    return True, "family-wide-no-tumour-named"


def apply_broadcast(
    indications, title: str | None, body: str | None = None
) -> list[str]:
    """Add a family's sibling keys when the article is family-wide news naming no tumour.

    Order-preserving, idempotent (re-running on its own output is a no-op, since the
    second pass sees the siblings already present and returns early), and a no-op for any
    key that is not a registered family parent.
    """
    out = list(indications or [])
    for parent, siblings in _FAMILIES.items():
        should, _reason = family_broadcast_verdict(out, parent, title, body)
        if should:
            out.extend(s for s in siblings if s not in out)
    return out
