"""Load a workbook's TRIAL ID sheet as ``trial_id`` keyword rules, so trials can raise alerts.

An analyst hands over a sheet of registry IDs with priorities — for KRAS, 136 rows on a
``KRAS NCT ID`` sheet, every one marked High, plus more carried in the ``TRIAL ACRONYM`` column of
the asset sheet. Measured on production 2026-08-17, **not one active keyword rule anywhere on the
platform contained an NCT number**, so none of those trials could ever raise an alert. The
analyst's priorities existed only in the spreadsheet.

`trial_id` is a first-class rule column, not a workaround: `app/api/feed_config.VALID_TABS`
includes it, and `query_builder._TOPICAL_COLUMNS` treats it as topical alongside asset and
indication — so a rule keyed on a registry ID both qualifies an article and bands it at the
analyst's priority.

One rule per trial, deliberately. A single rule listing 136 IDs would collapse them all to one
priority and one provenance, and `article_feeds.matched_rule_id` could no longer tell you WHICH
trial an item matched — which is the whole point of tracking them individually.

Reads a CSV exported from the sheet (header row required; only ``trial_id`` is mandatory):

    trial_id    (required) NCT…, EUCT…, ISRCTN…, ChiCTR…, jRCT…
    other       (optional) extra terms ANDed with nothing — kept for provenance
    priority    (optional) high | medium | low   (default high)
    group       (optional) competition group 1-4 (default 1)

Dry run by default. Idempotent: the slug is derived from the trial ID, so a re-run updates
priority/group in place rather than duplicating.

    python scripts/load_trial_id_rules.py KRAS trials.csv
    python scripts/load_trial_id_rules.py KRAS trials.csv --apply
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.indications import get_enabled_keys  # noqa: E402
from app.models.feed_config import KeywordRule  # noqa: E402

#: Registry ID shapes we accept. Anything else is reported, never silently loaded — a malformed
#: ID makes a rule that can never match, which is invisible rather than noisy.
_ID_RE = re.compile(
    r"^(NCT\d{8}|EUCTR[\w\-]+|\d{4}-\d{6}-\d{2}(-\d{2})?|ISRCTN\d+|ChiCTR[\w\-]+|"
    r"jRCT[\w\-]+|KCT\d+|ACTRN\d+|CTRI[\w\-/]+|NL\d+|UMIN\d+)$",
    re.I,
)
_PRIORITIES = {"high", "medium", "low"}


def slug_for(feed_key: str, trial_id: str) -> str:
    """Content-derived and stable: the same trial always yields the same slug, on any environment.

    Hashed like the asset loader's slugs (`{prefix}-{base}-{md5[:6]}`) so a pack exported from one
    environment and applied to another owns the same rows, and so two trials can never collide on
    a truncated base.
    """
    base = re.sub(r"[^a-z0-9]+", "-", trial_id.lower()).strip("-")[:40]
    h = hashlib.md5(f"{feed_key}:{trial_id}".upper().encode("utf-8")).hexdigest()[:6]
    return f"trial-id-{base}-{h}"[:64]


def read_rows(path: Path) -> tuple[list[dict], list[str]]:
    """(usable rows, rejects). Rejects are REPORTED, never dropped quietly."""
    rows, bad = [], []
    seen: set[str] = set()
    with path.open(newline="", encoding="utf-8-sig") as fh:
        for raw in csv.DictReader(fh):
            low = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
            tid = (low.get("trial_id") or low.get("trial id") or "").strip()
            if not tid:
                continue
            tid = tid.upper()
            if not _ID_RE.match(tid):
                bad.append(f"{tid!r}: not a recognised registry ID")
                continue
            if tid in seen:
                continue
            seen.add(tid)
            prio = (low.get("priority") or "high").lower()
            if prio not in _PRIORITIES:
                prio = "high"
            try:
                grp = int(low.get("group") or 1)
            except ValueError:
                grp = 1
            other = [t.strip() for t in re.split(r"[;,]", low.get("other") or "") if t.strip()]
            rows.append({"trial_id": tid, "priority": prio,
                         "group_no": max(1, min(grp, 4)), "other": other})
    return rows, bad


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("feed_key")
    ap.add_argument("csv_path")
    ap.add_argument("--apply", action="store_true", help="write. Omit for a dry run (default).")
    ap.add_argument("--owned-by-pack", default=None,
                    help="stamp a pack lineage so these rows can later be retired by a pack")
    args = ap.parse_args()

    feed = args.feed_key.strip().upper()
    path = Path(args.csv_path)
    if not path.exists():
        print(f"load_trial_id_rules: file not found: {path}")
        return 2
    rows, bad = read_rows(path)

    print(f"\nload_trial_id_rules — feed {feed}"
          f"   [{'APPLY' if args.apply else 'DRY RUN — nothing written'}]\n")
    print(f"  {len(rows)} distinct trial ID(s) read")
    if bad:
        print(f"  {len(bad)} rejected:")
        for b in bad[:8]:
            print(f"    - {b}")

    with SessionLocal() as db:
        if feed not in {k.upper() for k in get_enabled_keys(db)}:
            print(f"  [REFUSED] {feed} is not a registered indication.\n")
            return 2

        pos = db.execute(
            select(KeywordRule.position).where(KeywordRule.feed_key == feed)
            .order_by(KeywordRule.position.desc()).limit(1)
        ).scalar() or 0
        existing = {
            r.slug: r for r in db.execute(
                select(KeywordRule).where(KeywordRule.feed_key == feed)
            ).scalars().all() if r.slug
        }

        created = updated = 0
        by_prio: dict[str, int] = {}
        for r in rows:
            by_prio[r["priority"]] = by_prio.get(r["priority"], 0) + 1
            slug = slug_for(feed, r["trial_id"])
            terms = {"trial_id": [r["trial_id"]]}
            if r["other"]:
                terms["other"] = r["other"]
            row = existing.get(slug)
            if row is not None:
                if row.priority != r["priority"] or row.group_no != r["group_no"]:
                    updated += 1
                    if args.apply:
                        row.priority, row.group_no, row.terms = (
                            r["priority"], r["group_no"], terms)
                continue
            created += 1
            if args.apply:
                pos += 1
                db.add(KeywordRule(
                    feed_key=feed, tab="trial_id", terms=terms,
                    priority=r["priority"], group_no=r["group_no"], position=pos,
                    slug=slug, owned_by_pack=args.owned_by_pack,
                ))

        print(f"\n  by priority: {by_prio}")
        print(f"  {created} new rule(s), {updated} existing rule(s) whose priority/group changed")
        for r in rows[:6]:
            print(f"    [{r['priority']:<6}] g{r['group_no']}  {r['trial_id']}  -> "
                  f"{slug_for(feed, r['trial_id'])}")

        if args.apply:
            db.commit()
            from app.indications import bump_registry_version
            bump_registry_version()
            print(f"\n  Written. The matcher picks these up within ~30s (registry version bumped).")
            print("  Each trial is its own rule, so matched_rule_id identifies WHICH trial hit.\n")
        else:
            print("\n  Re-run with --apply to write.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
