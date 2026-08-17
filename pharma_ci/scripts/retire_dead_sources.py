"""Pause sources that are provably producing nothing, with the reason recorded.

Two classes found by the 2026-08-17 feed audit, both of which crawl *successfully* forever:

**Broken PubMed asset queries.** A PubMed search for a term it cannot match does not return
nothing — it returns unrelated recent papers. `PubMed — CRTKDA11` (869 orphans in 30 days)
returns monkeypox and *Hawaiian sabre-toothed blennies*; `ZINC-85626698` (308) returns snake venom
and *latent fingermarks on photo paper*; `SHR-RAS001`, `BI3706674` and `JAB-BX600` are the same.
About 2,870 junk articles a month, and — the part that matters — the literature monitoring those
sources exist to provide **is not happening at all**, while the dashboard shows a healthy source.

**Superseded duplicates.** The EU CTIS source pointing at the HTML search page
(`euclinicaltrials.eu/search-for-clinical-trials/?lang=en`): 84 successful crawls a week, 0
articles in 30 days, and now redundant because the OPML import created the real RSS endpoint.

PAUSE, never delete. `SourceStatus.paused` is the operator's own vocabulary, it keeps the crawl
history that proves the diagnosis, and `heal_internal_failures` / `repair_source_urls` both
already refuse to touch a paused row — so a pause here cannot be silently undone by another tool.

    python scripts/retire_dead_sources.py --group pubmed-junk
    python scripts/retire_dead_sources.py --group pubmed-junk --apply
    python scripts/retire_dead_sources.py --group ctis-dupe --apply

Dry run by default. Idempotent: an already-paused source is not a candidate.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402

#: Each group is (human reason, exact URL/name match list). Deliberately EXPLICIT rather than a
#: pattern: "pause every PubMed source that produces orphans" would sweep up the legitimate
#: disease-level queries, which do return relevant papers and are merely noisy.
_GROUPS: dict[str, tuple[str, list[str]]] = {
    "pubmed-junk": (
        "PubMed returns unrelated recent papers for a term it cannot match, so this source has "
        "never delivered the asset literature it exists for",
        ["CRTKDA11", "SHR-RAS001", "BI3706674", "ZINC-85626698", "JAB-BX600"],
    ),
    "ctis-dupe": (
        "superseded by the EU CTIS RSS endpoint imported from the analyst's OPML; this row points "
        "at the HTML search page and returned 0 articles in 30 days",
        ["euclinicaltrials.eu/search-for-clinical-trials"],
    ),
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--group", required=True, choices=sorted(_GROUPS))
    ap.add_argument("--apply", action="store_true", help="write. Omit for a dry run (default).")
    args = ap.parse_args()
    reason, needles = _GROUPS[args.group]

    print(f"\nretire_dead_sources — group {args.group!r}"
          f"   [{'APPLY' if args.apply else 'DRY RUN — nothing written'}]\n")
    print(f"  reason: {reason}\n")

    with SessionLocal() as db:
        rows = []
        for needle in needles:
            found = db.execute(text("""
                SELECT s.id, coalesce(s.name,'(unnamed)'), s.url, cast(s.status as text),
                  (SELECT count(1) FROM source_crawl_runs r WHERE r.source_id=s.id
                     AND r.started_at > now()-interval '30 days'),
                  (SELECT count(1) FROM articles a WHERE a.source_id=s.id
                     AND a.created_at > now()-interval '30 days'),
                  (SELECT count(1) FROM articles a WHERE a.source_id=s.id
                     AND a.created_at > now()-interval '30 days'
                     AND EXISTS (SELECT 1 FROM article_feeds af WHERE af.article_id=a.id))
                FROM sources s
                WHERE (s.name ILIKE :n OR s.url ILIKE :n) AND s.status <> 'paused'
            """), {"n": f"%{needle}%"}).all()
            # Carry the needle that matched: the "is it doing its job?" test below asks whether
            # this source's own search term ever appears in what it produced.
            rows += [(needle, *r) for r in found]

        seen, cands = set(), []
        for needle, sid, name, url, status, runs, arts, routed in rows:
            if sid in seen:
                continue
            seen.add(sid)
            cands.append((sid, name, url, status, runs, arts, routed, needle))

        if not cands:
            print("  Nothing to pause — already done, or these sources are not on this "
                  "environment.\n")
            return 0

        print(f"  {len(cands)} source(s) to pause:")
        for _sid, name, url, status, runs, arts, routed, _needle in cands:
            print(f"    {name[:44]:<46} {status:<9} runs30d={runs:<5} articles={arts:<5} "
                  f"reached_a_feed={routed}")
            print(f"      {url[:96]}")
        total_arts = sum(c[5] for c in cands)
        total_routed = sum(c[6] for c in cands)
        print(f"\n  together they produced {total_arts} article(s) in 30 days, of which "
              f"{total_routed} reached any feed.")

        # "Does it route anything?" is the WRONG question, and asking it nearly kept five useless
        # sources alive. Measured on production 2026-08-17, these five delivered 2,880 articles of
        # which 10 routed — and every one of those ten was an accidental cross-match, not asset
        # literature: BI3706674 contributed "Tetrastigma hemsleyanum ameliorates alcohol-associated
        # liver disease" (to ALD), JAB-BX600 contributed "Semaglutide for MASH in India". A random
        # paper that happens to mention a tracked disease is not this source doing its job.
        #
        # The right question is whether the source delivers what it EXISTS for: does any article it
        # produced so much as mention the term it searches for? If not, it is dead for its purpose
        # however much volume it moves. A source that DOES mention its own term is genuinely
        # working and is refused here, which is the property worth keeping.
        on_purpose = 0
        for sid, name, _url, _st, _runs, _arts, _routed, needle in cands:
            hits = db.execute(text("""
                SELECT count(1) FROM articles a
                WHERE a.source_id = :s AND a.created_at > now()-interval '30 days'
                  AND (a.title ILIKE :n OR coalesce(a.cleaned_text,'') ILIKE :n)
            """), {"s": str(sid), "n": f"%{needle}%"}).scalar() or 0
            if hits:
                on_purpose += 1
                print(f"    [KEEP] {name[:40]} — {hits} article(s) mention {needle!r}, "
                      "its own search term")
        if on_purpose:
            print(f"\n  [REFUSED] {on_purpose} source(s) DO deliver their own subject matter. "
                  "That is a working source.\n")
            return 2
        print("  NOT ONE of them produced an article mentioning the term it searches for — "
              "dead for its purpose.")

        if args.apply:
            db.execute(text("UPDATE sources SET status='paused' WHERE id = ANY(CAST(:ids AS uuid[]))"),
                       {"ids": [str(c[0]) for c in cands]})
            db.commit()
            print(f"\n  {len(cands)} source(s) paused. Crawl history is kept, and the repair/heal")
            print("  tools both refuse to touch a paused row, so this will not be undone.\n")
        else:
            print("\n  Re-run with --apply to pause them.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
