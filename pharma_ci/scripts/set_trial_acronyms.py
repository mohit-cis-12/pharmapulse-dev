"""Load per-feed TRIAL-ACRONYM KeywordRules from a curated CSV.

An acronym-only headline ("SERENA-6 hits primary endpoint", "monarchE readout")
carries no drug name, so it never fires the asset short-circuit and — under
``strict_topic_match`` — a company-only match is rejected. ``trial_acronym`` is a
TOPICAL column (``app.query_builder.match_entry_to_rules``): a rule that carries
ONLY a ``trial_acronym`` list routes an article on an acronym hit alone. This
loader creates those rules so the pivotal-trial acronyms route into the feed.

Design (verified against the matcher + query builder):
  * Acronyms live in their OWN rules (``tab='trial'``), NOT appended to an asset
    rule — ``build_query`` ANDs every column, so mixing trial acronyms into an
    asset rule would over-constrain its Google-News discovery query (would then
    require asset AND company AND acronym all present). Separate rules keep the
    asset rules' discovery intact and give the acronyms a clean topical monitor.
  * Acronyms are chunked (default 30/rule) so each rule's compiled Google-News
    OR-query stays a reasonable URL length.
  * Terms < 4 chars are dropped (the matcher skips them anyway).

Refresh-idempotent: every rule this writes is slugged ``trial-acro-<feed>-<n>``;
a re-run DELETEs the feed's existing ``trial-acro-*`` rules and rebuilds them, so
editing the CSV and re-running simply refreshes the set (analyst-authored rules,
which never carry this slug prefix, are untouched).

CSV columns (header row required): ``acronym,aliases,asset,company,setting,phase,confidence``
Only ``acronym`` and ``aliases`` (``;``-separated) are used for matching; the rest
are provenance.

Run:  python scripts/set_trial_acronyms.py BC_HRP scripts/bc_config/bc_trial_acronyms.csv [--chunk 30] [--priority high]
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete, select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.indications import bump_registry_version, is_valid_feed  # noqa: E402
from app.models.feed_config import KeywordRule  # noqa: E402

_SLUG_PREFIX = "trial-acro-"

# A handful of verified trial acronyms are ALSO ordinary English words / common names
# (2026-08-11: bare "EMBER" matched a Deadline.com movie-deal headline literally titled
# "Ember Knight"; "OlympiA" case-insensitively matches the word "Olympia" — city, beer,
# Greek ruins). Skipped ONLY here, at the bare-acronym term — every row below still has a
# safe suffixed alias (EMBER-1/EMBER 1/EMBER1 etc., "OlympiA trial") that keeps matching,
# so this costs zero discovery. Do NOT add a common-word acronym whose row has no other
# alias (e.g. ELEGANT/ELEVATE/PETRA/ADELA/PALLAS/ELECTRA/EVANGELINE/ELCIN in
# bc_trial_acronyms.csv) without first giving it one — denylisting those outright would
# silently drop them from discovery entirely, not just narrow them.
_COMMON_WORD_ACRONYMS = {"ember", "sonia", "olympia"}


def _read_terms(csv_path: Path) -> list[str]:
    """Flat, de-duplicated (order-preserving) list of acronym + alias match terms >= 4 chars.

    Skips a bare term that is a known common-word acronym (``_COMMON_WORD_ACRONYMS``) —
    its safe suffixed alias forms (from the same or another split of ``cell``) still match.
    """
    seen: set[str] = set()
    out: list[str] = []
    with csv_path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            cell = f"{row.get('acronym', '')};{row.get('aliases', '')}"
            for raw in cell.split(";"):
                t = raw.strip()
                if len(t) < 4 or t.lower() in seen or t.lower() in _COMMON_WORD_ACRONYMS:
                    continue
                seen.add(t.lower())
                out.append(t)
    return out


def load(feed_key: str, csv_path: Path, *, chunk: int, priority: str) -> int:
    feed_key = feed_key.strip().upper()
    terms = _read_terms(csv_path)
    if not terms:
        print("set_trial_acronyms: no acronym terms read.")
        return 2

    with SessionLocal() as db:
        if not is_valid_feed(db, feed_key):
            print(f"set_trial_acronyms: {feed_key} is not a registered/enabled feed — register it first.")
            return 2

        # Refresh: drop the acronym rules we previously wrote (never analyst rules).
        db.execute(
            delete(KeywordRule).where(
                KeywordRule.feed_key == feed_key,
                KeywordRule.slug.like(f"{_SLUG_PREFIX}%"),
            )
        )
        pos = db.execute(
            select(KeywordRule.position).where(KeywordRule.feed_key == feed_key)
            .order_by(KeywordRule.position.desc()).limit(1)
        ).scalar() or 0

        n_rules = 0
        for i in range(0, len(terms), chunk):
            batch = terms[i : i + chunk]
            pos += 1
            n_rules += 1
            db.add(KeywordRule(
                feed_key=feed_key,
                tab="trial",
                terms={"trial_acronym": batch},
                priority=priority,
                group_no=1,
                position=pos,
                slug=f"{_SLUG_PREFIX}{feed_key.lower()}-{n_rules}",
            ))
        db.commit()

    bump_registry_version()
    print(f"set_trial_acronyms: feed {feed_key} — {len(terms)} acronym terms in {n_rules} rule(s).")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("feed_key")
    ap.add_argument("csv_path")
    ap.add_argument("--chunk", type=int, default=30,
                    help="acronyms per rule (keeps each Google-News OR-query a sane URL length)")
    ap.add_argument("--priority", default="high", choices=["high", "medium", "low"])
    args = ap.parse_args()
    return load(args.feed_key, Path(args.csv_path), chunk=args.chunk, priority=args.priority)


if __name__ == "__main__":
    raise SystemExit(main())
