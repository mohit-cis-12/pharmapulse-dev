# INIT-CHAIN: no — a KRAS onboarding step, run once from scripts/kras_config/README.md's
# apply sequence. It requires KRAS to already be an enabled therapy area and exits 2
# otherwise, so wiring it into the init chain would fail on every environment that has not
# onboarded KRAS, and re-run pointlessly on every boot of the ones that have.
"""Load the KRAS mechanism sweep — the one monitor not keyed to a name.

Every other monitor in the KRAS pack requires a tracked asset alias or a tracked company
name, so the whole pack is confirmatory over a list we already have. A company announcing
its first KRAS program, under a code nobody has published yet, matches nothing. This rule
is the only lane that can surface an entity the pack has never heard of.

It writes to the ``indication`` column, deliberately, for two reasons:

  * ``load_keyword_rules_from_assets`` puts a Google string's first OR-group into the
    ``asset`` column, where ``_is_asset_like`` deletes any term with no digit, no hyphen
    and under 6 characters — which silently removes bare ``KRAS`` from the compiled query
    as well as from routing, because ``build_query`` compiles from post-filter terms.
    The ``indication`` column is never filtered, so bare ``KRAS`` survives here.
  * ``match_entry_to_rules`` requires a *topical* hit under ``strict_topic_match``
    (on by default), and only ``indication`` / ``trial_acronym`` count as topical. A rule
    whose sole column is ``company`` or ``other`` can never fire.

``position=0`` and ``tab="asset"`` put it first in the sweep: ``feed_queries`` orders by
``(tab, position)`` and ``"asset" < "moa"`` lexically, so a ``moa`` tab would sort *after*
every asset rule — back into the part of the sweep a rate-limit abort throws away.

Idempotent on the slug, matching every other loader in this directory.

Run:  python scripts/load_kras_moa_rule.py [--feed-key KRAS] [--dry-run]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.indications import bump_registry_version, is_valid_feed  # noqa: E402
from app.models.feed_config import KeywordRule  # noqa: E402

SLUG = "kras-moa-sweep-1"

# Mechanism vocabulary. Bare "KRAS" is safe here (see module docstring) and is the single
# most valuable term in the pack — it is the only one a first-time announcement is certain
# to use. Bare "RAS" is still excluded: in cardiology and nephrology it is the
# renin-angiotensin system, and "RAS inhibitor" there means an ACE inhibitor or ARB.
# Every term is >= 4 chars so none is dropped by _term_hits' floor.
MOA_TERMS = [
    "KRAS", "KRASG12C", "KRASG12D", "mKRAS",
    "KRAS mutation", "KRAS-mutant", "KRAS mutant", "KRAS-mutated",
    "KRAS inhibitor", "KRAS degrader",
    "Pan-KRAS", "Pan-RAS", "Multi-RAS",
    "RAS pathway", "RAS-mutant", "RAS-mutated", "RAS inhibitor", "RAS(ON)", "RAS(OFF)",
    "G12C", "G12D", "G12V", "G12A", "G12S", "G12R", "G13D", "Q61H", "Q61K",
    "SOS1", "SHP2",
]


def load(feed_key: str, *, dry_run: bool = False) -> int:
    feed_key = feed_key.strip().upper()
    with SessionLocal() as db:
        if not is_valid_feed(db, feed_key):
            print(f"load_kras_moa_rule: {feed_key} is not an enabled therapy area.")
            return 2

        existing = db.execute(
            select(KeywordRule).where(
                KeywordRule.feed_key == feed_key, KeywordRule.slug == SLUG
            )
        ).scalar_one_or_none()

        if dry_run:
            state = "already present" if existing else "would be created"
            print(f"load_kras_moa_rule: {SLUG} {state} on {feed_key} "
                  f"({len(MOA_TERMS)} terms). Dry run, nothing written.")
            return 0

        if existing is not None:
            # Refresh the vocabulary in place — unlike an asset rule there is no analyst
            # edit to clobber here, and the term list is expected to grow.
            existing.terms = {"indication": MOA_TERMS}
            existing.priority = "high"
            existing.position = 0
            db.commit()
            bump_registry_version()
            print(f"load_kras_moa_rule: refreshed {SLUG} on {feed_key} "
                  f"({len(MOA_TERMS)} terms).")
            return 0

        db.add(KeywordRule(
            feed_key=feed_key,
            tab="asset",
            terms={"indication": MOA_TERMS},
            priority="high",
            group_no=1,
            position=0,
            slug=SLUG,
        ))
        db.commit()
    bump_registry_version()
    print(f"load_kras_moa_rule: created {SLUG} on {feed_key} ({len(MOA_TERMS)} terms).")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--feed-key", default="KRAS", help="parent feed key (default: KRAS)")
    ap.add_argument("--dry-run", action="store_true", help="report without writing")
    args = ap.parse_args()
    return load(args.feed_key, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
