# INIT-CHAIN: no — a BC_HRP curation step, run once and then whenever the histology vocabulary
# changes. It requires BC_HRP to already be an enabled therapy area and exits 2 otherwise, so
# wiring it into the init chain would fail on every environment that has not onboarded breast
# cancer, and re-run pointlessly on every boot of the ones that have.
"""Load the BC_HRP histology monitor — the lane for coverage written about the DISEASE.

Every other BC_HRP rule keys on a tracked asset name or a tracked company, so the pack is
confirmatory over a list we already hold. A treatment-landscape piece that names no drug matches
nothing. Measured on staging 2026-08-13, admission-by-keyword refused *"Invasive Lobular
Carcinoma: Diagnosis, Trials and What's Changing"* for exactly that reason: it is unambiguously
in scope and no row claimed it.

Why this cannot live in ``bc_config/assets.json``
-------------------------------------------------
``load_keyword_rules_from_assets`` builds ``terms = {"asset": …}`` from a Google string, and
``_is_asset_like`` then deletes any term with no digit, no hyphen and under six characters. Plain
disease language would be stripped out of both the compiled query and the routing terms. The
``indication`` column is not filtered, so multi-word histology phrases survive here. This mirrors
``load_kras_moa_rule.py``, which exists for the same reason on the KRAS side.

Why histology, when the scope gate already knows about lobular
--------------------------------------------------------------
Two different mechanisms, and both were needed:

* ``app/feed_scope.py`` and ``bc_keyword_terms.txt`` were taught about lobular on 2026-08-13.
  Those govern *routing* and *about-ness* — whether the article is judged to belong to the feed.
* Under ``admission_requires_keyword`` an article ALSO needs a keyword ROW to claim it. Routing
  says "this is breast cancer"; admission asks "did an analyst ask for it?" Without this rule the
  answer stays no, and the article is refused however clearly in scope it is.

ILC is roughly 10-15% of breast cancer and around 70% of it is HR+/HER2-, which makes it
disproportionately the endocrine-driven population the seven focus mechanisms target. The
HER2-positive and wrong-subtype hard-outs in ``feed_scope`` run BEFORE the in-scope keep, so a
HER2+ or triple-negative lobular article is still dropped correctly — verified by fixture in
``tests/test_bc_scope_statement.py``.

Priority is **medium**, deliberately. This is a population, not a tracked asset: it should surface
in the feed and be alert-eligible where the analyst has ticked Medium, without competing with the
High rows an analyst set on named competitive threats. Change it freely — the band is the
analyst's call, and the platform inherits whatever this row says, verbatim.

    python scripts/load_bc_histology_rule.py --dry-run
    python scripts/load_bc_histology_rule.py
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.indications import bump_registry_version  # noqa: E402
from app.models.feed_config import KeywordRule  # noqa: E402
from app.models.therapy_area import TherapyArea  # noqa: E402

SLUG = "bc-histology-monitor"

#: Every term is >=4 characters ON PURPOSE. ``query_builder._term_hits`` silently skips anything
#: shorter, so ILC / IDC would load, count toward the total, and never match a thing. Their
#: word-bounded, case-sensitive forms live in ``feed_scope._IN_SCOPE_WB`` instead, where they are
#: a scope signal rather than a keyword rule.
HISTOLOGY_TERMS = [
    "invasive lobular carcinoma",
    "invasive lobular",
    "lobular carcinoma",
    "lobular breast cancer",
    "invasive ductal carcinoma",
    "invasive ductal",
    "ductal carcinoma in situ",
    "ductal carcinoma",
    "DCIS",
]


def is_valid_feed(db, feed_key: str) -> bool:
    return db.execute(
        select(TherapyArea.key).where(
            TherapyArea.key == feed_key, TherapyArea.enabled.is_(True)
        )
    ).scalar_one_or_none() is not None


def load(feed_key: str, *, priority: str = "medium", dry_run: bool = False) -> int:
    feed_key = feed_key.strip().upper()
    with SessionLocal() as db:
        if not is_valid_feed(db, feed_key):
            print(f"load_bc_histology_rule: {feed_key} is not an enabled therapy area.")
            return 2

        existing = db.execute(
            select(KeywordRule).where(
                KeywordRule.feed_key == feed_key, KeywordRule.slug == SLUG
            )
        ).scalar_one_or_none()

        if dry_run:
            state = "already present" if existing else "would be created"
            print(f"load_bc_histology_rule: {SLUG} {state} on {feed_key} "
                  f"({len(HISTOLOGY_TERMS)} terms, priority={priority}). "
                  f"Dry run, nothing written.")
            for t in HISTOLOGY_TERMS:
                print(f"    {t}")
            return 0

        if existing is not None:
            # Refresh the vocabulary in place. Unlike an asset row there is no analyst edit to
            # clobber here — this rule is generated, and its term list is expected to grow.
            # The PRIORITY is left alone on purpose: if an analyst has re-banded it, that is
            # exactly the judgement the platform is built to inherit verbatim.
            existing.terms = {"indication": HISTOLOGY_TERMS}
            db.commit()
            bump_registry_version()
            print(f"load_bc_histology_rule: refreshed {SLUG} on {feed_key} "
                  f"({len(HISTOLOGY_TERMS)} terms; priority left as {existing.priority!r}).")
            return 0

        db.add(KeywordRule(
            feed_key=feed_key,
            tab="asset",
            terms={"indication": HISTOLOGY_TERMS},
            priority=priority,
            group_no=1,
            position=1,
            slug=SLUG,
        ))
        db.commit()
    bump_registry_version()
    print(f"load_bc_histology_rule: created {SLUG} on {feed_key} "
          f"({len(HISTOLOGY_TERMS)} terms, priority={priority}).")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--feed-key", default="BC_HRP", help="feed key (default: BC_HRP)")
    ap.add_argument("--priority", default="medium", choices=["high", "medium", "low"])
    ap.add_argument("--dry-run", action="store_true", help="report without writing")
    args = ap.parse_args()
    return load(args.feed_key, priority=args.priority, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
