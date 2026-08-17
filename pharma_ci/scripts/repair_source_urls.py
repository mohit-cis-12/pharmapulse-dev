"""Repoint sources whose URL has died, from a reviewed old->new mapping.

A source that 404s forever is a permanent blind spot for that publisher: the crawler keeps trying,
the health plane records the failure, and nobody sees the company's news again. Production carries
155 such sources, 149 of them linked to a live feed — ES_SCLC 46, SCZ 39, AML 33.

This applies a mapping that a HUMAN has reviewed. It deliberately does NOT discover URLs itself,
because discovery is where the judgement lives and it is easy to get subtly wrong:

* `investor.sagerx.com` resolves to `supernus.com` because Sage was ACQUIRED — the redirect is
  real, but the destination is a different company's homepage, not Sage's newsroom.
* `investor.meipharma.com` resolves to `litestrategy.com` because MEI Pharma rebranded and left
  oncology entirely — technically the same corporate entity, no longer the same coverage.
* A bare domain root often passes a "looks like news" test, because homepages carry dated
  press-release teasers. It is still a homepage, and pointing a listing crawler at it yields nav.

So the mapping is an input, reviewed before it gets here, and this script only writes it.

    python scripts/repair_source_urls.py --mapping urlfix.json            # dry run (default)
    python scripts/repair_source_urls.py --mapping urlfix.json --apply

Matched by OLD URL, not by row id, so the same reviewed mapping applies to staging and production
even though their `sources.id` values differ. Idempotent: a source already carrying the new URL is
not a candidate, so re-running changes nothing.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402


#: Hosts that exist ONLY to publish news or investor material. On these, the root IS the listing —
#: `news.abbvie.com/` and `investor.jazzpharma.com/` are newsrooms, not homepages.
_NEWSROOM_HOSTS = ("news.", "newsroom.", "press.", "media.", "investor.", "investors.", "ir.")


def _is_bare_root(u: str) -> bool:
    """A homepage, not a news page. Pointing a listing crawler here harvests nav boilerplate.

    A dedicated news/IR SUBDOMAIN is the exception and must not be rejected: its root is the
    listing page. Rejecting those turned away 8 of a client's own verified replacements —
    `news.abbvie.com/`, `investor.jazzpharma.com/`, `newsroom.lundbeckus.com/` — which are exactly
    the pages we want.
    """
    p = urlparse(u)
    if p.path.strip("/") != "":
        return False
    return not p.netloc.lower().startswith(_NEWSROOM_HOSTS)


def load_mapping(path: Path) -> tuple[list[dict], list[str]]:
    """(usable rows, reasons the rest were rejected). Rejects are REPORTED, never dropped quietly."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    ok, rejected = [], []
    for r in raw:
        old, new = (r.get("old") or "").strip(), (r.get("new") or "").strip()
        if not old or not new:
            rejected.append(f"{r.get('name')!r}: missing old or new url")
        elif old == new:
            rejected.append(f"{old} -> unchanged")
        elif _is_bare_root(new):
            rejected.append(f"{old} -> {new}  REJECTED: destination is a bare domain root "
                            "(a homepage yields nav boilerplate, not articles)")
        else:
            ok.append({"old": old, "new": new, "name": r.get("name"), "feeds": r.get("feeds")})
    return ok, rejected


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mapping", required=True, help="reviewed JSON: [{old, new, name, feeds}]")
    ap.add_argument("--apply", action="store_true", help="write. Omit for a dry run (default).")
    args = ap.parse_args()

    rows, rejected = load_mapping(Path(args.mapping))
    print(f"\nrepair_source_urls — {len(rows)} candidate(s)"
          f"   [{'APPLY' if args.apply else 'DRY RUN — nothing written'}]\n")
    if rejected:
        print(f"  rejected by review rules ({len(rejected)}):")
        for r in rejected:
            print(f"    - {r}")
        print()

    changed = missing = already = 0
    with SessionLocal() as db:
        for r in rows:
            hit = db.execute(text("SELECT id, url FROM sources WHERE url = :u"),
                             {"u": r["old"]}).first()
            if hit is None:
                if db.execute(text("SELECT 1 FROM sources WHERE url = :u"),
                              {"u": r["new"]}).first():
                    already += 1
                else:
                    missing += 1
                    print(f"  [ skip ] not in this environment: {r['old'][:66]}")
                continue
            # A source already at the new URL, or a collision with an existing row, must not
            # create a duplicate — `sources.url` is the identity every importer is idempotent on.
            clash = db.execute(text("SELECT id FROM sources WHERE url = :u AND id <> :i"),
                               {"u": r["new"], "i": str(hit[0])}).first()
            if clash:
                print(f"  [ skip ] target url already exists as another source: {r['new'][:56]}")
                continue
            print(f"  [ fix  ] [{(r['feeds'] or '-')[:12]}] {r['old'][:58]}")
            print(f"           -> {r['new'][:58]}")
            if args.apply:
                # A repointed source gets a CLEAN SLATE. Its failure count was earned against a
                # DIFFERENT url and says nothing about the new one — but `_recovery_backoff_hours`
                # reads it, so without this reset 38 of 49 freshly-corrected sources would have
                # waited 24h+ (worst case a full WEEK) before first trying the url we just fixed.
                # That would defer the entire curation effort by days for no reason.
                #
                # `paused` is never reactivated: that status is an operator saying stop, and a
                # url correction is not permission to override them.
                db.execute(text("""
                    UPDATE sources
                       SET url = :new,
                           consecutive_failures = 0,
                           status = CASE WHEN status IN ('failed','degraded')
                                         THEN 'active' ELSE status END
                     WHERE id = :i
                """), {"new": r["new"], "i": str(hit[0])})
            changed += 1
        if args.apply and changed:
            db.commit()

    print(f"\n  {changed} repointed, {already} already correct, {missing} not in this environment.")
    if not args.apply:
        print("  Re-run with --apply to write.\n")
    else:
        print("  Done. The crawler will pick these up on its next sweep.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
