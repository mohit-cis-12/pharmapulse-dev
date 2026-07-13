"""Backfill the BC_HRP content-scope gate over already-ingested memberships.

``workers/enrich_tasks`` now runs ``app.feed_scope.apply_scope_gates`` so a new
out-of-scope article (TNBC / HER2+ / non-therapeutic / bench-science / cross-
tagged other-cancer) never becomes a BC_HRP content member. This applies the same
verdict to the EXISTING membership plane: it DEMOTES (``is_content=false``) the
BC_HRP ``article_feeds`` rows of out-of-scope articles — which removes them from
the feed (it reads ``is_content=true``) — and strips ``BC_HRP`` from the derived
``article_ai_analysis.content_indications`` cache to match.

Reversible (only flips ``is_content``; keeps the row). Dry-run by default.

    docker exec pharma_ci-api-1 python scripts/backfill_bc_scope.py           # dry-run
    docker exec pharma_ci-api-1 python scripts/backfill_bc_scope.py --apply
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app.database import SessionLocal
from app.feed_scope import bc_hrp_scope_verdict


def main(apply: bool) -> None:
    with SessionLocal() as db:
        rows = db.execute(text(
            "SELECT a.id, a.title, a.content_type, a.status, "
            "       COALESCE(an.products, '{}'), COALESCE(an.molecules, '{}'), "
            "       COALESCE(an.summary,''), COALESCE(an.key_facts::text,'') "
            "FROM articles a "
            "JOIN article_feeds af ON af.article_id = a.id "
            "     AND af.feed_key = 'BC_HRP' AND af.is_content "
            "LEFT JOIN article_ai_analysis an ON an.article_id = a.id"
        )).all()

    out_of_scope: list[tuple] = []
    for aid, title, ctype, status, products, molecules, summary, key_facts in rows:
        body = f"{summary} {key_facts}".strip()
        is_out, reason = bc_hrp_scope_verdict(
            title, list(products or []), list(molecules or []), body=body)
        if is_out:
            out_of_scope.append((aid, reason, ctype, status, title))

    from collections import Counter
    print(f"{len(rows)} BC_HRP content members; {len(out_of_scope)} out of scope")
    print("reasons:", dict(Counter(r.split(":")[0] for _a, r, _c, _s, _t in out_of_scope)))
    surfaced = [x for x in out_of_scope if x[3] not in ("filtered_out", "duplicate")]
    print(f"of which currently SURFACED (removed from feed): {len(surfaced)}")
    for aid, reason, ctype, status, title in out_of_scope[:25]:
        print(f"  [{reason[:20]:20}] {title[:66]}")
    if len(out_of_scope) > 25:
        print(f"  ... +{len(out_of_scope) - 25} more")

    if not apply:
        print("\nDRY-RUN — re-run with --apply to write.")
        return

    ids = [aid for aid, *_ in out_of_scope]
    with SessionLocal() as db:
        # Demote the BC_HRP membership (removes from the feed) ...
        db.execute(text(
            "UPDATE article_feeds SET is_content = false "
            "WHERE feed_key = 'BC_HRP' AND article_id = ANY(:ids)"
        ), {"ids": ids})
        # ... and strip BC_HRP from the derived content_indications cache.
        db.execute(text(
            "UPDATE article_ai_analysis "
            "SET content_indications = array_remove(content_indications, 'BC_HRP') "
            "WHERE article_id = ANY(:ids)"
        ), {"ids": ids})
        db.commit()
    print(f"\nAPPLIED — demoted {len(ids)} BC_HRP memberships.")


if __name__ == "__main__":
    main(apply="--apply" in sys.argv)
